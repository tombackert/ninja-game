"""Local lights, emissive glows, ambient fixtures and water godrays.

Render-only layer that plugs into the existing Atmosphere pipeline
(scripts/atmosphere.py) and Renderer (scripts/renderer.py):

- **Radial glow cache**: one grayscale falloff master scaled and tinted on
  demand via `BLEND_RGB_MULT` (quantized RGB channels so flickering or
  fading lights reuse a tiny set of cached surfaces).
- **Local lights** (`collect_lights`): flame jets (burning + warning),
  projectiles, dash afterimages (skin-accented), checkpoints & goal flags,
  coins & hearts, and world decor/fixtures.
- **World fixtures** (`WorldFixtures`): deterministic, lazily chunk-cached
  glowing decor lights (Mars crystals, deep-sea anemones/corals/chests) plus
  procedural pixel-art cave torches & crystals (Caves) and bioluminescent
  crystals (Deep Sea). Drawn onto the level surface before entities so they
  receive the standard silhouette outline and stay behind the ninja.
- **Water godrays** (`WaterGodrays`): soft diagonal sun shafts descending
  from open-air water surfaces (excluding enclosed air pockets). Drawn onto
  `display_2` right after `render_water_back` with `BLEND_RGB_ADD`, so open
  air (`alpha == 0`) clips them for free and solid terrain naturally
  occludes them.

Everything here is strictly render-only: no simulation RNG, no physics
changes, zero cost in headless runs.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

import pygame

from scripts import dressing
from scripts.constants import DASH_TRAIL_TICKS, PROJECTILE_SPEED
from scripts.hazards import FACING, FLAME_REACH, UP

# View size in game pixels (matches atmosphere.VIEW_W / VIEW_H)
VIEW_W, VIEW_H = 640, 360
# Margin around the view within which a light can still touch the screen
CULL_MARGIN = 88
# Tile chunk size for lazy fixture caching (16x16 tiles = 256x256 px)
CHUNK_TILES = 16

# Light tuple: (wx, wy, radius, (r, g, b), mul_boost, add_strength)
Light = Tuple[float, float, int, Tuple[int, int, int], float, float]

# Skin-accented dash glow colors (indexed by Player.skin / CollectableManager.SKIN_DEFS)
DASH_GLOW_COLORS: Tuple[Tuple[int, int, int], ...] = (
    (96, 212, 255),  # 0 Default: cool cyan
    (255, 132, 48),  # 1 Homura: flame orange
    (255, 214, 88),  # 2 Shogun: gold
    (88, 236, 255),  # 3 Chrome: electric cyan
    (168, 240, 255),  # 4 Crystal: diamond ice
    (236, 72, 96),  # 5 Shadow: crimson
    (255, 96, 56),  # 6 Oni: demon ember
    (255, 218, 148),  # 7 Kitsune: spirit gold
)


def _tile_hash(x: int, y: int, salt: int) -> int:
    """Pure deterministic 16-bit hash for tile (x, y); never touches RNG."""
    h = ((x * 83492791) ^ (y * 2654435761) ^ (salt * 97531)) & 0xFFFFFFFF
    h = (h * 2246822519) & 0xFFFFFFFF
    return (h >> 11) & 0xFFFF


# ---------------------------------------------------------------------------
# Radial glow sprite cache
# ---------------------------------------------------------------------------

_RADIAL_MASTER: Optional[pygame.Surface] = None
_GRAY_CACHE: Dict[Tuple[int, int], pygame.Surface] = {}
_GLOW_CACHE: Dict[Tuple[int, int, int, int, int], pygame.Surface] = {}
_GLOW_CACHE_MAX = 512


def _radial_master() -> pygame.Surface:
    global _RADIAL_MASTER
    if _RADIAL_MASTER is None:
        n = 33
        surf = pygame.Surface((n, n))
        surf.fill((0, 0, 0))
        half = (n - 1) / 2.0
        for y in range(n):
            dy = (y - half) / half
            for x in range(n):
                dx = (x - half) / half
                d = math.hypot(dx, dy)
                if d < 1.0:
                    t = 1.0 - d
                    # Soft luminous core tapering cleanly to 0 before the border
                    v = round(255 * t * t * (0.65 + 0.35 * t))
                    surf.set_at((x, y), (v, v, v))
        _RADIAL_MASTER = surf
    return _RADIAL_MASTER


def radial_glow(
    rx: int,
    ry: int,
    color: Tuple[int, int, int],
    strength: float,
) -> Optional[pygame.Surface]:
    """Cached RGB radial glow surface of size (2*rx, 2*ry) for additive blits.

    Peak channels are quantized to multiples of 8 so flickering/fading lights
    hit a small fixed set of surfaces with zero per-frame baking.
    """
    if strength <= 0.01 or rx <= 0 or ry <= 0:
        return None
    qr = min(255, round(color[0] * strength / 8.0) * 8)
    qg = min(255, round(color[1] * strength / 8.0) * 8)
    qb = min(255, round(color[2] * strength / 8.0) * 8)
    if qr <= 0 and qg <= 0 and qb <= 0:
        return None
    w, h = max(2, rx * 2), max(2, ry * 2)
    key = (w, h, qr, qg, qb)
    hit = _GLOW_CACHE.get(key)
    if hit is not None:
        return hit
    if len(_GLOW_CACHE) >= _GLOW_CACHE_MAX:
        _GLOW_CACHE.clear()
    gray = _GRAY_CACHE.get((w, h))
    if gray is None:
        if len(_GRAY_CACHE) >= 128:
            _GRAY_CACHE.clear()
        gray = pygame.transform.smoothscale(_radial_master(), (w, h))
        _GRAY_CACHE[(w, h)] = gray
    out = gray.copy()
    out.fill((qr, qg, qb), special_flags=pygame.BLEND_RGB_MULT)
    _GLOW_CACHE[key] = out
    return out


# ---------------------------------------------------------------------------
# Procedural pixel-art sprites for Cave torches/crystals & Deep-Sea crystals
# ---------------------------------------------------------------------------

_FIXTURE_PALETTE: Dict[str, Tuple[int, int, int]] = {
    # Iron/wood torch post
    "b": (76, 52, 36),  # dark wood
    "w": (118, 82, 52),  # wood highlight
    "i": (74, 80, 96),  # iron sconce
    "I": (118, 126, 144),  # iron highlight
    # Flame (matches hazards.py palette)
    "o": (232, 106, 36),  # flame outer
    "y": (252, 206, 84),  # flame inner
    "f": (255, 246, 214),  # flame core
    # Stone base
    "s": (48, 48, 72),
    "S": (72, 76, 104),
    # Cyan cave/sea crystal
    "C": (48, 134, 172),
    "c": (106, 214, 238),
    "q": (224, 252, 255),
    # Amethyst cave crystal
    "P": (106, 62, 158),
    "p": (176, 118, 232),
    "v": (240, 216, 255),
    # Deep-sea teal bioluminescent crystal
    "T": (32, 128, 132),
    "t": (80, 224, 212),
    "e": (214, 255, 248),
}

_TORCH_GRIDS: Tuple[List[str], ...] = (
    [
        "................",
        "................",
        "................",
        ".......o........",
        "......oyo.......",
        "......oyfo......",
        "......oyyo......",
        "......iIIi......",
        ".......ii.......",
        ".......wb.......",
        ".......wb.......",
        ".......wb.......",
        ".......wb.......",
        "......iwb.......",
        "......iIIi......",
        ".....sSSSSs.....",
    ],
    [
        "................",
        "................",
        "........o.......",
        ".......oo.......",
        "......oyyo......",
        "......ofyo......",
        "......oyyo......",
        "......iIIi......",
        ".......ii.......",
        ".......wb.......",
        ".......wb.......",
        ".......wb.......",
        ".......wb.......",
        "......iwb.......",
        "......iIIi......",
        ".....sSSSSs.....",
    ],
    [
        "................",
        "................",
        "................",
        "......o.........",
        "......oyoo......",
        "......oyfo......",
        "......oyyo......",
        "......iIIi......",
        ".......ii.......",
        ".......wb.......",
        ".......wb.......",
        ".......wb.......",
        ".......wb.......",
        "......iwb.......",
        "......iIIi......",
        ".....sSSSSs.....",
    ],
)

_CRYSTAL_CYAN_GRID: List[str] = [
    "................",
    "................",
    "................",
    "................",
    "................",
    "................",
    ".......q........",
    "......qcC.......",
    "......ccC.......",
    "...q..ccC..q....",
    "..qcC.ccC.qcC...",
    "..ccC.ccC.ccC...",
    "..ccCcccCcccC...",
    "..CCcCCCcCCCc...",
    "...sSSSSSSSs....",
    "..sSSSSSSSSSs...",
]

_CRYSTAL_AMETHYST_GRID: List[str] = [
    "................",
    "................",
    "................",
    "................",
    "................",
    "................",
    "........v.......",
    ".......vpP......",
    ".......ppP......",
    "....v..ppP..v...",
    "...vpP.ppP.vpP..",
    "...ppP.ppP.ppP..",
    "...ppPpppPpppP..",
    "...PPpPPPpPPPp..",
    "...sSSSSSSSs....",
    "..sSSSSSSSSSs...",
]

_CRYSTAL_DEEP_GRID: List[str] = [
    "................",
    "................",
    "................",
    "................",
    "................",
    "................",
    ".......e........",
    "......etT.......",
    "......ttT..e....",
    "...e..ttT.etT...",
    "..etT.ttT.ttT...",
    "..ttT.ttT.ttT...",
    "..ttTtttTtttT...",
    "..TTtTTTtTTTt...",
    "...sSSSSSSSs....",
    "..sSSSSSSSSSs...",
]

_FIXTURE_SPRITES: Optional[Dict[str, Tuple[pygame.Surface, ...]]] = None


def _grid_surface(grid: List[str]) -> pygame.Surface:
    h = len(grid)
    w = len(grid[0])
    surf = pygame.Surface((w, h))
    surf.fill((0, 0, 0))
    for y, row in enumerate(grid):
        for x, ch in enumerate(row):
            col = _FIXTURE_PALETTE.get(ch)
            if col is not None:
                surf.set_at((x, y), col)
    surf.set_colorkey((0, 0, 0))
    return surf


def fixture_sprites() -> Dict[str, Tuple[pygame.Surface, ...]]:
    """Lazy-built procedural pixel-art sprites for cave torches and crystals."""
    global _FIXTURE_SPRITES
    if _FIXTURE_SPRITES is None:
        _FIXTURE_SPRITES = {
            "torch": tuple(_grid_surface(g) for g in _TORCH_GRIDS),
            "cave_cyan": (_grid_surface(_CRYSTAL_CYAN_GRID),),
            "cave_amethyst": (_grid_surface(_CRYSTAL_AMETHYST_GRID),),
            "deep_teal": (_grid_surface(_CRYSTAL_DEEP_GRID),),
        }
    return _FIXTURE_SPRITES


# ---------------------------------------------------------------------------
# Lazily chunk-cached ambient world fixtures & glowing decor
# ---------------------------------------------------------------------------

# Fixture entry: (kind, wx_sprite, wy_sprite, light_wx, light_wy, radius, color, mul_boost, add_strength, phase)
# kind == "" means light-only (sprite already drawn by tilemap/dressing).
_FixtureEntry = Tuple[str, int, int, float, float, int, Tuple[int, int, int], float, float, float]


class WorldFixtures:
    """Chunk-cached glowing decor and procedural torches/crystals for one tilemap.

    Built lazily per 16x16-tile chunk as the camera enters it, so level load
    pays 0 ms and steady-state frames scan only the few fixtures on screen.
    """

    def __init__(self, tilemap, world: str) -> None:
        self.tilemap = tilemap
        self.world = world
        self.tile_count = len(tilemap.tilemap)
        self.offgrid_count = len(getattr(tilemap, "offgrid_tiles", ()))
        self._chunks: Dict[Tuple[int, int], List[_FixtureEntry]] = {}
        self._offgrid_lights: Optional[List[_FixtureEntry]] = None

    def stale(self, tilemap, world: str) -> bool:
        return (
            tilemap is not self.tilemap
            or world != self.world
            or len(tilemap.tilemap) != self.tile_count
            or len(getattr(tilemap, "offgrid_tiles", ())) != self.offgrid_count
        )

    def _build_offgrid(self) -> List[_FixtureEntry]:
        if self._offgrid_lights is not None:
            return self._offgrid_lights
        out: List[_FixtureEntry] = []
        world = self.world
        for tile in getattr(self.tilemap, "offgrid_tiles", ()):
            kind = tile.get("type")
            v = tile.get("variant")
            x, y = tile["pos"]
            phase = (x * 0.07 + y * 0.05) % math.tau
            if kind == "decor" and v == 7:
                out.append(("", 0, 0, x + 8, y + 10, 42, (72, 232, 255), 0.68, 0.34, phase))
            elif kind == "decor" and v == 11 and world in ("deep", "lagoon"):
                mul, add = (0.58, 0.22) if world == "deep" else (0.0, 0.14)
                out.append(("", 0, 0, x + 8, y + 10, 32, (236, 132, 186), mul, add, phase))
            elif kind == "decor" and v == 9 and world == "deep":
                out.append(("", 0, 0, x + 8, y + 10, 28, (240, 122, 168), 0.44, 0.16, phase))
            elif kind == "large_decor" and v == 7 and world == "deep":
                out.append(("", 0, 0, x + 13, y + 9, 36, (244, 128, 174), 0.50, 0.18, phase))
            elif kind == "large_decor" and v == 9 and world in ("deep", "lagoon"):
                mul, add = (0.72, 0.26) if world == "deep" else (0.0, 0.18)
                out.append(("", 0, 0, x + 10, y + 7, 40, (255, 214, 88), mul, add, phase))
        self._offgrid_lights = out
        return out

    def _build_chunk(self, cx: int, cy: int) -> List[_FixtureEntry]:
        tilemap = self.tilemap
        tm = tilemap.tilemap
        if hasattr(tilemap, "_ensure_spatial_cache"):
            tilemap._ensure_spatial_cache()
            grid = tilemap._tile_grid
        else:
            grid = None
        ts = tilemap.tile_size
        water = getattr(tilemap, "water", None) or {}
        dress = getattr(tilemap, "_dress", None)
        dress_top_pick = getattr(dress, "top_pick", None) if dress is not None else None
        world = self.world

        x0, y0 = cx * CHUNK_TILES, cy * CHUNK_TILES
        entries: List[_FixtureEntry] = []
        placed_proc: List[Tuple[int, int]] = []  # spacing guard for procedural fixtures
        decor_top = dressing.DECOR_TOP
        top_share = dressing.TOP_SHARE
        decor_share = dressing.DECOR_SHARE
        dress_hash = dressing.dress_hash

        for ty in range(y0, y0 + CHUNK_TILES):
            for tx in range(x0, x0 + CHUNK_TILES):
                tile = grid.get((tx, ty)) if grid is not None else tm.get(f"{tx};{ty}")
                if tile is None:
                    continue
                ttype = tile["type"]
                v = tile.get("variant", 0)
                phase = (tx * 1.13 + ty * 0.71) % math.tau

                # 1. Hand-placed glowing grid decor tiles
                if ttype == "decor":
                    if v == 7:  # Mars cyan crystal
                        entries.append(("", 0, 0, tx * ts + 8, ty * ts + 10, 42, (72, 232, 255), 0.68, 0.34, phase))
                    elif v == 11 and world in ("deep", "lagoon"):  # Sea anemone
                        mul, add = (0.58, 0.22) if world == "deep" else (0.0, 0.14)
                        entries.append(("", 0, 0, tx * ts + 8, ty * ts + 10, 32, (236, 132, 186), mul, add, phase))
                    elif v == 9 and world == "deep":  # Pink coral
                        entries.append(("", 0, 0, tx * ts + 8, ty * ts + 10, 28, (240, 122, 168), 0.44, 0.16, phase))
                    continue

                # 2. Dresser-placed glowing decor (matches scripts/dressing.py)
                top_pick = -1
                if dress_top_pick is not None:
                    top_pick = dress_top_pick(tx, ty)
                elif dress is not None:
                    d = dress.get(tx, ty)
                    if d is not None:
                        top_pick = d[1]
                elif ttype in decor_top and (
                    (tx, ty - 1) not in grid if grid is not None else f"{tx};{ty - 1}" not in tm
                ):
                    h = dress_hash(tx, ty, 1)
                    if h & 0xFF < top_share:
                        top_pick = h >> 8

                if top_pick >= 0 and ttype == "mars":
                    decor_ids = decor_top["mars"]
                    if (top_pick * 7) & 0xFF < decor_share and decor_ids[top_pick % len(decor_ids)] == 7:
                        entries.append(
                            ("", 0, 0, tx * ts + 8, (ty - 1) * ts + 10, 42, (72, 232, 255), 0.66, 0.32, phase)
                        )
                        continue
                elif top_pick >= 0 and ttype == "reef" and world in ("deep", "lagoon"):
                    decor_ids = decor_top["reef"]
                    if (top_pick * 7) & 0xFF < decor_share:
                        dv = decor_ids[top_pick % len(decor_ids)]
                        if dv == 11:
                            mul, add = (0.55, 0.20) if world == "deep" else (0.0, 0.12)
                            entries.append(
                                ("", 0, 0, tx * ts + 8, (ty - 1) * ts + 10, 30, (236, 132, 186), mul, add, phase)
                            )
                            continue
                        if dv == 9 and world == "deep":
                            entries.append(
                                ("", 0, 0, tx * ts + 8, (ty - 1) * ts + 10, 26, (240, 122, 168), 0.42, 0.15, phase)
                            )
                            continue

                # 3. Procedural Cave torches & crystals on open stone ledges
                if world == "cave" and ttype == "stone" and top_pick < 0:
                    if grid is not None:
                        if (tx, ty - 1) in grid or (tx, ty - 2) in grid:
                            continue
                        if (tx - 1, ty) not in grid and (tx + 1, ty) not in grid:
                            continue
                    else:
                        if f"{tx};{ty - 1}" in tm or f"{tx};{ty - 2}" in tm:
                            continue
                        # Needs a solid neighbor so it sits on a real ledge, not a 1-tile spike
                        if f"{tx - 1};{ty}" not in tm and f"{tx + 1};{ty}" not in tm:
                            continue
                    h = _tile_hash(tx, ty, 31)
                    if (h & 0xFF) >= 34:
                        continue
                    if any(abs(tx - px) < 5 and abs(ty - py) < 4 for px, py in placed_proc):
                        continue
                    placed_proc.append((tx, ty))
                    sx, sy = tx * ts, (ty - 1) * ts + 1
                    if (h >> 8) % 3 != 0:
                        # Warm flickering cave torch
                        entries.append(("torch", sx, sy, sx + 8, sy + 5, 68, (255, 162, 68), 0.92, 0.30, phase))
                    elif (h >> 10) & 1:
                        # Cyan cave crystal
                        entries.append(("cave_cyan", sx, sy, sx + 8, sy + 10, 48, (104, 212, 248), 0.74, 0.25, phase))
                    else:
                        # Amethyst cave crystal
                        entries.append(
                            ("cave_amethyst", sx, sy, sx + 8, sy + 10, 46, (186, 124, 255), 0.70, 0.24, phase)
                        )

                # 4. Procedural Deep-Sea bioluminescent crystals on underwater reef/stone ledges
                elif world == "deep" and ttype in ("reef", "stone") and top_pick < 0:
                    if grid is not None:
                        if (tx, ty - 1) in grid:
                            continue
                        if water and (tx, ty - 1) not in water:
                            continue
                        if (tx - 1, ty) not in grid and (tx + 1, ty) not in grid:
                            continue
                    else:
                        if f"{tx};{ty - 1}" in tm:
                            continue
                        if water and (tx, ty - 1) not in water:
                            continue
                        if f"{tx - 1};{ty}" not in tm and f"{tx + 1};{ty}" not in tm:
                            continue
                    h = _tile_hash(tx, ty, 47)
                    if (h & 0xFF) >= 28:
                        continue
                    if any(abs(tx - px) < 6 and abs(ty - py) < 4 for px, py in placed_proc):
                        continue
                    placed_proc.append((tx, ty))
                    sx, sy = tx * ts, (ty - 1) * ts + 1
                    entries.append(("deep_teal", sx, sy, sx + 8, sy + 10, 48, (76, 228, 220), 0.74, 0.26, phase))

        return entries

    def visible_entries(self, scroll: Tuple[float, float], margin: int = CULL_MARGIN) -> List[_FixtureEntry]:
        ts = self.tilemap.tile_size
        chunk_px = CHUNK_TILES * ts
        x0 = scroll[0] - margin
        y0 = scroll[1] - margin
        x1 = scroll[0] + VIEW_W + margin
        y1 = scroll[1] + VIEW_H + margin
        cx0 = math.floor(x0 / chunk_px)
        cx1 = math.floor(x1 / chunk_px)
        cy0 = math.floor(y0 / chunk_px)
        cy1 = math.floor(y1 / chunk_px)

        out: List[_FixtureEntry] = []
        for cy in range(cy0, cy1 + 1):
            for cx in range(cx0, cx1 + 1):
                key = (cx, cy)
                chunk = self._chunks.get(key)
                if chunk is None:
                    chunk = self._build_chunk(cx, cy)
                    self._chunks[key] = chunk
                for entry in chunk:
                    if x0 <= entry[3] <= x1 and y0 <= entry[4] <= y1:
                        out.append(entry)
        for entry in self._build_offgrid():
            if x0 <= entry[3] <= x1 and y0 <= entry[4] <= y1:
                out.append(entry)
        return out

    def render_sprites(self, surf: pygame.Surface, offset: Tuple[int, int], frame: int) -> None:
        """Draw procedural cave torches and crystals onto the level layer."""
        if self.world not in ("cave", "deep"):
            return
        sprites = fixture_sprites()
        ox, oy = offset
        for entry in self.visible_entries((float(ox), float(oy)), margin=24):
            kind = entry[0]
            if not kind:
                continue
            frames = sprites[kind]
            if len(frames) > 1:
                idx = (frame // 6 + int(entry[9] * 5)) % len(frames)
                img = frames[idx]
            else:
                img = frames[0]
            surf.blit(img, (entry[1] - ox, entry[2] - oy))

    def append_lights(self, out: List[Light], scroll: Tuple[float, float], frame: int) -> None:
        """Append animated local lights for visible decor, torches and crystals."""
        for entry in self.visible_entries(scroll):
            kind, _sx, _sy, lx, ly, radius, color, mul_b, add_s, phase = entry
            if kind == "torch":
                # Lively warm fire flicker
                mod = 0.88 + 0.08 * math.sin(frame * 0.24 + phase) + 0.04 * math.sin(frame * 0.57 + phase * 2.3)
            else:
                # Slow crystalline / bioluminescent breath
                mod = 0.86 + 0.14 * math.sin(frame * 0.055 + phase)
            out.append((lx, ly, radius, color, mul_b * mod, add_s * mod))


# ---------------------------------------------------------------------------
# Water World Godrays (diagonal shafts from open-air water surfaces)
# ---------------------------------------------------------------------------

_RAY_SHAPES: Tuple[Tuple[int, int], ...] = ((46, 128), (62, 168), (78, 208))
_RAY_SLANT = 0.28  # horizontal shift per vertical pixel (down-right)
_RAY_LEVELS = 4
_RAY_MASTER: Optional[pygame.Surface] = None
_RAY_CACHE: Dict[Tuple[str, int, int], pygame.Surface] = {}

# Peak additive color per world for underwater sunlight shafts (kept subtle)
_RAY_COLORS: Dict[str, Tuple[int, int, int]] = {
    "lagoon": (34, 62, 68),
    "deep": (30, 68, 86),
}


def _ray_master() -> pygame.Surface:
    global _RAY_MASTER
    if _RAY_MASTER is None:
        w, h = 48, 64
        surf = pygame.Surface((w, h))
        surf.fill((0, 0, 0))
        for y in range(h):
            ny = y / (h - 1)
            # Brightest right at the water surface crest, smoothly fading with depth
            v_fade = (1.0 - ny) ** 1.65
            # Slant down-right and gently widen with depth
            cx = w * (0.28 + 0.42 * ny)
            hw = w * (0.19 + 0.12 * ny)
            for x in range(w):
                u = abs(x - cx) / hw
                if u < 1.0:
                    h_fade = (1.0 - u * u) ** 2
                    ribbon = 0.84 + 0.16 * math.cos(u * math.pi * 2.0)
                    v = round(255 * v_fade * h_fade * ribbon)
                    if v > 0:
                        surf.set_at((x, y), (v, v, v))
        _RAY_MASTER = surf
    return _RAY_MASTER


def _ray_sprite(world: str, shape_idx: int, level: int) -> pygame.Surface:
    key = (world, shape_idx, level)
    hit = _RAY_CACHE.get(key)
    if hit is not None:
        return hit
    w, h = _RAY_SHAPES[shape_idx]
    gray = pygame.transform.smoothscale(_ray_master(), (w, h))
    base = _RAY_COLORS.get(world, _RAY_COLORS["lagoon"])
    factor = 0.45 + 0.55 * (level / max(1, _RAY_LEVELS - 1))
    tint = tuple(min(255, round(c * factor)) for c in base)
    gray.fill(tint, special_flags=pygame.BLEND_RGB_MULT)
    _RAY_CACHE[key] = gray
    return gray


# Ray record: (wx_top_left, wy_surface, shape_idx, clip_h, phase, anchor_cx)
_RayEntry = Tuple[int, int, int, int, float, float]


class WaterGodrays:
    """Sunbeams descending from open-air water surfaces (excluding air pockets).

    Computed lazily once on the first rendered frame of a water level.
    """

    def __init__(self, tilemap) -> None:
        self.tilemap = tilemap
        self.water_len = len(tilemap.water)
        self.rays: List[_RayEntry] = self._build(tilemap)

    def stale(self, tilemap) -> bool:
        return tilemap is not self.tilemap or len(tilemap.water) != self.water_len

    @staticmethod
    def _build(tilemap) -> List[_RayEntry]:
        water = tilemap.water
        if not water:
            return []
        ts = tilemap.tile_size
        wr = tilemap.water_renderer()
        pocket_cells = set()
        for pocket in wr.pockets:
            pocket_cells.update(pocket.region)

        # Group open-air surface tiles into contiguous spans per row
        spans: List[Tuple[int, int, int]] = []  # (ty, tx0, tx1)
        for ty, runs in sorted(wr.rows.items()):
            for a, b, crest in runs:
                if not crest:
                    continue
                run_start = None
                for tx in range(a, b + 1):
                    if (tx, ty - 1) in pocket_cells:
                        if run_start is not None:
                            spans.append((ty, run_start, tx - 1))
                            run_start = None
                    elif run_start is None:
                        run_start = tx
                if run_start is not None:
                    spans.append((ty, run_start, b))

        rays: List[_RayEntry] = []
        for ty, a, b in spans:
            span_w = b - a + 1
            if span_w < 2:
                continue
            # Place rays spaced ~5-7 tiles apart along each open surface span
            tx = a + 1
            while tx <= b:
                h = _tile_hash(tx, ty, 73)
                shape_idx = h % len(_RAY_SHAPES)
                bw, bh = _RAY_SHAPES[shape_idx]
                # Measure how many tiles of open water exist vertically below (along slight slant)
                max_tiles = math.ceil(bh / ts)
                depth_tiles = 0
                for k in range(max_tiles):
                    probe_tx = tx + int(k * _RAY_SLANT * 0.7)
                    if ((probe_tx, ty + k) in water and tilemap.solid_type(probe_tx, ty + k) is None) or (
                        (tx, ty + k) in water and tilemap.solid_type(tx, ty + k) is None
                    ):
                        depth_tiles = k + 1
                    else:
                        break
                if depth_tiles >= 2:
                    clip_h = min(bh, depth_tiles * ts)
                    anchor_x = tx * ts + ts // 2
                    # Align ray's top entry center (~0.28 * bw) onto anchor_x
                    wx = round(anchor_x - bw * 0.28)
                    wy = ty * ts
                    phase = ((h >> 4) & 0xFF) * (math.tau / 256.0)
                    rays.append((wx, wy, shape_idx, clip_h, phase, float(anchor_x)))
                tx += 5 + ((h >> 2) % 3)
        return rays

    def render(self, surf: pygame.Surface, offset: Tuple[int, int], world: str, frame: int) -> None:
        """Blit visible diagonal godrays onto `surf` (`display_2`) via BLEND_RGB_ADD."""
        if not self.rays:
            return
        ox, oy = offset
        sw, sh = surf.get_size()
        for wx, wy, shape_idx, clip_h, phase, _anchor_x in self.rays:
            bw, _bh = _RAY_SHAPES[shape_idx]
            sway = round(3.0 * math.sin(frame * 0.018 + phase))
            rx = wx - ox + sway
            ry = wy - oy
            if rx + bw < 0 or rx > sw or ry + clip_h < 0 or ry > sh:
                continue
            pulse = 0.5 + 0.5 * math.sin(frame * 0.025 + phase * 1.7)
            level = min(_RAY_LEVELS - 1, int(pulse * _RAY_LEVELS))
            img = _ray_sprite(world, shape_idx, level)
            surf.blit(img, (rx, ry), (0, 0, bw, clip_h), special_flags=pygame.BLEND_RGB_ADD)

    def append_surface_lights(self, out: List[Light], scroll: Tuple[float, float], frame: int) -> None:
        """In the dark deep-sea world, let open water surfaces lift the darkness
        from above (multiply-only so no circular additive orb appears)."""
        if not self.rays:
            return
        x0, y0 = scroll[0] - CULL_MARGIN, scroll[1] - CULL_MARGIN
        x1, y1 = scroll[0] + VIEW_W + CULL_MARGIN, scroll[1] + VIEW_H + CULL_MARGIN
        for _wx, wy, _shape_idx, clip_h, phase, anchor_x in self.rays:
            ly = wy + min(24, clip_h // 2)
            if x0 <= anchor_x <= x1 and y0 <= ly <= y1:
                pulse = 0.88 + 0.12 * math.sin(frame * 0.025 + phase * 1.7)
                out.append((anchor_x, ly, 76, (124, 218, 242), 0.50 * pulse, 0.0))


# ---------------------------------------------------------------------------
# Per-frame light collector (dynamic entities + world fixtures)
# ---------------------------------------------------------------------------


def collect_lights(
    game,
    atmosphere,
    fixtures: Optional[WorldFixtures] = None,
    godrays: Optional[WaterGodrays] = None,
) -> List[Light]:
    """Gather all visible local lights and emissive glows for the current frame.

    Read-only: never mutates game state or draws from simulation RNG.
    """
    scroll = getattr(game, "scroll", (0.0, 0.0))
    x0 = scroll[0] - CULL_MARGIN
    y0 = scroll[1] - CULL_MARGIN
    x1 = scroll[0] + VIEW_W + CULL_MARGIN
    y1 = scroll[1] + VIEW_H + CULL_MARGIN
    frame = atmosphere.frame if atmosphere is not None else getattr(game, "tick", 0)
    world = atmosphere.world if atmosphere is not None else "sky"

    lights: List[Light] = []

    # 1. Flame jets (burning plume + flickering warning ember)
    hazards = getattr(game, "hazards", None)
    jets = getattr(hazards, "jets", None) if hazards is not None else None
    if jets:
        tick = getattr(hazards, "clock", 0)
        ts = getattr(hazards, "ts", 16)
        reach_px = (FLAME_REACH + 1) * ts
        for jet in jets:
            jx = jet.pos[0] * ts + ts * 0.5
            jy = jet.pos[1] * ts + ts * 0.5
            if jx < x0 - reach_px or jx > x1 + reach_px or jy < y0 - reach_px or jy > y1 + reach_px:
                continue
            state = jet.state(tick)
            if state == "off":
                continue
            dx, dy = FACING.get(jet.facing, FACING[UP])
            mx = jx + dx * ts * 0.5
            my = jy + dy * ts * 0.5
            phase = jet.pos[0] * 1.7 + jet.pos[1] * 0.9
            if state == "warn":
                pulse = 0.65 + 0.35 * math.sin(tick * 0.55 + phase)
                lights.append((mx + dx * 4, my + dy * 4, 24, (255, 118, 36), 0.42 * pulse, 0.22 * pulse))
            elif jet.cells:
                flicker = 0.88 + 0.12 * math.sin(tick * 0.48 + phase)
                length = len(jet.cells) * ts
                lights.append(
                    (
                        mx + dx * (length * 0.28),
                        my + dy * (length * 0.28),
                        48,
                        (255, 148, 48),
                        0.88 * flicker,
                        0.38 * flicker,
                    )
                )
                if length >= ts * 2:
                    lights.append(
                        (
                            mx + dx * (length * 0.72),
                            my + dy * (length * 0.72),
                            38,
                            (255, 186, 72),
                            0.68 * flicker,
                            0.28 * flicker,
                        )
                    )

    # 1b. Moving platforms (cyan hover glow) & sawblades (warm crimson hub glint)
    # Emitted in atmospheric/dark worlds where local glow reads cleanly without
    # adding extra lightmap blits on bright outdoor sky/desert/lagoon scenes.
    if hazards is not None and world in ("cave", "mars", "deep"):
        h_tick = getattr(hazards, "clock", 0)
        platforms = getattr(hazards, "platforms", None)
        if platforms:
            for plat in platforms:
                if plat.max_x < x0 or plat.min_x > x1 or plat.max_y < y0 or plat.min_y > y1:
                    continue
                pr = plat.rect_at(h_tick)
                lights.append((pr.centerx, pr.bottom, 22, (94, 216, 238), 0.34, 0.16))
        saws = getattr(hazards, "saws", None)
        if saws:
            for saw in saws:
                if saw.max_x < x0 or saw.min_x > x1 or saw.max_y < y0 or saw.min_y > y1:
                    continue
                cx, cy = saw.center_at(h_tick)
                lights.append((cx, cy, 20, (232, 92, 54), 0.38, 0.18))

    # 2. Projectiles (enemy shots, player bullets, rifle rounds, ninja stars)
    projectiles = getattr(game, "projectiles", None)
    if projectiles:
        for proj in projectiles:
            px, py = proj["pos"]
            if not (x0 <= px <= x1 and y0 <= py <= y1):
                continue
            kind = proj.get("kind", "bullet")
            if kind == "star":
                lights.append((px, py, 22, (160, 232, 255), 0.48, 0.22))
            elif proj.get("owner") == "player":
                vx = proj["vel"][0]
                if abs(vx) > PROJECTILE_SPEED + 0.5:  # rifle shot
                    lights.append((px, py, 30, (132, 234, 255), 0.65, 0.28))
                else:
                    lights.append((px, py, 22, (255, 224, 128), 0.50, 0.22))
            else:  # enemy shot: bright warm threat glow
                lights.append((px, py, 24, (255, 92, 48), 0.58, 0.30))

    # 3. Dash afterimages & active dash aura
    for player in getattr(game, "players", None) or ():
        if getattr(player, "lives", 0) <= 0:
            continue
        skin_idx = getattr(player, "skin", 0)
        color = DASH_GLOW_COLORS[skin_idx % len(DASH_GLOW_COLORS)]
        pw, ph = getattr(player, "size", (8, 15))
        trail = getattr(player, "_trail", None)
        if trail:
            ptick = getattr(player, "fx_tick", 0)
            for t, tx, ty, _img, _flip in trail:
                age = ptick - t
                if age <= 0 or age >= DASH_TRAIL_TICKS:
                    continue
                cx, cy = tx + pw * 0.5, ty + ph * 0.5
                if x0 <= cx <= x1 and y0 <= cy <= y1:
                    fade = 1.0 - age / DASH_TRAIL_TICKS
                    lights.append((cx, cy, 24, color, 0.42 * fade, 0.18 * fade))
        if hasattr(player, "dash_active") and player.dash_active():
            r = player.rect()
            if x0 <= r.centerx <= x1 and y0 <= r.centery <= y1:
                lights.append((r.centerx, r.centery, 32, color, 0.55, 0.16))

    # 4. Checkpoints & goal flags
    for cp in getattr(game, "checkpoints", None) or ():
        cx, cy = cp.rect.centerx, cp.rect.top + 8
        if not (x0 <= cx <= x1 and y0 <= cy <= y1):
            continue
        if cp.hoisted:
            pulse = 0.90 + 0.10 * math.sin(frame * 0.08 + cx * 0.1)
            lights.append((cx, cy, 56, (255, 198, 86), 0.86 * pulse, 0.32 * pulse))
        else:
            lights.append((cx, cy, 30, (170, 206, 238), 0.42, 0.15))

    for flag in getattr(game, "flags", None) or ():
        cx, cy = flag.centerx, flag.centery - 2
        if x0 <= cx <= x1 and y0 <= cy <= y1:
            pulse = 0.90 + 0.10 * math.sin(frame * 0.07 + cx * 0.1)
            lights.append((cx, cy, 48, (255, 232, 148), 0.72 * pulse, 0.24 * pulse))

    # 5. Coins & hearts
    cm = getattr(game, "cm", None)
    if cm is not None:
        for coin in getattr(cm, "coin_list", None) or ():
            cx, cy = coin.pos[0] + 6, coin.pos[1] + 8
            if x0 <= cx <= x1 and y0 <= cy <= y1:
                shimmer = 0.82 + 0.18 * math.sin(frame * 0.10 + cx * 0.13 + cy * 0.07)
                lights.append((cx, cy, 20, (255, 210, 76), 0.36 * shimmer, 0.18 * shimmer))
        for heart in getattr(cm, "hearts", None) or ():
            cx, cy = heart.pos[0] + 8, heart.pos[1] + 8
            if x0 <= cx <= x1 and y0 <= cy <= y1:
                pulse = 0.85 + 0.15 * math.sin(frame * 0.09 + cx * 0.1)
                lights.append((cx, cy, 28, (255, 84, 110), 0.56 * pulse, 0.28 * pulse))

    # 6. Ambient world fixtures & glowing decor (torches, crystals, coral/anemones)
    if fixtures is not None:
        fixtures.append_lights(lights, scroll, frame)

    # 7. Deep-sea sunlit surface pools from open-air godrays
    if godrays is not None and world == "deep":
        godrays.append_surface_lights(lights, scroll, frame)

    return lights


__all__ = [
    "DASH_GLOW_COLORS",
    "Light",
    "WaterGodrays",
    "WorldFixtures",
    "collect_lights",
    "fixture_sprites",
    "radial_glow",
]
