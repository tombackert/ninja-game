"""Make the gold-pace companion ghosts the game shows from their runs.

Each campaign level with a gold medal and no boss has a run that touches the
flag at exactly the gold time (tools/worlds/gold_runs.json, found by
tools/gold_runs.py). This plays it in ``tools/worlds/physics.py`` and keeps its
places and poses, one tick of the run per tick of the game, as keyframes in
``data/gold_ghosts.json`` for ``CompanionGhost`` (``scripts/replay.py``).

Usage:
    python -m tools.gen_gold_ghosts
    python -m tools.gen_gold_ghosts --check
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

from scripts.constants import DASH_MIN_ACTIVE_ABS
from tools import campaign, gold_runs
from tools.worlds import physics as ph
from tools.worlds.mapfile import MapLevel
from tools.worlds.planner import SegmentSearch, Waypoint

OUTPUT_PATH = Path("data/gold_ghosts.json")
VERSION = 2
LESSON_STAND = 24  # ticks the shadow of a lesson stands before it starts
LEAP_TOP = 28  # ticks from a jump to its top
LOOK_BACK = 24  # ticks it has to stand still for to look back at the player
TURN = 10  # ticks after it stops and before it goes on that it still looks ahead
MAX_GAP = 30  # at most 0.5 s between samples even on straight flat runs
MAX_ERR_PX = 0.6  # max linear-interpolation error between keyframes (px)
ACTIONS: Tuple[str, ...] = ("idle", "run", "jump", "fall", "dash", "wall_slide", "swim")
_ACTION_INDEX = {name: i for i, name in enumerate(ACTIONS)}


def _infer_action(state: tuple, move_x: int, water: dict) -> str:
    """Mirror Player.update animation choice from a physics replica state."""
    if water and ph.water_at(state[ph.X], state[ph.Y], water)[0] is not None:
        return "swim"
    if abs(state[ph.DASH]) > DASH_MIN_ACTIVE_ABS:
        return "dash"
    if state[ph.WALL]:
        return "wall_slide"
    if state[ph.AIR] > 4:
        return "jump" if state[ph.VY] < 0 else "fall"
    if move_x != 0 or abs(state[ph.VX]) > 0.05:
        return "run"
    return "idle"


def _pack_flags(action: str, flip: bool) -> int:
    return (_ACTION_INDEX[action] << 1) | (1 if flip else 0)


def _looks_back(frames: List[Tuple[int, bool, bool]], grounded: List[bool]) -> List[bool]:
    """Where the companion, standing for a while, turns round to whoever follows."""
    back = [False] * len(frames)
    start = 0
    for k in range(len(frames) + 1):
        if k < len(frames) and frames[k] == (0, False, False) and grounded[k]:
            continue
        if start > 0 and k - start >= LOOK_BACK:  # (at the start nobody is behind it)
            for i in range(start + TURN, k - TURN):
                back[i] = True
        start = k + 1
    return back


def build_level_track(level_id: int, run: Dict[str, Any]) -> Dict[str, Any]:
    """Play ``run`` in ``level_id`` and return its compact ghost track."""
    course = gold_runs.Course(level_id)
    return _track(course.solids, course.start, gold_runs.unpack(run["inputs"]))


def _track(solids: Any, start: tuple, frames: List[Tuple[int, bool, bool]]) -> Dict[str, Any]:
    """The places and poses of a run of `frames` from `start`."""
    state = start
    water = solids.water
    states, grounded = [], []
    for m, j, d in frames:
        state, _down, _dead = ph.apply_frame(state, m, j, d, solids)
        states.append(state)
        grounded.append(gold_runs.standing(state))
    back = _looks_back(frames, grounded)

    # Tick 0: standing at the start
    raw: List[Tuple[int, float, float, int]] = [
        (0, float(start[ph.X]), float(start[ph.Y]), _pack_flags("idle", bool(start[ph.FLIP])))
    ]
    for k, state in enumerate(states):
        act = _infer_action(state, frames[k][0], water)
        flags = _pack_flags(act, bool(state[ph.FLIP]) != back[k])
        raw.append((k + 1, float(state[ph.X]), float(state[ph.Y]), flags))

    # Downsample to keyframes while keeping every action/flip transition exact
    # and bounding linear-interpolation position error to MAX_ERR_PX.
    last_idx = len(raw) - 1
    keyframes: List[Tuple[int, int, int, int]] = [(raw[0][0], round(raw[0][1]), round(raw[0][2]), raw[0][3])]
    last_emitted = 0

    def _within_err(start: int, end: int) -> bool:
        t0, x0, y0, _ = raw[start]
        t1, x1, y1, _ = raw[end]
        span = t1 - t0
        if span <= 1:
            return True
        for k in range(start + 1, end):
            tk, xk, yk, _ = raw[k]
            u = (tk - t0) / span
            if abs(xk - (x0 + (x1 - x0) * u)) > MAX_ERR_PX or abs(yk - (y0 + (y1 - y0) * u)) > MAX_ERR_PX:
                return False
        return True

    def _emit(idx: int) -> None:
        t, x, y, flags = raw[idx]
        keyframes.append((t, round(x), round(y), flags))

    for i in range(1, last_idx):
        prev_flags = raw[i - 1][3]
        cur_flags = raw[i][3]
        if cur_flags != prev_flags:
            if i - 1 > last_emitted:
                _emit(i - 1)
                last_emitted = i - 1
            _emit(i)
            last_emitted = i
        elif (i - last_emitted) >= MAX_GAP or not _within_err(last_emitted, i):
            emit = i - 1 if i - 1 > last_emitted else i
            _emit(emit)
            last_emitted = emit
    if last_idx > last_emitted:
        _emit(last_idx)

    # Flat delta-encoded stream: start=[x0, y0, flags0], d=[dt, dx, dy, flags, ...]
    t_prev, x_prev, y_prev, f0 = keyframes[0]
    deltas: List[int] = []
    for t, x, y, flags in keyframes[1:]:
        deltas.extend((t - t_prev, x - x_prev, y - y_prev, flags))
        t_prev, x_prev, y_prev = t, x, y

    return {
        "gold_frames": len(frames),
        "start": [keyframes[0][1], keyframes[0][2], f0],
        "d": deltas,
    }


def _leap(start: tuple, stop: Waypoint, solids: Any) -> List[Tuple[int, bool, bool]]:
    """Run up, jump, dash at the top and land on `stop`, or [] if that is too far: the
    latest jump that leaves the ground, as far as it goes."""
    side = 1 if stop.x0 * ph.TS > start[ph.X] else -1
    for run_up in range(90, 0, -2):
        state, down, moves = start, True, []
        for tick in range(run_up + 120):
            if tick == run_up and not down:
                break  # over the edge already
            move = (side, tick == run_up, tick == run_up + LEAP_TOP)
            state, down, dead = ph.apply_frame(state, *move, solids)
            moves.append(move)
            if dead:
                break
            if tick > run_up + LEAP_TOP and stop.contains(state, down):
                return moves
    return []


def build_lessons(level_id: int) -> Dict[str, Any]:
    """The moves a level's hints have shown (scripts/lessons.py): stop of the route ->
    track of the way there from the stop before. A move with "[dash]" in its words is a leap
    with a dash at the top, every other one goes without."""
    ml = MapLevel.load(level_id)
    wanted = {h["show"]: h["text"] for h in ml.data["map_data"].get("hints", ()) if h.get("show")}
    if not wanted:
        return {}
    solids, texts = ml.solids(), campaign.load_strings()[campaign.LANGUAGE]
    labels = [stop.label for stop in ml.route]
    tracks = {}
    for label, text in wanted.items():
        k = labels.index(label)
        before = ml.route[k - 1]
        x = (before.x0 + before.x1 + 1) / 2 * ph.TS - ph.PW / 2
        start = ph.spawn_state(x, (before.y1 + 1) * ph.TS - ph.PH, solids)
        way = [gold_runs.STAND] * LESSON_STAND
        state = start
        for frame in way:
            state = ph.apply_frame(state, *frame, solids)[0]
        if "[dash]" in texts[text]:
            move = _leap(state, ml.route[k], solids)
        else:
            search = SegmentSearch(
                state, ml.route[k], solids, weight=5.0, field=True, across=True, allow_dash=False, kill_y=ml.kill_y()
            )
            found = search.next_arrival()
            move = found.frames if found else []
        if not move:
            raise ValueError(f"level {level_id}: no way to show {text!r}, from {before.label!r} to {label!r}")
        tracks[label] = _track(solids, start, [*way, *move])
    return tracks


def build_all() -> Dict[str, Any]:
    """Build the ghost track of every level that has a run to gold."""
    runs = gold_runs.load_runs()
    levels = {str(i): build_level_track(i, runs[str(i)]) for i in gold_runs.levels() if str(i) in runs}
    return {
        "version": VERSION,
        "actions": list(ACTIONS),
        "levels": levels,
        "lessons": {str(i): lessons for i in gold_runs.levels() if (lessons := build_lessons(i))},
    }


def serialize(payload: Dict[str, Any]) -> str:
    return json.dumps(payload, separators=(",", ":")) + "\n"


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate data/gold_ghosts.json from the runs to gold.")
    parser.add_argument("--check", action="store_true", help="Exit non-zero if data/gold_ghosts.json is out of date.")
    args = parser.parse_args(argv)

    payload = build_all()
    encoded = serialize(payload)

    if args.check:
        if not OUTPUT_PATH.exists():
            print(f"{OUTPUT_PATH} is missing. Run: python -m tools.gen_gold_ghosts", file=sys.stderr)
            return 1
        if OUTPUT_PATH.read_text(encoding="utf-8") != encoded:
            print(f"{OUTPUT_PATH} is out of date. Run: python -m tools.gen_gold_ghosts", file=sys.stderr)
            return 1
        print(f"{OUTPUT_PATH}: OK ({len(payload['levels'])} levels)")
        return 0

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(encoded, encoding="utf-8")
    total_kf = sum(1 + len(entry["d"]) // 4 for entry in payload["levels"].values())
    kb = len(encoded.encode("utf-8")) / 1024
    print(f"Wrote {OUTPUT_PATH}: {len(payload['levels'])} levels, {total_kf} keyframes ({kb:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
