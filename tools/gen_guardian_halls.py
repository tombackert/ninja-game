"""1x and 2x HD chamber art for the Chapter 2-6 guardians (scripts/guardian_base.py).

Each guardian gets its own bespoke carved chamber matching its world:
- `rock_warden`   Underground crystal-veined basalt vault with circular geode window
- `fire_warden`   Volcanic obsidian & bronze caldera forge shrine
- `tide_warden`   Coral & sea-stone ocean pavilion arch
- `king_warden`   Desert sandstone colonnade with carved stone throne beneath the solar arch
- `beacon_warden` Ancient Martian stone & brass observatory dome

Each generates at 1x and 2x HD:
    entities/boss/<kind>_hall/back.png      320x160 (transparent focal window)
    entities/boss/<kind>_hall/front.png     544x288 (roof, walls, floor; air transparent)
    entities/boss/<kind>_gate/0.png         16x48 carved gate slab
    entities/boss/<kind>_lantern/{0,1,2}.png 16x32 dark / warm / rage sconce

Usage:
    python tools/gen_guardian_halls.py [--preview /path/to/montage.png]
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from dataclasses import dataclass

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools.art_canvas import HIGH, NIGHT, Canvas, noise, rgb, save  # noqa: E402

AIR_W, AIR_H = 320, 160
LEFT, TOP = 112, 112
HALL_W, HALL_H = LEFT * 2 + AIR_W, TOP + AIR_H + 16
FLOOR = TOP + AIR_H
RING_X, RING_Y, RING_R = 160, 78, 56


@dataclass(frozen=True)
class HallStyle:
    kind: str
    wall: tuple
    wall_hi: tuple
    trim: tuple
    accent: tuple
    glow_warm: tuple
    glow_rage: tuple
    roof_style: str  # "cavern" | "forge" | "sea" | "pyramid" | "dome"
    has_throne: bool = False


STYLES = (
    HallStyle(
        kind="rock_warden",
        wall=rgb("0b0f1e", "161c34", "242d4c", "38456c", "566894"),
        wall_hi=rgb("141c32", "222e4e", "344670", "506898", "7898c8"),
        trim=rgb("1e4e6e", "3086b0", "5cccf0", "b4f4ff", "ffffff"),
        accent=rgb("361e5c", "6434a6", "9e62e6", "d8b0ff"),
        glow_warm=rgb("226896", "48b8e6", "b8f4ff", "ffffff"),
        glow_rage=rgb("54208e", "a64ef4", "e4b8ff", "ffffff"),
        roof_style="cavern",
    ),
    HallStyle(
        kind="fire_warden",
        wall=rgb("160c12", "28151c", "422228", "623438", "8c504e"),
        wall_hi=rgb("241418", "3c2024", "5e3434", "88504a", "bc7868"),
        trim=rgb("5a3418", "905622", "ca8834", "f0c05e", "fff0a4"),
        accent=rgb("a8241e", "e65a28", "ffa63e", "fff0a0"),
        glow_warm=rgb("b8381c", "f88c34", "ffe286", "ffffff"),
        glow_rage=rgb("c81828", "ff543c", "ffd884", "ffffff"),
        roof_style="forge",
    ),
    HallStyle(
        kind="tide_warden",
        wall=rgb("0a1e2e", "14344c", "22526e", "387a96", "62acc4"),
        wall_hi=rgb("143044", "224e68", "387690", "58a2b8", "8cd2de"),
        trim=rgb("20504e", "368276", "5cb8a2", "9ae4cc", "d6faf0"),
        accent=rgb("76323e", "b44e52", "e8806c", "ffc2a2"),
        glow_warm=rgb("1c7484", "56d2d8", "c8fcf8", "ffffff"),
        glow_rage=rgb("1c4896", "4aa8f4", "b8ecff", "ffffff"),
        roof_style="sea",
    ),
    HallStyle(
        kind="king_warden",
        wall=rgb("341e12", "583620", "865632", "b87e4a", "e2b074"),
        wall_hi=rgb("4c2e1a", "7c4e2c", "b27844", "dea666", "f8d69a"),
        trim=rgb("6e4416", "aa7022", "e2aa38", "ffda6c", "fff6be"),
        accent=rgb("182c58", "284a88", "4474be", "86b4ea"),
        glow_warm=rgb("a85c18", "f4b438", "fff0a4", "ffffff"),
        glow_rage=rgb("b82c1c", "ff7838", "ffe08c", "ffffff"),
        roof_style="pyramid",
        has_throne=True,
    ),
    HallStyle(
        kind="beacon_warden",
        wall=rgb("241216", "3e2022", "623432", "8e5046", "c07a66"),
        wall_hi=rgb("361c20", "5a302e", "864c42", "b8725e", "e4a488"),
        trim=rgb("58381e", "8e5e2c", "c89042", "eec46c", "fff0b2"),
        accent=rgb("a84624", "e48436", "ffd068", "fff6c4"),
        glow_warm=rgb("b45822", "f8a842", "fff0a8", "ffffff"),
        glow_rage=rgb("b21828", "f44842", "ffbe82", "ffffff"),
        roof_style="dome",
    ),
)


def paint_back(cv: Canvas, st: HallStyle) -> None:
    wall = cv.box(0, 0, AIR_W, AIR_H)
    courses = np.floor(cv.y / 16)
    joints = np.floor((cv.x + (courses % 2) * 16) / 32)
    n = noise(joints, courses, hash(st.kind) % 97 + 13)
    cv.put(wall, st.wall, 0.30 + 0.16 * n - 0.08 * (cv.y / AIR_H))
    cv.blend(wall & ((cv.y % 16) < 0.8), NIGHT, 0.44)
    cv.blend(wall & (((cv.x + (courses % 2) * 16) % 32) < 0.8), NIGHT, 0.32)

    # Four flanking architectural pilasters framing the quiet central portal
    for px in (12, 68, 242, 298):
        col = cv.post(px, 0, 10, AIR_H, st.wall_hi, -0.06, 0.45)
        cv.blend(col & ((cv.y % 20) < 0.8), NIGHT, 0.36)
        cv.beam(px - 1, 14, 12, 4, st.trim, 0.05, 0.35)
        cv.beam(px - 2, AIR_H - 10, 14, 10, st.wall_hi, 0.1, 0.4)

    # Great carved circular Dragon Road gate arch
    d = np.hypot(cv.x - RING_X, cv.y - RING_Y)
    a = np.arctan2(cv.y - RING_Y, cv.x - RING_X) / math.tau * 20
    block, along = np.floor(a), np.mod(a, 1)
    ring = (d >= RING_R) & (d < RING_R + 18)
    inner_glow = np.clip(1.0 - (d - RING_R) / 18.0, 0.0, 1.0)
    cv.put(ring, st.wall_hi, 0.30 + 0.18 * noise(block, block * 0, 23) + 0.44 * inner_glow**2)
    cv.blend(ring & ((along < 0.05) | (np.abs(d - RING_R - 11) < 0.65)), NIGHT, 0.5)
    cv.flat(ring & (d < RING_R + 1.8), st.trim[-2])

    # Subtle carved marks around the ring
    for i in range(-10, 10, 2):
        mid = (i + 0.5) / 20 * math.tau
        sx, sy = RING_X + (RING_R + 7.5) * math.cos(mid), RING_Y + (RING_R + 7.5) * math.sin(mid)
        if 10 < sy < AIR_H - 10:
            glyph = (cv.disc(sx, sy, 2.2) & ~cv.disc(sx, sy, 1.2)) | cv.disc(sx, sy, 0.6)
            cv.flat(glyph, st.accent[-2])

    # World-specific focal detail below the arch
    if st.has_throne:
        # Carved sandstone throne silhouette at the base of the solar arch
        cv.put(cv.box(134, 114, 52, 46), st.wall_hi, 0.52 - 0.004 * (cv.y - 114), 0.45)
        cv.beam(130, 110, 60, 6, st.trim, 0.15, 0.45)
        cv.beam(130, 134, 10, 26, st.wall_hi, 0.1, 0.45)
        cv.beam(180, 134, 10, 26, st.wall_hi, 0.1, 0.45)
    else:
        cv.beam(94, 138, 132, 6, st.wall_hi, 0.14, 0.45)
        cv.put(cv.box(98, 144, 124, 16), st.wall, 0.34 - 0.01 * (cv.y - 144), 0.35)

    # Top cornice & gentle corner framing shadow
    cv.beam(0, 0, AIR_W, 10, st.wall_hi, -0.04, 0.5)
    side = np.minimum(cv.x, AIR_W - cv.x)
    cv.blend(wall, NIGHT, np.clip(0.32 - side / 100.0, 0.0, 0.32))
    cv.blend(wall, NIGHT, np.clip(0.32 - cv.y / 70.0, 0.0, 0.32))

    # Cut open the circular focal window cleanly so the calm luminous orb shines straight through
    cut = d < RING_R
    if st.has_throne:
        cut &= ~cv.box(134, 114, 52, 46)
    cv.alpha[cut] = 0


def paint_front(cv: Canvas, st: HallStyle) -> None:
    mid = HALL_W / 2
    # Flanking side walls above the two gates
    for x0 in (LEFT - 32, LEFT + AIR_W):
        cv.put(cv.box(x0, 96, 32, FLOOR - 48 - 96), st.wall_hi, 0.54 - 0.002 * (cv.y - 96))
        cv.blend(cv.box(x0, 96, 32, FLOOR - 144) & ((cv.y % 14) < 0.8), NIGHT, 0.4)
        for px in (x0, x0 + 26):
            cv.post(px, 96, 6, FLOOR - 48 - 96, st.wall, 0.0, 0.45)
        cv.beam(x0 - 3, FLOOR - 53, 38, 7, st.wall_hi, 0.14, 0.5)
        for bx in (x0 + 4, x0 + 16, x0 + 28):
            cv.ball(bx, FLOOR - 49.5, 1.6, 1.6, st.trim, 0.4)

    # Dressed stone/sandstone floor with crisp catchlight edge for silhouette clarity
    floor_m = cv.box(LEFT - 32, FLOOR, AIR_W + 64, 16)
    slab = np.floor((cv.x - LEFT) / 20)
    cv.put(floor_m, st.wall_hi, 0.58 + 0.14 * noise(slab, slab * 0, 11) - (cv.y > FLOOR + 6) * 0.28)
    cv.flat(cv.box(LEFT - 32, FLOOR, AIR_W + 64, 1.4), st.trim[-2])
    cv.blend(floor_m & (((cv.x - LEFT) % 20) < 0.8), NIGHT, 0.48)
    cv.blend(floor_m & (np.abs(cv.y - FLOOR - 6.0) < 0.6), NIGHT, 0.48)

    # Eaves lintel
    cv.beam(LEFT - 40, TOP - 10, AIR_W + 80, 10, st.wall_hi, 0.0, 0.55)
    for x in range(LEFT - 30, LEFT + AIR_W + 30, 20):
        cv.ball(x, TOP - 5, 1.8, 1.8, st.trim, 0.4)

    # World-distinct roof silhouette
    if st.roof_style == "pyramid":
        # Stepped desert monument roof
        for y0, y1, half in ((78, 102, 232), (56, 78, 190), (36, 56, 146), (18, 36, 98)):
            tier = (cv.y >= y0) & (cv.y < y1) & (np.abs(cv.x - mid) <= half)
            cv.put(tier, st.wall_hi, 0.68 - 0.18 * (cv.y - y0) / (y1 - y0), 0.45)
            cv.flat(tier & (cv.y < y0 + 1.8), st.trim[-2])
    elif st.roof_style == "dome":
        # Ancient Martian stone observatory dome + brass finial
        d = np.hypot((cv.x - mid) / 2.25, cv.y - 102)
        dome = (cv.y < 102) & (d <= 82)
        cv.put(dome, st.wall_hi, 0.72 - 0.35 * (d / 82.0), 0.5)
        cv.flat(dome & (d > 79.5), st.trim[-2])
        cv.post(mid - 3, 8, 6, 16, st.trim, 0.1, 0.4)
        cv.ball(mid, 10, 4.5, 4.5, st.accent, 0.35)
    elif st.roof_style == "sea":
        # Sweeping coastal temple eaves with upturned wave corners
        for y0, y1, half0, half1 in ((54, 102, 152, 246), (18, 56, 98, 170)):
            u = (cv.x - mid) / half1
            y = cv.y + 12 * np.abs(u) ** 3
            k = np.clip((y - y0) / (y1 - y0), 0.0, 1.0)
            half = half0 + (half1 - half0) * k**1.5
            tier = (y >= y0) & (y < y1) & (np.abs(cv.x - mid) <= half)
            cv.put(tier, st.wall_hi, 0.74 - 0.32 * (1 - k), 0.45)
            cv.flat(tier & (y < y0 + 1.6), st.trim[-2])
    else:
        # Heavy monolithic arched cavern / forge temple roof
        for y0, y1, half0, half1 in ((54, 102, 162, 234), (18, 58, 108, 176)):
            k = np.clip((cv.y - y0) / (y1 - y0), 0.0, 1.0)
            half = half0 + (half1 - half0) * k**1.4
            tier = (cv.y >= y0) & (cv.y < y1) & (np.abs(cv.x - mid) <= half)
            course = np.floor((cv.y - y0) / 8)
            block = np.floor((cv.x - mid + (course % 2) * 14) / 28)
            cv.put(tier, st.wall_hi, 0.72 - 0.34 * (1 - k) + 0.14 * noise(block, course, 29))
            cv.blend(tier & (((cv.y - y0) % 8) < 0.7), NIGHT, 0.4)
            cv.flat(tier & (cv.y < y0 + 1.6), st.trim[-2])

    # Clear the interior air completely
    cv.alpha[cv.box(LEFT, TOP, AIR_W, AIR_H)] = 0
    cv.rim(NIGHT)


def paint_gate(cv: Canvas, st: HallStyle) -> None:
    slab = cv.box(1, 0, 14, 48)
    cv.put(slab, st.wall_hi, 0.56 - 0.005 * cv.y, 0.45)
    for y in (8, 22, 36):
        cv.beam(1, y, 14, 3, st.trim, 0.1, 0.4)
    cv.ball(8, 24, 3.2, 3.2, st.accent, 0.35)
    cv.rim(NIGHT)


def paint_lantern(cv: Canvas, st: HallStyle, state: int) -> None:
    # Chain + bronze cap + glowing glass/crystal core
    cv.post(7, 0, 2, 9, st.trim, 0.0, 0.4)
    cv.beam(3, 8, 10, 3, st.trim, 0.1, 0.45)
    cv.beam(4, 24, 8, 3, st.trim, 0.0, 0.45)
    body = cv.box(4, 11, 8, 13)
    if state == 0:
        cv.put(body, st.wall, 0.35, 0.4)
    elif state == 1:
        cv.put(body, st.glow_warm, 0.75 - 0.04 * np.abs(cv.x - 8), 0.35)
    else:
        cv.put(body, st.glow_rage, 0.8 - 0.04 * np.abs(cv.x - 8), 0.35)
    cv.rim(NIGHT)


def generate(preview: str | None = None) -> None:
    previews = []
    for st in STYLES:
        save(f"entities/boss/{st.kind}_hall/back.png", AIR_W, AIR_H, lambda cv, s=st: paint_back(cv, s))
        save(f"entities/boss/{st.kind}_hall/front.png", HALL_W, HALL_H, lambda cv, s=st: paint_front(cv, s))
        save(f"entities/boss/{st.kind}_gate/0.png", 16, 48, lambda cv, s=st: paint_gate(cv, s))
        for i in range(3):
            save(f"entities/boss/{st.kind}_lantern/{i}.png", 16, 32, lambda cv, s=st, k=i: paint_lantern(cv, s, k))
        if preview:
            b = Image.open(os.path.join(HIGH, f"entities/boss/{st.kind}_hall/back.png"))
            f = Image.open(os.path.join(HIGH, f"entities/boss/{st.kind}_hall/front.png"))
            comp = Image.new("RGBA", f.size, (18, 22, 34, 255))
            comp.paste(b, (LEFT * 2, TOP * 2), b)
            comp.paste(f, (0, 0), f)
            previews.append(comp)
    if preview and previews:
        w, h = previews[0].size
        out = Image.new("RGBA", (w, h * len(previews)), (18, 22, 34, 255))
        for i, im in enumerate(previews):
            out.paste(im, (0, i * h))
        os.makedirs(os.path.dirname(os.path.abspath(preview)), exist_ok=True)
        out.save(preview)
    print(f"generated {len(STYLES)} guardian halls (1x + 2x HD)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="optional path to write a 2x HD hall montage")
    args = ap.parse_args()
    generate(args.preview)


if __name__ == "__main__":
    main()
