"""The skies of the first chapter: a clear day over the Sky Islands, and the
dusk in which the Gatekeeper waits.

Each is a background (640x480, the renderer shows its top 640x360) and three
strips that scroll behind the level at a fraction of the camera's speed
(scripts/atmosphere.py), 640 px wide and tileable:

    0  a great mountain and small islands, pale from the haze
    1  a sea of clouds, two banks of it
    2  nearer islands with a pagoda, a shrine gate, pines and cherry trees

The mist lies in long bands with round ends, as in Japanese prints. The strips
are drawn at two densities (tools/art_canvas.py).

Usage:
    python tools/gen_sky_art.py [--preview PATH]
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from dataclasses import dataclass

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools.art_canvas import LOW, Canvas, noise, save  # noqa: E402

W = 640


@dataclass(frozen=True)
class Sky:
    name: str
    background: str
    stops: tuple  # (y, color) from the top down
    streak: tuple
    sun: tuple  # x, y, radius, color, halo color
    mountain: tuple  # dark to light
    snow: tuple
    mist: tuple  # deep to bright
    far: tuple  # an island's colors: rock dark, rock, grass, what stands on it
    near: tuple
    bloom: tuple  # the crowns of cherry trees, far and near
    sea: tuple  # the banks of clouds: back dark to light, front dark to light


DAY = Sky(
    "sky",
    "background-big.png",
    ((0, (16, 168, 236)), (360, (120, 226, 250))),
    (200, 248, 255),
    (132, 92, 24, (255, 250, 232), (166, 232, 250)),
    ((74, 160, 224), (92, 176, 232), (112, 190, 238)),
    ((196, 230, 248), (226, 244, 252), (244, 252, 255)),
    ((132, 214, 245), (156, 226, 249), (190, 240, 253)),
    ((58, 146, 212), (72, 162, 222), (100, 194, 226), (54, 142, 208)),
    ((34, 102, 170), (46, 122, 188), (78, 176, 168), (38, 104, 168)),
    ((190, 188, 230), (222, 158, 196)),
    ((176, 228, 246), (200, 240, 252), (232, 251, 255), (206, 240, 252), (228, 249, 255), (252, 255, 255)),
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
    (320, 158, 56, (255, 92, 70), (232, 84, 84)),
    ((92, 36, 88), (112, 44, 94), (134, 54, 98)),
    ((226, 116, 118), (246, 150, 130), (255, 184, 146)),
    ((196, 76, 92), (232, 112, 98), (255, 156, 114)),
    ((86, 34, 88), (102, 42, 94), (142, 58, 98), (80, 32, 84)),
    ((38, 20, 60), (52, 28, 72), (92, 42, 84), (40, 20, 60)),
    ((190, 78, 112), (150, 54, 96)),
    ((136, 48, 92), (170, 66, 94), (222, 104, 100), (90, 36, 82), (120, 48, 90), (178, 74, 98)),
)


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
    """A lone volcano, its slopes sweeping out, snow on its top."""
    d = np.abs(wrap(cv, cx)) / half
    flat = 0.045  # the crater
    line = peak + (base - peak) * np.clip((d - flat) / (1 - flat), 0, 1) ** 0.74
    line = line + 1.6 * (ridge(cv, 3, 5) - 0.5) * (d < flat * 2)
    m = (cv.y >= line) & (cv.y < base) & (d < 1)
    lit = 0.62 if sky is DAY else 0.5
    side = np.where(wrap(cv, cx) > 0, lit + 0.2, lit - 0.2)
    folds = ridge(cv, 9, 11) * 0.5 + ridge(cv, 10, 4) * 0.25
    fold = np.sin((wrap(cv, cx) / np.maximum(cv.y - peak + 14, 1)) * 34 + folds * 5)
    cv.put(m, sky.mountain, side + 0.16 * fold)
    reach = peak + 26 + 17 * ridge(cv, 21, 7) + 9 * ridge(cv, 22, 3) + 10 * d
    snow = m & (cv.y < reach)
    cv.put(snow, sky.snow, np.where(wrap(cv, cx) > 0, 0.86, 0.3) + 0.12 * fold)
    tongues = m & (cv.y >= reach) & (cv.y < reach + 12) & (fold > 0.55)
    cv.put(tongues, sky.snow, 0.3)


def mist(cv: Canvas, sky: Sky, cx: float, y: float, length: float, thick: float) -> None:
    """A band of mist with round ends, steps cut into both of them."""
    for k, (dx, dy, share, tone) in enumerate(((0, 0, 1.0, 0.5), (-0.22, -1.0, 0.5, 0.9), (0.24, 0.96, 0.46, 0.2))):
        half, mid = length * share / 2, cx + dx * length
        t = thick * (1 if k == 0 else 0.8)
        x = np.abs(wrap(cv, mid))
        my = y + dy * thick * 0.86
        m = np.hypot(np.maximum(x - half + t / 2, 0), cv.y - my) <= t / 2
        cv.put(m, sky.mist, tone)
        cv.put(m & (cv.y < my - t / 2 + 1.2), sky.mist, 0.99)


def island(cv: Canvas, colors, cx: float, top: float, half: float, depth: float, seed: int) -> None:
    dark, rock, grass, _ = colors
    d = wrap(cv, cx) / half
    jag = ridge(cv, seed, 9) * 7 + ridge(cv, seed + 1, 3.4) * 4
    lower = top + 3 + depth * (1 - np.abs(d) ** 1.5) + jag - 5
    upper = top + 1.5 * (np.abs(d) > 0.86)
    m = (np.abs(d) <= 1) & (cv.y >= upper) & (cv.y < np.maximum(lower, top + 4))
    facets = noise(np.floor((cv.x + cv.y * 0.6) / 9), np.floor((cv.y - cv.x * 0.2) / 12), seed + 2)
    cv.put(m, (dark, rock), 0.35 + 0.35 * d + 0.4 * facets)
    cv.put(m & (cv.y < upper + 2.6 + 1.6 * ridge(cv, seed + 3, 3)), (grass,))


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
    mountain(cv, sky, 430, 112, 300, 236)
    for cx, y, length, thick in ((300, 236, 190, 9), (520, 222, 150, 8), (430, 262, 260, 11), (90, 250, 200, 9)):
        mist(cv, sky, cx, y, length, thick)
    for i, (cx, top, half, what) in enumerate(
        ((44, 92, 30, "pine"), (190, 46, 22, ""), (262, 118, 26, "gate"), (598, 62, 26, "cherry"))
    ):
        island(cv, sky.far, cx, top, half, half * 0.95, 30 + i * 5)
        if what == "gate":
            gate(cv, sky.far, cx, top + 1, 0.62)
        elif what:
            tree(cv, sky.far, cx - 4, top + 1, 0.72, what, sky.bloom[0])
    mist(cv, sky, 150, 140, 120, 6)


def strip_near(cv: Canvas, sky: Sky) -> None:
    for i, (cx, top, half) in enumerate(((96, 112, 48), (330, 64, 38), (548, 132, 44))):
        island(cv, sky.near, cx, top, half, half * 0.95, 60 + i * 5)
    pagoda(cv, sky.near, 84, 113, 5, 1.0)
    tree(cv, sky.near, 118, 113, 1.0, "cherry", sky.bloom[1])
    tree(cv, sky.near, 58, 114, 0.8, "pine", sky.bloom[1])
    gate(cv, sky.near, 322, 65, 1.0)
    tree(cv, sky.near, 350, 65, 0.9, "pine", sky.bloom[1])
    tree(cv, sky.near, 566, 133, 1.0, "cherry", sky.bloom[1])
    tree(cv, sky.near, 526, 133, 1.0, "pine", sky.bloom[1])
    mist(cv, sky, 440, 176, 130, 8)
    mist(cv, sky, 210, 150, 110, 7)


def strip_sea(cv: Canvas, sky: Sky) -> None:
    """Two banks of round clouds, each cloud ringed like a woodcut's."""
    for bank, (base, step, r0, tones, seed) in enumerate(
        ((64, 40, 24, sky.sea[:3], 5), (104, 53.3, 34, sky.sea[3:], 8))
    ):
        n = round(W / step)
        cv.put(cv.y >= base + 8, (tones[1],))
        for order in (1, 0):
            for i in range(order, n, 2):
                k = float(noise(np.array(i), np.array(bank), seed))
                cx, cy, r = i * W / n, base + 6 + 8 * k, r0 * (0.72 + 0.5 * k)
                d = np.hypot(wrap(cv, cx), (cv.y - cy) * 1.15) / r
                m = (d <= 1) & (cv.y < base + 40)
                cv.put(m, (tones[1],))
                cv.put(m & (d > 0.86), (tones[2],))
                cv.put(m & (d > 0.56) & (d < 0.64) & (cv.y < cy + r * 0.2), (tones[2],))
        low = cv.y >= base + 26
        cv.put(low, (tones[1],))
        cv.put(low & (cv.y < base + 40) & (np.sin(cv.x / W * math.tau * 12 + bank) * 5 + base + 33 > cv.y), (tones[1],))
    cv.put(cv.y >= 150, (sky.sea[4],))


def background(sky: Sky) -> None:
    """Bands of color with soft streaks of light, and the sun."""
    h = 480
    y = np.arange(h, dtype=float)[:, None].repeat(W, 1)
    x = np.arange(W, dtype=float)[None, :].repeat(h, 0)
    band = np.minimum(np.floor(y / 360 * 18) / 18 * 360, 360) if sky is DUSK else np.floor(np.minimum(y, 359) / 40) * 40
    img = np.dstack([np.interp(band, [s[0] for s in sky.stops], [s[1][c] for s in sky.stops]) for c in range(3)])
    sx, sy, r, color, halo = sky.sun
    d = np.hypot(x - sx, y - sy)
    if sky is DAY:
        for y0, slope, width in ((61, 0.17, 5), (110, 0.155, 4), (236, 0.13, 6)):
            on = (y >= np.floor(y0 + slope * x)) & (y < np.floor(y0 + slope * x) + width)
            img[on] = img[on] * 0.65 + np.array(sky.streak) * 0.35
        rings = ((r + 9, 0.35), (r + 4, 0.5))
    else:
        rings = ((r * 2.3, 0.16), (r * 1.75, 0.2), (r * 1.32, 0.3))
    for radius, k in rings:
        img[d <= radius] = img[d <= radius] * (1 - k) + np.array(halo) * k
    img[d <= r] = color
    if sky is DUSK:  # lighter toward its foot, with bars of cloud across it
        for c, k in (((255, 122, 78), 0.1), ((255, 156, 92), 0.45), ((255, 190, 112), 0.75)):
            img[(d <= r) & (y > sy - r + 2 * r * k)] = c
        for cy, cx, half, t in (
            (132, 372, 70, 3),
            (186, 262, 82, 4),
            (204, 350, 60, 3),
            (70, 160, 90, 4),
            (52, 520, 80, 3),
        ):
            m = np.hypot(np.maximum(np.abs(x - cx) - half, 0), y - cy) <= t
            img[m] = img[m] * 0.35 + np.array((120, 40, 88) if cy > 100 else (110, 46, 96)) * 0.65
    Image.fromarray(np.clip(img, 1, 255).round().astype(np.uint8)).save(
        os.path.join(LOW, sky.background), optimize=True
    )


HEIGHTS = (300, 220, 240)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--preview", help="write both skies as they stand behind a level")
    args = ap.parse_args()
    for sky in (DAY, DUSK):
        background(sky)
        for i, draw in enumerate((strip_far, strip_sea, strip_near)):
            path = f"parallax/{sky.name}/{i}.png"
            save(path, W, HEIGHTS[i], lambda cv, d=draw, s=sky: d(cv, s))
            # The coarse one is as coarse as the other worlds' (gen_backdrops.py): blocks of 2x2 px
            blocks = Canvas(W, HEIGHTS[i], 0.5)
            draw(blocks, sky)
            blocks.image().resize((W, HEIGHTS[i]), 0).save(os.path.join(LOW, path), optimize=True)
    if args.preview:
        from tools.art_canvas import HIGH

        sheet = Image.new("RGB", (1280, 1440))
        for n, sky in enumerate((DAY, DUSK)):
            bg = (
                Image.open(os.path.join(LOW, sky.background))
                .convert("RGB")
                .crop((0, 0, 640, 360))
                .resize((1280, 720), 0)
            )
            for i, y in enumerate((20, 250, 60)):
                strip = Image.open(os.path.join(HIGH, f"parallax/{sky.name}/{i}.png"))
                bg.paste(strip, (0, y * 2), strip)
            sheet.paste(bg, (0, 720 * n))
        sheet.save(args.preview)
    print("skies drawn")


if __name__ == "__main__":
    main()
