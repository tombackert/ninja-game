"""Stand-ins for players: scripted ninjas with human flaws, and a trained one.

A `HumanNinja` sees the fight `delay` frames late, misses some of the boss's
attacks (`lapse`), times his moves a little wrong (`jitter`) and goes for only
some of the openings (`nerve`). Everybody is worse at some attacks than at others
(`weak`): that is what a guardian's net can find out. Nobody measured real players for these
numbers: they rank ninjas, they do not predict how often a person wins.
"""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass
from typing import Any, Optional

import numpy as np

from scripts.boss import FLAME_W, HARMLESS, W
from scripts.constants import DASH_MIN_ACTIVE_ABS
from scripts.guardians.shadow import EACH, LOCK, MIRROR_LINE, PLUNGE, SPLIT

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
    """Dodges what the Gatekeeper does and dashes into his openings."""

    OPEN = {"rest", "walk", "recover", "aim", "crouch", "call", "dazed", "turn", "hop"}

    def __init__(self, skill: Skill, seed: int):
        self.skill, self.rng = skill, random.Random(seed)
        self.seen: deque = deque(maxlen=skill.delay + 1)
        self.entries, self.last = 0, ""
        self.rolls: dict = {}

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


class ShadowNinja:
    """Knows the Red Shadow: jumps low cuts, stays down under high ones, runs from
    his shadow, dashes through his rush, and strikes when he stands open."""

    OPEN = {"sheathe": 1.0, "stumble": 1.0, "stuck": 0.85, "breath": 0.6, "rest": 0.35, "draw": 0.25, "mirror": 0.5}

    def __init__(self, skill: Skill, seed: int):
        self.skill, self.rng = skill, random.Random(seed)
        self.seen: deque = deque(maxlen=skill.delay + 1)
        self.entries, self.last = 0, ("", 0)
        self.rolls: dict = {}
        level = 2.0 if skill.name == "someone" else 1.4
        self.weak = {k: level ** self.rng.uniform(-1, 1) for k in ("low", "high", "stars", "drop", "rush", "wave")}

    def _roll(self, key, kind: str) -> tuple[bool, float, float]:
        """Once per danger: is it missed, how far off is the timing, how brave is the ninja?"""
        if key not in self.rolls:
            s = self.skill
            lapse = min(0.9, s.lapse * self.weak.get(kind, 1.0))
            self.rolls[key] = (self.rng.random() < lapse, self.rng.gauss(0, s.jitter), self.rng.random())
        return self.rolls[key]

    def _look(self, game) -> tuple:
        b = game.boss
        now = (b.state, b.step, len(b.lines), b.again)
        if now != self.last:
            self.last = now
            self.entries += 1
        phase = b.PHASES[b.phase - 1]
        lines = []  # (key, from x, LOW or HIGH, frames until the cut)
        if b.state == "draw" and b.line is not None:
            total = phase.draw if len(b.lines) == phase.cuts - 1 else phase.again
            lines.append(((b.step, len(b.lines)), b.x, b.line, total - b.t))
        for k, m in enumerate(b.mirrors):
            left = SPLIT + k * EACH - b.t
            if m[2] == "ready" and 0 < left <= MIRROR_LINE:
                lines.append(((b.step, "m", k), m[0], m[1], left))
        landing = None
        if b.state == "vanish":
            stalk = phase.stalk if b.again == phase.drops - 1 else phase.stalk * 2 // 3
            landing = stalk - b.t + PLUNGE if b.t >= stalk - LOCK else -1  # (-1: it still follows)
        elif b.state == "plunge":
            landing = PLUNGE - b.t
        return (
            b.state, self.entries, b.x, b.y, b.flip, b.t, b.blinking, lines, landing,
            [((b.tick - w.age, w.direction), w.x, w.direction, w.speed) for w in b.waves],
            [(q["id"], *q["pos"], *q["vel"]) for q in game.projectiles if q["owner"] == "enemy"],
        )  # fmt: skip

    def act(self, game) -> None:
        b, p = game.boss, game.player
        self.seen.append(self._look(game))
        state, entry, bx, by, flip, since, blinking, lines, landing, waves, stars = self.seen[0]
        late = len(self.seen) - 1
        x, ground, ready = p.rect().centerx, p.collisions["down"], not p.dashing
        busy = abs(p.dashing) >= DASH_MIN_ACTIVE_ABS
        left, right = b.arena.left, b.arena.right
        go = 0
        jump = False
        calm = not lines  # no cut that is about to come

        def dash(way: int) -> None:
            p.flip = way < 0
            p.dash()

        gap = bx - x
        toward = 1 if gap > 0 else -1
        inward = 1 if x < b.arena.centerx else -1
        for key, _, line, frames in lines:
            kind = "high" if line else "low"
            miss, slip, _ = self._roll(key, kind)
            frames -= late
            if line == 0 and not miss:
                jump = jump or 5 < frames < 26 + slip
            elif line == 1 and miss:  # takes it for a low one
                jump = jump or 5 < frames < 26 + slip
            calm = calm or frames > 46
        if landing is not None:
            miss, slip, _ = self._roll((entry, "drop"), "drop")
            if landing < 0:  # away from it, and not into a corner
                go = -toward if abs(gap) > 4 else inward
                if (go < 0 and x < left + 44) or (go > 0 and x > right - 44):
                    go = inward
            elif not miss and landing - late + slip > -6:
                go = -toward if abs(gap) > 2 else inward
                if (go < 0 and x < left + 24) or (go > 0 and x > right - 24):
                    go = -go
                if abs(gap) < 20 and ready and landing - late < 16 + slip:
                    dash(go)
        elif state in ("rush", "slash", "stance"):
            miss, slip, brave = self._roll((b.step, entry if state != "slash" else entry - 1, "rush"), "rush")
            way = -1 if flip else 1
            speed = b.PHASES[b.phase - 1].run if state == "rush" else 0.0
            near = (x - (bx + way * speed * late)) * way
            if not miss and state != "stance" and -4 < near < 46 + slip:
                if ready:
                    dash(-way)  # through him
                elif ground:
                    jump = True
            elif state == "stance" or miss:
                go = -toward if left + 30 < x < right - 30 else 0
        elif state in self.OPEN and abs(by - b.floor) < 24 and not blinking:
            _, slip, brave = self._roll((entry, "open"), "")
            chance = self.OPEN[state] * (0.35 + 0.65 * self.skill.nerve)
            if brave < chance and (calm or state in ("draw", "mirror")):
                if abs(gap) > 62 + slip:
                    go = toward
                elif ready and not busy:
                    dash(toward)
            elif abs(gap) < 40 and state in ("rest", "stuck"):
                go = -toward
        elif abs(x - b.arena.centerx) > 60:
            go = inward
        for key, wx, direction, speed in waves:
            miss, slip, _ = self._roll(key, "wave")
            near = (x - (wx + direction * speed * late)) * direction + slip
            jump = jump or (not miss and 0 < near < 30)
        for key, sx, sy, vx, vy in stars:
            miss, slip, _ = self._roll(key, "stars")
            # Where it will be when it is as far down as the ninja
            when = (b.floor - 9 - sy) / vy if vy > 0.05 else 99.0
            spot, frames = sx + vx * when, when - late + slip
            if not miss and 0 < frames < 18 and abs(spot - x) < 14:
                if ready and frames < 9:
                    dash(-1 if vx > 0 else 1)
                else:
                    go = 1 if x >= spot else -1
        if jump and ground:
            p.jump()
        game.movement = [go < 0, go > 0]


class Masher:
    """Knows one trick: run at him and dash whenever the dash is ready. Sees him 200 ms late."""

    REACH = 66
    AIRY = {"wait", "intro", "hurt", "roar", "hop", "leap", "charge", "vanish", "climb"}  # nothing to hit

    def __init__(self) -> None:
        self.seen: deque = deque(maxlen=13)

    def act(self, game) -> None:
        b, p = game.boss, game.player
        self.seen.append((b.state, b.x))
        state, x = self.seen[0]
        gap = x - p.rect().centerx
        toward = 1 if gap > 0 else -1
        game.movement = [False, False]
        if state in self.AIRY:
            return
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


# What the trained ninja sees of a guardian's state
STATES = ("rest", "draw", "cut", "sheathe", "climb", "cling", "descend", "vanish", "plunge", "stuck", "stance", "rush",
          "slash", "breath", "stumble", "mirror", "hop", "hurt", "roar")  # fmt: skip


def side(game) -> int:
    """The ninja sees the fight so that the guardian is always on the right."""
    return 1 if game.boss.x >= game.player.rect().centerx else -1


def sees(game) -> np.ndarray:
    """A fight against the Red Shadow as numbers, for a net at the ninja's controls."""
    b, p, s = game.boss, game.player, side(game)
    r, half = p.rect(), b.arena.w / 2
    out = [
        (r.centerx - b.arena.centerx) / half * s, (b.x - r.centerx) / half * s, (b.floor - r.bottom) / 60,
        (b.floor - b.y) / 90, p.velocity[1] / 3, p.dashing / 60, float(p.collisions["down"]), p.invulnerable / 90,
        p.lives / 3, b.hp / b.HITS, b.phase / 3, min(b.t, 120) / 60, (-1 if b.flip else 1) * s, float(b.blinking),
        *(float(b.state == name) for name in STATES),
    ]  # fmt: skip
    phase = b.PHASES[b.phase - 1]
    shown = [0.0] * 4
    if b.state == "draw" and b.line is not None:
        total = phase.draw if len(b.lines) == phase.cuts - 1 else phase.again
        shown[2 * b.line : 2 * b.line + 2] = [1.0, (total - b.t) / 60]
    for k, m in enumerate(b.mirrors):
        left = SPLIT + k * EACH - b.t
        if m[2] == "ready" and 0 < left <= MIRROR_LINE and not shown[2 * m[1]]:
            shown[2 * m[1] : 2 * m[1] + 2] = [1.0, left / 60]
    out += shown
    stars = sorted((q for q in game.projectiles if q["owner"] == "enemy"), key=lambda q: abs(q["pos"][0] - r.centerx))
    for k in range(3):
        if k < len(stars):
            (x, y), (vx, vy) = stars[k]["pos"], stars[k]["vel"]
            out += [1.0, (x - r.centerx) / 80 * s, (y - r.centery) / 80, vx / 3 * s, vy / 3]
        else:
            out += [0.0] * 5
    waves = sorted(b.waves, key=lambda w: abs(w.x - r.centerx))
    out += [1.0, (waves[0].x - r.centerx) / 80 * s, waves[0].direction * s] if waves else [0.0] * 3
    return np.asarray(out, dtype=np.float32)


SCRIPTED = {"gatekeeper": HumanNinja, "deep_warden": ShadowNinja}


def make(name: str, seed: int, brain: Optional[Any] = None, kind: str = "gatekeeper"):
    if name == "masher":
        return Masher()
    if name == "someone":
        return SCRIPTED[kind](some_skill(random.Random(seed)), seed)
    if name in SKILLS:
        return SCRIPTED[kind](SKILLS[name], seed)
    return TrainedNinja(brain, sees, side)


__all__ = ["HumanNinja", "MOVES", "Masher", "SKILLS", "ShadowNinja", "TrainedNinja", "make", "sees", "side"]
