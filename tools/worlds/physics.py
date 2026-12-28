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
"""

from __future__ import annotations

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

TS = 16
PW, PH = 8, 15  # player hitbox

X, Y, VX, VY, AIR, JUMPS, WALL, DASH, FLIP, LASTM, BREATH, SWIM, KICK_SIDE, KICK_Y = range(14)
CLOCK = 14  # ticks since the level was loaded; only in the states of a level that moves

_DRY: dict = {}


def _build_lethal_hit(lethal: dict) -> dict:
    """Map each (rx >> 4, ry >> 4) tile cell whose 2x2 hitbox footprint can
    overlap a spike tile to the tuple of pre-expanded (bx, by, bx2, by2) boxes."""
    tmp: dict = {}
    for (sx, sy), boxes in lethal.items():
        expanded = [(bx, by, bx + bw, by + bh) for bx, by, bw, bh in boxes]
        for dx in (0, 1):
            tx = sx - dx
            for dy in (0, 1):
                tmp.setdefault((tx, sy - dy), []).extend(expanded)
    return {k: tuple(v) for k, v in tmp.items()}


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

    def near(self, x: float, y: float, reach: float) -> bool:
        """Something that moves comes within `reach` px of a player at x, y at some time."""
        return any(
            x0 - reach < x + PW and x < x1 + reach and y0 - reach < y + PH and y < y1 + reach
            for x0, y0, x1, y1 in self.boxes
        )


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
        self._around: dict = {}
        self._lethal_hit: dict | None = _build_lethal_hit(self.lethal) if self.lethal else None

    def __getstate__(self):
        state = self.__dict__.copy()
        state.pop("_around", None)
        return state

    def __setstate__(self, state):
        self.__dict__.update(state)
        self._around = {}
        if "_lethal_hit" not in self.__dict__:
            self._lethal_hit = _build_lethal_hit(self.lethal) if self.lethal else None

    def add(self, elem):
        super().add(elem)
        self._around.clear()

    def remove(self, elem):
        super().remove(elem)
        self._around.clear()

    def discard(self, elem):
        super().discard(elem)
        self._around.clear()

    def update(self, *others):
        super().update(*others)
        self._around.clear()

    def clear(self):
        super().clear()
        self._around.clear()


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


def touches_lethal(x: float, y: float, lethal: dict) -> bool:
    """Player.touch_damage for spikes: the hitbox at x, y overlaps a deadly box."""
    rx, ry = _trunc(x), _trunc(y)
    for tx in range(rx // TS, (rx + PW - 1) // TS + 1):
        for ty in range(ry // TS, (ry + PH - 1) // TS + 1):
            for bx, by, bw, bh in lethal.get((tx, ty), ()):
                if rx < bx + bw and bx < rx + PW and ry < by + bh and by < ry + PH:
                    return True
    return False


def terrain_from_map(map_data: dict) -> Terrain:
    return solids_from_map(map_data["tilemap"], map_data.get("water"))


def spawn_state(px: float, py: float, solids=None) -> tuple:
    """State of a freshly spawned player (Player.__init__ defaults), with the clock at 0 if
    something moves in `solids`."""
    s = (px, py, 0, 0, 0, 1, False, 0, False, 0, BREATH_FRAMES, 0, 0, 0)
    return (*s, 0) if getattr(solids, "moves", False) else s


def water_at(x: float, y: float, water: dict):
    """(flow at the hitbox center or None, eyes under water) for a player at x, y,
    as PhysicsEntity.water_flow and Player.head_in_water read it."""
    if not water:
        return None, False
    cx, ry = _trunc(x) + PW // 2, _trunc(y)
    return water.get((cx // TS, (ry + PH // 2) // TS)), (cx // TS, (ry + 2) // TS) in water


def _trunc(v: float) -> int:
    return int(v)  # pygame.Rect truncates toward zero


_NEIGHBOR_OFFSETS = tuple(NEIGHBOR_OFFSET)


def press_jump(s: tuple, solids=_DRY) -> tuple:
    """Player.jump() (no grapple, no moon boots). Returns the new state."""
    if len(s) > CLOCK:
        t = press_jump(s[:CLOCK], solids)
        return s if t == s[:CLOCK] else t + s[CLOCK:]
    x, y, vx, vy, air, jumps, wall, dashing, flip, lastm, breath, swim, kick_side, kick_y = s
    water = solids.water if type(solids) is Terrain else getattr(solids, "water", _DRY)
    if water:
        cx, ry = int(x) + 4, int(y)
        tx = cx >> 4
        flow = water.get((tx, (ry + 7) >> 4))
        if flow is not None and ((tx, (ry + 2) >> 4) in water or not jumps):
            if swim:
                return s
            return (
                x,
                y,
                vx,
                SWIM_STROKE_VELOCITY,
                air,
                jumps,
                wall,
                dashing,
                flip,
                lastm,
                breath,
                SWIM_STROKE_COOLDOWN,
                kick_side,
                kick_y,
            )
    if wall:
        if not (flip and lastm < 0 or not flip and lastm > 0):
            return s
        vy, kick_y = kick(y, vy, kick_side, kick_y)
        return (
            x,
            y,
            WALL_JUMP_HORIZONTAL_VEL if flip else -WALL_JUMP_HORIZONTAL_VEL,
            vy,
            5,
            jumps - 1 if jumps > 0 else 0,
            wall,
            dashing,
            flip,
            lastm,
            breath,
            swim,
            -1 if flip else 1,
            kick_y,
        )
    if jumps:
        return (x, y, vx, JUMP_VELOCITY, 5, jumps - 1, wall, dashing, flip, lastm, breath, swim, kick_side, kick_y)
    return s


def can_jump(s: tuple, solids=_DRY) -> bool:
    water = solids.water if type(solids) is Terrain else getattr(solids, "water", _DRY)
    if water:
        cx, ry = int(s[0]) + 4, int(s[1])
        tx = cx >> 4
        if (tx, (ry + 7) >> 4) in water and ((tx, (ry + 2) >> 4) in water or not s[5]):
            return not s[11]
    if s[6]:  # wall
        return (s[8] and s[9] < 0) or (not s[8] and s[9] > 0)
    return bool(s[5])


def lift(s: tuple, vy: float) -> tuple:
    """Thrown up at speed `vy` by something else than a jump off the ground or a
    wall (Player.stomp, an air jump): the walls are fresh again."""
    return s[:VY] + (vy, 5) + s[JUMPS:KICK_SIDE] + (0,) + s[KICK_Y:]


def press_dash(s: tuple) -> tuple:
    if s[7]:
        return s
    d = -DASH_DURATION_FRAMES if s[8] else DASH_DURATION_FRAMES
    return s[:DASH] + (d,) + s[FLIP:]


def _rects_around(x: float, y: float, solids) -> list:
    """The boxes of the solid tiles round a place (Tilemap.physics_rects_around)."""
    tx, ty = int(x // TS), int(y // TS)
    return [((tx + ox) * TS, (ty + oy) * TS) for ox, oy in _NEIGHBOR_OFFSETS if (tx + ox, ty + oy) in solids]


def _carried(s: tuple, dx: int, dy: int, solids) -> tuple:
    """HazardSystem._carry_entity: moved along with a platform, as far as the rock lets."""
    x, y = s[X], s[Y]
    if dx:
        x += dx
        rx, ry = int(x), int(y)
        for bx, by in _rects_around(x, y, solids):
            if rx < bx + TS and bx < rx + PW and ry < by + TS and by < ry + PH:
                rx = bx - PW if dx > 0 else bx + TS
                x = float(rx)
    if dy:
        y += dy
        rx, ry = int(x), int(y)
        for bx, by in _rects_around(x, y, solids):
            if rx < bx + TS and bx < rx + PW and ry < by + TS and by < ry + PH:
                ry = by - PH if dy > 0 else by + TS
                y = float(ry)
    return (x, y) + s[VX:]


NEAR = 24  # px from a platform's track beyond which a frame cannot touch it


def _step_moving(s: tuple, m: int, solids) -> tuple:
    """`step` in a level with a clock: first the platforms move and take along who stands on
    them (HazardSystem.update), then the player, then a touch of a saw or a flame kills."""
    t0 = s[CLOCK]
    t = t0 + 1
    s = s[:CLOCK]
    things = solids.things
    if not things.near(s[X], s[Y], NEAR):
        s, down, dead = step(s, m, solids)
        return (*s, t), down, dead
    rx, foot = int(s[X]), int(s[Y]) + PH
    decks = []
    carried = s[VY] < 0
    for deck in things.decks:
        if rx > deck.x1 + NEAR or rx + PW < deck.x0 - NEAR or foot < deck.y0 - NEAR or foot > deck.y1 + NEAR:
            continue
        ax, ay = deck.path[t0 % deck.period]
        bx, by = deck.path[t % deck.period]
        if not carried and (ax != bx or ay != by) and ax < rx + PW and rx < ax + deck.w and ay - 1 <= foot <= ay + 2:
            if s[AIR] == 0 or (ay <= foot <= ay + 1 and s[VY] <= 0.5):
                s = _carried(s, bx - ax, by - ay, solids)
                carried = True
        decks.append((bx, bx + deck.w, by, max(ay, by) + 2))
    s, down, dead = step(s, m, solids, decks)
    if not dead and (things.saws or things.jets):
        x0, y0 = int(s[X]), int(s[Y])
        x1, y1 = x0 + PW, y0 + PH
        dead = any(saw.hits_box(x0, y0, x1, y1, t) for saw in things.saws) or any(
            x0 < bx + bw and bx < x1 and y0 < by + bh and by < y1 and jet.burning(t)
            for jet, boxes in things.jets
            for bx, by, bw, bh in boxes
        )
    return (*s, t), down, dead


def _deck_under(x: float, y: float, foot0: int, solids, decks: list) -> int | None:
    """Where the hitbox stands (its y) if it lands on one of `decks` or stands on it, with its
    feet at `foot0` before it moved (HazardSystem.landing_platform_top)."""
    rx, foot = int(x), int(y) + PH
    tops = [
        top for left, right, top, reach in decks if left < rx + PW and rx < right and foot0 <= reach and foot >= top
    ]
    if not tops:
        return None
    ry = min(tops) - PH
    if ry < y and any(
        rx < bx + TS and bx < rx + PW and ry < by + TS and by < ry + PH for bx, by in _rects_around(rx, ry, solids)
    ):
        return None  # no room between the platform and the rock above
    return ry


def _launched(x: float, y: float, vx: float, vy: float, dashing: int, springs: dict) -> tuple | None:
    """The speed a spring gives who touches it, or None (HazardSystem.check_springs)."""
    rx, ry = int(x), int(y)
    for tx in range(rx // TS, (rx + PW - 1) // TS + 1):
        for ty in range(ry // TS, (ry + PH - 1) // TS + 1):
            for (bx, by, bw, bh), pad in springs.get((tx, ty), ()):
                if rx < bx + bw and bx < rx + PW and ry < by + bh and by < ry + PH:
                    v = pad.launch(vx, vy, dashing)
                    if v is not None:
                        return v
    return None


def step(s: tuple, m: int, solids: set, decks: list | None = None) -> tuple:
    """One `Player.update(tilemap, (m, 0))`. Returns (state, down, dead). (`decks`: where the
    platforms are, from `_step_moving`.)"""
    if len(s) > CLOCK:
        return _step_moving(s, m, solids)
    x, y, vx, vy, air, jumps, wall, dashing, flip, lastm, breath, swim, kick_side, kick_y = s
    down = up = right = left = False

    if type(solids) is Terrain:
        water = solids.water
        kill_y = solids.kill_y
        lethal_hit = solids._lethal_hit
        around = solids._around
        springs = solids.springs
    else:
        water = getattr(solids, "water", _DRY)
        kill_y = getattr(solids, "kill_y", None)
        lethal_hit = None
        around = None
        springs = None

    if water:
        cx, ry0 = int(x) + 4, int(y)
        wtx = cx >> 4
        flow = water.get((wtx, (ry0 + 7) >> 4))
        head_wet = (wtx, (ry0 + 2) >> 4) in water
    else:
        flow = None
        head_wet = False

    # Horizontal
    if flow is None:
        fmx = m + vx
        fmy = vy
    else:
        push = WATER_CURRENTS[flow]
        fmx = m * WATER_MOVE_SCALE + vx + push[0]
        fmy = vy + push[1]
    prev_key_t = None
    prev_nbrs = None
    x += fmx
    if fmx != 0:
        rx, ry = int(x), int(y)
        rx8, ry15 = rx + 8, ry + 15
        if around is not None:
            key_t = (int(x // 16), int(y // 16))
            nbrs = around.get(key_t)
            if nbrs is None:
                tx, ty = key_t
                nbrs = tuple(
                    ((tx + ox) * 16, (ty + oy) * 16, (tx + ox) * 16 + 16, (ty + oy) * 16 + 16)
                    for ox, oy in _NEIGHBOR_OFFSETS
                    if (tx + ox, ty + oy) in solids
                )
                around[key_t] = nbrs
            prev_key_t = key_t
            prev_nbrs = nbrs
            if nbrs:
                if fmx > 0:
                    for bx, by, bx16, by16 in nbrs:
                        if rx < bx16 and bx < rx8 and ry < by16 and by < ry15:
                            rx = bx - 8
                            rx8 = bx
                            right = True
                            x = rx
                else:
                    for bx, by, bx16, by16 in nbrs:
                        if rx < bx16 and bx < rx8 and ry < by16 and by < ry15:
                            rx = bx16
                            rx8 = bx16 + 8
                            left = True
                            x = rx
        else:
            tx, ty = int(x // 16), int(y // 16)
            for ox, oy in _NEIGHBOR_OFFSETS:
                c = (tx + ox, ty + oy)
                if c in solids:
                    bx, by = c[0] * 16, c[1] * 16
                    if rx < bx + 16 and bx < rx8 and ry < by + 16 and by < ry15:
                        if fmx > 0:
                            rx = bx - 8
                            rx8 = bx
                            right = True
                        else:
                            rx = bx + 16
                            rx8 = rx + 8
                            left = True
                        x = rx

    # Vertical
    foot0 = int(y) + PH if decks else 0
    y += fmy
    if fmy != 0:
        rx, ry = int(x), int(y)
        rx8, ry15 = rx + 8, ry + 15
        if around is not None:
            key_t = (int(x // 16), int(y // 16))
            if key_t == prev_key_t:
                nbrs = prev_nbrs
            else:
                nbrs = around.get(key_t)
                if nbrs is None:
                    tx, ty = key_t
                    nbrs = tuple(
                        ((tx + ox) * 16, (ty + oy) * 16, (tx + ox) * 16 + 16, (ty + oy) * 16 + 16)
                        for ox, oy in _NEIGHBOR_OFFSETS
                        if (tx + ox, ty + oy) in solids
                    )
                    around[key_t] = nbrs
            if nbrs:
                if fmy > 0:
                    for bx, by, bx16, by16 in nbrs:
                        if rx < bx16 and bx < rx8 and ry < by16 and by < ry15:
                            ry = by - 15
                            ry15 = by
                            down = True
                            y = ry
                else:
                    for bx, by, bx16, by16 in nbrs:
                        if rx < bx16 and bx < rx8 and ry < by16 and by < ry15:
                            ry = by16
                            ry15 = by16 + 15
                            up = True
                            y = ry
        else:
            tx, ty = int(x // 16), int(y // 16)
            for ox, oy in _NEIGHBOR_OFFSETS:
                c = (tx + ox, ty + oy)
                if c in solids:
                    bx, by = c[0] * 16, c[1] * 16
                    if rx < bx + 16 and bx < rx8 and ry < by + 16 and by < ry15:
                        if fmy > 0:
                            ry = by - 15
                            ry15 = by
                            down = True
                        else:
                            ry = by + 16
                            ry15 = ry + 15
                            up = True
                        y = ry
    if decks and fmy >= 0:
        on_deck = _deck_under(x, y, foot0, solids, decks)
        if on_deck is not None:
            y = on_deck
            down = True

    # Orientation
    if m > 0:
        flip = False
    elif m < 0:
        flip = True
    lastm = m

    # Gravity
    if down or up:
        vy = 0
    elif flow is None:
        vy += GRAVITY_ACCEL
        if vy > MAX_FALL_SPEED:
            vy = MAX_FALL_SPEED
    else:
        vy = vy * WATER_DRAG + WATER_GRAVITY
        if vy > WATER_MAX_SINK:
            vy = WATER_MAX_SINK

    if swim > 0:
        swim -= 1
    air += 1
    if flow is not None:
        air = 0
        kick_side = 0
        if head_wet:
            jumps = 1
    breath = breath - 1 if head_wet else BREATH_FRAMES
    dead = air > AIR_TIME_FATAL or breath <= 0 or (kill_y is not None and y > kill_y)
    if not dead:
        if lethal_hit is not None:
            lx, ly = int(x), int(y)
            boxes = lethal_hit.get((lx >> 4, ly >> 4))
            if boxes is not None:
                lx8, ly15 = lx + 8, ly + 15
                for bx, by, bx2, by2 in boxes:
                    if lx < bx2 and bx < lx8 and ly < by2 and by < ly15:
                        dead = True
                        break
        elif around is None:
            lethal = getattr(solids, "lethal", None)
            if lethal:
                dead = touches_lethal(x, y, lethal)
    if springs is not None and not dead:
        thrown = _launched(x, y, vx, vy, dashing, springs)
        if thrown is not None:
            vx, vy = thrown
            down = up = right = left = False
            air = 5
            jumps = kick_side = dashing = 0
    if down:
        air = 0
        jumps = 1
        kick_side = 0

    wall = False
    if (right or left) and air > 4:
        wall = True
        air = 5  # the wall holds the player: no fall toward AIR_TIME_FATAL
        if vy > WALL_SLIDE_MAX_SPEED:
            vy = WALL_SLIDE_MAX_SPEED
        flip = not right
        if kick_side != (1 if right else -1):
            kick_side = 0

    if dashing > 0:
        dashing -= 1
        if dashing > DASH_MIN_ACTIVE_ABS:
            vx = DASH_SPEED if flow is None else WATER_DASH_SPEED
            if dashing == DASH_DECEL_TRIGGER_FRAME:
                vx *= 0.1
    elif dashing < 0:
        dashing += 1
        if dashing < -DASH_MIN_ACTIVE_ABS:
            vx = -(DASH_SPEED if flow is None else WATER_DASH_SPEED)
            if dashing == -DASH_DECEL_TRIGGER_FRAME:
                vx *= 0.1

    if vx > 0:
        vx -= HORIZONTAL_FRICTION
        if vx < 0:
            vx = 0
    elif vx < 0:
        vx += HORIZONTAL_FRICTION
        if vx > 0:
            vx = 0

    return (x, y, vx, vy, air, jumps, wall, dashing, flip, lastm, breath, swim, kick_side, kick_y), down, dead


def apply_frame(s: tuple, m: int, jump: bool, dash: bool, solids: set) -> tuple:
    """Inputs of one frame in the game's order: key presses, then the update."""
    if jump:
        s = press_jump(s, solids)
    if dash:
        s = press_dash(s)
    return step(s, m, solids)
