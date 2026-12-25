"""Pixel art generator for the sky world: `background-big.png` and the strips of `parallax/sky`.

The strips (distant floating islands, a sea of clouds, nearer islands) are 640 px
wide and tileable, in flat colors that fade toward the sky the farther back a
layer sits, as coarse as the tiles are: every pixel belongs to a 2x2 block of its
color (`_clean`). scripts/atmosphere.py scrolls them. tools/gen_backdrops.py draws
the other worlds.

Usage:
    python tools/gen_parallax.py
"""

from __future__ import annotations

import math
import os
import random
from collections import Counter

from PIL import Image

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMG_DIR = os.path.join(REPO, "data", "images")
OUT_DIR = os.path.join(IMG_DIR, "parallax")

W = 640
TAU = math.tau
TRANSPARENT = (0, 0, 0)


def _lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _new(h: int) -> Image.Image:
    return Image.new("RGB", (W, h), TRANSPARENT)


def _wave(rng: random.Random, terms):
    """Tileable profile: a sum of sines with whole periods over W."""
    phases = [rng.uniform(0, TAU) for _ in terms]

    def f(x: float) -> float:
        return sum(a * math.sin(TAU * k * x / W + p) for (k, a), p in zip(terms, phases))

    return f


def _bumps(rng: random.Random, terms):
    """Tileable puffy profile: a sum of |sin| arches (clouds, dunes)."""
    phases = [rng.uniform(0, math.pi) for _ in terms]

    def f(x: float) -> float:
        return sum(a * abs(math.sin(math.pi * k * x / W + p)) for (k, a), p in zip(terms, phases))

    return f


def _q(vals: list, gx: int = 2, gy: int = 2) -> list:
    """Quantize a per-column profile: runs of `gx` columns (W is a multiple)
    hold the value at the run's middle, snapped to a multiple of `gy`."""
    out = [0] * W
    for x0 in range(0, W, gx):
        v = vals[(x0 + gx // 2) % W]
        v = gy * round(v / gy)
        for x in range(x0, x0 + gx):
            out[x] = v
    return out


def _fill_profile(
    img: Image.Image,
    tops: list,
    color,
    rim=None,
    bottom: list | None = None,
    rim_h: tuple = (2, 3),
    gx: int = 2,
    seed: int = 0,
) -> None:
    """Fill each column from tops[x] down (to bottom[x] or the image end).

    `rim` lights the top of every column as a band `rim_h` px tall that
    changes height every `gx` columns (a ragged lower edge like the tiles'
    grass and sand), and the left-facing cliff edges 2 px wide (light from
    the upper left, as on the tiles).
    """
    px = img.load()
    h = img.height
    rng = random.Random(seed)
    band = [0] * W
    for x0 in range(0, W, gx):
        b = rng.randint(*rim_h)
        for x in range(x0, x0 + gx):
            band[x] = b
    for x in range(W):
        y0 = max(0, tops[x])
        y1 = h if bottom is None else min(h, bottom[x])
        for y in range(y0, y1):
            px[x, y] = color
    # The light after all the fill: a cliff's light spans two columns
    for x in range(W if rim is not None else 0):
        y0 = max(0, tops[x])
        y1 = h if bottom is None else min(h, bottom[x])
        if y0 >= y1:
            continue
        for y in range(y0, min(y1, y0 + band[x])):
            px[x, y] = rim
        # A cliff lit from the left: the left neighbour stands lower
        for c in (x, (x + 1) % W):
            lower = tops[(x - 1) % W]
            if lower - y0 >= 2 and tops[c] <= y0:
                for y in range(y0, min(y1, lower + band[x])):
                    px[c, y] = rim


def _clean(img: Image.Image, passes: int = 32) -> Image.Image:
    """Keep only pixels that belong to a 2x2 block of one color. Every other
    pixel takes a color that completes a 2x2 block with three of its
    neighbours, else the most common color around it. Pixels are fixed one
    after another (a fixed pixel counts for the next), pass after pass until
    none is left. Columns wrap (the strips tile); rows do not."""
    w, h = img.size
    data = list(img.getdata())

    def blocks(x, y):
        """The other three pixels of each 2x2 block that holds (x, y)."""
        for dy in (-1, 1):
            if not 0 <= y + dy < h:
                continue
            for dx in (-1, 1):
                xx = (x + dx) % w
                yield data[y * w + xx], data[(y + dy) * w + xx], data[(y + dy) * w + x]

    for _ in range(passes):
        changed = 0
        for y in range(h):
            for x in range(w):
                c = data[y * w + x]
                completing = Counter(a for a, b, d in blocks(x, y) if a == b == d)
                if c in completing:
                    continue
                if completing:
                    data[y * w + x] = completing.most_common(1)[0][0]
                else:
                    # Another color than its own: a pixel joining two blocks
                    # at their corners keeps its own color by majority
                    around = Counter(
                        data[yy * w + (x + dx) % w]
                        for dy in (-1, 0, 1)
                        for dx in (-1, 0, 1)
                        if (dx or dy) and 0 <= (yy := y + dy) < h
                    )
                    around.pop(c, None)
                    if not around:
                        continue
                    data[y * w + x] = around.most_common(1)[0][0]
                changed += 1
        if not changed:
            break
    out = Image.new("RGB", (w, h))
    out.putdata(data)
    return out


def _save(img: Image.Image, world: str, index: int) -> None:
    d = os.path.join(OUT_DIR, world)
    os.makedirs(d, exist_ok=True)
    _clean(img).save(os.path.join(d, f"{index}.png"))


def _cluster(img: Image.Image, x: int, y: int, w: int, h: int, color, over=None) -> None:
    """A solid block of pixels (over pixels of color `over` only, if given)."""
    px = img.load()
    for yy in range(y, y + h):
        for xx in range(x, x + w):
            if 0 <= yy < img.height and (over is None or px[xx % W, yy] == over):
                px[xx % W, yy] = color


def _disc(img: Image.Image, cx: float, cy: float, r: float, color) -> None:
    px = img.load()
    for y in range(int(cy - r) - 1, int(cy + r) + 2):
        for x in range(int(cx - r) - 1, int(cx + r) + 2):
            if 0 <= y < img.height and math.hypot(x + 0.5 - cx, y + 0.5 - cy) <= r:
                px[x % W, y] = color


def _island(img: Image.Image, rng: random.Random, cx: int, top: int, half: int, body, grass, trees: int, tree) -> None:
    """A floating island: a flat grassy top over a rock cone in stairs."""
    depth = half * rng.uniform(0.7, 1.1)
    jag = _wave(rng, [(31, 3.0), (53, 2.0)])
    tops, bots = [10**6] * W, [0] * W
    for dx in range(-half, half + 1):
        x = (cx + dx) % W
        t = abs(dx) / half
        tops[x] = top + (2 if t > 0.85 else 0)
        bots[x] = top + 4 + depth * (1 - t**1.6) + jag(x)
    gx = 4 if half > 30 else 2
    tq, bq = _q(tops, gx, 2), _q(bots, gx, 2)
    _fill_profile(img, tq, body, rim=grass, bottom=bq, rim_h=(2, 3), gx=gx, seed=cx)
    for _ in range(trees):
        tx = 2 * ((cx + rng.randint(-half + 8, half - 8)) // 2)
        th = 2 * rng.randint(3, 5)
        _cluster(img, tx, top - th, 2, th, tree)
        r = rng.uniform(4.5, 7)
        _disc(img, tx + 1, top - th - r * 0.5, r, tree)
        _disc(img, tx + 1 + rng.choice((-1, 1)) * r * 0.8, top - th - r * 0.1, r * 0.7, tree)


def generate_sky() -> None:
    rng = random.Random(101)
    # 0: far islands, pale from the haze
    far = _new(200)
    for i in range(5):
        cx = round(i * W / 5 + rng.randint(-30, 30))
        top = 2 * rng.randint(20, 60)
        _island(
            far, rng, cx, top, rng.randint(18, 34), (52, 158, 220), (88, 192, 230), rng.randint(0, 2), (52, 158, 220)
        )
    _save(far, "sky", 0)
    # 1: a sea of clouds far below, two banks of puffs
    sea = _new(220)
    tops_f = _bumps(rng, [(5, 14), (9, 9), (17, 5)])
    _fill_profile(sea, _q([70 - tops_f(x) for x in range(W)], 4, 2), (196, 238, 252), rim=(236, 252, 255), gx=4, seed=1)
    tops_b = _bumps(rng, [(7, 10), (13, 7), (23, 4)])
    _fill_profile(
        sea, _q([110 - tops_b(x) for x in range(W)], 4, 2), (226, 248, 255), rim=(250, 255, 255), gx=4, seed=2
    )
    _save(sea, "sky", 1)
    # 2: nearer islands, a little darker and with trees
    near = _new(240)
    for i in range(3):
        cx = round(i * W / 3 + rng.randint(-40, 40))
        top = 2 * rng.randint(30, 70)
        _island(
            near, rng, cx, top, rng.randint(32, 48), (40, 120, 186), (74, 176, 160), rng.randint(1, 3), (52, 140, 166)
        )
    _save(near, "sky", 2)


def _sky(top, bottom, streak, seed: int) -> Image.Image:
    """Vertical gradient in flat bands plus soft diagonal streaks (house style)."""
    w, h = 640, 480
    img = Image.new("RGB", (w, h))
    px = img.load()
    bands = 9
    for y in range(h):
        t = min(1.0, y / 360)
        band = math.floor(t * bands) / bands
        col = _lerp(top, bottom, band)
        for x in range(w):
            px[x, y] = col
    rng = random.Random(seed)
    for _ in range(3):
        y0 = rng.randint(30, 260)
        slope = rng.uniform(0.12, 0.28) * rng.choice((-1, 1))
        width = rng.randint(3, 7)
        for x in range(w):
            yc = y0 + slope * x
            for dy in range(width):
                y = int(yc + dy)
                if 0 <= y < h:
                    px[x, y] = _lerp(px[x, y], streak, 0.35)
    return img


def _sun(img: Image.Image, cx: int, cy: int, r: int, color, rim=None) -> None:
    px = img.load()
    for y in range(cy - r - 1, cy + r + 2):
        for x in range(cx - r - 1, cx + r + 2):
            d = math.hypot(x - cx, y - cy)
            if d <= r:
                px[x, y] = color
            elif rim is not None and d <= r + 1.2:
                px[x, y] = rim


def generate_sky_background() -> None:
    """The sky world's sky (levels without a background), in the same banded
    style as the others, in the bright cyan of the original sky art
    ((14, 219, 248), streaks (65, 243, 252)): deeper overhead, pale toward
    the sea of clouds, with a low, pale sun behind the haze."""
    sky = _sky(top=(16, 168, 236), bottom=(120, 226, 250), streak=(200, 248, 255), seed=17)
    _sun(sky, 132, 92, 18, (250, 250, 236), rim=(214, 238, 248))
    sky.save(os.path.join(IMG_DIR, "background-big.png"))
    print("background 'background-big.png' (sky world) generated")


if __name__ == "__main__":
    generate_sky()
    generate_sky_background()
