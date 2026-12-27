"""Deep detail: what lies buried in big blocks of ground.

The inside of the ground is quiet (scripts/ground.py), so a block many tiles
wide would read as one plate. Here and there it holds a find: a sprite of
several tiles, a boulder, fossil, root network, crystal vein, coral head, sunken
wall or dark niche from the tileset's catalog (CATALOG). No map places them:
the ground is cut into cells of CELL x CELL tiles; a hash of the cell decides
whether it holds a feature, which one and where, and the feature is drawn only
where every tile under it is a plain inside (variant 8) of the same tileset at
least its `min_depth` deep, so it never touches an edge, a hazard or another
tileset. A feature stays inside its cell with a tile to spare, and keeps GAP
tiles from the features of the cells around it; none is the same feature as one
of those (by name: two boulders never sit side by side), so the ground varies.
Where none of the big ones fits (thin ground: a platform three tiles thick has
a single row two deep), the cell takes a small one (`small`: a few pebbles, a
bone, a shell, a crystal chip, a piece of root) at one of the places it fits.

All of it is picked by position, so a level looks the same on every start
and machine, and none of it is solid or in the physics. Tilemap draws it
into its render chunks, one tile at a time (a feature as the slice under
that tile), under the ground's shading, so it is drawn once per chunk and then
cached with it. The sprites come from tools/gen_ground.py (data/images/deep/).
"""

from __future__ import annotations

from typing import Any, Dict, NamedTuple, Optional, Sequence, Tuple

import pygame

from scripts import hd
from scripts.dressing import dress_hash

T = 16
# Cell size (tiles): at most one feature per cell
CELL = 7
# Share (of 256) of the cells that try to hold a feature
FEATURE_SHARE = 176
# Tries per cell: a feature that does not fit falls back to the next pick
TRIES = 3
# Least number of tiles between two features
GAP = 2


class Feature(NamedTuple):
    name: str  # what tools/gen_ground.py draws (a function of that name)
    w: int  # footprint in tiles
    h: int
    min_depth: int  # every tile under it at least this deep (dressing.Dresser.depth)
    weight: int  # how often it is picked against the tileset's others
    small: bool = False  # the small tier: tried where no big one fits (DeepPlanner._plan_cell)


# Features per tileset, in atlas order: each at the left of its slot (as wide
# as it is) in every row of the atlas, one row of CATALOG_H tiles per variant
CATALOG: Dict[str, Tuple[Feature, ...]] = {
    "grass": (
        Feature("boulder", 2, 2, 2, 4),
        Feature("boulder", 3, 2, 3, 3),
        Feature("roots", 3, 3, 2, 4),
        Feature("roots", 4, 2, 2, 3),
        Feature("skeleton", 4, 2, 3, 2),
        Feature("niche", 3, 2, 3, 1),
        Feature("pebbles", 2, 1, 2, 3, True),
        Feature("rootlet", 2, 1, 2, 2, True),
    ),
    "stone": (
        Feature("boulder", 2, 2, 2, 3),
        Feature("boulder", 3, 2, 3, 3),
        Feature("crystals", 4, 2, 3, 4),
        Feature("crystals", 2, 3, 3, 3),
        Feature("ammonite", 2, 2, 3, 2),
        Feature("niche", 3, 2, 3, 1),
        Feature("pebbles", 2, 1, 2, 3, True),
        Feature("shard", 1, 1, 2, 2, True),
    ),
    "sand": (
        Feature("boulder", 2, 2, 2, 3),
        Feature("boulder", 3, 2, 3, 3),
        Feature("skeleton", 4, 2, 3, 3),
        Feature("ammonite", 2, 2, 3, 3),
        Feature("roots", 3, 3, 2, 2),
        Feature("niche", 3, 2, 3, 1),
        Feature("pebbles", 2, 1, 2, 3, True),
        Feature("bone", 2, 1, 2, 2, True),
    ),
    "mars": (
        Feature("boulder", 2, 2, 2, 3),
        Feature("boulder", 3, 2, 3, 3),
        Feature("crystals", 4, 2, 3, 4),
        Feature("geode", 2, 2, 3, 3),
        Feature("ammonite", 2, 2, 3, 1),
        Feature("niche", 3, 2, 3, 1),
        Feature("pebbles", 2, 1, 2, 3, True),
        Feature("shard", 1, 1, 2, 2, True),
    ),
    "reef": (
        Feature("coral", 3, 3, 2, 2),
        Feature("coral", 2, 2, 2, 2),
        Feature("wall", 4, 3, 3, 4),
        Feature("wall", 3, 2, 2, 4),
        Feature("ammonite", 2, 2, 3, 2),
        Feature("niche", 3, 2, 3, 1),
        Feature("pebbles", 2, 1, 2, 3, True),
        Feature("shell", 1, 1, 2, 2, True),
    ),
    "jungle": (
        Feature("idol", 3, 3, 2, 4),
        Feature("roots", 3, 3, 2, 3),
        Feature("roots", 4, 2, 2, 3),
        Feature("crystals", 2, 3, 3, 2),
        Feature("ammonite", 2, 2, 3, 1),
        Feature("niche", 3, 2, 3, 2),
        Feature("rootlet", 2, 1, 2, 3, True),
        Feature("shard", 1, 1, 2, 1, True),
    ),
}
CATALOG_H = 3  # height (tiles) of an atlas row: the tallest feature
VARIANTS = 2  # drawings of each feature: one atlas row each
TILESETS = tuple(CATALOG)

# Feature slices per tileset once loaded
_SPRITES: Dict[str, Optional[list]] = {}


def slot_x(kind: str, index: int) -> int:
    """Left edge (tiles) of feature `index` in `kind`'s atlas."""
    return sum(f.w for f in CATALOG[kind][:index])


def atlas_size(kind: str) -> Tuple[int, int]:
    """The atlas of `kind` in pixels."""
    return slot_x(kind, len(CATALOG[kind])) * T, VARIANTS * CATALOG_H * T


def _slice(atlas: pygame.Surface, x: int, y: int) -> pygame.Surface:
    """The tile at pixel (x, y) of `atlas`; cut from its HD picture too where it has one."""

    def cut(img: pygame.Surface, k: int) -> pygame.Surface:
        return img.subsurface((x * k, y * k, T * k, T * k)).copy()

    return hd.derive(cut(atlas, 1), atlas, lambda img: cut(img, 2))


def sprites_for(kind: str) -> Optional[list]:
    """The features of `kind`, loaded lazily via AssetManager: [v][i][(tx, ty)] is tile
    (tx, ty) of variant v of feature i. None where the tileset has none or its file is missing."""
    if kind in _SPRITES:
        return _SPRITES[kind]
    hit = None
    if kind in CATALOG:
        from scripts.asset_manager import AssetManager

        am = AssetManager.get()
        try:
            atlas = am.get_image_alpha(f"deep/{kind}.png")
        except (FileNotFoundError, OSError, pygame.error):
            atlas = None
        if atlas is not None and atlas.get_size() == atlas_size(kind):
            hit = []
            for v in range(VARIANTS):
                y0 = v * CATALOG_H * T
                row = []
                for i, f in enumerate(CATALOG[kind]):
                    x0 = slot_x(kind, i) * T
                    row.append(
                        {(tx, ty): _slice(atlas, x0 + tx * T, y0 + ty * T) for tx in range(f.w) for ty in range(f.h)}
                    )
                hit.append(row)
    _SPRITES[kind] = hit
    return hit


def _weighted(picks, h: int) -> tuple:
    """The (index, feature) of `picks` that hash `h` lands on, by their weights."""
    r = h % sum(f.weight for _i, f in picks)
    for pick in picks:
        r -= pick[1].weight
        if r < 0:
            return pick
    return picks[-1]


class DeepPlanner:
    """Deep detail of one map: `get(x, y, kind)` is the slice of a feature to draw over
    the plain inside (variant 8) at (x, y), None where there is none. Cells are
    planned the first time a tile of theirs is asked for, then kept, like the
    Dresser's entries; a new map or an edit in the editor makes a new one."""

    def __init__(self, dresser, tile_grid: Dict[Tuple[int, int], dict]) -> None:
        self.dresser = dresser
        self.tile_grid = tile_grid
        # (cell x, cell y, kind) -> (variant, feature index, x, y) of its feature, or None
        self._cells: Dict[tuple, Optional[tuple]] = {}
        # cell -> whether it has any plain inside of its kind: only such a cell can hold
        # a feature, and only such neighbours are waited on
        self._live: Dict[tuple, bool] = {}

    def _is_live(self, key: tuple) -> bool:
        hit = self._live.get(key)
        if hit is None:
            cx, cy, kind = key
            grid = self.tile_grid
            hit = False
            for y in range(cy * CELL, cy * CELL + CELL):
                for x in range(cx * CELL, cx * CELL + CELL):
                    tile = grid.get((x, y))
                    if tile is not None and tile["variant"] == 8 and tile["type"] == kind:
                        hit = True
                        break
                if hit:
                    break
            self._live[key] = hit
        return hit

    def _neighbours_before(self, key: tuple) -> list:
        """The cells around `key` planned before it: those of a higher priority (a hash
        of the cell). Every two neighbouring cells are so ordered, so each pair is
        checked once and the plan stays the same whatever order the tiles are asked
        for in; and a cell waits on only a short chain of others (random priorities
        rise along a few cells at most), not on the whole map."""
        cx, cy, kind = key
        live = self._is_live
        mine = (dress_hash(cx, cy, 60), cx, cy)
        return [
            (nx, ny, kind)
            for nx, ny in (
                (cx - 1, cy - 1), (cx, cy - 1), (cx + 1, cy - 1), (cx - 1, cy),
                (cx + 1, cy), (cx - 1, cy + 1), (cx, cy + 1), (cx + 1, cy + 1),
            )
            if (dress_hash(nx, ny, 60), nx, ny) > mine and live((nx, ny, kind))
        ]  # fmt: skip

    def _plan(self, key: tuple) -> Optional[tuple]:
        """The plan of cell `key`, planning the cells it depends on first."""
        cells = self._cells
        if key in cells:
            return cells[key]
        if not self._is_live(key):
            cells[key] = None
            return None
        stack = [key]
        while stack:
            k = stack[-1]
            if k in cells:
                stack.pop()
                continue
            before = self._neighbours_before(k)
            todo = [n for n in before if n not in cells]
            if todo:
                stack.extend(todo)
                continue
            near = [cells[n] for n in before if cells[n] is not None]
            cells[k] = self._plan_cell(k[0], k[1], k[2], near)
            stack.pop()
        return cells[key]

    @staticmethod
    def _clear(kind: str, f: Feature, x0: int, y0: int, near: Sequence) -> bool:
        """Whether `f` at (x0, y0) is not the same feature as any of `near` (plans
        of the cells around) and keeps GAP tiles from each."""
        catalog = CATALOG[kind]
        for _v, index, nx, ny in near:
            g = catalog[index]
            if g.name == f.name:
                return False
            if x0 - GAP < nx + g.w and nx < x0 + f.w + GAP and y0 - GAP < ny + g.h and ny < y0 + f.h + GAP:
                return False
        return True

    def _fits(self, kind: str, f: Feature, x0: int, y0: int) -> bool:
        grid = self.tile_grid
        depth = self.dresser.depth
        for x in range(x0, x0 + f.w):
            for y in range(y0, y0 + f.h):
                tile = grid.get((x, y))
                if tile is None or tile["type"] != kind or tile["variant"] != 8 or depth(x, y) < f.min_depth:
                    return False
        return True

    def _plan_cell(self, cx: int, cy: int, kind: str, near: Sequence = ()) -> Optional[tuple]:
        h = dress_hash(cx, cy, 11)
        if h & 0xFF >= FEATURE_SHARE:
            return None
        catalog = CATALOG[kind]
        variant = dress_hash(cx, cy, 20) % VARIANTS
        big = [(index, f) for index, f in enumerate(catalog) if not f.small]
        for attempt in range(TRIES):
            h = dress_hash(cx, cy, 12 + attempt)
            index, f = _weighted(big, h)
            # anchored inside the cell with at least a tile to spare on its right and bottom
            x0 = cx * CELL + (h >> 8) % (CELL - f.w)
            y0 = cy * CELL + (h >> 12) % (CELL - f.h)
            if self._clear(kind, f, x0, y0, near) and self._fits(kind, f, x0, y0):
                return variant, index, x0, y0
        # none fits: a small one, at one of the cell's places it fits (thin ground has few)
        h = dress_hash(cx, cy, 40)
        index, f = _weighted([(i, f) for i, f in enumerate(catalog) if f.small], h)
        spots = [
            (x0, y0)
            for y0 in range(cy * CELL, cy * CELL + CELL - f.h)
            for x0 in range(cx * CELL, cx * CELL + CELL - f.w)
            if self._clear(kind, f, x0, y0, near) and self._fits(kind, f, x0, y0)
        ]
        if spots:
            x0, y0 = spots[(h >> 8) % len(spots)]
            return variant, index, x0, y0
        return None

    def get(self, x: int, y: int, kind: str) -> Optional[pygame.Surface]:
        sprites = sprites_for(kind)
        if sprites is None:
            return None
        cell = (x // CELL, y // CELL, kind)
        plan: Any = self._cells.get(cell, False)
        if plan is False:
            plan = self._plan(cell)
        if plan is not None:
            variant, index, x0, y0 = plan
            f = CATALOG[kind][index]
            if x0 <= x < x0 + f.w and y0 <= y < y0 + f.h:
                return sprites[variant][index][(x - x0, y - y0)]
        return None
