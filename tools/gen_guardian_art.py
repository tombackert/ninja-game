"""1x and 2x HD pixel art for the Chapter 2-6 guardians (scripts/guardians.py).

Uses `tools/art_canvas.py` so every guardian shares the game's unified 5-6 tone
hue-shifted ramps, top-down lighting, dark silhouettes, and crisp 1x + 2x HD
density. Every guardian wears the Red Clan's paper seal on its brow until
defeated (`defeat` / `bow`).

Frames are 96x76 game px (192x152 at 2x HD), facing right, feet on `GROUND = 76`
and hitbox centered at `CX = 48`.

Usage:
    python tools/gen_guardian_art.py [--preview /path/to/montage.png]
"""

from __future__ import annotations

import argparse
import math
import os
import shutil
import sys
from typing import Callable, Dict, List, Tuple

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.guardian_base import GUARDIAN_POSES  # noqa: E402
from tools.art_canvas import HIGH, LOW, NIGHT, Canvas, noise, rgb, save  # noqa: E402

W, H = 96, 76
CX, GROUND = W / 2, H

# Shared Red Clan seal paper + crimson ink
SEAL_PAPER = rgb("b8b0b8", "dcd6d4", "f6f2ea", "ffffff")
SEAL_RED = (212, 42, 48)

# RockWarden (The Stonebound — Ch 2 Underground)
ROCK = rgb("141728", "242a44", "3a4262", "586488", "8494b6")
ROCK_FAR = rgb("0d101d", "1a1e34", "2a304a", "404a68")
CRYSTAL = rgb("185886", "2898c8", "58d4f4", "b4f4ff", "ffffff")
CRYSTAL_RAGE = rgb("4e1c86", "8838d8", "c06eff", "eab8ff", "ffffff")

# FireWarden (The Ember Keeper — Ch 3 Volcano)
CHAR = rgb("1a1118", "2e1c24", "4a2e34", "6e484a", "9c6c68")
CHAR_FAR = rgb("120b10", "22141a", "362228", "503438")
BRONZE = rgb("5c361a", "945a24", "ce8c36", "f2c262", "fff0a8")
FLAME = rgb("9e1c20", "dc4224", "f8862e", "ffd05c", "fff8c4")
FLAME_RAGE = rgb("b81628", "f43c2c", "ff8642", "ffe484", "ffffff")

# TideWarden (The Tidebound — Ch 4 Sea)
DEEP_BLUE = rgb("0c2238", "163e5c", "246888", "449eb8", "88d8e6")
DEEP_FAR = rgb("081626", "102a40", "1a4660", "2c6a84")
FOAM = rgb("429eb4", "7ad2dc", "baf4f4", "ecffff", "ffffff")
FOAM_RAGE = rgb("225ca8", "44a4ec", "8ce2ff", "d8f8ff", "ffffff")
CORAL = rgb("5e2836", "984248", "d06858", "f49c7c", "ffd2b2")
VERDIGRIS = rgb("1c4a4a", "2e746c", "4ea894", "86d8bc", "c8f4df")

# KingWarden (The Stone King — Ch 5 Desert)
SANDSTONE = rgb("4a2e1c", "7a4e2c", "ae7642", "d8a464", "f4cf92")
SAND_FAR = rgb("321e12", "54361e", "7a522e", "9e7244")
ROYAL_GOLD = rgb("744818", "b07424", "e6ae3a", "ffdc6e", "fff6be")
LAPIS = rgb("14244c", "223e7a", "3662aa", "5e92d4", "9ec6f2")
MANTLE = rgb("561c24", "882a2e", "be443c", "e67058")
MANTLE_RAGE = rgb("7a181e", "c22c28", "f25c34", "ff9c54")

# BeaconWarden (The Lamplighter — Ch 6 Ancient Mars)
MARS_STONE = rgb("341b1e", "562d2c", "80463c", "b06a56", "dca082")
MARS_FAR = rgb("241214", "3c1e1e", "5a302a", "7e483c")
BRASS = rgb("583820", "8c5e2c", "c68e42", "ecc26c", "fff0b2")
LENS = rgb("c45424", "f49434", "ffd86e", "fff8c8", "ffffff")
LENS_RAGE = rgb("a81828", "ee3838", "ff865c", "ffe09a", "ffffff")


def joint(a: Tuple[float, float], c: Tuple[float, float], bend: float) -> Tuple[float, float]:
    mx, my = (a[0] + c[0]) / 2, (a[1] + c[1]) / 2
    dx, dy = c[0] - a[0], c[1] - a[1]
    n = math.hypot(dx, dy) or 1.0
    return mx - dy / n * bend, my + dx / n * bend


def draw_seal(cv: Canvas, x: float, y: float, angle: float = 0.0, scale: float = 1.0) -> None:
    """The Red Clan's paper talisman (ofuda) stuck to a guardian's brow."""
    a = math.radians(angle)
    ux, uy = math.cos(a), math.sin(a)
    nx, ny = -uy, ux
    w, h = 2.0 * scale, 5.2 * scale
    pts = [
        (x - ux * w - nx * h * 0.35, y - uy * w - ny * h * 0.35),
        (x + ux * w - nx * h * 0.35, y + uy * w - ny * h * 0.35),
        (x + ux * w + nx * h, y + uy * w + ny * h),
        (x - ux * w + nx * h, y - uy * w + ny * h),
    ]
    cv.put(cv.poly(pts), SEAL_PAPER, 0.85, 0.4)
    # Asymmetric calligraphic crimson talisman mark (top roof stroke + diagonal sweep + dot)
    cv.limb(
        [
            (x - ux * 1.1 * scale + nx * h * 0.05, y - uy * 1.1 * scale + ny * h * 0.05),
            (x + ux * 1.2 * scale + nx * h * 0.12, y + uy * 1.2 * scale + ny * h * 0.12),
        ],
        (0.55 * scale, 0.55 * scale),
        [SEAL_RED],
        0.0,
    )
    cv.limb(
        [
            (x + ux * 0.5 * scale + nx * h * 0.25, y + uy * 0.5 * scale + ny * h * 0.25),
            (x - ux * 0.6 * scale + nx * h * 0.78, y - uy * 0.6 * scale + ny * h * 0.78),
        ],
        (0.6 * scale, 0.45 * scale),
        [SEAL_RED],
        0.0,
    )
    cv.flat(cv.disc(x + ux * 0.6 * scale + nx * h * 0.72, y + uy * 0.6 * scale + ny * h * 0.72, 0.55 * scale), SEAL_RED)


def _base_poses() -> Dict[str, List[dict]]:
    """Shared readable silhouette motion dictionary for all 5 guardians."""
    return {
        "guard": [
            {
                "hip": (0, -14),
                "chest": (0, -25),
                "head": (1, -33),
                "lfoot": (-8, 0),
                "rfoot": (8, 0),
                "lhand": (-13, -18),
                "rhand": (13, -18),
                "weapon": -88,
                "sealed": True,
                "eyes": False,
            },
            {
                "hip": (0, -13.5),
                "chest": (0, -24.5),
                "head": (1, -32.5),
                "lfoot": (-8, 0),
                "rfoot": (8, 0),
                "lhand": (-13, -17.5),
                "rhand": (13, -17.5),
                "weapon": -88,
                "sealed": True,
                "eyes": False,
            },
        ],
        "idle": [
            {
                "hip": (0, -15),
                "chest": (1, -26),
                "head": (2, -35),
                "lfoot": (-9, 0),
                "rfoot": (9, 0),
                "lhand": (-14, -20),
                "rhand": (15, -21),
                "weapon": -72,
                "sealed": True,
                "eyes": True,
            },
            {
                "hip": (0, -14),
                "chest": (1, -25),
                "head": (2, -34),
                "lfoot": (-9, 0),
                "rfoot": (9, 0),
                "lhand": (-14, -19),
                "rhand": (15, -20),
                "weapon": -68,
                "sealed": True,
                "eyes": True,
            },
        ],
        "roar": [
            {
                "hip": (-1, -15),
                "chest": (-2, -27),
                "head": (-1, -37),
                "lfoot": (-11, 0),
                "rfoot": (11, 0),
                "lhand": (-20, -32),
                "rhand": (20, -33),
                "weapon": -105,
                "sealed": True,
                "eyes": True,
                "aura": True,
            },
            {
                "hip": (-1, -16),
                "chest": (-2, -28),
                "head": (-1, -38),
                "lfoot": (-12, 0),
                "rfoot": (12, 0),
                "lhand": (-22, -34),
                "rhand": (22, -35),
                "weapon": -98,
                "sealed": True,
                "eyes": True,
                "aura": True,
            },
        ],
        "windup": [
            {
                "hip": (-3, -12),
                "chest": (-4, -22),
                "head": (-2, -30),
                "lfoot": (-12, 0),
                "rfoot": (10, 0),
                "lhand": (-18, -26),
                "rhand": (-12, -33),
                "weapon": -142,
                "sealed": True,
                "eyes": True,
                "aura": True,
            },
            {
                "hip": (-5, -11),
                "chest": (-6, -21),
                "head": (-3, -29),
                "lfoot": (-13, 0),
                "rfoot": (11, 0),
                "lhand": (-20, -28),
                "rhand": (-14, -35),
                "weapon": -152,
                "sealed": True,
                "eyes": True,
                "aura": True,
            },
        ],
        "attack": [
            {
                "hip": (4, -14),
                "chest": (7, -24),
                "head": (9, -32),
                "lfoot": (-11, 0),
                "rfoot": (13, 0),
                "lhand": (-10, -22),
                "rhand": (22, -16),
                "weapon": 12,
                "sealed": True,
                "eyes": True,
            },
            {
                "hip": (3, -13),
                "chest": (6, -23),
                "head": (8, -31),
                "lfoot": (-11, 0),
                "rfoot": (13, 0),
                "lhand": (-11, -20),
                "rhand": (21, -12),
                "weapon": 24,
                "sealed": True,
                "eyes": True,
            },
        ],
        "special": [
            {
                "hip": (0, -15),
                "chest": (0, -27),
                "head": (1, -36),
                "lfoot": (-10, 0),
                "rfoot": (10, 0),
                "lhand": (-16, -34),
                "rhand": (16, -35),
                "weapon": -90,
                "sealed": True,
                "eyes": True,
                "aura": True,
            },
            {
                "hip": (1, -15),
                "chest": (2, -27),
                "head": (3, -36),
                "lfoot": (-10, 0),
                "rfoot": (10, 0),
                "lhand": (-14, -36),
                "rhand": (18, -37),
                "weapon": -84,
                "sealed": True,
                "eyes": True,
                "aura": True,
            },
        ],
        "leap": [
            {
                "hip": (0, -20),
                "chest": (1, -31),
                "head": (2, -40),
                "lfoot": (-7, -6),
                "rfoot": (8, -4),
                "lhand": (-16, -32),
                "rhand": (16, -36),
                "weapon": -102,
                "sealed": True,
                "eyes": True,
            },
            {
                "hip": (1, -18),
                "chest": (3, -29),
                "head": (4, -37),
                "lfoot": (-9, -3),
                "rfoot": (9, -6),
                "lhand": (-14, -26),
                "rhand": (18, -22),
                "weapon": 30,
                "sealed": True,
                "eyes": True,
            },
        ],
        "rush": [
            {
                "hip": (4, -14),
                "chest": (9, -22),
                "head": (12, -29),
                "lfoot": (-14, -2),
                "rfoot": (10, 0),
                "lhand": (-16, -18),
                "rhand": (22, -20),
                "weapon": 4,
                "sealed": True,
                "eyes": True,
                "roll": 0,
            },
            {
                "hip": (4, -13),
                "chest": (10, -21),
                "head": (13, -28),
                "lfoot": (-10, 0),
                "rfoot": (14, -2),
                "lhand": (-14, -20),
                "rhand": (24, -19),
                "weapon": 8,
                "sealed": True,
                "eyes": True,
                "roll": 1,
            },
        ],
        "dazed": [
            {
                "hip": (-2, -11),
                "chest": (-3, -20),
                "head": (2, -26),
                "lfoot": (-10, 0),
                "rfoot": (9, 0),
                "lhand": (-12, -10),
                "rhand": (14, -10),
                "weapon": 42,
                "sealed": True,
                "eyes": False,
            },
            {
                "hip": (-2, -10.5),
                "chest": (-2, -19.5),
                "head": (4, -25.5),
                "lfoot": (-10, 0),
                "rfoot": (9, 0),
                "lhand": (-11, -9.5),
                "rhand": (15, -9.5),
                "weapon": 46,
                "sealed": True,
                "eyes": False,
            },
        ],
        "hurt": [
            {
                "hip": (-4, -15),
                "chest": (-7, -25),
                "head": (-9, -34),
                "lfoot": (-8, 0),
                "rfoot": (9, -3),
                "lhand": (-18, -28),
                "rhand": (12, -30),
                "weapon": -125,
                "sealed": True,
                "eyes": True,
            },
        ],
        "defeat": [
            {
                "hip": (-1, -9),
                "chest": (2, -18),
                "head": (6, -24),
                "lfoot": (-9, 0),
                "rfoot": (8, 0),
                "lhand": (-10, -8),
                "rhand": (12, -4),
                "weapon": 52,
                "sealed": False,
                "eyes": False,
            },
            {
                "hip": (0, -8),
                "chest": (3, -17),
                "head": (7, -22),
                "lfoot": (-9, 0),
                "rfoot": (8, 0),
                "lhand": (-9, -7),
                "rhand": (13, -3),
                "weapon": 58,
                "sealed": False,
                "eyes": False,
            },
        ],
        "bow": [
            {
                "hip": (0, -14),
                "chest": (4, -23),
                "head": (9, -28),
                "lfoot": (-8, 0),
                "rfoot": (8, 0),
                "lhand": (-8, -14),
                "rhand": (12, -14),
                "weapon": -88,
                "sealed": False,
                "eyes": True,
            },
            {
                "hip": (0, -13.5),
                "chest": (4.5, -22.5),
                "head": (9.5, -27.5),
                "lfoot": (-8, 0),
                "rfoot": (8, 0),
                "lhand": (-8, -13.5),
                "rhand": (12, -13.5),
                "weapon": -88,
                "sealed": False,
                "eyes": True,
            },
        ],
    }


def _at(p: Tuple[float, float]) -> Tuple[float, float]:
    return CX + p[0], GROUND + p[1]


# ---------------------------------------------------------------------------
# 1. RockWarden (The Stonebound — Ch 2 Underground)
# ---------------------------------------------------------------------------
def draw_rock_warden(cv: Canvas, pose: dict, rage: bool = False) -> None:
    crys = CRYSTAL_RAGE if rage else CRYSTAL
    # Special rolling-boulder form during `rush`!
    if "roll" in pose:
        cx, cy = CX + 2, GROUND - 17
        r = 16.5
        ang = pose["roll"] * 0.9
        d = np.hypot(cv.x - cx, cv.y - cy)
        a = np.arctan2(cv.y - cy, cv.x - cx) + ang
        bump = 1.6 * np.sin(a * 6) + 0.9 * np.cos(a * 3)
        body = d <= r + bump
        facets = noise(np.floor((cv.x - cx) / 5), np.floor((cv.y - cy) / 5), 14)
        cv.put(body, ROCK, 0.25 + 0.5 * facets - 0.18 * (cv.y - cy) / r, 0.55)
        for i in range(6):
            sa = ang + i * math.tau / 6
            px, py = cx + math.cos(sa) * 14, cy + math.sin(sa) * 14
            tx, ty = cx + math.cos(sa) * 21, cy + math.sin(sa) * 21
            cv.limb([(px, py), (tx, ty)], (3.2, 0.6), crys, 0.35, 0.15)
        cv.ball(cx, cy, 4.5, 4.5, crys, 0.2, 0.15)
        cv.rim(NIGHT)
        return

    hip, chest, head = _at(pose["hip"]), _at(pose["chest"]), _at(pose["head"])
    lf, rf = _at(pose["lfoot"]), _at(pose["rfoot"])
    lh, rh = _at(pose["lhand"]), _at(pose["rhand"])

    # Heavy faceted legs
    for foot, ramp in ((lf, ROCK_FAR), (rf, ROCK)):
        kn = joint(hip, foot, 2.5)
        cv.limb([hip, kn, foot], (5.4, 5.0, 5.8), ramp, 0.55)

    # Back arm + boulder fist
    elb_l = joint(chest, lh, -3.0)
    cv.limb([chest, elb_l, lh], (4.8, 4.6, 5.8), ROCK_FAR, 0.55)

    # Massive craggy torso with glowing crystal core
    torso = cv.poly(
        [
            (chest[0] - 14, chest[1] - 7),
            (chest[0] + 14, chest[1] - 7),
            (hip[0] + 10, hip[1] + 4),
            (hip[0] - 10, hip[1] + 4),
        ]
    )
    facets = noise(np.floor(cv.x / 5), np.floor(cv.y / 5), 7)
    cv.put(torso, ROCK, 0.32 + 0.45 * facets - 0.015 * (cv.y - chest[1]), 0.6)
    # Crystal core vein in chest
    core = cv.poly(
        [
            (chest[0], chest[1] - 3),
            (chest[0] + 5, chest[1] + 3),
            (chest[0], chest[1] + 9),
            (chest[0] - 5, chest[1] + 3),
        ]
    )
    cv.put(core, crys, 0.65 + (0.2 if rage else 0.0), 0.35)

    # Crystal spire shoulders
    for side in (-1, 1):
        sx, sy = chest[0] + side * 12, chest[1] - 6
        cv.limb([(sx, sy + 2), (sx + side * 6, sy - 9)], (4.2, 0.8), crys, 0.4, 0.1)
        cv.limb([(sx - side * 2, sy + 1), (sx + side * 1, sy - 11)], (3.0, 0.5), crys, 0.35, 0.2)

    # Carved monolith head + glowing eyes + seal
    cv.ball(head[0], head[1], 7.5, 6.8, ROCK, 0.55)
    if pose["eyes"]:
        for ox in (1.5, 5.0):
            cv.flat(cv.disc(head[0] + ox, head[1] - 0.5, 1.4), crys[4])
    if pose["sealed"]:
        draw_seal(cv, head[0] + 2.5, head[1] - 5.5, angle=-8)

    # Front boulder arm + massive fist
    elb_r = joint(chest, rh, 3.0)
    cv.limb([(chest[0] + 8, chest[1] - 2), elb_r, rh], (5.0, 5.2, 6.6), ROCK, 0.55)
    cv.limb([(rh[0] + 2, rh[1] - 2), (rh[0] + 6, rh[1] - 6)], (2.2, 0.5), crys, 0.3, 0.2)
    cv.rim(NIGHT)


# ---------------------------------------------------------------------------
# 2. FireWarden (The Ember Keeper — Ch 3 Volcano)
# ---------------------------------------------------------------------------
def draw_fire_warden(cv: Canvas, pose: dict, rage: bool = False) -> None:
    fl = FLAME_RAGE if rage else FLAME
    hip, chest, head = _at(pose["hip"]), _at(pose["chest"]), _at(pose["head"])
    lf, rf = _at(pose["lfoot"]), _at(pose["rfoot"])
    lh, rh = _at(pose["lhand"]), _at(pose["rhand"])

    # Blazing mane of fire streaming behind head/shoulders
    for i in range(6):
        ang = math.radians(-155 + i * 24)
        len_f = 12 + (i % 3) * 4 + (3 if rage else 0)
        pts = [
            (head[0] - 2, head[1] - 2),
            (head[0] + math.cos(ang) * len_f * 0.55, head[1] + math.sin(ang) * len_f * 0.55 - 2),
            (head[0] + math.cos(ang) * len_f, head[1] + math.sin(ang) * len_f - 4),
        ]
        cv.limb(pts, (3.4, 2.2, 0.5), fl, 0.35, 0.1)

    # Legs in charred iron greaves
    for foot, ramp in ((lf, CHAR_FAR), (rf, CHAR)):
        kn = joint(hip, foot, 3.0)
        cv.limb([hip, kn, foot], (4.2, 3.8, 3.5), ramp, 0.5)
        cv.ball(kn[0], kn[1], 2.8, 2.8, BRONZE, 0.4)

    # Back arm
    elb_l = joint(chest, lh, -2.5)
    cv.limb([chest, elb_l, lh], (3.6, 3.2, 3.0), CHAR_FAR, 0.5)

    # Tall volcanic lamellar torso + molten bronze chest plates
    torso = cv.poly(
        [
            (chest[0] - 10, chest[1] - 6),
            (chest[0] + 10, chest[1] - 6),
            (hip[0] + 8, hip[1] + 5),
            (hip[0] - 8, hip[1] + 5),
        ]
    )
    cv.put(torso, CHAR, 0.45 - 0.015 * (cv.y - chest[1]), 0.55)
    cv.limb([(chest[0] - 8, chest[1] - 4), (chest[0] + 8, chest[1] - 4)], (2.2, 2.2), BRONZE, 0.45)
    cv.limb([(hip[0] - 7, hip[1] + 1), (hip[0] + 7, hip[1] + 1)], (2.4, 2.4), fl, 0.35, 0.1)

    # Horned bronze furnace mask + blazing eyes + seal
    cv.ball(head[0], head[1], 6.4, 6.8, BRONZE, 0.5)
    for side in (-1, 1):
        cv.limb([(head[0] + side * 4, head[1] - 5), (head[0] + side * 10, head[1] - 13)], (2.3, 0.5), BRONZE, 0.45)
    if pose["eyes"]:
        for ox in (0.5, 3.8):
            cv.flat(cv.disc(head[0] + ox, head[1] - 0.5, 1.3), fl[4])
    if pose["sealed"]:
        draw_seal(cv, head[0] + 2.0, head[1] - 5.2, angle=-6)

    # Front arm + sweeping volcanic halberd
    elb_r = joint(chest, rh, 3.0)
    cv.limb([(chest[0] + 5, chest[1] - 2), elb_r, rh], (3.8, 3.4, 3.2), CHAR, 0.5)
    ang = math.radians(pose["weapon"])
    ux, uy = math.cos(ang), math.sin(ang)
    nx, ny = -uy, ux
    p0 = (rh[0] - ux * 10, rh[1] - uy * 10)
    p1 = (rh[0] + ux * 24, rh[1] + uy * 24)
    cv.limb([p0, p1], (1.5, 1.5), BRONZE, 0.45)
    # Curved blazing axe-blade head
    blade_pts = [
        (rh[0] + ux * 16, rh[1] + uy * 16),
        (rh[0] + ux * 25 + nx * 7, rh[1] + uy * 25 + ny * 7),
        (rh[0] + ux * 29 + nx * 2, rh[1] + uy * 29 + ny * 2),
        (rh[0] + ux * 22 - nx * 2, rh[1] + uy * 22 - ny * 2),
    ]
    cv.put(cv.poly(blade_pts), fl, 0.65 + (0.2 if rage else 0.0), 0.35)
    cv.rim(NIGHT)


# ---------------------------------------------------------------------------
# 3. TideWarden (The Tidebound — Ch 4 Sea)
# ---------------------------------------------------------------------------
def draw_tide_warden(cv: Canvas, pose: dict, rage: bool = False) -> None:
    foam = FOAM_RAGE if rage else FOAM
    hip, chest, head = _at(pose["hip"]), _at(pose["chest"]), _at(pose["head"])
    lf, rf = _at(pose["lfoot"]), _at(pose["rfoot"])
    lh, rh = _at(pose["lhand"]), _at(pose["rhand"])

    # Swirling cresting wave cloak streaming behind
    cloak_pts = [
        (chest[0] - 4, chest[1] - 6),
        (chest[0] - 18, chest[1] - 1),
        (chest[0] - 23, hip[1] + 2),
        (hip[0] - 15, GROUND - 2),
        (hip[0] + 10, GROUND - 1),
        (chest[0] + 8, chest[1] + 2),
    ]
    wave_t = 0.42 + 0.18 * np.sin((cv.y - chest[1]) * 0.35 + (cv.x - chest[0]) * 0.2)
    cv.put(cv.poly(cloak_pts), DEEP_BLUE, wave_t, 0.45)
    # Foaming crest rim curling along cloak edge
    cv.limb(
        [
            (chest[0] - 17, chest[1] - 1),
            (chest[0] - 22, hip[1] + 2),
            (hip[0] - 15, GROUND - 3),
            (hip[0] + 8, GROUND - 2),
        ],
        (1.6, 2.5, 2.6, 1.8),
        foam,
        0.3,
        0.15,
    )

    # Flowing water-legs / base
    for foot, ramp in ((lf, DEEP_FAR), (rf, DEEP_BLUE)):
        kn = joint(hip, foot, 2.0)
        cv.limb([hip, kn, foot], (4.2, 3.8, 3.6), ramp, 0.45)

    # Back arm
    elb_l = joint(chest, lh, -2.5)
    cv.limb([chest, elb_l, lh], (3.4, 3.0, 2.8), DEEP_FAR, 0.45)

    # Coral & verdigris chest armor over watery torso
    torso = cv.poly(
        [
            (chest[0] - 10, chest[1] - 6),
            (chest[0] + 10, chest[1] - 6),
            (hip[0] + 7, hip[1] + 4),
            (hip[0] - 7, hip[1] + 4),
        ]
    )
    cv.put(torso, VERDIGRIS, 0.52 - 0.015 * (cv.y - chest[1]), 0.5)
    for side in (-1, 1):
        cv.ball(chest[0] + side * 9, chest[1] - 4, 4.2, 3.6, CORAL, 0.45)

    # Head with coral crown + luminous pearl eyes + seal
    cv.ball(head[0], head[1], 6.0, 6.2, DEEP_BLUE, 0.45)
    for side, h_off in ((-1, -11), (0, -13), (1, -11)):
        cv.limb([(head[0] + side * 4, head[1] - 4), (head[0] + side * 7, head[1] + h_off)], (2.1, 0.5), CORAL, 0.4)
    if pose["eyes"]:
        for ox in (0.6, 3.8):
            cv.flat(cv.disc(head[0] + ox, head[1] - 0.5, 1.4), foam[4])
    if pose["sealed"]:
        draw_seal(cv, head[0] + 1.8, head[1] - 5.0, angle=-5)

    # Front arm + ornate bronze tide-trident
    elb_r = joint(chest, rh, 2.5)
    cv.limb([(chest[0] + 5, chest[1] - 2), elb_r, rh], (3.6, 3.2, 3.0), DEEP_BLUE, 0.45)
    ang = math.radians(pose["weapon"])
    ux, uy = math.cos(ang), math.sin(ang)
    nx, ny = -uy, ux
    p0 = (rh[0] - ux * 10, rh[1] - uy * 10)
    p1 = (rh[0] + ux * 24, rh[1] + uy * 24)
    cv.limb([p0, p1], (1.4, 1.4), VERDIGRIS, 0.45)
    # Three-pronged trident head
    fork = (rh[0] + ux * 18, rh[1] + uy * 18)
    cv.limb([(fork[0] - nx * 5, fork[1] - ny * 5), (fork[0] + nx * 5, fork[1] + ny * 5)], (1.3, 1.3), BRONZE, 0.4)
    for across, ext in ((-4.8, 25), (0.0, 29), (4.8, 25)):
        base = (fork[0] + nx * across, fork[1] + ny * across)
        tip = (rh[0] + ux * ext + nx * across * 0.8, rh[1] + uy * ext + ny * across * 0.8)
        cv.limb([base, tip], (1.4, 0.4), foam if rage else BRONZE, 0.35, 0.15)
    cv.rim(NIGHT)


# ---------------------------------------------------------------------------
# 4. KingWarden (The Stone King — Ch 5 Desert of Kings)
# ---------------------------------------------------------------------------
def draw_king_warden(cv: Canvas, pose: dict, rage: bool = False) -> None:
    mantle = MANTLE_RAGE if rage else MANTLE
    hip, chest, head = _at(pose["hip"]), _at(pose["chest"]), _at(pose["head"])
    lf, rf = _at(pose["lfoot"]), _at(pose["rfoot"])
    lh, rh = _at(pose["lhand"]), _at(pose["rhand"])

    # Royal desert mantle draped behind broad sandstone shoulders
    cape = cv.poly(
        [
            (chest[0] - 11, chest[1] - 6),
            (chest[0] - 18, GROUND - 2),
            (hip[0] + 10, GROUND - 2),
            (chest[0] + 9, chest[1] - 3),
        ]
    )
    cv.put(cape, mantle, 0.45 + 0.12 * np.sin((cv.x - chest[0]) * 0.35), 0.45)

    # Tall carved sandstone legs + gilded sandals
    for foot, ramp in ((lf, SAND_FAR), (rf, SANDSTONE)):
        kn = joint(hip, foot, 2.0)
        cv.limb([hip, kn, foot], (4.5, 4.2, 4.4), ramp, 0.5)
        cv.limb([(foot[0] - 3, foot[1] - 2), (foot[0] + 4, foot[1] - 2)], (1.6, 1.6), ROYAL_GOLD, 0.4)

    # Back arm
    elb_l = joint(chest, lh, -2.5)
    cv.limb([chest, elb_l, lh], (3.8, 3.5, 3.4), SAND_FAR, 0.5)

    # Sandstone torso with lapis-and-gold royal pectoral collar
    torso = cv.poly(
        [
            (chest[0] - 11, chest[1] - 7),
            (chest[0] + 11, chest[1] - 7),
            (hip[0] + 9, hip[1] + 5),
            (hip[0] - 9, hip[1] + 5),
        ]
    )
    cv.put(torso, SANDSTONE, 0.52 - 0.014 * (cv.y - chest[1]), 0.55)
    collar = cv.poly(
        [
            (chest[0] - 11, chest[1] - 6),
            (chest[0] + 11, chest[1] - 6),
            (chest[0] + 7, chest[1] + 2),
            (chest[0] - 7, chest[1] + 2),
        ]
    )
    cv.put(collar, LAPIS, 0.58, 0.45)
    cv.limb([(chest[0] - 10, chest[1] - 6), (chest[0] + 10, chest[1] - 6)], (1.8, 1.8), ROYAL_GOLD, 0.45)
    cv.limb([(chest[0] - 7, chest[1] + 1), (chest[0] + 7, chest[1] + 1)], (1.6, 1.6), ROYAL_GOLD, 0.45)

    # Carved pharaoh head + tall fluted golden crown + solar eyes + seal
    cv.ball(head[0], head[1], 6.4, 6.8, SANDSTONE, 0.5)
    crown = cv.poly(
        [
            (head[0] - 6.5, head[1] - 4),
            (head[0] - 8.5, head[1] - 15),
            (head[0] + 8.5, head[1] - 15),
            (head[0] + 6.5, head[1] - 4),
        ]
    )
    cv.put(crown, ROYAL_GOLD, 0.6 + 0.16 * np.cos((cv.x - head[0]) * 0.9), 0.5)
    cv.ball(head[0], head[1] - 15, 3.6, 3.6, LENS_RAGE if rage else ROYAL_GOLD, 0.35, 0.15)
    if pose["eyes"]:
        for ox in (0.8, 4.0):
            cv.flat(cv.disc(head[0] + ox, head[1] - 0.5, 1.4), (255, 246, 168) if not rage else (255, 198, 118))
    if pose["sealed"]:
        draw_seal(cv, head[0] + 2.0, head[1] - 5.5, angle=-4)

    # Front arm + gilded sun-disc scepter
    elb_r = joint(chest, rh, 2.5)
    cv.limb([(chest[0] + 6, chest[1] - 2), elb_r, rh], (4.0, 3.6, 3.6), SANDSTONE, 0.5)
    ang = math.radians(pose["weapon"])
    ux, uy = math.cos(ang), math.sin(ang)
    p0 = (rh[0] - ux * 10, rh[1] - uy * 10)
    p1 = (rh[0] + ux * 24, rh[1] + uy * 24)
    cv.limb([p0, p1], (1.7, 1.7), ROYAL_GOLD, 0.45)
    cv.ball(p1[0], p1[1], 4.6, 4.6, LENS_RAGE if rage else ROYAL_GOLD, 0.35, 0.2)
    cv.flat(cv.disc(p1[0], p1[1], 2.0), (255, 252, 224))
    cv.rim(NIGHT)


# ---------------------------------------------------------------------------
# 5. BeaconWarden (The Lamplighter — Ch 6 Ancient Mars)
# ---------------------------------------------------------------------------
def draw_beacon_warden(cv: Canvas, pose: dict, rage: bool = False) -> None:
    lens = LENS_RAGE if rage else LENS
    hip, chest, head = _at(pose["hip"]), _at(pose["chest"]), _at(pose["head"])
    lf, rf = _at(pose["lfoot"]), _at(pose["rfoot"])
    lh, rh = _at(pose["lhand"]), _at(pose["rhand"])

    # Floating concentric brass astrolabe halo ring behind shoulders
    ring_c = (chest[0], chest[1] - 4)
    d = np.hypot(cv.x - ring_c[0], cv.y - ring_c[1])
    halo = (d >= 12.5) & (d <= 15.0)
    cv.put(halo, BRASS, 0.55 + 0.2 * np.cos(np.arctan2(cv.y - ring_c[1], cv.x - ring_c[0]) * 2), 0.45)

    # Jointed ancient stone-and-brass legs
    for foot, ramp in ((lf, MARS_FAR), (rf, MARS_STONE)):
        kn = joint(hip, foot, 2.5)
        cv.limb([hip, kn, foot], (3.4, 3.0, 3.2), ramp, 0.5)
        cv.ball(kn[0], kn[1], 2.6, 2.6, BRASS, 0.45)

    # Back arm
    elb_l = joint(chest, lh, -2.5)
    cv.limb([chest, elb_l, lh], (3.0, 2.8, 3.0), MARS_FAR, 0.5)
    cv.ball(elb_l[0], elb_l[1], 2.4, 2.4, BRASS, 0.45)

    # Ancient monolithic stone torso framed in worn brass ribs
    torso = cv.poly(
        [
            (chest[0] - 9, chest[1] - 6),
            (chest[0] + 9, chest[1] - 6),
            (hip[0] + 6, hip[1] + 5),
            (hip[0] - 6, hip[1] + 5),
        ]
    )
    cv.put(torso, MARS_STONE, 0.48 - 0.014 * (cv.y - chest[1]), 0.55)
    cv.limb([(chest[0] - 8, chest[1] - 2), (chest[0] + 8, chest[1] - 2)], (1.6, 1.6), BRASS, 0.45)
    cv.ball(chest[0], chest[1] + 3, 3.6, 3.6, lens, 0.3, 0.2)

    # Domed lighthouse head with single calm luminous cyclopean lens + seal
    cv.ball(head[0], head[1] - 1, 7.2, 7.8, MARS_STONE, 0.5)
    cv.limb([(head[0] - 7, head[1] - 5), (head[0] + 7, head[1] - 5)], (1.6, 1.6), BRASS, 0.45)
    cv.ball(head[0] + 2.5, head[1] - 0.5, 4.0, 4.0, BRASS, 0.45)
    if pose["eyes"]:
        cv.ball(head[0] + 2.8, head[1] - 0.5, 2.7, 2.7, lens, 0.25, 0.25)
        cv.flat(cv.disc(head[0] + 3.2, head[1] - 0.8, 1.1), (255, 254, 240))
    if pose["sealed"]:
        draw_seal(cv, head[0] + 1.5, head[1] - 6.8, angle=-7)

    # Front jointed arm + glowing beacon ignition staff
    elb_r = joint(chest, rh, 2.5)
    cv.limb([(chest[0] + 5, chest[1] - 2), elb_r, rh], (3.2, 3.0, 3.0), MARS_STONE, 0.5)
    cv.ball(elb_r[0], elb_r[1], 2.4, 2.4, BRASS, 0.45)
    ang = math.radians(pose["weapon"])
    ux, uy = math.cos(ang), math.sin(ang)
    p0 = (rh[0] - ux * 9, rh[1] - uy * 9)
    p1 = (rh[0] + ux * 23, rh[1] + uy * 23)
    cv.limb([p0, p1], (1.5, 1.5), BRASS, 0.45)
    # Lantern cage at staff tip
    cv.ball(p1[0], p1[1], 4.8, 4.8, BRASS, 0.4)
    cv.ball(p1[0], p1[1], 3.0, 3.0, lens, 0.2, 0.25)
    cv.rim(NIGHT)


DRAWERS: Dict[str, Callable[[Canvas, dict, bool], None]] = {
    "rock_warden": draw_rock_warden,
    "fire_warden": draw_fire_warden,
    "tide_warden": draw_tide_warden,
    "king_warden": draw_king_warden,
    "beacon_warden": draw_beacon_warden,
}


def generate(preview: str | None = None) -> None:
    poses = _base_poses()
    tiles: List[Image.Image] = []
    for kind, drawer in DRAWERS.items():
        for rage, suffix in ((False, ""), (True, "_rage")):
            look = f"{kind}{suffix}"
            for root in (LOW, HIGH):
                folder = os.path.join(root, "entities/boss", look)
                if os.path.isdir(folder):
                    shutil.rmtree(folder)
            for pose_name in GUARDIAN_POSES:
                frames = poses[pose_name]
                for idx, p in enumerate(frames):
                    rel = f"entities/boss/{look}/{pose_name}/{idx}.png"
                    save(rel, W, H, lambda cv, d=drawer, pp=p, r=rage: d(cv, pp, r))
                    if preview and idx == 0 and pose_name in ("guard", "idle", "windup", "attack", "rush", "defeat"):
                        tiles.append(Image.open(os.path.join(HIGH, rel)))
    if preview and tiles:
        cols = 6
        rows = (len(tiles) + cols - 1) // cols
        cw, ch = W * 2, H * 2
        sheet = Image.new("RGBA", (cols * cw, rows * ch), (20, 22, 34, 255))
        for i, im in enumerate(tiles):
            sheet.paste(im, ((i % cols) * cw, (i // cols) * ch), im)
        os.makedirs(os.path.dirname(os.path.abspath(preview)), exist_ok=True)
        sheet.save(preview)
    print(f"generated {len(DRAWERS) * 2 * sum(len(v) for v in poses.values())} frames (1x + 2x HD)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="optional path to write a 2x HD montage preview")
    args = ap.parse_args()
    generate(args.preview)


if __name__ == "__main__":
    main()
