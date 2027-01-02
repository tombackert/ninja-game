"""The pictures of the story (scripts/states/story.py): what happened before the
first level, and how the Gatekeeper's level ends.

    opening/0  the Wind Clan's shrine by night, the Dragon Scroll's dragon over it
    opening/1  the Red Clan burns the shrine and takes the scroll
    opening/2  the youngest ninja, alone at the broken gate, at dawn
    opening/3  across the islands on their trail
    gate_open/0  the Gatekeeper bows, the way down lies open
    gate_open/1  the stairs into the dark, a gate at their foot

The ways into the later worlds are in tools/gen_road_art.py. Each picture is two
layers that move at different speeds: back (BACK_W wide) and front (FRONT_W, with
a clear background), drawn at two densities (tools/art_canvas.py).

Usage:
    python tools/gen_story_art.py [--preview PATH]
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from dataclasses import dataclass, replace
from typing import Callable, Optional

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools import art_air as air  # noqa: E402
from tools import gen_sky_art as sky_art  # noqa: E402
from tools.art_canvas import HIGH, Canvas, mix, noise, rgb, save  # noqa: E402
from tools.gen_boss_art import FIRE, flame, oni, poses  # noqa: E402
from tools.gen_shrine_art import torii  # noqa: E402
from tools.gen_skins import SILK  # noqa: E402

BACK_W, FRONT_W, H = 680, 720, 360

MOONLIT = replace(
    sky_art.DUSK,
    name="moonlit",
    mountain=((26, 40, 92), (34, 52, 108), (46, 68, 128)),
    snow=((96, 126, 188), (140, 172, 220), (190, 216, 244)),
    mist=((40, 62, 120), (62, 92, 152), (104, 142, 196)),
    far=((26, 34, 84), (34, 46, 100), (52, 78, 126), (22, 28, 74)),
    near=((12, 16, 46), (20, 26, 64), (40, 66, 96), (10, 12, 38)),
    bloom=((120, 104, 168), (156, 120, 178)),
    sea=((28, 44, 100), (38, 58, 118), (70, 100, 160), (18, 28, 74), (26, 40, 92), (52, 80, 140)),
    haze=((78, 108, 168), (26, 40, 92)),
    side=1,
)
BURNING = replace(
    sky_art.DUSK,
    name="burning",
    mountain=((52, 14, 38), (66, 18, 42), (84, 26, 46)),
    snow=((120, 44, 50), (156, 62, 54), (196, 92, 60)),
    mist=((96, 26, 42), (132, 40, 44), (190, 72, 48)),
    far=((44, 12, 36), (54, 16, 40), (86, 28, 44), (40, 10, 34)),
    near=((20, 8, 26), (30, 12, 32), (60, 24, 40), (16, 6, 22)),
    bloom=((130, 40, 50), (110, 32, 48)),
    sea=((70, 18, 40), (92, 26, 42), (150, 52, 46), (42, 10, 34), (58, 16, 38), (104, 34, 44)),
    haze=((150, 56, 50), (62, 18, 40)),
)
DAWN = replace(
    sky_art.DUSK,
    name="dawn",
    mountain=((150, 150, 190), (168, 166, 200), (188, 182, 208)),
    snow=((214, 206, 222), (236, 224, 230), (250, 240, 238)),
    mist=((206, 190, 208), (228, 206, 212), (246, 226, 220)),
    far=((132, 128, 172), (148, 142, 182), (170, 166, 192), (120, 116, 164)),
    near=((70, 62, 104), (86, 76, 118), (118, 112, 140), (62, 54, 96)),
    bloom=((230, 178, 200), (232, 150, 184)),
    sea=((214, 196, 212), (232, 212, 218), (252, 238, 232), (196, 176, 202), (214, 192, 210), (240, 220, 222)),
    haze=((250, 226, 218), (222, 200, 214)),
    side=1,
)
NINJA = rgb("0c0c1c", "181a30", "262a4a", "3a4270", "5a68a0")
SCARF = rgb("6c1024", "a81c30", "dc3440", "ff6656")
CLOTH = rgb("6c7090", "a0a8c4", "d0d8e8", "f0f4fa")
PALE = rgb("a06a54", "d09a78", "f2caa0")
STEEL = rgb("5a6284", "9aa4c0", "e0e8f2", "ffffff")
RED_CLAN = rgb("14060e", "2c0a18", "4e1022", "801a2c", "c03038")
GOLD = rgb("8a4c1c", "c88428", "f4c048", "ffe48a", "fffadc")
ROCK = rgb("0a0a1c", "14162e", "202444", "303660", "465084")


def heaven(cv: Canvas, stops, bands: int = 90) -> None:
    air.gradient(cv, stops, H / bands)
    cv.alpha[:] = 255


def orb(cv: Canvas, x: float, y: float, r: float, color, halo) -> None:
    """Sun or moon, a ring of light around it and its glow in the air."""
    air.glow(cv, x, y, r * 3.4, halo, 0.5, 1.6)
    air.glow(cv, x, y, r * 1.5, halo, 0.4, 1.0, 5)
    cv.flat(np.hypot(cv.x - x, cv.y - y) <= r, color)


def stars(cv: Canvas, below: float, seed: int = 4) -> None:
    n = noise(np.floor(cv.x / 2), np.floor(cv.y / 2), seed)
    on = (n > 0.9955) & (cv.y < below)
    cv.flat(on & (cv.x % 2 < 1) & (cv.y % 2 < 1), (232, 238, 255))
    big = (noise(np.floor(cv.x / 9), np.floor(cv.y / 9), seed + 1) > 0.985) & (cv.y < below - 40)
    cv.flat(
        big
        & ((np.abs(cv.x % 9 - 4.5) < 0.5) | (np.abs(cv.y % 9 - 4.5) < 0.5))
        & (np.abs(cv.x % 9 - 4.5) + np.abs(cv.y % 9 - 4.5) < 2.4),
        (255, 255, 255),
    )


def sea(cv: Canvas, sky, y: float) -> None:
    """The sea of clouds of gen_sky_art, its top a little under row `y`."""
    for strip, down in ((sky_art.strip_sea, 14), (sky_art.strip_front, 92)):
        part = Canvas(cv.w, 200, cv.scale)
        strip(part, sky)
        paste(cv, part, 0, y + down)


def paste(cv: Canvas, part: Canvas, x: float, y: float, flip: bool = False) -> None:
    """Lay the picture `part` (of the same or a finer grid) over `cv`, its top left at (x, y)."""
    px, py = round(x * cv.scale), round(y * cv.scale)
    color, alpha = part.rgb, part.alpha
    if flip:
        color, alpha = color[:, ::-1], alpha[:, ::-1]
    h, w = alpha.shape
    x0, y0, x1, y1 = max(0, px), max(0, py), min(cv.alpha.shape[1], px + w), min(cv.alpha.shape[0], py + h)
    if x0 >= x1 or y0 >= y1:
        return
    a = alpha[y0 - py : y1 - py, x0 - px : x1 - px] > 0
    cv.rgb[y0:y1, x0:x1][a] = color[y0 - py : y1 - py, x0 - px : x1 - px][a]
    cv.alpha[y0:y1, x0:x1][a] = 255


def ground(cv: Canvas, height, ramp, seed: int = 1, grass=None) -> None:
    """Rock up to `height` (a function of x), facets in it, `grass` on its edge."""
    top = height(cv.x)
    m = cv.y >= top
    facets = noise(np.floor((cv.x + cv.y * 0.7) / 17), np.floor((cv.y - cv.x * 0.25) / 13), seed)
    deep = np.clip((cv.y - top) / 70, 0, 1)
    cv.put(m, ramp, 0.62 * (1 - deep) * (0.55 + 0.75 * facets) + 0.02)
    cv.put(m & (cv.y < top + 1.6), ramp, 0.95)
    if grass is not None:
        blade = 2.5 + 5 * noise(cv.x * 0.9, cv.x * 0, seed + 5) * (noise(cv.x / 14, cv.x * 0, seed + 6) > 0.35)
        cv.put((cv.y >= top - blade) & (cv.y < top + 2), grass, 0.35 + 0.5 * noise(cv.x * 0.9, cv.x * 0, seed + 7))


# Joints of the ninja, px from the feet: hip, neck, head, the far and the near leg
# (knee, foot), the near and the far arm (elbow, hand), the sword; how the headband flies
NINJA_POSES = {
    "stand": {
        "hip": (0, -13), "neck": (0.4, -22), "head": (0.8, -26),
        "far": ((2, -7), (3, 0)), "near": ((-1.6, -7), (-2.6, 0)),
        "arm": ((-3.4, -17), (-2.2, -12)), "arm2": ((4, -17.6), (4.4, -12.6)),
        "blade": ((-5, -26), (5, -12)), "wind": 0.9,
    },
    "kneel": {
        "hip": (-1, -7), "neck": (1.4, -15.6), "head": (3, -19),
        "far": ((4.4, -6.4), (4, 0)), "near": ((0.4, -0.8), (-6, -0.8)),
        "arm": ((3.6, -10.6), (6, -4.6)), "arm2": ((4.6, -11), (7.4, -6)),
        "blade": ((-4.6, -19), (4, -6.6)), "wind": 0.75,
    },
    "leap": {
        "hip": (0, -14), "neck": (4, -21.6), "head": (6.4, -25),
        "far": ((6.4, -13), (11.6, -9.4)), "near": ((-5, -10.6), (-11.6, -8.6)),
        "arm": ((0, -16.6), (-5.4, -17.6)), "arm2": ((8.6, -17.6), (13, -20)),
        "blade": ((-1.6, -26), (6.4, -13)), "wind": 1.15,
    },
    "walk": {
        "hip": (0, -12.8), "neck": (1.4, -21.8), "head": (2.2, -25.8),
        "far": ((3.8, -7.4), (6, -0.6)), "near": ((-0.8, -6.8), (-6, -0.9)),
        "arm": ((-2.2, -17), (-3.6, -12.2)), "arm2": ((4.6, -17.2), (7.4, -13.6)),
        "blade": ((-4, -26), (6, -12)), "wind": 0.95,
    },
    "sit": {
        "hip": (0, -3), "neck": (1.2, -12), "head": (2.2, -16),
        "far": ((7, -8.4), (10.4, -0.4)), "near": ((5.4, -7.6), (8, -0.4)),
        "arm": ((1.6, -7), (6.2, -7.4)), "arm2": ((3.6, -7.6), (8, -8.6)),
        "blade": ((-4.6, -15.6), (3.4, -2)), "wind": 0.7,
    },
}  # fmt: skip


@dataclass(frozen=True)
class Look:
    """What somebody who moves like the ninja wears; None: they have none."""

    suit: list
    wrap: list  # forearms and shins
    hand: list
    sash: list
    head: Callable  # (cv, x, y, s, f): the head's middle, the size, 1 or -1 for right or left
    scarf: Optional[list] = None
    collar: Optional[list] = None
    arms: Optional[list] = None  # of another color than the suit
    legs: Optional[list] = None
    sword: bool = False
    back: Optional[Callable] = None  # (cv, at, s, f, pose): behind the figure, `at` places its px
    front: Optional[Callable] = None  # over the figure, under its near arm


def ninja(cv: Canvas, x: float, y: float, s: float, pose: str, flip: bool = False, look: Optional[Look] = None) -> None:
    """The ninja, feet at (x, y), about 30 px * `s` tall, in one of `NINJA_POSES`;
    with a `look` somebody else."""
    look = look or WIND_CLAN
    f = -1 if flip else 1

    def at(dx: float, dy: float):
        return x + dx * f * s, y + dy * s

    p = NINJA_POSES[pose]
    legs, arms = look.legs or look.suit, look.arms or look.suit
    if look.back:
        look.back(cv, at, s, f, p)
    cv.limb((at(*p["hip"]), at(*p["far"][0]), at(*p["far"][1])), (2.2 * s, 1.8 * s, 1.1 * s), legs[:4], 0.4, -0.12)
    cv.limb((at(*p["neck"]), at(*p["arm2"][0]), at(*p["arm2"][1])), (1.7 * s, 1.4 * s, 1.0 * s), arms[:4], 0.4, -0.12)
    if look.sword:
        hilt, tip = at(*p["blade"][0]), at(*p["blade"][1])
        cv.limb((hilt, tip), (0.55 * s, 0.75 * s), look.suit, 0.5, 0.05)
        guard = (hilt[0] + (tip[0] - hilt[0]) * 0.26, hilt[1] + (tip[1] - hilt[1]) * 0.26)
        cv.ball(*guard, 1.3 * s, 1.3 * s, GOLD, 0.4)
    hx, hy = at(*p["head"])
    for k, drop in enumerate((0.0, 1.5) if look.scarf else ()):  # the headband's long ends
        pts = []
        for i in range(10):
            t = i / 9
            wave = math.sin(t * 5.4 + k * 0.9) * 2.2 * t
            fall = (1 - abs(p["wind"])) * 9 * t
            pts.append((hx - (3 + p["wind"] * (17 - 4 * k) * t) * s * f, hy + (-1.5 + drop * t + wave + fall) * s))
        cv.limb(
            pts, [(1.0 + 0.5 * math.sin(i / 9 * math.pi)) * s * (1 - 0.5 * i / 9) for i in range(10)], look.scarf, 0.35
        )
    cv.limb((at(*p["neck"]), at(*p["hip"])), (3.0 * s, 2.7 * s), look.suit, 0.5)
    if look.collar:
        collar = at(p["neck"][0] + 1.4, p["neck"][1] + 1.2)
        cv.limb((at(p["neck"][0] - 0.6, p["neck"][1] - 1), collar), (1.3 * s, 0.5 * s), look.collar, 0.4)
    sash = at(p["hip"][0], p["hip"][1] - 1.4)
    cv.put(
        cv.box(sash[0] - 2.8 * s, sash[1], 5.6 * s, 1.5 * s) & (cv.alpha > 0),
        look.sash,
        0.5 + 0.1 * (cv.x - sash[0]) / s,
    )
    cv.limb((at(*p["hip"]), at(*p["near"][0]), at(*p["near"][1])), (2.4 * s, 2.0 * s, 1.2 * s), legs, 0.5)
    for (kx, ky), (ax, ay), lit in ((*p["far"], -0.25), (*p["near"], 0.1)):  # bound shins
        shin = (at(kx + (ax - kx) * 0.4, ky + (ay - ky) * 0.4), at(kx + (ax - kx) * 0.86, ky + (ay - ky) * 0.86))
        cv.limb(shin, (1.7 * s, 1.35 * s), look.wrap, 0.4, lit)
    if look.front:
        look.front(cv, at, s, f, p)
    cv.limb((at(*p["neck"]), at(*p["arm"][0]), at(*p["arm"][1])), (1.9 * s, 1.5 * s, 1.1 * s), arms, 0.5)
    (ex, ey), (wx, wy) = p["arm"]
    cv.limb((at(ex + (wx - ex) * 0.4, ey + (wy - ey) * 0.4), at(wx, wy)), (1.45 * s, 1.25 * s), look.wrap, 0.4)
    cv.ball(*at(wx + (wx - ex) * 0.2, wy + (wy - ey) * 0.2), 1.05 * s, 1.05 * s, look.hand, 0.5)
    look.head(cv, hx, hy, s, f)


def ninja_head(cv: Canvas, x: float, y: float, s: float, f: int) -> None:
    """White hood and mask, the red headband, a strip of face between them."""
    cv.ball(x, y, 3.7 * s, 3.9 * s, CLOTH, 0.6)
    head = cv.disc(x, y, 3.7 * s, 3.9 * s)
    ahead = (cv.x - x) * f / s  # from the head's middle to its front
    cv.put(head & (ahead > -1.3) & (np.abs(cv.y - y - 0.35 * s) < 0.95 * s), PALE, 0.75 - 0.12 * (cv.y < y - 0.1 * s))
    for eye in (0.5, 2.7):
        cv.flat(cv.box(x + eye * s * f - 0.45 * s, y - 0.35 * s, 0.9 * s, 1.25 * s), (24, 18, 40))
    cv.put(head & (np.abs(cv.y - y + 1.45 * s) < 0.85 * s), SCARF, 0.7 - 0.3 * (cv.y > y - 1.2 * s))
    cv.ball(x - 3.3 * s * f, y - 1.4 * s, 0.95 * s, 0.95 * s, SCARF, 0.4)


WIND_CLAN = Look(NINJA, CLOTH, PALE, CLOTH, ninja_head, scarf=SCARF, collar=CLOTH, sword=True)


def raider(cv: Canvas, x: float, y: float, s: float, stride: float, load: str = "") -> None:
    """A Red Clan runner with a straw hat, going left; `load`: torch, banner or scroll."""

    def at(dx: float, dy: float):
        return x - dx * s, y + dy * s

    a = math.sin(stride) * 6
    cv.limb((at(0, -13), at(a * 0.7, -7), at(a, 0)), (2.3 * s, 1.9 * s, 1.1 * s), RED_CLAN[:3], 0.4)
    cv.limb((at(0, -13), at(-a * 0.4, -7.4), at(-a - 2, -2)), (2.3 * s, 1.9 * s, 1.1 * s), RED_CLAN[:4], 0.4)
    cv.limb((at(3, -21), at(0, -13)), (3.2 * s, 2.7 * s), RED_CLAN[1:], 0.5, -0.05)
    if load == "banner":
        cv.limb((at(-1, -10), at(-3, -46)), (0.6 * s, 0.5 * s), RED_CLAN[1:], 0.4)
        flag = cv.poly([at(-3, -46), at(-17, -44), at(-15.6, -36), at(-17, -28), at(-2.4, -29)])
        cv.put(flag, SCARF, 0.55 + 0.25 * np.sin((cv.x - x) / s * 0.55), 0.4)
        cx, cy = at(-9.4, -37)
        cv.flat(cv.disc(cx, cy, 3.6 * s) & ~cv.disc(cx, cy, 2.4 * s), (255, 232, 214))
        cv.flat(cv.box(cx - 0.6 * s, cy - 2.4 * s, 1.2 * s, 4.8 * s), (255, 232, 214))
    if load == "torch":
        cv.limb((at(4, -19), at(9, -21), at(10, -27)), (1.4 * s, 1.0 * s, 0.7 * s), RED_CLAN[1:], 0.4)
        tx, ty = at(10, -26)
        flame(cv, tx, ty, 2.8 * s, 10 * s, 1, FIRE, 3)
    if load == "scroll":
        cv.limb((at(-4, -24), at(7, -19.5)), (2.5 * s, 2.5 * s), GOLD, 0.6, 0.12)
        for end in ((-4.6, -24.2), (7.6, -19.3)):
            cv.ball(*at(*end), 1.4 * s, 3.0 * s, SCARF, 0.4)
        cv.limb((at(3, -20), at(6, -16), at(5, -20)), (1.6 * s, 1.3 * s, 1.0 * s), RED_CLAN[1:], 0.4)
    hx, hy = at(4.4, -24.6)
    cv.ball(hx, hy, 3.2 * s, 3.2 * s, RED_CLAN[:4], 0.5)
    cv.flat(cv.box(hx - 2.8 * s, hy - 0.5 * s, 1.8 * s, 0.9 * s), (255, 210, 120))
    hat = cv.poly([at(-1.4, -25.6), at(10.4, -25.6), at(4.4, -31)])
    cv.put(hat, RED_CLAN[1:], 0.75 - (cv.y - hy + 6 * s) / (9 * s), 0.6)


def dragon(cv: Canvas, cx: float, cy: float, s: float) -> None:
    """A dragon of golden light, coiled across the sky."""
    n = 220

    def spine(t: float):
        a = t * 2.3 * math.pi + 0.2
        return cx + (176 - 340 * t) * s, cy + (math.sin(a) * 50 * (0.6 + 0.4 * t) - 10 * t) * s

    pts = [spine(i / n) for i in range(n + 1)]
    for i in range(0, n, 1):  # tail to neck
        t = i / n
        (ax, ay), (bx, by) = pts[i], pts[i + 1]
        r = (1.2 + 10.5 * math.sin(min(1.0, t * 1.12) ** 0.75 * math.pi * 0.62)) * s
        near = (np.abs(cv.x - ax) < 18 * s) & (np.abs(cv.y - ay) < 18 * s)
        d = np.hypot(cv.x - ax, cv.y - ay) / r
        lit = 0.52 - 0.4 * (cv.y - ay) / r
        m = near & (d <= 1)
        scale = ((i // 4) % 2) * 0.14
        cv.put(m, GOLD, lit - scale)
        belly = m & ((cv.y - ay) / r > 0.45)
        cv.put(belly, GOLD, 0.95 - 0.3 * ((i // 5) % 2))
        if i % 9 == 0 and t > 0.06:  # the crest along its back
            nx, ny = -(by - ay), bx - ax  # (it flies to the left: up is here)
            k = math.hypot(nx, ny) or 1
            tip = (ax + nx / k * r * 1.7 - (bx - ax) * 2, ay + ny / k * r * 1.7)
            cv.limb(((ax + nx / k * r * 0.8, ay + ny / k * r * 0.8), tip), (2.4 * s, 0.3 * s), SCARF, 0.0, 0.25)
    for t, side in ((0.34, 1), (0.42, 1), (0.72, 1), (0.78, 1)):  # claws
        x, y = spine(t)
        elbow = (x - 9 * s, y + 16 * s * side)
        cv.limb(((x, y), elbow, (x - 18 * s, y + 13 * s * side)), (4 * s, 2.6 * s, 1.8 * s), GOLD, 0.5)
        for a in (-0.5, 0.0, 0.5):
            hx, hy = x - 18 * s, y + 13 * s * side
            cv.limb(
                ((hx, hy), (hx - 6 * s * math.cos(a), hy + 6 * s * math.sin(a))), (1.3 * s, 0.2 * s), GOLD, 0.0, 0.3
            )
    x, y = pts[-1]
    # Mane, head, jaws, horns, whiskers
    for a in np.linspace(-1.2, 1.3, 8):
        cv.limb(
            (
                (x + 3 * s, y),
                (x + 14 * s * math.cos(a), y + 14 * s * math.sin(a)),
                (x + 24 * s * math.cos(a * 0.8), y + 19 * s * math.sin(a)),
            ),
            (3.4 * s, 2 * s, 0.3 * s),
            SCARF,
            0.2,
            0.1,
        )
    cv.limb(((x - 4 * s, y + 7 * s), (x - 19 * s, y + 10 * s)), (4.4 * s, 2.4 * s), GOLD, 0.5, -0.1)
    cv.limb(((x + 2 * s, y), (x - 10 * s, y), (x - 25 * s, y + 2 * s)), (10 * s, 7.4 * s, 4.6 * s), GOLD, 0.6)
    cv.ball(x - 25 * s, y - 1.4 * s, 3.6 * s, 3 * s, GOLD, 0.5, 0.1)
    for k in range(5):
        cv.limb(
            ((x - (9 + 3.4 * k) * s, y + 5.4 * s), (x - (9 + 3.4 * k) * s, y + 8.6 * s)),
            (1.1 * s, 0.2 * s),
            rgb("ffffff", "ffffff"),
            0.0,
        )
    cv.ball(x - 9 * s, y - 4 * s, 2.4 * s, 1.9 * s, rgb("ff5a3c", "ffb04a", "ffffff"), 0.7)
    cv.limb(((x - 13 * s, y - 7 * s), (x - 5 * s, y - 8.4 * s)), (1.6 * s, 1.1 * s), SCARF, 0.4, 0.1)
    for dx in (0, 6):
        cv.limb(
            ((x + dx * s, y - 7 * s), (x + (dx + 9) * s, y - 17 * s), (x + (dx + 20) * s, y - 20 * s)),
            (2 * s, 1.5 * s, 0.4 * s),
            rgb("c89a78", "f0d8b4", "ffffff"),
            0.4,
        )
        cv.limb(
            ((x + (dx + 9) * s, y - 17 * s), (x + (dx + 11) * s, y - 25 * s)),
            (1.3 * s, 0.3 * s),
            rgb("c89a78", "f0d8b4", "ffffff"),
            0.2,
        )
    for up in (-1, 1):
        cv.limb(
            [
                (x - 26 * s - 5 * k * s, y + (4 + up * 3 * math.sin(k * 0.9) - (k if up < 0 else -k) * 1.4) * s)
                for k in range(8)
            ],
            [1.1 * s * (1 - k / 9) for k in range(8)],
            GOLD,
            0.0,
            0.25,
        )


def gate(cv: Canvas, x: float, foot: float, s: float, tint=None) -> None:
    """A gate of the road, its posts' feet at row `foot`, 72 px * `s` tall."""
    part = Canvas(80, 72, cv.scale * s)
    torii(part, 80, 72)
    if tint:
        part.blend(part.alpha > 0, *tint)
    paste(cv, part, x - 40 * s, foot - 72 * s)


def fox(cv: Canvas, x: float, y: float, s: float, flip: bool = False) -> None:
    """The white fox, sitting, about 14 px * `s` tall."""
    f = -1 if flip else 1
    fur = SILK

    def at(dx: float, dy: float):
        return x + dx * f * s, y + dy * s

    cv.limb((at(-3, -1.4), at(-7, -1.6), at(-9, -4.4), at(-8, -7.6)), (1.2 * s, 2.1 * s, 1.9 * s, 0.3 * s), fur, 0.3)
    cv.limb((at(-2, -2.6), at(1, -7.4)), (3 * s, 2 * s), fur, 0.3)
    cv.limb((at(1.6, -6), at(2, -0.6)), (1.1 * s, 0.8 * s), fur, 0.3)
    for dx in (0.4, 2.6):
        cv.put(cv.poly([at(dx - 1.2, -11), at(dx + 1.2, -11), at(dx - 0.2, -14.8)]), fur, 0.7)
    cv.limb((at(1.4, -9.8), at(4.6, -9)), (2.2 * s, 0.7 * s), fur, 0.3)
    cv.flat(cv.box(at(2.6, 0)[0] - 0.35 * s, y - 10.2 * s, 0.7 * s, 0.7 * s), (62, 34, 52))


# --- the pictures -------------------------------------------------------------------
def shrine_night(cv: Canvas) -> None:
    heaven(cv, ((0, (12, 14, 48)), (150, (26, 36, 88)), (260, (52, 74, 138)), (360, (92, 126, 184))))
    stars(cv, 210)
    orb(cv, 372, 118, 78, (244, 240, 214), (150, 176, 226))
    for x, y, r in ((350, 100, 13), (392, 140, 17), (398, 92, 8), (340, 146, 7)):
        cv.blend(cv.disc(x, y, r, r * 0.86), (212, 206, 190), 0.55)
    sky_art.mountain(cv, MOONLIT, 140, 150, 330, 190)
    for x, y, length, t in ((120, 268, 230, 9), (560, 236, 210, 9), (360, 284, 260, 11)):
        sky_art.mist(cv, MOONLIT, x, y, length, t)
    dragon(cv, 372, 118, 0.92)
    sea(cv, MOONLIT, 250)


def shrine_front(cv: Canvas) -> None:
    near = MOONLIT.near
    sky_art.island(cv, near, 360, 262, 190, 120, 71)
    sky_art.pagoda(cv, near, 338, 263, 5, 2.4)
    for x, up in ((338, 7), (338, 26), (338, 45), (338, 65)):  # light in its windows
        cv.flat(cv.box(x - 1.6, 263 - up - 3, 3.2, 5), (255, 196, 96))
    sky_art.gate(cv, near, 418, 264, 2.0)
    sky_art.tree(cv, near, 476, 264, 2.3, "cherry", MOONLIT.bloom[1])
    sky_art.tree(cv, near, 268, 264, 2.2, "pine", MOONLIT.bloom[1])
    sky_art.tree(cv, near, 236, 266, 1.8, "cherry", MOONLIT.bloom[1])
    for x in (390, 446):
        cv.ball(x, 258, 1.7, 2.2, FIRE, 0.0, 0.3)


def raid_back(cv: Canvas) -> None:
    heaven(
        cv, ((0, (22, 8, 30)), (140, (76, 16, 40)), (230, (170, 44, 42)), (300, (244, 116, 52)), (360, (255, 178, 84)))
    )
    sky_art.mountain(cv, BURNING, 560, 168, 330, 170)
    for x, y, r in ((330, 60, 60), (380, 30, 74), (440, 14, 70), (290, 96, 44), (500, 34, 60)):  # smoke
        d = np.hypot(cv.x - x, (cv.y - y) * 1.2) / r
        cv.blend(d <= 1, (30, 10, 30), 0.55)
    near = BURNING.near
    sky_art.island(cv, near, 320, 236, 170, 100, 71)
    for x, half, tall, seed in (
        (236, 16, 74, 1),
        (270, 22, 118, 2),
        (318, 30, 168, 3),
        (362, 24, 132, 4),
        (404, 18, 92, 5),
        (440, 12, 56, 6),
    ):
        flame(cv, x, 240, half, tall, seed, FIRE, seed)
    sky_art.pagoda(cv, near, 318, 237, 5, 2.4)
    sky_art.gate(cv, near, 398, 238, 2.0)
    for x, half, tall, seed in ((292, 9, 40, 7), (338, 10, 52, 8), (384, 8, 34, 9), (414, 8, 42, 10), (252, 8, 34, 11)):
        flame(cv, x, 241, half, tall, seed, FIRE, seed)
    for x, y, half, tall in ((300, 186, 6, 26), (334, 168, 6, 28), (316, 142, 5, 22)):
        flame(cv, x, y, half, tall, 1, FIRE, x)
    sea(cv, BURNING, 268)


def raid_front(cv: Canvas) -> None:
    def top(x):  # (above the bar with the words)
        return 293 - 8 * np.sin(x / 130 + 0.6) - 5 * np.sin(x / 47)

    ground(cv, top, mix(RED_CLAN, (10, 4, 14), 0.35), 3)
    for x, s, stride, load in (
        (190, 2.0, 0.9, "scroll"),
        (316, 1.8, 2.4, "torch"),
        (424, 1.8, 0.7, "banner"),
        (546, 1.7, 2.2, "torch"),
    ):
        raider(cv, x, float(top(x)) + 1, s, stride, load)


def alone_back(cv: Canvas) -> None:
    heaven(cv, ((0, (112, 128, 182)), (140, (176, 166, 204)), (250, (240, 196, 200)), (360, (255, 224, 196))))
    orb(cv, 420, 168, 64, (255, 246, 226), (255, 220, 206))
    sky_art.mountain(cv, DAWN, 180, 132, 320, 220)
    for x, y, length, t in ((120, 236, 240, 9), (470, 214, 260, 10), (300, 262, 300, 12), (600, 252, 180, 9)):
        sky_art.mist(cv, DAWN, x, y, length, t)
    sky_art.island(cv, DAWN.far, 588, 128, 40, 40, 12)
    sky_art.gate(cv, DAWN.far, 580, 129, 0.8)
    sea(cv, DAWN, 246)


def alone_front(cv: Canvas) -> None:
    def top(x):
        return 288 + 10 * np.sin(x / 120 + 1.2) + 4 * np.sin(x / 31)

    # The great gate, its beam broken, one post leaning
    s = 2
    part = Canvas(80, 72, cv.scale * s)
    torii(part, 80, 72)
    broken = part.poly([(46, 0), (80, 0), (80, 34), (50, 34), (53, 22), (48, 12)])
    part.alpha[broken] = 0
    paste(cv, part, 330, 292 - 72 * s + 6)
    burnt = cv.alpha > 0
    cv.blend(burnt, (34, 22, 44), 0.42 + 0.3 * noise(cv.x / 7, cv.y / 9, 5))
    cv.limb(((500, 296), (560, 268)), (6, 5), mix(rgb("7c1a30", "b83238", "e85a48"), (34, 22, 44), 0.5), 0.5)
    ground(cv, top, rgb("241c38", "3a2e50", "54426a", "76608a", "a088a8"), 6, rgb("3a3054", "5a4c74", "8a78a0"))
    for x in (262, 284, 470, 590):  # charred beams that still smoulder
        y = float(top(np.array(float(x))))
        cv.limb(((x, y + 3), (x + 16, y - 9)), (2.6, 1.6), rgb("120c1c", "241a2c", "3c2c40"), 0.5)
        cv.ball(x + 15, y - 9, 1.6, 1.4, FIRE, 0.0, 0.1)
    ninja(cv, 250, float(top(np.array(250.0))) + 1, 3.1, "kneel")


def trail_back(cv: Canvas) -> None:
    sky = sky_art.DAY
    heaven(cv, ((0, (16, 150, 226)), (180, (74, 196, 242)), (360, (150, 236, 250))))
    orb(cv, 452, 128, 86, (255, 252, 236), (206, 244, 252))
    sky_art.mountain(cv, sky, 236, 118, 322, 250)
    for x, y, length, t in ((120, 226, 220, 9), (520, 210, 240, 10), (330, 256, 300, 12)):
        sky_art.mist(cv, sky, x, y, length, t)
    for x, y, half, what in ((90, 96, 40, "pine"), (600, 74, 34, "cherry")):
        sky_art.island(cv, sky.far, x, y, half, half, 20 + x)
        sky_art.tree(cv, sky.far, x - 4, y + 1, 1.0, what, sky.bloom[0])
    sea(cv, sky, 256)


def trail_front(cv: Canvas) -> None:
    near = sky_art.DAY.near
    rock = rgb("101a3c", "1c2c58", "2c4478", "446498", "6a92bc")
    grass = rgb("1c5a5a", "2c8468", "56b474")
    for cx, top, half, depth, seed in ((90, 246, 170, 160, 5), (640, 218, 150, 170, 9)):
        part = Canvas(cv.w, cv.h, cv.scale)
        sky_art.island(part, ((rock[0]), rock[2], grass[1], near[3]), cx, top, half, depth, seed)
        blades = 7 * noise(cv.x * 0.9, cv.x * 0, seed)
        m = (np.abs(cv.x - cx) < half * 0.98) & (np.abs(cv.y - top) < blades) & (cv.y < top + 2)
        part.put(m, grass, 0.3 + 0.6 * noise(cv.x * 0.9, cv.x * 0, seed + 2))
        part.alpha[np.abs(cv.x - cx) > half] = 0  # (it would come in again at the other side)
        paste(cv, part, 0, 0)
    for x in (598, 656):  # the Red Clan marks its way
        cv.limb(((x, 220), (x, 156)), (1.5, 1.2), rock, 0.5)
        flag = cv.poly([(x, 158), (x + 34, 161), (x + 30, 176), (x + 35, 192), (x, 190)])
        cv.put(flag, SCARF, 0.6 + 0.24 * np.sin((cv.x - x) * 0.3), 0.4)
        cv.flat(cv.disc(x + 16, 175, 8) & ~cv.disc(x + 16, 175, 5.6), (255, 236, 220))
        cv.flat(cv.box(x + 14.8, 169, 2.4, 12), (255, 236, 220))
    sky_art.tree(cv, near, 128, 247, 3.4, "cherry", (246, 170, 202))
    ninja(cv, 352, 196, 3.3, "leap")


def bow_back(cv: Canvas) -> None:
    dusk = replace(sky_art.DUSK, side=1)
    heaven(cv, dusk.stops)
    orb(cv, 440, 150, 92, (255, 128, 80), (232, 84, 84))
    sky_art.mountain(cv, dusk, 150, 150, 330, 200)
    for x, y, length, t in ((420, 128, 150, 7), (480, 182, 170, 8), (140, 250, 240, 10)):
        sky_art.mist(cv, dusk, x, y, length, t)
    sea(cv, dusk, 250)


def bow_front(cv: Canvas) -> None:
    ground(
        cv,
        lambda x: 292 + 3 * np.sin(x / 60),
        rgb("1a0e26", "2e1834", "4a2844", "6c3c54", "a0606a"),
        4,
        rgb("2c1a38", "54304c", "7c4860"),
    )
    for x in (90, 560):
        part = Canvas(80, 72, cv.scale * 2)
        torii(part, 80, 72)
        paste(cv, part, x - 60, 296 - 142)
    big = Canvas(104, 80, cv.scale * 2)
    oni(big, poses()["bow"][0])
    paste(cv, big, 196, 296 - 160, flip=False)
    ninja(cv, 470, 296, 2.5, "stand")


def depth_back(cv: Canvas) -> None:
    heaven(cv, ((0, (18, 12, 40)), (180, (22, 24, 66)), (360, (20, 60, 104))))
    d = np.hypot((cv.x - 340) / 1.5, cv.y - 330)
    near = np.clip(1 - np.ceil(d / 250 * 60) / 60, 0, 1)
    air.blend(cv, near > 0, (78, 200, 232), 0.86 * near**1.25)  # light from below
    for i in range(26):  # rock that hangs from the roof
        x = i * 28 + 10 * float(noise(np.array(i), np.array(1), 3))
        tall = 40 + 90 * float(noise(np.array(i), np.array(2), 3)) * (0.35 + abs(x - 340) / 340)
        w = 9 + 10 * float(noise(np.array(i), np.array(3), 3))
        cv.put(cv.poly([(x - w, 0), (x + w, 0), (x + 1, tall)]), ROCK, 0.24 + 0.3 * (cv.x > x))
    for x, y, tall, lean in (
        (96, 300, 54, -8),
        (124, 306, 36, 6),
        (560, 300, 62, 8),
        (596, 306, 40, -5),
        (532, 308, 28, -4),
    ):
        for dx, k in ((0, 1.0), (9, 0.62), (-9, 0.55)):
            crystal = [
                (x + dx - 6 * k, y),
                (x + dx + 6 * k, y),
                (x + dx + 5 * k + lean * k, y - tall * k * 0.8),
                (x + dx + lean * k, y - tall * k),
                (x + dx - 5 * k + lean * k, y - tall * k * 0.74),
            ]
            cv.put(
                cv.poly(crystal),
                rgb("1c4a90", "2c86c8", "62d0ee", "c8fbff"),
                0.35 + 0.5 * (cv.x > x + dx + lean * k * 0.5),
                0.4,
            )
    ledge = 262 + 3 * np.sin(cv.x / 17) + 26 * np.clip((424 - cv.x) / 22, 0, 9)  # at the foot of the stairs
    cv.put((cv.y >= ledge) & (cv.x > 380), ROCK, 0.3 - (cv.y - ledge) / 160 + 0.55 * (cv.y < ledge + 1.6))
    gate(cv, 482, 264, 1.05, ((24, 62, 104), 0.42))
    fox(cv, 438, 262, 0.95, flip=True)


def depth_front(cv: Canvas) -> None:
    # Two walls of rock, stairs going down between them
    left = 176 + 26 * np.sin(cv.y / 40) + 12 * np.sin(cv.y / 13 + 1)
    right = 552 + 24 * np.sin(cv.y / 44 + 2) + 12 * np.sin(cv.y / 15)
    walls = (cv.x < left) | (cv.x > right)
    facets = noise(np.floor((cv.x + cv.y * 0.6) / 19), np.floor((cv.y - cv.x * 0.3) / 23), 8)
    near = np.minimum(np.abs(cv.x - left), np.abs(cv.x - right))
    cv.put(walls, ROCK, 0.1 + 0.34 * facets + 0.4 * np.clip(1 - near / 26, 0, 1))
    for i in range(9):  # from the upper left down into the light
        x, y = 150 + i * 42, 196 + i * 18
        step = (cv.x >= x) & (cv.x < x + 43) & (cv.y >= y)
        cv.put(step, ROCK, 0.36 - 0.012 * (cv.y - y) + 0.45 * (cv.y < y + 2.4) + 0.12 * (cv.x > x + 40.5))
    cv.put(walls & (cv.x > right), ROCK, 0.1 + 0.34 * facets + 0.4 * np.clip(1 - near / 26, 0, 1))
    ninja(cv, 254, 233, 2.7, "stand")


# --- the faces in a conversation (scripts/story.py) -----------------------------------
FACE = 44


def ninja_face(cv: Canvas) -> None:
    cv.put(cv.y >= 0, rgb("1c2a4e", "2a4272", "3c6096"), 0.9 - cv.y / FACE)
    ninja(cv, 20, 129, 4.1, "stand")


def boss_face(cv: Canvas, sealed: bool = True) -> None:
    cv.put(cv.y >= 0, rgb("3a0e28", "5c1830", "8c2838"), 0.9 - cv.y / FACE)
    side = 30  # px of his picture that fill the frame
    part = Canvas(104, 80, cv.scale * FACE / side)
    oni(part, {**poses()["idle"][0], "sealed": sealed})
    paste(cv, part, -37 * FACE / side, -23 * FACE / side)


def deep_warden_face(cv: Canvas, calm: bool = False) -> None:
    from tools.gen_shadow_art import LOOKS, H as HIS_H, W as HIS_W, poses as his, warrior

    cv.put(cv.y >= 0, rgb("0a1e38", "163a5c", "2a6a8c"), 0.9 - cv.y / FACE)
    side = 23  # px of his picture that fill the frame
    part = Canvas(HIS_W, HIS_H, cv.scale * FACE / side)
    warrior(part, his()["guard" if calm else "idle"][0], LOOKS["deep_warden"])
    paste(cv, part, -50 * FACE / side, -(24 if calm else 27) * FACE / side)


def rock_warden_face(cv: Canvas, calm: bool = False) -> None:
    from tools.gen_stone_art import LOOKS, H as ITS_H, W as ITS_W, golem, poses as its

    cv.put(cv.y >= 0, rgb("241848", "4a3486", "7c5cc0"), 0.9 - cv.y / FACE)
    side = 30  # px of its picture that fill the frame
    part = Canvas(ITS_W, ITS_H, cv.scale * FACE / side)
    golem(part, its()["idle"][0], LOOKS["rock_warden_free" if calm else "rock_warden"])
    paste(cv, part, -49 * FACE / side, -35 * FACE / side)


def fire_warden_face(cv: Canvas, calm: bool = False) -> None:
    from tools.gen_ember_art import LOOKS, H as HIS_H, W as HIS_W, poses as his, smith

    cv.put(cv.y >= 0, rgb("3a1428", "7a2c30", "c8583a"), 0.9 - cv.y / FACE)
    side = 30  # px of his picture that fill the frame
    part = Canvas(HIS_W, HIS_H, cv.scale * FACE / side)
    smith(part, his()["bow" if calm else "empty"][0], LOOKS["fire_warden_free" if calm else "fire_warden"])
    paste(cv, part, -(64 if calm else 62) * FACE / side, -(64 if calm else 55) * FACE / side)


def tide_warden_face(cv: Canvas, calm: bool = False) -> None:
    from tools.gen_tide_art import LOOKS, H as HER_H, W as HER_W, crab, poses as hers

    cv.put(cv.y >= 0, rgb("123a52", "2c7c90", "84ccc8"), 0.9 - cv.y / FACE)
    side = 44  # px of her picture that fill the frame
    part = Canvas(HER_W, HER_H, cv.scale * FACE / side)
    pose = hers()["idle"][0]
    if calm:  # the anchor is off her back
        pose = {**pose, "mood": "calm", "anchor": None}
    crab(part, pose, LOOKS["tide_warden_free" if calm else "tide_warden"])
    paste(cv, part, -47 * FACE / side, -44 * FACE / side)


def king_warden_face(cv: Canvas, calm: bool = False) -> None:
    from tools.gen_king_art import HEAD_H, HEAD_W, LOOKS, crown, head

    cv.put(cv.y >= 0, rgb("8c3c34", "dc8c4c", "ffdc98"), 0.9 - cv.y / FACE)
    side = 62  # px of his picture that fill the frame
    scale = cv.scale * FACE / side
    look, pose = LOOKS["king_warden_free" if calm else "king_warden"], "bow" if calm else "idle"
    for high, draw, x, y in (
        (HEAD_H, lambda c: head(c, look, pose, 0), 5, 9),
        (40, lambda c: crown(c, 0), 1, 10),
    ):
        part = Canvas(HEAD_W, high, scale)
        draw(part)
        paste(cv, part, -x * FACE / side, -y * FACE / side)


def lamp_warden_face(cv: Canvas, calm: bool = False) -> None:
    from tools.gen_lamp_art import CX, GROUND, LOOKS, H as HIS_H, W as HIS_W, monk, poses as his

    cv.put(cv.y >= 0, rgb("2c1838", "7c3c44", "d88a54"), 0.9 - cv.y / FACE)
    side = 32  # px of his picture that fill the frame
    part = Canvas(HIS_W, HIS_H, cv.scale * FACE / side)
    pose = his()["bow" if calm else "idle"][0]
    monk(part, pose, LOOKS["lamp_warden_free" if calm else "lamp_warden"])
    paste(cv, part, -(CX + pose["head"][0] - 15) * FACE / side, -(GROUND + pose["head"][1] - 15) * FACE / side)


def serpent_warden_face(cv: Canvas, calm: bool = False) -> None:
    from tools.gen_serpent_art import HEAD_H, HEAD_W, head

    cv.put(cv.y >= 0, rgb("1c4c44", "4c9c7c", "d8f4bc"), 0.9 - cv.y / FACE)
    side = 62  # px of her picture that fill the frame
    part = Canvas(HEAD_W, HEAD_H, cv.scale * FACE / side)
    head(
        part,
        "serpent_warden_free" if calm else "serpent_warden",
        jaw=-7 if calm else 12,
        eye="shut" if calm else "open",
    )
    paste(cv, part, -21 * FACE / side, -5 * FACE / side)


SCENES = {
    "opening": (
        (shrine_night, shrine_front),
        (raid_back, raid_front),
        (alone_back, alone_front),
        (trail_back, trail_front),
    ),
    "gate_open": ((bow_back, bow_front), (depth_back, depth_front)),
}


def paint(scenes: dict, preview: Optional[str] = None) -> None:
    """Save the pictures of `scenes`; `preview`: all of them on one sheet, too."""
    sheet = []
    for scene, pictures in scenes.items():
        for i, (back, front) in enumerate(pictures):
            save(f"story/{scene}/{i}_back.png", BACK_W, H, back)
            save(f"story/{scene}/{i}_front.png", FRONT_W, H, front)
            layers = [Image.open(os.path.join(HIGH, f"story/{scene}/{i}_{part}.png")) for part in ("back", "front")]
            out = layers[0].convert("RGB").crop((40, 0, 1320, 720))
            out.paste(layers[1], (-80, 0), layers[1])
            sheet.append(out)
    if preview:
        out = Image.new("RGB", (2560, 720 * ((len(sheet) + 1) // 2)))
        for i, img in enumerate(sheet):
            out.paste(img, (i % 2 * 1280, i // 2 * 720))
        out.save(preview)
    print("pictures:", len(sheet))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="write all pictures on one sheet")
    args = ap.parse_args()
    paint(SCENES, args.preview)
    save("story/face/ninja.png", FACE, FACE, ninja_face)
    save("story/face/boss.png", FACE, FACE, boss_face)
    save("story/face/boss_free.png", FACE, FACE, lambda cv: boss_face(cv, sealed=False))
    save("story/face/deep_warden.png", FACE, FACE, deep_warden_face)
    save("story/face/deep_warden_free.png", FACE, FACE, lambda cv: deep_warden_face(cv, calm=True))
    save("story/face/rock_warden.png", FACE, FACE, rock_warden_face)
    save("story/face/rock_warden_free.png", FACE, FACE, lambda cv: rock_warden_face(cv, calm=True))

    save("story/face/fire_warden.png", FACE, FACE, fire_warden_face)
    save("story/face/fire_warden_free.png", FACE, FACE, lambda cv: fire_warden_face(cv, calm=True))

    save("story/face/tide_warden.png", FACE, FACE, tide_warden_face)
    save("story/face/tide_warden_free.png", FACE, FACE, lambda cv: tide_warden_face(cv, calm=True))
    save("story/face/king_warden.png", FACE, FACE, king_warden_face)
    save("story/face/king_warden_free.png", FACE, FACE, lambda cv: king_warden_face(cv, calm=True))
    save("story/face/lamp_warden.png", FACE, FACE, lamp_warden_face)
    save("story/face/lamp_warden_free.png", FACE, FACE, lambda cv: lamp_warden_face(cv, calm=True))
    save("story/face/serpent_warden.png", FACE, FACE, serpent_warden_face)
    save("story/face/serpent_warden_free.png", FACE, FACE, lambda cv: serpent_warden_face(cv, calm=True))


if __name__ == "__main__":
    main()
