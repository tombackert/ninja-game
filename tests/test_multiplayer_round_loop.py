"""Unit and state tests for the multiplayer round loop and Level 5+ spawn fix."""

from __future__ import annotations

import os
import time
from typing import Any, List, Tuple

import pygame
import pytest

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

from scripts.entities import Enemy  # noqa: E402
from scripts.multiplayer_state import MultiplayerGameState  # noqa: E402
from scripts.network.delta import apply_delta, compute_delta  # noqa: E402
from scripts.network.headless_game import MODE_COOP, MODE_RACE, HeadlessGame  # noqa: E402
from scripts.network.messages import Message  # noqa: E402
from scripts.network.netstats import NetStats  # noqa: E402
from scripts.network.udp_transport import Packet, PacketHeader  # noqa: E402
from scripts.snapshot import SimulationSnapshot, SnapshotService  # noqa: E402


@pytest.fixture(autouse=True)
def init_pygame():
    pygame.init()
    if pygame.display.get_surface() is None:
        pygame.display.set_mode((1280, 720))
    yield


# --- Level 5+ spawn fix (compressed UDP packets & spawners) -----------------


@pytest.mark.parametrize("level", [0, 5, 6, 7, 8, 9, 10, 15, 21, 30, 40])
def test_level_5_plus_spawns_and_snapshot_fits_udp_limit(level):
    hg = HeadlessGame(level=level)
    assert hg._spawn_points, f"Level {level} must have at least one player spawn point"
    for pid in (1, 2, 3, 4):
        hg.add_player(pid, name=f"Ninja{pid}")

    snap = SnapshotService.capture(hg, include_rng=False)
    pkt = Packet(
        header=PacketHeader(sequence=1),
        message=Message(
            type="snapshot",
            payload={"tick": snap.tick, "is_delta": False, "acks": {}, "data": SnapshotService.serialize(snap)},
        ),
    )
    wire = pkt.to_bytes()
    # macOS default net.inet.udp.maxdgram is 9216 bytes; compressed snapshots must stay far below
    assert len(wire) < 4096, f"Level {level} packet too large ({len(wire)} bytes)"

    restored_pkt = Packet.from_bytes(wire)
    assert restored_pkt is not None
    restored_snap = SnapshotService.deserialize(restored_pkt.message.payload["data"])
    assert restored_snap.level == level
    assert len(restored_snap.players) == 4
    assert [p.name for p in restored_snap.players] == ["Ninja1", "Ninja2", "Ninja3", "Ninja4"]


def test_packet_compression_handles_corrupt_bytes():
    assert Packet.from_bytes(b"Znot-valid-zlib") is None


# --- Round start countdown --------------------------------------------------


def test_countdown_holds_players_until_zero_then_starts():
    hg = HeadlessGame(level=0, mode=MODE_RACE, countdown_ticks=5)
    assert hg.phase == "countdown"
    assert hg.round_timer == 5

    # Without players, countdown waits at full duration
    hg.simulate_tick()
    assert hg.phase == "countdown" and hg.round_timer == 5

    p = hg.add_player(1, name="Alice")
    spawn_pos = list(p.pos)

    # During countdown, movement inputs are ignored and player stays at spawn
    for expected in (4, 3, 2, 1):
        hg._pending_inputs[1] = (1, 0)
        hg.simulate_tick()
        assert hg.phase == "countdown"
        assert hg.round_timer == expected
        assert p.pos == spawn_pos

    # Final countdown tick transitions to playing
    hg.simulate_tick()
    assert hg.phase == "playing"
    assert hg.round_timer == 0
    assert hg.round_elapsed == 0

    # Now movement inputs move the player and round_elapsed advances
    for _ in range(10):
        hg._pending_inputs[1] = (1, 0)
        hg.simulate_tick()
    assert hg.round_elapsed == 10
    assert p.pos[0] > spawn_pos[0]


# --- Race vs Co-op modes & Friendly Fire ------------------------------------


def test_race_mode_allows_friendly_fire_for_projectiles_and_sword():
    hg = HeadlessGame(level=0, mode=MODE_RACE)
    assert hg.friendly_fire is True
    hg.enemies = []
    hg.collectables = {}
    a = hg.add_player(1, weapon="Sword", name="A")
    b = hg.add_player(2, weapon="Gun", name="B")
    a.shoot_cooldown = 0
    b.shoot_cooldown = 0
    b.pos = [a.pos[0] + 10, a.pos[1]]
    a.flip = False
    b.invulnerable = 0

    lives_before = b.lives
    assert hg.player_shoot(a)
    assert b.lives == lives_before - 1

    # Also test projectile PvP hit
    a.pos = [b.pos[0] + 16, b.pos[1]]
    a.invulnerable = 0
    b.flip = False
    b.shoot_cooldown = 0
    a_lives_before = a.lives
    assert hg.player_shoot(b)
    for _ in range(10):
        hg.projectiles.update(hg.tilemap, hg.players, hg.enemies)
    assert a.lives == a_lives_before - 1


def test_coop_mode_disables_friendly_fire_while_still_hitting_enemies():
    hg = HeadlessGame(level=0, mode=MODE_COOP)
    assert hg.friendly_fire is False
    hg.collectables = {}
    a = hg.add_player(1, weapon="Sword", name="A")
    b = hg.add_player(2, weapon="Gun", name="B")
    a.shoot_cooldown = 0
    b.shoot_cooldown = 0
    b.pos = [a.pos[0] + 10, a.pos[1]]
    a.flip = False
    b.invulnerable = 0
    e = Enemy(hg, (a.pos[0] + 8, a.pos[1]), (8, 15), 999, kind="patrol")
    hg.enemies = [e]

    b_lives = b.lives
    assert hg.player_shoot(a)
    assert e not in hg.enemies  # enemy was defeated
    assert b.lives == b_lives  # teammate unharmed by sword

    # Bullet also passes teammate without damage
    a.pos = [b.pos[0] + 16, b.pos[1]]
    a.invulnerable = 0
    b.flip = False
    b.shoot_cooldown = 0
    a_lives = a.lives
    assert hg.player_shoot(b)
    for _ in range(10):
        hg.projectiles.update(hg.tilemap, hg.players, hg.enemies)
    assert a.lives == a_lives


# --- Goal flag evaluation & automatic level advance -------------------------


def _place_on_flag(hg: HeadlessGame, player) -> None:
    assert hg.flags, "Level must contain at least one finish flag"
    flag = hg.flags[0]
    player.pos = [float(flag.x), float(flag.y)]
    player.velocity = [0, 0]


def test_race_mode_first_player_to_flag_wins_and_advances():
    hg = HeadlessGame(level=0, mode=MODE_RACE, countdown_ticks=4, finish_ticks=3)
    hg.add_player(1, weapon="Gun", name="Tom")
    p2 = hg.add_player(2, weapon="Sword", name="Max")
    # Finish countdown
    for _ in range(4):
        hg.simulate_tick()
    assert hg.phase == "playing"

    # Player 2 reaches the finish flag first
    _place_on_flag(hg, p2)
    hg.simulate_tick()
    assert hg.phase == "finished"
    assert hg.winner_id == 2
    assert hg.finished_players == [2]
    assert 2 in hg.finish_times and 1 not in hg.finish_times
    assert hg.next_level == hg.next_level_id()
    expected_next = hg.next_level

    # Tick through finish display -> automatically loads next level with countdown
    for _ in range(3):
        hg.simulate_tick()
    assert hg.level == expected_next
    assert hg.round_number == 2
    assert hg.phase == "countdown"
    assert hg.round_timer == 4
    assert hg.winner_id is None
    assert hg.finished_players == []
    assert [(p.id, p.mp_name, p.loadout.weapon) for p in hg.players] == [
        (1, "Tom", "Gun"),
        (2, "Max", "Sword"),
    ]


def test_coop_mode_requires_all_players_at_flag_and_handles_disconnect():
    hg = HeadlessGame(level=0, mode=MODE_COOP, countdown_ticks=0, finish_ticks=5)
    p1 = hg.add_player(1, name="Tom")
    p2 = hg.add_player(2, name="Max")

    # Player 1 reaches the flag alone -> round stays playing
    _place_on_flag(hg, p1)
    hg.simulate_tick()
    assert hg.phase == "playing"
    assert hg.finished_players == [1]

    # Player 2 reaches the flag -> team clear!
    _place_on_flag(hg, p2)
    hg.simulate_tick()
    assert hg.phase == "finished"
    assert hg.winner_id is None
    assert hg.finished_players == [1, 2]
    assert set(hg.finish_times.keys()) == {1, 2}

    # Test disconnect edge case: if P1 finished and P2 leaves, round finishes
    hg2 = HeadlessGame(level=0, mode=MODE_COOP, countdown_ticks=0, finish_ticks=5)
    q1 = hg2.add_player(1, name="Tom")
    hg2.add_player(2, name="Max")
    _place_on_flag(hg2, q1)
    hg2.simulate_tick()
    assert hg2.phase == "playing"
    hg2.remove_player(2)
    assert hg2.phase == "finished"
    assert hg2.winner_id is None


def test_snapshot_and_delta_sync_round_state_and_names():
    hg = HeadlessGame(level=5, mode=MODE_COOP, countdown_ticks=3, finish_ticks=10)
    p1 = hg.add_player(1, name="Tom")
    p2 = hg.add_player(2, name="Max")

    s0 = SnapshotService.capture(hg, include_rng=False)
    assert s0.level == 5 and s0.mode == MODE_COOP and s0.phase == "countdown" and s0.round_timer == 3
    assert [p.name for p in s0.players] == ["Tom", "Max"]

    for _ in range(3):
        hg.simulate_tick()
    _place_on_flag(hg, p1)
    _place_on_flag(hg, p2)
    hg.simulate_tick()
    s1 = SnapshotService.capture(hg, include_rng=False)

    rebuilt = apply_delta(s0, compute_delta(s0, s1))
    assert rebuilt.level == 5
    assert rebuilt.mode == MODE_COOP
    assert rebuilt.phase == "finished"
    assert rebuilt.round_timer == 10
    assert rebuilt.finished_players == [1, 2]
    assert rebuilt.finish_times == s1.finish_times
    assert rebuilt.next_level == s1.next_level
    assert [p.name for p in rebuilt.players] == ["Tom", "Max"]


# --- Client MultiplayerGameState round-loop & UI rendering ------------------


class _FakeLink:
    totals = {"tx": 0, "rx": 0, "loss_pct": 0.0, "jitter_ms": 0.0}

    def take(self):
        return dict(self.totals)


class _FakeTransport:
    def link(self, _addr):
        return _FakeLink()


class _FakeClient:
    """In-memory stand-in for GameClient so MultiplayerGameState tests run without sockets."""

    def __init__(self, level: int = 5, mode: str = MODE_RACE, player_id: int = 1) -> None:
        self.level = level
        self.mode = mode
        self.player_id = player_id
        self.is_connected = True
        self.server_tick = 0
        self.local_tick = 0
        self.input_ack_tick = 0
        self.rtt = 0.01
        self.server_address = ("127.0.0.1", 7777)
        self.transport = _FakeTransport()
        self.netstats = NetStats()
        self.net_stats = {"snapshots_recv": 0, "fulls_recv": 0, "deltas_dropped": 0}
        self.newest_snapshot_arrival = time.time()
        self.server_view: dict = {}
        self.online_status = None
        self._snaps: List[SimulationSnapshot] = []
        self.sent_inputs: List[Tuple[Tuple[bool, bool], List[str]]] = []

    def push_snapshot(self, snap: SimulationSnapshot) -> None:
        self.server_tick = snap.tick
        self.level = snap.level
        self.mode = snap.mode
        self._snaps.append(snap)

    def update(self) -> None:
        self.local_tick += 1

    def drain_new_snapshots(self) -> List[SimulationSnapshot]:
        out = self._snaps
        self._snaps = []
        return out

    def send_input_state(self, move: Tuple[bool, bool], actions: List[str]) -> None:
        self.sent_inputs.append((move, list(actions)))

    def get_unacknowledged_inputs(self):
        return {}

    def set_report(self, _report: Any) -> None:
        pass

    def disconnect(self) -> None:
        pass

    def close(self) -> None:
        pass


def test_multiplayer_state_round_loop_level_5_countdown_results_and_advance():
    from game import Game

    hg = HeadlessGame(level=5, mode=MODE_RACE, countdown_ticks=2, finish_ticks=2)
    p1 = hg.add_player(1, name="Tom")
    p2 = hg.add_player(2, name="Max")

    state = MultiplayerGameState(player_name="Tom")
    state._game = Game(fullscreen=False, level=5)
    state._game.predicting = True
    state._client = _FakeClient(level=5, mode=MODE_RACE, player_id=1)
    state._my_player_id = 1
    state._connected = True
    state._setup_level(5)

    surf = pygame.Surface((1280, 720))

    # 1. Countdown on Level 5
    hg.simulate_tick()
    state._client.push_snapshot(SnapshotService.capture(hg, include_rng=False))
    state._movement = [False, True]
    state.update(1 / 60)
    assert state._phase == "countdown"
    assert len(state._game.players) == 2
    assert state._client.sent_inputs[-1] == ((False, False), [])  # input neutral while counting down
    state.render(surf)

    # 2. Transition to playing (GO! flash)
    hg.simulate_tick()
    state._client.push_snapshot(SnapshotService.capture(hg, include_rng=False))
    state.update(1 / 60)
    assert state._phase == "playing"
    assert state._go_flash > 0
    state.render(surf)

    # 3. Player 1 finishes -> results screen
    _place_on_flag(hg, p1)
    hg.simulate_tick()
    state._client.push_snapshot(SnapshotService.capture(hg, include_rng=False))
    state.update(1 / 60)
    assert state._phase == "finished"
    assert state._winner_id == 1
    state.render(surf)

    # 4. Finish timer expires -> automatic advance to Level 6
    expected_next = hg.next_level
    hg.simulate_tick()
    hg.simulate_tick()
    assert hg.level == expected_next and hg.round_number == 2
    state._client.push_snapshot(SnapshotService.capture(hg, include_rng=False))
    state.update(1 / 60)
    assert state._game.level == expected_next
    assert state._round_number == 2
    assert state._phase == "countdown"
    assert len(state._game.players) == 2
    assert {p.mp_name for p in state._game.players} == {"Tom", "Max"}
    state.render(surf)
    assert p2.id == 2
