"""Trees, grass, vines, bushes, sea plants, crystals and lanterns, at two pixel densities.

Every plant is drawn once, upright, onto a sheet of its world; the game bends it by moving
its rows (scripts/plants.py, scripts/living_decor.py), so nothing is drawn while it plays.

    plants/tree-<world>.png              the trees of scripts/living_decor.py
    plants/<kind>-<world>.png            grass, stone, sand, mars, seagrass, kelp, vine, ivy, bush, sea
    plants/crystal-<rock>-<kind>.png     crystal groups, resting and flashing
    plants/lantern-<world>.png           stone and paper lanterns, by flicker and flare

Both `data/images` (one pixel per game pixel) and `data/images_hd` (two) get them. Sizes and
anchors of the cells are in scripts/plants.py (`CELLS`). Drawn with the limbs, shapes and
light of the figures (tools/gen_figures.py).

Usage:
    python tools/gen_plants.py [--only PREFIX] [--preview PATH [--low]]
"""

from __future__ import annotations

import argparse
import math
import os
import random
import sys
from typing import Callable, Iterable

from gen_figures import BONE, GOLD, HIGH, LOW, Canvas, rgb, sheet, write
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scripts import plants  # noqa: E402
from scripts.living_decor import tree_shape  # noqa: E402

Point = tuple[float, float]
Ramp = list[tuple[int, int, int]]

# Color ramps, dark to light: shadows go blue, lights go to the sun
LEAF = {
    "sky": rgb("12303c", "1c4c44", "2c7048", "4e9a4c", "86c456", "c4e674"),
    "lagoon": rgb("123c40", "1a5e4c", "2a8656", "50b05c", "92d468", "d4f08c"),
    "cave": rgb("10282e", "18423e", "28644c", "469062", "74bc80", "b0e4a8"),
    "deep": rgb("0c2c36", "14494c", "22706a", "3a9c88", "70cca8", "b4f4d0"),
    "desert": rgb("2a3424", "42522e", "647638", "8e9c48", "bcc264", "e6e294"),
    "mars": rgb("28102c", "4a1c44", "762e5a", "a84a6c", "d67a80", "f8b498"),
}
GRASS = {
    "sky": rgb("164038", "20603e", "348a44", "5cb44c", "9cd85c", "dcf48c"),
    "lagoon": rgb("144840", "1e6a4a", "329452", "58bc5c", "98dc70", "dcf69c"),
    "cave": rgb("122e30", "1c4a42", "2e6e50", "4c9866", "7cc488", "b8e8b0"),
    "deep": rgb("0e323a", "185452", "287c6c", "42a88a", "78d4ac", "bcf6d4"),
    "desert": rgb("28402c", "3e6034", "5e843e", "86a84e", "b4cc6c", "e0ec9c"),
    "mars": rgb("2c3828", "465434", "687840", "929c52", "bcc072", "e4e2a0"),
}
STRAW = rgb("5c4028", "86643a", "b08c4e", "d4b46c", "f0d898", "fff2cc")
EMBERWORT = rgb("48182c", "7a2830", "b04a34", "dc7640", "f8a85c", "ffdc94")
WEED = {
    "lagoon": rgb("0e4448", "166458", "268c6a", "48b67c", "88dc98", "ccf6bc"),
    "deep": rgb("0a3040", "125056", "1e7872", "3aa892", "76dcb8", "c0ffe4"),
}
BARK = {
    "sky": rgb("2a1822", "482a2c", "6e4236", "986044", "c4885a"),
    "desert": rgb("38261e", "5c4030", "84603f", "ac8454", "d4b07a"),
    "mars": rgb("22121e", "3e2432", "5e3a4a", "845a66", "b08888"),
}
SAKURA_LEAF = rgb("5a2648", "8e4470", "c46c98", "ea9cbc", "fcc8d8", "fff0f4")
SAKURA_BARK = rgb("1e141c", "36262e", "543e44", "7a5e60", "a88a86")
FLOWERS = {
    "sky": (rgb("c4c0d8", "ffffff"), GOLD[2]),
    "lagoon": (rgb("d8584c", "ff9880"), GOLD[3]),
    "cave": (rgb("4cc4b8", "b4fff0"), (240, 255, 250)),
    "desert": (rgb("d06850", "ffa080"), GOLD[3]),
    "mars": (rgb("f0a050", "ffe0a0"), (255, 250, 220)),
}
GEM = {
    "cyan": rgb("10384e", "1a6a92", "34a4cc", "78dcf4", "c8f8ff", "ffffff"),
    "amethyst": rgb("2e1652", "56309a", "8a58d0", "bc90f4", "e8d0ff", "ffffff"),
    "teal": rgb("0a3c44", "14706e", "2caa9c", "68e0c8", "bcfff0", "ffffff"),
}
ROCK = {
    "mars": rgb("401c20", "6a302a", "984c36", "c47248"),
    "cave": rgb("1e2030", "343850", "525a74", "7c869c"),
    "deep": rgb("10242e", "1e4048", "346068", "588c90"),
}
MASONRY = {
    "sky": rgb("2c3044", "4a5268", "727e92", "a0acb8", "d0d8dc"),
    "desert": rgb("4a3228", "755438", "a47e50", "cca872", "f0d8a4"),
}
MOSS = {"sky": rgb("2c6044", "4c8c4c", "84b85c"), "desert": rgb("6c6438", "928848", "bcb068")}
RED = rgb("4a1020", "8a1c2c", "c4342f", "ee6440", "ffa45c", "ffe0a0")
SEA = {
    "lagoon": {
        "fan": rgb("5c1c40", "982e54", "d85068", "fc8878", "ffc4a0", "fff0dc"),
        "anemone": rgb("421c5c", "743488", "b056b4", "e08cdc", "fcc4f4", "fff0ff"),
        "tubes": rgb("5a3820", "946024", "ce9434", "f4c85c", "ffec9c", "fffce0"),
        "lettuce": rgb("104840", "1c7048", "349c54", "68c864", "b0ec88", "e8ffc4"),
    },
    "deep": {
        "fan": rgb("141c54", "263a86", "4462bc", "7ca0ec", "bcdcff", "f0faff"),
        "anemone": rgb("0c3c4c", "186470", "30a09c", "6cdcc8", "bcfff0", "f4fffc"),
        "tubes": rgb("34144c", "5c2c84", "9054c0", "c890f0", "eccaff", "fcf0ff"),
        "lettuce": rgb("08303c", "105058", "207c7c", "42b0a0", "8ce8c8", "d4ffee"),
    },
}


class Pot:
    """A cell to grow a plant in. Points are HD pixels from its anchor: right, and up
    (or down, for what hangs)."""

    def __init__(self, scale: float, kind: str, hang: bool = False) -> None:
        cell = plants.CELLS[kind]
        self.c = Canvas(scale, cell.w * 2, cell.h * 2)
        self.scale, self.hang = scale, hang
        self.ax, self.ay = cell.ax * 2 + 0.5, cell.ay * 2 + (0.0 if hang else 1.5)
        self.fine = scale == 1

    def at(self, x: float, up: float) -> Point:
        return self.ax + x, self.ay + up if self.hang else self.ay - up

    def stem(self, points: Iterable[Point], r0: float, r1: float, ramp: Ramp, contact=0.35, bias=0.0) -> None:
        """A tapering stalk or blade."""
        pts = [self.at(*p) for p in points]
        n = len(pts) - 1
        thin = 0.45 if self.fine else 1.02  # at one pixel per game pixel a stalk must not break
        self.c.limb(pts, [max(thin, r0 + (r1 - r0) * i / n) for i in range(n + 1)], ramp, contact, bias)

    def leaf(self, x: float, up: float, angle: float, length: float, width: float, ramp: Ramp, tone=0.5) -> None:
        """A pointed leaf from (x, up), `angle` radians from upright (hanging: from
        straight down), positive to the right, with a lit half and a rib."""
        dx, dy = math.sin(angle), math.cos(angle)
        tip = (x + dx * length, up + dy * length)
        mid = (x + dx * length * 0.42, up + dy * length * 0.42)
        side = (dy * width, -dx * width)
        a, b, m, t = (self.at(*p) for p in ((x, up), tip, mid, tip))
        right = self.at(mid[0] + side[0], mid[1] + side[1])
        left = self.at(mid[0] - side[0], mid[1] - side[1])
        if not self.fine:
            self.c.limb([a, m, t], [1.0, max(1.1, width), 1.0], ramp, 0, tone - 0.5)
            return
        up_first = left[1] < right[1] or (left[1] == right[1])
        for half, lit in ((left, up_first), (right, not up_first)):
            self.c.shape([a, half, b], ramp, tone + (0.13 if lit else -0.1), (0, 0), 0.3 if half is left else 0)
        self.c.limb([a, m, t], [0.5, 0.5, 0.4], ramp, 0, tone - 0.5 + (0.12 if tone < 0.7 else 0.0))

    def dot(self, x: float, up: float, r: float, ramp: Ramp, contact=0.3, bias=0.0) -> None:
        p = self.at(x, up)
        self.c.limb([p, (p[0] + 0.1, p[1])], [max(r, 0.5 if self.fine else 1.0)] * 2, ramp, contact, bias)

    def flower(self, x: float, up: float, r: float, petals: Ramp, heart) -> None:
        if not self.fine:
            self.dot(x, up, max(r, 1.5), petals, 0)
            self.dot(x, up, 0.8, [heart], 0)
            return
        for k in range(5):
            a = k * math.tau / 5 + 0.3
            self.dot(x + math.cos(a) * r * 0.66, up + math.sin(a) * r * 0.66, r * 0.52, petals, 0.25)
        self.dot(x, up, r * 0.36, [heart], 0)

    def foliage(self, blobs, ramp: Ramp, seed: int, size=2.6, bloom=None, share=0.05, floor=None) -> None:
        """A crown of leaves filling (x, up, radius) balls: many small clumps, each lit from
        above and dark beneath, so that the lit top of one stands out from the one behind;
        each leaf is one dab of color."""
        rng = random.Random(seed)
        c, lx, ly = self.c, self.c.light[0], -self.c.light[1]
        top, low = max(up + r for _x, up, r in blobs), min(up - r for _x, up, r in blobs)
        mid, half = (top + low) / 2, (top - low) / 2
        wide = max(abs(x) + r for x, _up, r in blobs)
        size = size if self.fine else max(size, 3.0)
        clumps = []
        for bx, bup, r in blobs:
            c.limb([self.at(bx, bup)] * 2, [r * 0.86] * 2, ramp[:2], 0)
            n = max(4, round(r * 0.62))
            for k in range(n):  # evenly round the ball, and some within
                a = k * math.tau * 0.618
                d = math.sqrt((k + 0.5) / n) * r * 0.8
                small = max(3.4, r * rng.uniform(0.34, 0.5))
                clumps.append((bx + math.cos(a) * d, bup + math.sin(a) * d * 0.92, small))
        clumps.sort(key=lambda b: -b[1] + rng.uniform(-2, 2))
        for bx, bup, r in clumps:
            glow = 0.17 * ((bup - mid) / half) + 0.07 * bx / wide  # the whole crown in the light
            dabs = []
            for _ in range(int(r * r * (2.0 if self.fine else 1.2) * (2.6 / size) ** 2)):
                a, d = rng.uniform(0, math.tau), math.sqrt(rng.random()) * (r + 0.4)
                dabs.append((math.cos(a) * d, math.sin(a) * d, rng.uniform(-0.07, 0.07), rng.uniform(-0.7, 0.7)))
            dabs.sort(key=lambda p: p[0] * lx + p[1] * ly)
            for dx, dy, jitter, turn in dabs:
                nx, ny = dx / (r + 0.4), dy / (r + 0.4)
                tone = 0.4 + 0.33 * (nx * lx + ny * ly) + glow + jitter
                x, up = bx + dx, bup + dy
                if floor is not None and up < floor:
                    continue
                self.dab(x, up, math.atan2(nx, ny) * 0.6 + turn, size * rng.uniform(0.8, 1.15), tone, ramp)
            if bloom and rng.random() < share * r:
                self.flower(bx + rng.uniform(-1, 1), bup + r * 0.4, 2.2, *bloom)

    def dab(self, x: float, up: float, turn: float, r: float, tone: float, ramp: Ramp) -> None:
        """One leaf as a flat little oval with a lit upper edge."""
        px, py = self.at(x, up)
        c, k = self.c, self.scale
        x0, x1 = max(0, int((px - r - 1) * k)), min(c.w, int((px + r + 2) * k) + 1)
        y0, y1 = max(0, int((py - r - 1) * k)), min(c.h, int((py + r + 2) * k) + 1)
        if x0 >= x1 or y0 >= y1:
            return
        dx, dy = c.x[y0:y1, x0:x1] - px, c.y[y0:y1, x0:x1] - py
        s, co = math.sin(turn), math.cos(turn)
        along, across = (dx * s - dy * co) / r, (dx * co + dy * s) / (r * 0.62)
        inside = along**2 + across**2 <= 1
        shade = tone + np.where(dy < -0.25 * r, 0.09, -0.03)
        steps = np.clip((shade * len(ramp)).astype(int), 0, len(ramp) - 1)
        c.rgb[y0:y1, x0:x1][inside] = np.array(ramp, np.uint8)[steps[inside]]
        c.on[y0:y1, x0:x1] |= inside

    def image(self) -> Image.Image:
        self.c.keep |= self.c.on
        return self.c.image()


def curve(x: float, up: float, angle: float, length: float, droop: float, n: int = 7) -> list[Point]:
    """Points along a blade that starts at `angle` (radians from upright) and turns by `droop`."""
    pts = [(x, up)]
    for i in range(n):
        a = angle + droop * ((i + 0.5) / n) ** 1.3
        x += math.sin(a) * length / n
        up += math.cos(a) * length / n
        pts.append((x, up))
    return pts


# --- trees -------------------------------------------------------------------


def tree(world: str, variant: int) -> Callable[[float], Image.Image]:
    def draw(scale: float) -> Image.Image:
        shape = tree_shape(variant)
        pot = Pot(scale, "tree")
        bark = SAKURA_BARK if shape.sakura else BARK[world]
        crown = SAKURA_LEAF if shape.sakura else LEAF[world]
        height = shape.trunk_h * 2 + 6

        def trunk_x(up: float) -> float:
            return shape.lean * up + 1.6 * math.sin(up * 0.09 + variant)

        for h0, ex, ey, thick in shape.branches:
            up0 = h0 * 2
            mid = ((trunk_x(up0) + ex * 2) / 2, (up0 - ey * 2) / 2 - 3)
            pot.stem([(trunk_x(up0), up0 - 3), mid, (ex * 2, -ey * 2)], 1.6 + thick, 1.2, bark)
        for side, reach, drop in ((-1, 9.5, 0), (1, 10.5, 0), (-1, 5.0, -0.4), (1, 4.5, -0.4)):  # roots
            pot.stem(
                [(trunk_x(9) + side * 1.4, 9), (side * reach * 0.55, 3.0), (side * reach, 0.4 + drop)], 3.2, 0.9, bark
            )
        ups = [height * k / 8 for k in range(9)]
        base, top = shape.base_half * 1.75, shape.top_half * 1.7
        pot.c.limb(
            [pot.at(trunk_x(u), u) for u in ups], [base + (top - base) * (u / height) ** 0.6 for u in ups], bark, 0.4
        )
        if pot.fine:  # grooves winding up the bark, a knot, a few ridges in the light
            for off, start, end in ((-2.6, 2, 30), (0.4, 6, 44), (3.0, 1, 24), (-0.8, 34, height - 4)):
                line = [
                    (trunk_x(u) + off * (1 - 0.35 * u / height) + 0.5 * math.sin(u * 0.45 + off), u)
                    for u in np.linspace(start, end, 9)
                ]
                pot.stem(line, 0.5, 0.5, bark[:1], 0)
                pot.stem([(x + 1.0, u) for x, u in line[1:6]], 0.45, 0.45, bark[3:4], 0)
            knot = height * 0.42
            pot.dot(trunk_x(knot) + 0.6, knot, 1.9, bark[1:2], 0)
            pot.dot(trunk_x(knot) + 0.8, knot - 0.2, 1.1, bark[:1], 0)
        blobs = [(bx * 2, -by * 2, r * 2.02) for bx, by, r in shape.blobs]
        bloom = None
        if shape.blossom:
            bloom = (rgb("d8709c", "ffc4dc"), GOLD[3]) if world == "sky" else FLOWERS[world]
        pot.foliage(blobs, crown, 40 + variant, 2.5 if shape.sakura else 2.8, bloom)
        return pot.image()

    return draw


# --- grass and reeds -----------------------------------------------------------


def tuft(kind: str, ramp: Ramp, blades, seed: int, flowers=None, bulbs: bool = False) -> Callable[[float], Image.Image]:
    def draw(scale: float) -> Image.Image:
        pot = Pot(scale, kind)
        rng = random.Random(seed)
        spec = [(bx * 2.0, bh * 2.0, lean * 2.0, shade) for bx, bh, lean, _wide, shade in blades]
        if pot.fine:  # thin blades between
            for bx, bh, lean, _wide, _shade in blades:
                off = rng.choice((-1.7, 1.7))
                spec.append((bx * 2 + off, bh * rng.uniform(1.0, 1.5), lean * 2 + off * rng.uniform(0.4, 1.4), 0))
        spec.sort(key=lambda b: b[3])
        for bx, height, lean, shade in spec:
            swing = 0.7 if kind == "seagrass" else 0.0
            pts = []
            for i in range(8):
                t = i / 7
                wave = swing * 1.6 * math.sin(t * 4.0 + bx * 0.3) * t
                pts.append(
                    (bx * (0.62 + 0.38 * t) + lean * 1.25 * t**1.7 + wave, height * t * (1 - 0.04 * abs(lean) * t))
                )
            wide = 1.5 if kind in ("grass", "seagrass") else 1.2
            pot.stem(pts, wide, 0.45, ramp[: 4 + min(shade, 2)], 0.45, -0.2 + 0.1 * shade)
            tip = pts[-1]
            pot.stem(pts[3:], wide * 0.4, 0.4, ramp, 0, -0.02 + 0.13 * shade)
            if bulbs and shade == 2:
                pot.dot(tip[0], tip[1] + 0.8, 1.7, rgb("c05838", "ffb060", "fff0c0"), 0.4)
            if flowers and shade == 2:
                pot.flower(tip[0], tip[1] + 0.6, 2.7, *flowers)
        return pot.image()

    return draw


def kelp(world: str, spec, wave: int) -> Callable[[float], Image.Image]:
    def draw(scale: float) -> Image.Image:
        pot = Pot(scale, "kelp")
        ramp = WEED[world]
        main_h, comp_x, comp_h, _stride = spec
        phase = wave * math.tau / 3
        for base, height, late, far in ((comp_x * 2.0, comp_h * 2.0, 1.1, True), (0.0, main_h * 2.0, 0.0, False)):
            colors = ramp[:4] if far else ramp

            def along(t: float) -> Point:
                sway = math.sin(t * math.pi * 1.85 + phase + late) * (1.8 + 2.6 * t)
                return base + sway, height * t

            count = max(3, round(height / 5.0))
            for n in range(1, count + 1):  # blades, one side then the other
                t = n / (count + 0.6)
                x, up = along(t)
                side = 1 if n % 2 else -1
                length = (11.0 if not far else 8.0) * (1.1 - 0.45 * t)
                droop = 0.25 * math.sin(phase + n)
                pot.leaf(x, up, side * (0.8 - 0.3 * t + droop), length, 2.5, colors, 0.42 + 0.28 * t)
            pts = [along(i / 12) for i in range(13)]
            pot.stem(pts, 1.5, 0.7, colors, 0.4, -0.08)
            x, up = along(1.0)
            pot.leaf(x, up - 1, 0.2 * math.sin(phase + late), 6.0, 1.6, colors, 0.78)
            if world == "deep" and not far:
                for n in range(2, count + 1, 2):
                    x, up = along(n / (count + 0.6))
                    pot.dot(x - 1.4, up + 1.5, 0.9, rgb("dcfff4"), 0.2)
        return pot.image()

    return draw


# --- what hangs --------------------------------------------------------------------


def vine(world: str, variant: int) -> Callable[[float], Image.Image]:
    def draw(scale: float) -> Image.Image:
        pot = Pot(scale, "vine", hang=True)
        length, strands, tip = plants.VINE_SPECS[variant]
        ramp, rng = LEAF[world], random.Random(60 + variant)
        lines = [((3 if variant & 1 else -3) * 2.0, 0.62)] if strands == 2 else []
        for dx0, share in [*lines, (0.0, 1.0)]:
            n, seed = length * 2 * share, variant * 1.7 + dx0

            def along(t: float) -> Point:
                return dx0 * min(1.0, t * 3) + math.sin(t * 3.2 + seed) * 2.6 * t, n * t - 1.5

            pot.stem([along(i / 10) for i in range(11)], 1.1, 0.6, ramp[:3], 0.3, -0.1)
            count = max(3, round(n / 4.6))
            for k in range(count):
                t = (k + 0.7) / (count + 0.2)
                x, down = along(t)
                size = (5.6 if share == 1.0 else 4.8) * (1.12 - 0.4 * t) * rng.uniform(0.9, 1.1)
                for side in (-1, 1) if pot.fine and k % 3 != 1 else ((1 if k % 2 else -1),):
                    turn = side * rng.uniform(0.45, 0.85)
                    pot.leaf(x, down, turn, size, size * 0.42, ramp, 0.34 + 0.3 * t + (0.12 if side > 0 else 0.0))
            x, down = along(1.0)
            if share < 1.0 or tip == 0:
                pot.leaf(x, down - 0.5, 0.25, 4.6, 1.6, ramp, 0.74)
            elif tip == 1:
                pot.flower(x, down + 2.0, 2.9, *FLOWERS[world])
            else:
                pot.leaf(x, down - 1, -0.6, 3.6, 1.2, ramp, 0.5)
                pot.leaf(x, down - 1, 0.6, 3.6, 1.2, ramp, 0.6)
                petals, heart = FLOWERS[world]
                pot.c.limb(
                    [pot.at(x, down), pot.at(x, down + 3.4)], [1.5, 1.0], [petals[0], petals[1], heart], 0.3, 0.1
                )
        return pot.image()

    return draw


def ivy(world: str, variant: int) -> Callable[[float], Image.Image]:
    def draw(scale: float) -> Image.Image:
        """Ivy on the face of a wall to its left."""
        pot = Pot(scale, "ivy", hang=True)
        length, dense = plants.IVY_SPECS[variant]
        ramp, rng = LEAF[world], random.Random(90 + variant)
        n = length * 2.0

        def along(t: float) -> Point:
            return 2.6 + 1.9 * math.sin(t * n * 0.23 + variant), n * t - 1.0

        pot.stem([along(i / 14) for i in range(15)], 1.0, 0.6, ramp[:3], 0.3, -0.1)
        count = round(n / (3.0 if dense else 3.9))
        for k in range(count):
            t = (k + 0.4) / count
            x, down = along(t)
            x += rng.uniform(-1.8, 2.6)
            r = rng.uniform(2.3, 3.0) * (1.08 - 0.32 * t)
            tone = 0.3 + 0.34 * rng.random() + 0.08 * t
            if pot.fine:  # three lobes
                for turn, share in ((-1.25, 0.95), (1.25, 0.95), (0.0, 1.35)):
                    lean = rng.uniform(-0.15, 0.15)
                    pot.leaf(x, down, turn + lean, r * share, r * 0.5, ramp, tone + 0.06 * (turn > 0))
            else:
                pot.dot(x, down, r * 0.8, ramp, 0, tone - 0.5)
            if k > 1 and rng.random() < 0.1:
                pot.flower(x + 1.5, down + 1, 1.9, *FLOWERS[world])
        for x in (0.4, 3.4, 6.2):  # it spills out over the corner
            pot.leaf(x, -1.6, rng.uniform(-0.3, 0.9), 4.2, 1.7, ramp, 0.6 + 0.05 * x)
        return pot.image()

    return draw


# --- bushes ----------------------------------------------------------------------------


def bush(world: str, species: str, size: int, variant: int) -> Callable[[float], Image.Image]:
    def draw(scale: float) -> Image.Image:
        pot = Pot(scale, "bush")
        ramp, rng = LEAF[world], random.Random(20 + variant)
        bark = BARK.get(world, BARK["sky"])
        r = (7.0, 10.0, 13.0)[size]
        if species in ("leafy", "flower"):
            blobs = [
                (0.0, r, r),
                (-r * 0.95, r * 0.66, r * 0.7),
                (r * 0.95, r * 0.62, r * 0.74),
                (r * 0.25, r * 1.5, r * 0.6),
            ]
            if size:
                blobs.append((-r * 0.4, r * 1.4, r * 0.55))
            pot.foliage(blobs, ramp, 30 + variant, 2.4, FLOWERS[world] if species == "flower" else None, 0.07, 0.6)
        elif species == "fern":
            fronds = 6 + size * 2
            order = sorted(range(fronds), key=lambda f: -abs(f / (fronds - 1) - 0.5))
            for f in order:
                a = (f / (fronds - 1) - 0.5) * 2.3
                length = r * 2.7 * (1 - 0.24 * abs(a)) * rng.uniform(0.9, 1.05)
                pts = curve(0.8 * (f - fronds / 2) * 0.5, 0, a * 0.72, length, a * 0.95 + 0.12, 14)
                bias = 0.1 - 0.12 * abs(a)
                for i in range(2, 14):
                    t = i / 14
                    heading = math.atan2(pts[i + 1 - (i == 14)][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
                    long = r * 0.52 * (1 - 0.82 * t) + 0.9
                    for side in (-1, 1):
                        pot.leaf(*pts[i], heading + side * 1.05, long, 0.9, ramp, 0.38 + 0.3 * t + bias + 0.07 * side)
                pot.stem(pts, 0.7, 0.4, ramp, 0, 0.05 + bias)
        elif species == "moss":
            blobs = [(0.0, r * 0.25, r * 0.85), (-r * 0.95, r * 0.12, r * 0.6), (r * 0.95, r * 0.16, r * 0.64)]
            pot.foliage(blobs, ramp, 50 + variant, 1.9, floor=0.0)
            petals, heart = FLOWERS[world]
            for k in range(2 + size):  # glowing caps on pale stalks
                x = (k - (1 + size) / 2) * r * 0.62 + rng.uniform(-1, 1)
                up = r * (1.15 + 0.32 * (k % 2)) + rng.uniform(0, 2)
                pot.stem([(x * 0.85, r * 0.6), (x, up)], 0.9, 0.7, BONE[:4], 0.3)
                pot.c.limb(
                    [pot.at(x - 2.2, up), pot.at(x, up + 1.0), pot.at(x + 2.2, up)],
                    [0.9, 1.7, 0.9],
                    [*petals, heart],
                    0.4,
                )
        elif species == "dry":
            twigs = 5 + size * 2
            for f in range(twigs):
                a = (f / (twigs - 1) - 0.5) * 1.9
                pts = curve(a * 1.2, 0, a, r * 2.0 * (1 - 0.18 * abs(a)), a * 0.45 + rng.uniform(-0.25, 0.25))
                pot.stem(pts, 1.0, 0.5, bark, 0.3)
                for i in (3, 5):
                    side = rng.choice((-1, 1))
                    pot.stem(curve(*pts[i], a + side * 0.8, r * 0.5, side * 0.2, 3), 0.6, 0.4, bark, 0.2, 0.1)
                    pot.leaf(*pts[i], a - side * 0.9, 3.0, 0.9, ramp, 0.62)
                if rng.random() < 0.4:
                    pot.flower(*pts[-1], 1.9, *FLOWERS[world])
        elif species == "palm":
            lean = 0.34 if variant & 1 else -0.34
            trunk = curve(0, 0, lean * 0.3, r * 2.1, lean * 1.7, 10)
            pot.stem(trunk, 1.9, 1.3, BARK["desert"], 0.4)
            if pot.fine:
                for x, up in trunk[1:]:  # rings round the trunk
                    pot.stem([(x - 1.2, up), (x + 1.2, up - 0.3)], 0.4, 0.4, BARK["desert"][:1], 0)
            x, up = trunk[-1]
            for a in (-2.0, 2.05, -1.35, 1.4, -0.75, 0.8, 0.1) + ((-1.7, 1.75) if size else ()):
                pts = curve(x, up, a * 0.62, r * 1.7, (1.5 if a > 0 else -1.5) * (0.5 + 0.35 * abs(a)), 10)
                for i in range(2, 11):
                    heading = math.atan2(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
                    for side in (-1, 1):
                        long = r * 0.42 * math.sin(math.pi * (0.2 + 0.78 * i / 10)) + 1
                        pot.leaf(
                            *pts[i], heading + side * 0.8, long, 0.8, ramp, 0.62 - 0.12 * abs(a) + 0.1 * (side > 0)
                        )
                pot.stem(pts, 0.8, 0.4, ramp, 0, 0.16)
            for dx in (-1.6, 1.4):
                pot.dot(x + dx, up - 1.6, 1.9, BARK["sky"], 0.4)
        else:  # bulbs on stalks, glowing
            stalks = 3 + size
            petals, heart = FLOWERS[world]
            for f in range(stalks):
                a = (f / max(1, stalks - 1) - 0.5) * 1.35
                length = r * (1.6 + 0.5 * ((f * 7 + variant) % 3) / 2)
                pts = curve(a * 1.5, 0, a * 0.7, length, a * 0.8)
                pot.stem(pts, 1.4, 0.8, ramp, 0.4)
                pot.leaf(*pts[2], a + (0.9 if f % 2 else -0.9), r * 0.6, 1.4, ramp, 0.5)
                x, up = pts[-1]
                pot.c.limb([pot.at(x, up), pot.at(x + 0.2, up + 1.6)], [2.4, 2.1], [ramp[2], *petals, heart], 0.5, 0.1)
                for side in (-1, 1):
                    pot.leaf(x, up - 2.2, side * 0.75, 3.6, 1.1, ramp, 0.55)
            for k in range(3):
                pot.leaf((k - 1) * r * 0.5, 0, (k - 1) * 1.0, r * 0.7, 1.6, ramp, 0.4)
        return pot.image()

    return draw


# --- the sea floor ----------------------------------------------------------------------------


def sea(world: str, species: str, size: int, variant: int) -> Callable[[float], Image.Image]:
    def draw(scale: float) -> Image.Image:
        pot = Pot(scale, "sea")
        ramp, rng = SEA[world][species], random.Random(120 + variant)
        r = (6.0, 9.0, 12.0)[size]
        if species == "fan":

            def branch(x: float, up: float, a: float, n: float, depth: int) -> None:
                pts = curve(x, up, a, n, rng.uniform(-0.2, 0.2), 4)
                pot.stem(pts, 0.7 + 0.42 * depth, 0.6 + 0.3 * depth, ramp[: 6 - depth], 0.4, 0.06 * (3 - depth))
                x, up = pts[-1]
                if depth == 0:
                    pot.dot(x, up, 1.2, ramp[3:], 0.3)
                    return
                spread = 0.46 + 0.08 * depth
                for turn, share, less in ((-spread, 0.74, 1), (spread, 0.74, 1), (0.08, 0.7, 2 if depth > 1 else 1)):
                    branch(x, up, a + turn + rng.uniform(-0.1, 0.1), n * share, depth - less)

            branch(0.0, 0.0, 0.0, r * 0.78, 3)
            pot.stem([(-2.6, 0.4), (2.6, 0.4)], 1.3, 1.3, ramp[:3], 0.4)
        elif species == "anemone":
            width, height = 2.6 + size * 0.9, 3.4 + size * 1.6
            pot.stem([(0, 0.6), (0, height)], width * 1.1, width, ramp[:4], 0.4)
            n = 7 + 3 * size
            for k in sorted(range(n), key=lambda k: -abs(k / (n - 1) - 0.5)):
                a = (k / (n - 1) - 0.5) * 2.3
                bend = 0.8 * math.sin(k * 1.7) + a * 0.35
                pts = curve((k - (n - 1) / 2) * 0.55, height, a * 0.8, r * (1.05 + 0.3 * (1 - abs(a) / 1.15)), bend)
                pot.stem(pts, 1.25, 0.8, ramp, 0.4, 0.04)
                pot.dot(*pts[-1], 1.35, ramp[3:], 0.35, 0.1)
        elif species == "tubes":
            tubes = 3 + size
            heights = [r * (1.1 + 0.75 * (((k * 5 + variant) % 4) / 3)) for k in range(tubes)]
            for k in sorted(range(tubes), key=lambda k: -heights[k]):
                lean = (k - (tubes - 1) / 2) * 0.16
                x = (k - (tubes - 1) / 2) * 3.9
                pts = curve(x * 0.8, 0, lean, heights[k], lean * 0.6, 5)
                pot.stem(pts, 1.7, 2.3, ramp[:5], 0.5)
                if pot.fine:
                    for j in (1, 2, 3, 4):
                        pot.stem(
                            [(pts[j][0] - 1.4, pts[j][1]), (pts[j][0] + 0.4, pts[j][1] - 0.4)], 0.4, 0.4, ramp[1:2], 0
                        )
                x, up = pts[-1]
                pot.stem([(x - 1.5, up + 0.6), (x + 1.5, up + 0.6)], 1.3, 1.3, ramp[4:], 0.3)
                pot.stem([(x - 0.9, up + 0.7), (x + 0.9, up + 0.7)], 0.6, 0.6, ramp[:1], 0)
        else:  # lettuce: ruffled leaves
            leaves = 4 + size
            for k in sorted(range(leaves), key=lambda k: -abs(k / (leaves - 1) - 0.5)):
                a = (k / (leaves - 1) - 0.5) * 1.7
                pts = curve(a * 1.4, 0, a * 0.8, r * (1.5 + 0.35 * ((k + variant) % 3) / 2), a * 0.5, 9)
                for i, (x, up) in enumerate(pts):
                    t = i / 9
                    wide = r * 0.36 * math.sin(math.pi * (0.12 + 0.76 * t))
                    ruffle = 1 + 0.32 * math.sin(i * 2.4 + k)
                    pot.c.limb(
                        [pot.at(x - wide * ruffle, up + 0.5), pot.at(x + wide * (2 - ruffle), up)],
                        [1.25, 1.25],
                        ramp[: 4 + (i > 5)],
                        0.12,
                        0.02 + 0.2 * t - 0.1 * (i % 2),
                    )
                pot.stem(pts, 0.7, 0.4, ramp, 0, 0.2)
        return pot.image()

    return draw


# --- crystals and lanterns -----------------------------------------------------------------------


def crystal(rock: str, kind: str, variant: int, flash: int) -> Callable[[float], Image.Image]:
    def draw(scale: float) -> Image.Image:
        pot = Pot(scale, "crystal")
        rng = random.Random(4231 + variant)
        glow = (0.0, 0.3, 0.55)[flash]
        gem = [
            tuple(round(v + (255 - v) * glow * (0.5 if i == 0 else 1.0)) for v in c) for i, c in enumerate(GEM[kind])
        ]
        count = 4 + variant
        shards = []
        for k in range(count):
            t = k / (count - 1) - 0.5
            height = max(12.0, 39 - abs(t) * 38 + rng.uniform(-5, 4))
            shards.append(
                (t * 44 + rng.uniform(-2, 2), height, rng.uniform(3.4, 5.0), t * 0.62 + rng.uniform(-0.08, 0.08))
            )
        for x, height, half, lean in sorted(shards, key=lambda s: -s[1]):
            up, side = (math.sin(lean), math.cos(lean)), (math.cos(lean), -math.sin(lean))

            def p(across: float, along: float) -> Point:
                return pot.at(x + up[0] * along + side[0] * across, 1.5 + up[1] * along + side[1] * across)

            neck, ridge = height - half * 1.9, half * 0.18
            foot = half * 0.72
            tip = p(ridge * 0.6, height)
            pot.c.shape(
                [
                    p(-foot - 0.8, 0),
                    p(-half - 0.8, neck),
                    p(ridge * 0.6, height + 1.4),
                    p(half + 0.8, neck),
                    p(foot + 0.8, 0),
                ],
                gem[:1],
                0,
            )
            slope = (0.0, -0.32 / height)  # clearer toward the tip
            pot.c.shape([p(-foot, 0), p(-half, neck), p(-ridge, neck - 1), p(-ridge * 0.4, 0)], gem, 0.5, slope)
            pot.c.shape([p(-half, neck), tip, p(-ridge, neck - 1)], gem, 0.74)
            pot.c.shape([p(-ridge * 0.4, 0), p(-ridge, neck - 1), p(half, neck), p(foot, 0)], gem, 0.27, slope)
            pot.c.shape([p(-ridge, neck - 1), tip, p(half, neck)], gem, 0.46)
            pot.c.limb([p(-half * 0.62, height * 0.2), p(-half * 0.62, neck * 0.92)], [0.45, 0.55], gem[4:5], 0)
            if pot.fine:
                pot.c.limb([p(half * 0.45, height * 0.3), p(half * 0.45, height * 0.5)], [0.4, 0.4], gem[3:4], 0)
        for k in range(9):  # the rock they grow from
            x = (k - 4) * 7.2 + rng.uniform(-1.5, 1.5)
            size = rng.uniform(2.3, 3.8) * (1.15 - 0.11 * abs(k - 4))
            pot.stem(
                [(x - size * 0.6, 0.4 + size * 0.2), (x + size * 0.6, 0.4 + size * 0.2)],
                size,
                size * 0.85,
                ROCK[rock],
                0.5,
            )
        return pot.image()

    return draw


def lantern(world: str, style: int, flicker: int, flare: int) -> Callable[[float], Image.Image]:
    def draw(scale: float) -> Image.Image:
        pot = Pot(scale, "lantern")
        stone, moss = MASONRY[world], MOSS[world]
        flame = rgb("e8742c", "ffb648", "ffe088", "fff8d8")

        def block(x0: float, x1: float, up0: float, up1: float, tone=0.6, ramp=stone, contact=0.35) -> None:
            pot.c.shape(
                [pot.at(x0, up1), pot.at(x1, up1), pot.at(x1, up0), pot.at(x0, up0)], ramp, tone, (0.02, -0.05), contact
            )

        if style == 0:  # a stone toro: base, post, fire chamber, wide upturned roof, onion finial
            block(-7, 7, -1, 2, 0.45)
            block(-5.5, 5.5, 2, 4.2, 0.62)
            block(-2.8, 2.8, 4, 15, 0.5)
            block(-4, 4, 8.6, 11, 0.62)
            block(-6.5, 6.5, 15, 18, 0.66)
            block(-5, 5, 18, 25, 0.42)
            light = 0.5 + 0.2 * flicker + 0.25 * flare
            pot.c.shape([pot.at(-3.2, 24), pot.at(3.2, 24), pot.at(3.2, 19), pot.at(-3.2, 19)], flame, light, (0, 0.07))
            block(-0.5, 0.5, 19, 24, 0.2, contact=0)
            block(-5.6, 5.6, 24.4, 26.2, 0.68)
            roof = [
                (-12.6, 27.6),
                (-10.5, 26),
                (10.5, 26),
                (12.6, 27.6),
                (11.6, 29.6),
                (6.0, 30.6),
                (3.0, 33),
                (-3.0, 33),
                (-6.0, 30.6),
                (-11.6, 29.6),
            ]
            pot.c.shape([pot.at(*p) for p in roof], stone, 0.66, (0.012, -0.075), 0.4)
            block(-2.4, 2.4, 32.4, 34, 0.5)
            pot.c.limb([pot.at(0, 35), pot.at(0, 37)], [1.9, 0.6], stone, 0.3)
            for x, up in ((-4.5, 3.6), (5.0, 1.4), (-8.0, 30.0), (3.6, 32.0)):
                pot.stem([(x - 1.2, up), (x + 1.2, up)], 0.9, 0.7, moss, 0)
        else:  # a red paper chochin hanging from the arm of a wooden post
            wood = BARK["sky"]
            pot.stem([(-9, 0.6), (-2.5, 0.6)], 1.7, 1.7, stone, 0.3)
            pot.stem([(-5.6, 1), (-5.6, 36)], 1.7, 1.5, wood, 0.4)
            pot.stem([(-8.4, 33.8), (11, 33.8)], 1.1, 1.0, wood, 0.4)
            pot.stem([(-5.2, 28.5), (-1.2, 33)], 0.7, 0.7, wood, 0.3)
            x = plants.CHOCHIN_LIGHT_DX * 2 + 0.0
            pot.stem([(x, 30), (x, 33)], 0.5, 0.5, wood[:2], 0)
            pot.stem([(x, 19.4), (x, 26.6)], 5.9, 5.9, RED[:4], 0.4, -0.08)
            heat = 0.62 + 0.1 * flicker + 0.14 * flare
            pot.c.limb([pot.at(x, 20.6), pot.at(x, 25.4)], [3.9, 3.9], RED[2:], 0, heat - 0.5)
            if pot.fine:
                for up in (16.4, 19.0, 21.6, 24.2, 26.8, 29.2):  # the frame's ribs
                    wide = 5.4 * math.sqrt(max(0.1, 1 - ((up - 23) / 9.6) ** 2))
                    pot.stem([(x - wide, up), (x, up - 0.7), (x + wide, up)], 0.4, 0.4, RED[1:2], 0)
                pot.stem([(x - 1.6, 24.4), (x + 1.4, 24.8)], 0.7, 0.5, RED[:1], 0)  # a brushed mark
                pot.stem([(x, 26.4), (x - 0.4, 21.0)], 0.7, 0.5, RED[:1], 0)
            for up in (14.6, 31.0):
                pot.stem([(x - 2.4, up), (x + 2.4, up)], 1.0, 1.0, rgb("1c1420", "3c2c38"), 0.2)
            pot.stem([(x, 13.6), (x, 10.4)], 0.8, 0.8, GOLD, 0)
        return pot.image()

    return draw


# --- the sheets --------------------------------------------------------------------------------------


def sheets() -> dict[str, tuple[str, list[Callable[[float], Image.Image]]]]:
    """Every sheet by file name: the kind of its cells, and what draws each."""
    from scripts import foliage

    out: dict[str, tuple[str, list]] = {}
    for world, count in (("sky", 4), ("desert", 3), ("mars", 3)):
        out[f"tree-{world}"] = ("tree", [tree(world, v) for v in range(count)])
    for world, ramp in GRASS.items():
        blooms = {5: FLOWERS.get(world, FLOWERS["cave"])}
        out[f"grass-{world}"] = (
            "grass",
            [tuft("grass", ramp, b, v, blooms.get(v)) for v, b in enumerate(foliage._GRASS_VARIANTS)],
        )
    for world in ("sky", "cave"):
        out[f"stone-{world}"] = (
            "stone",
            [tuft("stone", LEAF[world], b, v) for v, b in enumerate(foliage._STONE_VARIANTS)],
        )
    out["sand"] = ("sand", [tuft("sand", STRAW, b, v) for v, b in enumerate(foliage._SAND_VARIANTS)])
    out["mars"] = ("mars", [tuft("mars", EMBERWORT, b, v, bulbs=True) for v, b in enumerate(foliage._MARS_VARIANTS)])
    for world, ramp in WEED.items():
        out[f"seagrass-{world}"] = (
            "seagrass",
            [tuft("seagrass", ramp, b, v) for v, b in enumerate(foliage._SEAGRASS_VARIANTS)],
        )
        out[f"kelp-{world}"] = ("kelp", [kelp(world, s, w) for s in foliage._KELP_VARIANTS for w in range(3)])
        kinds = plants.SEA_SPECIES
        out[f"sea-{world}"] = (
            "sea",
            [sea(world, kinds[v % len(kinds)], v // len(kinds), v) for v in range(len(kinds) * plants.SEA_SIZES)],
        )
    for world, species in plants.BUSHES.items():
        out[f"vine-{world}"] = ("vine", [vine(world, v) for v in range(len(plants.VINE_SPECS))])
        out[f"ivy-{world}"] = ("ivy", [ivy(world, v) for v in range(len(plants.IVY_SPECS))])
        n = len(species)
        out[f"bush-{world}"] = ("bush", [bush(world, species[v % n], v // n, v) for v in range(n * plants.BUSH_SIZES)])
    for rock, kind in (("mars", "cyan"), ("deep", "teal"), ("cave", "cyan"), ("cave", "amethyst")):
        out[f"crystal-{rock}-{kind}"] = ("crystal", [crystal(rock, kind, v, f) for v in range(3) for f in range(3)])
    for world in MASONRY:
        out[f"lantern-{world}"] = (
            "lantern",
            [lantern(world, s, fk, fl) for s in range(2) for fk in range(2) for fl in range(2)],
        )
    return out


def strip(draws: list[Callable[[float], Image.Image]], scale: float) -> Image.Image:
    cells = [draw(scale) for draw in draws]
    w, h = cells[0].size
    out = Image.new("RGBA", (w * len(cells), h))
    for i, cell in enumerate(cells):
        out.paste(cell, (i * w, 0))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--only", default="", help="only sheets whose name starts so")
    ap.add_argument("--preview", default=None, help="write a montage here instead")
    ap.add_argument("--low", action="store_true", help="preview at one pixel per game pixel")
    args = ap.parse_args()
    picked = {k: draws for k, (_kind, draws) in sheets().items() if k.startswith(args.only)}
    if args.preview:
        scale = 0.5 if args.low else 1.0
        sheet({k: [d(scale) for d in draws] for k, draws in picked.items()}, 4 if args.low else 2).save(args.preview)
        return
    for name, draws in picked.items():
        for root, scale in ((HIGH, 1.0), (LOW, 0.5)):
            write(strip(draws, scale), root, f"plants/{name}.png")


if __name__ == "__main__":
    main()
