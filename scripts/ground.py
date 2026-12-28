"""Ground drawn from big pictures instead of single tiles.

A tileset in KINDS has no picture per autotile variant. Its inside is one
seamless picture of FILL_W x FILL_H tiles, looked up by a tile's position, and
wherever a tile meets the air an edge is laid over it: strips of PERIOD tiles
for the sides, which taper off where they run into a wall, and rounded corners. So a wall reads as one piece of rock
or earth, and every neighbourhood of a tile (thin walls and inner corners too,
which have no autotile variant of their own) gets the right edges.

Tilemap draws it into its render chunks, once per chunk. Looks only: what is
solid is still the tile. The pictures come from tools/gen_ground.py.
"""

from __future__ import annotations

from typing import Dict, Tuple

import pygame

from scripts import hd
from scripts.asset_manager import AssetManager

FILL_W, FILL_H = 16, 12  # tiles until the inside repeats
PERIOD = 8  # tiles until an edge repeats
EDGE_ROWS = TOP, BOTTOM, LEFT, RIGHT = 0, 1, 2, 3
CORNERS = 4  # the row of corners: four masks for outer ones, from INNER on the inner ones
INNER = 4
RUN_ON = 5  # from here two rows per inner corner: how its level and its upright edge end in the wall
KINDS = frozenset(("grass", "stone", "sand", "mars", "reef", "wreck", "jungle"))

# kind and density -> (inside, edges), once loaded
_SHEETS: Dict[Tuple[str, int], Tuple[pygame.Surface, pygame.Surface]] = {}


def sheets(kind: str, density: int = 1) -> Tuple[pygame.Surface, pygame.Surface]:
    """The two pictures of `kind`, `density` pixels per game pixel."""
    hit = _SHEETS.get((kind, density))
    if hit is None:
        am = AssetManager.get()
        fill, edges = am.get_image(f"ground/{kind}.png"), am.get_image_alpha(f"ground/{kind}-edges.png")
        hit = _SHEETS[(kind, density)] = (fill, edges) if density == 1 else (hd.twin(fill), hd.twin(edges))
    return hit


def draw(
    dst: pygame.Surface, at: Tuple[int, int], grid: Dict[Tuple[int, int], dict], x: int, y: int, kind: str, density: int
) -> Tuple[pygame.Surface, ...]:
    """Draw the tile at (x, y) of `grid` onto `dst` at pixel `at`. Returns the masks
    that round its outer corners, to `cut` them once the tile is shaded."""
    fill, edges = sheets(kind, density)
    s = 16 * density
    blit, get = dst.blit, grid.get
    # The finer edges dip a pixel between their tufts and stones: air shows there, not the inside
    dip = 0 if (x, y - 1) in grid else density // 2
    blit(fill, (at[0], at[1] + dip), (x % FILL_W * s, y % FILL_H * s + dip, s, s - dip))

    def same(dx: int, dy: int) -> bool:
        tile = get((x + dx, y + dy))
        return tile is not None and tile["type"] == kind

    up, down, left, right = same(0, -1), same(0, 1), same(-1, 0), same(1, 0)
    if up and down and left and right and same(-1, -1) and same(1, -1) and same(-1, 1) and same(1, 1):
        return ()
    along, upright = x % PERIOD * s, y % PERIOD * s
    if not down:
        blit(edges, at, (along, BOTTOM * s, s, s))
    if not left:
        blit(edges, at, (upright, LEFT * s, s, s))
    if not right:
        blit(edges, at, (upright, RIGHT * s, s, s))
    if not up:
        blit(edges, at, (along, TOP * s, s, s))
    masks = []
    for i, (v, h, dx, dy) in enumerate(
        ((up, left, -1, -1), (up, right, 1, -1), (down, left, -1, 1), (down, right, 1, 1))
    ):
        if v and h:
            if not same(dx, dy):
                blit(edges, at, (along, (RUN_ON + 2 * i) * s, s, s))
                blit(edges, at, (upright, (RUN_ON + 2 * i + 1) * s, s, s))
                blit(edges, at, ((INNER + i) * s, CORNERS * s, s, s))
        elif not v and not h:
            masks.append(edges.subsurface((i * s, CORNERS * s, s, s)))
    return tuple(masks)


def cut(dst: pygame.Surface, at: Tuple[int, int], masks: Tuple[pygame.Surface, ...]) -> None:
    for mask in masks:
        dst.blit(mask, at, special_flags=pygame.BLEND_RGBA_MULT)
