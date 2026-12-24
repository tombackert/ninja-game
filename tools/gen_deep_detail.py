#!/usr/bin/env python3
"""Pixel art generator for the deep detail of big blocks of ground.

Tilemap.render draws these into the inside of the ground on its own
(scripts/deep_detail.py), so no map places them:

- `<tileset>-strata.png`: a seamless RGBA texture, STRATA_W x STRATA_H
  tiles, of the ground's geology: layers of slightly lighter and darker
  sediment with soft streaks inside them, broad patches of tone, bedding
  seams, pebble beds and a few specks of the world's own (cross-bedding in
  the sandstone, quartz in cave rock, basalt grit on Mars, shell grit in the
  reef, rootlets in the soil). It is a tint over the tile, a few alpha steps
  strong, so the tile's own texture stays. It repeats in both directions:
  every wave in it has a whole number of periods across the texture.
- `<tileset>.png`: the tileset's features (deep_detail.CATALOG) side by
  side, each at the left of a slot as wide as it is and CATALOG_H tiles
  high, one row per variant: faceted boulder clusters, root systems, fossil
  skeletons, ammonites, crystal veins, geodes, coral heads, sunken walls and
  dark niches.

How the features are painted: each is a height field (rocks, shells, coral,
masonry, the hollow of a niche) or a set of tubes (roots, bones, branches,
veins); its normals are lit from the top left and the light is quantized
onto a ramp of the material, hue-shifted (shadows cooler, lights warmer),
with a light ordered dither between steps. Rims get a selective outline,
dark on the lower right only, and every feature casts a stepped contact
shadow onto the ground (ambient occlusion), so it sits in the ground instead
of on top of it. Fossils fade into the rock at one end. Features keep a 2 px
margin to their footprint. A seeded RNG makes a re-run reproduce the same
files.

Usage:
    python tools/gen_deep_detail.py [--preview /path/to/montage.png]
"""

from __future__ import annotations

import argparse
import math
import os
import random
import sys

import numpy as np
from PIL import Image

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from scripts.deep_detail import CATALOG, CATALOG_H, STRATA_H, STRATA_W, VARIANTS, T, atlas_size, slot_x  # noqa: E402
from scripts.ground import KINDS  # noqa: E402
from tools.gen_tile_detail import PALETTES  # noqa: E402

OUT_DIR = os.path.join(REPO, "data", "images", "deep")
MARGIN = 2
LIGHT = np.array([-0.52, -0.66, 0.54])
LIGHT = LIGHT / np.linalg.norm(LIGHT)
BAYER = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) + 0.5) / 16 - 0.5
COOL = np.array([52, 46, 104], float)
WARM = np.array([255, 238, 190], float)


# --- color -----------------------------------------------------------------------


def ramp(base, n: int = 7, lo: float = 0.38, hi: float = 1.42, cool: float = 0.28, warm: float = 0.22) -> np.ndarray:
    """`n` tones of `base`, dark -> light, hue-shifted: darks toward a cool
    violet, lights toward a warm cream (how pixel artists build ramps)."""
    base = np.array(base, float)
    out = []
    for i in range(n):
        t = i / (n - 1)
        k = lo + (hi - lo) * t
        c = base * k
        if t < 0.5:
            c = c + (COOL * k - c) * cool * (0.5 - t) * 2
        else:
            c = c + (WARM - c) * warm * (t - 0.5) * 2
        out.append(np.clip(c, 1, 255))
    return np.array(out)


def quantize(v: np.ndarray, pal: np.ndarray, dither: float = 0.4) -> np.ndarray:
    """Light values (0..1) onto the ramp `pal`, with a light ordered dither."""
    h, w = v.shape
    b = np.tile(BAYER, (h // 4 + 1, w // 4 + 1))[:h, :w]
    idx = np.clip(np.floor(v * (len(pal) - 1) + 0.5 + b * dither), 0, len(pal) - 1).astype(int)
    return pal[idx]


# --- canvas ------------------------------------------------------------------------


class Canvas:
    """RGBA float layers composited back to front. `ground` is the tileset's
    inside, `embed` the share every drawn color is mixed toward it (a fossil
    reads as part of the rock rather than as a thing lying on it)."""

    def __init__(self, w: int, h: int, ground=(0, 0, 0), embed: float = 0.0) -> None:
        self.w, self.h = w, h
        self.rgb = np.zeros((h, w, 3))
        self.a = np.zeros((h, w))
        self.ground = np.array(ground, float)
        self.embed = embed
        self.variant = 0  # which drawing of the feature (build_atlas): some vary their shape by it
        self.shadow = 1.0  # scales every contact shadow (SETTLE: big features cast a soft one)
        self.post = []  # drawn after settling, at full strength (a crystal's sparkle)
        yy, xx = np.mgrid[0:h, 0:w]
        self.X = xx + 0.5
        self.Y = yy + 0.5
        self.inner = np.zeros((h, w), bool)
        self.inner[MARGIN : h - MARGIN, MARGIN : w - MARGIN] = True

    def over(self, rgb: np.ndarray, alpha, embed: bool = True) -> None:
        alpha = np.where(self.inner, np.clip(alpha, 0, 1), 0)
        rgb = np.broadcast_to(np.asarray(rgb, float), self.rgb.shape)
        if embed and self.embed:
            rgb = rgb + (self.ground - rgb) * self.embed
        out_a = alpha + self.a * (1 - alpha)
        safe = np.where(out_a > 0, out_a, 1)[..., None]
        self.rgb = (rgb * alpha[..., None] + self.rgb * (self.a * (1 - alpha))[..., None]) / safe
        self.a = out_a

    def image(self) -> Image.Image:
        a = np.round(self.a * 255).astype(np.uint8)
        rgb = np.clip(np.round(self.rgb), 0, 255).astype(np.uint8)
        rgb[a == 0] = 0
        return Image.fromarray(np.dstack([rgb, a]), "RGBA")


def dilate(m: np.ndarray) -> np.ndarray:
    out = m.copy()
    out[1:] |= m[:-1]
    out[:-1] |= m[1:]
    out[:, 1:] |= m[:, :-1]
    out[:, :-1] |= m[:, 1:]
    return out


def shift(m: np.ndarray, dx: int, dy: int) -> np.ndarray:
    """`m` moved by (dx, dy), filled with zeros/False."""
    out = np.zeros_like(m)
    h, w = m.shape
    out[max(0, dy) : h + min(0, dy), max(0, dx) : w + min(0, dx)] = m[
        max(0, -dy) : h - max(0, dy), max(0, -dx) : w - max(0, dx)
    ]
    return out


def contact_shadow(c: Canvas, mask: np.ndarray, steps=(0.46, 0.28, 0.13), dx: int = 1, dy: int = 1) -> None:
    """Stepped ambient occlusion around `mask` on the ground, heavier on its lower right."""
    col = ramp(c.ground, 7)[0] * 0.8
    alpha = np.zeros(mask.shape)
    grown = mask | shift(mask, dx, dy)
    for a in (a * c.shadow for a in steps):
        ring = grown & ~mask & (alpha == 0)
        alpha[ring] = a
        grown = dilate(grown)
    c.over(col, alpha, embed=False)


def selout(v: np.ndarray, mask: np.ndarray, dark: float = 0.3, lit: float = 0.12) -> np.ndarray:
    """Selective outline: darken the lower-right rim, lift the upper-left one."""
    br = mask & (~shift(mask, -1, 0) | ~shift(mask, 0, -1))
    tl = mask & (~shift(mask, 1, 0) | ~shift(mask, 0, 1)) & ~br
    return np.where(br, v - dark, np.where(tl, v + lit, v))


def light_of(nx, ny, nz, flat: float = 0.5, gain: float = 1.25):
    """Light (0..1) of a surface with normal (nx, ny, nz): `flat` facing the viewer."""
    lam = nx * LIGHT[0] + ny * LIGHT[1] + nz * LIGHT[2]
    return np.clip(flat + (lam - LIGHT[2]) * gain, 0, 1)


def light_height(hf: np.ndarray, strength: float = 1.0, **kw) -> np.ndarray:
    gy, gx = np.gradient(hf)
    nx, ny, nz = -gx * strength, -gy * strength, np.ones_like(hf)
    n = np.sqrt(nx * nx + ny * ny + nz * nz)
    return light_of(nx / n, ny / n, nz / n, **kw)


def periodic_noise(rng, w: int, h: int, terms, X, Y) -> np.ndarray:
    """A sum of waves with whole periods across w x h, seamless in both directions,
    in -1..1. `terms`: (count, fx range, fy range, amplitude)."""
    out = np.zeros(X.shape)
    for count, (fx0, fx1), (fy0, fy1), amp in terms:
        for _ in range(count):
            fx, fy = rng.randint(fx0, fx1), rng.randint(fy0, fy1) * rng.choice((-1, 1))
            out += amp * np.sin(2 * np.pi * (fx * X / w + fy * Y / h) + rng.uniform(0, 2 * np.pi))
    return out / max(1e-6, np.abs(out).max())


def smooth_noise(rng, w: int, h: int, scale: float, octaves: int = 3) -> np.ndarray:
    """Value noise in -1..1 (not seamless), for features."""
    out = np.zeros((h, w))
    amp, total = 1.0, 0.0
    for o in range(octaves):
        s = scale / (2**o)
        gw, gh = int(w / s) + 3, int(h / s) + 3
        grid = np.array([[rng.uniform(-1, 1) for _ in range(gw)] for _ in range(gh)])
        ys, xs = np.mgrid[0:h, 0:w] / s
        x0, y0 = xs.astype(int), ys.astype(int)
        fx, fy = xs - x0, ys - y0
        fx, fy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
        top = grid[y0, x0] * (1 - fx) + grid[y0, x0 + 1] * fx
        bot = grid[y0 + 1, x0] * (1 - fx) + grid[y0 + 1, x0 + 1] * fx
        out += amp * (top * (1 - fy) + bot * fy)
        total += amp
        amp *= 0.5
    return out / total


# --- shapes ----------------------------------------------------------------------


def rock_mask(c: Canvas, rng, cx, cy, rx, ry, flat: float = 0.7) -> tuple:
    """An irregular stone outline (its radius per angle eased between a few
    random radii) with a flattened base, and the normalized radius per pixel."""
    k = rng.randint(6, 9)
    radii = np.array([rng.uniform(0.78, 1.0) for _ in range(k)])
    dx, dy = (c.X - cx) / rx, (c.Y - cy) / ry
    ang = (np.arctan2(dy, dx) % (2 * np.pi)) / (2 * np.pi) * k
    i0 = np.floor(ang).astype(int) % k
    f = ang - np.floor(ang)
    f = (1 - np.cos(f * np.pi)) / 2
    r = radii[i0] * (1 - f) + radii[(i0 + 1) % k] * f
    d = np.sqrt(dx * dx + dy * dy) / r
    mask = (d <= 1) & (dy <= flat)
    return mask, np.clip(d, 0, 1)


def faceted_rock(c: Canvas, rng, cx, cy, rx, ry, pal, facets: int = 6, shadow: bool = True) -> np.ndarray:
    """A stone of flat facets lit from the top left, on its own contact shadow."""
    mask, d = rock_mask(c, rng, cx, cy, rx, ry)
    if not mask.any():
        return mask
    if shadow:
        contact_shadow(c, mask)
    pts = np.argwhere(mask)
    best = np.full(mask.shape, np.inf)
    v = np.zeros(mask.shape)
    for _ in range(facets):
        sy, sx = pts[rng.randrange(len(pts))]
        dist = (c.X - sx - 0.5) ** 2 + ((c.Y - sy - 0.5) * 1.15) ** 2
        u, w = (sx + 0.5 - cx) / rx, (sy + 0.5 - cy) / ry
        nz = math.sqrt(max(0.05, 1 - min(0.95, u * u + w * w)))
        nx, ny = u * 0.9 + rng.uniform(-0.3, 0.3), w * 0.9 + rng.uniform(-0.3, 0.3)
        n = math.sqrt(nx * nx + ny * ny + nz * nz)
        val = float(light_of(nx / n, ny / n, nz / n, flat=0.52, gain=1.3))
        sel = mask & (dist < best)
        v[sel] = val
        best[sel] = dist[sel]
    # creases where two facets meet
    edge = mask & ((np.abs(v - shift(v, 1, 0)) > 0.12) | (np.abs(v - shift(v, 0, 1)) > 0.12))
    v = np.where(edge, v - 0.07, v)
    v = v + smooth_noise(rng, c.w, c.h, 2.2, 2) * 0.07 - (d**3) * 0.12
    v = selout(v, mask, dark=0.32, lit=0.14)
    c.over(quantize(v, pal, 0.35), mask.astype(float))
    return mask


def tubes(c: Canvas, strokes, flat: float = 0.5, gain: float = 1.3) -> tuple:
    """Sphere-swept tubes: `strokes` is a list of (x, y, radius, z) samples; each
    pixel keeps the sphere nearest the viewer, lit by its normal. (mask, light)"""
    zbuf = np.full((c.h, c.w), -np.inf)
    nxb, nyb, nzb = np.zeros((c.h, c.w)), np.zeros((c.h, c.w)), np.ones((c.h, c.w))
    for x, y, r, z0 in strokes:
        r = max(0.55, r)
        x0, x1 = max(0, int(x - r - 1)), min(c.w, int(x + r + 2))
        y0, y1 = max(0, int(y - r - 1)), min(c.h, int(y + r + 2))
        if x0 >= x1 or y0 >= y1:
            continue
        X, Y = c.X[y0:y1, x0:x1], c.Y[y0:y1, x0:x1]
        ddx, ddy = (X - x) / r, (Y - y) / r
        d2 = ddx * ddx + ddy * ddy
        nz = np.sqrt(np.clip(1 - d2, 0, 1))
        z = z0 + nz * r
        sel = (d2 <= 1.0) & (z > zbuf[y0:y1, x0:x1])
        zbuf[y0:y1, x0:x1][sel] = z[sel]
        nxb[y0:y1, x0:x1][sel] = ddx[sel]
        nyb[y0:y1, x0:x1][sel] = ddy[sel]
        nzb[y0:y1, x0:x1][sel] = nz[sel]
    mask = np.isfinite(zbuf)
    return mask, light_of(nxb, nyb, nzb, flat=flat, gain=gain)


def path(points, step: float = 0.35):
    """Samples along a polyline, `step` px apart: (x, y, share of its length)."""
    out = []
    lengths = [math.dist(points[i], points[i + 1]) for i in range(len(points) - 1)]
    total = sum(lengths) or 1
    run = 0.0
    for i, seg in enumerate(lengths):
        n = max(1, int(seg / step))
        for k in range(n):
            f = k / n
            x = points[i][0] + (points[i + 1][0] - points[i][0]) * f
            y = points[i][1] + (points[i + 1][1] - points[i][1]) * f
            out.append((x, y, (run + seg * f) / total))
        run += seg
    out.append((points[-1][0], points[-1][1], 1.0))
    return out


def fade_toward(c: Canvas, alpha: np.ndarray, x_from: float, x_to: float, keep: float = 0.35) -> np.ndarray:
    """`alpha` faded across x from x_from (full) to x_to (`keep`) in two steps: a fossil running into the rock."""
    t = np.clip((c.X - x_from) / (x_to - x_from), 0, 1)
    return alpha * np.where(t < 0.5, 1.0, np.where(t < 0.85, 0.7, keep))


# --- materials ---------------------------------------------------------------------

ROCK = {
    "grass": (104, 92, 88),
    "stone": (66, 68, 98),
    "sand": (150, 98, 60),
    "mars": (92, 48, 42),
    "reef": (84, 102, 116),
}
BONE = (196, 182, 152)
SCALLOP = (206, 186, 156)
SHELL = {"stone": (150, 144, 140), "sand": (204, 180, 136), "mars": (182, 112, 76), "reef": (160, 160, 146)}
ROOT = {"grass": (118, 76, 52), "sand": (136, 96, 62)}
CRYSTAL = {"stone": (70, 170, 196), "mars": (226, 112, 76)}
CORAL = (176, 118, 120)
CORAL_B = (184, 140, 104)
MASONRY = (96, 110, 118)
MOSS = (64, 112, 84)


# --- features ----------------------------------------------------------------------


def boulder(c: Canvas, rng, kind: str, pal: dict) -> None:
    """A main stone with a smaller one leaning behind it, and a loose pebble apart."""
    rock = ramp(ROCK[kind])
    w, h = c.w, c.h
    side = rng.choice((-1, 1))
    rx, ry = w * (0.3 if w > 40 else 0.31), h * 0.33
    cx, cy = w * 0.5 - side * w * 0.05, h * 0.52
    faceted_rock(c, rng, cx + side * rx * 0.75, cy - ry * 0.35, rx * 0.55, ry * 0.6, rock, 4)
    main = faceted_rock(c, rng, cx, cy, rx, ry, rock, 8 if w > 40 else 6)
    for _ in range(8):  # a pebble on the far side, clear of the stones' shadows
        px = cx - side * (rx + rng.uniform(4, 6))
        py = cy + ry * rng.uniform(0.2, 0.55)
        prx, pry = rng.uniform(1.8, 2.6), rng.uniform(1.4, 2.0)
        probe = ((c.X - px) / (prx + 3)) ** 2 + ((c.Y - py) / (pry + 3)) ** 2 <= 1
        if not (probe & (c.a > 0)).any() and MARGIN + 3 < px < w - MARGIN - 3:
            faceted_rock(c, rng, px, py, prx, pry, rock, 3)
            break
    del main


def roots(c: Canvas, rng, kind: str, pal: dict) -> None:
    """Tapered roots growing down from the top, forking, with hair roots at the tips."""
    pal_r = ramp(ROOT.get(kind, ROOT["grass"]), 6)
    w, h = c.w, c.h
    strokes = []

    def grow(x, y, ang, length, r0, z):
        pts = [(x, y)]
        for _ in range(int(length / 2)):
            ang = max(0.35 * math.pi, min(0.65 * math.pi, ang + rng.uniform(-0.28, 0.28)))
            x += math.cos(ang) * 2
            y += math.sin(ang) * 2
            if not (MARGIN + 1 < x < w - MARGIN - 1 and y < h - MARGIN - 1):
                break
            pts.append((x, y))
        if len(pts) > 1:
            for px, py, t in path(pts):
                strokes.append((px, py, r0 * (1 - 0.6 * t), z))
        if r0 > 1.0 and len(pts) > 4:
            for _ in range(rng.randint(1, 2)):
                bx, by = pts[rng.randint(1, len(pts) - 3)]
                grow(bx, by, ang + rng.choice((-0.7, 0.7)), length * rng.uniform(0.45, 0.7), r0 * 0.62, z - 1)
        else:
            tx, ty = pts[-1]
            for _ in range(2):
                a = ang + rng.uniform(-0.9, 0.9)
                for s in range(1, 4):
                    strokes.append((tx + math.cos(a) * s, ty + math.sin(a) * s, 0.55, z - 2))

    n = 2
    for i in range(n):
        x = MARGIN + 4 + (w - 2 * MARGIN - 8) * (i + rng.uniform(0.3, 0.7)) / n
        grow(x, MARGIN + 0.5, math.pi / 2 + rng.uniform(-0.2, 0.2), h * rng.uniform(0.85, 1.0), 3.2, 0)
    mask, v = tubes(c, strokes)
    contact_shadow(c, mask, steps=(0.4, 0.18))
    v = selout(v, mask, dark=0.25, lit=0.0)
    # coming in from the surface above: faded in over their first rows
    alpha = mask * np.where(
        c.Y < MARGIN + 2, 0.3, np.where(c.Y < MARGIN + 4, 0.55, np.where(c.Y < MARGIN + 7, 0.8, 1.0))
    )
    c.over(quantize(v, pal_r, 0.3), alpha)


def skeleton(c: Canvas, rng, kind: str, pal: dict) -> None:
    """A fossil skeleton: skull, a spine of vertebrae, ribs and a leg bone, its
    tail running into the rock. The second drawing faces right (a mirror: the
    bones' light differs a little, unnoticeable at this size)."""
    w, h = c.w, c.h
    bone = ramp(BONE, 6, lo=0.45, hi=1.25)
    strokes = []
    x0, x1 = 13.0, w - 4.0
    base, arc = h * 0.4, rng.uniform(1.5, 3.0)

    def sy(x):
        u = (x - x0) / (x1 - x0)
        return base - arc * math.sin(math.pi * min(1, u * 1.2)) + (5 * (u - 0.7) ** 2 if u > 0.7 else 0)

    x = x0
    while x < x1:  # vertebrae as beads
        u = (x - x0) / (x1 - x0)
        r = 1.6 * (1 - 0.55 * u)
        for k in range(3):
            strokes.append((x + k * 0.6, sy(x), r * (0.85 + 0.15 * (k == 1)), 2))
        x += 3.4 - 1.2 * u
    for i in range(6):  # ribs, curving down and back
        rx = x0 + 6 + i * 3.4
        ln = 9.5 - abs(i - 2.2) * 1.1
        pts = [(rx + 2.4 * math.sin(t * 1.3) - t * 1.2, sy(rx) + 1 + t * ln) for t in np.linspace(0, 1, 6)]
        for px, py, t in path(pts):
            strokes.append((px, py, 0.95 - 0.35 * t, 1))
    lx = x0 + (x1 - x0) * 0.62
    ly = sy(lx) + 3
    for px, py, t in path([(lx, ly), (lx + 3, ly + 5), (lx + 5, ly + 10)]):  # a leg bone, knobbed ends
        strokes.append((px, py, 1.25 if t < 0.12 or t > 0.88 else 0.85, 0))
    mask, v = tubes(c, strokes, flat=0.55)
    sx, syy = 7.5, sy(x0) + 0.5
    e = ((c.X - sx) / 5.6) ** 2 + ((c.Y - syy) / 3.9) ** 2
    skull = e <= 1
    vs = light_height(np.sqrt(np.clip(1 - e, 0, 1)) * 3, 1.0, flat=0.58)
    jm, jv = tubes(c, [(px, py, 0.9, 0) for px, py, _ in path([(sx - 4.5, syy + 3.2), (sx + 2.5, syy + 4.0)])])
    v = np.where(skull, vs, np.where(jm & ~mask, jv, v))
    mask = mask | skull | jm
    socket = ((c.X - sx - 1.6) / 1.5) ** 2 + ((c.Y - syy + 0.6) / 1.2) ** 2 <= 1
    nostril = ((c.X - sx + 3.6) / 0.8) ** 2 + ((c.Y - syy - 0.2) / 0.7) ** 2 <= 1
    v = np.where(socket | nostril, 0.02, v)
    v = selout(v, mask, dark=0.22, lit=0.05)
    contact_shadow(c, mask, steps=(0.34, 0.16))
    c.over(quantize(v, bone, 0.3), fade_toward(c, mask.astype(float), x1 - 14, x1, keep=0.3))
    if c.variant % 2:
        c.rgb, c.a = c.rgb[:, ::-1].copy(), c.a[:, ::-1].copy()


def ammonite(c: Canvas, rng, kind: str, pal: dict) -> None:
    """A ribbed spiral shell, its whorls rounded tubes; the first drawing has a
    piece of its outer whorl broken off, the second coils the other way."""
    shell = ramp(SHELL.get(kind, BONE), 7, lo=0.42, hi=1.3)
    w, h = c.w, c.h
    cx, cy = w / 2, h / 2
    rmax = min(w, h) / 2 - MARGIN - 1.2
    b = rmax / (2 * math.pi * 2.5)
    coil = -1 if c.variant % 2 else 1
    dx, dy = c.X - cx, c.Y - cy
    r = np.hypot(dx, dy)
    a = np.arctan2(dy, coil * dx) % (2 * np.pi)
    t = (r - b * a) / (2 * np.pi * b)
    whorl = np.floor(t)
    frac = t - whorl
    ribs = 0.18 * np.clip(np.cos(a * 11 + whorl * 1.7), 0, 1) ** 6
    hf = (np.sin(np.pi * frac) ** 0.6 + ribs * (frac > 0.15)) * (1.5 + whorl * 0.9)
    mask = (r <= rmax) & (whorl >= 0)
    if c.variant % 2 == 0:
        outer = np.floor((rmax - b * a) / (2 * np.pi * b))
        mask &= ~((whorl >= outer) & (a > 4.6) & (a < 5.6))
    v = light_height(np.where(mask, hf, 0), 0.8, flat=0.52, gain=1.2)
    v = np.where(mask & (frac < 0.09), v - 0.22, v)  # the seam between whorls
    c.over(quantize(v, shell, 0.35), mask.astype(float))


def crystal_cluster(c: Canvas, cx, cy, sizes, pal, embed: bool = False) -> np.ndarray:
    """Pointed prisms rising from (cx, cy), each (height, half width, lean, x
    offset): a lit left face, a bright ridge, a dark right face, a bright tip."""
    total = np.zeros((c.h, c.w), bool)
    for height, half, lean, off in sizes:
        v = np.full((c.h, c.w), -1.0)
        for i in range(int(height)):
            k = i / max(1, height - 1)
            hw = half if k < 0.62 else half * (1 - (k - 0.62) / 0.38)
            mx = cx + off + lean * i
            y = int(cy - i)
            for xx in range(int(math.floor(mx - hw)), int(math.ceil(mx + hw)) + 1):
                if 0 <= xx < c.w and 0 <= y < c.h:
                    rel = (xx + 0.5 - mx) / max(0.6, hw + 0.5)
                    v[y, xx] = 1.0 if k > 0.85 else (0.72 if rel < -0.25 else (0.96 if rel < 0.2 else 0.3))
        m = v >= 0
        v = selout(v, m, dark=0.2, lit=0.0)
        c.over(quantize(np.clip(v, 0, 1), pal, 0.0), m.astype(float), embed=embed)
        total |= m
    return total


def glow(c: Canvas, cx, cy, r, col, strength: float = 0.32) -> None:
    """A stepped halo of light on the ground."""
    d = np.hypot(c.X - cx, (c.Y - cy) * 1.2) / r
    alpha = np.where(d < 0.45, strength, np.where(d < 0.75, strength * 0.55, np.where(d < 1, strength * 0.25, 0)))
    c.over(col, alpha, embed=False)


def sparkle(c: Canvas, x, y, col) -> None:
    a = np.zeros((c.h, c.w))
    for dx, dy, s in ((0, 0, 1.0), (1, 0, 0.5), (-1, 0, 0.5), (0, 1, 0.5), (0, -1, 0.5)):
        if 0 <= int(y + dy) < c.h and 0 <= int(x + dx) < c.w:
            a[int(y + dy), int(x + dx)] = s
    c.over(col, a, embed=False)


def crystals(c: Canvas, rng, kind: str, pal: dict) -> None:
    """A glowing vein across the rock with a cluster of prisms where it is widest."""
    cr = ramp(CRYSTAL[kind], 6, lo=0.35, hi=1.5, warm=0.35)
    w, h = c.w, c.h
    wide = w >= h
    lo, hi = rng.uniform(0.3, 0.42), rng.uniform(0.6, 0.72)
    if c.variant % 2:  # the second drawing runs the other way
        lo, hi = hi, lo
    if wide:
        a, b = (MARGIN + 2, h * lo), (w - MARGIN - 3, h * hi)
    else:
        a, b = (w * lo, MARGIN + 2), (w * hi, h - MARGIN - 3)
    pts = []
    for i in range(9):
        f = i / 8
        x, y = a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f
        j = rng.uniform(-1.8, 1.8) if 0 < i < 8 else 0
        pts.append((x, y + j) if wide else (x + j, y))
    mid = pts[4]
    glow(c, mid[0], mid[1] - 3, 11, cr[3], 0.1)
    mask, v = tubes(c, [(x, y, 0.8 + 0.5 * math.sin(math.pi * t), 0) for x, y, t in path(pts)], flat=0.55, gain=1.1)
    contact_shadow(c, mask, steps=(0.35, 0.14))
    c.over(quantize(v, cr, 0.3), mask.astype(float))
    crystal_cluster(
        c, mid[0], mid[1] + 1, [(7, 1.5, -0.45, -3), (10, 2.0, -0.12, 0), (7, 1.4, 0.35, 3)], cr, embed=True
    )
    x, y = pts[6]
    crystal_cluster(c, x, y + 0.5, [(4, 1.1, rng.choice((-0.3, 0.3)), 0)], cr, embed=True)
    c.post.append(lambda: sparkle(c, mid[0], mid[1] - 9, cr[5]))
    c.post.append(lambda: sparkle(c, x + 1, y - 4, cr[5]))


def geode(c: Canvas, rng, kind: str, pal: dict) -> None:
    """A split stone, its hollow lined with crystal teeth."""
    cr = ramp(CRYSTAL[kind], 6, lo=0.35, hi=1.5, warm=0.35)
    w, h = c.w, c.h
    cx, cy = w / 2, h / 2 + 0.5
    outer = faceted_rock(c, rng, cx, cy, w / 2 - MARGIN - 1.2, h / 2 - MARGIN - 1.5, ramp(ROCK[kind]), 8)
    d = np.hypot(c.X - cx, (c.Y - cy) * 1.08)
    hollow = outer & (d < 8.2)
    v = light_height(-np.sqrt(np.clip(1 - (d / 8.2) ** 2, 0, 1)) * 4, 1.0, flat=0.35, gain=1.4) * 0.7
    teeth = (np.cos(np.arctan2(c.Y - cy, c.X - cx) * 9) > 0.35) & (d > 4.8)
    v = np.where(teeth, v + 0.45, v)
    v = np.where(d < 2.6, 0.02, v)
    c.over(quantize(np.clip(v, 0, 1), cr, 0.3), hollow.astype(float))
    c.post.append(lambda: sparkle(c, cx + 2, cy + 2, cr[5]))


def coral(c: Canvas, rng, kind: str, pal: dict) -> None:
    """A fossil coral head: a brain-coral dome with winding ridges and a staghorn
    beside it, in calcified, muted colors."""
    w, h = c.w, c.h
    cp = ramp(CORAL, 7, lo=0.42, hi=1.3)
    bp = ramp(CORAL_B, 6, lo=0.45, hi=1.3)
    dcx, dcy = w * 0.6, h * 0.68
    rx, ry = w * 0.3, h * 0.27
    u, vv = (c.X - dcx) / rx, (c.Y - dcy) / ry
    dome = (u * u + vv * vv <= 1) & (c.Y < h - MARGIN - 1)
    noise = smooth_noise(rng, w, h, 3.0, 2)
    meander = np.abs(np.sin(np.hypot(u * rx, (vv + 1) * ry) * 0.85 + noise * 2.6))
    # a low relief (worn flat in the rock), its winding ridges the main thing
    hf = np.sqrt(np.clip(1 - u * u - vv * vv, 0, 1)) * 1.6 + meander * 1.4
    v = light_height(np.where(dome, hf, 0), 1.0, flat=0.5, gain=1.2)
    strokes = []

    def branch(x, y, ang, length, r, z):
        pts = [(x, y)]
        for _ in range(int(length / 1.8)):
            ang += rng.uniform(-0.2, 0.2)
            x += math.cos(ang) * 1.8
            y += math.sin(ang) * 1.8
            pts.append((x, y))
        for px, py, t in path(pts):
            strokes.append((px, py, r * (1 - 0.35 * t), z))
        if length > 7:
            k = 0.45 * length
            branch(x - math.cos(ang) * k, y - math.sin(ang) * k, ang - 0.7, length * 0.55, r * 0.8, z - 1)
            branch(x, y, ang + 0.5, length * 0.35, r * 0.75, z - 1)

    branch(w * rng.uniform(0.18, 0.26), h - MARGIN - 2, -math.pi / 2 - 0.35, h * 0.5, 1.7, 0)
    sm, sv = tubes(c, strokes, flat=0.55)
    sm &= ~dome
    contact_shadow(c, dome | sm, steps=(0.4, 0.2, 0.08))
    c.over(quantize(v, cp, 0.3), dome.astype(float))
    c.over(quantize(selout(sv, sm, 0.25, 0.0), bp, 0.3), sm.astype(float))


def wall(c: Canvas, rng, kind: str, pal: dict) -> None:
    """Sunken masonry: worn blocks, each with a lit top and left bevel and a dark
    bottom and right one, chipped corners, its own tone, cracks, moss on a few,
    a broken top with silt settled on it and, in the big one, an arched window."""
    w, h = c.w, c.h
    mp = ramp(MASONRY, 7, lo=0.4, hi=1.3)
    moss = ramp(MOSS, 4, lo=0.6, hi=1.2)
    x0, x1, y1 = MARGIN + 1, w - MARGIN - 2, h - MARGIN - 1
    row_h = 7
    rows = (y1 - MARGIN - 1) // row_h
    v = np.zeros((h, w))
    allm = np.zeros((h, w), bool)
    mossy = np.zeros((h, w), bool)
    grain = smooth_noise(rng, w, h, 2.0, 2)
    for r in range(rows):
        y = y1 - (r + 1) * row_h + 1  # the block's top row; the row under the block is mortar
        x = x0 - (r % 2) * rng.randint(4, 7)
        while x <= x1:
            bw = rng.randint(10, 15)
            bx0, bx1 = max(x, x0), min(x + bw - 2, x1)  # one column of mortar after each block
            mid = ((bx0 + bx1) / 2 - x0) / (x1 - x0)
            stand = rows * (0.5 + 0.5 * math.sin(math.pi * (0.12 + mid * 0.76))) + rng.uniform(-0.7, 0.5)
            x += bw
            if bx1 - bx0 < 4 or r >= stand:
                continue
            by0, by1 = y, y + row_h - 2
            tone = 0.55 + rng.uniform(-0.09, 0.09)
            for yy in range(by0, by1 + 1):
                for xx in range(bx0, bx1 + 1):
                    corner = (xx in (bx0, bx1)) and (yy in (by0, by1))
                    if corner and rng.random() < 0.7:
                        continue  # worn corners
                    if yy == by0:
                        val = tone + 0.15
                    elif xx == bx0:
                        val = tone + 0.08
                    elif yy == by1:
                        val = tone - 0.13
                    elif xx == bx1:
                        val = tone - 0.1
                    else:
                        val = tone + grain[yy, xx] * 0.1
                    v[yy, xx] = val
                    allm[yy, xx] = True
            # the mortar under and right of the block, recessed
            for xx in range(bx0, bx1 + 2):
                if by1 + 1 < h:
                    allm[by1 + 1, xx], v[by1 + 1, xx] = True, 0.24
            for yy in range(by0, by1 + 1):
                if bx1 + 1 < w:
                    allm[yy, bx1 + 1], v[yy, bx1 + 1] = True, 0.24
            if rng.random() < 0.3:  # a crack down the face
                cx_ = rng.randint(bx0 + 2, max(bx0 + 2, bx1 - 2))
                for yy in range(by0 + 1, by1):
                    v[yy, cx_] = tone - 0.2
                    cx_ += rng.choice((0, 0, 1, -1))
                    cx_ = min(max(cx_, bx0 + 1), bx1 - 1)
            if rng.random() < 0.3:  # moss along its top
                for xx in range(bx0, bx1 + 1):
                    if rng.random() < 0.7:
                        mossy[by0, xx] = True
                        if rng.random() < 0.4:
                            mossy[by0 + 1, xx] = True
    # drop mortar that is not between or under blocks (the wall's open top and sides)
    solid = allm & (v > 0.3)
    support = shift(solid, 0, -1) | shift(solid, 1, 0) | shift(solid, -1, 0)
    allm &= solid | support
    arch = None
    if w >= 64 and h >= 48:
        ax, aw = round(w * rng.uniform(0.42, 0.56)) + 0.5, 4.5
        top = y1 - row_h * 2.3
        inside = ((np.abs(c.X - ax) <= aw) & (c.Y >= top) & (c.Y <= y1)) | (np.hypot(c.X - ax, c.Y - top) <= aw)
        arch = inside & allm
        ring = dilate(arch) & ~arch & allm
        v = np.where(ring & (c.X < ax), v + 0.06, np.where(ring, v - 0.06, v))
    contact_shadow(c, allm, steps=(0.44, 0.24, 0.1))
    # sunk in silt: the upper courses fade into the ground
    top_edge = np.argwhere(allm)[:, 0].min() if allm.any() else 0
    buried = np.clip((c.Y - top_edge) / max(1.0, (y1 - top_edge) * 0.7), 0.35, 1.0)
    c.over(quantize(np.clip(v, 0, 1), mp, 0.0), allm * buried)
    if arch is not None:
        depth = np.clip((c.Y - top + aw) / (y1 - top + aw), 0, 1)
        av = 0.18 + 0.22 * depth * (c.X > ax)
        c.over(quantize(av, ramp(c.ground, 7), 0.3), arch * 0.6, embed=False)
    mv = np.clip(0.55 + grain * 0.6, 0, 1)
    c.over(quantize(mv, moss, 0.3), mossy * 0.6)
    silt = allm & (c.Y < top_edge + 4 + smooth_noise(rng, w, h, 4, 1) * 3)
    c.over(c.ground, silt * 0.45, embed=False)


NICHE_TRIM = {"stone": "mushrooms", "grass": "rootlets", "sand": "bones", "mars": "crystal", "reef": "shell"}


def niche(c: Canvas, rng, kind: str, pal: dict) -> None:
    """A dark pocket in the rock: lit on its lower inner wall, deepest at the back,
    a lit lip below, and something of its world on the floor."""
    w, h = c.w, c.h
    gr = ramp(c.ground, 9, lo=0.12, hi=1.35, cool=0.4)
    cx, cy = w / 2, h * 0.5
    mask, d = rock_mask(c, rng, cx, cy, w / 2 - MARGIN - 3, h / 2 - MARGIN - 2.5, flat=0.62)
    v = light_height(np.where(mask, -np.sqrt(np.clip(1 - d * d, 0, 1)) * 6, 0), 1.0, flat=0.3, gain=1.6)
    v = v * (0.25 + 0.75 * d**2.2) * 0.75
    ring = dilate(mask) & ~mask
    v = np.where(ring, np.where(c.Y > cy, 0.78, 0.34), v)
    full = mask | ring
    contact_shadow(c, full, steps=(0.3, 0.12), dx=0, dy=1)
    c.over(quantize(np.clip(v, 0, 1), gr, 0.4), full.astype(float), embed=False)
    floor_y = int(np.argwhere(mask)[:, 0].max())
    xs = np.argwhere(mask[floor_y])[:, 0]
    mid = (xs.min() + xs.max()) / 2 + 0.5
    fy = floor_y + 0.5
    trim = NICHE_TRIM[kind]
    if trim == "mushrooms":
        g = ramp((90, 200, 200), 5, lo=0.5, hi=1.45)
        glow(c, mid, fy - 2, 9, g[2], 0.2)
        for off, stem in ((-5, 3), (-2, 2), (4, 3)):
            x = mid + off
            sm, sv = tubes(c, [(x, fy - s * 0.5, 0.6, 0) for s in range(stem * 2)])
            c.over(quantize(sv, g[:3], 0), sm.astype(float), embed=False)
            cap = ((c.X - x) / 1.8) ** 2 + ((c.Y - fy + stem + 0.3) / 1.0) ** 2 <= 1
            c.over(g[4] if off != -2 else g[3], cap.astype(float), embed=False)
    elif trim == "rootlets":
        top_y = int(np.argwhere(mask)[:, 0].min())
        strokes = []
        for k in range(4):
            x = mid - 8 + k * 5 + rng.uniform(-1, 1)
            for s in range(rng.randint(3, 7) * 2):
                strokes.append((x + math.sin(s * 0.6) * 0.6, top_y + s * 0.5, 0.6, 0))
        rm, rv = tubes(c, strokes)
        c.over(quantize(rv, ramp(ROOT["grass"], 5), 0), rm.astype(float), embed=False)
    elif trim == "bones":
        strokes = [(mid - 6 + s * 0.4, fy - 0.8, 0.7 if 1 < s < 11 else 1.1, 0) for s in range(13)]
        strokes += [(mid + 4, fy - 1.4, 1.4, 0), (mid + 5.5, fy - 0.8, 0.9, 0)]
        bm, bv = tubes(c, strokes, flat=0.6)
        c.over(quantize(bv, ramp(BONE, 5, lo=0.5, hi=1.2), 0.2), bm.astype(float) * 0.9, embed=False)
    elif trim == "crystal":
        cr = ramp(CRYSTAL["mars"], 6, lo=0.35, hi=1.5, warm=0.35)
        glow(c, mid, fy - 3, 9, cr[3], 0.2)
        crystal_cluster(c, mid + 1, fy - 0.5, [(5, 1.2, -0.3, -2), (7, 1.5, 0.1, 1), (4, 1.0, 0.5, 4)], cr)
    elif trim == "shell":
        e = ((c.X - mid + 3) / 2.6) ** 2 + ((c.Y - fy + 0.8) / 1.8) ** 2
        shell = (e <= 1) & (c.Y <= fy)
        sv = light_height(np.sqrt(np.clip(1 - e, 0, 1)) * 2 + 0.4 * np.cos((c.X - mid) * 2.2), 1.0, flat=0.6)
        c.over(quantize(sv, ramp(SHELL["reef"], 5, lo=0.5, hi=1.25), 0.2), shell.astype(float), embed=False)
        cpal = ramp(CORAL, 5, lo=0.6, hi=1.3)
        for k, (ax, ay) in enumerate(((mid + 4, fy - 1), (mid + 5, fy - 2), (mid + 6, fy - 1))):
            sparkle(c, ax, ay, cpal[3 + (k == 1)])


# --- the small tier: where no big feature fits (thin ground) ----------------------------


def pebbles(c: Canvas, rng, kind: str, pal: dict) -> None:
    """Two or three small stones half sunk in the ground, one a little apart."""
    rock = ramp(ROCK[kind], 6, lo=0.5, hi=1.25)
    w, h = c.w, c.h
    x = MARGIN + 4 + rng.uniform(0, 3)
    for k in range(rng.randint(2, 3)):
        rx, ry = rng.uniform(2.4, 3.6) - 0.5 * k, rng.uniform(1.8, 2.5) - 0.3 * k
        y = h * 0.55 + rng.uniform(-1.5, 1.5)
        if x + rx > w - MARGIN - 1:
            break
        faceted_rock(c, rng, x, y, rx, ry, rock, 3)
        x += rx * 2 + rng.uniform(1.5, 5)


def rootlet(c: Canvas, rng, kind: str, pal: dict) -> None:
    """A piece of root running through the soil, a hair root off it."""
    pal_r = ramp(ROOT.get(kind, ROOT["grass"]), 6)
    w, h = c.w, c.h
    y = h * 0.45 + rng.uniform(-1, 1)
    pts = [(MARGIN + 1.5, y)]
    for i in range(1, 7):
        pts.append((MARGIN + 1.5 + (w - 2 * MARGIN - 3) * i / 6, y + rng.uniform(-1.4, 1.4)))
    strokes = [(x, yy, 1.5 - 0.7 * t, 0) for x, yy, t in path(pts)]
    bx, by = pts[3]
    strokes += [(x, yy, 0.55, -1) for x, yy, _ in path([(bx, by), (bx + 3, by + 3), (bx + 4, by + 5)])]
    mask, v = tubes(c, strokes)
    contact_shadow(c, mask, steps=(0.3, 0.12))
    c.over(quantize(selout(v, mask, 0.2, 0.0), pal_r, 0.3), fade_toward(c, mask.astype(float), w * 0.6, w - MARGIN))


def shard(c: Canvas, rng, kind: str, pal: dict) -> None:
    """A chip of the world's crystal grown into the rock: two small prisms, no glow."""
    cr = ramp(CRYSTAL[kind], 6, lo=0.4, hi=1.3, warm=0.25)
    w, h = c.w, c.h
    lean = -0.2 if c.variant % 2 else 0.2
    m = crystal_cluster(c, w / 2, h - MARGIN - 4, [(7, 1.5, lean, -1), (4, 1.1, lean * 2, 2)], cr, embed=True)
    contact_shadow(c, m, steps=(0.3, 0.12))
    if c.variant % 2 == 0:
        tip = np.argwhere(m)
        ty, tx = tip[tip[:, 0].argmin()]
        c.post.append(lambda: sparkle(c, tx, ty, cr[5]))


def bone(c: Canvas, rng, kind: str, pal: dict) -> None:
    """A single long bone, knobbed at both ends, lying in the sediment."""
    pal_b = ramp(BONE, 6, lo=0.45, hi=1.2)
    w, h = c.w, c.h
    y0, y1 = h * 0.5 + rng.uniform(-1.5, 0), h * 0.5 + rng.uniform(0, 1.5)
    if c.variant % 2:
        y0, y1 = y1, y0
    a, b = (MARGIN + 3.5, y0), (w - MARGIN - 4.5, y1)
    strokes = []
    for x, y, _t in path([a, b]):
        strokes.append((x, y, 1.05, 0))
    for (x, y), d in ((a, 1), (b, -1)):
        strokes += [(x, y - 1.0, 1.35, 1), (x, y + 1.0, 1.35, 1), (x + d * 0.8, y, 1.2, 1)]
    mask, v = tubes(c, strokes, flat=0.55)
    contact_shadow(c, mask, steps=(0.3, 0.12))
    c.over(
        quantize(selout(v, mask, 0.18, 0.04), pal_b, 0.3), fade_toward(c, mask.astype(float), w * 0.55, w - MARGIN, 0.5)
    )


# A scallop, pixel by pixel (ramp steps 0 dark .. 6 light, "." empty): at 12 px a
# drawing has to be placed by hand to read. Five ribs with grooves between, their
# tops scalloping the rim, a growth line across, the ears by the hinge; lit from
# the top left.
SCALLOP_PIXELS = (
    "...6.6.5....",
    "..465646354.",
    ".5464645342.",
    ".5464645342.",
    ".4353534231.",
    "..46464532..",
    "...545442...",
    "....5443....",
    "..44433221..",
)


def shell(c: Canvas, rng, kind: str, pal: dict) -> None:
    """A scallop (SCALLOP_PIXELS); the second drawing leans a little to the right."""
    sp = ramp(SCALLOP, 7, lo=0.42, hi=1.25)
    rows = SCALLOP_PIXELS
    x0 = (c.w - len(rows[0])) // 2
    y0 = c.h - MARGIN - len(rows) - 1
    rgb = np.zeros((c.h, c.w, 3))
    a = np.zeros((c.h, c.w))
    for r, row in enumerate(rows):
        lean = (len(rows) - 1 - r) // 4 if c.variant % 2 else 0  # the top leans over
        for k, ch in enumerate(row):
            if ch != ".":
                rgb[y0 + r, x0 + k + lean] = sp[int(ch)]
                a[y0 + r, x0 + k + lean] = 1.0
    c.over(rgb, a)


# Fossils (and the reef's fossil coral and sunken walls): not things lying on the
# rock but the rock itself, weathering out of it
FOSSIL = {"ammonite": 0.62, "shell": 0.45, "bone": 0.4, "skeleton": 0.35, "coral": 0.82, "wall": 0.58}
# Fossils big enough to sit in a hollow of their own (thin bones would read outlined)
HOLLOW = {"ammonite", "shell", "coral", "wall"}
# Fossils a hairline fracture runs through
CRACKED = {"ammonite", "wall"}
# Share of a fossil weathered out of the rock; the rest is still in it
EXPOSED = 0.6
# ... per feature where it differs: small ones would not read with that much hidden,
# coral heads and walls show less
EXPOSED_SMALL = {
    "shell": 1.0,
    "bone": 0.8,
    "coral": 0.5,
    "wall": 0.45,
}  # 1: all of it (a scallop is too small to break up)


def fossilize(c: Canvas, rng, share: float, hollow: bool = True, crack: bool = False, exposed: float = EXPOSED) -> None:
    """Turn a drawn fossil into part of its rock: its tones mapped onto the
    ground's own ramp (keeping `1 - share` of its color), partly still buried
    (a ragged, dithered front of noise hides some of it), and set into a shallow
    hollow, its rim shaded the other way round from a raised thing: dark on the
    upper left, lit on the lower right."""
    on = c.a > 0
    if not on.any():
        return
    lum = c.rgb @ np.array([0.299, 0.587, 0.114])
    lo, hi = lum[on].min(), lum[on].max()
    t = np.clip((lum - lo) / max(1.0, hi - lo), 0, 1)
    rock = ramp(c.ground, 7, lo=0.62, hi=1.32)
    mapped = rock[np.clip(np.round(0.5 + t * 5), 0, 6).astype(int)]
    c.rgb = np.where(on[..., None], mapped * share + c.rgb * (1 - share), c.rgb)
    # still partly in the rock: a soft, ragged front across it
    ang = rng.uniform(0, 2 * math.pi)
    u = ((c.X - c.w / 2) * math.cos(ang) + (c.Y - c.h / 2) * math.sin(ang)) / max(c.w, c.h)
    n = smooth_noise(rng, c.w, c.h, 3.5, 3)
    b = np.tile(BAYER, (c.h // 4 + 1, c.w // 4 + 1))[: c.h, : c.w]
    solid = c.a > 0.3
    expose = np.ones_like(c.a)
    # the front is moved until about EXPOSED of the fossil is out: every one shows as much
    off = 1.0 if exposed < 1.0 else None
    for _ in range(24 if off is not None else 0):
        expose = np.round(np.clip(off - 3.0 * u + 1.1 * n + 0.45 * b, 0, 1) * 3) / 3  # buried, worn, out
        got = expose[solid].mean() if solid.any() else exposed
        if abs(got - exposed) < 0.03:
            break
        off += (exposed - got) * 1.5
    c.a = c.a * np.where(solid, 0.12 + 0.88 * expose, 1.0) * 0.9
    shade = ramp(c.ground, 7)
    if hollow:  # the hollow it sits in, only where it has weathered out
        ring = dilate(solid) & ~solid
        up_left = ring & (shift(solid, -1, 0) | shift(solid, 0, -1))
        low_right = ring & ~up_left
        near = dilate(dilate(expose > 0.5))
        c.over(shade[0], up_left * near * 0.3, embed=False)
        c.over(shade[6], low_right * near * 0.18, embed=False)
    if not crack:
        return
    # a hairline fracture through the rock and the fossil alike, lit on its lower
    # lip, fading out at both ends
    x = rng.uniform(c.w * 0.35, c.w * 0.65)
    y0, y1 = MARGIN + 3, c.h - MARGIN - 3
    line = np.zeros((c.h, c.w))
    lip = np.zeros((c.h, c.w))
    for y in range(y0, y1):
        xi = int(x)
        k = min(y - y0, y1 - 1 - y) / 4.0
        if MARGIN <= xi < c.w - MARGIN - 1 and rng.random() < 0.85:
            line[y, xi] = 0.4 * min(1.0, k)
            lip[y, xi + 1] = 0.16 * min(1.0, k)
        x += rng.choice((-1, 0, 0, 1)) * 0.8
    c.over(shade[0], line, embed=False)
    c.over(shade[6], lip * (line == 0), embed=False)


# --- settling big things into the ground ---------------------------------------------

# Per feature: (share of its colors mixed toward the ground, contrast kept, opacity,
# contact shadow strength). The big ones are meant to be found, not to catch the eye:
# toned like the rock around them, soft shadows, edges that dissolve into the ground
# and a little of the ground's texture showing through.
SETTLE = {
    "boulder": (0.34, 0.68, 0.86, 0.55),
    "skeleton": (0.34, 0.7, 0.82, 0.55),
    "geode": (0.32, 0.7, 0.86, 0.55),
    "crystals": (0.3, 0.72, 0.82, 0.5),
    "roots": (0.24, 0.75, 0.88, 0.6),
    "pebbles": (0.3, 0.7, 0.85, 0.6),
    "rootlet": (0.22, 0.75, 0.85, 0.6),
    "shard": (0.26, 0.75, 0.85, 0.6),
    "bone": (0.26, 0.75, 0.85, 0.6),
}


def settle(c: Canvas, rng) -> None:
    """After drawing (SETTLE): contrast eased toward the drawing's own mean tone,
    a ragged, dithered falloff of alpha over the outer two pixels and a lower
    overall opacity, so the feature is a part of the ground rather than a
    sticker on it."""
    _embed, contrast, opacity, _shadow = c.settle
    on = c.a > 0
    if not on.any():
        return
    weight = c.a[on][:, None]
    mean = (c.rgb[on] * weight).sum(0) / weight.sum()
    c.rgb = np.where(on[..., None], mean + (c.rgb - mean) * contrast, c.rgb)
    solid = c.a > 0.3
    rim1 = solid & ~(shift(solid, 1, 0) & shift(solid, -1, 0) & shift(solid, 0, 1) & shift(solid, 0, -1))
    inner = solid & ~rim1
    rim2 = inner & ~(shift(inner, 1, 0) & shift(inner, -1, 0) & shift(inner, 0, 1) & shift(inner, 0, -1))
    n = smooth_noise(rng, c.w, c.h, 2.5, 2)
    b = np.tile(BAYER, (c.h // 4 + 1, c.w // 4 + 1))[: c.h, : c.w]
    fall = np.ones_like(c.a)
    fall = np.where(rim1, np.clip(0.55 + 0.5 * n + 0.35 * b, 0.15, 1.0), fall)
    fall = np.where(rim2, np.clip(0.85 + 0.35 * n + 0.25 * b, 0.5, 1.0), fall)
    c.a = c.a * fall * opacity


DRAW = {
    "boulder": boulder,
    "roots": roots,
    "skeleton": skeleton,
    "ammonite": ammonite,
    "crystals": crystals,
    "geode": geode,
    "coral": coral,
    "wall": wall,
    "niche": niche,
    "pebbles": pebbles,
    "rootlet": rootlet,
    "shard": shard,
    "bone": bone,
    "shell": shell,
}
# Share each feature's colors are mixed toward its ground (Canvas.embed)
EMBED = {"skeleton": 0.22, "ammonite": 0.18, "roots": 0.1, "coral": 0.16, "wall": 0.08, "boulder": 0.06}


# --- strata --------------------------------------------------------------------------

# Per tileset: layers in the texture, how much they differ, pebble beds, share of
# boundaries with a bedding seam, the tint's alpha per step, and the world's own accent
STRATA_STYLE = {
    "grass": {"layers": 7, "tone": 0.9, "pebbles": 2, "seams": 0.55, "alpha": 0.17, "accent": "rootlets"},
    "stone": {"layers": 6, "tone": 0.8, "pebbles": 1, "seams": 0.45, "alpha": 0.17, "accent": "quartz"},
    "sand": {"layers": 9, "tone": 1.15, "pebbles": 1, "seams": 0.7, "alpha": 0.12, "accent": "crossbeds"},
    "mars": {"layers": 8, "tone": 1.0, "pebbles": 2, "seams": 0.6, "alpha": 0.15, "accent": "basalt"},
    "reef": {"layers": 7, "tone": 0.9, "pebbles": 1, "seams": 0.55, "alpha": 0.16, "accent": "shellgrit"},
}
ACCENT_COLOR = {"quartz": (190, 196, 214), "basalt": (40, 20, 24), "shellgrit": (206, 196, 164)}


def strata(kind: str, rng: random.Random) -> Image.Image:
    pal = PALETTES[kind]
    style = STRATA_STYLE[kind]
    W, H = STRATA_W * T, STRATA_H * T
    c = Canvas(W, H)
    c.inner[:] = True
    X, Y = c.X - 0.5, c.Y - 0.5
    tones7 = ramp(pal["b"], 7)
    light_col, dark_col = tones7[5], tones7[1]
    xs = np.arange(W, dtype=float)
    # layer boundaries: wavy lines across the texture, some close enough to pinch out
    n = style["layers"]
    bounds = []
    for b0 in sorted(rng.uniform(0, H) for _ in range(n)):
        wave = np.full(W, b0)
        for f, amp in ((rng.randint(1, 2), rng.uniform(2, 5)), (rng.randint(3, 6), rng.uniform(0.8, 2.2))):
            wave += amp * np.sin(2 * np.pi * f * xs / W + rng.uniform(0, 2 * np.pi))
        wave += rng.uniform(0.2, 0.7) * np.sin(2 * np.pi * rng.randint(9, 16) * xs / W + rng.uniform(0, 6.3))
        bounds.append(wave)
    bounds = np.array(bounds)
    above = np.zeros((H, W), int)
    for k in range(n):
        above += (Y >= bounds[k][None, :] % H).astype(int)
    layer = above % n  # wraps at the bottom: the last layer runs on into the first
    tones = np.array([rng.choice((-1.0, -0.6, 0.0, 0.0, 0.5, 1.0)) * style["tone"] for _ in range(n)])
    streak = periodic_noise(rng, W, H, [(10, (6, 22), (14, 40), 1.0), (6, (22, 48), (30, 60), 0.5)], X, Y)
    blotch = periodic_noise(rng, W, H, [(6, (1, 4), (1, 3), 1.0), (6, (3, 8), (2, 5), 0.5)], X, Y)
    value = tones[layer] * 0.55 + streak * 0.45 + blotch * 0.7
    b = np.tile(BAYER, (H // 4 + 1, W // 4 + 1))[:H, :W]
    level = np.clip(np.round(value * 1.5 + b * 0.6), -2, 2)
    c.over(light_col, np.where(level > 0, style["alpha"] * level, 0), embed=False)
    c.over(dark_col, np.where(level < 0, -style["alpha"] * 1.25 * level, 0), embed=False)
    # bedding seams in runs along some boundaries: a dark line, a lit one under it
    run = np.zeros(W)
    for _ in range(5):
        run += np.sin(2 * np.pi * rng.randint(2, 9) * xs / W + rng.uniform(0, 6.3))
    seam_a, lip_a = np.zeros((H, W)), np.zeros((H, W))
    for k in range(n):
        if rng.random() > style["seams"] + 0.2:
            continue
        on = run > rng.uniform(-1.0, 0.8)
        ys = np.round(bounds[k]).astype(int) % H
        seam_a[ys[on], xs[on].astype(int)] = 0.3 + style["alpha"]
        lip_a[(ys[on] + 1) % H, xs[on].astype(int)] = 0.12 + style["alpha"]
    c.over(dark_col * 0.8, seam_a, embed=False)
    c.over(light_col, lip_a, embed=False)
    # pebble beds: small stones lit from the top left along a boundary or two
    rock = ramp(ROCK[kind], 5, lo=0.55, hi=1.35)
    for _ in range(style["pebbles"]):
        k = rng.randrange(n)
        for _ in range(W // 7):
            x = rng.randrange(W)
            y = int(bounds[k][x] + rng.uniform(-3, 1)) % H
            pw, ph = rng.choice(((2, 1), (2, 2), (3, 2), (3, 2), (4, 2)))
            for dx in range(pw):
                for dy in range(ph):
                    xx, yy = (x + dx) % W, (y + dy) % H
                    c.rgb[yy, xx] = rock[3 if dy == 0 and dx < pw - 1 else (1 if dx == pw - 1 else 2)]
                    c.a[yy, xx] = 0.85
            sx, sy = (x + 1) % W, (y + ph) % H
            c.rgb[sy, sx] = dark_col * 0.7
            c.a[sy, sx] = max(c.a[sy, sx], 0.4)
    accent = style["accent"]
    if accent == "crossbeds":  # fine slanted laminae inside two of the sandstone's layers
        for k in rng.sample(range(n), 2):
            slope = rng.choice((0.35, -0.35, 0.5))
            s = Y - X * slope
            lam = (np.floor(s / 3.0) % 3 == 0) & (s % 3.0 < 1)
            c.over(dark_col, ((layer == k) & lam) * 0.14, embed=False)
    elif accent == "rootlets":
        col = ramp(ROOT["grass"], 5)[3]
        for _ in range(W * H // 900):
            x, y = rng.randrange(W), rng.randrange(H)
            d = rng.choice((-1, 1))
            for s in range(rng.randint(2, 5)):
                xx, yy = (x + (s // 2) * d) % W, (y + s) % H
                c.rgb[yy, xx], c.a[yy, xx] = col, 0.35
    else:
        col = np.array(ACCENT_COLOR[accent], float)
        for _ in range(W * H // 2600):
            x, y = rng.randrange(W), rng.randrange(H)
            c.rgb[y, x], c.a[y, x] = col, 0.38
            if rng.random() < 0.4:
                c.rgb[y, (x + 1) % W], c.a[y, (x + 1) % W] = col, 0.22
    return c.image()


# --- output ----------------------------------------------------------------------------


def build_atlas(kind: str, seed: int) -> Image.Image:
    """Every feature of `kind`, VARIANTS drawings of each: variant v in row v."""
    pal = PALETTES[kind]
    atlas = Image.new("RGBA", atlas_size(kind), (0, 0, 0, 0))
    for v in range(VARIANTS):
        for i, f in enumerate(CATALOG[kind]):
            rng = random.Random(seed * 1000 + v * 100 + i)
            c = Canvas(f.w * T, f.h * T, pal["b"], EMBED.get(f.name, 0.0))
            c.variant = v
            c.settle = SETTLE.get(f.name)
            if c.settle is not None:
                c.embed, c.shadow = c.settle[0], c.settle[3]
            if f.name in FOSSIL:
                c.shadow = 0.0  # set into the rock: it casts nothing
            DRAW[f.name](c, rng, kind, pal)
            if c.settle is not None:
                settle(c, random.Random(seed * 1000 + v * 100 + i + 50))
            if f.name in FOSSIL:
                fossilize(
                    c,
                    random.Random(seed * 1000 + v * 100 + i + 70),
                    FOSSIL[f.name],
                    f.name in HOLLOW,
                    f.name in CRACKED,
                    EXPOSED_SMALL.get(f.name, EXPOSED),
                )
            for draw in c.post:
                draw()
            atlas.paste(c.image(), (slot_x(kind, i) * T, v * CATALOG_H * T))
    return atlas


def generate() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    for n, kind in enumerate(CATALOG):
        if kind not in KINDS:  # theirs come from tools/gen_ground.py
            build_atlas(kind, 2000 + n).save(os.path.join(OUT_DIR, f"{kind}.png"))
        strata(kind, random.Random(3000 + n)).save(os.path.join(OUT_DIR, f"{kind}-strata.png"))
    print(f"deep detail generated in {os.path.relpath(OUT_DIR, REPO)}")


def make_preview(path: str, scale: int = 4) -> None:
    """Per tileset: its features on its plain inside, then a stretch of its strata."""
    rows = []
    for kind in CATALOG:
        base_tile = Image.open(os.path.join(REPO, "data", "images", "tiles", kind, "8.png")).convert("RGBA")
        atlas = Image.open(os.path.join(OUT_DIR, f"{kind}.png")).convert("RGBA")
        strata_im = Image.open(os.path.join(OUT_DIR, f"{kind}-strata.png")).convert("RGBA")
        aw, ah = atlas.size
        sw, sh = 24 * T, min(strata_im.height, ah)
        ground = Image.new("RGBA", (aw + sw + T, max(ah, sh)))
        for x in range(0, ground.width, T):
            for y in range(0, ground.height, T):
                ground.paste(base_tile, (x, y))
        row = Image.new("RGBA", (aw + T + sw, ah), (255, 0, 255, 255))
        row.paste(Image.alpha_composite(ground.crop((0, 0, aw, ah)), atlas), (0, 0))
        row.paste(Image.alpha_composite(ground.crop((0, 0, sw, sh)), strata_im.crop((0, 0, sw, sh))), (aw + T, 0))
        rows.append(row)
    W = max(r.width for r in rows)
    out = Image.new("RGBA", (W, sum(r.height + 4 for r in rows)), (255, 0, 255, 255))
    y = 0
    for r in rows:
        out.paste(r, (0, y))
        y += r.height + 4
    out = out.resize((out.width * scale, out.height * scale), Image.NEAREST)
    out.convert("RGB").save(path)
    print(f"preview saved: {path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", default=None, help="optional montage output path")
    args = ap.parse_args()
    generate()
    if args.preview:
        make_preview(args.preview)
