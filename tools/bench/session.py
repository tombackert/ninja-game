#!/usr/bin/env python3
"""One benchmark session: play the game headless and write what it measured.

Started by `python -m tools.bench` in a fresh process per session:

    python tools/bench/session.py --root <game root> --out result.json [--quick]

The game root is a sandbox of the working tree (or a checkout of an older
commit), so the session starts from a fresh install and never touches the
repo's data/ (best times, coins, replays and settings live there).

The core is a campaign played the way a player meets the game: start-up,
menu, Play, then levels 0-6 one after another through the level-complete
screen. Each level is played to its finish by a real best run from
tools/bench/runs/ (inputs rebuilt by tools/trailer.py's `Run`). Level
2 is replayed once against the ghost of the run just finished, and level 3
is paused for a moment. Every frame is timed (update, render, flip) and
labelled with what the player sees, so start, finish and respawn stalls
are told apart from smooth gameplay.

The runs only drive the game: the benchmark measures what frames cost, not
whether a run still reaches the finish. After map or gameplay changes a
recorded run would leave its path, so the player is put back on it every
10 ticks (the run's snapshots) and cannot be hit or run out of lives: every
version crosses the same level in the same frames. A run that still misses
the finish plays its full length and the next level starts directly (no
level-complete screen). The runs are the benchmark's own, in
tools/bench/runs/ (the trailer's replays are clips); a level without one is
driven by a trailer replay of it, or its route plan.

Isolated scenarios then cover what the campaign does not reach: the start
and respawn of every level, the cost of the F1 performance HUD, saving and
loading a replay, level 25 of the water world (full runs only) and the
headless simulation the training env runs.

The game's frame loop is app.py's, without the frame pacer (frames run
back to back, so a frame's time is its cost). Older versions of the game
lack some of the pieces; a scenario that fails is reported in "errors" and
the others still run.
"""

from __future__ import annotations

import argparse
from array import array
import gc
import hashlib
import importlib.util
import json
import os
import platform
import random
import resource
import shutil
import sys
import time
import traceback

BENCH_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(BENCH_DIR)
# The benchmark's own full runs (best runs from before the trailer cut them to
# clips); tools/trailer_replays/ is the trailer's and changes with it
RUNS = os.path.join(BENCH_DIR, "runs")
REPLAYS = os.path.join(TOOLS_DIR, "trailer_replays")

WINDOW = (1280, 720)  # app.py's window
DT = 1 / 60
BUDGET_MS = 1000 / 60  # a frame slower than this misses a 60 Hz refresh
HITCH_MS = 25.0  # the perf HUD's hitch: a missed 60 Hz frame (scripts/perf_hud.py)

# The campaign: (level, replay that drives the player). A new level is
# reached through the level-complete screen's "next level", a repeated one
# through "replay", raced against the ghost of the run just finished.
CAMPAIGN = [(0, "best"), (1, "best"), (2, "best"), (2, "last"), (3, "best"), (4, "best"), (5, "best"), (6, "best")]
QUICK_CAMPAIGN = CAMPAIGN[:4]
PAUSE = (3, 600, 90)  # level, frame it is paused at, frames it stays paused
MENU_FRAMES = 60  # the player looks at the menu for a second
COMPLETE_FRAMES = 60  # ... and at each level-complete screen
OUTRO_LIMIT = 60  # frames the level-complete screen may take to fade out
FINISH_SLACK = 300  # frames past the replay's end before a level counts as not finished
# Runs tried when a level has no run of the kind asked for, in this order;
# "plan" is the level's route plan (tools/worlds/plans/)
FALLBACK_RUNS = ("best", "dev", "evening", "last", "plan")
# One level per world the campaign (sky) and the water run (deep) leave out,
# played for at most WORLD_FRAMES frames: a cost that grows in one world only
# shows up here
WORLD_LEVELS = [("cave", 9, "dev"), ("desert", 14, "best"), ("mars", 18, "best"), ("lagoon", 21, "plan")]
WORLD_FRAMES = 1500
# Stratified burst rendering: simulation still runs every tick of every level
# (preserving determinism, finishes, ghosts and pause), while long levels
# render evenly-spaced contiguous bursts spanning 0%-100% of the level.
BURST_FRAMES = 60  # 1 s of contiguous play per burst
BURST_WARMUP = 3  # pre-burst rendered frames so chunk/RLE/glow caches are warm
PLAY_RENDER_BUDGET = 480  # per campaign level (~3.8k-4k timed campaign frames total)
WORLD_RENDER_BUDGET = 480  # per world level across WORLD_FRAMES ticks
WATER_RENDER_BUDGET = 480  # across the full L25 run (dry start, deep sea, currents, exit)
HUD_WARMUP = 20  # frames before alternating F1 HUD on/off
HUD_BLOCK = 20  # frames per on/off block (2 perf overlay rebuilds per block)
STAGE_SAMPLES = [("sky", 6, "best", 100), ("cave", 9, "dev", 100), ("water", 25, "best", 1000)]
STAGE_FRAMES = 60  # diagnostic render-stage pass per representative world
ZOOM_SAMPLES = [("cave", 9, "dev", 100), ("water", 25, "best", 1000)]
ZOOM_FRAMES = 180  # classic 640x360 worst-case check per sample
LEVEL_REPEATS = 3  # starts and respawns per level in the level sweep (median)
# The water level that costs the most to draw. Its run is the route plan's
# inputs as they are, with the start snapshot only: from later snapshots `Run`
# would take swim strokes for jumps that failed and drop them.
WATER_LEVEL = 25
# The machine slept when wall-clock time ran this much further than perf_counter
# (which stops in sleep). Frames run slow for a while after a wake, so the
# WAKE_FRAMES frames from there on are left out of the statistics.
SLEEP_GAP_S = 0.5
WAKE_FRAMES = 300
SLEEP_CHECK_EVERY = 30  # check wall clock every N frames (or after any slow frame)

SCENARIOS = ("campaign", "levels", "hud", "replay_files", "water", "worlds", "stages", "zoom", "training")

clock = time.perf_counter  # system-wide on macOS and Linux, so comparable with the parent's BENCH_T0


def render_schedule(
    total_frames: int,
    budget: int | None,
    burst: int = BURST_FRAMES,
    warmup: int = BURST_WARMUP,
) -> tuple[set[int] | None, set[int]]:
    """Choose `budget` frame indices as evenly-spaced contiguous bursts across [0, total_frames).

    Returns (measured, warm). When `budget` is None or covers `total_frames`,
    returns (None, set()) meaning every frame is rendered and timed.
    """
    if budget is None or total_frames <= budget:
        return None, set()
    n_bursts = max(1, budget // burst)
    span = max(1, total_frames - burst)
    measured: set[int] = set()
    warm: set[int] = set()
    for i in range(n_bursts):
        start = round(i * span / (n_bursts - 1)) if n_bursts > 1 else 0
        for f in range(max(0, start - warmup), start):
            if f not in measured:
                warm.add(f)
        for f in range(start, min(total_frames, start + burst)):
            measured.add(f)
            warm.discard(f)
    return measured, warm


class _FrameLog:
    """Compact, GC-light storage for timed campaign frames.

    Storing 20k Python dicts in a list adds 20k Gen-2 GC-tracked containers
    during the campaign, inflating gc.max_pause_ms and peak RSS. Parallel
    typed arrays avoid cyclic-GC tracking for all numeric frame timings.
    """

    __slots__ = ("kind", "level", "wake", "ms", "update", "render", "flip")

    def __init__(self) -> None:
        self.kind: list[str] = []
        self.level: list = []
        self.wake = bytearray()
        self.ms = array("d")
        self.update = array("d")
        self.render = array("d")
        self.flip = array("d")

    def __len__(self) -> int:
        return len(self.ms)

    def append(self, kind: str, level, ms: float, update: float, render: float, flip: float, wake: bool) -> int:
        idx = len(self.ms)
        self.kind.append(kind)
        self.level.append(level)
        self.wake.append(1 if wake else 0)
        self.ms.append(ms)
        self.update.append(update)
        self.render.append(render)
        self.flip.append(flip)
        return idx


class _StageClock:
    """Drop-in `capture_sequence` receiver for Renderer.render that times each stage."""

    __slots__ = ("_last", "stages")

    def __init__(self) -> None:
        self._last = 0.0
        self.stages: dict[str, list[float]] = {
            "world": [],
            "compose": [],
            "hud": [],
            "present": [],
        }

    def begin(self) -> None:
        self._last = clock()

    def append(self, name: str) -> None:
        if name == "effects_transition":
            # Fired after _present() when the iris is active; keep _last at effects_post
            # so "blit" captures the full _present() duration.
            return
        now = clock()
        dt = (now - self._last) * 1000
        self._last = now
        if name == "world":
            self.stages["world"].append(dt)
        elif name == "compose":
            self.stages["compose"].append(dt)
        elif name == "hud":
            self.stages["hud"].append(dt)
        elif name == "blit":
            self.stages["present"].append(dt)


def load_run_class():
    """tools/trailer.py's `Run`, imported by path (it is not a package).

    trailer.py puts its repo root first on sys.path; that would shadow the
    game under test when it is an older checkout, so sys.path is restored.
    """
    saved = list(sys.path)
    spec = importlib.util.spec_from_file_location("bench_trailer", os.path.join(TOOLS_DIR, "trailer.py"))
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    sys.path[:] = saved
    return module.Run


class Session:
    def __init__(self, quick: bool, full: bool = False):
        self.quick = quick
        self.full = full
        self.frames = _FrameLog()  # every timed frame of the campaign (GC-light typed arrays)
        self._start_render_first: list[float] = []
        self.metrics: dict = {}
        self.detail: dict = {}
        self.fingerprint: dict = {}
        self.errors: dict = {}
        self.gc_pauses: list[float] = []
        self._gc_start = 0.0
        self.wakes = 0  # times the machine slept during the session
        self._wake_until = -1  # frames up to this index ran right after a wake
        self._step_count = 0
        self._clocks = (time.time(), clock())

    # --- harness ---------------------------------------------------------
    def scenario(self, name, fn, *args):
        try:
            fn(*args)
        except BaseException as e:  # noqa: BLE001 - one broken scenario must not end the session
            if isinstance(e, KeyboardInterrupt):
                raise
            self.errors[name] = "".join(traceback.format_exception_only(type(e), e)).strip()[-500:]
            self.detail.setdefault("tracebacks", {})[name] = traceback.format_exc()[-3000:]

    def boot(self, t0: float) -> None:
        """Start-up as app.py does it, up to the first menu frame on screen."""
        t_import = clock()
        import pygame

        self.count_image_loads(pygame)  # before the game imports pygame.image.load
        from scripts import state_manager

        self.pg = pygame
        self.sm_mod = state_manager
        pygame.init()
        self.screen = pygame.display.set_mode(WINDOW)
        from scripts.settings import settings

        self.settings = settings
        self.Run = load_run_class()
        self.sm = state_manager.StateManager()
        self.sm.set(state_manager.MenuState())
        self.step()
        now = clock()
        self.metrics["startup.to_menu_ms"] = (now - t0) * 1000
        self.metrics["startup.import_init_ms"] = (now - t_import) * 1000

    def count_image_loads(self, pygame) -> None:
        """Count pygame.image.load calls: the files a level start opens."""
        self.image_loads = 0
        load = pygame.image.load

        def counted(*args, **kwargs):
            self.image_loads += 1
            return load(*args, **kwargs)

        pygame.image.load = counted

    def warm_files(self) -> None:
        """Read every file of data/ once, before the campaign.

        Opening a file costs this process far more the first time on some
        machine states (macOS: ~0.2-2 ms a file instead of ~0.02 ms, the
        same code either way), so the first level start, which opens ~620
        images, ran at one of two speeds per session. Read here, the files
        cost the start what they cost a warm machine; what the start opens
        is counted instead (level_start.first_files).
        """
        t0, files, size = clock(), 0, 0
        for folder, _, names in os.walk("data", followlinks=True):
            for name in names:
                try:
                    with open(os.path.join(folder, name), "rb") as f:
                        size += len(f.read())
                    files += 1
                except OSError:
                    pass
        self.detail["file_warmup"] = {"files": files, "mb": size / 2**20, "ms": (clock() - t0) * 1000}

    def _check_sleep(self, perf: float, frame_s: float) -> bool:
        """Detect OS sleep without calling time.time() on every single fast frame."""
        self._step_count += 1
        if self._step_count % SLEEP_CHECK_EVERY == 0 or frame_s > 0.05:
            wall = time.time()
            if (wall - self._clocks[0]) - (perf - self._clocks[1]) > SLEEP_GAP_S:
                self.wakes += 1
                self._wake_until = self._step_count + WAKE_FRAMES
            self._clocks = (wall, perf)
        return self._step_count <= self._wake_until

    def _step_sim(self, actions=()) -> None:
        """Advance simulation one tick without rendering or flipping."""
        sm = self.sm
        sm.handle_actions(list(actions))
        self.app_transitions()
        sm.update(DT)

    def step(self, actions=(), kind=None, level=None, log: _FrameLog | None = None) -> dict:
        """One iteration of app.py's loop, timed (without the frame pacer's wait)."""
        sm = self.sm
        t0 = clock()
        sm.handle_actions(list(actions))
        self.app_transitions()
        sm.update(DT)
        t2 = clock()
        sm.render(self.screen)
        t3 = clock()
        self.pg.display.flip()
        t4 = clock()
        ms = (t4 - t0) * 1000
        upd = (t2 - t0) * 1000  # actions and state changes count as update work
        rnd = (t3 - t2) * 1000
        flp = (t4 - t3) * 1000
        wake = self._check_sleep(t4, t4 - t0)
        idx = None
        if kind:
            target = self.frames if log is None else log
            idx = target.append(kind, level, ms, upd, rnd, flp, wake)
        return {
            "idx": idx,
            "kind": kind,
            "level": level,
            "ms": ms,
            "update": upd,
            "render": rnd,
            "flip": flp,
            "wake": wake,
        }

    def app_transitions(self) -> None:
        """The state changes app.py's loop makes between input and update."""
        sm, m = self.sm, self.sm_mod
        cur = sm.current
        if isinstance(cur, m.MenuState) and getattr(cur, "start_game", False):
            sm.set(m.GameState())
        elif isinstance(cur, m.GameState) and getattr(cur, "request_pause", False):
            sm.push(m.PauseState())
        elif isinstance(cur, m.PauseState) and cur.closed:
            sm.pop()

    def seed(self, level: int) -> None:
        """Seed the gameplay RNG and `random` per level, so each level replays
        the same however the levels before it went."""
        try:
            from scripts.rng_service import RNGService

            RNGService.get().seed(level)
        except ImportError:
            pass
        random.seed(level)

    def game_state(self):
        """The GameState on top of the stack or under the pause screen."""
        for state in reversed(self.sm._stack):
            if isinstance(state, self.sm_mod.GameState):
                return state
        return None

    # --- campaign --------------------------------------------------------
    def campaign(self) -> None:
        m = self.sm_mod
        for _ in range(MENU_FRAMES):
            self.step(kind="menu")
        plan = QUICK_CAMPAIGN if self.quick else CAMPAIGN
        prev = None
        budget = None if self.full else PLAY_RENDER_BUDGET
        for i, (level, kind) in enumerate(plan):
            self.seed(level)
            # The frame that builds the GameState is the level start stall
            if i == 0:
                self.settings.selected_level = level
                loads = self.image_loads
                self.step(["menu_select"], kind="menu")  # Play: the menu asks app.py for a game
                frame = self.step(kind="start", level=level)
                self.metrics["level_start.first_files"] = self.image_loads - loads
            else:
                frame = self.choose_on_complete_screen(level, replay=(level == prev))
            gs = self.sm.current
            assert isinstance(gs, m.GameState), f"level {level} did not start ({type(gs).__name__})"
            self._start_render_first.append(frame["render"])
            label = f"L{level}" + ("-ghost" if level == prev else "")
            self.play(gs, level, kind, label=label, render_budget=budget)
            prev = level
            if not self.fingerprint[label]["finished"]:
                continue  # no level-complete screen: the next level starts directly
            for _ in range(COMPLETE_FRAMES):
                self.step(kind="complete", level=level)

    def choose_on_complete_screen(self, level: int, replay: bool) -> dict:
        """Pick "replay" or "next level" like a player, one key per frame.

        Returns the frame that started the level.
        """
        cur = self.sm.current
        want = "level_complete.replay" if replay else "level_complete.next_level"
        keys = getattr(cur, "options_keys", [])
        if want in keys and (replay or getattr(cur, "next_level", None) == level):
            if not getattr(cur, "intro_done", True):  # the first key only ends its entrance
                self.step(["menu_select"], kind="complete", level=level)
            for _ in range(keys.index(want)):
                self.step(["menu_down"], kind="complete", level=level)
            # The screen may fade out before the level starts: the frame that
            # builds the GameState is the level start stall
            frame = self.step(["menu_select"], kind="complete", level=level)
            for _ in range(OUTRO_LIMIT):
                if self.sm.current is not cur:
                    break
                frame = self.step(kind="complete", level=level)
            if frame["idx"] is not None:
                self.frames.kind[frame["idx"]] = "start"
            frame["kind"] = "start"
            return frame
        # Older level-complete screens: start the level directly
        self.settings.selected_level = level
        t0 = clock()
        self.sm.set(self.sm_mod.GameState())
        built = (clock() - t0) * 1000
        frame = self.step(kind="start", level=level)
        if frame["idx"] is not None:
            self.frames.ms[frame["idx"]] += built
            self.frames.update[frame["idx"]] += built
        frame["ms"] += built
        frame["update"] += built
        return frame

    def play(
        self,
        gs,
        level: int,
        kind: str,
        label: str,
        max_frames: int | None = None,
        render_budget: int | None = None,
        log: _FrameLog | None = None,
    ) -> None:
        """Play a level with a recorded run until it is finished, or as long as the run lasts.

        The player never runs out of lives: a run that no longer fits the map
        dies and respawns instead of ending on the game-over screen, so a
        level costs the same number of frames on every version.

        When `render_budget` is set and shorter than the run, the simulation
        still runs every tick (preserving determinism, finishes and ghosts),
        while rendering evenly-spaced contiguous bursts across the whole level.
        """
        g = gs.game
        run, kind = self.load_run(level, kind)
        run.place(g.player)
        g.movement = list(run.held)
        # The router's actions as recorded: GameState hands them to the
        # replay recorder, as in live play
        recorded = {
            e["tick"]: [a for a in e["inputs"] if a not in ("pause_toggle", "debug_toggle")] for e in run.data["inputs"]
        }
        coins0 = g.cm.coins
        duration = run.data.get("duration_frames") or len(run.data["inputs"])
        limit = duration + FINISH_SLACK if max_frames is None else min(duration + FINISH_SLACK, max_frames)
        est_len = min(duration, max_frames) if max_frames is not None else duration
        measured, warm = render_schedule(est_len, render_budget)
        pause_at = PAUSE[1] if (PAUSE[0] == level and kind == "best" and not self.quick) else None
        target_log = self.frames if log is None else log
        tick = 0
        finished = False
        world = None  # md5 of the world picture halfway (the end fades to black)
        half_tick = duration // 2
        for n in range(limit):
            keep_alive(g.player)
            want_world = tick == half_tick and world is None and n > 0
            kind_now = "play"
            extra = []
            if n == pause_at:
                self.pause(level)
                kind_now, extra = "resume", ["pause_close"]  # Esc again: this frame is a game tick
            actions = []
            # A hit-stop frame (Game.hitstop) runs no tick: the run waits with it.
            # Versions before hit-stop have no such attribute.
            if not g.dead and not getattr(g, "hitstop", 0):
                # Back on the recorded path every 10 ticks (the run's snapshots),
                # so the camera crosses the whole level however the map changed
                run.resync(tick, g.player)
                run.feed(tick, g.player, g.movement, g.audio)
                actions = recorded.get(tick, [])
                tick += 1
            do_measure = measured is None or n in measured or n == pause_at
            near_end = n >= est_len - 5 or bool(getattr(g, "outro", None)) or bool(getattr(g, "endpoint", False))
            if do_measure or n in warm or want_world or near_end:
                rec_kind = kind_now if do_measure else None
                frame = self.step(actions + extra, kind=rec_kind, level=label, log=target_log)
                if want_world:
                    # Without the HUD layer: its timer runs on wall-clock time
                    world = hashlib.md5(self.pg.image.tobytes(g.display_2, "RGBA")).hexdigest()[:12]
                if self.sm.current is not gs:
                    if frame["idx"] is not None:
                        target_log.kind[frame["idx"]] = "finish"
                    else:
                        target_log.append(
                            "finish",
                            label,
                            frame["ms"],
                            frame["update"],
                            frame["render"],
                            frame["flip"],
                            frame["wake"],
                        )
                    finished = True
                    break
            else:
                self._step_sim(actions + extra)
                if self.sm.current is not gs:
                    finished = True
                    break
        p = g.player
        self.fingerprint[label] = {
            "run": kind,
            "finished": finished,
            "ticks": tick,
            "pos": [round(p.pos[0], 3), round(p.pos[1], 3)],
            "coins": g.cm.coins - coins0,
            "enemies": len(g.enemies),
            "world": world,
        }

    def load_run(self, level: int, kind: str):
        """The run that drives a level: `kind`, else the first of FALLBACK_RUNS there is,
        from the benchmark's own runs first, then the trailer's."""
        last = None
        kinds = list(dict.fromkeys((kind, *FALLBACK_RUNS)))
        candidates = [(os.path.join(RUNS, f"{level}-{k}.json"), k) for k in kinds if k != "plan"]
        candidates += [(k, k) for k in kinds]
        for source, k in candidates:
            if os.path.isabs(source) and not os.path.exists(source):
                continue
            try:
                return self.Run(level, source), k
            except (OSError, ImportError, KeyError, ValueError) as e:
                last = e
        raise RuntimeError(f"no run drives level {level}: {last}")

    def pause(self, level: int) -> None:
        """Pause (Esc) and stay on the pause screen; the caller resumes."""
        self.step(["pause_toggle"], kind="pause_first", level=level)
        for _ in range(PAUSE[2]):
            self.step(kind="pause", level=level)

    # --- isolated scenarios ------------------------------------------------
    def levels(self) -> None:
        """Start and respawn of every level as a first visit (assets are loaded by now).

        Each is the median of LEVEL_REPEATS, so the worst level is not one noisy sample.
        First visits that trigger lazy asset loading are also recorded in cold_start_ms.
        """
        from scripts.level_cache import list_levels

        start, respawn, cold_start = {}, {}, {}
        for level in list_levels():
            self.forget_runs(level)
            starts, respawns = [], []
            repeats = 1 if self.quick else LEVEL_REPEATS
            i = 0
            while i < repeats:
                self.seed(level)
                self.settings.selected_level = level
                loads0 = self.image_loads
                t0 = clock()
                self.sm.set(self.sm_mod.GameState())
                self.step()
                dt_start = (clock() - t0) * 1000
                if i == 0 and self.image_loads > loads0:
                    cold_start[str(level)] = dt_start
                    if self.quick:
                        # One warm repeat so quick mode does not report a cold world load as warm start
                        repeats = 2
                elif i == 0 and self.quick and dt_start > 25.0:
                    # Slow levels can have a single noisy sample; take median of 3
                    repeats = LEVEL_REPEATS
                starts.append(dt_start)
                g = self.sm.current.game
                lives = getattr(g.player, "lives", 3)
                t0 = clock()
                g.load_level(level, lives, respawn=True)
                respawns.append((clock() - t0) * 1000)
                i += 1
            warm_starts = starts[1:] if (self.quick and len(starts) == 2) else starts
            start[str(level)] = pct(warm_starts, 0.5)
            respawn[str(level)] = pct(respawns, 0.5)
        self.detail["level_start_ms"] = start
        self.detail["respawn_ms"] = respawn
        if cold_start:
            self.detail["level_cold_start_ms"] = cold_start

    def hud(self) -> None:
        """F1 performance HUD overhead: one run of level 1 with interleaved on/off blocks.

        Alternating every HUD_BLOCK frames eliminates run-to-run thermal/OS drift
        while keeping the HUD's 10-frame overlay rebuild cadence intact, in half
        the time of running the level twice.
        """
        selected = self.settings.selected_level
        self.forget_runs(1)
        self.seed(1)
        self.settings.selected_level = 1
        self.sm.set(self.sm_mod.GameState())
        gs = self.sm.current
        g = gs.game
        run, _ = self.load_run(1, "best")
        run.place(g.player)
        g.movement = list(run.held)
        recorded = {
            e["tick"]: [a for a in e["inputs"] if a not in ("pause_toggle", "debug_toggle")] for e in run.data["inputs"]
        }
        duration = run.data.get("duration_frames") or len(run.data["inputs"])
        off_ms: list[float] = []
        on_ms: list[float] = []
        tc_hits, tc_misses = 0, 0
        tc_before = None
        was_on = False
        tick = 0
        try:
            for n in range(duration + FINISH_SLACK):
                keep_alive(g.player)
                on = n >= HUD_WARMUP and ((n - HUD_WARMUP) // HUD_BLOCK) % 2 == 1
                if on != was_on:
                    if on:
                        tc_before = text_cache_stats()
                    elif tc_before is not None:
                        tc_after = text_cache_stats()
                        if tc_after:
                            tc_hits += tc_after["hits"] - tc_before["hits"]
                            tc_misses += tc_after["misses"] - tc_before["misses"]
                        tc_before = None
                    was_on = on
                gs.perf_enabled = on
                actions = []
                if not g.dead and not getattr(g, "hitstop", 0):
                    run.resync(tick, g.player)
                    run.feed(tick, g.player, g.movement, g.audio)
                    actions = recorded.get(tick, [])
                    tick += 1
                frame = self.step(actions)
                if self.sm.current is not gs:
                    break
                if n >= HUD_WARMUP and not frame["wake"]:
                    (on_ms if on else off_ms).append(frame["ms"])
            if was_on and tc_before is not None:
                tc_after = text_cache_stats()
                if tc_after:
                    tc_hits += tc_after["hits"] - tc_before["hits"]
                    tc_misses += tc_after["misses"] - tc_before["misses"]
        finally:
            self.settings.selected_level = selected
        if on_ms and off_ms:
            self.metrics["hud.frame_p50_ms"] = pct(on_ms, 0.5)
            self.metrics["hud.overhead_ms"] = pct(on_ms, 0.5) - pct(off_ms, 0.5)
        if tc_hits + tc_misses:
            self.metrics["hud.text_cache_hit_pct"] = 100 * tc_hits / (tc_hits + tc_misses)

    def replay_files(self) -> None:
        """Save and load the longest replay (level 5's best run, ~4900 ticks)."""
        from scripts.replay import ReplayData, ReplayManager

        tmp = os.path.abspath("bench-replays")
        rm = ReplayManager(self.game_state().game if self.game_state() else None, storage_dir=tmp)
        with open(os.path.join(RUNS, "5-best.json")) as f:
            data = ReplayData.from_json(json.load(f))
        save, load = [], []
        for _ in range(5):
            t0 = clock()
            rm._save(data, "best")
            save.append((clock() - t0) * 1000)
            t0 = clock()
            rm._load(data.level, "best")
            load.append((clock() - t0) * 1000)
        shutil.rmtree(tmp, ignore_errors=True)
        self.metrics["replay.save_ms"] = pct(save, 0.5)
        self.metrics["replay.load_ms"] = pct(load, 0.5)

    def water(self) -> None:
        """The water level played to the finish, once, outside the campaign."""
        label = f"L{WATER_LEVEL}"
        selected = self.settings.selected_level
        self.forget_runs(WATER_LEVEL)
        self.seed(WATER_LEVEL)
        self.settings.selected_level = WATER_LEVEL
        self.sm.set(self.sm_mod.GameState())
        log = _FrameLog()
        self.step(kind="start", level=label, log=log)  # the player's first frame, the water renderer's build included
        budget = None if self.full else WATER_RENDER_BUDGET
        self.play(self.sm.current, WATER_LEVEL, "best", label=label, render_budget=budget, log=log)
        self.settings.selected_level = selected  # what comes next builds a Game on it
        shown = [log.ms[i] for i in range(len(log)) if not log.wake[i]]
        ms = [log.ms[i] for i in range(len(log)) if not log.wake[i] and log.kind[i] == "play"]
        self.metrics["water.frame_p50_ms"] = pct(ms, 0.5)
        self.metrics["water.frame_p99_ms"] = pct(ms, 0.99)
        # Every frame the player sees on the level (stalls included), as frames.over_budget
        self.metrics["water.frames_over_budget"] = sum(x > BUDGET_MS for x in shown)

    def worlds(self) -> None:
        """One level of every other world, WORLD_FRAMES frames each, outside the campaign."""
        selected = self.settings.selected_level
        budget = None if self.full else WORLD_RENDER_BUDGET
        for name, level, kind in WORLD_LEVELS:
            label = f"W{level}"
            self.forget_runs(level)
            self.seed(level)
            self.settings.selected_level = level
            self.sm.set(self.sm_mod.GameState())
            log = _FrameLog()
            self.step(kind="start", level=label, log=log)
            self.play(self.sm.current, level, kind, label=label, max_frames=WORLD_FRAMES, render_budget=budget, log=log)
            ms = [log.ms[i] for i in range(len(log)) if not log.wake[i] and log.kind[i] == "play"]
            self.metrics[f"world.{name}.frame_p50_ms"] = pct(ms, 0.5)
            self.metrics[f"world.{name}.frame_p99_ms"] = pct(ms, 0.99)
        self.settings.selected_level = selected

    def _prepare_slice(self, level: int, kind: str, skip_ticks: int):
        """Start `level`, fast-forward `skip_ticks` simulation ticks, and render 3 warmup frames."""
        self.forget_runs(level)
        self.seed(level)
        self.settings.selected_level = level
        self.sm.set(self.sm_mod.GameState())
        gs = self.sm.current
        g = gs.game
        run, _ = self.load_run(level, kind)
        run.place(g.player)
        g.movement = list(run.held)
        recorded = {
            e["tick"]: [a for a in e["inputs"] if a not in ("pause_toggle", "debug_toggle")] for e in run.data["inputs"]
        }
        tick = 0
        for n in range(skip_ticks):
            keep_alive(g.player)
            actions = []
            if not g.dead and not getattr(g, "hitstop", 0):
                run.resync(tick, g.player)
                run.feed(tick, g.player, g.movement, g.audio)
                actions = recorded.get(tick, [])
                tick += 1
            if n >= skip_ticks - BURST_WARMUP:
                self.step(actions)
            else:
                self._step_sim(actions)
            if self.sm.current is not gs:
                break
        return gs, run, recorded, tick

    def stages(self) -> None:
        """Zero-overhead render stage breakdown (world, compose, hud, present) via capture_sequence."""
        selected = self.settings.selected_level
        breakdown: dict[str, dict[str, float]] = {}
        try:
            for name, level, kind, skip in STAGE_SAMPLES:
                gs, run, recorded, tick = self._prepare_slice(level, kind, skip)
                if self.sm.current is not gs:
                    continue
                renderer = getattr(gs, "_renderer", None)
                if renderer is None:
                    continue
                g = gs.game
                sc = _StageClock()
                for _ in range(STAGE_FRAMES):
                    keep_alive(g.player)
                    actions = []
                    if not g.dead and not getattr(g, "hitstop", 0):
                        run.resync(tick, g.player)
                        run.feed(tick, g.player, g.movement, g.audio)
                        actions = recorded.get(tick, [])
                        tick += 1
                    self._step_sim(actions)
                    if self.sm.current is not gs:
                        break
                    sc.begin()
                    renderer.render(g, self.screen, capture_sequence=sc)
                    self.pg.display.flip()
                if sc.stages["world"] and sc.stages["present"]:
                    breakdown[name] = {k: pct(v, 0.5) for k, v in sc.stages.items() if v}
        finally:
            self.settings.selected_level = selected
        if breakdown:
            self.detail["render_stages"] = breakdown
            sky = breakdown.get("sky")
            if sky:
                for stage in ("world", "compose", "hud", "present"):
                    if stage in sky:
                        self.metrics[f"render.{stage}_p50_ms"] = sky[stage]

    def classic_zoom(self) -> None:
        """Worst-case frame time at classic 640x360 camera zoom (cave + deep water)."""
        if not hasattr(self.settings, "camera_zoom"):
            return
        selected = self.settings.selected_level
        prev_zoom = self.settings.camera_zoom
        try:
            self.settings.camera_zoom = "classic"
            for name, level, kind, skip in ZOOM_SAMPLES:
                gs, run, recorded, tick = self._prepare_slice(level, kind, skip)
                if self.sm.current is not gs:
                    continue
                g = gs.game
                ms: list[float] = []
                for _ in range(ZOOM_FRAMES):
                    keep_alive(g.player)
                    actions = []
                    if not g.dead and not getattr(g, "hitstop", 0):
                        run.resync(tick, g.player)
                        run.feed(tick, g.player, g.movement, g.audio)
                        actions = recorded.get(tick, [])
                        tick += 1
                    frame = self.step(actions)
                    if self.sm.current is not gs:
                        break
                    if not frame["wake"]:
                        ms.append(frame["ms"])
                if ms:
                    self.metrics[f"zoom.classic_{name}_p50_ms"] = pct(ms, 0.5)
        finally:
            self.settings.camera_zoom = prev_zoom
            self.settings.selected_level = selected

    def training(self) -> None:
        """Steps per second of the headless training env (random actions, level 0)."""
        from scripts.training_env import TrainingEnv

        env = TrainingEnv(seed=42, level_id=0)
        env.reset()
        rng = random.Random(0)
        steps, spent = 0, 0.0
        while steps < (1000 if self.quick else 3000):
            action = rng.randrange(8)
            t0 = clock()
            _, _, done, _ = env.step(action)
            spent += clock() - t0
            steps += 1
            if done:
                env.reset()
        self.metrics["sim.steps_per_s"] = steps / spent

    def forget_runs(self, level: int) -> None:
        """Drop a level's saved replays, so no ghost appears and the level plays as a first try."""
        for path in (f"data/replays/{level}.json", f"data/replays/last_runs/{level}.json"):
            if os.path.exists(path):
                os.remove(path)

    # --- results -----------------------------------------------------------
    def summarize(self) -> None:
        m, d, f = self.metrics, self.detail, self.frames
        valid = [i for i in range(len(f)) if not f.wake[i]]
        by_kind: dict[str, list[int]] = {}
        for i in valid:
            by_kind.setdefault(f.kind[i], []).append(i)
        play = by_kind.get("play", [])
        if play:
            ms = [f.ms[i] for i in play]
            m["frame.p50_ms"] = pct(ms, 0.5)
            m["frame.p95_ms"] = pct(ms, 0.95)
            m["frame.p99_ms"] = pct(ms, 0.99)
            m["frame.max_ms"] = max(ms)
            m["update.p50_ms"] = pct([f.update[i] for i in play], 0.5)
            m["update.p99_ms"] = pct([f.update[i] for i in play], 0.99)
            m["render.p50_ms"] = pct([f.render[i] for i in play], 0.5)
            m["render.p99_ms"] = pct([f.render[i] for i in play], 0.99)
            m["frame.budget_pct"] = 100 * m["frame.p50_ms"] / BUDGET_MS
            m["frames.played"] = len(play)
            # Every frame the player sees in the campaign (stalls included)
            shown = [f.ms[i] for i in valid]
            m["frames.over_budget"] = sum(x > BUDGET_MS for x in shown)
            m["frames.hitches"] = sum(x > HITCH_MS for x in shown)
            per_level: dict[str, list[float]] = {}
            for i in play:
                per_level.setdefault(str(f.level[i]), []).append(f.ms[i])
            d["campaign_frame_ms"] = {
                k: {"p50": pct(v, 0.5), "p99": pct(v, 0.99), "max": max(v), "frames": len(v)}
                for k, v in per_level.items()
            }
        starts = by_kind.get("start", [])
        if starts:
            d["campaign_start_ms"] = {str(f.level[i]): f.ms[i] for i in starts}
            m["level_start.first_ms"] = f.ms[starts[0]]  # the first level of a session loads every asset
            m["level_start.p50_ms"] = pct([f.ms[i] for i in starts[1:]] or [f.ms[starts[0]]], 0.5)
            m["level_start.max_ms"] = max(f.ms[i] for i in starts[1:]) if len(starts) > 1 else f.ms[starts[0]]
            if self._start_render_first:
                m["first_frame.render_p50_ms"] = pct(self._start_render_first, 0.5)
        finishes = by_kind.get("finish", [])
        if finishes:
            d["campaign_finish_ms"] = {str(f.level[i]): f.ms[i] for i in finishes}
            m["level_finish.p50_ms"] = pct([f.ms[i] for i in finishes], 0.5)
            m["level_finish.max_ms"] = max(f.ms[i] for i in finishes)
        for kind, name in (("menu", "menu"), ("complete", "complete_screen"), ("pause", "pause")):
            idxs = by_kind.get(kind)
            if idxs:
                vals = [f.ms[i] for i in idxs]
                m[f"{name}.frame_p50_ms"] = pct(vals, 0.5)
                if kind == "menu":
                    m["menu.max_ms"] = max(vals)
        if by_kind.get("pause_first"):
            m["pause.first_ms"] = f.ms[by_kind["pause_first"][0]]
        if by_kind.get("resume"):
            m["pause.resume_ms"] = f.ms[by_kind["resume"][0]]
        if valid:
            m["campaign.wall_s"] = sum(f.ms[i] for i in valid) / 1000
        if d.get("level_start_ms"):
            vals = list(d["level_start_ms"].values())
            m["levels.start_max_ms"] = max(vals)
            m["levels.respawn_max_ms"] = max(d["respawn_ms"].values())
            m["levels.respawn_p50_ms"] = pct(list(d["respawn_ms"].values()), 0.5)
        if d.get("level_cold_start_ms"):
            m["levels.cold_start_max_ms"] = max(d["level_cold_start_ms"].values())
        if self.gc_pauses:
            m["gc.max_pause_ms"] = max(self.gc_pauses)
            m["gc.collections"] = len(self.gc_pauses)

    def caches(self, before) -> None:
        """Hit rates of the UI caches over the campaign, and what is loaded."""
        after = text_cache_stats()
        rate = hit_rate(before, after)
        if rate is not None:
            self.metrics["cache.text_hit_pct"] = rate
            self.metrics["cache.text_evictions"] = after["evictions"] - before["evictions"]
        try:
            from scripts.ui import UI

            img = UI.get_image_cache_stats()
            if img["hits"] + img["misses"]:
                self.metrics["cache.image_hit_pct"] = 100 * img["hits"] / (img["hits"] + img["misses"])
            self.metrics["cache.fonts"] = len(getattr(UI, "_font_cache", {}))
        except Exception:
            pass
        try:
            from scripts.asset_manager import AssetManager

            self.metrics["assets.images"] = len(AssetManager.get()._images)
        except Exception:
            pass

    def watch_gc(self) -> None:
        def callback(phase, info):
            if phase == "start":
                self._gc_start = clock()
            else:
                self.gc_pauses.append((clock() - self._gc_start) * 1000)

        gc.callbacks.append(callback)
        self._gc_callback = callback

    def unwatch_gc(self) -> None:
        if getattr(self, "_gc_callback", None) in gc.callbacks:
            gc.callbacks.remove(self._gc_callback)


def keep_alive(player) -> None:
    """Keep the run going: no hits (enemies and hazards would throw the player
    off the recorded path) and lives topped up before the last one goes.

    invulnerable stays at 2, which take_hit refuses and blink_hidden still
    draws; older versions call lives `lifes` and have no invulnerable."""
    if isinstance(getattr(player, "invulnerable", None), int):
        player.invulnerable = 2
    for name in ("lives", "lifes"):
        if hasattr(player, name):
            if getattr(player, name) < 2:
                setattr(player, name, 3)
            return


def text_cache_stats():
    try:
        from scripts.ui import UI

        return UI.get_text_cache_stats()
    except Exception:
        return None


def hit_rate(before, after):
    if not before or not after:
        return None
    hits = after["hits"] - before["hits"]
    misses = after["misses"] - before["misses"]
    return 100 * hits / (hits + misses) if hits + misses else None


def pct(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * len(xs)))]


def peak_rss_mb() -> float:
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return rss / (1024 * 1024) if sys.platform == "darwin" else rss / 1024


def environment(pg) -> dict:
    return {
        "python": platform.python_version(),
        "pygame": getattr(pg.version, "ver", "?"),
        "sdl": ".".join(map(str, pg.get_sdl_version())),
        "platform": platform.platform(terse=True),
        "machine": platform.machine(),
    }


def main() -> None:
    t0 = float(os.environ.get("BENCH_T0") or clock())
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--root", required=True, help="game root to run in (a sandbox or a checkout)")
    ap.add_argument("--out", required=True, help="where to write the JSON result")
    ap.add_argument("--quick", action="store_true", help="a shorter campaign and fewer steps")
    ap.add_argument("--full", action="store_true", help="render every single frame (no stratified burst sampling)")
    ap.add_argument(
        "--only",
        help=f"comma-separated subset of scenarios to run ({', '.join(SCENARIOS)})",
    )
    args = ap.parse_args()
    out = os.path.abspath(args.out)

    selected: set[str] | None = None
    if args.only:
        selected = {part.strip() for part in args.only.split(",") if part.strip()}
        unknown = selected - set(SCENARIOS)
        if unknown:
            ap.error(f"unknown scenario(s): {', '.join(sorted(unknown))} (choose from {', '.join(SCENARIOS)})")

    def want(name: str, default: bool = True) -> bool:
        return (name in selected) if selected is not None else default

    os.chdir(args.root)  # the game loads data/ relative to its root
    sys.path[0] = os.path.abspath(args.root)  # replaces this script's directory
    os.environ["SDL_VIDEODRIVER"] = "dummy"
    os.environ["SDL_AUDIODRIVER"] = "dummy"
    os.environ["NINJA_GAME_TESTING"] = "0"  # as app.py: music and ambience play
    os.environ.setdefault("NINJA_LOG_LEVEL", "WARN")

    s = Session(quick=args.quick, full=args.full)
    s.scenario("startup", s.boot, t0)
    env = environment(s.pg) if hasattr(s, "pg") else {}
    if "startup" not in s.errors:
        before = text_cache_stats()
        s.scenario("warm_files", s.warm_files)
        if want("campaign"):
            s.watch_gc()
            s.scenario("campaign", s.campaign)
            s.unwatch_gc()
            s.caches(before)
            s.metrics["memory.campaign_peak_mb"] = peak_rss_mb()  # what a player's session peaks at
        if want("levels"):
            s.scenario("levels", s.levels)
        s.summarize()
        if want("hud"):
            s.scenario("hud", s.hud)
        if want("replay_files"):
            s.scenario("replay_files", s.replay_files)
        if want("water", not args.quick):
            s.scenario("water", s.water)
        if want("worlds", not args.quick):
            s.scenario("worlds", s.worlds)
        if want("stages", not args.quick):
            s.scenario("stages", s.stages)
        if want("zoom", not args.quick):
            s.scenario("zoom", s.classic_zoom)
        if want("training"):
            s.scenario("training", s.training)  # last: the env opens a fullscreen display
    with open(out, "w") as f:
        json.dump(
            {
                "metrics": s.metrics,
                "detail": s.detail,
                "fingerprint": s.fingerprint,
                "errors": s.errors,
                "env": env,
                "quick": args.quick,
                "wakes": s.wakes,
            },
            f,
            indent=1,
        )


if __name__ == "__main__":
    main()
