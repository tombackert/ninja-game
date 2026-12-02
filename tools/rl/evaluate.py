"""Death rate of a trained policy on its stretch, next to the planned route's.

For every goal the agent reaches, the planner is asked to take over from
there to the level's next waypoint (`handoff`).

Episodes use seeds from EVAL_SEED_BASE on, which training never sees. The
policy samples its actions (a player is not the same every attempt).
"""

from __future__ import annotations

import os

from tools.rl.ppo import EVAL_SEED_BASE


def _summary(results: list) -> dict:
    n = len(results) or 1
    goals = [r["frames"] for r in results if r["outcome"] == "goal"]
    return {
        "episodes": len(results),
        "goal": sum(r["outcome"] == "goal" for r in results) / n,
        "death": sum(r["outcome"] == "death" for r in results) / n,
        "timeout": sum(r["outcome"] == "timeout" for r in results) / n,
        "frames": sum(goals) / len(goals) if goals else float("nan"),
        "waypoints": sum(r["waypoints"] for r in results) / n,
        "kills": sum(r.get("kills", 0) for r in results) / n,  # per episode
        # of the goals: the planner took over from where the agent arrived
        "handoff": (
            (sum(r.get("handoff", True) for r in results if r["outcome"] == "goal") / len(goals))
            if goals
            else float("nan")
        ),
    }


def evaluate(
    env_kwargs: dict,
    model_path: str | None,
    episodes: int = 200,
    per_start: int = 0,
    greedy: bool = False,
) -> dict:
    """`per_start` > 0 also plays that many episodes from every waypoint of
    the stretch on (report["from"]: label and goal share per start): where in
    a long stretch the agent fails."""
    import torch

    from tools.rl.ppo import Policy
    from tools.rl.segment_env import SegmentEnv

    # The guide backs the route action; without one, it only teaches
    use_guide = env_kwargs.get("use_guide", env_kwargs.get("route_action", False))
    ek = {k: v for k, v in env_kwargs.items() if k != "use_guide"}
    env = SegmentEnv(**ek, use_guide=use_guide)
    report: dict = {"plan_frames": env.plan_frames, "enemies": None, "end": env.end}
    route = [env.run_plan(EVAL_SEED_BASE + i) for i in range(episodes)]
    report["enemies"] = len(env.game.enemies)
    report["route"] = _summary(route)
    if env.actions[-1] is None:  # the route action alone: what the agent adds to it
        results = []
        for i in range(episodes):
            env.reset(EVAL_SEED_BASE + i)
            done = False
            while not done:
                _obs, _r, done, info = env.step(env.n_actions - 1)
            results.append(info)
        report["route action"] = _summary(results)
    if model_path and os.path.exists(model_path):
        import numpy as np

        from tools.rl.ppo import _np_forward
        from tools.rl.segment_env import phys_state

        torch.set_num_threads(1)
        data = torch.load(model_path, weights_only=True)
        policy = Policy.from_checkpoint(data, env.obs_size, env.n_actions)
        weights = policy.export_numpy()
        n_act = env.n_actions
        rng = np.random.default_rng(EVAL_SEED_BASE)

        def _act(obs_arr: np.ndarray) -> int:
            logits, _ = _np_forward(weights, obs_arr)
            if greedy:
                return int(np.argmax(logits))
            ls = logits - float(logits.max())
            exps = np.exp(ls)
            cdf = np.cumsum(exps / float(exps.sum()))
            a = int(np.searchsorted(cdf, rng.random()))
            return n_act - 1 if a >= n_act else a

        results = []
        handoff_cache: dict = {}
        for i in range(episodes):
            obs = env.reset(EVAL_SEED_BASE + i)
            done = False
            while not done:
                obs, _r, done, info = env.step(_act(obs))
            if info["outcome"] == "goal":
                p = env.game.player
                hk = (phys_state(p), bool(p.collisions["down"]))
                if hk not in handoff_cache:
                    handoff_cache[hk] = env.handoff()
                info["handoff"] = handoff_cache[hk]
            results.append(info)
        report["policy"] = _summary(results)
        if per_start:
            report["from"] = []
            for w in range(len(env.waypoints)):
                runs = []
                for i in range(per_start):
                    obs = env.reset(EVAL_SEED_BASE + i, from_wp=w)
                    done = False
                    while not done:
                        obs, _r, done, info = env.step(_act(obs))
                    runs.append(info)
                label = env.waypoints[w - 1].label if w else "start"
                report["from"].append((label, _summary(runs)["goal"]))
    return report


def _eval_stretch_worker(args_tuple: tuple) -> tuple:
    lv, st, sp, base_kw, model, episodes, greedy = args_tuple
    kw = dict(base_kw, level=lv, start=st, span=sp)
    return lv, st, sp, evaluate(kw, model, episodes, greedy=greedy)


def evaluate_multi(
    stretches: list[tuple[int, int, int]],
    base_kw: dict,
    model_path: str | None,
    episodes: int = 100,
    greedy: bool = False,
    jobs: int = 1,
    on_row=None,
) -> list[tuple[int, int, int, dict]]:
    """Evaluate one policy across multiple stretches, optionally in parallel."""
    import multiprocessing as mp

    tasks = [(lv, st, sp, base_kw, model_path, episodes, greedy) for lv, st, sp in stretches]
    jobs = max(1, min(jobs, len(tasks)))
    rows = []
    if jobs > 1:
        prev_env = {}
        for var in ("VECLIB_MAXIMUM_THREADS", "OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
            prev_env[var] = os.environ.get(var)
            os.environ[var] = "1"
        try:
            ctx = mp.get_context("spawn")
            with ctx.Pool(jobs) as pool:
                for row in pool.imap(_eval_stretch_worker, tasks):
                    rows.append(row)
                    if on_row is not None:
                        on_row(*row)
        finally:
            for var, val in prev_env.items():
                if val is None:
                    os.environ.pop(var, None)
                else:
                    os.environ[var] = val
    else:
        for task in tasks:
            row = _eval_stretch_worker(task)
            rows.append(row)
            if on_row is not None:
                on_row(*row)
    return rows
