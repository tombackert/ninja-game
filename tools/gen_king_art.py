"""Pixel art of the Stone King (scripts/guardians/king.py).

A king cut out of a mountain of red granite, so large that the hall shows only his
chest, his head and his hands. Whoever carved him dressed him well: a collar of lapis
and gold, a braided beard, rings, a crown that is a size too large. The Red Clan's seal
sticks on his brow.

He is put together in the fight, piece by piece:

    king_warden[_rage|_free]/<mood>   the head without its crown, 72x88, its middle at (36, 50)
    king_body/<look>                  chest and shoulders down to the sill, 168x56
    king_hand[_rage]/<pose>           a hand, 64x56, the left one; its foot on the bottom row
                                      (grip, fist, blade, trap, shut, hold)
    king_arm/<look>                   a stone of his arm, 28x22: dull, and lit: a step
    king_crown/<turn>                 his crown: on his head (0), rolling, flying
    dune, king_mound, king_grip       sand that runs, sand around a stuck fist, his gold light

Usage:
    python tools/gen_king_art.py [--preview /path/to/montage.png]
"""

from __future__ import annotations

import argparse
import math
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools.art_canvas import HIGH, Canvas, noise, rgb, save  # noqa: E402

GRANITE = rgb("36172a", "5c2a38", "8a4646", "b46c5a", "d89a78", "f6ccA0")
FAR = rgb("2c1428", "4a2434", "6e383e", "90544c", "b07862")
RAGE = rgb("2c0c2c", "561634", "8c2a3c", "c44c44", "f08458", "ffd08c")
RAGE_FAR = rgb("220a28", "42122e", "6a2238", "98383e", "c46048")
GOLD = rgb("6c3c1c", "aa6e24", "e2aa3c", "ffd870", "fff6c4")
LAPIS = rgb("14204c", "20387c", "3460b0", "609cdc", "b4e0f8")
CORAL = rgb("8c2838", "cc4c44", "f48c64", "ffc8a0")
PAPER = rgb("b8b0b8", "dcd6d4", "f6f2ea", "ffffff")
SAND = rgb("a46c44", "c89460", "e4b87c", "f8dca0", "fff4cc")
INK = (34, 10, 28)
SEAL = (168, 28, 44)

LOOKS = {
    "king_warden": dict(stone=GRANITE, far=FAR, eye=(255, 226, 120), seal=True),
    "king_warden_rage": dict(stone=RAGE, far=RAGE_FAR, eye=(176, 246, 255), seal=True),
    "king_warden_free": dict(stone=GRANITE, far=FAR, eye=(255, 246, 214), seal=False),
}

HEAD_W, HEAD_H, HX, HY = 72, 88, 36, 50
BODY_W, BODY_H = 168, 56
HAND_W, HAND_H = 64, 56
ARM_W, ARM_H = 28, 22


def chips(cv: Canvas, mask: np.ndarray, ramp, seed: int, share: float = 0.12) -> None:
    """Worn stone: small pits and bright nicks."""
    n = noise(cv.x * 0.45, cv.y * 0.45, seed)
    cv.blend(mask & (n > 1 - share), ramp[0], 0.22)
    cv.blend(mask & (n < share * 0.5), ramp[-1], 0.2)


def crack(cv: Canvas, points, mask: np.ndarray | None = None, wide: float = 0.6) -> None:
    """A dark line with a lit edge below it."""
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        vx, vy = bx - ax, by - ay
        t = np.clip(((cv.x - ax) * vx + (cv.y - ay) * vy) / (vx * vx + vy * vy + 1e-9), 0, 1)
        for drop, color, k in ((0.9, (255, 220, 180), 0.22), (0.0, INK, 0.66)):
            m = np.hypot(cv.x - ax - vx * t, cv.y - ay - vy * t - drop) < wide
            cv.blend(m if mask is None else m & mask, color, k)


def slab(cv: Canvas, corners, ramp, tone, contact: float = 0.5, lean: float = 0.004) -> np.ndarray:
    """A cut face of stone: one tone that falls off a little downward, a lit upper edge."""
    m = cv.poly(corners)
    top = min(y for _, y in corners)
    left = min(x for x, _ in corners)
    cv.put(m, ramp, tone - 0.006 * (cv.y - top) + lean * (cv.x - left), contact)
    cv.blend(cv.edge(m, 0, -1), ramp[-1], 0.5)
    cv.blend(cv.edge(m, 0, 1), INK, 0.34)
    return m


# --- the head ------------------------------------------------------------------------------
def head(cv: Canvas, look: dict, mood: str, step: int) -> None:
    """`mood`: guard (asleep), idle, strain (he pulls), roar, aim, hurt, dizzy, bow."""
    x, y, ramp, far = HX, HY, look["stone"], look["far"]
    # Ears: blocks with a gold ring each
    for s in (-1, 1):
        ear = [(x + s * 17, y - 9), (x + s * 26, y - 11), (x + s * 27, y + 4), (x + s * 20, y + 9)]
        slab(cv, ear, far if s < 0 else ramp, 0.5, 0.5)
        cv.blend(cv.disc(x + s * 22, y - 3, 2.4, 4.4), INK, 0.4)
        d = np.hypot(cv.x - x - s * 24, cv.y - y - 12)
        cv.put((d < 4.4) & (d > 2.3), GOLD, 0.66 - 0.05 * (cv.y - y - 12), 0.5)
    # The braided beard, behind the chin
    jaw = {"roar": 5, "hurt": 3, "strain": 1}.get(mood, 0)
    for k in range(5):
        top = y + 20 + jaw + k * 3.4
        half = 6.6 - k * 0.8
        m = cv.put(cv.box(x - half, top, 2 * half, 3.5), LAPIS if k % 2 else GOLD, 0.72 - 0.05 * (cv.x - x) * -0.4
                   - 0.1 * (cv.y - top), 0.5)  # fmt: skip
        cv.blend(m & (np.mod(cv.x - x + 40 + (cv.y - top) * (1 if k % 2 else -1), 3.2) < 0.7), INK, 0.4)
    cv.ball(x, y + 38 + jaw, 2.4, 2, GOLD, 0.4)
    # The skull: brow plane, cheeks, chin
    skull = [(x - 20, y - 24), (x + 20, y - 24), (x + 21.5, y - 6), (x + 18, y + 12), (x + 10, y + 22 + jaw),
             (x - 10, y + 22 + jaw), (x - 18, y + 12), (x - 21.5, y - 6)]  # fmt: skip
    m = cv.poly(skull)
    u = (cv.x - x) / 21
    cv.put(m, ramp, 0.58 + 0.07 * u - 0.2 * np.abs(u) ** 3 - 0.006 * (cv.y - y), 0.6)
    chips(cv, m, ramp, 5, 0.1)
    cheek = [(x + 21, y - 4), (x + 17, y + 12), (x + 9, y + 21 + jaw), (x + 12, y + 6)]
    cv.put(cv.poly(cheek) & m, ramp, 0.52)
    cheek = [(x - 21, y - 4), (x - 17, y + 12), (x - 9, y + 21 + jaw), (x - 12, y + 6)]
    cv.put(cv.poly(cheek) & m, ramp, 0.36)
    for s in (-1, 1):  # cheekbones
        bone = [(x + s * 6, y + 3.4), (x + s * 19, y - 0.4), (x + s * 19.4, y + 3), (x + s * 9, y + 7.6)]
        slab(cv, bone, ramp, 0.68 if s > 0 else 0.56, 0.0)
    # Eyes, deep under a heavy brow
    shut = mood in ("guard", "bow")
    for s in (-1, 1):
        ex, ey = x + s * 10.4, y - 3.2
        cv.put(cv.poly([(ex - 7, ey - 4), (ex + 7, ey - 4), (ex + 6, ey + 4), (ex - 6, ey + 4)]), [INK, ramp[0]], 0.4)
        if shut:
            lid = cv.poly([(ex - 6, ey - 4), (ex + 6, ey - 4), (ex + 5.4, ey + 2.6), (ex - 5.4, ey + 2.6)])
            cv.put(lid, ramp, 0.56 - 0.05 * (cv.y - ey))
            cv.blend(lid & (cv.y > ey + 1.6), INK, 0.6)
        elif mood in ("hurt", "strain"):
            squeeze = ((ex - s * 4.8, ey - 2), (ex + s * 3, ey + 0.6), (ex - s * 4.8, ey + 2.6))
            cv.limb(squeeze, (0.9, 1.1, 0.9), [look["eye"]], 0.0)
        elif mood == "dizzy":
            r = np.hypot(cv.x - ex, cv.y - ey)
            a = np.arctan2(cv.y - ey, cv.x - ex)
            cv.flat((r < 4) & (np.mod(r * 0.5 - a / math.tau + step * 0.25, 1) < 0.5), look["eye"])
        else:
            big = 1.3 if mood in ("roar", "aim") else 1.0
            cv.flat(cv.disc(ex, ey + 0.4, 5.2, 2.4 * big), look["eye"])
            cv.flat(cv.disc(ex, ey + 0.4, 2.0, 2.0 * big), (255, 255, 250))
            cv.flat(cv.disc(ex, ey + 0.5, 1.0, 1.5), INK)
        tilt = {"guard": 0.0, "bow": -1.0, "hurt": -2.0, "dizzy": -2.0}.get(mood, 2.4)
        brow = [(x + s * 1.6, y - 8.6 + tilt), (x + s * 20, y - 13 - tilt * 0.3), (x + s * 20.6, y - 8.6 - tilt * 0.3),
                (x + s * 2, y - 3.4 + tilt)]  # fmt: skip
        slab(cv, brow, ramp, 0.8 if s > 0 else 0.7, 0.6)
    # Nose: a wedge, its left side in shade
    slab(cv, [(x - 2.4, y - 6), (x + 2.4, y - 6), (x + 5, y + 7.4), (x, y + 9)], ramp, 0.84, 0.5)
    cv.put(cv.poly([(x - 2.4, y - 6), (x, y - 6), (x, y + 9), (x - 5, y + 7.4)]), ramp, 0.5)
    cv.blend(cv.box(x - 4.4, y + 7.4, 9, 1.4), INK, 0.5)
    # Mouth
    wide = {"roar": 6.4, "hurt": 3.8, "dizzy": 3.0, "strain": 2.6}.get(mood, 0.9)
    my = y + 12.4 + wide * 0.34
    bend = {"bow": 0.02, "guard": 0.0, "dizzy": -0.01}.get(mood, -0.03)
    gap = np.abs(cv.y - my + bend * (cv.x - x) ** 2)
    lips = (np.abs(cv.x - x) < 10) & (gap < wide + 1.6)
    cv.put(lips, ramp, 0.74 - 0.04 * (cv.y - my), 0.3)
    hole = (np.abs(cv.x - x) < 8.6) & (gap < wide)
    cv.put(hole, [INK, (86, 20, 40)], 0.35 + 0.08 * (cv.y - my))
    if wide > 2:
        cv.put(hole & (gap > wide - 1.7) & (np.mod(cv.x - x + 40.6, 4) > 0.7), SAND, 0.86)
    # Cracks that time has left, and sand that runs out of one of them
    crack(cv, ((x + 20, y - 15), (x + 14, y - 12), (x + 15, y - 7)), m)
    crack(cv, ((x - 19, y + 2), (x - 14, y + 8), (x - 15.6, y + 14), (x - 11, y + 18)), m)
    if mood in ("hurt", "dizzy", "strain"):
        crack(cv, ((x - 6, y - 22), (x - 9, y - 16), (x - 4, y - 12)), m, 0.8)
        crack(cv, ((x + 8, y - 23), (x + 5, y - 18), (x + 10, y - 13)), m, 0.7)
    # The seal
    if look["seal"]:
        sway = (0.6, 1.2, 0.2, -0.5)[step % 4]
        p = cv.poly([(x - 4, y - 22), (x + 4, y - 22), (x + 4 + sway, y - 7.4), (x - 4 + sway, y - 7.4)])
        cv.put(p, PAPER, 0.84 - 0.022 * (cv.y - y + 22), 0.7)
        for k, half in enumerate((2.6, 1.7, 2.6)):
            cv.flat(p & (np.abs(cv.x - x - sway * 0.5) < half) & (np.abs(cv.y - y + 19 - k * 3.6) < 0.7), SEAL)
        cv.flat(p & (np.abs(cv.x - x - sway * 0.5) < 0.7) & (cv.y < y - 9), SEAL)
    cv.rim(INK, 0.55)


CROWN_W, CROWN_H = 64, 40


def crown(cv: Canvas, turn: int) -> None:
    """On his head (0); as it rolls and flies it turns about its upright axis (1 to 4)."""
    x, base = CROWN_W / 2, 33.0
    half = 23.0
    deep = 4.6 if turn else 2.6  # how much of its ring is seen from above
    back = [(-0.72, 9), (-0.24, 13), (0.24, 13), (0.72, 9)]
    for k, h in back:  # the points at the back
        px = x + k * half
        cv.put(cv.poly([(px - 5, base - 8), (px, base - 9 - h), (px + 5, base - 8)]), GOLD[:3], 0.5, 0.3)
    inner = np.hypot((cv.x - x) / half, (cv.y - base + 9) / deep) < 1
    cv.put(inner, GOLD[:2], 0.3)
    u = np.clip((cv.x - x) / half, -1, 1)
    bow = deep * np.sqrt(1 - u * u)
    band = (np.abs(cv.x - x) < half) & (cv.y > base - 9 + bow) & (cv.y < base + bow)
    n, shift = 5, turn * 0.25
    at = (np.arcsin(u) / math.pi + 0.5) * n + shift  # round the ring
    peak = np.abs(np.mod(at, 1) - 0.5) * 2  # 0 at the middle of a point
    high = 17 * (1 - peak) * (0.66 + 0.34 * np.sqrt(1 - u * u))
    points = (np.abs(cv.x - x) < half) & (cv.y > base - 9 + bow - high) & (cv.y <= base - 8 + bow)
    light = 0.62 + 0.2 * u - 0.24 * np.abs(u) ** 4
    cv.put(points, GOLD, light + 0.02 * (base - 9 - cv.y) + 0.05, 0.5)
    cv.put(band, GOLD, light - 0.03 * (cv.y - base + 5) * 1.2, 0.5)
    cv.blend(band & (np.abs(cv.y - base + 8.2 - bow) < 0.6), GOLD[-1], 0.7)
    cv.blend(band & (np.abs(cv.y - base + 1.2 - bow) < 0.6), GOLD[0], 0.6)
    for k in range(-1, n + 1):  # a stone under every point, a ball on its tip
        v = (k + 0.5 - shift) / n - 0.5
        if abs(v) < 0.47:
            a = v * math.pi
            px, w = x + math.sin(a) * half, math.cos(a)
            drop = deep * w
            cv.ball(px, base - 4.4 + drop, 2.9 * w + 0.4, 2.7, LAPIS if k % 2 else CORAL, 0.5)
            cv.ball(px, base - 9 + drop - 17 * (0.66 + 0.34 * w), 1.5 * w + 0.5, 1.7, GOLD, 0.3, 0.15)
    cv.rim(INK, 0.5)


# --- chest and shoulders ----------------------------------------------------------------------
def body(cv: Canvas, look: dict) -> None:
    """His shoulders are flat on top, 84 px over the hall's floor: a ninja can stand on them."""
    x, ramp, far = BODY_W / 2, look["stone"], look["far"]
    chest = [(x - 46, 12), (x + 46, 12), (x + 40, 58), (x - 40, 58)]
    m = cv.poly(chest)
    u = (cv.x - x) / 46
    cv.put(m, ramp, 0.5 + 0.06 * u - 0.16 * np.abs(u) ** 2 - 0.004 * cv.y)
    chips(cv, m, ramp, 8)
    for s in (-1, 1):  # breast plates
        plate = [(x + s * 2, 30), (x + s * 38, 24), (x + s * 35, 46), (x + s * 4, 50)]
        slab(cv, plate, ramp, 0.56 if s > 0 else 0.46, 0.4)
    slab(cv, [(x - 13, 2), (x + 13, 2), (x + 17, 18), (x - 17, 18)], far, 0.5, 0.3)  # the neck
    # Shoulders: great blocks with a band of gold
    for s in (-1, 1):
        cx = x + s * 56
        block = [(cx - 25, 8), (cx - 21, 4), (cx + 21, 4), (cx + 25, 8), (cx + 24, 30), (cx + 16, 38), (cx - 16, 38),
                 (cx - 24, 30)]  # fmt: skip
        b = cv.poly(block)
        v = (cv.x - cx) / 25
        cv.put(b, ramp, 0.66 + 0.06 * v - 0.014 * (cv.y - 4) - 0.1 * np.abs(v) ** 3, 0.6)
        chips(cv, b, ramp, 12 + s)
        cv.blend(b & (cv.y < 6), ramp[-1], 0.6)
        band = b & (cv.y > 23) & (cv.y < 31)
        cv.put(band, GOLD, 0.66 + 0.08 * v - 0.05 * (cv.y - 27))
        cv.put(band & (np.abs(cv.y - 27) < 2.4) & (np.mod(cv.x - cx + 64, 8) < 5), LAPIS, 0.7 - 0.08 * (cv.y - 27))
        crack(cv, ((cx + s * 9, 5), (cx + s * 5, 11), (cx + s * 11, 15), (cx + s * 8, 21)), b)
    # The collar: rows of lapis, gold and coral, drop by drop
    d = np.hypot((cv.x - x) / 1.5, cv.y + 3)
    a = np.arctan2(cv.y + 3, (cv.x - x) / 1.5)
    below = cv.y > 9
    for r0, r1, colors, n in ((15, 20, GOLD, 0), (20, 25.5, LAPIS, 30), (25.5, 28, GOLD, 0), (28, 33, CORAL, 34),
                              (33, 35, GOLD, 0)):  # fmt: skip
        ring = (d >= r0) & (d < r1) & below & (np.abs(cv.x - x) < 47)
        cv.put(ring, colors, 0.74 - 0.05 * (d - r0) + 0.004 * (cv.x - x), 0.3 if r0 == 33 else 0.0)
        if n:
            cv.blend(ring & (np.mod(a / math.pi * n, 1) < 0.2), INK, 0.5)
    cv.ball(x, 37, 6.4, 6.0, GOLD, 0.6)
    cv.ball(x, 37, 4, 3.8, LAPIS, 0.4)
    cv.rim(INK, 0.5)


# --- hands ------------------------------------------------------------------------------------
def finger(cv: Canvas, points, wide: float, ramp, ring=None, bias: float = 0.0) -> None:
    """Stone joints in a row, the last a little thinner; `ring` names the joint that wears gold."""
    for k, (a, b) in enumerate(zip(points, points[1:])):
        r = wide * (1 - 0.09 * k)
        cv.limb((a, b), (r, r * 0.94), ramp, 0.55, bias + 0.05 - 0.04 * k)
        if ring == k:
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            dx, dy = b[0] - a[0], b[1] - a[1]
            n = math.hypot(dx, dy) + 1e-6
            cv.limb(((mx - dx / n, my - dy / n), (mx + dx / n, my + dy / n)), (r + 0.7, r + 0.7), GOLD, 0.4, 0.08)


def cuff(cv: Canvas, x: float, y: float, half: float, high: float) -> None:
    """His bracelet."""
    m = cv.box(x - half, y, 2 * half, high)
    u = (cv.x - x) / half
    cv.put(m, GOLD, 0.66 + 0.12 * u - 0.24 * np.abs(u) ** 3 - 0.05 * (cv.y - y), 0.55)
    cv.put(m & (np.abs(cv.y - y - high / 2) < high * 0.24) & (np.mod(cv.x - x + 60, 7) < 4.4), LAPIS, 0.66)


def hand(cv: Canvas, pose: str, ramp, far) -> None:
    """The left hand as the ninja sees it; its foot is on the bottom row."""
    x, g = HAND_W / 2, float(HAND_H)
    if pose == "fist":  # falls with the knuckles ahead
        cuff(cv, x, g - 47, 15, 8)
        block = [(x - 18, g - 40), (x + 18, g - 40), (x + 23, g - 30), (x + 22, g - 10), (x - 22, g - 10),
                 (x - 23, g - 30)]  # fmt: skip
        m = cv.poly(block)
        cv.put(m, ramp, 0.7 - 0.011 * (cv.y - g + 40) + 0.005 * (cv.x - x), 0.6)
        chips(cv, m, ramp, 21)
        cv.blend(m & (cv.y < g - 38.4), ramp[-1], 0.55)
        crack(cv, ((x + 12, g - 39), (x + 8, g - 33), (x + 13, g - 28)), m)
        for k in range(4):
            fx = x - 16.4 + k * 10.9
            finger(cv, ((fx, g - 17), (fx, g - 6)), 5.5, ramp, 0 if k == 2 else None, 0.03 * k)
            cv.ball(fx, g - 18, 5.2, 4.2, ramp, 0.3, 0.16)
        finger(cv, ((x + 23, g - 26), (x + 18, g - 15), (x + 8, g - 13.4)), 4.8, ramp, None, 0.1)
    elif pose == "grip":  # lies on the sill, the fingers over its edge
        cuff(cv, x, g - 46, 14, 8)
        m = cv.poly([(x - 15, g - 39), (x + 15, g - 39), (x + 21, g - 24), (x - 21, g - 24)])
        cv.put(m, ramp, 0.74 - 0.012 * (cv.y - g + 39) + 0.004 * (cv.x - x), 0.6)
        chips(cv, m, ramp, 23)
        for k in range(4):
            fx = x - 16 + k * 10.6
            long = (14, 17, 16, 12)[k]
            finger(cv, ((fx * 0.94 + x * 0.06, g - 25), (fx, g - 25 + long * 0.6), (fx, g - 23 + long)), 5.1, ramp,
                   1 if k == 1 else None, 0.02 * k)  # fmt: skip
        finger(cv, ((x + 20, g - 30), (x + 27, g - 22), (x + 27, g - 14)), 4.4, far)
    elif pose == "blade":  # upright on its edge: it wipes the floor toward the right
        cuff(cv, x - 15, g - 29, 7, 24)
        m = cv.poly([(x - 9, g - 30), (x + 9, g - 31), (x + 15, g - 22), (x + 14, g - 1), (x - 9, g - 1)])
        cv.put(m, ramp, 0.66 - 0.009 * (cv.y - g + 30) + 0.008 * (cv.x - x), 0.6)
        chips(cv, m, ramp, 25)
        for k in range(4):  # fingers bent ahead, one over the other
            fy = g - 27 + k * 7.4
            finger(cv, ((x + 4, fy), (x + 14, fy + 0.6), (x + 21 - k, fy + 2)), 3.9, ramp, 1 if k == 1 else None,
                   0.06 - 0.05 * k)  # fmt: skip
        finger(cv, ((x - 4, g - 30), (x + 5, g - 35), (x + 13, g - 34)), 3.7, far, None, 0.08)
    elif pose in ("trap", "shut"):  # out of the sand, palm up
        m = cv.poly([(x - 21, g - 12), (x + 21, g - 12), (x + 17, g), (x - 17, g)])
        cv.put(m, ramp, 0.5 - 0.012 * (cv.y - g + 12), 0.5)
        for s in (-1, 1):
            if pose == "trap":
                for k, (dx, tall) in enumerate(((20, 27), (11, 31))):
                    tip = (x + s * (dx - 1), g - tall)
                    finger(cv, ((x + s * (dx - 4), g - 9), (x + s * (dx + 4), g - 19), tip), 4.6, (far, ramp)[k],
                           0 if k and s > 0 else None, 0.02)  # fmt: skip
            else:
                for k, (dx, tall) in enumerate(((17, 22), (8, 27))):
                    finger(cv, ((x + s * (dx + 2), g - 9), (x + s * (dx + 2), g - 19), (x + s * (dx - 6), g - tall)),
                           5, (far, ramp)[k], 0 if k and s > 0 else None, 0.04)  # fmt: skip
    else:  # hold: thumb and finger closed on the crown's edge
        cuff(cv, x - 14, g - 30, 6, 15)
        m = cv.poly([(x - 9, g - 34), (x + 7, g - 33), (x + 10, g - 16), (x - 9, g - 13)])
        cv.put(m, ramp, 0.66 - 0.01 * (cv.y - g + 34), 0.6)
        chips(cv, m, ramp, 27)
        for k in range(3):
            fy = g - 30 + k * 6.6
            finger(cv, ((x + 4, fy), (x + 15, fy - 1), (x + 20, fy + 5)), 4.0, ramp, 0 if k == 1 else None, 0.04)
        finger(cv, ((x - 2, g - 15), (x + 8, g - 9), (x + 17, g - 12)), 3.8, far, None, 0.1)
    cv.rim(INK, 0.55)


def arm(cv: Canvas, ramp, lit: bool) -> None:
    """A stone of his arm. While a fist is stuck the stones stand still, their tops shine: steps."""
    w, h = ARM_W, ARM_H
    m = cv.poly([(4, 2), (w - 4, 2), (w - 1, 7), (w - 2, h - 5), (w - 7, h - 1), (7, h - 1), (2, h - 5), (1, 7)])
    u = (cv.x - w / 2) / (w / 2)
    cv.put(m, ramp, 0.66 + 0.06 * u - 0.024 * (cv.y - 2) - 0.1 * np.abs(u) ** 3)
    chips(cv, m, ramp, 31)
    crack(cv, ((19, 3), (17, 8), (21, 11)), m)
    band = m & (cv.y > 12) & (cv.y < 16)
    cv.put(band, GOLD, 0.6 + 0.1 * u)
    cv.blend(m & (cv.y < 3.6), ramp[-1], 0.5)
    if lit:
        cv.put(m & (cv.y < 4.6), GOLD, 1.05 - 0.14 * (cv.y - 2))
    cv.rim(INK, 0.5)


# --- sand ---------------------------------------------------------------------------------------
def dune(cv: Canvas, step: int, ramp) -> None:
    """A wave of sand, 32x20: it runs to the right, its crest curls over."""
    bob = 0.5 * math.sin(step * 1.57)
    spine = [(1, 20), (8, 16.6), (15, 10 + bob), (20.4, 5.4 + bob), (25, 5.6 + bob), (27, 9 + bob)]
    up = np.interp(cv.x, [p[0] for p in spine[:5]], [p[1] for p in spine[:5]])
    front = (
        20.6 + 1.6 * np.sin(np.clip((cv.y - 6) / 14, 0, 1) * math.pi) * -2.2 + 0.28 * np.clip(cv.y - 13, 0, 9) ** 1.3
    )
    m = (cv.y > up - 1) & (cv.x < front) & (cv.x > 1)
    cv.put(m, ramp, 0.74 - 0.05 * (cv.y - up) + 0.006 * cv.x)
    cv.blend(m & (np.mod(cv.y - up + step * 1.2, 4.4) < 1) & (cv.y > up + 2), ramp[0], 0.3)
    cv.blend(m & (cv.x > front - 2.6), ramp[0], 0.45)
    cv.limb(spine[2:], (1.6, 2.6, 2.4, 1.0), ramp, 0.4, 0.2)
    cv.limb(spine[1:5], (0.9, 1.1, 1.2, 1.0), [ramp[-1]], 0.0)
    for k in range(7):  # grains fly ahead of it
        a = k * 1.9 + step * 1.3
        cv.flat(cv.disc(22 + k * 1.3, 11 + 4 * math.sin(a) + k * 0.9, 0.9, 0.9), ramp[2 + k % 3])
    cv.rim((92, 46, 40), 0.85)


MOUND_W, MOUND_H = 72, 16


def mound(cv: Canvas, ramp) -> None:
    """Sand and broken slabs, thrown up around what is stuck in them."""
    for k, (x, lean, tall) in enumerate(((10, -5, 11), (20, -3, 7), (53, 3, 8), (62, 5, 12))):
        slab(cv, [(x - 5, 16), (x - 3 + lean, 16 - tall), (x + 4 + lean, 15 - tall), (x + 6, 16)],
             rgb("7c5638", "a67a50", "cea272", "ecca96", "fff0c4"), 0.6 + 0.06 * k, 0.5)  # fmt: skip
    line = 12 - 4.4 * np.abs(np.sin(cv.x * 0.13 + 0.5)) * np.clip(1 - ((cv.x - 36) / 36) ** 4, 0, 1)
    m = (cv.y > line) & (np.abs(cv.x - 36) < 34)
    cv.put(m, ramp, 0.84 - 0.08 * (cv.y - line))
    cv.blend(m & (cv.y - line < 1.2), ramp[-1], 0.7)
    cv.rim(ramp[0], 0.45)


def stream(cv: Canvas, step: int, ramp) -> None:
    """The floor as it flows, 64x10; it repeats."""
    line = 3 + 1.5 * np.sin(cv.x / 64 * math.tau * 2) + 0.8 * np.sin(cv.x / 64 * math.tau * 5 + step)
    m = cv.y > line
    cv.put(m, ramp, 0.8 - 0.05 * (cv.y - line))
    cv.blend(m & (np.mod(cv.x + 2.4 * cv.y + 5 * np.sin(cv.y), 16) < 2.2) & (cv.y > line + 2), ramp[0], 0.34)
    cv.blend(m & (np.mod(cv.x + 2.4 * cv.y + 8, 32) < 3) & (cv.y > line + 1), ramp[-1], 0.5)
    cv.blend(m & (cv.y - line < 1.1), ramp[-1], 0.75)


def whole(cv: Canvas) -> None:
    """All of him, for the picture of the last blow: 168x132."""
    look = LOOKS["king_warden"]
    for draw, x, y in ((lambda c: body(c, look), 0, 76), (lambda c: head(c, look, "hurt", 0), 48, 0),
                       (lambda c: crown(c, 0), 52, -1)):  # fmt: skip
        part = Canvas(BODY_W - x, 132 - min(y, 0), cv.scale)
        draw(part)
        dx, dy = round(x * cv.scale), round(y * cv.scale)
        rows = cv.alpha.shape[0] - max(dy, 0)
        on = part.alpha[max(-dy, 0) :][:rows] > 0
        cv.rgb[max(dy, 0) :, dx:][on] = part.rgb[max(-dy, 0) :][:rows][on]
        cv.alpha[max(dy, 0) :, dx:][on] = 255


SAND_RAGE = rgb("7c2430", "b8443c", "ec7c4c", "ffb86c", "ffecb0")
MOODS = {"guard": 2, "idle": 4, "strain": 2, "roar": 4, "aim": 2, "hurt": 1, "dizzy": 4, "bow": 2}
HANDS = ("fist", "grip", "blade", "trap", "shut", "hold")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="write all pictures on one sheet")
    args = ap.parse_args()
    made: list[tuple[str, int, int]] = []

    def out(path: str, w: int, h: int, draw) -> None:
        save(f"entities/boss/{path}.png", w, h, draw)
        made.append((path, w, h))

    for name, look in LOOKS.items():
        for mood, count in MOODS.items():
            for k in range(count):
                out(f"{name}/{mood}/{k}", HEAD_W, HEAD_H, lambda cv, a=look, b=mood, c=k: head(cv, a, b, c))
    out("king_warden/whole/0", BODY_W, 132, whole)
    for k, look in enumerate((LOOKS["king_warden"], LOOKS["king_warden_rage"])):
        out(f"king_body/{k}", BODY_W, BODY_H, lambda cv, a=look: body(cv, a))
        for lit in (False, True):
            out(f"king_arm/{2 * k + lit}", ARM_W, ARM_H, lambda cv, a=look, b=lit: arm(cv, a["stone"], b))
        for j, pose in enumerate(HANDS):
            out(f"king_hand/{k * len(HANDS) + j}", HAND_W, HAND_H,
                lambda cv, a=look, b=pose: hand(cv, b, a["stone"], a["far"]))  # fmt: skip
        ramp, tail = (SAND, SAND_RAGE)[k], ("", "_rage")[k]
        for step in range(4):
            out(f"dune{tail}/{step}", 32, 20, lambda cv, a=step, b=ramp: dune(cv, a, b))
            out(f"sand_stream{tail}/{step}", 64, 10, lambda cv, a=step, b=ramp: stream(cv, a, b))
    out("king_mound/0", MOUND_W, MOUND_H, lambda cv: mound(cv, SAND))
    for turn in range(5):
        out(f"king_crown/{turn}", CROWN_W, CROWN_H, lambda cv, a=turn: crown(cv, a))
    if args.preview:
        sheet = Image.new("RGB", (1640, 1900), (150, 128, 106))
        x = y = row = 8
        for path, w, h in made:
            if x + w * 2 + 8 > sheet.width:
                x, y, row = 8, y + row + 8, 0
            img = Image.open(os.path.join(HIGH, "entities/boss", path + ".png"))
            sheet.paste(img, (x, y), img)
            x, row = x + w * 2 + 8, max(row, h * 2)
        sheet.crop((0, 0, sheet.width, min(sheet.height, y + row + 8))).save(args.preview)
    print(len(made), "pictures")


if __name__ == "__main__":
    main()
