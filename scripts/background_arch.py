"""Biome-aware procedural pixel-art background architecture (pillars, arches, ruin walls).

Render-only, strictly deterministic layer designed to be drawn onto
``game.display_2`` behind solid tiles (receiving no foreground silhouette
outline, automatically receiving water godrays and front water tint when
submerged, and lit by ``compose_lit`` in ``cave`` / ``deep``):

- **Handcrafted pixel-art craft across all 6 worlds**:
  - ``sky``: fluted limestone temple columns, ivy-draped citadel ramparts,
    voussoir archways, and curved vermilion-cedar shrine Torii gates.
  - ``desert``: carved lotus-capital sandstone columns, stepped desert
    crenellations, pointed palace archways, and windblown sand drifts.
  - ``mars``: riveted steel truss columns with 3D X-bracing, chamfered
    octagonal tunnel portals, armored louver bulkheads, and cracked basalt
    retaining walls.
  - ``lagoon``: Ionic sunken limestone columns with volute capitals, pitted
    travertine ruins, sea-moss drapes, and coral/barnacle encrustation.
  - ``deep``: monumental drowned abyssal columns, pointed sunken-city
    archways, eroded basalt stonework, and subtle bioluminescent polyps.
  - ``cave``: vaulted subterranean corbel columns with forged iron clamp
    bands, cyclopean crypt masonry, stalactite-tipped broken shafts, and
    quartz mineral glints.
- **Anchored to real geometry**: every support pillar hangs from a real solid
  ceiling tile (reaching a solid floor tile within 2..10 tiles, or ending
  cleanly as a fractured hanging column under wide floating platforms); every
  ruin wall, arch, bulkhead or shrine torii rests directly on a contiguous
  open-top solid platform (``>= 3`` tiles wide). Nothing ever floats.
- **Opaque atmospheric depth**: solid stone, timber and metal render at full
  opacity with air-hazed, lower-contrast hue-shifted palettes and muted
  atmospheric contours (never pure-black foreground outlines), so clouds and
  parallax never ghost through solid architecture while foreground tiles and
  entities keep crisp figure-ground separation.
- **Zero simulation RNG**: all placement, stone course widths, bevels,
  weathering, cracks and vegetation derive from a pure integer tile hash
  (never touching ``RNGService`` or ``random``).
- **Pre-baked 16x16-tile chunk cache**: each non-empty chunk is baked once
  onto a tight ``SRCALPHA`` surface; empty chunks cache as ``None`` so
  steady-state rendering is just 2-6 cached blits in one ``fblits()`` call.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import pygame

from scripts.tilemap import PHYSICS_TILES

# Game view size in base pixels (matches atmosphere.VIEW_W / VIEW_H)
VIEW_W, VIEW_H = 640, 360
# Tile chunk size for lazy architecture baking (16x16 tiles = 256x256 px)
CHUNK_TILES = 16
# Maximum vertical ceiling-to-floor span for a full support pillar (in tiles)
MAX_PILLAR_SPAN = 10
# Maximum horizontal run walk so huge solid strips stay O(1) per chunk
_MAX_RUN_SCAN = 128

_RGB = Tuple[int, int, int]
_RGBA = Tuple[int, int, int, int]
_ChunkCacheEntry = Optional[Tuple[pygame.Surface, int, int]]


def _tile_hash(x: int, y: int, salt: int) -> int:
    """Pure deterministic 16-bit integer hash for tile (x, y); never touches RNG."""
    h = ((x * 83492791) ^ (y * 2654435761) ^ (salt * 97531)) & 0xFFFFFFFF
    h = (h * 2246822519) & 0xFFFFFFFF
    return (h >> 11) & 0xFFFF


# ---------------------------------------------------------------------------
# Hue-shifted atmospheric pixel-art palettes per biome
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _ArchPalette:
    contour: _RGB  # muted atmospheric outer edge rim (never pure black)
    recess_deep: _RGB  # darkest interior / deep shadow under arch crown
    recess: _RGB  # recessed alcove / interior stone cavity
    mortar: _RGB  # masonry joint / deep fracture
    shadow: _RGB  # cool-shifted shaded face
    mid: _RGB  # primary weathered stone/metal body
    light: _RGB  # sunlit upper-left bevel face
    highlight: _RGB  # crisp 1px specular crest accent
    bounce: _RGB  # subtle sky/water/ambient bounce on shadow side
    accent_dark: _RGB  # secondary material shadow (cedar, sand, bronze, coral, bio, iron)
    accent: _RGB  # secondary material midtone
    accent_light: _RGB  # secondary material highlight
    foliage_dark: Optional[_RGB]
    foliage: Optional[_RGB]
    foliage_light: Optional[_RGB]
    alpha: int = 255


_BIOME_PALETTES: Dict[str, _ArchPalette] = {
    "sky": _ArchPalette(
        contour=(60, 74, 102),
        recess_deep=(46, 58, 84),
        recess=(64, 80, 110),
        mortar=(74, 90, 118),
        shadow=(92, 112, 140),
        mid=(124, 144, 170),
        light=(156, 176, 200),
        highlight=(188, 206, 224),
        bounce=(106, 138, 166),
        accent_dark=(104, 54, 52),  # weathered shrine vermilion-cedar
        accent=(146, 76, 68),
        accent_light=(180, 106, 90),
        foliage_dark=(56, 98, 80),
        foliage=(82, 136, 96),
        foliage_light=(122, 172, 120),
        alpha=255,
    ),
    "desert": _ArchPalette(
        contour=(98, 66, 52),
        recess_deep=(72, 46, 40),
        recess=(100, 68, 54),
        mortar=(116, 80, 56),
        shadow=(144, 102, 70),
        mid=(180, 136, 94),
        light=(212, 172, 122),
        highlight=(238, 208, 158),
        bounce=(164, 124, 90),
        accent_dark=(168, 130, 88),  # windblown sand drift & carved ochre
        accent=(208, 174, 122),
        accent_light=(236, 212, 162),
        foliage_dark=None,
        foliage=None,
        foliage_light=None,
        alpha=255,
    ),
    "mars": _ArchPalette(
        contour=(58, 32, 36),
        recess_deep=(40, 22, 26),
        recess=(60, 34, 36),
        mortar=(72, 42, 40),
        shadow=(94, 54, 50),
        mid=(126, 76, 66),
        light=(160, 102, 84),
        highlight=(194, 136, 108),
        bounce=(114, 70, 62),
        accent_dark=(106, 70, 54),  # oxidized bronze / weathered hazard trim / regolith
        accent=(158, 108, 76),
        accent_light=(202, 152, 108),
        foliage_dark=None,
        foliage=None,
        foliage_light=None,
        alpha=255,
    ),
    "lagoon": _ArchPalette(
        contour=(48, 78, 92),
        recess_deep=(34, 60, 78),
        recess=(50, 82, 100),
        mortar=(62, 96, 110),
        shadow=(80, 118, 128),
        mid=(112, 150, 154),
        light=(148, 184, 182),
        highlight=(184, 214, 208),
        bounce=(94, 142, 152),
        accent_dark=(136, 92, 106),  # muted sunken coral & shell barnacles
        accent=(180, 128, 138),
        accent_light=(214, 192, 174),
        foliage_dark=(42, 96, 86),
        foliage=(64, 132, 108),
        foliage_light=(98, 168, 136),
        alpha=255,
    ),
    "deep": _ArchPalette(
        contour=(14, 30, 48),
        recess_deep=(8, 18, 34),
        recess=(16, 34, 56),
        mortar=(22, 44, 68),
        shadow=(32, 62, 88),
        mid=(48, 86, 114),
        light=(72, 114, 142),
        highlight=(102, 148, 174),
        bounce=(38, 78, 102),
        accent_dark=(28, 86, 102),  # subtle bioluminescent abyssal polyps
        accent=(56, 152, 164),
        accent_light=(124, 216, 218),
        foliage_dark=(18, 60, 68),
        foliage=(30, 92, 94),
        foliage_light=(52, 128, 124),
        alpha=255,
    ),
    "cave": _ArchPalette(
        contour=(24, 22, 36),
        recess_deep=(14, 12, 24),
        recess=(26, 24, 40),
        mortar=(36, 34, 52),
        shadow=(50, 48, 70),
        mid=(72, 70, 96),
        light=(102, 100, 128),
        highlight=(134, 132, 162),
        bounce=(64, 58, 84),
        accent_dark=(42, 40, 56),  # forged iron clamp bands & pale quartz flecks
        accent=(74, 72, 94),
        accent_light=(150, 174, 192),
        foliage_dark=(32, 62, 56),
        foliage=(48, 88, 74),
        foliage_light=(74, 120, 96),
        alpha=255,
    ),
}


@dataclass(frozen=True)
class ArchFeature:
    """Metadata record describing one placed background architectural feature."""

    kind: str  # "pillar_full" | "pillar_broken" | "ruin_wall" | "arch" | "torii" | "bulkhead"
    tx0: int
    tx1: int
    ty_top: int  # anchor ceiling tile (pillars) or top open row (walls)
    ty_bot: int  # anchor floor tile (full pillars / walls) or lowest open row (broken pillars)


def _rgba(rgb: _RGB, alpha: int = 255) -> _RGBA:
    return (rgb[0], rgb[1], rgb[2], alpha)


def _is_solid(tilemap, tx: int, ty: int) -> bool:
    solid_type = getattr(tilemap, "solid_type", None)
    if solid_type is not None:
        return solid_type(tx, ty) is not None
    t = tilemap.tilemap.get(f"{tx};{ty}", {}).get("type")
    return t in PHYSICS_TILES


# ---------------------------------------------------------------------------
# Clipped pixel-art drawing primitives
# ---------------------------------------------------------------------------


def _draw_rect(surf: pygame.Surface, x: int, y: int, w: int, h: int, color: _RGBA) -> None:
    if w <= 0 or h <= 0:
        return
    sw, sh = surf.get_size()
    rx0 = max(0, x)
    ry0 = max(0, y)
    rx1 = min(sw, x + w)
    ry1 = min(sh, y + h)
    if rx1 > rx0 and ry1 > ry0:
        surf.fill(color, (rx0, ry0, rx1 - rx0, ry1 - ry0))


def _set_px(surf: pygame.Surface, x: int, y: int, color: _RGBA) -> None:
    sw, sh = surf.get_size()
    if 0 <= x < sw and 0 <= y < sh:
        surf.set_at((x, y), color)


def _draw_beveled_stone(
    surf: pygame.Surface,
    x: int,
    y: int,
    w: int,
    h: int,
    pal: _ArchPalette,
    seed: int,
    *,
    dark_bias: int = 0,
    strata: bool = False,
    pitted: bool = False,
) -> None:
    """Draw one handcrafted pixel-art ashlar stone block with directional
    upper-left beveling, subtle tonal variation, chipped corners and texture.

    ``dark_bias`` shifts the stone darker near wall bases or deep crevices
    (0 = normal lit, 1 = slightly shaded, 2 = deep base AO).
    """
    if w < 2 or h < 2:
        return
    a = pal.alpha
    c_mortar = _rgba(pal.mortar, a)
    c_shadow = _rgba(pal.shadow, a)
    c_mid = _rgba(pal.mid, a)
    c_light = _rgba(pal.light, a)
    c_hi = _rgba(pal.highlight, a)
    c_recess = _rgba(pal.recess, a)

    tone_pick = (seed >> 2) & 0x7
    if dark_bias >= 2:
        body = c_shadow
        top_edge = c_mid if (tone_pick & 1) else c_shadow
        bot_edge = c_mortar
        hi_px: Optional[_RGBA] = None
    elif dark_bias == 1:
        body = c_shadow if tone_pick < 3 else c_mid
        top_edge = c_mid if body == c_shadow else c_light
        bot_edge = c_mortar if body == c_shadow else c_shadow
        hi_px = None
    else:
        if tone_pick == 0:
            body = c_shadow
            top_edge = c_mid
            bot_edge = c_mortar
            hi_px = None
        elif tone_pick in (1, 2):
            body = c_light
            top_edge = c_hi
            bot_edge = c_mid
            hi_px = c_hi
        else:
            body = c_mid
            top_edge = c_light
            bot_edge = c_shadow
            hi_px = c_hi if (seed & 0x3) == 0 else None

    # Fill inner body
    _draw_rect(surf, x, y, w, h, body)

    # Top and left sunlit bevels
    _draw_rect(surf, x, y, w, 1, top_edge)
    if h >= 3:
        _draw_rect(surf, x, y + 1, 1, h - 2, top_edge)

    # Bottom and right shadow bevels
    _draw_rect(surf, x, y + h - 1, w, 1, bot_edge)
    if w >= 3:
        _draw_rect(surf, x + w - 1, y + 1, 1, h - 1, bot_edge)

    # Upper-left specular corner catchlight
    if hi_px is not None:
        _set_px(surf, x, y, hi_px)
        if w >= 5 and (seed & 0x10):
            _set_px(surf, x + 1, y, hi_px)

    # Chipped ancient corner (knocks 1 corner pixel to mortar so stones aren't boxy)
    chip = (seed >> 5) & 0x7
    if w >= 4 and h >= 3:
        if chip == 0:
            _set_px(surf, x + w - 1, y, c_mortar)
        elif chip == 1:
            _set_px(surf, x, y + h - 1, c_mortar)
        elif chip == 2:
            _set_px(surf, x + w - 1, y + h - 1, c_mortar)

    # Internal surface weathering
    if w >= 5 and h >= 4:
        wx = x + 1 + ((seed >> 8) % max(1, w - 3))
        wy = y + 1 + ((seed >> 11) % max(1, h - 2))
        if strata and (seed & 0x3) != 0:
            # Horizontal sedimentary wind-erosion scratch (desert / lagoon)
            run = min(w - 2 - (wx - x), 2 + (seed & 0x3))
            if run >= 2:
                _draw_rect(surf, wx, wy, run, 1, bot_edge)
                if wy > y + 1 and dark_bias == 0 and (seed & 0x4):
                    _draw_rect(surf, wx, wy - 1, run - 1, 1, top_edge)
        elif pitted and (seed & 0x3) == 0:
            # Pitted travertine / eroded cavity
            _set_px(surf, wx, wy, c_mortar)
            if wx + 1 < x + w - 1:
                _set_px(surf, wx + 1, wy, c_recess if dark_bias else bot_edge)
        elif (seed & 0x7) == 0:
            # Hairline diagonal weathered crack
            _set_px(surf, wx, wy, c_mortar)
            if wy + 1 < y + h - 1 and wx + 1 < x + w - 1:
                _set_px(surf, wx + 1, wy + 1, c_mortar)
        elif (seed & 0x7) == 3:
            # Subtle 1px stone grain fleck
            _set_px(surf, wx, wy, bot_edge)


def _draw_moss_drape(
    surf: pygame.Surface,
    x: int,
    y: int,
    width: int,
    max_drop: int,
    pal: _ArchPalette,
    seed: int,
) -> None:
    """Draw a 3-tone draped moss/ivy/sea-moss cluster with cast underside shadow
    and occasional slender trailing vine tendrils."""
    if pal.foliage is None or pal.foliage_dark is None or pal.foliage_light is None:
        return
    if width < 2:
        return
    a = pal.alpha
    c_fd = _rgba(pal.foliage_dark, a)
    c_fm = _rgba(pal.foliage, a)
    c_fl = _rgba(pal.foliage_light, a)
    c_sh = _rgba(pal.mortar, min(255, a))

    for dx in range(width):
        h_col = _tile_hash(seed + dx, y, 401)
        # Taper softly at outer edges of the cluster
        edge_d = min(dx, width - 1 - dx)
        drop = 1 + (h_col % max(1, min(max_drop, 2 + edge_d * 2)))
        for dy in range(drop):
            if dy == 0 and (dx == 0 or (h_col & 0x3) != 0):
                col = c_fl if (dx < width - 1 and (h_col & 1) == 0) else c_fm
            elif dy == drop - 1:
                col = c_fd
            else:
                col = c_fm
            _set_px(surf, x + dx, y + dy, col)
        # Subtle 1px cast shadow right under the moss cushion
        _set_px(surf, x + dx, y + drop, c_sh)

    # Occasional slender hanging vine/kelp tendril from the deepest point
    if width >= 4 and max_drop >= 3 and (seed & 0x3) == 0:
        vx = x + 1 + ((seed >> 4) % max(1, width - 2))
        vlen = 3 + ((seed >> 7) % 5)
        for vy in range(vlen):
            sway = 1 if (vy >= 2 and ((seed >> 10) & 1)) else 0
            px = vx + (sway if (vy & 1) else 0)
            col = c_fm if vy < vlen - 2 else c_fd
            _set_px(surf, px, y + 2 + vy, col)
            if vy == 2 and (seed & 0x8):
                _set_px(surf, px - 1, y + 2 + vy, c_fl)


def _draw_sand_drift(
    surf: pygame.Surface,
    x0: int,
    y_base: int,
    width: int,
    peak_h: int,
    pal: _ArchPalette,
    seed: int,
    *,
    peak_side: int = 0,
) -> None:
    """Draw a windblown sand or Martian regolith drift banked against a base.

    ``peak_side``: -1 peaks on left, 0 peaks near center, +1 peaks on right.
    """
    if width < 4 or peak_h < 2:
        return
    a = pal.alpha
    c_ad = _rgba(pal.accent_dark, a)
    c_am = _rgba(pal.accent, a)
    c_al = _rgba(pal.accent_light, a)
    c_ct = _rgba(pal.contour, a)

    if peak_side < 0:
        peak_x = max(1, width // 4)
    elif peak_side > 0:
        peak_x = min(width - 2, (width * 3) // 4)
    else:
        peak_x = width // 2

    for dx in range(width):
        dist = abs(dx - peak_x) / max(1.0, float(max(peak_x, width - 1 - peak_x)))
        # Smooth wind-swept dune profile quantized cleanly
        raw_h = peak_h * max(0.0, (1.0 - dist * dist))
        h = int(round(raw_h))
        if h <= 0:
            continue
        top_y = y_base - h
        _draw_rect(surf, x0 + dx, top_y, 1, h, c_am)
        # Sunlit crest rim along left-facing slope & peak
        if dx <= peak_x + 1:
            _set_px(surf, x0 + dx, top_y, c_al)
        else:
            _set_px(surf, x0 + dx, top_y, c_am)
        # Subtle shadow ripple near base
        if h >= 3 and ((dx + seed) % 4 != 0):
            _set_px(surf, x0 + dx, y_base - 2, c_ad)
        _set_px(surf, x0 + dx, y_base - 1, c_ct if (dx % 3 == 0) else c_ad)


def _draw_rubble_cluster(
    surf: pygame.Surface,
    x0: int,
    y_base: int,
    width: int,
    pal: _ArchPalette,
    seed: int,
) -> None:
    """Scatter 2-4 tiny beveled fallen stone cobbles nestled along a ruin base."""
    if width < 8:
        return
    a = pal.alpha
    c_ct = _rgba(pal.contour, a)
    c_sh = _rgba(pal.shadow, a)
    c_mid = _rgba(pal.mid, a)
    c_lt = _rgba(pal.light, a)

    count = 2 + (seed % 3)
    for i in range(count):
        rh = _tile_hash(seed + i * 19, y_base, 419)
        rw = 3 + (rh % 3)  # 3..5 px wide
        rht = 2 + ((rh >> 3) % 2)  # 2..3 px tall
        rx = x0 + 1 + ((rh >> 5) % max(1, width - rw - 2))
        ry = y_base - rht
        _draw_rect(surf, rx, ry, rw, rht, c_sh)
        _draw_rect(surf, rx, ry, rw - 1, 1, c_mid)
        _set_px(surf, rx, ry, c_lt)
        _draw_rect(surf, rx, y_base - 1, rw, 1, c_ct)


def _draw_bio_speck(surf: pygame.Surface, x: int, y: int, pal: _ArchPalette, bright: bool = False) -> None:
    """Tiny subtle bioluminescent abyssal polyp with soft halo (deep biome only)."""
    a = pal.alpha
    c_halo = _rgba(pal.accent_dark, a)
    _set_px(surf, x - 1, y, c_halo)
    _set_px(surf, x + 1, y, c_halo)
    _set_px(surf, x, y + 1, c_halo)
    _set_px(surf, x, y, _rgba(pal.accent_light if bright else pal.accent, a))


# ---------------------------------------------------------------------------
# Biome-bespoke support columns (full ceiling-to-floor & fractured hanging)
# ---------------------------------------------------------------------------


def _draw_mars_truss_pillar(
    surf: pygame.Surface,
    cx: int,
    y_start: int,
    y_end: int,
    shaft_w: int,
    full_height: bool,
    ts: int,
    px_tile: int,
    ty_top: int,
    ty_bot: int,
    pal: _ArchPalette,
) -> None:
    """Heavy oxidized Martian industrial steel truss & riveted I-beam column."""
    a = pal.alpha
    c_ct = _rgba(pal.contour, a)
    c_rd = _rgba(pal.recess_deep, a)
    c_rec = _rgba(pal.recess, a)
    c_mt = _rgba(pal.mortar, a)
    c_sh = _rgba(pal.shadow, a)
    c_mid = _rgba(pal.mid, a)
    c_lt = _rgba(pal.light, a)
    c_hi = _rgba(pal.highlight, a)
    c_ad = _rgba(pal.accent_dark, a)
    c_am = _rgba(pal.accent, a)
    c_al = _rgba(pal.accent_light, a)

    half = shaft_w // 2
    sx0 = cx - half
    cap_w = min(ts, shaft_w + 4)
    cap_x = cx - cap_w // 2

    # 1. Bolted steel ceiling mounting bracket & chamfered gusset
    _draw_rect(surf, cap_x, y_start - 1, cap_w, 4, c_mid)
    _draw_rect(surf, cap_x, y_start - 1, cap_w, 1, c_ct)
    _draw_rect(surf, cap_x, y_start, cap_w, 1, c_lt)
    _draw_rect(surf, cap_x, y_start, 1, 3, c_ct)
    _draw_rect(surf, cap_x + cap_w - 1, y_start, 1, 3, c_ct)
    _draw_rect(surf, cap_x + 1, y_start + 2, cap_w - 2, 1, c_sh)
    # Corner mounting bolts
    _set_px(surf, cap_x + 2, y_start + 1, c_hi)
    _set_px(surf, cap_x + cap_w - 3, y_start + 1, c_al)
    # Tapered gusset collar
    _draw_rect(surf, sx0 - 1, y_start + 3, shaft_w + 2, 2, c_sh)
    _draw_rect(surf, sx0 - 1, y_start + 3, 1, 2, c_ct)
    _draw_rect(surf, sx0 + shaft_w, y_start + 3, 1, 2, c_ct)
    _draw_rect(surf, sx0, y_start + 3, 2, 1, c_lt)
    _draw_rect(surf, sx0, y_start + 5, shaft_w, 1, c_ct)

    # 2. Riveted steel side rails & deep recessed truss bays with 3D X-bracing
    shaft_top = y_start + 6
    shaft_bot = (y_end - 5) if full_height else (y_end - 8)
    shaft_h = max(0, shaft_bot - shaft_top)

    if shaft_h > 0:
        # Recessed inner web cavity
        _draw_rect(surf, sx0 + 3, shaft_top, shaft_w - 6, shaft_h, c_rd)
        if shaft_w >= 12:
            _draw_rect(surf, sx0 + 4, shaft_top, shaft_w - 8, shaft_h, c_rec)

        # Left vertical I-beam flange (lit)
        _draw_rect(surf, sx0, shaft_top, 1, shaft_h, c_ct)
        _draw_rect(surf, sx0 + 1, shaft_top, 1, shaft_h, c_lt)
        _draw_rect(surf, sx0 + 2, shaft_top, 1, shaft_h, c_mid)
        # Right vertical I-beam flange (shaded)
        _draw_rect(surf, sx0 + shaft_w - 3, shaft_top, 1, shaft_h, c_sh)
        _draw_rect(surf, sx0 + shaft_w - 2, shaft_top, 1, shaft_h, c_mt)
        _draw_rect(surf, sx0 + shaft_w - 1, shaft_top, 1, shaft_h, c_ct)

        # Horizontal bolted girder plates + 2-tone diagonal cross-struts every 12 px
        bay_step = 12
        inner_w = shaft_w - 6
        bay_idx = 0
        for gy in range(shaft_top, shaft_bot, bay_step):
            # Girder plate
            _draw_rect(surf, sx0 + 1, gy, shaft_w - 2, 2, c_mid)
            _draw_rect(surf, sx0 + 1, gy, shaft_w - 3, 1, c_lt)
            _draw_rect(surf, sx0 + 1, gy + 2, shaft_w - 2, 1, c_ct)
            # Specular rivets & occasional rust streak
            _set_px(surf, sx0 + 1, gy, c_hi)
            _set_px(surf, sx0 + shaft_w - 2, gy, c_am)
            bh = _tile_hash(px_tile, ty_top + bay_idx, 157)
            if (bh & 0x3) == 0:
                _set_px(surf, sx0 + 1, gy + 3, c_ad)
                _set_px(surf, sx0 + 1, gy + 4, c_sh)

            # Clean alternating Warren truss diagonal inside bay (reads crisp at 10-12px width!)
            bay_y0 = gy + 3
            bay_h = min(bay_step - 3, shaft_bot - bay_y0)
            if bay_h >= 4 and inner_w >= 4:
                flip = (bay_idx & 1) == 1
                for k in range(bay_h):
                    t = k / max(1, bay_h - 1)
                    dx = round(t * (inner_w - 1))
                    if flip:
                        dx = (inner_w - 1) - dx
                    px_d = sx0 + 3 + dx
                    py_d = bay_y0 + k
                    # Shadow underside pixel
                    if py_d + 1 < shaft_bot and k < bay_h - 1:
                        _set_px(surf, px_d, py_d + 1, c_ct)
                    # Main oxidized steel strut with sunlit upper-left bevel
                    _set_px(surf, px_d, py_d, c_am if (k > 0) else c_al)
                    if not flip and dx + 1 < inner_w:
                        _set_px(surf, px_d + 1, py_d, c_ad)
                    elif flip and dx > 0:
                        _set_px(surf, px_d - 1, py_d, c_ad)
                # Rivet bolt where diagonal meets girder corners
                _set_px(surf, sx0 + 3 if not flip else sx0 + 2 + inner_w, bay_y0, c_al)
            bay_idx += 1

        # Optional clamped thin conduit pipe running down right flank on half of pillars
        if (_tile_hash(px_tile, ty_top, 167) & 1) == 0 and shaft_h >= 16:
            pipe_x = sx0 + shaft_w
            _draw_rect(surf, pipe_x, shaft_top + 2, 2, shaft_h - 4, c_sh)
            _draw_rect(surf, pipe_x, shaft_top + 2, 1, shaft_h - 4, c_am)
            for cy_clamp in range(shaft_top + 8, shaft_bot - 4, 16):
                _draw_rect(surf, pipe_x - 1, cy_clamp, 3, 2, c_ct)
                _set_px(surf, pipe_x, cy_clamp, c_al)

    # 3. Floor mounting pedestal OR sheared broken steel truss with dangling cables
    if full_height:
        base_w = min(ts, shaft_w + 4)
        base_x = cx - base_w // 2
        _draw_rect(surf, sx0 - 1, y_end - 5, shaft_w + 2, 2, c_sh)
        _draw_rect(surf, sx0, y_end - 5, 2, 1, c_lt)
        _draw_rect(surf, sx0 - 1, y_end - 5, 1, 2, c_ct)
        _draw_rect(surf, sx0 + shaft_w, y_end - 5, 1, 2, c_ct)
        _draw_rect(surf, base_x, y_end - 3, base_w, 4, c_mid)
        _draw_rect(surf, base_x, y_end - 3, base_w, 1, c_lt)
        _draw_rect(surf, base_x, y_end - 3, 1, 4, c_ct)
        _draw_rect(surf, base_x + base_w - 1, y_end - 3, 1, 4, c_ct)
        _draw_rect(surf, base_x + 1, y_end - 1, base_w - 2, 2, c_sh)
        _set_px(surf, base_x + 2, y_end - 2, c_hi)
        _set_px(surf, base_x + base_w - 3, y_end - 2, c_am)
        # Regolith dust drift banking onto base
        _draw_sand_drift(surf, base_x - 2, y_end + 1, base_w + 4, 3, pal, _tile_hash(px_tile, ty_bot, 173))
    else:
        # Sheared bent steel ends & dangling broken wire filaments
        for col in range(shaft_w):
            bh = 2 + (_tile_hash(px_tile * 16 + col, ty_bot, 163) % 5)
            if col == 0 or col == shaft_w - 1:
                col_c = c_ct
            elif col <= 2:
                col_c = c_lt if col == 1 else c_mid
            elif col >= shaft_w - 3:
                col_c = c_sh
            else:
                col_c = c_rd if bh <= 3 else c_ad
            _draw_rect(surf, sx0 + col, shaft_bot, 1, bh, col_c)
            _set_px(surf, sx0 + col, shaft_bot + bh, c_ct)
        # 2 dangling dark snapped cables/rebar
        for ci in range(2):
            ch = _tile_hash(px_tile, ty_bot + ci, 179)
            wx = sx0 + 2 + (ch % max(1, shaft_w - 4))
            wlen = 4 + ((ch >> 4) % 5)
            for k in range(wlen):
                sway = 1 if (k >= 2 and (ch & 1)) else (-1 if k >= 3 else 0)
                _set_px(surf, wx + sway, shaft_bot + 3 + k, c_ct if k < wlen - 1 else c_ad)


def _draw_pillar(
    surf: pygame.Surface,
    chunk_wx: int,
    chunk_wy: int,
    px_tile: int,
    ty_top: int,
    ty_bot: int,
    full_height: bool,
    ts: int,
    world: str,
    pal: _ArchPalette,
) -> None:
    """Draw a biome-bespoke support column anchored to ceiling ``(px_tile, ty_top)``."""
    # Local coordinates relative to chunk origin
    cx = px_tile * ts + ts // 2 - chunk_wx
    y_start = (ty_top + 1) * ts - chunk_wy
    y_end = ty_bot * ts - chunk_wy  # exclusive bottom of shaft
    span_px = y_end - y_start
    if span_px < 10:
        return

    h_seed = _tile_hash(px_tile, ty_top, 131)
    shaft_w = 10 if (h_seed & 1) == 0 else 12

    if world == "mars":
        _draw_mars_truss_pillar(surf, cx, y_start, y_end, shaft_w, full_height, ts, px_tile, ty_top, ty_bot, pal)
        return

    a = pal.alpha
    c_ct = _rgba(pal.contour, a)
    c_rd = _rgba(pal.recess_deep, a)
    c_mt = _rgba(pal.mortar, a)
    c_sh = _rgba(pal.shadow, a)
    c_mid = _rgba(pal.mid, a)
    c_lt = _rgba(pal.light, a)
    c_hi = _rgba(pal.highlight, a)
    c_bnc = _rgba(pal.bounce, a)
    c_ad = _rgba(pal.accent_dark, a)
    c_am = _rgba(pal.accent, a)
    c_al = _rgba(pal.accent_light, a)

    half = shaft_w // 2
    sx0 = cx - half
    cap_w = min(ts, shaft_w + 4)
    cap_x = cx - cap_w // 2

    # 1. Biome-bespoke top capital anchored flush (-1px tucked) under ceiling tile
    if world == "desert":
        # Sculpted Egyptian lotus / papyrus bell capital
        _draw_rect(surf, cap_x, y_start - 1, cap_w, 3, c_mid)
        _draw_rect(surf, cap_x, y_start, cap_w, 1, c_hi)
        _draw_rect(surf, cap_x, y_start + 1, cap_w, 1, c_lt)
        _draw_rect(surf, cap_x, y_start - 1, 1, 3, c_ct)
        _draw_rect(surf, cap_x + cap_w - 1, y_start - 1, 1, 3, c_ct)
        # Flared lotus bell with carved petal flutes
        bell_w = cap_w - 2
        bell_x = cx - bell_w // 2
        _draw_rect(surf, bell_x, y_start + 2, bell_w, 3, c_mid)
        _draw_rect(surf, bell_x, y_start + 2, 1, 3, c_ct)
        _draw_rect(surf, bell_x + bell_w - 1, y_start + 2, 1, 3, c_ct)
        _draw_rect(surf, bell_x + 1, y_start + 2, 2, 3, c_lt)
        _draw_rect(surf, bell_x + bell_w - 3, y_start + 2, 2, 3, c_sh)
        for fx in range(bell_x + 3, bell_x + bell_w - 3, 2):
            _draw_rect(surf, fx, y_start + 2, 1, 3, c_sh)
            _set_px(surf, fx - 1, y_start + 2, c_hi)
        # Double carved neck collar rings
        _draw_rect(surf, sx0, y_start + 5, shaft_w, 2, c_am)
        _draw_rect(surf, sx0, y_start + 5, 1, 2, c_ct)
        _draw_rect(surf, sx0 + shaft_w - 1, y_start + 5, 1, 2, c_ct)
        _draw_rect(surf, sx0 + 1, y_start + 5, 3, 1, c_al)
        _draw_rect(surf, sx0 + 1, y_start + 6, shaft_w - 2, 1, c_mt)
        shaft_top = y_start + 7
    elif world == "lagoon":
        # Ionic sunken marble capital with curled corner volute scrolls
        _draw_rect(surf, cap_x, y_start - 1, cap_w, 3, c_mid)
        _draw_rect(surf, cap_x, y_start, cap_w, 1, c_hi)
        _draw_rect(surf, cap_x, y_start - 1, 1, 3, c_ct)
        _draw_rect(surf, cap_x + cap_w - 1, y_start - 1, 1, 3, c_ct)
        # Twin curled volute scrolls at left & right
        _draw_rect(surf, cap_x, y_start + 2, cap_w, 3, c_sh)
        _draw_rect(surf, cap_x + 3, y_start + 2, cap_w - 6, 3, c_mid)
        _draw_rect(surf, cap_x + 1, y_start + 2, 2, 2, c_lt)
        _set_px(surf, cap_x + 1, y_start + 3, c_mt)  # left scroll eye
        _draw_rect(surf, cap_x + cap_w - 3, y_start + 2, 2, 2, c_bnc)
        _set_px(surf, cap_x + cap_w - 2, y_start + 3, c_mt)  # right scroll eye
        _draw_rect(surf, cap_x, y_start + 2, 1, 3, c_ct)
        _draw_rect(surf, cap_x + cap_w - 1, y_start + 2, 1, 3, c_ct)
        # Molded neck astragal
        _draw_rect(surf, sx0, y_start + 5, shaft_w, 1, c_lt)
        _draw_rect(surf, sx0, y_start + 6, shaft_w, 1, c_mt)
        shaft_top = y_start + 7
    elif world == "cave":
        # Heavy vaulted subterranean stepped corbel capital
        _draw_rect(surf, cap_x, y_start - 1, cap_w, 3, c_mid)
        _draw_rect(surf, cap_x + 1, y_start, cap_w - 2, 1, c_hi)
        _draw_rect(surf, cap_x + 1, y_start + 1, cap_w - 2, 1, c_lt)
        _draw_rect(surf, cap_x, y_start - 1, 1, 3, c_ct)
        _draw_rect(surf, cap_x + cap_w - 1, y_start - 1, 1, 3, c_ct)
        # Second corbel step
        c2_w = min(cap_w - 2, shaft_w + 2)
        c2_x = cx - c2_w // 2
        _draw_rect(surf, c2_x, y_start + 2, c2_w, 2, c_sh)
        _draw_rect(surf, c2_x + 1, y_start + 2, 2, 2, c_lt)
        _draw_rect(surf, c2_x + 3, y_start + 2, c2_w - 6, 2, c_mid)
        _draw_rect(surf, c2_x, y_start + 2, 1, 2, c_ct)
        _draw_rect(surf, c2_x + c2_w - 1, y_start + 2, 1, 2, c_ct)
        # Heavy carved collar & deep undercut shadow
        _draw_rect(surf, sx0, y_start + 4, shaft_w, 2, c_ad)
        _draw_rect(surf, sx0 + 1, y_start + 4, shaft_w - 2, 1, c_am)
        _set_px(surf, sx0 + 2, y_start + 4, c_al)
        _draw_rect(surf, sx0, y_start + 6, shaft_w, 1, c_rd)
        shaft_top = y_start + 7
    else:
        # Sky & Deep: sculpted 3-tier temple capital with carved dentil notches
        _draw_rect(surf, cap_x, y_start - 1, cap_w, 3, c_mid)
        _draw_rect(surf, cap_x + 1, y_start, cap_w - 2, 1, c_hi)
        _draw_rect(surf, cap_x + 1, y_start + 1, cap_w - 2, 1, c_lt)
        _draw_rect(surf, cap_x, y_start - 1, 1, 3, c_ct)
        _draw_rect(surf, cap_x + cap_w - 1, y_start - 1, 1, 3, c_ct)
        # Carved dentil frieze band
        dent_w = cap_w - 2
        dent_x = cx - dent_w // 2
        _draw_rect(surf, dent_x, y_start + 2, dent_w, 2, c_sh)
        _draw_rect(surf, dent_x, y_start + 2, 1, 2, c_ct)
        _draw_rect(surf, dent_x + dent_w - 1, y_start + 2, 1, 2, c_ct)
        for dx in range(dent_x + 1, dent_x + dent_w - 1, 2):
            _set_px(surf, dx, y_start + 2, c_lt if dx < cx else c_mid)
        # Astragal collar + underside shadow
        _draw_rect(surf, sx0, y_start + 4, shaft_w, 1, c_mid)
        _draw_rect(surf, sx0 + 1, y_start + 4, 3, 1, c_lt)
        _draw_rect(surf, sx0, y_start + 5, shaft_w, 1, c_mt)
        shaft_top = y_start + 6

    # 2. Cylindrical 3D-shaded column shaft
    shaft_bot = (y_end - 5) if full_height else (y_end - 7)
    shaft_h = max(0, shaft_bot - shaft_top)

    if shaft_h > 0:
        # Base cylindrical shading ramp: contour | light | hi | mid... | shadow | bounce | contour
        _draw_rect(surf, sx0, shaft_top, shaft_w, shaft_h, c_mid)
        _draw_rect(surf, sx0, shaft_top, 1, shaft_h, c_ct)
        _draw_rect(surf, sx0 + shaft_w - 1, shaft_top, 1, shaft_h, c_ct)
        _draw_rect(surf, sx0 + 1, shaft_top, 2, shaft_h, c_lt)
        _draw_rect(surf, sx0 + 2, shaft_top, 1, shaft_h, c_hi)
        _draw_rect(surf, sx0 + shaft_w - 4, shaft_top, 2, shaft_h, c_sh)
        _draw_rect(surf, sx0 + shaft_w - 2, shaft_top, 1, shaft_h, c_bnc)

        # Cast AO shadow from capital onto top 2px of shaft
        _draw_rect(surf, sx0 + 1, shaft_top, shaft_w - 2, 1, c_mt)
        _draw_rect(surf, sx0 + 1, shaft_top + 1, shaft_w - 2, 1, c_sh)

        # Biome-specific vertical fluting / relief channels
        if world in ("sky", "lagoon", "deep"):
            # Sculpted concave flutes with subtle highlight lip & shadow trough
            for fx in range(sx0 + 4, sx0 + shaft_w - 3, 2):
                _draw_rect(surf, fx, shaft_top + 2, 1, max(0, shaft_h - 2), c_sh)
                if fx - 1 >= sx0 + 3:
                    _draw_rect(surf, fx - 1, shaft_top + 2, 1, max(0, shaft_h - 2), c_lt if fx <= cx else c_mid)

        # Carved horizontal drum seams, weathering, biome bands & vegetation
        # Use taller monumental drums (12-15px) with broken sunlit seams so fluting flows cleanly
        course_step = 13 if world in ("sky", "lagoon", "deep") else 11
        course_idx = 0
        mid_y = shaft_top + shaft_h // 2
        gy = shaft_top + course_step + (_tile_hash(px_tile, ty_top, 145) % 4)
        while gy < shaft_bot - 3:
            ch = _tile_hash(px_tile, ty_top + course_idx, 149)
            # Weathered horizontal drum seam: darker in shadow side, softened/broken across sunlit flutes
            if world in ("sky", "lagoon", "deep"):
                _draw_rect(surf, sx0 + 1, gy, shaft_w - 2, 1, c_sh)
                _draw_rect(surf, sx0 + 3, gy, shaft_w - 5, 1, c_mt)
                if (ch & 1) == 0:
                    _set_px(surf, sx0 + 2, gy, c_mid)  # subtle sunlit break across crest
                if gy + 1 < shaft_bot:
                    _draw_rect(surf, sx0 + 1, gy + 1, 2, 1, c_lt)
                    _set_px(surf, sx0 + 2, gy + 1, c_hi)
            else:
                _draw_rect(surf, sx0 + 1, gy, shaft_w - 2, 1, c_mt)
                if gy + 1 < shaft_bot:
                    _draw_rect(surf, sx0 + 1, gy + 1, min(4, shaft_w - 3), 1, c_lt)
                    _set_px(surf, sx0 + 2, gy + 1, c_hi)

            # Cave forged iron clamp band on one mid seam
            if world == "cave" and abs(gy - mid_y) <= course_step // 2 + 1 and shaft_h >= 24:
                _draw_rect(surf, sx0, gy - 1, shaft_w, 3, c_ad)
                _draw_rect(surf, sx0 + 1, gy - 1, shaft_w - 2, 1, c_am)
                _set_px(surf, sx0 + 2, gy, c_al)
                _set_px(surf, sx0 + shaft_w - 3, gy, c_am)
            # Desert carved geometric / hieroglyph frieze band mid-shaft
            elif world == "desert" and abs(gy - mid_y) <= course_step // 2 + 1 and shaft_h >= 24:
                _draw_rect(surf, sx0 + 1, gy - 4, shaft_w - 2, 1, c_mt)
                _draw_rect(surf, sx0 + 1, gy - 3, shaft_w - 2, 3, c_sh)
                for rx in range(sx0 + 2, sx0 + shaft_w - 2, 2):
                    _set_px(surf, rx, gy - 2, c_al if rx <= cx else c_am)
                    _set_px(surf, rx, gy - 1, c_mt)
            else:
                # Weathered cracks, seawater notches, moss, coral or bio-polyps
                if (ch & 0x3) == 0 and gy + 3 < shaft_bot:
                    # Stepped diagonal crack across stone drum
                    crack_x = sx0 + 2 + ((ch >> 3) % max(1, shaft_w - 5))
                    _set_px(surf, crack_x, gy + 1, c_mt)
                    _set_px(surf, crack_x + 1, gy + 2, c_mt)
                    if (ch & 0x10) and crack_x + 2 < sx0 + shaft_w - 1:
                        _set_px(surf, crack_x + 2, gy + 3, c_sh)
                elif world == "desert" and (ch & 0x3) == 1:
                    # Horizontal wind-erosion striation across sandstone
                    ex = sx0 + 2 + ((ch >> 4) % max(1, shaft_w - 5))
                    _draw_rect(surf, ex, gy - 3, 3, 1, c_sh)
                    _draw_rect(surf, ex, gy - 4, 2, 1, c_hi)
                elif world in ("lagoon", "deep") and (ch & 0x7) == 2:
                    # Seawater erosion notch biting 1px into column flank
                    notch_side = sx0 if (ch & 0x8) else (sx0 + shaft_w - 1)
                    _set_px(surf, notch_side, gy - 2, (0, 0, 0, 0))
                    _set_px(surf, notch_side + (1 if notch_side == sx0 else -1), gy - 2, c_ct)
                elif world == "cave" and (ch & 0xF) == 3:
                    # Tiny pale quartz glint tucked in seam
                    qx = sx0 + 2 + ((ch >> 5) % max(1, shaft_w - 4))
                    _set_px(surf, qx, gy, c_al)

                # Moss / sea-moss clinging to seam
                if pal.foliage is not None and (ch & 0x7) == 1 and gy + 4 < shaft_bot:
                    mx = sx0 + 1 + ((ch >> 4) % max(1, shaft_w - 4))
                    _draw_moss_drape(surf, mx, gy - 1, min(4, sx0 + shaft_w - 1 - mx), 3, pal, ch)
                # Deep subtle bioluminescent polyp tucked in sheltered shadow seam
                if world == "deep" and (ch & 0x7) == 5:
                    bx = sx0 + shaft_w - 4 - ((ch >> 4) % 2)
                    _draw_bio_speck(surf, bx, gy - 1, pal, bright=((ch & 0x10) == 0))
                # Lagoon tiny coral / barnacle flecks near lower shaft
                if world == "lagoon" and gy > shaft_top + shaft_h // 2 and (ch & 0x7) == 4:
                    bx = sx0 + 1 + ((ch >> 4) % max(1, shaft_w - 3))
                    _set_px(surf, bx, gy - 1, c_am)
                    _set_px(surf, bx + 1, gy, c_al)
            course_idx += 1
            gy += course_step + ((ch >> 6) % 3)

        # Draping ivy / sea-moss cascading from underside of capital on ~40% of vegetated pillars
        if pal.foliage is not None and (h_seed & 0x7) < 3 and shaft_h >= 12:
            vx = sx0 + 1 + ((h_seed >> 4) % max(1, shaft_w - 4))
            _draw_moss_drape(surf, vx, shaft_top, min(4, shaft_w - 2), 4, pal, h_seed ^ 0x55)

    # 3. Bottom stepped pedestal (full column) OR 3D fractured masonry edge (broken column)
    if full_height:
        base_w = min(ts, shaft_w + 4)
        base_x = cx - base_w // 2
        # Upper torus molding
        _draw_rect(surf, sx0 - 1, y_end - 5, shaft_w + 2, 2, c_mid)
        _draw_rect(surf, sx0 - 1, y_end - 5, shaft_w + 2, 1, c_lt)
        _set_px(surf, sx0, y_end - 5, c_hi)
        _draw_rect(surf, sx0 - 1, y_end - 5, 1, 2, c_ct)
        _draw_rect(surf, sx0 + shaft_w, y_end - 5, 1, 2, c_ct)
        _draw_rect(surf, sx0, y_end - 4, shaft_w, 1, c_sh)
        # Wide lower square plinth (tucked +1px behind floor)
        _draw_rect(surf, base_x, y_end - 3, base_w, 4, c_mid)
        _draw_rect(surf, base_x + 1, y_end - 3, base_w - 2, 1, c_lt)
        _set_px(surf, base_x + 1, y_end - 3, c_hi)
        _draw_rect(surf, base_x + 1, y_end - 1, base_w - 2, 2, c_sh)
        _draw_rect(surf, base_x, y_end - 3, 1, 4, c_ct)
        _draw_rect(surf, base_x + base_w - 1, y_end - 3, 1, 4, c_ct)
        # Biome footing dressing
        if world == "desert":
            _draw_sand_drift(surf, base_x - 2, y_end + 1, base_w + 4, 4, pal, _tile_hash(px_tile, ty_bot, 181))
        elif world == "lagoon":
            # Tiny barnacle/coral specks on sunken plinth
            _set_px(surf, base_x + 2, y_end - 2, c_al)
            _set_px(surf, base_x + base_w - 3, y_end - 2, c_am)
            _set_px(surf, base_x + base_w - 2, y_end - 1, c_ad)
        elif pal.foliage is not None and (h_seed & 0x3) == 0:
            _draw_moss_drape(surf, base_x + 1, y_end - 3, 3, 2, pal, h_seed ^ 0x99)
    else:
        # Chunky 2-3px stepped fractured stone drums (reads as real cleaved masonry, not a barcode)
        step = 2
        cols = shaft_w // step
        for ci in range(cols):
            # Taper slightly shorter near the outer edges, jagged in middle
            bh = 2 + (_tile_hash(px_tile * 8 + ci, ty_bot, 163) % 5)
            bx = sx0 + ci * step
            for dx in range(step):
                col = ci * step + dx
                if col == 0 or col == shaft_w - 1:
                    col_c = c_ct
                elif col <= 2:
                    col_c = c_lt if col == 1 else c_hi
                elif col >= shaft_w - 3:
                    col_c = c_sh
                else:
                    col_c = c_mid
                _draw_rect(surf, bx + dx, shaft_bot, 1, bh, col_c)
                _set_px(surf, bx + dx, shaft_bot + bh, c_ct)
            # Highlight fractured bevel on top of cleaved step
            if ci > 0 and ci < cols - 1:
                _set_px(surf, bx, shaft_bot + bh - 1, c_sh)
            # Cave: tiny calcified stalactite drip tips on lowest fractured chunks
            if world == "cave" and bh >= 5:
                _set_px(surf, bx + 1, shaft_bot + bh + 1, c_sh)
                _set_px(surf, bx + 1, shaft_bot + bh + 2, c_lt)
            # Vegetated worlds: hanging ivy / kelp filaments from broken lip
            elif pal.foliage is not None and bh >= 4 and (ci % 2 == 1):
                _draw_moss_drape(surf, bx, shaft_bot + bh - 1, 2, 3, pal, px_tile * 13 + ci)


# ---------------------------------------------------------------------------
# Handcrafted Shrine Torii (Sky), Armored Bulkhead (Mars), Arches & Ruins
# ---------------------------------------------------------------------------


def _draw_torii(
    surf: pygame.Surface,
    x0: int,
    total_w: int,
    y_base: int,
    gate_h: int,
    seg_x: int,
    ty_floor: int,
    pal: _ArchPalette,
) -> None:
    """Weathered vermilion-cedar shrine Torii gate with curved upturned kasagi
    eaves, slate cap, gakuzuka plaque, shimenawa rope, shide charms, and mossy
    stone kamebara footings."""
    a = pal.alpha
    c_ct = _rgba(pal.contour, a)
    c_sh = _rgba(pal.shadow, a)
    c_mid = _rgba(pal.mid, a)
    c_lt = _rgba(pal.light, a)
    c_hi = _rgba(pal.highlight, a)
    c_rd = _rgba(pal.recess_deep, a)
    # Vermilion-cedar timber ramp
    c_wd = _rgba(pal.accent_dark, a)
    c_wm = _rgba(pal.accent, a)
    c_wl = _rgba(pal.accent_light, a)
    # Dark weathered wood outline (rich warm umber-slate)
    c_wo = (72, 40, 44, a)

    y_top = y_base - gate_h
    post_w = 5
    inset = max(6, min(10, total_w // 6))
    post_l = x0 + inset
    post_r = x0 + total_w - inset - post_w
    if post_r - post_l < 14:
        post_l = x0 + 5
        post_r = x0 + total_w - 5 - post_w

    # 1. Sculpted tapered stone kamebara footings anchored into the platform
    for px in (post_l, post_r):
        # Upper collar ring (narrower)
        _draw_rect(surf, px - 1, y_base - 6, post_w + 2, 2, c_mid)
        _draw_rect(surf, px - 1, y_base - 6, post_w + 2, 1, c_lt)
        _set_px(surf, px, y_base - 6, c_hi)
        _draw_rect(surf, px - 1, y_base - 6, 1, 2, c_ct)
        _draw_rect(surf, px + post_w, y_base - 6, 1, 2, c_ct)
        _draw_rect(surf, px - 1, y_base - 7, post_w + 2, 1, c_ct)
        # Wide stepped lower plinth
        _draw_rect(surf, px - 2, y_base - 4, post_w + 4, 4, c_mid)
        _draw_rect(surf, px - 2, y_base - 4, post_w + 4, 1, c_lt)
        _set_px(surf, px - 1, y_base - 4, c_hi)
        _draw_rect(surf, px - 1, y_base - 2, post_w + 2, 2, c_sh)
        _draw_rect(surf, px - 2, y_base - 4, 1, 4, c_ct)
        _draw_rect(surf, px + post_w + 1, y_base - 4, 1, 4, c_ct)

    # 2. Sturdy weathered vermilion-cedar hashira posts (cylindrical 3-tone shading)
    post_top = y_top + 6
    post_h = max(8, (y_base - 6) - post_top)
    for pi, px in enumerate((post_l, post_r)):
        _draw_rect(surf, px, post_top, post_w, post_h, c_wm)
        _draw_rect(surf, px, post_top, 1, post_h, c_wo)
        _draw_rect(surf, px + 1, post_top, 1, post_h, c_wl)
        _draw_rect(surf, px + post_w - 2, post_top, 1, post_h, c_wd)
        _draw_rect(surf, px + post_w - 1, post_top, 1, post_h, c_wo)
        # Subtle vertical timber grain / weathered dark rings
        gh = _tile_hash(seg_x + pi, ty_floor, 307)
        for gy in range(post_top + 4, y_base - 8, 6):
            if ((gh >> (gy % 8)) & 1) == 0:
                _set_px(surf, px + 2, gy, c_wd)
        # Decorative collar rings near top of post (daiwa)
        _draw_rect(surf, px - 1, post_top + 1, post_w + 2, 2, c_wo)
        _draw_rect(surf, px, post_top + 1, 2, 1, c_wl)

    # 3. Lower tie beam (nuki) extending past both posts with end-wedges (kusabi)
    nuki_y = y_top + 12
    nuki_x = post_l - 5
    nuki_w = (post_r - post_l) + post_w + 10
    _draw_rect(surf, nuki_x, nuki_y, nuki_w, 4, c_wm)
    _draw_rect(surf, nuki_x, nuki_y, nuki_w, 1, c_wl)
    _draw_rect(surf, nuki_x, nuki_y + 3, nuki_w, 1, c_wo)
    _draw_rect(surf, nuki_x, nuki_y, 1, 4, c_wo)
    _draw_rect(surf, nuki_x + nuki_w - 1, nuki_y, 1, 4, c_wo)
    # Darker wooden kusabi wedges where nuki pierces each post + cast shadow below
    for px in (post_l, post_r):
        _draw_rect(surf, px - 1, nuki_y - 1, post_w + 2, 1, c_wo)
        _draw_rect(surf, px, nuki_y + 4, post_w, 2, c_wd)

    # 4. Central framed gakuzuka nameplate plaque between nuki and kasagi
    mid_cx = (post_l + post_r + post_w) // 2
    plaque_x = mid_cx - 3
    plaque_y = y_top + 6
    plaque_h = max(4, nuki_y - plaque_y)
    _draw_rect(surf, plaque_x, plaque_y, 7, plaque_h, c_wo)
    _draw_rect(surf, plaque_x + 1, plaque_y + 1, 5, max(1, plaque_h - 2), c_rd)
    # Subtle muted gold/cream calligraphic emblem pixels inside tablet
    _set_px(surf, mid_cx, plaque_y + 2, c_hi)
    if plaque_h >= 6:
        _set_px(surf, mid_cx, plaque_y + 3, c_lt)
        _set_px(surf, mid_cx - 1, plaque_y + 3, c_wl)
        _set_px(surf, mid_cx + 1, plaque_y + 3, c_wl)

    # 5. Graceful curved upturned kasagi lintel + dark slate-blue shimaki roof cap
    span_x = post_l - 8
    span_w = (post_r - post_l) + post_w + 16
    # Under-lintel cedar beam (shimaki)
    _draw_rect(surf, span_x + 1, y_top + 4, span_w - 2, 3, c_wm)
    _draw_rect(surf, span_x + 2, y_top + 4, span_w - 4, 1, c_wl)
    _draw_rect(surf, span_x + 1, y_top + 6, span_w - 2, 1, c_wo)
    # Dark slate tiled roof cap curving gently upward at both eaves
    for dx in range(span_w):
        # Curve lift: 0 across center, +1 near ends, +2 at outer 3px eave tips
        edge_d = min(dx, span_w - 1 - dx)
        lift = 2 if edge_d < 3 else (1 if edge_d < 7 else 0)
        ry = y_top + 2 - lift
        _draw_rect(surf, span_x + dx, ry, 1, 3, c_ct)
        _set_px(surf, span_x + dx, ry, c_lt if edge_d > 1 else c_hi)
        _set_px(surf, span_x + dx, ry + 1, c_sh)
        if lift > 0:
            # Fill cedar underside curving up under the upturned eave tip
            _draw_rect(surf, span_x + dx, ry + 3, 1, lift, c_wm if edge_d >= 2 else c_wd)
            _set_px(surf, span_x + dx, ry + 3 + lift, c_wo)
    # Crisp outer tips of upturned eaves
    _set_px(surf, span_x - 1, y_top, c_ct)
    _set_px(surf, span_x + span_w, y_top, c_ct)

    # 6. Delicate draped shimenawa rope under the nuki with tiny paper shide charms
    rope_x0 = post_l + post_w
    rope_x1 = post_r - 1
    rope_span = rope_x1 - rope_x0
    if rope_span >= 12:
        c_rope = _rgba(pal.light, a)
        c_rope_sh = _rgba(pal.shadow, a)
        c_shide = _rgba(pal.highlight, a)
        for rx in range(rope_x0, rope_x1 + 1):
            t = (rx - rope_x0) / max(1, rope_span)
            sag = round(math.sin(t * math.pi) * 3.0)
            ry = nuki_y + 4 + sag
            _set_px(surf, rx, ry, c_rope)
            if sag >= 2:
                _set_px(surf, rx, ry + 1, c_rope_sh)
        # Three tiny zigzag shide paper charms hanging from the rope
        for frac in (0.25, 0.5, 0.75):
            sx = rope_x0 + round(rope_span * frac)
            sag = round(math.sin(frac * math.pi) * 3.0)
            sy = nuki_y + 5 + sag
            _set_px(surf, sx, sy, c_shide)
            _set_px(surf, sx + 1, sy + 1, c_shide)
            _set_px(surf, sx, sy + 2, c_lt)

    # 7. Subtle moss tufts clinging to stone footings & roof edge
    seed = _tile_hash(seg_x, ty_floor, 311)
    if pal.foliage is not None:
        _draw_moss_drape(surf, post_l - 1, y_base - 6, 3, 2, pal, seed)
        if (seed & 1) == 0:
            _draw_moss_drape(surf, span_x + span_w // 3, y_top + 2, 4, 2, pal, seed ^ 0x33)


def _draw_bulkhead(
    surf: pygame.Surface,
    x0: int,
    total_w: int,
    y_base: int,
    wall_h: int,
    seg_x: int,
    ty_floor: int,
    pal: _ArchPalette,
) -> None:
    """High-craft oxidized Martian outpost armored bulkhead with chamfered steel
    frame, bolted gusset plates, 3D louvered vents or twin blast-doors, muted
    hazard kickplate, side conduit pipe and regolith dust drift."""
    a = pal.alpha
    c_ct = _rgba(pal.contour, a)
    c_rd = _rgba(pal.recess_deep, a)
    c_rec = _rgba(pal.recess, a)
    c_mt = _rgba(pal.mortar, a)
    c_sh = _rgba(pal.shadow, a)
    c_mid = _rgba(pal.mid, a)
    c_lt = _rgba(pal.light, a)
    c_hi = _rgba(pal.highlight, a)
    c_ad = _rgba(pal.accent_dark, a)
    c_am = _rgba(pal.accent, a)
    c_al = _rgba(pal.accent_light, a)

    seed = _tile_hash(seg_x, ty_floor, 331)
    y_top = y_base - wall_h
    inset = 2
    bx, bw = x0 + inset, total_w - inset * 2
    if bw < 16 or wall_h < 16:
        return

    # 1. Outer armored hull with 2px chamfered upper corners
    _draw_rect(surf, bx + 2, y_top, bw - 4, 2, c_mid)
    _draw_rect(surf, bx, y_top + 2, bw, wall_h - 2, c_sh)

    # Outer contour rim (chamfered top-left and top-right corners)
    _draw_rect(surf, bx + 2, y_top, bw - 4, 1, c_ct)
    _set_px(surf, bx + 1, y_top + 1, c_ct)
    _set_px(surf, bx + bw - 2, y_top + 1, c_ct)
    _draw_rect(surf, bx, y_top + 2, 1, wall_h - 2, c_ct)
    _draw_rect(surf, bx + bw - 1, y_top + 2, 1, wall_h - 2, c_ct)

    # Beveled structural steel girder frame (3px wide)
    _draw_rect(surf, bx + 2, y_top + 1, bw - 4, 1, c_hi)
    _draw_rect(surf, bx + 1, y_top + 2, bw - 2, 2, c_lt)
    _draw_rect(surf, bx + 1, y_top + 4, bw - 2, 1, c_mt)
    _draw_rect(surf, bx + 1, y_top + 2, 2, wall_h - 4, c_mid)
    _draw_rect(surf, bx + 1, y_top + 2, 1, wall_h - 4, c_lt)
    _draw_rect(surf, bx + bw - 3, y_top + 2, 2, wall_h - 4, c_mt)
    # Heavy lower kickplate sill
    _draw_rect(surf, bx + 1, y_base - 4, bw - 2, 4, c_sh)
    _draw_rect(surf, bx + 1, y_base - 4, bw - 2, 1, c_mid)
    _draw_rect(surf, bx + 1, y_base - 1, bw - 2, 1, c_ct)

    # Muted weathered ochre diagonal hazard dashes along kickplate
    for hx in range(bx + 4, bx + bw - 6, 6):
        _draw_rect(surf, hx, y_base - 3, 2, 1, c_am)
        _draw_rect(surf, hx + 1, y_base - 2, 2, 1, c_ad)

    # 2. Recessed interior panel: either 3D blast louvers OR split twin armor doors
    lx, ly = bx + 5, y_top + 6
    lw, lh = bw - 10, wall_h - 11
    if lw >= 8 and lh >= 8:
        # Deeply recessed panel cavity with inner top & left cast shadow
        _draw_rect(surf, lx - 1, ly - 1, lw + 2, lh + 2, c_ct)
        _draw_rect(surf, lx, ly, lw, lh, c_rd)

        is_split_door = (seed & 1) == 0 and lw >= 18
        if is_split_door:
            # Twin riveted industrial blast-door panels with center locking seam
            mid_x = lx + lw // 2
            panel_w = (lw - 3) // 2
            for px0 in (lx + 1, mid_x + 1):
                pw = min(panel_w, (lx + lw - 1) - px0)
                if pw < 5:
                    continue
                _draw_rect(surf, px0, ly + 1, pw, lh - 2, c_sh)
                _draw_rect(surf, px0, ly + 1, pw, 1, c_mid)
                _draw_rect(surf, px0, ly + 1, 1, lh - 2, c_mid)
                _draw_rect(surf, px0 + pw - 1, ly + 1, 1, lh - 2, c_mt)
                _draw_rect(surf, px0, ly + lh - 2, pw, 1, c_mt)
                # Embossed inner ribs
                if lh >= 12 and pw >= 7:
                    _draw_rect(surf, px0 + 2, ly + 3, pw - 4, 2, c_rec)
                    _draw_rect(surf, px0 + 2, ly + 5, pw - 4, 1, c_mid)
                    _draw_rect(surf, px0 + 2, ly + lh - 5, pw - 4, 2, c_rec)
                    _draw_rect(surf, px0 + 2, ly + lh - 3, pw - 4, 1, c_mid)
                # Rivet dots
                _set_px(surf, px0 + 1, ly + 2, c_al)
                _set_px(surf, px0 + pw - 2, ly + 2, c_am)
                _set_px(surf, px0 + 1, ly + lh - 3, c_am)
            # Center locking seam & latch block
            _draw_rect(surf, mid_x, ly, 1, lh, c_rd)
            latch_y = ly + lh // 2 - 2
            _draw_rect(surf, mid_x - 2, latch_y, 5, 4, c_mid)
            _draw_rect(surf, mid_x - 2, latch_y, 5, 1, c_lt)
            _draw_rect(surf, mid_x - 2, latch_y + 3, 5, 1, c_ct)
            _set_px(surf, mid_x, latch_y + 1, c_hi)
        else:
            # 3D recessed blast louver slats (sunlit lip -> rust face -> deep cavity shadow)
            for sy in range(ly + 1, ly + lh - 2, 4):
                _draw_rect(surf, lx + 1, sy, lw - 2, 1, c_lt)
                _draw_rect(surf, lx + 1, sy + 1, lw - 2, 1, c_mid)
                _draw_rect(surf, lx + 1, sy + 2, lw - 2, 1, c_mt)
                _draw_rect(surf, lx + 1, sy + 3, lw - 2, 1, c_rd)
                # Rust streak dripping on occasional slat
                if ((seed + sy) & 0x7) == 0:
                    rx = lx + 2 + ((seed + sy * 5) % max(1, lw - 4))
                    _set_px(surf, rx, sy + 1, c_ad)
            # Vertical central louver stiffener bar
            if lw >= 18:
                vx = lx + lw // 2
                _draw_rect(surf, vx - 1, ly, 2, lh, c_sh)
                _draw_rect(surf, vx - 1, ly, 1, lh, c_mid)

    # 3. Bolted corner gusset plates & specular copper rivets
    for rx in (bx + 2, bx + bw - 3):
        for ry in (y_top + 3, y_base - 5):
            _set_px(surf, rx, ry, c_hi if rx < bx + bw // 2 else c_al)

    # 4. Small exterior junction box / conduit + muted dormant indicator pixel
    if bw >= 26 and wall_h >= 20:
        jx = bx + bw - 5
        jy = y_top + 6
        _draw_rect(surf, jx, jy, 4, 6, c_mt)
        _draw_rect(surf, jx, jy, 3, 1, c_lt)
        # Subtle dormant cyan-slate telemetry dot (muted so it never mimics collectibles)
        _set_px(surf, jx + 1, jy + 2, (108, 162, 166, a) if (seed & 2) else c_al)
        _draw_rect(surf, jx + 1, jy + 6, 2, max(0, (y_base - 4) - (jy + 6)), c_ad)
        _draw_rect(surf, jx + 1, jy + 6, 1, max(0, (y_base - 4) - (jy + 6)), c_am)

    # 5. Martian regolith dust drifted along the bottom rail
    _draw_sand_drift(surf, bx - 1, y_base, bw + 2, 4, pal, seed ^ 0x41, peak_side=-1 if (seed & 4) else 1)


def _build_ruin_profile(
    seg_x: int,
    seg_w: int,
    ty_floor: int,
    col_heights: List[int],
    kind: str,
    ts: int,
    world: str,
    course_h: int,
) -> Tuple[List[int], int]:
    """Compute a coherent, course-aligned silhouette height array (per 2px step)
    with biome-distinct rooflines and zero skinny 2px needle spikes."""
    step_w = 2
    total_w = seg_w * ts
    cols = total_w // step_w
    seed = _tile_hash(seg_x, ty_floor, 233)
    min_h_tiles = min(col_heights)

    heights: List[int] = [10] * cols
    if kind == "arch":
        # Biome-distinct monumental archway crown silhouettes
        peak = min(min_h_tiles * ts - 2, 36 if min_h_tiles >= 3 else 30)
        mid_f = (cols - 1) * 0.5
        for idx in range(cols):
            tile_idx = min(seg_w - 1, (idx * step_w) // ts)
            max_px = col_heights[tile_idx] * ts - 2
            edge_d = min(idx, cols - 1 - idx)
            dist_c = abs(idx - mid_f) / max(1.0, mid_f)  # 0 at center -> 1 at edges
            if world == "lagoon":
                # Classical Greek/Atlantean triangular pediment (gently crumbled on one flank)
                gable = round((1.0 - dist_c) * 7.0)
                h = (peak - 6) + gable
                if edge_d == 0:
                    h -= 3
                elif (seed & 1) == 0 and idx >= cols - 3:
                    h -= 4  # ancient broken pediment corner
            elif world == "deep":
                # Stepped pointed drowned-cathedral shrine gable
                if dist_c < 0.22:
                    h = peak + 2
                elif dist_c < 0.48:
                    h = peak - 2
                elif dist_c < 0.78:
                    h = peak - 6
                else:
                    h = peak - 10
            elif world == "desert":
                # Egyptian/Mesopotamian pylon gateway: bold flat cavetto crown, gently stepped shoulders
                if edge_d == 0:
                    h = peak - 5
                elif edge_d == 1:
                    h = peak - 2
                else:
                    h = peak
            elif world == "mars":
                # Chamfered armored bunker portal (45-deg armored roof shoulders)
                if edge_d == 0:
                    h = peak - 6
                elif edge_d == 1:
                    h = peak - 4
                elif edge_d == 2:
                    h = peak - 2
                else:
                    h = peak
            elif world == "sky":
                # Sky temple sanctuary with overhanging stepped eaves & proud central crown
                if edge_d == 0:
                    h = peak - 5
                elif edge_d <= 2:
                    h = peak - 3
                elif dist_c < 0.45:
                    h = peak + 1
                else:
                    h = peak - 1
            else:
                # Cave vaulted subterranean bastion: sturdy stepped stone shoulders
                if edge_d == 0:
                    h = peak - course_h
                elif edge_d == 1:
                    h = peak - (course_h // 2)
                else:
                    h = peak
            heights[idx] = max(12, min(max_px, h))
        return heights, step_w

    # Ruin wall: pick one of 3 coherent architectural silhouettes
    mode = seed % 3  # 0: left bastion stepping down, 1: right bastion, 2: broken crenellated rampart
    max_avail = max(col_heights) * ts - 2
    tall_h = min(max_avail, max(20, min(34, (min_h_tiles * ts) - 2)))

    if mode == 2 and total_w >= 32:
        # Chunky architectural battlements (wide 8px merlons, never skinny spikes or lone corner nubs)
        merlon_cols = 4  # 8px wide solid merlons
        gap_cols = 3  # 6px wide embrasures
        period = merlon_cols + gap_cols
        n_slots = (cols + period - 1) // period
        # At most one occasional crumbled merlon so the battlement silhouette always reads clearly
        crumbled_slot = -1
        if n_slots >= 3 and ((seed >> 4) & 0x3) == 0:
            crumbled_slot = 1 + ((seed >> 6) % max(1, n_slots - 1))
        for idx in range(cols):
            tile_idx = min(seg_w - 1, (idx * step_w) // ts)
            max_px = col_heights[tile_idx] * ts - 2
            slot = idx // period
            phase = idx % period
            if phase < merlon_cols and slot != crumbled_slot:
                if world == "desert":
                    # Chunky stepped desert merlon: center 4px full height, 2px shoulders stepped -2px
                    h = tall_h if phase in (1, 2) else tall_h - 2
                else:
                    h = tall_h
            else:
                h = tall_h - course_h
            heights[idx] = max(10, min(max_px, h))
    else:
        # Coherent stepped ruin slope (intact end stepping down in stone-course terraces)
        left_tall = mode == 0
        span_cursor = 0
        terrace_idx = 0
        while span_cursor < cols:
            th = _tile_hash(seg_x * 7 + terrace_idx, ty_floor, 239)
            span_cols = 3 + (th % 4)  # 6..12 px wide masonry terrace
            # Avoid leaving a skinny 1-2 col sliver at the far end
            if cols - (span_cursor + span_cols) < 3:
                span_cols = cols - span_cursor
            frac = (span_cursor + span_cols * 0.5) / max(1, cols)
            slope_t = (1.0 - frac) if left_tall else frac
            raw_h = 10 + slope_t * (tall_h - 10)
            jitter = ((th >> 4) % 3 - 1) * (course_h // 2)
            q_h = int(round((raw_h + jitter) / course_h)) * course_h
            for i in range(span_cursor, min(cols, span_cursor + span_cols)):
                tile_idx = min(seg_w - 1, (i * step_w) // ts)
                max_px = col_heights[tile_idx] * ts - 2
                heights[i] = max(10, min(max_px, q_h))
            span_cursor += span_cols
            terrace_idx += 1

    # Smoothing pass: eliminate any 1-column (2px) spike or notch so every stone top is >= 4px wide
    for i in range(1, cols - 1):
        if heights[i] > heights[i - 1] and heights[i] > heights[i + 1]:
            heights[i] = max(heights[i - 1], heights[i + 1])
        elif heights[i] < heights[i - 1] and heights[i] < heights[i + 1]:
            heights[i] = min(heights[i - 1], heights[i + 1])
    if cols >= 3:
        if heights[0] > heights[1]:
            heights[0] = heights[1]
        if heights[-1] > heights[-2]:
            heights[-1] = heights[-2]

    return heights, step_w


def _draw_arch_opening(
    surf: pygame.Surface,
    x0: int,
    total_w: int,
    y_base: int,
    heights_px: List[int],
    step_w: int,
    world: str,
    pal: _ArchPalette,
    seed: int,
) -> None:
    """Carve a biome-bespoke recessed archway with radial voussoirs, keystone,
    3D shadowed inner jamb reveal, graded chamber interior and biome accents."""
    arch_w = min(total_w - 18, 22)
    if arch_w < 12:
        return
    cols = len(heights_px)
    mid_slice = heights_px[max(0, cols // 4) : min(cols, (cols * 3) // 4)]
    min_center_h = min(mid_slice) if mid_slice else min(heights_px)
    arch_h = min(min_center_h - 8, 24)
    if arch_h < 12:
        return

    a = pal.alpha
    c_ct = _rgba(pal.contour, a)
    c_rd = _rgba(pal.recess_deep, a)
    c_rec = _rgba(pal.recess, a)
    c_mt = _rgba(pal.mortar, a)
    c_sh = _rgba(pal.shadow, a)
    c_mid = _rgba(pal.mid, a)
    c_lt = _rgba(pal.light, a)
    c_hi = _rgba(pal.highlight, a)
    c_ad = _rgba(pal.accent_dark, a)
    c_am = _rgba(pal.accent, a)
    c_al = _rgba(pal.accent_light, a)

    arch_half = arch_w // 2
    arch_cx = x0 + total_w // 2
    arch_top = y_base - arch_h

    # Precompute inner half-width per scanline based on biome arch geometry
    # - mars: chamfered octagonal industrial portal (45-deg beveled steel top corners)
    # - desert / deep: gracefully pointed lancet / ogee crown
    # - sky / lagoon / cave: classic semicircular stone vault
    spans: Dict[int, int] = {}
    if world == "mars":
        chamfer = max(4, arch_half // 2)
        for py in range(arch_top, y_base):
            dy = py - arch_top
            if dy < chamfer:
                spans[py] = max(2, arch_half - (chamfer - dy))
            else:
                spans[py] = arch_half
    elif world in ("desert", "deep"):
        # Pointed gothic / desert palace arch using offset two-center circular arcs
        curve_h = min(arch_h - 4, arch_half + 3)
        spring_y = arch_top + curve_h
        offset = max(2, arch_half // 3)
        rad = arch_half + offset
        for py in range(arch_top, y_base):
            if py < spring_y:
                dy = spring_y - py
                # Normalize vertically if curve_h != arch_half
                dy_s = dy * (arch_half / max(1.0, float(curve_h)))
                dx = math.sqrt(max(0.0, rad * rad - dy_s * dy_s)) - offset
                spans[py] = max(0, int(round(dx)))
            else:
                spans[py] = arch_half
    else:
        spring_y = arch_top + arch_half
        for py in range(arch_top, y_base):
            if py < spring_y:
                dy = spring_y - py
                spans[py] = int(round(math.sqrt(max(0.0, arch_half * arch_half - dy * dy))))
            else:
                spans[py] = arch_half

    # 1. Carve recessed chamber interior with realistic depth shading & inner jamb thickness
    for py in range(arch_top, y_base):
        span = spans.get(py, 0)
        if span <= 0:
            continue
        depth_t = (py - arch_top) / max(1, arch_h)
        # Crown interior is darkest (cast shadow from arch soffit), softening lower down
        interior_col = c_rd if depth_t < 0.36 else c_rec
        _draw_rect(surf, arch_cx - span, py, span * 2 + 1, 1, interior_col)

        # Subtle broken faint inner recessed stone ticks inside alcove (no Venetian-blind bars)
        if depth_t >= 0.45 and ((py - y_base) % 6 == 0) and span >= 5:
            ih = _tile_hash(seed + py, y_base, 367)
            seg_len = min(span - 2, 4 + (ih % 4))
            seg_off = -span + 3 + ((ih >> 4) % max(1, span * 2 - seg_len - 5))
            _draw_rect(surf, arch_cx + seg_off, py, seg_len, 1, c_rd)
            if py + 2 < y_base:
                _set_px(surf, arch_cx + seg_off + seg_len // 2, py + 1, c_rd)
        if world == "mars" and span >= 5 and depth_t >= 0.25:
            # Receding inner steel tunnel rib silhouettes
            _set_px(surf, arch_cx - span + 3, py, c_mt)
            _set_px(surf, arch_cx + span - 3, py, c_rd)
        elif world == "cave" and span >= 5 and depth_t >= 0.35:
            # Subtle inner vaulted crypt rib
            _set_px(surf, arch_cx - span + 3, py, c_mt)
            _set_px(surf, arch_cx + span - 3, py, c_rd)

        # 3D inner jamb reveal (2px shadowed wall thickness on the right inner cheek,
        # lit slightly less than outer face, and 1px deep shadow along left cheek!)
        if span >= 3:
            _set_px(surf, arch_cx - span, py, c_rd)
            _set_px(surf, arch_cx + span, py, c_mt)
            if span >= 5 and depth_t >= 0.25:
                _set_px(surf, arch_cx + span - 1, py, c_sh if depth_t > 0.55 else c_mt)

    # Worn stone threshold slab at bottom of doorway
    base_span = spans.get(y_base - 1, arch_half)
    _draw_rect(surf, arch_cx - base_span - 1, y_base - 2, base_span * 2 + 3, 2, c_sh)
    _draw_rect(surf, arch_cx - base_span, y_base - 2, base_span * 2 + 1, 1, c_mid)

    # 2. Radial voussoir stone ring (or bolted octagonal steel arch ring on Mars!)
    ring_thick = 3
    for py in range(arch_top - ring_thick, y_base):
        span = spans.get(py, -1)
        if py < arch_top:
            # Crown top ring above apex
            top_w = max(2, 4 - (arch_top - py))
            for dx in range(-top_w, top_w + 1):
                px = arch_cx + dx
                if py == arch_top - ring_thick:
                    _set_px(surf, px, py, c_ct)
                else:
                    _set_px(surf, px, py, c_hi if dx <= 0 else c_lt)
            continue
        if span <= 0:
            continue

        # Left and right voussoir blocks flanking the opening
        is_joint = (py - arch_top) % 4 == 0
        for side in (-1, 1):
            for t in range(1, ring_thick + 1):
                vx = arch_cx + side * (span + t)
                if t == 1:
                    # Inner arch rim edge
                    col = c_hi if (side == -1 and py < arch_top + arch_half) else (c_ct if side == -1 else c_lt)
                    if world == "mars":
                        col = c_lt if side == -1 else c_ct
                elif t == ring_thick:
                    # Outer voussoir seam separating ring from wall masonry
                    col = c_mt
                else:
                    # Voussoir stone body (alternating subtle shades + radial mortar joints)
                    if is_joint:
                        col = c_mt
                    elif world == "mars":
                        col = c_am if side == -1 else c_ad
                    else:
                        col = c_lt if side == -1 else c_mid
                _set_px(surf, vx, py, col)

        # Mars octagonal portal bolts along chamfered frame
        if world == "mars" and py in (arch_top + 1, arch_top + 5, y_base - 6):
            _set_px(surf, arch_cx - span - 2, py, c_hi)
            _set_px(surf, arch_cx + span + 2, py, c_al)

    # 3. Proud carved keystone at arch crown (or overhead riveted header beam on Mars)
    if world == "mars":
        hdr_w = arch_w + 6
        hdr_x = arch_cx - hdr_w // 2
        _draw_rect(surf, hdr_x, arch_top - 4, hdr_w, 3, c_mid)
        _draw_rect(surf, hdr_x, arch_top - 4, hdr_w, 1, c_hi)
        _draw_rect(surf, hdr_x, arch_top - 1, hdr_w, 1, c_ct)
        _set_px(surf, hdr_x + 1, arch_top - 3, c_hi)
        _set_px(surf, hdr_x + hdr_w - 2, arch_top - 3, c_al)
    else:
        # Tapered trapezoidal keystone standing proud above the crown
        _draw_rect(surf, arch_cx - 2, arch_top - 4, 5, 4, c_mid)
        _draw_rect(surf, arch_cx - 2, arch_top - 4, 5, 1, c_hi)
        _draw_rect(surf, arch_cx - 2, arch_top - 3, 2, 2, c_lt)
        _draw_rect(surf, arch_cx + 1, arch_top - 3, 2, 3, c_sh)
        _draw_rect(surf, arch_cx - 1, arch_top - 1, 3, 1, c_mt)
        _draw_rect(surf, arch_cx - 3, arch_top - 4, 1, 3, c_mt)
        _draw_rect(surf, arch_cx + 3, arch_top - 4, 1, 3, c_mt)
        if world == "deep":
            # Tiny glowing abyssal glyph dot nestled in the keystone
            _draw_bio_speck(surf, arch_cx, arch_top - 2, pal, bright=True)
        elif world == "desert":
            # Sun-carved ochre crest inset on keystone
            _set_px(surf, arch_cx, arch_top - 2, c_al)

    # 4. Biome-specific arch flourishes
    if world == "desert":
        # Pale windblown sand drifted into the bottom corners of the doorway
        _draw_sand_drift(surf, arch_cx - base_span - 2, y_base, 8, 3, pal, seed ^ 0x11, peak_side=-1)
        _draw_sand_drift(surf, arch_cx + base_span - 5, y_base, 8, 3, pal, seed ^ 0x22, peak_side=1)
    elif world == "lagoon":
        # Sea-moss draping down over the arch crown + coral/barnacle clusters on damp jambs
        _draw_moss_drape(surf, arch_cx - 3, arch_top - 3, 6, 4, pal, seed ^ 0x33)
        _set_px(surf, arch_cx - base_span - 2, y_base - 3, c_am)
        _set_px(surf, arch_cx - base_span - 1, y_base - 2, c_al)
        _set_px(surf, arch_cx + base_span + 2, y_base - 4, c_am)
        _set_px(surf, arch_cx + base_span + 1, y_base - 3, c_ad)
    elif pal.foliage is not None and (seed & 1) == 0:
        # Sky / Deep / Cave: subtle hanging moss/ivy from arch crown
        _draw_moss_drape(surf, arch_cx - 2, arch_top - 3, 5, 3, pal, seed ^ 0x44)


def _draw_desert_obelisk(
    surf: pygame.Surface,
    x0: int,
    total_w: int,
    y_base: int,
    max_h: int,
    seg_x: int,
    ty_floor: int,
    pal: _ArchPalette,
) -> None:
    """Weathered desert sandstone obelisk & stepped low ruin plinth half-buried in sand."""
    a = pal.alpha
    c_ct = _rgba(pal.contour, a)
    c_mt = _rgba(pal.mortar, a)
    c_sh = _rgba(pal.shadow, a)
    c_mid = _rgba(pal.mid, a)
    c_lt = _rgba(pal.light, a)
    c_hi = _rgba(pal.highlight, a)
    c_ad = _rgba(pal.accent_dark, a)
    c_am = _rgba(pal.accent, a)
    c_al = _rgba(pal.accent_light, a)

    seed = _tile_hash(seg_x, ty_floor, 373)
    ob_h = min(max_h, 40)
    cx = x0 + total_w // 2

    # Flanking ruined sandstone courtyard wall behind pedestal (grounds the monument)
    wing_h = 13
    wx0, ww = x0 + 2, total_w - 4
    _draw_rect(surf, wx0, y_base - wing_h, ww, wing_h, c_mt)
    for bx in range(wx0 + 1, wx0 + ww - 5, 9):
        bw = min(8, (wx0 + ww - 1) - bx)
        _draw_beveled_stone(surf, bx, y_base - wing_h + 1, bw, 5, pal, seed + bx, dark_bias=1, strata=True)
        _draw_beveled_stone(surf, bx, y_base - 6, bw, 5, pal, seed + bx + 5, dark_bias=2, strata=True)
    _draw_rect(surf, wx0, y_base - wing_h, ww, 1, c_ct)
    _draw_rect(surf, wx0 + 1, y_base - wing_h + 1, ww - 2, 1, c_lt)
    _draw_rect(surf, wx0, y_base - wing_h, 1, wing_h, c_ct)
    _draw_rect(surf, wx0 + ww - 1, y_base - wing_h, 1, wing_h, c_ct)

    # Stepped temple pedestal base (20px wide, 9px tall)
    ped_w = min(total_w - 8, 20)
    ped_x = cx - ped_w // 2
    _draw_rect(surf, ped_x, y_base - 5, ped_w, 5, c_mid)
    _draw_rect(surf, ped_x, y_base - 5, ped_w, 1, c_lt)
    _set_px(surf, ped_x + 1, y_base - 5, c_hi)
    _draw_rect(surf, ped_x, y_base - 2, ped_w, 2, c_sh)
    _draw_rect(surf, ped_x, y_base - 5, 1, 5, c_ct)
    _draw_rect(surf, ped_x + ped_w - 1, y_base - 5, 1, 5, c_ct)
    # Upper pedestal step
    _draw_rect(surf, ped_x + 2, y_base - 9, ped_w - 4, 4, c_mid)
    _draw_rect(surf, ped_x + 2, y_base - 9, ped_w - 4, 1, c_hi)
    _draw_rect(surf, ped_x + 3, y_base - 8, (ped_w - 6) // 2, 3, c_lt)
    _draw_rect(surf, ped_x + 2, y_base - 9, 1, 4, c_ct)
    _draw_rect(surf, ped_x + ped_w - 3, y_base - 9, 1, 4, c_ct)

    # 3D two-facet tapering obelisk shaft (sunlit left face + shaded right face)
    shaft_bot = y_base - 9
    y_top = y_base - ob_h
    pyr_h = 7
    shaft_top = y_top + pyr_h
    shaft_h = max(8, shaft_bot - shaft_top)
    for dy in range(shaft_h):
        t = dy / max(1, shaft_h - 1)  # 0 at top -> 1 at bottom
        half_w = 4 if t < 0.35 else (5 if t < 0.72 else 6)
        py = shaft_top + dy
        # Left sunlit facet vs right shaded facet meeting at central ridge cx
        _draw_rect(surf, cx - half_w + 1, py, half_w - 1, 1, c_lt)
        _set_px(surf, cx - half_w + 1, py, c_hi if (dy % 4 != 0) else c_lt)
        _set_px(surf, cx, py, c_hi if (dy % 3 != 0) else c_mid)
        _draw_rect(surf, cx + 1, py, half_w - 1, 1, c_mid if half_w <= 4 else c_sh)
        if half_w >= 5:
            _set_px(surf, cx + 1, py, c_mid)
        _set_px(surf, cx - half_w, py, c_ct)
        _set_px(surf, cx + half_w, py, c_ct)
        # Carved hieroglyph cartouche dots on lit face
        if 2 <= dy <= shaft_h - 3 and dy % 3 == 1:
            _set_px(surf, cx - 2, py, c_mt)
            _set_px(surf, cx + 2, py, c_mt)
        # Occasional horizontal weathered stone fissure
        if dy > 4 and dy % 11 == 0:
            _draw_rect(surf, cx - half_w + 1, py, half_w * 2 - 1, 1, c_mt)

    # Sun-bleached / gilded pyramidion pointed cap (bright left facet, deep ochre right facet)
    for k in range(pyr_h):
        pw = max(0, (k * 4) // max(1, pyr_h - 1))
        py = y_top + k
        for dx in range(-pw, pw + 1):
            if abs(dx) == pw:
                col = c_ct
            elif dx < 0:
                col = c_hi if k <= 3 else c_al
            elif dx == 0:
                col = c_hi if k <= 2 else c_lt
            else:
                col = c_ad if k > 1 else c_am
            _set_px(surf, cx + dx, py, col)
    _set_px(surf, cx, y_top - 1, c_ct)

    # Windblown pale sand drift banking across the base
    _draw_sand_drift(surf, x0, y_base, total_w, 5, pal, seed ^ 0x29, peak_side=-1 if (seed & 2) else 1)


def _draw_lagoon_colonnade(
    surf: pygame.Surface,
    x0: int,
    total_w: int,
    y_base: int,
    max_h: int,
    seg_x: int,
    ty_floor: int,
    pal: _ArchPalette,
) -> None:
    """Sunken Atlantean broken colonnade: twin fractured fluted marble stubs
    linked by a low mossy limestone balustrade with coral/barnacle accents."""
    a = pal.alpha
    c_ct = _rgba(pal.contour, a)
    c_mt = _rgba(pal.mortar, a)
    c_sh = _rgba(pal.shadow, a)
    c_mid = _rgba(pal.mid, a)
    c_lt = _rgba(pal.light, a)
    c_hi = _rgba(pal.highlight, a)
    c_bnc = _rgba(pal.bounce, a)
    c_am = _rgba(pal.accent, a)
    c_al = _rgba(pal.accent_light, a)

    seed = _tile_hash(seg_x, ty_floor, 379)
    # 1. Low weathered limestone balustrade plinth spanning between column stubs
    bal_h = 11
    bx, bw = x0 + 2, total_w - 4
    _draw_rect(surf, bx, y_base - bal_h, bw, bal_h, c_mt)
    # Molded top coping rail
    _draw_rect(surf, bx, y_base - bal_h, bw, 1, c_ct)
    _draw_rect(surf, bx + 1, y_base - bal_h + 1, bw - 2, 1, c_hi)
    _draw_rect(surf, bx + 1, y_base - bal_h + 2, bw - 2, 1, c_lt)
    _draw_rect(surf, bx + 1, y_base - bal_h + 3, bw - 2, 1, c_mt)
    # Recessed decorative balustrade posts & stone panels
    cur_x = bx + 2
    while cur_x < bx + bw - 5:
        _draw_beveled_stone(surf, cur_x, y_base - bal_h + 4, 6, bal_h - 6, pal, seed + cur_x, dark_bias=1, pitted=True)
        cur_x += 7
    _draw_rect(surf, bx, y_base - bal_h, 1, bal_h, c_ct)
    _draw_rect(surf, bx + bw - 1, y_base - bal_h, 1, bal_h, c_ct)

    # 2. Twin broken fluted marble column stubs rising from balustrade ends (asymmetric heights!)
    h_l = min(max_h, 24 + (seed % 10))
    h_r = min(max_h, 18 + ((seed >> 4) % 10))
    if (seed & 1) == 0:
        h_l, h_r = h_r, h_l
    col_w = 10
    col_xs = (x0 + 4, x0 + total_w - 4 - col_w)
    for ci, (cx0, ch) in enumerate(zip(col_xs, (h_l, h_r))):
        top_y = y_base - ch
        # Fluted shaft with aqua bounce light
        _draw_rect(surf, cx0, top_y + 3, col_w, ch - 6, c_mid)
        _draw_rect(surf, cx0, top_y + 3, 1, ch - 6, c_ct)
        _draw_rect(surf, cx0 + col_w - 1, top_y + 3, 1, ch - 6, c_ct)
        _draw_rect(surf, cx0 + 1, top_y + 3, 2, ch - 6, c_lt)
        _draw_rect(surf, cx0 + 2, top_y + 3, 1, ch - 6, c_hi)
        _draw_rect(surf, cx0 + col_w - 3, top_y + 3, 1, ch - 6, c_sh)
        _draw_rect(surf, cx0 + col_w - 2, top_y + 3, 1, ch - 6, c_bnc)
        for fx in range(cx0 + 4, cx0 + col_w - 3, 2):
            _draw_rect(surf, fx, top_y + 3, 1, ch - 6, c_sh)
        # Fractured diagonal broken marble top
        for step_i in range(col_w // 2):
            slant = step_i if (ci == 0) else (col_w // 2 - 1 - step_i)
            fy = top_y + slant
            _draw_rect(surf, cx0 + step_i * 2, fy, 2, max(1, (top_y + 4) - fy), c_lt if step_i < 2 else c_mid)
            _draw_rect(surf, cx0 + step_i * 2, fy, 2, 1, c_ct)
            _set_px(surf, cx0 + step_i * 2, fy + 1, c_hi if step_i < 2 else c_lt)
        # Stepped column pedestal
        _draw_rect(surf, cx0 - 1, y_base - 4, col_w + 2, 4, c_mid)
        _draw_rect(surf, cx0 - 1, y_base - 4, col_w + 2, 1, c_lt)
        _draw_rect(surf, cx0 - 1, y_base - 4, 1, 4, c_ct)
        _draw_rect(surf, cx0 + col_w, y_base - 4, 1, 4, c_ct)
        # Draping sea-moss from broken top
        _draw_moss_drape(surf, cx0 + 2, top_y + 2, 4, 4, pal, seed + ci * 17)

    # Coral flecks & sea-worn cobbles at footing
    _set_px(surf, x0 + total_w // 2, y_base - bal_h + 1, c_am)
    _set_px(surf, x0 + total_w // 2 + 1, y_base - bal_h + 2, c_al)
    _draw_moss_drape(surf, x0 + total_w // 2 - 4, y_base - bal_h + 1, 5, 3, pal, seed ^ 0x55)
    _draw_rubble_cluster(surf, x0, y_base, total_w, pal, seed)


def _draw_deep_stele(
    surf: pygame.Surface,
    x0: int,
    total_w: int,
    y_base: int,
    max_h: int,
    seg_x: int,
    ty_floor: int,
    pal: _ArchPalette,
) -> None:
    """Drowned abyssal runestone stele with carved recessed wave/trident tablet,
    soft bioluminescent rune glyphs, and flanking corroded stone plinths."""
    a = pal.alpha
    c_ct = _rgba(pal.contour, a)
    c_rd = _rgba(pal.recess_deep, a)
    c_mt = _rgba(pal.mortar, a)
    c_sh = _rgba(pal.shadow, a)
    c_mid = _rgba(pal.mid, a)
    c_lt = _rgba(pal.light, a)
    c_hi = _rgba(pal.highlight, a)

    seed = _tile_hash(seg_x, ty_floor, 383)
    cx = x0 + total_w // 2
    st_w = min(total_w - 10, 22)
    st_h = min(max_h, 36)
    sx0 = cx - st_w // 2
    y_top = y_base - st_h

    # Flanking low drowned masonry wings
    wing_h = 12
    _draw_rect(surf, x0 + 2, y_base - wing_h, total_w - 4, wing_h, c_mt)
    for wx in range(x0 + 3, x0 + total_w - 8, 8):
        _draw_beveled_stone(surf, wx, y_base - wing_h + 1, 7, 5, pal, seed + wx, dark_bias=1, pitted=True)
        _draw_beveled_stone(surf, wx, y_base - 5, 7, 4, pal, seed + wx + 3, dark_bias=2, pitted=True)
    _draw_rect(surf, x0 + 2, y_base - wing_h, total_w - 4, 1, c_ct)
    _draw_rect(surf, x0 + 2, y_base - wing_h, 1, wing_h, c_ct)
    _draw_rect(surf, x0 + total_w - 3, y_base - wing_h, 1, wing_h, c_ct)

    # Central stepped pointed abyssal monolith stele
    for py in range(y_top, y_base):
        dy = py - y_top
        inset = max(0, 4 - dy)  # pointed crown over top 4px
        lx = sx0 + inset
        rw = st_w - inset * 2
        if rw < 3:
            continue
        _draw_rect(surf, lx, py, rw, 1, c_mid)
        _set_px(surf, lx, py, c_ct)
        _set_px(surf, lx + rw - 1, py, c_ct)
        _draw_rect(surf, lx + 1, py, 2, 1, c_lt if dy > 2 else c_hi)
        _draw_rect(surf, lx + rw - 3, py, 2, 1, c_sh)
        if dy == 0:
            _draw_rect(surf, lx, py, rw, 1, c_ct)
    # Recessed carved rune tablet panel in center of stele
    tab_w = st_w - 8
    tab_h = st_h - 14
    if tab_w >= 8 and tab_h >= 10:
        tx = cx - tab_w // 2
        ty = y_top + 7
        _draw_rect(surf, tx - 1, ty - 1, tab_w + 2, tab_h + 2, c_mt)
        _draw_rect(surf, tx, ty, tab_w, tab_h, c_rd)
        _draw_rect(surf, tx, ty + tab_h, tab_w, 1, c_lt)
        # Carved vertical trident/wave relief + 2-3 soft bioluminescent rune dots
        _draw_rect(surf, cx, ty + 2, 1, tab_h - 4, c_sh)
        _draw_rect(surf, cx - 2, ty + 3, 5, 1, c_sh)
        _draw_rect(surf, cx - 2, ty + 2, 1, 3, c_sh)
        _draw_rect(surf, cx + 2, ty + 2, 1, 3, c_sh)
        _draw_bio_speck(surf, cx, ty + 3, pal, bright=True)
        if tab_h >= 14:
            _draw_bio_speck(surf, cx, ty + tab_h - 5, pal, bright=False)
    # Dark abyssal moss & base rubble
    _draw_moss_drape(surf, sx0 + 2, y_top + 4, 5, 4, pal, seed)
    _draw_rubble_cluster(surf, x0, y_base, total_w, pal, seed)


def _draw_cave_crypt_niche(
    surf: pygame.Surface,
    x0: int,
    total_w: int,
    y_base: int,
    heights_px: List[int],
    step_w: int,
    pal: _ArchPalette,
    seed: int,
) -> None:
    """Overlay a recessed subterranean iron-grate crypt alcove onto an intact
    cave fortress wall face."""
    cols = len(heights_px)
    best_ci = max(range(3, max(4, cols - 3)), key=lambda i: heights_px[i])
    if heights_px[best_ci] < 22:
        return
    a = pal.alpha
    c_ct = _rgba(pal.contour, a)
    c_rd = _rgba(pal.recess_deep, a)
    c_mt = _rgba(pal.mortar, a)
    c_lt = _rgba(pal.light, a)
    c_ad = _rgba(pal.accent_dark, a)
    c_am = _rgba(pal.accent, a)
    c_al = _rgba(pal.accent_light, a)

    nw, nh = 10, 12
    nx = x0 + best_ci * step_w - nw // 2
    nx = max(x0 + 5, min(x0 + total_w - nw - 5, nx))
    ny = y_base - heights_px[best_ci] + 6
    if ny + nh > y_base - 4:
        return

    # Carved chamfered stone frame around niche
    _draw_rect(surf, nx - 2, ny - 2, nw + 4, nh + 4, c_mt)
    _draw_rect(surf, nx - 1, ny - 2, nw + 2, 1, c_lt)
    _draw_rect(surf, nx - 2, ny - 1, 1, nh + 2, c_lt)
    _draw_rect(surf, nx - 1, ny + nh + 1, nw + 2, 1, c_ct)
    # Dark interior recess
    _draw_rect(surf, nx, ny, nw, nh, c_rd)
    # Forged vertical & horizontal iron portcullis bars
    for bx in range(nx + 2, nx + nw - 1, 3):
        _draw_rect(surf, bx, ny, 1, nh, c_ad)
        _set_px(surf, bx, ny + 2, c_am)
        _set_px(surf, bx, ny + nh - 3, c_am)
    _draw_rect(surf, nx, ny + nh // 2, nw, 1, c_am)
    _set_px(surf, nx + 2, ny + nh // 2, c_al)


def _draw_ruin_wall(
    surf: pygame.Surface,
    chunk_wx: int,
    chunk_wy: int,
    seg_x: int,
    seg_w: int,
    ty_floor: int,
    col_heights: List[int],
    kind: str,
    ts: int,
    pal: _ArchPalette,
    world: str = "sky",
) -> None:
    """Draw a handcrafted biome-aware ruin wall, archway, bulkhead or shrine torii."""
    x0 = seg_x * ts - chunk_wx
    total_w = seg_w * ts
    y_base = ty_floor * ts - chunk_wy + 1  # sunk 1px into platform top so never detached

    if kind == "torii":
        gate_h = min(min(col_heights) * ts - 1, 38)
        if gate_h >= 24 and total_w >= 38:
            _draw_torii(surf, x0, total_w, y_base, gate_h, seg_x, ty_floor, pal)
            return
        kind = "ruin_wall"

    if kind == "bulkhead":
        wall_h = min(min(col_heights) * ts - 1, 34)
        if wall_h >= 18 and total_w >= 26:
            _draw_bulkhead(surf, x0, total_w, y_base, wall_h, seg_x, ty_floor, pal)
            return
        kind = "ruin_wall"

    seg_seed = _tile_hash(seg_x, ty_floor, 251)
    min_avail_h = min(col_heights) * ts - 2
    # Biome-bespoke landmark sub-variants on ~35% of eligible ruin_wall segments
    if kind == "ruin_wall" and total_w >= 34 and min_avail_h >= 24 and (seg_seed % 3 == 0):
        if world == "desert":
            _draw_desert_obelisk(surf, x0, total_w, y_base, min_avail_h, seg_x, ty_floor, pal)
            return
        if world == "lagoon":
            _draw_lagoon_colonnade(surf, x0, total_w, y_base, min_avail_h, seg_x, ty_floor, pal)
            return
        if world == "deep":
            _draw_deep_stele(surf, x0, total_w, y_base, min_avail_h, seg_x, ty_floor, pal)
            return

    a = pal.alpha
    c_ct = _rgba(pal.contour, a)
    c_mt = _rgba(pal.mortar, a)
    c_sh = _rgba(pal.shadow, a)
    c_mid = _rgba(pal.mid, a)
    c_lt = _rgba(pal.light, a)
    c_hi = _rgba(pal.highlight, a)
    c_rd = _rgba(pal.recess_deep, a)
    c_ad = _rgba(pal.accent_dark, a)
    c_am = _rgba(pal.accent, a)
    c_al = _rgba(pal.accent_light, a)

    # Biome-matched stone course height
    course_h = 6 if world in ("cave", "deep") else 5
    heights_px, step_w = _build_ruin_profile(seg_x, seg_w, ty_floor, col_heights, kind, ts, world, course_h)
    cols = len(heights_px)
    max_wall_h = max(heights_px)

    def _col_top(px_x: int) -> int:
        ci = (px_x - x0) // step_w
        if 0 <= ci < cols:
            return y_base - heights_px[ci]
        return y_base

    # 1. Fill mortar backing across the exact broken wall silhouette
    for idx, col_h in enumerate(heights_px):
        cx0 = x0 + idx * step_w
        cy0 = y_base - col_h
        _draw_rect(surf, cx0, cy0, step_w, col_h, c_mt)

    # 2. Lay course-by-course variable-width handcrafted beveled ashlar blocks
    is_strata = world in ("desert", "lagoon")
    is_pitted = world in ("lagoon", "deep")
    row_idx = 0
    ry_bot = y_base - 1  # bottom pixel row of current stone course (inclusive +1)
    while ry_bot > y_base - max_wall_h:
        ry_top = ry_bot - (course_h - 1)
        # Height-based ground AO: lowest course darker, next course slightly shaded
        dark_bias = 2 if row_idx == 0 else (1 if row_idx == 1 else 0)
        bx = x0 + (1 if (row_idx & 1) == 0 else 4)
        stone_idx = 0
        while bx < x0 + total_w - 1:
            sh = _tile_hash(seg_x * 11 + stone_idx, ty_floor * 13 + row_idx, 241)
            # Varied stone widths: 6, 8, 10 (or 12 in desert/cave)
            if world in ("desert", "cave"):
                sw = 7 + ((sh & 0x3) * 2)  # 7, 9, 11, 13
            else:
                sw = 6 + ((sh & 0x3) * 2)  # 6, 8, 10, 12

            # Clip stone horizontally to wall bounds & silhouette span
            sx0 = max(x0 + 1, bx)
            sx1 = min(x0 + total_w - 1, bx + sw - 1)  # leave 1px mortar seam on right
            if sx1 - sx0 >= 2:
                # Find the lowest top edge across this stone's span so it fits inside silhouette
                local_top = max(_col_top(sx0), _col_top((sx0 + sx1) // 2), _col_top(sx1 - 1)) + 1
                sy0 = max(ry_top, local_top)
                sy1 = ry_bot
                if sy1 - sy0 >= 2:
                    _draw_beveled_stone(
                        surf,
                        sx0,
                        sy0,
                        sx1 - sx0,
                        sy1 - sy0,
                        pal,
                        sh,
                        dark_bias=dark_bias,
                        strata=is_strata,
                        pitted=is_pitted,
                    )
            bx += sw
            stone_idx += 1
        ry_bot -= course_h
        row_idx += 1

    # 3. Clean 1px atmospheric silhouette contour & sunlit beveled top coping stones
    for idx, col_h in enumerate(heights_px):
        cx0 = x0 + idx * step_w
        cy0 = y_base - col_h
        left_h = heights_px[idx - 1] if idx > 0 else 0
        right_h = heights_px[idx + 1] if idx < cols - 1 else 0

        # Top atmospheric contour + sunlit beveled stone cap right beneath it
        _draw_rect(surf, cx0, cy0, step_w, 1, c_ct)
        if col_h >= 4:
            _draw_rect(surf, cx0, cy0 + 1, step_w, 1, c_hi if (idx == 0 or left_h < col_h) else c_lt)

        # Left vertical silhouette contour (when taller than left neighbor)
        if col_h > left_h:
            drop_h = col_h - left_h
            _draw_rect(surf, cx0, cy0, 1, drop_h + 1, c_ct)
            if step_w >= 2 and drop_h >= 2:
                _draw_rect(surf, cx0 + 1, cy0 + 1, 1, max(1, drop_h - 1), c_lt)

        # Right vertical silhouette contour (when taller than right neighbor)
        if col_h > right_h:
            drop_h = col_h - right_h
            _draw_rect(surf, cx0 + step_w - 1, cy0, 1, drop_h + 1, c_ct)
            if step_w >= 2 and drop_h >= 2:
                _draw_rect(surf, cx0 + step_w - 2, cy0 + 1, 1, max(1, drop_h - 1), c_sh)

    # 4. Biome-specific architectural detailing on intact wall faces
    # Stepped decorative cornice / entablature frieze aligned inside arch roofline
    if kind == "arch":
        if world in ("lagoon", "deep"):
            # Entablature sits cleanly at the base of the triangular pediment / stepped gable
            ent_h = min(heights_px[2], heights_px[-3]) if cols >= 6 else min(heights_px)
            cornice_y = y_base - ent_h + 1
        else:
            cornice_y = y_base - heights_px[cols // 2] + 2
        cornice_x0 = x0 + 5
        cornice_w = max(0, total_w - 10)
        if cornice_w >= 16 and cornice_y < y_base - 14:
            _draw_rect(surf, cornice_x0, cornice_y, cornice_w, 1, c_hi)
            _draw_rect(surf, cornice_x0, cornice_y + 1, cornice_w, 2, c_mid)
            _draw_rect(surf, cornice_x0, cornice_y + 3, cornice_w, 1, c_mt)
            if world in ("desert", "lagoon", "sky"):
                # Carved geometric dentil / wave-fret notches under cornice
                for fx in range(cornice_x0 + 1, cornice_x0 + cornice_w - 1, 3):
                    _set_px(surf, fx, cornice_y + 2, c_sh)
                    _set_px(surf, fx + 1, cornice_y + 1, c_lt)
            elif world == "mars":
                # Riveted steel cornice cap
                for fx in range(cornice_x0 + 2, cornice_x0 + cornice_w - 2, 6):
                    _set_px(surf, fx, cornice_y + 1, c_al)

    if kind == "ruin_wall":
        # Mars: vertical corroded steel reinforcement pilasters & tie-plates on basalt wall
        if world == "mars":
            for px_rel in (4, total_w - 7):
                if 0 <= px_rel < total_w - 3:
                    ptop = _col_top(x0 + px_rel + 1) + 2
                    ph = (y_base - 2) - ptop
                    if ph >= 8:
                        _draw_rect(surf, x0 + px_rel, ptop, 3, ph, c_ad)
                        _draw_rect(surf, x0 + px_rel, ptop, 1, ph, c_am)
                        _draw_rect(surf, x0 + px_rel + 2, ptop, 1, ph, c_ct)
                        for rvy in range(ptop + 2, y_base - 4, 6):
                            _set_px(surf, x0 + px_rel + 1, rvy, c_al)
        # Cave: recessed forged iron-grate crypt alcove on ~half of wide fortress walls
        elif world == "cave" and total_w >= 32 and (seg_seed & 1) == 0:
            _draw_cave_crypt_niche(surf, x0, total_w, y_base, heights_px, step_w, pal, seg_seed)
        # Other tall intact ruin walls: small recessed arrow-slit / lancet niche
        elif total_w >= 32:
            best_ci = max(range(3, cols - 3), key=lambda i: heights_px[i])
            if heights_px[best_ci] >= 24 and (seg_seed & 1) == 0:
                slit_x = x0 + best_ci * step_w
                slit_y = y_base - heights_px[best_ci] + 7
                slit_h = min(8, heights_px[best_ci] - 13)
                if slit_h >= 5:
                    _draw_rect(surf, slit_x - 1, slit_y - 1, 4, slit_h + 2, c_mt)
                    _draw_rect(surf, slit_x, slit_y, 2, slit_h, c_rd)
                    _draw_rect(surf, slit_x - 1, slit_y - 1, 4, 1, c_lt)
                    _set_px(surf, slit_x + 2, slit_y, c_lt)

    # 5. Recessed archway cutout (for "arch" segments)
    if kind == "arch":
        _draw_arch_opening(surf, x0, total_w, y_base, heights_px, step_w, world, pal, seg_seed)

    # 6. Grounded base footing shadow + biome terrain blending (sand drifts, rubble, moss, bio-polyps)
    _draw_rect(surf, x0, y_base - 2, total_w, 2, c_sh)
    _draw_rect(surf, x0, y_base - 1, total_w, 1, c_ct)

    if world in ("desert", "mars"):
        drift_w = min(total_w, 16 + (seg_seed % 14))
        drift_x = x0 if (seg_seed & 1) == 0 else (x0 + total_w - drift_w)
        _draw_sand_drift(
            surf,
            drift_x,
            y_base,
            drift_w,
            4 if world == "desert" else 3,
            pal,
            seg_seed,
            peak_side=-1 if (seg_seed & 1) == 0 else 1,
        )
    else:
        _draw_rubble_cluster(surf, x0, y_base, total_w, pal, seg_seed)

    # Draped moss / ivy / sea-moss along broken ledges
    if pal.foliage is not None:
        ci = 1
        while ci < cols - 2:
            mh = _tile_hash(seg_x * 9 + ci, ty_floor, 263)
            if (mh & 0x7) < 2:
                mw = 3 + ((mh >> 3) % 4)
                mx = x0 + ci * step_w
                my = y_base - heights_px[ci] + 1
                _draw_moss_drape(surf, mx, my, mw, 4, pal, mh)
                ci += max(2, (mw // step_w) + 2)
            else:
                ci += 2

    # Subtle biome surface gems: deep bioluminescent specks, cave quartz glints, lagoon coral flecks
    if world == "deep":
        for bi in range(2):
            bh = _tile_hash(seg_x + bi * 7, ty_floor, 271)
            bx = x0 + 4 + (bh % max(1, total_w - 8))
            col_top = _col_top(bx)
            span = (y_base - 4) - (col_top + 4)
            if span > 2:
                by = col_top + 4 + ((bh >> 5) % span)
                _draw_bio_speck(surf, bx, by, pal, bright=(bi == 0))
    elif world == "cave":
        qh = _tile_hash(seg_x, ty_floor, 277)
        if (qh & 1) == 0:
            qx = x0 + 4 + (qh % max(1, total_w - 8))
            col_top = _col_top(qx)
            if y_base - col_top > 10:
                qy = col_top + 5 + ((qh >> 4) % max(1, y_base - col_top - 9))
                _set_px(surf, qx, qy, c_al)
    elif world == "lagoon":
        for li in range(2):
            lh = _tile_hash(seg_x + li * 5, ty_floor, 281)
            lx = x0 + 3 + (lh % max(1, total_w - 6))
            _set_px(surf, lx, y_base - 3, c_am)
            _set_px(surf, lx + 1, y_base - 2, c_al)


# ---------------------------------------------------------------------------
# Chunked Background Architecture System
# ---------------------------------------------------------------------------


class BackgroundArchSystem:
    """Chunk-cached biome-aware background ruins, columns and arches.

    Built lazily per 16x16-tile chunk; empty chunks cache as ``None`` so
    rendering only blits the few visible non-empty chunk surfaces onto
    ``game.display_2``.
    """

    def __init__(self, tilemap, world: str = "sky") -> None:
        self.tilemap = tilemap
        self.world = world
        self.tile_count = len(tilemap.tilemap)
        self.water_count = len(getattr(tilemap, "water", None) or ())
        self._chunks: Dict[Tuple[int, int], _ChunkCacheEntry] = {}
        self._chunk_features: Dict[Tuple[int, int], List[ArchFeature]] = {}

    def stale(self, tilemap, world: str) -> bool:
        """True if the tilemap, world or water layout has changed."""
        return (
            tilemap is not self.tilemap
            or world != self.world
            or len(tilemap.tilemap) != self.tile_count
            or len(getattr(tilemap, "water", None) or ()) != self.water_count
        )

    def _find_horizontal_runs(
        self,
        ty: int,
        x_min: int,
        x_max: int,
        check_dy: int,
        solid_tiles: Optional[dict] = None,
    ) -> List[Tuple[int, int]]:
        """Find contiguous horizontal runs of solid tiles on row ``ty`` whose
        vertical neighbor ``ty + check_dy`` is non-solid, overlapping
        ``[x_min, x_max]``. Walks out to true run endpoints so chunk boundaries
        never alter placement decisions."""
        ty2 = ty + check_dy
        runs: List[Tuple[int, int]] = []
        if solid_tiles is not None:
            x = x_min
            while x <= x_max:
                if (x, ty) not in solid_tiles or (x, ty2) in solid_tiles:
                    x += 1
                    continue
                rx0 = x
                steps = 0
                while steps < _MAX_RUN_SCAN and (rx0 - 1, ty) in solid_tiles and (rx0 - 1, ty2) not in solid_tiles:
                    rx0 -= 1
                    steps += 1
                rx1 = x
                steps = 0
                while steps < _MAX_RUN_SCAN and (rx1 + 1, ty) in solid_tiles and (rx1 + 1, ty2) not in solid_tiles:
                    rx1 += 1
                    steps += 1
                runs.append((rx0, rx1))
                x = rx1 + 1
            return runs

        tm = self.tilemap

        def eligible(tx: int) -> bool:
            return _is_solid(tm, tx, ty) and not _is_solid(tm, tx, ty2)

        x = x_min
        while x <= x_max:
            if not eligible(x):
                x += 1
                continue
            # Walk left to true run start (bounded by _MAX_RUN_SCAN)
            rx0 = x
            steps = 0
            while steps < _MAX_RUN_SCAN and eligible(rx0 - 1):
                rx0 -= 1
                steps += 1
            # Walk right to true run end
            rx1 = x
            steps = 0
            while steps < _MAX_RUN_SCAN and eligible(rx1 + 1):
                rx1 += 1
                steps += 1
            runs.append((rx0, rx1))
            x = rx1 + 1
        return runs

    def _build_chunk(self, cx: int, cy: int) -> _ChunkCacheEntry:
        tm = self.tilemap
        if hasattr(tm, "_ensure_spatial_cache"):
            tm._ensure_spatial_cache()
            solid_tiles: Optional[dict] = tm._solid_tiles
        else:
            solid_tiles = None
        ts = tm.tile_size
        chunk_px = CHUNK_TILES * ts
        x0, y0 = cx * CHUNK_TILES, cy * CHUNK_TILES
        x1, y1 = x0 + CHUNK_TILES - 1, y0 + CHUNK_TILES - 1
        chunk_wx, chunk_wy = x0 * ts, y0 * ts

        pal = _BIOME_PALETTES.get(self.world, _BIOME_PALETTES["sky"])
        surf: Optional[pygame.Surface] = None
        features: List[ArchFeature] = []

        # 1. Support Pillars / Columns (hanging from solid ceilings / bridges)
        # Scan up to MAX_PILLAR_SPAN rows above chunk so tall pillars cross seamlessly
        for ty_top in range(y0 - MAX_PILLAR_SPAN, y1 + 1):
            ceiling_runs = self._find_horizontal_runs(ty_top, x0 - 1, x1 + 1, check_dy=1, solid_tiles=solid_tiles)
            for rx0, rx1 in ceiling_runs:
                run_w = rx1 - rx0 + 1
                if run_w < 2:
                    continue
                margin = 1 if run_w >= 3 else 0
                px = rx0 + margin
                while px <= rx1 - margin:
                    h_step = _tile_hash(px, ty_top, 101)
                    if x0 - 1 <= px <= x1 + 1:
                        # Scan downward 2..MAX_PILLAR_SPAN tiles for a solid floor
                        floor_ty: Optional[int] = None
                        if solid_tiles is not None:
                            for k in range(2, MAX_PILLAR_SPAN + 1):
                                if (px, ty_top + k) in solid_tiles:
                                    floor_ty = ty_top + k
                                    break
                        else:
                            for k in range(2, MAX_PILLAR_SPAN + 1):
                                if _is_solid(tm, px, ty_top + k):
                                    floor_ty = ty_top + k
                                    break

                        if floor_ty is not None:
                            # Full ceiling-to-floor column
                            if floor_ty > y0 and (ty_top + 1) <= y1:
                                if surf is None:
                                    surf = pygame.Surface((chunk_px, chunk_px), pygame.SRCALPHA)
                                _draw_pillar(surf, chunk_wx, chunk_wy, px, ty_top, floor_ty, True, ts, self.world, pal)
                                if x0 <= px <= x1 and y0 <= ty_top + 1 <= y1:
                                    features.append(ArchFeature("pillar_full", px, px, ty_top, floor_ty))
                        elif run_w >= 3 and (_tile_hash(px, ty_top, 109) & 0xFF) < 96:
                            # Broken hanging ruin column under a floating platform (3..5 tiles)
                            drop = 3 + (_tile_hash(px, ty_top, 113) % 3)
                            bot_open = ty_top + 1 + drop
                            if bot_open > y0 and (ty_top + 1) <= y1:
                                if surf is None:
                                    surf = pygame.Surface((chunk_px, chunk_px), pygame.SRCALPHA)
                                _draw_pillar(surf, chunk_wx, chunk_wy, px, ty_top, bot_open, False, ts, self.world, pal)
                                if x0 <= px <= x1 and y0 <= ty_top + 1 <= y1:
                                    features.append(ArchFeature("pillar_broken", px, px, ty_top, bot_open))
                    # Rhythmic spacing: every 4..7 tiles along ceiling/bridge
                    px += 4 + (h_step % 4)

        # 2. Ruin Walls, Recessed Arches, Bulkheads & Shrine Torii behind open-top platforms
        # Scan up to 4 rows below chunk bottom because walls rise 1..3 tiles upward
        for ty_floor in range(y0, y1 + 5):
            floor_runs = self._find_horizontal_runs(ty_floor, x0 - 1, x1 + 1, check_dy=-1, solid_tiles=solid_tiles)
            for rx0, rx1 in floor_runs:
                run_w = rx1 - rx0 + 1
                if run_w < 3:
                    continue
                seg_x = rx0 + (_tile_hash(rx0, ty_floor, 203) % 2 if run_w >= 4 else 0)
                while seg_x <= rx1 - 1:
                    h = _tile_hash(seg_x, ty_floor, 211)
                    seg_w = min(2 + ((h >> 8) % 3), rx1 - seg_x + 1)
                    if seg_w < 2:
                        break
                    # Tasteful ~32% density so parallax and sky breathe
                    if (h & 0xFF) < 82:
                        seg_end = seg_x + seg_w - 1
                        if seg_end >= x0 - 1 and seg_x <= x1 + 1:
                            # Compute open headroom above every tile in the segment (1..3 tiles)
                            col_heights: List[int] = []
                            for tx in range(seg_x, seg_end + 1):
                                open_h = 1
                                for k in (2, 3):
                                    is_s = (
                                        (tx, ty_floor - k) in solid_tiles
                                        if solid_tiles is not None
                                        else _is_solid(tm, tx, ty_floor - k)
                                    )
                                    if not is_s:
                                        open_h = k
                                    else:
                                        break
                                col_heights.append(open_h)

                            min_head = min(col_heights)
                            # Cap height to desired 1..3 tiles per segment
                            desired_h = 1 + ((h >> 10) % 3)
                            capped_heights = [min(ch, max(desired_h, 2 if min_head >= 2 else 1)) for ch in col_heights]
                            max_h = max(capped_heights)

                            if ty_floor - max_h <= y1 and ty_floor >= y0:
                                pick = (h >> 12) & 0x7
                                if self.world == "sky" and seg_w >= 3 and min_head >= 2 and pick in (0, 1):
                                    kind = "torii"
                                elif self.world == "mars" and min_head >= 2 and (pick & 1) == 0:
                                    kind = "bulkhead"
                                elif seg_w >= 3 and min_head >= 2 and (pick & 1) == 0:
                                    kind = "arch"
                                else:
                                    kind = "ruin_wall"

                                if surf is None:
                                    surf = pygame.Surface((chunk_px, chunk_px), pygame.SRCALPHA)
                                _draw_ruin_wall(
                                    surf,
                                    chunk_wx,
                                    chunk_wy,
                                    seg_x,
                                    seg_w,
                                    ty_floor,
                                    capped_heights,
                                    kind,
                                    ts,
                                    pal,
                                    world=self.world,
                                )
                                if x0 <= seg_x <= x1 and y0 <= ty_floor - 1 <= y1:
                                    features.append(ArchFeature(kind, seg_x, seg_end, ty_floor - max_h, ty_floor))
                        seg_x += seg_w + 2 + ((h >> 6) % 3)
                    else:
                        seg_x += 3 + ((h >> 6) % 3)

        self._chunk_features[(cx, cy)] = features
        if surf is None:
            return None

        bbox = surf.get_bounding_rect()
        if bbox.width <= 0 or bbox.height <= 0:
            return None
        cropped = surf.subsurface(bbox).copy()
        return (cropped, chunk_wx + bbox.x, chunk_wy + bbox.y)

    def get_chunk(self, cx: int, cy: int) -> _ChunkCacheEntry:
        """Fetch or lazily build the cached surface entry for chunk ``(cx, cy)``."""
        key = (cx, cy)
        if key not in self._chunks:
            self._chunks[key] = self._build_chunk(cx, cy)
        return self._chunks[key]

    def chunk_features(self, cx: int, cy: int) -> List[ArchFeature]:
        """Return architectural feature metadata placed in chunk ``(cx, cy)``."""
        key = (cx, cy)
        if key not in self._chunks:
            self._chunks[key] = self._build_chunk(cx, cy)
        return list(self._chunk_features.get(key, ()))

    def render(self, surf: pygame.Surface, offset: Tuple[int, int]) -> None:
        """Blit cached visible background architecture chunks onto ``surf``."""
        ox, oy = int(offset[0]), int(offset[1])
        sw, sh = surf.get_size()
        ts = self.tilemap.tile_size
        chunk_px = CHUNK_TILES * ts

        cx0 = math.floor(ox / chunk_px)
        cx1 = math.floor((ox + sw) / chunk_px)
        cy0 = math.floor(oy / chunk_px)
        cy1 = math.floor((oy + sh) / chunk_px)

        blits: List[Tuple[pygame.Surface, Tuple[int, int]]] = []
        for cy in range(cy0, cy1 + 1):
            for cx in range(cx0, cx1 + 1):
                entry = self.get_chunk(cx, cy)
                if entry is not None:
                    chunk_surf, wx, wy = entry
                    blits.append((chunk_surf, (wx - ox, wy - oy)))

        if blits:
            surf.fblits(blits)


__all__ = ["BackgroundArchSystem", "ArchFeature", "CHUNK_TILES", "MAX_PILLAR_SPAN"]
