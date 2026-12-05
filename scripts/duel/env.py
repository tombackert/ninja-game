"""High-throughput RL Environment for Shadow Duel (single + persistent multi-core workers).

Features:
  - Identical physics to live playable DuelState (`DuelSim`).
  - Realistic human cadence: `action_repeat=4` (15 Hz decisions) + configurable
    `reaction_delay` (observation lag in decisions, e.g., 2 decisions = 133 ms).
  - Supports training against any scripted bot, a weighted bot mixture, or
    frozen neural policy checkpoints (Fictitious Self-Play / League).
  - Rich combat & human-likeness telemetry (parries, clashes, stomps, counters,
    wall-jumps, direction-flip jitter, action diversity).
"""

from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Sequence, Tuple

import numpy as np

from scripts.duel.actions import (
    ACT_DASH_LEFT,
    ACT_DASH_RIGHT,
    ACT_IDLE,
    ACT_LEFT,
    ACT_LEFT_JUMP,
    ACT_RIGHT,
    ACT_RIGHT_JUMP,
    ACT_ROLL_LEFT,
    ACT_ROLL_RIGHT,
    ACT_SLASH_LEFT,
    ACT_SLASH_RIGHT,
    ACT_STAR_LEFT,
    ACT_STAR_RIGHT,
    N_ACTIONS,
)
from scripts.duel.arena import ARENAS
from scripts.duel.bots import DuelBot, make_bot
from scripts.duel.obs import (
    HIST_LEN,
    OBS_DIM,
    canonical_dir,
    canonical_to_world_action,
    extract_duel_obs,
    legal_action_mask,
)
from scripts.duel.sim import DUEL_MAX_HP, DuelSim

_MOVE_DIR = {
    ACT_LEFT: -1,
    ACT_LEFT_JUMP: -1,
    ACT_DASH_LEFT: -1,
    ACT_ROLL_LEFT: -1,
    ACT_RIGHT: 1,
    ACT_RIGHT_JUMP: 1,
    ACT_DASH_RIGHT: 1,
    ACT_ROLL_RIGHT: 1,
}


@dataclass
class DuelRewardConfig:
    """Configurable reward shaping for v1 (basic) vs v2/v3 (humanized + stylish)."""

    win: float = 6.0
    loss: float = -6.0
    draw: float = -1.5
    hit_dealt: float = 1.6
    hit_taken: float = -1.5
    parry_bonus: float = 0.0
    clash_bonus: float = 0.0
    stomp_bonus: float = 0.0
    counter_bonus: float = 0.0
    wall_jump_bonus: float = 0.0
    whiff_penalty: float = 0.0
    jitter_penalty: float = 0.0
    spam_penalty: float = 0.0
    approach_scale: float = 0.002
    time_penalty: float = -0.002
    stall_penalty: float = 0.0
    retreat_far_penalty: float = 0.0


# v1 baseline: simple win/loss + hit rewards (intentionally minimal so we can diagnose policy bottlenecks!)
REWARD_V1 = DuelRewardConfig()

# v2/v3 engineered: crisp win/hit rewards, anti-stall engagement, zero farming traps!
REWARD_V2 = DuelRewardConfig(
    win=12.0,
    loss=-12.0,
    draw=-8.0,
    hit_dealt=3.0,
    hit_taken=-2.5,
    parry_bonus=0.65,
    clash_bonus=0.20,
    stomp_bonus=0.60,
    counter_bonus=0.50,
    wall_jump_bonus=0.0,  # zero wall-jump farming!
    whiff_penalty=-0.01,
    jitter_penalty=-0.025,  # ONLY applied on immediate consecutive L<->R flip!
    spam_penalty=-0.02,
    approach_scale=0.012,
    time_penalty=-0.008,
    stall_penalty=-0.04,
    retreat_far_penalty=-0.03,
)


OpponentFn = Callable[[DuelSim, int, np.ndarray], int]


class DuelEnv:
    """Single-agent gym-style RL environment for Shadow Duel (controls fighter 0 or 1)."""

    def __init__(
        self,
        *,
        arena_ids: Sequence[int] = (0, 1, 2),
        action_repeat: int = 4,
        reaction_delay: int = 1,
        max_ticks: int = 1800,
        reward_cfg: DuelRewardConfig | None = None,
        opponent_bot: str = "rusher",
        canonical: bool = True,
        seed: int = 0,
    ) -> None:
        self.arena_ids = tuple(arena_ids) if arena_ids else tuple(a.id for a in ARENAS)
        self.action_repeat = max(1, int(action_repeat))
        self.reaction_delay = max(0, int(reaction_delay))
        self.max_ticks = max_ticks
        self.reward_cfg = reward_cfg or REWARD_V1
        self.canonical = canonical
        self.obs_size = OBS_DIM
        self.n_actions = N_ACTIONS

        self.rng = random.Random(seed)
        self.sim = DuelSim(arena_id=self.arena_ids[0], record_fx=False, max_ticks=max_ticks)
        self.agent_id: int = 0
        self.opp_bot: Optional[DuelBot] = make_bot(opponent_bot, seed=seed + 999) if opponent_bot else None
        self.opp_policy: Optional[OpponentFn] = None
        self.opp_name: str = opponent_bot

        self._obs_buf = np.zeros(OBS_DIM, dtype=np.float32)
        self._opp_obs_buf = np.zeros(OBS_DIM, dtype=np.float32)
        self._agent_hist: deque[int] = deque(maxlen=HIST_LEN)
        self._opp_hist: deque[int] = deque(maxlen=HIST_LEN)
        self._obs_queue: deque[Tuple[np.ndarray, int]] = deque(maxlen=self.reaction_delay + 1)
        self._opp_obs_queue: deque[Tuple[np.ndarray, int]] = deque(maxlen=self.reaction_delay + 1)

        # Episode telemetry
        self._last_move_dir: int = 0
        self._direction_flips: int = 0
        self._same_attack_streak: int = 0
        self._last_action: int = ACT_IDLE
        self._decisions: int = 0
        self._action_counts = np.zeros(N_ACTIONS, dtype=np.int32)
        self._no_hit_decisions: int = 0
        self._prev_dist: float = 0.0

    def set_opponent_bot(self, bot_name: str) -> None:
        self.opp_policy = None
        self.opp_bot = make_bot(bot_name, seed=self.rng.randrange(2**31))
        self.opp_name = bot_name

    def set_opponent_policy(self, policy_fn: OpponentFn, name: str = "self_play") -> None:
        self.opp_bot = None
        self.opp_policy = policy_fn
        self.opp_name = name

    def reset(
        self,
        *,
        seed: int | None = None,
        arena_id: int | None = None,
        swap_sides: bool | None = None,
    ) -> np.ndarray:
        if seed is not None:
            self.rng.seed(seed)
        chosen_arena = arena_id if arena_id is not None else self.rng.choice(self.arena_ids)
        swap = swap_sides if swap_sides is not None else bool(self.rng.getrandbits(1))
        self.agent_id = 0
        self.sim.reset(arena_id=chosen_arena, swap_spawns=swap, hp=DUEL_MAX_HP)
        if self.opp_bot is not None:
            self.opp_bot.reset(self.rng.randrange(2**31))

        self._agent_hist.clear()
        self._opp_hist.clear()
        self._last_move_dir = 0
        self._direction_flips = 0
        self._same_attack_streak = 0
        self._last_action = ACT_IDLE
        self._decisions = 0
        self._action_counts.fill(0)
        self._no_hit_decisions = 0

        f0, f1 = self.sim.fighters
        self._prev_dist = math.hypot(f1.cx - f0.cx, f1.cy - f0.cy)

        d0 = canonical_dir(self.sim, 0) if self.canonical else 1
        d1 = canonical_dir(self.sim, 1) if self.canonical else 1
        obs0 = extract_duel_obs(self.sim, 0, self._agent_hist, canonical=self.canonical).copy()
        obs1 = extract_duel_obs(self.sim, 1, self._opp_hist, canonical=self.canonical).copy()
        self._obs_queue.clear()
        self._opp_obs_queue.clear()
        for _ in range(self.reaction_delay + 1):
            self._obs_queue.append((obs0, d0))
            self._opp_obs_queue.append((obs1, d1))
        return obs0

    def action_mask(self, fighter_id: int = 0) -> np.ndarray:
        """Legal action mask for `fighter_id` at the current tick."""
        return legal_action_mask(self.sim, fighter_id)

    def _choose_opponent_action(self) -> int:
        if self.opp_policy is not None:
            opp_obs, opp_dir = self._opp_obs_queue[0]
            raw_act = int(self.opp_policy(self.sim, 1, opp_obs))
            return canonical_to_world_action(raw_act, opp_dir) if self.canonical else raw_act
        if self.opp_bot is not None:
            return int(self.opp_bot.act(self.sim, 1))
        return ACT_IDLE

    def step(self, action: int) -> Tuple[np.ndarray, float, bool, Dict[str, Any]]:
        _, seen_dir = self._obs_queue[0]
        act0 = canonical_to_world_action(int(action), seen_dir) if self.canonical else int(action)
        act1 = self._choose_opponent_action()
        self._agent_hist.append(act0)
        self._opp_hist.append(act1)
        self._decisions += 1
        self._action_counts[act0] += 1

        cfg = self.reward_cfg
        reward = cfg.time_penalty

        # Human-like movement smoothness: penalize ONLY immediate consecutive L<->R micro-jitter
        # (never penalize intentional turnarounds after an attack, jump, or pause!)
        cur_dir = _MOVE_DIR.get(act0, 0)
        if cur_dir != 0 and self._last_move_dir != 0 and cur_dir == -self._last_move_dir:
            self._direction_flips += 1
            reward += cfg.jitter_penalty
        self._last_move_dir = cur_dir

        # Penalize mindless consecutive spam of the exact same attack action
        is_attack = act0 in (
            ACT_DASH_LEFT,
            ACT_DASH_RIGHT,
            ACT_SLASH_LEFT,
            ACT_SLASH_RIGHT,
            ACT_STAR_LEFT,
            ACT_STAR_RIGHT,
        )
        if is_attack and act0 == self._last_action:
            self._same_attack_streak += 1
            if self._same_attack_streak >= 2:
                reward += cfg.spam_penalty
        else:
            self._same_attack_streak = 0
        self._last_action = act0

        # Step physics for `action_repeat` frames
        dealt = taken = parries = clashes = stomps = counters = wjs = whiffs = 0
        for k in range(self.action_repeat):
            summary = self.sim.step_tick(act0, act1, is_tap=(k == 0))
            dealt += summary.hits[0]
            taken += summary.hits[1]
            parries += summary.parries[0]
            clashes += summary.clashes
            stomps += summary.stomps[0]
            counters += summary.counters[0]
            wjs += summary.wall_jumps[0]
            whiffs += summary.whiff_slash[0] + summary.whiff_dash[0]
            if self.sim.done:
                break

        reward += dealt * cfg.hit_dealt
        reward += taken * cfg.hit_taken
        reward += parries * cfg.parry_bonus
        reward += clashes * cfg.clash_bonus
        reward += stomps * cfg.stomp_bonus
        reward += counters * cfg.counter_bonus
        reward += wjs * cfg.wall_jump_bonus
        reward += whiffs * cfg.whiff_penalty

        # Mild engagement shaping when far apart & stall/retreat penalties to prevent passive kiting
        f0, f1 = self.sim.fighters
        curr_dist = math.hypot(f1.cx - f0.cx, f1.cy - f0.cy)
        if dealt > 0 or taken > 0:
            self._no_hit_decisions = 0
        else:
            self._no_hit_decisions += 1
            if curr_dist > 65.0 and f1.invulnerable == 0 and cfg.approach_scale != 0.0:
                reward += max(-0.06, min(0.06, (self._prev_dist - curr_dist) * cfg.approach_scale))
            if (
                curr_dist > 110.0
                and curr_dist > self._prev_dist + 0.5
                and f1.invulnerable == 0
                and cfg.retreat_far_penalty != 0.0
            ):
                reward += cfg.retreat_far_penalty
            if self._no_hit_decisions > 45 and cfg.stall_penalty != 0.0:
                reward += cfg.stall_penalty
        self._prev_dist = curr_dist

        done = self.sim.done
        if done:
            if self.sim.winner == 0:
                reward += cfg.win
            elif self.sim.winner == 1:
                reward += cfg.loss
            else:
                reward += cfg.draw

        # Push fresh observations into reaction-delay queues
        d0 = canonical_dir(self.sim, 0) if self.canonical else 1
        d1 = canonical_dir(self.sim, 1) if self.canonical else 1
        fresh0 = extract_duel_obs(self.sim, 0, self._agent_hist, canonical=self.canonical).copy()
        fresh1 = extract_duel_obs(self.sim, 1, self._opp_hist, canonical=self.canonical).copy()
        self._obs_queue.append((fresh0, d0))
        self._opp_obs_queue.append((fresh1, d1))
        obs = self._obs_queue[0][0]

        info: Dict[str, Any] = {}
        if done:
            probs = self._action_counts / max(1, int(self._action_counts.sum()))
            nz = probs[probs > 0]
            entropy = float(-(nz * np.log(nz)).sum()) if len(nz) else 0.0
            info = {
                "winner": self.sim.winner,
                "win": 1.0 if self.sim.winner == 0 else 0.0,
                "loss": 1.0 if self.sim.winner == 1 else 0.0,
                "draw": 1.0 if self.sim.winner == -1 else 0.0,
                "hp_self": f0.hp,
                "hp_opp": f1.hp,
                "hp_diff": f0.hp - f1.hp,
                "ticks": self.sim.tick,
                "decisions": self._decisions,
                "parries": f0.parries,
                "clashes": f0.clashes,
                "stomps": f0.stomps,
                "dash_hits": f0.dash_hits,
                "slash_hits": f0.slash_hits,
                "star_hits": f0.star_hits,
                "counter_hits": f0.counter_hits,
                "wall_jumps": f0.wall_jumps,
                "whiffs": f0.whiffed_slashes + f0.whiffed_dashes,
                "flip_rate": self._direction_flips / max(1, self._decisions),
                "action_entropy": entropy,
                "opponent": self.opp_name,
                "arena_id": self.sim.arena.id,
            }

        return obs, float(reward), done, info
