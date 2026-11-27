#!/usr/bin/env python3
"""Pixel art generator for the details drawn over solid tiles' insides.

An autotile's inside (variant 8, solid on all four sides) is one flat
color, so a big block of ground reads as a single slab. Tilemap.render
draws one of these 16x16 overlays over some of those tiles, picked by a
hash of the tile's position (scripts/tilemap.py, `tile_detail`): pebbles,
cracks, strata and roots, and now and then something rarer (a bone in the
sand, ore on Mars, a shell in the reef).

Every overlay is drawn in its tileset's own colors (the inside, its
shadow and its lit edge) and keeps a 1 px margin, so it never touches the
next tile. Pure black (0, 0, 0) is the transparency colorkey, as in the
other generators. A seeded RNG makes a re-run reproduce the same files.

Output: one strip per tileset, data/images/tile_detail/<tileset>.png
(COUNT overlays side by side, 16 px each), and the rare finds in
data/images/tile_detail/<tileset>-rare.png (Tilemap.render shows one of
those on only ~1 in 30 of the detailed tiles). Strips rather than a file
per overlay: the first level start opens every one of them, and each file
open costs up to ~0.3 ms when the OS file cache is cold.

Usage:
    python tools/gen_tile_detail.py [--preview /path/to/montage.png]
"""

from __future__ import annotations

import argparse
import os
import random
import shutil

from PIL import Image

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(REPO, "data", "images", "tile_detail")

T = 16
TRANSPARENT = (0, 0, 0)
# Common overlays per tileset; Tilemap.render picks one for DETAIL_SHARE of the insides
COUNT = 16

# Colors per tileset: b = the inside itself, d = its shadow, l = lit rock,
# h = highlight, a/c = accents of the rare finds. All but a/c come from the
# tileset's own tiles (variants 1, 7 and 8).
PALETTES = {
    "grass": {"b": (70, 33, 31), "d": (52, 23, 24), "l": (98, 53, 48), "h": (148, 85, 66), "a": (214, 200, 170)},
    "stone": {"b": (38, 36, 58), "d": (27, 25, 43), "l": (57, 58, 86), "h": (78, 83, 113), "a": (110, 168, 120)},
    "sand": {"b": (130, 82, 48), "d": (112, 68, 42), "l": (166, 110, 62), "h": (216, 168, 92), "a": (222, 200, 148)},
    "mars": {"b": (104, 38, 32), "d": (80, 26, 28), "l": (140, 58, 42), "h": (182, 80, 50), "a": (240, 150, 98)},
    "reef": {
        "b": (62, 84, 104),
        "d": (44, 60, 80),
        "l": (90, 114, 134),
        "h": (104, 120, 130),
        "a": (214, 198, 156),
        "c": (240, 128, 136),
    },
}

# Stamps: '.' leaves the pixel, any other letter is that palette color
STAMPS = {
    "pebble_s": ["ll", "dd"],
    "pebble_m": [".ll.", "lhll", ".dd."],
    "rock": [".lll.", "lhlll", "lllld", ".ddd."],
    "hole": [".dd.", "dddd", ".ll."],
    "bone": ["a...a", ".aaa.", "a...a"],
    "shell": [".aa.", "a..a", "a.aa", ".a.."],
    "ore": ["..a", ".ah", "aa."],
    "coral": ["c.c", ".c.", ".c."],
    "moss": [".a.", "aaa"],
}

# What each tileset's insides show: (weight, kind). Kinds are stamps or the
# procedural ones in DRAW. Weight 1 marks a rare find: drawn once, into RARE_DIR.
RECIPES = {
    "grass": [(4, "speckle"), (4, "pebbles"), (3, "root"), (2, "crack"), (2, "rock"), (1, "bone")],
    "stone": [(5, "brick"), (4, "speckle"), (3, "crack"), (2, "pebbles"), (1, "moss")],
    "sand": [(5, "strata"), (4, "speckle"), (3, "pebbles"), (2, "rock"), (1, "bone"), (1, "shell")],
    "mars": [(4, "strata"), (4, "speckle"), (3, "pebbles"), (2, "crack"), (2, "hole"), (1, "ore")],
    "reef": [(5, "hole"), (4, "speckle"), (3, "strata"), (2, "pebbles"), (1, "shell"), (1, "coral")],
}


class Canvas:
    def __init__(self, pal: dict) -> None:
        self.pal = pal
        self.img = Image.new("RGB", (T, T), TRANSPARENT)
        self.px = self.img.load()

    def put(self, x: int, y: int, key: str) -> None:
        # 1 px margin: nothing touches the neighbouring tile
        if 1 <= x < T - 1 and 1 <= y < T - 1:
            self.px[x, y] = self.pal[key]

    def stamp(self, rows: list[str], x: int, y: int) -> None:
        for dy, row in enumerate(rows):
            for dx, ch in enumerate(row):
                if ch != ".":
                    self.put(x + dx, y + dy, ch)

    def free(self, x: int, y: int, w: int, h: int) -> bool:
        return all(
            self.px[i, j] == TRANSPARENT for i in range(x, x + w) for j in range(y, y + h) if 0 <= i < T and 0 <= j < T
        )


def _spot(rng: random.Random, w: int, h: int) -> tuple[int, int]:
    return rng.randint(1, T - 1 - w), rng.randint(1, T - 1 - h)


def draw_stamp(c: Canvas, rng: random.Random, name: str) -> None:
    rows = STAMPS[name]
    w, h = len(rows[0]), len(rows)
    for _ in range(12):
        x, y = _spot(rng, w, h)
        if c.free(x - 1, y - 1, w + 2, h + 2):
            c.stamp(rows, x, y)
            return


def draw_speckle(c: Canvas, rng: random.Random) -> None:
    for _ in range(rng.randint(3, 5)):
        c.put(rng.randint(1, T - 2), rng.randint(1, T - 2), rng.choice("ddl"))


def draw_pebbles(c: Canvas, rng: random.Random) -> None:
    for _ in range(rng.randint(2, 3)):
        draw_stamp(c, rng, rng.choice(("pebble_s", "pebble_s", "pebble_m")))


def draw_strata(c: Canvas, rng: random.Random) -> None:
    """One or two flat dashes of the shadow color, as the tiles' own strata."""
    for _ in range(rng.randint(1, 2)):
        n = rng.randint(3, 6)
        x, y = _spot(rng, n, 1)
        for i in range(n):
            c.put(x + i, y, "d")
        if rng.random() < 0.5:  # a lit pixel above its left end
            c.put(x, y - 1, "l")


def draw_crack(c: Canvas, rng: random.Random) -> None:
    """A 1 px dark line that wanders sideways, with a short branch."""
    x, y = rng.randint(2, 6), rng.randint(3, 12)
    branch_at = rng.randint(2, 4)
    for i in range(rng.randint(6, 9)):
        c.put(x, y, "d")
        if i == branch_at:
            bx, by = x, y
            for _ in range(2):
                by += rng.choice((-1, 1))
                c.put(bx, by, "d")
        x += 1
        if rng.random() < 0.45:
            y += rng.choice((-1, 1))
            c.put(x, y, "d")


def draw_root(c: Canvas, rng: random.Random) -> None:
    """A thin root growing down through the dirt, with a side shoot."""
    x, y = rng.randint(4, 11), 1
    for i in range(rng.randint(7, 11)):
        c.put(x, y, "l")
        if i == 3:
            c.put(x + 1, y + 1, "l")
            c.put(x + 2, y + 2, "l")
        y += 1
        if rng.random() < 0.35:
            x += rng.choice((-1, 1))


def draw_brick(c: Canvas, rng: random.Random) -> None:
    """Part of a brick's outline: a dark seam with a lit bevel under it and a
    short vertical joint, as on the stone tiles' edges."""
    n = rng.randint(7, 11)
    x, y = _spot(rng, n, 5)
    for i in range(n):
        c.put(x + i, y, "d")
        c.put(x + i, y + 1, "l")
    jx = x + rng.randint(2, n - 3)
    for j in range(1, rng.randint(3, 5)):
        c.put(jx, y + j, "d")
        c.put(jx + 1, y + j, "l")


DRAW = {
    "speckle": draw_speckle,
    "pebbles": draw_pebbles,
    "strata": draw_strata,
    "crack": draw_crack,
    "root": draw_root,
    "brick": draw_brick,
}


def _pick(rng: random.Random, recipe) -> str:
    r = rng.uniform(0, sum(w for w, _ in recipe))
    for w, kind in recipe:
        r -= w
        if r <= 0:
            return kind
    return recipe[-1][1]


def _draw(kind: str, pal: dict, rng: random.Random, common: list[str]) -> Image.Image:
    c = Canvas(pal)
    if kind in DRAW:
        DRAW[kind](c, rng)
    else:
        draw_stamp(c, rng, kind)
    # Sometimes a second, smaller detail next to the first
    if kind in common and rng.random() < 0.3:
        extra = rng.choice(common)
        if extra in ("speckle", "pebbles"):
            DRAW[extra](c, rng)
    return c.img


def build(tileset: str, seed: int) -> tuple[list[Image.Image], list[Image.Image]]:
    """(common overlays, rare finds) of `tileset`."""
    rng = random.Random(seed)
    pal = PALETTES[tileset]
    recipe = RECIPES[tileset]
    weighted = [(w, k) for w, k in recipe if w > 1]
    common = [k for _, k in weighted]
    rare = [_draw(k, pal, rng, common) for w, k in recipe if w == 1]
    kinds = [_pick(rng, weighted) for _ in range(COUNT)]
    return [_draw(k, pal, rng, common) for k in kinds], rare


def strip_path(tileset: str, rare: bool = False) -> str:
    return os.path.join(OUT_DIR, f"{tileset}{'-rare' if rare else ''}.png")


def strip(images: list[Image.Image]) -> Image.Image:
    """`images` side by side, in order."""
    out = Image.new("RGB", (T * len(images), T), TRANSPARENT)
    for n, img in enumerate(images):
        out.paste(img, (n * T, 0))
    return out


def unstrip(path: str) -> list[Image.Image]:
    img = Image.open(path).convert("RGB")
    return [img.crop((n * T, 0, n * T + T, T)) for n in range(img.width // T)]


def generate() -> None:
    shutil.rmtree(OUT_DIR, ignore_errors=True)
    os.makedirs(OUT_DIR)
    for i, tileset in enumerate(PALETTES):
        common, rare = build(tileset, seed=1000 + i)
        strip(common).save(strip_path(tileset))
        strip(rare).save(strip_path(tileset, rare=True))
    print(f"tile details generated in {os.path.relpath(OUT_DIR, REPO)}")


def make_preview(path: str, scale: int = 6) -> None:
    """Each tileset: its plain inside, then every overlay on it, rare finds last."""
    rows = list(PALETTES)
    cols = COUNT + 1 + max(sum(w == 1 for w, _ in r) for r in RECIPES.values())
    canvas = Image.new("RGB", (cols * (T + 2) * scale, len(rows) * (T + 2) * scale), (255, 0, 255))
    for r, tileset in enumerate(rows):
        base = Image.open(os.path.join(REPO, "data", "images", "tiles", tileset, "8.png")).convert("RGB")
        overlays = unstrip(strip_path(tileset)) + unstrip(strip_path(tileset, rare=True))
        for n in range(len(overlays) + 1):
            tile = base.copy()
            if n:
                over = overlays[n - 1]
                mask = Image.eval(over.convert("L"), lambda v: 255 if v else 0)
                tile.paste(over, (0, 0), mask)
            canvas.paste(tile.resize((T * scale, T * scale), Image.NEAREST), (n * (T + 2) * scale, r * (T + 2) * scale))
    canvas.save(path)
    print(f"preview saved: {path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", default=None, help="optional montage output path")
    args = ap.parse_args()
    generate()
    if args.preview:
        make_preview(args.preview)
