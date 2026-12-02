from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from scripts.snapshot import SimulationSnapshot

# Metrics tuple used by calculate_fast: (score, lives, enemy_count, goal_dist, checkpoints_reached)
StepMetrics = Tuple[int, int, int, float, int]

DEFAULT_CONFIG: Dict[str, float] = {
    "survival_reward": 0.01,  # Legacy default (preserved for backward compatibility)
    "death_penalty": -10.0,
    "win_reward": 100.0,
    "coin_reward": 1.0,
    "damage_penalty": -1.0,
    "enemy_kill_reward": 5.0,
    "progress_scale": 0.0,  # Enabled in SHAPED_CONFIG
    "checkpoint_reward": 0.0,
    "time_penalty": 0.0,
}

# Dense, non-exploitable reward config for actually training effective RL agents:
# removes the standing-still survival exploit and rewards goal progress + checkpoints.
SHAPED_CONFIG: Dict[str, float] = {
    "survival_reward": 0.0,
    "time_penalty": -0.004,
    "progress_scale": 0.04,  # per pixel closer to finish flag (best-so-far potential)
    "checkpoint_reward": 6.0,
    "death_penalty": -15.0,
    "win_reward": 50.0,
    "coin_reward": 0.5,
    "damage_penalty": -4.0,
    "enemy_kill_reward": 2.0,
}


class RewardShaper:
    """Calculates RL rewards from state transitions.

    Supports both the legacy snapshot API (``calculate``) and a zero-allocation
    fast path (``calculate_fast``) used by the optimized ``TrainingEnv``.
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None, *, shaped: bool = False):
        base = SHAPED_CONFIG if shaped else DEFAULT_CONFIG
        self.config: Dict[str, float] = dict(base)
        if config:
            self.config.update(config)
        self._best_goal_dist: Optional[float] = None

    def reset(self, initial_goal_dist: Optional[float] = None) -> None:
        """Reset episode-level potential tracking (best progress toward flag)."""
        self._best_goal_dist = initial_goal_dist

    def calculate(
        self,
        prev_snap: SimulationSnapshot,
        current_snap: SimulationSnapshot,
        info: Dict[str, Any],
    ) -> float:
        """Legacy snapshot-based reward calculation (backward compatible)."""
        agent_id = info.get("agent_id", 0)
        prev_lives = next((p.lives for p in prev_snap.players if p.id == agent_id), 0)
        curr_lives = next((p.lives for p in current_snap.players if p.id == agent_id), 0)
        prev_m: StepMetrics = (prev_snap.score, prev_lives, len(prev_snap.enemies), 0.0, 0)
        curr_m: StepMetrics = (current_snap.score, curr_lives, len(current_snap.enemies), 0.0, 0)
        return self.calculate_fast(prev_m, curr_m, info)

    def calculate_fast(
        self,
        prev_m: StepMetrics,
        curr_m: StepMetrics,
        info: Dict[str, Any],
    ) -> float:
        """Zero-allocation reward computation from compact scalar metrics."""
        cfg = self.config
        reward = cfg["survival_reward"] + cfg["time_penalty"]

        if info.get("done"):
            if info.get("level_cleared"):
                reward += cfg["win_reward"]
            elif info.get("player_dead"):
                reward += cfg["death_penalty"]

        # Coins collected
        if curr_m[0] > prev_m[0]:
            reward += (curr_m[0] - prev_m[0]) * cfg["coin_reward"]

        # Lives lost
        if curr_m[1] < prev_m[1]:
            reward += (prev_m[1] - curr_m[1]) * cfg["damage_penalty"]

        # Enemy kills
        if curr_m[2] < prev_m[2]:
            reward += (prev_m[2] - curr_m[2]) * cfg["enemy_kill_reward"]

        # Monotonic best-so-far progress toward the finish flag (prevents oscillation farming)
        p_scale = cfg["progress_scale"]
        if p_scale != 0.0:
            curr_dist = curr_m[3]
            if self._best_goal_dist is None:
                self._best_goal_dist = prev_m[3]
            if curr_dist < self._best_goal_dist:
                reward += (self._best_goal_dist - curr_dist) * p_scale
                self._best_goal_dist = curr_dist

        # Checkpoint reached bonus
        if curr_m[4] > prev_m[4] and cfg["checkpoint_reward"] != 0.0:
            reward += (curr_m[4] - prev_m[4]) * cfg["checkpoint_reward"]

        return float(reward)
