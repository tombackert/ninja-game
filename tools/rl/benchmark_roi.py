"""End-to-end ROI proof benchmark for Ninja Game RL (Env throughput + Policy vs Scripted Bots).

Usage:
    SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 -m tools.rl.benchmark_roi
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List

import numpy as np

from scripts.duel.bots import make_bot
from scripts.duel.env import DuelEnv
from scripts.duel.policy import DEFAULT_MODEL_DIR, NumpyDuelPolicy
from tools.rl.train_duel import evaluate_head_to_head, evaluate_policy, print_eval_report


def benchmark_inference_latency(model_path: str, n_calls: int = 5000) -> float:
    """Measure pure-NumPy inference latency in milliseconds (no PyTorch needed at runtime!)."""
    pol = NumpyDuelPolicy.load(model_path)
    obs: np.ndarray = np.zeros(92, dtype=np.float32)
    rng = np.random.default_rng(0)
    # Warmup
    for _ in range(100):
        pol.sample(obs, rng, temperature=0.5)
    t0 = time.perf_counter()
    for _ in range(n_calls):
        pol.sample(obs, rng, temperature=0.5)
    return (time.perf_counter() - t0) * 1000.0 / n_calls


def evaluate_scripted_baseline(
    bot_name: str = "tactician",
    opponents=("passive", "rusher", "zoner", "acrobat", "tactician"),
    episodes_per_opp: int = 60,
    seed_base: int = 900_000,
) -> Dict[str, Any]:
    """Evaluate our strongest hand-coded bot on the exact same test suite as RL policies."""
    per_opp: Dict[str, Any] = {}
    all_eps: List[Dict[str, Any]] = []
    for opp_idx, opp in enumerate(opponents):
        env = DuelEnv(
            arena_ids=(0, 1, 2),
            action_repeat=4,
            reaction_delay=0,
            max_ticks=1800,
            opponent_bot=opp,
            canonical=False,
            seed=seed_base + opp_idx * 1000,
        )
        bot = make_bot(bot_name, seed=seed_base + 555 + opp_idx)
        eps = []
        for ep in range(episodes_per_opp):
            env.reset(seed=seed_base + opp_idx * 1000 + ep, arena_id=ep % 3, swap_sides=(ep % 2 == 1))
            bot.reset(seed_base + 555 + opp_idx * 1000 + ep)
            done = False
            while not done:
                act = bot.act(env.sim, 0)
                _, _, done, info = env.step(act)
            eps.append(info)
            all_eps.append(info)
        per_opp[opp] = _agg(eps)
    return {"model": f"scripted:{bot_name}", "per_opponent": per_opp, "overall": _agg(all_eps), "top_actions": []}


def _agg(eps: List[Dict[str, Any]]) -> Dict[str, float]:
    return {
        "win_rate": float(np.mean([e["win"] for e in eps])),
        "hp_diff": float(np.mean([e["hp_diff"] for e in eps])),
        "avg_secs": float(np.mean([e["ticks"] / 60.0 for e in eps])),
        "parries": float(np.mean([e["parries"] for e in eps])),
        "clashes": float(np.mean([e["clashes"] for e in eps])),
        "stomps": float(np.mean([e["stomps"] for e in eps])),
        "counters": float(np.mean([e["counter_hits"] for e in eps])),
        "wall_jumps": float(np.mean([e["wall_jumps"] for e in eps])),
        "flip_rate": float(np.mean([e["flip_rate"] for e in eps])),
        "action_entropy": float(np.mean([e["action_entropy"] for e in eps])),
    }


def main() -> int:
    report: Dict[str, Any] = {}
    print("=== 1. Scripted Baseline: Hand-Coded TacticianBot (0ms delay) ===")
    tac = evaluate_scripted_baseline("tactician", episodes_per_opp=60)
    print_eval_report(tac)
    report["tactician_bot"] = tac

    models = [
        ("v1_baseline", os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v1.npz"), 1, 0.35),
        ("apprentice", os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_apprentice.npz"), 1, 0.95),
        ("v2_masked_rl", os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v2.npz"), 1, 0.30),
        ("v3_shadow_rival", os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v3.npz"), 1, 0.68),
        ("v3_oni_master", os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v3.npz"), 1, 0.20),
    ]
    for label, path, delay, temp in models:
        if not os.path.exists(path):
            continue
        rep = evaluate_policy(path, episodes_per_opp=60, reaction_delay=delay, temperature=temp)
        lat_ms = benchmark_inference_latency(path)
        rep["inference_ms"] = lat_ms
        print_eval_report(rep)
        print(f"Pure-NumPy inference latency: {lat_ms:.3f} ms/decision")
        report[label] = rep

    v1_p = os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v1.npz")
    v2_p = os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v2.npz")
    v3_p = os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v3.npz")
    if os.path.exists(v3_p) and os.path.exists(v1_p):
        h2h_31 = evaluate_head_to_head(v3_p, v1_p, episodes=60, reaction_delay=1, temperature=0.30)
        print(
            f"\nH2H v3 vs v1: win={h2h_31['win_rate']:.0%}, "
            f"hpΔ={h2h_31['hp_diff']:+.2f}, parries={h2h_31['parries']:.2f}"
        )
        report["h2h_v3_vs_v1"] = h2h_31
    if os.path.exists(v3_p) and os.path.exists(v2_p):
        h2h_32 = evaluate_head_to_head(v3_p, v2_p, episodes=60, reaction_delay=1, temperature=0.30)
        print(
            f"H2H v3 vs v2: win={h2h_32['win_rate']:.0%}, "
            f"hpΔ={h2h_32['hp_diff']:+.2f}, parries={h2h_32['parries']:.2f}"
        )
        report["h2h_v3_vs_v2"] = h2h_32

    os.makedirs("out", exist_ok=True)
    with open("out/rl_roi_report.json", "w") as f:
        json.dump(report, f, indent=2)
    print("\nSaved full ROI benchmark to out/rl_roi_report.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
