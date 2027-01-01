"""Pixel art of the Tidebound (scripts/guardians/tide.py).

A crab as big as a boat. Where warriors drown, the crabs carry their faces: this one
wears the scowl of a captain in her shell, the crest of his helmet over it, and the
anchor he tied himself to. The Red Clan's seal sticks on her brow.

She is a doll, like the Gatekeeper (tools/gen_boss_art.py): a pose names the shell's
middle, the claws and how far each is open, and where the feet are. Frames are 136x88,
facing right (the great claw ahead), the feet on the bottom row.

    guard   asleep, claws folded         idle    breathing
    reach   the great claw drawn back    snap    shut, far ahead
    blow    bubbles                      call    both claws up: the tide, or a roar
    swing   the anchor over her head     cast    it has left her claw
    haul    along the chain              climb   up the wall and along the roof
    drop    down on the ninja            tipped  on her back, legs in the air
    rise    out of the water             ride    on the wave
    dizzy, hurt, roar, defeat, bow       as with every guardian

Also here: the anchor and its chain, bubbles, the crest of her wave, the spout she
leaves the water in, the surface of the tide.

Usage:
    python tools/gen_tide_art.py [--preview /path/to/montage.png]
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

from tools.art_canvas import HIGH, LOW, NIGHT, Canvas, rgb, save  # noqa: E402
from tools.gen_boss_art import GHOST_FIRE, bar, flame  # noqa: E402

W, H = 136, 88
CX, GROUND = W / 2, H

SHELL = rgb("4a0f26", "82202e", "bc3a34", "e2604a", "ff9a72", "ffd2a8")
SHELL_FAR = rgb("340c22", "5a182a", "862a30", "ac4438", "d06c50")
RAGE = rgb("3c0c34", "7a1638", "c42a34", "f4523c", "ff9858", "ffe2a0")
RAGE_FAR = rgb("2a0a2c", "561232", "8c2034", "bc3c38", "e06a4c")
BELLY = rgb("7c4a44", "b47c64", "e0b48c", "f8dcb4", "fff4dc")
TIP = rgb("24162c", "40283c", "684450", "98706c")
GOLD = rgb("6a4424", "a8742c", "e4b048", "ffdc80", "fff6cc")
IRON = rgb("14222e", "263a46", "426070", "6c8c98", "a8c6c8")
PAPER = rgb("b8b0b8", "dcd6d4", "f6f2ea", "ffffff")
ROPE = rgb("6c5c48", "a08c60", "d4be84", "f4e2ae")
BONE = rgb("7c8c88", "b4bcaa", "e6e6cc", "fffff0")
INK = (26, 10, 28)
FOAM = rgb("78c4cc", "b4e6e2", "e6faf2", "ffffff")
WATER = rgb("0e3e5a", "17587a", "24789a", "44a2b4", "84d2cc")
DUSK = rgb("3a1038", "6a1c44", "a43450", "dc6450", "ffb07c")
FOAM_DUSK = rgb("e88c70", "ffc89c", "ffecc8", "ffffff")

LOOKS = {
    "tide_warden": dict(shell=SHELL, far=SHELL_FAR, eye=(255, 232, 120), seal=True, fire=False),
    "tide_warden_rage": dict(shell=RAGE, far=RAGE_FAR, eye=(176, 246, 255), seal=True, fire=True),
    "tide_warden_free": dict(shell=SHELL, far=SHELL_FAR, eye=(255, 246, 214), seal=False, fire=False),
}


def anchor(cv: Canvas, x: float, y: float, angle: float, size: float = 1.0) -> None:
    """Its ring at (x, y), the flukes at the end of a shank that points `angle` degrees."""
    a = math.radians(angle)
    ux, uy = math.cos(a), math.sin(a)

    def at(along: float, across: float) -> tuple:
        return x + (ux * along - uy * across) * size, y + (uy * along + ux * across) * size

    d = np.hypot(cv.x - x, cv.y - y) / size
    cv.put((d < 3.4) & (d > 1.7), IRON, 0.6, 0.5)
    bar(cv, at(2.6, 0), at(29, 0), 1.7 * size, 2.3 * size, IRON, 0.6)
    bar(cv, at(7, -8), at(7, 8), 1.7 * size, 1.7 * size, ROPE, 0.5)
    for s in (-1, 1):
        arm = [at(29, 0), at(28.6, s * 6), at(25, s * 11.4), at(19.6, s * 13.6)]
        cv.limb(arm, [2.5 * size, 2.3 * size, 1.7 * size, 0.7 * size], IRON, 0.5)
        cv.put(cv.poly([at(18, s * 14.4), at(25, s * 14.6), at(23.4, s * 8.4)]), IRON, 0.84, 0.4)


def claw(cv: Canvas, x: float, y: float, angle: float, gape: float, size: float, ramp) -> None:
    """A pincer, its wrist at (x, y): a fat palm, the two fingers `gape` degrees apart."""
    a = math.radians(angle)

    def at(along: float, turn: float) -> tuple:
        b = a + math.radians(turn)
        return x + math.cos(b) * along * size, y + math.sin(b) * along * size

    flip = -1 if math.cos(a) < -0.05 else 1  # the thick finger is the lower one
    for s, r, tip in ((-flip, 3.0, 0.45), (flip, 4.0, 0.5)):
        g = gape / 2 * s
        points = [at(7, 20 * s + g * 0.4), at(13, 32 * s + g), at(19, 17 * s + g), at(23.5, 1 * s + g)]
        cv.limb(points, [r * size, r * 1.02 * size, r * 0.72 * size, tip * size], ramp, 0.55, 0.03 * -s * flip)
        cv.limb(points[2:], [r * 0.6 * size, tip * size], TIP, 0.0, 0.1)
        for k in (0.2, 0.55, 0.85):  # its teeth
            px = points[1][0] + (points[2][0] - points[1][0]) * k, points[1][1] + (points[2][1] - points[1][1]) * k
            cx, cy = at(16, g * 0.9)
            dx, dy = cx - px[0], cy - px[1]
            n = math.hypot(dx, dy) + 1e-6
            cv.ball(
                px[0] + dx / n * r * 0.9 * size, px[1] + dy / n * r * 0.9 * size, 1.1 * size, 1.1 * size, BELLY, 0.2
            )
    px, py = at(6.5, 0)
    cv.ball(px, py, 7.6 * size, 6.8 * size, ramp, 0.6)
    if cv.fine:
        for k in range(5):
            bx, by = at(4 + (k * 7 % 8), -44 + k * 22)
            cv.ball(bx, by, 0.9, 0.8, ramp, 0.3, 0.3)


def leg(cv: Canvas, hip, foot, ramp, s: int, high: float) -> None:
    knee = (hip[0] + (foot[0] - hip[0]) * 0.58, min(hip[1], foot[1]) - high)
    shin = (foot[0] + s * 1.6, foot[1] - 7)
    cv.limb((hip, knee), (3.1, 2.6), ramp, 0.55)
    cv.limb((knee, shin, foot), (2.6, 1.7, 0.4), ramp, 0.55, 0.05)
    cv.limb((shin, foot), (1.5, 0.4), TIP, 0.0, 0.1)
    cv.ball(knee[0], knee[1], 2.3, 2.1, ramp, 0.3, 0.12)


def face(cv: Canvas, x: float, y: float, look: dict, mood: str, step: int) -> None:
    """The captain's scowl, grown into her shell. `mood`: open, shut, wild, hurt, calm."""
    ramp = look["shell"]
    dark = ramp[0]
    drop = {"hurt": 1.0, "shut": 0.6, "calm": 0.0}.get(mood, 0.0)
    for s in (-1, 1):
        ex, ey = x + s * 7.2, y - 1.4 + drop
        cv.put(cv.disc(ex, ey, 5.2, 3.5), [INK, dark], 0.3)
        if mood in ("shut", "calm"):
            cv.limb(((ex - 3.2, ey + 0.2), (ex, ey + 1.6), (ex + 3.2, ey + 0.2)), (0.6, 0.8, 0.6), ramp[3:5], 0.0, 0.2)
        elif mood == "hurt":
            cv.limb(((ex - s * 2.8, ey - 1.4), (ex + s * 1.6, ey + 0.4), (ex - s * 2.8, ey + 1.9)), (0.6, 0.7, 0.6),
                    [look["eye"]], 0.0)  # fmt: skip
        else:
            big = 1.25 if mood == "wild" else 1.0
            cv.flat(cv.disc(ex, ey + 0.2, 3.3 * big, 1.9 * big), look["eye"])
            cv.flat(cv.disc(ex + 1.2, ey + 0.3, 1.1, 1.3), INK)
        # A brow like a wave about to break
        tilt = -2.2 if mood == "calm" else 1.8
        cv.limb(
            ((x + s * 1.8, y - 4.6 + tilt), (ex + s * 1, y - 6.4), (x + s * 15, y - 8.6)),
            (1.9, 2.3, 0.6),
            ramp,
            0.4,
            0.2,
        )
        # Furrows from the nose to the jaw
        cv.limb(((x + s * 3.4, y + 3), (x + s * 8.4, y + 4.8), (x + s * 10.6, y + 9)), (0.9, 1.0, 0.4), ramp, 0.3, 0.14)
    cv.ball(x, y + 2.2, 2.9, 2.3, ramp, 0.4, 0.14)
    for s in (-1, 1):
        cv.flat(cv.disc(x + s * 1.3, y + 3.3, 0.7, 0.6), INK)
    wide = {"wild": 4.0, "hurt": 2.5, "open": 1.5}.get(mood, 0.6)
    m = (np.abs(cv.x - x) < 7.4) & (np.abs(cv.y - y - 8.4 + 0.045 * (cv.x - x) ** 2) < wide)
    cv.put(m, [INK, (74, 14, 34)], 0.4 + 0.1 * (cv.y - y - 8.4))
    if wide > 1.2:
        teeth = m & (np.abs(cv.y - y - 8.4 + 0.045 * (cv.x - x) ** 2) > wide - 1.1) & ((cv.x - x + 40) % 3 > 0.6)
        cv.put(teeth, BONE, 0.8)


def crab(cv: Canvas, pose: dict, look: dict) -> None:
    """One frame. A pose gives `body` (the shell's middle from the feet's middle, up is negative), `front`
    and `back` (wrist x, y, angle, gape), `feet` (six x offsets and lifts), and optional: `mood`, `turn`
    (degrees, the whole crab about the shell's middle), `anchor` ("back", or x, y, angle), `legs` (knee height)."""
    bx, by = CX + pose["body"][0], GROUND + pose["body"][1]
    step, mood = pose.get("step", 0), pose.get("mood", "open")
    ramp, far = look["shell"], look["far"]
    keep = cv.x, cv.y
    turn = math.radians(pose.get("turn", 0))
    if turn:
        dx, dy = cv.x - bx, cv.y - by
        cv.x = bx + dx * math.cos(turn) + dy * math.sin(turn)
        cv.y = by - dx * math.sin(turn) + dy * math.cos(turn)
    hold = pose.get("anchor", "back")
    if hold == "back":  # across her shell, its flukes over her shoulder
        anchor(cv, bx + 25, by - 25, 172, 1.15)
    elif hold is not None:
        anchor(cv, CX + hold[0], GROUND + hold[1], hold[2], 1.1)
    if look["fire"]:
        for k, x in enumerate((-15, -7, 5, 14)):
            flame(cv, bx + x, by - 7, 4.2, 17 + 4 * ((step + k) % 2), step + k, GHOST_FIRE, k)
    high = pose.get("legs", 9)
    feet = pose.get("feet") or ((-31, 0), (-24, 0), (-16, 0), (17, 0), (25, 0), (32, 0))
    for k in (0, 5, 1, 4, 2, 3):  # from the outer pair, behind, to the inner one
        fx, lift = feet[k]
        s = -1 if k < 3 else 1
        inner = (k, 5 - k)[k > 2]
        hip = (bx + s * (17 - 3.4 * inner), by + 4 + inner * 1.6)
        ground = GROUND if not pose.get("air") else by + 22
        leg(cv, hip, (CX + fx if not pose.get("air") else bx + fx, ground - lift - (1 if inner == 0 else 0)),
            far if inner == 0 else ramp, s,
            high + 3 - 2 * inner)  # fmt: skip
    # The small claw, behind
    wx, wy, angle, gape = pose["back"]
    elbow = (bx - 24 + min(0, wx + 24) * 0.3, by - 1 + (GROUND + wy - by) * 0.2)
    cv.limb(((bx - 15, by + 1), elbow, (CX + wx, GROUND + wy)), (3.6, 3.4, 2.6), far, 0.55)
    claw(cv, CX + wx, GROUND + wy, angle, gape, 0.78, far)
    # Shell: pale below, wide and flat above, thorns along its edge
    cv.ball(bx, by + 5, 18.5, 9.4, BELLY, 0.5, -0.06)
    for k in range(3):
        cv.blend(
            cv.disc(bx, by + 5, 18.5, 9.4) & (np.abs(cv.y - by - 8.6 - k * 2.2 + 0.01 * (cv.x - bx) ** 2) < 0.45),
            INK,
            0.4,
        )
    for s in (-1, 1):
        for k in range(4):
            a = -0.16 - k * 0.27
            x0, y0 = bx + s * math.cos(a) * 22, by + math.sin(a) * 14
            cv.limb(((x0, y0), (x0 + s * (5.4 - k * 0.8), y0 - 2.2 - k * 1.1)), (2.5, 0.3), ramp, 0.4, 0.1)
    d = np.hypot((cv.x - bx) / 23.5, (cv.y - by) / np.where(cv.y < by, 15.5, 11.5))
    shell = d < 1
    light = 0.62 - 0.02 * (cv.y - by) - 0.007 * (cv.x - bx) - 0.24 * np.clip(d - 0.72, 0, 1) / 0.28
    cv.put(shell, ramp, light, 0.6)
    cv.blend(shell & (d > 0.9) & (cv.y > by + 2), INK, 0.35)
    if cv.fine:
        for k in range(18):
            a, r = k * 2.4, 0.5 + 0.4 * ((k * 7) % 10) / 10
            px, py = bx + math.cos(a) * 21 * r, by - 1 + math.sin(a) * 12 * r
            if py < by - 5 or abs(px - bx) > 15:
                cv.ball(px, py, 1, 0.9, ramp, 0.25, 0.24)
    face(cv, bx + 1.5, by - 1.5, look, mood, step)
    # The crest of his helmet, and a shrine's rope
    for s in (-1, 1):
        horn = (
            (bx + 1 + s * 3, by - 13),
            (bx + 1 + s * 10, by - 16.5),
            (bx + 1 + s * 15, by - 24),
            (bx + 1 + s * 14, by - 31),
        )
        cv.limb(horn, (2.3, 2.6, 2.0, 0.3), GOLD, 0.5)
    cv.ball(bx + 1, by - 14, 4.2, 4.2, GOLD, 0.5)
    cv.ball(bx + 1, by - 14, 2, 2, look["shell"], 0.2, 0.1)
    for s in (-1, 1):  # feelers
        sway = math.sin(step * 1.57 + s) * 2
        cv.limb(
            ((bx + s * 8, by - 11), (bx + s * 20, by - 22 + sway), (bx + s * 31, by - 21 + sway)),
            (1, 0.7, 0.3),
            ramp,
            0.0,
        )
    if look["seal"]:
        sway = (0.6, 1.2, 0.2, -0.5)[step % 4]
        m = cv.poly(
            [(bx - 1.9, by - 11), (bx + 3.9, by - 11), (bx + 3.9 + sway, by + 0.6), (bx - 1.9 + sway, by + 0.6)]
        )
        cv.put(m, PAPER, 0.8 - 0.03 * (cv.y - by + 11), 0.7)
        ink = (168, 28, 44)
        for k, half in enumerate((1.9, 1.2, 1.9)):
            cv.flat(m & (np.abs(cv.x - bx - 1 - sway * 0.5) < half) & (np.abs(cv.y - by + 8.6 - k * 3) < 0.55), ink)
        cv.flat(m & (np.abs(cv.x - bx - 1 - sway * 0.5) < 0.5) & (cv.y < by - 1), ink)
    # The great claw, before her
    wx, wy, angle, gape = pose["front"]
    shoulder = (bx + 15, by + 2)
    elbow = (bx + 25 + max(0, CX + wx - bx - 30) * 0.4, by - 1 + (GROUND + wy - by) * 0.35)
    cv.limb((shoulder, elbow, (CX + wx, GROUND + wy)), (4.4, 4.2, 3.4), ramp, 0.6)
    cv.put(cv.disc(elbow[0], elbow[1], 4.4, 4.0), ramp, 0.66, 0.3)
    claw(cv, CX + wx, GROUND + wy, angle, gape, 1.14, ramp)
    cv.x, cv.y = keep
    cv.rim(INK, 0.55)


def poses() -> dict:
    p: dict = {}
    breath = (0, 0.6, 1.2, 0.6)
    p["guard"] = [
        dict(
            body=(0, -15 + b * 0.6),
            front=(19, -11 + b * 0.5, 166, 8),
            back=(-20, -10 + b * 0.5, 20, 6),
            mood="shut",
            step=s,
            legs=11,
        )
        for s, b in enumerate(breath)
    ]
    p["idle"] = [
        dict(body=(0, -22 + b), front=(33, -28 + b * 1.6, -62, 34 + 8 * (s % 2)), back=(-33, -25 - b, -112, 26), step=s,
             legs=8 + b)
        for s, b in enumerate(breath)
    ]  # fmt: skip
    run = ((-31, 0), (-24, 4), (-16, 0), (17, 4), (25, 0), (32, 4)), (
        (-28, 4),
        (-27, 0),
        (-13, 4),
        (20, 0),
        (22, 4),
        (35, 0),
    )
    p["reach"] = [
        dict(body=(-9, -20 + s), front=(14, -35 - s, -28, 62), back=(-36, -20, -130, 20), mood="wild", step=s, turn=-7,
             feet=((-34, 0), (-28, 0), (-21, 0), (9, 0), (17, 0), (24, 0)))
        for s in range(2)
    ]  # fmt: skip
    p["snap"] = [
        dict(
            body=(5, -20),
            front=(37, -17, 2, (30, 2)[s]),
            back=(-27, -24, -150, 20),
            mood="wild",
            step=s,
            turn=5,
            feet=run[s],
        )
        for s in range(2)
    ]
    p["blow"] = [
        dict(
            body=(-2, -23 + s), front=(30, -12, 20, 18), back=(-32, -14, 160, 18), mood="wild", step=s, turn=-6, legs=10
        )
        for s in range(2)
    ]
    p["call"] = [
        dict(body=(0, -24 - s % 2), front=(27, -48 - s % 2 * 2, -74, 54 - 30 * (s % 2)), back=(-27,
                                        -46 + s % 2 * 2, -106, 24 + 30 * (s % 2)),
             mood="wild", step=s, legs=7)
        for s in range(4)
    ]  # fmt: skip
    p["roar"] = p["call"]
    p["swing"] = [  # round and round over her head
        dict(body=(-3, -21), front=(18, -46, -80, 12), back=(-33, -22, -120, 20), mood="wild", step=s,
             anchor=(20 + 3 * math.cos(s * 1.57), -62, (4, 100, 176, 80)[s]))
        for s in range(4)
    ]  # fmt: skip
    p["cast"] = [
        dict(
            body=(4, -19), front=(38, -26, -4, 40), back=(-30, -22, -140, 20), mood="wild", step=0, turn=5, anchor=None
        )
    ]
    p["haul"] = [
        dict(
            body=(2, -18),
            front=(37, -18, 4, 4),
            back=(-29, -24, -150, 30),
            mood="wild",
            step=s,
            turn=7,
            anchor=None,
            feet=run[s],
        )
        for s in range(2)
    ]
    p["climb"] = [
        dict(body=(0, -19), front=(31, -24, -38, 20), back=(-31, -24, -142, 20), mood="open", step=s, feet=run[s])
        for s in range(2)
    ]
    p["drop"] = [
        dict(body=(0, -28), front=(27, -12, 62, 56), back=(-27, -12, 118, 50), mood="wild", step=0, legs=13, air=True,
             feet=((-34, 8), (-29, 4), (-15, 2), (15, 2), (29, 4), (34, 8)))
    ]  # fmt: skip
    wriggle = ((0, 6, 2, 5, 1, 6), (5, 1, 6, 1, 6, 2), (2, 5, 0, 6, 3, 0), (6, 0, 4, 2, 5, 3))
    p["tipped"] = [
        dict(body=(0, -24), turn=176 + (4, 8, 4, 0)[s], front=(30, -19 + s % 2 * 2, -60, 30 + 14 * (s % 2)),
             back=(-30, -17, -120, 40 - 14 * (s % 2)),
             mood="hurt", step=s, air=True, anchor=None, legs=6,
             feet=tuple((x, lift) for x, lift in zip((-30, -22, -12, 12, 22, 30), wriggle[s])))
        for s in range(4)
    ]  # fmt: skip
    p["rise"] = [
        dict(body=(0, -26), front=(17, -50, -84, (58, 4)[s]), back=(-17, -48, -96, (54, 4)[s]), mood="wild",
             step=s, legs=13, air=True,
             feet=((-24, 2), (-18, 0), (-9, -4), (9, -4), (18, 0), (24, 2)))
        for s in range(2)
    ]  # fmt: skip
    p["ride"] = [
        dict(
            body=(-2, -21 + s), front=(33, -30, -18, 46), back=(-31, -40 + 2 * s, -116, 34), mood="wild", step=s, turn=6
        )
        for s in range(2)
    ]
    p["dizzy"] = [
        dict(body=((-1, 1, 2, 0)[s], -18 + b), front=(33, -9 + b, 24, 24), back=(-31, -9 + b, 158, 22),
             mood="hurt", step=s,
             turn=(-4, 2, 5, 1)[s], legs=11, anchor=None)
        for s, b in enumerate(breath)
    ]  # fmt: skip
    p["hurt"] = [
        dict(body=(-7, -23), front=(27, -42, -66, 60), back=(-36, -34, -128, 50), mood="hurt", step=1, turn=-14,
             feet=((-34, 0), (-28, 2), (-21, 0), (9, 5), (18, 9), (25, 12)))
    ]  # fmt: skip
    p["defeat"] = [
        dict(
            body=(0, -13 + b),
            front=(30, -7, 20, 20),
            back=(-30, -6, 160, 20),
            mood="hurt",
            step=b,
            legs=12,
            anchor=None,
        )
        for b in (0, 1)
    ]
    p["bow"] = [  # the anchor lies beside her
        dict(body=(0, -18 + 2 * b), front=(20, -14 + b, 150, 6), back=(-20, -13 + b, 30, 6),
             mood="calm" if b else "open", step=b,
             anchor=None, legs=10)
        for b in (0, 1)
    ]  # fmt: skip
    return p


# --- what comes with her -------------------------------------------------------------------
def chain(cv: Canvas) -> None:
    """Two links, 12x6; they repeat along the chain."""
    d = np.hypot((cv.x - 3.5) / 3.4, (cv.y - 3) / 2.3)
    cv.put((d < 1) & (d > 0.45), IRON, 0.75 - 0.08 * cv.y)
    cv.put(cv.box(6, 2.1, 6, 1.8), IRON, 0.6)


def hook(cv: Canvas, turn: int) -> None:
    """The anchor in the air, or (0) as it stands in the floor: 48x48."""
    a = 90 + turn * 45
    r = math.radians(a)
    anchor(cv, 24 - math.cos(r) * 16, 24 - math.sin(r) * 16, a, 1.1)
    cv.rim(NIGHT, 0.5)


def bubble(cv: Canvas, step: int, rage: bool) -> None:
    """20x20; the last picture is where it burst."""
    tone = rgb("8a3060", "e87884", "ffd2b4", "ffffff") if rage else rgb("2c7c98", "74c8cc", "d4f6ec", "ffffff")
    if step == 3:
        for k in range(8):
            b = k / 8 * math.tau
            cv.limb(
                ((10 + math.cos(b) * 6, 10 + math.sin(b) * 6), (10 + math.cos(b) * 9, 10 + math.sin(b) * 9)),
                (1, 0.4),
                tone,
                0.0,
                0.3,
            )
        return
    rx, ry = ((8, 8), (8.6, 7.4), (7.4, 8.6))[step]
    d = np.hypot((cv.x - 10) / rx, (cv.y - 10) / ry)
    cv.put(d < 1, tone, 0.3 + 0.3 * d, alpha=120)
    cv.put((d < 1) & (d > 0.8), tone, 0.68 - 0.03 * (cv.y - 10) - 0.03 * (cv.x - 10))
    cv.flat(cv.disc(6.8, 6.4, 1.9, 1.4), tone[3])
    cv.flat(cv.disc(13.2, 13.8, 1, 0.8), tone[2])


def breaker(cv: Canvas, step: int, water, foam, size: float = 1.0) -> None:
    """The wave she rides, running right, as on a print: a dark back, claws of foam; 112x58.
    With `size` 0.34 the one that runs along the floor: 38x20."""
    h = 58 * size
    px, py = cv.x / size, cv.y / size  # in the great wave's own px
    x0 = 74.0
    dx = px - x0
    top = 58 - 42 * np.exp(-((np.clip(-dx, 0, None) / 34) ** 2)) * np.exp(-((np.clip(dx, 0, None) / 17) ** 2))
    m = (py > top) & (py < 58)
    wide = 8.2 if size == 1 else 15
    cv.put(
        m, water, 0.3 + 0.44 * (((py - top) + 0.4 * dx + step * wide / 4) % wide < wide * 0.36) + 0.14 * (py < top + 3)
    )
    cv.put(m & (py < top + 1.8 / min(1, size * 1.6)), foam, 0.7)
    for k in range(10):
        a = -2.3 + k * 0.32
        x, y = (x0 + 9 + 14 * math.cos(a)) * size, (29 + 13 * math.sin(a)) * size
        r = (4.6 - 0.26 * k) * size
        cv.put(cv.disc(x, y, max(r, 1.0), max(r * 0.9, 0.9)), foam, 0.75 - 0.07 * (cv.y - y) / size)
        reach = (6 + 1.6 * ((k + step) % 2)) * size
        cv.limb(((x, y), (x + reach, y + 3 * size), (x + reach - 0.8 * size, y + 8 * size)),
                (2.1 * size, 1.4 * size, 0.4 * size), foam, 0.0, 0.1)  # fmt: skip
    for k in range(9 if size == 1 else 4):
        x, y = (x0 + 16 + (k * 9 + step * 4) % 20) * size, (8 + (k * 7 + step * 3) % 22) * size
        cv.put(cv.disc(x, y, 1, 1), foam, 0.9)
    for k in range(18):  # it boils along its foot
        r = (4 + 1.4 * ((k + step) % 2)) * size
        cv.put(cv.disc((k * 6.6 + step) * size, h - 0.6, r * 1.1, r), foam, 0.5 + 0.3 * ((k + step) % 2))


def spout(cv: Canvas, step: int, water, foam) -> None:
    """What she throws up when she breaks through the surface; 64x72."""
    high, wide = ((34, 15), (60, 17), (66, 20), (44, 24))[step]
    up = np.clip((72 - cv.y) / high, 0, 1.2)
    half = wide * (1.25 - 0.95 * up + 0.5 * np.clip(up - 0.72, 0, 1) * 2.2)
    sway = np.sin(up * 5 + step) * 1.6
    m = (np.abs(cv.x - 32 - sway) < half) & (up < 1)
    run = (cv.x - 32 - sway) / np.maximum(half, 1)
    cv.put(m, water[1:], 0.5 - 0.3 * run + 0.3 * (np.sin(run * 9 + np.floor(up * 5) * 0.7) > 0.45))
    cv.put(m & (np.abs(run) > 0.84), foam, 0.5)
    for k in range(9):  # its head falls apart to both sides
        t = k / 8 * 2 - 1
        x, y, r = 32 + t * wide * 1.15, 74 - high * (1 - 0.3 * t * t) + 2 * ((k * 5 + step) % 3), 4.6 - 1.3 * abs(t)
        cv.put(cv.disc(x, y, r, r * 0.92), foam, 0.78 - 0.07 * (cv.y - y))
        cv.limb(((x, y), (x + t * 5, y + 6 + step)), (1.8, 0.3), foam, 0.0, 0.1)
    for k in range(12):
        a = math.pi * (0.1 + 0.8 * k / 11)
        far = (0.45 + 0.13 * (k * 7 % 5)) * high * 0.72 + step * 3
        cv.put(cv.disc(32 + math.cos(a) * far * 0.72, 66 - math.sin(a) * far, 1.1, 1.3), foam, 0.9)
    for k in range(9):
        r = 3.2 + (k * 5 + step) % 3
        cv.put(cv.disc(6 + k * 6.5, 71, r + 1, r), foam, 0.5 + 0.25 * ((k + step) % 2))


def boil(cv: Canvas, step: int, foam) -> None:
    """Where she will come up: the water boils; 48x14, its foot on the surface."""
    for k in range(9):
        x = 5 + k * 4.8
        r = 1.6 + 1.5 * ((k * 5 + step * 3) % 4) / 3
        up = ((k * 3 + step * 2) % 5) * 1.2
        cv.put(cv.disc(x, 12 - up, r, r), foam, 0.5 + 0.12 * r)


def surface(cv: Canvas, step: int, water, foam) -> None:
    """The tide's surface, a tile of 64x8."""
    a = (cv.x / 64 + step / 8) * math.tau
    y = 3.2 + 1.3 * np.sin(a * 2) + 0.7 * np.sin(a * 3 + 1)
    cv.put((cv.y > y - 1.1) & (cv.y < y + 0.5), foam, 0.8)
    cv.put((cv.y >= y + 0.5) & (cv.y < y + 1.6), water, 0.9)


def montage(path: str) -> None:
    rows = [n for n in poses() if n != "roar"]
    out = Image.new("RGB", (8 * W * 2, (len(rows) // 2 + 2) * H * 2 + 40), (74, 122, 132))
    for n, name in enumerate(rows):
        folder = os.path.join(HIGH, "entities/boss/tide_warden", name)
        for i in range(min(4, len(os.listdir(folder)))):
            img = Image.open(os.path.join(folder, f"{i}.png"))
            out.paste(img, ((n % 2 * 4 + i) * W * 2, n // 2 * H * 2), img)
    x, y = 0, ((len(rows) + 1) // 2) * H * 2
    shown = ("tide_warden_rage/roar/0", "tide_warden_free/bow/0", "hook/0", "hook/3", "chain_iron/0", "bubble/0",
             "bubble/1", "bubble/3",
             "bubble_rage/0", "breaker/0", "breaker/1", "breaker_rage/0", "surge/0", "surge_rage/1", "spout/0",
             "spout/1", "spout/2", "boil/0", "surface/0")  # fmt: skip
    for name in shown:
        img = Image.open(os.path.join(HIGH, "entities/boss", name + ".png"))
        out.paste(img, (x, y), img)
        x += img.width + 6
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
                save(f"entities/boss/{look}/{name}/{i}.png", W, H, lambda cv, p=pose, k=parts: crab(cv, p, k))
    save("entities/boss/chain_iron/0.png", 12, 6, chain)
    for i in range(8):
        save(f"entities/boss/hook/{i}.png", 48, 48, lambda cv, k=i: hook(cv, k))
    for tail, water, foam in (("", WATER, FOAM), ("_rage", DUSK, FOAM_DUSK)):
        for i in range(4):
            save(f"entities/boss/bubble{tail}/{i}.png", 20, 20, lambda cv, k=i, r=bool(tail): bubble(cv, k, r))
            save(f"entities/boss/breaker{tail}/{i}.png", 112, 58, lambda cv, k=i, w=water, f=foam: breaker(cv, k, w, f))
            save(
                f"entities/boss/surge{tail}/{i}.png",
                38,
                20,
                lambda cv, k=i, w=water, f=foam: breaker(cv, k, w, f, 0.34),
            )
            save(f"entities/boss/spout{tail}/{i}.png", 64, 72, lambda cv, k=i, w=water, f=foam: spout(cv, k, w, f))
            save(f"entities/boss/boil{tail}/{i}.png", 48, 14, lambda cv, k=i, f=foam: boil(cv, k, f))
        for i in range(8):
            save(f"entities/boss/surface{tail}/{i}.png", 64, 8, lambda cv, k=i, w=water, f=foam: surface(cv, k, w, f))
    if args.preview:
        montage(args.preview)
    print("the Tidebound is drawn")


if __name__ == "__main__":
    main()
