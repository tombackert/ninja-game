"""Cut the title screen's clips: data/menu/clips.json.

    python tools/gen_menu_clips.py            # every level
    python tools/gen_menu_clips.py 11 14      # only these (the others are kept)
    python tools/gen_menu_clips.py --stale    # only levels that changed since their clips were cut

The main menu plays a few seconds of a real level behind its rows
(scripts/menu_demo.py). This tool finds those seconds in runs through each
level as it is today:

- your own runs first (data/replays, not in git): a person playing looks like
  one. Most are older than the level, so a moment counts only if its inputs
  alone take the ninja where the recording went. A level without a recording
  here keeps the clips it has as long as they are clean;
- in a world where your runs give fewer than CLIPS_PER_WORLD clips, the best
  moments of its levels' planned routes (tools/worlds/plans), which the level
  tools keep passing on the newest version of every level.

Every moment of CLIP_FRAMES frames that is fit to look at (no more than
MAX_TURNS turns, no standing about, nothing of the last part of a level: the
menu should not show how it ends) is played the way the menu plays it: the
level fresh, the RNG seeded, every enemy, bullet and trap live and the ninja
as easy to hurt as in play. It is out if the ninja is hit or falls, leaves
the run's path (MAX_OFF_PATH), reaches the flag or opens an item block
(what is in it depends on the player's Armory). What is left is rated by its
action: enemies killed, jumps and air time, ground covered. Each level keeps
its best CLIPS_PER_LEVEL clips that do not overlap, with the name of the map
they were cut from (map_format.play_hash): once the level changes, the menu
leaves them out and tests/test_menu_demo.py asks to cut new ones.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from multiprocessing import Pool
from typing import Iterable, Iterator, NamedTuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("NINJA_GAME_TESTING", "1")

import pygame  # noqa: E402

from scripts import map_format  # noqa: E402

RUN_FILES = (
    os.path.join("data", "replays", "{level}.json"),
    os.path.join("data", "replays", "last_runs", "{level}.json"),
)

CLIP_FRAMES = 420  # 7 s, the fade out included
SPOILER_TAIL = 0.25  # the last quarter of a run is never shown
START_EVERY = 10  # frames between candidate starts
SEEDS = 4  # what the enemies do: tries per candidate
MAX_OFF_PATH = 8.0  # px the ninja may be off the run's path: farther, it is another run
CLIPS_PER_LEVEL = 2  # a few seconds each: enough to tease a level, too little to give it away
CLIPS_PER_WORLD = 3  # with fewer, planned routes fill up: the menu shows every world as often as the next
MAX_TURNS = 4  # direction changes a clip may have: clean scenes, not back and forth
MAX_IDLE = 45  # frames standing about
MIN_SCORE = 5.0  # less happens in it: not worth the title screen


class Run(NamedTuple):
    """One way through a level: the inputs of each frame and where the ninja
    was before some of them (menu_demo.player_state)."""

    frames: list
    states: dict


# --- Runs ----------------------------------------------------------------------


def player_runs(level) -> Iterator[Run]:
    """Your recorded runs, those that say what was pressed (replay.exact_actions)."""
    from scripts.menu_demo import PLAYER_STATE
    from scripts.replay import exact_actions

    for pattern in RUN_FILES:
        try:
            with open(pattern.format(level=level)) as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if not exact_actions(data):
            continue
        left = right = False
        frames = []
        for entry in data["inputs"]:
            acts = entry.get("inputs", [])
            for a in acts:
                if a in ("left", "stop_left"):
                    left = a == "left"
                elif a in ("right", "stop_right"):
                    right = a == "right"
            frames.append((int(right) - int(left), "jump" in acts, "dash" in acts, "roll" in acts))
        states = {}
        for tick, snap in data.get("snapshots", {}).items():
            if snap.get("players"):
                p = snap["players"][0]
                names = ("pos", "velocity", "flip", *PLAYER_STATE)
                states[int(tick)] = {k: p[k] for k in names if k in p}
        yield Run(frames, states)


def planned_run(demo, level) -> Iterator[Run]:
    """The level's planned route, played once without enemies to see where it goes."""
    from scripts.menu_demo import player_state
    from tools.worlds.route import load_plan

    try:
        frames = [(m, j, d, False) for m, j, d in load_plan(level)["frame_list"]]
    except OSError:
        return
    g = begin(demo, level, {"start": 0, "seed": 0, "inputs": []}, frames)
    g.enemies.clear()
    states = {}
    while demo.frame < len(frames) and not demo.spoiled and not g.endpoint:
        if not g.hitstop:
            states[demo.frame] = player_state(g.player)
        demo.simulate()
    yield Run(frames, states)


# --- Playing a moment ------------------------------------------------------------


def begin(demo, level, clip: dict, frames: list):
    """Start `frames` in the menu's own demo; its game."""
    demo._start({**clip, "level": level, "inputs": []})
    demo.frames = frames
    return demo.game


def blocks_opened(g) -> int:
    return sum(b["spent"] for b in g.item_blocks.blocks.values())


def rate(demo, level, clip: dict, frames: list, path: dict) -> float | None:
    """Play a clip as the menu does; how much happens in it, None if it is not
    clean. `path`: where the ninja has to be before some of its frames."""
    from scripts.menu_demo import FADE_FRAMES

    g = begin(demo, level, clip, frames)
    enemies, opened = len(g.enemies), blocks_opened(g)
    jumps = air = idle = 0
    x0 = g.player.pos[0]
    while demo.frame < len(frames):
        f, p = demo.frame, g.player
        if f in path and max(abs(a - b) for a, b in zip(p.pos, path[f]["pos"])) > MAX_OFF_PATH:
            return None
        ground = p.collisions["down"]
        demo.simulate()
        if demo.spoiled or g.endpoint:
            return None
        if demo.frame == f:  # hit-stop holds the picture: a kill
            if f < FADE_FRAMES:
                return None  # nobody sees it, the clip is still fading in
            continue
        jumps += ground and not p.collisions["down"] and p.velocity[1] < 0
        air += not ground
        idle += ground and frames[f][0] == 0
    if idle > MAX_IDLE or blocks_opened(g) != opened:
        return None
    kills = enemies - len(g.enemies)
    return 4 * kills + 1.5 * jumps + air / 60 + abs(g.player.pos[0] - x0) / 60 - 3 * turns(frames) - idle / 10


def turns(frames: list) -> int:
    moves = [f[0] for f in frames if f[0]]
    return sum(a != b for a, b in zip(moves, moves[1:]))


def moments(run: Run) -> Iterator[int]:
    """Where a clip of `run` could start: on the ground or in the water, not mid-dash."""
    usable = int(len(run.frames) * (1 - SPOILER_TAIL)) - CLIP_FRAMES
    last = -START_EVERY
    for s in sorted(run.states):
        st = run.states[s]
        if s > usable:
            break
        if s - last < START_EVERY or st.get("dashing") or st.get("air_time", 0) > 4:
            continue
        if turns(run.frames[s : s + CLIP_FRAMES]) <= MAX_TURNS:
            last = s
            yield s


def best_clips(demo, level, source: str, runs: Iterable[Run]) -> list:
    """The best clips of a level's runs that do not overlap."""
    from scripts import menu_demo as md

    rated = []
    for run in runs:
        for s in moments(run):
            frames = run.frames[s : s + CLIP_FRAMES]
            path = {t - s: st for t, st in run.states.items() if s <= t < s + CLIP_FRAMES}
            for k in range(SEEDS):
                clip = {"start": s, "seed": level * 1000000 + s * 10 + k, "state": run.states[s]}
                v = rate(demo, level, clip, frames, path)
                if v is not None and v >= MIN_SCORE:
                    rated.append((v, clip, frames))
    rated.sort(key=lambda r: -r[0])
    kept: list = []
    for v, clip, frames in rated:
        if len(kept) < CLIPS_PER_LEVEL and all(abs(clip["start"] - c["start"]) >= CLIP_FRAMES for c in kept):
            cut = {
                "id": f"{level}-{clip['start']}",
                "level": level,
                "map": map_name(level),
                "world": md.world_of(level),
            }
            kept.append({**cut, "source": source, **clip, "inputs": md.compress(frames), "score": round(v, 2)})
    return kept


def map_name(level) -> str:
    return map_format.play_hash(os.path.join("data", "maps", f"{level}.json"))


def clips_for(job: tuple) -> list:
    """A level's clips from `source`: "player" (your runs) or "plan"."""
    from scripts import menu_demo as md

    level, source = job
    pygame.init()
    if pygame.display.get_surface() is None:
        pygame.display.set_mode((1280, 720))
    demo = md.MenuDemo([{"level": level, "map": map_name(level), "seed": 0, "inputs": []}])
    with demo._own_randomness():
        if source == "plan":
            return best_clips(demo, level, source, planned_run(demo, level))
        runs = list(player_runs(level))
        if runs:
            return best_clips(demo, level, source, runs)
        shipped = [c for c in md.load_clips() if c["level"] == level and c.get("source") == source]
        return [
            c for c in shipped if md.on_newest_map(c) and rate(demo, level, c, md.expand(c["inputs"]), {}) is not None
        ]


def main(argv: list) -> int:
    from scripts import menu_demo as md
    from scripts.level_cache import list_levels

    ap = argparse.ArgumentParser(description="Cut the title screen's clips.")
    ap.add_argument("levels", nargs="*", type=int, help="only these levels (the others' clips are kept)")
    ap.add_argument("--stale", action="store_true", help="only levels that changed since their clips were cut")
    args = ap.parse_args(argv)
    shipped = list(md.load_clips())
    levels = args.levels or list_levels()
    if args.stale:
        levels = sorted({c["level"] for c in shipped if not md.on_newest_map(c)})
    clips = [c for c in shipped if c["level"] not in levels]

    def cut(jobs: list) -> list:
        found = []
        for (level, source), new in zip(jobs, pool.imap(clips_for, jobs)):
            found.extend(new)
            starts = ", ".join(f"frame {c['start']} ({c['score']})" for c in new) or "no clip"
            print(f"level {level:2d} ({md.world_of(level)}, {source}): {starts}", flush=True)
        return found

    with Pool() as pool:
        clips += cut([(level, "player") for level in levels])
        missing = Counter(dict.fromkeys(md.WORLDS, CLIPS_PER_WORLD))
        missing.subtract(c["world"] for c in clips)
        shown = {c["level"] for c in clips}
        bare = [level for level in list_levels() if missing[md.world_of(level)] > 0 and level not in shown]
        for c in sorted(cut([(level, "plan") for level in bare]), key=lambda c: -c["score"]):
            if missing[c["world"]] > 0:
                missing[c["world"]] -= 1
                clips.append(c)
    clips.sort(key=lambda c: (c["level"], c["start"]))
    os.makedirs(os.path.dirname(md.CLIPS_FILE), exist_ok=True)
    with open(md.CLIPS_FILE, "w") as f:
        json.dump({"clip_frames": CLIP_FRAMES, "clips": clips}, f, separators=(",", ":"))
    print(f"{md.CLIPS_FILE}: {len(clips)} clips")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
