"""Decor: everything that grows on, stands on or hangs under a level's ground, in one plan.

No map places decor. A `DecorPlan` works out, from the tiles alone, what
each open ground tile carries, and everything that shows decor reads that
one plan instead of deciding again:

- **Trees** on grass, with ground at least three tiles wide under them and
  room above; their crowns drop leaves.
- **Crystal groups** on rock ledges at least three tiles wide: on Mars, in
  the caves and on the deep-sea floor, glowing.
- **Torches** on cave ledges, **stone lanterns** on the sky islands and in
  the desert, lit.
- **Small sprites** standing on top of or hanging under edge tiles (grass
  tufts, flowers, pebbles, cacti, coral...; picked as scripts/dressing.py
  says), the glowing ones lit.
- **Foliage** that bends when someone runs through it (grass, reeds, moss,
  kelp; scripts/foliage.py says where it grows).

The tile renderer bakes the small sprites into its cached chunks
(Tilemap.render); trees, crystals, torches and lanterns live: drawn every
frame, swaying, flashing and flaring (scripts/living_decor.py). The
lighting takes the lights (WorldFixtures), the foliage its tufts and kelp
(FoliageSystem). A tile holds one thing standing on it: a tree's or
crystal's spot gets no small sprite, a torch's no tuft. Everything stands
on the ground: a prop needs solid ground under all of its width.

Everything is picked by hashes of the tile's position, never by an RNG,
so a level looks the same on every start and machine. A plan is built per
16x16-tile chunk the first time something asks for it.
"""

from __future__ import annotations

from typing import Any, Dict, List, NamedTuple, Optional, Tuple

import pygame

from scripts import dressing

CHUNK = 16  # tiles per side of a plan chunk
TS = 16  # tile size the plan's pixel positions assume
REACH = 56  # the farthest a prop's picture reaches past its own tile (px)

# Trees: on grass, in worlds with open sky
TREE_WORLDS = ("sky", "desert", "mars")
TREE_SHARE = 56  # share (of 256) of the possible spots that want a tree
TREE_GAP = 9  # tiles at least between two trees on about the same height

# Crystal groups: the ground they grow on, by world
CRYSTAL_GROUND = {"mars": ("mars",), "cave": ("stone",), "deep": ("reef", "stone")}
CRYSTAL_SHARE = 72
CRYSTAL_GAP = 9
CRYSTAL_LIGHT = (46, 0.72, 0.20)  # radius, multiply boost, additive strength (color: the crystal's)

# Cave torches and stone lanterns
TORCH_LIGHT = (68, (255, 162, 68), 0.92, 0.30)
LANTERN_WORLDS = ("sky", "desert")
LANTERN_SHARE = 24
LANTERN_GAP = 24
LANTERN_LIGHT = (22, (255, 196, 120), 0.30, 0.05)  # a faint warm point: lanterns stand in daylight

# Reef sprites that glow: decor variant -> worlds -> (radius, color, mul, add)
REEF_GLOW = {
    11: {"deep": (30, (236, 132, 186), 0.55, 0.20), "lagoon": (30, (236, 132, 186), 0.0, 0.12)},
    9: {"deep": (26, (240, 122, 168), 0.42, 0.15)},
}

_SALT_TREE = 61
_SALT_CRYSTAL = 67
_SALT_LANTERN = 73

# A light: (x, y, radius, color, multiply boost, additive strength, phase)
Light = Tuple[float, float, int, Tuple[int, int, int], float, float, float]


class Prop(NamedTuple):
    """One piece of decor on ground tile (tx, ty).

    `kind`: "top" / "under" (a small sprite on / under the tile, baked into
    the tile chunks) or one of LIVING, drawn every frame. `x`, `y`, `w`,
    `h`: the box its picture fills, in world pixels. `art` says which
    picture, `light` its light, `leaves` the box its crown drops leaves
    from (trees)."""

    kind: str
    tx: int
    ty: int
    x: int
    y: int
    w: int
    h: int
    art: Tuple[Any, ...]
    light: Optional[Light] = None
    leaves: Optional[Tuple[int, int, int, int]] = None


LIVING = ("tree", "crystal", "torch", "lantern")

_PHYSICS: Optional[frozenset] = None


def _physics_tiles() -> frozenset:
    """The solid tile types (scripts/tilemap.py imports this module: looked up on first use)."""
    global _PHYSICS
    if _PHYSICS is None:
        from scripts.tilemap import PHYSICS_TILES

        _PHYSICS = frozenset(PHYSICS_TILES)
    return _PHYSICS


def _phase(tx: int, ty: int) -> float:
    return (tx * 1.13 + ty * 0.71) % 6.283185307179586


class DecorPlan:
    """The decor of one tilemap in one world (see the module docstring)."""

    def __init__(self, tilemap, world: str) -> None:
        self.tilemap = tilemap
        self.world = world
        self.tile_count = len(tilemap.tilemap)
        self.water_count = len(getattr(tilemap, "water", None) or ())
        if hasattr(tilemap, "_ensure_spatial_cache"):
            tilemap._ensure_spatial_cache()
            self._grid: Optional[Dict[Tuple[int, int], dict]] = tilemap._tile_grid
        else:
            self._grid = None
        self._water = getattr(tilemap, "water", None) or {}
        self._chunks: Dict[Tuple[int, int], List[Prop]] = {}
        self._foliage: Dict[Tuple[int, int], list] = {}
        # tile -> how much it wants the prop (-1: it cannot stand there)
        self._ranks: Dict[str, Dict[Tuple[int, int], int]] = {"tree": {}, "crystal": {}, "lantern": {}}

    def stale(self, tilemap, world: str) -> bool:
        return (
            tilemap is not self.tilemap
            or world != self.world
            or len(tilemap.tilemap) != self.tile_count
            or len(getattr(tilemap, "water", None) or ()) != self.water_count
        )

    # --- the tiles ------------------------------------------------------------

    def _tile(self, x: int, y: int) -> Optional[dict]:
        if self._grid is not None:
            return self._grid.get((x, y))
        return self.tilemap.tilemap.get(f"{x};{y}")

    def _solid(self, x: int, y: int) -> Optional[str]:
        tile = self._tile(x, y)
        if tile is None:
            return None
        kind = tile["type"]
        return kind if kind in _physics_tiles() else None

    def _open(self, x: int, y: int) -> bool:
        """Air: no tile and no water."""
        return self._tile(x, y) is None and (x, y) not in self._water

    def _wet(self, x: int, y: int) -> bool:
        """Open water: no tile, but water."""
        return self._tile(x, y) is None and (x, y) in self._water

    def _ledge(self, x: int, y: int, rows: int, free) -> bool:
        """Ground three tiles wide at (x - 1..x + 1, y), `rows` free cells (`free`) above all of it."""
        if not all(self._solid(x + dx, y) for dx in (-1, 0, 1)):
            return False
        return all(free(x + dx, y - dy) for dx in (-1, 0, 1) for dy in range(1, rows + 1))

    # --- big props: where they may stand, and which spots win -----------------

    def _rank(self, prop: str, x: int, y: int) -> int:
        ranks = self._ranks[prop]
        c = (x, y)
        hit = ranks.get(c)
        if hit is None:
            hit = ranks[c] = self._want(prop, x, y)
        return hit

    def _want(self, prop: str, x: int, y: int) -> int:
        """How much (x, y) wants the prop: -1 where it cannot stand."""
        world = self.world
        kind = self._solid(x, y)
        if kind is None:
            return -1
        if prop == "tree":
            if world not in TREE_WORLDS or kind != "grass":
                return -1
            salt, share, rows, free = _SALT_TREE, TREE_SHARE, 3, self._open
        elif prop == "crystal":
            if kind not in CRYSTAL_GROUND.get(world, ()):
                return -1
            salt, share, rows = _SALT_CRYSTAL, CRYSTAL_SHARE, 2
            free = self._wet if world == "deep" else self._open
        else:
            if world not in LANTERN_WORLDS:
                return -1
            salt, share, rows, free = _SALT_LANTERN, LANTERN_SHARE, 2, self._open
        h = dressing.dress_hash(x, y, salt)
        if h & 0xFF >= share or not self._ledge(x, y, rows, free):
            return -1
        return (h >> 8) << 16 | (x & 0xFFFF)

    def _wins(self, prop: str, x: int, y: int, gap: int) -> bool:
        """(x, y) wants the prop and no spot near it wants it more: the same
        answer whichever chunk asks first."""
        rank = self._rank(prop, x, y)
        if rank < 0:
            return False
        for oy in range(y - 3, y + 4):
            for ox in range(x - gap + 1, x + gap):
                if (ox, oy) != (x, y) and self._rank(prop, ox, oy) > rank:
                    return False
        return True

    def tree_at(self, x: int, y: int) -> bool:
        return self._wins("tree", x, y, TREE_GAP)

    def crystal_at(self, x: int, y: int) -> bool:
        return self._wins("crystal", x, y, CRYSTAL_GAP)

    def lantern_at(self, x: int, y: int) -> bool:
        return self._wins("lantern", x, y, LANTERN_GAP)

    # --- the plan -------------------------------------------------------------

    def chunk(self, cx: int, cy: int) -> List[Prop]:
        """The props standing on (or hanging under) the tiles of chunk (cx, cy)."""
        key = (cx, cy)
        hit = self._chunks.get(key)
        if hit is None:
            hit = self._chunks[key] = self._build(cx, cy)
        return hit

    def props_in(self, x0: float, y0: float, x1: float, y1: float) -> List[Prop]:
        """Props whose picture overlaps the world-pixel box (x0, y0)-(x1, y1)."""
        span = CHUNK * TS
        out = []
        for cy in range(int((y0 - REACH) // span), int((y1 + REACH) // span) + 1):
            for cx in range(int((x0 - REACH) // span), int((x1 + REACH) // span) + 1):
                for p in self.chunk(cx, cy):
                    if p.x < x1 and p.x + p.w > x0 and p.y < y1 and p.y + p.h > y0:
                        out.append(p)
        return out

    def foliage(self, cx: int, cy: int) -> list:
        """The foliage of chunk (cx, cy) (FoliageSystem keeps it moving)."""
        key = (cx, cy)
        hit = self._foliage.get(key)
        if hit is None:
            from scripts.foliage import build_foliage_chunk

            props = self.chunk(cx, cy)
            taken = {(p.tx, p.ty) for p in props if p.kind in ("crystal", "torch", "lantern")}
            hung = {(p.tx, p.ty) for p in props if p.kind == "under"}
            trunks = taken | {(p.tx, p.ty) for p in props if p.kind == "tree"}  # no bush over a trunk
            # a tile holds one thing on top (no grass through a torch), one thing beneath
            hit = [
                i
                for i in build_foliage_chunk(self.tilemap, self.world, cx, cy)
                if (i.tx, i.ty)
                not in (hung if i.kind == "vine" else set() if i.hang else trunks if i.kind == "bush" else taken)
            ]
            self._foliage[key] = hit
        return hit

    def _build(self, cx: int, cy: int) -> List[Prop]:
        solid_types = _physics_tiles()
        out: List[Prop] = []
        x0, y0 = cx * CHUNK, cy * CHUNK
        spaced: List[Tuple[int, int]] = []  # torches keep apart
        for ty in range(y0, y0 + CHUNK):
            for tx in range(x0, x0 + CHUNK):
                tile = self._tile(tx, ty)
                if tile is None or tile["type"] not in solid_types:
                    continue
                kind = tile["type"]
                above = self._tile(tx, ty - 1) is None
                below = self._tile(tx, ty + 1) is None

                if above and self.tree_at(tx, ty):
                    out.append(self._tree(tx, ty))
                elif above and self.crystal_at(tx, ty):
                    out.append(self._crystal(tx, ty))
                elif above and self.lantern_at(tx, ty):
                    out.append(self._lantern(tx, ty))
                else:
                    pick = dressing.top_pick_at(kind, above, tx, ty)
                    if pick >= 0:
                        out.append(self._top(kind, pick, tx, ty))
                    elif above:
                        torch = self._torch(kind, tx, ty, spaced)
                        if torch is not None:
                            out.append(torch)
                pick = dressing.under_pick_at(kind, below, tx, ty)
                if pick >= 0:
                    out.append(Prop("under", tx, ty, tx * TS, ty * TS + TS - 1, 16, 16, ("under", kind, pick)))
        return out

    def _tree(self, tx: int, ty: int) -> Prop:
        from scripts import living_decor as ld

        h = dressing.dress_hash(tx, ty, _SALT_TREE + 1)
        variant = (h >> 1) % (ld.TREE_VARIANTS if self.world == "sky" else ld.SAKURA)  # cherries: the sky's
        flip = bool(h & 1)
        gx, gy = tx * TS + TS // 2, ty * TS  # where the trunk meets the ground
        lx, ly, lw, lh = ld.tree_shape(variant).leaves_box()
        if flip:
            lx = -(lx + lw)
        x, y = gx - ld.TREE_AX, gy - ld.TREE_AY
        leaves = (gx + lx, gy + ly, lw, lh)
        return Prop("tree", tx, ty, x, y, ld.TREE_W, ld.TREE_H, ("tree", variant, flip), leaves=leaves)

    def _crystal(self, tx: int, ty: int) -> Prop:
        from scripts import living_decor as ld

        kind = ld.crystal_kind(self.world, tx, ty)
        variant = dressing.dress_hash(tx, ty, _SALT_CRYSTAL + 1) % ld.CRYSTAL_VARIANTS
        gx, gy = tx * TS + TS // 2, ty * TS
        r, mul, add = CRYSTAL_LIGHT
        light = (float(gx), gy - 10.0, r, ld.CRYSTAL_LIGHTS[kind], mul, add, _phase(tx, ty))
        x, y = gx - ld.CRYSTAL_AX, gy - ld.CRYSTAL_AY
        return Prop("crystal", tx, ty, x, y, ld.CRYSTAL_W, ld.CRYSTAL_H, ("crystal", kind, variant), light)

    def _lantern(self, tx: int, ty: int) -> Prop:
        from scripts import living_decor as ld

        gx, gy = tx * TS + TS // 2, ty * TS
        style = dressing.dress_hash(tx, ty, _SALT_LANTERN + 1) % ld.LANTERN_STYLES
        r, col, mul, add = LANTERN_LIGHT
        lx, ly = (gx + ld.CHOCHIN_LIGHT_DX, gy - 12.0) if style else (gx, gy - 11.0)
        light = (float(lx), ly, r, col, mul, add, _phase(tx, ty))
        x, y = gx - ld.LANTERN_AX, gy - ld.LANTERN_AY
        return Prop("lantern", tx, ty, x, y, ld.LANTERN_W, ld.LANTERN_H, ("lantern", style), light)

    def _top(self, kind: str, pick: int, tx: int, ty: int) -> Prop:
        art = dressing.top_choice(kind, pick)
        light = None
        if art[0] == "decor":
            glow = REEF_GLOW.get(art[1], {}).get(self.world) if kind == "reef" else None
            if glow is not None:
                r, col, mul, add = glow
                light = (tx * TS + 8.0, (ty - 1) * TS + 10.0, r, col, mul, add, _phase(tx, ty))
        return Prop("top", tx, ty, tx * TS, ty * TS - TS + 1, 16, 16, art, light)

    def _torch(self, kind: str, tx: int, ty: int, spaced: List[Tuple[int, int]]) -> Optional[Prop]:
        """A torch on a cave ledge (rock beside it, room above)."""
        if self.world != "cave" or kind != "stone" or self._tile(tx, ty - 2) is not None:
            return None
        if self._tile(tx - 1, ty) is None and self._tile(tx + 1, ty) is None:
            return None
        h = dressing.dress_hash(tx, ty, 31)
        if h & 0xFF >= 34 or (h >> 8) % 3 == 0:
            return None
        if any(abs(tx - px) < 5 and abs(ty - py) < 4 for px, py in spaced):
            return None
        spaced.append((tx, ty))
        sx, sy = tx * TS, (ty - 1) * TS + 1
        r, col, mul, add = TORCH_LIGHT
        return Prop("torch", tx, ty, sx, sy, 16, 16, ("torch",), (sx + 8.0, sy + 5.0, r, col, mul, add, _phase(tx, ty)))


# --- pictures -------------------------------------------------------------------


def sprite(prop: Prop) -> Optional[pygame.Surface]:
    """The picture of a small sprite ("top" / "under"; living props: scripts/living_decor.py)."""
    art = prop.art
    tag = art[0]
    if tag == "top":
        return dressing.top_frame(art[1], art[2])
    if tag == "under":
        return dressing.under_sprite(art[1], art[2])
    if tag == "decor":
        return dressing.decor_sprite(art[1])
    return None


# --- one plan per tilemap and world ---------------------------------------------


def plan_for(tilemap, world: str) -> DecorPlan:
    """The tilemap's decor plan in `world` (a new one after an edit)."""
    plans = getattr(tilemap, "_decor_plans", None)
    if plans is None:
        plans = {}
        try:
            tilemap._decor_plans = plans
        except AttributeError:
            return DecorPlan(tilemap, world)
    plan = plans.get(world)
    if plan is None or plan.stale(tilemap, world):
        plan = plans[world] = DecorPlan(tilemap, world)
    return plan


def world_of(tilemap) -> str:
    """The world a loaded map is set in (its background), as Atmosphere decides it."""
    from scripts.atmosphere import world_for

    meta = getattr(tilemap, "meta_data", None) or {}
    return world_for(meta.get("background"))
