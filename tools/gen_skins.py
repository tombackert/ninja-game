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
    CLOTH,
    EYES,
    EYES_LOW,
    GOLD,
    HIGH,
    LOW,
    NINJA_COLORS,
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
        0: "............",
        1: "...HHwwwH...",
        3: "drrRGGGRooR.",
        4: "ddrRGLLGRRRr",
        6: "ghHkYYykYYy.",
        7: "ghHkkYYkkYY.",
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
        reach = length * (0.75 + 0.18 * math.sin(ph + k * 2.1))
        ribbon(c, rig.on_head(x, y), up + (k % 3 - 1) * 7, reach, 1.6, ph + k * 1.7, FIRE[1:4], width, 0)
    for x, y, length in ((-1.6, -5.5, 5.5), (1.8, -5.5, 6)):
        ribbon(c, rig.on_head(x, y), up, length * (0.8 + 0.13 * math.sin(ph + x)), 1.2, ph + x, FIRE[3:], 1.5, 0)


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
    swap(NINJA_HEAD_LOW, {0: ".hHwH.", 2: "drGLRr", 3: "hkYkY."}),
    eyes={"blink": {6: "ghHkkkkkkkk.", 7: "ghHkGGkkGGk."}},
    eyes_low={"blink": {3: "hkGkG."}},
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
    "....KLMKK...",
    "..KLMMLLKKK.",
    ".GKLMLLLKKKK",
    "gGGGYYYYGGGG",
    "dgGGGGGGGGGG",
    "ddXkkkkkkkgg",
    "gGXsSEESSEE.",
    "ddXsSEESSEE.",
    "gGXAWWAAWWA.",
    ".dXaAkkkkA..",
    "..daaAGAa...",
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
    [".KLMK.", "KLKKKK", "gGYYGG", "dsESE.", "gAWAW.", ".aAA.."],
    eyes={"blink": {6: "gGXsSSSSSSS.", 7: "ddXsSkkSSkk."},
          "glance": {6: "gGXsEESSEES.", 7: "ddXsEESSEES."}},
    eyes_low={"blink": {3: "dsssS."}},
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
    "...SLLLSs...",
    "..SLWWLSSss.",
    ".SLWLLLSSSs.",
    ".SLLLLSSSSSs",
    "sSSSgggggggg",
    "gSgVVvvvvvVg",
    "gSgVvvvvvvVg",
    "gSgVVVVVVVVg",
    "ggSSgggggggs",
    ".gsSLSLSLSs.",
    "..ggSsSsSg..",
]


def visor(c: Canvas, rig: Rig) -> None:
    """The light behind the visor sweeps while it stands, and holds still in motion."""
    k = rig.i / rig.n
    x = 2.2 + 3.6 * math.sin(math.tau * k * 2) if rig.anim == "idle" else 4.2
    c.limb([rig.on_head(x - 2.6, 0.6), rig.on_head(x + 2.6, 0.6)], [0.95, 0.95], CYAN[1:4], contact=0, bias=-0.1)
    c.limb([rig.on_head(x - 0.8, 0.6), rig.on_head(x + 0.8, 0.6)], [1.1, 1.1], CYAN[3:], contact=0)
    # Antenna with a lamp
    c.limb(
        [rig.on_head(-4.4, -3.4), rig.on_head(-5.8, -10.6)], [1.4, 0.6 if c.scale == 1 else 1.1], STEEL, contact=0.45
    )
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
    wide = 1.3 if c.scale == 1 else 1.7
    ribbon(c, base, rig.angle - 12, rig.length * 0.8, rig.wave, ph + 1.3, CYAN[:3], wide - 0.1)
    ribbon(c, base, rig.angle, rig.length, rig.wave, ph, CYAN[1:], wide)
    if rig.anim in ("jump", "fall"):
        for foot in (rig.pose["near"], rig.pose["far"]):
            c.limb([(foot[0] + 0.6, foot[1] + 0.6), (foot[0] - 0.4, min(43.0, foot[1] + 5.5))], [1.4, 0.4], CYAN[1:], 0)


CHROME = Outfit(
    {**letters("gsSLW", STEEL), "V": GUNMETAL[0], "v": GUNMETAL[2]},
    CHROME_HEAD,
    [".SLWS.", "SLLSSs", "sSgggg", "gVvvvV", "gSLSLs", ".ggg.."],
    suit=STEEL, suit_far=STEEL_FAR, wrap=GUNMETAL, wrap_far=GUNMETAL[:4], boot=STEEL, boot_far=STEEL_FAR,
    hand=GUNMETAL, collar=None, sash=GUNMETAL, neck=GUNMETAL, scarf=None, back=jets, chest=core, front=visor,
)  # fmt: skip


# --- crystal: cut from one stone --------------------------------------------------

ICE = rgb("124a78", "2288b4", "4cc3e4", "a2eefa", "f4ffff")
ICE_FAR = rgb("0c3158", "165a88", "2078a4", "3098c0", "4cb4d6")
VIOLET = rgb("3c2070", "6a3cb0", "9a68e0", "c8a0ff", "f0dcff")

CRYSTAL_HEAD = [
    "...DWWWC....",
    "..DWWWCCCB..",
    ".CDDWDCCCBB.",
    "drrRRRRRooR.",
    "ddrrRRRRRRRr",
    "ABCaaaaaaaa.",
    "ABCaVVvaVVv.",
    "ABCaVVvaVVv.",
    "AABCDDDDDDC.",
    ".AABCDWWDC..",
    "..AABBCCB...",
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
    [".DWWC.", "CDWCCB", "drRRoR", "ACVaV.", "ABDDC.", ".ABB.."],
    eyes={"blink": {6: "ABCaaaaaaaa.", 7: "ABCarraarra."}},
    eyes_low={"blink": {3: "ACrar."}},
    suit=ICE, suit_far=ICE_FAR, wrap=ICE[1:], wrap_far=ICE_FAR[1:], boot=ICE_FAR, boot_far=ICE_FAR[:3], hand=ICE[2:],
    collar=None, sash=VIOLET, neck=ICE, scarf=VIOLET, back=shard, chest=facets, front=twinkle,
)  # fmt: skip


# --- shadow: the assassin ------------------------------------------------------------

NIGHT = rgb("0f0d1c", "1b1830", "2b2846", "424064", "666690")
NIGHT_FAR = rgb("0a0914", "131122", "1b1830", "25223c", "302d4c")
CLOAK = rgb("0c0a18", "171428", "26223c", "3a3656", "5a5680")
DUSK = rgb("2a1450", "482384", "6d3cb8", "9966e0", "c8a4ff")

SHADOW_HEAD = [
    "....KKKKK...",
    "..KKLMMLKKK.",
    ".KLMMLLLLKKk",
    "KKLMLLLLLLKK",
    "KLLKkkkkkkKk",
    "KLKkXXXXXXXk",
    "KLKkXEFXXEF.",
    "KLKkXXEXXXE.",
    "KKKkXnnnnnn.",
    ".kKKknNNNNn.",
    "..kkKKknnn..",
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
    [".KMLK.", "KLLLKK", "KLkkkk", "KXEXE.", "KknNn.", ".kKk.."],
    eyes={"blink": {6: "KLKkXXXXXXX.", 7: "KLKkXnnXXnn."}},
    eyes_low={"blink": {3: "KXXXX."}},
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
    "...HwWWwH...",
    "..HwWWWWWwH.",
    ".HwWrWWWrWw.",
    ".hwWRrWrRWWH",
    "hHwWWWWWWWWw",
    "hHwkkkWWkkkW",
    "hHwkYEWWkYE.",
    "ghHWWWWWWWWn",
    "ghHRWWWWWWNN",
    ".ghRrWWWWwNw",
    "..ghHWWkkw..",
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
    ["HwWWw.", "wRWRWW", "HWWWWw", "hWEWEn", "ghRWWN", ".ghww."],
    eyes={"blink": {5: "hHwWWWWWWWWW", 6: "hHwkkkWWkkk."}, "glance": {6: "hHwkEYWWkEY."}},
    eyes_low={"blink": {3: "hWkWkn"}},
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
    "...HwwwwH...",
    "..HwWWwRRRr.",
    ".hwWWwHRLLRL",
    "hHwwwHRRRRRR",
    "hHwwHRkkRRkk",
    "hHwwRRYYkRYY",
    "ghwwrRYERRYE",
    "ghHwrRRRLLRR",
    ".ghHrRkkkkkk",
    ".ggrrkFkkFk.",
    "...grrrrrr..",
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
    [".HwWH.", "HwWRRR", "wwRLRL", "hwRYRY", "grRRRR", ".gFkF."],
    eyes={"blink": {5: "hHwwRRkkkRkk", 6: "ghwwrRRRRRRR"}, "glance": {6: "ghwwrREYRREY"}},
    eyes_low={"blink": {3: "hwRkRk"}},
    suit=IRON, suit_far=IRON[:4], legs=DEMON, legs_far=DEMON_FAR, wrap=DEMON, wrap_far=DEMON_FAR,
    boot=IRON, boot_far=IRON[:3], hand=DEMON, collar=None, sash=TIGER, neck=DEMON, scarf=None,
    back=mane, chest=tiger, front=horns,
)  # fmt: skip


# --- the ones who have to be won ---------------------------------------------------------
# Not for sale (`won` in SKIN_DEFS). One per world and one for the whole road: the ninja's
# own body in a suit of another shade, one found thing on the head, one thing in the wind

NO_HEAD, NO_HEAD_LOW = ["............"] * 11, ["......"] * 6  # `front` draws all of it
FACE = [
    "...aaaaaa...",
    "..aaaaaaaa..",
    ".aaaaaaaaaa.",
    ".aaaaaaaaaa.",
    "aaaaaaaaaaa.",
    "aaakkkkkkkk.",
    "aaasSEESSEE.",
    "aaasSEESSEE.",
    "tTTUUUUUUUT.",
    ".tTTUUUUUT..",
    "..ttTTTTt...",
]
FACE_LOW = [".aaaa.", "aaaaaa", "aaakkk", "asESE.", "tTUUT.", ".tTt.."]
FACE_EYES = {
    "blink": {6: "aaasSSSSSSS.", 7: "aaasSkkSSkk."}, "glance": {6: "aaasEESSEES.", 7: "aaasEESSEES."},
    "fierce": {6: "aaaskEESkEE."},
}  # fmt: skip
FACE_EYES_LOW = {"glance": {3: "aEsES."}, "blink": {3: "askSk."}}


def face(hood, cloth: list) -> dict:
    """The colors of `FACE`: what covers the hair, and the cloth over the mouth."""
    ninja = {letter: NINJA_COLORS[letter] for letter in "sSEk"}
    return {"a": hood, **letters("tTU", cloth[1:4]), **ninja}


def wearing(suit: list, **kw) -> dict:
    """The ninja's clothes with the suit in another shade; wraps, collar and sash stay white."""
    far = [(int(r * 0.68), int(g * 0.68), int(b * 0.68)) for r, g, b in suit]
    return {"suit": suit, "suit_far": far, "boot": suit, "boot_far": far, "scarf": None, **kw}


def dot(c: Canvas, p, r: float, ramp, contact=0.0, bias=0.0) -> None:
    c.limb([p, (p[0] + 0.1, p[1])], [r, r], ramp, contact=contact, bias=bias)


def two_ends(c: Canvas, rig: Rig, root, ramp, width: float, length=1.0) -> None:
    """Both ends of a tied cloth in the wind, like those of the headband."""
    ribbon(c, root, rig.angle - 15, rig.length * 0.86 * length, rig.wave, rig.phase + 1.3, ramp[:3], width - 0.25)
    ribbon(c, root, rig.angle, rig.length * length, rig.wave, rig.phase, ramp, width)


def neck_cloth(ramp: list, length=1.0):
    """The ends of a cloth knotted at the neck."""

    def back(c: Canvas, rig: Rig) -> None:
        knot = rig.body(9.6, -3.4)
        two_ends(c, rig, knot, ramp, 1.85, length)
        c.limb([knot, (knot[0] + 0.8, knot[1])], [1.5, 1.4], ramp, contact=0.3)

    return back


# --- pilot: a leather cap, goggles, a long white scarf

UMBER = rgb("1c1520", "30222e", "46323e", "644a54", "8c7074")
HIDE = rgb("20121a", "3a2024", "5c3430", "855040", "b47a58")
CREAM = rgb("8a7c74", "b8aa98", "e0d4bc", "f6eedc", "ffffff")
BRASS = rgb("5a3216", "96601e", "d29a36", "f4cc64", "fff2b8")


def flying_cap(c: Canvas, rig: Rig) -> None:
    p = rig.on_head
    shell = [(-7.2, 0.8), (-7.0, -4.0), (-3.6, -8.0), (1.6, -8.6), (6.2, -6.0), (7.6, -1.6), (7.6, -0.4), (-2.0, 0.0),
             (-2.2, 4.6), (-6.0, 4.2)]  # fmt: skip
    pointed(c, rig, shell, HIDE, 0.56, (0.04, -0.055), 0.5)
    c.limb([p(-7.0, -1.6), p(7.2, -1.0)], [0.8, 0.8], HIDE[:2], contact=0)
    for x, r in ((1.8, 2.75), (6.6, 2.45)):
        dot(c, p(x, 0.9), r, BRASS[:4], 0.4)
        dot(c, p(x + 0.1, 0.9), r - 0.95, rgb("123a5c", "2a7cae", "7cc8ee", "e8fbff"), 0, 0.05)


PILOT = Outfit(
    face(HIDE[1], CREAM), FACE, FACE_LOW, **wearing(UMBER), back=neck_cloth(CREAM, 1.12), front=flying_cap
)  # fmt: skip


# --- miner: an iron hat with one small light

COAL = rgb("121318", "1f2128", "30343c", "484e58", "6e7682")
IRON_HAT = rgb("1a1c26", "2f3442", "4e5668", "7a8498", "b4bed0")
KERCHIEF = rgb("0e3a40", "17616a", "2a949a", "5cc8c4", "a8f0e4")
LAMP = rgb("ffb638", "ffe07a", "fff6cc", "ffffff")


def lamp_hat(c: Canvas, rig: Rig) -> None:
    p = rig.on_head
    shell = [(-7.4, -1.4), (-6.4, -5.6), (-3.0, -8.6), (2.0, -9.0), (6.0, -6.8), (7.6, -1.4)]
    pointed(c, rig, shell, IRON_HAT, 0.55, (0.05, -0.06), 0.45)
    c.limb([p(-8.6, -0.8), p(9.2, -0.8)], [1.05, 1.05], IRON_HAT[:4], contact=0.35)
    dot(c, p(6.6, -4.2), 2.3, IRON_HAT[:3], 0.4)
    dot(c, p(7.2, -4.2), 1.75, LAMP, 0, 0.12)


MINER = Outfit(
    face((42, 37, 46), KERCHIEF), FACE, FACE_LOW, FACE_EYES, FACE_EYES_LOW, **wearing(COAL),
    back=neck_cloth(KERCHIEF), front=lamp_hat,
)  # fmt: skip


# --- climber: a hood lined with fur, dark glasses, nothing in the wind

PINE = rgb("0f1e24", "18323a", "264a52", "3c686c", "649492")
PARKA = rgb("0f1c22", "183038", "264a50", "3e6a6c", "6a9694")


def fur_hood(c: Canvas, rig: Rig) -> None:
    p = rig.on_head
    shell = [(-8.4, 3.0), (-9.0, -3.0), (-7.4, -8.0), (-2.6, -10.2), (3.0, -9.8), (5.0, -7.2), (-0.6, -5.6),
             (-2.8, 0.0), (-1.2, 7.4), (-5.6, 8.0)]  # fmt: skip
    pointed(c, rig, shell, PARKA, 0.55, (0.03, -0.05), 0.5)
    fur = [p(5.6, -6.8), p(1.0, -6.6), p(-2.2, -3.2), p(-2.6, 1.6), p(-1.0, 6.6), p(2.0, 8.6)]
    c.limb(fur, [1.7, 1.9, 1.9, 1.9, 1.8, 1.5], CREAM, contact=0.4)
    c.limb([p(-1.0, 0.2), p(6.4, 0.4)], [0.9, 0.9], rgb("0e0c14", "1a1720"), contact=0)  # the strap
    c.limb([p(2.4, 0.4), p(5.0, 0.5)], [3.0, 2.9], rgb("0c0b16", "16142a", "262344"), contact=0.35)
    glass = rgb("2a2f78", "4a62b4", "86a8e4", "dceeff")
    c.limb([p(2.5, 0.4), p(5.0, 0.5)], [2.0, 1.9], glass, contact=0, bias=0.04)


CLIMBER = Outfit(face(PARKA[1], CLOTH), FACE, FACE_LOW, **wearing(PINE), front=fur_hood)


# --- diver: a brass helmet, its hose leading nowhere

PETROL = rgb("0c1a2a", "143042", "1e465a", "326478", "58909e")
PORTHOLE = rgb("06222e", "0c3e4c", "17687a", "3fb0b4", "c4fff0")
HOSE = rgb("2a1216", "5c2420", "8e3c2a", "b85c3a")


def hose(c: Canvas, rig: Rig) -> None:
    ribbon(c, rig.on_head(-7.4, 2.4), rig.angle, rig.length, rig.wave * 1.2, rig.phase, HOSE, 1.35)


def brass_helmet(c: Canvas, rig: Rig) -> None:
    p = rig.on_head
    c.limb([p(0.2, -0.6), p(0.4, 0.4)], [7.6, 7.6], BRASS, contact=0.55)
    c.limb([p(-5.2, 8.2), p(5.6, 8.2)], [1.6, 1.6], BRASS[:4], contact=0.5)
    c.limb([p(-1.4, -9.8), p(1.8, -9.8)], [1.3, 1.3], BRASS[1:], contact=0.4)
    c.limb([p(4.2, 0.2), p(4.4, 0.2)], [4.7, 4.7], BRASS[:2], contact=0)
    c.limb([p(4.4, 0.2), p(4.6, 0.2)], [3.7, 3.7], PORTHOLE[:4], contact=0, bias=-0.02)
    c.limb([p(3.0, -1.8), p(4.6, -2.4)], [0.7, 0.7], PORTHOLE[4:], contact=0)
    dot(c, p(-4.6, 0.6), 1.9, BRASS[:2])
    dot(c, p(-4.6, 0.6), 1.15, PORTHOLE[1:4])


DIVER = Outfit({}, NO_HEAD, NO_HEAD_LOW, **wearing(PETROL), back=hose, front=brass_helmet)


# --- nomad: one long cloth, wound round and round

INDIGO = rgb("101a52", "1d3488", "3058c0", "5c8ae6", "a4c8ff")


def long_cloth(c: Canvas, rig: Rig) -> None:
    base = rig.on_head(-6.4, -2.2)
    ribbon(c, base, rig.angle - 10, rig.length, rig.wave * 1.2, rig.phase + 1.0, INDIGO[:3], 2.0)
    ribbon(c, base, rig.angle + 3, rig.length * 1.3, rig.wave * 1.3, rig.phase, INDIGO, 2.3)


def turban(c: Canvas, rig: Rig) -> None:
    p = rig.on_head
    c.limb([p(-0.6, 0.6), p(0.4, 3.6)], [6.4, 5.6], INDIGO[:4], contact=0.55)  # the veil
    slit = [(-0.4, -0.8), (8.4, -0.6), (8.0, 2.6), (-0.2, 2.8)]
    pointed(c, rig, slit, rgb("3a2222", "704434", "966046"), 0.5, (0.05, 0), 0)
    for x in (2.6, 6.0):
        c.limb([p(x, 0.2), p(x, 1.8)], [0.75, 0.75], rgb("140e1c"), contact=0)
    for y, r, x0, x1 in ((-2.4, 2.3, -6.6, 7.0), (-5.4, 2.5, -5.6, 6.0), (-8.0, 2.0, -3.0, 3.4)):
        c.limb([p(x0, y + 0.7), p(0.4, y), p(x1, y - 0.7)], [r * 0.85, r, r * 0.85], INDIGO, contact=0.45)


NOMAD = Outfit(
    {}, NO_HEAD, NO_HEAD_LOW, hand=rgb("5a3630", "8c5a46", "b87e5e"), collar=INDIGO, neck=INDIGO, scarf=None,
    back=long_cloth, front=turban,
)  # fmt: skip


# --- astronaut: a white helmet, the dark in its glass, the ends of a headband behind it

MOON = rgb("23243a", "3a3c56", "575a76", "7e829c", "aeb2c6")
SHELL = rgb("6a6880", "a09eb0", "d0ced4", "f2efe8", "ffffff")
RIM = rgb("35344a", "585870", "85859a", "b0aebc")
ORANGE = rgb("6e2a14", "b4501c", "ee8232", "ffa850", "ffd89a")


def loose_ends(c: Canvas, rig: Rig) -> None:
    two_ends(c, rig, rig.on_head(-7.8, 0.6), ORANGE, 1.75, 1.05)


def space_helmet(c: Canvas, rig: Rig) -> None:
    p = rig.on_head
    c.limb([p(-0.6, -0.8), p(0.2, 0.2)], [8.0, 7.8], SHELL, contact=0.55)
    c.limb([p(-4.6, 8.0), p(5.4, 8.0)], [1.4, 1.4], RIM, contact=0.45)
    c.limb([p(1.4, -0.6), p(4.6, -0.4)], [5.0, 4.8], RIM[:2], contact=0)
    c.limb([p(1.8, -0.6), p(4.9, -0.4)], [4.1, 3.9], rgb("0a0a1a", "141a38", "24386c"), contact=0, bias=0.02)
    c.limb([p(1.6, -2.8), p(4.6, -3.2)], [0.75, 0.75], rgb("e08a3c", "ffe0a0"), contact=0, bias=0.1)


ASTRONAUT = Outfit({}, NO_HEAD, NO_HEAD_LOW, **wearing(MOON), back=loose_ends, front=space_helmet)


# --- first: the ninja, once the headband has turned to gold

GOLD_BAND = rgb("8a5420", "d08a28", "ffc83c", "ffe680", "fffbd8")
DEEP = rgb("0f0d20", "191830", "262846", "3a4068", "5a6696")
DEEP_FAR = rgb("0a0918", "121124", "191830", "212240", "2b2e54")


def third_end(c: Canvas, rig: Rig) -> None:
    if rig.anim != "tuck":
        base = rig.on_head(-7.0, 1.4)
        ribbon(c, base, rig.angle + 9, rig.length * 1.25, rig.wave * 1.2, rig.phase + 0.7, GOLD_BAND[1:4], 1.6)


FIRST = Outfit(
    {**NINJA_COLORS, **letters("drRo", [GOLD_BAND[0], GOLD_BAND[1], GOLD_BAND[2], GOLD_BAND[4]])},
    NINJA_HEAD, NINJA_HEAD_LOW, EYES, EYES_LOW,
    suit=DEEP, suit_far=DEEP_FAR, boot=DEEP, boot_far=DEEP_FAR, scarf=GOLD_BAND, back=third_end,
)  # fmt: skip


# Skin folder (scripts/collectableManager.py, SKIN_DEFS) -> what it wears
SKINS = {
    "homura": HOMURA, "shogun": SHOGUN, "chrome": CHROME, "crystal": CRYSTAL, "shadow": SHADOW,
    "kitsune": KITSUNE, "oni": ONI,
    "pilot": PILOT, "miner": MINER, "climber": CLIMBER, "diver": DIVER, "nomad": NOMAD, "astronaut": ASTRONAUT,
    "first": FIRST,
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
