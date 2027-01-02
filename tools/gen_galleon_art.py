"""The sunken dragon ship of level 23: everything of her that is not ground.

The planks you walk on are tiles. Behind them stand these pictures
(map_data["scenery"], scripts/background_arch.py): the far side of the hull
with its ribs and gun ports, the guns, the cargo, the two cabins, the masts'
ropes and what is left of the sails, and the inside of the dragon's head.

    bow     the front half of the hull, open at the break, and the foremast's rigging
    stern   the back half with the gun deck, the hold and both cabins
    rig     the mainmast's sails and ropes
    jib     the ropes and the small sails over the bowsprit
    mizzen  the slanting yard over the stern, with its torn sail
    head    the dragon's horns, mane, eye and mouth

Places are in the level's tiles (`deck`, `keel`, `aft` and `torn` are the lines
the level's tiles follow too), so a picture fits its level to the pixel.

Usage:
    python tools/gen_galleon_art.py [--only NAME] [--low]
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from typing import Callable

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools.art_canvas import HIGH, LOW, NIGHT, Canvas, noise, rgb  # noqa: E402

T = 16
# name: first and last column (an odd number of them), top row, the ground row it stands on
PIECES = {
    "bow": (2, 46, -13, 45),
    "stern": (54, 114, -15, 45),
    "rig": (28, 84, -37, 12),
    "mizzen": (76, 104, -32, -13),
    "jib": (-28, 28, -13, 12),
    "head": (-20, 6, 9, 29),
}

WALL = rgb("1b1525", "241b2b", "2e2230", "3a2a34", "483439")  # the hull's far side, in the dark
RIB = rgb("2a1d2a", "3a2830", "4e3638", "644842", "7a5a4c")
IRON = rgb("161826", "24283a", "383e52", "565e74", "8088a0")
BRASS = rgb("4a3024", "7a4e2a", "b07c34", "dcb04c", "fbe28a")
CLOTH = rgb("6e6a78", "90887e", "b4a68c", "d2c4a2", "e9dfc2")
ROPE = rgb("3a2c34", "5c463e", "86684c")
SILK = rgb("3a1424", "5c1e2c", "86303a", "ac4a46")
SEA = (64, 132, 190)
LAMP = (255, 196, 104)
EMBER = rgb("7a1e1e", "c8401e", "f6882a", "ffd070", "fff4c4")
TORN = (0, 2, 1, 3, 1, 0, 2, 4, 2, 1, 3, 0, 1, 2, 0, 3, 1, 2, 4, 1, 0, 2, 1, 3, 0, 2, 1, 0, 2, 3)


# --- the ship's lines, in tiles ------------------------------------------------------
def deck(x: np.ndarray) -> np.ndarray:
    front = 21 - 4.5 * np.maximum(0, (30 - x) / 28) ** 1.6
    return np.where(x < 50, front, np.where(x < 76, 12, 7))


def keel(x: np.ndarray) -> np.ndarray:
    return np.where(x < 24, 46 - 28.0 * (np.maximum(0, 24 - x) / 22) ** 2.3, 46)


def aft(y: np.ndarray) -> np.ndarray:
    return 107 - np.where(y < 16, 0, 15 * (np.maximum(0, y - 16) / 31) ** 1.8)


def torn(y: np.ndarray, front: bool) -> np.ndarray:
    row = np.floor(y).astype(int)
    if front:
        return 45 - np.array(TORN)[row % 30]
    return 55 + np.array(TORN)[(row * 7 + 3) % 30] + np.where(row > 34, 2, 0)


class Ship(Canvas):
    """A canvas in the level's tiles, which paints small things in a small window."""

    def __init__(self, name: str, scale: float) -> None:
        self.x0, x1, self.y0, self.foot = PIECES[name]
        super().__init__((x1 - self.x0 + 1) * T, (self.foot - self.y0) * T + 1, scale)
        self.tx, self.ty = self.x / T + self.x0, self.y / T + self.y0

    def at(self, tx: float, ty: float) -> tuple:
        return (tx - self.x0) * T, (ty - self.y0) * T

    def stamp(self, tx: float, ty: float, w: int, h: int, draw: Callable[[Canvas], None], wet: bool = False) -> None:
        """`draw` on a canvas of w x h pixels whose top left is at tile (tx, ty)."""
        part = Canvas(w, h, self.scale)
        draw(part)
        left, top = (round(v * self.scale) for v in self.at(tx, ty))
        rows, cols = part.alpha.shape
        y0, x0 = max(0, -top), max(0, -left)
        y1, x1 = min(rows, self.alpha.shape[0] - top), min(cols, self.alpha.shape[1] - left)
        if y1 <= y0 or x1 <= x0:
            return
        on = part.alpha[y0:y1, x0:x1] > 0
        self.rgb[top + y0 : top + y1, left + x0 : left + x1][on] = part.rgb[y0:y1, x0:x1][on]
        self.alpha[top + y0 : top + y1, left + x0 : left + x1][on] = 255

    def line(self, a: tuple, b: tuple, sag: float = 0.0, width: float = 1.0, tone: int = 1) -> None:
        """A rope from tile to tile, hanging through by `sag` tiles."""
        (ax, ay), (bx, by) = a, b
        if abs(bx - ax) >= abs(by - ay):
            t = np.clip((self.tx - ax) / (bx - ax), 0, 1)
            inside = (self.tx >= min(ax, bx)) & (self.tx <= max(ax, bx))
            off = (self.ty - (ay + (by - ay) * t + 4 * sag * t * (1 - t))) * T
        else:
            t = np.clip((self.ty - ay) / (by - ay), 0, 1)
            inside = (self.ty >= min(ay, by)) & (self.ty <= max(ay, by))
            off = (self.tx - (ax + (bx - ax) * t + 4 * sag * t * (1 - t))) * T
        self.flat(inside & (np.abs(off) <= width / 2), ROPE[tone])

    def shrouds(self, top: tuple, feet: tuple, foot_row: float, ropes: int = 4) -> None:
        """Ropes fanning from a mast's top to the deck, with rungs to climb on."""
        ends = np.linspace(feet[0], feet[1], ropes)
        for x in ends:
            self.line(top, (x, foot_row), width=1.1)
        t = (self.ty - top[1]) / (foot_row - top[1])
        lo = top[0] + (ends.min() - top[0]) * t
        hi = top[0] + (ends.max() - top[0]) * t
        rung = (np.floor(self.y) % 11 == 0) & (self.tx >= lo) & (self.tx <= hi) & (t > 0.12) & (t < 1)
        self.flat(rung, ROPE[0])

    def sail(self, left: float, right: float, top: float, foot: float, belly: float, seed: int, holes: tuple = ()):
        """A torn square sail on its yard: cloth in lengths, patches, a ragged foot."""
        t = (self.ty - top) / (foot - top)
        bow = belly * np.sin(np.clip(t, 0, 1) * math.pi * 0.85)
        lo, hi = left + bow * 0.7, right + bow
        u = (self.tx - lo) / (hi - lo)
        rag = 0.10 * np.sin(u * 23 + seed) + 0.07 * np.sin(u * 51 + seed * 2) + 0.16 * np.sin(u * 7 + seed * 3)
        side = 0.02 * np.sin(self.ty * 3 + seed) + 0.012 * np.sin(self.ty * 8.3)
        on = (t >= 0) & (u > side) & (u < 1 + side) & (t < 0.82 + rag)
        for hx, hy, r in holes:
            a = np.arctan2(self.ty - hy, self.tx - hx)
            wob = 1 + 0.26 * np.sin(a * 2 + seed) + 0.16 * np.sin(a * 3 + seed * 2) + 0.07 * np.sin(a * 11)
            on &= ((self.tx - hx) ** 2 + (self.ty - hy) ** 2) > (r * wob) ** 2
        seam = np.abs(((u * 6) % 1) - 0.5) > 0.47
        fold = 0.5 + 0.22 * np.sin(u * 19 + t * 3 + seed) + 0.25 * (0.5 - t) - 0.18 * (u < 0.12)
        self.put(on, CLOTH, fold - 0.16 * seam)
        band = on & (np.abs(t - 0.34) < 0.035)
        self.blend(band, SILK[2], 0.55)
        edge = self.edge(on, 0, 1, 1 + self.fine) | self.edge(on, 1, 0) | self.edge(on, -1, 0)
        self.blend(edge, ROPE[0], 0.55)
        self.grain(on, "y", 0.06, seed, 20)

    def wall(self, on: np.ndarray, holes: tuple = ()) -> np.ndarray:
        """The far side of the hull: planks, nails, ribs, and holes the sea shines through."""
        for hx, hy, rx, ry in holes:
            plank = np.floor(self.y / 9)  # every plank is broken off at its own length
            reach = rx * np.sqrt(np.clip(1 - (((plank + 0.5) * 9 / T + self.y0 - hy) / ry) ** 2, 0, 1))
            left = reach * (0.7 + 0.7 * noise(plank, plank * 0 + hx, 11)) - 0.1 * (self.y % 9 > 4)
            right = reach * (0.7 + 0.7 * noise(plank, plank * 0 + hx, 12)) - 0.1 * (self.y % 9 < 4)
            on = on & ((self.tx < hx - left) | (self.tx > hx + right) | (reach <= 0))
        row = np.floor(self.y / 9)
        shade = noise(row, np.floor((self.x + 37 * (row % 5)) / 74), 5)
        tone = 0.34 + 0.34 * shade + 0.10 * ((self.y % 9) < 1.5) - 0.34 * ((self.y % 9) >= 8)
        joint = ((self.x + 37 * (row % 5)) % 74) < 1
        self.put(on, WALL, tone - 0.3 * joint)
        self.grain(on, "x", 0.12, 3, 26)
        nail = (((self.x + 37 * (row % 5)) % 74 - 4) ** 2 + (self.y % 9 - 4) ** 2) < 1.2
        self.blend(nail & on, IRON[3], 0.45)
        return on

    def ribs(self, on: np.ndarray, first: float, step: float = 4) -> None:
        u = ((self.tx - first) % step) * T
        rib = on & (u < 7)
        self.put(rib, RIB, 0.18 + 0.5 * np.sin(np.clip(u / 7, 0, 1) * math.pi) * (0.6 + 0.3 * u / 7))
        self.blend(on & (u >= 7) & (u < 10), NIGHT, 0.45)
        self.grain(rib, "y", 0.16, 9, 14)

    def beams(self, on: np.ndarray, row: float) -> None:
        """A deck's beams under the planks over it."""
        v = (self.ty - row) * T
        lying = on & (v >= 0) & (v < 5)
        self.put(lying, RIB, 0.7 - 0.13 * v)
        self.blend(on & (v >= 5) & (v < 9), NIGHT, 0.5)


# --- things that stand and hang in her -------------------------------------------------
def port(c: Canvas) -> None:
    c.put(c.box(0, 0, 26, 22), RIB, 0.75 - 0.03 * c.y, 0)
    hole = c.box(3, 3, 20, 16)
    c.put(hole, [(24, 62, 104), (38, 92, 142), SEA, (110, 178, 220)], 0.95 - c.y / 24)
    c.flat(c.box(3, 3, 20, 2), NIGHT)
    c.flat(c.box(12.5, 3, 1, 16), IRON[1])
    for x in (1.5, 24.5):
        c.ball(x, 2, 1.2, 1.2, IRON)


def gun(c: Canvas) -> None:
    """A gun on its carriage, 44 x 22, muzzle to the right."""
    c.beam(4, 13, 25, 4, RIB, 0.1)
    c.put(c.poly([(6, 13), (10, 8), (24, 8), (27, 13)]), RIB, 0.5)
    c.limb([(7, 7), (26, 6), (40, 5)], [4.6, 3.8, 3.0], IRON, 0.5)
    c.limb([(40, 5), (42, 5)], [3.8, 3.8], IRON, 0.3, 0.1)
    for x in (14, 24, 33):
        c.put(c.box(x, 1.5, 1.6, 9.5), BRASS, 0.9 - 0.08 * c.y)
    c.ball(3, 7, 1.9, 1.9, IRON, 0.3)
    for x in (10, 24):
        c.ball(x, 18, 3.8, 3.8, RIB, 0.5)
        c.ball(x, 18, 1.2, 1.2, IRON, 0)


def lamp(c: Canvas) -> None:
    """A ship's lantern on its chain, still burning, 14 x 30."""
    c.flat(c.box(6.5, 0, 1, 12) & (c.y % 3 < 2), IRON[3])
    c.put(c.box(3, 12, 8, 2), BRASS, 0.7)
    c.put(c.box(3.5, 14, 7, 9), EMBER, 1.1 - 0.16 * np.hypot(c.x - 7, c.y - 19))
    for x in (3, 6.6, 10.2):
        c.flat(c.box(x, 14, 0.9, 9), BRASS[1])
    c.put(c.box(2.5, 23, 9, 2), BRASS, 0.6)


def great_lamp(c: Canvas) -> None:
    """The lantern at a ship's stern, as high as a man, 32 x 46."""
    glow = np.hypot((c.x - 16) / 9, (c.y - 26) / 12)
    c.put(c.poly([(7, 14), (25, 14), (22, 42), (10, 42)]), EMBER, 1.15 - 0.75 * glow)
    for x in (7, 12.6, 18.4, 24):
        lean = (16 - x) * 0.011 * (c.y - 14)
        c.put((np.abs(c.x - x - lean) < 0.8) & (c.y > 13) & (c.y < 42), BRASS, 0.4)
    c.put(c.poly([(4, 14), (28, 14), (20, 6), (12, 6)]), BRASS, 0.9 - 0.05 * c.y)
    c.ball(16, 4, 2.6, 3, BRASS, 0.3)
    c.put(c.box(9, 41, 14, 3), BRASS, 0.6)


def barrel(c: Canvas) -> None:
    belly = 8 + 1.6 * np.sin(np.clip(c.y / 20, 0, 1) * math.pi)
    u = (c.x - 10) / belly
    on = (np.abs(u) <= 1) & (c.y >= 0) & (c.y < 20)
    c.put(on, RIB, 0.78 - 0.42 * np.abs(u + 0.25) - 0.25 * (np.abs((u * 3.2) % 1 - 0.5) > 0.44))
    for y in (3, 15):
        c.put(on & c.box(0, y, 20, 2), IRON, 0.8 - 0.5 * np.abs(u))


def crate(c: Canvas) -> None:
    c.put(c.box(0, 0, 22, 18), RIB, 0.45 + 0.1 * (c.y % 6 < 4.6))
    c.put(c.box(0, 0, 22, 18) & ~c.box(3, 3, 16, 12), RIB, 0.72)
    c.put(c.box(3, 3, 16, 12) & (np.abs((c.x - 3) * 0.75 - (c.y - 3)) < 1.6), RIB, 0.7)


def treasure(c: Canvas) -> None:
    """A heap of gold with a chest on it, 96 x 40."""
    hill = 40 - 21 * np.exp(-(((c.x - 52) / 27) ** 2)) - 6 * np.exp(-(((c.x - 20) / 10) ** 2))
    gold = c.y > hill
    c.put(gold, BRASS, 0.28 + 0.6 * noise(np.floor(c.x / 2), np.floor(c.y / 1.5), 4) - 0.012 * (c.y - hill))
    c.put(c.box(36, 8, 30, 14), RIB, 0.75 - 0.03 * (c.y - 8), 0.5)
    lid = c.poly([(34, 7), (38, -3), (66, -3), (68, 7)])
    c.put(lid, RIB, 0.85 - 0.06 * np.abs(c.y - 1))
    for x in (38, 50, 62):
        c.put(c.box(x, -3, 2.4, 25), BRASS, 0.65)
    c.put(c.box(38, 7, 26, 2.5), BRASS, 0.95)
    for x, y, col in ((24, 32, (226, 70, 90)), (72, 30, (96, 220, 190)), (44, 27, (130, 170, 255))):
        c.ball(x, y, 2.4, 2, [tuple(v // 2 for v in col), col, (255, 250, 240)], 0.4)


def window(c: Canvas) -> None:
    """One of the great stern windows, 34 x 52, leaded, with an arch."""
    arch = (c.box(0, 17, 34, 35)) | c.disc(17, 17, 17, 17)
    c.put(arch, BRASS, 0.5 - 0.004 * c.y, 0)
    glass = c.box(3, 17, 28, 32) | c.disc(17, 17, 14, 14)
    c.put(glass, [(30, 74, 116), (52, 118, 164), (96, 172, 206), (176, 222, 232)], 0.95 - c.y / 58)
    lead = ((c.x - 3) % 7 < 1) | ((c.y + 1) % 8 < 1)
    c.flat(glass & lead, IRON[1])
    c.flat(glass & (np.abs(c.x - 17) < 1.2), BRASS[1])


def curtain(c: Canvas) -> None:
    fall = 0.5 + 0.35 * np.sin(c.x * 1.1 + 0.03 * c.y * np.sin(c.x))
    on = c.y < 62 - 5 * np.sin(c.x * 0.7) - 3 * np.sin(c.x * 1.9)
    c.put(on & (c.x < 15 + 2 * np.sin(c.y / 9)), SILK, fall)
    c.put(c.box(0, 0, 18, 3), BRASS, 0.7)


def shelf(c: Canvas) -> None:
    """Books and a globe, 46 x 40."""
    c.put(c.box(0, 0, 46, 40), RIB, 0.3)
    for y in (3, 21):
        c.flat(c.box(2, y, 42, 15), NIGHT)
        n = noise(np.floor(c.x / 3), np.floor(c.x * 0 + y), 8)
        book = c.box(2, y, 42, 15) & (c.y > y + 2 + 5 * n) & (c.x % 3 < 2.6)
        for k, col in enumerate(((120, 48, 50), (60, 84, 110), (132, 104, 62), (70, 96, 74))):
            c.flat(book & (np.floor(n * 4) == k), col)
        c.put(c.box(0, y + 15, 46, 3), RIB, 0.8)


def chart(c: Canvas) -> None:
    c.put(c.box(0, 0, 40, 24), CLOTH, 0.55 - 0.1 * noise(np.floor(c.x / 4), np.floor(c.y / 4), 2))
    c.flat(c.box(4, 4, 32, 16) & (np.abs(c.y - 12 - 4 * np.sin(c.x / 5)) < 0.8), (110, 80, 70))
    c.flat(c.disc(29, 8, 2.2) & ~c.disc(29, 8, 1.2), SILK[2])
    c.blend(c.edge(c.alpha > 0, 0, 1) | c.edge(c.alpha > 0, 1, 0), ROPE[0], 0.6)


# --- the pieces -------------------------------------------------------------------------
def shine(c: Ship, spots: list) -> None:
    """The lanterns' light on the planks around them."""
    for tx, ty, r in spots:
        d = np.hypot(c.tx - tx, c.ty - ty) / r
        c.blend(d < 1, LAMP, 0.34 * np.clip(1 - d, 0, 1) ** 1.6)


def bow(c: Ship) -> None:
    c.shrouds((28, -10.5), (20, 24.5), 20.5, 4)
    c.shrouds((28, -10.5), (31.5, 36), 21, 4)
    c.sail(20, 27.2, -6, 5, -1.6, 4, ((22.5, 1.2, 1.0),))
    c.sail(29, 35.6, -6, 5.5, 1.4, 7)
    c.sail(17.5, 27.2, 8, 18, -1.8, 2, ((20.5, 13, 1.3), (24.6, 11.5, 0.6)))
    c.sail(29, 38.5, 8, 17.5, 1.8, 9, ((34.5, 12.6, 1.6),))
    hull = (c.ty > deck(c.tx) + 1) & (c.ty < keel(c.tx) - 0.9) & (c.tx < torn(c.ty, True) + 0.7)
    fore = (c.ty > 13) & (c.ty < deck(c.tx) + 1) & (c.tx > 5) & (c.tx < 18)
    hull = c.wall(hull | fore, ((20, 37.5, 2.3, 1.9), (38, 35.6, 1.8, 1.3)))
    c.ribs(hull & ~fore, 1)
    c.beams(hull, 32)
    c.beams(hull & (c.tx > 15), 23)
    shine(c, [(21.9, 24.6, 4.4), (29, 24.6, 4.4), (12, 16, 3.6), (29, 34.6, 4.6)])
    for x in (20.2, 27.2, 34.4):
        c.stamp(x, 24.3, 26, 22, port)
    for x in (17, 24, 31):
        c.stamp(x + 0.3, 25.7, 44, 22, gun)
    for x, y in ((21.5, 23), (28.6, 23), (11.6, 14), (28.6, 32)):
        c.stamp(x, y, 14, 30, lamp)
    for x, y in ((25.4, 43.75), (26.8, 43.75), (26.1, 42.5), (30.6, 43.75)):
        c.stamp(x, y, 20, 20, barrel)
    for x, y in ((35.2, 42.9), (19, 42.9)):
        c.stamp(x, y, 22, 18, crate)


def stern(c: Ship) -> None:
    c.shrouds((81, -21), (76.5, 79), -4, 3)
    low = (c.ty > deck(c.tx) + 1) & (c.ty < 46) & (c.tx > torn(c.ty, False) - 0.7) & (c.tx < aft(c.ty))
    great = (c.ty > -3.5) & (c.ty < 8) & (c.tx > 77) & (c.tx < 107)
    small = (c.ty > -12.5) & (c.ty < -3) & (c.tx > 91) & (c.tx < 107)
    hull = c.wall(low | great | small, ((60.5, 27.5, 1.5, 1.2), (96.5, 33, 1.5, 1.8), (64.5, 38.5, 1.6, 1.1)))
    c.ribs(hull & low & ~great, 59)
    c.ribs(hull & great & ~small, 78, 7)
    for row, part in ((24, low), (14, low & (c.tx < 76)), (9, low & (c.tx > 77)), (35, low & (c.tx < 88)), (-3, great)):
        c.beams(hull & part, row)
    c.beams(hull & small, -12)
    lamps = [
        (80.2, 9),
        (97.2, 9),
        (72, 14),
        (88.5, 24),
        (79, 24),
        (66.6, 35),
        (83.6, 35),
        (81.5, -3),
        (97, -3),
        (94.4, -12),
        (100.5, -12),
    ]
    shine(c, [(x + 0.45, y + 1.2, 4.6) for x, y in lamps])
    # the gun deck: a port between every two guns
    for x in (70.2, 79, 87.4, 95.2, 101):
        c.stamp(x, 17.2, 26, 22, port)
    for x in (70.6, 78.6, 86.6, 96.4):
        c.stamp(x, 20.7, 44, 22, gun)
    for x in (80.4, 84.6, 90):
        c.stamp(x, 25, 26, 22, port)
    # the hold: cargo, and what she went down for
    c.stamp(64.6, 42.55, 96, 40, treasure)
    for x, y in ((73, 43.75), (74.3, 43.75), (73.6, 42.5), (82.6, 43.75), (84, 43.75)):
        c.stamp(x, y, 20, 20, barrel)
    for x, y in ((76, 43.9), (86.2, 43.9), (76.4, 42.75), (71.3, 32.9), (66, 32.9), (67.4, 32.9), (66.7, 31.75)):
        c.stamp(x, y, 22, 18, crate)
    # the great cabin: curtains, the charts, the windows over the rudder
    for x in (101.2, 103.9):
        c.stamp(x, 1.9, 34, 52, window)
    for x in (100, 106):
        c.stamp(x, 1.3, 18, 64, curtain)
    c.stamp(91, 3.2, 40, 24, chart)
    c.stamp(84, 4.5, 46, 40, shelf)
    # the captain's cabin
    c.stamp(97, -9.6, 34, 52, window)
    for x in (95.9, 99.2):
        c.stamp(x, -10.4, 18, 64, curtain)
    c.stamp(102.3, -6.5, 46, 40, shelf)
    c.stamp(92.4, -9, 40, 24, chart)
    for x, y in lamps:
        c.stamp(x, y, 14, 30, lamp)
    # the gallery over the rudder, and her great stern lantern
    for x in (108.2, 110.2, 112.2):
        c.limb([c.at(x + 1.2, -5.1), c.at(x + 0.5, -4.2), c.at(x - 1.4, -3.4)], [3, 2.6, 1.6], RIB, 0.3)
    c.limb([c.at(114, -5.6), c.at(114, -12)], [3.4, 2.6], RIB, 0.3)
    c.limb([c.at(107.6, -6.4), c.at(109.2, -8), c.at(110, -9.4)], [3.2, 2.8, 2.4], RIB, 0.3)
    rail = (c.tx > 108) & (c.tx < 113.6) & (c.ty > -7.3) & (c.ty < -6)
    c.put(rail & ((c.tx % 0.75) < 0.2), BRASS, 0.4)
    c.put(rail & (c.ty < -7.1), BRASS, 0.7)
    c.stamp(113, -14.75, 32, 46, great_lamp)


def rig(c: Ship) -> None:
    c.line((29, -10.5), (66, -32.5), 1.4)
    c.line((36.5, -4.6), (56, -16.6), 1.2, tone=0)
    c.line((68, -33), (81, -22), 0.8)
    c.shrouds((67, -33), (57, 62), 11.8, 5)
    c.shrouds((67, -16), (71.5, 75), 11.8, 4)
    c.sail(61, 65.8, -25, -17.5, -1.2, 5, ((63, -21.5, 0.7),))
    c.sail(58.4, 65.8, -16, -6.6, -1.8, 1, ((61.5, -11.5, 1.3),))
    c.sail(68.2, 72, -16, -8, 1.2, 8)
    c.sail(57, 65.8, -5, 8, -2.2, 3, ((60.4, 0.6, 1.6), (63.4, 3.8, 0.8)))
    c.sail(68.2, 72.6, -5, 6, 1.4, 6, ((71, -0.4, 0.8),))
    c.line((72.5, -28), (78, -27.6), 0.5)
    c.line((68, -33.5), (71, -35.5), 0.1)
    c.line((68, -31), (71, -30), 0.3)


def mizzen(c: Ship) -> None:
    def yard(x: float) -> float:
        return -27.5 + (x - 77.5) * 0.5

    c.line((81, -21.6), (78, -27), 0.3)
    c.line((81.5, -21.6), (91, -21), 1.2)
    c.line((81.5, -21.2), (100, -16.2), 2.2)
    c.line((92.6, -19.6), (97.2, -17.4), 0.9, tone=2)  # all that holds the broken end
    u = (c.tx - 79) / 20
    foot = yard(c.tx) + 7.6 * np.sin(np.clip(u, 0, 1) * math.pi) ** 0.8
    foot = foot + 0.5 * np.sin(c.tx * 2.1) + 0.3 * np.sin(c.tx * 4.7)
    on = (u > 0.02) & (u < 1) & (c.ty > yard(c.tx)) & (c.ty < np.minimum(foot, -13.6))
    a = np.arctan2(c.ty + 18.4, c.tx - 88)
    on &= np.hypot(c.tx - 88, c.ty + 18.4) > 1.2 * (1 + 0.3 * np.sin(2 * a + 1) + 0.14 * np.sin(3 * a))
    on &= (c.tx < 92.2 - 0.3 * np.sin(c.ty * 5)) | (c.tx > 96 + 0.3 * np.sin(c.ty * 4))
    lengths = np.abs((c.tx % 2.6) - 1.3) > 1.24
    c.put(on, CLOTH, 0.56 + 0.2 * np.sin(c.tx * 1.9 + c.ty * 0.5) - 0.16 * lengths)
    c.grain(on, "y", 0.06, 3, 20)
    c.blend(c.edge(on, 0, 1, 1 + c.fine) | c.edge(on, 1, 0) | c.edge(on, -1, 0), ROPE[0], 0.55)
    spar = (np.abs(c.ty - yard(c.tx)) < 0.3) & (c.tx > 77) & (c.tx < 103) & ((c.tx < 93.6) | (c.tx > 95.6))
    c.put(spar, RIB, 0.6 - 1.2 * (c.ty - yard(c.tx)))


def jib(c: Ship) -> None:
    for a, b in (((-27.5, -5.5), (27, -10.5)), ((-18, 0), (27, -7)), ((-7, 7), (27, 2))):
        c.line(a, b, 0.9)
    for (ax, ay), (bx, by), (fx, fy), seed in (
        ((-20, -4.6), (4, -6.6), (-9, 3.4), 2),
        ((1, 0.4), (22, -3.2), (9, 9.5), 5),
    ):
        px, py = c.at(ax, ay)
        qx, qy = c.at(bx, by)
        rx, ry = c.at(fx, fy)
        on = c.poly([(px, py), (qx, qy), (rx, ry)])
        rag = 0.5 * np.sin(c.tx * 2.3 + seed) + 0.3 * np.sin(c.tx * 5.1)
        on &= c.ty < np.maximum(ay, by) + (fy - ay) * 0.62 + rag
        hx, hy = c.tx - fx - 2, c.ty - (ay + fy) / 2 + 1
        a = np.arctan2(hy, hx)
        on &= np.hypot(hx, hy) > 1.0 + 0.35 * np.sin(2 * a + seed) + 0.15 * np.sin(3 * a)
        c.put(on, CLOTH, 0.62 + 0.13 * np.sin(c.tx * 1.1 + c.ty * 0.5) + 0.07 * np.sin(c.tx * 3.1) - 0.05 * (c.ty - ay))
        c.grain(on, "y", 0.06, seed, 20)
        c.blend(on & (np.abs(((c.tx - ax) * 0.5 + (c.ty - ay)) % 2.4 - 1.2) < 0.06), ROPE[0], 0.4)
        c.blend(c.edge(on, 0, 1) | c.edge(on, 1, 0) | c.edge(on, -1, 0) | c.edge(on, 0, -1), ROPE[0], 0.55)


def head(c: Ship) -> None:
    def horn(points: list, radii: list, ramp: list) -> None:
        c.limb([c.at(*p) for p in points], radii, ramp, 0.4)

    for k in range(6):  # the mane
        x = -3.5 + k * 1.5
        horn([(x, 20), (x + 1.2, 17 - 0.3 * k), (x + 3.0, 15.4 - 0.4 * k)], [9, 6, 0.6], SILK)
    horn([(-5, 19.5), (-4, 16.5), (-1.2, 14), (-1.6, 11.6)], [7, 5.5, 3.6, 0.6], BRASS)
    horn([(-9, 20.5), (-8.8, 18), (-6.8, 15.8), (-7.2, 13.8)], [6, 4.6, 3, 0.6], BRASS)
    horn([(-15.5, 23.2), (-18.6, 21.6), (-19.6, 18.6), (-18.4, 16.4)], [2.6, 2, 1.4, 0.5], BRASS)
    # the eye: still awake
    d = np.hypot((c.tx + 4.5) / 1.6, (c.ty - 23.5) / 1.6)
    c.put(c.box(*c.at(-6.2, 21.8), 3.4 * T, 3.4 * T), EMBER, 1.0 - 0.75 * d)
    c.flat((np.abs(c.tx + 4.9) < 0.22 * (1 - ((c.ty - 23.5) / 1.3) ** 2)) & (np.abs(c.ty - 23.5) < 1.3), NIGHT)
    # the mouth: dark, the throat glows
    mouth = (c.ty > 25.5) & (c.ty < 30) & (c.tx > -15)
    c.put(mouth, [(34, 14, 28), (52, 20, 34), (78, 30, 40), (112, 44, 46)], 0.15 + 0.045 * (c.tx + 15))
    fold = mouth & (((c.tx + 0.35 * (c.ty - 27.5) ** 2) % 2.2) < 0.35)
    c.blend(fold, NIGHT, 0.45)
    pit = (c.tx > -2.5) & (c.tx < 5.5) & (c.ty > 22.5) & (c.ty < 26.2)
    c.put(pit, [(40, 16, 30), (64, 24, 36), (92, 36, 44)], 0.9 - 0.2 * (c.ty - 22.5))


DRAW = {"bow": bow, "stern": stern, "rig": rig, "mizzen": mizzen, "jib": jib, "head": head}


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", choices=sorted(DRAW))
    ap.add_argument("--low", action="store_true", help="leave the HD twins as they are (a quick look)")
    args = ap.parse_args(argv)
    for name in [args.only] if args.only else DRAW:
        for root, scale in ((LOW, 1),) if args.low else ((LOW, 1), (HIGH, 2)):
            cv = Ship(name, scale)
            DRAW[name](cv)
            path = os.path.join(root, "shrine", "galleon", f"{name}.png")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            cv.image().save(path, optimize=True)
        print(name, f"{cv.w}x{cv.h}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
