"""Stand-ins for players in the boss trial: scripted ninjas with human flaws, and a trained one.

A `HumanNinja` sees the fight `delay` frames late, misses some of the boss's
attacks (`lapse`), times his moves a little wrong (`jitter`) and goes for only
some of the openings (`nerve`). Nobody measured real players for these
numbers: they rank ninjas, they do not predict how often a person wins.
"""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, replace
from typing import Any, Optional

import numpy as np

from scripts.boss import FLAME_W, HARMLESS, W

EVERY = 4  # frames between two decisions of the trained ninja
LAG = 3  # decisions it sees late: 12 frames, 200 ms
MOVES = ((), ("left",), ("right",), ("jump",), ("left", "jump"), ("right", "jump"), ("left", "dash"), ("right", "dash"))
MIRROR = (0, 2, 1, 3, 5, 4, 7, 6)


@dataclass(frozen=True)
class Skill:
    name: str
    delay: int
    lapse: float
    nerve: float
    jitter: float


SKILLS = {
    "beginner": Skill("beginner", 24, 0.32, 0.25, 9.0),
    "average": Skill("average", 17, 0.16, 0.45, 6.0),
    "good": Skill("good", 12, 0.06, 0.7, 3.0),
}


def some_skill(rng: random.Random) -> Skill:
    """Anybody between a beginner and a good player."""
    k = rng.random()
    return Skill("someone", round(26 - 15 * k), 0.36 - 0.31 * k, rng.uniform(0.15, 0.85), 10 - 7.5 * k)


class HumanNinja:
    """Dodges what it knows and dashes into openings."""

    OPEN = {"rest", "walk", "recover", "aim", "crouch", "call", "dazed", "turn", "hop"}

    def __init__(self, skill: Skill, seed: int):
        self.skill, self.rng = skill, random.Random(seed)
        self.seen: deque = deque(maxlen=skill.delay + 1)
        self.entries, self.last = 0, ""
        self.rolls: dict = {}
        self.wander = 0.0

    def _roll(self, key) -> tuple[bool, float, bool]:
        """Once per attack: is it missed, how far off is the timing, is it a chance to strike?"""
        if key not in self.rolls:
            s = self.skill
            self.rolls[key] = (self.rng.random() < s.lapse, self.rng.gauss(0, s.jitter), self.rng.random() < s.nerve)
        return self.rolls[key]

    def act(self, game) -> None:
        b, p = game.boss, game.player
        if b.state != self.last:
            self.last = b.state
            self.entries += 1
        self.seen.append(
            (
                b.state, self.entries, b.x, b.y, b.jump[1:3], b.flip, b.t,
                [((b.tick - w.age, w.direction), w.x, w.direction, w.speed) for w in b.waves],
                [(f.x, f.age) for f in b.flames],
                [(q["id"], *q["pos"], *q["vel"]) for q in game.projectiles if q["owner"] == "enemy"],
            )
        )  # fmt: skip
        state, entry, bx, by, (to, flight), flip, since, waves, fires, stars = self.seen[0]
        late = len(self.seen) - 1
        missed, off, dares = self._roll(entry)
        x, ground, ready = p.rect().centerx, p.collisions["down"], not p.dashing
        left, right = b.arena.left, b.arena.right
        go = 0

        def dash(way: int) -> None:
            p.flip = way < 0
            p.dash()

        gap = bx - x
        toward = 1 if gap > 0 else -1
        if state == "leap" and not missed:
            if abs(to - x) < 58 + off:
                go = -1 if x < to else 1
                if (go < 0 and x < left + 36) or (go > 0 and x > right - 36):
                    go = -go if abs(to - x) < 34 else 0
            # The shockwave is quicker than any reaction this near: jump as he comes down
            if abs(flight - since - late - 3 + off / 2) < 3 and abs(to - x) < 74 and ground:
                p.jump()
        elif state in ("charge", "wind_up") and not missed:
            way = -1 if flip else 1
            now = bx + (way * 3.2 * late if state == "charge" else 0)
            near = (x - now) * way
            if state == "charge" and -10 < near < 72 + off:
                if ready:
                    dash(-way)
                elif ground:
                    p.jump()
        elif fires and not missed:
            free = [s for s in range(left + 8, right - 8, 4) if all(abs(s - f[0]) > FLAME_W / 2 + 7 for f in fires)]
            free = [s for s in free if abs(s - bx) > W] or free
            spot = min(free, key=lambda s: abs(s - x), default=x)
            go = 0 if abs(spot - x) < 3 else (1 if spot > x else -1)
        elif state in self.OPEN and dares and abs(by - b.floor) < 24:
            reach = 62 + off
            if abs(gap) > reach:
                go = toward
            elif ready:
                dash(toward)
            elif state not in HARMLESS:
                go = -toward
        elif state not in HARMLESS and abs(gap) < 74:
            go = -toward if left + 24 < x < right - 24 else (1 if x < b.arena.centerx else -1)
            if abs(gap) < 30 and ready and not missed:
                dash(go)
        elif abs(x - b.arena.centerx) > 60:
            go = 1 if x < b.arena.centerx else -1
        for key, wx, direction, speed in waves:
            miss, slip, _ = self._roll(key)
            near = (x - (wx + direction * speed * late)) * direction + slip
            if not miss and 0 < near < 30 and ground:
                p.jump()
        for key, sx, sy, vx, vy in stars:
            miss, slip, _ = self._roll(key)
            near = (x - (sx + vx * late)) * (1 if vx > 0 else -1) + slip
            if not miss and -6 < near < 26 and sy + vy * late > b.floor - 46:
                if ready:
                    dash(-1 if vx > 0 else 1)
                elif ground:
                    p.jump()
        game.movement = [go < 0, go > 0]


class Masher:
    """Knows one trick: run at him and dash whenever the dash is ready."""

    REACH = 66

    def act(self, game) -> None:
        b, p = game.boss, game.player
        gap = b.x - p.rect().centerx
        toward = 1 if gap > 0 else -1
        game.movement = [False, False]
        if b.state in ("wait", "intro", "hurt", "roar", "hop", "leap", "charge"):
            return  # nothing to hit, or he is in the air
        if abs(gap) > self.REACH:
            game.movement = [toward < 0, toward > 0]
        elif not p.dashing:
            p.flip = toward < 0
            p.dash()


class TrainedNinja:
    """A net at the controls: 15 decisions a second, seen 200 ms late."""

    def __init__(self, brain: Any, sees: Any, side: Any):
        self.brain, self.sees, self.side = brain, sees, side
        self.seen: deque = deque(maxlen=LAG + 1)
        self.frame = 0
        self.keys: tuple = ()
        self.mask: np.ndarray = np.ones(len(MOVES), dtype=bool)

    def act(self, game) -> None:
        tap = self.frame % EVERY == 0
        self.frame += 1
        if tap:
            self.seen.append((self.sees(game), self.side(game)))
            obs, s = self.seen[0]
            move = self.brain.choose(obs, self.mask)
            self.keys = MOVES[move if s > 0 else MIRROR[move]]
        p = game.player
        game.movement = ["left" in self.keys, "right" in self.keys]
        if tap and "jump" in self.keys:
            p.jump()
        if tap and "dash" in self.keys:
            p.flip = "left" in self.keys
            p.dash()


def make(name: str, seed: int, brain: Optional[Any] = None):
    from scripts.boss_policy import observe, side

    if name == "someone":
        return HumanNinja(some_skill(random.Random(seed)), seed)
    if name == "masher":
        return Masher()
    if name in SKILLS:
        return HumanNinja(replace(SKILLS[name]), seed)
    return TrainedNinja(brain, observe, side)
