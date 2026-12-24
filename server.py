"""Dedicated Multiplayer Server (MP-06).

Entry point for the authoritative game server. Runs a HeadlessGame (the
campaign's levels, Race and Co-op) or a DuelNetGame (Shadow Duel, --mode
duel) with GameServer networking at a fixed 60 Hz tick rate.

Every run writes a session log (JSONL) to data/netlogs/: a session line,
one sample per second (tick timing, snapshot sizes, per-client netcode
health including each client's own summary) and events (hitches, stalls,
joins/leaves). See docs/multiplayer.md.

Usage:
    python server.py --port 7777 --level 0 --max-clients 4
    python server.py --metrics-file /tmp/server_metrics.jsonl  # log to this file instead
    python server.py --no-netlog                               # no session log
    python server.py --online --name Tom                       # friends join by code
"""

from __future__ import annotations

import argparse
import io
import os
import signal
import sys
import time

import pygame

from scripts import crash_report
from scripts.frame_pacer import FramePacer
from scripts.network.game_server import GameServer
from scripts.duel.net_game import MODE_DUEL, DuelNetGame
from scripts.network.headless_game import MODE_COOP, MODE_RACE, HeadlessGame
from scripts.network.netstats import SessionLog
from scripts.network.online import HostOnline, Identity
from scripts.network.process_priority import leave_background

TICK_RATE = 60
TICK_INTERVAL = 1.0 / TICK_RATE
# A tick starting this late after the previous one is a hitch players feel
HITCH_INTERVAL = 2 * TICK_INTERVAL
# Ticks missed by a stall up to this long are caught up right away, so the
# world keeps real time; a longer stall (the machine slept) is skipped
CATCH_UP_LIMIT = 1.0


def main() -> None:
    with crash_report.watch("server"):
        _serve()


def _serve() -> None:
    parser = argparse.ArgumentParser(description="Ninja Game Multiplayer Server")
    parser.add_argument("--port", type=int, default=7777, help="Server port")
    parser.add_argument("--level", type=int, default=0, help="Level to load (in a duel: the arena)")
    parser.add_argument(
        "--mode", choices=(MODE_RACE, MODE_COOP, MODE_DUEL), default=MODE_RACE, help="Game mode (race, coop or duel)"
    )
    parser.add_argument("--countdown", type=float, default=3.0, help="Round start countdown in seconds (0 = instant)")
    parser.add_argument("--max-clients", type=int, default=4, help="Max players")
    parser.add_argument("--metrics-file", default=None, help="Write the session log (JSONL) to this file")
    parser.add_argument("--no-netlog", action="store_true", help="Do not write a session log")
    parser.add_argument("--parent-pid", type=int, default=0, help="Shut down when this process (the host's game) exits")
    parser.add_argument("--online", action="store_true", help="Register at the rendezvous: friends join by code")
    parser.add_argument("--name", default="Host", help="Host name friends see (with --online)")
    parser.add_argument("--host-token", default="", help="Secret token identifying the hosting player")
    parser.add_argument(
        "--start-weapon",
        default="Default",
        help="Tools and tests: every player starts each round holding this weapon (default: none, as in the campaign)",
    )
    parser.add_argument(
        "--auto-start",
        action="store_true",
        help="Skip host-led lobby/results pauses (for automated E2E harnesses)",
    )
    args = parser.parse_args()
    # Player names are printed: a console that cannot show one must not end the server
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")

    # Initialize pygame minimally (needed for Rect in physics). Without a
    # window system the server never becomes a (windowless, hence napping)
    # Cocoa app when the macOS game spawns it.
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()

    countdown_ticks = max(0, int(round(args.countdown * TICK_RATE)))
    game: HeadlessGame | DuelNetGame
    if args.mode == MODE_DUEL:
        # Two players, one arena (a third could only watch)
        game = DuelNetGame(arena=args.level)
        args.max_clients = min(args.max_clients, 2)
    else:
        game = HeadlessGame(
            level=args.level,
            mode=args.mode,
            countdown_ticks=countdown_ticks,
            host_controlled=not args.auto_start,
            start_weapon=args.start_weapon,
        )

    # SDL swallows SIGTERM (it queues an SDL_QUIT event the headless loop
    # never polls), so a host calling Popen.terminate() would leave a zombie
    # server. Install our own handler for a clean shutdown instead.
    signal.signal(signal.SIGTERM, lambda signum, frame: setattr(game, "running", False))
    server = GameServer(port=args.port, max_clients=args.max_clients, game=game, host_token=args.host_token)

    # Wire callbacks
    server.on_player_join(lambda pid, name: _on_join(game, server, pid, name))
    server.on_player_leave(lambda pid, reason: _on_leave(game, pid, reason))

    print(
        f"Server started on port {args.port}, level {args.level}, mode {args.mode}, " f"max {args.max_clients} players",
        flush=True,
    )
    online = None
    if args.online:
        online = HostOnline(server, Identity.load(), args.name, args.level)
        server.on_punch = online.on_punch
        print(f"Online: friends join with code {online.identity.code} ({online.url})", flush=True)

    log = _open_log(args)
    started = time.time()
    if log:
        log.write(
            {
                "type": "session",
                "role": "server",
                "t": round(started, 3),
                "pid": os.getpid(),
                "port": args.port,
                "level": args.level,
                "mode": args.mode,
                "max_clients": args.max_clients,
                "tick_rate": TICK_RATE,
                "snapshot_interval": GameServer.SNAPSHOT_INTERVAL,
                "snapshot_history": GameServer.SNAPSHOT_HISTORY,
            }
        )
        print(f"Session log: {log.path}", flush=True)

    # Precision 60 Hz fixed-timestep pacer (eliminates 1-3 ms OS time.sleep
    # overshoot) that catches up missed ticks instead of dropping them
    pacer = FramePacer(TICK_RATE, max_lag=CATCH_UP_LIMIT)
    ticks_this_second = 0
    last_report = time.perf_counter()
    last_start = 0.0
    _leave_background(server, game)

    try:
        while game.running:
            start = time.perf_counter()

            server.process_inputs()
            game.simulate_tick()
            server.post_tick()
            if online is not None:
                online.level = game.level
                online.update()
                server.online_status = online.status
                for event in online.events:
                    print(f"Online: {event}", flush=True)
                    server.netstats.event(event.pop("event"), tick=game.tick, **event)
                online.events.clear()

            duration = time.perf_counter() - start
            server.netstats.add("tick_ms", duration * 1000.0)
            if last_start:
                interval = start - last_start
                server.netstats.add("tick_interval_ms", interval * 1000.0)
                if interval > HITCH_INTERVAL or duration > TICK_INTERVAL:
                    server.netstats.count("hitches")
                    server.netstats.event(
                        "server_hitch",
                        tick=game.tick,
                        interval_ms=round(interval * 1000.0, 1),
                        tick_ms=round(duration * 1000.0, 1),
                    )
            last_start = start
            ticks_this_second += 1

            now = time.perf_counter()
            if now - last_report >= 1.0:
                _leave_background(server, game)
                _report(server, game, ticks_this_second, log)
                crash_report.at(f"level {game.level}, mode {args.mode}, {len(game.players)} players")
                ticks_this_second = 0
                last_report = now
                if args.parent_pid and os.getppid() != args.parent_pid:
                    # The game that hosts us is gone (crash, force quit):
                    # an orphaned server would keep holding the port
                    print("Host game exited, shutting down", flush=True)
                    break

            pacer.tick()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        if online is not None:
            online.stop()
        server.shutdown()
        if log:
            log.write_all(server.netstats.drain_events())
            log.write(
                {
                    "type": "summary",
                    "t": round(time.time(), 3),
                    "duration_s": round(time.time() - started, 1),
                    "ticks": game.tick,
                    "counts": server.netstats.totals,
                }
            )
            log.close()
        pygame.quit()


def _leave_background(server: GameServer, game: HeadlessGame | DuelNetGame) -> None:
    """Lift macOS background throttling (~30 instead of 60 ticks/s) and log that it happened."""
    if leave_background():
        server.netstats.count("background_lifts")
        server.netstats.event("server_background_lifted", tick=game.tick)


def _open_log(args) -> SessionLog | None:
    if args.metrics_file:
        return SessionLog(args.metrics_file)
    if args.no_netlog:
        return None
    return SessionLog.create("server")


def _report(server: GameServer, game: HeadlessGame | DuelNetGame, tick_rate: int, log: SessionLog | None) -> None:
    """Emit one per-second sample: tick timing, snapshot sizes, per-client health."""
    stats = server.netstats.take_sample()
    peers = server.client_reports()
    sample = {
        "type": "sample",
        "t": round(time.time(), 3),
        "tick": game.tick,
        "tick_rate": tick_rate,
        **stats,
        "clients": server.get_client_count(),
        "players": len(game.players),
        "enemies": len(game.enemies),
        "projectiles": len(game.projectiles),
        "snapshot_bytes_last": server.stats.get("last_snapshot_bytes", 0),
        "snapshots_sent": server.stats.get("snapshots_sent", 0),
        "peers": peers,
    }
    if log:
        log.write(sample)
        log.write_all(server.netstats.drain_events())
    else:
        server.netstats.drain_events()
    p95 = stats.get("tick_ms_p95", 0.0)
    if tick_rate < 55 or p95 > 12.0:
        print(f"[perf] tick_rate={tick_rate} p95={p95:.1f}ms max={stats.get('tick_ms_max', 0.0):.1f}ms", flush=True)


def _on_join(game: HeadlessGame | DuelNetGame, server: GameServer, player_id: int, name: str) -> None:
    client = server.clients.get_client_by_id(player_id)
    armory = client.armory if client is not None else None
    skin = client.skin if client is not None else 0
    player = game.add_player(player_id, armory=armory, name=name, skin=skin)
    if isinstance(game, DuelNetGame):
        print(f"Player '{name}' (ID {player_id}) joined the duel as fighter {player.fighter}", flush=True)
        return
    print(f"Player '{name}' (ID {player_id}) joined at {player.pos} with {player.armory!r} (skin {skin})", flush=True)


def _on_leave(game: HeadlessGame | DuelNetGame, player_id: int, reason: str) -> None:
    game.remove_player(player_id)
    print(f"Player ID {player_id} left ({reason})", flush=True)


if __name__ == "__main__":
    main()
