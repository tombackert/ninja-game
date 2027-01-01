"""What lies behind the round windows of the bosses' halls (scripts/shrine_hall.py, `Hall.VIEW`).

A view is a few strips, each 640 px wide and as high as the window. They repeat to
the sides and move at a share of the camera's speed, the far ones the least, so the
window opens into a land and not onto a picture. What the camera shows during the
fight is their middle (x = 320).

    shadow_hall   the deep sea: a sun of light, a drowned city, a whale, gates, kelp

Usage:
    python tools/gen_hall_views.py [--preview PATH]
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from typing import Callable

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools import art_air as air  # noqa: E402
from tools.art_canvas import HIGH, LOW, rgb  # noqa: E402
from tools.gen_backdrops import W, Scene, fan, kelp, noise, whale  # noqa: E402

HIGH_PX = 112  # height of a strip
MID = W / 2


class Part(Scene):
    """A piece of `s`, `zoom` times as large around (x, y)."""

    def __init__(self, s: Scene, x: float, y: float, zoom: float) -> None:
        self.k, self.h = s.k * zoom, s.h
        self.x, self.y = (s.x - x) / zoom, (s.y - y) / zoom
        self.rgb, self.on = s.rgb, s.on

    def dx(self, cx: float) -> np.ndarray:
        return self.x - cx


def roof(s: Scene, x: float, y: float, half: float, high: float, tones) -> None:
    """A swept roof, its eaves at `y`."""
    d = np.abs(s.x - x) / half
    top = y - high * np.clip(1 - d, 0, 1) ** 1.7 - 1.6
    m = (d < 1) & (s.y >= top) & (s.y < y - 2.4 * d**3)
    s.put(m, tones, 0.5)
    s.put(m & (s.y < top + 1.2), [tones[-1]])


def pagoda(s: Scene, x: float, base: float, size: float, floors: int, tones) -> None:
    y = base
    for i in range(floors):
        half = size * (1 - i * 0.14)
        s.put((np.abs(s.x - x) < half * 0.56) & (s.y >= y - size * 0.62) & (s.y < y), tones, 0.3)
        for k in (-0.3, 0.3):  # dark openings
            s.put((np.abs(s.x - x - half * k) < half * 0.1) & (s.y >= y - size * 0.4) & (s.y < y - 1), [tones[0]])
        y -= size * 0.58
        roof(s, x, y, half, size * 0.34, tones)
    s.line([(x, y - size * 0.2), (x, y - size * 0.95)], 0.9, 0.5, [tones[-1]])


def torii(s: Scene, x: float, base: float, size: float, tones, lean: float = 0.0) -> None:
    """A gate of two posts, `size` px high."""
    u = s.x - x - (base - s.y) * lean
    up = (base - s.y) / size
    for k in (-0.42, 0.42):
        d = np.abs(u - k * size * (1 - 0.06 * up))
        s.put((d < size * 0.06) & (up >= 0) & (up < 0.95), tones, 0.35 + 0.3 * (u < k * size))
    s.put((np.abs(u) < size * 0.5) & (up > 0.64) & (up < 0.72), tones, 0.35)
    bow = 0.1 * (np.abs(u) / size / 0.64) ** 2
    beam = (np.abs(u) < size * 0.64) & (up > 0.86 + bow) & (up < 1.0 + bow)
    s.put(beam, tones, 0.5)
    s.put(beam & (up > 0.95 + bow), [tones[-1]])


def turned(image: Image.Image, tones) -> Image.Image:
    """The same strip in another light: its dark and bright parts in `tones`."""
    a = np.asarray(image).astype(float)
    light = (a[..., :3] @ (0.3, 0.59, 0.11)) / 255
    at = np.linspace(0, 1, len(tones))
    a[..., :3] = np.dstack([np.interp(light, at, [t[c] for t in tones]) for c in range(3)])
    return Image.fromarray(np.clip(a.round(), 1, 255).astype(np.uint8) * (a[..., 3:] > 0))


# --- the deep sea ---------------------------------------------------------------------
def shadow_sky(s: Scene) -> None:
    air.gradient(s, ((0, (72, 176, 204)), (40, (46, 138, 182)), (112, (22, 86, 134))), 3)
    for color, size in (((84, 180, 208), 52), ((118, 204, 220), 45), ((176, 232, 236), 36), ((228, 250, 246), 31)):
        s.put(np.hypot(s.x - MID, s.y - 56) < size, [color])
    for x, w, lean, a in ((236, 14, 0.5, 0.3), (272, 26, 0.5, 0.34), (322, 12, 0.5, 0.26), (352, 30, 0.5, 0.3),
                          (420, 20, 0.5, 0.3), (510, 34, 0.5, 0.3), (60, 30, 0.5, 0.3),
                          (140, 18, 0.5, 0.3)):  # fmt: skip
        d = np.abs(s.dx(x) - s.y * lean) / (w / 2 * (0.7 + s.y / 150))
        air.blend(s, d < 1, (214, 246, 246), a * np.clip(1 - s.y / 118, 0, 1))


def shadow_far(s: Scene) -> None:
    ground = 99 - 7 * noise(s.x, 64, 3) - 2 * noise(s.x, 15, 4)
    for x, size, floors in ((291, 15, 4), (350, 11, 3), (372, 8, 2), (262, 9, 2), (430, 14, 3), (540, 16, 4),
                            (590, 9, 2), (70, 13, 3), (150, 15, 4), (196, 9, 2)):  # fmt: skip
        pagoda(s, x, 97, size, floors, rgb("2f86ae", "3f9abd", "5db2cc", "9cdbe2"))
    for x, size in ((326, 9), (402, 11), (482, 12), (110, 11), (226, 12)):
        roof(s, x, 94, size, size * 0.5, rgb("2f86ae", "3f9abd", "5db2cc", "9cdbe2"))
    s.put(s.y >= ground, [(40, 132, 172)])
    s.put((s.y >= ground) & (s.y < ground + 1.2), [(120, 204, 216)])
    air.haze(s, 58, 104, (70, 166, 196), 0.6, s.on)


def shadow_whale(s: Scene) -> None:
    tones = rgb("1c5f8c", "2f7ba4", "62aac4", "0e3a62")
    whale(Part(s, 450, 38, 0.62), 0, 0, tones)
    whale(Part(s, 502, 55, 0.24), 0, 0, tones)  # with her calf


def shadow_fish(s: Scene) -> None:
    rng = np.random.default_rng(5)
    for cx, cy, wide, count in ((60, 66, 30, 15), (250, 30, 20, 9), (420, 74, 34, 17), (560, 44, 22, 9)):
        for _ in range(count):
            a, r = rng.uniform(0, math.tau), rng.random() ** 0.6
            x, y, long = cx + math.cos(a) * r * wide, cy + math.sin(a) * r * wide * 0.32, rng.uniform(1.5, 2.3)
            d, up = s.dx(x), np.abs(s.y - y)
            tail = (d > long * 0.7) & (d < long * 1.7) & (up < (d - long * 0.6) * 0.8)
            s.put((np.hypot(d / long, up / (long * 0.4)) < 1) | tail, rgb("1a5680", "2c7298"), rng.random())


def shadow_near(s: Scene) -> None:
    dark = rgb("10405f", "175475", "206a8c", "4798b2")
    ground = 104 - 9 * noise(s.x, 53, 11) - 3 * noise(s.x, 13, 12)
    for x, size, lean in ((338, 44, 0.05), (466, 50, -0.07), (40, 46, 0.04), (190, 38, -0.05)):
        torii(s, x, 103, size, dark, lean)
    for x, high in ((560, 46), (572, 30), (118, 40), (404, 34)):  # broken columns
        s.put((np.abs(s.x - x) < 3.4) & (s.y > 102 - high + noise(s.x * 9, 20, x) * 4) & (s.y < 104), dark,
              0.3 + 0.1 * (x - s.x))  # fmt: skip
    s.put(s.y >= ground, [dark[1]])
    s.put((s.y >= ground) & (s.y < ground + 1.2), [dark[3]])
    air.haze(s, 100, 116, dark[0], 0.8, s.y >= ground + 1.2)
    for x, r in ((300, 9), (366, 8), (386, 10), (236, 9), (510, 11), (80, 9), (146, 10)):
        fan(s, x, 102, r, rgb("2a5f86", "4a86a4"))


def shadow_kelp(s: Scene) -> None:
    leaf = rgb("0c3350", "15506c")
    for i, (x, high) in enumerate(
        ((270, 78), (281, 52), (366, 64), (377, 88), (428, 70), (504, 84), (516, 60), (600, 76), (24, 66), (96, 86),
         (108, 58), (176, 74), (214, 62))):  # fmt: skip
        kelp(s, x, 113, high, leaf, i, 0.8)


VIEWS: dict[str, dict[str, Callable[[Scene], None]]] = {
    "shadow_hall": {
        "sky": shadow_sky,
        "far": shadow_far,
        "whale": shadow_whale,
        "fish": shadow_fish,
        "near": shadow_near,
        "kelp": shadow_kelp,
    },
}


# Views that change their light in the fight: a second picture of every strip, `view_<name>_red`
RED = {"shadow_hall": rgb("14040f", "3a0c24", "7a1a30", "b42e36", "ee6844", "ffb47c", "ffdca8")}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--preview", help="write the strips of each view over each other")
    args = ap.parse_args()
    sheets = []
    for hall, strips in VIEWS.items():
        sheet = Image.new("RGBA", (W * 2, HIGH_PX * 2))
        for name, draw in strips.items():
            for root, k in ((LOW, 1), (HIGH, 2)):
                s = Scene(HIGH_PX, k)
                draw(s)
                path = os.path.join(root, "entities", "boss", hall, f"view_{name}.png")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                s.image().save(path, optimize=True)
                if hall in RED:
                    turned(s.image(), RED[hall]).save(path.replace(".png", "_red.png"), optimize=True)
            sheet.alpha_composite(s.image())
        sheets.append(sheet)
    if args.preview:
        out = Image.new("RGB", (W * 2, HIGH_PX * 2 * len(sheets)))
        for i, sheet in enumerate(sheets):
            out.paste(sheet, (0, i * HIGH_PX * 2))
        out.save(args.preview)


if __name__ == "__main__":
    main()
