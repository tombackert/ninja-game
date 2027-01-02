"""Pixel art of the Lamplighter (scripts/guardians/lamp.py), drawn like the Gatekeeper.

A clockwork monk who keeps the lamp of the Beacon: a robe the colour of the night, a
basket of reed over his head with a light behind it, hands of brass, a key in his back,
and a ringed staff with his lantern on it. A doll as in tools/gen_boss_art.py: a pose
names where body, head, hands and feet are, and every frame is a line in `poses`.

Frames are 136x112, facing right, the feet on the bottom row and the hitbox's
middle in the middle, at two densities (tools/art_canvas.py).

    lamp_warden        the fight's first two phases
    lamp_warden_rage   the last: his light burns blue
    lamp_warden_free   after it: the seal is gone, the light is calm

    swing_lamp, swing_lamp_rage   his lantern on its chain, four flickers (28x36)
    moth, moth_rage         a moth of burning paper, four beats of its wings (38x30)
    mirror, mirror_rage     the round mirror, dull, turning, bright (28x28)
    shade                   a pillar whose shadow keeps the light off (28x60)
    dusk                    what lies over the hall while the lamp shines (320x160)

Usage:
    python tools/gen_lamp_art.py [--preview /path/to/montage.png]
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

from tools.art_canvas import HIGH, LOW, NIGHT, Canvas, mix, noise, rgb, save  # noqa: E402
from tools.gen_boss_art import bar, flame, joint  # noqa: E402

W, H = 136, 112
CX, GROUND = W / 2, H

ROBE = rgb("16142a", "26244a", "3c3c70", "5a5e98", "8a90c0")
ROBE_FAR = mix(ROBE, (14, 10, 26), 0.36)
LINING = rgb("6c2430", "a03c40", "d06450", "f0a070")
STOLE = rgb("6c3c1c", "b0742c", "e0ac48", "f8dc84", "fff6c8")  # the gold cloth over his shoulder
REED = rgb("523420", "8a5c30", "bc8a48", "e2ba70", "fae4a8")
BRASS = rgb("4a2c20", "8a5828", "c48c3c", "ecc468", "fff2b8")
WOOD = rgb("341c1c", "5c3228", "8a5438", "b88054")
SASH = rgb("8c7c8c", "c4b4b4", "f0e4d4", "fffaf0")
PAPER = rgb("b8a890", "e4d8c0", "fff8e6")
STONE = rgb("1e1830", "342a4a", "504468", "76688c", "a89cb4", "d8d0dc")
SEAL = (206, 36, 48)
INK = (18, 10, 24)
CHAR = rgb("2a1420", "4a2030", "74303c")
WARM = rgb("b04a1c", "f08c30", "ffc658", "ffeea0", "fffff0")
GHOST = rgb("1c4cac", "3c8cf0", "80ccff", "ccf2ff", "ffffff")
CALM = rgb("8c5424", "d09840", "f4cc70", "ffecb0", "fffdf0")

LOOKS = {
    "lamp_warden": dict(fire=WARM, seal=True, wild=1.0),
    "lamp_warden_rage": dict(fire=GHOST, seal=True, wild=1.35),
    "lamp_warden_free": dict(fire=CALM, seal=False, wild=0.8),
}


def lantern(cv: Canvas, x: float, y: float, fire, step: int, size: float = 1.0) -> None:
    """A lantern of brass and paper, hung by its ring at (x, y)."""
    s = size
    cv.blend(np.abs(np.hypot(cv.x - x, cv.y - y - 1.5 * s) - 2.0 * s) < 0.7, BRASS[3], 1.0)
    cv.put(np.abs(np.hypot(cv.x - x, cv.y - y - 1.6 * s) - 2.0 * s) < 0.75, BRASS, 0.75)
    cv.put(cv.poly([(x - 7 * s, y + 7.4 * s), (x, y + 2.8 * s), (x + 7 * s, y + 7.4 * s)]), BRASS, 0.62, 0.5)
    glass = cv.box(x - 5.2 * s, y + 7 * s, 10.4 * s, 12 * s)
    beat = 0.05 * math.sin(step * math.pi / 2)
    d = np.hypot((cv.x - x) / 1.1, cv.y - y - 13.5 * s) / (7 * s)
    cv.put(glass, fire, 1.02 + beat - 0.5 * d, 0.5)
    flame(cv, x, y + 18.4 * s, 2.6 * s, (8.6 + step % 2) * s, step, fire[2:], 0)
    for k in (-5.2, 0, 5.2):
        cv.flat(cv.box(x + k * s - 0.5, y + 7 * s, 1.0, 12 * s), BRASS[0])
    cv.flat(cv.box(x - 5.2 * s, y + 12.6 * s, 10.4 * s, 0.8), BRASS[0])
    cv.beam(x - 7.4 * s, y + 6.4 * s, 14.8 * s, 2.0 * s, BRASS, 0.12, 0.3)
    cv.beam(x - 6.6 * s, y + 18.6 * s, 13.2 * s, 2.4 * s, BRASS, 0.0, 0.3)
    cv.limb(((x, y + 21 * s), (x, y + 24.6 * s)), (1.1, 0.5), LINING, 0.3)


def staff(cv: Canvas, hand, angle: float, fire, step: int, hung: bool, back: float = 26, reach: float = 30) -> None:
    """His staff, held at `hand`; its ring lies `reach` px away at `angle` (0 right, -90 up)."""
    a = math.radians(angle)
    ux, uy = math.cos(a), math.sin(a)

    def at(along: float, across: float = 0.0):
        return hand[0] + ux * along - uy * across, hand[1] + uy * along + ux * across

    bar(cv, at(-back), at(reach), 1.5, 1.6, WOOD, 0.6, 0.1)
    bar(cv, at(-back - 2), at(-back + 2), 2.0, 2.0, BRASS, 0.5)
    bar(cv, at(reach - 3), at(reach), 2.1, 2.1, BRASS, 0.5)
    cx, cy = at(reach + 6)
    ring = np.abs(np.hypot(cv.x - cx, cv.y - cy) - 5.6) < 1.1
    cv.put(ring, BRASS, 0.72 - 0.05 * (cv.y - cy), 0.5)
    bar(cv, at(reach), at(reach + 13.5), 0.8, 0.5, BRASS, 0.0, 0.1)
    for k in (-1, 1):  # the rings that ring
        gx, gy = at(reach + 5, k * 6.4)
        cv.put(np.abs(np.hypot(cv.x - gx, cv.y - gy - 1.6) - 2.1) < 0.7, BRASS, 0.8)
    if hung:
        lx, ly = at(reach - 1)
        lantern(cv, lx + 1.5, ly + 3, fire, step, 0.86)


def sleeve(cv: Canvas, shoulder, hand, bend: float, ramp, fire, far: bool) -> None:
    """A wide sleeve that hangs from the arm, and a hand of brass."""
    elbow = joint(shoulder, hand, bend)
    wrist = (hand[0] + (elbow[0] - hand[0]) * 0.3, hand[1] + (elbow[1] - hand[1]) * 0.3)
    bar(cv, elbow, hand, 2.1, 1.9, BRASS, 0.5)
    drop = 12 if not far else 10
    low = (wrist[0] - 1.5, wrist[1] + drop)
    m = cv.limb((shoulder, elbow, wrist), (5.4, 5.6, 4.6), ramp, 0.6)
    hang = cv.poly([(elbow[0], elbow[1] - 3), wrist, (wrist[0] + 2.2, wrist[1] + 3), low, (elbow[0] - 1, elbow[1] + 6)])
    cv.put(hang & ~m, ramp, 0.56 - 0.03 * (cv.y - wrist[1]), 0.5)
    cv.limb(((wrist[0] + 1.6, wrist[1] + 3), low), (1.0, 1.0), LINING, 0.3)
    cv.ball(hand[0], hand[1], 3.5, 3.3, BRASS, 0.65)
    if cv.fine:
        for k in (-1.5, 0.0, 1.5):
            cv.blend(cv.box(hand[0] + k - 0.2, hand[1] - 0.4, 0.5, 2.8), NIGHT, 0.45)


def basket(cv: Canvas, x: float, y: float, look: dict, face: str, step: int, tilt: float) -> None:
    """A basket of reed over his head; what looks out between the reeds is light.
    `face`: open, shut, wild, hurt."""
    fire = look["fire"]
    bar(cv, (x - 1, y + 8), (x - 2, y + 15), 4.4, 5.4, BRASS, 0.5, -0.1)  # the neck
    u = (cv.x - x - tilt * (y - cv.y) * 0.06) / (8.4 + (cv.y - y) * 0.19)
    m = (
        (np.abs(u) < 1)
        & (cv.y > y - 10.5 - 2.6 * np.sqrt(np.clip(1 - u * u, 0, 1)))
        & (cv.y < y + 10 + 1.4 * (1 - u * u))
    )
    weave = (np.floor(cv.x * 0.5 + np.floor(cv.y * 0.5)) % 2) * 0.1
    cv.put(m, REED, 0.64 + 0.2 * u - 0.34 * u * u - 0.018 * (cv.y - y) + weave, 0.6)
    for dy in (-8.2, 8.2):  # two hoops
        hoop = m & (np.abs(cv.y - y - dy - 1.0 * (1 - u * u)) < 1.2)
        cv.put(hoop, REED[:3], 0.7 + 0.3 * u)
    slot = m & (np.abs(cv.y - y - 0.4 - 0.9 * (1 - u * u)) < 3.4) & (u > -0.5) & (u < 0.98)
    cv.put(slot, [INK], 0.5)
    bright = {"open": 0.4, "wild": 0.52, "shut": 0.2, "hurt": 0.34}[face]
    gleam = np.clip(1 - np.hypot((u - 0.36) * 1.3, (cv.y - y - 1) / 6), 0, 1)
    reeds = slot & (np.mod(cv.x - x - tilt * 0.2, 2.6) < 1.5)
    cv.put(reeds, fire, bright * (0.35 + 0.95 * gleam))
    if face in ("open", "wild"):  # two flames where eyes would be
        for ex in (x + 0.2, x + 5.6):
            tall = 2.0 if face == "open" else 3.0
            cv.flat(cv.disc(ex, y + 0.9, 1.9, tall + 0.6), fire[1])
            cv.flat(cv.disc(ex, y + 1.0, 1.1, tall - 0.5), fire[4])
    elif face == "hurt":
        for ex in (x + 0.4, x + 5.6):
            for k in (-1.4, 0.0, 1.4):
                cv.flat(cv.box(ex + k - 0.6, y + 0.4 - abs(k) * 0.8, 1.3, 1.2), fire[4])
    cv.ball(x - 0.4, y - 13.2, 2.1, 1.7, BRASS, 0.4)
    for side in (-1, 1):  # the cord
        sway = math.sin(step * math.pi / 2 + side) * 0.8
        cv.limb(((x + side * 9.2, y + 7), (x + side * 9.6 + sway, y + 14)), (0.8, 0.8), LINING[1:], 0.3)
        cv.ball(x + side * 9.6 + sway, y + 15, 1.5, 2.1, LINING[1:], 0.3)
    if look["seal"]:
        sway = tilt * 0.6
        strip = cv.poly([(x + 0.8, y - 12), (x + 5.6, y - 11.6), (x + 6.0 + sway, y - 3.0), (x + 1.2 + sway, y - 2.9)])
        cv.put(strip, PAPER, 0.92 - 0.05 * (cv.y - y + 11), 0.5)
        for dy, half in ((-10.4, 1.5), (-8.4, 0.9), (-6.4, 1.6)):
            cv.flat(cv.box(x + 3.4 - half, y + dy, 2 * half, 0.9), SEAL)
        cv.flat(cv.box(x + 3.0, y - 10.6, 0.8, 6.0), SEAL)


def key(cv: Canvas, x: float, y: float, turn: float) -> None:
    """The key in his back; `turn` is how it stands."""
    bar(cv, (x + 6, y), (x - 3, y), 1.4, 1.4, BRASS, 0.5)
    wide = abs(math.cos(turn)) * 6.2 + 1.2
    for s in (-1, 1):
        m = (((cv.x - x + 5) / 2.9) ** 2 + ((cv.y - y - s * wide * 0.55) / (wide * 0.62)) ** 2) < 1
        cv.put(m, BRASS, 0.66 - s * 0.16, 0.5)
        cv.flat((((cv.x - x + 5) / 1.1) ** 2 + ((cv.y - y - s * wide * 0.58) / (wide * 0.27)) ** 2) < 1, INK)


def monk(cv: Canvas, pose: dict, look: dict) -> None:
    """`body` the trunk's middle, `head`, `back` / `front` the hands, `feet`, `staff` its
    angle (held in front unless `held` is "back"), `hung` False without his lantern."""
    fire = look["fire"]

    def at(p):
        return CX + p[0], GROUND + p[1]

    step = pose.get("step", 0)
    bx, by = at(pose["body"])
    lean = pose.get("lean", 2)
    neck = (bx + lean, by - 13)
    back, front = at(pose["back"]), at(pose["front"])
    angle = pose.get("staff")
    held = back if pose.get("held") == "back" else front
    hold = dict(back=pose.get("below", 26), reach=pose.get("reach", 30))
    key(cv, neck[0] - 13, neck[1] + 11, pose.get("key", 0.0))
    if angle is not None and pose.get("behind"):
        staff(cv, held, angle, fire, step, pose.get("hung", True), **hold)
    sleeve(cv, (neck[0] - 6, neck[1] + 6), back, pose.get("bend_back", 4), ROBE_FAR, fire, True)
    for f in pose["feet"]:  # clogs of wood
        fx, fy = CX + f[0], GROUND + f[1]
        cv.beam(fx - 5, fy - 4.6, 12, 2.2, WOOD, 0.1, 0.4)
        for dx in (-3, 3.4):
            cv.flat(cv.box(fx + dx, fy - 2.6, 2.2, 2.6), WOOD[0])
        bar(cv, (fx, fy - 6), (fx + 1, fy - 12), 2.4, 2.6, SASH, 0.4)
    # The robe: narrow at the shoulders, a bell at the feet
    hem = GROUND - 5 + pose.get("lift", 0)
    f0, f1 = sorted(CX + f[0] for f in pose["feet"])
    f0, f1 = min(f0, CX + pose["body"][0] - 5), max(f1, CX + pose["body"][0] + 5)
    sway = pose.get("sway", 0) + math.sin(step * math.pi / 2) * 0.8
    shape = [(neck[0] - 7, neck[1] + 1), (neck[0] + 6, neck[1] + 1), (neck[0] + 9.6, neck[1] + 8), (bx + 9.6, by + 4),
             (f1 + 9 + sway * 0.4, hem - 3), (f1 + 6, hem), ((f0 + f1) / 2, hem + 2), (f0 - 8 + sway, hem),
             (f0 - 11 + sway, hem - 4), (bx - 10, by + 3), (neck[0] - 10.6, neck[1] + 8)]  # fmt: skip
    robe = cv.poly(shape)
    mid = bx + (cv.y - by) * (f0 + f1 - 2 * (bx - CX) - 2 * CX) * 0.01
    wide = np.clip(10 + (cv.y - by) * 0.24, 8, 24)
    v = (cv.x - mid) / wide
    cv.put(robe, ROBE, 0.6 + 0.12 * v - 0.26 * v * v - 0.004 * (cv.y - by), 0.6)
    for k, dx in enumerate((-9, -3, 4, 10)):  # folds
        top = by + 8 + (k % 2) * 5
        fold = robe & (np.abs(cv.x - (bx + dx * 0.55 + dx * 0.05 * (cv.y - top)) - sway * 0.2) < 0.9) & (cv.y > top)
        cv.blend(fold, ROBE[0], 0.6)
    cv.put(robe & (cv.y > hem - 3.2), LINING[:3], 0.5 + 0.3 * v)
    if cv.fine:
        cv.blend(robe & (np.abs(cv.y - hem + 5) < 0.4), STOLE[2], 0.8)
    # The gold cloth, from the left shoulder to the right hip
    cloth = robe & cv.poly([(neck[0] - 8, neck[1]), (neck[0] + 1, neck[1]), (bx + 11, by + 6), (bx + 9.5, by + 14),
                            (bx - 1, by + 10), (neck[0] - 12, neck[1] + 10)])  # fmt: skip
    cv.put(cloth, STOLE, 0.56 + 0.1 * v - 0.016 * (cv.y - by), 0.5)
    seam = np.mod((cv.x - neck[0]) * 0.72 - (cv.y - neck[1]) * 0.7, 5.2) < 0.7
    other = np.mod((cv.x - neck[0]) * 0.7 + (cv.y - neck[1]) * 0.72, 7.0) < 0.7
    cv.blend(cloth & (seam | other), STOLE[0], 0.55)
    belt = robe & (np.abs(cv.y - by - 9 - 0.1 * (cv.x - bx)) < 2.4)
    cv.put(belt & ~cloth, SASH, 0.6 + 0.2 * v, 0.4)
    hx, hy = at(pose["head"])
    basket(cv, hx, hy, look, pose.get("face", "open"), step, pose.get("tilt", 0))
    if angle is not None and not pose.get("behind"):
        staff(cv, held, angle, fire, step, pose.get("hung", True), **hold)
        if pose.get("held") == "back":
            cv.ball(back[0], back[1], 3.4, 3.2, BRASS, 0.6)
    sleeve(cv, (neck[0] + 3, neck[1] + 7), front, pose.get("bend", -4), ROBE, fire, False)
    for k in range(pose.get("glow", 0)):  # light in his open hand
        flame(cv, front[0] + 1, front[1] - 2, 4.4, 13, step + k, fire, k)
    cv.rim(NIGHT, 0.62)
    cv.alpha[cv.y >= GROUND] = 0


def poses() -> dict:
    p: dict = {}
    stand = ((-6, 0), (5, 0))
    breath = (0, 0.5, 1, 0.5)
    tick = math.pi / 4
    p["guard"] = [  # he waits for ships: head down, the staff upright
        dict(body=(-2, -31 + b), head=(2, -55 + b), back=(-4, -32 + b), front=(15, -36 + b), feet=stand, staff=-90,
             below=36, face="shut", bend=5, step=s)
        for s, b in enumerate(breath)
    ]  # fmt: skip
    p["idle"] = [
        dict(body=(-1, -32 + b), head=(3, -57 + b), back=(-11, -28 + b), front=(16, -37 + b), feet=stand, staff=-84,
             below=35, bend=5, step=s, key=s * tick)
        for s, b in enumerate(breath)
    ]  # fmt: skip
    p["walk"] = [
        dict(body=(0, -32 + (s % 2)), head=(6, -56 + (s % 2)), back=(-12, -27), front=(16, -38 + s % 2),
             feet=f, staff=-78, below=34, lean=4, bend=5, step=s, key=s * tick * 2, sway=-2)
        for s, f in enumerate((((-11, 0), (9, 0)), ((-4, 0), (4, -3)), ((9, 0), (-10, 0)), ((4, -3), (-4, 0))))
    ]  # fmt: skip
    p["leap"] = [
        dict(body=(-1, -34), head=(4, -59), back=(-15, -42), front=(15, -46), feet=((-8, -7), (4, -10)), staff=-112,
             below=26, lift=-5, sway=-4, face="wild", step=1)
    ]  # fmt: skip
    p["crank"] = [  # both hands on the lamp's chain
        dict(body=(-1, -33 + d), head=(1, -58 + d), back=(-3, -74 + d * 3), front=(6, -66 - d * 3), feet=((-8,
                                                                                                           0), (7, 0)),
             face="wild", lean=0, bend=-6, bend_back=6, step=s, key=s * tick * 2)
        for s, d in enumerate((0, 1.5, 3, 1.5))
    ]  # fmt: skip
    p["heft"] = [  # the staff far back, low
        dict(body=(-5, -29), head=(-1, -52), back=(-14, -24), front=(-8, -25), feet=((-12, 0), (8, 0)), staff=166 + s,
             behind=True, below=16, reach=30, lean=0, bend=-5, face="wild", step=s)
        for s in range(2)
    ]  # fmt: skip
    p["reap"] = [  # it has swept over the floor
        dict(body=(4, -27), head=(11, -49), back=(13, -19), front=(21, -16), feet=((-14, 0), (11, 0)), staff=8,
             below=18, reach=32, lean=7, bend=5, face="wild", step=0, sway=-3),
        dict(body=(3, -28), head=(9, -51), back=(12, -22), front=(20, -19), feet=((-14, 0), (11, 0)), staff=6,
             below=18, reach=32, lean=6, bend=5, step=1),
    ]  # fmt: skip
    p["pound"] = [
        dict(body=(-1, -33), head=(3, -58), back=(8, -46), front=(15, -50), feet=stand, staff=-90, below=38,
             face="wild",
             bend=5, step=0),
        dict(body=(0, -28), head=(5, -51), back=(8, -30), front=(15, -34), feet=((-9, 0), (8, 0)), staff=-90, below=34,
             face="wild", bend=5, step=1),
    ]  # fmt: skip
    p["toss"] = [  # the lantern has just left his hand
        dict(body=(3, -31), head=(9, -55), back=(-13, -30), front=(20, -55), feet=((-12, 0), (9, 0)), staff=-112,
             held="back", hung=False, behind=True, below=24, lean=5, bend=-3, face="wild", step=0)
    ]  # fmt: skip
    p["empty"] = [  # he waits for it, a hand out
        dict(body=(-1, -32 + b), head=(4, -57 + b), back=(-13, -32 + b), front=(18, -46 - b), feet=stand, staff=-98,
             held="back", hung=False, behind=True, below=31, bend=5, step=s, key=s * tick)
        for s, b in enumerate(breath)
    ]  # fmt: skip
    p["open"] = [  # he opens his lantern: what lives in it flies out
        dict(body=(-2, -32 + b), head=(-1, -57 + b), back=(-12, -44), front=(15, -43 - b), feet=stand, staff=-96,
             held="back", hung=False, behind=True, below=42, glow=2, face="wild", lean=0, bend=5, step=s)
        for s, b in enumerate(breath)
    ]  # fmt: skip
    p["hurt"] = [
        dict(body=(-7, -31), head=(-9, -54), back=(-21, -40), front=(13, -42), feet=((-13, 0), (3, -3)), staff=-58,
             below=20, face="hurt", lean=-3, bend=-5, bend_back=5, tilt=-3, step=1)
    ]  # fmt: skip
    p["roar"] = [
        dict(body=(-1, -33), head=(1 + s % 2, -58), back=(-20, -46 - s % 2), front=(19, -48 + s % 2),
             feet=((-9, 0), (8, 0)), staff=-74, below=28, face="wild", lean=0, bend=5, bend_back=-5, step=s,
             key=s * tick * 2)
        for s in range(4)
    ]  # fmt: skip
    p["spent"] = [  # his spring has run down: he hangs in himself
        dict(body=(-1, -27 + b), head=(10, -44 + b * 1.6), back=(3, -12 + b), front=(17, -17 + b), feet=((-8,
                                                                                                          0), (6, 0)),
             face="hurt", lean=7, bend=2, bend_back=2, tilt=3, step=s)
        for s, b in enumerate((0, 0.6, 1.2, 0.6))
    ]  # fmt: skip
    p["defeat"] = [
        dict(body=(-3, -21 + b), head=(8, -37 + b), back=(-4, -7), front=(16, -8), feet=((-12, 0), (6, 0)), face="hurt",
             lean=7, bend=3, tilt=3, step=b)
        for b in (0, 1)
    ]  # fmt: skip
    p["bow"] = [  # the staff lies before him; he folds his hands
        dict(body=(-3, -24 + b * 0.5), head=(5, -45 + b), back=(8, -27), front=(12, -28), feet=((-10, 0), (6, 0)),
             face="shut" if b else "open", lean=5, bend=4, bend_back=-3, step=b, key=b * tick)
        for b in (0, 1)
    ]  # fmt: skip
    return p


# --- what he sets loose, and what stands in his hall ---------------------------------------
def moth(cv: Canvas, step: int, fire) -> None:
    """A great moth of charred paper, seen from the front: dark wings, and fire all along their edges."""
    spread, lift = ((15.0, -5.0), (16.0, 0.0), (13.0, 5.5), (16.0, 1.0))[step]
    for side in (-1, 1):

        def wing(k, cx=19, cy=15, side=side):
            out, up = spread * k, lift * k
            top = [(cx + side * 1.5, cy - 2), (cx + side * out * 0.55, cy - 6 * k + up * 0.5)]
            top += [(cx + side * out, cy - 7 * k + up), (cx + side * out * 0.86, cy + 1.5 * k + up * 0.8)]
            low = [(cx + side * out * 0.7, cy + 8.5 * k + up * 0.4), (cx + side * out * 0.3, cy + 7 * k)]
            return cv.poly([*top, *low, (cx + side * 1.5, cy + 3)])

        cv.flat(wing(1.12), INK)
        cv.put(wing(1.0), fire, 0.66, 0.3)
        cv.put(wing(0.74), CHAR, 0.5 - 0.03 * (cv.y - 15), 0.4)
        eye = (19 + side * spread * 0.56, 14 + lift * 0.45)
        cv.ball(*eye, 2.5, 2.3, fire, 0.35)
        cv.flat(cv.disc(*eye, 0.9, 0.9), INK)
        cv.limb(((19 + side, 10), (19 + side * 3.5, 6), (19 + side * 6, 5)), (0.7, 0.6, 0.5), fire, 0.1, 0.2)
    cv.flat(cv.disc(19, 15.5, 2.9, 6.6), INK)
    cv.limb(((19, 11), (19, 15), (19, 20)), (1.6, 1.9, 1.0), fire, 0.5, 0.2)


def mirror(cv: Canvas, step: int, fire) -> None:
    wide = (11, 7.5, 11)[step]
    cv.put(cv.disc(14, 14, wide + 1.6, 12.6), BRASS, 0.74 - 0.03 * (cv.y - 14), 0.5)
    face = cv.disc(14, 14, wide - 0.6, 10.4)
    steel = rgb("3a4468", "6c7c9c", "a4b8c8", "dcecf0", "ffffff")
    cv.put(face, fire if step == 2 else steel, 0.56 - 0.02 * (cv.y - 14) + 0.016 * (cv.x - 14) + 0.34 * (step == 2))
    cv.blend(face & (np.abs(cv.x - cv.y * 0.6 - 4) < 1.6), (255, 255, 255), 0.6)
    for k in range(8):
        a = k * math.tau / 8
        cv.ball(14 + math.cos(a) * (wide + 0.6), 14 + math.sin(a) * 11.6, 1.0, 1.0, BRASS[2:], 0.3)


def shade(cv: Canvas) -> None:
    """A pillar of the builders' stone, 44 px over the floor; the rest stands in the ground."""
    m = cv.box(6, 15, 16, 45)
    u = (cv.x - 14) / 8
    cv.put(m, STONE, 0.58 + 0.2 * u - 0.24 * u * u - 0.003 * (cv.y - 20), 0.5)
    cv.blend(m & (np.abs(u) > 0.9), NIGHT, 0.35)
    cv.put(cv.poly([(4, 21), (6.5, 16), (21.5, 16), (24, 21)]), STONE, 0.72 + 0.1 * u, 0.5)
    cv.beam(3.4, 16, 21.2, 4.4, STONE, 0.2, 0.5)
    for y in (27, 47):
        cv.beam(5, y, 18, 2.6, BRASS, 0.05, 0.5)
    groove = m & (cv.y > 31) & (cv.y < 45)
    cv.blend(groove & (np.abs(u) < 0.5), NIGHT, 0.34)
    eye = np.abs(np.hypot(cv.x - 14, (cv.y - 38) * 1.0) - 3.2) < 0.9  # a shut eye: here the lamp does not see
    cv.put(eye & (cv.y > 38), BRASS, 0.7)
    for dx in (-3, 0, 3):
        cv.flat(cv.box(14 + dx - 0.4, 41.4 - abs(dx) * 0.4, 0.9, 2.2), BRASS[3])
    speck = noise(cv.x * (2 if cv.fine else 1), cv.y * (2 if cv.fine else 1), 9) > 0.95
    cv.blend(m & speck, STONE[5], 0.3)
    cv.rim(NIGHT, 0.5)


def dusk(cv: Canvas) -> None:
    """Darkness for the whole hall, less around the lamp."""
    d = np.hypot((cv.x - 160) / 1.25, cv.y - 34) / 150
    cv.rgb[:] = (14, 8, 34)
    cv.alpha[:] = np.clip(112 + 70 * d, 0, 158).astype(np.uint8)


def montage(path: str) -> None:
    rows = list(poses())
    out = Image.new("RGB", (8 * (W + 2) * 2, ((len(rows) + 1) // 2 + 1) * (H + 2) * 2), (104, 92, 108))
    for n, name in enumerate(rows):
        folder = os.path.join(HIGH, "entities/boss/lamp_warden", name)
        for i in range(min(4, len(os.listdir(folder)))):
            img = Image.open(os.path.join(folder, f"{i}.png"))
            out.paste(img, ((n % 2 * 4 + i) * (W + 2) * 2, n // 2 * (H + 2) * 2), img)
    x, y = 0, ((len(rows) + 1) // 2) * (H + 2) * 2
    shown = ("lamp_warden_rage/roar/0", "lamp_warden_free/bow/0", "swing_lamp/0", "swing_lamp_rage/1",
             "moth/0", "moth/1",
             "moth/2", "moth_rage/0", "mirror/0", "mirror/1", "mirror/2", "mirror_rage/2", "shade/0")  # fmt: skip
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
                save(f"entities/boss/{look}/{name}/{i}.png", W, H, lambda cv, p=pose, k=parts: monk(cv, p, k))
    for tail, fire in (("", WARM), ("_rage", GHOST)):
        for i in range(4):
            save(
                f"entities/boss/swing_lamp{tail}/{i}.png", 28, 36, lambda cv, k=i, c=fire: lantern(cv, 14, 1, c, k, 1.3)
            )
            save(f"entities/boss/moth{tail}/{i}.png", 38, 30, lambda cv, k=i, c=fire: moth(cv, k, c))
        for i in range(3):
            save(f"entities/boss/mirror{tail}/{i}.png", 28, 28, lambda cv, k=i, c=fire: mirror(cv, k, c))
    save("entities/boss/shade/0.png", 28, 60, shade)
    save("entities/boss/dusk/0.png", 320, 160, dusk)
    if args.preview:
        montage(args.preview)
    print("the Lamplighter is drawn")


if __name__ == "__main__":
    main()
