"""What lies behind the round windows of the bosses' halls (scripts/shrine_hall.py, `Hall.VIEW`).

A view is a few strips, each 640 px wide and as high as the window. They repeat to
the sides and move at a share of the camera's speed, the far ones the least, so the
window opens into a land and not onto a picture. What the camera shows during the
fight is their middle (x = 320).

    shadow_hall   the deep sea: a sun of light, a drowned city, a whale, gates, kelp
    stone_hall    the heart of the mountain: a cave as wide as a land, a crystal in its light
    fire_hall     the caldera: falls of fire from its rim, a gate in the lake, old forges
    tide_hall     the bay: limestone towers, a fleet, a gate in the sea, a wave about to break
    king_hall     the desert: pyramids under a great sun, a buried city, a caravan on the dunes
    serpent_hall  the jungle: a temple on a waterfall, giant trees, parrots, lianas
    lamp_hall     Mars at dusk: a volcano, slabs that hover, a harbour without a sea

Usage:
    python tools/gen_hall_views.py [HALL ...] [--preview PATH]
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
from tools.gen_backdrops import (  # noqa: E402
    W,
    Scene,
    blade,
    butte,
    camel,
    canopy,
    crown,
    crystals,
    dune,
    fall,
    fan,
    karst,
    kelp,
    liana,
    mushroom,
    noise,
    palm,
    pyramid,
    spike,
    step_temple,
    sunbeams,
    tassel,
    tree_fern,
    trunk,
    whale,
)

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


# --- the bay -----------------------------------------------------------------------------------
def tide_sky(s: Scene) -> None:
    """Late light over the sea, its clouds all with their feet at one height."""
    air.gradient(s, ((0, (64, 152, 190)), (40, (120, 198, 208)), (78, (214, 236, 214)), (112, (246, 240, 206))), 3)
    for color, size in (((158, 218, 212), 50), ((196, 232, 212), 42), ((236, 244, 214), 33), ((255, 252, 230), 27)):
        s.put(np.hypot(s.x - MID, s.y - 50) < size, [color])
    rng = np.random.default_rng(8)
    far, near = rgb("a6d6d8", "c0e2da", "dcf0e0"), rgb("94cad2", "bce0da", "e2f2e2", "f8fcf0")
    for x, foot, wide, high, r, tones in ((120, 78, 120, 26, 7, far), (450, 78, 130, 30, 8, far),
                                          (590, 76, 90, 34, 8, near),
                                          (236, 77, 70, 22, 6, near), (402, 77, 60, 18, 5, near)):  # fmt: skip
        air.cumulus(s, rng, x, foot, wide, high, r, tones, 1, 2, 84)


def tide_far(s: Scene) -> None:
    """Limestone towers in the haze, pines on their heads, a pagoda between them."""
    stone, green = rgb("6ea8b4", "88bcc0", "a8d2cc"), rgb("4c9494", "66a89c", "8cc4a8")
    for i, (cx, top, half) in enumerate(((268, 50, 9), (286, 38, 12), (360, 44, 11), (380, 56, 8), (440, 34, 15),
                                         (470, 52, 9), (560, 42, 13), (40, 36, 15), (70, 52, 10), (150, 44, 12),
                                         (176, 56, 8))):  # fmt: skip
        karst(s, cx, top, half, stone, green, 12 + i * 5, 82)
    for x, size, floors in ((250, 6, 3), (404, 7, 3), (110, 7, 4), (520, 6, 3)):
        pagoda(s, x, 82, size, floors, rgb("4a8a94", "609ea0", "7cb4ac", "c4e2cc"))
    air.haze(s, 46, 82, (206, 234, 218), 0.5, s.y < 82)


def tide_gulls(s: Scene) -> None:
    rng = np.random.default_rng(4)
    for cx, cy, count in ((70, 26, 5), (250, 34, 4), (400, 22, 4), (540, 38, 5)):
        for k in range(count):
            x, y, w = cx + rng.uniform(-26, 26), cy + rng.uniform(-11, 11), rng.uniform(2.6, 4.4)
            d, up = np.abs(s.dx(x)) / w, s.y - y
            wing = -1.5 * np.sin(np.clip(d, 0, 1) * math.pi * 0.8) * (1 if k % 2 else -0.5)
            s.put((d < 1) & (np.abs(up - wing) < 0.9 - 0.5 * d), rgb("ffffff", "f0f6ec") if k % 3 else rgb("3c7c90"))


def sails(s: Scene, x: float, base: float, k: float, seed: int) -> None:
    """A war junk: high stern, two battened sails, a banner."""
    dark, sail = rgb("35505f", "4c6c76", "6d8c8c"), rgb("b8523c", "d87450", "f0a070")
    dx, up = s.dx(x) / k, (base - s.y) / k
    deck = 4.4 + 0.02 * dx**2 + 2.6 * np.clip((-dx - 8) / 5, 0, 1)
    s.put((np.abs(dx) < np.minimum(15 - (4.4 - up) * 0.8, 17)) & (up >= 0) & (up < deck), dark, 0.3 + 0.12 * up)
    for mx, high, half in ((-3, 27, 7.5), (8, 20, 5)):
        s.put((np.abs(dx - mx) < 0.5) & (up > 4) & (up < high + 2), dark)
        t = (high - up) / (high - 7)
        cloth = (t > 0) & (t < 1) & (np.abs(dx - mx - 1.2) < half * (0.62 + 0.38 * np.sqrt(np.clip(t, 0, 1))))
        s.put(cloth, sail, 0.35 + 0.06 * (dx - mx))
        s.put(cloth & ((high - up) % 4 < 0.9 / k), rgb("8c3c34"))
    s.put((np.abs(up - 28 - 0.6 * np.sin(dx + seed)) < 1.1) & (dx > -3) & (dx < 4), rgb("c43c34"))
    s.put((np.abs(dx) < 13) & (up < 0) & (up > -5) & ((s.y - base) % 2 > 1), rgb("3c8c98"))


def tide_ships(s: Scene) -> None:
    for i, (x, base, k) in enumerate(((118, 88, 0.9), (228, 86, 0.6), (372, 87, 0.72), (506, 89, 1.0), (612, 86, 0.6))):
        sails(s, x, base, k, i)


def tide_sea(s: Scene) -> None:
    """The bay, and the gate that stands in it."""
    top = 82.0
    down = s.y - top
    sea = down >= 0
    step = np.floor(down / 1.5) * 1.5
    deep = ((0, (150, 216, 208)), (4, (88, 184, 190)), (14, (46, 146, 170)), (30, (26, 108, 146)))
    tone = np.dstack([np.interp(step, [d[0] for d in deep], [d[1][c] for d in deep]) for c in range(3)])
    s.put(sea, [(88, 184, 190)])
    s.rgb[sea] = tone.round()[sea]
    bands = noise(s.x * 0.5 + 40 * np.floor(s.y / 1.5), 12, 31)
    s.put(sea & (np.abs(s.x - MID) < 20 - 7 * down / 30) & (bands > 0.4), [(252, 250, 222)])
    s.put(sea & (bands > 0.8) & (down > 2), [(160, 224, 214)])
    s.put(sea & (down < 1), [(232, 246, 226)])
    red = rgb("7c2838", "a83c3c", "cc5c48", "f4a078")
    for x, size, lean in ((320, 46, 0.0), (96, 36, 0.05), (556, 40, -0.05)):
        torii(s, x, 98, size, red, lean)
        s.put((np.abs(s.dx(x)) < size * 0.42) & (s.y > 98) & (s.y < 106) & (s.y % 2.5 > 1.3), rgb("7c4c60"))


def tide_wave(s: Scene) -> None:
    """Waves as on a print: a dark back, foam like claws."""
    water = rgb("0e3a5c", "155078", "1f6c94", "3a90ac")
    foam = rgb("bfe4e0", "ecf8f0", "ffffff")
    for cx, high, way in ((258, 34, 1), (404, 30, -1), (30, 32, 1), (140, 24, -1), (516, 36, 1), (600, 22, -1)):
        dx = s.dx(cx) * way
        back = 112 - high * np.exp(-((np.clip(-dx, 0, None) / 30) ** 2)) * np.exp(-((np.clip(dx, 0, None) / 9) ** 2))
        m = (s.y >= back) & (np.abs(dx) < 62)
        s.put(m, water, 0.24 + 0.5 * ((s.y - back + 0.35 * dx) % 7 < 2.4) + 0.12 * (s.y < back + 3))
        s.put(m & (s.y < back + 1.4), foam[1:2])
        for k in range(8):  # the crest curls over, its foam in fingers
            a = -2.2 + k * 0.36
            x, y = cx + way * (7 + 9 * math.cos(a)), 112 - high + 8 + 9 * math.sin(a)
            s.put(np.hypot(s.dx(x), s.y - y) < 2.6 - 0.14 * k, foam, 0.4 + 0.3 * (y - s.y))
            s.line([(x, y), (x + way * 3.4, y + 2.6), (x + way * 3.2, y + 5)], 1.1, 0.4, foam[1:])
        for k in range(9):
            s.put(np.hypot(s.dx(cx + way * (12 + (k * 7) % 17)), s.y - (108 - high + (k * 5) % 13)) < 0.7, foam[2:])
    low = 107 - 2.6 * np.sin(s.x / W * math.tau * 9) - 1.4 * noise(s.x, 20, 6)
    s.put(s.y >= low, water, 0.2 + 0.4 * ((s.y - low) % 4 < 1.4))
    s.put((s.y >= low) & (s.y < low + 1.2), foam[:1])


def tide_nets(s: Scene) -> None:
    """Nets hung up to dry, with their floats."""
    cord, glass = rgb("1c4658", "2c6070"), rgb("1f7c80", "58b8a8", "d4f8e0")
    for x, half, long in ((276, 15, 26), (366, 17, 32), (452, 20, 40), (560, 18, 30), (40, 20, 38), (128, 17, 28),
                          (206, 18, 36)):  # fmt: skip
        d = s.dx(x) / half
        foot = long * (0.55 + 0.45 * np.clip(1 - d**2, 0, 1)) + 1.5 * np.sin(s.x * 0.8)
        m = (np.abs(d) < 1) & (s.y < foot)
        s.put(m & ((((s.x + s.y) % 5) < 0.8) | (((s.x - s.y) % 5) < 0.8) | (s.y > foot - 1.1)), cord, 0.6)
        for k in (-0.8, 0, 0.8):
            gx, gy = x + k * half, long * (0.55 + 0.45 * (1 - k * k)) + 2
            r = np.hypot(s.dx(gx), s.y - gy)
            s.put(r < 2.9, glass, 0.5 - 0.15 * (s.dx(gx) + s.y - gy))


# --- the desert ------------------------------------------------------------------------------
def king_sky(s: Scene) -> None:
    air.gradient(s, ((0, (56, 146, 204)), (34, (122, 192, 216)), (62, (226, 224, 190)), (84, (255, 226, 160)),
                     (112, (255, 214, 148))))  # fmt: skip
    for r, color, k in ((74, (255, 236, 176), 0.3), (58, (255, 240, 190), 0.4), (44, (255, 248, 214), 1.0)):
        d = np.hypot(s.dx(MID), s.y - 40)
        s.veil(d < r, color, k)
    rng = np.random.default_rng(21)
    white = rgb("cfe0dc", "e4ead8", "f4f2dc", "fffbe8")
    for x, foot, wide, high, r in (
        (60, 52, 60, 13, 5),
        (200, 46, 52, 11, 4),
        (452, 50, 64, 14, 5),
        (586, 44, 48, 10, 4),
    ):
        air.cumulus(s, rng, x, foot, wide, high, r, white, 1, 2, foot + 2)


def king_far(s: Scene) -> None:
    """Three pyramids, and the mountain that one day was to be a king."""
    far = rgb("b48c84", "c8a08c", "dcb896", "f0d4a6")
    for cx, top, half in ((250, 36, 46), (396, 24, 60), (446, 52, 32), (70, 40, 44), (560, 32, 52)):
        pyramid(s, cx, top, 96, half, far)
        s.put((np.abs(s.dx(cx)) < 0.12 * half) & (s.y < top + 7) & (s.y > top) &
              (np.abs(s.dx(cx)) < half * (s.y - top) / (96 - top)), rgb("e0a040", "ffe08c"), 0.6)  # fmt: skip
    for cx, top, half, seed in ((166, 30, 26, 9), (494, 46, 18, 13), (20, 50, 22, 4)):
        butte(s, cx, top, 100, half, far, seed)
    # His brother, never finished: a head and shoulders in the rock
    x = 166
    s.put((np.abs(s.dx(x)) < 9) & (s.y > 18) & (s.y < 34), far, 0.45 + 0.03 * s.dx(x))
    for side in (-4, 4):
        s.put(np.hypot(s.dx(x + side) / 1.6, s.y - 25) < 1, far[:1])
    air.haze(s, 60, 104, (255, 224, 166), 0.62)


def king_birds(s: Scene) -> None:
    """Kites that circle over the dead city."""
    for x, y, size, tilt in (
        (286, 22, 7, 0.2),
        (306, 34, 5, -0.2),
        (368, 16, 6, 0.1),
        (120, 28, 6, 0.1),
        (520, 20, 6, 0),
    ):
        for side in (-1, 1):
            tip = (x + side * size, y - 1 + side * tilt * size)
            s.line([(x, y), (x + side * size * 0.5, y - size * 0.34), tip], 1.0, 0.3, rgb("6c4450"))


def king_city(s: Scene) -> None:
    """A city up to its roofs in the sand: pylons, obelisks, a dome, palms."""
    wall = rgb("8c5850", "b07c5c", "d4a472", "f2cc90")
    gold = rgb("c07c34", "ffd87c")
    for x, half, top in ((226, 15, 54), (258, 15, 54), (410, 20, 46), (88, 18, 50), (574, 18, 52)):  # pylons
        t = (s.y - top) / (100 - top)
        m = (np.abs(s.dx(x)) < half * (0.76 + 0.24 * t)) & (s.y > top) & (s.y < 100)
        s.put(m, wall, 0.5 + 0.022 * s.dx(x))
        s.put((np.abs(s.dx(x)) < half * 0.9) & (np.abs(s.y - top) < 2), wall, 0.9)
        s.put(m & (np.abs(s.dx(x)) < 2.4) & (s.y > top + 9) & (s.y < top + 24), wall[:1])
        for k in (-0.5, 0.5):  # banners
            px = x + k * half
            s.put((np.abs(s.dx(px)) < 1.5) & (s.y > top + 4) & (s.y < top + 20), rgb("3460b0", "b4403c")[k > 0 :][:1])
    for x, top in ((204, 30), (286, 40), (436, 26), (116, 32), (544, 36)):  # obelisks
        t = (s.y - top) / (100 - top)
        m = (np.abs(s.dx(x)) < 2.2 + 1.8 * t) & (s.y > top) & (s.y < 100)
        s.put(m, wall, np.where(s.dx(x) > 0.4, 0.9, 0.4))
        s.put(
            (np.abs(s.dx(x)) < (s.y - top + 4) * 0.6) & (s.y > top - 4) & (s.y <= top),
            gold,
            np.where(s.dx(x) > 0, 1, 0),
        )
    d = np.hypot(s.dx(372) / 13, (s.y - 68) / 14)
    s.put((d < 1) & (s.y < 68), rgb("2c6c88", "46a0a8", "90d4c4"), 0.5 + 0.03 * s.dx(372) - 0.02 * (s.y - 60))
    s.put((np.abs(s.dx(372)) < 15) & (s.y >= 66) & (s.y < 100), wall, 0.5 + 0.02 * s.dx(372))
    s.line([(372, 54), (372, 47)], 0.7, 0.4, gold)
    trunk, leaf = rgb("7c4c44"), rgb("3c7c60", "68a868")
    for x, high, lean in (
        (186, 26, -0.2),
        (194, 19, 0.2),
        (424, 24, 0.24),
        (308, 17, 0.1),
        (60, 22, 0.2),
        (604, 24, -0.2),
    ):
        palm(s, x, 84, high, lean, trunk, leaf, 0.9)
    air.haze(s, 66, 100, (252, 214, 150), 0.5)


def king_dunes(s: Scene) -> None:
    sand = rgb("b87c54", "d09a64", "e6b87c", "f6d698", "fff0c4")
    for cx, top, half, sway in ((96, 66, 150, 1.0), (420, 64, 160, -1.0), (262, 72, 130, 1.0), (590, 70, 120, 1.0)):
        dune(s, cx, top, half, sand, sway)
    for i in range(4):  # the caravan
        x = 352 + i * 15
        u = abs(x - 420) / 160
        camel(s, x, 64 + (1 - (1 - u) ** 1.35) * 70 + 1, rgb("7c4844"))
    s.put(s.y >= 104, [sand[2]])


def king_beads(s: Scene) -> None:
    """A curtain of beads, torn: a few strings still hang from the lintel."""
    gold, lapis, coral = rgb("a8702c", "ffdc80"), rgb("284c94", "8cc4f0"), rgb("a83840", "f89c78")
    for base in (0, 214, 428):
        for k, (dx, long) in enumerate(((16, 17), (23, 26), (30, 20), (38, 31), (46, 15), (168, 22), (176, 33),
                                        (184, 19), (192, 27), (199, 14))):  # fmt: skip
            x = (base + dx + 4) % W
            s.line([(x, 0), (x, long)], 0.4, 0.4, rgb("6c4434"))
            for y in range(2, long, 4):
                r = np.hypot(s.dx(x), s.y - y)
                s.put(r < 1.7, (gold, lapis, coral)[(y // 4 + k) % 3], 0.6 - 0.2 * (s.y - y))
            r = np.hypot(s.dx(x), s.y - long - 1)
            s.put(r < 2.5, gold, 0.6 - 0.2 * (s.y - long))


# --- Mars --------------------------------------------------------------------------------------
def lamp_sky(s: Scene) -> None:
    air.gradient(s, ((0, (152, 68, 62)), (36, (196, 104, 76)), (70, (230, 158, 106)), (112, (248, 206, 152))))
    rng = np.random.default_rng(17)
    for _ in range(70):
        x, y = rng.uniform(0, W), 52 * rng.random() ** 1.4
        s.veil(
            (np.abs(s.dx(x)) < 0.5) & (np.abs(s.y - y) < 0.5), (255, 234, 210), rng.uniform(0.3, 0.75) * (1 - y / 70)
        )
    for r, color, k in ((70, (232, 190, 160), 0.22), (52, (226, 204, 190), 0.3), (36, (222, 220, 216), 0.42),
                        (20, (255, 252, 244), 1.0)):  # fmt: skip
        s.veil(np.hypot(s.dx(MID), s.y - 56) < r, color, k)  # the small sun, the dust pale around it
    moon = rgb("c88c78", "e8bc9c", "fbe4c8")
    for x, y, r in ((262, 24, 11), (384, 19, 5), (70, 26, 11), (190, 18, 5), (560, 24, 11)):
        d, lit = np.hypot(s.dx(x), s.y - y), np.hypot(s.dx(x + r * 0.35), s.y - y + r * 0.3)
        s.put(d <= r, moon, np.where(lit < r * 0.86, 0.9, np.where(lit < r * 1.12, 0.5, 0.1)))
        for cx, cy, cr in ((-0.3, 0.1, 0.22), (0.28, -0.3, 0.17), (0.2, 0.42, 0.18)):
            s.put((np.hypot(s.dx(x + cx * r), s.y - y - cy * r) < cr * r) & (d < r - 0.6), moon[:2], 0.3)
    for x, y, length, thick in ((300, 44, 120, 4), (430, 36, 130, 4), (110, 46, 150, 5), (560, 50, 120, 4)):
        air.wisp(s, x, y, length, thick, (255, 226, 190), 0.3, x + y)


def lamp_far(s: Scene) -> None:
    """The great volcano, and the rims of old craters."""
    tones = rgb("b06a5c", "bf7a66", "d08e74", "e4aa88")
    for cx, half, peak in ((236, 150, 40), (540, 170, 46)):
        d = s.dx(cx)
        u = np.abs(d) / half
        top = np.where(u < 0.13, peak + 2 + 1.2 * np.cos(d / 3), peak + 46 * np.clip((u - 0.13) / 0.87, 0, 1) ** 0.66)
        m = (s.y >= top + 1.4 * noise(s.x, 9, 4)) & (u < 1)
        folds = noise(s.x - d * (s.y - peak) / 120, 7, 8)
        s.put(m, tones, 0.44 + 0.22 * np.sign(d) * np.minimum(u * 5, 1) + 0.34 * (folds - 0.5))
        s.put(m & (s.y < top + 1.6), tones[-1:])
    for cx, half, high, seed in ((420, 34, 17, 5), (384, 22, 11, 7), (40, 36, 15, 9)):
        butte(s, cx, 88 - high, 94, half, tones, seed, 0.5)
    air.haze(s, 50, 96, (244, 190, 142), 0.6)
    low = 91 - 5 * noise(s.x, 64, 14) - 2 * noise(s.x, 20, 15)
    s.put(s.y >= low, [(206, 138, 108)])
    s.put((s.y >= low) & (s.y < low + 1), [(236, 178, 138)])


def lamp_slabs(s: Scene) -> None:
    """Slabs that hover over the plain. Nobody knows who set them up."""
    dark = rgb("3a1e34", "54304a", "7a4c62", "b47c80")
    for x, top, half, high in ((278, 50, 4.4, 26), (354, 44, 5.4, 32), (378, 60, 3.4, 18), (474, 48, 5, 28),
                               (120, 46, 5.4, 32),
                               (150, 62, 3, 17), (604, 52, 4.6, 26)):  # fmt: skip
        m = (np.abs(s.dx(x)) < half) & (s.y > top + 0.3 * s.dx(x)) & (s.y < top + high + 0.3 * s.dx(x))
        s.put(m, dark, np.where(s.dx(x) > half * 0.5, 0.8, 0.3) - 0.004 * (s.y - top))
        s.put(m & (s.y < top + 1.4 + 0.3 * s.dx(x)), dark[3:])
    air.haze(s, 40, 100, (232, 164, 124), 0.3)


def lamp_dust(s: Scene) -> None:
    """Dust devils that wander over the plain."""
    for x, top, lean in ((296, 52, 0.14), (420, 64, -0.1), (90, 58, 0.1), (520, 54, 0.14)):
        t = np.clip((98 - s.y) / (98 - top), 0, 1)
        d = s.dx(x) - lean * (98 - s.y) - 2.4 * np.sin(s.y * 0.17 + x)
        wide = 1.6 + 6 * t**1.5
        m = (np.abs(d) < wide) & (s.y > top + 2 * noise(s.x, 3, 3)) & (s.y < 98)
        s.put(m & (np.mod(s.y * 0.9 + d * 0.7, 5) < 2.6), rgb("d89c7c", "ecb890"), 0.5 + 0.1 * d)


def lamp_docks(s: Scene) -> None:
    """A harbour: quays, a crane, rings to moor to, and not a drop of water."""
    stone = rgb("5c2c34", "7c4040", "a05c4c", "c8845e", "ecb47c")
    brass = rgb("7c4430", "c88c48", "ffdc90")
    ground = 99 - 3 * noise(s.x, 70, 3)
    for x0, x1, top in ((196, 292, 84), (346, 452, 81), (20, 130, 83), (512, 610, 85)):  # quays
        m = (s.x > x0) & (s.x < x1) & (s.y > top) & (s.y < 104)
        s.put(m, stone, 0.52 - 0.012 * (s.y - top) + 0.1 * (noise(np.floor(s.x / 9), 1, 5) - 0.5))
        s.put(m & (((s.x - x0) % 9 < 0.6) | ((s.y - top) % 6 < 0.6)), stone[:1])
        s.put((s.x > x0 - 2) & (s.x < x1 + 2) & (np.abs(s.y - top) < 1.5), stone[3:], 0.6)
        for k in range(3):  # posts to moor to
            px = x0 + 14 + k * (x1 - x0 - 28) / 2
            s.put((np.abs(s.dx(px)) < 2.1) & (s.y > top - 8) & (s.y < top), stone, 0.5 + 0.12 * s.dx(px))
            s.put(np.hypot(s.dx(px) / 3, (s.y - top + 8) / 1.7) < 1, brass, 0.5 + 0.1 * s.dx(px))
    for x, top, way in ((224, 42, 1), (430, 38, -1), (64, 44, 1), (578, 42, -1)):  # cranes that wait
        t = (s.y - top) / (84 - top)
        d = s.dx(x)
        legs = np.abs(np.abs(d) - 2 - 5 * t) < 1.0
        s.put(legs & (t > 0) & (t < 1), stone, 0.3 + 0.3 * (d > 0))
        cross = np.abs(np.mod(s.y * 1.0 + d * way, 9) - 4) < 0.6
        s.put(cross & (np.abs(d) < 2 + 5 * t) & (t > 0) & (t < 1), stone[:2], 0.4)
        s.line([(x - way * 14, top + 4), (x, top), (x + way * 34, top - 5)], 1.6, 0.8, stone)
        s.line([(x, top - 8), (x + way * 33, top - 5)], 0.5, 0.5, stone[1:])
        s.line([(x + way * 31, top - 5), (x + way * 31, top + 13)], 0.45, 0.45, stone[1:])
        r = np.hypot(s.dx(x + way * 31), s.y - top - 15)
        s.put(np.abs(r - 2.2) < 0.8, brass, 0.6)
    s.put(s.y >= ground, stone, 0.44 - 0.02 * (s.y - ground))
    s.put((s.y >= ground) & (s.y < ground + 1), stone[3:4])


def lamp_near(s: Scene) -> None:
    tones = rgb("5a2430", "743436", "964c40", "bc6c50", "e4986a")
    top = 102 - 7 * noise(s.x, 91, 21) - 2 * noise(s.x, 30, 22)
    for cx, peak, half in (
        (206, 46, 13),
        (226, 74, 10),
        (442, 52, 14),
        (420, 80, 8),
        (24, 50, 13),
        (620, 66, 10),
    ):  # needles
        t = np.clip((s.y - peak) / (106 - peak), 0, 1)
        d = s.dx(cx) + 2 * np.sin(t * 3 + cx) - 2 * math.sin(cx)
        ledge = np.floor(t * 6 + 0.6 * noise(s.x, 12, cx)) / 6
        edge = half * (0.14 + 0.5 * ledge + 0.25 * t + 1.5 * np.clip(t - 0.66, 0, 1) ** 1.3)
        m = (np.abs(d) < edge) & (s.y >= peak + np.abs(d) * 1.4)
        s.put(m, tones, 0.44 + 0.34 * d / np.maximum(edge, 1) + 0.3 * (noise(s.x + 0.1 * s.y, 4, cx + 1, False) - 0.5))
        s.put(m & (np.mod(t * 6, 1) < 0.06) & (t < 0.7), tones[:1])
    s.put(s.y >= top, tones[1:2])
    s.put((s.y >= top) & (s.y < top + 1.4), tones[4:])
    for cx, r in ((290, 16), (372, 20), (110, 22), (520, 20)):  # craters
        y = 103
        d = np.hypot(s.dx(cx) / r, (s.y - y) / (r * 0.26))
        s.put((d < 1.2) & (s.y > top), tones, np.where(s.y < y, 0.5, 0.8))
        s.put((d < 1) & (s.y > top), tones[:1])


def lamp_prisms(s: Scene) -> None:
    """Drops of glass on threads of brass: they ring when the lamp turns."""
    cord, glass = rgb("7c4c34"), rgb("5c5c88", "90b0c8", "d4f0f0", "ffffff")
    for base in (0, 214, 428):
        for dx, long in ((10, 13), (19, 21), (28, 16), (37, 25), (178, 24), (187, 15), (196, 20), (205, 12)):
            x = (base + dx) % W
            s.line([(x, 0), (x, long)], 0.4, 0.4, cord)
            d = np.abs(s.dx(x)) / 2.4 + np.abs(s.y - long - 3) / 4.6
            s.put(d < 1, glass, 0.5 + 0.2 * s.dx(x) - 0.07 * (s.y - long - 3))
            s.put(np.hypot(s.dx(x), s.y - long * 0.5) < 1.2, glass, 0.6)


# --- the jungle -----------------------------------------------------------------------
def serpent_sky(s: Scene) -> None:
    air.gradient(s, ((0, (72, 172, 164)), (34, (136, 208, 176)), (70, (232, 238, 190)), (112, (255, 240, 196))), 3)
    for size, color in ((46, (206, 232, 186)), (38, (240, 244, 204)), (29, (255, 255, 234))):
        s.put(np.hypot(s.x - 344, s.y - 40) < size, [color])
    sunbeams(s, 344, 40, 29)
    for x, y, length, thick in (
        (250, 20, 120, 4),
        (400, 62, 130, 4),
        (300, 74, 110, 3),
        (90, 24, 150, 5),
        (560, 50, 140, 4),
    ):
        air.wisp(s, x, y, length, thick, (255, 255, 238), 0.36, x + y)


def serpent_far(s: Scene) -> None:
    """A mountain with a level top, water that falls from it, and the temple at its foot."""
    stone = rgb("6eae9c", "86c0a2", "a2d0aa", "c4e2b8")
    green = rgb("4f9a7e", "68ae84", "88c490", "b0daa2")
    for cx, top, half, seed in (
        (286, 30, 27, 3),
        (388, 44, 20, 5),
        (420, 58, 24, 7),
        (120, 34, 40, 9),
        (560, 40, 46, 11),
    ):
        d = s.dx(cx)
        lip = top + 3 * noise(s.x, 22, seed, False)
        side = half + 3 * np.floor((s.y - top) / 9) * 0.5 + 4 * (noise(s.y * 4, 60, seed + 2) - 0.5)
        m = (np.abs(d) < side) & (s.y >= lip)
        s.put(m, stone, 0.5 + 0.28 * d / side + 0.6 * (noise(s.x + 0.1 * s.y, 5, seed + 3, False) - 0.5))
        s.put(m & (s.y < lip + 3 + 4 * noise(s.x, 7, seed + 4)), green, 0.4 + 0.6 * noise(s.x, 5, seed + 5))
    white = rgb("cdeadc", "e8f8ea", "ffffff")
    for x, top, wide in ((276, 33, 3.4), (297, 34, 1.6), (392, 48, 1.8), (106, 37, 3), (574, 43, 3.6)):
        fall(s, x, top, 92, wide, white, (244, 248, 216))
    air.haze(s, 40, 100, (226, 240, 196), 0.5, s.on)
    step_temple(s, 342, 48, 97, 31, rgb("3f8474", "559a80", "78b48e", "b4d8a4"), rgb("3c8468", "569c72", "80bc84"), 4)
    canopy(s, 92, 8, rgb("4b9678", "60aa82", "82c092", "b4dca6"), 21, 5)
    air.haze(s, 84, 112, (214, 234, 180), 0.5, s.on)


def serpent_trees(s: Scene) -> None:
    """Trees as high as the temple, and bridges of lianas between them."""
    bark = rgb("2c5c54", "3e7464", "5a8e74", "88b48c")
    green = rgb("1f6350", "2f7c5a", "4c9a64", "7cbc74", "b8dc88")
    for base in (0, 320):
        one = trunk(s, base + 262, 112, 0, 7, bark, 3 + base, 5)
        two = trunk(s, base + 410, 112, 0, 6, bark, 8 + base, -6)
        for middle, y0, x1, y1 in ((one, 46, base + 292, 30), (two, 52, base + 384, 36), (one, 66, base + 244, 52)):
            x0 = float(middle(np.array(y0)))
            s.line([(x0, y0), ((x0 + x1) / 2, (y0 + y1) / 2 + 3), (x1, y1)], 1.7, 0.7, bark, 0.45)
        for cx, cy, wide, seed in (
            (294, 24, 24, 31),
            (382, 31, 24, 32),
            (262, 6, 46, 33),
            (414, 6, 42, 34),
            (240, 48, 20, 35),
        ):
            crown(s, base + cx, cy, wide, green, seed + base)
        for x, y, length, seed in (
            (284, 29, 24, 1),
            (301, 30, 14, 2),
            (374, 36, 26, 3),
            (392, 35, 13, 4),
            (246, 50, 20, 5),
        ):
            tassel(s, base + x, y, length, green[:3], seed + base)
        liana(s, base + 300, 28, base + 376, 34, 9, green[:3], 6 + base)
    canopy(s, 97, 9, green[:4], 43, 6)
    air.haze(s, 84, 112, (170, 214, 150), 0.3, s.on)


def serpent_birds(s: Scene) -> None:
    """Parrots, two and two."""
    for x, y, size, body, wing in ((150, 52, 1.0, "d8342c", "2c6cc0"), (164, 58, 0.9, "d8342c", "2c6cc0"),
                                   (330, 62, 1.0, "f0b430", "2478b4"), (345, 56, 0.9, "f0b430", "2478b4"),
                                   (500, 46, 1.0, "d8342c", "2c6cc0"), (516, 52, 0.9, "d8342c", "2c6cc0")):  # fmt: skip
        red, blue = rgb(body), rgb(wing, "f4d450")
        s.line([(x + 9 * size, y + 2.4 * size), (x + 1, y), (x - 3 * size, y - 1)], 0.5, 1.5 * size, red)
        s.line([(x - 3.2 * size, y - 1.2), (x - 5 * size, y - 0.6)], 1.3 * size, 0.5, rgb("fff0d8"))
        for lift in (-1, 1) if int(x) % 2 else (-1,):
            s.line(
                [(x - 1, y), (x + 2 * size, y + lift * 4 * size), (x + 6 * size, y + lift * 6.4 * size)],
                1.6 * size,
                0.5,
                blue,
            )
            s.line([(x, y), (x + 2 * size, y + lift * 3 * size)], 1.1 * size, 0.6, blue[1:])


def serpent_near(s: Scene) -> None:
    """The leaves right behind the wall."""
    green = rgb("0e443e", "175c48", "257a52", "44a05c", "84c86c")
    canopy(s, 103, 7, green[:3], 61, 8)
    for base in (0, 320):
        for x, size in ((276, 25), (400, 27), (232, 22)):
            for a in (-1.2, 1.15, -0.66, 0.7, -0.15, 0.28):
                blade(s, base + x, 108, a, size * (0.9 + 0.1 * math.sin(a * 9 + x)), size * 0.13, green, 0.8, True)
        tree_fern(s, base + 312, 112, 17, 0.12, green[:2], green, 0.6)
        tree_fern(s, base + 366, 112, 14, -0.14, green[:2], green, 0.55)
        for x, y in ((290, 92), (296, 95), (385, 93), (379, 96), (338, 99)):
            for turn in range(5):
                a = turn * math.tau / 5
                s.put(np.hypot(s.dx(base + x + math.cos(a) * 1.7), s.y - y - math.sin(a) * 1.5) < 1.3,
                      rgb("c05c9c", "f8b0d0"), 0.9 if turn > 2 else 0.2)  # fmt: skip
            s.put(np.hypot(s.dx(base + x), s.y - y) < 0.8, rgb("fff0a8"))


def serpent_lianas(s: Scene) -> None:
    """They hang from the roof into the window."""
    green = rgb("0e3c36", "1c5c44", "348050", "68b060")
    for base in (0, 320):
        for x, length, seed in ((268, 40, 1), (277, 24, 2), (291, 15, 3), (348, 12, 4), (371, 21, 5), (388, 34, 6),
                                (398, 20, 7), (226, 30, 8)):  # fmt: skip
            tassel(s, base + x, 0, length, green, seed)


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
    "tide_hall": {
        "sky": tide_sky,
        "far": tide_far,
        "gulls": tide_gulls,
        "ships": tide_ships,
        "sea": tide_sea,
        "wave": tide_wave,
        "nets": tide_nets,
    },
    "king_hall": {
        "sky": king_sky,
        "far": king_far,
        "birds": king_birds,
        "city": king_city,
        "dunes": king_dunes,
        "beads": king_beads,
    },
    "serpent_hall": {
        "sky": serpent_sky,
        "far": serpent_far,
        "trees": serpent_trees,
        "birds": serpent_birds,
        "near": serpent_near,
        "lianas": serpent_lianas,
    },
    "lamp_hall": {
        "sky": lamp_sky,
        "far": lamp_far,
        "slabs": lamp_slabs,
        "dust": lamp_dust,
        "docks": lamp_docks,
        "near": lamp_near,
        "prisms": lamp_prisms,
    },
}


# Views that change their light in the fight: a second picture of every strip, `view_<name>_red`
RED = {
    "shadow_hall": rgb("14040f", "3a0c24", "7a1a30", "b42e36", "ee6844", "ffb47c", "ffdca8"),
    "stone_hall": rgb("16041e", "4a0c3c", "8c1c54", "d03a6c", "ff7488", "ffb8a8", "fff0dc"),
    "fire_hall": rgb("060a24", "101c54", "1c3c9c", "2c78dc", "58b8ff", "b0e8ff", "f4feff"),  # the hottest fire is blue
    "tide_hall": rgb("1a0618", "4a1028", "8c1e30", "c8402c", "f47a3c", "ffbc6c", "fff0c0"),
    "serpent_hall": rgb("1c0828", "481450", "8c2468", "d0466c", "fc8460", "ffc880", "fff2cc"),  # the sun goes down
    "lamp_hall": rgb("080820", "18184c", "2c3484", "3c68bc", "64acdc", "a8e4f0", "f4ffff"),  # dusk on Mars is blue
    "king_hall": rgb("200618", "54102a", "981f2c", "d84a2c", "ff8a40", "ffc874", "fff2c8"),
}


def clean(img: Image.Image, low: bool) -> Image.Image:
    """Without HD graphics a picture has no alpha, and black is what does not show."""
    if low:
        img.paste((0, 0, 0, 0), mask=img.getchannel("A").point(lambda a: 255 * (a == 0)))
    return img


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("halls", nargs="*", help="only these halls (default: all)")
    ap.add_argument("--preview", help="write the strips of each view over each other")
    args = ap.parse_args()
    sheets = []
    for hall in args.halls or VIEWS:
        strips = VIEWS[hall]
        sheet = Image.new("RGBA", (W * 2, HIGH_PX * 2))
        for name, draw in strips.items():
            for root, k in ((LOW, 1), (HIGH, 2)):
                s = Scene(HIGH_PX, k)
                draw(s)
                path = os.path.join(root, "entities", "boss", hall, f"view_{name}.png")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                clean(s.image(), k == 1).save(path, optimize=True)
                if hall in RED:
                    red = turned(s.image(), RED[hall])
                    clean(red, k == 1).save(path.replace(".png", "_red.png"), optimize=True)
            sheet.alpha_composite(s.image())
        sheets.append(sheet)
    if args.preview:
        out = Image.new("RGB", (W * 2, HIGH_PX * 2 * len(sheets)))
        for i, sheet in enumerate(sheets):
            out.paste(sheet, (0, i * HIGH_PX * 2))
        out.save(args.preview)


if __name__ == "__main__":
    main()
