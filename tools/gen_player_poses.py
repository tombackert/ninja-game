"""Air, dash and roll poses of the plain ninja the skins are drawn over
(tools/art/ninja/), drawn as pixel grids.

- `fall`: coming down after the top of a jump: arms out for balance, legs
  reaching for the ground, the headband's tails blown up over the head
  (2 frames, the tails flutter)
- `dash`: a low forward lunge, the near leg kicked out behind, the far leg
  stepping in, the headband's tails streaming straight back (2 frames)
- `tuck`: the deep crouch the roll turns over (1 frame)
- `roll`: the tuck turning over, for every skin (see ROLL_FRAMES)

Grids use the default ninja's five colors (see NINJA) and face right, like
every template frame: 14x18, feet on the bottom row. After changing fall,
dash or tuck, run tools/gen_skins.py to carry them over to every skin; it
then turns every skin's tuck into its roll (write_roll).

Usage:
    python tools/gen_player_poses.py [--preview PATH]
"""

from __future__ import annotations

import argparse
import math
import os

from PIL import Image

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLAYER_DIR = os.path.join(REPO, "data", "images", "entities", "player")

TEMPLATE_DIR = os.path.join(REPO, "tools", "art", "ninja")

NINJA = {
    "B": (38, 36, 58),  # suit
    "S": (20, 16, 32),  # suit in shadow: far arm and leg
    "H": (219, 224, 231),  # hood and wraps
    "A": (163, 172, 190),  # mask, straps, buckle
    "R": (196, 44, 54),  # headband and its tails
}

_FALL_BODY = [
    "...RRRRRRR....",
    "....AAAASA....",
    "....HHHHHH....",
    ".....HHHH.....",
    "..S..BAAB..S..",
    "..SSBBBABBSS..",
    "....BBBBBB....",
    "....BBBBBB....",
    "....BBBBBB....",
    "....AHHHHA....",
    "....BBBBSS....",
    "....BBB.SS....",
    "...BBB..SSS...",
    "...BB....SS...",
    "...BB....SS...",
]

FALL = [
    [
        "..R...........",
        "..RR..........",
        "...R.HHHH.....",
    ]
    + _FALL_BODY,
    [
        "...R..........",
        "..R...........",
        "..RR.HHHH.....",
    ]
    + _FALL_BODY,
]

DASH = [
    [
        "..............",
        "..............",
        "..............",
        "..............",
        "........HHHH..",
        ".RRR...RRRRRR.",
        "...RRRRAAAASA.",
        ".......HHHHHH.",
        "........HHHH..",
        "......BAAB....",
        "..SS.BBBABB...",
        "....BBBBBB....",
        "...BBBBBB.....",
        "...AHHHHA.....",
        "..BBBBBSSS....",
        "BBBB...SSS....",
        "BB......SSS...",
        ".........SS...",
    ],
    [
        "..............",
        "..............",
        "..............",
        "..............",
        "........HHHH..",
        "RR.....RRRRRR.",
        "..RRRRRAAAASA.",
        ".......HHHHHH.",
        "........HHHH..",
        "......BAAB....",
        "..SS.BBBABB...",
        "....BBBBBB....",
        "...BBBBBB.....",
        "...AHHHHA.....",
        "..BBBBBSSS....",
        "BBBB...SSS....",
        "BB......SSS...",
        ".........SS...",
    ],
]

# --- Tuck ---------------------------------------------------------------------
# Going into the roll and coming out of it: a deep crouch, head down, back
# rounded, the band's tails flying (carried to every skin by gen_skins.py)
TUCK = [
    [
        "..............",
        "..............",
        "..............",
        "..............",
        "..............",
        "..............",
        "..............",
        "..............",
        ".......HHHH...",
        "...RR.RRRRRR..",
        ".RR...AAAASA..",
        "...BB.HHHHHH..",
        "..BBBBBHHHH...",
        "..BBBBBBAAB...",
        "..BBBBBBBBBB..",
        "..AHHHHABBBBB.",
        "..BBBBSSSSBB..",
        "..BBB..SSS....",
    ],
]

# --- Roll ---------------------------------------------------------------------
# A forward roll is the tuck turning over: the head goes down over the
# shoulder, the rounded back follows, then the pulled-in legs come over the
# top and back under. So each skin's roll is its own tuck frame turned in
# ROLL_FRAMES even steps, clockwise (the ninja faces right), with RotSprite
# (Scale2x three times, turn, sample back down) so the pixels stay clean.
# Frames are square, turned about the middle of the tuck; the game puts the
# lowest pixel on the ground (Player.sprite_pos). Run after gen_skins.py
# has drawn the skins' tucks (it calls write_roll itself).
ROLL_FRAMES = 16


def _scale2x(im: Image.Image) -> Image.Image:
    w, h = im.size
    src = im.load()
    out = Image.new("RGBA", (w * 2, h * 2))
    dst = out.load()

    def at(x, y):
        return src[min(max(x, 0), w - 1), min(max(y, 0), h - 1)]

    for y in range(h):
        for x in range(w):
            p, a, b, c, d = at(x, y), at(x, y - 1), at(x + 1, y), at(x - 1, y), at(x, y + 1)
            dst[2 * x, 2 * y] = c if c == a and c != d and a != b else p
            dst[2 * x + 1, 2 * y] = b if a == b and a != c and b != d else p
            dst[2 * x, 2 * y + 1] = c if d == c and d != b and c != a else p
            dst[2 * x + 1, 2 * y + 1] = b if b == d and b != a and d != c else p
    return out


def rotsprite(im: Image.Image, degrees: float) -> Image.Image:
    """`im` turned clockwise about its middle, same size, pixel-art clean."""
    big = _scale2x(_scale2x(_scale2x(im)))
    turned = big.rotate(-degrees, resample=Image.NEAREST)
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    src, dst = turned.load(), out.load()
    for y in range(im.height):
        for x in range(im.width):
            dst[x, y] = src[x * 8 + 4, y * 8 + 4]
    return out


def _clear(path: str) -> Image.Image:
    """A frame with its black (the colorkey) made transparent."""
    im = Image.open(path).convert("RGBA")
    px = im.load()
    for y in range(im.height):
        for x in range(im.width):
            if px[x, y][:3] == (0, 0, 0):
                px[x, y] = (0, 0, 0, 0)
    return im


def roll_frames(tuck: Image.Image) -> list[Image.Image]:
    """The tuck turned through one full turn, ROLL_FRAMES square frames."""
    box = tuck.getbbox()
    assert box, "an empty tuck frame"
    body = tuck.crop(box)
    side = math.ceil(math.hypot(*body.size)) + 2
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    canvas.paste(body, ((side - body.width) // 2, (side - body.height) // 2))
    return [rotsprite(canvas, i * 360 / ROLL_FRAMES) for i in range(ROLL_FRAMES)]


def write_roll() -> None:
    skins = sorted(
        d
        for d in os.listdir(PLAYER_DIR)
        if d != "default" and os.path.isdir(os.path.join(PLAYER_DIR, d, "tuck"))  # (default: tools/gen_figures.py)
    )
    for skin in skins:
        out = os.path.join(PLAYER_DIR, skin, "roll")
        os.makedirs(out, exist_ok=True)
        for name in os.listdir(out):
            os.remove(os.path.join(out, name))
        for i, frame in enumerate(roll_frames(_clear(os.path.join(PLAYER_DIR, skin, "tuck", "0.png")))):
            bg = Image.new("RGBA", frame.size, (0, 0, 0, 255))  # black: the colorkey
            bg.alpha_composite(frame)
            bg.convert("RGB").save(os.path.join(out, f"{i:02d}.png"))
    print(f"roll: {ROLL_FRAMES} frames for {len(skins)} skins")


POSES = {"fall": FALL, "dash": DASH, "tuck": TUCK}


def grid_image(grid: list[str]) -> Image.Image:
    assert len(grid) == 18 and all(len(row) == 14 for row in grid), "frames are 14x18"
    img = Image.new("RGBA", (14, 18), (0, 0, 0, 255))  # black: the colorkey
    px = img.load()
    for y, row in enumerate(grid):
        for x, ch in enumerate(row):
            if ch in NINJA:
                px[x, y] = NINJA[ch] + (255,)
    return img


def write_poses() -> None:
    for anim, frames in POSES.items():
        out = os.path.join(TEMPLATE_DIR, anim)
        os.makedirs(out, exist_ok=True)
        for i, grid in enumerate(frames):
            grid_image(grid).save(os.path.join(out, f"{i}.png"))
        print(f"template {anim}: {len(frames)} frames")


def preview(path: str, scale: int = 10) -> None:
    """The existing jump and wall slide beside the new poses, scaled up on sky blue."""
    names = [("jump", "0"), ("fall", "0"), ("dash", "0"), ("tuck", "0")]
    sheet = Image.new("RGB", (len(names) * 16 * scale, 20 * scale), (92, 170, 220))
    for k, (anim, name) in enumerate(names):
        img = Image.open(os.path.join(TEMPLATE_DIR, anim, f"{name}.png")).convert("RGBA")
        clear = Image.new("RGBA", img.size, (0, 0, 0, 0))
        clear.paste(img, mask=Image.eval(img.convert("L"), lambda v: 255 if v else 0))
        big = clear.resize((img.width * scale, img.height * scale), Image.NEAREST)
        sheet.paste(big, (k * 16 * scale + scale, scale), big)
    sheet.save(path)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", help="also write a scaled-up preview sheet here")
    args = ap.parse_args()
    write_poses()
    if args.preview:
        preview(args.preview)
