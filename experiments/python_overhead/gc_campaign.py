#!/usr/bin/env python3
"""Garbage collection over the benchmark's campaign (levels 0-6): which
collections run, how long they pause, in which frames, and what freezing
the heap after each level load changes.

    python experiments/python_overhead/gc_campaign.py            # as the game is
    python experiments/python_overhead/gc_campaign.py --freeze   # gc.collect() + gc.freeze() after load_level

Runs tools/bench/session.py's campaign (every frame rendered) in its sandbox.
"""

from __future__ import annotations

import argparse
import gc
import os
import shutil
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from tools.bench import session as smod  # noqa: E402
from tools.bench.runner import sandbox  # noqa: E402

clock = time.perf_counter


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--freeze", action="store_true")
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()

    box = sandbox()
    try:
        os.chdir(box)
        sys.path[0] = box
        os.environ.update(SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy", NINJA_GAME_TESTING="0")
        os.environ.setdefault("NINJA_LOG_LEVEL", "WARN")
        s = smod.Session(quick=args.quick, full=True)
        s.boot(clock())
        s.warm_files()
        load_ms: list[float] = []
        if args.freeze:
            import game as game_mod

            orig = game_mod.Game.load_level

            def load_level(self, *a, **k):
                r = orig(self, *a, **k)
                t = clock()
                gc.collect()
                gc.freeze()
                load_ms.append((clock() - t) * 1000)
                return r

            game_mod.Game.load_level = load_level

        pauses: list[tuple[int, int, float]] = []  # (frame index, generation, ms)
        t_start = [0.0]

        def watch(phase, info):
            if phase == "start":
                t_start[0] = clock()
            else:
                pauses.append((len(s.frames), info["generation"], (clock() - t_start[0]) * 1000))

        gc.callbacks.append(watch)
        s.campaign()
        gc.callbacks.remove(watch)

        f = s.frames
        play = [i for i in range(len(f)) if f.kind[i] == "play" and not f.wake[i]]
        ms = sorted(f.ms[i] for i in play)

        def q(p):
            return ms[min(len(ms) - 1, int(p * len(ms)))]

        print(f"\nfreeze={args.freeze}  play frames {len(ms)}  p50 {q(0.5):.2f}  p99 {q(0.99):.2f}  max {ms[-1]:.2f}")
        over = sum(1 for x in ms if x > 16.7)
        print(f"frames over 16.7 ms: {over}   heap after run: {len(gc.get_objects())} tracked objects")
        if load_ms:
            print(f"collect + freeze at level load: mean {statistics.fmean(load_ms):.1f} ms, max {max(load_ms):.1f} ms")
        for gen in (0, 1, 2):
            ps = [p for p in pauses if p[1] == gen]
            in_play = [p for p in ps if p[0] < len(f) and f.kind[p[0]] == "play"]
            print(
                f"gen {gen}: {len(ps):4d} collections, {sum(p[2] for p in ps):7.2f} ms total, "
                f"max {max((p[2] for p in ps), default=0):6.2f} ms; in play frames: {len(in_play)}, "
                f"max {max((p[2] for p in in_play), default=0):6.2f} ms"
            )
        slow = sorted(((f.ms[i], i) for i in play), reverse=True)[:5]
        print("slowest play frames: " + ", ".join(f"{m:.1f} ms (level {f.level[i]})" for m, i in slow))
        gen2 = [
            (p, f.kind[p[0]] if p[0] < len(f) else "end", f.level[p[0]] if p[0] < len(f) else None)
            for p in pauses
            if p[1] == 2
        ]
        print("gen 2 collections: " + ", ".join(f"{p[2]:.1f} ms in {k} (level {lv})" for p, k, lv in gen2))
    finally:
        os.chdir(ROOT)
        shutil.rmtree(box, ignore_errors=True)


if __name__ == "__main__":
    main()
