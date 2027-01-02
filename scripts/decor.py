"""Decor: everything that grows on, stands on or hangs under a level's ground, in one plan.

No map places decor. A `DecorPlan` works out, from the tiles alone, what
each open ground tile carries, and everything that shows decor reads that
one plan instead of deciding again:

- **Trees** on grass (in the jungle: giants on its moss), with ground at least
  three tiles wide under them and room above; their crowns drop leaves.
- **Crystal groups** on rock ledges at least three tiles wide: on Mars, in
  the caves and on the deep-sea floor, glowing.
- **Torches** on cave ledges, spaced apart and never where a crystal
  already glows; **stone lanterns** on the sky islands and in the desert, lit.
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

from functools import partial
from typing import Any, Collection, Dict, List, NamedTuple, Optional, Tuple

import pygame

from scripts import dressing, plants

CHUNK = 16  # tiles per side of a plan chunk
TS = 16  # tile size the plan's pixel positions assume
REACH = 56  # the farthest a prop's picture reaches past its own tile (px)
GIANT_REACH = 100  # ... in the jungle
ROWS = 3  # rows up and down in which a tree or lantern looks for a neighbour that wants it more

# Trees: on grass, in worlds with open sky
TREE_WORLDS = ("sky", "desert", "mars", "jungle")
TREE_SHARE = 56  # share (of 256) of the possible spots that want a tree
TREE_GAP = 9  # tiles at least between two trees on about the same height
GIANT_SHARE = 130  # the same share in the jungle

# Crystal groups: the ground they grow on, by world
CRYSTAL_GROUND = {"mars": ("mars",), "cave": ("stone",), "deep": ("reef", "stone")}
CRYSTAL_SHARE = 56  # share (of 256) of the possible spots that want a crystal: a ledge may stay dark
# Crystals keep CRYSTAL_GAP tiles from each other across (their glows, ~3 tiles each, just
# don't meet), more than CRYSTAL_ROWS rows straight up or down, and in between on a slant (an
# oval): on a floor four rows up or down a crystal stands 6 tiles aside, three rows 7
CRYSTAL_GAP = 7
CRYSTAL_ROWS = 6
CRYSTAL_LIGHT = (46, 0.72, 0.20)  # radius, multiply boost, additive strength (color: the crystal's)

# Cave torches: now and then on stone ledges, where no crystal lights the cave. Crystals
# are placed first and never look at torches, so a torch never takes a crystal's place.
TORCH_WORLDS = ("cave",)
TORCH_SHARE = 34
# A torch's light reaches ~4 tiles every way, through rock too: so torches keep TORCH_GAP
# tiles apart across and up or down, and TORCH_CLEAR tiles from any crystal (their glows don't meet)
TORCH_GAP = 5
TORCH_CLEAR = 7
TORCH_LIGHT = (68, (255, 162, 68), 0.92, 0.30)

# Stone lanterns
LANTERN_WORLDS = ("sky", "desert", "jungle")
LANTERN_SHARE = 24
LANTERN_GAP = 24
LANTERN_LIGHT = (22, (255, 196, 120), 0.30, 0.05)  # a faint warm point: lanterns stand in daylight

# Reef sprites that glow: decor variant -> worlds -> (radius, color, mul, add)
REEF_GLOW = {
    11: {"deep": (30, (236, 132, 186), 0.55, 0.20), "lagoon": (30, (236, 132, 186), 0.0, 0.12)},
    9: {"deep": (26, (240, 122, 168), 0.42, 0.15)},
}
GLOW_CLEAR = 3  # tiles: a glowing sprite this close to a crystal adds no light of its own

_SALT_TREE = 61
_SALT_CRYSTAL = 67
_SALT_LANTERN = 73
_SALT_TORCH = 31

# How often a spot wants each big prop: (hash salt, share of 256)
_ODDS = {
    "tree": (_SALT_TREE, TREE_SHARE),
    "crystal": (_SALT_CRYSTAL, CRYSTAL_SHARE),
    "lantern": (_SALT_LANTERN, LANTERN_SHARE),
    "torch": (_SALT_TORCH, TORCH_SHARE),
}


def _box(gap: int, rows: int) -> Tuple[Tuple[int, int], ...]:
    """The neighbours less than `gap` tiles across and at most `rows` rows up or down."""
    return tuple((dx, dy) for dy in range(-rows, rows + 1) for dx in range(1 - gap, gap) if dx or dy)


def _oval(gap: int, rows: int) -> Tuple[Tuple[int, int], ...]:
    """The neighbours of _box(gap, rows) inside the oval `gap` tiles wide and
    `rows` and a half high: on a floor `rows` up or down only a few tiles aside."""
    return tuple((dx, dy) for dx, dy in _box(gap, rows) if (dx / gap) ** 2 + (dy / (rows + 0.5)) ** 2 < 1)


# Where a spot looks for a neighbour that wants the same prop more (see DecorPlan._wins)
_NEIGHBOURS = {
    "tree": _box(TREE_GAP, ROWS),
    "crystal": _oval(CRYSTAL_GAP, CRYSTAL_ROWS),
    "lantern": _box(LANTERN_GAP, ROWS),
    "torch": _box(TORCH_GAP, TORCH_GAP - 1),
}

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
        self._tilemap_id = id(tilemap.tilemap)
        self._spatial_version = getattr(tilemap, "_spatial_version", 0)
        if hasattr(tilemap, "_ensure_spatial_cache"):
            tilemap._ensure_spatial_cache()
            self._grid: Optional[Dict[Tuple[int, int], dict]] = tilemap._tile_grid
            self._solid_tiles: Optional[Dict[Tuple[int, int], dict]] = tilemap._solid_tiles
        else:
            self._grid = None
            self._solid_tiles = None
        self._water = getattr(tilemap, "water", None) or {}
        # places kept free of decor (Tilemap.is_bare), None if the map has none
        by_hand = getattr(tilemap, "boss", None) or getattr(tilemap, "scenery", None)
        self._bare = partial(tilemap.is_bare, plants=True) if by_hand else None
        # big prop -> the ground kinds it stands on in this world (empty: none grow here)
        self._ground: Dict[str, Collection[str]] = {
            "tree": ("jungle",) if world == "jungle" else ("grass",) if world in TREE_WORLDS else (),
            "crystal": CRYSTAL_GROUND.get(world, ()),
            "lantern": _physics_tiles() if world in LANTERN_WORLDS else (),
            "torch": ("stone",) if world in TORCH_WORLDS else (),
        }
        self._reach = GIANT_REACH if world == "jungle" else REACH
        self._chunks: Dict[Tuple[int, int], List[Prop]] = {}
        self._foliage: Dict[Tuple[int, int], list] = {}
        # big prop -> tile -> how much it wants the prop (-1: it cannot stand there)
        self._ranks: Dict[str, Dict[Tuple[int, int], int]] = {prop: {} for prop in self._ground}
        self._won: Dict[str, Dict[Tuple[int, int], bool]] = {prop: {} for prop in self._ground}

    def stale(self, tilemap, world: str) -> bool:
        return (
            tilemap is not self.tilemap
            or world != self.world
            or id(tilemap.tilemap) != self._tilemap_id
            or getattr(tilemap, "_spatial_version", 0) != self._spatial_version
            or len(tilemap.tilemap) != self.tile_count
            or len(getattr(tilemap, "water", None) or ()) != self.water_count
        )

    # --- the tiles ------------------------------------------------------------

    def _tile(self, x: int, y: int) -> Optional[dict]:
        if self._grid is not None:
            return self._grid.get((x, y))
        return self.tilemap.tilemap.get(f"{x};{y}")

    def _solid(self, x: int, y: int) -> Optional[str]:
        if self._solid_tiles is not None:
            tile = self._solid_tiles.get((x, y))
            return tile["type"] if tile is not None else None
        tile = self._tile(x, y)
        if tile is None:
            return None
        kind = tile["type"]
        return kind if kind in _physics_tiles() else None

    def _open(self, x: int, y: int) -> bool:
        """Air: no tile and no water."""
        if self._grid is not None:
            return (x, y) not in self._grid and (x, y) not in self._water
        return f"{x};{y}" not in self.tilemap.tilemap and (x, y) not in self._water

    def _wet(self, x: int, y: int) -> bool:
        """Open water: no tile, but water."""
        if self._grid is not None:
            return (x, y) not in self._grid and (x, y) in self._water
        return f"{x};{y}" not in self.tilemap.tilemap and (x, y) in self._water

    def still(self, x: int, y: int) -> bool:
        """Open water without a current; a coin may lie in it."""
        if self._water.get((x, y)) != 0:
            return False
        tile = self._tile(x, y)
        return tile is None or tile["type"] == "coin"

    def _ledge(self, x: int, y: int, rows: int, wet: bool = False) -> bool:
        """Ground three tiles wide at (x - 1..x + 1, y), `rows` free cells above all of it."""
        solids = self._solid_tiles
        grid = self._grid
        water = self._water
        if solids is not None and grid is not None:
            if (x - 1, y) not in solids or (x, y) not in solids or (x + 1, y) not in solids:
                return False
            if wet:
                for dy in range(1, rows + 1):
                    yy = y - dy
                    if (
                        (x - 1, yy) in grid
                        or (x - 1, yy) not in water
                        or (x, yy) in grid
                        or (x, yy) not in water
                        or (x + 1, yy) in grid
                        or (x + 1, yy) not in water
                    ):
                        return False
            else:
                if water:
                    for dy in range(1, rows + 1):
                        yy = y - dy
                        if (
                            (x - 1, yy) in grid
                            or (x - 1, yy) in water
                            or (x, yy) in grid
                            or (x, yy) in water
                            or (x + 1, yy) in grid
                            or (x + 1, yy) in water
                        ):
                            return False
                else:
                    for dy in range(1, rows + 1):
                        yy = y - dy
                        if (x - 1, yy) in grid or (x, yy) in grid or (x + 1, yy) in grid:
                            return False
            return True
        if not (self._solid(x - 1, y) and self._solid(x, y) and self._solid(x + 1, y)):
            return False
        free = self._wet if wet else self._open
        for dy in range(1, rows + 1):
            yy = y - dy
            if not (free(x - 1, yy) and free(x, yy) and free(x + 1, yy)):
                return False
        return True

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
        kind = self._solid(x, y)
        if kind is None or kind not in self._ground[prop]:
            return -1
        salt, share = _ODDS[prop]
        if prop == "tree" and self.world == "jungle":
            share = GIANT_SHARE
        h = dressing.dress_hash(x, y, salt)
        if h & 0xFF >= share or not self._fits(prop, kind, x, y):
            return -1
        return (h >> 8) << 16 | (x & 0xFFFF)

    def _fits(self, prop: str, kind: str, x: int, y: int) -> bool:
        """The prop has room on ground tile (x, y)."""
        if prop == "tree":
            return self._ledge(x, y, min(g.rows for g in plants.GIANTS) if self.world == "jungle" else 3)
        if prop == "crystal":
            return self._ledge(x, y, 2, wet=self.world == "deep")
        if prop == "lantern":
            return self._ledge(x, y, 2)
        # A torch: rock beside it, two cells of air above, no small sprite on its
        # tile, and no crystal within TORCH_CLEAR tiles, above and below too:
        # that part of the cave is lit already.
        if not (self._open(x, y - 1) and self._open(x, y - 2)):
            return False
        if self._tile(x - 1, y) is None and self._tile(x + 1, y) is None:
            return False
        return dressing.top_pick_at(kind, True, x, y) < 0 and not self._crystal_near(x, y, TORCH_CLEAR)

    def _crystal_near(self, x: int, y: int, r: int) -> bool:
        """A crystal stands within `r` tiles of (x, y), across or up and down:
        its light is there already (light shines through rock)."""
        crystal_at = self.crystal_at
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if dx * dx + dy * dy <= r * r and crystal_at(x + dx, y + dy):
                    return True
        return False

    def _wins(self, prop: str, x: int, y: int) -> bool:
        """(x, y) wants the prop and none of its _NEIGHBOURS that wants it more
        gets it. A spot loses only to a prop that really stands there, so no gap
        is left where the spots that pushed each other out all came away empty.
        Asking only those that want it more ends, and gives the same answer
        whichever chunk asks first."""
        won = self._won[prop]
        c = (x, y)
        hit = won.get(c)
        if hit is None:
            rank = self._rank(prop, x, y)
            hit = won[c] = rank >= 0 and not any(self._wins(prop, ox, oy) for ox, oy in self._above(prop, x, y, rank))
        return hit

    def _above(self, prop: str, x: int, y: int, rank: int) -> List[Tuple[int, int]]:
        """The _NEIGHBOURS of (x, y) that want the prop more than `rank`, the most eager first."""
        ground = self._ground[prop]
        solids = self._solid_tiles
        ranks = self._ranks[prop]
        out = []
        for dx, dy in _NEIGHBOURS[prop]:
            c = (x + dx, y + dy)
            if solids is not None:
                t = solids.get(c)
                if t is None or t["type"] not in ground:
                    continue
            r = ranks.get(c)
            if r is None:
                r = self._rank(prop, *c)
            if r > rank:
                out.append((r, c))
        out.sort(reverse=True)
        return [c for _, c in out]

    def tree_at(self, x: int, y: int) -> bool:
        return self._wins("tree", x, y)

    def crystal_at(self, x: int, y: int) -> bool:
        return self._wins("crystal", x, y)

    def lantern_at(self, x: int, y: int) -> bool:
        return self._wins("lantern", x, y)

    def torch_at(self, x: int, y: int) -> bool:
        return self._wins("torch", x, y)

    # --- the plan -------------------------------------------------------------

    def chunk(self, cx: int, cy: int) -> List[Prop]:
        """The props standing on (or hanging under) the tiles of chunk (cx, cy)."""
        key = (cx, cy)
        hit = self._chunks.get(key)
        if hit is None:
            hit = self._build(cx, cy)
            if self._bare is not None:
                hit = [p for p in hit if not self._bare(p.tx, p.ty)]
            self._chunks[key] = hit
        return hit

    def props_in(self, x0: float, y0: float, x1: float, y1: float, reach: Optional[int] = None) -> List[Prop]:
        """Props whose picture overlaps the world-pixel box (x0, y0)-(x1, y1)."""
        span = CHUNK * TS
        reach = self._reach if reach is None else reach
        out = []
        get_chunk = self.chunk
        for cy in range(int((y0 - reach) // span), int((y1 + reach) // span) + 1):
            for cx in range(int((x0 - reach) // span), int((x1 + reach) // span) + 1):
                for p in get_chunk(cx, cy):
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
                and not (self._bare is not None and self._bare(i.tx, i.ty))
            ]
            self._foliage[key] = hit
        return hit

    def _build(self, cx: int, cy: int) -> List[Prop]:
        out: List[Prop] = []
        x0, y0 = cx * CHUNK, cy * CHUNK
        solids = self._solid_tiles
        grid = self._grid
        tree_ground = self._ground["tree"]
        crystal_ground = self._ground["crystal"]
        lantern_ground = self._ground["lantern"]
        torch_ground = self._ground["torch"]
        top_pick_at = dressing.top_pick_at
        under_pick_at = dressing.under_pick_at

        if solids is not None and grid is not None:
            sget = solids.get
            for ty in range(y0, y0 + CHUNK):
                ym1 = ty - 1
                yp1 = ty + 1
                for tx in range(x0, x0 + CHUNK):
                    tile = sget((tx, ty))
                    if tile is None:
                        continue
                    kind = tile["type"]
                    above = (tx, ym1) not in grid
                    below = (tx, yp1) not in grid

                    if above:
                        if kind in tree_ground and self._wins("tree", tx, ty):
                            out.append(self._tree(tx, ty))
                        elif kind in crystal_ground and self.crystal_at(tx, ty):
                            out.append(self._crystal(tx, ty))
                        elif kind in lantern_ground and self._wins("lantern", tx, ty):
                            out.append(self._lantern(tx, ty))
                        else:
                            pick = top_pick_at(kind, True, tx, ty)
                            if pick >= 0:
                                out.append(self._top(kind, pick, tx, ty))
                            elif kind in torch_ground and self.torch_at(tx, ty):
                                out.append(self._torch(tx, ty))
                    if below:
                        pick = under_pick_at(kind, True, tx, ty)
                        if pick >= 0:
                            out.append(self._under(kind, pick, tx, ty))
            return out

        solid_types = _physics_tiles()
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
                    pick = top_pick_at(kind, above, tx, ty)
                    if pick >= 0:
                        out.append(self._top(kind, pick, tx, ty))
                    elif above and self.torch_at(tx, ty):
                        out.append(self._torch(tx, ty))
                pick = under_pick_at(kind, below, tx, ty)
                if pick >= 0:
                    out.append(self._under(kind, pick, tx, ty))
        return out

    def _tree(self, tx: int, ty: int) -> Prop:
        from scripts import living_decor as ld

        h = dressing.dress_hash(tx, ty, _SALT_TREE + 1)
        if self.world == "jungle":
            return self._giant(tx, ty, h)
        variant = (h >> 1) % ld.SAKURA
        if self.world == "sky" and (h >> 9) % 8 < 5:  # the sky islands are in blossom
            variant = ld.SAKURA
        flip = bool(h & 1)
        gx, gy = tx * TS + TS // 2, ty * TS  # where the trunk meets the ground
        lx, ly, lw, lh = ld.tree_shape(variant).leaves_box()
        if flip:
            lx = -(lx + lw)
        x, y = gx - ld.TREE_AX, gy - ld.TREE_AY
        leaves = (gx + lx, gy + ly, lw, lh)
        return Prop("tree", tx, ty, x, y, ld.TREE_W, ld.TREE_H, ("tree", variant, flip), leaves=leaves)

    def _giant(self, tx: int, ty: int, h: int) -> Prop:
        """One of the jungle's trees: the taller ones where there is room for them."""
        room = [v for v, g in enumerate(plants.GIANTS) if self._ledge(tx, ty, g.rows)]
        tall = [v for v in room if plants.GIANTS[v].rows > 5] or room
        chances = [v for v in (tall if h & 7 else room) for _ in range(plants.GIANTS[v].share)]
        variant = chances[(h >> 4) % len(chances)]
        flip = bool(h & 8)
        cell = plants.CELLS["giant"]
        gx, gy = tx * TS + TS // 2, ty * TS
        lx, ly, lw, lh = plants.GIANTS[variant].leaves
        if flip:
            lx = -(lx + lw)
        x, y = gx - cell.ax, gy - cell.ay
        return Prop("tree", tx, ty, x, y, cell.w, cell.h, ("tree", variant, flip), leaves=(gx + lx, gy + ly, lw, lh))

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
        style = dressing.dress_hash(tx, ty, _SALT_LANTERN + 1) % ld.LANTERN_STYLES if self.world != "jungle" else 0
        r, col, mul, add = LANTERN_LIGHT
        lx, ly = (gx + ld.CHOCHIN_LIGHT_DX, gy - 12.0) if style else (gx, gy - 11.0)
        light = (float(lx), ly, r, col, mul, add, _phase(tx, ty))
        x, y = gx - ld.LANTERN_AX, gy - ld.LANTERN_AY
        return Prop("lantern", tx, ty, x, y, ld.LANTERN_W, ld.LANTERN_H, ("lantern", style), light)

    def _top(self, kind: str, pick: int, tx: int, ty: int) -> Prop:
        art = dressing.top_choice(kind, pick, self.world)
        light = None
        if art[0] == "decor":
            glow = REEF_GLOW.get(art[1], {}).get(self.world) if kind == "reef" else None
            if glow is not None and not self._crystal_near(tx, ty, GLOW_CLEAR):
                r, col, mul, add = glow
                light = (tx * TS + 8.0, (ty - 1) * TS + 10.0, r, col, mul, add, _phase(tx, ty))
        return Prop("top", tx, ty, tx * TS, ty * TS - TS + 1, 16, 16, art, light)

    def _under(self, kind: str, pick: int, tx: int, ty: int) -> Prop:
        art = dressing.under_choice(kind, pick, self.world)
        return Prop("under", tx, ty, tx * TS, ty * TS + TS - 1, 16, 16, art)

    def _torch(self, tx: int, ty: int) -> Prop:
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
