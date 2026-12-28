"""Plan the routes of the levels and save their plans.

    data/maps/<id>.json (tiles + route) -> planner -> tools/worlds/plans/<id>.json

A level's map file is its only source, drawn in the editor (python editor.py
<id>) or by code (tools/worlds/builder.py). From the file alone: plan the route
in map_data.route with the exact physics replica (fails loudly at the first
unreachable waypoint), check it against the flame jets' beat and the crumbling
blocks (tools/worlds/hazard_check.py) and save the input plan for the real-game
bot. The map itself is only written with --hearts, which puts new hearts along
the route (tools/worlds/hearts.py) in place of those that are there.

With --assess, each level's difficulty is measured right after its route is
planned: the timing windows of its elements and the calibrated time to the
first clear (tools/worlds/windows), then the previous noise metric
(tools/worlds/assess), which is the loop for balancing a level.

Usage:
    python -m tools.worlds.plan [ids, default: every map with a route]
        [--preview DIR] [--no-plan] [--assess] [--jobs N] [--hearts]
"""

from __future__ import annotations

import argparse
import contextlib
import io
import os
import sys
from dataclasses import dataclass

from scripts import map_format
from tools.worlds import physics as ph
from tools.worlds.mapfile import MAPS_DIR, MapLevel, level_id
from tools.worlds.planner import simulate
from tools.worlds.route import RouteResult, plan_route, save_plan


def routed_maps(maps_dir: str = MAPS_DIR) -> list[int]:
    """The numbered maps whose file holds a route."""
    out = []
    for name in os.listdir(maps_dir):
        stem, ext = os.path.splitext(name)
        if ext != ".json" or not stem.lstrip("-").isdigit():
            continue
        if map_format.load(os.path.join(maps_dir, name))["map_data"].get("route"):
            out.append(int(stem))
    return sorted(out)


@dataclass
class Planned:
    """A map's route planned from its file: the plan, the path of the player's
    hitbox (top left, px, from the spawn) and what the hazard check found."""

    res: RouteResult
    trail: list
    problems: list


def plan_map(
    ml: MapLevel, verbose: bool = True, cache=None, keep: dict | None = None, told=None, tries: tuple | None = None
) -> Planned:
    """Plan `ml`'s route with the physics replica and check it against the flame
    jets' beat and the crumbling blocks (tools/worlds/hazard_check.py). Saves
    nothing: `plan_level` and the editor save the plan themselves. `keep`, `told`, `tries`:
    see `plan_route`."""
    solids = ml.solids()
    spawn_px = ml.spawn_px
    res = plan_route(
        solids,
        spawn_px,
        ml.route,
        ml.kill_y(),
        verbose=verbose,
        tries=tries,
        cache=cache,
        tiles=ml.tilemap,
        keep=keep,
        told=told,
    )
    trail = [spawn_px] + [
        (s[ph.X], s[ph.Y]) for _i, s, _d, _dead in simulate(ph.spawn_state(*spawn_px, solids), res.frames, solids)
    ]
    problems: list = []
    if res.ok:
        from tools.worlds.hazard_check import check_route

        problems = check_route(ml.tilemap, spawn_px, res.frames, solids)
    return Planned(res, trail, problems)


def _hearts(ml: MapLevel, frames: list, segments: list) -> None:
    """Place the hearts along the planned route (tools/worlds/hearts.py) and save the map again."""
    from tools.worlds.hearts import place

    spots = place(ml, frames, segments)
    ml.save()
    print(f"  hearts: {len(spots)} at {spots}")


def plan_level(map_id: int, args) -> int:
    """Plan (and optionally assess / preview) one level from its map file; prints
    its report. Returns 1 if its route fails, else 0."""
    ml = MapLevel.load(map_id)
    st = ml.stats()
    guides = sum(1 for w in ml.route if w.guide)
    print(
        f"level {map_id}: {ml.path} size {st['size']} tiles {st['tiles']} enemies {st['enemies']} "
        f"coins {st['coins']} waypoints {st['waypoints']} ({guides} guides)"
    )
    if not ml.route:
        print("  no route in map_data.route (tools/worlds/draft.py makes a first one)")
        return 1
    if ml.spawn_tile is None:
        print("  no player spawner in the map")
        return 1
    if args.hearts:
        gone = ml.remove_hearts()
        if gone:
            print(f"  hearts: took out the {len(gone)} there were at {gone}")
    trail = None
    res = None
    failed = 0
    if not args.no_plan:
        spawn_px = ml.spawn_px
        planned = plan_map(ml)
        res, trail = planned.res, planned.trail
        jumps = sum(1 for f in res.frames if f[1])
        dashes = sum(1 for f in res.frames if f[2])
        status = "OK" if res.ok else f"FAILED at waypoint {res.failed_at}"
        print(
            f"  route {status}: {len(res.frames)} frames ({len(res.frames) / 60:.1f} s), {jumps} jumps, "
            f"{dashes} dashes, planned in {res.seconds:.1f} s"
        )
        print(f"  planner: {res.summary()}")
        for line in planned.problems:
            print(f"  hazard {line}")
        if planned.problems:
            failed = 1
        if res.ok:
            save_plan(map_id, spawn_px, res.frames, ml.route, res.segments)
            if args.hearts:
                _hearts(ml, res.frames, [(start, n) for _label, start, n, _exp in res.segments])
            if args.assess:
                from tools.worlds.assess import print_details, profile
                from tools.worlds.windows import print_summary, profile_map

                print("  elements (most forgiving way, narrowest window in frames):")
                print_summary(profile_map(map_id, verbose=True))
                r = profile(map_id, 2.0, 24, 30, sections=True, times=True)
                print(f"  previous metric: {r['fails_per_run']} fails per run (assess, sigma 2)")
                print_details(r)
        else:
            failed = 1
    elif args.hearts:  # no new plan: the hearts follow the saved one
        from tools.worlds.route import load_plan

        plan = load_plan(map_id)
        _hearts(ml, plan["frame_list"], plan["segments"])
    if args.preview:
        os.makedirs(args.preview, exist_ok=True)
        from tools.worlds.preview import render

        render(ml.path, os.path.join(args.preview, f"level_{map_id}.png"), args.scale, ml.route, trail)
    return failed


def _job(item) -> tuple:
    map_id, args = item
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        failed = plan_level(map_id, args)
    return map_id, failed, buf.getvalue()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("levels", nargs="*", type=level_id)
    ap.add_argument("--preview", default=None, help="directory for overview PNGs")
    ap.add_argument("--no-plan", action="store_true")
    ap.add_argument("--scale", type=float, default=0.5)
    ap.add_argument("--assess", action="store_true", help="measure difficulty and play time after planning")
    ap.add_argument("--jobs", type=int, default=1, help="levels planned at once (processes)")
    ap.add_argument(
        "--hearts", action="store_true", help="also place hearts along the routes (replaces those on the maps)"
    )
    args = ap.parse_args()
    if not args.levels:
        args.levels = routed_maps()

    if args.jobs <= 1 or len(args.levels) <= 1:
        return 1 if sum(plan_level(map_id, args) for map_id in args.levels) else 0
    from concurrent.futures import ProcessPoolExecutor

    failures = 0
    with ProcessPoolExecutor(max_workers=min(args.jobs, len(args.levels))) as pool:
        for _map_id, failed, text in pool.map(_job, [(m, args) for m in args.levels]):
            print(text, end="", flush=True)
            failures += failed
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
