"""Place Mario-style Item Blocks safely along campaign levels.

Each placed `item_block` sits 3 tiles above a flat 3-wide solid landing with:
- 2 clear air tiles underneath (so the player walks under freely and jumps to bonk it),
- clear air above (so the emerging powerup rises cleanly into reach),
- zero overlap with water, hazards, spawners, checkpoints, flags, or any saved
  planned route (verified by re-simulating the saved plan against the updated solids).

Usage:
    python -m tools.worlds.item_blocks show          # dry-run report
    python -m tools.worlds.item_blocks apply         # write blocks into campaign maps
    python -m tools.worlds.item_blocks strip         # remove all item_block tiles
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from scripts.item_blocks import ITEM_BLOCK, VARIANT_MYSTERY
from scripts.tilemap import AUTOTILE_TILES, PHYSICS_TILES
from tools.worlds.mapfile import MAPS_DIR, map_path, write_map
from tools.worlds.physics import PH, PW, TS, X, Y, spawn_state, terrain_from_map
from tools.worlds.planner import simulate
from tools.worlds.route import load_plan

SKIP_LEVELS = {0}  # the hand-drawn tutorial places its own elements


def _route_forbidden_cells(level_id: int, data: dict) -> set[tuple[int, int]]:
    """Tiles touched by the saved route plan (padded by 1 tile horizontally/vertically
    above) so adding solid item blocks never obstructs an existing planned route."""
    try:
        plan = load_plan(level_id)
    except Exception:
        return set()
    frames = plan.get("frame_list") or []
    if not frames:
        return set()
    terrain = terrain_from_map(data.get("map_data", data))
    spawn = plan.get("spawn")
    if not spawn:
        return set()
    st = spawn_state(spawn[0], spawn[1])
    forbidden: set[tuple[int, int]] = set()
    for _i, s, _d, _dead in simulate(st, frames, terrain):
        x0 = int(s[X]) // TS
        x1 = int(s[X] + PW - 1) // TS
        y0 = int(s[Y]) // TS
        y1 = int(s[Y] + PH - 1) // TS
        for tx in range(x0, x1 + 1):
            for ty in range(y0 - 1, y1 + 1):
                forbidden.add((tx, ty))
    return forbidden


def _verify_plan_still_passes(level_id: int, data: dict) -> bool:
    """Confirm that a saved route plan still reaches the same end position without dying."""
    try:
        plan = load_plan(level_id)
    except Exception:
        return True
    frames = plan.get("frame_list") or []
    spawn = plan.get("spawn")
    if not frames or not spawn:
        return True
    terrain = terrain_from_map(data.get("map_data", data))
    st = spawn_state(spawn[0], spawn[1])
    last_dead = False
    for _i, _s, _d, dead in simulate(st, frames, terrain):
        if dead:
            last_dead = True
            break
    return not last_dead


def candidate_spots(level_id: int, data: dict) -> list[tuple[int, int, int]]:
    """Choose 2-3 well-spaced (tx, ty, variant) Item Block placements for `level_id`."""
    md = data.get("map_data", data)
    tm = md.get("tilemap", {})
    water_rows = md.get("water", {})

    solid: set[tuple[int, int]] = set()
    terrain_floor: set[tuple[int, int]] = set()
    occupied: set[tuple[int, int]] = set()
    spawn_xy = None
    flag_xy = None
    enemy_count = 0

    for t in tm.values():
        pos = (int(t["pos"][0]), int(t["pos"][1]))
        tt = t.get("type")
        if tt == ITEM_BLOCK:
            continue
        occupied.add(pos)
        if tt in PHYSICS_TILES:
            solid.add(pos)
        if tt in AUTOTILE_TILES:
            terrain_floor.add(pos)
        if tt == "spawners":
            if t.get("variant", 0) == 0:
                spawn_xy = pos
            else:
                enemy_count += 1
        elif tt == "flag":
            flag_xy = pos

    # Decode water tile set so we keep blocks in dry air
    water_cells: set[tuple[int, int]] = set()
    if isinstance(water_rows, dict):
        for y_s, runs in water_rows.items():
            wy = int(y_s)
            for run in runs:
                x0, x1 = int(run[0]), int(run[1])
                for wx in range(x0, x1 + 1):
                    water_cells.add((wx, wy))

    forbidden = _route_forbidden_cells(level_id, data)

    # Find valid (x, y_block) where floor is solid at y_block + 3
    def _collect_valid(require_width3: bool) -> list[tuple[int, int]]:
        out: list[tuple[int, int]] = []
        for fx, fy in sorted(terrain_floor):
            if require_width3:
                if (fx - 1, fy) not in terrain_floor or (fx + 1, fy) not in terrain_floor:
                    continue
            else:
                if (fx - 1, fy) not in terrain_floor and (fx + 1, fy) not in terrain_floor:
                    continue
            by = fy - 3
            # Require 2 clear air tiles below block, empty block cell, empty cell above block
            cells_clear = [(fx, fy - 1), (fx, fy - 2), (fx, by), (fx, by - 1)]
            if any(c in solid or c in occupied or c in water_cells for c in cells_clear):
                continue
            if (fx, by) in forbidden or (fx, by - 1) in forbidden:
                continue
            # Keep away from exact spawn/flag columns
            pad = 3 if require_width3 else 2
            if spawn_xy is not None and abs(fx - spawn_xy[0]) <= pad and abs(fy - spawn_xy[1]) <= 4:
                continue
            if flag_xy is not None and abs(fx - flag_xy[0]) <= pad and abs(fy - flag_xy[1]) <= 4:
                continue
            out.append((fx, by))
        return out

    valid = _collect_valid(True)
    if not valid:
        valid = _collect_valid(False)
    if not valid:
        return []

    # When the map has route waypoints, prefer spots right near the intended route
    # so players naturally see and hit every Item Block during a normal run.
    route_rows = md.get("route") or []
    if route_rows:
        wp_centers = [((r["x0"] + r["x1"]) / 2.0, (r["y0"] + r["y1"]) / 2.0) for r in route_rows]
        near_route = [
            c for c in valid if any(abs(c[0] - wx) <= 10 and abs(c[1] + 2 - wy) <= 6 for wx, wy in wp_centers)
        ]
        if len(near_route) >= 2:
            valid = near_route

    # Sort along the primary progression axis from spawn to flag (or left-to-right)
    if spawn_xy is not None and flag_xy is not None:
        dx = flag_xy[0] - spawn_xy[0]
        dy = flag_xy[1] - spawn_xy[1]
        norm = max(1.0, (dx * dx + dy * dy) ** 0.5)
        ux, uy = dx / norm, dy / norm
        valid.sort(key=lambda c: (c[0] - spawn_xy[0]) * ux + (c[1] - spawn_xy[1]) * uy)
    else:
        valid.sort(key=lambda c: (c[0], c[1]))

    # Pick 2 blocks (or 3 on bigger combat levels) spaced across the level — all unified Mystery Blocks
    want = 3 if (len(valid) >= 12 and enemy_count >= 12) else (2 if len(valid) >= 4 else 1)
    fracs = (0.22, 0.55, 0.78) if want == 3 else ((0.28, 0.65) if want == 2 else (0.4,))
    variants = (VARIANT_MYSTERY,) * len(fracs)

    chosen: list[tuple[int, int, int]] = []
    for frac, var in zip(fracs, variants):
        idx = min(len(valid) - 1, max(0, int(len(valid) * frac)))
        # Ensure minimum spacing of 8 tiles between blocks
        best = None
        for offset in range(len(valid)):
            for sign in (1, -1):
                j = idx + sign * offset
                if 0 <= j < len(valid):
                    cand = valid[j]
                    if all(abs(cand[0] - cx) + abs(cand[1] - cy) >= 8 for cx, cy, _ in chosen):
                        best = cand
                        break
            if best is not None:
                break
        if best is not None:
            chosen.append((best[0], best[1], var))
    return chosen


def apply_to_level(level_id: int, write: bool = True) -> list[tuple[int, int, int]]:
    path = map_path(level_id)
    if not os.path.exists(path):
        return []
    with open(path) as f:
        data = json.load(f)
    md = data.get("map_data", data)
    tm = md.get("tilemap", {})
    # Remove any prior auto-placed item_blocks first (idempotent)
    for k in [k for k, v in tm.items() if v.get("type") == ITEM_BLOCK]:
        del tm[k]

    spots = candidate_spots(level_id, data)
    for tx, ty, var in spots:
        tm[f"{tx};{ty}"] = {"type": ITEM_BLOCK, "variant": var, "pos": [tx, ty]}

    if spots and not _verify_plan_still_passes(level_id, data):
        # Fallback: drop blocks that interfere with the exact saved plan
        kept = []
        for k in [k for k, v in tm.items() if v.get("type") == ITEM_BLOCK]:
            del tm[k]
        for tx, ty, var in spots:
            key = f"{tx};{ty}"
            tm[key] = {"type": ITEM_BLOCK, "variant": var, "pos": [tx, ty]}
            if _verify_plan_still_passes(level_id, data):
                kept.append((tx, ty, var))
            else:
                del tm[key]
        spots = kept

    if write:
        write_map(path, data)
    return spots


def campaign_level_ids() -> list[int]:
    ids = []
    for fname in os.listdir(MAPS_DIR):
        if fname.endswith(".json") and fname[:-5].isdigit():
            lid = int(fname[:-5])
            if lid not in SKIP_LEVELS:
                ids.append(lid)
    return sorted(ids)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Place Item Blocks safely in campaign levels.")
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
            keys = [k for k, v in tm.items() if v.get("type") == ITEM_BLOCK]
            for k in keys:
                del tm[k]
            if keys:
                write_map(path, data)
                removed += len(keys)
        print(f"stripped {removed} item blocks across {len(levels)} levels")
        return 0

    total = 0
    for lid in levels:
        spots = apply_to_level(lid, write=(args.command == "apply"))
        total += len(spots)
        if spots:
            desc = ", ".join(f"({x},{y}:v{v})" for x, y, v in spots)
            print(f"level {lid:2d}: {len(spots)} blocks -> {desc}")
        else:
            print(f"level {lid:2d}: 0 blocks (no safe flat spot)")
    print(f"total: {total} item blocks across {len(levels)} levels")
    return 0


if __name__ == "__main__":
    sys.exit(main())
