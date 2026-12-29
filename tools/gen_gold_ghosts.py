"""Generate gold-pace companion ghost tracks for the campaign.

Each non-boss campaign level with a gold medal target gets a compact,
keyframed trajectory in ``data/gold_ghosts.json`` simulated from its verified
route plan (``tools/worlds/plans/<id>.json``) using ``tools/worlds/physics.py``.
At runtime ``CompanionGhost`` (``scripts/replay.py``) paces the track so the
world's companion silhouette reaches the flag at the exact gold target time.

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
from scripts.level_info import chapters, level_info
from tools.worlds import physics as ph
from tools.worlds.mapfile import MapLevel
from tools.worlds.route import load_plan

OUTPUT_PATH = Path("data/gold_ghosts.json")
VERSION = 1
MAX_GAP = 30  # at most 0.5 s between samples even on straight flat runs
MAX_ERR_PX = 0.6  # max linear-interpolation error between keyframes (px)
ACTIONS: Tuple[str, ...] = ("idle", "run", "jump", "fall", "dash", "wall_slide", "swim")
_ACTION_INDEX = {name: i for i, name in enumerate(ACTIONS)}


def _infer_action(state: tuple, move_x: int, water: dict) -> str:
    """Mirror Player.update animation choice from a physics replica state."""
    if water and ph.water_at(state[ph.X], state[ph.Y], water) is not None:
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


def build_level_track(level_id: int) -> Dict[str, Any]:
    """Simulate ``level_id``'s planned route and return its compact ghost track."""
    info = level_info(level_id)
    ml = MapLevel.load(level_id)
    solids = ml.solids()
    plan = load_plan(level_id)
    frames = plan["frame_list"]

    state = ph.spawn_state(*plan["spawn"], solids)
    raw: List[Tuple[int, float, float, int]] = []
    water = solids.water

    # Frame 0: standing at spawn
    raw.append((0, float(state[ph.X]), float(state[ph.Y]), _pack_flags("idle", bool(state[ph.FLIP]))))
    for tick, (m, j, d) in enumerate(frames, start=1):
        state, _down, _dead = ph.apply_frame(state, m, j, d, solids)
        act = _infer_action(state, m, water)
        raw.append((tick, float(state[ph.X]), float(state[ph.Y]), _pack_flags(act, bool(state[ph.FLIP]))))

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

    gold_frames = max(1, round(info.gold_ms * 60 / 1000))
    return {
        "gold_frames": gold_frames,
        "src_frames": max(1, len(frames)),
        "start": [keyframes[0][1], keyframes[0][2], f0],
        "d": deltas,
    }


def build_all() -> Dict[str, Any]:
    """Build gold ghost tracks for every non-solo campaign level with a gold target."""
    levels: Dict[str, Any] = {}
    for ch in chapters():
        for lid in ch.level_ids:
            info = level_info(lid)
            if info.solo or info.gold_ms <= 0:
                continue
            levels[str(lid)] = build_level_track(lid)
    return {
        "version": VERSION,
        "actions": list(ACTIONS),
        "levels": levels,
    }


def serialize(payload: Dict[str, Any]) -> str:
    return json.dumps(payload, separators=(",", ":")) + "\n"


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate data/gold_ghosts.json from verified route plans.")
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
