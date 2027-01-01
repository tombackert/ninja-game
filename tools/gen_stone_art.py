"""Pixel art of the Stonebound (scripts/guardians/stone.py), drawn like the Gatekeeper.

Living rock that has grown around its gate: a broad back of plates with a crest of
crystal, fists like boulders, a small heavy face under the Red Clan's seal. It
walks on its knuckles, and it rolls. A doll as in tools/gen_boss_art.py: a pose
names where body, head, hands and feet are, and every frame is a line in `poses`.

Frames are 104x76, facing right, the feet on the bottom row and the hitbox's
middle in the middle, at two densities (tools/art_canvas.py).

    rock_warden       the fight's first two phases
    rock_warden_rage   the last: its crystals burn rose
    rock_warden_free   after it: the seal is gone, moss on its back

    spire             a crystal that grows out of the floor: 0-2 it breaks through, 3 it
                      stands, 4 it is cracked (32x48; tools/gen_stone_hall.py paints like this)
    ridge             the wave a blow on the floor sends out (24x18)
    icicle            a crystal that falls from the roof, and its glow on the floor

Usage:
    python tools/gen_stone_art.py [--preview /path/to/montage.png]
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
from tools.gen_boss_art import joint  # noqa: E402
from tools.gen_stone_hall import CRYSTAL, MOSS, ROSE, cluster, crystal  # noqa: E402

W, H = 104, 76
CX, GROUND = W / 2, H
R = 18  # the ball's radius

STONE = rgb("35293c", "5a4a58", "887680", "b6a5a4", "e0d3c6", "fbf4e4")
FAR = mix(STONE, (44, 34, 62), 0.36)
BELLY = rgb("2c2236", "473a4c", "6a5a68", "8e7e86", "b4a5a6")
INK = (18, 10, 30)
PAPER = rgb("b8a890", "e4d8c0", "fff8e6")
SEAL = (206, 36, 48)

LOOKS = {
    "rock_warden": dict(glow=CRYSTAL, eye=(226, 190, 255), seal=True, moss=False),
    "rock_warden_rage": dict(glow=ROSE, eye=(255, 214, 120), seal=True, moss=False),
    "rock_warden_free": dict(glow=rgb("1c5068", "2c8c9c", "5cd0c8", "a8f4dc", "f0fff8"), eye=(214, 255, 240),
                             seal=False, moss=True),
}  # fmt: skip


def boulder(cv: Canvas, x: float, y: float, rx: float, ry: float, ramp, seed: int, cell: float = 6.0, turn: float = 0.0,
            contact: float = 0.6) -> np.ndarray:  # fmt: skip
    """A rock: a few flat facets (they turn with `turn`), lit as a whole from above."""
    dx, dy = cv.x - x, cv.y - y
    c, s = math.cos(turn), math.sin(turn)
    u, v = dx * c + dy * s, -dx * s + dy * c
    gx, gy = np.floor(u / cell), np.floor(v / cell)
    best, second, ids = np.full(u.shape, 1e9), np.full(u.shape, 1e9), np.zeros(u.shape)
    mx, my = np.zeros(u.shape), np.zeros(u.shape)
    for j in (-1, 0, 1):
        for i in (-1, 0, 1):
            px = (gx + i + 0.15 + 0.7 * noise(gx + i, gy + j, seed)) * cell
            py = (gy + j + 0.15 + 0.7 * noise(gx + i, gy + j, seed + 1)) * cell
            d = np.hypot(u - px, v - py)
            near = d < best
            second = np.where(near, best, np.minimum(second, d))
            ids = np.where(near, noise(gx + i, gy + j, seed + 2), ids)
            mx, my = np.where(near, px, mx), np.where(near, py, my)
            best = np.where(near, d, best)
    # A facet takes the light of the place its middle has on the ball
    fx, fy = (mx * c - my * s) / rx, (mx * s + my * c) / ry
    lit = 0.5 + 0.5 * (fx * 0.36 - fy * 0.93) + 0.16 * (ids - 0.5)
    a = np.arctan2(v / ry, u / rx)
    rough = 1 + 0.035 * np.sin(a * 5 + seed) + 0.025 * np.sin(a * 9 + seed * 2)
    m = (dx / rx) ** 2 + (dy / ry) ** 2 <= rough**2
    cv.put(m, ramp, lit, contact)
    cv.blend(m & (second - best < (0.75 if cv.fine else 0.9)), NIGHT, 0.34)
    return m


def fist(cv: Canvas, x: float, y: float, size: float, ramp, seed: int) -> None:
    boulder(cv, x, y, size * 1.12, size, ramp, seed, size * 0.95)
    if cv.fine:
        for k in (-0.5, 0.0, 0.5):  # knuckles
            cv.blend(cv.box(x + k * size - 0.3, y + size * 0.15, 0.6, size * 0.6), NIGHT, 0.45)


def arm(cv: Canvas, shoulder, hand, bend: float, ramp, seed: int, size: float) -> None:
    elbow = joint(shoulder, hand, bend)
    cv.limb((shoulder, elbow), (size * 0.72, size * 0.6), ramp, 0.55)
    cv.limb((elbow, hand), (size * 0.62, size * 0.84), ramp, 0.55)
    boulder(cv, shoulder[0], shoulder[1], size * 0.98, size * 0.9, ramp, seed, size)
    fist(cv, hand[0], hand[1], size, ramp, seed + 3)


def leg(cv: Canvas, hip, foot, ramp, seed: int) -> None:
    cv.limb((hip, (foot[0], foot[1] - 3)), (5.4, 4.6), ramp, 0.55)
    boulder(cv, foot[0] + 1.4, foot[1] - 2.2, 6.2, 3.6, ramp, seed, 5)


def head(cv: Canvas, x: float, y: float, look: dict, face: str, nod: float) -> None:
    """A wedge of rock: a heavy brow, two lights under it, a wide jaw. `face`: open, shut, wild, hurt."""
    jaw = 3.4 if face in ("wild", "hurt") else 0.6
    boulder(cv, x + 0.8, y + 4.6 + jaw * 0.6, 6.4, 4.2, mix(STONE, NIGHT, 0.16), 41, 5)
    if jaw > 1:
        cv.put(cv.disc(x + 2.6, y + 3.6, 4.6, 2.5), [INK, look["glow"][0]], 0.3 + 0.4 * (cv.y > y + 4))
        for tx in (x + 0.2, x + 5.0):
            cv.put(cv.poly([(tx - 1, y + 2), (tx + 1, y + 2), (tx, y + 4.4)]), STONE, 0.9)
    boulder(cv, x, y - 1, 8.0, 6.2, STONE, 43, 6.4)
    # the hollow of the eyes, and the brow over it
    cv.put(cv.disc(x + 2.8, y + 0.9, 5.2, 2.3), [INK], 0.5)
    for ex in (x + 0.9, x + 5.3):
        if face in ("open", "wild"):
            tall = 1.7 if face == "open" else 2.3
            cv.flat(cv.box(ex - 1.2, y + 0.1, 2.4, tall), look["eye"])
            cv.flat(cv.box(ex - 0.5, y + 0.3, 1.1, tall * 0.6), (255, 255, 255))
        elif face == "shut":
            cv.flat(cv.box(ex - 1.2, y + 1.0, 2.4, 0.6), look["glow"][1])
        else:
            for k in (-0.9, 0.0, 0.9):
                cv.flat(cv.box(ex + k - 0.35, y + 0.9 - abs(k) * 0.8, 0.9, 0.8), look["eye"])
    brow = cv.poly([(x - 6.6, y - 2.6), (x + 7.8, y - 3.0), (x + 9.0, y + 0.4 + nod), (x + 3.0, y + 0.2),
                    (x - 4, y - 0.4)])  # fmt: skip
    cv.put(brow, STONE, 0.92 - 0.14 * (cv.y - y + 3), 0.55)
    for dx, size, turn in ((-4.4, 9, -118), (0.4, 11, -92), (4.6, 8, -66)):  # horns of crystal
        crystal(cv, (x + dx, y - 5.4), turn, size, 1.9, look["glow"])
    if look["seal"]:
        sway = nod * 0.8
        strip = cv.poly([(x + 0.6, y - 5.4), (x + 5.0, y - 5.4), (x + 5.4 + sway, y + 3.4), (x + 1.0 + sway, y + 3.6)])
        cv.put(strip, PAPER, 0.86 - 0.05 * (cv.y - y + 5), 0.5)
        for dy, half in ((-3.9, 1.3), (-2.3, 0.8), (-0.7, 1.4)):
            cv.flat(cv.box(x + 2.9 - half, y + dy, 2 * half, 0.8), SEAL)
        cv.flat(cv.box(x + 2.5, y - 4.2, 0.8, 5.4), SEAL)


def shell(cv: Canvas, x: float, y: float, rx: float, ry: float, look: dict, tilt: float) -> None:
    """The back: a dome of plates that overlap, crystals along its ridge."""
    for k, (b, size) in enumerate(((-176, 9), (-152, 15), (-128, 20), (-103, 22), (-78, 17), (-54, 10))):
        a = math.radians(b + tilt)
        foot = (x + math.cos(a) * rx * 0.84, y + math.sin(a) * ry * 0.84)
        cluster(cv, foot[0], foot[1], size, look["glow"], b + tilt, k)
    boulder(cv, x, y, rx, ry, STONE, 7, 8.5, math.radians(tilt))
    u, v = (cv.x - x) / rx, (cv.y - y) / ry
    inside = u * u + v * v < 0.96
    for k in range(3):  # the edges of the plates
        d = np.hypot(u - 0.55 + k * 0.1, v - 0.75)
        cv.blend(inside & (np.abs(d - 0.78 - k * 0.36) < 0.035), NIGHT, 0.5)
        cv.blend(inside & (np.abs(d - 0.85 - k * 0.36) < 0.03), STONE[5], 0.34)
    pts = [(x - rx * 0.62, y + ry * 0.1), (x - rx * 0.3, y - ry * 0.16), (x - rx * 0.12, y + ry * 0.12),
           (x + rx * 0.2, y - ry * 0.2), (x + rx * 0.42, y - ry * 0.02)]  # fmt: skip
    cv.limb(pts, (0.3, 1.0, 1.2, 1.0, 0.3), look["glow"], 0.55, 0.16)  # the light inside shows
    if look["moss"]:
        top = inside & (v < -0.45 + 0.2 * np.sin(cv.x * 0.6)) & (noise(cv.x / 2, cv.y / 2, 3) > 0.25)
        cv.put(top, MOSS, 0.9 - 0.5 * (v + 1))


def golem(cv: Canvas, pose: dict, look: dict) -> None:
    def at(p):
        return CX + p[0], GROUND + p[1]

    bx, by = at(pose["body"])
    rx, ry = pose.get("size", (16.5, 14.5))
    near, far = at(pose["near"]), at(pose["far"])
    arm(cv, (bx + 8, by - 4), far, pose.get("bend_far", 3), FAR, 21, 5.6)
    f0, f1 = (at(f) for f in pose["feet"])
    leg(cv, (bx - 4, by + 8), f0, FAR, 31)
    shell(cv, bx, by, rx, ry, look, pose.get("tilt", 0))
    cv.limb(((bx + 7, by + 2), (bx + 3, by + 10)), (7.0, 6.4), BELLY, 0.5)
    leg(cv, (bx + 3, by + 9), f1, STONE, 33)
    hx, hy = at(pose["head"])
    cv.limb(((bx + 7, by - 1), (hx - 1, hy + 2)), (6.2, 5.4), BELLY, 0.5)
    head(cv, hx, hy, look, pose.get("face", "open"), pose.get("nod", 0))
    arm(cv, (bx + 3, by - 1), near, pose.get("bend", 3), STONE, 23, 6.6)
    for k in range(pose.get("stars", 0)):  # it is dizzy
        a = pose["step"] * math.pi / 2 + k * math.tau / 3
        spot = (hx + 1 + math.cos(a) * 11, hy - 15 + math.sin(a) * 3)
        crystal(cv, spot, -90, 4, 1.3, rgb("c87828", "ffd058", "fff6c0"))
    cv.rim(NIGHT, 0.62)


def ball(cv: Canvas, turn: float, look: dict, squash: float = 0.0, low: float = 0.0) -> None:
    """Rolled up: plates, short thorns of crystal, the light in its cracks."""
    x, y = CX, GROUND - R - 1.5 + low
    rx, ry = R * (1 + squash), R * (1 - squash)
    for k in range(9):
        a = turn + k / 9 * math.tau
        foot = (x + math.cos(a) * rx * 0.86, y + math.sin(a) * ry * 0.86)
        crystal(cv, foot, math.degrees(a) - 16, 8.4 if k % 3 else 10.5, 2.5, look["glow"])
    m = boulder(cv, x, y, rx, ry, STONE, 7, 8.5, turn)
    for k in range(5):  # cracks that turn with it
        a = turn + k / 5 * math.tau
        pts = [(x, y)]
        for rr, da in ((0.34, 0.16), (0.6, -0.1), (0.88, 0.12)):
            pts.append((x + math.cos(a + da) * rx * rr, y + math.sin(a + da) * ry * rr))
        cv.limb(pts, (1.5, 1.2, 0.9, 0.3), look["glow"], 0.45, 0.16)
    cv.ball(x, y, 3.4, 3.2, look["glow"], 0.5, 0.2)
    cv.blend(m & (cv.y > y + ry * 0.45), NIGHT, 0.22)
    cv.rim(NIGHT, 0.62)
    cv.alpha[cv.y >= GROUND] = 0


def poses() -> dict:
    p: dict = {}
    feet = ((-11, 0), (1, 0))
    # Waiting: a rock among rocks, the head on its fists
    p["guard"] = [
        dict(body=(-3, -14 + b * 0.5), head=(13, -12 + b * 0.5), near=(9, -5), far=(21, -5), feet=feet, face="shut",
             bend=6, size=(17, 14))
        for b in (0, 0, 1, 1)
    ]  # fmt: skip
    p["idle"] = [
        dict(body=(-3, -20 + b), head=(12, -25 + b * 1.4), near=(9, -6), far=(20, -6), feet=feet, bend=4, nod=b * 0.5)
        for b in (0, 0.5, 1, 0.5)
    ]  # fmt: skip
    # Both fists high, then down on the floor
    p["lift"] = [
        dict(body=(-4, -23), head=(8, -31), near=(7 + s, -46), far=(17 + s, -44), feet=feet, face="wild", bend=-5,
             bend_far=-4, tilt=-10)
        for s in (0, 1)
    ]  # fmt: skip
    p["pound"] = [
        dict(body=(0, -17), head=(13, -19), near=(15, -5), far=(25, -5), feet=feet, face="wild", bend=5, tilt=10),
        dict(body=(-1, -18), head=(12, -21), near=(14, -6), far=(24, -6), feet=feet, face="open", bend=5, tilt=6),
    ]  # fmt: skip
    # It calls the roof down
    p["call"] = [
        dict(body=(-3, -23 - s % 2), head=(7, -33 - s % 2), near=(13, -38 - 2 * (s % 2)), far=(-15, -38 + 2 * (s % 2)),
             feet=((-11, 0), (4, 0)), face="wild", bend=6, bend_far=-6, tilt=-16)
        for s in range(4)
    ]  # fmt: skip
    p["curl"] = [
        dict(body=(-1, -18), head=(11, -17), near=(11, -9), far=(15, -10), feet=((-8, 0), (2, 0)), face="wild", bend=6,
             tilt=18, size=(17, 15)),
        dict(body=(0, -17), head=(9, -13), near=(10, -12), far=(13, -13), feet=((-6, 0), (2, 0)), face="wild", bend=6,
             tilt=34, size=(17.5, 16)),
    ]  # fmt: skip
    # On its back against what it ran into
    p["dazed"] = [
        dict(body=(-4, -13 + (s % 2)), head=(9, -19 + (s % 2)), near=(17, -5), far=(-20, -5), feet=((6, -1), (14, 0)),
             face="hurt", bend=3, bend_far=-4, tilt=-26, nod=1 - s % 2 * 2, stars=3, step=s)
        for s in range(4)
    ]  # fmt: skip
    p["hurt"] = [
        dict(body=(-7, -20), head=(3, -30), near=(13, -27), far=(-18, -24), feet=((-14, 0), (3, -3)), face="hurt",
             bend=-4, bend_far=4, tilt=-22, nod=-1)
    ]  # fmt: skip
    p["roar"] = [
        dict(body=(-3, -23), head=(10 + s % 2, -32), near=(16, -12 - 2 * (s % 2)), far=(-17, -14 + 2 * (s % 2)),
             feet=((-12, 0), (4, 0)), face="wild", bend=5, bend_far=-5, tilt=-8)
        for s in range(4)
    ]  # fmt: skip
    p["defeat"] = [
        dict(body=(-3, -14 + b), head=(13, -11 + b), near=(14, -4), far=(24, -4), feet=((-12, 0), (0, 0)), face="hurt",
             bend=5, tilt=8, nod=b)
        for b in (0, 1)
    ]  # fmt: skip
    p["bow"] = [
        dict(body=(-4, -17 + b * 0.5), head=(13, -15 + b), near=(8, -5), far=(21, -5), feet=feet,
             face="open" if b else "shut", bend=5, tilt=6)
        for b in (0, 1)
    ]  # fmt: skip
    return p


# --- what it calls up ---------------------------------------------------------------------------
SPIRE_W, SPIRE_H = 32, 48


def spire(cv: Canvas, step: int, ramp) -> None:
    """A crystal as wide as a tile, 32 px high when it stands."""
    grown = (0.3, 0.72, 1.12, 1.0, 1.0)[step]
    base = SPIRE_H + 1
    for dx, turn, size, half in ((-6.4, -112, 17, 3.0), (6.8, -68, 19, 3.2), (-3.4, -97, 27, 4.0), (3.6, -84, 30, 4.4),
                                 (0, -90, 36, 5.6)):  # fmt: skip
        crystal(cv, (SPIRE_W / 2 + dx, base), turn, size * grown, half * (0.7 + 0.3 * grown), ramp)
    for k in range(6):  # broken floor at its foot
        x = SPIRE_W / 2 + (k - 2.5) * 4.6
        cv.ball(x, SPIRE_H - 0.6, 3.0, 2.2 + (k * 5) % 3 * 0.5, rgb("2a2446", "413862", "5e5484", "8479a8"), 0.5)
    if step == 4:
        pts = [(13, 47), (17, 38), (14, 31), (19, 24), (16.6, 15)]
        cv.limb(pts, (0.8, 0.9, 0.8, 0.7, 0.3), [(255, 255, 255)], 0.4)
    cv.rim(NIGHT, 0.5)


def icicle(cv: Canvas, ramp) -> None:
    crystal(cv, (8, 3), 104, 13, 2.2, ramp)
    crystal(cv, (8, 1), 90, 26, 3.8, ramp)
    cv.rim(NIGHT, 0.5)


RIDGE_W, RIDGE_H = 24, 18


def ridge(cv: Canvas, step: int, ramp) -> None:
    """What a blow on the floor sends out: shards that break up and sink again, running to the right."""
    for k in range(4):
        rise = 0.86 + 0.24 * math.sin(step * math.pi / 2 + k * 1.9)
        size = (7, 11, 15, 9)[k] * rise
        crystal(cv, (3.5 + k * 5.2, RIDGE_H + 1), -74 + k * 7, size + 2, 2.0 + 0.3 * k, ramp)
    for k in range(3):
        cv.ball(4 + k * 7, RIDGE_H - 0.6, 2.6, 1.8, rgb("2a2446", "5e5484", "8479a8"), 0.5)
    cv.rim(NIGHT, 0.45)


def montage(path: str) -> None:
    rows = list(poses()) + ["ball"]
    out = Image.new("RGB", (8 * (W + 2) * 2, ((len(rows) + 1) // 2 + 2) * (H + 2) * 2), (74, 72, 120))
    for n, name in enumerate(rows):
        folder = os.path.join(HIGH, "entities/boss/rock_warden", name)
        for i in range(min(4, len(os.listdir(folder)))):
            img = Image.open(os.path.join(folder, f"{i}.png"))
            out.paste(img, ((n % 2 * 4 + i) * (W + 2) * 2, n // 2 * (H + 2) * 2), img)
    y = ((len(rows) + 1) // 2) * (H + 2) * 2
    shown = (("rock_warden_rage", "roar"), ("rock_warden_rage", "ball"), ("rock_warden_free", "bow"))
    for k, (look, name) in enumerate(shown):
        img = Image.open(os.path.join(HIGH, "entities/boss", look, name, "0.png"))
        out.paste(img, (k * (W + 2) * 2, y), img)
    for k in range(5):
        img = Image.open(os.path.join(HIGH, f"entities/boss/spire/{k}.png"))
        out.paste(img, ((3 * (W + 2) + k * 36) * 2, y), img)
    img = Image.open(os.path.join(HIGH, "entities/boss/icicle/0.png"))
    out.paste(img, ((3 * (W + 2) + 190) * 2, y), img)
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
                save(f"entities/boss/{look}/{name}/{i}.png", W, H, lambda cv, p=pose, k=parts: golem(cv, p, k))
        for i in range(8):
            save(f"entities/boss/{look}/ball/{i}.png", W, H,
                 lambda cv, t=i / 8 * math.tau / 9 * 4, k=parts: ball(cv, t, k))  # fmt: skip
    for name, ramp in (("spire", CRYSTAL), ("spire_rage", ROSE)):
        for i in range(5):
            save(f"entities/boss/{name}/{i}.png", SPIRE_W, SPIRE_H, lambda cv, k=i, c=ramp: spire(cv, k, c))
    for name, ramp in (("ridge", CRYSTAL), ("ridge_rage", ROSE)):
        for i in range(4):
            save(f"entities/boss/{name}/{i}.png", RIDGE_W, RIDGE_H, lambda cv, k=i, c=ramp: ridge(cv, k, c))
    for i, ramp in enumerate((CRYSTAL, ROSE)):
        save(f"entities/boss/icicle/{i}.png", 16, 28, lambda cv, c=ramp: icicle(cv, c))
    if args.preview:
        montage(args.preview)
    print("the Stonebound is drawn")


if __name__ == "__main__":
    main()
