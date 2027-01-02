"""What is selected in the editor, and what can be done with it.

A selection is made of tiles of the grid (ground and objects), water, objects
between the tiles and marks: what belongs to the level but is no tile (waypoints
of the route, control hints, notes, parts, obstacles, scenery, a boss with his
hall). A frame drawn around a piece of the level takes all of them, so a piece
moves with the route through it.

`Clip` is a piece of a level by itself, measured from its top left corner. It is
what copy, mirror, the elements (tools/worlds/elements.py) and the stamps work
with. A stamp is a clip kept as a small map file in tools/worlds/stamps/.
"""

from __future__ import annotations

import copy
import itertools
import os
import re
from dataclasses import dataclass, field
from typing import Iterable

from scripts import map_format
from scripts.checkpoints import CHECKPOINT
from scripts.ground import KINDS
from scripts.hazards import MOVING_PLATFORM, SAWBLADE, MovingPlatform, Sawblade
from tools.editor.document import Document, cell_of, copy_tile
from tools.worlds.elements import Element

TS = map_format.TILE_SIZE
STAMPS_DIR = os.path.join("tools", "worlds", "stamps")
# The marks: the field of the level they are listed in, and where a row holds its box
MARKS = ("route", "hints", "notes", "parts", "obstacles", "scenery", "boss")
BOX_KEY = {"hints": "box", "notes": "at", "parts": "at", "obstacles": "box", "boss": "arena"}
# What a copy leaves out: a route goes through a place once, and there is one boss
NOT_COPIED = ("route", "obstacles", "boss")
# Objects that take up more than their own tile downwards: the banner stands on the second one
TALL = {CHECKPOINT: 2}
# Where an object faces, mirrored left-right and upside down
FACING_FLIP = {"x": {2: 3, 3: 2}, "y": {0: 1, 1: 0}}
FACES = ("spikes", "flamejet", "spring")
FLOW_FLIP = {"x": {1: 2, 2: 1}, "y": {3: 4, 4: 3}}


# --- marks -------------------------------------------------------------------


def rows_of(doc: Document, kind: str) -> list:
    """The marks of a kind (the boss as a list of one)."""
    value = doc.get(kind)
    return [value] if kind == "boss" and value else list(value or [])


def set_rows(doc: Document, kind: str, rows: list) -> None:
    doc.set(kind, (rows[0] if rows else None) if kind == "boss" else rows)


def box_of(kind: str, row) -> tuple:
    """(x0, y0, x1, y1) in tiles, both ends in, of a mark."""
    if kind == "route":
        return row["x0"], row["y0"], row["x1"], row["y1"]
    if kind == "scenery":  # [sprite, column, ground row]
        return row[1], row[2] - 1, row[1], row[2] - 1
    return tuple(row[BOX_KEY[kind]])


def with_box(kind: str, row, box):
    """A copy of the mark with another box."""
    box = [int(v) for v in box]
    if kind == "route":
        return {**row, "x0": box[0], "y0": box[1], "x1": box[2], "y1": box[3]}
    if kind == "scenery":
        return [row[0], box[0], box[3] + 1]
    return {**copy.deepcopy(row), BOX_KEY[kind]: box}


def shift_mark(kind: str, row, dx: int, dy: int):
    x0, y0, x1, y1 = box_of(kind, row)
    new = with_box(kind, row, (x0 + dx, y0 + dy, x1 + dx, y1 + dy))
    if kind == "obstacles" and "area" in row:
        a = row["area"]
        new["area"] = [a[0] + dx, a[1] + dy, a[2] + dx, a[3] + dy]
    if kind == "boss":  # each gate: [column, first row, last row]
        new["gates"] = [[x + dx, a + dy, b + dy] for x, a, b in row.get("gates", [])]
    return new


# --- the selection -------------------------------------------------------------


_revisions = itertools.count(1)


@dataclass
class Selection:
    tiles: set = field(default_factory=set)  # cells
    water: set = field(default_factory=set)  # cells
    offgrid: set = field(default_factory=set)  # places in Document.offgrid
    marks: set = field(default_factory=set)  # (kind, place in its list)
    # Another number whenever something else is selected: what was worked out from it is old then
    revision: int = field(default_factory=lambda: next(_revisions), compare=False, repr=False)

    def __bool__(self) -> bool:
        return bool(self.tiles or self.water or self.offgrid or self.marks)

    def __len__(self) -> int:
        return len(self.tiles) + len(self.offgrid) + len(self.marks) + len(self.water - self.tiles)

    def clear(self) -> None:
        for part in (self.tiles, self.water, self.offgrid, self.marks):
            part.clear()
        self.revision = next(_revisions)

    def copy(self) -> "Selection":
        return Selection(set(self.tiles), set(self.water), set(self.offgrid), set(self.marks))

    def add(self, other: "Selection") -> None:
        self.tiles |= other.tiles
        self.water |= other.water
        self.offgrid |= other.offgrid
        self.marks |= other.marks
        self.revision = next(_revisions)

    def toggle(self, other: "Selection") -> None:
        """Shift click: what is in it goes out, what is not comes in."""
        if self.holds(other):
            self.tiles -= other.tiles
            self.offgrid -= other.offgrid
            self.marks -= other.marks
            self.water -= other.water
            self.revision = next(_revisions)
        else:
            self.add(other)

    def holds(self, other: "Selection") -> bool:
        return bool(other) and (
            other.tiles <= self.tiles
            and other.offgrid <= self.offgrid
            and other.marks <= self.marks
            and other.water <= self.water
        )

    def prune(self, doc: Document, lists: Iterable[str] = ()) -> None:
        """Forget what is not in the level any more. `lists`: those that got longer or shorter
        ("offgrid", a kind of marks), so that a place in them is something else now."""
        self.tiles = {c for c in self.tiles if doc.at(c) is not None}
        self.water &= set(doc.water)
        if "offgrid" in lists:
            self.offgrid = set()
        self.marks = {(kind, i) for kind, i in self.marks if kind not in lists}
        self.revision = next(_revisions)

    def bounds(self, doc: Document) -> tuple | None:
        """(x0, y0, x1, y1) in tiles, both ends in."""
        boxes = []
        for c in self.tiles:
            w, h = footprint(doc.at(c))
            boxes.append((c[0], c[1], c[0] + w - 1, c[1] + h - 1))
        boxes += [(x, y, x, y) for x, y in self.water]
        for i in self.offgrid:
            x, y = doc.offgrid[i]["pos"]
            tx, ty = int(x // TS), int(y // TS)
            boxes.append((tx, ty, tx, ty + TALL.get(doc.offgrid[i]["type"], 1) - 1))
        boxes += [box_of(kind, rows_of(doc, kind)[i]) for kind, i in self.marks]
        if not boxes:
            return None
        return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


def footprint(tile: dict | None) -> tuple:
    """How many tiles an object takes, right and down from its place."""
    if tile is None:
        return 1, 1
    if tile["type"] == MOVING_PLATFORM:
        return MovingPlatform(tile, TS).width_tiles, 1
    return 1, TALL.get(tile["type"], 1)


def in_box(doc: Document, box: tuple, marks: bool = True) -> Selection:
    """All that lies in the tiles x0..x1, y0..y1 (marks only if they lie in it as a whole)."""
    x0, y0, x1, y1 = box
    out = Selection()
    if (x1 - x0 + 1) * (y1 - y0 + 1) < len(doc.tiles):
        cells = [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
        out.tiles = {c for c in cells if doc.at(c) is not None}
    else:
        out.tiles = {c for c in map(cell_of, doc.tiles) if x0 <= c[0] <= x1 and y0 <= c[1] <= y1}
    out.water = {c for c in doc.water if x0 <= c[0] <= x1 and y0 <= c[1] <= y1}
    for i, tile in enumerate(doc.offgrid):
        tx, ty = tile["pos"][0] // TS, tile["pos"][1] // TS
        if x0 <= tx <= x1 and y0 <= ty <= y1:
            out.offgrid.add(i)
    if marks:
        for kind in MARKS:
            for i, row in enumerate(rows_of(doc, kind)):
                a, b, c, d = box_of(kind, row)
                if x0 <= a and y0 <= b and c <= x1 and d <= y1:
                    out.marks.add((kind, i))
    return out


def everything(doc: Document) -> Selection:
    return Selection(
        {cell_of(k) for k in doc.tiles},
        set(doc.water),
        set(range(len(doc.offgrid))),
        {(kind, i) for kind in MARKS for i in range(len(rows_of(doc, kind)))},
    )


def joined(doc: Document, cell: tuple) -> Selection:
    """The whole piece a tile belongs to: ground that hangs together (of any kind), or objects
    of its type side by side."""
    tile = doc.at(cell)
    if tile is None:
        return Selection()
    kinds = KINDS if tile["type"] in KINDS else {tile["type"]}
    seen, todo = {cell}, [cell]
    while todo:
        x, y = todo.pop()
        for near in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            other = doc.at(near) if near not in seen else None
            if other is not None and other["type"] in kinds:
                seen.add(near)
                todo.append(near)
    return Selection(tiles=seen)


# --- clips -----------------------------------------------------------------------


@dataclass
class Clip:
    """A piece of a level by itself: everything is measured from its top left tile."""

    tiles: dict = field(default_factory=dict)  # (dx, dy) -> tile
    water: dict = field(default_factory=dict)  # (dx, dy) -> flow
    offgrid: list = field(default_factory=list)  # tiles, `pos` in px
    marks: list = field(default_factory=list)  # (kind, row)
    air: set = field(default_factory=set)  # (dx, dy) that it empties: the inside of a room
    size: tuple = (0, 0)  # tiles
    name: str = ""
    serial: int = field(default_factory=lambda: next(_revisions), compare=False, repr=False)  # of its picture

    def __bool__(self) -> bool:
        return bool(self.tiles or self.water or self.offgrid or self.marks)

    # --- a stamp's file ---------------------------------------------------------
    def data(self) -> dict:
        """The clip as a small level."""
        data = map_format.empty_map(self.name or None)
        md = data["map_data"]
        md["tilemap"] = {f"{x};{y}": {**copy_tile(t), "pos": [x, y]} for (x, y), t in sorted(self.tiles.items())}
        md["offgrid"] = [copy_tile(t) for t in self.offgrid]
        if self.water:
            from scripts.water import water_to_rows

            md["water"] = water_to_rows(self.water)
        for kind, row in self.marks:
            if kind == "boss":
                md["boss"] = row
            else:
                md.setdefault(kind, []).append(row)
        return data

    @classmethod
    def of_data(cls, data: dict, name: str = "") -> "Clip":
        doc = Document(name or "clip", data, path=os.devnull)
        return take(doc, everything(doc), name)

    def save(self, name: str, directory: str = STAMPS_DIR) -> str:
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, f"{slug(name)}.json")
        map_format.save(path, self.data())
        return path


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "stamp"


def stamps(directory: str = STAMPS_DIR) -> dict[str, str]:
    """The stamps kept with the project: name -> file."""
    if not os.path.isdir(directory):
        return {}
    files = sorted(f for f in os.listdir(directory) if f.endswith(".json"))
    return {f[:-5]: os.path.join(directory, f) for f in files}


def load_stamp(path: str) -> Clip:
    name = os.path.splitext(os.path.basename(path))[0]
    return Clip.of_data(map_format.load(path), name)


def take(doc: Document, sel: Selection, name: str = "") -> Clip:
    """What is selected, as a piece by itself."""
    box = sel.bounds(doc)
    if box is None:
        return Clip()
    x0, y0 = box[0], box[1]
    out = Clip(size=(box[2] - x0 + 1, box[3] - y0 + 1), name=name)
    # in the order of the file, so that a copy has its objects in the same order
    for key, tile in doc.tiles.items():
        cell = cell_of(key)
        if cell in sel.tiles:
            out.tiles[(cell[0] - x0, cell[1] - y0)] = copy_tile(tile)
    out.water = {(x - x0, y - y0): doc.water[(x, y)] for x, y in sel.water}
    for i in sorted(sel.offgrid):
        tile = copy_tile(doc.offgrid[i])
        tile["pos"] = [tile["pos"][0] - x0 * TS, tile["pos"][1] - y0 * TS]
        out.offgrid.append(tile)
    out.marks = [(kind, shift_mark(kind, rows_of(doc, kind)[i], -x0, -y0)) for kind, i in sorted(sel.marks)]
    return out


def element_clip(el: Element, values: dict | None = None, tile: str = "stone", map_id=0) -> Clip:
    """An element made to measure (tools/worlds/elements.py), ready to be put into a level."""
    clip = Clip.of_data(el.make(values, tile, map_id), el.name)
    if el.clears:
        w, h = clip.size
        clip.air = {(x, y) for x in range(w) for y in range(h)} - set(clip.tiles)
    return clip


def for_copy(sel: Selection) -> Selection:
    """What of a selection there can be twice."""
    out = sel.copy()
    out.marks = {(kind, i) for kind, i in out.marks if kind not in NOT_COPIED}
    return out


def drop(doc: Document, clip: Clip, at: tuple) -> Selection:
    """Put a copy of the clip with its top left tile at `at` (inside a step); what is there now."""
    x0, y0 = at
    out = Selection()
    for dx, dy in clip.air:
        doc.put((x0 + dx, y0 + dy), None)
        doc.pour((x0 + dx, y0 + dy), None)
    for (dx, dy), tile in clip.tiles.items():
        cell = (x0 + dx, y0 + dy)
        doc.put(cell, copy_tile(tile))
        out.tiles.add(cell)
    for (dx, dy), flow in clip.water.items():
        cell = (x0 + dx, y0 + dy)
        doc.pour(cell, flow)
        out.water.add(cell)
    if clip.offgrid:
        rows = [copy_tile(t) for t in doc.offgrid]
        for tile in clip.offgrid:
            new = copy_tile(tile)
            new["pos"] = [tile["pos"][0] + x0 * TS, tile["pos"][1] + y0 * TS]
            out.offgrid.add(len(rows))
            rows.append(new)
        doc.set("offgrid", rows)
    for kind in {kind for kind, _row in clip.marks}:
        rows = rows_of(doc, kind) if kind != "boss" else []  # (there is one: this one takes his place)
        for row in [row for k, row in clip.marks if k == kind]:
            out.marks.add((kind, len(rows)))
            rows.append(shift_mark(kind, row, x0, y0))
        set_rows(doc, kind, rows)
    return out


def remove(doc: Document, sel: Selection) -> None:
    """Take what is selected out of the level (inside a step)."""
    for cell in sel.tiles:
        doc.put(cell, None)
    for cell in sel.water:
        doc.pour(cell, None)
    if sel.offgrid:
        doc.set("offgrid", [t for i, t in enumerate(doc.offgrid) if i not in sel.offgrid])
    for kind in {kind for kind, _i in sel.marks}:
        gone = {i for k, i in sel.marks if k == kind}
        set_rows(doc, kind, [row for i, row in enumerate(rows_of(doc, kind)) if i not in gone])


def move(doc: Document, sel: Selection, dx: int, dy: int) -> Selection:
    """Move what is selected by whole tiles (inside a step); the selection at its new place.
    What was under it before stays gone, what is under it now is replaced."""
    if not (dx or dy):
        return sel
    tiles = {c: copy_tile(doc.at(c)) for c in sel.tiles}
    water = {c: doc.water[c] for c in sel.water}
    for c in tiles:
        doc.put(c, None)
    for c in water:
        doc.pour(c, None)
    out = Selection(offgrid=set(sel.offgrid), marks=set(sel.marks))
    for (x, y), tile in tiles.items():
        doc.put((x + dx, y + dy), tile)
        out.tiles.add((x + dx, y + dy))
    for (x, y), flow in water.items():
        doc.pour((x + dx, y + dy), flow)
        out.water.add((x + dx, y + dy))
    doc.keep_order({c: (c[0] + dx, c[1] + dy) for c in tiles})
    if sel.offgrid:
        rows = [copy_tile(t) for t in doc.offgrid]
        for i in sel.offgrid:
            rows[i]["pos"] = [rows[i]["pos"][0] + dx * TS, rows[i]["pos"][1] + dy * TS]
        doc.set("offgrid", rows)
    for kind in {kind for kind, _i in sel.marks}:
        rows = rows_of(doc, kind)
        for i in [i for k, i in sel.marks if k == kind]:
            rows[i] = shift_mark(kind, rows[i], dx, dy)
        set_rows(doc, kind, rows)
    return out


def flipped_tile(tile: dict, axis: str) -> dict:
    """An object seen in the mirror: which way it faces and moves."""
    tile = copy_tile(tile)
    if tile["type"] in FACES:
        tile["variant"] = FACING_FLIP[axis].get(tile["variant"], tile["variant"])
    elif tile["type"] in (MOVING_PLATFORM, SAWBLADE):
        kind = MovingPlatform if tile["type"] == MOVING_PLATFORM else Sawblade
        el = kind(tile, TS)
        name, way = ("dx", el.dx_px) if axis == "x" else ("dy", el.dy_px)
        if way:
            tile[name] = -round(way / TS)
    return tile


def flip(clip: Clip, axis: str) -> Clip:
    """The clip mirrored: `axis` "x" left-right, "y" upside down."""
    w, h = clip.size
    out = Clip(size=clip.size, name=clip.name)

    def spot(x: int, y: int, sw: int = 1, sh: int = 1) -> tuple:
        """Where something `sw` x `sh` tiles big at x, y goes."""
        return (w - x - sw, y) if axis == "x" else (x, h - y - sh)

    shared = []  # a coin on the far end of a platform: in the mirror both begin in one cell
    for (x, y), tile in sorted(clip.tiles.items(), key=lambda item: footprint(item[1]) == (1, 1)):
        to = spot(x, y, *footprint(tile))
        if to in out.tiles:
            shared.append((to, tile))
        else:
            out.tiles[to] = flipped_tile(tile, axis)
    for (x, y), tile in shared:  # the small one goes to the next free cell above
        while (x, y) in out.tiles:
            y -= 1
        out.tiles[(x, y)] = flipped_tile(tile, axis)
    out.air = {spot(x, y) for x, y in clip.air}
    for (x, y), flow in clip.water.items():
        out.water[spot(x, y)] = FLOW_FLIP[axis].get(flow, flow)
    for tile in clip.offgrid:
        new = flipped_tile(tile, axis)
        x, y = tile["pos"]
        tall = TALL.get(tile["type"], 1) * TS
        new["pos"] = [w * TS - x - TS, y] if axis == "x" else [x, h * TS - y - tall]
        out.offgrid.append(new)
    for kind, row in clip.marks:
        x0, y0, x1, y1 = box_of(kind, row)
        nx, ny = spot(x0, y0, x1 - x0 + 1, y1 - y0 + 1)
        new = with_box(kind, row, (nx, ny, nx + x1 - x0, ny + y1 - y0))
        if kind == "obstacles" and "area" in row:
            a = row["area"]
            ax, ay = spot(a[0], a[1], a[2] - a[0] + 1, a[3] - a[1] + 1)
            new["area"] = [ax, ay, ax + a[2] - a[0], ay + a[3] - a[1]]
        if kind == "boss":
            gates = [(spot(x, a, 1, b - a + 1), b - a) for x, a, b in row.get("gates", [])]
            new["gates"] = sorted([x, y, y + tall] for (x, y), tall in gates)
        out.marks.append((kind, new))
    return out


__all__ = [
    "Clip",
    "MARKS",
    "Selection",
    "box_of",
    "drop",
    "element_clip",
    "everything",
    "flip",
    "footprint",
    "for_copy",
    "in_box",
    "joined",
    "load_stamp",
    "move",
    "remove",
    "rows_of",
    "set_rows",
    "shift_mark",
    "stamps",
    "take",
    "with_box",
]
