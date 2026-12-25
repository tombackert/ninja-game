"""The RL trial of a boss led by a policy (scripts/boss_policy.py)."""

import numpy as np
import pytest

from scripts import save_file
from scripts.boss import Boss
from scripts.boss_policy import CHARGE_EVERY, CHOICES, KINDS, observe, trial_boss, trial_state
from tools.rl.boss.fight import game, play
from tools.rl.boss.ninjas import make


class _Random:
    """Picks any move that is allowed, and remembers it."""

    def __init__(self):
        self.rng, self.picks = np.random.default_rng(1), []

    def choose(self, obs, mask):
        self.picks.append(int(self.rng.choice(np.flatnonzero(mask))))
        return self.picks[-1]


def test_without_asking_for_a_trial_the_scripted_boss_stands_there(monkeypatch):
    monkeypatch.delenv("NINJA_BOSS", raising=False)
    assert trial_boss() is None and type(game().boss) is Boss


@pytest.mark.parametrize("kind", KINDS)
def test_a_trained_boss_fights_to_the_end(kind):
    result = play(kind, make("good", 3), seed=3)
    assert result["win"] or result["lives"] == 0


def test_a_trial_starts_at_the_gate_and_saves_nothing(monkeypatch, tmp_path):
    monkeypatch.setenv("NINJA_BOSS", "")
    monkeypatch.setattr(save_file, "write", save_file.write)  # (put back after the test)
    state = trial_state("mixed")
    assert type(state.game.boss) is KINDS["mixed"]
    state.update(1 / 60)
    assert state.game.player.checkpoints_reached  # after a game over the fight goes on from here
    path = tmp_path / "best_times.json"
    assert save_file.write(str(path), {"42": 1}) and not path.exists()


def test_the_same_seed_plays_the_same_fight():
    first, second = (play("mixed", make("average", 5), seed=5) for _ in range(2))
    assert first == second


def test_the_rules_keep_openings_coming():
    brain = _Random()
    for seed in range(8):
        play("mixed", make("good", seed), brain)
    attacks = [CHOICES[p] for p in brain.picks if CHOICES[p] not in ("wait", "hop")]
    longest = max(len(run.split()) for run in " ".join(attacks).split("charge"))
    assert longest < 2 * CHARGE_EVERY  # (a run may reach across two fights)


def test_the_fight_looks_the_same_from_both_sides():
    """Mirrored, the ninja on the boss's left is a ninja on his right."""
    play("mixed", make("good", 1), _Random(), limit=60)
    g = game()
    b, p = g.boss, g.player
    g.movement, p.velocity[0], p.dashing = [False, False], 0.0, 0
    seen = []
    for way in (-1, 1):
        b.x, b.flip = b.arena.centerx + way * 60.0, way > 0
        p.pos[0] = b.arena.centerx - way * 40 - p.size[0] / 2
        seen.append(observe(g))
    assert np.allclose(seen[0], seen[1], atol=0.02)
