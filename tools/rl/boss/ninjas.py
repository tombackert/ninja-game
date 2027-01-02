"""Stand-ins for players: scripted ninjas with human flaws, and a trained one.

A `HumanNinja` sees the fight `delay` frames late, misses some of the boss's
attacks (`lapse`), times his moves a little wrong (`jitter`) and goes for only
some of the openings (`nerve`). Everybody is worse at some attacks than at others
(`weak`): that is what a guardian's net can find out. Nobody measured real players for these
numbers: they rank ninjas, they do not predict how often a person wins.
"""

from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass
from typing import Any, Optional

import numpy as np

from scripts.boss import FLAME_W, HARMLESS, W
from scripts.constants import DASH_MIN_ACTIVE_ABS
from scripts.guardians.ember import CHAINS, PLATE_W, PLATES, SEARS, SWING, WARMS
from scripts.guardians.king import DROP, HOVER
from scripts.guardians.lamp import AGAIN, AIM, CHAIN, REACH
from scripts.guardians.serpent import AGAIN as SOONER
from scripts.guardians.serpent import LUNGE as BITE
from scripts.guardians.serpent import RING
from scripts.guardians.shadow import EACH, LOCK, MIRROR_LINE, PLUNGE, SPLIT
from scripts.guardians.stone import DROP_WARN
from scripts.guardians.tide import CAST, FALLING, HIGH_TIDE, LET_GO, LUNGE, LUNGE_TO, NEXT_SNAP, REACH_X, RISE, TAUT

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
    DANGERS: tuple = ("low", "high", "stars", "drop", "rush", "wave")

    def __init__(self, skill: Skill, seed: int):
        self.skill, self.rng = skill, random.Random(seed)
        self.seen: deque = deque(maxlen=skill.delay + 1)
        self.entries, self.last = 0, ("", 0)
        self.rolls: dict = {}
        level = 2.0 if skill.name == "someone" else 1.4
        self.weak = {k: level ** self.rng.uniform(-1, 1) for k in self.DANGERS}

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


class StoneNinja(ShadowNinja):
    """Knows the Stonebound: leaves cracked floor, jumps waves, stands between the marks,
    dashes through the ball, and strikes while it is stuck."""

    OPEN = {"dazed": 1.0, "spent": 1.0, "recover": 0.8, "call": 0.5, "burst": 0.35, "quake": 0.25,
            "rest": 0.35, "curl": 0.2, "crouch": 0.2}  # fmt: skip
    DANGERS = ("grow", "roll", "wave", "rain", "leap")

    def _look(self, game) -> tuple:
        b = game.boss
        now = (b.state, b.step, b.again)
        if now != self.last:
            self.last = now
            self.entries += 1
        # An icicle needs about 42 frames from the roof to the floor
        marks = [((b.step, i.x), i.x, DROP_WARN + 42 - i.age) for i in b.icicles if i.age >= 0]
        crystals = [((b.tick - c.age, c.column), c.x, c.warn - c.age, c.cracked, c.solid) for c in b.crystals]
        return (
            b.state, self.entries, b.x, b.y, b.flip, b.t, b.blinking, b.jump[1:3], crystals, marks,
            [((b.tick - w.age, w.direction), w.x, w.direction, w.speed) for w in b.waves],
        )  # fmt: skip

    def act(self, game) -> None:
        b, p = game.boss, game.player
        self.seen.append(self._look(game))
        state, entry, bx, by, flip, since, blinking, (to, flight), crystals, marks, waves = self.seen[0]
        late = len(self.seen) - 1
        x, ground, ready = p.rect().centerx, p.collisions["down"], not p.dashing
        left, right = b.arena.left, b.arena.right
        phase = b.PHASES[b.phase - 1]
        go = 0
        jump = False

        def dash(way: int) -> None:
            p.flip = way < 0
            p.dash()

        gap = bx - x
        toward = 1 if gap > 0 else -1
        inward = 1 if x < b.arena.centerx else -1
        walls = [c[1] for c in crystals if c[4] and not (state == "roll" and c[3])]  # (the cracked ones do not hold)
        clear = not any(min(x, bx) < w < max(x, bx) for w in walls)
        if state in self.OPEN and abs(by - b.floor) < 24 and not blinking:
            _, slip, brave = self._roll((entry, "open"), "")
            if brave < self.OPEN[state] * (0.35 + 0.65 * self.skill.nerve):
                if abs(gap) > 62 + slip or not clear:
                    go = toward
                elif ready:
                    dash(toward)
            elif abs(gap) < 46 and state not in b.HARMLESS:
                go = -toward
        elif state == "roll":
            miss, slip, _ = self._roll((b.step, "roll"), "roll")
            way = -1 if flip else 1
            near = (x - (bx + way * phase.roll * late)) * way
            if not miss and clear and -8 < near < 52 + slip:
                if ready:
                    dash(-way)
                elif ground:
                    jump = True
        elif state == "leap":
            miss, slip, _ = self._roll((entry, "leap"), "leap")
            if not miss and abs(to - x) < 46 + slip:
                go = -1 if x < to else 1
                if (go < 0 and x < left + 30) or (go > 0 and x > right - 30):
                    go = -go
                if flight - since - late < 14 and abs(to - x) < 24 and ready:
                    dash(go)
        elif abs(x - b.arena.centerx) > 70 and state != "call":
            go = inward
        for key, cx, frames, _, _ in crystals:
            miss, slip, _ = self._roll(key, "grow")
            if not miss and -8 < frames - late and abs(cx - x) < 15 + slip / 4:
                go = -1 if x < cx else 1
                if (go < 0 and x < left + 20) or (go > 0 and x > right - 20):
                    go = -go
                if frames - late < 12 and ready:
                    dash(go)
        coming = [m[1] for m in marks if m[2] - late < 62 and not self._roll(m[0], "rain")[0]]
        if coming and any(abs(m - x) < 11 for m in coming):
            free = [s for s in range(left + 8, right - 8, 4) if all(abs(s - m) > 13 for m in coming)]
            spot = min(free, key=lambda s: abs(s - x), default=x)
            go = 0 if abs(spot - x) < 2 else (1 if spot > x else -1)
        elif coming and go and any(0 < (m - x) * go < 24 for m in coming):
            go = 0  # waits for it to fall
        for key, wx, direction, speed in waves:
            miss, slip, _ = self._roll(key, "wave")
            now = wx + direction * speed * late
            near = (x - now) * direction + slip
            hidden = any(min(x, now) < w < max(x, now) for w in walls)
            jump = jump or (not miss and not hidden and 0 < near < 30)
        if go and any(0 < (w - x) * go < 22 for w in walls):
            jump = True  # over the crystal
        if jump and ground:
            p.jump()
        game.movement = [go < 0, go > 0]


class EmberNinja(ShadowNinja):
    """Knows the Ember Keeper: leaves what glows, takes to the chains when all of it does, goes up or
    through him when he spins, and strikes while the hammer is stuck or away."""

    OPEN = {"stuck": 1.0, "spent": 1.0, "empty": 0.85, "dizzy": 0.9, "recover": 0.6, "scoop": 0.4, "aim": 0.3,
            "forge": 0.25, "rest": 0.35, "crouch": 0.2, "land": 0.3, "catch": 0.3}  # fmt: skip
    DANGERS = ("heat", "smash", "wave", "whirl", "coals", "toss", "chain")

    def _look(self, game) -> tuple:
        b = game.boss
        now = (b.state, b.step, b.again)
        if now != self.last:
            self.last = now
            self.entries += 1
        maul = None if b.maul is None else (b.maul.x, b.maul.side * b.maul.speed, b.maul.back)
        return (
            b.state, self.entries, b.x, b.y, b.flip, b.t, b.blinking, b.target, b.jump[2], maul,
            [((b.step, b.tick - h.age, h.index), h.index, h.warn - h.age, h.warn + h.burn - h.age) for h in b.heats],
            [((b.tick - w.age, w.direction), w.x, w.direction, w.speed) for w in b.waves],
            [((b.step, b.again, c.to), c.to, c.age, c.landed, c.x) for c in b.coals if c.age > 0], tuple(b.warmth),
        )  # fmt: skip

    def act(self, game) -> None:
        b, p = game.boss, game.player
        self.seen.append(self._look(game))
        state, entry, bx, by, flip, since, blinking, to, flight, maul, heats, waves, coals, warmth = self.seen[0]
        late = len(self.seen) - 1
        r = p.rect()
        x, ground, ready = r.centerx, p.collisions["down"], not p.dashing
        left, right = b.arena.left, b.arena.right
        phase = b.PHASES[b.phase - 1]
        up = ground and b.floor - r.bottom > 20  # on a plate that hangs
        busy = abs(p.dashing) >= DASH_MIN_ACTIVE_ABS
        go, jump = 0, False

        def dash(way: int) -> None:
            p.flip = way < 0
            p.dash()

        def climb() -> None:
            """To the nearest plate on chains, and stay."""
            nonlocal go, jump
            spot = min((left + c for c in CHAINS), key=lambda c: abs(c - x))
            go = 0 if abs(spot - x) < 5 else (1 if spot > x else -1)
            jump = jump or (not up and abs(spot - x) < 30)

        gap = bx - x
        toward = 1 if gap > 0 else -1
        # The floor: which plates are about to burn, or do
        hot, ends = {}, {}
        for key, index, warn, end in heats:
            miss, slip, _ = self._roll(key, "heat")
            if not miss and end - late > 0:
                hot[index], ends[index] = warn - late + slip, end - late
        here = min(PLATES - 1, max(0, (x - left) // PLATE_W))
        for way in (-5, 5):  # a foot on the next one counts
            there = min(PLATES - 1, max(0, (x + way - left) // PLATE_W))
            here = there if there in hot and here not in hot else here

        def reach(k: int) -> bool:
            """Is the way to plate `k` cool?"""
            return not any(hot.get(i, 99) < 8 for i in range(min(k, here), max(k, here) + 1))

        brave = 1.0
        if state in self.OPEN and abs(by - b.floor) < 24 and not blinking:
            _, slip, brave = self._roll((entry, "open"), "")
        attacking = brave < self.OPEN.get(state, 0) * (0.35 + 0.65 * self.skill.nerve)
        every = state == "blaze" or (len(hot) == PLATES and max(ends.values()) - min(ends.values()) < 20)
        if every:
            miss, slip, _ = self._roll((b.step, "blaze"), "heat")
            if not miss:
                climb()
        elif attacking and (reach(min(PLATES - 1, max(0, int(bx - left) // PLATE_W))) or abs(gap) < 62):
            if up:
                go = toward
            elif abs(gap) > 58 + slip:
                go = toward
            elif ready and not busy:
                dash(toward)
        elif state in ("wind", "whirl"):
            miss, slip, _ = self._roll((b.step, "whirl"), "whirl")
            way = -1 if flip else 1
            near = (x - (bx + way * phase.spin * late * (state == "whirl"))) * way
            if not miss:
                spot = min((left + c for c in CHAINS), key=lambda c: abs(c - x))
                if up or (near > 90 and (spot - bx) * way > 40):
                    climb()
                elif state == "whirl" and SWING - 6 < near < SWING + 14 + slip and ready:
                    dash(-way)
                elif state == "whirl" and 0 < near < SWING + 10 and ground and not ready:
                    jump = True
        elif state == "aim" and abs(gap) < 110 and not up:  # too near for the hammer
            miss, slip, _ = self._roll((b.step, False, "toss"), "toss")
            go = -toward if left + 20 < x < right - 20 else 0
            jump = not miss and abs(gap) < 76 and abs(38 + slip - since - late) < 2
        elif state == "leap":
            miss, slip, _ = self._roll((entry, "smash"), "smash")
            if not miss and abs(to - x) < 34 + slip:
                go = -1 if flip else 1  # away from where he comes down himself
                if (go < 0 and x < left + 30) or (go > 0 and x > right - 30):
                    go = -go
                if flight - since - late < 16 and (x - to) * go < 16 and ready:
                    dash(go)
            if up and not miss:  # up there the hammer comes, too: off with a jump, over the wave
                go = 0 if flight - since - late > 24 else go
                jump = flight - since - late <= 24
            # The wave is quicker than any reaction this near: jump as he comes down
            if not miss and abs(flight - since - late - 3 + slip / 2) < 3 and abs(to - x) < 74 and not up:
                jump = True
        elif abs(gap) < 50 and state not in b.HARMLESS and state in self.OPEN and not up:
            go = -toward if left + 30 < x < right - 30 else 0
        elif abs(x - b.arena.centerx) > 90 and not hot:
            go = 1 if x < b.arena.centerx else -1
        if here in hot and not up and not every:  # off this plate, to the nearest one that is cool by then
            cool = [k for k in range(PLATES) if k not in hot or ends[k] < hot[here] - 10]
            edge = min(cool, key=lambda k: abs(left + k * PLATE_W + PLATE_W / 2 - x), default=here)
            if hot[here] < 52 and edge != here:
                go = 1 if edge > here else -1
                near = x - left - (here + (go > 0)) * PLATE_W  # px to the seam
                if edge in hot and ends[edge] > 7 and abs(near) < 12:
                    go = 0  # waits at the seam until it has burnt out
                elif hot[here] < 12 and ready and abs(near) > 8:
                    end = min(PLATES - 1, max(0, (x + go * 63 - left) // PLATE_W))
                    if end not in hot or hot[end] > 12:
                        dash(go)
                    elif ground:
                        jump = True
        elif go and not up and not attacking:  # not onto one that burns
            there = min(PLATES - 1, max(0, (x + go * 14 - left) // PLATE_W))
            if there != here and hot.get(there, 99) < 14:
                go = 0
        for k, c in enumerate(CHAINS):  # it gets warm up here
            if up and abs(left + c - x) < 28:
                miss, slip, _ = self._roll((b.step, k, "chain"), "chain")
                if warmth[k] > WARMS + 10 + slip and not miss or warmth[k] > SEARS - 24:
                    go = go or (1 if c < 160 else -1)
        if maul is not None:
            mx, speed, back = maul
            miss, slip, _ = self._roll((b.step, back, "toss"), "toss")
            near = (x - (mx + speed * late)) * (1 if speed > 0 else -1) + slip
            if not miss and 0 < near < (54 if not back else 60):
                if not back and not up:
                    if ready and attacking:
                        dash(-1 if speed > 0 else 1)
                    else:
                        jump = True
                elif back and up:
                    go = go or (1 if x < b.arena.centerx else -1)
                elif back:
                    jump = False
        if not busy and maul is None:
            spots = [(key, c) for key, c, age, landed, _ in coals if landed < 0 or landed < 24]
            near_by = [c for key, c in spots if not self._roll(key, "coals")[0] and abs(c - x) < 12]
            if near_by:
                free = [s for s in range(left + 8, right - 8, 4) if all(abs(s - c) > 13 for _, c in spots)]
                spot = min(free, key=lambda s: abs(s - x), default=x)
                go = 0 if abs(spot - x) < 2 else (1 if spot > x else -1)
        for key, wx, direction, speed in waves:
            miss, slip, _ = self._roll(key, "wave")
            near = (x - (wx + direction * speed * late)) * direction + slip
            if not miss and 0 < near < 30 and not up:
                jump = True
            if not miss and not ground and -10 < near < 44 and not hot:
                go = -direction  # over it, not along with it
        if jump and ground:
            p.jump()
        game.movement = [go < 0, go > 0]


class TideNinja(ShadowNinja):
    """Knows the Tidebound: jumps the claw and the waves, steps aside for what comes from above, changes
    rafts where the water boils, dashes through her wave, and strikes while she lies on her back."""

    OPEN = {"tipped": 1.0, "washed": 0.95, "recover": 0.5, "rest": 0.35, "blowing": 0.45, "swing": 0.35, "reach": 0.1,
            "cast": 0.3}  # fmt: skip
    DANGERS = ("snap", "bubble", "drop", "wave", "rise", "anchor", "haul", "ride")

    def _look(self, game) -> tuple:
        b = game.boss
        now = (b.state, b.step, b.again)
        if now != self.last:
            self.last = now
            self.entries += 1
        return (
            b.state, self.entries, b.x, b.y, b.flip, b.t, b.blinking, b.target, b.again,
            [(id(u), u.x, u.side, b.floor - u.y) for u in b.bubbles if not u.burst],
            [((b.tick - w.age, w.direction), w.x, w.direction, w.speed) for w in b.waves],
            [(f.rect.centerx, f.under) for f in b.rafts], b.level, None if b.anchor is None else b.anchor.age,
        )  # fmt: skip

    def act(self, game) -> None:
        b, p = game.boss, game.player
        self.seen.append(self._look(game))
        state, entry, bx, by, flip, since, blinking, to, again, bubbles, waves, rafts, level, anchor = self.seen[0]
        late = len(self.seen) - 1
        r = p.rect()
        x, ground, ready = r.centerx, p.collisions["down"], not p.dashing
        left, right = b.arena.left, b.arena.right
        phase = b.PHASES[b.phase - 1]
        busy = abs(p.dashing) >= DASH_MIN_ACTIVE_ABS
        wet = p.water is not None
        go, jump = 0, False

        def dash(way: int) -> None:
            p.flip = way < 0
            p.dash()

        def aside(spot: float, room: float) -> int:
            """The way off `spot`, not into a corner."""
            way = 1 if x >= spot else -1
            if (way < 0 and spot - room < left + 8) or (way > 0 and spot + room > right - 8):
                way = -way
            return way

        gap = bx - x
        toward = 1 if gap > 0 else -1
        side = -1 if flip else 1
        ahead = (x - bx) * side  # px before her
        brave = 1.0
        if state in self.OPEN and abs(by - b.floor) < 24 and not blinking:
            _, slip, brave = self._roll((entry, "open"), "")
        attacking = brave < self.OPEN.get(state, 0) * (0.35 + 0.65 * self.skill.nerve)
        if attacking and not wet:
            if abs(gap) > 58 + slip:
                go = toward
            elif ready and not busy:
                dash(toward)
        elif state in ("reach", "snap"):
            miss, slip, _ = self._roll((b.step, again, "snap"), "snap")
            warn = phase.reach if again == phase.snaps - 1 else NEXT_SNAP
            when = (warn if state == "reach" else 0) - since - late  # frames until it comes
            if not miss and -2 < ahead < LUNGE_TO + REACH_X[1] + 14:
                if when < 8 + slip and when > -LUNGE and ready and ahead < 70:
                    dash(-side)  # past her
                elif when < 10 + slip and ahead >= 70:
                    jump = True
                elif ahead > 90:
                    go = side if left + 20 < x < right - 20 else 0
        elif state in ("roof", "let_go", "plunge"):
            miss, slip, _ = self._roll((b.step, again, "drop"), "drop")
            if not miss:
                fall = (LET_GO if state == "let_go" else 0) + (FALLING if state != "roof" else 99) - since - late
                if state == "roof":
                    go = aside(bx, 60) if abs(gap) < 40 else 0
                elif abs(x - to) < 46 + slip:
                    go = aside(to, 46)
                    if abs(x - to) < 30 and fall < 14 and ready:
                        dash(go)
                if state == "plunge" and abs(fall - 3 + slip / 2) < 3 and abs(to - x) < 74:
                    jump = True  # the wave is quicker than any reaction this near
        elif state in ("call", "dive", "under", "rise", "ebb"):
            miss, slip, _ = self._roll((b.step, again, "rise"), "rise")
            spots = [f[0] for f in rafts if not f[1]] or [left + 160]
            home = min(spots, key=lambda c: abs(c - x))
            boiling = state == "rise" and since < RISE - 12 or (state == "under" and since >= phase.follow)
            if boiling and not miss and abs(x - bx) < 44 + slip / 2:
                away = [c for c in spots if abs(c - bx) > 46]
                aim = min(away, key=lambda c: abs(c - x), default=x + aside(bx, 60) * 60)
                go = 1 if aim > x else -1
                jump = True
                if not ground and ready and p.velocity[1] > -1 and abs(aim - x) > 40:
                    dash(go)
            elif boiling and abs(home - bx) < 44:
                go = 0
            else:
                go = 0 if abs(home - x) < 6 else (1 if home > x else -1)
                jump = level > HIGH_TIDE / 2 and r.bottom > b.floor - level - 3 and abs(home - x) < 40
        elif state in ("swing", "cast") and (state == "swing" or since + late < CAST):
            miss, slip, _ = self._roll((b.step, again, "anchor"), "anchor")
            when = (phase.swing if state == "swing" else 0) + CAST - since - late
            if not miss and abs(x - to) < 26 and when < CAST + 10 + slip:
                go = aside(to, 30)
        elif state in ("cast", "haul"):
            miss, slip, _ = self._roll((b.step, again, "haul"), "haul")
            near = ahead - (phase.haul * late if state == "haul" else 0)
            when = CAST + TAUT - since - late if state == "cast" else 0
            reach = abs(to - bx) + 30
            if not miss and ahead < reach:
                if state == "haul" and -6 < near < 46 + slip and ready:
                    dash(-side)
                elif state == "haul" and 0 < near < 60 + slip and not ready or (when < 4 + slip and 0 < near < 60):
                    jump = True
        elif state == "ride":
            miss, slip, _ = self._roll((b.step, "ride"), "ride")
            near = ahead - phase.ride * late
            if not miss and 8 < near < 44 + slip and ready:
                dash(-side)
        elif abs(gap) < 56 and state not in b.HARMLESS:
            go = -toward if left + 30 < x < right - 30 else 0
        elif abs(x - b.arena.centerx) > 70:
            go = 1 if x < b.arena.centerx else -1
        for key, ux, way, high in bubbles:
            miss, slip, _ = self._roll(key, "bubble")
            near = (x - (ux + way * 1.35 * late)) * way + slip / 2
            feet = b.floor - r.bottom
            if miss or not -4 < near < 30:
                continue
            if feet - 9 < high < feet + 24:  # at the ninja's height
                if high < feet + 15 and ground:
                    jump = True
                elif ready and near < 20 and not busy:
                    dash(-way)
            elif high >= feet + 24:
                jump = False
        for key, wx, direction, speed in waves:
            miss, slip, _ = self._roll(key, "wave")
            near = (x - (wx + direction * speed * late)) * direction + slip
            if not miss and 0 < near < 30:
                jump = True
            if not miss and not ground and -10 < near < 44 and not go:
                go = -direction
        if jump and (ground or wet):
            p.jump()
        game.movement = [go < 0, go > 0]


class KingNinja(ShadowNinja):
    """Knows the Stone King: runs from a fist, jumps a hand, the crown and the dunes, stays down
    under the high crown, runs against the sand, and climbs the arm that is stuck."""

    DANGERS = ("fist", "hand", "clap", "low", "high", "wave")
    aim: Optional[float] = None  # the step it jumps for
    way = 1  # where it runs under a fist

    def _look(self, game) -> tuple:
        b = game.boss
        now = (b.state, b.step, b.again)
        if now != self.last:
            self.last = now
            self.entries += 1
        c = b.crown
        crown = None
        if c is not None and 0 <= c.leg < len(c.lanes):
            crown = ((b.step, c.leg), c.x, -c.side, c.speed, c.lanes[c.leg] > 20)
        fists = []  # (x, frames until it is down)
        if b.state in ("hang", "drop"):
            phase = b.PHASES[b.phase - 1]
            follow = phase.follow if b.attack == "slam" and b.again == phase.fists - 1 else phase.follow * 3 // 4
            fists.append((b.hand.x, follow + DROP - b.t if b.state == "hang" else DROP - b.t))
        elif b.state == "storm":
            for hand in b.hands:
                t = b._blow(hand)
                if hand.pose == "fist" and 6 < t < HOVER + 18 + DROP:
                    fists.append((hand.x, HOVER + 18 + DROP - t))
        return (
            b.state, self.entries, b.t, b.hand.x, b.hand.ahead, b.hand.side, b.flow, crown, fists,
            [((b.tick - w.age, w.direction), w.x, w.direction, w.speed) for w in b.waves],
        )  # fmt: skip

    def act(self, game) -> None:
        b, p = game.boss, game.player
        self.seen.append(self._look(game))
        state, entry, since, hx, ahead, side, flow, crown, fists, waves = self.seen[0]
        late = len(self.seen) - 1
        r = p.rect()
        x, ground, ready = r.centerx, p.collisions["down"], not p.dashing
        left, right = b.arena.left, b.arena.right
        phase = b.PHASES[b.phase - 1]
        inward = 1 if x < b.arena.centerx else -1
        go, jump = 0, False

        def dash(way: int) -> None:
            p.flip = way < 0
            p.dash()

        if state == "stuck" and b.held is not None:
            _, slip, brave = self._roll((entry, "open"), "")
            if brave < 0.55 + 0.45 * self.skill.nerve:  # there is time to see it
                go, jump = self._climb(b, r, ground, ready, slip, dash)
        elif fists:
            miss, slip, _ = self._roll((entry, "fist"), "fist")
            if not miss:
                # Keeps running; only a wall turns it round
                if (x < left + 34 and self.way < 0) or (x > right - 34 and self.way > 0):
                    self.way = -self.way
                go = self.way
                if ready and any(abs(x - fx) < 27 and -4 < frames - late + slip < 16 for fx, frames in fists):
                    dash(go)
        elif state == "wipe":
            miss, slip, _ = self._roll((entry, "hand"), "hand")
            near = (x - hx - ahead * phase.wipe * late) * ahead - 19
            jump = not miss and 0 < near / phase.wipe < 24 + slip
        elif state == "closing":
            miss, slip, _ = self._roll((entry, "clap"), "clap")
            jump = not miss and phase.clap - since - late < 20 + slip / 2
        elif state == "flowing" or flow:
            go = -side if ground else 0
        elif abs(x - b.arena.centerx) > 60:
            go = inward
        if crown is not None:
            key, cx, way, speed, high = crown
            miss, slip, _ = self._roll(key, "high" if high else "low")
            near = ((x - cx - way * speed * late) * way - 19) / speed
            jump = jump or (0 < near < 22 + slip and high == miss)
        for key, wx, direction, speed in waves:
            miss, slip, _ = self._roll(key, "wave")
            near = (x - (wx + direction * speed * late)) * direction + slip
            jump = jump or (not miss and 0 < near < 30)
        if jump and ground:
            p.jump()
        game.movement = [go < 0, go > 0]

    def _climb(self, b, r, ground, ready, slip, dash) -> tuple[int, bool]:
        """From step to step to his shoulder, then at the crown."""
        x, high, me = r.centerx, b.floor - r.bottom, b.rect()
        gap = me.centerx - x
        toward = 1 if gap > 0 else -1
        if high > b.floor - me.bottom - 6 and abs(gap) < 72 + slip and ready:
            dash(toward)
            return toward, False
        if ground or self.aim is None:  # the highest step a jump reaches from here
            tops = [(s.rect.centerx, b.floor - s.rect.top) for s in b.steps]
            above = [t for t in tops if high + 3 < t[1] <= high + 41]
            near = [t for t in above if abs(t[0] - x) < 46]
            self.aim = near[-1][0] if near else above[0][0] if above else me.centerx
            if not near:
                if abs(self.aim - x) > 90 and ready:
                    dash(1 if self.aim > x else -1)
                return (1 if self.aim > x else -1), False
        way = self.aim - x
        return (0 if abs(way) < 4 else 1 if way > 0 else -1), ground


class LampNinja(ShadowNinja):
    """Knows the Lamplighter: behind a pillar while the lamp burns, or with a dash through its light;
    jumps the staff, the waves and the low ray, steps off the moths, and strikes when the lamp is out."""

    OPEN = {"spent": 1.0, "empty": 0.8, "mirrors": 0.35, "recover": 0.55, "rest": 0.35, "toss": 0.4,
            "stalk": 0.15, "knock": 0.35}  # fmt: skip
    DANGERS = ("beam", "noon", "staff", "wave", "moth", "lantern", "low", "high")

    def _look(self, game) -> tuple:
        b = game.boss
        now = (b.state, b.step, b.again)
        if now != self.last:
            self.last = now
            self.entries += 1
        n = b.lantern
        ray = None
        if b.state == "mirrors":
            lane, wait = b.rays[b.ray]
            if b.t >= wait - AIM:
                ray = ((b.step, b.ray), lane > 20, wait - b.t)
        return (
            b.state, self.entries, b.x, b.y, b.flip, b.t, b.blinking, b.theta, [p.x for p in b.pillars if p.up],
            [(id(m), m.x, m.to, m.dive / 2 - m.age) for m in b.moths if m.diving],
            None if n is None or n.age < 0 or n.back >= 0 else ((b.step, n.swung), n.hook, n.angle, n.ahead,
                                                                n.turn), ray,
            [((b.tick - w.age, w.direction), w.x, w.direction, w.speed) for w in b.waves],
        )  # fmt: skip

    def act(self, game) -> None:
        b, p = game.boss, game.player
        self.seen.append(self._look(game))
        state, entry, bx, by, flip, since, blinking, theta, pillars, moths, lantern, ray, waves = self.seen[0]
        late = len(self.seen) - 1
        r = p.rect()
        x, ground, ready = r.centerx, p.collisions["down"], not p.dashing
        left, right = b.arena.left, b.arena.right
        phase = b.PHASES[b.phase - 1]
        busy = abs(p.dashing) >= DASH_MIN_ACTIVE_ABS
        go, jump = 0, False

        def dash(way: int) -> None:
            p.flip = way < 0
            p.dash()

        gap = bx - x
        toward = 1 if gap > 0 else -1
        inward = 1 if x < b.arena.centerx else -1
        brave = 1.0
        if state in self.OPEN and abs(by - b.floor) < 24 and not blinking:
            _, slip, brave = self._roll((entry, "open"), "")
        swinging = lantern is not None and abs(b.lantern.x - x if b.lantern else 99) < 50
        attacking = brave < self.OPEN.get(state, 0) * (0.35 + 0.65 * self.skill.nerve) and not swinging
        if state in b.ALOFT and state != "drop":
            kind = "noon" if b.attack == "noon" else "beam"
            miss, slip, _ = self._roll((b.step, b.again, kind), kind)
            if pillars:
                near = min(pillars, key=lambda c: abs(c - x))
                out = -1 if near < b.arena.centerx else 1
                aim = near + out * (14 + slip) if not miss else near - out * 20
                go = 0 if abs(aim - x) < 5 else (1 if aim > x else -1)
                if abs(aim - x) > 70 and ready and state in ("dark", "dawn"):
                    dash(go)
            if state == "shine" and theta is not None and not b.shaded(x, r.centery):
                light = b.light[0] + math.tan(min(1.3, max(-1.3, theta + phase.turn * late))) * (
                    b.floor - 8 - b.light[1]
                )
                missed, _, _ = self._roll((b.step, b.again, "through"), kind)  # the second chance: a dash
                if not missed and -6 < x - light < 44 + slip and ready:
                    dash(-1)  # it always comes from the left
        elif attacking:
            if abs(gap) > 58 + slip:
                go = toward
            elif ready and not busy:
                dash(toward)
        elif state in ("stalk", "heft", "reap"):
            miss, slip, _ = self._roll((b.step, b.again, "staff"), "staff")
            wait = phase.heft if b.again == phase.reaps else AGAIN
            when = (wait if state == "heft" else 0) - since - late
            if not miss and state == "heft" and when < 11 + slip and abs(gap) < REACH + 26:
                jump = True
            elif abs(gap) < 70:
                go = -toward if left + 24 < x < right - 24 else 0
        elif abs(gap) < 52 and state not in b.HARMLESS:
            go = -toward if left + 30 < x < right - 30 else 0
        elif abs(x - b.arena.centerx) > 90:
            go = inward
        if lantern is not None:
            key, hook, angle, ahead, turn = lantern
            miss, slip, _ = self._roll(key, "lantern")
            low = abs(x - hook) < 64
            now = hook + math.sin(angle) * CHAIN + ahead * turn * CHAIN * late
            near = (x - now) * ahead
            if low and not attacking:
                go = 1 if x > hook else -1
            if low and not miss and 0 < near < 62 + 2 * slip:
                if ready and near < 36 + slip:
                    dash(-ahead)
                elif not ready or near > 44:
                    jump = not ready
        for key, mx, to, when in moths:
            miss, slip, _ = self._roll(key, "moth")
            when -= late
            if not miss and -8 < when < 44 + slip and abs(to - x) < 34:
                way = 1 if to >= mx else -1
                if when < 12 and ready:
                    dash(-way)  # under it, or through it
                else:
                    go = -way
        if ray is not None:
            key, high, when = ray
            miss, slip, _ = self._roll(key, "high" if high else "low")
            when -= late
            if high == miss:
                jump = jump or 0 < when < 20 + slip
            elif high and when < 40:
                jump = False
        for key, wx, direction, speed in waves:
            miss, slip, _ = self._roll(key, "wave")
            near = (x - (wx + direction * speed * late)) * direction + slip
            jump = jump or (not miss and 0 < near < 30)
        if jump and ground:
            p.jump()
        game.movement = [go < 0, go > 0]


class SerpentNinja(ShadowNinja):
    """Knows the temple serpent: runs from her bite, jumps her head and her tail, walks
    along her back over the venom, dashes out of her coil, and strikes her brow."""

    DANGERS = ("serpent_warden", "tail", "venom", "coil")

    def _look(self, game) -> tuple:
        b = game.boss
        now = (b.state, b.step, b.again)
        if now != self.last:
            self.last = now
            self.entries += 1
        phase = b.PHASES[b.phase - 1]
        aim = phase.aim if b.again == phase.bites - 1 else round(phase.aim * SOONER)
        tip = b.way.at(b.s)
        return (
            b.state, self.entries, b.x, b.y, b.t, b.target, aim, b.way.side,
            b.attack == "glide" and b.again < phase.leaps,
            [((b.tick - w.age, w.direction), w.x, w.direction, w.speed) for w in b.waves],
            [(id(d), d.to, d.age) for d in b.drops if d.along is None],
            [(id(d), d.x) for d in b.drops if d.along is not None],
            [x for x, _ in b.pools], tip, b.ring[0], id(game.player) in b.held, [b.left + m for m in b._touches()],
            phase,
        )  # fmt: skip

    def act(self, game) -> None:
        b, p = game.boss, game.player
        self.seen.append(self._look(game))
        (state, entry, bx, by, since, target, aim, way, leaping, waves, drops, bolts, pools, tip, ring, held, marks,
         phase) = self.seen[0]  # fmt: skip
        late = len(self.seen) - 1
        r = p.rect()
        x, ground, ready = r.centerx, p.collisions["down"], not p.dashing
        left, right, mid = b.arena.left, b.arena.right, b.arena.centerx
        go, jump = 0, False

        def dash(toward: int) -> None:
            p.flip = toward < 0
            p.dash()

        def reach(spot: float, near: float = 4) -> int:
            return 0 if abs(spot - x) < near else 1 if spot > x else -1

        inward = 1 if x < mid else -1
        if state in ("aim", "lunge"):
            miss, slip, _ = self._roll((entry - (state == "lunge"), "bite"), "serpent_warden")
            left_over = aim - since - late + BITE if state == "aim" else BITE - since - late
            if left_over < 30 + slip and not miss:
                go = 1 if x >= target else -1
                if (go < 0 and x < left + 30) or (go > 0 and x > right - 30):
                    go = -go
                if abs(x - target) < 20 and ready and left_over < 15 + slip:
                    dash(go)
            elif left_over >= 30:
                go = reach(mid, 40)
        elif state in ("stuck", "knot"):
            _, slip, brave = self._roll((entry, "open"), "")
            gap = bx - x
            if brave < 0.45 + 0.55 * self.skill.nerve and since + late > 8:
                if abs(gap) > 56 + slip:
                    go = 1 if gap > 0 else -1
                elif ready:
                    dash(1 if gap > 0 else -1)
        elif state == "glide" and leaping:
            miss, slip, _ = self._roll((entry, "leap"), "serpent_warden")
            edges = [left, *marks, right]
            spots = [(a + c) / 2 for a, c in zip(edges, edges[1:])][1:-1]
            if not miss:
                go = reach(min(spots, key=lambda spot: abs(spot - x)), 5)
        elif state == "glide":
            miss, slip, _ = self._roll((entry, "head"), "serpent_warden")
            near = (x - bx - way * phase.speed * late) * way
            jump = not miss and 0 < near < phase.speed * 24 + 2 * slip
            if near < 0:
                go = reach(mid, 50)
        elif state == "span" or state == "bridge":
            miss, slip, _ = self._roll((b.step, "bridge"), "venom")
            on = r.bottom < b.floor - 20
            if on:
                go = way if state == "bridge" else 0
                for key, at in bolts:
                    lost, off, _ = self._roll(key, "venom")
                    near = (at - way * 1.9 * late - x) * way
                    jump = jump or (not lost and 0 < near < 42 + 2 * off)
                brow = (bx - x) * way
                if state == "bridge" and brow < 58 + slip:
                    if ready:
                        dash(way if brow > 0 else -way)
                    elif brow < 30:
                        go = -way if brow < 20 else 0
            elif (not miss and since + late > 30) or state == "bridge":
                jump = (x - tip[0]) * way < -30
                go = way if x * way < (mid - way * 40) * way else 0
        elif state == "squeeze":
            miss, slip, _ = self._roll((entry, "coil"), "coil")
            if held and not miss and since + late > 26 + 3 * slip and ready:
                dash(inward)
        elif abs(x - mid) > 60:
            go = inward
        for key, wx, direction, speed in waves:
            miss, slip, _ = self._roll(key, "tail")
            near = (x - (wx + direction * speed * late)) * direction
            jump = jump or (not miss and 0 < near < 52 + 2 * slip)
        aimed = [to for key, to, _ in drops if not self._roll(key, "venom")[0]]
        wet = [at for at in pools if not self._roll((round(at), b.step), "venom")[0]]
        if state not in ("span", "bridge") and any(abs(at - x) < 23 for at in aimed + wet):
            dry = [c for c in range(left + 8, right - 8, 4) if all(abs(at - c) > 23 for at in aimed + wet)]
            go = reach(min(dry, key=lambda c: abs(c - x) + (0 if c > x else 1), default=x), 2)
        if state not in ("span", "bridge") and go:
            jump = jump or any(0 < (at - x) * go < 27 for at in wet)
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
            if p.collisions["left"] or p.collisions["right"]:
                p.jump()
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


STONE = ("rest", "grow", "curl", "roll", "dazed", "quake", "recover", "call", "crouch", "leap", "burst", "spent", "hop",
         "hurt", "roar")  # fmt: skip


def sees_stone(game) -> np.ndarray:
    """A fight against the Stonebound as numbers."""
    b, p, s = game.boss, game.player, side(game)
    r, half = p.rect(), b.arena.w / 2
    out = [
        (r.centerx - b.arena.centerx) / half * s, (b.x - r.centerx) / half * s, (b.floor - r.bottom) / 60,
        (b.floor - b.y) / 90, p.velocity[1] / 3, p.dashing / 60, float(p.collisions["down"]), p.invulnerable / 90,
        p.lives / 3, b.hp / b.HITS, b.phase / 3, min(b.t, 120) / 60, (-1 if b.flip else 1) * s, float(b.blinking),
        (b.jump[1] - r.centerx) / 80 * s if b.state == "leap" else 0.0,
        *(float(b.state == name) for name in STONE),
    ]  # fmt: skip

    def nearest(things: list, count: int, numbers: Any, size: int) -> None:
        for thing in sorted(things, key=lambda t: abs(t.x - r.centerx))[:count]:
            out.extend([1.0, (thing.x - r.centerx) / 80 * s, *numbers(thing)])
        out.extend([0.0] * (size + 2) * max(0, count - len(things)))

    nearest(b.crystals, 4, lambda c: [(c.warn - c.age) / 60 if not c.up else 0.0, float(c.solid)], 2)
    nearest([i for i in b.icicles if i.age >= 0], 3, lambda i: [(b.floor - i.y) / 160, float(i.age > DROP_WARN)], 2)
    nearest(b.waves, 2, lambda w: [w.direction * s], 1)
    return np.asarray(out, dtype=np.float32)


EMBER = ("rest", "forge", "recover", "crouch", "leap", "land", "stuck", "wind", "whirl", "dizzy", "scoop", "aim",
         "empty",
         "catch", "blaze", "spent", "hop", "hurt", "roar")  # fmt: skip


def sees_ember(game) -> np.ndarray:
    """A fight against the Ember Keeper as numbers."""
    b, p, s = game.boss, game.player, side(game)
    r, half = p.rect(), b.arena.w / 2
    out = [
        (r.centerx - b.arena.centerx) / half * s, (b.x - r.centerx) / half * s, (b.floor - r.bottom) / 60,
        (b.floor - b.y) / 90, p.velocity[1] / 3, p.dashing / 60, float(p.collisions["down"]), p.invulnerable / 90,
        p.lives / 3, b.hp / b.HITS, b.phase / 3, min(b.t, 120) / 60, (-1 if b.flip else 1) * s, float(b.blinking),
        (b.target - r.centerx) / 80 * s if b.state == "leap" else 0.0,
        *(float(b.state == name) for name in EMBER),
    ]  # fmt: skip
    for k in range(PLATES)[::s]:  # the floor, from his far side on
        h = next((h for h in b.heats if h.index == k), None)
        out += [0.0, 0.0] if h is None else [1.0, max(0, h.warn - h.age) / 60]
    for k in (0, 1)[::s]:
        out += [(b.plates[k].rect.centerx - r.centerx) / 80 * s, b.warmth[k] / SEARS]
    coals = sorted((c for c in b.coals if c.age > 0), key=lambda c: abs(c.to - r.centerx))[:3]
    for c in coals:
        out += [1.0, (c.to - r.centerx) / 80 * s, c.age / 60]
    out += [0.0] * 3 * (3 - len(coals))
    waves = sorted(b.waves, key=lambda w: abs(w.x - r.centerx))
    out += [1.0, (waves[0].x - r.centerx) / 80 * s, waves[0].direction * s] if waves else [0.0] * 3
    m = b.maul
    out += [0.0] * 4 if m is None else [1.0, (m.x - r.centerx) / 80 * s, m.side * s, float(m.back)]
    return np.asarray(out, dtype=np.float32)


TIDE = ("rest", "reach", "snap", "recover", "blowing", "scuttle", "wall", "roof", "let_go", "plunge", "leap_up",
        "tipped",
        "call", "dive", "under", "rise", "ebb", "swing", "cast", "haul", "washed", "draw", "ride", "hop", "hurt",
        "roar")  # fmt: skip


def sees_tide(game) -> np.ndarray:
    """A fight against the Tidebound as numbers."""
    b, p, s = game.boss, game.player, side(game)
    r, half = p.rect(), b.arena.w / 2
    falls = b.state in ("roof", "let_go", "plunge", "swing", "cast")
    out = [
        (r.centerx - b.arena.centerx) / half * s, (b.x - r.centerx) / half * s, (b.floor - r.bottom) / 60,
        (b.floor - b.y) / 90, p.velocity[1] / 3, p.dashing / 60, float(p.collisions["down"]), p.invulnerable / 90,
        p.lives / 3, b.hp / b.HITS, b.phase / 3, min(b.t, 120) / 60, (-1 if b.flip else 1) * s, float(b.blinking),
        (b.target - r.centerx) / 80 * s if falls else 0.0, b.level / HIGH_TIDE, float(p.water is not None),
        *(float(b.state == name) for name in TIDE),
    ]  # fmt: skip
    for f in b.rafts[::s]:
        out += [(f.rect.centerx - r.centerx) / 80 * s, float(f.under > 0)]
    bubbles = sorted((u for u in b.bubbles if not u.burst), key=lambda u: abs(u.x - r.centerx))[:3]
    for u in bubbles:
        out += [1.0, (u.x - r.centerx) / 80 * s, (u.y - r.centery) / 40, u.side * s]
    out += [0.0] * 4 * (3 - len(bubbles))
    waves = sorted(b.waves, key=lambda w: abs(w.x - r.centerx))
    out += [1.0, (waves[0].x - r.centerx) / 80 * s, waves[0].direction * s] if waves else [0.0] * 3
    return np.asarray(out, dtype=np.float32)


KING = ("rest", "hang", "drop", "lift", "stuck", "pull", "wind", "wipe", "doff", "bare", "dig", "flowing", "spread",
        "closing", "storm", "recover", "hop", "hurt", "roar")  # fmt: skip


def sees_king(game) -> np.ndarray:
    """A fight against the Stone King as numbers."""
    b, p, s = game.boss, game.player, side(game)
    r, half = p.rect(), b.arena.w / 2
    out = [
        (r.centerx - b.arena.centerx) / half * s, (b.x - r.centerx) / half * s, (b.floor - r.bottom) / 60,
        (b.floor - b.y) / 90, p.velocity[1] / 3, p.dashing / 60, float(p.collisions["down"]), p.invulnerable / 90,
        p.lives / 3, b.hp / b.HITS, b.phase / 3, min(b.t, 240) / 120, b.flow * s, b.hand.ahead * s,
        *(float(b.state == name) for name in KING),
    ]  # fmt: skip
    for hand in b.hands[::s]:
        out += [(hand.x - r.centerx) / 80 * s, (b.floor - hand.y) / 90, float(hand is b.hand), float(hand is b.held)]
    for step in b.steps:
        out += [(step.rect.centerx - r.centerx) / 80 * s, (r.bottom - step.rect.top) / 60] if b.held else [0.0] * 2
    c = b.crown
    out += [0.0] * 4 if c is None else [1.0, (c.x - r.centerx) / 80 * s, (b.floor - c.y) / 40, -c.side * s]
    for w in sorted(b.waves, key=lambda w: abs(w.x - r.centerx))[:2]:
        out += [1.0, (w.x - r.centerx) / 80 * s, w.direction * s]
    out += [0.0] * 3 * (2 - min(2, len(b.waves)))
    return np.asarray(out, dtype=np.float32)


LAMP = ("rest", "climb", "crank", "shine", "dark", "drop", "spent", "stalk", "heft", "reap", "knock", "lid", "toss",
        "empty", "mirrors", "dawn", "noon", "recover", "hop", "hurt", "roar")  # fmt: skip


def sees_lamp(game) -> np.ndarray:
    """A fight against the Lamplighter as numbers."""
    b, p, s = game.boss, game.player, side(game)
    r, half = p.rect(), b.arena.w / 2
    out = [
        (r.centerx - b.arena.centerx) / half * s, (b.x - r.centerx) / half * s, (b.floor - r.bottom) / 60,
        (b.floor - b.y) / 90, p.velocity[1] / 3, p.dashing / 60, float(p.collisions["down"]), p.invulnerable / 90,
        p.lives / 3, b.hp / b.HITS, b.phase / 3, min(b.t, 120) / 60, (-1 if b.flip else 1) * s, float(b.blinking),
        float(b.shaded(r.centerx, r.centery)), *([0.0, 0.0] if b.theta is None else [1.0, b.theta * s]), float(s),
        *(float(b.state == name) for name in LAMP),
    ]  # fmt: skip
    for pillar in b.pillars[::s]:
        out += [(pillar.x - r.centerx) / 80 * s, float(pillar.up), pillar.rise]
    moths = sorted((m for m in b.moths if m.burnt < 0), key=lambda m: (not m.diving, abs(m.x - r.centerx)))[:2]
    for m in moths:
        out += [1.0, (m.x - r.centerx) / 80 * s, (m.y - r.centery) / 80, float(m.diving), m.side * s]
    out += [0.0] * 5 * (2 - len(moths))
    n = b.lantern
    out += [0.0] * 4 if n is None else [1.0, (n.x - r.centerx) / 80 * s, (b.floor - n.y) / 60, n.ahead * s]
    lane, wait = b.rays[b.ray] if b.state == "mirrors" else (0, 0)
    out += [lane / 33, (wait - b.t) / 60 if lane else 0.0]
    waves = sorted(b.waves, key=lambda w: abs(w.x - r.centerx))
    out += [1.0, (waves[0].x - r.centerx) / 80 * s, waves[0].direction * s] if waves else [0.0] * 3
    return np.asarray(out, dtype=np.float32)


SERPENT = ("rest", "aim", "lunge", "yank", "stuck", "lurk", "glide", "rattle", "whip", "lash", "coilup", "spit", "span",
           "bridge", "dive", "wind", "squeeze", "knot", "recover", "hop", "hurt", "roar")  # fmt: skip


def sees_serpent(game) -> np.ndarray:
    """A fight against the Temple Serpent as numbers."""
    b, p, s = game.boss, game.player, side(game)
    r, half = p.rect(), b.arena.w / 2
    tip = b.way.at(b.s)
    out = [
        (r.centerx - b.arena.centerx) / half * s, (b.x - r.centerx) / half * s, (b.floor - r.bottom) / 60,
        (b.floor - b.y) / 90, p.velocity[1] / 3, p.dashing / 60, float(p.collisions["down"]), p.invulnerable / 90,
        p.lives / 3, b.hp / b.HITS, b.phase / 3, min(b.t, 240) / 120, b.way.side * s, float(b.blinking),
        (b.target - r.centerx) / 80 * s if b.state in ("aim", "lunge") else 0.0, (tip[0] - r.centerx) / 80 * s,
        (b.floor - tip[1]) / 60, b.sea, float(id(p) in b.held), (b.ring[0] - r.centerx) / RING * s, b.ring[1] / RING,
        (0.5 - b.low) * 2 * s if b.state in ("lurk", "rattle") else 0.0, float(b.attack == "flood"), b.again / 5,
        *(float(b.state == name) for name in SERPENT),
    ]  # fmt: skip
    marks = sorted((m for m in b._marks()), key=lambda m: abs(m - r.centerx))[:2]
    for m in marks:
        out += [1.0, (m - r.centerx) / 80 * s]
    out += [0.0] * 2 * (2 - len(marks))
    for d in sorted(b.drops, key=lambda d: abs(d.x - r.centerx))[:2]:
        out += [1.0, (d.x - r.centerx) / 80 * s, (d.y - r.centery) / 80]
    out += [0.0] * 3 * (2 - min(2, len(b.drops)))
    for x, _ in sorted(b.pools, key=lambda q: abs(q[0] - r.centerx))[:2]:
        out += [1.0, (x - r.centerx) / 80 * s]
    out += [0.0] * 2 * (2 - min(2, len(b.pools)))
    waves = sorted(b.waves, key=lambda w: abs(w.x - r.centerx))
    out += [1.0, (waves[0].x - r.centerx) / 80 * s, waves[0].direction * s] if waves else [0.0] * 3
    return np.asarray(out, dtype=np.float32)


def sees(game) -> np.ndarray:
    """A fight as numbers, for a net at the ninja's controls."""
    return {"rock_warden": sees_stone, "fire_warden": sees_ember, "tide_warden": sees_tide,
            "king_warden": sees_king, "lamp_warden": sees_lamp,
            "serpent_warden": sees_serpent}.get(game.boss.kind, sees_shadow)(game)  # fmt: skip


def sees_shadow(game) -> np.ndarray:
    """A fight against the Red Shadow as numbers."""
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


SCRIPTED = {
    "gatekeeper": HumanNinja,
    "deep_warden": ShadowNinja,
    "rock_warden": StoneNinja,
    "fire_warden": EmberNinja,
    "tide_warden": TideNinja,
    "king_warden": KingNinja,
    "lamp_warden": LampNinja,
    "serpent_warden": SerpentNinja,
}


def make(name: str, seed: int, brain: Optional[Any] = None, kind: str = "gatekeeper"):
    if name == "masher":
        return Masher()
    if name == "someone":
        return SCRIPTED[kind](some_skill(random.Random(seed)), seed)
    if name in SKILLS:
        return SCRIPTED[kind](SKILLS[name], seed)
    return TrainedNinja(brain, sees, side)


__all__ = ["EmberNinja", "HumanNinja", "KingNinja", "LampNinja", "MOVES", "Masher", "SKILLS", "SerpentNinja",
           "ShadowNinja", "StoneNinja",
           "TideNinja", "TrainedNinja", "make", "sees", "side"]  # fmt: skip
