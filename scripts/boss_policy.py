"""Trial: a boss who is led by a trained policy instead of a fixed cycle of attacks.

All bosses here are the Gatekeeper in his hall (scripts/boss.py), with his
pictures, sounds and six hits, so that they can be compared with him:

    mixed   has his attacks, warnings and breaks, frame for frame. The policy
            only picks which attack comes next and where a leap is aimed.
            `rules` keep him a good opponent: a charge, after which he sits
            dazed, comes at least every CHARGE_EVERY attacks, none comes twice
            running, and he may not keep hopping away or waiting
    unruled the same without `rules`: he does whatever wins
    free    is steered like a fighter, a new move every EVERY frames, with
            hardly a warning. It shows what a policy does without a frame around it
    paced   free, but with half a second of warning and of rest around every attack

Choose one with NINJA_BOSS=<name> or `ninja-game --boss <name>`, and NINJA_BOSS_LEVEL=0..1 for how
often `mixed` follows the policy instead of a random attack. The policies are
small nets in data/models, trained by tools/rl/boss (which also measures them)
and run in NumPy, as Shadow Duel's do.
"""

from __future__ import annotations

import os
from collections import deque
from functools import lru_cache
from typing import Any, Optional

import numpy as np

from scripts import dust
from scripts.boss import FLAME_BURN, FLAME_WARN, HITS, LAST, STAR_GRAVITY, STAR_LIFT, Boss

CHOICES = ("wait", "slam", "slam_ahead", "slam_cut", "throw", "flames", "charge", "hop")
MOVES = ("stand", "back", "forward", "leap", "leap_over", "charge", "throw", "hop_back")
PAUSE = 15  # frames a "wait" lasts
MAX_WAITS = 2  # in a row
CHARGE_EVERY = 4  # attacks (`rules`)
HOP_EVERY = 2  # attacks between two hops away from the ninja (`rules`)
EVERY = 4  # frames between two decisions of the free boss
LAG = 2  # decisions he sees late: 8 frames, 133 ms
WALK = 1.25  # px a frame (the ninja runs 1)
THROW_COOLDOWN = 70
STATES = ("rest", "crouch", "leap", "recover", "hop", "aim", "call", "wind_up", "charge", "turn", "dazed", "hurt",
          "roar", "intro", "walk")  # fmt: skip
HISTORY = 3
LEVEL = 42  # his hall
MODELS = os.path.join("data", "models")


def _nearest(items, x: float, count: int) -> list:
    return sorted(items, key=lambda item: abs(item[0] - x))[:count]


def observe(game) -> np.ndarray:
    """The fight as numbers, seen so that the ninja is always on the boss's right (`side`)."""
    b, p = game.boss, game.player
    r = p.rect()
    px, s = r.centerx, side(game)
    half = b.arena.w / 2
    out = [
        (px - b.arena.centerx) / half * s,
        (b.x - b.arena.centerx) / half * s,
        (px - b.x) * s / half,
        (b.floor - r.bottom) / 60,
        p.velocity[1] / 3,
        (game.movement[1] - game.movement[0]) * s,
        p.dashing * s / 60,
        float(p.air_time > 4),
        float(p.jumps > 0),
        p.invulnerable / 90,
        p.lives / 3,
        b.hp / HITS,
        (b.floor - b.y) / 60,
        b.t / 60,
        b.again,
        (-1 if b.flip else 1) * s,
        (b.jump[1] - px) * s / half if b.state in ("leap", "hop") else 0.0,
        float(b.state in ("leap", "hop")),
        getattr(b, "waits", 0) / 2,
        getattr(b, "since_charge", 0) / 4,
    ]
    out += [float(b.phase == k + 1) for k in range(LAST)]
    out += [float(b.state == name) for name in STATES]
    waves = _nearest([(w.x, w.direction, w.speed) for w in b.waves], px, 2)
    for x, direction, speed in waves:
        out += [1.0, (x - px) * s / half, direction * s, speed / 2]
    out += [0.0] * 4 * (2 - len(waves))
    fires = _nearest([(f.x, f.age) for f in b.flames], px, 3)
    for x, age in fires:
        out += [1.0, (x - px) * s / 64, age / (FLAME_WARN + FLAME_BURN), float(age >= FLAME_WARN)]
    out += [0.0] * 4 * (3 - len(fires))
    stars = _nearest([(*q["pos"], *q["vel"]) for q in game.projectiles if q["owner"] == "enemy"], px, 3)
    for x, y, vx, vy in stars:
        out += [1.0, (x - px) * s / half, (b.floor - y) / 60, vx * s / 3, vy / 3]
    out += [0.0] * 5 * (3 - len(stars))
    for last in getattr(b, "history", ()) or (-1,) * HISTORY:
        out += [float(last == k) for k in range(len(CHOICES))]
    return np.asarray(out, dtype=np.float32)


def side(game) -> int:
    return 1 if game.player.rect().centerx >= game.boss.x else -1


@lru_cache(maxsize=None)
def _net(name: str):
    from scripts.duel.policy import NumpyDuelPolicy

    return NumpyDuelPolicy.load(os.path.join(MODELS, f"boss_{name}.npz"))


class PolicyBrain:
    """A trained net that picks (scripts/duel/policy.py runs it)."""

    def __init__(self, name: str, seed: int = 0, level: float = 1.0, temperature: float = 1.0):
        self.policy = _net(name)
        self.rng = np.random.default_rng(seed)
        self.level, self.temperature = level, temperature

    def choose(self, obs: np.ndarray, mask: np.ndarray) -> int:
        if self.rng.random() >= self.level:
            return int(self.rng.choice(np.flatnonzero(mask)))
        action, _, _ = self.policy.sample(obs, self.rng, temperature=self.temperature, top_p=1.0, mask=mask)
        return action


class MixedBoss(Boss):
    """The Gatekeeper's own attacks; `brain` picks the next one."""

    rules = True
    t: int

    def __init__(self, game, spec: dict, brain: Any = None):
        super().__init__(game, spec)
        self.history: deque = deque([-1] * HISTORY, maxlen=HISTORY)
        self.waits = 0
        self.since_charge = 0
        self.since_hop = HOP_EVERY
        self.leap_aim = "slam"
        self.brain = brain or PolicyBrain(
            "mixed", getattr(game, "loads", 0), float(os.environ.get("NINJA_BOSS_LEVEL", "1"))
        )

    def allowed(self, phase) -> np.ndarray:
        """Which of CHOICES he may take now."""
        mask: np.ndarray = np.ones(len(CHOICES), dtype=bool)
        mask[CHOICES.index("wait")] = self.waits < (1 if self.rules else MAX_WAITS)
        mask[CHOICES.index("hop")] = self.since_hop >= (HOP_EVERY if self.rules else 1)
        mask[CHOICES.index("throw")] = "throw" in phase.cycle
        mask[CHOICES.index("flames")] = phase.flames > 0
        if self.rules:
            if self.since_charge >= CHARGE_EVERY - 1:
                mask[:] = False
                mask[CHOICES.index("charge")] = True
            elif self.attack == "slam":
                mask[[k for k, name in enumerate(CHOICES) if name.startswith("slam")]] = False
            elif self.attack:
                mask[CHOICES.index(self.attack)] = False
        return mask

    def _rest(self, player, phase) -> None:
        self._face(player)
        if self.t < phase.rest:
            return
        choice = self.brain.choose(observe(self.game), self.allowed(phase))
        name = CHOICES[choice]
        if name == "wait":
            self.waits += 1
            self.t = phase.rest - PAUSE
            return
        self.waits = 0
        self.history.append(choice)
        if name == "hop":
            self.since_hop = 0
            self._hop_away(player, "rest")
            return
        self.since_hop += 1
        self.since_charge = 0 if name == "charge" else self.since_charge + 1
        self.leap_aim = name
        self._attack("slam" if name.startswith("slam") else name, player)

    def _aim_leap(self, player) -> float:
        x = player.rect().centerx
        if self.leap_aim == "slam_ahead":  # where the ninja is running
            return x + (self.game.movement[1] - self.game.movement[0]) * 34
        if self.leap_aim == "slam_cut":  # between the ninja and the middle of the hall
            return x + (30 if x < self.arena.centerx else -30)
        return x


class UnruledBoss(MixedBoss):
    """The same without `rules`: he may do whatever wins."""

    rules = False

    def __init__(self, game, spec: dict, brain: Any = None):
        super().__init__(game, spec, brain or PolicyBrain("unruled", getattr(game, "loads", 0)))


class FreeBoss(Boss):
    """Steered move by move; a hint of a warning before an attack, no daze after it."""

    x: float
    net = "free"
    warning = 10  # frames he shows what comes ...
    pause = 10  # ... and stands harmless after it

    def __init__(self, game, spec: dict, brain: Any = None):
        super().__init__(game, spec)
        self.brain = brain or PolicyBrain(self.net, getattr(game, "loads", 0))
        self.seen: deque = deque(maxlen=LAG + 1)
        self.move = 0
        self.goal = self.x  # where a leap or hop goes
        self.cooldown = 0

    def allowed(self) -> np.ndarray:
        mask: np.ndarray = np.ones(len(MOVES), dtype=bool)
        mask[MOVES.index("throw")] = self.cooldown == 0
        return mask

    def update(self, players) -> None:
        self.cooldown = max(0, self.cooldown - 1)
        super().update(players)

    def _enter(self, state: str) -> None:
        super()._enter("walk" if state == "rest" else state)

    def _rest(self, player, phase) -> None:  # (the way in: _intro enters "rest")
        self._enter("walk")

    def _walk(self, player, phase) -> None:
        self._face(player)
        if self.t % EVERY == 0:
            self.seen.append((observe(self.game), side(self.game)))
            obs, s = self.seen[0]
            self.move = self.brain.choose(obs, self.allowed())
            name = MOVES[self.move]
            x = player.rect().centerx
            if name in ("leap", "leap_over"):
                self.goal = x + (s * 44 if name == "leap_over" else 0)
                self._enter("crouch")
            elif name == "charge":
                self._enter("wind_up")
            elif name == "throw":
                self.cooldown = THROW_COOLDOWN
                self._enter("aim")
            elif name == "hop_back":
                self.goal = self.x - s * 60
                self.jump = (self.x, self._bounds(self.goal), 20, 16)
                self._enter("hop")
                self.after = "rest"
        step = {"back": -1, "forward": 1}.get(MOVES[self.move], 0) * (-1 if self.flip else 1)
        self.x = self._bounds(self.x + step * WALK)

    def _crouch(self, player, phase) -> None:
        if self.t >= self.warning:
            self._sound("enemy_hop", 1.0)
            self.jump = (self.x, self._bounds(self.goal), 34, 60)
            self._enter("leap")

    def _recover(self, player, phase) -> None:
        if self.t >= self.pause:
            self._enter("walk")

    def _aim(self, player, phase) -> None:
        if self.t < self.warning:
            return
        way = -1 if self.flip else 1
        self._sound("shoot")
        for speed in (1.3, 2.0, 2.8):
            self.game.projectiles.spawn(
                self.x + way * 14, self.y - 30, way * speed, "enemy", vy=STAR_LIFT, gravity=STAR_GRAVITY, kind="star"
            )
        self.attack = "throw"
        self._enter("recover")

    def _wind_up(self, player, phase) -> None:
        if self.t >= self.warning:
            self._start_charge()

    def _charge(self, player, phase) -> None:
        """Past the ninja and a little on, or to the wall; he never sits dazed."""
        way = -1 if self.flip else 1
        to = self.x + way * 3.4
        self.x = self._bounds(to)
        if self.t % 5 == 0:
            dust.dash_kick(self.game, (self.x - way * 10, self.floor), -way)
        if self.x != to or (self.x - player.rect().centerx) * way > 46:
            self._enter("walk")

    def _pose(self) -> tuple[str, int]:
        if self.state == "walk":
            moving = MOVES[self.move] in ("back", "forward")
            return ("charge", self.t // 8) if moving else ("idle", self.t // 9)
        return super()._pose()


class PacedBoss(FreeBoss):
    """The same freedom with half a second of warning and of rest around every attack."""

    net = "paced"
    warning = 30
    pause = 34

    def _crouch(self, player, phase) -> None:
        ahead = 44 * side(self.game) if MOVES[self.move] == "leap_over" else 0
        self.goal = player.rect().centerx + ahead  # (free aims when he crouches: that is too early here)
        super()._crouch(player, phase)

    def _charge(self, player, phase) -> None:
        super()._charge(player, phase)
        if self.state == "walk":
            self.attack = "charge"
            self._enter("recover")


KINDS = {"mixed": MixedBoss, "unruled": UnruledBoss, "free": FreeBoss, "paced": PacedBoss}


def trial_state(kind: str):
    """The game at the gate of the hall, for `ninja-game --boss <kind>`. It saves
    nothing: best times, coins, unlocked levels, replays and the death log stay as they are."""
    from scripts import save_file
    from scripts.states.game import GameState

    os.environ["NINJA_BOSS"] = kind
    save_file.write = lambda *args, **kwargs: True
    state = GameState(level=LEVEL)
    game = state.game
    game.replay.commit_run = lambda *args, **kwargs: None
    game.death_log = None
    game.player.pos[:] = list(game.checkpoints[0].respawn)
    return state


def trial_boss() -> Optional[type]:
    """The boss NINJA_BOSS asks for, or None for the scripted one."""
    return KINDS.get(os.environ.get("NINJA_BOSS", ""))


__all__ = ["CHOICES", "KINDS", "MOVES", "FreeBoss", "MixedBoss", "PolicyBrain", "UnruledBoss", "observe", "trial_boss"]
