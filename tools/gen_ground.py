"""The ground of every world, drawn at two pixel densities for scripts/ground.py:
earth (`grass`), `stone`, sandstone (`sand`), basalt (`mars`), limestone (`reef`),
the planks of sunken ships (`wreck`) and temple walls under moss (`jungle`).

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
boulders, roots, bones, crystals; none in planks), and the single tiles the editor and the menus
show, `tiles/<kind>/<variant>.png`, cut from the pictures above.

Usage:
    python tools/gen_ground.py [--preview PATH]
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from typing import Callable, NamedTuple, Optional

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
SANDSTONE = rgb("3b1f2c", "553031", "6d4234", "875639", "a26f42", "c18d50", "deb068", "f3d28c", "fff0bd")
DUNE = rgb("7a4a37", "a26f42", "c9964f", "e2b462", "f0cd7c", "f9e19a", "fff1bf", "fffbe2")
BASALT = rgb("220c1b", "36121f", "4d1a22", "642424", "7f3128", "a2442c", "c85f36", "ec8a50", "ffc08a")
DUST = rgb("4a1a22", "7f2f28", "aa432b", "c95a32", "e07440", "f29457", "ffb87c", "ffdcae")
LIMESTONE = rgb("152238", "203249", "2d435b", "3b546b", "4c677c", "638291", "86a6a8", "b2cebf", "dcecd6")
CRUST = rgb("4c4a5c", "7f7674", "ab9c84", "cdbb93", "e4d4a8", "f3e8c6", "fffbe8")
ALGAE = rgb("1c4148", "26614f", "3a8458", "63aa62", "9dce7c")
CORAL = rgb("6b2348", "a83a60", "e05c7c", "ff93a0", "ffc9c4")
TEMPLE = rgb("16201f", "212d2a", "2e3d35", "405041", "57664c", "75805a", "9a9c6c", "c0bd8a", "e4e0b6")
CUSHION = rgb("0b2e30", "0f4640", "17634a", "288650", "4dab50", "85cf56", "c4ee72", "f2ffb0")
BLOSSOM = rgb("6a2470", "b44ab0", "f08cdc", "ffd0f4", "fff6ff")
WOOD = rgb("22151d", "372226", "4e302a", "664231", "7f573a", "9c7149", "bd925f", "dcb888", "f3dcb4")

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


def bedded_fill(rng: rng_t) -> np.ndarray:
    """Quiet sandstone: long soft beds half a tone apart. Only here and there a seam
    between two of them shows, and a few grains."""
    w, h = FILL_W * S, FILL_H * S
    ys = np.mgrid[0:h, 0:w][0].astype(float)
    lift = (periodic(rng, w, h, 150) - 0.5) * 46 + (periodic(rng, w, h, 40) - 0.5) * 9
    depth = (ys + lift) % h
    cuts = [0.0]
    while cuts[-1] < h - 34:
        cuts.append(cuts[-1] + 13 + rng.random() * 21)
    bed = np.searchsorted(np.array(cuts), depth, side="right") - 1
    top = depth - np.array(cuts)[bed]
    own = rng.random(len(cuts))[bed]
    show = patches(rng, w, h, 70, 0.3)
    tone = 3.05 + broad_tones(rng, w, h, 130) * 1.4 + (own - 0.5) * 0.7
    tone += np.where((top >= 1.2) & (top < 2.6), 0.75 * show, 0)
    tone -= np.where(top < 1.2, 0.25 + 0.75 * show, 0)
    grain = periodic(rng, w, h, 4)
    tone -= np.where((grain > 0.93) & (show > 0.25), 0.5, 0)
    tone = np.clip(soften(tone * 2), 2, 7.4)
    img = paint(tone, between(SANDSTONE))
    lump_stones(rng, img, tone, 9, (2.2, 4.6), SANDSTONE[1:], 2.6, periodic(rng, w, h, 60))
    return img


def basalt_fill(rng: rng_t) -> np.ndarray:
    """Quiet basalt: broad slabs half a tone apart. Only here and there the cracks between
    them open, and a few gas bubbles."""
    w, h = FILL_W * S, FILL_H * S
    slabs = Cells(rng, w, h, 46, 1.25, 12)
    own = rng.random(slabs.n)[slabs.id]
    show = patches(rng, w, h, 75, 0.28)
    rough = periodic(rng, w, h, 5)
    lit = -(0.45 * slabs.dx + 0.89 * slabs.dy)
    tone = 2.55 + broad_tones(rng, w, h, 130) * 1.6 + (own - 0.5) * 0.7
    tone += lit * np.clip(1 - slabs.edge / 6, 0, 1) * 0.35
    tone += np.where((slabs.edge > 0.8) & (slabs.edge < 2.0), lit * 0.7 * show, 0)
    tone -= np.where((slabs.edge <= 0.8) & (show > 0.1), 0.3 + 0.9 * show, 0)
    hole = (rough > 0.87) & (slabs.edge > 4) & (periodic(rng, w, h, 48) > 0.66)
    tone -= np.where(hole, 0.8, 0)
    tone += np.where(np.roll(hole, 1, 0) & ~hole, 0.5, 0)
    tone = np.clip(soften(tone * 2), 1, 7.4)
    img = paint(tone, between(BASALT))
    lump_stones(rng, img, tone, 8, (2.2, 4.8), BASALT[1:], 2.4, periodic(rng, w, h, 60))
    return img


def limestone_fill(rng: rng_t) -> np.ndarray:
    """Quiet limestone: soft worn lumps half a tone apart. Only here and there it is
    porous, or holds the rib of a shell."""
    w, h = FILL_W * S, FILL_H * S
    lumps = Cells(rng, w, h, 48, 1.6, 20)
    own = rng.random(lumps.n)[lumps.id]
    lit = -(0.42 * lumps.dx + 0.9 * lumps.dy)
    tone = 2.9 + broad_tones(rng, w, h, 120) * 1.5 + (own - 0.5) * 0.7
    tone += lit * np.clip(1 - lumps.edge / 7, 0, 1) * 0.4
    pore = periodic(rng, w, h, 5)
    porous = patches(rng, w, h, 60, 0.16)
    hole = (pore > 0.74) & (porous > 0.35)
    tone -= np.where(hole, 0.9, 0)
    tone += np.where(np.roll(hole, -1, 0) & ~hole, 0.55, 0)  # light on the lower lip
    tone = np.clip(soften(tone * 2), 2, 8.4)
    img = paint(tone, between(LIMESTONE))
    lump_stones(rng, img, tone, 7, (2.2, 4.4), LIMESTONE[1:], 2.9, periodic(rng, w, h, 60))
    return img


def carving(du: np.ndarray, dv: np.ndarray, size: float, motif: int) -> np.ndarray:
    """What is cut into a block of the old temple: 1 in the groove, 0 on the face. `du`, `dv`:
    pixels from the block's middle; `size`: half the room there is."""
    r, a = np.hypot(du, dv), np.arctan2(dv, du)
    if motif == 0:  # a spiral, the breath of a dragon
        turns = r / (size * 0.3) - a / (2 * math.pi)
        return ((turns - np.floor(turns)) < 0.42) & (r < size * 0.92) & (r > size * 0.1)
    if motif == 1:  # an eye
        lid = np.abs(dv) - size * 0.62 * (1 - (du / (size * 1.15)) ** 2)
        ring = np.abs(r - size * 0.34)
        return (np.abs(lid) < size * 0.1) & (np.abs(du) < size * 1.15) | (ring < size * 0.09) | (r < size * 0.12)
    # A sun with eight rays
    ray = (np.abs(np.sin(a * 4)) < 0.3) & (r > size * 0.56) & (r < size * 0.95)
    return ray | (np.abs(r - size * 0.4) < size * 0.1)


def temple_fill(rng: rng_t) -> np.ndarray:
    """Quiet masonry of an old temple: courses of fitted blocks half a tone apart. Only here
    and there a joint opens and moss creeps out of it, and a few blocks are carved."""
    w, h = FILL_W * S, FILL_H * S
    ys, xs = np.mgrid[0:h, 0:w].astype(float)
    # The courses sag a little, and no edge is straight any more
    ys = ys + (periodic(rng, w, h, 128) - 0.5) * 12 + (periodic(rng, w, h, 8) - 0.5) * 3.2
    xs = xs + (periodic(rng, w, h, 8) - 0.5) * 3.2
    edge = np.zeros((h, w))
    dx, dy, own = np.zeros((h, w)), np.zeros((h, w)), np.zeros((h, w))
    cut = np.zeros((h, w), bool)
    show = patches(rng, w, h, 76, 0.34)
    motif = 0
    y = 0.0
    courses = 10
    tall = rng.random(courses) * 0.7 + 0.65
    tall *= h / tall.sum()
    for high in tall:
        x = start = rng.random() * w
        while x < start + w - 1:
            wide = 34 + rng.random() * 46
            wide = start + w - x if start + w - x - wide < 30 else wide
            cu = (xs - x - wide / 2 + w / 2) % w - w / 2
            cv = (ys - y - high / 2 + h / 2) % h - h / 2
            qx, qy = wide / 2 - np.abs(cu), high / 2 - np.abs(cv)
            corner = np.hypot(np.clip(6 - qx, 0, None), np.clip(6 - qy, 0, None))
            near = np.where((qx < 6) & (qy < 6), 6 - corner, np.minimum(qx, qy))
            block = (qx >= 0) & (qy >= 0)
            edge = np.where(block, near, edge)
            dx = np.where(block, np.where(qx < qy, np.sign(cu), 0), dx)
            dy = np.where(block, np.where(qx < qy, 0, np.sign(cv)), dy)
            own = np.where(block, rng.random(), own)
            if high > 36 and 42 < wide < 78 and rng.random() < 0.55:
                cut |= block & carving(cu, cv, min(wide, high) / 2 - 5, motif % 3)
                motif += 1
            x += wide
        y += high
    rough = periodic(rng, w, h, 6)
    lit = -(0.45 * dx + 0.89 * dy)
    tone = 2.35 + broad_tones(rng, w, h, 130) * 1.6 + (own - 0.5) * 0.75
    tone += lit * np.clip(1 - edge / 6, 0, 1) * 0.4
    tone += np.where((edge > 1) & (edge < 2.4 + rough), lit * 0.75 * show, 0)
    tone -= np.where(edge <= 1, 0.35 + 0.75 * show, 0)
    worn = periodic(rng, w, h, 26) > 0.3  # the carvings have weathered away in places
    tone -= np.where(cut & worn, 0.75, 0)
    tone += np.where(np.roll(cut & worn, 1, 0) & ~cut, 0.6, 0)  # light on the lower lip
    tone -= np.where((rough > 0.88) & (edge > 5) & (show > 0.3), 0.5, 0)
    tone = np.clip(soften(tone * 2), 1, 8.4)
    img = paint(tone, between(TEMPLE))
    damp = periodic(rng, w, h, 70)
    lit_moss = 0.6 + rough * 2.0 + lit * 0.5
    grow = (damp > 0.62) & (edge < 0.6 + 15 * (damp - 0.62) * rough * (1.4 - dy))
    img[grow] = paint(lit_moss, CUSHION)[grow]
    return img


PLANK = 16  # HD pixels a plank is high


def plank_fill(rng: rng_t) -> np.ndarray:
    """A ship's side: long planks, a little lighter or darker each, with fine quiet grain."""
    w, h = FILL_W * S, FILL_H * S
    ys, xs = np.mgrid[0:h, 0:w]
    row = ys // PLANK
    y = ys % PLANK
    # Grain: noise pulled long along the planks
    grain = np.repeat(periodic(rng, w // 8, h, 3), 8, axis=1)
    grain = (grain + np.roll(grain, 3, 1) + np.roll(grain, 5, 1)) / 3
    img = np.zeros((h, w, 3), np.uint8)
    tone = 3.0 + broad_tones(rng, w, h, 150) * 1.2
    nails = np.zeros((h, w), bool)
    for r in range(h // PLANK):
        x = int(rng.integers(0, w))
        end = x + w
        while x < end:
            length = int(rng.integers(3, 7)) * S
            length = end - x if end - x - length < 2 * S else length
            here = (row == r) & ((xs - x) % w < length)
            tone[here] += (rng.random() - 0.5) * 0.7
            joint = (row == r) & ((xs - x) % w < 1)
            tone[joint] = 1.3
            for at in (5, length - 5):
                for dy in (4, 11):
                    nails[r * PLANK + dy, (x + at) % w] = True
            x += length
    tone += np.where(grain > 0.66, -0.4, np.where(grain < 0.3, 0.3, 0))
    tone += np.where(y == 1, 0.7, 0)
    tone -= np.where(y == PLANK - 1, 0.6, 0)
    tone[y == 0] = 1.3
    img = paint(np.clip(tone * 2 - 0.5, 1, 9), between(WOOD))
    img[nails] = WOOD[1]
    img[np.roll(nails, -1, 0)] = WOOD[6]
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


def overgrow(rng: rng_t, side: np.ndarray, ramp: np.ndarray) -> None:
    """Tufts of algae on an upright edge strip, in a few places."""
    n, depth = side.shape[:2]
    ys, xs = np.mgrid[0:n, 0:depth].astype(float)
    for _ in range(n // 22):
        cy, cx, r = rng.random() * n, 1 + rng.random() * 5, 1.8 + rng.random() * 2.4
        dv = (ys - cy + n / 2) % n - n / 2
        rim = r * (1 + 0.25 * np.sin(5 * np.arctan2(dv, xs - cx) + cy))
        d = np.hypot(dv, xs - cx) / rim
        put(side, (d < 1) & (side[..., 3] > 0), paint(2.6 - 1.5 * dv / r, ramp))


def moss_top(rng: rng_t, n: int) -> np.ndarray:
    """A carpet of moss as thick as a cushion, sunlit on top, its fringe hanging down over the
    temple's stones, with small blossoms in it."""
    img = layer(n, S)
    ys, xs = np.mgrid[0:S, 0:n].astype(float)
    foot = wave(rng, n, 26, 9, 17) + wave(rng, n, 7, -1.5, 1.5)
    put(img, ys < foot + 5.5, TEMPLE[1])
    put(img, ys < foot + 3, TEMPLE[0])

    def strands(lo: float, hi: float, base: float, step: float) -> None:
        x = 0.0
        while x < n:
            length = min(S - 2, foot[int(x) % n] * (lo + (hi - lo) * rng.random() ** 2.2))
            half, bend = 0.8 + rng.random() * 1.0, (rng.random() - 0.5) * 2.4
            du = (xs - (x + bend * np.sin(ys * 0.21 + x)) + n / 2) % n - n / 2
            lock = (np.abs(du) <= half * (1.1 - 0.5 * ys / length)) & (ys < length)
            put(img, lock, paint(base + 1.1 - 1.5 * ys / length - 0.7 * (du < -0.3), CUSHION))
            x += step * (0.6 + 0.8 * rng.random())

    strands(1.1, 2.3, 2.0, 2.6)
    strands(1.0, 1.6, 2.7, 2.0)
    # The cushions: domes that overlap, each lit from above and dark where the next one starts
    for at, size, base in ((0.66, 6.5, 2.4), (0.34, 7.5, 3.3), (0.02, 8.0, 4.3)):
        x = rng.random() * 6
        while x < n + 4:
            r = size * (0.75 + 0.6 * rng.random())
            cx, cy = x, foot[int(x) % n] * at + r * 0.42
            du = (xs - cx + n / 2) % n - n / 2
            d = np.hypot(du / 1.25, ys - cy) / r
            fuzz = 0.10 * np.sin(np.arctan2(ys - cy, du) * 11 + x)
            dome = d < 1 + fuzz
            grain = 0.55 * (np.sin(xs * 1.9 + ys * 0.8 + x) * np.sin(ys * 2.1 - xs * 0.7) > 0.35)
            tone = base + 1.0 - 1.5 * (ys - cy) / r - 0.45 * (du < 0) * np.abs(du) / r - 0.7 * (d > 0.84) + grain
            put(img, dome & (ys < foot + 3), paint(np.clip(tone, 0.4, 6.3), CUSHION))
            x += r * 1.35
    crest = wave(rng, n, 9, 1.0, 3.6)
    put(img, (ys < crest) & (img[..., 3] > 0), CUSHION[6])
    glint = periodic(rng, n, S, 5)[0] > 0.6
    put(img, (ys < 1) & glint[None, :] & (img[..., 3] > 0), CUSHION[7])
    for k in range(n // 42):  # blossoms, in twos and threes
        cx, cy = (k + rng.random() * 0.8) * 42, 4 + rng.random() * 5
        for _ in range(int(rng.integers(1, 4))):
            fx, fy, r = cx + rng.random() * 13, cy + rng.random() * 5, 1.7 + rng.random() * 0.6
            du = (xs - fx + n / 2) % n - n / 2
            a = np.arctan2(ys - fy, du)
            star = np.hypot(du, ys - fy) / (r * (1 + 0.35 * np.cos(5 * a)))
            put(img, (np.hypot(du, ys - fy - 0.8) < r + 0.8), CUSHION[1])
            put(img, star < 1, paint(3.0 - 0.9 * (ys - fy) / r, BLOSSOM))
            put(img, np.hypot(du, ys - fy) < 0.62, rgb("ffd25a")[0])
    dips = wave(rng, n, 9, 0, 2.1)
    img[ys < np.floor(dips)] = 0
    return img


def mantle(rng: rng_t, n: int, ramp: np.ndarray, under: np.ndarray, lo: float, hi: float, ripple: float) -> np.ndarray:
    """Loose sand or dust lying on the ground: a sunlit crest, wind ripples, lobes that
    trickle down the front, and the shadow under them."""
    img = layer(n, S)
    ys, xs = np.mgrid[0:S, 0:n].astype(float)
    foot = wave(rng, n, 22, lo, hi - 3) + wave(rng, n, 6, 0, 3)
    # A trickle here and there
    for _ in range(n // 36):
        at, half, more = rng.random() * n, 2.5 + rng.random() * 2, 3 + rng.random() * 6
        du = np.abs((np.arange(n) - at + n / 2) % n - n / 2)
        foot = np.maximum(foot, foot + more * np.clip(1 - (du / half) ** 2, 0, 1))
    foot = np.minimum(foot, 26)
    put(img, ys < foot + 3.5, under[1])
    put(img, ys < foot + 1.4, under[0])
    warp = wave(rng, n, 26, -4, 4) + wave(rng, n, 9, -1, 1)
    ridge = np.sin(2 * math.pi * (ys * 1.15 + warp) / 6.4)
    near = periodic(rng, n, S, 20)
    tone = 5.3 - 2.6 * ys / foot[None, :]
    tone += np.where(ridge > 0.62, 0.75, np.where(ridge < -0.72, -0.6, 0)) * ripple * (near > 0.36) * (ys > 3)
    tone -= np.where(ys > foot[None, :] - 2.2, 0.9, 0)
    grain = rng.random((S, n))
    tone += np.where(grain > 0.972, 0.9, 0) - np.where(grain < 0.03, 0.8, 0)
    put(img, ys < foot, paint(np.clip(tone, 0.6, len(ramp) - 1.4), ramp))
    crest = wave(rng, n, 9, 1.4, 3.6)
    put(img, ys < crest, ramp[-2])
    put(img, (ys < 1) & (near[:1] > 0.45), ramp[-1])
    dips = wave(rng, n, 16, 0, 1.7)
    img[ys < np.floor(dips)] = 0
    return img


def sand_top(rng: rng_t, n: int) -> np.ndarray:
    return mantle(rng, n, DUNE, SANDSTONE, 9, 17, 1.0)


def dust_top(rng: rng_t, n: int) -> np.ndarray:
    """Rust-red dust with a few clinkers lying in it."""
    img = mantle(rng, n, DUST, BASALT, 8, 16, 0.8)
    ys, xs = np.mgrid[0:S, 0:n].astype(float)
    for _ in range(n // 34):
        cx, cy, r = rng.random() * n, 4.5 + rng.random() * 5, 1.7 + rng.random() * 2.0
        du = (xs - cx + n / 2) % n - n / 2
        d = np.hypot(du / 1.25, ys - cy) / r
        put(img, (d >= 1) & (np.hypot(du / 1.25, ys - cy - 0.8) < r + 0.7) & (img[..., 3] > 0), DUST[1])
        put(img, d < 1, paint(4.3 - 2.0 * (ys - cy) / r, DUST))
    return img


def crust_top(rng: rng_t, n: int) -> np.ndarray:
    """White shell sand with algae creeping over it, shells and buds of coral."""
    img = mantle(rng, n, CRUST, LIMESTONE, 8, 15, 0.6)
    ys, xs = np.mgrid[0:S, 0:n].astype(float)
    damp = periodic(rng, n, S, 30)[0]
    hang = np.clip((damp - 0.66) * 40, 0, 12) * (0.4 + 0.6 * periodic(rng, n, S, 4)[0])
    grown = (ys > 6) & (ys < 7 + hang) & (hang > 1.5)
    put(img, grown, paint(3.6 - 0.28 * (ys - 6) + 0.7 * periodic(rng, n, S, 4), ALGAE))
    for _ in range(n // 30):
        cx, cy, r = rng.random() * n, 5 + rng.random() * 5, 1.5 + rng.random() * 1.1
        du = (xs - cx + n / 2) % n - n / 2
        ramp, base = (CORAL, 2.6) if rng.random() < 0.5 else (CRUST, 5.6)
        d = np.hypot(du, ys - cy) / r
        put(img, (d >= 1) & (np.hypot(du, ys - cy - 0.7) < r + 0.6), CRUST[1])
        put(img, d < 1, paint(base - 1.2 * (ys - cy) / r, ramp))
    return img


def deck_top(rng: rng_t, n: int) -> np.ndarray:
    """The deck's edge beam under a mat of algae."""
    img = layer(n, S)
    ys, xs = np.mgrid[0:S, 0:n].astype(float)
    put(img, ys < 19, WOOD[1])
    put(img, ys < 17, WOOD[0])
    grain = np.repeat(periodic(rng, n // 8, S, 3), 8, axis=1)
    tone = 4.6 - 0.09 * ys + np.where(grain > 0.6, -0.6, np.where(grain < 0.3, 0.4, 0))
    tone = np.where(ys >= 14, 2.4, tone)
    put(img, ys < 15.5, paint(tone, WOOD))
    for t in range(0, n, S):  # iron bolts and the ends of the beams
        x = t + 9 + int(rng.integers(0, 14))
        put(img, np.hypot(xs - x, ys - 11) < 1.9, LIMESTONE[1])
        put(img, np.hypot(xs - x + 0.4, ys - 10.4) < 1.1, LIMESTONE[5])
    for x in (int(n * 0.31), int(n * 0.83)):
        put(img, (xs == x) & (ys < 15.5), WOOD[0])
        put(img, (xs == x + 1) & (ys < 15.5), WOOD[6])
    x = 0.0
    while x < n:  # tufts hanging over it
        half, length = 1.4 + rng.random() * 1.8, 4.5 + 7.5 * rng.random() ** 1.6
        du = (xs - x + n / 2) % n - n / 2
        lock = np.abs(du) <= half * np.sqrt(np.clip(1 - (ys / length) ** 2, 0, 1))
        put(img, lock & (ys < length), paint(4.4 - 3.1 * ys / length - 0.7 * (du < -0.3), ALGAE))
        x += 1.6 + rng.random() * 1.7
    put(img, ys < wave(rng, n, 5, 1.2, 3.2), ALGAE[4])
    img[ys < np.floor(wave(rng, n, 7, 0, 1.8))] = 0
    return img


def post(rng: rng_t, n: int, depth: int, light: float) -> np.ndarray:
    """A strip `n` long: the squared timber that ends the planks, bolted on."""
    img = layer(n, depth)
    vs, us = np.mgrid[0:depth, 0:n].astype(float)
    put(img, vs < 15, WOOD[1])
    put(img, vs < 13.5, WOOD[0])
    grain = np.repeat(periodic(rng, n // 8, depth, 3), 8, axis=1)
    tone = 4.3 + light + np.where(grain > 0.62, -0.7, np.where(grain < 0.3, 0.4, 0))
    tone += np.where(vs < 2, 1.2 * (1 + light), 0) - np.where(vs > 10, 1.3, 0)
    put(img, vs < 12.5, paint(tone, WOOD))
    for t in range(n // S):
        u = t * S + 7 + int(rng.integers(0, 18))
        put(img, np.hypot(us - u, vs - 6) < 1.9, LIMESTONE[1])
        put(img, np.hypot(us - u + 0.4, vs - 5.6) < 1.1, LIMESTONE[5])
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
    look = GROUND[kind]
    ramp, sizes, base = look.ramp, look.stones, look.base

    def row(i: int, strip: np.ndarray) -> None:
        out[i * S : i * S + strip.shape[0], : strip.shape[1]] = strip

    depth = 20
    row(EDGE_ROWS[0], look.top(rng, n))
    under = rim_stones(rng, n, depth, ramp, -0.5, sizes, base - 1.7) if sizes else post(rng, n, depth, -0.9)
    row(EDGE_ROWS[1], np.concatenate([layer(n, S - depth), under[::-1]]))
    # Side strips are drawn lying down; their tiles stand one after the other in the row
    for i, flip in ((EDGE_ROWS[2], False), (EDGE_ROWS[3], True)):
        if sizes:
            side = rim_stones(rng, n, depth, ramp, 0.25, sizes, base - 0.4).transpose(1, 0, 2)
            side = lit_from_above(side, ramp, flip)
        else:
            side = post(rng, n, depth, 0.0).transpose(1, 0, 2)
        if look.growth is not None:
            overgrow(rng, side, look.growth)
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
        )[::fy, ::fx] * (sizes is not None)
    # At an inner corner two edges run into the wall: the level one, then the upright one
    for c, (fx, fy) in enumerate(((1, 1), (-1, 1), (1, -1), (-1, -1))):
        for sideways, side in ((True, TOP if fy > 0 else BOTTOM), (False, LEFT if fx > 0 else RIGHT)):
            y = (RUN_ON + 2 * c + (not sideways)) * S
            for t in range(0, n, S):
                strip = out[side * S : (side + 1) * S, t : t + S].copy()
                if look.loose and side == TOP:  # the mat stops at the wall, only its shadow goes on
                    strip[strip[..., 3] > 0, :3] = ramp[1]
                out[y : y + S, t : t + S] = run_on(rng, strip, ramp[0], sideways, fx, fy)
    return out


# --- buried in the ground --------------------------------------------------

ROOT = rgb("24131f", "3b2027", "56312c", "734733", "93643f", "b08552")
LIANA = rgb("171c1a", "2e3127", "4c4a35", "6e6446", "918160", "b8a882")  # old roots, grey under the moss
BONE = rgb("2a1a26", "5a4343", "806459", "a58a73", "c4ab8b", "ddcba6")
CRYSTAL = rgb("16233f", "1d4a6b", "2580a0", "43b7c8", "8fe6e2", "e6fffa")
SHELL = rgb("20223a", "464a63", "686a7c", "8d8b92", "b3aca6", "d6cdbd")
EMBER = rgb("4a1220", "8c2a26", "cf5530", "f58a48", "ffc27c", "fff0cc")
FOSSIL = {"sand": BONE, "mars": rgb("2b1220", "5a2730", "85403a", "ac5f48", "cc8460", "e8ae84")}
JADE = rgb("0c3038", "12584e", "1f8a66", "4cc284", "a4f0ac", "f0ffe0")
GEMS = {"stone": CRYSTAL, "mars": EMBER, "jungle": JADE}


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
    ramp, base = (PEBBLE, 2.3) if kind == "grass" else (GROUND[kind].ramp, 3.6)
    side = -1 if flip else 1
    rx, ry = (17.0, 15.0) if f.w == 2 * S else (24.0, 17.0)
    rock(f, rng, f.w / 2 + side * rx * 0.72, f.h * 0.52, rx * 0.55, ry * 0.62, ramp, base - 0.4)
    rock(f, rng, f.w / 2 - side * rx * 0.2, f.h * 0.52, rx, ry, ramp, base)
    rock(f, rng, f.w / 2 - side * rx * 1.05, f.h * 0.52 + ry * 0.62, 5.5, 4.5, ramp, base)


def roots(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    bark = LIANA if kind == "jungle" else ROOT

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
        f.tube(pts, bark, 2.9 if r > 2.2 else 2.4)

    n = 2 if f.w < 4 * S else 3
    for i in range(n):
        x = f.w * (i + 0.5) / n + (rng.random() - 0.5) * 12
        grow(x, 5 + 7 * rng.random(), (rng.random() - 0.5) * 40, f.h * (0.75 + 0.2 * rng.random()), 5.2 - 0.8 * (i % 2))


def rootlet(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    bark = LIANA if kind == "jungle" else ROOT
    main = curve((7, 14), (f.w - 8, 17), 4, 2.6, 0.9)
    f.tube(curve(main[4][:2], (main[6][0], 25), 2, 1.3, 0.8), bark, 2.3)
    f.tube(main, bark, 2.9)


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
    f.lay(mask, tone, FOSSIL.get(kind, SHELL))


def prism(f: Find, x: float, y: float, length: float, half: float, lean: float, ramp: np.ndarray | None = None) -> None:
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
    f.lay(mask, tone, CRYSTAL if ramp is None else ramp)


def crystals(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    cx, cy = f.w / 2, f.h * 0.72
    rise = 1.0 if f.h == 2 * S else 1.35
    spread = [(-17, 17, 3.6, -0.62), (17, 19, 3.8, 0.6), (-9, 26, 4.6, -0.26), (10, 24, 4.2, 0.3), (0, 33, 5.6, 0.04)]
    if f.w == 4 * S:
        spread = [(-37, 12, 3.0, -0.5), (36, 14, 3.2, 0.42), (-28, 17, 3.4, -0.3)] + spread
    for x, length, half, lean in spread:
        x, lean = (-x, -lean) if flip else (x, lean)
        prism(f, cx + x, cy + abs(x) * 0.06, length * rise * (0.9 + 0.2 * rng.random()), half, lean, GEMS[kind])
    # The bed they grow from
    for x, _, _, _ in spread:
        rock(f, rng, cx + (-x if flip else x), cy + 3, 7.5, 5.0, GROUND[kind].ramp, 3.0)


def shard(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    lean = -0.35 if flip else 0.35
    prism(f, 20 if flip else 12, 23, 12, 2.6, -lean, GEMS[kind])
    prism(f, 16, 24, 17, 3.4, lean, GEMS[kind])


def pebbles(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    ramp, base = (PEBBLE, 2.4) if kind == "grass" else (GROUND[kind].ramp, 3.7)
    for x, y, r in ((15, 17, 6.8), (31, 19, 5.0), (47, 14, 3.8)):
        rock(f, rng, f.w - x if flip else x, y, r, r * 0.8, ramp, base)


def niche(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    """A hollow: its upper rim throws a shadow, light catches the lower lip."""
    ramp = GROUND[kind].ramp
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
    elif kind == "sand":  # a buried jar and coins
        jar = np.hypot((f.xs - cx + (8 if flip else -8)) / 7, (f.ys - cy - 6) / 8.5) < 1
        neck = (np.abs(f.xs - cx + (8 if flip else -8)) < 3.4) & (np.abs(f.ys - cy + 4) < 3)
        f.lay(jar | neck, 4.4 - (f.ys - cy) * 0.16, SANDSTONE, seam=False)
        for x, y in ((-9, 13), (-5, 14), (-13, 14), (-8, 10)):
            coin = np.hypot((f.xs - cx - (-x if flip else x)) / 2.6, f.ys - cy - y) < 1.3
            f.lay(coin, np.full(f.xs.shape, 6.2), DUNE, seam=False)
    elif kind == "mars":
        for x, length, lean in ((-12, 11, -0.4), (-5, 17, -0.1), (3, 13, 0.2), (10, 9, 0.5)):
            prism(f, cx + (-x if flip else x), cy + 15, length, 2.8, -lean if flip else lean, EMBER)
    else:  # glowing mushrooms, polyps in the sea
        for x, r in ((-13, 4.5), (-3, 6.0), (10, 5.0)):
            x, base = cx + (-x if flip else x), cy + 13
            f.tube([(x, base, 1.3), (x, base - r * 1.5, 1.2)], CRYSTAL, 2.2, seam=False)
            cap = (np.hypot((f.xs - x) / r, (f.ys - base + r * 1.5) / (r * 0.8)) < 1) & (f.ys < base - r * 1.4)
            f.lay(cap, 4.0 - (f.ys - base + r * 2.2) * 0.35, CRYSTAL, seam=False)


def bone(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    a, b = ((12, 20), (52, 13)) if flip else ((12, 13), (52, 20))
    for (x, y), way in ((a, -1), (b, 1)):
        f.tube([(x, y - 2.6, 3.0), (x + way * 0.6, y - 2.6, 3.0)], BONE, 2.9)
        f.tube([(x, y + 2.6, 3.0), (x + way * 0.6, y + 2.6, 3.0)], BONE, 2.6)
    f.tube(curve(a, b, 1.5, 2.3, 2.3), BONE, 2.9)


def geode(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    """A split nodule: a rind of rock around a hollow full of crystals."""
    cx, cy = f.w / 2, f.h / 2
    rock(f, rng, cx, cy, 23, 22, GROUND[kind].ramp, 3.6)
    ang = np.arctan2(f.ys - cy, f.xs - cx)
    d = np.hypot(f.xs - cx, f.ys - cy) / (1 + 0.07 * np.cos(5 * ang + flip) + 0.05 * np.cos(3 * ang))
    put(f.img, d < 15.5, GROUND[kind].ramp[0])
    teeth = np.abs((ang * 11 / math.pi + 0.5 * flip) % 2 - 1)  # points towards the middle
    inside = (d < 14.5) & (d > 6 + 5.5 * teeth)
    put(f.img, inside, paint(4.3 - 1.7 * np.sin(-ang) - 2.2 * teeth + 0.03 * d, GEMS[kind]))
    put(f.img, (d < 14.5) & (d > 13.2), GEMS[kind][1])


def coral(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    """A petrified brain coral, and a branch beside it where there is room."""
    r = 25.0 if f.w == 3 * S else 17.0
    cx, cy = f.w * (0.42 if flip else 0.58) if f.w == 3 * S else f.w / 2, f.h - r - 6
    dx, dy = f.xs - cx, f.ys - cy
    d = np.hypot(dx, dy * 1.08) / r
    bend = 5 * np.sin(dx / 6.5 + 1.5 * flip) + 4 * np.sin(dy / 5.5 + dx / 13)
    groove = np.sin((dy * 0.9 + bend) * 2 * math.pi / 8.5)
    tone = 3.7 - 1.7 * (0.4 * dx + 0.9 * dy) / r - np.where(groove < -0.25, 1.4, 0) + np.where(groove > 0.7, 0.6, 0)
    if f.w == 3 * S:
        x, way = (f.w - 14, -1) if flip else (14, 1)
        f.tube(curve((x, f.h - 8), (x + way * 6, 26), 5 * way, 4.2, 2.4), LIMESTONE, 3.4)
        f.tube(curve((x + way * 2, 58), (x + way * 20, 30), -4 * way, 2.8, 1.8), LIMESTONE, 3.4)
        f.tube(curve((x + way * 2, 44), (x - way * 5, 28), 2 * way, 2.4, 1.6), LIMESTONE, 3.4)
    f.lay((d < 1) & (f.ys < f.h - 8), tone, LIMESTONE)


def wall(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    """Courses of a sunken building's hewn blocks, broken off at one side."""
    high = 15
    for r in range((f.h - 12) // high):
        y = f.h - 8 - (r + 1) * high
        x = 8 - (r % 2) * 13
        while x < f.w - 8:
            w = int(rng.integers(22, 33))
            left, right = max(x, 7), min(x + w, f.w - 7)
            far = (right if not flip else f.w - left) / f.w + r * high / f.h * 0.75
            if right - left > 6 and far < 1.12 + 0.25 * (rng.random() - 0.5):
                dx = np.minimum(f.xs - left, right - 2 - f.xs)
                dy = np.minimum(f.ys - y, y + high - 2 - f.ys)
                worn = 0.7 * np.sin(f.xs * 0.9 + r) + 0.5 * np.sin(f.ys * 1.3 + x)
                block = (dx >= 0) & (dy >= 0) & (dx + dy > 2.0 + worn)
                tone = np.full(f.xs.shape, 3.1 + 0.8 * rng.random())
                tone = np.where(f.ys - y < 2, tone + 1.2, np.where(y + high - 3 - f.ys < 2, tone - 1.0, tone))
                f.lay(block, tone, LIMESTONE)
            x += w
    ys, xs = f.ys, f.xs
    for _ in range(f.w // 24):  # algae in the joints
        cx, cy = 14 + rng.random() * (f.w - 28), 14 + rng.random() * (f.h - 26)
        spot = (np.hypot((xs - cx) / 1.7, ys - cy) < 2.6 + 0.8 * np.sin(xs * 1.7)) & (f.img[..., 3] > 0)
        put(f.img, spot, paint(1.9 - 0.4 * (ys - cy), ALGAE))


def shell(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    cx, cy = 16, 23
    dx, dy = f.xs - cx, f.ys - cy
    ang = np.arctan2(dx, -dy)
    r = np.hypot(dx, dy)
    rim = 15 + 0.9 * np.cos(ang * 12)
    fan = (r < rim) & (np.abs(ang) < 1.05)
    tone = 3.6 + 0.9 * np.sign(np.cos(ang * 12)) - 0.8 * np.sin(ang) * (-1 if flip else 1) - 0.03 * r
    f.lay(fan, tone, SHELL)
    f.lay((np.abs(dx) < 4.5) & (np.abs(dy) < 1.6), 3.8 - dy * 0.5, SHELL)


def idol(f: Find, rng: rng_t, kind: str, flip: bool) -> None:
    """The stone face of a guardian, a dragon's: horns, heavy brows, a broad nose, teeth."""
    ramp = GROUND[kind].ramp
    cx, cy = f.w / 2, f.h / 2 + 3
    x, y = np.abs(f.xs - cx), f.ys - cy  # both halves alike
    worn = periodic(rng, f.w, f.h, 7)
    head = (x / 33) ** 3.4 + (np.abs(y) / 32) ** 3.4 < 1 - 0.12 * (y > 14) * (x / 33)
    tone = 3.7 - 0.9 * (y / 32) - 0.8 * (x / 34) ** 2 - 0.7 * (worn > 0.72)
    f.lay(head, tone, ramp)
    for side in (-1, 1):  # horns that curl out over the head
        horn = [(cx + side * 16, cy - 25, 6.0), (cx + side * 27, cy - 31, 4.8), (cx + side * 33, cy - 37, 3.4)]
        f.tube(horn + [(cx + side * 34, cy - 44, 1.4)], ramp, 4.4)
        f.tube(curve((cx + side * 5, cy - 9), (cx + side * 28, cy - 14), side * -5, 4.6, 2.8), ramp, 5.2)  # brow
        f.lay(np.hypot(f.xs - cx - side * 15, (f.ys - cy + 3) * 1.15) < 7.5, np.full(f.xs.shape, 0.4), ramp)
        lit = 5.4 - (f.ys - cy + 3) * 0.32
        f.lay(np.hypot(f.xs - cx - side * 15, f.ys - cy + 2) < 4.4, lit, ramp, seam=False)
        put(f.img, np.hypot(f.xs - cx - side * 14, f.ys - cy + 1) < 1.6, ramp[0])
        f.tube(curve((cx + side * 9, cy + 9), (cx + side * 27, cy + 14), side * -4, 2.0, 1.2), ramp, 4.8)  # cheek
    f.tube([(cx, cy - 8, 3.0), (cx, cy + 4, 5.0), (cx, cy + 9, 6.0)], ramp, 5.0)  # nose
    for side in (-1, 1):
        put(f.img, np.hypot(f.xs - cx - side * 3.4, f.ys - cy - 10) < 1.5, ramp[0])
    mouth = (x < 21) & (np.abs(y - 20 + (x / 11) ** 2) < 4.8)
    f.lay(mouth, np.full(f.xs.shape, 0.5), ramp)
    tooth = mouth & (np.abs((x + 3.5) % 7 - 3.5) < 2.6) & (y - 20 + (x / 11) ** 2 < 2.8 - 4.4 * (np.abs(x - 14) > 3))
    put(f.img, tooth, paint(5.6 - 0.35 * (y - 18), ramp))
    # Moss on the brow and down one cheek
    damp = periodic(rng, f.w, f.h, 13)
    away = y + (12 - 26 * ((f.xs > cx) == flip)) * (x / 34)
    grown = (f.img[..., 3] > 0) & (damp > 0.62 + (away + 26) / 44)
    put(f.img, grown, paint(3.9 - (y + 30) * 0.05 + 1.4 * (worn - 0.5), CUSHION))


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


FINDS = {
    fn.__name__: fn
    for fn in (boulder, roots, rootlet, skeleton, ammonite, crystals, shard, pebbles, niche)
    + (bone, geode, coral, wall, shell, idol)
}


def finds(kind: str) -> np.ndarray:
    """The atlas scripts/deep_detail.py cuts its features from."""
    rows = CATALOG[kind]
    out = layer(slot_x(kind, len(rows)) * S, VARIANTS * CATALOG_H * S)
    for v in range(VARIANTS):
        for i, item in enumerate(rows):
            f = Find(item.w, item.h, GROUND[kind].ramp[0])
            FINDS[item.name](f, np.random.default_rng(100 * GROUND[kind].seed + 10 * v + i), kind, bool(v))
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


class Look(NamedTuple):
    seed: int
    ramp: np.ndarray
    fill: Callable[[rng_t], np.ndarray]
    top: Callable[[rng_t, int], np.ndarray]
    stones: Optional[tuple[float, float]]  # smallest and largest along the other edges; None: timber
    base: float  # their tone, in ramp steps
    loose: bool = True  # what lies on top stops at a wall
    growth: Optional[np.ndarray] = None  # algae on the sides


GROUND = {
    "grass": Look(3, EARTH, earth_fill, grass_top, (3.0, 6.0), 4.6),
    "stone": Look(5, ROCK, stone_fill, stone_top, (4.0, 9.0), 4.2, loose=False),
    "sand": Look(7, SANDSTONE, bedded_fill, sand_top, (3.0, 7.5), 4.7),
    "mars": Look(11, BASALT, basalt_fill, dust_top, (3.4, 8.0), 5.1),
    "reef": Look(13, LIMESTONE, limestone_fill, crust_top, (3.0, 7.0), 4.5, growth=ALGAE),
    "jungle": Look(19, TEMPLE, temple_fill, moss_top, (4.0, 8.5), 4.6, growth=CUSHION),
    "wreck": Look(17, WOOD, plank_fill, deck_top, None, 4.0, growth=ALGAE),
}

# Where the edges start in their kind's random numbers (draws to skip, half a draw left over),
# so they stay as they are whatever the insides use
EDGES_FROM = {"grass": (44680, None), "stone": (16249, 2236635722)}


def build(kind: str) -> tuple[np.ndarray, np.ndarray]:
    look = GROUND[kind]
    fill = look.fill(np.random.default_rng(look.seed))
    skip, left_over = EDGES_FROM.get(kind, (1 << 20, None))
    bits = np.random.PCG64(look.seed).advance(skip)
    if left_over is not None:
        bits.state = {**bits.state, "has_uint32": 1, "uinteger": left_over}
    return fill, edges(kind, np.random.Generator(bits))


def save(img: np.ndarray, root: str, rel: str) -> None:
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    Image.fromarray(img).save(path, optimize=True)


def generate() -> None:
    for kind in GROUND:
        fill, over = build(kind)
        for img, name in ((fill, kind), (over, f"{kind}-edges")):
            save(img, HIGH, f"ground/{name}.png")
            save(shrink(img), LOW, f"ground/{name}.png")
        for i, tile in enumerate(tiles(fill, over)):
            save(tile, HIGH, f"tiles/{kind}/{i}.png")
            save(shrink(tile), LOW, f"tiles/{kind}/{i}.png")
        if kind not in CATALOG:
            continue
        buried = finds(kind)
        save(buried, HIGH, f"deep/{kind}.png")
        save(shrink(buried), LOW, f"deep/{kind}.png")


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--preview", default=None, help="write the pictures here instead")
    ap.add_argument("--only", nargs="*", choices=GROUND, default=None, help="these kinds only (with --preview)")
    args = ap.parse_args()
    if not args.preview:
        generate()
        return
    backdrop = np.array((74, 160, 220), np.uint8)
    parts = []
    for kind in args.only or GROUND:
        fill, over = build(kind)
        shown = np.where(over[..., 3:] > 0, over[..., :3], backdrop)
        parts += [fill, np.pad(shown, ((0, 0), (0, fill.shape[1] - shown.shape[1]), (0, 0)))]
        if kind not in CATALOG:
            continue
        buried = finds(kind)
        ground_under = np.tile(fill, (1, 2, 1))[: buried.shape[0], : buried.shape[1]]
        shown = np.where(buried[..., 3:] > 0, buried[..., :3], ground_under)
        parts.append(np.pad(shown[:, : fill.shape[1]], ((0, 0), (0, max(0, fill.shape[1] - shown.shape[1])), (0, 0))))
        parts.append(np.pad(shown[:, fill.shape[1] :], ((0, 0), (0, 2 * fill.shape[1] - shown.shape[1]), (0, 0))))
    Image.fromarray(np.vstack(parts)).save(args.preview)


if __name__ == "__main__":
    main()
