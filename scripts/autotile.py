"""Which look (variant) a ground tile takes from its neighbors.

A map file does not hold the variants (scripts/map_format.py): they follow
from the tiles, here, for the game, the editor and the level tools alike.
"""

from __future__ import annotations

# The neighbors an autotile joins up with: right, left, above, below
AUTOTILE_SIDES = ((1, 0), (-1, 0), (0, -1), (0, 1))
# Autotile variant for each set of same-type neighbors (sorted offsets), all 16.
# Variants 0-8 are the corners, edges and inside of a block at least 2 tiles
# thick; shapes 1 tile thin have no art of their own and take the closest look.
AUTOTILE_MAP = {
    tuple(sorted([(1, 0), (0, 1)])): 0,
    tuple(sorted([(1, 0), (0, 1), (-1, 0)])): 1,
    tuple(sorted([(-1, 0), (0, 1)])): 2,
    tuple(sorted([(-1, 0), (0, -1), (0, 1)])): 3,
    tuple(sorted([(-1, 0), (0, -1)])): 4,
    tuple(sorted([(-1, 0), (0, -1), (1, 0)])): 5,
    tuple(sorted([(1, 0), (0, -1)])): 6,
    tuple(sorted([(1, 0), (0, -1), (0, 1)])): 7,
    tuple(sorted([(1, 0), (-1, 0), (0, 1), (0, -1)])): 8,
    # 1 tile thin: a lone block or a platform shows its top edge, ...
    (): 1,
    tuple(sorted([(1, 0), (-1, 0)])): 1,
    ((1, 0),): 0,
    ((-1, 0),): 2,
    # ... a pillar its top edge, then its left edge down to its bottom
    ((0, 1),): 1,
    tuple(sorted([(0, -1), (0, 1)])): 7,
    ((0, -1),): 5,
}


def autotile_variant(neighbors) -> int:
    """Autotile variant for a tile whose same-type neighbors are `neighbors` (offsets)."""
    return AUTOTILE_MAP[tuple(sorted(neighbors))]


# The same by bits, for whole maps: bit i stands for the neighbor AUTOTILE_SIDES[i]
BY_BITS = tuple(
    autotile_variant([side for i, side in enumerate(AUTOTILE_SIDES) if bits >> i & 1]) for bits in range(16)
)


def variant_at(kinds, x: int, y: int) -> int:
    """The variant of the ground tile at (x, y) of `kinds`, {(x, y): type}."""
    kind = kinds.get((x, y))
    bits = 0
    for i, (dx, dy) in enumerate(AUTOTILE_SIDES):
        if kinds.get((x + dx, y + dy)) == kind:
            bits |= 1 << i
    return BY_BITS[bits]


__all__ = ["AUTOTILE_MAP", "AUTOTILE_SIDES", "BY_BITS", "autotile_variant", "variant_at"]
