"""High-density stage aesthetics, lighting, and living atmosphere for Shadow Duel arenas.

Strictly render-only (zero simulation RNG, zero physics or collision changes). All three
arenas share the exact 24x15-tile (384x240 px) geometry inside a 416x256 viewport.
Backdrops are pre-baked at both 1x (`data/images/duel/`) and 2x (`data/images_hd/duel/`)
by `tools/gen_duel_art.py` and loaded through `AssetManager`, so HD Graphics displays true
2x pixel density on dense GPU targets while HD off / software rendering falls back to 1x:

- Arena 0 (Moonlit Dojo): Midnight sakura shrine under a luminous full moon, misty mountain
  silhouettes, grand vermilion Torii gate, shoji timber panels, swaying paper lanterns,
  stone tōrō, drifting cherry-blossom petals, and golden fireflies.
- Arena 1 (Twin Pillars): Subterranean crystal sanctum with vaulted masonry ribs, glowing
  cyan crystal spire alcove, faceted amethyst/cyan clusters, flickering iron braziers,
  rising embers, and bioluminescent cavern spores.
- Arena 2 (Sky Pagoda): High-altitude vermilion sunset above a drifting dusk sea of clouds,
  curved Kawarabuki pagoda eaves, temple columns, rippling crimson/gold banners, bronze
  incense braziers, wind streaks, and autumn leaves.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, List, Optional, Sequence, Tuple

import pygame

from scripts import gpu_renderer, ground, hd, plants
from scripts.duel.arena import ARENA_H_PX, ARENA_W_PX, TILE_SIZE, get_arena
from scripts.lighting import DASH_GLOW_COLORS, radial_glow

RGB = Tuple[int, int, int]

# Viewport dimensions matching DuelGameState
STAGE_W = 416
FRAME_W = 16  # the dark frame left and right of the arena
STAGE_H = 256
WORLD_OX = (ARENA_W_PX - STAGE_W) // 2  # -16 (world x=0 sits at stage x=16)
WORLD_OY = (ARENA_H_PX - STAGE_H) // 2  # -8  (world y=0 sits at stage y=8)


def _wx(world_x: float) -> int:
    return round(world_x - WORLD_OX)


def _wy(world_y: float) -> int:
    return round(world_y - WORLD_OY)


@dataclass
class _AmbientParticle:
    x: float
    y: float
    vx: float
    vy: float
    phase: float
    size: int
    color: RGB
    fg: bool
    kind: str  # "petal" | "firefly" | "ember" | "spore" | "leaf" | "streak"


@dataclass
class _LightAnchor:
    x: float  # world coordinates
    y: float
    rx: int
    ry: int
    color: RGB
    strength: float
    flicker_amp: float = 0.0
    flicker_freq: float = 0.08
    phase: float = 0.0


@dataclass
class _TransientGlow:
    x: float  # world coordinates
    y: float
    radius: int
    color: RGB
    life: int
    max_life: int
    strength: float


@dataclass(frozen=True)
class ArenaTheme:
    tile_tint: RGB
    tile_lift: RGB
    rim_top: RGB
    rim_bevel: RGB
    rim_side: RGB
    outline_rgb: RGB
    vignette_alpha: int
    accent_rgb: RGB


ARENA_THEMES: Dict[int, ArenaTheme] = {
    0: ArenaTheme(
        tile_tint=(238, 244, 255),  # crisp moonlit stone (clear separation from midnight sky)
        tile_lift=(18, 24, 38),  # subtle silver moonlight bounce lift
        rim_top=(202, 226, 255),  # pale silver moonbeam specular edge
        rim_bevel=(136, 172, 224),
        rim_side=(122, 152, 204),
        outline_rgb=(6, 9, 20),
        vignette_alpha=95,
        accent_rgb=(156, 206, 255),
    ),
    1: ArenaTheme(
        tile_tint=(226, 226, 248),  # crisp carved stone contrasting deep obsidian cavern
        tile_lift=(20, 22, 34),  # subtle crystal/torch ambient bounce
        rim_top=(162, 218, 242),  # cool bioluminescent top rim
        rim_bevel=(108, 154, 192),
        rim_side=(128, 176, 212),  # readable wall-kick pillar catchlight
        outline_rgb=(5, 5, 14),
        vignette_alpha=125,
        accent_rgb=(112, 224, 244),
    ),
    2: ArenaTheme(
        tile_tint=(255, 228, 204),  # warm sunset-lit temple masonry
        tile_lift=(28, 16, 10),  # golden-hour ambient lift
        rim_top=(255, 228, 156),  # warm sunset gold top specular rim
        rim_bevel=(232, 158, 94),
        rim_side=(214, 142, 92),
        outline_rgb=(20, 9, 16),
        vignette_alpha=88,
        accent_rgb=(255, 168, 92),
    ),
}

ARENA_LIGHTS: Dict[int, Tuple[_LightAnchor, ...]] = {
    0: (
        # Hanging lanterns beneath central bridge (y=7 -> underside y=128)
        _LightAnchor(9.5 * TILE_SIZE, 8.6 * TILE_SIZE, 44, 44, (255, 178, 88), 0.62, 0.08, 0.11, 0.4),
        _LightAnchor(14.5 * TILE_SIZE, 8.6 * TILE_SIZE, 44, 44, (255, 178, 88), 0.62, 0.08, 0.11, 2.1),
        # Hanging lanterns under high side perches (y=5 -> underside y=96)
        _LightAnchor(3.0 * TILE_SIZE, 6.5 * TILE_SIZE, 36, 36, (255, 166, 82), 0.50, 0.07, 0.13, 1.2),
        _LightAnchor(21.0 * TILE_SIZE, 6.5 * TILE_SIZE, 36, 36, (255, 166, 82), 0.50, 0.07, 0.13, 3.6),
        # Stone tōrō lanterns on the floor
        _LightAnchor(2.38 * TILE_SIZE, 12.7 * TILE_SIZE, 34, 34, (255, 198, 108), 0.52, 0.09, 0.15, 0.9),
        _LightAnchor(21.62 * TILE_SIZE, 12.7 * TILE_SIZE, 34, 34, (255, 198, 108), 0.52, 0.09, 0.15, 2.7),
        # Soft warm shoji spill
        _LightAnchor(5.0 * TILE_SIZE, 12.2 * TILE_SIZE, 48, 36, (255, 186, 114), 0.28, 0.02, 0.05, 0.0),
        _LightAnchor(19.0 * TILE_SIZE, 12.2 * TILE_SIZE, 48, 36, (255, 186, 114), 0.28, 0.02, 0.05, 1.5),
    ),
    1: (
        # Warm flickering fire braziers
        _LightAnchor(9.25 * TILE_SIZE, 13.0 * TILE_SIZE, 48, 44, (255, 148, 62), 0.72, 0.14, 0.19, 0.2),
        _LightAnchor(14.75 * TILE_SIZE, 13.0 * TILE_SIZE, 48, 44, (255, 148, 62), 0.72, 0.14, 0.19, 1.9),
        _LightAnchor(3.5 * TILE_SIZE, 4.1 * TILE_SIZE, 42, 38, (255, 142, 58), 0.62, 0.12, 0.17, 0.8),
        _LightAnchor(20.5 * TILE_SIZE, 4.1 * TILE_SIZE, 42, 38, (255, 142, 58), 0.62, 0.12, 0.17, 2.5),
        # Cool bioluminescent crystal & sanctum spire pools
        _LightAnchor(2.25 * TILE_SIZE, 13.2 * TILE_SIZE, 42, 38, (88, 214, 245), 0.56, 0.05, 0.06, 0.5),
        _LightAnchor(21.75 * TILE_SIZE, 13.2 * TILE_SIZE, 42, 38, (88, 214, 245), 0.56, 0.05, 0.06, 3.1),
        _LightAnchor(7.5 * TILE_SIZE, 7.4 * TILE_SIZE, 42, 36, (176, 114, 242), 0.55, 0.06, 0.07, 1.1),
        _LightAnchor(16.5 * TILE_SIZE, 7.4 * TILE_SIZE, 42, 36, (176, 114, 242), 0.55, 0.06, 0.07, 4.0),
        _LightAnchor(12.0 * TILE_SIZE, 10.3 * TILE_SIZE, 46, 46, (108, 224, 250), 0.44, 0.05, 0.05, 0.0),
    ),
    2: (
        # Sunset horizon golden rim bloom
        _LightAnchor(12.0 * TILE_SIZE, 5.2 * TILE_SIZE, 116, 82, (255, 184, 96), 0.34, 0.02, 0.03, 0.0),
        # Bronze temple braziers
        _LightAnchor(6.5 * TILE_SIZE, 10.1 * TILE_SIZE, 40, 36, (255, 158, 64), 0.54, 0.12, 0.18, 0.5),
        _LightAnchor(17.5 * TILE_SIZE, 10.1 * TILE_SIZE, 40, 36, (255, 158, 64), 0.54, 0.12, 0.18, 2.2),
        _LightAnchor(2.5 * TILE_SIZE, 13.1 * TILE_SIZE, 38, 34, (255, 152, 62), 0.52, 0.12, 0.16, 1.3),
        _LightAnchor(21.5 * TILE_SIZE, 13.1 * TILE_SIZE, 38, 34, (255, 152, 62), 0.52, 0.12, 0.16, 3.0),
    ),
}

# Pre-baked vignette cache keyed by alpha
_VIGNETTE_CACHE: Dict[int, pygame.Surface] = {}


def _get_vignette(alpha: int) -> pygame.Surface:
    hit = _VIGNETTE_CACHE.get(alpha)
    if hit is not None:
        return hit
    surf = hd.plain(pygame.Surface((STAGE_W, STAGE_H), pygame.SRCALPHA))
    border_x = 58
    border_y = 40
    steps = 18
    for i in range(steps):
        frac = 1.0 - i / steps
        a = round(alpha * (frac**2.1) * 0.24)
        if a <= 0:
            continue
        ix = round(i * border_x / steps)
        iy = round(i * border_y / steps)
        strip_h = max(2, border_y // steps + 1)
        strip_w = max(2, border_x // steps + 1)
        pygame.draw.rect(surf, (4, 6, 14, a), (0, iy, STAGE_W, strip_h))
        pygame.draw.rect(surf, (4, 6, 14, a), (0, STAGE_H - iy - strip_h, STAGE_W, strip_h))
        pygame.draw.rect(surf, (4, 6, 14, a), (ix, 0, strip_w, STAGE_H))
        pygame.draw.rect(surf, (4, 6, 14, a), (STAGE_W - ix - strip_w, 0, strip_w, STAGE_H))
    _VIGNETTE_CACHE[alpha] = surf
    return surf


# ---------------------------------------------------------------------------
# Moving props: drawn at 1x and lazily at 2x via hd.painted
# ---------------------------------------------------------------------------

_FLAME_H = 10  # room above a flame's foot (game px)
_BANNER_PAD = 8  # room beside a banner's middle for its waves (game px)
_BANNER_FRAMES = 70  # frames per wave cycle


def _paint_lantern(k: int) -> pygame.Surface:
    """The red-gold paper lantern's body (Chōchin), drawn at `k` px per game px."""
    surf = pygame.Surface((9 * k, 11 * k), pygame.SRCALPHA)
    lx, ly = 4 * k + k // 2, 5 * k + k // 2
    pygame.draw.rect(surf, (38, 24, 28), (lx - 3 * k, ly - 5 * k, 6 * k, 2 * k))
    pygame.draw.ellipse(surf, (198, 62, 46), pygame.Rect(lx - 4 * k, ly - 4 * k, 8 * k, 9 * k))
    if k >= 2:
        # Subtle ribbed paper hoops & shaded outer rim at 2x
        for ry in (-2, 0, 2):
            pygame.draw.line(surf, (152, 42, 34), (lx - 3 * k, ly + ry * k), (lx + 3 * k, ly + ry * k), 1)
    pygame.draw.ellipse(surf, (255, 198, 102), pygame.Rect(lx - 2 * k, ly - 2 * k, 4 * k, 5 * k))
    pygame.draw.rect(surf, (255, 248, 214), (lx - k, ly - k, 2 * k, 3 * k))
    pygame.draw.rect(surf, (38, 24, 28), (lx - 3 * k, ly + 4 * k, 6 * k, 2 * k))
    if k >= 2:
        pygame.draw.rect(surf, (218, 174, 82), (lx - 2 * k, ly - 5 * k, 4 * k, 1))
        pygame.draw.rect(surf, (218, 174, 82), (lx - 2 * k, ly + 5 * k, 4 * k, 1))
    return surf


def _paint_flame(k: int, h: int, dx: int) -> pygame.Surface:
    """A brazier's flame, `h` game px high, tip shifted `dx`, drawn at density `k`."""
    surf = pygame.Surface((9 * k, (_FLAME_H + 1) * k), pygame.SRCALPHA)
    cx, cy = (4 * k) + k // 2, _FLAME_H * k
    pygame.draw.polygon(surf, (226, 86, 32), [(cx - 4 * k, cy), (cx + dx * k, cy - h * k), (cx + 4 * k, cy)])
    pygame.draw.polygon(
        surf,
        (254, 196, 74),
        [(cx - 2 * k, cy), (cx + dx * k, cy - max(3, h - 2) * k), (cx + 2 * k, cy)],
    )
    pygame.draw.polygon(
        surf,
        (255, 248, 214),
        [(cx - k, cy), (cx + (dx * k) // 2, cy - max(2, h - 5) * k), (cx + k, cy)],
    )
    return surf


def _paint_banner(k: int, length: int, frame: int) -> pygame.Surface:
    """A crimson & gold temple banner gently rippling in the sunset wind at density `k`."""
    surf = pygame.Surface(((2 * _BANNER_PAD + 1) * k, (length + 2) * k), pygame.SRCALPHA)
    x = _BANNER_PAD * k
    phase = math.tau * frame / _BANNER_FRAMES
    pygame.draw.rect(surf, (220, 174, 82), (x - 4 * k, 0, 8 * k, 2 * k))
    rows = length * k
    for row in range(rows):
        seg = row / k
        sx = x + round(math.sin(phase + seg * 0.26) * (0.4 + seg * 0.08) * k)
        sy = 2 * k + row
        shade = 0.88 + 0.12 * math.cos(phase + seg * 0.26)
        red = (round(176 * shade), round(38 * shade), round(46 * shade))
        gold = (228, 178, 86)
        if seg >= length - 4:
            pygame.draw.line(surf, red, (sx - 3 * k, sy), (sx - k, sy))
            pygame.draw.line(surf, red, (sx + k, sy), (sx + 3 * k, sy))
        else:
            pygame.draw.line(surf, red, (sx - 3 * k, sy), (sx + 3 * k, sy))
            pygame.draw.rect(surf, gold, (sx - 3 * k, sy, k, 1))
            pygame.draw.rect(surf, gold, (sx + 2 * k + max(0, k - 1), sy, k, 1))
            if length // 3 <= seg <= length // 3 + 4 and (int(seg) % 2 == 0):
                pygame.draw.rect(surf, (246, 208, 120), (sx, sy, k, 1))
    return surf


@lru_cache(maxsize=None)
def _lantern() -> pygame.Surface:
    return hd.painted(_paint_lantern)


@lru_cache(maxsize=None)
def _flame(h: int, dx: int) -> pygame.Surface:
    return hd.painted(_paint_flame, h, dx)


@lru_cache(maxsize=None)
def _banner(length: int, frame: int) -> pygame.Surface:
    return hd.painted(_paint_banner, length, frame)


def _tint_copy(img: pygame.Surface, tint: RGB, alpha: int) -> pygame.Surface:
    def apply(src: pygame.Surface) -> pygame.Surface:
        out = src.copy()
        out.fill(tint, special_flags=pygame.BLEND_RGB_MULT)
        out.set_alpha(alpha)
        return out

    return hd.derive(apply(img), img, apply)


def _bake_arena_backdrop(asset_manager: object, arena_id: int) -> pygame.Surface:
    """Return the pre-baked 1x/2x backdrop with Dojo trees composited on both densities."""
    base = asset_manager.get_image(f"duel/arena_{arena_id}/backdrop.png")  # type: ignore[attr-defined]
    if arena_id != 0:
        return base
    # Moonlit Dojo carries the game's own sky trees, dimmed into night blue, at both 1x and 2x!
    foot = plants.CELLS["tree"]
    floor_y = _wy(14 * TILE_SIZE)
    trees = [(tx, plants.art("tree-sky", "tree", variant)) for variant, tx in enumerate((48, 336))]

    def compose(k: int) -> pygame.Surface:
        out = (base if k == 1 else hd.twin(base)).copy()
        for tx, tree in trees:
            src = (tree if k == 1 else hd.twin(tree)).copy()
            src.fill((118, 134, 178), special_flags=pygame.BLEND_RGB_MULT)
            out.blit(src, ((_wx(tx) - foot.ax) * k, (floor_y - foot.ay + 1) * k))
        return out

    return hd.painted(compose)


def build_tile_layer(stage: "ArenaStage", tilemap: object, arena: object, view_size: Tuple[int, int]) -> pygame.Surface:
    """Build the static arena tile layer at true 1x and 2x density via `hd.painted`."""
    from scripts import dressing

    vw, vh = view_size
    ox0 = (ARENA_W_PX - vw) // 2
    oy0 = (ARENA_H_PX - vh) // 2
    ts = TILE_SIZE
    tilemap._ensure_spatial_cache()  # type: ignore[attr-defined]
    grid = tilemap._tile_grid  # type: ignore[attr-defined]
    dress = dressing.Dresser(
        tilemap.tilemap,  # type: ignore[attr-defined]
        {"stone", "grass", "sand", "mars", "reef", "wreck", "jungle"},
        {"stone", "grass", "sand", "mars", "reef", "wreck", "jungle"},
        tile_grid=grid,
        solid_tiles=tilemap._solid_tiles,  # type: ignore[attr-defined]
        min_x=tilemap._min_solid_x,  # type: ignore[attr-defined]
    )

    # Pad outer frame borders in a shallow copy so ground.draw does not paint mossy top edges on the ceiling
    draw_grid = dict(grid)
    for tx in range(-1, 25):
        draw_grid[(tx, -1)] = {"type": "stone", "variant": 0, "pos": [tx, -1]}
        draw_grid[(tx, 15)] = {"type": "stone", "variant": 0, "pos": [tx, 15]}
    for ty in range(15):
        draw_grid[(-1, ty)] = {"type": "stone", "variant": 0, "pos": [-1, ty]}
        draw_grid[(24, ty)] = {"type": "stone", "variant": 0, "pos": [24, ty]}

    def paint(k: int) -> pygame.Surface:
        surf = pygame.Surface((vw * k, vh * k), pygame.SRCALPHA)
        for (tx, ty), tile in grid.items():
            ttype = tile["type"]
            at = ((tx * ts - ox0) * k, (ty * ts - oy0) * k)
            if ttype in ground.KINDS:
                masks = ground.draw(surf, at, draw_grid, tx, ty, ttype, k)
                d = dress.get(tx, ty)
                if d is not None and d[0] is not None:
                    surf.blit(dressing.gradient(d[0], ts * k), at, special_flags=pygame.BLEND_RGB_MULT)
                ground.cut(surf, at, masks)
            else:
                img = tilemap.get_image(tile)  # type: ignore[attr-defined]
                if img is not None:
                    surf.blit(img if k == 1 else hd.twin(img), at)
        stage.grade_tiles(surf, arena, scale=k)
        return surf

    return hd.painted(paint)


# ---------------------------------------------------------------------------
# Live ArenaStage (owns backdrop, animated props, ambient particles & lights)
# ---------------------------------------------------------------------------


class ArenaStage:
    """Render-only animated stage backdrop, props, particles, and dynamic lighting."""

    def __init__(self, arena_id: int, asset_manager: object) -> None:
        self.arena_id = arena_id % 3
        self.theme = ARENA_THEMES[self.arena_id]
        self._rng = random.Random(5000 + self.arena_id * 97)
        self._tick = 0

        self.backdrop = _bake_arena_backdrop(asset_manager, self.arena_id)
        self.lights: List[_LightAnchor] = list(ARENA_LIGHTS[self.arena_id])

        # Load cloud sprites (preserving 2x HD twins via hd.derive) for Arenas 0 & 2
        self._clouds: List[Tuple[pygame.Surface, float, float, float]] = []
        if self.arena_id in (0, 2):
            try:
                raw1 = asset_manager.get_image("clouds/cloud_1.png")  # type: ignore[attr-defined]
                raw2 = asset_manager.get_image("clouds/cloud_2.png")  # type: ignore[attr-defined]
                tint = (76, 102, 156) if self.arena_id == 0 else (255, 174, 118)
                alpha = 90 if self.arena_id == 0 else 135
                c1 = _tint_copy(raw1, tint, alpha)
                c2 = _tint_copy(raw2, tint, alpha)
                self._clouds = [
                    (c1, 42.0, 38.0, 0.08),
                    (c2, 238.0, 62.0, 0.13),
                    (c1, 326.0, 92.0, 0.06),
                ]
            except Exception:
                self._clouds = []

        self._particles: List[_AmbientParticle] = []
        self._transient_glows: List[_TransientGlow] = []
        self._init_particles()

        # Twinkling stars for Moonlit Dojo
        self._twinkle_stars: List[Tuple[int, int, float]] = []
        if self.arena_id == 0:
            for _ in range(18):
                self._twinkle_stars.append(
                    (self._rng.randint(24, STAGE_W - 24), self._rng.randint(12, 118), self._rng.uniform(0.0, math.tau))
                )

    def _init_particles(self) -> None:
        self._particles.clear()
        if self.arena_id == 0:
            for _ in range(18):
                self._particles.append(
                    _AmbientParticle(
                        x=self._rng.uniform(18, STAGE_W - 18),
                        y=self._rng.uniform(12, STAGE_H - 18),
                        vx=self._rng.uniform(-0.32, -0.10),
                        vy=self._rng.uniform(0.14, 0.34),
                        phase=self._rng.uniform(0.0, math.tau),
                        size=2,
                        color=self._rng.choice([(255, 186, 208), (248, 154, 184), (255, 214, 228)]),
                        fg=self._rng.random() < 0.35,
                        kind="petal",
                    )
                )
            for _ in range(10):
                self._particles.append(
                    _AmbientParticle(
                        x=self._rng.uniform(24, STAGE_W - 24),
                        y=self._rng.uniform(120, STAGE_H - 22),
                        vx=self._rng.uniform(-0.08, 0.08),
                        vy=self._rng.uniform(-0.06, 0.06),
                        phase=self._rng.uniform(0.0, math.tau),
                        size=1,
                        color=(255, 232, 136),
                        fg=True,
                        kind="firefly",
                    )
                )
        elif self.arena_id == 1:
            for _ in range(20):
                self._particles.append(
                    _AmbientParticle(
                        x=self._rng.uniform(20, STAGE_W - 20),
                        y=self._rng.uniform(16, STAGE_H - 20),
                        vx=self._rng.uniform(-0.08, 0.08),
                        vy=self._rng.uniform(-0.14, -0.03),
                        phase=self._rng.uniform(0.0, math.tau),
                        size=1,
                        color=self._rng.choice([(110, 232, 255), (186, 134, 255), (160, 248, 255)]),
                        fg=self._rng.random() < 0.4,
                        kind="spore",
                    )
                )
            brazier_xs = (_wx(9.25 * TILE_SIZE), _wx(14.75 * TILE_SIZE), _wx(3.5 * TILE_SIZE), _wx(20.5 * TILE_SIZE))
            for idx in range(12):
                bx = brazier_xs[idx % len(brazier_xs)]
                by = _wy(13.0 * TILE_SIZE) if idx % 4 < 2 else _wy(4.1 * TILE_SIZE)
                self._particles.append(
                    _AmbientParticle(
                        x=bx + self._rng.uniform(-5, 5),
                        y=by - self._rng.uniform(0, 36),
                        vx=self._rng.uniform(-0.12, 0.12),
                        vy=self._rng.uniform(-0.55, -0.22),
                        phase=self._rng.uniform(0.0, math.tau),
                        size=1,
                        color=self._rng.choice([(255, 168, 72), (255, 218, 112), (236, 98, 44)]),
                        fg=False,
                        kind="ember",
                    )
                )
        else:
            for _ in range(18):
                self._particles.append(
                    _AmbientParticle(
                        x=self._rng.uniform(18, STAGE_W - 18),
                        y=self._rng.uniform(12, STAGE_H - 18),
                        vx=self._rng.uniform(0.38, 0.82),
                        vy=self._rng.uniform(0.08, 0.26),
                        phase=self._rng.uniform(0.0, math.tau),
                        size=2,
                        color=self._rng.choice([(236, 86, 58), (252, 156, 62), (255, 206, 92)]),
                        fg=self._rng.random() < 0.35,
                        kind="leaf",
                    )
                )
            for _ in range(9):
                self._particles.append(
                    _AmbientParticle(
                        x=self._rng.uniform(18, STAGE_W - 18),
                        y=self._rng.uniform(22, STAGE_H - 36),
                        vx=self._rng.uniform(1.1, 2.0),
                        vy=self._rng.uniform(-0.04, 0.04),
                        phase=self._rng.uniform(0.0, math.tau),
                        size=1,
                        color=(255, 224, 158),
                        fg=False,
                        kind="streak",
                    )
                )

    def add_impact_glow(
        self, world_x: float, world_y: float, color: RGB, radius: int = 44, life: int = 12, strength: float = 0.85
    ) -> None:
        self._transient_glows.append(_TransientGlow(world_x, world_y, radius, color, life, life, strength))

    def update(self) -> None:
        self._tick += 1

        for i, (img, cx, cy, spd) in enumerate(self._clouds):
            cx += spd
            if cx > STAGE_W + 10:
                cx = -float(img.get_width()) - 6.0
            self._clouds[i] = (img, cx, cy, spd)

        brazier_xs = (_wx(9.25 * TILE_SIZE), _wx(14.75 * TILE_SIZE), _wx(3.5 * TILE_SIZE), _wx(20.5 * TILE_SIZE))
        for idx, p in enumerate(self._particles):
            p.phase += 0.07
            if p.kind in ("petal", "leaf"):
                p.x += p.vx + math.sin(p.phase) * 0.18
                p.y += p.vy + math.cos(p.phase * 1.3) * 0.08
            elif p.kind == "firefly":
                p.x += math.sin(p.phase * 0.7) * 0.22
                p.y += math.cos(p.phase * 0.9) * 0.16
            elif p.kind == "ember":
                p.x += p.vx + math.sin(p.phase * 1.4) * 0.16
                p.y += p.vy
                if p.y < 14 or self._rng.random() < 0.015:
                    bx = brazier_xs[idx % len(brazier_xs)]
                    by = _wy(13.0 * TILE_SIZE) if idx % 4 < 2 else _wy(4.1 * TILE_SIZE)
                    p.x = bx + self._rng.uniform(-4, 4)
                    p.y = by - 2
                    continue
            else:
                p.x += p.vx
                p.y += p.vy + math.sin(p.phase) * 0.05

            if p.x < 16:
                p.x = float(STAGE_W - 18)
            elif p.x > STAGE_W - 16:
                p.x = 18.0
            if p.y < 10:
                p.y = float(STAGE_H - 16)
            elif p.y > STAGE_H - 12:
                p.y = 14.0

        self._transient_glows = [g for g in self._transient_glows if self._decay_glow(g)]

    @staticmethod
    def _decay_glow(g: _TransientGlow) -> bool:
        g.life -= 1
        return g.life > 0

    def _draw_hanging_lantern(self, surf: pygame.Surface, anchor_x: int, anchor_y: int, phase: float) -> None:
        sway = math.sin(self._tick * 0.045 + phase) * 2.2
        lx = round(anchor_x + sway)
        ly = anchor_y + 10
        gpu_renderer.draw_line(surf, (44, 34, 42), (anchor_x, anchor_y), (lx, ly - 5))
        surf.blit(_lantern(), (lx - 4, ly - 5))
        gpu_renderer.draw_line(surf, (186, 56, 48), (lx, ly + 6), (round(lx + sway * 0.4), ly + 9))

    def _draw_flame_at(self, surf: pygame.Surface, cx: int, cy: int, phase: float) -> None:
        t = self._tick * 0.24 + phase
        h = 6 + round(math.sin(t) * 1.6 + math.cos(t * 1.7) * 0.9)
        dx = round(math.sin(t * 1.3) * 1.2)
        surf.blit(_flame(h, dx), (cx - 4, cy - _FLAME_H))

    def _draw_pagoda_banner(self, surf: pygame.Surface, x: int, y_top: int, length: int, phase: float) -> None:
        turn = (self._tick * 0.09 + phase) / math.tau
        surf.blit(_banner(length, round(turn * _BANNER_FRAMES) % _BANNER_FRAMES), (x - _BANNER_PAD, y_top))

    def _draw_particles(self, surf: pygame.Surface, fg: bool) -> None:
        for p in self._particles:
            if p.fg != fg:
                continue
            ix, iy = round(p.x), round(p.y)
            if p.kind == "firefly":
                pulse = 0.5 + 0.5 * math.sin(p.phase * 1.4)
                if pulse > 0.25:
                    col = (round(p.color[0] * pulse), round(p.color[1] * pulse), round(p.color[2] * pulse))
                    gpu_renderer.draw_rect(surf, col, (ix, iy, 1, 1))
                    if pulse > 0.72:
                        glow = radial_glow(6, 6, p.color, 0.35 * pulse)
                        if glow is not None:
                            surf.blit(glow, (ix - 6, iy - 6), special_flags=pygame.BLEND_RGB_ADD)
            elif p.kind == "streak":
                gpu_renderer.draw_line(surf, p.color, (ix, iy), (ix + 7, iy), 1)
            elif p.kind in ("petal", "leaf"):
                w_p = 2 if math.sin(p.phase * 1.8) > 0 else 1
                gpu_renderer.draw_rect(surf, p.color, (ix, iy, w_p, 2))
            else:
                gpu_renderer.draw_rect(surf, p.color, (ix, iy, p.size, p.size))

    def render_background(self, surf: pygame.Surface) -> None:
        """Draw the 1x/2x stage backdrop, drifting clouds, animated props & background particles."""
        surf.blit(self.backdrop, (0, 0))

        if self.arena_id == 0:
            for sx, sy, ph in self._twinkle_stars:
                tw = 0.5 + 0.5 * math.sin(self._tick * 0.06 + ph)
                if tw > 0.55:
                    v = round(170 + 85 * tw)
                    gpu_renderer.draw_rect(surf, (v - 8, v, 255), (sx, sy, 1, 1))

        # Slow drifting clouds, cut off at the dark frame around the arena
        for img, cx, cy, _ in self._clouds:
            x, w = round(cx), img.get_width()
            left, right = max(x, FRAME_W), min(x + w, STAGE_W - FRAME_W)
            if left < right:
                surf.blit(img, (left, round(cy)), (left - x, 0, right - left, img.get_height()))

        if self.arena_id == 0:
            self._draw_hanging_lantern(surf, _wx(9.5 * TILE_SIZE), _wy(8 * TILE_SIZE), 0.3)
            self._draw_hanging_lantern(surf, _wx(14.5 * TILE_SIZE), _wy(8 * TILE_SIZE), 2.0)
            self._draw_hanging_lantern(surf, _wx(3.0 * TILE_SIZE), _wy(6 * TILE_SIZE), 1.1)
            self._draw_hanging_lantern(surf, _wx(21.0 * TILE_SIZE), _wy(6 * TILE_SIZE), 3.4)
        elif self.arena_id == 1:
            self._draw_flame_at(surf, _wx(9.25 * TILE_SIZE), _wy(14 * TILE_SIZE) - 14, 0.2)
            self._draw_flame_at(surf, _wx(14.75 * TILE_SIZE), _wy(14 * TILE_SIZE) - 14, 1.8)
            self._draw_flame_at(surf, _wx(3.5 * TILE_SIZE), _wy(5 * TILE_SIZE) - 14, 0.9)
            self._draw_flame_at(surf, _wx(20.5 * TILE_SIZE), _wy(5 * TILE_SIZE) - 14, 2.6)
        else:
            self._draw_pagoda_banner(surf, _wx(3.8 * TILE_SIZE), _wy(6 * TILE_SIZE), 22, 0.0)
            self._draw_pagoda_banner(surf, _wx(20.2 * TILE_SIZE), _wy(6 * TILE_SIZE), 22, 1.5)
            self._draw_pagoda_banner(surf, _wx(10.0 * TILE_SIZE), _wy(9 * TILE_SIZE), 24, 0.7)
            self._draw_pagoda_banner(surf, _wx(14.0 * TILE_SIZE), _wy(9 * TILE_SIZE), 24, 2.3)
            self._draw_flame_at(surf, _wx(6.5 * TILE_SIZE), _wy(11 * TILE_SIZE) - 14, 0.5)
            self._draw_flame_at(surf, _wx(17.5 * TILE_SIZE), _wy(11 * TILE_SIZE) - 14, 2.1)
            self._draw_flame_at(surf, _wx(2.5 * TILE_SIZE), _wy(14 * TILE_SIZE) - 14, 1.2)
            self._draw_flame_at(surf, _wx(21.5 * TILE_SIZE), _wy(14 * TILE_SIZE) - 14, 2.9)

        self._draw_particles(surf, fg=False)

    def grade_tiles(self, tile_surf: pygame.Surface, arena: Optional[object] = None, scale: int = 1) -> None:
        """Grade solid tiles into the arena's lighting mood at pixel density `scale` (1 or 2).

        Bakes once into the static tile layer (zero per-frame cost):
        1. Soft grounding drop-shadows beneath floating ledges.
        2. Crisp 1-game-px dark ink silhouette contour.
        3. Theme-matched ambient bounce lift & top-edge specular rim light.
        """
        th = self.theme
        solids = getattr(arena, "solids", None)
        if solids is None:
            solids = get_arena(self.arena_id).solids
        ts = TILE_SIZE * scale
        k = scale

        graded = tile_surf.copy()
        graded.fill((*th.tile_tint, 255), special_flags=pygame.BLEND_RGBA_MULT)
        lift = pygame.Surface(graded.get_size(), pygame.SRCALPHA)
        for tx, ty in solids:
            pygame.draw.rect(lift, (*th.tile_lift, 0), (_wx(tx * TILE_SIZE) * k, _wy(ty * TILE_SIZE) * k, ts, ts))
        graded.blit(lift, (0, 0), special_flags=pygame.BLEND_RGB_ADD)

        solid_mask = pygame.Surface(graded.get_size(), pygame.SRCALPHA)
        for tx, ty in solids:
            pygame.draw.rect(
                solid_mask, (255, 255, 255, 255), (_wx(tx * TILE_SIZE) * k, _wy(ty * TILE_SIZE) * k, ts, ts)
            )
        mask = pygame.mask.from_surface(solid_mask)
        outline = mask.to_surface(setcolor=(*th.outline_rgb, 240), unsetcolor=(0, 0, 0, 0))

        tile_surf.fill((0, 0, 0, 0))

        # 1. Soft drop shadows below floating ledges and along exposed side walls
        for tx, ty in solids:
            if not (1 <= tx <= 22 and 1 <= ty <= 13):
                continue
            rx, ry = _wx(tx * TILE_SIZE) * k, _wy(ty * TILE_SIZE) * k
            if (tx, ty + 1) not in solids:
                for dy_s, alpha_s in ((1, 130), (2, 85), (3, 45), (4, 20)):
                    pygame.draw.rect(tile_surf, (4, 6, 14, alpha_s), (rx, ry + ts + (dy_s - 1) * k, ts, k))
            if (tx - 1, ty) not in solids:
                pygame.draw.rect(tile_surf, (4, 6, 14, 70), (rx - 2 * k, ry, 2 * k, ts))
            if (tx + 1, ty) not in solids:
                pygame.draw.rect(tile_surf, (4, 6, 14, 70), (rx + ts, ry, 2 * k, ts))

        # 2. Crisp silhouette outline behind solid geometry
        out_off = k
        for odx, ody in ((-out_off, 0), (out_off, 0), (0, -out_off), (0, out_off)):
            tile_surf.blit(outline, (odx, ody))

        # 3. Graded tile art
        tile_surf.blit(graded, (0, 0))

        # 4. Environmental rim light along walkable platform tops & exposed pillar faces
        rim_layer = pygame.Surface(tile_surf.get_size(), pygame.SRCALPHA)
        for tx, ty in solids:
            rx, ry = _wx(tx * TILE_SIZE) * k, _wy(ty * TILE_SIZE) * k
            is_interior = 1 <= tx <= 22 and 1 <= ty <= 13
            if ty > 0 and (tx, ty - 1) not in solids and 1 <= tx <= 22:
                if not (self.arena_id == 0 and ty == 14):
                    pygame.draw.rect(rim_layer, (*th.rim_top, 205), (rx, ry, ts, k))
                    pygame.draw.rect(rim_layer, (*th.rim_bevel, 95), (rx, ry + k, ts, k))
            if is_interior:
                if (tx - 1, ty) not in solids:
                    pygame.draw.rect(rim_layer, (*th.rim_side, 125), (rx, ry + k, k, ts - 2 * k))
                if (tx + 1, ty) not in solids:
                    pygame.draw.rect(rim_layer, (*th.rim_side, 125), (rx + ts - k, ry + k, k, ts - 2 * k))
                if (tx, ty + 1) not in solids:
                    pygame.draw.rect(rim_layer, (*th.outline_rgb, 165), (rx, ry + ts - k, ts, k))
            if tx == 0 and 1 <= ty <= 13:
                pygame.draw.rect(rim_layer, (*th.rim_side, 105), (rx + ts - k, ry, k, ts))
            elif tx == 23 and 1 <= ty <= 13:
                pygame.draw.rect(rim_layer, (*th.rim_side, 105), (rx, ry, k, ts))

        tile_surf.blit(rim_layer, (0, 0))

    def render_foreground_fx(
        self,
        surf: pygame.Surface,
        fighters: Sequence[object],
        projectiles: Sequence[object],
        fighter_skins: Sequence[int],
    ) -> None:
        """Render additive local lights, combat auras, foreground particles, and soft vignette."""
        for lt in self.lights:
            strength = lt.strength
            if lt.flicker_amp > 0.0:
                strength += math.sin(self._tick * lt.flicker_freq + lt.phase) * lt.flicker_amp
            glow = radial_glow(lt.rx, lt.ry, lt.color, max(0.05, strength))
            if glow is not None:
                surf.blit(glow, (_wx(lt.x) - lt.rx, _wy(lt.y) - lt.ry), special_flags=pygame.BLEND_RGB_ADD)

        for idx, f in enumerate(fighters):
            skin_idx = fighter_skins[idx] % len(DASH_GLOW_COLORS)
            skin_col = DASH_GLOW_COLORS[skin_idx]
            if getattr(f, "dash_active", False):
                glow = radial_glow(28, 22, skin_col, 0.65)
                if glow is not None:
                    surf.blit(glow, (_wx(f.cx) - 28, _wy(f.cy) - 22), special_flags=pygame.BLEND_RGB_ADD)  # type: ignore[attr-defined]
            elif getattr(f, "slash_vfx", 0) > 0:
                s_col = (130, 232, 255) if idx == 0 else skin_col
                sx, sy, sw, sh = f.slash_box()  # type: ignore[attr-defined]
                glow = radial_glow(26, 22, s_col, 0.55 * (f.slash_vfx / 7.0))  # type: ignore[attr-defined]
                if glow is not None:
                    surf.blit(
                        glow,
                        (_wx(sx + sw * 0.5) - 26, _wy(sy + sh * 0.5) - 22),
                        special_flags=pygame.BLEND_RGB_ADD,
                    )

        for proj in projectiles:
            if getattr(proj, "parried", False):
                glow = radial_glow(18, 18, (255, 214, 92), 0.85)
                if glow is not None:
                    surf.blit(glow, (_wx(proj.x) - 18, _wy(proj.y) - 18), special_flags=pygame.BLEND_RGB_ADD)  # type: ignore[attr-defined]
            else:
                p_col = (128, 228, 255) if getattr(proj, "owner", 0) == 0 else (255, 118, 146)
                glow = radial_glow(12, 12, p_col, 0.45)
                if glow is not None:
                    surf.blit(glow, (_wx(proj.x) - 12, _wy(proj.y) - 12), special_flags=pygame.BLEND_RGB_ADD)  # type: ignore[attr-defined]

        for g in self._transient_glows:
            frac = g.life / max(1, g.max_life)
            rad = max(8, round(g.radius * (0.65 + 0.55 * (1.0 - frac))))
            glow = radial_glow(rad, rad, g.color, g.strength * frac)
            if glow is not None:
                surf.blit(glow, (_wx(g.x) - rad, _wy(g.y) - rad), special_flags=pygame.BLEND_RGB_ADD)

        self._draw_particles(surf, fg=True)
        surf.blit(_get_vignette(self.theme.vignette_alpha), (0, 0))


_THUMB_CACHE: Dict[Tuple[int, int, int], pygame.Surface] = {}


def get_arena_thumbnail(arena_id: int, asset_manager: object, size: Tuple[int, int]) -> pygame.Surface:
    """Render & cache a crisp mini preview of an arena from its 2x HD art + platforms."""
    aid = arena_id % 3
    key = (aid, size[0], size[1])
    hit = _THUMB_CACHE.get(key)
    if hit is not None:
        return hit

    stage = ArenaStage(aid, asset_manager)
    full = pygame.Surface((STAGE_W, STAGE_H))
    stage.render_background(full)

    arena = get_arena(aid)
    block_col = (54, 64, 96) if aid == 0 else ((58, 56, 84) if aid == 1 else (142, 92, 66))
    top_col = (94, 152, 96) if aid == 0 else ((104, 108, 146) if aid == 1 else (238, 174, 110))
    for tx, ty in arena.solids:
        rx, ry = _wx(tx * TILE_SIZE), _wy(ty * TILE_SIZE)
        pygame.draw.rect(full, block_col, (rx, ry, TILE_SIZE, TILE_SIZE))
        if (tx, ty - 1) not in arena.solids and ty > 0:
            pygame.draw.rect(full, top_col, (rx, ry, TILE_SIZE, 3))

    stage.render_foreground_fx(full, (), (), ())
    thumb = pygame.transform.smoothscale(full, size)
    _THUMB_CACHE[key] = thumb
    return thumb
