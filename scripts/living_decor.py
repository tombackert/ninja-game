"""Living decor: the trees, crystals and lights of the decor plan, alive.

The decor plan (scripts/decor.py) says where trees, crystal groups, torches
and lanterns stand. This module draws them and keeps them moving, in the
manner of the reactive foliage (scripts/foliage.py):

- **Drawn sprites** in the palette of the world (tools/gen_plants.py,
  scripts/plants.py): every tree in BEND_STEPS sway states, crystal groups
  resting and in two flashing states, lanterns in two flicker states.
- **Trees** sway in the wind and swing on a spring-damper when someone runs
  through them; a dash shakes the crown and knocks a burst of leaves loose.
- **Leaves** come loose from the crowns now and then, flutter down with the
  wind, settle on the ground and fade after a while.
- **Crystals** pulse in the lighting (scripts/lighting.py) and flash when
  someone dashes past or a shot hits them.
- **Torches and lanterns** flicker and flare up as a figure passes.
- **Butterflies and parrots** in the jungle take off from it (scripts/wildlife.py).
- **Fish** in the water scatter and gather again (scripts/shoal.py).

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

from scripts import decor, plants, shoal, wildlife
from scripts.dressing import dress_hash

VIEW_W, VIEW_H = 640, 360
UPDATE_MARGIN = 96

BEND_HALF_STEPS = 4
BEND_STEPS = BEND_HALF_STEPS * 2 + 1

# Wind per world (as the foliage's: scripts/foliage.py)
WIND = {"sky": 0.24, "desert": 0.34, "mars": 0.26, "lagoon": 0.22, "deep": 0.14, "cave": 0.10, "jungle": 0.20}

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
    "jungle": ((10, 42, 48), (24, 100, 72), (50, 146, 80), (116, 192, 88), (198, 234, 120)),
}
# The Japanese cherry tree in full bloom: its petals
SAKURA_CROWN: Tuple[_RGB, ...] = ((86, 36, 66), (150, 70, 108), (210, 120, 156), (240, 172, 198), (255, 224, 236))
BLOSSOM = ((226, 128, 164), (250, 196, 214))
LAPACHO = ((164, 92, 200), (220, 140, 228), (220, 140, 228), (248, 188, 240))  # the petals of the jungle's

# What glows in each world: the crystal palette and its light color
CRYSTAL_OF_WORLD = {"mars": "cyan", "deep": "teal"}  # the caves mix cyan and amethyst
CRYSTAL_LIGHTS = {"cyan": (72, 232, 255), "amethyst": (186, 124, 255), "teal": (76, 228, 220)}


def _px(surf: pygame.Surface, x: int, y: int, col) -> None:
    if 0 <= x < surf.get_width() and 0 <= y < surf.get_height():
        surf.set_at((x, y), col)


# ---------------------------------------------------------------------------
# Trees
# ---------------------------------------------------------------------------

TREE_W, TREE_H, TREE_AX, TREE_AY = plants.CELLS["tree"]  # (the anchor: where the trunk meets the ground)
TREE_VARIANTS = 4
SAKURA = 3  # the cherry tree: the sky's only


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
    count = len(plants.GIANTS) if world == "jungle" else TREE_VARIANTS
    key = (world if world in CROWNS else "sky", variant % count, step, flip)
    hit = _TREES.get(key)
    if hit is None:
        if flip:
            hit = plants.mirrored(tree_sprite(world, variant, -step, False))
        elif world == "jungle":
            reach, tall = step / BEND_HALF_STEPS * 4.0, float(plants.GIANTS[key[1]].tall)
            img = plants.art("tree-jungle", "giant", key[1])
            hit = plants.swayed(img, plants.CELLS["giant"].ay, lambda up: reach * (up / tall) ** 1.6)
        else:
            reach, tall = step / BEND_HALF_STEPS * 3.4, float(-tree_shape(key[1]).crown_top)
            img = plants.art(f"tree-{key[0]}", "tree", key[1])
            hit = plants.swayed(img, TREE_AY, lambda up: reach * (up / tall) ** 1.6)
        _TREES[key] = hit
    return hit


def _sheds(world: str, variant: int) -> bool:
    """It is in blossom: petals drift down all the time."""
    return plants.GIANTS[variant].name == "lapacho" if world == "jungle" else variant == SAKURA


def leaf_colors(world: str, variant: int) -> Tuple[_RGB, ...]:
    if world == "jungle":
        dark, lit = CROWNS[world][2:4]
        return LAPACHO if _sheds(world, variant) else (dark, lit, lit, CROWNS[world][4])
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

CRYSTAL_W, CRYSTAL_H, CRYSTAL_AX, CRYSTAL_AY = plants.CELLS["crystal"]
CRYSTAL_VARIANTS = 3
FLASH_STEPS = 3  # resting, bright, white-hot


def crystal_kind(world: str, tx: int, ty: int) -> str:
    """Which crystal grows at a spot: the world's, in the caves cyan or amethyst by the spot."""
    if world in CRYSTAL_OF_WORLD:
        return CRYSTAL_OF_WORLD[world]
    return "amethyst" if dress_hash(tx, ty, 71) & 1 else "cyan"


def crystal_sprite(world: str, kind: str, variant: int, flash: int) -> pygame.Surface:
    rock = world if world in CRYSTAL_OF_WORLD else "cave"
    flash = max(0, min(FLASH_STEPS - 1, flash))
    return plants.art(f"crystal-{rock}-{kind}", "crystal", variant % CRYSTAL_VARIANTS * FLASH_STEPS + flash)


# ---------------------------------------------------------------------------
# Stone lanterns
# ---------------------------------------------------------------------------

LANTERN_W, LANTERN_H, LANTERN_AX, LANTERN_AY = plants.CELLS["lantern"]
LANTERN_STYLES = 2  # 0: a stone toro, 1: a red paper chochin hanging from a post
CHOCHIN_LIGHT_DX = plants.CHOCHIN_LIGHT_DX


def lantern_sprite(world: str, flicker: int, flare: int, style: int = 0) -> pygame.Surface:
    sheet = f"lantern-{world if world in ('desert', 'jungle') else 'sky'}"
    index = style % LANTERN_STYLES * 4 + (flicker & 1) * 2 + max(0, min(1, flare))
    return plants.art(sheet, "lantern", index)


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
        self.wildlife = wildlife.wildlife_for(self.plan, world)
        self.shoals = shoal.shoals_for(self.plan, world)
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
        movers = _movers(game, x0, y0, x1, y1) if props or self.wildlife or self.shoals else []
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
        if self.wildlife is not None:
            self.wildlife.update((x0, y0, x1, y1), movers, self._wind)
        if self.shoals is not None:
            self.shoals.update((x0, y0, x1, y1), movers)

    @staticmethod
    def _touching(prop: decor.Prop, movers, pad: float = 0.0):
        px0, py0, px1, py1 = prop.x - pad, prop.y - pad, prop.x + prop.w + pad, prop.y + prop.h + pad
        for m in movers:
            if m[2] >= px0 and m[0] <= px1 and m[3] >= py0 and m[1] <= py1:
                yield m

    def _update_tree(self, prop: decor.Prop, st: _Live, movers) -> None:
        target = self._wind(prop.x + prop.w / 2)
        vel = st.vel
        middle, half = prop.x + prop.w / 2, min(prop.w * 0.25, 20.0)
        trunk = (middle - half, prop.y, middle + half, prop.y + prop.h)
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
            rate = LEAF_RATE * (2.5 if _sheds(self.world, prop.art[1]) else 1.0)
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
            draw.append((img, (prop.x - ox, prop.y - oy)))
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
        if self.wildlife is not None:
            self.wildlife.render(surf, offset)
        if self.shoals is not None:
            self.shoals.render(surf, offset)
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
        n_variants = {"sky": TREE_VARIANTS, "jungle": len(plants.GIANTS)}.get(world, SAKURA)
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
        living = LivingDecor(tilemap, world)
        if current is not None and current.tilemap is tilemap and living.shoals and current.shoals:
            living.shoals.adopt(current.shoals)
        return living
    return current
