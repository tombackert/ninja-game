"""Every boss against every kind of player.

python -m tools.rl.boss.measure --bosses script,mixed,free --fights 400
"""

from __future__ import annotations

import argparse
import json
import math
import os
from collections import Counter
from multiprocessing import get_context

import numpy as np

OUT = os.path.join("out", "boss")
ATTACKS = ("crouch", "aim", "call", "wind_up")


class Player:
    """A trained ninja's net, by name, or None for a scripted one."""

    def __init__(self, path: str, seed: int):
        from scripts.duel.policy import NumpyDuelPolicy

        self.policy = _nets.setdefault(path, None) or NumpyDuelPolicy.load(path)
        _nets[path] = self.policy
        self.rng = np.random.default_rng(seed)

    def choose(self, obs: np.ndarray, mask: np.ndarray) -> int:
        return self.policy.sample(obs, self.rng, temperature=1.0, top_p=1.0, mask=mask)[0]

    @staticmethod
    def load(name: str, seed: int):
        path = os.path.join(OUT, f"{name}.npz")
        return Player(path, seed) if name.startswith("ninja") else None


_nets: dict = {}


def fights(job: tuple) -> list:
    kind, level, name, seeds = job
    from scripts.boss_policy import KINDS, PolicyBrain
    from tools.rl.boss.fight import play
    from tools.rl.boss.ninjas import make

    out = []
    for seed in seeds:
        brain = None
        if kind in KINDS:
            brain = PolicyBrain(kind, seed, level)
        ninja = make(name, seed, Player.load(name, seed))
        if kind == "blocking" and hasattr(ninja, "OPEN"):
            ninja.OPEN = {"dazed"}  # he has learned that nothing else counts
        r = play(kind, ninja, brain, seed=seed)
        out.append({k: r[k] for k in ("win", "timeout", "frames", "lives", "hp")}
                   | {"taken": dict(r["taken"]), "picks": dict(r["picks"])})  # fmt: skip
    return out


def summary(rows: list) -> dict:
    n = len(rows)
    wins = sum(r["win"] for r in rows)
    picks: Counter = Counter()
    for r in rows:
        picks.update({k: v for k, v in r["picks"].items() if k in ATTACKS})
    many = sum(picks.values()) or 1
    return {
        "n": n, "win": wins / n, "error": 1.96 * math.sqrt(max(wins / n * (1 - wins / n), 0.25 / n) / n),
        "timeout": sum(r["timeout"] for r in rows) / n, "seconds": sum(r["frames"] for r in rows) / n / 60,
        "hits": 6 - sum(r["hp"] for r in rows) / n,
        "attacks": {k: round(picks[k] / many, 2) for k in ATTACKS},
    }  # fmt: skip


def table(cells: list, count: int, jobs: int) -> dict:
    """Results for (kind, level, ninja) cells, `count` fights each."""
    step = 25
    todo = [(k, lv, n, range(10_000_000 + a, 10_000_000 + min(a + step, count)))
            for k, lv, n in cells for a in range(0, count, step)]  # fmt: skip
    rows: dict = {}
    with get_context("spawn").Pool(jobs) as pool:
        for job, part in zip(todo, pool.imap(fights, todo)):
            rows.setdefault(job[:3], []).extend(part)
    return {cell: summary(r) for cell, r in rows.items()}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bosses", default="script,blocking,mixed,unruled,free")
    ap.add_argument("--ninjas", default="beginner,average,good")
    ap.add_argument("--levels", default="1")
    ap.add_argument("--fights", type=int, default=400)
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--json", default=None)
    args = ap.parse_args()
    levels = [float(v) for v in args.levels.split(",")]
    cells = [(b, lv, n) for b in args.bosses.split(",") for lv in levels for n in args.ninjas.split(",")]
    found = table(cells, args.fights, args.jobs)
    for (boss, level, ninja), s in found.items():
        print(f"{boss:9} {level:4.2f} {ninja:14} ninja wins {s['win'] * 100:3.0f} % ±{s['error'] * 100:2.0f}  "
              f"{s['seconds']:4.0f} s  hits {s['hits']:.1f}  timeouts {s['timeout']:.2f}  {s['attacks']}")  # fmt: skip
    if args.json:
        with open(args.json, "w") as f:
            json.dump([{"boss": b, "level": lv, "ninja": n, **s} for (b, lv, n), s in found.items()], f, indent=1)


if __name__ == "__main__":
    main()
