"""A canvas that draws one picture at two pixel densities.

Shapes are given in game pixels and painted in ramps of five tones (dark to
light), as in the art drawn at 2x (scripts/hd.py). The same drawing makes

- `data/images/<path>` at one pixel per game pixel, for HD graphics off and the
  software renderer, and
- `data/images_hd/<path>` at two, the twin HD graphics shows.

`Canvas.fine` is True at two pixels: detail that one pixel cannot hold goes
behind it. The light comes from above and in front (`LIGHT`). Everything is
computed from the coordinates, without a random generator, so a run always
gives the same files.
"""

from __future__ import annotations

import math
import os
from typing import Callable, Sequence

import numpy as np
from PIL import Image

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOW = os.path.join(REPO, "data", "images")
HIGH = os.path.join(REPO, "data", "images_hd")
LIGHT = (0.42, -0.91)
NIGHT = (16, 12, 34)  # what shadows between two parts turn to

Point = tuple
Ramp = Sequence[tuple]


def rgb(*hexes: str) -> list[tuple[int, int, int]]:
    return [(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)) for h in hexes]


def mix(ramp: Ramp, color: tuple, k: float) -> list:
    """`ramp` moved toward `color` by `k`: haze, or a tint."""
    return [tuple(round(a + (b - a) * k) for a, b in zip(c, color)) for c in ramp]


def noise(x: np.ndarray, y: np.ndarray, seed: int) -> np.ndarray:
    """A number from 0 to 1 for every whole (x, y), without a pattern."""
    xi, yi = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    h = (xi * 83492791) ^ (yi * 2654435761) ^ (seed * 97531)
    h = (h & 0xFFFFFFFF) * 2246822519 & 0xFFFFFFFF
    return ((h >> 11) & 0xFFFF) / 65535.0


class Canvas:
    def __init__(self, w: int, h: int, scale: float = 1) -> None:
        self.w, self.h, self.scale = w, h, scale
        self.fine = scale > 1
        rows, columns = round(h * scale), round(w * scale)
        self.rgb = np.zeros((rows, columns, 3), np.uint8)
        self.alpha = np.zeros((rows, columns), np.uint8)
        ys, xs = np.mgrid[0:rows, 0:columns]
        self.x, self.y = (xs + 0.5) / scale, (ys + 0.5) / scale

    # --- masks ---------------------------------------------------------------
    def box(self, x: float, y: float, w: float, h: float) -> np.ndarray:
        return (self.x >= x) & (self.x < x + w) & (self.y >= y) & (self.y < y + h)

    def disc(self, cx: float, cy: float, rx: float, ry: float | None = None) -> np.ndarray:
        return ((self.x - cx) / rx) ** 2 + ((self.y - cy) / (ry or rx)) ** 2 <= 1.0

    def poly(self, corners: Sequence[Point]) -> np.ndarray:
        inside = np.zeros(self.x.shape, bool)
        for (ax, ay), (bx, by) in zip(corners, [*corners[1:], corners[0]]):
            if ay != by:
                cross = (ay > self.y) != (by > self.y)
                inside ^= cross & (self.x < (bx - ax) * (self.y - ay) / (by - ay) + ax)
        return inside

    def edge(self, mask: np.ndarray, dx: int, dy: int, px: int = 1) -> np.ndarray:
        """The `px` pixels (of this picture) of `mask` that face (dx, dy)."""
        moved = np.ones_like(mask)
        for k in range(1, px + 1):
            shifted = np.zeros_like(mask)
            h, w = mask.shape
            ox, oy = dx * k, dy * k
            shifted[max(0, -oy) : h - max(0, oy), max(0, -ox) : w - max(0, ox)] = mask[
                max(0, oy) : h + min(0, oy), max(0, ox) : w + min(0, ox)
            ]
            moved &= shifted
        return mask & ~moved

    # --- painting ------------------------------------------------------------
    def put(self, mask: np.ndarray, ramp: Ramp, tone=0.5, contact: float = 0.0, alpha: int = 255) -> np.ndarray:
        """Paint `mask` with `ramp` by `tone` (0..1, a number or one for each
        pixel); `contact` darkens what lies right around it."""
        if contact:
            ring = np.zeros_like(mask)
            ring[1:] |= mask[:-1]
            ring[:-1] |= mask[1:]
            ring[:, 1:] |= mask[:, :-1]
            ring[:, :-1] |= mask[:, 1:]
            ring &= ~mask & (self.alpha > 0)
            self.rgb[ring] = (self.rgb[ring] * (1 - contact) + np.array(NIGHT) * contact).astype(np.uint8)
        tones = np.broadcast_to(np.asarray(tone, float), mask.shape)
        steps = np.clip((tones * len(ramp)).astype(int), 0, len(ramp) - 1)
        self.rgb[mask] = np.array(ramp, np.uint8)[steps[mask]]
        self.alpha[mask] = alpha
        return mask

    def flat(self, mask: np.ndarray, color: tuple, alpha: int = 255) -> None:
        self.put(mask, [color], alpha=alpha)

    def blend(self, mask: np.ndarray, color: tuple, k) -> None:
        """Move what is painted under `mask` toward `color` by `k` (0..1)."""
        mask = mask & (self.alpha > 0)
        kk = np.broadcast_to(np.asarray(k, float), mask.shape)[mask][:, None]
        self.rgb[mask] = np.clip(self.rgb[mask] * (1 - kk) + np.array(color) * kk, 1, 255).astype(np.uint8)

    def limb(
        self, points: Sequence[Point], radii: Sequence[float], ramp: Ramp, contact: float = 0.5, bias: float = 0.0
    ) -> np.ndarray:
        """A rounded stroke through `points` with a radius at each, lit like a cylinder."""
        best = np.full(self.x.shape, 9.0)
        tone = np.zeros(self.x.shape)
        for (ax, ay), (bx, by), ra, rb in zip(points, points[1:], radii, radii[1:]):
            vx, vy = bx - ax, by - ay
            t = np.clip(((self.x - ax) * vx + (self.y - ay) * vy) / (vx * vx + vy * vy + 1e-9), 0, 1)
            r = np.maximum(ra + (rb - ra) * t, 0.15)
            dx, dy = self.x - (ax + vx * t), self.y - (ay + vy * t)
            d = np.hypot(dx, dy) / r
            near = d < best
            lit = 0.5 + 0.44 * (dx * LIGHT[0] + dy * LIGHT[1]) / r
            best = np.where(near, d, best)
            tone = np.where(near, lit, tone)
        return self.put(best <= 1.0, ramp, tone + bias, contact)

    def ball(self, cx: float, cy: float, rx: float, ry: float, ramp: Ramp, contact: float = 0.5, bias: float = 0.0):
        lit = 0.5 + 0.46 * ((self.x - cx) / rx * LIGHT[0] + (self.y - cy) / ry * LIGHT[1])
        return self.put(self.disc(cx, cy, rx, ry), ramp, lit + bias, contact)

    def post(self, x: float, y: float, w: float, h: float, ramp: Ramp, bias: float = 0.0, contact: float = 0.0):
        """An upright round timber."""
        u = (self.x - x) / w
        tone = 0.12 + 1.0 * np.sin(np.clip(u, 0, 1) * math.pi) ** 0.8 * (0.52 + 0.4 * u) + bias
        return self.put(self.box(x, y, w, h), ramp, tone, contact)

    def beam(self, x: float, y: float, w: float, h: float, ramp: Ramp, bias: float = 0.0, contact: float = 0.0):
        """A lying timber, lit on its upper edge."""
        return self.put(self.box(x, y, w, h), ramp, 0.95 - 0.8 * (self.y - y) / h + bias, contact)

    def grain(self, mask: np.ndarray, along: str = "y", k: float = 0.14, seed: int = 1, length: float = 9) -> None:
        """Wood grain: thin streaks a little darker than what is there."""
        across, run = (self.x, self.y) if along == "y" else (self.y, self.x)
        step = np.floor(across * self.scale)
        n = noise(step, (run + noise(step, step * 0, seed) * length) / length, seed + 7)
        self.blend(mask & (n > 0.66), NIGHT, k)

    # --- the picture ---------------------------------------------------------
    def rim(self, color: tuple, k: float = 1.0) -> None:
        """Darken the outermost pixels of the picture toward `color`."""
        on = self.alpha > 0
        edge = self.edge(on, 1, 0) | self.edge(on, -1, 0) | self.edge(on, 0, 1) | self.edge(on, 0, -1)
        self.blend(edge, color, k)

    def image(self) -> Image.Image:
        out = np.dstack([self.rgb, self.alpha])
        solid = self.alpha > 0
        out[solid & (out[..., :3].sum(axis=2) == 0)] = (1, 1, 1, 255)  # pure black is the color key
        out[~solid] = 0
        return Image.fromarray(out, "RGBA")


def save(path: str, w: int, h: int, draw: Callable[[Canvas], None]) -> None:
    """Draw data/images/`path` and its HD twin."""
    for root, scale in ((LOW, 1), (HIGH, 2)):
        cv = Canvas(w, h, scale)
        draw(cv)
        full = os.path.join(root, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        cv.image().save(full, optimize=True)
