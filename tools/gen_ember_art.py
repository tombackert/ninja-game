"""Pixel art of the Ember Keeper (scripts/guardians/ember.py), drawn like the Gatekeeper.

The smith of the gate: broad and bent from his work, an iron mask with a beard of
fire under it, a leather apron, one iron sleeve, and a hammer as long as he is high.
A doll as in tools/gen_boss_art.py: a pose names where body, head, hands and feet
are, and every frame is a line in `poses`.

Frames are 136x112, facing right, the feet on the bottom row and the hitbox's
middle in the middle, at two densities (tools/art_canvas.py).

    fire_warden        the fight's first two phases
    fire_warden_rage   the last: his fire burns blue
    fire_warden_free   after it: the seal is gone, the fire is calm

    maul, maul_rage    the hammer as it flies, in eight turns (56x56)
    coal, coal_rage    a lump of fire he knocks out of the floor, in four turns (16x16)
    blaze, blaze_rage  flames over a plate of the floor, 32 px wide (32x36)
    slab, slab_rage    a plate of the floor as it heats up, from a seam that glows to white (64x12)

Usage:
    python tools/gen_ember_art.py [--preview /path/to/montage.png]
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
from tools.gen_boss_art import bar, flame, joint  # noqa: E402
from tools.gen_ember_hall import BLUE, BRASS, EMBER, IRON, LEATHER, WOOD  # noqa: E402

W, H = 136, 112
CX, GROUND = W / 2, H

SKIN = rgb("43201f", "733a30", "a85d44", "d48a60", "f2bd8c")
FAR = mix(SKIN, (40, 24, 40), 0.36)
CLOTH = rgb("1c1a2a", "2e2b40", "46425a", "656078", "8c869a")
CLOTH_FAR = mix(CLOTH, (20, 14, 30), 0.3)
BAND = rgb("8c8494", "c4bcc4", "ece6e6", "ffffff")
PAPER = rgb("b8a890", "e4d8c0", "fff8e6")
SEAL = (206, 36, 48)
INK = (18, 10, 24)
CALM = rgb("7a3c1a", "c8782c", "f4b450", "ffe08c", "fffbe0")

LOOKS = {
    "fire_warden": dict(fire=EMBER, seal=True, wild=1.0),
    "fire_warden_rage": dict(fire=BLUE, seal=True, wild=1.35),
    "fire_warden_free": dict(fire=CALM, seal=False, wild=0.75),
}


def maul(cv: Canvas, hand, angle: float, fire, back: float = 15, reach: float = 31) -> None:
    """The hammer, held at `hand`; its head lies `reach` px away at `angle` (0 right, -90 up)."""
    a = math.radians(angle)
    ux, uy = math.cos(a), math.sin(a)

    def at(along: float, across: float = 0.0):
        return hand[0] + ux * along - uy * across, hand[1] + uy * along + ux * across

    bar(cv, at(-back), at(reach), 1.7, 1.9, WOOD, 0.6, 0.08)
    bar(cv, at(-back - 2), at(-back + 1.5), 2.4, 2.4, BRASS, 0.5)
    if cv.fine:
        for k in range(-6, 8, 3):  # the grip is wound
            bar(cv, at(k), at(k + 1), 1.9, 1.9, LEATHER[:3], 0.0)
    bar(cv, at(reach - 6), at(reach - 3.4), 2.9, 2.9, BRASS, 0.5)
    # Its head lies across the haft: iron, both faces still hot
    bar(cv, at(reach + 2, -11), at(reach + 2, 11), 6.2, 6.2, IRON, 0.6, 0.02)
    for s in (-1, 1):
        bar(cv, at(reach + 2, s * 8.6), at(reach + 2, s * 10), 6.9, 6.9, BRASS, 0.3)
        bar(cv, at(reach + 2, s * 10), at(reach + 2, s * 13), 6.4, 6.0, fire, 0.3, 0.16)
    bar(cv, at(reach + 2, -3.4), at(reach + 2, 3.4), 2.2, 2.2, fire, 0.0, 0.1)  # the smith's mark
    bar(cv, at(reach + 2, -2), at(reach + 2, 2), 1.0, 1.0, IRON[:2], 0.0)


def arm(cv: Canvas, shoulder, hand, bend: float, skin, iron: bool, fire) -> None:
    elbow = joint(shoulder, hand, bend)
    cv.limb((shoulder, elbow, hand), (5.2, 4.2, 3.4), skin, 0.6)
    a = (elbow[0] + (hand[0] - elbow[0]) * 0.12, elbow[1] + (hand[1] - elbow[1]) * 0.12)
    b = (elbow[0] + (hand[0] - elbow[0]) * 0.86, elbow[1] + (hand[1] - elbow[1]) * 0.86)
    if math.dist(a, b) > 1:
        if iron:  # a sleeve of iron
            bar(cv, a, b, 4.8, 4.3, IRON, 0.55)
            bar(cv, a, (a[0] + (b[0] - a[0]) * 0.18, a[1] + (b[1] - a[1]) * 0.18), 5.1, 5.1, BRASS, 0.3)
        else:  # fire under the skin
            pts = [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t + (1 if k % 2 else -1))
                   for k, t in enumerate((0, 0.35, 0.7, 1))]  # fmt: skip
            cv.limb(pts, (0.3, 0.9, 0.8, 0.3), fire, 0.3, 0.1)
    cv.ball(hand[0], hand[1], 4.2, 3.9, IRON if iron else skin, 0.65, 0.04)
    if cv.fine:
        for k in (-1.7, 0.0, 1.7):
            cv.blend(cv.box(hand[0] + k - 0.2, hand[1] - 0.4, 0.5, 3.0), NIGHT, 0.4)


def leg(cv: Canvas, thigh, foot, bend: float, ramp) -> None:
    knee = joint(thigh, foot, bend)
    cv.limb((thigh, knee, (foot[0], foot[1] - 1)), (5.6, 5.0, 3.6), ramp, 0.55)
    shin = (knee[0] + (foot[0] - knee[0]) * 0.5, knee[1] + (foot[1] - knee[1]) * 0.5)
    bar(cv, shin, (foot[0], foot[1]), 3.9, 3.7, LEATHER, 0.45, -0.1)
    boot = ((cv.x - foot[0] - 1.8) / 6.2) ** 2 + ((cv.y - foot[1] - 1.2) / 3.0) ** 2 < 1
    cv.put(boot & (cv.y < GROUND), IRON, 0.62 - 0.16 * (cv.y - foot[1]), 0.5)


def head(cv: Canvas, x: float, y: float, look: dict, face: str, step: int, tilt: float) -> None:
    """An iron mask under a white band, fire for a beard. `face`: open, shut, wild, hurt."""
    fire, wild = look["fire"], look["wild"] * (1.25 if face == "wild" else 1.0)
    # The knot of his hair, and the band's ends
    cv.ball(x - 5.6, y - 8.4, 3.0, 3.4, CLOTH, 0.5)
    for k, (dx, dy) in enumerate(((-15, -1), (-13, 4))):
        wave = math.sin(step * math.pi / 2 + k * 2) * 1.6
        cv.limb(
            ((x - 6, y - 4), (x - 10, y - 4.4 + wave * 0.5), (x + dx, y + dy - 2 + wave)), (1.5, 1.5, 0.9), BAND, 0.45
        )
    cv.ball(x - 0.6, y - 1, 7.4, 7.8, SKIN, 0.7)
    # His beard: three tongues of flame, blown back
    for k, (dx, half, high) in enumerate(((-3.6, 3.0, 9), (5.6, 2.8, 10), (1.2, 4.2, 14))):
        sway = math.sin(step * math.pi / 2 + k * 1.7) * 1.3
        tip = (x + dx - 2.2 + sway, y + 4 + high * wild)
        cv.limb(((x + dx, y + 3), (x + dx + 0.6, y + 4 + high * 0.45 * wild), tip), (half, half * 0.8, 0.2), fire, 0.4,
                0.02 + 0.1 * (k == 2))  # fmt: skip
        cv.limb(((x + dx, y + 3), (x + dx + 0.3, y + 4 + high * 0.4 * wild)), (half * 0.55, 0.3), fire[2:], 0.0, 0.2)
    # The mask
    plate = cv.poly([(x - 4.4, y - 5.2), (x + 6.6, y - 5.4), (x + 8.0, y - 1.0), (x + 8.8, y + 1.8), (x + 6.4, y + 5.6),
                     (x + 1.0, y + 6.4), (x - 3.4, y + 4.6), (x - 5.0, y)])  # fmt: skip
    cv.put(plate, IRON, 0.72 + 0.03 * (cv.x - x) - 0.07 * (cv.y - y), 0.6)
    cv.limb(((x + 6.6, y - 2.4), (x + 9.0, y + 1.0), (x + 7.4, y + 2.0)), (1.1, 1.5, 0.8), IRON, 0.3, 0.16)  # its nose
    for k in range(3):  # slits to breathe through
        cv.flat(cv.box(x + 0.4 + k * 2.1, y + 3.1, 1.0, 2.2), fire[2])
    for ex in (x + 0.8, x + 5.0):
        if face in ("open", "wild"):
            tall = 1.5 if face == "open" else 2.3
            cv.flat(cv.box(ex - 1.6, y - 1.9, 3.1, tall + 0.7), INK)
            cv.flat(cv.box(ex - 1.1, y - 1.5, 2.2, tall), fire[3])
            cv.flat(cv.box(ex - 0.2, y - 1.5, 0.9, tall * 0.7), (255, 255, 255))
        elif face == "shut":
            cv.flat(cv.box(ex - 1.5, y - 0.8, 3.0, 0.8), INK)
        else:
            for k in (-1.0, 0.0, 1.0):
                cv.flat(cv.box(ex + k - 0.4, y - 1.0 - abs(k) * 0.8, 1.0, 0.9), fire[3])
    cv.put(
        cv.poly([(x - 1.4, y - 3.4), (x + 7.6, y - 2.9 + tilt), (x + 7.6, y - 1.7 + tilt), (x - 1.4, y - 2.1)]),
        IRON,
        0.9,
        0.4,
    )
    for bx, by in ((x - 3.2, y - 3.0), (x - 3.2, y + 2.4)):
        cv.ball(bx, by, 0.9, 0.9, BRASS, 0.3)
    band = cv.poly([(x - 7.4, y - 7.4), (x + 6.2, y - 8.2), (x + 7.4, y - 4.8), (x - 7.4, y - 3.8)])
    cv.put(band, BAND, 0.95 - 0.12 * (cv.y - y + 8) + 0.02 * (cv.x - x), 0.55)
    if look["seal"]:
        sway = tilt * 0.8
        strip = cv.poly([(x - 0.4, y - 8.4), (x + 4.0, y - 8.6), (x + 4.5 + sway, y - 0.4), (x + 0.1 + sway, y - 0.2)])
        cv.put(strip, PAPER, 0.9 - 0.05 * (cv.y - y + 8), 0.5)
        for dy, half in ((-7.2, 1.3), (-5.6, 0.8), (-4.0, 1.4)):
            cv.flat(cv.box(x + 2.0 - half, y + dy, 2 * half, 0.8), SEAL)
        cv.flat(cv.box(x + 1.6, y - 7.4, 0.8, 5.6), SEAL)


def smith(cv: Canvas, pose: dict, look: dict) -> None:
    """`body` the trunk's middle, `head`, `back` / `front` the hands, `feet`, `maul` the
    hammer's angle and the hand that leads it, `behind` True for a hammer behind him."""
    fire = look["fire"]

    def at(p):
        return CX + p[0], GROUND + p[1]

    bx, by = at(pose["body"])
    lean = pose.get("lean", 4)
    neck = (bx + lean, by - 11)
    hip = (bx - lean * 0.3, by + 9)
    back, front = at(pose["back"]), at(pose["front"])
    step = pose.get("step", 0)
    angle = pose.get("maul")
    held = back if pose.get("held") == "back" else front
    reach = pose.get("reach", 31)
    if angle is not None and pose.get("behind"):
        maul(cv, held, angle, fire, reach=reach)
    arm(cv, (neck[0] - 7, neck[1] + 5), back, pose.get("bend_back", 4), FAR, False, fire)
    feet = [(CX + f[0], GROUND - 3.6 + f[1]) for f in pose["feet"]]
    leg(cv, (hip[0] - 4, hip[1]), feet[0], pose.get("knees", (-3, 3))[0], CLOTH_FAR)
    leg(cv, (hip[0] + 4, hip[1]), feet[1], pose.get("knees", (-3, 3))[1], CLOTH)
    # Trunk: a back like a hill, the apron over chest and belly
    cv.limb(((neck[0] - 3, neck[1] + 5), (bx - 1, by + 3), hip), (12.6, 11.6, 9.4), SKIN, 0.6, -0.04)
    cv.ball(neck[0] - 7, neck[1] + 3, 7.6, 5.6, SKIN, 0.3, 0.07)
    pts = [(neck[0] - 12, neck[1] + 7), (neck[0] - 9, neck[1] + 11), (neck[0] - 11, neck[1] + 15), (bx - 9, by + 7)]
    cv.limb(pts, (0.3, 1.1, 0.9, 0.3), fire, 0.35, 0.06)
    apron = cv.poly([(neck[0] - 1, neck[1] + 3), (neck[0] + 8, neck[1] + 4), (bx + 11.6, by + 4), (hip[0] + 11,
                                                                                                   hip[1] + 4),
                     (hip[0] + 8.4, hip[1] + 13), (hip[0] - 4, hip[1] + 13.6), (hip[0] - 5.6, hip[1] + 2),
                     (bx - 3, by + 2)])  # fmt: skip
    cv.put(apron, LEATHER, 0.68 + 0.022 * (cv.x - bx) - 0.014 * (cv.y - by), 0.6)
    if cv.fine:  # seams, and holes that sparks have burnt
        cv.blend(apron & (np.abs(cv.y - hip[1] - 10.5) < 0.35) & (cv.x % 2 < 1.2), LEATHER[4], 0.6)
        for dx, dy in ((3, -4), (6, 2), (1, 12), (6.4, 9)):
            cv.flat(cv.disc(bx + dx, by + dy, 0.7), INK)
    bar(cv, (neck[0] - 9, neck[1] + 1), (neck[0] + 2, neck[1] + 6), 1.5, 1.5, LEATHER[:3], 0.4)
    belt = cv.put(cv.box(hip[0] - 9.8, hip[1] - 4, 20.6, 4.2), LEATHER[:4], 0.5 - 0.1 * (cv.y - hip[1] + 4), 0.6)
    cv.blend(belt & (cv.y > hip[1] - 1), NIGHT, 0.3)
    cv.ball(hip[0] + 6, hip[1] - 2, 3.0, 2.8, BRASS, 0.5)
    bar(cv, (hip[0] - 5, hip[1] - 1), (hip[0] - 7, hip[1] + 9), 1.0, 1.0, IRON, 0.5)  # his tongs
    bar(cv, (hip[0] - 7, hip[1] - 1), (hip[0] - 4.6, hip[1] + 9), 1.0, 1.0, IRON, 0.5)
    hx, hy = at(pose["head"])
    cv.limb(((neck[0], neck[1] + 4), (hx - 1, hy + 2)), (6.6, 6.0), SKIN, 0.5)
    head(cv, hx, hy, look, pose.get("face", "open"), step, pose.get("tilt", 0))
    if angle is not None and not pose.get("behind"):
        maul(cv, held, angle, fire, reach=reach)
        if pose.get("held") == "back":
            cv.ball(back[0], back[1], 4.0, 3.7, FAR, 0.6)
    shoulder = (neck[0] + 1.6, neck[1] + 9.4)
    arm(cv, shoulder, front, pose.get("bend", -4), SKIN, True, fire)
    for k in range(3):  # a shoulder of iron plates
        w, top = 6.4 + k * 0.7, shoulder[1] - 7.2 + k * 3.4
        cv.put(cv.box(shoulder[0] - w, top, 2 * w, 3.7) & cv.disc(shoulder[0], shoulder[1] - 0.4, 7.9, 8.2), IRON,
               0.94 - 0.15 * (cv.y - top), 0.5)  # fmt: skip
    cv.ball(shoulder[0], shoulder[1] - 4.4, 1.5, 1.5, BRASS, 0.3)
    for k in range(pose.get("stars", 0)):
        a = step * math.pi / 2 + k * math.tau / 3
        flame(cv, hx + math.cos(a) * 13, hy - 12 + math.sin(a) * 3, 1.8, 5, step + k, fire, k)
    cv.rim(NIGHT, 0.62)
    cv.alpha[cv.y >= GROUND] = 0


def poses() -> dict:
    p: dict = {}
    stand = ((-9, 0), (8, 0))
    # Waiting: bent over the hammer that stands on its head before him
    p["guard"] = [
        dict(body=(-4, -25 + b), head=(8, -42 + b), back=(15, -33 + b), front=(18, -32 + b), feet=stand, maul=90,
             reach=24,
             face="shut", bend=6, bend_back=-4, step=s)
        for s, b in enumerate((0, 0.5, 1, 0.5))
    ]  # fmt: skip
    # Ready: it lies over his shoulder
    p["idle"] = [
        dict(body=(-3, -26 + b), head=(9, -42 + b), back=(-15, -24 + b), front=(14, -35 + b), feet=stand, maul=-158 - b,
             behind=True, bend=7, step=s)
        for s, b in enumerate((0, 0.6, 1.2, 0.6))
    ]  # fmt: skip
    p["lift"] = [  # high over his head
        dict(body=(-4, -28), head=(6, -46), back=(-5, -58 - s), front=(3, -60 - s), feet=((-11, 0), (8, 0)),
             maul=-112 - s * 5,
             behind=True, face="wild", bend=6, bend_back=-6, lean=0, step=s)
        for s in range(2)
    ]  # fmt: skip
    p["strike"] = [  # down on the floor
        dict(body=(2, -22), head=(15, -33), back=(20, -19), front=(24, -17), feet=((-12, 0), (12, 0)), maul=18,
             reach=27,
             face="wild", lean=9, bend=5, bend_back=5, step=0),
        dict(body=(1, -23), head=(14, -35), back=(19, -20), front=(23, -18), feet=((-12, 0), (12, 0)), maul=19,
             reach=27,
             face="open", lean=8, bend=5, bend_back=5, step=1),
    ]  # fmt: skip
    p["leap"] = [
        dict(body=(-2, -30), head=(9, -46), back=(-4, -58), front=(4, -60), feet=((-12, -5), (8, -9)), maul=-122,
             behind=True,
             face="wild", bend=6, bend_back=-6, lean=3, step=0),
        dict(body=(0, -28), head=(13, -41), back=(12, -50), front=(17, -48), feet=((-13, -7), (7, -4)), maul=-48,
             face="wild",
             bend=6, bend_back=-5, lean=6, step=1),
    ]  # fmt: skip
    p["stuck"] = [  # it is fast in the floor: he pulls
        dict(body=(-4 - 2 * b, -22 + b), head=(5 - 3 * b, -37 + b), back=(15 - b, -20), front=(19 - b, -18),
             feet=((-9, 0), (13, 0)), maul=32, reach=23, face="hurt" if b else "open", lean=3 - 2 * b, bend=6,
             bend_back=6,
             step=s, stars=0)
        for s, b in enumerate((0, 1, 0, 1))
    ]  # fmt: skip
    # Round and round: before him, towards us, behind him, away
    p["whirl"] = [
        dict(body=(0, -23), head=(9, -37), back=(13, -25), front=(17, -24), feet=((-11, 0), (11, 0)), maul=-4,
             face="wild",
             lean=5, bend=5, bend_back=5, step=0),
        dict(body=(0, -23), head=(5, -38), back=(6, -19), front=(2, -18), feet=((-9, 0), (9, 0)), maul=62, reach=13,
             face="wild", lean=2, bend=5, bend_back=5, step=1),
        dict(body=(-1, -23), head=(4, -38), back=(-14, -24), front=(-9, -23), feet=((-11, 0), (11, 0)), maul=184,
             face="wild",
             lean=0, bend=-5, bend_back=5, step=2),
        dict(body=(0, -23), head=(8, -38), back=(-4, -28), front=(7, -29), feet=((-9, 0), (9, 0)), maul=-62, reach=13,
             behind=True, face="wild", lean=3, bend=5, bend_back=5, step=3),
    ]  # fmt: skip
    p["toss"] = [  # it has just left his hand
        dict(body=(3, -24), head=(15, -38), back=(-12, -20), front=(26, -30), feet=((-14, 0), (11, 0)), face="wild",
             lean=8,
             bend=-3, bend_back=-4, step=0)
    ]  # fmt: skip
    p["empty"] = [  # he waits for it
        dict(body=(-2, -26 + b), head=(9, -42 + b), back=(-16, -22 + b), front=(19, -40 - b), feet=stand, bend=5,
             step=s)
        for s, b in enumerate((0, 0.6, 1.2, 0.6))
    ]  # fmt: skip
    p["scoop"] = [  # from low behind him to high before him: coals fly
        dict(body=(0, -21), head=(11, -35), back=(-10, -15), front=(-4, -14), feet=((-12, 0), (11, 0)), maul=164,
             face="open",
             behind=True, lean=5, bend=-5, step=0),
        dict(body=(-1, -27), head=(8, -44), back=(14, -44), front=(19, -43), feet=((-11, 0), (10, 0)), maul=-52,
             face="wild",
             lean=3, bend=5, bend_back=-5, step=1),
    ]  # fmt: skip
    p["hurt"] = [
        dict(body=(-8, -25), head=(-1, -43), back=(-22, -32), front=(14, -32), feet=((-15, 0), (4, -3)), maul=-22,
             face="hurt",
             lean=-3, bend=-5, bend_back=5, tilt=-1, step=1)
    ]  # fmt: skip
    p["roar"] = [
        dict(body=(-3, -26), head=(5 + s % 2, -45), back=(-21, -36 - s % 2), front=(20, -36 + s % 2),
             feet=((-12, 0), (10, 0)), maul=-62 - 4 * (s % 2), face="wild", lean=1, bend=6, bend_back=-6, step=s)
        for s in range(4)
    ]  # fmt: skip
    p["spent"] = [  # on one knee, leaning on the haft
        dict(body=(-4, -18 + b), head=(9, -31 + b * 1.4), back=(-13, -6), front=(19, -27 + b), feet=((-13, 0), (8, 0)),
             maul=90, reach=19, face="hurt", lean=5, bend=6, knees=(-6, 7), step=s)
        for s, b in enumerate((0, 1, 2, 1))
    ]  # fmt: skip
    p["defeat"] = [
        dict(body=(-4, -17 + b), head=(10, -28 + b), back=(-8, -5), front=(16, -6), feet=((-14, 0), (6, 0)),
             face="hurt",
             lean=6, bend=4, knees=(-7, 7), step=b)
        for b in (0, 1)
    ]  # fmt: skip
    p["bow"] = [  # the hammer lies before him
        dict(body=(-4, -20 + b * 0.5), head=(11, -33 + b), back=(4, -12), front=(13, -14), feet=((-12, 0), (7, 0)),
             face="shut" if b else "open", lean=6, bend=5, bend_back=-3, knees=(-6, 7), step=b)
        for b in (0, 1)
    ]  # fmt: skip
    return p


# --- what he sets loose -------------------------------------------------------------------
def flying(cv: Canvas, turn: int, fire) -> None:
    a = turn / 8 * math.tau
    maul(cv, (28 - math.cos(a) * 7, 28 - math.sin(a) * 7), math.degrees(a), fire, back=12, reach=22)
    cv.rim(NIGHT, 0.5)


def coal(cv: Canvas, step: int, fire) -> None:
    for k in range(3):
        a = -math.pi / 2 + (k - 1) * 0.5 + 0.2 * math.sin(step * 2 + k)
        cv.limb(((8, 9), (8 + math.cos(a) * 7, 9 + math.sin(a) * 7.5)), (3.2, 0.2), fire, 0.0, -0.05)
    cv.ball(8, 10, 4.6, 4.4, IRON[:4], 0.3)
    for k in range(3):
        a = step * math.pi / 8 + k * math.tau / 3
        cv.limb(((8, 10), (8 + math.cos(a) * 4, 10 + math.sin(a) * 4)), (1.5, 0.6), fire, 0.0, 0.2)


def blaze(cv: Canvas, step: int, fire) -> None:
    """Flames that stand in a row; the pictures of neighbours join."""
    for k, (x, half, high) in enumerate(((3, 6, 19), (11, 7, 30), (20, 6, 22), (28, 7, 27))):
        rise = high * (0.82 + 0.18 * math.sin(step * math.pi / 2 + k * 2.1))
        flame(cv, x, 37, half, rise, step + k, fire, k)
    foot = cv.y > 31 + np.sin(cv.x * 0.8 + step * 1.6)
    cv.put(foot, fire, 0.72 + 0.05 * (cv.y - 33))


def slab(cv: Canvas, heat: int, fire) -> None:
    """Like the floor in tools/gen_ember_hall.py; `heat` 0 to 3."""
    plate = cv.box(0, 0, 64, 9)
    cv.put(plate, IRON, 0.52)
    deep = (2.5, 5, 9, 9)[heat]  # the glow sinks in from the top
    cv.put(plate & (cv.y < deep), fire, (0.3, 0.45, 0.62, 0.86)[heat] + 0.16 * (1 - cv.y / deep))
    for x in (4, 28, 36, 60):
        cv.ball(x, 5, 1.2, 1.2, IRON if heat < 2 else fire, 0.4, 0.1)


def montage(path: str) -> None:
    rows = list(poses())
    out = Image.new("RGB", (8 * (W + 2) * 2, ((len(rows) + 1) // 2 + 1) * (H + 2) * 2), (104, 92, 108))
    for n, name in enumerate(rows):
        folder = os.path.join(HIGH, "entities/boss/fire_warden", name)
        for i in range(min(4, len(os.listdir(folder)))):
            img = Image.open(os.path.join(folder, f"{i}.png"))
            out.paste(img, ((n % 2 * 4 + i) * (W + 2) * 2, n // 2 * (H + 2) * 2), img)
    x, y = 0, ((len(rows) + 1) // 2) * (H + 2) * 2
    shown = ("fire_warden_rage/roar/0", "fire_warden_rage/whirl/0", "fire_warden_free/bow/0", "maul/1",
             "maul_rage/3", "coal/0",
             "coal_rage/1", "blaze/0", "blaze_rage/1", "slab/0", "slab/1", "slab/2", "slab/3")  # fmt: skip
    for name in shown:
        img = Image.open(os.path.join(HIGH, "entities/boss", name + ".png"))
        out.paste(img, (x, y), img)
        x += img.width + 8
    out.save(path)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="also write a montage of every frame")
    args = ap.parse_args()
    for look, parts in LOOKS.items():
        for root in (LOW, HIGH):
            shutil.rmtree(os.path.join(root, "entities", "boss", look), ignore_errors=True)
        for name, frames in poses().items():
            for i, pose in enumerate(frames):
                save(f"entities/boss/{look}/{name}/{i}.png", W, H, lambda cv, p=pose, k=parts: smith(cv, p, k))
    for tail, fire in (("", EMBER), ("_rage", BLUE)):
        for i in range(8):
            save(f"entities/boss/maul{tail}/{i}.png", 56, 56, lambda cv, k=i, c=fire: flying(cv, k, c))
        for i in range(4):
            save(f"entities/boss/coal{tail}/{i}.png", 16, 16, lambda cv, k=i, c=fire: coal(cv, k, c))
            save(f"entities/boss/blaze{tail}/{i}.png", 32, 36, lambda cv, k=i, c=fire: blaze(cv, k, c))
            save(f"entities/boss/slab{tail}/{i}.png", 64, 12, lambda cv, k=i, c=fire: slab(cv, k, c))
    if args.preview:
        montage(args.preview)
    print("the Ember Keeper is drawn")


if __name__ == "__main__":
    main()
