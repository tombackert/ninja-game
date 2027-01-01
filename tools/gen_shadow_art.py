"""Pixel art of the Red Shadow (scripts/guardians/shadow.py), drawn like the Gatekeeper.

A warrior of the Red Clan: a tall dark figure, a long red scarf, half a mask,
one blade. He wears no seal. Like the Gatekeeper (tools/gen_boss_art.py) he is a
doll: a pose names where the head, hands and feet are, how blade and scabbard
lie and how the scarf flies, and every frame is a line in `poses`.

Frames are 112x72, facing right, the feet on the bottom row and the hitbox's
middle in the middle, at two densities (tools/art_canvas.py).

    deep_warden         the fight's first two phases
    deep_warden_rage    the last: embers run along scarf and blade
    deep_warden_mirror  one of his mirrors: the same without any red

Usage:
    python tools/gen_shadow_art.py [--preview /path/to/montage.png]
"""

from __future__ import annotations

import argparse
import math
import os
import shutil
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools.art_canvas import HIGH, LOW, NIGHT, Canvas, mix, rgb, save  # noqa: E402
from tools.gen_boss_art import bar, joint, star  # noqa: E402

W, H = 112, 72
CX, GROUND = W / 2, H

CLOTH = rgb("12122a", "1e2044", "2e3262", "454c86", "6a74ac")
CLOTH_FAR = rgb("0e0e22", "171834", "22254c", "323766", "485088")
PLEAT = rgb("16122c", "261f48", "3a3068", "544a8c", "766cb0")
PLATE = rgb("15152c", "242648", "3a3f6e", "5c669a", "96a4cc")
STEEL = rgb("53608a", "8f9ec2", "ccd8ea", "f2f7fd", "ffffff")
GOLD = rgb("7a4a24", "b87a2c", "eeb440", "ffdc74", "fff4c0")
SKIN = rgb("8a5046", "b87460", "dc9c7c", "f2c09c", "ffdcbc")
WRAP = rgb("3a3658", "5c5880", "8a86aa", "b8b6ce", "e4e4f0")
INK = (16, 10, 28)

LOOKS = {
    "deep_warden": dict(
        red=rgb("6a0e26", "a31a32", "dc3340", "ff6a58", "ffb09a"), eye=(255, 236, 190), blade=STEEL, tint=None
    ),
    "deep_warden_rage": dict(
        red=rgb("8c1420", "d02c2a", "ff5a34", "ff9a48", "ffe08a"), eye=(255, 214, 96),
        blade=rgb("c04a30", "ff8a4a", "ffd28a", "fff4d0", "ffffff"), tint=((96, 20, 34), 0.14),
    ),
    "deep_warden_mirror": dict(
        red=rgb("2a2a52", "3c4070", "565e94", "7c86b8", "a8b2d8"), eye=(150, 170, 220),
        blade=rgb("3c4470", "5c688f", "8c98bc", "b4bed8", "d4dcec"), tint=((70, 84, 140), 0.34),
    ),
}  # fmt: skip


# --- parts ---------------------------------------------------------------------------
def scarf(cv: Canvas, neck, red, fly: tuple, step: int) -> None:
    """Two long tails from the nape. `fly`: where they point (px) and how hard they wave."""
    dx, dy, swing = fly
    for n, (share, width, lag) in enumerate(((0.74, 2.3, 1.9), (1.0, 2.9, 0.0))):
        points, radii = [], []
        for k in range(9):
            t = k / 8
            wave = math.sin(t * 5.2 - step * math.pi / 2 - lag) * swing * t
            length = math.hypot(dx, dy) or 1
            ox, oy = -dy / length * wave, dx / length * wave
            sag = 5.0 * t * t * (1 - min(1, abs(dy) / 30))
            points.append((neck[0] - 2 + dx * share * t + ox, neck[1] + n * 1.2 + dy * share * t + oy + sag))
            radii.append(width * (1 - 0.55 * t) * (0.82 + 0.25 * math.sin(t * 9 + n)))
        cv.limb(points, radii, red, 0.45, -0.12 if n == 0 else 0.02)
        if cv.fine:  # a fold along it
            cv.limb([(x, y + 0.5) for x, y in points[:7]], [0.35] * 7, red[:2], 0.0, -0.3)


def katana(cv: Canvas, hand, angle: float, steel, red, length: float = 27) -> None:
    """The blade, a little bowed, held at `hand`, pointing `angle` degrees (0 right, -90 up)."""
    a = math.radians(angle)
    ux, uy = math.cos(a), math.sin(a)

    def at(along: float, across: float = 0.0):
        return hand[0] + ux * along - uy * across, hand[1] + uy * along + ux * across

    bar(cv, at(-5.5), at(3.4), 1.15, 1.15, red, 0.5)
    if cv.fine:
        for k in range(-5, 3, 2):
            bar(cv, at(k), at(k + 0.7), 1.15, 1.15, [INK], 0.0)
    bar(cv, at(3.2), at(4.4), 2.5, 2.5, GOLD, 0.5)
    points = [at(4.2 + k * (length - 4.2) / 6, -2.2 * math.sin(k / 6 * math.pi * 0.5) ** 2) for k in range(7)]
    cv.limb(points, [1.25, 1.25, 1.2, 1.15, 1.0, 0.8, 0.15], steel, 0.55, 0.14)
    if cv.fine:
        cv.limb([(x + uy * 0.5, y - ux * 0.5) for x, y in points[:6]], [0.3] * 6, steel[4:], 0.0, 0.5)


def scabbard(cv: Canvas, hip, angle: float, red) -> None:
    a = math.radians(angle)
    end = (hip[0] + math.cos(a) * 24, hip[1] + math.sin(a) * 24)
    start = (hip[0] - math.cos(a) * 4, hip[1] - math.sin(a) * 4)
    middle = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2 + 1.1)
    cv.limb((start, middle, end), (1.5, 1.5, 1.3), red[:4], 0.55, -0.1)
    bar(cv, start, (start[0] + math.cos(a) * 1.6, start[1] + math.sin(a) * 1.6), 1.9, 1.9, GOLD, 0.3)
    cv.ball(end[0], end[1], 1.5, 1.5, GOLD, 0.4)


def arm(cv: Canvas, shoulder, hand, bend: float, ramp, red) -> None:
    elbow = joint(shoulder, hand, bend)
    cv.limb((shoulder, elbow, hand), (2.9, 2.5, 1.8), ramp, 0.55)
    a = (elbow[0] + (hand[0] - elbow[0]) * 0.3, elbow[1] + (hand[1] - elbow[1]) * 0.3)
    b = (elbow[0] + (hand[0] - elbow[0]) * 0.84, elbow[1] + (hand[1] - elbow[1]) * 0.84)
    if math.dist(a, b) > 0.8:  # an iron sleeve, laced
        bar(cv, a, b, 2.5, 2.2, PLATE, 0.45)
        bar(cv, a, (a[0] + (b[0] - a[0]) * 0.22, a[1] + (b[1] - a[1]) * 0.22), 2.6, 2.6, red, 0.0)
    cv.ball(hand[0], hand[1], 2.1, 2.0, WRAP, 0.55, 0.02)


def leg(cv: Canvas, thigh, foot, bend: float, ramp, red) -> None:
    """Wide trousers, gathered over a wrapped shin."""
    knee = joint(thigh, foot, bend)
    shin = (knee[0] + (foot[0] - knee[0]) * 0.5, knee[1] + (foot[1] - knee[1]) * 0.5)
    cv.limb((shin, foot), (2.2, 1.7), WRAP, 0.5, -0.1)
    if cv.fine:
        for k in (0.35, 0.6, 0.85):
            p = (shin[0] + (foot[0] - shin[0]) * k, shin[1] + (foot[1] - shin[1]) * k)
            cv.blend(cv.box(p[0] - 2.4, p[1] - 0.2, 4.8, 0.6), NIGHT, 0.45)
    cv.put(cv.disc(foot[0] + 1.2, foot[1] + 0.6, 3.6, 1.7) & (cv.y < GROUND), ramp, 0.5 - 0.12 * (cv.y - foot[1]), 0.5)
    m = cv.limb((thigh, knee, shin), (4.3, 4.5, 3.4), ramp, 0.55)
    if cv.fine:  # pleats
        cv.blend(m & ((cv.x + (cv.y - thigh[1]) * 0.25) % 2.6 < 0.55), NIGHT, 0.34)
    bar(cv, shin, (shin[0] + (foot[0] - shin[0]) * 0.22, shin[1] + (foot[1] - shin[1]) * 0.22), 2.7, 2.6, red, 0.3)


def guard(cv: Canvas, x: float, y: float, red, s: float = 1.0) -> None:
    """A shoulder guard: laced rows of iron, swept out."""
    for row in range(3):
        w = (3.2 + row * 0.9) * s
        top = y - 3.2 * s + row * 2.3 * s
        m = cv.put(cv.box(x - w, top, 2 * w, 2.5 * s), PLATE, 0.9 - (cv.y - top) * 0.2, 0.6)
        cv.put(m & (cv.y >= top + 1.7 * s), red, 0.62 - 0.2 * ((cv.x * 1.0) % 2 < 1))
    cv.put(cv.box(x - 3.3 * s, y - 3.9 * s, 6.6 * s, 0.9), GOLD, 0.7, 0.3)


def head(cv: Canvas, x: float, y: float, look: dict, face: str, tilt: float) -> None:
    """Hood, half a mask, the eyes between. `face`: open, shut, wild, hurt."""
    red, t = look["red"], tilt
    # A tail of hair through the hood
    for dx, dy, r, bias in ((-9, -7, 1.7, 0.1), (-12, -3, 1.9, 0.0), (-11, 2, 1.5, -0.1)):
        cv.limb(
            ((x - 3, y - 4), (x - 7, y - 5 + dy * 0.2), (x + dx - 3, y + dy + t)), (r, r * 0.9, 0.15), CLOTH, 0.5, bias
        )
    cv.ball(x - 3.8, y - 4.2, 2.0, 2.0, red, 0.5)
    cv.ball(x, y, 6.2, 6.4, CLOTH, 0.7)
    # The slit of the face
    cv.put(cv.disc(x + 2.6, y - 0.4, 3.9, 2.1), SKIN, 0.44 + 0.08 * (cv.x - x - 2) - 0.1 * (cv.y - y), 0.5)
    cv.blend(cv.disc(x + 2.6, y - 1.6, 4, 1.2), NIGHT, 0.35)
    # The mask: jaws of an oni over nose and mouth
    jaw = cv.poly(
        [
            (x - 2.4, y + 1.1),
            (x + 6.6, y + 0.9),
            (x + 7.2, y + 2.8),
            (x + 4.6, y + 6.4),
            (x + 0.2, y + 6.2),
            (x - 2.6, y + 3.6),
        ]
    )
    cv.put(jaw, red, 0.66 + 0.05 * (cv.x - x) - 0.12 * (cv.y - y - 1), 0.5)
    cv.flat(cv.box(x + 1.6, y + 3.6, 4.6, 0.8), INK)
    for tx in (x + 1.9, x + 5.2):
        cv.limb(((tx, y + 4.4), (tx, y + 2.6)), (0.7, 0.15), rgb("dec898", "fffbe8"), 0.0, 0.3)
    # Eyes
    for ex in (x + 1.7, x + 4.9):
        if face in ("open", "wild"):
            tall = 1.3 if face == "open" else 1.7
            cv.flat(cv.box(ex - 1.1, y - 1.1, 2.3, tall), INK)
            cv.flat(cv.box(ex - 0.5, y - 1.0, 1.5, tall - 0.3), look["eye"])
        elif face == "shut":
            cv.flat(cv.box(ex - 1.1, y - 0.2, 2.2, 0.6), INK)
        else:
            for k in (-0.8, 0.0, 0.8):
                cv.flat(cv.box(ex + k - 0.3, y - 0.5 - abs(k) * 0.7, 0.8, 0.7), INK)
    # The brow plate with a crest of two blades
    cv.put(cv.poly([(x - 2.4, y - 4.6), (x + 6.0, y - 4.4), (x + 6.6, y - 1.9), (x - 2.6, y - 1.8)]), PLATE,
           1.0 - 0.2 * (cv.y - y + 4.6) + 0.02 * (cv.x - x), 0.5)  # fmt: skip
    for s, dx in ((-1, 1.4), (1, 3.4)):
        cv.limb(
            ((x + dx, y - 3.6), (x + dx + s * 2.8, y - 6.6), (x + dx + s * 3.0, y - 11.2)),
            (1.1, 1.0, 0.15),
            GOLD,
            0.5,
            0.08,
        )
    cv.ball(x + 2.4, y - 3.5, 1.2, 1.2, red, 0.4, 0.15)


def warrior(cv: Canvas, pose: dict, look: dict) -> None:
    """One frame: `body` the trunk's middle, `head`, `back` / `front` the hands, `feet`,
    `blade` its angle and hand (None: it is in the scabbard), `saya` the scabbard's angle,
    `fly` the scarf, `turned` shows him from behind."""
    red = look["red"]

    def at(p):
        return CX + p[0] + 0.5, GROUND + p[1] - 0.5

    bx, by = at(pose["body"])
    lean = pose.get("lean", 0)
    neck = (bx + lean, by - 8)
    hip = (bx, by + 6)
    back, front = at(pose["back"]), at(pose["front"])
    angle, holder = pose.get("blade", (None, None))
    behind = pose.get("behind", False)
    scarf(cv, neck, red, pose.get("fly", (-26, 2, 3)), pose.get("step", 0))
    saya = pose.get("saya", 152)
    if angle is not None and holder == "back":
        katana(cv, back, angle, look["blade"], red)
    arm(cv, (neck[0] - 4, neck[1] + 3), back, pose.get("bend_back", 2.5), CLOTH_FAR, red)
    guard(cv, neck[0] - 5.4, neck[1] + 3, red, 0.72)
    feet = [(CX + f[0] + 0.5, GROUND - 2.2 + f[1]) for f in pose["feet"]]
    leg(cv, (hip[0] - 2.4, hip[1] + 1), feet[0], pose.get("knees", (-2, 2))[0], mix(PLEAT, NIGHT, 0.24), red)
    scabbard(cv, (hip[0] - 1, hip[1] - 2), saya, red)
    leg(cv, (hip[0] + 2.4, hip[1] + 1), feet[1], pose.get("knees", (-2, 2))[1], PLEAT, red)
    # Trunk: cloth, a laced breastplate, a broad sash
    cv.limb((neck, (bx, by + 1), hip), (4.6, 5.4, 4.8), CLOTH, 0.55)
    chest = cv.limb(((neck[0] + 0.8, neck[1] + 3), (bx + 0.9, by + 0.6)), (4.5, 4.7), PLATE, 0.45)
    for k in range(3):
        y = neck[1] + 3.6 + k * 2.6
        cv.put(chest & (np.abs(cv.y - y) < (0.45 if cv.fine else 0.6)), red, 0.55 - 0.22 * ((cv.x * 0.8) % 2 < 0.8))
    for k in (0, 1):  # skirts of the armor
        cv.put(cv.poly([(hip[0] - 5.4 + k * 5.6, hip[1] - 1), (hip[0] - 0.4 + k * 5.6, hip[1] - 1),
                        (hip[0] + 0.3 + k * 6.3, hip[1] + 5), (hip[0] - 6.4 + k * 6.3, hip[1] + 5)]),
               PLATE, 0.86 - 0.11 * (cv.y - hip[1]), 0.55)  # fmt: skip
        cv.put(cv.box(hip[0] - 6.3 + k * 6.3, hip[1] + 3.9, 6.6, 1.1), red, 0.55)
    sash = cv.put(cv.box(hip[0] - 5.2, hip[1] - 3.4, 10.4, 3), red, 0.8 - 0.2 * (cv.y - hip[1] + 3.4), 0.55)
    cv.blend(sash & (np.abs(cv.y - hip[1] + 2) < 0.3), NIGHT, 0.35)
    cv.ball(hip[0] + 3.4, hip[1] - 1.8, 1.6, 1.6, red, 0.5, 0.15)
    if angle is None:  # the hilt stands out of the scabbard
        a = math.radians(saya + 180)
        katana_hilt(cv, (hip[0] - 1 + math.cos(a) * 4, hip[1] - 2 + math.sin(a) * 4), a, red)
    hx, hy = at(pose["head"])
    head(cv, hx, hy, look, pose.get("face", "open"), pose.get("tilt", 0))
    # The scarf around the neck
    cv.limb(
        ((neck[0] - 4.4, neck[1] + 0.6), (neck[0] + 0.6, neck[1] + 2.2), (neck[0] + 5, neck[1] + 0.2)),
        (2.1, 2.6, 2.0),
        red,
        0.6,
        0.05,
    )
    if cv.fine:
        cv.limb(
            ((neck[0] - 3.6, neck[1] + 1.2), (neck[0] + 0.8, neck[1] + 2.9), (neck[0] + 4.4, neck[1] + 1)),
            (0.3, 0.35, 0.3),
            red[:2],
            0,
            -0.3,
        )
    shoulder = (neck[0] + 4.4, neck[1] + 4)
    if angle is not None and holder == "front" and behind:
        katana(cv, front, angle, look["blade"], red)
    arm(cv, shoulder, front, pose.get("bend", -2.5), CLOTH, red)
    if angle is not None and holder == "front" and not behind:
        katana(cv, front, angle, look["blade"], red)
        cv.ball(front[0], front[1], 2.1, 2.0, WRAP, 0.5, 0.04)
    guard(cv, shoulder[0] + 0.8, shoulder[1] - 0.6, red, 0.84)
    for sx, sy in pose.get("stars", ()):
        star(cv, front[0] + sx, front[1] + sy, 2.6, 0.3)
    if pose.get("aura"):  # embers that rise
        for k in range(10):
            ex = CX + math.sin(k * 2.4 + pose["step"]) * (10 + k)
            cv.flat(cv.disc(ex, GROUND - 6 - (k * 7 + pose["step"] * 5) % 52, 0.9), red[3 + k % 2])
    if look["tint"]:
        color, k = look["tint"]
        cv.blend(cv.alpha > 0, color, k)
    cv.rim(NIGHT, 0.62)


def katana_hilt(cv: Canvas, at, a: float, red) -> None:
    end = (at[0] + math.cos(a) * 7, at[1] + math.sin(a) * 7)
    bar(cv, at, (at[0] + math.cos(a) * 1.2, at[1] + math.sin(a) * 1.2), 2.4, 2.4, GOLD, 0.5)
    bar(cv, (at[0] + math.cos(a), at[1] + math.sin(a)), end, 1.15, 1.1, red, 0.5)


STAND = ((-6, 0), (5, 0))


def poses() -> dict:
    """Every animation as a list of poses."""
    p: dict = {}
    # Waiting: upright, one hand on the hilt, only the scarf moves
    p["guard"] = [
        dict(body=(0, -20), head=(1, -36), back=(-9, -18), front=(6, -15), feet=((-4, 0), (4, 0)), face="shut",
             fly=(-34, 6, 3.4), step=s, saya=158, bend=-3, bend_back=3)
        for s in range(4)
    ]  # fmt: skip
    p["idle"] = [
        dict(body=(-1, -18 + b), head=(2, -33 + b), back=(-9, -17 + b), front=(9, -16 + b), feet=((-8, 0), (6, 0)),
             blade=(-38 + b * 2, "front"), fly=(-28, 4, 3), step=s, bend=-3)
        for s, b in enumerate((0, 0, 1, 1))
    ]  # fmt: skip
    # One breath before the cut: low, folded around the scabbard
    p["draw"] = [
        dict(body=(-3, -14), head=(5, -26), back=(-6, -14), front=(4, -12), feet=((-13, 0), (8, 0)), lean=6,
             fly=(-30, -3, 2.4), step=s, saya=168, bend=3, bend_back=3, knees=(-3, 4))
        for s in range(4)
    ]  # fmt: skip
    p["cut"] = [
        dict(body=(2, -15), head=(11, -26), back=(-10, -20), front=(18, -19), feet=((-19, -1), (13, 0)), lean=9,
             blade=(-4, "front"), fly=(-42, -4, 1.4), step=1, bend=-1, saya=176, face="wild", knees=(0, 4))
    ]  # fmt: skip
    # His back is turned: the cut held, the blade shaken off, led to the scabbard, slid home
    p["sheathe"] = [
        dict(body=(1, -13), head=(7, -25), back=(-9, -15), front=(17, -17), feet=((-14, 0), (11, 0)), lean=5,
             blade=(-8, "front"), fly=(-30, 2, 3), step=0, face="shut", knees=(-2, 4)),
        dict(body=(0, -16), head=(3, -30), back=(-8, -15), front=(13, -12), feet=((-10, 0), (8, 0)), lean=2,
             blade=(38, "front"), fly=(-28, 5, 3), step=1, face="shut"),
        dict(body=(0, -18), head=(2, -33), back=(-3, -16), front=(9, -21), feet=((-7, 0), (6, 0)),
             blade=(-150, "front"), fly=(-27, 7, 2.6), step=2, face="shut", bend=-4, saya=155),
        dict(body=(0, -18), head=(2, -33), back=(-3, -16), front=(13, -17), feet=((-7, 0), (6, 0)),
             blade=(166, "front"), behind=True, fly=(-27, 7, 2.6), step=3, face="shut", saya=160),
        dict(body=(0, -18), head=(2, -33), back=(-4, -16), front=(7, -16), feet=((-7, 0), (6, 0)), face="shut",
             fly=(-28, 8, 2.4), step=0, saya=158),
    ]  # fmt: skip
    p["leap"] = [
        dict(body=(0, -20), head=(5, -34), back=(-11, -24), front=(10, -27), feet=((-11, -8), (3, -12)), lean=4,
             blade=(-165, "back"), fly=(-28, 14, 2.5), step=0, knees=(-4, 5)),
        dict(body=(0, -20), head=(4, -35), back=(-11, -29), front=(11, -25), feet=((-8, -5), (6, -9)), lean=3,
             blade=(-140, "back"), fly=(-22, -22, 2.5), step=2, knees=(-3, 4)),
    ]  # fmt: skip
    # On the wall behind him, one hand and both feet against it, stars in the other
    p["cling"] = [
        dict(body=(-1, -20), head=(5, -32), back=(-9, -33), front=(3, -31 - s % 2), feet=((-9, -9), (-7, -2)), lean=3,
             fly=(-3, 26, 3), step=s, bend=6, stars=((0, -4), (3.4, -2)), saya=120, knees=(-6, 7))
        for s in range(4)
    ]  # fmt: skip
    p["throw"] = [
        dict(body=(0, -20), head=(7, -31), back=(-9, -33), front=(17, -24), feet=((-9, -9), (-7, -2)), lean=5,
             fly=(-8, 24, 2), step=1, bend=-1, face="wild", saya=120, knees=(-6, 7))
    ]  # fmt: skip
    p["plunge"] = [
        dict(body=(-1, -28), head=(3, -42), back=(2, -25), front=(4, -23), feet=((-7, -18), (1, -14)), lean=2,
             blade=(90, "front"), fly=(-10, -30, 1.8), step=1, face="wild", knees=(-4, 5), bend=3)
    ]  # fmt: skip
    p["stuck"] = [
        dict(body=(-4, -14 + b), head=(3, -26 + b), back=(8, -20 + b), front=(9, -18 + b), feet=((-14, 0), (3, 0)),
             lean=5, blade=(90, "front"), fly=(-26, 8, 3), step=2 * b + 1, face="open" if b else "hurt", bend=-3,
             knees=(-2, 6))
        for b in (0, 1)
    ]  # fmt: skip
    p["stance"] = [
        dict(body=(-3, -16), head=(5, -29), back=(8, -33), front=(11, -32), feet=((-13, 0), (8, 0)), lean=5,
             blade=(-160 - 4 * (s % 2), "front"), behind=True, fly=(-30, -2, 3), step=s, bend=3, bend_back=-3,
             knees=(-2, 4))
        for s in range(4)
    ]  # fmt: skip
    p["run"] = [
        dict(body=(2, -17 + b), head=(12, -28 + b), back=(-9, -17 + b), front=(-4, -16 + b), feet=f, lean=8,
             blade=(168, "front"), behind=True, fly=(-36, 0, 3.4), step=s, bend=4, knees=k, saya=176)
        for s, (f, b, k) in enumerate((
            (((-15, -4), (12, 0)), 0, (-1, 4)), (((-5, -6), (4, 0)), 1, (-4, 3)),
            (((11, -3), (-12, -2)), 0, (4, -1)), (((4, 0), (-4, -7)), 1, (3, -4)),
        ))
    ]  # fmt: skip
    p["wind"] = [
        dict(body=(-2, -16), head=(7, -28), back=(-5, -35), front=(-3, -36), feet=((-12, 0), (9, 0)), lean=5,
             blade=(-128, "front"), behind=True, fly=(-26, 6, 2.5), step=2, bend=5, face="wild", knees=(-2, 4))
    ]  # fmt: skip
    p["slash"] = [
        dict(body=(3, -15), head=(12, -26), back=(-9, -17), front=(19, -14), feet=((-16, 0), (13, 0)), lean=8,
             blade=(14, "front"), fly=(-38, 0, 2), step=3, bend=-2, face="wild", knees=(0, 4)),
        dict(body=(2, -15), head=(10, -27), back=(-9, -16), front=(14, -9), feet=((-15, 0), (12, 0)), lean=6,
             blade=(44, "front"), fly=(-32, 3, 3), step=0, bend=-2, knees=(0, 4)),
    ]  # fmt: skip
    p["stumble"] = [
        dict(body=(3 + s, -14), head=(11 + s, -23 + abs(s)), back=(-3, -7), front=(16, -5), feet=((-10, 0), (9, 0)),
             lean=6, blade=(24, "front"), fly=(-20, 12, 2.5), step=s + 2, face="hurt", bend=-2, tilt=s, knees=(-1, 4))
        for s in (-1, 0, 1, 0)
    ]  # fmt: skip
    p["hurt"] = [
        dict(body=(-4, -17), head=(-6, -30), back=(-15, -25), front=(8, -28), feet=((-9, 0), (9, -3)), lean=-5,
             blade=(-62, "front"), fly=(24, -6, 2.5), step=1, face="hurt", tilt=2, bend=3)
    ]  # fmt: skip
    # The next phase: the blade before his face, the scarf straight up
    p["roar"] = [
        dict(body=(0, -19), head=(1, -34), back=(7, -24), front=(8, -25), feet=((-8, 0), (7, 0)),
             blade=(-90, "front"), fly=(-14, -28, 4), step=s, face="wild", bend=-3, bend_back=-3, aura=True)
        for s in range(4)
    ]  # fmt: skip
    p["defeat"] = [
        dict(body=(-3, -11 + b), head=(3, -22 + b), back=(-9, -2), front=(9, -4), feet=((-13, 0), (4, 0)), lean=4,
             blade=(0, "front"), fly=(-18, 14, 1.5), step=b, face="hurt", knees=(-2, 6))
        for b in (0, 1)
    ]  # fmt: skip
    # On one knee before the ninja, the blade laid down in front of him
    p["bow"] = [
        dict(body=(-3, -12 + b), head=(6, -21 + b), back=(-2, -7), front=(8, -3), feet=((-13, 0), (3, 0)), lean=6,
             blade=(2, "front"), fly=(-20, 12, 1.5), step=b * 2, face="shut", knees=(-2, 6))
        for b in (0, 1)
    ]  # fmt: skip
    return p


def montage(path: str) -> None:
    rows = list(poses().items())
    out = Image.new("RGB", (5 * (W + 2) * 2 * 2, ((len(rows) + 1) // 2) * (H + 2) * 2), (74, 132, 158))
    for n, (name, frames) in enumerate(rows):
        for i in range(len(frames)):
            img = Image.open(os.path.join(HIGH, f"entities/boss/deep_warden/{name}/{i}.png"))
            out.paste(img, ((n % 2 * 5 + i) * (W + 2) * 2, n // 2 * (H + 2) * 2), img)
    out.save(path)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="also write a montage of every frame")
    args = ap.parse_args()
    for look, colors in LOOKS.items():
        for root in (LOW, HIGH):
            shutil.rmtree(os.path.join(root, "entities", "boss", look), ignore_errors=True)
        for name, frames in poses().items():
            for i, pose in enumerate(frames):
                save(f"entities/boss/{look}/{name}/{i}.png", W, H, lambda cv, p=pose, c=colors: warrior(cv, p, c))
    if args.preview:
        montage(args.preview)
    print("frames:", sum(len(f) for f in poses().values()) * len(LOOKS))


if __name__ == "__main__":
    main()
