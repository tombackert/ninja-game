"""The small things: what lies on and hangs under the ground, torches, the water's crest, particles.

Drawn with the limbs and light of the figures (tools/gen_figures.py), at two
pixels per game pixel for HD graphics (data/images_hd) and at one (data/images):

    tiles/decor/0-11.png               flowers (0-2), crate (3), cactus, bones,
                                       Mars rocks, crystals (7), weed, coral,
                                       starfish and shell, anemone (16x16)
    dressing/<tileset>-top.png         tufts, pebbles, dust, weed: a row of 16x16 pictures,
                                       standing on their lower edge (scripts/dressing.py)
    dressing/<tileset>-under.png       roots, vines, stalactites: hanging from the upper edge
    tiles/torch/0-2.png                a burning torch (16x16)
    tiles/water/0-4.png                still water and its four currents, for the editor (16x16)
    water/surface/0-3.png              the crest of calm water (16x4, tileable)
    particles/leaf, particle, drop, bubble    a leaf, dust, spray, a bubble, frame by frame
    breath.png, breath-low.png         the breath meter's bubbles (5x5)

Usage:
    python tools/gen_small_decor.py [--preview PATH [--low]]
"""

from __future__ import annotations

import argparse
import math
from typing import Callable

from gen_figures import BONE, HIGH, LOW, Canvas, rgb, sheet, write
from gen_hazard_art import EMBER, IRON, STEEL, WOOD, bevel, box, disc, outline
import numpy as np
from PIL import Image

GRASS = rgb("1e5a3c", "2f8a45", "54b84c", "92dc5c", "d2f48c")
STRAW = rgb("7a5a30", "a47e40", "ccaa58", "ecd488", "fff0b8")
KELP = rgb("0f4f50", "1a7462", "34a070", "70cc82", "b8f0a0")
CACTUS = rgb("1e5240", "2c7a4a", "4aa454", "82cc66", "c4ec94")
ROCKS = {
    "stone": rgb("22233c", "383c5a", "565c7e", "8088a6", "b4bcd0"),
    "sand": rgb("704428", "a06c3c", "d09c58", "f0c884", "ffe8b4"),
    "mars": rgb("4c1c1e", "7e3024", "b04c30", "dc7844", "ffb074"),
    "reef": rgb("46506a", "7c8894", "b8b49c", "e4dab4", "fff6d8"),
    "jungle": rgb("212d2a", "405041", "66724f", "9a9c6c", "d0cc9a"),
}
MOSS = rgb("0f4640", "1c6e4c", "3a9a52", "7ccc58", "c4ee72")
CORAL = rgb("8a2450", "c83c68", "f0688a", "ffa0b0", "ffd8d8")
ANEMONE = rgb("4c2c74", "7848a4", "a874cc", "d8a8ec")
ORANGE = rgb("a04028", "dc6c34", "ff9c4c", "ffd084")
ICE = rgb("1c6884", "3ca4c0", "80dce4", "d4fcfc")
Draw = Callable[[Canvas], None]


def tile(draw: Draw, scale: float, w: int = 32, h: int = 32, edge: bool = False) -> Image.Image:
    c = Canvas(scale, w, h)
    draw(c)
    if edge:
        outline(c, (30, 26, 48))
    c.keep |= c.on
    return c.image()


def few(c: Canvas, ramp) -> list:
    """The tones of `ramp` for thin shapes: only two at one pixel per game pixel, where more read as noise."""
    return list(ramp) if c.scale == 1 else list(ramp)[1:3]


def blade(c: Canvas, x: float, lean: float, high: float, ramp, base: float = 32, width: float = 1.4) -> None:
    pts = [(x + lean * t * t, base - high * t) for t in (0, 0.35, 0.7, 1.0)]
    c.limb(pts, [width, width, width * 0.8, 0.7 if c.scale == 1 else 1.0], ramp, contact=0.3)


def tuft(seed: int, ramp, flower=None, blades: int = 6, tall: float = 8.0) -> Draw:
    def draw(c: Canvas) -> None:
        rng = np.random.default_rng(seed)
        mid = rng.uniform(11, 20)
        for i in range(blades):
            t = (i + 0.5) / blades * 2 - 1
            high = tall * rng.uniform(0.7, 1.15) * (1 - 0.45 * abs(t))
            blade(c, mid + t * blades * 0.8, t * 5 + rng.uniform(-1, 1), high, ramp)
        if flower:
            x = mid + rng.uniform(-3, 3)
            blade(c, x, 1.0, tall + 5, ramp, width=1.0 if c.scale == 1 else 1.3)
            bloom(c, x + 1, 32 - tall - 6, flower, 1.9)

    return draw


def bloom(c: Canvas, x: float, y: float, petals, r: float) -> None:
    if c.scale < 1:
        disc(c, x, y, 2.0, petals[1:3], 0)
        disc(c, x, y - 1, 1.0, rgb("ffe88c"), 0)
        return
    for i in range(5):
        a = i * math.tau / 5 - 0.6
        disc(c, x + math.cos(a) * r, y + math.sin(a) * r, 1.35, petals, 0.25)
    disc(c, x, y, 1.0, rgb("ffd048", "fff0a0"), 0)


def pebbles(seed: int, ramp, moss: bool = False, big: float = 1.0) -> Draw:
    def draw(c: Canvas) -> None:
        rng = np.random.default_rng(seed)
        n = int(rng.integers(2, 5))
        x = rng.uniform(4, 9)
        for i in range(n):
            rx, ry = rng.uniform(2.0, 4.4) * big, rng.uniform(1.4, 3.0) * big
            stone(c, x + rx, 32.5 - ry * 0.8, rx, ry, ramp)
            if moss and i % 2 == 0:
                c.limb([(x + rx - 1.5, 32 - ry * 1.7), (x + rx + 1.5, 32 - ry * 1.7)], [1.1, 1.0], GRASS[1:4], 0)
            x += rx * 2 + rng.uniform(0.5, 4)
            if x > 25:
                break

    return draw


def stone(c: Canvas, x: float, y: float, rx: float, ry: float, ramp) -> None:
    dx, dy = (c.x - x) / rx, (c.y - y) / ry
    m = np.abs(dx) ** 2.6 + np.abs(dy) ** 2.6 < 1
    facet = np.where(dx * 0.7 - dy > 0.25, 0.24, np.where(dx * 0.4 + dy > 0.45, -0.24, 0.0))
    c.put(m, 0.52 + facet - dy * 0.1, ramp, 0.4)


def dust(seed: int, ramp) -> Draw:
    def draw(c: Canvas) -> None:
        rng = np.random.default_rng(seed)
        mid, half, high = rng.uniform(13, 19), rng.uniform(6, 11), rng.uniform(3, 5.5)
        d = np.clip(1 - np.abs(c.x - mid) / half, 0, 1)
        crest = 32 - high * d * d * (3 - 2 * d)
        c.put((c.y >= crest) & (d > 0), 0.92 - (c.y - crest) * 0.1 + (c.x - mid) * 0.012, ramp[1:])

    return draw


def weed(seed: int, high: float = 14.0) -> Draw:
    def draw(c: Canvas) -> None:
        rng = np.random.default_rng(seed)
        for i in range(int(rng.integers(2, 4))):
            x, h, p = 9 + i * 6 + rng.uniform(-1.5, 1.5), high * rng.uniform(0.6, 1.1), rng.uniform(0, 6)
            pts = [(x + 1.8 * math.sin(t * 5 + p) * (0.3 + t), 32 - h * t) for t in np.linspace(0, 1, 7)]
            c.limb(pts, [1.3] * 6 + [0.9], few(c, KELP), contact=0.35)
            for k, (px, py) in enumerate(pts[1:-1] if c.scale == 1 else pts[2:-1:2]):
                side = 1 if (k + i) % 2 else -1
                c.limb([(px, py), (px + side * 2.8, py - 2.6)], [1.2, 0.8], few(c, KELP[1:]), contact=0.2)

    return draw


def root(seed: int, ramp) -> Draw:
    def draw(c: Canvas) -> None:
        rng = np.random.default_rng(seed)
        for _ in range(int(rng.integers(1, 4))):
            x, y = rng.uniform(5, 26), -1.0
            pts = [(x, y)]
            for _ in range(4):
                x, y = x + rng.uniform(-2.2, 2.2), y + rng.uniform(2, 4.5)
                pts.append((x, y))
            c.limb(pts, [1.5, 1.4, 1.2, 1.0, 0.8 if c.scale == 1 else 1.0], few(c, ramp), contact=0.2)
            c.limb([pts[2], (pts[2][0] + rng.choice((-3.5, 3.5)), pts[2][1] + 3)], [1.0, 0.8], few(c, ramp), contact=0)

    return draw


def vine(seed: int, ramp) -> Draw:
    def draw(c: Canvas) -> None:
        rng = np.random.default_rng(seed)
        x, high = rng.uniform(8, 23), rng.uniform(15, 25)
        pts = [(x + 1.6 * math.sin(t * 4 + seed), -1 + high * t) for t in np.linspace(0, 1, 7)]
        c.limb(pts, [1.1] * 6 + [0.8], few(c, ramp[:3]), contact=0.2)
        for k, (px, py) in enumerate(pts[1:] if c.scale == 1 else pts[1::2]):
            side = 1 if k % 2 else -1
            c.limb([(px, py), (px + side * 2.4, py + 2.2)], [1.5, 0.9], few(c, ramp[1:]), contact=0.3)

    return draw


def stalactite(seed: int, ramp) -> Draw:
    def draw(c: Canvas) -> None:
        rng = np.random.default_rng(seed)
        spots = [(rng.uniform(9, 14), rng.uniform(8, 13)), (rng.uniform(19, 25), rng.uniform(4, 8))]
        for x, high in spots[: int(rng.integers(1, 3))]:
            half = high * rng.uniform(0.32, 0.45)
            t = (c.y + 1) / high
            edge = half * np.clip(1 - t, 0, 1) ** 1.2 * (1 + 0.12 * np.sin(c.y * 1.6 + seed)) + 0.5 / c.scale * 0.6
            d = c.x - x
            m = (np.abs(d) < edge) & (t < 1)
            c.put(m, 0.5 + 0.34 * d / np.maximum(edge, 0.5) - 0.2 * (c.y < 2), ramp[:4])

    return draw


# --- decor ---------------------------------------------------------------------


def flowers(seed: int, petals) -> Draw:
    def draw(c: Canvas) -> None:
        rng = np.random.default_rng(seed)
        for i, x in enumerate((7, 15.5, 24)):
            high = (15, 21, 12)[(i + seed) % 3]
            blade(c, x, rng.uniform(-2.5, 2.5), high * 0.55, GRASS)
            blade(c, x + 2, rng.uniform(1, 4), high * 0.4, GRASS)
            lean = rng.uniform(-1.5, 1.5)
            blade(c, x, lean, high, GRASS[:4], width=1.0 if c.scale == 1 else 1.3)
            bloom(c, x + lean, 31 - high, petals[i % len(petals)], 2.0)

    return draw


def crate(c: Canvas) -> None:
    bevel(c, 0, 0, 32, 32, WOOD, 0.5, 2.5)
    bevel(c, 5, 5, 27, 27, WOOD[:3], 0.4, 1.5, contact=0.5)
    c.limb([(7, 25), (25, 7)], [2.4, 2.4], WOOD, contact=0.5)
    for x in (3, 28):
        for y in (3, 28):
            disc(c, x, y, 1.2, STEEL[:4], 0.4)


def cactus(c: Canvas) -> None:
    c.limb([(7, 20), (7, 24.5), (15, 25)], [2.6, 2.6, 2.4], CACTUS, contact=0)
    c.limb([(25, 15), (25, 20.5), (17, 21)], [2.6, 2.6, 2.4], CACTUS, contact=0)
    c.limb([(16, 7), (16, 33)], [4.4, 4.6], CACTUS, contact=0.4)
    if c.scale == 1:
        for x, y0, y1 in ((13.6, 6, 32), (16.4, 4, 32), (19, 7, 32), (7, 19, 24), (25, 14, 20)):
            c.put((np.abs(c.x - x) < 0.6) & (c.y > y0) & (c.y < y1) & c.on, np.full(c.x.shape, 0.3), CACTUS)
        for x, y in ((12, 11), (18, 9), (14, 17), (20, 15), (16, 24), (12, 27), (20, 27), (5, 21), (26, 17)):
            c.put(box(c, x, y, x + 1, y + 1), np.full(c.x.shape, 0.9), CACTUS)
    bloom(c, 17, 3, rgb("c83c78", "ff78a4", "ffb8cc"), 1.6)


def bones(c: Canvas) -> None:
    c.limb([(9, 24), (14, 24)], [6.0, 6.2], BONE, contact=0.4)
    c.limb([(10, 29.5), (15, 29.5)], [2.6, 2.4], BONE, contact=0.3)
    for x in (9.5, 15.5):
        disc(c, x, 25.4, 1.9, rgb("241c34"), 0)
    c.limb([(12.5, 28), (12.6, 28.6)], [0.7, 0.7], rgb("241c34"), 0)
    c.limb([(22, 30), (29, 28.4)], [1.2, 1.2], BONE, contact=0.4)
    for x, y in ((21.6, 28.8), (21.8, 31), (29, 27), (29.6, 29.4)):
        disc(c, x, y, 1.4, BONE, 0.2)


def mars_rocks(c: Canvas) -> None:
    ramp = ROCKS["mars"]
    stone(c, 25, 29, 5.4, 4.4, ramp)
    stone(c, 12, 27, 9.6, 8.6, ramp)
    stone(c, 21, 31, 3.0, 2.0, ramp)
    if c.scale == 1:
        c.limb([(11, 20), (9.6, 24), (11, 28)], [0.6, 0.8, 0.5], ramp[:1], contact=0)


def crystal(c: Canvas) -> None:
    for x, lean, high, half in ((7, -4, 14, 2.6), (24, 4, 16, 2.8), (16, 0, 25, 3.6), (11, -2, 19, 2.6)):
        tip = (x + lean, 30 - high)
        c.shape([(x - half, 30), (tip[0] - half * 0.8, tip[1] + 5), tip, (x, 30)], ICE, 0.35, contact=0.4)
        c.shape([(x, 30), tip, (tip[0] + half * 0.8, tip[1] + 5), (x + half, 30)], ICE, 0.75)
    stone(c, 16, 31, 13, 2.6, ROCKS["mars"])


def seaweed(c: Canvas) -> None:
    weed(3, 25)(c)


def coral(c: Canvas) -> None:
    for turn, high in ((-46, 15), (-24, 20), (2, 23), (26, 20), (48, 14)):
        a = math.radians(turn)
        mid = (16 + math.sin(a) * high * 0.5, 31 - math.cos(a) * high * 0.5)
        tip = (16 + math.sin(a * 1.15) * high, 31 - math.cos(a * 1.15) * high)
        c.limb([(16, 31), mid, tip], [2.0, 1.6, 1.4], CORAL, contact=0.4)
        fork = (mid[0] + math.sin(a + 0.7) * 6, mid[1] - math.cos(a + 0.7) * 6)
        c.limb([mid, fork], [1.3, 1.2], CORAL, contact=0.2)


def beach(c: Canvas) -> None:
    for i in range(5):
        a = i * math.tau / 5 - math.pi / 2 + 0.2
        c.limb([(9, 24.5), (9 + math.cos(a) * 6.4, 24.5 + math.sin(a) * 6.4)], [2.4, 1.1], ORANGE, contact=0.15)
    if c.scale == 1:
        for i in range(5):
            a = i * math.tau / 5 - math.pi / 2 + 0.2
            c.put(
                np.hypot(c.x - 9 - math.cos(a) * 3, c.y - 24.5 - math.sin(a) * 3) < 0.8, np.full(c.x.shape, 0.9), ORANGE
            )
    dx, dy = c.x - 24, c.y - 31
    r, a = np.hypot(dx, dy * 1.05), np.arctan2(dx, -dy)
    shell = (r < 7.4 + 0.5 * np.cos(a * 9)) & (dy < 0) & (np.abs(a) < 1.35)
    c.put(
        shell,
        0.66 + 0.2 * a - np.where(np.abs(np.mod(a * 9 / math.tau * 1.0, 1) - 0.5) < 0.16, 0.26, 0),
        ROCKS["reef"],
        0.4,
    )


def anemone(c: Canvas) -> None:
    for turn in (-62, -40, -20, 0, 20, 40, 62):
        a = math.radians(turn)
        pts = [
            (16 + math.sin(a) * 5, 21),
            (16 + math.sin(a) * 9, 14),
            (16 + math.sin(a) * 13 + 1, 9 + abs(turn) * 0.07),
        ]
        c.limb(pts, [1.6, 1.4, 1.5], ORANGE, contact=0.35)
    c.limb([(16, 23), (16, 33)], [6.2, 7.4], ANEMONE, contact=0.5)
    c.limb([(11, 21.5), (21, 21.5)], [1.8, 1.8], ANEMONE[1:], contact=0.3)


DECOR = [
    flowers(1, [rgb("8a4aa8", "c884e0", "f0c0ff"), rgb("4a68c0", "88a8f0", "c8dcff")]),
    flowers(2, [rgb("b03050", "f06878", "ffb0b0"), rgb("c86a28", "ffac50", "ffdc98")]),
    flowers(3, [rgb("c8506c", "ff8ca0", "ffc8d0"), rgb("8a4aa8", "c884e0", "f0c0ff")]),
    crate, cactus, bones, mars_rocks, crystal, seaweed, coral, beach, anemone,
]  # fmt: skip

EARTH = rgb("2c1a24", "4a2c2c", "6e4636", "94684a")
YELLOW, PINK = rgb("c88a28", "ffc84c", "fff0a4"), rgb("b84878", "f884a8", "ffc4d4")
DRESSING: dict[str, tuple[list[Draw], list[Draw]]] = {
    "grass": (
        [tuft(10 + i, GRASS, None if i < 7 else (YELLOW, PINK, YELLOW)[i - 7]) for i in range(10)],
        [root(30 + i, EARTH) for i in range(5)] + [vine(40 + i, GRASS) for i in range(3)],
    ),
    "stone": (
        [pebbles(50 + i, ROCKS["stone"], i % 3 == 0) for i in range(8)],
        [stalactite(60 + i, ROCKS["stone"]) for i in range(6)] + [vine(70 + i, GRASS) for i in range(2)],
    ),
    "sand": (
        [tuft(80 + i, STRAW, None, 7, 9) for i in range(4)]
        + [pebbles(90 + i, ROCKS["sand"]) for i in range(3)]
        + [dust(95 + i, ROCKS["sand"]) for i in range(2)],
        [stalactite(100 + i, ROCKS["sand"]) for i in range(4)] + [root(110 + i, ROCKS["sand"][:3]) for i in range(2)],
    ),
    "mars": (
        [pebbles(120 + i, ROCKS["mars"], False, 1.2) for i in range(5)]
        + [dust(130 + i, ROCKS["mars"]) for i in range(3)],
        [stalactite(140 + i, ROCKS["mars"]) for i in range(6)],
    ),
    "reef": (
        [weed(150 + i) for i in range(5)] + [pebbles(160 + i, ROCKS["reef"]) for i in range(3)],
        [vine(170 + i, KELP) for i in range(4)] + [stalactite(180 + i, ROCKS["reef"]) for i in range(2)],
    ),
    "jungle": (
        [pebbles(190 + i, ROCKS["jungle"], True, 1.2) for i in range(4)] + [tuft(200 + i, MOSS) for i in range(4)],
        [vine(210 + i, MOSS) for i in range(4)] + [root(220 + i, rgb("26241f", "4c4a35", "82734f")) for i in range(3)],
    ),
}


# --- torch, water, particles ------------------------------------------------------


def torch(frame: int) -> Draw:
    def draw(c: Canvas) -> None:
        """An iron basket on a post, its flame leaning in the draught."""
        sway = (-1.6, 0.4, 1.8)[frame]
        high = (11.5, 13.0, 10.5)[frame]
        for grow, ramp, tone in (
            (1.0, EMBER[1:2], 0),
            (0.76, EMBER[2:3], 0),
            (0.52, EMBER[3:4], 0),
            (0.28, EMBER[4:], 0),
        ):
            t = np.clip((14.5 - c.y) / (high * (0.45 + 0.55 * grow)), 0, 1)
            half = 4.6 * grow * np.sin(np.clip(t * 0.86 + 0.24, 0, 1) * math.pi) ** 0.85
            m = (np.abs(c.x - 16 - sway * t * t * 1.4) < half) & (c.y < 14.5) & (t < 1)
            c.put(m, np.full(c.x.shape, float(tone)), ramp)
        bevel(c, 14, 17, 18, 29, WOOD, 0.5, 1.2, contact=0.4)
        for y in (20, 25):
            c.put(box(c, 13, y, 19, y + 2), 0.75 - (c.y - y) * 0.2, IRON)
        c.shape([(10, 13), (22, 13), (19.5, 18), (12.5, 18)], IRON, 0.55, (0.02, -0.04), 0.4)
        bevel(c, 9, 12, 23, 14, IRON, 0.8, 1.0, contact=0.4)
        bevel(c, 9, 28, 23, 32, ROCKS["stone"], 0.55, 1.4, contact=0.4)

    return draw


SOOT, SPRAY = rgb("141020", "2c2640", "4a4462"), rgb("5cacdc", "a4daf4", "eaf8ff")
FOAM, MID, DEEP = rgb("eaf8ff"), rgb("a4daf4"), rgb("62aede")


def crest(frame: int) -> Draw:
    def draw(c: Canvas) -> None:
        """Small waves running along: a line of foam, light water under it."""
        a = (c.x + 0.5) / 32 * math.tau
        p = frame * math.tau / 4
        top = 1.5 + 1.1 * np.sin(a * 2 - p) + 0.5 * np.sin(a * 3 + p)
        thick = 1.8 + 0.9 * np.sin(a * 2 - p + 0.9)
        c.put(c.y >= top, np.zeros(c.x.shape), DEEP)
        c.put((c.y >= top) & (c.y < top + thick + 2.2), np.zeros(c.x.shape), MID)
        c.put((c.y >= top) & (c.y < top + thick), np.zeros(c.x.shape), FOAM)
        c.on &= (c.y < 5.2 + 1.6 * np.sin(a * 3 + p)) & c.on

    return draw


def leaf(frame: int) -> Draw:
    def draw(c: Canvas) -> None:
        """It turns over as it falls and grows smaller."""
        size = 4.0 * (1 - frame / 22)
        turn = frame * 0.7
        ux, uy = math.cos(turn), math.sin(turn) * 0.7
        flat = 0.42 + 0.3 * math.sin(frame * 1.1)
        dx, dy = c.x - 7.5 - 1.5 * math.sin(frame * 0.8), c.y - 8.5
        along, across = dx * ux + dy * uy, -dx * uy + dy * ux
        m = (np.abs(along) < size) & (
            np.abs(across) < np.maximum(size * flat * (1 - (along / size) ** 2), 0.6 / c.scale)
        )
        c.put(m, np.where(across < 0, 0.7, 0.4), GRASS[1:4])

    return draw


def puff(r: float, ramp) -> Draw:
    def draw(c: Canvas) -> None:
        d = np.hypot(c.x - 11, c.y - 11)
        c.put(d < r, 0.5 + 0.4 * (c.x - 11) / r * 0.42 - 0.4 * (c.y - 11) / r * 0.91, ramp)

    return draw


def bubble(r: float, w: int, ring=rgb("a8def8"), shine=rgb("f4fcff"), burst: bool = False) -> Draw:
    def draw(c: Canvas) -> None:
        mid = (w - 1) / 2 - (1 if 1.5 < r < 2.4 else 0)  # the second one is two pixels wide
        dx, dy = c.x - mid, c.y - mid
        d = np.hypot(dx, dy)
        if burst:
            spokes = np.abs(np.mod(np.arctan2(dy, dx) / math.tau * 6, 1) - 0.5) < 0.17
            c.put((np.abs(d - r) < 1.3) & spokes, np.zeros(c.x.shape), ring)
            return
        ring_at = np.abs(d - r + 0.9) < 0.9
        if c.scale < 1:  # a closed ring of whole pixels, 3, 5 or 7 wide
            wide = 2 * int(r / 1.5) - 2
            ring_at = (d > wide - 0.5) & (d < wide + 0.9)
        c.put(d < r if r < 2.4 else ring_at, np.zeros(c.x.shape), ring)
        if r >= 1.5:
            disc(c, mid - r * 0.38, mid - r * 0.4, 0.9 if c.scale == 1 else 1.0, shine, 0)

    return draw


def flow_icon(flow: int) -> Draw:
    """Water in the editor and in map pictures, with an arrow where it flows (right, left, up, down)."""

    def draw(c: Canvas) -> None:
        c.put(np.ones(c.x.shape, bool), 0.6 - c.y / 80, rgb("2c74b4", "3c8ccc", "54a4dc"))
        if not flow:
            return
        dx, dy = ((1, 0), (-1, 0), (0, -1), (0, 1))[flow - 1]
        tip = (16 + dx * 8, 16 + dy * 8)
        for a, b in (
            ((16 - dx * 8, 16 - dy * 8), tip),
            ((16 + dy * 6, 16 + dx * 6), tip),
            ((16 - dy * 6, 16 - dx * 6), tip),
        ):
            c.limb([a, b], [1.6, 1.6], rgb("d8f4ff"), 0)

    return draw


def strip(draws: list[Draw], scale: float) -> Image.Image:
    k = round(32 * scale)
    out = Image.new("RGBA", (k * len(draws), k))
    for i, draw in enumerate(draws):
        out.paste(tile(draw, scale), (i * k, 0))
    return out


def art(scale: float) -> dict[str, list[Image.Image]]:
    """Everything, by path: a list is a folder's frames."""
    out = {
        "tiles/decor": [tile(d, scale) for d in DECOR],
        "tiles/torch": [tile(torch(i), scale) for i in range(3)],
        "tiles/water": [tile(flow_icon(i), scale) for i in range(5)],
        "water/surface": [tile(crest(i), scale, 32, 8) for i in range(4)],
        "particles/leaf": [tile(leaf(i), scale, 16, 16) for i in range(18)],
        "particles/particle": [tile(puff(r, SOOT), scale, 24, 24) for r in (4.8, 3.6, 2.3, 1.2)],
        "particles/drop": [tile(puff(r, SPRAY), scale, 24, 24) for r in (3.4, 2.8, 2.0, 1.2)],
        "particles/bubble": [tile(bubble(r, 14, burst=b), scale, 14, 14) for r, b in
                             ((1.2, False), (2.2, False), (3.4, False), (4.8, False), (6.0, False), (6.2, True))],
        "breath": [tile(bubble(4.9, 10), scale, 10, 10)],
        "breath-low": [tile(bubble(4.9, 10, rgb("f06a5c"), rgb("ffd8c8")), scale, 10, 10)],
    }  # fmt: skip
    for tileset, (tops, unders) in DRESSING.items():
        out[f"dressing/{tileset}-top"] = [strip(tops, scale)]
        out[f"dressing/{tileset}-under"] = [strip(unders, scale)]
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--preview", default=None, help="write a montage here instead")
    ap.add_argument("--low", action="store_true", help="preview at one pixel per game pixel")
    args = ap.parse_args()
    if args.preview:
        sheet(art(0.5 if args.low else 1.0), 8 if args.low else 4).save(args.preview)
        return
    for root_dir, scale in ((HIGH, 1.0), (LOW, 0.5)):
        for name, images in art(scale).items():
            if name.startswith(("dressing", "breath")):
                write(images[0], root_dir, f"{name}.png")
                continue
            for i, image in enumerate(images):
                stem = f"{i:02d}" if name == "particles/leaf" else str(i)
                write(image, root_dir, f"{name}/{stem}.png")


if __name__ == "__main__":
    main()
