"""Pixel art for the level hazards and moving elements (enemy kinds: tools/gen_enemy_art.py).

Hazards & moving elements (scripts/hazards.py), in the palette of the stone tiles:

    tiles/spikes/0-3.png               spikes pointing up, down, left, right (16x16)
    tiles/crumble/0-1.png              crumbling block, whole and cracked (16x16)
    tiles/flamejet/0-3.png             flame jet nozzle opening up, down, left, right (16x16)
    tiles/moving_platform/0-2.png      editor icons: horiz, vert, diagonal platform (16x16)
    tiles/moving_platform_body/0-2.png gameplay caps/middle: left, mid, right (16x10)
    tiles/sawblade/0-3.png             editor icons: horiz, vert, static, diagonal saw (16x16)
    tiles/sawblade_spin/0-3.png        spinning sawblade rotation frames (20x20)
    tiles/spring/0-3.png               editor icons: up, down, left, right spring (16x16)
    tiles/spring_anim/0-11.png         4 facings x 3 states (rest, compressed, extended) (16x16)

Pure black (0, 0, 0) is the transparency colorkey (AssetManager).

Usage:
    python tools/gen_hazard_art.py
"""

from __future__ import annotations

import math
import os

from PIL import Image, ImageDraw

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMG_DIR = os.path.join(REPO, "data", "images")

OUTLINE = (20, 16, 32)
STEEL = (219, 224, 231)
STEEL_BRIGHT = (244, 248, 255)
STEEL_SHADE = (163, 172, 190)
STEEL_DARK = (92, 100, 122)
STONE = (57, 58, 86)
STONE_DARK = (38, 36, 58)
STONE_LIGHT = (103, 112, 139)
CLAY = (150, 104, 66)
CLAY_DARK = (96, 62, 40)
CLAY_LIGHT = (196, 150, 98)
EMBER = (232, 106, 36)
CRIMSON = (224, 62, 62)
CRIMSON_DARK = (146, 32, 44)
GOLD = (242, 198, 68)
GOLD_LIGHT = (255, 236, 146)
GOLD_DARK = (168, 120, 38)
CYAN = (94, 216, 238)
CYAN_DIM = (48, 136, 170)


def _rotations(up: Image.Image) -> list[Image.Image]:
    """The up-facing tile and its down, left, right turns (variant order)."""
    return [
        up,
        up.transpose(Image.Transpose.ROTATE_180),
        up.transpose(Image.Transpose.ROTATE_90),
        up.transpose(Image.Transpose.ROTATE_270),
    ]


def spikes() -> Image.Image:
    """Four steel spikes on a base plate, points up, in the lower half."""
    img = Image.new("RGB", (16, 16), (0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 14, 15, 15), fill=STONE_DARK)
    d.line((0, 14, 15, 14), fill=STONE_LIGHT)
    for i in range(4):
        x = i * 4
        d.line((x + 1, 7, x + 1, 13), fill=STEEL)  # lit side, up to the tip
        d.line((x + 2, 9, x + 2, 13), fill=STEEL_SHADE)
        d.line((x, 11, x, 13), fill=STEEL_SHADE)
        d.line((x + 3, 12, x + 3, 13), fill=OUTLINE)
    return img


def crumble(cracked: bool) -> Image.Image:
    """A block of loose clay bricks; cracked: split wide open, about to fall."""
    img = Image.new("RGB", (16, 16), CLAY)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 15, 15), outline=CLAY_DARK)
    d.line((1, 1, 14, 1), fill=CLAY_LIGHT)
    for y in (5, 10):
        d.line((1, y, 14, y), fill=CLAY_DARK)
    for x, y0, y1 in ((7, 1, 4), (4, 6, 9), (11, 6, 9), (7, 11, 14)):
        d.line((x, y0, x, y1), fill=CLAY_DARK)
    if cracked:
        crack = [(3, 0), (5, 3), (4, 6), (7, 8), (6, 11), (9, 13), (8, 15)]
        d.line(crack, fill=OUTLINE)
        d.line([(12, 0), (11, 4), (13, 7)], fill=OUTLINE)
        d.line([(1, 9), (3, 12)], fill=OUTLINE)
    return img


def flamejet() -> Image.Image:
    """A stone block with a soot-black nozzle opening up and a glowing mouth."""
    img = Image.new("RGB", (16, 16), STONE)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 15, 15), outline=STONE_DARK)
    d.rectangle((1, 4, 14, 14), fill=STONE_DARK)
    d.line((1, 4, 14, 4), fill=STONE_LIGHT)
    d.rectangle((5, 0, 10, 3), fill=STONE_LIGHT)
    d.rectangle((6, 0, 9, 2), fill=OUTLINE)
    d.line((7, 0, 8, 0), fill=EMBER)
    for x in (3, 12):
        d.point((x, 9), fill=STONE_LIGHT)  # rivets
    return img


def moving_platform_segment(part: str) -> Image.Image:
    """16x10 riveted bronze/steel moving platform segment ('left', 'mid', 'right')."""
    img = Image.new("RGB", (16, 10), (0, 0, 0))
    d = ImageDraw.Draw(img)
    x0 = 1 if part == "left" else 0
    x1 = 14 if part == "right" else 15

    # Dark outline chassis
    d.rectangle((x0, 0, x1, 8), fill=OUTLINE)
    if part == "left":
        d.line((0, 1, 0, 7), fill=OUTLINE)
    if part == "right":
        d.line((15, 1, 15, 7), fill=OUTLINE)

    # Golden/bronze non-slip top deck
    d.line((x0, 1, x1, 1), fill=GOLD_LIGHT)
    d.line((x0, 2, x1, 2), fill=GOLD)
    d.line((x0, 3, x1, 3), fill=GOLD_DARK)

    # Riveted steel undercarriage
    d.rectangle((x0, 4, x1, 7), fill=STONE)
    d.line((x0, 4, x1, 4), fill=STONE_LIGHT)
    d.line((x0, 7, x1, 7), fill=STONE_DARK)
    for rx in (3, 8, 12):
        if x0 + 1 <= rx <= x1 - 1:
            d.point((rx, 5), fill=STEEL)
            d.point((rx, 6), fill=STONE_DARK)

    # Recessed cyan hover-glow strip along underside (seamless across middle tiles)
    gx0 = max(x0 + 2, 2) if part == "left" else 0
    gx1 = min(x1 - 2, 13) if part == "right" else 15
    d.line((gx0, 8, gx1, 8), fill=CYAN_DIM)
    gx0_in = gx0 + 1 if part == "left" else 0
    gx1_in = gx1 - 1 if part == "right" else 15
    d.line((gx0_in, 9, gx1_in, 9), fill=CYAN)
    return img


def moving_platform_icon(mode: int) -> Image.Image:
    """16x16 editor icon for moving_platform (0=horiz, 1=vert, 2=diag)."""
    img = Image.new("RGB", (16, 16), (0, 0, 0))
    seg = moving_platform_segment("mid")
    img.paste(seg, (0, 0))
    d = ImageDraw.Draw(img)
    # Crisp direction cue below the platform bar for editor clarity
    if mode == 0:  # horizontal <->
        d.line((3, 13, 12, 13), fill=CYAN)
        d.point((4, 12), fill=CYAN)
        d.point((4, 14), fill=CYAN)
        d.point((11, 12), fill=CYAN)
        d.point((11, 14), fill=CYAN)
    elif mode == 1:  # vertical ^v
        d.line((8, 10, 8, 15), fill=CYAN)
        d.point((7, 11), fill=CYAN)
        d.point((9, 11), fill=CYAN)
        d.point((7, 14), fill=CYAN)
        d.point((9, 14), fill=CYAN)
    else:  # diagonal /
        d.line((4, 15, 11, 10), fill=CYAN)
        d.point((10, 10), fill=CYAN)
        d.point((11, 11), fill=CYAN)
    return img


def sawblade_frame(angle_deg: float, size: int = 20) -> Image.Image:
    """Spinning metallic circular sawblade of `size`x`size` at `angle_deg`."""
    img = Image.new("RGB", (size, size), (0, 0, 0))
    px = img.load()
    cx = (size - 1) * 0.5
    cy = (size - 1) * 0.5
    r_outer = size * 0.48
    r_body = size * 0.34
    r_inner = size * 0.20
    r_hub = size * 0.13
    teeth = 8
    rot = math.radians(angle_deg)

    for y in range(size):
        for x in range(size):
            dx = x - cx
            dy = y - cy
            dist = math.hypot(dx, dy)
            if dist > r_outer + 0.3:
                continue
            ang = math.atan2(dy, dx) + rot
            # Sawtooth radial profile (asymmetric shark-fin teeth)
            tooth_phase = (ang * teeth / math.tau) % 1.0
            tooth_r = r_body + (r_outer - r_body) * (tooth_phase**0.65)
            if dist <= r_hub:
                col = EMBER if (dx + dy) < 0 else CRIMSON
            elif dist <= r_inner:
                col = OUTLINE if dist > r_inner - 1.0 else CRIMSON_DARK
            elif dist <= r_body:
                # Metallic sheen angled top-left -> bottom-right
                if dist > r_body - 1.1:
                    col = OUTLINE
                elif dx + dy < -1.5:
                    col = STEEL_BRIGHT
                elif dx + dy < 2.0:
                    col = STEEL
                else:
                    col = STEEL_SHADE
            elif dist <= tooth_r:
                if tooth_phase > 0.72:
                    col = STEEL_BRIGHT
                elif tooth_phase > 0.35:
                    col = STEEL_SHADE
                else:
                    col = OUTLINE
            else:
                continue
            px[x, y] = col
    return img


def sawblade_icon(mode: int) -> Image.Image:
    """16x16 editor icon for sawblade (0=horiz, 1=vert, 2=static, 3=diag)."""
    img = sawblade_frame(mode * 11.25, size=16)
    d = ImageDraw.Draw(img)
    if mode == 0:
        d.line((1, 14, 14, 14), fill=EMBER)
    elif mode == 1:
        d.line((14, 1, 14, 14), fill=EMBER)
    elif mode == 3:
        d.line((1, 14, 5, 10), fill=EMBER)
    return img


def spring_up(state: int) -> Image.Image:
    """16x16 up-facing spring pad: state 0=rest, 1=compressed, 2=extended boing."""
    img = Image.new("RGB", (16, 16), (0, 0, 0))
    d = ImageDraw.Draw(img)

    # Dark stone base plate bolted to the ground (y=13..15)
    d.rectangle((1, 13, 14, 15), fill=STONE_DARK)
    d.line((2, 13, 13, 13), fill=STONE_LIGHT)
    d.point((3, 14), fill=STEEL_SHADE)
    d.point((12, 14), fill=STEEL_SHADE)

    # Top pad height by animation state
    pad_y = 7 if state == 0 else (10 if state == 1 else 2)

    # Steel zig-zag coil between pad bottom and base top
    coil_top = pad_y + 3
    coil_bot = 12
    if coil_bot >= coil_top:
        steps = max(2, coil_bot - coil_top)
        for i in range(steps + 1):
            y = coil_top + i
            # Alternate left-right diagonals
            t = i / max(1, steps)
            x = int(round(5 + 5 * (0.5 + 0.5 * math.sin(t * math.pi * 3.0))))
            d.line((4, y, 11, y), fill=OUTLINE) if i % 2 == 0 else None
            d.rectangle((min(x, 10), y, min(x + 2, 11), y), fill=STEEL)
            d.point((max(4, x - 1), y), fill=STEEL_SHADE)

    # Golden/crimson high-visibility bouncy bumper cap
    d.rectangle((1, pad_y, 14, pad_y + 3), fill=OUTLINE)
    d.line((2, pad_y, 13, pad_y), fill=GOLD_LIGHT)
    d.line((2, pad_y + 1, 13, pad_y + 1), fill=GOLD)
    d.line((2, pad_y + 2, 13, pad_y + 2), fill=CRIMSON)
    d.line((2, pad_y + 3, 13, pad_y + 3), fill=CRIMSON_DARK)
    # Center chevron highlight pointing up
    d.point((7, pad_y + 1), fill=STEEL_BRIGHT)
    d.point((8, pad_y + 1), fill=STEEL_BRIGHT)
    return img


def spring_anim_frames() -> list[Image.Image]:
    """12 frames: 4 facings (UP, DOWN, LEFT, RIGHT) x 3 states (rest, compressed, extended)."""
    by_state = [_rotations(spring_up(s)) for s in (0, 1, 2)]
    out: list[Image.Image] = []
    for facing in range(4):
        for state in range(3):
            out.append(by_state[state][facing])
    return out


def hazards() -> list[str]:
    written = []
    sets = {
        "spikes": _rotations(spikes()),
        "crumble": [crumble(False), crumble(True)],
        "flamejet": _rotations(flamejet()),
        "moving_platform": [moving_platform_icon(m) for m in range(3)],
        "moving_platform_body": [
            moving_platform_segment("left"),
            moving_platform_segment("mid"),
            moving_platform_segment("right"),
        ],
        "sawblade": [sawblade_icon(m) for m in range(4)],
        "sawblade_spin": [sawblade_frame(i * 11.25, size=20) for i in range(4)],
        "spring": _rotations(spring_up(0)),
        "spring_anim": spring_anim_frames(),
    }
    for name, images in sets.items():
        folder = os.path.join(IMG_DIR, "tiles", name)
        os.makedirs(folder, exist_ok=True)
        for i, img in enumerate(images):
            path = os.path.join(folder, f"{i}.png")
            img.save(path)
            written.append(path)
    return written


def main() -> None:
    written = hazards()
    print(f"wrote {len(written)} images")


if __name__ == "__main__":
    main()
