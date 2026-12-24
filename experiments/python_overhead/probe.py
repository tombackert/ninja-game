#!/usr/bin/env python3
"""Where a gameplay frame's time goes: Python per-object work, pixels or the GPU.

The experiment in docs/experiments/python-overhead.md. Plays the same three
gameplay slices as `python -m tools.bench --profile play` (sky level 6, cave
level 9, deep water level 25), frames back to back, on either renderer:

    python experiments/python_overhead/probe.py --mode sw     # headless software fallback
    python experiments/python_overhead/probe.py --mode gpu    # SDL2 GPU renderer, real window, no VSync
    python experiments/python_overhead/probe.py --trace       # + exclusive ms/frame per game system
    taskpolicy -b python experiments/python_overhead/probe.py # efficiency cores only (a weaker CPU)
    python experiments/python_overhead/probe.py --variant ai_lod4,no_post   # what-if variants (variants.py)
    python experiments/python_overhead/probe.py --scripts DIR # another scripts/ (e.g. mypyc-compiled modules)

Per frame it records wall time (update, render, present) and the main
thread's CPU time: wall time the thread did not spend on the CPU is time
it waited (for the GPU's swapchain, the driver, the OS).

--trace wraps each system's update/render with an exclusive timer (a
system's own time, its traced callees excluded). The wrappers cost about
0.3 us a call, so traced frames run a little slower than untraced ones;
compare the totals of a run with and without --trace.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import functools
import gc
import importlib
import json
import os
import shutil
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from tools.bench import session as smod  # noqa: E402

import variants  # noqa: E402  (this script's folder, before sys.path[0] moves to the sandbox)
from tools.bench.runner import sandbox  # noqa: E402

clock = time.perf_counter
cpu_clock = time.thread_time

SLICES = {
    "sky": (6, "best", 100),
    "cave": (9, "dev", 100),
    "water": (25, "best", 1000),
}

# (module, class, method, label): the systems of a gameplay frame. A label
# may repeat: the times of its methods add up.
TRACED = [
    # update
    ("scripts.states.game", "GameState", "update", "update: state (other)"),
    ("game", "Game", "step", "update: step (other)"),
    ("game", "Game", "update_camera", "update: camera"),
    ("scripts.hazards", "HazardSystem", "update", "update: hazards"),
    ("scripts.projectile_system", "ProjectileSystem", "update", "update: projectiles"),
    ("scripts.clouds", "Clouds", "update", "update: clouds"),
    ("scripts.entities", "Enemy", "update", "update: enemies (AI + physics)"),
    ("scripts.entities", "Player", "update", "update: player"),
    ("scripts.particle_system", "ParticleSystem", "update", "update: particles/sparks"),
    ("scripts.collectableManager", "CollectableManager", "update", "update: collectables"),
    ("scripts.item_blocks", "ItemBlockSystem", "update", "update: item blocks"),
    ("scripts.audio_service", "AudioService", "update", "update: audio"),
    ("scripts.atmosphere", "Atmosphere", "update", "update: atmosphere motes"),
    ("scripts.atmosphere", "Atmosphere", "update_foliage", "update: foliage"),
    ("scripts.water", "WaterRenderer", "update", "update: water waves"),
    # render
    ("scripts.renderer", "Renderer", "_render_body", "render: renderer (other)"),
    ("scripts.renderer", "Renderer", "_present", "render: present/compose to window"),
    ("scripts.renderer", "Renderer", "_present_gpu", "render: present/compose to window"),
    ("scripts.renderer", "Renderer", "_render_hud", "render: HUD"),
    ("scripts.atmosphere", "Atmosphere", "collect_lights", "render: lights (collect)"),
    ("scripts.atmosphere", "Atmosphere", "apply_lit_post", "render: lights (pool + glows, lit worlds)"),
    ("scripts.atmosphere", "Atmosphere", "render_glows", "render: lights (glows, open worlds)"),
    ("scripts.atmosphere", "Atmosphere", "_add_capped", "render: lights (glows, open worlds)"),
    ("scripts.atmosphere", "Atmosphere", "apply_vignette", "render: vignette"),
    ("scripts.atmosphere", "Atmosphere", "render_bg_and_layers", "render: sky + parallax"),
    ("scripts.atmosphere", "Atmosphere", "render_back", "render: atmosphere back"),
    ("scripts.atmosphere", "Atmosphere", "render_front", "render: atmosphere front"),
    ("scripts.atmosphere", "Atmosphere", "grade_level", "render: grade"),
    ("scripts.atmosphere", "Atmosphere", "render_trees", "render: trees"),
    ("scripts.atmosphere", "Atmosphere", "render_fixtures", "render: fixtures/lights"),
    ("scripts.atmosphere", "Atmosphere", "render_foliage", "render: foliage"),
    ("scripts.atmosphere", "Atmosphere", "render_background_arch", "render: background arch"),
    ("scripts.atmosphere", "Atmosphere", "render_water_godrays", "render: water godrays"),
    ("scripts.ui", "UI", "render_game_elements", "render: entities loop + silhouette"),
    ("scripts.ui", "UI", "render_backdrop_elements", "render: backdrop elements"),
    ("scripts.clouds", "Clouds", "render", "render: clouds"),
    ("scripts.tilemap", "Tilemap", "render", "render: tiles"),
    ("scripts.tilemap", "Tilemap", "render_water", "render: water"),
    ("scripts.tilemap", "Tilemap", "render_water_back", "render: water"),
    ("scripts.tilemap", "Tilemap", "render_water_rock", "render: water"),
    ("scripts.hazards", "HazardSystem", "render", "render: hazards"),
    ("scripts.entities", "Enemy", "render", "render: enemies"),
    ("scripts.entities", "Player", "render", "render: player"),
    ("scripts.entities", "Player", "render_trail", "render: player"),
    ("scripts.particle", "Particle", "render", "render: particles/sparks"),
    ("scripts.spark", "Spark", "render", "render: particles/sparks"),
    ("scripts.collectableManager", "CollectableManager", "render", "render: collectables"),
    ("scripts.item_blocks", "ItemBlockSystem", "render", "render: item blocks"),
]


class Tracer:
    """Exclusive wall time and call count per label."""

    def __init__(self) -> None:
        self.excl: dict[str, float] = defaultdict(float)
        self.calls: dict[str, int] = defaultdict(int)
        self.stack = [0.0]

    def wrap(self, module: str, cls: str, method: str, label: str) -> None:
        try:
            owner = getattr(importlib.import_module(module), cls)
            raw = owner.__dict__[method]
        except (ImportError, AttributeError, KeyError):
            print(f"  (not traced: {module}.{cls}.{method})", file=sys.stderr)
            return
        static = isinstance(raw, staticmethod)
        fn = raw.__func__ if static else raw
        excl, calls, stack = self.excl, self.calls, self.stack

        @functools.wraps(fn)
        def traced(*a, **k):
            stack.append(0.0)
            t = clock()
            try:
                return fn(*a, **k)
            finally:
                el = clock() - t
                excl[label] += el - stack.pop()
                calls[label] += 1
                stack[-1] += el

        setattr(owner, method, staticmethod(traced) if static else traced)

    def reset(self) -> None:
        self.excl.clear()
        self.calls.clear()
        self.stack[:] = [0.0]


class ProbeSession(smod.Session):
    def __init__(self, mode: str) -> None:
        super().__init__(quick=True)
        self.mode = mode
        self.present = None
        self.gpu_sync = False
        self.gpu_ctx = None

    def boot(self, t0: float) -> None:
        if self.mode == "sw":
            import pygame

            self.present = pygame.display.flip
            super().boot(t0)
            return
        import pygame

        from scripts import gpu_renderer, state_manager
        from scripts.displayManager import WINDOW_SIZE

        self.pg, self.sm_mod = pygame, state_manager
        pygame.init()
        self.screen = gpu_renderer.init(WINDOW_SIZE, "Ninja Game (probe)", vsync=False)
        if self.screen is None:
            raise SystemExit("GPU renderer unavailable")
        ctx = gpu_renderer.context()
        print(f"  GPU renderer: {ctx.renderer.get_info() if hasattr(ctx.renderer, 'get_info') else ctx.renderer}")
        self.present = gpu_renderer.present
        self.gpu_ctx = ctx
        self.sync_px = pygame.Surface((1, 1), 0, 32)
        self.sync_area = pygame.Rect(0, 0, 1, 1)
        from scripts.settings import settings

        self.settings = settings
        self.Run = smod.load_run_class()
        self.sm = state_manager.StateManager()
        self.sm.set(state_manager.MenuState())
        self.step()

    def step(self, actions=(), kind=None, level=None, log=None):  # type: ignore[override]
        sm = self.sm
        c0, t0 = cpu_clock(), clock()
        sm.handle_actions(list(actions))
        self.app_transitions()
        sm.update(smod.DT)
        t1 = clock()
        sm.render(self.screen)
        t2 = clock()
        if self.gpu_sync:
            # Wait until the GPU has finished this frame (a 1-pixel read-back
            # flushes the command queue): what the GPU adds beyond the CPU
            ctx = self.gpu_ctx
            ctx.bind_target(None)
            ctx.renderer.to_surface(self.sync_px, self.sync_area)
        t_sync = clock()
        self.present()
        for _ in self.pg.event.get():  # a real window must be pumped
            pass
        t3, c3 = clock(), cpu_clock()
        return {
            "wall": t3 - t0,
            "cpu": c3 - c0,
            "update": t1 - t0,
            "render": t2 - t1,
            "sync": t_sync - t2,
            "present": t3 - t_sync,
        }


SWITCHES = {"n": 0, "cost": 0.0}
GC = variants.GcWatch()


def count_target_switches(s: ProbeSession) -> None:
    """Count real render-target changes (each costs ~60 us of CPU on SDL's Metal backend)."""
    ctx = s.gpu_ctx
    cls = type(ctx)
    orig = cls.bind_target

    def bind_target(self, target, density=1):
        if self._current_target is not target:
            SWITCHES["n"] += 1
            t = clock()
            orig(self, target, density)
            SWITCHES["cost"] += clock() - t

    cls.bind_target = bind_target


def play_slice(s: ProbeSession, name: str, frames: int, tracer: Tracer | None, prof=None) -> dict:
    level, kind, skip = SLICES[name]
    gc.unfreeze()
    gs, run, rec, tick = s._prepare_slice(level, kind, skip)
    g = gs.game
    if variants.applied("gc_freeze"):
        # What a level load would do: collect once, then move everything that
        # survived into the permanent generation, out of every later collection
        gc.collect()
        gc.freeze()
    GC.reset()
    rows = []
    if tracer:
        tracer.reset()
    SWITCHES["n"], SWITCHES["cost"] = 0, 0.0
    for _ in range(frames):
        smod.keep_alive(g.player)
        actions = []
        if not g.dead and not getattr(g, "hitstop", 0):
            run.resync(tick, g.player)
            run.feed(tick, g.player, g.movement, g.audio)
            actions = rec.get(tick, [])
            tick += 1
        if prof is not None:
            prof.enable()
        rows.append(s.step(actions))
        if prof is not None:
            prof.disable()
        if s.sm.current is not gs:
            break
    n = len(rows)

    def p(key, q=0.5):
        xs = sorted(r[key] * 1000 for r in rows)
        return xs[min(len(xs) - 1, int(q * len(xs)))]

    out = {
        "frames": n,
        "wall_p50": p("wall"),
        "wall_p90": p("wall", 0.9),
        "wall_p99": p("wall", 0.99),
        "wall_max": p("wall", 1.0),
        "gc": {gen: {"n": len(v), "ms_total": sum(v), "ms_max": max(v, default=0.0)} for gen, v in GC.pauses.items()},
        "gc_frozen": gc.get_freeze_count(),
        "wall_mean": statistics.fmean(r["wall"] * 1000 for r in rows),
        "cpu_mean": statistics.fmean(r["cpu"] * 1000 for r in rows),
        "update_p50": p("update"),
        "render_p50": p("render"),
        "sync_p50": p("sync"),
        "sync_mean": statistics.fmean(r["sync"] * 1000 for r in rows),
        "present_p50": p("present"),
        "present_mean": statistics.fmean(r["present"] * 1000 for r in rows),
        "target_switches": SWITCHES["n"] / max(1, n),
        "target_switch_ms": SWITCHES["cost"] * 1000 / max(1, n),
        "counts": {
            "enemies": len(getattr(g, "enemies", ())),
            "particles": len(getattr(g, "particles", ()) or ()),
            "sparks": len(getattr(g, "sparks", ()) or ()),
        },
    }
    if tracer:
        out["systems"] = {k: (v * 1000 / n, tracer.calls[k] / n) for k, v in tracer.excl.items()}
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["sw", "gpu"], default="sw")
    ap.add_argument("--frames", type=int, default=300)
    ap.add_argument("--slices", default="sky,cave,water")
    ap.add_argument("--trace", action="store_true")
    ap.add_argument("--gpu-sync", action="store_true", help="wait for the GPU to finish each frame before present")
    ap.add_argument(
        "--no-present",
        action="store_true",
        help="never present (with --gpu-sync: the GPU's own time, without the compositor's frame cap)",
    )
    ap.add_argument("--cprofile", metavar="FILE", help="cProfile the slices into FILE (pstats)")
    ap.add_argument("--repeat", type=int, default=1, help="play the slices this many times, keep the last")
    ap.add_argument("--json", metavar="FILE")
    ap.add_argument("--scripts", metavar="DIR", help="run with this scripts/ folder instead of the working tree's")
    ap.add_argument("--variant", default="", help="comma-separated what-if variants (variants.py)")
    args = ap.parse_args()

    box = sandbox()
    if args.scripts:
        # Another scripts/ (e.g. a copy with mypyc-compiled modules next to the .py files)
        os.remove(os.path.join(box, "scripts"))
        os.symlink(os.path.abspath(args.scripts), os.path.join(box, "scripts"))
    try:
        os.chdir(box)
        sys.path[0] = box
        os.environ["SDL_AUDIODRIVER"] = "dummy"
        os.environ["NINJA_GAME_TESTING"] = "0"
        os.environ.setdefault("NINJA_LOG_LEVEL", "WARN")
        if args.mode == "sw":
            os.environ["SDL_VIDEODRIVER"] = "dummy"
            os.environ["NINJA_GPU"] = "0"
        s = ProbeSession(args.mode)
        s.boot(clock())
        s.gpu_sync = args.gpu_sync and args.mode == "gpu"
        if args.no_present:
            s.present = lambda: None
        s.warm_files()
        for _ in range(smod.MENU_FRAMES):
            s.step()
        if args.mode == "gpu":
            count_target_switches(s)
        variants.apply(args.variant)
        GC.install()
        tracer = None
        if args.trace:
            tracer = Tracer()
            for t in TRACED:
                tracer.wrap(*t)
        results = {}
        prof = None
        if args.cprofile:
            import cProfile

            prof = cProfile.Profile()
        for _ in range(max(1, args.repeat)):
            for name in args.slices.split(","):
                results[name] = play_slice(s, name, args.frames, tracer, prof)
        if prof is not None:
            prof.dump_stats(os.path.join(ROOT, args.cprofile) if not os.path.isabs(args.cprofile) else args.cprofile)
        report(args, results)
        if args.json:
            with open(args.json, "w") as f:
                json.dump({"mode": args.mode, "trace": args.trace, "slices": results}, f, indent=1)
    finally:
        os.chdir(ROOT)
        shutil.rmtree(box, ignore_errors=True)


def report(args, results: dict) -> None:
    print(
        f"\nmode={args.mode} trace={args.trace} gpu_sync={args.gpu_sync} frames={args.frames}"
        f" variant={args.variant or '-'}"
    )
    print(
        f"{'slice':6} {'wall p50':>9} {'p90':>7} {'mean':>7} {'cpu mean':>9} {'upd p50':>8} {'rnd p50':>8}"
        f" {'gpu wait':>9} {'pres p50':>9}"
    )
    for name, r in results.items():
        print(
            f"{name:6} {r['wall_p50']:9.2f} {r['wall_p90']:7.2f} {r['wall_mean']:7.2f} {r['cpu_mean']:9.2f}"
            f" {r['update_p50']:8.2f} {r['render_p50']:8.2f} {r['sync_p50']:9.2f} {r['present_p50']:9.2f}"
            f"   switches/frame {r['target_switches']:.1f} ({r['target_switch_ms']:.2f} ms)"
        )
    print(f"{'slice':6} {'frames':>6} {'p99':>7} {'max':>7}  gc collections (n, total ms, max ms) per gen 0/1/2")
    for name, r in results.items():
        gcs = "  ".join(f"{v['n']:4d} {v['ms_total']:6.2f} {v['ms_max']:5.2f}" for v in r["gc"].values())
        print(f"{name:6} {r['frames']:6d} {r['wall_p99']:7.2f} {r['wall_max']:7.2f}  {gcs}   frozen {r['gc_frozen']}")
    if not args.trace:
        return
    labels = sorted({k for r in results.values() for k in r["systems"]})
    rows = sorted(labels, key=lambda k: -sum(r["systems"].get(k, (0, 0))[0] for r in results.values()))
    print(f"\n{'system (exclusive ms/frame, calls/frame)':44}" + "".join(f"{n:>16}" for n in results))
    for k in rows:
        cells = []
        for r in results.values():
            ms, calls = r["systems"].get(k, (0.0, 0.0))
            cells.append(f"{ms:8.3f} ({calls:5.0f})")
        print(f"{k:44}" + "".join(cells))


if __name__ == "__main__":
    main()
