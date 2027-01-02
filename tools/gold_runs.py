"""Find a run to every level's gold medal: the run its companion ghost makes.

The world's companion runs ahead of the ninja and reaches the flag at exactly
the gold time (scripts/replay.py, CompanionGhost). It is a real run: the ninja's
inputs, frame by frame, in the physics replica of the route planner
(tools/worlds/physics.py), on the level's own clock of platforms and flames. So
whoever does the same wins gold.

The planned routes (tools/worlds/plans) show that a level can be done, not how
fast, and most are slower than gold. This searches along them for a faster run:

- a beam search goes through the level tick by tick. Of all the ways to spend
  the same time it keeps those that got farthest along the planned route;
- where all of them get stuck (a climb that needs one exact kick) the planner's
  own search brings one from a stop of the route to the next;
- where that is too slow, it searches once more along the run it found: that
  one tells better than the plan how far along a place is;
- and puts together what one slow run does better than another;
- the price of a dash sets the pace: the dearer, the calmer the run. The run
  closest below the gold time is taken;
- what is left of the gold time the companion spends standing at its takeoffs,
  from where it looks back (`with_rests`).

The result, tools/worlds/gold_runs.json, holds the inputs and the state of the
map they were found on. `problems` plays them again: tests/test_companion_ghost.py
does so for every level, so a level or a medal time that changes needs a new run.

Usage:
    python -m tools.gold_runs                 # a new run where one does not fit its level any more
    python -m tools.gold_runs 12 28 --jobs 4  # for these levels in any case (seconds to half a minute each)
    python -m tools.gold_runs --check         # only say which do not fit (the commit hook)

The game's tracks (data/gold_ghosts.json, tools/gen_gold_ghosts.py) are made from them right away.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from multiprocessing import Pool
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

import numpy as np

from scripts.constants import DASH_MIN_ACTIVE_ABS
from scripts.hazards import CRUMBLE, CRUMBLE_DELAY, CRUMBLE_RETURN
from scripts.level_info import campaign_order, level_info
from scripts.map_format import play_hash
from tools.worlds import physics as ph
from tools.worlds.compiled import KeptList, compiled, compiled_reader, interpreted
from tools.worlds.hazard_check import _jets, check_route
from tools.worlds.mapfile import MapLevel, map_path
from tools.worlds.planner import SegmentSearch
from tools.worlds.route import FIXES, load_plan

RUNS_PATH = Path("tools/worlds/gold_runs.json")
Frame = Tuple[int, bool, bool]  # move, jump, dash
STAND: Frame = (0, False, False)

CELL = 8  # px, of the grid that finds the route near a place
REACH_X, REACH_Y = 18, 20  # px from the route that count as on it (less than through a wall or a floor)
SKIP = 240  # ticks of the route a run may cut off at once
NO_SKIP = 40  # and one that keeps to it
TURN, JUMP, FOE = 3.0, 1.5, 4.0  # what a turn, a jump and a frame inside an enemy's post cost, in ticks
# (price of a dash, ticks per step, runs kept per step), until one fits
LOW, FRESH = 400, 600  # ticks of breath below which the route has to come up for air, and just after it
PACES = (
    *((40, 4, 240), (25, 4, 240), (60, 4, 240), (12, 4, 240), (4, 4, 240), (90, 4, 240)),
    *((8, 4, 500), (4, 4, 500), (25, 3, 400), (0, 3, 400)),
)
SLOWER = 1.3  # a run up to this much slower than gold is a start
REFINE = ((12, 4, 240), (25, 4, 240), (4, 4, 400))  # from there on, each as long as it gets faster
CALM = ((40, 4, 240), (60, 4, 240), (90, 4, 240), (200, 4, 240))  # where the first run is far too fast
CLOSE_ENOUGH = 0.87  # share of the gold time a run may be faster than
SECONDS = 150  # per level, after which the best run found is taken
RETRACE = 500  # ticks of the route a run stuck may go back
STUCK = 200  # ticks without getting any farther
RESCUES = (
    {"weight": 5.0, "max_expand": 9000},
    {"weight": 5.0, "max_expand": 12000, **FIXES},
    {"weight": 1.2, "max_expand": 20000, "durations": (2, 8), "across": True, **FIXES},
)
BEAT = 5  # ticks from one touch of the ground to the next: a rest of whole beats changes nothing after it
LEAD_IN = 25  # ticks it stands at the start
REST_MIN, REST_MAX = 30, 100  # ticks it stands at a takeoff
FITTING = 60  # seconds to fit rests into a level with moving platforms


def gold_frames(level: int) -> int:
    return max(1, round(level_info(level).gold_ms * 60 / 1000))


def levels() -> List[int]:
    """The levels a companion runs ahead in: with a gold medal and without a boss."""
    return [i for i in campaign_order() if level_info(i).gold_ms > 0 and not level_info(i).solo]


class Course:
    """A level and its planned route, as the search reads them."""

    def __init__(self, level: int):
        self.level = level
        self.map = MapLevel.load(level)
        self.solids = self.map.solids()
        plan = load_plan(level)
        self.spawn = plan["spawn"]
        self.start = ph.spawn_state(*self.spawn, self.solids)
        fx, fy = self.map.flag_tile
        self.flag = (fx * ph.TS, fy * ph.TS)
        # (with a clock in the state the replica burns by itself)
        self.jets = [] if self.solids.moves else _jets(self.map.tilemap)
        self.crumbling = {tuple(t["pos"]) for t in self.map.tilemap.values() if t["type"] == CRUMBLE}
        self.foes = [
            (t["pos"][0] * ph.TS, t["pos"][1] * ph.TS)
            for t in self.map.tilemap.values()
            if t["type"] == "spawners" and t.get("variant", 0) != 0
        ] + [tuple(t["pos"]) for t in self.map.offgrid if t["type"] == "spawners" and t.get("variant", 0) != 0]
        self.stops = [
            (at + n, goal) for (at, n), goal in zip(plan["segments"], plan["waypoints"], strict=False)
        ]  # (tick, waypoint)
        self.follow([(m, bool(j), bool(d)) for m, j, d in plan["frame_list"]])

    def follow(self, frames: List[Frame]) -> None:
        """Take `frames` as the route to search along."""
        self.frames = frames
        self.path = [self.start[:2]]
        self.states = [self.start]
        s = self.start
        for k, frame in enumerate(frames, 1):
            s, _down, _dead = ph.apply_frame(s, *frame, self.solids)
            self.path.append(s[:2])
            self.states.append(s)
            if self.at_flag(s):  # (a plan goes on into the flag)
                self.frames = frames[:k]
                break
        breath = [s[ph.BREATH] for s in self.states]
        self.airs = [k for k in range(1, len(breath)) if LOW > breath[k - 1] < breath[k]]
        self.near: Dict[tuple, List[int]] = {}
        for i, (x, y) in enumerate(self.path):
            for cx in range(int(x - REACH_X) // CELL, int(x + REACH_X) // CELL + 1):
                for cy in range(int(y - REACH_Y) // CELL, int(y + REACH_Y) // CELL + 1):
                    self.near.setdefault((cx, cy), []).append(i)
        self.track = _track_of(self)

    def at_flag(self, s: tuple) -> bool:
        return interpreted(at_flag)(s, self.flag)

    def into_foe(self, s: tuple) -> bool:
        return into_foe(ph.typed(s), self.track)

    def lost(self, s: tuple, dead: bool, tick: int) -> bool:
        return lost(ph.typed(s), dead, tick, self.track, ph.ground_of(self.solids))


class Track(NamedTuple):
    """A Course as the compiled functions read it."""

    path: np.ndarray  # where the route is at each tick
    near: np.ndarray  # the ticks it is near cell k: near[near_at[k] : near_at[k + 1]], rising
    near_at: np.ndarray
    cells: tuple  # (x0, y0, w, h) of the grid of cells
    airs: np.ndarray
    foes: np.ndarray
    flag: tuple
    flames: np.ndarray
    burning: np.ndarray  # from its `first` on, whether a flame burns at each tick of its period
    crumbling: np.ndarray  # per tile, in the order of physics.Ground


_FLAME = [(name, "i8") for name in ("x0", "y0", "x1", "y1", "jet_x", "jet_y", "period", "first")]


def _track_of(course: Course) -> Track:
    ground = ph.ground_of(course.solids)
    x0, y0 = min(x for x, _ in course.near), min(y for _, y in course.near)
    w, h = max(x for x, _ in course.near) + 1 - x0, max(y for _, y in course.near) + 1 - y0
    cells = [course.near.get((x, y), []) for y in range(y0, y0 + h) for x in range(x0, x0 + w)]
    flames: list = []
    burning: list = []
    for jet, boxes in course.jets:
        for x, y, bw, bh in boxes:
            nozzle = (jet.pos[0] * ph.TS, jet.pos[1] * ph.TS)
            flames.append((x, y, x + bw, y + bh, *nozzle, jet.period, len(burning)))
        burning += [jet.burning(tick) for tick in range(jet.period)]
    crumbling = np.zeros(len(ground.tiles), np.bool_)
    for x, y in course.crumbling:
        crumbling[ph.tile(ground, x, y)] = True
    return Track(
        path=np.array(course.path, np.float64),
        near=np.array([i for cell in cells for i in cell]),
        near_at=np.cumsum([0, *map(len, cells)]),
        cells=(x0, y0, w, h),
        airs=np.array(course.airs, np.int64),
        foes=np.array(course.foes, np.float64).reshape(-1, 2),
        flag=course.flag,
        flames=np.array(flames, _FLAME),
        burning=np.array(burning, np.bool_),
        crumbling=crumbling,
    )


@compiled_reader
def along(s: tuple, i: int, skip: int, track: Track) -> int:
    """How far along the route `s` is, coming from tick `i` of it."""
    x0, y0, w, h = track.cells
    cx, cy = int(s[0]) // CELL - x0, int(s[1]) // CELL - y0
    if not (0 <= cx < w and 0 <= cy < h):
        return i
    until = i + skip
    if s[ph.BREATH] < FRESH:  # (who dives on past the air gets far and then drowns)
        for air in track.airs:
            if air > i:
                until = min(until, air - 1)
                break
    near, k = track.near, cy * w + cx
    low, high = track.near_at[k], track.near_at[k + 1]
    first = low
    while low < high:  # the last tick near here that is not after `until`
        middle = (low + high) // 2
        if near[middle] > until:
            high = middle
        else:
            low = middle + 1
    return max(i, near[low - 1]) if low > first else i


@compiled_reader
def at_flag(s: tuple, flag: tuple) -> bool:
    x, y = int(s[0]), int(s[1])
    fx, fy = flag
    return x < fx + ph.TS and fx < x + ph.PW and y < fy + ph.TS and fy < y + ph.PH


@compiled_reader
def _burned(s: tuple, tick: int, track: Track) -> bool:
    x, y = int(s[0]), int(s[1])
    for flame in track.flames:
        if abs(flame["jet_x"] - x) < 120 and abs(flame["jet_y"] - y) < 120:
            if x < flame["x1"] and flame["x0"] < x + ph.PW and y < flame["y1"] and flame["y0"] < y + ph.PH:
                if track.burning[flame["first"] + tick % flame["period"]]:
                    return True
    return False


@compiled_reader
def into_foe(s: tuple, track: Track) -> bool:
    """Through an enemy's post without a dash or a stomp."""
    if abs(s[ph.DASH]) > DASH_MIN_ACTIVE_ABS or s[ph.VY] > 0.5:
        return False
    for k in range(len(track.foes)):
        if abs(track.foes[k, 0] - s[0]) < 14 and abs(track.foes[k, 1] - s[1]) < 14:
            return True
    return False


@compiled_reader
def lost(s: tuple, dead: bool, tick: int, track: Track, ground: ph.Ground) -> bool:
    return dead or s[1] > ground.kill_y or _burned(s, tick, track)


@compiled_reader
def _alike(s: tuple, i: int) -> tuple:
    """Runs this alike go on alike: only the better one is kept."""
    dash = abs(s[ph.DASH])
    return (
        int(s[0]) >> 2,
        int(s[1]) >> 2,
        round(s[ph.VX] * 2),
        round(s[ph.VY]),
        s[ph.JUMPS],
        s[ph.WALL],
        dash if dash > DASH_MIN_ACTIVE_ABS else dash >> 3,
        s[ph.DASH] > 0,
        s[ph.FLIP],
        s[ph.LASTM],
        s[ph.AIR] > 4,
        s[ph.SWIM] >> 2,
        s[ph.BREATH] >> 6,
        s[ph.KICK_SIDE],
        i >> 5,
    )


class Pace(NamedTuple):
    dash: float  # its price
    stride: int  # ticks per step
    beam: int  # runs kept per step
    limit: int  # ticks a run may take
    skip: int  # ticks of the route it may cut off at once


@compiled_reader
def _score(s: tuple, i: int, costs: float, track: Track) -> float:
    path = track.path
    ahead = min(len(path) - 1, i + 12)
    off = max(0, abs(s[0] - path[i, 0]) - REACH_X) + max(0, abs(s[1] - path[i, 1]) - REACH_Y)
    return (
        i - costs - 1.2 * off + 0.02 * abs(s[ph.VX]) - 0.35 * (abs(s[0] - path[ahead, 0]) + abs(s[1] - path[ahead, 1]))
    )


@compiled_reader
def _frame(s: tuple, m: int, jump: bool, dash: bool, ground: ph.Ground) -> tuple:
    """physics.apply_frame"""
    s = ph.jump(s, ground) if jump else s
    return ph.update(ph.press_dash(s) if dash else s, m, ground)


def _keys(frames: List[Frame]) -> np.ndarray:
    """Frames as the compiled functions read them: a row with move, jump and dash for each."""
    return np.array(frames, np.int8).reshape(-1, 3)


@compiled
def _first_node(s: tuple, tick: int) -> list:
    """The nodes of a beam search: (state, tick of the route, costs, parent, move, jump, dash, frames
    from the parent, on the ground, tick)."""
    nodes = KeptList()
    nodes.append((s, 0, 0.0, -1, 0, False, False, 0, True, tick))
    return nodes


@compiled
def _add_node(nodes: list, s: tuple, i: int, costs: float, parent: int, down: bool, tick: int) -> int:
    nodes.append((s, i, costs, parent, 0, False, False, 0, down, tick))
    return len(nodes) - 1


@compiled
def _node(nodes: list, n: int) -> tuple:
    return nodes[n]


@compiled
def _near_nodes(nodes: list, at: int, ticks: int, x: float, y: float, dx: float, dy: float, still: bool) -> list:
    """The nodes on the ground less than `ticks` of the route from `at` and less than dx, dy px from a
    place. `still`: those that stand there, whether they touch the ground just then or not."""
    near = []
    for n in range(len(nodes)):
        s, i = nodes[n][:2]
        if abs(i - at) < ticks and abs(s[0] - x) < dx and abs(s[1] - y) < dy:
            if _stands(s) if still else nodes[n][8]:
                near.append(n)
    return near


@compiled
def _best(nodes: list, found: list, most: int) -> list:
    """The best of `found` ([(score, node)]), but not all from the same place or with their dash spent."""
    beam = []
    places = {}
    stretches = {}
    for _score, k in sorted([(-found[k][0], k) for k in range(len(found))]):
        node = found[k][1]
        s, ready = node[0], node[0][ph.DASH] == 0
        place, stretch = (int(s[0]) >> 4, int(s[1]) >> 4, ready), (node[1] >> 4, ready)
        if place not in places:
            places[place] = 0
        if stretch not in stretches:
            stretches[stretch] = 0
        if places[place] >= most // 10 or stretches[stretch] >= most // 4:
            continue
        places[place] += 1
        stretches[stretch] += 1
        nodes.append(node)
        beam.append(len(nodes) - 1)
        if len(beam) >= most:
            break
    return beam


@compiled
def _as_from(
    s: tuple, tick: int, there: tuple, goal: tuple, keys: np.ndarray, wait: int, track: Track, ground: ph.Ground
) -> tuple:
    """(whether it ends where `goal` does, state, on the ground, frames) of a run that goes from `s` to the
    place of `there`, rests `wait` ticks, and then does what the route does from there on (`keys`)."""
    frames = []
    k, down = 0, True
    while k < len(keys):
        dx = there[0] - s[0]
        frame = (0, False, False)
        if k == 0 and abs(dx) >= 0.5 and len(frames) < 60:
            frame = (1 if dx > 0 else -1, False, False)
        elif k == 0 and (abs(s[ph.DASH]) > abs(there[ph.DASH]) or s[ph.AIR] or wait > 0):
            wait -= 1
        else:
            frame = (int(keys[k, 0]), keys[k, 1] != 0, keys[k, 2] != 0)
            k += 1
        s, down, dead = _frame(s, *frame, ground)
        frames.append(frame)
        if lost(s, dead, tick + len(frames), track, ground) or len(frames) > len(keys) + 300:
            return False, s, down, frames
    return abs(s[0] - goal[0]) <= 3 and abs(s[1] - goal[1]) <= 1, s, down, frames


ARRIVED, STUCK_THERE, LATE = range(3)


@compiled
def _go_on(nodes: list, first: int, top: int, pace: Pace, track: Track, ground: ph.Ground) -> tuple:
    """The beam search from node `first` on, until a run is at the flag (the last node then), all of
    them are stuck, or too late. `top`: how far the best one was before. Returns (which, top)."""
    k = pace.stride
    end = len(track.path) - 1
    beam, tick = [first], nodes[first][9]
    top_tick = tick
    while tick < pace.limit:
        found = [(0.0, nodes[first])]
        found.clear()
        places = {}  # key -> where in `found`
        arrived = (0, 0.0)
        arrival = nodes[first]
        for n in beam:
            s, i, costs = nodes[n][:3]
            jumps = ph.can_jump_at(s, ground)
            for m in (1, -1, 0):
                for jump in (False, True):
                    for dash in (False, True):
                        if jump and not jumps or dash and s[ph.DASH] != 0:
                            continue
                        t = ph.jump(s, ground) if jump else s
                        t = ph.press_dash(t) if dash else t
                        hit, over, down = 0, False, False
                        for f in range(1, k + 1):
                            t, down, dead = ph.update(t, m, ground)
                            over = lost(t, dead, tick + f, track, ground)
                            if over:
                                break
                            if at_flag(t, track.flag):
                                hit = f
                                break
                        if over:
                            continue
                        cost = costs + JUMP * jump + pace.dash * dash
                        if m and s[ph.LASTM] and m != s[ph.LASTM]:
                            cost += TURN
                        elif not m and not down:
                            cost += TURN / 2
                        if into_foe(t, track):
                            cost += FOE * k
                        if hit:
                            if i > end - pace.skip and (not arrived[0] or (hit, cost) < arrived):
                                arrived, arrival = (hit, cost), (t, i, cost, n, m, jump, dash, hit, down, tick + hit)
                            continue
                        j = along(t, i, pace.skip, track)
                        score, key = _score(t, j, cost, track), _alike(t, j)
                        node = (t, j, cost, n, m, jump, dash, k, down, tick + k)
                        if key not in places:
                            places[key] = len(found)
                            found.append((score, node))
                        elif score > found[places[key]][0]:
                            found[places[key]] = (score, node)
        if arrived[0]:
            nodes.append(arrival)
            return ARRIVED, top
        tick += k
        beam = _best(nodes, found, pace.beam)
        if beam and nodes[beam[0]][1] > top:
            top, top_tick = nodes[beam[0]][1], tick
        if not beam or tick - top_tick > STUCK:
            return STUCK_THERE, top
    return LATE, top


class Search:
    """One beam search through a course at one pace."""

    def __init__(self, course: Course, dash: float, step: int, beam: int, limit: int, skip: int = SKIP):
        self.c = course
        self.pace = Pace(float(dash), step, beam, limit, skip)
        start = course.start
        for _ in range(LEAD_IN):
            start = ph.apply_frame(start, *STAND, course.solids)[0]
        self.nodes = _first_node(ph.typed(start), LEAD_IN)
        self.ways: Dict[int, tuple] = {0: (STAND,) * LEAD_IN}  # node -> its frames, where it is no step of the beam
        self.tried: set = set()

    def frames_to(self, n: int) -> List[Frame]:
        parts: List[tuple] = []
        while n >= 0:
            _s, _i, _costs, parent, m, jump, dash, k, _down, _tick = _node(self.nodes, n)
            parts.append(self.ways[n] if n in self.ways else ((m, jump, dash),) + ((m, False, False),) * (k - 1))
            n = parent
        return [f for part in reversed(parts) for f in part]

    def run(self) -> Optional[List[Frame]]:
        n: Optional[int] = 0
        top = 0
        while n is not None:
            how, top = _go_on(self.nodes, n, top, self.pace, self.c.track, ph.ground_of(self.c.solids))
            if how == ARRIVED:
                return self.frames_to(len(self.nodes) - 1)
            if how == LATE:
                return None
            n = self._retrace(top)
            if n is None:
                n = self._rescue(top)
            if n is not None:
                top = max(top, _node(self.nodes, n)[1])
        return None

    def _way(self, s: tuple, i: int, n: int, frames: List[Frame], down: bool, tick: int) -> int:
        """A new node: from node `n` along `frames` to `s`, which is at tick `i` of the route."""
        new = _add_node(self.nodes, ph.typed(s), i, _node(self.nodes, n)[2], n, down, tick)
        self.ways[new] = tuple(frames)
        return new

    def _retrace(self, top: int) -> Optional[int]:
        """Over what holds the beam up at `top` the way the route does it: a run that
        was where the route stands before it does what the route does from there."""
        c = self.c
        after = next(
            (b for b in range(top + 24, len(c.states)) if standing(c.states[b]) and not c.states[b][ph.AIR]), None
        )
        if after is None:
            return None
        for at in range(top, max(0, top - RETRACE), -1):
            there = c.states[at]
            if (at, after) in self.tried or not standing(there) or there[ph.AIR]:
                continue
            self.tried.add((at, after))
            near = [(n, _node(self.nodes, n)) for n in self._near(at, 120, there, 24, 1, still=True)]
            # Whole px are what counts for the walls, but the fraction adds up: the nearest ones first
            near.sort(
                key=lambda e: (round(abs((e[1][0][0] - there[0] + 0.5) % 1 - 0.5), 1), e[1][9] + abs(e[1][0][ph.DASH]))
            )
            for n, _ in near[:6]:
                for wait in range(0, 180, 15) if c.jets or c.solids.moves else (0,):
                    new = self._as_the_route(n, at, after, wait)
                    if new is not None:
                        return new
        return None

    def _near(self, at: int, ticks: int, place: tuple, dx: float, dy: float, still: bool = False) -> List[int]:
        return _near_nodes(self.nodes, at, ticks, *map(float, (*place[:2], dx, dy)), still)

    def _as_the_route(self, n: int, at: int, after: int, wait: int) -> Optional[int]:
        c, (s, *_, tick) = self.c, _node(self.nodes, n)
        there, goal = ph.typed(c.states[at]), ph.typed(c.states[after])
        keys = _keys(c.frames[at:after])
        arrives, s, down, frames = _as_from(s, tick, there, goal, keys, wait, c.track, ph.ground_of(c.solids))
        if not arrives:
            return None
        return self._way(s, after, n, frames, down, tick + len(frames))

    def _rescue(self, top: int) -> Optional[int]:
        """Over what holds the beam up at `top`: a run that was at one of the stops
        before it goes on with the planner's search, from stop to stop."""
        stops = self.c.stops
        if not stops:
            return None
        ahead = next((k for k, (at, _) in enumerate(stops) if at > top - 12), len(stops) - 1)
        for goal in range(ahead, min(ahead + 2, len(stops))):
            for k in range(ahead - 1, max(-2, ahead - 5), -1):
                if (k, goal) in self.tried:
                    continue
                self.tried.add((k, goal))
                at = stops[k][0] if k >= 0 else 0
                there = {n: _node(self.nodes, n) for n in self._near(at, 80, self.c.path[at], 26, 9)}
                if not there:
                    continue
                first = min(there, key=lambda n: there[n][9] + abs(there[n][0][ph.DASH]) * 0.5)
                ready = min(there, key=lambda n: (there[n][0][ph.DASH] != 0, there[n][9]))
                for n in dict.fromkeys((first, ready)):
                    new = self._guided(n, k + 1, goal)
                    if new is not None:
                        return new
        return None

    def _guided(self, n: int, first: int, last: int) -> Optional[int]:
        c = self.c
        s, *_, down, tick = _node(self.nodes, n)
        frames: List[Frame] = []
        for _at, goal in c.stops[first : last + 1]:
            for how in RESCUES:
                res = SegmentSearch(s, goal, c.solids, kill_y=c.solids.kill_y, **how).next_arrival()
                if res is not None:
                    break
            if res is None:
                return None
            for frame in res.frames:
                s, down, dead = ph.apply_frame(s, *frame, c.solids)
                frames.append(frame)
                if c.lost(s, dead, tick + len(frames)):
                    return None
        return self._way(s, c.stops[last][0], n, frames, down, tick + len(frames))


@compiled_reader
def _stands(s: tuple) -> bool:
    """On the ground and not thrown by a dash. (Gravity lets go of the ground: it is
    touched every BEAT ticks only, with a fraction of a pixel in between.)"""
    return s[ph.AIR] < BEAT and 0 <= s[ph.VY] < 0.45 and s[ph.VX] == 0 and abs(s[ph.DASH]) <= DASH_MIN_ACTIVE_ABS


standing = interpreted(_stands)


def _places_to_rest(course: Course, frames: List[Frame]) -> Tuple[List[int], List[int]]:
    """The ticks before which the run could stand for a while: where it is about to
    leave the ground it has been on for a moment, and all the others."""
    s, calm, last = course.start, 0, 0
    offs, others = [], []
    for k, frame in enumerate(frames):
        if standing(s) and not course.into_foe(s):
            calm += 1
            if calm >= 8 and s[ph.AIR] == 0 or calm > 8 and (frame[1] or frame[2]):
                last = k
                others.append(k)
                if frame[1] or frame[2]:
                    offs.append(k)
        else:
            if calm >= 8 and last and last not in offs:
                offs.append(last)
            calm = 0
        s = ph.apply_frame(s, *frame, course.solids)[0]
    return offs, others


def with_rests(course: Course, frames: List[Frame], total: int) -> Optional[List[Frame]]:
    """The run stretched to `total` ticks: it stands at the start, and at takeoffs
    spread over the level, before a test rather than after it."""
    spare = total - len(frames)
    if spare < 0:
        return None
    lead = min(spare, LEAD_IN) if frames[0] != STAND else 0
    spare -= lead
    offs, others = _places_to_rest(course, frames)
    # (longer rests, and rests on the way, only where there are too few takeoffs)
    for places, longest in ((offs, REST_MAX), (others, REST_MAX), (others, 3 * REST_MAX)):
        fewest = max(1 if longest == REST_MAX else 2, -(-spare // longest), min(round(spare / 60), 12)) if spare else 0
        for n in range(fewest, min(len(places), fewest + 12) + 1):
            for shift in (0.0, 0.25, -0.25, 0.45):
                picks: List[int] = []
                for q in range(n):  # the place nearest to an even spread
                    want = len(frames) * (q + 1 + shift) / (n + 1)
                    left = [k for k in places if all(abs(k - p) >= 20 for p in picks)]
                    if left:
                        picks.append(min(left, key=lambda k: abs(k - want)))
                if len(picks) < n:
                    continue
                beats, odd = divmod(spare, BEAT)
                rests = {k: BEAT * (beats // n + (q < beats % n)) for q, k in enumerate(sorted(picks))}
                for off in (-1, *rests) if odd else (-1,):  # where the odd ticks do no harm
                    out = [STAND] * (lead + (odd if off < 0 else 0))
                    for k, frame in enumerate(frames):
                        out += [STAND] * (rests.get(k, 0) + (odd if off == k else 0))
                        out.append(frame)
                    if not _play(course, out, total):
                        return out
                if not spare:
                    return None
    return _rests_by_the_clock(course, [STAND] * lead + frames, total)


def _rests_by_the_clock(course: Course, frames: List[Frame], total: int) -> Optional[List[Frame]]:
    """Where a rest anywhere makes it miss a platform later on: one after the other,
    each as long as the clock of the level lets it be."""
    until = time.time() + FITTING
    for turn in range(6):
        run, rested = frames, [0]
        while len(run) < total and time.time() < until:
            spare = total - len(run)
            offs, others = _places_to_rest(course, run)
            places = offs + others[turn::6]
            # Far from the other rests first, and not always in the same order
            places = [k for k in places if all(abs(k - p) > 60 for p in rested[1:])]
            places.sort(key=lambda k: -min(abs(k - p) for p in rested) * (1 + (k * (turn * 7 + 3)) % 10 / 10))
            lengths = [spare] if spare <= REST_MAX else range(REST_MAX, REST_MIN - 1, -BEAT)
            if spare <= 2 * REST_MAX and spare > REST_MAX:
                lengths = [spare - spare // 2, *lengths]
            longer = None
            for n in lengths:
                for k in places[:24]:
                    out = run[:k] + [STAND] * n + run[k:]
                    if time.time() < until and not _play(course, out, len(out)):
                        longer = out
                        rested = [p + n if p > k else p for p in rested] + [k + n]
                        break
                if longer:
                    break
            if not longer:
                break
            run = longer
        if len(run) == total and not _play(course, run, total):
            return run
    return None


@compiled
def _played(s: tuple, keys: np.ndarray, track: Track, ground: ph.Ground) -> tuple:
    """How a run with these keys (move, jump, dash per tick) ends: (why, tick, x, y)."""
    stepped_on = np.full(len(track.crumbling), -(10**9))  # per tile, if it crumbles: the tick it gave way
    for k in range(len(keys)):
        tick = k + 1
        s, down, dead = _frame(s, int(keys[k, 0]), keys[k, 1] != 0, keys[k, 2] != 0, ground)
        x, y = int(s[0]), int(s[1])
        # To the replica the crumbling blocks are solid all the time
        for bx in ((x - 1) // ph.TS, (x + ph.PW) // ph.TS):
            for by in ((y - 1) // ph.TS, (y + ph.PH // 2) // ph.TS, (y + ph.PH) // ph.TS):
                block = ph.tile(ground, bx, by)
                if not track.crumbling[block]:
                    continue
                age = tick - stepped_on[block]
                if CRUMBLE_DELAY - 2 <= age <= CRUMBLE_DELAY + CRUMBLE_RETURN + 2:
                    return "fallen", tick, bx, by
                if age > CRUMBLE_DELAY and down and by == (y + ph.PH) // ph.TS:
                    stepped_on[block] = tick
        if lost(s, dead, tick, track, ground):
            return "dead", tick, x, y
        if at_flag(s, track.flag):
            return "flag", tick, x, y
    return "", 0, 0, 0


def _play(course: Course, frames: List[Frame], total: int) -> List[str]:
    """What is wrong with a run that is to touch the flag at tick `total`."""
    ground = ph.ground_of(course.solids)
    why, tick, x, y = _played(ph.typed(course.start), _keys(frames), course.track, ground)
    if why == "fallen":
        return [f"is at the block {(x, y)} at tick {tick}, which has fallen by then"]
    if why == "dead":
        return [f"dies at tick {tick} at ({x}, {y})"]
    if why == "flag":
        if tick != total or tick != len(frames):
            return [f"is at the flag at tick {tick} of {len(frames)}, gold is {total}"]
        return check_route(course.map.tilemap, course.spawn, frames, course.solids)
    return ["does not reach the flag"]


def pack(frames: List[Frame]) -> List[List[int]]:
    """[ticks, move, jump, dash] per stretch of the same keys, as the plans keep them."""
    out: List[List[int]] = []
    for m, j, d in frames:
        if out and not j and not d and out[-1][1] == m:
            out[-1][0] += 1
        else:
            out.append([1, m, int(j), int(d)])
    return out


def unpack(inputs: List[List[int]]) -> List[Frame]:
    frames: List[Frame] = []
    for n, m, j, d in inputs:
        frames.append((m, bool(j), bool(d)))
        frames += [(m, False, False)] * (n - 1)
    return frames


def load_runs() -> Dict[str, Any]:
    return json.loads(RUNS_PATH.read_text(encoding="utf-8")) if RUNS_PATH.exists() else {}


def save_runs(runs: Dict[str, Any]) -> None:
    lines = [f'"{k}":{json.dumps(runs[k], separators=(",", ":"))}' for k in sorted(runs, key=int)]
    RUNS_PATH.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8")


def problems(level: int, run: Optional[dict]) -> List[str]:
    """Why `run` is no run to gold in the level as it is now (none: it is)."""
    if run is None:
        return ["has no run"]
    if run["map"] != play_hash(map_path(level)):
        return ["was found on another state of the map"]
    return _play(Course(level), unpack(run["inputs"]), gold_frames(level))


def _faster(level: int, known: List[List[Frame]], total: int) -> Optional[List[Frame]]:
    """A run to gold from the last of the `known` ones, which are all too slow. It is
    searched along once more: it tells better than the plan how far along a place is,
    and the next one saves what it lost on the way. And what one of them does better
    than another is put together."""
    course = Course(level)
    for pace in REFINE:
        while True:
            course.follow(known[-1])
            course.stops = []  # (they count in ticks of the plan)
            found = Search(course, *pace, len(known[-1]) - 1).run()
            if found is None:
                break
            known.append(found)
            if _in_time(found, total):
                return _in_time(found, total)
    while (spliced := _splice(course, known)) is not None:
        known.insert(0, spliced)  # (the last one stays the one to go on from)
        if _in_time(spliced, total):
            return _in_time(spliced, total)
    return None


def _in_time(frames: List[Frame], total: int) -> Optional[List[Frame]]:
    """The run if it is fast enough for gold, if need be without standing at the start."""
    over = max(0, -(-(len(frames) - total) // BEAT) * BEAT)
    return frames[over:] if frames[:over] == [STAND] * over else None


def _splice(course: Course, known: List[List[Frame]]) -> Optional[List[Frame]]:
    """A run faster than all of `known`: one that gets to a place earlier goes on there as another did."""

    def stands(frames: List[Frame]) -> Dict[int, tuple]:
        s, out = course.start, {}
        for k, frame in enumerate(frames, 1):
            s = ph.apply_frame(s, *frame, course.solids)[0]
            if standing(s) and not s[ph.AIR]:
                out[k] = s
        return out

    def there(s: tuple, goal: tuple) -> float:
        """Ticks from standing at `s` to standing at `goal` with the dash as ready."""
        walk = abs(s[0] - goal[0])
        return walk + max(0, abs(s[ph.DASH]) - abs(goal[ph.DASH]) - walk)

    best: Optional[List[Frame]] = None
    length = min(map(len, known))
    rests = [stands(frames) for frames in known]
    for frames, goals in zip(known, rests, strict=True):
        for other, starts in zip(known, rests, strict=True):
            if other is frames:
                continue
            by_floor: Dict[int, List[int]] = {}
            for b, s in starts.items():
                by_floor.setdefault(int(s[1]), []).append(b)
            for a, goal in goals.items():
                near = [b for b in by_floor.get(int(goal[1]), ()) if abs(starts[b][0] - goal[0]) < 24]
                if not near:
                    continue
                b = min(near, key=lambda b: b + there(starts[b], goal))
                if b + there(starts[b], goal) + len(frames) - a >= length:
                    continue
                s, new = starts[b], other[:b]
                while abs(goal[0] - s[0]) >= 0.5 or abs(s[ph.DASH]) > abs(goal[ph.DASH]) or s[ph.AIR]:
                    dx = goal[0] - s[0]
                    frame = STAND if abs(dx) < 0.5 else (1 if dx > 0 else -1, False, False)
                    s = ph.apply_frame(s, *frame, course.solids)[0]
                    new = [*new, frame]
                    if len(new) > b + 100:
                        break
                new = new + frames[a:]
                if len(new) < length and not _play(course, new, len(new)):
                    best, length = new, len(new)
    return best


def solve(level: int) -> Tuple[int, Optional[dict], str]:
    """The run to gold of `level`, and a line about it."""
    began = time.time()
    course, total = Course(level), gold_frames(level)
    slow: List[List[Frame]] = []  # too slow for gold
    runs: List[Tuple[int, str, List[Frame]]] = []  # found and not yet fitted to the gold time
    if not _play(course, course.frames, len(course.frames)) and len(course.frames) + LEAD_IN <= total:
        runs.append((len(course.frames), "the plan", course.frames))
    # Where gold is far slower than the route, no run that cuts it short: it shows the way
    short = len(course.frames) <= 0.8 * total
    hurry = len(course.frames) > 1.1 * total
    paces = sorted(PACES, key=lambda pace: abs(pace[0] - 12)) if hurry else PACES
    tries = [(pace, NO_SKIP if short else SKIP) for pace in paces]
    calmer = [(pace, NO_SKIP) for pace in CALM]
    while tries or runs:
        runs.sort(reverse=True)
        while runs and (runs[0][0] > CLOSE_ENOUGH * total or not tries or time.time() - began > SECONDS):
            length, how, frames = runs.pop(0)
            full = with_rests(course, frames, total)
            if full is not None:
                text = f"{length} of {total} ticks ({how}), {time.time() - began:.0f} s"
                return level, {"map": play_hash(map_path(level)), "inputs": pack(full)}, text
        if tries:
            pace, skip = tries.pop(0)
            found = Search(course, *pace, round(SLOWER * total), skip).run()
            if found is not None and len(found) > total:
                slow.append(found)
                found = _faster(level, slow, total)
            if found is not None:
                runs.append((len(found), "a dash at {}, {} ticks a step".format(*pace), found))
                if len(found) <= CLOSE_ENOUGH * total:  # it would stand about for long
                    tries, calmer = calmer + tries, []
    return level, None, f"no run to gold in {time.time() - began:.0f} s"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Find the companions' runs to gold (tools/worlds/gold_runs.json).")
    parser.add_argument("levels", nargs="*", type=int, help="these levels; without, those whose run does not fit")
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--check", action="store_true", help="only say which runs do not fit their level")
    args = parser.parse_args(argv)
    from tools import gen_gold_ghosts  # (it reads the runs with this module)

    runs = {k: v for k, v in load_runs().items() if int(k) in levels()}
    todo = args.levels or [i for i in levels() if problems(i, runs.get(str(i)))]
    if args.check:
        wrong = {i: p for i in todo if (p := problems(i, runs.get(str(i))))}
        for i, why in wrong.items():
            print(f"level {i}: the companion's run to gold {why[0]}")
        if wrong:
            print("Run: python -m tools.gold_runs (and add what it changed)")
            return 1
        return gen_gold_ghosts.main(["--check"])
    failed = 0
    with Pool(args.jobs) as pool:
        for level, run, text in pool.imap_unordered(solve, todo):
            print(f"level {level}: {text}", flush=True)
            if run is None:
                failed += 1
            else:
                runs[str(level)] = run
                save_runs(runs)
    return gen_gold_ghosts.main([]) or (1 if failed else 0)


if __name__ == "__main__":
    # As the module, not as "__main__": what is compiled and kept names the classes it uses
    from tools import gold_runs

    sys.exit(gold_runs.main())
