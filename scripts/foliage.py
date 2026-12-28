"""Reactive swaying grass, moss, desert reeds and underwater kelp.

Strictly render-only, deterministic layer designed to sit cleanly alongside
``Tilemap`` and ``Atmosphere``:

- **Lazy 16x16-tile chunking**: chunks are populated on demand as the camera
  reaches them (matching ``WorldFixtures`` in ``scripts/lighting.py``).
- **Zero simulation RNG**: placement, variants and sway phases come solely
  from a pure integer tile hash (never touching ``RNGService`` or ``random``).
- **Reactive spring-damper physics (visual-only)**: nearby players, enemies
  and projectiles bend grass tufts and swirl underwater kelp via velocity and
  proximity impulses; kelp also tilts smoothly with ``tilemap.water`` current
  flow (``1=RIGHT, 2=LEFT, 3=UP, 4=DOWN``).
- **Drawn sprites** (tools/gen_plants.py, scripts/plants.py): bent into 9 steps
  ``-4..+4``, with 3 wave phases for tall kelp, each made once, so ``render()``
  draws all visible foliage in a single ``surf.fblits()`` batch.
"""

from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Tuple

import pygame

from scripts import plants
from scripts.tilemap import PHYSICS_TILES

# Game view size in base pixels (matches atmosphere.VIEW_W / VIEW_H)
VIEW_W, VIEW_H = 640, 360
# Tile chunk size for lazy foliage caching (16x16 tiles = 256x256 px)
CHUNK_TILES = 16
# Margin around the view for simulation updates and render culling
UPDATE_MARGIN = 64
RENDER_MARGIN = 32

# Discrete quantized bend steps: -4 .. +4 (9 states)
BEND_HALF_STEPS = 4
BEND_STEPS = BEND_HALF_STEPS * 2 + 1
# Wave phase frames for tall underwater kelp
KELP_WAVE_STEPS = 3

# Water current directions (matches scripts/water.py)
FLOW_STILL = 0
FLOW_RIGHT = 1
FLOW_LEFT = 2
FLOW_UP = 3
FLOW_DOWN = 4

_SpriteEntry = Tuple[pygame.Surface, int, int]  # (surface, anchor_x, anchor_y)


def _tile_hash(x: int, y: int, salt: int) -> int:
    """Pure deterministic 16-bit integer hash for tile (x, y); never touches RNG."""
    h = ((x * 83492791) ^ (y * 2654435761) ^ (salt * 97531)) & 0xFFFFFFFF
    h = (h * 2246822519) & 0xFFFFFFFF
    return (h >> 11) & 0xFFFF


# Ambient wind amplitude per biome for dry surface foliage
_WIND_STRENGTH: Dict[str, float] = {
    "sky": 0.24,
    "desert": 0.34,
    "mars": 0.26,
    "lagoon": 0.22,
    "deep": 0.14,
    "cave": 0.10,
    "jungle": 0.20,
}

# ---------------------------------------------------------------------------
# Pre-baked sprite variants
# ---------------------------------------------------------------------------

# Blade tuple: (x_offset, height, base_lean, wide_base, shade_bias)
_BladeSpec = Tuple[int, int, float, bool, int]

_GRASS_VARIANTS: Tuple[Tuple[_BladeSpec, ...], ...] = (
    # Lush 5-blade meadow tuft (heights 5..9)
    (
        (-4, 5, -1.2, False, 0),
        (4, 5, 1.2, False, 0),
        (-2, 7, -0.6, True, 1),
        (2, 8, 0.7, True, 1),
        (0, 9, 0.1, True, 2),
    ),
    # 4-blade asymmetric clump (heights 4..8)
    (
        (-3, 4, -1.0, False, 0),
        (-1, 7, -0.3, True, 1),
        (1, 8, 0.5, True, 2),
        (3, 6, 1.3, False, 1),
    ),
    # 5-blade wide fan (heights 4..7)
    (
        (-5, 4, -1.5, False, 0),
        (-2, 6, -0.8, True, 1),
        (0, 7, 0.0, True, 2),
        (2, 6, 0.8, True, 1),
        (5, 4, 1.4, False, 0),
    ),
    # 3-blade tall wispy shoot (heights 6..9)
    (
        (-2, 6, -0.9, False, 1),
        (0, 9, 0.2, True, 2),
        (3, 7, 1.1, False, 1),
    ),
    # Tall wild grass (heights 7..13)
    (
        (-5, 7, -1.4, False, 0),
        (-3, 10, -0.7, True, 1),
        (-1, 13, -0.2, True, 2),
        (1, 12, 0.4, True, 2),
        (3, 9, 0.9, True, 1),
        (5, 7, 1.5, False, 0),
    ),
    # Short tuft in flower (heights 4..7)
    (
        (-3, 4, -1.1, False, 0),
        (-1, 6, -0.4, True, 2),
        (1, 7, 0.4, True, 2),
        (3, 5, 1.2, False, 1),
    ),
)

_SAND_VARIANTS: Tuple[Tuple[_BladeSpec, ...], ...] = (
    ((-2, 5, -1.0, False, 0), (0, 7, 0.3, False, 1), (2, 4, 1.2, False, 0)),
    ((-1, 6, -0.6, False, 1), (2, 8, 1.0, False, 2)),
    ((-3, 4, -1.2, False, 0), (0, 6, -0.2, False, 1), (3, 5, 1.3, False, 1)),
)

_STONE_VARIANTS: Tuple[Tuple[_BladeSpec, ...], ...] = (
    ((-3, 4, -1.2, False, 0), (-1, 5, -0.4, True, 1), (1, 6, 0.5, True, 2), (3, 3, 1.1, False, 0)),
    ((-2, 4, -0.9, False, 1), (0, 5, 0.1, True, 2), (2, 4, 1.0, False, 1)),
    ((-3, 3, -1.1, False, 0), (0, 6, -0.2, True, 1), (2, 5, 0.9, False, 2)),
)

_MARS_VARIANTS: Tuple[Tuple[_BladeSpec, ...], ...] = (
    ((-2, 5, -1.1, False, 0), (0, 8, 0.4, True, 2), (3, 5, 1.3, False, 1)),
    ((-3, 4, -1.3, False, 0), (-1, 7, -0.5, False, 1), (2, 6, 1.0, False, 2)),
    ((-1, 6, -0.4, True, 1), (2, 8, 1.2, False, 2)),
)

_SEAGRASS_VARIANTS: Tuple[Tuple[_BladeSpec, ...], ...] = (
    ((-3, 8, -1.1, False, 0), (-1, 11, -0.4, True, 1), (1, 12, 0.4, True, 2), (3, 7, 1.1, False, 0)),
    ((-2, 9, -0.8, True, 1), (0, 11, 0.2, True, 2), (3, 8, 1.0, False, 1)),
    ((-3, 7, -1.0, False, 0), (0, 10, -0.3, True, 1), (2, 12, 0.8, True, 2)),
)

_TUFTS = {
    "grass": _GRASS_VARIANTS,
    "sand": _SAND_VARIANTS,
    "stone": _STONE_VARIANTS,
    "mars": _MARS_VARIANTS,
    "seagrass": _SEAGRASS_VARIANTS,
}

# Tall kelp variant spec: (main_height, companion_offset, companion_height, leaf_stride)
_KelpSpec = Tuple[int, int, int, int]
_KELP_VARIANTS: Tuple[_KelpSpec, ...] = (
    (18, 3, 11, 3),
    (23, -3, 13, 3),
    (27, 3, 15, 4),
)

# Cache: (world, kind, variant, bend_step, wave_step) -> (surface, anchor_x, anchor_y)
_SPRITE_CACHE: Dict[Tuple[str, str, int, int, int], _SpriteEntry] = {}


# The sheets of plants/ by kind and world (the first is for all other worlds)
_SHEET_WORLDS = {
    "grass": ("sky", "lagoon", "desert", "mars", "cave", "deep"),
    "stone": ("sky", "cave"),
    "seagrass": ("lagoon", "deep"),
    "kelp": ("lagoon", "deep"),
}


def _tuft_sprite(world: str, kind: str, variant: int, bend_step: int, wave_step: int = 0) -> _SpriteEntry:
    """A tuft of grass, reeds, moss or seagrass, or a stalk of kelp, for one bend state."""
    worlds = _SHEET_WORLDS.get(kind)
    sheet = kind if worlds is None else f"{kind}-{world if world in worlds else worlds[0]}"
    cell = plants.CELLS[kind]
    if kind == "kelp":
        tall, index = _KELP_VARIANTS[variant][0], variant * KELP_WAVE_STEPS + wave_step
        scale, power = 0.42, 1.5
    else:
        tall, index = max(b[1] for b in _TUFTS[kind][variant]), variant
        scale, power = (0.56 if kind == "seagrass" else 0.62), 1.65
    reach = bend_step / BEND_HALF_STEPS * tall * scale
    img = plants.swayed(plants.art(sheet, kind, index), cell.ay, lambda up: reach * (up / tall) ** power)
    return (img, cell.ax, cell.ay)


def _sprig(variant: int, bend_step: int) -> _SpriteEntry:
    """What fills the jungle's moss between its big plants."""
    cell, tall = plants.CELLS["sprig"], plants.SPRIG_TALL[variant]
    reach = bend_step / BEND_HALF_STEPS * tall * 0.5
    img = plants.swayed(plants.art("sprig", "sprig", variant), cell.ay, lambda up: reach * (up / tall) ** 1.5)
    return (img, cell.ax, cell.ay)


def _lily(variant: int, bend_step: int) -> _SpriteEntry:
    """A water lily: it drifts to and fro on the pool and its flower nods."""
    cell = plants.CELLS["lily"]
    drift = bend_step / BEND_HALF_STEPS * 2.0
    img = plants.swayed(plants.art("lily", "lily", variant), cell.ay, lambda off: drift * (1 + 0.12 * off))
    return (img, cell.ax, cell.ay)


def foliage_sprite(
    world: str,
    kind: str,
    variant: int,
    bend_step: int,
    wave_step: int = 0,
) -> _SpriteEntry:
    """A plant's sprite in one bend state (made when it is first shown)."""
    step = max(-BEND_HALF_STEPS, min(BEND_HALF_STEPS, bend_step))
    wstep = (wave_step % KELP_WAVE_STEPS) if kind == "kelp" else 0
    key = (world, kind, variant, step, wstep)
    hit = _SPRITE_CACHE.get(key)
    if hit is not None:
        return hit

    if kind == "sprig":
        entry = _sprig(variant % len(plants.SPRIG_TALL), step)
    elif kind == "lily":
        entry = _lily(variant % plants.LILIES, step)
    elif kind == "vine":
        entry = plants.bake_vine(world, variant, step)
    elif kind == "ivy":
        entry = plants.bake_ivy(world, variant, step)
    elif kind == "bush":
        entry = plants.bake_bush(world, variant, step)
    elif kind == "sea":
        entry = plants.bake_sea(world, variant, step)
    elif kind == "kelp":
        entry = _tuft_sprite(world, kind, variant % len(_KELP_VARIANTS), step, wstep)
    else:
        entry = _tuft_sprite(world, kind, variant % len(_TUFTS[kind]), step)

    _SPRITE_CACHE[key] = entry
    return entry


# ---------------------------------------------------------------------------
# Foliage item & chunked reactive system
# ---------------------------------------------------------------------------


class _FoliageItem:
    __slots__ = (
        "tx",
        "ty",
        "kind",
        "variant",
        "wx",
        "wy",
        "ix",
        "iy",
        "top",
        "bot",
        "height",
        "underwater",
        "flow",
        "phase",
        "bend",
        "vel",
        "hang",
        "reach",
    )

    def __init__(
        self,
        tx: int,
        ty: int,
        kind: str,
        variant: int,
        wx: float,
        wy: float,
        height: int,
        underwater: bool,
        flow: int,
        phase: float,
        hang: bool = False,
        reach: float = 7.0,
    ) -> None:
        self.hang = hang  # hangs down from (wx, wy) instead of standing on it
        self.reach = reach  # half its width: how near a passer-by brushes it
        self.tx = tx
        self.ty = ty
        self.kind = kind
        self.variant = variant
        self.wx = wx
        self.wy = wy
        self.ix = round(wx)
        self.iy = round(wy) + 1
        self.top = wy if hang else wy - height
        self.bot = wy + height if hang else wy
        self.height = height
        self.underwater = underwater
        self.flow = flow
        self.phase = phase
        self.bend = 0.0
        self.vel = 0.0


def _is_solid(tilemap, tx: int, ty: int) -> bool:
    solid_type = getattr(tilemap, "solid_type", None)
    if solid_type is not None:
        return solid_type(tx, ty) is not None
    t = tilemap.tilemap.get(f"{tx};{ty}", {}).get("type")
    return t in PHYSICS_TILES


def _iter_projectiles(game) -> Iterable[dict]:
    projs = getattr(game, "projectiles", None)
    if projs is None:
        return ()
    if hasattr(projs, "__iter__"):
        return projs
    inner = getattr(projs, "projectiles", None)
    if inner is not None:
        return inner
    return ()


def _entity_box(entity) -> Optional[Tuple[float, float, float, float, float, float, float]]:
    """Return (x0, y0, x1, y1, cx, vx, vy) for a player/enemy, or None if unavailable."""
    rect_attr = getattr(entity, "rect", None)
    if callable(rect_attr):
        r = rect_attr()
        x0, y0, x1, y1 = float(r.left), float(r.top), float(r.right), float(r.bottom)
    elif isinstance(rect_attr, pygame.Rect):
        x0, y0 = float(rect_attr.left), float(rect_attr.top)
        x1, y1 = float(rect_attr.right), float(rect_attr.bottom)
    else:
        pos = getattr(entity, "pos", None)
        size = getattr(entity, "size", (8, 15))
        if pos is None:
            return None
        x0, y0 = float(pos[0]), float(pos[1])
        x1, y1 = x0 + float(size[0]), y0 + float(size[1])
    vel = getattr(entity, "velocity", (0.0, 0.0))
    vx = float(vel[0]) if vel else 0.0
    vy = float(vel[1]) if vel and len(vel) > 1 else 0.0
    return (x0, y0, x1, y1, (x0 + x1) * 0.5, vx, vy)


# Plants (scripts/plants.py): the ground they grow from, and how often (of 256)
_PLANT_GROUND = ("grass", "stone", "sand", "mars", "jungle")
# (under a ledge)
_VINE_SHARE = {"cave": 70, "sky": 46, "lagoon": 52, "deep": 52, "desert": 16, "mars": 34, "jungle": 120}
_VINE_CORNER = 70  # more where the ceiling meets a wall
# (out of a corner down a wall)
_IVY_SHARE = {"cave": 90, "sky": 80, "lagoon": 76, "deep": 60, "desert": 30, "mars": 50, "jungle": 150}
_SEA_WORLDS = ("lagoon", "deep")
_BUSH_SHARE = {"grass": 26, "stone": 40, "sand": 16, "mars": 22, "reef": 52}  # on open ground (corners: 150)


def _hanging_plants(items: List["_FoliageItem"], world: str, tx: int, ty: int, ts: int, air, solid, occupied) -> None:
    """The vine hanging under ground tile (tx, ty) and the ivy growing down its walls, if any."""
    phase = ((_tile_hash(tx, ty, 97) & 0xFF) / 256.0) * math.tau
    if air(tx, ty + 1):
        corner = solid(tx - 1, ty + 1) or solid(tx + 1, ty + 1)
        hv = _tile_hash(tx, ty, 137)
        if hv & 0xFF < _VINE_SHARE[world] + (_VINE_CORNER if corner else 0):
            free, deepest = 1, 7 if world == "jungle" else 3
            while free < deepest and air(tx, ty + 1 + free):
                free += 1
            choices = plants.vine_variants(free * ts - (10 if world == "jungle" else 6), world)
            if choices:
                v = choices[(hv >> 8) % len(choices)]
                wx = float(tx * ts + ts // 2 + ((hv >> 4) % 9) - 4)
                length = plants.vine_lengths(world)[v]
                items.append(
                    _FoliageItem(
                        tx, ty, "vine", v, wx, float((ty + 1) * ts), length + 3, False, FLOW_STILL, phase, True, 4.0
                    )
                )
    for side in (-1, 1):
        if not air(tx + side, ty):
            continue
        if occupied(tx, ty - 1) and not solid(tx + side, ty - 1):
            continue  # neither the lip of a ledge nor the corner under an overhang
        hi = _tile_hash(tx, ty, 139 + side)
        if hi & 0xFF >= _IVY_SHARE[world]:
            continue
        wall = 1
        while wall < 3 and solid(tx, ty + wall) and air(tx + side, ty + wall):
            wall += 1
        choices = plants.ivy_variants(wall * ts - 2)
        if not choices:
            continue
        v = choices[(hi >> 8) % len(choices)]
        wx = float((tx + 1) * ts if side > 0 else tx * ts - 1)
        length = plants.IVY_SPECS[v][0]
        items.append(
            _FoliageItem(
                tx, ty, "ivy", v * 2 + (side < 0), wx, float(ty * ts), length + 3, False, FLOW_STILL, phase, True, 5.0
            )
        )


# The jungle: big plants stand apart, one in every GROVE tiles at most, small ones and sprigs
# between them; neighbours are of the same two kinds, so that groves form
GROVE = 6


def _jungle_plant(tx: int, ty: int, ts: int, wx: float, phase: float, free, corner: bool) -> Optional["_FoliageItem"]:
    """What grows on the jungle's ground tile (tx, ty), if anything. `free(dx, rows)`: `rows`
    tiles of air over the ground `dx` tiles aside."""
    wy = float(ty * ts)
    column, seat = divmod(tx, GROVE)
    grove = _tile_hash(column, ty, 151)
    here = _tile_hash(tx, ty, 131)
    count = len(plants.BUSHES["jungle"])
    pick = (grove >> 4 if here & 256 else grove >> 9) % count
    size = -1
    if seat == grove % GROVE and here & 0xFF < 200 and all(free(dx, 3) for dx in (-1, 0, 1)):
        size = 2
    elif here & 0xFF < (150 if corner else 84):
        size = 1 if here & 0x600 and all(free(dx, 2) for dx in (-1, 0, 1)) else 0
    if size >= 0:
        variant = plants.bush_variant("jungle", pick, size)
        return _FoliageItem(
            tx, ty, "bush", variant, wx, wy, plants.bush_height("jungle", variant), False, FLOW_STILL, phase,
            reach=float(plants.bush_reach("jungle", variant)),
        )  # fmt: skip
    if here & 0xFF >= 236:
        return None
    variant = (here >> 8) % len(plants.SPRIG_TALL)
    return _FoliageItem(tx, ty, "sprig", variant, wx, wy, plants.SPRIG_TALL[variant], False, FLOW_STILL, phase)


def build_foliage_chunk(tilemap, world: str, cx: int, cy: int) -> List[_FoliageItem]:
    """The grass, reeds, moss and kelp growing on the ground tiles of 16x16-tile chunk (cx, cy).

    The rules of where foliage grows; scripts/decor.py asks them for its plan."""
    tm = tilemap.tilemap
    if hasattr(tilemap, "_ensure_spatial_cache"):
        tilemap._ensure_spatial_cache()
        grid = tilemap._tile_grid
        solid_tiles = tilemap._solid_tiles
    else:
        grid = None
        solid_tiles = None
    ts = tilemap.tile_size
    water = getattr(tilemap, "water", None) or {}

    x0, y0 = cx * CHUNK_TILES, cy * CHUNK_TILES
    items: List[_FoliageItem] = []

    def occupied(x: int, y: int) -> bool:
        return (x, y) in grid if grid is not None else f"{x};{y}" in tm

    def solid(x: int, y: int) -> bool:
        return (x, y) in solid_tiles if solid_tiles is not None else _is_solid(tilemap, x, y)

    def air(x: int, y: int) -> bool:
        return not occupied(x, y) and (x, y) not in water

    plants_here = world in _VINE_SHARE

    for ty in range(y0, y0 + CHUNK_TILES):
        for tx in range(x0, x0 + CHUNK_TILES):
            if solid_tiles is not None:
                tile = solid_tiles.get((tx, ty))
                if tile is None:
                    continue
                ttype = tile["type"]
            else:
                tile = tm.get(f"{tx};{ty}")
                if tile is None:
                    continue
                ttype = tile.get("type")
                if ttype not in PHYSICS_TILES:
                    continue

            if plants_here and (ttype in _PLANT_GROUND or (ttype in ("reef", "wreck") and world in _SEA_WORLDS)):
                # (in the sea worlds seaweed hangs into the water too)
                hang_air = (lambda x, y: not occupied(x, y)) if world in _SEA_WORLDS else air
                _hanging_plants(items, world, tx, ty, ts, hang_air, solid, occupied)

            if occupied(tx, ty - 1):
                continue

            # (the deep sea is under water everywhere: its dry ground too is sea floor)
            above_water = (tx, ty - 1) in water or world == "deep"
            h = _tile_hash(tx, ty, 53)
            roll = h & 0xFF
            sub = (h >> 8) & 0xFF
            jitter = (sub % 5) - 2  # -2..+2 px horizontal variation
            wx = float(tx * ts + ts // 2 + jitter)
            wy = float(ty * ts)
            phase = ((_tile_hash(tx, ty, 89) & 0xFF) / 256.0) * math.tau

            if above_water:
                # Underwater kelp & sea-grass on submerged solid ground
                if ttype not in ("reef", "stone", "sand", "wreck", "grass", "jungle"):
                    continue
                threshold = 210 if ttype == "reef" else 150  # ~82% reef, ~59% others
                if roll >= threshold:
                    continue

                flow = int(water.get((tx, ty - 1), FLOW_STILL))
                # Tall kelp only when at least 2 open water cells sit above the anchor
                can_tall = ((tx, ty - 2) in water or world == "deep") and not occupied(tx, ty - 2)
                pick = (sub >> 2) % 16
                if pick >= 8 and world != "jungle":  # coral fans, anemones, tube sponges, sea lettuce
                    size = (sub >> 6) % plants.SEA_SIZES if can_tall else (sub >> 6) % 2
                    variant = plants.sea_variant(pick + (sub >> 8), size)
                    reach = 4.0 + 2.0 * size
                    items.append(_FoliageItem(tx, ty, "sea", variant, wx, wy, 26, True, flow, phase, reach=reach))
                elif can_tall and pick < 5:
                    variant = (sub >> 2) % len(_KELP_VARIANTS)
                    height = _KELP_VARIANTS[variant][0]
                    items.append(_FoliageItem(tx, ty, "kelp", variant, wx, wy, height, True, flow, phase))
                else:
                    variant = (sub >> 2) % len(_SEAGRASS_VARIANTS)
                    height = max(b[1] for b in _SEAGRASS_VARIANTS[variant])
                    items.append(_FoliageItem(tx, ty, "seagrass", variant, wx, wy, height, True, flow, phase))
            else:
                if world == "jungle" and ttype in _PLANT_GROUND:

                    def free(dx: int, rows: int, x: int = tx, y: int = ty) -> bool:
                        # (no leaf hangs over spikes: whatever stands in the way takes the room)
                        return all(not occupied(x + dx, y - k) or solid(x + dx, y - k) for k in range(1, rows + 1))

                    corner = solid(tx - 1, ty - 1) or solid(tx + 1, ty - 1)
                    plant = _jungle_plant(tx, ty, ts, wx, phase, free, corner)
                    if plant is not None:
                        items.append(plant)
                    continue
                # Dry open-air surface foliage: a bush (mostly where a wall rises beside), else grass
                if plants_here and (ttype in _PLANT_GROUND or ttype == "reef"):
                    corner = solid(tx - 1, ty - 1) or solid(tx + 1, ty - 1)
                    hb = _tile_hash(tx, ty, 131)
                    share = 150 if corner else _BUSH_SHARE.get(ttype, 24)
                    if hb & 0xFF < share:
                        size = (1 + (hb >> 8) % 2) if corner else (hb >> 8) % 2
                        if not air(tx, ty - 2):
                            size = 0
                        variant = plants.bush_variant(world, hb >> 10, size)
                        reach = float(plants.bush_reach(world, variant))
                        items.append(
                            _FoliageItem(tx, ty, "bush", variant, wx, wy, 26, False, FLOW_STILL, phase, reach=reach)
                        )
                        continue
                if ttype == "grass" or (ttype == "reef" and world == "lagoon"):  # (the lagoon's reef: its beach)
                    if roll >= (156 if ttype == "grass" else 170):  # ~61% lush coverage, ~66% on the beach
                        continue
                    variant = sub % len(_GRASS_VARIANTS)
                    height = max(b[1] for b in _GRASS_VARIANTS[variant])
                    items.append(_FoliageItem(tx, ty, "grass", variant, wx, wy, height, False, FLOW_STILL, phase))
                elif ttype == "sand":
                    if roll >= 56:  # ~22% sparse desert grass
                        continue
                    variant = sub % len(_SAND_VARIANTS)
                    height = max(b[1] for b in _SAND_VARIANTS[variant])
                    items.append(_FoliageItem(tx, ty, "sand", variant, wx, wy, height, False, FLOW_STILL, phase))
                elif ttype == "stone" and world in ("sky", "cave"):
                    if roll >= (88 if world == "cave" else 64):  # ~34% cave, ~25% sky moss/fern wisps
                        continue
                    variant = sub % len(_STONE_VARIANTS)
                    height = max(b[1] for b in _STONE_VARIANTS[variant])
                    items.append(_FoliageItem(tx, ty, "stone", variant, wx, wy, height, False, FLOW_STILL, phase))
                elif ttype == "mars":
                    if roll >= 51:  # ~20% alien tendrils
                        continue
                    variant = sub % len(_MARS_VARIANTS)
                    height = max(b[1] for b in _MARS_VARIANTS[variant])
                    items.append(_FoliageItem(tx, ty, "mars", variant, wx, wy, height, False, FLOW_STILL, phase))

    if world == "jungle" and water:
        items.extend(_lilies(water, x0, y0, ts, air))
    return items


def _lilies(water: dict, x0: int, y0: int, ts: int, air) -> List["_FoliageItem"]:
    """Water lilies on the open surface of the jungle's pools, off its shores."""
    out = []
    for ty in range(y0, y0 + CHUNK_TILES):
        for tx in range(x0, x0 + CHUNK_TILES):
            if (tx, ty) not in water or not air(tx, ty - 1):
                continue
            if any((tx + dx, ty) not in water or not air(tx + dx, ty - 1) for dx in (-1, 1)):
                continue
            h = _tile_hash(tx, ty, 163)
            if h & 0xFF >= 104 or _tile_hash(tx - 1, ty, 163) & 0xFF < 104:
                continue
            phase = ((_tile_hash(tx, ty, 89) & 0xFF) / 256.0) * math.tau
            wx = float(tx * ts + ts // 2 + (h >> 8) % 7 - 3)
            out.append(
                _FoliageItem(
                    tx, ty, "lily", (h >> 9) % plants.LILIES, wx, float(ty * ts), 14, False, FLOW_STILL, phase,
                    reach=11.0,
                )
            )  # fmt: skip
    return out


class FoliageSystem:
    """Chunked reactive grass & underwater kelp system for one tilemap.

    Purely visual: builds chunks lazily via deterministic tile hashes,
    updates spring physics only for visible chunks, and renders pre-baked
    sprites in a single ``fblits`` batch.
    """

    def __init__(self, tilemap, world: str = "sky") -> None:
        self.tilemap = tilemap
        self.world = world
        self.tile_count = len(tilemap.tilemap)
        self.water_count = len(getattr(tilemap, "water", None) or ())
        self._tilemap_id = id(tilemap.tilemap)
        self._spatial_version = getattr(tilemap, "_spatial_version", 0)
        self._chunks: Dict[Tuple[int, int], List[_FoliageItem]] = {}
        self._phase: float = 0.0

    def stale(self, tilemap, world: str) -> bool:
        """True if the tilemap, world or water layout has changed."""
        return (
            tilemap is not self.tilemap
            or world != self.world
            or id(tilemap.tilemap) != self._tilemap_id
            or getattr(tilemap, "_spatial_version", 0) != self._spatial_version
            or len(tilemap.tilemap) != self.tile_count
            or len(getattr(tilemap, "water", None) or ()) != self.water_count
        )

    def _get_chunk(self, cx: int, cy: int) -> List[_FoliageItem]:
        key = (cx, cy)
        chunk = self._chunks.get(key)
        if chunk is None:
            chunk = self._build_chunk(cx, cy)
            self._chunks[key] = chunk
        return chunk

    def _build_chunk(self, cx: int, cy: int) -> List[_FoliageItem]:
        from scripts.decor import plan_for

        return plan_for(self.tilemap, self.world).foliage(cx, cy)

    def visible_items(self, scroll: Tuple[float, float], margin: int = RENDER_MARGIN) -> List[_FoliageItem]:
        """Return all foliage items inside the view box expanded by ``margin``."""
        ts = self.tilemap.tile_size
        chunk_px = CHUNK_TILES * ts
        x0 = scroll[0] - margin
        y0 = scroll[1] - margin
        x1 = scroll[0] + VIEW_W + margin
        y1 = scroll[1] + VIEW_H + margin
        cx0 = math.floor(x0 / chunk_px)
        cx1 = math.floor(x1 / chunk_px)
        cy0 = math.floor(y0 / chunk_px)
        cy1 = math.floor(y1 / chunk_px)

        out: List[_FoliageItem] = []
        for cy in range(cy0, cy1 + 1):
            for cx in range(cx0, cx1 + 1):
                for item in self._get_chunk(cx, cy):
                    top = item.wy if item.hang else item.wy - item.height
                    if x0 <= item.wx <= x1 and top <= y1 and top + item.height >= y0:
                        out.append(item)
        return out

    def update(self, game) -> None:
        """Advance wind/current sway and entity spring interactions for visible chunks."""
        self._phase += 0.055
        phase = self._phase
        scroll = getattr(game, "scroll", (0.0, 0.0))
        sx, sy = float(scroll[0]), float(scroll[1])

        ts = self.tilemap.tile_size
        chunk_px = CHUNK_TILES * ts
        x0 = sx - UPDATE_MARGIN
        y0 = sy - UPDATE_MARGIN
        x1 = sx + VIEW_W + UPDATE_MARGIN
        y1 = sy + VIEW_H + UPDATE_MARGIN

        # Collect active movers within view + margin (read-only)
        # Tuple: (ex0, ey0, ex1, ey1, ecx, vx, vy, strength_scale)
        movers: List[Tuple[float, float, float, float, float, float, float, float]] = []

        for player in getattr(game, "players", None) or ():
            if getattr(player, "lives", 1) <= 0 or not getattr(player, "alive", True):
                continue
            box = _entity_box(player)
            if box is not None and box[2] >= x0 and box[0] <= x1 and box[3] >= y0 and box[1] <= y1:
                movers.append((*box, 1.0))

        ex_min, ex_max = x0 - 24.0, x1 + 24.0
        ey_min, ey_max = y0 - 24.0, y1 + 24.0
        for enemy in getattr(game, "enemies", None) or ():
            if not getattr(enemy, "alive", True):
                continue
            epos = getattr(enemy, "pos", None)
            if epos is not None and not (ex_min <= epos[0] <= ex_max and ey_min <= epos[1] <= ey_max):
                continue
            box = _entity_box(enemy)
            if box is not None and box[2] >= x0 and box[0] <= x1 and box[3] >= y0 and box[1] <= y1:
                movers.append((*box, 0.85))

        for proj in _iter_projectiles(game):
            pos = proj.get("pos") if isinstance(proj, dict) else getattr(proj, "pos", None)
            vel = proj.get("vel") if isinstance(proj, dict) else getattr(proj, "vel", (0.0, 0.0))
            if pos is None:
                continue
            px, py = float(pos[0]), float(pos[1])
            if x0 <= px <= x1 and y0 <= py <= y1:
                vx = float(vel[0]) if vel else 0.0
                vy = float(vel[1]) if vel and len(vel) > 1 else 0.0
                movers.append((px - 3.0, py - 3.0, px + 3.0, py + 3.0, px, vx, vy, 0.45))

        wind_amp = _WIND_STRENGTH.get(self.world, 0.22)
        cx0 = math.floor(x0 / chunk_px)
        cx1 = math.floor(x1 / chunk_px)
        cy0 = math.floor(y0 / chunk_px)
        cy1 = math.floor(y1 / chunk_px)

        sin = math.sin
        pi = math.pi
        phase_092 = phase * 0.92
        phase_185 = phase * 1.85
        phase_072 = phase * 0.72
        phase_052 = phase * 0.52
        get_chunk = self._get_chunk
        has_movers = bool(movers)

        for cy in range(cy0, cy1 + 1):
            for cx in range(cx0, cx1 + 1):
                chunk = get_chunk(cx, cy)
                if not chunk:
                    continue
                for item in chunk:
                    wx = item.wx
                    wy = item.wy
                    h = item.height

                    # 1. Ambient wind / underwater current target
                    if item.underwater:
                        flow = item.flow
                        if flow == FLOW_RIGHT:
                            bias = 0.56
                        elif flow == FLOW_LEFT:
                            bias = -0.56
                        elif flow == FLOW_DOWN:
                            bias = 0.24 if item.phase < pi else -0.24
                        else:
                            bias = 0.0
                        undul = 0.22 * sin((phase_072 if flow == FLOW_UP else phase_052) - wx * 0.014 + item.phase)
                        target = bias + undul
                        if target > 0.92:
                            target = 0.92
                        elif target < -0.92:
                            target = -0.92
                        stiffness = 0.065
                        damping = 0.18
                        fluid_scale = 0.72
                    else:
                        iphase = item.phase
                        target = wind_amp * (
                            0.72 * sin(phase_092 - wx * 0.018 + iphase * 0.3)
                            + 0.28 * sin(phase_185 - wx * 0.043 + iphase)
                        )
                        kind = item.kind
                        if kind == "vine":  # a pendulum: slow, swinging long after a touch
                            stiffness, damping, fluid_scale = 0.05, 0.06, 1.3
                        elif kind == "ivy":  # held by the wall
                            target *= 0.6
                            stiffness, damping, fluid_scale = 0.16, 0.24, 0.6
                        elif kind == "lily":  # it gives way and comes to rest slowly
                            stiffness, damping, fluid_scale = 0.03, 0.09, 1.0
                        elif kind == "bush":  # stiff, rustles
                            target *= 0.5
                            stiffness, damping, fluid_scale = 0.18, 0.2, 0.8
                        else:
                            stiffness = 0.14
                            damping = 0.22
                            fluid_scale = 1.0

                    # 2. Entity overlap / brush impulses
                    vel = item.vel
                    if has_movers:
                        reach = item.reach
                        ix0 = wx - reach
                        ix1 = wx + reach
                        if item.hang:
                            iy0 = wy - 2.0
                            iy1 = wy + h + 2.0
                        else:
                            iy0 = wy - h - 2.0
                            iy1 = wy + 2.0
                        for ex0, ey0, ex1, ey1, ecx, vx, vy, scale in movers:
                            if ex1 >= ix0 and ex0 <= ix1 and ey1 >= iy0 and ey0 <= iy1:
                                if vx >= 0.35 or vx <= -0.35:
                                    impulse = vx * 0.14 * scale * fluid_scale
                                else:
                                    # Part away from entity center on landing/stomp/vertical pass
                                    sign = 1.0 if wx >= ecx else -1.0
                                    avy = vy if vy >= 0.0 else -vy
                                    av_term = avy * 0.075
                                    if av_term > 0.24:
                                        av_term = 0.24
                                    impulse = sign * (0.07 + av_term) * scale * fluid_scale
                                if impulse > 0.38:
                                    impulse = 0.38
                                elif impulse < -0.38:
                                    impulse = -0.38
                                vel += impulse

                    # 3. Spring-damper integration
                    vel = vel + (target - item.bend) * stiffness - vel * damping
                    if vel > 0.45:
                        vel = 0.45
                    elif vel < -0.45:
                        vel = -0.45
                    bend = item.bend + vel
                    if bend > 1.0:
                        bend = 1.0
                        vel *= -0.25
                    elif bend < -1.0:
                        bend = -1.0
                        vel *= -0.25
                    item.bend = bend
                    item.vel = vel

    def render(self, surf: pygame.Surface, offset: Tuple[int, int]) -> None:
        """Draw all visible foliage onto ``surf`` in a single ``fblits`` pass."""
        ox, oy = int(offset[0]), int(offset[1])
        sw, sh = surf.get_size()
        ts = self.tilemap.tile_size
        chunk_px = CHUNK_TILES * ts

        x0 = ox - RENDER_MARGIN
        y0 = oy - RENDER_MARGIN
        x1 = ox + sw + RENDER_MARGIN
        y1 = oy + sh + RENDER_MARGIN

        cx0 = math.floor(x0 / chunk_px)
        cx1 = math.floor(x1 / chunk_px)
        cy0 = math.floor(y0 / chunk_px)
        cy1 = math.floor(y1 / chunk_px)

        world = self.world
        phase_kelp = self._phase * 0.55
        kelp_scale = KELP_WAVE_STEPS / math.tau
        half_steps = BEND_HALF_STEPS
        cache_get = _SPRITE_CACHE.get
        get_chunk = self._get_chunk
        draw: List[Tuple[pygame.Surface, Tuple[int, int]]] = []
        append = draw.append

        for cy in range(cy0, cy1 + 1):
            for cx in range(cx0, cx1 + 1):
                chunk = get_chunk(cx, cy)
                if not chunk:
                    continue
                for item in chunk:
                    wx = item.wx
                    if wx < x0 or wx > x1 or item.top > y1 or item.bot < y0:
                        continue
                    step = round(item.bend * half_steps)
                    if step > half_steps:
                        step = half_steps
                    elif step < -half_steps:
                        step = -half_steps
                    kind = item.kind
                    if kind == "kelp":
                        wave_step = int((phase_kelp + item.phase) * kelp_scale) % KELP_WAVE_STEPS
                    else:
                        wave_step = 0
                    entry = cache_get((world, kind, item.variant, step, wave_step))
                    if entry is None:
                        entry = foliage_sprite(world, kind, item.variant, step, wave_step)
                    img, ax, ay = entry
                    # Sink bottom row 1 px into the ground edge (matches scripts/dressing.py)
                    append((img, (item.ix - ox - ax, item.iy - oy - ay)))

        if draw:
            surf.fblits(draw)


__all__ = ["FoliageSystem", "foliage_sprite", "CHUNK_TILES", "BEND_STEPS"]
