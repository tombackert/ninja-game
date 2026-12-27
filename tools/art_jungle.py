"""The plants of the jungle for tools/gen_plants.py: leaves larger than a ninja, orchids,
lianas and the giants they grow on.

One light: the sun stands low behind everything, so leaves glow yellow-green where it comes
through them and fall into cool jade shadow beneath. Blossoms are pink, violet and white
(and the paradise flowers gold): red is the ninja's band alone.
"""

from __future__ import annotations

import math
import random
from typing import Callable, Sequence

from art_plants import Point, Pot, Ramp, curve
from gen_figures import rgb
from PIL import Image

Draw = Callable[[float], Image.Image]

JADE = rgb("0a2a30", "0f4440", "186448", "329250", "74c058", "c6ea78", "f2ffc0")
TEAL = rgb("08263a", "0d4250", "17686a", "2f9c84", "70d0a0", "c0f4c8", "f0fff0")
LIME = rgb("143a30", "23603a", "468c3e", "82bc4a", "c0e060", "eefa9c", "ffffd8")
WINE = rgb("1e1236", "3a1c54", "64307a", "9a4c9c", "d07cb8", "f8bcd4", "fff0f4")
PALE = rgb("4a8a68", "8cc89c", "d4f4cc", "ffffff")
BARK = rgb("14201e", "26352c", "44503c", "6c7250", "9c9a6c", "ccc694", "f0ecc4")
OLD = rgb("1a1c20", "30302e", "50493c", "786a50", "a49470", "d0c298")
PINK = rgb("6a1c66", "ac3c9c", "e66cc0", "ffa6dc", "ffdcf4", "ffffff")
VIOLET = rgb("2e1e72", "5638ac", "8c64e2", "be9ef8", "e6d6ff", "ffffff")
WHITE = rgb("7c78ac", "bcb8dc", "e6e6f8", "ffffff", "ffffff", "ffffff")
GOLD = rgb("9c4c14", "dc7c20", "ffb038", "ffdc70", "fff6c0", "ffffff")
BLUE = rgb("1c2478", "3448c0", "5c80f0", "a0c0ff")
GLOW = rgb("0c5468", "1ca0a4", "58e4d0", "b8fff0", "f4fffc")


def heading(pts: Sequence[Point], i: int) -> float:
    """Where a line runs at its point `i`, in radians from upright."""
    (ax, au), (bx, bu) = pts[max(0, i - 1)], pts[min(len(pts) - 1, i + 1)]
    return math.atan2(bx - ax, bu - au)


SHAPES: dict[str, Callable[[float], float]] = {
    "heart": lambda t: max(0.0, math.sin(math.pi * min(1.0, 0.16 + 0.84 * t) ** 0.62)) ** 0.8,
    "paddle": lambda t: min(1.0, (t * 7) ** 0.6) * min(1.0, ((1 - t) * 4.2) ** 0.62),
    "lance": lambda t: max(0.0, math.sin(math.pi * t**0.62)) ** 0.9,
    "strap": lambda t: min(1.0, 0.6 + t * 3) * (1 - t**3),
}


def leaf(
    pot: Pot,
    rib: Sequence[Point],
    wide: float,
    ramp: Ramp,
    tone: float,
    shape: str = "heart",
    slits: Sequence[float] = (),
    deep: float = 0.7,
    gap: float = 0.03,
    veins: int = 6,
    fold: tuple[float, float] = (1.0, 1.0),
    vein: Ramp | None = None,
    holes: bool = False,
) -> None:
    """A big leaf along `rib`, `wide` to each side of it, one half in the light. `slits`: how
    far along it is cut in from the edge (by `deep`, `gap` to each side); `fold`: how much of the left and the
    right half we see."""
    n = len(rib) - 1
    swell = SHAPES[shape]
    fine = pot.fine

    def spot(t: float, across: float, on: float = 0.0) -> Point:
        """The point at `t` of the rib, `across` it (right is positive), swept `on` toward the tip."""
        k = min(n - 1, int(t * n)) if t < 1 else n - 1
        f = t * n - k
        x = rib[k][0] + (rib[k + 1][0] - rib[k][0]) * f
        up = rib[k][1] + (rib[k + 1][1] - rib[k][1]) * f
        a = heading(rib, k) * (1 - f) + heading(rib, k + 1) * f
        return x + math.cos(a) * across + math.sin(a) * on, up - math.sin(a) * across + math.cos(a) * on

    steps = (72 if slits else 30) if fine else 18
    middle = heading(rib, n // 2)
    halves = [(-1, fold[0]), (1, fold[1])]
    if math.sin(middle) > 0:  # what lies lower is drawn first
        halves.reverse()
    whole = [pot.at(*spot(t / 6, side * wide * share)) for t in range(7) for side, share in halves]
    with pot.near(whole, 6):
        for side, share in halves:
            edge = []
            for i in range(steps + 1):
                t = i / steps
                w = swell(t) * wide * share
                cut = max((1 - ((t - s) / gap) ** 2 for s in slits), default=0.0)
                w *= 1 - deep * max(0.0, cut) ** 0.5
                edge.append(spot(t, side * w, 0.16 * w))
            if shape == "heart":  # the two lobes reach back past the stalk
                back = swell(0.0) * wide * share
                edge = [spot(0, side * back * 0.42, -back * 0.62), spot(0, side * back * 0.86, -back * 0.36), *edge]
            # The half turned to the sky catches the light; the other glows a little from behind
            up = -side * math.sin(middle) + 0.35 * side
            light = tone + (0.11 if up >= 0 else -0.09)
            corners = [pot.at(*p) for p in [*rib, *reversed(edge)]]
            pot.c.shape(corners, ramp, light, (0.0016, -0.0045), 0.42)
            if not fine or not veins:
                continue
            for t in [0.1 + 0.74 * k / max(1, veins - 1) for k in range(veins)]:
                w = swell(min(1.0, t + 0.1)) * wide * share * 0.8
                a, b = pot.at(*spot(t, 0)), pot.at(*spot(min(1.0, t + 0.1), side * w, 0.1 * w))
                if vein:
                    pot.c.limb([a, b], [0.5, 0.35], vein, 0, 0.1 if up >= 0 else -0.15)
                else:
                    pot.c.limb([a, b], [0.45, 0.35], ramp, 0, light - 0.5 + 0.14)
                    if slits or wide < 7:
                        continue
                    a, b = pot.at(*spot(t - 0.03, side * w * 0.2)), pot.at(*spot(min(1.0, t + 0.06), side * w, 0.1 * w))
                    pot.c.limb([a, b], [0.4, 0.4], ramp, 0, light - 0.5 - 0.15)
            if holes:
                for t in (0.24, 0.42, 0.58):
                    p = pot.at(*spot(t, side * wide * share * 0.3))
                    pot.c.limb([p, (p[0] + 0.6, p[1] - 0.4)], [0.9, 0.7], ramp[:1], 0)
            if up >= 0:  # its rim, where the sun comes through
                rim = [pot.at(*p) for p in edge[(2 if shape == "heart" else 0) + 3 : -2 : 1 if len(edge) < 40 else 2]]
                pot.c.limb(rim, [0.5] * len(rim), ramp, 0, light - 0.5 + (0.1 if slits else 0.22))
        line = [pot.at(*p) for p in rib]
        size = (0.75 if fine else 1.0) * (1 + wide * 0.018)
        pot.c.limb(
            line, [size * (1.1 - 0.6 * i / n) for i in range(n + 1)], vein or ramp, 0, 0.24 if vein else tone - 0.24
        )


def split(pot: Pot, rib: Sequence[Point], wide: float, ramp: Ramp, tone: float, lobes: int, fold: tuple) -> None:
    """A monstera's leaf: a heart whose rim is cut into broad fingers that bow toward its tip."""
    n = len(rib) - 1
    middle = heading(rib, n // 2)
    halves = [(-1, fold[0]), (1, fold[1])]
    if math.sin(middle) > 0:
        halves.reverse()
    long = sum(math.dist(a, b) for a, b in zip(rib, rib[1:]))
    heart = SHAPES["heart"]
    for side, share in halves:
        lit = -side * math.sin(middle) + 0.35 * side >= 0
        light = tone + (0.1 if lit else -0.1)
        fingers = []
        for k in range(lobes):
            t = (k + 0.15) / lobes
            i = min(n - 1, round(t * n))
            start = heading(rib, i) + side * (2.3 if k == 0 else 1.75 - 0.85 * t)
            reach = max(2.0, heart(0.06 + t * 0.9) * wide * share * 1.18)
            fingers.append(curve(*rib[i], start, reach, -side * 0.6 * share, 6))
        fat = long / lobes * 0.5 * (0.72 + 0.28 * share)
        for finger in fingers:  # flat blades, the gaps between them in shadow
            ends = [pot.at(*p) for p in finger]
            with pot.near(ends, fat + 4):
                tip = [fat * s for s in (0.8, 1.0, 1.05, 1.0, 0.95, 0.8, 0.45)]
                pot.c.limb(ends, tip, [ramp[max(0, min(len(ramp) - 1, int(light * len(ramp))))]], 0.45)
        # The middle of the leaf is whole
        inner = [(rib[i], heading(rib, i), heart(i / n) * wide * share * 0.56) for i in range(n + 1)]
        edge = [(x + math.cos(a) * side * w, u - math.sin(a) * side * w) for (x, u), a, w in inner]
        with pot.near([pot.at(*p) for p in [*rib, *edge]], 3):
            pot.c.shape([pot.at(*p) for p in [*rib, *reversed(edge)]], ramp, light)
        if not pot.fine:
            continue
        for k, finger in enumerate(fingers):  # a vein in each, and the light on its upper rim
            pot.stem(finger[:5], 0.45, 0.35, ramp, 0, light - 0.5 + 0.15)
            if lit and fat > 1.5:
                a = heading(finger, 5)
                rim = [(x - abs(math.cos(a)) * 0.2, u + fat * 0.62) for x, u in finger[3:]]
                pot.stem(rim, 0.45, 0.4, ramp, 0, light - 0.5 + 0.28)
            if wide > 11 and 0 < k < lobes - 1:
                x, u = finger[2]
                pot.dot(x + 1.2, u - fat * 0.75, 0.7, ramp[:1], 0)
    pot.stem(rib, 0.85, 0.4, ramp, 0, tone - 0.2)


def frond(pot: Pot, pts: Sequence[Point], long: float, ramp: Ramp, tone: float, thin: float = 0.95) -> None:
    """A fern's or palm's leaf: leaflets on both sides of a bowed rib, longest near its foot."""
    n = len(pts) - 1
    for i in range(1, n + 1):
        t = i / n
        a = heading(pts, i)
        size = long * (min(1.0, 0.45 + t * 2.4) * (1 - t) ** 0.75 + 0.12)
        for side in (-1, 1):
            lift = 0.09 * side * (1 if math.cos(a) > -0.2 else -1)
            pot.leaf(*pts[i], a + side * (1.12 - 0.35 * t), size, thin, ramp, tone + 0.22 * t + lift)
    pot.stem(pts, 0.8, 0.4, ramp, 0, tone - 0.42)


def blossom(pot: Pot, x: float, up: float, r: float, ramp: Ramp, turn: float = 0.0, lip: Ramp = GOLD) -> None:
    """An orchid's: three narrow petals behind, two broad ones, and a lip."""
    if not pot.fine:
        pot.dot(x, up, max(1.5, r * 0.75), ramp, 0.3, 0.12)
        pot.dot(x, up - 0.4, 0.8, lip[2:3], 0)
        return
    for a in (0.0, 2.15, -2.15):
        pot.leaf(x, up, a + turn, r * 1.2, r * 0.34, ramp, 0.44)
    for side in (-1, 1):
        a = side * 1.25 + turn
        pot.stem([(x, up), (x + math.sin(a) * r * 0.72, up + math.cos(a) * r * 0.72)], r * 0.3, r * 0.5, ramp, 0.3, 0.2)
    pot.dot(x + math.sin(turn + math.pi) * r * 0.26, up + math.cos(turn + math.pi) * r * 0.26, r * 0.32, lip, 0.4, 0.1)
    pot.dot(x, up + 0.2, 0.6, ramp[:1], 0)


# --- what stands on the ground ---------------------------------------------------

REACH = (13.0, 23.0, 34.0)  # HD pixels a plant of each size measures itself by


def fan(count: int, spread: float) -> list[float]:
    """Angles from the outside in, so that the middle leaves stand in front."""
    order = sorted(range(count), key=lambda k: -abs(k / max(1, count - 1) - 0.5))
    return [(k / max(1, count - 1) - 0.5) * 2 * spread for k in order]


def monstera(pot: Pot, size: int, rng: random.Random) -> None:
    r = REACH[size]
    angles = fan((3, 5, 7)[size], 1.2)
    for i, a in enumerate(angles):
        depth = i / len(angles)
        a += rng.uniform(-0.1, 0.1)
        stalk = curve(a * 2, 0, a * 0.7, r * rng.uniform(0.85, 1.15) * (1.25 - 0.35 * abs(a)), a * 0.5, 7)
        pot.stem(stalk, 1.3, 0.8, JADE[1:5], 0.4, -0.05)
        turn = a * 1.35 + (0.5 if a >= 0 else -0.5)
        rib = curve(*stalk[-1], turn, r * rng.uniform(0.82, 0.96), 0.55 if a >= 0 else -0.55, 8)
        fold = (1.0, 0.66) if a < 0 else (0.66, 1.0)
        split(pot, rib, r * 0.56, JADE, 0.34 + 0.2 * depth, (3, 4, 5)[size], fold)


def taro(pot: Pot, size: int, rng: random.Random) -> None:
    """Elephant's ears: heavy shields on long violet stalks."""
    r = REACH[size]
    angles = fan((3, 4, 6)[size], 1.0)
    for i, a in enumerate(angles):
        depth = i / len(angles)
        tall = r * rng.uniform(1.0, 1.25) * (1.3 - 0.45 * abs(a))
        stalk = curve(a * 2.4, 0, a * 0.45, tall, a * 0.6, 7)
        pot.stem(stalk, 1.5, 0.9, WINE[1:5], 0.4, -0.05)
        turn = (1 if a >= 0 else -1) * (1.5 + 0.5 * abs(a))
        rib = curve(*stalk[-1], turn, r * 0.92, 0.75 if a >= 0 else -0.75, 8)
        fold = (0.72, 1.0) if a >= 0 else (1.0, 0.72)
        leaf(pot, rib, r * 0.5, TEAL, 0.32 + 0.2 * depth, "heart", fold=fold, veins=5, vein=PALE)
    if size == 2:  # its flower: a pale hood around a golden spike
        rib = curve(3, 0, 0.1, r * 0.95, 0.25, 6)
        pot.stem(rib, 1.0, 0.8, WINE[1:5], 0.4)
        x, up = rib[-1]
        leaf(pot, curve(x, up - 3, -0.1, 15, 0.5, 6), 5.0, WHITE, 0.62, "lance", veins=0)
        pot.stem([(x + 0.5, up), (x + 1.2, up + 8)], 1.4, 1.0, GOLD, 0.4)


def banana(pot: Pot, size: int, rng: random.Random) -> None:
    r = REACH[size]
    tall = r * (0.5 if size == 0 else 0.62)
    pot.stem([(0, 0), (0.4, tall * 0.6), (0, tall)], 2.0 + size * 0.9, 1.4 + size * 0.5, LIME[:5], 0.4, -0.1)
    angles = fan((4, 6, 8)[size], 1.25)
    for i, a in enumerate(angles):
        depth = i / len(angles)
        long = r * 1.85 * (1.05 - 0.2 * abs(a)) * rng.uniform(0.9, 1.05)
        rib = curve(a * 1.2, tall * 0.85, a * 0.62, long, a * 1.15 + rng.uniform(-0.1, 0.1), 12)
        tears = tuple(rng.uniform(0.25, 0.92) for _ in range(1 + size))
        fold = (1.0, 0.62) if a < 0 else (0.62, 1.0)
        leaf(pot, rib, r * 0.28, LIME, 0.28 + 0.24 * depth, "paddle", tears, 0.86, 0.02, 4 + size, fold)


def orchid(pot: Pot, size: int, rng: random.Random) -> None:
    r = REACH[size]
    ramp = (WHITE, VIOLET, PINK)[size] if size < 2 else PINK
    sprays = (1, 2, 4)[size]
    for a in fan(5 + size, 1.35):
        rib = curve(a, 0, a * 0.8, r * rng.uniform(0.6, 0.8), a * 0.9, 8)
        leaf(pot, rib, r * 0.1 + 1, JADE, 0.42 - 0.1 * abs(a), "strap", veins=0, fold=(0.8, 1.0))
    for k in range(sprays):
        way = (-1 if k % 2 else 1) * (0.35 + 0.28 * (k // 2))
        petals = ramp if size < 2 or k < 2 else (WHITE if k == 2 else VIOLET)
        stalk = curve(way, 0, way * 0.55, r * (1.85 - 0.22 * k), way * 3.2, 16)
        pot.stem(stalk, 0.8, 0.5, JADE[1:5], 0.3)
        blooms = 3 + size * 2
        for j in range(blooms):
            i = 6 + round(j * 9 / max(1, blooms - 1))
            x, up = stalk[i]
            side = 1 if j % 2 else -1
            wide = (2.6 + size * 0.55) * (1.15 - 0.5 * j / blooms)
            blossom(pot, x + side * wide * 0.7, up + 0.6 - wide * 0.3, wide, petals, rng.uniform(-0.3, 0.3))
        pot.dot(*stalk[-1], 1.0, petals[1:4], 0.3)


def paradise(pot: Pot, size: int, rng: random.Random) -> None:
    """Bird of paradise: grey-green blades, and flowers like the heads of cranes."""
    r = REACH[size]
    for a in fan((4, 6, 8)[size], 0.85):
        tall = r * rng.uniform(0.75, 1.0)
        stalk = curve(a * 2.4, 0, a * 0.5, tall, a * 0.35, 5)
        pot.stem(stalk, 1.2, 0.8, TEAL[1:5], 0.35)
        rib = curve(*stalk[-1], heading(stalk, 5), r * 0.78, a * 0.7, 8)
        leaf(pot, rib, r * 0.17 + 0.8, TEAL, 0.4 - 0.08 * abs(a), "lance", veins=4, fold=(0.7, 1.0))
    for k in range(1 + size):
        way = (1, -1, 1)[k]
        stalk = curve(way * (1.5 + k), 0, way * 0.12, r * (1.55 - 0.24 * k), way * (0.3 + 0.15 * k), 7)
        pot.stem(stalk, 1.0, 0.8, JADE[1:5], 0.35)
        x, up = stalk[-1]
        s = 0.62 + 0.24 * size
        pot.leaf(x - way * 2 * s, up - 1, way * 1.62, 13 * s, 1.7 * s, WINE, 0.44)  # the beak
        for a, long in ((0.1, 11), (0.5, 12), (0.95, 9.5)):
            pot.leaf(x + way * (a * 2.4) * s, up, way * a, long * s, 1.6 * s, GOLD, 0.52)
        pot.leaf(x + way * 2 * s, up, way * 0.85, 11 * s, 0.9 * s, BLUE, 0.5)


def fern(pot: Pot, size: int, rng: random.Random) -> None:
    r = REACH[size]
    for a in fan(6 + size * 2, 1.25):
        pts = curve(
            a * 1.1, 0, a * 0.62, r * 1.75 * (1.02 - 0.16 * abs(a)) * rng.uniform(0.92, 1.05), a * 1.3, 11 + size * 3
        )
        frond(pot, pts, r * 0.32, JADE if size < 2 else LIME, 0.36 - 0.08 * abs(a))
    for k in range(1 + size):  # young ones, still rolled up
        side = 1 if k % 2 else -1
        stalk = curve(side * (1 + k), 0, side * 0.12, r * (0.95 - 0.14 * k), side * 0.2, 6)
        x, up = stalk[-1]
        curl = [
            (x + side * (1 - math.cos(q * 0.8)) * (2.8 - q * 0.22), up + math.sin(q * 0.8) * (2.8 - q * 0.22))
            for q in range(9)
        ]
        pot.stem([*stalk, *curl[1:]], 1.0, 0.6, LIME[1:6], 0.4, 0.05)


def bromeliad(pot: Pot, size: int, rng: random.Random) -> None:
    r = REACH[size]
    leaves = 9 + 3 * size
    for i, a in enumerate(fan(leaves, 1.45)):
        rib = curve(a * 1.5, 0, a * 0.85, r * (1.15 - 0.12 * abs(a)) * rng.uniform(0.9, 1.05), a * 0.75, 8)
        inner = i > leaves * 0.62
        leaf(pot, rib, r * 0.075 + 1.1, WINE if inner else TEAL, 0.42 + 0.12 * inner, "strap", veins=0, fold=(0.7, 1.0))
    tall = r * 1.3
    pot.stem([(0, r * 0.3), (0, tall)], 1.4, 1.0, WINE[1:5], 0.4)
    rows = 4 + size * 2
    for k in range(rows):  # the spire: bracts on both sides, blue flowers peeping out
        up = r * 0.5 + (tall - r * 0.5) * k / rows
        long = (3.4 + size * 1.7) * (1.1 - 0.6 * k / rows)
        for side in (-1, 1):
            pot.leaf(0, up, side * 0.85, long, 1.2 + size * 0.3, PINK, 0.4 + 0.3 * k / rows + 0.06 * side)
        if pot.fine and k % 2 == 0:
            side = 1 if k % 4 else -1
            pot.dot(side * long * 0.62, up + long * 0.72, 0.9, BLUE[1:], 0.2, 0.2)
    pot.leaf(0, tall - 1, 0, 5 + size, 1.6, PINK, 0.72)


def log(pot: Pot, size: int, rng: random.Random) -> None:
    """A fallen branch in thick moss, and on it mushrooms that shine."""
    r = REACH[size]
    half = r * (0.95 if size else 0.7)
    thick = 2.6 + 1.5 * size
    pot.stem([(-half, thick * 0.55), (0, thick * 0.8), (half, thick * 0.6)], thick, thick * 0.86, OLD, 0.4, -0.08)
    if pot.fine:
        for up in (0.35, 0.9, 1.3):
            pot.stem([(-half * 0.9, thick * up), (half * 0.86, thick * up - 0.5)], 0.45, 0.4, OLD[:1], 0)
        pot.dot(half + thick * 0.1, thick * 0.6, thick * 0.72, OLD[2:], 0.4)
        pot.dot(half + thick * 0.1, thick * 0.6, thick * 0.4, OLD[1:4], 0)
        pot.dot(half + thick * 0.1, thick * 0.6, thick * 0.16, OLD[3:], 0)
    pot.stem(curve(-half * 0.5, thick, -0.7, r * 0.5, -0.4, 4), 1.3, 0.8, OLD, 0.4)
    blobs = [
        (k * half * 0.4, thick * 1.45 + rng.uniform(-0.6, 0.8), rng.uniform(0.5, 0.8) * thick + 1)
        for k in (-2, -1, 0, 1)
    ]
    pot.foliage(blobs, JADE[:6], 60 + size, 1.9)
    for k in range(3 + 2 * size):
        x = (k / (2 + 2 * size) - 0.5) * half * 1.7
        foot = thick * 1.7
        tall = foot + (3.0 + 2.4 * size) * rng.uniform(0.7, 1.4)
        lean = rng.uniform(-1.2, 1.2)
        cap = (1.5 + 0.75 * size) * rng.uniform(0.8, 1.2)
        pot.stem([(x, foot - 1.5), (x + lean, tall)], 0.7 + 0.15 * size, 0.55, PALE, 0.35, -0.1)
        pot.stem(
            [(x + lean - cap, tall), (x + lean, tall + cap * 0.6), (x + lean + cap, tall)], 0.8, 0.8, GLOW, 0.4, 0.05
        )
        pot.stem(
            [(x + lean - cap * 0.5, tall + 0.7), (x + lean + cap * 0.5, tall + 0.8)],
            cap * 0.42,
            cap * 0.42,
            GLOW,
            0,
            0.16,
        )


SPECIES: dict[str, Callable[[Pot, int, random.Random], None]] = {
    f.__name__: f for f in (monstera, taro, banana, orchid, paradise, fern, bromeliad, log)
}


def standing(species: str, size: int, variant: int) -> Draw:
    def draw(scale: float) -> Image.Image:
        pot = Pot(scale, "frond")
        SPECIES[species](pot, size, random.Random(300 + variant))
        return pot.image()

    return draw


# --- what hangs ------------------------------------------------------------------


def strand(pot: Pot, x0: float, long: float, seed: float, r: float, ramp: Ramp) -> Callable[[float], Point]:
    """A hanging rope: draws it, and says where it is at a share of its length."""

    def along(t: float) -> Point:
        return x0 + math.sin(t * 3.4 + seed) * (1.5 + 2.6 * t), long * t - 1.5

    pot.stem([along(i / 14) for i in range(15)], r, r * 0.55, ramp, 0.35, -0.06)
    return along


def leafy(pot: Pot, long: float, rng: random.Random) -> None:
    """Hearts of philodendron on a thin stem, larger toward the light above."""
    along = strand(pot, 0, long, rng.uniform(0, 6), 1.1, JADE[1:5])
    count = max(3, round(long / 11))
    for k in reversed(range(count)):
        t = (k + 0.5) / count
        x, down = along(t)
        side = 1 if k % 2 else -1
        size = rng.uniform(8.5, 11.5) * (1.1 - 0.45 * t)
        rib = curve(x + side * 1.5, down, side * 0.85, size, -side * 0.5, 5)
        leaf(pot, rib, size * 0.46, JADE if k % 3 else LIME, 0.36 + 0.14 * t, "heart", veins=0, fold=(0.8, 1.0))
    pot.leaf(*along(1.0), 0.2, 5, 1.8, LIME, 0.7)


def bloom(ramp: Ramp) -> Callable[[Pot, float, random.Random], None]:
    """A garland that ends in a cascade of blossoms."""

    def draw(pot: Pot, long: float, rng: random.Random) -> None:
        along = strand(pot, 0, long, rng.uniform(0, 6), 1.0, JADE[1:5])
        for k in range(max(2, round(long / 13))):
            t = (k + 0.4) / max(2, round(long / 13)) * 0.6
            x, down = along(t)
            for side in (-1, 1):
                pot.leaf(x, down, side * rng.uniform(0.7, 1.0), 7.5 * (1 - 0.3 * t), 2.4, JADE, 0.4 + 0.12 * side)
        blooms = max(4, round(long / 7))
        for k in range(blooms):
            t = 1 - 0.62 * (k / blooms)
            x, down = along(t)
            wide = 2.4 + 2.6 * k / blooms
            side = 1 if k % 2 else -1
            blossom(pot, x + side * wide * rng.uniform(0.3, 0.9), down, wide * 0.95, ramp, rng.uniform(-0.4, 0.4))
        pot.dot(*along(1.0), 1.1, ramp[1:4], 0.3)

    return draw


def beard(pot: Pot, long: float, rng: random.Random) -> None:
    """A curtain of moss: many soft threads."""
    for k in range(11):
        x = (k - 5) * 2.1 + rng.uniform(-0.6, 0.6)
        n = long * (1 - 0.13 * abs(k - 5)) * rng.uniform(0.7, 1.0)
        pts = [(x + math.sin(i * 0.5 + k) * 0.9, n * i / 10 - 1.5) for i in range(11)]
        pot.stem(pts, 1.25, 0.5, JADE[1:5] if k % 2 else TEAL[1:5], 0.3, -0.12 + 0.02 * k)
        if k % 3 == 1:
            pot.dot(*pts[-1], 1.0, LIME[2:5], 0.2)


def lamps(pot: Pot, long: float, rng: random.Random) -> None:
    """Bell flowers with a light in them: the lanterns of the jungle."""
    along = strand(pot, 0, long, rng.uniform(0, 6), 1.0, JADE[1:5])
    bells = max(1, round(long / 26))
    for k in range(round(long / 9)):
        x, down = along((k + 0.5) / round(long / 9) * 0.86)
        pot.leaf(x, down, (1 if k % 2 else -1) * 0.8, 6, 2.0, TEAL, 0.46)
    for k in range(bells):
        t = 1 - 0.36 * k
        x, down = along(t)
        side = 0 if k == 0 else (1 if k % 2 else -1)
        x += side * 4.5
        if side:
            pot.stem([along(t - 0.04), (x, down - 1)], 0.6, 0.6, JADE[1:5], 0.2)
        size = 1.0 if k == 0 else 0.8
        pot.stem([(x, down), (x, down + 3 * size), (x, down + 6.5 * size)], 1.2, 3.1 * size, VIOLET[1:], 0.4, -0.02)
        pot.dot(x, down + 6.4 * size, 2.2 * size, GLOW[2:], 0, 0.25)
        pot.dot(x, down + 9.2 * size, 0.7, GLOW[3:], 0)


def rope(pot: Pot, long: float, rng: random.Random) -> None:
    """Old wood, twisted, with a tuft of fern where it broke."""
    a = strand(pot, -1.2, long, 1.0, 1.7, OLD)
    strand(pot, 1.4, long * 0.94, 3.6, 1.3, OLD)
    for t in (0.22, 0.48, 0.7):
        x, down = a(t)
        pot.leaf(x, down, rng.choice((-1, 1)) * 0.9, 7, 2.2, JADE, 0.5)
    x, down = a(1.0)
    for side in (-1, -0.45, 0.1, 0.55, 1):
        pts = curve(x, down - 3, side * 1.5, 12, -side * 0.9, 7)
        frond(pot, pts, 4.0, LIME, 0.42, 0.8)


LIANA_KINDS: dict[str, Callable[[Pot, float, random.Random], None]] = {
    "leafy": leafy, "pink": bloom(PINK), "violet": bloom(VIOLET), "beard": beard, "lamps": lamps, "rope": rope,
}  # fmt: skip


def liana(kind: str, length: int, variant: int) -> Draw:
    """`length`: how far it hangs, in game pixels."""

    def draw(scale: float) -> Image.Image:
        pot = Pot(scale, "liana", hang=True)
        LIANA_KINDS[kind](pot, length * 2.0, random.Random(400 + variant))
        return pot.image()

    return draw


# --- the giants --------------------------------------------------------------------


def grooved(pot: Pot, line: Callable[[float], float], tall: float, base: float, top: float, bark: Ramp) -> None:
    """A trunk around `line` (its x by height), with ridges that wind up its bark."""
    ups = [tall * k / 12 for k in range(13)]
    radii = [top + (base - top) * (1 - u / tall) ** 1.7 for u in ups]
    pot.c.limb([pot.at(line(u), u) for u in ups], radii, bark, 0.4)
    if not pot.fine:
        return
    for k, (off, start, end) in enumerate(((-0.6, 0.02, 0.6), (-0.2, 0.1, 0.9), (0.25, 0.0, 0.7), (0.6, 0.25, 0.95))):
        pts = []
        for i in range(12):
            t = start + (end - start) * i / 11
            r = top + (base - top) * (1 - t) ** 1.7
            pts.append((line(tall * t) + r * (off + 0.12 * math.sin(i * 0.9 + k)), tall * t))
        pot.stem(pts, 0.55, 0.45, bark[:1], 0)
        pot.stem([(x + 1.0, u) for x, u in pts[1:9]], 0.45, 0.45, bark[4:5], 0)


def guests(pot: Pot, spots: Sequence[tuple[float, float]], rng: random.Random) -> None:
    """What lives on a giant: bromeliads and orchids in the forks of its branches."""
    for k, (x, up) in enumerate(spots):
        for a in fan(7, 1.35):
            pot.leaf(x, up - 1, a, 9 * (1.1 - 0.15 * abs(a)), 1.4, TEAL if k % 2 else JADE, 0.5 - 0.05 * abs(a))
        for j in range(3):
            blossom(
                pot, x + (j - 1) * 3.4, up + 4 + (j % 2) * 2.4, 2.3, PINK if k % 2 else VIOLET, rng.uniform(-0.4, 0.4)
            )


def ropes(pot: Pot, spots: Sequence[tuple[float, float, float]], ramp: Ramp) -> None:
    """Lianas hanging out of the crown: (x, up, length)."""
    for k, (x, up, long) in enumerate(spots):
        pts = [(x + math.sin(i * 0.55 + k) * 1.2, up - long * i / 9) for i in range(10)]
        pot.stem(pts, 0.8, 0.5, ramp, 0.3, -0.1)
        for i in range(2, 10, 2):
            pot.leaf(*pts[i], math.pi + (0.8 if i % 4 else -0.8), 5.0, 1.7, JADE, 0.5)


def kapok(pot: Pot, rng: random.Random) -> None:
    """The tallest: a pale trunk on roots like fins, its crown a flat roof in three storeys."""

    def line(up: float) -> float:
        return 5 * math.sin(up / 74) - 1

    for side, reach, high in ((-1, 40, 34), (1, 44, 40), (-1, 21, 46), (1, 18, 34)):  # fins
        foot = [
            (line(high), high + 6),
            (side * reach * 0.3, high * 0.42),
            (side * reach * 0.62, high * 0.13),
            (side * reach, 0),
        ]
        pot.c.shape([pot.at(*p) for p in [*foot, (0, 0)]], BARK[:5], 0.42 if side > 0 else 0.3, (0.004, -0.008), 0.5)
        pot.stem(foot, 1.6, 0.9, BARK, 0.2, 0.06)
    for x, up, ex, ey, r in (
        (3, 118, -62, 158, 3.4),
        (4, 128, 66, 164, 3.4),
        (3, 146, -34, 190, 2.8),
        (3, 150, 40, 196, 2.8),
    ):
        pot.stem([(x, up), ((x + ex) / 2, (up + ey) / 2 - 7), (ex, ey)], r, 1.5, BARK[:6], 0.45)
    grooved(pot, line, 178, 11, 5.0, BARK)
    ropes(pot, ((-78, 150, 52), (-52, 152, 34), (-26, 176, 40), (50, 158, 62), (80, 154, 38), (28, 178, 30)), JADE[1:4])
    tiers = [(-84, 156, 17), (-60, 164, 20), (-38, 160, 15), (56, 166, 18), (80, 160, 20), (100, 156, 13)]
    tiers += [(-46, 192, 17), (-20, 200, 20), (8, 206, 21), (36, 202, 19), (58, 194, 15), (-4, 188, 16)]
    pot.foliage(tiers[:6], JADE[:6], 501, 2.9)
    pot.foliage(tiers[6:], JADE[1:7], 502, 2.9)
    guests(pot, ((-24, 140), (30, 146)), rng)


def fig(pot: Pot, rng: random.Random) -> None:
    """The strangler: a lattice of roots grown together, more of them let down from its branches."""
    for x0, x1, sway, r in ((-20, -5, 4, 4.4), (17, 6, -5, 4.6), (-9, 3, -6, 5.0), (7, -3, 6, 4.8), (-1, 1, 3, 4.0)):
        pts = [(x0 + (x1 - x0) * (i / 12) ** 0.7 + sway * math.sin(i * 0.72 + x0), i * 9.4) for i in range(13)]
        pot.stem(pts, r, r * 0.7, OLD, 0.55)
        if pot.fine:
            pot.stem([(x + 1.2, u) for x, u in pts], 0.5, 0.4, OLD[4:5], 0)
    for x, r in ((-34, 3.0), (30, 3.2), (-14, 3.0), (20, 2.6)):
        pot.stem([(x * 0.35, 16), (x * 0.75, 5), (x, 0)], r, 1.0, OLD, 0.45)
    for ex, ey, r in ((-70, 132, 4.2), (72, 138, 4.2), (-38, 158, 3.6), (36, 162, 3.6), (0, 170, 3.4)):
        pot.stem([(0, 100), (ex * 0.45, ey - 20), (ex, ey)], r, 1.7, OLD, 0.45)
    for x, up, foot in ((-62, 128, 0), (-47, 128, 26), (58, 132, 0), (70, 134, 44), (42, 134, 62), (-78, 130, 60)):
        pts = [(x + 1.6 * math.sin(i * 0.8 + x), up - (up - foot) * i / 8) for i in range(9)]
        pot.stem(pts, 1.2, 1.9 if foot == 0 else 0.6, OLD, 0.4)
    blobs = [
        (-88, 138, 17),
        (-66, 148, 21),
        (-38, 158, 22),
        (-10, 164, 22),
        (20, 166, 23),
        (50, 158, 22),
        (76, 146, 19),
    ]
    pot.foliage(blobs, JADE[:6], 511, 3.0)
    pot.foliage([(-52, 172, 17), (-24, 184, 20), (8, 190, 21), (38, 182, 18)], JADE[1:7], 512, 3.0)
    guests(pot, ((-30, 122), (26, 118)), rng)


def lapacho(pot: Pot, rng: random.Random) -> None:
    """The one in blossom: violet and pink clouds on a trunk that has danced."""

    def line(up: float) -> float:
        return 11 * math.sin(up / 27) * (1 - up / 260)

    for side, reach in ((-1, 24), (1, 27), (-1, 13), (1, 12)):
        pot.stem([(line(14), 14), (side * reach * 0.55, 4), (side * reach, 0)], 4.0, 1.0, OLD, 0.45)
    for up, ex, ey, r in ((70, -56, 118, 3.4), (82, 58, 122, 3.6), (98, -30, 150, 3.0), (104, 34, 154, 3.0)):
        x = line(up)
        pot.stem([(x, up - 4), ((x + ex) / 2 + 3, (up + ey) / 2 - 7), (ex, ey)], r, 1.5, OLD, 0.45)
    grooved(pot, line, 132, 8.5, 4.2, OLD)
    petals = rgb("3a1c62", "6a3498", "a45cc8", "dc8ce4", "f8bcf0", "ffe6fa")
    low = [(-78, 116, 15), (-56, 124, 19), (-32, 118, 14), (40, 122, 15), (62, 128, 19), (84, 120, 14)]
    high = [(-44, 152, 17), (-18, 162, 20), (10, 168, 21), (36, 160, 18), (56, 150, 13), (-2, 146, 15)]
    pot.foliage(low, petals, 521, 2.7)
    pot.foliage(high, petals, 522, 2.7)
    pot.foliage([(-20, 180, 9), (16, 186, 9)], petals[1:], 523, 2.7)
    ropes(pot, ((-66, 112, 34), (-40, 110, 20), (52, 114, 42), (74, 112, 26)), JADE[1:4])


def treefern(pot: Pot, rng: random.Random) -> None:
    """A crown of fronds on a shaggy stem; stands where there is no room for a giant."""

    def line(up: float) -> float:
        return 6 * math.sin(up / 40)

    tall = 58.0
    pot.stem([(line(tall * k / 8), tall * k / 8) for k in range(9)], 4.2, 3.0, OLD, 0.4)
    for k in range(20 if pot.fine else 9):  # scars of old leaves
        up = tall * (k + 0.5) / (20 if pot.fine else 9)
        side = 1 if k % 2 else -1
        pot.leaf(line(up) + side * 1.6, up, side * 0.6, 4.4, 1.1, OLD, 0.5 + 0.1 * side)
    x, up = line(tall), tall
    for a in fan(13, 1.75):
        long = 62 * (1.04 - 0.14 * abs(a)) * rng.uniform(0.92, 1.05)
        pts = curve(x + a * 1.5, up, a * 0.72, long, a * 0.86, 20)
        frond(pot, pts, 11.0, JADE if abs(a) > 0.9 else LIME, 0.36 - 0.06 * abs(a) + (0.03 if a > 0 else 0), 1.0)
    for side in (-1, 1):
        stalk = curve(x + side, up, side * 0.15, 20, side * 0.3, 6)
        sx, su = stalk[-1]
        curl = [
            (sx + side * (1 - math.cos(q * 0.8)) * (3.4 - q * 0.25), su + math.sin(q * 0.8) * (3.4 - q * 0.25))
            for q in range(9)
        ]
        pot.stem([*stalk, *curl[1:]], 1.3, 0.7, LIME[1:6], 0.4)


def travellers(pot: Pot, rng: random.Random) -> None:
    """The traveller's palm: all its leaves in one plane, a fan as wide as the sun."""
    pot.stem([(0, 0), (0.6, 20), (0, 44)], 5.6, 4.2, OLD, 0.4)
    if pot.fine:
        for up in range(5, 42, 5):
            pot.stem([(-4.6, up), (0, up - 1.6), (4.6, up)], 0.5, 0.5, OLD[:1], 0)
    angles = [(k - 6) * 0.235 for k in range(13)]
    for k in sorted(range(13), key=lambda k: -abs(k - 6)):
        a = angles[k]
        stalk = curve(a * 3.5, 42, a, 44, a * 0.08, 5)
        pot.stem(stalk, 2.1, 1.2, LIME[:5], 0.45, -0.04)
        rib = curve(*stalk[-1], a, 66 * rng.uniform(0.94, 1.04), a * 0.42 + rng.uniform(-0.08, 0.08), 12)
        tears = tuple(rng.uniform(0.2, 0.92) for _ in range(3))
        fold = (1.0, 0.7) if a < 0 else (0.7, 1.0)
        leaf(
            pot, rib, 9.5, LIME if abs(k - 6) < 4 else JADE, 0.4 - 0.05 * abs(a), "paddle", tears, 0.85, 0.018, 7, fold
        )
    for a in (-0.5, 0.45):  # its flowers, boats of blue and gold
        x, up = a * 14, 50
        pot.leaf(x, up, a * 1.6, 17, 3.0, WINE, 0.5)
        for j in range(3):
            pot.leaf(x + a * j * 5, up + j * 3, a * 0.7, 9, 1.4, GOLD if j % 2 else BLUE, 0.55)


GIANTS: dict[str, Callable[[Pot, random.Random], None]] = {
    f.__name__: f for f in (kapok, fig, lapacho, treefern, travellers)
}


def giant(name: str, variant: int) -> Draw:
    def draw(scale: float) -> Image.Image:
        pot = Pot(scale, "giant")
        GIANTS[name](pot, random.Random(500 + variant))
        return pot.image()

    return draw


# --- between the big ones -------------------------------------------------------------


def sprig(variant: int) -> Draw:
    """What fills the moss between the plants: seedlings, grass, clover, small lights."""

    def blades(pot: Pot, rng: random.Random, tall: float, count: int, ramp: Ramp) -> None:
        for a in fan(count, 0.95):
            pts = curve(a * 7, 0, a * 0.55, tall * rng.uniform(0.7, 1.05) * (1.1 - 0.4 * abs(a)), a * 1.1, 7)
            pot.stem(pts, 1.25, 0.45, ramp[:5], 0.4, -0.02)
            pot.stem(pts[3:], 0.55, 0.4, ramp, 0, 0.2)

    def draw(scale: float) -> Image.Image:
        pot = Pot(scale, "sprig")
        rng = random.Random(600 + variant)
        kind = variant % 10
        if kind == 0:  # a young fern
            for a in fan(5, 1.15):
                frond(pot, curve(a * 1.2, 0, a * 0.7, 21 * (1.05 - 0.2 * abs(a)), a * 1.1, 9), 5.4, JADE, 0.42, 0.85)
        elif kind == 1:
            blades(pot, rng, 20, 9, JADE)
        elif kind == 2:  # clover, each leaf in three
            for x, up in ((-10, 9), (-5, 13), (0, 10), (5, 15), (10, 9)):
                pot.stem([(x * 0.7, 0), (x, up)], 0.6, 0.5, JADE[1:5], 0.3)
                for a in (-1.5, 0, 1.5):
                    pot.leaf(x, up, a, 4.6, 2.2, LIME if x else JADE, 0.52 + 0.05 * a)
        elif kind == 3:  # seedlings with two hearts
            for x, up, s in ((-7, 10, 1.0), (4, 15, 1.2), (11, 7, 0.8)):
                pot.stem([(x, 0), (x, up)], 0.8, 0.6, JADE[1:5], 0.3)
                for side in (-1, 1):
                    rib = curve(x, up, side * 1.0, 9 * s, side * 0.7, 4)
                    leaf(pot, rib, 3.4 * s, JADE, 0.48, "heart", veins=0, fold=(0.8, 1.0))
        elif kind == 4:  # lights in the moss
            for x, up, cap in ((-9, 7, 2.2), (-3, 12, 2.9), (3, 8, 2.2), (9, 11, 2.6)):
                pot.stem([(x * 0.9, 0), (x, up)], 0.8, 0.6, PALE, 0.35, -0.1)
                pot.stem([(x - cap, up), (x, up + cap * 0.6), (x + cap, up)], 0.8, 0.8, GLOW, 0.4, 0.05)
                pot.stem([(x - cap * 0.5, up + 0.7), (x + cap * 0.5, up + 0.8)], cap * 0.42, cap * 0.42, GLOW, 0, 0.16)
        elif kind == 5:  # grass with stars in it
            blades(pot, rng, 17, 8, LIME)
            for x, up in ((-8, 14), (1, 19), (8, 13)):
                pot.stem([(x * 0.6, 0), (x, up)], 0.5, 0.45, JADE[1:5], 0)
                blossom(pot, x, up, 3.0, WHITE, rng.uniform(-0.4, 0.4))
        elif kind == 6:  # rolled up ferns
            for x, tall, side in ((-7, 13, -1), (-1, 19, 1), (6, 15, 1), (11, 9, -1)):
                stalk = curve(x, 0, 0.0, tall, side * 0.2, 5)
                sx, up = stalk[-1]
                curl = [
                    (sx + side * (1 - math.cos(q * 0.8)) * (2.7 - q * 0.2), up + math.sin(q * 0.8) * (2.7 - q * 0.2))
                    for q in range(9)
                ]
                pot.stem([*stalk, *curl[1:]], 1.0, 0.6, LIME[1:6], 0.4, 0.05)
        elif kind == 7:
            for a in fan(5, 1.2):
                rib = curve(a, 0, a * 0.8, 12, a * 0.8, 6)
                leaf(pot, rib, 1.9, TEAL, 0.46, "strap", veins=0, fold=(0.8, 1.0))
            stalk = curve(0, 0, 0.1, 22, 0.9, 8)
            pot.stem(stalk, 0.7, 0.5, JADE[1:5], 0.3)
            for i, size in ((5, 3.4), (6, 3.0), (8, 2.4)):
                blossom(pot, stalk[i][0], stalk[i][1], size, PINK if variant < 10 else VIOLET, 0.2)
        elif kind == 8:  # broad leaves flat on the ground
            for a in fan(6, 1.5):
                rib = curve(a * 1.5, 0.5, a * 0.85, 14 * (0.75 + 0.25 * abs(a)), a * 0.5, 5)
                leaf(pot, rib, 3.4, TEAL, 0.46 - 0.05 * abs(a), "lance", veins=0, fold=(0.75, 1.0), vein=PALE)
        else:
            blades(pot, rng, 13, 7, TEAL)
            for x in (-9, 8):
                pot.foliage([(x, 2, 4.2)], JADE[1:7], 610 + variant, 1.7)
        return pot.image()

    return draw


def climber(length: int, dense: bool, variant: int) -> Draw:
    """What climbs down a wall to its left: hearts that lie over each other like scales."""

    def draw(scale: float) -> Image.Image:
        pot = Pot(scale, "ivy", hang=True)
        rng = random.Random(700 + variant)
        n = length * 2.0
        stem = [(2.4 + 1.6 * math.sin(i * 0.8 + variant), n * i / 14 - 1) for i in range(15)]
        pot.stem(stem, 1.2, 0.7, JADE[1:4], 0.3, -0.1)
        count = round(n / (5.2 if dense else 7.0))
        for k in reversed(range(count)):
            t = (k + 0.4) / count
            size = rng.uniform(7.5, 10.0) * (1.12 - 0.42 * t)
            side = 1 if (k + variant) % 3 else -0.4
            rib = curve(3 + side * 1.5, n * t, side * 0.95 + rng.uniform(-0.15, 0.15), size, -side * 0.7, 5)
            ramp = LIME if (k * 7 + variant) % 5 == 0 else JADE
            leaf(pot, rib, size * 0.45, ramp, 0.34 + 0.16 * rng.random(), "heart", veins=0, fold=(0.8, 1.0))
            if dense and k % 4 == 2:
                blossom(pot, 7 + rng.uniform(-1, 2), n * t + 3, 2.6, VIOLET if variant % 2 else PINK, 0.3)
        for x in (0.5, 5, 9):  # it spills out over the corner
            pot.leaf(x, -1.6, 0.2 + x * 0.09, 6.4, 2.5, JADE, 0.56 + 0.02 * x)
        return pot.image()

    return draw


# --- on the water, in the air ----------------------------------------------------------


def lily(variant: int) -> Draw:
    """A leaf as wide as a ninja is tall, its rim turned up, on the surface of a pool."""

    def draw(scale: float) -> Image.Image:
        pot = Pot(scale, "lily")
        half = (13.0, 18.0, 21.0, 15.0, 20.0)[variant]
        x0 = (-3.0, 2.0, 0.0, 4.0, -2.0)[variant]
        pot.stem([(x0 - half, -1.6), (x0, -3.0), (x0 + half, -1.6)], 1.6, 1.6, JADE[:3], 0)
        for k in range(5):  # the leaf seen from the side: a shallow bowl
            t = k / 4
            wide = half * (1.0 - 0.13 * t)
            pot.stem(
                [(x0 - wide, 0.4 - t), (x0, -0.8 - t * 0.6), (x0 + wide, 0.4 - t)], 1.1, 1.1, JADE, 0, -0.14 + 0.1 * t
            )
        pot.stem([(x0 - half, 0.6), (x0 - half - 0.4, 3.0)], 1.0, 0.8, LIME, 0.2)
        pot.stem([(x0 + half, 0.6), (x0 + half + 0.4, 3.0)], 1.0, 0.8, WINE[1:], 0.2)
        if pot.fine:
            for a in (-0.7, -0.35, 0.3, 0.65):
                pot.stem([(x0, 0.6), (x0 + half * a, -0.6)], 0.45, 0.4, LIME, 0, 0.1)
        if variant in (1, 2, 4):  # its flower opens above it
            petals = {1: WHITE, 2: PINK, 4: VIOLET}[variant]
            x, up, r = x0 + (4 if variant == 1 else -3), 2.5, 9.0 if variant == 2 else 7.5
            pot.stem([(x, 0), (x, up)], 0.9, 0.8, JADE[1:5], 0.2)
            for a in fan(7, 1.35):
                pot.leaf(x + a, up, a, r * (1 - 0.12 * abs(a)), r * 0.24, petals, 0.5 - 0.08 * abs(a))
            for a in fan(3, 0.45):
                pot.leaf(x, up, a, r * 0.66, r * 0.2, petals, 0.68)
            pot.dot(x, up + 1.4, 1.3, GOLD, 0.2, 0.1)
        elif variant == 3:  # a bud
            pot.leaf(x0 + 2, 0.5, 0.1, 9, 2.4, PINK, 0.4)
            pot.leaf(x0 + 1, 0.5, -0.2, 6, 1.4, JADE, 0.5)
        return pot.image()

    return draw


MORPHO = rgb("101c5c", "1c44b0", "2c80ec", "5cc0ff", "b8f0ff", "f4ffff")


def butterfly(kind: int, pose: int) -> Draw:
    """Seen from behind, `pose` 0: wings folded over its back, to 3: spread wide."""
    ramp = (MORPHO, GOLD, WHITE)[kind]
    fore = ((0, 1), (0.42, 7.6), (0.86, 10.2), (1, 8.4), (0.88, 3.2), (0.4, 0.4))
    hind = ((0, 1), (0.62, 0.8), (0.82, -1.8), (0.62, -5.4), (0.34, -6.4), (0.08, -2.4))

    def draw(scale: float) -> Image.Image:
        pot = Pot(scale, "wings")
        edge = rgb("141230", "2c2650")
        span = (3.0, 6.2, 9.4, 11.6)[pose]
        for side in (-1, 1):
            tone = 0.5 if side < 0 else 0.68
            for wing, dark in ((hind, 0.12), (fore, 0.0)):
                out = [pot.at(side * (x * span + 0.9 * (x > 0.2)), up + (0.9 if up > 2 else -0.8)) for x, up in wing]
                pot.c.shape(out, edge, 0.4)
                pot.c.shape([pot.at(side * x * span, up) for x, up in wing], ramp, tone - dark, (0, -0.02))
            if pot.fine and pose:
                pot.stem([(side * 0.5, 1), (side * span * 0.62, 6.6)], 0.45, 0.4, edge, 0)
                pot.dot(side * span * 0.86, 7.6, 0.6, WHITE[2:], 0)
        pot.stem([(0, -3.6), (0, 0), (0, 3.4)], 0.6, 0.95, edge, 0)
        if pot.fine:
            for side in (-1, 1):
                pot.stem([(side * 0.4, 3.6), (side * 2.0, 7.2)], 0.4, 0.36, edge, 0)
        return pot.image()

    return draw


MACAW = rgb("12407c", "1c70c4", "38a8f0", "90dcff")


def parrot(kind: int, pose: int) -> Draw:
    """`pose` 0: sitting; 1 to 3: wings up, level, down. It looks to the right."""
    coat, belly = (JADE[1:6], LIME[2:]) if kind == 0 else (MACAW, GOLD[1:5])

    def draw(scale: float) -> Image.Image:
        pot = Pot(scale, "wings")
        if pose == 0:
            pot.stem([(-1, 1), (-3.4, -5), (-4.6, -11)], 1.9, 0.7, coat, 0.3, -0.1)  # the long tail
            pot.stem([(-1.4, 1.4), (0.4, 7), (1.2, 10.5)], 3.0, 2.6, belly, 0.35)
            pot.stem([(-2.6, 0.4), (-1.5, 6), (0.2, 10)], 2.3, 1.9, coat, 0.4, -0.02)
            x, up = 1.9, 12.8
        else:
            pot.stem([(-3, 0), (-9, -1.6), (-16, -2.4)], 2.0, 0.6, coat, 0.3, -0.1)
            swing = (0.35, 1.35, 2.5)[pose - 1]
            for far, ramp in ((True, coat[:4]), (False, coat)):  # the wing beyond, the wing before
                a = -swing * (0.86 if far else 1.0) + (0.32 if far else 0.0)
                for k, long in enumerate((12.5, 11.5, 9.5, 7.5)):
                    pot.leaf(0.5 - k * 1.3, 0.6, a - 0.2 * k, long, 2.0, ramp, (0.36 if far else 0.56) - 0.05 * k)
                if far:
                    pot.stem([(-3, -0.4), (1, 0.2), (4.5, 1.2)], 2.6, 2.4, belly, 0.35)
            x, up = 6.2, 2.0
        pot.dot(x, up, 2.7, coat, 0.35, 0.04)
        pot.dot(x + 1.0, up + 0.1, 1.2, WHITE, 0, 0.1)
        pot.dot(x + 1.2, up + 0.3, 0.55, rgb("141020"), 0)
        pot.stem(
            [(x + 2.2, up + 0.4), (x + 3.7, up - 0.4), (x + 3.5, up - 1.9)],
            1.2,
            0.6,
            rgb("1c1626", "3c3448", "6c6478"),
            0.3,
        )
        return pot.image()

    return draw
