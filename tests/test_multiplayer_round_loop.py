"""Unit and state tests for the multiplayer round loop and Level 5+ spawn fix."""

from __future__ import annotations

import os
import time
from typing import Any, List, Tuple

import pygame
import pytest

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

from scripts import bubble  # noqa: E402
from scripts.checkpoints import touch as touch_checkpoint  # noqa: E402
from scripts.entities import Enemy  # noqa: E402
from scripts.hazards import CRUMBLE_DELAY, CRUMBLE_RETURN  # noqa: E402
from scripts.multiplayer_state import MultiplayerGameState  # noqa: E402
from scripts.network.codec import decode_packet, encode_packet  # noqa: E402
from scripts.network.delta import apply_delta, compute_delta  # noqa: E402
from scripts.network.headless_game import MODE_COOP, MODE_RACE, HeadlessGame  # noqa: E402
from scripts.weapons.armory import Armory  # noqa: E402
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


def _armed(hg: HeadlessGame, player_id: int, weapon: str, name: str):
    """A player holding `weapon` as if they had found it in an Item Block."""
    player = hg.add_player(player_id, name=name)
    player.grant_run_weapon(weapon)
    return player


def _shoot_until_done(hg: HeadlessGame, shooter) -> None:
    shooter.shoot_cooldown = 0
    assert hg.player_shoot(shooter)
    for _ in range(10):
        hg.projectiles.update(hg.tilemap, hg.players, hg.enemies)


def test_race_mode_allows_friendly_fire_for_projectiles_and_sword():
    hg = HeadlessGame(level=0, mode=MODE_RACE)
    assert hg.friendly_fire is True
    hg.enemies = []
    hg.collectables = {}
    a = _armed(hg, 1, "Sword", "A")
    b = _armed(hg, 2, "Gun", "B")

    # A bullet hits A: the sword in hand takes the hit (Mario rule) ...
    a.pos = [b.pos[0] + 16, b.pos[1]]
    b.flip = False
    _shoot_until_done(hg, b)
    assert a.run_weapon == "Default" and a.lives == HeadlessGame.MP_START_LIVES
    # ... the next one, once A stops blinking, a life
    a.invulnerable = 0
    _shoot_until_done(hg, b)
    assert a.lives == HeadlessGame.MP_START_LIVES - 1

    # The sword hits a bare-handed player in reach: a life
    a.grant_run_weapon("Sword")
    a.shoot_cooldown = 0
    b.run_weapon, b.run_ammo = "Default", 0
    b.pos = [a.pos[0] + 10, a.pos[1]]
    a.flip = False
    assert hg.player_shoot(a)
    assert b.lives == HeadlessGame.MP_START_LIVES - 1


def test_coop_mode_disables_friendly_fire_while_still_hitting_enemies():
    hg = HeadlessGame(level=0, mode=MODE_COOP)
    assert hg.friendly_fire is False
    hg.collectables = {}
    a = _armed(hg, 1, "Sword", "A")
    b = _armed(hg, 2, "Gun", "B")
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
    assert b.lives == b_lives and b.run_weapon == "Gun"  # teammate unharmed by sword

    # Bullet also passes teammate without damage
    a.pos = [b.pos[0] + 16, b.pos[1]]
    a.invulnerable = 0
    b.flip = False
    b.shoot_cooldown = 0
    a_lives = a.lives
    assert hg.player_shoot(b)
    for _ in range(10):
        hg.projectiles.update(hg.tilemap, hg.players, hg.enemies)
    assert a.lives == a_lives and a.run_weapon == "Sword"


# --- Goal flag evaluation & automatic level advance -------------------------


def _place_on_flag(hg: HeadlessGame, player) -> None:
    assert hg.flags, "Level must contain at least one finish flag"
    flag = hg.flags[0]
    player.pos = [float(flag.x), float(flag.y)]
    player.velocity = [0, 0]


def test_race_mode_first_player_to_flag_wins_and_advances():
    hg = HeadlessGame(level=0, mode=MODE_RACE, countdown_ticks=4, finish_ticks=3)
    hg.add_player(1, armory=Armory({"Gun": 1}, "Gun"), name="Tom")
    p2 = hg.add_player(2, armory=Armory({"Sword": 1}, "Sword"), name="Max")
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
    # Everybody keeps their Armory and starts the new level bare-handed
    assert [(p.id, p.mp_name, p.run_weapon, p.armory.focus_weapon) for p in hg.players] == [
        (1, "Tom", "Default", "Gun"),
        (2, "Max", "Default", "Sword"),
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
        self.host_id: int | None = None
        self._snaps: List[SimulationSnapshot] = []
        self.sent_inputs: List[Tuple[Tuple[bool, bool], List[str]]] = []
        self.sent_host_cmds: List[Tuple[str, dict]] = []

    def push_snapshot(self, snap: SimulationSnapshot) -> None:
        # Over the wire and back, as a real client gets it
        packet = encode_packet(1, 0, 0, 0.0, Message("snapshot", {"data": SnapshotService.serialize(snap)}))
        received = decode_packet(packet)
        assert received is not None
        snap = SnapshotService.deserialize(received[-1].payload["data"])
        self.server_tick = snap.tick
        self.level = snap.level
        self.mode = snap.mode
        self.host_id = snap.host_id
        self._snaps.append(snap)

    def send_host_command(self, cmd: str, **params: Any) -> int:
        self.sent_host_cmds.append((cmd, dict(params)))
        return len(self.sent_host_cmds)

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


# --- Host-led multiplayer round director ------------------------------------


def test_host_controlled_round_loop_lobby_countdown_play_finish_next_lobby():
    hg = HeadlessGame(level=0, mode=MODE_RACE, countdown_ticks=3, host_controlled=True)
    assert hg.phase == "lobby"
    assert hg.auto_advance is False

    p1 = hg.add_player(1, armory=Armory({"Gun": 1}, "Gun"), name="Tom")
    p2 = hg.add_player(2, armory=Armory({"Sword": 1}, "Sword"), name="Max")
    hg.host_id = 1
    spawn1 = list(p1.pos)

    # In lobby, movement inputs are ignored and phase stays lobby
    for _ in range(10):
        hg._pending_inputs[1] = (1, 0)
        hg.simulate_tick()
    assert hg.phase == "lobby"
    assert p1.pos == spawn1

    # Host starts round -> countdown -> playing
    assert hg.start_round() is True
    assert hg.phase == "countdown" and hg.round_timer == 3
    for _ in range(3):
        hg.simulate_tick()
    assert hg.phase == "playing"

    # Player 1 reaches the finish flag -> finished, wins credited, NO auto-advance
    _place_on_flag(hg, p1)
    hg.simulate_tick()
    assert hg.phase == "finished"
    assert hg.winner_id == 1
    assert hg.session_wins[1] == 1
    assert hg.session_wins[2] == 0
    expected_next = hg.next_level
    assert expected_next is not None

    # Even after many ticks, server waits for host button click (no auto-advance)
    for _ in range(600):
        hg.simulate_tick()
    assert hg.phase == "finished"
    assert hg.level == 0

    # Host ends round & switches to next level -> enters next level in lobby phase
    hg.advance_level()
    assert hg.level == expected_next
    assert hg.round_number == 2
    assert hg.phase == "lobby"
    assert hg.round_timer == 0
    assert hg.session_wins[1] == 1
    # Everybody keeps their Armory and starts the new level bare-handed
    assert [(p.id, p.mp_name, p.run_weapon, p.armory.focus_weapon) for p in hg.players] == [
        (1, "Tom", "Default", "Gun"),
        (2, "Max", "Default", "Sword"),
    ]

    # Host starts next round -> countdown -> playing
    assert hg.start_round() is True
    assert hg.phase == "countdown" and hg.round_timer == 3
    for _ in range(3):
        hg.simulate_tick()
    assert hg.phase == "playing"
    assert p2.id == 2


def test_host_end_round_cancel_countdown_replay_and_lobby_controls():
    hg = HeadlessGame(level=0, mode=MODE_RACE, countdown_ticks=5, host_controlled=True)
    hg.add_player(1, name="Host")
    hg.add_player(2, name="Friend")

    # Mode toggle & level select in lobby
    assert hg.set_mode(MODE_COOP) is True
    assert hg.mode == MODE_COOP and hg.friendly_fire is False
    next_id = hg.next_level_id()
    assert hg.select_level(next_id) is True
    assert hg.level == next_id and hg.phase == "lobby" and hg.round_number == 1

    # Start round then cancel during countdown -> back to lobby
    assert hg.start_round() is True
    assert hg.phase == "countdown"
    assert hg.end_round() is True
    assert hg.phase == "lobby" and hg.round_timer == 0

    # Start again, enter playing, then host manually ends round -> finished (no unearned win)
    assert hg.start_round() is True
    for _ in range(5):
        hg.simulate_tick()
    assert hg.phase == "playing"
    assert hg.end_round() is True
    assert hg.phase == "finished"
    assert hg.winner_id is None
    assert hg.session_wins[1] == 0

    # Replay reloads same level, bumps round_number, and waits in lobby
    hg.replay_level()
    assert hg.level == next_id
    assert hg.round_number == 2
    assert hg.phase == "lobby"


def test_snapshot_and_delta_sync_host_id_and_session_wins():
    hg = HeadlessGame(level=0, mode=MODE_RACE, countdown_ticks=0, host_controlled=True)
    p1 = hg.add_player(1, name="Tom")
    hg.add_player(2, name="Max")
    hg.host_id = 1

    s0 = SnapshotService.capture(hg, include_rng=False)
    assert s0.phase == "lobby"
    assert s0.host_id == 1
    assert s0.session_wins == {"1": 0, "2": 0}

    hg.start_round()
    _place_on_flag(hg, p1)
    hg.simulate_tick()
    hg.host_id = 2
    s1 = SnapshotService.capture(hg, include_rng=False)

    rebuilt = apply_delta(s0, compute_delta(s0, s1))
    assert rebuilt.phase == "finished"
    assert rebuilt.host_id == 2
    assert rebuilt.session_wins == {"1": 1, "2": 0}


def test_multiplayer_state_host_buttons_vs_guest_view():
    from game import Game

    hg = HeadlessGame(level=0, mode=MODE_RACE, countdown_ticks=2, host_controlled=True)
    p1 = hg.add_player(1, armory=Armory({"Sword": 1}, "Sword"), name="Tom")
    hg.add_player(2, armory=Armory({"Gun": 1}, "Gun"), name="Max")
    hg.host_id = 1

    def _make_state(pid: int, name: str) -> MultiplayerGameState:
        st = MultiplayerGameState(
            player_name=name,
            host_ip="192.168.1.5" if pid == 1 else None,
            host_code="ABCD-EFGH" if pid == 1 else None,
        )
        st._game = Game(fullscreen=False, level=0)
        st._game.predicting = True
        st._client = _FakeClient(level=0, mode=MODE_RACE, player_id=pid)
        st._my_player_id = pid
        st._connected = True
        st._setup_level(0)
        return st

    host_st = _make_state(1, "Tom")
    guest_st = _make_state(2, "Max")
    surf = pygame.Surface((1280, 720))

    def _sync() -> None:
        snap = SnapshotService.capture(hg, include_rng=False)
        for st in (host_st, guest_st):
            st._client.push_snapshot(snap)
            st.update(1 / 60)
            st.render(surf)

    def _click_button(st: MultiplayerGameState, btn_id: str) -> None:
        matches = [r for bid, r, _ in st._buttons if bid == btn_id]
        assert matches, f"Expected button '{btn_id}' to be rendered, got {[b for b, _, _ in st._buttons]}"
        st._last_cmd_time = 0.0
        st.handle([pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"button": 1, "pos": matches[0].center})])

    # 1. Lobby: host gets Start Round / Mode / Level buttons; guest gets none
    hg.simulate_tick()
    _sync()
    assert host_st.is_host is True and guest_st.is_host is False
    assert host_st._phase == "lobby" and guest_st._phase == "lobby"
    assert {b for b, _, _ in host_st._buttons} >= {"start_round", "toggle_mode", "prev_level", "skip_level"}
    assert guest_st._buttons == []

    # Host clicks Start Round button -> command sent
    _click_button(host_st, "start_round")
    assert host_st._client.sent_host_cmds[-1] == ("start_round", {})

    # 2. Server starts countdown -> host sees Cancel button, guest sees none
    hg.start_round()
    hg.simulate_tick()
    _sync()
    assert host_st._phase == "countdown"
    assert [b for b, _, _ in host_st._buttons] == ["cancel_countdown"]
    assert guest_st._buttons == []

    # 3. Countdown finishes -> playing; host sees End Round button, guest sees none
    hg.simulate_tick()
    _sync()
    assert host_st._phase == "playing"
    assert [b for b, _, _ in host_st._buttons] == ["end_round"]
    assert guest_st._buttons == []
    _click_button(host_st, "end_round")
    assert host_st._client.sent_host_cmds[-1] == ("end_round", {})

    # 4. Player reaches flag -> finished; host sees Next Level & Replay buttons, guest sees none
    _place_on_flag(hg, p1)
    hg.simulate_tick()
    _sync()
    assert host_st._phase == "finished"
    assert {b for b, _, _ in host_st._buttons} == {"next_level", "replay_level"}
    assert guest_st._buttons == []
    _click_button(host_st, "next_level")
    assert host_st._client.sent_host_cmds[-1] == ("next_level", {})

    # 5. Server advances to next level -> both return to lobby on Round 2
    expected_next = hg.next_level
    hg.advance_level()
    hg.simulate_tick()
    _sync()
    assert host_st._game.level == expected_next and guest_st._game.level == expected_next
    assert host_st._phase == "lobby" and guest_st._phase == "lobby"
    assert host_st._round_number == 2 and guest_st._round_number == 2
    assert "start_round" in {b for b, _, _ in host_st._buttons}


def test_multiplayer_state_shows_the_opened_item_blocks_and_tells_what_was_found():
    """Weapons as in the campaign: each client sees every opened block and
    the pickups waiting for it, and hears what it found or lost."""
    from game import Game

    from scripts.multiplayer_state import MPPlayer

    hg = HeadlessGame(level=5, mode=MODE_COOP, countdown_ticks=0)
    hg.enemies = []
    hg.collectables = {}
    me = hg.add_player(1, armory=Armory({"Gun": 1}, "Gun"), name="Tom")
    friend = hg.add_player(2, name="Max")

    st = MultiplayerGameState(player_name="Tom")
    st._armory = Armory({"Gun": 1}, "Gun")  # what on_enter brings from the save
    st._game = Game(fullscreen=False, level=5)
    st._game.predicting = True
    st._client = _FakeClient(level=5, mode=MODE_COOP, player_id=1)
    st._my_player_id = 1
    st._connected = True
    st._setup_level(5)
    surf = pygame.Surface((1280, 720))

    def _sync() -> None:
        st._client.push_snapshot(SnapshotService.capture(hg, include_rng=False, network=True))
        st.update(1 / 60)
        st.render(surf)

    hg.simulate_tick()
    _sync()
    shown = st._game.item_blocks
    assert shown.blocks and not any(e["spent"] for e in shown.blocks.values())

    # The friend opens a block: spent for me too, nothing waits for me
    blocks = sorted(hg.item_blocks.blocks)
    block = blocks[0]
    friend.pos = [block[0] * 16 + 4.0, (block[1] + 1) * 16 + 2.0]
    friend.velocity = [0, -3]
    hg.simulate_tick()
    _sync()
    entry = shown.blocks[f"{block[0]};{block[1]}"]
    assert entry["spent"] and entry["bump"] > 0
    assert shown.pickups == []

    # I bonk it as well: it opened once, nothing more drops
    me.pos = list(friend.pos)
    me.velocity = [0, -3]
    hg.simulate_tick()
    _sync()
    assert hg.item_blocks.pickups_of(1) == [] and shown.pickups == []

    # I open another one: my pickup rises out of it
    mine = blocks[1]
    me.pos = [mine[0] * 16 + 4.0, (mine[1] + 1) * 16 + 2.0]
    me.velocity = [0, -3]
    hg.simulate_tick()
    _sync()
    assert [(p.block_pos, p.kind) for p in shown.pickups] == [(mine, hg.item_blocks.pickups_of(1)[0][2])]

    # The server hands me a gun: popup, and the HUD/prediction see it
    me.grant_run_weapon("Gun")
    hg.simulate_tick()
    _sync()
    local = st._find_local_player()
    assert isinstance(local, MPPlayer) and local.run_weapon == "Gun" and local.run_ammo == me.run_ammo
    assert local.armory.owns("Gun")
    texts = [p.text for p in st._game.popups.items]
    assert any("GUN" in t for t in texts), texts

    # A hit knocks it off: LOST popup and the shatter ring
    me.invulnerable = 0
    me.take_hit("spikes")
    hg.simulate_tick()
    _sync()
    assert local.run_weapon == "Default" and local.lives == me.lives
    texts = [p.text for p in st._game.popups.items]
    assert any("LOST" in t for t in texts), texts


# --- Crumbling blocks: the same on the server and every client --------------

CRUMBLE_KEY = "7;-31"  # a crumbling block in level 5 with room to stand on it


def _crumble_shown(hazards: Any, tilemap: Any) -> str:
    if CRUMBLE_KEY in hazards.fallen:
        return "fallen"
    return "cracked" if tilemap.tilemap[CRUMBLE_KEY]["variant"] == 1 else "whole"


def test_snapshot_delta_and_codec_carry_the_crumbling_blocks():
    hg = HeadlessGame(level=5, mode=MODE_COOP, countdown_ticks=0)
    hg.enemies = []
    friend = hg.add_player(2, name="Max")
    s0 = SnapshotService.capture(hg, include_rng=False, network=True)
    assert s0.crumbles == []

    friend.pos = [7 * 16 + 4.0, -31 * 16 - 15.0]
    friend.velocity = [0, 0]
    for _ in range(3):
        hg.simulate_tick()
    s1 = SnapshotService.capture(hg, include_rng=False, network=True)
    index = hg.hazards.crumble_keys.index(CRUMBLE_KEY)
    assert s1.crumbles == [[index, hg.hazards.cracks[CRUMBLE_KEY].start]]

    delta = compute_delta(s0, s1)
    assert apply_delta(s0, delta).crumbles == s1.crumbles
    assert "crumbles" not in compute_delta(s1, s1)  # unchanged cracks cost nothing

    for payload in (SnapshotService.serialize(s1), delta):
        decoded = decode_packet(encode_packet(1, 0, 0, 0.0, Message("snapshot", {"data": payload})))
        assert decoded is not None
        crumbles = decoded[-1].payload["data"]["crumbles"]
        assert crumbles == s1.crumbles
        assert all(type(n) is int for crack in crumbles for n in crack)  # an index: 3.0 is no 3
    assert SnapshotService.deserialize(SnapshotService.serialize(s1)).crumbles == s1.crumbles


@pytest.mark.parametrize(
    "stander, floating",
    [(1, False), (2, False), (2, True)],
    ids=["local player", "other player", "other player, local one in a bubble"],
)
def test_crumbling_blocks_fall_and_come_back_on_the_same_tick_on_server_and_client(stander, floating):
    """Whoever stands on a crumbling block, the client takes it away and puts it
    back on the very hazard tick the server does (before, a client cracked only
    the blocks its own player stood on)."""
    from game import Game

    hg = HeadlessGame(level=5, mode=MODE_COOP, countdown_ticks=0)
    hg.enemies = []
    hg.collectables = {}
    players = {1: hg.add_player(1, name="Tom"), 2: hg.add_player(2, name="Max")}
    st = MultiplayerGameState(player_name="Tom")
    st._game = Game(fullscreen=False, level=5)
    st._game.predicting = True
    st._client = _FakeClient(level=5, mode=MODE_COOP, player_id=1)
    st._my_player_id = 1
    st._connected = True
    st._setup_level(5)

    players[stander].pos = [7 * 16 + 4.0, -31 * 16 - 15.0]
    players[stander].velocity = [0, 0]
    if floating:
        bubble.enter(players[1])
    server: dict = {}
    client: dict = {}
    for _ in range(CRUMBLE_DELAY + CRUMBLE_RETURN + 20):
        hg.simulate_tick()
        server[hg.hazards.clock] = _crumble_shown(hg.hazards, hg.tilemap)
        st._client.push_snapshot(SnapshotService.capture(hg, include_rng=False, network=True))
        st.update(1 / 60)
        hz = st._game.hazards
        client[hz.clock] = _crumble_shown(hz, st._game.tilemap)
        if floating:  # inside the block's place all along: a bubble holds nothing up
            players[1].bubble = True
            players[1].pos = [7 * 16 + 4.0, -31 * 16.0]

    def changes(shown: dict) -> list:
        return [(t, s) for t, s in sorted(shown.items()) if s != shown.get(t - 1, s)]

    assert [s for _t, s in changes(server)] == ["cracked", "fallen", "whole"]
    # Gone and back on the same ticks; the client only sees the other
    # player's step a snapshot late, so its crack may show a tick later
    assert [c for c in changes(client) if c[1] != "cracked"] == [c for c in changes(server) if c[1] != "cracked"]
    if stander == 1:
        assert changes(client) == changes(server)


def test_predicted_cracks_stay_until_the_server_ran_their_input():
    from game import Game

    st = MultiplayerGameState(player_name="Tom")
    st._game = Game(fullscreen=False, level=5)
    st._client = _FakeClient(level=5, mode=MODE_COOP, player_id=1)
    st._setup_level(5)
    hz = st._game.hazards

    st._record_predicted_cracks(10, [CRUMBLE_KEY], 40)
    hz.load_crumble_state([], server_clock=38)  # a snapshot before input 10 ran
    st._repredict_cracks(9)
    assert hz.cracks[CRUMBLE_KEY].start == 40

    hz.load_crumble_state([], server_clock=41)  # input 10 ran: the server saw no step there
    st._repredict_cracks(10)
    assert CRUMBLE_KEY not in hz.cracks and st._predicted_cracks == {}


# --- Checkpoint banners: co-op hoists them for everybody ---------------------


def _joined(hg: HeadlessGame, player_id: int, name: str) -> MultiplayerGameState:
    """The game of a player who joins `hg` now."""
    from game import Game

    hg.add_player(player_id, name=name)
    st = MultiplayerGameState(player_name=name)
    st._game = Game(fullscreen=False, level=hg.level)
    st._game.predicting = True
    st._client = _FakeClient(level=hg.level, mode=hg.mode, player_id=player_id)
    st._my_player_id = player_id
    st._connected = True
    st._setup_level(hg.level)
    _show(hg, st)
    return st


def _show(hg: HeadlessGame, *games: MultiplayerGameState) -> None:
    hg.simulate_tick()
    snap = SnapshotService.capture(hg, include_rng=False, network=True)
    for st in games:
        st._client.push_snapshot(snap)
        st.update(1 / 60)


def _cheers(st: MultiplayerGameState) -> int:
    return sum("CHECKPOINT" in popup.text for popup in st._game.popups.items)


@pytest.mark.parametrize("mode", [MODE_COOP, MODE_RACE])
def test_a_banner_counts_for_the_whole_team_and_for_who_joins_later(mode):
    hg = HeadlessGame(level=0, mode=mode, countdown_ticks=0)
    hg.enemies = []
    tom = _joined(hg, 1, "Tom")
    max_ = hg.add_player(2, name="Max")
    banner = hg.checkpoints[0]
    max_.pos = [float(p) for p in banner.respawn]
    _show(hg, tom)
    late = _joined(hg, 3, "Late")
    for _ in range(5):
        _show(hg, tom, late)

    assert banner.hoisted and max_.respawn_pos == list(banner.respawn)
    team = mode == MODE_COOP  # in a race, everybody hoists their own banners
    for st in (tom, late):
        assert st._game.checkpoints[0].hoisted == team
        player = next(p for p in hg.players if p.id == st._my_player_id)
        assert (player.respawn_pos == list(banner.respawn)) == team
    assert (_cheers(tom), _cheers(late)) == (int(team), 0)  # it was up when Late came


def test_snapshot_delta_and_codec_carry_the_hoisted_banners():
    hg = HeadlessGame(level=0, mode=MODE_COOP, countdown_ticks=0)
    tom = hg.add_player(1, name="Tom")
    s0 = SnapshotService.capture(hg, include_rng=False, network=True)
    tom.pos = [float(p) for p in hg.checkpoints[0].respawn]
    assert touch_checkpoint(hg.checkpoints, tom) is not None
    s1 = SnapshotService.capture(hg, include_rng=False, network=True)
    assert (s0.banners, s1.banners) == ([], [0])

    delta = compute_delta(s0, s1)
    assert apply_delta(s0, delta).banners == [0]
    assert "banners" not in compute_delta(s1, s1)
    for payload in (SnapshotService.serialize(s1), delta):
        decoded = decode_packet(encode_packet(1, 0, 0, 0.0, Message("snapshot", {"data": payload})))
        assert decoded is not None and decoded[-1].payload["data"]["banners"] == [0]
    assert SnapshotService.deserialize(SnapshotService.serialize(s1)).banners == [0]
