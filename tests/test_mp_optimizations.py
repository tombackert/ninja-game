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
        g.add_player(1, weapon="Gun", name="Host", skin=1)
        g.add_player(2, weapon="Rifle", name="Friend", skin=2)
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
        for i in range(4):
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
        monkeypatch.setattr(pygame.mouse, "get_pressed", lambda: (True, False, True))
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

    def test_brought_skin_and_gear_check_real_ownership(self):
        """brought_skin and brought_gear read real CollectableManager attributes."""
        from types import SimpleNamespace

        from scripts.collectableManager import CollectableManager
        from scripts.settings import settings
        from scripts.weapons.loadout import brought_gear, brought_skin

        old_skin = settings.selected_skin
        old_gear = settings.selected_gear
        try:
            # Skin index 1 -> SKIN_DEFS[1].attr ("red_ninja")
            settings.selected_skin = 1
            cm_empty = SimpleNamespace(red_ninja=0, moon_boots=0, shield=0)
            cm_owned = SimpleNamespace(red_ninja=1, moon_boots=1, shield=3)
            assert brought_skin(cm_empty) == 0
            assert brought_skin(cm_owned) == 1

            # Gear "Moon Boots"
            settings.selected_gear = CollectableManager.GEAR.index("Moon Boots")
            assert brought_gear(cm_empty) == "None"
            assert brought_gear(cm_owned) == "Moon Boots"

            # Gear "Shield"
            settings.selected_gear = CollectableManager.GEAR.index("Shield")
            assert brought_gear(cm_empty) == "None"
            assert brought_gear(cm_owned) == "Shield"
        finally:
            settings.selected_skin = old_skin
            settings.selected_gear = old_gear

    def test_server_gears_and_snapshot_codec_roundtrip(self):
        """Lucky Charm, Shield, Moon Boots, Coin Magnet work server-side and survive snapshot/delta/codec."""
        from scripts.constants import SHIELD_REARM_FRAMES
        from scripts.network.codec import decode_packet, encode_packet
        from scripts.network.delta import apply_delta, compute_delta
        from scripts.network.headless_game import HeadlessGame
        from scripts.network.messages import Message
        from scripts.snapshot import SnapshotService

        hg = HeadlessGame(level=0)
        p_charm = hg.add_player(1, gear="Lucky Charm", skin=2)
        p_shield = hg.add_player(2, gear="Shield", skin=3)
        p_boots = hg.add_player(3, gear="Moon Boots", skin=4)
        p_magnet = hg.add_player(4, gear="Coin Magnet", skin=5)

        # Lucky Charm grants +1 starting life
        assert p_charm.lives == HeadlessGame.MP_START_LIVES + 1
        assert p_shield.lives == HeadlessGame.MP_START_LIVES

        # Shield absorbs hit, decrements charge, and re-arms after SHIELD_REARM_FRAMES
        assert p_shield.shield_ready is True
        assert p_shield.mp_shield == HeadlessGame.MP_START_SHIELD
        assert p_shield.take_hit("spikes") is True
        assert p_shield.lives == HeadlessGame.MP_START_LIVES
        assert p_shield.mp_shield == HeadlessGame.MP_START_SHIELD - 1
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
        assert by_id[2].gear == "Shield" and by_id[2].shield_charges == HeadlessGame.MP_START_SHIELD - 1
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
            p.set_gear(gear_name)
            p.mp_shield = 3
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
