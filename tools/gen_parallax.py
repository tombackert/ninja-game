"""Pixel art generator for the parallax layers behind every world.

Each world gets two or three horizontal strips, 640 px wide and tileable
(every shape wraps around x = 640), drawn in flat colors that fade toward
the world's sky the farther back a layer sits. The renderer scrolls them at
a fraction of the camera speed (see `scripts/atmosphere.py`, which also
holds each layer's depth and position).

- `parallax/sky`: distant floating islands, a sea of clouds, nearer islands
- `parallax/desert`: hazy mesas, sandstone buttes, dunes
- `parallax/mars`: a shield volcano and crater rims, rock spires, regolith
- `parallax/lagoon`: palm islands on the horizon
- `parallax/deep`: reef ridges with kelp, rock arches
- `parallax/cave`: stalactites, stalagmites, nearer rock columns

plus `background-cave.png`, the rock wall behind the cave levels.

Drawn at the game's pixel size as coarse as the tiles are:

- outlines are quantized: every profile holds its height for runs of
  2-4 columns and steps by 2-4 px (`_q`), so slopes read as even stairs
  and not as the 1-px jaggies of a rasterized curve
- lit edges are 2-3 px bands with a ragged lower edge, rock layers and
  ripples are 2 px tall clusters, stems and trunks 2-3 px wide
- a last pass (`_clean`) keeps only pixels that belong to a 2x2 block of
  their own color and gives every other one the color around it, so no
  single-pixel line, speck or notch is left anywhere

Pure black (0, 0, 0) is the transparency colorkey used by AssetManager,
as in the other generators. A seeded RNG makes a re-run reproduce the same
files.

Usage:
    python tools/gen_parallax.py [--preview /path/to/montage.png]
"""

from __future__ import annotations

import argparse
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


def _strata(img: Image.Image, color, body, every: int, start: int, rng: random.Random, gaps: float = 0.3) -> None:
    """Broken rock layers, 2 px tall, over pixels of the `body` color only."""
    px = img.load()
    for y in range(start, img.height - 1, every):
        x = 0
        while x < W:
            run = 2 * rng.randint(4, 14)
            if rng.random() > gaps:
                for xx in range(x, min(W, x + run)):
                    if px[xx, y] == body and px[xx, y + 1] == body:
                        px[xx, y] = color
                        px[xx, y + 1] = color
            x += run + 2 * rng.randint(2, 6)


def _cluster(img: Image.Image, x: int, y: int, w: int, h: int, color, over=None) -> None:
    """A solid block of pixels (over pixels of color `over` only, if given)."""
    px = img.load()
    for yy in range(y, y + h):
        for xx in range(x, x + w):
            if 0 <= yy < img.height and (over is None or px[xx % W, yy] == over):
                px[xx % W, yy] = color


def _plateaus(rng: random.Random, count: int, base: int, lo: int, hi: int, step: int) -> list:
    """Tileable mesa profile: flat tops of random height whose sides fall
    in even stairs (`step` px down every 2 columns)."""
    widths = [rng.uniform(0.5, 1.5) for _ in range(count)]
    scale = W / sum(widths)
    edges, x = [], 0.0
    for w in widths:
        edges.append((round(x / 2) * 2, round((x + w * scale) / 2) * 2))
        x += w * scale
    heights = [base - rng.randint(lo, hi) if i % 2 == 0 else base - rng.randint(0, lo // 2) for i in range(count)]
    tops = [0] * W
    for (a, b), hgt in zip(edges, heights):
        for xx in range(a, min(W, b)):
            tops[xx] = 2 * round(hgt / 2)
    # Sides: at most `step` px between 2-column runs, both ways (wrapping)
    for _ in range(2):
        for xx in range(-W, W, 2):
            prev = tops[(xx - 2) % W]
            for c in (xx % W, (xx + 1) % W):
                tops[c] = max(tops[c], prev - step)
        for xx in range(W - 2, -W - 2, -2):
            nxt = tops[(xx + 2) % W]
            for c in (xx % W, (xx + 1) % W):
                tops[c] = max(tops[c], nxt - step)
    return tops


def _disc(img: Image.Image, cx: float, cy: float, r: float, color) -> None:
    px = img.load()
    for y in range(int(cy - r) - 1, int(cy + r) + 2):
        for x in range(int(cx - r) - 1, int(cx + r) + 2):
            if 0 <= y < img.height and math.hypot(x + 0.5 - cx, y + 0.5 - cy) <= r:
                px[x % W, y] = color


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


# --- Sky islands ------------------------------------------------------------------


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
            far, rng, cx, top, rng.randint(18, 34), (84, 186, 236), (112, 208, 240), rng.randint(0, 2), (84, 186, 236)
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
            near, rng, cx, top, rng.randint(32, 48), (52, 136, 200), (82, 182, 168), rng.randint(1, 3), (60, 150, 170)
        )
    _save(near, "sky", 2)


# --- Desert ---------------------------------------------------------------------


def generate_desert() -> None:
    rng = random.Random(202)
    far = _new(200)
    _fill_profile(far, _plateaus(rng, 7, 120, 30, 70, 8), (204, 184, 172), rim=(222, 206, 192), seed=3)
    _save(far, "desert", 0)
    mid = _new(220)
    body = (204, 150, 104)
    _fill_profile(mid, _plateaus(rng, 9, 150, 20, 60, 4), body, rim=(232, 186, 128), rim_h=(3, 4), seed=4)
    _strata(mid, (186, 132, 92), body, 8, 8, rng)
    _save(mid, "desert", 1)
    near = _new(160)
    body = (226, 192, 132)
    f = _bumps(rng, [(3, 16), (7, 8), (13, 3)])
    _fill_profile(near, _q([60 - f(x) for x in range(W)], 4, 2), body, rim=(244, 218, 164), gx=4, seed=5)
    for _ in range(70):  # wind ripples: short 2 px dashes
        _cluster(
            near, 2 * rng.randrange(W // 2), 2 * rng.randint(36, 76), 2 * rng.randint(2, 5), 2, (212, 174, 116), body
        )
    _save(near, "desert", 2)


# --- Mars -----------------------------------------------------------------------


def generate_mars() -> None:
    rng = random.Random(303)
    far = _new(200)
    ridge = _wave(rng, [(5, 8), (11, 5)])
    tops = []
    for x in range(W):
        d = min(abs(x - 180), W - abs(x - 180)) / 220
        volcano = 150 - 110 * max(0.0, 1 - d**1.3) + (6 if abs(x - 180) < 18 else 0)  # with its caldera
        tops.append(min(volcano, 130 + ridge(x)))
    _fill_profile(far, _q(tops, 4, 2), (210, 146, 116), rim=(230, 178, 146), gx=4, seed=6)
    _save(far, "mars", 0)
    mid = _new(240)
    body = (178, 98, 72)
    base = _wave(rng, [(4, 10), (9, 6)])
    tops = [170 + base(x) for x in range(W)]
    for _ in range(6):  # wind-cut rock spires: narrow at the top, a wide foot
        cx, half, hgt = rng.randrange(W), rng.randint(3, 6), rng.randint(40, 100)
        foot = rng.randint(14, 26)
        for dx in range(-foot, foot + 1):
            x = (cx + dx) % W
            t = max(0.0, (abs(dx) - half) / (foot - half))
            tops[x] = min(tops[x], 170 - hgt + hgt * t**0.6)
    _fill_profile(mid, _q(tops, 2, 4), body, rim=(208, 128, 92), seed=7)
    _strata(mid, (164, 88, 64), body, 12, 10, rng, gaps=0.6)
    _save(mid, "mars", 1)
    near = _new(160)
    body = (150, 76, 56)
    f = _wave(rng, [(3, 10), (8, 5)])
    _fill_profile(near, _q([60 + f(x) for x in range(W)], 4, 2), body, rim=(184, 104, 74), gx=4, seed=8)
    for _ in range(60):  # pebbles
        _cluster(near, 2 * rng.randrange(W // 2), 2 * rng.randint(38, 78), rng.choice((2, 4)), 2, (126, 60, 44), body)
    _save(near, "mars", 2)


# --- Lagoon ---------------------------------------------------------------------


def _palm(img: Image.Image, rng: random.Random, x: int, base: int, hgt: int, color) -> None:
    """A leaning trunk 2 px wide and fronds of 2x2 pixels."""
    lean = rng.choice((-1, 1)) * rng.uniform(0.15, 0.3)
    tx = x
    for dy in range(0, hgt, 2):
        tx = x + 2 * round((lean * dy + 0.016 * lean * dy * dy) / 2)
        _cluster(img, tx, base - dy - 2, 2, 2, color)
    ty = base - hgt
    for ang in (-160, -125, -55, -20):
        a = math.radians(ang)
        for r in range(2, rng.randint(8, 11), 2):
            fx = tx + 2 * round(math.cos(a) * r / 2)
            fy = ty + 2 * round((math.sin(a) * r * 0.5 + r * r * 0.06) / 2)
            _cluster(img, fx, fy, 2, 2, color)


def generate_lagoon() -> None:
    rng = random.Random(404)
    far = _new(80)
    tops = [80.0] * W
    for _ in range(4):
        cx, half, hgt = rng.randrange(W), rng.randint(20, 46), rng.randint(6, 14)
        for dx in range(-half, half + 1):
            x = (cx + dx) % W
            tops[x] = min(tops[x], 80 - hgt * (1 - (abs(dx) / half) ** 2))
    _fill_profile(far, _q(tops, 4, 2), (112, 182, 168), rim=(140, 200, 176), rim_h=(2, 2), gx=4, seed=9)
    _save(far, "lagoon", 0)
    near = _new(80)
    tops = [80.0] * W
    palms = []
    for i in range(3):
        cx, half, hgt = round(i * W / 3 + rng.randint(-50, 50)), rng.randint(16, 30), rng.randint(8, 14)
        for dx in range(-half, half + 1):
            x = (cx + dx) % W
            tops[x] = min(tops[x], 80 - hgt * (1 - (abs(dx) / half) ** 2))
        for _ in range(rng.randint(1, 3)):
            palms.append(2 * ((cx + rng.randint(-half // 2, half // 2)) // 2))
    tops = _q(tops, 2, 2)
    _fill_profile(near, tops, (70, 146, 120), rim=(98, 172, 132), seed=10)
    for x in palms:
        _palm(near, rng, x, tops[x % W] + 2, 2 * rng.randint(8, 12), (62, 132, 108))
    _save(near, "lagoon", 1)


# --- Deep sea -------------------------------------------------------------------


def _kelp(img: Image.Image, rng: random.Random, x: int, base: int, hgt: int, color) -> None:
    """A swaying stem 3 px wide (4 at the foot) with leaves of 4x2 pixels."""
    sway = rng.uniform(3, 7)
    phase = rng.uniform(0, TAU)
    for dy in range(0, hgt, 4):
        xx = x + 2 * round(sway * math.sin(dy / 14 + phase) / 2)
        _cluster(img, xx, base - dy - 4, 4 if dy < hgt * 0.25 else 3, 4, color)
        if dy % 12 == 8 and dy < hgt - 8:  # leaves
            side = 1 if (dy // 12) % 2 else -1
            _cluster(img, xx + (3 if side > 0 else -4), base - dy - 6, 4, 2, color)


def generate_deep() -> None:
    rng = random.Random(505)
    far = _new(240)
    body = (26, 84, 124)
    f = _wave(rng, [(3, 14), (7, 8)])
    ground = _q([170 + f(x) for x in range(W)], 4, 2)
    tops = [float(g) for g in ground]
    arches = []
    for i in range(2):  # rock arches
        cx, half, hgt, leg = (
            2 * (round(i * W / 2 + rng.randint(40, 200)) // 2),
            rng.randint(40, 60),
            rng.randint(80, 110),
            2 * rng.randint(6, 8),
        )
        arches.append((cx, half, hgt, leg))
        for dx in range(-half, half + 1):
            x = (cx + dx) % W
            t = abs(dx) / half
            tops[x] = min(tops[x], 170 - hgt * math.sqrt(max(0.0, 1 - t * t)))
    tops_q = _q(tops, 2, 2)
    _fill_profile(far, tops_q, body, rim=(40, 104, 142), seed=11)
    px = far.load()
    for cx, half, hgt, leg in arches:  # open the arches (the water shows through)
        inner, ih = half - leg, hgt - leg
        opening = [10**6] * W
        for dx in range(-inner, inner + 1):
            t = abs(dx) / inner
            opening[(cx + dx) % W] = 170 - ih * math.sqrt(max(0.0, 1 - t * t))
        opening_q = _q(opening, 2, 2)
        for x in range(W):
            for y in range(max(0, opening_q[x]), ground[x] - 4):
                px[x, y] = TRANSPARENT
    for x in range(0, W, 2):
        if rng.random() < 0.06 and px[x, tops_q[x] + 4] == body:
            _kelp(far, rng, x, tops_q[x] + 4, 4 * rng.randint(14, 34), body)
    _save(far, "deep", 0)
    near = _new(220)
    body = (14, 52, 88)
    f = _wave(rng, [(4, 10), (9, 6)])
    tops = [150 + f(x) for x in range(W)]
    for _ in range(4):  # coral rock pillars, rounded on top
        cx, half, hgt = rng.randrange(W), rng.randint(8, 14), rng.randint(50, 110)
        for dx in range(-half - 8, half + 9):
            x = (cx + dx) % W
            t = abs(dx) / (half + 8)
            tops[x] = min(tops[x], 150 - hgt * (1 - t**3))
    tops_q = _q(tops, 2, 2)
    _fill_profile(near, tops_q, body, rim=(28, 76, 110), seed=12)
    for x in range(0, W, 2):
        if rng.random() < 0.08:
            _kelp(near, rng, x, tops_q[x] + 4, 4 * rng.randint(14, 34), (18, 64, 92))
    _save(near, "deep", 1)


# --- Cave -----------------------------------------------------------------------

CAVE_TOP, CAVE_BOTTOM = (60, 50, 66), (34, 28, 42)


def _hanging(rng: random.Random, count: int, base: int, lo: int, hi: int, rough) -> list:
    """Per column, how far rock reaches from an edge: a band plus spikes
    that narrow in 4 px stairs to a 4 px tip."""
    reach = [base + rough(x) for x in range(W)]
    for _ in range(count):
        cx, half, length = 4 * rng.randrange(W // 4), rng.randint(4, 10), rng.randint(lo, hi)
        for dx in range(-half - 1, half + 1):
            x = (cx + dx) % W
            t = abs(dx + 0.5) / (half + 1)
            reach[x] = max(reach[x], base + length * (1 - t) ** 1.5)
    return _q(reach, 4, 4)


def generate_cave() -> None:
    rng = random.Random(606)
    # The rock wall behind the cave levels: flat bands of a dark gradient,
    # marbled into a few tones by wavy rock strata (on a 2 px grid)
    bg = Image.new("RGB", (W, 480))
    px = bg.load()
    p = [rng.uniform(0, TAU) for _ in range(4)]
    for by in range(0, 480, 2):
        base = _lerp(CAVE_TOP, CAVE_BOTTOM, math.floor(min(1.0, by / 360) * 7) / 7)
        tones = [
            _lerp(base, (14, 10, 20), 0.22),
            base,
            _lerp(base, (120, 104, 126), 0.08),
            _lerp(base, (120, 104, 126), 0.16),
        ]
        for bx in range(0, W, 2):
            x, y = bx + 1, by + 1
            v = (
                math.sin(TAU * 3 * x / W + y / 23 + p[0])
                + 0.8 * math.sin(TAU * 7 * x / W - y / 41 + p[1])
                + 0.6 * math.sin(y / 9 + 2 * math.sin(TAU * 2 * x / W + p[2]))
                + 0.4 * math.sin(TAU * 13 * x / W + y / 17 + p[3])
            )
            col = tones[min(3, max(0, int((v + 2.8) / 5.6 * 4)))]
            for yy in (by, by + 1):
                for xx in (bx, bx + 1):
                    px[xx, yy] = col
    for _ in range(30):  # dark pits in the rock
        x, y = 2 * rng.randrange(W // 2), 2 * rng.randint(0, 234)
        _cluster(bg, x, y, 2 * rng.randint(2, 4), 2 * rng.randint(1, 2), _lerp(px[x, y], (10, 8, 16), 0.4))
    for _ in range(22):  # faint crystals: a tall shard and a short one beside it
        cx, cy = 2 * rng.randint(2, W // 2 - 4), 2 * rng.randint(6, 170)
        col = rng.choice(((86, 120, 140), (110, 92, 140)))
        _cluster(bg, cx, cy - 8, 2, 8, col)
        _cluster(bg, cx + 2, cy - 4, 2, 4, _lerp(col, (20, 16, 28), 0.3))
    _clean(bg).save(os.path.join(IMG_DIR, "background-cave.png"))
    # 0: far stalactites (hang from the top)
    far_top = _new(140)
    reach = _hanging(rng, 22, 26, 20, 70, _wave(rng, [(6, 6), (13, 3)]))
    _fill_profile(far_top, [0] * W, (46, 38, 54), bottom=reach)
    _save(far_top, "cave", 0)
    # 1: far stalagmites (stand on the floor)
    far_bot = _new(200)
    reach = _hanging(rng, 16, 30, 20, 80, _wave(rng, [(5, 7), (11, 4)]))
    _fill_profile(far_bot, [200 - r for r in reach], (46, 38, 54), rim=(62, 52, 70), rim_h=(2, 2), seed=13)
    _save(far_bot, "cave", 1)
    # 2: nearer columns and spikes, darker
    near = _new(240)
    reach = _hanging(rng, 10, 24, 40, 120, _wave(rng, [(4, 8), (9, 4)]))
    _fill_profile(near, [240 - r for r in reach], (30, 24, 36), rim=(52, 42, 60), seed=14)
    _save(near, "cave", 2)


def make_preview(path: str) -> None:
    """Every world's layers stacked as the renderer places them."""
    import sys

    sys.path.insert(0, REPO)
    from scripts.atmosphere import WORLDS

    tiles = []
    for name, spec in WORLDS.items():
        bg = Image.open(os.path.join(IMG_DIR, spec["background"])).convert("RGB").crop((0, 0, W, 360))
        for i, layer in enumerate(spec["layers"]):
            img = Image.open(os.path.join(OUT_DIR, name, f"{i}.png")).convert("RGB")
            mask = Image.eval(img.convert("L"), lambda v: 255 if v else 0)
            bg.paste(img, (0, layer["y"]), mask)
        tiles.append(bg)
    canvas = Image.new("RGB", (W * 3, 360 * ((len(tiles) + 2) // 3)))
    for i, t in enumerate(tiles):
        canvas.paste(t, ((i % 3) * W, (i // 3) * 360))
    canvas.save(path)
    print(f"preview saved: {path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", default=None, help="optional montage output path")
    args = ap.parse_args()
    generate_sky()
    generate_desert()
    generate_mars()
    generate_lagoon()
    generate_deep()
    generate_cave()
    print("parallax layers generated in data/images/parallax")
    if args.preview:
        make_preview(args.preview)
