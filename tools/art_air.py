"""What fills the air of the backdrops: light, haze and clouds.

The functions paint onto a `Canvas` (tools/art_canvas.py) or a `Scene`
(tools/gen_backdrops.py); both have `x`, `y`, `rgb`, `scale` and `put`. Every
picture is `W` px wide and joins itself at its sides.

A cloud is an outline of balls, painted once in its lightest tone and then again
and again in darker ones, each time a little further from the light. That leaves
bright crowns over a calm body, which sinks into the haze at its foot.
"""

from __future__ import annotations

import math
from typing import NamedTuple

import numpy as np

W = 640


class Puff(NamedTuple):
    """A ball of cloud."""

    x: float
    y: float
    r: float


def span(s) -> float:
    """The picture's width in game pixels."""
    return float(s.x[0, -1] + s.x[0, 0])


def wrap(s, cx: float) -> np.ndarray:
    """Distance to `cx` across, the short way round the picture."""
    w = span(s)
    return (s.x - cx + w / 2) % w - w / 2


def wander(x, cell: float, seed: int) -> np.ndarray:
    """A soft line between 0 and 1 with a knot about every `cell` px."""
    n = max(1, round(W / cell))
    knots = np.random.default_rng(seed).random(n)
    u = np.asarray(x, float) / W * n
    i = np.floor(u).astype(int)
    t = u - i
    t = t * t * (3 - 2 * t)
    return knots[i % n] * (1 - t) + knots[(i + 1) % n] * t


# --- light and haze --------------------------------------------------------------


def blend(s, mask: np.ndarray, color, share) -> None:
    """Move what is painted under `mask` toward `color` by `share` (0..1, a number or one for each pixel)."""
    k = np.broadcast_to(np.asarray(share, float), mask.shape)[mask][:, None]
    s.rgb[mask] = np.clip(s.rgb[mask] * (1 - k) + np.array(color) * k, 1, 255).round().astype(np.uint8)


def gradient(s, stops, step: float = 4) -> None:
    """The sky: from color to color down the picture, in steps too small to see."""
    y = np.minimum(np.floor(s.y / step) * step + step / 2, stops[-1][0])
    color = [np.interp(y, [p[0] for p in stops], [p[1][c] for p in stops]) for c in range(3)]
    s.put(np.ones(s.x.shape, bool), [stops[0][1]])
    s.rgb[:] = np.clip(np.dstack(color), 1, 255).round().astype(np.uint8)


def glow(s, x: float, y: float, reach: float, color, share: float, power: float = 2.0, rings: int = 80) -> None:
    """Light around (x, y) that fades out over `reach` px."""
    d = np.hypot(s.x - x, s.y - y) / reach
    d = np.ceil(d * rings) / rings
    blend(s, d < 1, color, share * np.clip(1 - d, 0, 1) ** power)


def haze(s, y0: float, y1: float, color, share: float, on: np.ndarray | None = None) -> None:
    """The air in front of what stands far away: nothing at row `y0`, `share` at `y1` and below."""
    k = np.clip((np.floor(s.y / 2) * 2 - y0) / (y1 - y0), 0, 1)
    m = k > 0
    blend(s, m if on is None else m & on, color, share * k * k * (3 - 2 * k))


def strands(s, x: float, y: float, length: float, thick: float, seed: int):
    """A veil of cloud drawn out by the wind: thin ends, a level foot, and strands
    of its own above and below. Yields for each: where it is, its upper edge, and
    how bright it is (0..1)."""
    for dx, dy, part, k in (
        (0.05, -1.7, 0.3, 0.55),
        (0.2, 0.75, 0.5, 0.7),
        (-0.16, -0.9, 0.55, 0.85),
        (0, 0, 1.0, 1.0),
    ):
        d = wrap(s, x + dx * length) / (length * part / 2)
        full = np.clip(1 - np.abs(d) ** 2.2, 0, 1) * (0.45 + 1.5 * wander(s.x, 23, seed) * wander(s.x, 57, seed + 1))
        up = s.y - y - dy * thick - 0.8 * np.sin(s.x / 31 + seed)
        m = (up <= thick * 0.32 * full) & (up >= -thick * 0.62 * full) & (np.abs(d) < 1) & (thick * full > 0.9)
        yield m, m & (up < -thick * 0.28 * full), k


def wisp(s, x: float, y: float, length: float, thick: float, color, share: float, seed: int, on=None) -> None:
    """Such a veil, thin enough to see through."""
    for m, rim, k in strands(s, x, y, length, thick, seed):
        for part, much in ((m, share * k), (rim, share * k * 0.5)):
            blend(s, part if on is None else part & on, color, much)


def streak(s, x: float, y: float, length: float, thick: float, tones, seed: int) -> None:
    """Such a veil in `tones` (deep to bright) that hides what is behind it."""
    for m, rim, k in strands(s, x, y, length, thick, seed):
        s.put(m, tones, 0.99 * k - 0.35)
        s.put(rim, tones, 0.99 * k)


# --- clouds ----------------------------------------------------------------------


class Outline(NamedTuple):
    """A cloud's edge: big balls from one end to the other, and small ones on their rims."""

    big: list
    small: list


FLANK = 0.3  # how fast a cloud widens below its balls, px across for each px down


def balls(s, edge: Outline, dx: float = 0, dy: float = 0, grow: float = 1) -> np.ndarray:
    """What a cloud covers: its balls, each moved by (dx, dy) of its radius, and all that lies under them."""
    rows, columns = s.x.shape
    k = columns / span(s)
    on = np.zeros(s.x.shape, bool)
    for p in (*edge.big, *edge.small):
        cx, cy, r = p.x + dx * p.r, p.y + dy * p.r, p.r * grow
        top = max(0, math.floor((cy - r) * k))
        if top >= rows:
            continue
        wide = min(r + FLANK * max(0.0, s.h - cy), span(s) / 2)
        across = np.arange(math.floor((cx - wide) * k), math.ceil((cx + wide) * k))
        u = np.abs((across + 0.5) / k - cx)[None, :]
        v = ((np.arange(top, rows) + 0.5) / k - cy)[:, None]
        on[np.ix_(np.arange(top, rows), across % columns)] |= np.where(v < 0, np.hypot(u, v) < r, u < r + FLANK * v)
    return on


def mound(rng, x: float, foot: float, wide: float, high: float, r: float) -> Outline:
    """The outline of a cloud `wide` px across: an arch that comes down in steps at both ends."""
    big = []
    n = max(3, round(wide / (r * 0.95)))
    peak = rng.uniform(-0.3, 0.3)
    for i in range(n + 1):
        u = i / n * 2 - 1 + rng.uniform(-0.4, 0.4) / n
        arch = max(0.0, 1 - abs((u - peak) / (1 + peak * (1 if u < peak else -1))) ** 1.9)
        size = r * (0.55 + 0.6 * arch) * rng.uniform(0.75, 1.25)
        big.append(Puff(x + u * wide / 2, foot - high * arch * rng.uniform(0.86, 1.06) + size * 0.7, size))
    for side in (-1, 1):
        for j in range(1, 5):
            size = r * rng.uniform(0.5, 0.8)
            big.append(Puff(x + side * (wide / 2 + r * 0.7 * j), foot + r * (0.1 + 0.42 * j) + size, size))
    small = []
    for p in big:
        for _ in range(2):
            a = math.radians(rng.uniform(-155, -25))
            small.append(
                Puff(p.x + math.cos(a) * p.r * 0.84, p.y + math.sin(a) * p.r * 0.84, p.r * rng.uniform(0.3, 0.5))
            )
    return Outline(big, small)


def tidy(s, mask: np.ndarray, least: float) -> np.ndarray:
    """`mask` without its crumbs, the pieces of less than `least` square px."""
    k = s.x.shape[1] / span(s)
    left = set(zip(*(i.tolist() for i in np.nonzero(mask))))
    out = mask.copy()
    while left:
        piece = [left.pop()]
        for y, x in piece:  # (grows while it is read)
            for at in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if at in left:
                    left.remove(at)
                    piece.append(at)
        if len(piece) < least * k * k:
            rows, columns = zip(*piece)
            out[rows, columns] = False
    return out


def cloud(s, edge: Outline, tones, side: int = 1, step: float = 0.24, foot: float | None = None) -> np.ndarray:
    """Paint one cloud: its rim toward the light (from the right, `side` 1, or the
    left) in the lightest of `tones`, each darker one a little further in. It ends
    level at row `foot`, or goes on down."""
    on = balls(s, edge)
    if foot is not None:
        on &= s.y < foot
    s.put(on, [tones[-1]])
    for i, tone in enumerate(reversed(tones[:-1]), 1):
        s.put(on & balls(s, edge, -side * step * 0.62 * i, step * i, 1 - 0.03 * i), [tone])
    return on


def cumulus(s, rng, x: float, foot: float, wide: float, high: float, r: float, tones, side: int = 1, inner: int = 3,
            level: float | None = None, step: float = 0.24) -> np.ndarray:  # fmt: skip
    """A cloud with smaller ones before its body, in the shade of its crown."""
    on = cloud(s, mound(rng, x, foot, wide, high, r), tones, side, step, level)
    for i in range(inner):
        part = wide * rng.uniform(0.3, 0.5)
        at = (
            x
            + side * wide * 0.06
            + (i - (inner - 1) / 2) * wide / max(inner, 1) * 0.62
            + rng.uniform(-0.05, 0.05) * wide
        )
        low = foot - high * rng.uniform(0.0, 0.16)
        body = mound(rng, at, low, part, high * rng.uniform(0.26, 0.46), r * 0.62)
        spot = balls(s, body) & on
        s.put(spot, tones[:1])
        rim = tidy(s, spot & ~balls(s, body, -side * step, step * 1.7, 0.95), 26)
        s.put(rim, tones[1:2])
        s.put(tidy(s, rim & ~balls(s, body, -side * step * 0.5, step * 0.85, 0.98), 14), tones[2:3] or tones[1:2])
    return on


def bank(s, seed: int, y: float, wide: float, high: float, r: float, tones, air, share: float = 0.8, side: int = 1,
         sink: float = 30, inner: int = 2) -> None:  # fmt: skip
    """Clouds from side to side with their feet at row `y`, each sinking into `air` below."""
    rng = np.random.default_rng(seed)
    n = max(2, round(span(s) / (wide * 0.62)))
    sizes = rng.permutation(np.linspace(0.72, 1.4, n))
    order = rng.permutation(n)
    for i in order:
        x = (i + rng.uniform(-0.16, 0.16)) * span(s) / n
        w = wide * sizes[i]
        up, size = high * sizes[i] * rng.uniform(0.45, 1.0), r * rng.uniform(0.85, 1.15)
        on = cumulus(s, rng, x, y, w, up, size, tones, side, inner)
        haze(s, y - high * 0.2, y + sink, air, share, on)
