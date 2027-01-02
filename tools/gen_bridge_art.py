"""The bridge of level 2: everything of it that is not ground.

The road, its arches and the islands under them are tiles. Behind them stand
these pictures (map_data["scenery"], scripts/background_arch.py): the round far
side of the arches, and a red railing where the road is whole. The pillars under
it are the sky islands' own (scripts/shrine.py), and so is what grows on it.

    pier   half an arch to either side of a pier; the level has most of them
    west   a pier before a gap in the road, its right arch torn off
    east   a pier behind one, its left arch torn off
    lone   a pier between two gaps
    rail   three tiles of railing, set side by side
    stub   the same, broken off at its right end

Places are in tiles, as in tools/gen_galleon_art.py: a pier stands in column 0.

Usage:
    python tools/gen_bridge_art.py [--only NAME] [--low]
"""

from __future__ import annotations

import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools.art_canvas import HIGH, LOW, NIGHT, Canvas, noise, rgb  # noqa: E402
from tools.gen_galleon_art import Ship, T  # noqa: E402

ROAD = -12
# name: first and last column (an odd number of them), top row, the ground row it stands on
PIECES = {
    "pier": (-7, 7, -12, -5),
    "west": (-7, 7, -12, -5),
    "east": (-7, 7, -12, -5),
    "lone": (-7, 7, -12, -5),
    "rail": (-1, 1, -14, -12),
    "stub": (-1, 1, -14, -12),
}

STONE = rgb("232842", "2f3656", "3e4870", "50608a", "6c7ea6")  # in the shade of the road
RING = rgb("2b3150", "3d4668", "55628a", "7486ac", "9db0cc")
RED = rgb("4a1420", "7a1e28", "b0322e", "d8543a", "f48a5a")
GOLD = rgb("6a4020", "a86e2a", "e0ac48", "ffe08a")


class Bridge(Ship):
    def __init__(self, name: str, scale: float) -> None:
        self.x0, x1, self.y0, self.foot = PIECES[name]
        Canvas.__init__(self, (x1 - self.x0 + 1) * T, (self.foot - self.y0) * T + 1, scale)
        # column 0 is a whole tile; its middle is the middle of the pier
        self.tx, self.ty = self.x / T + self.x0 - 0.5, self.y / T + self.y0

    def at(self, tx: float, ty: float) -> tuple:
        return (tx + 0.5 - self.x0) * T, (ty - self.y0) * T

    def masonry(self, on: np.ndarray, ramp: list = STONE, tone: float = 0.45, seed: int = 3) -> None:
        """Blocks of cut stone in courses of 12 pixels."""
        row = np.floor(self.y / 12)
        shift = 13 * (row % 2) + 5 * (row % 3)
        col = np.floor((self.x + shift) / 26)
        u, v = (self.x + shift) % 26, self.y % 12
        shade = noise(col, row, seed) - 0.5
        self.put(on, ramp, tone + 0.34 * shade + 0.14 * (v < 1.5) - 0.3 * ((v >= 11) | (u >= 25)))
        self.grain(on, "x", 0.10, seed, 12)
        moss = noise(np.floor(self.x / 5), np.floor(self.y / 5), seed + 4) > 0.93
        self.blend(on & moss, (74, 122, 84), 0.35)


# --- the bridge ------------------------------------------------------------------------
def arches(c: Bridge, left: bool = True, right: bool = True) -> None:
    """The far side: it shows under the near arches, as they are deep."""
    half = 5.5
    u = (7 - np.abs(c.tx)) / half  # 0 in the crown of an arch, 1 at the pier
    curve = ROAD + 2.7 + 5.5 * (1 - np.sqrt(np.clip(1 - np.minimum(u, 1) ** 2, 0, 1)))
    wall = (c.ty > ROAD + 0.5) & ((c.ty < curve) | (np.abs(c.tx) < 2.05))
    rag = np.round(2 * (0.8 * np.sin(np.round(c.ty * 1.33) * 2.1) + 0.5 * np.sin(np.round(c.ty * 1.33) * 5.3))) / 2
    if not left:
        wall &= c.tx > -3.4 + rag
    if not right:
        wall &= c.tx < 3.4 + rag
    c.masonry(wall)
    ring = wall & (u < 1) & (c.ty > curve - 0.55)  # the arch stones
    angle = np.arctan2(c.ty - (ROAD + 8.2), 7 - np.abs(c.tx))
    c.put(ring, RING, 0.62 - 0.34 * ((angle * 9) % 1 < 0.14))
    c.blend(ring & (c.ty > curve - 0.12), NIGHT, 0.4)
    c.blend(wall & (c.ty < ROAD + 3.4), NIGHT, 0.34 * np.clip(1 - (c.ty - ROAD - 2) / 1.4, 0, 1))


def railing(c: Bridge, end: float = 9.0) -> None:
    """A red railing with gold caps, as on a shrine's bridge, as far as `end`."""
    y = c.ty - ROAD
    on = c.tx + 0.5 < end + 0.3 * np.sin(c.ty * 9)
    for top, high in ((-1.28, 0.2), (-0.74, 0.13)):
        rail = on & (y > top) & (y < top + high)
        c.put(rail, RED, 0.85 - 1.9 * (y - top))
    for x in (-1.25, 0.25):
        post = on & (np.abs(c.tx - x) < 0.15) & (y > -1.5) & (y < 0.1)
        c.put(post, RED, 0.62 - 1.9 * (c.tx - x))
        cap = on & (np.abs(c.tx - x) < 0.24) & (y > -1.74) & (y < -1.5)
        c.put(cap, GOLD, 0.9 - 2.2 * (y + 1.74))
        bar = on & (np.abs(c.tx - x - 0.75) < 0.06) & (y > -1.1) & (y < 0)
        c.put(bar, RED, 0.3)


def pier(c: Bridge) -> None:
    arches(c)


def west(c: Bridge) -> None:
    arches(c, right=False)


def east(c: Bridge) -> None:
    arches(c, left=False)


def lone(c: Bridge) -> None:
    arches(c, left=False, right=False)


def rail(c: Bridge) -> None:
    railing(c)


def stub(c: Bridge) -> None:
    railing(c, 0.9)


DRAW = {
    "pier": pier,
    "west": west,
    "east": east,
    "lone": lone,
    "rail": rail,
    "stub": stub,
}


def main(argv: list | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", choices=sorted(DRAW))
    ap.add_argument("--low", action="store_true", help="leave the HD twins as they are (a quick look)")
    args = ap.parse_args(argv)
    for name in [args.only] if args.only else DRAW:
        for root, scale in ((LOW, 1),) if args.low else ((LOW, 1), (HIGH, 2)):
            cv = Bridge(name, scale)
            DRAW[name](cv)
            path = os.path.join(root, "shrine", "bridge", f"{name}.png")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            cv.image().save(path, optimize=True)
        print(name, f"{cv.w}x{cv.h}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
