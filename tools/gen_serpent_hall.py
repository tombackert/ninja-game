"""The hall of the temple serpent (scripts/guardians/serpent.py): a temple the jungle takes back.

Faces are carved into its walls, and their open mouths are her ways in and out. The wall
behind the fight is smooth, pale stone, so that a green serpent stands out against it.

    serpent_hall   back (320x160, the wall at the back) and front (544x288: roof, walls, floor)
    hole_shade     the dark of a mouth, over the end of her body that is still in it
    pod            a flower that hangs on a thread: shut, lit, and with ghost light
    serpent_gate   a leaf of the gates

Usage:
    python tools/gen_serpent_hall.py [--preview /path/to/hall.png]
"""

from __future__ import annotations

import argparse
import math
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools.art_canvas import HIGH, NIGHT, Canvas, noise, rgb, save  # noqa: E402
from tools.gen_shadow_hall import AIR_H, AIR_W, FLOOR, HALL_H, HALL_W, LEFT, TOP, blocks  # noqa: E402

UPPER = ((56, 50), (264, 50))  # the middle of the mouths, px in the air
LOWER = ((28, 122), (292, 122))
MOUTH = 16
OPEN = (100, 8, 220, 106)  # the window: left, top, right, sill
SILL = 108

STONE = rgb("262a30", "474a4a", "6e6e62", "98947c", "c4bc98", "ece4bc")
WALL = rgb("20282c", "343e3e", "4c5850", "687264", "88907a")
SLAB = rgb("605e5c", "787468", "908a7a", "a8a08a", "c8be9e")
MOSS = rgb("12382e", "20583c", "3a8044", "68ae50", "b0dc70")
ROOT = rgb("2c2026", "4e3a34", "785c46", "a88862", "d4b88c")
GOLD = rgb("5a3420", "9a6428", "d49c3c", "f4d474", "fffac8")
RED = rgb("541828", "9c2c30", "d85c3c", "f4a05c")
HOLE = rgb("06080e", "0c1218", "141e22")
PETAL = rgb("7c2c5c", "c0508c", "ec8cb4", "ffc8d4", "fff0ec")
WARM = rgb("a84820", "ec8c2c", "ffc850", "fff0a0", "ffffe8")
GHOST = rgb("1c3c90", "2c7cd8", "5cc4fc", "b8f0ff", "f8ffff")
BUD = rgb("1c3c30", "3c6c40", "6c9850", "a8c070")


# --- what grows on it --------------------------------------------------------------------------
def tuft(cv: Canvas, x: float, y: float, rx: float, ry: float, seed: int, ramp=None, hang: float = 2.6) -> None:
    """A cushion of moss and small leaves on an edge, lit from above; it hangs down over it."""
    u = (cv.x - x) / rx
    column = np.floor(cv.x / 1.5)
    drip = noise(column, column * 0, seed) ** 2 * ry * hang * np.clip(1 - u * u, 0, 1)
    lump = noise(np.floor(cv.x / 3), column * 0, seed + 1)
    dome = ry * (0.5 + 0.6 * lump) * np.sqrt(np.clip(1 - u * u, 0, 1))
    grain = noise(cv.x / 1.5, cv.y / 1.5, seed + 2) - 0.5
    m = (np.abs(u) < 1) & (cv.y > y - dome) & (cv.y < y + ry * 0.3 + drip)
    deep = (cv.y - y + dome) / (dome + ry * 0.3 + drip + 0.1)
    cv.put(m, ramp or MOSS, 0.86 - 0.66 * deep + 0.1 * u + 0.36 * grain, 0.5)


def cushion(cv: Canvas, x: float, y: float, rx: float, ry: float, seed: int) -> None:
    """A clump of leaves in the crown of a tree."""
    dx, dy = (cv.x - x) / rx, (cv.y - y) / ry
    grain = noise(cv.x / 2.6, cv.y / 2, seed) - 0.5
    cv.put(np.hypot(dx, dy) + 0.5 * grain < 1, MOSS, 0.5 - 0.4 * dy + 0.14 * dx + 0.6 * grain, 0.5)


def worn(cv: Canvas, mask, seed: int, cracks=()) -> None:
    """Rain and roots have been at it: pits, streaks, lichen and cracks."""
    cv.blend(mask & (noise(cv.x / 1.0, cv.y / 1.0, seed) > 0.93), STONE[1], 0.36)
    cv.blend(mask & (noise(cv.x / 1.6, cv.y / 9, seed + 1) > 0.84), STONE[1], 0.2)
    cv.blend(mask & (noise(cv.x / 3, cv.y / 2.4, seed + 2) > 0.91), MOSS[3], 0.3)
    for line in cracks:
        cv.limb(line, [0.5] * len(line), HOLE, 0.0)


def leaf(cv: Canvas, x: float, y: float, turn: float, size: float, tone: float, ramp=None) -> None:
    c, s = math.cos(turn), math.sin(turn)
    u, v = (cv.x - x) * c + (cv.y - y) * s, -(cv.x - x) * s + (cv.y - y) * c
    m = (u > 0) & (u < size) & (np.abs(v) < size * 0.36 * np.sin(np.clip(u / size, 0, 1) * math.pi) ** 0.7)
    cv.put(m, ramp or MOSS, tone - 0.2 * (v > 0), 0.35)


def creeper(cv: Canvas, points, seed: int, size: float = 4.6, every: float = 4.0, thick: float = 0.9) -> None:
    """A vine through `points` with leaves on both sides."""
    cv.limb(points, [thick] * len(points), MOSS[:3], 0.3)
    k, side = 0, 1
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        long = math.hypot(bx - ax, by - ay)
        for i in range(max(1, round(long / every))):
            t = (i + 0.5) / max(1, round(long / every))
            r = float(noise(np.array(k * 7.0), np.array(3.0), seed))
            turn = math.atan2(by - ay, bx - ax) + side * (0.7 + 0.7 * r)
            leaf(cv, ax + (bx - ax) * t, ay + (by - ay) * t, turn, size * (0.7 + 0.5 * r), 0.4 + 0.5 * r)
            k, side = k + 1, -side


def blossom(cv: Canvas, x: float, y: float, r: float, ramp=None) -> None:
    ramp = ramp or PETAL
    for k in range(5):
        a = k * math.tau / 5 - 1.57
        cv.ball(x + math.cos(a) * r * 0.66, y + math.sin(a) * r * 0.6, r * 0.5, r * 0.46, ramp, 0.3)
    cv.ball(x, y, r * 0.3, r * 0.3, GOLD[2:], 0.3)


def root(cv: Canvas, points, r0: float, r1: float) -> None:
    n = len(points)
    radii = [r0 + (r1 - r0) * k / (n - 1) for k in range(n)]
    m = cv.limb(points, radii, ROOT, 0.55)
    cv.blend(m & (noise(cv.x / 1.2, cv.y / 7, 5) > 0.72), ROOT[0], 0.4)


# --- faces ----------------------------------------------------------------------------------------
def mouth(cv: Canvas, x: float, y: float, r: float = MOUTH) -> None:
    """A round hole with lips of stone and teeth."""
    d = np.hypot(cv.x - x, cv.y - y)
    a = np.arctan2(cv.y - y, cv.x - x)
    ring = (d < r + 6) & (d >= r)
    cv.put(ring, STONE, 0.62 - 0.34 * np.sin(a) * np.where(d > r + 3, 1, -0.8) + 0.06 * np.cos(a), 0.55)
    cv.blend(ring & (np.mod(a * 16 / math.tau, 1) < 0.07), NIGHT, 0.5)
    cv.put(d < r, HOLE, 0.2 + 0.9 * np.clip((d - r + 7) / 7, 0, 1) * (cv.y > y))
    for k in (-2, -1, 1, 2):  # teeth of stone from above
        tx = x + k * r * 0.34
        top = y - math.sqrt(max(0.0, r * r - (tx - x) ** 2)) - 0.5
        cv.put(cv.poly([(tx - 2.6, top - 0.6), (tx + 2.6, top - 0.6), (tx, top + 5.4)]), STONE[2:], 0.8 - 0.1 * abs(k))


def face(cv: Canvas, x: float, y: float, s: int) -> None:
    """A carved face, wider than the wall likes, its mouth wide open at (x, y)."""
    head = ((np.abs(cv.x - x) / 37) ** 3 + (np.abs(cv.y - y + 9) / 37) ** 3 < 1) & (cv.y < 96)
    lit = 0.56 - 0.0035 * (cv.y - y + 9) + 0.003 * (cv.x - x)
    cv.put(head, STONE, lit, 0.7)
    cv.blend(cv.edge(head, 0, 1, 3) | cv.edge(head, -1, 0, 2), NIGHT, 0.34)
    cv.put(cv.edge(head, 0, -1, 2), STONE, 0.86)
    for side in (-1, 1):
        ear = cv.box(x + side * 33 - 5, y - 20, 10, 34)  # long ears with a plug in them
        cv.put(ear, STONE, 0.5 - 0.02 * (cv.y - y) + 0.05 * side, 0.6)
        cv.ball(x + side * 33, y + 9, 5.4, 5.4, GOLD[:4], 0.5)
        cv.flat(cv.disc(x + side * 33, y + 9, 2), HOLE[0])
        ex, ey = x + side * 15, y - 25
        cv.put(cv.disc(ex, ey, 10, 6.4), STONE, 0.22, 0.4)  # eyes half shut
        cv.put(cv.disc(ex, ey + 0.8, 8.4, 4.8), STONE, 0.84 - 0.05 * (cv.y - ey))
        cv.flat(cv.disc(ex + s * 2.0, ey + 1.8, 3.1, 3.0), HOLE[0])
        cv.put(cv.disc(ex, ey - 1, 9.6, 5.4) & (cv.y < ey - 0.2), STONE, 0.66 - 0.05 * (cv.y - ey + 3))
        cv.blend(cv.disc(ex, ey - 1, 9.6, 5.4) & (np.abs(cv.y - ey + 0.1) < 0.6), NIGHT, 0.6)
        brow = cv.poly([(x + side * 3, y - 31), (x + side * 14, y - 37), (x + side * 28, y - 33),
                        (x + side * 27, y - 30), (x + side * 14, y - 33)])  # fmt: skip
        cv.put(brow, STONE, 0.84, 0.5)
    worn(
        cv, head, 60 + s, (((x - 30, y + 20), (x - 25, y + 12), (x - 27, y + 4)), ((x + 20, y - 44), (x + 23, y - 38)))
    )
    cv.put(head & (np.abs(cv.y - y + 41) < 2.6), GOLD, 0.5 - 0.1 * (cv.y - y + 41), 0.4)
    nose = cv.poly([(x - 3, y - 31), (x + 3, y - 31), (x + 7, y - 16), (x - 7, y - 16)])
    cv.put(nose, STONE, 0.72 - 0.03 * np.abs(cv.x - x) + 0.016 * (cv.y - y + 24), 0.5)
    for k in (-3.4, 3.4):
        cv.flat(cv.disc(x + k, y - 17, 1.5, 1.1), HOLE[0])
    mouth(cv, x, y)


# --- the wall at the back ---------------------------------------------------------------------------
def opening(cv: Canvas, grow: float = 0.0) -> np.ndarray:
    """A stepped arch, as builders make it who do not know the round one."""
    x0, y0, x1, y1 = OPEN
    d = np.abs(cv.x - (x0 + x1) / 2)
    half = (x1 - x0) / 2
    top = np.select([d < half * 0.34, d < half * 0.56, d < half * 0.76, d < half * 0.9], [0, 9, 20, 33], 48)
    return (d < half + grow) & (cv.y > y0 + top * (1 - grow / 60) - grow) & (cv.y < y1)


def back(cv: Canvas) -> None:
    wall = cv.box(0, 0, AIR_W, AIR_H)
    blocks(cv, wall, WALL, 26, 13, 23, 0.52)
    cv.blend(wall & (noise(cv.x / 5, cv.y / 4, 9) > 0.86), MOSS[1], 0.3)
    hole, frame = opening(cv), opening(cv, 9)
    # The frame: a serpent of stone that lies around the window
    a = np.where(cv.y > 60, cv.y, cv.x * 0.9 + cv.y * 0.5)
    cv.put(frame, STONE, 0.64 - 0.003 * cv.y + 0.12 * (np.mod(a, 6) < 3.4) - 0.1 * (np.mod(a, 6) < 0.8), 0.7)
    cv.put(frame & ~opening(cv, 6.6), STONE, 0.84)
    cv.put(opening(cv, 2.2), STONE, 0.24)
    cv.alpha[hole] = 0
    for s, (x, y) in zip((1, -1), UPPER):
        face(cv, x, y, s)
    # The low wall: smooth pale slabs, nothing on them. This is what the fight stands before
    low = cv.box(0, SILL + 5, AIR_W, 43)
    n = np.floor((cv.x + 20) / 40)
    cv.put(low, SLAB, 0.62 + 0.05 * (noise(n, n * 0, 3) - 0.5) - 0.002 * (cv.y - 116), 0.4)
    cv.blend(low & ((cv.x + 20) % 40 < 0.8), NIGHT, 0.16)
    cv.beam(0, 155, AIR_W, 5, STONE, -0.24, 0.3)
    cv.beam(0, SILL - 1, AIR_W, 6, STONE, 0.0, 0.5)
    cv.blend(cv.box(0, SILL + 5, AIR_W, 1.6), NIGHT, 0.34)
    k = np.mod(cv.x, 8)
    cv.blend(cv.box(0, SILL + 1, AIR_W, 2) & (np.abs(k - 4) < 2.4 - np.abs(cv.y - SILL - 2)), STONE[0], 0.6)
    for x, y in LOWER:
        mouth(cv, x, y)
    for x, y, rx, ry, seed in ((12, 108, 15, 4, 1), (82, 107, 13, 4, 2), (160, 106, 20, 3.6, 3), (236, 107, 16, 4, 4),
                               (306, 108, 15, 4, 5), (4, 156, 16, 4, 6), (316, 156, 14, 4, 7), (40, 15, 12, 4, 8),
                               (284, 16, 13, 4, 9), (110, 108, 9, 3, 12), (206, 107, 10, 3, 14)):  # fmt: skip
        tuft(cv, x, y, rx, ry, seed)
    for points, seed in ((((92, 0), (94, 20), (91, 44), (93, 66), (90, 84)), 1),
                         (((229, 0), (227, 16), (230, 36), (227, 52)), 2), (((8, 0), (10, 22), (7, 48), (9, 70)), 3),
                         (((313, 0), (311, 26), (314, 52), (312, 84), (314, 100)), 4),
                         (((3, 104), (12, 99), (20, 103)), 6), (((225, 104), (238, 99), (250, 104)), 7)):  # fmt: skip
        creeper(cv, points, seed)
    for x, y, r in ((91, 86, 3.6), (227, 54, 3.4), (10, 72, 3.6), (244, 100, 3.0), (78, 103, 2.8)):
        blossom(cv, x, y, r)
    side = np.minimum(cv.x, AIR_W - cv.x)
    cv.blend(wall & (cv.y < SILL), NIGHT, np.clip(0.3 - cv.y / 90, 0, 0.3))
    cv.blend(wall, NIGHT, np.clip(0.16 - side / 180, 0, 0.16))


# --- roof, walls and floor ------------------------------------------------------------------------------
def tier(cv: Canvas, half: float, top: float, high: float, seed: int) -> None:
    """One step of the temple, its edge worn."""
    mid = HALL_W / 2
    m = cv.box(mid - half, top, half * 2, high)
    blocks(cv, m, STONE, 20, high / 2, seed, 0.46)
    cv.beam(mid - half - 3, top, half * 2 + 6, 4.4, STONE, 0.1, 0.5)
    cv.blend(cv.box(mid - half, top + 4.4, half * 2, 1.6), NIGHT, 0.4)
    k = np.mod(cv.x - mid, 12)
    key = cv.box(mid - half + 4, top + 7, half * 2 - 8, high - 9) & (k > 2) & (k < 10)
    key &= ~((k > 4.4) & (cv.y > top + 9.4) & (cv.y < top + high - 4))
    cv.blend(key, STONE[0], 0.3)


def guard(cv: Canvas, s: int) -> None:
    """The head of a stone serpent at the foot of the steps, looking out into the forest."""
    mid = HALL_W / 2
    ox = mid + s * 196

    def at(x: float, y: float) -> tuple:
        return ox + s * x, 92 + y

    neck = cv.poly([at(-32, -14), at(-4, -12), at(2, 18), at(-32, 20)])
    cv.put(neck, STONE, 0.56 - 0.012 * (cv.y - 92), 0.5)
    for k in range(4):  # its collar of feathers
        fx = -26 + k * 7
        cv.put(cv.poly([at(fx, -12), at(fx + 7, -12), at(fx + 1, -24 + k * 1.6)]), STONE, 0.7 - 0.08 * k, 0.5)
    low = cv.poly([at(-4, 8), at(20, 12), at(38, 9), at(37, 14), at(18, 19), at(-4, 19)])
    cv.put(low, STONE, 0.5 - 0.03 * (cv.y - 104), 0.5)
    maw = cv.poly([at(0, 3), at(34, 3), at(36, 10), at(18, 13), at(0, 10)])
    cv.flat(maw, HOLE[1])
    for k in range(4):
        cv.put(cv.poly([at(9 + k * 6, 2), at(13 + k * 6, 2), at(11 + k * 6, 7.6)]), STONE[3:], 0.6)
    skull = cv.poly([at(-8, -12), at(4, -17), at(18, -13), at(30, -8), at(41, -6), at(42, 1), at(34, 4), at(-6, 5)])
    cv.put(skull, STONE, 0.72 - 0.02 * (cv.y - 86), 0.6)
    cv.put(cv.edge(skull, 0, -1, 2), STONE, 0.95)
    cv.put(cv.disc(*at(12, -6), 5, 4), STONE, 0.14)
    cv.ball(*at(12.6, -5.6), 3.2, 2.8, RED, 0.3)
    cv.flat(cv.disc(*at(38, -2.6), 1.3, 1), HOLE[0])
    cv.limb((at(-4, -14), at(8, -15.4), at(22, -9)), (1.6, 1.8, 1.0), STONE, 0.5, 0.2)
    tuft(cv, ox + s * 2, 75, 11, 3.6, 40 + s)


def roof(cv: Canvas) -> None:
    mid = HALL_W / 2
    for s in (-1, 1):
        guard(cv, s)
    tier(cv, 64, 18, 16, 31)
    tier(cv, 96, 34, 18, 32)
    tier(cv, 128, 52, 20, 33)
    tier(cv, 160, 72, 24, 34)
    # The great face over the hall. It smiles with shut eyes, as it has for a very long time
    u = (cv.x - mid) / 60
    jaw = np.clip((cv.y - 64) / 34, 0, 1)
    head = (np.abs(u) < 1 - 0.3 * jaw**2.4) & (cv.y > 38) & (cv.y < 97)
    for s in (-1, 1):  # long ears, and what hangs from them
        ear = cv.poly(
            [(mid + s * 58, 46), (mid + s * 69, 48), (mid + s * 70, 78), (mid + s * 62, 84), (mid + s * 56, 74)]
        )
        cv.put(ear, STONE, 0.5 - 0.006 * (cv.y - 60) + 0.06 * s, 0.7)
        cv.limb(((mid + s * 64, 52), (mid + s * 66, 64), (mid + s * 62, 74)), (1.2, 1.6, 1.0), STONE, 0.3, -0.3)
        cv.ball(mid + s * 65, 86, 6.4, 6.4, GOLD, 0.6)
        cv.flat(cv.disc(mid + s * 65, 86, 2.4), HOLE[0])
    cv.put(head, STONE, 0.7 - 0.24 * u * u - 0.004 * (cv.y - 60) + 0.07 * u, 0.75)
    worn(
        cv,
        head,
        90,
        (((mid - 46, 90), (mid - 38, 82), (mid - 40, 72), (mid - 33, 66)), ((mid + 50, 46), (mid + 44, 54))),
    )
    for s in (-1, 1):
        ex, ey = mid + s * 28, 60
        cv.put(cv.disc(ex, ey, 19, 9.6), STONE, 0.4 - 0.012 * (cv.y - ey), 0.3)  # the socket
        lid = cv.disc(ex, ey + 1.4, 16.4, 8.2)
        cv.put(lid, STONE, 0.94 - 0.05 * np.abs(cv.y - ey + 1.6) - 0.1 * ((cv.x - ex) / 16) ** 2, 0.4)
        bow = ey + 5.4 - 5.2 * ((cv.x - ex) / 16.4) ** 2
        cv.flat(lid & (np.abs(cv.y - bow) < 0.95), HOLE[0])  # the line between its lids
        cv.put(lid & (cv.y > bow + 0.9), STONE, 0.62)
        cv.limb(((mid + s * 6, 54), (mid + s * 17, 47.4), (mid + s * 34, 46), (mid + s * 51, 53)), (1.5, 2.6, 2.4, 1.0),
                STONE, 0.6, 0.12)  # fmt: skip
        cheek = np.hypot((cv.x - mid - s * 33) / 15, (cv.y - 78) / 9)
        cv.blend(head & (cheek < 1), STONE[5], 0.34 * np.clip(1.2 - cheek, 0, 1))
        cv.limb(((mid + s * 15, 73), (mid + s * 23, 79), (mid + s * 29, 88)), (0.6, 0.9, 0.5), STONE, 0.0, -0.36)
    nose = cv.poly([(mid - 4.5, 50), (mid + 4.5, 50), (mid + 6, 64), (mid + 13, 71), (mid + 11, 76), (mid - 11, 76),
                    (mid - 13, 71), (mid - 6, 64)])  # fmt: skip
    cv.put(nose, STONE, 0.92 - 0.045 * np.abs(cv.x - mid + 1.6) - 0.02 * np.clip(cv.y - 70, 0, 9), 0.6)
    for k in (-6, 6):
        cv.flat(cv.disc(mid + k, 75, 2.6, 1.3), HOLE[0])
    w = np.abs(cv.x - mid) / 27
    line = 86 - 3.4 * w**2.2 + 1.2 * np.cos(np.clip(w * 3, 0, math.pi))
    upper = (w < 1) & (cv.y < line) & (cv.y > line - 5.4 * (1 - w**2) ** 0.8 + 1.2 * np.exp(-((w * 7) ** 2)))
    lower = (w < 0.9) & (cv.y >= line) & (cv.y < line + 6.4 * (1 - (w / 0.9) ** 2) ** 0.7)
    cv.put(upper, STONE, 0.56 - 0.05 * (cv.y - line), 0.5)
    cv.put(lower, STONE, 0.98 - 0.08 * (cv.y - line), 0.5)
    cv.flat((w < 1.06) & (np.abs(cv.y - line) < 0.8), HOLE[0])
    # Its crown: a band with stones, and petals of a lotus over it
    for n, (y, half, high) in enumerate(((20, 38, 15), (29, 52, 16))):
        for k in range(-4, 5):
            px = mid + k * half / 4.4
            petal = cv.poly([(px - half / 7, y + high), (px - half / 8, y + 5), (px, y - 4 + abs(k)),
                             (px + half / 8, y + 5), (px + half / 7, y + high)])  # fmt: skip
            cv.put(petal, STONE, 0.84 - 0.045 * (cv.y - y) - 0.03 * np.abs(cv.x - px) - 0.1 * (1 - n), 0.6)
            cv.blend(petal & (np.abs(cv.x - px) < 0.6) & (cv.y > y + 3), STONE[1], 0.5)
    cv.beam(mid - 62, 38, 124, 8, STONE, 0.12, 0.6)
    cv.put(cv.box(mid - 61, 40, 122, 3.6), GOLD, 0.66 - 0.1 * (cv.y - 41), 0.3)
    for k in range(-5, 6):
        if k:
            cv.ball(mid + k * 11, 41.8, 2.4, 2.4, RED if k % 2 else rgb("124840", "1e7458", "54b884", "c0f0c4"), 0.5)
    # The seal stone on its brow, with the sign of the serpent
    d = np.hypot(cv.x - mid, cv.y - 27)
    cv.put(d < 19, GOLD, 0.7 - 0.02 * (cv.y - 27) + 0.008 * (cv.x - mid), 0.6)
    cv.put(d < 15.6, rgb("0c2c2c", "144840", "1e6450"), 0.6 - 0.02 * (cv.y - 27), 0.4)
    for k in range(20):
        a = k * math.tau / 20
        cv.ball(mid + math.cos(a) * 17.3, 27 + math.sin(a) * 17.3, 0.8, 0.8, GOLD[3:], 0.2)
    from tools.gen_hall_art import write

    write(cv, "serpent", mid - 9.5, 17.4, 19, GOLD[4], 0.84)


def fig(cv: Canvas) -> None:
    """A strangler fig on the left shoulder of the temple: its roots hold the stones, or break them."""
    x, y = 168, 33
    for points, r0, r1 in (
        (((x, y), (150, 44), (143, 62), (128, 74), (120, 98), (104, 116), (100, 150), (96, 200), (98, 268)), 6.4, 2.2),
        (((x, y), (160, 54), (158, 72), (146, 88), (142, 110)), 4.4, 1.4),
        (((x + 2, y), (180, 50), (186, 54), (190, 74), (184, 96), (187, 111)), 4.2, 1.2),
        (((146, 56), (126, 54), (114, 72), (96, 78), (88, 98), (84, 130), (88, 190)), 3.4, 1.2),
        (((104, 116), (92, 136), (90, 176), (84, 226)), 2.4, 1.0),
        (((158, 72), (170, 84), (168, 104)), 2.2, 0.9),
    ):
        root(cv, points, r0, r1)
    root(cv, ((x - 2, 40), (170, 26), (164, 16), (150, 9)), 7.4, 3.0)
    root(cv, ((168, 24), (182, 14), (196, 10)), 4.6, 2.2)
    for cx, cy, rx, ry, seed in ((128, 14, 24, 11, 51), (208, 12, 22, 9, 53), (150, 9, 24, 10, 52),
                                 (180, 7, 24, 8, 54), (112, 22, 13, 7, 55), (226, 17, 11, 6, 56)):  # fmt: skip
        cushion(cv, cx, cy, rx, ry, seed)
    for hx, hy, long, seed in ((112, 27, 30, 61), (124, 24, 18, 62), (138, 20, 14, 63), (214, 20, 22, 64),
                               (226, 21, 12, 65)):  # fmt: skip
        creeper(cv, ((hx, hy), (hx + 1, hy + long * 0.5), (hx - 1, hy + long)), seed, 3.8, 3.6, 0.6)


def front(cv: Canvas) -> None:
    mid = HALL_W / 2
    roof(cv)
    cv.beam(LEFT - 36, TOP - 16, AIR_W + 72, 16, STONE, 0.0, 0.5)
    k = np.mod(cv.x - mid, 16)
    band = cv.box(LEFT - 34, TOP - 12, AIR_W + 68, 8)  # a serpent runs along the beam
    wave = np.abs(cv.y - TOP + 8 - 2.2 * np.sin((cv.x - mid) * math.tau / 32)) < 1.5
    cv.blend(band, NIGHT, 0.34)
    cv.put(band & wave, GOLD, 0.66 - 0.1 * (cv.y - TOP + 8))
    cv.put(band & (np.hypot(k - 8, cv.y - TOP + 8) < 1.1) & ~wave, GOLD, 0.5)
    for s, x0 in ((-1, LEFT - 32), (1, LEFT + AIR_W)):
        m = cv.box(x0, TOP, 32, FLOOR - 48 - TOP)
        blocks(cv, m, STONE, 16, 14, 9 + s, 0.5)
        x = x0 + 16
        cv.post(x - 9, TOP, 18, FLOOR - 48 - TOP, STONE, 0.0, 0.5)  # a pillar, and a body around it
        for j in range(6):
            y = TOP + 8 + j * 17
            cv.limb(((x - 10, y + 7), (x, y + 2), (x + 10, y - 3)), (2.0, 3.4, 2.0), STONE, 0.6, 0.1)
        cv.beam(x0 - 3, FLOOR - 54, 38, 7, STONE, 0.12, 0.5)
        cv.blend(cv.box(x0, FLOOR - 51, 32, 1.4), GOLD[3], 0.7)
    slabs = cv.box(LEFT - 32, FLOOR, AIR_W + 64, 16)
    n = np.floor((cv.x - LEFT) / 32)
    cv.put(slabs, STONE, 0.6 + 0.1 * (noise(n, n * 0, 4) - 0.5) - (cv.y > FLOOR + 7) * 0.24)
    cv.put(cv.box(LEFT - 32, FLOOR, AIR_W + 64, 1.5), STONE, 0.94)
    cv.blend(slabs & ((cv.x - LEFT) % 32 < 1), NIGHT, 0.5)
    cv.blend(slabs & (np.abs(cv.y - FLOOR - 7.5) < 0.5), NIGHT, 0.5)
    for x in np.arange(LEFT + 16, LEFT + AIR_W, 32.0):  # scales cut into them
        for dx in (-6, 0, 6):
            arc = np.abs(np.hypot(cv.x - x - dx, cv.y - FLOOR - 9.5) - 3) < 0.6
            cv.blend(slabs & arc & (cv.y > FLOOR + 9.5), NIGHT, 0.45)
    fig(cv)
    for x, y, rx, ry, seed in ((322, 51, 18, 4, 21), (392, 53, 14, 4, 22), (420, 73, 16, 4.4, 23), (350, 35, 14, 4, 24),
                               (456, 96, 16, 5, 25), (90, 96, 14, 5, 26), (318, 39, 13, 3, 27), (238, 96, 12, 3, 28),
                               (372, 96, 16, 3.6, 29), (249, 39, 9, 2.6, 34), (450, FLOOR, 14, 3.6, 30),
                               (92, FLOOR, 14, 3.6, 31), (180, FLOOR + 1, 16, 2.6, 32),
                               (338, FLOOR + 1, 18, 2.6, 33)):  # fmt: skip
        tuft(cv, x, y, rx, ry, seed)
    for points, seed in ((((398, 54), (404, 66), (402, 84), (406, 100), (404, 110)), 71),
                         (((452, 98), (458, 122), (455, 150), (459, 176), (456, 200)), 72),
                         (((424, 74), (430, 88), (428, 104)), 73), (((344, 36), (350, 48), (348, 62)), 74),
                         (((376, 96), (379, 104), (377, 111)), 75),
                         (((238, 96), (236, 104), (238, 111)), 76)):  # fmt: skip
        creeper(cv, points, seed)
    for x, y, r in ((404, 92, 4), (456, 148, 4.2), (428, 105, 3.6), (349, 62, 3.4), (116, 52, 3.6), (458, 186, 3.4)):
        blossom(cv, x, y, r)
    cv.rim(NIGHT, 0.5)
    cv.alpha[cv.box(LEFT, TOP, AIR_W, AIR_H)] = 0
    cv.alpha[cv.box(LEFT - 32, FLOOR - 46, 32, 46) | cv.box(LEFT + AIR_W, FLOOR - 46, 32, 46)] = 0


# --- what hangs in it -----------------------------------------------------------------------------------
def shade(cv: Canvas) -> None:
    """What the mouth's dark leaves to see of her; 34x34."""
    d = np.hypot(cv.x - 17, cv.y - 17)
    for k in range(6):
        ring = (d < MOUTH - k * 2.2) & (d >= MOUTH - (k + 1) * 2.2)
        cv.flat(ring, HOLE[0], alpha=(20, 70, 130, 190, 235, 255)[k])
    cv.flat(d < MOUTH - 13, HOLE[0])


POD_W, POD_H = 24, 38


def pod(cv: Canvas, look: int) -> None:
    """A flower on a thread of the roof; its heart gives the light."""
    cv.limb(((12, 0), (12.6, 6), (12, 14)), (0.8, 0.8, 0.8), MOSS[:3], 0.0)
    leaf(cv, 12, 8, 0.5, 6, 0.6)
    leaf(cv, 12, 5, 2.6, 6, 0.4)
    if look == 0:
        cv.ball(12, 22, 5, 8, BUD, 0.5)
        for dx in (-2.4, 2.4):
            cv.limb(((12 + dx * 0.4, 14), (12 + dx, 21), (12 + dx * 0.2, 29)), (0.5, 0.5, 0.4), BUD[:2], 0.0)
        cv.ball(12, 29.6, 1.8, 1.8, PETAL[:3], 0.4)
        return
    fire = (None, WARM, GHOST)[look]
    for a, long in ((-1.15, 11), (1.15, 11), (-0.62, 13), (0.62, 13), (0.0, 13.5)):
        tip = (12 + math.sin(a) * long, 16 + math.cos(a) * long)
        m = (12 + math.sin(a) * long * 0.5 - math.cos(a) * 3.4, 16 + math.cos(a) * long * 0.5 + math.sin(a) * 3.4)
        o = (12 + math.sin(a) * long * 0.5 + math.cos(a) * 3.4, 16 + math.cos(a) * long * 0.5 - math.sin(a) * 3.4)
        petal = cv.poly([(12, 15), m, tip, o])
        cv.put(petal, fire, 0.95 - 0.05 * np.hypot(cv.x - 12, cv.y - 20), 0.35)
    cv.ball(12, 16, 4.6, 3.4, BUD, 0.4)
    cv.put(cv.disc(12, 22, 3.6, 4.2), fire, 0.99)
    cv.ball(12, 32, 1.5, 1.8, fire[2:], 0.2)


def gate(cv: Canvas) -> None:
    """A leaf of the gates: a slab with a face that sleeps; 16x48."""
    m = cv.box(0, 0, 16, 48)
    cv.put(m, STONE, 0.56 - 0.004 * cv.y + 0.01 * (cv.x - 8))
    for y in (1, 42):
        cv.beam(1, y, 14, 5, STONE, 0.1, 0.5)
        cv.blend(cv.box(2, y + 2, 12, 1), GOLD[3], 0.8)
    cv.put(cv.box(2, 9, 12, 30), STONE, 0.7 - 0.01 * (cv.y - 9), 0.5)
    for s in (-1, 1):
        cv.limb(((8 + s * 5, 18), (8 + s * 3, 19.4), (8 + s * 1, 18.4)), (0.7, 0.8, 0.6), HOLE, 0.0)
        cv.limb(((8 + s * 5.4, 14.6), (8 + s * 2, 15)), (0.8, 0.9), STONE, 0.3, 0.3)
    cv.put(cv.poly([(7, 16), (9, 16), (10.4, 25), (5.6, 25)]), STONE, 0.86, 0.4)
    cv.put(cv.box(4, 29, 8, 5), HOLE, 0.4)
    for x in (5, 7.4, 9.8):
        cv.put(cv.box(x, 29, 1.6, 2.4), STONE, 0.9)
    tuft(cv, 4, 47, 6, 2.6, 3)
    cv.blend(cv.box(0, 0, 1, 48) | cv.box(15, 0, 1, 48), NIGHT, 0.5)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="write the hall as it stands")
    args = ap.parse_args()
    save("entities/boss/serpent_hall/back.png", AIR_W, AIR_H, back)
    save("entities/boss/serpent_hall/front.png", HALL_W, HALL_H, front)
    save("entities/boss/hole_shade/0.png", 34, 34, shade)
    for look in range(3):
        save(f"entities/boss/pod/{look}.png", POD_W, POD_H, lambda cv, k=look: pod(cv, k))
    save("entities/boss/serpent_gate/0.png", 16, 48, gate)
    if args.preview:
        out = Image.new("RGB", (HALL_W * 2, HALL_H * 2), (150, 196, 164))

        def paste(name: str, x: float, y: float, flip=False) -> None:
            path = os.path.join(HIGH, "entities/boss", name + ".png")
            if not os.path.exists(path):
                return
            img = Image.open(path).convert("RGBA")
            img = img.transpose(Image.Transpose.FLIP_LEFT_RIGHT) if flip else img
            at = (round(x * 2), round(y * 2))
            if name.startswith("serpent_hall/view"):
                x0 = (img.width - AIR_W * 2) // 2
                img = img.crop((x0 + OPEN[0] * 2, 0, x0 + OPEN[2] * 2, 204))
            out.paste(img, at, img)

        for strip in ("sky", "far", "trees", "birds", "near", "lianas"):
            paste(f"serpent_hall/view_{strip}", LEFT + OPEN[0], TOP + 4)
        paste("serpent_hall/back", LEFT, TOP)
        paste("serpent_hall/front", 0, 0)
        for i, x in enumerate((14, 88, 122, 198, 232, 306)):
            paste(f"pod/{i % 3}", LEFT + x - 12, TOP + 1)
        paste("serpent_gate/0", LEFT - 16, FLOOR - 48)
        paste("serpent_gate/0", LEFT + AIR_W, FLOOR - 48)
        out.save(args.preview)


if __name__ == "__main__":
    main()
