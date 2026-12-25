"""Pixel art generator for the store's weapons and gear.

Player skins are drawn by tools/gen_skins.py, coins and item blocks by
tools/gen_hazard_art.py.

The checkpoint banner (tiles/collectables/checkpoint, furled and hoisted)
is drawn the same way. `--only checkpoint` writes just those.

Weapons and gear (data/images/weapons, data/images/gear, star.png) are
hand-authored pixel grids with a dark outline so they read against every
background at the ninja's 14x18 scale. The sword slash (weapons/slash) is
computed: a crescent that sweeps from top to bottom over 4 frames.
scripts/item_fx.py draws them on the ninja, in a level and in the store.
HD graphics shows the same things drawn at two pixels per game pixel (`FINE`,
data/images_hd).
Pure black (0,0,0) is the transparency colorkey used by AssetManager, so
sprites avoid it except for intentionally transparent pixels.

Usage:
    python tools/gen_pixel_art.py [--preview /path/to/montage.png]
"""

from __future__ import annotations

import argparse
import math
import os

from gen_figures import BONE, GOLD, HIGH, Canvas, rgb
from gen_hazard_art import heart_at, outline
from PIL import Image

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMG_DIR = os.path.join(REPO, "data", "images")

# --- Weapon / effect sprites -------------------------------------------------
# Grid legend: '.' = transparent (black colorkey), letters = palette entries.
SPRITE_COLORS = {
    "Y": (214, 168, 44),  # gold finial
    "W": (245, 248, 252),  # banner emblem
    "P": (92, 62, 38),  # pole wood, shadow side
    "Q": (150, 108, 62),  # pole wood, lit side
    "R": (78, 80, 94),  # stone base, dark
    "T": (126, 128, 142),  # stone base, light
    "A": (118, 114, 126),  # furled cloth
    "a": (80, 76, 90),  # furled cloth, folds
    "E": (40, 184, 158),  # banner teal
    "e": (22, 118, 104),  # banner teal, shade
    "L": (148, 236, 212),  # banner teal, light
}

SPRITES: dict = {}


_POLE = "....QP.........."
_BASE = ["...RTTR.........", "..RTTTTR........", "..RRRRRR........"]
# Checkpoint banner (16x32, drawn from its top-left; the lower half stands
# on the ground): 0 furled at the foot of the pole, 1 hoisted once touched.
CHECKPOINT = {
    "tiles/collectables/checkpoint/0.png": [
        "....aa..........",
        "....aa..........",
    ]
    + [_POLE] * 17
    + [
        "....QPAa........",
        "....QPAAa.......",
        "....QPAaAa......",
        "....QPAAaA......",
        "....QPaAAa......",
        "....QPAaAa......",
        "....QPAAa.......",
        "....QPAa........",
        "....QPa.........",
        _POLE,
    ]
    + _BASE,
    "tiles/collectables/checkpoint/1.png": [
        "....YY..........",
        "....YY..........",
        "....QPLEEEEEEEe.",
        "....QPLEEEEEEEe.",
        "....QPLEEWWEEEe.",
        "....QPLEWLLWEEe.",
        "....QPLEWLLWEEe.",
        "....QPLEEWWEEEe.",
        "....QPLEEEEEEEe.",
        "....QPLEEEEEEEe.",
        "....QPLEEEeEEEe.",
        "....QPLEEe.eEEe.",
        "....QPLEe...eEe.",
        "....QPLe.....ee.",
    ]
    + [_POLE] * 15
    + _BASE,
}
SPRITES.update(CHECKPOINT)

# --- Weapons and gear --------------------------------------------------------
# Own palette: a dark outline (O) around shaded metal, wood, lacquer and gold.
ITEM_COLORS = {
    "O": (26, 22, 38),  # outline
    "K": (62, 66, 84),  # steel, shadow
    "G": (112, 120, 140),  # steel
    "S": (176, 186, 206),  # steel, lit
    "W": (244, 248, 255),  # gleam
    "B": (92, 54, 30),  # wood, shadow
    "b": (150, 96, 52),  # wood
    "Y": (240, 190, 60),  # gold
    "y": (170, 116, 30),  # gold, shadow
    "M": (255, 238, 150),  # gold, lit
    "R": (200, 40, 52),  # lacquer red
    "r": (120, 20, 36),  # lacquer red, shadow
    "N": (80, 190, 255),  # energy blue
    "n": (40, 96, 190),  # deep blue
    "C": (150, 232, 255),  # cyan glow
    "c": (64, 150, 222),  # cyan, shadow
    "L": (226, 222, 255),  # moon silver
    "l": (160, 152, 214),  # moon silver, shadow
    "h": (110, 150, 70),  # crate green
    "g": (70, 100, 48),  # crate green, shadow
    "w": (244, 232, 204),  # target cream
}

ITEM_SPRITES = {
    # Pistol, held at the grip (x2, y4)
    "weapons/pistol.png": [
        ".OOOOOOOO.",
        "OSWWWSSSSO",
        "OGGGGGGGKO",
        "OKKbKOOOO.",
        ".ObbOKO...",
        ".OBbOO....",
        ".OBBO.....",
        "..OO......",
    ],
    # Rifle: scope, long barrel, wooden stock against the shoulder
    "weapons/rifle.png": [
        ".......OOOOOO.....",
        "......ONWSSSKO....",
        "OO.....OOKKOO.....",
        "ObOO..OOOOOOOOOOOO",
        "ObbbOOGSWWSSSSSSWO",
        "ObbbbbGGGGGGGGGGKO",
        "OBBbbbKKKKOKKOOOOO",
        "OBBBOOOKbOOOKO....",
        "OOOO..OBbO.OO.....",
        "......OBO.........",
        "......OO..........",
    ],
    # Katana: red-wrapped hilt, gold guard, blade with a gleaming edge
    "weapons/katana.png": [
        ".....OO..........",
        ".OOOOYOOOOOOOOO..",
        "ORrRrYOWSSSSSSSWO",
        "OrRrRYOGGGGGGGOO.",
        ".OOOOYOOOOOOOO...",
        ".....OO..........",
    ],
    # Grappling hook pointing forward: gold rope ring, three prongs
    "weapons/hook.png": [
        "......OO...",
        ".....OWSO..",
        "......OOSO.",
        "OOOOOOOOOSO",
        "OYOGSSSSSWO",
        "OOOOOOOOOSO",
        "......OOSO.",
        ".....OGKO..",
        "......OO...",
    ],
    # Shuriken (players and throwing enemies); spins in flight
    "star.png": [
        "....O....",
        "...OWO...",
        "...OSO...",
        ".OOOSGOO.",
        "OWSSOGGKO",
        ".OOGGKOO.",
        "...OKO...",
        "...OKO...",
        "....O....",
    ],
    # Ammo crate (store card)
    "weapons/ammo.png": [
        ".OWO.OWO.OWO.",
        ".OYO.OYO.OYO.",
        "OOyOOOyOOOyOO",
        "OhhhhhhhhhhgO",
        "OhOOOOOOOOOgO",
        "OhOWWWWWWWOgO",
        "OhOOOOOOOOOgO",
        "OhhhhhhhhhhgO",
        "OgggggggggggO",
        "OOOOOOOOOOOOO",
    ],
    # Straw target the store's weapon cards shoot at
    "weapons/target.png": [
        "..OOOO..",
        ".OwwwwO.",
        "OwRRRRwO",
        "OwRwwRwO",
        "OwRwwRwO",
        "OwRRRRwO",
        ".OwwwwO.",
        "..OOOO..",
        "...ObO..",
        "...ObO..",
        "...ObO..",
        "...OBO..",
        "...ObO..",
        "..OBbBO.",
        ".OBBBBBO",
    ],
    # Shield crest (store icon; in a level it is a bubble)
    "gear/shield.png": [
        "OOOOOOOOO",
        "OWWCCCCcO",
        "OWCNNNNcO",
        "OCNNWNNcO",
        "OCNWWWNcO",
        "OCNNWNNcO",
        ".OcNNNcO.",
        ".OccNccO.",
        "..OcncO..",
        "...OcO...",
        "....O....",
    ],
    # Moon boot: silver with a blue cuff, a gold crescent and a glowing sole
    "gear/moon_boots.png": [
        ".OOOOOO...",
        ".OnnnnO...",
        ".OLLYlO...",
        ".OLYLlO...",
        ".OLYLlO...",
        ".OLLYlOOO.",
        ".OLLLLLLlO",
        ".OLLLLLLlO",
        ".OCCCCCCCO",
        "..OOOOOOO.",
    ],
    # Horseshoe magnet with silver poles
    "gear/magnet.png": [
        "..OOOOO..",
        ".ORRRRRO.",
        "ORRWrrRRO",
        "ORrOOOrRO",
        "ORRO.ORRO",
        "ORRO.ORRO",
        "OSSO.OSSO",
        "OWSO.OWSO",
        "OOOO.OOOO",
    ],
    # Omamori: a red lucky charm pouch with a gold knot and emblem
    "gear/omamori.png": [
        "..OOOO..",
        ".OY..YO.",
        ".OYOOYO.",
        "..OYYO..",
        ".OOYYOO.",
        ".ORRRRO.",
        "ORWRRRrO",
        "ORRYYRrO",
        "ORYMMYrO",
        "ORRYYRrO",
        "ORRRRRrO",
        "OrrrrrrO",
        ".OOOOOO.",
    ],
    # Heart the charm sends up when it grants its extra life
    "gear/heart.png": [
        ".OO.OO.",
        "ORWORRO",
        "ORRRRrO",
        ".ORRrO.",
        "..ORO..",
        "...O...",
    ],
}


# Glyphs drawn as white pixels and outlined automatically
GLYPHS = {
    # "+1" next to the charm's heart
    "gear/plus_one.png": [
        "....W.",
        ".W.WW.",
        "WWW.W.",
        ".W..W.",
        "...WWW",
    ],
}


def _outlined(mask) -> list:
    """Pad a glyph by one pixel and ring its white pixels with the outline."""
    w, h = max(len(r) for r in mask) + 2, len(mask) + 2
    on = {(x + 1, y + 1) for y, row in enumerate(mask) for x, ch in enumerate(row) if ch == "W"}
    near = {(x + dx, y + dy) for x, y in on for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
    return ["".join("W" if (x, y) in on else "O" if (x, y) in near else "." for x in range(w)) for y in range(h)]


def _slash_frames(k: int = 1) -> list:
    """Sword slash: a crescent sweeping from above to below the blade, then
    fading (4 frames, 13x22 at `k` pixels per game pixel, drawn facing right)."""
    w, h = 13 * k, 22 * k
    cx, cy, radius, squash = -4.0, 11.0, 16.0, 0.7
    sweeps = [(-70, -15, 255), (-70, 30, 255), (-70, 70, 255), (-70, 70, 140)]
    frames = []
    for start, end, alpha in sweeps:
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        for y in range(h):
            for x in range(w):
                dx, dy = (x + 0.5) / k - cx, ((y + 0.5) / k - cy) / squash
                r = math.hypot(dx, dy)
                ang = math.degrees(math.atan2(dy, dx))
                if not start <= ang <= end:
                    continue
                # thick in the middle of the swing, thin at its ends
                thick = 1.2 + 3.8 * math.cos(math.radians(ang / 70 * 90))
                depth = radius - r
                if not 0 <= depth <= thick:
                    continue
                lead = end - ang < 14 and alpha == 255
                if depth < (1.1 if k == 1 else 0.8) or lead:
                    col = (255, 255, 255)
                elif depth < thick * 0.6:
                    col = (170, 232, 255)
                else:
                    col = (90, 170, 240)
                a = alpha if depth < thick * 0.6 else alpha * 3 // 4
                img.putpixel((x, y), col + (a,))
        frames.append(img)
    return frames


def _grid_image(grid, colors) -> Image.Image:
    w = max(len(r) for r in grid)
    img = Image.new("RGBA", (w, len(grid)), (0, 0, 0, 0))
    for y, row in enumerate(grid):
        for x, ch in enumerate(row):
            if ch != ".":
                img.putpixel((x, y), colors[ch] + (255,))
    return img


def _save(name: str, img: Image.Image, root: str = IMG_DIR) -> None:
    os.makedirs(os.path.dirname(os.path.join(root, name)), exist_ok=True)
    img.save(os.path.join(root, name), optimize=root == HIGH)
    print(f"sprite '{name}' ({img.width}x{img.height}) generated")


# Super Star & Start Pass icons (gear/)
NEW_GEAR_SPRITES = {
    "gear/super_star.png": [
        ".....OO.....",
        "....OMMO....",
        "....OMWO....",
        ".OOOMMWMOOO.",
        "OMMMWWWWMMYO",
        ".OYYWWWWYYO.",
        "..OYYWWYYO..",
        "..OYYYYYYO..",
        ".OYYYO.OYYO.",
        ".OYYO...OYYO",
        "..OO.....OO.",
    ],
    "gear/start_token.png": [
        "..OOOOOOOO..",
        ".OMYYYYYYMO.",
        "OMORRRRRROMO",
        "OORRWMMWRROO",
        ".ORRWMMWRRO.",
        ".ORRWWWWWRRO",
        ".ORRRRRRRRO.",
        "OMORRRRRROMO",
        ".OMYYYYYYMO.",
        "..OOOOOOOO..",
    ],
}


# --- The same things at two pixels per game pixel (HD graphics) ----------------------
# Each picture is twice as large as its grid above and has its parts in the same places:
# scripts/item_fx.py holds, turns and fires both alike.

STEEL = rgb("2c3350", "5a6484", "8e9ab4", "c4d0e0", "ffffff")
DARK = rgb("16182c", "272b46", "3f4668", "646e92")
WALNUT = rgb("4a2820", "7a4630", "a86a44", "d49a66")
RED = rgb("5c1230", "98203c", "d43a48", "ff7c6c")
BLUE = rgb("163a7c", "2468c0", "46a4f0", "a0e4ff", "ffffff")
SILVER = rgb("625c94", "938ec4", "c4c0ec", "ecebff", "ffffff")
SPARK = rgb("ffffff")


def _line(c, points, r, ramp, contact=0.0) -> None:
    c.limb(points, [r] * len(points), ramp, contact)


def pistol(c: Canvas) -> None:
    c.limb([(5.0, 8.0), (3.6, 13.0)], [2.3, 2.5], WALNUT)
    _line(c, [(2.6, 11.0), (4.6, 11.6)], 0.4, WALNUT[:1])
    _line(c, [(8.0, 7.4), (9.6, 9.6), (7.0, 10.0)], 0.6, DARK[2:])
    c.shape([(2, 5.4), (17.6, 5.4), (17.6, 7.6), (2, 7.6)], DARK, 0.6)
    c.shape([(1.6, 2.4), (18.4, 2.4), (18.4, 5.6), (1.6, 5.6)], STEEL, 0.6, (0.0, -0.16), 0.4)
    for x in (3.6, 5.2, 6.8):
        c.shape([(x, 3.4), (x + 0.8, 3.4), (x + 0.8, 5.6), (x, 5.6)], STEEL[:1], 0)
    c.shape([(15.6, 1.4), (17.0, 1.4), (17.0, 2.4), (15.6, 2.4)], DARK, 0.8)


def rifle(c: Canvas) -> None:
    c.shape([(1.4, 7.0), (4.6, 7.6), (11.4, 9.2), (13.6, 13.4), (8.0, 13.6), (1.6, 16.8)], WALNUT, 0.6, (0.0, -0.07))
    c.shape([(1.0, 7.0), (2.4, 7.0), (2.4, 16.6), (1.0, 16.8)], DARK, 0.5)
    c.limb([(14.6, 13.0), (13.2, 18.0)], [1.9, 2.0], WALNUT)
    c.shape([(19.0, 13.0), (23.0, 13.0), (23.6, 17.6), (20.2, 17.6)], DARK, 0.7, (0.03, 0))
    c.shape([(10.8, 9.4), (25.0, 9.4), (25.0, 13.4), (10.8, 13.4)], STEEL, 0.5, (0.0, -0.13), 0.4)
    c.shape([(24.0, 11.0), (32.0, 11.0), (32.0, 13.6), (24.0, 13.6)], WALNUT, 0.55, (0.0, -0.15), 0.3)
    _line(c, [(25.0, 9.6), (34.4, 9.6)], 1.0, STEEL)
    c.shape([(33.0, 8.0), (35.0, 8.0), (35.0, 11.4), (33.0, 11.4)], DARK, 0.7, (0, -0.1))
    _line(c, [(15.4, 7.0), (15.4, 9.0)], 0.7, DARK)
    _line(c, [(20.4, 7.0), (20.4, 9.0)], 0.7, DARK)
    c.limb([(13.4, 4.6), (22.4, 4.6)], [1.7, 2.1], DARK, 0.4)
    c.limb([(23.2, 4.4), (23.3, 4.4)], [1.7, 1.7], BLUE, 0.0)


def katana(c: Canvas) -> None:
    c.shape([(11.4, 3.6), (28.0, 3.2), (32.8, 4.2), (30.0, 7.6), (11.4, 7.8)], STEEL, 0.62, (0.0, -0.07))
    c.shape([(11.4, 6.2), (29.6, 5.8), (30.6, 6.6), (29.4, 7.8), (11.4, 8.0)], STEEL, 0.3)
    _line(c, [(12.0, 4.2), (30.6, 4.0)], 0.5, SPARK)
    c.limb([(1.8, 5.6), (9.6, 5.4)], [1.9, 1.8], RED)
    for x in (2.8, 5.4, 8.0):  # the wrapping's diamonds
        _line(c, [(x - 0.9, 5.4), (x, 4.6), (x + 0.9, 5.4), (x, 6.2), (x - 0.9, 5.4)], 0.35, GOLD[3:])
    c.limb([(10.6, 1.8), (10.6, 9.4)], [1.1, 1.1], GOLD, 0.4)
    c.limb([(1.0, 5.6), (1.1, 5.6)], [1.3, 1.3], GOLD, 0.0)


def hook(c: Canvas) -> None:
    for way in (-1, 1):
        points = [(13.0, 8.6 + way), (17.0, 8.6 + way * 2.6), (16.4, 8.6 + way * 5.4), (12.4, 8.6 + way * 7.0)]
        c.limb(points, [1.0, 1.5, 1.3, 0.4], STEEL, 0.3)
    c.limb([(6.0, 8.6), (16.0, 8.6), (20.6, 8.6)], [1.2, 1.7, 0.5], STEEL, 0.4)
    c.limb([(6.4, 8.6), (8.4, 8.6)], [1.9, 1.9], DARK, 0.3)
    for k in range(12):  # the rope's ring
        a, b = k * math.tau / 12, (k + 1) * math.tau / 12
        _line(
            c,
            [(3.2 + 1.9 * math.cos(a), 8.6 + 1.9 * math.sin(a)), (3.2 + 1.9 * math.cos(b), 8.6 + 1.9 * math.sin(b))],
            0.65,
            GOLD,
        )


def shuriken(c: Canvas) -> None:
    for k in range(4):
        a = k * math.pi / 2
        tip = (8.5 + 7.6 * math.cos(a), 8.5 + 7.6 * math.sin(a))
        for side, tone in ((1, 0.85 if k in (2, 3) else 0.45), (-1, 0.65 if k in (0, 3) else 0.3)):
            b = a + side * math.pi / 4
            c.shape([(8.5, 8.5), tip, (8.5 + 3.0 * math.cos(b), 8.5 + 3.0 * math.sin(b))], STEEL, tone)
    c.limb([(8.5, 8.5), (8.6, 8.5)], [1.7, 1.7], DARK, 0)
    c.limb([(8.5, 8.5), (8.6, 8.5)], [0.8, 0.8], GOLD[2:], 0)


def ammo(c: Canvas) -> None:
    for x in (5.0, 13.0, 21.0):
        c.limb([(x, 2.6), (x, 6.0)], [1.4, 1.9], GOLD)
        c.limb([(x, 1.6), (x, 2.8)], [0.6, 1.3], STEEL, 0.3)
    green = rgb("33502e", "527a3e", "78a450", "a4cc70")
    c.shape([(1.0, 5.4), (25.0, 5.4), (25.0, 18.6), (1.0, 18.6)], green, 0.55, (0.0, -0.035), 0.5)
    c.shape([(1.0, 5.4), (25.0, 5.4), (25.0, 7.0), (1.0, 7.0)], green, 0.9)
    c.shape([(5.0, 9.6), (21.0, 9.6), (21.0, 14.6), (5.0, 14.6)], BONE, 0.65, (0, -0.05), 0.4)
    for x in (8.4, 13.0, 17.6):
        c.limb([(x - 1.0, 12.0), (x + 0.6, 12.0)], [0.8, 0.8], GOLD[:3], 0)
    for x in (2.8, 22.6):
        for y in (8.6, 16.4):
            c.limb([(x, y), (x + 0.1, y)], [0.8, 0.8], STEEL[2:], 0.4)


def target(c: Canvas) -> None:
    c.limb([(7.6, 14.0), (7.6, 27.0)], [1.5, 1.6], WALNUT)
    c.shape([(3.0, 26.4), (12.6, 26.4), (14.4, 29.0), (1.2, 29.0)], WALNUT, 0.55, (0, -0.1), 0.4)
    for r, ramp in (
        (7.0, rgb("a08458", "d8c090", "f4e6c0")),
        (5.0, RED[1:]),
        (3.0, rgb("d8c090", "f4e6c0", "fffbe8")),
        (1.3, RED[1:]),
    ):
        c.limb([(7.5, 8.0), (7.6, 8.0)], [r, r], ramp, 0.3 if r == 7.0 else 0)


def crest(c: Canvas) -> None:
    outer = [(1.4, 1.6), (9.0, 0.8), (16.6, 1.6), (16.4, 11.0), (13.4, 16.6), (9.0, 20.6), (4.6, 16.6), (1.6, 11.0)]
    c.shape(outer, SILVER, 0.6, (0.02, -0.03))
    inner = [(9.0 + (x - 9.0) * 0.74, 9.8 + (y - 9.8) * 0.76) for x, y in outer]
    c.shape(inner, BLUE[:4], 0.42, (0.02, -0.035), 0.3)
    c.shape([p for p in inner if p[0] >= 9.0], BLUE[:4], 0.28, (0.0, -0.03))
    _line(c, [(8.6, 5.0), (8.6, 13.4)], 0.9, SPARK)
    _line(c, [(5.6, 8.4), (11.8, 8.4)], 0.9, SPARK)


def moon_boots(c: Canvas) -> None:
    c.limb([(6.6, 5.0), (6.6, 12.4)], [3.8, 3.9], SILVER)
    c.limb([(7.0, 13.6), (14.4, 14.0)], [3.4, 2.7], SILVER, 0.25)
    c.shape([(2.4, 1.6), (11.0, 1.6), (11.0, 5.0), (2.4, 5.0)], BLUE[:4], 0.5, (0.02, -0.1), 0.4)
    c.shape([(2.6, 15.6), (17.2, 15.6), (17.0, 18.4), (3.0, 18.4)], BLUE[2:], 0.5, (0.0, -0.12), 0.35)
    c.limb([(7.4, 9.4), (7.5, 9.4)], [2.3, 2.3], GOLD[2:], 0)
    c.limb([(8.6, 8.8), (8.7, 8.8)], [1.9, 1.9], SILVER[2:], 0)


def horseshoe(c: Canvas) -> None:
    arc = [(8.6 - 5.4 * math.cos(math.pi * k / 10), 7.4 - 5.2 * math.sin(math.pi * k / 10)) for k in range(11)]
    _line(c, [(3.2, 13.0), *arc, (14.0, 13.0)], 2.3, RED)
    for x in (3.2, 14.0):
        c.shape([(x - 2.3, 12.4), (x + 2.4, 12.4), (x + 2.4, 16.6), (x - 2.3, 16.6)], STEEL, 0.66, (0.05, -0.04), 0.35)


def charm(c: Canvas) -> None:
    for way in (-1, 1):  # the cord's loop and bow
        _line(c, [(7.6, 8.0), (7.6 + way * 3.0, 5.4), (7.6 + way * 2.6, 2.2), (7.6, 1.6)], 0.8, GOLD)
        _line(c, [(7.6, 8.4), (7.6 + way * 3.8, 8.0), (7.6 + way * 3.4, 9.8), (7.6, 9.0)], 0.7, GOLD, 0.2)
    c.shape(
        [(3.8, 10.4), (11.6, 10.4), (14.4, 13.4), (14.4, 24.4), (1.2, 24.4), (1.2, 13.4)], RED, 0.6, (0.02, -0.035), 0.4
    )
    _line(c, [(2.6, 22.6), (13.2, 22.6)], 0.5, GOLD[1:3])
    c.shape([(7.7, 12.4), (11.0, 16.8), (7.7, 21.2), (4.6, 16.8)], GOLD, 0.7, (0.03, -0.06), 0.3)
    c.shape([(7.7, 14.8), (9.2, 16.8), (7.7, 18.8), (6.4, 16.8)], RED, 0.3)


def super_star(c: Canvas) -> None:
    def ring(outer: float, inner: float) -> list:
        out = []
        for k in range(10):
            a, r = -math.pi / 2 + k * math.pi / 5, inner if k % 2 else outer
            out.append((11.6 + r * math.cos(a), 11.6 + r * math.sin(a)))
        return out

    points = ring(10.6, 5.0)
    c.shape(points, GOLD, 0.6)
    for k in range(10):  # each arm has a lit and a shaded side
        a, b = points[k], points[(k + 1) % 10]
        lean = (a[0] + b[0] - 23.2) * 0.42 - (a[1] + b[1] - 23.2) * 0.91
        c.shape([(11.6, 11.6), a, b], GOLD, 0.6 + 0.02 * lean + (0.08 if k % 2 else -0.08))
    for x in (9.8, 13.4):
        _line(c, [(x, 10.4), (x, 12.6)], 0.7, rgb("4a2430"))


def start_token(c: Canvas) -> None:
    c.shape([(1.4, 3.0), (22.6, 3.0), (22.6, 17.0), (1.4, 17.0)], RED, 0.55, (0.0, -0.03))
    c.limb([(2.6, 2.8), (21.4, 2.8)], [2.0, 2.0], GOLD, 0.4)
    c.limb([(2.6, 17.0), (21.4, 17.0)], [2.0, 2.0], GOLD, 0.4)
    c.shape([(6.4, 5.8), (17.6, 5.8), (17.6, 14.2), (6.4, 14.2)], BONE, 0.7, (0, -0.03), 0.35)
    c.shape([(9.8, 7.0), (15.4, 10.0), (9.8, 13.0)], RED, 0.6, (0, -0.05))


def heart(c: Canvas) -> None:
    heart_at(c, 6.5, 5.7, 1.0)


def bullet(c: Canvas) -> None:
    c.limb([(4.0, 3.5), (7.6, 3.5)], [2.6, 3.0], rgb("a02c30", "e4583c", "ff9c50", "ffe08c"))
    c.limb([(4.4, 3.0), (7.4, 2.8)], [0.8, 1.2], rgb("fff6d0"), 0)


FINE = {
    "weapons/pistol.png": pistol, "weapons/rifle.png": rifle, "weapons/katana.png": katana, "weapons/hook.png": hook,
    "weapons/ammo.png": ammo, "weapons/target.png": target, "star.png": shuriken, "projectile.png": bullet,
    "gear/shield.png": crest, "gear/moon_boots.png": moon_boots, "gear/magnet.png": horseshoe,
    "gear/omamori.png": charm, "gear/heart.png": heart, "gear/super_star.png": super_star,
    "gear/start_token.png": start_token,
}  # fmt: skip


def fine_sprites() -> dict:
    out = {}
    for name, draw in FINE.items():
        with Image.open(os.path.join(IMG_DIR, name)) as plain:
            c = Canvas(1.0, plain.width * 2, plain.height * 2)
        draw(c)
        c.keep |= c.on
        if name not in ("gear/heart.png", "projectile.png"):
            outline(c, (24, 20, 38))
        out[name] = c.image()
    for i, img in enumerate(_slash_frames(2)):
        out[f"weapons/slash/{i}.png"] = img
    return out


def generate_sprites(only=None) -> None:
    for name, grid in SPRITES.items():
        if only is None or name in only:
            _save(name, _grid_image(grid, SPRITE_COLORS))
    if only is not None:
        return
    for name, grid in {**ITEM_SPRITES, **NEW_GEAR_SPRITES}.items():
        _save(name, _grid_image(grid, ITEM_COLORS))
    for name, mask in GLYPHS.items():
        _save(name, _grid_image(_outlined(mask), ITEM_COLORS))
    for i, img in enumerate(_slash_frames()):
        _save(f"weapons/slash/{i}.png", img)
    for name, img in fine_sprites().items():
        _save(name, img, HIGH)


def make_preview(path: str, scale: int = 8) -> None:
    """Montage of all sprites."""
    cells = []
    for name in [*SPRITES, *ITEM_SPRITES, *GLYPHS, *(f"weapons/slash/{i}.png" for i in range(4))]:
        cells.append((name, Image.open(os.path.join(IMG_DIR, name)).convert("RGBA")))

    cell_w = max(im.width for _, im in cells) + 2
    cell_h = max(im.height for _, im in cells) + 2
    cols = 7
    rows = (len(cells) + cols - 1) // cols
    canvas = Image.new("RGBA", (cols * cell_w, rows * cell_h), (40, 44, 52, 255))
    for i, (_, im) in enumerate(cells):
        x = (i % cols) * cell_w + 1
        y = (i // cols) * cell_h + 1
        canvas.paste(im, (x, y), im)
    canvas = canvas.resize((canvas.width * scale, canvas.height * scale), Image.NEAREST)
    canvas.save(path)
    print(f"preview saved: {path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", default=None, help="optional montage output path")
    ap.add_argument("--only", choices=["checkpoint"], default=None, help="write only these sprites")
    args = ap.parse_args()
    if args.only == "checkpoint":
        generate_sprites(only=CHECKPOINT)
    else:
        generate_sprites()
    if args.preview:
        make_preview(args.preview)
