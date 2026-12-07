"""Pixel-art plants of the reactive foliage: hanging vines, wall ivy and bushes.

scripts/foliage.py places them (by tile hash, like its grass) and keeps them
moving; here each is baked once per bend step (-BEND_HALF_STEPS..+BEND_HALF_STEPS)
onto a small SRCALPHA surface, in the palette of its world:

- **vine**: a liana hanging from the underside of a ledge or ceiling, one or two
  strands with alternating leaves and a curl, flower or glowing bud at its tip;
  anchored at its top.
- **ivy**: a creeper growing out of a corner down a wall face, leaf clovers
  along a stem hugging the wall; anchored at the top of the wall face.
- **bush**: a plant standing on the ground, mostly in the corner where a wall
  rises: a leafy shrub (some in flower), a fern, a mossy mound with glowing
  fungi, a dry twig shrub or Mars' bulb stalks, small, medium or large;
  anchored at its foot.

Sprites are (surface, anchor_x, anchor_y), like the grass of scripts/foliage.py.
"""

from __future__ import annotations

import math
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple

import pygame

_RGB = Tuple[int, int, int]
Sprite = Tuple[pygame.Surface, int, int]

BEND_HALF_STEPS = 4


def _hash(x: int, y: int, salt: int) -> int:
    """The tile hash of scripts/foliage.py: pure, never the simulation's RNG."""
    h = ((x * 83492791) ^ (y * 2654435761) ^ (salt * 97531)) & 0xFFFFFFFF
    h = (h * 2246822519) & 0xFFFFFFFF
    return (h >> 11) & 0xFFFF


class _Palette(NamedTuple):
    leaf: Tuple[_RGB, ...]  # deep shade .. highlight (5)
    stem: _RGB
    accent: Tuple[_RGB, ...]  # flowers, buds, glowing caps (3)


PALETTES: Dict[str, _Palette] = {
    "sky": _Palette(
        ((18, 46, 44), (30, 80, 52), (52, 122, 62), (92, 168, 78), (140, 204, 104)),
        (44, 70, 40),
        ((244, 238, 220), (250, 206, 96), (226, 96, 126)),
    ),
    "cave": _Palette(
        ((14, 36, 40), (24, 64, 56), (40, 100, 74), (72, 144, 98), (116, 186, 130)),
        (32, 58, 48),
        ((140, 240, 220), (214, 255, 244), (176, 150, 255)),
    ),
    "desert": _Palette(
        ((50, 42, 26), (80, 72, 38), (118, 108, 54), (160, 150, 78), (204, 192, 116)),
        (96, 72, 44),
        ((236, 132, 104), (250, 210, 120), (250, 240, 200)),
    ),
    "mars": _Palette(
        ((40, 16, 42), (74, 30, 66), (116, 52, 92), (166, 86, 118), (214, 136, 148)),
        (68, 36, 56),
        ((255, 190, 110), (255, 232, 170), (130, 230, 255)),
    ),
}
PALETTES["lagoon"] = _Palette(
    ((16, 50, 42), (26, 90, 60), (46, 138, 72), (90, 186, 86), (150, 222, 110)),
    (120, 88, 54),
    ((255, 132, 110), (255, 214, 96), (250, 244, 226)),
)
_WORLD_PALETTE = {"deep": "cave"}


def _plant_world(world: str) -> str:
    """The world whose plants grow in `world`: the lagoon's dry land grows the sky's, the deep the cave's."""
    world = _WORLD_PALETTE.get(world, world)
    return world if world in PALETTES else "sky"


def palette(world: str) -> _Palette:
    return PALETTES[_plant_world(world)]


def _put(surf: pygame.Surface, x: int, y: int, col) -> None:
    if 0 <= x < surf.get_width() and 0 <= y < surf.get_height():
        surf.set_at((x, y), col)


_BAYER = ((0.0, 0.5), (0.75, 0.25))

# ---------------------------------------------------------------------------
# Vines
# ---------------------------------------------------------------------------

# (length px, strands, tip: 0 curl, 1 flower, 2 glowing bud)
VINE_SPECS: Tuple[Tuple[int, int, int], ...] = (
    (9, 1, 0),
    (12, 1, 2),
    (15, 2, 0),
    (18, 1, 1),
    (22, 2, 2),
    (26, 2, 1),
    (31, 1, 0),
    (36, 2, 2),
)


def vine_variants(max_len: int) -> List[int]:
    """The vines that fit a drop of `max_len` pixels below their ceiling."""
    return [i for i, spec in enumerate(VINE_SPECS) if spec[0] <= max_len]


def bake_vine(world: str, variant: int, bend_step: int) -> Sprite:
    length, strands, tip = VINE_SPECS[variant % len(VINE_SPECS)]
    pal = palette(world)
    leaf = pal.leaf
    bend = bend_step / BEND_HALF_STEPS
    w, h = 32, length + 6
    ax, ay = w // 2, 2
    surf = pygame.Surface((w, h), pygame.SRCALPHA)
    lines = [(3 if variant & 1 else -3, 0.62)] if strands == 2 else []
    lines.append((0, 1.0))
    for dx0, frac in lines:
        n = max(4, round(length * frac))
        seed = variant * 1.7 + dx0
        x = y = 0
        for i in range(n):
            t = i / (n - 1)
            dx = dx0 * min(1.0, t * 3.0) + bend * n * 0.5 * t**1.5 + math.sin(t * 3.2 + seed) * 1.2 * t
            x, y = ax + round(dx), ay - 1 + i
            col = leaf[0] if i < 2 else (pal.stem if t < 0.45 else leaf[1])
            _put(surf, x, y, col)
            if i >= 2 and (i + variant) % 2 == 0:
                side = 1 if ((i // 2) + variant) % 2 == 0 else -1
                _put(surf, x + side, y, leaf[2])
                _put(surf, x + side, y + 1, leaf[1])
                _put(surf, x + 2 * side, y + 1, leaf[3] if t > 0.3 else leaf[2])
                if frac == 1.0 and t > 0.5:
                    _put(surf, x + 2 * side, y, leaf[4] if (i // 3) & 1 else leaf[3])
        if frac < 1.0 or tip == 0:
            _put(surf, x + 1, y + 1, leaf[2])
            _put(surf, x + 1, y, leaf[3])
        elif tip == 1:  # a small flower
            for px, py in ((x - 1, y + 2), (x + 1, y + 2), (x, y + 1), (x, y + 3)):
                _put(surf, px, py, pal.accent[0])
            _put(surf, x, y + 2, pal.accent[1])
        else:  # a glowing bud
            _put(surf, x, y + 1, pal.accent[0])
            _put(surf, x, y + 2, pal.accent[1])
    return (surf, ax, ay)


# ---------------------------------------------------------------------------
# Ivy
# ---------------------------------------------------------------------------

# (length px, dense)
IVY_SPECS: Tuple[Tuple[int, bool], ...] = ((10, False), (14, True), (19, False), (24, True), (30, True), (38, False))


def ivy_variants(max_len: int) -> List[int]:
    return [i for i, spec in enumerate(IVY_SPECS) if spec[0] <= max_len]


def bake_ivy(world: str, variant: int, bend_step: int) -> Sprite:
    """Ivy `variant >> 1` on a wall to its left (`variant & 1`) or right."""
    length, dense = IVY_SPECS[(variant >> 1) % len(IVY_SPECS)]
    wall_right = bool(variant & 1)
    pal = palette(world)
    leaf = pal.leaf
    bend = bend_step / BEND_HALF_STEPS
    w, h = 11, length + 5
    ay = 2
    surf = pygame.Surface((w, h), pygame.SRCALPHA)
    seed = variant >> 1
    for x in range(0, 5):  # where it spills out of the corner
        _put(surf, x, ay - 1, leaf[1] if x & 1 else leaf[2])
        if x < 3:
            _put(surf, x, ay, leaf[3] if x == 1 else leaf[2])
    for i in range(length):
        t = i / max(1, length - 1)
        d = 1 + round(1.1 * math.sin(i * 0.45 + seed)) + round(bend * 2.6 * t * t)
        x, y = max(0, min(w - 3, d)), ay + i
        _put(surf, x, y, pal.stem if i & 3 else leaf[0])
        if (i + seed) % 2 == 0:
            light = leaf[3] if (i // 2 + seed) % 3 else leaf[4]
            _put(surf, x + 1, y, leaf[2])
            _put(surf, x + 2, y, light)
            _put(surf, x + 1, y - 1, leaf[1])
            _put(surf, x + 2, y + 1, leaf[2])
            if dense and x >= 1:
                _put(surf, x - 1, y, leaf[1])
            if i > 3 and _hash(i, seed, 3) & 0xF == 0:
                _put(surf, x + 3, y, pal.accent[0])
    _put(surf, max(0, min(w - 1, 1 + round(bend * 2.6))), ay + length, leaf[3])
    if wall_right:
        return (pygame.transform.flip(surf, True, False), w - 1, ay)
    return (surf, 0, ay)


# ---------------------------------------------------------------------------
# Bushes
# ---------------------------------------------------------------------------

# The bushes of each world, by species
BUSHES: Dict[str, Tuple[str, ...]] = {
    "sky": ("leafy", "fern", "flower"),
    "lagoon": ("palm", "fern", "flower"),
    "cave": ("fern", "moss", "leafy"),
    "desert": ("dry", "leafy", "dry"),
    "mars": ("bulb", "fern", "bulb"),
}
BUSH_SIZES = 3


def bush_species(world: str) -> Tuple[str, ...]:
    return BUSHES[_plant_world(world)]


def bush_variant(world: str, pick: int, size: int) -> int:
    return (pick % len(bush_species(world))) + len(bush_species(world)) * max(0, min(BUSH_SIZES - 1, size))


def bush_reach(world: str, variant: int) -> int:
    """Half its width: how near a passer-by brushes it."""
    return 4 + 3 * (variant // len(bush_species(world)))


def _mass(
    surf: pygame.Surface,
    leaf: Tuple[_RGB, ...],
    blobs: List[Tuple[float, float, float]],
    ax: int,
    ay: int,
    shift: Callable[[float], float],
    seed: int,
    flowers: Optional[Tuple[_RGB, ...]] = None,
) -> None:
    """A mass of leaf clumps (anchor-relative blobs), lit from the upper left, creased and ragged."""
    w, h = surf.get_size()
    top = min(by - r for _bx, by, r in blobs)
    base = max(by + r for _bx, by, r in blobs)
    span = max(1.0, base - top)
    min_y_lim = max(0, math.ceil(ay + top - 1))
    max_y_lim = min(h - 1, math.floor(ay + base + 1))
    if min_y_lim > max_y_lim:
        return

    n_px = w * h
    best_d = [-1.0] * n_px
    second_d = [-1.0] * n_px
    best_nx = [0.0] * n_px
    best_ny = [0.0] * n_px
    hit_indices: List[int] = []
    shifts = [shift(float(ay - y)) for y in range(h)]
    sqrt = math.sqrt

    for bx, by, r in blobs:
        r2 = r * r
        inv_r = 1.0 / r
        y0 = max(min_y_lim, math.ceil(ay + by - r))
        y1 = min(max_y_lim, math.floor(ay + by + r))
        for y in range(y0, y1 + 1):
            dy = (y - ay) - by
            rem = r2 - dy * dy
            if rem < 0.0:
                continue
            dx_max = sqrt(rem)
            cx_f = ax + shifts[y] + bx
            x0 = max(0, math.ceil(cx_f - dx_max))
            x1 = min(w - 1, math.floor(cx_f + dx_max))
            row = y * w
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

    if not hit_indices:
        return

    set_at = surf.set_at
    c0, c1 = leaf[0], leaf[1]
    bayer = _BAYER
    for idx in hit_indices:
        y = idx // w
        x = idx - y * w
        ry = y - ay
        lum = 0.62 - 0.5 * (best_nx[idx] * 0.55 + best_ny[idx] * 0.8)
        t_bot = (ry - top) / span - 0.45
        if t_bot > 0.0:
            lum -= 0.4 * t_bot
        sd = second_d[idx]
        if sd >= 0.0:
            diff = best_d[idx] - sd
            if diff < 0.16:
                lum -= 0.35 * (1.0 - diff / 0.16)
        cell = _hash((x + ((y >> 1) & 1)) >> 1, y >> 1, seed)
        lum += ((cell & 0xFF) / 255.0 - 0.5) * 0.4

        edge = (
            x == 0
            or x == w - 1
            or y == 0
            or y == h - 1
            or best_d[idx + 1] < 0.0
            or best_d[idx - 1] < 0.0
            or best_d[idx + w] < 0.0
            or best_d[idx - w] < 0.0
        )
        if edge:
            if _hash(x, y, seed + 1) & 7 == 0 and y < ay:
                continue
            col = c0 if (lum < 0.85 or (x + y) & 1) else c1
        else:
            ci = round(lum * 4.0 + bayer[y & 1][x & 1] * 0.5 - 0.25)
            if ci < 0:
                ci = 0
            elif ci > 4:
                ci = 4
            col = leaf[ci]
            if flowers and ci >= 3 and _hash(x, y, seed + 2) % 7 == 0:
                col = flowers[_hash(x, y, seed + 3) % 2]
        set_at((x, y), col)


def bake_bush(world: str, variant: int, bend_step: int) -> Sprite:
    species_list = bush_species(world)
    species = species_list[variant % len(species_list)]
    size = (variant // len(species_list)) % BUSH_SIZES
    pal = palette(world)
    leaf = pal.leaf
    bend = bend_step / BEND_HALF_STEPS
    r = (3.5, 5.0, 6.5)[size]
    w = int(r * 5) + 10
    h = int(r * 3.2) + 8
    ax, ay = w // 2, h - 1
    surf = pygame.Surface((w, h), pygame.SRCALPHA)
    sway = bend * (0.9 + 0.5 * size)

    def shift(up: float) -> float:
        return sway * max(0.0, up / (r * 2.4)) ** 1.3

    seed = 211 + variant
    if species in ("leafy", "flower"):
        blobs = [
            (0.0, -r, r),
            (-r * 0.9, -r * 0.65, r * 0.72),
            (r * 0.9, -r * 0.6, r * 0.75),
            (r * 0.25, -r * 1.55, r * 0.6),
        ]
        if size:
            blobs.append((-r * 0.35, -r * 1.45, r * 0.55))
        for k in range(2):  # stems at the foot
            _put(surf, ax - 1 + 2 * k, ay, pal.stem)
        _mass(surf, leaf, blobs, ax, ay, shift, seed, pal.accent[:2] if species == "flower" else None)
    elif species == "fern":
        fronds = 5 + size * 2
        for f in range(fronds):
            a = (f / (fronds - 1) - 0.5) * 2.5  # -1.25 .. 1.25 rad from upright
            n = round(r * 2.6 * (1.0 - 0.28 * abs(a)))
            x, y = float(ax), float(ay)
            for i in range(n):
                t = i / max(1, n - 1)
                ang = a * (1.0 + 0.9 * t)  # it droops as it grows
                x += math.sin(ang)
                y -= math.cos(ang)
                px, py = round(x + shift(ay - y)), round(y)
                _put(surf, px, py, leaf[1] if t < 0.5 else leaf[2])
                if 0 < i < n - 1 and i % 2 == 0:
                    lx = round(math.cos(ang))
                    ly = round(math.sin(ang))
                    _put(surf, px + lx, py + ly, leaf[3] if t > 0.4 else leaf[2])
                    _put(surf, px - lx, py - ly, leaf[2] if t > 0.4 else leaf[1])
            _put(surf, round(x + shift(ay - y)), round(y), leaf[4] if f % 2 else leaf[3])
    elif species == "moss":
        blobs = [(0.0, -r * 0.35, r * 0.9), (-r * 0.9, -r * 0.2, r * 0.6), (r * 0.9, -r * 0.25, r * 0.65)]
        _mass(surf, leaf, blobs, ax, ay, lambda up: 0.0, seed)
        for k in range(1 + size):  # glowing fungi on it
            mx = ax + round((k - size / 2.0) * r * 0.9) + (_hash(variant, k, 5) % 3 - 1)
            top = ay - round(r * 0.9) - 2 - (k % 2) * 2
            for yy in range(top + 1, ay - round(r * 0.3)):
                _put(surf, mx + round(shift(ay - yy)), yy, (196, 206, 188))
            cx = mx + round(shift(ay - top))
            for dx in (-1, 0, 1):
                _put(surf, cx + dx, top, pal.accent[0])
            _put(surf, cx, top - 1, pal.accent[1])
    elif species == "dry":
        twigs = 4 + size * 2
        for f in range(twigs):
            a = (f / (twigs - 1) - 0.5) * 2.0
            n = round(r * 1.9 * (1.0 - 0.2 * abs(a)))
            x, y = float(ax), float(ay)
            for i in range(n):
                t = i / max(1, n - 1)
                x += math.sin(a * (1.0 + 0.3 * t))
                y -= math.cos(a * (1.0 + 0.3 * t))
                px, py = round(x + shift(ay - y)), round(y)
                _put(surf, px, py, pal.stem if t < 0.6 else leaf[2])
                if i == n // 2 and _hash(f, variant, 7) & 1:
                    _put(surf, px + (1 if a >= 0 else -1), py - 1, leaf[3])
            if _hash(f, variant, 9) % 3 == 0:
                _put(surf, round(x + shift(ay - y)), round(y) - 1, pal.accent[0])
    elif species == "palm":  # a young palm: a bent trunk, drooping fronds
        n = round(r * 2.2)
        x, y = float(ax), float(ay)
        lean = 0.35 if variant & 1 else -0.35
        for i in range(n):
            t = i / max(1, n - 1)
            x += lean * t
            y -= 1.0
            px = round(x + shift(ay - y))
            _put(surf, px, round(y), pal.stem if i % 3 else leaf[0])
            if size and t < 0.8:
                _put(surf, px + 1, round(y), (150, 114, 72))
        tx, ty = x + shift(ay - y), y
        for f in range(5 + size):
            a = (f / (4 + size) - 0.5) * 3.6  # fronds all round, drooping
            fx, fy = tx, ty
            m = round(r * 1.5)
            for i in range(m):
                t = i / max(1, m - 1)
                fx += math.sin(a) * 1.1
                fy += -math.cos(a) * 0.6 + t * 1.1
                px, py = round(fx), round(fy)
                _put(surf, px, py, leaf[2] if t < 0.5 else leaf[3])
                if i % 2 and t > 0.2:
                    _put(surf, px, py + 1, leaf[1])
        _put(surf, round(tx), round(ty) + 1, (120, 76, 40))  # coconuts
        _put(surf, round(tx) + 1, round(ty) + 1, (96, 60, 34))
    else:  # bulb: Mars' stalks with glowing bulbs
        stalks = 3 + size
        for f in range(stalks):
            a = (f / max(1, stalks - 1) - 0.5) * 1.6
            n = round(r * (1.6 + 0.5 * ((f * 7 + variant) % 3) / 2.0))
            x, y = float(ax), float(ay)
            for i in range(n):
                t = i / max(1, n - 1)
                x += math.sin(a * (0.6 + t))
                y -= math.cos(a * (0.6 + t))
                _put(surf, round(x + shift(ay - y)), round(y), leaf[1] if t < 0.5 else leaf[2])
            bx, by = round(x + shift(ay - y)), round(y) - 1
            for dx, dy in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)):
                _put(surf, bx + dx, by + dy, pal.accent[0])
            _put(surf, bx, by - 1, pal.accent[1])
            _put(surf, bx - 1, by - 1, leaf[4])
    return (surf, ax, ay)


# ---------------------------------------------------------------------------
# Sea plants: coral fans, anemones, tube sponges, sea lettuce
# ---------------------------------------------------------------------------

SEA_SPECIES = ("fan", "anemone", "tubes", "lettuce")
SEA_SIZES = 3
# Per world, per species: dark .. light, then a glowing tip
SEA_COLORS: Dict[str, Dict[str, Tuple[_RGB, ...]]] = {
    "lagoon": {
        "fan": ((118, 38, 60), (190, 70, 90), (236, 118, 118), (255, 176, 150), (255, 226, 196)),
        "anemone": ((86, 38, 104), (146, 68, 164), (206, 118, 214), (246, 190, 246), (255, 236, 255)),
        "tubes": ((112, 78, 30), (180, 132, 48), (230, 190, 86), (252, 230, 150), (255, 248, 210)),
        "lettuce": ((22, 86, 64), (40, 136, 84), (76, 184, 104), (140, 226, 140), (210, 252, 190)),
    },
    "deep": {
        "fan": ((26, 34, 88), (50, 66, 150), (88, 112, 206), (156, 188, 250), (214, 236, 255)),
        "anemone": ((20, 78, 86), (34, 134, 138), (76, 206, 196), (170, 255, 236), (226, 255, 250)),
        "tubes": ((62, 26, 92), (108, 50, 150), (164, 94, 214), (222, 172, 255), (246, 228, 255)),
        "lettuce": ((14, 60, 70), (26, 100, 100), (50, 150, 136), (110, 210, 186), (190, 255, 236)),
    },
}


def sea_variant(pick: int, size: int) -> int:
    return pick % len(SEA_SPECIES) + len(SEA_SPECIES) * max(0, min(SEA_SIZES - 1, size))


def bake_sea(world: str, variant: int, bend_step: int) -> Sprite:
    species = SEA_SPECIES[variant % len(SEA_SPECIES)]
    size = (variant // len(SEA_SPECIES)) % SEA_SIZES
    col = SEA_COLORS["deep" if world == "deep" else "lagoon"][species]
    bend = bend_step / BEND_HALF_STEPS
    r = (3.0, 4.5, 6.0)[size]
    w, h = int(r * 5) + 10, int(r * 3.4) + 8
    ax, ay = w // 2, h - 1
    surf = pygame.Surface((w, h), pygame.SRCALPHA)

    def shift(up: float) -> float:
        return bend * (1.0 + 0.6 * size) * max(0.0, up / (r * 3.0)) ** 1.4

    if species == "fan":  # a branching coral fan, polyps at its tips

        def branch(x: float, y: float, a: float, n: float, depth: int) -> None:
            for i in range(max(1, round(n))):
                x += math.sin(a)
                y -= math.cos(a)
                _put(surf, round(x + shift(ay - y)), round(y), col[min(3, 3 - depth)])
            if depth > 0:
                spread = 0.5 + 0.08 * depth
                branch(x, y, a - spread, n * 0.72, depth - 1)
                branch(x, y, a + spread, n * 0.72, depth - 1)
                if depth > 1:
                    branch(x, y, a + 0.1, n * 0.6, depth - 2)
            else:
                _put(surf, round(x + shift(ay - y)), round(y) - 1, col[4])

        branch(float(ax), float(ay), 0.0, r * 0.8, 3)
        _put(surf, ax, ay, col[0])
        _put(surf, ax + 1, ay, col[0])
    elif species == "anemone":  # a fleshy column, waving tentacles with glowing tips
        cw = 2 + size
        colh = 2 + size
        for yy in range(colh):
            for xx in range(-cw // 2, cw - cw // 2):
                _put(surf, ax + xx, ay - yy, col[1] if xx < 0 else col[0])
        top = ay - colh
        n = 5 + 2 * size
        for k in range(n):
            a = (k / (n - 1) - 0.5) * 2.2
            length = round(r * (0.9 + 0.3 * (1 - abs(a) / 1.1)))
            x, y = float(ax + (k - n / 2) * 0.6), float(top)
            for i in range(length):
                t = i / max(1, length - 1)
                x += math.sin(a + bend * 0.9 * t + 0.35 * math.sin(k * 1.7 + t * 3.0))
                y -= math.cos(a) * 0.9
                _put(surf, round(x), round(y), col[2] if t < 0.7 else col[3])
            _put(surf, round(x), round(y) - 1, col[4])
    elif species == "tubes":  # a cluster of tube sponges, open at the top
        tubes = 2 + size
        for k in range(tubes):
            tw = 2 + (k + variant) % 2
            th = round(r * (1.2 + 0.7 * (((k * 5 + variant) % 4) / 3.0)))
            bx = ax + round((k - (tubes - 1) / 2.0) * (tw + 1))
            for i in range(th):
                off = round(shift(i) * 0.5)
                for xx in range(tw):
                    c = col[2] if xx == 0 else (col[0] if xx == tw - 1 else col[1])
                    _put(surf, bx + xx + off, ay - i, c)
            off = round(shift(th) * 0.5)
            for xx in range(tw):
                _put(surf, bx + xx + off, ay - th, col[3] if xx in (0, tw - 1) else col[0])
            _put(surf, bx + off, ay - th - 1, col[4])
    else:  # lettuce: ruffled ribbon leaves
        leaves = 3 + size
        for k in range(leaves):
            a = (k / max(1, leaves - 1) - 0.5) * 1.8
            n = round(r * (1.3 + 0.4 * ((k + variant) % 3) / 2.0))
            x, y = float(ax), float(ay)
            for i in range(n):
                t = i / max(1, n - 1)
                x += math.sin(a + 0.6 * math.sin(t * 5.0 + k)) * 0.9
                y -= 0.95
                px, py = round(x + shift(ay - y)), round(y)
                _put(surf, px, py, col[1] if t < 0.4 else col[2])
                _put(surf, px + (1 if a >= 0 else -1), py, col[3] if (i + k) % 3 else col[2])
            _put(surf, round(x + shift(ay - y)), round(y) - 1, col[4] if k % 2 else col[3])
    return (surf, ax, ay)


__all__ = [
    "BUSHES",
    "IVY_SPECS",
    "VINE_SPECS",
    "bake_bush",
    "bake_sea",
    "sea_variant",
    "bake_ivy",
    "bake_vine",
    "bush_reach",
    "bush_species",
    "bush_variant",
    "ivy_variants",
    "palette",
    "vine_variants",
]
