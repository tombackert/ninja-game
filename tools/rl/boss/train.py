"""Train a boss against stand-in players, or a ninja against a boss (PPO, whole fights).

    python -m tools.rl.boss.train boss mixed --minutes 4
    python -m tools.rl.boss.train ninja script --minutes 6 --out ninja_script

Every process plays whole fights in the real game and keeps what the learner
decided; the net is small enough for the CPU. Writes data/models/boss_<out>.npz
(bosses) or out/boss/<out>.npz (ninjas, only needed to measure).
"""

from __future__ import annotations

import argparse
import multiprocessing as mp
import os
import random
import time

import numpy as np

OUT = os.path.join("out", "boss")
HIDDEN = 64
CLIP, EPOCHS, BATCH, LR = 0.2, 6, 512, 6e-4


def mlp(w: dict, x: np.ndarray, head: str = "") -> np.ndarray:
    h = np.tanh(x @ w[f"{head}fc1_w"].T + w[f"{head}fc1_b"])
    return np.tanh(h @ w[f"{head}fc2_w"].T + w[f"{head}fc2_b"])


class Learner:
    """Plays with the current weights and writes down every decision."""

    def __init__(self, weights: dict, seed: int, gamma: float, lam: float = 0.95):
        self.w, self.gamma, self.lam = weights, gamma, lam
        self.rng = np.random.default_rng(seed)
        self.rows: list = []
        self.done: list = []

    def choose(self, obs: np.ndarray, mask: np.ndarray) -> int:
        logits = mlp(self.w, obs) @ self.w["pi_w"].T + self.w["pi_b"]
        logits = np.where(mask, logits, -1e9)
        logp = logits - logits.max()
        logp = logp - np.log(np.exp(logp).sum())
        action = min(int(np.searchsorted(np.cumsum(np.exp(logp)), self.rng.random())), len(logp) - 1)
        while not mask[action]:
            action -= 1
        value = float((mlp(self.w, obs, "v_") @ self.w["v_w"].T + self.w["v_b"]).item())
        self.rows.append([obs, mask.copy(), action, logp[action], value, 0.0])
        return action

    def reward(self, r: float) -> None:
        if self.rows:
            self.rows[-1][5] += r

    def finish(self) -> None:
        adv = nxt = 0.0
        for row in reversed(self.rows):
            delta = row[5] + self.gamma * nxt - row[4]
            adv = delta + self.gamma * self.lam * adv
            nxt = row[4]
            self.done.append((row[0], row[1], row[2], row[3], adv, adv + row[4]))
        self.rows = []


def rollout(job: tuple) -> tuple:
    """Fights until the learner has made `decisions`."""
    side, kind, weights, pool, decisions, seed, gamma, limit = job
    from tools.rl.boss.fight import play
    from tools.rl.boss.measure import Player
    from tools.rl.boss.ninjas import make

    rng = random.Random(seed)
    me = Learner(weights, seed, gamma)
    fights = wins = 0
    sign = 1 if side == "boss" else -1

    def tick(lost: int, struck: int) -> None:
        if lost or struck:
            me.reward(sign * (1.0 * lost - 0.6 * struck))

    while len(me.done) < decisions:
        s = rng.randrange(1 << 30)
        if side == "boss":
            name = rng.choice(pool)
            result = play(kind, make(name, s, Player.load(name, s)), me, tick, seed=s, limit=limit)
        else:
            boss = rng.choice(kind.split(","))
            result = play(boss, make("learner", s, me), None, tick, seed=s, limit=limit)
        ninja_won = result["win"]
        me.reward(sign * (-1.0 if result["timeout"] and side == "boss" else 1.0 if result["timeout"]
                          else -2.0 if ninja_won else 2.0))  # fmt: skip
        me.finish()
        fights += 1
        wins += ninja_won
    return [np.array(c) for c in zip(*me.done)], fights, wins


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("side", choices=("boss", "ninja"))
    ap.add_argument("kind", help="the boss to train, or the one(s) to train against: a,b")
    ap.add_argument("--pool", default="someone,someone,good", help="ninjas a boss meets")
    ap.add_argument("--minutes", type=float, default=4)
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--decisions", type=int, default=0, help="per round")
    ap.add_argument("--entropy", type=float, default=0.01)
    ap.add_argument("--init", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    import torch
    from torch import nn

    from scripts.boss_policy import CHOICES
    from scripts.boss_policy import MOVES as BOSS_MOVES
    from scripts.boss_policy import observe
    from tools.rl.boss.fight import game
    from tools.rl.boss.ninjas import MOVES

    torch.manual_seed(0)
    torch.set_num_threads(1)
    n_obs = len(observe(game()))
    steered = args.kind in ("free", "paced")
    n_act = len(MOVES) if args.side == "ninja" else len(BOSS_MOVES if steered else CHOICES)
    fast = args.side == "ninja" or steered
    gamma = 0.99 if fast else 0.95
    decisions = args.decisions or (16000 if fast else 4000)

    def layer(a: int, b: int, gain: float) -> nn.Linear:
        lin = nn.Linear(a, b)
        nn.init.orthogonal_(lin.weight, gain)
        nn.init.zeros_(lin.bias)
        return lin

    nets = nn.ModuleDict(
        {
            "fc1": layer(n_obs, HIDDEN, 1.4), "fc2": layer(HIDDEN, HIDDEN, 1.4), "pi": layer(HIDDEN, n_act, 0.01),
            "v_fc1": layer(n_obs, HIDDEN, 1.4), "v_fc2": layer(HIDDEN, HIDDEN, 1.4), "v": layer(HIDDEN, 1, 1.0),
        }
    )  # fmt: skip
    if args.init:
        with np.load(args.init) as data:
            for name, lin in nets.items():
                lin.weight.data = torch.tensor(data[f"{name}_w"])
                lin.bias.data = torch.tensor(data[f"{name}_b"])
    opt = torch.optim.Adam(nets.parameters(), lr=LR, eps=1e-5)

    def weights() -> dict:
        w = {}
        for name, lin in nets.items():
            w[f"{name}_w"] = lin.weight.detach().numpy().copy()
            w[f"{name}_b"] = lin.bias.detach().numpy().copy()
        return w

    out = args.out or args.kind
    path = (
        os.path.join(OUT, f"{out}.npz") if args.side == "ninja" else os.path.join("data", "models", f"boss_{out}.npz")
    )
    os.makedirs(os.path.dirname(path), exist_ok=True)
    start = time.time()
    total = fights = 0
    rnd = 0
    recent: list = []
    with mp.get_context("spawn").Pool(args.jobs) as workers:
        while time.time() - start < args.minutes * 60:
            left = max(0.05, 1 - (time.time() - start) / (args.minutes * 60))
            for group in opt.param_groups:
                group["lr"] = LR * left
            w = weights()
            jobs = [
                (args.side, args.kind, w, args.pool.split(","), decisions // args.jobs, rnd * 1000 + j, gamma, 90 * 60)
                for j in range(args.jobs)
            ]
            parts = workers.map(rollout, jobs)
            cols = [np.concatenate([p[0][i] for p in parts]) for i in range(6)]
            fights += sum(p[1] for p in parts)
            recent = (recent + [(sum(p[1] for p in parts), sum(p[2] for p in parts))])[-10:]
            obs, mask, act = torch.tensor(cols[0]), torch.tensor(cols[1]), torch.tensor(cols[2])
            old, adv, ret = (torch.tensor(cols[i], dtype=torch.float32) for i in (3, 4, 5))
            adv = (adv - adv.mean()) / (adv.std() + 1e-6)
            count = len(act)
            total += count
            for _ in range(EPOCHS):
                for idx in torch.randperm(count).split(BATCH if not fast else BATCH * 4):
                    x = obs[idx]
                    h = torch.tanh(nets["fc2"](torch.tanh(nets["fc1"](x))))
                    logits = nets["pi"](h).masked_fill(~mask[idx], -1e9)
                    logp = torch.log_softmax(logits, -1)
                    new = logp.gather(1, act[idx, None]).squeeze(1)
                    ratio = torch.exp(new - old[idx])
                    gain = torch.min(ratio * adv[idx], ratio.clamp(1 - CLIP, 1 + CLIP) * adv[idx]).mean()
                    entropy = -(logp.exp() * logp.masked_fill(~mask[idx], 0)).sum(-1).mean()
                    v = nets["v"](torch.tanh(nets["v_fc2"](torch.tanh(nets["v_fc1"](x))))).squeeze(-1)
                    loss = -gain - args.entropy * entropy + 0.5 * ((v - ret[idx]) ** 2).mean()
                    opt.zero_grad()
                    loss.backward()
                    nn.utils.clip_grad_norm_(nets.parameters(), 0.5)
                    opt.step()
            rnd += 1
            if rnd % 10 == 0:
                n, k = map(sum, zip(*recent))
                print(f"{time.time() - start:5.0f} s  round {rnd:4}  decisions {total:8}  fights {fights:6}  "
                      f"ninja wins {k / n:.2f}  entropy {entropy.item():.2f}", flush=True)  # fmt: skip
                np.savez_compressed(path, **weights(), meta_act="tanh")
    np.savez_compressed(path, **weights(), meta_act="tanh")
    print(f"wrote {path}: {total} decisions, {fights} fights, {time.time() - start:.0f} s")


if __name__ == "__main__":
    main()
