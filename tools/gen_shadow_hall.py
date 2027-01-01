"""The Red Shadow's hall (scripts/guardians/shadow.py): a shrine that sank with the deepest gate.

    front   the bones of something huge over a roof full of coral, walls of
            sea-worn stone, a floor of slabs (544x288; the hall's air is left clear)
    back    the wall behind the fight: a stone dragon that bites its tail around
            the round opening to the sea, the blades of those who came before,
            an armor nobody came back for, a torn banner (320x160)
    float   a glass float in its net: 0 dark, 1 with the light of the sea, 2 red
    shadow_gate   one leaf of the hall's gates

Usage:
    python tools/gen_shadow_hall.py [--preview PATH]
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
from tools.gen_boss_art import bar  # noqa: E402

AIR_W, AIR_H = 320, 160
LEFT, TOP = 112, 112
HALL_W, HALL_H = LEFT * 2 + AIR_W, TOP + AIR_H + 16
FLOOR = TOP + AIR_H
GATE = (160, 62, 58)  # the round opening: x, y, radius (Sanctum.SUN)
SEA = (14, 40, 66)
HAZE = (74, 124, 142)

STONE = rgb("16283e", "21405a", "32607a", "4c8698", "7cb4ba", "b4dcd6")
DEEP = rgb("101c30", "182c44", "22405a", "305670", "447288")
LACQUER = rgb("2c1230", "4e1c3a", "7c2c44", "a84850", "cc7864")
COPPER = rgb("123038", "1c4c50", "2c7068", "48988a", "82c4ac")
BONE = rgb("3c5468", "6a8a94", "a0bcb8", "d2e2d2", "f6faec")
GOLD = rgb("5e4630", "98743c", "d0a04c", "f2d27c", "fff2c4")
CORAL = rgb("6e2450", "ac3a62", "e46474", "ff9c8c", "ffd4b8")
CORAL2 = rgb("4a2a6e", "7444a0", "a870cc", "d4a4e8", "f2d6fa")
KELP = rgb("0e3438", "164e48", "24705a", "40966a", "78c084")
CLOTH = rgb("56102a", "841c34", "b83040", "e05250", "ff907c")
IRON = rgb("18283c", "2a4258", "46647a", "7494a2", "b4ced0")
GLASS = rgb("143c50", "1e5c6c", "2e8488", "62b8ac", "c0f0dc")


def far(ramp, k: float = 0.34):
    """Back in the hall: toward the color of the sea."""
    return mix(ramp, SEA, k)


# --- things that grow -------------------------------------------------------------------
def coral(cv: Canvas, x: float, y: float, size: float, ramp, seed: int, up: float = -math.pi / 2) -> None:
    """A branching coral, its foot at (x, y)."""

    def branch(px: float, py: float, a: float, length: float, r: float, depth: int, n: int) -> None:
        ex, ey = px + math.cos(a) * length, py + math.sin(a) * length
        cv.limb(((px, py), (ex, ey)), (r, r * 0.8), ramp, 0.35, 0.04 * depth)
        if depth == 0:
            cv.ball(ex, ey, r * 1.1, r * 1.1, ramp, 0.2, 0.2)
            return
        for k, turn in enumerate((-0.52, 0.16, 0.66)):
            if (n * 7 + k * 3 + seed) % 5 == 0 and k:
                continue
            branch(ex, ey, a + turn + 0.12 * math.sin(n + k + seed), length * 0.74, r * 0.78, depth - 1, n * 3 + k)

    branch(x, y, up, size * 0.42, max(0.8, size * 0.1), 2, seed)


def barnacles(cv: Canvas, x: float, y: float, count: int, seed: int, ramp=BONE) -> None:
    for k in range(count):
        a, d = k * 2.4 + seed, 1.9 * math.sqrt(k)
        bx, by, r = x + math.cos(a) * d * 1.3, y + math.sin(a) * d, 1.0 + 0.9 * ((k * 5 + seed) % 3) / 2
        cv.ball(bx, by, r, r * 0.9, ramp, 0.45)
        cv.flat(cv.disc(bx, by - r * 0.2, r * 0.4, r * 0.34), DEEP[0])


def kelp(cv: Canvas, x: float, y: float, length: float, seed: int, ramp=KELP, hang: bool = True) -> None:
    """A strand that hangs (or stands), with its leaves."""
    way = 1 if hang else -1
    points = []
    for k in range(9):
        t = k / 8
        points.append((x + math.sin(t * 5 + seed) * 2.6 * t, y + way * length * t))
    cv.limb(points, [0.9 - 0.06 * k for k in range(9)], ramp, 0.3)
    for k in range(1, 9):
        px, py = points[k]
        for s in (-1, 1):
            if (k + s + seed) % 3:
                tip = (px + s * (4.6 - k * 0.25), py + way * 2.6)
                cv.limb(((px, py), ((px + tip[0]) / 2, py + way * 0.4), tip), (0.5, 1.2, 0.15), ramp, 0.25, 0.1 * s)


def blocks(cv: Canvas, mask, ramp, w: float, h: float, seed: int, base: float = 0.5) -> None:
    """Courses of worn stone blocks."""
    row = np.floor(cv.y / h)
    shift = (row % 2) * w / 2 + 3 * noise(row, row * 0, seed)
    col = np.floor((cv.x + shift) / w)
    u, v = ((cv.x + shift) % w) / w, (cv.y % h) / h
    tone = base + 0.24 * (noise(col, row, seed) - 0.5) + 0.12 * (0.5 - v)
    tone = (
        tone
        + 0.14 * (noise(cv.x * 0.34, cv.y * 0.34, seed + 1) > 0.8)
        - 0.1 * (noise(cv.x * 0.5, cv.y * 0.5, seed + 2) > 0.84)
    )
    cv.put(mask, ramp, tone)
    cv.blend(mask & (v < 0.1), ramp[-1], 0.28)
    cv.blend(mask & ((v > 1 - 0.9 / h) | (u < 0.8 / w)), NIGHT, 0.5)


# --- the wall at the back ------------------------------------------------------------------
def dragon(cv: Canvas) -> None:
    """A stone dragon around the opening: scales, a comb of spines, the head over its own tail."""
    cx, cy, r = GATE
    d = np.hypot(cv.x - cx, cv.y - cy)
    a = np.arctan2(cv.y - cy, cv.x - cx)
    stone = mix(STONE, SEA, 0.1)
    turn = (a + 0.56) % math.tau / math.tau  # 0 at the head, 1 at the tail's tip
    thick = 13.5 - 6.5 * np.clip(turn - 0.55, 0, 1) / 0.45
    # Spines outside
    for k in range(40):
        t = k / 40
        b = -0.56 + t * math.tau
        size = (13.5 - 6.5 * max(0.0, t - 0.55) / 0.45) * 0.42
        rr = r + 13.5 - 6.5 * max(0.0, t - 0.55) / 0.45
        x, y = cx + math.cos(b) * (rr - 1), cy + math.sin(b) * (rr - 1)
        tip = (cx + math.cos(b + 0.09) * (rr + size), cy + math.sin(b + 0.09) * (rr + size))
        cv.limb(((x, y), tip), (2.0, 0.2), stone, 0.4, 0.05)
    body = (d >= r) & (d < r + thick)
    across = (d - r) / thick
    lit = 0.5 + 0.34 * ((cv.x - cx) * 0.42 - (cv.y - cy) * 0.91) / (r + 7) * np.where(across > 0.45, 1, -0.7)
    cv.put(body, stone, lit + 0.12 * (1 - np.abs(across - 0.5) * 2), 0.55)
    # Scales in rows, a smooth belly inside
    n = 96
    for row in range(3):
        rr = (across - 0.34 - row * 0.22) / 0.22
        u = (a / math.tau * n + row * 0.5) % 1 - 0.5
        scale = body & (rr >= 0) & (rr < 1)
        edge = np.abs(np.hypot(u * 1.9, rr) - 0.95) < (0.16 if cv.fine else 0.24)
        cv.blend(scale & edge, NIGHT, 0.42)
        cv.blend(scale & ~edge & (rr > 0.5) & (np.abs(u) < 0.25), STONE[5], 0.22)
    belly = body & (across < 0.3)
    cv.blend(belly & ((a * 30) % 1 < 0.16), NIGHT, 0.45)
    cv.blend(body & (np.abs(across - 0.31) < 0.05), NIGHT, 0.5)


def dragon_head(cv: Canvas) -> None:
    """Upper right, looking up along the ring, its jaws over the tail."""
    stone, k = mix(STONE, SEA, 0.02), 1.3
    ox, oy = GATE[0] + math.cos(-0.56) * (GATE[2] + 8), GATE[1] + math.sin(-0.56) * (GATE[2] + 8)

    def limb(points, radii, ramp=stone, contact: float = 0.5, bias: float = 0.0) -> None:
        cv.limb([(ox + x * k, oy + y * k) for x, y in points], [r * k for r in radii], ramp, contact, bias)

    for n, (dx, dy) in enumerate(((16, -4), (17, 3), (13, 10), (7, 14))):  # the mane
        limb(((3, 1), (8 + n, dy * 0.6), (dx, dy)), (3.4, 2.4, 0.2), bias=0.05 * n - 0.06)
    for dx, dy in ((9, -13), (3, -15)):  # horns
        limb(((2 + dx * 0.2, -4), (3 + dx * 0.7, dy * 0.6), (dx + 5, dy)), (1.9, 1.4, 0.2), mix(BONE, SEA, 0.06), 0.6)
    limb(((-1, 4), (-8, 3.4), (-13, 1.4)), (3.6, 2.6, 1.5), bias=-0.1)  # lower jaw
    limb(((-3, 2.2), (-11, 0.4)), (1.6, 1.2), [NIGHT, DEEP[0]], 0.0)
    limb(((1, -1), (-7, -4), (-15, -5.4)), (6.6, 4.6, 3.0), bias=0.06)  # skull and upper jaw
    limb(((-15.4, -7.2), (-16, -7.6)), (2.0, 1.8), bias=0.16)  # nose
    for n in range(4):
        x, y = -4.6 - n * 2.8, -0.6 - n * 0.9
        limb(((x, y), (x + 0.3, y + 2.8)), (0.8, 0.15), BONE, 0.3, 0.3)
    for n in range(3):
        x, y = -6 - n * 2.6, 2.8 - n * 0.4
        limb(((x, y), (x, y - 2)), (0.7, 0.15), BONE, 0.3, 0.2)
    limb(((3, -6), (-4, -7.8)), (2.0, 1.3), bias=0.2)  # brow
    eye = (ox - 2.6 * k, oy - 4.4 * k)
    cv.flat(cv.disc(*eye, 2.7, 1.9), NIGHT)
    cv.flat(cv.disc(eye[0] - 0.3, eye[1], 1.7, 1.2), (150, 244, 236))
    limb(((-14, -4), (-19, 1), (-16, 7), (-20, 13)), (0.8, 0.7, 0.55, 0.15), bias=0.25)  # whisker
    limb(((5, 2), (6, 5), (3.5, 8)), (1.5, 1.6, 0.3), bias=0.12)


def stuck_blade(cv: Canvas, x: float, y: float, lean: float, length: float, seed: int) -> None:
    """An old katana in the sand, hilt up."""
    a = math.radians(-90 + lean)
    ux, uy = math.cos(a), math.sin(a)
    guard = (x + ux * length, y + uy * length)
    steel = far(IRON, 0.08)
    bar(cv, (x, y), guard, 0.95, 1.05, steel, 0.5, 0.1)
    for k in range(3):
        if noise(np.array(seed), np.array(k), 4) > 0.4:
            p = (x + ux * length * (0.2 + 0.25 * k), y + uy * length * (0.2 + 0.25 * k))
            cv.blend(cv.disc(p[0], p[1], 1.3), (150, 92, 74), 0.5)
    bar(cv, guard, (guard[0] + ux * 1.2, guard[1] + uy * 1.2), 2.5, 2.5, far(GOLD, 0.14), 0.4)
    end = (guard[0] + ux * 8, guard[1] + uy * 8)
    bar(cv, (guard[0] + ux, guard[1] + uy), end, 1.1, 1.1, far((CLOTH, LACQUER, KELP)[seed % 3], 0.14), 0.4)
    if seed % 2:  # a rag on it
        cv.limb(
            (guard, (guard[0] + 3, guard[1] + 3), (guard[0] + 4, guard[1] + 9)), (0.8, 1.2, 0.2), far(CLOTH, 0.16), 0.4
        )


def armor(cv: Canvas, x: float, y: float) -> None:
    """A warrior's armor on its stand, empty, grown over."""
    iron, red, gold, wood = far(IRON, 0.16), far(CLOTH, 0.2), far(GOLD, 0.18), far(LACQUER, 0.3)
    cv.beam(x - 12, y - 3, 24, 3, wood, 0, 0.5)
    cv.post(x - 1.5, y - 40, 3, 38, wood, 0, 0.4)
    for s in (-1, 1):  # skirts
        for k in range(3):
            m = cv.put(
                cv.box(x - 11 + 8 * (s + 1) / 2 * 1.5 - 1 + k * 0, y - 22 + k * 4, 11, 4.4),
                iron,
                0.8 - 0.1 * (cv.y - y + 22 - k * 4),
                0.5,
            )
            cv.put(m & (cv.y > y - 19.4 + k * 4), red, 0.55 - 0.2 * ((cv.x % 2) < 1))
    cv.ball(x, y - 30, 9.4, 10, iron, 0.55)
    for k in range(4):
        cv.blend(cv.disc(x, y - 30, 9.4, 10) & (np.abs(cv.y - y + 36 - k * 4) < 0.6), red[3], 0.75)
    for s in (-1, 1):
        for k in range(3):
            w = 4 + k * 0.7
            m = cv.put(
                cv.box(x + s * 12 - w, y - 39 + k * 3.4, 2 * w, 3.6), iron, 0.85 - 0.14 * (cv.y - y + 39 - k * 3.4), 0.5
            )
            cv.put(m & (cv.y > y - 36.6 + k * 3.4), red, 0.55)
    # The helmet with its crest, a mask under it, nobody behind it
    cv.put(
        cv.poly([(x - 11, y - 43), (x - 7, y - 51), (x + 7, y - 51), (x + 11, y - 43)]),
        iron,
        0.9 - 0.07 * (cv.y - y + 51),
        0.55,
    )
    cv.ball(x, y - 51, 7, 6.4, iron, 0.4, 0.08)
    cv.put(cv.box(x - 4.4, y - 49, 8.8, 6), [NIGHT, DEEP[0]], 0.4)
    cv.put(cv.poly([(x - 4, y - 46), (x + 4, y - 46), (x + 2.6, y - 42), (x - 2.6, y - 42)]), red, 0.6, 0.4)
    for s in (-1, 1):
        cv.limb(((x + s * 1.5, y - 53), (x + s * 7, y - 57), (x + s * 8.6, y - 64)), (1.5, 1.2, 0.2), gold, 0.5, 0.06)
    cv.ball(x, y - 53, 1.8, 1.8, gold, 0.4)
    barnacles(cv, x - 10, y - 30, 8, 3, far(BONE, 0.2))
    barnacles(cv, x + 8, y - 15, 6, 5, far(BONE, 0.2))
    coral(cv, x + 13, y - 1, 13, far(CORAL, 0.16), 2)


def banner(cv: Canvas, x: float, y: float, w: float, h: float, seed: int) -> None:
    """The Red Clan's banner, torn, with its mark: a flame in a ring."""
    red = far(CLOTH, 0.12)
    edge = y + h - 9 * noise(np.floor(cv.x / 2.4), np.floor(cv.x * 0), seed) - 5 * np.abs(((cv.x - x) / w) % 1 - 0.5)
    wave = np.sin((cv.y - y) * 0.11 + seed) * 1.6 * (cv.y - y) / h
    m = (cv.x >= x + wave) & (cv.x < x + w + wave) & (cv.y >= y) & (cv.y < edge)
    m &= ~((noise(np.floor(cv.x / 2), np.floor(cv.y / 3.2), seed + 4) > 0.955) & (cv.y > y + h * 0.45))
    cv.put(m, red, 0.66 - 0.2 * (cv.y - y) / h + 0.2 * np.sin((cv.x - x - wave) * 0.7 + 0.6), 0.5)
    cx, cy = x + w / 2, y + h * 0.36
    d = np.hypot(cv.x - cx, cv.y - cy)
    ink = far(rgb("fff0d8"), 0.2)[0]
    cv.flat(m & (np.abs(d - 8) < 1.1), ink)
    for s, tall in ((-2.6, 5), (0.2, 9), (2.8, 6)):
        cv.flat(m & cv.poly([(cx + s - 1.9, cy + 4.4), (cx + s + 1.9, cy + 4.4), (cx + s + 0.5, cy + 4.4 - tall)]), ink)
    cv.beam(x - 3, y - 2.4, w + 6, 3, far(LACQUER, 0.2), 0.1, 0.5)
    for s in (x - 3, x + w + 3):
        cv.ball(s, y - 1, 1.8, 1.8, far(GOLD, 0.1), 0.4)


def back(cv: Canvas) -> None:
    wall = cv.box(0, 0, AIR_W, AIR_H)
    blocks(cv, wall, far(DEEP, 0.1), 26, 13, 5, 0.46)
    # Two niches with a darker ground, so that what stands in them shows
    for x in (18, 250):
        m = cv.box(x, 30, 52, 130) | cv.disc(x + 26, 30, 26, 14)
        cv.put(
            m,
            far(DEEP, 0.3),
            0.34 - 0.0012 * (cv.y - 30) + 0.1 * (noise(np.floor(cv.x / 9), np.floor(cv.y / 12), 8) - 0.5),
            0.5,
        )
        ring = (cv.box(x - 3, 30, 58, 130) | cv.disc(x + 26, 30, 29, 17)) & ~m
        cv.put(ring, far(STONE, 0.3), 0.62 - 0.002 * cv.y, 0.4)
        cv.blend(ring & ((cv.y + np.abs(cv.x - x - 26) * 0.4) % 11 < 0.8), NIGHT, 0.45)
    armor(cv, 46, 158)
    banner(cv, 262, 52, 28, 74, 3)
    for k, (x, lean) in enumerate(((256, -7), (270, 5), (284, -3), (295, 9))):
        stuck_blade(cv, x, 160, lean, 15 + (k * 5) % 8, k + 1)
    # The step before the opening and the blades of those who came before
    stone = far(STONE, 0.22)
    for x, y, w, h in ((84, 148, 152, 12), (94, 138, 132, 10)):
        m = cv.put(cv.box(x, y, w, h), stone, 0.72 - 0.05 * (cv.y - y), 0.5)
        cv.blend(m & ((cv.x - x + y) % 22 < 0.8), NIGHT, 0.45)
        cv.put(cv.box(x - 1, y, w + 2, 1.6), stone, 0.95)
    dragon(cv)
    for k, (x, lean) in enumerate(
        ((103, -9), (114, 4), (126, -4), (139, 8), (182, -7), (194, 3), (205, -3), (217, 10))
    ):
        stuck_blade(cv, x, 139, lean, 11 + (k * 7) % 9, k)
    cv.blend(cv.box(96, 108, 128, 30) & (np.hypot(cv.x - GATE[0], cv.y - GATE[1]) > GATE[2] + 13), (22, 56, 82), 0.36)
    sand = (cv.y > 155.5 - 2.4 * np.sin(cv.x * 0.045 + 1) - 1.6 * np.sin(cv.x * 0.11)) & wall
    cv.put(sand, far(rgb("3a5664", "587a80", "7c9c98", "a4bcac"), 0.22), 0.8 - 0.08 * (cv.y - 152))
    # Pillars of old lacquer, scraped and grown over
    lac = far(LACQUER, 0.22)
    for x in (4, 74, 236, 306):
        m = cv.post(x, 0, 10, AIR_H, lac, 0.04, 0.4)
        cv.grain(m, "y", 0.18, int(x), 16)
        bare = m & (noise(np.floor(cv.x / 2), np.floor(cv.y / 7), 11) > 0.84)
        cv.put(bare, far(STONE, 0.3), 0.4)
        cv.put(cv.box(x - 2, AIR_H - 9, 14, 9), far(STONE, 0.2), 0.8 - (cv.y - AIR_H + 9) * 0.06, 0.45)
        for y in (15, 104):
            cv.post(x - 1, y, 12, 3.6, far(GOLD, 0.3), 0.02, 0.4)
    barnacles(cv, 9, 146, 12, 1, far(BONE, 0.16))
    barnacles(cv, 79, 138, 9, 2, far(BONE, 0.16))
    barnacles(cv, 241, 144, 13, 4, far(BONE, 0.16))
    barnacles(cv, 311, 128, 8, 6, far(BONE, 0.16))
    coral(cv, 84, 158, 17, far(CORAL2, 0.12), 1)
    coral(cv, 236, 158, 20, far(CORAL, 0.1), 4)
    coral(cv, 304, 159, 14, far(CORAL2, 0.12), 3)
    # A beam with a net over it
    cv.beam(0, 0, AIR_W, 10, lac, 0.0, 0.6)
    for x in range(8, AIR_W, 16):
        cv.put(cv.box(x, 3, 4, 4), far(GOLD, 0.24), 0.6 - 0.12 * ((cv.x - x > 2) | (cv.y > 5)))
    net = far(BONE, 0.3)
    for x0, x1, sag in ((14, 74, 15), (246, 306, 17)):
        for row in range(3):
            pts = []
            for k in range(9):
                t = k / 8
                pts.append((x0 + (x1 - x0) * t, 9 + row * 4.4 + (sag - row * 2) * 4 * t * (1 - t) * 0.5))
            cv.limb(pts, [0.5] * 9, net, 0.2, -0.1)
    for k, x in enumerate((16, 69, 100, 222, 251, 303)):
        kelp(cv, x, 9, 20 + (k * 13) % 23, k, far(KELP, 0.12))
    cv.blend(wall, NIGHT, np.clip(0.34 - cv.y / 100, 0, 0.34))
    side = np.minimum(cv.x, AIR_W - cv.x)
    cv.blend(wall, NIGHT, np.clip(0.3 - side / 120, 0, 0.3))
    # The light of the sea falls in and along the wall
    cx, cy, r = GATE
    d = np.hypot(cv.x - cx, cv.y - cy)
    cv.blend(wall & (d > r), (150, 232, 232), np.clip(0.26 - (d - r) / 220, 0, 0.26))
    hole = (d < r) & (cv.y > 10)
    # Where the two fight the wall stays calm: a haze of the sea's light lies over it, so
    # that the dark warrior stands out and nothing behind him looks like a blade
    haze = np.clip((cv.y - 84) / 34, 0, 1)
    grey = cv.rgb.astype(float).mean(axis=2, keepdims=True)
    k = (0.55 * haze)[..., None]
    cv.rgb[...] = np.where((wall & ~hole)[..., None], cv.rgb * (1 - k) + grey * k, cv.rgb).astype(cv.rgb.dtype)
    cv.blend(wall & ~hole, HAZE, 0.62 * haze)
    cv.alpha[hole] = 0
    dragon_head(cv)


# --- bones, roof, walls and floor -------------------------------------------------------------
def front(cv: Canvas) -> None:
    mid = HALL_W / 2
    # The ribs of a leviathan, from its spine over the roof down into the ground
    for s in (-1, 1):
        for k in range(4):
            x0, x1 = mid + s * (18 + k * 44), mid + s * (150 + k * 36)
            points = []
            for i in range(11):
                t = i / 10
                points.append((x0 + (x1 - x0) * math.sin(t * math.pi / 2) ** 0.8, 16 + k * 4 + (210 + k * 16) * t**2.1))
            cv.limb(
                points, [5.6 - 0.34 * i for i in range(10)] + [0.6], mix(BONE, SEA, 0.12 + 0.07 * (3 - k)), 0.5, 0.02
            )
    for k in range(-9, 10):  # the spine
        x, y = mid + k * 23, 15 + abs(k) ** 1.6 * 0.5
        cv.limb(((x, y - 2), (x + k * 0.8, y - 12 + abs(k) * 0.5)), (3, 0.6), mix(BONE, SEA, 0.12), 0.5)
        cv.ball(x, y, 8.6, 6.4, mix(BONE, SEA, 0.06), 0.55)
        cv.blend(cv.disc(x, y + 1.6, 4.4, 2.2), NIGHT, 0.3)
    # Walls of worn stone, both sides of the gates' columns
    for x0 in (LEFT - 32, LEFT + AIR_W):
        m = cv.box(x0, 84, 32, FLOOR - 48 - 84)
        blocks(cv, m, STONE, 17, 12, 3, 0.5)
        for x in (x0, x0 + 27):
            cv.grain(cv.post(x, 84, 5, FLOOR - 48 - 84, mix(LACQUER, SEA, 0.1), 0.05, 0.4), "y", 0.16, x, 14)
        cv.beam(x0 - 3, FLOOR - 52, 38, 6, mix(LACQUER, SEA, 0.1), 0.08, 0.5)
        for x in (x0 + 4, x0 + 16, x0 + 28):
            cv.ball(x, FLOOR - 49, 1.6, 1.6, GOLD, 0.4)
        # A round hole with a grating
        d = np.hypot(cv.x - x0 - 16, cv.y - 140)
        cv.put((d < 9) & (d >= 6.4), STONE, 0.8 - 0.03 * (cv.y - 131), 0.5)
        cv.put(d < 6.4, [NIGHT, DEEP[0]], 0.3)
        for k in (-3, 0, 3):
            cv.put((d < 6.4) & (np.abs(cv.x - x0 - 16 - k) < 0.7), IRON, 0.5)
    barnacles(cv, LEFT - 22, 196, 14, 2)
    barnacles(cv, LEFT + AIR_W + 9, 186, 12, 5)
    barnacles(cv, LEFT + AIR_W + 24, 118, 9, 1)
    kelp(cv, LEFT - 8, 112, 54, 2)
    kelp(cv, LEFT + AIR_W + 20, 150, 50, 5)
    # The floor: great slabs, sand in their joints
    slabs = cv.box(LEFT - 32, FLOOR, AIR_W + 64, 16)
    n = np.floor((cv.x - LEFT) / 32)
    cv.put(slabs, STONE, 0.56 + 0.14 * (noise(n, n * 0, 4) - 0.5) - (cv.y > FLOOR + 6) * 0.26)
    cv.put(cv.box(LEFT - 32, FLOOR, AIR_W + 64, 1.5), STONE, 0.94)
    cv.blend(slabs & ((cv.x - LEFT) % 32 < 1), NIGHT, 0.55)
    cv.blend(slabs & (np.abs(cv.y - FLOOR - 6.5) < 0.5), NIGHT, 0.5)
    for k in range(12):  # waves cut into their ends
        for j in range(3):
            d = np.hypot(cv.x - LEFT + 16 - k * 32, (cv.y - FLOOR - 16))
            cv.blend(slabs & (cv.y > FLOOR + 7) & (np.abs(d - 3 - j * 3) < 0.55), STONE[5], 0.34)
    chips = slabs & (noise(cv.x * 0.4, cv.y * 0.4, 9) > 0.93)
    cv.blend(chips, NIGHT, 0.3)
    # The eaves and their brackets
    lac = mix(LACQUER, SEA, 0.08)
    cv.beam(LEFT - 36, TOP - 9, AIR_W + 72, 9, lac, 0.02, 0.5)
    for x in np.arange(LEFT - 32, LEFT + AIR_W + 32, 15.0):
        cv.put(cv.box(x, TOP - 7, 5, 5), GOLD, 0.66 - 0.2 * (cv.y > TOP - 4.6))
        cv.put(
            cv.poly([(x - 3, TOP - 19), (x + 8, TOP - 19), (x + 5, TOP - 9), (x, TOP - 9)]),
            lac,
            0.84 - (cv.y - TOP + 19) * 0.05,
            0.5,
        )
    # One heavy sweep of copper tiles gone green; a piece of it has fallen in
    y0, y1, half0, half1, swing = 34, 95, 118, 222, 20
    u = (cv.x - mid) / half1
    y = cv.y + swing * np.abs(u) ** 3.4
    k = np.clip((y - y0) / (y1 - y0), 0, 1)
    half = half0 + (half1 - half0) * k**1.9
    m = (y >= y0) & (y < y1) & (np.abs(cv.x - mid) <= half)
    course = np.floor((cv.x - mid) / half * 24 + 0.5)
    ridge = np.abs((cv.x - mid) / half * 24 - course)
    row = np.floor((y - y0) / 7.6)
    step = (y - y0) % 7.6 / 7.6
    broken = m & (np.hypot((cv.x - mid - 128) / 27, (cv.y - 66) / 13) + 0.34 * noise(course, row, 21) < 1.1)
    tone = 0.88 - 0.95 * ridge - 0.24 * step - 0.14 * (1 - k) + 0.16 * (noise(course, row, 3) - 0.5)
    cv.put(m, COPPER, tone)
    cv.blend(m & (step > 0.87), NIGHT, 0.4)
    cv.blend(m & (noise(course, row, 9) > 0.86), (126, 74, 62), 0.45)  # where the green has come off
    cv.put(broken, [NIGHT, DEEP[0], DEEP[1]], 0.5 + 0.4 * noise(cv.x / 3, cv.y / 3, 2), 0.6)
    for j in range(4):  # rafters in the hole
        cv.put(broken & (np.abs(cv.x - mid - 108 - j * 13 - (cv.y - 66) * 0.3) < 1.3), lac, 0.5)
    edge = (y >= y1 - 1) & (y < y1 + 4) & (np.abs(cv.x - mid) <= half1)
    cv.put(edge, COPPER, 0.72 - 0.9 * (np.abs(((cv.x - mid) / 9) % 1 - 0.5) - 0.2), 0.5)
    cv.put((y >= y1 + 3.4) & (y < y1 + 7) & (np.abs(cv.x - mid) <= half1 - 4), lac, 0.66 - (y - y1 - 3.4) * 0.14, 0.4)
    # Its ridge, a wave at each end
    cv.beam(mid - 116, 28, 232, 8, COPPER, 0.08, 0.6)
    cv.beam(mid - 116, 28, 232, 1.8, COPPER, 0.4)
    for x in np.arange(mid - 108, mid + 110, 18):
        cv.ball(x, 32.4, 1.9, 1.9, GOLD, 0.3)
    for s in (-1, 1):
        x = mid + s * 116
        cv.limb(
            ((x - s * 8, 32), (x + s * 4, 30), (x + s * 9, 22), (x + s * 3, 17), (x - s * 1, 21)),
            (4, 4, 3, 2, 0.8),
            GOLD,
            0.6,
        )
        cx, cy = mid + s * (half1 - 1), y1 - swing + 3
        cv.ball(cx, cy, 3.4, 3.4, GOLD, 0.5)
    # The sign over the middle
    cv.put(cv.box(mid - 20, 48, 40, 30), lac, 0.5, 0.6)
    cv.put(cv.box(mid - 17.5, 50.5, 35, 25), DEEP, 0.3, 0.4)
    from tools.gen_hall_art import write

    write(cv, "gate", mid - 10.5, 52.6, 21, GOLD[3], 0.66)
    for cx, cy in ((mid - 20, 48), (mid + 20, 48), (mid - 20, 78), (mid + 20, 78)):
        cv.ball(cx, cy, 2, 2, GOLD, 0.4)
    # What has settled on it
    coral(cv, mid - 92, 47, 25, CORAL, 1)
    coral(cv, mid - 72, 45, 15, CORAL2, 3)
    coral(cv, mid + 86, 50, 22, CORAL2, 2)
    coral(cv, mid + 168, 82, 20, CORAL, 4)
    coral(cv, mid - 186, 84, 19, CORAL2, 5)
    barnacles(cv, mid - 140, 74, 13, 3)
    barnacles(cv, mid + 60, 82, 9, 4)
    for j, x in enumerate((-196, -160, -36, 44, 104, 132, 190)):
        kelp(cv, mid + x, 88 if abs(x) < 150 else 82, 16 + (j * 11) % 17, j)
    cv.rim(NIGHT, 0.45)
    cv.alpha[cv.box(LEFT, TOP, AIR_W, AIR_H)] = 0
    cv.alpha[cv.box(LEFT - 32, FLOOR - 46, 32, 46) | cv.box(LEFT + AIR_W, FLOOR - 46, 32, 46)] = 0


FLOAT_W, FLOAT_H = 22, 38


def glass_float(cv: Canvas, look: int) -> None:
    """A fisher's glass float in its net, on a cord."""
    ramp = (far(GLASS, 0.3), rgb("1c6c7c", "34a8a4", "7ce0cc", "c8fce4", "ffffff"),
            rgb("8c1832", "d83a3c", "ff7c50", "ffc27c", "fff4d4"))[look]  # fmt: skip
    cord = far(BONE, 0.34)
    cv.limb(((11, 0), (11, 11)), (0.6, 0.6), cord, 0.0)
    d = np.hypot((cv.x - 11) / 9, (cv.y - 21) / 9)
    m = cv.put(d <= 1, ramp, (1.02 - 0.6 * d) if look else 0.5 - 0.3 * d + 0.3 * (cv.y - 14) / 16)
    cv.flat(cv.disc(7.6, 16.8, 2.1, 1.4), ramp[4])
    for k in (-1, 0, 1):  # the net
        bow = k * 5.4 * np.sqrt(np.clip(1 - ((cv.y - 21) / 9) ** 2, 0, 1))
        cv.blend(m & (np.abs(cv.x - 11 - bow) < 0.5), cord[0] if look else NIGHT, 0.5)
        bow = k * 5.0 + 1.4 * (1 - ((cv.x - 11) / 9) ** 2)
        cv.blend(m & (np.abs(cv.y - 21 - bow) < 0.5), cord[0] if look else NIGHT, 0.5)
    cv.ball(11, 11.6, 2, 1.6, cord, 0.4)
    cv.ball(11, 30.6, 2, 1.5, cord, 0.4)
    for s in (-1, 0, 1):
        cv.limb(((11, 31.4), (11 + s * 1.6, 37)), (0.6, 0.3), cord, 0.2)
    cv.rim(NIGHT, 0.4 if look == 0 else 0.2)


def gate(cv: Canvas) -> None:
    """A leaf of the gates: a grating of bronze in a stone frame; 16x48."""
    m = cv.box(0, 0, 16, 48)
    cv.put(m, mix(COPPER, SEA, 0.2), 0.24)
    for x in (1, 6, 11):
        cv.post(x, 0, 4, 48, COPPER, 0.1, 0.5)
    for y in (4, 22, 40):
        cv.beam(0, y, 16, 4.4, COPPER, 0.05, 0.55)
        for x in (3, 8, 13):
            cv.ball(x, y + 2.2, 1.3, 1.3, GOLD, 0.4)
    d = np.hypot(cv.x - 8, cv.y - 32)
    cv.put(d < 5.4, COPPER, 0.8 - 0.06 * (cv.y - 27), 0.6)
    cv.put((d < 3.4) & (d > 2), GOLD, 0.75, 0.4)
    barnacles(cv, 4, 45, 5, 2)
    cv.blend(cv.box(0, 0, 1, 48) | cv.box(15, 0, 1, 48), NIGHT, 0.5)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="write the hall as it stands in the sea")
    args = ap.parse_args()
    save("entities/boss/shadow_hall/back.png", AIR_W, AIR_H, back)
    save("entities/boss/shadow_hall/front.png", HALL_W, HALL_H, front)
    for look in range(3):
        save(f"entities/boss/float/{look}.png", FLOAT_W, FLOAT_H, lambda cv, k=look: glass_float(cv, k))
    save("entities/boss/shadow_gate/0.png", 16, 48, gate)
    if args.preview:
        out = Image.new("RGB", (HALL_W * 2, HALL_H * 2), (30, 96, 130))
        sun = Canvas(HALL_W, HALL_H, 2)
        sun.flat(sun.disc(LEFT + GATE[0], TOP + GATE[1], 70), (120, 214, 224))
        pic = sun.image()
        out.paste(pic, (0, 0), pic)
        for name, x, y in (("shadow_hall/back", LEFT, TOP), ("shadow_hall/front", 0, 0)):
            img = Image.open(os.path.join(HIGH, "entities/boss", name + ".png"))
            out.paste(img, (x * 2, y * 2), img)
        for i, x in enumerate((22, 46, 70, 250, 274, 298)):
            img = Image.open(os.path.join(HIGH, f"entities/boss/float/{(1, 2, 0)[i % 3]}.png"))
            out.paste(img, ((LEFT + x - 11) * 2, (TOP + 9) * 2), img)
        for x in (LEFT - 16, LEFT + AIR_W):
            img = Image.open(os.path.join(HIGH, "entities/boss/shadow_gate/0.png"))
            out.paste(img, (x * 2, (FLOOR - 48) * 2), img)
        out.save(args.preview)
    print("the hall is drawn")


if __name__ == "__main__":
    main()
