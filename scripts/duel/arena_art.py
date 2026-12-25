"""Bespoke pixel-art stage aesthetics, lighting, and living atmosphere for Shadow Duel arenas.

Strictly render-only (zero simulation RNG, zero physics or collision changes). All three
arenas share the exact 24x15-tile (384x240 px) geometry inside a 416x256 viewport, while
each receives its own handcrafted visual identity:

- Arena 0 (Moonlit Dojo): Midnight sakura shrine under a luminous full moon, misty mountain
  silhouettes, grand vermilion Torii gate, shoji timber panels, swaying paper lanterns,
  stone tōrō, silver moonbeams, drifting cherry-blossom petals, and golden fireflies.
- Arena 1 (Twin Pillars): Subterranean cavern sanctum with vaulted rock ribs, stalactites,
  glowing cyan/amethyst crystal clusters, carved rune pillars, flickering iron braziers,
  rising embers, and bioluminescent cavern spores.
- Arena 2 (Sky Pagoda): High-altitude vermilion sunset above a drifting golden sea of
  clouds, curved Kawarabuki pagoda eaves, temple columns, rippling crimson/gold banners,
  bronze incense braziers, wind streaks, and autumn leaves.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, List, Optional, Sequence, Tuple

import pygame

from scripts import gpu_renderer, hd, plants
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


def _lerp_rgb(a: RGB, b: RGB, t: float) -> RGB:
    t = max(0.0, min(1.0, t))
    return (
        round(a[0] + (b[0] - a[0]) * t),
        round(a[1] + (b[1] - a[1]) * t),
        round(a[2] + (b[2] - a[2]) * t),
    )


def _fill_vertical_gradient(surf: pygame.Surface, stops: Sequence[Tuple[float, RGB]]) -> None:
    w, h = surf.get_size()
    for y in range(h):
        t = y / max(1, h - 1)
        col = stops[-1][1]
        for i in range(len(stops) - 1):
            t0, c0 = stops[i]
            t1, c1 = stops[i + 1]
            if t0 <= t <= t1:
                u = (t - t0) / max(1e-6, t1 - t0)
                col = _lerp_rgb(c0, c1, u)
                break
        pygame.draw.line(surf, col, (0, y), (w - 1, y))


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

# Pre-baked vignette cache keyed by alpha
_VIGNETTE_CACHE: Dict[int, pygame.Surface] = {}


def _get_vignette(alpha: int) -> pygame.Surface:
    hit = _VIGNETTE_CACHE.get(alpha)
    if hit is not None:
        return hit
    surf = hd.plain(pygame.Surface((STAGE_W, STAGE_H), pygame.SRCALPHA))
    # Build smooth frame darkening via concentric border strips (fast, zero numpy dependency)
    border_x = 58
    border_y = 40
    steps = 18
    for i in range(steps):
        frac = 1.0 - i / steps  # 1 at outer edge -> 0 inward
        a = round(alpha * (frac**2.1) * 0.24)
        if a <= 0:
            continue
        ix = round(i * border_x / steps)
        iy = round(i * border_y / steps)
        # Top, bottom, left, right strips
        pygame.draw.rect(surf, (4, 6, 14, a), (0, iy, STAGE_W, max(2, border_y // steps + 1)))
        pygame.draw.rect(
            surf,
            (4, 6, 14, a),
            (0, STAGE_H - iy - max(2, border_y // steps + 1), STAGE_W, max(2, border_y // steps + 1)),
        )
        pygame.draw.rect(surf, (4, 6, 14, a), (ix, 0, max(2, border_x // steps + 1), STAGE_H))
        pygame.draw.rect(
            surf,
            (4, 6, 14, a),
            (STAGE_W - ix - max(2, border_x // steps + 1), 0, max(2, border_x // steps + 1), STAGE_H),
        )
    _VIGNETTE_CACHE[alpha] = surf
    return surf


# ---------------------------------------------------------------------------
# Static Pixel-Art Stage Bakers (run once per arena!)
# ---------------------------------------------------------------------------


def _draw_mountain_ridge(
    surf: pygame.Surface,
    base_y: int,
    amp: int,
    freq: float,
    phase: float,
    color: RGB,
    rim_color: Optional[RGB] = None,
) -> None:
    w, h = surf.get_size()
    pts: List[Tuple[int, int]] = [(0, h)]
    crest: List[Tuple[int, int]] = []
    for x in range(0, w + 4, 4):
        y = round(
            base_y
            - amp * (0.55 + 0.45 * math.sin(x * freq + phase))
            - amp * 0.28 * math.sin(x * freq * 2.3 + phase * 1.7)
            - amp * 0.14 * math.cos(x * freq * 4.7 + 0.5)
        )
        pts.append((x, y))
        crest.append((x, y))
    pts.append((w, h))
    pygame.draw.polygon(surf, color, pts)
    if rim_color is not None and len(crest) >= 2:
        pygame.draw.lines(surf, rim_color, False, crest, 1)


def _draw_torii_gate(surf: pygame.Surface, cx: int, floor_y: int) -> None:
    """Draw a grand weathered vermilion Torii shrine gate resting cleanly on the dojo floor."""
    vermilion = (144, 44, 48)
    vermilion_hi = (176, 62, 62)
    vermilion_sh = (96, 28, 34)
    cap_dark = (30, 32, 48)
    cap_rim = (64, 72, 98)
    plinth = (42, 44, 62)
    plinth_hi = (68, 72, 96)

    pillar_h = 74
    half_span = 40
    top_y = floor_y - pillar_h

    # Subtle dark backing shadow behind columns for depth
    for side in (-1, 1):
        px = cx + side * half_span
        # Stone plinth bases (nemaki)
        pygame.draw.rect(surf, plinth, (px - 6, floor_y - 11, 12, 11))
        pygame.draw.rect(surf, plinth_hi, (px - 5, floor_y - 11, 4, 10))
        # Main vertical pillars (hashira)
        pygame.draw.rect(surf, vermilion, (px - 4, top_y + 8, 8, pillar_h - 19))
        pygame.draw.rect(surf, vermilion_hi, (px - 3, top_y + 8, 2, pillar_h - 19))
        pygame.draw.rect(surf, vermilion_sh, (px + 2, top_y + 8, 2, pillar_h - 19))

    # Lower tie beam (nuki) extending past pillars
    nuki_y = top_y + 20
    pygame.draw.rect(surf, vermilion, (cx - half_span - 14, nuki_y, (half_span + 14) * 2, 6))
    pygame.draw.rect(surf, vermilion_hi, (cx - half_span - 14, nuki_y, (half_span + 14) * 2, 2))
    pygame.draw.rect(surf, vermilion_sh, (cx - half_span - 14, nuki_y + 4, (half_span + 14) * 2, 2))
    # Wedges (kusabi)
    for side in (-1, 1):
        px = cx + side * half_span
        pygame.draw.rect(surf, cap_dark, (px - 6, nuki_y - 1, 12, 8), 1)

    # Center strut & sacred plaque (gakuzuka)
    pygame.draw.rect(surf, cap_dark, (cx - 6, top_y + 9, 12, 13))
    pygame.draw.rect(surf, (196, 158, 84), (cx - 4, top_y + 11, 8, 9), 1)
    pygame.draw.line(surf, (224, 192, 116), (cx, top_y + 13), (cx, top_y + 18))

    # Upper lintel (kasagi) with classic upturned tips
    beam_w = half_span + 20
    pygame.draw.rect(surf, vermilion, (cx - beam_w + 4, top_y + 5, (beam_w - 4) * 2, 6))
    pygame.draw.rect(surf, vermilion_sh, (cx - beam_w + 4, top_y + 9, (beam_w - 4) * 2, 2))
    # Dark roof cap with upturned wingtips
    roof_pts = [
        (cx - beam_w - 5, top_y - 1),
        (cx - beam_w + 8, top_y + 2),
        (cx + beam_w - 8, top_y + 2),
        (cx + beam_w + 5, top_y - 1),
        (cx + beam_w + 2, top_y + 6),
        (cx - beam_w - 2, top_y + 6),
    ]
    pygame.draw.polygon(surf, cap_dark, roof_pts)
    pygame.draw.line(surf, cap_rim, (cx - beam_w - 4, top_y), (cx - beam_w + 8, top_y + 2))
    pygame.draw.line(surf, cap_rim, (cx - beam_w + 8, top_y + 2), (cx + beam_w - 8, top_y + 2))
    pygame.draw.line(surf, cap_rim, (cx + beam_w - 8, top_y + 2), (cx + beam_w + 4, top_y))


def _draw_shoji_bay(surf: pygame.Surface, x0: int, y0: int, w: int, h: int) -> None:
    """Draw a recessed warm-lit Japanese shoji wood-lattice panel beneath a dojo ledge."""
    frame_dark = (34, 24, 28)
    frame_mid = (62, 42, 38)
    paper_warm = (118, 94, 72)
    paper_glow = (158, 124, 84)
    paper_dim = (84, 68, 58)

    # Outer cedar posts reaching the floor
    pygame.draw.rect(surf, frame_dark, (x0, y0, w, h))
    pygame.draw.rect(surf, frame_mid, (x0 + 1, y0, 4, h))
    pygame.draw.rect(surf, frame_mid, (x0 + w - 5, y0, 4, h))

    # Inner shoji paper panels
    inner_x = x0 + 6
    inner_w = w - 12
    inner_y = y0 + 4
    inner_h = h - 14
    if inner_w > 6 and inner_h > 6:
        pygame.draw.rect(surf, paper_dim, (inner_x, inner_y, inner_w, inner_h))
        # Warm soft center light inside screen
        pygame.draw.rect(surf, paper_warm, (inner_x + 3, inner_y + 3, inner_w - 6, inner_h - 6))
        pygame.draw.rect(surf, paper_glow, (inner_x + 7, inner_y + 6, max(4, inner_w - 14), max(4, inner_h - 14)))
        # Crisp lattice muntins
        cols = max(2, inner_w // 12)
        rows = max(2, inner_h // 10)
        for c in range(1, cols):
            lx = inner_x + round(c * inner_w / cols)
            pygame.draw.line(surf, frame_dark, (lx, inner_y), (lx, inner_y + inner_h - 1))
        for r in range(1, rows):
            ly = inner_y + round(r * inner_h / rows)
            pygame.draw.line(surf, frame_dark, (inner_x, ly), (inner_x + inner_w - 1, ly))
        pygame.draw.rect(surf, frame_mid, (inner_x - 1, inner_y - 1, inner_w + 2, inner_h + 2), 1)

    # Wooden kickboard base
    pygame.draw.rect(surf, frame_mid, (x0 + 5, y0 + h - 10, w - 10, 10))
    pygame.draw.line(surf, (84, 58, 48), (x0 + 5, y0 + h - 10), (x0 + w - 6, y0 + h - 10))


def _draw_stone_toro(surf: pygame.Surface, cx: int, floor_y: int) -> None:
    """Draw a traditional mossy stone garden lantern (Tōrō) resting on the floor."""
    st_dark = (46, 52, 72)
    st_mid = (72, 80, 106)
    st_hi = (108, 118, 148)
    # Pedestal & shaft
    pygame.draw.rect(surf, st_dark, (cx - 6, floor_y - 4, 12, 4))
    pygame.draw.rect(surf, st_mid, (cx - 5, floor_y - 4, 8, 2))
    pygame.draw.rect(surf, st_dark, (cx - 3, floor_y - 15, 6, 11))
    pygame.draw.rect(surf, st_mid, (cx - 2, floor_y - 15, 3, 11))
    # Firebox
    pygame.draw.rect(surf, st_mid, (cx - 5, floor_y - 23, 10, 8))
    pygame.draw.rect(surf, (255, 206, 112), (cx - 2, floor_y - 21, 4, 4))
    pygame.draw.rect(surf, (255, 244, 204), (cx - 1, floor_y - 20, 2, 2))
    # Pagoda cap roof
    pygame.draw.polygon(
        surf,
        st_dark,
        [(cx - 8, floor_y - 23), (cx, floor_y - 29), (cx + 8, floor_y - 23)],
    )
    pygame.draw.line(surf, st_hi, (cx - 6, floor_y - 24), (cx, floor_y - 28))
    pygame.draw.rect(surf, st_hi, (cx - 1, floor_y - 31, 2, 2))


def _draw_crystal_cluster(
    surf: pygame.Surface, cx: int, base_y: int, palette: Tuple[RGB, RGB, RGB], flip: bool = False
) -> None:
    """Draw a faceted glowing crystal cluster rooted on cavern stone."""
    dark, mid, bright = palette
    s = -1 if flip else 1
    shards = [
        # (dx_tip, height, half_w)
        (s * -2, 16, 3),
        (s * 5, 11, 2),
        (s * -7, 8, 2),
    ]
    for dx, h, hw in shards:
        bx = cx + dx // 2
        pts = [(bx - hw, base_y), (cx + dx, base_y - h), (bx + hw, base_y)]
        pygame.draw.polygon(surf, dark, pts)
        # Lit facet on one side
        lit_pts = [(bx - hw + 1, base_y), (cx + dx, base_y - h), (bx, base_y)]
        pygame.draw.polygon(surf, mid, lit_pts)
        pygame.draw.line(surf, bright, (cx + dx, base_y - h + 1), (bx - 1, base_y - max(2, h // 3)))


def _draw_brazier_stand(surf: pygame.Surface, cx: int, floor_y: int, bronze: bool = False) -> None:
    """Draw a wrought-iron or bronze temple brazier bowl."""
    dark = (58, 38, 30) if bronze else (38, 42, 56)
    mid = (118, 76, 48) if bronze else (68, 74, 94)
    hi = (176, 126, 76) if bronze else (110, 118, 144)
    # Tripod legs
    pygame.draw.line(surf, dark, (cx - 5, floor_y - 1), (cx - 3, floor_y - 8), 2)
    pygame.draw.line(surf, dark, (cx + 5, floor_y - 1), (cx + 3, floor_y - 8), 2)
    pygame.draw.line(surf, mid, (cx, floor_y - 1), (cx, floor_y - 8), 1)
    # Bowl
    pygame.draw.polygon(
        surf,
        dark,
        [(cx - 7, floor_y - 13), (cx + 7, floor_y - 13), (cx + 4, floor_y - 8), (cx - 4, floor_y - 8)],
    )
    pygame.draw.line(surf, hi, (cx - 7, floor_y - 13), (cx + 7, floor_y - 13), 1)
    # Glowing coal bed
    pygame.draw.rect(surf, (214, 72, 32), (cx - 4, floor_y - 14, 8, 2))


def _draw_pagoda_eave(surf: pygame.Surface, x0: int, y_top: int, width: int) -> None:
    """Draw a classic upturned Kawarabuki pagoda roof trim crowning a terrace."""
    slate_dark = (34, 30, 48)
    slate_mid = (58, 52, 78)
    slate_hi = (98, 86, 118)
    gold = (224, 174, 82)
    beam = (132, 38, 42)
    beam_hi = (174, 58, 54)

    # Vermilion eaves fascia beam tucked right along the platform underside/top edge
    pygame.draw.rect(surf, beam, (x0 - 4, y_top - 4, width + 8, 4))
    pygame.draw.line(surf, beam_hi, (x0 - 4, y_top - 4), (x0 + width + 4, y_top - 4))
    # Upturned roof silhouette resting gracefully behind the top edge
    pts = [
        (x0 - 11, y_top - 8),
        (x0 - 2, y_top - 12),
        (x0 + width + 2, y_top - 12),
        (x0 + width + 11, y_top - 8),
        (x0 + width + 6, y_top - 3),
        (x0 - 6, y_top - 3),
    ]
    pygame.draw.polygon(surf, slate_dark, pts)
    pygame.draw.polygon(
        surf,
        slate_mid,
        [(x0 - 6, y_top - 6), (x0, y_top - 11), (x0 + width, y_top - 11), (x0 + width + 6, y_top - 6)],
    )
    # Ribbed tile lines
    for rx in range(x0 + 2, x0 + width, 6):
        pygame.draw.line(surf, slate_dark, (rx, y_top - 11), (rx, y_top - 5))
    # Highlight ridge + golden corner ornaments
    pygame.draw.line(surf, slate_hi, (x0 - 1, y_top - 12), (x0 + width + 1, y_top - 12))
    pygame.draw.rect(surf, gold, (x0 - 11, y_top - 9, 3, 2))
    pygame.draw.rect(surf, gold, (x0 + width + 9, y_top - 9, 3, 2))


def _draw_temple_column(surf: pygame.Surface, cx: int, y_top: int, y_bot: int) -> None:
    """Draw a slender vermilion pagoda support column between two platform tiers."""
    if y_bot <= y_top:
        return
    pygame.draw.rect(surf, (88, 26, 34), (cx - 4, y_top, 8, y_bot - y_top))
    pygame.draw.rect(surf, (132, 42, 46), (cx - 3, y_top, 5, y_bot - y_top))
    pygame.draw.rect(surf, (176, 70, 62), (cx - 2, y_top, 2, y_bot - y_top))
    # Gold collar rings at top & bottom
    pygame.draw.rect(surf, (214, 164, 78), (cx - 4, y_top + 1, 8, 2))
    pygame.draw.rect(surf, (214, 164, 78), (cx - 4, y_bot - 4, 8, 2))


def _bake_moonlit_dojo(am: object) -> Tuple[pygame.Surface, List[_LightAnchor]]:
    surf = pygame.Surface((STAGE_W, STAGE_H))
    # 1. Deep midnight indigo sky gradient
    _fill_vertical_gradient(
        surf,
        [
            (0.00, (7, 11, 28)),
            (0.32, (14, 24, 54)),
            (0.68, (26, 42, 78)),
            (1.00, (16, 26, 48)),
        ],
    )

    # 2. Distant stars (deterministic)
    rng = random.Random(1001)
    for _ in range(52):
        sx = rng.randint(18, STAGE_W - 18)
        sy = rng.randint(10, 128)
        b = rng.randint(120, 225)
        surf.set_at((sx, sy), (b - 10, b, min(255, b + 20)))

    # 3. Luminous Full Moon centered high in the sky
    moon_x, moon_y = _wx(192), _wy(54)
    moon_glow = radial_glow(74, 74, (142, 184, 255), 0.48)
    if moon_glow is not None:
        surf.blit(moon_glow, (moon_x - 74, moon_y - 74), special_flags=pygame.BLEND_RGB_ADD)
    moon_halo = radial_glow(42, 42, (226, 236, 255), 0.55)
    if moon_halo is not None:
        surf.blit(moon_halo, (moon_x - 42, moon_y - 42), special_flags=pygame.BLEND_RGB_ADD)
    pygame.draw.circle(surf, (236, 240, 250), (moon_x, moon_y), 25)
    pygame.draw.circle(surf, (250, 252, 255), (moon_x - 3, moon_y - 3), 21)
    # Soft pixel moon mares/craters
    pygame.draw.circle(surf, (214, 222, 238), (moon_x + 7, moon_y - 5), 6)
    pygame.draw.circle(surf, (218, 226, 242), (moon_x - 8, moon_y + 6), 5)
    pygame.draw.circle(surf, (220, 228, 244), (moon_x + 4, moon_y + 9), 4)

    # 4. Layered misty mountains & distant pagoda silhouette
    _draw_mountain_ridge(surf, _wy(176), 28, 0.022, 0.8, (20, 32, 60), rim_color=(56, 82, 126))
    _draw_mountain_ridge(surf, _wy(200), 22, 0.031, 2.5, (14, 24, 46), rim_color=(42, 64, 102))

    # Distant silhouette pagoda on the left ridge
    px, py = _wx(114), _wy(156)
    for tier in range(3):
        tw = 22 - tier * 5
        ty = py - tier * 8
        pygame.draw.rect(surf, (16, 24, 46), (px - tw // 2 + 3, ty - 5, tw - 6, 6))
        pygame.draw.polygon(surf, (16, 24, 46), [(px - tw // 2 - 2, ty - 4), (px, ty - 9), (px + tw // 2 + 2, ty - 4)])
    pygame.draw.line(surf, (38, 56, 92), (px, py - 30), (px, py - 22))

    # 5. Soft diagonal moonlight shafts
    beam_surf = pygame.Surface((STAGE_W, STAGE_H), pygame.SRCALPHA)
    for bx, bw in ((_wx(90), 46), (_wx(176), 54), (_wx(262), 42)):
        pts = [(bx + 36, 0), (bx + 36 + bw, 0), (bx - 28 + bw, STAGE_H), (bx - 28, STAGE_H)]
        pygame.draw.polygon(beam_surf, (170, 206, 255, 13), pts)
    surf.blit(beam_surf, (0, 0))

    # 6. Dojo background architecture anchored directly to real platforms & floor!
    floor_y = _wy(14 * TILE_SIZE)
    ledge_y = _wy(10 * TILE_SIZE + TILE_SIZE)  # underside of y=10 side ledges
    # Warm Shoji screen bays tucked cleanly under both mid ledges (x=3..7 and x=17..21)
    _draw_shoji_bay(surf, _wx(3 * TILE_SIZE + 2), ledge_y, 4 * TILE_SIZE - 4, floor_y - ledge_y)
    _draw_shoji_bay(surf, _wx(17 * TILE_SIZE + 2), ledge_y, 4 * TILE_SIZE - 4, floor_y - ledge_y)

    # Grand Vermilion Torii Gate centered under the central bridge
    _draw_torii_gate(surf, _wx(12 * TILE_SIZE), floor_y)

    # Twin mossy stone lanterns flanking the dojo floor
    _draw_stone_toro(surf, _wx(2 * TILE_SIZE + 6), floor_y)
    _draw_stone_toro(surf, _wx(22 * TILE_SIZE - 6), floor_y)

    # The game's own trees, dimmed by the night, behind the outer flanks
    foot = plants.CELLS["tree"]
    for variant, tx in enumerate((48, 336)):
        tree = plants.art("tree-sky", "tree", variant).copy()
        tree.fill((118, 134, 178), special_flags=pygame.BLEND_RGB_MULT)
        surf.blit(tree, (_wx(tx) - foot.ax, floor_y - foot.ay + 1))

    # Outer dark architectural frame outside the arena walls (so 16px margin looks intentional)
    frame_col = (10, 14, 28)
    pygame.draw.rect(surf, frame_col, (0, 0, 16, STAGE_H))
    pygame.draw.rect(surf, frame_col, (STAGE_W - 16, 0, 16, STAGE_H))
    pygame.draw.rect(surf, frame_col, (0, 0, STAGE_W, 8))
    pygame.draw.rect(surf, frame_col, (0, STAGE_H - 8, STAGE_W, 8))

    # Static & flickering light anchors (in world px)
    lights = [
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
    ]
    return surf, lights


def _bake_twin_pillars(am: object) -> Tuple[pygame.Surface, List[_LightAnchor]]:
    surf = pygame.Surface((STAGE_W, STAGE_H))
    # 1. Deep subterranean obsidian-violet cavern gradient
    _fill_vertical_gradient(
        surf,
        [
            (0.00, (8, 7, 18)),
            (0.38, (16, 15, 34)),
            (0.75, (24, 22, 46)),
            (1.00, (14, 14, 28)),
        ],
    )

    # 2. Subtle vaulted stone cavern ribs & recessed arches in the background
    arch_dark = (12, 11, 24)
    arch_mid = (26, 26, 48)
    arch_hi = (44, 44, 74)
    floor_y = _wy(14 * TILE_SIZE)
    ceil_y = _wy(TILE_SIZE)

    # Distant subterranean cave columns (purely background depth)
    for cx in (_wx(56), _wx(192), _wx(328)):
        pygame.draw.rect(surf, arch_dark, (cx - 18, ceil_y, 36, floor_y - ceil_y))
        pygame.draw.rect(surf, arch_mid, (cx - 14, ceil_y, 28, floor_y - ceil_y))
        pygame.draw.line(surf, arch_hi, (cx - 14, ceil_y), (cx - 14, floor_y))
        # Masonry mortar seams
        for my in range(ceil_y + 12, floor_y, 16):
            pygame.draw.line(surf, arch_dark, (cx - 14, my), (cx + 14, my))

    # Grand vaulted cavern arches linking top ceiling to background columns
    for ax, aw in ((_wx(60), 124), (_wx(200), 124)):
        pygame.draw.arc(surf, arch_mid, pygame.Rect(ax, ceil_y - 16, aw, 96), 0, math.pi, 6)
        pygame.draw.arc(surf, arch_hi, pygame.Rect(ax + 2, ceil_y - 14, aw - 4, 92), 0, math.pi, 1)

    # Hanging background stalactites along ceiling
    rng = random.Random(2002)
    for sx in range(_wx(22), _wx(ARENA_W_PX - 22), 14):
        sh = rng.randint(8, 24)
        sw = rng.randint(3, 6)
        pygame.draw.polygon(surf, (22, 22, 42), [(sx - sw, ceil_y), (sx + sw, ceil_y), (sx, ceil_y + sh)])
        pygame.draw.line(surf, (46, 48, 78), (sx - sw + 1, ceil_y), (sx, ceil_y + sh - 2))

    # Background stone archway & glowing cyan rune band behind the central dais (x=10..14)
    center_x = _wx(12 * TILE_SIZE)
    pygame.draw.rect(surf, (30, 30, 56), (center_x - 36, _wy(8 * TILE_SIZE), 72, floor_y - _wy(8 * TILE_SIZE)))
    pygame.draw.rect(surf, (14, 14, 30), (center_x - 26, _wy(9 * TILE_SIZE), 52, floor_y - _wy(9 * TILE_SIZE)))
    pygame.draw.arc(surf, (54, 58, 92), pygame.Rect(center_x - 28, _wy(8 * TILE_SIZE) + 4, 56, 36), 0, math.pi, 3)
    # Subtle glowing shrine sigil inside the central alcove
    sig_y = _wy(10.4 * TILE_SIZE)
    pygame.draw.circle(surf, (48, 128, 164), (center_x, sig_y), 11, 1)
    pygame.draw.polygon(
        surf,
        (78, 186, 218),
        [(center_x, sig_y - 8), (center_x + 7, sig_y), (center_x, sig_y + 8), (center_x - 7, sig_y)],
        1,
    )
    pygame.draw.circle(surf, (156, 240, 255), (center_x, sig_y), 2)

    # Crystal clusters rooted at floor corners & atop pillar caps!
    cyan_pal = ((36, 114, 152), (88, 202, 232), (218, 250, 255))
    amethyst_pal = ((88, 48, 138), (168, 102, 228), (238, 206, 255))
    _draw_crystal_cluster(surf, _wx(2 * TILE_SIZE + 4), floor_y, cyan_pal, flip=False)
    _draw_crystal_cluster(surf, _wx(22 * TILE_SIZE - 4), floor_y, cyan_pal, flip=True)
    _draw_crystal_cluster(surf, _wx(7.5 * TILE_SIZE), _wy(8 * TILE_SIZE), amethyst_pal, flip=False)
    _draw_crystal_cluster(surf, _wx(16.5 * TILE_SIZE), _wy(8 * TILE_SIZE), amethyst_pal, flip=True)

    # Wrought-iron braziers flanking the central dais (y=12 -> floor y=14) and high perches (y=5)
    _draw_brazier_stand(surf, _wx(9 * TILE_SIZE + 4), floor_y, bronze=False)
    _draw_brazier_stand(surf, _wx(15 * TILE_SIZE - 4), floor_y, bronze=False)
    _draw_brazier_stand(surf, _wx(3.5 * TILE_SIZE), _wy(5 * TILE_SIZE), bronze=False)
    _draw_brazier_stand(surf, _wx(20.5 * TILE_SIZE), _wy(5 * TILE_SIZE), bronze=False)

    # Subtle mist band hugging the cavern floor
    mist = pygame.Surface((STAGE_W, 28), pygame.SRCALPHA)
    for y in range(28):
        a = round(42 * (y / 27.0))
        pygame.draw.line(mist, (56, 86, 128, a), (16, y), (STAGE_W - 16, y))
    surf.blit(mist, (0, floor_y - 28))

    # Outer cavern frame
    frame_col = (8, 7, 16)
    pygame.draw.rect(surf, frame_col, (0, 0, 16, STAGE_H))
    pygame.draw.rect(surf, frame_col, (STAGE_W - 16, 0, 16, STAGE_H))
    pygame.draw.rect(surf, frame_col, (0, 0, STAGE_W, 8))
    pygame.draw.rect(surf, frame_col, (0, STAGE_H - 8, STAGE_W, 8))

    lights = [
        # Warm flickering fire braziers
        _LightAnchor(9.25 * TILE_SIZE, 13.0 * TILE_SIZE, 48, 44, (255, 148, 62), 0.72, 0.14, 0.19, 0.2),
        _LightAnchor(14.75 * TILE_SIZE, 13.0 * TILE_SIZE, 48, 44, (255, 148, 62), 0.72, 0.14, 0.19, 1.9),
        _LightAnchor(3.5 * TILE_SIZE, 4.1 * TILE_SIZE, 42, 38, (255, 142, 58), 0.62, 0.12, 0.17, 0.8),
        _LightAnchor(20.5 * TILE_SIZE, 4.1 * TILE_SIZE, 42, 38, (255, 142, 58), 0.62, 0.12, 0.17, 2.5),
        # Cool bioluminescent crystal & rune pools
        _LightAnchor(2.25 * TILE_SIZE, 13.2 * TILE_SIZE, 42, 38, (88, 214, 245), 0.56, 0.05, 0.06, 0.5),
        _LightAnchor(21.75 * TILE_SIZE, 13.2 * TILE_SIZE, 42, 38, (88, 214, 245), 0.56, 0.05, 0.06, 3.1),
        _LightAnchor(7.5 * TILE_SIZE, 7.4 * TILE_SIZE, 42, 36, (176, 114, 242), 0.55, 0.06, 0.07, 1.1),
        _LightAnchor(16.5 * TILE_SIZE, 7.4 * TILE_SIZE, 42, 36, (176, 114, 242), 0.55, 0.06, 0.07, 4.0),
        _LightAnchor(12.0 * TILE_SIZE, 10.4 * TILE_SIZE, 40, 40, (96, 206, 240), 0.40, 0.05, 0.05, 0.0),
    ]
    return surf, lights


def _bake_sky_pagoda(am: object) -> Tuple[pygame.Surface, List[_LightAnchor]]:
    surf = pygame.Surface((STAGE_W, STAGE_H))
    # 1. Rich twilight-to-vermilion-gold sunset sky gradient
    _fill_vertical_gradient(
        surf,
        [
            (0.00, (30, 16, 52)),
            (0.24, (84, 30, 68)),
            (0.52, (176, 62, 64)),
            (0.76, (236, 132, 72)),
            (1.00, (254, 202, 120)),
        ],
    )

    # 2. Massive glowing sunset disc crowning the sky behind the central pagoda
    sun_x, sun_y = _wx(192), _wy(108)
    sun_bloom = radial_glow(112, 92, (255, 162, 84), 0.56)
    if sun_bloom is not None:
        surf.blit(sun_bloom, (sun_x - 112, sun_y - 92), special_flags=pygame.BLEND_RGB_ADD)
    pygame.draw.circle(surf, (255, 208, 118), (sun_x, sun_y), 32)
    pygame.draw.circle(surf, (255, 240, 186), (sun_x, sun_y), 25)
    # Subtle horizontal sunset cloud bands slicing across lower sun disc
    pygame.draw.line(surf, (242, 148, 86), (sun_x - 28, sun_y + 12), (sun_x + 28, sun_y + 12), 2)
    pygame.draw.line(surf, (226, 116, 76), (sun_x - 22, sun_y + 19), (sun_x + 22, sun_y + 19), 2)

    # 3. Distant silhouetted crimson mountain peaks above the clouds
    _draw_mountain_ridge(surf, _wy(194), 28, 0.019, 1.2, (98, 40, 66), rim_color=(232, 128, 86))
    _draw_mountain_ridge(surf, _wy(210), 16, 0.029, 3.4, (72, 28, 52), rim_color=(188, 90, 74))

    # 4. Seamless merged sea of sunset clouds (unified backlit rim + soft layered cloud silhouette)
    back_puffs = [
        (42, 208, 22),
        (76, 200, 20),
        (112, 206, 22),
        (150, 200, 19),
        (192, 204, 24),
        (234, 200, 19),
        (272, 206, 22),
        (308, 200, 20),
        (344, 208, 22),
    ]
    for px_w, py_w, r in back_puffs:
        pygame.draw.circle(surf, (238, 152, 98), (_wx(px_w), _wy(py_w) - 2), r)
    for px_w, py_w, r in back_puffs:
        pygame.draw.circle(surf, (150, 62, 76), (_wx(px_w), _wy(py_w) + 1), r)
    pygame.draw.rect(surf, (150, 62, 76), (16, _wy(208), STAGE_W - 32, STAGE_H - _wy(208)))

    front_puffs = [
        (30, 222, 18),
        (64, 218, 20),
        (104, 222, 19),
        (146, 219, 20),
        (192, 222, 22),
        (238, 219, 20),
        (280, 222, 19),
        (320, 218, 20),
        (354, 222, 18),
    ]
    for px_w, py_w, r in front_puffs:
        pygame.draw.circle(surf, (206, 114, 86), (_wx(px_w), _wy(py_w) - 2), r)
    for px_w, py_w, r in front_puffs:
        pygame.draw.circle(surf, (108, 42, 64), (_wx(px_w), _wy(py_w) + 1), r)
    pygame.draw.rect(surf, (108, 42, 64), (16, _wy(222), STAGE_W - 32, STAGE_H - _wy(222)))
    # Soft warm horizon mist over cloud base
    cloud_base = pygame.Surface((STAGE_W, 30), pygame.SRCALPHA)
    for y in range(30):
        a = round(55 * (y / 29.0))
        pygame.draw.line(cloud_base, (58, 22, 44, a), (16, y), (STAGE_W - 16, y))
    surf.blit(cloud_base, (0, _wy(14 * TILE_SIZE) - 30))

    # 5. Pagoda vermilion columns connecting terraces cleanly down to the floor
    floor_y = _wy(14 * TILE_SIZE)
    step_y = _wy(11 * TILE_SIZE)
    mid_y = _wy(8 * TILE_SIZE)
    eave_y = _wy(5 * TILE_SIZE)

    # Columns supporting central terrace (x=8..16, y=8 -> floor y=14)
    _draw_temple_column(surf, _wx(9 * TILE_SIZE), mid_y + TILE_SIZE, floor_y)
    _draw_temple_column(surf, _wx(15 * TILE_SIZE), mid_y + TILE_SIZE, floor_y)
    # Crossbar & ornamental crimson temple rail under the central terrace
    rail_y = mid_y + TILE_SIZE + 8
    pygame.draw.rect(surf, (118, 34, 42), (_wx(9 * TILE_SIZE), rail_y, 6 * TILE_SIZE, 4))
    pygame.draw.line(surf, (218, 166, 82), (_wx(9 * TILE_SIZE), rail_y), (_wx(15 * TILE_SIZE), rail_y))

    # Columns supporting lower side steps (x=4..8 and x=16..20, y=11 -> floor y=14)
    _draw_temple_column(surf, _wx(5 * TILE_SIZE), step_y + TILE_SIZE, floor_y)
    _draw_temple_column(surf, _wx(19 * TILE_SIZE), step_y + TILE_SIZE, floor_y)

    # Columns linking upper side eaves (y=5) down to lower steps (y=11)
    _draw_temple_column(surf, _wx(4.5 * TILE_SIZE), eave_y + TILE_SIZE, step_y)
    _draw_temple_column(surf, _wx(19.5 * TILE_SIZE), eave_y + TILE_SIZE, step_y)

    # Upturned Kawarabuki pagoda roofs crowning upper eaves & central terrace!
    _draw_pagoda_eave(surf, _wx(3 * TILE_SIZE), eave_y, 4 * TILE_SIZE)
    _draw_pagoda_eave(surf, _wx(17 * TILE_SIZE), eave_y, 4 * TILE_SIZE)
    _draw_pagoda_eave(surf, _wx(8 * TILE_SIZE), mid_y, 8 * TILE_SIZE)

    # Bronze temple braziers on the lower side steps (y=11) & floor flanks
    _draw_brazier_stand(surf, _wx(6.5 * TILE_SIZE), step_y, bronze=True)
    _draw_brazier_stand(surf, _wx(17.5 * TILE_SIZE), step_y, bronze=True)
    _draw_brazier_stand(surf, _wx(2.5 * TILE_SIZE), floor_y, bronze=True)
    _draw_brazier_stand(surf, _wx(21.5 * TILE_SIZE), floor_y, bronze=True)

    # Outer warm-twilight frame
    frame_col = (24, 14, 34)
    pygame.draw.rect(surf, frame_col, (0, 0, 16, STAGE_H))
    pygame.draw.rect(surf, frame_col, (STAGE_W - 16, 0, 16, STAGE_H))
    pygame.draw.rect(surf, frame_col, (0, 0, STAGE_W, 8))
    pygame.draw.rect(surf, frame_col, (0, STAGE_H - 8, STAGE_W, 8))

    lights = [
        # Sunset horizon golden rim bloom
        _LightAnchor(12.0 * TILE_SIZE, 6.8 * TILE_SIZE, 108, 76, (255, 178, 92), 0.34, 0.02, 0.03, 0.0),
        # Bronze temple braziers
        _LightAnchor(6.5 * TILE_SIZE, 10.1 * TILE_SIZE, 40, 36, (255, 158, 64), 0.54, 0.12, 0.18, 0.5),
        _LightAnchor(17.5 * TILE_SIZE, 10.1 * TILE_SIZE, 40, 36, (255, 158, 64), 0.54, 0.12, 0.18, 2.2),
        _LightAnchor(2.5 * TILE_SIZE, 13.1 * TILE_SIZE, 38, 34, (255, 152, 62), 0.52, 0.12, 0.16, 1.3),
        _LightAnchor(21.5 * TILE_SIZE, 13.1 * TILE_SIZE, 38, 34, (255, 152, 62), 0.52, 0.12, 0.16, 3.0),
    ]
    return surf, lights


# ---------------------------------------------------------------------------
# Moving props: every picture they take is drawn once
# ---------------------------------------------------------------------------

_FLAME_H = 10  # room above a flame's foot
_BANNER_PAD = 8  # room beside a banner's middle for its waves
_BANNER_FRAMES = 70  # of one wave, about a frame each


@lru_cache(maxsize=None)
def _lantern() -> pygame.Surface:
    """The red-gold paper lantern's body (Chōchin)."""
    surf = pygame.Surface((9, 11), pygame.SRCALPHA)
    lx, ly = 4, 5
    pygame.draw.rect(surf, (44, 28, 30), (lx - 3, ly - 5, 6, 2))
    pygame.draw.ellipse(surf, (214, 78, 52), pygame.Rect(lx - 4, ly - 4, 8, 9))
    pygame.draw.ellipse(surf, (255, 198, 102), pygame.Rect(lx - 2, ly - 2, 4, 5))
    pygame.draw.rect(surf, (255, 246, 208), (lx - 1, ly - 1, 2, 3))
    pygame.draw.rect(surf, (44, 28, 30), (lx - 3, ly + 4, 6, 2))
    return surf


@lru_cache(maxsize=None)
def _flame(h: int, dx: int) -> pygame.Surface:
    """A brazier's flame, `h` high, its tip `dx` beside its foot."""
    surf = pygame.Surface((9, _FLAME_H + 1), pygame.SRCALPHA)
    cx, cy = 4, _FLAME_H
    pygame.draw.polygon(surf, (232, 96, 36), [(cx - 4, cy), (cx + dx, cy - h), (cx + 4, cy)])
    pygame.draw.polygon(surf, (254, 198, 76), [(cx - 2, cy), (cx + dx, cy - max(3, h - 2)), (cx + 2, cy)])
    pygame.draw.rect(surf, (255, 248, 214), (cx - 1, cy - 3, 2, 3))
    return surf


@lru_cache(maxsize=None)
def _banner(length: int, frame: int) -> pygame.Surface:
    """A crimson & gold dojo banner gently rippling in the sunset wind."""
    surf = pygame.Surface((2 * _BANNER_PAD + 1, length + 2), pygame.SRCALPHA)
    x, phase = _BANNER_PAD, math.tau * frame / _BANNER_FRAMES
    pygame.draw.rect(surf, (218, 174, 82), (x - 4, 0, 8, 2))
    for seg in range(length):
        sx = x + round(math.sin(phase + seg * 0.26) * (0.4 + seg * 0.08))
        sy = 2 + seg
        # Tapered fork at bottom tip
        if seg >= length - 4:
            pygame.draw.line(surf, (164, 34, 44), (sx - 3, sy), (sx - 1, sy))
            pygame.draw.line(surf, (164, 34, 44), (sx + 1, sy), (sx + 3, sy))
        else:
            pygame.draw.line(surf, (176, 38, 46), (sx - 3, sy), (sx + 3, sy))
            surf.set_at((sx - 3, sy), (226, 176, 84))
            surf.set_at((sx + 3, sy), (226, 176, 84))
            # Gold crest mark in middle
            if length // 3 <= seg <= length // 3 + 4 and (seg % 2 == 0):
                surf.set_at((sx, sy), (244, 206, 118))
    return surf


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

        if self.arena_id == 0:
            self.backdrop, self.lights = _bake_moonlit_dojo(asset_manager)
        elif self.arena_id == 1:
            self.backdrop, self.lights = _bake_twin_pillars(asset_manager)
        else:
            self.backdrop, self.lights = _bake_sky_pagoda(asset_manager)

        # Load cloud sprites for slow atmospheric drift (Arenas 0 & 2)
        self._clouds: List[Tuple[pygame.Surface, float, float, float]] = []
        if self.arena_id in (0, 2):
            try:
                c1 = asset_manager.get_image("clouds/cloud_1.png").copy()  # type: ignore[attr-defined]
                c2 = asset_manager.get_image("clouds/cloud_2.png").copy()  # type: ignore[attr-defined]
                tint = (76, 102, 156) if self.arena_id == 0 else (255, 174, 118)
                alpha = 90 if self.arena_id == 0 else 135
                for img in (c1, c2):
                    img.fill(tint, special_flags=pygame.BLEND_RGB_MULT)
                    img.set_alpha(alpha)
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
            # Drifting cherry-blossom (sakura) petals + warm fireflies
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
            # Bioluminescent cyan/violet cavern spores + rising warm torch embers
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
            # Sunset golden-crimson autumn leaves + sunlit high-altitude wind streaks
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

        # Drift clouds slowly across sky
        for i, (img, cx, cy, spd) in enumerate(self._clouds):
            cx += spd
            if cx > STAGE_W + 10:
                cx = -float(img.get_width()) - 6.0
            self._clouds[i] = (img, cx, cy, spd)

        # Update ambient particles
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

            # Wrap inside inner arena bounds
            if p.x < 16:
                p.x = float(STAGE_W - 18)
            elif p.x > STAGE_W - 16:
                p.x = 18.0
            if p.y < 10:
                p.y = float(STAGE_H - 16)
            elif p.y > STAGE_H - 12:
                p.y = 14.0

        # Decay transient combat impact glows
        alive_glows: List[_TransientGlow] = []
        for g in self._transient_glows:
            g.life -= 1
            if g.life > 0:
                alive_glows.append(g)
        self._transient_glows = alive_glows

    def _draw_hanging_lantern(self, surf: pygame.Surface, anchor_x: int, anchor_y: int, phase: float) -> None:
        sway = math.sin(self._tick * 0.045 + phase) * 2.2
        lx = round(anchor_x + sway)
        ly = anchor_y + 10
        # Suspension cord
        gpu_renderer.draw_line(surf, (44, 34, 42), (anchor_x, anchor_y), (lx, ly - 5))
        surf.blit(_lantern(), (lx - 4, ly - 5))
        # Tiny tassel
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
                    col = (
                        round(p.color[0] * pulse),
                        round(p.color[1] * pulse),
                        round(p.color[2] * pulse),
                    )
                    surf.set_at((ix, iy), col)
                    if pulse > 0.72:
                        glow = radial_glow(6, 6, p.color, 0.35 * pulse)
                        if glow is not None:
                            surf.blit(glow, (ix - 6, iy - 6), special_flags=pygame.BLEND_RGB_ADD)
            elif p.kind == "streak":
                gpu_renderer.draw_line(surf, p.color, (ix, iy), (ix + 7, iy), 1)
            elif p.kind in ("petal", "leaf"):
                # Tiny fluttering diamond/pixel petal
                w_p = 2 if math.sin(p.phase * 1.8) > 0 else 1
                gpu_renderer.draw_rect(surf, p.color, (ix, iy, w_p, 2))
            else:
                gpu_renderer.draw_rect(surf, p.color, (ix, iy, p.size, p.size))

    def render_background(self, surf: pygame.Surface) -> None:
        """Draw the pre-baked arena backdrop, drifting clouds, animated props & background particles."""
        surf.blit(self.backdrop, (0, 0))

        # Twinkling stars in Moonlit Dojo
        if self.arena_id == 0:
            for sx, sy, ph in self._twinkle_stars:
                tw = 0.5 + 0.5 * math.sin(self._tick * 0.06 + ph)
                if tw > 0.55:
                    v = round(170 + 85 * tw)
                    surf.set_at((sx, sy), (v - 8, v, 255))

        # Slow drifting clouds, cut off at the dark frame around the arena
        for img, cx, cy, _ in self._clouds:
            x, w = round(cx), img.get_width()
            left, right = max(x, FRAME_W), min(x + w, STAGE_W - FRAME_W)
            if left < right:
                surf.blit(img, (left, round(cy)), (left - x, 0, right - left, img.get_height()))

        # Arena-specific animated architectural props
        if self.arena_id == 0:
            # Hanging Chōchin paper lanterns swaying beneath central bridge & side perches
            self._draw_hanging_lantern(surf, _wx(9.5 * TILE_SIZE), _wy(8 * TILE_SIZE), 0.3)
            self._draw_hanging_lantern(surf, _wx(14.5 * TILE_SIZE), _wy(8 * TILE_SIZE), 2.0)
            self._draw_hanging_lantern(surf, _wx(3.0 * TILE_SIZE), _wy(6 * TILE_SIZE), 1.1)
            self._draw_hanging_lantern(surf, _wx(21.0 * TILE_SIZE), _wy(6 * TILE_SIZE), 3.4)
        elif self.arena_id == 1:
            # Flickering brazier flames
            self._draw_flame_at(surf, _wx(9.25 * TILE_SIZE), _wy(14 * TILE_SIZE) - 14, 0.2)
            self._draw_flame_at(surf, _wx(14.75 * TILE_SIZE), _wy(14 * TILE_SIZE) - 14, 1.8)
            self._draw_flame_at(surf, _wx(3.5 * TILE_SIZE), _wy(5 * TILE_SIZE) - 14, 0.9)
            self._draw_flame_at(surf, _wx(20.5 * TILE_SIZE), _wy(5 * TILE_SIZE) - 14, 2.6)
        else:
            # Rippling pagoda banners hanging under eaves & central terrace
            self._draw_pagoda_banner(surf, _wx(3.8 * TILE_SIZE), _wy(6 * TILE_SIZE), 22, 0.0)
            self._draw_pagoda_banner(surf, _wx(20.2 * TILE_SIZE), _wy(6 * TILE_SIZE), 22, 1.5)
            self._draw_pagoda_banner(surf, _wx(10.0 * TILE_SIZE), _wy(9 * TILE_SIZE), 24, 0.7)
            self._draw_pagoda_banner(surf, _wx(14.0 * TILE_SIZE), _wy(9 * TILE_SIZE), 24, 2.3)
            # Flickering bronze temple braziers
            self._draw_flame_at(surf, _wx(6.5 * TILE_SIZE), _wy(11 * TILE_SIZE) - 14, 0.5)
            self._draw_flame_at(surf, _wx(17.5 * TILE_SIZE), _wy(11 * TILE_SIZE) - 14, 2.1)
            self._draw_flame_at(surf, _wx(2.5 * TILE_SIZE), _wy(14 * TILE_SIZE) - 14, 1.2)
            self._draw_flame_at(surf, _wx(21.5 * TILE_SIZE), _wy(14 * TILE_SIZE) - 14, 2.9)

        self._draw_particles(surf, fg=False)

    def grade_tiles(self, tile_surf: pygame.Surface, arena: Optional[object] = None) -> None:
        """Grade solid tiles into the arena's lighting mood with crisp figure-ground separation.

        Bakes once into the static tile layer (zero per-frame cost):
        1. Soft grounding drop-shadows beneath floating ledges (lifts platforms off the backdrop).
        2. Crisp 1px dark ink silhouette contour (matches Ninja Game's foreground outline style).
        3. Theme-matched ambient bounce lift & top-edge specular rim light from the arena's
           real light source (moonlight, cavern crystal sheen, or golden sunset) so every
           walkable ledge and wall-kick column reads instantly without breaking the art style.
        """
        th = self.theme
        solids = getattr(arena, "solids", None)
        if solids is None:
            solids = get_arena(self.arena_id).solids

        # Copy raw rendered tiles and apply gentle theme tint + luminance lift (only on opaque pixels)
        graded = tile_surf.copy()
        graded.fill((*th.tile_tint, 255), special_flags=pygame.BLEND_RGBA_MULT)
        # Apply subtle additive lift strictly inside the solid tile mask so transparent air stays clear
        lift = pygame.Surface(graded.get_size(), pygame.SRCALPHA)
        for tx, ty in solids:
            pygame.draw.rect(lift, (*th.tile_lift, 0), (_wx(tx * TILE_SIZE), _wy(ty * TILE_SIZE), TILE_SIZE, TILE_SIZE))
        graded.blit(lift, (0, 0), special_flags=pygame.BLEND_RGB_ADD)

        # Build crisp 1px silhouette outline around solid geometry (exact Ninja Game renderer trick)
        solid_mask = pygame.Surface(graded.get_size(), pygame.SRCALPHA)
        for tx, ty in solids:
            pygame.draw.rect(
                solid_mask,
                (255, 255, 255, 255),
                (_wx(tx * TILE_SIZE), _wy(ty * TILE_SIZE), TILE_SIZE, TILE_SIZE),
            )
        mask = pygame.mask.from_surface(solid_mask)
        outline = mask.to_surface(setcolor=(*th.outline_rgb, 240), unsetcolor=(0, 0, 0, 0))

        # Compose final static layer: drop shadows -> 1px ink outline -> graded tiles -> specular rim
        tile_surf.fill((0, 0, 0, 0))

        # 1. Soft drop shadows below floating ledges and along exposed side walls
        for tx, ty in solids:
            if not (1 <= tx <= 22 and 1 <= ty <= 13):
                continue
            rx, ry = _wx(tx * TILE_SIZE), _wy(ty * TILE_SIZE)
            if (tx, ty + 1) not in solids:
                for dy_s, alpha_s in ((1, 130), (2, 85), (3, 45), (4, 20)):
                    pygame.draw.rect(tile_surf, (4, 6, 14, alpha_s), (rx, ry + TILE_SIZE + dy_s - 1, TILE_SIZE, 1))
            if (tx - 1, ty) not in solids:
                pygame.draw.rect(tile_surf, (4, 6, 14, 70), (rx - 2, ry, 2, TILE_SIZE))
            if (tx + 1, ty) not in solids:
                pygame.draw.rect(tile_surf, (4, 6, 14, 70), (rx + TILE_SIZE, ry, 2, TILE_SIZE))

        # 2. Crisp 1px silhouette outline behind solid geometry
        for odx, ody in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            tile_surf.blit(outline, (odx, ody))

        # 3. Graded tile art (including edge dressing)
        tile_surf.blit(graded, (0, 0))

        # 4. Natural environmental rim light along walkable platform tops & exposed pillar faces
        rim_layer = pygame.Surface(tile_surf.get_size(), pygame.SRCALPHA)
        for tx, ty in solids:
            rx, ry = _wx(tx * TILE_SIZE), _wy(ty * TILE_SIZE)
            is_interior = 1 <= tx <= 22 and 1 <= ty <= 13
            # Exposed walkable top edge (skip grass floor y=14 on Moonlit Dojo where green grass pops)
            if ty > 0 and (tx, ty - 1) not in solids and 1 <= tx <= 22:
                if not (self.arena_id == 0 and ty == 14):
                    pygame.draw.line(rim_layer, (*th.rim_top, 205), (rx, ry), (rx + TILE_SIZE - 1, ry))
                    pygame.draw.line(rim_layer, (*th.rim_bevel, 95), (rx, ry + 1), (rx + TILE_SIZE - 1, ry + 1))
            # Subtle side catchlight on interior floating ledges / vertical wall-kick pillars
            if is_interior:
                if (tx - 1, ty) not in solids:
                    pygame.draw.line(rim_layer, (*th.rim_side, 125), (rx, ry + 1), (rx, ry + TILE_SIZE - 2))
                if (tx + 1, ty) not in solids:
                    pygame.draw.line(
                        rim_layer,
                        (*th.rim_side, 125),
                        (rx + TILE_SIZE - 1, ry + 1),
                        (rx + TILE_SIZE - 1, ry + TILE_SIZE - 2),
                    )
                # Subtle dark underside bevel on floating platforms so underside thickness reads crisply
                if (tx, ty + 1) not in solids:
                    pygame.draw.line(
                        rim_layer,
                        (*th.outline_rgb, 165),
                        (rx, ry + TILE_SIZE - 1),
                        (rx + TILE_SIZE - 1, ry + TILE_SIZE - 1),
                    )
            # Crisp inner rim on left/right arena boundary walls (wall-jump lanes!)
            if tx == 0 and 1 <= ty <= 13:
                pygame.draw.line(
                    rim_layer,
                    (*th.rim_side, 105),
                    (rx + TILE_SIZE - 1, ry),
                    (rx + TILE_SIZE - 1, ry + TILE_SIZE - 1),
                )
            elif tx == 23 and 1 <= ty <= 13:
                pygame.draw.line(rim_layer, (*th.rim_side, 105), (rx, ry), (rx, ry + TILE_SIZE - 1))

        tile_surf.blit(rim_layer, (0, 0))

    def render_foreground_fx(
        self,
        surf: pygame.Surface,
        fighters: Sequence[object],
        projectiles: Sequence[object],
        fighter_skins: Sequence[int],
    ) -> None:
        """Render additive local lights, combat auras, foreground particles, and soft vignette."""
        # 1. Static/flickering stage lights (lanterns, braziers, crystals, sunset glow)
        for lt in self.lights:
            strength = lt.strength
            if lt.flicker_amp > 0.0:
                strength += math.sin(self._tick * lt.flicker_freq + lt.phase) * lt.flicker_amp
            glow = radial_glow(lt.rx, lt.ry, lt.color, max(0.05, strength))
            if glow is not None:
                surf.blit(glow, (_wx(lt.x) - lt.rx, _wy(lt.y) - lt.ry), special_flags=pygame.BLEND_RGB_ADD)

        # 2. Dynamic fighter combat glows (dash aura + katana slash flash)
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

        # 3. Glowing shuriken projectiles (golden bloom when parried!)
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

        # 4. Transient impact glows (HIT / PARRY / CLASH / COUNTER / KO)
        for g in self._transient_glows:
            frac = g.life / max(1, g.max_life)
            rad = max(8, round(g.radius * (0.65 + 0.55 * (1.0 - frac))))
            glow = radial_glow(rad, rad, g.color, g.strength * frac)
            if glow is not None:
                surf.blit(glow, (_wx(g.x) - rad, _wy(g.y) - rad), special_flags=pygame.BLEND_RGB_ADD)

        # 5. Foreground ambient particles
        self._draw_particles(surf, fg=True)

        # 6. Soft cinematic edge vignette
        surf.blit(_get_vignette(self.theme.vignette_alpha), (0, 0))


# Cached mini-thumbnails for DuelSetupState
_THUMB_CACHE: Dict[Tuple[int, int, int], pygame.Surface] = {}


def get_arena_thumbnail(arena_id: int, asset_manager: object, size: Tuple[int, int]) -> pygame.Surface:
    """Render & cache a crisp mini preview of an arena (backdrop + platform silhouettes + glow)."""
    aid = arena_id % 3
    key = (aid, size[0], size[1])
    hit = _THUMB_CACHE.get(key)
    if hit is not None:
        return hit

    stage = ArenaStage(aid, asset_manager)
    full = pygame.Surface((STAGE_W, STAGE_H))
    stage.render_background(full)

    # Overlay crisp stylized platform blocks matching exact arena geometry
    arena = get_arena(aid)
    block_col = (54, 64, 96) if aid == 0 else ((58, 56, 84) if aid == 1 else (142, 92, 66))
    top_col = (94, 152, 96) if aid == 0 else ((104, 108, 146) if aid == 1 else (238, 174, 110))
    for tx, ty in arena.solids:
        rx, ry = _wx(tx * TILE_SIZE), _wy(ty * TILE_SIZE)
        pygame.draw.rect(full, block_col, (rx, ry, TILE_SIZE, TILE_SIZE))
        if (tx, ty - 1) not in arena.solids and ty > 0:
            pygame.draw.rect(full, top_col, (rx, ry, TILE_SIZE, 3))

    # Add signature lantern/brazier glows
    stage.render_foreground_fx(full, (), (), ())
    thumb = pygame.transform.smoothscale(full, size)
    _THUMB_CACHE[key] = thumb
    return thumb
