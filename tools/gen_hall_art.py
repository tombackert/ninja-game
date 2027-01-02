"""The Gatekeeper's hall (scripts/shrine_hall.py): a shrine cut open to look into.

    front   what lies over the rock of the hall: the great tiled roof, the
            plastered walls, the timber floor (HALL_W x HALL_H; the hall's air is left clear)
    back    the wall behind the fight: pillars, paper screens, the round window
            on the evening sun, a drum, a rack of spears, hanging scrolls
    lantern 0 dark, 1 lit, 2 ghost light       gate    one leaf of the hall's gates
    ../../../brush/  characters written with a brush: STROKES

The hall's air is 320x160: 20 by 10 tiles (data/maps/42.json).

Usage:
    python tools/gen_hall_art.py [--preview PATH]
"""

from __future__ import annotations

import argparse
import math
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools.art_canvas import HIGH, NIGHT, Canvas, mix, noise, rgb, save  # noqa: E402
from tools.gen_boss_art import star  # noqa: E402
from tools.gen_shrine_art import BLACK, CLOTH, GOLD, LACQUER, PAPER, PLASTER, ROPE, STONE, WOOD, rope  # noqa: E402

AIR_W, AIR_H = 320, 160
LEFT, TOP = 112, 112  # where the air begins in `front`
HALL_W, HALL_H = LEFT * 2 + AIR_W, TOP + AIR_H + 16
FLOOR = TOP + AIR_H
DUSK = (58, 22, 62)

DIM = 0.34  # how far the back wall recedes into the dusk of the hall


def dusk(ramp, k: float = 0.16):
    return mix(ramp, DUSK, k)


# --- characters ------------------------------------------------------------------
# Strokes in a 10x10 box, each a line of points: (gate) (guard)
STROKES = {
    "tide": [
        [(1.3, 1.4), (2.2, 2.4)],
        [(1.0, 4.4), (2.0, 5.3)],
        [(1.2, 9.0), (2.3, 6.9)],
        [(3.1, 2.3), (6.1, 2.1)],
        [(4.6, 0.9), (4.6, 3.5)],
        [(3.3, 3.6), (5.9, 3.5), (5.9, 6.3), (3.3, 6.3), (3.3, 3.6)],
        [(3.4, 4.9), (5.8, 4.8)],
        [(2.8, 7.7), (6.3, 7.5)],
        [(4.6, 6.3), (4.6, 9.4)],
        [(7.3, 1.4), (7.3, 6.8), (6.6, 9.2)],
        [(7.3, 1.5), (9.1, 1.4), (9.1, 9.2), (8.3, 8.9)],
        [(7.4, 4.0), (9.0, 3.9)],
        [(7.4, 6.3), (9.0, 6.2)],
    ],
    "gate": [
        [(1.2, 0.8), (1.1, 5), (1.2, 9.6)],
        [(1.2, 0.9), (4.2, 0.8), (4.2, 4.0)],
        [(1.2, 2.4), (4.1, 2.35)],
        [(1.2, 3.9), (4.1, 3.85)],
        [(5.9, 0.8), (5.9, 4.0)],
        [(5.9, 0.9), (8.8, 0.8), (8.9, 5), (8.8, 9.2), (7.8, 8.9)],
        [(5.9, 2.4), (8.8, 2.35)],
        [(5.9, 3.9), (8.8, 3.85)],
    ],
    "guard": [
        [(7.9, 0.2), (5, 0.9), (2.2, 1.1)],
        [(2.9, 1.6), (3.6, 2.7)],
        [(7.3, 1.4), (6.4, 2.7)],
        [(0.7, 3.2), (9.3, 3.1)],
        [(5, 0.9), (5, 5.4)],
        [(4.8, 3.3), (3, 4.9), (0.6, 5.9)],
        [(5.2, 3.3), (7, 4.8), (9.5, 5.8)],
        [(2.4, 6.0), (2.5, 9.8)],
        [(2.4, 6.1), (7.6, 6.0), (7.5, 9.8)],
        [(5, 6.1), (5, 9.4)],
        [(2.5, 7.8), (7.5, 7.75)],
        [(2.5, 9.5), (7.5, 9.45)],
    ],
    # 赤 (red) and 影 (shadow) for The Red Shadow (scripts/guardians/shadow.py)
    "red": [
        [(2.0, 2.2), (8.0, 2.0)],
        [(5.0, 0.7), (5.0, 4.2)],
        [(1.0, 4.2), (9.0, 4.0)],
        [(3.8, 4.3), (3.6, 7.2), (2.2, 9.4)],
        [(6.2, 4.3), (6.4, 9.2), (5.6, 8.9)],
        [(2.0, 5.9), (1.0, 7.8)],
        [(8.0, 5.8), (9.2, 7.8)],
    ],
    "shadow": [
        [(1.5, 1.0), (5.0, 0.9), (5.0, 3.5)],
        [(1.5, 1.0), (1.5, 3.5)],
        [(1.6, 2.2), (4.9, 2.1)],
        [(1.6, 3.4), (4.9, 3.3)],
        [(3.3, 3.6), (3.3, 4.6)],
        [(0.8, 4.7), (5.7, 4.5)],
        [(1.5, 5.4), (4.9, 5.3), (4.9, 7.0), (1.5, 7.0), (1.5, 5.4)],
        [(3.3, 7.1), (3.3, 9.3), (2.5, 9.0)],
        [(1.7, 7.9), (0.8, 9.0)],
        [(4.9, 7.8), (5.8, 8.8)],
        [(9.0, 1.2), (6.6, 3.2)],
        [(9.2, 4.2), (6.5, 6.4)],
        [(9.4, 7.0), (6.3, 9.5)],
    ],
    # 岩 (rock) and 守 (to guard) for the Stonebound (scripts/guardians/stone.py)
    "ward": [
        [(5.0, 0.7), (5.0, 1.9)],
        [(1.5, 2.2), (1.3, 3.8)],
        [(1.5, 2.2), (8.6, 2.0), (8.0, 3.6)],
        [(1.2, 5.2), (8.9, 5.0)],
        [(6.7, 3.6), (6.7, 9.2), (5.4, 8.7)],
        [(3.2, 6.3), (4.5, 7.6)],
    ],
    "rock": [
        [(5.0, 0.8), (5.0, 3.4)],
        [(2.0, 1.8), (2.0, 3.5), (8.0, 3.3)],
        [(8.0, 1.7), (8.0, 3.4)],
        [(1.4, 4.8), (8.8, 4.6)],
        [(3.5, 4.8), (2.5, 7.2), (1.1, 9.2)],
        [(3.6, 6.7), (3.6, 9.4)],
        [(3.6, 6.8), (8.0, 6.6), (7.8, 9.3)],
        [(3.7, 9.2), (7.8, 9.1)],
    ],
    # 灯 (lamp) for the Lamplighter (scripts/guardians/lamp.py)
    "lamp": [
        [(1.0, 3.6), (1.5, 5.3)],
        [(4.3, 3.0), (3.6, 4.9)],
        [(2.6, 1.0), (2.6, 4.8), (2.0, 7.0), (0.7, 9.1)],
        [(2.7, 5.6), (3.5, 7.2), (4.4, 8.2)],
        [(5.0, 2.4), (9.4, 2.2)],
        [(7.3, 2.3), (7.3, 8.9), (6.2, 8.2)],
    ],
    # 火 (fire) for the Ember Keeper (scripts/guardians/ember.py)
    "fire": [
        [(2.4, 3.0), (1.6, 5.4)],
        [(8.0, 2.8), (6.6, 5.0)],
        [(5.0, 0.8), (4.8, 4.4), (3.6, 7.2), (1.2, 9.3)],
        [(5.0, 4.8), (6.6, 7.4), (9.0, 9.2)],
    ],
    # 巳 (serpent, the sign of the zodiac) for the temple serpent (scripts/guardians/serpent.py)
    "serpent": [
        [(2.0, 1.4), (7.8, 1.2), (7.6, 4.7)],
        [(2.1, 4.9), (7.6, 4.7)],
        [(2.0, 1.4), (2.0, 7.6), (2.8, 8.9), (8.4, 8.8), (8.8, 6.8)],
    ],
    # 王 (king) for the Stone King (scripts/guardians/king.py)
    "king": [
        [(1.6, 1.7), (8.4, 1.5)],
        [(2.2, 5.1), (7.8, 4.9)],
        [(5.0, 1.7), (5.0, 8.8)],
        [(1.0, 8.9), (9.0, 8.7)],
    ],
}


def write(cv: Canvas, sign: str, x: float, y: float, size: float, ink, weight: float = 0.62) -> None:
    """Write `sign` in a box of `size` px at (x, y): strokes that press down, thin out and lift."""
    k = size / 10
    mask = np.zeros(cv.x.shape, bool)
    for stroke in STROKES[sign]:
        pts = [(x + px * k, y + py * k) for px, py in stroke]
        n = len(pts) - 1
        for j, ((ax, ay), (bx, by)) in enumerate(zip(pts, pts[1:])):
            vx, vy = bx - ax, by - ay
            t = np.clip(((cv.x - ax) * vx + (cv.y - ay) * vy) / (vx * vx + vy * vy + 1e-9), 0, 1)
            u = (j + t) / n
            press = weight * k * (1.12 - 0.5 * np.sin(u * math.pi) ** 2 - 0.42 * u**3)
            mask |= np.hypot(cv.x - ax - vx * t, cv.y - ay - vy * t) <= press
    if size >= 30:  # a dry brush leaves streaks
        streaks = noise(np.floor((cv.x + cv.y) * 1.0), np.floor((cv.x - cv.y) / 7), 3) > 0.93
        mask &= ~streaks
    cv.flat(mask, ink)


# --- the wall at the back -----------------------------------------------------------
SUN_X, SUN_Y, SUN_R = 160, 64, 60  # the round window


def screen(cv: Canvas, x: float, y: float, w: float, h: float) -> None:
    """A sliding paper screen: a lattice on paper that glows a little."""
    paper = mix(rgb("a8604c", "cc8058", "e8a46c", "f6c488", "ffdcaa"), DUSK, 0.3)
    glow = 0.72 - 0.0042 * np.abs(cv.x - x - w / 2) - 0.004 * np.abs(cv.y - y - h * 0.4)
    cv.put(cv.box(x, y, w, h), paper, glow + 0.06 * noise(np.floor(cv.x / 5), np.floor(cv.y / 9), 2))
    wood = dusk(WOOD, 0.34)
    for i in range(1, 4):
        cv.put(cv.box(x + w * i / 4 - 0.5, y, 1, h), wood, 0.45)
    for i in range(1, 6):
        cv.put(cv.box(x, y + h * i / 7 - 0.5, w, 1), wood, 0.45)
    cv.put(cv.box(x, y + h * 5.6 / 7, w, h * 1.4 / 7), wood, 0.5 - (cv.y - y - h * 0.8) * 0.01)
    for bx in (x, x + w - 2):
        cv.put(cv.box(bx, y, 2, h), dusk(BLACK, 0.3), 0.4)
    cv.put(cv.box(x, y, w, 2) | cv.box(x, y + h - 2, w, 2), dusk(BLACK, 0.3), 0.5)


def drum(cv: Canvas, x: float, y: float) -> None:
    """A big drum on its stand, seen from its skin."""
    wood, lac = dusk(WOOD, 0.2), dusk(LACQUER, 0.2)
    for s in (-1, 1):
        cv.limb(((x + s * 17, y + 26), (x + s * 9, y)), (2, 2), wood, 0.5)
    cv.beam(x - 19, y + 23, 38, 3, wood, 0, 0.5)
    cv.ball(x, y, 18, 18, lac, 0.6)
    cv.put(cv.disc(x, y, 14.4), dusk(PAPER, 0.24), 0.8 - 0.012 * np.hypot(cv.x - x + 4, cv.y - y - 4), 0.4)
    for n in range(20):
        a = n * math.tau / 20
        cv.ball(x + 16.2 * math.cos(a), y + 16.2 * math.sin(a), 0.9, 0.9, dusk(GOLD, 0.1), 0.0, 0.1)
    # Three commas chasing each other
    ink = dusk(BLACK, 0.1)[0]
    for n in range(3):
        a = n * math.tau / 3
        cx, cy = x + 4.6 * math.cos(a), y + 4.6 * math.sin(a)
        cv.flat(cv.disc(cx, cy, 2.9), ink)
        for k in range(8):
            b = a + 0.45 + k * 0.17
            cv.flat(cv.disc(x + (7.0 + 0.1 * k) * math.cos(b), y + (7.0 + 0.1 * k) * math.sin(b), 1.7 - k * 0.18), ink)


def spears(cv: Canvas, x: float, y: float) -> None:
    """Spears and a halberd in their rack."""
    wood = dusk(WOOD, 0.2)
    iron = dusk(rgb("5a6284", "8892b0", "c0cad8", "eef2f6"), 0.2)
    for i, dx in enumerate((0, 9, 18, 27)):
        top = y + (0 if i % 2 else 5)
        cv.post(x + dx, top + 11, 1.8, 63 - (top - y) - 11, dusk(LACQUER, 0.25) if i % 2 else wood, 0.05, 0.4)
        m = cv.poly(
            [
                (x + dx + 0.9, top),
                (x + dx + 3, top + 6),
                (x + dx + 1.8, top + 12),
                (x + dx, top + 12),
                (x + dx - 1.2, top + 6),
            ]
        )
        cv.put(m, iron, 0.4 + 0.5 * (cv.x > x + dx + 0.9), 0.5)
        cv.put(cv.box(x + dx - 0.8, top + 12, 3.4, 2.4), dusk(CLOTH, 0.1), 0.6, 0.3)
    for yy in (y + 28, y + 52):
        cv.beam(x - 5, yy, 39, 3, wood, 0, 0.5)
    for xx in (x - 6, x + 32):
        cv.post(xx, y + 22, 3, 41, wood, 0, 0.5)


def scroll(cv: Canvas, x: float, y: float, sign: str) -> None:
    """A hanging scroll with one character."""
    cv.put(cv.box(x, y + 2, 20, 46), dusk(CLOTH, 0.2), 0.45 + 0.1 * (cv.x < x + 2), 0.5)
    cv.put(cv.box(x + 2.5, y + 8, 15, 32), dusk(PAPER, 0.18), 0.68 - 0.004 * (cv.y - y))
    write(cv, sign, x + 4, y + 16, 12, (40, 22, 38), 0.6)
    cv.put(cv.box(x + 13.4, y + 34, 2.6, 2.6), dusk(CLOTH, 0.0), 0.65)
    for yy in (y, y + 47):
        cv.beam(x - 2, yy, 24, 3, dusk(WOOD, 0.2), 0, 0.5)


def back(cv: Canvas) -> None:
    wood, lac, blk = dusk(WOOD, DIM), dusk(LACQUER, DIM * 0.8), dusk(BLACK, DIM * 0.8)
    wall = cv.box(0, 0, AIR_W, AIR_H)
    plank = np.floor(cv.x / 10)
    cv.put(wall, wood, 0.34 + 0.12 * noise(plank, plank * 0, 7) - 0.05 * (cv.y / AIR_H))
    cv.grain(wall, "y", 0.2, 6, 24)
    cv.blend(wall & (cv.x % 10 < 0.6), NIGHT, 0.45)
    screen(cv, 22, 34, 46, 126)
    screen(cv, 252, 34, 46, 126)
    # The round window's broad frame, its crossbars broken out long ago
    d = np.hypot(cv.x - SUN_X, cv.y - SUN_Y)
    ring = (d < SUN_R + 7) & (d >= SUN_R)
    lit = 0.5 + 0.4 * ((cv.x - SUN_X) * 0.42 - (cv.y - SUN_Y) * 0.91) / (SUN_R + 7) * np.where(d > SUN_R + 3.5, 1, -1)
    cv.put(ring, lac, lit + 0.08, 0.5)
    cv.blend(ring & (np.abs(d - SUN_R - 3.5) < 0.5), NIGHT, 0.4)
    for n in range(12):
        a = n * math.tau / 12
        cv.ball(
            SUN_X + (SUN_R + 3.5) * math.cos(a), SUN_Y + (SUN_R + 3.5) * math.sin(a), 1.5, 1.5, dusk(GOLD, 0.15), 0.5
        )
    # The step under it, with offerings
    cv.beam(96, 134, 128, 5, lac, 0.05, 0.5)
    cv.put(cv.box(100, 139, 120, 21), wood, 0.42 - 0.012 * (cv.y - 139) + 0.1 * ((cv.x - 100) % 24 < 1.2), 0.4)
    for x in np.arange(112, 212, 24):
        star(cv, x, 150, 4.2, 0.4)
        cv.blend(cv.disc(x, 150, 4.4), DUSK, 0.5)
    # Pillars, a beam over them, the sacred rope
    for x in (6, 78, 232, 304):
        m = cv.post(x, 0, 10, AIR_H, lac)
        cv.grain(m, "y", 0.14, int(x), 20)
        cv.put(cv.box(x - 2, AIR_H - 8, 14, 8), dusk(STONE, DIM), 0.7 - (cv.y - AIR_H + 8) * 0.06, 0.4)
        cv.post(x - 1, 14, 12, 4, blk, 0.05, 0.4)
        cv.post(x - 1, 100, 12, 3, blk, 0.05, 0.4)
    cv.beam(0, 0, AIR_W, 11, lac, -0.05, 0.6)
    for x in range(8, AIR_W, 16):
        cv.put(cv.box(x, 3.5, 4, 4), dusk(GOLD, 0.25), 0.55 - 0.12 * ((cv.x - x > 2) | (cv.y > 5.5)))
    rope(cv, 84, 236, 9, 12, 6.5, dusk(ROPE, 0.12), dusk(PAPER, 0.1))
    drum(cv, 45, 131)
    spears(cv, 262, 96)
    scroll(cv, 35, 44, "gate")
    scroll(cv, 265, 40, "guard")
    # Shadow under the roof and in the corners
    cv.blend(wall, NIGHT, np.clip(0.42 - cv.y / 90, 0, 0.4))
    side = np.minimum(cv.x, AIR_W - cv.x)
    cv.blend(wall, NIGHT, np.clip(0.34 - side / 110, 0, 0.34))
    window = d < SUN_R
    rope_or_paper = window & (cv.y < 34) & (cv.rgb.sum(axis=2) > 330)
    cv.alpha[window & ~rope_or_paper & (cv.y > 11)] = 0


# --- roof, walls and floor -------------------------------------------------------------
def front(cv: Canvas) -> None:
    mid = HALL_W / 2
    lac, blk, plaster, wood = LACQUER, BLACK, dusk(PLASTER, 0.2), WOOD
    # Walls: plaster between timbers, on both sides of the gates' columns
    for x0 in (LEFT - 32, LEFT + AIR_W):
        cv.put(cv.box(x0, 84, 32, FLOOR - 48 - 84), plaster, 0.86 - 0.0022 * (cv.y - 84) - 0.2 * (cv.y < TOP + 6))
        bare = cv.box(x0, 84, 32, FLOOR - 132) & (
            noise(cv.x * 0.13, cv.y * 0.13, 5) + 0.4 * noise(cv.x * 0.5, cv.y * 0.5, 6) > 1.12
        )
        cv.put(bare, dusk(rgb("5a3a3c", "7a5248", "9c7058", "b88e6c"), 0.2), 0.5, 0.25)
        for x in (x0, x0 + 26):
            cv.grain(cv.post(x, 84, 6, FLOOR - 48 - 84, lac, 0, 0.4), "y", 0.12, x, 18)
        for y in (150, 184):
            cv.beam(x0, y, 32, 5, lac, 0, 0.4)
        cv.beam(x0 - 3, FLOOR - 52, 38, 6, blk, 0.05, 0.5)  # the lintel over the gate
        for x in (x0 + 4, x0 + 16, x0 + 28):
            cv.ball(x, FLOOR - 49, 1.6, 1.6, GOLD, 0.4)
    # The floor: worn boards, their ends to the front
    boards = cv.box(LEFT - 32, FLOOR, AIR_W + 64, 16)
    n = np.floor((cv.x - LEFT) / 16)
    cv.put(boards, wood, 0.62 + 0.16 * noise(n, n * 0, 4) - (cv.y > FLOOR + 5) * 0.3)
    cv.grain(boards & (cv.y <= FLOOR + 5), "x", 0.16, 3, 11)
    cv.put(cv.box(LEFT - 32, FLOOR, AIR_W + 64, 1.4), wood, 0.96)
    cv.blend(boards & ((cv.x - LEFT) % 16 < 0.8), NIGHT, 0.5)
    cv.blend(boards & (np.abs(cv.y - FLOOR - 5.5) < 0.5), NIGHT, 0.55)
    for k in range(int(AIR_W / 16) + 4):
        cv.ball(LEFT - 24 + k * 16, FLOOR + 10.5, 1.5, 1.5, dusk(GOLD, 0.2), 0.4)
    # Brackets under the eaves
    cv.beam(LEFT - 40, TOP - 9, AIR_W + 80, 9, lac, -0.02, 0.5)
    for x in np.arange(LEFT - 36, LEFT + AIR_W + 36, 14.0):
        cv.put(cv.box(x, TOP - 7, 5, 5), GOLD, 0.62 - 0.2 * (cv.y > TOP - 4.6))
        cv.put(
            cv.poly([(x - 3, TOP - 20), (x + 8, TOP - 20), (x + 5, TOP - 9), (x, TOP - 9)]),
            lac,
            0.8 - (cv.y - TOP + 20) * 0.05,
            0.5,
        )
    # The roof: a wide lower sweep and a steeper upper one, its corners swung up
    for y0, y1, half0, half1, swing in ((48, 96, 150, 262, 16), (14, 58, 92, 172, 11)):
        u = (cv.x - mid) / half1
        lift = swing * np.abs(u) ** 4
        y = cv.y + lift
        k = np.clip((y - y0) / (y1 - y0), 0, 1)
        half = half0 + (half1 - half0) * k**1.7
        m = (y >= y0) & (y < y1) & (np.abs(cv.x - mid) <= half)
        course = np.floor((cv.x - mid) / half * 30 + 0.5)
        ridge = np.abs((cv.x - mid) / half * 30 - course)  # 0 on a row of round tiles, .5 between two
        row = (y - y0) % 7 / 7
        tone = 0.86 - 1.0 * ridge - 0.22 * row - 0.16 * (1 - k) + 0.1 * noise(course, np.floor((y - y0) / 7), 3)
        cv.put(m, blk, tone)
        cv.blend(m & (row > 0.88), NIGHT, 0.35)
        moss = m & (noise(course, np.floor((y - y0) / 7), 9) > 0.9)
        cv.blend(moss, (64, 110, 84), 0.5)
        # The edge: a row of round tile ends over a red board
        edge = (y >= y1 - 1) & (y < y1 + 4) & (np.abs(cv.x - mid) <= half1)
        cv.put(edge, blk, 0.66 - 0.9 * (np.abs(((cv.x - mid) / 8) % 1 - 0.5) - 0.2), 0.5)
        cv.put(
            (y >= y1 + 3.4) & (y < y1 + 7) & (np.abs(cv.x - mid) <= half1 - 4), lac, 0.62 - (y - y1 - 3.4) * 0.14, 0.4
        )
        for s in (-1, 1):  # gold on the corners
            cx, cy = mid + s * (half1 - 1), y1 - swing + 2
            cv.ball(cx, cy, 3.4, 3.4, GOLD, 0.5)
    # The gable between the two, with the crest of the shrine
    gable = cv.poly([(mid - 44, 62), (mid, 26), (mid + 44, 62)])
    cv.put(gable, lac, 0.62 - (cv.y - 26) * 0.006, 0.6)
    inner = cv.poly([(mid - 32, 59), (mid, 33), (mid + 32, 59)])
    cv.put(inner, dusk(WOOD, 0.2), 0.3 + 0.1 * ((cv.x % 4) < 1), 0.5)
    cv.ball(mid, 50, 8.6, 8.6, GOLD, 0.5)
    cv.put(cv.disc(mid, 50, 6.6), blk, 0.2)
    write(cv, "gate", mid - 4.6, 45.4, 9.2, GOLD[3], 0.62)
    for s in (-1, 1):
        cv.limb(((mid, 25), (mid + s * 46, 63)), (2.2, 2.6), GOLD, 0.5)
    # The ridge, a fish of gold on each end
    cv.beam(mid - 88, 9, 176, 8, blk, 0.05, 0.6)
    cv.beam(mid - 88, 9, 176, 2, blk, 0.3)
    for x in np.arange(mid - 80, mid + 82, 16):
        cv.ball(x, 13.4, 1.8, 1.8, GOLD, 0.3)
    for s in (-1, 1):
        x = mid + s * 88
        cv.limb(((x - s * 3, 13), (x + s * 3, 9), (x + s * 1, 1)), (4, 3, 0.6), GOLD, 0.6)
        cv.put(cv.poly([(x + s * 1, 4), (x + s * 7, 0), (x + s * 5, 6)]), GOLD, 0.75, 0.3)
    for s in (-1, 1):
        cv.limb(((mid + s * (LEFT + 88), 91), (mid + s * (LEFT + 88), 98)), (0.5, 0.5), ROPE, 0.3)
    cv.rim(NIGHT, 0.45)
    cv.alpha[cv.box(LEFT, TOP, AIR_W, AIR_H)] = 0
    cv.alpha[cv.box(LEFT - 32, FLOOR - 46, 32, 46) | cv.box(LEFT + AIR_W, FLOOR - 46, 32, 46)] = 0


LANTERN_W, LANTERN_H = 20, 38


def lantern(cv: Canvas, look: int) -> None:
    """A paper lantern on its cord: dark, lit, or with a ghost light in it."""
    ramp = (
        dusk(rgb("5c2434", "7c3444", "a05058", "bc7468", "d09a84"), 0.3),
        rgb("c03a2c", "ee6a34", "ffa648", "ffdc80", "fff8d8"),
        rgb("1c44a8", "2c84e0", "5cc8fa", "b4f2ff", "ffffff"),
    )[look]
    cv.limb(((10, 0), (10, 8)), (0.6, 0.6), ROPE, 0.0)
    d = np.hypot((cv.x - 10) / 9.2, (cv.y - 20) / 11)
    m = cv.put(d <= 1, ramp, (1.04 - 0.62 * d) if look else 0.62 - 0.4 * d + 0.12 * (cv.x - 10) / 9)
    cv.blend(m & ((cv.y - 9) % 3 < 0.6), ramp[0], 0.42)
    ink = (60, 18, 30) if look != 2 else (18, 32, 92)
    if cv.fine:
        write(cv, "gate", 5.6, 15.6, 8.8, ink, 0.6)
    else:  # too coarse for a character: the crest, a ring with a bar
        d = np.hypot(cv.x - 10, cv.y - 20)
        cv.flat((d < 4) & (d > 2.6) | cv.box(9, 17, 2, 6), ink)
    for y in (8, 29.4):
        cv.post(5, y, 10, 2.8, BLACK, 0.05, 0.4)
    cv.limb(((10, 32), (10, 37)), (0.9, 0.5), CLOTH, 0.2)
    cv.rim(NIGHT, 0.4 if look == 0 else 0.2)


def gate(cv: Canvas) -> None:
    """A leaf of the hall's gates: heavy boards, iron bands, a ring; 16x48."""
    wood = rgb("30182a", "54283a", "7c3e40", "a25a4a", "c88460")
    n = np.floor(cv.x / 5.34)
    m = cv.box(0, 0, 16, 48)
    cv.put(m, wood, 0.5 + 0.12 * noise(n, n * 0, 2) + 0.22 * (0.5 - np.abs((cv.x % 5.34) / 5.34 - 0.5)))
    cv.grain(m, "y", 0.2, 3, 10)
    cv.blend(m & (cv.x % 5.34 < 0.6), NIGHT, 0.55)
    for y in (3, 21, 39):
        cv.beam(0, y, 16, 5, BLACK, 0.02, 0.5)
        for x in (3, 8, 13):
            cv.ball(x, y + 2.5, 1.2, 1.2, GOLD, 0.4)
    d = np.hypot(cv.x - 8, cv.y - 32)
    cv.put((d < 3.6) & (d > 2.2), GOLD, 0.7 - (cv.y - 30) * 0.08, 0.5)
    cv.blend(cv.box(0, 0, 1, 48) | cv.box(15, 0, 1, 48), NIGHT, 0.5)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--preview", help="write the hall as it looks at dusk")
    args = ap.parse_args()
    save("entities/boss/hall/back.png", AIR_W, AIR_H, back)
    save("entities/boss/hall/front.png", HALL_W, HALL_H, front)
    for look in range(3):
        save(f"entities/boss/lantern/{look}.png", LANTERN_W, LANTERN_H, lambda cv, k=look: lantern(cv, k))
    save("entities/boss/gate/0.png", 16, 48, gate)
    for sign in STROKES:
        save(f"brush/{sign}.png", 52, 52, lambda cv, s=sign: write(cv, s, 2, 2, 48, (255, 255, 255), 0.6))
    if args.preview:
        out = Image.new("RGB", (HALL_W * 2 + 120, HALL_H * 2 + 160), (150, 46, 88))
        sun = Canvas(HALL_W + 60, HALL_H + 80, 2)
        sun.flat(sun.disc(30 + LEFT + SUN_X, 40 + TOP + SUN_Y, 46), (255, 122, 78))
        pic = sun.image()
        out.paste(pic, (0, 0), pic)
        for name, x, y in (("entities/boss/hall/back", LEFT, TOP), ("entities/boss/hall/front", 0, 0)):
            img = Image.open(os.path.join(HIGH, name + ".png"))
            out.paste(img, ((30 + x) * 2, (40 + y) * 2), img)
        for i, x in enumerate((22, 60, 96, 224, 260, 298)):
            img = Image.open(os.path.join(HIGH, f"entities/boss/lantern/{(1, 2, 0)[i % 3]}.png"))
            out.paste(img, ((30 + LEFT + x - 10) * 2, (40 + TOP + 10) * 2), img)
        for x in (LEFT - 16, LEFT + AIR_W):
            img = Image.open(os.path.join(HIGH, "entities/boss/gate/0.png"))
            out.paste(img, ((30 + x) * 2, (40 + FLOOR - 48) * 2), img)
        for i, sign in enumerate(STROKES):
            img = Image.open(os.path.join(HIGH, f"brush/{sign}.png"))
            out.paste(img, (10 + i * 110, 6), img)
        out.save(args.preview)
    print("the hall is drawn")


if __name__ == "__main__":
    main()
