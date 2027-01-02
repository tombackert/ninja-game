"""The hall of the Lamplighter (scripts/guardians/lamp.py): the lamp room of the Beacon.

Its window goes all the way round, and in the middle stands the great lens, rings of cut
glass in a cage of brass. Everything in it still turns: behind the wall runs the
clockwork, and the lamp is clean, for the ships that do not come.

    lamp_hall   back (320x160, the wall at the back) and front (544x288: dome, walls, floor)
    lens, lens_lit, lens_rage   the great lens, dull, burning and with ghost light, four
                steps of its turn (80x108; its light sits LENS_LIGHT px under its top)
    globe       a lamp of glass on a chain, dark, lit, and with ghost light
    lamp_gate   a leaf of the gates

Usage:
    python tools/gen_lamp_hall.py [--preview /path/to/hall.png]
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
from tools.gen_boss_art import bar, flame  # noqa: E402
from tools.gen_lamp_art import BRASS, GHOST, WARM  # noqa: E402
from tools.gen_shadow_hall import AIR_H, AIR_W, FLOOR, HALL_H, HALL_W, LEFT, TOP, blocks  # noqa: E402

OPEN = (54, 6, 266, 112)  # the window: left, top, right, sill
SILL = 112
LENS_W, LENS_H, LENS_LIGHT = 80, 108, 50

STONE = rgb("3c2438", "5c3a4c", "845860", "ae7c74", "d8a890", "f6d8b8")
WALL = rgb("321e34", "462c44", "5c3e54", "765468", "967484")
SLAB = rgb("5e4658", "745a6a", "8a6e7a", "a0848a", "c4a8a4")
DARK = rgb("1c1026", "2a1a34", "3c2744", "523a58")
COPPER = rgb("1c4450", "2c6868", "4c9484", "84c0a4", "cceccc")  # the dome, gone green
STEEL = rgb("322c44", "504c68", "787894", "a8acc0", "e0e4ec")
GLASS = rgb("3c4870", "5c7898", "8cb0c0", "c4e0e0", "ffffff")
NIGHTS = rgb("141234", "20204c", "343468")


def opening(cv: Canvas, grow: float = 0.0) -> np.ndarray:
    """Straight sides, a flat arch on top."""
    x0, y0, x1, y1 = OPEN
    u = (cv.x - (x0 + x1) / 2) / ((x1 - x0) / 2 + grow)
    top = y0 - grow + 26 * np.clip(1 - np.sqrt(np.clip(1 - u * u, 0, 1)), 0, 1)
    return (np.abs(u) < 1) & (cv.y > top) & (cv.y < y1)


def gear(cv: Canvas, x: float, y: float, r: float, teeth: int, ramp, turn: float = 0.0, spokes: int = 5) -> None:
    dx, dy = cv.x - x, cv.y - y
    d, a = np.hypot(dx, dy), np.arctan2(dy, dx) + turn
    tooth = np.mod(a * teeth / math.tau, 1) < 0.5
    lit = 0.58 + 0.24 * (dx - dy) / (r * 1.4)
    rim = (d < r + 1.9 * tooth) & (d > r * 0.72)
    cv.put(rim, ramp, lit, 0.5)
    for k in range(spokes):
        b = k * math.tau / spokes - turn
        bar(cv, (x, y), (x + math.cos(b) * r * 0.76, y + math.sin(b) * r * 0.76), r * 0.1, r * 0.08, ramp, 0.5)
    cv.put(d < r * 0.24, ramp, lit + 0.1, 0.5)
    cv.flat(d < r * 0.09, NIGHT)


def back(cv: Canvas) -> None:
    wall = cv.box(0, 0, AIR_W, AIR_H)
    blocks(cv, wall, WALL, 30, 13, 17, 0.5)
    for s, x0 in ((-1, 2), (1, 278)):  # the clockwork, in two cases
        case = cv.box(x0, 20, 40, SILL - 20)
        cv.put(cv.box(x0 - 2, 17, 44, SILL - 17), BRASS, 0.5 - 0.002 * cv.y, 0.5)
        cv.put(case, DARK, 0.6 - 0.005 * (cv.y - 20), 0.5)
        mid = x0 + 20
        gear(cv, mid - s * 7, 42, 15, 18, STEEL, 0.1)
        gear(cv, mid + s * 11, 63, 9, 12, BRASS, 0.3, 4)
        gear(cv, mid - s * 8, 79, 11, 14, BRASS, 0.0)
        gear(cv, mid + s * 9, 29, 6.5, 9, BRASS, 0.2, 3)
        for dx, long in ((-s * 12 - 3, 101), (s * 11, 92)):  # weights
            cv.flat(cv.box(mid + dx - 0.4, 84, 0.9, long - 84), BRASS[2])
            cv.post(mid + dx - 3, long - 4, 6, 12, STEEL, 0.0, 0.4)
        for k in range(1, 4):
            cv.blend(cv.box(x0 + k * 10 - 0.5, 20, 1, SILL - 20), BRASS[3], 0.55)
        cv.beam(x0 - 3, 15, 46, 4, BRASS, 0.05, 0.5)
        for x in (x0 - 0.5, x0 + 40.5):
            for y in (24, 48, 72, 96):
                cv.ball(x, y, 1.1, 1.1, BRASS[2:], 0.3)
    hole, frame = opening(cv), opening(cv, 6.5)
    cv.put(frame, BRASS, 0.74 - 0.004 * cv.y + 0.0012 * (cv.x - 160), 0.6)
    cv.blend(frame & ~opening(cv, 2), BRASS[1], 0.4)
    for k in range(13):  # rivets along the arch
        u = -0.97 + k * 1.94 / 12
        y = OPEN[1] - 3.6 + 26 * (1 - math.sqrt(max(0.0, 1 - (u * 0.97) ** 2)))
        cv.ball(160 + u * 109, y, 1.3, 1.3, BRASS[2:], 0.4)
    cv.alpha[hole] = 0
    for x in (90, 125, 195, 230):  # bars of the window; they lean as in every lamp room
        lean = (x - 160) * 0.1
        cv.limb(((x + lean * 0.6, 4), (x - lean * 0.4, SILL)), (1.5, 1.5), BRASS, 0.0)
    for y in (42, 78):
        m = hole & (np.abs(cv.y - y) < 1.0)
        cv.put(m, BRASS, 0.8 - 0.3 * (cv.y - y))
    # The low wall: smooth slabs, nothing on them. This is what the fight stands before
    low = cv.box(0, SILL + 4, AIR_W, 44)
    n = np.floor((cv.x + 20) / 40)
    cv.put(low, SLAB, 0.66 + 0.05 * (noise(n, n * 0, 3) - 0.5) - 0.002 * (cv.y - 116), 0.4)
    cv.blend(low & ((cv.x + 20) % 40 < 0.8), NIGHT, 0.2)
    cv.beam(0, 155, AIR_W, 5, STONE, -0.3, 0.3)
    cv.blend(cv.box(0, 155, AIR_W, 0.8), BRASS[3], 0.6)
    cv.beam(0, SILL, AIR_W, 5, STONE, 0.0, 0.5)
    cv.blend(cv.box(0, SILL + 1.6, AIR_W, 1.0), BRASS[3], 0.7)
    cv.blend(cv.box(0, SILL + 5, AIR_W, 1.6), NIGHT, 0.34)
    side = np.minimum(cv.x, AIR_W - cv.x)
    cv.blend(wall & (cv.y < SILL) & ~hole, NIGHT, np.clip(0.34 - cv.y / 110, 0, 0.34))
    cv.blend(wall, NIGHT, np.clip(0.2 - side / 150, 0, 0.2))


# --- dome, walls and floor ---------------------------------------------------------------------
def dome(cv: Canvas) -> None:
    mid = HALL_W / 2
    # The ball on top, the rod, the arms of the mast
    cv.limb(((mid, 2), (mid, 30)), (0.6, 1.4), STEEL, 0.3)
    for y, half in ((8, 7), (14, 11), (20, 7)):
        cv.limb(((mid - half, y), (mid + half, y)), (0.7, 0.7), STEEL, 0.3)
        for s in (-1, 1):
            cv.ball(mid + s * half, y, 1.5, 1.5, BRASS[2:], 0.3)
    cv.ball(mid, 31, 6, 6, BRASS, 0.5)
    for s in (-1, 1):  # the tail of the vane
        cv.put(cv.poly([(mid + s * 3, 25), (mid + s * 13, 25 + s), (mid + s * 3, 27.5)]), BRASS, 0.6, 0.3)
    u = (cv.x - mid) / 150
    top = 36 + 50 * (1 - np.sqrt(np.clip(1 - u * u, 0, 1))) ** 0.94
    m = (np.abs(u) < 1) & (cv.y > top) & (cv.y < 86)
    cv.put(m, COPPER, 0.66 + 0.1 * u - 0.3 * u * u - 0.004 * (cv.y - 40), 0.5)
    streak = noise(cv.x * 0.4, cv.y * 0.02, 7) > 0.72
    cv.blend(m & streak, COPPER[3], 0.3)
    cv.blend(m & (noise(cv.x * 0.3, cv.y * 0.3, 8) > 0.9), BRASS[1], 0.4)
    for k in range(-5, 6):  # ribs
        a = k / 5.4
        rib = m & (np.abs(u - a * np.sqrt(np.clip((cv.y - 34) / 52, 0, 1))) < 0.0085)
        cv.put(rib, COPPER, 0.9 - 0.3 * abs(a))
        cv.blend(cv.edge(rib, -1, 0), NIGHT, 0.5)
    for k in (-3.5, -1.2, 1.2, 3.5):  # round panes that light the works
        x = mid + k * 27
        y = 68 + abs(k) * 1.6
        cv.ball(x, y, 7.4, 7.4, BRASS, 0.5)
        cv.put(cv.disc(x, y, 5.2), WARM, 0.62 - 0.06 * np.hypot(cv.x - x + 1, cv.y - y + 1))
        cv.flat(cv.disc(x, y, 5.2) & ((np.abs(cv.x - x) < 0.5) | (np.abs(cv.y - y) < 0.5)), BRASS[0])
    for s in (-1, 1):  # shoulders of stone on both sides, a gallery along them
        x0 = mid + s * 150
        block = cv.box(min(x0, x0 + s * 50), 78, 50, 26)
        blocks(cv, block, STONE, 22, 9, 31 + s, 0.52)
        cv.beam(min(x0, x0 + s * 54), 76, 54, 4, STONE, 0.1, 0.5)
        for k in range(8):
            x = x0 + s * (4 + k * 6.6)
            cv.limb(((x, 62), (x, 76)), (0.6, 0.6), BRASS, 0.3)
        cv.limb(((x0 + s * 2, 62), (x0 + s * 53, 62)), (1.1, 1.1), BRASS, 0.3)
        cv.limb(((x0 + s * 2, 69), (x0 + s * 53, 69)), (0.5, 0.5), BRASS, 0.3)
        # A horn for the fog, and a small lamp at the end
        hx = x0 + s * 24
        cv.put(cv.poly([(hx - s * 8, 58), (hx - s * 8, 54), (hx + s * 12, 47), (hx + s * 12, 63)]), BRASS,
               0.8 - 0.05 * (cv.y - 48), 0.5)  # fmt: skip
        cv.flat(cv.disc(hx + s * 12, 55, 2, 7), BRASS[0])
        bar(cv, (hx - s * 3, 58), (hx - s * 3, 76), 1.6, 2.2, BRASS, 0.4)
        ex = x0 + s * 50
        cv.ball(ex, 56, 4.4, 5, WARM, 0.5, 0.2)
        cv.beam(ex - 4, 60, 8, 2.4, BRASS, 0.0, 0.4)
        cv.beam(ex - 4, 50, 8, 2, BRASS, 0.0, 0.4)
    # The ring the dome turns on, with the hours of a tide nobody knows
    cv.beam(mid - 152, 86, 304, 8, BRASS, 0.0, 0.5)
    for k in range(38):
        x = mid - 148 + k * 8
        cv.blend(cv.box(x, 87.6, 1 + (k % 4 == 0), 4.6), BRASS[0], 0.8)
    cv.beam(mid - 160, 94, 320, 10, STONE, 0.0, 0.5)
    d = np.hypot(cv.x - mid, cv.y - 78)
    cv.put(d < 21, BRASS, 0.74 - 0.018 * (cv.y - 78) + 0.008 * (cv.x - mid), 0.6)
    cv.put(d < 17.4, NIGHTS, 0.66 - 0.02 * (cv.y - 78), 0.4)
    for k in range(24):
        a = k * math.tau / 24
        cv.ball(mid + math.cos(a) * 19.2, 78 + math.sin(a) * 19.2, 0.8, 0.8, BRASS[3:], 0.2)
    from tools.gen_hall_art import write

    write(cv, "lamp", mid - 10.5, 67.4, 21, BRASS[4], 0.72)


def front(cv: Canvas) -> None:
    mid = HALL_W / 2
    dome(cv)
    cv.beam(LEFT - 36, TOP - 9, AIR_W + 72, 9, STONE, 0.05, 0.5)
    for x in np.arange(LEFT - 30, LEFT + AIR_W + 30, 16.0):
        cv.put(cv.box(x, TOP - 6.6, 11, 4.4), BRASS, 0.74 - 0.1 * (cv.y - TOP + 6.6))
        cv.blend(cv.box(x + 1.4, TOP - 5.2, 8.2, 1.6), BRASS[0], 0.6)
    for s, x0 in ((-1, LEFT - 32), (1, LEFT + AIR_W)):
        m = cv.box(x0, TOP, 32, FLOOR - 48 - TOP)
        blocks(cv, m, STONE, 18, 12, 9 + s, 0.5)
        x = x0 + 16
        cv.post(x - 5, TOP, 10, FLOOR - 48 - TOP, COPPER, -0.06, 0.5)  # a pipe for the oil
        for y in (TOP + 14, TOP + 46, TOP + 78):
            cv.beam(x - 7, y, 14, 4, BRASS, 0.0, 0.5)
        cv.ball(x, TOP + 32, 8.4, 8.4, BRASS, 0.5)  # its gauge
        cv.put(cv.disc(x, TOP + 32, 6), GLASS, 0.8 - 0.03 * (cv.y - TOP - 32))
        cv.limb(((x, TOP + 32), (x + 3.4, TOP + 29)), (0.7, 0.3), [(60, 24, 40)], 0.0)
        cv.beam(x0 - 3, FLOOR - 53, 38, 6, STONE, 0.12, 0.5)
        for dx in (4, 16, 28):
            cv.ball(x0 + dx, FLOOR - 50, 1.5, 1.5, BRASS[1:], 0.4)
    # The floor: slabs, a rail of brass let into them
    slabs = cv.box(LEFT - 32, FLOOR, AIR_W + 64, 16)
    n = np.floor((cv.x - LEFT) / 40)
    cv.put(slabs, STONE, 0.6 + 0.08 * (noise(n, n * 0, 4) - 0.5) - (cv.y > FLOOR + 7) * 0.22)
    cv.put(cv.box(LEFT - 32, FLOOR, AIR_W + 64, 1.5), STONE, 0.94)
    cv.blend(slabs & ((cv.x - LEFT) % 40 < 1), NIGHT, 0.5)
    cv.blend(slabs & (np.abs(cv.y - FLOOR - 7.5) < 0.5), NIGHT, 0.5)
    cv.put(cv.box(LEFT - 32, FLOOR + 3, AIR_W + 64, 1.6), BRASS, 0.66)
    for x in np.arange(LEFT - 30, LEFT + AIR_W + 32, 10.0):
        cv.blend(cv.box(x, FLOOR + 3, 1, 1.6), BRASS[0], 0.8)
    for x in (LEFT + 92, LEFT + 228):  # where the pillars come out of it
        cv.beam(x - 13, FLOOR, 26, 2.6, BRASS, 0.1, 0.4)
    cv.put(cv.disc(mid, FLOOR + 10.5, 16, 3.4), BRASS, 0.6 - 0.06 * (cv.y - FLOOR - 10), 0.4)
    cv.put(cv.disc(mid, FLOOR + 10.5, 13, 2.3), NIGHTS, 0.5)
    for k in range(-4, 5):
        cv.blend(cv.disc(mid + k * 2.7, FLOOR + 10.5, 0.5, 1.8), BRASS[4], 0.8)
    cv.rim(NIGHT, 0.5)
    cv.alpha[cv.box(LEFT, TOP, AIR_W, AIR_H)] = 0
    cv.alpha[cv.box(LEFT - 32, FLOOR - 46, 32, 46) | cv.box(LEFT + AIR_W, FLOOR - 46, 32, 46)] = 0


# --- what stands and hangs in it ---------------------------------------------------------------
def lens(cv: Canvas, step: int, fire) -> None:
    """Rings of glass round the lamp; `fire` None while it is out. It turns by a quarter pane a step."""
    x, y = LENS_W / 2, LENS_LIGHT
    v = (cv.y - y) / 40
    half = 32 * np.sqrt(np.clip(1 - np.abs(v) ** 2.3, 0, 1)) * (1 - 0.1 * np.clip(-v, 0, 1))
    body = (np.abs(v) < 0.97) & (np.abs(cv.x - x) < half)
    u = np.clip((cv.x - x) / np.maximum(half, 1), -1, 1)
    d = np.hypot((cv.x - x) / 1.05, cv.y - y)
    belt = body & (np.abs(cv.y - y) < 12)
    ring = np.mod(np.abs(cv.y - y) - 12, 6.2) / 6.2
    if fire is None:
        cv.put(body, GLASS, 0.34 + 0.34 * (1 - ring) * (cv.y < y) + 0.34 * ring * (cv.y >= y) + 0.1 * u, alpha=150)
        cv.put(belt, GLASS, 0.5 + 0.16 * u - 0.014 * (cv.y - y), alpha=150)
    else:
        cv.put(body, fire, 1.12 - d / 46 - 0.24 * ring, alpha=235)
        cv.put(belt, fire, 1.2 - d / 42, alpha=245)
    for k in range(5):  # the bull's eyes, and the bars between the panes; they travel to the right
        a = -1.9 + k * math.pi / 4 + step * math.pi / 16
        if not -1.45 < a < 1.45:
            continue
        cx, wide = x + math.sin(a) * 30, max(1.0, 8.6 * math.cos(a))
        r = np.hypot((cv.x - cx) / wide, (cv.y - y) / 9.4)
        ink, shine = (GLASS, GLASS[4]) if fire is None else (fire, fire[4])
        strong = 210 if fire is None else 250
        cv.put(belt & (r < 1), ink, (0.66 if fire is None else 0.84) - 0.2 * (np.mod(r * 3, 1) > 0.62), alpha=strong)
        cv.put(belt & (r < 0.34), [shine], 0.5, alpha=255)
        b = a + math.pi / 8
        if abs(b) < 1.45:
            line = body & (np.abs(cv.x - x - math.sin(b) * half) < 0.75)
            cv.put(line, BRASS, 0.7 - 0.2 * abs(math.sin(b)))
    for dy in (-25, -12.4, 12.4, 25):
        cv.put(body & (np.abs(cv.y - y - dy) < 0.8), BRASS, 0.72 - 0.2 * np.abs(u))
    for s in (-1, 1):
        cv.put(body & (np.abs(cv.x - x - s * (half - 0.9)) < 1.0), BRASS, 0.7 - 0.2 * s)
    cv.beam(x - 17, y - 41, 34, 4.4, BRASS, 0.05, 0.5)
    cv.put(cv.poly([(x - 12, y - 40), (x - 4, y - 46), (x + 4, y - 46), (x + 12, y - 40)]), BRASS, 0.64, 0.5)
    cv.ball(x, y - 47.4, 2.6, 2.4, BRASS, 0.4)
    cv.beam(x - 19, y + 37, 38, 5, BRASS, 0.0, 0.5)  # its foot, with the crank
    cv.post(x - 9, y + 42, 18, 9, COPPER, 0.0, 0.5)
    cv.beam(x - 15, y + 50, 30, 5, BRASS, 0.0, 0.5)
    gear(cv, x + 15, y + 46, 5, 8, BRASS, step * math.pi / 16, 4)
    cv.blend(cv.edge(cv.alpha > 0, 1, 0) | cv.edge(cv.alpha > 0, -1, 0), NIGHT, 0.4)


LAMP_W, LAMP_H = 24, 38


def globe(cv: Canvas, look: int) -> None:
    """A ball of glass in a cage of brass, on a chain."""
    metal = (rgb("38243c", "5c4058", "8c6c70", "bc9c8c"), BRASS, rgb("34305c", "58588c", "8c94c0", "ccd8f0"))[look]
    cv.limb(((12, 0), (12, 11)), (0.8, 0.8), metal, 0.0)
    if cv.fine:
        cv.blend(cv.box(0, 0, 24, 10) & (np.mod(cv.y, 3) < 0.8), NIGHT, 0.5)
    d = np.hypot(cv.x - 12, cv.y - 22.5)
    fire = (None, WARM, GHOST)[look]
    if fire is None:
        cv.put(d < 8, GLASS[:3], 0.6 - 0.05 * (cv.y - 22) + 0.03 * (cv.x - 12), 0.4)
        cv.blend(cv.disc(9.4, 19.4, 1.6, 2.4), GLASS[4], 0.6)
    else:
        cv.put(d < 8, fire, 1.12 - 0.07 * d, 0.4)
        flame(cv, 12, 28, 3.4, 10, look, fire[1:], 0)
    for k in (-1, 0, 1):
        cv.put((d < 8.2) & (np.abs(cv.x - 12 - k * np.sqrt(np.clip(68 - (cv.y - 22.5) ** 2, 0, 99))) < 0.6), metal, 0.6)
    cv.put((d < 8.4) & (np.abs(cv.y - 22.5) < 0.7), metal, 0.7)
    cv.beam(7, 11, 10, 4, metal, 0.05, 0.4)
    cv.beam(7.5, 29.6, 9, 3, metal, 0.0, 0.4)
    cv.ball(12, 34.4, 1.7, 2.2, metal, 0.4)
    cv.rim(NIGHT, 0.4 if look == 0 else 0.2)


def gate(cv: Canvas) -> None:
    """A leaf of the gates: a shutter of brass, a shut eye on it; 16x48."""
    m = cv.box(0, 0, 16, 48)
    cv.put(m, BRASS, 0.56 - 0.004 * cv.y + 0.01 * (cv.x - 8))
    for y in range(4, 48, 5):
        cv.beam(2, y, 12, 3.6, BRASS, -0.08, 0.5)
    cv.ball(8, 24, 6, 6, COPPER, 0.5)
    eye = np.abs(np.hypot(cv.x - 8, cv.y - 23) - 3.2) < 0.8
    cv.put(eye & (cv.y > 23), BRASS[3:], 0.6)
    for dx in (-2.6, 0, 2.6):
        cv.flat(cv.box(8 + dx - 0.4, 26.6 - abs(dx) * 0.4, 0.9, 1.8), BRASS[3])
    cv.blend(cv.box(0, 0, 1, 48) | cv.box(15, 0, 1, 48), NIGHT, 0.5)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="write the hall as it stands, the keeper in it")
    args = ap.parse_args()
    save("entities/boss/lamp_hall/back.png", AIR_W, AIR_H, back)
    save("entities/boss/lamp_hall/front.png", HALL_W, HALL_H, front)
    for name, fire in (("lens", None), ("lens_lit", WARM), ("lens_rage", GHOST)):
        for k in range(4):
            save(f"entities/boss/{name}/{k}.png", LENS_W, LENS_H, lambda cv, i=k, f=fire: lens(cv, i, f))
    for look in range(3):
        save(f"entities/boss/globe/{look}.png", LAMP_W, LAMP_H, lambda cv, k=look: globe(cv, k))
    save("entities/boss/lamp_gate/0.png", 16, 48, gate)
    if args.preview:
        out = Image.new("RGB", (HALL_W * 2, HALL_H * 2), (214, 140, 100))

        def paste(name: str, x: float, y: float, box=None, flip=False) -> None:
            img = Image.open(os.path.join(HIGH, "entities/boss", name + ".png")).convert("RGBA")
            img = img.crop(box) if box else img
            img = img.transpose(Image.FLIP_LEFT_RIGHT) if flip else img
            out.paste(img, (round(x * 2), round(y * 2)), img)

        for name in ("sky", "far", "slabs", "dust", "docks", "near", "prisms"):
            paste(f"lamp_hall/view_{name}", LEFT + 52, TOP + 4, (212 * 2, 0, 428 * 2, 216))
        paste("lamp_hall/back", LEFT, TOP)
        paste("lens/0", LEFT + 120, TOP + 4)
        paste("lamp_warden/idle/0", LEFT + 156, TOP + 48, None, True)
        paste("shade/0", LEFT + 78, TOP + 101, (0, 0, 56, 118))
        paste("lamp_hall/front", 0, 0)
        for i, x in enumerate((20, 46, 76, 244, 274, 300)):
            paste(f"globe/{(1, 2, 0)[i % 3]}", LEFT + x - 12, TOP + 1)
        for x in (LEFT - 16, LEFT + AIR_W):
            paste("lamp_gate/0", x, FLOOR - 48)
        out.save(args.preview)
    print("the lamp room is drawn")


if __name__ == "__main__":
    main()
