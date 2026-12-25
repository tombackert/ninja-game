"""The online test: a real server and real games play a level together.

Runs the server (server.py) and the games (app.py) as processes of their own
that talk over UDP, as in a real session (tools/mp_e2e_bot.py). In co-op, the
host starts the round, host and friend run a level's planned route to the
flag, the friend a few seconds behind, and they begin the next level. A guest
drops in halfway and leaves again. The default level has a crumbling block on
the route: each of them brings it down in turn. Fails when

- a process crashes, hangs or drops a message it could not handle,
- a snapshot does not arrive as the server sent it (codec, deltas),
- a player's world is not the server's, from crumbling blocks to enemies
  (`_world` in tools/mp_e2e_bot.py), for half a second or longer,
- the players do not get to the next level, or no block fell on the way,
- it does not run smoothly. With --lenient that is only shown: CI runners
  share their processors.

CI runs it (tools/ci.sh online, about a minute).

Usage:
    python tools/mp_e2e.py
    python tools/mp_e2e.py --level 4 --seconds 30   # any other level, that long
    python tools/mp_e2e.py --mode race --keep-logs
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
BOT = ROOT / "tools" / "mp_e2e_bot.py"

LEVEL = 23
PLAYERS = ("host", "friend", "guest")
FRIEND_BEHIND = 270  # ticks: a crumbling block is back after 209
GUEST_JOINS, GUEST_LEAVES = 1100, 1500  # ticks into the round; the banner is up at 1035

# A picture shows the own player ahead of the server (predicted) and the teammates
# behind it (interpolated). It must match the server's worlds of that time, `since`
# to `clock`, give or take MARGIN; a wrong guess is put right long before LASTS
MARGIN = 10
LASTS = 30
NEAR_PX = 8.0  # as far as anybody gets in one tick
WARMUP_S = 3  # samples not held against the speed: the level loads

Worlds = dict[tuple[int, int], dict[int, dict[str, Any]]]  # (level, round) -> hazard clock -> the note


# --- Playing ---------------------------------------------------------------------------


class Stopped(Exception):
    """The session could not be played to its end."""


def play(logs: Path, args: argparse.Namespace) -> str:
    """Run the session. Returns what stopped it, "" if nothing did."""
    procs: dict[str, subprocess.Popen] = {}

    def start(name: str, *command: str) -> None:
        with open(logs / f"{name}.out", "w") as out:
            role = "server" if name == "server" else "player"
            command = (sys.executable, str(BOT), role, "--log", str(logs / f"{name}.jsonl"), *command)
            procs[name] = subprocess.Popen(command, stdout=out, stderr=subprocess.STDOUT)

    def said(text: str) -> bool:
        return text in (logs / "server.out").read_text()

    def wait_for(done: Callable[[], bool], what: str) -> None:
        while not done():
            for name, proc in procs.items():
                if proc.poll() or (name == "server" and proc.poll() is not None):
                    raise Stopped(f"{name} crashed (exit code {proc.poll()})")
            if time.monotonic() > deadline:
                raise Stopped(f"timed out waiting for {what}")
            time.sleep(0.05)

    port = ("--port", str(args.port))
    metrics = {name: ("--metrics-file", str(logs / f"{name}-net.jsonl")) for name in ("server", *PLAYERS)}
    deadline = time.monotonic() + 60 + (args.seconds or 90)
    try:
        game = ("--level", str(args.level), "--mode", args.mode, "--countdown", "1", "--start-weapon", "Gun")
        start("server", "--", *port, *game, *metrics["server"])
        wait_for(lambda: said("Server started"), "the server")
        for name in PLAYERS:
            behind, leave = 0, args.seconds * 60
            if name == "friend":
                behind = FRIEND_BEHIND
            elif name == "guest":
                leave = GUEST_LEAVES
                wait_for(lambda: _clock(logs / "server.jsonl") >= GUEST_JOINS, "the round to get going")
            user = ("--name", name.capitalize(), "--user-dir", str(logs / f"{name}-user"))
            start(name, *port, *user, *metrics[name], "--behind", str(behind), "--leave-at", str(leave))
            wait_for(lambda: said(f"'{name.capitalize()}' (ID"), f"the {name} to join")  # the first is the host
        for name in PLAYERS:
            wait_for(lambda: procs[name].poll() == 0, f"the {name} to finish")
        procs["server"].terminate()
        if code := procs["server"].wait(timeout=10):
            raise Stopped(f"server crashed on the way out (exit code {code})")
    except Stopped as problem:
        return str(problem)
    finally:
        for proc in procs.values():
            if proc.poll() is None:
                proc.kill()
                proc.wait()
    return ""


# --- Comparing the worlds ----------------------------------------------------------------


def same(a: Any, b: Any) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):  # positions
        return abs(a["x"] - b["x"]) <= NEAR_PX and abs(a["y"] - b["y"]) <= NEAR_PX
    return a == b


def differences(server: Worlds, player: Worlds) -> list[str]:
    """What the player's world showed for LASTS ticks that the server's did not
    have at that time, or the other way round."""
    found = {}
    for (level, round_number), moments in player.items():
        truth = server.get((level, round_number), {})
        wrong_since: dict[str, int] = {}
        for clock, moment in sorted(moments.items()):
            shown = moment["state"]
            times = range(moment["since"] - MARGIN, clock + MARGIN + 1)
            near = [truth[t]["state"] for t in times if t in truth]
            if not near:
                continue
            wrong_since = {
                name: wrong_since.get(name, clock)
                for name in shown.keys() | near[-1].keys()
                if not any(same(shown.get(name), world.get(name)) for world in near)
            }
            for name, start in wrong_since.items():
                if clock - start >= LASTS:
                    what = f"{name}: {shown.get(name)} instead of {near[-1].get(name)}"
                    found[level, name, start] = f"level {level}, {what} from tick {start} to {clock}"
    return list(found.values())


def _lines(path: Path) -> list[dict[str, Any]]:
    """A process's notes; the last line may be cut off when it was ended."""
    lines = []
    for line in path.read_text().splitlines() if path.exists() else []:
        try:
            lines.append(json.loads(line))
        except ValueError:
            break
    return lines


def _clock(path: Path) -> int:
    """How far the round is, from the end of the server's notes (they grow fast)."""
    if not path.exists():
        return 0
    with path.open("rb") as f:
        f.seek(max(0, path.stat().st_size - 20_000))
        clocks = re.findall(rb'"clock":(\d+)', f.read())
    return int(clocks[-1]) if clocks else 0


def _notes(path: Path) -> tuple[Worlds, dict[int, int]]:
    """(worlds, fingerprints of the snapshots by server tick)"""
    worlds: Worlds = defaultdict(dict)
    snapshots = {}
    for line in _lines(path):
        if line["type"] == "world":
            worlds[line["level"], line["round"]][line["clock"]] = line
        else:
            snapshots[line["tick"]] = line["crc"]
    return worlds, snapshots


# --- The verdict --------------------------------------------------------------------------


class Report:
    def __init__(self) -> None:
        self.failed = 0

    def check(self, ok: bool, what: str, detail: str = "", counts: bool = True) -> None:
        print(f"  {'ok  ' if ok else 'FAIL' if counts else 'slow'} {what}{f' ({detail})' if detail else ''}")
        self.failed += counts and not ok


def judge(logs: Path, args: argparse.Namespace, report: Report) -> None:
    server, sent = _notes(logs / "server.jsonl")
    for name in PLAYERS:
        worlds, received = _notes(logs / f"{name}.jsonl")
        broken = [tick for tick, crc in received.items() if tick in sent and crc != sent[tick]]
        detail = f"{len(received)} snapshots" + (f", {len(broken)} differ, first at tick {broken[0]}" if broken else "")
        report.check(bool(received) and not broken, f"{name}: snapshots arrive as they were sent", detail)
        wrong = differences(server, worlds)
        samples = sum(map(len, worlds.values()))
        report.check(samples > 0 and not wrong, f"{name}: sees the server's world", f"{samples} moments compared")
        for line in wrong[:20]:
            print(f"         {line}")
        if len(wrong) > 20:
            print(f"         ... and {len(wrong) - 20} more")

    if not args.seconds:  # the session is only worth something if it went as planned
        first = [
            note["state"] for (level, _), notes in server.items() if level == args.level for note in notes.values()
        ]
        fell = {
            name for state in first for name, value in state.items() if name.startswith("crumble") and value == "gone"
        }
        report.check(bool(fell), "a crumbling block fell", ", ".join(sorted(fell)))
        report.check(any(state["finished"] == [1, 2] for state in first), "host and friend reached the flag")
        report.check(len(server) == 2, "the next level began", ", ".join(f"level {level}" for level, _ in server))

    logs_net = {name: _lines(logs / f"{name}-net.jsonl") for name in ("server", *PLAYERS)}
    for name, lines in logs_net.items():
        dropped = sum(line["counts"].get("bad_messages", 0) for line in lines if line["type"] == "summary")
        report.check(not dropped, f"{name}: understood every message", f"{dropped} dropped" if dropped else "")

    def speed(ok: bool, what: str, detail: str) -> None:
        report.check(ok, what, detail, counts=not args.lenient)

    ticking = [line for line in logs_net["server"] if line["type"] == "sample"][WARMUP_S:]
    if ticking:
        rate, tick_ms = min(s["tick_rate"] for s in ticking), max(s["tick_ms_p95"] for s in ticking)
        speed(rate >= 58 and tick_ms < 12, "server: 60 ticks a second", f"at least {rate}, p95 up to {tick_ms:.1f} ms")
    for name in PLAYERS:
        samples = [line for line in logs_net[name] if line["type"] == "sample"][WARMUP_S:]
        if not samples:
            continue
        fps = sorted(s["fps"] for s in samples)[len(samples) // 2]
        speed(fps >= 55, f"{name}: 60 pictures a second", f"{fps:.0f}")
        rtt = max(s.get("rtt_ms_p95", 0.0) for s in samples)
        speed(rtt < 50, f"{name}: answers within 50 ms", f"p95 up to {rtt:.1f} ms")
        behind = max(s["ack_lag"] for s in samples)
        speed(behind <= 30, f"{name}: the server keeps up with the inputs", f"at most {behind} ticks behind")
        lost = sum(s["link_lost"] for s in samples)
        speed(lost == 0, f"{name}: no packet lost", f"{lost} lost")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--level", type=int, default=LEVEL)
    parser.add_argument("--mode", choices=("coop", "race"), default="coop")
    parser.add_argument("--seconds", type=int, default=0, help="play that long (default: to the next level)")
    parser.add_argument("--port", type=int, default=21777)
    parser.add_argument("--lenient", action="store_true", help="show the speed, but do not fail on it")
    parser.add_argument("--keep-logs", action="store_true")
    args = parser.parse_args()

    logs = Path(tempfile.mkdtemp(prefix="mp_e2e_"))
    print(f"Online test: level {args.level}, {args.mode}, logs in {logs}")
    report = Report()
    problem = play(logs, args)
    report.check(not problem, "server and players run without a crash", problem)
    if problem:
        for name in ("server", *PLAYERS):
            out = logs / f"{name}.out"
            text = out.read_text() if out.exists() else ""
            if "Traceback" in text or problem.startswith(name):
                print(f"--- the end of {out.name}\n{chr(10).join(text.splitlines()[-40:])}\n---")
    if "crashed" not in problem:
        judge(logs, args, report)
    print(f"Online test: {f'{report.failed} checks failed' if report.failed else 'passed'}")
    if not args.keep_logs and not report.failed:
        shutil.rmtree(logs, ignore_errors=True)
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
