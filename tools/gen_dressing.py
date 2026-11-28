#!/usr/bin/env python3
"""Pixel art generator for the dressing along the edges of solid ground.

Tilemap.render dresses every level on its own (scripts/dressing.py): small
things growing on top of the ground and hanging under it, picked by a hash
of the tile's position, so no map has to place them. This draws them:

- `<tileset>-top.png`: what stands on the ground: grass tufts on the sky
  islands, pebbles and moss on stone, dry tufts on sand, rocks and dust on
  Mars, weed and pebbles on the reef.
- `<tileset>-under.png`: what hangs under it: roots and vines under the
  grass islands, stalactites under stone, Mars and sand, kelp under the reef.

Each sprite is 16x16, drawn in colors taken from its tileset's own tiles
(the grass of the top edge, the ground of the inside), with pure black
(0, 0, 0) as the transparency colorkey. A top sprite stands on its bottom
row, an under sprite hangs from its top row. A seeded RNG makes a re-run
reproduce the same files.

Output: data/images/dressing/<tileset>-top.png and -under.png, strips of
16 px frames.

Usage:
    python tools/gen_dressing.py [--preview /path/to/montage.png]
"""

from __future__ import annotations

import argparse
import os
import random

from PIL import Image

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TILES = os.path.join(REPO, "data", "images", "tiles")
OUT_DIR = os.path.join(REPO, "data", "images", "dressing")

T = 16
TRANSPARENT = (0, 0, 0)
TILESETS = ("grass", "stone", "sand", "mars", "reef")
GREENS = [(40, 92, 54), (58, 128, 62), (92, 166, 70), (150, 206, 92)]  # dark -> light
KELP = [(30, 82, 72), (44, 118, 88), (76, 156, 100)]
FLOWERS = [(240, 236, 220), (250, 214, 90), (238, 132, 160), (150, 190, 250)]


def lum(c) -> float:
    return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]


def colors(path: str, rows=None) -> list:
    """The opaque colors of a tile image (in `rows` only), dark -> light."""
    im = Image.open(path).convert("RGB")
    seen = set()
    for y in rows if rows is not None else range(im.height):
        for x in range(im.width):
            c = im.getpixel((x, y))
            if c != TRANSPARENT:
                seen.add(c)
    return sorted(seen, key=lum)


def palette(tileset: str) -> dict:
    """`top`: the colors of the ground's top edge, `body`: its inside."""
    d = os.path.join(TILES, tileset)
    return {"top": colors(os.path.join(d, "1.png"), range(0, 5)), "body": colors(os.path.join(d, "8.png"))}


def shade(cs: list, k: float):
    """The color at share `k` (0 dark .. 1 light) of a dark -> light list."""
    return cs[max(0, min(len(cs) - 1, round(k * (len(cs) - 1))))]


class Sprite:
    def __init__(self):
        self.im = Image.new("RGB", (T, T), TRANSPARENT)

    def px(self, x: int, y: int, c) -> None:
        if 0 <= x < T and 0 <= y < T:
            self.im.putpixel((x, y), tuple(c))


# --- standing on the ground (bottom row = the ground's top) -------------------


def tuft(rng: random.Random, greens: list, flower: bool) -> Sprite:
    s = Sprite()
    cx = rng.randint(5, 10)
    half = rng.randint(2, 4)
    for x in range(cx - half, cx + half + 1):  # a dense clump: a blade on every column
        edge = abs(x - cx) / (half + 0.5)
        h = max(1, round(rng.randint(3, 5) * (1 - 0.6 * edge)))
        lean = -1 if x < cx and h > 2 else (1 if x > cx and h > 2 else 0)
        for i in range(h):
            k = i / max(1, h - 1)
            xx = x + (lean if i == h - 1 else 0)
            s.px(xx, T - 1 - i, shade(greens, 0.45 + 0.55 * k))
    if flower:
        x = cx + rng.randint(-2, 2)
        h = rng.randint(4, 7)
        for i in range(h):
            s.px(x, T - 1 - i, greens[1])
        c = rng.choice(FLOWERS)
        s.px(x, T - 1 - h, c)
        s.px(x - 1, T - h, c)
        s.px(x + 1, T - h, c)
        s.px(x, T - h, (250, 220, 120) if c != (250, 214, 90) else (220, 120, 60))
    return s


def pebbles(rng: random.Random, cs: list, moss=None) -> Sprite:
    s = Sprite()
    for _ in range(rng.randint(1, 3)):
        x = rng.randint(2, 11)
        w = rng.randint(2, 4)
        h = 1 if w < 3 else rng.randint(1, 2)
        for dx in range(w):
            for dy in range(h):
                top = dy == h - 1
                s.px(x + dx, T - 1 - dy, shade(cs, 0.75 if top else 0.45))
        s.px(x + rng.randint(0, w - 1), T - h, shade(cs, 1.0))  # a lit pixel
    if moss:
        x = rng.randint(3, 10)
        for dx in range(rng.randint(2, 4)):
            s.px(x + dx, T - 1, moss[1])
            if rng.random() < 0.5:
                s.px(x + dx, T - 2, moss[2])
    return s


def dust(rng: random.Random, cs: list) -> Sprite:
    """A low drift of grit: a mound two or three rows high."""
    s = Sprite()
    x0 = rng.randint(1, 6)
    w = rng.randint(6, 10)
    for dx in range(w):
        u = (dx + 0.5) / w
        h = 1 + (1 if 0.25 < u < 0.75 else 0) + (1 if 0.4 < u < 0.6 and w > 7 else 0)
        for dy in range(h):
            s.px(x0 + dx, T - 1 - dy, shade(cs, 0.55 + 0.35 * (dy == h - 1)))
    return s


def weed(rng: random.Random, greens: list) -> Sprite:
    """Sea weed: one or two wavy blades."""
    s = Sprite()
    for _ in range(rng.randint(1, 2)):
        x = rng.randint(4, 11)
        h = rng.randint(5, 10)
        phase = rng.random() * 3
        for i in range(h):
            xx = x + (1 if ((i + phase) // 2) % 2 else 0)
            s.px(xx, T - 1 - i, shade(greens, 0.3 + 0.7 * i / h))
    return s


# --- hanging under the ground (top row = the ground's underside) ---------------


def root(rng: random.Random, cs: list) -> Sprite:
    s = Sprite()
    for _ in range(rng.randint(1, 2)):
        x = rng.randint(3, 12)
        n = rng.randint(3, 9)
        for i in range(n):
            s.px(x, i, shade(cs, 0.85 if i < n - 2 else 0.6))
            if i and i % 2 == 0:
                x += rng.choice((-1, 0, 1))
            if i == 2 and rng.random() < 0.5:  # a side root
                d = rng.choice((-1, 1))
                s.px(x + d, i + 1, shade(cs, 0.6))
                s.px(x + 2 * d, i + 2, shade(cs, 0.45))
    return s


def vine(rng: random.Random, greens: list) -> Sprite:
    s = Sprite()
    x = rng.randint(4, 11)
    n = rng.randint(5, 12)
    for i in range(n):
        s.px(x, i, shade(greens, 0.35))
        if i % 3 == 1:
            d = 1 if (i // 3) % 2 else -1
            s.px(x + d, i, shade(greens, 0.8))
    return s


def stalactite(rng: random.Random, cs: list) -> Sprite:
    s = Sprite()
    for _ in range(rng.choice((1, 1, 2))):
        x = rng.randint(3, 11)
        w = rng.choice((3, 3, 5))
        n = rng.randint(3, 8)
        for i in range(n):
            half = max(0, round((w // 2) * (1 - i / n)))
            for dx in range(-half, half + 1):
                k = 0.85 if dx < 0 else (0.35 if dx > 0 else 0.6)
                s.px(x + dx, i, shade(cs, k))
        if rng.random() < 0.3:  # a drop under the tip
            s.px(x, n + 1, shade(cs, 1.0))
    return s


def kelp(rng: random.Random, greens: list) -> Sprite:
    s = Sprite()
    x = rng.randint(4, 11)
    n = rng.randint(4, 10)
    for i in range(n):
        xx = x + (1 if (i // 2) % 2 else 0)
        s.px(xx, i, shade(greens, 0.8 - 0.5 * i / n))
    return s


def build(tileset: str, seed: int) -> tuple[list, list]:
    rng = random.Random(seed)
    p = palette(tileset)
    top, body = p["top"], p["body"]
    rock = body + top
    rock.sort(key=lum)
    if tileset == "grass":
        greens = [c for c in top if c[1] > c[0] and c[1] > c[2]] or GREENS
        greens = sorted(greens, key=lum)
        tops = [tuft(rng, greens, flower=i >= 7) for i in range(10)]
        unders = [root(rng, body + [shade(top, 0.3)]) for _ in range(5)] + [vine(rng, greens) for _ in range(3)]
    elif tileset == "stone":
        tops = [pebbles(rng, rock, moss=GREENS if i % 3 == 0 else None) for i in range(8)]
        unders = [stalactite(rng, rock) for _ in range(6)] + [vine(rng, GREENS) for _ in range(2)]
    elif tileset == "sand":
        dry = [(150, 120, 60), (184, 152, 78), (214, 186, 110)]
        tops = [tuft(rng, dry, flower=False) for _ in range(4)] + [pebbles(rng, rock) for _ in range(3)]
        tops += [dust(rng, top) for _ in range(2)]
        unders = [stalactite(rng, rock) for _ in range(4)] + [root(rng, rock) for _ in range(2)]
    elif tileset == "mars":
        tops = [pebbles(rng, rock) for _ in range(5)] + [dust(rng, top) for _ in range(3)]
        unders = [stalactite(rng, rock) for _ in range(6)]
    elif tileset == "reef":
        tops = [weed(rng, KELP) for _ in range(5)] + [pebbles(rng, rock) for _ in range(3)]
        unders = [kelp(rng, KELP) for _ in range(4)] + [stalactite(rng, rock) for _ in range(2)]
    else:
        raise ValueError(tileset)
    return tops, unders


def strip(sprites: list) -> Image.Image:
    im = Image.new("RGB", (T * len(sprites), T), TRANSPARENT)
    for i, s in enumerate(sprites):
        im.paste(s.im, (i * T, 0))
    return im


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--preview", help="also write a 4x montage of every strip on a sky-blue ground")
    args = ap.parse_args()
    os.makedirs(OUT_DIR, exist_ok=True)
    strips = []
    for i, tileset in enumerate(TILESETS):
        tops, unders = build(tileset, seed=4101 + i)
        for part, sprites in (("top", tops), ("under", unders)):
            im = strip(sprites)
            im.save(os.path.join(OUT_DIR, f"{tileset}-{part}.png"))
            strips.append(im)
        print(f"{tileset}: {len(tops)} top, {len(unders)} under")
    if args.preview:
        w = max(s.width for s in strips)
        sheet = Image.new("RGB", (w, T * len(strips)), (92, 160, 220))
        for i, s in enumerate(strips):
            mask = Image.eval(s.convert("L"), lambda v: 255 if v else 0)
            sheet.paste(s, (0, i * T), mask)
        sheet.resize((sheet.width * 4, sheet.height * 4), Image.NEAREST).save(args.preview)


if __name__ == "__main__":
    main()
