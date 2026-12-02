"""Learned playtester for the fights along a level's planned route.

    python -m tools.rl threats 11                 # enemies near each segment of the route
    python -m tools.rl train 11 10 --span 3       # PPO on segments 10-12 of level 11
    python -m tools.rl eval 11 10 --span 3        # death rate of the trained policy

`eval` also runs the planned route itself from the same starts (no dodging):
the gap between the two shows what the enemies cost a player who reacts
versus one who does not. Models go to tools/rl/models/<level>_<start>_<span>.pt.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time

MODELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models")

# Curated 10-stretch combat training suite across campaign worlds/hazards
COMBAT_STRETCHES: tuple[tuple[int, int, int], ...] = (
    (11, 9, 3),
    (11, 22, 10),
    (11, 36, 3),
    (12, 13, 5),
    (12, 22, 3),
    (14, 31, 3),
    (15, 19, 3),
    (17, 10, 3),
    (18, 20, 5),
    (20, 0, 3),
)

# Held-out combat stretches for zero-shot generalization testing
HELD_OUT_STRETCHES: tuple[tuple[int, int, int], ...] = (
    (12, 1, 3),
    (17, 18, 3),
    (19, 24, 6),
    (20, 22, 3),
)


def parse_stretch(spec: str) -> tuple[int, int, int]:
    """Parse 'level/start[/span]' or 'level:start[:span]' into (level, start, span)."""
    sep = "/" if "/" in spec else ":"
    parts = [int(x) for x in spec.split(sep)]
    if len(parts) == 2:
        return parts[0], parts[1], 3
    if len(parts) == 3:
        return parts[0], parts[1], parts[2]
    raise ValueError(f"invalid stretch spec {spec!r}; expected level/start[/span]")


def _model_path(level: int, start: int, span: int) -> str:
    return os.path.join(MODELS, f"{level}_{start}_{span}.pt")


def _named_model_path(name: str) -> str:
    if name.endswith((".pt", ".npz")) or os.sep in name:
        return name
    npz = os.path.join(MODELS, f"{name}.npz")
    pt = os.path.join(MODELS, f"{name}.pt")
    if os.path.exists(pt):
        return pt
    if os.path.exists(npz):
        return npz
    return pt


def _env_kwargs(args) -> dict:
    kw = {
        "level": args.level,
        "start": args.start,
        "span": args.span,
        "action_repeat": args.repeat,
        "reaction_delay": args.delay,
        "route_action": not args.no_route_action,
    }
    if getattr(args, "no_guide", False):
        kw["use_guide"] = False
    if getattr(args, "fast_guide", False):
        kw["fast_guide"] = True
    return kw


def cmd_threats(args) -> int:
    from tools.rl.segment_env import segment_threats

    print(f"level {args.level}: segment, waypoint, planned frames, enemies near")
    for i, (label, frames, count) in enumerate(segment_threats(args.level)):
        print(f"{i:>3}  {label:<28} {frames:>5}  {'#' * count}{count if count else ''}")
    return 0


def cmd_train(args) -> int:
    import torch

    from tools.rl.ppo import Config, train

    cfg = Config(
        total_steps=args.steps,
        n_envs=args.envs,
        seed=args.seed,
        route_bias=args.route_bias,
        bc_rounds=args.imitate,
        hidden=args.hidden,
        init_model=_named_model_path(args.init_model) if args.init_model else None,
    )
    t0 = time.time()
    policy = train(dict(_env_kwargs(args), spread=args.spread), cfg)
    os.makedirs(MODELS, exist_ok=True)
    path = _named_model_path(args.out) if args.out else _model_path(args.level, args.start, args.span)
    torch.save(
        {"state": policy.state_dict(), "env": _env_kwargs(args), "hidden": policy.hidden, "arch": policy.arch}, path
    )
    print(f"[train] saved {path} after {time.time() - t0:.0f}s")
    return 0


def cmd_train_multi(args) -> int:
    import torch

    from tools.rl.ppo import Config, train

    stretches = [parse_stretch(s) for s in args.stretches] if args.stretches else list(COMBAT_STRETCHES)
    base_kw: dict = {
        "action_repeat": args.repeat,
        "reaction_delay": args.delay,
        "route_action": not args.no_route_action,
        "spread": args.spread,
    }
    if args.no_guide:
        base_kw["use_guide"] = False
    env_specs = [dict(base_kw, level=lv, start=st, span=sp) for lv, st, sp in stretches]
    cfg = Config(
        total_steps=args.steps,
        n_envs=args.envs,
        n_steps=512,
        lr=2e-4,
        ent_coef=0.006,
        ent_coef_end=0.0005,
        target_kl=0.02,
        seed=args.seed,
        route_bias=args.route_bias,
        route_anchor=args.route_anchor if not args.no_guide and not args.no_route_action else 0.0,
        critic_warmup=3,
        weight_decay=1e-4,
        bc_rounds=args.imitate,
        hidden=args.hidden,
        init_model=_named_model_path(args.init_model) if args.init_model else None,
    )
    t0 = time.time()
    policy = train(env_specs, cfg)
    os.makedirs(MODELS, exist_ok=True)
    path = _named_model_path(args.out)
    save_env = {k: v for k, v in base_kw.items() if k != "spread"}
    torch.save(
        {
            "state": policy.state_dict(),
            "env": save_env,
            "stretches": stretches,
            "hidden": policy.hidden,
            "arch": policy.arch,
        },
        path,
    )
    print(f"[train-multi] saved {path} ({len(stretches)} stretches) after {time.time() - t0:.0f}s")
    return 0


def cmd_eval(args) -> int:
    from tools.rl.evaluate import evaluate

    model = _named_model_path(args.model) if args.model else _model_path(args.level, args.start, args.span)
    report = evaluate(_env_kwargs(args), model, args.episodes, args.per_start, greedy=args.greedy)
    if args.json:
        print(json.dumps(report))
        return 0
    print(f"level {args.level}, segments {args.start}-{report['end'] - 1}, {args.episodes} episodes each")
    for name in ("policy", "route action", "route"):
        r = report.get(name)
        if r is None:
            continue
        print(
            f"  {name:<12} goal {r['goal']:.0%}  death {r['death']:.0%}  timeout {r['timeout']:.0%}  "
            f"kills {r['kills']:.1f}  frames to goal {r['frames']:.0f} (plan {report['plan_frames']})"
            + (f"  planner takes over {r['handoff']:.0%}" if name == "policy" else "")
        )
    for label, goal in report.get("from", []):
        print(f"  from {label:<28} goal {goal:.0%}")
    return 0


def cmd_eval_multi(args) -> int:
    from tools.rl.evaluate import evaluate_multi

    model = _named_model_path(args.model)
    if args.stretches:
        stretches = [parse_stretch(s) for s in args.stretches]
    else:
        stretches = list(COMBAT_STRETCHES) + list(HELD_OUT_STRETCHES)
    seen_set = set(COMBAT_STRETCHES)
    base_kw: dict = {
        "action_repeat": args.repeat,
        "reaction_delay": args.delay,
        "route_action": not args.no_route_action,
    }
    if args.no_guide:
        base_kw["use_guide"] = False
    jobs = max(1, min(args.jobs, len(stretches)))
    if not args.json:
        print(
            f"model: {model} ({args.episodes} episodes/stretch, greedy={args.greedy}, "
            f"no_guide={args.no_guide}, jobs={jobs})",
            flush=True,
        )
        print(
            f"{'stretch':<10} {'split':<7} {'blind':>6} {'route_act':>9} {'policy':>7} {'handoff':>8} {'frames':>7}",
            flush=True,
        )

    def _print_row(lv: int, st: int, sp: int, rep: dict) -> None:
        if args.json:
            return
        b = rep["route"]["goal"]
        ra = rep["route action"]["goal"] if "route action" in rep else float("nan")
        p = rep["policy"]["goal"] if "policy" in rep else float("nan")
        ho = rep["policy"]["handoff"] if "policy" in rep else float("nan")
        fr = rep["policy"]["frames"] if "policy" in rep else float("nan")
        tag = "train" if (lv, st, sp) in seen_set else "unseen"
        print(f"{lv:>2}/{st:<2}/{sp:<2}  {tag:<7} {b:>5.0%}  {ra:>8.0%}  {p:>6.0%}  {ho:>7.0%}  {fr:>6.0f}", flush=True)

    raw_rows = evaluate_multi(
        stretches, base_kw, model, args.episodes, greedy=args.greedy, jobs=jobs, on_row=_print_row
    )
    rows = [(lv, st, sp, (lv, st, sp) in seen_set, rep) for lv, st, sp, rep in raw_rows]
    if args.json:
        print(json.dumps([{"stretch": f"{lv}/{st}/{sp}", "seen": sn, "report": r} for lv, st, sp, sn, r in rows]))
        return 0
    for tag, pred in (("train", lambda sn: sn), ("unseen", lambda sn: not sn)):
        sub_r = [r for _, _, _, sn, r in rows if pred(sn) and "policy" in r]
        if sub_r:
            mean_p = sum(r["policy"]["goal"] for r in sub_r) / len(sub_r)
            mean_ra = sum(r.get("route action", r["route"])["goal"] for r in sub_r) / len(sub_r)
            mean_b = sum(r["route"]["goal"] for r in sub_r) / len(sub_r)
            print(
                f"MEAN ({tag}, n={len(sub_r)}): blind {mean_b:.1%}  route_act {mean_ra:.1%}  policy {mean_p:.1%}",
                flush=True,
            )
    return 0


def cmd_export(args) -> int:
    import numpy as np

    from tools.rl.policy_np import DEFAULT_GENERALIST_NPZ, NumpySegmentPolicy, export_checkpoint

    src = _named_model_path(args.model)
    dst = args.out or (DEFAULT_GENERALIST_NPZ if args.model == "generalist" else None)
    out = export_checkpoint(src, dst, actor_only=not args.keep_critic)
    pol = NumpySegmentPolicy.load(out)
    # Benchmark inference latency
    dummy = np.zeros(pol.obs_size, dtype=np.float32)
    t0 = time.perf_counter()
    for _ in range(500):
        pol.forward(dummy)
    ms = (time.perf_counter() - t0) * 1000.0 / 500.0
    kb = os.path.getsize(out) / 1024.0
    print(f"[export] {src} -> {out} ({kb:.0f} KB, obs={pol.obs_size}, act={pol.n_actions}, {ms:.3f} ms/step)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools.rl")
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("threats")
    t.add_argument("level", type=int)
    for name in ("train", "eval"):
        p = sub.add_parser(name)
        p.add_argument("level", type=int)
        p.add_argument("start", type=int)
        p.add_argument("--span", type=int, default=3)
        p.add_argument("--repeat", type=int, default=4, help="frames per decision")
        p.add_argument("--delay", type=int, default=12, help="reaction delay in frames")
        p.add_argument("--no-route-action", action="store_true", help="only the agent's own moves, no route action")
        p.add_argument("--no-guide", action="store_true", help="skip building/loading the search guide (fast pure RL)")
        p.add_argument("--fast-guide", action="store_true", help="build a 1-round fast guide when uncached")
        if name == "train":
            p.add_argument("--steps", type=int, default=600_000)
            p.add_argument("--envs", type=int, default=os.cpu_count() or 2)
            p.add_argument("--seed", type=int, default=0)
            p.add_argument("--route-bias", type=float, default=3.0, help="initial preference for the route action")
            p.add_argument("--spread", type=float, default=0.5, help="share of episodes started at a later waypoint")
            p.add_argument("--imitate", type=int, default=0, help="rounds of imitating the planner before PPO")
            p.add_argument("--hidden", type=int, default=256, help="units per hidden layer")
            p.add_argument(
                "--init-model", default=None, help="warm-start from an existing checkpoint (e.g. generalist)"
            )
            p.add_argument("--out", default=None, help="custom output checkpoint name or path")
        else:
            p.add_argument("--episodes", type=int, default=200)
            p.add_argument("--json", action="store_true")
            p.add_argument("--per-start", type=int, default=0, help="also play N episodes from every waypoint on")
            p.add_argument("--model", default=None, help="explicit checkpoint name or path")
            p.add_argument("--greedy", action="store_true", help="play deterministically (argmax logits)")
    tm = sub.add_parser("train-multi", help="train one generalist policy across multiple stretches")
    tm.add_argument("stretches", nargs="*", help="level/start[/span] specs (default: COMBAT_STRETCHES)")
    tm.add_argument("--out", default="generalist", help="output checkpoint name or path")
    tm.add_argument("--repeat", type=int, default=4)
    tm.add_argument("--delay", type=int, default=12)
    tm.add_argument("--no-route-action", action="store_true")
    tm.add_argument("--no-guide", action="store_true")
    tm.add_argument("--steps", type=int, default=1_500_000)
    tm.add_argument("--envs", type=int, default=os.cpu_count() or 2)
    tm.add_argument("--seed", type=int, default=0)
    tm.add_argument("--route-bias", type=float, default=3.0)
    tm.add_argument("--route-anchor", type=float, default=0.04, help="gentle anchor toward ROUTE action")
    tm.add_argument("--spread", type=float, default=0.5)
    tm.add_argument("--imitate", type=int, default=0)
    tm.add_argument("--hidden", type=int, default=384)
    tm.add_argument("--init-model", default=None)

    em = sub.add_parser("eval-multi", help="evaluate one checkpoint across multiple stretches")
    em.add_argument("stretches", nargs="*", help="level/start[/span] specs (default: train + held-out combat)")
    em.add_argument("--model", default="generalist", help="checkpoint name or path")
    em.add_argument("--repeat", type=int, default=4)
    em.add_argument("--delay", type=int, default=12)
    em.add_argument("--no-route-action", action="store_true")
    em.add_argument("--no-guide", action="store_true")
    em.add_argument("--episodes", type=int, default=100)
    em.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 2))
    em.add_argument("--greedy", action="store_true")
    em.add_argument("--json", action="store_true")

    ex = sub.add_parser("export", help="export a .pt policy checkpoint to lightweight pure-NumPy .npz")
    ex.add_argument("model", help="checkpoint name (e.g. generalist) or path")
    ex.add_argument("--out", default=None, help="destination .npz path")
    ex.add_argument("--keep-critic", action="store_true", help="include value head weights in .npz")

    args = ap.parse_args(argv)
    return {
        "threats": cmd_threats,
        "train": cmd_train,
        "eval": cmd_eval,
        "train-multi": cmd_train_multi,
        "eval-multi": cmd_eval_multi,
        "export": cmd_export,
    }[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
