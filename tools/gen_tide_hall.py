"""The hall of the Tidebound (scripts/guardians/tide.py): a shrine below the tide line.

A war junk that the sea set down keel up is its roof, a stone arch its window. Left the
helmets of those who went down with her, right the drum that calls the tide. Everything
is worn, and dark with weed up to where the water stands when it is in.

    tide_hall   back (320x160, the wall at the back) and front (544x288: roof, walls, floor)
    conch       a shell on a cord, dark, lit, and red
    tide_gate   a leaf of the gates
    raft        planks on two casks (48x16); they lie on the floor, or float

Usage:
    python tools/gen_tide_hall.py [--preview /path/to/hall.png]
"""

from __future__ import annotations

import argparse
import math
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools.art_canvas import HIGH, NIGHT, Canvas, mix, noise, rgb, save  # noqa: E402
from tools.gen_boss_art import bar  # noqa: E402
from tools.gen_shadow_hall import (  # noqa: E402
    AIR_H,
    AIR_W,
    FLOOR,
    HALL_H,
    HALL_W,
    LEFT,
    TOP,
    barnacles,
    blocks,
    coral,
    kelp,
)

ARCH = (160, 68, 60)  # the window: its round part's middle and radius; straight down from there
SILL = 112
SEA = (18, 62, 84)
HIGH_WATER = 30  # px over the floor

STONE = rgb("24424e", "3a626a", "588688", "80aca6", "b0d0c2", "e0eedc")
WALL = rgb("14303e", "1c3e4c", "28505e", "386670", "4c7e84")
SLAB = rgb("2c5260", "3a6672", "4a7a84", "5e9096", "84b0ae")
WOOD = rgb("2a2028", "4a3436", "70504a", "9a7662", "c6a486", "e8d2b0")
HULL = rgb("1e2430", "323c48", "4c5a62", "6e7e80", "98a8a0", "c4d0be")
LACQUER = rgb("3a101e", "681c2a", "9c3032", "cc5440", "f0906c")
BRASS = rgb("4c3a24", "86683a", "c09a50", "ecd082", "fff4cc")
IRON = rgb("142430", "263c48", "3e5a64", "648488", "98b4b0")
BONE = rgb("5c7074", "90a4a0", "c0ceba", "e6ecd4", "fffff0")
PAPER = rgb("a8a890", "d4d2b4", "f2eed4", "fffff2")
CORAL = rgb("7c2848", "b84058", "e8706c", "ffa68c", "ffdcc0")
KELP = rgb("0e3a3a", "175450", "2a7860", "4c9e70", "8ac88c")


def opening(cv: Canvas, grow: float = 0.0) -> np.ndarray:
    x, y, r = ARCH
    up = np.hypot(cv.x - x, cv.y - y) < r + grow
    return (up & (cv.y <= y)) | ((np.abs(cv.x - x) < r + grow) & (cv.y > y) & (cv.y < SILL))


def helmet(cv: Canvas, x: float, y: float, seed: int) -> None:
    """A warrior's helmet on its stand, grown over."""
    cv.post(x - 1.5, y - 8, 3, 8, WOOD, 0.0, 0.5)
    cv.beam(x - 7, y - 2, 14, 2.4, WOOD, 0.05, 0.5)
    for k in range(3):  # the neck guard, row on row
        w = 9.4 + k * 1.9
        cv.put(cv.box(x - w, y - 15 + k * 2.9, 2 * w, 2.7), (LACQUER, IRON, LACQUER)[seed % 3], 0.62 - 0.14 * k, 0.5)
        if cv.fine:
            for j in range(-3, 4):
                cv.blend(cv.box(x + j * w / 3.4 - 0.3, y - 15 + k * 2.9, 0.6, 2.2), PAPER[2], 0.4)
    bowl = (np.hypot((cv.x - x) / 9, (cv.y - y + 15) / 9.4) < 1) & (cv.y < y - 14.4)
    cv.put(bowl, IRON, 0.72 - 0.035 * (cv.y - y + 24) - 0.02 * (cv.x - x), 0.6)
    for k in (-5, -1.8, 1.8, 5):
        cv.blend(bowl & (np.abs(cv.x - x - k * np.sqrt(np.clip((cv.y - y + 24.4) / 9.4, 0, 1))) < 0.35), NIGHT, 0.5)
    cv.beam(x - 9, y - 16, 18, 2.2, BRASS, 0.05, 0.5)
    for s in (-1, 1):  # the horns of its crest
        bend = ((x + s * 2, y - 17), (x + s * 8, y - 21), (x + s * (11 - seed % 2), y - 30 + 2 * (seed % 3)))
        cv.limb(bend, (1.5, 1.4, 0.3), BRASS, 0.5)
    barnacles(cv, x + (seed * 5 % 9) - 4, y - 20, 5, seed)


def drum(cv: Canvas, x: float, y: float) -> None:
    """The drum that calls the tide, in its stand; the skin is painted with three waves."""
    for s in (-1, 1):
        bar(cv, (x + s * 25, y), (x + s * 19, y - 54), 2.5, 2.1, LACQUER, 0.5)
    cv.beam(x - 28, y - 56, 56, 4, LACQUER, 0.1, 0.5)
    cv.beam(x - 24, y - 8, 48, 3.6, LACQUER, 0.0, 0.5)
    for s in (-1, 1):
        cv.limb(((x + s * 26, y - 55), (x + s * 32, y - 58)), (2, 0.6), BRASS, 0.4)
    cy = y - 30
    d = np.hypot(cv.x - x, cv.y - cy)
    cv.put(d < 21, WOOD, 0.62 - 0.02 * (cv.y - cy), 0.6)
    for k in range(20):
        a = k / 20 * math.tau
        cv.ball(x + math.cos(a) * 19, cy + math.sin(a) * 19, 1, 1, BRASS, 0.3)
    skin = d < 16.6
    cv.put(skin, PAPER, 0.7 - 0.016 * (cv.y - cy) - 0.01 * (cv.x - x), 0.5)
    for k in range(3):  # three waves that chase each other
        a = k / 3 * math.tau - 1.9
        turn = [(a + 0.34 * n, 6.2 + 1.0 * n) for n in range(7)]
        points = [(x + math.cos(b) * r, cy + math.sin(b) * r) for b, r in turn]
        cv.limb(points, (3.6, 3.3, 2.8, 2.2, 1.6, 1.0, 0.3), rgb("1c5468"), 0.0)


def back(cv: Canvas) -> None:
    gx, gy, r = ARCH
    wall = cv.box(0, 0, AIR_W, AIR_H)
    blocks(cv, wall, WALL, 30, 15, 7, 0.44)
    # Two niches, darker, so that what stands in them shows
    for x in (47, 273):
        m = (np.abs(cv.x - x) < 37) & (cv.y > 30 + 8 * ((cv.x - x) / 37) ** 2) & (cv.y < SILL)
        edge = (np.abs(cv.x - x) < 40) & (cv.y > 27 + 8 * ((cv.x - x) / 40) ** 2) & (cv.y < SILL) & ~m
        cv.put(edge, STONE, 0.36 - 0.002 * cv.y)
        cv.put(m, [WALL[0], WALL[0], WALL[1]], 0.5 + 0.004 * (cv.y - 60))
    cv.beam(12, 76, 70, 4, WOOD, 0.1, 0.6)
    for k, x in enumerate((28, 66)):
        helmet(cv, x, 76, k)
    for k, x in enumerate((20, 47, 74)):
        helmet(cv, x, SILL, k + 2)
    drum(cv, 273, SILL)
    # The arch: wedges of pale stone, its key in the middle
    d, a = np.hypot(cv.x - gx, cv.y - gy), np.arctan2(cv.y - gy, cv.x - gx)
    cv.blend(opening(cv, 19) & wall, NIGHT, 0.5)
    ring = opening(cv, 16) & wall & (cv.y > 0)
    wedge = np.where(
        cv.y <= gy, np.floor((a + math.pi) / math.pi * 13), 20 + np.floor((cv.y - gy) / 11) + 40 * (cv.x > gx)
    )
    frac = np.where(cv.y <= gy, ((a + math.pi) / math.pi * 13) % 1 * 17, (cv.y - gy) % 11)
    out = np.where(cv.y <= gy, d, np.abs(cv.x - gx)) - r
    cv.put(ring, STONE, 0.5 + 0.2 * (noise(wedge, wedge * 0, 5) - 0.5) + 0.012 * (8 - out) - 0.002 * (cv.y - 20), 0.6)
    chips = noise(cv.x * 0.5, cv.y * 0.5, 4)
    cv.blend(ring & (chips > 0.86), NIGHT, 0.22)
    cv.blend(ring & (frac < 1.0), NIGHT, 0.5)
    cv.blend(ring & (out > 2) & (out < 3), NIGHT, 0.34)
    cv.put(ring & (out < 2), STONE, 0.84 - 0.003 * cv.y)
    for x, y, n, s in ((96, 96, 12, 1), (226, 84, 11, 4), (92, 62, 6, 6), (232, 104, 9, 2)):
        barnacles(cv, x, y, n, s, BONE)
    coral(cv, 90, 111, 15, CORAL, 2)
    coral(cv, 229, 111, 12, CORAL, 5)
    cv.alpha[opening(cv)] = 0
    for x, y, long, s in ((103, 30, 17, 3), (217, 28, 19, 2)):
        kelp(cv, x, y, long, s, KELP)
    # The low wall of smooth slabs: what the two fight in front of, dark as high as the tide comes
    low = cv.box(0, SILL + 4, AIR_W, 44)
    n = np.floor((cv.x + 20) / 40)
    cv.put(low, SLAB, 0.62 + 0.05 * (noise(n, n * 0, 3) - 0.5) - 0.001 * (cv.y - 116), 0.4)
    wet = AIR_H - HIGH_WATER + 1.6 * np.sin(cv.x * 0.07) + 1.2 * np.sin(cv.x * 0.19 + 2)
    cv.put(low & (cv.y > wet), SLAB, 0.34 - 0.002 * (cv.y - 130))
    cv.blend(low & (cv.y > wet) & (cv.y < wet + 1.1), KELP[3], 0.5)
    cv.blend(low & (cv.y < wet - 1.6) & (cv.y > wet - 2.5), BONE[3], 0.24)
    cv.blend(low & ((cv.x + 20) % 40 < 0.8), NIGHT, 0.24)
    cv.beam(0, SILL, AIR_W, 5, STONE, 0.0, 0.5)
    cv.blend(cv.box(0, SILL + 5, AIR_W, 1.6), NIGHT, 0.34)
    cv.put(cv.box(0, 156, AIR_W, 4), SLAB, 0.16)
    # Shade under the roof, and the light from the bay
    out_ = ~opening(cv) | (cv.y >= SILL)
    cv.blend(wall & (cv.y < SILL), NIGHT, np.clip(0.4 - cv.y / 80, 0, 0.4))
    side = np.minimum(cv.x, AIR_W - cv.x)
    cv.blend(wall, NIGHT, np.clip(0.26 - side / 120, 0, 0.26))
    cv.blend(wall & out_, (224, 250, 220), np.clip(0.17 - (d - 62) / 420, 0, 0.17))


# --- roof, walls and floor ---------------------------------------------------------------------
def ship(cv: Canvas) -> None:
    """The junk, keel up: planks that run to both ends, her ribs where the planks have gone."""
    mid, base = HALL_W / 2, 106.0
    u = (cv.x - mid) / 226
    sheer = base - 15 * np.abs(u) ** 3.2  # her rail curves up to bow and stern
    keel = 24 + 62 * np.abs(u) ** 3.4 + 5 * u
    m = (np.abs(u) < 1) & (cv.y > keel) & (cv.y < sheer)
    k = np.clip((cv.y - keel) / np.maximum(sheer - keel, 1), 0, 1)
    row = np.floor(k * 9)
    col = np.floor((cv.x + 37 * row) / 62)
    tone = 0.78 - 0.5 * k + 0.14 * (noise(col, row, 5) - 0.5) - 0.16 * ((k * 9) % 1)
    hole = np.zeros(m.shape, bool)
    for hx, hy, rx, ry in ((-118, 74, 30, 11), (74, 52, 19, 8)):
        edge = np.hypot((cv.x - mid - hx) / rx, (cv.y - hy) / ry) + 0.36 * (noise(col, row, 12) - 0.5)
        hole |= edge + 0.2 * (noise(np.floor(cv.x / 3), row, 3) - 0.5) < 1
    cv.put(m, HULL, tone, 0.6)
    cv.grain(m, "x", 0.12, 4, 22)
    cv.blend(m & ((k * 9) % 1 > 0.88), NIGHT, 0.5)
    cv.blend(m & ((cv.x + 37 * row) % 62 < 1), NIGHT, 0.5)
    cv.blend(m & (np.hypot((cv.x + 37 * row) % 62 - 4, ((k * 9) % 1 - 0.45) * 6) < 0.9), NIGHT, 0.6)
    cv.put(m & hole, [NIGHT, WALL[0]], 0.4)
    for j in range(-9, 10):
        bx = mid + j * 23
        cv.put(m & hole & (np.abs(cv.x - bx - 0.12 * j * (cv.y - 60) * 0.3) < 2), WOOD, 0.5 - 0.3 * k)
    cv.blend(m & (k < 0.09), BONE[3], 0.3)  # the light on her back
    weed = m & (k > 0.55) & (noise(cv.x / 9, cv.y / 4, 8) > 0.66)
    cv.blend(weed, KELP[2], 0.42)
    # Her rail, and bands of old red along it
    rail = (np.abs(u) < 1) & (cv.y >= sheer - 4) & (cv.y < sheer + 3)
    cv.put(rail, LACQUER, 0.66 - 0.1 * (cv.y - sheer + 2), 0.5)
    band = m & (k > 0.62) & (k < 0.7)
    cv.put(band & (noise(cv.x / 8, cv.y / 8, 6) > 0.2), LACQUER, 0.56 - 0.2 * np.abs(u))
    # The keel, the rudder still on it
    spine = [(mid + 226 * t, 24 + 62 * abs(t) ** 3.4 + 5 * t) for t in np.linspace(-0.97, 0.97, 25)]
    cv.limb(spine, [3.4] * 25, WOOD, 0.5, 0.08)
    cv.put(
        cv.poly([(mid - 176, 24), (mid - 150, 15), (mid - 138, 40), (mid - 170, 62)]),
        WOOD,
        0.6 - 0.006 * (cv.y - 20),
        0.5,
    )
    for y in (26, 38, 49):
        cv.beam(mid - 174 + (y - 24) * 0.1, y, 33 - (y - 26) * 0.2, 2.4, IRON, 0.1, 0.5)
    for s in (-1, 1):  # an eye at bow and stern: a ship has to see where she goes
        x, y = mid + s * 186, 76
        cv.ball(x, y, 9.5, 6.6, PAPER, 0.5)
        cv.ball(x + s * 2, y + 0.6, 4.4, 4.6, IRON, 0.4, -0.2)
        cv.flat(cv.disc(x + s * 0.6, y - 1, 1.2, 1.2), PAPER[3])
        cv.limb(((x - 10, y - 5), (x, y - 9), (x + 10, y - 6)), (0.8, 1.6, 0.6), LACQUER, 0.4)


def front(cv: Canvas) -> None:
    mid = HALL_W / 2
    for x, top, lean in ((mid + 128, 2, 9), (mid + 158, 24, 15)):  # broken spars behind her
        cv.limb(((x, 78), (x + lean, top)), (3, 2), WOOD, 0.5)
        cv.limb(((x + lean - 9, top + 15), (x + lean + 10, top + 10)), (1.5, 1.1), WOOD, 0.4)
    cv.put(cv.poly([(mid + 129, 15), (mid + 148, 11), (mid + 151, 38), (mid + 143, 32), (mid + 138, 46),
                    (mid + 131, 36)]),
           rgb("8c3430", "c05640", "e88860"), 0.6 - 0.02 * (cv.x - mid - 130), 0.4)  # fmt: skip
    ship(cv)
    # Nets over her side, glass floats in them
    for x0, x1, sag in ((mid - 96, mid - 34, 15), (mid + 108, mid + 176, 17)):
        y0 = 88.0
        t = np.clip((cv.x - x0) / (x1 - x0), 0, 1)
        foot = y0 + 4 + sag * 4 * t * (1 - t) * 0.9
        m = (cv.x > x0) & (cv.x < x1) & (cv.y > y0 - 6) & (cv.y < foot)
        cv.blend(m & ((((cv.x + cv.y) % 5) < 0.9) | (((cv.x - cv.y) % 5) < 0.9) | (cv.y > foot - 1)), BONE[3], 0.62)
        for k in (0.22, 0.5, 0.78):
            x = x0 + (x1 - x0) * k
            cv.ball(x, y0 + 5 + sag * 4 * k * (1 - k) * 0.9, 3.5, 3.5, rgb("1c6468", "3a9c94", "84d8c0", "eafff0"), 0.5)
    # The sign over the middle
    cv.put(cv.box(mid - 20, 62, 40, 32), LACQUER, 0.5, 0.6)
    cv.put(cv.box(mid - 17.5, 64.5, 35, 27), WALL, 0.14, 0.4)
    from tools.gen_hall_art import write

    write(cv, "tide", mid - 10.5, 67.4, 21, BRASS[3], 0.66)
    for cx, cy in ((mid - 20, 62), (mid + 20, 62), (mid - 20, 94), (mid + 20, 94)):
        cv.ball(cx, cy, 2, 2, BRASS, 0.4)
    # The beam she rests on
    cv.beam(LEFT - 36, TOP - 9, AIR_W + 72, 9, WOOD, 0.08, 0.5)
    for x in np.arange(LEFT - 32, LEFT + AIR_W + 32, 15.0):
        cv.put(cv.box(x, TOP - 7, 5, 5), BRASS, 0.6 - 0.2 * (cv.y > TOP - 4.6))
    # Walls: blocks around a post, weed and shells up to the high water
    for s, x0 in ((-1, LEFT - 32), (1, LEFT + AIR_W)):
        m = cv.box(x0, TOP, 32, FLOOR - 48 - TOP)
        blocks(cv, m, STONE, 18, 12, 3 + s, 0.42)
        for x in (x0, x0 + 27):
            cv.grain(cv.post(x, TOP, 5, FLOOR - 48 - TOP, LACQUER, 0.02, 0.4), "y", 0.2, x, 12)
        cv.beam(x0 - 3, FLOOR - 52, 38, 6, WOOD, 0.1, 0.5)
        for x in (x0 + 4, x0 + 16, x0 + 28):
            cv.ball(x, FLOOR - 49, 1.6, 1.6, BRASS, 0.4)
        d = np.hypot(cv.x - x0 - 16, cv.y - 158)  # a ring for a ship's rope
        cv.put((d < 7) & (d > 4.4), IRON, 0.66 - 0.04 * (cv.y - 158), 0.5)
        cv.ball(x0 + 16, 151, 2.4, 2.4, IRON, 0.4)
    barnacles(cv, LEFT - 20, 206, 13, 2, BONE)
    barnacles(cv, LEFT + AIR_W + 12, 200, 14, 5, BONE)
    kelp(cv, LEFT - 9, 114, 46, 2, KELP)
    kelp(cv, LEFT + AIR_W + 22, 118, 40, 5, KELP)
    # The floor: great wet slabs
    slabs = cv.box(LEFT - 32, FLOOR, AIR_W + 64, 16)
    n = np.floor((cv.x - LEFT) / 40)
    cv.put(slabs, STONE, 0.56 + 0.1 * (noise(n, n * 0, 4) - 0.5) - (cv.y > FLOOR + 7) * 0.24)
    cv.put(cv.box(LEFT - 32, FLOOR, AIR_W + 64, 1.5), STONE, 0.92)
    cv.blend(slabs & ((cv.x - LEFT) % 40 < 1), NIGHT, 0.5)
    cv.blend(slabs & (np.abs(cv.y - FLOOR - 7.5) < 0.5), NIGHT, 0.5)
    crest = FLOOR + 12 - 2.4 * np.abs(np.sin(cv.x * 0.13))
    cv.blend(slabs & (np.abs(cv.y - crest) < 0.5), STONE[5], 0.36)
    cv.blend(slabs & (noise(cv.x * 0.4, cv.y * 0.4, 9) > 0.93), NIGHT, 0.3)
    for j, x in enumerate((-204, -150, -62, 40, 96, 190)):
        kelp(cv, mid + x, 99 if abs(x) < 170 else 92, 9 + (j * 7) % 9, j, KELP)
    coral(cv, mid - 74, 33, 17, CORAL, 1)
    barnacles(cv, mid + 20, 40, 11, 3, BONE)
    barnacles(cv, mid - 40, 52, 8, 1, BONE)
    cv.rim(NIGHT, 0.5)
    cv.alpha[cv.box(LEFT, TOP, AIR_W, AIR_H)] = 0
    cv.alpha[cv.box(LEFT - 32, FLOOR - 46, 32, 46) | cv.box(LEFT + AIR_W, FLOOR - 46, 32, 46)] = 0


CONCH_W, CONCH_H = 24, 38


def conch(cv: Canvas, look: int) -> None:
    """A whelk on a cord, its mouth open to the light inside."""
    shell = (mix(BONE, SEA, 0.5), BONE, rgb("7c3440", "b85850", "ec9070", "ffc8a0", "fff0d8"))[look]
    fire = (WALL[:3], rgb("e89848", "ffcc78", "fff4c8"), rgb("d02840", "ff6450", "ffd0a0"))[look]
    cv.limb(((12, 0), (12, 9)), (0.7, 0.7), WOOD, 0.0)
    for k, (y, rx, ry) in enumerate(((10, 2.6, 2.4), (13, 4.8, 3.4), (17, 7.4, 4.8), (23, 9.4, 7.4))):
        cv.ball(12 + 0.5 * k, y, rx, ry, shell, 0.5, 0.02 * k)
        for s in (-1, 1):
            cv.limb(((12 + s * rx * 0.8, y), (12 + s * (rx + 2.4), y - 2)), (1.2, 0.2), shell, 0.3)
    cv.limb(((13, 26), (12, 32), (10, 36)), (5, 3, 0.8), shell, 0.4)
    mouth = np.hypot((cv.x - 15) / 4.2, (cv.y - 25) / 7) < 1
    cv.put(mouth, fire, 1 - 0.14 * np.hypot(cv.x - 15.4, (cv.y - 24) * 0.7), 0.4)
    cv.rim(NIGHT, 0.4 if look == 0 else 0.2)


def gate(cv: Canvas) -> None:
    """A leaf of the gates: a ship's planks, banded; 16x48."""
    m = cv.box(0, 0, 16, 48)
    cv.put(m, WOOD, 0.5 - 0.2 * ((cv.x % 5.4) > 4.4))
    cv.grain(m, "y", 0.2, 3, 12)
    cv.blend(m & (cv.x % 5.4 < 0.8), NIGHT, 0.5)
    for y in (4, 22, 39):
        cv.beam(0, y, 16, 4.6, IRON, 0.05, 0.55)
        for x in (3, 8, 13):
            cv.ball(x, y + 2.3, 1.2, 1.2, BRASS, 0.4)
    cv.blend(m & (cv.y > 48 - HIGH_WATER), SEA, 0.34)
    barnacles(cv, 5, 42, 6, 2, BONE)
    barnacles(cv, 12, 32, 4, 4, BONE)
    cv.blend(cv.box(0, 0, 1, 48) | cv.box(15, 0, 1, 48), NIGHT, 0.5)


RAFT_W, RAFT_H = 52, 16


def raft(cv: Canvas) -> None:
    for x in (11, 41):  # the casks under it
        cv.ball(x, 10, 8.4, 5.4, WOOD, 0.5, -0.06)
        for dx in (-4, 4):
            cv.blend((np.abs(cv.x - x - dx) < 0.8) & (np.hypot((cv.x - x) / 8.4, (cv.y - 10) / 5.4) < 1), IRON[3], 0.8)
    m = cv.put(cv.box(1, 1.5, 50, 5), WOOD, 0.9 - 0.11 * (cv.y - 1.5), 0.5)
    cv.grain(m, "x", 0.14, 5, 16)
    cv.blend(m & ((cv.x - 1) % 10 < 0.8), NIGHT, 0.45)
    for x in (11, 41):
        for k in range(3):
            cv.put(cv.box(x - 2.4 + k * 1.8, 1, 1.3, 7), rgb("a08c5c", "d8c48c", "fff0c0"), 0.7 - 0.08 * cv.y)
    cv.rim(NIGHT, 0.5)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="write the hall as it stands over the bay")
    args = ap.parse_args()
    save("entities/boss/tide_hall/back.png", AIR_W, AIR_H, back)
    save("entities/boss/tide_hall/front.png", HALL_W, HALL_H, front)
    for look in range(3):
        save(f"entities/boss/conch/{look}.png", CONCH_W, CONCH_H, lambda cv, k=look: conch(cv, k))
    save("entities/boss/tide_gate/0.png", 16, 48, gate)
    save("entities/boss/raft/0.png", RAFT_W, RAFT_H, raft)
    if args.preview:
        out = Image.new("RGB", (HALL_W * 2, HALL_H * 2), (148, 208, 212))
        for name in ("sky", "far", "gulls", "ships", "sea", "wave", "nets"):
            path = os.path.join(HIGH, f"entities/boss/tide_hall/view_{name}.png")
            if os.path.exists(path):
                img = Image.open(path).convert("RGBA").crop((258 * 2, 0, 382 * 2, 224))
                out.paste(img, ((LEFT + 98) * 2, (TOP + 4) * 2), img)
        for name, x, y in (("tide_hall/back", LEFT, TOP), ("tide_hall/front", 0, 0)):
            img = Image.open(os.path.join(HIGH, "entities/boss", name + ".png"))
            out.paste(img, (x * 2, y * 2), img)
        for i, x in enumerate((20, 47, 88, 232, 262, 300)):
            img = Image.open(os.path.join(HIGH, f"entities/boss/conch/{(1, 2, 0)[i % 3]}.png"))
            out.paste(img, ((LEFT + x - 12) * 2, (TOP + 1) * 2), img)
        for x in (60, 160, 260):
            img = Image.open(os.path.join(HIGH, "entities/boss/raft/0.png"))
            out.paste(img, ((LEFT + x - 26) * 2, (FLOOR - 16) * 2), img)
        for x in (LEFT - 16, LEFT + AIR_W):
            img = Image.open(os.path.join(HIGH, "entities/boss/tide_gate/0.png"))
            out.paste(img, (x * 2, (FLOOR - 48) * 2), img)
        out.save(args.preview)
    print("the junk is drawn")


if __name__ == "__main__":
    main()
