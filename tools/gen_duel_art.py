"""High-density 1x and 2x pixel art for the three Shadow Duel arenas (scripts/duel/arena_art.py).

Draws each 416x256 stage backdrop at both 1x (`data/images/duel/`) and 2x
(`data/images_hd/duel/`) using the shared hue-shifted Canvas renderer
(`tools/art_canvas.py`), matching the Shrine / Sky Islands craft and
`docs/vibe.md` (calm luminous light sources, crisp silhouettes, >=50% quiet air).

    arena_0/backdrop.png   Moonlit Dojo — full moon, misty ridges, torii, shoji, stone tōrō
    arena_1/backdrop.png   Twin Pillars — vaulted crystal sanctum, glowing core, braziers
    arena_2/backdrop.png   Sky Pagoda   — giant sunset over dusk cloud sea, Kawarabuki eaves

Usage:
    python tools/gen_duel_art.py [--preview PATH]
"""

from __future__ import annotations

import argparse
import math
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools import art_air as air  # noqa: E402
from tools.art_canvas import HIGH, LOW, NIGHT, Canvas, noise, rgb, save  # noqa: E402

STAGE_W, STAGE_H = 416, 256
TILE = 16
OX, OY = -16, -8  # world (0,0) sits at stage (16,8)


def wx(x: float) -> float:
    return x - OX


def wy(y: float) -> float:
    return y - OY


def _frame(cv: Canvas, color: tuple) -> None:
    """Crisp dark border framing the 24x15-tile arena inside the 416x256 viewport."""
    m = (cv.x < 16) | (cv.x >= STAGE_W - 16) | (cv.y < 8) | (cv.y >= STAGE_H - 8)
    cv.flat(m, color)
    # Subtle 1px inner chamfer catchlight along top/side frame edge
    inner = (
        ((cv.x >= 15) & (cv.x < 16) & (cv.y >= 7) & (cv.y < STAGE_H - 7))
        | ((cv.x >= STAGE_W - 16) & (cv.x < STAGE_W - 15) & (cv.y >= 7) & (cv.y < STAGE_H - 7))
        | ((cv.y >= 7) & (cv.y < 8) & (cv.x >= 15) & (cv.x < STAGE_W - 15))
    )
    cv.blend(inner, (220, 226, 245), 0.14)


def _ridge(cv: Canvas, base_y: float, amp: float, freq: float, phase: float, ramp, rim_color=None) -> None:
    crest = (
        base_y
        - amp * (0.55 + 0.45 * np.sin(cv.x * freq + phase))
        - amp * 0.28 * np.sin(cv.x * freq * 2.3 + phase * 1.7)
        - amp * 0.14 * np.cos(cv.x * freq * 4.7 + 0.5)
    )
    m = cv.y >= crest
    depth = np.clip((cv.y - crest) / 48.0, 0.0, 1.0)
    cv.put(m, ramp, 0.72 - 0.52 * depth)
    if rim_color is not None:
        cv.flat(m & (cv.y < crest + (1.0 if cv.fine else 1.1)), rim_color)


def _orb(cv: Canvas, cx: float, cy: float, r: float, core, halo, glow_r: float, glow_k: float = 0.42) -> None:
    air.glow(cv, cx, cy, glow_r, halo, glow_k, 1.6)
    air.glow(cv, cx, cy, r * 1.55, halo, glow_k * 0.75, 1.1, 6)
    d = np.hypot(cv.x - cx, cv.y - cy)
    cv.put(d <= r, core, 1.0 - 0.25 * np.clip(d / r, 0, 1) ** 2)


def _torii(cv: Canvas, cx: float, floor_y: float) -> None:
    """Grand vermilion Torii shrine gate aligned to the central arena bridge."""
    red = rgb("501826", "7e2432", "ae383c", "d45048", "ee7a66")
    cap = rgb("141526", "22263c", "363e5c", "546288", "8496bc")
    stone = rgb("222436", "343852", "4c5274", "6e769c", "9aa4c6")
    gold = rgb("6a4420", "a47228", "d8a846", "f4d272", "fff2b8")

    pillar_h = 74.0
    half = 40.0
    top_y = floor_y - pillar_h

    for s in (-1, 1):
        px = cx + s * half
        # Stone plinth bases (nemaki)
        cv.post(px - 6, floor_y - 11, 12, 11, stone, 0.0, 0.5)
        cv.put(cv.box(px - 6.5, floor_y - 11.5, 13, 1.8), stone, 0.85, 0.3)
        # Main lacquered columns (hashira)
        m = cv.post(px - 4, top_y + 8, 8, pillar_h - 19, red, 0.0, 0.55)
        cv.grain(m, "y", 0.14, int(px), 16)
        # Dark collar ring above plinth
        cv.beam(px - 4.4, floor_y - 14, 8.8, 2.2, cap, 0.05, 0.4)

    # Lower tie beam (nuki)
    nuki_y = top_y + 20
    cv.beam(cx - half - 15, nuki_y, (half + 15) * 2, 6, red, 0.02, 0.55)
    for s in (-1, 1):
        px = cx + s * half
        cv.put(cv.box(px - 5.5, nuki_y - 1.2, 11, 8.4) & ~cv.box(px - 3.6, nuki_y + 0.5, 7.2, 5), cap, 0.55, 0.4)

    # Center strut & sacred plaque (gakuzuka)
    cv.put(cv.box(cx - 6, top_y + 8, 12, 13), cap, 0.45, 0.5)
    cv.put(cv.box(cx - 4.5, top_y + 9.5, 9, 10) & ~cv.box(cx - 3.3, top_y + 10.7, 6.6, 7.6), gold, 0.72, 0.25)
    if cv.fine:
        cv.flat(cv.box(cx - 0.6, top_y + 12, 1.2, 5.2), gold[4])
        cv.flat(cv.box(cx - 2.0, top_y + 13.6, 4.0, 1.0), gold[3])
    else:
        cv.flat(cv.box(cx - 0.5, top_y + 12.2, 1.0, 4.8), gold[3])

    # Curved upper lintel (kasagi) with upturned wingtips
    beam_w = half + 21.0
    u = np.clip(np.abs(cv.x - cx) / beam_w, 0.0, 1.0)
    lift = 5.0 * u**3
    y_rel = cv.y + lift - top_y
    red_lintel = (np.abs(cv.x - cx) <= beam_w - 2) & (y_rel >= 5.0) & (y_rel < 10.5)
    cv.put(red_lintel, red, 0.78 - 0.1 * (y_rel - 5.0), 0.5)
    cap_mask = (np.abs(cv.x - cx) <= beam_w + 4.5) & (y_rel >= 0.5) & (y_rel < 6.0)
    cv.put(cap_mask, cap, 0.92 - 0.14 * y_rel, 0.55)
    cv.flat(cap_mask & (y_rel < 1.6), cap[4])
    # Gold end caps on wingtips
    for s in (-1, 1):
        cv.put(cv.box(cx + s * (beam_w + 2.6) - 1.2, top_y - 4.0, 2.4, 4.6), gold, 0.7, 0.2)


def _shoji_bay(cv: Canvas, x0: float, y0: float, w: float, h: float) -> None:
    """Warm-lit recessed shoji wood-lattice panels under the dojo side ledges."""
    wood = rgb("1e1620", "302226", "4a3430", "684a3c", "8a644e")
    paper = rgb("4e3e3c", "6c5244", "947052", "be9060", "e0b678")

    cv.put(cv.box(x0, y0, w, h), wood, 0.22)
    cv.post(x0, y0, 4.5, h, wood, 0.02, 0.4)
    cv.post(x0 + w - 4.5, y0, 4.5, h, wood, 0.02, 0.4)

    ix, iy, iw, ih = x0 + 5.5, y0 + 4, w - 11, h - 14
    d_glow = np.hypot((cv.x - (ix + iw * 0.5)) / (iw * 0.6), (cv.y - (iy + ih * 0.45)) / (ih * 0.65))
    cv.put(cv.box(ix, iy, iw, ih), paper, 0.88 - 0.52 * np.clip(d_glow, 0, 1))
    # Subtle soft warm vertical gradient inside paper panes
    cv.blend(cv.box(ix, iy, iw, ih), (255, 224, 156), 0.12 * (1.0 - np.clip(d_glow, 0, 1)))

    # Crisp lattice muntins (finer at 2x)
    cols = max(3, int(iw // 10))
    rows = max(2, int(ih // 9))
    bar = 0.75 if cv.fine else 0.9
    for c in range(1, cols):
        lx = ix + c * iw / cols
        cv.put(cv.box(lx - bar * 0.5, iy, bar, ih), wood, 0.32)
    for r in range(1, rows):
        ly = iy + r * ih / rows
        cv.put(cv.box(ix, ly - bar * 0.5, iw, bar), wood, 0.36)
    cv.put(cv.box(ix - 0.8, iy - 0.8, iw + 1.6, 1.4), wood, 0.45)
    cv.put(cv.box(ix - 0.8, iy + ih - 0.6, iw + 1.6, 1.4), wood, 0.45)

    # Cedar kickboard base
    cv.beam(x0 + 4.5, y0 + h - 10, w - 9, 10, wood, -0.05, 0.3)
    if cv.fine:
        cv.grain(cv.box(x0 + 4.5, y0 + h - 10, w - 9, 10), "x", 0.16, 4, 12)


def _stone_toro(cv: Canvas, cx: float, floor_y: float) -> None:
    """Traditional stone garden lantern (tōrō) resting cleanly on the ground."""
    stone = rgb("22283e", "343d58", "4c587a", "6e7da2", "9db0d4")
    moss = rgb("1e4a3e", "2f6a4e", "529466")
    # Pedestal & shaft
    cv.beam(cx - 6, floor_y - 4, 12, 4, stone, 0.0, 0.45)
    cv.post(cx - 3, floor_y - 15, 6, 11, stone, 0.02, 0.45)
    cv.beam(cx - 5.5, floor_y - 16.5, 11, 2.2, stone, 0.1, 0.35)
    # Firebox chamber & glowing core
    cv.post(cx - 4.8, floor_y - 23.5, 9.6, 7.2, stone, 0.0, 0.4)
    cv.flat(cv.box(cx - 2.3, floor_y - 22, 4.6, 4.6), (255, 200, 106))
    cv.flat(cv.box(cx - 1.2, floor_y - 21, 2.4, 2.8), (255, 246, 210))
    # Upturned pagoda cap roof + finial jewel
    cap = [
        (cx - 8.5, floor_y - 23.2),
        (cx - 2.8, floor_y - 28.4),
        (cx + 2.8, floor_y - 28.4),
        (cx + 8.5, floor_y - 23.2),
    ]
    cv.put(cv.poly(cap), stone, 0.85 - 0.12 * (cv.y - (floor_y - 28.4)), 0.45)
    cv.ball(cx, floor_y - 29.8, 1.5, 1.8, stone, 0.3, 0.15)
    # Subtle moss tufts on pedestal & cap shoulder
    if cv.fine:
        cv.put(cv.disc(cx - 4.2, floor_y - 24.4, 2.0, 1.0), moss, 0.7)
        cv.put(cv.disc(cx + 3.6, floor_y - 4.0, 1.8, 0.9), moss, 0.6)


def _crystal_cluster(cv: Canvas, cx: float, base_y: float, ramp, flip: bool = False) -> None:
    """Faceted 5-tone crystal cluster rooted cleanly on cavern stone."""
    s = -1.0 if flip else 1.0
    shards = [
        (s * -7.5, 9.0, 2.4, -0.25),
        (s * 6.0, 12.0, 2.8, 0.22),
        (s * -1.2, 18.0, 3.6, 0.05),
    ]
    for dx, h, hw, tilt in shards:
        bx = cx + dx * 0.5
        tx, ty = cx + dx + tilt * h * 0.4, base_y - h
        left_f = cv.poly([(bx - hw, base_y), (bx - hw * 0.7, base_y - h * 0.55), (tx, ty), (bx, base_y)])
        right_f = cv.poly([(bx, base_y), (tx, ty), (bx + hw * 0.75, base_y - h * 0.5), (bx + hw, base_y)])
        cv.put(left_f, ramp, 0.88 - 0.32 * np.clip((cv.y - ty) / h, 0, 1), 0.35)
        cv.put(right_f, ramp, 0.48 - 0.28 * np.clip((cv.y - ty) / h, 0, 1), 0.35)
        # Crisp bright specular ridge down the facet spine
        ridge = (
            (np.abs((cv.x - bx) - (tx - bx) * np.clip((base_y - cv.y) / h, 0, 1)) < (0.45 if cv.fine else 0.6))
            & (cv.y >= ty + 0.5)
            & (cv.y <= base_y)
        )
        cv.flat(ridge, ramp[4])


def _brazier(cv: Canvas, cx: float, floor_y: float, bronze: bool = False) -> None:
    """Wrought-iron or bronze temple brazier tripod bowl."""
    metal = (
        rgb("2d1c18", "4c3024", "744a32", "a87448", "dcac70")
        if bronze
        else rgb("181b28", "2a3044", "424a66", "687498", "9ba8c8")
    )
    for dx in (-5.0, 5.0):
        cv.limb(((cx + dx, floor_y - 0.6), (cx + dx * 0.58, floor_y - 8.4)), (1.1, 1.0), metal, 0.4)
    cv.limb(((cx, floor_y - 0.6), (cx, floor_y - 8.4)), (0.9, 0.8), metal, 0.25, -0.1)
    bowl = cv.poly(
        [(cx - 7.4, floor_y - 13.4), (cx + 7.4, floor_y - 13.4), (cx + 4.4, floor_y - 8.0), (cx - 4.4, floor_y - 8.0)]
    )
    cv.put(bowl, metal, 0.78 - 0.1 * (cv.y - (floor_y - 13.4)) + 0.15 * np.sin((cv.x - cx) * 0.4), 0.45)
    cv.beam(cx - 8.0, floor_y - 14.2, 16.0, 1.8, metal, 0.15, 0.3)
    # Glowing coal bed
    cv.put(
        cv.box(cx - 4.4, floor_y - 14.8, 8.8, 1.6),
        rgb("8a221c", "d44824", "ff9c38"),
        0.5 + 0.4 * (1 - np.abs(cv.x - cx) / 5.0),
    )


def _temple_column(cv: Canvas, cx: float, y_top: float, y_bot: float) -> None:
    if y_bot <= y_top:
        return
    red = rgb("461622", "742230", "a8343a", "d04c46", "ea7462")
    gold = rgb("6a4420", "a47228", "d8a846", "f4d272")
    m = cv.post(cx - 4.2, y_top, 8.4, y_bot - y_top, red, 0.0, 0.45)
    cv.grain(m, "y", 0.14, int(cx), 16)
    cv.beam(cx - 4.8, y_top + 1.0, 9.6, 2.2, gold, 0.1, 0.3)
    cv.beam(cx - 4.8, y_bot - 4.0, 9.6, 2.2, gold, 0.05, 0.3)


def _pagoda_eave(cv: Canvas, x0: float, y_top: float, width: float) -> None:
    """Curved Kawarabuki slate pagoda roof with ribbed tile courses and gold finials."""
    slate = rgb("181528", "26223e", "383258", "524b78", "7a72a4")
    red = rgb("4a1824", "7c2432", "ae383c", "d45048")
    gold = rgb("704620", "aa7428", "e0ad48", "fae084")

    # Vermilion fascia beam beneath eave
    cv.beam(x0 - 4, y_top - 4.2, width + 8, 4.4, red, 0.02, 0.5)
    cx = x0 + width * 0.5
    half = width * 0.5 + 11.5
    u = np.clip(np.abs(cv.x - cx) / half, 0.0, 1.0)
    lift = 4.5 * u**3.2
    y_rel = cv.y + lift - (y_top - 12.0)
    # Tapered trapezoid roof body
    half_at_y = (width * 0.5 + 2.0) + 9.5 * np.clip(y_rel / 9.0, 0, 1)
    roof = (np.abs(cv.x - cx) <= half_at_y) & (y_rel >= 0.0) & (y_rel < 9.2)
    rib = np.abs(((cv.x - x0) / 5.5) % 1.0 - 0.5) * 2.0
    cv.put(roof, slate, 0.85 - 0.42 * rib - 0.14 * (y_rel / 9.2), 0.5)
    cv.blend(roof & (y_rel > 7.4), NIGHT, 0.35)
    # Pale specular ridge crowning the roof
    cv.put(roof & (y_rel < 1.5), slate, 0.96)
    # Gold corner ornaments on upturned tips
    for s in (-1, 1):
        cv.ball(cx + s * (half - 1.2), y_top - 10.6, 1.9, 1.6, gold, 0.3, 0.15)


# --- Arena 0: Moonlit Dojo --------------------------------------------------
def moonlit_dojo(cv: Canvas) -> None:
    air.gradient(
        cv,
        ((0, (7, 11, 28)), (82, (14, 24, 54)), (178, (26, 44, 82)), (STAGE_H, (16, 26, 48))),
        STAGE_H / (64 if cv.fine else 40),
    )
    cv.alpha[:] = 255

    # Calm distant stars
    n = noise(np.floor(cv.x / 2), np.floor(cv.y / 2), 1001)
    stars = (n > 0.992) & (cv.y < 126) & (cv.x > 16) & (cv.x < STAGE_W - 16)
    cv.flat(stars & ((cv.x % 2) < 1) & ((cv.y % 2) < 1), (222, 234, 255))

    # Huge serene full moon — calm dominant light source
    mx, my = wx(192), wy(54)
    _orb(cv, mx, my, 27.0, rgb("d6def2", "e8eef8", "f4f7fc", "ffffff"), (146, 188, 255), 118.0, 0.44)
    for dx, dy, rx, ry in ((7.5, -5.0, 6.2, 5.2), (-8.5, 6.0, 5.5, 4.6), (4.2, 9.5, 4.0, 3.2), (-2.0, -9.0, 3.6, 2.8)):
        cv.blend(cv.disc(mx + dx, my + dy, rx, ry), (190, 204, 230), 0.38)

    # Misty layered mountain ridges + distant pagoda silhouette
    _ridge(cv, wy(176), 28, 0.022, 0.8, rgb("121d38", "1a2a50", "283e6e", "3e5c94"), (76, 108, 158))
    _ridge(cv, wy(200), 22, 0.031, 2.5, rgb("0c152b", "12203e", "1c3058", "2b4474"), (56, 82, 124))
    px, py = wx(112), wy(155)
    far_pag = rgb("0e162c", "162242", "22325a")
    for tier in range(3):
        tw = 22.0 - tier * 5.0
        ty = py - tier * 8.0
        cv.put(cv.box(px - tw * 0.5 + 3, ty - 5, tw - 6, 6), far_pag, 0.4)
        cv.put(cv.poly([(px - tw * 0.5 - 2.5, ty - 4), (px, ty - 9), (px + tw * 0.5 + 2.5, ty - 4)]), far_pag, 0.7)
    cv.limb(((px, py - 24), (px, py - 32)), (0.7, 0.3), far_pag, 0.0, 0.4)

    # Quiet diagonal moonlight beams (soft, never loud)
    for bx, bw in ((wx(90), 46), (wx(176), 54), (wx(262), 42)):
        beam = cv.poly([(bx + 36, 0), (bx + 36 + bw, 0), (bx - 28 + bw, STAGE_H), (bx - 28, STAGE_H)])
        cv.blend(beam, (176, 212, 255), 0.032)
        inner = cv.poly([(bx + 46, 0), (bx + 26 + bw, 0), (bx - 18 + bw, STAGE_H), (bx - 18, STAGE_H)])
        cv.blend(inner, (196, 224, 255), 0.024)

    # Architecture anchored to arena geometry
    floor_y = wy(14 * TILE)
    ledge_y = wy(11 * TILE)
    _shoji_bay(cv, wx(3 * TILE + 2), ledge_y, 4 * TILE - 4, floor_y - ledge_y)
    _shoji_bay(cv, wx(17 * TILE + 2), ledge_y, 4 * TILE - 4, floor_y - ledge_y)
    _torii(cv, wx(12 * TILE), floor_y)
    _stone_toro(cv, wx(2 * TILE + 6), floor_y)
    _stone_toro(cv, wx(22 * TILE - 6), floor_y)

    # Calm low mist near floor edge
    mist_k = np.clip((cv.y - (floor_y - 24)) / 24.0, 0.0, 1.0) * 0.14
    cv.blend(cv.y >= floor_y - 24, (90, 128, 184), mist_k)

    _frame(cv, (10, 14, 28))


# --- Arena 1: Twin Pillars --------------------------------------------------
def twin_pillars(cv: Canvas) -> None:
    air.gradient(
        cv,
        ((0, (8, 7, 19)), (96, (15, 16, 36)), (192, (22, 24, 50)), (STAGE_H, (12, 13, 28))),
        STAGE_H / (64 if cv.fine else 40),
    )
    cv.alpha[:] = 255

    floor_y = wy(14 * TILE)
    ceil_y = wy(TILE)
    wall = rgb("0c0b1a", "16162c", "242444", "383a62", "585e90")
    glow_cyan = rgb("1e5d84", "38a4cc", "6ad8f0", "b8f4ff", "f2fdff")
    glow_ame = rgb("4c2478", "7f42b6", "b87ae8", "e4c4ff", "ffffff")

    # Background dressed cavern columns with subtle mortar courses (anchored at x=56, 192, 328)
    cols = (wx(56), wx(192), wx(328))
    for cx in cols:
        col = cv.box(cx - 18, ceil_y, 36, floor_y - ceil_y)
        cv.put(col, wall, 0.24 + 0.12 * np.sin((cv.x - cx + 18) / 36.0 * math.pi))
        cv.put(
            cv.box(cx - 14, ceil_y, 28, floor_y - ceil_y),
            wall,
            0.34 + 0.05 * noise(np.floor(cv.x / 12), np.floor(cv.y / 14), 17),
        )
        cv.blend(col & (((cv.y - ceil_y) % 14) < 0.7), NIGHT, 0.36)
        cv.blend(col & (np.abs(cv.x - cx + 14) < 0.8), (118, 178, 224), 0.20)
        # Carved column capitals where the vault ribs spring
        cv.beam(cx - 21, ceil_y + 34, 42, 6, wall, 0.14, 0.45)
        cv.beam(cx - 19, ceil_y + 40, 38, 3, wall, 0.04, 0.35)

    # Vaulted stone ribs springing cleanly from column to column
    for left_c, right_c in zip(cols, cols[1:]):
        acx = (left_c + right_c) * 0.5
        acy = ceil_y + 38.0
        rx = (right_c - left_c) * 0.5
        ry = 38.0
        d = np.hypot((cv.x - acx) / rx, (cv.y - acy) / ry)
        rib = (d >= 0.84) & (d <= 1.0) & (cv.y <= acy) & (cv.y >= ceil_y)
        cv.put(rib, wall, 0.50 + 0.26 * (1.0 - np.abs(d - 0.92) / 0.08))
        cv.flat(rib & (d <= 0.865), (92, 134, 178))

    # Hanging stalactites along ceiling
    for sx in range(int(wx(22)), int(wx(362)), 14):
        sh = 8.0 + 16.0 * float(noise(np.array(sx), np.array(3), 2002))
        sw = 3.0 + 2.5 * float(noise(np.array(sx), np.array(7), 2002))
        st = cv.poly([(sx - sw, ceil_y), (sx + sw, ceil_y), (sx, ceil_y + sh)])
        cv.put(st, wall, 0.32 + 0.28 * (cv.x < sx), 0.2)

    # Central glowing Crystal Sanctum archway — strong calm focal light!
    center_x = wx(12 * TILE)
    arch_y = wy(8 * TILE)
    cv.put(cv.box(center_x - 46, arch_y, 92, floor_y - arch_y), wall, 0.40, 0.4)
    cv.blend(cv.box(center_x - 46, arch_y, 92, floor_y - arch_y) & ((cv.y % 12) < 0.7), NIGHT, 0.35)
    inner_arch = cv.box(center_x - 34, arch_y + 20, 68, floor_y - (arch_y + 20)) | cv.disc(
        center_x, arch_y + 20, 34, 24
    )
    # Calm pearl-cyan sanctuary radiance inside the recess
    gy = arch_y + 38.0
    air.glow(cv, center_x, gy, 134.0, (98, 214, 248), 0.40, 1.55)
    d_in = np.hypot((cv.x - center_x) / 36.0, (cv.y - gy) / 52.0)
    cv.put(inner_arch, rgb("0c2038", "1a4a6e", "3282a6", "6cc6de", "bef0fa"), 0.92 - 0.74 * np.clip(d_in, 0, 1))
    # Carved stone ring framing the recess
    rd = np.hypot((cv.x - center_x) / 37.0, (cv.y - (arch_y + 20)) / 27.0)
    cv.put((rd >= 0.88) & (rd <= 1.05) & (cv.y <= arch_y + 20), wall, 0.68, 0.35)
    # Quiet luminous floating sanctum crystal spire inside the arched pool of light
    _orb(cv, center_x, gy - 2, 11.5, glow_cyan[2:], (138, 236, 255), 62.0, 0.44)
    sig = np.hypot(cv.x - center_x, cv.y - (gy - 2))
    cv.flat((sig >= 19.0) & (sig < 20.1), (186, 242, 255))
    spire_l = cv.poly([(center_x, gy - 19), (center_x - 6.5, gy - 2), (center_x, gy + 15)])
    spire_r = cv.poly([(center_x, gy - 19), (center_x + 6.5, gy - 2), (center_x, gy + 15)])
    cv.put(spire_l, rgb("66d2ea", "b8f4ff", "f4feff"), 0.90)
    cv.put(spire_r, rgb("3ca8cc", "78dcf0", "ccf8ff"), 0.65)

    # Crystal clusters rooted at floor corners & pillar caps
    _crystal_cluster(cv, wx(2 * TILE + 4), floor_y, glow_cyan, flip=False)
    _crystal_cluster(cv, wx(22 * TILE - 4), floor_y, glow_cyan, flip=True)
    _crystal_cluster(cv, wx(7.5 * TILE), wy(8 * TILE), glow_ame, flip=False)
    _crystal_cluster(cv, wx(16.5 * TILE), wy(8 * TILE), glow_ame, flip=True)

    # Wrought-iron braziers flanking central dais & high perches
    _brazier(cv, wx(9 * TILE + 4), floor_y, bronze=False)
    _brazier(cv, wx(15 * TILE - 4), floor_y, bronze=False)
    _brazier(cv, wx(3.5 * TILE), wy(5 * TILE), bronze=False)
    _brazier(cv, wx(20.5 * TILE), wy(5 * TILE), bronze=False)

    # Subtle bioluminescent mist hugging floor (keeps dark ninja silhouettes readable)
    mist_k = np.clip((cv.y - (floor_y - 36)) / 36.0, 0.0, 1.0) * 0.28
    cv.blend(cv.y >= floor_y - 36, (82, 146, 192), mist_k)

    _frame(cv, (8, 7, 16))


# --- Arena 2: Sky Pagoda ----------------------------------------------------
def _paste_cloud_bank(cv: Canvas, layer: int, foot_y: float, shift: int) -> None:
    root = HIGH if cv.fine else LOW
    path = os.path.join(root, "parallax", "dusk", f"{layer}.png")
    if not os.path.isfile(path):
        return
    bank = Image.open(path).convert("RGBA")
    arr = np.asarray(bank, dtype=np.uint8)
    bh, bw = arr.shape[:2]
    scale = 2 if cv.fine else 1
    # Place along bottom edge of `foot_y`, seamlessly tiling horizontally
    fy = round(wy(foot_y) * scale)
    y0 = max(0, fy - bh)
    sh, sw = cv.alpha.shape
    y1 = min(sh, fy)
    if y0 >= y1:
        return
    src_y0 = bh - (fy - y0)
    src_y1 = src_y0 + (y1 - y0)
    for x_start in range(-shift * scale, sw, bw):
        dx0 = max(0, x_start)
        dx1 = min(sw, x_start + bw)
        if dx0 >= dx1:
            continue
        sx0 = dx0 - x_start
        sx1 = sx0 + (dx1 - dx0)
        part = arr[src_y0:src_y1, sx0:sx1]
        a = part[..., 3] > 20
        cv.rgb[y0:y1, dx0:dx1][a] = part[..., :3][a]
        cv.alpha[y0:y1, dx0:dx1][a] = 255


def sky_pagoda(cv: Canvas) -> None:
    air.gradient(
        cv,
        (
            (0, (30, 16, 54)),
            (62, (86, 30, 70)),
            (132, (176, 62, 66)),
            (194, (238, 134, 72)),
            (STAGE_H, (254, 204, 122)),
        ),
        STAGE_H / (64 if cv.fine else 40),
    )
    cv.alpha[:] = 255

    # Massive calm sunset disc crowning the pagoda
    sx, sy = wx(192), wy(84)
    _orb(cv, sx, sy, 40.0, rgb("ffc268", "ffd684", "ffeab2", "fff8dc"), (255, 168, 92), 156.0, 0.52)
    # Soft sunset cloud bands across the lower disc
    cv.flat(cv.box(sx - 34, sy + 16, 68, 2.0) & (np.hypot(cv.x - sx, cv.y - sy) <= 39.5), (244, 152, 88))
    cv.flat(cv.box(sx - 26, sy + 24, 52, 2.0) & (np.hypot(cv.x - sx, cv.y - sy) <= 39.5), (228, 118, 76))

    # Distant silhouetted peaks above the dusk cloud sea
    _ridge(cv, wy(204), 22, 0.019, 1.2, rgb("421c38", "562444", "6e3050", "8c4260"), (236, 138, 92))
    _ridge(cv, wy(218), 12, 0.029, 3.4, rgb("2e142a", "401c34", "542642", "6c344c"), (194, 96, 78))

    # True 1x/2x dusk sea of clouds pushed low so the giant sunset reigns over calm open sky
    _paste_cloud_bank(cv, 1, 314, 70)
    _paste_cloud_bank(cv, 3, 330, 210)
    # Soft haze melting the cloud foot into the warm dusk floor
    mist_k = np.clip((cv.y - (wy(14 * TILE) - 34)) / 34.0, 0.0, 1.0) * 0.20
    cv.blend(cv.y >= wy(14 * TILE) - 34, (66, 26, 48), mist_k)

    floor_y = wy(14 * TILE)
    step_y = wy(11 * TILE)
    mid_y = wy(8 * TILE)
    eave_y = wy(5 * TILE)

    # Pagoda vermilion columns connecting terraces cleanly down to the floor
    _temple_column(cv, wx(9 * TILE), mid_y + TILE, floor_y)
    _temple_column(cv, wx(15 * TILE), mid_y + TILE, floor_y)
    # Crossbeam & ornamental crimson rail under central terrace
    rail_y = mid_y + TILE + 8
    cv.beam(wx(9 * TILE), rail_y, 6 * TILE, 4.0, rgb("4a1824", "7c2432", "ae383c", "d45048"), 0.05, 0.4)
    cv.beam(wx(9 * TILE), rail_y - 0.8, 6 * TILE, 1.2, rgb("9a6a26", "e0ad48", "fae084"), 0.1)

    _temple_column(cv, wx(5 * TILE), step_y + TILE, floor_y)
    _temple_column(cv, wx(19 * TILE), step_y + TILE, floor_y)
    _temple_column(cv, wx(4.5 * TILE), eave_y + TILE, step_y)
    _temple_column(cv, wx(19.5 * TILE), eave_y + TILE, step_y)

    # Upturned Kawarabuki pagoda roofs crowning upper eaves & central terrace
    _pagoda_eave(cv, wx(3 * TILE), eave_y, 4 * TILE)
    _pagoda_eave(cv, wx(17 * TILE), eave_y, 4 * TILE)
    _pagoda_eave(cv, wx(8 * TILE), mid_y, 8 * TILE)

    # Bronze temple braziers on lower side steps & floor flanks
    _brazier(cv, wx(6.5 * TILE), step_y, bronze=True)
    _brazier(cv, wx(17.5 * TILE), step_y, bronze=True)
    _brazier(cv, wx(2.5 * TILE), floor_y, bronze=True)
    _brazier(cv, wx(21.5 * TILE), floor_y, bronze=True)

    _frame(cv, (24, 14, 34))


ARENAS = (moonlit_dojo, twin_pillars, sky_pagoda)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="write a 2x contact sheet of all three arenas")
    args = ap.parse_args()
    for i, draw in enumerate(ARENAS):
        save(f"duel/arena_{i}/backdrop.png", STAGE_W, STAGE_H, draw)
    if args.preview:
        sheet = Image.new("RGB", (STAGE_W * 2, STAGE_H * 2 * len(ARENAS)))
        for i in range(len(ARENAS)):
            img = Image.open(os.path.join(HIGH, f"duel/arena_{i}/backdrop.png")).convert("RGB")
            sheet.paste(img, (0, i * STAGE_H * 2))
        sheet.save(args.preview)
    print(f"drawn {len(ARENAS)} duel arenas at 1x and 2x")


if __name__ == "__main__":
    main()
