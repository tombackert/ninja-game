"""What lies behind the round windows of the bosses' halls (scripts/shrine_hall.py, `Hall.VIEW`).

A view is a few strips, each 640 px wide and as high as the window. They repeat to
the sides and move at a share of the camera's speed, the far ones the least, so the
window opens into a land and not onto a picture. What the camera shows during the
fight is their middle (x = 320).

    shadow_hall   the deep sea: a sun of light, a drowned city, a whale, gates, kelp
    stone_hall    the heart of the mountain: a cave as wide as a land, a crystal in its light
    fire_hall     the caldera: falls of fire from its rim, a gate in the lake, old forges

Usage:
    python tools/gen_hall_views.py [--preview PATH]
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from typing import Callable

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools import art_air as air  # noqa: E402
from tools.art_canvas import HIGH, LOW, rgb  # noqa: E402
from tools.gen_backdrops import W, Scene, crystals, fan, kelp, mushroom, noise, spike, whale  # noqa: E402

HIGH_PX = 112  # height of a strip
MID = W / 2


class Part(Scene):
    """A piece of `s`, `zoom` times as large around (x, y)."""

    def __init__(self, s: Scene, x: float, y: float, zoom: float) -> None:
        self.k, self.h = s.k * zoom, s.h
        self.x, self.y = (s.x - x) / zoom, (s.y - y) / zoom
        self.rgb, self.on = s.rgb, s.on

    def dx(self, cx: float) -> np.ndarray:
        return self.x - cx


def roof(s: Scene, x: float, y: float, half: float, high: float, tones) -> None:
    """A swept roof, its eaves at `y`."""
    d = np.abs(s.x - x) / half
    top = y - high * np.clip(1 - d, 0, 1) ** 1.7 - 1.6
    m = (d < 1) & (s.y >= top) & (s.y < y - 2.4 * d**3)
    s.put(m, tones, 0.5)
    s.put(m & (s.y < top + 1.2), [tones[-1]])


def pagoda(s: Scene, x: float, base: float, size: float, floors: int, tones) -> None:
    y = base
    for i in range(floors):
        half = size * (1 - i * 0.14)
        s.put((np.abs(s.x - x) < half * 0.56) & (s.y >= y - size * 0.62) & (s.y < y), tones, 0.3)
        for k in (-0.3, 0.3):  # dark openings
            s.put((np.abs(s.x - x - half * k) < half * 0.1) & (s.y >= y - size * 0.4) & (s.y < y - 1), [tones[0]])
        y -= size * 0.58
        roof(s, x, y, half, size * 0.34, tones)
    s.line([(x, y - size * 0.2), (x, y - size * 0.95)], 0.9, 0.5, [tones[-1]])


def torii(s: Scene, x: float, base: float, size: float, tones, lean: float = 0.0) -> None:
    """A gate of two posts, `size` px high."""
    u = s.x - x - (base - s.y) * lean
    up = (base - s.y) / size
    for k in (-0.42, 0.42):
        d = np.abs(u - k * size * (1 - 0.06 * up))
        s.put((d < size * 0.06) & (up >= 0) & (up < 0.95), tones, 0.35 + 0.3 * (u < k * size))
    s.put((np.abs(u) < size * 0.5) & (up > 0.64) & (up < 0.72), tones, 0.35)
    bow = 0.1 * (np.abs(u) / size / 0.64) ** 2
    beam = (np.abs(u) < size * 0.64) & (up > 0.86 + bow) & (up < 1.0 + bow)
    s.put(beam, tones, 0.5)
    s.put(beam & (up > 0.95 + bow), [tones[-1]])


def turned(image: Image.Image, tones) -> Image.Image:
    """The same strip in another light: its dark and bright parts in `tones`."""
    a = np.asarray(image).astype(float)
    light = (a[..., :3] @ (0.3, 0.59, 0.11)) / 255
    at = np.linspace(0, 1, len(tones))
    a[..., :3] = np.dstack([np.interp(light, at, [t[c] for t in tones]) for c in range(3)])
    return Image.fromarray(np.clip(a.round(), 1, 255).astype(np.uint8) * (a[..., 3:] > 0))


# --- the deep sea ---------------------------------------------------------------------
def shadow_sky(s: Scene) -> None:
    air.gradient(s, ((0, (72, 176, 204)), (40, (46, 138, 182)), (112, (22, 86, 134))), 3)
    for color, size in (((84, 180, 208), 52), ((118, 204, 220), 45), ((176, 232, 236), 36), ((228, 250, 246), 31)):
        s.put(np.hypot(s.x - MID, s.y - 56) < size, [color])
    for x, w, lean, a in ((236, 14, 0.5, 0.3), (272, 26, 0.5, 0.34), (322, 12, 0.5, 0.26), (352, 30, 0.5, 0.3),
                          (420, 20, 0.5, 0.3), (510, 34, 0.5, 0.3), (60, 30, 0.5, 0.3),
                          (140, 18, 0.5, 0.3)):  # fmt: skip
        d = np.abs(s.dx(x) - s.y * lean) / (w / 2 * (0.7 + s.y / 150))
        air.blend(s, d < 1, (214, 246, 246), a * np.clip(1 - s.y / 118, 0, 1))


def shadow_far(s: Scene) -> None:
    ground = 99 - 7 * noise(s.x, 64, 3) - 2 * noise(s.x, 15, 4)
    for x, size, floors in ((291, 15, 4), (350, 11, 3), (372, 8, 2), (262, 9, 2), (430, 14, 3), (540, 16, 4),
                            (590, 9, 2), (70, 13, 3), (150, 15, 4), (196, 9, 2)):  # fmt: skip
        pagoda(s, x, 97, size, floors, rgb("2f86ae", "3f9abd", "5db2cc", "9cdbe2"))
    for x, size in ((326, 9), (402, 11), (482, 12), (110, 11), (226, 12)):
        roof(s, x, 94, size, size * 0.5, rgb("2f86ae", "3f9abd", "5db2cc", "9cdbe2"))
    s.put(s.y >= ground, [(40, 132, 172)])
    s.put((s.y >= ground) & (s.y < ground + 1.2), [(120, 204, 216)])
    air.haze(s, 58, 104, (70, 166, 196), 0.6, s.on)


def shadow_whale(s: Scene) -> None:
    tones = rgb("1c5f8c", "2f7ba4", "62aac4", "0e3a62")
    whale(Part(s, 450, 38, 0.62), 0, 0, tones)
    whale(Part(s, 502, 55, 0.24), 0, 0, tones)  # with her calf


def shadow_fish(s: Scene) -> None:
    rng = np.random.default_rng(5)
    for cx, cy, wide, count in ((60, 66, 30, 15), (250, 30, 20, 9), (420, 74, 34, 17), (560, 44, 22, 9)):
        for _ in range(count):
            a, r = rng.uniform(0, math.tau), rng.random() ** 0.6
            x, y, long = cx + math.cos(a) * r * wide, cy + math.sin(a) * r * wide * 0.32, rng.uniform(1.5, 2.3)
            d, up = s.dx(x), np.abs(s.y - y)
            tail = (d > long * 0.7) & (d < long * 1.7) & (up < (d - long * 0.6) * 0.8)
            s.put((np.hypot(d / long, up / (long * 0.4)) < 1) | tail, rgb("1a5680", "2c7298"), rng.random())


def shadow_near(s: Scene) -> None:
    dark = rgb("10405f", "175475", "206a8c", "4798b2")
    ground = 104 - 9 * noise(s.x, 53, 11) - 3 * noise(s.x, 13, 12)
    for x, size, lean in ((338, 44, 0.05), (466, 50, -0.07), (40, 46, 0.04), (190, 38, -0.05)):
        torii(s, x, 103, size, dark, lean)
    for x, high in ((560, 46), (572, 30), (118, 40), (404, 34)):  # broken columns
        s.put((np.abs(s.x - x) < 3.4) & (s.y > 102 - high + noise(s.x * 9, 20, x) * 4) & (s.y < 104), dark,
              0.3 + 0.1 * (x - s.x))  # fmt: skip
    s.put(s.y >= ground, [dark[1]])
    s.put((s.y >= ground) & (s.y < ground + 1.2), [dark[3]])
    air.haze(s, 100, 116, dark[0], 0.8, s.y >= ground + 1.2)
    for x, r in ((300, 9), (366, 8), (386, 10), (236, 9), (510, 11), (80, 9), (146, 10)):
        fan(s, x, 102, r, rgb("2a5f86", "4a86a4"))


def shadow_kelp(s: Scene) -> None:
    leaf = rgb("0c3350", "15506c")
    for i, (x, high) in enumerate(
        ((270, 78), (281, 52), (366, 64), (377, 88), (428, 70), (504, 84), (516, 60), (600, 76), (24, 66), (96, 86),
         (108, 58), (176, 74), (214, 62))):  # fmt: skip
        kelp(s, x, 113, high, leaf, i, 0.8)


# --- the heart of the mountain ------------------------------------------------------------
def stone_sky(s: Scene) -> None:
    """A cave as wide as a land, and the light at its heart."""
    air.gradient(s, ((0, (62, 40, 112)), (56, (96, 66, 164)), (112, (70, 46, 124))), 3)
    for color, size in (((112, 80, 186), 60), ((140, 104, 212), 50), ((178, 142, 236), 40), ((214, 186, 252), 31)):
        s.put(np.hypot(s.x - MID, s.y - 54) < size, [color])
    for k in range(13):  # its rays
        a = k / 13 * math.tau + 0.2
        u = (s.x - MID) * math.cos(a) + (s.y - 54) * math.sin(a)
        v = -(s.x - MID) * math.sin(a) + (s.y - 54) * math.cos(a)
        air.blend(s, (u > 24) & (np.abs(v) < u * 0.045), (232, 214, 255), 0.22 * np.clip(1 - u / 150, 0, 1))
    tones = rgb("3c2874", "4e3890", "664cac")
    for i, (x, long, half) in enumerate(((40, 64, 11), (120, 48, 9), (182, 74, 12), (250, 44, 8), (392, 50, 9),
                                         (452, 78, 12), (530, 52, 9), (600, 70, 11))):  # fmt: skip
        spike(s, x, 0, long, half, tones, i, 1.2)
        spike(s, x + 34, 116, -long * 0.7, half, tones, i + 5, 1.2)


def stone_heart(s: Scene) -> None:
    """The crystal the mountain is named for."""
    for turn, high, half, tone in ((-62, 24, 4.4, 0.0), (58, 26, 4.6, 0.0), (-38, 37, 5.6, 0.0), (35, 34, 5.4, 0.0),
                                   (-14, 47, 6.6, 0.0), (15, 43, 6.2, 0.0), (0, 54, 7.4, 0.06)):  # fmt: skip
        a = math.radians(turn)
        ux, uy = math.sin(a), -math.cos(a)
        px, py = s.x - MID - turn * 0.07, s.y - 88
        along, across = px * ux + py * uy, -px * uy + py * ux
        w = half * np.where(along < high * 0.7, 1.0, np.clip((high - along) / (high * 0.3), 0, 1))
        m = (along > -6) & (along < high) & (np.abs(across) < w)
        face = np.where(across > w * 0.25, 0.95, np.where(across > -w * 0.4, 0.55, 0.15))
        s.put(m, rgb("7c48d8", "a874f8", "d4acff", "fbf0ff"), face * 0.9 + tone)


def stone_far(s: Scene) -> None:
    tones = rgb("32215e", "412c78", "553c94", "8462c4")
    top = 95 - 8 * noise(s.x, 58, 21) - 3 * noise(s.x, 14, 22)
    for i, (x, high, half) in enumerate(((286, 40, 7), (272, 24, 6), (364, 50, 8), (352, 26, 5), (30, 54, 9),
                                         (96, 36, 7), (160, 60, 10), (214, 32, 7), (430, 44, 8), (486, 62, 10),
                                         (548, 38, 7), (612, 30, 6))):  # fmt: skip
        spike(s, x, 100, -high, half, tones, i + 2, 1.2)
    for x, size, floors in ((330, 9, 2), (510, 11, 3), (130, 12, 3)):  # an old pagoda of stone
        pagoda(s, x, 96, size, floors, tones)
    s.put(s.y >= top, [tones[1]])
    s.put((s.y >= top) & (s.y < top + 1.2), [tones[3]])
    air.haze(s, 70, 108, (104, 74, 172), 0.5, s.on)


def stone_bats(s: Scene) -> None:
    rng = np.random.default_rng(8)
    for cx, cy, count in ((60, 34, 5), (230, 62, 4), (410, 26, 6), (560, 52, 4)):
        for k in range(count):
            x, y, w = cx + rng.uniform(-20, 20), cy + rng.uniform(-12, 12), rng.uniform(2.2, 3.4)
            d, up = np.abs(s.dx(x)) / w, s.y - y
            wing = -0.9 * np.sin(np.clip(d, 0, 1) * math.pi) * (1.3 if k % 2 else -0.9)
            s.put((d < 1) & (np.abs(up - wing) < 0.75 - 0.35 * d), rgb("2a1a52"))


def stone_near(s: Scene) -> None:
    dark = rgb("1c1238", "281a4c", "382662", "6a4aa0")
    top = 105 - 8 * noise(s.x, 49, 31) - 3 * noise(s.x, 12, 32)
    for i, (x, high, half) in enumerate(((268, 30, 8), (394, 52, 11), (36, 44, 10), (212, 50, 11), (470, 34, 9),
                                         (590, 48, 10))):  # fmt: skip
        spike(s, x, 110, -high, half, dark, i + 9, 1.15)
    stem, cap = rgb("3c5878", "5c84a0"), rgb("1c6c84", "30a8ac", "8cf0d8")
    for x, size in ((292, 27), (304, 16), (281, 13), (358, 20), (370, 12), (120, 26), (134, 15), (438, 22), (530, 28),
                    (544, 16), (74, 14)):  # fmt: skip
        mushroom(s, x, 107, size, stem, cap)
    for x, size in ((340, 15), (176, 20), (498, 17), (620, 18)):
        crystals(s, x, 106, size, rgb("5a34ac", "8a5ce0", "d0a8ff"))
    s.put(s.y >= top, [dark[1]])
    s.put((s.y >= top) & (s.y < top + 1.2), [dark[3]])


def stone_vines(s: Scene) -> None:
    """Roots and glowing threads from the roof."""
    dark, glow = rgb("1a1034", "2e1e54"), rgb("58d0c8", "b8fff0")
    for i, (x, long) in enumerate(((270, 52), (279, 30), (301, 22), (346, 26), (363, 60), (372, 36), (24, 50), (60, 34),
                                   (110, 64), (150, 28), (200, 56), (232, 38), (420, 52), (460, 30), (512, 62),
                                   (566, 40), (610, 54))):  # fmt: skip
        s.line([(x + 1.6 * math.sin(t * 5 + i), long * t) for t in np.linspace(0, 1, 9)], 0.8, 0.4, dark, 0.9 * (i % 2))
        for k in range(3):
            y = long * (0.42 + 0.28 * k)
            s.put(np.hypot(s.x - x - 1.6 * math.sin(y / long * 5 + i), s.y - y) < (1.5 if k == 2 else 1.0), glow, k / 3)


# --- the caldera ------------------------------------------------------------------------------
def fire_sky(s: Scene) -> None:
    """Night over the crater, and the fire in it as bright as a sun."""
    air.gradient(s, ((0, (48, 26, 52)), (40, (112, 42, 58)), (74, (206, 84, 54)), (112, (240, 140, 66))), 3)
    for color, size in (((150, 54, 58), 58), ((196, 78, 56), 49), ((240, 128, 62), 40), ((255, 206, 110), 32),
                        ((255, 236, 170), 27)):  # fmt: skip
        s.put(np.hypot(s.x - MID, s.y - 52) < size, [color])
    rng = np.random.default_rng(3)
    for _ in range(70):  # sparks in the night
        x, y = rng.uniform(0, W), rng.uniform(0, 60)
        s.put(np.hypot(s.dx(x), s.y - y) < rng.uniform(0.4, 0.8), [(255, 176, 96)])


def fire_rim(s: Scene) -> None:
    """The wall of the crater, falls of fire, forges on its ledges."""
    tones = rgb("5a2238", "74303e", "944244", "d06a4c")
    top = 76 - 15 * noise(s.x, 74, 41) - 6 * noise(s.x, 21, 42) - 2 * noise(s.x, 7, 43)
    top = top + 18 * np.exp(-(((s.x - MID) / 34) ** 2))  # it dips before the light
    wall = s.y >= top
    u = (s.x + 5 * noise(s.y, 19, 44)) % 9 / 9
    s.put(wall, tones[:3], 0.25 + 0.6 * u)
    s.put(wall & (s.y < top + 1.2), [tones[3]])
    for x, wide in ((268, 2.2), (384, 3.0), (60, 2.6), (150, 2.0), (210, 2.4), (452, 2.0), (520, 3.2), (598, 2.2)):
        d = np.abs(s.dx(x) + 1.5 * np.sin(s.y * 0.14 + x)) / (wide * (0.7 + s.y / 150))
        s.put(wall & (d < 1.5), [(216, 78, 44)])
        s.put(wall & (d < 1), rgb("ff9a3c", "ffd070", "fff2b8"), 1 - d)
    iron = rgb("2e1626", "421e2e", "5a2a36", "c8683e")
    for x, base, size, floors in ((286, 92, 9, 2), (358, 94, 11, 3), (106, 88, 12, 3), (486, 90, 11, 2),
                                  (566, 92, 9, 3), (24, 92, 10, 2), (424, 92, 8, 2), (182, 90, 9, 3)):  # fmt: skip
        pagoda(s, x, base, size, floors, iron)
        s.put((np.abs(s.dx(x)) < size * 0.2) & (s.y > base - size * 0.4) & (s.y < base - 1), [(255, 206, 110)])


def fire_crows(s: Scene) -> None:
    rng = np.random.default_rng(12)
    for cx, cy, count in ((90, 30, 5), (270, 40, 3), (440, 24, 5), (590, 44, 4)):
        for k in range(count):
            x, y, w = cx + rng.uniform(-22, 22), cy + rng.uniform(-10, 10), rng.uniform(2.4, 3.8)
            d, up = np.abs(s.dx(x)) / w, s.y - y
            wing = -1.3 * np.sin(np.clip(d, 0, 1) * math.pi * 0.8) * (1 if k % 2 else -0.5)
            s.put((d < 1) & (np.abs(up - wing) < 0.8 - 0.5 * d), rgb("2a1220"))


def fire_lake(s: Scene) -> None:
    """The lake of fire, its crust in floes, and a gate that stands in it."""
    top = 84.0
    lake = s.y >= top
    deep = (s.y - top) / 28
    bands = noise(s.x * 0.5 + 40 * np.floor(s.y / 1.5), 12, 51)
    s.put(lake, rgb("c8401e", "f07426", "ffae44", "ffdc80"), 0.66 - 0.5 * deep + 0.4 * (bands - 0.5))
    s.put(lake & (s.y < top + 1), [(255, 240, 180)])
    path = lake & (np.abs(s.x - MID) < 24 - 10 * deep)  # the light's path on it
    s.put(path & (bands > 0.42), [(255, 244, 196)])
    rng = np.random.default_rng(21)
    for _ in range(46):
        x, y = rng.uniform(0, W), top + 2.5 + 25 * rng.random() ** 1.3
        w, h = rng.uniform(5, 13) * (0.45 + (y - top) / 26), 0.6 + (y - top) * 0.07
        d = (s.dx(x) / w) ** 2 + ((s.y - y) / h) ** 2
        s.put(lake & (d < 1), rgb("3a1626", "542030"), 0.9 * (s.y < y))
    torii(s, 320, 94, 42, rgb("240e1c", "36162a", "4c2234", "c86040"), 0.0)
    torii(s, 116, 93, 34, rgb("240e1c", "36162a", "4c2234", "c86040"), -0.04)
    torii(s, 540, 94, 38, rgb("240e1c", "36162a", "4c2234", "c86040"), 0.05)


def fire_near(s: Scene) -> None:
    """Basalt as it breaks: columns of it, black before the light."""
    dark = rgb("140a18", "20101f", "301a2a", "8c3e34")
    n = np.floor(s.x / 6.4)
    near = np.clip((np.abs(n * 6.4 - MID) - 14) / 34, 0, 1)  # low before the light
    top = 109 - near * (26 * noise(n * 6.4, 60, 61) + 9 * noise(n * 6.4, 15, 62)) - 2.4 * (n % 2)
    m = s.y >= top
    s.put(m, dark[:3], 0.15 + 0.8 * ((s.x / 6.4) % 1))
    s.put(m & (s.y < top + 1.1), [dark[3]])
    for x, high in ((262, 44), (214, 40), (488, 34), (70, 46), (600, 38)):  # old hammers, struck into it
        s.line([(x, 108), (x + 3, 108 - high)], 1.3, 1.1, dark[:3], 0.8)
        s.line([(x - 4, 107 - high), (x + 10, 109 - high)], 3.4, 3.4, dark[:3], 0.6)
        s.line([(x - 4, 104.4 - high), (x + 10, 106.4 - high)], 0.5, 0.5, [dark[3]])


def fire_chains(s: Scene) -> None:
    """Chains as thick as trees hang from the night."""
    dark = rgb("180c1a", "2c1826", "5c2e34")
    for x, long in ((284, 58), (366, 76), (20, 70), (92, 50), (168, 82), (236, 44), (430, 62), (500, 78), (572, 52)):
        for k in range(int(long / 6)):
            y = 3 + k * 6
            d = np.hypot(s.dx(x) / (2.4 if k % 2 else 1.1), (s.y - y) / 4.2)
            s.put((d < 1) & ((d > 0.5) | (k % 2 == 0)), dark, 0.9 - 0.4 * (s.dx(x) + 2) / 2)


VIEWS: dict[str, dict[str, Callable[[Scene], None]]] = {
    "shadow_hall": {
        "sky": shadow_sky,
        "far": shadow_far,
        "whale": shadow_whale,
        "fish": shadow_fish,
        "near": shadow_near,
        "kelp": shadow_kelp,
    },
    "stone_hall": {
        "sky": stone_sky,
        "heart": stone_heart,
        "far": stone_far,
        "bats": stone_bats,
        "near": stone_near,
        "vines": stone_vines,
    },
    "fire_hall": {
        "sky": fire_sky,
        "rim": fire_rim,
        "crows": fire_crows,
        "lake": fire_lake,
        "near": fire_near,
        "chains": fire_chains,
    },
}


# Views that change their light in the fight: a second picture of every strip, `view_<name>_red`
RED = {
    "shadow_hall": rgb("14040f", "3a0c24", "7a1a30", "b42e36", "ee6844", "ffb47c", "ffdca8"),
    "stone_hall": rgb("16041e", "4a0c3c", "8c1c54", "d03a6c", "ff7488", "ffb8a8", "fff0dc"),
    "fire_hall": rgb("060a24", "101c54", "1c3c9c", "2c78dc", "58b8ff", "b0e8ff", "f4feff"),  # the hottest fire is blue
}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--preview", help="write the strips of each view over each other")
    args = ap.parse_args()
    sheets = []
    for hall, strips in VIEWS.items():
        sheet = Image.new("RGBA", (W * 2, HIGH_PX * 2))
        for name, draw in strips.items():
            for root, k in ((LOW, 1), (HIGH, 2)):
                s = Scene(HIGH_PX, k)
                draw(s)
                path = os.path.join(root, "entities", "boss", hall, f"view_{name}.png")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                s.image().save(path, optimize=True)
                if hall in RED:
                    turned(s.image(), RED[hall]).save(path.replace(".png", "_red.png"), optimize=True)
            sheet.alpha_composite(s.image())
        sheets.append(sheet)
    if args.preview:
        out = Image.new("RGB", (W * 2, HIGH_PX * 2 * len(sheets)))
        for i, sheet in enumerate(sheets):
            out.paste(sheet, (0, i * HIGH_PX * 2))
        out.save(args.preview)


if __name__ == "__main__":
    main()
