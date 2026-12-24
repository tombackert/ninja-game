"""Multiplayer Game State (MP-07/MP-08).

Client-side state for multiplayer gameplay. Connects to a dedicated server,
sends inputs, receives snapshots, and renders the full game world:

- Local player: client-side prediction with rewind+replay reconciliation.
  Every authoritative snapshot rewinds the local player to server state and
  re-applies all inputs the server has not acknowledged yet.
- Remote players & enemies: interpolated on a smooth per-frame clock that
  trails the server by INTERP_DELAY ticks (snapshots arrive at ~20 Hz, the
  interpolation clock advances at 60 Hz for fluid motion).
- Projectiles: authoritative from snapshots, extrapolated linearly between
  snapshots.
- Collectables: removed by stable ID as the server reports pickups.
- Coins: the server counts what each player earns in the session
  (``mp_coins``); the client adds it to its own saved wallet, the one the
  campaign uses, and saves it on every level change and on leaving.
- Weapons and gear: as in the campaign, from the Mystery Item Blocks (run
  powerups, lost on hit). Each block opens once per round for everybody;
  its opener rolls from their own drop pool (their Armory,
  scripts/weapons/armory.py). Snapshots tell what each holds, which blocks
  are open and what waits for the own player. The grapple
  hook is predicted (it moves the own ninja), the other weapons only give
  local feedback — the server fires them.
- Co-op bubble (scripts/bubble.py): the server alone moves a fallen player's
  bubble, so the own one is not predicted but interpolated like a remote player.
"""

from __future__ import annotations

import math
import os
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pygame

from scripts import bindings, bubble
from scripts.constants import (
    AIR_TIME_FATAL,
    DASH_MIN_ACTIVE_ABS,
    DASH_SPEED,
    GUN_COOLDOWN_FRAMES,
    MAGNET_PULL_SPEED,
    MAGNET_RADIUS,
    POWERUP_LOST_FX_FRAMES,
    PROJECTILE_LIFETIME_FRAMES,
    PROJECTILE_SPEED,
    RIFLE_COOLDOWN_FRAMES,
    RIFLE_PROJECTILE_SPEED,
    SAVE_DEFAULT_LIVES,
    STAR_COOLDOWN_FRAMES,
    STAR_GRAVITY,
    STAR_SPEED_X,
    STAR_SPEED_Y,
    SWORD_COOLDOWN_FRAMES,
    SWORD_SLASH_VFX_FRAMES,
)
from scripts.enemy_kinds import KINDS
from scripts.entities import Enemy, Player
from scripts.input_buffer import InputBuffer
from scripts.net_hud import NetHUD
from scripts.network.interpolation import SnapshotBuffer
from scripts.network.netstats import NetStats, SessionLog
from scripts.perf_hud import HITCH_MS
from scripts.projectile_system import range_spent
from scripts.snapshot import EntitySnapshot, SimulationSnapshot
from scripts.state_manager import State
from scripts.weapons import WEAPON_KEYS, equipped_weapon, get_weapon
from scripts.weapons.armory import Armory, brought_armory, brought_skin

# Tuning constants
INTERP_DELAY = 3  # Initial ticks the remote-entity clock trails the newest snapshot (~50ms at 60Hz)
INTERP_DELAY_MIN = 2.0  # Minimum delay on clean 60 Hz snapshot streams (~33ms)
INTERP_DELAY_MAX = 24  # Adaptive ceiling under jitter/burst delivery (~400ms)
INTERP_HARD_SNAP = 40  # Snap the interp clock if it drifts further than this
INTERP_HEADROOM_MARGIN = 2.5  # Spare buffered ticks required before shrinking the delay
INTERP_GROW_MARGIN = 1.0  # Ticks of delay beyond the snapshot gap that starved the clock
INTERP_SHRINK_WINDOW = 300  # Frames of sustained headroom before shrinking (~5s)
INTERP_SETTLE_WINDOW = 60  # Faster 60 Hz settle from 3 -> 2 ticks when link is clean (~1s)

# Remote interpolation safety bounds
REMOTE_TELEPORT_SNAP_PX = 48.0  # Snap instead of lerping across remote respawns/teleports
DEAD_RECKON_MAX_PX_PER_TICK = 8.0  # Cap extrapolated speed during brief starvation

# Visual reconciliation smoothing (physics remains 100% authoritative)
VISUAL_SMOOTH_MAX_PX = 48.0  # Errors larger than this (e.g. respawn) snap immediately
VISUAL_SMOOTH_CLAMP_PX = 32.0
VISUAL_SMOOTH_DECAY = 0.72  # Exponential decay per frame (~95% gone in 9 frames)
RESPAWN_CAMERA_SNAP_PX = 160.0  # Snap camera on far respawn back to checkpoint

# Predicted local projectile visual handoff & stomp expiry
PREDICTED_PROJ_TTL = 24  # Frames a cosmetic local shot lives if server never confirms
PREDICTED_PROJ_BLEND_MAX_PX = 128.0  # Max handoff offset smoothed onto server bullet (~20 ticks of Rifle lead)
PREDICTED_PROJ_BLEND_DECAY = 0.55  # Exponential decay per frame (~95% gone in 5 frames)
PREDICTED_PROJ_BLEND_MAX_SPEED = 0.5  # Horizontal decay per frame <= this x shot speed: never flies backwards
STOMP_EXPIRE_FRAMES = 18  # Clear local enemy.stomped if server kept enemy alive

# Distinct per-player accent colors (P1..P4)
PLAYER_COLORS: Tuple[Tuple[int, int, int], ...] = (
    (112, 232, 255),  # Cyan
    (255, 134, 114),  # Coral
    (118, 238, 152),  # Emerald
    (206, 156, 255),  # Violet
)


# Predicted client-side cooldowns (ticks) so holding LMB matches SP fire rate
_PREDICT_WEAPON_COOLDOWNS: Dict[str, int] = {
    "Gun": GUN_COOLDOWN_FRAMES,
    "Rifle": RIFLE_COOLDOWN_FRAMES,
    "Ninja Stars": STAR_COOLDOWN_FRAMES,
    "Sword": SWORD_COOLDOWN_FRAMES,
}


def _predict_weapon_cooldown(player: Any, name: str) -> int:
    """Upgrade-aware weapon cooldown matching Gun/Rifle/Stars/Sword server rules."""
    lv_fn = getattr(player, "_upgrade_level", None)
    lv = int(lv_fn(name)) if callable(lv_fn) else 1
    if name == "Gun":
        return 8 if lv >= 2 else GUN_COOLDOWN_FRAMES
    if name == "Rifle":
        return 20 if lv >= 2 else RIFLE_COOLDOWN_FRAMES
    if name == "Ninja Stars":
        return 12 if lv >= 2 else STAR_COOLDOWN_FRAMES
    return _PREDICT_WEAPON_COOLDOWNS.get(name, 10)


def _player_color(player_id: int) -> Tuple[int, int, int]:
    return PLAYER_COLORS[(max(1, player_id) - 1) % len(PLAYER_COLORS)]


_AMMO_WEAPONS = ("Gun", "Rifle", "Ninja Stars")


def _powerups_of(player: Any) -> Tuple[Any, ...]:
    """(weapon, ammo, gear, shield charges, star frames, lives) of a player."""
    return (
        player.run_weapon,
        player.run_ammo,
        player.run_gear,
        player.run_shield,
        player.star_timer,
        player.lives,
    )


def _knocked_out(before: Tuple[Any, ...], after: Tuple[Any, ...]) -> bool:
    """A hit took the weapon or utility gear (not: shot empty, or a respawn)."""
    w0, ammo0, gear0, _, _, lives0 = before
    w1, _, gear1, _, _, lives1 = after
    if lives1 != lives0:
        return False
    if w0 != "Default" and w1 == "Default":
        return not (w0 in _AMMO_WEAPONS and ammo0 <= 1)
    return gear0 in ("Moon Boots", "Coin Magnet") and gear1 == "None"


# Netcode health metrics
TICK_MS = 1000.0 / 60.0
MISPREDICT_PX = 0.5  # reconciliation moved the local player at all
CORRECTION_PX = 2.0  # ... far enough that the player sees the own ninja snap
CORRECTION_EVENT_PX = 8.0  # snaps this large are logged as events
FREEZE_EVENT_MS = 50.0  # remote freezes from ~3 frames on are logged as events
CLIENT_HITCH_EVENT_MS = 50.0  # frames this long are logged as events


def _autopilot_input(pattern: str, frame: int) -> Tuple[Tuple[bool, bool], List[str]]:
    """Scripted inputs for automated E2E runs (NINJA_MP_AUTOPILOT)."""
    actions: List[str] = []
    if pattern == "runner":
        phase = (frame // 120) % 2
        move = (False, True) if phase == 0 else (True, False)
        if frame % 90 == 45:
            actions.append("jump")
        if frame % 200 == 100:
            actions.append("dash")
    elif pattern == "shooter":
        move = (False, False)
        if frame % 120 == 60:
            actions.append("jump")
        if frame % 45 == 10:
            actions.append("shoot")
    elif pattern == "combat":
        phase = (frame // 90) % 2
        move = (False, True) if phase == 0 else (True, False)
        if frame % 55 == 20:
            actions.append("jump")
        if frame % 110 == 50:
            actions.append("dash")
        if frame % 140 == 70:
            actions.append("roll")
        if frame % 12 == 4:
            actions.append("shoot")
    else:
        move = (False, False)
    return move, actions


class MPPlayer(Player):
    """Player entity for multiplayer rendering.

    Holds the run powerups the server reports for this player, not the
    local user's persisted selection; the own player also carries the
    local Armory (upgrade levels shape grapple reach, Moon Boots jumps).
    """

    # Set by Player; declared for mypy, which sees Player as Any (follow_imports=skip)
    skin: int
    action: str
    run_weapon: str
    run_ammo: int
    run_gear: str
    run_shield: int
    star_timer: int
    star_max: int

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.armory = Armory()
        self._seen_cooldown = 0  # shoot cooldown in the last snapshot (remote fire animation)
        self.visual_offset: List[float] = [0.0, 0.0]  # visual-only reconciliation smoothing
        self.bubble_seen = False  # in a bubble in the last snapshot
        self.pop_fx = 0  # frames left of the bubble's popping

    def set_powerups(self, p_snap: EntitySnapshot) -> None:
        """The run powerups the server reports (weapon, ammo, gear, shield, star)."""
        self.run_weapon = p_snap.weapon or "Default"
        self.run_ammo = p_snap.ammo
        self.run_gear = getattr(p_snap, "gear", "None") or "None"
        self.run_shield = getattr(p_snap, "shield_charges", 0)
        star = getattr(p_snap, "star_timer", 0)
        if star > self.star_timer + 1:  # a new star: its bar runs from here
            self.star_max = star
        self.star_timer = star

    def set_skin(self, skin: int) -> None:
        from scripts.collectableManager import CollectableManager

        valid = skin if isinstance(skin, int) and 0 <= skin < len(CollectableManager.SKIN_PATHS) else 0
        if self.skin != valid:
            self.skin = valid
            cur = self.action
            self.action = ""
            self.set_action(cur or "idle")

    def note_cooldown(self, cooldown: int) -> bool:
        """Remote player: a shoot cooldown that rose since the last snapshot
        means they fired; play the weapon's animation. Returns True when fired."""
        from scripts import item_fx

        fired = False
        name = self.run_weapon
        if cooldown > self._seen_cooldown:
            fired = True
            if name in item_fx.FIRE_FRAMES:
                self.fire_fx_kind = name
                self.fire_fx = item_fx.FIRE_FRAMES[name]
            if name == "Sword":
                self.slash_timer = SWORD_SLASH_VFX_FRAMES
        self._seen_cooldown = cooldown
        return fired

    def advance_fx(self) -> None:
        """Remote player (not simulated here): run the looks' timers one frame."""
        self.fx_tick += 1
        for timer in (
            "fire_fx",
            "slash_timer",
            "shield_break_fx",
            "moon_fx",
            "powerup_lost_fx",
            "squash",
            "spin",
            "invulnerable",
            "star_timer",
            "pop_fx",
        ):
            val = getattr(self, timer, 0)
            if isinstance(val, int) and val > 0:
                setattr(self, timer, val - 1)

    def render(self, surf, offset=(0, 0)):
        vo = self.visual_offset
        eff_offset = (offset[0] - vo[0], offset[1] - vo[1]) if (vo[0] or vo[1]) else offset
        if not self.bubble and not self.pop_fx:
            super().render(surf, offset=eff_offset)
            return
        bob = math.sin(self.fx_tick * 0.06) * 2 if self.bubble else 0.0
        super().render(surf, offset=(eff_offset[0], eff_offset[1] - bob))
        x, y = self.rect().center
        center = (x - eff_offset[0], y - eff_offset[1] + bob)
        if self.bubble:
            bubble.render(surf, center, self.fx_tick)
        else:
            bubble.render_pop(surf, center, bubble.POP_FRAMES - self.pop_fx)


class _StompGhost:
    """Where an enemy stood when the local prediction stomped it: put back for that
    tick during replay so the stomp bounce is reproduced (other enemies stay hidden)."""

    def __init__(self, pos: Sequence[float], size: Sequence[int]) -> None:
        self.pos = [float(pos[0]), float(pos[1])]
        self.size = (int(size[0]), int(size[1]))
        self.stomped = False
        self.kind = None

    def rect(self) -> pygame.Rect:
        return pygame.Rect(self.pos[0], self.pos[1], self.size[0], self.size[1])


class _SilentAudio:
    """No-op audio used while replaying inputs during reconciliation."""

    def play(self, *args: Any, **kwargs: Any) -> None:
        pass

    def play_combo(self, *args: Any, **kwargs: Any) -> int:
        return 0

    def reset_combo(self, *args: Any, **kwargs: Any) -> None:
        pass

    def trigger_ducking(self, **kwargs: Any) -> None:
        pass

    def set_underwater(self, *args: Any, **kwargs: Any) -> None:
        pass

    def set_wall_slide(self, *args: Any, **kwargs: Any) -> None:
        pass


class MultiplayerGameState(State):
    """State subclass for multiplayer client experience."""

    name = "MultiplayerGameState"

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 7777,
        player_name: str = "Player",
        host_process: Any = None,
        host_ip: str | None = None,
        host_code: str | None = None,
        transport: Any = None,
        via: str | None = None,
        host_token: str = "",
    ) -> None:
        self._host = host
        self._port = port
        self._player_name = player_name
        # When we host, we own the dedicated server subprocess.
        self._host_process = host_process
        self._host_ip = host_ip
        self._host_code = host_code  # our friend code, shown while hosting
        self._host_token = host_token
        # Joined by friend code: the socket the path was punched with, and its kind
        self._transport = transport
        self._via = via
        self._armory = Armory()
        self._game: Any = None
        self._client: Any = None
        self._my_player_id: int | None = None
        self._movement = [False, False]  # [left, right]
        self._action_buffer: List[str] = []
        self._input_buffer = InputBuffer()
        # Per-tick predicted local player states for O(1) zero-replay reconciliation
        # and exact wall-jump grace restoration on replay: tick -> state tuple
        self._predicted_states: Dict[int, Tuple[Any, ...]] = {}
        self._visual_offset: List[float] = [0.0, 0.0]
        self._camera_cut = False  # a death: the camera is with the teammate at once (_aim_camera)
        self._spawn_x: float = 0.0
        self._flag_x: Optional[float] = None
        self._connected = False
        self._level_loaded = False
        self._disconnected = False
        self._disconnect_reason = ""
        self.request_pause = False
        self.perf_enabled = False
        self.debug_overlay = False

        # Remote entity interpolation buffers (keyed by entity id)
        self._remote_player_buffers: Dict[int, SnapshotBuffer] = {}
        self._enemy_buffers: Dict[int, SnapshotBuffer] = {}
        self._enemy_entities: Dict[int, Enemy] = {}

        # Smooth interpolation clock for remote entities (fractional ticks).
        # The delay it trails by adapts to measured delivery quality
        # (jitter/bursts on Wi-Fi), AIMD-style: grow fast on starvation,
        # shrink slowly after sustained smooth delivery.
        self._interp_tick = 0.0
        self._interp_delay = float(INTERP_DELAY)
        self._headroom_min = float("inf")
        self._headroom_frames = 0
        self._last_newest_tick = -1
        self._frames_without_snapshot = 0  # frames since the newest snapshot tick last advanced
        self._window_snap_frames = 0  # frames in current settle window where newest snapshot advanced

        # Snapshot bookkeeping
        self._last_applied_tick = -1
        self._known_projectile_ids: set[int] = set()
        self._known_projectiles: Dict[int, Dict[str, Any]] = {}
        self._predicted_projectiles: List[Dict[str, Any]] = []
        self._proj_visual_offsets: Dict[int, List[float]] = {}
        self._wall_sparked_proj_ids: set[int] = set()
        self._local_stomped_enemies: Dict[int, int] = {}
        # Local tick -> (pos, size) of enemies the prediction stomped then (replayed as _StompGhost)
        self._predicted_stomps: Dict[int, List[Tuple[Tuple[float, float], Tuple[int, int]]]] = {}
        # Local tick -> (tile key, hazard clock) of the crumbling blocks the prediction
        # cracked then: put back on top of each snapshot's cracks until the server ran that input
        self._predicted_cracks: Dict[int, List[Tuple[str, int]]] = {}
        self._enemy_prev_vy: Dict[int, float] = {}
        self._remote_prev_state: Dict[int, Tuple[int, int, int, bool]] = {}
        self._removed_collectables: set[int] = set()
        self._collectable_registry: List[Tuple[int, str, Any]] = []
        # The own Item Blocks (opened tile positions) and the own run powerups
        # in the last snapshot (popups when they change)
        self._own_opened: set[Tuple[int, int]] = set()
        self._own_powerups: Optional[Tuple[Any, ...]] = None

        # Authoritative round loop state (synced from snapshots)
        self._mode: str = "race"
        self._phase: str = "playing"
        self._round_timer: int = 0
        self._round_elapsed: int = 0
        self._round_number: int = 1
        self._winner_id: int | None = None
        self._finished_players: List[int] = []
        self._finish_times: Dict[str, int] = {}
        self._next_level: int | None = None
        self._host_id: int | None = None
        self._session_wins: Dict[str, int] = {}
        self._go_flash: int = 0
        self._last_countdown_sec: int | None = None

        # Clickable host control buttons (rebuilt on render each frame)
        self._buttons: List[Tuple[str, pygame.Rect, Dict[str, Any]]] = []
        self._hovered_btn: Optional[str] = None
        self._hand_cursor: bool = False
        self._last_cmd_time: float = 0.0

        # Perf/diagnostics counters (rendered in HUD, dumped by E2E harness)
        self._stats = {
            "snapshots_applied": 0,
            "reconcile_error_px": 0.0,
            "reconcile_max_px": 0.0,
            "replayed_ticks": 0,
            # Remote-view smoothness (the "laggy picture" symptom)
            "interp_underruns": 0,  # frames where the interp clock passed the newest snapshot
            "remote_frozen_frames": 0,  # remote player rendered motionless while it should move
            "remote_jump_frames": 0,  # remote player teleported > 5px between frames
            "remote_jump_max_px": 0.0,
        }
        self._remote_prev_pos: Dict[int, Tuple[float, float]] = {}
        self._freeze_since: Dict[int, float] = {}
        self._last_frame_t = 0.0

        # Netcode health metrics, written to the session log once per second
        # (data/netlogs/; NINJA_MP_METRICS=<path> logs to that file instead,
        # NINJA_NETLOG=0 turns logging off)
        self._netstats = NetStats()
        self._log: SessionLog | None = None
        self._net_hud = NetHUD()  # F2
        self._next_report = 0.0
        self._session_started = time.time()

        # E2E hooks: scripted inputs
        self._autopilot = os.environ.get("NINJA_MP_AUTOPILOT", "")
        self._metrics_path = os.environ.get("NINJA_MP_METRICS", "")
        self._frame = 0

        # Coins: the saved wallet at the start, plus what the server credited
        self._wallet_base = 0
        self._coins_earned = 0
        self._coins_seen = 0  # own mp_coins in the last snapshot

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def on_enter(self, previous: State | None) -> None:
        from game import Game

        from scripts.network.game_client import GameClient

        # Create full rendering game instance. Game.__init__ loads the
        # locally selected level; _setup_level reloads to the server's level
        # once connected.
        self._game = Game(fullscreen=False)
        self._game.transition = 0
        self._game.players = []
        self._game.enemies = []
        # The server kills enemies: a stomp here only bounces (Player.stomp)
        self._game.predicting = True
        self._game.replaying = False
        try:
            self._game.state_ref = self  # type: ignore[attr-defined]
        except Exception:
            pass
        self._drop_ghost()
        self._wallet_base = self._game.cm.coins
        self._coins_earned = 0
        self._coins_seen = 0

        # Create network client: it brings this save's Armory (the own drop pool)
        self._armory = brought_armory(self._game.cm)
        self._client = GameClient(
            server_host=self._host,
            server_port=self._port,
            player_name=self._player_name,
            transport=self._transport,
            armory=self._armory,
            host_token=self._host_token,
            skin=brought_skin(self._game.cm),
        )

        self._client.on_connected(self._on_connected)
        self._client.on_disconnected(self._on_disconnected)
        self._client.on_player_left(self._on_player_left)

        self._client.connect()
        self._session_started = time.time()
        self._log = self._open_session_log()

    def on_exit(self, next_state: State | None) -> None:
        self._set_hand_cursor(False)
        try:
            audio = getattr(self._game, "audio", None)
            if audio is not None:
                if hasattr(audio, "set_wall_slide"):
                    audio.set_wall_slide(False)
                if hasattr(audio, "set_underwater"):
                    audio.set_underwater(False)
        except Exception:
            pass
        self._save_wallet()
        if self._client:
            if self._client.is_connected:
                self._client.disconnect()
            self._client.close()
        self._close_session_log()
        self._stop_host_process()

    def _credit_coins(self, mp_coins: int) -> None:
        """Add what the server newly credited to the wallet (the HUD shows the wallet,
        as in the campaign). A rejoin starts the server's count at 0 again."""
        if mp_coins > self._coins_seen:
            self._coins_earned += mp_coins - self._coins_seen
        self._coins_seen = mp_coins
        self._game.cm.coins = self._wallet_base + self._coins_earned

    def _save_wallet(self) -> None:
        """Persist the coins earned so far (scripted E2E/bench runs never touch the save)."""
        g = self._game
        if g is None or self._autopilot or not self._coins_earned:
            return
        g.cm.coins = self._wallet_base + self._coins_earned
        g.cm.save_collectables()

    def _stop_host_process(self) -> None:
        if self._host_process is not None:
            try:
                self._host_process.terminate()
                self._host_process.wait(timeout=3)
            except Exception:
                try:
                    self._host_process.kill()
                except Exception:
                    pass
            self._host_process = None

    # ------------------------------------------------------------------
    # Network callbacks
    # ------------------------------------------------------------------

    def _on_connected(self, player_id: int) -> None:
        self._my_player_id = player_id
        if self._client is not None:
            self._host_id = getattr(self._client, "host_id", None)
        self._connected = True

    def _on_disconnected(self, reason: str) -> None:
        self._disconnected = True
        self._disconnect_reason = reason

    def _on_player_left(self, player_id: int, reason: str) -> None:
        self._remote_player_buffers.pop(player_id, None)
        self._freeze_since.pop(player_id, None)
        self._remote_prev_state.pop(player_id, None)

    @property
    def is_host(self) -> bool:
        """True when this client is the authoritative host of the session."""
        if self._my_player_id is not None and self._host_id is not None:
            return self._my_player_id == self._host_id
        return self._host_process is not None

    def _set_hand_cursor(self, hand: bool) -> None:
        if hand == self._hand_cursor:
            return
        self._hand_cursor = hand
        try:
            pygame.mouse.set_cursor(pygame.SYSTEM_CURSOR_HAND if hand else pygame.SYSTEM_CURSOR_ARROW)
        except Exception:
            pass

    def _button_at(self, pos: Tuple[int, int]) -> Optional[Tuple[str, Dict[str, Any]]]:
        for btn_id, rect, data in self._buttons:
            if rect.collidepoint(pos):
                return btn_id, data
        return None

    def _send_host_cmd(self, cmd: str, **params: Any) -> bool:
        if not self.is_host or not self._client or not hasattr(self._client, "send_host_command"):
            return False
        now = time.monotonic()
        if now - self._last_cmd_time < 0.12:
            return False
        self._last_cmd_time = now
        self._client.send_host_command(cmd, **params)
        return True

    def _on_button_click(self, btn_id: str, data: Dict[str, Any]) -> None:
        from scripts.audio_service import ui_sound

        if btn_id == "start_round":
            if self._send_host_cmd("start_round"):
                ui_sound("menu_select")
        elif btn_id == "end_round":
            if self._send_host_cmd("end_round"):
                ui_sound("menu_select")
        elif btn_id == "cancel_countdown":
            if self._send_host_cmd("end_round"):
                ui_sound("menu_back")
        elif btn_id == "next_level":
            if self._send_host_cmd("next_level"):
                ui_sound("menu_select")
        elif btn_id == "replay_level":
            if self._send_host_cmd("replay_level"):
                ui_sound("menu_select")
        elif btn_id == "prev_level":
            if self._send_host_cmd("prev_level"):
                ui_sound("menu_move")
        elif btn_id == "skip_level":
            if self._send_host_cmd("skip_level"):
                ui_sound("menu_move")
        elif btn_id == "toggle_mode":
            next_mode = "coop" if self._mode == "race" else "race"
            if self._send_host_cmd("set_mode", mode=next_mode):
                ui_sound("menu_move")
                from scripts.settings import settings

                settings.mp_mode = next_mode  # the next host starts in it

    # ------------------------------------------------------------------
    # Input handling
    # ------------------------------------------------------------------

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        """Handle mouse clicks (UI buttons, else what the mouse button is bound to)
        and host lobby/results Enter shortcuts. Keyboard bindings flow through
        InputRouter -> handle_actions() so they match settings.key_bindings."""
        for e in events:
            if e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and self._connected and self.is_host:
                    if self._phase == "lobby":
                        self._on_button_click("start_round", {})
                    elif self._phase == "finished":
                        self._on_button_click("next_level", {})
            elif e.type == pygame.MOUSEMOTION:
                hit = self._button_at(e.pos)
                self._hovered_btn = hit[0] if hit is not None else None
                self._set_hand_cursor(hit is not None)
            elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                hit = self._button_at(e.pos)
                if hit is not None:
                    self._on_button_click(hit[0], hit[1])
                else:
                    self._mouse_action(e)
            elif e.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
                self._mouse_action(e)

    def _mouse_action(self, event: pygame.event.Event) -> None:
        """Do what a mouse button is bound to, like its key."""
        key = bindings.as_key(event)
        action = bindings.key_action(key.key) if key is not event else None
        if action is None:
            return
        if key.type == pygame.KEYUP:
            if action in ("left", "right"):
                self._act(f"stop_{action}")
        elif action not in ("jump", "dash", "shoot", "roll", "bubble"):
            self._act(action)
        elif self._connected and self._phase == "playing" and action not in self._action_buffer:
            self._act(action)

    def _poll_mouse_actions(self, local: Any) -> None:
        """Shoot and dash on while the mouse button for it is held, to match
        single-player KeyboardManager.handle_mouse_input()."""
        try:
            held = bindings.held_mouse_actions()
            mouse_pos = pygame.mouse.get_pos()
        except Exception:
            return
        if "shoot" in held:  # (unless hovering a UI button)
            if (
                self._button_at(mouse_pos) is None
                and getattr(local, "shoot_cooldown", 0) <= 0
                and "shoot" not in self._action_buffer
            ):
                self._action_buffer.append("shoot")
        if "dash" in held:
            if "dash" not in self._action_buffer:
                self._action_buffer.append("dash")

    def handle_actions(self, actions: Sequence[str]) -> None:
        """Capture actions from InputRouter."""
        self.request_pause = False
        for act in actions:
            self._act(act)

    def _act(self, act: str) -> None:
        if act == "pause_toggle":
            self.request_pause = True
        elif act == "debug_toggle":
            self.perf_enabled = not self.perf_enabled
            self.debug_overlay = self.perf_enabled
        elif act == "left":
            self._movement[0] = True
        elif act == "stop_left":
            self._movement[0] = False
        elif act == "right":
            self._movement[1] = True
        elif act == "stop_right":
            self._movement[1] = False
        elif act in ("jump", "dash", "shoot", "roll"):
            self._action_buffer.append(act)
        elif act == "bubble":
            if self._mode == "coop" and act not in self._action_buffer:
                self._action_buffer.append(act)
        elif act == "net_hud_toggle":
            self._net_hud.toggle()

    # ------------------------------------------------------------------
    # Level setup (deferred until the server tells us its level)
    # ------------------------------------------------------------------

    def _drop_ghost(self) -> None:
        """No single-player ghost (best/last run replay) and no recording in
        multiplayer: Game.load_level sets them up for the level."""
        replay = getattr(self._game, "replay", None)
        if replay is not None:
            replay.ghost = None
            replay.recording = None

    def _setup_level(self, level: int | None = None) -> None:
        g = self._game
        target = self._client.level if level is None else level
        g.level = target
        g.load_level(target)
        self._drop_ghost()
        g.cm.hearts = []  # hearts are single-player only: the server knows none
        g.transition = 0
        g.players = []
        g.camera_target = None
        g.enemies = []
        g.friendly_fire = self._mode == "race"
        self._enemy_entities = {}
        self._enemy_buffers = {}
        self._remote_player_buffers = {}
        self._known_projectile_ids = set()
        self._known_projectiles = {}
        self._predicted_projectiles = []
        self._proj_visual_offsets = {}
        self._wall_sparked_proj_ids = set()
        self._local_stomped_enemies = {}
        self._enemy_prev_vy = {}
        self._remote_prev_state = {}
        self._remote_prev_pos = {}
        self._freeze_since = {}
        # Build the collectable registry with the same stable IDs the server
        # derives (extraction order: coins first, then ammo pickups)
        self._collectable_registry = []
        cid = 0
        for coin in g.cm.coin_list:
            self._collectable_registry.append((cid, "coin", coin))
            cid += 1
        for ammo in getattr(g.cm, "ammo_pickups", []):
            self._collectable_registry.append((cid, "ammo", ammo))
            cid += 1
        self._removed_collectables = set()
        self._own_opened = set()
        self._own_powerups = None
        self._input_buffer.reset()
        self._predicted_states.clear()
        self._predicted_stomps.clear()
        self._predicted_cracks.clear()
        # Start world music & stereo ambient soundscape for multiplayer level
        if os.environ.get("NINJA_GAME_TESTING") != "1" and hasattr(g, "audio"):
            try:
                from scripts.audio_service import ambience_for, music_for

                meta = getattr(g.tilemap, "meta_data", {}) or {}
                track = music_for(meta, level=g.level)
                amb = ambience_for(meta)
                has_water = bool(getattr(g.tilemap, "water", None))
                g.audio.play_music(track, loops=-1, fade_ms=900, with_underwater=has_water)
                g.audio.play_world_ambience(amb, fade_frames=30)
                g.audio.set_underwater(False, immediate=True)
                g.audio.set_wall_slide(False)
                g.audio.reset_combo()
            except Exception:
                pass
        self._visual_offset = [0.0, 0.0]
        # Track spawn & finish-flag X coordinates for the live race/co-op progress bar
        self._spawn_x = float(g.player.pos[0]) if getattr(g, "player", None) else 0.0
        flags = getattr(g, "flags", None) or []
        if not flags and getattr(g, "tilemap", None):
            flags = [
                pygame.Rect(tile["pos"][0], tile["pos"][1], 16, 16)
                for tile in g.tilemap.extract([("flag", 0)], keep=True)
            ]
        self._flag_x = float(flags[0].centerx) if flags else None
        self._level_loaded = True
        self._mode = getattr(self._client, "mode", self._mode)
        g.friendly_fire = self._mode == "race"

    # ------------------------------------------------------------------
    # Frame update
    # ------------------------------------------------------------------

    def update(self, dt: float) -> None:
        if not self._client:
            return

        # 1. Network: receive messages, advance local tick
        self._client.update()

        if not self._connected and self._host_process is not None and self._host_process.poll() is not None:
            self._disconnected = True
            self._disconnect_reason = "Could not start host server (port in use?)"

        if self._disconnected:
            self._return_to_menu()
            return

        if not self._connected:
            self._action_buffer = []
            return

        if self._client.mode == "duel":
            self._hand_off_to_duel()
            return

        if not self._level_loaded:
            self._setup_level()

        g = self._game
        self._frame += 1

        # Real frame interval (includes render + flip of the previous frame)
        self._track_frame_interval()

        # E2E: scripted inputs replace user input when autopilot is active
        if self._autopilot:
            auto_move, auto_actions = _autopilot_input(self._autopilot, self._frame)
            self._movement = list(auto_move)
            self._action_buffer.extend(auto_actions)

        # 2. Apply the newest authoritative snapshot (rewind + replay)
        self._apply_snapshot()

        if self._go_flash > 0:
            self._go_flash -= 1

        # 3. Gather and send this frame's input (neutral while countdown/results active)
        if self._phase == "playing":
            local = self._find_local_player()
            if not self._autopilot:
                self._poll_mouse_actions(local)
            actions = self._action_buffer
            self._action_buffer = []
            move = (self._movement[0], self._movement[1])
            floating = local is not None and getattr(local, "bubble", False) is True
            if local is not None and not self._autopilot and not floating:
                actions = self._resolve_buffered_actions(local, actions)
            self._client.send_input_state(move, actions)
            # 4. Predict local player for this frame (a bubble moves on the server only)
            if floating:
                if "jump" in actions and hasattr(g, "audio"):
                    g.audio.play("swim")
                hazards = getattr(g, "hazards", None)
                if hazards is not None:
                    hazards.update([], g, occupants=self._block_occupants())
            else:
                self._predict_local(move, actions)
                if isinstance(local, MPPlayer) and local.pop_fx > 0:
                    local.pop_fx -= 1
        else:
            self._action_buffer = []
            self._input_buffer.reset()
            self._predicted_states.clear()
            self._predicted_stomps.clear()
            self._predicted_cracks.clear()
            self._predicted_projectiles.clear()
            self._client.send_input_state((False, False), [])

        # Decay visual reconciliation offset smoothly each frame
        if self._visual_offset[0] or self._visual_offset[1]:
            self._visual_offset[0] *= VISUAL_SMOOTH_DECAY
            self._visual_offset[1] *= VISUAL_SMOOTH_DECAY
            if abs(self._visual_offset[0]) < 0.25:
                self._visual_offset[0] = 0.0
            if abs(self._visual_offset[1]) < 0.25:
                self._visual_offset[1] = 0.0
        local_for_vo = self._find_local_player()
        if isinstance(local_for_vo, MPPlayer):
            local_for_vo.visual_offset = list(self._visual_offset)

        # 5. Advance remote entities on the smooth interpolation clock
        self._interp_tick += 1.0
        self._sync_interp_clock()
        self._net_hud.note_frame(self._client.server_tick - self._interp_tick, self._interp_delay)
        self._update_remote_entities()
        self._hoist_team_checkpoints()
        self._measure_view_age()

        # 6. Extrapolate projectiles between snapshots
        self._extrapolate_projectiles()

        # 7. Cosmetic updates
        if hasattr(g, "clouds"):
            g.clouds.update()
        if hasattr(g, "particle_system"):
            g.particle_system.update()
        g.screenshake = max(0, g.screenshake - 1)
        g.hitstop = 0  # server never pauses for hitstop; keep popups/foliage/water running
        g.dead = 0  # global death fade is meaningless in multiplayer
        if hasattr(g, "audio") and hasattr(g.audio, "update"):
            local_p = self._find_local_player()
            if local_p is not None and hasattr(g, "tilemap"):
                set_uw = getattr(g.audio, "set_underwater", None)
                if callable(set_uw):
                    set_uw(bool(getattr(local_p, "alive", True) and local_p.head_in_water(g.tilemap)))
                set_ws = getattr(g.audio, "set_wall_slide", None)
                if callable(set_ws):
                    sliding = bool(
                        getattr(local_p, "alive", True)
                        and local_p.wall_slide
                        and local_p.water is None
                        and local_p.velocity[1] > 0.15
                    )
                    set_ws(sliding, 0.8 if sliding else 0.0)
            g.audio.update()
        for _, _, obj in self._collectable_registry:
            obj.animation.update()
        item_blocks = getattr(g, "item_blocks", None)
        if item_blocks is not None and not item_blocks.empty:
            item_blocks.animate()
        # Visual Coin Magnet pull (mirrors server's authoritative pull)
        if self._phase == "playing" and getattr(g, "cm", None) and getattr(g.cm, "coin_list", None):
            magnet_players = [p for p in g.players if hasattr(p, "gear_name") and p.gear_name() == "Coin Magnet"]
            if magnet_players:
                r2 = MAGNET_RADIUS * MAGNET_RADIUS
                for coin in g.cm.coin_list:
                    cx = coin.pos[0] + coin.size[0] * 0.5
                    cy = coin.pos[1] + coin.size[1] * 0.5
                    best_d2 = r2
                    best_dx = 0.0
                    best_dy = 0.0
                    for mp in magnet_players:
                        pr = mp.rect()
                        dx = pr.centerx - cx
                        dy = pr.centery - cy
                        d2 = dx * dx + dy * dy
                        if 0.0 < d2 < best_d2:
                            best_d2 = d2
                            best_dx = dx
                            best_dy = dy
                    if best_d2 < r2:
                        dist = math.sqrt(best_d2)
                        step = min(MAGNET_PULL_SPEED, dist)
                        coin.pos[0] += best_dx / dist * step
                        coin.pos[1] += best_dy / dist * step

        # Remote entity animations (local player animates in player.update)
        for player in g.players:
            if player.id == self._my_player_id and getattr(player, "bubble", False) is not True:
                continue
            if getattr(player, "animation", None):
                player.animation.update()
        for enemy in self._enemy_entities.values():
            if getattr(enemy, "animation", None):
                enemy.animation.update()

        # 8. Camera follows local player (in a bubble: the teammate it floats to)
        if getattr(g, "player", None) and g.players:
            self._aim_camera()
            g.update_camera()

        g.clock.tick()
        self._report_second()

    # ------------------------------------------------------------------
    # Netcode health metrics and session log
    # ------------------------------------------------------------------

    def _open_session_log(self) -> SessionLog | None:
        if os.environ.get("NINJA_NETLOG") == "0" and not self._metrics_path:
            return None
        try:
            log = (
                SessionLog(self._metrics_path) if self._metrics_path else SessionLog.create("client", self._player_name)
            )
        except OSError:
            return None
        if log is not None:
            log.write(
                {
                    "type": "session",
                    "role": "client",
                    "t": round(self._session_started, 3),
                    "pid": os.getpid(),
                    "name": self._player_name,
                    "host": self._host,
                    "port": self._port,
                    "hosting": self._host_process is not None,
                }
            )
        return log

    def _close_session_log(self) -> None:
        if self._log is None:
            return
        counts: Dict[str, Any] = dict(self._netstats.totals)
        link: Dict[str, Any] = {}
        if self._client is not None:
            counts.update(self._client.netstats.totals)
            stats = self._client.transport.link(self._client.server_address)
            stats.take()  # fold the last partial window into the totals
            link = stats.totals
            self._log.write_all(self._client.netstats.drain_events())
        self._log.write_all(self._netstats.drain_events())
        self._log.write(
            {
                "type": "summary",
                "t": round(time.time(), 3),
                "duration_s": round(time.time() - self._session_started, 1),
                "frames": self._frame,
                "counts": counts,
                "link": link,
                "reconcile_max_px": round(self._stats["reconcile_max_px"], 2),
                "remote_jump_max_px": round(self._stats["remote_jump_max_px"], 2),
            }
        )
        self._log.close()
        self._log = None

    def _track_frame_interval(self) -> None:
        now = time.perf_counter()
        if self._last_frame_t:
            frame_ms = (now - self._last_frame_t) * 1000.0
            self._netstats.add("frame_ms", frame_ms)
            if frame_ms > HITCH_MS:
                self._netstats.count("frame_hitches")
            if frame_ms > CLIENT_HITCH_EVENT_MS:
                self._netstats.event("client_hitch", tick=self._client.server_tick, ms=round(frame_ms, 1))
        self._last_frame_t = now

    def _measure_view_age(self) -> None:
        """How old the rendered remote world (other players, enemies) is, in ms.

        Half the RTT (server to us) + how far the interpolation clock trails
        the newest snapshot + how long that snapshot has been here.
        """
        arrival = self._client.newest_snapshot_arrival
        if not arrival or not (self._remote_player_buffers or self._enemy_buffers):
            return
        behind_ms = (self._client.server_tick - self._interp_tick) * TICK_MS
        age_ms = self._client.rtt * 500.0 + behind_ms + (time.time() - arrival) * 1000.0
        self._netstats.add("view_age_ms", age_ms)

    def _report_second(self) -> None:
        """Once per second: one sample to the session log, a summary for the server."""
        now = time.perf_counter()
        if now < self._next_report:
            return
        if not self._next_report:
            self._next_report = now + 1.0  # first window starts now
            return
        self._next_report = now + 1.0
        c = self._client
        g = self._game
        link = c.transport.link(c.server_address).take()
        sample: Dict[str, Any] = {
            "type": "sample",
            "t": round(time.time(), 3),
            "frame": self._frame,
            "fps": round(g.clock.get_fps(), 2),
            "rtt_ms": round(c.rtt * 1000, 2),
            "server_tick": c.server_tick,
            "local_tick": c.local_tick,
            "ack_lag": c.local_tick - c.input_ack_tick,
            "snapshots_applied": self._stats["snapshots_applied"],
            "reconcile_error_px": round(self._stats["reconcile_error_px"], 3),
            "reconcile_max_px": round(self._stats["reconcile_max_px"], 3),
            "replayed_ticks": self._stats["replayed_ticks"],
            "players": len(g.players),
            "enemies": len(g.enemies),
            "projectiles": len(getattr(g, "projectiles", [])),
            # Remote-view smoothness (cumulative counters)
            "interp_underruns": self._stats["interp_underruns"],
            "remote_frozen_frames": self._stats["remote_frozen_frames"],
            "remote_jump_frames": self._stats["remote_jump_frames"],
            "remote_jump_max_px": round(self._stats["remote_jump_max_px"], 2),
            "interp_delay": self._current_interp_delay(),
            "interp_delay_ms": round(self._interp_delay * TICK_MS, 1),
            # Network arrival health (cumulative counters)
            **{f"net_{k}": v for k, v in c.net_stats.items()},
            # This window: RTT, snapshot gaps, stalls (client) and frame times,
            # view age, corrections, freezes (this state)
            **c.netstats.take_sample(),
            **self._netstats.take_sample(),
            # Packet level, from our side: rx = server to us, tx = us to server
            **{f"link_{k}": v for k, v in link.items()},
            # How the server receives us (from the last heartbeat ack)
            "server_view": c.server_view,
        }
        self._net_hud.note_sample(sample)
        if self._log is not None:
            self._log.write(sample)
            self._log.write_all(c.netstats.drain_events())
            self._log.write_all(self._netstats.drain_events())
        else:
            c.netstats.drain_events()
            self._netstats.drain_events()
        c.set_report(
            {
                "rtt_p50": sample.get("rtt_ms_p50"),
                "rtt_p95": sample.get("rtt_ms_p95"),
                "s2c_loss_pct": link["loss_pct"],
                "s2c_jitter_ms": link["jitter_ms"],
                "view_age_p95": sample.get("view_age_ms_p95"),
                "corrections": sample.get("corrections", 0),
                "stalls": sample.get("stalls", 0),
                "freeze_ms_max": sample.get("freeze_ms_max"),
                "fps": sample["fps"],
            }
        )

    def _current_interp_delay(self) -> float:
        """Interpolation delay in ticks the remote view currently trails by."""
        return round(self._interp_delay, 2)

    def network_idle_update(self) -> None:
        """Keep the connection alive while an overlay (pause) is on top.

        Also sends a neutral input state: movement is last-writer-wins on the
        server, so without this a player who paused while holding a key would
        keep running server-side until they resume.
        """
        if self._client and not self._disconnected:
            self._client.update()
            if self._client.is_connected:
                self._movement = [False, False]
                self._client.send_input_state((False, False), [])
        # The pause itself is neither a frame hitch nor a remote freeze
        self._last_frame_t = 0.0
        self._freeze_since.clear()

    def _hand_off_to_duel(self) -> None:
        """The host runs a Shadow Duel: the duel draws it, on our connection (and our server)."""
        from scripts.duel.net_state import DuelNetGameState

        if self.manager is None:
            return
        duel = DuelNetGameState(
            self._client,
            host_process=self._host_process,
            host_ip=self._host_ip,
            host_code=self._host_code,
        )
        # They belong to the duel now: leaving here must not close or stop them
        self._client = None
        self._host_process = None
        self.manager.set(duel)

    def _return_to_menu(self) -> None:
        if self.manager:
            reason = self._disconnect_reason
            if reason and reason != "client_disconnect":
                from scripts.multiplayer_menu import MultiplayerMenuState

                friendly = {
                    "server_shutdown": "Host ended the session",
                    "server_timeout": "Lost connection to host",
                    "max_retries": "Could not reach host",
                }.get(reason, reason)
                menu = MultiplayerMenuState()
                menu.error = friendly
                self.manager.set(menu)
            else:
                from scripts.state_manager import MenuState

                self.manager.set(MenuState())

    # ------------------------------------------------------------------
    # Local player prediction
    # ------------------------------------------------------------------

    def _can_jump_now(self, player: Any) -> bool:
        """True if a jump/wall-jump/swim/air-jump/grapple-release action will fire this tick."""
        if getattr(player, "grapple_point", None) is not None:
            return True
        if getattr(player, "water", None) is not None:
            return getattr(player, "swim_cooldown", 0) <= 0
        if getattr(player, "wall_slide", False):
            return True
        if self._input_buffer._can_wall_grace(player):
            return True
        if getattr(player, "jumps", 0) > 0:
            return True
        air_jumps = getattr(player, "air_jumps", 0)
        if (
            isinstance(air_jumps, int)
            and air_jumps > 0
            and hasattr(player, "gear_name")
            and player.gear_name() == "Moon Boots"
        ):
            return True
        return False

    def _can_dash_now(self, player: Any) -> bool:
        """True if a dash action will fire on `player` this tick."""
        return not getattr(player, "dashing", 0) and getattr(player, "grapple_point", None) is None

    def _resolve_buffered_actions(self, player: Any, raw_actions: List[str]) -> List[str]:
        """Resolve jump/dash input buffers so actions fire on the exact legal tick
        (matching single-player responsiveness while keeping server & prediction in lockstep)."""
        ib = self._input_buffer
        ib._sync_player(player)
        out: List[str] = []
        want_jump = False
        want_dash = False
        for act in raw_actions:
            if act == "jump":
                want_jump = True
            elif act == "dash":
                want_dash = True
            else:
                out.append(act)

        if want_jump:
            ib.jump_buffer = ib.jump_buffer_frames
        if ib.jump_buffer > 0:
            if self._can_jump_now(player):
                ib.jump_buffer = 0
                out.append("jump")
            else:
                ib.jump_buffer -= 1

        if want_dash:
            ib.dash_buffer = ib.dash_buffer_frames
        if ib.dash_buffer > 0:
            if self._can_dash_now(player):
                ib.dash_buffer = 0
                out.append("dash")
            else:
                ib.dash_buffer -= 1

        return out

    def _predict_local(self, move: Tuple[bool, bool], actions: List[str]) -> None:
        g = self._game
        player = self._find_local_player()
        if player is None or not getattr(g, "tilemap", None):
            return

        use_grace = isinstance(player, Player)
        for action in actions:
            if action == "jump":
                if use_grace:
                    if self._input_buffer._try_jump(player) and hasattr(g, "audio"):
                        g.audio.play(getattr(player, "jump_kind", "jump"))
                else:
                    player.jump()
            elif action == "dash":
                player.dash()
            elif action == "roll":
                player.roll()
            elif action == "shoot":
                self._predict_shoot(player)

        movement = (int(move[1]) - int(move[0]), 0)
        # Hazards & moving platforms advance 1 tick per predicted frame for the local
        # player only (re-synced to snapshot.round_elapsed on every authoritative snapshot).
        # Only the local player cracks crumbling blocks here (the others' cracks come
        # with the snapshots), but no block comes back into anybody.
        hazards = getattr(g, "hazards", None)
        if hazards is not None:
            cracked = hazards.update([player], g, occupants=self._block_occupants())
            if cracked and self._client is not None:
                self._record_predicted_cracks(self._client.local_tick, cracked, hazards.clock)
        was_wall_slide = bool(getattr(player, "wall_slide", False))
        # Super Star also marks touched enemies stomped (no bounce): only plain stomps are replayed
        star_before = getattr(player, "star_timer", 0)
        player.update(g.tilemap, movement)
        if use_grace:
            self._input_buffer.after_step(player, was_wall_slide=was_wall_slide)
            if self._client is not None:
                self._record_predicted_state(self._client.local_tick, player, self._input_buffer)
            if not getattr(g, "replaying", False):
                # Hoist checkpoints locally for instant visual + audio feedback
                checkpoints = getattr(g, "checkpoints", None)
                if (
                    checkpoints
                    and player.lives > 0
                    and player.air_time <= AIR_TIME_FATAL
                    and player.breath > 0
                    and not player.fell_out(g.tilemap)
                ):
                    from scripts.checkpoints import touch as touch_checkpoint

                    reached = touch_checkpoint(checkpoints, player)
                    if reached is not None:
                        self._celebrate_checkpoint(reached)
                        self._share_checkpoint(reached)
                # Instant stomp audio/shake feedback for predicted enemy stomps
                for enemy in getattr(g, "enemies", ()):
                    eid = getattr(enemy, "id", None)
                    if (
                        eid is not None
                        and getattr(enemy, "stomped", False) is True
                        and eid not in self._local_stomped_enemies
                    ):
                        self._local_stomped_enemies[eid] = self._frame
                        if self._client is not None and not star_before:
                            tick = self._client.local_tick
                            self._predicted_stomps.setdefault(tick, []).append(
                                ((float(enemy.pos[0]), float(enemy.pos[1])), (int(enemy.size[0]), int(enemy.size[1])))
                            )
                            for old_t in [t for t in self._predicted_stomps if t < tick - 128]:
                                del self._predicted_stomps[old_t]
                        self._play_combo("stomp", group="kill")
                        g.screenshake = max(12, getattr(g, "screenshake", 0))
                        if hasattr(g, "sparks") and isinstance(g.sparks, list):
                            from scripts.effects_util import spawn_hit_sparks

                            spawn_hit_sparks(g, enemy.rect().center)

    def _share_checkpoint(self, cp: Any) -> None:
        """Co-op: a banner counts for the whole team, so nobody hoists it again."""
        if self._mode == "coop":
            from scripts.checkpoints import share

            share(self._game.checkpoints, cp, self._game.players)

    def _hoist_team_checkpoints(self) -> None:
        """Co-op: hoist the banners the teammates touch, as the server does."""
        checkpoints = getattr(self._game, "checkpoints", None)
        if self._mode != "coop" or self._phase != "playing" or not checkpoints:
            return
        from scripts.checkpoints import touch

        for player in self._game.players:
            if player.id == self._my_player_id or getattr(player, "bubble", False) is True:
                continue
            reached = touch(checkpoints, player)
            if reached is not None:
                self._celebrate_checkpoint(reached)
                self._share_checkpoint(reached)

    def _block_occupants(self) -> List[Any]:
        """Who keeps a fallen crumbling block from coming back: everybody but the
        players in a bubble, as on the server."""
        return [p for p in self._game.players if getattr(p, "bubble", False) is not True]

    def _record_predicted_cracks(self, tick: int, keys: Sequence[str], clock: int) -> None:
        """Remember the crumbling blocks the prediction of input `tick` cracked at hazard `clock`."""
        if keys:
            self._predicted_cracks[tick] = [(key, clock) for key in keys]
        else:
            self._predicted_cracks.pop(tick, None)
        for old_t in [t for t in self._predicted_cracks if t < tick - 128]:
            del self._predicted_cracks[old_t]

    def _repredict_cracks(self, ack_tick: int) -> None:
        """Put the cracks of the inputs the server has not run yet (after `ack_tick`)
        on top of the snapshot's cracks; forget those of the inputs it has run
        (the snapshot has them, or the server saw no step there)."""
        hazards = getattr(self._game, "hazards", None)
        for tick in [t for t in self._predicted_cracks if t <= ack_tick]:
            del self._predicted_cracks[tick]
        if hazards is None:
            return
        for cracks in self._predicted_cracks.values():
            for key, start in cracks:
                hazards.predict_crack(key, start)

    def _celebrate_checkpoint(self, cp: Any) -> None:
        """Sparks, chime, and popup when the local player reaches a checkpoint."""
        from scripts.spark import Spark
        from scripts.world_feedback import AMBER, BIG_LIFE

        g = self._game
        if hasattr(g, "sparks") and isinstance(g.sparks, list):
            center = (cp.rect.x + 10, cp.rect.y + 7)
            for k in range(12):
                g.sparks.append(Spark(center, k * math.pi / 6, 1.5 + (k % 3) * 0.5))
        audio = getattr(g, "audio", None)
        if audio is not None:
            audio.play("checkpoint")
        popups = getattr(g, "popups", None)
        if popups is not None:
            popups.spawn("CHECKPOINT!", (cp.rect.centerx, cp.rect.top - 4), AMBER, life=BIG_LIFE, rise=0.42)

    def _earshot(self, pos: Sequence[float]) -> float:
        """Spatial volume (0..1) relative to the local player (1.0 if unknown)."""
        from scripts.audio_service import earshot_volume_for

        local = self._find_local_player()
        if local is None:
            return 1.0
        lpos = getattr(local, "pos", None)
        if lpos is None:
            return 1.0
        return earshot_volume_for(pos, lpos)

    def _play_at(self, sound: str, pos: Sequence[float], *, base_volume: float = 1.0) -> None:
        """Play `sound` attenuated by local-player earshot at world `pos`."""
        audio = getattr(self._game, "audio", None)
        if audio is None:
            return
        vol = self._earshot(pos) * base_volume
        if vol <= 0.0:
            return
        if vol >= 0.999:
            audio.play(sound)
        else:
            audio.play(sound, volume=vol)

    def _play_combo(self, sound: str, *, group: str) -> None:
        """Play combo-escalating SFX if AudioService supports it, else plain play."""
        audio = getattr(self._game, "audio", None)
        if audio is None:
            return
        play_combo = getattr(audio, "play_combo", None)
        if callable(play_combo):
            play_combo(sound, group=group)
        else:
            audio.play(sound)

    def _capture_predicted_state(self, player: Any, ib: InputBuffer) -> Tuple[Any, ...]:
        """Compact tuple of physics-affecting local player state + wall-grace for O(1) reconcile check."""
        gp = getattr(player, "grapple_point", None)
        gp_t = (float(gp[0]), float(gp[1])) if isinstance(gp, (list, tuple)) else None
        hazards = getattr(self._game, "hazards", None)
        h_clock = getattr(hazards, "clock", 0) if hazards is not None else 0
        w = getattr(player, "run_weapon", "")
        weapon_s = w if isinstance(w, str) and w != "Default" else ""
        gear = getattr(player, "run_gear", "None")
        gear_s = gear if isinstance(gear, str) and gear else "None"
        return (
            float(player.pos[0]),
            float(player.pos[1]),
            float(player.velocity[0]),
            float(player.velocity[1]),
            bool(player.flip),
            player.action,
            int(player.air_time),
            int(player.jumps),
            bool(player.wall_slide),
            int(player.dashing),
            int(getattr(player, "breath", 0)),
            int(getattr(player, "swim_cooldown", 0)),
            int(getattr(player, "invulnerable", 0)),
            gp_t,
            int(getattr(player, "grapple_frames", 0)),
            int(player.lives),
            int(getattr(player, "air_jumps", 0)),
            bool(getattr(player, "shield_ready", False)),
            int(getattr(player, "shield_rearm", 0)),
            weapon_s,
            gear_s,
            int(getattr(player, "star_timer", 0)),
            int(h_clock) if isinstance(h_clock, int) else 0,
            ib.wall_grace,
            ib.wall_grace_dir,
            int(getattr(player, "kick_side", 0)),
            int(getattr(player, "kick_y", 0)),
        )

    def _record_predicted_state(self, tick: int, player: Any, ib: InputBuffer) -> None:
        self._predicted_states[tick] = self._capture_predicted_state(player, ib)
        if len(self._predicted_states) > 128:
            cutoff = max(self._client.input_ack_tick - 4, tick - 96) if self._client is not None else tick - 96
            for old_t in [t for t in self._predicted_states if t < cutoff]:
                del self._predicted_states[old_t]

    @staticmethod
    def _matches_predicted_state(
        saved: Tuple[Any, ...], p_snap: EntitySnapshot, hazard_clock: int, *, check_hazards: bool = True
    ) -> bool:
        """True if server state at ack_tick matches our recorded prediction within float epsilon."""
        if (
            abs(saved[0] - p_snap.pos[0]) > 1e-4
            or abs(saved[1] - p_snap.pos[1]) > 1e-4
            or abs(saved[2] - p_snap.velocity[0]) > 1e-4
            or abs(saved[3] - p_snap.velocity[1]) > 1e-4
        ):
            return False
        gp = p_snap.grapple_point
        gp_t = (float(gp[0]), float(gp[1])) if gp is not None else None
        if saved[13] != gp_t:
            if saved[13] is None or gp_t is None:
                return False
            if abs(saved[13][0] - gp_t[0]) > 1e-4 or abs(saved[13][1] - gp_t[1]) > 1e-4:
                return False
        return (
            saved[4] == p_snap.flip
            and saved[5] == p_snap.action
            and saved[6] == p_snap.air_time
            and saved[7] == p_snap.jumps
            and saved[8] == p_snap.wall_slide
            and saved[9] == p_snap.dashing
            and saved[10] == p_snap.breath
            and saved[11] == p_snap.swim_cooldown
            and saved[12] == p_snap.invulnerable
            and saved[25] == p_snap.kick_side
            and saved[26] == p_snap.kick_y
            and saved[14] == p_snap.grapple_frames
            and saved[15] == p_snap.lives
            and saved[16] == getattr(p_snap, "air_jumps", 0)
            and saved[17] == getattr(p_snap, "shield_ready", False)
            and saved[18] == getattr(p_snap, "shield_rearm", 0)
            and saved[19] == (p_snap.weapon or "")
            and saved[20] == (getattr(p_snap, "gear", "None") or "None")
            and saved[21] == getattr(p_snap, "star_timer", 0)
            and (not check_hazards or saved[22] == hazard_clock)
        )

    def _predict_shoot(self, player: Any) -> None:
        """The grapple hook pulls the own ninja: predicted like a jump. The
        server fires every other weapon; here it plays sound, animation,
        instant muzzle sparks, and a cosmetic predicted projectile that hands
        off smoothly to the authoritative server shot on arrival."""
        from scripts import item_fx
        from scripts.spark import Spark

        name = equipped_weapon(player)
        if name == "Grapple Hook":
            player.shoot()
            return
        weapon = get_weapon(WEAPON_KEYS.get(name, "none"))
        if weapon is None or not weapon.can_fire(player):
            return
        self._game.audio.play("dash" if name == "Sword" else "shoot")
        player.shoot_cooldown = _predict_weapon_cooldown(player, name)
        if name == "Sword":
            player.slash_timer = SWORD_SLASH_VFX_FRAMES
        if name in item_fx.FIRE_FRAMES:
            player.fire_fx_kind = name
            player.fire_fx = item_fx.FIRE_FRAMES[name]
        rect = player.rect()
        direction = -1 if getattr(player, "flip", False) else 1
        # Instant client-side muzzle sparks (purely cosmetic, never touches sim RNG)
        if hasattr(self._game, "sparks") and isinstance(self._game.sparks, list):
            muzzle = (rect.centerx + direction * 7, rect.centery)
            base_angle = math.pi if direction < 0 else 0.0
            for delta in (-0.32, 0.0, 0.32):
                self._game.sparks.append(Spark(muzzle, base_angle + delta, 2.6))
        # Cosmetic predicted projectile for zero-latency visual firing
        lv_fn = getattr(player, "_upgrade_level", None)
        lv = int(lv_fn(name)) if callable(lv_fn) else 1
        pred: Optional[Dict[str, Any]] = None
        if name == "Gun":
            pred = {
                "id": -1,
                "pos": [float(rect.centerx + direction * 7), float(rect.centery)],
                "vel": [float(direction * PROJECTILE_SPEED), 0.0],
                "age": 0,
                "owner": "player",
                "owner_id": self._my_player_id,
                "gravity": 0.0,
                "kind": "bullet",
                "predicted": True,
                "ttl": PREDICTED_PROJ_TTL,
            }
        elif name == "Rifle":
            pred = {
                "id": -1,
                "pos": [float(rect.centerx + direction * 9), float(rect.centery)],
                "vel": [float(direction * RIFLE_PROJECTILE_SPEED), 0.0],
                "age": 0,
                "owner": "player",
                "owner_id": self._my_player_id,
                "gravity": 0.0,
                "kind": "bullet",
                "predicted": True,
                "ttl": PREDICTED_PROJ_TTL,
            }
        elif name == "Ninja Stars":
            speed_x = STAR_SPEED_X * (1.15 if lv >= 3 else 1.0)
            pred = {
                "id": -1,
                "pos": [float(rect.centerx + direction * 7), float(rect.centery - 2)],
                "vel": [float(direction * speed_x), float(STAR_SPEED_Y)],
                "age": 0,
                "owner": "player",
                "owner_id": self._my_player_id,
                "gravity": float(STAR_GRAVITY),
                "kind": "star",
                "predicted": True,
                "ttl": PREDICTED_PROJ_TTL,
            }
        if pred is not None:
            self._predicted_projectiles.append(pred)
            proj_sys = getattr(self._game, "projectiles", None)
            if proj_sys is not None and hasattr(proj_sys, "_projectiles"):
                proj_sys._projectiles.append(pred)

    def _find_local_player(self) -> Any:
        if self._my_player_id is None:
            return None
        for p in self._game.players:
            if p.id == self._my_player_id:
                return p
        return None

    # ------------------------------------------------------------------
    # Snapshot application
    # ------------------------------------------------------------------

    def _apply_snapshot(self) -> None:
        new_snaps: List[SimulationSnapshot] = self._client.drain_new_snapshots()
        if not new_snaps:
            return

        # Feed EVERY received snapshot into the interpolation buffers in tick
        # order so reordered Wi-Fi bursts never drop intermediate samples.
        if len(new_snaps) > 1:
            new_snaps.sort(key=lambda s: s.tick)
        newest: Optional[SimulationSnapshot] = new_snaps[-1]

        snapshot = newest
        if snapshot is None or snapshot.tick <= self._last_applied_tick:
            # Older burst snapshots still serve as interpolation samples if on the same level/round
            for snap in new_snaps:
                if snap.level == getattr(self._game, "level", snap.level) and snap.round_number == self._round_number:
                    for p_snap in snap.players:
                        if p_snap.id != self._my_player_id:
                            self._buffer_remote_player(p_snap, snap.tick)
                    for e_snap in snap.enemies:
                        if e_snap.id in self._enemy_buffers:
                            self._enemy_buffers[e_snap.id].push(snap.tick, e_snap)
            return
        had_snapshot = self._last_applied_tick >= 0
        self._last_applied_tick = snapshot.tick
        self._stats["snapshots_applied"] += 1

        g = self._game
        server_tick = snapshot.tick

        # --- Round loop sync & automatic level transition ---
        prev_phase = self._phase
        level_changed = self._level_loaded and (
            snapshot.level != g.level or (had_snapshot and snapshot.round_number != self._round_number)
        )
        prev_finished = set(self._finished_players)
        self._mode = snapshot.mode
        self._phase = snapshot.phase
        self._round_timer = snapshot.round_timer
        self._round_elapsed = snapshot.round_elapsed
        self._round_number = snapshot.round_number
        self._winner_id = snapshot.winner_id
        self._finished_players = list(snapshot.finished_players)
        self._finish_times = dict(snapshot.finish_times)
        self._next_level = snapshot.next_level
        self._host_id = snapshot.host_id
        self._session_wins = dict(snapshot.session_wins)
        g.friendly_fire = self._mode == "race"
        g.flag_raised = bool(self._finished_players)  # it goes up for the first one there
        newly_finished = [pid for pid in self._finished_players if pid not in prev_finished]
        if newly_finished and had_snapshot and not level_changed and self._phase == "playing":
            g.audio.play("checkpoint")

        if self._phase != prev_phase:
            self._hovered_btn = None
            self._set_hand_cursor(False)

        if level_changed:
            self._save_wallet()
            self._setup_level(snapshot.level)
            self._interp_tick = float(server_tick) - self._interp_delay
            self._last_newest_tick = server_tick
            self._frames_without_snapshot = 0
            self._window_snap_frames = 0
            self._headroom_min = float("inf")
            self._headroom_frames = 0
            self._last_countdown_sec = None
            self._go_flash = 0
            # Re-bind g reference after reload
            g = self._game

        # Push intermediate burst snapshots belonging to this level/round into interp buffers
        for snap in new_snaps[:-1]:
            if snap.level == snapshot.level and snap.round_number == snapshot.round_number:
                for p_snap in snap.players:
                    if p_snap.id != self._my_player_id:
                        self._buffer_remote_player(p_snap, snap.tick)
                for e_snap in snap.enemies:
                    if e_snap.id in self._enemy_buffers:
                        self._enemy_buffers[e_snap.id].push(snap.tick, e_snap)

        # Keep the HUD timer synced to authoritative round elapsed time
        if hasattr(g, "timer") and g.timer is not None:
            g.timer.best_time = float("inf")
            g.timer.best_time_text = "--:--.--"
            g.timer.ticks = self._round_elapsed
            g.timer.elapsed_time = round(self._round_elapsed * 1000 / 60)
            g.timer.text = g.timer.format_time(g.timer.elapsed_time)

        # Audio/visual phase transition cues
        if self._phase == "lobby":
            self._last_countdown_sec = None
            self._go_flash = 0
        elif self._phase == "countdown":
            sec = max(1, math.ceil(self._round_timer / 60.0)) if self._round_timer > 0 else 0
            if sec > 0 and sec != self._last_countdown_sec:
                self._last_countdown_sec = sec
                g.audio.play("menu_move")
        elif prev_phase == "countdown" and self._phase == "playing":
            self._go_flash = 45
            self._last_countdown_sec = None
            g.audio.play("checkpoint")
        elif prev_phase != "finished" and self._phase == "finished":
            g.audio.play("level_clear")

        hazards_sync = getattr(g, "hazards", None)
        if hazards_sync is not None and hasattr(hazards_sync, "sync_clock"):
            hazards_sync.sync_clock(snapshot.hazard_clock)
            # The server's crumbling blocks; reconciling the local player puts the
            # cracks of its unacked inputs on top
            hazards_sync.load_crumble_state(snapshot.crumbles, server_clock=snapshot.hazard_clock)

        # --- Players ---
        fresh = level_changed or not had_snapshot
        local_coins_gained = 0
        existing: Dict[int, Any] = {p.id: p for p in g.players}
        new_players: List[Any] = []
        for p_snap in snapshot.players:
            player = existing.get(p_snap.id)
            if player is None:
                player = MPPlayer(
                    g,
                    list(p_snap.pos),
                    (8, 15),
                    p_snap.id,
                    lives=p_snap.lives,
                    respawn_pos=list(p_snap.pos),
                )
                player.skin = 0
                player.mp_coins = 0
                player.mp_name = p_snap.name or f"P{p_snap.id}"
                if p_snap.id == self._my_player_id:
                    player.armory = self._armory
            if p_snap.name:
                player.mp_name = p_snap.name
            if isinstance(player, MPPlayer):
                player.set_skin(getattr(p_snap, "skin", 0))
            prev_coins = getattr(player, "mp_coins", 0)
            if p_snap.id == self._my_player_id:
                if p_snap.bubble or getattr(player, "bubble", False) is True:
                    self._sync_own_bubble(player, p_snap, server_tick, snapshot.hazard_clock)
                else:
                    self._reconcile_local_player(player, p_snap, hazard_clock=snapshot.hazard_clock)
                self._sync_own_blocks(p_snap, fresh=fresh)
                now = _powerups_of(player)
                if had_snapshot and not level_changed:
                    if p_snap.coins > prev_coins:
                        local_coins_gained = p_snap.coins - prev_coins
                        if hasattr(g, "popups") and g.popups is not None:
                            from scripts.world_feedback import GOLD

                            g.popups.spawn(
                                f"+${local_coins_gained}", (player.rect().centerx, player.rect().top - 4), GOLD
                            )
                    if (
                        hasattr(g, "popups")
                        and g.popups is not None
                        and prev_phase == "playing"
                        and self._phase == "playing"
                        and self._own_powerups is not None
                    ):
                        self._powerup_feedback(player, self._own_powerups, now)
                self._own_powerups = now
            else:
                was_shield_ready = getattr(player, "shield_ready", False) is True
                prev_remote = self._remote_prev_state.get(p_snap.id)
                self._buffer_remote_player(p_snap, server_tick)
                before = _powerups_of(player) if isinstance(player, MPPlayer) else None
                player.lives = p_snap.lives
                player.breath = p_snap.breath
                player.air_time = p_snap.air_time
                player.wall_slide = p_snap.wall_slide
                player.rolling = p_snap.action == "roll"
                player.grapple_point = list(p_snap.grapple_point) if p_snap.grapple_point else None
                player.grapple_frames = p_snap.grapple_frames
                player.dashing = p_snap.dashing
                player.invulnerable = p_snap.invulnerable
                player.air_jumps = getattr(p_snap, "air_jumps", 0)
                player.shield_ready = getattr(p_snap, "shield_ready", False)
                player.shield_rearm = getattr(p_snap, "shield_rearm", 0)
                shield_broke = was_shield_ready and not player.shield_ready and player.shield_rearm > 0
                if shield_broke:
                    from scripts import item_fx

                    player.shield_break_fx = item_fx.SHIELD_BREAK_FRAMES
                fired = False
                if isinstance(player, MPPlayer):
                    player.set_powerups(p_snap)
                    if before is not None and _knocked_out(before, _powerups_of(player)):
                        player.powerup_lost_fx = POWERUP_LOST_FX_FRAMES
                    fired = player.note_cooldown(p_snap.shoot_cooldown)
                bubble_before = getattr(player, "bubble_seen", False)
                player.bubble_seen = p_snap.bubble
                if fresh:
                    player.bubble = p_snap.bubble
                elif p_snap.bubble or bubble_before:
                    pass  # shown when the interpolation gets there (_sync_interpolated_visuals)
                elif self._phase == "playing" and prev_remote is not None:
                    self._remote_player_feedback(player, p_snap, prev_remote, shield_broke=shield_broke, fired=fired)
                self._remote_prev_state[p_snap.id] = (
                    int(p_snap.invulnerable),
                    int(p_snap.dashing),
                    int(getattr(p_snap, "air_jumps", 0)),
                    p_snap.grapple_point is not None,
                )
            player.mp_coins = p_snap.coins
            new_players.append(player)
        g.players = new_players

        # Show the crumbling blocks as they stand now (the predicted clock while playing)
        if hazards_sync is not None and hasattr(hazards_sync, "settle_crumbles"):
            hazards_sync.settle_crumbles(g, occupants=self._block_occupants())

        # Bind local player reference (camera, HUD)
        local = self._find_local_player()
        if local is not None:
            g.player = local
            g.start_lives = SAVE_DEFAULT_LIVES + (1 if self._armory.lucky_charm else 0)
            if fresh:
                g.snap_camera()
            self._credit_coins(local.mp_coins)

        # --- Enemies & Projectiles ---
        new_proj_ids = {p.id for p in snapshot.projectiles}
        disappeared_projs = [p for pid, p in self._known_projectiles.items() if pid not in new_proj_ids]
        dead_enemy_centers = self._apply_enemy_snapshots(
            snapshot.enemies,
            server_tick,
            fresh=fresh,
            disappeared_projs=disappeared_projs,
            local_coins_gained=local_coins_gained,
        )
        self._apply_projectile_snapshots(
            snapshot.projectiles,
            fresh=fresh,
            dead_enemy_centers=dead_enemy_centers,
        )

        # --- Collectables ---
        self._apply_collected(snapshot.collected, fresh=fresh, local_coins_gained=local_coins_gained)

        g.tick = snapshot.tick

    def _remote_player_feedback(
        self,
        player: Any,
        p_snap: EntitySnapshot,
        prev_state: Tuple[int, int, int, bool],
        *,
        shield_broke: bool,
        fired: bool,
    ) -> None:
        """Spatial audio & particle cues for nearby remote player actions and PvP hits."""
        g = self._game
        pos = player.pos
        vol = self._earshot(pos)
        if vol <= 0.0:
            return
        prev_inv, prev_dash, prev_air_jumps, prev_has_grapple = prev_state
        center = player.rect().center
        has_sparks = hasattr(g, "sparks") and isinstance(g.sparks, list)
        if shield_broke:
            if has_sparks:
                from scripts.effects_util import spawn_hit_sparks

                spawn_hit_sparks(g, center)
            self._play_at("hit", pos)
        elif p_snap.invulnerable > prev_inv + 5:
            if has_sparks:
                from scripts.effects_util import spawn_hit_sparks

                spawn_hit_sparks(g, center)
            self._play_at("hit", pos)
        if abs(p_snap.dashing) > abs(prev_dash) + 5 and abs(p_snap.dashing) >= DASH_MIN_ACTIVE_ABS:
            self._play_at("dash", pos)
            if hasattr(g, "particles") and isinstance(g.particles, list):
                from scripts import dust

                back = -1 if p_snap.dashing > 0 else 1
                if p_snap.air_time <= 4:
                    dust.dash_kick(g, player.rect().midbottom, back)
                elif getattr(player, "water", None) is None:
                    dust.dash_burst(g, center, back)
        air_jumps = getattr(p_snap, "air_jumps", 0)
        if air_jumps < prev_air_jumps and p_snap.air_time > 4:
            from scripts import item_fx

            player.moon_fx = item_fx.MOON_JUMP_FRAMES
            player.moon_fx_pos = player.rect().midbottom
            if hasattr(player, "_start_spin"):
                player._start_spin()
            self._play_at("double_jump", pos)
        if not prev_has_grapple and p_snap.grapple_point is not None:
            self._play_at("dash", pos)
        if fired and getattr(player, "run_weapon", "Default") == "Sword":
            self._play_at("dash", pos)

    # --- The own Item Blocks and powerups ---

    def _sync_own_blocks(self, p_snap: EntitySnapshot, fresh: bool) -> None:
        """Show the Item Blocks as the server has them: every opened one
        spent (with a bump), the pickups waiting for this player (only a
        block's opener can grab what it dropped)."""
        g = self._game
        blocks = getattr(g, "item_blocks", None)
        if blocks is None or blocks.empty:
            return
        if p_snap.blocks or self._own_opened:
            opened: set[Tuple[int, int]] = set()
            for b in p_snap.blocks:
                try:
                    opened.add((int(b[0]), int(b[1])))
                except (IndexError, TypeError, ValueError):
                    continue
            if opened != self._own_opened:
                newly = blocks.show_opened(opened, bump=not fresh)
                self._own_opened = opened
                if newly and not fresh:
                    from scripts.effects_util import spawn_hit_sparks

                    ts = blocks.ts
                    best_pos: Optional[Tuple[float, float]] = None
                    best_vol = 0.0
                    for tx, ty in newly:
                        bpos = ((tx + 0.5) * ts, (ty + 0.5) * ts)
                        vol = self._earshot(bpos)
                        if vol > 0.0:
                            spawn_hit_sparks(g, bpos, count=8)
                            if vol > best_vol:
                                best_vol = vol
                                best_pos = bpos
                    if best_pos is not None:
                        self._play_at("collect", best_pos)
        if p_snap.pickups or blocks.pickups:
            blocks.show_pickups(p_snap.pickups, rising=not fresh)

    def _powerup_feedback(self, player: Any, before: Tuple[Any, ...], after: Tuple[Any, ...]) -> None:
        """Popups and sounds for what the server changed on the own powerups
        (the client never runs the pickups, and its predicted hits show none)."""
        from scripts import item_fx
        from scripts.world_feedback import AMBER, BIG_LIFE, CYAN, GOLD, HEART_RED, WHITE

        g = self._game
        w0, ammo0, gear0, shield0, star0, lives0 = before
        w1, ammo1, gear1, shield1, star1, lives1 = after
        spot = (player.rect().centerx, player.rect().top - 4)
        popups = g.popups
        respawned = lives1 != lives0 and lives1 != lives0 + 1
        if w1 != "Default" and (w1 != w0 or ammo1 > ammo0 + 1):
            popups.spawn(f"{w1.upper()} x{ammo1}!" if ammo1 > 0 else f"{w1.upper()}!", spot, CYAN, life=BIG_LIFE)
            g.audio.play("collect")
        elif w0 != "Default" and w1 == "Default" and not respawned:
            if w0 in _AMMO_WEAPONS and ammo0 <= 1:
                popups.spawn("EMPTY", spot, WHITE)
            else:
                popups.spawn(f"{w0.upper()} LOST!", spot, AMBER, life=BIG_LIFE)
                if not player.powerup_lost_fx:
                    player.powerup_lost_fx = POWERUP_LOST_FX_FRAMES
        if gear1 != gear0 and gear1 in ("Moon Boots", "Coin Magnet", "Lucky Charm"):
            popups.spawn(f"{gear1.upper()}!", spot, CYAN, life=BIG_LIFE)
            g.audio.play("collect")
        elif gear0 in ("Moon Boots", "Coin Magnet") and gear1 == "None" and w0 == w1 and not respawned:
            popups.spawn(f"{gear0.upper()} LOST!", spot, AMBER, life=BIG_LIFE)
            if not player.powerup_lost_fx:
                player.powerup_lost_fx = POWERUP_LOST_FX_FRAMES
        if shield1 > shield0:
            popups.spawn("SHIELD!", spot, CYAN, life=BIG_LIFE)
            g.audio.play("collect")
        elif shield1 < shield0 and not player.shield_break_fx and not respawned:
            player.shield_break_fx = item_fx.SHIELD_BREAK_FRAMES
        if star1 > star0 + 1:
            popups.spawn(f"SUPER STAR! {max(1, round(star1 / 60))}s", spot, GOLD, life=BIG_LIFE)
            g.audio.play("checkpoint")
        if lives1 == lives0 + 1:
            popups.spawn("+1 LIFE", spot, HEART_RED, life=BIG_LIFE)
            g.audio.play("heart")

    # --- Local player reconciliation (rewind + replay) ---

    def _reconcile_local_player(
        self, player: Any, p_snap: EntitySnapshot, *, hazard_clock: Optional[int] = None
    ) -> None:
        g = self._game
        started = time.perf_counter()
        predicted = list(player.pos)
        lives_before = player.lives
        invuln_before = getattr(player, "invulnerable", 0)

        # O(1) zero-replay fast path: if our recorded predicted state at the
        # server's acknowledged input tick matches p_snap exactly, replaying
        # unacked ticks would reproduce our current state identically.
        ack_tick = getattr(self._client, "input_ack_tick", 0)
        eff_hclock = self._round_elapsed if hazard_clock is None else hazard_clock
        hazards_obj = getattr(g, "hazards", None)
        has_clock_hazards = bool(
            hazards_obj is not None
            and (
                getattr(hazards_obj, "platforms", None)
                or getattr(hazards_obj, "saws", None)
                or getattr(hazards_obj, "jets", None)
                or getattr(hazards_obj, "crumble_count", 0)
            )
        )
        if (
            self._phase == "playing"
            and isinstance(ack_tick, int)
            and ack_tick > 0
            and ack_tick in self._predicted_states
            and isinstance(player, Player)
            and self._matches_predicted_state(
                self._predicted_states[ack_tick], p_snap, eff_hclock, check_hazards=has_clock_hazards
            )
        ):
            # Sync non-physics fields without disturbing current predicted pos/vel
            if isinstance(player, MPPlayer):
                player.set_powerups(p_snap)
            player.shoot_cooldown = min(player.shoot_cooldown, p_snap.shoot_cooldown)
            # Re-sync hazards clock to our latest predicted frame (local_tick - 1, since
            # _predict_local for local_tick has not run yet on this frame).
            latest_pred = self._predicted_states.get(self._client.local_tick - 1)
            hazards = getattr(g, "hazards", None)
            if latest_pred is not None and hazards is not None and hasattr(hazards, "sync_clock"):
                hazards.sync_clock(latest_pred[22])
            self._repredict_cracks(ack_tick)
            self._stats["reconcile_error_px"] = 0.0
            self._netstats.add("reconcile_ms", (time.perf_counter() - started) * 1000.0)
            self._netstats.add("reconcile_px", 0.0)
            return

        # Rewind to authoritative state
        self._snap_player_to_state(player, p_snap)

        # Do not replay unacked movement inputs while round is frozen (countdown / results)
        if self._phase != "playing":
            return

        # Replay inputs the server has not applied yet
        unacked = self._client.get_unacknowledged_inputs()
        if unacked and getattr(g, "tilemap", None):
            real_audio = g.audio
            real_particles = g.particles
            real_sparks = g.sparks
            real_popups = getattr(g, "popups", None)
            real_enemies = getattr(g, "enemies", None)
            real_screenshake = getattr(g, "screenshake", 0)
            real_hitstop = getattr(g, "hitstop", 0)
            g.audio = _SilentAudio()
            g.particles = []
            g.sparks = []
            g.popups = None
            # Hide interpolated past enemies during replay so unacked ticks never
            # trigger phantom stomps or contact knockback against stale enemy positions.
            if isinstance(real_enemies, list):
                g.enemies = []
            g.replaying = True
            # Replayed throws / jumps / hits must not restart cosmetic timers
            looks = (
                player.fire_fx,
                player.fire_fx_kind,
                player.grapple_whiff,
                getattr(player, "shield_break_fx", 0),
                getattr(player, "moon_fx", 0),
                getattr(player, "powerup_lost_fx", 0),
            )
            grapple = equipped_weapon(player) == "Grapple Hook"
            hazards = getattr(g, "hazards", None)
            use_grace = isinstance(player, Player)
            if hazards is not None and hazards.crumble_count:
                # Replay from the snapshot's crumbling blocks: the replay cracks the
                # blocks of the unacked inputs again
                self._predicted_cracks.clear()
                hazards.settle_crumbles()
            replay_ib = InputBuffer()
            if use_grace and isinstance(ack_tick, int) and ack_tick in self._predicted_states:
                saved_at_ack = self._predicted_states[ack_tick]
                replay_ib.wall_grace = saved_at_ack[23]
                replay_ib.wall_grace_dir = saved_at_ack[24]
                replay_ib._player_id = id(player)
            try:
                for tick in sorted(unacked.keys()):
                    move, actions = unacked[tick]
                    for act in actions:
                        if act == "jump":
                            if use_grace:
                                replay_ib._try_jump(player)
                            else:
                                player.jump()
                        elif act == "dash":
                            player.dash()
                        elif act == "roll":
                            player.roll()
                        elif act == "shoot" and grapple:
                            player.shoot()
                    if hazards is not None:
                        prev_c = hazards.clock
                        hazards.clock = prev_c + 1
                        if getattr(hazards, "platforms", None):
                            hazards.step_platforms([player], prev_c, hazards.clock)
                        if getattr(hazards, "saws", None):
                            for saw in hazards.saws:
                                saw.sync(hazards.clock)
                        if getattr(hazards, "crumble_count", 0):
                            cracked = hazards.step_crumbles([player], occupants=self._block_occupants())
                            self._record_predicted_cracks(tick, cracked, hazards.clock)
                    movement = (int(move[1]) - int(move[0]), 0)
                    was_wall_slide = bool(getattr(player, "wall_slide", False))
                    if isinstance(real_enemies, list):
                        # Only the enemies this tick's prediction stomped, where they stood
                        g.enemies = [_StompGhost(pos, size) for pos, size in self._predicted_stomps.get(tick, ())]
                    player.update(g.tilemap, movement)
                    if use_grace:
                        replay_ib.after_step(player, was_wall_slide=was_wall_slide)
                        self._predicted_states[tick] = self._capture_predicted_state(player, replay_ib)
                    self._stats["replayed_ticks"] += 1
            finally:
                g.replaying = False
                g.audio = real_audio
                g.particles = real_particles
                g.sparks = real_sparks
                g.popups = real_popups
                if isinstance(real_enemies, list):
                    g.enemies = real_enemies
                g.screenshake = real_screenshake
                g.hitstop = real_hitstop
                if use_grace:
                    self._input_buffer.wall_grace = replay_ib.wall_grace
                    self._input_buffer.wall_grace_dir = replay_ib.wall_grace_dir
                (
                    player.fire_fx,
                    player.fire_fx_kind,
                    player.grapple_whiff,
                    player.shield_break_fx,
                    player.moon_fx,
                    player.powerup_lost_fx,
                ) = looks
        elif isinstance(player, Player) and isinstance(ack_tick, int) and ack_tick > 0:
            self._predicted_states[ack_tick] = self._capture_predicted_state(player, self._input_buffer)

        # Diagnostics: how far prediction was off
        err = max(abs(player.pos[0] - predicted[0]), abs(player.pos[1] - predicted[1]))
        self._stats["reconcile_error_px"] = err
        self._stats["reconcile_max_px"] = max(self._stats["reconcile_max_px"], err)
        # The position is set hard, so every error above CORRECTION_PX is a
        # snap the player sees
        self._netstats.add("reconcile_ms", (time.perf_counter() - started) * 1000.0)
        if err > CORRECTION_PX and p_snap.lives != lives_before and p_snap.invulnerable == 0:
            # Died on the server and respawned: a teleport the game shows on
            # purpose, not a prediction error
            self._visual_offset = [0.0, 0.0]
            self._input_buffer.reset()
            self._predicted_states.clear()
            self._predicted_stomps.clear()
            self._predicted_cracks.clear()
            self._predicted_projectiles.clear()
            player.rolling = False
            player.roll_angle = 0.0
            cur_shake = getattr(g, "screenshake", 0)
            g.screenshake = max(16, cur_shake) if isinstance(cur_shake, (int, float)) else 16
            audio = getattr(g, "audio", None)
            if audio is not None:
                audio.play("death")
                duck = getattr(audio, "trigger_ducking", None)
                if callable(duck):
                    duck(intensity=0.2)
                reset_combo = getattr(audio, "reset_combo", None)
                if callable(reset_combo):
                    reset_combo("kill")
            if err > RESPAWN_CAMERA_SNAP_PX and callable(getattr(g, "snap_camera", None)):
                g.snap_camera()
            if hasattr(g, "popups") and g.popups is not None:
                from scripts.world_feedback import HEART_RED

                g.popups.spawn("RESPAWN", (player.rect().centerx, player.rect().top - 6), HEART_RED)
            self._netstats.count("respawns")
            self._netstats.event("respawn", tick=self._last_applied_tick, px=round(err, 1))
            return
        # Server-authoritative hit (enemy bullet, rival PvP shot/sword, enemy contact):
        # play hit sound, hit sparks, screenshake, and reset kill combo when not already predicted.
        # Compare against our own prediction for the same (acked) tick: the current local
        # value runs ahead by the unacked ticks and would retrigger on every reconcile.
        predicted_at_ack = self._predicted_states.get(ack_tick) if isinstance(ack_tick, int) else None
        if predicted_at_ack is not None:
            invuln_before = predicted_at_ack[12]
        if (
            isinstance(p_snap.invulnerable, int)
            and isinstance(invuln_before, int)
            and p_snap.invulnerable > invuln_before + 5
        ):
            cur_shake = getattr(g, "screenshake", 0)
            g.screenshake = max(16, cur_shake) if isinstance(cur_shake, (int, float)) else 16
            audio = getattr(g, "audio", None)
            if audio is not None:
                audio.play("hit")
                reset_combo = getattr(audio, "reset_combo", None)
                if callable(reset_combo):
                    reset_combo("kill")
            if hasattr(g, "sparks") and isinstance(g.sparks, list):
                from scripts.effects_util import spawn_hit_sparks

                spawn_hit_sparks(g, player.rect().center)
        self._netstats.add("reconcile_px", err)
        if err > MISPREDICT_PX:
            self._netstats.count("mispredictions")
            # Smooth small-to-medium corrections visually while keeping physics
            # 100% authoritative (metrics above still report true raw error).
            if err <= VISUAL_SMOOTH_MAX_PX:
                self._visual_offset[0] = max(
                    -VISUAL_SMOOTH_CLAMP_PX,
                    min(VISUAL_SMOOTH_CLAMP_PX, self._visual_offset[0] + (predicted[0] - player.pos[0])),
                )
                self._visual_offset[1] = max(
                    -VISUAL_SMOOTH_CLAMP_PX,
                    min(VISUAL_SMOOTH_CLAMP_PX, self._visual_offset[1] + (predicted[1] - player.pos[1])),
                )
            else:
                self._visual_offset = [0.0, 0.0]
        if err > CORRECTION_PX:
            self._netstats.count("corrections")
            self._net_hud.note_snap(err)
            if err > CORRECTION_EVENT_PX:
                self._netstats.event("correction", tick=self._last_applied_tick, px=round(err, 1))

    def _aim_camera(self) -> None:
        """In a bubble the camera stays with the teammate, so the player sees
        themselves come in from the edge of the picture."""
        g = self._game
        cut, self._camera_cut = self._camera_cut, False
        me = self._find_local_player()
        target = None
        if me is not None and getattr(me, "bubble", False) is True:
            team = [p for p in g.players if p is not me and not p.bubble and p.id not in self._finished_players]
            target = bubble.nearest(me, team) or g.camera_target
        if target is g.camera_target:
            return
        g.camera_target = target
        x, y = (target or g.player).rect().center
        if cut or math.hypot(x - g.scroll[0] - g.view_w / 2, y - g.scroll[1] - g.view_h / 2) > RESPAWN_CAMERA_SNAP_PX:
            g.snap_camera()

    def _sync_own_bubble(self, player: Any, p_snap: EntitySnapshot, server_tick: int, hazard_clock: int) -> None:
        """The own player goes into a bubble, floats in it or comes out of it."""
        g = self._game
        entering = p_snap.bubble and player.bubble is not True
        leaving = not p_snap.bubble
        fell = p_snap.lives != player.lives  # or in it by choice (the bubble key)
        if entering or leaving:
            self._visual_offset = [0.0, 0.0]
            self._input_buffer.reset()
            self._predicted_states.clear()
            self._predicted_stomps.clear()
            self._predicted_cracks.clear()
            self._predicted_projectiles.clear()
            self._remote_player_buffers.pop(p_snap.id, None)
        player.bubble = p_snap.bubble
        player.rolling = False
        player.roll_angle = 0.0
        if not leaving:
            drawn = list(player.pos)
            self._snap_player_to_state(player, p_snap)
            self._buffer_remote_player(p_snap, server_tick)
            if not entering:
                player.pos = drawn  # the interpolation moves it
            elif fell:
                self._camera_cut = True
                g.screenshake = max(16, g.screenshake)
                g.audio.play("death")
                g.audio.reset_combo("kill")
                self._netstats.count("respawns")
                self._netstats.event("bubble", tick=server_tick)
            else:
                g.audio.play("swim")
            return
        # Out of it: on from the server's state, as after any correction
        self._snap_player_to_state(player, p_snap)
        self._reconcile_local_player(player, p_snap, hazard_clock=hazard_clock)
        if p_snap.invulnerable > 0:
            player.pop_fx = bubble.POP_FRAMES
            g.audio.play("splash")
        elif getattr(g, "popups", None) is not None:  # nobody was left: back at the checkpoint
            from scripts.world_feedback import HEART_RED

            g.popups.spawn("RESPAWN", (player.rect().centerx, player.rect().top - 6), HEART_RED)

    def _snap_player_to_state(self, player: Any, p_snap: EntitySnapshot) -> None:
        was_shield_ready = getattr(player, "shield_ready", False) is True
        player.pos = list(p_snap.pos)
        player.velocity = list(p_snap.velocity)
        player.flip = p_snap.flip
        player.air_time = p_snap.air_time
        player.jumps = p_snap.jumps
        player.wall_slide = p_snap.wall_slide
        player.dashing = p_snap.dashing
        player.shoot_cooldown = p_snap.shoot_cooldown
        player.breath = p_snap.breath
        player.swim_cooldown = p_snap.swim_cooldown
        player.kick_side, player.kick_y = p_snap.kick_side, p_snap.kick_y
        player.invulnerable = p_snap.invulnerable
        player.grapple_point = list(p_snap.grapple_point) if p_snap.grapple_point else None
        player.grapple_frames = p_snap.grapple_frames
        player.lives = p_snap.lives
        player.air_jumps = getattr(p_snap, "air_jumps", 0)
        player.shield_ready = getattr(p_snap, "shield_ready", False)
        player.shield_rearm = getattr(p_snap, "shield_rearm", 0)
        if isinstance(player, MPPlayer):
            player.set_powerups(p_snap)
        if was_shield_ready and not player.shield_ready and player.shield_rearm > 0:
            from scripts import item_fx
            from scripts.world_feedback import BIG_LIFE, CYAN

            if not getattr(player, "shield_break_fx", 0):
                player.shield_break_fx = item_fx.SHIELD_BREAK_FRAMES
                popups = getattr(self._game, "popups", None)
                if popups is not None:
                    popups.spawn("BLOCKED", (player.rect().centerx, player.rect().top - 4), CYAN, life=BIG_LIFE)
        if player.action != p_snap.action:
            player.set_action(p_snap.action)

    # --- Remote players ---

    def _buffer_remote_player(self, p_snap: EntitySnapshot, server_tick: int) -> None:
        if p_snap.id not in self._remote_player_buffers:
            self._remote_player_buffers[p_snap.id] = SnapshotBuffer(max_size=40, allow_reorder=True)
        self._remote_player_buffers[p_snap.id].push(server_tick, p_snap)

    def _sync_interp_clock(self) -> None:
        """Keep the interpolation clock trailing the newest snapshot.

        The trailing delay is an adaptive jitter buffer: when the clock
        starves (catches up with the newest snapshot, so remote entities
        would freeze and then jump) the delay grows to cover the snapshot
        gap that caused it; after a sustained window of comfortable headroom
        it shrinks again. The clock itself is slewed proportionally (max
        ~±12% playback speed) so corrections stay invisible instead of
        stepping.
        """
        newest = self._client.server_tick
        if newest != self._last_newest_tick:
            gap_frames = self._frames_without_snapshot
            self._last_newest_tick = newest
            self._frames_without_snapshot = 0
            self._window_snap_frames += 1
        else:
            self._frames_without_snapshot += 1
            gap_frames = self._frames_without_snapshot
        headroom = newest - self._interp_tick

        # Grow on starvation (a freeze is imminent or already visible) so
        # one bad burst is enough to size the buffer for the next one: the
        # delay has to cover the snapshot gap that starved the clock (one
        # tick per frame) plus a margin. Sizing by the gap, not by adding to
        # the delay, keeps a long gap from growing it again in every
        # starved frame (the clock slews back only 0.12 ticks a frame, so it
        # stays starved for the whole gap: that overshot 2-3x), and lets the
        # normal 2-frame snapshot cadence never count as a gap.
        if headroom < 0.5:
            needed = gap_frames + INTERP_GROW_MARGIN
            if needed > self._interp_delay:
                self._interp_delay = min(needed, INTERP_DELAY_MAX)
            self._headroom_min = float("inf")
            self._window_snap_frames = 0
            self._headroom_frames = 0

        # Shrink slowly once delivery has been smooth for a sustained window.
        # On smooth 60 Hz streams (>= 80% of frames receive a new snapshot vs
        # ~50% on 30 Hz streams), settle from INTERP_DELAY (3) down to
        # INTERP_DELAY_MIN (2).
        self._headroom_min = min(self._headroom_min, headroom)
        self._headroom_frames += 1
        if self._interp_delay <= INTERP_DELAY and self._interp_delay > INTERP_DELAY_MIN:
            if self._headroom_frames >= INTERP_SETTLE_WINDOW:
                if self._window_snap_frames >= int(INTERP_SETTLE_WINDOW * 0.8) and self._headroom_min >= 1.8:
                    self._interp_delay = max(INTERP_DELAY_MIN, self._interp_delay - 0.5)
                self._headroom_min = float("inf")
                self._window_snap_frames = 0
                self._headroom_frames = 0
        elif self._headroom_frames >= INTERP_SHRINK_WINDOW:
            if self._headroom_min > INTERP_HEADROOM_MARGIN and self._interp_delay > INTERP_DELAY:
                self._interp_delay = max(INTERP_DELAY, self._interp_delay - 0.5)
            self._headroom_min = float("inf")
            self._window_snap_frames = 0
            self._headroom_frames = 0

        target = newest - self._interp_delay
        drift = self._interp_tick - target
        if abs(drift) > INTERP_HARD_SNAP:
            self._interp_tick = float(target)
        else:
            self._interp_tick += max(-0.12, min(0.12, -drift * 0.05))

    def _update_remote_entities(self) -> None:
        g = self._game
        for player in g.players:
            if player.id == self._my_player_id and getattr(player, "bubble", False) is not True:
                continue
            if isinstance(player, MPPlayer):
                player.advance_fx()
            buffer = self._remote_player_buffers.get(player.id)
            if buffer:
                self._interpolate_onto(player, buffer)
                self._track_remote_motion(player, buffer)

        for enemy_id, enemy in self._enemy_entities.items():
            buffer = self._enemy_buffers.get(enemy_id)
            if buffer:
                self._interpolate_onto(enemy, buffer)

    def _track_remote_motion(self, player: Any, buffer: SnapshotBuffer) -> None:
        """Measure rendered smoothness of a remote player (metrics only)."""
        prev = self._remote_prev_pos.get(player.id)
        self._remote_prev_pos[player.id] = (player.pos[0], player.pos[1])
        if prev is None or not buffer.buffer:
            return
        d = max(abs(player.pos[0] - prev[0]), abs(player.pos[1] - prev[1]))
        _, newest = buffer.buffer[-1]
        should_move = max(abs(newest.velocity[0]), abs(newest.velocity[1])) > 0.3
        if d < 0.01 and should_move:
            self._stats["remote_frozen_frames"] += 1
            self._freeze_since.setdefault(player.id, time.perf_counter())
            return
        self._end_freeze(player.id)
        if d > 5.0:
            self._stats["remote_jump_frames"] += 1
            self._stats["remote_jump_max_px"] = max(self._stats["remote_jump_max_px"], d)

    def _end_freeze(self, player_id: int) -> None:
        """A remote player moves again: record how long it was frozen."""
        since = self._freeze_since.pop(player_id, None)
        if since is None:
            return
        ms = (time.perf_counter() - since) * 1000.0
        self._netstats.add("freeze_ms", ms)
        if ms >= FREEZE_EVENT_MS:
            self._netstats.count("freezes")
            self._netstats.event("remote_freeze", tick=self._client.server_tick, player=player_id, ms=round(ms, 1))

    def _sync_interpolated_visuals(self, entity: Any, src: EntitySnapshot, elapsed_ticks: float = 0.0) -> None:
        """Align discrete visual states to the interpolation clock (`src`)."""
        if isinstance(entity, Player):
            dt_i = max(0, int(elapsed_ticks))
            fell = entity.lives != src.lives
            entity.lives = src.lives
            if entity.bubble != src.bubble and entity.id != self._my_player_id:
                if src.bubble:
                    self._play_at("death" if fell else "swim", entity.pos)
                elif src.invulnerable > 0:  # popped, not back at the checkpoint
                    entity.pop_fx = bubble.POP_FRAMES
                    self._play_at("splash", entity.pos)
            entity.bubble = src.bubble
            entity.breath = src.breath
            entity.air_time = src.air_time
            entity.wall_slide = src.wall_slide
            entity.dashing = src.dashing
            entity.invulnerable = max(0, src.invulnerable - dt_i) if src.invulnerable > 0 else 0
            entity.grapple_point = list(src.grapple_point) if src.grapple_point else None
            entity.grapple_frames = src.grapple_frames
            entity.rolling = src.action == "roll"
            entity.collisions["down"] = src.air_time <= 4
            tilemap = getattr(self._game, "tilemap", None)
            if tilemap is not None:
                entity.water = entity.water_flow(tilemap)
        elif isinstance(entity, Enemy):
            if getattr(entity.kind, "projectile", None) == "star":
                entity.pause = 1 if src.action == "shoot" else 0

    def _interpolate_onto(self, entity: Any, buffer: SnapshotBuffer) -> None:
        prev_snap, next_snap, t = buffer.get_surrounding_snapshots(self._interp_tick)
        if prev_snap is not None and next_snap is None and len(buffer.buffer) >= 2:
            # Interp clock ran past the newest snapshot: entity freezes
            self._stats["interp_underruns"] += 1
        if prev_snap is not None and next_snap is not None:
            _, prev_state = prev_snap
            _, next_state = next_snap
            p_pos = prev_state.pos
            n_pos = next_state.pos
            dx = n_pos[0] - p_pos[0]
            dy = n_pos[1] - p_pos[1]
            # Snap across remote respawns/teleports instead of sliding across the map
            if (
                abs(dx) > REMOTE_TELEPORT_SNAP_PX
                or abs(dy) > REMOTE_TELEPORT_SNAP_PX
                or prev_state.lives != next_state.lives
            ):
                src = next_state if t >= 0.5 else prev_state
                entity.pos[0] = src.pos[0]
                entity.pos[1] = src.pos[1]
                entity.velocity[0] = src.velocity[0]
                entity.velocity[1] = src.velocity[1]
                entity.flip = src.flip
                if entity.action != src.action:
                    entity.set_action(src.action)
                self._sync_interpolated_visuals(entity, src)
            else:
                entity.pos[0] = p_pos[0] + dx * t
                entity.pos[1] = p_pos[1] + dy * t
                p_vel = prev_state.velocity
                n_vel = next_state.velocity
                entity.velocity[0] = p_vel[0] + (n_vel[0] - p_vel[0]) * t
                entity.velocity[1] = p_vel[1] + (n_vel[1] - p_vel[1]) * t
                entity.flip = prev_state.flip
                if entity.action != prev_state.action:
                    entity.set_action(prev_state.action)
                self._sync_interpolated_visuals(entity, prev_state, self._interp_tick - prev_snap[0])
        elif prev_snap is not None:
            newest_tick, state = prev_snap
            entity.pos[0] = state.pos[0]
            entity.pos[1] = state.pos[1]
            entity.velocity[0] = state.velocity[0]
            entity.velocity[1] = state.velocity[1]
            entity.flip = state.flip
            if entity.action != state.action:
                entity.set_action(state.action)
            self._sync_interpolated_visuals(entity, state, self._interp_tick - newest_tick)
            # Brief starvation: dead-reckon a few ticks past the newest
            # snapshot instead of freezing. Per-tick motion is derived from
            # the last two samples because movement-driven entities carry
            # their speed in position deltas, not in `velocity`.
            if len(buffer.buffer) >= 2:
                prev_tick, prev_state = buffer.buffer[-2]
                span = newest_tick - prev_tick
                ahead = min(self._interp_tick - newest_tick, 4.0)
                if span > 0 and ahead > 0 and prev_state.lives == state.lives:
                    vx = (state.pos[0] - prev_state.pos[0]) / span
                    vy = (state.pos[1] - prev_state.pos[1]) / span
                    # Clamp extrapolated velocity so a respawn/teleport never flings off-screen
                    if abs(vx) <= DEAD_RECKON_MAX_PX_PER_TICK and abs(vy) <= DEAD_RECKON_MAX_PX_PER_TICK:
                        entity.pos[0] += vx * ahead
                        entity.pos[1] += vy * ahead

    # --- Enemies ---

    def _apply_enemy_snapshots(
        self,
        enemy_snaps: List[EntitySnapshot],
        server_tick: int,
        *,
        fresh: bool = False,
        disappeared_projs: Sequence[Dict[str, Any]] = (),
        local_coins_gained: int = 0,
    ) -> List[Tuple[float, float]]:
        g = self._game
        seen: set[int] = set()
        for e_snap in enemy_snaps:
            seen.add(e_snap.id)
            enemy = self._enemy_entities.get(e_snap.id)
            if enemy is None:
                enemy = Enemy(g, list(e_snap.pos), (8, 15), e_snap.id, kind=KINDS.get(e_snap.kind))
                self._enemy_entities[e_snap.id] = enemy
                self._enemy_buffers[e_snap.id] = SnapshotBuffer(max_size=40, allow_reorder=True)
            else:
                # Clear mispredicted stomp marker if server kept the enemy alive
                stomp_frame = self._local_stomped_enemies.get(e_snap.id)
                if stomp_frame is not None and self._frame - stomp_frame >= STOMP_EXPIRE_FRAMES:
                    enemy.stomped = False
                    del self._local_stomped_enemies[e_snap.id]
                # Spatial hop cue for nearby jumper enemies
                if not fresh and bool(getattr(enemy.kind, "hop_period", None)):
                    prev_vy = self._enemy_prev_vy.get(e_snap.id, 0.0)
                    if prev_vy >= -0.2 and e_snap.velocity[1] < -1.5:
                        self._play_at("enemy_hop", e_snap.pos)
            self._enemy_prev_vy[e_snap.id] = float(e_snap.velocity[1])
            self._enemy_buffers[e_snap.id].push(server_tick, e_snap)
            enemy.walking = e_snap.walking

        # Remove enemies the server no longer reports (killed)
        dead_centers: List[Tuple[float, float]] = []
        local = self._find_local_player()
        for enemy_id in list(self._enemy_entities.keys()):
            if enemy_id not in seen:
                enemy = self._enemy_entities.pop(enemy_id)
                self._enemy_buffers.pop(enemy_id, None)
                self._enemy_prev_vy.pop(enemy_id, None)
                was_my_stomp = self._local_stomped_enemies.pop(enemy_id, None) is not None
                center = enemy.rect().center
                dead_centers.append((float(center[0]), float(center[1])))
                if fresh:
                    continue

                # Determine impact direction & whether the local player scored the kill
                impact_vel: Tuple[float, float] = (0.0, 0.0)
                is_local_kill = was_my_stomp
                for proj in disappeared_projs:
                    if proj.get("owner") != "player":
                        continue
                    px, py = proj["pos"]
                    if abs(px - center[0]) <= 28.0 and abs(py - center[1]) <= 28.0:
                        impact_vel = (float(proj["vel"][0]), float(proj["vel"][1]))
                        if proj.get("owner_id") == self._my_player_id:
                            is_local_kill = True
                        break
                if not is_local_kill and local is not None:
                    lcx, lcy = local.rect().center
                    if abs(lcx - center[0]) <= 40.0 and abs(lcy - center[1]) <= 40.0:
                        if (
                            abs(getattr(local, "dashing", 0)) >= DASH_MIN_ACTIVE_ABS
                            or getattr(local, "slash_timer", 0) > 0
                            or getattr(local, "star_timer", 0) > 0
                            or local_coins_gained > 0
                        ):
                            is_local_kill = True
                            dashing = getattr(local, "dashing", 0)
                            if abs(dashing) >= DASH_MIN_ACTIVE_ABS:
                                impact_vel = (float(DASH_SPEED if dashing > 0 else -DASH_SPEED), 0.0)
                            elif getattr(local, "velocity", None) is not None:
                                impact_vel = (float(local.velocity[0]), float(local.velocity[1]))

                vol = self._earshot(center)
                if is_local_kill or vol > 0.0:
                    from scripts.combat_fx import emit_enemy_death_fx
                    from scripts.effects_util import spawn_hit_sparks

                    if not was_my_stomp:
                        spawn_hit_sparks(g, center)
                    emit_enemy_death_fx(g, enemy, impact_vel=impact_vel, force=True)
                    if is_local_kill and not was_my_stomp:
                        self._play_combo("hit", group="kill")
                        cur_shake = getattr(g, "screenshake", 0)
                        g.screenshake = max(12, cur_shake) if isinstance(cur_shake, (int, float)) else 12
                    elif not was_my_stomp:
                        self._play_at("hit", center)

        g.enemies = list(self._enemy_entities.values())
        return dead_centers

    # --- Projectiles ---

    def _match_predicted_projectile(self, p: Any) -> Optional[List[float]]:
        """Consume the oldest cosmetic local shot matching server projectile `p`
        and return a smooth visual handoff offset (or None)."""
        kind = getattr(p, "kind", "bullet")
        vx = float(p.velocity)
        for idx, pred in enumerate(self._predicted_projectiles):
            if pred.get("kind") == kind and (pred["vel"][0] >= 0) == (vx >= 0):
                self._predicted_projectiles.pop(idx)
                dx = pred["pos"][0] - p.pos[0]
                dy = pred["pos"][1] - p.pos[1]
                if max(abs(dx), abs(dy)) <= PREDICTED_PROJ_BLEND_MAX_PX and (abs(dx) > 0.5 or abs(dy) > 0.5):
                    return [dx, dy]
                return None
        return None

    def _apply_projectile_snapshots(
        self,
        proj_snaps: List[Any],
        *,
        fresh: bool = False,
        dead_enemy_centers: Sequence[Tuple[float, float]] = (),
    ) -> None:
        g = self._game
        if not hasattr(g, "projectiles") or not hasattr(g.projectiles, "_projectiles"):
            return
        from scripts.effects_util import spawn_projectile_sparks

        prev_by_id = self._known_projectiles
        new_ids: set[int] = set()
        new_known: Dict[int, Dict[str, Any]] = {}
        rebuilt: List[Dict[str, Any]] = []
        has_sparks = hasattr(g, "sparks") and isinstance(g.sparks, list)
        for p in proj_snaps:
            new_ids.add(p.id)
            prev = prev_by_id.get(p.id)
            # Sword Lv 2+ reflection: existing enemy shot flips to player-owned
            if prev is not None and prev.get("owner") == "enemy" and p.owner == "player" and not fresh:
                if self._earshot(p.pos) > 0.0:
                    if has_sparks:
                        spawn_projectile_sparks(g, p.pos, p.velocity)
                    self._play_at("dash", p.pos)
                    if getattr(g, "popups", None) is not None:
                        from scripts.world_feedback import CYAN

                        g.popups.spawn("PARRY!", (p.pos[0], p.pos[1] - 6), CYAN)
            if p.id not in self._known_projectile_ids:
                if p.owner_id == self._my_player_id:
                    vo = self._match_predicted_projectile(p)
                    if vo is not None:
                        self._proj_visual_offsets[p.id] = vo
                elif not fresh and self._earshot(p.pos) > 0.0:
                    self._play_at("shoot", p.pos)
                    if has_sparks:
                        spawn_projectile_sparks(g, p.pos, p.velocity)
            rec: Dict[str, Any] = {
                "id": p.id,
                "pos": list(p.pos),
                "vel": [p.velocity, getattr(p, "vy", 0.0)],
                "age": p.timer,
                "owner": p.owner,
                "owner_id": p.owner_id,
                "gravity": getattr(p, "gravity", 0.0),
                "kind": getattr(p, "kind", "bullet"),
                "max_range": p.max_range,
                "traveled": p.traveled,
            }
            vo_active = self._proj_visual_offsets.get(p.id)
            if vo_active is not None:
                rec["visual_offset"] = vo_active
            rebuilt.append(rec)
            new_known[p.id] = {
                "pos": list(p.pos),
                "vel": [p.velocity, getattr(p, "vy", 0.0)],
                "age": p.timer,
                "owner": p.owner,
                "owner_id": p.owner_id,
                "kind": getattr(p, "kind", "bullet"),
            }

        # Impact sparks when a projectile vanishes before lifetime expiry
        for old_id, old_proj in prev_by_id.items():
            if old_id in new_ids:
                continue
            self._proj_visual_offsets.pop(old_id, None)
            already_sparked = old_id in self._wall_sparked_proj_ids
            self._wall_sparked_proj_ids.discard(old_id)
            if fresh or already_sparked or not has_sparks:
                continue
            if old_proj.get("age", 0) >= PROJECTILE_LIFETIME_FRAMES:
                continue
            ox, oy = old_proj["pos"]
            if any(abs(ox - ex) <= 20.0 and abs(oy - ey) <= 20.0 for ex, ey in dead_enemy_centers):
                continue
            if self._earshot(old_proj["pos"]) > 0.0:
                spawn_projectile_sparks(g, old_proj["pos"], old_proj["vel"][0])

        if self._predicted_projectiles:
            rebuilt.extend(self._predicted_projectiles)
        g.projectiles._projectiles = rebuilt
        self._known_projectile_ids = new_ids
        self._known_projectiles = new_known

    def _extrapolate_projectiles(self) -> None:
        g = self._game
        if not hasattr(g, "projectiles") or not hasattr(g.projectiles, "_projectiles"):
            return
        tilemap = getattr(g, "tilemap", None)
        water = getattr(tilemap, "water", None) if tilemap is not None else None
        has_water = bool(water) and isinstance(water, dict)
        solid_check = getattr(tilemap, "solid_check", None) if tilemap is not None else None
        has_sparks = hasattr(g, "sparks") and isinstance(g.sparks, list)

        survivors: List[Dict[str, Any]] = []
        for proj in g.projectiles._projectiles:
            vo = proj.get("visual_offset")
            if vo is not None:
                # Shrink the lead exponentially, but horizontally never by more than half the
                # shot's own speed, so a large lead (high ping) does not make it fly backwards
                step_x = abs(vo[0]) * (1.0 - PREDICTED_PROJ_BLEND_DECAY)
                max_step_x = abs(proj["vel"][0]) * PREDICTED_PROJ_BLEND_MAX_SPEED
                if max_step_x > 0.0:
                    step_x = min(step_x, max_step_x)
                vo[0] -= math.copysign(step_x, vo[0])
                vo[1] *= PREDICTED_PROJ_BLEND_DECAY
                if abs(vo[0]) < 0.25 and abs(vo[1]) < 0.25:
                    proj.pop("visual_offset", None)
                    self._proj_visual_offsets.pop(proj.get("id", -1), None)
            in_water = tilemap is not None and has_water and tilemap.water_at(proj["pos"]) is not None
            speed_scale = 0.65 if in_water else 1.0
            proj["vel"][1] += proj.get("gravity", 0.0) * (0.5 if in_water else 1.0)
            dx, dy = proj["vel"][0] * speed_scale, proj["vel"][1] * speed_scale
            proj["pos"][0] += dx
            proj["pos"][1] += dy
            proj["traveled"] = proj.get("traveled", 0.0) + math.hypot(dx, dy)
            proj["age"] = proj.get("age", 0) + 1
            if proj.get("predicted"):
                proj["ttl"] = proj.get("ttl", 1) - 1
                if proj["ttl"] <= 0:
                    if proj in self._predicted_projectiles:
                        self._predicted_projectiles.remove(proj)
                    continue
            if range_spent(proj) >= 1.0 or (callable(solid_check) and solid_check(proj["pos"])):
                if has_sparks and self._earshot(proj["pos"]) > 0.0:
                    from scripts.effects_util import spawn_projectile_sparks

                    spawn_projectile_sparks(g, proj["pos"], proj["vel"][0])
                if proj.get("predicted"):
                    if proj in self._predicted_projectiles:
                        self._predicted_projectiles.remove(proj)
                else:
                    self._wall_sparked_proj_ids.add(proj["id"])
                continue
            survivors.append(proj)
        g.projectiles._projectiles = survivors

    # --- Collectables ---

    def _apply_collected(
        self,
        collected: List[int],
        *,
        fresh: bool = False,
        local_coins_gained: Optional[int] = None,
    ) -> None:
        g = self._game
        newly = set(collected) - self._removed_collectables
        if not newly:
            return
        local = self._find_local_player()
        lpos = getattr(local, "pos", None) if local is not None else None
        for cid, kind, obj in self._collectable_registry:
            if cid in newly:
                if kind == "coin" and obj in g.cm.coin_list:
                    g.cm.coin_list.remove(obj)
                elif kind == "ammo" and obj in getattr(g.cm, "ammo_pickups", []):
                    g.cm.ammo_pickups.remove(obj)
                if not fresh:
                    opos = getattr(obj, "pos", None)
                    if kind == "coin":
                        near_local = (
                            lpos is None
                            or opos is None
                            or (abs(opos[0] - lpos[0]) <= 48.0 and abs(opos[1] - lpos[1]) <= 48.0)
                        )
                        is_my_coin = (local_coins_gained is None and near_local) or (
                            local_coins_gained is not None and local_coins_gained > 0 and near_local
                        )
                        if is_my_coin:
                            self._play_combo("coin", group="coin")
                        elif opos is not None:
                            self._play_at("coin", opos)
                    else:
                        if opos is not None:
                            self._play_at("collect", opos)
                        else:
                            g.audio.play("collect")
        self._removed_collectables.update(newly)

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def render(self, surface: pygame.Surface) -> None:
        if not self._game:
            return

        self._buttons = []
        g = self._game

        from scripts.renderer import Renderer

        if not hasattr(self, "_renderer"):
            self._renderer = Renderer(show_perf=False)
        self._renderer.render(g, surface)

        if self._connected:
            self._render_player_tags(surface)
            if self._phase == "playing":
                self._render_progress_bar(surface)
            self._render_round_overlays(surface)
        elif not self._disconnected:
            self._render_connecting_overlay(surface)
        self._render_mp_hud(surface)
        if self._connected:
            self._net_hud.render(surface, self._client)

    def _register_button(self, btn_id: str, rect: pygame.Rect, **data: Any) -> bool:
        """Record a clickable button for this frame and return whether it is hovered."""
        self._buttons.append((btn_id, rect, data))
        return self._hovered_btn == btn_id

    @staticmethod
    def _format_ticks(ticks: int) -> str:
        ms = int(ticks * 1000 / 60)
        return f"{ms // 60000 % 60:02}:{ms // 1000 % 60:02}.{ms % 1000 // 10:02}"

    def _player_label(self, player_id: int) -> str:
        for p in getattr(self._game, "players", []):
            if p.id == player_id:
                name = getattr(p, "mp_name", "")
                if name:
                    return str(name)
        return f"P{player_id}"

    def _host_label(self) -> str:
        if self._host_id is not None:
            return self._player_label(self._host_id)
        return "Host"

    def _render_connecting_overlay(self, surface: pygame.Surface) -> None:
        """Clean card shown while connecting to a host server."""
        from scripts.localization import LocalizationService
        from scripts.menu_theme import (
            ACCENT_RIM,
            READY_CYAN,
            TEXT_MUTED,
            TEXT_PRIMARY,
            draw_card,
            pixel_status_dot,
        )
        from scripts.ui import UI

        loc = LocalizationService.get()
        W, H = surface.get_size()
        scrim = pygame.Surface((W, H), pygame.SRCALPHA)
        scrim.fill((8, 12, 24, 155))
        surface.blit(scrim, (0, 0))

        card_w = min(460, max(280, W - 80))
        card_h = 136
        panel = pygame.Rect(0, 0, card_w, card_h)
        panel.center = (W // 2, H // 2)
        draw_card(surface, panel, rim=ACCENT_RIM)
        UI.draw_text_with_outline(
            surface,
            UI.get_font(20),
            loc.translate("mp.connecting"),
            panel.centerx,
            panel.top + 46,
            TEXT_PRIMARY,
            center=True,
            scale=2,
        )
        active_dot = (pygame.time.get_ticks() // 260) % 3
        for i in range(3):
            c = READY_CYAN if i == active_dot else TEXT_MUTED
            dot = pixel_status_dot(c, 2)
            surface.blit(dot, dot.get_rect(center=(panel.centerx + (i - 1) * 26, panel.bottom - 36)))

    def _render_player_tags(self, surface: pygame.Surface) -> None:
        """Draw colored name tags above visible remote players and edge
        directional arrows with distance for off-screen teammates/rivals."""
        from scripts.menu_theme import PANEL_BG_DEEP, draw_pill, pixel_status_dot
        from scripts.ui import UI

        g = self._game
        if not g or not getattr(g, "players", None):
            return
        view_w = getattr(g, "view_w", g.BASE_W)
        view_h = getattr(g, "view_h", g.BASE_H)
        W, H = surface.get_size()
        sx = W / view_w
        sy = H / view_h
        font = UI.get_font(12)
        local = self._find_local_player()
        for p in g.players:
            if p.id == self._my_player_id:
                continue
            name = getattr(p, "mp_name", "") or f"P{p.id}"
            accent = (106, 236, 146) if p.id in self._finished_players else _player_color(p.id)
            cx = (p.rect().centerx - g.scroll[0]) * sx
            ty = (p.rect().top - g.scroll[1] - 10) * sy
            if -40 <= cx <= W + 40 and -20 <= ty <= H + 20:
                UI.draw_text_with_outline(surface, font, name, int(cx), int(ty), accent, center=True, scale=2)
            elif self._phase == "playing" and local is not None:
                # Off-screen directional edge tracker pill with distance in tiles
                dist_m = max(1, int(math.hypot(p.pos[0] - local.pos[0], p.pos[1] - local.pos[1]) / 16.0))
                margin_x, margin_y = 66, 78
                if cx < 0:
                    label = f"< {name} {dist_m}m"
                elif cx > W:
                    label = f"{name} {dist_m}m >"
                elif ty < 0:
                    label = f"^ {name} {dist_m}m"
                else:
                    label = f"v {name} {dist_m}m"
                tw = font.size(label)[0] + 22
                px = int(max(margin_x, min(W - margin_x, cx)))
                py = int(max(margin_y, min(H - 64, ty)))
                pill = pygame.Rect(0, 0, tw, 22)
                pill.center = (px, py)
                draw_pill(surface, pill, bg=PANEL_BG_DEEP, border=(*accent, 210), radius=4, outer_border=False)
                dot = pixel_status_dot(accent, 1)
                surface.blit(dot, dot.get_rect(center=(pill.left + 8, pill.centery)))
                UI.draw_text_with_outline(
                    surface,
                    font,
                    label,
                    pill.left + 15,
                    pill.centery - font.get_height() // 2,
                    accent,
                    scale=1,
                )

    def _render_progress_bar(self, surface: pygame.Surface) -> None:
        """Compact live Race/Co-op progress track showing every player's position
        from spawn toward the finish flag."""
        from scripts.menu_theme import ACCENT_RIM, COIN_GOLD, PANEL_BG_DEEP, draw_pill

        g = self._game
        if not g or self._flag_x is None or not getattr(g, "players", None):
            return
        span = self._flag_x - self._spawn_x
        if abs(span) < 64.0:
            return
        W, _ = surface.get_size()
        bar_w = min(220, max(120, W // 5))
        bar_h = 10
        bar_r = pygame.Rect(W // 2 - bar_w // 2, 70, bar_w, bar_h)
        draw_pill(surface, bar_r, bg=PANEL_BG_DEEP, border=ACCENT_RIM, radius=3, outer_border=False)
        # Goal marker on the right end
        pygame.draw.rect(surface, COIN_GOLD, (bar_r.right - 5, bar_r.top + 2, 3, bar_h - 4))
        # Draw remote players first, then local player on top
        ordered = sorted(g.players, key=lambda p: 1 if p.id == self._my_player_id else 0)
        inner_left = bar_r.left + 5
        inner_w = max(1, bar_w - 12)
        for p in ordered:
            frac = 1.0 if p.id in self._finished_players else max(0.0, min(1.0, (p.pos[0] - self._spawn_x) / span))
            dx = inner_left + int(frac * inner_w)
            dy = bar_r.centery
            col = _player_color(p.id)
            is_me = p.id == self._my_player_id
            if is_me:
                pygame.draw.circle(surface, (255, 255, 255), (dx, dy), 5)
                pygame.draw.circle(surface, col, (dx, dy), 3)
            else:
                pygame.draw.circle(surface, (10, 12, 20), (dx, dy), 4)
                pygame.draw.circle(surface, col, (dx, dy), 3)

    def _render_round_overlays(self, surface: pygame.Surface) -> None:
        """Render mode badge, lobby card, countdown, in-play host button, and results screen."""
        from scripts.localization import LocalizationService
        from scripts.ui import UI

        loc = LocalizationService.get()
        W, _ = surface.get_size()

        # Compact mode + Co-op flag progress pill near top-center (below level pill)
        mode_text = loc.translate(f"mp.mode_{self._mode}").upper()
        if self._mode == "coop" and self._game and self._game.players:
            flag_text = loc.translate("mp.flag_progress").format(
                done=len(self._finished_players), total=len(self._game.players)
            )
            badge = f"{mode_text}  |  {flag_text}"
        else:
            badge = f"{mode_text}  |  {loc.translate('mp.lobby_round').format(n=self._round_number)}"
        UI.draw_text_with_outline(
            surface,
            UI.get_font(13),
            badge,
            W // 2,
            52,
            (255, 218, 92) if self._mode == "race" else (118, 226, 255),
            center=True,
            scale=2,
        )

        if self._phase == "lobby":
            self._render_lobby_overlay(surface)
        elif self._phase == "countdown":
            self._render_countdown_overlay(surface, mode_text)
        elif self._phase == "playing":
            if self._go_flash > 0:
                UI.draw_text_with_outline(
                    surface,
                    UI.get_font(40),
                    loc.translate("mp.countdown_go"),
                    W // 2,
                    surface.get_height() // 2 - 20,
                    (106, 236, 146),
                    center=True,
                    scale=3,
                )
            if self.is_host:
                self._render_host_play_controls(surface)
        elif self._phase == "finished":
            self._render_results_overlay(surface)

    def _render_lobby_overlay(self, surface: pygame.Surface) -> None:
        """Host-led pre-round lobby card: level info, invite bar, roster, and Start Round button."""
        from scripts.level_info import level_info, level_name, level_number
        from scripts.localization import LocalizationService
        from scripts.menu_theme import (
            ACCENT_RIM,
            AMBER,
            BAR_ACCENT,
            COIN_GOLD,
            PANEL_BG_DEEP,
            PILL_ACTIVE_BG,
            PILL_BG,
            PILL_GOLD_BG,
            PILL_SUCCESS_BG,
            READY_CYAN,
            SUCCESS_GREEN,
            TEXT_MUTED,
            TEXT_PRIMARY,
            WARN_RED,
            draw_card,
            draw_divider,
            draw_pill,
            pixel_play_icon,
            pixel_status_dot,
            truncate_text,
        )
        from scripts.ui import UI

        loc = LocalizationService.get()
        W, H = surface.get_size()

        scrim = pygame.Surface((W, H), pygame.SRCALPHA)
        scrim.fill((8, 12, 24, 145))
        surface.blit(scrim, (0, 0))

        players = list(getattr(self._game, "players", []))
        has_invite = bool(self.is_host and (self._host_code or self._host_ip))
        row_h = 38
        visible_players = min(max(1, len(players)), 6)
        header_h = 56
        sub_h = 34
        invite_h = 46 if has_invite else 0
        roster_hdr_h = 28
        roster_h = visible_players * row_h + 6
        action_h = 92 if self.is_host else 74

        card_w = min(740, max(420, W - 80))
        card_h = min(H - 60, 20 + header_h + sub_h + invite_h + roster_hdr_h + roster_h + action_h)
        panel = pygame.Rect(0, 0, card_w, card_h)
        panel.center = (W // 2, H // 2)
        draw_card(surface, panel)

        y = panel.top + 18

        # --- Row 1: Round pill (left), Level title + host arrows (center), Mode pill (right) ---
        round_lbl = loc.translate("mp.lobby_round").format(n=self._round_number)
        round_f = UI.get_font(13)
        rw = round_f.size(round_lbl)[0] + 20
        round_r = pygame.Rect(panel.left + 22, y + 6, rw, 28)
        draw_pill(surface, round_r, bg=PANEL_BG_DEEP, border=ACCENT_RIM, radius=4, outer_border=False)
        UI.draw_text_with_outline(
            surface, round_f, round_lbl, round_r.centerx, round_r.centery, READY_CYAN, center=True, scale=1
        )

        mode_lbl = loc.translate(f"mp.mode_{self._mode}").upper()
        mode_f = UI.get_font(14)
        mw = mode_f.size(mode_lbl)[0] + (30 if self.is_host else 24)
        mode_r = pygame.Rect(panel.right - 22 - mw, y + 4, mw, 32)
        mode_hov = self._register_button("toggle_mode", mode_r) if self.is_host else False
        is_race = self._mode == "race"
        m_col = COIN_GOLD if is_race else READY_CYAN
        m_bg = PILL_GOLD_BG if is_race else PILL_ACTIVE_BG
        m_border = (*BAR_ACCENT, 245) if mode_hov else (*m_col, 210)
        draw_pill(surface, mode_r, bg=m_bg, border=m_border, radius=4, outer_border=False)
        UI.draw_text_with_outline(
            surface,
            mode_f,
            mode_lbl,
            mode_r.centerx,
            mode_r.centery,
            TEXT_PRIMARY if mode_hov else m_col,
            center=True,
            scale=2,
        )

        # Level title centered between round pill and mode pill
        lvl = self._game.level if self._game else 0
        info = level_info(lvl)
        num = level_number(lvl)
        title_str = f"{info.chapter}-{num} {level_name(lvl)}" if info.chapter and num else level_name(lvl)
        title_f = UI.get_font(17)
        inner_left = round_r.right + 10
        inner_right = mode_r.left - 10
        arrow_w = 28
        if self.is_host and inner_right - inner_left > 140:
            prev_r = pygame.Rect(inner_left, y + 5, arrow_w, 30)
            next_r = pygame.Rect(inner_right - arrow_w, y + 5, arrow_w, 30)
            prev_hov = self._register_button("prev_level", prev_r)
            next_hov = self._register_button("skip_level", next_r)
            for ar, sym, hov in ((prev_r, "<", prev_hov), (next_r, ">", next_hov)):
                draw_pill(
                    surface,
                    ar,
                    bg=PILL_ACTIVE_BG if hov else PANEL_BG_DEEP,
                    border=(*BAR_ACCENT, 240) if hov else ACCENT_RIM,
                    radius=4,
                    outer_border=False,
                )
                UI.draw_text_with_outline(
                    surface,
                    UI.get_font(16),
                    sym,
                    ar.centerx,
                    ar.centery,
                    TEXT_PRIMARY if hov else READY_CYAN,
                    center=True,
                    scale=2,
                )
            title_max_w = max(60, next_r.left - prev_r.right - 14)
            title_cx = (prev_r.right + next_r.left) // 2
        else:
            title_max_w = max(80, inner_right - inner_left)
            title_cx = (inner_left + inner_right) // 2

        UI.draw_text_with_outline(
            surface,
            title_f,
            truncate_text(title_f, title_str, title_max_w),
            title_cx,
            y + 20,
            TEXT_PRIMARY,
            center=True,
            scale=2,
        )
        y += header_h

        # Mode description subtitle + divider
        desc_text = loc.translate(f"mp.mode_{self._mode}_desc")
        UI.draw_text_with_outline(
            surface, UI.get_font(13), desc_text, panel.centerx, y + 6, TEXT_MUTED, center=True, scale=1
        )
        draw_divider(surface, panel.left + 22, panel.right - 22, y + 24)
        y += sub_h

        # --- Invite Strip (Host only) ---
        if has_invite:
            inv_r = pygame.Rect(panel.left + 22, y, panel.w - 44, 34)
            draw_pill(surface, inv_r, bg=PANEL_BG_DEEP, border=ACCENT_RIM, radius=4, outer_border=False)
            online = getattr(self._client, "online_status", None) if self._client else None
            ix = inv_r.left + 14
            if self._host_code:
                dot_col = SUCCESS_GREEN if online == "online" else (AMBER if online is None else WARN_RED)
                dot = pixel_status_dot(dot_col, 2)
                surface.blit(dot, dot.get_rect(center=(ix + 4, inv_r.centery)))
                ix += 18
                lbl_f = UI.get_font(13)
                code_f = UI.get_font(15)
                prefix = "CODE "
                UI.draw_text_with_outline(
                    surface, lbl_f, prefix, ix, inv_r.centery - lbl_f.get_height() // 2, TEXT_MUTED, scale=1
                )
                ix += lbl_f.size(prefix)[0] + 4
                UI.draw_text_with_outline(
                    surface, code_f, self._host_code, ix, inv_r.centery - code_f.get_height() // 2, READY_CYAN, scale=2
                )
            if self._host_ip:
                lan_txt = f"LAN {self._host_ip}:{self._port}"
                lan_f = UI.get_font(13)
                lw = lan_f.size(lan_txt)[0]
                UI.draw_text_with_outline(
                    surface,
                    lan_f,
                    lan_txt,
                    inv_r.right - 14 - lw,
                    inv_r.centery - lan_f.get_height() // 2,
                    TEXT_MUTED,
                    scale=1,
                )
            y += invite_h

        # --- Connected Players Roster ---
        roster_lbl = loc.translate("mp.lobby_players").format(count=len(players))
        UI.draw_text_with_outline(surface, UI.get_font(13), roster_lbl, panel.left + 26, y + 4, READY_CYAN, scale=1)
        y += roster_hdr_h

        row_f = UI.get_font(16)
        tag_f = UI.get_font(12)
        sorted_players = sorted(players, key=lambda p: (0 if p.id == self._host_id else 1, p.id))
        for p in sorted_players[:visible_players]:
            row_r = pygame.Rect(panel.left + 22, y, panel.w - 44, row_h - 6)
            is_me = p.id == self._my_player_id
            draw_pill(
                surface,
                row_r,
                bg=PILL_ACTIVE_BG if is_me else PANEL_BG_DEEP,
                border=(*COIN_GOLD, 180) if is_me else (62, 82, 108, 150),
                radius=4,
                outer_border=False,
            )
            dot = pixel_status_dot(SUCCESS_GREEN, 2)
            surface.blit(dot, dot.get_rect(center=(row_r.left + 18, row_r.centery)))

            pname = getattr(p, "mp_name", "") or f"P{p.id}"
            nx = row_r.left + 34
            UI.draw_text_with_outline(
                surface,
                row_f,
                pname,
                nx,
                row_r.centery - row_f.get_height() // 2,
                COIN_GOLD if is_me else TEXT_PRIMARY,
                scale=2,
            )
            nx += row_f.size(pname)[0] + 10

            if p.id == self._host_id:
                hb = loc.translate("mp.host_badge")
                hbw = tag_f.size(hb)[0] + 14
                hb_r = pygame.Rect(nx, row_r.centery - 10, hbw, 20)
                draw_pill(surface, hb_r, bg=PILL_GOLD_BG, border=(*COIN_GOLD, 210), radius=3, outer_border=False)
                UI.draw_text_with_outline(
                    surface, tag_f, hb, hb_r.centerx, hb_r.centery, COIN_GOLD, center=True, scale=1
                )

            # Right-aligned badges: session wins + weapon
            rx = row_r.right - 12
            wins = self._session_wins.get(str(p.id), 0)
            if wins > 0:
                wtxt = loc.translate("mp.wins_short").format(n=wins)
                ww = tag_f.size(wtxt)[0] + 14
                wr = pygame.Rect(rx - ww, row_r.centery - 10, ww, 20)
                draw_pill(surface, wr, bg=PILL_GOLD_BG, border=(*COIN_GOLD, 200), radius=3, outer_border=False)
                UI.draw_text_with_outline(surface, tag_f, wtxt, wr.centerx, wr.centery, COIN_GOLD, center=True, scale=1)
                rx = wr.left - 8

            weapon = getattr(p, "run_weapon", "Default")
            if weapon and weapon != "Default":
                wpw = tag_f.size(weapon)[0] + 14
                wpr = pygame.Rect(rx - wpw, row_r.centery - 10, wpw, 20)
                draw_pill(surface, wpr, bg=PILL_BG, border=(92, 118, 148, 160), radius=3, outer_border=False)
                UI.draw_text_with_outline(
                    surface, tag_f, weapon, wpr.centerx, wpr.centery, TEXT_MUTED, center=True, scale=1
                )
                rx = wpr.left - 8

            gear = getattr(p, "run_gear", "None")
            if gear and gear != "None":
                gw = tag_f.size(gear)[0] + 14
                gr = pygame.Rect(rx - gw, row_r.centery - 10, gw, 20)
                draw_pill(surface, gr, bg=PILL_BG, border=(92, 148, 168, 160), radius=3, outer_border=False)
                UI.draw_text_with_outline(
                    surface, tag_f, gear, gr.centerx, gr.centery, READY_CYAN, center=True, scale=1
                )

            y += row_h

        # --- Bottom Action Area ---
        draw_divider(surface, panel.left + 22, panel.right - 22, panel.bottom - action_h + 6)
        if self.is_host:
            cta_w = min(340, panel.w - 48)
            cta_h = 44
            cta_r = pygame.Rect(panel.centerx - cta_w // 2, panel.bottom - action_h + 18, cta_w, cta_h)
            hovered = self._register_button("start_round", cta_r)
            draw_pill(
                surface,
                cta_r,
                bg=PILL_SUCCESS_BG if hovered else PILL_ACTIVE_BG,
                border=(*SUCCESS_GREEN, 250) if hovered else (*READY_CYAN, 220),
                radius=5,
            )
            btn_lbl = loc.translate("mp.lobby_start_btn")
            btn_f = UI.get_font(20)
            icon = pixel_play_icon(SUCCESS_GREEN if hovered else READY_CYAN, 2)
            total_w = icon.get_width() + 10 + btn_f.size(btn_lbl)[0]
            bx = cta_r.centerx - total_w // 2
            surface.blit(icon, (bx, cta_r.centery - icon.get_height() // 2))
            UI.draw_text_with_outline(
                surface,
                btn_f,
                btn_lbl,
                bx + icon.get_width() + 10,
                cta_r.centery - btn_f.get_height() // 2,
                TEXT_PRIMARY if hovered else UI.SELECTOR_COLOR,
                scale=2,
            )
            UI.draw_text_with_outline(
                surface,
                UI.get_font(12),
                loc.translate("mp.lobby_start_hint"),
                panel.centerx,
                panel.bottom - 14,
                TEXT_MUTED,
                center=True,
                scale=1,
            )
        else:
            wait_txt = loc.translate("mp.lobby_waiting_host").format(host=self._host_label())
            UI.draw_text_with_outline(
                surface,
                UI.get_font(16),
                wait_txt,
                panel.centerx,
                panel.bottom - action_h + 30,
                TEXT_PRIMARY,
                center=True,
                scale=2,
            )
            active_dot = (pygame.time.get_ticks() // 260) % 3
            for i in range(3):
                c = READY_CYAN if i == active_dot else TEXT_MUTED
                dot = pixel_status_dot(c, 2)
                surface.blit(dot, dot.get_rect(center=(panel.centerx + (i - 1) * 24, panel.bottom - 20)))

    def _render_countdown_overlay(self, surface: pygame.Surface, mode_text: str) -> None:
        """Countdown overlay (3, 2, 1) with an optional Cancel button for the host."""
        from scripts.level_info import level_name
        from scripts.localization import LocalizationService
        from scripts.menu_theme import (
            ACCENT_RIM,
            PANEL_BG_DEEP,
            PILL_WARN_BG,
            TEXT_MUTED,
            TEXT_PRIMARY,
            WARN_RED,
            draw_pill,
        )
        from scripts.ui import UI

        loc = LocalizationService.get()
        W, H = surface.get_size()

        scrim = pygame.Surface((W, H), pygame.SRCALPHA)
        scrim.fill((10, 14, 26, 110))
        surface.blit(scrim, (0, 0))
        lvl_label = level_name(self._game.level) if self._game else ""
        UI.draw_text_with_outline(
            surface, UI.get_font(20), f"{mode_text}  -  {lvl_label}", W // 2, H // 2 - 90, center=True, scale=2
        )
        if not self._game or not self._game.players:
            text = loc.translate("mp.countdown_wait")
            UI.draw_text_with_outline(
                surface, UI.get_font(22), text, W // 2, H // 2, (244, 246, 252), center=True, scale=2
            )
        else:
            sec = max(1, math.ceil(self._round_timer / 60.0))
            UI.draw_text_with_outline(
                surface, UI.get_font(48), str(sec), W // 2, H // 2, (255, 218, 92), center=True, scale=3
            )

        if self.is_host:
            cancel_lbl = loc.translate("mp.cancel_countdown_btn")
            cf = UI.get_font(14)
            cw = max(120, cf.size(cancel_lbl)[0] + 32)
            cr = pygame.Rect(W // 2 - cw // 2, H // 2 + 76, cw, 34)
            hov = self._register_button("cancel_countdown", cr)
            draw_pill(
                surface,
                cr,
                bg=PILL_WARN_BG if hov else PANEL_BG_DEEP,
                border=(*WARN_RED, 230) if hov else ACCENT_RIM,
                radius=4,
            )
            UI.draw_text_with_outline(
                surface,
                cf,
                cancel_lbl,
                cr.centerx,
                cr.centery,
                TEXT_PRIMARY if hov else TEXT_MUTED,
                center=True,
                scale=2,
            )

    def _render_host_play_controls(self, surface: pygame.Surface) -> None:
        """Compact clickable 'End Round' host button in the bottom-right corner while playing."""
        from scripts.localization import LocalizationService
        from scripts.menu_theme import (
            ACCENT_RIM,
            PANEL_BG_DEEP,
            PILL_WARN_BG,
            TEXT_PRIMARY,
            WARN_RED,
            draw_pill,
        )
        from scripts.ui import UI

        loc = LocalizationService.get()
        W, H = surface.get_size()
        label = loc.translate("mp.end_round_btn")
        font = UI.get_font(15)
        bw = max(144, font.size(label)[0] + 32)
        bh = 36
        rect = pygame.Rect(W - bw - 18, H - bh - 16, bw, bh)
        hovered = self._register_button("end_round", rect)
        draw_pill(
            surface,
            rect,
            bg=PILL_WARN_BG if hovered else PANEL_BG_DEEP,
            border=(*WARN_RED, 235) if hovered else ACCENT_RIM,
            radius=5,
        )
        UI.draw_text_with_outline(
            surface,
            font,
            label,
            rect.centerx,
            rect.centery,
            TEXT_PRIMARY if hovered else (228, 234, 244),
            center=True,
            scale=2,
        )

    def _render_results_overlay(self, surface: pygame.Surface) -> None:
        """Render the end-of-round standings card with Host Next Level / Replay buttons."""
        from scripts.level_info import level_info, level_name, level_number
        from scripts.localization import LocalizationService
        from scripts.menu_theme import (
            ACCENT_RIM,
            AMBER,
            BAR_ACCENT,
            COIN_GOLD,
            PANEL_BG_DEEP,
            PILL_ACTIVE_BG,
            PILL_BG,
            PILL_SUCCESS_BG,
            READY_CYAN,
            SUCCESS_GREEN,
            TEXT_MUTED,
            TEXT_PRIMARY,
            draw_card,
            draw_divider,
            draw_pill,
            pixel_status_dot,
            truncate_text,
        )
        from scripts.ui import UI

        loc = LocalizationService.get()
        W, H = surface.get_size()

        scrim = pygame.Surface((W, H), pygame.SRCALPHA)
        scrim.fill((8, 12, 24, 165))
        surface.blit(scrim, (0, 0))

        players = list(getattr(self._game, "players", []))
        visible_players = min(max(1, len(players)), 6)
        row_h = 38
        action_h = 84 if self.is_host else 68
        card_w = min(740, max(440, W - 80))
        card_h = min(H - 60, 168 + visible_players * row_h + action_h)
        panel = pygame.Rect(0, 0, card_w, card_h)
        panel.center = (W // 2, H // 2)
        draw_card(surface, panel)

        # Header banner
        if self._mode == "coop" and self._finished_players and len(self._finished_players) >= len(players):
            header = loc.translate("mp.results_coop_clear")
            header_color = SUCCESS_GREEN
        elif self._winner_id is not None and self._winner_id == self._my_player_id:
            header = loc.translate("mp.results_win_you")
            header_color = COIN_GOLD
        elif self._winner_id is not None:
            header = loc.translate("mp.results_win_other").format(name=self._player_label(self._winner_id))
            header_color = AMBER
        else:
            header = loc.translate("mp.results_ended")
            header_color = READY_CYAN

        UI.draw_text_with_outline(
            surface, UI.get_font(28), header, panel.centerx, panel.top + 36, header_color, center=True, scale=2
        )

        lvl = self._game.level if self._game else 0
        info = level_info(lvl)
        num = level_number(lvl)
        lvl_str = f"{info.chapter}-{num} {level_name(lvl)}" if info.chapter and num else level_name(lvl)
        sub_str = f"{loc.translate('mp.lobby_round').format(n=self._round_number)}  -  {lvl_str}"
        UI.draw_text_with_outline(
            surface, UI.get_font(13), sub_str, panel.centerx, panel.top + 64, TEXT_MUTED, center=True, scale=1
        )
        draw_divider(surface, panel.left + 22, panel.right - 22, panel.top + 82)

        # Standings table header
        y = panel.top + 92
        hdr_f = UI.get_font(12)
        col_rank = panel.left + 36
        col_name = panel.left + 90
        col_time = panel.right - 318
        col_coins = panel.right - 166
        col_wins = panel.right - 84
        headers = (
            ("#", col_rank),
            ("PLAYER", col_name),
            ("TIME", col_time),
            ("COINS", col_coins),
            ("WINS", col_wins),
        )
        for text, x in headers:
            UI.draw_text_with_outline(surface, hdr_f, text, x, y, TEXT_MUTED, scale=1)
        y += 22

        # Sort players: finished in finish order first, then by coins desc
        finish_rank = {pid: idx for idx, pid in enumerate(self._finished_players)}
        ranked = sorted(
            players,
            key=lambda p: (
                0 if p.id in finish_rank else 1,
                finish_rank.get(p.id, 999),
                -getattr(p, "mp_coins", 0),
                p.id,
            ),
        )
        row_f = UI.get_font(15)
        tag_f = UI.get_font(13)
        dnf_label = loc.translate("mp.results_dnf")
        rank_colors = {1: COIN_GOLD, 2: (216, 230, 244), 3: (232, 158, 104)}
        name_max_w = max(80, col_time - col_name - 14)
        for rank, p in enumerate(ranked[:visible_players], start=1):
            row_r = pygame.Rect(panel.left + 22, y, panel.w - 44, row_h - 6)
            is_me = p.id == self._my_player_id
            draw_pill(
                surface,
                row_r,
                bg=PILL_ACTIVE_BG if is_me else PANEL_BG_DEEP,
                border=(*COIN_GOLD, 185) if is_me else (62, 82, 108, 150),
                radius=4,
                outer_border=False,
            )
            ry_txt = row_r.centery - row_f.get_height() // 2
            UI.draw_text_with_outline(
                surface, row_f, f"#{rank}", col_rank, ry_txt, rank_colors.get(rank, TEXT_MUTED), scale=2
            )
            pname = truncate_text(row_f, getattr(p, "mp_name", "") or f"P{p.id}", name_max_w)
            UI.draw_text_with_outline(
                surface, row_f, pname, col_name, ry_txt, COIN_GOLD if is_me else TEXT_PRIMARY, scale=2
            )
            t_ticks = self._finish_times.get(str(p.id))
            time_str = self._format_ticks(t_ticks) if t_ticks is not None else dnf_label
            time_col = SUCCESS_GREEN if t_ticks is not None else TEXT_MUTED
            UI.draw_text_with_outline(surface, row_f, time_str, col_time, ry_txt, time_col, scale=2)
            coins = getattr(p, "mp_coins", 0)
            UI.draw_text_with_outline(surface, row_f, f"${coins}", col_coins, ry_txt, COIN_GOLD, scale=2)
            wins = self._session_wins.get(str(p.id), 0)
            w_str = loc.translate("mp.wins_short").format(n=wins)
            UI.draw_text_with_outline(
                surface,
                tag_f,
                w_str,
                col_wins,
                row_r.centery - tag_f.get_height() // 2,
                COIN_GOLD if wins > 0 else TEXT_MUTED,
                scale=1,
            )
            y += row_h

        # Next level preview line + divider
        nxt_name = level_name(self._next_level) if self._next_level is not None else ""
        footer_top = panel.bottom - action_h
        draw_divider(surface, panel.left + 22, panel.right - 22, footer_top - 24)
        if self._round_timer > 0:
            secs = max(0, math.ceil(self._round_timer / 60.0))
            preview = loc.translate("mp.results_next").format(level=nxt_name, secs=secs)
        else:
            preview = loc.translate("mp.results_next_preview").format(level=nxt_name)
        UI.draw_text_with_outline(
            surface, UI.get_font(14), preview, panel.centerx, footer_top - 10, READY_CYAN, center=True, scale=2
        )

        # Bottom action buttons (Host) or waiting indicator (Guest)
        if self.is_host:
            btn_y = footer_top + 14
            btn_h = 44
            inner_w = panel.w - 48
            gap = 14
            replay_w = max(130, int((inner_w - gap) * 0.34))
            next_w = inner_w - gap - replay_w
            replay_r = pygame.Rect(panel.left + 24, btn_y, replay_w, btn_h)
            next_r = pygame.Rect(replay_r.right + gap, btn_y, next_w, btn_h)

            replay_hov = self._register_button("replay_level", replay_r)
            next_hov = self._register_button("next_level", next_r)

            draw_pill(
                surface,
                replay_r,
                bg=PILL_ACTIVE_BG if replay_hov else PILL_BG,
                border=(*BAR_ACCENT, 240) if replay_hov else ACCENT_RIM,
                radius=5,
            )
            UI.draw_text_with_outline(
                surface,
                UI.get_font(17),
                loc.translate("mp.results_replay_btn"),
                replay_r.centerx,
                replay_r.centery,
                TEXT_PRIMARY if replay_hov else TEXT_MUTED,
                center=True,
                scale=2,
            )

            draw_pill(
                surface,
                next_r,
                bg=PILL_SUCCESS_BG if next_hov else PILL_ACTIVE_BG,
                border=(*SUCCESS_GREEN, 250) if next_hov else (*READY_CYAN, 225),
                radius=5,
            )
            UI.draw_text_with_outline(
                surface,
                UI.get_font(19),
                loc.translate("mp.results_next_btn"),
                next_r.centerx,
                next_r.centery,
                TEXT_PRIMARY if next_hov else UI.SELECTOR_COLOR,
                center=True,
                scale=2,
            )
        else:
            wait_txt = loc.translate("mp.results_waiting_host").format(host=self._host_label())
            UI.draw_text_with_outline(
                surface,
                UI.get_font(15),
                wait_txt,
                panel.centerx,
                footer_top + 22,
                TEXT_PRIMARY,
                center=True,
                scale=2,
            )
            active_dot = (pygame.time.get_ticks() // 260) % 3
            for i in range(3):
                c = READY_CYAN if i == active_dot else TEXT_MUTED
                dot = pixel_status_dot(c, 2)
                surface.blit(dot, dot.get_rect(center=(panel.centerx + (i - 1) * 24, panel.bottom - 18)))

    def _render_mp_hud(self, surface: pygame.Surface) -> None:
        """Render multiplayer HUD info with live signal-quality bars."""
        from scripts.ui import UI

        rtt_ms = self._client.rtt * 1000.0 if (self._connected and self._client) else 0.0
        if self._connected and self._client:
            mode_tag = self._mode.upper()
            status = (
                f"{mode_tag} | Players: {len(self._game.players)} | {rtt_ms:.0f}ms"
                f" | {self._game.clock.get_fps():.0f} FPS | [F2] Net"
            )
        elif self._disconnected:
            status = f"Disconnected: {self._disconnect_reason}"
        else:
            status = "Connecting..."

        label = self._player_name
        if self._host_code:
            online = getattr(self._client, "online_status", None) if self._client else None
            label += f" | Code {self._host_code}"
            if online and online != "online":
                label += " (not online)"
        if self._host_ip:
            label += f" | LAN {self._host_ip}:{self._port}"
        if self._via:
            label += " | via " + {"v6": "IPv6", "v4": "IPv4", "lan": "LAN"}.get(self._via, self._via)

        font = UI.get_font(14)
        H = surface.get_height()
        UI.draw_text_with_outline(
            surface=surface,
            font=font,
            text=label,
            x=10,
            y=H - 50,
        )
        status_x = 10
        if self._connected and self._client:
            # 4-bar pixel connection quality indicator
            bars = 4 if rtt_ms < 50 else (3 if rtt_ms < 85 else (2 if rtt_ms < 140 else 1))
            bar_col = (110, 225, 120) if bars >= 3 else ((240, 205, 80) if bars == 2 else (245, 95, 85))
            bx = 10
            base_y = H - 18
            for i in range(4):
                bh = 4 + i * 3
                col = bar_col if i < bars else (65, 72, 88)
                pygame.draw.rect(surface, (10, 12, 20), (bx + i * 5 - 1, base_y - bh - 1, 5, bh + 2))
                pygame.draw.rect(surface, col, (bx + i * 5, base_y - bh, 3, bh))
            status_x = 34
        UI.draw_text_with_outline(
            surface=surface,
            font=font,
            text=status,
            x=status_x,
            y=H - 30,
        )


__all__ = ["MultiplayerGameState", "MPPlayer"]
