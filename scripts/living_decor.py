"""Living decor: the trees, crystals and lights of the decor plan, alive.

The decor plan (scripts/decor.py) says where trees, crystal groups, torches
and lanterns stand. This module draws them and keeps them moving, in the
manner of the reactive foliage (scripts/foliage.py):

- **Pixel art baked here**, in the palette of the world: every tree is a
  trunk and a shaded crown, pre-baked in BEND_STEPS sway states; crystal
  groups in a resting and two flashing states; stone lanterns in two
  flicker states. Nothing comes from a PNG.
- **Trees** sway in the wind and swing on a spring-damper when someone runs
  through them; a dash shakes the crown and knocks a burst of leaves loose.
- **Leaves** come loose from the crowns now and then, flutter down with the
  wind, settle on the ground and fade after a while.
- **Crystals** pulse in the lighting (scripts/lighting.py) and flash when
  someone dashes past or a shot hits them.
- **Torches and lanterns** flicker and flare up as a figure passes.

Strictly a picture: every choice comes from a hash of positions and the
frame counter, never from RNGService or `random`, so it changes nothing a
replay, the server or the simulation sees.
"""

from __future__ import annotations

import math
import random
from functools import partial
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

import pygame

from scripts import decor
from scripts.dressing import dress_hash

VIEW_W, VIEW_H = 640, 360
UPDATE_MARGIN = 96

BEND_HALF_STEPS = 4
BEND_STEPS = BEND_HALF_STEPS * 2 + 1

# Wind per world (as the foliage's: scripts/foliage.py)
WIND = {"sky": 0.24, "desert": 0.34, "mars": 0.26, "lagoon": 0.22, "deep": 0.14, "cave": 0.10}

# A figure this fast counts as dashing past (px per frame)
FAST = 2.6

LEAF_RATE = 1 / 52000  # chance per frame and square pixel of crown that a leaf comes loose
LEAF_BURST = 9  # leaves a dash knocks loose
LEAF_BURST_COOLDOWN = 45  # frames before the same tree drops another burst
LEAF_REST = 300  # frames a leaf lies on the ground before it fades
LEAF_FADE = 60
MAX_LEAVES = 160

_RGB = Tuple[int, int, int]

# ---------------------------------------------------------------------------
# Palettes (dark -> light)
# ---------------------------------------------------------------------------

CROWNS: Dict[str, Tuple[_RGB, ...]] = {
    # deep shade, shade, leaf, lit leaf, highlight: dark and saturated
    "sky": ((15, 39, 56), (26, 69, 59), (46, 106, 66), (80, 155, 75), (126, 192, 90)),
    "desert": ((34, 38, 30), (54, 70, 38), (86, 106, 46), (126, 144, 62), (172, 182, 94)),
    "mars": ((38, 16, 42), (72, 28, 62), (112, 46, 82), (160, 76, 102), (210, 126, 130)),
}
BARK: Dict[str, Tuple[_RGB, ...]] = {
    # outline, shadow, bark, lit bark
    "sky": ((44, 22, 24), (70, 33, 31), (98, 53, 48), (148, 85, 66)),
    "desert": ((52, 34, 26), (84, 58, 40), (116, 84, 56), (160, 122, 82)),
    "mars": ((32, 18, 32), (56, 34, 50), (84, 54, 70), (122, 84, 98)),
}
# The Japanese cherry tree in full bloom: its petals and its dark, gnarled wood
SAKURA_CROWN: Tuple[_RGB, ...] = ((86, 36, 66), (150, 70, 108), (210, 120, 156), (240, 172, 198), (255, 224, 236))
SAKURA_BARK: Tuple[_RGB, ...] = ((30, 20, 26), (54, 36, 42), (80, 56, 60), (116, 86, 88))
BLOSSOM = ((226, 128, 164), (250, 196, 214))

CRYSTALS: Dict[str, Tuple[_RGB, ...]] = {
    # outline, dark facet, light facet, highlight
    "cyan": ((18, 58, 84), (34, 126, 170), (92, 204, 238), (206, 250, 255)),
    "amethyst": ((50, 24, 86), (104, 56, 164), (166, 116, 232), (236, 212, 255)),
    "teal": ((12, 62, 64), (28, 144, 134), (86, 226, 206), (210, 255, 246)),
}
CRYSTAL_ROCK: Dict[str, Tuple[_RGB, ...]] = {
    "mars": ((70, 30, 24), (110, 50, 34), (150, 76, 48)),
    "cave": ((36, 38, 48), (58, 62, 76), (86, 92, 108)),
    "deep": ((20, 42, 52), (34, 66, 76), (54, 96, 104)),
}
# What glows in each world: the crystal palette and its light color
CRYSTAL_OF_WORLD = {"mars": "cyan", "deep": "teal"}  # the caves mix cyan and amethyst
CRYSTAL_LIGHTS = {"cyan": (72, 232, 255), "amethyst": (186, 124, 255), "teal": (76, 228, 220)}

STONE: Dict[str, Tuple[_RGB, ...]] = {
    "sky": ((52, 56, 66), (88, 94, 104), (128, 134, 142), (170, 174, 178)),
    "desert": ((92, 66, 44), (136, 102, 66), (178, 142, 96), (214, 186, 136)),
    "mars": ((70, 34, 30), (112, 56, 42), (156, 86, 60), (196, 128, 92)),
}
FLAME = ((236, 124, 46), (255, 190, 92), (255, 236, 170))

_BAYER = ((0.0, 0.5), (0.75, 0.25))


def _px(surf: pygame.Surface, x: int, y: int, col) -> None:
    if 0 <= x < surf.get_width() and 0 <= y < surf.get_height():
        surf.set_at((x, y), col)


def _lerp(a: _RGB, b: _RGB, t: float) -> _RGB:
    return (round(a[0] + (b[0] - a[0]) * t), round(a[1] + (b[1] - a[1]) * t), round(a[2] + (b[2] - a[2]) * t))


# ---------------------------------------------------------------------------
# Trees
# ---------------------------------------------------------------------------

TREE_W, TREE_H = 56, 54
TREE_AX, TREE_AY = 28, 53  # where the trunk meets the ground
TREE_VARIANTS = 4
SAKURA = 3  # the cherry tree: the sky's only

# Lazy pure-Python flat lookup tables for zero-NumPy pixel-exact tree baking
_TREE_COMMON: Optional[Tuple[List[bool], List[bool], List[float], List[bool]]] = None


def _tree_common_tables() -> Tuple[List[bool], List[bool], List[float], List[bool]]:
    global _TREE_COMMON
    if _TREE_COMMON is None:
        h37 = [bool(dress_hash(x, y, 37) & 1) for y in range(TREE_H) for x in range(TREE_W)]
        h29 = [(dress_hash(x, y, 29) & 0xF) == 0 for y in range(TREE_H) for x in range(TREE_W)]
        bayer = [_BAYER[y & 1][x & 1] * 0.5 - 0.25 for y in range(TREE_H) for x in range(TREE_W)]
        parity = [bool((x + y) & 1) for y in range(TREE_H) for x in range(TREE_W)]
        _TREE_COMMON = (h37, h29, bayer, parity)
    return _TREE_COMMON


class _TreeShape:
    """A tree's build: trunk, branches and the leaf clumps of its crown (anchor-relative)."""

    def __init__(self, variant: int) -> None:
        rng = random.Random(7919 + variant)  # baking only: the same tree on every machine
        self.blossom = variant == 2
        self.sakura = variant == SAKURA
        if variant == 0:  # old oak, a heavy branch reaching out
            self.trunk_h, self.lean, self.base_half, self.top_half = 30, 0.06, 4.2, 2.2
            blobs = [(-2, -39, 11), (9, -42, 9), (-12, -33, 9), (12, -31, 8), (0, -29, 9), (19, -24, 6)]
            self.branches = [(17, 19, -24, 2), (20, -11, -31, 1), (24, 7, -38, 1)]
        elif variant == 1:  # tall, slender, layered
            self.trunk_h, self.lean, self.base_half, self.top_half = 34, -0.04, 3.6, 1.8
            blobs = [(0, -45, 8), (-5, -38, 9), (6, -36, 8), (-7, -28, 8), (7, -27, 8), (0, -32, 9)]
            self.branches = [(20, -8, -28, 1), (24, 8, -27, 1)]
        elif variant == SAKURA:  # cherry tree: a leaning, gnarled trunk, blossom in flat tiers
            self.trunk_h, self.lean, self.base_half, self.top_half = 22, 0.14, 3.6, 2.0
            blobs = [(-12, -29, 8), (1, -33, 10), (15, -30, 8), (-22, -25, 6), (24, -25, 6), (-4, -25, 7)]
            blobs += [(9, -24, 7), (3, -41, 7), (-9, -38, 6)]
            self.branches = [(13, -19, -26, 2), (15, 22, -26, 2), (19, -4, -36, 1), (17, 12, -36, 1)]
        else:  # wide and spreading, in blossom
            self.trunk_h, self.lean, self.base_half, self.top_half = 26, -0.05, 4.0, 2.4
            blobs = [(-12, -31, 9), (11, -32, 10), (0, -36, 10), (-21, -26, 7), (21, -27, 7), (-2, -27, 8)]
            self.branches = [(16, -20, -26, 2), (17, 20, -27, 2)]
        for _k in range(3):  # small clumps poking out of the crown
            bx, by, r = blobs[rng.randrange(len(blobs))]
            a = rng.uniform(0, math.tau)
            blobs.append((round(bx + math.cos(a) * r * 0.8), round(by + math.sin(a) * r * 0.6), rng.randint(4, 5)))
        self.blobs = blobs
        # Branches: (height on the trunk, end x, end y, thickness), ending inside a clump
        self.crown_top = min(by - r for _bx, by, r in blobs)
        self.crown_base = max(by + r for _bx, by, r in blobs)
        # Precomputed flat pure-Python hash tables for this variant (bend-independent, zero NumPy)
        cell_lum: List[float] = []
        cell_gap: List[bool] = []
        h41: List[bool] = []
        h31_keep: List[bool] = []
        for y in range(TREE_H):
            yy = y >> 1
            ysh = yy & 1
            for x in range(TREE_W):
                c = dress_hash((x + ysh) >> 1, yy, 11 + variant)
                cell_lum.append(((c & 0xFF) / 255.0 - 0.5) * 0.46)
                cell_gap.append(((c >> 8) & 7) == 0)
                h41.append((dress_hash(x, y, 41 + variant) & 7) == 0)
                h31_keep.append((dress_hash(x, y, 31 + variant) & 7) != 0)
        self._cell_lum = cell_lum
        self._cell_gap = cell_gap
        self._h41 = h41
        self._h31_keep = h31_keep

    def leaves_box(self) -> Tuple[int, int, int, int]:
        """Where its leaves come loose, relative to the anchor: the crown's lower half."""
        xs = [bx - r for bx, _by, r in self.blobs] + [bx + r for bx, _by, r in self.blobs]
        y0 = (self.crown_top + self.crown_base) // 2
        return (min(xs) + 3, y0, max(xs) - min(xs) - 6, self.crown_base - y0)


_SHAPES: Dict[int, _TreeShape] = {}
_TREES: Dict[Tuple[str, int, int, bool], pygame.Surface] = {}


def tree_shape(variant: int) -> _TreeShape:
    shape = _SHAPES.get(variant)
    if shape is None:
        shape = _SHAPES[variant] = _TreeShape(variant)
    return shape


def tree_sprite(world: str, variant: int, step: int, flip: bool) -> pygame.Surface:
    """A tree of `world` in sway state `step` (-BEND_HALF_STEPS..+BEND_HALF_STEPS), anchor TREE_AX, TREE_AY."""
    step = max(-BEND_HALF_STEPS, min(BEND_HALF_STEPS, step))
    key = (world if world in CROWNS else "sky", variant % TREE_VARIANTS, step, flip)
    hit = _TREES.get(key)
    if hit is None:
        if flip:
            hit = pygame.transform.flip(tree_sprite(world, variant, -step, False), True, False)
        else:
            hit = _bake_tree(key[0], key[1], step / BEND_HALF_STEPS)
        _TREES[key] = hit
    return hit


def _bake_tree(world: str, variant: int, bend: float) -> pygame.Surface:
    shape = tree_shape(variant)
    crown = SAKURA_CROWN if shape.sakura else CROWNS[world]
    bark = SAKURA_BARK if shape.sakura else BARK[world]
    w_px, h_px = TREE_W, TREE_H
    ax, ay = TREE_AX, TREE_AY
    buf = bytearray(w_px * h_px * 4)
    span = float(shape.crown_base - shape.crown_top)
    inv_top = 1.0 / float(-shape.crown_top)
    bend34 = bend * 3.4
    sqrt = math.sqrt
    crown_top = shape.crown_top
    shifts = [bend34 * (((ay - y) * inv_top) ** 1.6) if y < ay else 0.0 for y in range(h_px)]

    def put(x: int, y: int, col: _RGB) -> None:
        if 0 <= x < w_px and 0 <= y < h_px:
            o = (y * w_px + x) << 2
            buf[o] = col[0]
            buf[o + 1] = col[1]
            buf[o + 2] = col[2]
            buf[o + 3] = 255

    # 1. Trunk: flared roots, bark lit from the left, grooves and a knot
    knot = round(shape.trunk_h * 0.42)
    lean = shape.lean
    for i in range(shape.trunk_h + 1):
        t = i / shape.trunk_h
        half = shape.base_half + (shape.top_half - shape.base_half) * t**0.6
        if i < 4:
            half += (4 - i) ** 1.4 * 0.55  # roots spread into the ground
        yi = ay - i
        cx = ax + lean * i + (shifts[yi] if 0 <= yi < h_px else bend34 * max(0.0, i * inv_top) ** 1.6)
        x0, x1 = round(cx - half), round(cx + half)
        wdt = max(2, x1 - x0)
        for x in range(x0, x0 + wdt):
            k = x - x0
            if k == 0 or k == wdt - 1:
                col = bark[0]
            else:
                u = (k + 0.5) / wdt
                v = 3.5 - u * 2.7
                rel = round(x - cx)
                g = dress_hash(rel + 64, (i + rel * 3) // 4, 5 + variant)
                if g & 3 == 0:
                    v -= 1.1  # a groove in the bark
                elif g & 7 == 1:
                    v += 0.7  # a ridge catching light
                col = bark[max(1, min(3, round(v + _BAYER[i & 1][x & 1] * 0.6 - 0.3)))]
            put(x, yi, col)
        if i == knot:
            kx = round(cx + 0.5)
            put(kx, yi, bark[0])
            put(kx + 1, yi, bark[0])
            put(kx, yi - 1, bark[3])
    # Branches, thick near the trunk: bark on top, shadow beneath
    for h0, ex, ey, thick in shape.branches:  # (height on the trunk, end x, end y, thickness)
        yi0 = ay - h0
        bx0 = lean * h0 + (shifts[yi0] if 0 <= yi0 < h_px else bend34 * max(0.0, h0 * inv_top) ** 1.6)
        by0 = -h0
        n = max(1, round(max(abs(ex - bx0), abs(ey - by0))))
        for j in range(n + 1):
            t = j / n
            ry = by0 + (ey - by0) * t
            sh = bend34 * ((-ry) * inv_top) ** 1.6 if ry < 0 else 0.0
            x = round(ax + bx0 + (ex - bx0) * t + sh * t)
            y = round(ay + ry)
            w = thick if t < 0.6 else 1
            for d in range(w):
                put(x, y - d, bark[2] if d == w - 1 else bark[1])
            put(x, y + 1, bark[0])

    # 2. Crown: iterate circle chords per blob into flat 1D buffers (pure Python, pixel-exact)
    n_px = w_px * h_px
    best_d = [-1.0] * n_px
    second_d = [-1.0] * n_px
    best_nx = [0.0] * n_px
    best_ny = [0.0] * n_px
    hit_indices: List[int] = []
    min_y_lim = max(0, ay + crown_top - 2)
    max_y_lim = min(h_px - 1, ay + shape.crown_base + 2)

    for bx, by, r in shape.blobs:
        r2 = r * r
        inv_r = 1.0 / r
        y0 = max(min_y_lim, ay + by - r)
        y1 = min(max_y_lim, ay + by + r)
        for y in range(y0, y1 + 1):
            dy = (y - ay) - by
            rem = r2 - dy * dy
            if rem < 0:
                continue
            dx_max = sqrt(rem)
            cx_f = ax + shifts[y] + bx
            x0 = max(0, math.ceil(cx_f - dx_max))
            x1 = min(w_px - 1, math.floor(cx_f + dx_max))
            row = y * w_px
            ny = dy * inv_r
            for x in range(x0, x1 + 1):
                dx = x - cx_f
                d2 = dx * dx + dy * dy
                if d2 > r2:
                    continue
                depth = 1.0 - sqrt(d2) * inv_r
                idx = row + x
                bd = best_d[idx]
                if bd < 0.0:
                    best_d[idx] = depth
                    best_nx[idx] = dx * inv_r
                    best_ny[idx] = ny
                    hit_indices.append(idx)
                elif depth > bd:
                    second_d[idx] = bd
                    best_d[idx] = depth
                    best_nx[idx] = dx * inv_r
                    best_ny[idx] = ny
                elif depth > second_d[idx]:
                    second_d[idx] = depth

    cell_lum = shape._cell_lum
    cell_gap = shape._cell_gap
    h41 = shape._h41
    h31_keep = shape._h31_keep
    lum_arr = [0.0] * n_px
    for idx in hit_indices:
        ry_i = (idx // w_px) - ay
        lum = 0.6 - 0.5 * (best_nx[idx] * 0.55 + best_ny[idx] * 0.8)
        t_bot = (ry_i - crown_top) / span - 0.4
        if t_bot > 0.0:
            lum -= 0.42 * t_bot
        sd = second_d[idx]
        if sd >= 0.0:
            diff = best_d[idx] - sd
            if diff < 0.14:
                lum -= 0.4 * (1.0 - diff / 0.14)  # the crease where two clumps meet
        lum += cell_lum[idx]
        if cell_gap[idx] and best_d[idx] > 0.2:
            lum -= 0.45  # a gap between the leaves, the shade within
        lum_arr[idx] = lum

    # Single leaves sticking out of the rim (sorted so overwrites match exact (y, x) order)
    hit_indices.sort()
    c0, c1 = crown[0], crown[1]
    for idx in hit_indices:
        x = idx % w_px
        col = c1 if lum_arr[idx] > 0.55 else c0
        if x + 1 < w_px:
            nb = idx + 1
            if best_d[nb] < 0.0 and h41[nb]:
                o = nb << 2
                buf[o] = col[0]
                buf[o + 1] = col[1]
                buf[o + 2] = col[2]
                buf[o + 3] = 255
        if x > 0:
            nb = idx - 1
            if best_d[nb] < 0.0 and h41[nb]:
                o = nb << 2
                buf[o] = col[0]
                buf[o + 1] = col[1]
                buf[o + 2] = col[2]
                buf[o + 3] = 255
        if idx >= w_px:
            nb = idx - w_px
            if best_d[nb] < 0.0 and h41[nb]:
                o = nb << 2
                buf[o] = col[0]
                buf[o + 1] = col[1]
                buf[o + 2] = col[2]
                buf[o + 3] = 255

    h37, h29, bayer, parity = _tree_common_tables()
    blossom = shape.blossom
    for idx in hit_indices:
        x = idx % w_px
        edge = (
            x == 0
            or x == w_px - 1
            or idx < w_px
            or idx >= n_px - w_px
            or best_d[idx + 1] < 0.0
            or best_d[idx - 1] < 0.0
            or best_d[idx + w_px] < 0.0
            or best_d[idx - w_px] < 0.0
        )
        lum = lum_arr[idx]
        if edge:
            if not h31_keep[idx]:
                continue  # a notch: the rim is leaves, not a line
            col = c0 if (lum < 0.85 or parity[idx]) else c1
        else:
            ci = round(lum * 4.0 + bayer[idx])
            if ci < 0:
                ci = 0
            elif ci > 4:
                ci = 4
            if ci == 4 and h37[idx]:
                ci = 3  # highlights only here and there
            col = crown[ci]
            if blossom and ci >= 3 and h29[idx]:
                col = BLOSSOM[ci - 3]
        o = idx << 2
        buf[o] = col[0]
        buf[o + 1] = col[1]
        buf[o + 2] = col[2]
        buf[o + 3] = 255

    return pygame.image.frombytes(bytes(buf), (w_px, h_px), "RGBA")


def leaf_colors(world: str, variant: int) -> Tuple[_RGB, ...]:
    if tree_shape(variant).sakura:
        return (SAKURA_CROWN[2], SAKURA_CROWN[3], SAKURA_CROWN[3], SAKURA_CROWN[4])  # petals
    crown = CROWNS.get(world, CROWNS["sky"])
    cols: Tuple[_RGB, ...] = (crown[2], crown[3], crown[3], crown[4])
    if tree_shape(variant).blossom:
        cols = cols + BLOSSOM
    return cols


# ---------------------------------------------------------------------------
# Crystal groups
# ---------------------------------------------------------------------------

CRYSTAL_W, CRYSTAL_H = 40, 26
CRYSTAL_AX, CRYSTAL_AY = 20, 25
CRYSTAL_VARIANTS = 3
FLASH_STEPS = 3  # resting, bright, white-hot
_CRYSTALS: Dict[Tuple[str, str, int, int], pygame.Surface] = {}


def crystal_kind(world: str, tx: int, ty: int) -> str:
    """Which crystal grows at a spot: the world's, in the caves cyan or amethyst by the spot."""
    if world in CRYSTAL_OF_WORLD:
        return CRYSTAL_OF_WORLD[world]
    return "amethyst" if dress_hash(tx, ty, 71) & 1 else "cyan"


def crystal_sprite(world: str, kind: str, variant: int, flash: int) -> pygame.Surface:
    key = (world, kind, variant % CRYSTAL_VARIANTS, max(0, min(FLASH_STEPS - 1, flash)))
    hit = _CRYSTALS.get(key)
    if hit is None:
        hit = _CRYSTALS[key] = _bake_crystal(*key)
    return hit


def _bake_crystal(world: str, kind: str, variant: int, flash: int) -> pygame.Surface:
    rng = random.Random(4231 + variant)  # baking only
    white = (255, 255, 255)
    mix = (0.0, 0.24, 0.45)[flash]
    pal = tuple(_lerp(c, white, mix * (0.6 if i == 0 else 1.0)) for i, c in enumerate(CRYSTALS[kind]))
    rock = CRYSTAL_ROCK.get(world, CRYSTAL_ROCK["cave"])
    surf = pygame.Surface((CRYSTAL_W, CRYSTAL_H), pygame.SRCALPHA)
    ax, ay = CRYSTAL_AX, CRYSTAL_AY
    count = 3 + variant
    shards = []
    for k in range(count):
        t = k / (count - 1) - 0.5
        x = round(t * 22) + rng.randint(-1, 1)
        h = round(19 - abs(t) * 18) + rng.randint(-2, 2)
        shards.append((x, max(6, h), rng.choice((3, 4, 5)), t * 0.5 + rng.uniform(-0.08, 0.08)))
    shards.sort(key=lambda s: s[1])  # the short ones in front of the tall
    shards = shards[::-1]
    for sx, h, w, lean in shards:
        for i in range(h):
            t = i / max(1, h - 1)
            half = (w / 2.0) * (1.0 - max(0.0, (t - 0.62) / 0.38))
            cx = ax + sx + lean * i
            x0, x1 = math.floor(cx - half), math.ceil(cx + half)
            y = ay - 2 - i
            for x in range(x0, x1 + 1):
                if x == x0 or x == x1:
                    col = pal[0]
                elif x < cx:
                    col = pal[2]
                else:
                    col = pal[1]
                if x == round(cx - half * 0.35) and 0.15 < t < 0.8:
                    col = pal[3]  # the glint
                _px(surf, x, y, col)
            if half < 0.8:
                _px(surf, round(cx), y, pal[3] if i == h - 1 else pal[2])
    # The rock they grow from
    for x in range(ax - 15, ax + 16):
        h = dress_hash(x, variant, 83)
        _px(surf, x, ay, rock[0])
        _px(surf, x, ay - 1, rock[1 + (h & 1)])
        if abs(x - ax) < 12 and h & 6 == 0:
            _px(surf, x, ay - 2, rock[1])
    return surf


# ---------------------------------------------------------------------------
# Stone lanterns
# ---------------------------------------------------------------------------

LANTERN_W, LANTERN_H = 13, 19
LANTERN_AX, LANTERN_AY = 6, 18
LANTERN_STYLES = 2  # 0: a stone toro, 1: a red paper chochin hanging from a post
CHOCHIN_LIGHT_DX = 3  # where the chochin hangs, right of its post
_LANTERNS: Dict[Tuple[str, int, int, int], pygame.Surface] = {}
_CHOCHIN = ((58, 18, 20), (140, 30, 30), (198, 52, 42), (236, 104, 66), (255, 176, 112), (255, 222, 168))
_WOOD = ((46, 28, 22), (86, 56, 38), (122, 84, 56))


def lantern_sprite(world: str, flicker: int, flare: int, style: int = 0) -> pygame.Surface:
    key = (world if world in STONE else "sky", flicker & 1, max(0, min(1, flare)), style % LANTERN_STYLES)
    hit = _LANTERNS.get(key)
    if hit is None:
        hit = _LANTERNS[key] = _bake_chochin(*key[:3]) if key[3] else _bake_toro(*key[:3])
    return hit


def _bake_toro(world: str, flicker: int, flare: int) -> pygame.Surface:
    """A stone toro, Kasuga style: base, post, fire chamber with a moon window, wide upturned roof, onion finial."""
    st = STONE[world]
    moss = (62, 112, 64) if world == "sky" else (120, 112, 64)
    surf = pygame.Surface((LANTERN_W, LANTERN_H), pygame.SRCALPHA)
    ax, ay = LANTERN_AX, LANTERN_AY

    def row(y: int, x0: int, x1: int, top: bool = False) -> None:
        """A course of stone, lit from the left, its ends outlined."""
        for x in range(x0, x1 + 1):
            if x in (x0, x1):
                col = st[0]
            elif top:
                col = st[3] if x < 0 else st[2]
            else:
                col = st[2] if x <= (x0 + x1) // 2 - 1 else st[1]
            _px(surf, ax + x, ay + y, col)

    row(0, -3, 3)  # base, two steps
    row(-1, -3, 3, top=True)
    row(-2, -2, 2, top=True)
    for y in range(-7, -2):  # the post, a ring round its middle
        row(y, -1, 1, top=y == -5)
    _px(surf, ax - 2, ay - 5, st[0])
    _px(surf, ax + 2, ay - 5, st[0])
    row(-8, -3, 3, top=True)  # the platform
    for y in range(-12, -8):  # fire chamber: stone pillars, a paper window with a crescent moon
        _px(surf, ax - 2, ay + y, st[1])
        _px(surf, ax + 2, ay + y, st[0])
    lit = FLAME[2] if flare else FLAME[1]
    for y in (-11, -10):
        for x in (-1, 0, 1):
            _px(surf, ax + x, ay + y, lit if (x == 0 or flicker) else FLAME[0])
    _px(surf, ax + 1, ay - 11, st[1])  # the moon cut out of the window
    row(-9, -2, 2)
    row(-12, -2, 2, top=True)
    row(-13, -5, 5, top=True)  # the roof: wide, its eaves sweeping up
    row(-14, -4, 4, top=True)
    _px(surf, ax - 6, ay - 14, st[2])  # the eaves' tips
    _px(surf, ax + 6, ay - 14, st[1])
    row(-15, -2, 2, top=True)
    row(-16, -1, 1, top=True)  # the onion finial (hoju)
    _px(surf, ax, ay - 17, st[3])
    _px(surf, ax, ay - 18, st[2])
    for x, y in ((-2, -1), (2, 0), (-4, -13), (3, -14)):  # a little moss
        _px(surf, ax + x, ay + y, moss)
    return surf


def _bake_chochin(world: str, flicker: int, flare: int) -> pygame.Surface:
    """A red paper chochin, black-capped, hanging from the arm of a wooden post."""
    st = STONE[world]
    surf = pygame.Surface((LANTERN_W, LANTERN_H), pygame.SRCALPHA)
    ax, ay = LANTERN_AX, LANTERN_AY
    px0 = -3  # the post
    for x in range(px0 - 1, px0 + 3):  # a stone foot
        _px(surf, ax + x, ay, st[0] if x in (px0 - 1, px0 + 2) else st[2])
    for y in range(-18, 0):
        _px(surf, ax + px0, ay + y, _WOOD[2])
        _px(surf, ax + px0 + 1, ay + y, _WOOD[1])
    _px(surf, ax + px0, ay - 18, _WOOD[0])  # the post's top
    for x in range(px0 - 1, 6):  # the arm, a bracket under it
        _px(surf, ax + x, ay - 17, _WOOD[1] if x > px0 + 1 else _WOOD[2])
    _px(surf, ax + px0 + 2, ay - 16, _WOOD[0])
    cx = CHOCHIN_LIGHT_DX
    _px(surf, ax + cx, ay - 16, _CHOCHIN[0])  # the cord
    # body: black caps, red paper ribs, lit from within
    rows = {-15: (cx - 1, cx + 1), -14: (cx - 2, cx + 2), -13: (cx - 3, cx + 3), -12: (cx - 3, cx + 3)}
    rows.update({-11: (cx - 3, cx + 3), -10: (cx - 3, cx + 3), -9: (cx - 2, cx + 2), -8: (cx - 1, cx + 1)})
    inner = 5 if flare else 4
    for y, (x0, x1) in rows.items():
        for x in range(x0, x1 + 1):
            if y in (-15, -8):
                col = _CHOCHIN[0]  # the caps
            elif x in (x0, x1):
                col = _CHOCHIN[1]
            elif y in (-13, -11) and (x + flicker) % 2:
                col = _CHOCHIN[2]  # a rib of the frame
            else:
                d = abs(x - cx) + abs(y + 11.5) * 0.7
                col = _CHOCHIN[inner] if d < 1.2 else _CHOCHIN[3] if d < 2.6 else _CHOCHIN[2]
            _px(surf, ax + x, ay + y, col)
    _px(surf, ax + cx, ay - 12, _CHOCHIN[0])  # a brushed mark on the paper
    _px(surf, ax + cx, ay - 7, (214, 168, 72))  # the tassel
    _px(surf, ax + cx, ay - 6, (178, 120, 52))
    return surf


# ---------------------------------------------------------------------------
# Leaves
# ---------------------------------------------------------------------------

_LEAF_FRAMES = (((0, 0), (1, 0), (2, 0)), ((0, 0), (1, 0), (1, 1)), ((0, 0), (0, 1), (1, 1)), ((0, 0), (0, 1)))


class _Leaf:
    __slots__ = ("x", "y", "vx", "vy", "phase", "color", "age", "rest", "tree")

    def __init__(self, x: float, y: float, vx: float, vy: float, phase: float, color: _RGB, tree) -> None:
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.phase = phase
        self.color = color
        self.age = 0
        self.rest = -1  # frames on the ground (-1: still falling)
        self.tree = tree


# ---------------------------------------------------------------------------
# The living decor of one tilemap
# ---------------------------------------------------------------------------


class _Live:
    """What a prop is doing right now."""

    __slots__ = ("bend", "vel", "flash", "flare", "cooldown")

    def __init__(self) -> None:
        self.bend = 0.0
        self.vel = 0.0
        self.flash = 0.0
        self.flare = 0.0
        self.cooldown = 0


LIVING = ("tree", "crystal", "torch", "lantern")


def _movers(game, x0: float, y0: float, x1: float, y1: float) -> List[Tuple[float, float, float, float, float, float]]:
    """(left, top, right, bottom, vx, vy) of the figures and shots near the view."""
    from scripts.foliage import _entity_box, _iter_projectiles

    out = []
    for group in (getattr(game, "players", None) or (), getattr(game, "enemies", None) or ()):
        for e in group:
            if not getattr(e, "alive", True) or getattr(e, "lives", 1) <= 0:
                continue
            box = _entity_box(e)
            if box is not None and box[2] >= x0 and box[0] <= x1 and box[3] >= y0 and box[1] <= y1:
                vx = box[5]
                if abs(getattr(e, "dashing", 0)) > 0:
                    vx = math.copysign(max(abs(vx), FAST + 1.0), vx or getattr(e, "dashing", 1))
                out.append((box[0], box[1], box[2], box[3], vx, box[6]))
    for proj in _iter_projectiles(game):
        pos = proj.get("pos") if isinstance(proj, dict) else getattr(proj, "pos", None)
        vel = proj.get("vel") if isinstance(proj, dict) else getattr(proj, "vel", (0.0, 0.0))
        if pos is None:
            continue
        px, py = float(pos[0]), float(pos[1])
        if x0 <= px <= x1 and y0 <= py <= y1:
            vx = float(vel[0]) if vel else 0.0
            # a shot hits like a dash: fast whatever its speed
            out.append((px - 3, py - 3, px + 3, py + 3, math.copysign(FAST + 1.0, vx or 1.0), 0.0))
    return out


class LivingDecor:
    """Trees, crystals, torches, lanterns and leaves of one tilemap in one world."""

    def __init__(self, tilemap, world: str) -> None:
        self.tilemap = tilemap
        self.world = world
        self.plan = decor.plan_for(tilemap, world)
        self.frame = 0
        self.live: Dict[Tuple[int, int], _Live] = {}
        self.leaves: List[_Leaf] = []
        self._visible: List[decor.Prop] = []
        self._vis_box: Optional[Tuple[float, float, float, float]] = None

    def stale(self, tilemap, world: str) -> bool:
        return tilemap is not self.tilemap or world != self.world or self.plan.stale(tilemap, world)

    def state(self, prop: decor.Prop) -> _Live:
        key = (prop.tx, prop.ty)
        st = self.live.get(key)
        if st is None:
            st = self.live[key] = _Live()
        return st

    def light_boost(self, tx: int, ty: int) -> Tuple[float, float]:
        """(radius, strength) factors for the light of the prop on tile (tx, ty)."""
        st = self.live.get((tx, ty))
        if st is None:
            return 1.0, 1.0
        glow = max(st.flash, st.flare)
        return 1.0 + 0.25 * glow, 1.0 + 0.6 * glow

    def _wind(self, x: float) -> float:
        ph = self.frame * 0.055
        gust = 0.72 * math.sin(ph * 0.92 - x * 0.018) + 0.28 * math.sin(ph * 1.85 - x * 0.043)
        return WIND.get(self.world, 0.2) * gust

    # --- update -----------------------------------------------------------------

    def update(self, game) -> None:
        self.frame += 1
        scroll = getattr(game, "scroll", (0.0, 0.0))
        sx, sy = float(scroll[0]), float(scroll[1])
        vw = float(getattr(game, "view_w", VIEW_W))
        vh = float(getattr(game, "view_h", VIEW_H))
        x0, y0 = sx - UPDATE_MARGIN, sy - UPDATE_MARGIN
        x1, y1 = sx + vw + UPDATE_MARGIN, sy + vh + UPDATE_MARGIN
        props = [p for p in self.plan.props_in(x0, y0, x1, y1) if p.kind in LIVING]
        self._visible = props
        self._vis_box = (x0, y0, x1, y1)
        movers = _movers(game, x0, y0, x1, y1) if props else []
        for prop in props:
            st = self.state(prop)
            kind = prop.kind
            if kind == "tree":
                self._update_tree(prop, st, movers)
            elif kind == "crystal":
                self._update_crystal(prop, st, movers)
            else:
                self._update_light(prop, st, movers)
        self._update_leaves(x0, y0, x1, y1)

    @staticmethod
    def _touching(prop: decor.Prop, movers, pad: float = 0.0):
        px0, py0, px1, py1 = prop.x - pad, prop.y - pad, prop.x + prop.w + pad, prop.y + prop.h + pad
        for m in movers:
            if m[2] >= px0 and m[0] <= px1 and m[3] >= py0 and m[1] <= py1:
                yield m

    def _update_tree(self, prop: decor.Prop, st: _Live, movers) -> None:
        target = self._wind(prop.x + prop.w / 2)
        vel = st.vel
        trunk = (prop.x + prop.w * 0.25, prop.y, prop.x + prop.w * 0.75, prop.y + prop.h)
        for m in movers:
            if m[2] >= trunk[0] and m[0] <= trunk[2] and m[3] >= trunk[1] and m[1] <= trunk[3]:
                vx = m[4]
                if abs(vx) >= FAST:
                    vel += math.copysign(0.32, vx)
                    if st.cooldown == 0:
                        st.cooldown = LEAF_BURST_COOLDOWN
                        self._burst(prop, vx)
                else:
                    vel += max(-0.06, min(0.06, vx * 0.03))
        if st.cooldown:
            st.cooldown -= 1
        vel = vel + (target - st.bend) * 0.08 - vel * 0.12
        vel = max(-0.5, min(0.5, vel))
        bend = st.bend + vel
        if abs(bend) > 1.0:
            bend = math.copysign(1.0, bend)
            vel *= -0.3
        st.bend, st.vel = bend, vel
        # Now and then a leaf comes loose (by hash: the same leaves every run)
        if prop.leaves is not None:
            lx, ly, lw, lh = prop.leaves
            h = dress_hash(prop.tx * 31 + self.frame, prop.ty, 101)
            rate = LEAF_RATE * (2.5 if prop.art[1] == SAKURA else 1.0)  # petals drift down all the time
            if h < 65536 * lw * lh * rate * (1.0 + 2.0 * abs(st.vel)):
                self._drop(prop, lx + (h & 0xFF) / 255.0 * lw, ly + ((h >> 8) & 0xFF) / 255.0 * lh, 0.0, h)

    def _burst(self, prop: decor.Prop, vx: float) -> None:
        if prop.leaves is None:
            return
        lx, ly, lw, lh = prop.leaves
        for i in range(LEAF_BURST):
            h = dress_hash(prop.tx + i * 7, self.frame, 107)
            fx = (h & 0xFF) / 255.0
            fy = ((h >> 8) & 0xFF) / 255.0
            self._drop(prop, lx + fx * lw, ly + fy * lh, math.copysign(0.6 + fx * 1.2, vx), h)

    def _drop(self, prop: decor.Prop, x: float, y: float, vx: float, h: int) -> None:
        if len(self.leaves) >= MAX_LEAVES:
            resting = [lf for lf in self.leaves if lf.rest >= 0]
            self.leaves.remove(resting[0] if resting else self.leaves[0])
        cols = leaf_colors(self.world, prop.art[1])
        leaf = _Leaf(x, y, vx, 0.0, (h & 0x3FF) / 1023.0 * math.tau, cols[(h >> 4) % len(cols)], (prop.tx, prop.ty))
        self.leaves.append(leaf)

    def _update_crystal(self, prop: decor.Prop, st: _Live, movers) -> None:
        for m in self._touching(prop, movers, pad=6.0):
            if abs(m[4]) >= FAST and st.flash < 0.35:
                st.flash = 1.0
        st.flash = max(0.0, st.flash - 0.045)

    def _update_light(self, prop: decor.Prop, st: _Live, movers) -> None:
        for m in self._touching(prop, movers, pad=20.0):
            st.flare = min(1.0, st.flare + min(0.25, abs(m[4]) * 0.06 + 0.02))
        st.flare = max(0.0, st.flare - 0.025)

    def _solid_at(self, x: float, y: float) -> bool:
        from scripts.tilemap import PHYSICS_TILES

        tm = self.tilemap
        ts = tm.tile_size
        key = (math.floor(x / ts), math.floor(y / ts))
        grid = getattr(tm, "_tile_grid", None)
        tile = grid.get(key) if grid is not None else tm.tilemap.get(f"{key[0]};{key[1]}")
        return tile is not None and tile["type"] in PHYSICS_TILES

    def _update_leaves(self, x0: float, y0: float, x1: float, y1: float) -> None:
        keep = []
        for lf in self.leaves:
            lf.age += 1
            if lf.rest >= 0:
                lf.rest += 1
                if lf.rest < LEAF_REST + LEAF_FADE:
                    keep.append(lf)
                continue
            wind = self._wind(lf.x)
            flutter = math.sin(lf.age * 0.09 + lf.phase)
            lf.vx += (wind * 1.4 + flutter * 0.35 - lf.vx) * 0.06
            lf.vy += (0.34 + 0.16 * math.cos(lf.age * 0.13 + lf.phase) - lf.vy) * 0.08
            lf.x += lf.vx
            lf.y += lf.vy
            if self._solid_at(lf.x, lf.y + 1):
                ts = self.tilemap.tile_size
                lf.y = math.floor((lf.y + 1) / ts) * ts - 1  # it settles on the ground
                lf.rest = 0
            if lf.age > 1800 or not (x0 - 200 <= lf.x <= x1 + 200 and lf.y <= y1 + 400):
                continue
            keep.append(lf)
        self.leaves = keep

    # --- drawing ----------------------------------------------------------------

    def _each(self, kinds: Sequence[str], offset, surf) -> Iterable[decor.Prop]:
        ox, oy = offset
        sw, sh = surf.get_size()
        x1, y1 = ox + sw, oy + sh
        vb = self._vis_box
        if vb is not None and vb[0] <= ox and vb[1] <= oy and vb[2] >= x1 and vb[3] >= y1:
            for prop in self._visible:
                if prop.kind in kinds and prop.x < x1 and prop.x + prop.w > ox and prop.y < y1 and prop.y + prop.h > oy:
                    yield prop
            return
        for prop in self.plan.props_in(ox, oy, x1, y1):
            if prop.kind in kinds:
                yield prop

    def render_back(self, surf: pygame.Surface, offset: Tuple[int, int]) -> None:
        """The trees, behind the ground."""
        ox, oy = int(offset[0]), int(offset[1])
        draw = []
        for prop in self._each(("tree",), (ox, oy), surf):
            st = self.live.get((prop.tx, prop.ty))
            step = round((st.bend if st else 0.0) * BEND_HALF_STEPS)
            _tree, variant, flip = prop.art
            img = tree_sprite(self.world, variant, step, flip)
            draw.append((img, (prop.tx * 16 + 8 - TREE_AX - ox, (prop.ty * 16 + 1) - TREE_AY - 1 - oy)))
        if draw:
            surf.fblits(draw)

    def render_front(self, surf: pygame.Surface, offset: Tuple[int, int]) -> None:
        """Crystals, torches and lanterns, on the ground in front of it."""
        from scripts.lighting import fixture_sprites

        ox, oy = int(offset[0]), int(offset[1])
        draw = []
        for prop in self._each(("crystal", "torch", "lantern"), (ox, oy), surf):
            st = self.live.get((prop.tx, prop.ty))
            gx, gy = prop.tx * 16 + 8, prop.ty * 16 + 1  # the middle of the ground under it
            if prop.kind == "crystal":
                flash = st.flash if st else 0.0
                step = 2 if flash > 0.7 else (1 if flash > 0.25 else 0)
                _c, kind, variant = prop.art
                img = crystal_sprite(self.world, kind, variant, step)
                draw.append((img, (gx - CRYSTAL_AX - ox, gy - CRYSTAL_AY - 1 - oy)))
            elif prop.kind == "lantern":
                flare = st.flare if st else 0.0
                flicker = (self.frame // 7 + prop.tx) & 1
                img = lantern_sprite(self.world, flicker, 1 if flare > 0.3 else 0, prop.art[1])
                draw.append((img, (gx - LANTERN_AX - ox, gy - LANTERN_AY - 1 - oy)))
            else:
                frames = fixture_sprites()["torch"]
                flare = st.flare if st else 0.0
                speed = 3 if flare > 0.3 else 6
                img = frames[(self.frame // speed + prop.tx) % len(frames)]
                draw.append((img, (prop.x - ox, prop.y - oy)))
        if draw:
            surf.fblits(draw)

    def render_leaves(self, surf: pygame.Surface, offset: Tuple[int, int]) -> None:
        ox, oy = int(offset[0]), int(offset[1])
        sw, sh = surf.get_size()
        for lf in self.leaves:
            x, y = round(lf.x) - ox, round(lf.y) - oy
            if not (-4 <= x < sw + 4 and -4 <= y < sh + 4):
                continue
            col = lf.color
            if lf.rest > LEAF_REST:
                a = 1.0 - (lf.rest - LEAF_REST) / LEAF_FADE
                if (x + y + lf.rest // 6) & 3 >= round(a * 4):
                    continue  # fading out: dithered away
            cells: Sequence[Tuple[int, int]]
            if lf.rest >= 0:
                cells = _LEAF_FRAMES[0][:2]
            else:
                cells = _LEAF_FRAMES[int(lf.age * 0.12 + lf.phase * 2) % len(_LEAF_FRAMES)]
            dark = (col[0] * 3 // 4, col[1] * 3 // 4, col[2] * 3 // 4)
            for i, (cx, cy) in enumerate(cells):
                _px(surf, x + cx, y + cy, col if i else dark)


def preload_tasks(world: str) -> List[Tuple[str, Callable[[], object]]]:
    """(name, task) pairs that bake `world`'s living decor ahead: wind-sway tree
    steps (-1, 0, 1) and crystals, so the menu warms gameplay without long stalls
    (extreme dash-shake steps ±2..±4 bake lazily in ~1.3 ms each)."""
    tasks: List[Tuple[str, Callable[[], object]]] = []
    if world in decor.TREE_WORLDS:
        n_variants = TREE_VARIANTS if world == "sky" else SAKURA
        wind_steps = (-1, 0, 1)
        for variant in range(n_variants):
            # Bake unflipped steps first so each flip reuses an already-cached surface
            for step in wind_steps:
                tasks.append(
                    (
                        f"living:tree:{world}:{variant}:{step}",
                        partial(tree_sprite, world, variant, step, False),
                    )
                )
            tasks.append(
                (
                    f"living:tree_flip:{world}:{variant}",
                    partial(
                        lambda w, v: [tree_sprite(w, v, st, True) for st in wind_steps],
                        world,
                        variant,
                    ),
                )
            )
    rock = {"cave": ("cave",), "sea": ("deep",), "mars": ("mars",)}.get(world, ())
    for w in rock:
        kinds = (CRYSTAL_OF_WORLD[w],) if w in CRYSTAL_OF_WORLD else ("cyan", "amethyst")
        tasks.append(
            (
                f"living:crystal:{w}",
                partial(
                    lambda w, kinds: [
                        crystal_sprite(w, k, v, fl)
                        for k in kinds
                        for v in range(CRYSTAL_VARIANTS)
                        for fl in range(FLASH_STEPS)
                    ],
                    w,
                    kinds,
                ),
            )
        )
    return tasks


def living_for(tilemap, world: str, current: Optional[LivingDecor]) -> LivingDecor:
    if current is None or current.stale(tilemap, world):
        return LivingDecor(tilemap, world)
    return current
