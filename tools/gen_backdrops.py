"""The land behind the levels: desert, Mars, lagoon, deep sea and caves, and the clouds.

Every world has a background (640x480, its top 640x360 is shown; it does not
move) and two or three strips, 640 px wide and tileable, that scroll at a share
of the camera's speed (scripts/atmosphere.py holds their depths and positions):

    desert   pyramids in the haze; buttes, a palace by an oasis; dunes, a caravan
    mars     a shield volcano; mesas, a rocket and domes left behind; craters
    lagoon   karst towers on the horizon; palm islands, huts on stilts, a boat
    deep     reefs, a whale, a drowned temple; a kelp forest and a wreck
    cave     far stalactites and stalagmites; nearer columns, crystals, mushrooms

Large calm areas in a few tones that pale with the distance; the detail is in
the outlines and where light falls. The fine pictures (data/images_hd) have two
pixels per game pixel. In the coarse ones the strips are drawn in blocks of 2x2
pixels, as coarse as the tiles, so that they stay behind them.

Usage:
    python tools/gen_backdrops.py [--only WORLD] [--preview PATH [--low]]
"""

from __future__ import annotations

import argparse
import math
from typing import Callable

from gen_figures import HIGH, LOW, rgb, write
import numpy as np
from PIL import Image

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


def sky(s: Scene, stops, bands: int) -> None:
    """Bands of color from the top down."""
    band = np.minimum(np.floor(s.y / 360 * bands) / (bands - 1) * 360, 360)
    for c in range(3):
        s.rgb[..., c] = np.interp(band, [p[0] for p in stops], [p[1][c] for p in stops]).round()
    s.on[:] = True


def sun(s: Scene, x: float, y: float, r: float, color, halo, rings=((2.3, 0.1), (1.75, 0.16), (1.32, 0.3))) -> None:
    d = np.hypot(s.x - x, s.y - y)
    for size, share in rings:
        s.veil(d <= r * size, halo, share)
    s.put(d <= r, [color])


def mist(s: Scene, x: float, y: float, length: float, thick: float, color, share: float) -> None:
    """Long bands of haze with round ends."""
    for dx, dy, part in ((0, 0, 1.0), (-0.2, -0.95, 0.52), (0.22, 0.95, 0.44)):
        half = length * part / 2
        reach = np.maximum(np.abs(s.dx(x + dx * length)) - half + thick / 2, 0)
        s.veil(np.hypot(reach, s.y - y - dy * thick) <= thick / 2, color, share)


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
    hill = 158 - 12 * noise(s.x, 107, 5) - 5 * noise(s.x, 40, 6)
    s.put(s.y >= hill, [rock[1]])
    s.put((s.y >= hill) & (s.y < hill + 1.6), [rock[3]])


def desert_mid(s: Scene) -> None:
    rock = rgb("a4694c", "b87a55", "cd9062", "e0a872", "f0c48c")
    wall = rgb("a9745a", "c4906c", "deb084", "f4d2a0")
    ground = 176 - 9 * noise(s.x, 128, 3) - 3 * noise(s.x, 32, 4)
    butte(s, 96, 62, 180, 40, rock, 41)
    butte(s, 158, 108, 180, 20, rock, 47, 0.4)
    butte(s, 470, 84, 180, 30, rock, 53)
    butte(s, 560, 36, 182, 46, rock, 59, 0.6)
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
    sky(s, ((0, one("3f93dc")), (190, one("8cc8ee")), (300, one("d6e6e4")), (360, one("f8e6c4"))), 18)
    for x, y, n, t, a in (
        (150, 62, 230, 5, 0.2),
        (430, 128, 300, 6, 0.22),
        (70, 186, 260, 6, 0.26),
        (560, 214, 240, 5, 0.3),
    ):
        mist(s, x, y, n, t, (255, 252, 240), a)
    sun(s, 520, 70, 27, (255, 249, 222), (255, 240, 196))


# --- Mars ------------------------------------------------------------------------


def mars_sky(s: Scene) -> None:
    sky(s, ((0, one("c9714f")), (150, one("e09a68")), (280, one("f2c08a")), (360, one("fbdcaa"))), 18)
    for x, y, n, t, a in (
        (420, 60, 260, 5, 0.14),
        (120, 120, 300, 6, 0.16),
        (520, 176, 280, 6, 0.2),
        (240, 226, 320, 6, 0.24),
    ):
        mist(s, x, y, n, t, (255, 226, 184), a)
    sun(s, 452, 96, 13, (255, 252, 244), (206, 226, 236))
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
    hill = 158 - 10 * noise(s.x, 80, 14) - 4 * noise(s.x, 25, 15)
    s.put(s.y >= hill, [tones[1]])
    s.put((s.y >= hill) & (s.y < hill + 1.5), [tones[3]])


def mars_mid(s: Scene) -> None:
    rock = rgb("893f36", "a0503f", "b6634a", "cc7a58", "e39a6e")
    ground = 196 - 8 * noise(s.x, 91, 3) - 4 * noise(s.x, 27, 4)
    butte(s, 70, 84, 200, 34, rock, 71)
    butte(s, 128, 132, 200, 18, rock, 77, 0.35)
    for cx, top, half in ((292, 74, 15), (314, 112, 12), (330, 146, 10), (596, 60, 18), (618, 118, 12)):  # needles
        t = np.clip((s.y - top) / (198 - top), 0, 1)
        d = s.dx(cx) + 3 * np.sin(t * 3 + cx) - 3 * math.sin(cx)
        ledge = np.floor(t * 7 + 0.6 * noise(s.x, 20, cx)) / 7
        edge = half * (0.16 + 0.5 * ledge + 0.25 * t + 1.7 * np.clip(t - 0.62, 0, 1) ** 1.3)
        m = (np.abs(d) < edge) & (s.y >= top + np.abs(d) * 1.4) & (s.y < 200)
        flute = noise(s.x + 0.1 * s.y, 5, cx + 1, False) - 0.5
        s.put(m, rock, 0.45 + 0.36 * d / np.maximum(edge, 1) + 0.3 * flute)
        s.put(m & (np.mod(t * 7, 1) < 0.05) & (t < 0.65), rock[:1])
    s.put(s.y >= ground, [rock[1]])
    s.put((s.y >= ground) & (s.y < ground + 2), [rock[3]])
    hull = rgb("7d5a62", "a8848a", "d4b4ae", "f2dcd0")
    # the rocket that never took off again
    x, base, top = 446, 192, 104
    t = np.clip((s.y - top) / (base - 10 - top), 0, 1)
    edge = 9 * np.minimum(np.sqrt(np.clip(t * 3.4, 0, 1)), 1.06 - 0.22 * np.clip(t - 0.62, 0, 1))
    lean = (base - s.y) * 0.07
    d = s.x - x - lean
    m = (np.abs(d) < edge) & (s.y >= top) & (s.y < base - 10)
    s.put(m, hull, 0.5 + 0.42 * d / 9)
    s.put(m & (t < 0.2), rgb("8c3a34", "bc5240", "e07c54"), 0.5 + 0.5 * d / 9)
    s.put(m & (np.abs(s.y - 150) < 2), rgb("8c3a34", "bc5240"), 0.5 + 0.5 * d / 9)
    s.put(np.hypot(d, s.y - 134) < 3.4, [hull[0]])
    s.put(np.hypot(d, s.y - 134) < 2.2, rgb("5cc0c8"))
    for side in (-1, 1):
        fin = [(x + side * 8 + 3, base - 34), (x + side * 17 + 1, base - 8), (x + side * 18, base + 3)]
        s.line(fin, 1.8, 1.6, rgb("8c3a34", "bc5240"), 0.0 if side < 0 else 0.9)
    s.put((np.abs(d) < 5) & (s.y >= base - 10) & (s.y < base - 5), [hull[0]])
    # and those who came with it lived here
    for cx, r in ((500, 17), (529, 11)):
        dx, dy = s.x - cx, s.y - 194
        dome = (np.hypot(dx, dy) < r) & (dy < 0)
        s.put(dome, hull, 0.44 + 0.4 * dx / r - 0.2 * dy / r)
        rib = np.abs(np.mod(np.arctan2(dy, dx), math.pi / 5) - math.pi / 10) < 0.035
        s.put(dome & (rib | (np.abs(np.hypot(dx, dy) - r * 0.62) < 0.45)), [hull[0]])
    s.put((s.x >= 510) & (s.x < 522) & (s.y >= 188) & (s.y < 194), [hull[1]])
    s.put((s.x >= 497) & (s.x < 503) & (s.y >= 187) & (s.y < 194), rgb("5a3440"))
    s.put(np.hypot(s.x - 509, s.y - 185) < 1.4, rgb("7ce0e0"))
    s.line([(541, 194), (541, 172)], 0.6, 0.5, [hull[1]])
    s.put(np.hypot(s.x - 541, s.y - 171) < 1.3, rgb("7ce0e0"))
    s.put((s.y >= 194) & (s.x > 430) & (s.x < 560), [rock[1]])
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
    sky(s, ((0, one("22a2e2")), (180, one("6ecdf0")), (300, one("c0ecee")), (360, one("ecf8e4"))), 18)
    for x, y, n, t, a in (
        (250, 90, 260, 5, 0.22),
        (560, 150, 250, 6, 0.26),
        (120, 202, 300, 6, 0.32),
        (420, 246, 330, 7, 0.38),
    ):
        mist(s, x, y, n, t, (255, 255, 250), a)
    sun(s, 470, 76, 26, (255, 252, 230), (255, 252, 214))
    sea = rgb("7fd8dc", "4fc0d4", "33a6c8", "2790bc", "207cae")
    m = s.y >= HORIZON
    s.put(m, sea, np.clip((s.y - HORIZON) / 44, 0, 0.99))
    s.put(m & (s.y < HORIZON + 1.2), rgb("c8f2ec"))
    rng = np.random.default_rng(3)
    for _ in range(150):  # light on the water, thickest under the sun
        y = HORIZON + 2 + 40 * rng.random() ** 1.5
        spread = 24 + (y - HORIZON) * 3
        x = 470 + rng.normal() * spread if rng.random() < 0.5 else rng.uniform(0, W)
        half = rng.uniform(1.5, 5) * (0.6 + (y - HORIZON) / 40)
        s.put(
            (np.abs(s.x - x) < half) & (np.abs(s.y - y) < 0.55),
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
    sky(s, ((0, one("2f97bf")), (120, one("1f6f9e")), (250, one("154d7c")), (360, one("0e3560"))), 20)
    for x, w, lean, a in (
        (60, 26, 0.5, 0.12),
        (150, 54, 0.52, 0.12),
        (300, 18, 0.5, 0.1),
        (370, 70, 0.54, 0.13),
        (560, 34, 0.5, 0.11),
    ):
        d = s.x - x - s.y * lean
        reach = 250 + 60 * noise(s.x, 40, w)
        for part, extra in ((1.0, 1.0), (0.5, 0.9)):
            for end, share in ((1.0, 0.45), (0.72, 0.55)):
                s.veil(
                    (np.abs(d) < w * part / 2 * (0.7 + s.y / 400)) & (s.y < reach * end),
                    (156, 226, 238),
                    a * share * extra,
                )
    for y0, seed in ((300, 5), (330, 6)):
        ridge = y0 - 26 * noise(s.x, 71, seed) - 8 * noise(s.x, 21, seed + 4)
        s.put(s.y >= ridge, [mix(one("154d7c"), one("0e3560"), (y0 - 290) / 50)])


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
    rock = rgb("174f7c", "1c5a88", "246896", "3580aa")
    ground = 178 - 18 * noise(s.x, 91, 31) - 6 * noise(s.x, 29, 32)
    whale(s, 470, 62, rgb("1b5784", "2f79a6", "4a96bc", "0e3560"))
    # an arch the sea has cut
    for cx, half, high, leg in ((120, 56, 104, 15), (330, 36, 62, 11)):
        d = s.dx(cx)
        out = np.hypot(d / half, (s.y - 178) / high) + 0.05 * (noise(s.x + s.y * 2, 13, 33) - 0.5)
        inn = np.hypot(d / (half - leg), (s.y - 178) / (high - leg * 1.3)) + 0.09 * (noise(s.x * 2 + s.y, 15, 34) - 0.5)
        m = (out < 1) & (inn > 1) & (s.y < 182)
        s.put(m, rock, 0.4 + 0.34 * d / half - 0.25 * (s.y - 178) / high * 0.4 + 0.3 * (noise(s.x, 8, 35) - 0.5))
        s.put(m & (out > 0.965) & (d > -half * 0.6), [rock[3]])
    # the drowned temple
    x, g = 548, 172
    for i, (half, y) in enumerate(((50, g), (44, g - 6), (38, g - 12))):
        s.put((np.abs(s.x - x) < half) & (s.y >= y - 6) & (s.y < y + 8), rock, 0.3 if i % 2 else 0.6)
        s.put((np.abs(s.x - x) < half) & (s.y >= y - 6) & (s.y < y - 5), [rock[3]])
    for i, dx in enumerate((-29, -17, -5, 7, 19, 31)):
        high = 40 if i not in (4,) else 17
        s.put((np.abs(s.x - x - dx) < 3) & (s.y >= g - 18 - high) & (s.y < g - 18), rock, 0.35 + 0.16 * (s.x - x - dx))
        s.put((np.abs(s.x - x - dx) < 4.2) & (s.y >= g - 18 - high) & (s.y < g - 16 - high), [rock[3]])
    s.put((s.x > x - 36) & (s.x < x + 14) & (s.y >= g - 66) & (s.y < g - 58), rock, 0.6)
    gable = (s.y - g + 82) / 16
    s.put((np.abs(s.x - x + 11) < 25 * gable) & (gable > 0) & (gable < 1), rock, np.where(s.x > x - 11, 0.9, 0.3))
    s.put(s.y >= ground, [rock[1]])
    s.put((s.y >= ground) & (s.y < ground + 1.8), [rock[3]])
    leaf = rgb("1c5a88", "2a7296")
    for i, (kx, high) in enumerate(
        ((22, 74), (40, 52), (212, 88), (232, 60), (250, 72), (404, 70), (420, 46), (616, 58))
    ):
        kelp(s, kx, 176, high, leaf, i)
    s.put(s.y >= 228, [rock[1]])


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
    s.put(s.y >= 206, [rock[1]])


# --- cave ------------------------------------------------------------------------


def spike(s: Scene, cx: float, root: float, length: float, half: float, tones, seed: int, power: float = 1.5) -> None:
    """A stalactite (`length` > 0, down from `root`) or stalagmite, lit from the right."""
    t = (s.y - root) / length
    d = s.dx(cx) - 1.5 * np.sin(t * 4 + seed)
    ring = 0.1 * np.sin(t * abs(length) / 3.2 + seed)
    edge = half * np.clip(1 - t, 0, 1) ** power * (1 + ring) + 0.7
    m = (np.abs(d) < edge) & (t >= -0.1) & (t < 1)
    side = d / np.maximum(edge, 0.5)
    s.put(m, tones, 0.42 + 0.4 * side + 0.16 * (np.sin(t * abs(length) / 3.2 + seed) > 0.72))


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


def cave_wall(s: Scene) -> None:
    """A great hall: rock on rock into the distance, the farthest in a pale haze."""
    sky(s, ((0, one("4c4058")), (170, one("5a4c64")), (360, one("332a40"))), 14)
    haze = np.hypot((s.x - 330) / 300, (s.y - 190) / 170)
    for r, a in ((1.0, 0.1), (0.72, 0.12), (0.46, 0.14)):
        s.veil(haze + 0.12 * (noise(s.x, 53, 3) - 0.5) < r, (132, 116, 140), a)
    depths = rgb("5e5068", "4e4259", "3e344a", "302838")
    for i, tone in enumerate(depths):
        n = 71 - i * 9
        roof = 14 + i * 13 - 8 * (i == 0) + (54 - 6 * i) * noise(s.x, n, 60 + i) * noise(s.x, n * 2.3, 70 + i) * 1.5
        roof = roof + 5 * noise(s.x, 11, 80 + i, False)
        floor = (
            336 - i * 11 - 52 * noise(s.x, n, 90 + i) * noise(s.x, n * 2.1, 95 + i) - 5 * noise(s.x, 13, 85 + i, False)
        )
        light = mix(tone, (150, 134, 156), 0.2)
        order = np.clip((s.x - 30) % 640, 0, 640)
        gap = 0.5 + 0.5 * np.sin(order / 640 * math.tau * (2 + i) + i * 2.1)
        waist = 0.05 * np.abs((s.y - 180) / 180) ** 2 + 0.012 * np.sin(s.y / 9 + i) + 0.01 * np.sin(s.y / 23)
        pillar = (gap > 0.955 - 0.012 * i - waist) & (s.y < 400)
        if i in (1, 2):
            s.put(pillar, [tone])
            s.put(pillar & ~np.roll(pillar, -round(2.2 * s.k), 1), [light])
        s.put((s.y < roof - 26) | (s.y >= floor + 36 + 10 * i), [tone])
        if i < 2:
            continue
        s.put(
            ((s.y < roof - 26) & (s.y >= roof - 28)) | ((s.y >= floor + 36 + 10 * i) & (s.y < floor + 37.8 + 10 * i)),
            [light],
        )
    for x, w, a in ((214, 30, 0.1), (252, 12, 0.08), (438, 22, 0.07)):  # daylight through a crack
        d = np.abs(s.x - x - s.y * 0.2)
        s.veil((d < w * (0.4 + s.y / 420)) & (s.y < 300), (190, 206, 224), a)
    for x, y, size, tones in ((96, 330, 20, CYAN), (560, 322, 24, VIOLET), (372, 344, 14, CYAN)):
        crystals(s, x, y, size, [mix(t, (70, 58, 84), 0.45) for t in tones])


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
    for x, size, look in ((70, 24, CYAN), (300, 20, VIOLET), (492, 26, CYAN)):
        crystals(s, x, 164, size, [mix(t, tones[1], 0.3) for t in look])
    s.put(s.y >= top, [tones[1]])
    s.put((s.y >= top) & (s.y < top + 1.7), [tones[3]])
    s.put(s.y >= 190, [tones[1]])


def cave_near(s: Scene) -> None:
    tones = rgb("17121f", "1f1929", "2b2338", "3f3450")
    rng = np.random.default_rng(123)
    top = 212 - 12 * noise(s.x, 80, 121) - 6 * noise(s.x, 21, 122)
    for x, high, half in ((142, 176, 20), (166, 92, 14), (474, 198, 24), (446, 110, 15)):
        spike(s, x, 216, -high, half, tones, x, 1.15)
    for i in range(12):
        x = (i + rng.uniform(0.1, 0.9)) * W / 12
        spike(s, x, 214, -(rng.uniform(26, 50) if i % 3 else rng.uniform(80, 130)), rng.uniform(7, 13), tones, i)
    crystals(s, 232, 206, 40, VIOLET)
    crystals(s, 566, 208, 32, CYAN)
    stem, cap = rgb("4a5868"), rgb("1f6a78", "35a0a0", "84e4cc")
    for x, size in ((338, 24), (356, 15), (322, 13), (64, 20), (78, 12), (620, 14)):
        mushroom(s, x, 208, size, stem, cap)
    s.put(s.y >= top, [tones[1]])
    s.put((s.y >= top) & (s.y < top + 2), [tones[3]])
    s.put(s.y >= 232, [tones[1]])


# --- clouds ----------------------------------------------------------------------

CLOUDS = {  # never quite white: the ninja is
    "clouds": rgb("94c8e8", "b4dcf0", "d4edf7", "ecf8fb"),
    "clouds-desert": rgb("a8c0d8", "cad2da", "e4e0d6", "f4eee0"),
    "clouds-mars": rgb("cd8a66", "dc9f76", "e9b88c", "f4d0a6"),
    "clouds-lagoon": rgb("86cee6", "acdfec", "d0f0f4", "eafafa"),
}
PUFFS = (  # (w, h, puffs: x, y above the flat foot, radius)
    (66, 28, ((10, 3, 7), (20, 7, 9), (32, 11, 11.5), (43, 8, 10), (52, 4, 7.5), (59, 2, 5))),
    (44, 18, ((7, 2, 5), (15, 6, 6.5), (24, 7, 7.5), (32, 4, 6.5), (38, 1.5, 4))),
)


def cloud(index: int, tones, k: float) -> Image.Image:
    w, h, puffs = PUFFS[index]
    ys, xs = np.mgrid[0 : round(h * k), 0 : round(w * k)]
    x, y = (xs + 0.5) / k, (ys + 0.5) / k
    foot = h - 3.0
    on = np.zeros(x.shape, bool)
    tone = np.zeros(x.shape)
    for px, up, r in sorted(puffs, key=lambda p: p[2], reverse=True):
        d = np.hypot(x - px, y - foot + up)
        m = (d < r) & (y < foot)
        lit = 0.62 - (y - foot + up) / r * 0.3 + (x - px) / r * 0.16
        tone = np.where(m, np.where(on, np.maximum(tone * 0.92, lit), lit), tone)
        on |= m
    tone = np.where(y > foot - 4 - 2 * np.sin(x * 0.4), np.minimum(tone, 0.45), tone)
    tone = np.where(y > foot - 1.6, 0.1, tone)
    tail = (np.abs(x - w * 0.56) < w * 0.24) & (y >= foot + 0.5) & (y < foot + 2.0)
    on |= tail
    tone = np.where(tail, 0.1, tone)
    step = np.clip((tone * 4).astype(int), 0, 3)
    return Image.fromarray(np.dstack([np.array(tones, np.uint8)[step], on.astype(np.uint8) * 255]))


# --- output ----------------------------------------------------------------------

Draw = Callable[[Scene], None]
STRIPS: dict[str, list[tuple[int, Draw]]] = {
    "desert": [(200, desert_far), (220, desert_mid), (160, desert_near)],
    "mars": [(200, mars_far), (240, mars_mid), (160, mars_near)],
    "lagoon": [(96, lagoon_far), (96, lagoon_near)],
    "deep": [(240, deep_far), (220, deep_near)],
    "cave": [(140, cave_far_top), (200, cave_far_floor), (240, cave_near)],
}
SKIES: dict[str, Draw] = {
    "desert": desert_sky, "mars": mars_sky, "lagoon": lagoon_sky, "deep": deep_sky, "cave": cave_wall,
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
            for i in range(len(PUFFS)):
                write(cloud(i, tones, 2), HIGH, f"{folder}/cloud_{i + 1}.png")
                write(cloud(i, tones, 1), LOW, f"{folder}/cloud_{i + 1}.png")


if __name__ == "__main__":
    main()
