"""Multiplayer netcode benchmark (real processes, emulated networks).

Plays the online mode the way two friends do: the dedicated server, the
host's game client on loopback, and the friend's game client behind
tools/mp_netem.py with a network profile. Both clients are the real game
(app.py -> MultiplayerGameState with the "runner" autopilot, SDL dummy
drivers), so prediction, reconciliation and interpolation run as in a
real session, and both quit the way a player closes the window.

Each run reduces the session logs (docs/multiplayer.md#session-logs) to
the core metrics of docs/design/online-benchmark.md, section 9.
Several runs per profile (different netem seeds) are reduced to their
median, since single runs move with timing noise.

The profiles are starting values until a real session calibrates them;
mp_netem's jitter is uniform and independent per packet, so it reorders
more than a real line with the same jitter would.

Like the single-player suite (python -m tools.bench), results are shown
next to a reference point, docs/benchmarks/netbench-baseline.json; --save
records a new one.

Usage:
    python tools/mp_netbench.py                         # all profiles, 3 runs each (~6 min)
    python tools/mp_netbench.py --quick                 # 1 short run per profile (~1.5 min)
    python tools/mp_netbench.py --profiles wlan --runs 5
    python tools/mp_netbench.py --save                  # record a new reference point
    python tools/mp_netbench.py --out try.json          # save the results elsewhere
    python tools/mp_netbench.py --compare try.json      # compare with those instead
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE = os.path.join(REPO, "docs", "benchmarks", "netbench-baseline.json")

# name -> (description, mp_netem arguments; None = friend connects directly)
PROFILES: Dict[str, tuple[str, Optional[List[str]]]] = {
    "loopback": ("both on this machine", None),
    "internet": (
        "wired lines within Germany",
        ["--delay-ms", "12", "--jitter-ms", "4", "--loss", "0.005", "--mtu", "1200"],
    ),
    "wlan": (
        "friend on Wi-Fi at home",
        [
            "--delay-ms",
            "15",
            "--jitter-ms",
            "10",
            "--loss",
            "0.01",
            "--mtu",
            "1200",
            "--doze-ms",
            "40",
            "--doze-period-ms",
            "500",
        ],
    ),
    "bad_wlan": (
        "weak Wi-Fi, power-save bursts",
        [
            "--delay-ms",
            "15",
            "--jitter-ms",
            "25",
            "--loss",
            "0.02",
            "--mtu",
            "1200",
            "--doze-ms",
            "80",
            "--doze-period-ms",
            "300",
        ],
    ),
    "burst_wlan": (
        "bursty Wi-Fi (Gilbert-Elliott loss, correlated jitter, doze, dups)",
        [
            "--delay-ms",
            "20",
            "--jitter-ms",
            "25",
            "--jitter-corr",
            "0.65",
            "--loss",
            "0.03",
            "--burst-loss",
            "0.45",
            "--mtu",
            "1200",
            "--doze-ms",
            "80",
            "--doze-period-ms",
            "350",
            "--dup",
            "0.005",
        ],
    ),
    "heavy_combat": (
        "Level 9 (48 enemies) + Rifle combat over bursty congested internet",
        [
            "--delay-ms",
            "30",
            "--jitter-ms",
            "20",
            "--jitter-corr",
            "0.60",
            "--loss",
            "0.025",
            "--burst-loss",
            "0.40",
            "--mtu",
            "1200",
            "--spike-ms",
            "85",
            "--spike-period-ms",
            "2500",
            "--spike-duration-ms",
            "180",
            "--dup",
            "0.005",
        ],
    ),
}

# Per-profile gameplay workload overrides (defaults: level 0, runner, Default weapon)
PROFILE_WORKLOADS: Dict[str, Dict[str, Any]] = {
    "heavy_combat": {"level": 9, "pattern": "combat", "start_weapon": "Rifle"},
}

# Strict guardrail & regression thresholds checked by --check.
# Each entry is (metric_key, op, limit) where op is "<=" or ">=".
THRESHOLDS: Dict[str, List[tuple[str, str, float]]] = {
    "loopback": [
        ("friend.corrections_per_min", "<=", 0.5),
        ("host.corrections_per_min", "<=", 0.5),
        ("friend.freezes_per_min", "<=", 0.5),
        ("host.freezes_per_min", "<=", 0.5),
        ("friend.view_age_p95_ms", "<=", 60.0),
        ("host.view_age_p95_ms", "<=", 60.0),
        ("server.max_packet_bytes", "<=", 1200.0),
        ("server.friend_s2c_kbps", "<=", 500.0),
        ("server.tick_ms_p95", "<=", 2.5),
        ("friend.reconcile_ms_p95", "<=", 0.25),
        ("friend.fps_p50", ">=", 55.0),
    ],
    "internet": [
        ("friend.corrections_per_min", "<=", 1.0),
        ("host.corrections_per_min", "<=", 1.0),
        ("friend.freezes_per_min", "<=", 1.0),
        ("host.freezes_per_min", "<=", 1.0),
        ("friend.view_age_p95_ms", "<=", 85.0),
        ("server.max_packet_bytes", "<=", 1200.0),
        ("server.friend_s2c_kbps", "<=", 500.0),
        ("server.tick_ms_p95", "<=", 2.5),
        ("friend.reconcile_ms_p95", "<=", 0.35),
        ("friend.fps_p50", ">=", 55.0),
    ],
    "wlan": [
        ("friend.corrections_per_min", "<=", 1.0),
        ("host.corrections_per_min", "<=", 1.0),
        ("friend.freezes_per_min", "<=", 1.0),
        ("host.freezes_per_min", "<=", 1.0),
        ("friend.view_age_p95_ms", "<=", 110.0),
        ("server.max_packet_bytes", "<=", 1200.0),
        ("server.friend_s2c_kbps", "<=", 500.0),
        ("server.tick_ms_p95", "<=", 2.5),
        ("friend.reconcile_ms_p95", "<=", 0.35),
        ("friend.fps_p50", ">=", 55.0),
    ],
    "bad_wlan": [
        ("friend.corrections_per_min", "<=", 2.0),
        ("host.corrections_per_min", "<=", 1.0),
        ("friend.freezes_per_min", "<=", 2.0),
        ("friend.freeze_max_ms", "<=", 250.0),
        ("friend.view_age_p95_ms", "<=", 190.0),
        ("server.max_packet_bytes", "<=", 1200.0),
        ("server.friend_s2c_kbps", "<=", 500.0),
        ("server.tick_ms_p95", "<=", 3.0),
        ("friend.reconcile_ms_p95", "<=", 0.45),
        ("friend.fps_p50", ">=", 55.0),
    ],
    "burst_wlan": [
        ("friend.corrections_per_min", "<=", 4.0),
        ("host.corrections_per_min", "<=", 1.0),
        ("friend.freezes_per_min", "<=", 4.0),
        ("friend.freeze_max_ms", "<=", 250.0),
        ("friend.view_age_p95_ms", "<=", 220.0),
        ("server.max_packet_bytes", "<=", 1200.0),
        ("server.friend_s2c_kbps", "<=", 500.0),
        ("server.tick_ms_p95", "<=", 3.0),
        ("friend.reconcile_ms_p95", "<=", 0.45),
        ("friend.fps_p50", ">=", 55.0),
    ],
    "heavy_combat": [
        ("friend.corrections_per_min", "<=", 6.0),
        ("host.corrections_per_min", "<=", 2.0),
        ("friend.freezes_per_min", "<=", 4.0),
        ("friend.freeze_max_ms", "<=", 250.0),
        ("friend.view_age_p95_ms", "<=", 220.0),
        ("server.max_packet_bytes", "<=", 1200.0),
        ("server.friend_s2c_kbps", "<=", 500.0),
        ("server.tick_ms_p95", "<=", 3.5),
        ("friend.reconcile_ms_p95", "<=", 0.55),
        ("friend.fps_p50", ">=", 55.0),
    ],
}

# The friend's first seconds (joining, interpolation delay settling) are not scored
WARMUP_S = 3.0
# Player data that must never change during a benchmark
PLAYER_FILES = ("data/settings.json", "data/collectables.json", "data/best_times.json")

# Rows of the result table: (key, label, decimals)
ROWS: List[tuple[str, str, int]] = [
    ("friend.corrections_per_min", "friend: own ninja snaps / min", 1),
    ("host.corrections_per_min", "host: own ninja snaps / min", 1),
    ("friend.freezes_per_min", "friend sees host freeze / min", 1),
    ("host.freezes_per_min", "host sees friend freeze / min", 1),
    ("friend.freeze_max_ms", "longest freeze seen by friend (ms)", 0),
    ("friend.view_age_p95_ms", "friend: view age p95 (ms)", 0),
    ("host.view_age_p95_ms", "host: view age p95 (ms)", 0),
    ("server.friend_starved_pct", "ticks w/o new friend input (%)", 1),
    ("server.friend_burst_pct", "ticks with 2+ friend inputs (%)", 1),
    ("server.host_starved_pct", "ticks w/o new host input (%)", 1),
    ("server.friend_no_step_pct", "ticks friend's ninja made no step (%)", 1),
    ("server.friend_multi_step_pct", "ticks friend's ninja made 2+ steps (%)", 1),
    ("server.friend_filled", "server: filled input holes (count)", 0),
    ("friend.mispredictions_per_min", "friend: mispredictions / min", 0),
    ("friend.correction_max_px", "friend: largest snap (px)", 1),
    ("friend.rtt_p50_ms", "friend: RTT p50 (ms)", 1),
    ("friend.rtt_p95_ms", "friend: RTT p95 (ms)", 1),
    ("friend.stalls_per_min", "friend: snapshot stalls / min", 1),
    ("friend.s2c_loss_pct", "loss server -> friend (%)", 2),
    ("server.friend_c2s_loss_pct", "loss friend -> server (%)", 2),
    ("server.friend_s2c_kbps", "bandwidth to friend (kbit/s)", 0),
    ("server.friend_c2s_kbps", "bandwidth from friend (kbit/s)", 0),
    ("server.delta_bytes_p95", "delta packet p95 (bytes)", 0),
    ("server.max_packet_bytes", "largest packet (bytes)", 0),
    ("server.tick_ms_p95", "server tick p95 (ms)", 2),
    ("friend.reconcile_ms_p95", "friend: reconcile p95 (ms)", 2),
    ("friend.fps_p50", "friend: fps", 0),
]


# ---------------------------------------------------------------------------
# Client mode: one real game client that quits after --duration seconds
# ---------------------------------------------------------------------------


def client_main(args: argparse.Namespace) -> int:
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    os.environ["NINJA_MP_AUTOPILOT"] = args.pattern
    os.environ["NINJA_MP_METRICS"] = args.log
    os.environ["NINJA_DEATH_LOG"] = "0"
    os.chdir(REPO)
    sys.path.insert(0, REPO)
    import pygame

    # Strip pygame.SCALED under SDL dummy driver to avoid software renderer
    # fallback overhead (~0.75 ms/frame artifact not present on a real GPU).
    orig_set_mode = pygame.display.set_mode

    def _headless_set_mode(size=(0, 0), flags=0, depth=0, display=0, vsync=0):
        return orig_set_mode(size, flags & ~getattr(pygame, "SCALED", 0), depth, display, 0)

    pygame.display.set_mode = _headless_set_mode

    import app

    sys.argv = ["app.py", "--multiplayer", "--host", "127.0.0.1", "--port", str(args.port), "--name", args.name]
    deadline = time.time() + args.duration
    stop_file = getattr(args, "stop_file", None)
    real_get = pygame.event.get
    check_counter = 0

    def get_events(*a: Any, **kw: Any) -> list:
        nonlocal check_counter
        events = real_get(*a, **kw)
        should_stop = time.time() >= deadline
        if not should_stop and stop_file:
            check_counter += 1
            if check_counter % 6 == 0 and os.path.exists(stop_file):
                should_stop = True
        if should_stop:
            events.append(pygame.event.Event(pygame.QUIT))  # like closing the window
        return events

    pygame.event.get = get_events
    app.main()
    return 0


def _wait_for_marker(
    path: str,
    marker: str,
    proc: subprocess.Popen,
    timeout: float = 5.0,
    poll_s: float = 0.03,
) -> bool:
    """Wait until ``path`` contains ``marker`` or ``proc`` exits."""
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        if proc.poll() is not None:
            return False
        try:
            with open(path) as f:
                if marker in f.read():
                    return True
        except OSError:
            pass
        time.sleep(poll_s)
    return False


# ---------------------------------------------------------------------------
# One benchmark run
# ---------------------------------------------------------------------------


def run_once(
    profile: str,
    seed: int,
    duration: float,
    port: int,
    level: Optional[int],
    workdir: str,
) -> Dict[str, Any]:
    """Server + host client + friend client (through netem); returns the reduced metrics."""
    _, netem_args = PROFILES[profile]
    workload = PROFILE_WORKLOADS.get(profile, {})
    eff_level = workload.get("level", 0) if level is None else level
    pattern = workload.get("pattern", "runner")
    start_weapon = workload.get("start_weapon", "Default")
    server_log = os.path.join(workdir, "server.jsonl")
    host_log = os.path.join(workdir, "host.jsonl")
    friend_log = os.path.join(workdir, "friend.jsonl")
    proc_log = os.path.join(workdir, "processes.log")
    host_stop = os.path.join(workdir, "host.stop")
    out = open(proc_log, "w")
    procs: List[subprocess.Popen] = []

    def spawn(cmd: List[str]) -> subprocess.Popen:
        p = subprocess.Popen([sys.executable, *cmd], cwd=REPO, stdout=out, stderr=subprocess.STDOUT)
        procs.append(p)
        return p

    friend_port = port
    try:
        server_cmd = [
            "server.py",
            "--port",
            str(port),
            "--level",
            str(eff_level),
            "--countdown",
            "0",
            "--auto-start",
            "--metrics-file",
            server_log,
        ]
        if start_weapon != "Default":
            server_cmd.extend(["--start-weapon", start_weapon])
        server = spawn(server_cmd)
        _wait_for_marker(server_log, '"type": "session"', server, timeout=5.0)
        if netem_args is not None:
            friend_port = port + 1
            netem = spawn(
                [
                    "tools/mp_netem.py",
                    "--listen-port",
                    str(friend_port),
                    "--server-port",
                    str(port),
                    *netem_args,
                    "--seed",
                    str(seed),
                ]
            )
            _wait_for_marker(proc_log, "[netem]", netem, timeout=3.0)
        me = os.path.abspath(__file__)
        host = spawn(
            [
                me,
                "--client",
                "--port",
                str(port),
                "--name",
                "Host",
                "--pattern",
                pattern,
                "--duration",
                str(duration + 5),
                "--log",
                host_log,
                "--stop-file",
                host_stop,
            ]
        )
        # Wait until the host client has started and joined (as in a real session)
        _wait_for_marker(server_log, '"event": "client_joined"', host, timeout=5.0)
        friend = spawn(
            [
                me,
                "--client",
                "--port",
                str(friend_port),
                "--name",
                "Friend",
                "--pattern",
                pattern,
                "--duration",
                str(duration),
                "--log",
                friend_log,
            ]
        )
        friend.wait(timeout=duration + 60)
        # Signal host to close its window cleanly right after friend finishes
        try:
            with open(host_stop, "w") as sf:
                sf.write("stop\n")
        except OSError:
            pass
        host.wait(timeout=15)
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for p in procs:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
        out.close()

    return reduce_run(_load(server_log), _load(host_log), _load(friend_log))


def _load(path: str) -> List[Dict[str, Any]]:
    if not os.path.exists(path):
        return []
    with open(path) as f:
        return [json.loads(line) for line in f if line.strip()]


# ---------------------------------------------------------------------------
# Reducing session logs to the core metrics
# ---------------------------------------------------------------------------


def _samples(records: List[Dict[str, Any]], start: float, end: float) -> List[Dict[str, Any]]:
    return [r for r in records if r.get("type") == "sample" and start <= r["t"] <= end]


def _median(values: List[float]) -> Optional[float]:
    return statistics.median(values) if values else None


def _client_metrics(samples: List[Dict[str, Any]]) -> Dict[str, Any]:
    secs = len(samples)
    if not secs:
        return {}

    def per_min(key: str) -> float:
        return 60.0 * sum(s.get(key, 0) for s in samples) / secs

    def med(key: str) -> Optional[float]:
        return _median([s[key] for s in samples if s.get(key) is not None])

    def top(key: str) -> float:
        return max((s[key] for s in samples if s.get(key) is not None), default=0.0)

    lost = sum(s["link_lost"] for s in samples)
    expected = sum(s["link_rx_packets"] - s["link_duplicates"] - s["link_late"] + s["link_lost"] for s in samples)
    return {
        "seconds": secs,
        "fps_p50": med("fps"),
        "rtt_p50_ms": med("rtt_ms_p50"),
        "rtt_p95_ms": med("rtt_ms_p95"),
        "corrections_per_min": per_min("corrections"),
        "mispredictions_per_min": per_min("mispredictions"),
        "correction_max_px": top("reconcile_px_max"),
        "reconcile_ms_p95": med("reconcile_ms_p95"),
        "view_age_p95_ms": med("view_age_ms_p95"),
        "freezes_per_min": per_min("freezes"),
        "freeze_max_ms": top("freeze_ms_max"),
        "stalls_per_min": per_min("stalls"),
        "s2c_loss_pct": 100.0 * lost / expected if expected else 0.0,
    }


def _server_metrics(samples: List[Dict[str, Any]]) -> Dict[str, Any]:
    if not samples:
        return {}
    out: Dict[str, Any] = {
        "tick_ms_p95": _median([s["tick_ms_p95"] for s in samples if "tick_ms_p95" in s]),
        "delta_bytes_p95": _median([s["delta_bytes_p95"] for s in samples if "delta_bytes_p95" in s]),
    }
    max_packet = 0
    for who in ("Host", "Friend"):
        peers = [p for s in samples for p in s.get("peers", {}).values() if p.get("name") == who]
        if not peers:
            continue
        ticks = sum(p["ticks"]["ticks"] for p in peers)
        link = [p["link"] for p in peers]
        lost = sum(x["lost"] for x in link)
        expected = sum(x["rx_packets"] - x["duplicates"] - x["late"] + x["lost"] for x in link)
        prefix = who.lower()
        out[f"{prefix}_starved_pct"] = 100.0 * sum(p["ticks"]["starved"] for p in peers) / ticks if ticks else 0.0
        out[f"{prefix}_burst_pct"] = 100.0 * sum(p["ticks"]["burst"] for p in peers) / ticks if ticks else 0.0
        for key in ("no_step", "multi_step"):
            out[f"{prefix}_{key}_pct"] = 100.0 * sum(p["ticks"].get(key, 0) for p in peers) / ticks if ticks else 0.0
        out[f"{prefix}_filled"] = sum(p["ticks"].get("filled", 0) for p in peers)
        out[f"{prefix}_c2s_loss_pct"] = 100.0 * lost / expected if expected else 0.0
        out[f"{prefix}_s2c_kbps"] = sum(x["tx_bytes"] for x in link) * 8 / 1000.0 / len(peers)
        out[f"{prefix}_c2s_kbps"] = sum(x.get("rx_bytes", 0) for x in link) * 8 / 1000.0 / len(peers)
        max_packet = max(max_packet, max(x["tx_max_bytes"] for x in link))
    out["max_packet_bytes"] = max_packet
    return out


def reduce_run(
    server: List[Dict[str, Any]], host: List[Dict[str, Any]], friend: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """Flat metrics of one run, scored over the time both clients played."""
    friend_t = [r["t"] for r in friend if r.get("type") == "sample"]
    if not friend_t:
        return {"error": "friend wrote no samples"}
    start, end = friend_t[0] + WARMUP_S, friend_t[-1]
    result: Dict[str, Any] = {}
    for prefix, metrics in (
        ("friend", _client_metrics(_samples(friend, start, end))),
        ("host", _client_metrics(_samples(host, start, end))),
        ("server", _server_metrics(_samples(server, start, end))),
    ):
        for key, value in metrics.items():
            result[f"{prefix}.{key}"] = value
    return result


def median_of_runs(runs: List[Dict[str, Any]]) -> Dict[str, Any]:
    keys = sorted({k for r in runs for k in r if k != "error"})
    return {k: _median([r[k] for r in runs if r.get(k) is not None]) for k in keys}


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------


def check_thresholds(results: Dict[str, Any]) -> List[str]:
    """Return a list of threshold violation messages (empty if every check passes)."""
    failures: List[str] = []
    for profile, data in results.get("profiles", {}).items():
        rules = THRESHOLDS.get(profile)
        if not rules:
            continue
        med = data.get("median", {})
        for key, op, limit in rules:
            val = med.get(key)
            if val is None:
                failures.append(f"{profile}: {key} missing (required {op} {limit})")
                continue
            ok = (val <= limit) if op == "<=" else (val >= limit)
            if not ok:
                failures.append(f"{profile}: {key} = {val:.2f} (limit {op} {limit})")
    return failures


def _fmt(value: Optional[float], decimals: int) -> str:
    return "-" if value is None else f"{value:.{decimals}f}"


def print_table(results: Dict[str, Any], baseline: Optional[Dict[str, Any]]) -> None:
    profiles = list(results["profiles"])
    width = 18 if baseline else 10
    print()
    print(f"{'':38}" + "".join(f"{p:>{width}}" for p in profiles))
    for key, label, decimals in ROWS:
        cells = []
        for p in profiles:
            new = results["profiles"][p]["median"].get(key)
            if baseline and p in baseline.get("profiles", {}):
                old = baseline["profiles"][p]["median"].get(key)
                cells.append(f"{_fmt(old, decimals)} -> {_fmt(new, decimals)}")
            else:
                cells.append(_fmt(new, decimals))
        print(f"{label:38}" + "".join(f"{c:>{width}}" for c in cells))
    runs = {p: len(results["profiles"][p]["runs"]) for p in profiles}
    lvl_desc = "per-profile" if results.get("level") is None else f"level {results['level']}"
    print(f"\nmedian of {runs} runs, {results['duration']} s each, {lvl_desc}, commit {results['commit']}")
    if baseline:
        print(f"compared with commit {baseline.get('commit')} ({baseline.get('date')})")


def _git_commit() -> str:
    try:
        rev = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO, capture_output=True, text=True).stdout
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "-uno"], cwd=REPO, capture_output=True, text=True
        ).stdout
        return rev.strip() + ("+dirty" if dirty.strip() else "")
    except OSError:
        return "?"


def _player_file_times() -> Dict[str, float]:
    return {f: os.path.getmtime(os.path.join(REPO, f)) for f in PLAYER_FILES if os.path.exists(os.path.join(REPO, f))}


def bench_main(args: argparse.Namespace) -> int:
    profiles = args.profiles.split(",") if args.profiles else list(PROFILES)
    unknown = [p for p in profiles if p not in PROFILES]
    if unknown:
        print(f"unknown profile(s): {', '.join(unknown)}; known: {', '.join(PROFILES)}")
        return 2
    runs = 1 if args.quick and args.runs is None else (args.runs or 3)
    duration = args.duration or (12.0 if args.quick else 20.0)
    baseline = None
    compare = args.compare or (BASELINE if os.path.exists(BASELINE) and not args.save else None)
    if compare:
        with open(compare) as f:
            baseline = json.load(f)

    files_before = _player_file_times()
    tmp = tempfile.mkdtemp(prefix="mp_netbench_")
    t_bench_start = time.perf_counter()
    results: Dict[str, Any] = {
        "commit": _git_commit(),
        "date": time.strftime("%Y-%m-%d %H:%M"),
        "duration": duration,
        "level": args.level,
        "profiles": {},
    }
    jobs: List[tuple[str, int, int, int, str]] = []
    port = args.port
    for name in profiles:
        for i in range(runs):
            workdir = os.path.join(tmp, f"{name}-{i}")
            os.makedirs(workdir)
            jobs.append((name, i, args.seed + i, port, workdir))
            port += 10

    # Each job runs 3-4 real-time 60 Hz processes (server, host, friend, netem);
    # cap default concurrency to avoid CPU oversubscription stalls.
    default_workers = min(3, max(1, (os.cpu_count() or 4) // 4))
    workers = max(1, min(len(jobs), args.workers if args.workers is not None else default_workers))
    lvl_label = "per-profile" if args.level is None else f"level {args.level}"
    print(
        f"[netbench] {len(profiles)} profiles x {runs} runs x {duration:.0f} s "
        f"({lvl_label}, workers={workers}), logs in {tmp}"
    )

    by_profile: Dict[str, List[Optional[Dict[str, Any]]]] = {name: [None] * runs for name in profiles}

    def _run_job(job: tuple[str, int, int, int, str]) -> tuple[str, int, str, Dict[str, Any]]:
        name, idx, seed, job_port, workdir = job
        return name, idx, workdir, run_once(name, seed, duration, job_port, args.level, workdir)

    if workers == 1:
        for job in jobs:
            name, idx, workdir, result = _run_job(job)
            by_profile[name][idx] = result
            _log_run_result(name, idx, workdir, result)
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(_run_job, job) for job in jobs]
            for fut in as_completed(futs):
                name, idx, workdir, result = fut.result()
                by_profile[name][idx] = result
                _log_run_result(name, idx, workdir, result)

    for name in profiles:
        run_results = [r for r in by_profile[name] if r is not None]
        good = [r for r in run_results if "error" not in r]
        results["profiles"][name] = {"median": median_of_runs(good), "runs": run_results}

    print_table(results, baseline)
    print(f"[netbench] wall time: {time.perf_counter() - t_bench_start:.1f} s (workers={workers})")
    for path in [args.out] + ([BASELINE] if args.save else []):
        if path:
            with open(path, "w") as f:
                json.dump(results, f, indent=1)
                f.write("\n")
            print(f"saved to {os.path.relpath(path, REPO)}")

    changed = [f for f, t in _player_file_times().items() if files_before.get(f) != t]
    if changed:
        print(f"[netbench] WARNING: player data changed during the benchmark: {', '.join(changed)}")
        return 1
    failed = sum("error" in r for p in results["profiles"].values() for r in p["runs"])
    threshold_failures: List[str] = []
    if args.check:
        threshold_failures = check_thresholds(results)
        if threshold_failures:
            print("\n[netbench] CHECK FAILED:")
            for msg in threshold_failures:
                print(f"  - {msg}")
        else:
            print("\n[netbench] CHECK PASSED: all profile guardrails within thresholds.")
    if not failed and not threshold_failures and not args.keep_logs:
        shutil.rmtree(tmp, ignore_errors=True)
    return 1 if (failed or threshold_failures) else 0


def _log_run_result(name: str, idx: int, workdir: str, result: Dict[str, Any]) -> None:
    if "error" in result:
        print(f"[netbench]   {name} run {idx + 1}: FAILED ({result['error']}), see {workdir}", flush=True)
    else:
        print(
            f"[netbench]   {name} run {idx + 1}: {result.get('friend.corrections_per_min', 0):.1f} snaps/min, "
            f"view {_fmt(result.get('friend.view_age_p95_ms'), 0)} ms, "
            f"RTT p50 {_fmt(result.get('friend.rtt_p50_ms'), 1)} ms, "
            f"no_step {_fmt(result.get('server.friend_no_step_pct'), 1)} %, "
            f"bw {_fmt(result.get('server.friend_s2c_kbps'), 0)}"
            f"/{_fmt(result.get('server.friend_c2s_kbps'), 0)} kbit/s",
            flush=True,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Multiplayer netcode benchmark")
    parser.add_argument("--profiles", help=f"comma-separated, default all: {', '.join(PROFILES)}")
    parser.add_argument("--runs", type=int, default=None, help="runs per profile (default 3, --quick 1)")
    parser.add_argument("--duration", type=float, default=None, help="seconds per run (default 20, --quick 12)")
    parser.add_argument("--quick", action="store_true", help="one short run per profile")
    parser.add_argument(
        "--level", type=int, default=None, help="override level for all profiles (default: per-profile)"
    )
    parser.add_argument("--seed", type=int, default=7, help="netem seed of the first run")
    parser.add_argument("--port", type=int, default=25700, help="first server port")
    parser.add_argument("--workers", type=int, default=None, help="parallel benchmark runs (default auto up to 4)")
    parser.add_argument("--keep-logs", action="store_true", help="keep temporary session logs after a passing run")
    parser.add_argument("--check", action="store_true", help="fail with exit code 1 if any profile guardrail regresses")
    parser.add_argument("--save", action="store_true", help="record the results as the new reference point")
    parser.add_argument("--out", help="also write the results to this JSON file")
    parser.add_argument("--compare", help="compare with this results file instead of the reference point")
    # Internal: run one game client
    parser.add_argument("--client", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--name", default="Player", help=argparse.SUPPRESS)
    parser.add_argument("--pattern", default="runner", help=argparse.SUPPRESS)
    parser.add_argument("--log", help=argparse.SUPPRESS)
    parser.add_argument("--stop-file", default=None, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.client:
        args.duration = args.duration or 20.0
        return client_main(args)
    return bench_main(args)


if __name__ == "__main__":
    sys.exit(main())
