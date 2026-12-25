"""Characters and animations of the enemy kinds (scripts/enemy_kinds.py).

The gunner is the red one in tools/gen_figures.py (entities/enemy/idle, run). Every
other kind is its own character with its own animations, posed and drawn here with
the same limbs, cloth and light:

    patrol   amber ashigaru: wide straw hat, lacquered armor, upright spear,
             banner on its back.
             idle   banner flutters, glances at the viewer, blinks, taps
                    the spear on the ground (a puff of dust)
             run    an 8-step march, spear swaying forward on each stride
    turret   steel sentry automaton on treads: dome head, one visor lens,
             antenna beacon, hazard stripe.
             idle   the dim lens sweeps the visor, antenna wobbles, beacon
                    blinks, a vent puffs steam now and then
             alert  (player in sight) lens locked on and charging up from
                    dull to white-hot, stripe lights chasing, beacon racing
             shoot  recoil, lens flash, steam bursting from both vents
             run    treads rolling
    chaser   purple oni: horns, wild mane, tiger-skin loincloth, claws.
             idle   asleep: slow deep breaths, snoring mouth, a "z" rising
             alert  (awake but held up) glowing eyes, snarling, claws
                    flexing, steam snorting from its nose, mane bristling
             run    a hunched sprint: claws reaching in turn, mane flowing
    jumper   green frog ninja: bulging eyes, red headband, pale belly.
             idle   timed to its 50 frames on the ground: landing squash,
                    throat puffing, a blink, a tongue flick, then a crouch
                    winding up the next hop
             run    (in the air) one hop, 52 frames: launch stretch, legs
                    trailing, tucked at the top, legs reaching for the
                    landing; played once, holding the landing pose on a
                    longer fall
    thrower  teal hooded ninja: masked face, headband tails, shuriken sash.
             idle   one arm raised for the star (Enemy.render puts it in
                    that hand), tails drifting, blinks
             run    paces with the arm raised, tails streaming
             shoot  the throw: release, follow-through, recover (its 24
                    frames of THROW_PAUSE)

Frames are 20x22 game pixels, as tools/gen_figures.py describes, written at two pixels
per game pixel (data/images_hd) and at one (data/images); the 8x15 hitbox is at (6, 7).
Enemy.update picks run (moving), shoot (just fired), alert (awake) or idle; a kind
without one of them falls back to its idle. game.py loads them with these timings:

    idle  img_dur 6     run   img_dur 4 (jumper: once, no loop)
    alert img_dur 6     shoot img_dur 6, once

Each kind's spawner tile (tiles/spawners/<variant>.png, 6x15, for the
editor) is the hitbox column of its first idle frame.

Usage:
    python tools/gen_enemy_art.py [--preview PATH [--low]] [--only KIND ...]
"""

from __future__ import annotations

import argparse
import math
import os

from gen_figures import (
    BONE,
    HIGH,
    LOW,
    SCARF,
    Canvas,
    Outfit,
    Rig,
    joint,
    ninja,
    polar,
    rgb,
    ribbon,
    sheet,
    stride,
    write,
)
from PIL import Image

TAU = math.tau
SPAWNER_VARIANT = {"patrol": 2, "turret": 3, "chaser": 4, "jumper": 5, "thrower": 6}
STEAM = rgb("8a90ac", "c0c8da", "f0f6fc")
INK = rgb("14101e", "231d32", "39324c", "585070", "8680a0")


def puff(c: Canvas, x: float, y: float, r: float, thin: bool = False) -> None:
    """A small cloud of steam or dust."""
    c.limb([(x - r * 0.5, y), (x + r * 0.6, y - r * 0.3)], [r * 0.8, r], STEAM[:2] if thin else STEAM, contact=0)


def march(i: int, reach: float, lift: float) -> dict:
    """Feet and swing of step `i` of an 8-step cycle."""
    ph = TAU * i / 8
    (nx, ny), ntoe = stride(-ph + 0.4, reach, lift)
    (fx, fy), ftoe = stride(-ph + 0.4 + math.pi, reach, lift)
    return dict(
        near=(18.4 + nx, 41.6 + ny), far=(19.6 + fx, 41.4 + fy), toe=ntoe, far_toe=ftoe,
        bob=1.0 * math.cos(2 * ph + 0.2), swing=math.cos(-ph + 0.4), ph=ph,
    )  # fmt: skip


# --- patrol ------------------------------------------------------------------------

AMBER = rgb("5c2a16", "96501e", "d08428", "f4b83e", "ffe890")
AMBER_FAR = rgb("3c1b12", "5c2a16", "7e4019", "96501e", "b06a22")
STRAW = rgb("6e4a28", "a87838", "dcb060", "f8dc94", "fff6cc")
CLOTH = rgb("241c34", "362c4c", "4e4268", "6e6288", "9890ac")
SHAFT = rgb("4c2a20", "80502e", "b47a44", "dca868")
BLADE = rgb("66718f", "a6b4c8", "e4eef6", "ffffff")

PATROL_HEAD = [
    "................",
    "................",
    "................",
    "...hhhhhhhhhh...",
    "..hhhhhhhhhhhh..",
    ".hhhhhhhhhhhhhh.",
    ".hhhhkkkkkkkkkk.",
    ".rhhksssssssssk.",
    ".rRhsSSEESSSEES.",
    "..RrsSSEESSSEES.",
    "..rRsSSSSSSSSSS.",
    "...RRSSkkkkkSS..",
    "....rRRSSSSSR...",
    "......rRRRRR....",
    "................",
]
PATROL_COLORS = {
    "h": (54, 38, 44), "k": (92, 52, 46), "s": (196, 124, 92), "S": (250, 200, 154), "E": (26, 22, 48),
    "r": (54, 44, 76), "R": (110, 98, 136),
}  # fmt: skip


def patrol_banner(c: Canvas, rig: Rig) -> None:
    foot = rig.body(1.5, -4.8)
    top = (foot[0] - 1.6 - 14 * rig.up[0], 5.0)
    c.limb([foot, top], [0.95, 0.85] if c.scale == 1 else [1.1, 1.1], SHAFT, contact=0.3)
    ph = rig.phase
    for k in range(13):
        x = k / 2
        sway = 0.9 * x / 6 * math.sin(ph - x * 0.7)
        tone = 0.6 + 0.2 * math.cos(ph - x * 0.7)
        edge = [(top[0] - x - 0.8, top[1] + sway), (top[0] - x, top[1] + sway)]
        c.shape([*edge, (top[0] - x, top[1] + 14 + sway), (top[0] - x - 0.8, top[1] + 14 + sway)], AMBER, tone)
        mark = [(px, py + 4.2) for px, py in edge]
        if 1.4 < x < 4.6:
            c.shape([*mark, (top[0] - x, top[1] + 9 + sway), (top[0] - x - 0.8, top[1] + 9 + sway)], CLOTH[:2], 0.3)


def patrol_plates(c: Canvas, rig: Rig) -> None:
    for u in (4.4, 6.6, 8.6):
        c.shape([rig.body(u, -4.9), rig.body(u, 4.9), rig.body(u - 0.8, 4.9), rig.body(u - 0.8, -4.9)], AMBER, 0.12)
    c.limb([rig.body(6.4, 1.6), rig.body(6.4, 1.7)], [1.7, 1.7], CLOTH[:3], contact=0)
    c.limb([rig.body(6.4, 1.6), rig.body(6.4, 1.7)], [0.8, 0.8], AMBER[3:], contact=0)
    for f, tone in ((-3.3, 0.42), (0.0, 0.62), (3.3, 0.52)):
        c.shape(
            [rig.body(0.6, f - 1.7), rig.body(0.6, f + 1.7), rig.body(-3.4, f + 2.0), rig.body(-3.4, f - 2.0)],
            AMBER, tone, (0.03, -0.06), 0.45,
        )  # fmt: skip


def patrol_front(c: Canvas, rig: Rig) -> None:
    # The hat: a wide cone of straw, its rim curving over the eyes
    at = rig.on_head
    c.shape([at(-11.0, -0.6), at(-6.0, -4.6), at(0.8, -9.6), at(7.4, -4.6), at(12.4, -0.6), at(7, 0.8), at(-6, 0.8)],
            STRAW, 0.56, (0.022, -0.05), 0.55)  # fmt: skip
    if c.scale == 1:
        for x in (-6.4, -2.4, 2.8, 7.6):  # the weave runs down from the tip
            c.limb([at(0.8 + (x - 0.8) * 0.3, -6.8), at(x, -0.6)], [0.4, 0.5], STRAW[1:2], contact=0)
    c.limb([at(-10.6, -0.2), at(0.8, 1.1), at(12.0, -0.2)], [0.75, 0.75, 0.75], STRAW[:2], contact=0.3)
    # The spear in the near hand
    x, y = rig.pose["hand"]
    a = math.radians(rig.pose["spear"])
    along = (math.sin(a), -math.cos(a))
    drop = rig.pose.get("lift", 0.0)
    low = (x - along[0] * 11.5, min(43.0, y - along[1] * 11.5) - drop)
    high = (x + along[0] * 19.5, y + along[1] * 19.5 - drop)
    c.limb([low, high], [0.85, 0.85] if c.scale == 1 else [1.3, 1.3], SHAFT, contact=0.4)
    tip = (high[0] + along[0] * 7, high[1] + along[1] * 7)
    c.limb([high, (high[0] + along[0] * 2.6, high[1] + along[1] * 2.6), tip], [0.9, 1.75, 0.3], BLADE, contact=0.45)
    ribbon(c, high, 50 + rig.angle * 0.4, 5.0, 1.2, rig.phase, SCARF[:4], 1.2)
    c.limb([(x, y), (x + 0.6, y + 0.2)], [1.7, 1.6], rgb("a8645c", "d98f74", "ffd6ac"), contact=0.4)
    if rig.pose.get("dust"):
        puff(c, low[0] + 3.4, 42.2, 1.6, rig.pose["dust"] > 1)
        puff(c, low[0] - 3.4, 42.4, 1.4, True)


PATROL = Outfit(
    PATROL_COLORS, PATROL_HEAD,
    ["........", "........", ".hhhhhh.", "hkkkkkk.", "RhSESSE.", ".RSSSSS.", "..RRRR.."],
    eyes={"blink": {8: ".rRhsSSSSSSSSSS.", 9: "..RrsSkkSSSkkS."},
          "glance": {8: ".rRhsSEESSSEESS.", 9: "..RrsSEESSSEESS."}},
    eyes_low={"blink": {4: "RhSkSSk."}, "glance": {4: "RhESSES."}},
    suit=AMBER, suit_far=AMBER_FAR, legs=CLOTH, legs_far=CLOTH[:3], wrap=BONE, wrap_far=BONE[:3],
    boot=CLOTH, boot_far=CLOTH[:3], collar=None, sash=CLOTH, neck=CLOTH, scarf=None,
    back=patrol_banner, chest=patrol_plates, front=patrol_front,
)  # fmt: skip


def patrol(c: Canvas, p: dict) -> None:
    ninja(c, p, PATROL)


def patrol_poses() -> dict:
    idle = []
    for i in range(16):
        t = TAU * i / 16
        breath = 0.5 - 0.5 * math.cos(2 * t)
        idle.append(
            dict(
                hip=(18.6, 33.4 + 0.5 * breath), lean=0.0, near=(16.2, 41.6), far=(21.8, 41.4), tilt=0,
                hand=(30.4, 29.0), far_hand=(22.4, 32.4 + 0.6 * breath), elbow=-1.0, spear=0,
                lift=1.6 if i in (12, 13) else 0.0, dust={14: 1, 15: 2}.get(i, 0), nod=(0, 0.6 * breath),
                tails=(60, 9.0, 1.8, 2 * t), eyes="blink" if i in (3, 10) else "glance" if i in (6, 7, 8) else "open",
            )
        )  # fmt: skip
    run = []
    for i in range(8):
        m = march(i, 6.6, 6.0)
        run.append(
            dict(
                m, hip=(18.4, 32.8 + m["bob"]), lean=7.0, hand=(29.6 + 0.8 * m["swing"], 28.4 + m["bob"]),
                far_hand=(21.0 + 5 * m["swing"], 30.4), spear=10 + 4 * m["swing"], tilt=0,
                tails=(80, 9.0, 2.2, 2 * m["ph"]),
            )
        )  # fmt: skip
    return {"idle": idle, "run": run}


# --- turret ------------------------------------------------------------------------

STEEL = rgb("2c3350", "4c5674", "7c88a4", "b0bcd0", "e8f0f8")
DARK = rgb("12142a", "1e2240", "2f3658", "4a5478", "74809c")
HAZARD = rgb("8a4a1c", "d08a24", "ffc83c", "fff0a0")
LENS = [rgb("5a1c2c", "7a2834"), rgb("8c2434", "c83c40"), rgb("d83c3c", "ff7a54"), rgb("ff6a3c", "ffd070"),
        rgb("ffd070", "ffffff")]  # fmt: skip


def turret(c: Canvas, p: dict) -> None:
    dx, charge, roll = p.get("recoil", 0.0), p.get("charge", 0), p.get("roll", 0)
    # Treads: a dark belt over three wheels
    c.limb([(12.0, 38.6), (28.6, 38.6)], [4.7, 4.7], DARK, contact=0)
    for k in range(12):  # the belt's lugs run round it
        t = ((k + roll / 2) % 12) / 12 * 46.4
        if t < 16.6:
            x, y = 12.0 + t, 34.2
        elif t < 23.2:
            a = (t - 16.6) / 6.6 * math.pi
            x, y = 28.6 + 4.4 * math.sin(a), 38.6 - 4.4 * math.cos(a)
        elif t < 39.8:
            x, y = 28.6 - (t - 23.2), 43.0
        else:
            a = (t - 39.8) / 6.6 * math.pi
            x, y = 12.0 - 4.4 * math.sin(a), 38.6 + 4.4 * math.cos(a)
        c.limb([(x - 0.4, y), (x + 0.4, y)], [0.8, 0.8], STEEL[1:3], contact=0)
    for k, x in enumerate((12.4, 20.3, 28.2)):
        c.limb([(x, 38.6), (x + 0.1, 38.6)], [2.9, 2.9], STEEL, contact=0.5)
        a = TAU * roll / 8 + k
        c.limb([(x + 1.3 * math.cos(a), 38.6 + 1.3 * math.sin(a)), (x - 1.3 * math.cos(a), 38.6 - 1.3 * math.sin(a))],
               [0.5, 0.5], DARK[:2], contact=0)  # fmt: skip
    # Body: a box with a hazard stripe and rivets
    y = p.get("bob", 0.0) if c.scale == 1 else 0.0  # too little to see at one pixel
    body = [
        (11.4 + dx, 23.4 + y),
        (28.0 + dx, 23.4 + y),
        (30.0 + dx, 26 + y),
        (30.0 + dx, 34.6),
        (10.0 + dx, 34.6),
        (10.0 + dx, 26 + y),
    ]
    c.shape(body, STEEL, 0.5, (0.012, -0.045), 0.5)
    c.shape(
        [(10.0 + dx, 29.4 + y), (30.0 + dx, 29.4 + y), (30.0 + dx, 32.6 + y), (10.0 + dx, 32.6 + y)],
        HAZARD,
        0.6,
        (0, -0.08),
    )
    for k in range(6):
        x = 9.6 + dx + k * 4 + (p.get("stripe", 0) % 2) * 2
        cut = [
            (max(10.0 + dx, min(30.0 + dx, px)), py + y)
            for px, py in ((x + 1.8, 29.4), (x + 3.6, 29.4), (x + 1.8, 32.6), (x, 32.6))
        ]
        c.shape(cut, DARK[:2], 0.4)
        if p.get("lit") and k < 5 and (k + p["stripe"]) % 3 == 0:
            c.limb([(x + 3.4, 31.0 + y), (x + 3.5, 31.0 + y)], [1.0, 1.0], HAZARD[3:], contact=0)
    for x in (12.0, 28.0):
        c.limb([(x + dx, 27.0 + y), (x + 0.1 + dx, 27.0 + y)], [0.8, 0.8], STEEL[3:], contact=0.4)
    c.limb([(17.0 + dx, 26.6 + y), (23.0 + dx, 26.6 + y)], [0.8, 0.8], DARK[:2], contact=0)  # the vent
    # Neck and dome
    c.limb([(20.0 + dx, 22.8 + y), (20.6 + dx, 23.4 + y)], [4.6, 4.6], DARK, contact=0.3)
    c.limb([(18.4 + dx, 17.4 + y), (22.0 + dx, 17.4 + y)], [7.4, 7.4], STEEL, contact=0.5)
    c.shape(
        [(10.4 + dx, 20.6 + y), (30.0 + dx, 20.6 + y), (29.0 + dx, 23.4 + y), (11.6 + dx, 23.4 + y)],
        STEEL,
        0.34,
        (0.01, -0.06),
        0.4,
    )
    c.limb([(15.0 + dx, 12.4 + y), (18.0 + dx, 11.4 + y)], [0.9, 0.7], STEEL[4:], contact=0)
    # Visor and lens
    c.limb([(17.6 + dx, 17.2 + y), (27.0 + dx, 17.2 + y)], [2.9, 2.9], DARK[:3], contact=0.35)
    lens, hot = 18.6 + p.get("lens", 1.0) * 7.4 + dx, LENS[charge]
    if charge >= 2:
        c.limb([(lens - 3.0, 17.2 + y), (lens + 2.4, 17.2 + y)], [1.2, 1.2], LENS[charge - 2], contact=0)
    c.limb([(lens, 17.2 + y), (lens + 0.1, 17.2 + y)], [2.1, 2.1], hot[:1], contact=0)
    c.limb([(lens + 0.3, 16.9 + y), (lens + 0.4, 16.9 + y)], [1.2, 1.2], hot[1:], contact=0)
    if charge == 4:  # the flash crosses the whole visor
        c.limb([(16.0 + dx, 17.2 + y), (28.6 + dx, 17.2 + y)], [0.55, 0.55], hot[1:], contact=0)
    # Antenna and beacon
    wob = p.get("wobble", 0.0)
    c.limb(
        [(13.8 + dx, 12.6 + y), (12.4 + dx + wob, 5.4 + y)],
        [0.9, 0.7] if c.scale == 1 else [1.1, 1.1],
        STEEL[1:4],
        contact=0.35,
    )
    lamp = rgb("ff4a40", "ffb8a0") if p.get("beacon") else rgb("5a2030", "7c2c38")
    c.limb([(12.2 + dx + wob, 4.4 + y), (12.3 + dx + wob, 4.4 + y)], [1.6, 1.6], lamp, contact=0.4)
    for x, sy, r, thin in p.get("steam", ()):
        puff(c, x, sy, r, thin)


def turret_poses() -> dict:
    idle = []
    for i in range(16):
        t = TAU * i / 16
        rise = i - 9
        steam = [(8.6 - rise * 0.7, 24 - rise * 3.0, 1.2 + rise * 0.25, rise > 2)] if 1 <= rise <= 4 else ()
        idle.append(
            dict(
                lens=0.5 - 0.5 * math.cos(t), beacon=i in (0, 1, 8, 9), bob=0.4 * math.sin(2 * t),
                wobble=0.9 * math.sin(2 * t), steam=steam,
            )
        )  # fmt: skip
    ramp = [1, 1, 1, 2, 2, 2, 2, 2, 3, 3, 3, 3, 3, 3, 3, 3]
    alert = [
        dict(charge=ramp[i], beacon=i % 2 == 0, wobble=(0, 1, 0, -1)[i % 4] if i >= 8 else 0, stripe=i, lit=True)
        for i in range(16)
    ]
    burst = [
        [(7.6, 24, 2.0, False), (32.4, 23, 2.0, False)],
        [(5.6, 20, 2.3, False), (34.4, 19, 2.3, True), (8.0, 22, 1.4, True)],
        [(4.0, 15.6, 2.0, True), (35.6, 15, 1.8, True)],
        [],
    ]
    shoot = [
        dict(charge=4, beacon=True, wobble=2, recoil=-1.8, lit=True, stripe=0, steam=burst[0]),
        dict(charge=3, beacon=True, wobble=1, recoil=-1.2, lit=True, stripe=1, steam=burst[1]),
        dict(charge=2, wobble=-1, recoil=-0.4, stripe=0, steam=burst[2]),
        dict(charge=1),
    ]
    run = [dict(charge=2, beacon=i % 2 == 0, stripe=i, lit=True, roll=i, bob=0.4 * (i % 2)) for i in range(8)]
    return {"idle": idle, "alert": alert, "shoot": shoot, "run": run}


# --- chaser ------------------------------------------------------------------------

PURPLE = rgb("3a1458", "64248c", "963cc4", "c06ae6", "e8aeff")
PURPLE_FAR = rgb("260c3c", "3a1458", "501c70", "64248c", "78309e")
MANE = rgb("1c0c30", "32164e", "50267a", "7440a4")
TIGER = rgb("7a3a14", "b8681a", "f0a42c", "ffcb58", "ffe8a0")
HORN = rgb("8c6a50", "c8ac80", "f0e0b8", "fffae4")

CHASER_HEAD = [
    "....mMMMMm......",
    "..mMMMLLMMmm....",
    ".mMMLLMMMPPPQ...",
    "mMMLMMMPPPPQQQ..",
    "mMLMMMPPkkPPPkk.",
    "mMMMMPPPAkkPPAkk",
    "mMLMmPPPYYEPPYYE",
    "mMMMmPPPYYYPPYYY",
    "mMMMppPPPPPQnPQn",
    ".mMMpPkkkkkkkkkP",
    ".mMmppkFkTTkFkTk",
    "..mMpPkkTTTTkkk.",
    "...mmpPFkkkkFP..",
    "....mmppppppp...",
    "................",
]
SHUT = {9: ".mMMpPPPPPPPPPPP", 10: ".mMmppkkkkkkkkkk", 11: "..mMpPPFPPPPFPP.", 12: "...mmpPPPPPPPP.."}
CHASER_EYES = {
    "snarl": {},
    "growl": SHUT,
    "sleep": {**SHUT, 4: "mMLMMMPPPPPPPPP.", 5: "mMMMMPPPPPPPPPPP", 6: "mMLMmPPkPPkPkPPk", 7: "mMMMmPPPkkPPPkkP"},
    "snore": {9: ".mMMpPPPPPkkkPPP", 10: ".mMmppPPPkTTTkPP", 11: "..mMpPPFPkkkkFP.", 12: "...mmpPPPPPPPP..",
              4: "mMLMMMPPPPPPPPP.", 5: "mMMMMPPPPPPPPPPP", 6: "mMLMmPPkPPkPkPPk", 7: "mMMMmPPPkkPPPkkP"},
}  # fmt: skip
CHASER_LOW_SHUT = {4: "mMPPPPPP", 5: ".mPkkkkP"}
CHASER_EYES_LOW = {
    "snarl": {}, "growl": CHASER_LOW_SHUT, "sleep": {**CHASER_LOW_SHUT, 3: "MMPkkPkk"},
    "snore": {3: "MMPkkPkk", 4: "mMPPkkPP", 5: ".mPPkkPP"},
}  # fmt: skip


def chaser_mane(c: Canvas, rig: Rig) -> None:
    ph, bristle = rig.phase, rig.pose.get("bristle", 0.0)
    locks = (
        (-4.4, 5.6, 9, -30),
        (-5.6, 3.0, 11, -14),
        (-5.8, -0.5, 11.5, 4),
        (-4.4, -4.0, 10, 22),
        (-1.0, -6.0, 8, 42),
    )
    for k, (x, y, length, turn) in enumerate(locks):
        ribbon(c, rig.on_head(x, y), rig.angle + turn * (1 + bristle * 0.4), length + 2.5 * bristle, 1.5, ph + k * 0.8,
               MANE[: 4 if k % 2 else 3], 2.7)  # fmt: skip
    claws(c, rig.pose["far_hand"], rig.pose.get("far_claw", 40.0), True)


def claws(c: Canvas, hand: tuple, angle: float, far: bool = False) -> None:
    """Three talons spread from the hand, `angle` clockwise from straight down (negative: forward)."""
    for turn in (-34, 0, 34):
        a = polar(hand, angle + turn, 1.2)
        c.limb([a, polar(hand, angle + turn, 4.6)], [1.05, 0.35], HORN[:2] if far else HORN, contact=0.3)


def chaser_hide(c: Canvas, rig: Rig) -> None:
    skirt = [rig.body(1.8, -4.8), rig.body(1.8, 4.8), rig.body(-3.4, 5.2), rig.body(-4.2, 0.4), rig.body(-3.4, -5.4)]
    c.shape(skirt, TIGER, 0.55, (0.05, -0.05), 0.45)
    for f in (-3.2, 0.0, 3.0):
        c.limb([rig.body(0.8, f + 0.6), rig.body(-2.0, f - 0.2)], [0.75, 0.4], INK[:2], contact=0)


def chaser_front(c: Canvas, rig: Rig) -> None:
    for x, way in ((0.4, -1.0), (5.4, 0.8)):
        points = [(x, -4.2), (x + 1.4 * way, -7.4), (x + 1.0 * way + 0.8, -11.6)]
        c.limb([rig.on_head(*q) for q in points], [2.0, 1.6, 0.5], HORN, contact=0.55)
        c.limb([rig.on_head(x - 1.2, -5.2), rig.on_head(x + 1.4, -5.4)], [0.55, 0.55], HORN[:1], contact=0)
    claws(c, rig.pose["hand"], rig.pose.get("claw", -40.0))
    for x, y, r, thin in rig.pose.get("snort", ()):
        puff(c, rig.head[0] + x, rig.head[1] + y, r, thin)
    if "z" in rig.pose:
        x, y, big, tone = rig.pose["z"]
        grid = ["zzzz", "..z.", ".z..", "zzzz"] if big and c.scale == 1 else ["zzz", ".z.", "zzz"]
        before = c.on.copy()
        c.stamp(grid, {"z": rgb("a890d0", "f0e6ff")[tone]}, (x, y), contact=0)
        c.keep |= c.on & ~before


CHASER = Outfit(
    {"m": MANE[0], "M": MANE[1], "L": MANE[3], "p": PURPLE[1], "P": PURPLE[2], "Q": PURPLE[3], "k": (30, 10, 44),
     "n": (74, 28, 104), "A": (255, 214, 64), "Y": (255, 236, 110), "E": (60, 14, 40), "F": (255, 252, 236),
     "T": (238, 134, 160)},
    CHASER_HEAD,
    [".mMMMm..", "mMMPPQP.", "MLMPkPPk", "MMPYkPYk", "mMPPPPPP", ".mkFkFkk", "..pPPP.."],
    eyes=CHASER_EYES, eyes_low=CHASER_EYES_LOW,
    suit=PURPLE, suit_far=PURPLE_FAR, wrap=PURPLE, wrap_far=PURPLE_FAR, boot=PURPLE, boot_far=PURPLE_FAR, hand=PURPLE,
    collar=None, sash=TIGER, neck=PURPLE, scarf=None, back=chaser_mane, chest=chaser_hide, front=chaser_front,
)  # fmt: skip


def chaser(c: Canvas, p: dict) -> None:
    ninja(c, p, CHASER)


def chaser_poses() -> dict:
    idle = []
    for i in range(16):
        breath = 0.5 - 0.5 * math.cos(TAU * i / 16)
        pose = dict(
            hip=(16.6, 34.4 + 0.3 * breath), lean=20 + 5 * breath, near=(14.8, 41.6), far=(22.0, 41.4),
            hand=(24.0, 36.0 + 1.4 * breath), far_hand=(27.0, 35.0 + 1.4 * breath), claw=0.0, far_claw=0.0, elbow=-1.0,
            nod=(0.6, 1.4 + 1.6 * breath), tilt=8 + 5 * breath, tails=(26, 9.0, 1.2, TAU * i / 16),
            eyes="snore" if 5 <= i <= 10 else "sleep",
        )  # fmt: skip
        if 5 <= i <= 12:
            k = i - 5
            pose["z"] = (33.0 + 1.4 * math.sin(k), 15.0 - 1.6 * k, k > 2, 1 if 1 <= k <= 5 else 0)
        idle.append(pose)
    alert = []
    for i in range(16):
        flex, sway = math.sin(TAU * i / 8), math.sin(TAU * i / 16)
        snort = {2: [(9.4, 2.4, 1.1, False)], 3: [(11.0, 1.4, 1.4, False)], 4: [(12.4, 0.2, 1.2, True)]}.get(i, ())
        alert.append(
            dict(
                hip=(16.8, 33.6 + 0.4 * flex), lean=17 + 2 * sway, near=(13.4, 41.6), far=(23.0, 41.4),
                hand=(26.6, 29.4 - 1.6 * flex), far_hand=(29.4, 27.4 + 1.6 * flex), claw=-108 - 18 * flex,
                far_claw=-120,
                nod=(0.4, 0.8), tilt=4, tails=(62, 9.0, 1.6, TAU * i / 4), bristle=0.5 + 0.5 * math.sin(TAU * i / 4),
                eyes="snarl" if i % 8 < 5 else "growl", snort=snort,
            )
        )  # fmt: skip
    run = []
    for i in range(8):
        m = march(i, 8.6, 7.0)
        s = m["swing"]
        run.append(
            dict(
                m, hip=(15.6, 33.4 + m["bob"]), lean=32.0, hand=(21.4 - 7.6 * s, 31.0 - 2.2 * abs(s)),
                far_hand=(24.0 + 7.0 * s, 30.0 - 2.4 * abs(s)), claw=-70 + 50 * s, far_claw=-70 - 40 * s,
                nod=(0.8, 1.6), tilt=6, tails=(88, 10.0, 2.2, 2 * m["ph"]), bristle=0.3, eyes="snarl",
            )
        )  # fmt: skip
    return {"idle": idle, "alert": alert, "run": run}


# --- jumper ------------------------------------------------------------------------

FROG = rgb("124030", "22683a", "46a048", "82cc5c", "ccf49c")
FROG_FAR = rgb("0c2c26", "124030", "1a5434", "22683a", "2e7c40")
BELLY = rgb("8ca064", "c0cc88", "ecf0be", "fffde8")
EYE = rgb("a0b0b8", "e2ecec", "ffffff")


def jumper(c: Canvas, p: dict) -> None:
    """A frog: `at` is the middle of the body, `size` how it is stretched, `knee`s bend by themselves."""
    (x, y), (wide, tall), lean = p["at"], p["size"], math.radians(p.get("lean", 0.0))
    up, fwd = (math.sin(lean), -math.cos(lean)), (math.cos(lean), math.sin(lean))

    def body(u: float, f: float) -> tuple[float, float]:
        return x + up[0] * u + fwd[0] * f, y + up[1] * u + fwd[1] * f

    head = body(tall * 0.5 + 4.2, 1.6)
    hx, hy = head
    angle, wave, phase = p["wind"]
    for turn, length in ((-14, 9.0), (6, 11.0)):
        ribbon(c, (hx - 6.6, hy - 1.4), angle + turn, length, wave, phase + turn, SCARF[: 3 if turn < 0 else 5], 1.35)

    def hind(foot: tuple, near: bool) -> None:
        ramp = FROG if near else FROG_FAR
        hip = body(-tall * 0.3, -1.6 if near else 1.4)
        knee = joint(hip, foot, 7.0, 7.4, 1.0)
        c.limb([hip, knee], [3.7, 2.4], ramp, contact=0.45)
        c.limb([knee, foot], [2.1, 1.3], ramp, contact=0.4)
        toe = math.radians(p.get("toe", 0.0))
        for spread, reach in ((-0.45, 3.6), (0.0, 4.6), (0.4, 3.4)):
            tip = (
                foot[0] + reach * math.cos(toe + spread),
                min(43.4, foot[1] + 0.4 - reach * math.sin(toe + spread * 0.3)),
            )
            c.limb([foot, tip], [1.1, 0.85], ramp, contact=0.2)

    def front(hand: tuple, near: bool) -> None:
        ramp = FROG if near else FROG_FAR
        shoulder = body(tall * 0.3, 1.0 if near else 3.0)
        elbow = joint(shoulder, hand, 4.6, 4.8, -1.0)
        c.limb([shoulder, elbow, hand], [2.0, 1.6, 1.3], ramp, contact=0.45)
        c.limb([hand, (hand[0] + 1.6, hand[1] + 0.5)], [1.4, 1.0], ramp, contact=0.2)

    hind(p["far"], False)
    front(p["far_hand"], False)
    c.limb([body(-tall * 0.4, -0.6), body(tall * 0.4, 0.4)], [wide, wide * 0.94], FROG, contact=0.5)
    c.limb([body(-tall * 0.42, 2.0), body(tall * 0.45, 3.0)], [wide * 0.62, wide * 0.62], BELLY, contact=0)
    for u, f in ((0.1, -4.0), (-0.25, -3.2)):  # spots on the back
        c.limb([body(tall * u, f), body(tall * u, f + 0.1)], [1.1, 1.1], FROG[1:2], contact=0)
    # Head: wide, a pale jaw, the mouth from ear to ear
    c.limb([(hx - 2.6, hy + 0.2), (hx + 4.0, hy + 0.6)], [6.0, 5.4], FROG, contact=0.55)
    puffed = p.get("throat", 0.0)
    jaw = [(hx + 0.4, hy + 4.4 + 0.5 * puffed), (hx + 4.6, hy + 4.2 + 0.7 * puffed)]
    c.limb(jaw, [1.8 + 0.9 * puffed, 1.7 + 1.0 * puffed], BELLY, contact=0)
    c.limb([(hx - 1.4, hy + 1.8), (hx + 3.0, hy + 2.8), (hx + 9.0, hy + 1.8)], [0.6, 0.7, 0.6], FROG[:1], contact=0)
    c.limb([(hx + 7.6, hy - 0.2), (hx + 7.7, hy - 0.2)], [0.5, 0.5], FROG[:1], contact=0)
    if p.get("tongue"):
        c.limb(
            [(hx + 6.4, hy + 2.6), (hx + 9.4, hy + 3.4), (hx + 9.0, hy + 7.0)],
            [1.2, 1.1, 1.3],
            rgb("c04a68", "f07c94"),
            contact=0.4,
        )
    # Headband under the eyes, knotted behind
    c.limb(
        [(hx - 7.6, hy - 1.2), (hx - 2.0, hy - 2.4), (hx + 4.0, hy - 2.4), (hx + 8.4, hy - 1.6)],
        [1.4] * 4,
        SCARF,
        contact=0.4,
    )
    c.limb([(hx - 7.4, hy - 1.4), (hx - 7.0, hy - 1.4)], [1.7, 1.7], SCARF, contact=0.4)
    # Bulging eyes
    eyes = p.get("eyes", "open")
    for ex, r in ((-1.6, 3.5), (5.0, 3.3)):
        c.limb([(hx + ex, hy - 5.0), (hx + ex + 0.1, hy - 5.0)], [r, r], FROG, contact=0.45)
        if eyes == "blink":
            c.limb([(hx + ex - 1.6, hy - 4.4), (hx + ex + 2.4, hy - 4.4)], [0.5, 0.5], FROG[:1], contact=0)
            continue
        c.limb([(hx + ex + 0.5, hy - 5.0), (hx + ex + 0.6, hy - 5.0)], [r - 1.0, r - 1.0], EYE, contact=0)
        size = 0.95 if eyes == "wide" else 1.35
        c.limb([(hx + ex + 1.3, hy - 5.3), (hx + ex + 1.3, hy - 4.5)], [size, size], INK[:1], contact=0)
        if eyes == "squint":
            c.limb([(hx + ex - 1.6, hy - 7.0), (hx + ex + 2.8, hy - 6.4)], [1.3, 1.3], FROG[2:4], contact=0)
    front(p["hand"], True)
    hind(p["near"], True)


def jumper_poses() -> dict:
    def sit(low: float, wind: float, phase: float, **extra) -> dict:
        return dict(
            dict(
                at=(18.0, 32.0 + low), size=(6.4 + 0.25 * low, 7.0 - 0.7 * low), lean=16.0, near=(16.0, 41.8),
                far=(20.4, 41.6), hand=(26.0, 40.8), far_hand=(29.0, 40.6), wind=(wind, 1.8, phase),
            ),
            **extra,
        )  # fmt: skip

    idle = [
        sit(3.4, 140, 0.0, eyes="squint"),  # landing squash
        sit(1.2, 104, 0.8),
        sit(0.0, 72, 1.6, throat=0.6),
        sit(0.0, 66, 2.4, throat=1.4),
        sit(0.2, 60, 3.2, eyes="blink", throat=0.6),
        sit(0.0, 66, 4.0, tongue=True),
        sit(1.4, 72, 4.8),  # winding up
        sit(2.8, 76, 5.6, eyes="squint"),
        sit(3.4, 80, 6.2, eyes="squint"),
    ]

    def air(at, size, lean, near, far, hand, far_hand, wind, i, **extra) -> dict:
        return dict(
            dict(
                at=at, size=size, lean=lean, near=near, far=far, hand=hand, far_hand=far_hand, wind=(wind, 2.4, i * 1.1)
            ),
            **extra,
        )

    run = []
    for i in range(13):
        if i < 2:  # launched: stretched, arms swept back
            pose = air(
                (19.4, 26.0),
                (5.4, 10.0),
                14,
                (12.2, 41.0),
                (16.4, 40.6),
                (12.6, 28.6),
                (15.0, 31.0),
                24,
                i,
                toe=-62,
                eyes="wide",
            )
        elif i < 5:  # legs trailing
            k = i - 2
            pose = air(
                (19.6, 25.6),
                (5.8, 8.6),
                24,
                (9.6 + k * 0.8, 38.6 - k),
                (13.0 + k * 0.8, 40.4 - k),
                (28.0, 24.6 - k),
                (30.0, 27.0 - k),
                48 + 10 * k,
                i,
                toe=-50,
            )
        elif i < 8:  # tucked at the top
            k = i - 5
            pose = air(
                (18.4, 26.4),
                (6.4, 7.2),
                12,
                (18.6, 36.8),
                (22.6, 36.4),
                (28.4, 28.0 + k * 0.5),
                (30.4, 25.8 + k * 0.5),
                80 + 14 * k,
                i,
                toe=-12,
            )
        elif i < 11:  # reaching for the ground
            k = i - 8
            pose = air(
                (18.4, 26.6),
                (6.0, 8.2),
                2,
                (18.8 + k * 0.5, 40.0 + k * 0.4),
                (25.0 + k * 0.5, 39.2 + k * 0.4),
                (10.6, 21.6 - k * 0.4),
                (28.4, 20.4 - k * 0.4),
                128 + 8 * k,
                i,
                toe=14,
                eyes="wide" if k == 2 else "open",
            )
        else:
            pose = air(
                (18.6, 27.2),
                (5.7, 9.0),
                0,
                (18.0, 41.6),
                (23.4, 41.2),
                (9.8, 20.6),
                (28.8, 19.6),
                156,
                i,
                toe=6,
                eyes="wide",
            )
        run.append(pose)
    return {"idle": idle, "run": run}


# --- thrower -----------------------------------------------------------------------

TEAL = rgb("0c3a48", "14646e", "26a0a2", "5cd4c8", "b8f8e4")
TEAL_FAR = rgb("0a2836", "0c3a48", "125058", "14646e", "1a7a80")
NAVY = rgb("121428", "1e223c", "303658", "4a527c", "7078a4")
STAR = rgb("66718f", "b0bccc", "f4faff")

THROWER_HEAD = [
    ".....TTttTT.....",
    "...TTttLLttTT...",
    "..TTttLLLLttTT..",
    ".dTTttttttttttT.",
    ".dTTTTttttttttT.",
    "drrrRRRRRRooooR.",
    "ddrrrRRRRRRRRRRr",
    "dTTdkkkkkkkkkkk.",
    "dTTdkWWEkkWWEkk.",
    "dTTTdkWWkkkWWkk.",
    "dTTTdnnnnnnnnnn.",
    "ddTTdnNNNNNNNnn.",
    ".ddTTdnnnnnnnn..",
    "..dddTTddnnnd...",
    "....ddddddd.....",
]


def thrower_sash(c: Canvas, rig: Rig) -> None:
    """Shuriken hung across the chest."""
    c.limb([rig.body(9.6, 3.4), rig.body(3.0, -3.6)], [1.0, 1.0], NAVY, contact=0.35)
    for t in (0.25, 0.68):
        x, y = rig.body(9.6 - 6.6 * t, 3.4 - 7.0 * t)
        c.limb([(x - 1.5, y), (x + 1.5, y)], [0.6, 0.6], STAR[1:], contact=0.3)
        c.limb([(x, y - 1.5), (x, y + 1.5)], [0.6, 0.6], STAR[1:], contact=0.0)


def thrower_front(c: Canvas, rig: Rig) -> None:
    if rig.pose.get("streak"):  # the star just left the hand
        x, y = rig.pose["hand"]
        for dy, reach in ((-2.4, 5.0), (0.0, 7.0), (2.4, 4.0)):
            c.limb([(x - 1.0, y + dy), (min(39, x + reach), y + dy)], [0.7, 0.3], STAR[2:], contact=0)


THROWER = Outfit(
    {"d": TEAL[0], "T": TEAL[1], "t": TEAL[2], "L": TEAL[3], "r": SCARF[1], "R": SCARF[2], "o": SCARF[3],
     "k": (12, 24, 38), "n": (30, 34, 60), "N": (48, 54, 88), "W": (232, 255, 246), "E": (20, 60, 84)},
    THROWER_HEAD,
    [".TttLT..", "TttttTT.", "drRRRoRr", "dTkWkWk.", "dTnnnnn.", ".dTnnd..", "..ddd..."],
    eyes={"blink": {8: "dTTdkkkkkkkkkkk.", 9: "dTTTdkWWkkkWWkk."}, "glance": {8: "dTTdkEWWkkEWWkk."}},
    eyes_low={"blink": {3: "dTknknk."}},
    suit=TEAL, suit_far=TEAL_FAR, legs=NAVY, legs_far=NAVY[:3], wrap=TEAL, wrap_far=TEAL_FAR, boot=NAVY,
    boot_far=NAVY[:3], hand=NAVY[1:], collar=None, sash=SCARF, neck=TEAL, chest=thrower_sash, front=thrower_front,
)  # fmt: skip


def thrower(c: Canvas, p: dict) -> None:
    ninja(c, p, THROWER)


def thrower_poses() -> dict:
    idle = []
    for i in range(16):
        t = TAU * i / 16
        breath = 0.5 - 0.5 * math.cos(2 * t)
        idle.append(
            dict(
                hip=(18.2, 33.4 + 0.5 * breath), lean=-2.0, near=(15.8, 41.6), far=(22.4, 41.4),
                hand=(30.0, 21.0 + 0.5 * breath), elbow=1.0, far_hand=(24.4, 31.0 + 0.8 * breath), tilt=0,
                tails=(58 + 9 * math.sin(2 * t), 14.0, 2.0, 2 * t), nod=(0, 0.6 * breath),
                eyes="blink" if i in (4, 11) else "glance" if i in (6, 7, 8) else "open",
            )
        )  # fmt: skip
    run = []
    for i in range(8):
        m = march(i, 6.8, 6.0)
        run.append(
            dict(
                m, hip=(17.8, 32.8 + m["bob"]), lean=6.0, hand=(30.0, 21.0 + 0.5 * m["bob"]), elbow=1.0, tilt=0,
                far_hand=(22.6 + 5 * m["swing"], 29.6), tails=(84, 15.0, 2.4, 2 * m["ph"]),
            )
        )  # fmt: skip
    wide = dict(near=(12.6, 41.6), far=(25.6, 41.4), tilt=3)
    shoot = [
        dict(wide, hip=(19.0, 33.8), lean=16, hand=(33.4, 20.6), elbow=1.0, far_hand=(13.0, 30.0),
             tails=(96, 15, 2.4, 0.5), streak=1),
        dict(wide, hip=(19.4, 34.2), lean=21, hand=(33.8, 28.0), far_hand=(11.6, 29.0), tails=(92, 15, 2.4, 1.8)),
        dict(wide, hip=(19.0, 34.0), lean=17, hand=(29.0, 34.4), far_hand=(14.0, 31.0), tails=(78, 14, 2.2, 3.0)),
        dict(near=(15.8, 41.6), far=(22.6, 41.4), hip=(18.4, 33.6), lean=5, hand=(27.6, 28.6),
             far_hand=(23.0, 31.4), tails=(64, 14, 2.0, 4.2)),
    ]  # fmt: skip
    return {"idle": idle, "run": run, "shoot": shoot}


KINDS = {
    "patrol": (patrol, patrol_poses), "turret": (turret, turret_poses), "chaser": (chaser, chaser_poses),
    "jumper": (jumper, jumper_poses), "thrower": (thrower, thrower_poses),
}  # fmt: skip


def frames(kind: str, scale: float) -> dict[str, list[Image.Image]]:
    draw, poses = KINDS[kind]
    out: dict[str, list[Image.Image]] = {}
    for action, steps in poses().items():
        out[action] = []
        for i, pose in enumerate(steps):
            c = Canvas(scale)
            draw(c, dict(pose, anim=action, i=i, n=len(steps)))
            out[action].append(c.image())
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--only", nargs="*", choices=KINDS, default=None)
    ap.add_argument("--preview", default=None, help="write a montage of all frames here instead")
    ap.add_argument("--low", action="store_true", help="preview at one pixel per game pixel")
    args = ap.parse_args()
    if args.preview:
        rows = {f"{k} {a}": f for k in args.only or KINDS for a, f in frames(k, 0.5 if args.low else 1).items()}
        sheet(rows, 6 if args.low else 3).save(args.preview)
        return
    for kind in args.only or KINDS:
        for root, scale in ((HIGH, 1.0), (LOW, 0.5)):
            drawn = frames(kind, scale)
            for action, images in drawn.items():
                for i, image in enumerate(images):
                    # as the gunner's: idle two digits, run one
                    name = f"{i}.png" if action == "run" else f"{i:02d}.png"
                    write(image, root, os.path.join("entities", "enemy", kind, action, name))
            if root == LOW:
                write(drawn["idle"][0].crop((7, 7, 13, 22)), LOW, f"tiles/spawners/{SPAWNER_VARIANT[kind]}.png")


if __name__ == "__main__":
    main()
