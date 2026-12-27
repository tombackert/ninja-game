"""The pictures on the way from one world into the next (scripts/states/story.py),
after those of tools/gen_story_art.py.

    daylight/0  out of the caves, by the light of Crystal
    daylight/1  the mouth of the cave, and the whole world before it
    shore/0     a fire at night, shared with Homura and Oni
    shore/1     the gates of the road stand in the sea
    sand/0      Shadow follows the others out of the sea
    sand/1      kings of stone, sunk in the desert
    red_sky/0   Shogun bows to his king once more
    red_sky/1   an old gate, and behind it another sky
    deep/0      Chrome walks with the others, under two moons
    deep/1      the oldest water, and what lies on its floor
    fox/0       out of the deep, over still water: Kitsune no longer runs ahead
    onward/0    the open road, wherever the campaign ends: one more gate, and the lands behind it

With every world one more walks along; the second picture of each way shows a gate
of the road and somewhere a white fox. Nothing here shows a level or a boss, so both
can change without a new picture.

Usage:
    python tools/gen_road_art.py [--only SCENE ...] [--preview PATH]
"""

from __future__ import annotations

import argparse
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools import art_air as air  # noqa: E402
from tools import gen_backdrops as lands  # noqa: E402
from tools import gen_skins as skins  # noqa: E402
from tools import gen_sky_art as sky_art  # noqa: E402
from tools.art_canvas import Canvas, mix, noise, rgb  # noqa: E402
from tools.gen_boss_art import FIRE, flame  # noqa: E402
from tools.gen_shrine_art import torii  # noqa: E402
from tools.gen_story_art import (  # noqa: E402
    BACK_W,
    DAWN,
    GOLD,
    MOONLIT,
    PALE,
    WIND_CLAN,
    H,
    Look,
    dragon,
    fox,
    gate,
    ground,
    heaven,
    ninja,
    orb,
    paint,
    paste,
    sea,
    stars,
)

WHITE = (255, 255, 255)


# --- who walks along ----------------------------------------------------------------
def hood(cv: Canvas, x: float, y: float, s: float, f: int, ramp, face, eye, band=None) -> None:
    """A head in a hood: a strip of `face` with two eyes, a headband over it."""
    cv.ball(x, y, 3.7 * s, 3.9 * s, ramp, 0.6)
    head = cv.disc(x, y, 3.7 * s, 3.9 * s)
    cv.flat(head & ((cv.x - x) * f / s > -1.3) & (np.abs(cv.y - y - 0.45 * s) < 1.05 * s), face)
    for dx in (0.6, 2.7):
        cv.flat(cv.box(x + dx * s * f - 0.55 * s, y - 0.15 * s, 1.1 * s, 1.0 * s), eye)
    if band:
        cv.put(head & (np.abs(cv.y - y + 1.45 * s) < 0.85 * s), band, 0.75 - 0.3 * (cv.y > y - 1.2 * s))


def crystal_head(cv: Canvas, x: float, y: float, s: float, f: int) -> None:
    for dx, tall, half, lean in ((-2.7, 3.4, 1.0, -1.4), (2.8, 3.2, 1.0, 1.2), (-1.3, 5.2, 1.2, -0.8),
                                 (1.6, 5.0, 1.2, 0.7), (0.1, 6.6, 1.35, 0.0)):  # fmt: skip
        foot = y - (2.6 - 0.12 * dx * dx) * s
        tip = (x + (dx + lean) * s, foot - tall * s)
        for side, tone in ((-1, 0.45), (1, 0.92)):
            edge = x + (dx + half * side) * s
            cv.put(cv.poly([(x + dx * s, foot), (edge, foot), (edge, foot - tall * 0.6 * s), tip]), skins.ICE, tone)
    hood(cv, x, y, s, f, skins.ICE, (16, 34, 74), (226, 196, 255), skins.VIOLET)


def crystal_back(cv: Canvas, at, s: float, f: int, p: dict) -> None:
    nx, ny = p["neck"]
    for up, dx, dy in ((2.5, -7.4, -2.6), (5.5, -7, 1.2)):
        cv.limb((at(nx - 1, ny + up), at(nx + dx * 0.7, ny + up + dy * 0.7), at(nx + dx, ny + up + dy)),
                (1.3 * s, 0.9 * s, 0.15 * s), skins.ICE, 0.3)  # fmt: skip


def crystal_front(cv: Canvas, at, s: float, f: int, p: dict) -> None:
    (nx, ny), (hx, hy) = p["neck"], p["hip"]
    mx, my = (nx + hx) / 2, (ny + hy) / 2
    for corners, tone in (
        (((nx - 1.6, ny + 1), (nx + 2.4, ny), (mx + 0.8, my - 0.6)), 0.95),
        (((nx + 2.4, ny), (mx + 2.4, my + 1), (mx + 0.8, my - 0.6)), 0.7),
        (((nx - 1.6, ny + 1), (mx + 0.8, my - 0.6), (hx - 1.8, hy - 2)), 0.42),
    ):
        cv.put(cv.poly([at(*c) for c in corners]), skins.ICE, tone)


def homura_head(cv: Canvas, x: float, y: float, s: float, f: int) -> None:
    for dx, half, tall, seed in ((-2.6, 1.5, 6.5, 2), (2.3, 1.4, 6, 5), (-1.1, 1.8, 9, 1), (1.0, 1.8, 10, 3)):
        flame(cv, x + dx * s, y - 1.6 * s, half * s, tall * s, seed, skins.FIRE, seed)
    hood(cv, x, y, s, f, skins.CRIMSON, skins.SOOT[0], (255, 224, 110), skins.SOOT)
    cv.put(cv.box(x + (1.4 * f - 1.3) * s, y - 2.4 * s, 2.6 * s, 1.8 * s), GOLD, 0.7 - 0.2 * (cv.y - y) / s - 0.3)


def oni_head(cv: Canvas, x: float, y: float, s: float, f: int) -> None:
    for k, (dx, dy, length, fall) in enumerate(
        ((-1, -2.6, 10, 1), (-2.4, -1, 12, 4), (-2.6, 1, 11, 7), (-2, 2.4, 9, 9))
    ):
        pts = [
            (x + (dx - length * t) * s * f, y + (dy + fall * t * t + 1.1 * math.sin(t * 5 + k)) * s)
            for t in (0, 0.25, 0.5, 0.75, 1)
        ]
        cv.limb(pts, (1.9 * s, 1.9 * s, 1.6 * s, 1.1 * s, 0.2 * s), skins.MANE, 0.35)
    cv.ball(x, y, 3.7 * s, 3.9 * s, skins.DEMON, 0.6)
    head = cv.disc(x, y, 3.7 * s, 3.9 * s)
    cv.put(head & ((cv.x - x) * f / s < -0.9 - 0.4 * (cv.y - y) / s), skins.MANE, 0.75 - 0.08 * (cv.y - y) / s)
    for dx, way in ((0.4, -0.5), (2.7, 0.6)):  # horns
        foot = (x + dx * s * f, y - 3 * s)
        cv.limb((foot, (foot[0] + way * s * f, foot[1] - 2.4 * s), (foot[0] + way * 0.4 * s * f, foot[1] - 5 * s)),
                (1.1 * s, 0.85 * s, 0.15 * s), GOLD, 0.45)  # fmt: skip
    for dx in (0.7, 2.7):
        cv.flat(cv.box(x + dx * s * f - 0.75 * s, y - 0.9 * s, 1.5 * s, 1.3 * s), (40, 10, 26))
        cv.flat(cv.box(x + dx * s * f - 0.45 * s, y - 0.5 * s, 0.95 * s, 0.8 * s), (255, 226, 92))
    cv.flat(head & cv.box(x + min(0, 3.6 * f) * s, y + 1.5 * s, 3.6 * s, 0.9 * s), (40, 10, 26))
    for dx in (0.7, 2.5):
        cv.flat(cv.box(x + dx * s * f - 0.35 * s, y + 1.1 * s, 0.7 * s, 1.2 * s), (255, 252, 240))


def oni_front(cv: Canvas, at, s: float, f: int, p: dict) -> None:
    (nx, ny), (hx, hy) = p["neck"], p["hip"]
    low = hy + (2.8 if hy < -6 else 1.4)  # (seated)
    skirt = [at(hx - 3, hy - 1.6), at(hx + 3, hy - 1.6), at(hx + 3.8, low), at(hx - 3.6, low)]
    cv.put(cv.poly(skirt), skins.TIGER, 0.62 - 0.05 * (cv.y - at(hx, hy)[1]) / s, 0.4)
    for dx in (-2.2, 0, 2.2):
        cv.limb((at(hx + dx + 0.4, hy - 1), at(hx + dx - 0.3, hy + 1.6)), (0.5 * s, 0.2 * s), skins.IRON[:2], 0)
    for dx in (-1.6, 0, 1.6):
        cv.ball(*at(nx + dx + 0.6, ny + 2 - 0.2 * abs(dx)), 0.75 * s, 0.75 * s, rgb("c8b8a0", "f4ead4"), 0.4)


def shadow_head(cv: Canvas, x: float, y: float, s: float, f: int) -> None:
    cv.limb(((x - 1.6 * s * f, y - 2.4 * s), (x - 4.4 * s * f, y - 3.6 * s), (x - 6 * s * f, y - 2.8 * s)),
            (1.9 * s, 1.1 * s, 0.2 * s), skins.NIGHT, 0.4)  # fmt: skip
    cv.ball(x, y, 4.1 * s, 4.3 * s, skins.NIGHT, 0.6)
    cv.flat(cv.disc(x + 1.1 * s * f, y + 0.5 * s, 2.7 * s, 2.9 * s), (9, 7, 18))
    for dx in (0.6, 2.5):
        cv.flat(cv.box(x + dx * s * f - 0.5 * s, y - 0.2 * s, 1.0 * s, 0.9 * s), (196, 130, 255))


def shadow_back(cv: Canvas, at, s: float, f: int, p: dict) -> None:
    """A torn cloak, lifted by the wind."""
    nx, ny = p["neck"]
    low = min(-1.4, ny + 20)
    hem = [(nx - 13, low - 4), (nx - 10.6, low - 1.6), (nx - 9.6, low - 4), (nx - 7, low), (nx - 5.4, low - 2.6),
           (nx - 2.4, low + 0.4), (nx + 0.4, low - 3)]  # fmt: skip
    cloak = cv.poly([at(nx + 1.4, ny - 0.6), at(nx - 2.6, ny - 0.4), at(nx - 7, ny + 7), *(at(*c) for c in hem)])
    folds = np.sin((cv.x - at(nx, ny)[0]) / s * 1.5 + (cv.y - at(nx, ny)[1]) / s * 0.5)
    cv.put(cloak, skins.CLOAK, 0.42 + 0.2 * folds, 0.3)
    cv.put(cloak & ~np.roll(cloak, -round(1.1 * s * cv.scale), 0), skins.DUSK, 0.5 + 0.2 * folds)


def shogun_head(cv: Canvas, x: float, y: float, s: float, f: int) -> None:
    cv.ball(x + 0.3 * s * f, y + 0.4 * s, 3.3 * s, 3.4 * s, PALE, 0.5)
    face = cv.disc(x + 0.3 * s * f, y + 0.4 * s, 3.3 * s, 3.5 * s)
    cv.put(face & (cv.y > y + 1.3 * s), skins.LACQUER, 0.6 - 0.1 * (cv.y - y) / s)  # the mask
    cv.flat(cv.box(x + (1.7 * f - 1.1) * s, y + 1.7 * s, 2.2 * s, 0.6 * s), (255, 246, 226))
    for dx in (0.7, 2.7):
        cv.flat(cv.box(x + dx * s * f - 0.45 * s, y - 0.1 * s, 0.9 * s, 1.1 * s), (26, 22, 48))
    bowl = cv.disc(x, y - 0.6 * s, 4.1 * s, 4.2 * s) & (cv.y < y - 0.6 * s)
    cv.put(bowl, skins.ARMOR, 0.85 + 0.09 * (cv.y - y + 1.6 * s) / s - 0.35 * (((cv.x - x) / s) % 1.6 < 0.35), 0.5)
    neck = cv.poly([(x - 4.2 * s * f, y - 0.9 * s), (x - 1.6 * s * f, y - 0.9 * s), (x - 2 * s * f, y + 3.4 * s),
                    (x - 5.6 * s * f, y + 3 * s)])  # fmt: skip
    cv.put(neck, skins.ARMOR, 0.35 + 0.35 * (((cv.y - y) / s) % 1.3 < 0.8), 0.4)
    cv.put(cv.box(x - 4.5 * s, y - 1.2 * s, 9 * s, 0.9 * s), skins.ARMOR, 0.92 - 0.3 * (cv.y > y - 0.8 * s), 0.5)
    for way in (-1, 1):  # the gilded crescent
        root = (x + 1.6 * s * f, y - 3.2 * s)
        cv.limb((root, (root[0] + 1.9 * s * way, root[1] - 1 * s), (root[0] + 3.2 * s * way, root[1] - 5 * s)),
                (0.9 * s, 0.9 * s, 0.2 * s), GOLD, 0.4)  # fmt: skip


def shogun_back(cv: Canvas, at, s: float, f: int, p: dict) -> None:
    """A white banner with a red sun on a pole at his back."""
    (hx, hy), (nx, ny) = p["hip"], p["neck"]
    top = (nx - 5, ny - 21)
    cv.limb((at(hx - 2.6, hy - 2), at(*top)), (0.65 * s, 0.5 * s), skins.LACQUER, 0.3)
    cloth = [
        at(top[0], top[1] + 0.4),
        at(top[0] - 8.4, top[1] + 1.4),
        at(top[0] - 8, top[1] + 16),
        at(top[0] + 0.6, top[1] + 15),
    ]
    x0, y0 = at(top[0] - 4.1, top[1] + 8)
    cv.put(cv.poly(cloth), rgb("a8a4bc", "dcd8e2", "f8f4f4"), 0.72 + 0.26 * np.sin((cv.x - x0) / s * 0.9), 0.3)
    cv.put(cv.disc(x0, y0, 2.5 * s), skins.VERMILION, 0.55)


def shogun_front(cv: Canvas, at, s: float, f: int, p: dict) -> None:
    (nx, ny), (hx, hy) = p["neck"], p["hip"]
    for k in (0.35, 0.58, 0.8):  # rows of plates, laced in red
        x, y = at(nx + (hx - nx) * k, ny + (hy - ny) * k)
        cv.put(cv.box(x - 2.8 * s, y, 5.6 * s, 0.6 * s) & (cv.alpha > 0), skins.VERMILION, 0.55)
    for dx, tone in ((-2.4, 0.42), (0.1, 0.66), (2.5, 0.52)):
        plate = [
            at(hx + dx - 1.3, hy - 0.6),
            at(hx + dx + 1.3, hy - 0.6),
            at(hx + dx + 1.6, hy + 3.4),
            at(hx + dx - 1.6, hy + 3.4),
        ]
        cv.put(cv.poly(plate), skins.ARMOR, tone, 0.45)
    guard = [at(nx - 3.6, ny), at(nx + 0.6, ny - 0.6), at(nx + 0.8, ny + 4.6), at(nx - 4.2, ny + 4.2)]
    cv.put(cv.poly(guard), skins.ARMOR, 0.72 - 0.35 * (((cv.y - at(nx, ny)[1]) / s) % 1.7 > 1.2), 0.5)


def chrome_head(cv: Canvas, x: float, y: float, s: float, f: int) -> None:
    cv.limb(((x - 2 * s * f, y - 3 * s), (x - 2.8 * s * f, y - 7 * s)), (0.5 * s, 0.4 * s), skins.STEEL, 0.4)
    cv.ball(x - 2.8 * s * f, y - 7.4 * s, 0.85 * s, 0.85 * s, rgb("ff5a4c", "ffb4a0"), 0.4)
    cv.ball(x, y, 3.8 * s, 4 * s, skins.STEEL, 0.6)
    head = cv.disc(x, y, 3.8 * s, 4 * s)
    ahead = (cv.x - x) * f / s
    cv.put(head & (ahead > -1.7) & (np.abs(cv.y - y - 0.2 * s) < 1.5 * s), skins.GUNMETAL, 0.12, 0.3)
    cv.put(
        head & (ahead > -0.6) & (np.abs(cv.y - y - 0.2 * s) < 0.55 * s), skins.CYAN, 0.98 - 0.16 * np.abs(ahead - 1.6)
    )


def chrome_front(cv: Canvas, at, s: float, f: int, p: dict) -> None:
    (nx, ny), (hx, hy) = p["neck"], p["hip"]
    x, y = at(nx + (hx - nx) * 0.45 + 0.9, ny + (hy - ny) * 0.45)
    cv.ball(x, y, 1.5 * s, 1.5 * s, skins.GUNMETAL, 0.3)
    cv.ball(x, y, 1.0 * s, 1.0 * s, skins.CYAN, 0, 0.3)


def kitsune_head(cv: Canvas, x: float, y: float, s: float, f: int) -> None:
    cv.limb(((x + 1.6 * s * f, y + 1 * s), (x + 5 * s * f, y + 1.7 * s)), (2.1 * s, 0.8 * s), skins.SILK, 0.3)
    cv.flat(cv.disc(x + 5.4 * s * f, y + 1.4 * s, 0.8 * s, 0.7 * s), (56, 30, 48))
    for dx, lean in ((-2.2, -1.0), (1.9, 0.5)):
        for k, ramp, tone in ((1.0, skins.SILK, 0.7), (0.5, rgb("b04a62", "f0889a"), 0.6)):
            foot = y - 2.2 * s
            ear = [(x + (dx - 2 * k) * s * f, foot), (x + (dx + 2 * k) * s * f, foot)]
            cv.put(cv.poly([*ear, (x + (dx + lean) * s * f, foot - 6.4 * k * s)]), ramp, tone)
    cv.ball(x, y, 3.8 * s, 3.8 * s, skins.SILK, 0.6)
    for dx, dy in ((1.4, -2.5), (-1.6, 1.4), (-1.9, -0.2)):  # painted marks
        cv.limb(((x + dx * s * f, y + dy * s), (x + (dx + 1.3) * s * f, y + (dy + 0.3) * s)), (0.5 * s, 0.2 * s),
                skins.FOX[1:3], 0.0)  # fmt: skip
    for dx in (0.5, 2.6):
        cv.flat(cv.box(x + dx * s * f - 0.75 * s, y - 0.7 * s, 1.5 * s, 1.1 * s), (62, 34, 52))
        cv.flat(cv.box(x + dx * s * f - 0.25 * s, y - 0.45 * s, 0.8 * s, 0.7 * s), (255, 214, 84))


def kitsune_back(cv: Canvas, at, s: float, f: int, p: dict) -> None:
    """Two tails, tipped with white."""
    hx, hy = p["hip"]
    for turn, length, base in ((0.75, 17, 2.4), (0.2, 20, 2.9)):
        pts, radii = [], []
        for k in range(9):
            t = k / 8
            a = turn + 0.9 * t * t
            pts.append(at(hx - 1.4 - math.cos(a) * length * t, hy - 1 - math.sin(a) * length * t))
            radii.append(base * (0.45 + math.sin(math.pi * min(1.0, 0.1 + 0.86 * t))) * s if k < 8 else 0.5 * s)
        cv.limb(pts[:7], radii[:7], skins.FOX, 0.4)
        cv.limb(pts[5:], [r * 1.03 for r in radii[5:]], skins.SILK[1:], 0.0)


CRYSTAL = Look(skins.ICE, skins.ICE[1:], skins.ICE[2:], skins.VIOLET, crystal_head, scarf=skins.VIOLET,
               back=crystal_back, front=crystal_front)  # fmt: skip
HOMURA = Look(skins.CRIMSON, skins.SOOT, skins.SOOT, skins.SOOT, homura_head, scarf=skins.EMBERS, collar=GOLD)
ONI = Look(skins.IRON, skins.DEMON, skins.DEMON, skins.TIGER, oni_head, arms=skins.DEMON, legs=skins.DEMON,
           front=oni_front)  # fmt: skip
SHADOW = Look(skins.NIGHT, skins.NIGHT[1:], skins.NIGHT[1:], skins.DUSK, shadow_head, back=shadow_back)
SHOGUN = Look(skins.ARMOR, skins.LACQUER, PALE, skins.VERMILION, shogun_head, legs=skins.HAKAMA, sword=True,
              back=shogun_back, front=shogun_front)  # fmt: skip
CHROME = Look(skins.STEEL, skins.GUNMETAL, skins.GUNMETAL, skins.GUNMETAL, chrome_head, scarf=skins.CYAN,
              front=chrome_front)  # fmt: skip

KITSUNE = Look(skins.SILK, skins.SILK, skins.SILK, GOLD, kitsune_head, scarf=skins.MIKO, collar=skins.MIKO,
               legs=skins.MIKO, back=kitsune_back)  # fmt: skip


def person(cv: Canvas, look: Look, x: float, y: float, s: float, pose: str, flip=False, tint=None) -> None:
    """Somebody with their feet at (x, y); `tint`: (color, share) of the light around them."""
    w, up = 80 * s, 62 * s
    part = Canvas(round(w), round(up + 6 * s), cv.scale)  # (only their corner of the picture: much faster)
    ninja(part, w / 2, up, s, pose, flip, look)
    if tint:
        part.blend(part.alpha > 0, *tint)
    paste(cv, part, x - w / 2, y - up)


# --- what the pictures are made of -----------------------------------------------------
def land(cv: Canvas, draw, h: int, y: float, haze=None, mirror: bool = False) -> None:
    """A strip of a world's backdrop (tools/gen_backdrops.py), its top at row `y`;
    `haze`: (color, share) laid over it. `mirror`: a sky whose sunlight ends at the
    strip's side goes on as its mirror image, without a seam."""
    strip = lands.Scene(h, cv.scale)
    draw(strip)
    part = Canvas(lands.W, h, cv.scale)
    part.rgb, part.alpha = strip.rgb, strip.on.astype(np.uint8) * 255
    if haze:
        part.blend(strip.on, *haze)
    paste(cv, part, 0, y)
    paste(cv, part, lands.W, y, flip=mirror)


def rock(cv: Canvas, mask, ramp, edge, seed: int, deep: float = 60) -> None:
    """Rock in `mask`: facets, paler toward its `edge` (px from it, an array)."""
    facets = noise(np.floor((cv.x + cv.y * 0.6) / 19), np.floor((cv.y - cv.x * 0.3) / 23), seed)
    cv.put(mask, ramp, 0.08 + 0.34 * facets + 0.42 * np.clip(1 - edge / deep, 0, 1) ** 2)
    cv.put(mask & (edge < 1.8), ramp, 0.95)


# --- out of the caves ------------------------------------------------------------------
EARTH = rgb("120d1a", "1d1628", "2c2239", "43365a", "66558a")


def climb_back(cv: Canvas) -> None:
    land(cv, lands.cave_wall, 480, 0, ((20, 14, 40), 0.42))
    land(cv, lands.cave_far_top, 140, 0, ((20, 14, 40), 0.3))
    land(cv, lands.cave_far_floor, 200, 150, ((20, 14, 40), 0.3))
    air.glow(cv, 356, 196, 210, (104, 214, 240), 0.62, 1.4)
    d = cv.x - 640 + (cv.y - 0) * 0.42  # a first ray of day
    for w, k in ((74, 0.1), (46, 0.13), (20, 0.16)):
        cv.blend((np.abs(d) < w * (0.7 + cv.y / 500)) & (cv.y < 250), (255, 240, 206), k)


def climb_front(cv: Canvas) -> None:
    def top(x):
        return 306 - 21 * np.floor(np.clip(x - 150, 0, 9999) / 62)

    edge = cv.y - top(cv.x)
    side = np.mod(cv.x - 150, 62)
    rock(cv, edge >= 0, EARTH, np.where(cv.x > 150, np.minimum(edge, 99), edge), 5, 40)
    cv.blend((edge >= 0) & (side < 1.6) & (cv.x > 150) & (edge < 21), (10, 6, 18), 0.6)
    roof = 40 + 10 * np.sin(cv.x / 37) + 26 * np.clip((180 - cv.x) / 180, 0, 1)
    rock(cv, cv.y < roof, EARTH, roof - cv.y, 9, 26)
    for x, size, look in ((96, 30, skins.ICE), (122, 18, skins.VIOLET), (690, 26, skins.VIOLET)):
        foot = float(top(np.array(float(x)))) + 2
        for dx, k, lean in ((0, 1.0, 0.1), (-7, 0.62, -0.35), (7, 0.7, 0.4)):
            tip = (x + dx + lean * size * k, foot - size * k)
            for way, tone in ((-1, 0.35), (1, 0.8)):
                edge = [(x + dx + way * 5 * k, foot), (tip[0] + way * 3 * k, tip[1] + 9 * k)]
                cv.put(cv.poly([(x + dx, foot), *edge, tip]), look, tone)
    person(cv, CRYSTAL, 400, float(top(np.array(400.0))) + 1, 2.7, "walk")
    person(cv, WIND_CLAN, 300, float(top(np.array(300.0))) + 1, 2.7, "walk", tint=((70, 150, 200), 0.16))


def world_back(cv: Canvas) -> None:
    sky = sky_art.DAY
    heaven(cv, ((0, (24, 146, 224)), (170, (96, 200, 240)), (270, (190, 234, 240)), (360, (240, 246, 226))))
    orb(cv, 452, 92, 44, (255, 252, 236), (232, 248, 246))
    sky_art.mountain(cv, sky, 214, 96, 250, 190)
    for x, y, half, what in ((330, 66, 34, "gate"), (560, 118, 26, "pine")):  # ruins still hang in the sky
        sky_art.island(cv, sky.far, x, y, half, half, 20 + x)
        if what == "gate":
            sky_art.gate(cv, sky.far, x, y + 1, 1.1)
        else:
            sky_art.tree(cv, sky.far, x, y + 1, 0.9, what, sky.bloom[0])
    for x, y, length, t in ((150, 196, 200, 8), (420, 170, 170, 7), (330, 218, 260, 9)):
        sky_art.mist(cv, sky, x, y, length, t)
    # A volcano, tables of rock and a pyramid on the right, where the land is dry
    dry = rgb("b98a78", "c99b80", "dbb08c", "ecc9a0")
    d = cv.x - 560
    slope = 168 + 78 * np.clip((np.abs(d) - 10) / 120, 0, 1) ** 0.7
    m = (cv.y >= slope) & (cv.y < 270) & (np.abs(d) < 130)
    cv.put(m, dry, 0.45 + 0.3 * np.sign(d) + 0.14 * np.sin(d / np.maximum(cv.y - 150, 1) * 26))
    cv.put(cv.poly([(560, 158), (552, 170), (570, 170)]), rgb("ff9a5a"), 0.5)
    for k, (dx, r) in enumerate(((0, 8), (9, 11), (22, 13), (38, 14))):  # its smoke
        cv.put(cv.disc(562 + dx, 150 - k * 9, r, r * 0.8), rgb("d8d4d2", "ece8e2"), 0.8 - 0.05 * (cv.y - 150 + k * 9))
    hills = (  # (height, wave, seed, ramp): the farthest first
        (238, 10, 3, rgb("7cc0b4", "8ccab4", "a2d6ba")),
        (256, 12, 5, rgb("4f9f8a", "5cae8c", "78c096")),
        (278, 12, 7, rgb("2f7f72", "3c9276", "58aa80")),
    )
    sand = rgb("d3a874", "e2bc88", "f3d8a4")
    for k, (y, high, seed, ramp) in enumerate(hills):
        line = y - high * np.sin(cv.x / 71 + seed) - high * 0.5 * np.sin(cv.x / 29 + seed * 2)
        green = cv.x < 430 - 30 * k + 16 * np.sin(cv.y / 7 + k)
        tone = 0.95 - (cv.y - line) / 30
        on = cv.y >= line
        cv.put(on & green, ramp, tone)
        cv.put(on & ~green, mix(sand, (240, 246, 226), 0.36 - 0.14 * k), tone)
        for i in range(26):  # woods
            x = i * 17 + 9 * float(noise(np.array(i), np.array(k), 4))
            if x > 400 - 30 * k:
                break
            top = y - high * math.sin(x / 71 + seed) - high * 0.5 * math.sin(x / 29 + seed * 2)
            r = (3.4 + 3 * float(noise(np.array(i), np.array(k), 8))) * (1 + 0.35 * k)
            cv.put(cv.disc(x, top, r, r * 0.9), ramp, 0.75 - 0.09 * (cv.y - top + r * 0.5))
    # The road, in bends that narrow into the distance, gates along it
    u = np.clip((cv.y - 226) / 100, 0, 1)
    mid = 372 + 46 * np.sin(u * 8.2 + 0.6) * (0.25 + u) - 50 * u
    road = (np.abs(cv.x - mid) < 1.4 + 15 * u**1.5) & (cv.y >= 229)
    cv.put(road, rgb("d8c39a", "f2e2bc"), 0.9 - 0.5 * (np.abs(cv.x - mid) > 1.0 + 11.5 * u**1.5))
    for y, s in ((234, 0.3), (250, 0.5), (278, 0.95)):
        uu = (y - 226) / 100
        sky_art.gate(
            cv, (None, None, None, (176, 60, 56)), 372 + 46 * math.sin(uu * 8.2 + 0.6) * (0.25 + uu) - 50 * uu, y, s
        )
    fox(cv, 432, 262, 0.75, flip=True)


def world_front(cv: Canvas) -> None:
    """The mouth of the cave: a frame of rock, a ledge at its foot."""
    d = np.hypot((cv.x - 384) / 268, (cv.y - 214) / 172)
    rough = 0.05 * np.sin(cv.x / 23) + 0.04 * np.sin(cv.y / 17 + 1) + 0.03 * noise(cv.x / 13, cv.y / 13, 3)
    ledge = 282 + 5 * np.sin(cv.x / 41) + np.where(cv.x > 330, (cv.x - 330) * 0.5, 0)
    hollow = (d + rough < 1) & (cv.y < ledge)
    out = d + rough - 1
    edge = np.where(out < 0, cv.y - ledge, np.where(cv.y < ledge, out * 190, 999))
    rock(cv, ~hollow, EARTH, edge, 4, 46)
    grass = rgb("1c5a4a", "2f8460", "66b878")
    blade = 2 + 6 * noise(cv.x * 0.9, cv.x * 0, 5) * (noise(cv.x / 14, cv.x * 0, 6) > 0.3)
    rim = (cv.y >= ledge - blade) & (cv.y < ledge + 2) & (cv.x > 120) & (cv.x < 420) & (d + rough < 1.05)
    cv.put(rim, grass, 0.3 + 0.6 * noise(cv.x * 0.9, cv.x * 0, 7))
    for x, length in ((196, 70), (214, 46), (560, 58), (580, 34)):  # roots and creepers
        root = 214 - 172 * math.sqrt(max(0.0, 1 - ((x - 384) / 268) ** 2))
        pts = [(x + 4 * math.sin(k * 0.9 + x), root - 8 + length * k / 7) for k in range(8)]
        cv.limb(pts, [1.6 - 0.14 * k for k in range(8)], grass, 0.0, -0.2)
        for k in range(1, 7):
            cv.ball(pts[k][0] + (3 if k % 2 else -3), pts[k][1], 2.4, 1.6, grass, 0.2)
    shade = ((24, 18, 48), 0.2)
    person(cv, WIND_CLAN, 292, 284, 2.7, "stand", tint=shade)
    person(cv, CRYSTAL, 214, 286, 2.7, "stand", tint=shade)


# --- down to the sea --------------------------------------------------------------------
def fire_back(cv: Canvas) -> None:
    heaven(cv, ((0, (10, 12, 40)), (170, (24, 32, 78)), (280, (52, 60, 110)), (360, (70, 74, 120))))
    stars(cv, 220, 6)
    orb(cv, 566, 78, 26, (238, 236, 220), (150, 170, 220))
    cv.flat(cv.disc(576, 72, 22), (27, 34, 80))  # a crescent
    sky_art.mountain(cv, MOONLIT, 470, 132, 330, 230)
    for x, y, length, t in ((180, 236, 220, 9), (560, 224, 200, 8)):
        sky_art.mist(cv, MOONLIT, x, y, length, t)
    for i in range(22):  # the wood around the clearing
        k = float(noise(np.array(i), np.array(2), 7))
        sky_art.tree(cv, MOONLIT.near, i * 33 - 8 + 14 * k, 290, 2.6 + 1.8 * k, "pine", MOONLIT.bloom[1])
    air.glow(cv, 336, 268, 280, (255, 140, 60), 0.62, 1.4)


def fire_front(cv: Canvas) -> None:
    def top(x):
        return 290 + 3 * np.sin(x / 43)

    ground(cv, top, rgb("140f22", "241a30", "3a2638", "5c3a3e", "8a5a48"), 8, rgb("221a30", "4a3038", "7c5040"))
    warm = np.clip(1 - np.hypot(cv.x - 356, (cv.y - 292) * 2.2) / 230, 0, 1)
    cv.blend(cv.y >= top(cv.x) - 8, (255, 140, 60), np.floor(warm * 6) / 6 * 0.42)
    bark = rgb("1c1018", "3a2228", "6a4034", "a06848")
    cv.limb(((92, 294), (166, 291)), (8, 7), bark, 0.4)  # a log to sit on
    cv.limb(((566, 292), (640, 295)), (8, 9), bark, 0.4)
    for a, b in (((330, 296), (380, 286)), ((382, 297), (334, 285)), ((342, 299), (372, 298))):
        cv.limb((a, b), (3.4, 2.8), bark, 0.4)
    for x, half, tall, seed in ((345, 8, 34, 2), (368, 8, 38, 5), (356, 12, 58, 1), (357, 7, 32, 3)):
        flame(cv, x, 292, half, tall, seed, FIRE, seed)
    for i in range(11):  # stones around it
        x = 318 + i * 7.6
        cv.ball(x, 298 + 2.4 * math.sin(i / 10 * math.pi), 4.6, 3.2, rgb("2a2434", "4c4050", "7c6468", "b48a74"), 0.4)
    light = ((255, 150, 70), 0.14)
    person(cv, CRYSTAL, 128, 286, 2.7, "sit", tint=light)
    person(cv, WIND_CLAN, 226, 294, 2.7, "sit", tint=light)
    person(cv, HOMURA, 470, 295, 2.7, "kneel", flip=True, tint=light)
    person(cv, ONI, 600, 286, 2.7, "sit", flip=True, tint=light)


def shore_back(cv: Canvas) -> None:
    land(cv, lands.lagoon_sky, 480, -100, mirror=True)
    orb(cv, 566, 84, 30, (255, 252, 230), (255, 252, 214))
    land(cv, lands.lagoon_far, 96, 138)
    sea_tones = rgb("5fcfd8", "43b8d0", "2f9fc6", "2488b4", "1c74a2")
    m = cv.y >= 218
    cv.put(m, sea_tones, np.clip((cv.y - 218) / 110, 0, 0.99))
    cv.put(m & (cv.y < 219.4), rgb("c8f2ec"))
    row = np.floor((cv.y - 218) / 3.2)
    glitter = noise(np.floor(cv.x / (5 + row * 0.7) + row * 0.37), row, 6) > 0.955 - 0.05 * np.exp(
        -(((cv.x - 470) / 70) ** 2)
    )
    cv.put(m & glitter & (np.mod(cv.y - 218, 3.2) < 1.2), rgb("bdf0ea", "fffbe0"), 0.9 * (np.abs(cv.x - 470) < 90))
    # The gates of the road, one behind the other, out to where sea and sky meet
    for k, (x, foot, s) in enumerate(((494, 226, 0.3), (474, 236, 0.55), (440, 252, 0.95), (384, 280, 1.7))):
        haze = ((176, 226, 232), 0.5 - 0.15 * k)
        for i in range(round(26 * s)):  # its mirror image, broken by the waves
            y = foot + i * 1.5
            sway = 2.2 * s * math.sin(i * 1.3)
            for way in (-1, 1):
                px = x + way * 25 * s + sway
                cv.blend(
                    (np.abs(cv.x - px) < 3.2 * s) & (np.abs(cv.y - y) < 0.5), (132, 60, 72), 0.55 - 0.45 * i / (26 * s)
                )
        gate(cv, x, foot, s, haze)
        for way in (-1, 1):  # foam at its feet
            cv.put(cv.disc(x + way * 25 * s, foot, 8 * s, 1.5 * s), rgb("c8f2ec"))
    fox(cv, 578, 217, 0.62, flip=True)
    cv.put(cv.disc(576, 219, 15, 2.6), rgb("5a98a0", "8cc4bc"), 0.9 - 0.3 * (cv.y - 217))


def shore_front(cv: Canvas) -> None:
    beach = rgb("b98d64", "d6ae7c", "ecca96", "f8e2b6", "fff2d2")
    water = (
        292 - 34 * np.clip((330 - cv.x) / 330, 0, 1) ** 1.3 + 3 * np.sin(cv.x / 23) + np.clip(cv.x - 330, 0, 999) * 0.12
    )
    m = cv.y >= water
    cv.put(m, beach, 0.84 - (cv.y - water) / 90 + 0.1 * (noise(cv.x / 3, cv.y / 1.6, 3) > 0.93))
    for off, tone in ((0, 0.99), (4.5, 0.2)):  # the last wave, and the sand it wetted
        cv.put(m & (np.abs(cv.y - water - off) < 1.5), rgb("9c7858", "e6fbf6"), tone)
    leaf = rgb("1c5a4a", "2f8460", "66b878", "a4d888")
    cv.limb(((40, 300), (52, 220), (74, 150), (104, 96)), (7, 6, 5, 4), rgb("4a3436", "7a5648", "a87c5c"), 0.4)
    for turn, reach in ((-176, 66), (-150, 58), (-118, 46), (-80, 44), (-44, 60), (-12, 72)):  # a palm
        a = math.radians(turn)
        arc = [
            (104 + math.cos(a) * reach * u, 94 + math.sin(a) * reach * 0.6 * u + 52 * u * u)
            for u in np.linspace(0, 1, 9)
        ]
        cv.limb(arc, [4.6 * (1 - 0.8 * k / 8) + 0.6 for k in range(9)], leaf, 0.25)
        for k in range(2, 9):
            x, y = arc[k]
            cv.limb(((x, y), (x + 2, y + 10 - k * 0.6)), (1.5, 0.3), leaf, 0.0, -0.15)
    for x, y, look in ((300, 296, WIND_CLAN), (232, 288, CRYSTAL), (170, 296, HOMURA), (112, 302, ONI)):
        cv.blend(cv.disc(x - 4, y, 20, 2.6), (120, 80, 66), 0.4)
        person(cv, look, x, y, 2.5, "stand")


# --- into the desert ----------------------------------------------------------------------
def coast_back(cv: Canvas) -> None:
    heaven(cv, ((0, (8, 10, 40)), (150, (20, 34, 86)), (250, (48, 84, 142)), (360, (88, 134, 184))))
    stars(cv, 200, 9)
    orb(cv, 220, 128, 82, (240, 238, 220), (140, 176, 228))
    for x, y, r in ((192, 106, 14), (246, 150, 18), (252, 98, 9), (188, 160, 8)):
        cv.blend(cv.disc(x, y, r, r * 0.86), (208, 206, 196), 0.5)
    sea_tones = rgb("7fb0d4", "4f86b8", "34669e", "244e86", "1a3c70")
    m = cv.y >= 236
    cv.put(m, sea_tones, 0.16 + np.clip((cv.y - 236) / 90, 0, 0.8))
    cv.put(m & (cv.y < 237.4), rgb("a8d0e8"))
    row = np.floor((cv.y - 236) / 3)
    path = np.exp(-(((cv.x - 220) / (26 + (cv.y - 236) * 0.9)) ** 2))
    n = noise(np.floor(cv.x / (6 + row * 0.6) + row * 0.41), row, 3)
    cv.put(m & (n > 0.985 - 0.55 * path) & (np.mod(cv.y - 236, 3) < 1.4), rgb("8cc0e0", "f0f0dc"), 0.9 * (path > 0.4))
    for x, y, length, t in ((470, 206, 220, 8), (60, 222, 180, 7)):
        sky_art.mist(cv, MOONLIT, x, y, length, t)


def coast_front(cv: Canvas) -> None:
    stone = rgb("080a1c", "10152e", "1c2546", "2e3c66", "4e6494")
    beach = 292 + 5 * np.sin(cv.x / 53) - 10 * np.clip((cv.x - 380) / 300, 0, 1)
    sand = rgb("1c2444", "2c3860", "42527e", "6076a2", "8ea6c8")
    cv.put(cv.y >= beach, sand, 0.7 - (cv.y - beach) / 70 + 0.12 * (noise(cv.x / 3, cv.y / 1.6, 4) > 0.93))
    cv.put((cv.y >= beach) & (cv.y < beach + 1.6), sand, 0.95)
    # The cliff he stands on
    cliff = 214 + 5 * np.sin(cv.x / 17) + 3 * np.sin(cv.x / 7)
    face = 296 + 13 * np.sin(cv.y / 19) + 6 * np.sin(cv.y / 7) - 0.25 * (300 - cv.y)
    m = (cv.x < face) & (cv.y >= cliff)
    rock(cv, m, stone, np.minimum(face - cv.x, cv.y - cliff), 6, 34)
    person(cv, SHADOW, 236, 214, 3.0, "stand", tint=((30, 40, 90), 0.12))
    night = ((36, 58, 118), 0.32)
    for k in range(9):  # their steps
        x = 312 + k * 12
        cv.blend(cv.disc(x, 297 + 4 * (k % 2), 3.4, 1.1), (28, 36, 68), 0.6)
    for x, y, look in ((612, 294, WIND_CLAN), (554, 296, CRYSTAL), (496, 298, HOMURA), (438, 300, ONI)):
        cv.blend(cv.disc(x - 3, y, 19, 2.4), (20, 26, 54), 0.5)
        person(cv, look, x, y, 2.3, "walk", tint=night)


def stone_face(cv: Canvas, cx: float, foot: float, s: float, ramp, seed: int = 1) -> None:
    """The head of a king of stone, 100 px * `s` tall, up to its mouth in the sand."""
    x, y = (cv.x - cx) / s, (cv.y - foot) / s  # (0, 0): the middle of the chin line
    worn = 1.1 * np.sin(y / 5 + seed) + 0.7 * np.sin(x / 4 + seed)
    # The cloth of his crown, in folds, down both sides
    cloth = (np.abs(x) + worn * 0.5 < 34 + 12 * np.clip((y + 82) / 70, 0, 1)) & (y > -80 + 0.012 * x * x) & (y < 24)
    fold = np.mod(np.abs(x) * 0.35 + y, 9) < 4.5
    cv.put(cloth, ramp, 0.26 + 0.2 * (x / 46) + 0.16 * fold, 0.3)
    face = (np.abs(x) < 25 - 0.004 * np.clip(y + 30, 0, 99) ** 2) & (y > -62) & (y < 24)
    cv.put(face, ramp, 0.6 + 0.24 * x / 25 + 0.07 * (noise(cv.x / 9, cv.y / 9, seed) - 0.5), 0.45)
    band = (np.abs(x) < 34) & (y > -70 + 0.006 * x * x) & (y < -60 + 0.006 * x * x)
    cv.put(band, ramp, 0.82 - 0.35 * (np.mod(x, 7) < 1), 0.4)
    snake = (np.abs(x + 1.6 * np.sin(y / 5)) < 3.6 - 0.05 * np.abs(y + 78)) & (y > -94) & (y < -62)
    cv.put(snake, ramp, 0.8 + 0.1 * x, 0.4)
    for side in (-1, 1):
        ex = x - side * 11.5
        brow = (np.abs(ex) < 9.5) & (np.abs(y + 45 - 0.05 * ex * ex) < 2.6)
        cv.put(brow, ramp, 0.82, 0.25)
        eye = (np.abs(ex) / 8 + np.abs(y + 36) / 4.4) < 1
        cv.put(eye, ramp, 0.12)
        cv.put(eye & (np.abs(y + 38) < 1.6), ramp, 0.36)  # half shut
        ear = ((ex - side * 16.5) / 4.6) ** 2 + ((y + 34) / 10) ** 2 < 1
        cv.put(ear, ramp, 0.56, 0.3)
    nose = (np.abs(x) < 2.6 + 0.12 * (y + 44)) & (y > -44) & (y < -20)
    cv.put(nose, ramp, np.where(x > 0.6, 0.9, 0.4), 0.2)
    cv.put((np.abs(x) < 6) & (np.abs(y + 19.4) < 1.2), ramp, 0.16)
    mouth = (np.abs(x) / 11 + np.abs(y + 9) / 5) < 1
    cv.put(mouth, ramp, 0.78 - 0.34 * (y > -9), 0.2)
    cv.put(mouth & (np.abs(y + 9) < 0.8), ramp, 0.1)
    for x0, y0, bend in ((-14, -60, 1), (17, -40, -1)):  # cracks
        pts = [(cx + (x0 + bend * 3 * ((k * 7 + seed) % 3)) * s, foot + (y0 + k * 7) * s) for k in range(5)]
        cv.limb(pts, (0.9 * s, 0.8 * s, 0.7 * s, 0.5 * s, 0.3 * s), ramp[:2], 0.0, -0.2)


def kings_back(cv: Canvas) -> None:
    land(cv, lands.desert_sky, 480, 0, mirror=True)
    land(cv, lands.desert_far, 200, 92)
    haze = (232, 214, 196)
    stone_face(cv, 618, 238, 0.55, mix(rgb("7a5648", "a4765a", "c4946c", "dcb284", "f0d0a0"), haze, 0.45), 3)
    sand = rgb("c89a66", "d9b07a", "e8c78e", "f3dba6", "fdedc2")
    line = 236 + 9 * np.sin(cv.x / 63 + 1) + 4 * np.sin(cv.x / 27)
    gate(cv, 602, 268, 1.15, (haze, 0.22))  # the road's gate, half sunk
    cv.put(cv.y >= line, mix(sand, haze, 0.35), 0.9 - (cv.y - line) / 70)
    stone_face(cv, 468, 262, 1.78, rgb("7a5040", "a06c50", "c08a62", "dcac7c", "f4d0a0"), 5)
    dune = 262 + 14 * np.sin(cv.x / 78 + 2.6) + 5 * np.sin(cv.x / 31)
    m = cv.y >= dune
    cv.put(m, sand, 0.78 - (cv.y - dune) / 80)
    cv.put(m & (cv.y < dune + 1.6), sand, 0.99)
    fox(cv, 508, 128, 0.85, flip=True)


def kings_front(cv: Canvas) -> None:
    sand = rgb("a8764e", "c4925e", "dab078", "ecca92", "fbe6b8")

    def top(x):
        return 296 - 26 * np.exp(-(((x - 250) / 190) ** 2)) + 4 * np.sin(x / 47)

    line = top(cv.x)
    m = cv.y >= line
    crest = 250 + 60 * np.sin((cv.y - 262) / 30)
    cv.put(m, sand, np.where(cv.x > crest, 0.3, 0.72) - (cv.y - line) / 260)
    ripple = np.mod(cv.y - line - 0.1 * cv.x + 2.4 * np.sin(cv.x / 19), 10) < 1
    cv.put(m & ripple & (cv.x < crest) & (noise(cv.x / 23, cv.y / 9, 2) > 0.45), sand, 0.45)
    cv.put(m & (cv.y < line + 1.8), sand, 0.97)
    walkers = (WIND_CLAN, CRYSTAL, HOMURA, ONI, SHADOW)
    for i, look in enumerate(walkers):
        x = 356 - i * 64
        person(cv, look, x, float(top(np.array(float(x)))) + 2, 2.2, "walk")


# --- behind the old gate --------------------------------------------------------------------
def throne_back(cv: Canvas) -> None:
    heaven(
        cv,
        ((0, (58, 28, 78)), (110, (132, 46, 92)), (200, (226, 100, 80)), (280, (252, 170, 96)), (360, (255, 214, 140))),
    )
    orb(cv, 470, 196, 96, (255, 214, 130), (250, 150, 90))
    haze = rgb("b0566a", "c26a6c", "d68472", "e8a27c")
    for x, y, half in ((60, 178, 44), (142, 206, 26), (640, 190, 40)):
        d = np.abs(cv.x - x)
        cv.put(
            (d < half + 0.35 * (cv.y - y)) & (cv.y >= y + 2 * noise(cv.x / 9, cv.x * 0, 3)),
            haze,
            0.4 + 0.3 * (cv.x > x),
        )
    # The king on his throne, from the side: a mountain that was carved
    stone = rgb("2e1a3c", "44264a", "643854", "8a5060", "b8706a")
    x0, foot = 478, 300

    def at(x: float, y: float):
        return x0 + x, foot + y

    def block(points, tone):
        m = cv.poly([at(*p) for p in points])
        courses = np.mod(cv.y - foot, 22) < 1.2  # the joints between the courses
        joints = np.mod(cv.x + 17 * np.floor((cv.y - foot) / 22), 34) < 1.2
        cv.put(m, stone, tone + 0.08 * (cv.x > x0 + 60) - 0.14 * (courses | joints), 0.4)

    def limb(points, radii, bias=0.0):
        cv.limb([at(*p) for p in points], radii, stone, 0.4, bias)

    block([(34, -168), (44, -180), (88, -180), (98, -168), (104, 0), (28, 0)], 0.32)  # the throne
    block([(-40, -58), (100, -58), (104, 0), (-46, 0)], 0.3)
    block([(-104, -10), (-34, -10), (-34, 0), (-112, 0)], 0.42)
    limb(((20, -70), (-40, -74), (-52, -22), (-76, -17)), (17, 14, 11, 6.5))  # his legs, side by side
    limb(((16, -78), (18, -132)), (23, 25))
    limb(((16, -136), (17, -156)), (11, 10), -0.1)
    limb(((20, -142), (22, -104), (-26, -89), (-42, -88)), (13, 10, 8, 7), 0.06)  # a hand on his knee
    cloth = cv.poly([at(6, -196), at(28, -198), at(40, -146), at(22, -138), at(14, -160)])
    cv.put(cloth, stone, 0.34 + 0.2 * (np.mod(cv.y - 0.4 * cv.x, 8) < 4), 0.3)
    cv.ball(*at(4, -176), 17, 20, stone, 0.4)
    cv.put(cv.poly([at(-11, -180), at(-21, -168), at(-10, -166)]), stone, 0.62)
    cv.put(cv.poly([at(-13, -165), at(6, -161), at(2, -146), at(-7, -136)]), stone, 0.42, 0.4)  # his beard
    cv.flat(cv.box(x0 - 11, foot - 180, 9, 1.8), stone[0])  # the eye is shut
    points = [
        (-16, -186),
        (-19, -208),
        (-9, -198),
        (-2, -216),
        (6, -199),
        (17, -214),
        (21, -198),
        (29, -206),
        (25, -184),
    ]
    cv.put(cv.poly([at(*p) for p in points]), stone, 0.86 - 0.3 * (cv.y > foot - 191), 0.45)
    sand = rgb("7a3a56", "a4535e", "cc7a66", "eaa474", "ffcf90")
    line = 288 + 7 * np.sin(cv.x / 57 + 2) + 3 * np.sin(cv.x / 23)
    cv.put(cv.y >= line, sand, 0.8 - (cv.y - line) / 60)
    cv.put((cv.y >= line) & (cv.y < line + 1.4), sand, 0.99)


def throne_front(cv: Canvas) -> None:
    sand = rgb("4a2444", "6e3650", "9a525c", "c47866", "eca878")

    def top(x):
        return 299 + 4 * np.sin(x / 61 + 1)

    line = top(cv.x)
    cv.put(cv.y >= line, sand, 0.72 - (cv.y - line) / 80 + 0.1 * (noise(cv.x / 4, cv.y / 1.6, 4) > 0.94))
    cv.put((cv.y >= line) & (cv.y < line + 1.5), sand, 0.99)
    dusk = ((110, 40, 84), 0.26)
    person(cv, SHOGUN, 336, 300, 2.8, "kneel", tint=((120, 44, 80), 0.14))
    for x, look in ((264, WIND_CLAN), (214, CRYSTAL), (168, HOMURA), (124, ONI), (76, SHADOW)):
        person(cv, look, x, float(top(np.array(float(x)))) + 1, 2.2, "stand", tint=dusk)


RING = (344, 158, 104)  # the old gate: its middle and the radius of its opening


def ring_back(cv: Canvas) -> None:
    heaven(cv, ((0, (8, 8, 34)), (170, (22, 24, 72)), (270, (48, 44, 104)), (360, (84, 66, 122))))
    stars(cv, 260, 12)
    for k in range(5):  # the band of the Milky Way
        d = np.abs((cv.x - 340) * 0.5 + (cv.y - 120) * 0.9 + 20 * np.sin(cv.x / 60 + k))
        cv.blend(d < 74 - 14 * k, (96, 88, 168), 0.055)
    far = rgb("1c1a48", "262256", "322c66", "443a7a")
    for cx, peak, half in ((90, 196, 110), (560, 184, 130), (640, 214, 70)):  # pyramids, black against the sky
        t = (cv.y - peak) / (300 - peak)
        d = cv.x - cx
        cv.put((np.abs(d) < half * t) & (t >= 0), far, np.where(d > half * t * 0.2, 0.75, 0.2))
    x, y, r = RING
    d = np.hypot(cv.x - x, cv.y - y)
    air.glow(cv, x, y, 290, (232, 120, 78), 0.6, 1.2)
    # Another sky in it
    inside = lands.Scene(480, cv.scale)
    lands.mars_sky(inside)
    red = Canvas(BACK_W, H, cv.scale)
    red.rgb[:, : inside.rgb.shape[1]] = inside.rgb[: red.rgb.shape[0]]
    red.alpha[:] = 255
    view = Canvas(BACK_W, H, cv.scale)
    paste(view, red, 214, 16)
    land(view, lands.mars_far, 200, 84)
    hole = d < r + 2
    cv.rgb[hole] = view.rgb[hole]
    # The ring: blocks that fit without a gap, signs nobody can read on every other one
    a = np.arctan2(cv.y - y, cv.x - x) / math.tau * 28
    block, along = np.floor(a), np.mod(a, 1)
    stone = rgb("14122c", "241f44", "3a3160", "5a4a7c", "8a6c8c")
    band = (d >= r) & (d < r + 30 + 3 * (noise(block, block * 0, 3) > 0.6)) & (cv.y < 292)
    gone = (block == -11) & (d > r + 12)  # a piece is missing
    warm = np.clip(1 - (d - r) / 30, 0, 1)
    band &= ~gone
    cv.put(band, stone, 0.2 + 0.34 * noise(block, block * 0, 5) + 0.42 * warm**3)
    cv.put(band & ((along < 0.035) | (np.abs(d - r - 21) < 0.7)), stone[:1])
    cv.put(band & (d < r + 2), rgb("ffb878"), 0.5)
    for i in range(-14, 14, 2):
        mid = (i + 0.5) / 28 * math.tau
        sx, sy = x + (r + 11) * math.cos(mid), y + (r + 11) * math.sin(mid)
        if sy < 280:
            sign = [
                (cv.disc(sx, sy, 4) & ~cv.disc(sx, sy, 2.6)),
                cv.disc(sx, sy, 1.2),
                cv.box(sx - 4, sy - 0.7, 8, 1.4),
            ]
            cv.flat(sign[0] | sign[1 + (i // 2) % 2], (255, 170, 104))
    sand = rgb("2a2250", "3c2e62", "5c4474", "8c6480", "d8946e")
    line = 276 + 6 * np.sin(cv.x / 67) + 3 * np.sin(cv.x / 25)
    m = cv.y >= line
    near = np.exp(-(((cv.x - x) / 120) ** 2))
    cv.put(m, sand, 0.34 + 0.55 * near - (cv.y - line) / 130)
    cv.put(m & (cv.y < line + 1.5), sand, 0.6 + 0.4 * near)
    fox(cv, 470, 276, 0.95, flip=True)
    cv.blend(cv.disc(466, 268, 14, 12) & (cv.rgb.sum(axis=2) > 480), (70, 60, 130), 0.3)


def ring_front(cv: Canvas) -> None:
    sand = rgb("120f2a", "1e1840", "332654", "543c66", "94606a")

    def top(x):
        return 297 + 3 * np.sin(x / 51 + 2)

    line = top(cv.x)
    m = cv.y >= line
    near = np.exp(-(((cv.x - 364) / 130) ** 2))
    cv.put(m, sand, 0.3 + 0.5 * near - (cv.y - line) / 90)
    cv.put(m & (cv.y < line + 1.5), sand, 0.5 + 0.49 * near)
    shade = ((34, 20, 62), 0.42)
    crowd = (
        (364, WIND_CLAN, 2.5),
        (300, CRYSTAL, 2.4),
        (246, HOMURA, 2.4),
        (430, SHOGUN, 2.4),
        (188, ONI, 2.4),
        (132, SHADOW, 2.4),
    )
    for x, look, s in crowd:
        person(cv, look, x, float(top(np.array(float(x)))) + 3, s, "stand", flip=look is SHOGUN, tint=shade)


# --- back to where it began --------------------------------------------------------------------
def moons_back(cv: Canvas) -> None:
    land(cv, lands.mars_sky, 480, 0)
    land(cv, lands.mars_far, 200, 78)
    slabs = rgb("2c1a2e", "3c2438", "523042", "7c4650")
    for x, top, half, foot in (
        (92, 128, 13, 262),
        (150, 160, 10, 250),
        (398, 112, 15, 252),
        (512, 150, 11, 240),
        (640, 122, 14, 262),
    ):
        m = cv.box(x - half, top, 2 * half, foot - top)  # what somebody set up here
        cv.put(m, slabs, 0.3 + 0.36 * (cv.x > x + half * 0.5) + 0.05 * np.sin(cv.y / 9))
        cv.put(m & (cv.y < top + 1.6), slabs, 0.95)
    plain = rgb("a0503f", "b6634a", "cc7a58", "e39a6e")
    line = 246 + 7 * np.sin(cv.x / 83 + 2) + 3 * np.sin(cv.x / 29)
    m = cv.y >= line
    cv.put(m, plain, 0.7 - (cv.y - line) / 90)
    cv.put(m & (cv.y < line + 1.6), plain, 0.99)
    cv.flat(cv.disc(330, 62, 1.6), (190, 226, 255))  # a blue star: where they came from
    cv.flat(cv.box(325.6, 61.6, 9, 0.8) | cv.box(329.6, 57.6, 0.8, 9), (226, 242, 255))


def moons_front(cv: Canvas) -> None:
    red = rgb("4c2028", "6e2f2c", "8a3f36", "b25d46", "dc8a60")

    def top(x):
        return 296 - 8 * np.sin(x / 113 + 0.4) + 2.5 * np.sin(x / 31)

    line = top(cv.x)
    m = cv.y >= line
    cv.put(m, red, 0.6 - (cv.y - line) / 60 + 0.12 * (noise(cv.x / 5, cv.y / 2, 6) > 0.94))
    cv.put(m & (cv.y < line + 1.8), red, 0.98)
    for x, r in ((68, 5), (300, 3.4), (520, 6), (664, 4)):
        cv.ball(x, float(top(np.array(float(x)))) + 1, r, r * 0.7, red, 0.4)
    light = ((200, 104, 74), 0.1)
    walkers = (WIND_CLAN, CHROME, CRYSTAL, HOMURA, SHOGUN, ONI, SHADOW)
    for i, look in enumerate(walkers):
        x = 612 - i * 86
        cv.blend(m & cv.disc(x - 3, float(top(np.array(float(x)))) + 2, 18, 2.2), (60, 24, 34), 0.5)
        person(cv, look, x, float(top(np.array(float(x)))) + 2, 2.5, "walk", tint=light)


def abyss_back(cv: Canvas) -> None:
    level = 112  # the water's surface
    heaven(cv, ((0, (14, 12, 44)), (80, (40, 36, 88)), (112, (86, 78, 130)), (360, (86, 78, 130))))
    stars(cv, 90, 15)
    orb(cv, 548, 62, 17, (246, 238, 214), (170, 160, 210))
    water = np.floor((cv.y - level) / 13) * 13
    deep = ((0, (40, 104, 142)), (50, (24, 72, 116)), (120, (12, 40, 80)), (250, (6, 16, 42)))
    m = cv.y >= level + 1.2 * np.sin(cv.x / 13)
    color = np.dstack([np.interp(water, [d[0] for d in deep], [d[1][c] for d in deep]) for c in range(3)])
    cv.rgb[m] = color[m].astype(np.uint8)
    cv.put(m & (cv.y < level + 1.6 + 1.2 * np.sin(cv.x / 13)), rgb("a8dce4"))
    for x, w, k in ((470, 46, 0.08), (556, 60, 0.09), (400, 26, 0.07)):  # moonlight goes down, but not far
        d = cv.x - x + (cv.y - level) * 0.42
        for part, end in ((1.0, 90), (0.55, 130)):
            cv.blend(
                m & (np.abs(d) < w * part / 2 * (1 + (cv.y - level) / 260)) & (cv.y < level + end), (150, 214, 226), k
            )
    # What lies there, over a rock on the floor: a shape, a little paler than the dark
    dune = rgb("050e26", "091a38", "0f2a4c", "17406a")
    floor = 300 - 124 * np.exp(-(((cv.x - 404) / 72) ** 2)) - 7 * np.sin(cv.x / 41) - 4 * np.sin(cv.x / 17)
    rock(cv, cv.y >= floor, dune[:3], cv.y - floor, 11, 30)
    sleeper = Canvas(BACK_W, H, cv.scale)
    dragon(sleeper, 446, 232, 1.15)
    body = sleeper.alpha > 0
    cv.put(body, rgb("0f2c50", "14395e", "1a4a70", "246082", "347892"), 1.1 * sleeper.rgb.sum(axis=2) / 765 - 0.12)
    x, y = 446 - 164 * 1.15 - 9 * 1.15, 232 + 45 * 1.15 - 12 - 4 * 1.15  # its eye is shut
    cv.put(cv.disc(x, y, 4.2, 3.6), rgb("1b4c76"))
    cv.flat(cv.disc(x, y, 3.6, 2) & (cv.y > y + 0.4), (9, 26, 56))
    low = 302 - 5 * np.sin(cv.x / 71 + 1) - 3 * np.sin(cv.x / 23)
    cv.put(cv.y >= low, dune, 0.6 - (cv.y - low) / 20)


def abyss_front(cv: Canvas) -> None:
    stone = rgb("080818", "10122a", "1a1e40", "2a3260", "4a5890")
    # A stair that goes down into the water, as far as anybody can see
    stair = np.floor(np.clip((cv.x - 240) / 17, 0, 99))
    top = np.where(cv.x < 240, 88 + 2 * np.sin(cv.x / 19), 88 + 12 * (stair + 1))
    face = 240 - 0.3 * (cv.y - 88) + 9 * np.sin(cv.y / 15) + 5 * np.sin(cv.y / 6)
    under = top + 34 - 3 * stair + 4 * np.sin(cv.x / 9)
    m = (cv.y >= top) & ((cv.x < face) | (cv.y < under)) & (cv.x < 240 + 17 * 6)
    rock(cv, m, stone, np.where(cv.x < 240, np.minimum(cv.y - top, np.maximum(face - cv.x, 2)), cv.y - top), 7, 26)
    wet = m & (cv.y > 113)
    cv.blend(wet, (14, 46, 86), np.clip((cv.y - 113) / 150, 0, 0.8) * 0.9 + 0.1)
    night = ((30, 34, 84), 0.34)
    gate(cv, 212, 90, 0.86, ((24, 22, 60), 0.34))
    for i, look in enumerate((WIND_CLAN, CHROME, CRYSTAL, HOMURA, SHOGUN, ONI, SHADOW)):
        person(cv, look, 186 - i * 20, 90, 1.12, "stand", tint=night)
    fox(cv, 248, 101, 0.8)


# --- and on --------------------------------------------------------------------------------
STILL = 214  # the row where the still water begins


def still_back(cv: Canvas) -> None:
    """Night over water without a wave: every star is there twice."""
    sky = Canvas(BACK_W, H, cv.scale)
    heaven(sky, ((0, (10, 12, 42)), (110, (28, 34, 88)), (180, (74, 70, 132)), (STILL, (150, 116, 160))))
    stars(sky, 190, 21)
    orb(sky, 418, 132, 74, (246, 240, 220), (170, 160, 214))
    for x, y, r in ((394, 112, 12), (442, 152, 16), (446, 104, 8), (388, 160, 7)):
        sky.blend(sky.disc(x, y, r, r * 0.86), (214, 206, 198), 0.5)
    for x, y, length, t in ((150, 176, 220, 7), (566, 190, 200, 7)):
        sky_art.mist(sky, MOONLIT, x, y, length, t)
    paste(cv, sky, 0, 0)
    first = round(STILL * cv.scale)
    rows = np.arange(first, cv.rgb.shape[0])
    depth = (rows - first) / cv.scale
    sway = np.round((0.6 + depth * 0.035) * np.sin(depth * 1.1) * cv.scale).astype(int)
    columns = np.clip(np.arange(cv.rgb.shape[1])[None] + sway[:, None], 0, cv.rgb.shape[1] - 1)
    cv.rgb[rows] = sky.rgb[np.maximum(2 * first - 1 - rows, 0)[:, None], columns]
    water = cv.y >= STILL
    cv.blend(water, (30, 40, 96), np.clip(0.2 + (cv.y - STILL) / 260, 0, 0.6))
    cv.put(water & (cv.y < STILL + 1.2), rgb("d8c4dc"))


def mirrored(cv: Canvas, look: Look, x: float, y: float, s: float, pose: str, tint) -> None:
    """Somebody who stands in the still water, and their mirror image."""
    part = Canvas(round(80 * s), round(62 * s), cv.scale)
    person(part, look, 40 * s, 60 * s, s, pose, tint=tint)
    image = Canvas(round(80 * s), round(62 * s), cv.scale)
    image.rgb, image.alpha = part.rgb[::-1].copy(), part.alpha[::-1].copy()
    image.blend(image.alpha > 0, (58, 56, 118), 0.62)
    image.alpha[(image.y > 6 * s) & (np.mod(image.y, 7) < np.clip((image.y - 6 * s) / 16, 0, 3.4))] = 0
    paste(cv, image, x - 40 * s, y - 2 * s)
    for r in (10, 17) if s > 2 else (10,):  # rings around the feet
        ring = cv.disc(x, y - 0.6 * s, r * s, r * 0.17 * s) & ~cv.disc(x, y - 0.6 * s, r * s - 1.2, r * 0.17 * s - 0.7)
        cv.blend(ring & (cv.alpha > 0), (206, 196, 232), 0.5)
        cv.put(ring & (cv.alpha == 0), rgb("a89cc8", "d2c8e4"), 0.8 - 0.03 * r)
    paste(cv, part, x - 40 * s, y - 60 * s)


def still_front(cv: Canvas) -> None:
    night = ((44, 44, 104), 0.3)
    for i, look in enumerate((CHROME, CRYSTAL, HOMURA, SHOGUN, ONI, SHADOW)):
        mirrored(cv, look, 316 - i * 48, 244, 1.55, "walk", night)
    mirrored(cv, WIND_CLAN, 402, 268, 2.8, "walk", ((60, 60, 120), 0.12))
    mirrored(cv, KITSUNE, 506, 268, 2.8, "walk", ((60, 60, 120), 0.1))


def onward_back(cv: Canvas) -> None:
    """The road runs on from land to land, up into the morning."""
    heaven(cv, ((0, (112, 128, 182)), (140, (176, 166, 204)), (250, (240, 196, 200)), (360, (255, 224, 196))))
    orb(cv, 470, 150, 92, (255, 246, 226), (255, 220, 206))
    for x, y, length, t in ((110, 214, 240, 9), (610, 196, 220, 9)):
        sky_art.mist(cv, DAWN, x, y, length, t)
    sea(cv, DAWN, 226)

    def road(u):  # from the gate (0) to where nobody can see it any more (1)
        return 528 - 122 * np.sin(u * 7.6) * (1 - 0.5 * u) - 30 * u, 292 - 226 * u**0.62

    haze = rgb("8a7cac", "9c8ab6", "baa2c0", "7c6ea2")
    lands_ahead = ((92, 136, 46, "pyramid"), (214, 92, 27, "slabs"), (624, 118, 36, "flags"), (330, 62, 15, "pine"))
    for x, y, half, what in lands_ahead:
        k = 1 - half / 60  # the farther, the paler
        pale = mix(haze, (212, 188, 208), k)
        sky_art.island(cv, pale, x, y, half, half * 1.1, 20 + x)
        if what == "pyramid":
            peak = cv.poly([(x - 26, y + 1), (x + 22, y + 1), (x - 2, y - 26)])
            cv.put(peak, pale[:3], 0.2 + 0.6 * (cv.x > x - 2 + (cv.y - y + 26) * 0.2))
        elif what == "slabs":
            for dx, tall in ((-12, 15), (-1, 25), (10, 18)):
                cv.put(cv.box(x + dx - 2.2, y - tall, 4.4, tall + 1), pale[:3], 0.3)
        elif what == "flags":  # those they follow were here
            for dx in (-14, 8):
                cv.limb(((x + dx, y), (x + dx, y - 25)), (0.7, 0.6), pale[:2], 0.3)
                cloth = cv.poly([(x + dx, y - 25), (x + dx + 13, y - 24), (x + dx + 12, y - 18), (x + dx + 14, y - 12),
                                 (x + dx, y - 13)])  # fmt: skip
                cv.put(cloth, rgb("b84858", "d86468", "f08c80"), 0.55 + 0.24 * np.sin((cv.x - x - dx) * 0.7))
        else:
            sky_art.tree(cv, pale, x, y + 1, 0.55, what, DAWN.bloom[0])
    for u in np.linspace(1, 0, 900):
        x, y = road(u)
        r = 0.6 + 6 * (1 - u) ** 1.7
        cv.put(cv.disc(x, y, r * 2, r * 0.62), rgb("e8b49c", "ffe2b0", "fffaf0"), 0.95 - 0.5 * (np.abs(cv.x - x) > r))
    for u, s in ((0.93, 0.2), (0.78, 0.32), (0.55, 0.52), (0.27, 0.95)):
        x, y = road(u)
        sky_art.gate(cv, (None, None, None, (184, 84, 92)), float(x), float(y) + 1, 1.7 * s)


def onward_front(cv: Canvas) -> None:
    def top(x):
        return 288 + 8 * np.sin(x / 120 + 1.2) + 3 * np.sin(x / 31)

    part = Canvas(80, 72, cv.scale * 2)
    torii(part, 80, 72)
    paste(cv, part, 530 - 80, float(top(np.array(530.0))) - 72 * 2 + 5)
    cv.blend(cv.alpha > 0, (120, 84, 116), 0.16)
    ground(cv, top, rgb("241c38", "3a2e50", "54426a", "76608a", "a088a8"), 6, rgb("3a3054", "5a4c74", "8a78a0"))
    dawn = ((150, 110, 150), 0.12)
    for i, look in enumerate((WIND_CLAN, KITSUNE, CHROME, CRYSTAL, HOMURA, SHOGUN, ONI, SHADOW)):
        x = 400 - i * 45
        person(cv, look, x, float(top(np.array(float(x)))) + 1, 2.2, "stand", tint=dawn)


SCENES = {
    "daylight": ((climb_back, climb_front), (world_back, world_front)),
    "shore": ((fire_back, fire_front), (shore_back, shore_front)),
    "sand": ((coast_back, coast_front), (kings_back, kings_front)),
    "red_sky": ((throne_back, throne_front), (ring_back, ring_front)),
    "deep": ((moons_back, moons_front), (abyss_back, abyss_front)),
    "fox": ((still_back, still_front),),
    "onward": ((onward_back, onward_front),),
}


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--only", nargs="*", choices=SCENES, help="these ways alone")
    ap.add_argument("--preview", help="write all pictures on one sheet, too")
    args = ap.parse_args()
    paint({scene: SCENES[scene] for scene in args.only or SCENES}, args.preview)


if __name__ == "__main__":
    main()
