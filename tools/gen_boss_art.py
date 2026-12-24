"""Pixel art of the bosses and their halls (scripts/boss.py).

The Gatekeeper, an oni with an iron club: a paper doll of a few parts (mane,
head, trunk, limbs, club), each a mask drawn at game resolution, shaded with a
light and a dark edge and framed in ink. A pose names where the head, hands and
feet are and how the club lies, so every frame is a line in POSES:

    guard    before the fight: planted behind his club, eyes shut
    idle     breathing, club on the shoulder        roar    arms wide, jaws open
    crouch   gathers for the leap                   rise, fall  in the air
    slam     the club in the floor                  aim, throw  a handful of stars
    wind_up  paws the ground                        charge  storms ahead
    turn     brakes at the wall                     dazed   slumped, head swaying
    hurt     thrown back                            defeat  on his knees

Frames are 104x80, facing right, the feet on the bottom row and the hitbox's
middle in the middle. `gatekeeper_rage` is the last phase: brighter skin and
burning eyes. Also drawn here: the gate, the shockwave, the mark on the floor
where he will land and the stars over a dazed head.

Pure black (0, 0, 0) is the transparency colorkey (AssetManager).

Usage:
    python tools/gen_boss_art.py [--preview /path/to/montage.png]
"""

from __future__ import annotations

import argparse
import math
import os
import shutil

import numpy as np
from PIL import Image, ImageDraw

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BOSS_DIR = os.path.join(REPO, "data", "images", "entities", "boss")

W, H = 104, 80
CX, GROUND = W // 2, H - 1  # the feet's middle; the last row

INK = (20, 16, 32)
IVORY = ((250, 240, 214), (222, 204, 168), (164, 138, 110))
MANE = ((255, 255, 255), (219, 224, 231), (150, 160, 186))
IRON = ((132, 140, 166), (78, 84, 110), (44, 46, 70))
GOLD = ((255, 232, 136), (232, 176, 62), (156, 98, 36))
TIGER = ((255, 206, 96), (232, 158, 52), (166, 96, 34))
ROPE = ((255, 250, 232), (226, 214, 186), (168, 150, 122))
SKIN = ((236, 104, 84), (196, 44, 54), (122, 28, 46))
SKIN_RAGE = ((255, 158, 86), (232, 62, 44), (150, 26, 40))
EYE, EYE_RAGE = (255, 226, 92), (255, 255, 220)
MOUTH = (74, 14, 30)
STUD = (206, 214, 230)


# --- parts ---------------------------------------------------------------------
def shape(draw) -> np.ndarray:
    """The mask of what `draw(ImageDraw)` draws."""
    img = Image.new("1", (W, H))
    draw(ImageDraw.Draw(img))
    return np.array(img, bool)


def moved(mask: np.ndarray, dx: int, dy: int) -> np.ndarray:
    out = np.zeros_like(mask)
    h, w = mask.shape
    out[max(0, dy) : h + min(0, dy), max(0, dx) : w + min(0, dx)] = mask[
        max(0, -dy) : h + min(0, -dy), max(0, -dx) : w + min(0, -dx)
    ]
    return out


class Canvas:
    def __init__(self) -> None:
        self.px = np.zeros((H, W, 3), np.uint8)

    def part(self, mask: np.ndarray, ramp, light: int = 2, dark: int = 3, ink: bool = True) -> None:
        """A shaded part: `light` rows of its upper edge in the ramp's light
        tone, `dark` of its lower edge in the dark one, an ink line around it."""
        if ink:
            around = mask.copy()
            for d in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                around |= moved(mask, *d)
            self.px[around] = INK
        self.px[mask] = ramp[1]
        self.px[mask & ~moved(mask, -1, -dark)] = ramp[2]
        self.px[mask & ~moved(mask, 1, light)] = ramp[0]

    def dots(self, points, color) -> None:
        for x, y in points:
            x, y = round(x), round(y)
            if 0 <= x < W and 0 <= y < H:
                self.px[y, x] = color

    def image(self) -> Image.Image:
        return Image.fromarray(self.px)


def limb(a, b, c, width: int):
    """A bent arm or leg from `a` over the joint `b` to `c`, round at the ends."""

    def draw(d) -> None:
        r = width / 2
        for p, q in ((a, b), (b, c)):
            d.line([p, q], fill=1, width=width)
        for x, y in (a, b, c):
            d.ellipse([x - r + 0.5, y - r + 0.5, x + r - 0.5, y + r - 0.5], fill=1)

    return shape(draw)


def joint(a, c, bend: float):
    """The elbow or knee between `a` and `c`, off the straight line by `bend` px."""
    mx, my = (a[0] + c[0]) / 2, (a[1] + c[1]) / 2
    dx, dy = c[0] - a[0], c[1] - a[1]
    n = math.hypot(dx, dy) or 1
    return mx - dy / n * bend, my + dx / n * bend


def club(cv: Canvas, hand, angle: float, length: int = 30) -> None:
    """The iron club, held at `hand`, pointing `angle` degrees (0 right, -90 up)."""
    a = math.radians(angle)
    ux, uy = math.cos(a), math.sin(a)

    def at(along: float, across: float):
        return hand[0] + ux * along - uy * across, hand[1] + uy * along + ux * across

    cv.part(shape(lambda d: d.polygon([at(-6, -1), at(-6, 1), at(9, 1), at(9, -1)], fill=1)), TIGER, 1, 1)
    body = [at(8, -2.4), at(8, 2.4), at(length - 3, 5), at(length, 3), at(length, -3), at(length - 3, -5)]
    cv.part(shape(lambda d: d.polygon(body, fill=1)), IRON, 2, 3)
    cv.part(shape(lambda d: d.polygon([at(7, -3), at(7, 3), at(10, 3), at(10, -3)], fill=1)), GOLD, 1, 1, ink=False)
    cv.dots([at(k, s) for k, s in ((14, 0), (18, -2.6), (18, 2.6), (22, 0), (26, -3), (26, 3))], STUD)


# --- the doll ------------------------------------------------------------------
def head(cv: Canvas, x: float, y: float, skin, eye, look: str, tilt: float = 0) -> None:
    """His head with its middle at (x, y). `look`: open, shut, roar, dazed, pain."""
    x, y = round(x), round(y)
    t = round(tilt)
    # The mane, blown back
    spikes = [
        (x + 4, y - 9),
        (x - 3, y - 11),
        (x - 9, y - 12 + t),
        (x - 8, y - 7),
        (x - 15, y - 6 + t),
        (x - 10, y - 2),
    ]
    spikes += [(x - 17, y + 3 + t), (x - 10, y + 4), (x - 14, y + 11 + t), (x - 6, y + 8), (x + 2, y + 8)]
    cv.part(shape(lambda d: d.polygon(spikes, fill=1)), MANE, 2, 3)
    cv.part(shape(lambda d: d.rounded_rectangle([x - 7, y - 7, x + 7, y + 6], 4, fill=1)), skin, 2, 2)
    # Horns
    for hx, lean in ((x - 3, -2), (x + 5, 3)):
        horn = [(hx - 2, y - 7), (hx + 2, y - 7), (hx + lean, y - 15)]
        cv.part(shape(lambda d, horn=horn: d.polygon(horn, fill=1)), IVORY, 2, 1)
    # Brow, eyes, nose
    cv.dots([(x - 1, y - 3), (x, y - 2), (x + 1, y - 2), (x + 5, y - 2), (x + 6, y - 2), (x + 7, y - 3)], INK)
    if look in ("open", "roar"):
        cv.dots([(x, y - 1), (x + 1, y - 1), (x + 5, y - 1), (x + 6, y - 1)], eye)
        cv.dots([(x + 1, y), (x + 6, y)], INK)
    elif look == "shut":
        cv.dots([(x, y - 1), (x + 1, y - 1), (x + 5, y - 1), (x + 6, y - 1)], INK)
    else:  # crosses
        for ex in (x, x + 5):
            cv.dots([(ex - 1, y - 1), (ex + 1, y - 1), (ex, y), (ex - 1, y + 1), (ex + 1, y + 1)], INK)
    cv.dots([(x + 3, y), (x + 4, y + 1), (x + 3, y + 1)], skin[2])
    # Mouth and tusks
    if look == "roar" or look == "pain":
        depth = 5 if look == "roar" else 3
        cv.part(shape(lambda d: d.rectangle([x - 2, y + 3, x + 7, y + 2 + depth], fill=1)), (MOUTH,) * 3)
        cv.dots([(x + k, y + 3) for k in range(-1, 8, 2)], IVORY[0])
        tusks = [(x - 1, y + 2 + depth), (x + 6, y + 2 + depth), (x - 1, y + 1 + depth), (x + 6, y + 1 + depth)]
    else:
        cv.dots([(x + k, y + 4) for k in range(-1, 7)], INK)
        tusks = [(x - 1, y + 3), (x - 1, y + 2), (x + 6, y + 3), (x + 6, y + 2)]
    cv.dots(tusks, IVORY[0])


def oni(pose: dict, rage: bool = False) -> Image.Image:
    """One frame. A pose gives (px from the feet's middle, up is negative):
    `body` the trunk's middle, `head`, `back` / `front` the hands, `feet` the two
    feet, `club` its angle and hand ("back" or "front"), `look`, `behind` True
    for a club behind the body."""
    skin = SKIN_RAGE if rage else SKIN
    eye = EYE_RAGE if rage else EYE
    cv = Canvas()

    def at(p):
        return CX + p[0], GROUND + p[1]

    bx, by = at(pose["body"])
    lean = pose.get("lean", 0)
    neck = (bx + lean, by - 9)
    back_hand, front_hand = at(pose["back"]), at(pose["front"])
    hip = by + 8
    angle, holder = pose.get("club", (None, None))
    held = back_hand if holder == "back" else front_hand
    if angle is not None and pose.get("behind"):
        club(cv, held, angle)
    # Far arm and leg, a shade darker
    far = (skin[1], skin[2], skin[2])
    shoulder = (neck[0] - 9, neck[1] + 4)
    cv.part(limb(shoulder, joint(shoulder, back_hand, pose.get("bend_back", 3)), back_hand, 7), far)
    feet = pose["feet"]
    for i, fx in enumerate(feet):
        foot = (CX + fx[0], GROUND - 2 + fx[1])
        thigh = (bx + (-5 if i == 0 else 5), hip)
        cv.part(limb(thigh, joint(thigh, foot, -2 if i else 2), foot, 8), skin if i else far)
        sole = [foot[0] - 4, foot[1] - 2, foot[0] + 7, foot[1] + 2]
        cv.part(shape(lambda d, sole=sole: d.rounded_rectangle(sole, 2, fill=1)), skin if i else far, 1, 1)
        cv.dots([(foot[0] + 6, foot[1] + 1), (foot[0] + 3, foot[1] + 1)], IVORY[1])
    # Trunk: chest over belly, chest muscles, then the tiger skin and the rope
    trunk = [(neck[0] - 12, neck[1] + 2), (neck[0] - 6, neck[1] - 3), (neck[0] + 7, neck[1] - 3)]
    trunk += [(neck[0] + 12, neck[1] + 3), (bx + 10, by + 4), (bx + 9, hip + 1), (bx - 9, hip + 1), (bx - 11, by + 3)]
    cv.part(shape(lambda d: d.polygon(trunk, fill=1)), skin, 2, 3)
    mx, my = round((neck[0] + bx) / 2), round((neck[1] + by) / 2)
    cv.dots([(mx + 2, my + k) for k in range(-2, 9)], skin[2])
    cv.dots([(mx + k, my + 2) for k in (-6, -5, -4, -3, -2, -1, 0, 1, 3, 4, 5, 6, 7)], skin[2])
    cloth = [(bx - 10, hip - 1), (bx + 10, hip - 1), (bx + 12, hip + 5), (bx + 6, hip + 4), (bx + 3, hip + 8)]
    cloth += [(bx - 2, hip + 4), (bx - 7, hip + 7), (bx - 11, hip + 4)]
    cv.part(shape(lambda d: d.polygon(cloth, fill=1)), TIGER, 1, 2)
    cv.dots(
        [(bx + k, hip + 2 + j) for k, j in ((-7, 0), (-6, 1), (-2, 0), (-2, 1), (3, 1), (3, 2), (7, 0), (8, 1))], INK
    )
    cv.part(shape(lambda d: d.rectangle([bx - 10, hip - 3, bx + 10, hip - 1], fill=1)), ROPE, 1, 1)
    cv.dots([(bx + k, hip - 2) for k in range(-9, 11, 3)], ROPE[2])
    # Head, then the near arm with the club over everything
    hx, hy = at(pose["head"])
    head(cv, hx, hy - 2, skin, eye, pose.get("look", "open"), pose.get("tilt", 0))
    if angle is not None and not pose.get("behind"):
        club(cv, held, angle)
    shoulder = (neck[0] + 9, neck[1] + 7)
    if holder == "back" and not pose.get("behind"):
        cv.part(shape(lambda d: d.ellipse([held[0] - 4, held[1] - 4, held[0] + 4, held[1] + 4], fill=1)), far, 1, 2)
    cv.part(limb(shoulder, joint(shoulder, front_hand, pose.get("bend", -3)), front_hand, 7), skin)
    fist = [front_hand[0] - 4, front_hand[1] - 4, front_hand[0] + 4, front_hand[1] + 4]
    cv.part(shape(lambda d: d.ellipse(fist, fill=1)), skin, 1, 2)
    pad = [shoulder[0] - 5, shoulder[1] - 5, shoulder[0] + 5, shoulder[1] + 5]
    cv.part(shape(lambda d: d.pieslice(pad, 180, 360, fill=1)), IRON, 1, 1)
    cv.dots(
        [(shoulder[0] - 3, shoulder[1] - 2), (shoulder[0], shoulder[1] - 2), (shoulder[0] + 3, shoulder[1] - 2)],
        GOLD[0],
    )
    if pose.get("stars"):
        for k, (sx, sy) in enumerate(((0, -7), (4, -5), (-4, -5))):
            x, y = front_hand[0] + sx, front_hand[1] + sy
            cv.dots([(x, y), (x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)], STUD if k else (255, 255, 255))
    return cv.image()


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
        )
        for b in (0, 1)
    ]
    return p


# --- the hall --------------------------------------------------------------------
def gate() -> Image.Image:
    """An iron-bound gate, 16x48."""
    img = Image.new("RGB", (16, 48), INK)
    d = ImageDraw.Draw(img)
    wood = ((146, 92, 58), (112, 66, 46), (74, 42, 38))
    for x0 in (1, 6, 11):
        d.rectangle([x0, 1, x0 + 3, 46], fill=wood[1])
        d.line([(x0, 1), (x0, 46)], fill=wood[0])
        d.line([(x0 + 3, 1), (x0 + 3, 46)], fill=wood[2])
    for y0 in (4, 21, 38):
        d.rectangle([0, y0, 15, y0 + 5], fill=INK)
        d.rectangle([0, y0 + 1, 15, y0 + 4], fill=IRON[1])
        d.line([(0, y0 + 1), (15, y0 + 1)], fill=IRON[0])
        d.line([(0, y0 + 4), (15, y0 + 4)], fill=IRON[2])
        for x in (3, 8, 12):
            img.putpixel((x, y0 + 2), GOLD[0])
            img.putpixel((x, y0 + 3), GOLD[2])
    return img


def waves() -> list:
    """The shockwave's crest, running right, 18x18."""
    out = []
    light, mid, dark = (255, 250, 230), (244, 196, 110), (190, 112, 62)
    for k in range(4):
        img = Image.new("RGB", (18, 18))
        d = ImageDraw.Draw(img)
        tip = (15, 3) if k % 2 == 0 else (16, 5)
        d.polygon([(0, 17), (4, 13), (8, 7 - k % 2), tip, (12, 9), (13, 13), (17, 17)], fill=dark)
        d.polygon([(3, 17), (6, 13), (9, 8), (14, 5), (11, 10), (12, 14), (15, 17)], fill=mid)
        d.polygon([(6, 17), (8, 13), (11, 8), (10, 12), (11, 17)], fill=light)
        for x, y in ((1 + k, 11 - k), (4, 6 - k % 3), (16, 11 + k % 3)):
            img.putpixel((x, max(0, y)), light)
        out.append(img)
    return out


def markers() -> list:
    """Where he will land: a red bracket on the floor, 36x7."""
    out = []
    for color in ((255, 92, 72), (255, 206, 120)):
        img = Image.new("RGB", (36, 7))
        d = ImageDraw.Draw(img)
        d.line([(0, 6), (35, 6)], fill=color)
        d.line([(3, 5), (32, 5)], fill=(150, 34, 44))
        for x, s in ((0, 1), (35, -1)):
            d.line([(x, 0), (x, 6)], fill=color)
            d.line([(x, 0), (x + 3 * s, 0)], fill=color)
        d.polygon([(15, 0), (20, 0), (17.5, 3)], fill=color)
        out.append(img)
    return out


def daze_stars() -> list:
    out = []
    for grid in (("..#..", ".###.", "#####", ".###.", ".#.#."), (".#.#.", ".###.", "#####", ".###.", "..#..")):
        img = Image.new("RGB", (7, 7))
        for y, row in enumerate(grid):
            for x, ch in enumerate(row):
                if ch == "#":
                    img.putpixel((x + 1, y + 1), GOLD[0] if y < 3 else GOLD[1])
        out.append(img)
    return out


def montage(rows: list, scale: int = 3) -> Image.Image:
    cols = max(len(r) for r in rows)
    out = Image.new("RGB", (cols * (W + 2) * scale, len(rows) * (H + 2) * scale), (108, 168, 214))
    for y, row in enumerate(rows):
        for x, img in enumerate(row):
            big = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
            mask = Image.fromarray((np.array(big).any(axis=2) * 255).astype(np.uint8))
            out.paste(big, (x * (W + 2) * scale, y * (H + 2) * scale), mask)
    return out


def save(images: list, *path: str) -> None:
    folder = os.path.join(BOSS_DIR, *path)
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    for i, img in enumerate(images):
        img.save(os.path.join(folder, f"{i}.png"), optimize=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="also write a montage of every frame")
    args = ap.parse_args()
    rows = []
    for name, frames in poses().items():
        calm = [oni(pose) for pose in frames]
        rage = [oni(pose, rage=True) for pose in frames]
        save(calm, "gatekeeper", name)
        save(rage, "gatekeeper_rage", name)
        rows.append(calm + rage[:1])
    extra = {"gate": [gate()], "wave": waves(), "marker": markers(), "daze": daze_stars()}
    for name, images in extra.items():
        save(images, name)
    if args.preview:
        montage(rows + [[i for images in extra.values() for i in images]]).save(args.preview)


if __name__ == "__main__":
    main()
