"""The default ninja and the red gunner, drawn at two pixel densities, and what the
other figures are drawn with (tools/gen_skins.py, tools/gen_enemy_art.py).

The figures are posed skeletons: a pose says where the joints are, this file
draws limbs, cloth and head on them. So every frame of every animation has the
same proportions, light and colors, and one pose gives two pictures:

- `data/images_hd/entities/...`: two pixels per game pixel, shown by HD
  graphics (scripts/hd.py picks it up as the twin of the image below)
- `data/images/entities/...`: one pixel per game pixel, for HD graphics off
  and the software renderer

A frame is 20x22 game pixels, like the skins'; the old 14x18 frame sits at
(3, 4), feet on the bottom row, facing right. Coordinates in this file are HD
pixels (40x44). Frame counts and timings are those of game.py; hitboxes do not
depend on the art. The light comes from above and in front.

The skins are the ninja's poses in another `Outfit`.

Usage:
    python tools/gen_figures.py [--preview PATH]
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import math
import os
from typing import Callable, Optional

import numpy as np
from PIL import Image

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOW = os.path.join(REPO, "data", "images")
HIGH = os.path.join(REPO, "data", "images_hd")
W, H = 40, 44
GROUND = 43.5  # the lowest pixel row's middle
LIGHT = (0.42, -0.91)

Point = tuple[float, float]


def rgb(*hexes: str) -> list[tuple[int, int, int]]:
    return [(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)) for h in hexes]


# Color ramps, dark to light: shadows turn to violet, lights to the sky or the sun
SUIT = rgb("14122a", "20203f", "303358", "474f7e", "6b7bb0")
SUIT_FAR = rgb("0e0c1f", "17162f", "20203f", "2a2c50", "363c66")
CLOTH = rgb("5c6288", "8f98b8", "c3cbdd", "e8edf5", "ffffff")
CLOTH_FAR = rgb("3f4468", "666d92", "8f98b8", "a9b2cb", "c3cbdd")
SCARF = rgb("5e1230", "931d38", "cf2f40", "ef4a4c", "ff8a72")
SKIN = rgb("a4584a", "d68f6c", "f4bf94", "ffdcb4", "ffdcb4")
KIMONO = rgb("4d0f2c", "7f1a33", "bd2c3c", "e34a48", "ff8468")
KIMONO_FAR = rgb("340a22", "54112a", "7f1a33", "98233a", "b02c3e")
LEATHER = rgb("1c1420", "33212c", "4f3137", "744a42", "a06f52")
HAIR = rgb("15132b", "232345", "373b66", "56619a", "7f8fcb")
BONE = rgb("7d7894", "b4b0c0", "e2dfe0", "f8f5ee", "ffffff")
GOLD = rgb("7a4a24", "b87a2c", "eeb440", "ffdc74", "fff4c0")


class Canvas:
    """A picture of W x H HD pixels at `scale` pixels per HD pixel (1 or 0.5)."""

    def __init__(self, scale: float = 1.0, w: int = W, h: int = H, turn: float = 0.0, about: Point = (0, 0)) -> None:
        self.scale = scale
        self.w, self.h = round(w * scale), round(h * scale)
        self.rgb = np.zeros((self.h, self.w, 3), np.uint8)
        self.on = np.zeros((self.h, self.w), bool)
        self.keep = np.zeros((self.h, self.w), bool)  # `image` leaves these alone
        ys, xs = np.mgrid[0 : self.h, 0 : self.w]
        x, y = (xs + 0.5) / scale - 0.5, (ys + 0.5) / scale - 0.5
        # A turned picture (the roll): look the pose up where each pixel came from
        c, s = math.cos(turn), math.sin(turn)
        dx, dy = x - about[0], y - about[1]
        self.x, self.y = about[0] + c * dx + s * dy, about[1] - s * dx + c * dy
        # ... under a light that does not turn with it
        self.light = (c * LIGHT[0] + s * LIGHT[1], -s * LIGHT[0] + c * LIGHT[1])

    def put(self, mask: np.ndarray, tone: np.ndarray, ramp, contact: float = 0.0) -> None:
        """Paint `mask` with `ramp` colors by `tone` (0..1); `contact` darkens
        what lies right around it, so parts of one color stay apart."""
        if contact and self.scale == 1:
            ring = np.zeros_like(mask)
            ring[1:] |= mask[:-1]
            ring[:-1] |= mask[1:]
            ring[:, 1:] |= mask[:, :-1]
            ring[:, :-1] |= mask[:, 1:]
            ring &= ~mask & self.on
            self.rgb[ring] = (self.rgb[ring] * (1 - contact) + np.array((16, 12, 34)) * contact).astype(np.uint8)
        steps = np.clip((tone * len(ramp)).astype(int), 0, len(ramp) - 1)
        self.rgb[mask] = np.array(ramp, np.uint8)[steps[mask]]
        self.on |= mask

    def limb(self, points, radii, ramp, contact: float = 0.55, bias: float = 0.0) -> None:
        """A rounded stroke through `points` with a radius at each."""
        best = np.full(self.x.shape, 9.0)
        tone = np.zeros(self.x.shape)
        for (ax, ay), (bx, by), ra, rb in zip(points, points[1:], radii, radii[1:]):
            vx, vy = bx - ax, by - ay
            t = np.clip(((self.x - ax) * vx + (self.y - ay) * vy) / (vx * vx + vy * vy + 1e-9), 0, 1)
            r = ra + (rb - ra) * t
            dx, dy = self.x - (ax + vx * t), self.y - (ay + vy * t)
            d = np.hypot(dx, dy) / np.maximum(r, 0.3)
            near = d < best
            lit = 0.5 + 0.44 * (dx * self.light[0] + dy * self.light[1]) / np.maximum(r, 0.3)
            best = np.where(near, d, best)
            tone = np.where(near, lit, tone)
        self.put(best <= 1.0, tone + bias, ramp, contact)

    def shape(self, corners, ramp, tone: float = 0.5, slope: Point = (0.0, 0.0), contact: float = 0.0) -> None:
        """A filled polygon; `slope` is how its tone changes per HD pixel from its middle."""
        inside = np.zeros(self.x.shape, bool)
        for (ax, ay), (bx, by) in zip(corners, [*corners[1:], corners[0]]):
            if ay == by:
                continue
            cross = (ay > self.y) != (by > self.y)
            inside ^= cross & (self.x < (bx - ax) * (self.y - ay) / (by - ay) + ax)
        mx = sum(p[0] for p in corners) / len(corners)
        my = sum(p[1] for p in corners) / len(corners)
        self.put(inside, tone + (self.x - mx) * slope[0] + (self.y - my) * slope[1], ramp, contact)

    def stamp(self, rows: list[str], colors: dict, at: Point, tilt: float = 0.0, contact: float = 0.6) -> None:
        """A sprite drawn as a pixel grid, its middle at `at`, turned by `tilt`."""
        h, w = len(rows), max(len(r) for r in rows)
        if self.scale < 1 and abs(tilt) < 0.2:  # too few pixels to turn a little
            tilt = 0.0
        c, s = math.cos(tilt), math.sin(tilt)
        # A grid's pixels are those of this picture
        dx, dy = (self.x - at[0]) * self.scale, (self.y - at[1]) * self.scale
        # (the added hundredth keeps pixels on a grid line from flickering)
        u = np.floor(c * dx + s * dy + w / 2 + 0.01).astype(int)
        v = np.floor(-s * dx + c * dy + h / 2 + 0.01).astype(int)
        grid = np.full((h + 2, w + 2), " ")
        for j, row in enumerate(rows):
            for i, ch in enumerate(row):
                grid[j + 1, i + 1] = ch if ch != "." else " "
        picked = grid[np.clip(v + 1, 0, h + 1), np.clip(u + 1, 0, w + 1)]
        if contact:
            self.put(picked != " ", np.zeros(self.x.shape), [(0, 0, 0)], contact)
        for ch, color in colors.items():
            hit = picked == ch
            self.rgb[hit] = color
            self.on |= hit

    def image(self) -> Image.Image:
        # No single pixel sticks out of the outline (the tip of a turned head)
        pad = np.pad(self.on, 1).astype(int)
        around = pad[:-2, 1:-1] + pad[2:, 1:-1] + pad[1:-1, :-2] + pad[1:-1, 2:]
        self.on &= (around > 1) | self.keep
        # Pure black is the transparency color of the game's images
        out = self.rgb.copy()
        out[self.on & (out.sum(axis=2) == 0)] = (1, 1, 1)
        return Image.fromarray(np.dstack([out, self.on.astype(np.uint8) * 255]))


def joint(a: Point, b: Point, upper: float, lower: float, bend: float) -> Point:
    """The knee or elbow between `a` and `b`; `bend` +1 points it forward."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    d = max(0.1, math.hypot(dx, dy))
    reach = min(d, upper + lower - 0.05)
    along = (upper * upper - lower * lower + reach * reach) / (2 * reach)
    out = math.sqrt(max(0.0, upper * upper - along * along))
    return a[0] + dx / d * along + dy / d * out * bend, a[1] + dy / d * along - dx / d * out * bend


def polar(p: Point, degrees: float, length: float) -> Point:
    """`length` from `p`, `degrees` clockwise from straight down (negative: forward)."""
    a = math.radians(degrees)
    return p[0] - math.sin(a) * length, p[1] + math.cos(a) * length


# --- the ninja ------------------------------------------------------------

NINJA_COLORS = {
    "W": (255, 255, 255), "w": (232, 237, 245), "H": (195, 203, 221), "h": (143, 152, 184), "g": (92, 98, 136),
    "o": (255, 138, 114), "R": (239, 74, 76), "r": (207, 47, 64), "d": (147, 29, 56),
    "s": (214, 143, 108), "S": (255, 214, 172), "E": (26, 22, 48), "k": (120, 66, 66),
}  # fmt: skip

NINJA_HEAD = [
    "...HwwwwH...",
    "..HwwWWWwwH.",
    ".hHwwwwwwwH.",
    "drrRRRRRooR.",
    "ddrrRRRRRRRr",
    "hhHkkkkkkkk.",
    "ghHsSEESSEE.",
    "ghHsSEESSEE.",
    "ghHHwwwwwwH.",
    ".ghHHwwwwH..",
    "..ggghhh....",
]
EYES = {
    "open": {},
    "blink": {6: "ghHsSSSSSSS.", 7: "ghHsSkkSSkk."},
    "glance": {6: "ghHsEESSEES.", 7: "ghHsEESSEES."},
    "fierce": {6: "ghHskEESkEE."},
}
NINJA_HEAD_LOW = [
    ".HwWw.",
    "hHwwWw",
    "drRRoR",
    "hsESE.",
    "ghwwH.",
    ".ghh..",
]
EYES_LOW = {
    "open": {}, "glance": {3: "hEsES."}, "blink": {3: "hskSk."}, "fierce": {},
}  # fmt: skip


def swap(rows: list[str], changes: dict) -> list[str]:
    return [changes.get(i, row) for i, row in enumerate(rows)]


def ribbon(
    c: Canvas, base: Point, angle: float, length: float, wave: float, phase: float, ramp, width=1.7, contact=0.35
) -> None:
    """A strip of cloth in the wind: from `base`, `angle` degrees clockwise
    from straight down (90: straight back), swinging `wave` pixels."""
    a = math.radians(angle)
    along = (-math.sin(a), math.cos(a))
    across = (-along[1], along[0])
    points, radii = [], []
    n = 9
    for i in range(n + 1):
        t = i / n
        swing = wave * t * math.sin(phase - t * 4.6)
        points.append(
            (base[0] + along[0] * length * t + across[0] * swing, base[1] + along[1] * length * t + across[1] * swing)
        )
        radii.append(width * (1 - 0.35 * t))
    c.limb(points, radii, ramp, contact)


# A head is a third of the figure, as in the game's first sprites: with a larger one
# (and the short body it leaves) they look like children
TORSO = 1.13  # how long `Rig.body` makes a pixel up the spine
THIGH, SHIN = 5.9, 6.1


class Rig:
    """Where the parts of a posed figure are, for what an outfit adds to it."""

    def __init__(self, p: dict, neck: float = 13.6, face: float = 0.9, size: float = 0.75) -> None:
        self.pose = p
        self.size = size
        self.hip = p["hip"]
        lean = p.get("lean", 0.0)
        a = math.radians(lean)
        self.up, self.fwd = (math.sin(a), -math.cos(a)), (math.cos(a), math.sin(a))
        nod = p.get("nod", (0.0, 0.0))
        at = self.body(neck, face)
        self.head = (at[0] + nod[0], at[1] + nod[1])
        self.tilt = math.radians(p.get("tilt", lean * 0.45))
        self.angle, self.length, self.wave, self.phase = p["tails"]
        self.anim, self.i, self.n = p.get("anim", "idle"), p.get("i", 0), p.get("n", 1)

    def body(self, u: float, f: float) -> Point:
        """`u` up the spine from the hip (the shoulders are at 7.5), `f` pixels in front of it."""
        u *= TORSO if u > 0 else 1.0
        return self.hip[0] + self.up[0] * u + self.fwd[0] * f, self.hip[1] + self.up[1] * u + self.fwd[1] * f

    def on_head(self, x: float, y: float) -> Point:
        """`x` right of and `y` below the middle of the head, turned with it, on a head 16 wide."""
        ct, st = math.cos(self.tilt), math.sin(self.tilt)
        x, y = x * self.size, y * self.size
        return self.head[0] + x * ct - y * st, self.head[1] + x * st + y * ct


@dataclass(frozen=True)
class Outfit:
    """What a ninja wears: color ramps (`far` is the shaded far side), the drawn head
    and what comes on top."""

    colors: dict
    head: list
    head_low: list
    eyes: dict = field(default_factory=dict)
    eyes_low: dict = field(default_factory=dict)
    suit: list = field(default_factory=lambda: SUIT)
    suit_far: list = field(default_factory=lambda: SUIT_FAR)
    legs: Optional[list] = None  # trousers of another color
    legs_far: Optional[list] = None
    wrap: list = field(default_factory=lambda: CLOTH)
    wrap_far: list = field(default_factory=lambda: CLOTH_FAR)
    boot: list = field(default_factory=lambda: SUIT)
    boot_far: list = field(default_factory=lambda: SUIT_FAR)
    hand: list = field(default_factory=lambda: SKIN)
    collar: Optional[list] = field(default_factory=lambda: CLOTH)
    sash: list = field(default_factory=lambda: CLOTH)
    neck: list = field(default_factory=lambda: CLOTH)
    scarf: Optional[list] = field(default_factory=lambda: SCARF)  # the headband's knot and tails
    back: Optional[Callable] = None  # (canvas, rig): drawn behind the figure
    chest: Optional[Callable] = None  # over the torso, under head and near arm
    front: Optional[Callable] = None  # over all of it


def leg(c: Canvas, o: Outfit, hip: Point, foot: Point, near: bool, toe: float = 0.0, bend: float = 1.0) -> None:
    """Loose trousers, a wrapped shin and a split-toed boot; `toe` turns the foot (degrees, up)."""
    knee = joint(hip, foot, THIGH, SHIN, bend)
    legs, legs_far = o.legs or o.suit, o.legs_far or o.suit_far
    suit, wrap, boot = (legs, o.wrap, o.boot) if near else (legs_far, o.wrap_far, o.boot_far)
    shin = (knee[0] + (foot[0] - knee[0]) * 0.35, knee[1] + (foot[1] - knee[1]) * 0.35)
    c.limb([hip, knee], [3.1, 2.7], suit)
    c.limb([shin, foot], [1.75, 1.6], wrap, contact=0.3)
    a = math.radians(toe)
    tip = (foot[0] + 3.0 * math.cos(a), foot[1] - 3.0 * math.sin(a) + 0.35)
    c.limb([(foot[0] - 0.7, foot[1] + 0.2), tip], [1.75, 1.35], boot, contact=0.3)


def arm(c: Canvas, o: Outfit, shoulder: Point, hand: Point, near: bool, bend: float = -1.0) -> None:
    elbow = joint(shoulder, hand, 5.0, 5.2, bend)
    suit, wrap, skin = (o.suit, o.wrap, o.hand) if near else (o.suit_far, o.wrap_far, o.hand[:3])
    wrist = (elbow[0] + (hand[0] - elbow[0]) * 0.8, elbow[1] + (hand[1] - elbow[1]) * 0.8)
    c.limb([shoulder, elbow], [2.5, 2.0], suit)
    c.limb([elbow, wrist], [1.7, 1.5], wrap, contact=0.3)
    c.limb([wrist, hand], [1.4, 1.5], skin, contact=0.0)


def ninja(c: Canvas, p: dict, o: Optional[Outfit] = None) -> None:
    """Draw a pose: `hip`, `lean` (degrees forward), `near`/`far` foot, `hand`/`far_hand`,
    `tails` (angle, length, wave, phase), `eyes`, `tilt` of the head."""
    o = o or NINJA
    rig = Rig(p, size=len(o.head[0]) / 16 if c.scale == 1 else 0.9)  # (coarse pixels need room)
    body, head = rig.body, rig.head
    angle, length, wave, phase = p["tails"]
    if o.back is not None:
        o.back(c, rig)

    # The headband's knot sits at the back of the head
    ct, st = math.cos(rig.tilt), math.sin(rig.tilt)
    knot = (head[0] - 5.4 * ct + 1.2 * st, head[1] - 5.4 * st - 1.2 * ct)
    if o.scarf is not None:
        ribbon(c, knot, angle - 15, length * 0.86, wave, phase + 1.3, o.scarf[:3], 1.5)
        ribbon(c, knot, angle, length, wave, phase, o.scarf, 1.75)

    arm(c, o, body(7.6, 2.0), p["far_hand"], False, p.get("far_elbow", -1.0))
    leg(c, o, body(0.0, 1.5), p["far"], False, p.get("far_toe", 0.0), p.get("far_knee", 1.0))
    leg(c, o, body(0.0, -1.5), p["near"], True, p.get("toe", 0.0), p.get("knee", 1.0))

    c.limb([body(0.2, 0), body(3.2, 0), body(7.0, 0.1)], [4.0, 4.1, 4.9], o.suit)
    if o.collar is not None:
        # Crossed collar: white lining, open towards the front
        c.limb([body(9.8, -0.8), body(6.0, 2.2)], [0.85, 0.6], o.collar[:4], contact=0.3, bias=0.12)
        c.limb([body(9.6, 3.4), body(5.4, 1.4)], [0.85, 0.6], o.collar[:4], contact=0.3, bias=0.12)
    if o.chest is not None:
        o.chest(c, rig)
    # Sash with a loose end that swings with the headband
    ribbon(c, body(1.6, -3.4), min(75, angle * 0.6), 5.2, wave * 0.6, phase, o.sash, 1.2)
    c.shape([body(3.1, -4.4), body(3.1, 4.4), body(0.6, 4.3), body(0.6, -4.3)], o.sash, 0.62, (0.05, -0.1), 0.45)

    c.limb([body(8.6, 0.2), body(9.6, 0.4)], [2.6, 2.6], o.neck[:3], contact=0.0)
    eyes = p.get("eyes", "open")
    if c.scale == 1:
        c.stamp(swap(o.head, o.eyes.get(eyes, {})), o.colors, head, rig.tilt)
    else:
        c.stamp(swap(o.head_low, o.eyes_low.get(eyes, {})), o.colors, head, rig.tilt)
    if o.scarf is not None:
        c.limb([knot, (knot[0] + 1.0 * ct, knot[1] + 1.0 * st)], [1.5, 1.4], o.scarf, contact=0.4)
    arm(c, o, body(7.4, -2.2), p["hand"], True, p.get("elbow", -1.0))
    if o.front is not None:
        o.front(c, rig)


NINJA = Outfit(NINJA_COLORS, NINJA_HEAD, NINJA_HEAD_LOW, EYES, EYES_LOW)


def stride(phase: float, reach: float, lift: float) -> tuple[Point, float]:
    """Where a running foot is (relative to the ground under the hip) and how its toe points."""
    c, s = math.cos(phase), math.sin(phase)
    if s <= 0:  # on the ground, gliding back
        return (reach * c, 0.0), 0.0
    return (reach * c, -lift * s**0.8), (-38.0 * s if c < 0 else 24.0 * s)


def ninja_poses() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    tau = math.tau

    # Standing guard: a slow breath, the cloth in a light wind, two blinks and a glance
    idle = []
    for i in range(22):
        t = i / 22
        breath = 0.5 - 0.5 * math.cos(tau * t * 2)
        eyes = "blink" if i in (6, 17) else "glance" if i in (10, 11, 12, 13) else "open"
        idle.append(
            dict(
                hip=(19.6, 31.8 + 0.5 * breath), lean=3.0, near=(17.2, 41.6), far=(22.6, 41.4),
                hand=(21.8, 30.4 + 0.9 * breath), far_hand=(25.6, 29.2 + 0.9 * breath),
                tails=(62 + 9 * math.sin(tau * t * 2), 13.5, 2.0, tau * t * 3),
                eyes=eyes, nod=(0, 0.6 * breath), tilt=0,
            )
        )  # fmt: skip
    out["idle"] = idle

    run = []
    for i in range(8):
        ph = tau * i / 8
        (nx, ny), ntoe = stride(-ph + 0.4, 8.2, 7.4)
        (fx, fy), ftoe = stride(-ph + 0.4 + math.pi, 8.2, 7.4)
        bob = 1.1 * math.cos(2 * ph + 0.2)
        hip = (18.6, 31.2 + bob)
        swing = math.cos(-ph + 0.4)
        run.append(
            dict(
                hip=hip, lean=17.0, near=(18.4 + nx, 41.6 + ny), far=(19.4 + fx, 41.4 + fy), toe=ntoe, far_toe=ftoe,
                hand=(21.0 - 6.2 * swing, 28.0 + bob - 1.2 * abs(swing)),
                far_hand=(24.0 + 6.0 * swing, 27.4 + bob - 1.4 * abs(swing)),
                tails=(88 + 5 * math.sin(2 * ph), 15.5, 2.6, 2 * ph), tilt=4, eyes="fierce",
            )
        )  # fmt: skip
    out["run"] = run

    out["jump"] = [
        dict(
            hip=(18.8, 30.4), lean=9.0, near=(14.6, 40.6), far=(25.2, 35.8), toe=-48, far_toe=-12,
            hand=(14.0, 31.4), far_hand=(29.4, 17.4), far_elbow=1.0, tails=(38, 14.5, 2.2, 0.6), tilt=-5, eyes="fierce",
        )
    ]  # fmt: skip
    out["fall"] = [
        dict(
            hip=(19.4, 30.8), lean=2.0, near=(15.4, 41.0), far=(24.4, 38.6), toe=-24, far_toe=-14,
            hand=(10.8, 23.4 - k), elbow=1.0, far_hand=(28.6, 22.6 + k), far_elbow=-1.0,
            tails=(142 + 8 * k, 14.0, 2.6, 0.8 + 2.4 * k), tilt=5,
        )
        for k in (0, 1)
    ]  # fmt: skip
    out["dash"] = [
        dict(
            hip=(15.8, 34.4), lean=58.0, near=(5.8, 41.4 + 0.5 * k), far=(21.4, 41.4), toe=-52, knee=0.6,
            hand=(9.0, 30.4 + k), far_hand=(9.6, 27.6 + k), tails=(91 + 3 * k, 17.0, 1.8, 0.4 + 2.8 * k),
            nod=(0.0, 1.4), tilt=9, eyes="fierce",
        )
        for k in (0, 1)
    ]  # fmt: skip
    out["tuck"] = [
        dict(
            hip=(15.4, 36.6), lean=50.0, near=(19.0, 41.6), far=(22.6, 41.4), hand=(23.0, 37.6), far_hand=(25.0, 36.6),
            tails=(100, 11.0, 1.8, 0.9), nod=(-1.2, 3.4), tilt=26, eyes="fierce",
        )
    ]  # fmt: skip
    out["slide"] = [
        dict(
            hip=(18.4, 38.2), lean=-14.0, near=(29.6, 41.6), far=(24.6, 41.2), toe=16, far_toe=0,
            hand=(10.0, 40.4), elbow=1.0, far_hand=(26.0, 30.0), tails=(112, 9.5, 2.2, 0.8), tilt=-4, eyes="fierce",
            nod=(1.0, 0.8),
        )
    ]  # fmt: skip
    # Back foot and hand on the wall it slides down, looking over the shoulder
    out["wall_slide"] = [
        dict(
            hip=(18.4, 31.0), lean=6.0, near=(25.2, 39.8), far=(25.4, 34.4), toe=48, far_toe=60,
            hand=(25.6, 27.6), far_hand=(26.0, 14.2), far_elbow=1.0, tails=(150, 14.5, 2.2, 0.9), tilt=2,
        )
    ]  # fmt: skip
    swim = []
    for i in range(4):
        ph = tau * i / 4
        c, s = math.cos(ph), math.sin(ph)
        swim.append(
            dict(
                hip=(17.4, 33.2 - 0.6 * s), lean=30.0, near=(9.8 + 1.4 * c, 38.4 + 3.0 * s), toe=-42 - 12 * s,
                far=(13.2 - 1.4 * c, 40.4 - 3.0 * s), far_toe=-42 + 12 * s,
                hand=(23.8 + 4.4 * c, 29.4 + 4.4 * s), far_hand=(26.0 - 4.4 * c, 27.6 - 4.4 * s),
                tails=(84 + 8 * s, 14.5, 3.0, ph), tilt=6,
            )
        )  # fmt: skip
    out["swim"] = swim
    for name, poses in out.items():
        for i, pose in enumerate(poses):
            pose.update(anim=name, i=i, n=len(poses))
    return out


ROLL_FRAMES = 16  # even steps of a full turn, clockwise (Player._advance_roll)


def ninja_frames(scale: float, outfit: Optional[Outfit] = None) -> dict[str, list[Image.Image]]:
    out = {}
    for name, poses in ninja_poses().items():
        out[name] = []
        for pose in poses:
            c = Canvas(scale)
            ninja(c, pose, outfit)
            out[name].append(c.image())
    # The tuck turned about its middle, in square frames; the game puts the
    # lowest pixel on the ground (Player.sprite_pos)
    tuck = ninja_poses()["tuck"][0]
    c = Canvas(1)
    ninja(c, tuck, outfit)
    x0, y0, x1, y1 = c.image().getbbox()
    middle = ((x0 + x1 - 1) / 2, (y0 + y1 - 1) / 2)
    side = 2 * math.ceil((math.hypot(x1 - x0, y1 - y0) + 3) / 2 / 2) * 2
    out["roll"] = []
    for i in range(ROLL_FRAMES):
        half = (side - 1) / 2
        c = Canvas(scale, side, side, math.tau * i / ROLL_FRAMES, (half, half))
        c.x += middle[0] - half
        c.y += middle[1] - half
        ninja(c, tuck, outfit)
        out["roll"].append(c.image())
    return out


# --- the red gunner -------------------------------------------------------

INDIGO = rgb("343c68", "4c5a8e", "7084b8")

GUNNER_COLORS = {
    "n": HAIR[0], "N": HAIR[1], "m": HAIR[2], "M": HAIR[3], "L": HAIR[4],
    "s": SKIN[1], "S": SKIN[2], "E": (26, 22, 48), "k": (120, 66, 66),
    "c": (52, 60, 104), "C": (76, 90, 142), "D": (112, 132, 184),
}  # fmt: skip

# A topknot, big eyes under calm brows and a blue cloth over the nose
GUNNER_HEAD = [
    "...nNNNNn...",
    "..NNmMLMmNn.",
    ".nNmMMMMmNN.",
    ".nNNmmmmNNSS",
    "nNNNNNsSSSS.",
    "nNNsSkkSSkk.",
    ".nNsSEESSEE.",
    ".nNsSEESSEE.",
    ".ncCCCDDDDD.",
    "..ncCCCCDC..",
    "...ccCCc....",
]
GUNNER_EYES = {
    "open": {},
    "blink": {6: ".nNsSSSSSSS.", 7: ".nNsSkkSSkk."},
    "glance": {6: ".nNsEESSEES.", 7: ".nNsEESSEES."},
}
GUNNER_HEAD_LOW = [
    ".NMMN.",
    "NNMMNN",
    "NNNsSS",
    "nsESE.",
    ".cCDD.",
    "..cC..",
]
GUNNER_EYES_LOW = {"open": {}, "glance": {3: "nEsES."}, "blink": {3: "nskSk."}}

# The gun in its hands, two pixels per game pixel of data/images/gun.png
GUN = [
    ".KKKKKK...",
    "KMLLLLLMMM",
    "KmmmmmKKKK",
    ".BbK.K....",
    ".Bb.......",
    ".Bb.......",
]
GUN_COLORS = {
    "K": (44, 44, 72), "m": (78, 83, 113), "M": (120, 128, 160),
    "L": (190, 200, 222), "B": (176, 108, 78), "b": (110, 60, 56),
}  # fmt: skip


def gun() -> Image.Image:
    out = Image.new("RGBA", (len(GUN[0]), len(GUN)))
    for y, row in enumerate(GUN):
        for x, ch in enumerate(row):
            if ch != ".":
                out.putpixel((x, y), (*GUN_COLORS[ch], 255))
    return out


def gunner(c: Canvas, p: dict) -> None:
    """Draw a pose, as `ninja`. Both hands hold the gun, which Enemy.render draws."""
    hip = p["hip"]
    a = math.radians(p.get("lean", 0.0))
    up, fwd = (math.sin(a), -math.cos(a)), (math.cos(a), math.sin(a))

    def body(u: float, f: float) -> Point:
        u *= TORSO if u > 0 else 1.0
        return hip[0] + up[0] * u + fwd[0] * f, hip[1] + up[1] * u + fwd[1] * f

    nod = p.get("nod", (0.0, 0.0))
    head = (body(13.5, 0.7)[0] + nod[0], body(13.5, 0.7)[1] + nod[1])
    angle, wave, phase = p["wind"]
    # Topknot, tied in red, and the loose ends of the cloth over its face
    crown = (head[0] - 2.6, head[1] - 4.6)
    ribbon(c, (crown[0] - 0.6, crown[1] - 1.2), angle + 22, 6.6, wave, phase, HAIR, 1.8)
    c.limb([(crown[0] - 1.2, crown[1] - 1.2), (crown[0] + 0.6, crown[1] + 0.4)], [1.5, 1.7], SCARF, 0.3)
    ribbon(c, (head[0] - 4.8, head[1] + 3.2), angle - 22, 7.4, wave, phase + 1.0, INDIGO, 1.25)

    def trouser(at: Point, foot: Point, near: bool, toe: float) -> None:
        cloth, guard = (KIMONO, LEATHER) if near else (KIMONO_FAR, LEATHER[:4])
        knee = joint(at, foot, THIGH, SHIN, 1.0)
        shin = (knee[0] + (foot[0] - knee[0]) * 0.45, knee[1] + (foot[1] - knee[1]) * 0.45)
        c.limb([at, knee, shin], [3.3, 3.2, 2.5], cloth, bias=-0.1)
        c.limb([shin, foot], [1.8, 1.6], guard, contact=0.35)
        t = math.radians(toe)
        tip = (foot[0] + 3.0 * math.cos(t), foot[1] - 3.0 * math.sin(t) + 0.35)
        c.limb([(foot[0] - 0.7, foot[1] + 0.2), tip], [1.75, 1.35], guard, contact=0.3)

    def sleeve(at: Point, hand: Point, near: bool) -> None:
        cloth, skin = (KIMONO, SKIN) if near else (KIMONO_FAR, SKIN[:3])
        elbow = joint(at, hand, 5.4, 6.6, -1.0)
        cuff = (elbow[0] + (hand[0] - elbow[0]) * 0.72, elbow[1] + (hand[1] - elbow[1]) * 0.72)
        c.limb([at, elbow, cuff], [2.6, 2.3, 2.7], cloth)
        c.limb([cuff, hand], [1.4, 1.5], skin, contact=0.45)

    grip = p["grip"]
    sleeve(body(7.4, 2.4), (grip[0] + 3.2, grip[1] + 0.9), False)
    trouser(body(0.0, 1.6), p["far"], False, p.get("far_toe", 0.0))
    trouser(body(0.0, -1.5), p["near"], True, p.get("toe", 0.0))
    # Robe: a skirt that moves with the wind, a dark crossed collar, a pale sash
    sway = 1.2 * math.sin(phase)
    skirt = [body(2.0, -4.6), body(2.0, 4.6), body(-3.6, 5.0), body(-4.2, -5.6 - sway)]
    c.shape(skirt, KIMONO, 0.5, (0.05, -0.05), 0.4)
    c.limb([body(1.4, 0), body(3.4, 0), body(7.2, 0.1)], [4.2, 4.3, 5.0], KIMONO)
    c.limb([body(10.0, -1.0), body(6.4, 1.6), body(3.4, 2.9)], [1.0, 0.9, 0.8], HAIR[:4], contact=0.25)
    c.limb([body(9.6, 3.6), body(6.4, 1.9)], [0.9, 0.8], HAIR[:4], contact=0.25)
    # Strap across the chest with a brass buckle
    ribbon(c, body(1.7, -3.6), min(70.0, angle * 0.6), 5.4, wave * 0.6, phase, BONE[:4], 1.2)
    c.shape([body(3.2, -4.7), body(3.2, 4.6), body(0.5, 4.5), body(0.5, -4.6)], BONE[:4], 0.6, (0.05, -0.1), 0.45)
    c.limb([body(1.9, 2.6), body(1.9, 2.7)], [1.1, 1.1], GOLD, contact=0.4)

    eyes = p.get("eyes", "open")
    if c.scale == 1:
        c.stamp(swap(GUNNER_HEAD, GUNNER_EYES[eyes]), GUNNER_COLORS, head, math.radians(p.get("tilt", 0.0)))
    else:
        c.stamp(swap(GUNNER_HEAD_LOW, GUNNER_EYES_LOW[eyes]), GUNNER_COLORS, head, 0.0)
    sleeve(body(7.2, -2.2), grip, True)


def gunner_poses() -> dict[str, list[dict]]:
    tau = math.tau
    idle = []
    for i in range(16):
        t = i / 16
        breath = 0.5 - 0.5 * math.cos(tau * t * 2)
        eyes = "blink" if i == 5 else "glance" if i in (10, 11, 12) else "open"
        idle.append(
            dict(
                hip=(19.0, 31.7 + 0.7 * breath), lean=2.0, near=(16.4, 41.6), far=(22.4, 41.4),
                grip=(29.2, 32.0), wind=(58 + 8 * math.sin(tau * t * 2), 1.8, tau * t * 2), eyes=eyes,
            )
        )  # fmt: skip
    run = []
    for i in range(8):
        ph = tau * i / 8
        (nx, ny), ntoe = stride(-ph + 0.4, 7.4, 6.2)
        (fx, fy), ftoe = stride(-ph + 0.4 + math.pi, 7.4, 6.2)
        bob = 1.0 * math.cos(2 * ph + 0.2)
        run.append(
            dict(
                hip=(18.0, 31.2 + bob), lean=10.0, near=(18.0 + nx, 41.6 + ny), far=(19.2 + fx, 41.4 + fy),
                toe=ntoe, far_toe=ftoe, grip=(29.2, 32.0), wind=(84 + 6 * math.sin(2 * ph), 2.4, 2 * ph), tilt=3,
            )
        )  # fmt: skip
    return {"idle": idle, "run": run}


def gunner_frames(scale: float) -> dict[str, list[Image.Image]]:
    out: dict[str, list[Image.Image]] = {}
    for name, poses in gunner_poses().items():
        out[name] = []
        for pose in poses:
            c = Canvas(scale)
            gunner(c, pose)
            out[name].append(c.image())
    return out


def sheet(sets: dict[str, list[Image.Image]], scale: int, bg=(74, 160, 220)) -> Image.Image:
    rows = [frames for frames in sets.values() if frames]
    width = max(sum(f.width * scale + 6 for f in r) for r in rows)
    out = Image.new("RGB", (width, sum(r[0].height * scale + 6 for r in rows)), bg)
    y = 0
    for r in rows:
        x = 0
        for f in r:
            big = f.resize((f.width * scale, f.height * scale), Image.NEAREST)
            out.paste(big, (x, y), big)
            x += big.width + 6
        y += r[0].height * scale + 6
    return out


def write(image: Image.Image, root: str, rel: str) -> None:
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if root == LOW:  # black is their transparency color
        flat = Image.new("RGBA", image.size, (0, 0, 0, 255))
        flat.alpha_composite(image)
        image = flat.convert("RGB")
    elif image.mode == "RGBA" and image.getextrema()[3][0] == 255:  # opaque: quicker to read and to draw
        image = image.convert("RGB")
    image.save(path, optimize=True)


def generate() -> None:
    for root, scale in ((HIGH, 1.0), (LOW, 0.5)):
        for folder, sets in (("player/default", ninja_frames(scale)), ("enemy", gunner_frames(scale))):
            for name, frames in sets.items():
                for i, frame in enumerate(frames):
                    number = f"{i:02d}" if len(frames) > 9 else str(i)
                    write(frame, root, f"entities/{folder}/{name}/{number}.png")
            if root == LOW:  # the editor's spawner tiles: the hitbox column of the first frame
                box, tile = ((6, 7, 14, 22), 0) if folder == "player/default" else ((7, 7, 13, 22), 1)
                write(sets["idle"][0].crop(box), LOW, f"tiles/spawners/{tile}.png")
    write(gun(), HIGH, "gun.png")
    # The page's loading screen steps through the run (packaging/web.tmpl)
    run = ninja_frames(1.0)["run"]
    strip = Image.new("RGBA", (run[0].width * len(run), run[0].height))
    for i, frame in enumerate(run):
        strip.paste(frame, (i * frame.width, 0))
    strip.save(os.path.join(REPO, "packaging", "loading_ninja.png"), optimize=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--preview", default=None, help="write a sheet of all frames here instead")
    args = ap.parse_args()
    if args.preview:
        sheet({**ninja_frames(1), **{f"gunner {k}": v for k, v in gunner_frames(1).items()}}, 5).save(args.preview)
    else:
        generate()


if __name__ == "__main__":
    main()
