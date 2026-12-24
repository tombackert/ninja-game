"""The Japanese timber and stonework of the sky islands (scripts/background_arch.py).

Pillars, torii, plaster walls with tiled roofs, bamboo fences and the banners
of the Red Clan, which stand behind the ground of every sky level, in the
muted colors of things a little farther back; and the vermilion torii of the
shrine path in "The Last Shrine", which stands closer and is brighter.

    pillar/  cap, shaft (a tall strip, cut to length), foot, broken (its lower end)
    torii/   48x31, 48x46, 64x46 and big (80x72)
    wall/    <tiles wide>_<variant>, 30 high
    fence/   <tiles wide>, 14 high
    banner/  0-2, 18x46

Usage:
    python tools/gen_shrine_art.py [--preview PATH]
"""

from __future__ import annotations

import argparse
import math
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools.art_canvas import HIGH, LOW, NIGHT, Canvas, mix, noise, rgb, save  # noqa: E402

HAZE = (120, 176, 212)  # the air between the ground and what stands behind it
FAR = 0.2

LACQUER = rgb("5a1a2c", "8c2a30", "bd4236", "dc6444", "f0966a")  # vermilion
BLACK = rgb("1e1c30", "2e2d48", "444664", "626888", "8c96b4")  # black lacquer, slate tiles
STONE = rgb("3c4260", "5c6684", "8490aa", "aab6c8", "d2dce4")
PLASTER = rgb("8a8ca8", "b4b8c8", "dcdcdc", "f0eee4", "fffcf2")
CLAY = rgb("5a3a3c", "7a5248", "9c7058", "b88e6c", "d0ac86")
WOOD = rgb("35222e", "54363a", "775046", "9a7056", "c09670")
ROPE = rgb("7a6048", "a88c60", "d2b87e", "ecd8a4", "fff2cc")
PAPER = rgb("a8b0c8", "ccd2e0", "eceef2", "ffffff", "ffffff")
BAMBOO = rgb("33502e", "557838", "82a048", "aec464", "d8e494")
MOSS = rgb("1e4a3a", "2e6a40", "4a8c46", "78b04e", "a8d066")
CLOTH = rgb("5c1024", "8c1a2c", "c02c34", "e04c44", "f47c62")
GOLD = rgb("7a4a24", "b87a2c", "eeb440", "ffdc74", "fff4c0")


def far(ramp):
    return mix(ramp, HAZE, FAR)


# --- pillars -------------------------------------------------------------------
PILLAR_W, SHAFT_W, SHAFT_H = 18, 10, 176


def pillar_cap(cv: Canvas) -> None:
    """The bracket that carries the beam: a bearing block, two arms, small blocks."""
    lac, blk = far(LACQUER), far(BLACK)
    cv.beam(0, 0, 18, 3, lac, contact=0.4)
    cv.beam(0, 0, 18, 1, blk, 0.1)
    for x in (0.5, 6.5, 12.5):
        cv.beam(x, 3, 5, 2.5, far(WOOD), 0.2)
    cv.put(cv.poly([(1, 5.5), (17, 5.5), (14, 9), (4, 9)]), lac, 0.9 - (cv.y - 5.5) * 0.16, 0.5)
    cv.beam(3.5, 9, 11, 2, blk, 0.15, 0.3)


def pillar_shaft(cv: Canvas) -> None:
    lac = far(LACQUER)
    body = cv.post(0, 0, SHAFT_W, SHAFT_H, lac)
    cv.grain(body, "y", 0.16, 3, 14)
    # Where the lacquer has worn off, the wood shows
    worn = noise(cv.x * 0.7, cv.y * 0.22, 11) + 0.5 * noise(cv.x * 1.6, cv.y * 0.9, 12)
    cv.blend(body & (worn > 1.22), far(WOOD)[2], 0.55)
    for y in range(18, SHAFT_H, 44):  # iron bands
        cv.post(0, y, SHAFT_W, 3, far(BLACK), 0.05, 0.3)
        if cv.fine:
            for x in (3, 6.5):
                cv.flat(cv.box(x, y + 1, 0.5, 0.5), far(GOLD)[3])
    cv.blend(cv.box(0, 0, 0.99, SHAFT_H) | cv.box(SHAFT_W - 1, 0, 1, SHAFT_H), NIGHT, 0.4)


def pillar_foot(cv: Canvas) -> None:
    """A lacquered collar on a rounded footing stone."""
    cv.post(4, 0, 10, 2, far(BLACK), 0.05)
    stone = far(STONE)
    cv.put(cv.poly([(3, 2), (15, 2), (17.5, 5), (18, 8), (0, 8), (0.5, 5)]), stone, 0.95 - (cv.y - 2) * 0.13, 0.4)
    m = cv.box(0, 2, 18, 6)
    cv.blend(m & (noise(cv.x, cv.y, 5) > 0.86), NIGHT, 0.25)
    cv.blend(m & (cv.y > 5) & (noise(cv.x * 0.6, cv.y * 0.6, 21) > 0.6), far(MOSS)[2], 0.75)


def pillar_broken(cv: Canvas) -> None:
    """The splintered end of a pillar that no longer reaches the ground."""
    lac, wood = far(LACQUER), far(WOOD)
    ends = [9, 12, 7, 14, 10, 15, 8, 12, 6, 9]
    for i, end in enumerate(ends):
        cv.put(cv.box(i, 0, 1, end - 4), lac, [0.1, 0.5, 0.7, 0.8, 0.9, 0.85, 0.7, 0.55, 0.35, 0.1][i])
        cv.put(cv.box(i, end - 4, 1, 4), wood, 0.85 - 0.06 * abs(i - 4) - (cv.y - end + 4) * 0.12)
    cv.blend(cv.box(0, 0, 1, 16) | cv.box(9, 0, 1, 16), NIGHT, 0.4)


# --- torii ---------------------------------------------------------------------
def rope(cv: Canvas, x0: float, x1: float, y: float, sag: float, thick: float, ramp, paper) -> None:
    """A shimenawa between two posts, with folded paper hanging from it."""
    u = np.clip((cv.x - x0) / (x1 - x0), 0, 1)
    mid = y + sag * 4 * u * (1 - u)
    fat = thick * (0.7 + 0.6 * np.sin(u * math.pi))
    twist = ((cv.x + (cv.y - mid) * 0.9) % 3) / 3
    m = (cv.x >= x0) & (cv.x < x1) & (np.abs(cv.y - mid) <= fat / 2)
    for k in (0.22, 0.5, 0.78):
        px = x0 + (x1 - x0) * k
        py = y + sag * 4 * k * (1 - k) + fat.max() / 2 - 0.5
        for i, dx in enumerate((0, 1.2, 0, 1.2)):  # the zigzag
            cv.put(cv.box(px - 1.5 + dx, py + i * 1.6, 2.2, 1.7), paper, 0.75 - 0.15 * (i % 2))
    cv.put(m, ramp, 0.85 - 0.55 * twist, 0.4)


def torii(cv: Canvas, w: int, h: int, near: bool = False) -> None:
    """A gate of a shrine: two leaning posts, a tie beam, a curved lintel under a black roof."""
    haze = (lambda r: r) if near else far
    lac, blk, stone = haze(LACQUER), haze(BLACK), haze(STONE)
    big = w / 64
    pw = max(4.0, 6.0 * big)
    mid = w / 2
    reach = w / 2 - 9 * big  # the posts' outer edges at the foot
    top = 9 * big + 2
    # The posts lean in a little toward the top
    for side in (-1, 1):
        foot, head = mid + side * (reach - pw / 2), mid + side * (reach - pw / 2 - 2 * big)
        u = (cv.x - (head + (foot - head) * (cv.y - top) / (h - top)) + pw / 2) / pw
        m = (u >= 0) & (u < 1) & (cv.y >= top) & (cv.y < h)
        tone = 0.12 + np.sin(np.clip(u, 0, 1) * math.pi) ** 0.8 * (0.52 + 0.4 * u)
        cv.put(m, lac, tone)
        cv.grain(m, "y", 0.12, 5 + side, 12)
        cv.put(m & (cv.y >= h - 6 * big), blk, tone * 0.8, 0.0)  # the black sleeve
        cv.put(cv.box(foot - pw / 2 - 2, h - 3, pw + 4, 3), stone, 0.95 - (cv.y - h + 3) * 0.25, 0.3)
        cv.put(cv.box(head - pw / 2 - 1, top - 1, pw + 2, 2), blk, 0.5)
    # The tie beam and its wedges
    ny = top + 8 * big
    nh = max(3.0, 4 * big)
    tie = cv.beam(mid - reach - 2 * big, ny, 2 * reach + 4 * big, nh, lac, 0, 0.45)
    cv.grain(tie, "x", 0.12, 9, 12)
    for side in (-1, 1):
        cv.beam(mid + side * (reach - pw / 2 - 2 * big) - pw / 2 - 1, ny - 1, pw + 2, 1.2, blk, 0.2)
    # The tablet
    tw = 7 * big
    cv.put(cv.box(mid - tw / 2, top - 1, tw, ny - top + nh), blk, 0.35, 0.3)
    cv.put(cv.box(mid - tw / 2 + 1, top, tw - 2, ny - top + nh - 2), haze(GOLD), 0.55)
    marks = (0.9, 0.5, 0.8, 0.45, 0.9)  # a column of characters, too far off to read
    for i, k in enumerate(marks):
        cv.flat(cv.box(mid - (tw / 2 - 1.8) * k, top + 1.2 + i * 1.9 * big, (tw - 3.6) * k, 0.8 * big + 0.1), blk[0])
    rope(cv, mid - reach + pw, mid + reach - pw, ny + nh + 0.5, 3 * big, 3 * big, haze(ROPE), haze(PAPER))
    # The lintel: a lower beam and the roof over it, both swinging up at the ends
    u = np.abs(cv.x - mid) / (w / 2)
    lift = 4.5 * big * u**2.6
    y0 = cv.y + lift
    cv.put(
        (u < 0.93) & (y0 >= 5.5 * big + 1) & (y0 < 9.5 * big + 1), lac, 0.95 - (y0 - 5.5 * big - 1) * 0.2 / big, 0.45
    )
    roof = (u < 1.0 - 0.04 * (y0 < 2.5 * big + 1)) & (y0 >= 1.6 * big + 1) & (y0 < 5.5 * big + 1)
    cv.put(roof, blk, 1.0 - (y0 - 1.6 * big - 1) * 0.24 / big)
    if near:
        cv.put(roof & (y0 >= 4.4 * big + 1) & (u > 0.955), haze(GOLD), 0.7)
    if not near:
        moss = (y0 < 2.8 * big + 1) & roof & (noise(cv.x * 0.45, cv.y * 0, 4) > 0.72)
        cv.put(moss, far(MOSS), 0.6)
    cv.rim(NIGHT, 0.3)


# --- walls, fences, banners --------------------------------------------------------
WALL_H = 30


def wall(cv: Canvas, w: int, variant: int) -> None:
    """A garden wall (dobei): fitted stones, white plaster in a timber frame, a tiled roof.
    Variants: 0 whole, 1 plaster fallen off the clay, 2 the end broken away."""
    stone, plaster, blk, wood = far(STONE), far(PLASTER), far(BLACK), far(WOOD)
    end = np.full(cv.x.shape, float(w))
    if variant == 2:
        end = w * 0.62 + 5 * noise(cv.y * 0, cv.y * 0.34, 31) + (cv.y - 6) * 0.22
    on = cv.x < end - 3
    # Stones, laid askew like a castle's base
    base = cv.box(3, 19, w - 6, 11) & on
    cx, cy = (cv.x + cv.y * 0.35) / 8.5, (cv.y - 19 + 1.2 * np.sin(cv.x * 0.8)) / 5.4
    row = np.floor(cy)
    col = np.floor(cx + row * 0.47)
    fx, fy = (cx + row * 0.47) % 1, cy % 1
    tone = 0.36 + 0.3 * noise(col, row, 3) + 0.26 * (0.5 - fy) + 0.16 * (fx - 0.5)
    cv.put(base, stone, tone)
    cv.blend(base & ((fx < 0.12) | (fy < 0.17)), NIGHT, 0.5)
    cv.blend(base & (cv.y > 25) & (noise(cv.x * 0.5, cv.y * 0.6, 8) > 0.68), far(MOSS)[2], 0.7)
    # Plaster between timbers
    face = cv.box(4, 9, w - 8, 10) & on
    cv.put(face, plaster, 0.92 - (cv.y - 9) * 0.045 - 0.35 * (cv.y < 11))
    if variant:
        n = noise(cv.x * 0.24, cv.y * 0.3, 40 + variant) + 0.5 * noise(cv.x * 0.7, cv.y * 0.7, 44 + variant)
        bare = face & (n > (0.98 if variant == 1 else 0.86))
        cv.put(bare, far(CLAY), 0.62 - 0.25 * ((cv.x % 3 < 1) | (cv.y % 3 < 1)), 0.25)
    for x in np.arange(4, w - 5, max(12, (w - 11) / max(1, round((w - 11) / 15)))):
        cv.post(x, 9, 3, 10, wood, 0.05, 0.3) if variant != 2 or x < w * 0.55 else None
    if variant != 2:
        cv.post(w - 7, 9, 3, 10, wood, 0.05, 0.3)
    cv.put(cv.box(3, 18, w - 6, 1.6) & on, wood, 0.75 - (cv.y - 18) * 0.3, 0.3)
    # The roof: rows of round tiles under a ridge, a little wider than the wall
    lift = 1.6 * np.clip(np.abs(cv.x - w / 2) / (w / 2), 0, 1) ** 6
    ry = cv.y + lift
    slope = (ry >= 4) & (ry < 9.5) & (np.abs(cv.x - w / 2) < w / 2 - (9.5 - ry) * 0.45) & (cv.x < end + 1)
    tile = np.abs((cv.x % 4) - 2) / 2
    gone = (variant > 0) & (noise(cv.x * 0.25, cv.y * 0.3, 60 + variant) > 0.84)
    cv.put(slope & ~gone, blk, 0.9 - 0.55 * tile - (ry - 4) * 0.05, 0.4)
    cv.put(slope & gone, wood, 0.4)
    cv.put((ry >= 8.6) & (ry < 10.4) & (tile < 0.75) & slope_ends(cv, w) & (cv.x < end + 1) & ~gone, blk, 0.72)
    ridge = (ry >= 1.6) & (ry < 4.6) & (np.abs(cv.x - w / 2) < w / 2 - 2.4) & (cv.x < end - 1)
    cv.put(ridge, blk, 0.98 - (ry - 1.6) * 0.22, 0.3)
    cv.rim(NIGHT, 0.32)


def slope_ends(cv: Canvas, w: int) -> np.ndarray:
    return np.abs(cv.x - w / 2) < w / 2 - 0.4


def fence(cv: Canvas, w: int) -> None:
    """Bamboo canes tied to two rails."""
    bam = far(BAMBOO)
    for y in (3.5, 9.5):
        cv.beam(1, y, w - 2, 2, bam, -0.2)
    for i, x in enumerate(range(2, w - 3, 4)):
        top = 0.5 + 2.2 * float(noise(np.array(i), np.array(w), 5))
        cane = cv.post(x, top, 2.6, 15 - top, bam, 0.06 * (i % 3) - 0.04, 0.45)
        cv.blend(cane & ((cv.y + i * 2.3) % 5.5 < 0.6), NIGHT, 0.45)
        cv.put(cv.box(x, 3.5 if i % 2 else 9.5, 2.6, 1.8), far(ROPE), 0.6 - 0.2 * ((cv.x + cv.y) % 2 < 1))
    cv.rim(NIGHT, 0.3)


BANNER_W, BANNER_H = 18, 46


def crest(cv: Canvas, cx: float, cy: float, r: float, ink) -> None:
    """The Red Clan's crest: horns over a ring."""
    d = np.hypot(cv.x - cx, cv.y - cy)
    cv.flat((d <= r) & (d >= r - max(0.8, r * 0.3)), ink)
    for s in (-1, 1):
        cv.flat(
            cv.poly([(cx + s * r * 0.2, cy + r * 0.1), (cx + s * r * 0.75, cy - r * 0.55), (cx, cy + r * 0.7)]), ink
        )


def banner(cv: Canvas, step: int) -> None:
    """A nobori on its pole, the cloth held by loops: it stirs from picture to picture."""
    pole = far(BAMBOO)
    cv.post(1, 1, 2, 45, pole, -0.05)
    cv.beam(1, 2.5, 15, 1.4, pole, 0, 0.3)
    wave = np.sin(cv.y * 0.24 - step * 2.1) * (cv.y - 4) * 0.035
    x = cv.x - 4 - wave * 0.4
    m = (x >= 0) & (x < 11 + wave * 0.8) & (cv.y >= 4.5) & (cv.y < 38 + 0.8 * np.sin(cv.x * 1.3 + step))
    cloth = far(CLOTH)
    cv.put(m, cloth, 0.56 + 0.3 * np.cos(cv.y * 0.24 - step * 2.1 + x * 0.25), 0.3)
    cv.put(m & (cv.y < 7), far(PAPER), 0.5)
    pale = far(PAPER)[3]
    crest(cv, 9.5 + 0.4 * math.sin(3 - step * 2.1), 14, 3.6, pale)
    for y in (21.5, 26.5, 31.5):  # strokes that read as writing
        cv.flat(m & cv.box(6.8, y, 5.4, 1), pale)
        cv.flat(m & cv.box(7.6, y + 1.8, 3.8, 0.8), pale)
        cv.flat(m & cv.poly([(9.8, y + 1), (11, y + 1), (8, y + 4), (6.8, y + 4)]), pale)
    for y in (6, 15, 24, 33):
        cv.flat(cv.box(3, y, 1.5, 1), far(ROPE)[2])
    cv.rim(NIGHT, 0.3)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--preview", help="write a sheet of everything here")
    args = ap.parse_args()
    pieces = {
        "shrine/pillar/cap.png": (PILLAR_W, 11, pillar_cap),
        "shrine/pillar/shaft.png": (SHAFT_W, SHAFT_H, pillar_shaft),
        "shrine/pillar/foot.png": (PILLAR_W, 8, pillar_foot),
        "shrine/pillar/broken.png": (SHAFT_W, 16, pillar_broken),
        "shrine/torii/big.png": (80, 72, lambda cv: torii(cv, 80, 72, near=True)),
    }
    for w, h in ((48, 31), (48, 46), (64, 46)):
        pieces[f"shrine/torii/{w}x{h}.png"] = (w, h, lambda cv, w=w, h=h: torii(cv, w, h))
    for tiles in (2, 3, 4):
        for v in range(3):
            pieces[f"shrine/wall/{tiles}_{v}.png"] = (tiles * 16, WALL_H, lambda cv, t=tiles, v=v: wall(cv, t * 16, v))
        pieces[f"shrine/fence/{tiles}.png"] = (tiles * 16, 15, lambda cv, t=tiles: fence(cv, t * 16))
    for step in range(3):
        pieces[f"shrine/banner/{step}.png"] = (BANNER_W, BANNER_H, lambda cv, s=step: banner(cv, s))
    for path, (w, h, draw) in pieces.items():
        save(path, w, h, draw)
    if args.preview:
        sheet = Image.new("RGB", (1660, 900), (104, 204, 242))
        x = y = 8
        row = 0
        for path in pieces:
            for root, k in ((LOW, 4), (HIGH, 2)):
                img = Image.open(os.path.join(root, path))
                img = img.crop((0, 0, img.width, min(img.height, 60 * 4 // k)))
                img = img.resize((img.width * k, img.height * k), 0)
                if x + img.width > 1650:
                    x, y, row = 8, y + row + 8, 0
                sheet.paste(img, (x, y), img)
                x, row = x + img.width + 8, max(row, img.height)
        sheet.save(args.preview)
    print(len(pieces), "pieces")


if __name__ == "__main__":
    main()
