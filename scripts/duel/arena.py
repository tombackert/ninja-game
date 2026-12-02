"""Shadow Duel arena definitions (compact, symmetric, vertical ninja dojos).

All arenas are 24 x 15 tiles (384 x 240 px) so the entire fight fits comfortably
inside Ninja Game's camera view (480x270 close zoom / 640x360 classic zoom) with
clear sightlines, wall-jump shafts, high-ground perches, and zero blind off-screen hits.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, FrozenSet, List, Tuple

TILE_SIZE = 16
ARENA_W_TILES = 24
ARENA_H_TILES = 15
ARENA_W_PX = ARENA_W_TILES * TILE_SIZE  # 384
ARENA_H_PX = ARENA_H_TILES * TILE_SIZE  # 240


@dataclass(frozen=True)
class ArenaDef:
    id: int
    name: str
    subtitle: str
    background: str
    tile_type: str
    solids: FrozenSet[Tuple[int, int]]
    spawns: Tuple[Tuple[float, float], Tuple[float, float]]
    # Precomputed walkable platform top tiles (tx, ty) where (tx, ty-1) is air
    platforms: Tuple[Tuple[int, int], ...]

    @property
    def width_px(self) -> int:
        return ARENA_W_PX

    @property
    def height_px(self) -> int:
        return ARENA_H_PX


def _rect_tiles(x0: int, y0: int, w: int, h: int) -> List[Tuple[int, int]]:
    return [(x, y) for x in range(x0, x0 + w) for y in range(y0, y0 + h)]


def _build_arena(
    arena_id: int,
    name: str,
    subtitle: str,
    background: str,
    tile_type: str,
    extra_tiles: List[Tuple[int, int]],
    spawns: Tuple[Tuple[float, float], Tuple[float, float]],
) -> ArenaDef:
    tiles = set()
    # Outer enclosure: floor (y=14), ceiling (y=0), left wall (x=0), right wall (x=23)
    for x in range(ARENA_W_TILES):
        tiles.add((x, 0))
        tiles.add((x, ARENA_H_TILES - 1))
    for y in range(ARENA_H_TILES):
        tiles.add((0, y))
        tiles.add((ARENA_W_TILES - 1, y))
    tiles.update(extra_tiles)
    solids = frozenset(tiles)
    platforms = tuple(
        sorted(
            (tx, ty)
            for (tx, ty) in solids
            if 1 <= tx <= ARENA_W_TILES - 2 and 2 <= ty <= ARENA_H_TILES - 1 and (tx, ty - 1) not in solids
        )
    )
    return ArenaDef(
        id=arena_id,
        name=name,
        subtitle=subtitle,
        background=background,
        tile_type=tile_type,
        solids=solids,
        spawns=spawns,
        platforms=platforms,
    )


# Arena 0: Moonlit Dojo — classic symmetric dojo with side ledges, high central bridge,
# and clean wall-jump lanes on both outer walls.
_DOJO_EXTRA = (
    # Left & right mid ledges (y=10)
    _rect_tiles(3, 10, 4, 1)
    + _rect_tiles(17, 10, 4, 1)
    # High central bridge (y=7) — prime stomp / shuriken vantage
    + _rect_tiles(9, 7, 6, 1)
    # Small upper wall-kick perches (y=5)
    + _rect_tiles(2, 5, 2, 1)
    + _rect_tiles(20, 5, 2, 1)
)

# Arena 1: Twin Pillars — two vertical wall-jump columns flanking a central duel pit,
# rewarding vertical wall-kicks, ambush drops, and arcing shuriken over cover.
_PILLARS_EXTRA = (
    # Twin vertical pillars (y=9..12) with 1-tile pass-through underneath (y=13 open!)
    _rect_tiles(7, 9, 1, 3)
    + _rect_tiles(16, 9, 1, 3)
    # Caps atop the pillars (y=8)
    + _rect_tiles(6, 8, 3, 1)
    + _rect_tiles(15, 8, 3, 1)
    # Central low dais (y=12)
    + _rect_tiles(10, 12, 4, 1)
    # High outer ledges (y=5)
    + _rect_tiles(2, 5, 3, 1)
    + _rect_tiles(19, 5, 3, 1)
)

# Arena 2: Sky Pagoda — tiered symmetric terraces for relentless aerial pressure & dashes.
_PAGODA_EXTRA = (
    # Lower side steps (y=11)
    _rect_tiles(4, 11, 4, 1)
    + _rect_tiles(16, 11, 4, 1)
    # Middle center platform (y=8)
    + _rect_tiles(8, 8, 8, 1)
    # Upper side eaves (y=5)
    + _rect_tiles(3, 5, 4, 1)
    + _rect_tiles(17, 5, 4, 1)
)

ARENAS: Tuple[ArenaDef, ...] = (
    _build_arena(
        0,
        "Moonlit Dojo",
        "Balanced dojo with wall-jump lanes & central bridge",
        "background-big.png",
        "stone",
        _DOJO_EXTRA,
        spawns=((4.0 * TILE_SIZE, 13.0 * TILE_SIZE - 15), (20.0 * TILE_SIZE - 8.0, 13.0 * TILE_SIZE - 15)),
    ),
    _build_arena(
        1,
        "Twin Pillars",
        "Vertical wall-kick columns & shuriken cover",
        "background-cave.png",
        "stone",
        _PILLARS_EXTRA,
        spawns=((3.0 * TILE_SIZE, 13.0 * TILE_SIZE - 15), (21.0 * TILE_SIZE - 8.0, 13.0 * TILE_SIZE - 15)),
    ),
    _build_arena(
        2,
        "Sky Pagoda",
        "Tiered terraces built for aerial combos & chases",
        "background-desert.png",
        "sand",
        _PAGODA_EXTRA,
        spawns=((4.0 * TILE_SIZE, 13.0 * TILE_SIZE - 15), (20.0 * TILE_SIZE - 8.0, 13.0 * TILE_SIZE - 15)),
    ),
)


def get_arena(arena_id: int = 0) -> ArenaDef:
    return ARENAS[arena_id % len(ARENAS)]


def build_tilemap_dict(arena: ArenaDef) -> Dict[str, dict]:
    """Build a standard Ninja Game tilemap dict for rendering with Tilemap + autotile()."""
    tm: Dict[str, dict] = {}
    for tx, ty in arena.solids:
        t_type = arena.tile_type
        # Add grassy tops on Moonlit Dojo floor; use weathered stone masonry for Sky Pagoda
        # (avoids desert cacti from the sand tileset's auto-dresser on Japanese temple eaves).
        if arena.id == 0 and ty > 0 and (tx, ty - 1) not in arena.solids and 1 <= tx <= ARENA_W_TILES - 2:
            t_type = "grass" if ty == ARENA_H_TILES - 1 else "stone"
        elif arena.id == 2:
            t_type = "stone"
        tm[f"{tx};{ty}"] = {"type": t_type, "variant": 0, "pos": [tx, ty]}
    return tm
