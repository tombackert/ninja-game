"""Dressing: what Tilemap.render adds to every level's ground on its own.

Big blocks of ground read as flat slabs, and the edges of the islands as
straight lines. Two things break them up, with no map placing anything:

- **Depth shading**: ground gets darker the further it lies from open air,
  so a block reads as a lit body with a dark core instead of one flat
  color. Each tile corner takes the mean shade of the four tiles that meet
  there and a tile is shaded smoothly between its corners: no steps at the
  tile seams.
- **Edge dressing**: on some of the ground tiles with open air above, a
  small sprite stands on the ground (grass tufts and flowers on the sky
  islands, pebbles on stone, cacti and bones in the desert, rocks on Mars,
  weed and coral on the reef); under some of those with air below, one
  hangs (roots and vines, stalactites, kelp). The sprites come from
  tools/gen_small_decor.py (data/images/dressing/) and from the decor sprites
  (data/images/tiles/decor/), picked by a hash of the tile's position, so
  a level looks the same on every start and machine. This module says
  which sprite a tile would get (`top_pick_at`, `under_pick_at`,
  `top_choice`); the decor plan (scripts/decor.py) decides what really
  stands there, next to trees, crystals and torches. Maps place no decor
  of their own.

Dressing is drawn only in air cells that hold no other tile (no spike or
flag), and never changes the level: it is not solid and not in the
physics. A `Dresser` works it out per tile the first time the render loop
draws that tile and keeps it (a new one after an edit in the editor).
"""

from __future__ import annotations

import os
from typing import Dict, Optional, Tuple

import pygame

from scripts import hd

DRESSING_DIR = os.path.join("data", "images", "dressing")
DECOR_DIR = os.path.join("data", "images", "tiles", "decor")

# Darkening by a tile's depth (steps from open air; 0 = air, 1 = an edge
# tile): multipliers for its colors; depths past the last one keep it.
DEPTH_SHADE = (1.0, 1.0, 0.88, 0.78, 0.7, 0.64)
MAX_DEPTH = len(DEPTH_SHADE) - 1
SHADE_STEP = 4  # corner shades are rounded to this many hundredths: fewer distinct tiles to cache

# Share (of 256) of the edge tiles that get a sprite on top / hanging below
TOP_SHARE = 96
UNDER_SHARE = 72
# Share (of 256) of the top sprites taken from the decor sprites instead
DECOR_SHARE = 40

# Decor sprites (tiles/decor/<variant>.png) that suit each tileset's top
DECOR_TOP = {
    "grass": (0, 1, 2),
    "stone": (),
    "sand": (4, 4, 5),
    "mars": (6,),  # its crystals (decor 7) are props of their own (scripts/decor.py)
    "reef": (8, 9, 10, 11),
    "jungle": (),
}
TILESETS = tuple(DECOR_TOP)

# Worlds where nothing green grows, and the sprites of the green tilesets that suit
# them, stones and roots without moss, weed or coral: (tops, unders)
DRY_WORLDS = ("desert", "mars")
DRY_SPRITES = {
    "stone": ((1, 2, 4, 5, 7), (0, 1, 2, 3, 4, 5)),
    "reef": ((5, 6, 7), (4, 5)),
}

# Sprites by tileset once loaded lazily per tileset: (tops, unders, decor)
_SPRITES: Dict[str, Tuple[list, list, list]] = {}
# Corner shades by the depths of a 3x3 block of tiles (Dresser._corners)
_CORNERS: Dict[int, Optional[tuple]] = {}
# Shade gradients (multiply surfaces) by corners and size
_GRADIENTS: Dict[tuple, pygame.Surface] = {}


def dress_hash(x: int, y: int, salt: int) -> int:
    """Stable pseudo-random 16-bit number for tile (x, y) and a salt."""
    h = ((x * 83492791) ^ (y * 2654435761) ^ (salt * 97531)) & 0xFFFFFFFF
    h = (h * 2246822519) & 0xFFFFFFFF
    return (h >> 11) & 0xFFFF


class Dresser:
    """Dressing of one map's ground tiles. The depths are worked out for the
    whole map up front; a tile's entry the first time the render loop asks
    for it, then cached, so a level start pays only for the tiles in view
    (planning every tile of a 20k-tile map up front took over 100 ms).

    `get(x, y)` is (corners, top, under) for the ground tile at (x, y), or
    None where there is no tile of `solid_types`:

    - `corners` are the tile's shades (in hundredths) at its top-left,
      top-right, bottom-left and bottom-right corner, from the depth of the
      four tiles that meet there; None where all four are unshaded, and for
      tiles not of `shade_types` (crumbling blocks and flame jets keep their
      own look). A tile's depth is its 4-neighbour distance to the nearest
      cell that is not a tile of `solid_types` (1 = an edge tile), capped at
      MAX_DEPTH.
    - `top` / `under` are -1 for no sprite, else a hash the renderer turns
      into a sprite of the tile's set: set only for tiles of a dressed
      tileset whose cell above / below is not in the tilemap (spikes, flags
      block it; coins and spawners have left the tilemap by then,
      so dressing may stand behind them)."""

    def __init__(
        self,
        tilemap: dict,
        solid_types,
        shade_types=None,
        *,
        tile_grid: Optional[Dict[Tuple[int, int], dict]] = None,
        solid_tiles: Optional[Dict[Tuple[int, int], dict]] = None,
        min_x: Optional[int] = None,
    ) -> None:
        self.tilemap = tilemap
        self._tile_grid = tile_grid
        self.solid_types = solid_types
        self.shade_types = solid_types if shade_types is None else shade_types
        self._out: Dict[Tuple[int, int], Optional[tuple]] = {}
        # Depth as bit rows: levels[k - 1][y] has bit x - x0 set where the
        # tile at (x, y) is at least k deep. Level 1 is the solid tiles; a tile
        # is k + 1 deep where it and its four neighbours are k deep. Whole
        # rows at once, so even a 20k-tile map takes a few ms.
        if solid_tiles is not None:
            cells = solid_tiles.keys()
            self.x0 = (min_x if min_x is not None else min((x for x, _y in cells), default=0)) - 1
            x0 = self.x0
            rows: Dict[int, int] = {}
            rows_get = rows.get
            for x, y in cells:
                rows[y] = rows_get(y, 0) | 1 << (x - x0)
        else:
            cells_list = [tile["pos"] for tile in tilemap.values() if tile["type"] in solid_types]
            self.x0 = (min_x if min_x is not None else min((x for x, _y in cells_list), default=0)) - 1
            x0 = self.x0
            rows = {}
            rows_get = rows.get
            for x, y in cells_list:
                rows[y] = rows_get(y, 0) | 1 << (x - x0)
        self.levels = [rows]
        for _k in range(1, MAX_DEPTH):
            prev_get = rows.get
            rows = {y: r & r << 1 & r >> 1 & prev_get(y - 1, 0) & prev_get(y + 1, 0) for y, r in rows.items()}
            self.levels.append({y: r for y, r in rows.items() if r})

    def depth(self, x: int, y: int) -> int:
        """Steps from the tile at (x, y) to open air, capped at MAX_DEPTH (0 = air)."""
        i = x - self.x0
        if i < 0:
            return 0
        d = 0
        for level in self.levels:
            if not level.get(y, 0) >> i & 1:
                break
            d += 1
        return d

    def _corners(self, x: int, y: int) -> Optional[tuple]:
        i = x - 1 - self.x0  # x0 lies left of every tile: i >= 0
        levels = self.levels
        ym1 = y - 1
        yp1 = y + 1
        deep = levels[1]  # nothing at most 1 deep nearby: no shade (DEPTH_SHADE)
        if not (deep.get(ym1, 0) | deep.get(y, 0) | deep.get(yp1, 0)) >> i & 7:
            return None
        # The 3x3 tiles around (x, y), as 3 bits per row and level: the key of their corners
        key = 0
        for level in levels:
            lget = level.get
            key = key << 9 | (lget(ym1, 0) >> i & 7) << 6 | (lget(y, 0) >> i & 7) << 3 | (lget(yp1, 0) >> i & 7)
        hit = _CORNERS.get(key)
        if hit is None and key not in _CORNERS:
            hit = _CORNERS[key] = _corners_of(key)
        return hit

    def top_pick(self, x: int, y: int) -> int:
        """Top dressing pick for (x, y) without computing depth-shading corners."""
        c = (x, y)
        out_map = self._out
        if c in out_map:
            cached = out_map[c]
            return -1 if cached is None else cached[1]
        grid = self._tile_grid
        if grid is not None:
            tile = grid.get(c)
            if tile is None:
                return -1
            kind = tile["type"]
            if kind in self.solid_types and kind in DECOR_TOP and (x, y - 1) not in grid:
                h = dress_hash(x, y, 1)
                if h & 0xFF < TOP_SHARE:
                    return h >> 8
            return -1
        tile = self.tilemap.get(f"{x};{y}")
        if tile is None:
            return -1
        kind = tile["type"]
        if kind in self.solid_types and kind in DECOR_TOP and f"{x};{y - 1}" not in self.tilemap:
            h = dress_hash(x, y, 1)
            if h & 0xFF < TOP_SHARE:
                return h >> 8
        return -1

    def get(self, x: int, y: int) -> Optional[tuple]:
        c = (x, y)
        out_map = self._out
        if c in out_map:
            return out_map[c]
        grid = self._tile_grid
        if grid is not None:
            tile = grid.get(c)
            out = None
            if tile is not None and tile["type"] in self.solid_types:
                kind = tile["type"]
                corners = self._corners(x, y) if kind in self.shade_types else None
                top = under = -1
                if kind in DECOR_TOP:
                    if (x, y - 1) not in grid:
                        h = dress_hash(x, y, 1)
                        if h & 0xFF < TOP_SHARE:
                            top = h >> 8
                    if (x, y + 1) not in grid:
                        h = dress_hash(x, y, 2)
                        if h & 0xFF < UNDER_SHARE:
                            under = h >> 8
                out = (corners, top, under)
        else:
            tm = self.tilemap
            tile = tm.get(f"{x};{y}")
            out = None
            if tile is not None and tile["type"] in self.solid_types:
                kind = tile["type"]
                corners = self._corners(x, y) if kind in self.shade_types else None
                top = under = -1
                if kind in DECOR_TOP:
                    if f"{x};{y - 1}" not in tm:
                        h = dress_hash(x, y, 1)
                        if h & 0xFF < TOP_SHARE:
                            top = h >> 8
                    if f"{x};{y + 1}" not in tm:
                        h = dress_hash(x, y, 2)
                        if h & 0xFF < UNDER_SHARE:
                            under = h >> 8
                out = (corners, top, under)
        out_map[c] = out
        return out


def _corners_of(key: int) -> Optional[tuple]:
    """Corner shades of the middle tile of a 3x3 block, from Dresser._corners' key."""
    s = [[0.0] * 3 for _ in range(3)]
    for row in range(3):
        for col in range(3):
            d = 0
            for k in range(MAX_DEPTH):  # levels from the first; nested, so count them
                if key >> (9 * (MAX_DEPTH - 1 - k) + 3 * (2 - row) + col) & 1:
                    d += 1
            s[row][col] = DEPTH_SHADE[d]

    def corner(r: int, c: int) -> int:  # the corner between rows r, r+1 and columns c, c+1
        f = (s[r][c] + s[r][c + 1] + s[r + 1][c] + s[r + 1][c + 1]) / 4
        return round(f * 100 / SHADE_STEP) * SHADE_STEP

    corners = (corner(0, 0), corner(0, 1), corner(1, 0), corner(1, 1))
    return None if min(corners) >= 100 else corners


def plan(tilemap: dict, solid_types, shade_types=None) -> Dict[str, Optional[tuple]]:
    """Dresser.get for every ground tile of `tilemap` ({"x;y": tile}), by "x;y"."""
    dresser = Dresser(tilemap, solid_types, shade_types)
    out = {}
    for tile in tilemap.values():
        if tile["type"] in solid_types:
            x, y = tile["pos"]
            out[f"{x};{y}"] = dresser.get(x, y)
    return out


def _strip(rel_path: str) -> list:
    from scripts.asset_manager import AssetManager

    try:
        sheet = AssetManager.get().get_image(rel_path)
    except (FileNotFoundError, OSError, pygame.error):
        return []
    out = []
    for i in range(sheet.get_width() // 16):

        def cut(picture: pygame.Surface, k: int = hd.DENSITY, i: int = i) -> pygame.Surface:
            return picture.subsurface((i * 16 * k, 0, 16 * k, 16 * k)).copy()

        out.append(hd.derive(cut(sheet, 1), sheet, cut))
    return out


def sprites_for(kind: str) -> Tuple[list, list, list]:
    """The dressing sprites for a single tileset, loaded lazily via AssetManager."""
    hit = _SPRITES.get(kind)
    if hit is not None:
        return hit
    if kind not in DECOR_TOP:
        return ([], [], [])
    from scripts.asset_manager import AssetManager

    am = AssetManager.get()
    decor = []
    for v in DECOR_TOP[kind]:
        try:
            decor.append(am.get_image(f"tiles/decor/{v}.png"))
        except (FileNotFoundError, OSError, pygame.error):
            continue
    tops = _strip(f"dressing/{kind}-top.png")
    unders = _strip(f"dressing/{kind}-under.png")
    hit = (tops, unders, decor)
    _SPRITES[kind] = hit
    return hit


def sprites() -> Dict[str, Tuple[list, list, list]]:
    """The dressing sprites by tileset, loaded on first use (needs a display)."""
    for kind in TILESETS:
        sprites_for(kind)
    return _SPRITES


def top_pick_at(kind: str, above_free: bool, x: int, y: int) -> int:
    """The top pick of a `kind` tile at (x, y) (-1: no sprite on it), as Dresser picks it."""
    if not above_free or kind not in DECOR_TOP:
        return -1
    h = dress_hash(x, y, 1)
    return h >> 8 if h & 0xFF < TOP_SHARE else -1


def under_pick_at(kind: str, below_free: bool, x: int, y: int) -> int:
    """The under pick of a `kind` tile at (x, y) (-1: nothing hangs under it)."""
    if not below_free or kind not in DECOR_TOP:
        return -1
    h = dress_hash(x, y, 2)
    return h >> 8 if h & 0xFF < UNDER_SHARE else -1


def top_choice(kind: str, pick: int, world: str = "sky") -> tuple:
    """Which sprite a top pick shows in `world`: ("decor", variant) or ("top", kind, pick)."""
    if world in DRY_WORLDS and kind in DRY_SPRITES:
        dry = DRY_SPRITES[kind][0]
        return ("top", kind, dry[pick % len(dry)])
    ids = DECOR_TOP.get(kind, ())
    if ids and (pick * 7) & 0xFF < DECOR_SHARE:
        return ("decor", ids[pick % len(ids)])
    return ("top", kind, pick)


def under_choice(kind: str, pick: int, world: str = "sky") -> tuple:
    """Which sprite an under pick shows in `world`: ("under", kind, pick)."""
    if world in DRY_WORLDS and kind in DRY_SPRITES:
        dry = DRY_SPRITES[kind][1]
        pick = dry[pick % len(dry)]
    return ("under", kind, pick)


def top_frame(kind: str, pick: int) -> Optional[pygame.Surface]:
    """The generated top sprite (data/images/dressing/<kind>-top.png) for a pick."""
    tops = sprites_for(kind)[0]
    return tops[pick % len(tops)] if tops else None


def decor_sprite(variant: int) -> Optional[pygame.Surface]:
    from scripts.asset_manager import AssetManager

    try:
        return AssetManager.get().get_image(f"tiles/decor/{variant}.png")
    except (FileNotFoundError, OSError, pygame.error):
        return None


def top_sprite(kind: str, pick: int) -> Optional[pygame.Surface]:
    art = top_choice(kind, pick)
    if art[0] == "decor":
        return decor_sprite(art[1])
    return top_frame(kind, pick)


def under_sprite(kind: str, pick: int) -> Optional[pygame.Surface]:
    _tops, unders, _decor = sprites_for(kind)
    return unders[pick % len(unders)] if unders else None


def gradient(corners: tuple, size: int = 16) -> pygame.Surface:
    """A gray `size` square shading smoothly between its four corner shades
    (hundredths: top-left, top-right, bottom-left, bottom-right)."""
    grad = _GRADIENTS.get((corners, size))
    if grad is None:
        tl, tr, bl, br = (min(255, round(255 * c / 100)) for c in corners)
        seed = pygame.Surface((2, 2))
        seed.set_at((0, 0), (tl, tl, tl))
        seed.set_at((1, 0), (tr, tr, tr))
        seed.set_at((0, 1), (bl, bl, bl))
        seed.set_at((1, 1), (br, br, br))
        # smoothscale runs from the seed's first pixel to its last, so from corner to corner
        grad = _GRADIENTS[(corners, size)] = pygame.transform.smoothscale(seed, (size, size))
    return grad
