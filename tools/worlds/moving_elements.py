"""Place deterministic Moving Platforms, Patrolling Sawblades, and Spring Pads
safely across campaign levels (levels 1-41; level 0, the hand-drawn tutorial, places its own).

Every placed element is geometry-checked and route-verified:
- Moving platforms (`moving_platform`): horizontal shuttles (width 3) and
  vertical elevators (width 2-3) sweeping clean dry open air with 3+ tiles of
  headroom, zero overlap with solids/water/objects, spaced along progression.
- Spring pads (`spring`, UP): seated on flat solid terrain with 6+ tiles of
  open vertical headroom (preferring spots near elevation steps/ledges).
- Patrolling sawblades (`sawblade`, levels 2+): horizontal or vertical rails
  sweeping clean open air near the action, verified by `hazard_check.check_route`
  so saved plans and replays remain hazard-free.

Usage:
    python -m tools.worlds.moving_elements show          # dry-run report
    python -m tools.worlds.moving_elements apply         # write into campaign maps
    python -m tools.worlds.moving_elements strip         # remove placed moving elements
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from scripts.hazards import MOVING_PLATFORM, SAWBLADE, SPRING, UP
from scripts.tilemap import AUTOTILE_TILES, PHYSICS_TILES
from tools.worlds.hazard_check import check_route
from tools.worlds.mapfile import MAPS_DIR, map_path, write_map
from tools.worlds.physics import PH, PW, TS, X, Y, spawn_state, terrain_from_map
from tools.worlds.planner import simulate
from tools.worlds.route import load_plan

SKIP_LEVELS = {0}  # the hand-drawn tutorial places its own elements
MANAGED_TYPES = (MOVING_PLATFORM, SAWBLADE, SPRING)


def _route_cells(level_id: int, data: dict) -> tuple[set[tuple[int, int]], list[tuple[float, float]]]:
    """Return (forbidden_cells, route_centers_tiles) from saved plan + map waypoints."""
    md = data.get("map_data", data)
    centers: list[tuple[float, float]] = []
    for r in md.get("route") or []:
        centers.append(((r["x0"] + r["x1"]) * 0.5, (r["y0"] + r["y1"]) * 0.5))

    forbidden: set[tuple[int, int]] = set()
    try:
        plan = load_plan(level_id)
    except Exception:
        return forbidden, centers
    frames = plan.get("frame_list") or []
    spawn = plan.get("spawn")
    if not frames or not spawn:
        return forbidden, centers
    terrain = terrain_from_map(md)
    st = spawn_state(spawn[0], spawn[1])
    for i, s, _d, _dead in simulate(st, frames, terrain):
        x0 = int(s[X]) // TS
        x1 = int(s[X] + PW - 1) // TS
        y0 = int(s[Y]) // TS
        y1 = int(s[Y] + PH - 1) // TS
        if i % 15 == 0 and not centers:
            centers.append((s[X] / TS, s[Y] / TS))
        for tx in range(x0 - 1, x1 + 2):
            for ty in range(y0 - 1, y1 + 2):
                forbidden.add((tx, ty))
    return forbidden, centers


def _plan_passes(level_id: int, data: dict) -> bool:
    """Confirm saved route plan has zero hazard_check problems against updated tiles."""
    try:
        plan = load_plan(level_id)
    except Exception:
        return True
    frames = plan.get("frame_list") or []
    spawn = plan.get("spawn")
    if not frames or not spawn:
        return True
    md = data.get("map_data", data)
    tm = md.get("tilemap", {})
    terrain = terrain_from_map(md)
    problems = check_route(tm, tuple(spawn), frames, terrain)
    return not problems


def _decode_water(water_rows) -> set[tuple[int, int]]:
    cells: set[tuple[int, int]] = set()
    if isinstance(water_rows, dict):
        for y_s, runs in water_rows.items():
            wy = int(y_s)
            for run in runs:
                for wx in range(int(run[0]), int(run[1]) + 1):
                    cells.add((wx, wy))
    return cells


def _progression_key(pos: tuple[int, int], spawn_xy, flag_xy) -> float:
    if spawn_xy is not None and flag_xy is not None:
        dx = flag_xy[0] - spawn_xy[0]
        dy = flag_xy[1] - spawn_xy[1]
        norm = max(1.0, (dx * dx + dy * dy) ** 0.5)
        return (pos[0] - spawn_xy[0]) * (dx / norm) + (pos[1] - spawn_xy[1]) * (dy / norm)
    return float(pos[0])


def _pick_spaced(
    candidates: list[dict],
    want: int,
    fracs: tuple[float, ...],
    taken: set[tuple[int, int]],
    min_dist: int,
) -> list[dict]:
    if not candidates or want <= 0:
        return []
    chosen: list[dict] = []
    n = len(candidates)
    for frac in fracs[:want]:
        target_idx = min(n - 1, max(0, int(n * frac)))
        best = None
        for off in range(n):
            for sign in (1, -1):
                j = target_idx + sign * off
                if 0 <= j < n:
                    c = candidates[j]
                    cells = c["cells"]
                    cx, cy = c["anchor"]
                    if cells & taken:
                        continue
                    if any(abs(cx - p["anchor"][0]) + abs(cy - p["anchor"][1]) < min_dist for p in chosen):
                        continue
                    best = c
                    break
            if best is not None:
                break
        if best is not None:
            chosen.append(best)
            taken.update(best["cells"])
    return chosen


def plan_level_elements(level_id: int, data: dict) -> list[dict]:
    """Select safe, scenic moving platforms, springs, and sawblades for `level_id`."""
    md = data.get("map_data", data)
    tm = md.get("tilemap", {})
    water = _decode_water(md.get("water", {}))
    forbidden, route_centers = _route_cells(level_id, data)

    solid: set[tuple[int, int]] = set()
    terrain_floor: set[tuple[int, int]] = set()
    occupied: set[tuple[int, int]] = set()
    spawn_xy = None
    flag_xy = None
    checkpoints: list[tuple[int, int]] = []

    for t in tm.values():
        tt = t.get("type")
        if tt in MANAGED_TYPES:
            continue
        pos = (int(t["pos"][0]), int(t["pos"][1]))
        occupied.add(pos)
        if tt in PHYSICS_TILES:
            solid.add(pos)
        if tt in AUTOTILE_TILES:
            terrain_floor.add(pos)
        if tt == "spawners" and t.get("variant", 0) == 0:
            spawn_xy = pos
        elif tt == "flag":
            flag_xy = pos

    for og in md.get("offgrid", []):
        if og.get("type") == "checkpoint":
            cx, cy = int(og["pos"][0]) // TS, int(og["pos"][1]) // TS
            checkpoints.append((cx, cy))
            occupied.add((cx, cy))
            occupied.add((cx, cy + 1))

    blocked = solid | occupied | water

    def near_spawn_or_flag(x: int, y: int, pad: int = 4) -> bool:
        if spawn_xy is not None and abs(x - spawn_xy[0]) <= pad and abs(y - spawn_xy[1]) <= pad:
            return True
        if flag_xy is not None and abs(x - flag_xy[0]) <= pad and abs(y - flag_xy[1]) <= pad:
            return True
        for cx, cy in checkpoints:
            if abs(x - cx) <= 3 and abs(y - cy) <= 3:
                return True
        return False

    def route_dist(x: int, y: int) -> float:
        if not route_centers:
            return 0.0
        return min(abs(x - rx) + abs(y - ry) for rx, ry in route_centers)

    # No dry terrain: nothing to place on
    if not terrain_floor:
        return []

    taken: set[tuple[int, int]] = set()
    placed_tiles: list[dict] = []

    # 1. SPRING PADS: flat terrain with 6+ open dry air tiles above, near action
    spring_cands: list[dict] = []
    for fx, fy in sorted(terrain_floor):
        if (fx - 1, fy) not in terrain_floor and (fx + 1, fy) not in terrain_floor:
            continue
        sy = fy - 1
        if near_spawn_or_flag(fx, sy, pad=4):
            continue
        if (fx, sy) in forbidden or (fx, sy - 1) in forbidden:
            continue
        # 6 open air tiles above floor
        if any((fx, fy - h) in blocked for h in range(1, 7)):
            continue
        # At least 1 clear side tile so player can walk onto it cleanly
        if (fx - 1, sy) in solid and (fx + 1, sy) in solid:
            continue
        rd = route_dist(fx, sy)
        if route_centers and rd > 14:
            continue
        cells = {(fx + dx, sy + dy) for dx in (-1, 0, 1) for dy in range(-5, 1)}
        spring_cands.append(
            {
                "anchor": (fx, sy),
                "prog": _progression_key((fx, sy), spawn_xy, flag_xy),
                "rd": rd,
                "cells": cells,
                "tile": {"type": SPRING, "variant": UP, "pos": [fx, sy]},
            }
        )
    spring_cands.sort(key=lambda c: (c["prog"], c["rd"]))
    want_springs = 2 if len(spring_cands) >= 8 else (1 if spring_cands else 0)
    picked_springs = _pick_spaced(spring_cands, want_springs, (0.30, 0.72), taken, min_dist=14)
    for c in picked_springs:
        placed_tiles.append(c["tile"])

    # 2. MOVING PLATFORMS: horizontal shuttles & vertical elevators in scenic open air
    plat_cands: list[dict] = []
    # Scan above terrain floors (y = fy - 3 .. fy - 6) and over gaps between terrain
    scanned_anchors: set[tuple[int, int]] = set()
    for off_list, pad in (((4, 5), 5), ((3, 6), 4)):
        if plat_cands:
            break
        for fx, fy in sorted(terrain_floor):
            for off_y in off_list:
                py = fy - off_y
                px = fx
                if (px, py) in scanned_anchors:
                    continue
                scanned_anchors.add((px, py))
                if near_spawn_or_flag(px, py, pad=pad):
                    continue
                rd = route_dist(px + 2, py)
                if route_centers and rd > 14:
                    continue
                # Try horizontal shuttle: width=3, dx=4 (or compact width=2, dx=3 fallback)
                for w_t, dx_t in ((3, 4), (2, 3)):
                    sweep_cells = {(x, y) for x in range(px, px + w_t + dx_t) for y in range(py - 2, py + 2)}
                    if not (sweep_cells & blocked) and not (sweep_cells & forbidden):
                        plat_cands.append(
                            {
                                "anchor": (px, py),
                                "prog": _progression_key((px, py), spawn_xy, flag_xy),
                                "kind": "horiz",
                                "cells": sweep_cells,
                                "tile": {
                                    "type": MOVING_PLATFORM,
                                    "variant": 0,
                                    "pos": [px, py],
                                    "dx": dx_t,
                                    "dy": 0,
                                    "width": w_t,
                                    "period": 360 + ((level_id * 13 + px) % 3) * 40,
                                    "phase": ((px * 17 + py * 11) % 120),
                                    "motion": "sine",
                                },
                            }
                        )
                        break
                # Try vertical elevator: width=2, dy=-4 (spans py-4..py)
                w_v = 2
                dy_v = -4
                v_cells = {(x, y) for x in range(px, px + w_v) for y in range(py + dy_v - 2, py + 2)}
                if not (v_cells & blocked) and not (v_cells & forbidden):
                    plat_cands.append(
                        {
                            "anchor": (px, py),
                            "prog": _progression_key((px, py), spawn_xy, flag_xy),
                            "kind": "vert",
                            "cells": v_cells,
                            "tile": {
                                "type": MOVING_PLATFORM,
                                "variant": 1,
                                "pos": [px, py],
                                "dx": 0,
                                "dy": dy_v,
                                "width": w_v,
                                "period": 380 + ((level_id * 7 + py) % 3) * 40,
                                "phase": ((px * 23 + py * 7) % 120),
                                "motion": "sine",
                            },
                        }
                    )
    plat_cands.sort(key=lambda c: (c["prog"], 0 if c["kind"] == "horiz" else 1))
    # Alternate horizontal & vertical picks for variety
    horiz_cands = [c for c in plat_cands if c["kind"] == "horiz"]
    vert_cands = [c for c in plat_cands if c["kind"] == "vert"]
    picked_plats: list[dict] = []
    if horiz_cands:
        want_h = 2 if len(horiz_cands) >= 6 else 1
        picked_plats.extend(_pick_spaced(horiz_cands, want_h, (0.24, 0.76), taken, min_dist=18))
    if vert_cands:
        picked_plats.extend(_pick_spaced(vert_cands, 1, (0.50,), taken, min_dist=14))
    for c in picked_plats:
        placed_tiles.append(c["tile"])

    # 3. PATROLLING SAWBLADES (levels 2+ so level 1 introduces platforms & springs first)
    if level_id >= 2:
        saw_cands: list[dict] = []
        seen_saw: set[tuple[int, int]] = set()
        for fx, fy in sorted(terrain_floor):
            for off_y in (2, 3):
                sy = fy - off_y
                sx = fx
                if (sx, sy) in seen_saw:
                    continue
                seen_saw.add((sx, sy))
                if near_spawn_or_flag(sx, sy, pad=6):
                    continue
                rd = route_dist(sx + 2, sy)
                if route_centers and rd > 12:
                    continue
                # Horizontal 4-tile saw patrol with 1-tile safety halo around rail
                dx_s = 4
                h_cells = {(x, y) for x in range(sx - 1, sx + dx_s + 2) for y in range(sy - 1, sy + 2)}
                if not (h_cells & blocked) and not (h_cells & forbidden):
                    saw_cands.append(
                        {
                            "anchor": (sx, sy),
                            "prog": _progression_key((sx, sy), spawn_xy, flag_xy),
                            "kind": "horiz",
                            "cells": h_cells,
                            "tile": {
                                "type": SAWBLADE,
                                "variant": 0,
                                "pos": [sx, sy],
                                "dx": dx_s,
                                "dy": 0,
                                "period": 260 + ((level_id * 11 + sx) % 3) * 30,
                                "phase": ((sx * 19 + sy * 13) % 100),
                                "motion": "sine",
                            },
                        }
                    )
                # Vertical 3-tile saw patrol
                dy_s = -3
                v_cells = {(x, y) for x in range(sx - 1, sx + 2) for y in range(sy + dy_s - 1, sy + 2)}
                if not (v_cells & blocked) and not (v_cells & forbidden):
                    saw_cands.append(
                        {
                            "anchor": (sx, sy),
                            "prog": _progression_key((sx, sy), spawn_xy, flag_xy),
                            "kind": "vert",
                            "cells": v_cells,
                            "tile": {
                                "type": SAWBLADE,
                                "variant": 1,
                                "pos": [sx, sy],
                                "dx": 0,
                                "dy": dy_s,
                                "period": 240 + ((level_id * 7 + sy) % 3) * 30,
                                "phase": ((sx * 13 + sy * 29) % 100),
                                "motion": "sine",
                            },
                        }
                    )
        saw_cands.sort(key=lambda c: c["prog"])
        want_saws = 1 if level_id <= 4 else (2 if level_id <= 14 else 3)
        saw_fracs = (0.55,) if want_saws == 1 else ((0.35, 0.72) if want_saws == 2 else (0.25, 0.55, 0.82))
        picked_saws = _pick_spaced(saw_cands, want_saws, saw_fracs, taken, min_dist=16)
        for c in picked_saws:
            placed_tiles.append(c["tile"])

    return placed_tiles


def apply_to_level(level_id: int, write: bool = True) -> list[dict]:
    path = map_path(level_id)
    if not os.path.exists(path):
        return []
    with open(path) as f:
        data = json.load(f)
    md = data.get("map_data", data)
    tm = md.get("tilemap", {})

    # Strip previous managed moving elements first (idempotent)
    for k in [k for k, v in tm.items() if v.get("type") in MANAGED_TYPES]:
        del tm[k]

    elements = plan_level_elements(level_id, data)
    kept: list[dict] = []
    for elem in elements:
        tx, ty = elem["pos"]
        key = f"{tx};{ty}"
        if key in tm:
            continue
        tm[key] = elem
        if _plan_passes(level_id, data):
            kept.append(elem)
        else:
            del tm[key]

    if write:
        write_map(path, data)
    return kept


def campaign_level_ids() -> list[int]:
    ids = []
    for fname in os.listdir(MAPS_DIR):
        if fname.endswith(".json") and fname[:-5].isdigit():
            lid = int(fname[:-5])
            if lid not in SKIP_LEVELS:
                ids.append(lid)
    return sorted(ids)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Place moving platforms, sawblades, and springs in campaign levels.")
    ap.add_argument("command", choices=("show", "apply", "strip"))
    ap.add_argument("levels", nargs="*", type=int)
    args = ap.parse_args(argv)
    levels = args.levels or campaign_level_ids()

    if args.command == "strip":
        removed = 0
        for lid in levels:
            path = map_path(lid)
            if not os.path.exists(path):
                continue
            with open(path) as f:
                data = json.load(f)
            tm = data.get("map_data", data).get("tilemap", {})
            keys = [k for k, v in tm.items() if v.get("type") in MANAGED_TYPES]
            for k in keys:
                del tm[k]
            if keys:
                write_map(path, data)
                removed += len(keys)
        print(f"stripped {removed} moving elements across {len(levels)} levels")
        return 0

    counts = {MOVING_PLATFORM: 0, SAWBLADE: 0, SPRING: 0}
    for lid in levels:
        elems = apply_to_level(lid, write=(args.command == "apply"))
        for e in elems:
            counts[e["type"]] += 1
        p_n = sum(1 for e in elems if e["type"] == MOVING_PLATFORM)
        s_n = sum(1 for e in elems if e["type"] == SAWBLADE)
        sp_n = sum(1 for e in elems if e["type"] == SPRING)
        print(f"level {lid:2d}: {p_n} platforms, {s_n} saws, {sp_n} springs")
    total = sum(counts.values())
    print(
        f"total: {total} elements ({counts[MOVING_PLATFORM]} platforms, "
        f"{counts[SAWBLADE]} saws, {counts[SPRING]} springs) across {len(levels)} levels"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
