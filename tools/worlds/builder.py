"""Drawing a level by code.

A level's one source is its map file, data/maps/<id>.json; most of the time it is
drawn in the editor. `Level` is for what a program does better: a maze from a
seed, thirty pillars at a rhythm, a course measured to the pixel. It is a tile
grid plus spawners, enemies, coins, hazards, water and the intended route
(waypoints for tools/worlds/route.py), and the element helpers below stamp the
parametric building blocks the worlds are made of: wall-jump chimneys, zigzag
shafts, box stairs, pillar runs, dash gaps, low-ceiling corridors and mazes.
The editor offers the same helpers as its elements (tools/worlds/elements.py).

    lv = Level.open(26)           # the level as it is, with every edit of the editor
    lv.rect(410, 60, 430, 80)
    lv.save()                     # checked, then written back to its map file

`Level(id, ...)` starts an empty one; `save` never replaces a map it was not
opened from.
"""

from __future__ import annotations

import math
import os
import random
from collections import Counter, deque
from typing import Callable

from scripts.enemy_kinds import get_kind
from scripts.constants import PLATFORM_DEFAULT_WIDTH, PLATFORM_PERIOD, SAW_PERIOD, SPRING_VELOCITY
from scripts.hazards import (
    CRUMBLE,
    DOWN,
    FLAME_ON,
    FLAME_PERIOD,
    FLAMEJET,
    LEFT,
    MOVING_PLATFORM,
    RIGHT,
    SAWBLADE,
    SPIKES,
    SPRING,
    UP,
)
from scripts.item_blocks import ITEM_BLOCK, VARIANT_MYSTERY
from scripts import map_format
from scripts.autotile import variant_at
from scripts.water import water_from_rows, water_to_rows
from tools.worlds import roster
from tools.worlds.lint import STRUCTURE, errors, lint
from tools.worlds.mapfile import MAPS_DIR, MapLevel, map_path, route_from_json, route_to_json
from tools.worlds.physics import Terrain, terrain_of
from tools.worlds.planner import Waypoint

FACINGS = {"up": UP, "down": DOWN, "left": LEFT, "right": RIGHT}
# What a level holds in rows of its own, written to map_data under the same name
_ROWS = ("hints", "scenery", "obstacles", "parts", "notes")
CAST = -1  # spawner variant of an enemy whose kind the level's cast picks on save

# Water flows (scripts/water.py)
STILL, RIGHT, LEFT, UP, DOWN = range(5)


class Level:
    def __init__(self, map_id: int, tile: str, background: str | None = None, clouds: bool = True):
        self.map_id = map_id
        self.tile = tile  # default solid tile type
        self.background = background
        self.clouds = clouds
        self.solid: dict[tuple[int, int], str] = {}
        self.objects: dict[tuple[int, int], tuple[str, int]] = {}  # coins, spawners, flag, decor
        self.offgrid: list[dict] = []
        self.water_tiles: dict[tuple[int, int], int] = {}  # (x, y) -> flow
        self.route: list[Waypoint] = []
        self.spawn_tile: tuple[int, int] | None = None
        self.obstacles: list[dict] = []  # declared for the shortcut checker (tools/worlds/shortcuts.py)
        self.fixed: dict[tuple[int, int], dict] = {}  # solid tiles with their own variant (hazards), + fields
        self.object_fields: dict[tuple[int, int], dict] = {}  # extra fields for dynamic non-solid tiles
        self.hints: list[dict] = []  # control hints (scripts/hints.py)
        self.boss_spec: dict | None = None  # the level's boss (scripts/boss.py)
        self.scenery: list = []
        self.parts: list[dict] = []  # the named stretches of the level, for whoever edits it
        self.notes: list[dict] = []
        self.looks: dict[tuple[int, int], int] = {}  # ground tiles whose look was set by hand
        # Of a level opened from its map: what else the file holds, and the place of
        # each object in it (the game sets them up in that order)
        self.meta: dict = {}
        self.extras: dict = {}
        self.order: dict[tuple[int, int], int] = {}
        self.opened: str | None = None  # the file

    @classmethod
    def open(cls, map_id, maps_dir: str = MAPS_DIR) -> "Level":
        """The level as its map file has it, to be changed by code and saved again."""
        path = map_path(map_id, maps_dir)
        data = map_format.load(path)
        md = data["map_data"]
        meta = data["meta_data"]
        ground = Counter(t["type"] for t in md["tilemap"].values() if map_format.is_ground(t))
        tile = ground.most_common(1)[0][0] if ground else "stone"
        lv = cls(map_id, tile, meta.get("background"), meta.get("clouds", True))
        lv.opened, lv.meta = path, meta
        for i, t in enumerate(md["tilemap"].values()):
            xy = (int(t["pos"][0]), int(t["pos"][1]))
            fields = {k: v for k, v in t.items() if k not in ("type", "variant", "pos")}
            if map_format.is_ground(t):
                lv.solid[xy] = t["type"]
                continue
            lv.order[xy] = i
            if t["type"] in (CRUMBLE, FLAMEJET, ITEM_BLOCK):
                lv.solid[xy] = t["type"]
                lv.fixed[xy] = {"variant": t["variant"], **fields}
                continue
            lv.objects[xy] = (t["type"], t["variant"])
            if fields:
                lv.object_fields[xy] = fields
            if lv.objects[xy] == ("spawners", 0):
                lv.spawn_tile = xy
        for xy in lv.solid:
            look = md["tilemap"][f"{xy[0]};{xy[1]}"]["variant"]
            if xy not in lv.fixed and look != variant_at(lv.solid, *xy):
                lv.looks[xy] = look
        lv.offgrid = md["offgrid"]
        lv.water_tiles = water_from_rows(md.get("water", ()))
        lv.route = route_from_json(md.get("route"))
        lv.boss_spec = md.get("boss")
        for name in ("obstacles", "hints", "scenery", "parts", "notes"):
            setattr(lv, name, md.get(name, []))
        known = ("tilemap", "tile_size", "offgrid", "water", "route", "boss", *_ROWS)
        lv.extras = {k: v for k, v in md.items() if k not in known}
        return lv

    # --- terrain ---------------------------------------------------------
    def rect(self, x0, y0, x1, y1, t: str | None = None):
        """Fill tiles x0..x1, y0..y1 (inclusive) with solid `t`."""
        for x in range(min(x0, x1), max(x0, x1) + 1):
            for y in range(min(y0, y1), max(y0, y1) + 1):
                self.solid[(x, y)] = t or self.tile

    def carve(self, x0, y0, x1, y1):
        for x in range(min(x0, x1), max(x0, x1) + 1):
            for y in range(min(y0, y1), max(y0, y1) + 1):
                self.solid.pop((x, y), None)

    def fill(self, x0, y0, x1, y1, inside: Callable[[int, int], bool], t: str | None = None):
        """Rock on the tiles of a box where `inside(x, y)` is true: a ring, a slope, a shell."""
        for x in range(min(x0, x1), max(x0, x1) + 1):
            for y in range(min(y0, y1), max(y0, y1) + 1):
                if inside(x, y):
                    self.solid[(x, y)] = t or self.tile

    def sketch(self, x: int, y: int, art: str):
        """Draw a place as letters, its top left at (x, y). SKETCH says what they stand for;
        "." and a blank leave what is there, "x" clears it.

            lv.sketch(10, 20, '''
                ..o.o..
                .g...^.
                #######''')
        """
        rows = [row for row in art.split("\n") if row.strip()]
        indent = min(len(row) - len(row.lstrip()) for row in rows)
        for dy, row in enumerate(rows):
            for dx, sign in enumerate(row[indent:]):
                if sign in ". ":
                    continue
                if sign not in SKETCH:
                    raise ValueError(f"level {self.map_id}: {sign!r} is no sign of a sketch ({' '.join(SKETCH)})")
                self.solid.pop((x + dx, y + dy), None)
                self.objects.pop((x + dx, y + dy), None)
                SKETCH[sign](self, x + dx, y + dy)

    def is_solid(self, x, y) -> bool:
        return (x, y) in self.solid

    # --- water -----------------------------------------------------------
    def water(self, x0, y0, x1, y1, flow: int = STILL):
        """Flood tiles x0..x1, y0..y1 (inclusive). Rock inside it is flooded too:
        it never holds a swimmer, but it is drawn as under water."""
        for x in range(min(x0, x1), max(x0, x1) + 1):
            for y in range(min(y0, y1), max(y0, y1) + 1):
                self.water_tiles[(x, y)] = flow

    def drain(self, x0, y0, x1, y1):
        """Take the water out of tiles x0..x1, y0..y1: an air pocket. Air stays
        only under rock with rock beside it, water under it (the lint's rule "water")."""
        for x in range(min(x0, x1), max(x0, x1) + 1):
            for y in range(min(y0, y1), max(y0, y1) + 1):
                self.water_tiles.pop((x, y), None)

    # --- objects ---------------------------------------------------------
    def _obj(self, x, y, kind, variant=0):
        if (x, y) in self.solid:
            raise ValueError(f"level {self.map_id}: {kind} at {(x, y)} inside solid tile")
        self.objects[(x, y)] = (kind, variant)

    def spawn(self, x, y):
        """Player start; (x, y) is the air tile directly above the ground."""
        self._obj(x, y, "spawners", 0)
        self.spawn_tile = (x, y)

    def enemy(self, x, y, kind: str | None = None):
        """An enemy standing on air tile (x, y). `kind` (scripts/enemy_kinds.py):
        gunner, patrol, turret, chaser or jumper; None lets the level's cast
        pick one for the spot (tools/worlds/roster.py)."""
        self._obj(x, y, "spawners", CAST if kind is None else get_kind(kind).variant)

    # --- hazards (scripts/hazards.py) -------------------------------------
    def spikes(self, x0, y, x1=None, facing: str = "up"):
        """Spikes on tiles x0..x1 of row y (air tiles), points to `facing`:
        "up" on the ground below, "down" under the ceiling above, "left" /
        "right" on the wall to the right / left of the tile."""
        for x in range(min(x0, x1 if x1 is not None else x0), max(x0, x1 if x1 is not None else x0) + 1):
            self._obj(x, y, SPIKES, FACINGS[facing])

    def crumble(self, x0, y, x1=None):
        """Crumbling blocks on tiles x0..x1 of row y: solid until a player has
        stood on one for CRUMBLE_DELAY frames."""
        for x in range(min(x0, x1 if x1 is not None else x0), max(x0, x1 if x1 is not None else x0) + 1):
            self.solid[(x, y)] = CRUMBLE
            self.fixed[(x, y)] = {"variant": 0}

    def item_block(self, x, y):
        """A mystery item block (scripts/item_blocks.py) at (x, y). Most levels get
        theirs from tools/worlds/item_blocks.py instead."""
        self.solid[(x, y)] = ITEM_BLOCK
        self.fixed[(x, y)] = {"variant": VARIANT_MYSTERY}

    def flamejet(self, x, y, facing: str = "up", period: int = FLAME_PERIOD, on: int = FLAME_ON, phase: int = 0):
        """A flame jet nozzle (a solid block) at (x, y) firing `facing` for
        `on` of every `period` frames, `phase` frames ahead of the beat."""
        if not 0 < on < period:
            raise ValueError(f"level {self.map_id}: flame jet at {(x, y)}: on {on} must lie in 1..period-1")
        self.solid[(x, y)] = FLAMEJET
        self.fixed[(x, y)] = {"variant": FACINGS[facing], "period": period, "on": on, "phase": phase}

    def moving_platform(
        self,
        x: int,
        y: int,
        dx: float = 4,
        dy: float = 0,
        width: int = PLATFORM_DEFAULT_WIDTH,
        period: int = PLATFORM_PERIOD,
        phase: int = 0,
        motion: str = "sine",
    ):
        """Deterministic moving platform starting at tile (x, y), oscillating by (dx, dy) tiles."""
        variant = 0 if dy == 0 else (1 if dx == 0 else 2)
        self._obj(x, y, MOVING_PLATFORM, variant)
        self.object_fields[(x, y)] = {
            "dx": dx,
            "dy": dy,
            "width": width,
            "period": period,
            "phase": phase,
            "motion": motion,
        }

    def sawblade(
        self,
        x: int,
        y: int,
        dx: float = 4,
        dy: float = 0,
        period: int = SAW_PERIOD,
        phase: int = 0,
        motion: str = "sine",
    ):
        """Deterministic patrolling sawblade starting at tile (x, y), sweeping (dx, dy) tiles."""
        if dx == 0 and dy == 0:
            variant = 2
        elif dy == 0:
            variant = 0
        elif dx == 0:
            variant = 1
        else:
            variant = 3
        self._obj(x, y, SAWBLADE, variant)
        self.object_fields[(x, y)] = {"dx": dx, "dy": dy, "period": period, "phase": phase, "motion": motion}

    def spring(self, x: int, y: int, facing: str = "up", power: float = abs(SPRING_VELOCITY)):
        """Kinetic spring launch pad on air tile (x, y) facing 'up', 'down', 'left', or 'right'."""
        self._obj(x, y, SPRING, FACINGS[facing])
        if power != abs(SPRING_VELOCITY):
            self.object_fields[(x, y)] = {"power": power}

    def coin(self, x, y):
        self._obj(x, y, "coin", 0)

    def coins(self, x0, y, x1, step=1):
        """A row of coins; tiles that are already solid are left out."""
        for x in range(x0, x1 + 1, step):
            if (x, y) not in self.solid:
                self.coin(x, y)

    def heart(self, x, y):
        """A heart pickup (one life back) on air tile (x, y); tools/worlds/hearts.py
        places them along the route by the danger on it."""
        self._obj(x, y, "heart", 0)

    def flag(self, x, y):
        self._obj(x, y, "flag", 0)

    def checkpoint(self, x, y):
        """Checkpoint banner (scripts/checkpoints.py) standing on the ground under
        air tile (x, y): a player who touches it respawns at (x, y). Offgrid, as
        its banner is two tiles tall. One per level, halfway, where every route
        passes; the player has P on top."""
        for t in ((x, y), (x, y - 1)):
            if t in self.solid:
                raise ValueError(f"level {self.map_id}: checkpoint at {(x, y)} overlaps solid tile {t}")
        self.offgrid.append({"type": "checkpoint", "variant": 0, "pos": [x * 16, (y - 1) * 16]})

    def hint(self, x0, y0, x1, y1, text: str):
        """A control hint (scripts/hints.py): while the player is in tiles
        x0..x1, y0..y1 the HUD shows the string `text` of data/strings.json."""
        self.hints.append({"box": [x0, y0, x1, y1], "text": text})

    def boss(self, kind: str, arena: tuple, way_in: tuple, way_out: tuple):
        """A boss (scripts/boss.py) in the hall of air tiles `arena` (x0, y0, x1, y1),
        its gates each a column of air tiles (x, y0, y1) in the hall's walls."""
        x0, y0, x1, y1 = arena
        for x, top, bottom in (way_in, way_out):
            if any((x, y) in self.solid for y in range(top, bottom + 1)):
                raise ValueError(f"level {self.map_id}: gate at column {x} inside solid tiles")
        if any((x, y1 + 1) not in self.solid for x in range(x0, x1 + 1)):
            raise ValueError(f"level {self.map_id}: the hall {arena} has a hole in its floor")
        self.boss_spec = {"kind": kind, "arena": list(arena), "gates": [list(way_in), list(way_out)]}

    def stand(self, sprite: str, x: int, ground: int):
        """Scenery behind the level: data/images/shrine/`sprite`.png, its middle
        over column `x`, its foot on the ground tile in row `ground`."""
        if (x, ground) not in self.solid:
            raise ValueError(f"level {self.map_id}: scenery {sprite} at column {x} stands on nothing")
        self.scenery.append([sprite, x, ground])

    def wp(self, x0, y0, x1=None, y1=None, ground=False, label="", guide=False):
        """Next route waypoint: the hitbox center must enter tiles x0..x1, y0..y1.
        `guide`: there only so the planner gets through, not a stop of the design."""
        self.route.append(Waypoint(x0, y0, x0 if x1 is None else x1, y0 if y1 is None else y1, ground, label, guide))

    def obstacle(
        self, label: str, x0: int, y0: int, x1: int, y1: int, before: str, after: str, margin: int = 6, area=None
    ):
        """Declare an obstacle for the shortcut checker: the way from waypoint
        `before` to waypoint `after` (labels) is meant to lead through tiles
        x0..x1, y0..y1 and nowhere else. The checker blocks the designed route's
        trail there and searches for another way within `area` (x0, y0, x1, y1;
        by default the box widened by `margin` tiles): found (proven), none
        (refuted), or the budget ran out (not proven)."""
        self.obstacles.append(
            {"label": label, "box": (x0, y0, x1, y1), "before": before, "after": after, "margin": margin, "area": area}
        )

    def part(self, x0: int, y0: int, x1: int, y1: int, name: str):
        """Name a stretch of the level: the editor shows it and jumps to it."""
        self.parts.append({"at": [x0, y0, x1, y1], "name": name})

    def about(self, *lines: str):
        """The idea of the level, for whoever works on it next (the editor's Level tab)."""
        self.extras["about"] = list(lines)

    def note(self, x0: int, y0: int, x1: int, y1: int, text: str):
        """A note on the map for whoever edits the level next."""
        self.notes.append({"at": [x0, y0, x1, y1], "text": text})

    # --- export ----------------------------------------------------------
    def data(self) -> dict:
        """The map as it is held in memory (scripts/map_format.py), as far as it is drawn."""
        clash = sorted(set(self.objects) & set(self.solid))
        if clash:  # an object placed first, a solid stamped over it later
            raise ValueError(f"level {self.map_id}: objects inside solid tiles at {clash}")
        tilemap = {}
        for (x, y), t in self.solid.items():
            fixed = self.fixed.get((x, y))
            if fixed is not None and t in (CRUMBLE, FLAMEJET, ITEM_BLOCK):
                tilemap[f"{x};{y}"] = {"type": t, "variant": fixed["variant"], "pos": [x, y], **fixed}
                continue
            look = self.looks.get((x, y), variant_at(self.solid, x, y))
            tilemap[f"{x};{y}"] = {"type": t, "variant": look, "pos": [x, y]}
        in_water = (lambda x, y: (x, y) in self.water_tiles) if self.water_tiles else None
        for (x, y), (kind, variant) in self.objects.items():
            if kind == "spawners" and variant == CAST:
                variant = get_kind(roster.cast(self.map_id, self.is_solid, x, y, in_water=in_water)).variant
            entry = {"type": kind, "variant": variant, "pos": [x, y]}
            extra = self.object_fields.get((x, y))
            if extra:
                entry.update(extra)
            tilemap[f"{x};{y}"] = entry
        if self.order:  # an opened map: its objects keep their places, new ones come after them
            last = max(self.order.values()) + 1
            place = {f"{x};{y}": i for (x, y), i in self.order.items()}
            tilemap = dict(sorted(tilemap.items(), key=lambda item: place.get(item[0], last)))
        meta = {**self.meta, "map": self.map_id, "version": map_format.SCHEMA}
        for key, value, usual in (("background", self.background, None), ("clouds", self.clouds, True)):
            meta.pop(key, None)
            if value != usual:
                meta[key] = value
        map_data = {**self.extras, "tilemap": tilemap, "tile_size": 16, "offgrid": self.offgrid}
        rows = {name: getattr(self, name) for name in _ROWS}
        for key, value in {
            "water": water_to_rows(self.water_tiles),
            "route": route_to_json(self.route),  # for the planner (tools/worlds/mapfile.py)
            "boss": self.boss_spec,
            **rows,
        }.items():
            if value:
                map_data[key] = value
        return {"meta_data": meta, "entities_data": {"players": [], "enemies": []}, "map_data": map_data}

    def to_json(self) -> dict:
        """The finished map, as `data` gives it. Raises ValueError if it breaks a rule every
        map keeps at any time (tools/worlds/lint.py STRUCTURE)."""
        data = self.data()
        broken = [str(f) for f in errors(lint(MapLevel(self.map_id, data), rules=STRUCTURE))]
        if broken:
            raise ValueError(f"level {self.map_id}: " + "; ".join(broken[:12]))
        return data

    def save(self, maps_dir: str = MAPS_DIR, overwrite: bool = False) -> str:
        """Check the level and write its map file. An existing map is only replaced by a
        level opened from it, so that no edit is lost, or with `overwrite`."""
        path = map_path(self.map_id, maps_dir)
        data = self.to_json()  # checks first: a failed check leaves the old map in place
        if os.path.exists(path) and path != self.opened and not overwrite:
            raise FileExistsError(f"{path} exists: change it with Level.open({self.map_id!r})")
        map_format.save(path, data)
        self.opened = path
        return path

    def solids(self) -> Terrain:
        tiles = [
            {"type": kind, "variant": variant, "pos": [x, y], **self.object_fields.get((x, y), {})}
            for (x, y), (kind, variant) in self.objects.items()
        ]
        tiles += [{"type": self.solid[xy], "pos": list(xy), **fields} for xy, fields in self.fixed.items()]
        return terrain_of(self.solid, dict(self.water_tiles), tiles)

    def stats(self) -> dict:
        xs = [x for x, _ in self.solid]
        ys = [y for _, y in self.solid]
        kinds = [k for k, _v in self.objects.values()]
        enemies = sum(1 for k, v in self.objects.values() if k == "spawners" and v != 0)
        return {
            "size": (max(xs) - min(xs) + 1, max(ys) - min(ys) + 1),
            "tiles": len(self.solid),
            "enemies": enemies,
            "coins": kinds.count("coin"),
            "waypoints": len(self.route),
        }


# --- elements ------------------------------------------------------------------
# All take tile coordinates. "floor y" = the solid row the player stands on.


# The letters of Level.sketch, the same as `craft rows` prints (tools/worlds/craft.py)
SKETCH: dict[str, Callable] = {
    "x": lambda lv, x, y: None,
    "#": lambda lv, x, y: lv.rect(x, y, x, y),
    "%": lambda lv, x, y: lv.crumble(x, y),
    "?": lambda lv, x, y: lv.item_block(x, y),
    "~": lambda lv, x, y: lv.water(x, y, x, y),
    "^": lambda lv, x, y: lv.spikes(x, y, facing="up"),
    "v": lambda lv, x, y: lv.spikes(x, y, facing="down"),
    "<": lambda lv, x, y: lv.spikes(x, y, facing="left"),
    ">": lambda lv, x, y: lv.spikes(x, y, facing="right"),
    "n": lambda lv, x, y: lv.spring(x, y),
    "o": lambda lv, x, y: lv.coin(x, y),
    "h": lambda lv, x, y: lv.heart(x, y),
    "S": lambda lv, x, y: lv.spawn(x, y),
    "F": lambda lv, x, y: lv.flag(x, y),
    "B": lambda lv, x, y: lv.checkpoint(x, y),
    "g": lambda lv, x, y: lv.enemy(x, y, "gunner"),
    "p": lambda lv, x, y: lv.enemy(x, y, "patrol"),
    "t": lambda lv, x, y: lv.enemy(x, y, "turret"),
    "c": lambda lv, x, y: lv.enemy(x, y, "chaser"),
    "j": lambda lv, x, y: lv.enemy(x, y, "jumper"),
    "r": lambda lv, x, y: lv.enemy(x, y, "thrower"),
}


def chimney(lv: Level, x_left: int, inner: int, y_bottom: int, height: int, t=None, ledges=()):
    """Two walls with `inner` tiles of air between them, rising `height` tiles
    above floor row `y_bottom` (walls x_left and x_left+inner+1). `ledges` are
    (side, y) rest notches: 1-tile ledges sticking into the shaft."""
    xr = x_left + inner + 1
    lv.rect(x_left, y_bottom - height, x_left, y_bottom, t)
    lv.rect(xr, y_bottom - height, xr, y_bottom, t)
    for side, y in ledges:
        lv.rect(x_left + 1 if side < 0 else xr - 1, y, x_left + 1 if side < 0 else xr - 1, y, t)


def rooted_island(lv: Level, x0: int, x1: int, top: int, bottom: int, taper: int = 3, t=None, seed: int = 0):
    """Solid ground x0..x1 from row `top` down to `bottom`, and under it a
    rounded root up to `taper` rows deep: deepest in the middle, a little
    uneven (seeded), never stepping more than one row between neighbours."""
    lv.rect(x0, top, x1, bottom, t)
    if taper <= 0:
        return
    rng = random.Random(seed)
    w = x1 - x0 + 1
    noise = [rng.uniform(-0.8, 0.8) for _ in range(w + 2)]
    depth = []
    for i in range(w):
        u = (i + 0.5) / w
        bump = (noise[i] + noise[i + 1] + noise[i + 2]) / 3  # smoothed: no one-tile teeth
        depth.append(max(0, min(taper, round(taper * math.sin(math.pi * u) ** 0.6 + bump))))
    # a lone column deeper (or shallower) than both neighbours becomes a tooth: level it
    for i in range(1, w - 1):
        if depth[i] > max(depth[i - 1], depth[i + 1]) or depth[i] < min(depth[i - 1], depth[i + 1]):
            depth[i] = depth[i - 1]
    for i, d in enumerate(depth):
        if d:
            lv.rect(x0 + i, bottom + 1, x0 + i, bottom + d, t)


def pillar(lv: Level, x: int, y_top: int, y_bottom: int, w: int = 1, t=None):
    lv.rect(x, y_top, x + w - 1, y_bottom, t)


def box(lv: Level, x: int, y: int, w: int = 2, h: int = 2, t=None):
    """Solid box with its top-left tile at (x, y)."""
    lv.rect(x, y, x + w - 1, y + h - 1, t)


def maze_cells(cols: int, rows: int, seed: int, start=(0, 0)):
    """Perfect maze (recursive backtracker). Returns the set of open edges
    between cells as frozensets {(c, r), (c2, r2)}."""
    rng = random.Random(seed)
    seen = {start}
    stack = [start]
    edges = set()
    while stack:
        c, r = stack[-1]
        nbrs = [(c + dc, r + dr) for dc, dr in ((1, 0), (-1, 0), (0, 1), (0, -1))]
        nbrs = [n for n in nbrs if 0 <= n[0] < cols and 0 <= n[1] < rows and n not in seen]
        if not nbrs:
            stack.pop()
            continue
        n = rng.choice(nbrs)
        edges.add(frozenset(((c, r), n)))
        seen.add(n)
        stack.append(n)
    return edges


def maze_path(edges, a, b):
    """Cell path a -> b through the maze (BFS)."""
    adj: dict = {}
    for e in edges:
        p, q = tuple(e)
        adj.setdefault(p, []).append(q)
        adj.setdefault(q, []).append(p)
    prev = {a: None}
    dq = deque([a])
    while dq:
        cur = dq.popleft()
        if cur == b:
            break
        for n in adj.get(cur, []):
            if n not in prev:
                prev[n] = cur
                dq.append(n)
    path = []
    cur = b
    while cur is not None:
        path.append(cur)
        cur = prev[cur]
    return path[::-1]


class Maze:
    """Labyrinth carved into solid rock.

    Cells sit on a grid with pitch (dx, dy). Each cell is a `cw` x `ch` room
    (air); horizontal edges are corridors `ch` tall, vertical edges are shafts
    `cw` wide (wall-jump chimneys going up, drops going down). Rock fills
    everything else inside the maze's bounding box plus a `border`.
    """

    def __init__(
        self,
        lv: Level,
        x0: int,
        y0: int,
        cols: int,
        rows: int,
        seed: int,
        dx: int = 8,
        dy: int = 6,
        cw: int = 3,
        ch: int = 3,
        border: int = 2,
        t=None,
        extra_edges: int = 0,
        start=(0, 0),
    ):
        self.lv, self.x0, self.y0 = lv, x0, y0
        self.cols, self.rows, self.dx, self.dy, self.cw, self.ch = cols, rows, dx, dy, cw, ch
        self.edges = maze_cells(cols, rows, seed, start)
        rng = random.Random(seed + 1)
        # A few loops make it a labyrinth with choices instead of a single tree
        tries = 0
        while extra_edges > 0 and tries < 500:
            tries += 1
            c, r = rng.randrange(cols), rng.randrange(rows)
            dc, dr = rng.choice(((1, 0), (0, 1)))
            n = (c + dc, r + dr)
            if n[0] < cols and n[1] < rows:
                e = frozenset(((c, r), n))
                if e not in self.edges:
                    self.edges.add(e)
                    extra_edges -= 1
        w = (cols - 1) * dx + cw
        h = (rows - 1) * dy + ch
        self.bounds = (x0 - border, y0 - border, x0 + w - 1 + border, y0 + h - 1 + border)
        lv.rect(*self.bounds, t)
        for c in range(cols):
            for r in range(rows):
                cx, cy = self.cell_xy(c, r)
                lv.carve(cx, cy, cx + cw - 1, cy + ch - 1)
        for e in self.edges:
            (c1, r1), (c2, r2) = sorted(e)
            ax, ay = self.cell_xy(c1, r1)
            bx, by = self.cell_xy(c2, r2)
            if r1 == r2:  # corridor
                lv.carve(ax + cw, ay, bx - 1, ay + ch - 1)
            else:  # shaft
                lv.carve(ax, ay + ch, ax + cw - 1, by - 1)

    def cell_xy(self, c: int, r: int):
        return self.x0 + c * self.dx, self.y0 + r * self.dy

    def floor_y(self, c: int, r: int) -> int:
        """Row of the floor tiles under cell (c, r)."""
        return self.y0 + r * self.dy + self.ch

    def open_to(self, c, r, side: str):
        """Open the maze wall next to cell (c, r) on `side` ('left'/'right'/'up'/'down')."""
        cx, cy = self.cell_xy(c, r)
        x0, y0, x1, y1 = self.bounds
        if side == "left":
            self.lv.carve(x0, cy, cx - 1, cy + self.ch - 1)
        elif side == "right":
            self.lv.carve(cx + self.cw, cy, x1, cy + self.ch - 1)
        elif side == "up":
            self.lv.carve(cx, y0, cx + self.cw - 1, cy - 1)
        elif side == "down":
            self.lv.carve(cx, cy + self.ch, cx + self.cw - 1, y1)

    def route(self, a, b, coins=True, skip=()):
        """Add waypoints through the maze from cell a to cell b, with a coin
        trail along the way. `skip`: cells that get no waypoint (the planner
        finds its own way through them: cells a player only passes, where
        letting go of the keys does not come to rest)."""
        for c, r in maze_path(self.edges, a, b):
            cx, cy = self.cell_xy(c, r)
            if (c, r) not in skip:
                self.lv.wp(cx, cy, cx + self.cw - 1, cy + self.ch - 1, label=f"maze {c},{r}")
            if coins and (cx + 1, cy) not in self.lv.objects:
                self.lv.coin(cx + 1, cy)

    def vent(self, c: int, r: int, period: int = FLAME_PERIOD, on: int = FLAME_ON, phase: int = 0) -> bool:
        """A flame jet in the ceiling over the middle of cell (c, r), burning
        down to its floor on a beat. Left out (False) where the ceiling is open
        (a shaft) or an enemy stands in the flame."""
        x, y = self.cell_xy(c, r)
        x += self.cw // 2
        if not (self.lv.is_solid(x, y - 1) and self.lv.is_solid(x, y - 2)):
            return False
        if any(self.lv.objects.get((x, yy), ("",))[0] == "spawners" for yy in range(y, y + self.ch)):
            return False
        self.lv.flamejet(x, y - 1, "down", period, on, phase)
        return True

    def vents(self, a, b, count: int = 3, period: int = FLAME_PERIOD, on: int = FLAME_ON, phases=None) -> list:
        """Up to `count` vents (see vent) spread over the cells of the way from
        cell a to cell b, its ends left out; `phases`: one per vent. Returns
        the cells that got one."""
        path = maze_path(self.edges, a, b)[1:-1]
        placed: list = []
        if not path:
            return placed
        step = max(1, len(path) // count)
        order = path[step // 2 :: step] + [p for i, p in enumerate(path) if (i - step // 2) % step]
        for c, r in order:
            if len(placed) == count:
                break
            if any(abs(c - pc) + abs(r - pr) < 2 for pc, pr in placed):
                continue
            phase = phases[len(placed)] if phases else 40 * len(placed)
            if self.vent(c, r, period, on, phase):
                placed.append((c, r))
        return placed

    def dead_ends(self):
        deg: dict = {}
        for e in self.edges:
            for p in e:
                deg[p] = deg.get(p, 0) + 1
        return [p for p, d in deg.items() if d == 1]


def zigzag(lv: Level, x_left: int, y_bottom: int, sections: int, height: int, inner: int, offset: int, label="zigzag"):
    """Wall-jump shaft of `sections` pieces `height` tall, each shifted by
    `offset` tiles (alternately right and left), carved into rock. Every
    shift leaves a ledge to stand on (and reset the air time); the route
    stops on each of them."""
    x, y = x_left, y_bottom
    for i in range(sections):
        lv.carve(x, y - height + 1, x + inner - 1, y)
        if i % 2 == 1:  # shifted right: ledge on its right side
            lv.wp(x + inner - offset, y, x + inner - 1, y, ground=True, label=f"{label} ledge {i}")
        elif i > 0:
            lv.wp(x, y, x + offset - 1, y, ground=True, label=f"{label} ledge {i}")
        y -= height
        x += offset if i % 2 == 0 else -offset
    return x - (offset if (sections - 1) % 2 == 0 else -offset), y + height


def perforate(lv: Level, x: int, y_top: int, y_bottom: int, solid: int = 2, gap: int = 1):
    """Punch through-holes into a 1-thick wall column: `solid` rows of wall,
    then `gap` rows open, from the bottom up. Wall slides break at every
    hole, so a climb against it needs well-timed wall jumps."""
    y = y_bottom - solid
    while y - gap + 1 > y_top:
        lv.carve(x, y - gap + 1, x, y)
        y -= solid + gap


def pillar_run(lv: Level, pillars, bottom: int, t=None, label="pillar"):
    """1-wide pillars over the void: (x, top) each, with a coin above and a
    route stop on every top."""
    for x, top in pillars:
        pillar(lv, x, top, bottom, t=t)
        lv.coin(x, top - 2)
        lv.wp(x, top - 1, ground=True, label=f"{label} {x}")


def crate_chain(lv: Level, crates, t=None, label="crate"):
    """Floating crates (x, top, width), one tile thick, a route stop on each."""
    for x, top, w in crates:
        box(lv, x, top, w, 1, t=t)
        lv.coin(x, top - 2)
        lv.wp(x, top - 1, x + w - 1, top - 1, ground=True, label=f"{label} {x}")


def holed_chimney(
    lv: Level, x_left: int, inner: int, y_top: int, floor: int, rests=(), t=None, label="chimney", top=True
):
    """Wall-jump chimney between two 1-thick walls full of holes, standing on
    floor row `floor`. The left wall leaves a 3-row gap at the bottom to crawl
    in. `rests` are (side, row) 1-tile ledges (side -1 = left wall). `top`: a
    waypoint over the walls' tops (leave it out where the next stop beyond the
    top is all the planner needs)."""
    xr = x_left + inner + 1
    lv.rect(x_left, y_top, x_left, floor - 4, t)
    lv.rect(xr, y_top, xr, floor - 1, t)
    perforate(lv, x_left, y_top + 1, floor - 6, solid=2, gap=1)
    perforate(lv, xr, y_top + 1, floor - 6, solid=2, gap=1)
    lv.wp(x_left + 1, floor - 3, xr - 1, floor - 1, ground=True, label=f"{label} base")
    for side, row in sorted(rests, key=lambda r: -r[1]):
        x = x_left + 1 if side < 0 else xr - 1
        lv.rect(x, row, x, row, t)
        lv.wp(x, row - 1, ground=True, label=f"{label} rest {row}")
        lv.coin(x_left + 1 + inner // 2, row - 3)
    if top:
        lv.wp(x_left, y_top - 1, xr, y_top - 1, label=f"{label} top")


def dunes(lv: Level, x0: int, x1: int, base: int, amp: float, period: float, bottom: int, phase=0.0, t=None):
    """Rolling surface from x0 to x1 around row `base`, solid down to `bottom`.
    Returns {x: surface row}."""
    tops = {}
    for x in range(x0, x1 + 1):
        top = base - round(amp * (math.sin((x + phase) / period) + 0.5 * math.sin((x + phase) / (period * 0.37))))
        lv.rect(x, top, x, bottom, t)
        tops[x] = top
    return tops
