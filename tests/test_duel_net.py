"""Shadow Duel as a multiplayer mode: the server's duel, the wire, and the players' view."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

import pygame
import pytest

from scripts.duel.arena import ARENAS
from scripts.duel.match import COUNTDOWN_FRAMES
from scripts.duel.net_game import PHASE_WAITING, DuelNetGame
from scripts.network.codec import decode_packet, encode_packet
from scripts.network.game_client import GameClient
from scripts.network.game_server import GameServer
from scripts.network.messages import Message


@pytest.fixture(autouse=True)
def init_pygame():
    pygame.init()
    yield


def _fight(game: DuelNetGame) -> None:
    """Run the countdown out: the next tick fights."""
    for _ in range(COUNTDOWN_FRAMES + 1):
        game.simulate_tick()
    assert game.phase == "playing"


def _steps(game: DuelNetGame, pid: int, dx: int = 0, actions: Optional[List[str]] = None) -> None:
    game._pending_steps[pid] = [((dx, 0), list(actions or []))]


class TestDuelNetGame:
    def test_two_players_take_the_fighters_and_start_the_match(self):
        game = DuelNetGame(arena=1)
        assert game.add_player(1, name="Host").fighter == 0
        assert game.phase == PHASE_WAITING
        game.simulate_tick()
        assert game.phase == PHASE_WAITING  # alone: nothing runs

        assert game.add_player(2, name="Guest").fighter == 1
        assert game.phase == "countdown"
        assert game.add_player(3).fighter == -1  # a third only watches

    def test_a_fighter_leaving_waits_again_and_a_watcher_steps_in(self):
        game = DuelNetGame()
        for pid in (1, 2, 3):
            game.add_player(pid)
        _fight(game)
        game.remove_player(1)
        assert game.phase == PHASE_WAITING
        assert {s.id: s.fighter for s in game.players} == {2: 1, 3: 0}
        assert game.match.scores == [0, 0]

    def test_inputs_steer_the_fighters(self):
        game = DuelNetGame()
        game.add_player(1)
        game.add_player(2)
        _fight(game)
        f0, f1 = game.match.sim.fighters
        x0, x1 = f0.x, f1.x
        for _ in range(20):
            _steps(game, 1, dx=1)
            _steps(game, 2, dx=-1)
            game.simulate_tick()
        assert f0.x > x0 and f1.x < x1

        _steps(game, 1, actions=["slash"])
        game.simulate_tick()
        assert f0.slash_cooldown > 0
        assert any(name == "slash" for _t, name, _d in game._events)

    def test_a_held_key_stays_held_between_inputs(self):
        game = DuelNetGame()
        game.add_player(1)
        game.add_player(2)
        _fight(game)
        f0 = game.match.sim.fighters[0]
        x0 = f0.x
        _steps(game, 1, dx=1)
        for _ in range(10):  # no new input arrives: the fighter keeps walking
            game.simulate_tick()
        assert f0.x > x0 + 5

    def test_a_burst_of_late_inputs_loses_no_press(self):
        game = DuelNetGame()
        game.add_player(1)
        game.add_player(2)
        _fight(game)
        game._pending_steps[1] = [((0, 0), [])] * 6 + [((0, 0), ["slash"])]
        game.simulate_tick()
        assert len(game.players[0].queue) <= 3
        for _ in range(3):
            game.simulate_tick()
        assert game.match.sim.fighters[0].slash_cooldown > 0

    def test_host_commands_rematch_and_arena(self):
        game = DuelNetGame()
        game.add_player(1)
        assert game.select_level(2) and game.level == 2  # while waiting
        assert game.phase == PHASE_WAITING
        assert not game.select_level(len(ARENAS))
        game.add_player(2)
        assert not game.select_level(0)  # not during a match
        assert not game.start_round()  # a rematch only after a match

        game.match.scores = [2, 0]
        game.match.phase = game.phase = "match_end"
        assert game.select_level(0) and game.phase == "countdown" and game.match.scores == [0, 0]
        game.match.phase = game.phase = "match_end"
        assert game.start_round() and game.phase == "countdown"
        assert game.next_level_id() == 1 and game.prev_level_id() == len(ARENAS) - 1

    def test_the_state_survives_the_wire(self):
        game = DuelNetGame()
        game.add_player(1, name="Host", skin=3)
        game.add_player(2, name="Guest")
        _fight(game)
        _steps(game, 1, actions=["star"])
        for _ in range(3):
            game.simulate_tick()
        state = game.net_state()
        assert state["p"], "the shuriken is in the state"
        packet = encode_packet(1, 0, 0, 0.0, Message("duel_state", state))
        decoded = decode_packet(packet)
        assert decoded is not None
        msg = decoded[4]
        assert msg.type == "duel_state"
        assert msg.payload["seats"] == [[1, "Host", 3, 0], [2, "Guest", 0, 1]]
        assert msg.payload["f"][0] == pytest.approx(state["f"][0])
        assert msg.payload["ev"] and msg.payload["phase"] == "playing"


class _FakeClient:
    """What DuelNetGameState uses of a GameClient, fed from a DuelNetGame."""

    def __init__(self, game: DuelNetGame, player_id: int, host: bool) -> None:
        self.game = game
        self.player_id = player_id
        self.is_host = host
        self.is_connected = True
        self.level = game.level
        self.duel_states: List[Dict[str, Any]] = []
        self.inputs: List[Any] = []
        self.commands: List[Any] = []

    def on_disconnected(self, cb: Any) -> None:
        self.disconnected = cb

    def update(self) -> None:
        pass

    def send_input_state(self, move: Any, actions: List[str]) -> None:
        self.inputs.append((move, list(actions)))

    def send_host_command(self, cmd: str, **params: Any) -> int:
        self.commands.append((cmd, params))
        return 1

    def disconnect(self) -> None:
        self.is_connected = False

    def close(self) -> None:
        pass

    def pump(self) -> None:
        self.game.simulate_tick()
        self.duel_states.append(self.game.net_state())


class TestDuelNetGameState:
    def _state(self, host: bool = False):
        from scripts.duel.net_state import DuelNetGameState

        game = DuelNetGame()
        game.add_player(1, name="Host", skin=1)
        game.add_player(2, name="Guest", skin=4)
        client = _FakeClient(game, 2 if not host else 1, host)
        return game, client, DuelNetGameState(client)

    def test_draws_the_servers_duel_as_the_guest(self):
        game, client, st = self._state()
        surf = pygame.Surface((960, 540))
        for _ in range(COUNTDOWN_FRAMES + 30):
            client.pump()
            st.update(1 / 60)
        assert st.me == 1
        assert (st.p0_label, st.p1_label) == ("HOST", "YOU")
        assert (st.p0_skin, st.p1_skin) == (1, 4)
        assert st.match.phase == "playing"
        assert st.sim.fighters[0].x == game.match.sim.fighters[0].x
        st.render(surf)

    def test_sends_the_campaign_keys(self):
        _game, client, st = self._state()
        down = pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_d, "mod": 0, "unicode": "d"})
        shift = pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_LSHIFT, "mod": 0, "unicode": ""})
        rmb = pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"button": 3, "pos": (0, 0)})
        st.handle([down, shift, rmb])
        client.pump()
        st.update(1 / 60)
        move, actions = client.inputs[-1]
        assert move == (False, True)
        assert actions == ["block", "dash"]
        st.update(1 / 60)
        assert client.inputs[-1] == ((False, True), [])  # presses go once, held keys stay

    def test_plays_each_event_once(self):
        game, client, st = self._state()
        played: List[str] = []
        st._consume_fx = lambda evs: played.extend(name for name, _d in evs)  # type: ignore[method-assign]
        _fight(game)
        client.duel_states.append(game.net_state())
        st.update(1 / 60)
        _steps(game, 1, actions=["slash"])
        for _ in range(6):  # every state repeats the slash
            client.pump()
            st.update(1 / 60)
        assert played.count("slash") == 1

    def test_only_the_host_picks_the_arena_and_starts_the_rematch(self):
        _game, client, st = self._state(host=True)
        st.match.phase = "match_end"
        enter = pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_RETURN, "mod": 0, "unicode": "\r"})
        right = pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_RIGHT, "mod": 0, "unicode": ""})
        st.handle([enter, right])
        assert client.commands == [("start_round", {}), ("select_level", {"level": 1})]

        _game, guest, st = self._state(host=False)
        st.match.phase = "match_end"
        st.handle([enter, right])
        assert guest.commands == []

    def test_follows_the_arena_the_host_picks(self):
        game, client, st = self._state()
        game.match.phase = game.phase = "match_end"
        game.select_level(2)
        client.pump()
        st.update(1 / 60)
        assert st.arena_id == 2 and st.arena.name == ARENAS[2].name

    def test_waiting_screen_renders(self):
        from scripts.duel.net_state import DuelNetGameState

        game = DuelNetGame()
        game.add_player(1, name="Host")
        client = _FakeClient(game, 1, True)
        st = DuelNetGameState(client, host_ip="192.168.0.2", host_code="K7HM-2XRA")
        client.pump()
        st.update(1 / 60)
        assert st.match.phase == PHASE_WAITING and st.me == 0
        assert st.p1_label == "WAITING..."
        st.render(pygame.Surface((960, 540)))

    def test_next_state_prunes_consumed_states(self):
        game, client, st = self._state()
        for _ in range(10):
            client.pump()
        assert len(client.duel_states) == 10
        st.update(1 / 60)
        assert len(client.duel_states) <= 3


def _pump(server: GameServer, game: DuelNetGame, clients: List[GameClient], ticks: int) -> None:
    for _ in range(ticks):
        server.process_inputs()
        game.simulate_tick()
        server.post_tick()
        for c in clients:
            c.update()
        time.sleep(0.003)


class TestDuelOverUdp:
    def test_two_clients_duel_over_loopback(self):
        game = DuelNetGame()
        server = GameServer(port=20041, max_clients=2, game=game)
        server.on_player_join(lambda pid, name: game.add_player(pid, name=name))
        server.on_player_leave(lambda pid, reason: game.remove_player(pid))
        a = GameClient(server_host="127.0.0.1", server_port=20041, player_name="A")
        b = GameClient(server_host="127.0.0.1", server_port=20041, player_name="B")
        try:
            a.connect()
            _pump(server, game, [a], 20)
            b.connect()
            _pump(server, game, [a, b], 20)
            assert a.is_connected and b.is_connected
            assert a.mode == "duel" and b.mode == "duel"
            assert game.phase == "countdown"
            assert b.duel_states and b.duel_states[-1]["seats"][1][0] == b.player_id

            _pump(server, game, [a, b], COUNTDOWN_FRAMES)
            x0 = game.match.sim.fighters[0].x
            for _ in range(30):
                a.send_input_state((False, True), [])
                b.send_input_state((False, False), [])
                _pump(server, game, [a, b], 1)
            assert game.match.sim.fighters[0].x > x0 + 10
            assert a.duel_states[-1]["f"][0][1] > x0
        finally:
            server.shutdown()
            a.close()
            b.close()
