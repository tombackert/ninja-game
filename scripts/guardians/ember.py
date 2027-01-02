"""The Ember Keeper, guardian of the caldera: a smith, and the floor is his anvil.

The hall's floor is five plates of iron. What his hammer heats glows first, then
burns. Two small plates hang on chains, a jump high: cool while the floor burns,
but who stays on one is warmed like any iron. So the fight is about where to
stand next.

    forge    hammers the floor; every second plate glows, then burns. Each blow
             after the first heats the others: change over in between
    smash    leaps and brings the hammer down on the ninja. It sticks in the
             floor: that is the opening. A wave runs to both sides
    whirl    spins through the hall, the hammer held out. Up on a plate, or dash
             through him. Then he is dizzy
    coals    knocks a fan of coals out of the fire, each to its mark
    toss     (from the second phase) throws the hammer: out along the floor, back
             at the height of the plates. Until he has it again his hands are empty
    blaze    (last phase) all of the floor glows and burns: only the chains are
             safe. That costs him his breath: open

Six hits, two to a phase. While he spins or blows up the fire he is armored: who
dashes through him then leaves a log.
"""

from __future__ import annotations

import math
import random as _rand
from dataclasses import dataclass
from typing import List, Optional

import pygame

from scripts import dust
from scripts.boss import HARMLESS, UNHURT, WAKE, Shockwave, _turned
from scripts.combat_fx import white_silhouette
from scripts.constants import DASH_MIN_ACTIVE_ABS, STOMP_BOUNCE_VELOCITY, STOMP_MARGIN
from scripts.entities import flip_x
from scripts.guardians.base import Guardian
from scripts.hazards import MovingPlatform
from scripts.shrine_hall import GHOST, WARM, Hall, Layer
from scripts.world_feedback import BIG_LIFE, GOLD, emit_popup


@dataclass(frozen=True)
class Phase:
    """Frames, and px a frame."""

    moves: tuple
    rest: int
    beats: tuple  # frames before each blow on the floor
    warn: int  # a plate glows this long before it burns
    crouch: int
    flight: int
    smashes: int
    stuck: int
    wave: float
    wind: int  # he winds up before he spins
    spin: float
    passes: int  # times he crosses the hall
    dizzy: int
    coals: int
    volleys: int
    toss: float = 0.0


PHASES = (
    Phase(("forge", "smash", "whirl", "coals"),
          38, (44,), 62, 42, 50, 1, 185, 1.5, 56, 1.85, 1, 104, 3, 1),
    Phase(("forge", "smash", "whirl", "coals", "toss"),
          32, (42, 82), 56, 38, 48, 1, 175, 1.55, 52, 2.05, 1, 96, 3, 1, 2.3),
    Phase(("forge", "smash", "whirl", "coals", "toss", "blaze"),
          26, (38, 78), 52, 34, 46, 2, 165, 1.65, 48, 2.2, 1, 92, 3, 2, 2.6),
)  # fmt: skip

PLATES, PLATE_W = 5, 64
BURN = 46  # frames a plate burns
FIRE_H = 24  # px its flames reach up
CHAINS = (72, 248)  # px from the hall's left to the middle of the plates on chains
HANG, HANG_W = 40, 48  # px over the floor, and how wide
WARMS, SEARS = 170, 240  # frames on one until it glows, and until it burns
COOL = 3  # it cools so much faster
REACH = 32  # px from him to the hammer's head
LEAP_UP, LEAP_AGAIN = 78, 18
SWING, SWING_H = 30, 34  # the hammer's circle that hurts: half as wide, and over the floor
RECOVER = 66  # the hammer is heavy: he leans on it after pounding and throwing
LAND = 22
COAL_GAP = 36  # px between two marks
COAL_FLY, COAL_UP, COAL_STEP = 62, 96, 7
COAL_BURN = 28
VOLLEY, AGAIN = 74, 96  # frames of a throw; with another to come, until the first flames are out
AIM = 42
LOW, HIGH = 11, 52  # the flying hammer's middle over the floor, out and back
CATCH = 24
STOKE, BLAZE = 92, 84  # all of the floor glows, then burns
SPENT = 130
EMBERS = ((192, 60, 20), (244, 124, 32), (255, 190, 76), (255, 242, 178))
BLUES = ((44, 92, 216), (80, 164, 255), (164, 224, 255), (244, 252, 255))


class Forge(Hall):
    """A smithy in the crater: cages of coals for lanterns, the guard of a sword for a
    window. Behind it lies the lake of fire."""

    PICTURE = "fire_hall"
    LAMP = "coals"
    LAMPS = (24, 72, 104, 216, 248, 298)
    LAMP_Y = 2
    LIGHT = {WARM: (255, 160, 70), GHOST: (90, 170, 255)}
    WINDOW = (102, 4, 116, 112)
    VIEW = (
        Layer("sky", 0.03),
        Layer("rim", 0.1),
        Layer("crows", 0.16, 0.14),
        Layer("lake", 0.2),
        Layer("near", 0.32),
        Layer("chains", 0.46, sway=2.0),
    )
    TURNS = True
    SUN = (160, 56, 54)
    FIRE = (280, 92, 70)  # the furnace

    def lights(self, tick: int) -> list[tuple]:
        out = super().lights(tick)
        color = tuple(round(a + (b - a) * self.red) for a, b in zip((255, 180, 96), (110, 180, 255)))
        for x, y, r in (self.SUN, self.FIRE):
            out.append((self.x + x, self.y + y, r * 2.2, color, 0.9, 0.16))
        return out


class Plate(MovingPlatform):
    """A plate of iron on two chains. It hangs still; what stands on it warms it."""

    def __init__(self, x: int, y: int):
        super().__init__({"pos": (0, 0), "dx": 0, "dy": 0, "width": HANG_W // 16})
        self.x0 = self.ix = self.rect.x = self.min_x = x - HANG_W // 2
        self.y0 = self.iy = self.rect.y = self.min_y = y
        self.max_x, self.max_y = self.rect.right, self.rect.bottom

    def under(self, r: pygame.Rect) -> bool:
        return self.rect.left < r.right and r.left < self.rect.right and abs(r.bottom - self.rect.top) <= 2


class Heat:
    """A plate of the floor that glows, then burns."""

    def __init__(self, index: int, arena: pygame.Rect, warn: int, burn: int = BURN):
        self.index, self.warn, self.burn = index, warn, burn
        self.left = arena.left + index * PLATE_W
        self.floor = arena.bottom
        self.age = 0

    @property
    def burning(self) -> bool:
        return self.warn <= self.age < self.warn + self.burn - 6  # (it dies down harmless)

    def rect(self) -> pygame.Rect:
        return pygame.Rect(self.left + 3, self.floor - FIRE_H, PLATE_W - 6, FIRE_H)

    def update(self) -> bool:
        self.age += 1
        return self.age >= self.warn + self.burn


class Coal:
    """Flies in an arc to its mark and burns there a while."""

    def __init__(self, x: float, y: float, to: float, floor: int, delay: int):
        self.x0, self.y0, self.to, self.floor = x, y, to, floor
        self.x, self.y = x, y
        self.age = -delay
        self.landed = -1  # frames since it did

    @property
    def flying(self) -> bool:
        return self.age >= 0 and self.landed < 0

    def rect(self) -> pygame.Rect:
        if self.landed >= 0:
            return pygame.Rect(round(self.x) - 5, round(self.y) - 12, 10, 12)
        return pygame.Rect(round(self.x) - 5, round(self.y) - 5, 10, 10)

    def update(self, plates: List[Plate]) -> bool:
        """One tick; True in which it lands."""
        self.age += 1
        if self.landed >= 0:
            self.landed += 1
            return False
        if self.age <= 0:
            return False
        k, before = min(1.0, self.age / COAL_FLY), self.y
        self.x = self.to + (self.x0 - self.to) * max(0.0, 1 - k / 0.85) ** 1.6  # the last bit straight down
        self.y = self.y0 + (self.floor - self.y0) * k - COAL_UP * 4 * k * (1 - k)
        for p in plates:  # a plate on chains catches it
            if before < p.rect.top <= self.y and p.rect.left - 3 < self.x < p.rect.right + 3:
                self.y, self.landed = float(p.rect.top), 0
                return True
        if k >= 1:
            self.y, self.landed = float(self.floor), 0
        return self.landed == 0


class Maul:
    """The hammer on its way: out low, back high."""

    def __init__(self, x: float, floor: int, side: int, speed: float):
        self.x, self.floor, self.side, self.speed = x, floor, side, speed
        self.y = float(floor - 24)
        self.back = False
        self.age = 0

    def rect(self) -> pygame.Rect:
        return pygame.Rect(round(self.x) - 11, round(self.y) - 10, 22, 20)

    def update(self, arena: pygame.Rect, home: float) -> bool:
        """One tick; True once he has it again."""
        self.age += 1
        high = HIGH if self.back else LOW
        self.y += min(3.0, max(-3.0, self.floor - high - self.y))
        if not self.back:
            self.x += self.side * self.speed
            if not arena.left + 14 < self.x < arena.right - 14:
                self.back, self.side = True, -self.side
            return False
        if abs(self.floor - HIGH - self.y) > 1:  # it climbs the wall first
            return False
        self.x += self.side * self.speed
        return (self.x - home) * self.side >= -16


class EmberKeeper(Guardian):
    x: float
    y: float
    slow: int
    grace: int
    waves: List[Shockwave]
    KIND = "fire_warden"
    SIZE = (28, 40)
    HITS = 6
    HITS_PER_PHASE = 2
    PHASES = PHASES
    MOVES = ("forge", "smash", "whirl", "coals", "toss", "blaze")
    OPENERS = frozenset(("smash", "toss", "blaze"))
    HARMLESS = HARMLESS | {"stuck", "dizzy", "empty", "spent"}
    ARMORED = frozenset(("whirl", "blaze"))
    UNHURT = UNHURT | ARMORED
    COOL_UP = frozenset(("wind", "whirl", "blaze"))  # what the chains are the way out of: they do not warm
    HALL = Forge
    GATE = "fire_gate"
    BROW = (10, 44)
    TALKS = ("fire_warden_before", "fire_warden_after")
    SUN = ((70, 14, 24), (240, 110, 40), (255, 214, 120))
    LOOKS = ("fire_warden", "fire_warden_rage", "fire_warden_free")
    POSES = ("guard", "idle", "lift", "strike", "leap", "stuck", "whirl", "toss", "empty", "scoop", "hurt", "roar",
             "spent", "defeat", "bow")  # fmt: skip
    EFFECTS = ("marker", "log", "wave", "wave_rage", "daze", "plate", "chain", "maul", "maul_rage", "coal", "coal_rage",
               "blaze", "blaze_rage", "slab", "slab_rage")  # fmt: skip
    SOUNDS = ("boss_roar", "boss_leap", "boss_slam", "boss_charge", "boss_hurt", "boss_defeat", "gate", "taiko", "bell",
              "ghost_fire", "blade", "smoke", "land", "stomp", "throw")  # fmt: skip
    face_active, face_after = "fire_warden", "fire_warden_free"
    title_signs = ("fire", "ward")

    def __init__(self, game, spec: dict, brain=None):
        super().__init__(game, spec, brain)
        self.plates = [Plate(self.arena.left + x, self.floor - HANG) for x in CHAINS]
        self.warmth = [0] * len(self.plates)
        game.hazards.hang(self.plates)
        self.heats: List[Heat] = []
        self.coals: List[Coal] = []
        self.maul: Optional[Maul] = None
        self.struck = 0.0  # where the hammer hit last

    def sights(self, side: int) -> list:
        """Whether the ninja stands on a chain, how warm that plate is, and how much of the floor is hot."""
        r = self.game.player.rect()
        on = next((k for k, p in enumerate(self.plates) if p.under(r)), None)
        return [float(on is not None), 0.0 if on is None else self.warmth[on] / SEARS, len(self.heats) / PLATES]

    # --- what burns --------------------------------------------------------------
    def _colors(self) -> tuple:
        return BLUES if self.raging else EMBERS

    def _embers(self, x: float, y: float, count: int, force: float = 1.0) -> None:
        chips = []
        for _ in range(count):
            velocity = (_rand.uniform(-1.9, 1.9) * force, _rand.uniform(-3.4, -0.4) * force)
            color, size = _rand.choice(self._colors()), _rand.choice((1, 1, 2, 2))
            chips.append(dust.Debris((x + _rand.uniform(-8, 8), y), velocity, color, size, _rand.randint(22, 46)))
        self._scatter(chips)

    def _heat(self, index: int, warn: int, burn: int = BURN) -> None:
        if 0 <= index < PLATES and not any(h.index == index for h in self.heats):
            self.heats.append(Heat(index, self.arena, warn, burn))

    def _burn_on(self, player) -> None:
        """The fire's own time."""
        lit = False
        for h in self.heats:
            lit = lit or h.age + 1 == h.warn
        self.heats = [h for h in self.heats if not h.update()]
        if lit:
            self._sound("ghost_fire")
            self._shake(8)
        for c in self.coals:
            if c.update(self.plates):
                self._sound("ghost_fire", 0.5)
                self._embers(c.x, c.y - 3, 6, 0.7)
        self.coals = [c for c in self.coals if c.landed < COAL_BURN]
        r = player.rect()
        for k, p in enumerate(self.plates):
            on = p.under(r) and self.fighting and self.state not in ("intro", "hurt", "roar")
            if on and self.state not in self.COOL_UP:
                self.warmth[k] = min(SEARS, self.warmth[k] + 1)
                if self.warmth[k] == WARMS:
                    self._sound("land", 0.8)
                if self.warmth[k] >= SEARS and abs(player.dashing) < DASH_MIN_ACTIVE_ABS:
                    player.take_hit("flame", p.rect.centerx)
                    self.warmth[k] = 0
            elif not on:
                self.warmth[k] = max(0, self.warmth[k] - COOL)

    def update(self, players) -> None:
        if not self.game.dead and self.state not in ("wait", "gone"):
            self._burn_on(self.game.player)
        super().update(players)

    def _blow(self, x: float, volume: float = 1.0) -> None:
        """The hammer meets the floor at `x`."""
        self.struck = x
        self._sound("boss_slam", volume)
        self._shake(14)
        self.hall.shake()
        self._embers(x, self.floor - 2, 14)
        for dx in (-8, 8):
            dust.landing(self.game, (x + dx, self.floor), 0.9)

    @property
    def side(self) -> int:
        return -1 if self.flip else 1

    # --- forge -------------------------------------------------------------------------
    def _start_forge(self, player, phase) -> None:
        self.again = 0  # blows so far
        self._enter("forge")

    def _forge(self, player, phase) -> None:
        if self.t in (0, 9):
            self._face(player)
        if self.t < phase.beats[self.again]:
            return
        self._blow(self.x + self.side * REACH)
        if self.again == 0:
            here = (player.rect().centerx - self.arena.left) // PLATE_W
            self._odd = min(PLATES - 1, max(0, here)) % 2
        else:
            self._odd = 1 - self._odd
        for k in range(self._odd, PLATES, 2):
            self._heat(k, phase.warn)
        self.again += 1
        self._enter("forge" if self.again < len(phase.beats) else "recover")

    _odd = 0  # the plates of the last blow: 0 the outer ones and the middle, 1 those between

    def _recover(self, player, phase) -> None:
        if self.t >= RECOVER:
            self._enter("rest")

    # --- smash ---------------------------------------------------------------------------
    def _start_smash(self, player, phase) -> None:
        self.again = phase.smashes - 1
        self._enter("crouch")

    def _crouch(self, player, phase) -> None:
        self._face(player)
        if self.t < (phase.crouch if self.again == phase.smashes - 1 else LEAP_AGAIN):
            return
        self._sound("boss_leap")
        dust.landing(self.game, (self.x, self.floor), 0.6)
        x = player.rect().centerx
        side = self.side if abs(x - self.x) > 12 else (1 if x < self.arena.centerx else -1)
        to = x - side * REACH
        if self._bounds(to) != to:  # no room there: he comes down on the other side
            side = -side
            to = x - side * REACH
        self.flip = side < 0
        self.jump = (self.x, self._bounds(to), phase.flight, LEAP_UP)
        self._enter("leap")

    @property
    def target(self) -> float:
        """Where the hammer comes down."""
        return self.jump[1] + self.side * REACH

    def _leap(self, player, phase) -> None:
        if not self._fly():
            return
        self._blow(self.target)
        for side in (-1, 1):
            self.waves.append(Shockwave(self.struck + side * 12, self.floor, side, phase.wave))
        if self.again:
            self.again -= 1
            self._enter("land")
        else:
            self.game.hitstop = max(5, self.game.hitstop)
            self._open("stuck")

    def _land(self, player, phase) -> None:
        if self.t >= LAND:
            self._enter("crouch")

    def _stuck(self, player, phase) -> None:
        if self.t % 26 == 20:
            self._sound("land", 0.7)
            self._embers(self.struck, self.floor - 2, 3, 0.6)
        if self.t >= phase.stuck:
            self._enter("rest")

    def _open(self, state: str) -> None:
        spot = min(max(self.x, self.arena.left + 26), self.arena.right - 26)
        emit_popup(self.game, "NOW!", (spot, self.floor - 60), GOLD, life=BIG_LIFE)
        self._enter(state)

    # --- whirl ----------------------------------------------------------------------------
    def _start_whirl(self, player, phase) -> None:
        self.again = phase.passes - 1
        left = player.rect().centerx > self.arena.centerx
        if abs(self.x - self._bounds(self.arena.left if left else self.arena.right)) > 40:
            self._hop_away(player, "wind")
        else:
            self._enter("wind")

    def _wind(self, player, phase) -> None:
        self.flip = self.x > self.arena.centerx
        if self.t % 14 == 6:
            dust.dash_kick(self.game, (self.x, self.floor), -self.side)
            self._sound("land", 0.8)
        if self.t >= phase.wind:
            self._spin_off()

    def _spin_off(self) -> None:
        self.dodged = False
        self._sound("boss_charge")
        self._enter("whirl")

    def _whirl(self, player, phase) -> None:
        to = self.x + self.side * phase.spin * min(1.0, 0.4 + self.t / 30)
        self.x = self._bounds(to)
        if self.t % 12 == 0:
            self._sound("throw", 0.7)
            dust.dash_kick(self.game, (self.x - self.side * 12, self.floor), -self.side)
        if self.x == to:
            return
        self._blow(self.x + self.side * 12)
        if self.again:
            self.again -= 1
            self.flip = not self.flip
            self._spin_off()
        else:
            self._enter("dizzy")

    def _dizzy(self, player, phase) -> None:
        if self.t >= phase.dizzy:
            self._enter("rest")

    def swing(self) -> pygame.Rect:
        """The hammer's circle while he spins."""
        return pygame.Rect(round(self.x) - SWING, self.floor - SWING_H, 2 * SWING, SWING_H - 4)

    # --- coals --------------------------------------------------------------------------------
    def _start_coals(self, player, phase) -> None:
        self.again = 0
        self._enter("scoop")

    def _scoop(self, player, phase) -> None:
        if self.t < 26:
            self._face(player)
        if self.t == 28:
            self._sound("boss_slam", 0.7)
            self._embers(self.x + self.side * 20, self.floor - 8, 12, 0.8)
            x = player.rect().centerx
            for k in range(phase.coals):  # the ninja's own place first, then to both sides
                to = x + (k + 1) // 2 * COAL_GAP * (1 if k % 2 else -1)
                if self.arena.left + 6 < to < self.arena.right - 6:
                    self.coals.append(Coal(self.x + self.side * 30, self.floor - 40, to, self.floor, k * COAL_STEP))
        more = self.again + 1 < phase.volleys
        if self.t >= (AGAIN if more else VOLLEY):
            self.again += 1
            self._enter("scoop" if more else "recover")

    # --- toss -----------------------------------------------------------------------------------
    def _start_toss(self, player, phase) -> None:
        self._enter("aim")

    def _aim(self, player, phase) -> None:
        if self.t < AIM - 12:
            self._face(player)
        if self.t >= AIM:
            self._sound("throw")
            self._sound("boss_charge", 0.6)
            self.maul = Maul(self.x + self.side * 24, self.floor, self.side, phase.toss)
            self._open("empty")

    def _empty(self, player, phase) -> None:
        if self.maul is None:
            self._enter("rest")
            return
        if self.maul.age % 14 == 0:
            self._sound("throw", 0.5)
        was = self.maul.back
        caught = self.maul.update(self.arena, self.x)
        if self.maul.back and not was:
            self._sound("boss_slam", 0.7)
            self._shake(12)
            self._embers(self.maul.x, self.maul.y, 12)
        if caught:
            self.flip = self.maul.side > 0
            self.maul = None
            self._sound("land")
            self._enter("catch")

    def _catch(self, player, phase) -> None:
        if self.t >= CATCH:
            self._enter("rest")

    # --- blaze --------------------------------------------------------------------------------------
    def _start_blaze(self, player, phase) -> None:
        self._sound("boss_roar", 0.8)
        self._shake(24)
        self.heats.clear()
        self.warmth = [0] * len(self.plates)
        for k in range(PLATES):
            self._heat(k, STOKE, BLAZE)
        self._enter("blaze")

    def _blaze(self, player, phase) -> None:
        if self.t % 18 == 0:
            self._sound("taiko", 0.7)
        if self.t % 4 == 0:
            self._embers(self.arena.left + _rand.uniform(8, self.arena.w - 8), self.floor - 2, 1)
        if self.t >= STOKE + BLAZE:
            self._open("spent")

    def _spent(self, player, phase) -> None:
        if self.t >= SPENT:
            self._enter("rest")

    # --- hits ----------------------------------------------------------------------------------------------
    def strike(self) -> bool:
        if not super().strike():
            return False
        # A blow that lands puts the fire out
        self.waves.clear()
        self.heats.clear()
        self.coals.clear()
        self.maul = None
        self.warmth = [0] * len(self.plates)
        return True

    def _hurt(self, player, phase) -> None:
        super()._hurt(player, phase)
        if self.state == "roar":
            self.hall.turning = self.raging

    def _touch(self, player) -> None:
        r, me = player.rect(), self.rect()
        dashing = abs(player.dashing) >= DASH_MIN_ACTIVE_ABS
        whirling = self.state == "whirl"
        if r.colliderect(me):
            feet = self._feet.get(id(player), r.bottom)
            above = feet <= self._head + STOMP_MARGIN and player.velocity[1] > 0
            if self.state in self.ARMORED:
                if whirling and dashing:
                    self._substitute(player)
                elif above:  # nothing gets through to him, but he carries
                    self._bounce(player)
            elif dashing or player.star_timer > 0:
                self.strike()
            elif above:
                self.strike()
                self._bounce(player)
            elif not self.grace:
                player.take_hit("fire_warden", me.centerx)
        if dashing:
            return
        if whirling and r.colliderect(self.swing()):
            player.take_hit("hammer", self.x)
        under = abs(r.centerx - self.struck) < 15 and r.bottom > self.floor - HANG - 8  # on a chain, too
        if under and self.state in ("stuck", "land") and self.t < 4:
            player.take_hit("hammer", self.x)
        if self.maul is not None and r.colliderect(self.maul.rect()):
            player.take_hit("hammer", self.maul.x)
        for wave in self.waves:
            if r.colliderect(wave.rect()):
                player.take_hit("shockwave", wave.x)
        for h in self.heats:
            if h.burning and r.colliderect(h.rect()):
                player.take_hit("flame", h.rect().centerx)
        for c in self.coals:
            if c.age > 0 and c.landed < COAL_BURN - 6 and r.colliderect(c.rect()):
                player.take_hit("flame", c.x)

    def _bounce(self, player) -> None:
        self._sound("stomp")
        player.velocity[1] = STOMP_BOUNCE_VELOCITY
        player.kick_side = 0
        player.air_time = 5

    def _defeat(self, player, phase) -> None:
        if self.t == 1:
            self.hall.turning = False
        super()._defeat(player, phase)

    # --- drawing (looks only) ------------------------------------------------------------------------------
    def _pose(self) -> tuple[str, int]:
        t, s = self.t, self.state
        if s in ("wait", "intro"):
            if s == "wait" or (t < WAKE and not getattr(self.game, "boss_met", False)):
                return "guard", self.tick // 24
            return "roar", t // 6
        if s == "gone":
            return "bow", self.tick // 40
        if s == "forge":
            return ("strike", t // 5) if self.again and t < 14 else ("lift", t // 6)
        if s == "leap":
            return "leap", 1 if t > self.jump[2] * 0.55 else 0
        if s == "hop":
            return "leap", 0
        if s in ("recover", "land"):
            if self.attack == "coals":
                return "scoop", 1
            return "strike", 0 if t < 5 else 1
        if s == "scoop":
            return "scoop", 0 if t < 28 or t > 60 else 1
        if s == "empty":
            return ("toss", 0) if t < 12 else ("empty", t // 9)
        speed = {"rest": 9, "crouch": 6, "stuck": 13, "wind": 5, "whirl": 3, "dizzy": 10, "aim": 6, "catch": 8,
                 "blaze": 5, "spent": 14, "roar": 5, "defeat": 14}  # fmt: skip
        name = {"rest": "idle", "crouch": "lift", "wind": "scoop", "dizzy": "spent", "aim": "lift", "catch": "idle",
                "blaze": "roar"}.get(str(s), str(s))  # fmt: skip
        return name, 0 if s == "wind" else t // speed.get(s, 8)

    def _look(self) -> str:
        if self.state == "gone":
            return "fire_warden_free"
        return "fire_warden_rage" if self.raging and self.fighting else "fire_warden"

    def _sprite(self) -> tuple[pygame.Surface, tuple]:
        pose, frame = self._pose()
        images = self.game.assets[f"boss/{self._look()}/{pose}"]
        img = images[max(0, frame) % len(images)]
        if self.flip:
            img = flip_x(img)
        x = round(self.x) - img.get_width() // 2
        if self.state == "blaze" or (self.state == "wind" and self.t > 12):
            x += self.tick // 2 % 2
        return img, (x, round(self.y) - img.get_height())

    def lights(self) -> list:
        if self.finishing:
            return [(*self.arena.center, 900, (255, 255, 255), 1.0, 0.0)]
        out = self.hall.lights(self.tick)
        color = self._colors()[1]
        for h in self.heats:
            k = 1.0 if h.burning else 0.5 * min(1.0, h.age / h.warn)
            out.append((h.left + PLATE_W // 2, self.floor - 10, 40 + 30 * k, color, 0.75 * k, 0.3 * k))
        out += [(c.x, c.y - 4, 30, color, 0.7, 0.3) for c in self.coals if c.age > 0]
        out += [(w.x, self.floor - 8, 40, color, 0.6, 0.25) for w in self.waves]
        if self.maul is not None:
            out.append((self.maul.x, self.maul.y, 44, color, 0.7, 0.25))
        if self.state != "wait":
            out.append((self.x, self.y - 26, 70, (255, 232, 206), 0.55, 0.0))  # he never melts into the dark
        return out

    def _effect(self, name: str) -> list:
        return self.game.assets[f"boss/{name}{'_rage' if self.raging else ''}"]

    def _render_plates(self, surf, offset) -> None:
        """What hangs on the chains."""
        assets = self.game.assets
        link = assets["boss/chain"][0]
        high = link.get_height()
        for p, warmth in zip(self.plates, self.warmth):
            top = p.rect.top - offset[1]
            for dx in (4, HANG_W - 4):
                x = p.rect.left + dx - link.get_width() // 2 - offset[0]
                y, roof = top + 2, self.arena.top - offset[1]
                while y > roof:
                    part = min(high, y - roof)
                    surf.blit(link, (x, y - part), (0, high - part, link.get_width(), part))
                    y -= part
            glow = warmth >= WARMS and (warmth >= SEARS - 24 or self.tick // 6 % 2)
            img = assets["boss/plate"][int(glow)]
            surf.blit(img, (p.rect.centerx - img.get_width() // 2 - offset[0], top - 2))

    def _render_floor(self, surf, offset) -> None:
        """Plates of the floor as they heat up."""
        slabs = self._effect("slab")
        for h in self.heats:
            heat = 3 if h.age >= h.warn else min(2, h.age * 3 // h.warn)
            if h.warn - 16 < h.age < h.warn and h.age // 3 % 2:
                heat = 3
            if h.age >= h.warn + h.burn - 10:
                heat = 1
            surf.blit(slabs[heat], (h.left - offset[0], self.floor - offset[1]))

    def _render_fire(self, surf, offset) -> None:
        flames = self._effect("blaze")
        for h in self.heats:
            age, left = h.age - h.warn, h.warn + h.burn - h.age
            if age < 0:
                continue
            tall = flames[0].get_height() * min(6, age + 1, left) // 6
            for k in range(PLATE_W // 32):
                img = flames[(self.tick // 4 + k * 2 + h.index) % len(flames)]
                at = (h.left + k * 32 - offset[0], self.floor - tall - offset[1] + 1)
                surf.blit(img, at, (0, 0, img.get_width(), tall))

    def _render_coals(self, surf, offset) -> None:
        images, colors = self._effect("coal"), self._colors()
        for c in self.coals:
            x = round(c.to) - offset[0]
            if c.landed < 0:  # its mark: two hooks that close in
                k = min(1.0, max(0, c.age) / COAL_FLY)
                half, y = round(10 - 5 * k), self.floor - offset[1]
                surf.fill(colors[2], (x - half, y - 2, 2 * half, 3))
                for side in (-1, 1):
                    surf.fill(colors[2], (x + side * half - (side > 0), y - 5, 1, 3))
            if c.age <= 0:
                continue
            img = images[self.tick // 4 % len(images)]
            if c.landed >= 0 and c.landed > COAL_BURN - 10 and c.landed // 2 % 2:
                continue
            surf.blit(img, (round(c.x) - img.get_width() // 2 - offset[0], round(c.y) - offset[1]
                            - (img.get_height() - 2 if c.landed >= 0 else img.get_height() // 2)))  # fmt: skip

    def render(self, surf, offset=(0, 0)) -> None:
        for coin, _, vy, bounces in self.coins:
            if vy < 0 and bounces == 3:
                coin.render(surf, offset)
        assets = self.game.assets
        self._render_floor(surf, offset)
        self._render_plates(surf, offset)
        if self.state == "leap":
            mark = assets["boss/marker"][self.t // 4 % 2]
            foot = self.floor
            for p in self.plates:  # on the plate, if the ninja is up there
                if p.rect.left < self.target < p.rect.right and self.game.player.rect().bottom <= p.rect.top + 2:
                    foot = p.rect.top
            spot = (round(self.target) - mark.get_width() // 2, foot - mark.get_height() + 4)
            surf.blit(mark, (spot[0] - offset[0], spot[1] - offset[1]))
        img, (x, y) = self._sprite()
        if self.flash:
            img = white_silhouette(img)
        if not (self.blinking and self.t // 4 % 2):
            surf.blit(img, (x - offset[0], y - offset[1]))
        if self.state in ("dizzy", "spent"):
            star = assets["boss/daze"][self.tick // 6 % 2]
            for k in range(3):
                a = self.tick * 0.09 + k * math.tau / 3
                sx = self.x + self.side * 9 + math.cos(a) * 14 - star.get_width() / 2
                surf.blit(star, (round(sx - offset[0]), round(self.y - 50 + math.sin(a) * 4 - offset[1])))
        if self.maul is not None:
            turns = self._effect("maul")
            img = turns[self.maul.age // 3 % len(turns)]
            if self.maul.side < 0:
                img = flip_x(img)
            at = (round(self.maul.x) - img.get_width() // 2, round(self.maul.y) - img.get_height() // 2)
            surf.blit(img, (at[0] - offset[0], at[1] - offset[1]))
        self._render_fire(surf, offset)
        self._render_coals(surf, offset)
        if self.log is not None and (self.log[4] < 54 or self.log[4] % 2):
            turned = _turned(assets["boss/log"][0], self.log[4] // 7 % 4 if self.log[4] < 40 else 1)
            at = (round(self.log[0]) - turned.get_width() // 2, round(self.log[1]) - turned.get_height())
            surf.blit(turned, (at[0] - offset[0], at[1] - offset[1]))
        crests = self._effect("wave")
        for wave in self.waves:
            crest = crests[wave.age // 4 % len(crests)]
            if wave.direction < 0:
                crest = flip_x(crest)
            at = (round(wave.x) - crest.get_width() // 2 - offset[0], self.floor - crest.get_height() - offset[1])
            surf.blit(crest, at)


__all__ = ["Coal", "EmberKeeper", "Forge", "Heat", "Maul", "PHASES", "Plate"]
