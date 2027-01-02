"""The temple serpent (scripts/guardians/serpent.py): her head, and her body in slices.

Her body is no picture: the game sets slices along the way she takes through the hall, each
turned as the way turns. So she can lie in any curve.

    serpent_warden, _rage, _free   her head, 88x80, the joint of her neck at (38, 38).
                 `swim` and `bite` have a frame for every pitch of PITCHES; `whole` is the
                 picture of the last blow
    serpent_body   strips of ANGLES slices, 36x36 each: skin, band, band with a diamond, and the
                 tail in six sizes; the same again in the light of the last phase
    serpent_rattle   the end of her tail, in ANGLES slices
    serpent_eyes   what shows of her in a dark mouth
    venom, pool    a drop that flies; what lies on the floor

Usage:
    python tools/gen_serpent_art.py [--preview PATH]
"""

from __future__ import annotations

import argparse
import math
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools.art_canvas import Canvas, mix, rgb, save  # noqa: E402

JADE = rgb("0a2c34", "125048", "1e8060", "4cb878", "a4e89c", "ecfcc4")
BAND = rgb("081c30", "0e3048", "1a5068", "3c8894", "8cc8c0")
BELLY = rgb("7c4828", "bc8038", "ecbc5c", "fce8a0", "fffbe0")
GOLD = rgb("5a3020", "9c6428", "d8a040", "f8d878", "fffbd0")
MANE = rgb("5c1428", "a42830", "e0583c", "f8a058", "ffe0a0")
MAW = rgb("3c0c20", "7c1c34", "b83c48", "e87c70")
BONE = rgb("c4b088", "f0e4c0", "fffdf0")
PAPER = rgb("b8a890", "e4d8c0", "fff8e6")
SEAL = rgb("ce2430", "ce2430", "ce2430")
LINE = rgb("0e0c1a", "0e0c1a", "0e0c1a")
INK = (14, 12, 26)
VENOM = rgb("1c5c20", "3c9c28", "84d838", "d4fc70", "fbffd8")
POISON = rgb("3c1c6c", "7030b8", "b45cf0", "e4a8ff", "fcecff")  # the same in the last phase

LOOKS = {
    "serpent_warden": (JADE, BAND, ((255, 206, 70), (255, 250, 200)), True),
    "serpent_warden_rage": (
        mix(JADE, (70, 60, 160), 0.28),
        mix(BAND, (60, 40, 150), 0.3),
        ((120, 220, 255), (236, 252, 255)),
        True,
    ),
    "serpent_warden_free": (JADE, BAND, ((196, 150, 60), (255, 236, 170)), False),
}
HEAD_W, HEAD_H, NECK = 88, 80, 38
SLICE, ANGLES = 36, 32
PITCHES = tuple(range(-60, 91, 15))  # degrees, nose down


def turn(cv: Canvas, degrees: float, cx: float, cy: float) -> tuple:
    """What is drawn from here on is turned about (cx, cy). Returns the old coordinates."""
    a = math.radians(degrees)
    old = cv.x, cv.y
    x, y = cv.x - cx, cv.y - cy
    cv.x, cv.y = cx + x * math.cos(a) + y * math.sin(a), cy - x * math.sin(a) + y * math.cos(a)
    return old


def body(cv: Canvas, look: str, r: float, kind: int, degrees: float) -> None:
    """A slice of her, the way along x, her back up. `kind`: 0 skin, 1 a band, 2 a band with a diamond."""
    skin, band, _, _ = LOOKS[look]
    c = SLICE / 2
    old = turn(cv, degrees, c, c)
    u, v = cv.x - c, (cv.y - c) / r
    wide = 6.5 if r > 5 else 5.0
    cv.flat((np.abs(cv.y - c) < r + 1.3) & (np.abs(u) < wide), INK)
    m = (np.abs(v) < 1) & (np.abs(u) < wide)
    rows = np.floor(v * r / 2.6) % 2
    scales = np.cos((u + rows * 2.2) * math.tau / 4.4) * np.cos(v * r * math.tau / 5.2)
    cv.put(m, band if kind else skin, 0.66 - 0.52 * v * v - 0.3 * v + 0.07 * scales, 0.5)
    plate = np.abs((u + 6.5) % 4.35 - 2.2) > 1.75
    cv.put(m & (v > 0.42), BELLY, 0.95 - 0.55 * (v - 0.3) - 0.34 * plate, 0.4)
    if kind == 2:
        cv.put(m & (np.abs(v + 0.16) + np.abs(u) / 6.2 < 0.5), GOLD, 0.6 - 0.3 * v, 0.5)
    elif kind == 0:
        cv.put(m & (np.abs(v + 0.95) < 0.13), skin, 1.0, 0.3)
    cv.x, cv.y = old


def rattle(cv: Canvas, degrees: float) -> None:
    """Rings of gold, and a tuft of red feathers."""
    c = SLICE / 2
    old = turn(cv, degrees, c, c)
    for a, long in ((-0.62, 12), (0.62, 12), (-0.3, 15), (0.3, 15), (0.0, 17)):
        tip = (c + math.cos(a) * long, c + math.sin(a) * long)
        nx, ny = -math.sin(a) * 2.3, math.cos(a) * 2.3
        mid = (c + math.cos(a) * long * 0.55, c + math.sin(a) * long * 0.55)
        cv.put(cv.poly([(c, c), (mid[0] + nx, mid[1] + ny), tip, (mid[0] - nx, mid[1] - ny)]), MANE,
               0.85 - 0.04 * np.hypot(cv.x - c, cv.y - c), 0.5)  # fmt: skip
    for k, r in enumerate((4.6, 4.0, 3.2)):
        cv.ball(c - 5 + k * 3.6, c, 2.6, r, GOLD, 0.6)
    cv.x, cv.y = old
    cv.rim(INK, 0.9)


def head(cv: Canvas, look: str, jaw: float = 0, pitch: float = 0, tongue: float = 0, eye: str = "open",
         flap: float = 0) -> None:  # fmt: skip
    """Her head, looking right. `jaw`: how far it is open, degrees; `flap`: how the seal lifts."""
    skin, band, glow, sealed = LOOKS[look]
    cx = cy = float(NECK)
    old = turn(cv, pitch, cx, cy)

    def at(x: float, y: float) -> tuple:
        return cx + x, cy + y

    for a, long in ((-112, 17), (-176, 21), (-152, 24), (-131, 22), (176, 20), (158, 21), (140, 20), (122, 15)):
        t = math.radians(a)  # a mane of fins behind the jaw
        tip = at(math.cos(t) * (long + 6) - 2, math.sin(t) * (long + 4) * 0.95 + 1)
        nx, ny = -math.sin(t) * 5.6, math.cos(t) * 5.6
        bx, by = at(math.cos(t) * 4, math.sin(t) * 4)
        fin = cv.poly([(bx + nx, by + ny), tip, (bx - nx, by - ny)])
        ray = (np.arctan2(cv.y - cy, cv.x - cx) * 9) % 1 > 0.5
        cv.put(fin, MANE, 0.72 - 0.02 * np.hypot(cv.x - bx, cv.y - by) + 0.2 * ray, 0.5)
    j = math.radians(jaw)

    def low(x: float, y: float) -> tuple:
        return at(x * math.cos(j) - y * math.sin(j) - 1, 3 + x * math.sin(j) + y * math.cos(j))

    if jaw > 6:
        cv.put(cv.poly([at(-2, -2), at(27, -1), low(24, 1), low(0, 4)]), MAW, 0.6 - 0.02 * (cv.x - cx), 0.4)
    lower = cv.poly([low(-6, 0), low(10, 1), low(25, 1), low(28, 3.5), low(22, 7.6), low(6, 9.6), low(-6, 8)])
    cv.put(lower, BELLY, 0.82 - 0.05 * (cv.y - cy - 6) + 0.01 * (cv.x - cx), 0.5)
    if jaw > 6:
        for x in (9, 14, 19):
            cv.put(cv.poly([low(x, 1.6), low(x + 1.4, -2.6), low(x + 2.8, 1.6)]), BONE, 0.9)
    if tongue:
        x0, y0 = at(24, 3 + jaw * 0.12)
        fork = (x0 + 13 * tongue, y0 - 1)
        cv.limb(((x0, y0), (x0 + 7 * tongue, y0 + 1.5), fork), (1.2, 1.0, 0.8), MANE, 0.3)
        for d in (-3, 3):
            cv.limb((fork, (x0 + 17 * tongue, y0 - 1 + d)), (0.8, 0.4), MANE, 0.3)
    skull = cv.poly([at(-12, -7), at(-5, -13), at(4, -14.5), at(13, -11), at(21, -7.5), at(29, -6), at(32, -2.5),
                     at(30, 1.6), at(16, 2.8), at(2, 5), at(-9, 6)])  # fmt: skip
    d = (cv.y - cy + 4) / 10
    grain = 0.05 * np.cos(cv.x * 1.5) * np.cos(cv.y * 1.5)
    cv.put(skull, skin, 0.66 - 0.34 * d - 0.1 * d * d + 0.006 * (cv.x - cx) + grain, 0.5)
    cv.put(skull & (cv.y - cy > -0.6 - 0.06 * (cv.x - cx)), BELLY, 0.78 - 0.04 * (cv.y - cy), 0.4)
    cv.put(cv.poly([at(-8, -10.5), at(2, -13.6), at(8, -12), at(1, -8.5)]), band, 0.7)
    cv.flat(cv.disc(*at(28.4, -3.6), 1.1, 0.8), INK)
    if jaw > 6:
        for x, long in ((26, 8.6), (21, 4), (16, 3.4)):
            cv.put(cv.poly([at(x - 1.6, 1.2), at(x + 1.6, 1.2), at(x - 0.6, 1.2 + long)]), BONE, 0.95)
    for (hx, hy), drop, contact, bias in (((-3, -12), -5, 0.35, -0.1), ((2, -13.5), -9, 0.62, 0.0)):  # horns
        horn = (at(hx, hy), at(hx - 8, hy - 7), at(hx - 17, hy - 8.5), at(hx - 22, hy + drop))
        cv.limb(horn, (3.2, 2.6, 1.8, 0.5), GOLD, contact, bias)
    cv.limb((at(4, -9.5), at(12, -9.4), at(19, -6)), (1.9, 1.8, 1.0), GOLD, 0.55)
    ex, ey = at(11.5, -5.4)
    if eye == "shut":
        cv.limb(((ex - 3.4, ey - 0.4), (ex, ey + 1.1), (ex + 3.4, ey - 0.2)), (0.8, 0.9, 0.7), LINE, 0)
    elif eye == "hurt":
        for a in (-1, 1):
            cv.limb(((ex - 3, ey - 2.4 * a), (ex + 3, ey + 2.4 * a)), (0.9, 0.9), LINE, 0)
    else:
        lid = cv.poly([(ex - 4.6, ey - 1.4), (ex + 4.6, ey + 0.4), (ex + 2.8, ey + 3), (ex - 2.8, ey + 2.8)])
        if eye == "wild":
            lid = cv.disc(ex, ey, 4.4, 3.6)
        cv.flat(cv.disc(ex, ey + 0.3, 5.4, 4.1) & skull, INK)
        cv.flat(lid, glow[0])
        cv.flat(lid & cv.disc(ex - 0.6, ey - 0.2, 2.2, 1.6), glow[1])
        cv.flat(lid & (np.abs(cv.x - ex - 0.6) < 0.75), INK)
    if sealed:
        sx, sy = at(4.5, -20)
        slip = cv.poly([(sx - 4, sy - 1), (sx + 4, sy + 1), (sx + 5 - flap, sy + 13), (sx - 3 - flap, sy + 11)])
        cv.put(slip, PAPER, 0.9 - 0.02 * (cv.y - sy), 0.4)
        for x0, y0, x1, y1 in ((0.4, 1.8, 0.9, 10), (-2, 4, 3, 5), (-1.8, 7.4, 3, 8.3)):
            ends = ((sx + x0 - flap * y0 / 13, sy + y0), (sx + x1 - flap * y1 / 13, sy + y1))
            cv.limb(ends, (0.7, 0.7), SEAL, 0)
    cv.x, cv.y = old
    cv.rim(INK, 0.9)


POSES: dict[str, list[dict]] = {
    "idle": [dict(), dict(pitch=2, flap=0.6)],
    "lick": [dict(tongue=0.5), dict(tongue=1.0), dict(tongue=1.0, pitch=3), dict(tongue=0.6)],
    "swim": [dict(pitch=p, flap=2) for p in PITCHES],
    "bite": [dict(pitch=p, jaw=44, eye="wild", flap=2.6) for p in PITCHES],
    "rear": [dict(jaw=30, pitch=-14, eye="wild"), dict(jaw=35, pitch=-17, eye="wild", flap=1)],
    "roar": [
        dict(jaw=38, pitch=-12, eye="wild", tongue=0.6),
        dict(jaw=43, pitch=-15, eye="wild", tongue=0.9, flap=1.6),
    ],
    "stuck": [dict(jaw=10, pitch=54, flap=2), dict(jaw=14, pitch=49, flap=3)],
    "dizzy": [dict(jaw=12, pitch=52, eye="hurt", flap=2), dict(jaw=12, pitch=55, eye="hurt", flap=1)],
    "spit": [dict(jaw=12, pitch=-8), dict(jaw=34, pitch=-4, flap=1.4)],
    "hurt": [dict(jaw=30, pitch=-26, eye="hurt", flap=-3), dict(jaw=24, pitch=-20, eye="hurt", flap=-2)],
    "rest": [dict(eye="shut", pitch=6), dict(eye="shut", pitch=8)],
}  # fmt: skip


def strip(cv: Canvas, draw) -> None:
    """ANGLES pictures side by side, each turned by one more step."""
    k = round(SLICE * cv.scale)
    for i in range(ANGLES):
        one = Canvas(SLICE, SLICE, cv.scale)
        draw(one, i * 360 / ANGLES)
        cv.rgb[:, i * k : (i + 1) * k], cv.alpha[:, i * k : (i + 1) * k] = one.rgb, one.alpha


def drop(cv: Canvas, ramp, step: int) -> None:
    """16x16."""
    r = 4.8 + 0.5 * (step % 2)
    cv.put(cv.disc(8, 8, r + 1.4, r + 1.4), ramp[:1], 0)
    cv.ball(8, 8, r, r, ramp, 0.0, 0.1)
    cv.flat(cv.disc(6.6, 6, 1.5, 1.2), ramp[4])
    for k in range(3):
        a = step * 0.9 + k * 2.1
        cv.ball(8 + math.cos(a) * 6.4, 8 + math.sin(a) * 6.4, 1.1, 1.1, ramp[1:], 0.2)


def eyes(cv: Canvas, look: str) -> None:
    """Two eyes in the dark of a mouth; 24x12."""
    glow = LOOKS[look][2]
    for s in (-1, 1):
        x = 12 + s * 5.6
        m = cv.poly([(x - s * 4.6, 7.6), (x - s * 1, 8.8), (x + s * 3.8, 5.6), (x + s * 4.4, 2.8), (x - s * 1.4, 4.8)])
        cv.flat(m, glow[0])
        cv.flat(m & cv.disc(x, 6.4, 2.4, 1.6), glow[1])
        cv.flat(m & (np.abs(cv.x - x) < 0.6), INK)


def pool(cv: Canvas, ramp, step: int) -> None:
    """What lies on the floor and seethes; 32x12, it repeats to the sides."""
    x = cv.x * math.tau / 32
    top = 3.4 + 0.9 * np.sin(x * 2 + step * 1.57) + 0.6 * np.sin(x * 3 - step * 1.57)
    m = cv.y > top
    cv.put(m, ramp, 0.62 - 0.07 * (cv.y - top))
    cv.put(m & (cv.y < top + 1.1), ramp, 0.95)
    for k in range(4):
        bx = (5 + k * 8.3 + 3 * (k % 2)) % 32
        rise = (step + k * 1.7) % 4
        by = 10 - rise * 2
        ring = np.hypot(cv.x - bx, cv.y - by)
        cv.put((ring < 1.9) & m, ramp, 0.78)
        cv.put((ring < 1.0) & m, ramp, 0.3)
        if rise > 2.4:
            cv.ball(bx, 1.6, 1.2, 1.2, ramp[2:], 0.0)


def whole(cv: Canvas) -> None:
    """Her head over her coils, for the picture of the last blow: 150x128."""
    t = np.linspace(0, 1, 160)
    for x, y, r in zip(68 + 46 * np.cos(t * 9.6 + 0.4) * (1 - 0.45 * t), 116 - 34 * t, 12 - 2.5 * (1 - t)):
        cv.flat(cv.disc(x, y, r, r), INK)
    for k in t:  # her neck
        x = 62 + 22 * math.sin(k * 4.6) - 10 * k
        cv.flat(cv.disc(x, 84 - 46 * k, 12, 12), INK)
    part = Canvas(HEAD_W, HEAD_H, cv.scale)
    head(part, "serpent_warden", jaw=34, pitch=-14, eye="hurt")
    dx = round(6 * cv.scale)
    on = part.alpha > 0
    h, w = on.shape
    cv.rgb[:h, dx : dx + w][on] = part.rgb[on]
    cv.alpha[:h, dx : dx + w][on] = 255


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="write her heads and a length of her")
    args = ap.parse_args()
    for look in LOOKS:
        for pose, frames in POSES.items():
            for n, how in enumerate(frames):
                save(f"entities/boss/{look}/{pose}/{n}.png", HEAD_W, HEAD_H, lambda cv, k=look, h=how: head(cv, k, **h))
    save("entities/boss/serpent_warden/whole/0.png", 150, 128, whole)
    slices = [(12.0, 0), (12.0, 1), (12.0, 2), (4.4, 0), (5.8, 1), (7.0, 0), (8.2, 0), (9.4, 1), (10.6, 0)]
    for i, look in enumerate(("serpent_warden", "serpent_warden_rage")):
        for n, (r, kind) in enumerate(slices):
            save(f"entities/boss/serpent_body/{i * len(slices) + n}.png", SLICE * ANGLES, SLICE,
                 lambda cv, k=look, a=r, b=kind: strip(cv, lambda c, d: body(c, k, a, b, d)))  # fmt: skip
    save("entities/boss/serpent_rattle/0.png", SLICE * ANGLES, SLICE, lambda cv: strip(cv, rattle))
    for n, look in enumerate(("serpent_warden", "serpent_warden_rage")):
        save(f"entities/boss/serpent_eyes/{n}.png", 24, 12, lambda cv, k=look: eyes(cv, k))
    for name, ramp in (("", VENOM), ("_rage", POISON)):
        for n in range(4):
            save(f"entities/boss/venom{name}/{n}.png", 16, 16, lambda cv, k=n, c=ramp: drop(cv, c, k))
            save(f"entities/boss/pool{name}/{n}.png", 32, 12, lambda cv, k=n, c=ramp: pool(cv, c, k))
    if args.preview:
        sheet = Image.new("RGB", (HEAD_W * 2 * 11, HEAD_H * 2 * len(POSES)), (150, 140, 128))
        for row, frames in enumerate(POSES.values()):
            for n in range(len(frames)):
                one = Canvas(HEAD_W, HEAD_H, 2)
                head(one, "serpent_warden_rage" if row % 3 == 2 else "serpent_warden", **frames[n])
                img = one.image()
                sheet.paste(img, (n * HEAD_W * 2, row * HEAD_H * 2), img)
        sheet.save(args.preview)


if __name__ == "__main__":
    main()
