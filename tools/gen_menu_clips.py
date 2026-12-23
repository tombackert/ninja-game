"""Cut the title screen's clips from your recorded runs: data/menu/clips.json.

    python tools/gen_menu_clips.py            # every level
    python tools/gen_menu_clips.py 11 14      # only these (the others are kept)

The main menu plays a few seconds of a real level behind its rows
(scripts/menu_demo.py). This tool finds those seconds in each level's human
best run (your own replay in data/replays, else the benchmark's copy of one
in tools/bench/runs): a person playing looks like one. It plays the run
through the menu's own demo code, headless. The run was recorded on older
physics, so its inputs alone drift off its path: the clip keeps the ninja's
recorded positions (every 10 ticks) and the menu keeps it on the curve
through them (scripts/menu_demo.py, path_at).

Every window of CLIP_FRAMES frames (starting anywhere but mid-dash) is rated
by its action: enemies killed, jumps and air time, ground covered; walking
back and forth and standing about count against it. Left out are windows
with a life lost, a death or the flag, the dash wall climb of older runs (a dash
into a wall slide; the game has it no more), more than MAX_TURNS turns, where a wall or floor holds the
ninja off the recorded path (a changed map), and anything in the last part
of a level (SPOILER_TAIL): the menu should not show how a level ends.

The best windows are then played again the way the menu plays them: the
level fresh, the RNG seeded, the ninja put at the window's start. A window
is kept only if it passes the same checks and ends where the full run did.
Each level keeps up to CLIPS_PER_LEVEL clips that do not overlap.
"""

from __future__ import annotations

import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("NINJA_GAME_TESTING", "1")

import pygame  # noqa: E402

from scripts.constants import DASH_DURATION_FRAMES  # noqa: E402

# Human runs: the replays of your own best runs (data/replays, not in git),
# else the benchmark's copies
RUN_FILES = (
    os.path.join("data", "replays", "{level}.json"),
    os.path.join("tools", "bench", "runs", "{level}-best.json"),
)

CLIP_FRAMES = 420  # 7 s, the fade out included
SPOILER_TAIL = 0.25  # the last quarter of a run is never shown
START_EVERY = 10  # frames between candidate starts
VERIFY_BEST = 12  # candidates per run played again
END_TOLERANCE = 8.0  # px between the clip's end and the full run's
MAX_FIX = 4.0  # px the ninja may be held off the recorded path by a wall or floor: more would show it snap back
CLIPS_PER_LEVEL = 2  # a few seconds each: enough to tease a level, too little to give it away


# --- Runs ----------------------------------------------------------------------


def run_frames(level) -> tuple[list, dict] | None:
    """A recorded run: its key events (one entry per tick) as held movement
    and presses, and where the ninja was every 10 ticks (a snapshot is the
    state before its tick's input). Dashes are read off the snapshots: the
    recorder never wrote them down."""
    for pattern in RUN_FILES:
        try:
            with open(pattern.format(level=level)) as f:
                data = json.load(f)
            break
        except (OSError, ValueError):
            continue
    else:
        return None
    left = right = False
    frames = []
    for entry in data["inputs"]:
        acts = entry.get("inputs", [])
        for a in acts:
            if a == "left":
                left = True
            elif a == "stop_left":
                left = False
            elif a == "right":
                right = True
            elif a == "stop_right":
                right = False
        frames.append((int(right) - int(left), "jump" in acts, "dash" in acts, "roll" in acts))
    track = {}
    dashes = set()
    for tick, snap in data.get("snapshots", {}).items():
        players = snap.get("players") or []
        if players:
            p = players[0]
            track[int(tick)] = {
                "pos": p["pos"],
                "velocity": p["velocity"],
                "flip": p["flip"],
                **{k: p[k] for k in ("air_time", "jumps", "wall_slide", "dashing", "lives") if k in p},
            }
            if p.get("dashing"):
                # The replays never recorded a dash press: a dash counts down
                # from DASH_DURATION_FRAMES, so the snapshot says when it was
                dashes.add(int(tick) - (DASH_DURATION_FRAMES - abs(int(p["dashing"]))))
    for f in dashes:
        if 0 <= f < len(frames):
            m, j, _d, r = frames[f]
            frames[f] = (m, j, True, r)
    return frames, track


# --- Playing a run -------------------------------------------------------------


def snapshot(g) -> dict:
    from scripts.menu_demo import player_state

    return player_state(g.player)


def play(demo, clip: dict, frames: int) -> list:
    """Play `clip` for `frames` input frames; one record per frame, before its input."""
    with demo._own_randomness():
        demo._start(clip)
    g = demo.game
    records = []
    with demo._own_randomness():
        while demo.frame < frames and demo.frame < len(demo.frames):
            p = g.player
            before = demo.frame
            rec = {
                "state": snapshot(g),
                "ground": bool(p.collisions["down"]),
                "startable": not p.dashing and not p.rolling,
                "hitstop": g.hitstop > 0,
                "lives": p.lives,
                "enemies": len(g.enemies),
                "wall": p.wall_slide,
                "air": not p.collisions["down"],
            }
            while demo.frame == before:
                demo.simulate()
                if g.dead or g.endpoint:
                    break
            rec["fix"] = demo.off_path
            rec["dead"] = bool(g.dead)
            rec["end"] = bool(g.endpoint)
            rec["jumped"] = rec["ground"] and not g.player.collisions["down"] and g.player.velocity[1] < 0
            records.append(rec)
            if g.dead or g.endpoint:
                break
    return records


MAX_TURNS = 3  # direction changes a clip may have: clean scenes, not back and forth
MAX_IDLE = 45  # frames standing about
CLIMB_WINDOW = 12  # a dash this close before a wall slide may be the old dash wall climb


def score(records: list, frames: list, s: int, n: int, track: dict) -> float | None:
    """How good a clip frames s..s+n make; None if it must not be shown: a
    hit, a life lost or a death (in the recording or the replay), the
    old dash wall climb, back and forth, or standing about."""
    window = records[s : s + n]
    if len(window) < n:
        return None
    lives = window[0]["lives"]
    recorded = [st["lives"] for t, st in sorted(track.items()) if s <= t <= s + n and "lives" in st]
    if any(b < a for a, b in zip(recorded, recorded[1:])):
        return None  # you lost a life there
    kills = jumps = air = idle = turns = 0
    last_m = 0
    last_dash = -CLIMB_WINDOW - 1
    prev_wall = window[0]["wall"]
    prev_enemies = window[0]["enemies"]
    for k, rec in enumerate(window):
        if rec["lives"] < lives or rec["dead"] or rec["end"] or (k and rec["fix"] > MAX_FIX):
            return None
        m, _j, dash, _r = frames[s + k]
        if dash:
            last_dash = k
        if rec["wall"] and not prev_wall and k - last_dash <= CLIMB_WINDOW:
            return None
        prev_wall = rec["wall"]
        kills += max(0, prev_enemies - rec["enemies"])
        prev_enemies = rec["enemies"]
        jumps += rec["jumped"]
        air += rec["air"]
        if m == 0 and rec["ground"]:
            idle += 1
        if m and last_m and m != last_m:
            turns += 1
        if m:
            last_m = m
    if turns > MAX_TURNS or idle > MAX_IDLE:
        return None
    if s + n < len(records):
        a, b = window[0]["state"]["pos"], records[s + n]["state"]["pos"]
        dist = abs(b[0] - a[0])
    else:
        dist = 0
    return 4 * kills + 1.5 * jumps + air / 60 + dist / 60 - 3 * turns - idle / 10


def clips_for(demo, level: int, world: str, frames: list, track: dict) -> list:
    from scripts.menu_demo import compress

    # The full run from the spawn, as the menu would play it
    full = {
        "id": f"{level}-full",
        "level": level,
        "world": world,
        "seed": level,
        "inputs": compress(frames),
        "track": sorted(track.items()),
    }
    records = play(demo, full, len(frames))
    usable = int(len(records) * (1 - SPOILER_TAIL))
    rated = []
    for s in range(0, max(0, usable - CLIP_FRAMES), START_EVERY):
        if not records[s]["startable"] or records[s]["hitstop"]:
            continue
        v = score(records, frames, s, CLIP_FRAMES, track)
        if v is not None:
            rated.append((v, s))
    rated.sort(reverse=True)
    tried: list = []
    kept: list = []
    for v, s in rated:
        if len(tried) >= VERIFY_BEST or len(kept) >= CLIPS_PER_LEVEL:
            break
        if any(abs(s - t) < CLIP_FRAMES // 2 for t in tried):
            continue  # another start of the same moment
        if any(abs(s - c["start"]) < CLIP_FRAMES for c in kept):
            continue  # it would show part of a clip already kept
        tried.append(s)
        clip = {
            "id": f"{level}-{s}",
            "level": level,
            "world": world,
            "start": s,
            "seed": level * 100000 + s,
            "state": records[s]["state"],
            "inputs": compress(frames[s : s + CLIP_FRAMES]),
            # (one snapshot either side of the clip, so the path covers all of it)
            "track": [[t - s, st] for t, st in sorted(track.items()) if s - 10 <= t <= s + CLIP_FRAMES + 10],
            "score": round(v, 2),
        }
        check = play(demo, clip, CLIP_FRAMES)
        if len(check) < CLIP_FRAMES:
            continue
        if any(r["lives"] < check[0]["lives"] or r["dead"] or r["end"] or r["fix"] > MAX_FIX for r in check):
            continue
        if s + CLIP_FRAMES < len(records):
            a = records[s + CLIP_FRAMES]["state"]["pos"]
            b = snapshot(demo.game)["pos"]
            if abs(a[0] - b[0]) > END_TOLERANCE or abs(a[1] - b[1]) > END_TOLERANCE:
                continue
        kept.append(clip)
    return kept


def main(argv: list) -> int:
    from scripts import menu_demo as md
    from scripts.level_cache import list_levels

    pygame.init()
    pygame.display.set_mode((1280, 720))
    levels = [int(a) for a in argv] or list_levels()
    path = md.CLIPS_FILE
    try:
        with open(path) as f:
            kept = [c for c in json.load(f)["clips"] if c["level"] not in levels]
    except (OSError, ValueError, KeyError):
        kept = []
    demo = md.MenuDemo([{"id": "boot", "level": levels[0], "world": "", "seed": 0, "inputs": []}])
    found = []
    for level in levels:
        t0 = time.time()
        world = md.world_of(level)
        run = run_frames(level)
        cut = clips_for(demo, level, world, *run) if run else []
        found.extend(cut)
        starts = ", ".join(f"frame {c['start']} ({c['score']})" for c in cut) or "no clip"
        print(f"level {level:2d} ({world}): {starts}  [{time.time() - t0:.1f}s]")
    clips = sorted(kept + found, key=lambda c: (c["level"], c.get("start", 0)))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump({"clip_frames": CLIP_FRAMES, "clips": clips}, f, separators=(",", ":"))
    print(f"{path}: {len(clips)} clips")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
