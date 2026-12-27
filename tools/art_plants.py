"""What tools/gen_plants.py and tools/art_jungle.py grow their plants with: a pot (one
cell of a sheet) and the strokes a plant is made of, at two pixel densities."""

from __future__ import annotations

from contextlib import contextmanager
import math
import os
import random
import sys
from typing import Iterable, Iterator

from gen_figures import Canvas
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scripts import plants  # noqa: E402

Point = tuple[float, float]
Ramp = list[tuple[int, int, int]]


class Pot:
    """A cell to grow a plant in. Points are HD pixels from its anchor: right, and up
    (or down, for what hangs)."""

    def __init__(self, scale: float, kind: str, hang: bool = False) -> None:
        cell = plants.CELLS[kind]
        self.c = Canvas(scale, cell.w * 2, cell.h * 2)
        self.scale, self.hang = scale, hang
        self.ax, self.ay = cell.ax * 2 + 0.5, cell.ay * 2 + (0.0 if hang else 1.5)
        self.fine = scale == 1

    @contextmanager
    def near(self, points: Iterable[Point], margin: float) -> Iterator[None]:
        """Paint only within `margin` of `points` (of the picture): the same strokes, much faster."""
        c, k = self.c, self.scale
        xs, ys = zip(*points)
        x0, x1 = max(0, int((min(xs) - margin) * k)), min(c.w, int((max(xs) + margin) * k) + 2)
        y0, y1 = max(0, int((min(ys) - margin) * k)), min(c.h, int((max(ys) + margin) * k) + 2)
        if x0 >= x1 or y0 >= y1:
            x0, x1, y0, y1 = 0, 1, 0, 1
        whole = (c.x, c.y, c.rgb, c.on, c.w, c.h)
        c.x, c.y, c.rgb, c.on = (a[y0:y1, x0:x1] for a in whole[:4])
        c.w, c.h = x1 - x0, y1 - y0
        try:
            yield
        finally:
            c.x, c.y, c.rgb, c.on, c.w, c.h = whole

    def at(self, x: float, up: float) -> Point:
        return self.ax + x, self.ay + up if self.hang else self.ay - up

    def stem(self, points: Iterable[Point], r0: float, r1: float, ramp: Ramp, contact=0.35, bias=0.0) -> None:
        """A tapering stalk or blade."""
        pts = [self.at(*p) for p in points]
        n = len(pts) - 1
        thin = 0.45 if self.fine else 1.02  # at one pixel per game pixel a stalk must not break
        with self.near(pts, max(r0, r1, thin) + 3):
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
        with self.near((a, b, left, right), max(1.1, width) + 3):
            if not self.fine:
                self.c.limb([a, m, t], [1.0, max(1.1, width), 1.0], ramp, 0, tone - 0.5)
                return
            up_first = left[1] < right[1] or (left[1] == right[1])
            for half, lit in ((left, up_first), (right, not up_first)):
                self.c.shape([a, half, b], ramp, tone + (0.13 if lit else -0.1), (0, 0), 0.3 if half is left else 0)
            self.c.limb([a, m, t], [0.5, 0.5, 0.4], ramp, 0, tone - 0.5 + (0.12 if tone < 0.7 else 0.0))

    def dot(self, x: float, up: float, r: float, ramp: Ramp, contact=0.3, bias=0.0) -> None:
        p = self.at(x, up)
        with self.near([p], max(r, 1.0) + 3):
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
