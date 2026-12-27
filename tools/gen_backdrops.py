"""The land behind the levels: desert, Mars, lagoon, deep sea, caves and jungle, and the clouds.

Every world has a background (640x480, its top 640x360 is shown; it does not
move) and two or three strips, 640 px wide and tileable, that scroll at a share
of the camera's speed (scripts/atmosphere.py holds their depths and positions).
Light, haze and clouds come from tools/art_air.py:

    desert   pyramids in the haze; buttes, a palace by an oasis; dunes, a caravan
    mars     a shield volcano; mesas, needles and an arch of rock; craters
    lagoon   karst towers on the horizon; palm islands, huts on stilts, a boat
    deep     reefs, a whale, a drowned temple; a kelp forest and a wreck
    cave     far stalactites and stalagmites; nearer columns, crystals, mushrooms
    jungle   table mountains with waterfalls, a temple before the sun; giant trees; leaves and orchids

Large calm areas in a few tones that pale with the distance; the detail is in
the outlines and where light falls. The fine pictures (data/images_hd) have two
pixels per game pixel. In the coarse ones the strips are drawn in blocks of 2x2
pixels, as coarse as the tiles, so that they stay behind them.

Usage:
    python tools/gen_backdrops.py [--only WORLD] [--preview PATH [--low]]
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import copy
import math
from typing import Callable, Iterator

from gen_figures import HIGH, LOW, rgb, write
import numpy as np
from PIL import Image

import art_air as air
from art_canvas import Canvas

W = 640


def one(color: str) -> tuple[int, int, int]:
    return rgb(color)[0]


def mix(a, b, t: float):
    return tuple(round(p + (q - p) * t) for p, q in zip(a, b))


class Scene:
    """A strip or background of W x `h` game pixels at `k` pixels per game pixel."""

    def __init__(self, h: int, k: float) -> None:
        self.k, self.h = k, h
        ys, xs = np.mgrid[0 : round(h * k), 0 : round(W * k)]
        self.x, self.y = (xs + 0.5) / k, (ys + 0.5) / k
        self.rgb = np.zeros((*xs.shape, 3), np.uint8)
        self.on = np.zeros(xs.shape, bool)

    def dx(self, cx: float) -> np.ndarray:
        """Distance to `cx`, the short way round the strip."""
        return (self.x - cx + W / 2) % W - W / 2

    def put(self, mask: np.ndarray, tones, tone=0.0) -> None:
        """Paint `mask` in one of `tones` by `tone` (0..1)."""
        step = np.clip((np.broadcast_to(tone, mask.shape) * len(tones)).astype(int), 0, len(tones) - 1)
        self.rgb[mask] = np.array(tones, np.uint8)[step[mask]]
        self.on |= mask

    def veil(self, mask: np.ndarray, color, share: float) -> None:
        self.rgb[mask] = (self.rgb[mask] * (1 - share) + np.array(color) * share).round().astype(np.uint8)

    def clear(self, mask: np.ndarray) -> None:
        self.on &= ~mask

    def line(self, points, r0: float, r1: float, tones, tone=0.0) -> None:
        """A stroke through `points`, never thinner than a pixel."""
        r0, r1 = max(r0, 0.5 / self.k), max(r1, 0.5 / self.k)
        n = len(points) - 1
        for i, ((ax, ay), (bx, by)) in enumerate(zip(points, points[1:])):
            vx, vy = bx - ax, by - ay
            px, py = self.dx(ax), self.y - ay
            t = np.clip((px * vx + py * vy) / (vx * vx + vy * vy + 1e-9), 0, 1)
            r = r0 + (r1 - r0) * (i + t) / n
            self.put(np.hypot(px - vx * t, py - vy * t) <= r, tones, tone)

    def image(self) -> Image.Image:
        out = np.maximum(self.rgb, 1)  # pure black is the game's transparency color
        return Image.fromarray(np.dstack([out, self.on.astype(np.uint8) * 255]))


def noise(x: np.ndarray, cell: float, seed: int, smooth: bool = True) -> np.ndarray:
    """A line that wanders between 0 and 1 with a knot every `cell` px, tileable."""
    n = max(1, round(W / cell))
    knots = np.random.default_rng(seed).random(n)
    u = np.asarray(x) / W * n
    i = np.floor(u).astype(int)
    t = u - i
    if smooth:
        t = t * t * (3 - 2 * t)
    return knots[i % n] * (1 - t) + knots[(i + 1) % n] * t


def field(x: np.ndarray, y: np.ndarray, cell: float, seed: int) -> np.ndarray:
    """The same in two dimensions."""
    n = max(1, round(W / cell))
    knots = np.random.default_rng(seed).random((97, n))
    u, v = x / W * n, y / cell
    i, j = np.floor(u).astype(int), np.floor(v).astype(int)
    s, t = u - i, v - j
    s, t = s * s * (3 - 2 * s), t * t * (3 - 2 * t)
    a = knots[j % 97, i % n] * (1 - s) + knots[j % 97, (i + 1) % n] * s
    b = knots[(j + 1) % 97, i % n] * (1 - s) + knots[(j + 1) % 97, (i + 1) % n] * s
    return a * (1 - t) + b * t


def light(s: Scene, x: float, y: float, r: float, color, halo, reach: float = 300, share: float = 0.5) -> None:
    """The sun: its disc, a bright ring around it, and its light in the air."""
    air.glow(s, x, y, reach, halo, share)
    air.glow(s, x, y, r * 2.4, halo, 0.55, 1.0, 5)
    s.put(np.hypot(s.x - x, s.y - y) <= r, [color])


def rock_arch(s: Scene, cx: float, base: float, half: float, high: float, leg: float, tones, seed: int, side: float = 1,
              courses: float = 0.0) -> None:  # fmt: skip
    """Rock that wind or water has cut through, lit from the right; `courses`: the
    share of the beds that show as dark lines."""
    d = s.dx(cx) + 3 * side * np.sin((s.y - base) / high * 2.4)
    up = (base - s.y) / high
    worn = field(s.x, s.y, 15, seed) - 0.5
    lump = 0.13 * (noise(s.y * 4, 40, seed + 5) - 0.5) + 0.05 * (noise(s.x, 9, seed + 6, False) - 0.5)
    out = (np.abs(d / half) ** 2.6 + np.clip(up, 0, 9) ** 2.6) ** (1 / 2.6) + lump
    into = np.hypot(d / (half - leg), up * high / (high - leg * 1.25)) + 0.16 * worn
    m = (out < 1) & (into > 1) & (s.y < base) & (up > 0)
    shade = 0.46 + 0.3 * d / half + 0.26 * (noise(s.x + 0.2 * s.y, 7, seed + 2, False) - 0.5)
    under = (into < 1.17) & (up > 0.1)
    s.put(m, tones, np.where(under, shade - 0.3, shade))
    for i in range(round(courses * 6)):
        y = base - high * (0.18 + 0.15 * i) + 2 * noise(s.x, 40, seed + 8 + i)
        s.put(m & (np.abs(s.y - y) < 0.8) & (noise(s.x, 15, seed + 20 + i) > 0.4), tones[:1])
    s.put(m & (out > 0.955) & (up > 0.5) & (d > -half * 0.8), tones[-1:])


def boulders(s: Scene, spots, tones, seed: int = 1) -> None:
    """Stones that lie on the ground: (x, foot, radius) each."""
    for i, (x, y, r) in enumerate(spots):
        d = s.dx(x)
        round_ = np.hypot(d / r, (s.y - y) / (r * 0.78)) + 0.22 * (noise(s.x * 2 + s.y, 9, seed + i, False) - 0.5)
        m = (round_ < 1) & (s.y < y)
        s.put(m, tones, 0.5 + 0.4 * (d * 0.6 - (s.y - y + r * 0.4)) / r)


# --- desert --------------------------------------------------------------------


def butte(s: Scene, cx: float, top: float, base: float, half: float, tones, seed: int, steep=0.55) -> None:
    """A table of rock over a skirt of rubble, lit from the right."""
    d = s.dx(cx)
    t = (s.y - top) / (base - top)
    wear = (noise(s.y * 3, 40, seed) - 0.5) * min(half * 0.16, 5)
    step = np.floor(t * 9) / 9
    skirt = np.clip((t - steep) / (1 - steep), 0, 1)
    edge = np.where(t < steep, half * (0.93 + 0.13 * step) + wear, half * (1.0 + 1.25 * skirt**1.25))
    lip = top + 3.5 * (noise(s.x, 19, seed + 1, False) > 0.55) + 40 * (np.abs(d) > half * 0.93 + wear)
    m = (np.abs(d) < edge) & (s.y >= lip) & (s.y < base)
    flute = noise(s.x + 0.12 * s.y, 6.5, seed + 2, False)
    side = d / np.maximum(edge, 1)
    tone = 0.47 + 0.3 * side + 0.42 * (flute - 0.5)
    rubble = 0.55 + 0.26 * side + 0.34 * (noise(s.x - d * 0.45 * t, 9, seed + 3) - 0.5)
    s.put(m, tones, np.where(t < steep, tone, rubble))
    for i, at in enumerate((0.17, 0.3, 0.44)):
        y = top + at * (base - top) + 1.5 * noise(s.x, 40, seed + 5 + i)
        s.put(m & (np.abs(s.y - y) < 0.8) & (noise(s.x, 17, seed + 9 + i) > 0.35), tones[:1])
    s.put(m & (s.y < lip + 2.2), tones[-1:])
    s.put(m & (s.y >= lip + 2.2) & (s.y < lip + 4) & (side < 0.5), tones[:1])


def pyramid(s: Scene, cx: float, top: float, base: float, half: float, tones) -> None:
    d = s.dx(cx)
    t = (s.y - top) / (base - top)
    m = (np.abs(d) < half * t) & (s.y < base) & (t >= 0)
    ridge = d > half * t * 0.22
    s.put(m, tones, np.where(ridge, 0.9, 0.1))
    s.put(m & ridge & (np.mod(s.y - top, 11) < 1.2) & (noise(s.x + s.y * 9, 24, round(cx)) > 0.55), tones[1:2])
    s.put(m & (t < 0.11), tones[-1:])


def dune(s: Scene, cx: float, top: float, half: float, tones, sway: float = 1.0) -> None:
    """A crest that winds down toward the viewer, its lee in shadow."""
    d = s.dx(cx)
    u = np.clip(np.abs(d) / half, 0, 1)
    height = np.where(d < 0, (1 - u) ** 1.35, (1 - u) ** 1.9)
    line = top + (1 - height) * 70
    m = (s.y >= line) & (u < 1)
    down = s.y - top
    crest = down * 0.35 + 9 * sway * np.sin(down / 13)
    lee = d < crest - 1
    s.put(m, tones, np.where(lee, 0.3 + 0.004 * down, 0.7 - 0.002 * down))
    s.put(m & (s.y < line + 1.7) & (d > -half * 0.55), tones[-1:])
    s.put(m & (np.abs(d - crest) < 1.0) & (down < 46), tones[-1:])
    ripple = np.mod(down - 0.18 * d + 2.5 * np.sin(d / 17), 9)
    s.put(m & ~lee & (ripple < 0.9) & (noise(s.x, 21, round(cx)) > 0.52) & (down > 12), tones, 0.45)


def palm(s: Scene, x: float, base: float, high: float, lean: float, trunk, leaves, size: float = 1.0) -> None:
    pts = [(x + lean * t * t * high, base - high * t) for t in (0, 0.25, 0.5, 0.75, 1.0)]
    s.line(pts, 1.4 * size, 0.8 * size, trunk)
    tx, ty = pts[-1]
    for i, turn in enumerate((-172, -140, -108, -72, -40, -8)):
        a = math.radians(turn)
        r = (9.5 + 2 * (i % 2)) * size
        arc = [
            (tx + math.cos(a) * r * t, ty + math.sin(a) * r * 0.62 * t + 7.5 * size * t * t) for t in (0, 0.35, 0.7, 1)
        ]
        s.line(arc, 1.6 * size, 0.6 * size, leaves, 0.15 if turn < -90 else 0.85)


def desert_far(s: Scene) -> None:
    far = rgb("b9b4c0", "c8bdbf", "d6c6bf", "e4d2c2")
    rock = rgb("c2ab a4".replace(" ", ""), "cfb5a6", "dcc1aa", "eacfb0")
    s.put(s.y >= 150 - 7 * noise(s.x, 90, 1), [far[2]])
    pyramid(s, 128, 62, 152, 88, far)
    pyramid(s, 214, 96, 152, 54, far)
    pyramid(s, 60, 112, 152, 38, far)
    butte(s, 372, 92, 156, 40, far, 11)
    butte(s, 520, 74, 158, 58, far, 21)
    butte(s, 604, 108, 156, 24, far, 31)
    air.haze(s, 74, 158, (240, 226, 204), 0.72)
    for base, seed, tones in ((158, 5, rock[1:]), (168, 7, [rock[2], rock[3], (240, 218, 180)])):
        hill = base - 12 * noise(s.x, 107, seed) - 5 * noise(s.x, 40, seed + 1)
        s.put(s.y >= hill, tones[:1])
        s.put((s.y >= hill) & (s.y < hill + 1.6), tones[-1:])
        air.haze(s, base - 6, base + 24, (244, 222, 184), 0.6, s.y >= hill)
    s.put(s.y >= 194, [(243, 221, 184)])


def desert_mid(s: Scene) -> None:
    rock = rgb("a4694c", "b87a55", "cd9062", "e0a872", "f0c48c")
    wall = rgb("a9745a", "c4906c", "deb084", "f4d2a0")
    ground = 176 - 9 * noise(s.x, 128, 3) - 3 * noise(s.x, 32, 4)
    butte(s, 96, 62, 180, 40, rock, 41)
    butte(s, 158, 108, 180, 20, rock, 47, 0.4)
    butte(s, 470, 84, 180, 30, rock, 53)
    butte(s, 560, 36, 182, 46, rock, 59, 0.6)
    air.haze(s, 116, 186, (236, 190, 136), 0.5)
    s.put(s.y >= ground, [rock[2]])
    s.put((s.y >= ground) & (s.y < ground + 2), [rock[4]])
    # the palace: a wall with towers, a dome, dark doorways
    g = 172
    for x0, x1, top in ((286, 372, 146), (280, 294, 128), (364, 378, 132), (312, 346, 138)):
        m = (s.x >= x0) & (s.x < x1) & (s.y >= top) & (s.y < g + 6)
        s.put(m, wall, np.where((s.x - x0) / (x1 - x0) > 0.6, 0.65, 0.4))
        teeth = (s.x >= x0) & (s.x < x1) & (s.y >= top - 2.5) & (s.y < top) & (np.mod(s.x - x0, 5) < 2.6)
        s.put(teeth, [wall[2]])
        s.put(m & (s.y < top + 1.5), [wall[3]])
    dx, dy = s.x - 329, (s.y - 138) * 1.0
    dome = (np.hypot(dx / 14, dy / 15) <= 1) & (dy < 0)
    s.put(dome, rgb("2f8292", "46a3a6", "78c8b8"), 0.5 + dx / 30 - dy / 90)
    s.line([(329, 123), (329, 116)], 0.7, 0.5, rgb("f6cf78"))
    for x, y, r in ((329, 160, 4.5), (302, 163, 2.6), (356, 163, 2.6), (287, 138, 1.6), (371, 142, 1.6)):
        door = (np.abs(s.x - x) < r) & (s.y >= y) & (s.y < g if r > 2 else s.y < y + 5)
        s.put(door | ((np.hypot(s.x - x, s.y - y) < r) & (s.y < y + 1)), rgb("7c4c48"))
    trunk, leaf = rgb("8a5a48"), rgb("4e8a62", "74aa68")
    for x, h, lean in ((262, 24, -0.25), (272, 18, 0.2), (392, 27, 0.22), (402, 19, -0.18), (412, 23, 0.28)):
        palm(s, x, 172, h, lean, trunk, leaf)
    s.put(s.y >= 214, [rock[2]])


def camel(s: Scene, x: float, y: float, tones) -> None:
    for dx in (-3.6, -2.2, 2.4, 3.8):
        s.line([(x + dx, y - 5), (x + dx * 1.05, y)], 0.55, 0.5, tones)
    s.line([(x - 3.4, y - 6), (x + 3.6, y - 6)], 1.7, 1.7, tones)
    s.line([(x - 0.4, y - 8.2), (x + 0.6, y - 8.2)], 1.6, 1.4, tones)
    s.line([(x + 4.4, y - 6.4), (x + 6.6, y - 8), (x + 7, y - 11)], 0.9, 0.7, tones)
    s.line([(x + 7, y - 11), (x + 9, y - 10.6)], 0.9, 0.6, tones)


def desert_near(s: Scene) -> None:
    sand = rgb("c89a66", "d9b07a", "e8c78e", "f3dba6", "fdedc2")
    s.put(s.y >= 92, [sand[2]])
    for cx, top, half, sway in ((40, 46, 190, 1.0), (430, 40, 200, -1.0), (250, 62, 170, 1.0), (590, 66, 150, 1.0)):
        dune(s, cx, top, half, sand, sway)
    for i in range(4):
        x = 338 + i * 17
        u = abs(x - 430) / 200
        camel(s, x, 40 + (1 - (1 - u) ** 1.35) * 70 + 1, rgb("8c5c4c"))
    s.put(s.y >= 146, [sand[2]])


def desert_sky(s: Scene) -> None:
    air.gradient(
        s, ((0, one("2f86d6")), (120, one("66b0e6")), (220, one("aed8ea")), (290, one("ecead6")), (360, one("fbe4bc")))
    )
    light(s, 520, 70, 26, (255, 250, 228), (255, 244, 208), 330, 0.62)
    rng = np.random.default_rng(12)
    white = rgb("bcd9e8", "cde2ea", "deeaea", "eef2ea")
    for x, foot, wide, high, r in ((60, 226, 104, 24, 8), (330, 238, 150, 34, 10), (212, 247, 84, 15, 7),
                                   (600, 246, 92, 18, 7)):  # fmt: skip
        air.cumulus(s, rng, x, foot, wide, high, r, white, 1, 2, foot + 2)
    air.haze(s, 206, 300, one("f4e6c8"), 0.75)
    for x, y, length, thick, share in ((150, 56, 250, 9, 0.34), (392, 122, 230, 7, 0.3), (66, 150, 210, 7, 0.32),
                                       (590, 168, 230, 8, 0.36), (300, 28, 180, 5, 0.24)):  # fmt: skip
        air.wisp(s, x, y, length, thick, (255, 253, 244), share, x + y)


# --- Mars ------------------------------------------------------------------------


def mars_sky(s: Scene) -> None:
    air.gradient(
        s, ((0, one("a84f42")), (110, one("cb7552")), (220, one("e6a470")), (300, one("f5c994")), (360, one("fbdeb0")))
    )
    rng = np.random.default_rng(31)
    for _ in range(46):  # stars that the thin air lets through
        x, y, share = rng.uniform(0, W), 118 * rng.random() ** 1.5, rng.uniform(0.25, 0.65)
        s.veil((np.abs(s.x - x) < 0.5) & (np.abs(s.y - y) < 0.5), (255, 232, 206), share * (1 - y / 150))
    # the small, cold sun: the dust scatters blue around it
    light(s, 452, 92, 13, (255, 253, 246), (212, 220, 226), 190, 0.5)
    for x, y, length, thick, share in ((410, 44, 260, 8, 0.2), (110, 150, 270, 9, 0.24), (540, 168, 260, 9, 0.28),
                                       (270, 214, 300, 9, 0.3), (20, 232, 200, 7, 0.28)):  # fmt: skip
        air.wisp(s, x, y, length, thick, (255, 228, 190), share, x + y)
    moon = rgb("d8a488", "ecc4a4", "fae0c4")
    for x, y, r in ((120, 58, 19), (196, 104, 7)):
        d = np.hypot(s.x - x, s.y - y)
        lit = np.hypot(s.x - x - r * 0.35, s.y - y + r * 0.3)
        s.put(d <= r, moon, np.where(lit < r * 0.86, 0.9, np.where(lit < r * 1.12, 0.5, 0.1)))
        for cx, cy, cr in ((-0.3, 0.1, 0.22), (0.28, -0.3, 0.16), (0.2, 0.42, 0.18), (-0.1, -0.5, 0.12)):
            e = np.hypot(s.x - x - cx * r, s.y - y - cy * r)
            s.put((e < cr * r) & (d < r - 0.6), moon[:2], 0.6)
            s.put((e < cr * r * 0.7) & (d < r - 0.6), moon[:1])


def mars_far(s: Scene) -> None:
    tones = rgb("c98066", "d38d6e", "dd9b78", "e9b08a")
    d = s.dx(190)
    u = np.abs(d) / 250
    top = 44 + 104 * np.clip((u - 0.09) / 0.91, 0, 1) ** 0.62
    top = np.where(u < 0.09, 47 + 2 * np.cos(d / 5), top) + 2 * noise(s.x, 12, 4)
    m = (s.y >= top) & (u < 1)
    folds = noise(s.x - d * (s.y - 40) / 260, 11, 8)
    s.put(m, tones, 0.42 + 0.28 * np.sign(d) * np.minimum(u * 5, 1) + 0.36 * (folds - 0.5))
    s.put(m & (s.y < top + 1.6), tones[-1:])
    s.put(m & (u < 0.075) & (s.y < 52), tones[:1])
    for cx, half, high, seed in ((455, 52, 26, 5), (560, 66, 20, 7)):  # the rims of old craters
        butte(s, cx, 150 - high, 158, half, tones, seed, 0.5)
    air.haze(s, 70, 160, (246, 202, 152), 0.66)
    for base, seed, color in ((158, 14, tones[2]), (172, 16, tones[1])):
        hill = base - 10 * noise(s.x, 80, seed) - 4 * noise(s.x, 25, seed + 1)
        s.put(s.y >= hill, [color])
        s.put((s.y >= hill) & (s.y < hill + 1.5), [mix(color, (255, 224, 180), 0.35)])
        air.haze(s, base - 4, base + 22, (240, 186, 138), 0.5, s.y >= hill)
    s.put(s.y >= 196, [(224, 164, 122)])


def mars_mid(s: Scene) -> None:
    rock = rgb("893f36", "a0503f", "b6634a", "cc7a58", "e39a6e")
    ground = 196 - 8 * noise(s.x, 91, 3) - 4 * noise(s.x, 27, 4)
    butte(s, 70, 84, 200, 34, rock, 71)
    butte(s, 128, 132, 200, 18, rock, 77, 0.35)
    rock_arch(s, 462, 200, 66, 88, 25, rock, 91, 1, 0.8)
    butte(s, 545, 152, 200, 17, rock, 83, 0.4)
    for cx, top, half in ((292, 74, 15), (314, 112, 12), (330, 146, 10), (596, 60, 18), (618, 118, 12)):  # needles
        t = np.clip((s.y - top) / (198 - top), 0, 1)
        d = s.dx(cx) + 3 * np.sin(t * 3 + cx) - 3 * math.sin(cx)
        ledge = np.floor(t * 7 + 0.6 * noise(s.x, 20, cx)) / 7
        edge = half * (0.16 + 0.5 * ledge + 0.25 * t + 1.7 * np.clip(t - 0.62, 0, 1) ** 1.3)
        m = (np.abs(d) < edge) & (s.y >= top + np.abs(d) * 1.4) & (s.y < 200)
        flute = noise(s.x + 0.1 * s.y, 5, cx + 1, False) - 0.5
        s.put(m, rock, 0.45 + 0.36 * d / np.maximum(edge, 1) + 0.3 * flute)
        s.put(m & (np.mod(t * 7, 1) < 0.05) & (t < 0.65), rock[:1])
    air.haze(s, 118, 204, (226, 146, 104), 0.46)
    boulders(s, ((228, 197, 7), (240, 198, 4), (376, 198, 6), (520, 197, 5), (512, 198, 3), (180, 198, 5)), rock, 5)
    s.put(s.y >= ground, [rock[1]])
    s.put((s.y >= ground) & (s.y < ground + 2), [rock[3]])
    air.haze(s, 190, 226, rock[0], 0.4, s.y >= ground + 2)
    s.put(s.y >= 232, [rock[1]])


def mars_near(s: Scene) -> None:
    tones = rgb("6e2f2c", "853c33", "9a4a3b", "b25d46", "cd7a56")
    top = 62 - 20 * noise(s.x, 107, 21) - 7 * noise(s.x, 36, 22)
    m = s.y >= top
    s.put(m, [tones[1]])
    s.put(m & (s.y < top + 2), [tones[4]])
    s.put(m & (s.y >= top + 2) & (s.y < top + 5 + 5 * noise(s.x, 14, 23)), [tones[2]])
    for cx, cy, r in ((90, 78, 30), (330, 84, 40), (540, 76, 26), (214, 100, 18), (440, 108, 22)):  # craters
        d = np.hypot(s.dx(cx) / r, (s.y - cy) / (r * 0.3))
        s.put(m & (d < 1.16), tones, np.where(s.y < cy, 0.5, 0.75))
        s.put(
            m & (d < 1),
            tones,
            np.where(np.hypot(s.dx(cx - r * 0.12) / r, (s.y - cy - r * 0.07) / (r * 0.3)) < 0.92, 0.25, 0.0),
        )
    rng = np.random.default_rng(24)
    for _ in range(26):
        x, y, r = rng.uniform(0, W), rng.uniform(74, 124), rng.uniform(1.4, 3.6)
        d = np.hypot(s.dx(x) / r, (s.y - y) / (r * 0.75))
        s.put(m & (d < 1), tones, np.where(s.dx(x) - (s.y - y) > 0, 0.72, 0.1))
    s.put(s.y >= 140, [tones[1]])


# --- lagoon ----------------------------------------------------------------------

HORIZON = 318


def lagoon_sky(s: Scene) -> None:
    air.gradient(
        s,
        (
            (0, one("1696dc")),
            (130, one("4cbcec")),
            (240, one("96dcf2")),
            (HORIZON, one("e2f6ea")),
            (360, one("ecf8e4")),
        ),
    )
    light(s, 470, 76, 25, (255, 253, 234), (255, 252, 220), 330, 0.6)
    rng = np.random.default_rng(29)
    far, near = rgb("a4dcf0", "b8e5f2", "cceff4", "e0f6f6"), rgb("a0d8ee", "bde6f3", "dcf4f7", "f6fcf8")
    # the trade wind's clouds, all with their feet at one height
    for x, foot, wide, high, r, tones in ((250, 300, 220, 46, 11, far), (520, 302, 180, 36, 10, far),
                                          (30, 300, 150, 34, 10, far), (110, 288, 190, 84, 15, near),
                                          (372, 290, 150, 56, 12, near), (604, 286, 150, 66, 13, near)):  # fmt: skip
        air.cumulus(s, rng, x, foot, wide, high, r, tones, 1, 3, HORIZON)
    air.haze(s, 232, HORIZON - 4, one("e0f5ea"), 0.82)
    for x, y, length, thick, share in ((220, 52, 270, 9, 0.36), (586, 150, 220, 8, 0.36), (90, 128, 210, 7, 0.32),
                                       (330, 104, 160, 5, 0.26)):  # fmt: skip
        air.wisp(s, x, y, length, thick, (255, 255, 252), share, x + y)
    lagoon_water(s, HORIZON)


def lagoon_water(s: Scene, top: float = 0) -> None:
    """The open sea from its horizon at row `top`: light on it, thickest under the sun."""
    down = s.y - top
    m = down >= 0
    deep = ((0, one("a4e4e2")), (5, one("66cdd8")), (18, one("38aece")), (42, one("1f80b6")))
    step = np.floor(down / 1.5) * 1.5
    tone = np.dstack([np.interp(step, [d[0] for d in deep], [d[1][c] for d in deep]) for c in range(3)])
    s.put(m, [deep[0][1]])
    s.rgb[m] = tone.round()[m]
    for i in range(9):  # swell
        y = 4 + i * 4.6
        line = np.abs(down - y - 0.7 * np.sin(s.x / 640 * math.tau * (9 - i // 2) + i * 2)) < 0.3 + i * 0.07
        s.veil(line & (noise(s.x, 26 + 5 * i, 50 + i) > 0.42), (20, 96, 156), 0.3)
    s.put(m & (down < 1.2), rgb("d6f6ee"))
    rng = np.random.default_rng(3)
    for _ in range(150):
        y = 2 + 40 * rng.random() ** 1.5
        spread = 24 + y * 3
        x = 470 + rng.normal() * spread if rng.random() < 0.5 else rng.uniform(0, W)
        half = rng.uniform(1.5, 5) * (0.6 + y / 40)
        s.put(
            (np.abs(s.x - x) < half) & (np.abs(down - y) < 0.55),
            rgb("bdf0ea", "fffbe0"),
            0.9 if abs(x - 470) < spread else 0.1,
        )


def karst(s: Scene, cx: float, top: float, half: float, stone, green, seed: int, base: float = 80) -> None:
    """A steep limestone tower with a wood on its head."""
    d = s.dx(cx)
    t = np.clip((s.y - top) / (base - top), 0, 1)
    edge = half * (0.35 + 0.75 * np.sqrt(t)) + 2.2 * (noise(s.y * 6, 34, seed) - 0.5) - 2.2 * (t > 0.93)
    m = (np.abs(d) < edge) & (s.y >= top) & (s.y < base)
    s.put(m, stone, 0.45 + 0.38 * d / np.maximum(edge, 1) + 0.4 * (noise(s.x, 5, seed + 1, False) - 0.5))
    wood = top + (base - top) * (0.2 + 0.4 * noise(s.x, 8, seed + 2))
    s.put(
        m & (s.y < wood),
        green,
        0.45 + 0.35 * d / np.maximum(edge, 1) + 0.35 * (noise(s.x + s.y * 3, 6, seed + 3) - 0.5),
    )
    r = half * 0.42
    s.put(np.hypot(d, (s.y - top - r * 0.5) * 1.1) < r, green, 0.5 + 0.4 * d / r)
    s.put((np.abs(d) < edge * 0.9) & (s.y >= base) & (s.y < base + 9) & (np.mod(s.y - base, 3) > 1.3), stone[:1])


def lagoon_far(s: Scene) -> None:
    stone, green = rgb("7fb9c8", "93c9d0", "acd9d6"), rgb("68b2b0", "7cc4b4", "98d4bc")
    for i, (cx, top, half) in enumerate(((60, 30, 18), (92, 48, 13), (36, 56, 10), (286, 40, 16), (318, 22, 20),
                                         (350, 54, 11), (560, 46, 15), (590, 58, 9))):  # fmt: skip
        karst(s, cx, top, half, stone, green, 10 + i * 5)
    low = 80 - 5 * noise(s.x, 64, 3) * (noise(s.x, 107, 4) > 0.5)
    s.put((s.y >= low) & (s.y < 80), green[:1])
    air.haze(s, 34, 80, (206, 240, 236), 0.55, s.y < 80)


def island(s: Scene, cx: float, half: float, high: float, tones, seed: int, base: float = 80) -> None:
    d = np.abs(s.dx(cx)) / half
    top = base - high * np.clip(1 - d**2, 0, 1) - 1.5 * noise(s.x, 7, seed)
    m = (d < 1) & (s.y >= top) & (s.y < base)
    s.put(m, tones[:3], 0.3 + 0.3 * s.dx(cx) / half + 0.5 * (noise(s.x + s.y * 2, 6, seed + 1) - 0.4))
    beach = (d < 1.12) & (s.y >= base - 2.4 + d * 1.6) & (s.y < base)
    s.put(beach, tones[3:4])
    s.put((d < 1.0) & (s.y >= base) & (s.y < base + 8) & (np.mod(s.y - base, 3) > 1.3), rgb("3c9cae"))


def hut(s: Scene, x: float, base: float) -> None:
    wood, straw = rgb("6a5058", "94706a"), rgb("a07c5c", "caa270", "ecca90")
    for dx in (-6, -2, 2, 6):
        s.line([(x + dx, base - 7), (x + dx, base + 3)], 0.6, 0.6, wood)
    s.put((np.abs(s.x - x) < 8.5) & (s.y >= base - 8) & (s.y < base - 6.4), wood, 0.9)
    s.put((np.abs(s.x - x) < 6) & (s.y >= base - 15) & (s.y < base - 8), wood, np.where(s.x > x + 1, 0.9, 0.1))
    s.put((np.abs(s.x - x - 2.6) < 1.4) & (s.y >= base - 13) & (s.y < base - 8), rgb("ffdc90"))
    t = (s.y - base + 23) / 9
    roof = (np.abs(s.x - x) < 2 + 8.5 * t) & (t >= 0) & (t < 1)
    s.put(roof, straw, 0.4 + 0.05 * (s.x - x) + 0.25 * (np.mod(s.y, 3) < 1))


def lagoon_near(s: Scene) -> None:
    green = rgb("2f8c80", "449f82", "66b684", "f6e2b0")
    trunk, leaf = rgb("6c6a60"), rgb("23796c", "3f9a72")
    for i, (cx, half, high) in enumerate(((120, 46, 17), (404, 34, 13), (560, 26, 10))):
        island(s, cx, half, high, green, 40 + i * 7)
    for x, y, h, lean in ((96, 70, 24, -0.3), (110, 65, 32, 0.16), (134, 65, 26, 0.34), (396, 69, 27, -0.24),
                          (411, 68, 22, 0.3), (556, 71, 24, 0.24)):  # fmt: skip
        palm(s, x, y, h, lean, trunk, leaf, 1.15)
    hut(s, 176, 80)
    hut(s, 200, 81)
    s.put((np.abs(s.x - 164) < 14) & (s.y >= 72.6) & (s.y < 74), rgb("94706a"))
    # a boat with a battened sail
    x, base = 292, 82
    hull = (np.abs(s.x - x) < 13 - (s.y - base + 6) * 0.9) & (s.y >= base - 6) & (s.y < base)
    s.put(hull, rgb("6a4650", "8e5e58"), np.where(s.y < base - 4, 0.9, 0.1))
    s.line([(x, base - 6), (x, base - 34)], 0.7, 0.6, rgb("6a4650"))
    t = (s.y - base + 33) / 25
    sail = (t >= 0) & (t < 1) & (s.x > x - 2 - 5 * t) & (s.x < x + 8 + 6 * np.sqrt(np.clip(t, 0, 1)))
    s.put(sail, rgb("d86a58", "ef8a6c", "ffb088"), 0.2 + 0.07 * (s.x - x))
    s.put(sail & (np.mod(s.y - base + 33, 6) < 1), rgb("a84a4c"))
    s.put((np.abs(s.x - x) < 12) & (s.y >= base) & (s.y < base + 7) & (np.mod(s.y - base, 3) > 1.3), rgb("3c9cae"))


# --- deep sea --------------------------------------------------------------------


def deep_sky(s: Scene) -> None:
    air.gradient(
        s, ((0, one("48b4d0")), (40, one("2f97bf")), (130, one("1f70a0")), (250, one("154d7c")), (360, one("0d3460")))
    )
    for y0, seed, tone in (
        (286, 5, one("185585")),
        (308, 6, one("144a78")),
        (334, 7, one("103d69")),
    ):  # hills of the sea bed
        ridge = y0 - 44 * noise(s.x, 91, seed) - 12 * noise(s.x, 29, seed + 4) - 4 * noise(s.x, 11, seed + 8, False)
        m = s.y >= ridge
        s.put(m, [tone])
        s.veil(m & (s.y < ridge + 1.5), (86, 168, 200), 0.16)
        air.haze(s, y0 - 20, y0 + 40, one("154d7c"), 0.5, m)
    for x, w, lean, a in ((36, 30, 0.5, 0.2), (150, 58, 0.52, 0.2), (268, 20, 0.5, 0.18), (352, 74, 0.54, 0.22),
                          (476, 24, 0.52, 0.18), (566, 40, 0.5, 0.2)):  # fmt: skip
        d = np.abs(s.x - x - s.y * lean) / (w / 2 * (0.6 + s.y / 330))
        reach = np.clip(1 - np.floor(s.y / 3) * 3 / (250 + w), 0, 1) ** 1.15
        for part in (1.0, 0.72, 0.4):  # brighter toward its middle
            air.blend(s, (d < part) & (reach > 0), (170, 232, 240), a * 0.5 * reach)
    for i in range(7):  # the surface, seen from below
        y = 2 + i * 4.4 + 2.2 * np.sin(s.x / 640 * math.tau * (5 + i) + i * 1.9)
        band = np.abs(s.y - y) < (3.4 - i * 0.36) * (noise(s.x, 34, 60 + i) - 0.3)
        s.veil(band, (206, 246, 248), 0.4 - i * 0.045)


def shoal(s: Scene, x: float, y: float, wide: float, count: int, tones, seed: int) -> None:
    """Small fish that swim together, to the left."""
    rng = np.random.default_rng(seed)
    for _ in range(count):
        a, r = rng.uniform(0, math.tau), rng.random() ** 0.6
        fx, fy = x + math.cos(a) * r * wide, y + math.sin(a) * r * wide * 0.3 - math.cos(a) * r * 3
        long = rng.uniform(2.4, 3.6)
        d, up = s.dx(fx), s.y - fy
        body = np.hypot(d / long, up / (long * 0.36)) < 1
        tail = (d > long * 0.7) & (d < long * 1.6) & (np.abs(up) < (d - long * 0.6) * 0.75)
        s.put(body | tail, tones, 0.9 if rng.random() > 0.6 else 0.1)


def kelp(s: Scene, x: float, base: float, high: float, tones, seed: int, size: float = 1.0) -> None:
    phase, sway = seed * 1.7, 4 + seed % 4
    pts = [
        (x + sway * math.sin(u * high / 17 + phase) * (0.3 + 0.7 * u), base - high * u) for u in np.linspace(0, 1, 14)
    ]
    s.line(pts, 1.3 * size, 0.6 * size, tones)
    for i, (px, py) in enumerate(pts[1:-1]):
        side = 1 if i % 2 else -1
        s.line([(px, py), (px + side * 4.5 * size, py - 3 * size), (px + side * 7.5 * size, py - 6.5 * size)],
               1.5 * size, 0.5 * size, tones, 0.9 if side > 0 else 0.1)  # fmt: skip


def fan(s: Scene, x: float, base: float, r: float, tones) -> None:
    """A sea fan: branches out of one foot."""
    for turn in (-64, -40, -18, 4, 26, 48, 68):
        a = math.radians(turn)
        mid = (x + math.sin(a) * r * 0.5, base - math.cos(a) * r * 0.55)
        end = (x + math.sin(a * 1.12) * r, base - math.cos(a * 1.12) * r)
        s.line([(x, base), mid, end], 1.1, 0.6, tones, 0.9 if turn > 0 else 0.1)
        fork = (mid[0] + math.sin(a + 0.5) * r * 0.4, mid[1] - math.cos(a + 0.5) * r * 0.4)
        s.line([mid, fork], 0.7, 0.5, tones, 0.9 if turn > 0 else 0.1)


def whale(s: Scene, x: float, y: float, tones) -> None:
    d, up = (s.x - x) / 46, s.y - y
    back = -11 * np.sqrt(np.clip(1 - np.clip((d + 0.35) / 0.65, -1, 1) ** 2, 0, 1)) * (d <= -0.35)
    back = np.where(d > -0.35, -11 * np.clip(1 - (d + 0.35) / 1.35, 0, 1) ** 0.8, back)
    belly = np.where(
        d > -0.35,
        9 * np.clip(1 - (d + 0.35) / 1.2, 0, 1) ** 1.1,
        9 * np.sqrt(np.clip(1 - ((d + 0.35) / 0.65) ** 2, 0, 1)),
    )
    m = (up >= back) & (up < belly) & (d > -1) & (d < 1)
    s.put(m, tones[:2], np.where(up < back + 3.5, 0.9, 0.1))
    s.put(m & (up > belly * 0.35) & (d < 0.1), [tones[2]])
    s.put(m & (up > belly * 0.35) & (d < 0.1) & (np.mod(up, 2.2) < 0.7), [tones[0]])
    s.line([(x + 34, y - 1), (x + 44, y - 4), (x + 50, y - 8)], 3.0, 1.8, tones[:2], 0.9)
    s.line([(x + 49, y - 8), (x + 55, y - 15), (x + 61, y - 17)], 2.2, 0.7, tones[:2], 0.9)
    s.line([(x + 49, y - 8), (x + 57, y - 8), (x + 63, y - 5)], 2.2, 0.7, tones[:2], 0.1)
    s.line([(x - 14, y + 5), (x - 8, y + 13), (x + 1, y + 17)], 2.2, 0.9, tones, 0.1)
    s.put(np.hypot(s.x - x + 33, s.y - y - 0.5) < 0.9, [tones[3]])


def deep_far(s: Scene) -> None:
    ground = 178 - 18 * noise(s.x, 91, 31) - 6 * noise(s.x, 29, 32)
    whale(s, 470, 62, rgb("1b5784", "2f79a6", "4a96bc", "0e3560"))
    shoal(s, 250, 78, 34, 26, rgb("2a719c", "4a98bc"), 3)
    shoal(s, 40, 112, 22, 14, rgb("2a719c", "4a98bc"), 9)
    stone = rgb("1c5b88", "266c98", "347fa9", "4a98bc")
    for cx, half, high, leg in ((120, 62, 112, 22), (330, 40, 68, 15)):  # arches the sea has cut
        rock_arch(s, cx, 182, half, high, leg, stone, round(cx))
    # the drowned temple
    x, g, rock = 548, 172, stone
    for i, (half, y) in enumerate(((50, g), (44, g - 6), (38, g - 12))):
        s.put((np.abs(s.x - x) < half) & (s.y >= y - 6) & (s.y < y + 8), rock, 0.3 if i % 2 else 0.6)
        s.put((np.abs(s.x - x) < half) & (s.y >= y - 6) & (s.y < y - 5), [rock[3]])
    for i, dx in enumerate((-29, -17, -5, 7, 19, 31)):
        high = 40 if i not in (4,) else 17
        s.put((np.abs(s.x - x - dx) < 3) & (s.y >= g - 18 - high) & (s.y < g - 18), rock, 0.35 + 0.16 * (s.x - x - dx))
        s.put((np.abs(s.x - x - dx) < 4.2) & (s.y >= g - 18 - high) & (s.y < g - 16 - high), [rock[3]])
    s.put((s.x > x - 36) & (s.x < x + 14) & (s.y >= g - 66) & (s.y < g - 58), rock, 0.6)
    gable = (s.y - g + 82) / 16
    pediment = (np.abs(s.x - x + 11) < 25 * gable) & (gable > 0) & (gable < 1)
    s.put(pediment, rock, 0.6)
    s.put(pediment & (np.abs(s.x - x + 11) > 25 * gable - 2.4), [rock[3]])
    air.haze(s, 96, 190, (30, 94, 140), 0.42)
    rock = rgb("174f7c", "1c5a88", "246896", "3580aa")
    s.put(s.y >= ground, [rock[1]])
    s.put((s.y >= ground) & (s.y < ground + 1.8), [rock[3]])
    air.haze(s, 172, 214, (18, 70, 110), 0.7, s.y >= ground + 2)
    leaf = rgb("1c5a88", "2a7296")
    for i, (kx, high) in enumerate(
        ((22, 74), (40, 52), (212, 88), (232, 60), (250, 72), (404, 70), (420, 46), (616, 58))
    ):
        kelp(s, kx, 176, high, leaf, i)
    s.put(s.y >= 228, [(18, 70, 110)])


def deep_near(s: Scene) -> None:
    rock = rgb("0b2c50", "0f3860", "154872", "20628a")
    glow = rgb("2f9aa8", "8cf0e0")
    top = 160 - 18 * noise(s.x, 107, 41) - 8 * noise(s.x, 32, 42)
    for cx, high, half in ((60, 66, 16), (86, 38, 12), (470, 92, 18), (500, 54, 13)):  # towers of coral rock
        d = s.dx(cx)
        t = np.clip((s.y - (158 - high)) / high, 0, 1)
        edge = half * (0.55 + 0.6 * np.sqrt(t)) + 3 * (noise(s.y * 5, 40, round(cx)) - 0.5)
        m = (
            (np.abs(d) < edge)
            & (np.hypot(d / (half * 0.8), np.minimum(s.y - 166 + high, 0) / 8) < 1.6)
            & (s.y >= 158 - high)
            & (s.y < 166)
        )
        s.put(m, rock, 0.35 + 0.36 * d / np.maximum(edge, 1) + 0.3 * (noise(s.x + s.y, 7, 43) - 0.5))
        s.put(m & (s.y < 160 - high), [rock[3]])
    # the wreck: ribs, planks, a mast with rags of sail
    x, g = 300, 158
    d = (s.x - x) / 62
    deck = g - 26 - 17 * np.clip(-d, 0, 1) ** 2 - 9 * np.clip(d, 0, 1) ** 2
    keel = g + 4 - 20 * np.clip(np.abs(d) - 0.45, 0, 1) ** 1.2 * 1.8
    hull = (np.abs(d) < 1) & (s.y >= deck) & (s.y < keel)
    s.put(hull, rock, 0.42 - 0.2 * (np.mod(s.y - deck, 6) < 1))
    s.put(hull & (s.y < deck + 2), [rock[3]])
    hole = np.hypot((s.x - x - 14) / 19, (s.y - g + 12) / 10) + 0.2 * (noise(s.x * 3, 23, 44) - 0.5) < 1
    s.clear(hull & hole & (s.y < g))
    for rx in (4, 14, 24):
        s.line([(x + rx, g - 22), (x + rx + 2, g - 10), (x + rx, g)], 1.0, 1.0, rock, 0.6)
    s.line([(x - 12, g - 26), (x - 2, g - 104)], 2.0, 1.2, rock, 0.4)
    s.line([(x - 30, g - 80), (x + 22, g - 72)], 1.2, 1.0, rock, 0.4)
    s.line([(x + 26, g - 24), (x + 32, g - 62)], 1.7, 1.2, rock, 0.4)
    s.line([(x - 60, g - 42), (x - 84, g - 56)], 1.4, 0.8, rock, 0.4)
    rag = (s.x > x - 27) & (s.x < x + 14) & (s.y > g - 78) & (s.y < g - 58 + 16 * noise(s.x * 2, 9, 45, False))
    s.put(rag & (s.y > g - 79 + (s.x - x + 27) * 0.16), rock, 0.55 + 0.2 * np.sin(s.x / 4))
    s.put(s.y >= top, [rock[1]])
    s.put((s.y >= top) & (s.y < top + 2), [rock[3]])
    air.haze(s, 146, 200, rock[0], 0.8, s.y >= top + 2)
    boulders(s, ((14, 157, 8), (206, 158, 7), (218, 160, 4), (426, 160, 6), (452, 158, 5), (612, 158, 8)), rock, 7)
    leaf = rgb("0f3f62", "1a5a78")
    kelps = (
        (132, 120),
        (150, 84),
        (168, 104),
        (190, 66),
        (396, 96),
        (414, 70),
        (560, 128),
        (580, 92),
        (602, 110),
        (624, 74),
    )
    for i, (kx, high) in enumerate(kelps):
        kelp(s, kx, 160, high, leaf, i + 3, 1.35)
    for fx, r in ((112, 19), (382, 22), (440, 15), (536, 18), (24, 17)):
        fan(s, fx, 158, r, rgb("1b4f7c", "2f6a94"))
    rng = np.random.default_rng(46)
    for _ in range(24):
        bx = rng.uniform(0, W)
        s.put(np.hypot(s.dx(bx), s.y - rng.uniform(142, 158)) < rng.uniform(0.8, 1.5), glow, rng.choice((0.1, 0.9)))
    s.put(s.y >= 206, [mix(rock[1], rock[0], 0.8)])


# --- cave ------------------------------------------------------------------------


def spike(s: Scene, cx: float, root: float, length: float, half: float, tones, seed: int, power: float = 1.5) -> None:
    """A stalactite (`length` > 0, down from `root`) or stalagmite, lit from the right."""
    t = (s.y - root) / length
    d = s.dx(cx) - 1.5 * np.sin(t * 4 + seed)
    ring = np.sin(t * abs(length) / 4.6 + 2.2 * np.sin(t * 5 + seed) + seed)  # where the water made it grow by turns
    edge = half * np.clip(1 - t, 0, 1) ** power * (1 + 0.06 * ring) + 0.7
    m = (np.abs(d) < edge) & (t >= -0.1) & (t < 1)
    side = d / np.maximum(edge, 0.5)
    run = noise(s.x + 0.1 * s.y, 5, seed % 97) - 0.5
    s.put(m, tones, 0.42 + 0.4 * side + 0.2 * run + 0.1 * (ring > 0.8))


def crystals(s: Scene, x: float, base: float, size: float, tones, up: float = 1.0) -> None:
    """A cluster of shards, pale where the light runs along their edge."""
    for turn, high, half in ((-34, 0.62, 0.15), (32, 0.7, 0.16), (-10, 1.0, 0.19), (14, 0.82, 0.16)):
        a = math.radians(turn)
        ux, uy = math.sin(a), -math.cos(a) * up
        px, py = s.dx(x), s.y - base
        along = px * ux + py * uy
        across = px * -uy * up + py * ux * up
        reach = size * high
        w = size * half * np.where(along < reach * 0.74, 1.0, np.clip((reach - along) / (reach * 0.26), 0, 1))
        s.put(
            (np.abs(across) < w) & (along > 0) & (along < reach),
            tones,
            np.where(across > w * 0.2, 0.85, np.where(across > -w * 0.4, 0.5, 0.15)),
        )


def mushroom(s: Scene, x: float, base: float, size: float, stem, cap) -> None:
    s.line([(x, base), (x + size * 0.1, base - size * 0.8)], size * 0.12, size * 0.09, stem)
    d = np.hypot(s.dx(x + size * 0.1) / (size * 0.52), (s.y - base + size * 0.74) / (size * 0.42))
    m = (d < 1) & (s.y < base - size * 0.72)
    s.put(m, cap, 0.35 + 0.5 * s.dx(x) / size + (base - size - s.y) * 0.05)
    s.put((d < 1.02) & (np.abs(s.y - base + size * 0.72) < 0.6), cap[-1:])


CYAN = rgb("2c5878", "4486a4", "86ccd8")
VIOLET = rgb("4c3a78", "7458a8", "b090dc")


def pillar(s: Scene, x: float, wide: float, roof: float, floor: float, tones, seed: int) -> None:
    """Rock that has grown together from roof and floor, lit from the right."""
    t = np.clip((s.y - roof) / (floor - roof), 0, 1) * 2 - 1
    d = s.dx(x) - 5 * np.sin(s.y / 47 + seed) - 2 * np.sin(s.y / 19 + seed * 2)
    ring = noise(s.y * 2, 11, seed)
    edge = wide * (0.42 + 1.5 * np.abs(t) ** 3.2 + 0.1 * ring)
    m = np.abs(d) < edge
    fold = noise(s.x + 5 * np.sin(s.y / 31), 6, seed + 1) - 0.5
    s.put(m, tones, 0.44 + 0.34 * d / edge + 0.3 * fold)


def cave_wall(s: Scene) -> None:
    """A great hall: rock before rock, the farthest pale in the light that falls in."""
    air.gradient(s, ((0, one("4a3e58")), (170, one("6a5a76")), (300, one("4e415c")), (360, one("382e46"))))
    air.glow(s, 330, 176, 330, (150, 134, 166), 0.42, 1.5)
    air.glow(s, 330, 170, 160, (178, 166, 190), 0.2, 1.4)
    pillars = (((150, 9), (246, 6), (436, 8), (530, 5)), ((44, 15), (330, 10), (586, 13)), ((196, 20), (486, 24)))
    for i, base in enumerate((one("6c5c78"), one("564863"), one("41364e"))):
        n = 91 - i * 11
        roof = 12 + i * 12 + (70 - 14 * i) * noise(s.x, n, 60 + i) * noise(s.x, n * 1.7, 70 + i)
        roof = roof + 9 * noise(s.x, 17, 80 + i) * noise(s.x, 6, 83 + i, False)
        floor = 326 - i * 8 - (62 - 12 * i) * noise(s.x, n, 90 + i) * noise(s.x, n * 1.6, 95 + i)
        floor = floor - 7 * noise(s.x, 19, 85 + i) * noise(s.x, 7, 88 + i, False)
        tones = [mix(base, (30, 22, 40), 0.3), base, mix(base, (170, 150, 176), 0.14), mix(base, (186, 166, 190), 0.32)]
        for k, (x, wide) in enumerate(pillars[i]):
            pillar(s, x, wide, 20 + 10 * i, 322 - 6 * i, tones, 7 * i + k + 3)
        for k in range(9 - i):  # teeth of the roof and the floor
            rng = np.random.default_rng(300 + 40 * i + k)
            x, long = (k + rng.uniform(0.1, 0.9)) * W / (9 - i), rng.uniform(22, 60)
            at = np.argmin(np.abs(s.x[0] - x))
            spike(s, x, float(roof[0, at]) - 3, long, long * 0.14, tones, k, 1.2)
            x = (k + rng.uniform(0.1, 0.9)) * W / (9 - i)
            at = np.argmin(np.abs(s.x[0] - x))
            spike(s, x, float(floor[0, at]) + 3, -long * 1.1, long * 0.17, tones, k + 5, 1.2)
        rock = (s.y < roof) | (s.y >= floor)
        s.put(rock, [base])
        s.put((s.y >= floor) & (s.y < floor + 1.7), tones[3:])
        s.put((s.y < roof) & (s.y >= roof - 1.7), tones[:1])
        air.haze(s, 250, 350, (44, 36, 54), 0.34)
        if i < 2:  # the air between it and the next
            air.glow(s, 330, 180, 300, (144, 128, 160), 0.16, 1.2)
    for x, w, a in ((206, 34, 0.26), (262, 13, 0.2), (438, 24, 0.22)):  # daylight through cracks
        d = np.abs(s.x - x - s.y * 0.2) / (w * (0.4 + s.y / 420))
        reach = np.clip(1 - np.floor(s.y / 3) * 3 / 318, 0, 1) ** 0.9
        for part in (1.0, 0.7, 0.38):
            air.blend(s, (d < part) & (reach > 0), (206, 214, 230), a * 0.42 * reach)
    for x, y, size, tones in ((96, 322, 20, CYAN), (560, 316, 24, VIOLET), (372, 332, 14, CYAN)):
        air.glow(s, x, y - size * 0.5, size * 3, tones[2], 0.34, 1.3)
        crystals(s, x, y, size, [mix(t, (70, 58, 84), 0.3) for t in tones])


def cave_far_top(s: Scene) -> None:
    tones = rgb("2a2236", "352b43", "443853", "5c4d6c")
    edge = 24 + 14 * noise(s.x, 64, 101) + 6 * noise(s.x, 17, 102)
    rng = np.random.default_rng(103)
    for i in range(26):
        x = (i + rng.uniform(0.1, 0.9)) * W / 26
        spike(
            s,
            x,
            26 + 6 * rng.random(),
            rng.uniform(18, 34) if i % 3 else rng.uniform(50, 84),
            rng.uniform(4, 8),
            tones,
            i,
        )
    s.put(s.y < edge, [tones[1]])
    s.put((s.y < edge) & (s.y >= edge - 1.6), [tones[0]])
    s.put(s.y < 6, [tones[1]])


def cave_far_floor(s: Scene) -> None:
    tones = rgb("2a2236", "352b43", "443853", "5c4d6c")
    rng = np.random.default_rng(113)
    top = 166 - 14 * noise(s.x, 71, 111) - 6 * noise(s.x, 19, 112)
    for i in range(20):
        x = (i + rng.uniform(0.1, 0.9)) * W / 20
        spike(s, x, 168, -(rng.uniform(20, 38) if i % 3 else rng.uniform(56, 92)), rng.uniform(5, 10), tones, i)
    spots = ((70, 24, CYAN), (300, 20, VIOLET), (492, 26, CYAN))
    for x, size, look in spots:
        crystals(s, x, 164, size, [mix(t, tones[1], 0.3) for t in look])
    s.put(s.y >= top, [tones[1]])
    s.put((s.y >= top) & (s.y < top + 1.7), [tones[3]])
    for x, size, look in spots:
        air.glow(s, x, 158, size * 2.6, look[1], 0.4, 1.3)
    air.haze(s, 168, 192, tones[0], 0.8)
    s.put(s.y >= 194, [mix(tones[1], tones[0], 0.8)])


def cave_near(s: Scene) -> None:
    tones = rgb("17121f", "1f1929", "2b2338", "3f3450")
    rng = np.random.default_rng(123)
    top = 212 - 12 * noise(s.x, 80, 121) - 6 * noise(s.x, 21, 122)
    for x, high, half in ((142, 176, 20), (166, 92, 14), (474, 198, 24), (446, 110, 15)):
        spike(s, x, 216, -high, half, tones, x, 1.15)
    for i in range(12):
        x = (i + rng.uniform(0.1, 0.9)) * W / 12
        spike(s, x, 214, -(rng.uniform(26, 50) if i % 3 else rng.uniform(80, 130)), rng.uniform(7, 13), tones, i)
    s.put(s.y >= top, [tones[1]])
    s.put((s.y >= top) & (s.y < top + 2), [tones[3]])
    for x, size, look in ((232, 40, VIOLET), (566, 32, CYAN)):
        air.glow(s, x, 200, size * 2.8, look[1], 0.5, 1.3)
        crystals(s, x, 212, size, look)
    stem, cap = rgb("4a5868"), rgb("1f6a78", "35a0a0", "84e4cc")
    for x, size in ((338, 24), (356, 15), (322, 13), (64, 20), (78, 12), (620, 14)):
        mushroom(s, x, 212, size, stem, cap)
    air.haze(s, 212, 236, tones[0], 0.8)
    s.put(s.y >= 236, [mix(tones[1], tones[0], 0.8)])


# --- jungle -----------------------------------------------------------------------


@contextmanager
def window(s: Scene, x: float, y: float, rx: float, ry: float) -> Iterator[Scene]:
    """The part of `s` around (x, y), to paint many small things fast."""
    rows, columns = s.x.shape
    y0, y1 = (int(np.clip(v * s.k, 0, rows)) for v in (y - ry, y + ry + 1))
    cols = np.arange(math.floor((x - rx) * s.k), min(math.ceil((x + rx) * s.k), math.floor((x - rx) * s.k) + columns))
    at = np.ix_(np.arange(y0, y1), cols % columns)
    part = copy.copy(s)
    part.x, part.y, part.rgb, part.on = s.x[at], s.y[at], s.rgb[at], s.on[at]
    yield part
    s.rgb[at], s.on[at] = part.rgb, part.on


def leaves(s: Scene, x: float, y: float, rx: float, ry: float, tones, seed: int, grain: float = 7) -> None:
    """A clump of leaves, lit from above on the side of the sun."""
    with window(s, x, y, rx * 1.25, ry * 1.25) as w:
        dx, dy = w.dx(x), w.y - y
        rough = field(w.x, w.y, grain, seed) - 0.5
        m = np.hypot(dx / rx, dy / ry) + 0.34 * rough < 1
        w.put(m, tones, 0.42 - 0.44 * dy / ry + 0.16 * dx / rx + 0.62 * rough)


def strand(s: Scene, points, r0: float, r1: float, tones, tone: float = 0.0) -> None:
    """A stroke through `points` (Scene.line, fast)."""
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    r = max(r0, r1, 1) + 1
    with window(s, (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, (max(xs) - min(xs)) / 2 + r,
                (max(ys) - min(ys)) / 2 + r) as w:  # fmt: skip
        w.line(points, r0, r1, tones, tone)


def trunk(s: Scene, x: float, base: float, top: float, thick: float, bark, seed: int, lean: float = 0.0) -> Callable:
    """A stem on buttress roots, its bark in long flutes. Returns where its middle is at a height."""

    def middle(y):
        u = (base - y) / (base - top)
        return x + lean * u + thick * 0.35 * np.sin(u * 3.1 + seed) - thick * 0.35 * math.sin(seed)

    d = s.dx(0) - middle(s.y)
    d = (d + W / 2) % W - W / 2
    t = np.clip((base - s.y) / (base - top), 0, 1)
    fins = 1 + 0.5 * np.abs(np.sin(d / thick * 2.4))
    edge = thick * (0.7 + 0.3 * (1 - t)) + thick * 2.4 * np.clip(1 - t / 0.3, 0, 1) ** 2.6 * fins
    m = (np.abs(d) < edge) & (s.y < base) & (s.y >= top)
    flute = noise(s.x * 2 + 0.25 * s.y + 40 * t * np.sign(d), 11, seed + 1) - 0.5
    s.put(m, bark, 0.44 + 0.36 * d / edge + 0.42 * flute)
    return middle


def crown(s: Scene, cx: float, cy: float, wide: float, green, seed: int, arch: float = 0.16) -> None:
    """A roof of leaves, flat below."""
    rng = np.random.default_rng(seed)
    n = max(5, round(wide / 9))
    order = sorted(range(n), key=lambda k: -abs(k - (n - 1) / 2))
    for k in order:
        f = (k - (n - 1) / 2) / ((n - 1) / 2)
        r = wide * (0.36 - 0.13 * abs(f)) * rng.uniform(0.9, 1.15)
        leaves(s, cx + f * wide * 0.8, cy + arch * wide * f * f - rng.uniform(0, 3), r, r * 0.55, green, seed + k, 6)


def liana(s: Scene, x0: float, y0: float, x1: float, y1: float, sag: float, tones, seed: int) -> None:
    """A liana hung from one place to another, with leaves on it."""
    at = [(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t + 4 * sag * t * (1 - t)) for t in np.linspace(0, 1, 17)]
    strand(s, at, 0.7, 0.7, tones, 0.1)
    rng = np.random.default_rng(seed)
    for x, y in at[1:-1]:
        if rng.random() < 0.65:
            strand(s, [(x, y), (x + rng.uniform(-1, 1), y + rng.uniform(2, 8))], 1.1, 0.5, tones, rng.random() * 0.7)


def tassel(s: Scene, x: float, y: float, length: float, tones, seed: int) -> None:
    """A liana that hangs straight down and ends in the air."""
    rng = np.random.default_rng(seed)
    pts = [(x + 1.6 * math.sin(t * 4 + seed) * t, y + length * t) for t in np.linspace(0, 1, 9)]
    strand(s, pts, 0.6, 0.5, tones, 0.1)
    for i, (px, py) in enumerate(pts[1:]):
        side = 1 if i % 2 else -1
        strand(s, [(px, py - 1.5), (px + side * rng.uniform(1.5, 3), py + 1.5)], 1.1, 0.6, tones, 0.3 + 0.1 * i)


def canopy(s: Scene, base: float, sway: float, tones, seed: int, size: float = 9) -> None:
    """The roof of the forest from above: round crowns side by side, down to the strip's foot."""

    def edge(x):
        return base - sway * noise(x, 160, seed) - sway * 0.4 * noise(x, 64, seed + 1)

    rng = np.random.default_rng(seed)
    s.put(s.y >= edge(s.x) + size * 0.6, tones[:1])
    for row in range(2):
        x = row * size * 0.6
        while x < W:
            r = size * rng.uniform(0.75, 1.35)
            y = float(edge(np.array(x))) + r * 0.55 + rng.uniform(-1, 2) + row * size * 1.3
            leaves(s, x, y, r * 1.2, r * 0.95, tones[: len(tones) - row], seed + int(x) + 7 * row, max(4.0, size * 0.6))
            x += r * rng.uniform(0.95, 1.5)


def fall(s: Scene, x: float, top: float, foot: float, wide: float, white, mist) -> None:
    """Water that falls so far that it arrives as mist."""
    t = np.clip((s.y - top) / (foot - top), 0, 1)
    d = s.dx(x)
    m = (np.abs(d) < wide * (0.5 + 0.4 * t) + 0.8 * (noise(s.y * 4, 30, round(x)) - 0.5)) & (s.y >= top) & (s.y < foot)
    s.put(m, white, 0.62 + 0.9 * (noise(s.x * 6 + s.y * 0.04, 11, round(x) + 1) - 0.5) + 0.2 * t)
    air.glow(s, x, foot, wide * 4 + 14, mist, 0.85, 1.3, 14)


def step_temple(s: Scene, cx: float, top: float, base: float, half: float, tones, green, seed: int) -> None:
    """Steps of stone up to a small house, before the sun, and the forest that takes them back."""
    d = s.dx(cx)
    n = 8
    for i in range(n):
        y0, y1 = top + (base - top) * i / n, top + (base - top) * (i + 1) / n
        w = half * (0.22 + 0.78 * (i + 1) / n)
        m = (np.abs(d) < w - 0.12 * (s.y - y0)) & (s.y >= y0) & (s.y < y1)
        panel = np.mod(d + 200, 13) < 1.1
        s.put(m, tones, np.where(d > w * 0.55, 0.62, np.where(d < -w * 0.55, 0.62, 0.36)))
        s.put(m & panel & (s.y > y0 + 3) & (s.y < y1 - 2), tones[:1])
        s.put(m & (s.y < y0 + 1.6), tones[-1:])
        s.put(m & (s.y >= y1 - 1.4), tones[:1])
    stair = np.abs(d) < half * 0.12
    s.put(stair & (s.y >= top) & (s.y < base), tones, np.where(np.mod(s.y - top, 2.6) < 1.2, 0.95, 0.4))
    for side in (-1, 1):  # the walls beside the stair
        s.put((np.abs(d - side * half * 0.135) < 1.7) & (s.y >= top) & (s.y < base), tones, 0.7)
    house = (np.abs(d) < half * 0.19) & (s.y >= top - 14) & (s.y < top)
    s.put(house, tones, 0.36)
    s.put((np.abs(d) < half * 0.235) & (s.y >= top - 17) & (s.y < top - 14), tones, 0.8)
    comb = (np.abs(d) < half * 0.15 * (1 - (top - 17 - s.y) / 30)) & (s.y >= top - 30) & (s.y < top - 17)
    s.put(comb & ~((np.mod(d + 100, 5) < 2) & (s.y > top - 27) & (s.y < top - 20)), tones, 0.5)  # its open crest
    s.put((np.abs(d) < 3) & (s.y >= top - 9.5) & (s.y < top), [mix(tones[0], (40, 80, 70), 0.25)])
    rng = np.random.default_rng(seed)
    for _ in range(16):
        i = int(rng.integers(1, n))
        side = rng.choice((-1, 1))
        x = cx + side * half * rng.uniform(0.25, (0.22 + 0.78 * (i + 1) / n) - 0.04)
        y = top + (base - top) * (i + 0.05) / n
        r = rng.uniform(3, 7)
        leaves(s, x, y, r, r * 0.6, green, int(rng.integers(999)), 4.5)
        if rng.random() < 0.7:
            tassel(s, x + rng.uniform(-2, 2), y + 1, rng.uniform(5, 13), green, int(rng.integers(99)))


def sunbeams(s: Scene, x: float, y: float, r: float) -> None:
    """Light that falls in shafts through the morning mist, out from behind the sun's disc."""
    dx, dy = s.x - x, s.y - y
    far, turn = np.hypot(dx, dy), np.arctan2(dy, dx)
    beam = np.zeros(s.x.shape)
    rays = (
        (0.42, 0.1, 0.8), (0.78, 0.07, 0.6), (1.2, 0.13, 0.9), (1.75, 0.09, 0.7), (2.2, 0.12, 0.9),
        (2.66, 0.07, 0.6), (3.3, 0.1, 0.5), (3.9, 0.08, 0.5), (5.5, 0.09, 0.5), (6.05, 0.1, 0.6),
    )  # fmt: skip
    for at, wide, share in rays:
        off = np.abs(np.angle(np.exp(1j * (turn - at))))
        beam = np.maximum(beam, share * np.clip((wide - off) / 0.012, 0, 1))
    fade = np.clip((far - r) / 30, 0, 1) * np.clip(1 - (far - r) / 330, 0, 1)
    k = np.floor(beam * fade * 6) / 6 * 0.42  # in steps, as the halo is
    air.blend(s, k > 0, (255, 252, 222), k)


def jungle_sky(s: Scene) -> None:
    air.gradient(
        s,
        (
            (0, one("3a9e9c")),
            (80, one("72c3ae")),
            (170, one("bfe2b4")),
            (260, one("f3f0bd")),
            (360, one("fff3c8")),
        ),
    )
    light(s, 318, 138, 74, (255, 254, 234), (255, 247, 206), 420, 0.75)
    sunbeams(s, 318, 138, 74)
    for x, y, length, thick, share in ((120, 48, 280, 9, 0.3), (540, 30, 240, 8, 0.24), (330, 168, 380, 8, 0.4),
                                       (40, 150, 260, 9, 0.36), (580, 176, 280, 9, 0.4)):  # fmt: skip
        air.wisp(s, x, y, length, thick, (255, 255, 236), share, x + y)
    rng = np.random.default_rng(5)
    for _ in range(11):  # a flight of birds, far away
        x, y = 196 + rng.uniform(-40, 40), 84 + rng.uniform(-15, 15)
        size = rng.uniform(2.4, 3.8)
        strand(s, [(x - size, y - size * 0.5), (x, y), (x + size, y - size * 0.6)], 0.5, 0.5, [one("5fa595")])


def table(s: Scene, cx: float, top: float, half: float, tones, green, seed: int) -> None:
    """A mountain with a level top and sheer sides."""
    d = s.dx(cx)
    lip = top + 7 * noise(s.x, 46, seed, False) + 3 * noise(s.x, 13, seed + 1, False)
    side = half + 5 * np.floor((s.y - top) / 13) * 0.6 + 9 * (noise(s.y * 4, 60, seed + 2) - 0.5)
    m = (np.abs(d) < side) & (s.y >= lip)
    flute = noise(s.x + 0.08 * s.y, 9, seed + 3, False) - 0.5
    s.put(m, tones, 0.46 - 0.34 * d / side + 0.7 * flute)
    s.put(m & (s.y < lip + 4 + 7 * noise(s.x, 11, seed + 4)), green, 0.3 + 0.6 * noise(s.x, 7, seed + 5))


def jungle_far(s: Scene) -> None:
    """Tables of rock with their waterfalls, and the temple where the sun stands."""
    stone = rgb("8fc4ab", "a5d0b1", "bbdcb6", "d3e8bf")
    green = rgb("7db99d", "92c7a5", "abd5ae", "c8e4b8")
    mist = one("f0f3c9")
    table(s, 560, 34, 88, stone, green, 3)
    table(s, 468, 78, 34, stone, green, 13)
    table(s, 74, 66, 66, stone, green, 23)
    white = rgb("cfe9d6", "e4f4e0", "f5fbea", "fffff6")
    for x, top, wide in ((538, 42, 9), (596, 42, 4), (612, 42, 2), (96, 72, 4), (466, 84, 3)):
        fall(s, x, top, 172, wide, white, mist)
    air.haze(s, 70, 184, mist, 0.72)
    ruin = rgb("7fae93", "95bf9d", "aecfa9", "cde3b7")
    step_temple(s, 318, 72, 196, 104, ruin, rgb("5f9f83", "78b290", "97c79f"), 9)
    air.haze(s, 120, 200, mist, 0.55)
    canopy(s, 178, 16, rgb("84bb9c", "97c8a4", "aed6ae", "cbe5ba"), 21, 7)
    air.haze(s, 168, 214, mist, 0.55)
    canopy(s, 202, 16, rgb("6fae90", "84bc9a", "9ccba5", "bddfb3"), 27, 9)
    air.haze(s, 196, 240, mist, 0.7)
    s.put(s.y >= 238, [mix(one("6fae90"), mist, 0.7)])


def tree_fern(s: Scene, x: float, base: float, high: float, lean: float, bark, green, size: float) -> None:
    """A slender stem with a wheel of fronds."""
    pts = [(x + lean * t * t * high, base - high * t) for t in np.linspace(0, 1, 6)]
    strand(s, pts, 2.0 * size, 1.2 * size, bark, 0.3)
    tx, ty = pts[-1]
    for i, a in enumerate((-1.9, 1.9, -1.45, 1.45, -1.0, 1.0, -0.5, 0.5, 0.0)):
        r = 24 * size * (1 - 0.06 * abs(i - 4))
        arc = [
            (tx + math.sin(a) * r * t, ty - math.cos(a) * r * 0.75 * t + 15 * size * t * t)
            for t in np.linspace(0, 1, 8)
        ]
        strand(s, arc, 0.8 * size, 0.5, green, 0.2)
        for j, (px, py) in enumerate(arc[1:], start=1):  # its leaflets hang from it
            drop = 5.5 * size * math.sin(math.pi * (0.15 + 0.8 * j / 8))
            strand(s, [(px, py), (px + 0.5 * math.copysign(1, a) * size, py + drop)], 1.2 * size, 0.5, green,
                   0.75 if a > 0 else 0.45)  # fmt: skip


def jungle_mid(s: Scene) -> None:
    """Trees so tall that their crowns reach out of the picture, with the light behind them."""
    bark = rgb("3f7566", "548a74", "6fa184", "93bb98")
    green = rgb("2c7460", "3d8a6a", "58a276", "80bd86", "b2d998")
    mist = one("dcecbc")
    foot = 354
    # two giants at the sides hold up the roof, smaller trees between leave the light free
    left = trunk(s, 58, foot, 0, 17, bark, 3, 14)
    right = trunk(s, 566, foot, 0, 13, bark, 8, -18)
    slim = trunk(s, 470, foot, 202, 4.5, bark, 5, 12)
    small = trunk(s, 168, foot, 228, 4, bark, 11, -8)
    for middle, y0, x1, y1, r in ((left, 202, 132, 160, 4.4), (left, 232, 2, 190, 3.6), (left, 130, 150, 84, 5),
                                  (right, 194, 498, 154, 3.6), (right, 224, 626, 184, 3.2),
                                  (right, 122, 474, 74, 4.4)):  # fmt: skip
        x0 = float(middle(np.array(y0)))
        strand(s, [(x0, y0), ((x0 + x1) / 2, (y0 + y1) / 2 + 6), (x1, y1)], r, 1.4, bark, 0.45)
    for cx, cy, wide, seed in ((6, 186, 44, 30), (134, 154, 58, 31), (40, 112, 70, 38), (150, 78, 72, 39),
                               (62, 40, 112, 32), (500, 150, 48, 33), (630, 180, 40, 34), (604, 112, 56, 40),
                               (478, 68, 62, 41), (566, 30, 100, 35)):  # fmt: skip
        crown(s, cx, cy, wide, green, seed)
    crown(s, float(slim(np.array(202.0))), 202, 40, green, 36)
    crown(s, float(small(np.array(228.0))), 228, 34, green, 37)
    for x, y, length, seed in ((98, 170, 74, 1), (152, 168, 44, 2), (120, 166, 30, 3), (24, 204, 50, 4),
                               (486, 166, 66, 5), (522, 164, 34, 6), (612, 194, 60, 7), (640, 192, 30, 8),
                               (172, 166, 26, 9), (196, 92, 58, 10), (206, 90, 32, 11), (440, 80, 70, 12),
                               (428, 78, 36, 13), (80, 128, 26, 14)):  # fmt: skip
        tassel(s, x, y, length, green[:3], seed)
    liana(s, 160, 168, 470, 208, 30, green[:3], 1)
    liana(s, 60, 214, 160, 234, 18, green[:3], 2)
    liana(s, 190, 88, 452, 78, 24, green[:3], 3)
    tree_fern(s, 236, foot, 52, 0.18, bark, green, 1.0)
    tree_fern(s, 404, foot, 40, -0.2, bark, green, 0.85)
    air.haze(s, 240, 342, mist, 0.7)
    canopy(s, 332, 22, rgb("2f7a62", "408e6c", "5ca578", "86c18a"), 41, 13)
    air.haze(s, 324, 380, mist, 0.42)
    s.put(s.y >= 376, [mix(one("2f7a62"), mist, 0.42)])


def blade(s: Scene, x: float, y: float, angle: float, length: float, wide: float, tones, bend: float = 0.5,
          split: bool = False) -> None:  # fmt: skip
    """A long leaf with a rib, that hangs over toward its tip; `split`: torn by the wind like a banana's."""
    way = math.copysign(1, angle)
    pts = [(x, y)]
    for i in range(1, 13):
        a = angle + way * bend * (i / 12) ** 1.6
        pts.append((pts[-1][0] + math.sin(a) * length / 12, pts[-1][1] - math.cos(a) * length / 12))
    with window(s, x, y, length + wide, length + wide) as w:
        best = np.full(w.x.shape, 1e9)
        t, off = np.zeros(w.x.shape), np.zeros(w.x.shape)
        for i, ((ax, ay), (bx, by)) in enumerate(zip(pts, pts[1:])):
            vx, vy = bx - ax, by - ay
            px, py = w.dx(ax), w.y - ay
            u = np.clip((px * vx + py * vy) / (vx * vx + vy * vy + 1e-9), 0, 1)
            d = np.hypot(px - vx * u, py - vy * u)
            near = d < best
            best = np.where(near, d, best)
            t = np.where(near, (i + u) / 12, t)
            off = np.where(near, px * vy - py * vx, off)
        edge = wide * np.sin(np.pi * np.clip(0.08 + 0.92 * t, 0, 1)) ** 0.75
        m = (best <= edge) & (t > 0.02)
        if split:
            m &= ~((np.mod(t * 9 + 0.12 * best, 1) < 0.16) & (best > edge * 0.4) & (t > 0.2))
        vein = np.mod(t * 14 - 0.22 * best, 1) < 0.2
        sunny = off * way < 0
        w.put(m, tones, np.where(sunny, 0.72, 0.4) - 0.12 * vein + 0.12 * t)
        w.put(m & (best < 0.6), tones[-1:])


def jungle_near(s: Scene) -> None:
    """The edge of the forest in the shade: big leaves of many kinds, a few in flower."""
    green = rgb("0f4a44", "155b4a", "1f7253", "33905e", "5cb56e")
    canopy(s, 84, 34, green[:4], 61, 15)
    foot = lambda x: 92 - 27 * float(noise(np.array(float(x)), 160, 61))  # noqa: E731
    rng = np.random.default_rng(66)
    for x, size in ((40, 58), (322, 50), (520, 62)):  # bananas
        for a in (-1.15, 1.1, -0.62, 0.66, -0.16, 0.24):
            blade(
                s,
                x,
                foot(x) + 14,
                a + rng.uniform(-0.1, 0.1),
                size * rng.uniform(0.85, 1.08),
                size * 0.12,
                green,
                0.8,
                True,
            )
    for x, size in ((128, 1.05), (420, 0.95), (604, 0.9)):
        tree_fern(s, x, foot(x) + 16, 34 * size, 0.15 if x < 300 else -0.15, green[:2], green, size)
    for x, size in ((214, 40), (264, 30), (470, 34)):  # arums with leaves like hearts
        for a in (-0.95, 0.9, -0.35, 0.4):
            blade(s, x, foot(x) + 10, a, size * rng.uniform(0.7, 1.0), size * 0.22, green, 1.1)
    canopy(s, 128, 20, green[:2], 71, 18)
    for x, y, r in ((190, 66, 2.6), (197, 71, 2.0), (182, 73, 2.2), (372, 78, 2.4), (380, 74, 2.8), (560, 70, 2.4),
                    (567, 76, 2.0)):  # fmt: skip
        for turn in range(5):  # orchids catch the last light
            a = turn * 2 * math.pi / 5
            strand(s, [(x, y), (x + math.cos(a) * r * 1.5, y + math.sin(a) * r * 1.2)], r * 0.55, r * 0.3,
                   rgb("c884b8", "f0b8d8"), 0.9 if turn > 2 else 0.2)  # fmt: skip
        strand(s, [(x, y), (x + 0.1, y)], 0.8, 0.8, rgb("fff0b0"))
    air.haze(s, 70, 176, one("6fb58a"), 0.26)
    s.put(s.y >= 170, [mix(green[0], one("6fb58a"), 0.26)])


# --- clouds ----------------------------------------------------------------------

CLOUDS = {  # never quite white: the ninja is
    "clouds": rgb("94c8e8", "b4dcf0", "d4edf7", "ecf8fb"),
    "clouds-desert": rgb("a8c0d8", "cad2da", "e4e0d6", "f4eee0"),
    "clouds-mars": rgb("cd8a66", "dc9f76", "e9b88c", "f4d0a6"),
    "clouds-lagoon": rgb("86cee6", "acdfec", "d0f0f4", "eafafa"),
    "clouds-jungle": rgb("90c8ac", "b6dcb2", "dcedbe", "f4f6d4"),
}
SHAPES = (  # (w, h, the outline, what stands before it: x, y above the foot, radius of each ball)
    (66, 28,
     ((6, 1.5, 3.5), (12, 5, 6), (20, 9, 7), (24, 13, 5), (31, 13.5, 8.5), (39, 12, 6), (45, 9, 7), (53, 5, 6),
      (60, 2, 4)),
     ((22, 1, 5), (29, 3.5, 5.5), (36, 2, 5), (42, 0, 4))),
    (44, 18,
     ((5, 1, 3), (10, 3.5, 4.5), (17, 7, 5.5), (24, 7.5, 5.8), (31, 4.5, 5), (37, 1.5, 3.5)),
     ((15, 0, 3.5), (20, 1.8, 4), (25, 0, 3.5))),
)  # fmt: skip


def cloud(index: int, tones, k: float) -> Image.Image:
    """One that drifts by, with a level foot."""
    w, h, outline, front = SHAPES[index]
    cv = Canvas(w, h, k)
    foot = h - 3
    edges = [air.Outline([air.Puff(x, foot - up, r) for x, up, r in part], []) for part in (outline, front)]
    on = air.cloud(cv, edges[0], tones, 1, 0.26, foot)
    billow = edges[1]
    near = on & air.balls(cv, billow)
    cv.put(near, tones[1:2])
    cv.put(near & air.balls(cv, billow, -0.2, 0.32), tones[:1])
    for x, half in ((w * 0.42, w * 0.2), (w * 0.7, w * 0.08)):  # what trails under it
        cv.put((np.abs(cv.x - x) < half) & (np.abs(cv.y - h + 1.5) < 0.5), tones[:1])
    return cv.image()


# --- output ----------------------------------------------------------------------

Draw = Callable[[Scene], None]
STRIPS: dict[str, list[tuple[int, Draw]]] = {
    "desert": [(200, desert_far), (220, desert_mid), (160, desert_near)],
    "mars": [(200, mars_far), (240, mars_mid), (160, mars_near)],
    "lagoon": [(44, lagoon_water), (96, lagoon_far), (96, lagoon_near)],
    "deep": [(240, deep_far), (220, deep_near)],
    "cave": [(140, cave_far_top), (200, cave_far_floor), (240, cave_near)],
    "jungle": [(244, jungle_far), (382, jungle_mid), (176, jungle_near)],
}
SKIES: dict[str, Draw] = {
    "desert": desert_sky, "mars": mars_sky, "lagoon": lagoon_sky, "deep": deep_sky, "cave": cave_wall,
    "jungle": jungle_sky,
}  # fmt: skip


def picture(draw: Draw, h: int, k: float) -> Image.Image:
    s = Scene(h, k)
    draw(s)
    return s.image()


def coarse(draw: Draw, h: int) -> Image.Image:
    """Drawn in blocks of 2x2 pixels."""
    return picture(draw, h, 0.5).resize((W, h), Image.Resampling.NEAREST)


def preview(worlds: list[str], low: bool) -> Image.Image:
    import os
    import sys

    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from scripts.atmosphere import WORLDS

    out = Image.new("RGB", (1280, 720 * len(worlds)))
    for n, world in enumerate(worlds):
        k = 1 if low else 2
        view = picture(SKIES[world], 480, k).convert("RGB").crop((0, 0, W * k, 360 * k))
        for (h, draw), spec in zip(STRIPS[world], WORLDS[world]["layers"]):
            strip = coarse(draw, h) if low else picture(draw, h, 2)
            y = int(spec["y"]) * k
            if spec["anchor"] == "bottom" and y + strip.height < view.height:
                view.paste(strip.getpixel((strip.width // 2, strip.height - 1))[:3], (0, y + strip.height, *view.size))
            view.paste(strip, (0, y), strip)
        out.paste(view.resize((1280, 720), Image.Resampling.NEAREST), (0, 720 * n))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--only", default=None, help="this world alone (or: clouds)")
    ap.add_argument("--preview", default=None, help="write the views here instead")
    ap.add_argument("--low", action="store_true", help="preview the coarse pictures")
    args = ap.parse_args()
    worlds = [w for w in STRIPS if args.only in (None, w)]
    if args.preview:
        preview(worlds, args.low).save(args.preview)
        return
    for world in worlds:
        write(picture(SKIES[world], 480, 2), HIGH, f"background-{world}.png")
        write(picture(SKIES[world], 480, 1), LOW, f"background-{world}.png")
        for i, (h, draw) in enumerate(STRIPS[world]):
            write(picture(draw, h, 2), HIGH, f"parallax/{world}/{i}.png")
            write(coarse(draw, h), LOW, f"parallax/{world}/{i}.png")
    if args.only in (None, "clouds"):
        for folder, tones in CLOUDS.items():
            for i in range(len(SHAPES)):
                write(cloud(i, tones, 2), HIGH, f"{folder}/cloud_{i + 1}.png")
                write(cloud(i, tones, 1), LOW, f"{folder}/cloud_{i + 1}.png")


if __name__ == "__main__":
    main()
