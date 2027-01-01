"""Cut the title screen's clips: data/menu/clips.json.

    python tools/gen_menu_clips.py            # every level
    python tools/gen_menu_clips.py 11 14      # only these (the others are kept)
    python tools/gen_menu_clips.py --update   # only what today's levels and game ask for

The main menu plays a few seconds of a real level behind its rows
(scripts/menu_demo.py). This tool finds those seconds in runs through each
level as it is today:

- your own runs first (data/replays, not in git): a person playing looks like
  one. Most are older than the level, so a moment counts only if its inputs
  alone take the ninja where the recording went. A level without a recording
  here keeps the clips it has as long as they are clean;
- in a world of the campaign (a chapter of data/levels.json) where your runs
  give fewer than CLIPS_PER_WORLD clips, the best moments of its levels'
  planned routes (tools/worlds/plans), which the level tools keep passing on
  the newest version of every level. A world that gets none this way takes
  the best there is (LENIENT): none is left out.

--update is what keeps the menu right as the game changes. It drops every clip
whose level changed or that is no longer clean, cuts those levels anew and
fills the worlds that lost a clip or have none, a new one too. The commit hook
runs it when levels change (.pre-commit-config.yaml), and the tests fail if it
was needed and not run.

Every moment of CLIP_FRAMES frames that is fit to look at (few turns, no
standing about: STRICT; nothing of the last part of a level: the
menu should not show how it ends) is played the way the menu plays it: the
level fresh, the RNG seeded, every enemy, bullet and trap live and the ninja
as easy to hurt as in play. It is out if the ninja is hit or falls, leaves
the run's path (MAX_OFF_PATH), reaches the flag or opens an item block
(what is in it depends on the player's Armory). What is left is rated by its
action: enemies killed, jumps and air time, ground covered. Each level keeps
its best CLIPS_PER_LEVEL clips that do not overlap, with the name of the map
they were cut from (map_format.play_hash): once the level changes, the menu
leaves them out. Guardians' levels are not shown: a fight is for its player.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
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


class Taste(NamedTuple):
    """What a clip must be like to be worth the title screen."""

    turns: int  # direction changes it may have: clean scenes, not back and forth
    idle: int  # frames standing about
    score: float  # how much has to happen in it (rate)


STRICT = Taste(turns=4, idle=45, score=5.0)
LENIENT = Taste(turns=99, idle=CLIP_FRAMES, score=-999.0)  # for a world that has nothing else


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


def rate(demo, level, clip: dict, frames: list, path: dict, taste: Taste = STRICT) -> float | None:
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
    if idle > taste.idle or blocks_opened(g) != opened:
        return None
    kills = enemies - len(g.enemies)
    score = 4 * kills + 1.5 * jumps + air / 60 + abs(g.player.pos[0] - x0) / 60 - 3 * turns(frames) - idle / 10
    return score if score >= taste.score else None


def turns(frames: list) -> int:
    moves = [f[0] for f in frames if f[0]]
    return sum(a != b for a, b in zip(moves, moves[1:]))


def moments(run: Run, taste: Taste) -> Iterator[int]:
    """Where a clip of `run` could start: on the ground or in the water, not mid-dash."""
    usable = int(len(run.frames) * (1 - SPOILER_TAIL)) - CLIP_FRAMES
    last = -START_EVERY
    for s in sorted(run.states):
        st = run.states[s]
        if s > usable:
            break
        if s - last < START_EVERY or st.get("dashing") or st.get("air_time", 0) > 4:
            continue
        if turns(run.frames[s : s + CLIP_FRAMES]) <= taste.turns:
            last = s
            yield s


def best_clips(demo, level, source: str, runs: Iterable[Run], taste: Taste = STRICT) -> list:
    """The best clips of a level's runs that do not overlap."""
    from scripts.menu_demo import compress

    rated = []
    for run in runs:
        for s in moments(run, taste):
            frames = run.frames[s : s + CLIP_FRAMES]
            path = {t - s: st for t, st in run.states.items() if s <= t < s + CLIP_FRAMES}
            for k in range(SEEDS):
                clip = {"start": s, "seed": level * 1000000 + s * 10 + k, "state": run.states[s]}
                v = rate(demo, level, clip, frames, path, taste)
                if v is not None:
                    rated.append((v, {**clip, "end": list(demo.game.player.pos)}, frames))
    rated.sort(key=lambda r: -r[0])
    kept: list = []
    for v, clip, frames in rated:
        if len(kept) < CLIPS_PER_LEVEL and all(abs(clip["start"] - c["start"]) >= CLIP_FRAMES for c in kept):
            cut = {"id": f"{level}-{clip['start']}", "level": level, "map": map_name(level), "source": source}
            kept.append({**cut, **clip, "inputs": compress(frames), "score": round(v, 2)})
    return kept


def map_name(level) -> str:
    return map_format.play_hash(os.path.join("data", "maps", f"{level}.json"))


def boot(level):
    """The menu's demo on `level`, without a clip."""
    from scripts.menu_demo import MenuDemo

    pygame.init()
    if pygame.display.get_surface() is None:
        pygame.display.set_mode((1280, 720))
    return MenuDemo([{"level": level, "map": map_name(level), "seed": 0, "inputs": []}])


def still_clean(clip: dict) -> dict | None:
    """A shipped clip for today's level and game: as it is, or named after the
    new map if its inputs still lead through it without a hit to the same place
    (most changes to a level are elsewhere in it). None if they do not."""
    from scripts.menu_demo import expand

    level = clip["level"]
    try:
        name, demo = map_name(level), boot(level)
    except (OSError, ValueError):
        return None  # the level is gone
    frames = expand(clip["inputs"])
    with demo._own_randomness():
        for k in range(1 if clip["map"] == name else SEEDS):
            now = {**clip, "map": name, "seed": clip["seed"] + k}
            # (what was good enough when it was cut is not judged again)
            clean = rate(demo, level, now, frames, {}, LENIENT) is not None
            if clean and max(abs(a - b) for a, b in zip(demo.game.player.pos, clip["end"])) <= MAX_OFF_PATH:
                return now
    return None


def clips_for(job: tuple) -> list:
    """A level's clips from `source`, "player" (your runs) or "plan"."""
    level, source, taste = job
    runs = list(player_runs(level)) if source == "player" else None
    if runs == []:
        return []
    demo = boot(level)
    with demo._own_randomness():
        return best_clips(demo, level, source, runs or planned_run(demo, level), taste)


def main(argv: list) -> int:
    from scripts.level_info import chapter_of, chapters, level_info
    from scripts.menu_demo import CLIPS_FILE, load_clips

    ap = argparse.ArgumentParser(description="Cut the title screen's clips.")
    ap.add_argument("levels", nargs="*", type=int, help="cut these levels anew (the others' clips are kept)")
    ap.add_argument("--update", action="store_true", help="keep what is clean on today's levels, cut only the rest")
    args = ap.parse_args(argv)
    worlds = {ch.number: [lv for lv in ch.level_ids if not level_info(lv).solo] for ch in chapters()}
    shown = [lv for levels in worlds.values() for lv in levels]
    shipped = [c for c in load_clips() if c["level"] in shown]
    anew = set(args.levels or ([] if args.update else shown))

    def cut(levels: Iterable[int], source: str, taste: Taste = STRICT) -> list:
        found = []
        jobs = [(level, source, taste) for level in levels]
        for (level, *_), new in zip(jobs, pool.imap(clips_for, jobs)):
            found.extend(new)
            starts = ", ".join(f"frame {c['start']} ({c['score']})" for c in new) or "no clip"
            print(f"level {level:2d} ({source}): {starts}", flush=True)
        return found

    with Pool() as pool:
        # Your clips stay as long as they are clean: their recordings are not in git
        old = [c for c in shipped if c["source"] == "player" or c["level"] not in anew]
        clips = [c for c in pool.map(still_clean, old, chunksize=1) if c is not None]
        anew |= {c["level"] for c in shipped} - {c["level"] for c in clips}
        anew |= {c["level"] for c in old if c["id"] not in {k["id"] for k in clips}}
        new = cut(sorted(anew), "player")
        clips = [c for c in clips if c["level"] not in {n["level"] for n in new}] + new

        for world, levels in worlds.items():
            have = [c["level"] for c in clips if chapter_of(c["level"]) == world]
            if not levels or len(have) >= CLIPS_PER_WORLD or (have and not anew & set(levels)):
                continue
            bare = [level for level in levels if level not in have]
            found = cut(bare, "plan")
            if not have and not found:
                found = cut(bare, "plan", LENIENT)
            if not have and not found:
                print(f"world {world}: no clean run, the menu cannot show it", flush=True)
            # The best first, but another level before a second clip of the same one
            found.sort(key=lambda c: -c["score"])
            best = {c["level"]: c["id"] for c in reversed(found)}
            found.sort(key=lambda c: c["id"] != best[c["level"]])
            clips += found[: CLIPS_PER_WORLD - len(have)]
    clips.sort(key=lambda c: (c["level"], c["start"]))
    text = json.dumps({"clip_frames": CLIP_FRAMES, "clips": clips}, separators=(",", ":"))
    os.makedirs(os.path.dirname(CLIPS_FILE), exist_ok=True)
    with open(CLIPS_FILE, "w") as f:
        f.write(text)
    print(f"{CLIPS_FILE}: {len(clips)} clips")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
