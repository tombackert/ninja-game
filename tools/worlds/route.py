"""Plan a level's intended route with the physics replica.

Runs the planner waypoint by waypoint from the player spawn and returns
the frame-exact input plan (the real-game bot replays it). A waypoint the
planner cannot reach is reported with its label and position, which is how
the level design is iterated until every route segment is playable.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field, replace
from typing import Callable

from tools.worlds import physics as ph
from tools.worlds.planner import WAITING, SegmentResult, SegmentSearch, Waypoint, _arrival_key

PLANS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plans")


@dataclass
class SegmentStat:
    label: str
    tries: list  # (try name, nodes spent, found) per try made, in order
    seconds: float
    arrival: int  # which of the segment's distinct arrivals the route goes on from (F5), from 0

    @property
    def expanded(self) -> int:
        return sum(n for _name, n, _ok in self.tries)

    @property
    def at_limit(self) -> bool:
        """A try ran out of its node budget before the one that found the way."""
        return any(not ok and n >= TRY_LIMITS[name] for name, n, ok in self.tries)


@dataclass
class RouteResult:
    ok: bool
    frames: list = field(default_factory=list)
    segments: list = field(default_factory=list)  # (label, start_frame, n_frames, expanded)
    failed_at: int | None = None
    end: tuple | None = None
    seconds: float = 0.0
    stats: list = field(default_factory=list)  # SegmentStat per planned segment

    @property
    def expanded(self) -> int:
        return sum(st.expanded for st in self.stats)

    def summary(self) -> str:
        used: dict = {}
        for st in self.stats:
            name = next((n for n, _e, ok in st.tries if ok), "none")
            used[name] = used.get(name, 0) + 1
        limit = sum(1 for st in self.stats if st.at_limit)
        later = sum(1 for st in self.stats if st.arrival)
        tries = ", ".join(f"{n} {k}" for n, k in used.items())
        return (
            f"{len(self.stats)} segments, {self.expanded:,} nodes ({tries}); {limit} with a try at its node limit, "
            f"{later} gone on from a later arrival"
        )


# Idle frames before the first input: the game steps once before the bot's
# first key event reaches it (and again after each reload), so a plan
# starts by standing still for a moment, as a player watching the fade-in.
LEAD_IN = 30

# The tries per segment (docs/design/level-building-process.md 3.2): the
# search the routes were first planned with comes first, so easy moves stay as
# they were; then the fixed search (F1 distance field, F2 water key, F3 wait
# for the dash, F4 safe arrival) at weight 5, the search for shafts climbed wall
# to wall (F6) and the fixed one at weight 2; the old weight-2 search is the last
# resort.
FIXES = {"field": True, "water_key": True, "wait": True, "safe": True}
TRIES = (
    ("plain w5", {"weight": 5.0, "max_expand": 20000}),
    ("field w5", {"weight": 5.0, "max_expand": 20000, **FIXES}),
    ("across", {"weight": 1.2, "max_expand": 40000, "durations": (2, 8), "across": True, **FIXES}),
    ("field w2", {"weight": 2.0, "max_expand": 120000, **FIXES}),
    ("plain w2", {"weight": 2.0, "max_expand": 120000}),
)
# In a level with a clock (physics.Terrain.moves) a player waits for the platform before he
# goes, and rides it. The search is poor at that, so these tries stand still a while longer
# each (`idle`) and take larger steps.
RIDE = {"weight": 5.0, "max_expand": 2000, "durations": (3, 10, 30), **FIXES}
RIDES = tuple((f"after {n}", {**RIDE, "idle": n}) for n in range(0, 601, 30))
QUICK = tuple((name, {**kw, "max_expand": 8000}) for name, kw in TRIES[:2])


def tries_for(solids, thorough: bool = True) -> tuple:
    """The searches for a level; without `thorough` only the short ones, which say within
    seconds whether a stop is easy to get to (tools/worlds/craft.py)."""
    rides = RIDES if solids.moves else ()
    if not thorough:
        return QUICK + rides
    return TRIES[:2] + rides + TRIES[2:]


def _worth(tries, s: tuple, wp: Waypoint, solids) -> tuple:
    """`tries` without the waiting where nothing moves, neither here nor at the stop."""
    if not solids.moves or any(
        ph.near_moving(x, y, WAITING, ph.ground_of(solids))
        for x, y in ((s[ph.X], s[ph.Y]), (wp.x0 * ph.TS, wp.y0 * ph.TS), (wp.x1 * ph.TS, wp.y1 * ph.TS))
    ):
        return tries
    return tuple(t for t in tries if "idle" not in t[1])


TRY_LIMITS = {name: kw["max_expand"] for name, kw in RIDES + TRIES}
IDLE = [(0, False, False)]
WAIT_STEP, WAIT_MAX = 6, 240  # frames a segment's start is put off by until its flames and saws let it pass
WAIT_BACK = 4  # segments before it to look for a place to wait
ARRIVALS = 4  # distinct arrivals per waypoint the next segment may start from (F5)


class _Segment:
    """The searches of one segment, kept so a later arrival can be asked for.

    A stop on the track of a moving platform is one to stand in, whether the route says so or
    not: who only jumps through it can neither wait nor ride, and the next stops are out of
    reach. Only where nobody gets to stand there is passing through enough."""

    def __init__(self, start: tuple, wp: Waypoint, solids, kill_y: float, tries=TRIES):
        self.start, self.wp, self.solids, self.kill_y = start, wp, solids, kill_y
        self.tries = tries
        things = getattr(solids, "things", None)
        aboard = things is not None and not wp.ground and wp.on_platform(things.decks)
        goals = (replace(wp, ground=True), wp) if aboard else (wp,)
        self.todo = [(goal, name, kw) for goal in goals for name, kw in tries]
        self.k = 0  # current one of them
        self.search: SegmentSearch | None = None
        self.log: list = []  # (name, nodes, found)
        self.arrivals = 0
        self.seen: set = set()
        self.t = 0.0

    def next(self):
        """The next distinct arrival (a SegmentResult), or None."""
        t0 = time.time()
        try:
            while self.k < len(self.todo):
                goal, name, kw = self.todo[self.k]
                idle = kw.get("idle", 0)
                if self.search is None:
                    start = self._rested(idle)
                    if start is None:  # there is no standing here for so long
                        self.k += 1
                        continue
                    how = {k: v for k, v in kw.items() if k != "idle"}
                    self.search = SegmentSearch(start, goal, self.solids, kill_y=self.kill_y, **how)
                    self.log.append([name, 0, False])
                res = self.search.next_arrival()
                self.log[-1][1] = self.search.expanded
                if res is None:  # this try is spent: the next one
                    self.k += 1
                    self.search = None
                    continue
                key = _arrival_key(res.end)
                if key in self.seen:  # an earlier try arrived alike
                    continue
                self.seen.add(key)
                self.log[-1][2] = True
                self.arrivals += 1
                res.frames = IDLE * idle + res.frames
                return res
            return None
        finally:
            self.t += time.time() - t0

    def _rested(self, idle: int) -> tuple | None:
        """The start after `idle` frames of standing still (None if that is a fall)."""
        s = self.start
        for _ in range(idle):
            s, _down, dead = ph.step(s, 0, self.solids)
            if dead or s[ph.AIR] > 4:
                return None
        return s

    def stat(self, arrival: int) -> SegmentStat:
        return SegmentStat(self.wp.label, [tuple(x) for x in self.log], round(self.t, 2), arrival)


class _Cached(_Segment):
    """A segment whose first arrival came from the cache (tools/worlds/cache.py):
    asked for another one, it searches afresh and passes over the first."""

    def __init__(self, start, wp, solids, kill_y, tries, log):
        super().__init__(start, wp, solids, kill_y, tries)
        self.log = [list(x) for x in log]
        self.arrivals = 1
        self._fresh = None

    def next(self):
        if self._fresh is None:
            self._fresh = _Segment(self.start, self.wp, self.solids, self.kill_y, self.tries)
            self._fresh.next()  # the cached arrival
        res = self._fresh.next()
        self.log, self.t = self._fresh.log, self._fresh.t
        if res is not None:
            self.arrivals += 1
        return res


def _first_arrival(s, wp, solids, kill_y, tries, cache):
    """The segment's search and its first arrival, from the cache when it holds them."""
    if cache is None:
        seg = _Segment(s, wp, solids, kill_y, tries)
        return seg, seg.next()
    from tools.worlds.cache import Probe, input_key

    key = input_key("segment", s, (wp.x0, wp.y0, wp.x1, wp.y1, wp.ground), kill_y, repr(tries))
    hit = cache.get(key, solids)
    if hit is not None:
        frames, end, expanded, log = hit
        seg = _Cached(s, wp, solids, kill_y, tries, log)
        return seg, SegmentResult(True, frames, end, expanded)
    seg = _Segment(s, wp, solids, kill_y, tries)
    with Probe() as probe:
        res = seg.next()
    if res is not None:
        cache.put(key, solids, probe.box(), (res.frames, res.end, res.expanded, [tuple(x) for x in seg.log]))
    return seg, res


def _known(plan: dict | None) -> list:
    """The keys of a plan from stop to stop: (box of the stop, frames) in order."""
    if plan is None:
        return []
    boxes = [(w.x0, w.y0, w.x1, w.y1, w.ground) for w in plan["waypoints"]]
    return [(box, plan["frame_list"][at : at + n]) for box, (at, n) in zip(boxes, plan["segments"], strict=False)]


def _kept(s, wp, solids, kill_y, tries, known: list) -> tuple | None:
    """The segment as it was planned before, if its keys still get from here to the stop."""
    for box, frames in known:
        if box != (wp.x0, wp.y0, wp.x1, wp.y1, wp.ground):
            continue
        end, down, dead = s, False, False
        for f in frames:
            end, down, dead = ph.apply_frame(end, *f, solids)
            if dead or end[ph.Y] > kill_y:
                break
        if not dead and end[ph.Y] <= kill_y and wp.contains(end, down):
            return _Cached(s, wp, solids, kill_y, tries, [("kept", 0, True)]), SegmentResult(True, frames, end, 0)
    return None


def _wait_for_hazards(tiles, spawn_px, frames, segments, end, solids, route) -> tuple[list, list, tuple]:
    """The route so far, with a stop where its last segment meets a burning
    flame or a saw (tools/worlds/hazard_check.py), as a player waits for them:
    before that segment, or up to WAIT_BACK segments earlier where there is no
    footing. The same keys have to get to the same stops of `route` after the wait: platforms
    have moved on by then. Returns frames, segments and the state at the end; unchanged when
    the way is clear at once or no wait helps."""
    from tools.worlds.hazard_check import check_route

    if not tiles or not check_route(tiles, spawn_px, frames, solids, since=segments[-1][1]):
        return frames, segments, end
    for i in range(len(segments) - 1, max(-1, len(segments) - 2 - WAIT_BACK), -1):
        at = segments[i][1]
        s = _play(ph.spawn_state(*spawn_px, solids), frames[:at], solids)
        for wait in range(WAIT_STEP, WAIT_MAX + 1, WAIT_STEP):
            s = _play(s, IDLE * WAIT_STEP, solids)
            last = _gets_there(s, frames, segments[i:], route[i:], solids)
            if last is None:  # no footing here, or the platform is elsewhere
                continue
            waiting = frames[:at] + IDLE * wait + frames[at:]
            if not check_route(tiles, spawn_px, waiting, solids, since=at):
                label, _start, n, nodes = segments[i]
                later = [(lb, start + wait, k, e) for lb, start, k, e in segments[i + 1 :]]
                return waiting, [*segments[:i], (label, at, n + wait, nodes), *later], last
    return frames, segments, end


def _gets_there(s: tuple, frames: list, segments: list, route: list, solids) -> tuple | None:
    """The state at the end of `segments` with their keys, from `s`; None if they miss a stop."""
    for (_label, start, n, _nodes), wp in zip(segments, route, strict=False):
        down = dead = False
        for f in frames[start : start + n]:
            s, down, dead = ph.apply_frame(s, *f, solids)
            if dead:
                return None
        if n and not wp.contains(s, down):
            return None
    return s


def _play(s: tuple, frames: list, solids) -> tuple:
    for f in frames:
        s = ph.apply_frame(s, *f, solids)[0]
    return s


def plan_route(
    solids: set,
    spawn_px: tuple,
    route: list[Waypoint],
    kill_y: float,
    verbose=True,
    tries=None,
    cache=None,
    tiles: dict | None = None,
    keep: dict | None = None,
    told: Callable[[int, int], None] | None = None,
    before: list | None = None,
) -> RouteResult:
    """Inputs from the spawn through every waypoint of `route` in order. Each
    segment runs the `tries` (default: `tries_for`) until one reaches the waypoint; if the next segment
    cannot be planned from there, it is tried from up to ARRIVALS distinct
    arrivals at this waypoint (F5) before the route fails. `cache`: a
    tools.worlds.cache.Store for the segments' first arrivals. `tiles`: the map's
    tiles, for a route that waits for flames and saws (which the search does not see).
    `keep`: a plan (load_plan) of this route before a change of the map: what of it still
    gets there stays, only the rest is searched. `told(done, all)` hears of every stop.
    `before`: the keys already played since the spawn; the route goes on from there."""
    known = _known(keep)
    tries = tries or tries_for(solids)
    t0 = time.time()
    frames: list = IDLE * LEAD_IN if before is None else list(before)
    s = _play(ph.spawn_state(*spawn_px, solids), frames, solids)
    segments, stats = [], []
    prev: _Segment | None = None  # the segment before, for another arrival
    i = 0
    while i < len(route):
        wp = route[i]
        if told is not None:
            told(i, len(route))
        worth = _worth(tries, s, wp, solids)
        seg, res = _kept(s, wp, solids, kill_y, worth, known) or _first_arrival(s, wp, solids, kill_y, worth, cache)
        while res is None and prev is not None and prev.arrivals < ARRIVALS:
            # F5: go on from another arrival at the waypoint before
            alt = prev.next()
            if alt is None:
                break
            _label, start, _n, _exp = segments[-1]
            frames = frames[:start] + alt.frames
            segments[-1] = (prev.wp.label, start, len(alt.frames), alt.expanded)
            stats[-1] = prev.stat(prev.arrivals - 1)
            frames, segments, s = _wait_for_hazards(tiles, spawn_px, frames, segments, alt.end, solids, route)
            seg, res = _first_arrival(s, wp, solids, kill_y, worth, cache)
        if res is None:
            stats.append(seg.stat(0))
            if verbose:
                print(
                    f"  waypoint {i} '{wp.label}' {(wp.x0, wp.y0, wp.x1, wp.y1)} UNREACHED "
                    f"from px {(round(s[0]), round(s[1]))}"
                )
            return RouteResult(False, frames, segments, i, s, time.time() - t0, stats)
        segments.append((wp.label, len(frames), len(res.frames), res.expanded))
        stats.append(seg.stat(0))
        frames, segments, s = _wait_for_hazards(tiles, spawn_px, frames + res.frames, segments, res.end, solids, route)
        prev = seg
        i += 1
    return RouteResult(True, frames, segments, None, s, time.time() - t0, stats)


def save_plan(map_id: int, spawn_px: tuple, frames: list, route: list[Waypoint] = (), segments: list = ()) -> str:
    os.makedirs(PLANS_DIR, exist_ok=True)
    path = os.path.join(PLANS_DIR, f"{map_id}.json")
    # Run-length encoded: [frames, m, jump, dash]
    rle: list = []
    for m, j, d in frames:
        if rle and not j and not d and rle[-1][1] == m:
            rle[-1][0] += 1
        else:
            rle.append([1, m, int(j), int(d)])
    with open(path, "w") as f:
        json.dump(
            {
                "map": map_id,
                "spawn": list(spawn_px),
                "frames": len(frames),
                "inputs": rle,
                "route": [[w.x0, w.y0, w.x1, w.y1, w.ground, w.label] + ([True] if w.guide else []) for w in route],
                "segments": [[start, n] for _label, start, n, _exp in segments],
            },
            f,
        )
    return path


def load_plan(map_id: int) -> dict:
    with open(os.path.join(PLANS_DIR, f"{map_id}.json")) as f:
        data = json.load(f)
    frames = []
    for n, m, j, d in data["inputs"]:
        frames.append((m, bool(j), bool(d)))
        frames.extend([(m, False, False)] * (n - 1))
    data["frame_list"] = frames
    data["waypoints"] = [Waypoint(*w) for w in data.get("route", [])]
    return data
