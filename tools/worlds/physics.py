"""Exact, fast replica of the player's movement physics.

Mirrors `PhysicsEntity.update` + `Player.update` / `jump` / `dash` in
scripts/entities.py operation for operation (same float arithmetic, same
pygame.Rect truncation, same collision order), without particles,
animations or audio. `tools/worlds/check_physics.py` verifies it frame by
frame against the real `Player` on real maps.

Only movement matters here: enemies and projectiles never push the player,
so the trajectory depends on the inputs alone.

The level is a `Terrain`: the set of solid tiles, carrying the level's
water layer ({(tx, ty): flow}, see scripts/water.py) and its spikes
({(tx, ty): [deadly box (x, y, w, h) in px]}, see scripts/hazards.py) along.
Crumbling blocks and flame jet nozzles are solid tiles here, springs throw the
player as in the game (`Things`).

State is an immutable tuple so the route planner can hash and branch it:
    (x, y, vx, vy, air_time, jumps, wall_slide, dashing, flip, last_m,
     breath, swim_cooldown, kick_side, kick_y)

A level without anything that moves is time-blind: a crumbling block never falls and a
flame never burns, so a route over them is checked afterwards (tools/worlds/hazard_check.py).
With a moving platform or a saw in it (`Terrain.moves`) the state has one number more, the
level's clock: platforms carry the player, saws and flames kill him at their time. Only the
crumbling blocks never fall there either. Start such a state with `spawn_state(x, y, solids)`.

`update`, `jump` and `press_dash` are the physics. They run compiled (tools/worlds/compiled.py),
so they read the level as arrays (`Ground`). `step`, `press_jump` and `apply_frame` are the same
for Python code with a Terrain at hand.
"""

from __future__ import annotations

import math
from typing import NamedTuple

import numpy as np

from scripts.constants import (
    AIR_TIME_FATAL,
    FALL_KILL_DEPTH,
    BREATH_FRAMES,
    DASH_DECEL_TRIGGER_FRAME,
    DASH_DURATION_FRAMES,
    DASH_MIN_ACTIVE_ABS,
    DASH_SPEED,
    GRAVITY_ACCEL,
    HORIZONTAL_FRICTION,
    JUMP_VELOCITY,
    MAX_FALL_SPEED,
    SWIM_STROKE_COOLDOWN,
    SWIM_STROKE_VELOCITY,
    WALL_JUMP_HORIZONTAL_VEL,
    WALL_SLIDE_MAX_SPEED,
    WATER_CURRENTS,
    WATER_DASH_SPEED,
    WATER_DRAG,
    WATER_GRAVITY,
    WATER_MAX_SINK,
    WATER_MOVE_SCALE,
)
from scripts.hazards import (
    FLAMEJET,
    MOVING_PLATFORM,
    SAWBLADE,
    SPIKES,
    SPRING,
    FlameJet,
    MovingPlatform,
    Sawblade,
    SpringPad,
    flame_box,
    flame_cells,
    spike_box,
    spring_box,
)
from scripts.tilemap import NEIGHBOR_OFFSET, PHYSICS_TILES
from scripts.wall_kick import kick
from tools.worlds.compiled import compiled, compiled_reader

TS = 16
PW, PH = 8, 15  # player hitbox

X, Y, VX, VY, AIR, JUMPS, WALL, DASH, FLIP, LASTM, BREATH, SWIM, KICK_SIDE, KICK_Y = range(14)
CLOCK = 14  # ticks since the level was loaded; only in the states of a level that moves

_DRY: dict = {}


class Deck:
    """A moving platform: where its top left is at every tick of its period."""

    def __init__(self, plat: MovingPlatform):
        self.w = plat.w_px
        self.period = plat.period
        self.path = [plat.pos_at(t) for t in range(plat.period)]
        self.x0, self.x1 = plat.min_x, plat.max_x
        self.y0, self.y1 = plat.min_y, plat.max_y


class Things:
    """What a level has besides rock, water and spikes that moves the player or moves
    itself: springs, moving platforms, saws, and the flames for a level with a clock."""

    def __init__(self, tiles, is_solid):
        self.springs: dict = {}  # tile -> [(its box, SpringPad)]
        self.decks: list = []
        self.saws: list = []
        self.jets: list = []  # (FlameJet, its deadly boxes)
        found = sorted(
            (t for t in tiles if t["type"] in (SPRING, MOVING_PLATFORM, SAWBLADE, FLAMEJET)),
            key=lambda t: t["type"] != SPRING,
        )
        self.key = repr([sorted((k, str(v)) for k, v in t.items()) for t in found])  # for the caches
        for t in found:
            x, y = t["pos"]
            if t["type"] == SPRING:
                self.springs.setdefault((int(x), int(y)), []).append(
                    (spring_box(int(x), int(y), t.get("variant", 0), TS), SpringPad(t, TS))
                )
            elif t["type"] == MOVING_PLATFORM:
                self.decks.append(Deck(MovingPlatform(t, TS)))
            elif t["type"] == SAWBLADE:
                self.saws.append(Sawblade(t, TS))
            else:
                jet = FlameJet(t, flame_cells(x, y, t.get("variant", 0), is_solid), TS)
                self.jets.append((jet, [flame_box(c, jet.facing, TS) for c in jet.cells]))

        boxes = [(d.x0, d.y0, d.x1, d.y1) for d in self.decks]
        boxes += [(s.min_x, s.min_y, s.max_x, s.max_y) for s in self.saws]
        for _jet, flames in self.jets if boxes else ():
            boxes += [(x, y, x + w, y + h) for x, y, w, h in flames]
        self.boxes = boxes  # px, where something moves at some time

    @property
    def moves(self) -> bool:
        return bool(self.decks or self.saws)


class Terrain(set):
    """Solid tiles {(tx, ty)} of a level, with its water layer as `.water`, its
    spikes as `.lethal`, its springs, platforms and saws as `.things` and the line a
    fall ends at as `.kill_y` (Tilemap.kill_line)."""

    def __init__(self, solids=(), water=None, lethal=None, things=None):
        super().__init__(solids)
        self.water = water or _DRY
        self.things: Things | None = things or getattr(solids, "things", None)
        self.springs = (self.things.springs if self.things else None) or None
        self.moves = bool(self.things and self.things.moves)
        if lethal is None:
            lethal = getattr(solids, "lethal", None)
        self.lethal = lethal or _DRY
        self.kill_y = (max(ty for _, ty in self) + FALL_KILL_DEPTH) * TS if self else None
        self._ground: Ground | None = None  # (ground_of)

    def __getstate__(self):
        state = self.__dict__.copy()
        state["_ground"] = None
        return state

    def add(self, elem):
        super().add(elem)
        self._ground = None

    def remove(self, elem):
        super().remove(elem)
        self._ground = None

    def discard(self, elem):
        super().discard(elem)
        self._ground = None

    def update(self, *others):
        super().update(*others)
        self._ground = None

    def clear(self):
        super().clear()
        self._ground = None


def lethal_from_tiles(tiles) -> dict:
    """{(tx, ty): [deadly boxes]} of the spikes among `tiles` (dicts with type,
    variant, pos), as scripts/hazards.py places them."""
    lethal: dict = {}
    for t in tiles:
        if t["type"] == SPIKES:
            tx, ty = t["pos"]
            lethal.setdefault((tx, ty), []).append(spike_box(tx, ty, t.get("variant", 0), TS))
    return lethal


def solids_from_map(tilemap: dict, water_rows=None) -> Terrain:
    """Terrain of a map: every physics tile of its `tilemap` dict, its spikes
    and its water layer from the map's `water` runs."""
    from scripts.water import water_from_rows

    solids = [(t["pos"][0], t["pos"][1]) for t in tilemap.values() if t["type"] in PHYSICS_TILES]
    return terrain_of(solids, water_from_rows(water_rows or []), tilemap.values())


def terrain_of(solids, water: dict, tiles) -> Terrain:
    """The terrain of `solids` and `water` with what the other `tiles` do to a player."""
    rock = set(map(tuple, solids))
    things = Things(tiles, lambda x, y: (x, y) in rock)
    return Terrain(rock, water, lethal_from_tiles(tiles), things if things.springs or things.moves else None)


def terrain_from_map(map_data: dict) -> Terrain:
    return solids_from_map(map_data["tilemap"], map_data.get("water"))


def spawn_state(px: float, py: float, solids=None) -> tuple:
    """State of a freshly spawned player (Player.__init__ defaults), with the clock at 0 if
    something moves in `solids`."""
    s = (px, py, 0, 0, 0, 1, False, 0, False, 0, BREATH_FRAMES, 0, 0, 0)
    return (*s, 0) if getattr(solids, "moves", False) else s


# --- a level as arrays ------------------------------------------------------------


class Ground(NamedTuple):
    """A Terrain as the compiled functions read it."""

    x0: int
    y0: int
    w: int
    h: int
    kill_y: float
    wet: bool
    moves: bool
    tiles: np.ndarray  # row by row from tile x0, y0 on, and one more for everything outside
    spikes: np.ndarray  # those of tile i start at tiles[i]["spikes"] and end where the next one's start
    springs: np.ndarray  # (as the spikes)
    movers: np.ndarray  # platforms, saws and flames, each with the box it comes to at some time
    clockwork: np.ndarray  # where a mover is at each tick of its period (or if it burns), from its "first" row on


class Pad(NamedTuple):
    """What SpringPad.launch reads of a spring."""

    facing: int
    power: float
    has_custom_power: bool


NO_WATER = -1
DECK, SAW, FLAME = range(3)
_BOX = [(name, "f8") for name in ("x0", "y0", "x1", "y1")]
_TILE = [("rock", "?"), ("water", "i1"), ("spikes", "i4"), ("springs", "i4")]
_SPRING = [*_BOX, ("facing", "i8"), ("power", "f8"), ("custom", "?")]
_MOVER = [*_BOX, ("kind", "i8"), ("w", "i8"), ("radius", "f8"), ("period", "i8"), ("first", "i8")]


def _corners(box: tuple) -> tuple:
    x, y, w, h = box
    return x, y, x + w, y + h


def ground_of(solids) -> Ground:
    """`solids` as arrays, kept with a Terrain until its tiles change."""
    kept = getattr(solids, "_ground", None)
    if kept is not None:
        return kept
    water, lethal = getattr(solids, "water", _DRY), getattr(solids, "lethal", _DRY)
    things, springs = getattr(solids, "things", None), getattr(solids, "springs", None) or _DRY
    kill_y, moves = getattr(solids, "kill_y", None), getattr(solids, "moves", False)
    spots = [*solids, *water, *lethal, *springs] or [(0, 0)]
    x0, y0 = min(x for x, _ in spots), min(y for _, y in spots)
    w, h = max(x for x, _ in spots) + 1 - x0, max(y for _, y in spots) + 1 - y0

    def at(tile: tuple) -> int:
        return (tile[1] - y0) * w + tile[0] - x0

    tiles = np.zeros(w * h + 2, _TILE)
    tiles["water"] = NO_WATER
    for tile in solids:
        tiles[at(tile)]["rock"] = True
    for tile, flow in water.items():
        tiles[at(tile)]["water"] = flow

    def by_tile(name: str, layout: list, found: dict) -> np.ndarray:
        """The rows of `found` ({tile: [row]}) in the order of the tiles."""
        for tile, some in found.items():
            tiles[at(tile) + 1][name] = len(some)
        tiles[name] = np.cumsum(tiles[name])
        return np.array([row for tile in sorted(found, key=at) for row in found[tile]], layout)

    spikes = {tile: [_corners(box) for box in boxes] for tile, boxes in lethal.items()}
    pads = {
        tile: [(*_corners(box), pad.facing, pad.power, pad.has_custom_power) for box, pad in found]
        for tile, found in springs.items()
    }
    movers: list = []
    clockwork: list = []
    if moves:
        for deck in things.decks:
            movers.append((deck.x0, deck.y0, deck.x1, deck.y1, DECK, deck.w, 0, deck.period, len(clockwork)))
            clockwork += deck.path
        for saw in things.saws:
            box = (saw.min_x, saw.min_y, saw.max_x, saw.max_y)
            movers.append((*box, SAW, 0, saw.radius, saw.period, len(clockwork)))
            clockwork += [saw.center_at(t) for t in range(saw.period)]
        for jet, boxes in things.jets:
            movers += [(*_corners(box), FLAME, 0, 0, jet.period, len(clockwork)) for box in boxes]
            clockwork += [(jet.burning(t), 0) for t in range(jet.period)]
    ground = Ground(
        *(x0, y0, w, h, math.inf if kill_y is None else float(kill_y), bool(water), moves, tiles),
        by_tile("spikes", _BOX, spikes),
        by_tile("springs", _SPRING, pads),
        np.array(movers, _MOVER),
        np.array(clockwork, np.float64).reshape(-1, 2),
    )
    if isinstance(solids, Terrain):
        solids._ground = ground
    return ground


# --- the physics (compiled, on a Ground; the state always has its clock) ----------------

_NEIGHBORS = np.array(NEIGHBOR_OFFSET)
_CURRENTS = tuple((float(x), float(y)) for _flow, (x, y) in sorted(WATER_CURRENTS.items()))
_kick = compiled(kick)
_launch = compiled(SpringPad.launch)
NEAR = 24  # px from a platform's track beyond which a frame cannot touch it


@compiled_reader
def tile(ground: Ground, tx: int, ty: int) -> int:
    """Where tile tx, ty is in the grids."""
    i, j = tx - ground.x0, ty - ground.y0
    return j * ground.w + i if 0 <= i < ground.w and 0 <= j < ground.h else ground.w * ground.h


@compiled_reader
def _overlap(rx: int, ry: int, x0: float, y0: float, x1: float, y1: float) -> bool:
    """The hitbox at rx, ry overlaps the box."""
    return rx < x1 and x0 < rx + PW and ry < y1 and y0 < ry + PH


@compiled_reader
def swims(x: float, y: float, ground: Ground) -> tuple:
    """(flow at the hitbox center or NO_WATER, eyes under water) for a player at x, y,
    as PhysicsEntity.water_flow and Player.head_in_water read it."""
    if not ground.wet:
        return NO_WATER, False
    tx, ry, tiles = (int(x) + PW // 2) // TS, int(y), ground.tiles
    flow = int(tiles[tile(ground, tx, (ry + PH // 2) // TS)]["water"])
    return flow, tiles[tile(ground, tx, (ry + 2) // TS)]["water"] != NO_WATER


@compiled_reader
def can_jump_at(s: tuple, ground: Ground) -> bool:
    flow, head_wet = swims(s[X], s[Y], ground)
    if flow != NO_WATER and (head_wet or not s[JUMPS]):
        return s[SWIM] == 0
    if s[WALL]:
        return s[LASTM] < 0 if s[FLIP] else s[LASTM] > 0
    return s[JUMPS] > 0


@compiled_reader
def jump(s: tuple, ground: Ground) -> tuple:
    """Player.jump() (no grapple, no moon boots). Returns the new state."""
    if not can_jump_at(s, ground):
        return s
    x, y, vx, vy, air, jumps, wall, dashing, flip, lastm, breath, swim, kick_side, kick_y, clock = s
    flow, head_wet = swims(x, y, ground)
    if flow != NO_WATER and (head_wet or not jumps):
        vy, swim = float(SWIM_STROKE_VELOCITY), SWIM_STROKE_COOLDOWN
    elif wall:
        vy, kick_y = _kick(y, vy, kick_side, kick_y)
        vx = float(WALL_JUMP_HORIZONTAL_VEL if flip else -WALL_JUMP_HORIZONTAL_VEL)
        air, jumps, kick_side = 5, max(0, jumps - 1), -1 if flip else 1
    else:
        vy, air, jumps = float(JUMP_VELOCITY), 5, jumps - 1
    return x, y, vx, vy, air, jumps, wall, dashing, flip, lastm, breath, swim, kick_side, kick_y, clock


@compiled_reader
def press_dash(s: tuple) -> tuple:
    if s[DASH]:
        return s
    return s[:DASH] + (-DASH_DURATION_FRAMES if s[FLIP] else DASH_DURATION_FRAMES,) + s[FLIP:]


@compiled_reader
def _moved(x: float, y: float, dx: float, dy: float, ground: Ground) -> tuple:
    """(x, y, hit something): moved by dx or by dy, out of the rock again (Tilemap.physics_rects_around)."""
    x, y = x + dx, y + dy
    rx, ry, hit = int(x), int(y), False
    tx, ty = math.floor(x / TS), math.floor(y / TS)  # (faster than //)
    for k in range(len(_NEIGHBORS)):
        nx, ny = tx + _NEIGHBORS[k, 0], ty + _NEIGHBORS[k, 1]
        if ground.tiles[tile(ground, nx, ny)]["rock"]:
            bx, by = nx * TS, ny * TS
            if _overlap(rx, ry, bx, by, bx + TS, by + TS):
                hit = True
                if dx:
                    rx = bx - PW if dx > 0 else bx + TS
                    x = float(rx)
                else:
                    ry = by - PH if dy > 0 else by + TS
                    y = float(ry)
    return x, y, hit


@compiled_reader
def _comes_near(mover, x: float, y: float, reach: float) -> bool:
    """It comes within `reach` px of a player at x, y at some time."""
    return _overlap(x, y, mover["x0"] - reach, mover["y0"] - reach, mover["x1"] + reach, mover["y1"] + reach)


@compiled_reader
def near_moving(x: float, y: float, reach: float, ground: Ground) -> bool:
    for mover in ground.movers:
        if _comes_near(mover, x, y, reach):
            return True
    return False


@compiled_reader
def _at_tick(mover, tick: int, ground: Ground) -> tuple:
    """Where a platform or a saw is at a tick, or if a flame burns."""
    row = mover["first"] + tick % mover["period"]
    return ground.clockwork[row, 0], ground.clockwork[row, 1]


@compiled_reader
def _carried(s: tuple, ground: Ground) -> tuple:
    """(x, y) after the platforms moved and took along who stands on them (HazardSystem.step_platforms),
    as far as the rock lets."""
    x, y, t = s[X], s[Y], s[CLOCK]
    rx, foot = int(x), int(y) + PH
    if s[VY] < 0:
        return x, y
    for deck in ground.movers:
        if deck["kind"] != DECK or not _comes_near(deck, x, y, NEAR):
            continue
        ax, ay = _at_tick(deck, t, ground)
        bx, by = _at_tick(deck, t + 1, ground)
        if (ax != bx or ay != by) and ax < rx + PW and rx < ax + deck["w"] and ay - 1 <= foot <= ay + 2:
            if s[AIR] == 0 or (ay <= foot <= ay + 1 and s[VY] <= 0.5):
                if bx != ax:
                    x, y, _hit = _moved(x, y, bx - ax, 0.0, ground)
                if by != ay:
                    x, y, _hit = _moved(x, y, 0.0, by - ay, ground)
                break
    return x, y


@compiled_reader
def _deck_under(x: float, y: float, foot0: int, clock: int, ground: Ground) -> float:
    """Where the hitbox stands (its y) if it lands on a platform or stands on one, with its feet at
    `foot0` before it moved (HazardSystem.landing_platform_top), or infinity."""
    rx, foot, top = int(x), int(y) + PH, math.inf
    for deck in ground.movers:
        if deck["kind"] != DECK or not _comes_near(deck, x, y, NEAR):
            continue
        _ax, ay = _at_tick(deck, clock, ground)
        bx, by = _at_tick(deck, clock + 1, ground)
        if bx < rx + PW and rx < bx + deck["w"] and foot0 <= max(ay, by) + 2 and foot >= by:
            top = min(top, by)
    if top == math.inf:
        return top
    ry = int(top) - PH
    _x, _y, hit = _moved(float(rx), float(ry), 0.0, 0.0, ground)
    return math.inf if hit and ry < y else float(ry)  # (no room between the platform and the rock above)


@compiled_reader
def _cut_or_burned(rx: int, ry: int, tick: int, ground: Ground) -> bool:
    """A saw (Sawblade.hits_box) or a burning flame touches the hitbox."""
    for mover in ground.movers:
        if mover["kind"] == DECK or not _comes_near(mover, rx, ry, 0):
            continue
        cx, cy = _at_tick(mover, tick, ground)
        if mover["kind"] == FLAME:
            if cx:
                return True
            continue
        dx, dy, r = cx - min(max(cx, rx), rx + PW), cy - min(max(cy, ry), ry + PH), mover["radius"]
        if _overlap(rx, ry, cx - r, cy - r, cx + r, cy + r) and dx * dx + dy * dy < r * r:
            return True
    return False


@compiled_reader
def _spiked(rx: int, ry: int, ground: Ground) -> bool:
    """Player.touch_damage for spikes."""
    tiles = ground.tiles
    for tx in range(rx // TS, (rx + PW - 1) // TS + 1):
        for ty in range(ry // TS, (ry + PH - 1) // TS + 1):
            i = tile(ground, tx, ty)
            for k in range(tiles[i]["spikes"], tiles[i + 1]["spikes"]):
                box = ground.spikes[k]
                if _overlap(rx, ry, box["x0"], box["y0"], box["x1"], box["y1"]):
                    return True
    return False


@compiled_reader
def _launched(rx: int, ry: int, vx: float, vy: float, dashing: int, ground: Ground) -> tuple:
    """(a spring throws who touches it, vx, vy) (HazardSystem.check_springs)."""
    tiles = ground.tiles
    for tx in range(rx // TS, (rx + PW - 1) // TS + 1):
        for ty in range(ry // TS, (ry + PH - 1) // TS + 1):
            i = tile(ground, tx, ty)
            for k in range(tiles[i]["springs"], tiles[i + 1]["springs"]):
                pad = ground.springs[k]
                if _overlap(rx, ry, pad["x0"], pad["y0"], pad["x1"], pad["y1"]):
                    v = _launch(Pad(pad["facing"], pad["power"], pad["custom"]), vx, vy, dashing)
                    if v is not None:
                        vx, vy = v
                        return True, vx, vy
    return False, vx, vy


@compiled_reader
def update(s: tuple, m: int, ground: Ground) -> tuple:
    """One `Player.update(tilemap, (m, 0))`, with what moves in the level around it: first the
    platforms move, then the player, then a touch kills. Returns (state, down, dead)."""
    x, y, vx, vy, air, jumps, wall, dashing, flip, lastm, breath, swim, kick_side, kick_y, clock = s
    down = up = right = left = False
    moving = ground.moves and near_moving(x, y, NEAR, ground)
    if moving:
        x, y = _carried(s, ground)

    flow, head_wet = swims(x, y, ground)
    if flow == NO_WATER:
        fmx, fmy = m + vx, vy
    else:
        push = _CURRENTS[flow]
        fmx, fmy = m * WATER_MOVE_SCALE + vx + push[0], vy + push[1]
    if fmx != 0:
        x, y, hit = _moved(x, y, fmx, 0.0, ground)
        right, left = hit and fmx > 0, hit and fmx < 0
    foot0 = int(y) + PH
    if fmy != 0:
        x, y, hit = _moved(x, y, 0.0, fmy, ground)
        down, up = hit and fmy > 0, hit and fmy < 0
    if moving and fmy >= 0:
        on_deck = _deck_under(x, y, foot0, clock, ground)
        if on_deck != math.inf:
            y, down = on_deck, True

    # Orientation
    if m > 0:
        flip = False
    elif m < 0:
        flip = True

    # Gravity
    if down or up:
        vy = 0.0
    elif flow == NO_WATER:
        vy = min(vy + GRAVITY_ACCEL, float(MAX_FALL_SPEED))
    else:
        vy = min(vy * WATER_DRAG + WATER_GRAVITY, float(WATER_MAX_SINK))

    if swim > 0:
        swim -= 1
    air += 1
    if flow != NO_WATER:
        air = 0
        kick_side = 0
        if head_wet:
            jumps = 1
    breath = breath - 1 if head_wet else BREATH_FRAMES
    rx, ry = int(x), int(y)
    dead = air > AIR_TIME_FATAL or breath <= 0 or y > ground.kill_y or _spiked(rx, ry, ground)
    if not dead:
        thrown, vx, vy = _launched(rx, ry, vx, vy, dashing, ground)
        if thrown:
            down = right = left = False
            air = 5
            jumps = kick_side = dashing = 0
    if down:
        air = 0
        jumps = 1
        kick_side = 0

    wall = (right or left) and air > 4
    if wall:
        air = 5  # the wall holds the player: no fall toward AIR_TIME_FATAL
        vy = min(vy, float(WALL_SLIDE_MAX_SPEED))
        flip = not right
        if kick_side != (1 if right else -1):
            kick_side = 0

    if dashing:
        way = 1 if dashing > 0 else -1
        dashing -= way
        if abs(dashing) > DASH_MIN_ACTIVE_ABS:
            vx = way * float(DASH_SPEED if flow == NO_WATER else WATER_DASH_SPEED)
            if abs(dashing) == DASH_DECEL_TRIGGER_FRAME:
                vx *= 0.1

    if vx > 0:
        vx = max(vx - HORIZONTAL_FRICTION, 0.0)
    elif vx < 0:
        vx = min(vx + HORIZONTAL_FRICTION, 0.0)

    clock += 1
    if moving and not dead:
        dead = _cut_or_burned(rx, ry, clock, ground)
    s = (x, y, vx, vy, air, jumps, wall, dashing, flip, m, breath, swim, kick_side, kick_y, clock)
    return s, down, dead


# --- the same for Python code, on a Terrain --------------------------------------------


def typed(s: tuple) -> tuple:
    """A state as the compiled functions take it: with its clock, and speeds that are no whole numbers."""
    x, y, vx, vy, air, jumps, wall, dashing, flip, *rest = s
    if len(s) == CLOCK:
        rest.append(0)
    return (float(x), float(y), float(vx), float(vy), air, jumps, bool(wall), dashing, bool(flip), *rest)


def step(s: tuple, m: int, solids) -> tuple:
    """`update` of a state with or without a clock. Returns (state, down, dead)."""
    t, down, dead = update(typed(s), m, ground_of(solids))
    return t[: len(s)], down, dead


def press_jump(s: tuple, solids=frozenset()) -> tuple:
    """`jump`: `s` itself if there is none."""
    ground = ground_of(solids)
    t = typed(s)
    return jump(t, ground)[: len(s)] if can_jump_at(t, ground) else s


def can_jump(s: tuple, solids=frozenset()) -> bool:
    return can_jump_at(typed(s), ground_of(solids))


def lift(s: tuple, vy: float) -> tuple:
    """Thrown up at speed `vy` by something else than a jump off the ground or a
    wall (Player.stomp, an air jump): the walls are fresh again."""
    return s[:VY] + (vy, 5) + s[JUMPS:KICK_SIDE] + (0,) + s[KICK_Y:]


def water_at(x: float, y: float, solids) -> tuple:
    """(flow at the hitbox center or None, eyes under water) for a player at x, y."""
    flow, head_wet = swims(float(x), float(y), ground_of(solids))
    return (None if flow == NO_WATER else flow), head_wet


def apply_frame(s: tuple, m: int, jump: bool, dash: bool, solids) -> tuple:
    """Inputs of one frame in the game's order: key presses, then the update."""
    if jump:
        s = press_jump(s, solids)
    if dash:
        s = press_dash(s)
    return step(s, m, solids)
