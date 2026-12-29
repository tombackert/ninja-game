"""Pixel art of the Red Shadow, the Chapter 7 RL guardian (scripts/deep_warden.py).

One of the Red Clan who waits before the deepest gate of his own will — no
seal, no blood, dignified clan warrior silhouette. Uses the same 1x/2x
`tools/art_canvas.py` pipeline as `tools/gen_boss_art.py`.

Frames are 48x40 game px (96x80 at 2x HD), facing right, feet on the bottom
row (`GROUND = 40`) and hitbox centered at `CX = 24`.

`deep_warden` is Phases 1 & 2 (dark iron-slate with crimson scarf/headband).
`deep_warden_rage` is Phase 3 (brighter crimson-ember trim & glowing eyes).

Usage:
    python tools/gen_deep_boss_art.py [--preview /path/to/montage.png]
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

W, H = 48, 40
CX, GROUND = W / 2, H

ARMOR = rgb("090915", "131426", "20233d", "32385e", "4f5b8c")
ARMOR_FAR = rgb("06060f", "0d0e1c", "16182c", "222742", "353e62")
CLOAK = rgb("0c0b1a", "18162e", "262344", "3b3762", "595488")
SCARF = rgb("5c0d20", "961a2e", "d4323c", "f85f52", "ff9c86")
SCARF_RAGE = rgb("8c1222", "ce222f", "f44b3a", "ff8954", "ffd88a")
STEEL = rgb("5e6a88", "92a0be", "cfd8e8", "f0f5fc", "ffffff")
GOLD = rgb("704620", "aa7428", "e0ad48", "fae084")
WRAP = rgb("1e1d30", "32304c", "4c496c", "726e98")
EYE = (255, 112, 102)
EYE_RAGE = (255, 224, 138)


def joint(a, c, bend: float):
    mx, my = (a[0] + c[0]) / 2, (a[1] + c[1]) / 2
    dx, dy = c[0] - a[0], c[1] - a[1]
    n = math.hypot(dx, dy) or 1.0
    return mx - dy / n * bend, my + dx / n * bend


def blade(cv: Canvas, hand, angle_deg: float, length: float = 16.5, glow: bool = False) -> None:
    """Sleek curved katana held at `hand`, pointing `angle_deg` (0 right, -90 up)."""
    a = math.radians(angle_deg)
    ux, uy = math.cos(a), math.sin(a)
    nx, ny = -uy, ux

    def at(along: float, across: float = 0.0):
        return hand[0] + ux * along + nx * across, hand[1] + uy * along + ny * across

    # Wrapped hilt + pommel
    cv.limb((at(-4.6), at(0.6)), (0.9, 0.9), SCARF if not glow else SCARF_RAGE, 0.5)
    cv.ball(*at(-4.9), 0.9, 0.9, GOLD, 0.3)
    # Tsuba guard
    cv.limb((at(0.8, -1.8), at(0.8, 1.8)), (0.65, 0.65), GOLD, 0.5)
    # Slightly curved blade body
    pts = [at(1.2, 0.0), at(length * 0.48, -0.55), at(length * 0.85, -1.25), at(length, -1.6)]
    cv.limb(pts, (0.95, 0.85, 0.62, 0.16), STEEL, 0.45, 0.18 if glow else 0.08)
    if glow and cv.fine:
        cv.blend(cv.disc(*at(length * 0.65, -0.8), 2.5), (255, 130, 96), 0.18)


def scarf_tails(cv: Canvas, neck, wind: float, wave: float, ramp) -> None:
    """Two dramatic flowing Red Clan scarf ends streaming back from the neck."""
    for k, (drop, reach) in enumerate(((0.0, 13.5), (2.2, 10.5))):
        pts = []
        radii = []
        for i in range(7):
            t = i / 6.0
            sx = neck[0] - (1.8 + wind * reach * t)
            sy = neck[1] + 0.2 + drop * t + math.sin(t * 4.8 + wave + k * 1.1) * (1.8 * t) + (1.0 - wind) * 5.0 * t
            pts.append((sx, sy))
            radii.append((1.45 - 0.8 * t) * (0.9 + 0.25 * math.sin(t * math.pi)))
        cv.limb(pts, radii, ramp, 0.35, 0.05 if k == 0 else -0.1)


def warrior(cv: Canvas, pose: dict, rage: bool = False) -> None:
    scarf = SCARF_RAGE if rage else SCARF
    eye = EYE_RAGE if rage else EYE

    def at(p):
        return CX + p[0], GROUND + p[1]

    hip = at(pose["hip"])
    neck = at(pose["neck"])
    head = at(pose["head"])
    f_foot = at(pose["feet"][1])
    b_foot = at(pose["feet"][0])
    f_hand = at(pose["front"])
    b_hand = at(pose["back"])

    # Cloak sweeping behind body (distinct clan warrior silhouette)
    cloak_back = pose.get("cloak", 6.0)
    cloak_pts = [
        (neck[0] - 1.5, neck[1] - 0.5),
        (neck[0] - cloak_back - 3.5, hip[1] + 4.5),
        (hip[0] - cloak_back * 0.5, min(GROUND - 1.5, hip[1] + 8.5)),
        (hip[0] + 1.5, min(GROUND - 2.0, hip[1] + 7.5)),
        (neck[0] + 1.8, neck[1] + 1.0),
    ]
    cv.put(cv.poly(cloak_pts), CLOAK, 0.42 + 0.14 * np.sin((cv.x - hip[0]) * 0.6), 0.35)
    # Crimson trim along bottom hem of cloak
    cv.blend(cv.poly(cloak_pts) & (cv.y > hip[1] + 5.8), scarf[2], 0.65)

    # Flowing Red Clan scarf
    scarf_tails(cv, neck, pose.get("wind", 0.85), pose.get("wave", 0.0), scarf)

    # Far leg + arm
    b_knee = joint(hip, b_foot, pose.get("kb", -1.6))
    cv.limb((hip, b_knee, b_foot), (2.2, 1.75, 1.15), ARMOR_FAR, 0.45)
    cv.ball(b_foot[0] + 0.9, b_foot[1] + 0.1, 1.8, 1.0, ARMOR_FAR, 0.4)

    angle, holder, behind = pose.get("blade", (None, "front", False))
    if angle is not None and behind:
        blade(cv, b_hand if holder == "back" else f_hand, angle, pose.get("blade_len", 16.5), glow=rage)

    b_elb = joint((neck[0] - 1.2, neck[1] + 1.6), b_hand, pose.get("eb", 1.8))
    cv.limb(((neck[0] - 1.2, neck[1] + 1.6), b_elb, b_hand), (1.7, 1.35, 1.05), ARMOR_FAR, 0.45)

    # Torso + armored sash + subtle crimson crest
    cv.limb((neck, hip), (3.6, 3.0), ARMOR, 0.55)
    cv.put(cv.box(hip[0] - 3.3, hip[1] - 1.4, 6.6, 1.7) & (cv.alpha > 0), scarf, 0.68 - 0.15 * (cv.y - hip[1] + 1.4))
    cv.put(cv.box(neck[0] - 3.6, neck[1] + 0.6, 7.2, 1.8), scarf, 0.72, 0.35)
    if cv.fine:
        cv.put(cv.box(neck[0] - 0.7, neck[1] + 2.8, 1.4, 1.4), GOLD, 0.7)

    # Near leg with wrapped shin guard
    f_knee = joint(hip, f_foot, pose.get("kf", -2.0))
    cv.limb((hip, f_knee, f_foot), (2.35, 1.85, 1.2), ARMOR, 0.5)
    shin_top = (f_knee[0] + (f_foot[0] - f_knee[0]) * 0.35, f_knee[1] + (f_foot[1] - f_knee[1]) * 0.35)
    cv.limb((shin_top, f_foot), (1.7, 1.25), WRAP, 0.35)
    cv.ball(f_foot[0] + 1.0, f_foot[1] + 0.1, 1.9, 1.0, ARMOR, 0.45)

    # Head: sharp iron-trimmed dark ninja hood, crimson headband, glowing eye slits (NO seal!)
    hx, hy = head
    cv.ball(hx, hy, 4.1, 4.2, ARMOR, 0.6, -0.05)
    head_m = cv.disc(hx, hy, 4.1, 4.2)
    # Dark inner shadow visor face
    cv.flat(head_m & ((cv.x - hx) > -1.3) & (np.abs(cv.y - (hy + 0.4)) < 1.35), (8, 6, 14))
    # Narrow sharp eyes (shut in guard/bow/defeat for calm dignity)
    if pose.get("eyes", True):
        for ex in (hx + 0.5, hx + 2.5):
            cv.flat(cv.box(ex - 0.55, hy - 0.05, 1.15, 0.75), eye)
    else:
        for ex in (hx + 0.5, hx + 2.5):
            cv.flat(cv.box(ex - 0.55, hy + 0.25, 1.1, 0.45), (120, 74, 86))
    # Red Clan headband band wrapped cleanly across brow
    cv.put(head_m & (np.abs(cv.y - (hy - 1.55)) < 0.95), scarf, 0.80 - 0.28 * (cv.y > hy - 1.3))
    # Small lacquer horn-crest / clan badge on brow (NOT a paper seal!)
    if rage:
        cv.put(cv.poly([(hx + 1.2, hy - 2.4), (hx + 2.0, hy - 5.2), (hx + 2.8, hy - 2.4)]), GOLD, 0.85, 0.3)
    else:
        cv.put(cv.box(hx + 1.2, hy - 2.35, 1.4, 1.2), GOLD, 0.75)

    # Near shoulder guard + arm + blade
    if angle is not None and not behind:
        blade(cv, f_hand if holder == "front" else b_hand, angle, pose.get("blade_len", 16.5), glow=rage)
    sh = (neck[0] + 1.2, neck[1] + 1.8)
    f_elb = joint(sh, f_hand, pose.get("ef", -1.6))
    cv.limb((sh, f_elb, f_hand), (1.85, 1.45, 1.1), ARMOR, 0.5)
    cv.put(cv.box(sh[0] - 2.0, sh[1] - 1.2, 4.0, 2.6), ARMOR, 0.78, 0.35)
    cv.put(cv.box(sh[0] - 1.9, sh[1] + 0.8, 3.8, 0.8), scarf, 0.7)
    cv.ball(f_hand[0], f_hand[1], 1.25, 1.25, WRAP, 0.45)

    # Subtle silver-pearl rim catchlight so dark silhouette pops cleanly against deep walls
    cv.rim((14, 12, 28) if not rage else (64, 16, 26), 0.55)
    top_edge = cv.edge(cv.alpha > 0, 0, -1)
    cv.blend(top_edge, (190, 224, 240) if not rage else (255, 178, 132), 0.22)


def roll_ball(cv: Canvas, frame: int, rage: bool = False) -> None:
    scarf = SCARF_RAGE if rage else SCARF
    cx, cy = CX, GROUND - 8.5
    ang = frame * math.pi * 0.5
    cv.ball(cx, cy, 7.6, 7.6, ARMOR, 0.6)
    cv.ball(cx, cy, 5.2, 5.2, CLOAK, 0.3)
    # Spinning crimson scarf ring
    a = np.arctan2(cv.y - cy, cv.x - cx) - ang
    band = (np.hypot(cv.x - cx, cv.y - cy) <= 7.6) & (np.hypot(cv.x - cx, cv.y - cy) >= 4.2) & (np.sin(a * 2) > 0.25)
    cv.put(band, scarf, 0.75)
    # Glint of blade arc circling roll
    glint = (np.hypot(cv.x - cx, cv.y - cy) <= 9.2) & (np.hypot(cv.x - cx, cv.y - cy) >= 7.6) & (np.cos(a) > 0.4)
    cv.flat(glint, STEEL[3])
    cv.rim(NIGHT, 0.5)


STAND = ((-3.5, -1.0), (3.5, -1.0))


def poses() -> dict:
    p: dict = {}
    p["guard"] = [
        dict(
            hip=(0, -10.5 + b * 0.4),
            neck=(0.2, -18.5 + b * 0.4),
            head=(0.6, -22.8 + b * 0.4),
            feet=STAND,
            back=(-3.0, -11.5),
            front=(2.4, -12.0),
            blade=(
                152,
                "front",
                False,
            ),
            eyes=False,
            wind=0.35,
            wave=b * 0.9,
            cloak=4.5,
        )
        for b in (0, 1)
    ]
    p["idle"] = [
        dict(
            hip=(0, -10.5 + b * 0.6),
            neck=(0.6, -18.5 + b * 0.6),
            head=(1.1, -22.8 + b * 0.6),
            feet=STAND,
            back=(-4.4, -12.0 + b * 0.5),
            front=(4.6, -12.6 + b * 0.4),
            blade=(-24 + a, "front", False),
            wind=0.75,
            wave=i * 0.9,
            cloak=5.5,
        )
        for i, (b, a) in enumerate(((0, 0), (0, 2), (1, 3), (1, 1)))
    ]
    p["run"] = [
        dict(
            hip=(0.6, -9.8 + b),
            neck=(3.4, -17.2 + b),
            head=(4.8, -21.2 + b),
            feet=ft,
            back=(-4.0, -12.5 + b),
            front=(5.8, -11.8 + b),
            blade=(162, "front", False),
            wind=1.0,
            wave=i * 1.1,
            cloak=9.5,
        )
        for i, (ft, b) in enumerate(
            (
                (((-6.8, -1.8), (6.4, -1.2)), 0.0),
                (((-2.8, -1.0), (2.6, -2.0)), 0.8),
                (((6.2, -1.8), (-6.6, -1.2)), 0.0),
                (((2.4, -1.0), (-2.6, -2.0)), 0.8),
            )
        )
    ]
    p["jump"] = [
        dict(
            hip=(0, -12.0),
            neck=(2.0, -19.5),
            head=(3.0, -23.6),
            feet=((-4.6, -4.5), (3.8, -6.4)),
            back=(-4.8, -15.0),
            front=(5.2, -16.2),
            blade=(-135, "back", True),
            wind=0.95,
            wave=0.4,
            cloak=8.5,
        )
    ]
    p["fall"] = [
        dict(
            hip=(0, -12.0),
            neck=(1.4, -19.8),
            head=(2.4, -23.8),
            feet=((-5.0, -3.5), (4.6, -2.5)),
            back=(-5.2, -20.5),
            front=(5.6, -15.0),
            blade=(138, "front", False),
            wind=0.75,
            wave=1.2,
            cloak=7.5,
        )
    ]
    p["dash"] = [
        dict(
            hip=(1.0, -9.2),
            neck=(6.0, -14.2),
            head=(8.6, -16.8),
            feet=((-9.4, -2.5), (-3.0, -1.8)),
            back=(-5.6, -11.6),
            front=(9.6, -12.6),
            blade=(
                174,
                "front",
                False,
            ),
            blade_len=19.0,
            wind=1.15,
            wave=i * 1.4,
            cloak=12.0,
        )
        for i in (0, 1)
    ]
    p["windup"] = [
        dict(
            hip=(-1.0, -9.8 + b * 0.4),
            neck=(-2.0, -17.6 + b * 0.4),
            head=(-1.4, -21.8 + b * 0.4),
            feet=((-5.2, -1.0), (4.8, -1.0)),
            back=(-7.4, -14.0),
            front=(-5.2, -20.5 - b * 0.6),
            blade=(-152, "front", False),
            wind=0.9,
            wave=b * 1.1,
            cloak=7.5,
        )
        for b in (0, 1)
    ]
    p["slash"] = [
        dict(
            hip=(1.6, -9.8),
            neck=(4.4, -17.0),
            head=(5.8, -20.8),
            feet=((-6.0, -1.0), (5.8, -1.0)),
            back=(-5.4, -13.0),
            front=(9.2, -13.8 + i * 2.0),
            blade=(-6 + i * 24, "front", False),
            blade_len=19.5,
            wind=1.0,
            wave=i * 1.2,
            cloak=9.0,
        )
        for i in (0, 1)
    ]
    p["air_slash"] = [
        dict(
            hip=(1.0, -11.6),
            neck=(3.8, -18.8),
            head=(5.2, -22.6),
            feet=((-5.4, -4.8), (4.4, -3.2)),
            back=(-5.2, -17.0),
            front=(8.4, -14.0),
            blade=(32, "front", False),
            blade_len=19.5,
            wind=1.05,
            wave=0.8,
            cloak=9.5,
        )
    ]
    p["throw"] = [
        dict(
            hip=(-1.2, -10.2),
            neck=(-1.6, -18.0),
            head=(-0.8, -22.2),
            feet=((-5.0, -1.0), (4.6, -1.0)),
            back=(-6.0, -13.0),
            front=(-4.2, -19.2),
            blade=(130, "back", True),
            wind=0.85,
            wave=0.0,
            cloak=6.5,
        ),
        dict(
            hip=(1.2, -10.0),
            neck=(3.4, -17.6),
            head=(4.6, -21.6),
            feet=((-5.2, -1.0), (5.2, -1.0)),
            back=(-5.4, -13.4),
            front=(9.4, -16.8),
            blade=(130, "back", True),
            wind=0.95,
            wave=1.0,
            cloak=8.0,
        ),
    ]
    p["hurt"] = [
        dict(
            hip=(-2.0, -10.0),
            neck=(-3.8, -17.8),
            head=(-4.6, -21.8),
            feet=((-5.6, -1.0), (4.2, -2.0)),
            back=(-8.2, -15.6),
            front=(4.4, -18.6),
            blade=(-45, "back", True),
            wind=1.05,
            wave=0.5,
            cloak=8.5,
        )
    ]
    p["phase"] = [
        dict(
            hip=(0, -8.8 + b * 0.4),
            neck=(1.2, -16.4 + b * 0.4),
            head=(2.0, -20.6 + b * 0.4),
            feet=((-5.8, -1.0), (5.0, -1.0)),
            back=(-5.6, -11.4),
            front=(4.6, -11.6),
            blade=(86, "front", False),
            wind=1.1,
            wave=b * 1.4,
            cloak=8.5,
        )
        for b in (0, 1)
    ]
    p["defeat"] = [
        dict(
            hip=(-0.6, -6.4 + b * 0.3),
            neck=(1.2, -14.2 + b * 0.3),
            head=(2.4, -18.0 + b * 0.3),
            feet=((-5.6, -1.0), (3.8, -1.0)),
            back=(-4.6, -6.0),
            front=(4.6, -5.6),
            blade=(90, "front", False),
            eyes=False,
            wind=0.45,
            wave=b * 0.8,
            cloak=5.5,
        )
        for b in (0, 1)
    ]
    p["fall_back"] = [
        dict(
            hip=(-1.0 - i * 1.4, -9.8 - i * 1.0),
            neck=(-3.8 - i * 2.2, -16.4 - i * 0.8),
            head=(-5.2 - i * 2.8, -20.2 - i * 0.6),
            feet=((-4.6, -2.0), (3.6, -1.4 - i * 1.8)),
            back=(-8.6, -13.0),
            front=(3.6, -14.0),
            blade=(-28, "front", False),
            eyes=False,
            wind=0.9,
            wave=i * 1.2,
            cloak=8.0,
        )
        for i in (0, 1)
    ]
    p["bow"] = [
        dict(
            hip=(-0.8, -9.6 + b * 0.3),
            neck=(2.0, -16.8 + b * 0.3),
            head=(4.2, -20.0 + b * 0.3),
            feet=STAND,
            back=(-3.0, -10.8),
            front=(3.6, -9.6),
            blade=(152, "front", False),
            eyes=False,
            wind=0.35,
            wave=b * 0.7,
            cloak=4.5,
        )
        for b in (0, 1)
    ]
    return p


def montage(path: str, rows: list) -> None:
    out = Image.new("RGB", (6 * (W + 2) * 2, len(rows) * (H + 2) * 2), (22, 64, 92))
    for y, row in enumerate(rows):
        x = 0
        for root, rel in row:
            img = Image.open(os.path.join(root, rel))
            out.paste(img, (x, y * (H + 2) * 2 + (H * 2 - img.height)), img)
            x += img.width + 4
    out.save(path)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="write a 2x montage of every frame")
    args = ap.parse_args()
    for root in (LOW, HIGH):
        for look in ("deep_warden", "deep_warden_rage"):
            shutil.rmtree(os.path.join(root, "entities", "boss", look), ignore_errors=True)
    rows = []
    count = 0
    for name, frames in poses().items():
        row = []
        for look in ("deep_warden", "deep_warden_rage"):
            for i, pose in enumerate(frames):
                rel = f"entities/boss/{look}/{name}/{i}.png"
                save(rel, W, H, lambda cv, p=pose, r=look.endswith("rage"): warrior(cv, p, r))
                row.append((HIGH, rel))
                count += 1
        rows.append(row[:6])
    row = []
    for look in ("deep_warden", "deep_warden_rage"):
        for i in range(4):
            rel = f"entities/boss/{look}/roll/{i}.png"
            save(rel, W, H, lambda cv, f=i, r=look.endswith("rage"): roll_ball(cv, f, r))
            if i < 3:
                row.append((HIGH, rel))
            count += 1
    rows.append(row)
    if args.preview:
        montage(args.preview, rows)
    print(f"deep_warden frames: {count}")


if __name__ == "__main__":
    main()
