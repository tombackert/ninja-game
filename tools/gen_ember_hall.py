"""The hall of the Ember Keeper (scripts/guardians/ember.py): a forge shrine in the caldera.

Black basalt, iron that has turned blue in the heat, and a guard of a sword as wide as
a house for a window. Left the smith's blades and the anvil, right the furnace. Two iron
plates hang on chains from the roof: the one cool place when the whole floor glows.

    fire_hall   back (320x160, the wall at the back) and front (544x288: roof, walls, floor)
    coals       an iron cage of coals, dark, glowing, and blue with heat
    fire_gate   a leaf of the gates
    plate       the plate on its chains (64x12), and a piece of the chain (8x16)

Usage:
    python tools/gen_ember_hall.py [--preview /path/to/hall.png]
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
from tools.gen_boss_art import bar, flame  # noqa: E402
from tools.gen_shadow_hall import AIR_H, AIR_W, FLOOR, HALL_H, HALL_W, LEFT, TOP  # noqa: E402
from tools.gen_stone_hall import rock  # noqa: E402

GUARD = (160, 62)  # the middle of the window
DEPTH = (26, 18, 34)

BASALT = rgb("17141f", "25212f", "383242", "524a5a", "746a78", "a0949c")
WALL = rgb("1a1622", "262030", "352d40", "463c52", "5c5066")
SLAB = rgb("3c3644", "4d4656", "5f5768", "756c7c", "978c98")
IRON = rgb("14141e", "262a38", "3e4658", "5f6a7e", "8c98a8", "c4ccd4")
BRASS = rgb("4c2e1c", "8a5a2a", "c8903c", "f0c464", "fff0b8")
EMBER = rgb("6e1a10", "c03c14", "f47c20", "ffbe4c", "fff2b0")
BLUE = rgb("1c2c86", "2c5cd8", "50a4ff", "a4e0ff", "f4fcff")
WOOD = rgb("21161c", "382630", "543a3e", "785650", "a07c6c")
LEATHER = rgb("3a1c1a", "5e3026", "8a4c34", "b4704a", "d89c70")
STEEL = rgb("4c566c", "7f8ca4", "b8c4d4", "e8eef4", "ffffff")


def opening(cv: Canvas, grow: float = 0.0) -> np.ndarray:
    """The four-lobed shape of a sword's guard."""
    dx, dy = cv.x - GUARD[0], cv.y - GUARD[1]
    a = np.arctan2(dy, dx)
    return np.hypot(dx, dy) < 47 + 10 * np.abs(np.cos(2 * a)) ** 0.55 + grow


def sword(cv: Canvas, x: float, y: float, long: float, hot: bool) -> None:
    """A blade that hangs by its tang, its edge to the right."""
    bar(cv, (x, y), (x, y + 6), 1.1, 1.1, IRON, 0.5)
    points = [(x + 2.4 * math.sin(k / 7 * math.pi * 0.5) ** 2, y + 6 + (long - 6) * k / 7) for k in range(8)]
    cv.limb(points, [1.9] * 6 + [1.4, 0.2], EMBER if hot else STEEL, 0.55, 0.12 if hot else 0.0)
    if cv.fine:
        cv.limb([(px - 0.7, py) for px, py in points[:6]], [0.3] * 6, IRON[2:4] if not hot else EMBER[1:3], 0.0, 0.0)


def anvil(cv: Canvas, x: float, y: float) -> None:
    """On a block of wood, its horn to the left."""
    cv.grain(cv.post(x - 8, y - 12, 16, 12, WOOD, 0.1, 0.5), "y", 0.25, 5, 7)
    cv.beam(x - 9, y - 9, 18, 2, IRON, 0.0, 0.3)
    cv.put(cv.poly([(x - 5, y - 18), (x + 5, y - 18), (x + 8, y - 12), (x - 8, y - 12)]), IRON, 0.4, 0.5)
    top = cv.poly([(x - 19, y - 23), (x + 11, y - 24), (x + 11, y - 18), (x - 6, y - 17.5), (x - 12, y - 20)])
    cv.put(top, IRON, 0.95 - 0.13 * (cv.y - y + 24), 0.5)


def furnace(cv: Canvas, x: float, y: float) -> None:
    """A dome of clay and iron bands, its mouth full of light, the chimney into the roof."""
    cv.post(x - 9, 0, 18, y - 58, BASALT, -0.02, 0.5)
    for k in range(4):
        cv.beam(x - 10.5, 6 + k * 13, 21, 3, IRON, 0.0, 0.4)
    dome = (((cv.x - x) / 30) ** 2 + ((cv.y - y) / 62) ** 2 < 1) & (cv.y < y)
    rock(cv, dome, mix(BASALT, (96, 50, 44), 0.28), 9, 17, 0.5, 0.4)
    u = (cv.x - x) / 30
    cv.blend(dome, NIGHT, np.clip(np.abs(u) * 0.6 - 0.16, 0, 0.5))
    for yy in (y - 46, y - 12):
        half = 30 * math.sqrt(1 - ((y - yy) / 62) ** 2) + 1.4
        cv.beam(x - half, yy, 2 * half, 3.4, IRON, 0.04, 0.5)
        for k in range(5):
            cv.ball(x - half + 4 + k * (2 * half - 8) / 4, yy + 1.7, 1.1, 1.1, BRASS, 0.3)
    mouth = (((cv.x - x) / 15) ** 2 + ((cv.y - y + 15) / 19) ** 2 < 1) & (cv.y < y - 15)
    ring = (((cv.x - x) / 18.4) ** 2 + ((cv.y - y + 15) / 23) ** 2 < 1) & (cv.y < y - 14)
    cv.put(ring, IRON, 0.5 - 0.02 * (cv.y - y + 30), 0.5)
    cv.put(mouth, EMBER, 0.2 + 0.034 * (cv.y - y + 34))
    for k, (dx, high) in enumerate(((-8, 11), (1, 15), (8, 10))):
        flame(cv, x + dx, y - 15, 4.4, high, k, EMBER[2:], k)
    cv.beam(x - 17, y - 16, 34, 3.4, IRON, 0.1, 0.4)
    for k in range(7):  # its grate
        cv.put(cv.box(x - 14 + k * 4.4, y - 12.6, 2, 11), IRON, 0.35)


def bellows(cv: Canvas, x: float, y: float) -> None:
    for k in range(4):
        h = 9 + k * 2.4
        tone = 0.62 - 0.03 * np.abs(cv.y - y + 10) - 0.16 * (k % 2)
        cv.put(cv.box(x - 12 + k * 6, y - 8 - h, 6.3, 2 * h), LEATHER, tone, 0.5)
    cv.put(cv.poly([(x + 12, y - 27), (x + 15, y - 27), (x + 15, y + 9), (x + 12, y + 9)]), WOOD, 0.7, 0.5)
    bar(cv, (x - 20, y - 8), (x - 12, y - 8), 1.6, 2.8, IRON, 0.5)


# --- the wall at the back ------------------------------------------------------------------
def back(cv: Canvas) -> None:
    gx, gy = GUARD
    wall = cv.box(0, 0, AIR_W, AIR_H)
    # Columns of basalt, as they stand in a cliff
    n = np.floor((cv.x + 4) / 13)
    step = np.floor((cv.y + 26 * noise(n, n * 0, 4)) / 26)
    u = ((cv.x + 4) % 13) / 13
    cv.put(wall, WALL, 0.34 + 0.32 * np.where(u < 0.3, 0.9, np.where(u < 0.75, 0.5, 0.1)) + 0.14 * noise(n, step, 6))
    cv.blend(wall & ((cv.x + 4) % 13 < 0.9), NIGHT, 0.45)
    cv.blend(wall & ((cv.y + 26 * noise(n, n * 0, 4)) % 26 < 0.9), NIGHT, 0.4)
    # Left: blades on a beam, one fresh from the fire, and the anvil under them
    cv.beam(6, 40, 78, 4.4, WOOD, 0.12, 0.6)
    for x in (8, 79):
        cv.ball(x, 42.2, 2.1, 2.1, BRASS, 0.4)
    for x, long in ((16, 47), (28, 52), (62, 44), (74, 50)):
        sword(cv, x, 42, long, False)
        cv.ball(x, 42.4, 1.5, 1.5, IRON, 0.4)
    sword(cv, 45, 42, 40, True)
    anvil(cv, 46, 112)
    # Right: bellows and furnace
    furnace(cv, 280, 112)
    bellows(cv, 240, 103)
    # The guard of a sword: iron, a rim of brass, waves of brass cut into it
    ring = opening(cv, 14) & wall
    cv.blend(opening(cv, 17) & wall, NIGHT, 0.55)
    d, a = np.hypot(cv.x - gx, cv.y - gy), np.arctan2(cv.y - gy, cv.x - gx)
    cv.put(ring, IRON, 0.42 - 0.34 * np.sin(a) * 0.6 + 0.12 * (noise(cv.x / 2, cv.y / 2, 3) - 0.5), 0.5)
    cv.put(ring & ~opening(cv, 11.8), BRASS, 0.5 - 0.34 * np.sin(a))
    cv.put(opening(cv, 2.2) & wall, BRASS, 0.56 - 0.34 * np.sin(a), 0.4)
    edge = 47 + 10 * np.abs(np.cos(2 * a)) ** 0.55
    for k in range(20):  # clouds and waves inlaid
        b = k / 20 * math.tau
        r0 = 47 + 10 * abs(math.cos(2 * b)) ** 0.55 + 7
        x, y = gx + math.cos(b) * r0, gy + math.sin(b) * r0
        dd, aa = np.hypot(cv.x - x, cv.y - y), np.arctan2(cv.y - y, cv.x - x)
        swirl = ring & (d > edge + 3) & (d < edge + 11.4) & (dd < 3.9) & (((dd - aa / math.tau * 2.4) % 2.4) < 0.85)
        cv.flat(swirl, BRASS[2])
    for s in (-1, 1):  # the two small holes beside the blade, filled with gold
        cv.ball(gx + s * 62, gy, 2.5, 5.5, BRASS, 0.5, 0.1)
    cv.alpha[opening(cv) & (cv.y > 5)] = 0
    # A low wall of smooth slabs across the hall: what the two fight in front of
    low = cv.box(0, 116, AIR_W, 44)
    n = np.floor((cv.x + 20) / 40)
    cv.put(low, SLAB, 0.5 + 0.05 * (noise(n, n * 0, 3) - 0.5) - 0.0012 * (cv.y - 116), 0.4)
    cv.blend(low & ((cv.x + 20) % 40 < 0.8), NIGHT, 0.24)
    cv.beam(0, 112, AIR_W, 5, IRON, 0.06, 0.5)
    for k in range(17):
        cv.ball(k * 20, 114.4, 1.1, 1.1, BRASS, 0.3)
    cv.blend(cv.box(0, 117, AIR_W, 1.6), NIGHT, 0.34)
    cv.put(cv.box(0, 156, AIR_W, 4), SLAB, 0.28)
    # Shade under the roof, and the light of the furnace and the caldera
    out = ~opening(cv) | (cv.y >= 112)
    cv.blend(wall & (cv.y < 112), NIGHT, np.clip(0.36 - cv.y / 90, 0, 0.36))
    side = np.minimum(cv.x, AIR_W - cv.x)
    cv.blend(wall, NIGHT, np.clip(0.24 - side / 130, 0, 0.24))
    cv.blend(wall & out, (255, 150, 70), np.clip(0.2 - (d - 52) / 240, 0, 0.2))
    cv.blend(wall, (255, 130, 50), np.clip(0.24 - np.hypot(cv.x - 280, cv.y - 90) / 180, 0, 0.24))


# --- roof, walls and floor ---------------------------------------------------------------------
def smoke(cv: Canvas, x: float, y: float, size: float, lean: float) -> None:
    """A plume with a hard edge, as on a woodcut."""
    tones = rgb("2c2230", "43333e", "5e4850", "84666a")
    for k in range(7):
        t = k / 6
        r = size * (0.5 + 0.9 * t)
        cv.ball(x + lean * t * t + math.sin(k * 2.1) * size * 0.3, y - t * size * 5, r, r * 0.86, tones, 0.3, 0.04)


def eaves(cv: Canvas, y: float, half: float, high: float, ramp, seed: int) -> None:
    """A swept roof of iron plates, its edge at `y`."""
    mid = HALL_W / 2
    u = np.abs(cv.x - mid) / half
    top = y - high * np.clip(1 - u, 0, 1) ** 1.45 - 9 * u**5 - 3
    foot = y - 12 * u**5
    m = (u < 1) & (cv.y >= top) & (cv.y < foot)
    column = np.floor((cv.x - mid) / 9)
    cv.put(m, ramp, 0.6 - 0.34 * (cv.y - top) / (high + 4) + 0.1 * (noise(column, column * 0, seed) - 0.5), 0.5)
    cv.blend(m & ((cv.x - mid) % 9 < 1.1), ramp[0], 0.7)
    cv.blend(m & ((cv.x - mid) % 9 > 1.1) & ((cv.x - mid) % 9 < 2.2), ramp[-1], 0.16)
    cv.blend(m & (((cv.y - top) % 8) < 0.8), ramp[0], 0.55)
    cv.put((u < 1) & (cv.y >= foot - 3.2) & (cv.y < foot + 1.4), BRASS, 0.7 - 0.2 * (cv.y - foot + 3), 0.5)
    cv.blend(m & (cv.y < top + 1.5), ramp[-1], 0.5)
    for s in (-1, 1):  # the tips curl up
        x = mid + s * (half - 1)
        cv.limb(((x - s * 9, y - 12), (x, y - 15), (x + s * 5, y - 23)), (2.4, 2.2, 0.5), BRASS, 0.5)


def front(cv: Canvas) -> None:
    mid = HALL_W / 2
    for x, size, lean in ((mid - 112, 10, -26), (mid + 118, 12, 34)):
        smoke(cv, x, 42, size, lean)
    for x, top in ((mid - 112, 34), (mid + 118, 30)):  # two chimneys
        cv.post(x - 9, top, 18, 64, BASALT, 0.06, 0.5)
        for k in range(3):
            cv.beam(x - 11, top + 8 + k * 15, 22, 3.4, IRON, 0.05, 0.5)
        cv.beam(x - 12, top - 2, 24, 6, IRON, 0.1, 0.5)
        cv.put(cv.box(x - 8, top - 3, 16, 1.4), EMBER, 0.75)
    eaves(cv, 62, 92, 40, IRON[:5], 3)
    cv.put(cv.box(mid - 58, 62, 116, 14), WOOD, 0.34, 0.5)  # the floor between the roofs, lit from inside
    for k in range(9):
        cv.put(cv.box(mid - 53 + k * 12, 64, 8.6, 9), EMBER, 0.62 + 0.04 * (cv.y - 66))
        cv.put(cv.box(mid - 49.4 + k * 12, 64, 1.1, 9), WOOD, 0.3)
    eaves(cv, 106, 218, 38, IRON[:5], 5)
    # The beam, its rafters, and the sign
    cv.beam(LEFT - 36, TOP - 9, AIR_W + 72, 9, WOOD, 0.14, 0.5)
    for x in np.arange(LEFT - 32, LEFT + AIR_W + 32, 15.0):
        cv.put(cv.box(x, TOP - 7, 5, 5), BRASS, 0.62 - 0.2 * (cv.y > TOP - 4.6))
    cv.put(cv.box(mid - 20, 74, 40, 30), IRON, 0.5, 0.6)
    cv.put(cv.box(mid - 17.5, 76.5, 35, 25), WALL, 0.2, 0.4)
    from tools.gen_hall_art import write

    write(cv, "gate", mid - 10.5, 78.6, 21, EMBER[3], 0.66)
    for cx, cy in ((mid - 20, 74), (mid + 20, 74), (mid - 20, 104), (mid + 20, 104)):
        cv.ball(cx, cy, 2, 2, BRASS, 0.4)
    # Ridge: a hammer on each end, a flame in the middle
    cv.beam(mid - 40, 18, 80, 5, BRASS, 0.0, 0.5)
    flame(cv, mid, 19, 7, 17, 1, EMBER, 2)
    for s in (-1, 1):
        bar(cv, (mid + s * 36, 20), (mid + s * 44, 4), 1.4, 1.4, BRASS, 0.5)
        bar(cv, (mid + s * 37.5, 1.5), (mid + s * 50, 7.5), 3.6, 3.6, IRON, 0.5, 0.1)
    # Walls: basalt around an iron post
    for s, x0 in ((-1, LEFT - 32), (1, LEFT + AIR_W)):
        m = (cv.y >= TOP) & (cv.y < FLOOR - 47) & (cv.x >= x0) & (cv.x < x0 + 32)
        n = np.floor((cv.x - x0) / 10.7)
        step = np.floor((cv.y + 20 * noise(n, n * 0 + s, 9)) / 20)
        u = ((cv.x - x0) / 10.7) % 1
        cv.put(
            m, BASALT, 0.3 + 0.3 * np.where(u < 0.3, 0.9, np.where(u < 0.75, 0.5, 0.1)) + 0.14 * noise(n, step, 8), 0.5
        )
        cv.blend(m & (((cv.x - x0) % 10.7 < 1) | ((cv.y + 20 * noise(n, n * 0 + s, 9)) % 20 < 1)), NIGHT, 0.45)
        post = x0 + (23 if s < 0 else 2)
        cv.post(post, TOP, 7, FLOOR - 48 - TOP, IRON, 0.0, 0.5)
        for k in range(5):
            cv.beam(post - 1, TOP + 10 + k * 22, 9, 3, BRASS, 0.0, 0.4)
        cv.beam(x0 - 3, FLOOR - 52, 38, 6, IRON, 0.1, 0.5)
        for x in (x0 + 4, x0 + 16, x0 + 28):
            cv.ball(x, FLOOR - 49, 1.6, 1.6, BRASS, 0.4)
    # The floor: iron plates, a seam between each two, rivets
    plates = cv.box(LEFT - 32, FLOOR, AIR_W + 64, 16)
    n = np.floor((cv.x - LEFT) / 64)
    cv.put(plates, IRON, 0.52 + 0.06 * (noise(n, n * 0, 4) - 0.5) - (cv.y > FLOOR + 9) * 0.26)
    cv.put(cv.box(LEFT - 32, FLOOR, AIR_W + 64, 1.5), IRON, 0.86)
    cv.blend(plates & ((cv.x - LEFT) % 64 < 1.4), (255, 120, 40), 0.5)
    cv.blend(plates & (np.abs(cv.y - FLOOR - 9) < 0.5), NIGHT, 0.6)
    for k in range(-1, 11):
        for dx in (4, 28):
            cv.ball(LEFT + k * 32 + dx, FLOOR + 5, 1.2, 1.2, IRON, 0.4, 0.14)
    cv.rim(NIGHT, 0.5)
    cv.alpha[cv.box(LEFT, TOP, AIR_W, AIR_H)] = 0
    cv.alpha[cv.box(LEFT - 32, FLOOR - 46, 32, 46) | cv.box(LEFT + AIR_W, FLOOR - 46, 32, 46)] = 0


COALS_W, COALS_H = 24, 40


def coals(cv: Canvas, look: int) -> None:
    """A cage of iron on a chain."""
    ramp = (mix(BASALT[:5], DEPTH, 0.1), EMBER, BLUE)[look]
    cv.limb(((12, 0), (12, 10)), (0.8, 0.8), IRON, 0.0)
    for s in (-1, 1):
        cv.limb(((12, 9), (12 + s * 8, 17)), (0.6, 0.6), IRON, 0.0)
    for k, (x, y, r) in enumerate(((7.4, 21, 3.4), (16.4, 21, 3.6), (12, 19, 3.8), (9, 25, 3.6), (15, 25, 3.5))):
        cv.ball(x, y, r, r * 0.9, ramp, 0.4, 0.1 * (k % 3))
    if look:
        for k, (x, high) in enumerate(((8.6, 8), (12.4, 12), (16, 7))):
            flame(cv, x, 19, 2.7, high, k, ramp[2:], k)
    bowl = (((cv.x - 12) / 9.4) ** 2 + ((cv.y - 21) / 11) ** 2 < 1) & (cv.y > 21)
    cv.put(bowl & ((((cv.x - 12) % 4.2) < 1.5) | (cv.y > 28)), IRON, 0.5 - 0.03 * (cv.x - 12), 0.4)
    cv.beam(2, 20, 20, 2.6, IRON, 0.1, 0.5)
    cv.rim(NIGHT, 0.45 if look == 0 else 0.22)


def gate(cv: Canvas) -> None:
    """A leaf of the gates: an iron plate, rivets, the keeper's flame cut through; 16x48."""
    cv.put(cv.box(0, 0, 16, 48), IRON, 0.46 - 0.02 * np.abs(cv.x - 6))
    flame(cv, 8, 33, 5.6, 20, 1, EMBER, 1)
    for y in (3, 39):
        cv.beam(0, y, 16, 5, BASALT, 0.1, 0.5)
        for x in (3, 8, 13):
            cv.ball(x, y + 2.4, 1.2, 1.2, BRASS, 0.4)
    cv.blend(cv.box(0, 0, 1, 48) | cv.box(15, 0, 1, 48), NIGHT, 0.5)


def plate(cv: Canvas, hot: bool) -> None:
    """What hangs on the chains; 52x12, the top 2 px down."""
    ramp = mix(IRON, (255, 150, 70), 0.0)
    cv.put(cv.box(2, 2, 48, 7), ramp, 0.94 - 0.13 * (cv.y - 2), 0.0)
    cv.put(cv.box(2, 7.6, 48, 2.4), BRASS, 0.6 - 0.2 * (cv.y - 7.6), 0.4)
    if hot:
        cv.put(cv.box(3, 3, 46, 5), EMBER, 0.72 - 0.05 * np.abs(cv.x - 26) * 0.4)
    for x in (6, 46):
        cv.ball(x, 4.6, 2.2, 2.2, BRASS, 0.5)
    for x in (16, 26, 36):
        cv.ball(x, 5, 1.1, 1.1, ramp, 0.4, 0.1)
    cv.rim(NIGHT, 0.5)


def chain(cv: Canvas) -> None:
    """16 px of it: a link from the front, a link from the side."""
    ring = cv.disc(4, 4, 2.6, 4.6) & ~cv.disc(4, 4, 1.1, 2.9)
    cv.put(ring, IRON[1:], 0.7 - 0.1 * (cv.x - 2))
    cv.put(cv.box(3.1, 7, 1.9, 9), IRON[1:], 0.6, 0.5)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="write the hall as it stands in the caldera")
    args = ap.parse_args()
    save("entities/boss/fire_hall/back.png", AIR_W, AIR_H, back)
    save("entities/boss/fire_hall/front.png", HALL_W, HALL_H, front)
    for look in range(3):
        save(f"entities/boss/coals/{look}.png", COALS_W, COALS_H, lambda cv, k=look: coals(cv, k))
    save("entities/boss/fire_gate/0.png", 16, 48, gate)
    for k in range(2):
        save(f"entities/boss/plate/{k}.png", 52, 12, lambda cv, hot=bool(k): plate(cv, hot))
    save("entities/boss/chain/0.png", 8, 16, chain)
    if args.preview:
        out = Image.new("RGB", (HALL_W * 2, HALL_H * 2), (122, 62, 58))
        for name in ("sky", "rim", "crows", "lake", "near", "chains"):
            path = os.path.join(HIGH, f"entities/boss/fire_hall/view_{name}.png")
            if os.path.exists(path):
                img = Image.open(path).convert("RGBA").crop((262 * 2, 0, 378 * 2, 224))
                out.paste(img, ((LEFT + 102) * 2, (TOP + 4) * 2), img)
        for name, x, y in (("fire_hall/back", LEFT, TOP), ("fire_hall/front", 0, 0)):
            img = Image.open(os.path.join(HIGH, "entities/boss", name + ".png"))
            out.paste(img, (x * 2, y * 2), img)
        for i, x in enumerate((24, 72, 104, 216, 248, 298)):
            img = Image.open(os.path.join(HIGH, f"entities/boss/coals/{(1, 2, 0)[i % 3]}.png"))
            out.paste(img, ((LEFT + x - 12) * 2, (TOP + 2) * 2), img)
        link = Image.open(os.path.join(HIGH, "entities/boss/chain/0.png"))
        for x in (72, 248):
            for dx in (-20, 20):
                for k in range(8):
                    at = ((LEFT + x + dx - 4) * 2, (TOP + 120 - 14 - k * 16) * 2)
                    if at[1] >= TOP * 2:
                        out.paste(link, at, link)
            img = Image.open(os.path.join(HIGH, "entities/boss/plate/0.png"))
            out.paste(img, ((LEFT + x - 26) * 2, (TOP + 118) * 2), img)
        for x in (LEFT - 16, LEFT + AIR_W):
            img = Image.open(os.path.join(HIGH, "entities/boss/fire_gate/0.png"))
            out.paste(img, (x * 2, (FLOOR - 48) * 2), img)
        out.save(args.preview)
    print("the forge is drawn")


if __name__ == "__main__":
    main()
