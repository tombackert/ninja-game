"""Art of the level hazards, moving elements and item blocks, at two pixel densities.

Drawn with the limbs, shapes and light of the figures (tools/gen_figures.py), at two
pixels per game pixel for HD graphics (data/images_hd) and at one (data/images):

    tiles/spikes/0-3.png               spearheads pointing up, down, left, right (16x16)
    tiles/crumble/0-1.png              crumbling block, whole and cracked (16x16)
    tiles/flamejet/0-3.png             flame jet, a fire lantern open up, down, left, right (16x16)
    tiles/moving_platform/0-2.png      editor icons: horiz, vert, diagonal platform (16x16)
    tiles/moving_platform_body/0-2.png gameplay ends and middle: left, mid, right (16x10)
    tiles/sawblade/0-3.png             editor icons: horiz, vert, static, diagonal saw (16x16)
    tiles/sawblade_spin/0-3.png        the sawblade in the game, a big shuriken spinning (20x20)
    tiles/spring/0-3.png               editor icons: up, down, left, right spring, a drum (16x16)
    tiles/spring_anim/0-11.png         4 facings x 3 states (rest, compressed, extended) (16x16)
    tiles/item_block/0-1.png           item block: full, and opened (16x16)
    tiles/collectables/heart/0.png     the editor's heart (16x16)

One look tells friend from foe: what helps the ninja is light wood, rope and drum skin,
what hurts is dark steel with a bright edge, or fire. Each is one plain shape with few
details, so that it reads from afar in every world (docs/vibe.md). Whatever way a hazard
faces, the light comes from above and in front.

Usage:
    python tools/gen_hazard_art.py [--preview PATH [--low]]
"""

from __future__ import annotations

import argparse
import math
from typing import Callable

from gen_figures import GOLD, HIGH, LOW, Canvas, rgb, sheet, write
import numpy as np
from PIL import Image

STEEL = rgb("3a4260", "66718f", "98a5bc", "ccd6e4", "ffffff")
IRON = rgb("14142a", "22243c", "343a5a", "4c5678", "707c9c")
BLACK = rgb("1a1830", "2a2944", "40425f", "62678a", "949dbd")  # black lacquer and slate
LACQUER = rgb("5a1a2c", "8c2a30", "bd4236", "dc6444", "f0966a")  # the vermilion of the gates
SKIN = rgb("a08a78", "d2bea0", "efe2c4", "fdf6e0", "ffffff")  # of a drum
PLANK = rgb("6e4636", "a06c46", "cf9c62", "ecc58a", "fbe6b8")
ROPE = rgb("7a6048", "a88c60", "d2b87e", "ecd8a4", "fff2cc")
CLAY = rgb("4a2a26", "744234", "9c5e44", "c07e58", "e0a67a")
MORTAR = rgb("2e1a20", "3c2228")
EMBER = rgb("7a2418", "d0481e", "ff8a2c", "ffd060", "fff6cc")
CYAN = rgb("145078", "1f8cb8", "4cd4ee", "b4f8ff")
WOOD = rgb("3c241e", "5e3a2a", "845438", "a8744c", "c8986a")

TURNS = (0.0, math.pi, -math.pi / 2, math.pi / 2)  # facing up, down, left, right
Draw = Callable[[Canvas], None]


def tile(draw: Draw, scale: float, turn: float = 0.0, w: int = 32, h: int = 32) -> Image.Image:
    c = Canvas(scale, w, h, turn, ((w - 1) / 2, (h - 1) / 2))
    c.x, c.y = np.round(c.x, 6), np.round(c.y, 6)  # a quarter turn is exact
    draw(c)
    c.keep |= c.on
    return c.image()


def grain(c: Canvas, seed: int, size: float = 1.0) -> np.ndarray:
    """Noise from -1 to 1 fixed to the drawing, in cells of `size` pixels."""
    x, y = np.floor(c.x / size).astype(int), np.floor(c.y / size).astype(int)
    v = np.sin(x * 12.9898 + y * 78.233 + seed * 37.719) * 43758.5453
    return (v - np.floor(v)) * 2 - 1


def box(c: Canvas, x0: float, y0: float, x1: float, y1: float) -> np.ndarray:
    return (c.x >= x0) & (c.x < x1) & (c.y >= y0) & (c.y < y1)


def bevel(c: Canvas, x0: float, y0: float, x1: float, y1: float, ramp, flat=0.5, edge=2.0, contact=0.0, extra=0.0):
    """A plate with raised edges, each lit by where it faces."""
    mask = box(c, x0, y0, x1, y1)
    near = np.stack([c.x - x0, x1 - 1 - c.x, c.y - y0, y1 - 1 - c.y])
    lx, ly = c.light
    lit = np.array([-lx, lx, -ly, ly])[np.argmin(near, axis=0)]
    tone = np.where(near.min(axis=0) < edge - 0.5, flat + 0.36 * lit, flat) + extra
    c.put(mask, tone, ramp, contact)


def disc(c: Canvas, x: float, y: float, r: float, ramp, contact=0.4) -> None:
    c.limb([(x, y), (x + 0.1, y)], [r, r], ramp, contact=contact)


# --- spikes ---------------------------------------------------------------------


def spikes(c: Canvas) -> None:
    """Three broad spearheads in a bar of black lacquer, one half of each in the light."""
    left, right = (0.45, 0.9) if c.light[0] > 0 else (0.9, 0.45)
    for x in (5.0, 15.5, 26.0):
        tip, wide, neck = (x, 11.5), 23.0, 28.0
        c.shape([(x - 2.2, neck), (x - 4.6, wide), tip, (x, neck)], STEEL, left, contact=0.45)
        c.shape([(x, neck), tip, (x + 4.6, wide), (x + 2.2, neck)], STEEL, right)
        if c.scale < 1:  # the point is thinner than a pixel
            c.put(box(c, x - 1.01, 12, x + 0.99, 18), np.full(c.x.shape, right), STEEL)
    c.put(box(c, 0, 27, 32, 32), 0.75 - (c.y - 27) * 0.12, BLACK)


# --- crumbling block -------------------------------------------------------------


def crumble(cracked: bool) -> Draw:
    def draw(c: Canvas) -> None:
        """Loose clay bricks, worn round at their corners."""
        c.put(box(c, 0, 0, 32, 32), np.full(c.x.shape, 0.3), MORTAR)
        rows = ((1, 10, (1, 15, 31)), (11, 20, (1, 9, 23, 31)), (21, 31, (1, 17, 31)))
        n = 0
        for y0, y1, cuts in rows:
            for x0, x1 in zip(cuts, cuts[1:]):
                n += 1
                left, right = x0, x1 - (0 if x1 == 31 else 1)
                cx, cy, hw, hh = (left + right - 1) / 2, (y0 + y1 - 1) / 2, (right - left) / 2, (y1 - y0) / 2
                dx, dy = np.abs(c.x - cx) / hw, np.abs(c.y - cy) / hh
                mask = (dx < 1) & (dy < 1) & (dx**5 + dy**5 < 1.3)
                rise = -(c.y - cy) / hh * 0.17 + (c.x - cx) / hw * 0.04
                edge = np.where((c.y - y0 < 1.5) & mask, 0.16, 0) - np.where((y1 - 1 - c.y < 1.5) & mask, 0.12, 0)
                tone = 0.5 + 0.07 * math.sin(n * 2.4) + rise + edge
                c.put(mask, tone + (0.05 * grain(c, 3, 2) if c.scale == 1 else 0), CLAY)
        if cracked:
            for points in (
                [(6, 0), (10, 7), (8, 13), (15, 17), (13, 23), (18, 27), (16, 32)],
                [(25, 0), (22, 8), (27, 15), (24, 19)],
                [(0, 18), (5, 22), (4, 27)],
            ):
                c.limb([(x + 1.4, y + 0.4) for x, y in points], [0.7] * len(points), CLAY[3:], contact=0)
                widths = [1.3 if k % 2 else 0.9 for k in range(len(points))]
                c.limb(points, widths, rgb("190d16"), contact=0)

    return draw


# --- flame jet ---------------------------------------------------------------------


def flamejet(c: Canvas) -> None:
    """A lantern of black lacquer, open where the flame comes out, with the fire behind its paper."""
    bevel(c, 0, 0, 32, 32, BLACK, 0.45, 2.0)
    c.put(box(c, 5, 9, 27, 28), np.full(c.x.shape, 0.0), BLACK)
    fire = np.hypot((c.x - 15.5) / 10, (c.y - 18.0) / 13)  # brightest in the middle
    c.put(box(c, 6, 10, 26, 27), np.where(fire < 0.75, 0.75, 0.5), EMBER)
    c.put(box(c, 12, 10, 13, 27) | box(c, 19, 10, 20, 27), np.full(c.x.shape, 0.0), BLACK)
    c.put(box(c, 5, 0, 27, 6), np.full(c.x.shape, 0.0), BLACK)
    c.put(box(c, 7, 0, 25, 5), np.where(c.y < 2, 0.75, np.where(c.y < 4, 0.5, 0.25)), EMBER)


# --- moving platform -----------------------------------------------------------------


def platform(part: str) -> Draw:
    def draw(c: Canvas) -> None:
        """A plank of light wood, tied with rope onto a beam of black lacquer."""
        x0, x1 = (0.0 if part == "left" else -4), (32.0 if part == "right" else 36)
        inset = 4.0
        b0, b1 = (x0 + inset if part == "left" else -4), (x1 - inset if part == "right" else 36)
        c.put(box(c, b0, 8, b1, 18), 0.72 - (c.y - 8) * 0.07, BLACK)
        end = np.where(part == "left", c.x < 1, False) | np.where(part == "right", c.x >= 31, False)
        plank = box(c, x0, 0, x1, 8) & ~(end & ((c.y < 1) | (c.y >= 7)))
        c.put(plank, np.where(c.y < 2, 0.95, np.where(c.y < 6, 0.62, 0.3)), PLANK, contact=0.4)
        for x in {"left": (10,), "right": (18,)}.get(part, ()):
            c.put(box(c, x, 0, x + 4, 19), 0.9 - c.y * 0.035, ROPE, contact=0.5)

    return draw


def platform_icon(mode: int) -> Draw:
    def draw(c: Canvas) -> None:
        platform("mid")(c)
        a, b = (((6, 26), (25, 26)), ((15.5, 21), (15.5, 31)), ((8, 30), (23, 21)))[mode]
        c.limb([a, b], [1.1, 1.1], CYAN[2:], contact=0)
        for p, q in ((a, b), (b, a)):
            d = math.atan2(q[1] - p[1], q[0] - p[0])
            for turn in (-0.7, 0.7):
                c.limb([p, (p[0] + 4 * math.cos(d + turn), p[1] + 4 * math.sin(d + turn))], [1.0, 1.0], CYAN[2:], 0)

    return draw


# --- sawblade --------------------------------------------------------------------------


def saw(turn: float, size: float = 40.0) -> Draw:
    def draw(c: Canvas) -> None:
        """A shuriken as big as the ninja: eight points of dark steel, ground bright at their edges."""
        mid, k = (size - 1) / 2, size / 40
        lx, ly = c.light

        def points(reach: float, notch: float, ramp, flat: float, relief: float) -> None:
            for n in range(8):
                a = turn + n * math.pi / 4
                tip = (mid + reach * k * math.cos(a), mid + reach * k * math.sin(a))
                for side in (-1, 1):
                    b, face = a + side * math.pi / 8, a + side * math.pi / 2
                    dip = (mid + notch * k * math.cos(b), mid + notch * k * math.sin(b))
                    c.shape([(mid, mid), tip, dip], ramp, flat + relief * (math.cos(face) * lx + math.sin(face) * ly))

        points(19.6, 12.6, STEEL, 0.68, 0.24)
        points(14.2, 10.0, BLACK, 0.6, 0.14)
        disc(c, mid, mid, 5.2 * k, LACQUER, 0)
        disc(c, mid, mid, 2.6 * k, BLACK[:1], 0)

    return draw


def saw_icon(mode: int) -> Draw:
    def draw(c: Canvas) -> None:
        saw(mode * math.pi / 16, 32)(c)
        ends = {0: ((3, 29), (28, 29)), 1: ((29, 3), (29, 28)), 3: ((2, 29), (11, 20))}.get(mode)
        if ends:
            c.limb(list(ends), [1.1, 1.1], EMBER[2:4], contact=0.5)

    return draw


# --- spring -----------------------------------------------------------------------------


def spring(state: int) -> Draw:
    def draw(c: Canvas) -> None:
        """A war drum: its skin gives way under a step and throws back."""
        top, half = {0: (15.0, 13.5), 1: (20.0, 14.5), 2: (8.0, 12.0)}[state]
        mid, low = 15.5, 32.0
        h = low - top
        across = (c.x - mid) / half
        belly = 1 + 0.12 * np.sin(np.clip((c.y - top) / h, 0, 1) * math.pi)
        barrel = (np.abs(across) <= belly) & (c.y >= top + 2) & (c.y < low)
        c.put(barrel, 0.62 - 0.42 * np.abs(across + 0.25) ** 1.6, LACQUER)
        dome = {0: 1.0, 1: -2.0, 2: 4.0}[state] * (1 - across**2)
        skin = (np.abs(across) <= 1.04) & (c.y >= top - dome) & (c.y < top + 5)
        c.put(skin, 0.9 - (c.y - top + dome) * 0.09, SKIN, contact=0.5)
        for n in range(5):
            disc(c, mid + (n - 2) * half * 0.42, top + 6.5, 1.1, BLACK[:3], 0)
        c.put(barrel & (c.y >= low - 3), np.full(c.x.shape, 0.4), BLACK)

    return draw


# --- item block ----------------------------------------------------------------------------

MARK = [
    "..QQQQ..",
    ".QQQQQQ.",
    "QQQ..QQQ",
    "QQ....QQ",
    "....QQQQ",
    "...QQQQ.",
    "...QQQ..",
    "...QQ...",
    "........",
    "...QQ...",
    "...QQ...",
]
MARK_LOW = [".QQ.", "Q..Q", "..QQ", ".QQ.", "....", ".QQ."]


def item_block(spent: bool) -> Draw:
    def draw(c: Canvas) -> None:
        ramp = WOOD if spent else GOLD
        c.put(box(c, 0, 0, 32, 32), np.full(c.x.shape, 0.0), IRON[:1])
        c.put(box(c, 1, 1, 31, 31), 0.5 + (15.5 - c.y) * 0.004, WOOD if spent else GOLD)
        bevel(c, 1, 1, 31, 31, ramp, 0.52, 2.5)
        if spent:  # an open crate, dark inside
            bevel(c, 6, 6, 26, 26, IRON[:3], 0.3, 2.0, contact=0.4)
            c.put(box(c, 8, 8, 24, 24), 0.55 - (c.y - 8) * 0.028, WOOD[:3])
            c.put(box(c, 8, 8, 24, 11), np.full(c.x.shape, 0.0), IRON[:1])
            for x in (13, 19):
                c.put(box(c, x - 1, 11, x, 24), np.full(c.x.shape, 0.0), WOOD[:1])
        else:
            sheen = np.mod(c.x + c.y * 0.6, 64)
            c.put(box(c, 5, 5, 27, 27), 0.62 - (c.y - 5) * 0.012 + np.where((sheen > 13) & (sheen < 18), 0.14, 0), GOLD)
            grid = MARK if c.scale == 1 else MARK_LOW
            c.stamp(grid, {"Q": GOLD[0]}, (16.5, 17.5), contact=0)
            c.stamp(grid, {"Q": (255, 255, 246)}, (15.5, 16.0) if c.scale == 1 else (15.5, 15.5), contact=0)
        for x in (3.5, 27.5):
            for y in (3.5, 27.5):
                disc(c, x, y, 1.3, STEEL[1:], 0.45)

    return draw


# --- heart -----------------------------------------------------------------------------------


def outline(c: Canvas, color=(58, 28, 34)) -> None:
    ring = np.zeros_like(c.on)
    ring[1:] |= c.on[:-1]
    ring[:-1] |= c.on[1:]
    ring[:, 1:] |= c.on[:, :-1]
    ring[:, :-1] |= c.on[:, 1:]
    ring &= ~c.on
    if c.scale == 1:
        c.rgb[ring] = color
        c.on |= ring


def heart(c: Canvas) -> None:
    """The heart that gives a life back, in the middle of a 14x12 picture."""
    heart_at(c, 6.5, 5.6, 1.0)


def heart_at(c: Canvas, x: float, y: float, k: float) -> None:
    ramp = rgb("8a1438", "d02848", "f4505c", "ff8c84", "fff0e8")
    dx, dy = (c.x - x) / (5.6 * k), (y - c.y + 1.2 * k) / (5.2 * k)
    shape = (dx * dx + dy * dy - 0.62) ** 3 - 1.25 * dx * dx * dy**3
    c.put(shape <= 0, 0.5 + 0.25 * dy - 0.05 * dx, ramp[:4])
    c.limb([(x - 2.8 * k, y - 1.7 * k), (x - 2.0 * k, y - 2.4 * k)], [0.8 * k, 0.7 * k], ramp[4:], contact=0)
    outline(c, (70, 14, 40))


def art(scale: float) -> dict[str, list[Image.Image]]:
    facing = [tile(spikes, scale, t) for t in TURNS]
    return {
        "tiles/spikes": facing,
        "tiles/crumble": [tile(crumble(k), scale) for k in (False, True)],
        "tiles/flamejet": [tile(flamejet, scale, t) for t in TURNS],
        "tiles/moving_platform": [tile(platform_icon(m), scale) for m in range(3)],
        "tiles/moving_platform_body": [tile(platform(p), scale, 0.0, 32, 20) for p in ("left", "mid", "right")],
        "tiles/sawblade": [tile(saw_icon(m), scale) for m in range(4)],
        "tiles/sawblade_spin": [tile(saw(i * math.pi / 16), scale, 0.0, 40, 40) for i in range(4)],
        "tiles/spring": [tile(spring(0), scale, t) for t in TURNS],
        "tiles/spring_anim": [tile(spring(s), scale, t) for t in TURNS for s in range(3)],
        "tiles/item_block": [tile(item_block(k), scale) for k in (False, True)],
        "tiles/collectables/heart": [tile(lambda c: heart_at(c, 15.5, 14.5, 2.2), scale)],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--preview", default=None, help="write a montage here instead")
    ap.add_argument("--low", action="store_true", help="preview at one pixel per game pixel")
    args = ap.parse_args()
    if args.preview:
        sheet(art(0.5 if args.low else 1.0), 8 if args.low else 4).save(args.preview)
        return
    for root, scale in ((HIGH, 1.0), (LOW, 0.5)):
        for folder, images in art(scale).items():
            for i, image in enumerate(images):
                write(image, root, f"{folder}/{i}.png")


if __name__ == "__main__":
    main()
