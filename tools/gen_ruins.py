"""Pillars and ruins behind the ground of every world but the sky islands
(tools/gen_shrine_art.py), at two pixel densities.

scripts/background_arch.py decides where they stand, scripts/ruins.py puts them
there. One sheet for each world (data/images/ruins, and twice as fine in
data/images_hd/ruins), its cells listed in `ruins.CELLS`:

    cap, shaft, foot, broken     a pillar: its head, a tall strip cut to length,
                                 its foot, and its lower end where it broke off
    low<tiles>_<variant>         the last courses of a wall
    wall<tiles>_<variant>        a wall two tiles high
    arch<tiles>, gate<tiles>     an open archway two and three tiles high
    mark                         the world's landmark, three tiles by three (none on Mars)

    desert  sandstone and gold                mars    the steel of an abandoned base
    lagoon  marble, coral and weed            deep    black basalt with glowing signs
    cave    hewn rock, iron and candles       jungle  a temple of the dragon under roots and moss

They stand farther back than the ground: softer in contrast and tinted by the
air (or water) of their world.

Usage:
    python tools/gen_ruins.py [--only WORLD] [--preview PATH [--low]]
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from typing import Callable, NamedTuple

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gen_figures import GOLD, HIGH, LOW, Canvas, rgb, write  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from scripts.ruins import CELLS, SHEET, WORLDS  # noqa: E402


def air(ramp, color, share: float):
    """`ramp` seen through a little of the world's air."""
    return [tuple(round(v * (1 - share) + a * share) for v, a in zip(step, color)) for step in ramp]


class Look(NamedTuple):
    stone: list
    trim: list  # carved bands, metal
    growth: list  # moss, weed; drifting sand in the dry worlds
    glow: list  # what shines, blooms or glitters
    course: int = 12  # height of a row of blocks


def look(world: str) -> Look:
    if world == "sky":
        haze = (130, 180, 214)
        return Look(
            air(rgb("3e4868", "5c6c8c", "7e92ac", "a2b6c6", "c6d6dc", "e6f0ec"), haze, 0.14),
            air(rgb("4a5272", "7484a0", "a4b6c6", "d4e0e2", "f4f8f0"), haze, 0.12),
            air(rgb("1e4c40", "2e7046", "4c944a", "7cb84e", "b0d868"), haze, 0.1),
            rgb("b04870", "f088a4", "ffd0d8"),
        )
    if world == "desert":
        haze = (214, 190, 170)
        return Look(
            air(rgb("5e3634", "84503c", "ac744a", "d09a60", "ecc084", "fce2ae"), haze, 0.13),
            air(rgb("6c3c38", "a4643e", "d89a54", "f4c67c", "fff0c0"), haze, 0.08),
            air(rgb("b87c48", "d8a45c", "eec47c", "fbe0a0", "fff2c8"), haze, 0.08),
            rgb("1c6a7c", "38a4a8", "8ae0cc"),
            14,
        )
    if world == "mars":
        haze = (206, 126, 92)
        return Look(
            air(rgb("2c1c2c", "46303c", "664a50", "8a6a66", "b29082", "dabea6"), haze, 0.16),
            air(rgb("5c2620", "8e3c28", "c25c30", "ea8a44", "ffc070"), haze, 0.08),
            air(rgb("7c3024", "a44a2c", "c86838", "e48c50", "f8b478"), haze, 0.06),
            rgb("1c6c88", "3cc0d4", "a8fbff"),
        )
    if world == "lagoon":
        haze = (110, 180, 206)
        return Look(
            air(rgb("3a5068", "567488", "7c9ca6", "a6c2c2", "d0e2d8", "f2faec"), haze, 0.16),
            air(rgb("46607a", "6e90a2", "a0c0c4", "d2e6de", "fafff4"), haze, 0.12),
            air(rgb("14504c", "1f7458", "3a9a5e", "6cc068", "a8e080"), haze, 0.1),
            rgb("b03a58", "ee6c70", "ffb49c"),
        )
    if world == "deep":
        haze = (24, 74, 112)
        return Look(
            air(rgb("0a1830", "142a48", "204262", "30607e", "4a869c", "7cb8c0"), haze, 0.24),
            air(rgb("0e2440", "1c4460", "326c84", "5698a4", "92ccc8"), haze, 0.16),
            air(rgb("0a3444", "12525a", "1e746c", "38987e", "6cc498"), haze, 0.12),
            rgb("0c5c78", "22b4bc", "a6fff0"),
            14,
        )
    if world == "jungle":
        haze = (150, 196, 150)
        return Look(
            air(rgb("22302c", "3a4a3e", "586850", "7c8862", "a6a87c", "d2cea0"), haze, 0.16),
            air(rgb("3a4434", "646a48", "949058", "c4b878", "eee4ae"), haze, 0.12),
            air(rgb("0f4640", "1c6e4c", "3a9a52", "7ccc58", "c4ee72"), haze, 0.08),
            rgb("167864", "58e0a8", "e0ffe0"),
            13,
        )
    haze = (44, 38, 62)  # cave
    return Look(
        air(rgb("16142a", "28263e", "403e58", "5e5c78", "84839c", "b4b2c4"), haze, 0.16),
        air(rgb("14121e", "26242f", "403c48", "625c66", "948c8e"), haze, 0.1),
        air(rgb("173830", "245440", "3c7650", "649a5c", "9cc078"), haze, 0.14),
        rgb("b0481c", "ffa838", "fff2b0"),
        14,
    )


# --- pieces --------------------------------------------------------------------


def box(c: Canvas, x0: float, y0: float, x1: float, y1: float) -> np.ndarray:
    return (c.x >= x0) & (c.x < x1) & (c.y >= y0) & (c.y < y1)


def flat(c: Canvas, mask: np.ndarray, ramp, tone: float) -> None:
    c.put(mask, np.full(c.x.shape, tone), ramp)


def even(v: float) -> int:
    return 2 * round(v / 2)


def block(c: Canvas, x0: float, y0: float, x1: float, y1: float, ramp, tone=0.5, soft=True, contact=0.0) -> np.ndarray:
    """A hewn block, a calm face with worn edges: lit on top, dark below."""
    cx, cy, hw, hh = (x0 + x1 - 1) / 2, (y0 + y1 - 1) / 2, (x1 - x0) / 2, (y1 - y0) / 2
    if hw <= 0 or hh <= 0:
        return np.zeros(c.x.shape, bool)
    dx, dy = np.abs(c.x - cx) / hw, np.abs(c.y - cy) / hh
    mask = (dx < 1) & (dy < 1) & ((dx**6 + dy**6 < 1.35) if soft else True)
    step = 1.0 if c.scale == 1 else 2.0
    lit = np.where(c.y - y0 < step, 0.17, 0.0) + np.where((x1 - 1 - c.x < step) & (hw > 3), 0.05, 0.0)
    dark = np.where(y1 - 1 - c.y < step, 0.15, 0.0) + np.where((c.x - x0 < step) & (hw > 3), 0.07, 0.0)
    c.put(mask, tone + lit - dark - (c.y - cy) / hh * 0.05, ramp, contact)
    return mask


def courses(c: Canvas, x0: int, x1: int, base: int, top: Callable[[float], float], lk: Look, seed: int, tone=0.47):
    """Rows of blocks from `base` up to where the wall broke off at `top(x)`; returns
    the blocks as (x0, y0, x1, y1). The whole blocks that fell leave its edge."""
    rng = np.random.default_rng(seed)
    laid = []
    for row in range(8):
        y1 = base - row * lk.course
        y0 = y1 - lk.course
        cut = x0 - (0 if row % 2 else even(rng.uniform(6, 12)))
        while cut < x1:
            end = cut + even(rng.uniform(1.1, 2.1) * lk.course)
            if x1 - end < 6:
                end = x1
            a, shade, chip = max(cut, x0), rng.uniform(-0.07, 0.07), rng.random()
            cut = end
            if row and (y0 < top((a + end) / 2) - 1 or min(end, x1) - a < 9 and y0 - lk.course < top(a)):
                continue
            if row and not any(b[1] == y1 and b[0] < end - 3 and b[2] > a + 3 for b in laid):
                continue  # nothing left to lie on
            laid.append((a, y0, min(end, x1), y1))
            flat(c, box(c, a, y0, min(end, x1), y1), lk.stone, 0.0)
            gap = 1 if c.scale == 1 else 0
            block(c, a + gap, y0 + gap, min(end, x1) - gap * (end < x1), y1, lk.stone, tone + shade - 0.09 * (row == 0))
            if c.scale == 1 and chip < 0.16 and end - a > 14:  # a crack through a few of them
                x, way = a + (end - a) * rng.uniform(0.35, 0.65), rng.choice((-1, 1))
                line = [(x, y0 + 1.0)]
                for _ in range(3):
                    x += way * rng.uniform(0.3, 3.2)
                    line.append((x, line[-1][1] + rng.uniform(1.5, 3.5)))
                c.limb(line, [0.75, 0.65, 0.6, 0.5], lk.stone[1:2], contact=0)
            elif chip > 0.86:  # a corner knocked off
                flat(c, box(c, a, y0, a + 4, y0 + 2) & (c.x - a + (c.y - y0) < 4), lk.stone, 0.05)
    return laid


def tops(laid) -> list:
    """The blocks with nothing on them."""
    return [b for b in laid if not any(o[3] == b[1] and o[0] < b[2] - 2 and o[2] > b[0] + 2 for o in laid)]


def moss(c: Canvas, x0: float, x1: float, y: float, ramp, seed: int, hang: float = 7.0) -> None:
    """A cushion of green over an edge, thin strands and leaves down its front."""
    rng = np.random.default_rng(seed)
    n = max(2, round((x1 - x0) / 4.5))
    for i in range(n + 1):
        x = x0 + (x1 - x0) * (i + rng.uniform(-0.3, 0.3)) / n
        drop = hang * rng.uniform(0.15, 1.0) ** 1.6 * 1.3
        sway = rng.uniform(-2, 2)
        c.limb([(x, y), (x + sway * 0.3, y + drop * 0.6), (x + sway, y + drop)], [1.5, 1.1, 0.9], ramp, 0.25, -0.16)
        for k in range(int(drop / 3)):
            u = 2.0 + k * 3.0
            side = 1.5 if (k + i) % 2 else -1.5
            c.limb([(x + sway * u / hang * 0.5, y + u), (x + side, y + u + 1.2)], [1.0, 0.9], ramp[1:], contact=0)
    for i in range(n + 1):
        x, r = x0 + (x1 - x0) * i / n, rng.uniform(1.6, 2.7)
        c.limb([(x - 1, y + 0.6), (x + 1, y + 0.4)], [r, r * 0.8], ramp, contact=0.2, bias=0.08)


def coral(c: Canvas, x: float, y: float, ramp, size: float, seed: int) -> None:
    rng = np.random.default_rng(seed)
    for turn in (-0.7, -0.15, 0.45):
        a = turn + rng.uniform(-0.15, 0.15)
        tip = (x + math.sin(a) * size, y - math.cos(a) * size)
        c.limb([(x, y), tip], [1.4, 1.1], ramp, contact=0.4)
        fork = (tip[0] + math.sin(a - 0.8) * size * 0.4, tip[1] - math.cos(a - 0.8) * size * 0.4)
        c.limb([((x + tip[0]) / 2, (y + tip[1]) / 2), fork], [1.1, 1.0], ramp[1:], contact=0.2)


def petals(c: Canvas, x: float, y: float) -> None:
    """Two small orchids in the moss."""
    for dx, dy in ((0, 0), (4.5, 1)):
        for k in range(5):
            a = k * math.tau / 5 + 0.3
            at = (x + dx + math.cos(a) * 1.3, y + dy + math.sin(a) * 1.3)
            c.limb([at, (at[0] + 0.1, at[1])], [1.0, 1.0], rgb("ac3c9c", "e66cc0", "ffb8e4"), contact=0.2, bias=0.2)
        c.limb([(x + dx, y + dy), (x + dx + 0.1, y + dy)], [0.7, 0.7], GOLD[2:3], contact=0)


BARK = rgb("26241f", "47432f", "6c6244", "968659", "beae80")


def root(c: Canvas, x: float, top: float, base: float, seed: int, half: float = 7.0) -> None:
    """A strangler's roots: they let themselves down over the stones, `half` to each side at
    most, and part on the way."""
    rng = np.random.default_rng(seed + 70)
    way = rng.choice((-1, 1))
    for start, lean, r in ((-1.6, -0.55, 1.5), (1.8, 0.7, 1.2), (0.0, 0.12, 2.1)):
        line = []
        for k in range(9):
            t = k / 8
            at = start + way * lean * half * t**1.5 + 1.5 * math.sin(k * 1.1 + start * 2 + seed)
            line.append((x + at, top + (base - top) * t))
        c.limb(line, [r * (1 - 0.06 * k) for k in range(9)], BARK, contact=0.5)
        if r > 1.4:
            k = 4 if r > 2 else 5
            fork = [line[k], (line[k][0] - way * 2.5, line[k + 1][1] + 1), (line[k][0] - way * 4, line[k + 2][1] + 2)]
            c.limb(fork, [1.1, 0.9, 0.7], BARK, contact=0.4)


def drift(c: Canvas, x0: float, x1: float, peak: float, base: float, high: float, ramp) -> None:
    """Sand blown against a foot, its crest in the light."""
    t = np.where(c.x < peak, (c.x - x0) / max(peak - x0, 1), (x1 - c.x) / max(x1 - peak, 1))
    t = np.clip(t, 0, 1)
    crest = base - high * t * t * (3 - 2 * t) - 0.8 * np.sin(c.x * 0.35) * t
    mask = (c.y >= crest) & (c.y < base) & (t > 0)
    c.put(mask, 0.85 - (c.y - crest) * 0.09, ramp)


def sign(c: Canvas, rows: list[str], x: float, y: float, colors: dict) -> None:
    c.stamp(rows, colors, (x, y), contact=0)


SIGNS = (["XXX", "X.X", "XXX", ".X.", "XXX"], ["X.X", "XXX", ".X.", ".XX", "X.."], [".X.", "XXX", "X.X", ".X.", "XX."])


def dress(c: Canvas, world: str, lk: Look, laid, x0: int, x1: int, base: int, seed: int) -> None:
    """What the world left on its ruins."""
    rng = np.random.default_rng(seed + 900)
    free = [b for b in tops(laid) if b[2] - b[0] > 8]
    if world in ("sky", "lagoon", "deep", "cave"):
        for i, b in enumerate(free):
            if rng.random() < (0.62 if world != "cave" else 0.4):
                a = b[0] + rng.uniform(0, 4)
                moss(c, a, min(b[2] - 1, a + rng.uniform(8, 18)), b[1] + 0.8, lk.growth, seed + i, 9)
    if world == "jungle":
        for i, b in enumerate(free):
            a = b[0] + rng.uniform(-2, 3)
            moss(c, a, min(b[2] + 1, a + rng.uniform(12, 26)), b[1] + 0.6, lk.growth, seed + i, 15)
            if i % 2 == 0:
                petals(c, a + rng.uniform(3, 9), b[1] - 0.6)
        if free:
            b = min(free, key=lambda b: (b[1], -b[2] + b[0]))
            root(c, (b[0] + b[2]) / 2, b[1] + 1, base, seed, min(9.0, (b[2] - b[0]) / 2))
    if world == "lagoon":
        for i in range(2):
            x = x0 + rng.uniform(5, 12) if i else x1 - rng.uniform(5, 12)
            coral(c, x, base - 1, lk.glow, rng.uniform(5, 8), seed + i)
    if world == "sky" and free:
        b = free[int(rng.integers(len(free)))]
        for i in range(3):
            c.limb([(b[0] + 3 + i * 3.4, b[1] + (i % 2) * 2), (b[0] + 3.2 + i * 3.4, b[1])], [1.2, 1.2], lk.glow, 0.3)
    if world == "deep":
        for b in laid:
            if b[2] - b[0] > 16 and rng.random() < 0.2:
                mid = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
                rows = SIGNS[int(rng.integers(3))] if c.scale == 1 else ["X", "x"]
                sign(c, rows, *mid, {"X": lk.glow[1], "x": lk.glow[0]})
    if world in ("desert", "mars"):
        left = rng.random() < 0.5
        w = (x1 - x0) * rng.uniform(0.4, 0.75)
        a, b = (x0 - 3, x0 + w) if left else (x1 - w, x1 + 3)
        drift(c, a, b, a + 7 if left else b - 7, base, 8 if world == "desert" else 6, lk.growth)


def broken_top(w: int, h: int, base: int, seed: int) -> Callable[[float], float]:
    """Where a wall `w` wide and `h` high broke off: high on one side, stepping down."""
    rng = np.random.default_rng(seed + 50)
    high_left = seed % 2 == 0
    low, slope = rng.uniform(0.35, 0.55), rng.uniform(0.7, 1.5)
    phase = rng.uniform(0, 6)

    def top(x: float) -> float:
        t = np.clip(x / w, 0, 1)
        t = t if high_left else 1 - t
        return base - h * max(low, 1.04 - (1 - low) * t**slope - 0.1 * math.sin(x / 9 + phase) ** 2)

    return top


# --- walls ---------------------------------------------------------------------


def wall(world: str, tiles: int, high: int, variant: int) -> Callable[[Canvas], None]:
    seed = tiles * 100 + high + variant * 7 + (WORLDS.index(world) + 1) * 1000

    def draw(c: Canvas) -> None:
        lk = look(world)
        w, base = tiles * 32, c_height(c)
        x0, x1 = 4, w - 4
        if world == "mars":
            return panel_wall(c, lk, w, base, high * 2, seed, variant)
        laid = courses(c, x0, x1, base, broken_top(w, high * 2 - 3, base, seed), lk, seed)
        if high > 20:
            if world == "desert":
                frieze(c, lk, laid, base)
            if world == "cave":  # iron clamps across two of the joints
                for b in laid[1::4]:
                    if b[2] < x1 - 8:
                        block(c, b[2] - 5, b[1] + 5, b[2] + 5, b[1] + 9, lk.trim, 0.55, contact=0.5)
        dress(c, world, lk, laid, x0, x1, base, seed)

    return draw


def c_height(c: Canvas) -> int:
    return round(c.h / c.scale)


def frieze(c: Canvas, lk: Look, laid, base: int) -> None:
    """A painted band of triangles along the second course."""
    row = [b for b in laid if b[3] == base - lk.course]
    for b in row:
        band = box(c, b[0] + 1, b[1] + 4, b[2] - 1, b[1] + 11)
        flat(c, band, lk.stone, 0.3)
        tooth = np.abs(np.mod(c.x, 8) - 3.5)
        c.put(band & (c.y - b[1] - 4 > tooth * 1.6), np.full(c.x.shape, 0.6), lk.trim)


def panel_wall(c: Canvas, lk: Look, w: int, base: int, high: int, seed: int, variant: int) -> None:
    """What is left of a habitat's outer wall: bolted plates in a steel frame."""
    rng = np.random.default_rng(seed)
    n = max(2, w // 24)
    pitch = (w - 8) // n
    left_high = variant % 2 == 0
    for i in range(n):
        x = 4 + i * pitch
        rank = i if left_high else n - 1 - i
        top = base - high + 4 + even(rank * rng.uniform(0.12, 0.3) * high)
        top = min(top, base - 14)
        block(c, x, top, x + pitch, base, lk.stone, 0.46 + rng.uniform(-0.05, 0.05), False)
        flat(c, box(c, x, top, x + 1, base), lk.stone, 0.02)
        if base - top > 34:
            block(c, x + 4, top + 5, x + pitch - 4, base - 18, lk.stone, 0.36, contact=0.3)
            for y in range(top + 9, base - 22, 4):  # louvres
                flat(c, box(c, x + 6, y, x + pitch - 6, y + 2), lk.stone, 0.08)
        band = box(c, x + 1, base - 14, x + pitch, base - 8)
        flat(c, band, lk.stone, 0.12)
        c.put(band & (np.mod(c.x + c.y, 10) < 5), np.full(c.x.shape, 0.62), lk.trim)
        for y in (top + 3, base - 5):
            for u in (x + 3, x + pitch - 3):
                c.limb([(u, y), (u + 0.1, y)], [1.0, 1.0], lk.stone[3:], contact=0.35)
        if rank == n - 1:  # torn off: bent rods stand out of its top
            for u in (x + pitch * 0.35, x + pitch * 0.7):
                c.limb([(u, top + 1), (u + 1, top - 5), (u + 4, top - 8)], [1.0, 1.0, 1.0], lk.trim[:3], contact=0)
    dress(c, "mars", lk, [], 4, w - 4, base, seed)


# --- archways ------------------------------------------------------------------


def opening(c: Canvas, world: str, mid: float, half: float, spring: float, base: float, grow=0.0) -> np.ndarray:
    """The way through a gate, `grow` pixels wider all round."""
    dx, dy = c.x - mid, c.y - spring
    h = half + grow
    if world in ("desert", "deep"):  # pointed: where two circles overlap
        r, off = half * 1.45 + grow, half * 0.45
        crown = np.maximum(np.hypot(dx - off, dy), np.hypot(dx + off, dy)) <= r
    elif world == "jungle":  # stones pushed out over each other until they meet
        step = np.ceil(np.clip(-dy, 0, None) / 7)
        crown = (np.abs(dx) <= h - step * half * 0.17) & (-dy <= half * 1.25 + grow)
    elif world == "mars":  # a hatch with cut corners
        crown = (np.abs(dx) <= h) & (-dy <= h * 0.8) & (np.abs(dx) * 0.75 - dy <= h * 1.05)
    else:
        crown = np.hypot(dx, dy) <= h
    return np.where(dy <= 0, crown, np.abs(dx) <= h) & (c.y < base)


def arch(world: str, tiles: int, high: int) -> Callable[[Canvas], None]:
    seed = tiles * 100 + high + 40 + (WORLDS.index(world) + 1) * 1000

    def draw(c: Canvas) -> None:
        """An open gate in the last piece of its wall: one sees through it."""
        lk = look(world)
        w, base = tiles * 32, c_height(c)
        mid, half = (w - 1) / 2, w * 0.23 if tiles == 3 else w * 0.21
        rise = half * {"desert": 1.4, "deep": 1.4, "jungle": 1.25, "mars": 0.8}.get(world, 1.0)
        crown = base - high * 2 + 17
        spring = crown + rise
        ring = 8.0
        x0, x1 = 5, w - 5
        roof = base - high * 2 + 8
        hole = opening(c, world, mid, half, spring, base)

        if world == "mars":
            block(c, x0, roof - 2, x1, base, lk.stone, 0.44, True)
            for x in (x0 + 6, x1 - 7):
                for y in range(int(roof) + 6, base - 4, 10):
                    c.limb([(x, y), (x + 0.1, y)], [1.1, 1.1], lk.stone[3:], contact=0.4)
            laid = [(x0, roof - 2, x1, base)]
        else:
            laid = courses(c, x0, x1, base, lambda x: roof + 5 * math.sin(x / 11 + seed) ** 2, lk, seed)

        # The stones around the opening, each lit by where it faces
        collar = opening(c, world, mid, half, spring, base, ring) & ~hole
        turn = np.arctan2(c.y - spring, c.x - mid)
        above = c.y <= spring
        n = 9
        wedge = np.where(above, np.mod((turn + math.pi) / math.pi * n, 1.0), np.mod((c.y - spring) / 12, 1.0))
        index = np.where(above, np.floor((turn + math.pi) / math.pi * n), 20 + np.floor((c.y - spring) / 12))
        lean = np.where(above, -np.sin(turn) * 0.13 + np.cos(turn) * 0.05, 0.05 * np.sign(c.x - mid))
        ramp = lk.trim
        width = 0.09 if c.scale == 1 else 0.17
        tone = 0.56 + lean + 0.06 * np.sin(index * 2.6) + np.where(wedge > 1 - width, -0.3, 0)
        rim = ~opening(c, world, mid, half, spring, base, ring - (1.4 if c.scale == 1 else 2.2)) & collar
        c.put(collar, tone, ramp, 0.5)
        c.put(rim, tone - 0.26, ramp)
        if world == "mars":
            hazard = collar & ~rim & (np.mod(c.x + c.y, 12) < 6)
            flat(c, hazard, lk.stone, 0.12)
        # The keystone
        if world != "mars":
            top = crown - ring - 2
            key = [(mid - 5, top), (mid + 5, top), (mid + 3.4, crown + 3), (mid - 3.4, crown + 3)]
            c.shape(key, ramp, 0.72, (0, -0.02), 0.5)
            if world in ("desert", "deep", "lagoon", "jungle"):
                c.limb([(mid, top + 6), (mid + 0.1, top + 6)], [1.8, 1.8], lk.glow, contact=0.4)
        else:
            block(c, mid - 7, crown - 9, mid + 8, crown - 3, lk.stone[:4], 0.3, contact=0.4)
            flat(c, box(c, mid - 5, crown - 7, mid + 6, crown - 5), lk.glow, 0.7)
        # Where the wall is cut through, its far side stays in shadow
        hole = opening(c, world, mid, half, spring, base)
        deep = hole & ~opening(c, world, mid - 5, half, spring + 2, base)
        c.put(deep, 0.34 - (c.x - mid) / half * 0.12, lk.stone)
        c.on &= ~(hole & ~deep)
        # Bands where the arch springs
        for side in (-1, 1):
            a = mid + side * (half + ring / 2)
            block(c, a - ring / 2 - 2, spring - 2, a + ring / 2 + 2, spring + 4, ramp, 0.62, contact=0.4)
        reach = half + ring + 2
        laid = [b for b in laid if b[2] <= mid - reach or b[0] >= mid + reach]
        dress(c, world, lk, laid, x0, x1, base, seed)

    return draw


# --- landmarks -----------------------------------------------------------------


def obelisk(c: Canvas, lk: Look, w: int, base: int) -> None:
    """A needle of sandstone with a golden tip, its smaller twin broken beside it."""
    for mid, high, half, whole in ((68, 34, 8, False), (38, 86, 10, True)):
        block(c, mid - half - 5, base - 9, mid + half + 6, base, lk.stone, 0.44)
        block(c, mid - half - 2, base - 15, mid + half + 3, base - 8, lk.stone, 0.54)
        top = base - high
        a = half * (0.62 if whole else 0.8)
        cut = [(mid + a, top), (mid - a, top)] if whole else [(mid + a, top + 9), (mid + 1, top + 4), (mid - a, top)]
        ridge = (mid + 2, top) if whole else (mid + 1, top + 4)
        c.shape([(mid - half, base - 15), (mid + 2, base - 15), ridge, cut[-1]], lk.stone, 0.62, (0, -0.001), 0.4)
        ridge = (mid + 2, top + (0 if whole else 5))
        c.shape([(mid + 2, base - 15), (mid + half, base - 15), cut[0], ridge], lk.stone, 0.32)
        if whole:
            c.shape([(mid - a, top + 1), (mid + 2, top + 1), (mid + 0.5, top - 8)], GOLD, 0.72, (0, -0.02))
            c.shape([(mid + 2, top + 1), (mid + a, top + 1), (mid + 0.5, top - 8)], GOLD, 0.4)
        for i, y in enumerate(range(top + 8 + 6 * (not whole), base - 18, 9)):
            rows = SIGNS[i % 3] if c.scale == 1 else ["XX", "X."]
            sign(c, rows, mid - 3, y + 1, {"X": lk.stone[1]})
    drift(c, 2, 90, 58, base, 8, lk.growth)


def colonnade(c: Canvas, lk: Look, w: int, base: int) -> None:
    """Three marble columns that still carry a piece of their beam."""
    block(c, 4, base - 8, w - 4, base, lk.stone, 0.46)
    block(c, 8, base - 13, w - 8, base - 7, lk.stone, 0.56)
    tops_at = (base - 70, base - 70, base - 40)
    for mid, top in zip((20, 48, 77), tops_at):
        column(c, lk, "lagoon", mid, 6.0, top, base - 13)
        block(c, mid - 9, base - 17, mid + 10, base - 12, lk.trim, 0.55, contact=0.4)
        if top < base - 50:
            volutes(c, lk, mid, top)
        else:
            c.on &= ~(box(c, mid - 8, top - 2, mid + 9, top + 5) & (c.y < top + 2.5 + 2.4 * np.sin(c.x * 0.8)))
    block(c, 5, base - 82, 64, base - 74, lk.trim, 0.54, contact=0.5)
    block(c, 3, base - 87, 62, base - 81, lk.trim, 0.66, contact=0.3)
    for x in range(8, 58, 6):
        flat(c, box(c, x, base - 79, x + 2, base - 75), lk.trim, 0.25)
    c.shape([(6, base - 87), (52, base - 87), (30, base - 90)], lk.trim, 0.5)
    moss(c, 30, 60, base - 82, lk.growth, 4, 16)
    moss(c, 71, 83, base - 37, lk.growth, 9, 9)
    coral(c, 34, base - 13, lk.glow, 9, 2)
    coral(c, 88, base - 7, lk.glow, 7, 5)


def idol(c: Canvas, lk: Look, w: int, base: int) -> None:
    """A stone head as tall as a house, asleep but for its eyes."""
    mid = 46.0
    block(c, 12, base - 9, 84, base, lk.stone, 0.4)
    # the skull: a tall block with rounded shoulders, turned a little to the left
    dx, dy = (c.x - mid) / 27, (c.y - (base - 44)) / 40
    head = (np.abs(dx) ** 3.4 + np.abs(dy) ** 4 < 1) & (c.y < base - 7)
    c.put(head, 0.46 + dx * 0.1 - dy * 0.16 - np.clip(np.abs(dx) - 0.8, 0, 1) * 0.8, lk.stone, 0.4)
    # headdress
    band = head & (c.y < base - 66)
    c.put(band, 0.56 - dy * 0.05 + dx * 0.08, lk.trim)
    c.put(head & (np.abs(c.y - (base - 65)) < 1.2), np.full(c.x.shape, 0.1), lk.stone)
    for x in range(26, 70, 8):
        flat(c, band & box(c, x, base - 80, x + (1 if c.scale == 1 else 2), base - 67), lk.trim, 0.2)
    # brow, nose, cheeks, mouth
    c.limb([(26, base - 57), (40, base - 59), (43, base - 56)], [3.2, 3.4, 2.4], lk.stone[1:], contact=0.5)
    c.limb([(66, base - 57), (52, base - 59), (49, base - 56)], [3.2, 3.4, 2.4], lk.stone[1:], contact=0.5)
    for x in (33, 59):
        c.limb([(x - 5, base - 50), (x + 5, base - 50)], [3.4, 3.4], lk.stone[:1], contact=0)
        c.limb([(x - 3.6, base - 49.6), (x + 3.6, base - 49.6)], [1.5, 1.5], lk.glow, contact=0)
        c.limb([(x - 1.5, base - 49.8), (x + 1.5, base - 49.8)], [0.8, 0.8], lk.glow[2:], contact=0)
    c.limb([(46, base - 56), (45.6, base - 36)], [2.6, 5.0], lk.stone[1:], contact=0.5)
    c.limb([(34, base - 24), (46, base - 25.5), (58, base - 24)], [2.6, 3.4, 2.6], lk.stone[1:], contact=0.5)
    c.limb([(33, base - 23.6), (46, base - 24.4), (59, base - 23.6)], [0.9, 1.1, 0.9], lk.stone[:1], contact=0)
    crack = [(66, base - 64), (62, base - 58), (66, base - 48), (63, base - 38)]
    c.limb(crack, [0.8, 1.0, 0.8, 0.6], lk.stone[:1], contact=0)
    sign(c, SIGNS[1] if c.scale == 1 else ["X", "x"], 46, base - 73, {"X": lk.glow[1], "x": lk.glow[0]})
    moss(c, 22, 44, base - 82, lk.growth, 3, 12)
    moss(c, 60, 74, base - 60, lk.growth, 8, 14)
    moss(c, 14, 30, base - 8, lk.growth, 6, 5)


def guardian(c: Canvas, lk: Look, w: int, base: int) -> None:
    """The dragon that keeps the temple, in a disc of stone: horns, a broad snout, eyes of jade."""
    mid, high = 47.5, base - 47.0
    block(c, 8, base - 9, w - 8, base, lk.stone, 0.42)
    block(c, 14, base - 16, w - 14, base - 8, lk.stone, 0.52, contact=0.4)
    dx, dy = c.x - mid, c.y - high
    r, a = np.hypot(dx, dy), np.arctan2(dy, dx)
    lit = -(0.42 * dx * -1 + 0.9 * dy) / np.maximum(r, 1)
    chipped = 38 - np.clip(4 * np.sin(a * 2.0 + 0.4) - 2.6, 0, 9) * 2.5
    disc = (r < chipped) & (c.y < base - 15)
    c.put(disc, 0.44 + 0.12 * lit, lk.stone, 0.5)
    c.put(disc & (r > 34), 0.6 + 0.16 * lit, lk.trim)
    ray = np.abs(np.mod(a / math.tau * 20, 1) - 0.5)  # its rays
    c.put(disc & (r > 27) & (r < 33) & (ray < 0.2), 0.62 + 0.12 * lit, lk.trim)
    c.put(disc & ((np.abs(r - 34) < 0.7) | (np.abs(r - 26.4) < 0.7)), np.full(c.x.shape, 0.1), lk.stone)
    for s in (-1, 1):
        horn = [
            (mid + s * 8, high - 13),
            (mid + s * 17, high - 21),
            (mid + s * 25, high - 22),
            (mid + s * 29, high - 31),
        ]
        c.limb(horn, [4.4, 3.8, 2.8, 1.0], lk.trim, contact=0.5)
        mane = [(mid + s * 14, high + 2), (mid + s * 23, high + 5), (mid + s * 25, high + 14)]
        c.limb(mane, [4.0, 2.8, 1.0], lk.stone[1:], contact=0.5)
    skull = (np.abs(dx) / 17) ** 2.6 + (np.abs(dy + 4) / 15) ** 2.6 < 1
    c.put(skull, 0.56 - dy * 0.008 + dx * 0.004, lk.stone, 0.5)
    snout = (np.abs(dx) / 12.5) ** 3 + (np.abs(dy - 11) / 10.5) ** 3 < 1
    c.put(snout, 0.66 - (dy - 11) * 0.016, lk.stone, 0.5)
    for s in (-1, 1):
        c.limb([(mid + s * 3, high - 3), (mid + s * 15, high - 9)], [2.6, 2.2], lk.trim, contact=0.5)
        c.limb([(mid + s * 6, high + 0.6), (mid + s * 12, high - 1.6)], [2.6, 2.2], lk.stone[:1], contact=0)
        c.limb([(mid + s * 7, high + 0.6), (mid + s * 10.6, high - 0.8)], [1.6, 1.4], lk.glow, contact=0, bias=0.1)
        c.limb([(mid + s * 5, high + 7), (mid + s * 5.2, high + 7)], [1.5, 1.5], lk.stone[:1], contact=0)
    jaw = (np.abs(dx) < 11) & (np.abs(dy - 16 + (dx / 9) ** 2) < 2.4)
    c.put(jaw, np.full(c.x.shape, 0.03), lk.stone)
    c.put(
        jaw & (np.abs(np.mod(dx + 2.2, 4.4) - 2.2) < 1.4) & (dy < 17 - (dx / 9) ** 2), np.full(c.x.shape, 0.8), lk.trim
    )
    root(c, mid + 29, high - 23, base - 9, 41, 5)
    root(c, mid - 33, high - 12, base - 9, 43, 4)
    moss(c, mid - 20, mid + 14, high - 37, lk.growth, 3, 13)
    moss(c, mid + 20, mid + 34, high - 24, lk.growth, 8, 16)
    moss(c, 9, 30, base - 9, lk.growth, 6, 6)
    moss(c, 60, 86, base - 9, lk.growth, 12, 6)
    petals(c, mid + 5, high - 38)
    petals(c, 16, base - 17)


def tomb(c: Canvas, lk: Look, w: int, base: int) -> None:
    """A door into the rock with an iron ring, candles burning on its steps."""
    laid = courses(c, 5, w - 5, base, lambda x: base - 86 + 12 * abs(x - 48) / 30, lk, 77, 0.42)
    mid = 47.5
    frame = opening(c, "sky", mid, 24, base - 40, base)
    door = opening(c, "sky", mid, 17, base - 40, base)
    c.put(frame & ~door, 0.56 - (c.y - base + 60) * 0.004 + (c.x - mid) * 0.004, lk.stone, 0.5)
    ring = frame & ~opening(c, "sky", mid, 22, base - 40, base)
    flat(c, ring, lk.stone, 0.24)
    c.put(door, 0.44 - (c.y - base + 40) * 0.003, lk.trim)
    c.put(door & ~opening(c, "sky", mid, 15.4, base - 40, base), np.full(c.x.shape, 0.02), lk.trim)
    flat(c, door & (np.abs(c.x - mid) < 1), lk.trim, 0.0)
    for y in (base - 46, base - 22):
        c.put(door & (np.abs(c.y - y) < 2.4), 0.62 - (c.y - y) * 0.09, lk.trim)
        for x in (36, 42, 53, 59):
            c.limb([(x, y), (x + 0.1, y)], [1.1, 1.1], lk.trim[3:], contact=0.4)
    for x in (43, 52):
        a = np.hypot(c.x - x, c.y - (base - 31))
        c.put((a < 3.8) & (a > 2.0), 0.7 - (c.y - base + 31) * 0.08, lk.trim, 0.4)
    block(c, 14, base - 8, w - 14, base, lk.stone, 0.5, contact=0.5)
    for x, h in ((20, 9), (25, 5), (71, 6), (76, 10)):
        c.limb([(x, base - 9), (x, base - 9 - h)], [1.7, 1.6], rgb("6c5a5c", "b09c88", "ece0bc", "fff8dc"), contact=0.4)
        c.limb([(x, base - 11 - h), (x + 0.2, base - 15.5 - h)], [1.6, 0.8], lk.glow, contact=0)
    dress(c, "cave", lk, laid, 5, w - 5, base, 31)


def terrace(c: Canvas, lk: Look, w: int, base: int) -> None:
    """A lookout's corner: a tall window over a wall gone to the ivy."""
    laid = courses(c, 6, w - 6, base, lambda x: base - 88 + max(0, x - 46) * 1.5, lk, 21)
    hole = opening(c, "sky", 32, 8, base - 54, base - 32)
    collar = opening(c, "sky", 32, 14, base - 54, base - 28)
    c.put(collar, 0.62 - (c.y - base + 56) * 0.004, lk.trim, 0.5)
    c.put(hole, np.full(c.x.shape, 0.2), lk.stone)
    c.on &= ~(hole & opening(c, "sky", 29, 8, base - 52, base - 32))
    block(c, 14, base - 32, 51, base - 27, lk.trim, 0.66, contact=0.5)
    dress(c, "sky", lk, laid, 6, w - 6, base, 5)
    moss(c, 8, 24, base - 86, lk.growth, 2, 24)


MARKS = {"sky": terrace, "desert": obelisk, "lagoon": colonnade, "deep": idol, "cave": tomb, "jungle": guardian}


# --- pillars -------------------------------------------------------------------


def column(c: Canvas, lk: Look, world: str, mid: float, half: float, top: float, bottom: float) -> None:
    """A round shaft: flutes, bands or drums, by its world."""
    u = (c.x - mid) / half
    mask = (np.abs(u) <= 1) & (c.y >= top) & (c.y < bottom)
    tone = 0.53 + 0.2 * np.sin((u + 0.25) * 1.5) - 0.42 * np.clip(np.abs(u - 0.1) - 0.62, 0, 1)
    if world in ("sky", "lagoon"):
        if c.scale == 1:
            groove = np.mod(np.arcsin(np.clip(u, -1, 1)) / (math.pi / 6) + 0.5, 1.0)
            tone += np.where(groove < 0.3, -0.13, 0.03)
        else:
            tone += np.where(np.mod(np.floor((c.x - mid) / 2), 2) == 0, -0.07, 0.03)
    c.put(mask, tone, lk.stone)
    pitch = {"sky": 44, "lagoon": 44, "desert": 36, "deep": 32, "cave": 40, "jungle": 46}[world]
    low = np.mod(np.floor(c.y), pitch)
    if world in ("sky", "lagoon", "cave"):  # joints between its drums
        c.put(mask & (low == 0), tone - 0.3, lk.stone)
        c.put(mask & (low == 1), tone + 0.1, lk.stone)
    if world == "desert":  # painted bands
        band = mask & (low < 10)
        c.put(band, tone + 0.02, lk.trim)
        c.put(band & ((low < 1) | (low == 9)), tone - 0.3, lk.trim)
        tooth = np.abs(np.mod(c.x - mid + 3, 6) - 2.5)
        c.put(band & (low >= 2) & (low - 2 > tooth * 1.9), tone - 0.02, lk.glow)
    if world == "deep":  # rings, and a sign that glows between two of them
        c.put(mask & (low < 5), tone + 0.14 - low * 0.05, lk.trim)
        c.put(mask & (low == 5), tone - 0.3, lk.stone)
    if world == "jungle":  # carved bands, and a root that winds down it
        band = mask & (low < 13)
        c.put(band, tone + 0.04, lk.trim)
        c.put(band & ((low < 1) | (low == 12)), tone - 0.32, lk.trim)
        fret = np.mod(c.x - mid + np.where(low < 6, 0, 4), 8)
        c.put(band & (low > 2) & (low < 10) & (fret < 3), tone - 0.2, lk.trim)
        c.put(mask & ((low == 29) | (low == 30)), tone - 0.26 + (low == 30) * 0.36, lk.stone)
        for turn, thick in ((0.0, 2.0), (2.4, 1.3)):
            swing = np.sin(c.y / 176 * math.tau * 2 + turn)  # it closes after one length of the shaft
            x = mid + swing * (half + 1)
            d = np.abs(c.x - x) / thick
            seen = (d < 1) & (np.cos(c.y / 176 * math.tau * 2 + turn) > -0.35) & (c.y >= top) & (c.y < bottom)
            c.put(seen, 0.62 + 0.3 * (c.x - x) / thick, BARK, 0.5)
    if world == "cave":  # iron bands with bolts
        band = mask & (low >= 16) & (low < 22)
        c.put(band, tone + 0.05 - (low - 16) * 0.03, lk.trim)
        c.put(mask & (low == 22), tone - 0.25, lk.stone)


def volutes(c: Canvas, lk: Look, mid: float, top: float) -> None:
    for s in (-1, 1):
        x = mid + s * 7.5
        r = np.hypot(c.x - x, c.y - top - 3)
        c.put(r < 4.2, 0.66 - (c.y - top - 3) * 0.05, lk.trim, 0.45)
        c.put((r < 2.4) & (r > 1.1), np.full(c.x.shape, 0.2), lk.trim)
    block(c, mid - 9, top - 4, mid + 10, top + 1, lk.trim, 0.66, contact=0.3)


def truss(c: Canvas, lk: Look, top: float, bottom: float) -> None:
    """Two steel posts, laced."""
    span = 28
    n = np.floor(c.y / span)
    low = np.mod(c.y, span)
    inside = (c.y >= top) & (c.y < bottom)
    for flip in (0, 1):
        t = low / span
        x = np.where((n + flip) % 2 == 0, 8 + t * 12, 20 - t * 12)
        c.put(inside & (np.abs(c.x - x) < 1.5) & (low > 2), np.full(c.x.shape, 0.3 + 0.2 * flip), lk.stone)
    for x in (4, 19):
        bar = inside & (c.x >= x) & (c.x < x + 5)
        c.put(bar, 0.62 - np.abs(c.x - x - 2.5) * 0.11 + (c.x - x) * 0.01, lk.stone, 0.4)
        c.put(bar & (c.x == x), np.full(c.x.shape, 0.1), lk.stone)
    plate = inside & (low < 6) & (c.x >= 3) & (c.x < 25)
    c.put(plate, 0.6 - low * 0.05, lk.trim, 0.4)
    for x in (6, 21):
        c.put(inside & (np.hypot(c.x - x, low - 2.5) < 1.3), np.full(c.x.shape, 0.9), lk.stone)


def pillar(world: str, part: str) -> Callable[[Canvas], None]:
    def draw(c: Canvas) -> None:
        lk = look(world)
        w, h = round(c.w / c.scale), c_height(c)
        mid = (w - 1) / 2
        half = {"cave": 10.0, "deep": 11.0, "desert": 9.5}.get(world, 9.0)
        if part == "shaft":
            if world == "mars":
                truss(c, lk, 0, h)
            else:
                column(c, lk, world, mid, half, 0, h)
            if world == "deep":
                for y in range(18, h, 64):
                    rows = SIGNS[y // 64 % 3] if c.scale == 1 else ["X", "x"]
                    sign(c, rows, mid, y, {"X": lk.glow[1], "x": lk.glow[0]})
        elif part == "broken":
            if world == "mars":
                truss(c, lk, 0, h - 8)
                for x, bend in ((6, -2), (21, 3)):
                    rod = [(x, h - 9), (x + bend * 0.4, h - 5), (x + bend, h - 2)]
                    c.limb(rod, [2.0, 1.7, 1.0], lk.stone[1:4], 0.2)
            else:
                column(c, lk, world, mid, half, 0, h)
                edge = h - 5 - 5 * np.sin(c.x * 0.45 + 1) - 3 * np.sin(c.x * 1.3)
                edge = np.floor(edge / 2) * 2
                c.put(c.on & (c.y >= edge - 3), np.full(c.x.shape, 0.12), lk.stone)
                c.on &= c.y < edge
        elif part == "cap":
            head(c, lk, world, mid, half, w)
        else:
            foot(c, lk, world, mid, half, w, h)

    return draw


def head(c: Canvas, lk: Look, world: str, mid: float, half: float, w: int) -> None:
    """The piece between a pillar and what it carries; the shaft goes on below it."""
    if world == "mars":
        c.shape([(2, 6), (w - 2, 6), (mid + 13, 20), (mid - 12, 20)], lk.stone, 0.4, (0, -0.012))
        block(c, 0, 0, w, 7, lk.stone, 0.56)
        for x in (6, mid, w - 7):
            c.limb([(x, 3.4), (x + 0.1, 3.4)], [1.1, 1.1], lk.trim[2:], contact=0.4)
        block(c, mid - 13, 17, mid + 14, 22, lk.trim, 0.55, contact=0.4)
        return
    if world == "desert":  # an open flower of stone
        y = np.clip(c.y - 6, 0, 16) / 16
        wide = half + 1 + (1 - y) ** 1.7 * 10
        bell = (np.abs(c.x - mid) <= wide) & (c.y >= 5) & (c.y < 22)
        leaf = np.mod((c.x - mid) / wide * 3.5 + 0.5, 1.0)
        fold = np.where(leaf < (0.16 if c.scale == 1 else 0.24), 0.25, 0)
        c.put(bell, 0.58 - y * 0.15 + (c.x - mid) * 0.006 - fold, lk.trim)
        block(c, 2, 0, w - 2, 7, lk.stone, 0.58, contact=0.4)
        block(c, mid - half - 1, 20, mid + half + 2, 24, lk.glow, 0.5, contact=0.4)
    elif world == "lagoon":
        volutes(c, lk, mid, 8)
        block(c, 5, 0, w - 5, 6, lk.trim, 0.6)
        c.put(c.on & (np.abs(c.x - mid) < 9) & (c.y >= 9) & (c.y < 14), 0.55 - (c.y - 9) * 0.05, lk.stone)
        for s in (-1, 1):
            r = np.hypot(c.x - mid - s * 10.5, c.y - 12)
            c.put(r < 5, 0.66 - (c.y - 12) * 0.05, lk.trim, 0.45)
            c.put((r < 3.2) & (r > 1.7), np.full(c.x.shape, 0.2), lk.trim)
        block(c, mid - 13, 4, mid + 14, 9, lk.trim, 0.7, contact=0.3)
        moss(c, 8, 18, 1.5, lk.growth, 3, 13)
    else:  # stepped slabs under a beam
        block(c, 0 + 2, 0, w - 2, 8, lk.stone, 0.52)
        block(c, 6, 7, w - 6, 14, lk.trim if world != "cave" else lk.stone, 0.46, contact=0.4)
        block(c, 9, 13, w - 9, 19, lk.trim, 0.56, contact=0.4)
        if world == "deep":
            for x in (12, mid, w - 13):
                c.limb([(x, 4), (x + 0.1, 4)], [1.3, 1.3], lk.glow, contact=0.3)
        if world == "sky":
            moss(c, 5, 17, 1.5, lk.growth, 8, 15)
        if world == "cave":
            moss(c, w - 18, w - 6, 7.5, lk.growth, 5, 8)
        if world == "jungle":
            moss(c, 3, w - 12, 1.5, lk.growth, 8, 17)
            petals(c, w - 13, 3)


def foot(c: Canvas, lk: Look, world: str, mid: float, half: float, w: int, h: int) -> None:
    if world == "mars":
        c.shape([(mid - 12, h - 18), (mid + 13, h - 18), (w - 5, h - 6), (5, h - 6)], lk.stone, 0.46, (0, -0.012))
        block(c, 2, h - 8, w - 2, h, lk.stone, 0.5, contact=0.4)
        for x in (7, w - 8):
            c.limb([(x, h - 4), (x + 0.1, h - 4)], [1.3, 1.3], lk.trim[2:], contact=0.4)
        drift(c, 0, w, w - 12, h, 6, lk.growth)
        return
    block(c, mid - half - 2, h - 20, mid + half + 3, h - 14, lk.trim, 0.6, contact=0.4)
    block(c, mid - half - 5, h - 15, mid + half + 6, h - 8, lk.stone, 0.52, contact=0.4)
    block(c, 2, h - 9, w - 2, h, lk.stone, 0.46, contact=0.4)
    if world == "desert":
        drift(c, 0, w, 12, h, 8, lk.growth)
    elif world == "lagoon":
        coral(c, w - 11, h - 8, lk.glow, 7, 3)
    else:
        moss(c, 4, 16, h - 8, lk.growth, 4 + len(world), 5)


# --- sheets --------------------------------------------------------------------


def piece(world: str, name: str) -> Callable[[Canvas], None]:
    if name in ("cap", "shaft", "foot", "broken"):
        return pillar(world, name)
    if name == "mark":
        return lambda c: MARKS[world](c, look(world), round(c.w / c.scale), c_height(c))
    if name[:4] in ("arch", "gate"):
        return arch(world, int(name[4]), CELLS[name].h)
    kind, variant = name.split("_")
    return wall(world, int(kind[-1]), CELLS[name].h, int(variant))


def draw_sheet(world: str, scale: float) -> Image.Image:
    k = round(scale * 2)
    out = Image.new("RGBA", (SHEET[0] * k, SHEET[1] * k))
    for name, cell in CELLS.items():
        if name == "mark" and world not in MARKS:
            continue
        c = Canvas(scale, cell.w * 2, cell.h * 2)
        piece(world, name)(c)
        c.keep |= c.on
        out.paste(c.image(), (cell.x * k, cell.y * k))
    return out


SKIES = {"sky": (74, 176, 226), "desert": (128, 184, 230), "mars": (228, 160, 116), "lagoon": (120, 200, 230),
         "deep": (24, 78, 124), "cave": (40, 32, 48), "jungle": (176, 212, 170)}  # fmt: skip


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--only", default=None, help="this world alone")
    ap.add_argument("--preview", default=None, help="write a montage here instead")
    ap.add_argument("--low", action="store_true", help="preview at one pixel per game pixel")
    args = ap.parse_args()
    worlds = [w for w in WORLDS if args.only in (None, w)]
    if args.preview:
        scale, zoom = (0.5, 4) if args.low else (1.0, 2)
        w, h = SHEET[0] * 4, SHEET[1] * 4
        out = Image.new("RGB", (w, h * len(worlds)))
        for i, world in enumerate(worlds):
            art = draw_sheet(world, scale)
            back = Image.new("RGB", (w, h), SKIES[world])
            art = art.resize((art.width * zoom, art.height * zoom), Image.Resampling.NEAREST)
            back.paste(art, (0, 0), art)
            out.paste(back, (0, i * h))
        out.save(args.preview)
        return
    for root, scale in ((HIGH, 1.0), (LOW, 0.5)):
        for world in worlds:
            write(draw_sheet(world, scale), root, f"ruins/{world}.png")


if __name__ == "__main__":
    main()
