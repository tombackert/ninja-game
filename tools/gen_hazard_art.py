"""Art of the level hazards, moving elements, item blocks and coins, at two pixel densities.

Drawn with the limbs, shapes and light of the figures (tools/gen_figures.py), at two
pixels per game pixel for HD graphics (data/images_hd) and at one (data/images):

    tiles/spikes/0-3.png               spikes pointing up, down, left, right (16x16)
    tiles/crumble/0-1.png              crumbling block, whole and cracked (16x16)
    tiles/flamejet/0-3.png             flame jet nozzle opening up, down, left, right (16x16)
    tiles/moving_platform/0-2.png      editor icons: horiz, vert, diagonal platform (16x16)
    tiles/moving_platform_body/0-2.png gameplay caps/middle: left, mid, right (16x10)
    tiles/sawblade/0-3.png             editor icons: horiz, vert, static, diagonal saw (16x16)
    tiles/sawblade_spin/0-3.png        spinning sawblade rotation frames (20x20)
    tiles/spring/0-3.png               editor icons: up, down, left, right spring (16x16)
    tiles/spring_anim/0-11.png         4 facings x 3 states (rest, compressed, extended) (16x16)
    tiles/item_block/0-1.png           item block: full, and opened (16x16)
    collectables/coin/0-9.png          a coin turning once (12x12)
    gear/coin/0.png                    the coin on the HUD (9x9)
    tiles/collectables/{coin,heart}/0.png   their editor icons (16x16)

Whatever way a hazard faces, the light comes from above and in front.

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
CLAY = rgb("4a2a26", "744234", "9c5e44", "c07e58", "e0a67a")
MORTAR = rgb("2e1a20", "3c2228")
EMBER = rgb("7a2418", "d0481e", "ff8a2c", "ffd060", "fff6cc")
CYAN = rgb("145078", "1f8cb8", "4cd4ee", "b4f8ff")
CRIMSON = rgb("5c1428", "98203a", "d83e48", "ff7a64")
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
    """Four forged spikes on an iron bar, a short one between each two."""
    for x in (8, 16, 24):
        c.shape([(x - 2.6, 28), (x - 0.5, 18.5), (x - 0.5, 28)], STEEL, 0.5)
        c.shape([(x - 0.5, 28), (x - 0.5, 18.5), (x + 1.8, 28)], STEEL, 0.2)
    lx = c.light[0]
    for k, x in enumerate((3.5, 11.5, 19.5, 27.5)):
        tip = (x, 13.0 + (k % 2))
        c.shape([(x - 3.6, 28), tip, (x, 28)], STEEL, 0.66 - 0.24 * lx, (0, -0.012), 0.45)
        far = tip if c.scale == 1 else (x, tip[1] + 6)  # one pixel wide at the point
        c.shape([(x, 28), far, (x + 3.6, 28)], STEEL, 0.42 + 0.24 * lx, (0, -0.012))
        c.shape([(x - 0.8, 24), tip, (x + 0.6, 22)], STEEL[3:], 0.9)
    bevel(c, 0, 27, 32, 32, IRON, 0.55, 1.5)
    for x in (7, 15, 23, 31):
        disc(c, x, 29.5, 1.0, STEEL[1:4], 0.4)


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
    """An iron-bound block with a brass nozzle, embers glowing in its throat."""
    bevel(c, 0, 0, 32, 32, IRON, 0.5, 2.5, extra=0.05 * grain(c, 5, 2) if c.scale == 1 else 0.0)
    bevel(c, 4, 12, 28, 28, IRON, 0.36, 1.5)
    for y in (16, 20, 24):  # louvres, warm behind
        c.put(box(c, 7, y - 1, 25, y + 1), 0.15 + 0.35 * (1 - np.abs(c.x - 15.5) / 9), EMBER[:3])
        c.put(box(c, 7, y + 1, 25, y + 2), np.full(c.x.shape, 0.75), IRON)
    for x, y in ((3.5, 28), (27.5, 28), (3.5, 10), (27.5, 10)):
        disc(c, x, y, 1.3, STEEL[:4], 0.4)
    bevel(c, 7, 0, 25, 9, GOLD, 0.5, 2.0, contact=0.5)
    c.put(box(c, 7, 6, 25, 7), np.full(c.x.shape, 0.1), GOLD)
    c.put(box(c, 11, 0, 21, 6), np.full(c.x.shape, 0.0), IRON[:1])
    glow = 1 - np.hypot((c.x - 15.5) / 5.5, (c.y + 0.5) / 5.5)
    c.put(box(c, 11, 0, 21, 6) & (glow > 0.12), glow * 1.05, EMBER)


# --- moving platform -----------------------------------------------------------------


def platform(part: str) -> Draw:
    def draw(c: Canvas) -> None:
        """A brass deck on a riveted steel frame, floating on a strip of light."""
        x0, x1 = (1.0 if part == "left" else -4), (31.0 if part == "right" else 36)
        # rounded ends
        end = np.zeros(c.x.shape)
        if part == "left":
            end = np.clip(4 - c.x, 0, 4)
        if part == "right":
            end = np.clip(c.x - 27, 0, 4)
        inside = (c.x >= x0) & (c.x < x1)
        deck = inside & (c.y >= np.floor(end * end / 8)) & (c.y < 7)
        c.put(deck, 0.95 - c.y * 0.13, GOLD)
        c.put(deck & (np.mod(c.x + c.y, 8) < 2) & (c.y >= 2) & (c.y < 5), 0.62 - c.y * 0.1, GOLD)
        frame = inside & (c.y >= 7) & (c.y < 16 - np.floor(end * end / 5))
        c.put(frame, 0.72 - (c.y - 7) * 0.075, IRON)
        c.put(frame & (c.y < 8), np.full(c.x.shape, 0.0), IRON)
        for x in (4.5, 15.5, 26.5):
            disc(c, x, 11.0, 1.4, STEEL[1:], 0.4)
        lamp = (c.x >= (6 if part == "left" else -4)) & (c.x < (26 if part == "right" else 36))
        c.put(lamp & (c.y >= 15) & (c.y < 17), np.full(c.x.shape, 0.9), CYAN)
        c.put(lamp & (c.y >= 17) & (c.y < 19), np.full(c.x.shape, 0.55), CYAN)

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
        """A hooked steel blade with four slots and a brass hub."""
        mid, k = (size - 1) / 2, size / 40
        dx, dy = (c.x - mid) / k, (c.y - mid) / k
        r, a = np.hypot(dx, dy), np.arctan2(dy, dx) - turn
        lean = (dx * 0.42 + dy * -0.91) / np.maximum(r, 0.1)  # how much a rim faces the light
        phase = np.mod(a * 8 / math.tau, 1.0)
        tooth = 14.2 + 5.2 * (1 - phase) ** 0.7
        blade = r <= tooth
        c.put(blade, 0.5 + 0.2 * lean + np.where(r > tooth - 1.3, 0.24, 0) - np.where(phase > 0.86, 0.3, 0), STEEL)
        # brushed steel: light lies on it in two opposite fans that do not turn
        fan = np.cos(2 * (np.arctan2(dy, dx) + 0.9))
        c.put(r <= 13.4, 0.5 + 0.24 * fan + 0.03 * np.sin(r * 4), STEEL)
        c.put((r <= 14.2) & (r > 13.2), 0.3 - 0.2 * lean, STEEL)
        for n in range(4):
            b = n * math.pi / 2 + turn + 0.4
            at = [(mid + k * q * math.cos(b + s), mid + k * q * math.sin(b + s)) for q, s in ((11.2, 0.0), (8.6, 0.28))]
            c.limb(at, [1.3 * k, 1.0 * k], IRON[:2], contact=0)
        disc(c, mid, mid, 5.6 * k, IRON, 0.4)
        disc(c, mid, mid, 4.2 * k, GOLD, 0)
        b = turn * 2 + 0.6
        disc(c, mid + 2.1 * k * math.cos(b), mid + 2.1 * k * math.sin(b), 0.9 * k, GOLD[:1], 0)
        disc(c, mid - 2.1 * k * math.cos(b), mid - 2.1 * k * math.sin(b), 0.9 * k, GOLD[:1], 0)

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
        """A coil on a bolted foot under a red cushion with a brass rim."""
        top = {0: 14.0, 1: 20.0, 2: 4.0}[state]
        low, high = 26.0, top + 7.0
        turns = 3
        for back in (True, False):
            for n in range(turns):
                y0 = low + (high - low) * n / turns
                y1 = low + (high - low) * (n + 1) / turns
                mid = (y0 + y1) / 2
                if back:
                    c.limb([(23.0, mid), (8.0, y1)], [1.1, 1.1], STEEL[:3], contact=0.2)
                else:
                    c.limb([(8.0, y0), (23.0, mid)], [1.6, 1.6], STEEL[1:], contact=0.45)
        bevel(c, 2, 26, 30, 32, IRON, 0.5, 1.5, contact=0.5)
        for x in (6.0, 25.0):
            disc(c, x, 29.0, 1.2, STEEL[1:], 0.4)
        c.limb([(6.0, top + 4.4), (25.0, top + 4.4)], [3.0, 3.0], CRIMSON, contact=0.5)
        c.limb([(4.6, top + 2.2), (26.4, top + 2.2)], [2.3, 2.3], GOLD, contact=0.35)
        for x in (12.0, 15.5, 19.0):  # an arrow the way it throws
            c.limb([(x, top + 2.9 - 0.9 * (x == 15.5)), (15.5, top + 1.6)], [0.6, 0.6], GOLD[:1], contact=0)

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


# --- coin ------------------------------------------------------------------------------------


def coin(step: float, size: float = 24.0) -> Draw:
    def draw(c: Canvas) -> None:
        """A round brass coin with a square hole, turning about its upright axis."""
        mid, radius = (size - 1) / 2, size / 2 - 1.2
        turn = math.pi * step
        wide = abs(math.cos(turn))
        thick = 2.3 * abs(math.sin(turn))
        side = 1 if math.sin(turn) * math.cos(turn) >= 0 else -1
        half = max(radius * wide, 0.8)
        dy = c.y - mid

        def oval(x: float, r: float) -> np.ndarray:
            return np.hypot((c.x - x) / max(half * r / radius, 0.5), dy / r)

        # The edge: the band between the two faces
        back, front = mid - side * thick / 2, mid + side * thick / 2
        lo, hi = min(back, front), max(back, front)
        reach = np.sqrt(np.clip(1 - (dy / radius) ** 2, 0, 1)) * half
        edge = (np.abs(dy) <= radius) & (c.x >= lo - reach) & (c.x <= hi + reach)
        c.put(edge, 0.34 - 0.2 * np.sin(dy / radius * 1.4) + 0.1 * (np.mod(np.floor(dy), 2) == 0), GOLD)
        d = oval(front, radius)
        lean = ((c.x - front) / half * 0.42 - dy / radius * 0.91) if wide > 0.12 else -dy / radius
        c.put(d <= 1, 0.72 + 0.2 * lean, GOLD)
        c.put(d <= 1 - 2.2 / radius, 0.52 - 0.14 * lean, GOLD)
        if wide > 0.3:
            gleam = (c.x - front) / half + dy / radius * 0.5 + math.cos(turn) * 0.9
            c.put((d <= 1 - 2.2 / radius) & (np.abs(gleam) < 0.2), np.full(c.x.shape, 0.75), GOLD)
            hole = 0.26 * size / 2
            rim = (np.abs(c.x - front) <= (hole + 1.3) * wide) & (np.abs(dy) <= hole + 1.3)
            c.put(rim, 0.6 + 0.3 * lean, GOLD)
            c.put((np.abs(c.x - front) <= hole * wide) & (np.abs(dy) <= hole), np.full(c.x.shape, 0.0), rgb("4a2430"))
        # One dark pixel around it: a coin must read on every ground
        outline(c)

    return draw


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
        "tiles/collectables/coin": [tile(coin(0.0, 28), scale, 0.0, 28, 28)],
        "tiles/collectables/heart": [tile(lambda c: heart_at(c, 15.5, 14.5, 2.2), scale)],
        "gear/coin": [tile(coin(0.0, 18), scale, 0.0, 18, 18)],
        "collectables/coin": [tile(coin(i / 10), scale, 0.0, 24, 24) for i in range(10)],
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
