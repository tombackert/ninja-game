"""The Deep Sea Sanctum (scripts/deep_sanctum.py): ancient gate chamber at the trench floor.

    front      carved basalt stone walls, arched vault roof and floor (`HALL_W x HALL_H`; air left clear)
    back       stone sanctum wall with the great circular Dragon Road gate left open to the abyssal light
    lantern    0 dark, 1 pearl-teal (Phase 1), 2 cyan-silver (Phase 2), 3 crimson-gold (Phase 3)
    gate       16x48 carved basalt gate slab

Air is 320x160 game px (20x10 tiles), matching `scripts/shrine_hall.py`.

Usage:
    python tools/gen_deep_hall_art.py [--preview PATH]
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

AIR_W, AIR_H = 320, 160
LEFT, TOP = 112, 112
HALL_W, HALL_H = LEFT * 2 + AIR_W, TOP + AIR_H + 16
FLOOR = TOP + AIR_H

STONE = rgb("070e1c", "0d1b30", "172d4a", "26446a", "3f668e")
STONE_HI = rgb("112036", "1b3352", "2b4d74", "44709a", "6fa0c6")
BRONZE = rgb("282026", "483630", "70563c", "a68456", "d8be84")
PEARL = rgb("1c5472", "3692b2", "68cce0", "b4eef6", "f0fdff")
RING_X, RING_Y, RING_R = 160, 80, 56


def back(cv: Canvas) -> None:
    """Submerged basalt wall with the great circular Dragon Road gate cut clear."""
    wall = cv.box(0, 0, AIR_W, AIR_H)
    courses = np.floor(cv.y / 16)
    joints = np.floor((cv.x + (courses % 2) * 16) / 32)
    n = noise(joints, courses, 71)
    cv.put(wall, STONE, 0.28 + 0.16 * n - 0.08 * (cv.y / AIR_H))
    cv.blend(wall & ((cv.y % 16) < 0.8), NIGHT, 0.45)
    cv.blend(wall & (((cv.x + (courses % 2) * 16) % 32) < 0.8), NIGHT, 0.35)

    # Quiet vertical basalt pilasters framing the central gate
    for px in (12, 68, 242, 298):
        col = cv.post(px, 0, 10, AIR_H, STONE_HI, -0.1, 0.45)
        cv.blend(col & ((cv.y % 20) < 0.8), NIGHT, 0.38)
        cv.beam(px - 1, 14, 12, 4, BRONZE, 0.0, 0.35)
        cv.beam(px - 2, AIR_H - 10, 14, 10, STONE_HI, 0.08, 0.4)

    # Carved ancient stone gate ring surrounding the open portal
    d = np.hypot(cv.x - RING_X, cv.y - RING_Y)
    a = np.arctan2(cv.y - RING_Y, cv.x - RING_X) / math.tau * 20
    block, along = np.floor(a), np.mod(a, 1)
    ring = (d >= RING_R) & (d < RING_R + 18)
    inner_glow = np.clip(1.0 - (d - RING_R) / 18.0, 0.0, 1.0)
    cv.put(ring, STONE_HI, 0.28 + 0.20 * noise(block, block * 0, 19) + 0.46 * inner_glow**2)
    cv.blend(ring & ((along < 0.05) | (np.abs(d - RING_R - 11) < 0.65)), NIGHT, 0.52)
    cv.flat(ring & (d < RING_R + 1.6), PEARL[3])
    # Subtle ancient dragon-road marks (no words, no explanation)
    for i in range(-10, 10, 2):
        mid = (i + 0.5) / 20 * math.tau
        sx, sy = RING_X + (RING_R + 7.5) * math.cos(mid), RING_Y + (RING_R + 7.5) * math.sin(mid)
        if 8 < sy < AIR_H - 10:
            glyph = (cv.disc(sx, sy, 2.3) & ~cv.disc(sx, sy, 1.3)) | cv.disc(sx, sy, 0.65)
            cv.flat(glyph, PEARL[2])

    # Low stone altar threshold step beneath the ring
    cv.beam(94, 138, 132, 6, STONE_HI, 0.14, 0.45)
    cv.put(cv.box(98, 144, 124, 16), STONE, 0.34 - 0.01 * (cv.y - 144), 0.35)

    # Top cornice beam & soft corner vignette
    cv.beam(0, 0, AIR_W, 10, STONE_HI, -0.04, 0.5)
    side = np.minimum(cv.x, AIR_W - cv.x)
    cv.blend(wall, NIGHT, np.clip(0.32 - side / 100.0, 0.0, 0.32))
    cv.blend(wall, NIGHT, np.clip(0.32 - cv.y / 70.0, 0.0, 0.32))

    # Cut the calm portal opening cleanly so the luminous sea-orb shines straight through!
    cv.alpha[d < RING_R] = 0


def front(cv: Canvas) -> None:
    """Weathered stone sanctum frame, heavy arched roof, and crisp floor slabs."""
    mid = HALL_W / 2
    # Flanking masonry walls above side gates
    for x0 in (LEFT - 32, LEFT + AIR_W):
        cv.put(cv.box(x0, 96, 32, FLOOR - 48 - 96), STONE_HI, 0.52 - 0.002 * (cv.y - 96))
        cv.blend(cv.box(x0, 96, 32, FLOOR - 144) & ((cv.y % 14) < 0.8), NIGHT, 0.42)
        for px in (x0, x0 + 26):
            cv.post(px, 96, 6, FLOOR - 48 - 96, STONE, 0.0, 0.45)
        # Carved lintel over side gate
        cv.beam(x0 - 3, FLOOR - 53, 38, 7, STONE_HI, 0.12, 0.5)
        for bx in (x0 + 4, x0 + 16, x0 + 28):
            cv.ball(bx, FLOOR - 49.5, 1.5, 1.5, BRONZE, 0.4)

    # Heavy dressed basalt floor slabs with crisp bright pearl catchlight top edge
    floor_m = cv.box(LEFT - 32, FLOOR, AIR_W + 64, 16)
    slab = np.floor((cv.x - LEFT) / 20)
    cv.put(floor_m, STONE_HI, 0.56 + 0.14 * noise(slab, slab * 0, 11) - (cv.y > FLOOR + 6) * 0.28)
    cv.flat(cv.box(LEFT - 32, FLOOR, AIR_W + 64, 1.2), PEARL[3])
    cv.blend(floor_m & (((cv.x - LEFT) % 20) < 0.8), NIGHT, 0.5)
    cv.blend(floor_m & (np.abs(cv.y - FLOOR - 6.0) < 0.6), NIGHT, 0.5)

    # Heavy monolithic arched stone roof (ancient underwater temple dome)
    cv.beam(LEFT - 40, TOP - 10, AIR_W + 80, 10, STONE_HI, 0.0, 0.55)
    for y0, y1, half0, half1 in ((54, 102, 162, 232), (18, 58, 108, 174)):
        k = np.clip((cv.y - y0) / (y1 - y0), 0.0, 1.0)
        half = half0 + (half1 - half0) * k**1.4
        tier = (cv.y >= y0) & (cv.y < y1) & (np.abs(cv.x - mid) <= half)
        course = np.floor((cv.y - y0) / 8)
        block = np.floor((cv.x - mid + (course % 2) * 14) / 28)
        cv.put(tier, STONE_HI, 0.72 - 0.34 * (1 - k) + 0.14 * noise(block, course, 29))
        cv.blend(tier & (((cv.y - y0) % 8) < 0.7), NIGHT, 0.4)
        cv.flat(tier & (cv.y < y0 + 1.6), PEARL[2])
        cv.beam(mid - half1, y1 - 3, half1 * 2, 4, STONE, 0.0, 0.45)

    # Central crest stone above the vault bearing a glowing dragon-road eye ring
    cv.put(cv.box(mid - 22, 10, 44, 34), STONE_HI, 0.62, 0.45)
    cd = np.hypot(cv.x - mid, cv.y - 28)
    cv.put((cd >= 7.5) & (cd <= 11.5), BRONZE, 0.72, 0.35)
    cv.flat(cd <= 5.0, PEARL[3])
    cv.flat((cd > 5.0) & (cd < 7.5), PEARL[1])

    # Clear the arena interior & both side gate doorways
    cv.rim(NIGHT, 0.45)
    cv.alpha[cv.box(LEFT, TOP, AIR_W, AIR_H)] = 0
    cv.alpha[cv.box(LEFT - 32, FLOOR - 46, 32, 46) | cv.box(LEFT + AIR_W, FLOOR - 46, 32, 46)] = 0


LANTERN_W, LANTERN_H = 16, 34


def lantern(cv: Canvas, look: int) -> None:
    """Hanging bronze-and-glass tide lantern: dark, pearl-teal, cyan, or crimson-gold."""
    ramp = (
        rgb("141a28", "1e2c40", "2c425a", "405e78", "5c7d96"),
        rgb("1c5472", "3692b2", "68cce0", "b4eef6", "f0fdff"),
        rgb("2a4ca0", "4894dc", "84dcff", "ccf8ff", "ffffff"),
        rgb("8a1e2e", "ce3838", "f4764a", "ffc878", "fff4d4"),
    )[look]
    cv.limb(((8, 0), (8, 9)), (0.6, 0.6), BRONZE, 0.0)
    # Hex bronze cage & glowing glass core
    d = np.hypot((cv.x - 8) / 5.4, (cv.y - 18) / 7.8)
    cv.put(d <= 1.0, ramp, (1.0 - 0.55 * d) if look else 0.55 - 0.35 * d)
    cv.beam(2.5, 9.5, 11.0, 2.2, BRONZE, 0.05, 0.35)
    cv.beam(2.5, 24.5, 11.0, 2.2, BRONZE, 0.0, 0.35)
    cv.post(2.2, 11.5, 1.2, 13.0, BRONZE, 0.0, 0.25)
    cv.post(12.6, 11.5, 1.2, 13.0, BRONZE, 0.0, 0.25)
    cv.limb(((8, 27), (8, 32.5)), (0.8, 0.3), BRONZE, 0.1)
    cv.rim(NIGHT, 0.35 if look == 0 else 0.15)


def gate(cv: Canvas) -> None:
    """Heavy iron-banded basalt gate slab, 16x48 (distinct from the stone pillars)."""
    iron = rgb("0c101c", "161e30", "222e46", "344664", "4e668a")
    slab = cv.box(0, 0, 16, 48)
    cv.put(slab, iron, 0.34 + 0.14 * noise(np.floor(cv.x / 4), np.floor(cv.y / 8), 41))
    # Recessed vertical iron bars so the shut barrier reads immediately
    for bx in (3.5, 8.0, 12.5):
        cv.post(bx - 1.1, 0, 2.2, 48, STONE_HI, -0.18, 0.35)
    for y in (4, 21, 39):
        cv.beam(0, y, 16, 4.5, BRONZE, 0.08, 0.45)
        for x in (3, 8, 13):
            cv.ball(x, y + 2.2, 1.2, 1.2, BRONZE, 0.3, 0.2)
    d = np.hypot(cv.x - 8, cv.y - 31)
    cv.put((d < 4.2) & (d > 2.0), PEARL, 0.85, 0.3)
    cv.blend(cv.box(0, 0, 1, 48) | cv.box(15, 0, 1, 48), NIGHT, 0.55)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="write the sanctum composite preview")
    args = ap.parse_args()
    save("entities/boss/deep_hall/back.png", AIR_W, AIR_H, back)
    save("entities/boss/deep_hall/front.png", HALL_W, HALL_H, front)
    for look in range(4):
        save(f"entities/boss/deep_lantern/{look}.png", LANTERN_W, LANTERN_H, lambda cv, k=look: lantern(cv, k))
    save("entities/boss/deep_gate/0.png", 16, 48, gate)
    if args.preview:
        out = Image.new("RGB", (HALL_W * 2 + 120, HALL_H * 2 + 160), (6, 22, 42))
        orb = Canvas(HALL_W + 60, HALL_H + 80, 2)
        from tools import art_air as air

        air.glow(orb, 30 + LEFT + RING_X, 40 + TOP + RING_Y, 100, (130, 228, 248), 0.72, 1.4)
        orb.flat(orb.disc(30 + LEFT + RING_X, 40 + TOP + RING_Y, RING_R), (186, 240, 248))
        pic = orb.image()
        out.paste(pic, (0, 0), pic)
        for name, x, y in (("entities/boss/deep_hall/back", LEFT, TOP), ("entities/boss/deep_hall/front", 0, 0)):
            img = Image.open(os.path.join(HIGH, name + ".png"))
            out.paste(img, ((30 + x) * 2, (40 + y) * 2), img)
        for i, x in enumerate((26, 68, 252, 294)):
            img = Image.open(os.path.join(HIGH, f"entities/boss/deep_lantern/{(1, 2, 3, 1)[i]}.png"))
            out.paste(img, ((30 + LEFT + x - 8) * 2, (40 + TOP + 10) * 2), img)
        out.save(args.preview)
    print("the deep sanctum is drawn")


if __name__ == "__main__":
    main()
