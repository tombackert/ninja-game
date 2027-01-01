"""What a guardian thinks: a small trained net picks his next attack.

The attacks themselves, their warnings and their breaks are built by hand
(`Guardian`); the net only says which one comes next. It sees where the two
stand, how the ninja moves, and what has worked against this ninja so far
(`Memory`), so a guardian who was trained against many different ninjas finds
out what this one is bad at.

The nets lie in data/models/boss_<kind>.npz, are trained by tools/rl/boss and
run in NumPy, as Shadow Duel's do (scripts/duel/policy.py).
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any, Optional

import numpy as np

from scripts.constants import DASH_MIN_ACTIVE_ABS

MODELS = os.path.join("data", "models")
HISTORY = 3  # attacks he remembers in order
HABIT = 0.01  # how fast his picture of the ninja's habits changes, each frame


class Memory:
    """What he learned about this ninja. It outlasts a respawn (Game.boss_memory)."""

    def __init__(self, moves: int):
        self.tries = [0] * moves
        self.hits = [0] * moves
        self.near = self.air = self.dash = 0.5  # how near the ninja keeps, how often they are in the air or dash

    def watch(self, boss, player) -> None:
        near = 1 - min(1.0, abs(player.rect().centerx - boss.x) / boss.arena.w)
        for name, now in (
            ("near", near),
            ("air", float(player.air_time > 4)),
            ("dash", float(abs(player.dashing) >= DASH_MIN_ACTIVE_ABS) * 4),
        ):
            setattr(self, name, getattr(self, name) + (now - getattr(self, name)) * HABIT)

    def seen(self) -> list:
        rates = [(h + 0.4) / (t + 1.2) for h, t in zip(self.hits, self.tries)]
        return [*rates, *(min(t, 4) / 4 for t in self.tries), self.near, self.air, self.dash]


def side(boss, player) -> int:
    """He sees the fight so that the ninja is always on his right."""
    return 1 if player.rect().centerx >= boss.x else -1


def observe(boss) -> np.ndarray:
    """The fight as numbers."""
    game, p = boss.game, boss.game.player
    r, s, half = p.rect(), side(boss, p), boss.arena.w / 2
    left, right = game.movement[0], game.movement[1]
    out = [
        (r.centerx - boss.arena.centerx) / half * s,
        (boss.x - boss.arena.centerx) / half * s,
        (r.centerx - boss.x) * s / half,
        (boss.floor - r.bottom) / 60,
        p.velocity[1] / 3,
        (right - left) * s,
        p.dashing / 60 * s,
        float(p.air_time > 4),
        p.invulnerable / 90,
        p.lives / 3,
        boss.hp / boss.HITS,
        boss.since_opener / 4,
        *(float(boss.phase == k + 1) for k in range(len(boss.PHASES))),
    ]
    for last in boss.history:
        out += [float(last == k) for k in range(len(boss.MOVES))]
    return np.asarray(out + boss.memory.seen() + boss.sights(s), dtype=np.float32)


@lru_cache(maxsize=None)
def _net(path: str) -> Optional[Any]:
    from scripts.duel.policy import NumpyDuelPolicy

    return NumpyDuelPolicy.load(path) if os.path.exists(path) else None


class Brain:
    """Picks with the net of `kind`; without one, any attack is as good as another."""

    def __init__(self, kind: str, seed: int = 0, temperature: float = 1.0):
        self.policy = _net(os.path.join(MODELS, f"boss_{kind}.npz"))
        self.rng = np.random.default_rng(seed)
        self.temperature = temperature

    def choose(self, obs: np.ndarray, mask: np.ndarray) -> int:
        if self.policy is None:
            return int(self.rng.choice(np.flatnonzero(mask)))
        return int(self.policy.sample(obs, self.rng, temperature=self.temperature, top_p=1.0, mask=mask)[0])


__all__ = ["Brain", "HISTORY", "MODELS", "Memory", "observe", "side"]
