from __future__ import annotations

import os
from typing import Any, Dict, List, Tuple

from game import Game
from scripts.checkpoints import touch as touch_checkpoint
from scripts.feature_extractor import FeatureExtractor
from scripts.reward_shaper import RewardShaper, StepMetrics
from scripts.rng_service import RNGService


class _SilentAudio:
    """Zero-overhead no-op audio stub for headless RL environments."""

    def play(self, *args: Any, **kwargs: Any) -> None:
        pass

    def play_combo(self, *args: Any, **kwargs: Any) -> int:
        return 0

    def reset_combo(self, *args: Any, **kwargs: Any) -> None:
        pass

    def trigger_ducking(self, *args: Any, **kwargs: Any) -> None:
        pass

    def play_music(self, *args: Any, **kwargs: Any) -> None:
        pass

    def stop_music(self, *args: Any, **kwargs: Any) -> None:
        pass

    def play_loop(self, *args: Any, **kwargs: Any) -> None:
        pass

    def play_world_ambience(self, *args: Any, **kwargs: Any) -> None:
        pass

    def stop_ambience(self, *args: Any, **kwargs: Any) -> None:
        pass

    def set_underwater(self, *args: Any, **kwargs: Any) -> None:
        pass

    def set_wall_slide(self, *args: Any, **kwargs: Any) -> None:
        pass

    def dim_music(self, *args: Any, **kwargs: Any) -> None:
        pass

    def apply_volumes(self) -> None:
        pass

    def update(self) -> None:
        pass


class _SilentReplay:
    """Zero-overhead no-op replay stub for headless RL environments."""

    recording = None

    def on_level_load(self, *args: Any, **kwargs: Any) -> None:
        pass


BASIC_ACTIONS: List[List[str]] = [
    [],  # 0: No-op
    ["left"],  # 1: Left
    ["right"],  # 2: Right
    ["jump"],  # 3: Jump
    ["left", "jump"],  # 4: Left+Jump
    ["right", "jump"],  # 5: Right+Jump
    ["dash"],  # 6: Dash
    ["shoot"],  # 7: Shoot
]

EXTENDED_ACTIONS: List[List[str]] = [
    [],  # 0: No-op
    ["left"],  # 1: Left
    ["right"],  # 2: Right
    ["jump"],  # 3: Jump
    ["left", "jump"],  # 4: Left+Jump
    ["right", "jump"],  # 5: Right+Jump
    ["left", "dash"],  # 6: Left+Dash
    ["right", "dash"],  # 7: Right+Dash
    ["dash"],  # 8: Dash (facing)
    ["shoot"],  # 9: Shoot
    ["left", "roll"],  # 10: Left+Roll
    ["right", "roll"],  # 11: Right+Roll
]


class TrainingEnv:
    """High-throughput RL environment wrapper for the Ninja Game.

    Optimizations over the legacy wrapper:
      - Headless stub audio & replay (eliminates WAV resampling & replay overhead).
      - Fast in-memory level reset (restores extracted tiles/hazards without disk JSON reload).
      - Zero-allocation observation & reward extraction directly from live game state
        (eliminates per-step SnapshotService + 625-int Mersenne Twister copies).
      - Optional ``fast_sim=True`` skips purely cosmetic systems (clouds, particles,
        leaves, animation ticks) while keeping collision/entity physics identical.
      - Supports rich egocentric vector observations (``obs_mode="vector"``),
        potential-based progress reward shaping (``shaped_rewards=True``),
        ``action_repeat`` (frame skip), and extended directional actions.
    """

    def __init__(
        self,
        seed: int = 42,
        level_id: int = 0,
        max_steps: int = 3600,
        *,
        headless: bool = True,
        fast_sim: bool = True,
        obs_mode: str = "dict",
        shaped_rewards: bool = False,
        action_repeat: int = 1,
        action_space: str = "basic",
        reward_config: Dict[str, Any] | None = None,
        enemy_active_radius: float | None = 480.0,
    ):
        self.seed_val = seed
        self.level_id = level_id
        self.max_steps = max_steps
        self.steps = 0
        self.headless = headless
        self.fast_sim = fast_sim and headless
        self.obs_mode = obs_mode
        self.action_repeat = max(1, int(action_repeat))
        self.enemy_active_radius = enemy_active_radius

        if headless:
            os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
            os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
            self.game = Game(fullscreen=False, audio=_SilentAudio(), replay=_SilentReplay(), level=level_id)
        else:
            self.game = Game(fullscreen=False, level=level_id)

        self._loaded_level: int | None = level_id
        self.extractor = FeatureExtractor()
        self.reward_shaper = RewardShaper(config=reward_config, shaped=shaped_rewards)
        self._prev_metrics: StepMetrics = (0, 0, 0, 0.0, 0)
        self._base_coins: int = self.game.cm.coins

        self.action_map = EXTENDED_ACTIONS if action_space == "extended" else BASIC_ACTIONS
        self.n_actions = len(self.action_map)
        self.obs_size = self.extractor.vector_size

    def _capture_metrics(self) -> StepMetrics:
        g = self.game
        p = g.player
        dist, cps = (
            self.extractor.goal_distance(g, p.id) if self.reward_shaper.config["progress_scale"] != 0.0 else (0.0, 0)
        )
        return (g.cm.coins, p.lives, len(g.enemies), dist, cps)

    def _extract_obs(self, entity_id: int) -> Any:
        if self.obs_mode == "vector":
            return self.extractor.extract_vector(self.game, entity_id=entity_id)
        return self.extractor.extract_from_game(self.game, entity_id=entity_id)

    def _fast_step_tick(self) -> None:
        """Advance simulation by one tick skipping purely visual systems."""
        g = self.game
        g.tick += 1
        g.screenshake = 0

        # Active-radius culling: enemies far beyond SIGHT_X (336 px) cannot see,
        # shoot, or touch the player; skipping their per-tick physics & platform
        # carry gives 4-8x throughput on large levels (disable with enemy_active_radius=None).
        radius = self.enemy_active_radius
        if radius is not None and g.enemies:
            px, py = g.player.pos[0], g.player.pos[1]
            active_enemies = [e for e in g.enemies if abs(e.pos[0] - px) <= radius and abs(e.pos[1] - py) <= radius]
        else:
            active_enemies = None

        hazards = g.hazards
        if hazards is not None:
            if hazards._has_update_work:
                hazards.update(g.players, None, enemies=active_enemies if active_enemies is not None else g.enemies)
            else:
                hazards.clock += 1

        g.projectiles.update(g.tilemap, g.players, g.enemies)

        if active_enemies is not None:
            for enemy in active_enemies.copy():
                if enemy.update(g.tilemap, (0, 0)):
                    g.enemies.remove(enemy)
                    active_enemies.remove(enemy)
            if hazards is not None and (hazards.jets or hazards.saws) and active_enemies:
                hazards.burn_enemies(active_enemies, None)
                # Sync any burned enemies out of g.enemies
                g.enemies[:] = [e for e in g.enemies if e.alive]
        else:
            for enemy in g.enemies.copy():
                if enemy.update(g.tilemap, (0, 0)):
                    g.enemies.remove(enemy)
            if hazards is not None and (hazards.jets or hazards.saws):
                hazards.burn_enemies(g.enemies, None)

        if not g.dead:
            move_x = g.movement[1] - g.movement[0]
            for idx, player in enumerate(g.players):
                if idx == g.playerID:
                    player.update(g.tilemap, (move_x, 0))
                else:
                    player.update(g.tilemap, (0, 0))
            if not g.dead and g.checkpoints:
                for player in g.players:
                    touch_checkpoint(g.checkpoints, player)

        # Coin / ammo / heart pickups without per-coin animation overhead
        p_rect = g.player.rect()
        cm = g.cm
        coins = cm.coin_list
        if coins:
            hit_coins = [c for c in coins if p_rect.colliderect(c.rect)]
            if hit_coins:
                for coin in hit_coins:
                    coins.remove(coin)
                    cm.coins += 1
        ammo_list = getattr(cm, "ammo_pickups", None)
        if ammo_list:
            hit_ammo = [a for a in ammo_list if p_rect.colliderect(a.rect)]
            if hit_ammo:
                for ammo in hit_ammo:
                    ammo_list.remove(ammo)
                    cm.ammo += 5
        hearts = getattr(cm, "hearts", None)
        if hearts:
            hit_hearts = [h for h in hearts if p_rect.colliderect(h.rect)]
            if hit_hearts:
                for heart in hit_hearts:
                    hearts.remove(heart)
                    if g.player.lives < g.start_lives:
                        g.player.lives += 1

        # Clear cosmetic spark/particle buffers if anything appended to them
        if g.particles:
            g.particles.clear()
        if g.sparks:
            g.sparks.clear()

        for flag_rect in g.flags:
            if p_rect.colliderect(flag_rect):
                g.endpoint = True
                break

    def reset(self, seed: int | None = None) -> Any:
        """Reset environment to initial state (in-memory fast restore when level unchanged)."""
        if seed is not None:
            self.seed_val = seed
        self.steps = 0

        RNGService.get().seed(self.seed_val)
        g = self.game
        g.cm.coins = g.cm.safe_coins = self._base_coins

        # Fast in-memory restore avoids re-parsing JSON and rebuilding Atmosphere/images
        reuse = self._loaded_level == self.level_id and bool(g.players)
        if reuse:
            # Reset player respawn_pos to level_start so checkpoints from previous episode don't leak
            if g.level_start is not None:
                for pl in g.players:
                    pl.respawn_pos = list(g.level_start)
                    pl.invulnerable = 0
                    pl.dashing = 0
                    pl.jumps = 1
                    pl.air_jumps = 0
                    pl.kick_side = 0
                    pl.wall_slide = False
                    pl.rolling = False
                    pl.roll_angle = 0.0
                    pl.flip = False
                    pl.grapple_point = None
                    pl.shoot_cooldown = 0
            g.boss_beaten = g.boss_met = False  # an episode starts before the boss fight
            g.load_level(self.level_id, lives=3, respawn=True)
            g.hearts_taken = set()
            for cp in g.checkpoints:
                cp.reached = False
        else:
            g.load_level(self.level_id, lives=3, respawn=False)
            self._loaded_level = self.level_id

        # Disable cosmetic dust/feedback in headless fast_sim mode
        if self.fast_sim:
            for pl in g.players:
                pl.FEEDBACK = False

        if not g.players:
            self._prev_metrics = (0, 0, 0, 0.0, 0)
            self.reward_shaper.reset(None)
            return self.extractor._empty_observation() if self.obs_mode == "dict" else self.extractor.extract_vector(g)

        self._prev_metrics = self._capture_metrics()
        self.reward_shaper.reset(self._prev_metrics[3])
        return self._extract_obs(g.player.id)

    def step(self, action_idx: int) -> Tuple[Any, float, bool, Dict[str, Any]]:
        """Advance simulation by ``action_repeat`` ticks and return (obs, reward, done, info)."""
        if 0 <= action_idx < self.n_actions:
            inputs = self.action_map[action_idx]
        else:
            inputs = []

        g = self.game
        p = g.player
        done = False
        level_cleared = False
        player_dead = False
        total_reward = 0.0

        # Tap inputs (jump/dash/shoot/roll) fire on the first frame of an action_repeat burst;
        # movement holds (left/right) stay active across all repeat frames.
        hold_inputs = [k for k in inputs if k in ("left", "right")] if self.action_repeat > 1 else inputs

        for k in range(self.action_repeat):
            self.steps += 1
            frame_inputs = inputs if k == 0 else hold_inputs
            # Support directional dash ("left"+"dash" -> face left before dash!)
            if "dash" in frame_inputs:
                if "left" in frame_inputs:
                    p.flip = True
                elif "right" in frame_inputs:
                    p.flip = False

            g.apply_inputs(frame_inputs)
            if self.fast_sim:
                self._fast_step_tick()
            else:
                g.step()

            if p.lives <= 0 or g.dead:
                done = True
                player_dead = True
            if g.endpoint:
                done = True
                level_cleared = True
            if self.steps >= self.max_steps:
                done = True

            curr_metrics = self._capture_metrics()
            step_info = {
                "agent_id": p.id,
                "done": done,
                "level_cleared": level_cleared,
                "player_dead": player_dead,
            }
            total_reward += self.reward_shaper.calculate_fast(self._prev_metrics, curr_metrics, step_info)
            self._prev_metrics = curr_metrics
            if done:
                break

        obs = self._extract_obs(p.id)
        info = {
            "agent_id": p.id,
            "lives": p.lives,
            "coins": g.cm.coins,
            "tick": self.steps,
            "done": done,
            "level_cleared": level_cleared,
            "player_dead": player_dead,
        }
        return obs, total_reward, done, info
