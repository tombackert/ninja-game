"""Tests for multiplayer player-perceived UX sync: spatial audio, projectiles,
enemies, checkpoints, server-hit feedback, remote player visuals, and Duel RTT."""

from __future__ import annotations

import os
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pygame
import pytest

os.environ["NINJA_GAME_TESTING"] = "1"
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from game import Game
from scripts.checkpoints import HOISTED
from scripts.constants import POWERUP_LOST_FX_FRAMES, PROJECTILE_SPEED, RIFLE_PROJECTILE_SPEED
from scripts.entities import Enemy
from scripts.multiplayer_state import (
    STOMP_EXPIRE_FRAMES,
    MPPlayer,
    MultiplayerGameState,
    _predict_weapon_cooldown,
)
from scripts.network.codec import decode_packet, encode_packet
from scripts.network.delta import apply_delta, compute_delta
from scripts.network.game_client import GameClient
from scripts.network.headless_game import MODE_COOP, HeadlessGame
from scripts.network.interpolation import SnapshotBuffer
from scripts.network.messages import Message
from scripts.projectile_system import ProjectileSystem
from scripts.snapshot import EntitySnapshot, ProjectileSnapshot, SnapshotService
from scripts.weapons.armory import Armory


@pytest.fixture(autouse=True)
def init_pygame():
    pygame.init()
    yield


class _RecordingAudio:
    def __init__(self) -> None:
        self.played: list[tuple[str, float]] = []
        self.combos: list[tuple[str, str]] = []
        self.reset_groups: list[str | None] = []
        self.ducked: list[float] = []

    def play(self, name: str, loops: int = 0, volume: float = 1.0) -> None:
        self.played.append((name, volume))

    def play_combo(self, name: str, group: str | None = None, volume: float = 1.0) -> int:
        self.combos.append((name, group or name))
        return len(self.combos) - 1

    def reset_combo(self, group: str | None = None) -> None:
        self.reset_groups.append(group)

    def trigger_ducking(self, duration: float = 0.5, intensity: float = 0.3) -> None:
        self.ducked.append(intensity)

    def set_underwater(self, *args, **kwargs) -> None:
        pass

    def set_wall_slide(self, *args, **kwargs) -> None:
        pass

    def update(self) -> None:
        pass


def _make_mp_state(level: int = 0) -> tuple[MultiplayerGameState, Game, _RecordingAudio, MPPlayer]:
    g = Game(fullscreen=False, level=level)
    g.predicting = True
    g.replaying = False
    audio = _RecordingAudio()
    g.audio = audio
    local = MPPlayer(g, [100.0, 100.0], (8, 15), 1, lives=3, respawn_pos=[100.0, 100.0])
    local.armory = Armory({"Gun": 2, "Rifle": 2, "Ninja Stars": 3, "Sword": 2}, "Gun")
    g.players = [local]
    g.player = local

    st = MultiplayerGameState(player_name="Tom")
    st._game = g
    st._my_player_id = 1
    st._connected = True
    st._level_loaded = True
    st._phase = "playing"
    st._client = MagicMock()
    st._client.local_tick = 10
    st._client.input_ack_tick = 0
    st._client.server_tick = 10
    st._client.get_unacknowledged_inputs.return_value = {}
    return st, g, audio, local


class TestSpatialAudioAndCombatFeedback:
    def test_offscreen_shots_and_enemy_deaths_are_silent_while_local_kills_combo_and_shake(self):
        st, g, audio, local = _make_mp_state(0)
        near_e = Enemy(g, [130.0, 100.0], (8, 15), 10, kind="gunner")
        far_e = Enemy(g, [3000.0, 100.0], (8, 15), 11, kind="gunner")
        st._enemy_entities = {10: near_e, 11: far_e}
        st._enemy_buffers = {10: SnapshotBuffer(), 11: SnapshotBuffer()}

        # Off-screen enemy shot is silent & produces no sparks
        g.sparks.clear()
        far_shot = ProjectileSnapshot(id=50, pos=[3000.0, 100.0], velocity=3.0, timer=1, owner="enemy")
        st._apply_projectile_snapshots([far_shot])
        assert audio.played == []
        assert len(g.sparks) == 0

        # Nearby enemy shot plays shoot + spawns muzzle sparks
        near_shot = ProjectileSnapshot(id=51, pos=[140.0, 100.0], velocity=-3.0, timer=1, owner="enemy")
        st._apply_projectile_snapshots([far_shot, near_shot])
        assert any(name == "shoot" for name, _ in audio.played)
        assert len(g.sparks) > 0

        # Off-screen enemy dies -> silent, no particles/sparks wasted
        audio.played.clear()
        audio.combos.clear()
        g.sparks.clear()
        g.particles.clear()
        st._apply_enemy_snapshots(
            [EntitySnapshot("enemy", 10, [130.0, 100.0], [0.0, 0.0], False, "idle", kind="gunner")],
            server_tick=11,
        )
        assert audio.played == []
        assert audio.combos == []
        assert len(g.sparks) == 0
        assert len(g.particles) == 0

        # Local player's projectile kills nearby enemy -> kill combo + screenshake + directional shards
        g.screenshake = 0
        local_bullet = {"pos": [132.0, 105.0], "vel": [4.0, 0.0], "owner": "player", "owner_id": 1}
        st._apply_enemy_snapshots([], server_tick=12, disappeared_projs=[local_bullet])
        assert ("hit", "kill") in audio.combos
        assert g.screenshake >= 12
        assert len(g.particles) > 0

    def test_coin_pickups_use_coin_combo_locally_and_earshot_remotely(self):
        st, g, audio, local = _make_mp_state(0)
        near_coin = SimpleNamespace(pos=[105.0, 100.0])
        far_coin = SimpleNamespace(pos=[3000.0, 100.0])
        mid_coin = SimpleNamespace(pos=[350.0, 100.0])
        g.cm.coin_list = [near_coin, far_coin, mid_coin]
        st._collectable_registry = [(0, "coin", near_coin), (1, "coin", far_coin), (2, "coin", mid_coin)]

        # Local pickup -> coin combo (NOT loud "collect")
        st._apply_collected([0], local_coins_gained=1)
        assert ("coin", "coin") in audio.combos
        assert all(name != "collect" for name, _ in audio.played)

        # Far remote coin -> silent
        audio.played.clear()
        audio.combos.clear()
        st._apply_collected([0, 1], local_coins_gained=0)
        assert audio.played == []
        assert audio.combos == []

        # Mid-range remote coin -> attenuated "coin", does NOT advance local combo
        st._apply_collected([0, 1, 2], local_coins_gained=0)
        assert len(audio.combos) == 0
        assert len(audio.played) == 1
        assert audio.played[0][0] == "coin"
        assert 0.0 < audio.played[0][1] < 1.0

    def test_server_authoritative_hit_and_respawn_play_audio_sparks_shake_and_camera_snap(self):
        st, g, audio, local = _make_mp_state(0)
        local.invulnerable = 0
        g.screenshake = 0
        g.sparks.clear()

        # Server hit (e.g. enemy bullet or rival sword): invulnerable jumps 0 -> 90
        g.popups.clear()
        hit_snap = EntitySnapshot("player", 1, [96.0, 100.0], [-2.5, -2.0], False, "jump", lives=2, invulnerable=90)
        st._reconcile_local_player(local, hit_snap)
        assert any(name == "hurt" for name, _ in audio.played)
        assert "kill" in audio.reset_groups
        assert g.screenshake >= 16
        assert len(g.sparks) > 0
        # Non-fatal hit with knockback must NOT falsely display RESPAWN
        assert all(p.text != "RESPAWN" for p in g.popups.items)

        # Already-predicted hit (invulnerable already 89) must NOT double-trigger hit sound
        audio.played.clear()
        local.invulnerable = 89
        st._reconcile_local_player(local, hit_snap)
        assert not any(name == "hurt" for name, _ in audio.played)

    def test_server_hit_feedback_plays_once_with_many_unacked_ticks(self):
        st, g, audio, local = _make_mp_state(0)
        local.invulnerable = 0
        unacked = 8  # local prediction runs this far ahead (~100 ms ping + input buffer)
        ack = 100
        for i in range(6):
            st._client.input_ack_tick = ack + i
            st._client.local_tick = ack + i + unacked + 1
            st._client.get_unacknowledged_inputs.return_value = {
                t: ((False, False), []) for t in range(ack + i + 1, ack + i + 1 + unacked)
            }
            # Slightly different server x every time: never the zero-replay fast path
            snap = EntitySnapshot(
                "player", 1, [96.0 - i * 0.5, 100.0], [-1.0, 0.0], False, "idle", lives=2, invulnerable=90 - i
            )
            st._reconcile_local_player(local, snap)
            local.invulnerable -= 1  # one predicted frame passes
        assert sum(1 for name, _ in audio.played if name == "hurt") == 1

        # Far respawn -> death sound, audio ducking, shake, and camera snap
        audio.played.clear()
        audio.ducked.clear()
        local.pos = [600.0, 100.0]
        local.lives = 2
        g.scroll = [400.0, 0.0]
        respawn_snap = EntitySnapshot("player", 1, [50.0, 100.0], [0.0, 0.0], False, "idle", lives=1)
        st._reconcile_local_player(local, respawn_snap)
        assert any(name == "death" for name, _ in audio.played)
        assert audio.ducked
        # Camera snapped immediately to respawn area instead of lingering near x=400
        assert abs(g.scroll[0] - (50.0 + 4 - g.view_w / 2)) < 2.0

    def test_checkpoint_hoists_and_celebrates_in_multiplayer_prediction(self):
        st, g, audio, local = _make_mp_state(0)
        cp_tile = {"type": "checkpoint", "variant": 0, "pos": [100, 90]}
        from scripts.checkpoints import Checkpoint

        cp = Checkpoint(tile=cp_tile, rect=pygame.Rect(96, 90, 16, 32), respawn=(100, 106))
        g.checkpoints = [cp]
        g.popups.clear()
        g.sparks.clear()

        st._predict_local((False, False), [])
        assert cp_tile["variant"] == HOISTED
        assert any(name == "checkpoint" for name, _ in audio.played)
        assert len(g.sparks) >= 12
        assert any(p.text == "CHECKPOINT!" for p in g.popups.items)


class TestProjectileSyncAndPrediction:
    def test_predicted_local_shot_upgrade_cooldown_and_smooth_server_handoff(self):
        st, g, audio, local = _make_mp_state(0)
        local.grant_run_weapon("Rifle", charges=5)
        local.shoot_cooldown = 0
        # Rifle Lv 2 cooldown is 20 (not Lv 1's 28)
        assert _predict_weapon_cooldown(local, "Rifle") == 20

        st._predict_shoot(local)
        assert local.shoot_cooldown == 20
        assert len(st._predicted_projectiles) == 1
        assert st._predicted_projectiles[0]["vel"][0] == pytest.approx(RIFLE_PROJECTILE_SPEED)

        # Advance cosmetic bullet 2 frames before server snapshot arrives
        st._extrapolate_projectiles()
        st._extrapolate_projectiles()
        pred_x = st._predicted_projectiles[0]["pos"][0]

        # Authoritative server bullet arrives slightly behind predicted pos -> smooth handoff offset
        srv_x = pred_x - 10.0
        srv_proj = ProjectileSnapshot(
            id=99,
            pos=[srv_x, float(local.rect().centery)],
            velocity=RIFLE_PROJECTILE_SPEED,
            timer=1,
            owner="player",
            owner_id=1,
            kind="bullet",
        )
        st._apply_projectile_snapshots([srv_proj])
        assert len(st._predicted_projectiles) == 0
        assert 99 in st._proj_visual_offsets
        assert st._proj_visual_offsets[99][0] == pytest.approx(10.0)
        # Visual offset decays smoothly toward 0 on extrapolation, by at most half the shot's speed
        st._extrapolate_projectiles()
        assert st._proj_visual_offsets[99][0] == pytest.approx(10.0 - RIFLE_PROJECTILE_SPEED / 2)

    def test_high_ping_rifle_handoff_neither_jumps_nor_flies_backwards(self):
        st, g, _audio, _local = _make_mp_state(0)
        g.tilemap.solid_check = lambda pos: False
        pred = {
            "id": -1,
            "pos": [100.0, 100.0],
            "vel": [RIFLE_PROJECTILE_SPEED, 0.0],
            "age": 0,
            "owner": "player",
            "owner_id": 1,
            "gravity": 0.0,
            "kind": "bullet",
            "predicted": True,
            "ttl": 24,
        }
        st._predicted_projectiles.append(pred)
        g.projectiles._projectiles = [pred]
        lead = 8  # ticks the server shot trails the cosmetic one (~130 ms ping)
        for _ in range(lead):
            st._extrapolate_projectiles()
        shown = [pred["pos"][0]]
        srv = ProjectileSnapshot(
            id=99,
            pos=[pred["pos"][0] - lead * RIFLE_PROJECTILE_SPEED, 100.0],
            velocity=RIFLE_PROJECTILE_SPEED,
            timer=1,
            owner="player",
            owner_id=1,
            kind="bullet",
        )
        st._apply_projectile_snapshots([srv])

        def visual_x() -> float:
            p = g.projectiles._projectiles[0]
            return p["pos"][0] + (p.get("visual_offset") or [0.0, 0.0])[0]

        shown.append(visual_x())
        for _ in range(20):
            st._extrapolate_projectiles()
            shown.append(visual_x())
        assert shown[1] == pytest.approx(shown[0])  # no jump at the handoff
        assert all(b > a for a, b in zip(shown[1:], shown[2:]))  # always flies forward

    def test_extrapolate_projectiles_respects_water_drag_star_age_and_solid_walls(self):
        st, g, _audio, _local = _make_mp_state(0)
        # Put water at tile (10, 10) -> pixel (160..176, 160..176) and a solid wall at (20, 10)
        g.tilemap.water = {(10, 10): 0}
        g.tilemap.solid_check = lambda pos: pos[0] >= 320.0
        g.projectiles._projectiles = [
            {
                "id": 1,
                "pos": [164.0, 164.0],
                "vel": [PROJECTILE_SPEED, 0.0],
                "age": 3,
                "owner": "player",
                "owner_id": 1,
                "gravity": 0.2,
                "kind": "star",
            },
            {
                "id": 2,
                "pos": [319.0, 100.0],
                "vel": [4.0, 0.0],
                "age": 5,
                "owner": "enemy",
                "owner_id": None,
                "gravity": 0.0,
                "kind": "bullet",
            },
        ]
        g.sparks.clear()
        st._extrapolate_projectiles()
        # Bullet 2 hit wall at x=323 -> removed immediately with sparks and tracked to avoid double-spark
        assert [p["id"] for p in g.projectiles._projectiles] == [1]
        assert 2 in st._wall_sparked_proj_ids
        assert len(g.sparks) > 0
        # Star 1 in water moved at 0.65x speed, 0.5x gravity, and incremented age so spin keeps animating
        star = g.projectiles._projectiles[0]
        assert star["pos"][0] == pytest.approx(164.0 + PROJECTILE_SPEED * 0.65)
        assert star["vel"][1] == pytest.approx(0.1)
        assert star["age"] == 4

    def test_client_ends_a_bullet_where_the_server_does(self):
        st, g, _audio, _local = _make_mp_state(0)
        g.tilemap.tilemap = {}  # open air
        server = ProjectileSystem(g)
        shot = server.spawn(140.0, 100.0, 2.2, "enemy", max_range=264.0)
        for _ in range(40):
            server.update(g.tilemap, [], [])
        snap = ProjectileSnapshot(
            id=shot["id"],
            pos=list(shot["pos"]),
            velocity=shot["vel"][0],
            timer=shot["age"],
            owner="enemy",
            max_range=shot["max_range"],
            traveled=shot["traveled"],
        )
        st._apply_projectile_snapshots([snap])
        while len(server):  # no further snapshot arrives
            assert [p["pos"] for p in g.projectiles] == [pytest.approx(shot["pos"])]
            server.update(g.tilemap, [], [])
            st._extrapolate_projectiles()
        assert len(g.projectiles) == 0
        assert shot["id"] in st._wall_sparked_proj_ids  # its end is not shown twice

    def test_sword_reflection_emits_parry_popup_and_sparks(self):
        st, g, audio, _local = _make_mp_state(0)
        p_enemy = ProjectileSnapshot(id=77, pos=[120.0, 100.0], velocity=-3.0, timer=5, owner="enemy")
        st._apply_projectile_snapshots([p_enemy], fresh=True)
        g.sparks.clear()
        g.popups.clear()
        audio.played.clear()

        p_reflected = ProjectileSnapshot(id=77, pos=[124.0, 100.0], velocity=4.2, timer=0, owner="player", owner_id=1)
        st._apply_projectile_snapshots([p_reflected])
        assert any(p.text == "PARRY!" for p in g.popups.items)
        assert any(name == "blade" for name, _ in audio.played)
        assert len(g.sparks) > 0

    @pytest.mark.parametrize("viewer", [1, 2], ids=["the player who parries", "another player"])
    def test_a_parried_bullet_changes_sides_on_every_client(self, viewer):
        server = HeadlessGame(level=0, mode=MODE_COOP)
        server.enemies = []
        ninja = server.add_player(1, armory=Armory({"Sword": 2}, "Sword"))
        server.add_player(2)
        ninja.grant_run_weapon("Sword")
        ninja.shoot_cooldown = 0
        ninja.flip = False
        cx, cy = ninja.rect().center
        server.projectiles.spawn(cx + 12.0, cy, -3.0, "enemy", max_range=264.0)
        before = SnapshotService.capture(server)
        assert server.player_shoot(ninja)
        after = SnapshotService.capture(server)

        message = Message("snapshot", {"data": compute_delta(before, after)})
        decoded = decode_packet(encode_packet(1, 0, 0, 0.0, message))
        assert decoded is not None
        received = apply_delta(before, decoded[4].payload["data"])
        assert received.projectiles == after.projectiles

        st, g, _audio, local = _make_mp_state(0)
        st._my_player_id = local.id = viewer
        local.pos = list(ninja.pos)
        st._apply_projectile_snapshots(before.projectiles, fresh=True)
        g.sparks.clear()
        g.popups.clear()
        st._apply_projectile_snapshots(received.projectiles)
        assert [(p["owner"], p["owner_id"]) for p in g.projectiles] == [("player", 1)]
        assert [p.text for p in g.popups.items] == ["PARRY!"]
        assert len(g.sparks) > 0


class TestEnemyAndRemotePlayerSync:
    def test_predicting_skips_stale_enemy_contact_damage_and_clears_unconfirmed_stomp(self):
        st, g, audio, local = _make_mp_state(0)
        chaser = Enemy(g, list(local.pos), (8, 15), 42, kind="chaser")
        g.enemies = [chaser]
        st._enemy_entities = {42: chaser}
        st._enemy_buffers = {42: SnapshotBuffer()}
        # While predicting=True, stale interpolated enemy does NOT inflict phantom contact damage
        assert local.touch_damage() is None

        # Mark enemy stomped on frame 10; if server keeps it alive past STOMP_EXPIRE_FRAMES, clear flag
        chaser.stomped = True
        st._local_stomped_enemies[42] = 10
        st._frame = 10 + STOMP_EXPIRE_FRAMES
        st._apply_enemy_snapshots(
            [EntitySnapshot("enemy", 42, list(local.pos), [0.0, 0.0], False, "run", kind="chaser")],
            server_tick=25,
        )
        assert chaser.stomped is False
        assert 42 not in st._local_stomped_enemies

    def test_replay_across_a_predicted_stomp_keeps_the_bounce(self):
        st, g, _audio, local = _make_mp_state(0)
        g.hazards = None
        local.pos = [100.0, -400.0]  # open air above the level
        local.velocity = [0.0, 2.0]
        enemy = Enemy(g, [100.0, -370.0], (8, 15), 42, kind="gunner")
        g.enemies = [enemy]
        tick = 50
        st._client.local_tick = tick
        states = {}
        stomp_tick = None
        for _ in range(20):
            st._predict_local((False, False), [])
            states[tick] = EntitySnapshot(
                "player",
                1,
                list(local.pos),
                list(local.velocity),
                local.flip,
                local.action,
                lives=local.lives,
                air_time=local.air_time,
                jumps=local.jumps,
                breath=local.breath,
            )
            if stomp_tick is None and getattr(enemy, "stomped", False):
                stomp_tick = tick
            tick += 1
            st._client.local_tick = tick
        assert stomp_tick is not None
        predicted_y = local.pos[1]

        # The server's state 3 ticks before the stomp differs a hair -> full replay across the stomp
        ack = stomp_tick - 3
        srv = states[ack]
        srv.pos[0] += 0.3
        st._client.input_ack_tick = ack
        st._client.get_unacknowledged_inputs.return_value = {t: ((False, False), []) for t in range(ack + 1, tick)}
        st._reconcile_local_player(local, srv)
        assert local.pos[1] == pytest.approx(predicted_y)
        assert g.enemies == [enemy]  # the real enemies are back after the replay

    def test_remote_player_visual_timers_time_aligned_interpolation_and_pvp_hit_fx(self):
        st, g, audio, _local = _make_mp_state(0)
        remote = MPPlayer(g, [140.0, 100.0], (8, 15), 2, lives=3, respawn_pos=[140.0, 100.0])
        remote.powerup_lost_fx = POWERUP_LOST_FX_FRAMES
        remote.advance_fx()
        assert remote.powerup_lost_fx == POWERUP_LOST_FX_FRAMES - 1

        # Push 2 snapshots into remote buffer and verify visual states align to _interp_tick
        buf = SnapshotBuffer(max_size=20, allow_reorder=True)
        buf.push(
            10,
            EntitySnapshot(
                "player",
                2,
                [140.0, 100.0],
                [1.0, 0.0],
                False,
                "roll",
                lives=2,
                breath=180,
                air_time=12,
                wall_slide=False,
                dashing=55,
                invulnerable=60,
                grapple_point=[200.0, 90.0],
                grapple_frames=4,
            ),
        )
        buf.push(
            12,
            EntitySnapshot(
                "player",
                2,
                [144.0, 100.0],
                [1.0, 0.0],
                False,
                "run",
                lives=2,
                breath=200,
                air_time=0,
                wall_slide=False,
                dashing=0,
                invulnerable=58,
                grapple_point=None,
                grapple_frames=0,
            ),
        )
        st._interp_tick = 11.0
        st._interpolate_onto(remote, buf)
        assert remote.lives == 2
        assert remote.breath == 180
        assert remote.air_time == 12
        assert remote.rolling is True
        assert remote.dashing == 55
        assert remote.grapple_point == [200.0, 90.0]
        # Invulnerable ticks down smoothly with elapsed ticks (60 - 1 = 59)
        assert remote.invulnerable == 59

        # Remote PvP hit feedback: invulnerable jump plays hit sound & spawns sparks
        g.sparks.clear()
        audio.played.clear()
        hit_p_snap = EntitySnapshot("player", 2, [144.0, 100.0], [0.0, 0.0], False, "idle", lives=2, invulnerable=90)
        st._remote_player_feedback(remote, hit_p_snap, (0, 0, 1, False), shield_broke=False, fired=False)
        assert any(name == "hit" for name, _ in audio.played)
        assert len(g.sparks) > 0

    def test_duel_client_ignores_stale_reordered_tick_and_tracks_rtt(self):
        client = GameClient(server_host="127.0.0.1", server_port=7777, transport=MagicMock())
        client._player_id = 1
        client._connect_started = time.perf_counter()
        sent_t = time.time() - 0.030
        client._input_sent_at[5] = sent_t
        client.transport.last_arrival = sent_t + 0.030

        client._handle_duel_state({"tick": 10, "arena": 0, "acks": {"1": 5}, "holds": {"1": 2.0}})
        assert client.server_tick == 10
        assert 0.020 <= client.rtt <= 0.040
        # Drain duel_states as DuelNetGameState does, then deliver a stale reordered tick 8
        client.duel_states.clear()
        client._handle_duel_state({"tick": 8, "arena": 0})
        assert client.server_tick == 10
        assert client.duel_states == []
