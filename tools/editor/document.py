"""The level being edited: what is in it, every change as a step, and its file.

The level is a `Tilemap`, as the game holds it. Everything that changes it goes
through `put`, `pour` and `set` inside a step:

    with doc.step("Paint"):
        doc.put((3, 4), {"type": "stone", "variant": 0, "pos": [3, 4]})

A step remembers what it replaced, tile by tile, so undo costs what the change
was, not the size of the map. Ground gets its edges (scripts/autotile.py) when
its step ends. Objects keep their order in the file: the game sets them up in
that order, so an enemy that was moved and moved back is the same enemy to the
random numbers, and a recorded plan still holds.

`copy()` gives the level as it stands to others (the game look, the checks, the
planner): they may change what they get.
"""

from __future__ import annotations

import copy
import os
import time
from contextlib import contextmanager
from typing import Any, Callable, Iterable, Iterator

from scripts import map_format
from scripts.autotile import AUTOTILE_SIDES, BY_BITS, variant_at
from scripts.checkpoints import CHECKPOINT
from scripts.ground import KINDS
from scripts.tilemap import Tilemap
from tools.worlds.mapfile import MAPS_DIR, MapLevel, map_path

TS = map_format.TILE_SIZE
STEPS = 500  # that can be undone
MERGE_SECONDS = 1.2  # the same small change again (a nudge, a wheel click) belongs to the last step
RECOVERY_DIR = os.path.join("out", "editor", "unsaved")
AUTOSAVE_SECONDS = 15  # at the latest, and in every pause of
PAUSE_SECONDS = 1.5
# Fields the tilemap has of its own; the sky and the clouds are in meta_data, the rest in extras
OWN_FIELDS = ("route", "hints", "scenery", "boss")
META_FIELDS = ("background", "clouds", "music")
# What belongs to the level but is kept in another file: its entry in data/levels.json, the
# words of its hints in data/strings.json. The editor fills them in and writes them back.
SIDE_FIELDS = ("entry", "words")
# What the picture of the level depends on besides its tiles and water
SEEN_FIELDS = ("offgrid", "background", "clouds", "scenery", "boss")
KEPT_SIDE = "beside"  # where a copy of unsaved work holds them
CARD_LINE = "story.card"  # in "words": the line on the level's own card, whatever place it has
# What a new level under a sky stands on; everywhere else it is grass
GROUND_OF_SKY = {
    "background-cave.png": "stone",
    "background-desert.png": "sand",
    "background-mars.png": "mars",
    "background-lagoon.png": "reef",
    "background-deep.png": "reef",
    "background-jungle.png": "jungle",
}

Cell = tuple  # (x, y) in tiles


def key_of(cell: Cell) -> str:
    return f"{cell[0]};{cell[1]}"


def cell_of(key: str) -> Cell:
    x, y = key.split(";")
    return int(x), int(y)


def copy_tile(tile: dict) -> dict:
    return {**tile, "pos": list(tile["pos"])}


def cells_of_objects(before: list, after: list) -> set | None:
    """The tiles under the objects between the tiles that are only in one of these lists; None if
    the same ones are in both (in another order, so others are on top)."""
    was, now = ({repr(sorted(t.items())): t for t in rows} for rows in (before, after))
    changed = [was[k] for k in was.keys() - now.keys()] + [now[k] for k in now.keys() - was.keys()]
    corners = [[v // TS for v in tile["pos"]] for tile in changed]
    return {(int(x) + dx, int(y) + dy) for x, y in corners for dx in (0, 1) for dy in (0, 1, 2)} or None


class _NoGame:
    """A Tilemap wants a game for its pictures; the editor has its own."""

    assets: dict = {}


class Step:
    """One change of the level: what was there before and what is there after."""

    def __init__(self, label: str, merge: str | None = None):
        self.label = label
        self.merge = merge
        self.at = time.monotonic()
        self.tiles: dict = {}  # key -> (before, after)
        self.water: dict = {}  # cell -> (before, after)
        self.fields: dict = {}  # name -> (before, after)
        self.order: tuple | None = None  # the objects' keys in file order, before and after

    def __bool__(self) -> bool:
        return bool(self.tiles or self.water or self.fields)

    def cells(self) -> set:
        return {cell_of(k) for k in self.tiles} | set(self.water)


class Document:
    def __init__(self, name, data: dict | None = None, path: str | None = None, maps_dir: str = MAPS_DIR):
        """The level `name` (a campaign id, or the name of another map). `data`: its content
        instead of its file's (a new level)."""
        self.name = str(name)
        self.map_id = int(self.name) if self.name.isdigit() else self.name
        self.path = path or map_path(self.name, maps_dir)
        self.map = Tilemap(_NoGame(), tile_size=map_format.TILE_SIZE)
        self.side: dict = {}  # SIDE_FIELDS
        self.version = 0  # counts changes: whatever is worked out from the level follows it
        self.undone: list[Step] = []
        self.done: list[Step] = []
        self._open: Step | None = None
        self._depth = 0
        self._order: list | None = None  # of the objects as the open step found them
        self._saved: Step | None = None  # the last step in the file
        self._recovered = 0.0  # when unsaved work was kept aside last
        self._changed_at = 0.0
        self._kept = -1  # and the version it was
        # Told the cells where the picture changes (None: everywhere), and if that is their tiles or
        # water (else only objects between the tiles)
        self.listeners: list[Callable[[set | None, bool], None]] = []
        self.disk: tuple | None = None
        fresh = data is None and os.path.exists(self.path)
        self._read(map_format.load(self.path) if fresh else data or map_format.empty_map(self.map_id))
        self._new = not fresh and data is not None  # content that is not in its file as it is
        self.disk = self._disk_state()

    def _read(self, data: dict) -> None:
        self.map.source = lambda: data
        self.map.load(self.path, load_entities=False)
        self.map.source = None
        if self.map.loaded_path != self.path:  # (the game goes on without it: a save would empty the file)
            raise map_format.MapError(f"{self.path}: this is no map, or something in it is missing")

    # --- reading -----------------------------------------------------------------
    @property
    def tiles(self) -> dict:
        """key -> tile of the grid; changed through `put` only."""
        return self.map.tilemap

    @property
    def water(self) -> dict:
        return self.map.water

    @property
    def offgrid(self) -> list:
        """The objects between the tiles; changed with set("offgrid", ...)."""
        return self.map.offgrid_tiles

    def at(self, cell: Cell) -> dict | None:
        return self.map.tilemap.get(key_of(cell))

    def objects(self, *kinds: str) -> Iterator[tuple]:
        """(cell, tile) of the objects on the grid, of these kinds only if some are named."""
        for tile in self.map.tilemap.values():
            kind = tile["type"]
            if kind in kinds or not (kinds or kind in KINDS):
                yield (int(tile["pos"][0]), int(tile["pos"][1])), tile

    def get(self, name: str, default=None) -> Any:
        if name == "offgrid":
            return self.map.offgrid_tiles
        if name in OWN_FIELDS:
            value = getattr(self.map, name)
        elif name in META_FIELDS:
            value = self.map.meta_data.get(name)
        elif name in SIDE_FIELDS:
            value = self.side.get(name)
        else:
            value = self.map.extras.get(name)
        return default if value is None else value

    def copy(self) -> dict:
        """The level as it is now, in the shape of a loaded map file; nothing in it is shared."""
        data = self.map.to_json()
        md = data["map_data"]
        out = {k: copy.deepcopy(v) for k, v in md.items() if k != "tilemap"}
        out["tilemap"] = {k: copy_tile(t) for k, t in md["tilemap"].items()}
        return {
            "meta_data": dict(data["meta_data"]),
            "entities_data": {"players": [], "enemies": []},
            "map_data": out,
        }

    def level(self) -> MapLevel:
        """The level for the checks and the planner."""
        return MapLevel(self.map_id, self.copy(), self.path)

    def text(self) -> str:
        """The level as its file would read now."""
        return map_format.dumps(self.map.to_json())

    @property
    def start(self) -> tuple | None:
        """The tile the player starts on."""
        for cell, tile in self.objects("spawners"):
            if tile.get("variant", 0) == 0:
                return cell
        for tile in self.offgrid:
            if tile["type"] == "spawners" and tile.get("variant", 0) == 0:
                return int(tile["pos"][0] // TS), int(tile["pos"][1] // TS)
        return None

    # --- changing ------------------------------------------------------------------
    def begin(self, label: str, merge: str | None = None) -> None:
        """Open a step (a brush stroke ends with the mouse button); within an open one it joins it."""
        if self._depth == 0:
            self._open = Step(label, merge)
            self._order = None
        self._depth += 1

    def commit(self) -> bool:
        """Close the step; True if it changed something. Nothing happens if it was given up
        (`cancel`) in the meantime."""
        if self._open is None:
            return False
        self._depth -= 1
        if self._depth:
            return False
        self._fit_edges(self._open)
        step, self._open = self._open, None
        self._drop_unchanged(step)
        if not step:
            if self._order is not None:  # an object went and came back: to its place in the file, too
                self._sort_objects(self._order)
            return False
        if self._order is not None:
            step.order = (self._order, self._object_keys())
        self.undone.clear()
        if not self._merged(step):
            self.done.append(step)
            if len(self.done) > STEPS:
                gone = self.done.pop(0)
                if self._saved is None:  # undo does not get back to the file any more
                    self._saved = gone
        self.changed()
        return True

    def cancel(self) -> None:
        """Take back what the open step did (Esc in the middle of a stroke)."""
        step, self._open, self._depth = self._open, None, 0
        if step:
            if self._order is not None:
                step.order = (self._order, self._order)
            self._apply(step, back=True)

    @property
    def in_step(self) -> bool:
        return self._open is not None

    @contextmanager
    def step(self, label: str, merge: str | None = None):
        self.begin(label, merge)
        try:
            yield self
        except BaseException:
            self.cancel()
            raise
        self.commit()

    def put(self, cell: Cell, tile: dict | None) -> bool:
        """Tile `tile` at `cell`, or nothing there. True if that is new."""
        key = key_of(cell)
        old = self.map.tilemap.get(key)
        if tile is not None:
            tile = {**tile, "pos": [cell[0], cell[1]]}
        if old == tile:
            return False
        step = self._step()
        objects = [t for t in (old, tile) if t is not None and t["type"] not in KINDS]
        if objects and self._order is None and (old is None or tile is None or len(objects) == 1):
            self._order = self._object_keys()
        before = step.tiles[key][0] if key in step.tiles else old
        step.tiles[key] = (before, tile)
        if tile is None:
            del self.map.tilemap[key]
        else:
            self.map.tilemap[key] = tile
        self.version += 1
        self._tell({cell})
        return True

    def pour(self, cell: Cell, flow: int | None) -> bool:
        """Water with a flow at `cell` (scripts/water.py), None dries it."""
        old = self.map.water.get(cell)
        if old == flow:
            return False
        step = self._step()
        step.water[cell] = (step.water[cell][0] if cell in step.water else old, flow)
        self._set_water(cell, flow)
        self.version += 1
        self._tell({cell})
        return True

    def set(self, name: str, value) -> bool:
        """Field `name` of the level: route, hints, background, about, ...; empty takes it out."""
        old = self.get(name)
        if old == value or (not old and not value and value is not False):
            return False
        step = self._step()
        step.fields[name] = (step.fields[name][0] if name in step.fields else copy.deepcopy(old), value)
        self._set_field(name, value)
        self.version += 1
        if name == "offgrid":
            self._tell(cells_of_objects(old or [], value or []), tiles=False)
        elif name in SEEN_FIELDS:
            self._tell(None)
        return True

    def change(self, cell: Cell, defaults: dict | None = None, **fields) -> bool:
        """Set fields of the object at `cell`; one that is as `defaults` says leaves its line."""
        tile = self.at(cell)
        if tile is None:
            return False
        new = {**tile, **fields}
        for name, value in (defaults or {}).items():
            if name in fields and new.get(name) == value and name not in ("type", "variant", "pos"):
                new.pop(name, None)
        return self.put(cell, new)

    # --- undo ----------------------------------------------------------------------
    def undo(self) -> str | None:
        """Take the last step back; its name."""
        if not self.done:
            return None
        step = self.done.pop()
        self.undone.append(step)
        self._apply(step, back=True)
        return step.label

    def redo(self) -> str | None:
        if not self.undone:
            return None
        step = self.undone.pop()
        self.done.append(step)
        self._apply(step, back=False)
        return step.label

    def replace(self, data: dict, label: str, side: dict | None = None) -> bool:
        """Make the level what `data` says, as one step (back to the saved file, a recovered level).
        `side`: SIDE_FIELDS that change with it."""
        other = Document(self.name, data, self.path)
        with self.step(label):
            for key in [k for k in self.tiles if k not in other.tiles]:
                self.put(cell_of(key), None)
            for key, tile in other.tiles.items():
                self.put(cell_of(key), tile)
            for cell in [c for c in self.water if c not in other.water]:
                self.pour(cell, None)
            for cell, flow in other.water.items():
                self.pour(cell, flow)
            extras = set(self.map.extras) | set(other.map.extras)
            for name in ("offgrid", *OWN_FIELDS, *META_FIELDS, *sorted(extras)):
                self.set(name, other.get(name))
            for name, value in (side or {}).items():
                self.set(name, value)
        same = self._object_keys() != other._object_keys()
        if same and self.done and self.done[-1].label == label:
            self._sort_objects(other._object_keys())
            step = self.done[-1]
            step.order = (step.order[0] if step.order else self._object_keys(), self._object_keys())
        return bool(self.done) and self.done[-1].label == label

    # --- the file --------------------------------------------------------------------
    @property
    def unsaved(self) -> bool:
        return self._new or (self.done[-1] if self.done else None) is not self._saved

    def save(self) -> None:
        """Write the map file. OSError if that is not possible: the level stays unsaved."""
        map_format.save(self.path, self.map.to_json())
        self._saved = self.done[-1] if self.done else None
        self._new = False
        self.disk = self._disk_state()
        self.forget_recovery()

    def not_saved(self) -> None:
        """Something that belongs to the level did not get into its file: it is as if `save` had not been."""
        self._new = True

    def reload(self, label: str = "Load the changed file") -> bool:
        """Take over the map file (someone else changed it); it can be undone."""
        changed = self.replace(map_format.load(self.path), label)
        self._saved = self.done[-1] if self.done else None
        self._new = False
        self.disk = self._disk_state()
        return changed

    def _disk_state(self) -> tuple | None:
        try:
            st = os.stat(self.path)
        except OSError:
            return None
        return st.st_mtime_ns, st.st_size

    def changed_on_disk(self) -> bool:
        """The map file is another than the one last read or written (git, another tool)."""
        now = self._disk_state()
        return now is not None and now != self.disk

    def keep_mine(self) -> None:
        """Leave the changed file as it is until the next save writes over it."""
        self.disk = self._disk_state()

    # A copy of unsaved work, in case the editor or the computer stops
    @property
    def recovery_path(self) -> str:
        return os.path.join(RECOVERY_DIR, f"{self.name}.json")

    def autosave(self, now_too: bool = False, side: dict | None = None) -> bool:
        """Keep a copy of unsaved work: as soon as the hands rest, else every AUTOSAVE_SECONDS
        (`now_too`: at once). `side`: what of SIDE_FIELDS is not in its file yet."""
        now = time.monotonic()
        if not self.unsaved:
            if self._kept >= 0:  # all of it was undone: there is nothing to bring back
                self.forget_recovery()
            return False
        if self._kept == self.version:
            return False
        due = now - self._changed_at >= PAUSE_SECONDS or now - self._recovered >= AUTOSAVE_SECONDS
        if not now_too and (self._open is not None or not due):
            return False
        self._recovered = now
        data = self.map.to_json()
        try:
            os.makedirs(RECOVERY_DIR, exist_ok=True)
            map_format.write_text(
                self.recovery_path, map_format.dumps({**data, "map_data": {**data["map_data"], KEPT_SIDE: side or {}}})
            )
        except OSError:
            return False
        self._kept = self.version
        return True

    def recovery(self) -> tuple | None:
        """Unsaved work an earlier editor left behind: (the level, SIDE_FIELDS), None if there
        is none or it is what the file says."""
        try:
            data = map_format.load(self.recovery_path)
        except (OSError, ValueError):
            return None
        side = data["map_data"].pop(KEPT_SIDE, {})
        return (data, side) if side or map_format.dumps(data) != self.text() else None

    def forget_recovery(self) -> None:
        self._kept = -1
        try:
            os.remove(self.recovery_path)
        except OSError:
            pass

    # --- inside ----------------------------------------------------------------------
    def changed(self) -> None:
        """What follows from the level has to be worked out again."""
        self.version += 1
        self._changed_at = time.monotonic()

    def _tell(self, cells: set | None, tiles: bool = True) -> None:
        for listener in self.listeners:
            listener(cells, tiles)

    def _step(self) -> Step:
        if self._open is None:
            raise RuntimeError("the level changes inside a step only (Document.step)")
        return self._open

    def _merged(self, step: Step) -> bool:
        """Add `step` to the last one, if it goes on with the same small change."""
        last = self.done[-1] if self.done else None
        if last is None or step.merge is None or last.merge != step.merge or last is self._saved:
            return False
        if step.at - last.at > MERGE_SECONDS:
            return False
        for old, new in ((last.tiles, step.tiles), (last.water, step.water), (last.fields, step.fields)):
            for name, (before, after) in new.items():
                old[name] = (old[name][0] if name in old else before, after)
        if step.order is not None:
            last.order = (last.order[0] if last.order else step.order[0], step.order[1])
        last.at = step.at
        return True

    @staticmethod
    def _drop_unchanged(step: Step) -> None:
        for changes in (step.tiles, step.water, step.fields):
            for name in [n for n, (before, after) in changes.items() if before == after]:
                del changes[name]

    def _apply(self, step: Step, back: bool) -> None:
        side = 0 if back else 1
        for key, change in step.tiles.items():
            if change[side] is None:
                self.map.tilemap.pop(key, None)
            else:
                self.map.tilemap[key] = change[side]
        for cell, change in step.water.items():
            self._set_water(cell, change[side])
        for name, change in step.fields.items():
            self._set_field(name, copy.deepcopy(change[side]))
        if step.order is not None:
            self._sort_objects(step.order[side])
        if any(name in SEEN_FIELDS and name != "offgrid" for name in step.fields):
            self._tell(None)
        else:
            if cells := step.cells():
                self._tell(cells)
            if "offgrid" in step.fields:
                self._tell(cells_of_objects(*(rows or [] for rows in step.fields["offgrid"])), tiles=False)
        self.changed()

    def _set_water(self, cell: Cell, flow: int | None) -> None:
        if flow is None:
            self.map.water.pop(cell, None)
        else:
            self.map.water[cell] = flow

    def _set_field(self, name: str, value) -> None:
        if name == "offgrid":
            self.map.offgrid_tiles = list(value or [])
        elif name in OWN_FIELDS:
            setattr(self.map, name, value if value is not None else (None if name == "boss" else []))
        else:
            box = self.map.meta_data if name in META_FIELDS else self.side if name in SIDE_FIELDS else self.map.extras
            if value is None or value == [] or value == "":
                box.pop(name, None)
            else:
                box[name] = value

    def _object_keys(self) -> list:
        return [k for k, t in self.map.tilemap.items() if t["type"] not in KINDS]

    def _sort_objects(self, order: Iterable[str]) -> None:
        old = self.map.tilemap
        keys = [k for k in order if k in old and old[k]["type"] not in KINDS]
        first = set(keys)
        self.map.tilemap = {
            **{k: t for k, t in old.items() if t["type"] in KINDS},
            **{k: old[k] for k in keys},
            **{k: t for k, t in old.items() if t["type"] not in KINDS and k not in first},
        }

    def keep_order(self, moved: dict) -> None:
        """Objects that went from one cell to another in this step ({from: to}) stay where
        they were in the file."""
        if self._order is not None:
            self._sort_objects([key_of(moved[c]) if (c := cell_of(k)) in moved else k for k in self._order])

    def _fit_edges(self, step: Step) -> None:
        """Ground around tiles that came, went or changed their kind gets its edges."""
        tiles = self.map.tilemap
        fit = set()
        for key, (before, after) in list(step.tiles.items()):
            kinds = [t["type"] if t is not None else None for t in (before, after)]
            if kinds[0] == kinds[1] or not any(k in KINDS for k in kinds):
                continue
            x, y = cell_of(key)
            fit.add((x, y))
            fit.update((x + dx, y + dy) for dx, dy in AUTOTILE_SIDES)
        for x, y in fit:
            tile = tiles.get(f"{x};{y}")
            if tile is None or tile["type"] not in KINDS:
                continue
            bits = 0
            for i, (dx, dy) in enumerate(AUTOTILE_SIDES):
                near = tiles.get(f"{x + dx};{y + dy}")
                if near is not None and near["type"] == tile["type"]:
                    bits |= 1 << i
            if tile.get("variant") != BY_BITS[bits]:
                self.put((x, y), {**tile, "variant": BY_BITS[bits]})


def left_behind() -> set[str]:
    """The levels an earlier editor left unsaved work of."""
    if not os.path.isdir(RECOVERY_DIR):
        return set()
    return {f[:-5] for f in os.listdir(RECOVERY_DIR) if f.endswith(".json")}


def new_map(name, background: str | None = None) -> dict:
    """A level to start from, small but whole: a piece of ground with the start, and one with
    the banner and the flag."""
    data = map_format.empty_map(name)
    if background:
        data["meta_data"]["background"] = background
    kind = GROUND_OF_SKY.get(background or "", "grass")
    kinds = {(x, y): kind for x in (*range(12), *range(16, 32)) for y in range(10, 13)}
    tiles = data["map_data"]["tilemap"]
    for x, y in kinds:
        tiles[f"{x};{y}"] = {"type": kind, "variant": variant_at(kinds, x, y), "pos": [x, y]}
    tiles["3;9"] = {"type": "spawners", "variant": 0, "pos": [3, 9]}
    tiles["17;8"] = {"type": CHECKPOINT, "variant": 0, "pos": [17, 8]}
    tiles["29;9"] = {"type": "flag", "variant": 0, "pos": [29, 9]}
    return data


__all__ = ["Document", "Step", "cell_of", "copy_tile", "key_of", "left_behind", "new_map"]
