"""Headless Game Simulation (MP-06).

Server-side game simulation that runs the full world — players, enemies,
projectiles and collectables — without pygame display or assets. Uses stub
classes for rendering/audio dependencies so entity physics and the Tilemap
work correctly without a display.

Multiplayer rules implemented here (server-authoritative), as in the campaign:
- Everybody starts bare-handed. Weapons and gear come from the Mystery Item
  Blocks as temporary run powerups (``player.run_weapon`` / ``run_ammo`` /
  ``run_gear`` / ``run_shield``, Super Star ``star_timer``), lost on hit
  (Mario rule). Each block opens once per round for everybody; its opener
  rolls the drop from their own Armory (``player.armory``,
  scripts/weapons/armory.py; ``PlayerItemBlocks`` in scripts/item_blocks.py),
  so nobody needs the same unlocks.
- Race and Co-op play the same rules; only Race has friendly fire
  (``friendly_fire``: projectiles and the sword hit other players).
- Per-player coins (``player.mp_coins``): every coin the player earned in
  this session (pickups, kills, hearts at full lives, the level-clear bonus
  at the flag), never reset between rounds. Captured into snapshots by
  SnapshotService; each client adds them to its own saved wallet.
- Per-player death & respawn: fatal falls and hits cost a life; a fall
  respawns the player at their last checkpoint with their powerups gone and
  their blocks closed again (as a campaign respawn); at 0 lives the player
  respawns with full lives (arena style).
- In Co-op a player who dies while a teammate is still on the way floats back
  to them in a bubble instead (scripts/bubble.py); when nobody is left to pop
  it, the whole team respawns at the checkpoint, which they share.
- Collectables (coins/ammo pickups) are tracked by stable IDs derived from
  tilemap extraction order — identical on client and server because both
  load the same level JSON. Picked-up IDs accumulate in ``collected_ids``.
- Enemy AI targets the nearest player.
- Players of network clients move one physics step per client input
  (``_pending_steps``, filled by GameServer each tick): 0 steps while no
  input has arrived, several to catch up after a burst. Each step runs
  its input's actions first (jump/dash/shoot), as the client predicts.

Usage:
    game = HeadlessGame(level=0)
    game.add_player(player_id=1)
    game.simulate_tick()
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import pygame

from scripts import bubble
from scripts.checkpoints import find_checkpoints
from scripts.checkpoints import share as share_checkpoint
from scripts.checkpoints import touch as touch_checkpoint
from scripts.constants import (
    AIR_TIME_FATAL,
    BREATH_FRAMES,
    DASH_MIN_ACTIVE_ABS,
    MAGNET_PULL_SPEED,
    MAGNET_RADIUS,
)
from scripts.enemy_kinds import SPAWNER_IDS, kind_for_variant
from scripts.entities import Enemy, Player
from scripts.entity_id import EntityIDGenerator
from scripts.hazards import HazardSystem
from scripts.input_buffer import InputBuffer
from scripts.item_blocks import PlayerItemBlocks
from scripts.level_cache import list_online_levels
from scripts.projectile_system import ProjectileSystem
from scripts.safe_start import safe_zones
from scripts.tilemap import Tilemap
from scripts.weapons.armory import ARMORY_WEAPONS, Armory

# Multiplayer modes
MODE_RACE = "race"  # PvP enabled; first player to touch the finish flag wins
MODE_COOP = "coop"  # No friendly fire; all connected players must reach the flag
VALID_MODES = (MODE_RACE, MODE_COOP)

# Default round durations at 60 Hz
DEFAULT_COUNTDOWN_TICKS = 180  # 3.0 s
DEFAULT_FINISH_TICKS = 240  # 4.0 s


class StubAnimation:
    """Minimal animation stub that satisfies PhysicsEntity.set_action() and Player.update()."""

    done = False
    frame = 0
    images = (None,)
    img_duration = 1

    def copy(self) -> StubAnimation:
        return StubAnimation()

    def update(self) -> None:
        pass

    def img(self) -> None:
        return None


class StubAssets(dict):
    """Dict subclass that auto-creates StubAnimation for any missing key."""

    def __missing__(self, key: str) -> StubAnimation:
        anim = StubAnimation()
        self[key] = anim
        return anim


class StubAudio:
    """No-op audio service for headless mode."""

    def play(self, *args: Any, **kwargs: Any) -> None:
        pass

    def play_combo(self, *args: Any, **kwargs: Any) -> int:
        return 0

    def reset_combo(self, *args: Any, **kwargs: Any) -> None:
        pass

    def trigger_ducking(self, **kwargs: Any) -> None:
        pass

    def play_music(self, *args: Any, **kwargs: Any) -> None:
        pass

    def stop_music(self, *args: Any, **kwargs: Any) -> None:
        pass

    def play_world_ambience(self, *args: Any, **kwargs: Any) -> None:
        pass

    def stop_ambience(self, *args: Any, **kwargs: Any) -> None:
        pass

    def set_underwater(self, *args: Any, **kwargs: Any) -> None:
        pass

    def set_wall_slide(self, *args: Any, **kwargs: Any) -> None:
        pass

    def update(self) -> None:
        pass


class StubCM:
    """Minimal CollectableManager stub for headless mode."""

    coins: int = 0
    gun: bool = False
    ammo: int = 0
    shield: int = 0
    moon_boots: int = 0
    coin_magnet: int = 0
    lucky_charm: int = 0


class HeadlessGame:
    """Server-side game that loads levels and runs the full world simulation.

    Provides the same interface that entities, ProjectileSystem and Tilemap
    expect from a game object, but with stubs for rendering/audio/UI systems.
    """

    MP_START_LIVES = 3
    AMMO_PICKUP_AMOUNT = 5  # extra shots for a held gun, rifle or stars (ammo pickups)

    def __init__(
        self,
        level: int = 0,
        mode: str = MODE_RACE,
        countdown_ticks: int = 0,
        finish_ticks: int = DEFAULT_FINISH_TICKS,
        auto_advance: bool = True,
        host_controlled: bool = False,
        start_weapon: str = "Default",
    ) -> None:
        if mode not in VALID_MODES:
            mode = MODE_RACE
        self.assets: Any = StubAssets()
        self.audio: Any = StubAudio()
        self.particles: List[Any] = []
        self.sparks: List[Any] = []
        self.screenshake: int = 0
        self.dead: int = 0
        self.transition: int = 0
        self.tick: int = 0
        self.cm: Any = StubCM()
        self.running: bool = True
        self.level: int = level
        self.mode: str = mode
        self.friendly_fire: bool = mode == MODE_RACE
        # Tools and tests only (server.py --start-weapon): everybody starts holding it
        self.start_weapon: str = start_weapon if start_weapon in ARMORY_WEAPONS else "Default"

        # Authoritative round loop state
        self.countdown_ticks: int = max(0, int(countdown_ticks))
        self.finish_ticks: int = max(0, int(finish_ticks))
        self.host_controlled: bool = bool(host_controlled)
        self.auto_advance: bool = False if self.host_controlled else auto_advance
        if self.host_controlled:
            self.phase: str = "lobby"
            self.round_timer: int = 0
        else:
            self.phase = "countdown" if self.countdown_ticks > 0 else "playing"
            self.round_timer = self.countdown_ticks
        self.round_elapsed: int = 0
        self.round_number: int = 1
        self.winner_id: Optional[int] = None
        self.finished_players: List[int] = []
        self.finish_times: Dict[int, int] = {}
        self.next_level: Optional[int] = None
        self.host_id: Optional[int] = None
        self.session_wins: Dict[int, int] = {}
        self.flags: List[pygame.Rect] = []

        # Input steps of network players this tick:
        # {player_id: [((dx, dy), [actions]), ...]}
        self._pending_steps: Dict[int, List[Tuple[Tuple[float, float], List[str]]]] = {}
        # Movement of players without steps (tests, tools): {player_id: (dx, dy)}
        self._pending_inputs: Dict[int, Tuple[float, float]] = {}
        # Per-player wall-jump grace trackers (matches client InputBuffer parity)
        self._input_buffers: Dict[int, InputBuffer] = {}

        # Initialize tilemap and load level
        self.tilemap = Tilemap(self)
        self._load_level(level)

    def _load_level(self, level: int) -> None:
        """Load level JSON, spawn enemies, extract flags and register collectables."""
        self.level = level
        path = f"data/maps/{level}.json"
        self.tilemap.load(path, load_entities=False)

        # Entity ID generator (enemies + projectiles share it; players get
        # their IDs from the server's ClientManager)
        self._id_gen = EntityIDGenerator.get()
        self._id_gen.reset(0)

        # Entity lists
        self.players: List[Player] = []
        self.enemies: List[Enemy] = []

        # Finish flags (goal rects)
        self.flags = [
            pygame.Rect(tile["pos"][0], tile["pos"][1], 16, 16)
            for tile in self.tilemap.extract([("flag", 0)], keep=True)
        ]

        # Extract spawn points (variant 0) and enemies (the other variants name their kind)
        self._spawn_points: List[List[float]] = []
        self._spawn_index: int = 0
        for spawner in self.tilemap.extract(SPAWNER_IDS, keep=False):
            if spawner["variant"] == 0:
                self._spawn_points.append(list(spawner["pos"]))
            else:
                kind = kind_for_variant(spawner["variant"])
                self.enemies.append(Enemy(self, spawner["pos"], (8, 15), self._id_gen.next_id(), kind=kind))

        # Mystery Item Blocks: every player has their own
        self.item_blocks = PlayerItemBlocks(self.tilemap)

        # Spikes, crumbling blocks, flame jets and moving elements.
        # Clock is locked to round_elapsed so server & clients stay in exact lockstep.
        self.hazards = HazardSystem(self.tilemap)
        self.hazards.clock = 0

        # Collectables with stable IDs (extraction order: coins, then ammo —
        # must mirror CollectableManager.load_collectables_from_tilemap)
        self.collectables: Dict[int, Dict[str, Any]] = {}
        self.collected_ids: List[int] = []
        next_cid = 0
        for kind, tile_key in (("coin", "coin"), ("ammo", "ammo")):
            for tile in self.tilemap.extract([(tile_key, 0)], keep=False):
                rect = pygame.Rect(tile["pos"][0], tile["pos"][1], 16, 16)
                self.collectables[next_cid] = {"kind": kind, "rect": rect}
                next_cid += 1

        # Checkpoints: each player respawns at the last one they reached
        self.checkpoints = find_checkpoints(self.tilemap)

        # The start, the banner and the flag are safe from enemies (scripts/safe_start.py)
        self.safe_zones = safe_zones(self.tilemap, self._spawn_points, self.checkpoints, self.flags)

        # Projectile system (server-authoritative)
        self.projectiles = ProjectileSystem(self)

    def next_level_id(self) -> int:
        """Next level in campaign order, wrapping back to the first after the finale."""
        levels = list_online_levels()
        if not levels:
            return self.level
        try:
            idx = levels.index(self.level)
            return levels[(idx + 1) % len(levels)]
        except ValueError:
            return levels[0]

    def prev_level_id(self) -> int:
        """Previous level in campaign order, wrapping to the finale from the first."""
        levels = list_online_levels()
        if not levels:
            return self.level
        try:
            idx = levels.index(self.level)
            return levels[(idx - 1) % len(levels)]
        except ValueError:
            return levels[0]

    def start_lives_for(self, player: Player) -> int:
        """Starting lives for a player (a worn Lucky Charm grants +1 life, as in single player)."""
        armory = getattr(player, "armory", None)
        bonus = 1 if armory is not None and armory.lucky_charm else 0
        return self.MP_START_LIVES + bonus

    def _fresh_run(self, player: Player) -> None:
        """A round start: full lives, no powerups and the Lucky Charm (if worn),
        as a fresh level start in single player (the round closes the blocks)."""
        player.clear_run_powerups()
        player.air_jumps = 0
        player.lives = self.start_lives_for(player)
        player.mp_lost_life = False  # for the no-death clear bonus
        armory = getattr(player, "armory", None)
        if armory is not None and armory.lucky_charm:
            player.grant_run_gear("Lucky Charm")
        if self.start_weapon != "Default":
            player.grant_run_weapon(self.start_weapon)

    def _reset_players_to_spawn(self) -> None:
        """Place all connected players cleanly on spawn points for a fresh round start."""
        self._spawn_index = 0
        for player in self.players:
            if self._spawn_points:
                pos = list(self._spawn_points[self._spawn_index % len(self._spawn_points)])
                self._spawn_index += 1
            else:
                pos = [50.0, 50.0]
            player.pos = list(pos)
            player.respawn_pos = list(pos)
            player.velocity = [0, 0]
            player.lives = self.start_lives_for(player)
            player.air_time = 0
            player.dashing = 0
            player.jumps = 1
            player.kick_side = 0
            player.breath = BREATH_FRAMES
            player.swim_cooldown = 0
            player.invulnerable = 0
            player.shoot_cooldown = 0
            player.grapple_point = None
            player.grapple_frames = 0
            player.rolling = False
            player.roll_angle = 0.0
            player.bubble = False
            self._fresh_run(player)
        self.item_blocks.reset()

    def start_round(self) -> bool:
        """Host starts the round from lobby -> countdown (or directly playing if 0s)."""
        if self.phase != "lobby" or not self.players:
            return False
        self._reset_players_to_spawn()
        self._pending_steps.clear()
        self._pending_inputs.clear()
        self.round_elapsed = 0
        if getattr(self, "hazards", None) is not None:
            self.hazards.restore()
            self.hazards.sync_clock(0)
        self.winner_id = None
        self.finished_players = []
        self.finish_times = {}
        self.next_level = None
        self.phase = "countdown" if self.countdown_ticks > 0 else "playing"
        self.round_timer = self.countdown_ticks
        return True

    def end_round(self) -> bool:
        """Host ends the active round (playing -> finished, or countdown -> lobby)."""
        if self.phase == "countdown":
            self._pending_steps.clear()
            self._pending_inputs.clear()
            self.phase = "lobby"
            self.round_timer = 0
            return True
        if self.phase == "playing":
            self._pending_steps.clear()
            self._pending_inputs.clear()
            self.phase = "finished"
            self.round_timer = 0 if self.host_controlled else self.finish_ticks
            self.next_level = self.next_level_id()
            if self.mode == MODE_RACE and self.finished_players:
                self.winner_id = self.finished_players[0]
            else:
                self.winner_id = None
            return True
        return False

    def advance_level(self, next_level: Optional[int] = None, *, increment_round: bool = True) -> int:
        """Load the next level while preserving all connected players and their Armories."""
        target = self.next_level_id() if next_level is None else next_level
        roster = [
            (p.id, getattr(p, "armory", None), getattr(p, "mp_name", f"P{p.id}"), getattr(p, "skin", 0))
            for p in self.players
        ]
        self._load_level(target)
        for pid, armory, pname, skin in roster:
            self.add_player(pid, armory=armory, name=pname, skin=skin)
        self._pending_steps.clear()
        self._pending_inputs.clear()
        if increment_round:
            self.round_number += 1
        self.round_elapsed = 0
        if getattr(self, "hazards", None) is not None:
            self.hazards.restore()
            self.hazards.sync_clock(0)
        self.winner_id = None
        self.finished_players = []
        self.finish_times = {}
        self.next_level = None
        if self.host_controlled:
            self.phase = "lobby"
            self.round_timer = 0
        else:
            self.phase = "countdown" if self.countdown_ticks > 0 else "playing"
            self.round_timer = self.countdown_ticks
        return target

    def replay_level(self) -> int:
        """Reload the current level cleanly for a rematch (enters lobby when host-controlled)."""
        return self.advance_level(self.level, increment_round=True)

    def select_level(self, target_level: int) -> bool:
        """Host switches the staged level while in lobby or finished results."""
        if self.phase not in ("lobby", "finished"):
            return False
        levels = list_online_levels()
        if levels and target_level not in levels:
            return False
        if target_level == self.level and self.phase == "lobby":
            return False
        self.advance_level(target_level, increment_round=(self.phase == "finished"))
        return True

    def set_mode(self, mode: str) -> bool:
        """Host switches Race/Co-op mode between rounds."""
        if self.phase not in ("lobby", "finished") or mode not in VALID_MODES:
            return False
        self.mode = mode
        self.friendly_fire = mode == MODE_RACE
        return True

    def add_player(
        self,
        player_id: int,
        armory: Optional[Armory] = None,
        name: str = "",
        skin: int = 0,
    ) -> Player:
        """Create a new player at the next available spawn point, bare-handed,
        with the `armory` (unlocks, upgrade levels, focus) and `skin` of their
        single-player save."""
        if self._spawn_points:
            pos = list(self._spawn_points[self._spawn_index % len(self._spawn_points)])
            self._spawn_index += 1
        else:
            pos = [50.0, 50.0]  # fallback

        player = Player(
            self,
            pos,
            (8, 15),
            player_id,
            lives=self.MP_START_LIVES,
            respawn_pos=list(pos),
        )
        player.skin = skin if isinstance(skin, int) and skin >= 0 else 0
        player.air_time = 0
        player.mp_coins = 0
        player.mp_name = name or f"P{player_id}"
        player.armory = armory if isinstance(armory, Armory) else Armory()
        self._fresh_run(player)
        if self.mode == MODE_COOP:  # the banners the team hoisted count for whoever comes later, too
            for cp in self.checkpoints:
                if cp.hoisted:
                    share_checkpoint(self.checkpoints, cp, [player])
        self.players.append(player)
        self._input_buffers[player_id] = InputBuffer()
        self.session_wins.setdefault(player_id, 0)

        # Keep self.player pointing at a valid entity (enemy AI + snapshot
        # compatibility); it is re-targeted per enemy during simulate_tick.
        if len(self.players) == 1:
            self.player = player

        return player

    def remove_player(self, player_id: int) -> Optional[Player]:
        """Remove a player by their network ID."""
        for i, p in enumerate(self.players):
            if p.id == player_id:
                removed = self.players.pop(i)
                self._input_buffers.pop(player_id, None)
                self.item_blocks.remove_player(player_id)
                if self.players:
                    self.player = self.players[0]
                if self.host_id == player_id:
                    self.host_id = self.players[0].id if self.players else None
                if not self.players and self.phase == "countdown":
                    if self.host_controlled:
                        self.phase = "lobby"
                        self.round_timer = 0
                    else:
                        self.round_timer = self.countdown_ticks
                elif self.phase == "playing":
                    self._check_round_complete()
                return removed
        return None

    def player_shoot(self, player: Player) -> bool:
        """Multiplayer shoot: the weapon the player found (run powerup) and
        its ammo. True if the weapon was used."""
        if getattr(player, "run_weapon", "Default") == "Default":
            return False
        result = player.shoot()
        return result is not None

    def _apply_action(self, player: Player, action: str) -> None:
        if action == "jump":
            ib = self._input_buffers.get(player.id)
            if ib is not None:
                ib._try_jump(player)
            else:
                player.jump()
        elif action == "dash":
            player.dash()
        elif action == "roll":
            player.roll()
        elif action == "shoot":
            self.player_shoot(player)
        elif action == "bubble" and self._has_rescuer(player):
            bubble.enter(player)  # by choice: no life, no powerup lost

    def award_coin(self, player_id: Optional[int], amount: int = 1) -> None:
        """Credit coins to a specific player (kill rewards)."""
        if player_id is None:
            return
        for p in self.players:
            if p.id == player_id:
                p.mp_coins += amount
                return

    def _rescuers(self) -> List[Player]:
        """Who can pop a bubble: the players in co-op still on their way to the flag."""
        if self.mode != MODE_COOP:
            return []
        return [p for p in self.players if not p.bubble and p.id not in self.finished_players]

    def _has_rescuer(self, player: Player) -> bool:
        """Whether a bubble would help `player`: a teammate is there to pop it."""
        return player.id not in self.finished_players and any(p is not player for p in self._rescuers())

    def _update_bubbles(self, player_steps: Dict[int, list]) -> None:
        """Co-op: float the fallen players to their teammates and pop the bubbles
        teammates touch. Without anybody left to do so (all fell, finished or
        left) the ones in bubbles start again from the checkpoint."""
        floating = [p for p in self.players if p.bubble]
        if not floating:
            return
        team = self._rescuers()
        for player in floating:
            mate = bubble.nearest(player, team)
            if mate is None:
                bubble.leave(player, player.respawn_pos)
                continue
            steps = player_steps.get(player.id) or []
            steer = steps[-1][0][0] if steps else 0
            bubble.drift(player, mate, self.tilemap, steer, push=any("jump" in actions for _, actions in steps))
            helper = bubble.popped_by(player, team)
            if helper is not None:
                bubble.leave(player, bubble.landing(player, helper, self.tilemap))
                player.invulnerable = bubble.GRACE

    def _respawn(self, player: Player, lose_life: bool) -> None:
        """Reset a player to their spawn point (or the last checkpoint they
        reached) with their powerups gone. Opened blocks stay opened: each
        opens once per round for everybody. In co-op, with a teammate still on
        the way, the player stays where they fell, in a bubble."""
        if lose_life:
            player.lives -= 1
            player.mp_lost_life = True
        if player.lives < 1:
            player.lives = self.start_lives_for(player)  # arena style: always back in
        player.clear_run_powerups()
        if self._has_rescuer(player):
            bubble.enter(player)
        else:
            player.pos = list(player.respawn_pos)
            # The last one fell: the whole team is back at the checkpoint
            if not any(p is not player for p in self._rescuers()):
                for mate in self.players:
                    if mate.bubble:
                        bubble.leave(mate, mate.respawn_pos)
        player.velocity = [0, 0]
        player.air_time = 0
        player.dashing = 0
        player.jumps = 1
        player.kick_side = 0
        player.air_jumps = 0
        player.rolling = False
        player.roll_angle = 0.0
        player.breath = BREATH_FRAMES
        player.swim_cooldown = 0
        player.invulnerable = 0

    def _nearest_player(self, enemy: Enemy) -> Optional[Player]:
        """Find the player closest to an enemy (AI targeting)."""
        best = None
        best_dist = float("inf")
        for p in self.players:
            d = abs(p.pos[0] - enemy.pos[0]) + abs(p.pos[1] - enemy.pos[1])
            if d < best_dist:
                best_dist = d
                best = p
        return best

    def _check_flags(self) -> None:
        """Record any players touching a finish flag this tick, then evaluate round end."""
        if not self.flags or not self.players:
            return
        for p in self.players:
            if p.id in self.finished_players or p.bubble:
                continue
            prect = p.rect()
            if any(prect.colliderect(flag) for flag in self.flags):
                self.finished_players.append(p.id)
                self.finish_times[p.id] = self.round_elapsed
                self._award_clear_bonus(p)
        self._check_round_complete()

    def _award_clear_bonus(self, player: Player) -> None:
        """Credit the level-clear bonus at the flag, as single player does on a clear
        (no new-best bonus: multiplayer keeps no best times)."""
        from scripts.collectableManager import level_clear_bonus

        armory = getattr(player, "armory", None)
        charm_level = armory.levels.get("Lucky Charm", 0) if armory is not None else 0
        no_death = not getattr(player, "mp_lost_life", False)
        bonus = level_clear_bonus(self.level, no_death=no_death, charm_level=charm_level)
        player.mp_coins += bonus["total"]

    def _check_round_complete(self) -> None:
        """Transition from playing -> finished once the mode's finish condition holds."""
        if self.phase != "playing" or not self.players:
            return
        if self.mode == MODE_RACE:
            if self.finished_players:
                self.winner_id = self.finished_players[0]
                self.session_wins[self.winner_id] = self.session_wins.get(self.winner_id, 0) + 1
                self.phase = "finished"
                self.round_timer = 0 if self.host_controlled else self.finish_ticks
                self.next_level = self.next_level_id()
        else:  # MODE_COOP
            if all(p.id in self.finished_players for p in self.players):
                self.winner_id = None
                for p in self.players:
                    self.session_wins[p.id] = self.session_wins.get(p.id, 0) + 1
                self.phase = "finished"
                self.round_timer = 0 if self.host_controlled else self.finish_ticks
                self.next_level = self.next_level_id()

    def simulate_tick(self) -> None:
        """Run one authoritative simulation tick (round phase, players, enemies,
        projectiles, collectables, flags, deaths/respawns)."""
        self.tick += 1

        # --- Lobby phase: wait for host to start the round ---
        if self.phase == "lobby":
            self._pending_steps.clear()
            self._pending_inputs.clear()
            self.particles.clear()
            self.sparks.clear()
            return

        # --- Countdown phase: hold everyone at spawn until GO ---
        if self.phase == "countdown":
            self._pending_steps.clear()
            self._pending_inputs.clear()
            if self.players:
                self.round_timer = max(0, self.round_timer - 1)
                if self.round_timer <= 0:
                    self.phase = "playing"
                    self.round_elapsed = 0
            else:
                if self.host_controlled:
                    self.phase = "lobby"
                    self.round_timer = 0
                else:
                    self.round_timer = self.countdown_ticks
            self.particles.clear()
            self.sparks.clear()
            return

        # --- Finished phase: freeze world while results display, then auto-advance ---
        if self.phase == "finished":
            self._pending_steps.clear()
            self._pending_inputs.clear()
            if self.round_timer > 0:
                self.round_timer -= 1
            if self.round_timer <= 0 and self.auto_advance:
                self.advance_level(self.next_level)
            self.particles.clear()
            self.sparks.clear()
            return

        self.round_elapsed += 1

        # Resolve per-player step lists and apply first-step actions (jump/dash/grapple)
        # BEFORE hazards.update, matching single-player & client prediction order so
        # jumping or grappling off a moving platform has zero misprediction.
        player_steps: dict[int, list] = {}
        for player in self.players:
            if self.mode == MODE_COOP and player.id in self.finished_players:
                player.invulnerable = 2
            steps = self._pending_steps.get(player.id)
            if steps is None:
                steps = [(self._pending_inputs.get(player.id, (0, 0)), [])]
            player_steps[player.id] = steps
            if steps and not player.bubble:
                for action in steps[0][1]:
                    self._apply_action(player, action)
                if player.bubble:
                    self._input_buffers[player.id].reset()

        # Hazards' clock (locked to round_elapsed), moving platforms, and crumbling blocks
        self.hazards.clock = self.round_elapsed - 1
        self.hazards.update([p for p in self.players if not p.bubble], enemies=self.enemies)

        # --- Players: one physics step per input + fatal fall / drowning ---
        for player in self.players:
            if player.bubble:
                continue
            steps = player_steps[player.id]
            ib = self._input_buffers.get(player.id)
            for idx, (movement, actions) in enumerate(steps):
                if idx > 0:
                    for action in actions:
                        self._apply_action(player, action)
                    if player.bubble:
                        if ib is not None:
                            ib.reset()
                        break
                was_wall_slide = player.wall_slide
                player.update(self.tilemap, movement)
                if ib is not None:
                    ib.after_step(player, was_wall_slide=was_wall_slide)
                # fell (out of the level or for too long) or drowned; spikes,
                # flames and enemies that hurt on touch cost a life in update
                # (Player.take_hit), the last one respawns below
                if player.air_time > AIR_TIME_FATAL or player.breath <= 0 or player.fell_out(self.tilemap):
                    self._respawn(player, lose_life=True)
                    if ib is not None:
                        ib.reset()
                    if player.bubble:
                        break
                else:
                    reached = touch_checkpoint(self.checkpoints, player)
                    if reached is not None and self.mode == MODE_COOP:
                        share_checkpoint(self.checkpoints, reached, self.players)
                    # head-bonk / dash into this player's own Item Blocks
                    self.item_blocks.check(player, self)
        self._update_bubbles(player_steps)
        # Whoever floats in a bubble is out of the world for everything below
        players = [p for p in self.players if not p.bubble]
        self._pending_steps.clear()
        self._pending_inputs.clear()
        # The global death counter is meaningless with per-player respawn.
        self.dead = 0

        # --- Enemies: AI targets nearest player; dash kills for everyone ---
        # (idle until at least one player is connected — Enemy.update and its
        # policy dereference game.player)
        if players and self.enemies:
            n_players = len(players)
            player_xy = [(p, p.pos[0], p.pos[1]) for p in players] if n_players > 1 else None
            only_player = players[0]
            dashing_players = [(p, p.rect()) for p in players if abs(p.dashing) >= DASH_MIN_ACTIVE_ABS]
            survivors: List[Enemy] = []
            for enemy in self.enemies:
                if player_xy is None:
                    target = only_player
                else:
                    ex, ey = enemy.pos[0], enemy.pos[1]
                    target = only_player
                    best_dist = float("inf")
                    for p, px, py in player_xy:
                        d = abs(px - ex) + abs(py - ey)
                        if d < best_dist:
                            best_dist = d
                            target = p
                self.player = target
                if enemy.update(self.tilemap, (0, 0)):
                    # Enemy.update credited the dash kill via award_coin
                    continue
                if dashing_players:
                    er = enemy.rect()
                    killed_by_other = False
                    for p, pr in dashing_players:
                        if p is not target and er.colliderect(pr):
                            self.award_coin(p.id)
                            killed_by_other = True
                            break
                    if killed_by_other:
                        continue
                survivors.append(enemy)
            self.enemies = survivors

        self.hazards.burn_enemies(self.enemies)

        # --- Projectiles (handles enemy hits, PvP hits in Race mode, tile impacts) ---
        self.projectiles.update(self.tilemap, players, self.enemies)

        # --- Respawn players whose last life a hit took ---
        for player in players:
            if player.lives < self.start_lives_for(player):
                player.mp_lost_life = True
            if player.lives < 1:
                self._respawn(player, lose_life=False)

        # --- Item Block pickups (each player grabs only their own) ---
        self.item_blocks.update([p for p in players if not p.bubble], self)

        # --- Collectable pickups (Coin Magnet pull + first player to touch wins) ---
        if self.collectables and players:
            player_bounds = []
            magnet_players = []
            for p in players:
                if p.bubble:  # fell this very tick
                    continue
                pr = p.rect()
                player_bounds.append((p, pr.left, pr.right, pr.top, pr.bottom))
                if p.gear_name() == "Coin Magnet":
                    magnet_players.append((p, pr))
            picked: Optional[List[int]] = None
            for cid, item in self.collectables.items():
                rect = item["rect"]
                if magnet_players and item["kind"] == "coin":
                    cx, cy = rect.centerx, rect.centery
                    best_pr = None
                    best_dist_sq = float(MAGNET_RADIUS * MAGNET_RADIUS)
                    for _mp, pr in magnet_players:
                        dx = pr.centerx - cx
                        dy = pr.centery - cy
                        d2 = dx * dx + dy * dy
                        if 0 < d2 <= best_dist_sq:
                            best_dist_sq = d2
                            best_pr = pr
                    if best_pr is not None:
                        best_dist = best_dist_sq**0.5
                        dx, dy = best_pr.centerx - cx, best_pr.centery - cy
                        step = min(MAGNET_PULL_SPEED, best_dist)
                        fx = item.setdefault("fx", float(rect.x)) + dx / best_dist * step
                        fy = item.setdefault("fy", float(rect.y)) + dy / best_dist * step
                        item["fx"], item["fy"] = fx, fy
                        rect.x, rect.y = round(fx), round(fy)
                rx, ry = rect.x, rect.y
                rr, rb = rx + rect.w, ry + rect.h
                for p, pl, pr_r, pt, pb in player_bounds:
                    if rx < pr_r and rr > pl and ry < pb and rb > pt:
                        if item["kind"] == "coin":
                            p.mp_coins += 1
                        elif p.run_weapon in ("Gun", "Rifle", "Ninja Stars"):
                            p.run_ammo += self.AMMO_PICKUP_AMOUNT
                        if picked is None:
                            picked = []
                        picked.append(cid)
                        break
            if picked is not None:
                for cid in picked:
                    del self.collectables[cid]
                    self.collected_ids.append(cid)

        # --- Goal flag evaluation ---
        self._check_flags()

        # --- Per-frame cleanup (visual-only state has no server meaning) ---
        self.particles = []
        self.sparks = []
        self.screenshake = max(0, self.screenshake - 1)


__all__ = ["HeadlessGame"]
