"""Biome-aware procedural background architecture (pillars, arches, ruin walls).

Render-only, strictly deterministic layer designed to be drawn onto
``game.display_2`` behind solid tiles (receiving no foreground silhouette
outline, automatically tinted by water and lit by ``compose_lit`` in
``cave`` / ``deep``):

- **Anchored to real geometry**: every support pillar hangs from a real solid
  ceiling tile (and reaches a solid floor tile when one lies within 2..10
  tiles, or ends cleanly as a broken hanging column under wide floating
  platforms); every ruin wall, arch, bulkhead or shrine torii rests directly
  on a contiguous open-top solid platform (``>= 3`` tiles wide). Nothing ever
  floats in empty space.
- **Zero simulation RNG**: all placement, weathering, brick variation and
  cracks derive from a pure integer tile hash (never touching ``RNGService``
  or ``random``).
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
# Biome-matched muted atmospheric palettes (high figure-ground separation)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _ArchPalette:
    shadow: _RGB
    mid: _RGB
    light: _RGB
    mortar: _RGB
    recess: _RGB
    accent: _RGB
    accent_dark: _RGB
    moss: Optional[_RGB]
    alpha: int


_BIOME_PALETTES: Dict[str, _ArchPalette] = {
    "sky": _ArchPalette(
        shadow=(76, 90, 114),
        mid=(104, 120, 146),
        light=(134, 150, 174),
        mortar=(58, 70, 92),
        recess=(44, 54, 74),
        accent=(128, 84, 70),  # muted weathered shrine cedar
        accent_dark=(86, 56, 48),
        moss=(72, 116, 86),
        alpha=196,
    ),
    "desert": _ArchPalette(
        shadow=(134, 100, 70),
        mid=(166, 128, 92),
        light=(196, 158, 116),
        mortar=(106, 78, 54),
        recess=(78, 56, 42),
        accent=(184, 146, 104),
        accent_dark=(118, 86, 58),
        moss=None,
        alpha=196,
    ),
    "mars": _ArchPalette(
        shadow=(82, 50, 48),
        mid=(110, 68, 62),
        light=(142, 88, 76),
        mortar=(60, 36, 36),
        recess=(44, 26, 28),
        accent=(134, 96, 82),  # oxidized iron strut highlight
        accent_dark=(70, 44, 42),
        moss=None,
        alpha=202,
    ),
    "lagoon": _ArchPalette(
        shadow=(72, 98, 102),
        mid=(100, 130, 128),
        light=(132, 160, 154),
        mortar=(54, 76, 82),
        recess=(38, 58, 68),
        accent=(116, 148, 142),
        accent_dark=(60, 84, 88),
        moss=(62, 114, 88),
        alpha=196,
    ),
    "deep": _ArchPalette(
        shadow=(26, 50, 72),
        mid=(40, 72, 98),
        light=(58, 98, 124),
        mortar=(18, 36, 54),
        recess=(12, 24, 42),
        accent=(52, 96, 118),
        accent_dark=(22, 42, 62),
        moss=(34, 102, 100),
        alpha=212,
    ),
    "cave": _ArchPalette(
        shadow=(46, 44, 62),
        mid=(66, 64, 88),
        light=(92, 90, 116),
        mortar=(32, 30, 46),
        recess=(22, 20, 34),
        accent=(80, 76, 102),
        accent_dark=(38, 36, 52),
        moss=(44, 78, 66),
        alpha=212,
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


def _rgba(rgb: _RGB, alpha: int) -> _RGBA:
    return (rgb[0], rgb[1], rgb[2], alpha)


def _is_solid(tilemap, tx: int, ty: int) -> bool:
    solid_type = getattr(tilemap, "solid_type", None)
    if solid_type is not None:
        return solid_type(tx, ty) is not None
    t = tilemap.tilemap.get(f"{tx};{ty}", {}).get("type")
    return t in PHYSICS_TILES


# ---------------------------------------------------------------------------
# Procedural pixel-art drawing routines (clipped to chunk surface)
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
    """Draw a support column anchored to ceiling ``(px_tile, ty_top)``."""
    a = pal.alpha
    c_shadow = _rgba(pal.shadow, a)
    c_mid = _rgba(pal.mid, a)
    c_light = _rgba(pal.light, a)
    c_mortar = _rgba(pal.mortar, min(255, a + 15))
    c_accent = _rgba(pal.accent, a)
    c_accent_dark = _rgba(pal.accent_dark, a)

    # Local coordinates relative to chunk origin
    cx = px_tile * ts + ts // 2 - chunk_wx
    y_start = (ty_top + 1) * ts - chunk_wy
    y_end = ty_bot * ts - chunk_wy  # exclusive bottom of shaft
    span_px = y_end - y_start
    if span_px < 8:
        return

    h_seed = _tile_hash(px_tile, ty_top, 131)
    is_mars = world == "mars"
    is_fluted = world in ("sky", "lagoon", "deep")
    shaft_w = 10 if (h_seed & 1) == 0 else 12
    half = shaft_w // 2
    sx0 = cx - half

    # 1. Top capital anchored flush against underside of ceiling tile
    cap_w = min(ts, shaft_w + 4)
    cap_x = cx - cap_w // 2
    _draw_rect(surf, cap_x, y_start, cap_w, 2, c_light)
    _draw_rect(surf, cap_x, y_start + 1, cap_w, 1, c_mid)
    _draw_rect(surf, cap_x + 1, y_start + 2, cap_w - 2, 2, c_shadow)
    _draw_rect(surf, cap_x, y_start + 2, 1, 1, c_mortar)
    _draw_rect(surf, cap_x + cap_w - 1, y_start + 2, 1, 1, c_mortar)
    _draw_rect(surf, sx0, y_start + 4, shaft_w, 1, c_mortar)

    # 2. Pillar shaft
    shaft_top = y_start + 5
    shaft_bot = (y_end - 4) if full_height else (y_end - 6)
    shaft_h = max(0, shaft_bot - shaft_top)

    if shaft_h > 0:
        if is_mars:
            # Oxidized industrial iron strut with riveted side rails & cross-braces
            _draw_rect(surf, sx0, shaft_top, shaft_w, shaft_h, c_shadow)
            _draw_rect(surf, sx0 + 1, shaft_top, 2, shaft_h, c_light)
            _draw_rect(surf, sx0 + shaft_w - 3, shaft_top, 2, shaft_h, c_accent_dark)
            _draw_rect(surf, sx0 + 3, shaft_top, shaft_w - 6, shaft_h, _rgba(pal.recess, a))
            # Horizontal girder plates & rivets every 12 px
            for gy in range(shaft_top, shaft_bot, 12):
                _draw_rect(surf, sx0, gy, shaft_w, 2, c_mid)
                _draw_rect(surf, sx0, gy + 2, shaft_w, 1, c_mortar)
                _set_px(surf, sx0 + 1, gy, c_accent)
                _set_px(surf, sx0 + shaft_w - 2, gy, c_accent)
                # Diagonal cross strut inside bay
                bay_h = min(10, shaft_bot - (gy + 3))
                for k in range(bay_h):
                    dx = round((k / max(1, bay_h - 1)) * (shaft_w - 5))
                    _set_px(surf, sx0 + 2 + dx, gy + 3 + k, c_accent_dark)
        else:
            # Stone / temple masonry shaft with directional shading
            _draw_rect(surf, sx0, shaft_top, shaft_w, shaft_h, c_mid)
            _draw_rect(surf, sx0, shaft_top, 1, shaft_h, c_mortar)
            _draw_rect(surf, sx0 + shaft_w - 1, shaft_top, 1, shaft_h, c_mortar)
            _draw_rect(surf, sx0 + 1, shaft_top, 2, shaft_h, c_light)
            _draw_rect(surf, sx0 + shaft_w - 3, shaft_top, 2, shaft_h, c_shadow)

            if is_fluted:
                # Subtle vertical temple fluting channels
                for fx in range(sx0 + 3, sx0 + shaft_w - 3, 2):
                    _draw_rect(surf, fx, shaft_top, 1, shaft_h, c_shadow)
            # Horizontal masonry course lines every 8 px + occasional weathered cracks
            course_idx = 0
            for gy in range(shaft_top + 7, shaft_bot, 8):
                _draw_rect(surf, sx0 + 1, gy, shaft_w - 2, 1, c_mortar)
                ch = _tile_hash(px_tile, ty_top + course_idx, 149)
                if (ch & 0x3) == 0:
                    # Short diagonal weathered crack
                    crack_x = sx0 + 2 + (ch % max(1, shaft_w - 5))
                    _set_px(surf, crack_x, gy + 1, c_mortar)
                    _set_px(surf, crack_x + 1, gy + 2, c_mortar)
                elif pal.moss is not None and (ch & 0x7) == 1:
                    # Subtle moss fleck clinging to stone seam
                    c_moss = _rgba(pal.moss, a)
                    mx = sx0 + 1 + (ch % max(1, shaft_w - 3))
                    _set_px(surf, mx, gy - 1, c_moss)
                    _set_px(surf, mx + 1, gy, c_moss)
                course_idx += 1

    # 3. Bottom pedestal (full column) OR jagged broken masonry edge (hanging ruin)
    if full_height:
        base_w = min(ts, shaft_w + 4)
        base_x = cx - base_w // 2
        _draw_rect(surf, sx0, y_end - 5, shaft_w, 1, c_mortar)
        _draw_rect(surf, base_x + 1, y_end - 4, base_w - 2, 2, c_mid)
        _draw_rect(surf, base_x + 1, y_end - 4, 2, 2, c_light)
        _draw_rect(surf, base_x, y_end - 2, base_w, 2, c_shadow)
        _draw_rect(surf, base_x, y_end - 2, base_w, 1, c_light)
    else:
        # Stepped broken stone edge so hanging ruin columns read as ancient & weathered
        for col in range(shaft_w):
            bh = 2 + (_tile_hash(px_tile * 16 + col, ty_bot, 163) % 5)
            col_c = c_light if col <= 2 else (c_shadow if col >= shaft_w - 2 else c_mid)
            if col == 0 or col == shaft_w - 1:
                col_c = c_mortar
            _draw_rect(surf, sx0 + col, shaft_bot, 1, bh, col_c)
            if pal.moss is not None and bh >= 5 and (col % 3 == 1):
                _set_px(surf, sx0 + col, shaft_bot + bh, _rgba(pal.moss, a - 25))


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
) -> None:
    """Draw a weathered backdrop wall, recessed arch, bulkhead or shrine torii."""
    a = pal.alpha
    c_shadow = _rgba(pal.shadow, a)
    c_mid = _rgba(pal.mid, a)
    c_light = _rgba(pal.light, a)
    c_mortar = _rgba(pal.mortar, min(255, a + 15))
    c_recess = _rgba(pal.recess, min(255, a + 10))
    c_accent = _rgba(pal.accent, a)
    c_accent_dark = _rgba(pal.accent_dark, a)

    x0 = seg_x * ts - chunk_wx
    total_w = seg_w * ts
    y_base = ty_floor * ts - chunk_wy + 1  # sunk 1px into platform top so never detached

    if kind == "torii":
        # Muted weathered timber shrine gate (sky biome)
        gate_h = min(min(col_heights) * ts - 2, 34)
        if gate_h < 22:
            kind = "ruin_wall"
        else:
            y_top = y_base - gate_h
            post_l = x0 + 7
            post_r = x0 + total_w - 11
            post_w = 4
            # Stone plinth footings anchored to the ground
            _draw_rect(surf, post_l - 1, y_base - 4, post_w + 2, 4, c_shadow)
            _draw_rect(surf, post_l - 1, y_base - 4, post_w + 2, 1, c_light)
            _draw_rect(surf, post_r - 1, y_base - 4, post_w + 2, 4, c_shadow)
            _draw_rect(surf, post_r - 1, y_base - 4, post_w + 2, 1, c_light)
            # Two weathered cedar posts
            for px in (post_l, post_r):
                _draw_rect(surf, px, y_top + 4, post_w, gate_h - 8, c_accent)
                _draw_rect(surf, px, y_top + 4, 1, gate_h - 8, c_light)
                _draw_rect(surf, px + post_w - 1, y_top + 4, 1, gate_h - 8, c_accent_dark)
            # Lower tie beam (nuki) extending past both posts
            nuki_y = y_top + 10
            _draw_rect(surf, post_l - 4, nuki_y, (post_r - post_l) + post_w + 8, 3, c_accent)
            _draw_rect(surf, post_l - 4, nuki_y + 2, (post_r - post_l) + post_w + 8, 1, c_accent_dark)
            # Central vertical strut between tie beam and top lintel
            mid_x = (post_l + post_r + post_w) // 2 - 1
            _draw_rect(surf, mid_x, y_top + 4, 3, 6, c_accent_dark)
            # Upper lintel (kasagi) with subtly upturned ends
            lintel_x = post_l - 6
            lintel_w = (post_r - post_l) + post_w + 12
            _draw_rect(surf, lintel_x, y_top + 2, lintel_w, 3, c_accent)
            _draw_rect(surf, lintel_x - 1, y_top + 1, lintel_w + 2, 2, c_accent_dark)
            _draw_rect(surf, lintel_x - 2, y_top, 4, 2, c_accent_dark)
            _draw_rect(surf, lintel_x + lintel_w - 2, y_top, 4, 2, c_accent_dark)
            _draw_rect(surf, lintel_x, y_top + 4, lintel_w, 1, c_mortar)
            return

    if kind == "bulkhead":
        # Mars industrial riveted bulkhead wall with recessed louver slats
        wall_h = min(min(col_heights) * ts - 2, 34)
        y_top = y_base - wall_h
        inset = 2
        bx, bw = x0 + inset, total_w - inset * 2
        _draw_rect(surf, bx, y_top, bw, wall_h, c_shadow)
        # Outer girder frame
        _draw_rect(surf, bx, y_top, bw, 3, c_mid)
        _draw_rect(surf, bx, y_top, bw, 1, c_light)
        _draw_rect(surf, bx, y_base - 3, bw, 3, c_accent_dark)
        _draw_rect(surf, bx, y_top, 3, wall_h, c_mid)
        _draw_rect(surf, bx + bw - 3, y_top, 3, wall_h, c_accent_dark)
        # Recessed louver panel
        lx, ly = bx + 5, y_top + 5
        lw, lh = bw - 10, wall_h - 10
        if lw >= 6 and lh >= 8:
            _draw_rect(surf, lx, ly, lw, lh, c_recess)
            for sy in range(ly + 2, ly + lh - 1, 4):
                _draw_rect(surf, lx + 1, sy, lw - 2, 1, c_shadow)
                _draw_rect(surf, lx + 1, sy + 1, lw - 2, 1, c_mortar)
        # Corner rivets
        for rx in (bx + 1, bx + bw - 2):
            for ry in (y_top + 1, y_base - 2):
                _set_px(surf, rx, ry, c_accent)
        return

    # Masonry ruin wall (and optional recessed arch cutout)
    # Build a stepped/broken silhouette profile per 4-px column
    step_w = 4
    cols_4px = total_w // step_w
    heights_px: List[int] = []
    min_h_tiles = min(col_heights)
    for idx in range(cols_4px):
        tile_idx = min(seg_w - 1, (idx * step_w) // ts)
        max_px = col_heights[tile_idx] * ts - 2
        if kind == "arch":
            # Arch keeps sturdy full height across center, slightly weathered outer shoulders
            base_h = min(max_px, max(26, min_h_tiles * ts - 3))
            if idx == 0 or idx == cols_4px - 1:
                base_h -= 3 + (_tile_hash(seg_x * 4 + idx, ty_floor, 227) % 4)
            elif idx == 1 or idx == cols_4px - 2:
                base_h -= _tile_hash(seg_x * 4 + idx, ty_floor, 229) % 3
        else:
            # Stepped/broken ruin crenellation that tapers naturally near ends
            edge_dist = min(idx, cols_4px - 1 - idx)
            h_var = _tile_hash(seg_x * 4 + idx, ty_floor, 233)
            desired = 14 + (h_var % 22)
            if edge_dist == 0:
                desired = min(desired, 16)
            base_h = min(max_px, max(10, desired))
        heights_px.append(max(8, base_h))

    # Draw masonry courses bottom-up
    max_wall_h = max(heights_px)
    course_h = 5
    for idx, col_h in enumerate(heights_px):
        cx0 = x0 + idx * step_w
        cy0 = y_base - col_h
        _draw_rect(surf, cx0, cy0, step_w, col_h, c_mid)
        # Lit stone top cap along the broken top edge
        _draw_rect(surf, cx0, cy0, step_w, 1, c_light)
        if pal.moss is not None and (_tile_hash(seg_x * 4 + idx, ty_floor, 239) & 0x3) == 0:
            c_moss = _rgba(pal.moss, a)
            _draw_rect(surf, cx0 + 1, cy0, 2, 2, c_moss)

    # Staggered brick mortar lines & per-brick subtle shade variation
    row_idx = 0
    for ry in range(y_base - 4, y_base - max_wall_h, -course_h):
        brick_offset = 4 if (row_idx & 1) else 0
        for bx in range(x0, x0 + total_w, 8):
            bx_pos = bx + brick_offset
            # Check this brick lies inside the wall silhouette
            col_i = (bx_pos - x0) // step_w
            if not (0 <= col_i < cols_4px):
                continue
            col_top = y_base - heights_px[col_i]
            if ry < col_top + 2:
                continue
            bw = min(7, (x0 + total_w) - bx_pos)
            if bw <= 1:
                continue
            bh = min(course_h - 1, ry - col_top)
            if bh <= 0:
                continue
            bh_hash = _tile_hash(seg_x * 8 + (bx_pos - x0) // 4, ty_floor * 8 + row_idx, 241)
            shade_pick = bh_hash & 0x3
            if shade_pick == 0:
                _draw_rect(surf, bx_pos, ry - bh, bw, bh, c_shadow)
            elif shade_pick == 1:
                _draw_rect(surf, bx_pos, ry - bh, bw, bh, c_light)
            # Horizontal mortar below brick + vertical joint
            _draw_rect(surf, bx_pos, ry, bw, 1, c_mortar)
            _draw_rect(surf, bx_pos, ry - bh, 1, bh, c_mortar)
        row_idx += 1

    # Grounding shadow footing along the base of the wall
    _draw_rect(surf, x0, y_base - 3, total_w, 3, c_shadow)
    _draw_rect(surf, x0, y_base - 1, total_w, 1, c_mortar)

    # Recessed arched niche / ruined doorway (for "arch" segments)
    if kind == "arch":
        arch_w = min(total_w - 16, 22)
        if arch_w >= 12:
            arch_half = arch_w // 2
            arch_cx = x0 + total_w // 2
            min_center_h = min(heights_px[1:-1]) if len(heights_px) > 2 else min(heights_px)
            arch_h = min(min_center_h - 6, 22)
            if arch_h >= 12:
                arch_top = y_base - arch_h
                arch_r = arch_half
                spring_y = arch_top + arch_r
                # Carve dark recessed arch opening + highlight voussoir stone rim
                for py in range(arch_top, y_base):
                    if py < spring_y:
                        dy = spring_y - py
                        span = int(math.sqrt(max(0, arch_r * arch_r - dy * dy)))
                    else:
                        span = arch_half
                    if span <= 0:
                        continue
                    # Rim highlight & mortar outline
                    _set_px(surf, arch_cx - span - 1, py, c_light)
                    _set_px(surf, arch_cx + span + 1, py, c_mortar)
                    _draw_rect(surf, arch_cx - span, py, span * 2 + 1, 1, c_recess)
                # Keystone highlight at arch crown
                _draw_rect(surf, arch_cx - 1, arch_top - 2, 3, 2, c_light)
                _set_px(surf, arch_cx - 2, arch_top - 1, c_mortar)
                _set_px(surf, arch_cx + 2, arch_top - 1, c_mortar)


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
        if hasattr(tilemap, "_ensure_spatial_cache"):
            tilemap._ensure_spatial_cache()
            self._solid_tiles: Optional[dict] = tilemap._solid_tiles
        else:
            self._solid_tiles = None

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
    ) -> List[Tuple[int, int]]:
        """Find contiguous horizontal runs of solid tiles on row ``ty`` whose
        vertical neighbor ``ty + check_dy`` is non-solid, overlapping
        ``[x_min, x_max]``. Walks out to true run endpoints so chunk boundaries
        never alter placement decisions."""
        solid_tiles = self._solid_tiles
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
        solid_tiles = self._solid_tiles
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
            ceiling_runs = self._find_horizontal_runs(ty_top, x0 - 1, x1 + 1, check_dy=1)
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
            floor_runs = self._find_horizontal_runs(ty_floor, x0 - 1, x1 + 1, check_dy=-1)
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
