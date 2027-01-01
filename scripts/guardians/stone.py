"""The Stonebound, guardian underground: the rock itself, grown around its gate.

It calls crystals out of the floor. They are a wall like any other: cover to
stand behind, in the way of a jump, and the one thing that stops it once it
rolls. So the fight is about where they grow, and that is up to the ninja: it
aims each of them at their feet.

    grow     curls up, hops and hits the floor; crystals break out of it, one
             after another, each where the ninja stands
    roll     curls up at the far wall and rolls through the hall. A crystal
             stops it: then it lies dazed. In later phases it breaks through the
             first one or two; those show cracks while it winds up
    quake    drums on the floor; every blow sends a wave to both sides. Jump
             them, or stand behind a crystal
    rain     roars, and the roof comes down in a sweep from one wall to the
             other: stand between the marks. A second sweep falls into the gaps
    leap     (from the second phase) bounces after the ninja as a ball. Lured
             onto a crystal it gets stuck: dazed
    burst    (last phase) all crystals glow and burst, one after another, and
             each sends waves. That costs it its strength: open

Six hits, two to a phase; each phase breaks the crystals of the one before.
Rolled up it is armored: who dashes through leaves a log, who lands on it
bounces off. It is while it calls crystals too: else who hits it each time it
calls never meets one, and never fights the rest of it.
"""

from __future__ import annotations

import math
import random as _rand
from dataclasses import dataclass
from typing import List

import pygame

from scripts import dust
from scripts.boss import HARMLESS, UNHURT, WAKE, Shockwave, _turned
from scripts.combat_fx import white_silhouette
from scripts.constants import DASH_MIN_ACTIVE_ABS, STOMP_BOUNCE_VELOCITY, STOMP_MARGIN
from scripts.entities import flip_x
from scripts.guardians.base import Guardian
from scripts.shrine_hall import GHOST, WARM, Hall, Layer
from scripts.world_feedback import BIG_LIFE, GOLD, emit_popup


@dataclass(frozen=True)
class Phase:
    """Frames, and px a frame."""

    moves: tuple
    rest: int
    sites: int  # crystals it calls in a row ...
    every: int  # ... one every so often
    sprout: int  # the floor cracks this long before one breaks out
    curl: int  # winds up before it rolls
    roll: float
    breaks: int  # crystals it rolls through before one stops it
    dazed: int
    beats: tuple  # frames before each blow of a quake
    wave: float
    sweeps: int
    step: int  # from one falling crystal to the next
    leaps: int = 0
    flight: int = 46


PHASES = (
    Phase(("grow", "roll", "quake", "rain"),
          36, 2, 30, 58, 52, 2.4, 0, 170, (54,), 1.5, 1, 10),
    Phase(("grow", "roll", "quake", "rain", "leap"),
          30, 2, 28, 54, 48, 2.65, 1, 160, (46, 24), 1.6, 2, 9, 2, 50),
    Phase(("grow", "roll", "quake", "rain", "leap", "burst"),
          24, 3, 26, 50, 42, 2.9, 2, 150, (40, 24, 78, 24), 1.75, 2, 8, 3, 46),
)  # fmt: skip

RADIUS = 18  # of the ball
FRAME_ARC = 6.3  # px it rolls from one of its pictures to the next
LIFT, LIFT_UP = 24, 12  # its hop before the crystals come, and how high
TILES = 2  # a crystal's height
COLUMNS = range(3, 17)  # tiles of the hall's air a crystal may stand in
APART = 3  # tiles between two of them
STAND = (3, 3, 4)  # so many at once, by phase; the oldest crumbles for a new one
SHOOT = 8  # frames in which one that breaks out hurts
SWEEP_AT, SWEEP_GAP, SWEEP_END = 30, 94, 100  # the first sweep, the next, and how long it holds the last
DROP_GAP = 32  # px between two falling crystals
DROP_WARN = 46  # frames it trembles under the roof, its mark on the floor
DROP_PULL = 0.16
RECOVER = 46
CROUCH, CROUCH_AGAIN = 32, 18
LEAP_UP = 84
SNAG = 24  # px: a landing so near a crystal gets it stuck
BURST_AT, BURST_EVERY = 60, 34
SPENT = 120  # frames it is open after that
SHARDS = ((106, 56, 192), (156, 98, 238), (204, 156, 255), (244, 228, 255))
ROSE = ((176, 48, 124), (236, 92, 156), (255, 164, 196), (255, 232, 240))


class Geode(Hall):
    """A shrine the mountain has grown around: crystals in straw ropes for lanterns, and a
    geode split open for a window. Behind it lies the heart of the mountain."""

    PICTURE = "stone_hall"
    LAMP = "shard"
    LAMPS = (22, 48, 74, 246, 272, 298)
    LAMP_Y = 2
    LIGHT = {WARM: (255, 190, 96), GHOST: (255, 100, 156)}
    WINDOW = (102, 4, 116, 112)
    VIEW = (
        Layer("sky", 0.03),
        Layer("heart", 0.08),
        Layer("far", 0.14),
        Layer("bats", 0.2, 0.16),
        Layer("near", 0.3),
        Layer("vines", 0.45, sway=2.5),
    )
    TURNS = True
    SUN = (160, 62, 58)

    def lights(self, tick: int) -> list[tuple]:
        x, y, r = self.SUN
        color = tuple(round(a + (b - a) * self.red) for a, b in zip((196, 150, 255), (255, 110, 140)))
        return [*super().lights(tick), (self.x + x, self.y + y, r * 2.3, color, 0.9, 0.16)]


class Crystal:
    """A crystal in the tiles of a column: cracks in the floor, then it breaks out and stands."""

    def __init__(self, column: int, arena: pygame.Rect, warn: int):
        self.column = column
        self.x = arena.left + column * 16 + 8
        self.floor = arena.bottom
        self.warn = warn
        self.age = 0
        self.solid = False
        self.cracked = False  # it will not stop what comes
        self.burst = -1  # frames until it bursts, or -1
        self.cells = [(self.x // 16, arena.bottom // 16 - 1 - k) for k in range(TILES)]

    @property
    def up(self) -> bool:
        return self.age >= self.warn

    @property
    def hurts(self) -> bool:
        return self.warn <= self.age < self.warn + SHOOT

    def rect(self) -> pygame.Rect:
        return pygame.Rect(self.x - 8, self.floor - 16 * TILES, 16, 16 * TILES)

    def picture(self) -> int:
        if not self.up:
            return 0
        since = self.age - self.warn
        if since < 6:
            return 1 if since < 2 else 2
        return 4 if self.cracked or self.burst >= 0 else 3


class Icicle:
    """A crystal of the roof: trembles over its mark, falls, breaks."""

    def __init__(self, x: float, top: int, delay: int):
        self.x, self.y = x, float(top)
        self.age = -delay
        self.speed = 0.0

    def rect(self) -> pygame.Rect:
        return pygame.Rect(round(self.x) - 4, round(self.y) + 2, 8, 22)

    def update(self) -> None:
        self.age += 1
        if self.age > DROP_WARN:
            self.speed = min(6.0, self.speed + DROP_PULL)
            self.y += self.speed


class Stonebound(Guardian):
    x: float
    y: float
    slow: int
    grace: int
    waves: List[Shockwave]
    KIND = "rock_warden"
    SIZE = (30, 32)
    HITS = 6
    HITS_PER_PHASE = 2
    PHASES = PHASES
    MOVES = ("grow", "roll", "quake", "rain", "leap", "burst")
    OPENERS = frozenset(("roll", "burst"))
    HARMLESS = HARMLESS | {"spent"}
    BALL = frozenset(("grow", "roll", "leap"))
    UNHURT = UNHURT | BALL
    HALL = Geode
    GATE = "stone_gate"
    BROW = (13, 18)
    TALKS = ("rock_warden_before", "rock_warden_after")
    SUN = ((34, 16, 70), (150, 92, 232), (226, 196, 255))
    LOOKS = ("rock_warden", "rock_warden_rage", "rock_warden_free")
    POSES = ("guard", "idle", "lift", "pound", "call", "curl", "ball", "dazed", "hurt", "roar", "defeat", "bow")
    EFFECTS = ("marker", "log", "ridge", "ridge_rage", "spire", "spire_rage", "icicle")
    SOUNDS = ("boss_roar", "boss_leap", "boss_slam", "boss_charge", "boss_hurt", "boss_defeat", "gate", "taiko", "bell",
              "crumble", "blade", "smoke", "land", "stomp")  # fmt: skip
    face_active, face_after = "rock_warden", "rock_warden_free"
    title_signs = ("rock", "ward")

    def __init__(self, game, spec: dict, brain=None):
        super().__init__(game, spec, brain)
        self.crystals: List[Crystal] = []
        self.icicles: List[Icicle] = []
        self.spun = 0.0  # px it has rolled, for its picture
        self.breaks = 0

    # --- the next attack ---------------------------------------------------------
    def allowed(self, phase):
        """It rolls only where something can stop it, and bursts only what stands."""
        mask = super().allowed(phase)
        standing = len(self.standing)
        for name, need in (("roll", 1), ("burst", 2)):
            if standing < need:
                mask[self.MOVES.index(name)] = False
        if not mask.any():
            mask[self.MOVES.index("grow")] = True
        return mask

    def sights(self, side: int) -> list:
        """How many crystals stand, whether one is between the two, and how far the ninja is from the nearest."""
        x, here = self.game.player.rect().centerx, self.standing
        between = any(min(x, self.x) < c.x < max(x, self.x) for c in here)
        gap = min((c.x - x for c in here), key=abs, default=160)
        return [len(here) / 4, float(between), gap / 160 * side]

    @property
    def standing(self) -> List[Crystal]:
        return [c for c in self.crystals if c.up]

    # --- crystals ----------------------------------------------------------------------
    def _colors(self) -> tuple:
        return ROSE if self.raging else SHARDS

    def _chips(self, x: float, y: float, count: int, force: float = 1.0) -> None:
        chips = []
        for _ in range(count):
            velocity = (_rand.uniform(-2.4, 2.4) * force, _rand.uniform(-3.2, 0.4) * force)
            spot = (x + _rand.uniform(-7, 7), y + _rand.uniform(-12, 12) * force)
            color, size = _rand.choice(self._colors()), _rand.choice((1, 2, 2, 3))
            chips.append(dust.Debris(spot, velocity, color, size, _rand.randint(24, 48)))
        self._scatter(chips)

    def _shatter(self, crystal: Crystal, loud: bool = True) -> None:
        self.game.tilemap.set_barrier(crystal.cells, False)
        self.crystals.remove(crystal)
        if crystal.up:
            self._chips(crystal.x, crystal.floor - 16, 26)
            if loud:
                self._sound("crumble")

    def _sprout(self, player, phase) -> None:
        """Cracks in the floor, as near to the ninja as a crystal may stand."""
        limit = STAND[self.phase - 1]
        while len(self.crystals) >= limit:
            self._shatter(self.crystals[0])
        x = player.rect().centerx
        while True:
            free = [
                k for k in COLUMNS
                if all(abs(k - c.column) >= APART for c in self.crystals)
                and abs(self.arena.left + k * 16 + 8 - self.x) >= 40
            ]  # fmt: skip
            if free:
                break
            self._shatter(self.crystals[0])
        near = min(free, key=lambda k: (abs(self.arena.left + k * 16 + 8 - x), k))
        self.crystals.append(Crystal(near, self.arena, phase.sprout))
        self._sound("land", 0.8)

    def _grow_on(self, players) -> None:
        """The crystals' own time: they break out, and are a wall as soon as nobody stands in them."""
        for c in self.crystals:
            c.age += 1
            if c.age == c.warn:
                self._sound("crumble", 0.8)
                self._shake(6)
                self._chips(c.x, c.floor - 4, 8, 0.7)
            if c.age >= c.warn + SHOOT and not c.solid and not any(p.rect().colliderect(c.rect()) for p in players):
                c.solid = True
                self.game.tilemap.set_barrier(c.cells, True)
        kept = []
        for w in self.waves:
            stop = next((c for c in self.standing if abs(c.x - w.x) < 9), None)
            if stop is None:
                kept.append(w)
            else:
                dust.landing(self.game, (w.x, self.floor), 0.7)
        self.waves = kept
        flying = []
        for i in self.icicles:
            i.update()
            under = next((c for c in self.standing if abs(c.x - i.x) < 11), None)
            ground = self.floor - 16 * TILES if under is not None else self.floor
            if i.y + 24 < ground:
                flying.append(i)
            else:
                self._chips(i.x, ground - 4, 7, 0.6)
                self._sound("crumble", 0.5)
        self.icicles = flying

    def update(self, players) -> None:
        if not self.game.dead and self.state not in ("wait", "gone"):
            self._grow_on(players)
        super().update(players)

    # --- grow -----------------------------------------------------------------------------
    def _start_grow(self, player, phase) -> None:
        self.dodged = False
        self._enter("grow")

    def _grow(self, player, phase) -> None:
        self.spun += 1.5
        if self.t < LIFT:
            self._face(player)
            self.y = self.floor - LIFT_UP * max(0.0, math.sin(math.pi * (self.t - 8) / (LIFT - 8)))
            return
        self.y = float(self.floor)
        k, rest = divmod(self.t - LIFT, phase.every)
        if self.t == LIFT:
            self._pound(0.7)
        if rest == 0 and k < phase.sites:
            self._sprout(player, phase)
        if self.t >= LIFT + phase.every * (phase.sites - 1) + phase.sprout + 12:
            self._enter("recover")  # uncurls, slowly: open

    def _pound(self, volume: float = 1.0) -> None:
        side = -1 if self.flip else 1
        self._sound("boss_slam", volume)
        self._shake(10)
        self.hall.shake()
        for dx in (15, 25):
            dust.landing(self.game, (self.x + side * dx, self.floor), 0.9)

    # --- roll -----------------------------------------------------------------------------------
    def _start_roll(self, player, phase) -> None:
        left = player.rect().centerx > self.arena.centerx
        if abs(self.x - self._bounds(self.arena.left if left else self.arena.right)) > 30:
            self._hop_away(player, "curl")
        else:
            self._enter("curl")

    def _curl(self, player, phase) -> None:
        side = 1 if self.x < self.arena.centerx else -1
        self.flip = side < 0
        if self.t == 0:
            ahead = sorted(self.standing, key=lambda c: abs(c.x - self.x))
            self.breaks = min(phase.breaks, max(0, len(ahead) - 1))
            for c in ahead[: self.breaks]:
                c.cracked = True
        if self.t % 10 == 4:
            self._sound("land", 0.8)
            dust.dash_kick(self.game, (self.x, self.floor), -side)
        self.spun += 5.0 * self.t / phase.curl
        if self.t >= phase.curl:
            self.dodged = False
            self._sound("boss_charge")
            self._enter("roll")

    def _roll(self, player, phase) -> None:
        side = -1 if self.flip else 1
        to = self.x + side * phase.roll * min(1.0, 0.5 + self.t / 20)
        self.spun += abs(to - self.x)
        self.x = self._bounds(to)
        if self.t % 5 == 0:
            dust.dash_kick(self.game, (self.x - side * 12, self.floor), -side)
        hit = next((c for c in self.standing if abs(c.x - self.x) < RADIUS + 7), None)
        if hit is not None:
            self._shatter(hit)
            self._sound("boss_slam", 0.8 if self.breaks else 1.0)
            self._shake(12 if self.breaks else 22)
            if self.breaks:
                self.breaks -= 1
                self.game.hitstop = max(3, self.game.hitstop)
            else:
                self._stuck_fast()
        elif self.x != to:  # nothing stood in its way
            self._sound("boss_slam")
            self._shake(20)
            self.hall.shake()
            self._enter("recover")

    def _open(self, state: str) -> None:
        spot = min(max(self.x, self.arena.left + 26), self.arena.right - 26)
        emit_popup(self.game, "NOW!", (spot, self.floor - 52), GOLD, life=BIG_LIFE)
        self._enter(state)

    def _stuck_fast(self) -> None:
        self.game.hitstop = max(5, self.game.hitstop)
        self._sound("boss_hurt", 0.7)
        self._open("dazed")

    # --- quake ------------------------------------------------------------------------------------
    def _start_quake(self, player, phase) -> None:
        self.again = 0  # blows so far
        self._enter("quake")

    def _quake(self, player, phase) -> None:
        if self.t == 0 or self.t == 8:
            self._face(player)
        if self.t >= phase.beats[self.again]:
            self._pound()
            for side in (-1, 1):
                self.waves.append(Shockwave(self.x + side * 20, self.floor, side, phase.wave))
            self.again += 1
            self._enter("quake" if self.again < len(phase.beats) else "recover")

    def _recover(self, player, phase) -> None:
        if self.t >= RECOVER:
            self._enter("rest")

    # --- rain -----------------------------------------------------------------------------------------
    def _start_rain(self, player, phase) -> None:
        self._sound("boss_roar", 0.7)
        self._shake(20)
        self._enter("call")

    def _call(self, player, phase) -> None:
        self._face(player)
        sweep, rest = divmod(self.t - SWEEP_AT, SWEEP_GAP)
        if rest == 0 and 0 <= sweep < phase.sweeps:
            self._sweep(player, phase, sweep)
        if self.t >= SWEEP_AT + SWEEP_GAP * (phase.sweeps - 1) + SWEEP_END:
            self._enter("rest")

    def _sweep(self, player, phase, sweep: int) -> None:
        """A row of them, the first far from the ninja. The next row follows it and falls into its gaps."""
        if sweep == 0:
            self._from_left = player.rect().centerx > self.arena.centerx
        first = self.arena.left + (8 if sweep % 2 else 24)
        spots = list(range(first, self.arena.right - 4, DROP_GAP))
        if not self._from_left:
            spots.reverse()
        self._shake(8)
        for k, x in enumerate(spots):
            self.icicles.append(Icicle(float(x), self.arena.top, k * phase.step))

    _from_left = True

    # --- leap ---------------------------------------------------------------------------------------------
    def _start_leap(self, player, phase) -> None:
        self.again = phase.leaps - 1
        self._enter("crouch")

    def _crouch(self, player, phase) -> None:
        self._face(player)
        self.spun += 2
        if self.t >= (CROUCH if self.again == phase.leaps - 1 else CROUCH_AGAIN):
            self._sound("boss_leap")
            self.dodged = False
            dust.landing(self.game, (self.x, self.floor), 0.6)
            self.jump = (self.x, self._bounds(player.rect().centerx), phase.flight, LEAP_UP)
            self._enter("leap")

    def _leap(self, player, phase) -> None:
        self.spun += 3
        if not self._fly():
            return
        self._sound("boss_slam")
        self._shake(16)
        self.hall.shake()
        for dx in (-9, 9):
            dust.landing(self.game, (self.x + dx, self.floor), 1.0)
        under = [c for c in self.standing if abs(c.x - self.x) < SNAG]
        if under:
            for c in under:
                self._shatter(c)
            self._stuck_fast()
            return
        if self.raging and not self.again:
            for side in (-1, 1):
                self.waves.append(Shockwave(self.x + side * 18, self.floor, side, phase.wave))
        if self.again:
            self.again -= 1
            self._enter("crouch")
        else:
            self._enter("recover")

    # --- burst ------------------------------------------------------------------------------------------------
    def _start_burst(self, player, phase) -> None:
        self._sound("boss_roar", 0.8)
        x = player.rect().centerx
        for k, c in enumerate(sorted(self.standing, key=lambda c: -abs(c.x - x))):
            c.burst = BURST_AT + k * BURST_EVERY
        self._enter("burst")

    def _burst(self, player, phase) -> None:
        for c in self.standing:
            if c.burst > 0:
                c.burst -= 1
            elif c.burst == 0:
                self._shatter(c)
                self._shake(12)
                for side in (-1, 1):
                    self.waves.append(Shockwave(c.x + side * 8, self.floor, side, phase.wave))
        if not any(c.burst >= 0 for c in self.crystals) and not self.waves:
            self._open("spent")

    def _spent(self, player, phase) -> None:
        if self.t >= SPENT:
            self._enter("rest")

    # --- hits ----------------------------------------------------------------------------------------------------
    def strike(self) -> bool:
        if not super().strike():
            return False
        # A blow that lands stills the floor and the roof
        self.waves.clear()
        self.icicles = [i for i in self.icicles if i.age > DROP_WARN]
        for c in self.crystals[:]:
            c.cracked, c.burst = False, -1
            if not c.up or self.beaten:
                self._shatter(c)
        return True

    def _hurt(self, player, phase) -> None:
        super()._hurt(player, phase)
        if self.state == "roar":
            for c in self.crystals[:]:
                self._shatter(c, loud=False)
            self.hall.turning = self.raging

    def _touch(self, player) -> None:
        r, me = player.rect(), self.rect()
        dashing = abs(player.dashing) >= DASH_MIN_ACTIVE_ABS
        if r.colliderect(me):
            feet = self._feet.get(id(player), r.bottom)
            above = feet <= self._head + STOMP_MARGIN and player.velocity[1] > 0
            ball = self.state in self.BALL
            if ball and dashing:
                self._substitute(player)
            elif ball and above and self.state != "leap":  # nothing gets through to it, but it carries
                self._bounce(player)
            elif ball:
                if self.state != "grow":  # (it lies still: only its crystals hurt)
                    player.take_hit("rock_warden", me.centerx)
            elif dashing or player.star_timer > 0:
                self.strike()
            elif above:
                self.strike()
                self._bounce(player)
            elif not self.grace:
                player.take_hit("rock_warden", me.centerx)
        if dashing:
            return
        for wave in self.waves:
            if r.colliderect(wave.rect()):
                player.take_hit("shockwave", wave.x)
        for c in self.crystals:
            if c.hurts and r.colliderect(c.rect()):
                player.take_hit("crystal", c.x)
        for i in self.icicles:
            if i.age > DROP_WARN and r.colliderect(i.rect()):
                player.take_hit("crystal", i.x)

    def _bounce(self, player) -> None:
        self._sound("stomp")
        player.velocity[1] = STOMP_BOUNCE_VELOCITY
        player.kick_side = 0
        player.air_time = 5

    def _enter(self, state: str) -> None:
        super()._enter(state)
        self.grace = 0 if state in ("roll", "leap") else self.grace

    def _defeat(self, player, phase) -> None:
        if self.t == 1:
            self.hall.turning = False
        super()._defeat(player, phase)

    # --- drawing (looks only) ----------------------------------------------------------------------------------------
    def _pose(self) -> tuple[str, int]:
        t, s = self.t, self.state
        rolling = int(self.spun / FRAME_ARC)
        if s in ("wait", "intro"):
            if s == "wait" or (t < WAKE and not getattr(self.game, "boss_met", False)):
                return "guard", self.tick // 24
            return "roar", t // 6
        if s == "gone":
            return "bow", self.tick // 40
        if s == "grow":
            return ("curl", t // 4) if t < 8 else ("ball", rolling)
        if s == "quake":
            down = self.again and t < 9
            return ("pound", 0) if down else ("lift", t // 4)
        if s in ("curl", "crouch"):
            folds = 8 if s == "crouch" else 16
            return ("curl", min(1, t * 2 // folds)) if t < folds else ("ball", rolling)
        if s in ("roll", "leap", "hop"):
            return "ball", rolling if s != "hop" else t // 3
        if s == "recover":
            return "pound", 0 if t < 6 else 1
        speed = {"rest": 9, "call": 6, "burst": 5, "dazed": 9, "spent": 14, "roar": 5, "defeat": 14}
        name = str({"rest": "idle", "burst": "call", "spent": "defeat"}.get(s, s))
        return name, t // speed.get(s, 8)

    def _look(self) -> str:
        if self.state == "gone":
            return "rock_warden_free"
        return "rock_warden_rage" if self.raging and self.fighting else "rock_warden"

    def _sprite(self) -> tuple[pygame.Surface, tuple]:
        pose, frame = self._pose()
        images = self.game.assets[f"boss/{self._look()}/{pose}"]
        img = images[max(0, frame) % len(images)]
        if self.flip:
            img = flip_x(img)
        x = round(self.x) - img.get_width() // 2
        if self.state == "burst" or (self.state == "curl" and self.t > 16):
            x += self.tick // 2 % 2
        return img, (x, round(self.y) - img.get_height())

    def lights(self) -> list:
        if self.finishing:
            return [(*self.arena.center, 900, (255, 255, 255), 1.0, 0.0)]
        out = self.hall.lights(self.tick)
        color = ROSE[1] if self.raging else SHARDS[2]
        for c in self.crystals:
            k = 1.0 if c.burst >= 0 or c.hurts else 0.5 if c.up else 0.3 + 0.5 * c.age / c.warn
            out.append((c.x, self.floor - 14, 34 + 26 * k, color, 0.7 * k, 0.3 * k))
        for i in self.icicles:
            if i.age >= 0:
                out.append((i.x, i.y + 14, 26, color, 0.6, 0.2))
        out += [(w.x, self.floor - 8, 40, color, 0.6, 0.25) for w in self.waves]
        if self.state != "wait":
            out.append((self.x, self.y - 22, 66, (255, 236, 214), 0.55, 0.0))  # it never melts into the dark
        return out

    def _render_crystals(self, surf, offset) -> None:
        assets = self.game.assets
        marks = assets["boss/marker"]
        spires = assets["boss/spire_rage" if self.raging else "boss/spire"]
        for c in self.crystals:
            x = c.x - offset[0]
            if not c.up:
                late = c.warn - c.age < 14
                mark = marks[c.age // (3 if late else 7) % 2]
                surf.blit(mark, (x - mark.get_width() // 2, self.floor - mark.get_height() + 4 - offset[1]))
            img = spires[c.picture()]
            shiver = c.cracked or (0 <= c.burst < 60) or not c.up
            x += self.tick // 2 % 2 if shiver else 0
            if 0 <= c.burst < 30 and c.burst // 3 % 2:
                img = white_silhouette(img)
            surf.blit(img, (x - img.get_width() // 2, self.floor - img.get_height() - offset[1]))

    def _render_icicles(self, surf, offset) -> None:
        img = self.game.assets["boss/icicle"][int(self.raging)]
        color = ROSE[2] if self.raging else SHARDS[2]
        for i in self.icicles:
            if i.age < 0:
                continue
            k = min(1.0, i.age / DROP_WARN)
            half = round(4 + 5 * k)
            blink = i.age > DROP_WARN - 14 and i.age // 3 % 2
            tint = (255, 255, 255) if blink else color
            x = round(i.x) - offset[0]
            y = self.floor - offset[1]
            surf.fill(tint, (x - half, y - 2, 2 * half, 3))
            for side in (-1, 1):  # two hooks that close in on the spot
                surf.fill(tint, (x + side * half - (side > 0), y - 5, 1, 3))
            shown = min(img.get_height(), 6 + i.age)  # it comes out of the roof
            shake = self.tick // 2 % 2 if 0 < i.age <= DROP_WARN else 0
            cut = img.get_height() - shown
            surf.blit(img, (x - img.get_width() // 2 + shake, round(i.y) - offset[1]), (0, cut, img.get_width(), shown))

    def render(self, surf, offset=(0, 0)) -> None:
        for coin, _, vy, bounces in self.coins:
            if vy < 0 and bounces == 3:
                coin.render(surf, offset)
        assets = self.game.assets
        if self.state == "leap":
            mark = assets["boss/marker"][self.t // 4 % 2]
            spot = (round(self.jump[1]) - mark.get_width() // 2, self.floor - mark.get_height() + 4)
            surf.blit(mark, (spot[0] - offset[0], spot[1] - offset[1]))
        self._render_crystals(surf, offset)
        self._render_icicles(surf, offset)
        img, (x, y) = self._sprite()
        if self.flash:
            img = white_silhouette(img)
        if not (self.blinking and self.t // 4 % 2):
            surf.blit(img, (x - offset[0], y - offset[1]))
        if self.log is not None and (self.log[4] < 54 or self.log[4] % 2):
            turned = _turned(assets["boss/log"][0], self.log[4] // 7 % 4 if self.log[4] < 40 else 1)
            at = (round(self.log[0]) - turned.get_width() // 2, round(self.log[1]) - turned.get_height())
            surf.blit(turned, (at[0] - offset[0], at[1] - offset[1]))
        crests = assets["boss/ridge_rage" if self.raging else "boss/ridge"]
        for wave in self.waves:
            crest = crests[wave.age // 4 % len(crests)]
            if wave.direction < 0:
                crest = flip_x(crest)
            at = (round(wave.x) - crest.get_width() // 2 - offset[0], self.floor - crest.get_height() - offset[1])
            surf.blit(crest, at)


__all__ = ["Crystal", "Geode", "Icicle", "PHASES", "Stonebound"]
