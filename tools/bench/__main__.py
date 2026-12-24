"""Benchmark suite: how fast the game starts, loads, plays and draws.

Usage (from the repo root):
    python -m tools.bench                  # 3 sessions, compared with the baseline
    python -m tools.bench --quick          # one short session, for a quick look
    python -m tools.bench --only water     # run only specific scenario(s) (e.g. water,levels,stages,zoom)
    python -m tools.bench --full           # render every frame (disable stratified burst sampling)
    python -m tools.bench --check          # exit 1 if a metric got worse beyond noise
    python -m tools.bench --against main   # the working tree next to a commit, sessions interleaved
    python -m tools.bench --windows        # + the GPU renderer and the web build in real windows,
                                           # HD graphics off and on (gpu.py, web.py; ~4 min)
    python -m tools.bench --save           # all of it, recorded as the new baseline + history point,
                                           # rebuild BENCHMARKS.md, its charts and the dashboard
    python -m tools.bench --save --reference   # ... and make it the score's 1000
    python -m tools.bench --profile [sky|cave|water|play|levels|full]
                                           # fast targeted cProfile (default: play, ~5 s)
    python -m tools.bench history          # backfill the history from git (see history.py)
    python -m tools.bench report           # rebuild BENCHMARKS.md and the dashboard from the stored results

A session (session.py) plays a campaign through levels 0-6 the way a player
does, from start-up to the last level-complete screen, and times every
frame; a probe (probe.py) times any version of the game as a black box,
which is what the history back to the first commit is made of.

Every session runs in a fresh process in a throwaway sandbox: the working
tree's code and assets, but none of data/'s player files (best times,
coins, replays, settings), which the game would otherwise read and write.
Results are only comparable on the same machine; BENCHMARKS.md names it.
"""

from __future__ import annotations

import argparse
import datetime
import os
import shutil
import subprocess
import sys
import tempfile
import time

from .metrics import BY_KEY, GROUPS, METRICS, change, fmt, score
from .runner import (
    BASELINE,
    BENCH_DIR,
    HISTORY,
    ROOT,
    commit_info,
    git,
    keep_awake,
    load,
    machine,
    merge_sessions,
    power_warning,
    run_probes,
    run_sessions,
    same_machine,
    sandbox,
    save_json,
    spawn,
    working_tree_dirty,
)


# --- reporting -----------------------------------------------------------------
def color(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if sys.stdout.isatty() else text


def compare(result: dict, baseline: dict | None, partial: bool = False) -> list[str]:
    """Print the results next to the baseline; return the metrics that got worse."""
    now = result["metrics"]
    before = (baseline or {}).get("metrics", {})
    worse = []
    # Sessions of this run disagree by more than the tolerance: something else
    # loaded the machine, so a change of these says nothing. Both sides count:
    # in an A/B (--against) the other side's sessions can be the ones that disagree
    spread = {
        k: max(result.get("spread", {}).get(k, 0), (baseline or {}).get("spread", {}).get(k, 0))
        for k in {*result.get("spread", {}), *(baseline or {}).get("spread", {})}
    }
    noisy = [m for m in METRICS if (not partial or m.key in now) and spread.get(m.key, 0) / 2 > max(m.tolerance, 0.05)]
    if baseline:
        print(f"\nBaseline: {baseline['commit']} ({baseline['measured'][:10]}), {baseline['sessions']} sessions")
        if not same_machine(baseline.get("machine"), machine()):
            print(color("  measured on another machine: differences say little", "33"))
    print(f"{'':34}{'baseline':>16}{'now':>16}{'change':>10}")
    for group, title in GROUPS:
        optional = partial or group in ("gpu", "web")  # (measured with --windows only)
        rows = [m for m in METRICS if m.group == group and (m.key in now or (not optional and m.key in before))]
        if not rows:
            continue
        print(f"\n{title}")
        for m in rows:
            b, n = before.get(m.key), now.get(m.key)
            mark = ""
            if b is not None and n is not None:
                verdict = change(m, b, n)
                pctg = (n - b) / b * 100 if b else 0
                mark = {"better": color(f"{pctg:+.1f}%", "32"), "worse": color(f"{pctg:+.1f}%", "31")}.get(
                    verdict, f"{pctg:+.1f}%"
                )
                if m in noisy:
                    mark = f"{pctg:+.1f}% ~"
                elif verdict == "worse":
                    worse.append(m.key)
            print(f"  {m.label:32}{fmt(m, b):>16}{fmt(m, n):>16}{mark:>10}")
    stages = result.get("detail", {}).get("render_stages")
    if stages:
        print("\nRender stages by world (p50 ms: world / compose / hud / present)")
        for name, st in stages.items():
            parts = " / ".join(f"{st.get(k, 0.0):.2f}" for k in ("world", "compose", "hud", "present"))
            total = sum(st.get(k, 0.0) for k in ("world", "compose", "hud", "present"))
            print(f"  {name:10s}{parts:30s}  (sum {total:.2f} ms)")
    reference = (baseline or {}).get("reference")
    if reference and not partial:
        s = score(now, reference["metrics"])
        print(f"\nScore {s:.0f}  (reference {reference['commit']} = 1000; higher is faster)" if s else "")
    if noisy:
        print(
            color(
                "\n~ sessions disagreed (another program busy?), not counted: "
                + ", ".join(f"{m.label} ±{spread[m.key] * 50:.0f}%" for m in noisy),
                "33",
            )
        )
    if result.get("wakes"):
        print(
            color(
                f"\nThe machine slept {result['wakes']}x: Frame max, Frames > 16.7 ms and Hitches are unreliable", "33"
            )
        )
    if result.get("nondeterministic"):
        print(color(f"\nSimulation differed between sessions in: {', '.join(result['nondeterministic'])}", "31"))
    if baseline and baseline.get("fingerprint"):
        changed = [k for k, v in result["fingerprint"].items() if baseline["fingerprint"].get(k, v) != v]
        if changed:
            print(color(f"\nGameplay changed against the baseline in: {', '.join(changed)}", "33"))
            print("  (same inputs, different outcome: expected after gameplay or map changes, a bug otherwise)")
    unfinished = [
        k for k, v in result.get("fingerprint", {}).items() if not v.get("finished", True) and not k.startswith("W")
    ]  # W: world levels, cut at WORLD_FRAMES
    if unfinished:
        print(
            f"\nRuns that did not reach the finish (played their full length, still measured): {', '.join(unfinished)}"
        )
    if result.get("errors"):
        print(color("\nScenarios that failed:", "31"))
        for name, err in result["errors"].items():
            print(f"  {name}: {err}")
    return worse


def save(result: dict, probe: dict, new_reference: bool = False) -> None:
    """Record a full run: new baseline, history point, BENCHMARKS.md."""
    info = commit_info()
    dirty = working_tree_dirty()
    old = load(BASELINE, None)
    baseline = {
        "commit": info["commit"] + ("+" if dirty else ""),
        "subject": info["subject"],
        "measured": datetime.datetime.now().isoformat(timespec="seconds"),
        "machine": machine(),
        **result,
        "probe": probe,
    }
    # The score's reference stays the first saved run on this machine
    if not new_reference and old and old.get("reference") and same_machine(old.get("machine"), baseline["machine"]):
        baseline["reference"] = old["reference"]
    else:
        baseline["reference"] = {"commit": baseline["commit"], "metrics": result["metrics"]}
    save_json(BASELINE, baseline)

    history = load(HISTORY, {"machine": machine(), "entries": []})
    entry = {
        **info,
        "commit": baseline["commit"],
        "probe": probe,
        "suite": result["metrics"],
        "suite_quick": result["quick"],
    }
    history["entries"] = [e for e in history["entries"] if e["commit"] != entry["commit"]] + [entry]
    save_json(HISTORY, history)
    from . import report

    report.write()
    print(
        f"\nSaved: {os.path.relpath(BASELINE, ROOT)}, {os.path.relpath(HISTORY, ROOT)}, BENCHMARKS.md,"
        f" {os.path.relpath(report.HTML, ROOT)}"
    )


def measure_windows(sessions: int) -> dict:
    """What the headless sessions cannot see: the GPU renderer and the web build, each in a real window."""
    runs = []
    for i in range(sessions):
        box = sandbox()
        t0 = time.time()
        try:
            runs.append(spawn("gpu.py", box))
        finally:
            shutil.rmtree(box, ignore_errors=True)
        failed = "".join(f", {name}: {err}" for name, err in runs[-1]["errors"].items())
        print(f"  GPU window {i + 1}/{sessions}: {time.time() - t0:.1f} s{failed}")
    from . import web

    result = merge_sessions(runs)
    t0 = time.time()
    in_browser = web.measure()
    if in_browser:
        print(f"  web build in Chromium: {time.time() - t0:.1f} s")
    result["metrics"].update(in_browser)
    return result


def checkout(rev: str) -> tuple[str, dict]:
    """A throwaway clone of the repo at `rev` (the repo itself is not touched)."""
    info = commit_info(rev)
    clone = tempfile.mkdtemp(prefix="ninja-bench-against-")
    subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", ROOT, clone], check=True)
    subprocess.run(["git", "checkout", "-q", "-f", "--detach", info["commit"]], cwd=clone, check=True)
    return clone, info


def against(rev: str, sessions: int, quick: bool, extra=()) -> tuple[dict, dict]:
    """Sessions of `rev` and of the working tree, interleaved (so drift of the
    machine hits both alike); both merged, `rev`'s shaped as a baseline."""
    clone, info = checkout(rev)
    runs: dict[str, list[dict]] = {"rev": [], "tree": []}
    session_args = (["--quick"] if quick else []) + list(extra)
    try:
        for i in range(sessions):
            for side, src, name in (("rev", clone, info["commit"]), ("tree", ROOT, "working tree")):
                box = sandbox(src)
                t0 = time.time()
                try:
                    r = spawn("session.py", box, session_args)
                finally:
                    shutil.rmtree(box, ignore_errors=True)
                runs[side].append(r)
                p50 = r["metrics"].get("frame.p50_ms")
                p50_str = f", frame p50 {p50:.2f} ms" if p50 is not None else ""
                print(
                    f"  session {i + 1}/{sessions} {name:>12}: {time.time() - t0:.1f} s{p50_str}"
                    + (f", errors in {', '.join(r['errors'])}" if r["errors"] else "")
                )
    finally:
        shutil.rmtree(clone, ignore_errors=True)
    base = {
        "commit": info["commit"],
        "subject": info["subject"],
        "measured": datetime.datetime.now().isoformat(timespec="seconds"),
        "machine": machine(),
        **merge_sessions(runs["rev"]),
    }
    return merge_sessions(runs["tree"]), base


PROFILE_TARGETS = {
    "sky": [(6, "best", 100, 300)],
    "cave": [(9, "dev", 100, 300)],
    "water": [(25, "best", 1000, 300)],
    "play": [(6, "best", 100, 200), (9, "dev", 100, 200), (25, "best", 1000, 200)],
}


def profile(target: str, quick: bool) -> None:
    """cProfile a targeted gameplay slice (fast, ~3-5 s) or full session (`full`)."""
    box = sandbox()
    prof = os.path.join(box, "session.prof")
    try:
        env = dict(os.environ, BENCH_T0=repr(time.perf_counter()))
        if target == "full":
            args = ["--root", box, "--out", os.path.join(box, "r.json")] + (["--quick"] if quick else [])
            subprocess.run(
                [sys.executable, "-m", "cProfile", "-o", prof, os.path.join(BENCH_DIR, "session.py"), *args],
                env=env,
                stdout=subprocess.DEVNULL,
                check=True,
            )
        else:
            # Profile only the hot target (skipping startup, warmup and setup)
            code = (
                "import cProfile, os, sys, time\n"
                f"sys.path.insert(0, {ROOT!r})\n"
                "from tools.bench import session as smod\n"
                f"os.chdir({box!r})\n"
                f"sys.path[0] = {os.path.abspath(box)!r}\n"
                "os.environ['SDL_VIDEODRIVER'] = 'dummy'\n"
                "os.environ['SDL_AUDIODRIVER'] = 'dummy'\n"
                "os.environ['NINJA_GAME_TESTING'] = '0'\n"
                "os.environ.setdefault('NINJA_LOG_LEVEL', 'WARN')\n"
                f"s = smod.Session(quick={quick!r})\n"
                "s.boot(time.perf_counter())\n"
                "s.warm_files()\n"
                "for _ in range(smod.MENU_FRAMES): s.step()\n"
                "pr = cProfile.Profile()\n"
                f"target = {target!r}\n"
                "if target == 'levels':\n"
                "    pr.enable(); s.levels(); pr.disable()\n"
                "else:\n"
                f"    slices = {PROFILE_TARGETS!r}[target]\n"
                "    for lvl, kind, skip, n_frames in slices:\n"
                "        gs, run, rec, tick = s._prepare_slice(lvl, kind, skip)\n"
                "        g = gs.game\n"
                "        pr.enable()\n"
                "        for _ in range(n_frames):\n"
                "            smod.keep_alive(g.player)\n"
                "            actions = []\n"
                "            if not g.dead and not getattr(g, 'hitstop', 0):\n"
                "                run.resync(tick, g.player)\n"
                "                run.feed(tick, g.player, g.movement, g.audio)\n"
                "                actions = rec.get(tick, [])\n"
                "                tick += 1\n"
                "            s.step(actions)\n"
                "            if s.sm.current is not gs: break\n"
                "        pr.disable()\n"
                f"pr.dump_stats({prof!r})\n"
            )
            subprocess.run([sys.executable, "-c", code], env=env, stdout=subprocess.DEVNULL, check=True)
        import pstats

        print(f"\ncProfile ({target}, sorted by tottime):")
        pstats.Stats(prof).sort_stats("tottime").print_stats(25)
    finally:
        shutil.rmtree(box, ignore_errors=True)


def main() -> None:
    if sys.argv[1:2] == ["history"]:  # its own options (and --help)
        from . import history

        history.main(sys.argv[2:])
        return
    ap = argparse.ArgumentParser(
        prog="python -m tools.bench", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("command", nargs="?", choices=["run", "report"], default="run")
    ap.add_argument(
        "--sessions", type=int, help="sessions to take the median of (default 3; 5 with --check or --against)"
    )
    ap.add_argument("--quick", action="store_true", help="one short session (levels 0-2), for a quick look")
    ap.add_argument("--full", action="store_true", help="render every single frame (disable stratified burst sampling)")
    ap.add_argument("--only", metavar="SCENARIOS", help="comma-separated scenarios (e.g. water,levels,stages,zoom)")
    ap.add_argument("--check", action="store_true", help="exit 1 if a metric got worse than the baseline")
    ap.add_argument("--save", action="store_true", help="record as baseline + history point, rebuild BENCHMARKS.md")
    ap.add_argument(
        "--windows",
        action="store_true",
        help="also measure the GPU renderer and the web build in real windows (part of --save)",
    )
    ap.add_argument("--reference", action="store_true", help="with --save: make this run the score's 1000")
    ap.add_argument(
        "--profile",
        nargs="?",
        const="play",
        choices=["play", "sky", "cave", "water", "levels", "full"],
        help="cProfile a fast targeted slice (default: play) or the full session",
    )
    ap.add_argument("--against", metavar="REV", help="compare with commit REV (e.g. main) instead of the baseline")
    ap.add_argument("--json", metavar="PATH", help="also write the merged result to PATH")
    args, rest = ap.parse_known_args()

    if args.command == "report":
        from . import report

        report.write()
        print("BENCHMARKS.md, docs/benchmarks/*.svg and docs/benchmarks/dashboard.html rebuilt")
        return
    if rest:
        ap.error(f"unrecognized arguments: {' '.join(rest)}")
    if args.profile:
        profile(args.profile, args.quick)
        return
    if args.save and (args.quick or args.only):
        ap.error("--save records full runs only (drop --quick / --only)")
    if args.reference and not args.save:
        ap.error("--reference only goes with --save")
    if args.against and args.save:
        ap.error("--against compares two trees; --save records the working tree alone")
    if args.against and not git("rev-parse", "--verify", "--quiet", f"{args.against}^{{commit}}"):
        ap.error(f"--against: no commit {args.against!r}")

    extra: list[str] = []
    if args.full:
        extra.append("--full")
    if args.only:
        extra += ["--only", args.only]

    # A gate (--check) or an A/B (--against) needs the median to hold to a few
    # percent: run to run, frame p50 moves by about 3-5 %
    sessions = 1 if args.quick else args.sessions or (5 if args.check or args.against else 3)
    t0 = time.time()
    keep_awake()
    mode = " (quick)" if args.quick else (" (full render)" if args.full else "")
    only_note = f" [{args.only}]" if args.only else ""
    print(f"Benchmark: {sessions} session(s){mode}{only_note} on {machine()['cpu']}")
    if power_warning():
        print(color(power_warning() or "", "33"))
    if args.against:
        result, baseline = against(args.against, sessions, args.quick, extra=extra)
        baseline["reference"] = (load(BASELINE, None) or {}).get("reference")
    else:
        result = run_sessions(sessions, args.quick, extra=extra)
        baseline = load(BASELINE, None)
    if args.windows or args.save:
        windows = measure_windows(sessions)
        for part in ("metrics", "spread", "errors"):
            result[part].update(windows[part])
        result["detail"]["gpu"] = windows["detail"]
    probe = run_probes(3) if args.save else None
    print(f"done in {time.time() - t0:.1f} s")
    if args.json:
        save_json(os.path.abspath(args.json), result)
    worse = compare(result, baseline, partial=bool(args.only))
    if args.save:
        save(result, probe or {}, new_reference=args.reference)
    if args.check and worse:
        print(color(f"\nWorse than the baseline: {', '.join(BY_KEY[k].label for k in worse)}", "31"))
        sys.exit(1)


if __name__ == "__main__":
    main()
