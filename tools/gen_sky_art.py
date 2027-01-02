"""The skies over the clouds: a clear day over the Sky Islands, the dusk in which
the Gatekeeper waits, and the evening over the Fire Mountain.

Each is a background (640x480, the renderer shows its top 640x360) and four
strips that scroll behind the level at a fraction of the camera's speed
(scripts/atmosphere.py), 640 px wide and tileable:

    0  a great mountain among lower ones and small islands, pale from the haze;
       over the Fire Mountain it burns
    1  a sea of clouds, its towers far off and the banks before them
    2  nearer islands with a pagoda, a shrine gate, pines and cherry trees
    3  the nearest clouds of the sea

The clouds, wisps and haze come from tools/art_air.py. Everything is drawn at
two densities (tools/art_canvas.py).

Usage:
    python tools/gen_sky_art.py [--preview PATH]
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, replace

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools import art_air as air  # noqa: E402
from tools.art_canvas import HIGH, LOW, Canvas, noise, save  # noqa: E402

W = 640


@dataclass(frozen=True)
class Sky:
    name: str
    background: str
    stops: tuple  # (y, color) from the top down
    streak: tuple  # the wisps high up
    sun: tuple  # x, y, radius, color, halo color
    side: int  # where the light comes from: 1 the right, -1 the left
    mountain: tuple  # dark to light
    snow: tuple
    mist: tuple  # deep to bright
    far: tuple  # an island's colors: rock dark, rock, grass, what stands on it
    near: tuple
    bloom: tuple  # the crowns of cherry trees, far and near
    sea: tuple  # the banks of clouds: back dark to light, front dark to light
    haze: tuple  # the air at the foot of the clouds, back and front


DAY = Sky(
    "sky",
    "background-big.png",
    (
        (0, (18, 146, 226)),
        (150, (62, 184, 240)),
        (260, (128, 216, 248)),
        (330, (196, 238, 252)),
        (360, (214, 244, 253)),
    ),
    (255, 255, 255),
    (546, 78, 22, (255, 252, 238), (255, 250, 224)),
    1,
    ((86, 164, 224), (106, 182, 234), (130, 200, 242), (156, 216, 248)),
    ((186, 222, 246), (222, 241, 252), (246, 252, 255)),
    ((164, 218, 245), (196, 233, 250), (232, 247, 254)),
    ((78, 154, 214), (96, 172, 226), (122, 204, 222), (70, 146, 206)),
    ((34, 100, 168), (50, 124, 190), (84, 182, 162), (34, 92, 156)),
    ((198, 190, 230), (230, 160, 196)),
    ((158, 214, 243), (182, 226, 247), (232, 247, 254), (126, 192, 238), (160, 214, 246), (246, 252, 255)),
    ((206, 239, 252), (180, 221, 247)),
)
DUSK = Sky(
    "dusk",
    "background-dusk.png",
    (
        (0, (34, 22, 62)),
        (90, (74, 32, 84)),
        (170, (150, 46, 88)),
        (235, (222, 84, 78)),
        (300, (250, 146, 84)),
        (360, (255, 196, 120)),
    ),
    (250, 150, 120),
    (320, 158, 56, (255, 92, 70), (255, 120, 84)),
    -1,
    ((84, 32, 84), (104, 40, 92), (128, 50, 98), (160, 64, 100)),
    ((206, 100, 112), (240, 142, 126), (255, 186, 146)),
    ((176, 66, 92), (226, 104, 98), (255, 160, 116)),
    ((86, 34, 88), (102, 42, 94), (142, 58, 98), (80, 32, 84)),
    ((38, 20, 60), (52, 28, 72), (92, 42, 84), (40, 20, 60)),
    ((190, 78, 112), (150, 54, 96)),
    ((158, 58, 94), (186, 74, 96), (255, 170, 118), (88, 36, 84), (122, 48, 90), (236, 120, 104)),
    ((226, 108, 94), (120, 46, 88)),
)
# The same evening, an hour later: the sun lies deeper and redder behind the burning mountain
FIRE = replace(
    DUSK,
    name="fire",
    background="background-fire.png",
    stops=(
        (0, (40, 18, 54)),
        (80, (84, 28, 70)),
        (160, (164, 44, 66)),
        (225, (230, 82, 58)),
        (295, (252, 142, 66)),
        (360, (255, 192, 98)),
    ),
    sun=(214, 176, 60, (255, 84, 56), (255, 132, 70)),
    mountain=((48, 18, 52), (64, 24, 58), (88, 32, 62), (124, 44, 64)),
    haze=((232, 104, 76), (124, 42, 70)),
)
LAVA = ((196, 40, 34), (244, 92, 36), (255, 168, 62), (255, 236, 156))  # cool to hot


def wrap(cv: Canvas, cx: float) -> np.ndarray:
    """Distance to `cx` across, the short way round the strip."""
    return (cv.x - cx + W / 2) % W - W / 2


def ridge(cv: Canvas, seed: int, cell: float) -> np.ndarray:
    """A jagged line, one value per column, 0..1."""
    u = cv.x / cell
    a, b = noise(u, u * 0, seed), noise(u + 1, u * 0, seed)
    k = u % 1
    return a + (b - a) * k


def mountain(cv: Canvas, sky: Sky, cx: float, peak: float, base: float, half: float) -> None:
    """A lone volcano, its slopes sweeping out, snow on its top, its foot in the haze."""
    d = np.abs(wrap(cv, cx)) / half
    flat = 0.045  # the crater
    line = peak + (base - peak) * np.clip((d - flat) / (1 - flat), 0, 1) ** 0.74
    line = line + 1.6 * (ridge(cv, 3, 5) - 0.5) * (d < flat * 2) + 3 * (ridge(cv, 4, 13) - 0.5) * np.clip(d * 3, 0, 1)
    m = (cv.y >= line) & (cv.y < base) & (d < 1)
    toward = wrap(cv, cx) * sky.side > 3 * np.sin((cv.y - peak) / 9) * np.clip((cv.y - peak) / 40, 0, 1)
    folds = ridge(cv, 9, 11) * 0.5 + ridge(cv, 10, 4) * 0.25
    fold = np.sin((wrap(cv, cx) / np.maximum(cv.y - peak + 14, 1)) * 34 + folds * 5)
    cv.put(m, sky.mountain, np.where(toward, 0.68, 0.24) + 0.15 * fold)
    reach = peak + (base - peak) * (0.14 + 0.09 * ridge(cv, 21, 7) + 0.05 * ridge(cv, 22, 3)) + 10 * d
    snow = m & (cv.y < reach)
    cv.put(snow, sky.snow, np.where(toward, 0.86, 0.3) + 0.12 * fold)
    tongues = m & (cv.y >= reach) & (cv.y < reach + (base - peak) * 0.08) & (fold > 0.55)
    cv.put(tongues, sky.snow, np.where(toward, 0.5, 0.1))
    air.haze(cv, base - (base - peak) * 0.62, base, sky.haze[0], 0.86, m)


def volcano(cv: Canvas, sky: Sky, cx: float, peak: float, base: float, half: float) -> None:
    """The Fire Mountain: a broken crater full of light, and its fire running down the slopes."""
    x = wrap(cv, cx)
    d = np.abs(x) / half
    flat = 0.13  # the crater
    lip = 9 * np.clip(1 - np.abs(x + 4) / (half * flat), 0, 1) ** 0.6 + 4 * (x > 6) * (d < flat)
    line = peak + (base - peak) * np.clip((d - flat) / (1 - flat), 0, 1) ** 0.72
    rough = 2.4 * (ridge(cv, 3, 6) - 0.5) + 4 * (ridge(cv, 4, 15) - 0.5) * np.clip(d * 3, 0, 1)
    line = line + lip + rough
    m = (cv.y >= line) & (cv.y < base) & (d < 1)
    down = np.maximum(cv.y - peak, 0)
    toward = x * sky.side > 4 * np.sin(down / 11)
    fold = np.sin((x / (down + 16)) * 30 + ridge(cv, 9, 12) * 3)
    cv.put(m, sky.mountain, np.where(toward, 0.66, 0.2) + 0.15 * fold)
    # The light of the crater on the rock around it, then the streams: from the rim they
    # find their way down the folds, wide at the top, and cool as they go
    near = np.hypot(x / 1.5, cv.y - peak - 6)
    air.blend(cv, m & (near < 44), LAVA[1], 0.55 * np.clip(1 - near / 44, 0, 1) ** 1.4)
    for start, lean, long, wide, seed in (
        (-13, -0.62, 132, 3.4, 1),
        (4, 0.1, 156, 4.2, 2),
        (16, 0.74, 104, 3.0, 3),
        (-5, -0.24, 84, 2.4, 4),
    ):
        k = down / long
        path = start + lean * down + 7 * (air.wander(cv.y * 2, 26, 70 + seed) - 0.5) * np.clip(k * 4, 0, 1)
        off = np.abs(x - path)
        body = wide * (1.15 - 0.8 * np.clip(k, 0, 1)) * (0.75 + 0.5 * air.wander(cv.y * 2, 9, 80 + seed))
        on = m & (k < 1)
        air.blend(cv, on & (off < body * 3.2), LAVA[0], 0.5 * (1 - np.clip(k, 0, 1)))
        cv.put(on & (off < body), LAVA, 0.95 - 0.85 * np.clip(k, 0, 1) - 0.35 * off / body)
    rim = m & (cv.y < line + 2.2) & (d < flat * 1.15)
    cv.put(rim, LAVA, 0.95)
    air.haze(cv, base - (base - peak) * 0.6, base, sky.haze[0], 0.86, m)


def smoke(cv: Canvas, cx: float, peak: float) -> None:
    """What rises from the crater: lit from below, and torn off to one side by the wind."""
    lit = ((132, 40, 62), (186, 60, 62), (238, 108, 64), (255, 176, 96))
    dull = ((66, 24, 60), (78, 28, 62), (98, 34, 64), (130, 46, 66))
    rng = np.random.default_rng(8)
    puffs = []
    for i in range(27):
        k = i / 26
        x, y, r = cx - 1 - 150 * k**1.35, peak + 5 - 56 * k**0.6, 5 + 15 * k**0.8
        for _ in range(3):
            a, out = rng.uniform(0, 2 * np.pi), r * rng.uniform(0.2, 0.62)
            puffs.append((x + out * np.cos(a), y + out * 0.72 * np.sin(a), r * rng.uniform(0.5, 0.78)))
    along = np.clip(-wrap(cv, cx) / 150, 0, 1)
    tones = [between(lit, dull, k) for k in (0.0, 0.3, 0.6, 0.85, 1.0)]
    for n in range(4):  # the dark body first, then each lighter tone a little nearer to the fire
        on = np.zeros(cv.x.shape, bool)
        for x, y, r in puffs:
            on |= np.hypot(wrap(cv, x), cv.y - y) < r
        for x, y, r in puffs if n else ():
            on &= ~((np.hypot(wrap(cv, x + r * 0.1 * n), cv.y - y + r * (0.62 - 0.13 * n)) < r * (1.1 - 0.02 * n)))
        for part, ramp4 in enumerate(tones):
            edge = along * 5 + 0.5 * (air.wander(cv.y * 3, 12, 91) - 0.5)
            cv.put(on & (np.clip(np.floor(edge), 0, 4) == part), (ramp4[n],))


def range_of(cv: Canvas, sky: Sky, seed: int, top: float, base: float, share: float) -> None:
    """Lower mountains around it, paler still."""
    line = top + (base - top) * (1 - air.wander(cv.x, 64, seed) * 0.75 - air.wander(cv.x, 21, seed + 1) * 0.2)
    m = (cv.y >= line) & (cv.y < base)
    slope = np.roll(line, 2, axis=1) - np.roll(line, -2, axis=1)
    cv.put(m, sky.mountain, 0.5 + 0.2 * np.sign(slope) * sky.side + 0.14 * (air.wander(cv.x, 7, seed + 2) - 0.5))
    air.blend(cv, m, sky.haze[0], share)
    air.haze(cv, top, base, sky.haze[0], 0.8, m)


def mist(cv: Canvas, sky: Sky, cx: float, y: float, length: float, thick: float) -> None:
    """A veil of mist, drawn out by the wind."""
    air.streak(cv, cx, y, length, thick, sky.mist, round(cx + y))


def island(cv: Canvas, colors, cx: float, top: float, half: float, depth: float, seed: int, side: int = 1) -> None:
    """A piece of land that floats: grass on a broad head, rock that tapers off in
    teeth below, lit on the `side` of the sun."""
    dark, rock, grass, _ = colors
    d = wrap(cv, cx) / half
    rng = np.random.default_rng(seed)
    deep = np.full(cv.x.shape, -99.0)
    tone = np.zeros(cv.x.shape)
    n = 6 if half > 60 else 5
    for i in rng.permutation(n):  # the teeth, long ones in the middle
        at = ((i + 0.5) / n * 2 - 1) * 0.86 + rng.uniform(-0.06, 0.06)
        wide = 2.1 / n * rng.uniform(0.95, 1.35)
        long = depth * (1.1 - abs(at) ** 1.3 * 0.95) * rng.uniform(0.7, 1.08)
        u = (d - at) / wide + 0.12 * (ridge(cv, seed + 7 + i, 6) - 0.5)
        reach = long * np.clip(1 - np.abs(u) ** rng.uniform(1.15, 1.5), 0, 1)
        front = reach > deep
        deep = np.where(front, reach, deep)
        edge = 0.16 * side + 0.1 * np.sin((cv.y - top) / depth * 9 + i)
        tone = np.where(front, 0.42 + 0.27 * np.sign(u + edge) * side + 0.12 * at * side, tone)
    deep = np.maximum(deep, depth * 0.24 * np.clip(1 - np.abs(d) ** 3, 0, 1)) + 1.4 * ridge(cv, seed + 1, 3.4)
    upper = top + 1.5 * (np.abs(d) > 0.9)
    down = cv.y - top
    m = (np.abs(d) <= 1) & (cv.y >= upper) & (cv.y < np.maximum(top + 3 + deep, top + 4))
    pale = tuple(round(a + (b - a) * 0.18 + 10) for a, b in zip(rock, grass))
    black = tuple(round(c * 0.82) for c in dark)
    ledge = np.mod(down + 3 * ridge(cv, seed + 4, 17), depth * 0.3) < max(1.0, depth * 0.03)
    cv.put(m, (black, dark, rock, pale), tone + 0.1 - 0.16 * ledge - 0.16 * np.clip(down / depth, 0, 1))
    cv.put(m & (down < depth * 0.12 + 2.4 * ridge(cv, seed + 5, 5)), (black, dark), 0.6)
    turf = m & (cv.y < upper + 2.6 + 2.0 * ridge(cv, seed + 3, 3) * np.clip(half / 40, 0.6, 1.6))
    cv.put(turf, (grass,))
    bright = tuple(round(c + (255 - c) * 0.22) for c in grass)
    cv.put(turf & (cv.y < upper + 1.1), (bright,))


def pagoda(cv: Canvas, colors, cx: float, ground: float, floors: int, s: float) -> None:
    """A tower of roofs, each a little smaller, a spire on top."""
    dark, light, wood = colors[3], colors[2], colors[1]
    y = ground
    for f in range(floors):
        w = (12 - f * 1.5) * s
        body = 5.4 * s
        inside = np.abs(wrap(cv, cx)) < w * 0.42
        cv.put(inside & (cv.y >= y - body) & (cv.y < y), (dark, wood), 0.2 + 0.7 * ((cv.x / (2 * s)) % 1 > 0.45))
        y -= body
        u = np.abs(wrap(cv, cx)) / w
        eave = y + 1.4 * s - 2.6 * s * u**3
        roof = (u <= 1) & (cv.y < eave) & (cv.y >= y - 3.4 * s * np.clip(1.15 - u, 0, 1) - 0.4 - 2.6 * s * u**3)
        cv.put(roof, (dark,))
        cv.put(roof & (cv.y > eave - max(0.9, 0.7 / cv.scale)), (light,))
        y -= 2.6 * s
    cv.put((np.abs(wrap(cv, cx)) < max(0.55 * s + 0.2, 0.5 / cv.scale)) & (cv.y >= y - 9 * s) & (cv.y < y), (dark,))
    for k in (2.5, 4.5, 6.5):
        if cv.scale >= 1:
            cv.put((np.abs(wrap(cv, cx)) < 1.5 * s) & (np.abs(cv.y - (y - k * s)) < 0.4 * s), (dark,))


def gate(cv: Canvas, colors, cx: float, ground: float, s: float) -> None:
    dark = colors[3]
    x = wrap(cv, cx)
    y0 = ground - 17 * s
    half = max(0.95 * s, 0.5 / cv.scale)  # never thinner than a pixel
    posts = (np.abs(np.abs(x) - 6.5 * s) < half) & (cv.y >= y0) & (cv.y < ground)
    tie = (np.abs(x) < 9 * s) & (cv.y >= y0 + 4.6 * s) & (cv.y < y0 + 4.6 * s + max(1.6 * s, 1 / cv.scale))
    lift = 2.4 * s * (np.abs(x) / (12 * s)) ** 2.4
    lintel = (
        (np.abs(x) < 12 * s)
        & (cv.y + lift >= y0 - 1.6 * s)
        & (cv.y + lift < y0 - 1.6 * s + max(3.2 * s, 1.5 / cv.scale))
    )
    cv.put(posts | tie | lintel, (dark,))


def tree(cv: Canvas, colors, cx: float, ground: float, s: float, kind: str, bloom) -> None:
    dark = colors[3]
    x = wrap(cv, cx)
    lean = 3 * s * np.clip((ground - cv.y) / (12 * s), 0, 1) ** 2
    cv.put((np.abs(x - lean) < max(0.95 * s, 0.5 / cv.scale)) & (cv.y >= ground - 12 * s) & (cv.y < ground), (dark,))
    if kind == "pine":  # flat cushions of needles, one above the other
        cushions = ((2, 9, 7, 2.2), (6, 12.5, 6, 2.2), (-1, 15.5, 5.5, 2.2), (4, 18.5, 4, 1.9))
        for dx, up, rx, ry in cushions:
            m = (((x - dx * s) / (rx * s)) ** 2 + ((cv.y - ground + up * s) / (ry * s)) ** 2 <= 1) & (
                cv.y < ground - (up - ry * 0.55) * s
            )
            cv.put(m, (dark, colors[1]), 0.3 + 0.5 * (cv.y < ground - up * s))
    else:
        for dx, up, r in ((-3, 12, 5), (4, 12.5, 5.4), (0.5, 16, 5.4), (8, 11, 3.4)):
            d = np.hypot(x - dx * s, cv.y - ground + up * s)
            cv.put(
                d < r * s,
                (tuple(round(c * 0.86) for c in bloom), bloom),
                0.75 - 0.5 * (cv.y > ground - up * s + r * 0.3),
            )


def strip_far(cv: Canvas, sky: Sky) -> None:
    range_of(cv, sky, 41, 206, 300, 0.42)
    if sky is FIRE:
        smoke(cv, 400, 86)
        volcano(cv, sky, 400, 86, 300, 262)
    else:
        mountain(cv, sky, 400, 112, 300, 236)
    range_of(cv, sky, 51, 238, 300, 0.2)
    for cx, y, length, thick in ((300, 222, 170, 10), (486, 206, 130, 9), (404, 246, 230, 12), (90, 240, 190, 10)):
        mist(cv, sky, cx, y, length, thick)
    for i, (cx, top, half, what) in enumerate(
        ((44, 92, 30, "pine"), (186, 46, 22, ""), (250, 118, 26, "gate"), (590, 128, 28, "cherry"))
    ):
        island(cv, sky.far, cx, top, half, half * 1.05, 30 + i * 5, sky.side)
        if what == "gate":
            gate(cv, sky.far, cx, top + 1, 0.62)
        elif what:
            tree(cv, sky.far, cx - 4, top + 1, 0.72, what, sky.bloom[0])
    mist(cv, sky, 142, 136, 120, 7)


def strip_near(cv: Canvas, sky: Sky) -> None:
    for i, (cx, top, half) in enumerate(((96, 112, 48), (330, 64, 38), (548, 132, 44))):
        island(cv, sky.near, cx, top, half, half * 1.05, 60 + i * 5, sky.side)
    pagoda(cv, sky.near, 84, 113, 5, 1.0)
    tree(cv, sky.near, 118, 113, 1.0, "cherry", sky.bloom[1])
    tree(cv, sky.near, 58, 114, 0.8, "pine", sky.bloom[1])
    gate(cv, sky.near, 322, 65, 1.0)
    tree(cv, sky.near, 350, 65, 0.9, "pine", sky.bloom[1])
    tree(cv, sky.near, 566, 133, 1.0, "cherry", sky.bloom[1])
    tree(cv, sky.near, 526, 133, 1.0, "pine", sky.bloom[1])


def ramp(dark, body, light) -> list:
    """The four tones of a bank from its three colors."""
    return [dark, body, tuple(round(a + (b - a) * 0.62) for a, b in zip(body, light)), light]


def between(a, b, t: float) -> list:
    return [tuple(round(p + (q - p) * t) for p, q in zip(c, d)) for c, d in zip(a, b)]


def strip_sea(cv: Canvas, sky: Sky) -> None:
    """The sea of clouds: towers far off, sunk in the haze, and two banks before them."""
    back, front = ramp(*sky.sea[:3]), ramp(*sky.sea[3:])
    pale = [tuple(round(a + (b - a) * 0.36) for a, b in zip(c, sky.haze[0])) for c in back]
    air.bank(cv, 4, 82, 150, 58, 11, pale, sky.haze[0], 0.92, sky.side)
    air.bank(cv, 5, 92, 96, 20, 9, back, sky.haze[0], 0.85, sky.side)
    air.bank(cv, 7, 110, 160, 34, 15, between(back, front, 0.5), *mid(sky), sky.side)
    cv.put(cv.y >= 144, (mid(sky)[0],))


def mid(sky: Sky) -> tuple:
    """The air between the two banks, and how much of it lies there."""
    return tuple(round((a + b) / 2) for a, b in zip(*sky.haze)), 0.78


def strip_front(cv: Canvas, sky: Sky) -> None:
    """The nearest clouds."""
    air.bank(cv, 12, 58, 230, 40, 22, ramp(*sky.sea[3:]), sky.haze[1], 0.85, sky.side, 40, 1)
    cv.put(cv.y >= 104, (sky.haze[1],))


def background(cv: Canvas, sky: Sky) -> None:
    """The open sky, wisps high up in it, and the sun."""
    air.gradient(cv, sky.stops)
    sx, sy, r, color, halo = sky.sun
    if sky is DAY:
        air.glow(cv, sx, sy, 320, halo, 0.5)
        air.glow(cv, sx, sy, r * 2.4, halo, 0.6, 1.0, 5)
    else:
        air.glow(cv, sx, sy, 300, halo, 0.62, 1.6)
        air.glow(cv, sx, sy, r * 1.7, halo, 0.5, 1.0, 5)
    disc = np.hypot(cv.x - sx, cv.y - sy) <= r
    cv.put(disc, (color,))
    if sky is not DAY:  # lighter toward its foot, with bars of cloud across it
        down = np.floor((cv.y - sy + r) / 4) * 4 / (2 * r)
        air.blend(cv, disc, (255, 206, 124), np.clip(down, 0, 1) * 0.92)
        dark = (112, 40, 88)
        for x, y, length, thick, share in ((372, 138, 190, 7, 0.7), (268, 188, 210, 9, 0.62), (352, 206, 150, 6, 0.6),
                                           (150, 74, 230, 9, 0.5), (520, 50, 230, 8, 0.5), (40, 142, 180, 7, 0.5),
                                           (590, 170, 170, 7, 0.5)):  # fmt: skip
            air.wisp(cv, x, y, length, thick, dark, share, round(x + y))
    else:
        for x, y, length, thick, share in ((170, 58, 260, 9, 0.34), (396, 34, 190, 6, 0.28), (60, 128, 220, 7, 0.3),
                                           (330, 150, 190, 6, 0.24), (560, 172, 240, 8, 0.36)):  # fmt: skip
            air.wisp(cv, x, y, length, thick, sky.streak, share, round(x + y))


STRIPS = ((300, strip_far), (220, strip_sea), (240, strip_near), (120, strip_front))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--preview", help="write the skies as they stand behind a level")
    args = ap.parse_args()
    for sky in (DAY, DUSK, FIRE):
        for root, scale in ((LOW, 1), (HIGH, 2)):
            cv = Canvas(W, 480, scale)
            background(cv, sky)
            cv.image().convert("RGB").save(os.path.join(root, sky.background), optimize=True)
        for i, (h, draw) in enumerate(STRIPS):
            path = f"parallax/{sky.name}/{i}.png"
            save(path, W, h, lambda cv, d=draw, s=sky: d(cv, s))
            # The coarse one is as coarse as the other worlds' (gen_backdrops.py): blocks of 2x2 px
            blocks = Canvas(W, h, 0.5)
            draw(blocks, sky)
            blocks.image().resize((W, h), 0).save(os.path.join(LOW, path), optimize=True)
    if args.preview:
        from scripts.atmosphere import WORLDS

        sheet = Image.new("RGB", (1280, 2160))
        for n, sky in enumerate((DAY, DUSK, FIRE)):
            bg = Image.open(os.path.join(HIGH, sky.background)).crop((0, 0, 1280, 720))
            for i, layer in enumerate(WORLDS[sky.name]["layers"]):
                strip = Image.open(os.path.join(HIGH, f"parallax/{sky.name}/{i}.png"))
                bg.paste(strip, (0, int(layer["y"]) * 2), strip)
            sheet.paste(bg, (0, 720 * n))
        sheet.save(args.preview)
    print("skies drawn")


if __name__ == "__main__":
    main()
