"""Route planner: finds frame-exact inputs that carry the player along a route.

A route is a list of waypoint boxes (tile coordinates). Between two
waypoints a weighted best-first search over short input macros (hold a
direction for k frames, optionally starting with a jump and/or a dash)
runs the exact physics replica until the player's hitbox center lies in
the next box. The concatenated per-frame inputs are a plan the real game
reproduces exactly, since only inputs move the player.

The functions marked `compiled` are where the time goes: they run as machine code
(tools/worlds/compiled.py).

Moving hazards (enemy bullets in flight) can be passed in as a hit test;
the real-game bot uses that to plan around shots.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field
from typing import NamedTuple

import numpy as np

from scripts.constants import WATER_CURRENTS
from tools.worlds import physics as ph
from tools.worlds.compiled import compiled, compiled_reader, interpreted

TS = ph.TS


class Box(NamedTuple):
    """A Waypoint in px."""

    x0: float
    x1: float
    y0: float
    y1: float
    ground: bool


@compiled_reader
def inside(box: Box, s: tuple, down: bool) -> bool:
    """The hitbox's center, 4 and 7.5 px from its corner, is in the box."""
    x, y = s[0], s[1]
    return (down or not box.ground) and box.x0 - 4.0 <= x <= box.x1 - 4.0 and box.y0 - 7.5 <= y <= box.y1 - 7.5


@compiled_reader
def straight(box: Box, s: tuple) -> float:
    """Rough frames to the box: run at 1 px/frame, rise ~1.5, fall ~3."""
    cx, cy = s[0] + 4.0, s[1] + 7.5
    dx = max(box.x0 - cx, cx - box.x1, 0.0)
    if cy > box.y1:
        return dx + (cy - box.y1) / 1.5
    if cy < box.y0:
        return dx + (box.y0 - cy) / 3.0
    return dx


_inside, _straight = interpreted(inside), interpreted(straight)  # (one call from Python is as fast this way)


@dataclass
class Waypoint:
    """Target box in tile coordinates (inclusive), center of the hitbox must be inside."""

    x0: float
    y0: float
    x1: float
    y1: float
    ground: bool = False  # also require standing on the ground
    label: str = ""
    guide: bool = False  # only there so the planner gets through: not a stop of the level's design

    def __post_init__(self) -> None:
        sides = (self.x0 * TS, (self.x1 + 1) * TS, self.y0 * TS, (self.y1 + 1) * TS)
        self.box = Box(*map(float, sides), bool(self.ground))

    def contains(self, s: tuple, down: bool) -> bool:
        return _inside(self.box, s, down)

    def distance(self, s: tuple) -> float:
        return _straight(self.box, s)

    def on_platform(self, decks) -> bool:
        """One of the moving platforms `decks` (physics.Deck) carries who stands on it through the box."""
        x0, x1, y0, y1, _ground = self.box
        return any(
            x - ph.PW / 2 < x1 and x0 < x + deck.w + ph.PW / 2 and y0 <= y - ph.PH / 2 <= y1
            for deck in decks
            for x, y in deck.path
        )


@dataclass
class SegmentResult:
    ok: bool
    frames: list = field(default_factory=list)  # [(m, jump, dash), ...]
    end: tuple | None = None
    expanded: int = 0


@compiled_reader
def _key(s: tuple, down: bool) -> tuple:
    d = s[7]
    if d == 0:
        dash_bucket = 0
    else:
        ad = d if d > 0 else -d
        dash_bucket = ad if ad > 48 else 100 + (ad >> 4)
    air = s[4]
    return (
        round(s[0]),
        round(s[1]),
        round(s[2] * 4),
        round(s[3] * 4),
        air if air < 6 else 6,
        s[5],
        s[6],
        dash_bucket,
        s[8],
        s[9],
        s[10] // 60,
        s[11],
        s[12],
        s[13] >> 4 if s[12] else 0,  # the lift a wall still has depends on it (scripts/wall_kick.py)
        down,
    )


@compiled_reader
def key_water(s: tuple, down: bool) -> tuple:
    """F2: `_key` with a coarser water part once breath or the swim cooldown
    are in play: breath in 3-second buckets, the swim cooldown in 4-frame ones,
    so the same place at the same speed is not a new state every second and
    after every stroke."""
    k = _key(s, down)
    if s[ph.BREATH] == ph.BREATH_FRAMES and s[ph.SWIM] == 0:
        return k
    return k[:10] + (s[ph.BREATH] // 180, s[ph.SWIM] // 4) + k[12:]


@compiled_reader
def key_coarse(s: tuple, down: bool) -> tuple:
    """F6: a key coarse enough to get out of a dead end. At the foot of a shaft
    the heuristic likes the wall under the goal best, and `_key` tells so many
    states apart there that the search never gets round to the other wall."""
    d = abs(s[ph.DASH])
    lost = max(0, int(s[ph.KICK_Y] - s[ph.Y]) >> 3) if s[ph.KICK_SIDE] else 0  # what the wall's lift is short of
    return (
        int(s[ph.X] // 8),
        int(s[ph.Y] // 8),
        round(s[ph.VX] / 2),
        round(s[ph.VY] / 2),
        int(s[ph.AIR] > 4),
        s[ph.JUMPS],
        s[ph.WALL],
        0 if d == 0 else (1 if d > ph.DASH_MIN_ACTIVE_ABS else 2 + (d >> 4)),
        s[ph.DASH] > 0,
        int(s[ph.FLIP]),
        s[ph.LASTM],
        lost,
        s[ph.BREATH] // 180,
        s[ph.SWIM] // 4,
        down,
    )


# --- F1: a heuristic that sees the walls ---------------------------------------

FIELD_MARGIN = 12  # tiles of open air the field reaches beyond the level's rock, sideways and up
FIELD_REACH = (48, 32)  # tiles the field reaches from its goal box, sideways and up/down: it reads only those
AIR_COST = {(1, 0): 16.0, (-1, 0): 16.0, (0, -1): 16 / 1.5, (0, 1): 16 / 3.0}  # frames per tile
SWIM_SPEED = {(1, 0): 0.7, (-1, 0): 0.7, (0, -1): 1.0, (0, 1): 0.8}  # px per frame, still water


def _water_cost(flow: int, move: tuple) -> float:
    """Frames to swim one tile in direction `move` through water of `flow`: the
    swim speed plus the current along the move (at least 0.1 px per frame)."""
    px, py = WATER_CURRENTS[flow]
    speed = SWIM_SPEED[move] + px * move[0] + py * move[1]
    return TS / max(speed, 0.1)


# (dx, dy, frames for a tile through air, and through water of each flow)
MOVES = tuple(
    (*move, air, tuple(_water_cost(flow, move) for flow in sorted(WATER_CURRENTS))) for move, air in AIR_COST.items()
)


def _bounds(solids) -> tuple:
    cache = getattr(solids, "__dict__", None)
    if cache is not None and "_field_bounds" in cache:
        return cache["_field_bounds"]
    xs = [x for x, _ in solids]
    ys = [y for _, y in solids]
    b = (min(xs) - FIELD_MARGIN, max(xs) + FIELD_MARGIN, min(ys) - FIELD_MARGIN, max(ys) + 5)
    if cache is not None:
        cache["_field_bounds"] = b
    return b


PROBES: list = []  # active tools.worlds.cache.Probe objects: told the tiles each field reads and where a search was


def new_trail() -> np.ndarray:
    """The box (px) of the places the compiled searches step from, for `tell_probes`: none yet."""
    return np.array([math.inf, math.inf, -math.inf, -math.inf])


@compiled_reader
def _step(s: tuple, m: int, ground: ph.Ground, trail: np.ndarray) -> tuple:
    """physics.update, with the place it starts from in the trail."""
    trail[0], trail[1] = min(trail[0], s[ph.X]), min(trail[1], s[ph.Y])
    trail[2], trail[3] = max(trail[2], s[ph.X]), max(trail[3], s[ph.Y])
    return ph.update(s, m, ground)


def tell_probes(trail: np.ndarray) -> None:
    for probe in PROBES:
        probe.walked(*trail.tolist())


def field_bounds(goal: Waypoint, solids) -> tuple:
    """(x_lo, x_hi, y_lo, y_hi): the tiles a goal's distance field covers, its
    goal box widened by FIELD_REACH, within the level (and its open air)."""
    x_lo, x_hi, y_lo, y_hi = _bounds(solids)
    rx, ry = FIELD_REACH
    return (
        max(x_lo, int(goal.x0) - rx),
        min(x_hi, int(goal.x1) + rx),
        max(y_lo, int(goal.y0) - ry),
        min(y_hi, int(goal.y1) + ry),
    )


class Field(NamedTuple):
    """A distance field: the frames from tile x0 + i, y0 + j are frames[j, i], infinity where no way leads."""

    x0: int
    y0: int
    frames: np.ndarray


@compiled
def _flood(box: Box, ground: ph.Ground, x_lo: int, x_hi: int, y_lo: int, y_hi: int) -> np.ndarray:
    dist = np.full((y_hi - y_lo + 1, x_hi - x_lo + 1), math.inf)
    pq = []
    for x in range(int(box.x0 // TS), int(box.x1 // TS)):
        for y in range(int(box.y0 // TS), int(box.y1 // TS)):
            if x_lo <= x <= x_hi and y_lo <= y <= y_hi and not ground.tiles[ph.tile(ground, x, y)]["rock"]:
                dist[y - y_lo, x - x_lo] = 0.0
                pq.append((0.0, x, y))
    heapq.heapify(pq)
    while pq:
        d, bx, by = heapq.heappop(pq)
        if d > dist[by - y_lo, bx - x_lo]:
            continue
        for dx, dy, air, water in MOVES:
            ax, ay = bx - dx, by - dy  # A moves into B
            if not (x_lo <= ax <= x_hi and y_lo <= ay <= y_hi) or ground.tiles[ph.tile(ground, ax, ay)]["rock"]:
                continue
            flow = ground.tiles[ph.tile(ground, ax, ay)]["water"]
            nd = d + (air if flow == ph.NO_WATER else water[flow])
            if nd < dist[ay - y_lo, ax - x_lo]:
                dist[ay - y_lo, ax - x_lo] = nd
                heapq.heappush(pq, (nd, ax, ay))
    return dist


def distance_field(goal: Waypoint, solids) -> Field:
    """Frames from each open tile to the goal box, by a Dijkstra over the tiles
    that are not solid: air costs 16 frames a tile sideways, 10.7 up and 5.3
    down (the straight-line heuristic's speeds), water 16 over the swim speed
    with the tile's current along the move. It covers `field_bounds` (beyond
    them the heuristic is the straight line). Cached per goal box on the terrain."""
    x_lo, x_hi, y_lo, y_hi = field_bounds(goal, solids)
    for probe in PROBES:
        probe.read(x_lo, y_lo, x_hi, y_hi)
    store = getattr(solids, "__dict__", {}).setdefault("_fields", {})
    if goal.box not in store:
        store[goal.box] = Field(x_lo, y_lo, _flood(goal.box, ph.ground_of(solids), x_lo, x_hi, y_lo, y_hi))
    return store[goal.box]


NO_FIELD = Field(0, 0, np.zeros((0, 0)))
UNREACHABLE = 2000.0


@compiled_reader
def frames_from(field: Field, s: tuple) -> float:
    """What the field says where the player's centre is."""
    i, j = int((s[ph.X] + ph.PW / 2) // TS) - field.x0, int((s[ph.Y] + ph.PH / 2) // TS) - field.y0
    h, w = field.frames.shape
    return field.frames[j, i] if 0 <= i < w and 0 <= j < h else math.inf


@compiled_reader
def distance(box: Box, field: Field, s: tuple) -> float:
    """The straight line to the box or, with a field, the way round the rock (`FieldGoal`)."""
    d = straight(box, s)
    if not field.frames.size:
        return d
    f = frames_from(field, s)
    return d + UNREACHABLE if f == math.inf else max(d, f - TS)


class FieldGoal:
    """A waypoint whose distance follows the air round the rock (F1): the larger of
    the straight line and the distance field less one tile (in open air the two
    agree)."""

    def __init__(self, wp: Waypoint, solids):
        self.wp = wp
        self.field = distance_field(wp, solids)

    def __getattr__(self, name):
        return getattr(self.wp, name)

    def contains(self, s: tuple, down: bool) -> bool:
        return self.wp.contains(s, down)

    def distance(self, s: tuple) -> float:
        return distance(self.wp.box, self.field, ph.typed(s))


BEAT = 4  # frames the search takes for the same time in a level with a clock
WAITING = 6 * TS  # px from what moves within which it matters when the player is there
ACROSS = 48  # frames at most a jump is held until it reaches the next wall (F6)


# --- F4: arrivals that can still land ----------------------------------------------

REACT = 10  # frames until a correction takes effect


def can_land(s: tuple, solids, *, floor: float | None = None, frames: int = 240, dash: bool = False) -> bool:
    """Whether a player at `s` can still land somewhere: steer either way or not
    at all, jump once or not (after REACT frames, until then keep on), and with
    `dash` also dash once then. With `floor` (px), only a landing no lower than
    that counts. A swimmer still alive in the water at the end counts too: it
    can swim on. (windows.saved is this without the dash.)"""
    trail = new_trail()
    lands = _can_land(
        ph.typed(s), ph.ground_of(solids), math.inf if floor is None else float(floor), frames, dash, trail
    )
    tell_probes(trail)
    return lands


NEVER = 10**9


@compiled_reader
def _can_land(s: tuple, ground: ph.Ground, floor: float, frames: int, dash: bool, trail: np.ndarray) -> bool:
    for m in (-1, 0, 1):
        for jump_at in (NEVER, 0, 8, 16):
            for dash_now in (False, True):
                if dash_now and not dash:
                    continue
                cur, at = s, REACT + jump_at
                down = dead = False
                for f in range(frames):
                    if f >= at and ph.can_jump_at(cur, ground):
                        cur, at = ph.jump(cur, ground), NEVER
                    if dash_now and f == REACT:
                        cur = ph.press_dash(cur)
                    cur, down, dead = _step(cur, m if f >= REACT else cur[ph.LASTM], ground, trail)
                    if dead or down:
                        break
                if down and not dead:
                    if cur[ph.Y] + ph.PH <= floor:
                        return True
                elif not dead and ph.swims(cur[ph.X], cur[ph.Y], ground)[0] != ph.NO_WATER:
                    return True
    return False


# --- wall jumps during a dash ----------------------------------------------------


def dash_climb_press(s: tuple, dash: bool, solids) -> bool:
    return bool(s[ph.WALL]) and climbs(ph.typed(s), dash, ph.ground_of(solids))


@compiled_reader
def climbs(s: tuple, dash: bool, ground: ph.Ground) -> bool:
    """Whether a jump pressed at `s` (with `dash` pressed in the same frame) is a
    wall jump while a dash is active: the dash cancels the push-off, so the player
    stays on the wall. It climbs no wall (scripts/wall_kick.py), but players hardly
    ever press it, so the rating and the RL agent leave it out. A dash pressed in
    the same frame is active from that frame's update on, so it counts too."""
    if not s[ph.WALL]:
        return False
    if abs(s[ph.DASH]) <= ph.DASH_MIN_ACTIVE_ABS and not (dash and s[ph.DASH] == 0):
        return False
    return ph.can_jump_at(s, ground) and ph.jump(s, ground)[ph.SWIM] == s[ph.SWIM]  # not a swim stroke


def dash_climbs(start: tuple, frames: list, solids) -> int:
    """How many presses of a program are wall jumps during a dash."""
    n = 0
    s = start
    for m, j, d in frames:
        if j and dash_climb_press(s, d, solids):
            n += 1
        s, _down, _dead = ph.apply_frame(s, m, j, d, solids)
    return n


@compiled_reader
def _arrival_key(s: tuple) -> tuple:
    """Arrivals this alike would fail the next segment alike (F5 keeps others)."""
    d = abs(s[ph.DASH])
    return (
        round(s[ph.X] / 4),
        round(s[ph.Y] / 4),
        0 if d == 0 else (1 if d > ph.DASH_MIN_ACTIVE_ABS else 2 + d // 16),
        s[ph.JUMPS],
        s[ph.WALL],
        min(s[ph.AIR], 6) > 4,
        round(s[ph.VY]),
    )


class Walls(NamedTuple):
    """`blocked` of a search (the shortcut checker's walls): see `walls`."""

    x0: int
    y0: int
    tiles: np.ndarray  # [y - y0, x - x0]: blocked
    area: tuple


def walls(tiles, area: tuple | None = None) -> Walls:
    """The player's centre must not be on one of `tiles`, except at the goal, and not
    outside `area` (x0, y0, x1, y1)."""
    xs, ys = [x for x, _ in tiles] or [0], [y for _, y in tiles] or [0]
    grid = np.zeros((max(ys) + 1 - min(ys), max(xs) + 1 - min(xs)), np.bool_)
    for x, y in tiles:
        grid[y - min(ys), x - min(xs)] = True
    return Walls(min(xs), min(ys), grid, tuple(map(float, area or (-math.inf, -math.inf, math.inf, math.inf))))


@compiled_reader
def walled(blocked: Walls, goal: Box, s: tuple) -> bool:
    cx, cy = int((s[ph.X] + ph.PW / 2) // TS), int((s[ph.Y] + ph.PH / 2) // TS)
    x0, y0, x1, y1 = blocked.area
    if not (x0 <= cx <= x1 and y0 <= cy <= y1):
        return True
    i, j = cx - blocked.x0, cy - blocked.y0
    h, w = blocked.tiles.shape
    return 0 <= i < w and 0 <= j < h and blocked.tiles[j, i] and not inside(goal, s, True)


@compiled_reader
def _alike(s: tuple, down: bool, water_key: bool, across: bool, ground: ph.Ground) -> tuple:
    """States with the same key count as one. Where platforms and saws move, the same place at
    another time is another."""
    beat = s[ph.CLOCK] // BEAT if ground.moves and ph.near_moving(s[ph.X], s[ph.Y], WAITING, ground) else 0
    return (key_coarse(s, down) if across else key_water(s, down) if water_key else _key(s, down)) + (beat,)


@compiled
def _search(
    start,
    start_down,
    goal,
    field,
    ground,
    max_expand,
    weight,
    durs,
    allow_dash,
    kill_y,
    wait,
    water_key,
    no_dash_climb,
    across,
    blocked,
    trail,
    own_goal,
    hazard,
):
    """The search of `SegmentSearch`. Yields (found, state, down, frames, expanded, every state was tried)
    per distinct arrival, and at the end once more without one.

    `own_goal` and `hazard` are Python code of the caller, with which this runs in the
    interpreter; None for a goal that is a box alone."""
    durs_max = durs[-1]
    nodes = [(start, start_down, -1, 0, False, False, 0)]  # id -> (state, down, parent, move, jump, dash, frames)
    d = distance(goal, field, start) if own_goal is None else own_goal.distance(start)
    heap = [(weight * d, 0, 0, 0)]
    pushed = 1
    seen = set()
    if hazard is None:
        seen.add(_alike(start, start_down, water_key, across, ground))
    arrived = set()
    snaps = [(0, start, False)]  # (k, cur, cur_down)
    expanded = 0
    while heap and expanded < max_expand:
        _f, _t, g, nid = heapq.heappop(heap)
        s = nodes[nid][0]
        expanded += 1
        jumps = ph.can_jump_at(s, ground)
        dashes = allow_dash and s[ph.DASH] == 0
        wait_k = 0
        adash = abs(s[ph.DASH])
        if wait and 0 < adash <= ph.DASH_MIN_ACTIVE_ABS and adash not in durs:
            wait_k = adash  # F3: hold on until the dash is ready
        max_k = max(wait_k, durs_max)
        for m in (1, -1, 0):
            for jump in (False, True):
                for dash in (False, True):
                    if jump and not jumps or dash and not dashes:
                        continue
                    if no_dash_climb and jump and climbs(s, dash, ground):
                        continue
                    # Simulate once up to max_k frames and keep the states at the
                    # checkpoints in `durs` (plus optional `wait_k`), up to the goal
                    cur, cur_down = s, False
                    snaps.clear()
                    wait_snap = (0, s, False)
                    ki = 0
                    reached_at = 0
                    far = jump and across and ACROSS > max_k  # hold on to the next wall
                    off_wall = not s[ph.WALL]
                    for i in range(ACROSS if far else max_k):
                        if hazard is not None and hazard(g + i, ph.press_dash(cur) if dash and i == 0 else cur):
                            break
                        if i == 0:
                            if jump:
                                cur = ph.jump(cur, ground)
                            if dash:
                                cur = ph.press_dash(cur)
                        cur, cur_down, dead = _step(cur, m, ground, trail)
                        if dead or cur[ph.Y] > kill_y:
                            break
                        if blocked is not None and walled(blocked, goal, cur):
                            break
                        step_n = i + 1
                        hit = inside(goal, cur, cur_down) if own_goal is None else own_goal.contains(cur, cur_down)
                        if hit:
                            reached_at = step_n
                            break
                        if ki < len(durs) and step_n == durs[ki]:
                            snaps.append((step_n, cur, cur_down))
                            ki += 1
                        if step_n == wait_k:
                            wait_snap = (step_n, cur, cur_down)
                        if far:
                            if not cur[ph.WALL]:
                                off_wall = True
                            elif off_wall:
                                wait_snap = (step_n, cur, cur_down)
                                break
                            if cur_down and step_n > durs_max:
                                break
                    if wait_snap[0]:
                        snaps.append(wait_snap)
                    for k, end_s, end_down in snaps:
                        g2 = g + k
                        kk = _alike(end_s, end_down, water_key, across, ground)
                        if hazard is not None:
                            kk = kk + (g2 // 3,)  # hazards move: same place, other time
                        if kk in seen:
                            continue
                        seen.add(kk)
                        d = distance(goal, field, end_s) if own_goal is None else own_goal.distance(end_s)
                        heapq.heappush(heap, (g2 + weight * d, pushed, g2, len(nodes)))
                        pushed += 1
                        nodes.append((end_s, end_down, nid, m, jump, dash, k))
                    if reached_at:
                        ak = _arrival_key(cur)
                        if ak not in arrived:
                            arrived.add(ak)
                            nodes.append((cur, cur_down, nid, m, jump, dash, reached_at))
                            frames = []  # back from there to the start
                            at = len(nodes) - 1
                            while at:
                                _s, _down, at, am, ajump, adash, k = nodes[at]
                                for _ in range(k - 1):
                                    frames.append((am, False, False))
                                frames.append((am, ajump, adash))
                            yield True, cur, cur_down, frames[::-1], expanded, False
    yield False, start, start_down, [(0, False, False)], expanded, len(heap) == 0


class SegmentSearch:
    """The best-first search of `plan_segment`, kept alive to hand out further
    distinct arrivals (F5): `next_arrival()` goes on from where the last one was
    found. `expanded` counts the nodes spent so far, `hit_limit` whether the node
    budget ran out, `exhausted` whether every state was tried: within its moves
    there is no way."""

    def __init__(
        self,
        start: tuple,
        goal,
        solids: set,
        *,
        max_expand: int = 60000,
        weight: float = 2.0,
        durations: tuple = (1, 3, 8),
        allow_dash: bool = True,
        kill_y: float | None = None,
        start_down: bool = True,
        hazard=None,
        field: bool = False,
        wait: bool = False,
        water_key: bool = False,
        safe: bool = False,
        no_dash_climb: bool = False,
        blocked: Walls | None = None,
        across: bool = False,
    ):
        if field and not isinstance(goal, FieldGoal):
            goal = FieldGoal(goal, solids)
        self.goal = goal
        self.expanded = 0
        self.hit_limit = False
        self.exhausted = False
        self._gen = self._run(
            start,
            solids,
            bool(start_down),
            safe and not getattr(goal, "ground", False),
            max_expand=max_expand,
            weight=float(weight),
            durs=np.array(sorted(durations)),
            allow_dash=allow_dash,
            kill_y=math.inf if kill_y is None else float(kill_y),
            wait=wait,
            water_key=water_key,
            no_dash_climb=no_dash_climb,
            across=across,
            blocked=blocked,
            hazard=hazard,
        )

    def next_arrival(self) -> SegmentResult | None:
        return next(self._gen, None)

    def _run(self, start, solids, start_down, safe, **how):
        goal = self.goal
        if goal.contains(start, start_down):
            yield SegmentResult(True, [], start, 0)
            return
        plain = type(goal) in (Waypoint, FieldGoal)
        box = goal.box if plain else Box(0.0, 0.0, 0.0, 0.0, False)
        field = goal.field if type(goal) is FieldGoal else NO_FIELD
        search = _search if plain and how["hazard"] is None else interpreted(_search)
        trail = new_trail()
        found = search(
            ph.typed(start),
            start_down,
            box,
            field,
            ph.ground_of(solids),
            trail=trail,
            own_goal=None if plain else goal,
            **how,
        )
        held: list = []  # arrivals that cannot land (F4): handed out only once the search is spent
        for ok, s, _down, frames, self.expanded, self.exhausted in found:
            tell_probes(trail)
            if not ok:
                break
            res = SegmentResult(True, frames, s[: len(start)], self.expanded)
            if safe and not can_land(res.end, solids, dash=True):
                held.append(res)
            else:
                yield res
        self.hit_limit = self.expanded >= how["max_expand"]
        yield from held


def plan_segment(
    start: tuple,
    goal,
    solids: set,
    *,
    max_expand: int = 60000,
    weight: float = 2.0,
    durations: tuple = (1, 3, 8),
    allow_dash: bool = True,
    kill_y: float | None = None,
    start_down: bool = True,
    hazard=None,
    field: bool = False,
    wait: bool = False,
    water_key: bool = False,
    safe: bool = False,
    no_dash_climb: bool = False,
    blocked=None,
    across: bool = False,
) -> SegmentResult:
    """Best-first search from `start` until the hitbox center is in `goal`.

    `hazard(t, state)` (optional) is True if the player in `state` gets hit
    during simulation frame t (frames from now), e.g. by a flying bullet;
    such states count as dead and the search plans around them.

    The fixes of docs/design/level-building-process.md (3.2), all off by
    default (then this is the search the routes were first planned with, node
    for node): `field` (F1) the distance field as heuristic, `water_key` (F2) the
    coarser key in water, `wait` (F3) a macro that holds on until the dash is
    ready, `safe` (F4) an air waypoint counts as reached first by a state that can
    still land (`can_land`; others only once the search is spent).

    `across` (F6) is for shafts climbed wall to wall: a jump may be held until it
    reaches the next wall, and the states are told apart by `key_coarse`.

    `no_dash_climb` leaves out wall jumps during a dash (`dash_climb_press`), as the
    difficulty rating plays it (players almost never use it). `blocked(state)`:
    states it is True for count as dead (the shortcut checker's walls).
    """
    search = SegmentSearch(
        start,
        goal,
        solids,
        max_expand=max_expand,
        weight=weight,
        durations=durations,
        allow_dash=allow_dash,
        kill_y=kill_y,
        start_down=start_down,
        hazard=hazard,
        field=field,
        wait=wait,
        water_key=water_key,
        safe=safe,
        no_dash_climb=no_dash_climb,
        blocked=blocked,
        across=across,
    )
    res = search.next_arrival()
    if res is None:
        return SegmentResult(False, [], None, search.expanded)
    return res


def simulate(start: tuple, frames: list, solids: set):
    """Replay per-frame inputs; yields (frame_index, state, down, dead)."""
    s = start
    for i, (m, j, d) in enumerate(frames):
        s, down, dead = ph.apply_frame(s, m, j, d, solids)
        yield i, s, down, dead
