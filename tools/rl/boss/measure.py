"""How often which player wins against which guardian.

    python -m tools.rl.boss.measure --bosses gatekeeper,deep_warden --fights 400

Up to three fights in a row are one player's tries: a guardian remembers, and the
table shows the first and the last of them.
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
    """(kind, mind, ninja, seeds): `mind` is "net" or "random"."""
    kind, mind, name, seeds = job
    from scripts.guardians import GUARDIANS
    from scripts.guardians.brain import Brain
    from tools.rl.boss.fight import TRIES, play
    from tools.rl.boss.ninjas import make

    out = []
    for seed in seeds:
        ninja = make(name, seed, Player.load(name, seed), kind)
        for k in range(TRIES if kind in GUARDIANS else 1):
            brain = Brain(kind if mind == "net" else "", seed + k) if kind in GUARDIANS else None
            if hasattr(ninja, "seen"):
                ninja.seen.clear()
            r = play(kind, ninja, brain, seed=seed + k, again=k > 0)
            out.append({**r, "try": k, **{c: dict(r[c]) for c in ("taken", "picks", "gave")}})
    return out


def share(rows: list, key: str) -> dict:
    found: Counter = Counter()
    for r in rows:
        found.update(r[key])
    return {k: round(v / len(rows), 2) for k, v in found.most_common()}


def summary(rows: list) -> dict:
    n = len(rows)
    last = max(r["try"] for r in rows)
    wins = sum(r["win"] for r in rows)
    win = [[r["win"] for r in rows if r["try"] == k] for k in (0, last)]
    return {
        "n": n, "win": wins / n, "error": 1.96 * math.sqrt(max(wins / n * (1 - wins / n), 0.25 / n) / n),
        "first": sum(win[0]) / len(win[0]), "last": sum(win[1]) / len(win[1]),
        "timeout": sum(r["timeout"] for r in rows) / n, "seconds": sum(r["frames"] for r in rows) / n / 60,
        "hits": sum(r["hits"] for r in rows) / n,
        "picks": share(rows, "picks"), "taken": share(rows, "taken"), "gave": share(rows, "gave"),
    }  # fmt: skip


def table(cells: list, count: int, jobs: int) -> dict:
    """Results for (kind, mind, ninja) cells, `count` players each."""
    step = 25
    todo = [(k, m, n, range(10_000_000 + 10 * a, 10_000_000 + 10 * min(a + step, count), 10))
            for k, m, n in cells for a in range(0, count, step)]  # fmt: skip
    rows: dict = {}
    with get_context("spawn").Pool(jobs) as pool:
        for job, part in zip(todo, pool.imap(fights, todo)):
            rows.setdefault(job[:3], []).extend(part)
    return {cell: summary(r) for cell, r in rows.items()}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bosses", default="gatekeeper,deep_warden")
    ap.add_argument("--minds", default="net", help="net, random")
    ap.add_argument("--ninjas", default="beginner,average,good,masher")
    ap.add_argument("--fights", type=int, default=200, help="players for each line")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--more", action="store_true", help="what he did, what hit, when he was hit")
    ap.add_argument("--json", default=None)
    args = ap.parse_args()
    cells = [(b, m, n) for b in args.bosses.split(",") for m in args.minds.split(",") for n in args.ninjas.split(",")
             if b != "gatekeeper" or m == args.minds.split(",")[0]]  # fmt: skip
    found = table(cells, args.fights, args.jobs)
    for (boss, mind, ninja), s in found.items():
        print(f"{boss:11} {mind:6} {ninja:9} ninja wins {s['win'] * 100:3.0f} % ±{s['error'] * 100:2.0f}  "
              f"(first {s['first'] * 100:3.0f}, last {s['last'] * 100:3.0f})  {s['seconds']:4.0f} s  "
              f"hits {s['hits']:.1f}  timeouts {s['timeout']:.2f}")  # fmt: skip
        if args.more:
            for key in ("picks", "taken", "gave"):
                print(f"    {key:6} {s[key]}")
    if args.json:
        with open(args.json, "w") as f:
            json.dump([{"boss": b, "mind": m, "ninja": n, **s} for (b, m, n), s in found.items()], f, indent=1)


if __name__ == "__main__":
    main()
