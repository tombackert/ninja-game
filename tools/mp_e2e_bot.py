"""One process of the online test (tools/mp_e2e.py): the server or a player.

Both are the real program and take notes. `server` runs server.py; `player`
runs app.py in a scratch user folder, drawn in software without a window, and
plays in place of a person: the host starts the round once everybody is there,
each player runs the level's planned route (tools/worlds/plans) to the flag,
and the host goes on to the next level.

The notes say which world the process's game holds (`world`, by round and
hazard clock) and which snapshots it sent or received (`snapshot`).
tools/mp_e2e.py compares them. To cover more state, add it to `_world`: the
players must then agree with the server on it.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
from typing import Any, Iterable
import zlib

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "packaging")]
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

SAMPLE_EVERY = 6  # frames between two worlds a player writes down (the server: every tick)
LIVES = 50  # many, so that no player starts over in the middle of the route
START_CLOCK = 30  # the first player sets off then
SHOOT_EVERY = 90
RESULTS_FRAMES = 60  # the host looks at the results that long
NEXT_LEVEL_TICKS = 240  # played on the next level before a player leaves
HOST_STAYS = 60  # ticks the host plays on alone


class Route:
    """The planned way through a level (tools/worlds/plans)."""

    def __init__(self, level: int) -> None:
        from scripts import map_format
        from tools.worlds import physics

        plan = json.loads((ROOT / "tools" / "worlds" / "plans" / f"{level}.json").read_text())
        (wait, *_), *moves = plan["inputs"]  # it starts by standing still
        self.frames = [(move, jump and i == 0, dash and i == 0) for n, move, jump, dash in moves for i in range(n)]
        # A player who stands sinks and is lifted again, by less than a pixel in four
        # frames. The route only fits a player who sets off at the same height
        level_map = map_format.load(str(ROOT / "data" / "maps" / f"{level}.json"))["map_data"]
        terrain, stand = physics.terrain_from_map(level_map), physics.spawn_state(*plan["spawn"])
        for _ in range(wait):
            stand, _, _ = physics.apply_frame(stand, 0, False, False, terrain)
        self.start_y = stand[physics.Y]


def keep_to_the_route() -> None:
    """A hit still costs a life, but it throws nobody back, and nobody bounces off an
    enemy: a level's enemies must not decide whether the route leads to the flag.
    The server and the players do the same, or they would not agree."""
    from scripts.entities import Player

    take_hit = Player.take_hit
    Player.take_hit = lambda self, cause, source_x=None: take_hit(self, cause)  # type: ignore[method-assign]
    Player.stomp = lambda self, prev_bottom: False  # type: ignore[method-assign]


# --- The notes -----------------------------------------------------------------------


class Tiles:
    """The tiles of the loaded level, and which of them are no longer as they were."""

    def __init__(self, tilemap: Any) -> None:
        self.grid = tilemap.tilemap
        self._keys = set(self.grid)
        self._loaded = [(tile, tile["variant"]) for tile in (*self.grid.values(), *tilemap.offgrid_tiles)]

    def changed(self) -> dict[str, Any]:
        """Crumbling blocks, opened Item Blocks, hoisted banners."""
        found = {_name(tile): tile["variant"] for tile, variant in self._loaded if tile["variant"] != variant}
        if len(self.grid) != len(self._keys):
            there = {id(tile) for tile in self.grid.values()}
            found.update({_name(tile): "gone" for tile, _ in self._loaded[: len(self._keys)] if id(tile) not in there})
        return found


def _name(tile: dict) -> str:
    return f"{tile['type']} at {tile['pos'][0]:.0f};{tile['pos'][1]:.0f}"


def _pos(pos: Any) -> dict[str, float]:
    return {"x": round(pos[0], 1), "y": round(pos[1], 1)}


def _world(game: Any, mode: str, tiles: Tiles, pickups: dict[int, Any], finished: Iterable[int]) -> dict[str, Any]:
    """The state of the world by name; what is gone or untouched has no entry."""
    from scripts.item_blocks import ITEM_BLOCK, VARIANT_SPENT

    world = tiles.changed()
    # The server keeps the opened Item Blocks in a list, a player's game shows them spent
    opened = getattr(game.item_blocks, "opened", ())
    world.update({f"{ITEM_BLOCK} at {x};{y}": VARIANT_SPENT for x, y in opened})
    if mode == "race":  # there everybody hoists their own banners
        world = {name: value for name, value in world.items() if not name.startswith("checkpoint")}
    world.update({f"pickup {cid}": _pos(pos) for cid, pos in pickups.items()})
    world.update({f"enemy {e.id}": _pos(e.pos) for e in game.enemies})
    for shot in game.projectiles:
        if not shot.get("predicted"):
            world[f"shot {shot['id']}"] = _pos(shot["pos"])
            world[f"shot {shot['id']} by"] = shot["owner"]
    for p in game.players:
        world[f"player {p.id}"] = _pos(p.pos)
        for what, value in (
            ("lives", p.lives),
            ("coins", p.mp_coins),
            ("weapon", p.run_weapon),
            ("gear", p.run_gear),
            ("in a bubble", bool(p.bubble)),
        ):
            world[f"player {p.id} {what}"] = value
    world["finished"] = sorted(finished)
    return world


def _fingerprint(snapshot: Any) -> int:
    """Of everything in a snapshot; 3 and 3.0 count as the same."""
    from scripts.snapshot import SnapshotService

    def plain(value: Any) -> Any:
        if isinstance(value, dict):
            return sorted((str(key), plain(v)) for key, v in value.items())
        if isinstance(value, (list, tuple)):
            return [plain(v) for v in value]
        return value + 0.0 if type(value) in (int, float) else value  # (-0.0 becomes 0.0)

    return zlib.crc32(repr(plain(SnapshotService.serialize(snapshot))).encode())


class Notes:
    def __init__(self, path: str) -> None:
        self._file = open(path, "w", buffering=1)  # line by line: a crash loses nothing
        self._tiles: Tiles | None = None
        self._last_tick = -1

    def _write(self, **line: Any) -> None:
        self._file.write(json.dumps(line, separators=(",", ":")) + "\n")

    def snapshot(self, snapshot: Any) -> None:
        if snapshot is not None and snapshot.tick != self._last_tick:
            self._last_tick = snapshot.tick
            self._write(type="snapshot", tick=snapshot.tick, crc=_fingerprint(snapshot))

    def level_loaded(self, tilemap: Any) -> None:
        self._tiles = Tiles(tilemap)

    def world(
        self,
        game: Any,
        mode: str,
        phase: str,
        round_number: int,
        pickups: dict[int, Any],
        finished: Iterable[int],
        delay: float = 0.0,
    ) -> None:
        """`delay`: ticks from the own player back to the teammates in the same picture."""
        if self._tiles is None or self._tiles.grid is not game.tilemap.tilemap:
            self.level_loaded(game.tilemap)
        if phase in ("playing", "finished"):
            clock = game.hazards.clock
            state = _world(game, mode, self._tiles, pickups, finished)
            self._write(
                type="world", level=game.level, round=round_number, clock=clock, since=int(clock - delay), state=state
            )


# --- The server ----------------------------------------------------------------------


def server_main(log: str, server_args: list[str]) -> None:
    import server
    from scripts.network.game_server import GameServer
    from scripts.network.headless_game import HeadlessGame

    HeadlessGame.MP_START_LIVES = LIVES
    keep_to_the_route()
    notes = Notes(log)
    post_tick = GameServer.post_tick

    def noted_post_tick(self: GameServer) -> None:
        post_tick(self)
        game = self.game
        notes.snapshot(self._sent_snapshots.get(game.tick))
        pickups = {cid: item["rect"].topleft for cid, item in game.collectables.items()}
        notes.world(game, game.mode, game.phase, game.round_number, pickups, game.finished_players)

    GameServer.post_tick = noted_post_tick  # type: ignore[method-assign]
    os.chdir(ROOT)
    sys.argv = ["server.py", *server_args]
    server.main()


# --- A player ------------------------------------------------------------------------


class Player:
    """Plays in place of a person."""

    def __init__(self, args: argparse.Namespace) -> None:
        self.players = args.players
        self.start_clock = START_CLOCK + args.behind
        self.leave_at = args.leave_at
        self.notes = Notes(args.log)
        self.state: Any = None  # the game's MultiplayerGameState
        self.level = -1
        self.route: Route | None = None
        self.step = 0
        self.results = 0
        self.leaving = False

    def inputs(self, _pattern: str, _frame: int) -> tuple[tuple[bool, bool], list[str]]:
        """In place of the game's autopilot: the next frame of the route. Each is
        played exactly once, so the server's physics take the same steps."""
        state, route = self.state, self.route
        if route is None or state._phase != "playing" or state._game.hazards.clock < self.start_clock:
            return (False, False), []
        player = state._game.player
        if self.step == 0 and abs(player.pos[1] - route.start_y) > 0.01:
            return (False, False), []
        self.step += 1
        if self.step <= len(route.frames):
            move, jump, dash = route.frames[self.step - 1]
        else:  # a hit near the end threw it off the route: walk to the flag
            to_flag = state._flag_x - player.rect().centerx
            move, jump, dash = (to_flag > 4) - (to_flag < -4), self.step % 45 == 0, False
        actions = ["jump"] * bool(jump) + ["dash"] * bool(dash) + ["shoot"] * (self.step % SHOOT_EVERY == 0)
        return (move < 0, move > 0), actions

    def after_update(self, state: Any) -> None:
        self.state = state
        if state._client is None or not state._level_loaded:
            return
        game = state._game
        if game.level != self.level:
            self.level, self.route, self.step, self.results = game.level, Route(game.level), 0, 0
        snapshot = state._client.get_latest_snapshot()
        self.notes.snapshot(snapshot)
        if snapshot is not None and state._frame % SAMPLE_EVERY == 0:
            shown = {*map(id, game.cm.coin_list), *map(id, game.cm.ammo_pickups)}
            pickups = {cid: pickup.pos for cid, _, pickup in state._collectable_registry if id(pickup) in shown}
            predicted = game.hazards.clock - snapshot.hazard_clock  # by the server's last word
            delay = predicted + max(0.0, snapshot.tick - state._interp_tick)
            self.notes.world(
                game, state._mode, state._phase, state._round_number, pickups, state._finished_players, delay
            )
        self._between_rounds(state)

    def _between_rounds(self, state: Any) -> None:
        """The host's clicks in the lobby and on the results, and closing the window at the end."""
        import pygame

        if state._phase == "lobby" and state.is_host and len(state._game.players) >= self.players:
            state._on_button_click("start_round", {})
        elif state._phase == "finished" and state.is_host:
            self.results += 1
            if self.results > RESULTS_FRAMES:
                state._on_button_click("next_level", {})
        elif state._phase == "playing" and not self.leaving:
            leave_at = self.leave_at or (NEXT_LEVEL_TICKS if state._round_number > 1 else None)
            if leave_at is not None and state._game.hazards.clock >= leave_at + HOST_STAYS * state.is_host:
                self.leaving = True
                pygame.event.post(pygame.event.Event(pygame.QUIT))


def player_main(args: argparse.Namespace) -> None:
    os.environ["NINJA_GAME_USER_DIR"] = args.user_dir
    os.environ["NINJA_MP_AUTOPILOT"] = "route"
    os.environ["NINJA_MP_METRICS"] = args.metrics_file
    os.environ["NINJA_DEATH_LOG"] = "0"
    import desktop_main

    import app
    from scripts import multiplayer_state

    keep_to_the_route()
    player = Player(args)
    game_state = multiplayer_state.MultiplayerGameState
    setup_level, update = game_state._setup_level, game_state.update

    def noted_setup_level(self: Any, level: int | None = None) -> None:
        setup_level(self, level)
        player.notes.level_loaded(self._game.tilemap)  # before a snapshot changes it

    def noted_update(self: Any, dt: float) -> None:
        update(self, dt)
        player.after_update(self)

    game_state._setup_level = noted_setup_level  # type: ignore[method-assign]
    game_state.update = noted_update  # type: ignore[method-assign]
    multiplayer_state._autopilot_input = player.inputs
    os.chdir(desktop_main._prepare_user_dir())
    sys.argv = ["app.py", "--multiplayer", "--port", str(args.port), "--name", args.name]
    app.main()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    roles = parser.add_subparsers(dest="role", required=True)
    server = roles.add_parser("server")
    server.add_argument("--log", required=True)
    server.add_argument("server_args", nargs="*", help="what server.py gets (after --)")
    player = roles.add_parser("player")
    player.add_argument("--log", required=True)
    player.add_argument("--metrics-file", required=True)
    player.add_argument("--user-dir", required=True)
    player.add_argument("--name", required=True)
    player.add_argument("--port", type=int, required=True)
    player.add_argument("--players", type=int, default=2, help="the host starts once that many are there")
    player.add_argument("--behind", type=int, default=0, help="set off that many ticks after the first player")
    player.add_argument("--leave-at", type=int, default=0, help="tick of the round (default: early in the next level)")
    args = parser.parse_args()
    if args.role == "server":
        server_main(args.log, args.server_args)
    else:
        player_main(args)


if __name__ == "__main__":
    main()
