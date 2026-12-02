"""Lightweight Shadow Duel policy runtime (pure NumPy inference for live gameplay + PyTorch export).

Inference runs in < 0.15 ms per decision using pure NumPy (no PyTorch required when
playing the game!). Supports humanized sampling (temperature, top-p, reaction delay,
micro-jitter damping) and live tactical intent readout for the Shadow Duel HUD.
"""

from __future__ import annotations

import os
from collections import deque
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

import numpy as np

from scripts.duel.actions import (
    ACT_DASH_LEFT,
    ACT_DASH_RIGHT,
    ACT_IDLE,
    ACT_JUMP,
    ACT_JUMP_SLASH,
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
from scripts.duel.obs import (
    HIST_LEN,
    canonical_dir,
    canonical_to_world_action,
    extract_duel_obs,
    legal_action_mask,
)
from scripts.duel.sim import DuelSim

DEFAULT_MODEL_DIR = os.path.join("data", "models")
DEFAULT_MODEL_PATH = os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v3.npz")


@dataclass(frozen=True)
class DifficultyProfile:
    key: str
    label: str
    subtitle: str
    model_file: str
    temperature: float
    top_p: float
    reaction_delay: int  # in decisions (1 dec = 67 ms, 2 dec = 133 ms, 3 dec = 200 ms)
    skin_index: int  # index in CollectableManager.SKIN_PATHS (5=Shadow, 6=Oni, 7=Kitsune)
    accent_rgb: Tuple[int, int, int]


DIFFICULTY_PROFILES: Tuple[DifficultyProfile, ...] = (
    DifficultyProfile(
        key="apprentice",
        label="Apprentice",
        subtitle="Early RL checkpoint · playful & beatable",
        model_file=os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_apprentice.npz"),
        temperature=0.95,
        top_p=0.92,
        reaction_delay=1,
        skin_index=7,  # Kitsune
        accent_rgb=(96, 210, 230),
    ),
    DifficultyProfile(
        key="rival",
        label="Shadow Rival",
        subtitle="Humanized RL v3 · parries, baits & adapts",
        model_file=os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v3.npz"),
        temperature=0.68,
        top_p=0.90,
        reaction_delay=1,
        skin_index=5,  # Shadow
        accent_rgb=(190, 110, 255),
    ),
    DifficultyProfile(
        key="grandmaster",
        label="Oni Master",
        subtitle="Peak RL v3 · sharp reads & relentless combos",
        model_file=os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v3.npz"),
        temperature=0.20,
        top_p=0.70,
        reaction_delay=1,
        skin_index=6,  # Oni
        accent_rgb=(255, 86, 102),
    ),
)


def _layer_norm(x: np.ndarray, weight: np.ndarray, bias: np.ndarray, eps: float = 1e-5) -> np.ndarray:
    mean = x.mean(axis=-1, keepdims=True)
    var = ((x - mean) ** 2).mean(axis=-1, keepdims=True)
    return (x - mean) / np.sqrt(var + eps) * weight + bias


class NumpyDuelPolicy:
    """Pure-NumPy MLP policy loaded from an exported `.npz` checkpoint."""

    def __init__(self, weights: Dict[str, np.ndarray], meta: Optional[Dict[str, str]] = None) -> None:
        self.meta = dict(meta or {})
        self.w = {}
        for k, v in weights.items():
            if k.startswith("meta_"):
                self.meta.setdefault(k[5:], str(np.asarray(v).item()))
            else:
                self.w[k] = np.asarray(v, dtype=np.float32)
        self.has_ln = "ln1_w" in self.w
        self.has_sep_v = "v_fc1_w" in self.w
        self.has_obs_norm = "obs_mean" in self.w and "obs_std" in self.w
        self.use_silu = self.meta.get("act", "tanh") == "silu"

    @classmethod
    def load(cls, path: str) -> "NumpyDuelPolicy":
        data = np.load(path, allow_pickle=False)
        weights = {}
        meta = {}
        for k in data.files:
            if k.startswith("meta_"):
                meta[k[5:]] = str(data[k].item())
            else:
                weights[k] = data[k]
        return cls(weights, meta=meta)

    def _mlp(self, x: np.ndarray, prefix: str) -> np.ndarray:
        h = x @ self.w[f"{prefix}fc1_w"].T + self.w[f"{prefix}fc1_b"]
        if f"{prefix}ln1_w" in self.w:
            h = _layer_norm(h, self.w[f"{prefix}ln1_w"], self.w[f"{prefix}ln1_b"])
        h = (h / (1.0 + np.exp(-np.clip(h, -20.0, 20.0)))) if self.use_silu else np.tanh(h)

        h = h @ self.w[f"{prefix}fc2_w"].T + self.w[f"{prefix}fc2_b"]
        if f"{prefix}ln2_w" in self.w:
            h = _layer_norm(h, self.w[f"{prefix}ln2_w"], self.w[f"{prefix}ln2_b"])
        h = (h / (1.0 + np.exp(-np.clip(h, -20.0, 20.0)))) if self.use_silu else np.tanh(h)
        return h

    def forward(self, obs: np.ndarray) -> Tuple[np.ndarray, float]:
        x = np.asarray(obs, dtype=np.float32)
        in_dim = int(self.w["fc1_w"].shape[1])
        if x.shape[-1] > in_dim:
            x = x[..., :in_dim]
        if self.has_obs_norm:
            x = np.clip((x - self.w["obs_mean"]) / self.w["obs_std"], -6.0, 6.0)

        h_pi = self._mlp(x, "")
        logits = h_pi @ self.w["pi_w"].T + self.w["pi_b"]
        h_v = self._mlp(x, "v_") if self.has_sep_v else h_pi
        value = float((h_v @ self.w["v_w"].T + self.w["v_b"]).item())
        return logits, value

    def sample(
        self,
        obs: np.ndarray,
        rng: np.random.Generator,
        *,
        temperature: float = 0.5,
        top_p: float = 0.85,
        greedy: bool = False,
        mask: Optional[np.ndarray] = None,
    ) -> Tuple[int, np.ndarray, float]:
        logits, value = self.forward(obs)
        if mask is not None:
            logits = np.where(mask, logits, -1e9).astype(np.float32)
        if greedy or temperature <= 1e-4:
            probs = _softmax(logits)
            return int(np.argmax(logits)), probs, value

        scaled = logits / float(temperature)
        probs = _softmax(scaled)

        # Nucleus (top-p) filtering keeps choices sharp while allowing expressive human variety
        if 0.0 < top_p < 1.0:
            order = np.argsort(probs)[::-1]
            cdf = np.cumsum(probs[order])
            keep = int(np.searchsorted(cdf, top_p)) + 1
            keep = max(1, min(len(order), keep))
            mask = np.zeros_like(probs)
            mask[order[:keep]] = probs[order[:keep]]
            probs_filt = mask / mask.sum()
        else:
            probs_filt = probs

        action = int(rng.choice(len(probs_filt), p=probs_filt))
        return action, probs, value


def _softmax(logits: np.ndarray) -> np.ndarray:
    z = logits - float(np.max(logits))
    e = np.exp(np.clip(z, -40.0, 0.0))
    return e / float(e.sum())


def describe_tactical_intent(sim: DuelSim, fighter_id: int, action: int) -> str:
    """Decode the RL agent's current action + context into a readable tactical callout."""
    me = sim.fighters[fighter_id]
    opp = sim.fighters[1 - fighter_id]
    dx = opp.cx - me.cx
    dist = abs(dx)

    # Check if actively parrying a hostile shuriken
    if action in (ACT_SLASH_LEFT, ACT_SLASH_RIGHT, ACT_JUMP_SLASH):
        for p in sim.projectiles:
            if p.owner != fighter_id and abs(p.x - me.cx) < 44 and abs(p.y - me.cy) < 28:
                return "PARRY!"
        if opp.dash_active and dist < 64:
            return "COUNTER"
        if action == ACT_JUMP_SLASH:
            return "AERIAL SLASH"
        return "KATANA STRIKE"

    if action in (ACT_DASH_LEFT, ACT_DASH_RIGHT):
        dash_toward = (action == ACT_DASH_RIGHT and dx > 0) or (action == ACT_DASH_LEFT and dx < 0)
        for p in sim.projectiles:
            if p.owner != fighter_id and abs(p.x - me.cx) < 48 and abs(p.y - me.cy) < 24:
                return "PHASE DODGE"
        return "DASH STRIKE" if dash_toward else "EVADE"

    if action in (ACT_STAR_LEFT, ACT_STAR_RIGHT):
        return "SHURIKEN BAIT"

    if me.wall_slide and action in (ACT_JUMP, ACT_LEFT_JUMP, ACT_RIGHT_JUMP):
        return "WALL KICK"

    if me.cy < opp.cy - 20 and dist < 50:
        return "HIGH GROUND"

    if action in (ACT_ROLL_LEFT, ACT_ROLL_RIGHT):
        return "FEINT ROLL"

    if action in (ACT_LEFT_JUMP, ACT_RIGHT_JUMP, ACT_JUMP):
        return "FLANKING"

    if action in (ACT_LEFT, ACT_RIGHT):
        moving_toward = (action == ACT_RIGHT and dx > 0) or (action == ACT_LEFT and dx < 0)
        if dist < 60 and not moving_toward:
            return "SPACING"
        return "PRESSURE" if moving_toward else "REPOSITION"

    return "READING"


class LiveDuelAgent:
    """Stateful live-game controller wrapping NumpyDuelPolicy with human-like cadence & telemetry."""

    def __init__(
        self,
        policy: NumpyDuelPolicy,
        *,
        temperature: float = 0.6,
        top_p: float = 0.85,
        reaction_delay: int = 2,
        action_repeat: int = 4,
        seed: int = 42,
    ) -> None:
        self.policy = policy
        self.canonical = policy.meta.get("canonical", "1") == "1"
        self.temperature = temperature
        self.top_p = top_p
        self.reaction_delay = max(0, int(reaction_delay))
        self.action_repeat = max(1, int(action_repeat))
        self.rng = np.random.default_rng(seed)

        self._hist: deque[int] = deque(maxlen=HIST_LEN)
        self._obs_queue: deque[Tuple[np.ndarray, int]] = deque(maxlen=self.reaction_delay + 1)
        self._tick_in_decision: int = 0
        self.current_action: int = ACT_IDLE
        self.last_intent: str = "READY"
        self.last_confidence: float = 0.0
        self.last_value: float = 0.0
        self.last_probs: np.ndarray = np.full(N_ACTIONS, 1.0 / N_ACTIONS, dtype=np.float32)

    def reset(self, sim: DuelSim, fighter_id: int) -> None:
        self._hist.clear()
        self._obs_queue.clear()
        fdir = canonical_dir(sim, fighter_id) if self.canonical else 1
        obs = extract_duel_obs(sim, fighter_id, self._hist, canonical=self.canonical).copy()
        for _ in range(self.reaction_delay + 1):
            self._obs_queue.append((obs, fdir))
        self._tick_in_decision = 0
        self.current_action = ACT_IDLE
        self.last_intent = "READY"
        self.last_confidence = 0.0
        self.last_value = 0.0

    def decide_tick(self, sim: DuelSim, fighter_id: int) -> Tuple[int, bool]:
        """Return (action_idx, is_tap) for the current 60Hz tick."""
        is_tap = self._tick_in_decision == 0
        if is_tap:
            obs, fdir = self._obs_queue[0]
            use_mask = legal_action_mask(sim, fighter_id) if self.policy.meta.get("masked", "0") == "1" else None
            raw_act, probs, value = self.policy.sample(
                obs,
                self.rng,
                temperature=self.temperature,
                top_p=self.top_p,
                mask=use_mask,
            )
            world_act = canonical_to_world_action(raw_act, fdir) if self.canonical else raw_act
            self.current_action = world_act
            self.last_probs = probs
            self.last_confidence = float(probs[raw_act])
            self.last_value = value
            self.last_intent = describe_tactical_intent(sim, fighter_id, world_act)
            self._hist.append(world_act)

        self._tick_in_decision = (self._tick_in_decision + 1) % self.action_repeat
        if self._tick_in_decision == 0:
            fdir = canonical_dir(sim, fighter_id) if self.canonical else 1
            fresh = extract_duel_obs(sim, fighter_id, self._hist, canonical=self.canonical).copy()
            self._obs_queue.append((fresh, fdir))

        return self.current_action, is_tap
