"""The hall of the Stone King (scripts/guardians/king.py): a throne hall that the sand has reached.

He is too large for it. He sits behind its back wall and looks in through the opening
between two lotus columns. In the niches beside them stand the guards who were buried
with him; over the roof winged lions keep watch.

    king_hall   back (320x160, the wall at the back) and front (544x288: roof, walls, floor)
    oil_lamp    a bowl on three chains, dark, lit, and with ghost light
    king_gate   a leaf of the gates

Usage:
    python tools/gen_king_hall.py [--preview /path/to/hall.png]
"""

from __future__ import annotations

import argparse
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools.art_canvas import HIGH, NIGHT, Canvas, mix, noise, rgb, save  # noqa: E402
from tools.gen_boss_art import GHOST_FIRE, flame  # noqa: E402
from tools.gen_king_art import CORAL, GOLD, LAPIS, SAND, chips  # noqa: E402
from tools.gen_shadow_hall import AIR_H, AIR_W, FLOOR, HALL_H, HALL_W, LEFT, TOP, blocks  # noqa: E402

OPEN = (58, 4, 262, 112)  # the opening he looks in through: left, top, right, sill
SILL = 112

STONE = rgb("5c3a34", "8a5c44", "b4845a", "d8ac74", "f2d098", "fff0c8")
WALL = rgb("4c302e", "6c463c", "8c624c", "ac8060", "cca07a")
SLAB = rgb("7c5846", "967050", "b08a66", "c4a07a", "e0c49c")
DARK = rgb("2c1a26", "44282e", "5c3a38", "7c5446")
JADE = rgb("1c4844", "2c7064", "4ca084", "8cd0a4", "d4f4cc")
FIRE = rgb("d85c28", "ffa040", "ffd870", "fffadc")


def opening(cv: Canvas) -> np.ndarray:
    x0, y0, x1, y1 = OPEN
    return cv.box(x0, y0, x1 - x0, y1 - y0)


def column(cv: Canvas, x: float, top: float, foot: float, half: float) -> None:
    """A bundle of papyrus in stone, painted: leaves at its foot, bands, an open flower on top."""
    high = foot - top
    m = cv.box(x - half, top + 20, 2 * half, high - 26)
    u = (cv.x - x) / half
    cv.put(m, STONE, 0.66 + 0.12 * u - 0.34 * np.abs(u) ** 2.4, 0.6)
    cv.blend(m & (np.abs(np.abs(u) - 0.36) < 0.05), NIGHT, 0.4)
    chips(cv, m, STONE, 41, 0.08)
    rings = ((top + 22, 3, GOLD), (top + 25, 5, LAPIS), (top + 30, 3, GOLD), (top + 33, 4, CORAL),
             (foot - 30, 3, GOLD), (foot - 27, 4, LAPIS))  # fmt: skip
    for k, (y, tall, ramp) in enumerate(rings):
        band = cv.box(x - half - 0.5, y, 2 * half + 1, tall)
        cv.put(band, ramp, 0.66 + 0.12 * u - 0.36 * np.abs(u) ** 2.4 - 0.04 * (cv.y - y))
        if k in (1, 3, 5):
            cv.blend(band & (np.mod(cv.x - x + 40, 4) < 0.8), NIGHT, 0.4)
    for k in range(-2, 3):  # leaves round the foot
        bx = x + k * half * 0.45
        leaf = cv.poly([(bx - half * 0.3, foot - 6), (bx, foot - 21 + abs(k) * 2), (bx + half * 0.3, foot - 6)])
        cv.put(leaf, JADE, 0.6 + 0.1 * k - 0.02 * (cv.y - foot + 14), 0.4)
    cv.beam(x - half - 4, foot - 6, 2 * half + 8, 6, STONE, 0.05, 0.5)
    # The flower
    t = np.clip((cv.y - top - 4) / 18, 0, 1)
    wide = half + 8 * (1 - t) ** 1.7
    bell = (np.abs(cv.x - x) < wide) & (cv.y > top + 4) & (cv.y < top + 22)
    v = (cv.x - x) / wide
    cv.put(bell, JADE, 0.6 + 0.14 * v - 0.3 * np.abs(v) ** 2, 0.5)
    for k in range(7):
        a = (k - 3) / 3.4
        edge = np.abs(v - a * (0.7 + 0.3 * (1 - t))) < 0.05
        cv.blend(bell & edge, JADE[-1], 0.5)
    cv.put(bell & (cv.y < top + 7), GOLD, 0.7 + 0.1 * v)
    cv.beam(x - half - 5, top - 2, 2 * half + 10, 6, STONE, 0.1, 0.5)


def guard(cv: Canvas, x: float, y: float, side: int) -> None:
    """A warrior of gilded clay, as tall as the niche, his spear upright; he looks toward the king."""
    clay = rgb("5c3430", "8c5440", "bc8054", "e4b074", "ffdc9c")
    cv.beam(x - 15, y - 6, 30, 6, STONE, 0.0, 0.5)
    for s in (-1, 1):
        cv.post(x + s * 5 - 3.4, y - 24, 6.8, 18, clay, 0.0, 0.4)
    cv.put(cv.poly([(x - 10, y - 38), (x + 10, y - 38), (x + 12, y - 21), (x - 12, y - 21)]), LAPIS,
           0.62 - 0.02 * (cv.y - y + 38) - 0.01 * side * (cv.x - x), 0.5)  # fmt: skip
    for k in range(-2, 3):
        cv.blend(cv.box(x + k * 4.4 - 0.4, y - 37, 0.8, 16), GOLD[3], 0.7)
    cv.put(cv.poly([(x - 11, y - 54), (x + 11, y - 54), (x + 9, y - 37), (x - 9, y - 37)]), clay,
           0.7 - 0.02 * (cv.y - y + 54) + 0.014 * (cv.x - x), 0.5)  # fmt: skip
    cv.beam(x - 10, y - 40, 20, 3, GOLD, 0.0, 0.4)
    d = np.hypot(cv.x - x, (cv.y - y + 56) * 1.5)
    cv.put((d < 12) & (cv.y > y - 55), GOLD, 0.8 - 0.04 * d, 0.4)
    cv.put((d < 8) & (cv.y > y - 55), LAPIS, 0.6)
    cv.ball(x, y - 62, 6.4, 7.4, clay, 0.5)
    cloth = (np.hypot((cv.x - x) / 9.4, (cv.y - y + 62) / 10) < 1) & ((cv.y < y - 64) | (np.abs(cv.x - x) > 5.4))
    cv.put(cloth, LAPIS, 0.56 - 0.02 * (cv.y - y + 62), 0.4)
    cv.blend(cloth & (np.mod(cv.y + np.abs(cv.x - x) * 0.5, 3) < 1.1), GOLD[3], 0.8)
    for s in (-1, 1):
        cv.flat(cv.box(x + s * 2.6 + side * 0.6 - 1, y - 62.6, 2, 1.1), (40, 16, 30))
    px = x - side * 15
    cv.post(px - 1.2, y - 76, 2.4, 70, rgb("442428", "74483a", "a87850"), 0.0, 0.4)
    cv.put(
        cv.poly([(px, y - 88), (px + 4, y - 78), (px, y - 73), (px - 4, y - 78)]), GOLD, 0.6 + 0.08 * (cv.x - px), 0.4
    )
    cv.limb(((x - side * 10, y - 51), (x - side * 15, y - 42), (px, y - 45)), (3.2, 2.8, 2.4), clay, 0.5)
    cv.limb(((x + side * 10, y - 51), (x + side * 13, y - 42), (x + side * 7, y - 36)), (3.2, 2.8, 2.4), clay, 0.5)


def glyphs(cv: Canvas, x: float, y: float, rows: int, seed: int, ink, size: float = 7.0) -> None:
    """A column of carved signs; none of them says anything."""
    for k in range(rows):
        cy = y + k * size * 1.24
        kind = (seed * 3 + k * 5) % 6
        h = size / 2
        if kind == 0:
            d = np.hypot(cv.x - x, cv.y - cy)
            m = (d < h * 0.8) & (d > h * 0.42) | (d < h * 0.2)
        elif kind == 1:
            m = (np.abs(cv.y - cy - 1.1 * np.sin((cv.x - x) * 1.9)) < 0.6) & (np.abs(cv.x - x) < h)
        elif kind == 2:
            m = cv.poly([(x - h * 0.8, cy + h * 0.7), (x, cy - h * 0.8), (x + h * 0.8, cy + h * 0.7)])
        elif kind == 3:
            m = (np.abs(cv.x - x) < 0.6) & (np.abs(cv.y - cy) < h * 0.9) | (np.abs(cv.y - cy + 1) < 0.6) & (
                np.abs(cv.x - x) < h * 0.7
            )
        elif kind == 4:
            m = (np.hypot((cv.x - x) / h, (cv.y - cy) / (h * 0.5)) < 1) & (np.hypot(cv.x - x, cv.y - cy) > h * 0.24)
        else:
            m = (np.abs(cv.x - x) < h * 0.8) & (np.abs(cv.y - cy) < h * 0.7) & (np.mod(cv.x - x + 20, 2.4) < 1.1)
        cv.blend(m, ink, 0.6)


def back(cv: Canvas) -> None:
    wall = cv.box(0, 0, AIR_W, AIR_H)
    blocks(cv, wall, WALL, 34, 14, 11, 0.56)
    for s, x in ((1, 21), (-1, 299)):  # the niches
        m = cv.poly([(x - 19, SILL), (x - 16, 22), (x - 11, 16), (x + 11, 16), (x + 16, 22), (x + 19, SILL)])
        edge = cv.poly([(x - 23, SILL), (x - 20, 20), (x - 13, 11), (x + 13, 11), (x + 20, 20), (x + 23, SILL)]) & ~m
        cv.put(edge, STONE, 0.62 - 0.002 * cv.y, 0.4)
        cv.put(m, DARK, 0.7 - 0.004 * (cv.y - 20))
        glyphs(cv, x + s * 11, 30, 4, 3 + s, WALL[4], 6)
        guard(cv, x, SILL, s)
    cv.alpha[opening(cv)] = 0
    for x in (OPEN[0] - 1, OPEN[2] + 1):
        column(cv, x, 0, SILL, 9)
    # The low wall he looks over: smooth slabs, nothing on them. This is what the fight stands before
    low = cv.box(0, SILL + 4, AIR_W, 44)
    n = np.floor((cv.x + 20) / 40)
    cv.put(low, SLAB, 0.64 + 0.05 * (noise(n, n * 0, 3) - 0.5) - 0.0016 * (cv.y - 116), 0.4)
    cv.blend(low & ((cv.x + 20) % 40 < 0.8), NIGHT, 0.2)
    drift = AIR_H - 4 - 3.0 * np.abs(np.sin(cv.x * 0.021 + 0.7)) - 1.2 * np.sin(cv.x * 0.09)
    cv.put(low & (cv.y > drift), SAND, 0.6 - 0.05 * (cv.y - drift))  # sand, blown against its foot
    cv.beam(0, SILL, AIR_W, 5, STONE, 0.0, 0.5)
    cv.blend(cv.box(0, SILL + 5, AIR_W, 1.6), NIGHT, 0.34)
    cv.put(cv.box(0, 157, AIR_W, 3), SAND, 0.4)
    # Shade under the roof; the light comes in with the land
    shade = (wall & (cv.y < SILL)) & (cv.alpha > 0)
    cv.blend(shade, NIGHT, np.clip(0.4 - cv.y / 90, 0, 0.4))
    side = np.minimum(cv.x, AIR_W - cv.x)
    cv.blend(wall, NIGHT, np.clip(0.24 - side / 130, 0, 0.24))


# --- roof, walls and floor ---------------------------------------------------------------------
def lion(cv: Canvas, x: float, y: float, s: int) -> None:
    """A winged lion at rest on the roof, a king's head-cloth on it; looks outward (s)."""
    st = STONE
    cv.beam(x - 31, y - 5, 62, 5, st, 0.05, 0.5)
    cv.limb(((x - s * 24, y - 12), (x - s * 6, y - 15), (x + s * 10, y - 17)), (8, 7.6, 8), st, 0.5)
    cv.limb(((x - s * 21, y - 8), (x - s * 12, y - 7), (x - s * 7, y - 6.4)), (4.6, 3, 2.2), st, 0.5)
    cv.limb(((x + s * 11, y - 9), (x + s * 20, y - 7), (x + s * 29, y - 7)), (3.6, 2.8, 2.6), st, 0.5, 0.1)
    cv.limb(((x - s * 30, y - 9), (x - s * 35, y - 16), (x - s * 31, y - 22)), (1.3, 1.2, 1.9), st, 0.4)
    for k in range(5):  # the wing
        tip = (x - s * (27 - k * 5.4), y - 41 + k * 2.6)
        cv.limb(((x + s * (4 - k), y - 20), ((x + tip[0]) / 2 + s * 1, y - 34 + k * 2), tip), (3, 2.6, 0.8),
                (GOLD, LAPIS)[k % 2], 0.45, 0.04)  # fmt: skip
    hx, hy = x + s * 15, y - 29
    cloth = [(hx - 9.4, hy + 9), (hx - 8, hy - 7), (hx, hy - 10.6), (hx + 8, hy - 7), (hx + 9.4, hy + 9)]
    m = cv.poly(cloth)
    cv.put(m, GOLD, 0.66 - 0.02 * (cv.y - hy), 0.5)
    cv.put(m & (np.mod(cv.y + 0.4 * np.abs(cv.x - hx), 4) < 1.8), LAPIS, 0.6)
    cv.ball(hx + s * 2, hy, 5.6, 7.2, st, 0.5, 0.05)
    cv.flat(cv.box(hx + s * 4 - 1.2, hy - 1.6, 2.4, 1.3), (44, 18, 30))
    cv.blend(cv.box(hx + s * 3.6 - 1.6, hy + 3.4, 3.2, 0.8), NIGHT, 0.6)
    cv.limb(((hx + s * 3, hy + 7), (hx + s * 3.6, hy + 12)), (1.4, 1.0), LAPIS, 0.3)


def front(cv: Canvas) -> None:
    mid = HALL_W / 2
    # Obelisks behind the roof, one of them broken
    for x, top in ((mid - 128, 4), (mid + 128, 30)):
        m = cv.poly([(x - 5, top + 9), (x + 5, top + 9), (x + 8, 84), (x - 8, 84)])
        cv.put(m, STONE, 0.56 + 0.04 * (cv.x - x), 0.5)
        cv.blend(m & (cv.x < x - 0.6), NIGHT, 0.2)
        glyphs(cv, x, top + 18, 6 if top < 20 else 4, 2 if top < 20 else 5, NIGHT, 6)
        if top < 20:
            cv.put(cv.poly([(x - 5, 13), (x, 3), (x + 5, 13)]), GOLD, 0.6 + 0.1 * (cv.x - x), 0.4)
        else:
            cv.put(
                cv.poly([(x - 6, top + 12), (x - 5, top + 2), (x - 1, top + 7), (x + 2, top), (x + 6, top + 11)]),
                STONE,
                0.7,
            )
    # The roof in three steps, each with a hollow cornice
    for half, top, tall, seed in ((88, 42, 24, 1), (146, 62, 24, 2), (202, 82, 24, 3)):
        m = cv.poly(
            [(mid - half, top + tall), (mid - half + 5, top + 8), (mid + half - 5, top + 8), (mid + half, top + tall)]
        )
        blocks(cv, m, STONE, 26, 8, seed + 20, 0.52)
        cv.blend(m, NIGHT, np.clip(0.02 * (cv.y - top - 8), 0, 0.3))
        flare = 7 * (1 - np.clip((cv.y - top) / 9, 0, 1)) ** 2
        lip = (np.abs(cv.x - mid) < half - 5 + flare) & (cv.y >= top) & (cv.y < top + 9)
        cv.put(lip, STONE, 0.92 - 0.06 * (cv.y - top), 0.5)
        reed = np.mod(cv.x - mid + 400, 7)
        for k, ramp in enumerate((LAPIS, CORAL, JADE)):  # painted reeds
            part = np.mod(np.floor((cv.x - mid + 400) / 7), 3) == k
            cv.put(
                lip & part & (reed > 1.4) & (cv.y > top + 2.4) & (cv.y < top + 7.6), ramp, 0.76 - 0.06 * (cv.y - top)
            )
        cv.beam(mid - half + 3, top + 8.4, 2 * half - 6, 2.6, GOLD, 0.0, 0.4)
    chipsy = noise(cv.x * 0.1, cv.y * 0.1, 5)
    cv.blend((cv.y > 50) & (chipsy > 0.9), NIGHT, 0.12)
    for s in (-1, 1):
        lion(cv, mid + s * 172, 82, s)
        # Sand that has come to lie on the steps, and runs off them
        for x0, y0, long in ((mid + s * 112, 62, 34), (mid + s * 70, 42, 22)):
            t = np.minimum(np.abs(cv.x - x0) / long, 1)
            heap = (t < 1) & (cv.y > y0 - 6 * (1 - t) ** 1.4) & (cv.y < y0 + 1)
            cv.put(heap, SAND, 0.84 - 0.06 * (cv.y - y0 + 6), 0.3)
    for x, y0, y1 in ((mid - 84, 66, 82), (mid + 139, 86, 103), (mid - 190, 88, 103)):
        cv.put((np.abs(cv.x - x - 0.6 * np.sin(cv.y)) < 1.3) & (cv.y > y0) & (cv.y < y1), SAND, 0.8)
    # A winged sun over the door, the king's sign in it
    for s in (-1, 1):
        for row, (long, ramp) in enumerate(((62, LAPIS), (49, GOLD), (36, CORAL))):
            u = (cv.x - mid) * s / long
            y0 = 62 + row * 7
            wing = (u > 0) & (u < 1) & (cv.y > y0 - 5 * np.sin(np.clip(u, 0, 1) * 2.4)) & (cv.y < y0 + 8 - 5 * u**2)
            cv.put(wing, ramp, 0.74 - 0.05 * (cv.y - y0) - 0.1 * u, 0.45)
            cv.blend(wing & (np.mod((cv.x - mid) * s + (cv.y - y0) * 0.6, 7) < 0.9), NIGHT, 0.5)
    d = np.hypot(cv.x - mid, cv.y - 73)
    cv.put(d < 20, GOLD, 0.74 - 0.02 * (cv.y - 73) + 0.008 * (cv.x - mid), 0.6)
    cv.put(d < 16.4, rgb("7c1c30", "a82c34", "d04c3c"), 0.6 - 0.02 * (cv.y - 73), 0.4)
    from tools.gen_hall_art import write

    write(cv, "king", mid - 10.5, 62.4, 21, GOLD[4], 0.72)
    # The beam
    cv.beam(LEFT - 36, TOP - 9, AIR_W + 72, 9, STONE, 0.05, 0.5)
    for k, x in enumerate(np.arange(LEFT - 30, LEFT + AIR_W + 30, 12.0)):
        cv.put(cv.box(x, TOP - 7, 8, 5), (LAPIS, GOLD, CORAL, GOLD)[k % 4], 0.74 - 0.1 * (cv.y - TOP + 7))
    # Walls: blocks, a painted column on each
    for s, x0 in ((-1, LEFT - 32), (1, LEFT + AIR_W)):
        m = cv.box(x0, TOP, 32, FLOOR - 48 - TOP)
        blocks(cv, m, STONE, 18, 12, 9 + s, 0.5)
        column(cv, x0 + 16, TOP + 2, FLOOR - 52, 8)
        cv.beam(x0 - 3, FLOOR - 52, 38, 6, STONE, 0.12, 0.5)
        for x in (x0 + 4, x0 + 16, x0 + 28):
            cv.ball(x, FLOOR - 49, 1.6, 1.6, GOLD, 0.4)
    # The floor: slabs, sand between and on them
    slabs = cv.box(LEFT - 32, FLOOR, AIR_W + 64, 16)
    n = np.floor((cv.x - LEFT) / 40)
    cv.put(slabs, STONE, 0.62 + 0.08 * (noise(n, n * 0, 4) - 0.5) - (cv.y > FLOOR + 7) * 0.24)
    cv.put(cv.box(LEFT - 32, FLOOR, AIR_W + 64, 1.5), STONE, 0.94)
    cv.blend(slabs & ((cv.x - LEFT) % 40 < 1), NIGHT, 0.5)
    cv.blend(slabs & (np.abs(cv.y - FLOOR - 7.5) < 0.5), NIGHT, 0.5)
    cover = FLOOR + 3.4 + 2.2 * np.sin(cv.x * 0.05) + 1.2 * np.sin(cv.x * 0.17 + 1)
    cv.put(slabs & (cv.y > FLOOR) & (cv.y < cover), SAND, 0.9 - 0.08 * (cv.y - FLOOR))
    for k, x in enumerate((LEFT + 46, LEFT + 167, LEFT + 281)):  # a coin lost in it, a shard
        cv.ball(x, FLOOR + 10, 2, 1.6, GOLD, 0.4)
        cv.put(
            cv.poly([(x + 7, FLOOR + 12), (x + 10, FLOOR + 8), (x + 13, FLOOR + 12)]), (LAPIS, CORAL, JADE)[k], 0.6, 0.4
        )
    cv.rim(NIGHT, 0.5)
    cv.alpha[cv.box(LEFT, TOP, AIR_W, AIR_H)] = 0
    cv.alpha[cv.box(LEFT - 32, FLOOR - 46, 32, 46) | cv.box(LEFT + AIR_W, FLOOR - 46, 32, 46)] = 0


LAMP_W, LAMP_H = 24, 38


def lamp(cv: Canvas, look: int) -> None:
    """A bowl of oil on three chains."""
    bronze = (mix(GOLD, NIGHT, 0.45), GOLD, rgb("3c2448", "684878", "a080b4", "dcc4ec"))[look]
    for x in (4, 12, 20):
        cv.limb(((12, 1), (x, 24)), (0.6, 0.6), bronze, 0.0)
        if cv.fine:
            cv.blend(cv.box(0, 0, 24, 24) & (np.mod(cv.y, 3) < 0.8), NIGHT, 0.5)
    if look:
        flame(cv, 12, 26, 5.4, 15, look, FIRE if look == 1 else GHOST_FIRE, 0)
    bowl = (np.hypot((cv.x - 12) / 10, (cv.y - 24) / 9) < 1) & (cv.y > 24)
    cv.put(bowl, bronze, 0.72 - 0.05 * (cv.y - 24) + 0.014 * (cv.x - 12), 0.4)
    cv.beam(1, 23, 22, 2.6, bronze, 0.05, 0.4)
    cv.ball(12, 34.4, 2, 2, LAPIS, 0.4)
    cv.rim(NIGHT, 0.4 if look == 0 else 0.2)


def gate(cv: Canvas) -> None:
    """A leaf of the gates: a slab of stone with a false door carved in it; 16x48."""
    m = cv.box(0, 0, 16, 48)
    cv.put(m, STONE, 0.62 - 0.004 * cv.y)
    chips(cv, m, STONE, 51)
    for k in range(3):
        frame = cv.box(2 + k * 1.8, 8 + k * 3, 12 - k * 3.6, 40)
        cv.put(frame, STONE, 0.5 - 0.1 * k, 0.5)
    cv.beam(0, 2, 16, 5, GOLD, 0.0, 0.5)
    for x in (3, 8, 13):
        cv.ball(x, 4.4, 1.5, 1.5, (LAPIS, CORAL, LAPIS)[x // 5], 0.4)
    glyphs(cv, 8, 20, 3, 7, GOLD[3], 5)
    cv.blend(cv.box(0, 0, 1, 48) | cv.box(15, 0, 1, 48), NIGHT, 0.5)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="write the hall as it stands, the king in it")
    args = ap.parse_args()
    save("entities/boss/king_hall/back.png", AIR_W, AIR_H, back)
    save("entities/boss/king_hall/front.png", HALL_W, HALL_H, front)
    for look in range(3):
        save(f"entities/boss/oil_lamp/{look}.png", LAMP_W, LAMP_H, lambda cv, k=look: lamp(cv, k))
    save("entities/boss/king_gate/0.png", 16, 48, gate)
    if args.preview:
        out = Image.new("RGB", (HALL_W * 2, HALL_H * 2), (160, 204, 214))

        def paste(name: str, x: float, y: float, box=None, flip=False) -> None:
            img = Image.open(os.path.join(HIGH, "entities/boss", name + ".png")).convert("RGBA")
            img = img.crop(box) if box else img
            img = img.transpose(Image.FLIP_LEFT_RIGHT) if flip else img
            out.paste(img, (round(x * 2), round(y * 2)), img)

        for name in ("sky", "far", "birds", "city", "dunes", "beads"):
            paste(f"king_hall/view_{name}", LEFT + 58, TOP + 4, (218 * 2, 0, 422 * 2, 216))
        paste("king_hall/back", LEFT, TOP)
        paste("king_body/0", LEFT + 76, TOP + 72, (0, 0, 336, 80))
        paste("king_warden/idle/0", LEFT + 124, TOP - 10)
        paste("king_crown/0", LEFT + 128, TOP - 11)
        for x, flip in ((70, False), (250, True)):
            for k in range(2):
                paste("king_arm/0", LEFT + x + (k - 0.5) * 12 * (-1 if flip else 1) - 14, TOP + 82 + 0 * k, None, flip)
            paste("king_hand/1", LEFT + x - 32, TOP + 74, None, flip)
        paste("king_hall/front", 0, 0)
        for i, x in enumerate((20, 46, 76, 244, 274, 300)):
            paste(f"oil_lamp/{(1, 2, 0)[i % 3]}", LEFT + x - 12, TOP + 1)
        for x in (LEFT - 16, LEFT + AIR_W):
            paste("king_gate/0", x, FLOOR - 48)
        out.save(args.preview)
    print("the throne hall is drawn")


if __name__ == "__main__":
    main()
