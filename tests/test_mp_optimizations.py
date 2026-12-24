"""Tests for multiplayer transport, snapshot, netbench, and gameplay optimizations."""

from __future__ import annotations

import json
import os
import zlib

import pygame
import pytest

os.environ["NINJA_GAME_TESTING"] = "1"
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from scripts.network.client_state import ClientState
from scripts.network.codec import MAGIC_BIN, MAGIC_BIN_ZLIB, decode_packet, encode_message_body, encode_packet
from scripts.network.delta import apply_delta, compute_delta
from scripts.network.headless_game import HeadlessGame
from scripts.network.interpolation import SnapshotBuffer
from scripts.network.messages import Message
from scripts.network.udp_transport import Packet, PacketHeader
from scripts.snapshot import EntitySnapshot, SimulationSnapshot, SnapshotService


@pytest.fixture(autouse=True)
def init_pygame():
    pygame.init()
    yield


class TestBinaryCodec:
    def test_input_packet_compact_roundtrip(self):
        payload = {
            "tick": 1234,
            "move": [False, True],
            "history": [
                [False, True],
                [True, False],
                [False, False],
                [True, True],
                [False, True],
                [False, True],
                [True, False],
            ],
            "actions": [[1, "jump", 1234], [2, "dash", 1232], [3, "custom_act"]],
            "snap": 1230,
        }
        raw = encode_packet(42, 10, 0xABCD, 123456.789, Message("input", payload))
        assert raw[0] == MAGIC_BIN
        # 22B header + compact bit-packed body (much smaller than ~230B JSON)
        assert len(raw) < 75
        decoded = decode_packet(raw)
        assert decoded is not None
        seq, ack, bf, ts, msg = decoded
        assert (seq, ack, bf) == (42, 10, 0xABCD)
        assert abs(ts - 123456.789) < 1e-6
        assert msg.type == "input"
        assert msg.payload == payload

    def test_large_snapshot_compresses_and_stays_under_mtu(self):
        g = HeadlessGame(level=9, countdown_ticks=0)
        g.add_player(1, name="Host", skin=1).grant_run_weapon("Gun")
        g.add_player(2, name="Friend", skin=2).grant_run_weapon("Rifle")
        g.simulate_tick()
        snap = SnapshotService.capture(g, include_rng=False, network=True)
        msg = Message(
            type="snapshot",
            payload={
                "tick": snap.tick,
                "is_delta": False,
                "acks": {"1": 1, "2": 1},
                "holds": {"1": 0.5, "2": 1.2},
                "data": SnapshotService.serialize(snap),
            },
        )
        raw = Packet(PacketHeader(1, 0, 0, 1.0), msg).to_bytes()
        assert raw[0] == MAGIC_BIN_ZLIB
        assert len(raw) < 1200  # Fits inside safe internet MTU without fragmentation
        restored = Packet.from_bytes(raw)
        assert restored is not None
        reconstructed = SnapshotService.deserialize(restored.message.payload["data"])
        assert SnapshotService.serialize(reconstructed) == SnapshotService.serialize(snap)

    def test_legacy_json_fallback_decodes(self):
        legacy = json.dumps(
            {
                "header": {"sequence": 7, "ack": 3, "ack_bitfield": 1, "time": 2.5},
                "message": {"type": "ping", "payload": {"k": "v"}},
            }
        ).encode("utf-8")
        p1 = Packet.from_bytes(legacy)
        assert p1 is not None and p1.header.sequence == 7 and p1.message.payload == {"k": "v"}
        p2 = Packet.from_bytes(b"Z" + zlib.compress(legacy))
        assert p2 is not None and p2.header.sequence == 7 and p2.message.payload == {"k": "v"}

    def test_malformed_binary_returns_none(self):
        assert decode_packet(b"") is None
        assert decode_packet(bytes([MAGIC_BIN, 0, 1, 2])) is None
        assert decode_packet(bytes([MAGIC_BIN_ZLIB]) + b"\x00" * 30) is None
        assert encode_message_body(Message("custom_type", {"x": 1}))[1] == 255


class TestSnapshotAndDeltaOptimizations:
    def test_network_capture_suppresses_stationary_enemy_floor_bounce(self):
        g = HeadlessGame(level=9, countdown_ticks=0)
        g.add_player(1, name="Host")
        for _ in range(10):
            g.simulate_tick()
        s1 = SnapshotService.capture(g, include_rng=False, network=True)
        g.simulate_tick()
        s2 = SnapshotService.capture(g, include_rng=False, network=True)
        d = compute_delta(s1, s2)
        # Turrets and idle enemies must not churn every tick
        assert len(d.get("enemies_diff", {})) < len(s1.enemies)
        assert all("walking" not in diff for diff in d.get("enemies_diff", {}).values())

    def test_apply_delta_copy_on_write_shares_unchanged_entities(self):
        e1 = EntitySnapshot(type="enemy", id=1, pos=[10.0, 20.0], velocity=[0.0, 0.0], flip=False, action="idle")
        e2 = EntitySnapshot(type="enemy", id=2, pos=[50.0, 20.0], velocity=[0.0, 0.0], flip=False, action="idle")
        base = SimulationSnapshot(tick=1, rng_state=(), players=[], enemies=[e1, e2], projectiles=[])
        e2_moved = EntitySnapshot(type="enemy", id=2, pos=[55.0, 20.0], velocity=[1.0, 0.0], flip=False, action="run")
        curr = SimulationSnapshot(tick=2, rng_state=(), players=[], enemies=[e1, e2_moved], projectiles=[])
        delta = compute_delta(base, curr)
        out = apply_delta(base, delta)
        by_id = {e.id: e for e in out.enemies}
        assert by_id[1] is e1  # Unchanged entity shared without deep copy
        assert by_id[2] is not e2
        assert by_id[2].pos == [55.0, 20.0]
        assert e2.pos == [50.0, 20.0]  # Base was not mutated


class TestSnapshotBufferReorder:
    def test_allow_reorder_inserts_in_sorted_order(self):
        buf = SnapshotBuffer(max_size=10, allow_reorder=True)
        buf.push(10, "s10")
        buf.push(14, "s14")
        buf.push(12, "s12")
        buf.push(12, "dup")
        assert [t for t, _ in buf.buffer] == [10, 12, 14]
        prev, nxt, frac = buf.get_surrounding_snapshots(11.0)
        assert prev == (10, "s10") and nxt == (12, "s12") and frac == pytest.approx(0.5)


class TestAdaptiveInputCushion:
    def test_clean_link_keeps_zero_cushion_and_jitter_activates_cushion(self):
        cs = ClientState(player_id=1, player_name="Friend", address=("127.0.0.1", 5000))
        cs.receive_input(1, [False, True], [], arrival=1.0)
        cs.count_tick_inputs()
        assert cs._target_buffer == 0
        assert len(cs.take_steps()) == 1

        # Simulate starvation/burst jitter oscillation
        for _i in range(4):
            cs.count_tick_inputs()  # n=0 -> starved
        assert cs._target_buffer >= 1

        # When 2 inputs arrive while target_buffer=1, take_steps runs 1 and keeps 1 cushioned
        cs.receive_input(2, [False, True], [], arrival=1.02)
        cs.receive_input(3, [False, True], [], arrival=1.03)
        steps = cs.take_steps()
        assert len(steps) == 1
        assert len(cs.input_queue) == 1  # 1 input preserved for next tick


class TestMultiplayerUpgrades:
    def test_visual_smoothing_and_respawn_reset(self):
        from unittest.mock import MagicMock

        from scripts.multiplayer_state import MultiplayerGameState

        state = MultiplayerGameState()
        player = MagicMock()
        player.pos = [110.0, 100.0]
        player.action = "idle"
        player.lives = 3
        state._client = MagicMock()
        state._client.get_unacknowledged_inputs.return_value = {}
        state._game = MagicMock()
        state._game.tilemap = MagicMock()
        state._game.popups = None

        snap = EntitySnapshot(
            type="player", id=1, pos=[100.0, 100.0], velocity=[0.0, 0.0], flip=False, action="idle", lives=3
        )
        state._reconcile_local_player(player, snap)
        # Physics snapped to authoritative pos, while visual offset absorbed +10px smoothly
        assert player.pos == [100.0, 100.0]
        assert state._visual_offset[0] == pytest.approx(10.0)

        # Respawn (lives changed) must clear visual smoothing immediately
        player.pos = [300.0, 100.0]
        snap_respawn = EntitySnapshot(
            type="player", id=1, pos=[100.0, 100.0], velocity=[0.0, 0.0], flip=False, action="idle", lives=2
        )
        state._reconcile_local_player(player, snap_respawn)
        assert state._visual_offset == [0.0, 0.0]

    def test_input_buffer_delays_jump_until_legal(self):
        from unittest.mock import MagicMock

        from scripts.multiplayer_state import MultiplayerGameState

        state = MultiplayerGameState()
        player = MagicMock()
        player.grapple_point = None
        player.water = None
        player.wall_slide = False
        player.jumps = 0
        player.dashing = 0
        player.collisions = {}
        player.air_time = 10

        # Pressing jump mid-air with 0 jumps arms buffer without firing yet
        assert state._resolve_buffered_actions(player, ["jump"]) == []
        # Two frames later player lands (jumps restored) -> buffered jump fires!
        player.jumps = 1
        assert state._resolve_buffered_actions(player, []) == ["jump"]

    def test_offscreen_indicator_progress_bar_and_hud_render(self):
        from unittest.mock import MagicMock

        from scripts.multiplayer_state import MultiplayerGameState

        state = MultiplayerGameState()
        state._connected = True
        state._phase = "playing"
        state._my_player_id = 1
        state._spawn_x = 0.0
        state._flag_x = 500.0

        p1 = MagicMock()
        p1.id = 1
        p1.pos = [100.0, 100.0]
        p1.mp_name = "Host"
        p1.rect.return_value = pygame.Rect(100, 100, 8, 15)

        p2 = MagicMock()
        p2.id = 2
        p2.pos = [420.0, 100.0]
        p2.mp_name = "Friend"
        p2.rect.return_value = pygame.Rect(420, 100, 8, 15)

        g = MagicMock()
        g.players = [p1, p2]
        g.scroll = [0.0, 0.0]
        g.view_w = 480
        g.view_h = 270
        g.clock.get_fps.return_value = 60.0
        state._game = g
        state._client = MagicMock()
        state._client.rtt = 0.032

        surf = pygame.Surface((640, 360))
        state._render_player_tags(surf)
        state._render_progress_bar(surf)
        state._render_mp_hud(surf)


class TestMultiplayerSPParityBugs:
    """Regression tests for Roll crash, Mouse/Keybinding parity, and Armory Skin/Gear parity."""

    def test_roll_action_does_not_crash_headless_server(self):
        """Regression: pressing/holding S (roll) previously crashed HeadlessGame on StubAnimation.images."""
        from scripts.network.headless_game import HeadlessGame

        hg = HeadlessGame(level=0)
        p = hg.add_player(1, name="Roller")
        # Run right and trigger roll repeatedly on ground and in midair
        for tick in range(40):
            actions = ["roll"] if tick in (3, 4, 15, 25) else (["jump"] if tick == 12 else [])
            hg._pending_steps[1] = [((1, 0), actions)]
            hg.simulate_tick()
        assert p.id == 1

    def test_mouse_shoot_and_dash_and_ui_button_priority(self, monkeypatch):
        """LMB shoots, RMB dashes, clicking a UI button clicks UI without shooting."""
        from unittest.mock import MagicMock

        from scripts.multiplayer_state import MultiplayerGameState

        state = MultiplayerGameState()
        state._connected = True
        state._phase = "playing"
        state._my_player_id = 1
        state._host_id = 1
        state._client = MagicMock()
        btn_rect = pygame.Rect(10, 10, 80, 30)
        state._buttons = [("end_round", btn_rect, {})]

        # Click on UI button -> does NOT queue shoot
        state.handle([pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"button": 1, "pos": btn_rect.center})])
        assert "shoot" not in state._action_buffer

        # Click outside UI button -> LMB queues shoot, RMB queues dash
        state.handle(
            [
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"button": 1, "pos": (300, 200)}),
                pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"button": 3, "pos": (300, 200)}),
            ]
        )
        assert state._action_buffer == ["shoot", "dash"]

        # Held mouse polling respects shoot_cooldown and UI hover
        state._action_buffer = []
        local = MagicMock()
        local.shoot_cooldown = 0
        monkeypatch.setattr(pygame.mouse, "get_pressed", lambda n=3: (True, False, True))
        monkeypatch.setattr(pygame.mouse, "get_pos", lambda: (300, 200))
        state._poll_mouse_actions(local)
        assert state._action_buffer == ["shoot", "dash"]

        # Cooldown > 0 suppresses held-LMB spam
        state._action_buffer = []
        local.shoot_cooldown = 5
        state._poll_mouse_actions(local)
        assert state._action_buffer == ["dash"]

        # F1 toggles perf overlay just like single player
        assert state.perf_enabled is False
        state.handle_actions(["debug_toggle"])
        assert state.perf_enabled is True

    def test_brought_skin_checks_real_ownership(self):
        """brought_skin reads real CollectableManager attributes."""
        from types import SimpleNamespace

        from scripts.settings import settings
        from scripts.weapons.armory import brought_skin

        old_skin = settings.selected_skin
        try:
            # Skin index 1 -> SKIN_DEFS[1].attr ("red_ninja")
            settings.selected_skin = 1
            assert brought_skin(SimpleNamespace(red_ninja=0)) == 0
            assert brought_skin(SimpleNamespace(red_ninja=1)) == 1
        finally:
            settings.selected_skin = old_skin

    def test_server_gears_and_snapshot_codec_roundtrip(self):
        """Lucky Charm, Shield, Moon Boots, Coin Magnet work server-side and survive snapshot/delta/codec."""
        from scripts.constants import SHIELD_REARM_FRAMES
        from scripts.network.codec import decode_packet, encode_packet
        from scripts.network.delta import apply_delta, compute_delta
        from scripts.network.headless_game import HeadlessGame
        from scripts.network.messages import Message
        from scripts.snapshot import SnapshotService

        from scripts.weapons.armory import Armory

        hg = HeadlessGame(level=0)
        p_charm = hg.add_player(1, armory=Armory({"Lucky Charm": 1}, "Default", "Lucky Charm"), skin=2)
        p_shield = hg.add_player(2, skin=3)
        p_boots = hg.add_player(3, skin=4)
        p_magnet = hg.add_player(4, skin=5)
        # The others found theirs in Item Blocks
        p_shield.grant_run_gear("Shield")
        p_boots.grant_run_gear("Moon Boots")
        p_magnet.grant_run_gear("Coin Magnet")

        # A worn Lucky Charm grants +1 starting life
        assert p_charm.lives == HeadlessGame.MP_START_LIVES + 1
        assert p_shield.lives == HeadlessGame.MP_START_LIVES

        # Shield absorbs hit, decrements charge, and re-arms after SHIELD_REARM_FRAMES
        assert p_shield.shield_ready is True
        assert p_shield.run_shield == 1
        assert p_shield.take_hit("spikes") is True
        assert p_shield.lives == HeadlessGame.MP_START_LIVES
        assert p_shield.run_shield == 0
        assert p_shield.shield_ready is False
        assert p_shield.shield_rearm == SHIELD_REARM_FRAMES

        # Moon Boots enables midair double jump
        p_boots.air_time = 10
        p_boots.jumps = 0
        p_boots.air_jumps = 1
        assert p_boots.jump() is True
        assert p_boots.air_jumps == 0

        # Coin Magnet pulls a nearby coin closer
        coin_rect = pygame.Rect(int(p_magnet.pos[0]) + 30, int(p_magnet.pos[1]), 16, 16)
        hg.collectables = {0: {"kind": "coin", "rect": coin_rect}}
        before_x = coin_rect.x
        hg.simulate_tick()
        assert coin_rect.x < before_x

        # Snapshot -> binary codec -> delta roundtrip preserves skin, gear, and gear timers
        snap1 = SnapshotService.capture(hg, include_rng=False, network=True)
        msg = Message(
            type="snapshot",
            payload={"tick": snap1.tick, "is_delta": False, "data": SnapshotService.serialize(snap1)},
        )
        raw = encode_packet(1, 0, 0, 1.0, msg)
        decoded = decode_packet(raw)
        assert decoded is not None
        snap_rt = SnapshotService.deserialize(decoded[4].payload["data"])
        by_id = {p.id: p for p in snap_rt.players}
        assert by_id[1].gear == "Lucky Charm" and by_id[1].skin == 2
        assert by_id[2].gear == "None" and by_id[2].shield_charges == 0  # the one charge is spent
        assert by_id[3].gear == "Moon Boots" and by_id[3].air_jumps == 0
        assert by_id[4].gear == "Coin Magnet" and by_id[4].skin == 5

        p_boots.air_jumps = 1
        snap2 = SnapshotService.capture(hg, include_rng=False, network=True)
        rebuilt = apply_delta(snap1, compute_delta(snap1, snap2))
        assert {p.id: p for p in rebuilt.players}[3].air_jumps == 1

    def test_mp_player_renders_skin_and_all_gears(self):
        """MPPlayer renders non-default skin, all 4 gears, and stays visible while dashing."""
        from game import Game
        from scripts.multiplayer_state import MPPlayer

        g = Game(fullscreen=False)
        surf = pygame.Surface((160, 120), pygame.SRCALPHA)
        for skin_idx, gear_name in ((1, "Shield"), (2, "Moon Boots"), (3, "Coin Magnet"), (4, "Lucky Charm")):
            p = MPPlayer(g, [60.0, 60.0], (8, 15), 1, lives=3, respawn_pos=[60.0, 60.0])
            p.set_skin(skin_idx)
            p.run_gear = gear_name
            p.run_shield = 3
            p.shield_ready = True
            p.air_jumps = 1
            p.dashing = 55  # active dash must still render
            surf.fill((0, 0, 0, 0))
            p.render(surf, offset=(0, 0))
            # Verify non-empty pixels were drawn
            assert surf.get_bounding_rect().width > 0
            assert p.skin == skin_idx
            assert p._owned_gear() == gear_name

    def test_popups_still_fade_out_after_hit_and_respawn(self):
        """Regression: Player.take_hit() sets game.hitstop; MultiplayerGameState must clear it
        so world popups (RESPAWN, +$1, BLOCKED) keep updating and fading out."""
        from unittest.mock import MagicMock

        from game import Game
        from scripts.multiplayer_state import MPPlayer, MultiplayerGameState
        from scripts.renderer import Renderer
        from scripts.world_feedback import DEFAULT_LIFE, GOLD

        g = Game(fullscreen=False)
        state = MultiplayerGameState()
        state._game = g
        state._connected = True
        state._level_loaded = True
        state._phase = "playing"
        state._my_player_id = 1
        state._client = MagicMock()
        state._client.drain_new_snapshots.return_value = []
        state._client.server_tick = 10
        state._client.newest_snapshot_arrival = 0.0
        state._client.rtt = 0.01

        p = MPPlayer(g, [60.0, 60.0], (8, 15), 1, lives=3, respawn_pos=[60.0, 60.0])
        g.players = [p]
        g.player = p

        # Simulate a hit setting hitstop (as Player.take_hit does on spikes/enemy contact)
        assert p.take_hit("spikes") is True
        assert g.hitstop > 0

        # Spawn a popup (e.g. RESPAWN or +$1)
        g.popups.spawn("RESPAWN", (60.0, 50.0), GOLD, life=DEFAULT_LIFE)
        assert len(g.popups.items) == 1

        # After one MP update, hitstop must be cleared and renderer updates popups to expiration
        state.update(1 / 60)
        assert g.hitstop == 0

        renderer = Renderer(show_perf=False)
        surf = pygame.Surface((640, 360))
        for _ in range(DEFAULT_LIFE + 2):
            renderer.render(g, surf)
        assert len(g.popups.items) == 0


class TestSpeedAndRobustnessUpgrades:
    """Tests for lossless compact pair codec, O(1) reconciliation, wall-grace replay,
    teleport-safe interpolation, burst-loss recovery, and transport hardening."""

    def test_codec_lossless_fixed_point_pairs_and_exact_float64(self):
        from scripts.network.codec import _T_PAIR_DEC16, _T_PAIR_DEC32, _T_PAIR_F64, _encode_value

        small_tenth = [123.4, -56.7]
        large_tenth = [3821.5, 177.0]
        arbitrary_f64 = [78.0, 177.29999999999998]

        b1 = bytearray()
        _encode_value(small_tenth, b1)
        assert b1[0] == _T_PAIR_DEC16 and len(b1) == 5

        b2 = bytearray()
        _encode_value(large_tenth, b2)
        assert b2[0] == _T_PAIR_DEC32 and len(b2) == 9

        b3 = bytearray()
        _encode_value(arbitrary_f64, b3)
        assert b3[0] == _T_PAIR_F64 and len(b3) == 17

        msg = Message("snapshot", {"a": small_tenth, "b": large_tenth, "c": arbitrary_f64})
        raw = encode_packet(1, 0, 0, 1.0, msg)
        decoded = decode_packet(raw)
        assert decoded is not None
        assert decoded[4].payload["a"] == small_tenth
        assert decoded[4].payload["b"] == large_tenth
        assert decoded[4].payload["c"] == arbitrary_f64

    @pytest.mark.parametrize(
        "pair, size",
        [
            ([0, 0], 5),
            ([3, 120], 5),
            ([-32768, 32767], 5),
            ([3, 32768], 9),  # past int16: a plain list
            ([-32769, 2**40], 16),
            ([2**70, 1], None),
        ],
    )
    def test_codec_keeps_integer_pairs_integers(self, pair, size):
        from scripts.network.codec import _encode_value

        buf = bytearray()
        _encode_value(pair, buf)
        assert size is None or len(buf) == size

        decoded = decode_packet(encode_packet(1, 0, 0, 1.0, Message("snapshot", {"pair": pair, "nested": [[pair]]})))
        assert decoded is not None
        for got in (decoded[4].payload["pair"], decoded[4].payload["nested"][0][0]):
            assert got == pair and [type(n) for n in got] == [int, int]

    def test_o1_reconciliation_fast_path_and_mismatch_fallback(self):
        from game import Game
        from scripts.multiplayer_state import MPPlayer, MultiplayerGameState

        g = Game(fullscreen=False)
        g.level = 0
        g.load_level(0)
        g.predicting = True
        g.replaying = False
        hg = HeadlessGame(level=0, countdown_ticks=0)
        p_srv = hg.add_player(1, name="Host")
        p_cli = MPPlayer(g, list(p_srv.pos), (8, 15), 1, lives=3, respawn_pos=list(p_srv.pos))
        g.players = [p_cli]
        g.player = p_cli

        state = MultiplayerGameState()
        state._game = g
        state._my_player_id = 1
        state._phase = "playing"

        class _FakeClient:
            local_tick = 0
            input_ack_tick = 0

            def __init__(self):
                self.hist = {}

            def get_unacknowledged_inputs(self):
                return {t: v for t, v in self.hist.items() if t > self.input_ack_tick}

        cli = _FakeClient()
        state._client = cli

        snaps = []
        for f in range(1, 30):
            cli.local_tick = f
            if len(snaps) >= 4:
                ack, snap = snaps.pop(0)
                cli.input_ack_tick = ack
                g.hazards.sync_clock(snap.hazard_clock)
                state._reconcile_local_player(p_cli, snap.players[0], hazard_clock=snap.hazard_clock)
            cli.hist[f] = ((False, True), [])
            state._predict_local((False, True), [])
            hg._pending_steps[1] = [((1, 0), [])]
            hg.simulate_tick()
            snaps.append((f, SnapshotService.capture(hg, include_rng=False, network=True)))

        # Perfect prediction hit the O(1) fast path on every snapshot (0 replayed ticks!)
        assert state._stats["replayed_ticks"] == 0

        # Inject a server-authoritative position divergence -> must fall back to full replay
        ack, snap = snaps.pop(0)
        cli.input_ack_tick = ack
        snap.players[0].pos[0] -= 12.0
        g.hazards.sync_clock(snap.hazard_clock)
        state._reconcile_local_player(p_cli, snap.players[0], hazard_clock=snap.hazard_clock)
        assert state._stats["replayed_ticks"] > 0

    def test_reconciliation_preserves_wall_jump_grace_on_replay(self):
        from game import Game
        from scripts.multiplayer_state import MPPlayer, MultiplayerGameState

        g = Game(fullscreen=False)
        g.level = 0
        g.load_level(0)
        g.predicting = True
        g.replaying = False
        p = MPPlayer(g, [100.0, 100.0], (8, 15), 1, lives=3, respawn_pos=[100.0, 100.0])
        p.air_time = 10
        p.jumps = 0
        p.wall_slide = False
        g.players = [p]
        g.player = p

        state = MultiplayerGameState()
        state._game = g
        state._my_player_id = 1
        state._phase = "playing"

        class _FakeClient:
            local_tick = 11
            input_ack_tick = 10

            def get_unacknowledged_inputs(self):
                return {11: ((False, False), ["jump"])}

        state._client = _FakeClient()
        # Simulate saved wall-jump grace state at ack tick 10 (just left a left wall)
        state._input_buffer.wall_grace = 4
        state._input_buffer.wall_grace_dir = -1
        state._predicted_states[10] = state._capture_predicted_state(p, state._input_buffer)

        # Force replay via a slight x mismatch at ack tick 10; tick 11 jump must still wall-jump!
        snap = EntitySnapshot(
            type="player",
            id=1,
            pos=[101.0, 100.0],
            velocity=[0.0, 1.0],
            flip=False,
            action="jump",
            lives=3,
            air_time=10,
            jumps=0,
            wall_slide=False,
        )
        state._reconcile_local_player(p, snap, hazard_clock=0)
        # Wall-jump kicks velocity up (negative y) and away from the left wall (positive x)
        assert p.velocity[1] < 0.0
        assert p.velocity[0] > 0.0

    def test_remote_interpolation_snaps_on_respawn_and_clamps_dead_reckoning(self):
        from unittest.mock import MagicMock

        from scripts.multiplayer_state import MultiplayerGameState

        state = MultiplayerGameState()
        buf = SnapshotBuffer(max_size=10, allow_reorder=True)
        buf.push(10, EntitySnapshot("player", 2, [400.0, 200.0], [2.0, 0.0], False, "run", lives=3))
        buf.push(11, EntitySnapshot("player", 2, [50.0, 100.0], [0.0, 0.0], False, "idle", lives=2))

        entity = MagicMock()
        entity.pos = [400.0, 200.0]
        entity.velocity = [2.0, 0.0]
        entity.action = "run"

        # Midpoint between pre-respawn and post-respawn must snap, not lerp to x=225
        state._interp_tick = 10.6
        state._interpolate_onto(entity, buf)
        assert entity.pos == [50.0, 100.0]

        # Starvation dead-reckoning past a respawn must NOT fling entity to negative infinity
        state._interp_tick = 13.0
        state._interpolate_onto(entity, buf)
        assert entity.pos == [50.0, 100.0]

    def test_burst_loss_recovery_and_adaptive_catchup(self):
        from scripts.network.game_client import INPUT_REDUNDANCY

        assert INPUT_REDUNDANCY >= 16
        cs = ClientState(player_id=1, player_name="Friend", address=("127.0.0.1", 5000))
        cs.receive_input(1, [False, True], [], arrival=1.0)
        cs.take_steps()

        # Drop 12 consecutive packets (ticks 2..13); tick 14 arrives with 13 ticks of history
        history = [[False, True] for _ in range(12)]
        cs.receive_input(14, [False, True], [[1, "jump", 6]], arrival=1.22, history=history)
        assert cs.tick_counts["filled"] == 0
        # History-recovered ticks carry arrival=0.0 so RTT is not distorted by packet loss
        assert cs.input_queue[6][1] == 0.0
        assert cs.input_queue[14][1] == 1.22

        # Large backlog (13 > 10) catches up at 4 steps/tick instead of 2
        steps = cs.take_steps()
        assert len(steps) == 4
        # Drain remaining ticks and verify action fired on exact tick 6 with zero filled holes
        all_steps = list(steps)
        while cs.input_queue:
            all_steps.extend(cs.take_steps())
        assert [t for t, _, _ in all_steps] == list(range(2, 15))
        assert next(acts for t, _, acts in all_steps if t == 6) == ["jump"]
        assert cs.tick_counts["filled"] == 0

    def test_server_ignores_malformed_input_and_client_ignores_stray_sender(self):
        from unittest.mock import MagicMock

        from scripts.network.game_client import GameClient
        from scripts.network.game_server import GameServer

        server = GameServer.__new__(GameServer)
        server.clients = MagicMock()
        cs = ClientState(player_id=1, player_name="P1", address=("127.0.0.1", 5000))
        server.clients.get_client.return_value = cs
        server.transport = MagicMock()
        server.transport.last_arrival = 1.0
        server.netstats = MagicMock()
        server.game = None

        # Malformed payloads (bool tick, negative tick, wrong move len, bad actions container) are rejected
        for bad in (
            {"tick": True, "move": [False, False]},
            {"tick": -5, "move": [False, False]},
            {"tick": 1, "move": [False]},
            {"tick": 1, "move": [False, False], "actions": "bad"},
        ):
            server._handle_input(bad, ("127.0.0.1", 5000))
        assert cs.last_processed_tick is None

        # Valid move with a malformed action entry drops the bad action without crashing
        server._handle_input({"tick": 1, "move": [False, False], "actions": [[True, "jump"]]}, ("127.0.0.1", 5000))
        assert cs.queued_actions == {}
        assert cs.late_actions == []

        # GameClient ignores packets from non-server addresses
        mock_transport = MagicMock()
        mock_transport.receive.side_effect = [
            (Message("server_shutdown", {}), ("10.0.0.99", 9999), PacketHeader()),
            None,
        ]
        client = GameClient(server_host="127.0.0.1", server_port=7777, transport=mock_transport)
        client._state = cs.state  # CONNECTED
        client._process_incoming_messages()
        assert client.is_connected  # Stray shutdown from wrong IP ignored
