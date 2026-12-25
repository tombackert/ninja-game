"""Pixel art of the bosses and their attacks (scripts/boss.py).

The Gatekeeper is an oni with an iron club who once kept a shrine's gate. The
Red Clan bound him with the paper seal on his brow. He is a doll: a pose names
where the head, hands and feet are and how the club lies, and this file puts
mane, horns, armor, beads and cloth on it, so every frame is a line in `poses`:

    guard    before the fight: planted behind his club, eyes shut
    idle     breathing, club on the shoulder        roar    arms wide, jaws open
    crouch   gathers for the leap                   rise, fall  in the air
    slam     the club in the floor                  aim, throw  a handful of stars
    call     the club held up, for the ghost fire   wind_up  paws the ground
    charge   storms ahead                           turn    brakes at the wall
    dazed    slumped, head swaying                  hurt    thrown back
    defeat   on his knees, the seal torn off        bow     thanks the one who freed him

Frames are 104x80, facing right, the feet on the bottom row and the hitbox's
middle in the middle, each drawn at two densities (tools/art_canvas.py).
`gatekeeper_rage` is the last phase: skin like embers, the mane in ghost fire.
Also drawn here: the shockwave, the mark on the floor where he will land, the
ghost fire, the stars over a dazed head, and the log a ninja leaves behind.

Usage:
    python tools/gen_boss_art.py [--preview /path/to/montage.png]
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

from tools.art_canvas import HIGH, LOW, NIGHT, Canvas, noise, rgb, save  # noqa: E402

W, H = 104, 80
CX, GROUND = W / 2, H  # the feet's middle; the floor

SKIN = rgb("5a1230", "921f3a", "c8343e", "ea5e4c", "ff9a74")
SKIN_FAR = rgb("3c0c28", "621632", "8c2138", "a83040", "c4443f")
EMBER = rgb("7a1026", "b8242c", "ee4a32", "ff8242", "ffd47c")
EMBER_FAR = rgb("4c0c22", "7e1828", "b0302e", "d04c34", "f07840")
MANE = rgb("7884aa", "aab4cc", "d8dee8", "f4f6f8", "ffffff")
GHOST = rgb("2446a8", "2e84dc", "56c4f6", "a6f0ff", "ffffff")
IVORY = rgb("7c5a50", "b0906c", "dec898", "f6e8c0", "fffbe8")
IRON = rgb("20203a", "36385a", "545a80", "7c86a8", "bcc6d8")
PLATE = rgb("1c1a34", "2c2a50", "40427a", "5e66a0", "8c98c8")
LACE = rgb("8a2030", "c03038", "ec5a48", "ff8e70", "ffc0a0")
GOLD = rgb("7a4a24", "b87a2c", "eeb440", "ffdc74", "fff4c0")
TIGER = rgb("8a4a20", "bc7426", "eca238", "ffc85c", "ffe49a")
ROPE = rgb("7a6048", "a88c60", "d2b87e", "ecd8a4", "fff2cc")
WRAP = rgb("4a4468", "716c90", "a09cb8", "cac8d8", "ececf4")
BEAD = rgb("30142c", "54203c", "82304a", "b4505c", "f0a090")
PAPER = rgb("b8b0b8", "dcd6d4", "f6f2ea", "ffffff", "ffffff")
MOUTH = rgb("2c0818", "4c0f24", "7a1c30")
EYE, EYE_RAGE = (255, 226, 92), (190, 250, 255)
INK = (24, 14, 34)


# --- parts ---------------------------------------------------------------------
def joint(a, c, bend: float):
    """The elbow or knee between `a` and `c`, off the straight line by `bend` px."""
    mx, my = (a[0] + c[0]) / 2, (a[1] + c[1]) / 2
    dx, dy = c[0] - a[0], c[1] - a[1]
    n = math.hypot(dx, dy) or 1
    return mx - dy / n * bend, my + dx / n * bend


def bar(cv: Canvas, a, b, r0: float, r1: float, ramp, contact: float = 0.6, bias: float = 0.0) -> np.ndarray:
    """A straight piece with flat ends, lit across; returns its mask."""
    vx, vy = b[0] - a[0], b[1] - a[1]
    n = math.hypot(vx, vy)
    ux, uy = vx / n, vy / n
    along = (cv.x - a[0]) * ux + (cv.y - a[1]) * uy
    across = -(cv.x - a[0]) * uy + (cv.y - a[1]) * ux
    r = r0 + (r1 - r0) * np.clip(along / n, 0, 1)
    light = -uy * 0.42 + ux * -0.91  # how the light meets the side that `across` points to
    return cv.put(
        (along >= 0) & (along < n) & (np.abs(across) <= r), ramp, 0.5 + 0.42 * across / r * light + bias, contact
    )


def club(cv: Canvas, hand, angle: float, length: float = 31) -> None:
    """The kanabo, held at `hand`, pointing `angle` degrees (0 right, -90 up)."""
    a = math.radians(angle)
    ux, uy = math.cos(a), math.sin(a)

    def at(along: float, across: float = 0.0):
        return hand[0] + ux * along - uy * across, hand[1] + uy * along + ux * across

    bar(cv, at(-7), at(9), 1.3, 1.3, LACE, 0.6)
    if cv.fine:
        for k in range(-6, 9, 2):  # the wrapping
            bar(cv, at(k), at(k + 0.7), 1.3, 1.3, LACE, 0.0, -0.3)
    bar(cv, at(-8.4), at(-6.6), 1.9, 1.9, GOLD)
    bar(cv, at(10), at(length), 2.6, 5.2, IRON, 0.7)
    bar(cv, at(length - 0.4), at(length + 1.4), 4.8, 3.2, IRON, 0.0, 0.1)
    bar(cv, at(8), at(10.4), 3.1, 3.3, GOLD, 0.5)
    for row, k in enumerate(np.arange(13, length, 3.6)):
        r = 2.6 + 2.6 * (k - 10) / (length - 10)
        for s in (-0.5, 0.5) if row % 2 else (-0.92, 0.0, 0.92):
            x, y = at(k, r * s)
            cv.ball(x, y, 0.95, 0.95, rgb("5a6284", "9aa4be", "dfe6ee"), 0.6)


def strand(cv: Canvas, points, r: float, ramp, bias: float = 0.0) -> None:
    cv.limb(points, [r, r * 0.72, 0.12][: len(points)], ramp, 0.4, bias)


def seal(cv: Canvas, x: float, y: float, sway: float) -> None:
    """The Red Clan's paper on his brow, with its marks in black ink."""
    m = cv.poly([(x - 1.9, y), (x + 1.9, y), (x + 1.9 + sway, y + 8.2), (x - 1.9 + sway, y + 8.2)])
    cv.put(m, PAPER, 0.75 - 0.05 * (cv.y - y), 0.75)
    cv.flat(cv.box(x - 1.1, y + 1, 2.2, 0.8), INK)
    cv.flat(cv.box(x - 0.45 + sway * 0.4, y + 1, 0.95, 5.6), INK)
    if cv.fine:
        cv.flat(cv.box(x - 1 + sway * 0.4, y + 3.5, 2, 0.5), INK)
        cv.flat(cv.box(x - 1 + sway * 0.7, y + 5.5, 2, 0.5), INK)


def head(cv: Canvas, x: float, y: float, skin, mane, eye, look: str, tilt: float, sealed: bool) -> None:
    """His head with its middle at (x, y). `look`: open, shut, roar, dazed, pain, calm."""
    t = tilt
    # The mane, blown back in locks
    locks = [
        ((x + 3, y - 6), (x - 3, y - 11), (x - 10, y - 14 + t), 3.0, 0.12),
        ((x - 1, y - 5), (x - 9, y - 9), (x - 16, y - 9 + t), 3.4, 0.05),
        ((x - 3, y - 2), (x - 11, y - 3), (x - 19, y - 2 + t), 3.6, 0.0),
        ((x - 3, y + 1), (x - 11, y + 3), (x - 18, y + 6 + t), 3.4, -0.05),
        ((x - 3, y + 4), (x - 9, y + 8), (x - 14, y + 13 + t), 3.2, -0.1),
        ((x, y + 5), (x - 4, y + 10), (x - 7, y + 15 + t), 2.6, -0.14),
    ]
    for a, b, c, r, bias in reversed(locks):
        strand(cv, (a, b, c), r, mane, bias)
    # Skull, cheeks and jaw
    cv.ball(x + 0.4, y - 1.2, 7.4, 6.8, skin, 0.7)
    cv.ball(x + 1.6, y + 3.2, 6.6, 4.4, skin, 0.0, -0.04)
    cv.ball(x - 4.6, y + 0.6, 1.7, 2.2, skin, 0.5, 0.05)  # ear, with a ring
    cv.ball(x - 4.8, y + 3.2, 1.0, 1.0, GOLD, 0.5, 0.2)
    # Horns, ringed at the root
    for pts in (
        ((x - 2.6, y - 6), (x - 4.6, y - 11), (x - 2.6, y - 16.5)),
        ((x + 5.4, y - 6), (x + 8.6, y - 10.5), (x + 8.0, y - 16)),
    ):
        cv.limb(pts, (2.2, 1.5, 0.2), IVORY, 0.7, 0.06)
        cv.limb((pts[0], (pts[0][0] - 0.2, pts[0][1] - 0.6)), (2.2, 2.0), GOLD, 0.3)
    # Brows
    down = 0.0 if look in ("shut", "calm") else 1.4
    for a, b in (((x - 3.4, y - 3.4 - down), (x + 1.6, y - 2.2)), ((x + 8.2, y - 3.2 - down), (x + 4.4, y - 2.2))):
        cv.limb((a, b), (0.9, 1.3), mane, 0.6, 0.05)
    # Eyes
    for ex in (x - 0.1, x + 5.7):
        if look in ("open", "roar"):
            cv.flat(cv.box(ex - 1.5, y - 1.5, 3, 2.2), INK)
            cv.flat(cv.box(ex - 1, y - 1, 2, 1.2), eye)
            if cv.fine:
                cv.flat(cv.box(ex + 0.2, y - 1, 0.5, 1.2), INK)
        elif look in ("shut", "calm"):
            cv.flat(cv.box(ex - 1.5, y - 0.4, 3, 0.8), INK)
        else:
            for k in np.arange(-1.5, 1.6, 0.5):
                cv.flat(cv.box(ex + k - 0.3, y - 0.6 + k * 0.8, 0.8, 0.8), INK)
                cv.flat(cv.box(ex + k - 0.3, y - 0.6 - k * 0.8, 0.8, 0.8), INK)
    cv.ball(x + 3.3, y + 1.4, 1.9, 1.4, skin, 0.5, 0.16)
    # Mouth, teeth and tusks
    if look in ("roar", "pain"):
        deep = 3.0 if look == "roar" else 1.9
        my = y + 3.2 + deep
        cv.put(cv.disc(x + 2.6, my, 4.8, deep), MOUTH, 0.2 + 0.2 * (cv.y - my + deep), 0.8)
        for k in range(5):
            tx = x - 0.6 + k * 1.7
            cv.flat(cv.box(tx - 0.5, my - deep + 0.2, 1, 1), IVORY[4])
        for tx in (x - 1.1, x + 6.3):
            cv.limb(((tx, my + deep * 0.6), (tx - 0.1, my - deep * 0.7)), (0.9, 0.2), IVORY, 0.4, 0.3)
    else:
        up = 0.6 if look == "calm" else 0.0
        cv.flat(
            (np.abs(cv.y - (y + 5 - up * np.abs(cv.x - x - 2.6) * 0.3)) < 0.5) & (np.abs(cv.x - x - 2.6) < 4.4), INK
        )
        for tx in (x - 1.0, x + 6.2):
            cv.limb(((tx, y + 5), (tx - 0.1, y + 2.2)), (0.95, 0.25), IVORY, 0.4, 0.3)
    for dx, lean in ((-0.6, -1.6), (1.6, -0.6), (3.8, 0.4)):  # beard
        strand(cv, ((x + dx, y + 7), (x + dx + lean * 0.4, y + 9), (x + dx + lean, y + 11.4)), 1.3, mane, -0.05)
    if sealed:
        seal(cv, x + 2.9, y - 8.6, -0.5 - t * 0.35)


def plates(cv: Canvas, x: float, y: float, s: float = 1.0) -> None:
    """A samurai's shoulder guard: three laced rows of lacquered scales."""
    for row in range(3):
        w = (4.6 + row * 0.7) * s
        top = y - 4.6 * s + row * 3 * s
        m = cv.put(cv.box(x - w, top, 2 * w, 3.1 * s), PLATE, 0.82 - (cv.y - top) * 0.2 / s, 0.6)
        cv.put(m & (cv.y >= top + 2.2 * s), LACE, 0.62 - 0.2 * ((cv.x * 1.0) % 2 < 1))
    cv.put(cv.box(x - 4.8 * s, y - 5.4 * s, 9.6 * s, 1.2 * s), GOLD, 0.7, 0.4)


def arm(cv: Canvas, shoulder, hand, bend: float, skin) -> None:
    elbow = joint(shoulder, hand, bend)
    cv.limb((shoulder, elbow, hand), (3.9, 3.2, 2.7), skin, 0.6)
    wrist = (elbow[0] + (hand[0] - elbow[0]) * 0.72, elbow[1] + (hand[1] - elbow[1]) * 0.72)
    mid = (elbow[0] + (hand[0] - elbow[0]) * 0.22, elbow[1] + (hand[1] - elbow[1]) * 0.22)
    if math.dist(mid, wrist) > 0.5:
        bar(cv, mid, wrist, 3.5, 3.2, PLATE, 0.5)
        bar(cv, mid, (mid[0] + (wrist[0] - mid[0]) * 0.2, mid[1] + (wrist[1] - mid[1]) * 0.2), 3.7, 3.7, GOLD, 0.2)


def fist(cv: Canvas, hand, skin) -> None:
    cv.ball(hand[0], hand[1], 3.8, 3.6, skin, 0.65, 0.04)
    if cv.fine:
        for k in (-1.6, 0.0, 1.6):
            cv.blend(cv.box(hand[0] + k - 0.2, hand[1] - 0.4, 0.5, 2.8), NIGHT, 0.4)


def leg(cv: Canvas, thigh, foot, bend: float, skin) -> None:
    knee = joint(thigh, foot, bend)
    cv.limb((thigh, knee, foot), (4.8, 3.9, 3.0), skin, 0.6)
    top = (knee[0] + (foot[0] - knee[0]) * 0.3, knee[1] + (foot[1] - knee[1]) * 0.3)
    if math.dist(top, foot) > 0.6:
        shin = bar(cv, top, foot, 3.6, 3.2, WRAP, 0.5)
        cv.blend(shin & ((cv.x * 0.5 + cv.y) % 2.4 < 0.7), NIGHT, 0.3)
    m = cv.ball(foot[0] + 1.4, foot[1] + 0.6, 5.8, 2.6, skin, 0.6)
    cv.put(m & (cv.y > foot[1] + 2.4), skin, 0.1)
    for k in (3.4, 5.2, 6.6):
        cv.flat(cv.box(foot[0] + k, foot[1] + 0.8, 0.9, 1), IVORY[3])


def oni(cv: Canvas, pose: dict, rage: bool = False) -> None:
    """One frame. A pose gives (px from the feet's middle, up is negative):
    `body` the trunk's middle, `head`, `back` / `front` the hands, `feet` the two
    feet, `club` its angle and hand ("back" or "front"), `look`, `behind` True
    for a club behind the body, `sealed` False once the seal is gone."""
    skin, far = (EMBER, EMBER_FAR) if rage else (SKIN, SKIN_FAR)
    mane, eye = (GHOST, EYE_RAGE) if rage else (MANE, EYE)

    def at(p):
        return CX + p[0] + 0.5, GROUND + p[1] - 0.5

    bx, by = at(pose["body"])
    lean = pose.get("lean", 0)
    neck = (bx + lean, by - 9)
    back_hand, front_hand = at(pose["back"]), at(pose["front"])
    hip = by + 8
    angle, holder = pose.get("club", (None, None))
    held = back_hand if holder == "back" else front_hand
    if angle is not None and pose.get("behind"):
        club(cv, held, angle)
    arm(cv, (neck[0] - 9, neck[1] + 4), back_hand, pose.get("bend_back", 3), far)
    plates(cv, neck[0] - 10, neck[1] + 2.4, 0.7)
    if holder != "back" or pose.get("behind"):
        fist(cv, back_hand, far)
    for i, fx in enumerate(pose["feet"]):
        foot = (CX + fx[0] + 0.5, GROUND - 3.4 + fx[1])
        leg(cv, (bx + (-5 if i == 0 else 5), hip), foot, -2 if i else 2, skin if i else far)
    # Trunk: back, chest, belly
    cv.limb(((neck[0] - 1, neck[1] + 4), (bx, by + 5)), (11.2, 9.6), skin, 0.6, -0.04)
    cv.ball(neck[0] - 4.6, neck[1] + 5.4, 5.8, 4.4, skin, 0.35, 0.05)
    cv.ball(neck[0] + 5.6, neck[1] + 5.6, 5.4, 4.4, skin, 0.35, 0.08)
    cv.ball(bx + 1.4, by + 4.6, 7.2, 5.0, skin, 0.2, 0.05)
    if cv.fine:
        cv.blend(cv.box(bx + 1.6, by + 6.4, 1, 1), NIGHT, 0.6)
    # Prayer beads
    for k in np.linspace(-1, 1, 9 if cv.fine else 7):
        cv.ball(neck[0] + 0.6 + k * 8.6, neck[1] + 1.4 + 7.6 * (1 - k * k), 1.45, 1.45, BEAD, 0.55, 0.1)
    cv.ball(neck[0] + 0.6, neck[1] + 10.8, 1.9, 1.9, GOLD, 0.55)
    # Tiger skin and rope
    hem = [(bx - 10.5, hip - 1), (bx + 10.5, hip - 1), (bx + 12.5, hip + 5), (bx + 8, hip + 4.6), (bx + 5, hip + 8.4)]
    hem += [(bx + 1.6, hip + 5), (bx - 2.6, hip + 8), (bx - 6, hip + 5), (bx - 9, hip + 7.4), (bx - 12, hip + 4)]
    skirt = cv.put(cv.poly(hem), TIGER, 0.86 - (cv.y - hip) * 0.075 + 0.1 * np.sin(cv.x * 0.8), 0.7)
    for k in range(-3, 4):
        sx = bx + k * 3.4 + 0.6
        cv.blend(skirt & (np.abs(cv.x - sx - 1.2 * np.sin(cv.y * 0.9 + k)) < 0.75 - 0.08 * (cv.y - hip)), INK, 0.85)
    belt = cv.put(cv.box(bx - 10.8, hip - 3.4, 21.6, 3.4), ROPE, 0.9 - 0.6 * (((cv.x + cv.y * 0.9) % 3) / 3), 0.7)
    cv.blend(belt & ((cv.x + cv.y * 0.9) % 3 < 0.6), NIGHT, 0.35)
    for k in (-6.5, 6.0):
        for i, dx in enumerate((0, 1.1, 0)):  # folded paper
            cv.put(cv.box(bx + k + dx, hip + i * 1.7, 2.1, 1.8), PAPER, 0.7 - 0.2 * (i % 2), 0.3)
    # Head, then the near arm with the club over everything
    hx, hy = at(pose["head"])
    head(cv, hx, hy - 1.6, skin, mane, eye, pose.get("look", "open"), pose.get("tilt", 0), pose.get("sealed", True))
    if angle is not None and not pose.get("behind"):
        club(cv, held, angle)
    if holder == "back" and not pose.get("behind"):
        fist(cv, held, far)
    shoulder = (neck[0] + 9, neck[1] + 7)
    arm(cv, shoulder, front_hand, pose.get("bend", -3), skin)
    fist(cv, front_hand, skin)
    plates(cv, shoulder[0] + 2.0, shoulder[1] - 0.8, 0.74)
    if pose.get("stars"):
        for sx, sy in ((0, -7.5), (4.6, -5), (-4.6, -5)):
            star(cv, front_hand[0] + sx, front_hand[1] + sy, 3.2, 0.3)
    cv.rim(NIGHT, 0.62)


def star(cv: Canvas, x: float, y: float, r: float, turn: float) -> None:
    pts = []
    for n in range(8):
        k, a = (r if n % 2 == 0 else r * 0.4), turn + n * math.pi / 4
        pts.append((x + k * math.cos(a), y + k * math.sin(a)))
    cv.put(cv.poly(pts), rgb("6c7698", "aab4cc", "e4eaf2", "ffffff"), 0.6 - (cv.y - y) / r * 0.4, 0.7)


STAND = ((-8, 0), (7, 0))


def poses() -> dict:
    """Every animation of the Gatekeeper as a list of poses."""
    p: dict = {}
    # Planted behind his club, both hands on it
    p["guard"] = [
        dict(
            body=(-1, -18 + b),
            head=(2, -35 + b),
            back=(6, -24 + b),
            front=(9, -25 + b),
            feet=STAND,
            club=(90, "front"),
            look="shut",
            bend=4,
            bend_back=-4,
        )
        for b in (0, 1)
    ]
    p["idle"] = [
        dict(
            body=(-1, -18 + b),
            head=(3, -34 + b),
            back=(-16, -19 + b),
            front=(12, -17 + b),
            feet=STAND,
            club=(-118 + a, "back"),
            behind=True,
            bend=-4,
        )
        for b, a in ((0, 0), (0, 1), (1, 3), (1, 2))
    ]
    p["roar"] = [
        dict(
            body=(-2, -19),
            head=(0, -36 + b),
            back=(-20, -30 + b),
            front=(18, -30 - b),
            feet=((-10, 0), (9, 0)),
            club=(-70 - 6 * b, "back"),
            behind=True,
            look="roar",
            bend=5,
            bend_back=-5,
            tilt=b,
        )
        for b in (0, 1)
    ]
    p["crouch"] = [
        dict(
            body=(-2, -13 + b),
            head=(5, -27 + b),
            back=(-17, -14 + b),
            front=(12, -8 + b),
            feet=((-12, 0), (10, 0)),
            club=(-160, "back"),
            behind=True,
            lean=4,
            bend=-5,
        )
        for b in (0, 1)
    ]
    p["rise"] = [
        dict(
            body=(-1, -21),
            head=(3, -37),
            back=(-8, -44),
            front=(11, -40),
            feet=((-9, -2), (5, -5)),
            club=(-120, "back"),
            behind=True,
            look="roar",
            bend=5,
            bend_back=-5,
        )
    ]
    p["fall"] = [
        dict(
            body=(0, -20),
            head=(5, -34),
            back=(1, -46),
            front=(9, -45),
            feet=((-10, -4), (8, -6)),
            club=(-58, "front"),
            look="roar",
            lean=3,
            bend=5,
            bend_back=-5,
        )
    ]
    p["slam"] = [
        dict(
            body=(-3, -14),
            head=(5, -27),
            back=(11, -13),
            front=(14, -12),
            feet=((-14, 0), (8, 0)),
            club=(18, "front"),
            lean=6,
            look="roar",
            bend=4,
        ),
        dict(
            body=(-3, -14),
            head=(4, -28),
            back=(11, -13),
            front=(14, -12),
            feet=((-14, 0), (8, 0)),
            club=(20, "front"),
            lean=5,
            bend=4,
        ),
    ]
    p["aim"] = [
        dict(
            body=(-3, -18),
            head=(1, -34),
            back=(-17, -16),
            front=(-4 - b, -44),
            feet=((-11, 0), (8, 0)),
            club=(125, "back"),
            behind=True,
            lean=-3,
            bend=7,
            stars=True,
        )
        for b in (0, 1)
    ]
    p["throw"] = [
        dict(
            body=(1, -17),
            head=(7, -32),
            back=(-15, -17),
            front=(22, -27),
            feet=((-12, 0), (10, 0)),
            club=(125, "back"),
            behind=True,
            lean=5,
            look="roar",
            bend=-2,
        ),
        dict(
            body=(0, -17),
            head=(6, -32),
            back=(-15, -17),
            front=(18, -14),
            feet=((-12, 0), (10, 0)),
            club=(125, "back"),
            behind=True,
            lean=4,
            bend=-2,
        ),
    ]
    p["call"] = [  # the club held up to the lanterns
        dict(
            body=(-2, -19),
            head=(2, -36),
            back=(-13, -19),
            front=(8, -45 - b),
            feet=((-10, 0), (9, 0)),
            club=(-92 + 4 * b, "front"),
            look="roar",
            bend=5,
        )
        for b in (0, 1)
    ]
    p["wind_up"] = [
        dict(
            body=(-4, -15),
            head=(6, -27),
            back=(-18, -15),
            front=(8, -12),
            feet=((-13, 0), f),
            club=(165, "back"),
            behind=True,
            lean=7,
            bend=-5,
            tilt=t,
        )
        for f, t in (((8, 0), 0), ((5, -4), 1), ((1, -2), 1), ((4, 0), 0))
    ]
    p["charge"] = [
        dict(
            body=(0, -16 + b),
            head=(12, -27 + b),
            back=(-13, -20 + b),
            front=(17, -13 + b),
            feet=f,
            club=(172, "back"),
            behind=True,
            lean=9,
            look="roar",
            bend=-6,
        )
        for f, b in (
            (((-15, -2), (12, 0)), 0),
            (((-6, -4), (4, 0)), 1),
            (((10, -3), (-11, 0)), 0),
            (((3, 0), (-2, -4)), 1),
        )
    ]
    p["turn"] = [
        dict(
            body=(-4, -16),
            head=(-3, -31),
            back=(-18, -22),
            front=(10, -20),
            feet=((-9, 0), (13, 0)),
            club=(-150, "back"),
            behind=True,
            lean=-5,
            look="pain",
        )
    ]
    p["dazed"] = [
        dict(
            body=(-2, -12 + abs(s) // 2),
            head=(3 + s, -25 + abs(s) // 2),
            back=(-14, -4),
            front=(13, -4),
            feet=((-13, 0), (11, 0)),
            club=(8, "front"),
            lean=1 + s // 2,
            look="dazed",
            bend=-4,
            tilt=-s,
        )
        for s in (-3, 0, 3, 0)
    ]
    p["hurt"] = [
        dict(
            body=(-5, -17),
            head=(-6, -31),
            back=(-21, -26),
            front=(9, -32),
            feet=((-10, 0), (9, -2)),
            club=(-35, "back"),
            behind=True,
            lean=-6,
            look="pain",
            bend=5,
            bend_back=-4,
            tilt=2,
        )
    ]
    p["defeat"] = [
        dict(
            body=(-1, -12 + b),
            head=(5, -23 + b),
            back=(-12, -3),
            front=(13, -3),
            feet=((-13, 0), (7, 0)),
            lean=5,
            look="pain" if b else "dazed",
            bend=-4,
            sealed=False,
        )
        for b in (0, 1)
    ]
    p["bow"] = [  # both hands on the ground before him
        dict(
            body=(-4, -11 + b),
            head=(9, -17 + b),
            back=(6, -3),
            front=(17, -3),
            feet=((-15, 0), (3, 0)),
            lean=8,
            look="calm",
            bend=-3,
            sealed=False,
        )
        for b in (0, 1)
    ]
    return p


# --- attacks and effects ---------------------------------------------------------
FIRE = rgb("a02828", "e0502c", "ff9038", "ffcc60", "fff6d0")
GHOST_FIRE = rgb("1c2a8c", "2c62d8", "42b0f8", "9cecff", "ffffff")


def flame(cv: Canvas, cx: float, foot: float, half: float, height: float, step: int, ramp, seed: int = 0) -> None:
    """A tongue of fire, wide at its foot, its tip swaying from frame to frame."""
    up = np.clip((foot - cv.y) / height, 0, 1)
    sway = np.sin(up * 4.6 - step * 1.57 + seed) * up * half * 0.55
    n = noise(np.floor((cv.x - sway) / 1.5), np.floor((cv.y + step * 5) / 3), seed + 3)
    wide = half * (1 - up) ** 0.62 * (0.8 + 0.32 * n) * np.where(up < 0.12, 0.7 + up * 2.5, 1)
    d = np.abs(cv.x - cx - sway) / np.maximum(wide, 0.01)
    m = (d <= 1) & (cv.y < foot) & (up < 1)
    cv.put(m, ramp, 1.06 - 0.62 * d - 0.5 * up)


def wave(cv: Canvas, step: int, ramp) -> None:
    """The shockwave: a curl of fire that breaks like a printed wave, running right; 26x24."""
    for k, (x, half, tall) in enumerate(((5, 4.5, 9), (10, 5.5, 15), (16, 6, 20))):
        flame(cv, x, 24, half, tall + (step + k) % 2 * 1.5, step + k, ramp, k * 2)
    crest = np.hypot(cv.x - 17, (cv.y - 9) * 1.1)
    hook = (crest <= 7) & (crest >= 4) & ((cv.x > 15) | (cv.y < 7)) & (cv.y < 14)
    cv.put(hook, ramp, 1.0 - (crest - 4) * 0.16)
    for i in range(4):  # drops of fire off the crest
        a = 0.5 * i - 0.9 + step * 0.35
        cv.flat(cv.disc(17 + 8.4 * math.cos(a), 9 + 7 * math.sin(a), 0.8), ramp[4 - i % 2])
    cv.put(cv.box(1, 22.6, 23, 1.4) & (cv.alpha > 0), ramp, 0.95)


def marker(cv: Canvas, step: int) -> None:
    """Where he will land: a ring of red ink on the floor, 48x12."""
    red = rgb("a01c34", "e03a40", "ff7a58")
    for r, thick in ((1.0, 0.2), (0.62 - 0.1 * step, 0.16)):
        d = np.hypot((cv.x - 24) / 23, (cv.y - 8) / 3.8) / r
        cv.put((d <= 1) & (d > 1 - thick / r), red, 0.9 if step else 0.5)
    for s in (-1, 1):
        y = 1.5 + step
        cv.put(cv.poly([(24 + s * 4, y - 1), (24 + s * 1, y + 3), (24, y + 2)]), red, 0.9)


def ghost(cv: Canvas, step: int) -> None:
    """A pillar of ghost fire, 24x64."""
    flame(cv, 12, 64, 9.5, 60, step, GHOST_FIRE, 1)
    flame(cv, 7, 64, 5, 30 + 5 * (step % 2), step + 1, GHOST_FIRE, 4)
    flame(cv, 17.4, 64, 5, 35 - 5 * (step % 2), step + 2, GHOST_FIRE, 7)


def spark(cv: Canvas, step: int) -> None:
    """Where ghost fire will rise: a small blue flame on the floor, 16x16."""
    flame(cv, 8, 16, 4.4, 10 + 3 * (step % 2), step, GHOST_FIRE, 2)


def daze(cv: Canvas, step: int) -> None:
    star(cv, 4.5, 4.5, 4.2 if step else 3.6, 0.2 + step * 0.6)


def log(cv: Canvas) -> None:
    """The log a ninja leaves in their place, 12x22."""
    wood = rgb("35222e", "5c3c40", "865a48", "aa7c58", "d2a878")
    body = cv.post(1, 2, 10, 19, wood, 0.02)
    cv.grain(body, "y", 0.3, 4, 6)
    cv.put(cv.disc(6, 3, 5, 2.4), wood, 0.9, 0.4)
    ring = np.hypot((cv.x - 6) / 5, (cv.y - 3) / 2.4)
    cv.blend((ring > 0.4) & (ring < 0.62), wood[1], 0.7)
    cv.put(cv.box(1, 9, 10, 2.6), rgb("8a2030", "c83840", "f06858"), 0.8 - (cv.y - 9) * 0.25, 0.3)
    cv.limb(((10, 14), (12, 12)), (1.4, 1), wood, 0.4)
    cv.rim(NIGHT, 0.5)


EXTRA = {
    "wave": (26, 24, 4, lambda cv, i: wave(cv, i, FIRE)),
    "wave_rage": (26, 24, 4, lambda cv, i: wave(cv, i, GHOST_FIRE)),
    "marker": (48, 12, 2, marker),
    "ghost": (24, 64, 4, ghost),
    "spark": (16, 16, 4, spark),
    "daze": (9, 9, 2, daze),
    "log": (12, 22, 1, lambda cv, i: log(cv)),
}


def montage(path: str, rows: list) -> None:
    """Everything as HD shows it, on a dusky ground."""
    out = Image.new("RGB", (8 * (W + 2) * 2, len(rows) * (H + 2) * 2), (126, 62, 98))
    for y, row in enumerate(rows):
        x = 0
        for root, rel in row:
            img = Image.open(os.path.join(root, rel))
            img = img.resize((img.width * 2, img.height * 2), 0) if root == LOW else img
            out.paste(img, (x, y * (H + 2) * 2 + (H * 2 - img.height)), img)
            x += img.width + 4
    out.save(path)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="also write a montage of every frame")
    args = ap.parse_args()
    rows = []
    for root in (LOW, HIGH):
        for name in ("gatekeeper", "gatekeeper_rage", *EXTRA):
            shutil.rmtree(os.path.join(root, "entities", "boss", name), ignore_errors=True)
    for name, frames in poses().items():
        row = []
        for look in ("gatekeeper", "gatekeeper_rage"):
            for i, pose in enumerate(frames):
                path = f"entities/boss/{look}/{name}/{i}.png"
                save(path, W, H, lambda cv, p=pose, r=look.endswith("rage"): oni(cv, p, r))
                row.append((HIGH, path))
        rows.append([*row[:7], (LOW, f"entities/boss/gatekeeper/{name}/0.png")])
    row = []
    for name, (w, h, count, draw) in EXTRA.items():
        for i in range(count):
            save(f"entities/boss/{name}/{i}.png", w, h, lambda cv, i=i, d=draw: d(cv, i))
            row.append((HIGH, f"entities/boss/{name}/{i}.png"))
    rows.append(row)
    if args.preview:
        montage(args.preview, rows)
    print("frames:", sum(len(f) for f in poses().values()) * 2)


if __name__ == "__main__":
    main()
