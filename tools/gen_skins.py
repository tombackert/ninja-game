"""The player skins: the ninja's poses (tools/gen_figures.py) in other outfits.

Every skin moves exactly as the default ninja, frame by frame, but has its own
silhouette, materials and life: a burning head, a banner, a sweeping visor, a cloak,
fox tails, a mane. Each is an `Outfit` (color ramps and a drawn head) with functions
that add what sticks out, placed on the pose (`Rig`), so it follows every frame.

Written like the ninja's own frames: data/images_hd/entities/player/<skin>/ at two
pixels per game pixel for HD graphics, data/images/... at one.

Usage:
    python tools/gen_skins.py [--only NAME ...] [--preview PATH]
"""

from __future__ import annotations

import argparse
import math

from gen_figures import (
    BONE,
    GOLD,
    HIGH,
    LOW,
    NINJA_HEAD,
    NINJA_HEAD_LOW,
    Canvas,
    Outfit,
    Rig,
    ninja_frames,
    rgb,
    ribbon,
    sheet,
    swap,
    write,
)

# How the wind stands for hair, flames and cloth, by animation: degrees clockwise from
# straight down (90: straight back, 180: up)
UPDRAFT = {
    "idle": 172, "run": 122, "jump": 118, "fall": 178, "dash": 100, "tuck": 122, "slide": 118,
    "wall_slide": 178, "swim": 128,
}  # fmt: skip
DRAPE = {
    "idle": 10, "run": 62, "jump": 24, "fall": 118, "dash": 80, "tuck": 66, "slide": 74, "wall_slide": 132, "swim": 62,
}  # fmt: skip


def cycle(rig: Rig, turns: int = 2) -> float:
    """The phase of something that repeats `turns` times over the animation."""
    return math.tau * rig.i * turns / rig.n


def letters(chars: str, ramp: list) -> dict:
    return dict(zip(chars, ramp))


def pointed(c: Canvas, rig: Rig, points, ramp, tone=0.5, slope=(0.0, 0.0), contact=0.4) -> None:
    """A flat piece with its corners given on the head."""
    c.shape([rig.on_head(x, y) for x, y in points], ramp, tone, slope, contact)


# --- homura: the flame ninja -------------------------------------------------

CRIMSON = rgb("3f0a1e", "681224", "9c1e2c", "cf3a35", "f4684a")
CRIMSON_FAR = rgb("2a0716", "450c1d", "681224", "801a28", "9c2630")
SOOT = rgb("120c18", "211622", "33222c", "4a333a", "6d4d50")
FIRE = rgb("8e1a22", "d43a22", "ff7a24", "ffb638", "fff0a4")
EMBERS = rgb("4a0f1c", "9c1e24", "e8551f", "ffa030", "ffe07a")

HOMURA_HEAD = swap(
    NINJA_HEAD,
    {
        0: "................",
        1: "......HHwwH.....",
        2: "...HHwwwwwwwH...",
        5: "drrrRRGGGGRRooR.",
        6: "ddrrrRGLLGRRRRRr",
        7: "hhHhkkkkkkkkkkk.",
        8: "ghHhkYYyYkYYyYk.",
        9: "ghHHkkYYkkkYYkk.",
    },
)


def flames(c: Canvas, rig: Rig) -> None:
    ph, up = cycle(rig, 4 if rig.anim == "idle" else 2), UPDRAFT[rig.anim]
    for k, (x, y, length, width) in enumerate(
        (
            (-5.5, -3.5, 6.5, 2.3),
            (4.6, -5.0, 6, 2.1),
            (-3.0, -5.5, 8.5, 2.7),
            (2.2, -6.0, 9, 2.6),
            (-0.6, -6.0, 10.5, 2.9),
        )
    ):
        reach = length * (0.85 + 0.2 * math.sin(ph + k * 2.1))
        ribbon(c, rig.on_head(x, y), up + (k % 3 - 1) * 7, reach, 1.6, ph + k * 1.7, FIRE[1:4], width, 0)
    for x, y, length in ((-1.6, -5.5, 5.5), (1.8, -5.5, 6)):
        ribbon(c, rig.on_head(x, y), up, length * (0.9 + 0.15 * math.sin(ph + x)), 1.2, ph + x, FIRE[3:], 1.5, 0)


def embers(c: Canvas, rig: Rig) -> None:
    if rig.anim != "idle":
        return
    for k in range(2):
        t = (rig.i / rig.n * 2 + k * 0.5) % 1.0
        x, y = rig.on_head(-5 + 9 * k + 2.2 * math.sin(math.tau * (t + k * 0.3)), -13 - 9 * t)
        c.limb([(x, y), (x + 0.1, y)], [0.95 - 0.35 * t] * 2, FIRE[2:4] if t < 0.6 else FIRE[:2], contact=0)


HOMURA = Outfit(
    {**letters("ghHwW", CRIMSON), **letters("drRo", SOOT), "G": GOLD[2], "L": GOLD[4], "k": SOOT[0],
     "Y": (255, 214, 84), "y": (255, 250, 214)},
    HOMURA_HEAD,
    swap(NINJA_HEAD_LOW, {0: ".hHwwH..", 2: "drRGLRRr", 3: "ghkYkYk."}),
    eyes={"blink": {8: "ghHhkkkkkkkkkkk.", 9: "ghHHkGGGkkGGGk."}},
    eyes_low={"blink": {3: "ghkGkGk."}},
    suit=CRIMSON, suit_far=CRIMSON_FAR, wrap=SOOT, wrap_far=SOOT[:4], boot=SOOT, boot_far=SOOT[:3], hand=SOOT,
    collar=GOLD, sash=SOOT, neck=SOOT, scarf=EMBERS, back=flames, front=embers,
)  # fmt: skip


# --- shogun: gold armour ------------------------------------------------------

LACQUER = rgb("17111f", "261a2b", "3b2a3c", "5a4458", "8a7488")
HAKAMA = rgb("1d1430", "2f2148", "473366", "64508a", "8a78b0")
HAKAMA_FAR = rgb("140e22", "1f1633", "2f2148", "3c2b58", "473366")
ARMOR = rgb("6b3f1e", "a06a24", "d79c34", "f7c95a", "fff0b0")
ARMOR_FAR = rgb("462815", "6b3f1e", "8f5c22", "ab742a", "c58e36")
VERMILION = rgb("5c1024", "931d2c", "cc3336", "ee5b48", "ff9a78")

SHOGUN_HEAD = [
    "......LMKK......",
    "....KLMMLKKK....",
    "...KLMMLLKKKK...",
    "..KKLMLLLKKKKKX.",
    ".GKKLLLLLKKKKKK.",
    "gGGGGYYYYYYGGGG.",
    "dgGGGGGGGGGGGGGG",
    "ddXkkkkkkkkkkkgg",
    "gGXksSEESSSEES..",
    "ddXksSEESSSEES..",
    "gGXaAAAAAAAAAAA.",
    "ddXaAWWWAAWWWAA.",
    ".gGaaAAkkkkkAA..",
    "..dXaaAAGGAAA...",
    "....aaaaaaa.....",
]


def crest(c: Canvas, rig: Rig) -> None:
    """The helmet's gilded crescent."""
    for way, tone in ((-1, -0.1), (1, 0.1)):
        points = [(2.0, -4.2), (2.0 + 3.4 * way, -5.4), (2.0 + 5.8 * way, -8.4), (2.0 + 6.4 * way, -12.2)]
        c.limb([rig.on_head(*p) for p in points], [1.5, 1.45, 1.1, 0.5], ARMOR, contact=0.5, bias=tone)
    c.limb([rig.on_head(1.4, -4.4), rig.on_head(2.6, -4.4)], [1.5, 1.5], VERMILION, contact=0.5)


def banner(c: Canvas, rig: Rig) -> None:
    """The sashimono: a white banner with a red sun on a pole at the back."""
    if rig.anim in ("slide", "swim", "tuck"):
        return
    lean = {"dash": 28, "run": 12, "jump": 6}.get(rig.anim, 0)
    a = math.radians(lean)
    foot = rig.body(2.0, -4.6)
    top = (max(8.0, foot[0] - 2.5 - math.sin(a) * 28), max(1.6, foot[1] - math.cos(a) * 30))
    c.limb([foot, top], [0.95, 0.8] if c.scale == 1 else [1.35, 1.35], LACQUER, contact=0.3)
    ph = cycle(rig)
    high, wide = 13.0, 6.6
    for k in range(int(wide * 2)):  # hangs behind the pole, waving more the further out
        x = k / 2
        sway = 0.9 * (x / wide) * math.sin(ph - x * 0.7)
        c.shape(
            [(top[0] - x - 0.8, top[1] + sway), (top[0] - x, top[1] + sway),
             (top[0] - x, top[1] + high + sway), (top[0] - x - 0.8, top[1] + high + sway)],
            BONE, 0.72 + 0.18 * math.cos(ph - x * 0.7), contact=0,
        )  # fmt: skip
    mid = (top[0] - wide / 2 - 0.2, top[1] + high / 2 + 0.4 * math.sin(ph - 2))
    c.limb([mid, (mid[0] + 0.1, mid[1])], [2.3, 2.3], VERMILION[1:4], contact=0)


def plates(c: Canvas, rig: Rig) -> None:
    """Rows of lacquered plates laced in red."""
    for u in (4.3, 6.3, 8.3):
        c.shape([rig.body(u, -4.9), rig.body(u, 4.9), rig.body(u - 0.8, 4.9), rig.body(u - 0.8, -4.9)], ARMOR[:2], 0.2)
        for f in (-2.4, 0.2, 2.8):
            c.shape(
                [rig.body(u + 0.9, f), rig.body(u + 0.9, f + 1), rig.body(u, f + 1), rig.body(u, f)], VERMILION, 0.5
            )
    for f, tone in ((-3.4, 0.42), (0.0, 0.62), (3.4, 0.52)):  # the skirt of plates
        c.shape(
            [rig.body(0.6, f - 1.8), rig.body(0.6, f + 1.8), rig.body(-3.6, f + 2.1), rig.body(-3.6, f - 2.1)],
            ARMOR, tone, (0.03, -0.06), 0.45,
        )  # fmt: skip


def shoulder_plate(c: Canvas, rig: Rig) -> None:
    crest(c, rig)

    def plate(high: float, low: float, top: tuple, bottom: tuple) -> list:
        return [rig.body(high, top[0]), rig.body(high, top[1]), rig.body(low, bottom[1]), rig.body(low, bottom[0])]

    c.shape(
        plate(9.2, 4.4, (-5.2, -0.4), (-6.0, 0.0)),
        ARMOR, 0.58, (0.07, -0.07), 0.55,
    )  # fmt: skip
    c.shape(
        plate(7.0, 6.2, (-5.6, -0.2), (-5.7, -0.1)),
        VERMILION, 0.4,
    )  # fmt: skip


SHOGUN = Outfit(
    {**letters("XKLM", LACQUER[:4]), **letters("dgGY", ARMOR[:4]), "a": LACQUER[2], "A": LACQUER[3],
     "W": (255, 246, 226), "k": (30, 16, 28), "s": (214, 143, 108), "S": (255, 214, 172), "E": (26, 22, 48)},
    SHOGUN_HEAD,
    [".KLMKK..", "KLLKKKK.", "gGGYYGGG", "dksEsE..", "gAWAWAA.", ".daAAA..", "..aaa..."],
    eyes={"blink": {8: "gGXksSSSSSSSSS..", 9: "ddXksSkkSSkkS.."},
          "glance": {8: "gGXksEESSSEESS..", 9: "ddXksEESSSEESS.."}},
    eyes_low={"blink": {3: "dkssss.."}},
    suit=ARMOR, suit_far=ARMOR_FAR, legs=HAKAMA, legs_far=HAKAMA_FAR, wrap=LACQUER, wrap_far=LACQUER[:4],
    boot=LACQUER, boot_far=LACQUER[:3], collar=None, sash=VERMILION, neck=LACQUER, scarf=None,
    back=banner, chest=plates, front=shoulder_plate,
)  # fmt: skip


# --- chrome: the machine --------------------------------------------------------

STEEL = rgb("3a4260", "66718f", "98a5bc", "ccd6e4", "ffffff")
STEEL_FAR = rgb("232840", "3a4260", "56607e", "717d99", "8a96b0")
GUNMETAL = rgb("12142a", "1e2240", "2f3658", "4a5478", "74809c")
CYAN = rgb("0f4a78", "1788b8", "38cdea", "96f4ff", "f0ffff")

CHROME_HEAD = [
    ".....SLLSSs.....",
    "...SLWWLLSSss...",
    "..SLWWLLLSSSss..",
    ".SLWLLLLSSSSSss.",
    ".SLLLLLLSSSSSss.",
    "sSLLLSSSSSSSSSSs",
    "sSSSgggggggggggg",
    "gsSgVVvvvvvvvvVg",
    "gsSgVvvvvvvvvvVg",
    "gsSgVVVVVVVVVVVg",
    "ggsSgggggggggggs",
    ".gsSSSLSLSLSLSs.",
    ".ggsSSsSsSsSsS..",
    "..gggsSSSSSSs...",
    "....gggsssg.....",
]


def visor(c: Canvas, rig: Rig) -> None:
    """The light behind the visor sweeps while it stands, and holds still in motion."""
    k = rig.i / rig.n
    x = 2.2 + 3.6 * math.sin(math.tau * k * 2) if rig.anim == "idle" else 4.2
    c.limb([rig.on_head(x - 2.6, 0.6), rig.on_head(x + 2.6, 0.6)], [0.95, 0.95], CYAN[1:4], contact=0, bias=-0.1)
    c.limb([rig.on_head(x - 0.8, 0.6), rig.on_head(x + 0.8, 0.6)], [1.1, 1.1], CYAN[3:], contact=0)
    # Antenna with a lamp
    c.limb([rig.on_head(-4.4, -3.4), rig.on_head(-5.8, -10.6)], [1.4, 0.6], STEEL, contact=0.45)
    lamp = rgb("ff5a4c", "ffb4a0") if (rig.i // 4) % 2 else rgb("6b1a2c", "8c2a36")
    c.limb([rig.on_head(-5.9, -11.2), rig.on_head(-5.8, -11.2)], [1.25, 1.25], lamp, contact=0.4)
    # Joints
    hand = rig.pose["hand"]
    c.limb([rig.body(7.4, -2.2), rig.body(7.3, -2.1)], [1.5, 1.5], GUNMETAL[1:], contact=0.3)
    c.limb([hand, (hand[0] + 0.1, hand[1])], [0.8, 0.8], CYAN[2:], contact=0)


def core(c: Canvas, rig: Rig) -> None:
    c.limb([rig.body(4.2, -4.6), rig.body(4.2, 4.6)], [0.6, 0.6], GUNMETAL[1:3], contact=0)
    c.limb([rig.body(9.0, 1.4), rig.body(4.4, 1.4)], [0.5, 0.5], STEEL[:2], contact=0)
    glow = 0.5 + 0.5 * math.sin(cycle(rig, 2))
    c.limb([rig.body(6.6, 2.1), rig.body(6.5, 2.1)], [1.9, 1.9], GUNMETAL[:2], contact=0)
    c.limb([rig.body(6.6, 2.1), rig.body(6.5, 2.1)], [1.35, 1.35], CYAN[2:], contact=0, bias=0.3 * glow - 0.1)


def jets(c: Canvas, rig: Rig) -> None:
    """Energy streaming from the back of the head, and from the soles in the air."""
    base, ph = rig.on_head(-6.6, 1.0), cycle(rig, 2) + rig.phase
    ribbon(c, base, rig.angle - 12, rig.length * 0.8, rig.wave, ph + 1.3, CYAN[:3], 1.2)
    ribbon(c, base, rig.angle, rig.length, rig.wave, ph, CYAN[1:], 1.3)
    if rig.anim in ("jump", "fall"):
        for foot in (rig.pose["near"], rig.pose["far"]):
            c.limb([(foot[0] + 0.6, foot[1] + 0.6), (foot[0] - 0.4, min(43.0, foot[1] + 5.5))], [1.4, 0.4], CYAN[1:], 0)


CHROME = Outfit(
    {**letters("gsSLW", STEEL), "V": GUNMETAL[0], "v": GUNMETAL[2]},
    CHROME_HEAD,
    [".SLWLS..", "SLLLSSs.", "sSSgggg.", "gSVvvvvV", "gSVVVVVV", ".gSLSLs.", "..gggg.."],
    suit=STEEL, suit_far=STEEL_FAR, wrap=GUNMETAL, wrap_far=GUNMETAL[:4], boot=STEEL, boot_far=STEEL_FAR,
    hand=GUNMETAL, collar=None, sash=GUNMETAL, neck=GUNMETAL, scarf=None, back=jets, chest=core, front=visor,
)  # fmt: skip


# --- crystal: cut from one stone --------------------------------------------------

ICE = rgb("124a78", "2288b4", "4cc3e4", "a2eefa", "f4ffff")
ICE_FAR = rgb("0c3158", "165a88", "2078a4", "3098c0", "4cb4d6")
VIOLET = rgb("3c2070", "6a3cb0", "9a68e0", "c8a0ff", "f0dcff")

CRYSTAL_HEAD = [
    ".....DWWWC......",
    "...DWWWWCCCB....",
    "..DWWWWCCCCBB...",
    ".CDDWWDCCCCCBBB.",
    ".CCDDDDDCCCDBBB.",
    "drrrRRRRRRooooR.",
    "ddrrrRRRRRRRRRRr",
    "ABBCaaaaaaaaaaa.",
    "ABCCaVVvaaVVvaa.",
    "AABCaVVvaaVVvaa.",
    "AABCCDDDDDDDDDC.",
    ".AABCCDDWWDDCCB.",
    ".AAABCCDDDDCCB..",
    "..AAABCCCCCB....",
    "....AABBBB......",
]


def crown(c: Canvas, rig: Rig) -> None:
    for x, tall, half, lean in (
        (-5.4, 5.5, 1.7, -2.4), (5.6, 5.0, 1.6, 2.0), (-2.6, 9.0, 2.1, -1.4), (3.0, 8.4, 2.0, 1.2),
        (0.2, 11.0, 2.4, 0.0),
    ):  # fmt: skip
        y = -5.2 + 0.09 * x * x * 0.6
        tip = (x + lean, y - tall)
        pointed(c, rig, [(x - half, y), (x - half, y - tall * 0.6), tip, (x, y)], ICE, 0.88, contact=0.5)
        pointed(c, rig, [(x, y), tip, (x + half, y - tall * 0.6), (x + half, y)], ICE, 0.5, contact=0)


def facets(c: Canvas, rig: Rig) -> None:
    for corners, tone in (
        ([(9.4, -3.4), (9.0, 0.6), (5.4, -1.6)], 0.92),
        ([(9.0, 0.6), (8.4, 4.2), (4.6, 2.8), (5.4, -1.6)], 0.68),
        ([(7.4, -4.6), (5.4, -1.6), (3.0, -4.0)], 0.4),
        ([(5.4, -1.6), (4.6, 2.8), (3.0, 0.0)], 0.5),
    ):
        c.shape([rig.body(u, f) for u, f in corners], ICE, tone)


def shard(c: Canvas, rig: Rig) -> None:
    """Splinters growing out of the back."""
    for u, f, du, df, half in ((7.8, -3.4, 7.0, -6.4, 1.8), (5.4, -3.6, 2.4, -6.0, 1.4)):
        c.limb(
            [rig.body(u, f), rig.body(u + du * 0.6, f + df * 0.6), rig.body(u + du, f + df)],
            [half, half, 0.3],
            ICE,
            0.5,
        )


def twinkle(c: Canvas, rig: Rig) -> None:
    crown(c, rig)
    spots = ((3.2, -12.0), (-7.0, 6.0), (6.0, 10.0))
    step = rig.i % 7 if rig.anim == "idle" else rig.i % 4
    size = {1: 1.0, 2: 2.4, 3: 1.2}.get(step)
    if size is None:
        return
    x, y = rig.on_head(*spots[(rig.i // 7) % 3])
    c.limb([(x - size, y), (x + size, y)], [0.55, 0.55], ICE[4:], contact=0)
    c.limb([(x, y - size), (x, y + size)], [0.55, 0.55], ICE[4:], contact=0)


CRYSTAL = Outfit(
    {**letters("ABCDW", ICE), **letters("drRo", VIOLET[:4]), "a": (16, 34, 74), "V": VIOLET[3], "v": VIOLET[4]},
    CRYSTAL_HEAD,
    [".DWWCB..", "CDWCCBB.", "drRRRoRr", "ACaVaVa.", "ACDDDDC.", ".ABCDCB.", "..ABBB.."],
    eyes={"blink": {8: "ABCCaaaaaaaaaaa.", 9: "AABCarrraarrraa."}},
    eyes_low={"blink": {3: "ACaraRa."}},
    suit=ICE, suit_far=ICE_FAR, wrap=ICE[1:], wrap_far=ICE_FAR[1:], boot=ICE_FAR, boot_far=ICE_FAR[:3], hand=ICE[2:],
    collar=None, sash=VIOLET, neck=ICE, scarf=VIOLET, back=shard, chest=facets, front=twinkle,
)  # fmt: skip


# --- shadow: the assassin ------------------------------------------------------------

NIGHT = rgb("0f0d1c", "1b1830", "2b2846", "424064", "666690")
NIGHT_FAR = rgb("0a0914", "131122", "1b1830", "25223c", "302d4c")
CLOAK = rgb("0c0a18", "171428", "26223c", "3a3656", "5a5680")
DUSK = rgb("2a1450", "482384", "6d3cb8", "9966e0", "c8a4ff")

SHADOW_HEAD = [
    ".....KKKKK......",
    "...KKLMMLKKK....",
    "..KKLMMLLLKKKK..",
    ".KKLMMLLLLLKKKk.",
    ".KLLMLLLLLLLLKK.",
    "KKLLLKKkkkkkkKLk",
    "KLLLKkXXXXXXXkKk",
    "KLLKkXXXXXXXXXk.",
    "KLLKkXEEFXXEEFX.",
    "KLLKkXXEEXXXEEX.",
    "KKLKkXnnnnnnnnn.",
    ".KLKKknNNNNNNnn.",
    ".kKLKKknnnnnnn..",
    "..kKKKKKknnnn...",
    "....kkkKKKkk....",
]


def cape(c: Canvas, rig: Rig) -> None:
    """A long cloak from the shoulders, torn at the hem, lifted by the wind."""
    ph, drape = cycle(rig), DRAPE[rig.anim]
    root = rig.body(8.0, -1.6)
    long = min(20.0, 43.5 - root[1] if drape < 40 else 20.0)
    for k, (spread, length) in enumerate(((-16, 0.86), (14, 0.9), (-7, 0.98), (5, 1.0))):
        ribbon(c, root, drape + spread, long * length, 1.6, ph + k * 0.9, CLOAK[: 4 if k > 1 else 3], 0.1)
    n = 7
    for k in range(n):
        a = math.radians(drape - 17 + 34 * k / (n - 1))
        reach = long * (0.9 + 0.1 * math.sin(k * 2.4)) + 0.8 * math.sin(ph + k)
        tip = (root[0] - math.sin(a) * reach, min(43.0, root[1] + math.cos(a) * reach))
        mid = ((root[0] + tip[0]) / 2, (root[1] + tip[1]) / 2)
        tone = -0.16 + 0.16 * math.sin(k * 1.9 + ph * 0.5)
        c.limb([root, mid, tip], [1.6, 2.3, 1.5 if k % 2 else 0.9], CLOAK, contact=0.12, bias=tone)
        lining = (mid[0] + (tip[0] - mid[0]) * 0.86, mid[1] + (tip[1] - mid[1]) * 0.86)
        c.limb([lining, tip], [1.0, 0.7], DUSK[1:4], contact=0)
    # The hood's peak
    c.limb(
        [rig.on_head(-4.5, -4.5), rig.on_head(-8.6, -6.4), rig.on_head(-10.4, -5.6)], [2.6, 1.5, 0.5], NIGHT[1:], 0.4
    )


def strap(c: Canvas, rig: Rig) -> None:
    leather = rgb("2c1a20", "4d2f2c", "744a38", "9c6a4c")
    c.limb([rig.body(9.4, 3.4), rig.body(3.0, -3.4)], [0.95, 0.95], leather, contact=0.35)
    c.limb([rig.body(6.4, 0.2), rig.body(6.3, 0.2)], [1.15, 1.15], STEEL[2:], contact=0.3)


def dagger(c: Canvas, rig: Rig) -> None:
    c.limb([rig.body(1.4, 3.8), rig.body(3.0, 6.4)], [0.8, 0.8], rgb("2c1a20", "744a38"), contact=0.45)
    c.limb([rig.body(3.0, 6.4), rig.body(3.4, 7.0)], [1.1, 1.1], STEEL[1:], contact=0.4)


SHADOW = Outfit(
    {**letters("kKLM", NIGHT[:4]), "X": (9, 7, 18), "n": (44, 40, 68), "N": (66, 62, 96), "E": (178, 112, 255),
     "F": (240, 220, 255)},
    SHADOW_HEAD,
    [".KLMKK..", "KLMLLKK.", "KLkkkkKk", "KLXEXEX.", "KKnNNnn.", ".kKnnn..", "..kKk..."],
    eyes={"blink": {8: "KLLKkXXXXXXXXXX.", 9: "KLLKkXnnXXXnnXX."}},
    eyes_low={"blink": {3: "KLXXXXX."}},
    suit=NIGHT, suit_far=NIGHT_FAR, wrap=NIGHT[1:], wrap_far=NIGHT_FAR, boot=NIGHT_FAR, boot_far=NIGHT_FAR[:3],
    hand=NIGHT[1:], collar=None, sash=DUSK, neck=NIGHT, scarf=None, back=cape, chest=strap, front=dagger,
)  # fmt: skip


# --- kitsune: the fox spirit ------------------------------------------------------------

SILK = rgb("6e688c", "a8a4bc", "dcd8e2", "f8f4f4", "ffffff")
SILK_FAR = rgb("4a4668", "6e688c", "8e8aa6", "a8a4bc", "c0bccc")
MIKO = rgb("540f28", "8e1a30", "c92f3e", "ee524e", "ff8c78")
MIKO_FAR = rgb("380a1e", "540f28", "7a162c", "8e1a30", "a62436")
FOX = rgb("7a2f1c", "b8521e", "ee8430", "ffb45c", "ffe0a0")

KITSUNE_HEAD = [
    "................",
    ".....HwWWwH.....",
    "...HwWWWWWWwH...",
    "..HwWWrWWWWrWw..",
    ".hHwWWRrWWrRWWH.",
    ".hHwWWWRWWRWWWW.",
    "hHHwWWWWWWWWWWWw",
    "hHHwkkkWWWkkkWWW",
    "ghHwkYEkWWkYEkW.",
    "ghHwWkkWWWWkkWWn",
    "ghHHRWWWWWWWWWNN",
    ".ghHRRrWWWWWWwNw",
    ".gghHRrWWWkkkkw.",
    "..gghHHwwwwwwH..",
    "....gghHHHHH....",
]


def fox_tails(c: Canvas, rig: Rig) -> None:
    ph = cycle(rig, 1 if rig.anim == "idle" else 2)
    lift = {"idle": 128, "wall_slide": 142, "fall": 138, "jump": 66, "tuck": 104}.get(rig.anim, 92)
    root = rig.body(0.8, -3.4)
    for turn, length, base, ramp in ((-26, 14.0, 1.9, FOX[:4]), (4, 17.0, 2.2, FOX)):
        a0 = lift + turn + 5 * math.sin(ph + turn)
        curl = 34 if rig.anim in ("idle", "wall_slide") else 12
        points, radii = [root], [1.3]
        x, y = root
        for k in range(1, 9):
            a = math.radians(a0 + curl * (k / 8) ** 1.5 * (1 if turn > 0 else 0.6) + 9 * math.sin(ph - k * 0.7 + turn))
            x, y = x - math.sin(a) * length / 8, y + math.cos(a) * length / 8
            points.append((max(2.5, x), min(42.0, y)))
            t = k / 8
            radii.append(base * (0.7 + 1.35 * math.sin(math.pi * min(1.0, t * 0.92 + 0.06))) if k < 8 else 0.6)
        c.limb(points[:7], radii[:7], ramp, contact=0.5)
        c.limb(points[5:], [r * 1.02 for r in radii[5:]], SILK[1:], contact=0)


def ears(c: Canvas, rig: Rig) -> None:
    flick = 0.9 if rig.anim == "idle" and rig.i in (7, 8, 15) else 0.0
    for x, lean in ((-3.8, -1.6 - flick), (3.4, 0.9)):
        pointed(c, rig, [(x - 2.9, -4.0), (x + lean, -11.6), (x + 3.0, -5.0)], SILK, 0.74, (0.05, -0.02), 0.5)
        pointed(
            c, rig, [(x - 1.2, -5.0), (x + lean * 0.9, -9.4), (x + 1.6, -5.4)], rgb("b04a62", "f0889a"), 0.6, contact=0
        )


KITSUNE = Outfit(
    {**letters("ghHwW", SILK), "r": FOX[2], "R": FOX[2], "k": (62, 34, 52), "Y": (255, 214, 84), "E": (40, 20, 40),
     "N": (56, 30, 48), "n": (110, 70, 90)},
    KITSUNE_HEAD,
    [".HwWWw..", "HwRWRWW.", "hwWWWWWw", "ghWEWEWn", "ghRWWWWN", ".ghHwwh.", "..gggh.."],
    eyes={"blink": {8: "ghHwWkkkWWWkkkW.", 9: "ghHwWWWWWWWWWWWn"}, "glance": {8: "ghHwkEYkWWkEYkW."}},
    eyes_low={"blink": {3: "ghWkWkWn"}},
    suit=SILK, suit_far=SILK_FAR, legs=MIKO, legs_far=MIKO_FAR, wrap=SILK, wrap_far=SILK_FAR,
    boot=LACQUER, boot_far=LACQUER[:3], collar=MIKO, sash=GOLD, neck=SILK, scarf=MIKO, back=fox_tails, front=ears,
)  # fmt: skip


# --- oni: the demon ------------------------------------------------------------------------

DEMON = rgb("4c0c24", "861a2c", "c4303a", "ea5a4a", "ff9a78")
DEMON_FAR = rgb("330819", "54101f", "861a2c", "9c2430", "b22e36")
MANE = rgb("5e5c80", "9896b4", "d0cfde", "f2f1f6", "ffffff")
TIGER = rgb("7a3a14", "b8681a", "f0a42c", "ffcb58", "ffe8a0")
TIGER_FAR = rgb("4c220e", "7a3a14", "a05818", "b8681a", "d08024")
IRON = rgb("14101e", "231d32", "39324c", "585070", "8680a0")

ONI_HEAD = [
    ".....HwwwwH.....",
    "...HwwWWWwwH....",
    "..HwWWWWwwRRRr..",
    ".hHwWWwwHRRRRRR.",
    ".hHwwwwHRRLLRLLR",
    "ghHwwwHRRRRRRRRR",
    "ghHwwwRRkkkRRkkk",
    "ghHwwHRRRkkkRkkR",
    "ghHwwrRRYYERRYYE",
    ".ghHwrRRYYYRRYYR",
    ".ghHwrRRRRRLLRRR",
    ".gghHrRkkkkkkkkR",
    "..ghHrrkFkkkkFk.",
    "...gghrrFRRRRF..",
    "....ggrrrrrrr...",
]


def mane(c: Canvas, rig: Rig) -> None:
    ph = cycle(rig)
    locks = ((-4.6, 5.0, 11, -26), (-5.6, 2.0, 13, -12), (-5.4, -1.5, 13, 4), (-3.8, -4.4, 11, 20))
    for k, (x, y, length, turn) in enumerate(locks):
        ribbon(
            c, rig.on_head(x, y), max(24, rig.angle) + turn, length, 1.8, ph + k * 0.8, MANE[: 5 if k % 2 else 4], 2.5
        )


def tiger(c: Canvas, rig: Rig) -> None:
    """A tiger skin around the hips, bare arms, a string of beads."""
    skirt = [rig.body(1.6, -4.7), rig.body(1.6, 4.7), rig.body(-3.4, 5.2), rig.body(-4.0, 0.4), rig.body(-3.4, -5.2)]
    c.shape(skirt, TIGER, 0.55, (0.05, -0.05), 0.45)
    for f in (-3.2, 0.0, 3.0):
        c.limb([rig.body(0.4, f + 0.6), rig.body(-2.2, f - 0.2)], [0.75, 0.4], IRON[:2], contact=0)
    for f in (-3.0, -1.0, 1.0, 3.0):
        c.limb(
            [rig.body(8.6 - 0.5 * (3 - abs(f)), f), rig.body(8.6 - 0.5 * (3 - abs(f)), f + 0.1)],
            [1.05, 1.05],
            BONE,
            0.4,
        )


def horns(c: Canvas, rig: Rig) -> None:
    for x, way in ((0.6, -1.0), (5.6, 0.7)):
        points = [(x, -3.6), (x + 1.0 * way, -7.0), (x + 0.4 * way + 0.8, -11.4)]
        c.limb([rig.on_head(*p) for p in points], [1.9, 1.5, 0.5], TIGER[1:], contact=0.55)
        c.limb([rig.on_head(x - 1.0, -4.8), rig.on_head(x + 1.4, -5.0)], [0.6, 0.6], TIGER[:2], contact=0)


ONI = Outfit(
    {**letters("ghHwW", MANE), **letters("rRL", DEMON[1:4]), "k": (40, 10, 26), "Y": (255, 226, 92), "E": (50, 16, 20),
     "F": (255, 252, 240)},
    ONI_HEAD,
    [".HwWwH..", "HwWwRRR.", "hwwRLRLR", "hHwRYRYR", "ghrRRRRR", ".gHkFkFk", "..grrr.."],
    eyes={"blink": {8: "ghHwwrRRkkkRRkkk", 9: ".ghHwrRRRRRRRRRR"}, "glance": {8: "ghHwwrRREYYRREYY"}},
    eyes_low={"blink": {3: "hHwRkRkR"}},
    suit=IRON, suit_far=IRON[:4], legs=DEMON, legs_far=DEMON_FAR, wrap=DEMON, wrap_far=DEMON_FAR,
    boot=IRON, boot_far=IRON[:3], hand=DEMON, collar=None, sash=TIGER, neck=DEMON, scarf=None,
    back=mane, chest=tiger, front=horns,
)  # fmt: skip


# Skin folder (scripts/collectableManager.py, SKIN_DEFS) -> what it wears
SKINS = {
    "homura": HOMURA, "shogun": SHOGUN, "chrome": CHROME, "crystal": CRYSTAL, "shadow": SHADOW,
    "kitsune": KITSUNE, "oni": ONI,
}  # fmt: skip


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--only", nargs="*", choices=SKINS, default=None)
    ap.add_argument("--preview", default=None, help="write a sheet of poses here instead")
    ap.add_argument("--low", action="store_true", help="preview at one pixel per game pixel")
    args = ap.parse_args()
    if args.preview:
        rows = {}
        for key in args.only or SKINS:
            f = ninja_frames(0.5 if args.low else 1.0, SKINS[key])
            rows[key] = f["idle"][:12:6] + f["run"][:6:2] + [f[a][0] for a in ("jump", "fall", "dash", "tuck", "slide")]
            rows[key] += [f["wall_slide"][0], f["swim"][0], f["swim"][2]]
        sheet(rows, 6 if args.low else 3).save(args.preview)
        return
    for key in args.only or SKINS:
        for root, scale in ((HIGH, 1.0), (LOW, 0.5)):
            for name, frames in ninja_frames(scale, SKINS[key]).items():
                for i, frame in enumerate(frames):
                    number = f"{i:02d}" if len(frames) > 9 else str(i)
                    write(frame, root, f"entities/player/{key}/{name}/{number}.png")


if __name__ == "__main__":
    main()
