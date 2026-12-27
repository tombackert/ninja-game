"""Which enemy kind stands where: the cast of a level's enemies.

A level's difficulty comes from its enemy kinds (scripts/enemy_kinds.py), not
from the level number: a gunner fires the same in level 40 as in level 1. As
in Super Mario Bros., the campaign brings in the kinds one by one and later
levels mix in the harder ones more often. That is this file:

- `INTRO`: the first campaign stage each kind appears in.
- `MIX`: the share of each kind on open ground, by campaign band.
- The spot's geometry filters which kinds can stand there before rolling:
  - on a ledge too short to walk (`SHORT` tiles or less): a stand-still turret;
  - under water: a stationary turret (no hopping frogs, running chasers, or
    arcing star throwers underwater);
  - a jumper needs `JUMPER_RUN` tiles of floor and `JUMPER_HEADROOM` of clear
    air above its hop span;
  - a chaser needs `CHASER_RUN` tiles of open runway (so it actually chases
    instead of immediately camping an edge) and `CHASER_HEADROOM` overhead;
  - a thrower needs `THROWER_RUN` tiles to pace and `THROWER_HEADROOM` of air
    above its spawn and surrounding arc (never under low ceilings).

The pick per spawner is a hash of the level and the spot, so it is the same
every time. In the editor and in code (`Level.enemy(x, y)`) an enemy placed
without a kind gets the one cast for its spot; where the design needs another
one, it is named (`Level.enemy(x, y, "turret")`).

    python -m tools.worlds.roster 41,1-10            # prints each level's cast
    python -m tools.worlds.roster 43 --apply         # casts every enemy of a level anew

`--apply` rewrites all enemy kinds in data/maps/<id>.json, also those chosen by hand.
"""

from __future__ import annotations

import argparse
import collections
import os
import zlib

from scripts import map_format
from scripts.enemy_kinds import ENEMY_VARIANTS, KINDS
from scripts.level_info import campaign_order
from scripts.tilemap import PHYSICS_TILES
from scripts.water import water_from_rows

FIRST_LEVELS = range(41)  # the campaign the stages were made for, in the order of the ids
INTRO = {"patrol": 0, "gunner": 1, "turret": 3, "jumper": 6, "chaser": 9, "thrower": 13}

# (first campaign stage of the band, {kind: share}); kinds not yet introduced drop out
MIX = [
    (0, {"patrol": 0.55, "gunner": 0.45}),
    (3, {"patrol": 0.40, "gunner": 0.40, "turret": 0.20}),
    (6, {"patrol": 0.30, "gunner": 0.34, "turret": 0.16, "jumper": 0.20}),
    (9, {"patrol": 0.24, "gunner": 0.28, "turret": 0.16, "jumper": 0.14, "chaser": 0.18}),
    (13, {"patrol": 0.18, "gunner": 0.24, "turret": 0.16, "jumper": 0.14, "chaser": 0.14, "thrower": 0.14}),
    (21, {"patrol": 0.12, "gunner": 0.22, "turret": 0.18, "jumper": 0.14, "chaser": 0.16, "thrower": 0.18}),
    (26, {"patrol": 0.08, "gunner": 0.20, "turret": 0.20, "jumper": 0.16, "chaser": 0.18, "thrower": 0.18}),
]

SHORT = 2  # tiles of walkable ground: a turret's spot
JUMPER_RUN = 5
JUMPER_HEADROOM = 3
CHASER_RUN = 8  # enough runway for a real chase without immediate edge-camping
CHASER_HEADROOM = 2
THROWER_RUN = 4
THROWER_HEADROOM = 4  # clear overhead so the high star arc never hits a low ceiling
THROWER_SIDE_HEADROOM = 3  # minimum headroom across x-2..x+2
RUN_LIMIT = 12  # tiles counted to either side


def stage_of(level) -> int:
    """How far into the campaign `level` is played, as the stage of INTRO and MIX: levels
    0-40 are their own stage, a level added since has that of the one it comes after
    (41 follows 0, 42 follows 8)."""
    if level in FIRST_LEVELS or level not in (order := campaign_order()):
        return level if isinstance(level, int) else FIRST_LEVELS[-1]
    return next((lvl for lvl in reversed(order[: order.index(level)]) if lvl in FIRST_LEVELS), 0)


def mix_for(level: int) -> dict:
    stage = stage_of(level)
    mix = MIX[0][1]
    for first, shares in MIX:
        if stage >= first:
            mix = shares
    return {k: v for k, v in mix.items() if INTRO[k] <= stage}


def _unit(level: int, x: int, y: int) -> float:
    """A stable number in [0, 1) for this spot."""
    return zlib.crc32(f"{level}:{x}:{y}".encode()) / 2**32


def ground_run(is_solid, x: int, y: int) -> int:
    """Tiles of walkable ground through (x, y): air on row y with solid under it."""
    n = 1
    for step in (-1, 1):
        tx = x + step
        while abs(tx - x) <= RUN_LIMIT and not is_solid(tx, y) and is_solid(tx, y + 1):
            n += 1
            tx += step
    return n


def headroom(is_solid, x: int, y: int, limit: int = 6) -> int:
    n = 0
    while n < limit and not is_solid(x, y - 1 - n):
        n += 1
    return n


def span_headroom(is_solid, x: int, y: int, radius: int, limit: int = 6) -> int:
    """Minimum headroom across walkable columns within `radius` of x."""
    rooms = [headroom(is_solid, x, y, limit)]
    for dx in range(-radius, radius + 1):
        if dx == 0:
            continue
        if not is_solid(x + dx, y):
            rooms.append(headroom(is_solid, x + dx, y, limit))
    return min(rooms)


def fits(kind: str, run: int, room: int, *, side_room: int | None = None, near_room: int | None = None) -> bool:
    if kind == "jumper":
        nr = room if near_room is None else near_room
        return run >= JUMPER_RUN and room >= JUMPER_HEADROOM and nr >= JUMPER_HEADROOM
    if kind == "chaser":
        return run >= CHASER_RUN and room >= CHASER_HEADROOM
    if kind == "thrower":
        sr = room if side_room is None else side_room
        return run >= THROWER_RUN and room >= THROWER_HEADROOM and sr >= THROWER_SIDE_HEADROOM
    return True


def cast(level: int, is_solid, x: int, y: int, in_water=None) -> str:
    """The kind of the enemy standing on air tile (x, y) of `level`."""
    stage = stage_of(level)
    if in_water is not None and in_water(x, y):
        return _first_in(stage, "turret", "gunner", "patrol")
    run = ground_run(is_solid, x, y)
    if run <= SHORT:
        return _first_in(stage, "turret", "gunner", "patrol")
    room = headroom(is_solid, x, y)
    near_room = span_headroom(is_solid, x, y, radius=1)
    side_room = span_headroom(is_solid, x, y, radius=2)
    mix = mix_for(level)
    eligible = {k: share for k, share in mix.items() if fits(k, run, room, side_room=side_room, near_room=near_room)}
    if not eligible:
        return _first_in(stage, "gunner", "patrol")
    u = _unit(level, x, y) * sum(eligible.values())
    kind = next(iter(eligible))
    for k, share in eligible.items():
        kind = k
        u -= share
        if u < 0:
            break
    return kind


def _first_in(stage: int, *kinds: str) -> str:
    """The first of `kinds` the campaign has brought in by `stage`."""
    return next((k for k in kinds if INTRO[k] <= stage), kinds[-1])


# --- the hand-drawn maps --------------------------------------------------------------


def map_path(level: int) -> str:
    return os.path.join("data", "maps", f"{level}.json")


def cast_map(level: int, data: dict) -> collections.Counter:
    """Cast every enemy spawner of map `data` in place. Returns the count by kind."""
    md = data["map_data"]
    tilemap = md["tilemap"]
    water = water_from_rows(md.get("water", []))

    def is_solid(x, y):
        t = tilemap.get(f"{x};{y}")
        return t is not None and t["type"] in PHYSICS_TILES

    def in_water(x, y):
        return (x, y) in water

    counts: collections.Counter = collections.Counter()
    for tile in tilemap.values():
        if tile["type"] == "spawners" and tile["variant"] in ENEMY_VARIANTS:
            x, y = tile["pos"]
            kind = cast(level, is_solid, int(x), int(y), in_water=in_water)
            tile["variant"] = KINDS[kind].variant
            counts[kind] += 1
    return counts


def _ids(spec: str) -> list[int]:
    out: list[int] = []
    for part in spec.split(","):
        a, _, b = part.partition("-")
        out.extend(range(int(a), int(b or a) + 1))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("levels", help="ids, e.g. 0-10 or 3,5")
    ap.add_argument("--apply", action="store_true", help="write the cast into data/maps/<id>.json")
    args = ap.parse_args(argv)
    for level in _ids(args.levels):
        path = map_path(level)
        data = map_format.load(path)
        counts = cast_map(level, data)
        line = ", ".join(f"{k} {counts[k]}" for k in KINDS if counts[k])
        print(f"level {level}: {sum(counts.values())} enemies: {line}")
        if args.apply:
            map_format.save(path, data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
