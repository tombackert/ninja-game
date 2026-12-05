"""Death rate of a trained policy on its stretch, next to the planned route's.

For every goal the agent reaches, the planner is asked to take over from
there to the level's next waypoint (`handoff`).

Episodes use seeds from EVAL_SEED_BASE on, which training never sees. The
policy samples its actions (a player is not the same every attempt).
"""

from __future__ import annotations

import os

from tools.rl.policy_np import EVAL_SEED_BASE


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
    a long stretch the agent fails. Loads `.npz` policies without PyTorch."""
    import numpy as np

    from tools.rl.policy_np import NumpySegmentPolicy
    from tools.rl.segment_env import SegmentEnv, phys_state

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
        policy = NumpySegmentPolicy.load(model_path, env.obs_size, env.n_actions)
        rng = np.random.default_rng(EVAL_SEED_BASE)
        results = []
        handoff_cache: dict = {}
        for i in range(episodes):
            obs = env.reset(EVAL_SEED_BASE + i)
            done = False
            while not done:
                obs, _r, done, info = env.step(policy.act(obs, greedy=greedy, rng=rng))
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
                        obs, _r, done, info = env.step(policy.act(obs, greedy=greedy, rng=rng))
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


def detect_combat_stretches(level: int, max_stretches: int = 4, span: int = 3) -> list[tuple[int, int, int, int]]:
    """Find disjoint highest-enemy stretches of a planned level: [(start, span, enemies, frames), ...]."""
    from tools.rl.segment_env import handoff_end, route_starts, segment_threats

    plan, _starts = route_starts(level)
    wps = plan["waypoints"]
    threats = segment_threats(level)
    n = len(threats)
    candidates: list[tuple[int, int, int, int]] = []
    i = 0
    while i < n:
        if threats[i][2] <= 0:
            i += 1
            continue
        end = handoff_end(wps, i, span)
        enemies = sum(t[2] for t in threats[i:end])
        frames = sum(t[1] for t in threats[i:end])
        candidates.append((i, end - i, enemies, frames))
        i = end
    candidates.sort(key=lambda c: (-c[2], c[0]))
    picked = sorted(candidates[:max_stretches], key=lambda c: c[0])
    return picked


def combat_profile(
    level: int,
    model_path: str | None = None,
    episodes: int = 20,
    max_stretches: int = 4,
    use_guide: bool | None = None,
    greedy: bool = True,
) -> dict:
    """Evaluate a level's top combat stretches with a pure-NumPy RL policy (no PyTorch).

    When `use_guide` is None, uses any cached guide already on disk for each stretch
    without triggering a slow guide build. Returns per-stretch pass rates, blind baseline,
    and estimated additional enemy deaths per run (`sum((1 - p) / max(p, 0.1))`)."""
    import logging

    import numpy as np

    from tools.rl.policy_np import DEFAULT_GENERALIST_NPZ, NumpySegmentPolicy
    from tools.rl.segment_env import CACHE_DIR, SegmentEnv, handoff_end, route_starts

    logging.getLogger("rng").setLevel(logging.WARNING)

    if model_path is None and os.path.exists(DEFAULT_GENERALIST_NPZ):
        model_path = DEFAULT_GENERALIST_NPZ
    policy = NumpySegmentPolicy.load(model_path) if model_path and os.path.exists(model_path) else None
    stretches = detect_combat_stretches(level, max_stretches=max_stretches)
    if not stretches:
        return {
            "level": level,
            "stretches": [],
            "model": model_path,
            "pass_rate": 1.0,
            "blind_rate": 1.0,
            "est_deaths": 0.0,
        }

    plan, _starts = route_starts(level)
    shared_game = None
    rows = []
    rng = np.random.default_rng(EVAL_SEED_BASE)
    for start, sp, _e_sum, _f_sum in stretches:
        actual_span = handoff_end(plan["waypoints"], start, sp) - start
        guide_file = os.path.join(CACHE_DIR, f"{level}_{start}_{actual_span}_guide.json")
        ug = os.path.exists(guide_file) if use_guide is None else use_guide
        env = SegmentEnv(level, start, sp, route_action=True, use_guide=ug, game=shared_game)
        if shared_game is None:
            shared_game = env.game
        blind_res = [env.run_plan(EVAL_SEED_BASE + i) for i in range(episodes)]
        blind_goal = sum(r["outcome"] == "goal" for r in blind_res) / episodes
        pol_res = []
        for i in range(episodes):
            obs = env.reset(EVAL_SEED_BASE + i)
            done = False
            while not done:
                act = policy.act(obs, greedy=greedy, rng=rng) if policy is not None else env.n_actions - 1
                obs, _r, done, info = env.step(act)
            pol_res.append(info)
        pol_goal = sum(r["outcome"] == "goal" for r in pol_res) / episodes
        pol_death = sum(r["outcome"] == "death" for r in pol_res) / episodes
        rows.append(
            {
                "start": start,
                "end": env.end,
                "span": env.span,
                "enemies": len(env.game.enemies),
                "guided": ug,
                "blind": round(blind_goal, 3),
                "pass": round(pol_goal, 3),
                "death": round(pol_death, 3),
            }
        )
    mean_pass = sum(r["pass"] for r in rows) / len(rows)
    mean_blind = sum(r["blind"] for r in rows) / len(rows)
    # Expected extra attempts/deaths across these stretches: sum((1 - p) / max(p, 0.15))
    est_deaths = sum((1.0 - r["pass"]) / max(r["pass"], 0.15) for r in rows)
    return {
        "level": level,
        "model": model_path,
        "episodes": episodes,
        "stretches": rows,
        "pass_rate": round(mean_pass, 3),
        "blind_rate": round(mean_blind, 3),
        "est_deaths": round(est_deaths, 2),
    }
