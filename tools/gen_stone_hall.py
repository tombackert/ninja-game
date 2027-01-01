"""The Stonebound's hall (scripts/guardians/stone.py): a shrine the mountain has grown around.

    front   a hill of rock with a crown of crystal; what is left of the shrine's
            lacquered beams looks out of it (544x288; the hall's air is left clear)
    back    the wall behind the fight: a geode split open (the cave behind it:
            tools/gen_hall_views.py), three stone children who wait, a small gate the
            rock has swallowed, and below them a wall of smooth slabs (320x160)
    shard   a crystal that hangs in a straw rope: 0 dark, 1 amber, 2 rose
    stone_gate   one leaf of the hall's gates

Usage:
    python tools/gen_stone_hall.py [--preview PATH]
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
from tools.gen_shadow_hall import AIR_H, AIR_W, FLOOR, HALL_H, HALL_W, LEFT, TOP  # noqa: E402

GATE = (160, 62, 58)  # the geode's opening: x, y, radius (GeodeHall.SUN)
DEPTH = (30, 22, 56)

ROCK = rgb("1a1630", "2a2446", "413862", "5e5484", "8479a8", "b0a6cc")
WALL = rgb("15122a", "1f1b3a", "2c274e", "3c3664", "4f487c")
SLAB = rgb("2c2a50", "3a3864", "4a4878", "5d5c8e", "7c7cac")
CRYSTAL = rgb("3a1e78", "6a38c0", "9c62ee", "cc9cff", "f4e4ff")
ROSE = rgb("701a58", "b0307c", "ec5c9c", "ffa4c4", "ffe8f0")
AMBER = rgb("7c3c1c", "c8742c", "ffb44c", "ffe08c", "fffbe0")
LACQUER = rgb("32122c", "581e34", "8c2c3c", "b8484a", "dc7c5c")
STRAW = rgb("50402e", "806a42", "b49a60", "dcc88c", "f6ecc0")
JIZO = rgb("3c3a5c", "5a587e", "807ea2", "aaa8c4", "d4d2e2")
MOSS = rgb("143830", "205444", "347a58", "5ca472", "94cc8c")
GOLD = rgb("5e4630", "98743c", "d0a04c", "f2d27c", "fff2c4")


def rock(cv: Canvas, mask, ramp, cell: float, seed: int, base: float = 0.5, seam: float = 0.5) -> None:
    """Broken rock: every facet has its own slant and catches the light by it."""
    gx, gy = np.floor(cv.x / cell), np.floor(cv.y / cell)
    best, second = np.full(cv.x.shape, 1e9), np.full(cv.x.shape, 1e9)
    mx, my, ids = np.zeros(cv.x.shape), np.zeros(cv.x.shape), np.zeros(cv.x.shape)
    for j in (-1, 0, 1):
        for i in (-1, 0, 1):
            cx, cy = gx + i, gy + j
            px = (cx + 0.1 + 0.8 * noise(cx, cy, seed)) * cell
            py = (cy + 0.1 + 0.8 * noise(cx, cy, seed + 1)) * cell
            d = np.hypot(cv.x - px, (cv.y - py) * 1.25)
            near = d < best
            second = np.where(near, best, np.minimum(second, d))
            mx, my = np.where(near, px, mx), np.where(near, py, my)
            ids = np.where(near, noise(cx, cy, seed + 2), ids)
            best = np.where(near, d, best)
    lit = ((cv.x - mx) * 0.3 - (cv.y - my) * 0.95) / cell
    tone = base + 0.3 * (ids - 0.5) + 0.34 * np.sign(lit) * np.minimum(1, np.abs(lit) * 3) * 0.5
    cv.put(mask, ramp, tone)
    cv.blend(mask & (second - best < 0.9), NIGHT, seam)
    cv.blend(mask & (second - best > 0.9) & (second - best < 1.9) & (lit > 0.1), ramp[-1], 0.22)


def crystal(cv: Canvas, foot, angle: float, length: float, half: float, ramp, contact: float = 0.5) -> None:
    """A six-sided shard from `foot`, pointing `angle` degrees (-90 up)."""
    a = math.radians(angle)
    ux, uy = math.cos(a), math.sin(a)
    along = (cv.x - foot[0]) * ux + (cv.y - foot[1]) * uy
    across = -(cv.x - foot[0]) * uy + (cv.y - foot[1]) * ux
    wide = half * np.where(along < length * 0.72, 0.82 + 0.18 * along / (length * 0.72),
                           np.clip((length - along) / (length * 0.28), 0, 1))  # fmt: skip
    m = (along > -half * 0.4) & (along < length) & (np.abs(across) <= wide + 0.25)
    side = across * (1 if ux * 0.91 + uy * 0.42 < 0 else -1)  # the face the light meets
    face = np.where(side > wide * 0.3, 0.86, np.where(side > -wide * 0.35, 0.55, 0.22))
    cv.put(m, ramp, face + 0.16 * (along / length - 0.5), contact)
    if cv.fine:
        cv.blend(m & (np.abs(side - wide * 0.3) < 0.35), ramp[-1], 0.55)


def cluster(cv: Canvas, x: float, y: float, size: float, ramp, turn: float = -90, seed: int = 0) -> None:
    """Shards out of one root, the longest in the middle."""
    for k, (da, share, half) in enumerate(((-52, 0.5, 0.11), (48, 0.56, 0.12), (-27, 0.76, 0.13), (26, 0.68, 0.13),
                                           (-3, 1.0, 0.15))):  # fmt: skip
        r = 0.86 + 0.28 * float(noise(np.array(seed * 7.0 + k), np.array(3.0), 5))
        crystal(cv, (x + da * 0.05 * size / 20, y), turn + da, size * share * r, max(1.2, size * half), ramp)


def rope(cv: Canvas, x0: float, x1: float, y: float, sag: float, thick: float = 3.2) -> None:
    """A straw rope with paper streamers."""
    pts = [(x0 + (x1 - x0) * k / 16, y + sag * 4 * (k / 16) * (1 - k / 16)) for k in range(17)]
    radii = [thick * (0.55 + 0.45 * math.sin(k / 16 * math.pi)) for k in range(17)]
    m = cv.limb(pts, radii, STRAW, 0.6)
    cv.blend(m & ((cv.x + cv.y * 1.3) % 4.4 < 1.1), STRAW[0], 0.6)
    for k in (4, 8, 12):
        px, py = pts[k]
        for j in range(3):
            dx = (j % 2) * 2 - 1
            top = py + 3 + j * 4.4
            cv.put(cv.poly([(px - 2 + dx, top), (px + 2.2 + dx, top), (px + 2.2 - dx * 0.4, top + 4.8),
                            (px - 2 - dx * 0.4, top + 4.8)]), rgb("b8b4d0", "e4e2f0", "ffffff"), 0.8 - j * 0.2,
                   0.3)  # fmt: skip


def jizo(cv: Canvas, x: float, y: float, s: float, red) -> None:
    """A stone child with a bib, moss at its feet."""
    cv.put(cv.box(x - 7 * s, y - 3 * s, 14 * s, 3 * s), JIZO, 0.66 - 0.1 * (cv.y - y + 3 * s), 0.5)
    cv.limb(((x, y - 4 * s), (x, y - 12 * s)), (5.4 * s, 4.2 * s), JIZO, 0.55, -0.06)
    cv.ball(x, y - 17.4 * s, 4.5 * s, 4.8 * s, JIZO, 0.55)
    cv.put(cv.poly([(x - 4.4 * s, y - 13.4 * s), (x + 4.4 * s, y - 13.4 * s), (x + 3 * s, y - 7.4 * s),
                    (x - 3 * s, y - 7.4 * s)]), red, 0.72 - 0.06 * (cv.y - y + 13 * s), 0.4)  # fmt: skip
    for e in (-1, 1):
        cv.flat(cv.box(x + e * 1.9 * s - 1.1 * s, y - 17 * s, 2.1 * s, 0.7), DEPTH)
    cv.blend(cv.box(x - 7 * s, y - 2 * s, 9 * s, 2 * s) & (noise(cv.x, cv.y, 4) > 0.4), MOSS[2], 0.6)


def torii(cv: Canvas, x: float, y: float, s: float) -> None:
    for e in (-1, 1):
        cv.grain(cv.post(x + e * 13 * s - 2 * s, y - 34 * s, 4 * s, 34 * s, LACQUER, 0.0, 0.5), "y", 0.2, 3, 9)
    cv.beam(x - 16 * s, y - 27 * s, 32 * s, 3.2 * s, LACQUER, 0.0, 0.5)
    for h, half, tone in ((3.6, 20, 0.1), (1.6, 21.5, 0.3)):
        bow = -2.6 * ((cv.x - x) / (20 * s)) ** 2 * s
        top = y - (34 + h) * s
        cv.put((np.abs(cv.x - x) < half * s) & (cv.y - bow > top) & (cv.y - bow < top + 3.4 * s), LACQUER, 0.5 + tone,
               0.5)  # fmt: skip


# --- the wall at the back ------------------------------------------------------------------
def back(cv: Canvas) -> None:
    cx, cy, r = GATE
    wall = cv.box(0, 0, AIR_W, AIR_H)
    rock(cv, wall, WALL, 25, 3, 0.52, 0.42)
    # Two hollows with a darker ground, so that what stands in them shows
    for x, w, top in ((8, 66, 34), (246, 66, 30)):
        rough = 3.5 * np.sin(cv.x * 0.5 + x) + 2.5 * np.sin(cv.x * 0.21)
        m = (((cv.x - x - w / 2) / (w / 2)) ** 2 + ((cv.y - 112) / (112 - top - rough)) ** 2 < 1) & (cv.y < 112)
        cv.put(m, mix(WALL, NIGHT, 0.35), 0.32 - 0.0014 * (cv.y - 60), 0.6)
        ring = cv.edge(m, 0, -1, 2 if cv.fine else 1)
        cv.blend(ring, ROCK[4], 0.35)
    cv.put(cv.box(12, 106, 58, 6), ROCK, 0.5 - 0.06 * (cv.y - 106), 0.5)  # their step
    for x, s in ((23, 1.0), (41, 1.3), (58, 0.85)):
        jizo(cv, x, 106.5, s, LACQUER)
    cluster(cv, 290, 113, 46, CRYSTAL, -84, 2)
    torii(cv, 272, 112, 1.32)
    cluster(cv, 254, 113, 22, CRYSTAL, -104, 4)
    rock(cv, cv.disc(304, 116, 17, 21) & wall, ROCK, 11, 6, 0.42)
    # The geode: a rough shell, in it shards that all point to the light
    d = np.hypot(cv.x - cx, cv.y - cy)
    a = np.arctan2(cv.y - cy, cv.x - cx)
    shell = r + 15 + 5 * np.sin(a * 5 + 1) + 3.4 * np.sin(a * 11) + 2 * np.sin(a * 23)
    cv.blend(wall & (d < shell + 3), NIGHT, 0.5)
    rock(cv, wall & (d < shell), ROCK, 13, 8, 0.5)
    for k, color in enumerate((CRYSTAL[0], CRYSTAL[1])):  # its rind in bands
        band = wall & (np.abs(d - r - 4.4 + k * 2.6 - 0.8 * np.sin(a * 9)) < 1.1)
        cv.flat(band, color)
    hole = (d < r) & (cv.y > 10)
    cv.alpha[hole] = 0
    shards = [(k / 46 * math.tau + 0.05 * math.sin(k * 5), k) for k in range(46)]
    for b, k in sorted(shards, key=lambda s: math.sin(s[0])):
        long = 7 + (k * 7) % 11 + (9 if k % 7 == 0 else 0)
        foot = (cx + math.cos(b) * (r + 5), cy + math.sin(b) * (r + 5))
        lean = math.sin(k * 2.3) * 13
        crystal(cv, foot, math.degrees(b) + 180 + lean, long, 2.1 + (k * 3) % 4 * 0.45, CRYSTAL, 0.45)
    # A low wall of smooth slabs across the hall: what the two fight in front of
    low = cv.box(0, 116, AIR_W, 44)
    n = np.floor((cv.x + 20) / 40)
    cv.put(low, SLAB, 0.5 + 0.05 * (noise(n, n * 0, 3) - 0.5) - 0.0012 * (cv.y - 116), 0.4)
    cv.blend(low & ((cv.x + 20) % 40 < 0.8), NIGHT, 0.24)
    cv.beam(0, 112, AIR_W, 5, SLAB, 0.2, 0.5)
    cv.blend(cv.box(0, 117, AIR_W, 1.6), NIGHT, 0.34)
    cv.put(cv.box(0, 156, AIR_W, 4), SLAB, 0.28)
    # Teeth of the roof, and the rope the shrine's keepers once hung between two of them
    for k, (x, long) in enumerate(((3, 40), (13, 22), (76, 48), (87, 26), (234, 30), (245, 52), (306, 26), (317, 44))):
        cv.limb(((x, 0), (x, long * 0.5), (x + 0.6, long)), (7.5 - k % 3, 3.6, 0.3), mix(ROCK, DEPTH, 0.2), 0.55)
    rope(cv, 80, 241, 12, 13)
    cv.blend(wall & (cv.y < 112), NIGHT, np.clip(0.38 - cv.y / 90, 0, 0.38))
    side = np.minimum(cv.x, AIR_W - cv.x)
    cv.blend(wall, NIGHT, np.clip(0.26 - side / 130, 0, 0.26))
    # The light of the cave behind it falls in
    cv.blend(wall & ((d > r) | (cv.y >= 112)), (190, 150, 255), np.clip(0.2 - (d - r) / 260, 0, 0.2))


# --- roof, walls and floor ---------------------------------------------------------------------
def front(cv: Canvas) -> None:
    mid = HALL_W / 2
    # The crown of crystal, behind the hill's top
    for x, y, size, turn, ramp in ((mid - 10, 50, 44, -94, CRYSTAL), (mid - 74, 62, 34, -112, CRYSTAL),
                                   (mid + 62, 60, 46, -70, CRYSTAL), (mid + 128, 80, 30, -60, CRYSTAL),
                                   (mid - 140, 82, 32, -122, CRYSTAL)):  # fmt: skip
        cluster(cv, x, y, size, ramp, turn, round(size))
    # The hill
    u = (cv.x - mid) / 222
    bumps = 4 * np.sin(cv.x * 0.071) + 3 * np.sin(cv.x * 0.19 + 1) + 1.5 * np.sin(cv.x * 0.43)
    top = 38 + 52 * np.abs(u) ** 2.1 + bumps
    hill = (cv.y >= top) & (cv.y < TOP) & (np.abs(u) < 1.0 - 0.05 * np.clip((cv.y - 88) / 24, 0, 1))
    rock(cv, hill, ROCK, 27, 12, 0.5)
    cv.blend(hill & (cv.y < top + 2.2), ROCK[5], 0.5)
    moss = hill & (cv.y < top + 3.2 + 2.6 * noise(cv.x / 3, cv.x * 0, 8)) & (noise(cv.x / 23, cv.x * 0, 5) > 0.36)
    cv.put(moss, MOSS, 0.78 - 0.13 * (cv.y - top))
    for x, y, size in ((mid - 52, 78, 13), (mid + 30, 70, 11), (mid + 92, 90, 12), (mid - 118, 96, 11)):  # veins
        cluster(cv, x, y, size, CRYSTAL, -100 + (x * 7) % 30, round(x))
    for x0, y0, x1, y1 in ((-168, 104, -126, 84), (40, 98, 84, 74), (-40, 62, -8, 84), (136, 106, 176, 98)):
        pts = [(mid + x0 + (x1 - x0) * k / 5, y0 + (y1 - y0) * k / 5 + (3 if k % 2 else -2)) for k in range(6)]
        cv.limb(pts, (0.4, 1.2, 1.5, 1.4, 1.0, 0.3), CRYSTAL, 0.5, 0.1)
    # What the rock has left of the shrine: its beam, the ends of its rafters, the sign
    cv.beam(LEFT - 36, TOP - 9, AIR_W + 72, 9, LACQUER, 0.02, 0.5)
    for x in np.arange(LEFT - 32, LEFT + AIR_W + 32, 15.0):
        cv.put(cv.box(x, TOP - 7, 5, 5), GOLD, 0.62 - 0.2 * (cv.y > TOP - 4.6))
    for x, w, h in ((LEFT - 34, 40, 17), (LEFT + 50, 46, 13), (LEFT + 226, 38, 15), (LEFT + AIR_W - 2, 34, 18)):
        lump = (((cv.x - x - w / 2) / (w / 2)) ** 2 + ((cv.y - TOP + 10) / h) ** 2 < 1) & (cv.y < TOP + 3)
        rock(cv, lump, ROCK, 12, round(x), 0.46)
    cv.put(cv.box(mid - 20, 74, 40, 30), LACQUER, 0.5, 0.6)
    cv.put(cv.box(mid - 17.5, 76.5, 35, 25), WALL, 0.2, 0.4)
    from tools.gen_hall_art import write

    write(cv, "gate", mid - 10.5, 78.6, 21, GOLD[3], 0.66)
    for cx, cy in ((mid - 20, 74), (mid + 20, 74), (mid - 20, 104), (mid + 20, 104)):
        cv.ball(cx, cy, 2, 2, GOLD, 0.4)
    # Walls: rock around a lacquered post
    for s, x0 in ((-1, LEFT - 32), (1, LEFT + AIR_W)):
        edge = 3 * np.sin(cv.y * 0.16 + s) + 2 * np.sin(cv.y * 0.37)
        outer = cv.x > x0 - 5 + edge if s < 0 else cv.x < x0 + 37 + edge
        inner = cv.x < x0 + 32 if s < 0 else cv.x >= x0
        m = (cv.y >= TOP) & (cv.y < FLOOR - 47) & outer & inner
        rock(cv, m, ROCK, 17, 20 + s, 0.48)
        post = x0 + (22 if s < 0 else 3)
        cv.grain(cv.post(post, TOP, 7, FLOOR - 48 - TOP, LACQUER, 0.0, 0.5), "y", 0.18, x0, 14)
        cv.beam(x0 - 3, FLOOR - 52, 38, 6, LACQUER, 0.06, 0.5)
        for x in (x0 + 4, x0 + 16, x0 + 28):
            cv.ball(x, FLOOR - 49, 1.6, 1.6, GOLD, 0.4)
        cluster(cv, x0 + (4 if s < 0 else 30), 176, 20, CRYSTAL, -90 + s * 40, 3 + s)
        cluster(cv, x0 + (8 if s < 0 else 24), 138, 12, CRYSTAL, -90 + s * 56, 7 + s)
        for k, x in enumerate((x0 - 4, x0 + 6) if s < 0 else (x0 + 27, x0 + 36)):  # teeth outside
            cv.limb(((x, TOP - 4), (x, TOP + 10), (x, TOP + 24 - k * 8)), (5, 3, 0.3), ROCK, 0.5)
    # The floor: great slabs, a spiral cut into the end of each
    slabs = cv.box(LEFT - 32, FLOOR, AIR_W + 64, 16)
    n = np.floor((cv.x - LEFT) / 32)
    cv.put(slabs, ROCK, 0.5 + 0.12 * (noise(n, n * 0, 4) - 0.5) - (cv.y > FLOOR + 6) * 0.2)
    cv.put(cv.box(LEFT - 32, FLOOR, AIR_W + 64, 1.5), ROCK, 0.84)
    cv.blend(slabs & ((cv.x - LEFT) % 32 < 1), NIGHT, 0.55)
    cv.blend(slabs & (np.abs(cv.y - FLOOR - 6.5) < 0.5), NIGHT, 0.5)
    for k in range(12):
        x, y = LEFT - 16 + k * 32, FLOOR + 11.4
        d, a = np.hypot(cv.x - x, cv.y - y), np.arctan2(cv.y - y, cv.x - x)
        cv.blend(slabs & (d < 4.4) & (cv.y > FLOOR + 7) & (((d - a / math.tau * 2.2) % 2.2) < 0.8), ROCK[5], 0.4)
    cv.blend(slabs & (noise(cv.x * 0.4, cv.y * 0.4, 9) > 0.93), NIGHT, 0.3)
    cv.rim(NIGHT, 0.5)
    cv.alpha[cv.box(LEFT, TOP, AIR_W, AIR_H)] = 0
    cv.alpha[cv.box(LEFT - 32, FLOOR - 46, 32, 46) | cv.box(LEFT + AIR_W, FLOOR - 46, 32, 46)] = 0


SHARD_W, SHARD_H = 24, 40


def shard(cv: Canvas, look: int) -> None:
    """A crystal in a straw rope."""
    ramp = (mix(ROCK[:5], DEPTH, 0.15), AMBER, ROSE)[look]
    cv.limb(((12, 0), (12, 10)), (0.7, 0.7), STRAW, 0.0)
    crystal(cv, (8.4, 13), 102, 15, 2.6, ramp)
    crystal(cv, (15.6, 13), 78, 17, 2.7, ramp)
    crystal(cv, (12, 11), 90, 27, 4.2, ramp)
    m = cv.limb(((6.6, 13.4), (12, 15), (17.4, 13.4)), (1.5, 1.8, 1.5), STRAW, 0.5)
    cv.blend(m & ((cv.x + cv.y) % 3 < 0.9), STRAW[0], 0.6)
    cv.ball(12, 10.4, 2, 1.7, STRAW, 0.4)
    cv.rim(NIGHT, 0.45 if look == 0 else 0.22)


def gate(cv: Canvas) -> None:
    """A leaf of the gates: timber, iron, and a shard that has come through; 16x48."""
    m = cv.box(0, 0, 16, 48)
    cv.put(m, LACQUER, 0.2)
    for x in (0, 5.5, 11):
        cv.grain(cv.post(x, 0, 5.2, 48, LACQUER, 0.0, 0.5), "y", 0.2, round(x), 11)
    for y in (4, 40):
        cv.beam(0, y, 16, 4.4, ROCK, 0.05, 0.55)
        for x in (3, 8, 13):
            cv.ball(x, y + 2.2, 1.2, 1.2, GOLD, 0.4)
    cluster(cv, 8, 34, 17, CRYSTAL, -88, 1)
    cv.blend(cv.box(0, 0, 1, 48) | cv.box(15, 0, 1, 48), NIGHT, 0.5)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="write the hall as it stands in the cave")
    args = ap.parse_args()
    save("entities/boss/stone_hall/back.png", AIR_W, AIR_H, back)
    save("entities/boss/stone_hall/front.png", HALL_W, HALL_H, front)
    for look in range(3):
        save(f"entities/boss/shard/{look}.png", SHARD_W, SHARD_H, lambda cv, k=look: shard(cv, k))
    save("entities/boss/stone_gate/0.png", 16, 48, gate)
    if args.preview:
        out = Image.new("RGB", (HALL_W * 2, HALL_H * 2), (52, 42, 66))
        for name in ("sky", "heart", "far", "near", "vines"):
            path = os.path.join(HIGH, f"entities/boss/stone_hall/view_{name}.png")
            if os.path.exists(path):
                img = Image.open(path).convert("RGBA").crop((262 * 2, 0, 378 * 2, 224))
                out.paste(img, ((LEFT + 102) * 2, (TOP + 4) * 2), img)
        for name, x, y in (("stone_hall/back", LEFT, TOP), ("stone_hall/front", 0, 0)):
            img = Image.open(os.path.join(HIGH, "entities/boss", name + ".png"))
            out.paste(img, (x * 2, y * 2), img)
        for i, x in enumerate((22, 48, 74, 246, 272, 298)):
            img = Image.open(os.path.join(HIGH, f"entities/boss/shard/{(1, 2, 0)[i % 3]}.png"))
            out.paste(img, ((LEFT + x - 12) * 2, (TOP + 2) * 2), img)
        for x in (LEFT - 16, LEFT + AIR_W):
            img = Image.open(os.path.join(HIGH, "entities/boss/stone_gate/0.png"))
            out.paste(img, (x * 2, (FLOOR - 48) * 2), img)
        out.save(args.preview)
    print("the hall is drawn")


if __name__ == "__main__":
    main()
