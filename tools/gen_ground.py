"""The ground of the sky islands and the caves: earth (`grass`) and `stone`,
drawn at two pixel densities for scripts/ground.py.

For each tileset two images, in data/images_hd/ground/ (two pixels per game
pixel) and, shrunk onto the same colors, in data/images/ground/:

- `<kind>.png`: the inside, one seamless picture of FILL_W x FILL_H tiles that
  the level's tiles look up by their position, so nothing repeats from tile to
  tile: packed earth or rock, quiet, so the edges and the figures stand out.
- `<kind>-edges.png`: what lies over it where a tile meets the air: strips of
  PERIOD tiles for each side (rows TOP, BOTTOM, LEFT, RIGHT), then the masks that
  round the outer corners off and the pieces for inner corners (row CORNERS), then
  how the strips taper off where they run into a wall (rows from RUN_ON).

Also what lies buried in the ground, `deep/<kind>.png` (scripts/deep_detail.py:
boulders, roots, bones, crystals), and the single tiles the editor and the menus
show, `tiles/<kind>/<variant>.png`, cut from the pictures above.

Usage:
    python tools/gen_ground.py [--preview PATH]
"""

from __future__ import annotations

import argparse
import math
import os
import sys

import numpy as np
from PIL import Image

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from scripts.deep_detail import CATALOG, CATALOG_H, VARIANTS, slot_x  # noqa: E402
from scripts.ground import BOTTOM, CORNERS, EDGE_ROWS, FILL_H, FILL_W, LEFT, PERIOD, RIGHT, RUN_ON, TOP  # noqa: E402

LOW = os.path.join(REPO, "data", "images")
HIGH = os.path.join(REPO, "data", "images_hd")
S = 32  # HD pixels per tile


def rgb(*hexes: str) -> np.ndarray:
    return np.array([[int(h[i : i + 2], 16) for i in (0, 2, 4)] for h in hexes], np.uint8)


# Dark to light; shadows lean to violet, lights to the sun
EARTH = rgb("2a1524", "3a1d29", "4a262d", "5b3033", "6f3d38", "874f40", "a3694b", "c08a5c")
PEBBLE = rgb("33202f", "4b3140", "654450", "82606a", "a07f7f", "bf9f92")
GRASS = rgb("10303a", "17483f", "21683f", "34893f", "56aa42", "86cb4e", "bfe66a", "ecf9a0")
ROCK = rgb("191a2e", "22243c", "2c2f4a", "383d5b", "474e70", "5b6488", "7a86a8", "a3b0cb", "cfdae8")
MOSS = rgb("1b3540", "234a45", "2f6348", "4a834b", "74a854")

rng_t = np.random.Generator


def periodic(rng: rng_t, w: int, h: int, cell: int) -> np.ndarray:
    """Smooth seamless noise, 0..1, with features about `cell` pixels wide."""
    gw, gh = max(2, round(w / cell)), max(2, round(h / cell))
    g = rng.random((gh, gw))
    x, y = np.arange(w) * gw / w, np.arange(h) * gh / h
    x0, y0 = x.astype(int), y.astype(int)
    fx, fy = x - x0, y - y0
    fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    a = g[y0 % gh][:, x0 % gw] * (1 - fx) + g[y0 % gh][:, (x0 + 1) % gw] * fx
    b = g[(y0 + 1) % gh][:, x0 % gw] * (1 - fx) + g[(y0 + 1) % gh][:, (x0 + 1) % gw] * fx
    return a * (1 - fy)[:, None] + b * fy[:, None]


def seeds(rng: rng_t, w: int, h: int, gap: float, stretch: float) -> np.ndarray:
    """Points at least `gap` apart (sideways `stretch` times that) on a w x h torus."""
    out: list[tuple[float, float]] = []
    misses = 0
    while misses < 400:
        x, y = rng.random() * w, rng.random() * h
        for px, py in out:
            dx = abs(px - x)
            dy = abs(py - y)
            if (min(dx, w - dx) / stretch) ** 2 + min(dy, h - dy) ** 2 < gap * gap:
                misses += 1
                break
        else:
            out.append((x, y))
            misses = 0
    return np.array(out)


class Cells:
    """The torus cut into fitted lumps: for each pixel its lump, how far it is from
    the lump's edge and which way that edge lies."""

    def __init__(self, rng: rng_t, w: int, h: int, gap: float, stretch: float, wobble: float) -> None:
        pts = seeds(rng, w, h, gap, stretch)
        n = len(pts)
        ys, xs = np.mgrid[0:h, 0:w].astype(float)
        xs += (periodic(rng, w, h, 9) - 0.5) * wobble
        ys += (periodic(rng, w, h, 9) - 0.5) * wobble
        best = np.full((h, w), 1e9)
        second = np.full((h, w), 1e9)
        self.id = np.zeros((h, w), int)
        other = np.zeros((h, w), int)
        size = 0.75 + 0.5 * rng.random(n)  # some lumps push their neighbours back
        for i, (px, py) in enumerate(pts):
            dx = (xs - px + w / 2) % w - w / 2
            dy = (ys - py + h / 2) % h - h / 2
            d = np.hypot(dx / stretch, dy) / size[i] ** 0.35
            closer = d < best
            second_here = ~closer & (d < second)
            other = np.where(closer, self.id, np.where(second_here, i, other))
            second = np.where(closer, best, np.where(second_here, d, second))
            self.id = np.where(closer, i, self.id)
            best = np.where(closer, d, best)
        self.edge = (second - best) / 2
        to = pts[other] - pts[self.id]
        self.dx = (to[..., 0] + w / 2) % w - w / 2
        self.dy = (to[..., 1] + h / 2) % h - h / 2
        length = np.hypot(self.dx, self.dy) + 1e-6
        self.dx /= length
        self.dy /= length
        self.n = n


def paint(tone: np.ndarray, ramp: np.ndarray) -> np.ndarray:
    """Tones (in ramp steps) as colors, in clean steps."""
    return ramp[np.clip(np.floor(tone).astype(int), 0, len(ramp) - 1)]


def soften(tone: np.ndarray) -> np.ndarray:
    """Take out pixels that differ from all their neighbours: they read as noise."""
    t = np.floor(tone)
    around = [np.roll(t, s, a) for a in (0, 1) for s in (1, -1)]
    same = sum((n == t).astype(int) for n in around)
    return np.where(same == 0, np.median(np.stack(around), axis=0) + 0.01, tone)


def lump_stones(rng, img, tone_at, count, sizes, ramp, base, where) -> None:
    """Rounded stones pressed into the picture, with light on top and a shadow below."""
    h, w = img.shape[:2]
    ys, xs = np.mgrid[0:h, 0:w].astype(float)
    placed: list[tuple[float, float, float]] = []
    tries = 0
    while len(placed) < count and tries < count * 60:
        tries += 1
        x, y = rng.random() * w, rng.random() * h
        if where[int(y), int(x)] < 0.55:
            continue
        r = sizes[0] + (sizes[1] - sizes[0]) * rng.random() ** 2.2
        if any(
            math.hypot((x - a + w / 2) % w - w / 2, (y - b + h / 2) % h - h / 2) < r + q + 1.5 for a, b, q in placed
        ):
            continue
        placed.append((x, y, r))
        turn, flat = rng.random() * math.pi, 0.68 + 0.22 * rng.random()
        dx = (xs - x + w / 2) % w - w / 2
        dy = (ys - y + h / 2) % h - h / 2
        u = dx * math.cos(turn * 0.3) + dy * math.sin(turn * 0.3)
        v = (-dx * math.sin(turn * 0.3) + dy * math.cos(turn * 0.3)) / flat
        # A pebble's outline: a circle with a few flattened sides
        ang = np.arctan2(v, u)
        rim = r * (1 + 0.09 * np.cos(3 * ang + turn * 5) + 0.05 * np.cos(5 * ang + turn * 9))
        d = np.hypot(u, v) / rim
        shadow = np.hypot(u, v - 1.6) / (rim + 1.0)
        img[(shadow < 1) & (d >= 1)] = ramp[0]
        lit = -0.38 * dx / r - 0.92 * dy / r
        tone = base + 1.15 * lit + 0.35 * (1 - d)
        inside = d < 1
        img[inside] = paint(tone, ramp)[inside]


def between(ramp: np.ndarray) -> np.ndarray:
    """The ramp with a color between each two: half steps, for surfaces that must stay quiet."""
    out = np.repeat(ramp, 2, axis=0)[:-1]
    out[1::2] = (ramp[:-1].astype(int) + ramp[1:]) // 2
    return out


def broad_tones(rng: rng_t, w: int, h: int, cell: int) -> np.ndarray:
    """Wide soft light and dark, -0.25..0.25, with crooked outlines."""
    field = periodic(rng, w, h, cell) * 0.65 + periodic(rng, w, h, cell * 2 // 5) * 0.35
    ys, xs = np.mgrid[0:h, 0:w]
    xs = xs + (periodic(rng, w, h, 40) * 50 + periodic(rng, w, h, 11) * 9).astype(int)
    ys = ys + (periodic(rng, w, h, 40) * 50 + periodic(rng, w, h, 11) * 9).astype(int)
    return np.clip(field[ys % h, xs % w] - 0.5, -0.25, 0.25)


def patches(rng: rng_t, w: int, h: int, cell: int, share: float) -> np.ndarray:
    """0..1: how much structure the ground shows: on `share` of it some, on the rest none."""
    near = periodic(rng, w, h, cell) * 0.75 + periodic(rng, w, h, cell // 3) * 0.25
    least = np.quantile(near, 1 - share)
    return np.clip((near - least) / (np.quantile(near, 1 - share * 0.35) - least), 0, 1)


def earth_fill(rng: rng_t) -> np.ndarray:
    """Quiet packed earth: big soft lumps half a tone apart. Only here and there a few
    clods stand out, or a pebble."""
    w, h = FILL_W * S, FILL_H * S
    lumps = Cells(rng, w, h, 44, 1.8, 18)
    clods = Cells(rng, w, h, 17, 1.6, 9)
    broad = broad_tones(rng, w, h, 120)
    own = rng.random(lumps.n)[lumps.id]
    show = patches(rng, w, h, 60, 0.2)
    tone = 2.3 + broad * 1.8 + (own - 0.5) * 0.75
    tone += -(0.42 * lumps.dx + 0.9 * lumps.dy) * np.clip(1 - lumps.edge / 6, 0, 1) * 0.4
    bevel = np.clip(1 - clods.edge / 4.5, 0, 1)
    tone += -(0.42 * clods.dx + 0.9 * clods.dy) * bevel * 0.95 * show
    tone -= np.where((clods.edge < 0.8) & (show > 0.55), 0.5, 0)
    tone = np.clip(soften(tone * 2), 2, 7.4)
    img = paint(tone, between(EARTH))
    lump_stones(rng, img, tone, 15, (2.4, 5.5), PEBBLE, 1.6, periodic(rng, w, h, 60))
    return img


def stone_fill(rng: rng_t) -> np.ndarray:
    """Quiet rock: big blocks half a tone apart, fitted without a gap. Only here and there
    a joint opens and catches the light."""
    w, h = FILL_W * S, FILL_H * S
    blocks = Cells(rng, w, h, 50, 1.7, 9)
    broad = broad_tones(rng, w, h, 130)
    own = rng.random(blocks.n)[blocks.id]
    show = patches(rng, w, h, 80, 0.3)
    rough = periodic(rng, w, h, 6)
    lit = -(0.45 * blocks.dx + 0.89 * blocks.dy)
    tone = 2.2 + broad * 1.6 + (own - 0.5) * 0.7
    tone += lit * np.clip(1 - blocks.edge / 5, 0, 1) * 0.35
    rim = (blocks.edge > 0.9) & (blocks.edge < 2.2 + 1.2 * rough)
    tone += np.where(rim, lit * 0.8 * show, 0)
    tone -= np.where((blocks.edge <= 0.9) & (show > 0.1), 0.3 + 0.8 * show, 0)
    # A few pits
    tone -= np.where((rough > 0.88) & (blocks.edge > 5) & (show > 0.3), 0.5, 0)
    tone = np.clip(soften(tone * 2), 1, 7.4)
    img = paint(tone, between(ROCK))
    # Moss in the open joints, in a few damp places
    damp = periodic(rng, w, h, 80)
    grow = (damp > 0.74) & (show > 0.2) & (blocks.edge < 0.9 + 9 * (damp - 0.74) * rough) & (blocks.dy > -0.2)
    img[grow] = paint(0.2 + rough * 1.5 + lit * 0.4, MOSS)[grow]
    return img


# --- edges ----------------------------------------------------------------


def layer(w: int, h: int) -> np.ndarray:
    return np.zeros((h, w, 4), np.uint8)


def put(img: np.ndarray, mask: np.ndarray, colors: np.ndarray) -> None:
    img[mask, :3] = colors[mask] if colors.ndim == 3 else colors
    img[mask, 3] = 255


def wave(rng: rng_t, n: int, cell: int, lo: float, hi: float) -> np.ndarray:
    """A seamless line of `n` heights between `lo` and `hi`."""
    line = periodic(rng, n, 4, cell)[0]
    line = (line - line.min()) / (line.max() - line.min() + 1e-9)
    return lo + (hi - lo) * line


def rim_stones(rng: rng_t, n: int, depth: int, ramp: np.ndarray, light: float, sizes, base: float) -> np.ndarray:
    """A strip `n` long and `depth` deep of stones along an edge at v = 0, big at the
    edge and scattered further in, over a dark bed that frays out."""
    img = layer(n, depth)
    vs, us = np.mgrid[0:depth, 0:n].astype(float)
    bed = wave(rng, n, 11, 4.0, 9.5)
    put(img, vs < bed, ramp[1])
    put(img, (vs < bed) & (vs > bed - 1.6), ramp[0])
    u = 0.0
    stones = []
    while u < n - sizes[0]:
        r = sizes[0] + rng.random() * (sizes[1] - sizes[0])
        r = min(r, (n - u) / 2) if n - u < 2 * sizes[1] else r
        stones.append((u + r, r * 0.55 + 0.4, r, 0.9 + 0.35 * rng.random()))
        u += 2 * r + 0.3
    for _ in range(n // 9):
        r = 1.3 + rng.random() * 1.9
        stones.append((rng.random() * n, 7.5 + rng.random() * (depth - 11.0) * rng.random(), r, 0.8))
    for cu, cv, r, flat in stones:
        du = (us - cu + n / 2) % n - n / 2
        dv = vs - cv
        ang = np.arctan2(dv, du)
        rim = r * (1 + 0.1 * np.cos(3 * ang + cu) + 0.06 * np.cos(5 * ang + 2 * cu))
        d = np.hypot(du, dv / flat) / rim
        put(img, (d >= 1) & (np.hypot(du, dv / flat) < rim + 1.1), ramp[0])
        # `light`: how much the edge itself faces the sun; stones are lit from there or above
        tone = base + light * (-dv / r) * 1.0 + 0.5 * (1 - d) + (rng.random() - 0.5) * 0.7
        put(img, d < 1, paint(tone, ramp))
    return img


def lit_from_above(img: np.ndarray, ramp: np.ndarray, turned: bool) -> np.ndarray:
    """Give the stones of a side strip (drawn lying down) a bright upper and a dark lower end."""
    index = {tuple(c): i for i, c in enumerate(ramp.tolist())}
    h, w = img.shape[:2]
    out = img.copy()
    solid = np.zeros((h, w), int)
    for y in range(h):
        for x in range(w):
            solid[y, x] = index.get(tuple(img[y, x, :3].tolist()), 0) if img[y, x, 3] else 0
    for y in range(h):
        for x in range(w):
            t = solid[y, x]
            if t < 2:
                continue
            up, up2, down = solid[(y - 1) % h, x], solid[(y - 2) % h, x], solid[(y + 1) % h, x]
            step = 2 if up < 2 else 1 if up2 < 2 else -1 if down < 2 else 0
            out[y, x, :3] = ramp[int(np.clip(t + step, 2, len(ramp) - 1))]
    return out


def grass_top(rng: rng_t, n: int) -> np.ndarray:
    """A thick mat of grass: blades in three rows hanging over the earth, sunlit on top."""
    img = layer(n, S)
    ys, xs = np.mgrid[0:S, 0:n]
    # The shadow the mat throws on the earth
    root = wave(rng, n, 10, 13, 19)
    put(img, ys < root + 4, EARTH[1])
    put(img, ys < root + 1, EARTH[0])
    for lo, hi, base, step in ((13, 23, 0.3, 3), (9, 17, 1.7, 3), (5, 11, 3.3, 3)):
        put(img, ys < lo - 1, paint(np.full(ys.shape, base + 1.0), GRASS))
        x = rng.random() * 2
        while x < n:
            half = 1.3 + rng.random() * 1.5
            length = lo + (hi - lo) * rng.random() ** 1.4
            bend = (rng.random() - 0.5) * 3
            du = (xs - (x + bend * (ys / length) ** 2) + n / 2) % n - n / 2
            width = half * np.sqrt(np.clip(1 - (ys / length) ** 2.2, 0, 1))
            blade = (np.abs(du) <= width) & (ys < length)
            # lighter on the side of the sun and towards the top
            tone = base + 1.1 + 1.2 * (1 - ys / length) - 0.9 * (du < -0.4) + 0.3 * (rng.random() - 0.5)
            put(img, blade, paint(tone, GRASS))
            x += step + rng.random() * 2
    # The sunlit crest, uneven, with a few bright tips
    crest = wave(rng, n, 5, 1.2, 4.2)
    put(img, ys < crest + 1.5, GRASS[5])
    put(img, ys < crest, GRASS[6])
    tips = rng.random(n) < 0.22
    put(img, (ys < 1) & (tips | np.roll(tips, 1))[None, :].repeat(S, 0), GRASS[7])
    # The mat's own outline dips a little between tufts
    dips = wave(rng, n, 7, 0, 1.9)
    img[ys < np.floor(dips)] = 0
    return img


def stone_top(rng: rng_t, n: int) -> np.ndarray:
    """Hewn slabs: a bright walked-on face, a chipped front, a dark joint below; moss here and there."""
    img = layer(n, S)
    ys, xs = np.mgrid[0:S, 0:n]
    under = wave(rng, n, 9, 14.5, 18.5)
    put(img, ys < under, ROCK[1])
    put(img, ys < under - 2, ROCK[0])
    x = 0
    widths = []
    while x < n:
        w = int(rng.integers(15, 30))
        w = n - x if n - x - w < 13 else w
        widths.append((x, w))
        x += w
    chips = periodic(rng, n, S, 5)
    for x0, w in widths:
        h = 11 + int(rng.integers(0, 4))
        inside = (xs >= x0) & (xs < x0 + w - 1) & (ys < h)
        corner = ((xs - x0) + ys < 1.5) | ((x0 + w - 2 - xs) + ys < 1.5)
        corner |= ((xs - x0) + (h - 1 - ys) < 2.5) | ((x0 + w - 2 - xs) + (h - 1 - ys) < 2.5)
        tone = np.full(ys.shape, 4.1 + rng.random() * 0.5)
        tone[ys < 4] = 6.3
        tone[ys < 2] = 7.4
        tone[ys == 4] = 5.2
        tone += np.where(xs == x0, 0.9, 0) - np.where(xs >= x0 + w - 3, 1.0, 0) - np.where(ys >= h - 2, 1.4, 0)
        tone -= np.where((chips > 0.72) & (ys > 1), 1.0, 0)
        put(img, inside & ~corner, paint(tone, ROCK))
    # A second, broken course of small stones under the slabs
    for _ in range(n // 13):
        cx, cy, r = rng.random() * n, 17 + rng.random() * 6, 2.4 + rng.random() * 2.6
        du = (xs - cx + n / 2) % n - n / 2
        d = np.hypot(du / 1.5, ys - cy) / r
        put(img, (d >= 1) & (np.hypot(du / 1.5, ys - cy - 0.6) < r + 1), ROCK[0])
        put(img, d < 1, paint(3.4 - 1.5 * (ys - cy) / r, ROCK))
    # Moss creeping over the front
    damp = periodic(rng, n, S, 34)[0]
    hang = np.clip((damp - 0.62) * 34, 0, 11) * (0.45 + 0.55 * periodic(rng, n, S, 4)[0])
    grown = (ys < hang) & (img[..., 3] > 0)
    put(img, grown, paint(3.9 - 3.0 * ys / np.maximum(hang, 1)[None, :] + 0.6 * chips, MOSS))
    return img


def cut_mask(rng: rng_t, size: float) -> np.ndarray:
    """White, clear where the upper left corner of a tile is rounded off."""
    ys, xs = np.mgrid[0:S, 0:S].astype(float)
    away = np.hypot(np.clip(size - xs - 0.5, 0, None), np.clip(size - ys - 0.5, 0, None))
    out = np.full((S, S, 4), 255, np.uint8)
    out[away > size + 0.1, 3] = 0
    return out


def inner_corner(rng: rng_t, ramp: np.ndarray, base: float) -> np.ndarray:
    """A few stones in the upper left corner of a tile, where two edges meet around it."""
    img = layer(S, S)
    ys, xs = np.mgrid[0:S, 0:S].astype(float)
    put(img, np.hypot(xs, ys) < 9.5 + 1.5 * np.sin(np.arctan2(ys, xs) * 7), ramp[1])
    for cx, cy, r in ((2.6, 2.4, 3.4), (8.2, 2.0, 2.3), (2.0, 8.2, 2.4)):
        d = np.hypot(xs - cx, ys - cy) / r
        put(img, (d >= 1) & (d < 1 + 1.2 / r), ramp[0])
        put(img, d < 1, paint(base - 1.3 * (ys - cy) / r, ramp))
    return img


def run_on(rng: rng_t, tile: np.ndarray, dark: np.ndarray, sideways: bool, fx: int, fy: int) -> np.ndarray:
    """The end of an edge where it runs into a wall: the edge's next tile, tapering off
    within a few pixels instead of being cut at the wall. `sideways`: a top or bottom edge;
    fx, fy: -1 where the corner it comes from is right or below."""
    tile = tile[::fy, ::fx]
    ys, xs = np.mgrid[0:S, 0:S].astype(float)
    along, deep = (xs, ys) if sideways else (ys, xs)
    ragged = periodic(rng, S, S, 5) * 0.45 + 0.75
    left = np.hypot(along / 13, deep / 30) / ragged
    out = tile.copy()
    out[(left > 0.84) & (tile[..., 3] > 0)] = (*dark.tolist(), 255)
    out[left > 1] = 0
    return out[::fy, ::fx]


def edges(kind: str, rng: rng_t) -> np.ndarray:
    n = PERIOD * S
    out = np.zeros(((RUN_ON + 8) * S, n, 4), np.uint8)
    ramp = EARTH if kind == "grass" else ROCK
    sizes = (3.0, 6.0) if kind == "grass" else (4.0, 9.0)
    base = 4.6 if kind == "grass" else 4.2

    def row(i: int, strip: np.ndarray) -> None:
        out[i * S : i * S + strip.shape[0], : strip.shape[1]] = strip

    depth = 20
    row(EDGE_ROWS[0], grass_top(rng, n) if kind == "grass" else stone_top(rng, n))
    under = rim_stones(rng, n, depth, ramp, -0.5, sizes, base - 1.7)
    row(EDGE_ROWS[1], np.concatenate([layer(n, S - depth), under[::-1]]))
    # Side strips are drawn lying down; their tiles stand one after the other in the row
    for i, flip in ((EDGE_ROWS[2], False), (EDGE_ROWS[3], True)):
        side = rim_stones(rng, n, depth, ramp, 0.25, sizes, base - 0.4).transpose(1, 0, 2)
        side = lit_from_above(side, ramp, flip)
        if flip:
            side = side[:, ::-1]
        for t in range(PERIOD):
            x = t * S + (S - depth if flip else 0)
            out[i * S : (i + 1) * S, x : x + depth] = side[t * S : (t + 1) * S]
    # Corners: masks (upper left, upper right, lower left, lower right), then the inner ones
    for t, (size, fx, fy) in enumerate(((7, 1, 1), (7, -1, 1), (6, 1, -1), (6, -1, -1))):
        out[CORNERS * S : RUN_ON * S, t * S : (t + 1) * S] = cut_mask(rng, size)[::fy, ::fx]
        out[CORNERS * S : RUN_ON * S, (t + 4) * S : (t + 5) * S] = inner_corner(
            rng, ramp, base - (0.4 if fy > 0 else 1.6)
        )[::fy, ::fx]
    # At an inner corner two edges run into the wall: the level one, then the upright one
    for c, (fx, fy) in enumerate(((1, 1), (-1, 1), (1, -1), (-1, -1))):
        for sideways, side in ((True, TOP if fy > 0 else BOTTOM), (False, LEFT if fx > 0 else RIGHT)):
            y = (RUN_ON + 2 * c + (not sideways)) * S
            for t in range(0, n, S):
                strip = out[side * S : (side + 1) * S, t : t + S].copy()
                if kind == "grass" and side == TOP:  # the mat stops at the wall, only its shadow goes on
                    strip[strip[..., 3] > 0, :3] = ramp[1]
                out[y : y + S, t : t + S] = run_on(rng, strip, ramp[0], sideways, fx, fy)
    return out


# --- buried in the ground --------------------------------------------------

ROOT = rgb("24131f", "3b2027", "56312c", "734733", "93643f", "b08552")
BONE = rgb("2a1a26", "5a4343", "806459", "a58a73", "c4ab8b", "ddcba6")
CRYSTAL = rgb("16233f", "1d4a6b", "2580a0", "43b7c8", "8fe6e2", "e6fffa")
SHELL = rgb("20223a", "464a63", "686a7c", "8d8b92", "b3aca6", "d6cdbd")


class Find:
    """One buried thing: shapes with a tone each, a dark seam around every shape."""

    def __init__(self, w: int, h: int, dark: np.ndarray) -> None:
        self.img = layer(w * S, h * S)
        self.w, self.h, self.dark = w * S, h * S, dark
        self.ys, self.xs = np.mgrid[0 : self.h, 0 : self.w].astype(float)

    def lay(self, mask: np.ndarray, tone: np.ndarray, ramp: np.ndarray, seam: bool = True) -> None:
        if seam:
            grown = mask.copy()
            for axis in (0, 1):
                for step in (1, -1):
                    grown |= np.roll(mask, step, axis)
            grown |= np.roll(mask, 2, 0)  # heavier below: the shadow it casts
            put(self.img, grown & ~mask, self.dark)
        put(self.img, mask, paint(tone, ramp))

    def tube(self, points, ramp: np.ndarray, base: float, seam: bool = True) -> None:
        """A round strand through `points` (x, y, radius), lit from above."""
        near = np.full(self.xs.shape, 1e9)
        lit = np.zeros(self.xs.shape)
        for (x0, y0, r0), (x1, y1, r1) in zip(points, points[1:]):
            steps = max(1, int(math.hypot(x1 - x0, y1 - y0)))
            for i in range(steps + 1):
                f = i / steps
                x, y, r = x0 + (x1 - x0) * f, y0 + (y1 - y0) * f, max(0.8, r0 + (r1 - r0) * f)
                dx, dy = self.xs - x, self.ys - y
                d = np.hypot(dx, dy) / r
                lit = np.where(d < near, -(0.4 * dx + 0.9 * dy) / r, lit)
                near = np.minimum(near, d)
        self.lay(near < 1, base + 1.5 * lit, ramp, seam)


def curve(a, b, bend: float, r0: float, r1: float, n: int = 8) -> list:
    """Points from `a` to `b`, bowed sideways by `bend`, the radius going from r0 to r1."""
    (x0, y0), (x1, y1) = a, b
    length = math.hypot(x1 - x0, y1 - y0) + 1e-6
    nx, ny = -(y1 - y0) / length, (x1 - x0) / length
    out = []
    for i in range(n + 1):
        f = i / n
        k = bend * math.sin(math.pi * f)
        out.append((x0 + (x1 - x0) * f + nx * k, y0 + (y1 - y0) * f + ny * k, r0 + (r1 - r0) * f))
    return out


def rock(f: Find, rng: rng_t, cx: float, cy: float, rx: float, ry: float, ramp: np.ndarray, base: float) -> None:
    """A split boulder: a few flat faces, the upper ones in the light, chipped along their edges."""
    ang = np.arctan2((f.ys - cy) / ry, (f.xs - cx) / rx)
    turn = rng.random() * 6
    rim = 1 + 0.07 * np.cos(3 * ang + turn) + 0.05 * np.cos(5 * ang + turn * 2)
    d = np.hypot((f.xs - cx) / rx, (f.ys - cy) / ry) / rim
    mask = (d < 1) & (f.ys < cy + ry * 0.78)
    pts = [(cx + rx * a, cy + ry * b) for a, b in ((-0.45, -0.5), (0.35, -0.55), (-0.6, 0.35), (0.1, 0.25), (0.7, 0.2))]
    pts = [(x + (rng.random() - 0.5) * rx * 0.3, y + (rng.random() - 0.5) * ry * 0.3) for x, y in pts]
    dist = np.stack([np.hypot(f.xs - x, (f.ys - y) * rx / ry) for x, y in pts])
    face = np.argmin(dist, axis=0)
    two = np.sort(dist, axis=0)
    light = np.array([1.3, 0.75, 0.0, -0.25, -0.95])[face]
    tone = base + light
    ridge = (two[1] - two[0]) < 1.7
    tone = np.where(ridge, tone + np.where(f.ys < cy, 0.9, -0.7), tone)
    top = mask & ~np.roll(mask, 1, 0)
    tone = np.where(top | np.roll(top, 1, 0), tone + 0.9, tone)
    f.lay(mask, tone, ramp)


def boulder(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    ramp, base = (PEBBLE, 2.3) if kind == "grass" else (ROCK, 3.6)
    side = -1 if flip else 1
    rx, ry = (17.0, 15.0) if f.w == 2 * S else (24.0, 17.0)
    rock(f, rng, f.w / 2 + side * rx * 0.72, f.h * 0.52, rx * 0.55, ry * 0.62, ramp, base - 0.4)
    rock(f, rng, f.w / 2 - side * rx * 0.2, f.h * 0.52, rx, ry, ramp, base)
    rock(f, rng, f.w / 2 - side * rx * 1.05, f.h * 0.52 + ry * 0.62, 5.5, 4.5, ramp, base)


def roots(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    def grow(x: float, y: float, dx: float, dy: float, r: float) -> None:
        bend = (rng.random() - 0.5) * 20
        x1 = min(max(x + dx, 8), f.w - 8)
        y1 = min(y + dy, f.h - 9)
        pts = curve((x, y), (x1, y1), bend, r, r * 0.35)
        if r > 2.2:
            # Thin where it comes out of the earth
            pts = [(px, py, pr * min(1, 0.3 + 0.35 * i)) for i, (px, py, pr) in enumerate(pts)]
            for i, way in ((3, -1), (5, 1)):
                bx, by, _ = pts[i]
                grow(bx, by, way * (9 + rng.random() * 12), (f.h - by) * (0.35 + 0.3 * rng.random()), r * 0.5)
        f.tube(pts, ROOT, 2.9 if r > 2.2 else 2.4)

    n = 2 if f.w < 4 * S else 3
    for i in range(n):
        x = f.w * (i + 0.5) / n + (rng.random() - 0.5) * 12
        grow(x, 5 + 7 * rng.random(), (rng.random() - 0.5) * 40, f.h * (0.75 + 0.2 * rng.random()), 5.2 - 0.8 * (i % 2))


def rootlet(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    main = curve((7, 14), (f.w - 8, 17), 4, 2.6, 0.9)
    f.tube(curve(main[4][:2], (main[6][0], 25), 2, 1.3, 0.8), ROOT, 2.3)
    f.tube(main, ROOT, 2.9)


def skeleton(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    """A small dragon-like fossil: skull, spine, ribs, a leg and the tail curling away."""
    f.tube(curve((66, 28), (78, 50), -4, 2.4, 1.7), BONE, 2.8)
    f.tube(curve((78, 50), (70, 54), 0, 1.8, 1.2), BONE, 2.8)
    spine = curve((34, 27), (92, 27), -7, 3.1, 2.2, 13) + curve((92, 27), (118, 40), -6, 2.1, 0.9, 7)[1:]
    for i in range(1, 8):  # ribs
        x, y, _ = spine[i + 1]
        f.tube(curve((x, y + 2), (x - 3, y + 21 - 2.4 * abs(i - 3)), -4.5, 1.7, 0.9), BONE, 2.6)
    for x, y, r in spine[::1]:  # vertebrae
        f.tube([(x, y, r), (x + 0.6, y, r)], BONE, 3.1)
    skull = np.hypot((f.xs - 21) / 11, (f.ys - 26) / 8.5) < 1
    snout = (np.abs(f.xs - 11) < 6.5) & (np.abs(f.ys - 29) < 4.5 - 0.12 * np.abs(f.xs - 15))
    head = skull | snout
    f.tube(curve((8, 38), (24, 36), -1.5, 1.5, 2.0), BONE, 2.6)
    f.lay(head, 3.5 - (f.ys - 26) * 0.2 - (f.xs - 18) * 0.02, BONE)
    put(f.img, np.hypot((f.xs - 20) / 3.4, (f.ys - 26) / 2.9) < 1, BONE[0])
    put(f.img, np.hypot(f.xs - 8, f.ys - 28) < 1.3, BONE[0])
    for x in (8, 12, 16):
        put(f.img, (np.abs(f.xs - x) < 1) & (np.abs(f.ys - 34.5) < 1.6), BONE[4])
    if flip:
        f.img = f.img[:, ::-1].copy()


def ammonite(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    cx, cy, out = f.w / 2, f.h / 2, 14.0  # `out`: the radius where the last turn begins
    dx, dy = f.xs - cx, f.ys - cy
    r = np.hypot(dx, dy)
    a = np.arctan2(dy, -dx if flip else dx) % (2 * math.pi)
    # Each turn is 1.9 times as wide as the one inside it, as in the real thing
    grow = math.log(1.9) / (2 * math.pi)
    turns = (np.log(np.maximum(r, 0.5) / out) - grow * a) / (2 * math.pi * grow) + 1
    across = turns - np.floor(turns)
    mask = (turns < 1) & (r > 1)
    ribs = np.cos(a * 15 + across * 1.6)
    tone = 2.9 - 1.1 * (0.4 * dx + 0.9 * dy) / np.maximum(r, 1) * (across - 0.45) * 2.2
    tone = tone + 0.65 * np.sign(ribs) * (r > 6)
    tone = np.where((across < 0.14) | (across > 0.94), 0.4, tone)
    f.lay(mask, tone, SHELL)


def prism(f: Find, x: float, y: float, length: float, half: float, lean: float) -> None:
    """A crystal standing on (x, y): a lit face, a bright ridge, a face in the shade, a cut tip."""
    ca, sa = math.cos(lean), math.sin(lean)
    dx, dy = f.xs - x, f.ys - y
    up, side = -dy * ca + dx * sa, dx * ca + dy * sa
    width = half * np.clip((length - up) / (length * 0.3), 0, 1)
    mask = (up > -2) & (up < length) & (np.abs(side) <= width)
    tone = np.where(side < -0.15 * half, 2.9, 1.4)
    tone = np.where(np.abs(side + 0.15 * half) < 0.8, 4.1, tone)
    tone = np.where((up > length * 0.7) & (side < 0.4 * half), 3.6, tone)
    tone = np.where(up > length - 3, 4.6, tone) - np.where(up < length * 0.22, 1.0, 0)
    f.lay(mask, tone, CRYSTAL)


def crystals(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    cx, cy = f.w / 2, f.h * 0.72
    rise = 1.0 if f.h == 2 * S else 1.35
    spread = [(-17, 17, 3.6, -0.62), (17, 19, 3.8, 0.6), (-9, 26, 4.6, -0.26), (10, 24, 4.2, 0.3), (0, 33, 5.6, 0.04)]
    if f.w == 4 * S:
        spread = [(-37, 12, 3.0, -0.5), (36, 14, 3.2, 0.42), (-28, 17, 3.4, -0.3)] + spread
    for x, length, half, lean in spread:
        x, lean = (-x, -lean) if flip else (x, lean)
        prism(f, cx + x, cy + abs(x) * 0.06, length * rise * (0.9 + 0.2 * rng.random()), half, lean)
    # The bed they grow from
    for x, _, _, _ in spread:
        rock(f, rng, cx + (-x if flip else x), cy + 3, 7.5, 5.0, ROCK, 3.0)


def shard(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    lean = -0.35 if flip else 0.35
    prism(f, 20 if flip else 12, 23, 12, 2.6, -lean)
    prism(f, 16, 24, 17, 3.4, lean)


def pebbles(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    ramp, base = (PEBBLE, 2.4) if kind == "grass" else (ROCK, 3.7)
    for x, y, r in ((15, 17, 6.8), (31, 19, 5.0), (47, 14, 3.8)):
        rock(f, rng, f.w - x if flip else x, y, r, r * 0.8, ramp, base)


def niche(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    """A hollow: its upper rim throws a shadow, light catches the lower lip."""
    ramp = EARTH if kind == "grass" else ROCK
    cx, cy = f.w / 2, f.h / 2
    ang = np.arctan2(f.ys - cy, f.xs - cx)
    d = np.hypot((f.xs - cx) / (f.w / 2 - 9), (f.ys - cy) / (f.h / 2 - 10))
    d = d / (1 + 0.06 * np.cos(4 * ang + 1) + 0.04 * np.cos(7 * ang))
    mask = d < 1
    low = 1.2 * np.sin(ang)
    tone = np.where(d > 0.86, 3.2 + low, np.where(d > 0.7, 1.2 + low, 0.2))
    f.lay(mask, tone, ramp)
    put(f.img, d < 0.66, (ramp[0] * 0.62).astype(np.uint8))
    if kind == "grass":
        for i in range(5):
            x = cx - 20 + i * 10
            f.tube(curve((x, cy - 15), (x + 3, cy - 2 + 5 * (i % 2)), 2, 1.4, 0.8), ROOT, 2.4, seam=False)
    else:  # glowing mushrooms
        for x, r in ((-13, 4.5), (-3, 6.0), (10, 5.0)):
            x, base = cx + (-x if flip else x), cy + 13
            f.tube([(x, base, 1.3), (x, base - r * 1.5, 1.2)], CRYSTAL, 2.2, seam=False)
            cap = (np.hypot((f.xs - x) / r, (f.ys - base + r * 1.5) / (r * 0.8)) < 1) & (f.ys < base - r * 1.4)
            f.lay(cap, 4.0 - (f.ys - base + r * 2.2) * 0.35, CRYSTAL, seam=False)


def tiles(fill: np.ndarray, over: np.ndarray) -> list[np.ndarray]:
    """The nine autotile pictures, by variant number: which sides of each are open."""
    open_sides = ("TL", "T", "TR", "R", "BR", "B", "BL", "L", "")
    out = []
    for sides in open_sides:
        tile = np.dstack([fill[S * 4 : S * 5, S * 5 : S * 6], np.full((S, S), 255, np.uint8)])
        for side, row in (("B", EDGE_ROWS[1]), ("L", EDGE_ROWS[2]), ("R", EDGE_ROWS[3]), ("T", EDGE_ROWS[0])):
            if side in sides:
                edge = over[row * S : (row + 1) * S, S : 2 * S]
                tile = np.where(edge[..., 3:] > 0, edge, tile)
        for corner, both in enumerate(("TL", "TR", "BL", "BR")):
            if sides == both:
                tile[over[CORNERS * S : RUN_ON * S, corner * S : (corner + 1) * S, 3] == 0] = 0
        out.append(tile)
    return out


FINDS = {fn.__name__: fn for fn in (boulder, roots, rootlet, skeleton, ammonite, crystals, shard, pebbles, niche)}


def finds(kind: str) -> np.ndarray:
    """The atlas scripts/deep_detail.py cuts its features from."""
    rows = CATALOG[kind]
    out = layer(slot_x(kind, len(rows)) * S, VARIANTS * CATALOG_H * S)
    for v in range(VARIANTS):
        for i, item in enumerate(rows):
            f = Find(item.w, item.h, (EARTH if kind == "grass" else ROCK)[0])
            FINDS[item.name](f, np.random.default_rng(100 * SEEDS[kind] + 10 * v + i), kind, bool(v))
            keep = np.zeros((f.h, f.w), bool)
            keep[4:-4, 4:-4] = True  # clear of the tiles around it
            f.img[~keep] = 0
            x, y = slot_x(kind, i) * S, v * CATALOG_H * S
            out[y : y + f.h, x : x + f.w] = f.img
    return out


# --- output ---------------------------------------------------------------


def shrink(img: np.ndarray) -> np.ndarray:
    """Half the size: each pixel the mean of four, put back on the picture's own colors."""
    h, w = img.shape[:2]
    blocks = img.reshape(h // 2, 2, w // 2, 2, -1).transpose(0, 2, 1, 3, 4).reshape(h // 2, w // 2, 4, -1).astype(float)
    if img.shape[2] == 4:
        weight = (blocks[..., 3:] > 0).astype(float)
        on = weight.sum(axis=2)[..., 0] >= 2
        mean = (blocks[..., :3] * weight).sum(axis=2) / np.maximum(weight.sum(axis=2), 1)
        colors = np.unique(img[img[..., 3] > 0][:, :3], axis=0).astype(float)
    else:
        on = np.ones((h // 2, w // 2), bool)
        mean = blocks.mean(axis=2)
        colors = np.unique(img.reshape(-1, 3), axis=0).astype(float)
    flat = mean.reshape(-1, 3)
    near = np.argmin(((flat[:, None] - colors[None]) ** 2).sum(axis=2), axis=1)
    out = colors[near].reshape(h // 2, w // 2, 3).astype(np.uint8)
    out[~on] = 0
    return np.dstack([out, on.astype(np.uint8) * 255]) if img.shape[2] == 4 else out


SEEDS = {"grass": 3, "stone": 5}


# Where the edges start in their kind's random numbers (draws to skip, half a draw left over),
# so they stay as they are whatever the insides use
EDGES_FROM = {"grass": (44680, None), "stone": (16249, 2236635722)}


def build(kind: str) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(SEEDS[kind])
    fill = earth_fill(rng) if kind == "grass" else stone_fill(rng)
    skip, left_over = EDGES_FROM[kind]
    bits = np.random.PCG64(SEEDS[kind]).advance(skip)
    if left_over is not None:
        bits.state = {**bits.state, "has_uint32": 1, "uinteger": left_over}
    return fill, edges(kind, np.random.Generator(bits))


def save(img: np.ndarray, root: str, rel: str) -> None:
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.fromarray(img).save(path, optimize=True)


def generate() -> None:
    for kind in SEEDS:
        fill, over = build(kind)
        for img, name in ((fill, kind), (over, f"{kind}-edges")):
            save(img, HIGH, f"ground/{name}.png")
            save(shrink(img), LOW, f"ground/{name}.png")
        for i, tile in enumerate(tiles(fill, over)):
            save(tile, HIGH, f"tiles/{kind}/{i}.png")
            save(shrink(tile), LOW, f"tiles/{kind}/{i}.png")
        buried = finds(kind)
        save(buried, HIGH, f"deep/{kind}.png")
        save(shrink(buried), LOW, f"deep/{kind}.png")


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--preview", default=None, help="write the pictures here instead")
    args = ap.parse_args()
    if not args.preview:
        generate()
        return
    backdrop = np.array((74, 160, 220), np.uint8)
    parts = []
    for kind in SEEDS:
        fill, over = build(kind)
        shown = np.where(over[..., 3:] > 0, over[..., :3], backdrop)
        parts += [fill, np.pad(shown, ((0, 0), (0, fill.shape[1] - shown.shape[1]), (0, 0)))]
        buried = finds(kind)
        ground_under = np.tile(fill, (1, 2, 1))[: buried.shape[0], : buried.shape[1]]
        shown = np.where(buried[..., 3:] > 0, buried[..., :3], ground_under)
        parts.append(np.pad(shown[:, : fill.shape[1]], ((0, 0), (0, max(0, fill.shape[1] - shown.shape[1])), (0, 0))))
        parts.append(np.pad(shown[:, fill.shape[1] :], ((0, 0), (0, 2 * fill.shape[1] - shown.shape[1]), (0, 0))))
    Image.fromarray(np.vstack(parts)).save(args.preview)


if __name__ == "__main__":
    main()
