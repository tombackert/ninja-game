"""The Lamplighter, guardian of the Beacon: a monk of clockwork who steers the great lamp.

His lamp was made for ships, and nothing that stands in its light is meant to stay. Two
pillars come out of the floor while it burns: their shadow is the only dark place in the
hall. So the fight is about where the light will be.

    beam      climbs up to the lens and turns its light once through the hall, always from
              left to right. Behind a pillar it passes, and a dash goes through it. Then
              the lamp is out and he drops: open. Later it comes twice, and the pillar the
              ninja hid behind sinks in between
    staff     walks up and sweeps his staff over the floor: jump. Later twice, and then he
              knocks on the floor: a wave runs to both sides
    moths     opens his lantern: burning moths fly up and dive, one after the other
    swing     hooks his lantern into the roof. It swings through the hall, low in the
              middle. His hands are empty: open
    mirrors   (from the second phase) two mirrors come down the walls and throw the light
              across, low or high: jump, or stay down
    noon      (last phase) the lamp burns in every direction at once, three times, and only
              one pillar stands at a time. That runs his spring down: open

Six hits, two to a phase. Up at the lens nothing reaches him, nor while he swings his staff or
holds the fire of the moths.
"""

from __future__ import annotations

import math
import random as _rand
from dataclasses import dataclass
from typing import Any, List, Optional

import pygame

from scripts import dust, gpu_renderer
from scripts.boss import HARMLESS, UNHURT, WAKE, Shockwave
from scripts.combat_fx import white_silhouette
from scripts.constants import DASH_MIN_ACTIVE_ABS, STOMP_BOUNCE_VELOCITY, STOMP_MARGIN
from scripts.entities import flip_x
from scripts.guardians.base import Guardian
from scripts.shrine_hall import GHOST, WARM, Hall, Layer
from scripts.world_feedback import BIG_LIFE, GOLD, emit_popup

LOW, HIGH = 9, 42  # the middle of a mirror's ray over the floor


@dataclass(frozen=True)
class Phase:
    """Frames, and px a frame."""

    moves: tuple
    rest: int
    warn: int  # the lamp burns up before it shines
    turn: float  # radians a frame
    passes: int
    gap: int  # dark between two passes
    spent: int
    pace: float  # he walks up
    heft: int
    reaps: int
    wave: float  # of the knock after them; 0: none
    moths: int
    every: int  # from one dive to the next
    swings: int
    speed: float  # of the lantern where it is lowest
    rays: tuple = ()  # (lane, frames from the last ray to this one)
    noons: int = 0
    noon: int = 0  # dark before each


PHASES = (
    Phase(("beam", "staff", "moths", "swing"),
          36, 84, 0.0165, 1, 0, 150, 0.9, 46, 1, 0.0, 1, 72, 2, 2.8),
    Phase(("beam", "staff", "moths", "swing", "mirrors"),
          30, 74, 0.018, 2, 112, 140, 1.0, 42, 2, 1.4, 2, 60, 3, 3.0,
          ((LOW, 92), (HIGH, 50), (LOW, 58))),
    Phase(("beam", "staff", "moths", "swing", "mirrors", "noon"),
          24, 66, 0.0195, 2, 104, 130, 1.05, 38, 2, 1.55, 3, 50, 3, 3.3,
          ((LOW, 84), (HIGH, 46), (LOW, 54), (LOW, 66)), 2, 122),
)  # fmt: skip

LIGHT_AT = (160, 54)  # the lamp, px from the hall's top left
SILL = 48  # the lens stands so high over the floor
SPAN, BEAM = 1.36, 0.17  # how far the light turns to each side, and half its width, radians
PILLARS, PILLAR_W, PILLAR_H = (92, 228), 16, 44
RISE = 26  # frames a pillar needs to come up
CLIMB, CLIMB_UP = 46, 34
FALL = 16
NOON_SPENT = 40  # frames more that he is open after it
NOON = 26  # the light of noon burns so long
STALK, NEAR = 84, 46
REACH, REAP, REAP_H = 62, 12, 15
AGAIN = 48  # frames to the second sweep: time to land and jump again
KNOCK = 34
RECOVER = 58
FLIT, WAITING = 54, 20  # a moth flies to its place; it flares before it dives
CLOSE, BESIDE, GLIDE = 64, 62, 2.6  # so long before that it glides to the ninja, so far beside them, px a frame
DIVE, FARTHER, UP = 80, 0.26, 92  # frames of a dive, and more for each px it goes
TOSS, HOOK = 34, 16
CHAIN, SWAY = 142, 1.08  # the lantern's middle under its hook, and how far it swings, radians
DRIFT, TETHER = 0.42, 46  # the hook slides after the ninja, so far from the middle
HOME = 30
MIRROR_IN, RAY, RAY_H = 30, 13, 10
ASIDE = 54  # he stands so far before the wall, clear of the mirror
AIM = 34  # a thin line shows a ray so long before it comes
DEFEAT_LIGHT = 60  # frames after the last blow until the lamp burns again, calm
FIRES = ((240, 140, 48), (255, 198, 88), (255, 238, 160), (255, 255, 240))
BLUES = ((60, 140, 240), (128, 204, 255), (204, 242, 255), (255, 255, 255))


def fan(surf, color: tuple, points: list) -> None:
    """Light from points[0] to the line through the others; `color` with its alpha."""
    if gpu_renderer.is_gpu_surface(surf):
        for a, b in zip(points[1:], points[2:]):
            gpu_renderer.draw_polygon(surf, color, (points[0], a, b))
        return
    veil = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    pygame.draw.polygon(veil, color, points)
    surf.blit(veil, (0, 0))


class LampRoom(Hall):
    """The top of the Beacon. Behind its window lies the harbour without a sea."""

    PICTURE = "lamp_hall"
    LAMP = "globe"
    LAMPS = (20, 42, 72, 248, 278, 300)
    LAMP_Y = 1
    LIGHT = {WARM: (255, 206, 120), GHOST: (130, 200, 255)}
    WINDOW = (54, 4, 212, 108)
    VIEW = (
        Layer("sky", 0.03),
        Layer("far", 0.08),
        Layer("slabs", 0.14),
        Layer("dust", 0.18, 0.1),
        Layer("docks", 0.24),
        Layer("near", 0.34),
        Layer("prisms", 0.48, sway=2.0),
    )
    TURNS = True
    LENS = (120, 4)  # its picture's top left

    def __init__(self, game, arena: tuple) -> None:
        super().__init__(game, arena)
        self.burn = self.dusk = 0.0  # how bright the lamp is, and how dark the hall
        self.to_burn = self.to_dusk = 0.0
        self.angle = 0.0  # of the lens, steps of its turn

    def lamp(self, burn: float, dusk: float) -> None:
        self.to_burn, self.to_dusk = burn, dusk

    def update(self) -> None:
        super().update()
        self.burn += min(0.05, max(-0.07, self.to_burn - self.burn))
        self.dusk += min(0.03, max(-0.04, self.to_dusk - self.dusk))
        self.angle += 0.03 + 0.14 * self.burn

    def render_back(self, surf, offset) -> None:
        super().render_back(surf, offset)
        at = (self.x + self.LENS[0] - offset[0], self.y + self.LENS[1] - offset[1])
        step = int(self.angle) % 4
        surf.blit(self.game.assets["boss/lens"][step], at)
        if self.dusk > 0:
            dark = self.game.assets["boss/dusk"][0]
            dark.set_alpha(round(255 * self.dusk))
            surf.blit(dark, (self.x - offset[0], self.y - offset[1]))
        if self.burn > 0:
            lit = self.game.assets["boss/lens_rage" if self.turning else "boss/lens_lit"][step]
            lit.set_alpha(round(255 * self.burn))
            surf.blit(lit, at)

    def lights(self, tick: int) -> list[tuple]:
        out = super().lights(tick)
        color = tuple(round(a + (b - a) * self.red) for a, b in zip((255, 214, 150), (150, 206, 255)))
        glow = 0.55 + 0.45 * self.burn
        out.append(
            (self.x + LIGHT_AT[0], self.y + LIGHT_AT[1], 90 + 60 * self.burn, color, glow, 0.14 + 0.2 * self.burn)
        )
        return out


class Pillar:
    """Comes out of the floor; behind it the lamp does not see."""

    def __init__(self, x: int, floor: int):
        self.x, self.floor = x, floor
        self.up = False
        self.rise = 0.0

    @property
    def top(self) -> float:
        return self.floor - PILLAR_H * self.rise

    @property
    def sides(self) -> tuple[int, int]:
        return self.x - PILLAR_W // 2, self.x + PILLAR_W // 2

    def update(self) -> None:
        self.rise = min(1.0, max(0.0, self.rise + (1 if self.up else -1) / RISE))


class Moth:
    """Flies out of his lantern to its place under the roof, and dives from there."""

    def __init__(self, x: float, y: float, place: tuple, delay: int):
        self.x0, self.y0 = x, y
        self.x, self.y = x, y
        self.place, self.delay, self.beat = place, delay, place[0]
        self.age = 0
        self.to: Optional[float] = None  # where it dives
        self.side = 1 if place[0] > x else -1
        self.burnt = -1  # frames since it went out

    @property
    def flaring(self) -> bool:
        return self.to is None and self.age > self.delay - WAITING

    @property
    def diving(self) -> bool:
        return self.to is not None and self.burnt < 0

    @property
    def dive(self) -> float:
        return DIVE + FARTHER * abs((self.to or 0.0) - self.x0)

    def rect(self) -> pygame.Rect:
        return pygame.Rect(round(self.x) - 6, round(self.y) - 5, 12, 10)

    def update(self, ninja: float, arena: pygame.Rect) -> bool:
        """One tick; True in which it dives."""
        self.age += 1
        if self.burnt >= 0:
            self.burnt += 1
            return False
        if self.to is None:
            wait = self.delay - self.age
            if WAITING < wait < CLOSE:
                side = 1 if self.place[0] >= ninja else -1
                if not arena.left + 20 < ninja + side * BESIDE < arena.right - 20:
                    side = -side
                want = ninja + side * BESIDE - self.place[0]
                self.place = (self.place[0] + min(GLIDE, max(-GLIDE, want)), self.place[1])
            k = min(1.0, self.age / FLIT)
            k = k * k * (3 - 2 * k)
            self.x = self.x0 + (self.place[0] - self.x0) * k + 4 * math.sin(self.age * 0.13 + self.beat)
            self.y = self.y0 + (self.place[1] - self.y0) * k + 3 * math.sin(self.age * 0.19 + self.beat)
            if self.age < self.delay:
                return False
            self.to, self.x0, self.y0, self.age = ninja, self.x, self.y, 0
            self.side = 1 if ninja >= self.x else -1
            return True
        u = self.age / self.dive
        self.x = self.x0 + (self.to - self.x0) * 2 * u
        self.y = self.y0 + (arena.bottom - 8 - self.y0) * (1 - abs(2 * u - 1) ** 1.15)
        if u >= 1 or not arena.left + 4 < self.x < arena.right - 4:
            self.burnt = 0
        return False


class Pendulum:
    """His lantern on its chain. The hook runs on a rail under the roof."""

    def __init__(self, x: float, y: float, arena: pygame.Rect, side: int, swings: int, speed: float):
        self.x0, self.y0, self.arena = x, y, arena
        self.x, self.y = x, y
        self.hook = float(arena.centerx)
        self.side, self.swings = side, swings
        self.turn = speed / (CHAIN * SWAY)  # of its phase, radians a frame
        self.age = -HOOK
        self.back = -1  # frames since it let go of the roof

    @property
    def swung(self) -> int:
        """How often it has been through the middle and up again."""
        return int(max(0, self.age) * self.turn / math.pi)

    @property
    def angle(self) -> float:
        return self.side * SWAY * math.cos(max(0, self.age) * self.turn)

    @property
    def ahead(self) -> int:
        """Which way it moves."""
        return -self.side * (1 if self.swung % 2 == 0 else -1)

    def rect(self) -> pygame.Rect:
        return pygame.Rect(round(self.x) - 7, round(self.y) - 9, 14, 18)

    def _place(self) -> tuple[float, float]:
        return self.hook + math.sin(self.angle) * CHAIN, self.arena.top + math.cos(self.angle) * CHAIN

    def update(self, ninja: float, home: tuple) -> bool:
        """One tick; True once he has it again."""
        self.age += 1
        if self.back >= 0:
            self.back += 1
            k = self.back / HOME
            self.x = self.x0 + (home[0] - self.x0) * k
            self.y = self.y0 + (home[1] - self.y0) * k - 24 * 4 * k * (1 - k)
            return k >= 1
        want = self.arena.centerx + min(TETHER, max(-TETHER, ninja - self.arena.centerx))
        self.hook += min(DRIFT, max(-DRIFT, want - self.hook))
        x, y = self._place()
        if self.age < 0:
            k = 1 + self.age / HOOK
            self.x, self.y = self.x0 + (x - self.x0) * k, self.y0 + (y - self.y0) * k
        else:
            self.x, self.y = x, y
            if self.swung >= self.swings:
                self.back, self.x0, self.y0 = 0, x, y
        return False


class Lamplighter(Guardian):
    x: float
    y: float
    t: int
    flip: bool
    jump: Any
    slow: int
    grace: int
    waves: List[Shockwave]
    hall: LampRoom
    KIND = "lamp_warden"
    SIZE = (28, 40)
    HITS = 6
    HITS_PER_PHASE = 2
    PHASES = PHASES
    MOVES = ("beam", "staff", "moths", "swing", "mirrors", "noon")
    OPENERS = frozenset(("beam", "swing", "noon"))
    ALOFT = frozenset(("climb", "crank", "shine", "dark", "dawn", "noon", "drop"))  # up at the lens
    HARMLESS = HARMLESS | ALOFT | {"empty", "spent", "lid"}
    GUARDED = frozenset(("heft", "reap", "lid"))  # behind his staff, or behind the fire in his hand
    UNHURT = UNHURT | ALOFT | GUARDED
    HALL = LampRoom
    GATE = "lamp_gate"
    BROW = (6, 68)
    TALKS = ("lamp_warden_before", "lamp_warden_after")
    SUN = ((34, 20, 66), (214, 120, 60), (255, 226, 150))
    LOOKS = ("lamp_warden", "lamp_warden_rage", "lamp_warden_free")
    POSES = ("guard", "idle", "walk", "leap", "crank", "heft", "reap", "pound", "toss", "empty", "open", "hurt", "roar",
             "spent", "defeat", "bow")  # fmt: skip
    EFFECTS = ("wave", "wave_rage", "daze", "swing_lamp", "swing_lamp_rage", "moth", "moth_rage", "mirror",
               "mirror_rage", "shade", "dusk", "lens", "lens_lit", "lens_rage")  # fmt: skip
    SOUNDS = ("boss_roar", "boss_leap", "boss_slam", "boss_charge", "boss_hurt", "boss_defeat", "gate", "taiko", "bell",
              "ghost_fire", "blade", "smoke", "land", "stomp", "throw")  # fmt: skip
    face_active, face_after = "lamp_warden", "lamp_warden_free"
    title_signs = ("lamp", "ward")

    def __init__(self, game, spec: dict, brain=None):
        super().__init__(game, spec, brain)
        self.pillars = [Pillar(self.arena.left + x, self.floor) for x in PILLARS]
        self.light = (self.arena.left + LIGHT_AT[0], self.arena.top + LIGHT_AT[1])
        self.theta: Optional[float] = None  # where the light points: 0 straight down, to the right above it
        self.moths: List[Moth] = []
        self.lantern: Optional[Pendulum] = None
        self.order: List[Pillar] = []  # which pillar stands at each noon
        self.ray = -1  # which of the mirrors' rays comes next
        self.glass = 0.0  # how far the mirrors are down
        self.glass_y = [0.0, 0.0]  # where each hangs, px over the floor

    def sights(self, side: int) -> list:
        """How near the ninja is to where the pillars rise."""
        x = self.game.player.rect().centerx
        return [min(abs(x - p.x) for p in self.pillars) / 80, float(any(p.rise > 0 for p in self.pillars))]

    # --- light and shadow ------------------------------------------------------------
    def _colors(self) -> tuple:
        return BLUES if self.raging else FIRES

    def shaded(self, x: float, y: float) -> bool:
        """A pillar stands between the lamp and (x, y), or the point lies before it."""
        lx, ly = self.light
        for p in self.pillars:
            if p.rise <= 0.2:
                continue
            left, right = p.sides
            if left <= x <= right:
                if y >= p.top:
                    return True
            elif (x < left) == (p.x < lx) and abs(x - lx) > abs(p.x - lx):
                edge = left if p.x < lx else right  # where the line leaves it
                if ly + (y - ly) * (edge - lx) / (x - lx) >= p.top:
                    return True
        return False

    def lit(self, x: float, y: float) -> bool:
        """Whether the lamp burns what is at (x, y)."""
        if self.state == "noon":
            return self.t >= 2 and not self.shaded(x, y)
        if self.state != "shine" or self.theta is None:
            return False
        angle = math.atan2(x - self.light[0], y - self.light[1])
        return abs(angle - self.theta) < BEAM and not self.shaded(x, y)

    def _reach(self, angle: float) -> tuple[float, float]:
        """Where a ray of the lamp ends."""
        (lx, ly), (ux, uy) = self.light, (math.sin(angle), max(0.02, math.cos(angle)))
        far = (self.floor - ly) / uy
        if abs(ux) > 1e-6:
            wall = self.arena.right if ux > 0 else self.arena.left
            far = min(far, (wall - lx) / ux)
        for p in self.pillars:
            if p.rise <= 0.2:
                continue
            left, right = p.sides
            down = (p.top - ly) / uy
            if left <= lx + ux * down <= right:  # on its top
                far = min(far, down)
            edge = right if p.x < lx else left
            if abs(ux) > 1e-6 and (edge - lx) / ux > 0:
                near = (edge - lx) / ux
                if ly + uy * near >= p.top:
                    far = min(far, near)
        return lx + ux * far, ly + uy * far

    def _scorch(self, player) -> None:
        r = player.rect()
        if self.lit(r.centerx, r.centery):
            player.take_hit("light", self.light[0])

    # --- the fight's own things --------------------------------------------------------
    def update(self, players) -> None:
        if not self.game.dead and self.state not in ("wait", "gone"):
            x = self.game.player.rect().centerx
            for p in self.pillars:
                p.update()
                if 0 < p.rise < 1 and self.tick % 5 == 0:
                    dust.landing(self.game, (p.x + _rand.uniform(-9, 9), self.floor), 0.4)
            for m in self.moths:
                if m.update(x, self.arena):
                    self._sound("throw", 0.7)
            self.moths = [m for m in self.moths if m.burnt < 14]
            self.glass = min(1.0, max(0.0, self.glass + (1 if self.state == "mirrors" else -1) / MIRROR_IN))
        super().update(players)

    @property
    def side(self) -> int:
        return -1 if self.flip else 1

    def _stand(self, *pillars: Pillar) -> None:
        """These pillars come up, any other goes down."""
        for p in self.pillars:
            up = p in pillars
            if up != p.up:
                self._sound("gate", 0.7)
                self._shake(8)
            p.up = up

    def _lamp_out(self) -> None:
        self.theta = None
        self.hall.lamp(0.0, 0.0)
        self._stand()

    def _open(self, state: str) -> None:
        spot = min(max(self.x, self.arena.left + 26), self.arena.right - 26)
        emit_popup(self.game, "NOW!", (spot, self.floor - 70), GOLD, life=BIG_LIFE)
        self._enter(state)

    def _from_afar(self, player, state: str, off: int = 0) -> None:
        """To the wall that is farther from the ninja, `off` px before it, and on with `state`."""
        left = player.rect().centerx > self.arena.centerx
        to = self._bounds(self.arena.left + off if left else self.arena.right - off)
        if abs(self.x - to) <= 30:
            self._enter(state)
        else:
            self._hop_away(player, state)
            self.jump = (self.x, to, *self.jump[2:])

    def _recover(self, player, phase) -> None:
        if self.t >= RECOVER:
            self._enter("rest")

    # --- beam --------------------------------------------------------------------------
    def _start_beam(self, player, phase) -> None:
        self.again = phase.passes - 1
        self._stand(*self.pillars)
        self._climb_up()

    def _climb_up(self) -> None:
        self._sound("boss_leap")
        dust.landing(self.game, (self.x, self.floor), 0.6)
        self.jump = (self.x, float(self.arena.centerx), CLIMB, CLIMB_UP)
        self.flip = self.jump[1] < self.x
        self._enter("climb")

    def _climb(self, player, phase) -> None:
        x0, x1, frames, high = self.jump
        k = min(1.0, (self.t + 1) / frames)
        self.x = x0 + (x1 - x0) * k
        self.y = self.floor - SILL * k - high * 4 * k * (1 - k)
        if k >= 1:
            self._sound("land")
            if self.attack == "noon":
                self._dawn_of(phase)
            else:
                self.hall.lamp(0.6, 1.0)
                self._enter("crank")

    def _crank(self, player, phase) -> None:
        if self.t % 16 == 4:
            self._sound("land", 0.7)
        if self.t == phase.warn - 30:
            self._sound("ghost_fire", 0.7)
        if self.t >= phase.warn:
            self._shine_forth()

    def _shine_forth(self) -> None:
        self.hall.lamp(1.0, 1.0)
        self._sound("boss_charge")
        self.theta = -SPAN
        self._enter("shine")

    def _shine(self, player, phase) -> None:
        assert self.theta is not None
        self.theta += phase.turn
        if self.t % 20 == 10:
            self._sound("taiko", 0.5)
        if self.theta < SPAN:
            return
        self.theta = None
        if self.again:
            self.again -= 1
            x = player.rect().centerx
            self._stand(max(self.pillars, key=lambda p: abs(p.x - x)))  # where the ninja is not
            self.hall.lamp(0.45, 1.0)
            self._enter("dark")
        else:
            self._run_down()

    def _dark(self, player, phase) -> None:
        if self.t == phase.gap - 30:
            self._sound("ghost_fire", 0.7)
        if self.t >= phase.gap:
            self._shine_forth()

    def _run_down(self) -> None:
        """The lamp goes out, and he with it."""
        self._lamp_out()
        self._sound("smoke")
        self._enter("drop")

    def _drop(self, player, phase) -> None:
        k = min(1.0, (self.t + 1) / FALL)
        self.y = self.floor - SILL * (1 - k * k)
        if k >= 1:
            self.y = float(self.floor)
            self._sound("boss_slam", 0.8)
            self._shake(12)
            self.hall.shake()
            dust.landing(self.game, (self.x, self.floor), 1.0)
            self._open("spent")

    def _spent(self, player, phase) -> None:
        if self.t % 40 == 30:
            self._sound("land", 0.5)
        if self.t >= phase.spent + (NOON_SPENT if self.attack == "noon" else 0):
            self._enter("rest")

    # --- staff ------------------------------------------------------------------------------
    def _start_staff(self, player, phase) -> None:
        self.again = phase.reaps
        self._enter("stalk")

    def _stalk(self, player, phase) -> None:
        self._face(player)
        gap = abs(player.rect().centerx - self.x)
        if gap > NEAR:
            self.x = self._bounds(self.x + self.side * phase.pace)
        if self.t % 16 == 8:
            self._sound("land", 0.6)
        if self.t >= STALK or (gap <= NEAR and self.t > 12):
            self._enter("heft")

    def _heft(self, player, phase) -> None:
        wait = phase.heft if self.again == phase.reaps else AGAIN
        if self.t < wait - 12:
            self._face(player)
        if self.t >= wait:
            self._sound("blade")
            self._sound("throw")
            self.again -= 1
            self._enter("reap")

    def _reap(self, player, phase) -> None:
        if self.t < 8:
            self.x = self._bounds(self.x + self.side * 1.4)
        if self.t < REAP and self.t % 3 == 0:
            dust.dash_kick(self.game, (self.x + self.side * 50, self.floor), self.side)
        if self.t >= REAP + 14:
            self._enter("heft" if self.again else "knock" if phase.wave else "recover")

    def _knock(self, player, phase) -> None:
        if self.t < KNOCK:
            return
        self._sound("boss_slam")
        self._shake(14)
        self.hall.shake()
        for side in (-1, 1):
            self.waves.append(Shockwave(self.x + side * 16, self.floor, side, phase.wave))
        self._enter("recover")

    def sweep(self) -> pygame.Rect:
        """What the staff sweeps over."""
        left = self.x - 6 if self.side > 0 else self.x - REACH
        return pygame.Rect(round(left), self.floor - REAP_H, REACH + 6, REAP_H)

    # --- moths ----------------------------------------------------------------------------------
    def _start_moths(self, player, phase) -> None:
        self._from_afar(player, "lid")

    def _open_lamp(self, phase) -> None:
        self._sound("ghost_fire")
        gap = (self.arena.w - 60) / max(1, phase.moths - 1)
        places = (
            [self.arena.left + 30 + k * gap for k in range(phase.moths)] if phase.moths > 1 else [self.arena.centerx]
        )
        if self.side < 0:  # the nearest to him dives first
            places.reverse()
        for k, x in enumerate(places):
            spot = (x, self.floor - UP - 8 * (k % 2))
            self.moths.append(Moth(self.x + self.side * 15, self.floor - 46, spot, FLIT + 22 + k * phase.every))

    def _lid(self, player, phase) -> None:
        self._face(player)
        if self.t == 22:
            self._open_lamp(phase)
        if self.t >= 22 + FLIT + phase.moths * phase.every:  # all the fire is out of it
            self._enter("recover")
            self.t = RECOVER // 3

    # --- swing ------------------------------------------------------------------------------------
    def _start_swing(self, player, phase) -> None:
        self._from_afar(player, "toss")

    def _toss(self, player, phase) -> None:
        self._face(player)
        if self.t >= TOSS:
            self._sound("throw")
            side = 1 if self.x > self.arena.centerx else -1
            spot = (self.x + self.side * 20, self.floor - 56)
            self.lantern = Pendulum(*spot, self.arena, side, phase.swings, phase.speed)
            self._open("empty")

    def _empty(self, player, phase) -> None:
        self._face(player)
        if self.lantern is None:
            self._enter("rest")
            return
        before = self.lantern.swung
        if self.lantern.update(player.rect().centerx, (self.x + self.side * 18, self.floor - 46)):
            self.lantern = None
            self._sound("land")
            self._enter("rest")
        elif self.lantern.age == 0:
            self._sound("boss_slam", 0.6)
            self._shake(8)
        elif self.lantern.swung != before or self.lantern.age == 1:
            self._sound("throw", 0.8)

    # --- mirrors -------------------------------------------------------------------------------------
    def _start_mirrors(self, player, phase) -> None:
        self.ray = 0
        self.glass_y = [30.0, 30.0]
        self._from_afar(player, "mirrors", ASIDE)

    @property
    def rays(self) -> tuple:
        return self.PHASES[self.phase - 1].rays

    def ray_side(self, index: int) -> int:
        """The wall a ray comes from: the one behind him first, then they take turns."""
        mine = 1 if self.x > self.arena.centerx else -1
        return mine if index % 2 == 0 else -mine

    def ray_rect(self, index: int) -> pygame.Rect:
        y = self.floor - self.rays[index][0]
        return pygame.Rect(self.arena.left, y - RAY_H // 2, self.arena.w, RAY_H)

    def _mirrors(self, player, phase) -> None:
        if self.t == 0:
            self.hall.lamp(0.55, 0.62)
            self._sound("gate", 0.7)
        lane, wait = phase.rays[self.ray]
        k = self.ray_side(self.ray) > 0
        self.glass_y[k] += min(1.4, max(-1.4, lane - self.glass_y[k]))
        if self.t == wait - AIM:
            self._sound("ghost_fire", 0.6)
        if self.t == wait:
            self._sound("boss_charge", 0.8)
            self._shake(8)
            self.hall.lamp(1.0, 0.62)
        if self.t < wait + RAY:
            return
        self.hall.lamp(0.55, 0.62)
        self.ray += 1
        if self.ray < len(phase.rays):
            self.t = RAY - 1
        else:
            self._lamp_out()
            self._enter("recover")

    @property
    def firing(self) -> bool:
        return self.state == "mirrors" and 0 <= self.t - self.rays[self.ray][1] < RAY - 2

    # --- noon -------------------------------------------------------------------------------------------
    def _start_noon(self, player, phase) -> None:
        self._sound("boss_roar", 0.8)
        x = player.rect().centerx
        near, far = sorted(self.pillars, key=lambda p: abs(p.x - x))
        self.order = [(far, near)[k % 2] for k in range(phase.noons)]
        self.again = phase.noons
        self._climb_up()

    def _dawn_of(self, phase) -> None:
        self._stand(self.order[phase.noons - self.again])
        self.hall.lamp(0.4, 1.0)
        self._enter("dawn")

    def _dawn(self, player, phase) -> None:
        if self.t == phase.noon - 40:
            self.hall.lamp(0.75, 1.0)
        if self.t in (phase.noon - 40, phase.noon - 20):
            self._sound("taiko")
        if self.t >= phase.noon:
            self.hall.lamp(1.0, 1.0)
            self._sound("boss_slam")
            self._sound("ghost_fire")
            self._shake(16)
            self._enter("noon")

    def _noon(self, player, phase) -> None:
        if self.t < NOON:
            return
        self.again -= 1
        if self.again:
            self._dawn_of(phase)
        else:
            self._run_down()

    # --- hits ----------------------------------------------------------------------------------------------
    def strike(self) -> bool:
        if not super().strike():
            return False
        self._lamp_out()  # a blow that lands puts every light out
        self.waves.clear()
        self.lantern = None
        for m in self.moths:
            m.burnt = max(m.burnt, 0)
        return True

    def _hurt(self, player, phase) -> None:
        super()._hurt(player, phase)
        if self.state == "roar":
            self.hall.turning = self.raging

    def _touch(self, player) -> None:
        r, me = player.rect(), self.rect()
        dashing = abs(player.dashing) >= DASH_MIN_ACTIVE_ABS
        falling = player.velocity[1] > 0
        feet = self._feet.get(id(player), r.bottom)
        if r.colliderect(me) and self.state not in self.ALOFT:
            above = feet <= self._head + STOMP_MARGIN and falling
            if dashing or player.star_timer > 0:
                self.strike()
            elif above:  # (he carries, even if nothing gets through to him)
                self.strike()
                self._bounce(player)
            elif not self.grace:
                player.take_hit("lamp_warden", me.centerx)
        for m in self.moths:
            if m.burnt < 0 and r.colliderect(m.rect()):
                if dashing or player.star_timer > 0 or (falling and feet <= m.y):
                    m.burnt = 0
                    self._sound("smoke", 0.7)
                    self._sparks(6, (m.x, m.y))
                    if not dashing:
                        self._bounce(player)
                elif m.diving:
                    player.take_hit("flame", m.x)
        if dashing:
            return
        self._scorch(player)
        if self.state == "reap" and self.t < REAP and r.colliderect(self.sweep()):
            player.take_hit("staff", self.x)
        if self.lantern is not None and 0 <= self.lantern.age and r.colliderect(self.lantern.rect()):
            player.take_hit("lantern", self.lantern.x)
        if self.firing and r.colliderect(self.ray_rect(self.ray)):
            player.take_hit("light", self.arena.centerx)
        for wave in self.waves:
            if r.colliderect(wave.rect()):
                player.take_hit("shockwave", wave.x)

    def _bounce(self, player) -> None:
        self._sound("stomp")
        player.velocity[1] = STOMP_BOUNCE_VELOCITY
        player.kick_side = 0
        player.air_time = 5

    def _defeat(self, player, phase) -> None:
        if self.t == 1:
            self.hall.turning = False
        if self.t == DEFEAT_LIGHT:  # the lamp burns on, calm
            self.hall.lamp(0.8, 0.0)
        super()._defeat(player, phase)

    # --- drawing (looks only) ------------------------------------------------------------------------------
    def _pose(self) -> tuple[str, int]:
        t, s = self.t, str(self.state)
        if s in ("wait", "intro"):
            if s == "wait" or (t < WAKE and not getattr(self.game, "boss_met", False)):
                return "guard", self.tick // 24
            return "roar", t // 6
        if s == "gone":
            return "bow", self.tick // 40
        if s in ("climb", "hop", "drop"):
            return "leap", 0
        if s == "recover":
            return {"staff": ("pound" if self.PHASES[self.phase - 1].wave else "reap", 1)}.get(
                self.attack, ("idle", t // 9)
            )
        if s == "mirrors":
            return "pound", 0
        if s == "reap":
            return "reap", 0 if t < REAP else 1
        speed = {"rest": 9, "crank": 5, "shine": 5, "dark": 9, "dawn": 9, "noon": 4, "stalk": 7, "heft": 6, "toss": 8,
                 "empty": 9, "lid": 7, "spent": 14, "roar": 5, "defeat": 14}  # fmt: skip
        name = {"rest": "idle", "shine": "crank", "dark": "crank", "dawn": "crank", "noon": "roar", "stalk": "walk",
                "knock": "pound", "lid": "open"}.get(s, s)  # fmt: skip
        return name, 0 if s == "knock" else t // speed.get(s, 8)

    def _look(self) -> str:
        if self.state == "gone":
            return "lamp_warden_free"
        return "lamp_warden_rage" if self.raging and self.fighting else "lamp_warden"

    def _sprite(self) -> tuple[pygame.Surface, tuple]:
        pose, frame = self._pose()
        images = self.game.assets[f"boss/{self._look()}/{pose}"]
        img = images[max(0, frame) % len(images)]
        if self.flip:
            img = flip_x(img)
        x = round(self.x) - img.get_width() // 2
        if self.state == "heft" and self.t > 8:
            x += self.tick // 2 % 2
        return img, (x, round(self.y) - img.get_height())

    def lights(self) -> list:
        if self.finishing:
            return [(*self.arena.center, 900, (255, 255, 255), 1.0, 0.0)]
        out = self.hall.lights(self.tick)
        color = self._colors()[1]
        if self.state == "shine" and self.theta is not None:
            x, y = self._reach(self.theta)
            out.append((x, y, 70, color, 0.9, 0.3))
        if self.state == "noon":
            out.append((*self.arena.center, 240, color, 1.0, 0.25))
        out += [(m.x, m.y, 30, color, 0.7, 0.3) for m in self.moths if m.burnt < 0]
        if self.lantern is not None:
            out.append((self.lantern.x, self.lantern.y, 62, color, 0.9, 0.35))
        if self.firing:
            y = self.ray_rect(self.ray).centery
            out += [(self.arena.left + k * 64, y, 46, color, 0.8, 0.3) for k in range(6)]
        out += [(w.x, self.floor - 8, 40, color, 0.6, 0.25) for w in self.waves]
        if self.state != "wait":
            out.append((self.x, self.y - 30, 70, (255, 232, 206), 0.6, 0.0))  # he never melts into the dark
        return out

    def _effect(self, name: str) -> list:
        return self.game.assets[f"boss/{name}{'_rage' if self.raging and self.fighting else ''}"]

    def _render_light(self, surf, offset) -> None:
        """The lamp's light as far as it reaches, and a thin ray that shows what comes."""
        phase, color = self.PHASES[self.phase - 1], self._colors()
        at = (self.light[0] - offset[0], self.light[1] - offset[1])

        def rays(first: float, last: float) -> list:
            steps = max(2, round((last - first) / 0.03))
            corner = math.atan2(self.arena.w / 2, self.arena.bottom - self.light[1])
            angles = [first + (last - first) * k / steps for k in range(steps + 1)]
            angles += [c for c in (-corner, corner) if first < c < last]  # (the light fills them)
            ends = [self._reach(angle) for angle in sorted(angles)]
            return [at, *((x - offset[0], y - offset[1]) for x, y in ends)]

        def glare(alpha: int, tone: tuple) -> None:  # the whole hall, but for the shadows
            light = rays(-math.pi / 2, math.pi / 2)
            (x, y), last = (self.arena.left - offset[0], self.arena.top - offset[1]), light[1]
            fan(surf, (*tone, alpha), [*light, (x + self.arena.w, y), (x, y), last])

        if self.state == "shine" and self.theta is not None:
            for half, alpha in ((BEAM + 0.03, 60), (BEAM, 96), (BEAM * 0.55, 110)):
                fan(surf, (*color[2], alpha), rays(self.theta - half, self.theta + half))
        elif self.state == "noon":
            share = min(1.0, (NOON - self.t) / 8)
            glare(round(190 * share), color[2])
        left = {"crank": phase.warn, "dark": phase.gap}.get(str(self.state), 0) - self.t
        if 0 < left <= 44:  # the way the light will go
            angle = -SPAN + 2 * SPAN * (1 - left / 44)
            fan(surf, (*color[1], 120), rays(angle - 0.02, angle + 0.02))
        if self.state == "dawn" and self.t // 10 % 2 and self.t > phase.noon - 40:
            glare(50, color[1])

    def _render_pillars(self, surf, offset) -> None:
        img = self.game.assets["boss/shade"][0]
        for p in self.pillars:
            if p.rise > 0:
                high = min(img.get_height(), round(PILLAR_H * p.rise) + 16)
                shake = self.tick // 2 % 2 if p.rise < 1 else 0
                at = (p.x - img.get_width() // 2 + shake - offset[0], self.floor - high - offset[1])
                surf.blit(img, at, (0, 0, img.get_width(), high))

    def _render_mirrors(self, surf, offset) -> None:
        if self.glass <= 0:
            return
        images, color = self._effect("mirror"), self._colors()
        aiming = -1
        if self.state == "mirrors":
            wait = self.rays[self.ray][1]
            aiming = int(self.ray_side(self.ray) > 0) if self.t >= wait - AIM else -1
        for k, y in enumerate(self.glass_y):
            x = (self.arena.right - 9 if k else self.arena.left + 9) - offset[0]
            y = self.floor - y * self.glass - self.arena.h * (1 - self.glass) - offset[1]
            surf.fill((196, 140, 60), (x, self.arena.top - offset[1], 1, max(0, round(y - self.arena.top + offset[1]))))
            on = k == aiming
            if on:
                end = (self.arena.left if k else self.arena.right) - offset[0]
                left, wide = min(x, end), abs(end - x)
                if self.firing:
                    tall = RAY_H + (2 if self.t % 4 < 2 else 0)
                    ly = (self.light[0] - offset[0], self.light[1] - offset[1])
                    fan(surf, (*color[2], 120), [ly, (x, y - 6), (x, y + 6)])
                    surf.fill(color[1], (left, round(y - tall / 2), wide, tall))
                    surf.fill(color[3], (left, round(y - tall / 4), wide, tall // 2))
                elif self.tick // 3 % 2:
                    surf.fill(color[1], (left, round(y) - 1, wide, 2))
            img = images[2 if on else 1 if self.glass < 1 else 0]
            surf.blit(img, (x - img.get_width() // 2, round(y) - img.get_height() // 2))

    def _render_lantern(self, surf, offset) -> None:
        if self.lantern is None:
            return
        n = self.lantern
        images = self._effect("swing_lamp")
        img = images[self.tick // 6 % len(images)]
        if n.back < 0:
            hook = (n.hook - offset[0], self.arena.top - offset[1])
            reach = math.hypot(n.x - n.hook, n.y - 16 - self.arena.top)
            links = max(1, int(reach // 4))
            for k in range(links):
                u = k / links
                x = hook[0] + (n.x - offset[0] - hook[0]) * u
                y = hook[1] + (n.y - 16 - offset[1] - hook[1]) * u
                surf.fill(((92, 56, 40), (224, 172, 80))[k % 2], (round(x) - 1, round(y), 2, 4))
            surf.fill((224, 172, 80), (round(hook[0]) - 5, round(hook[1]), 10, 3))
        surf.blit(img, (round(n.x) - img.get_width() // 2 - offset[0], round(n.y) - img.get_height() // 2 - offset[1]))

    def _render_moths(self, surf, offset) -> None:
        images, color = self._effect("moth"), self._colors()
        for m in self.moths:
            if m.burnt >= 0:
                size = max(1, 6 - m.burnt // 2)
                surf.fill(
                    color[m.burnt // 4 % 3],
                    (round(m.x) - size // 2 - offset[0], round(m.y) - m.burnt - offset[1], size, size),
                )
                continue
            img = images[m.age // (2 if m.flaring or m.diving else 5) % len(images)]
            if m.flaring and self.tick // 3 % 2:
                img = white_silhouette(img)
            surf.blit(
                img, (round(m.x) - img.get_width() // 2 - offset[0], round(m.y) - img.get_height() // 2 - offset[1])
            )

    def _render_sweep(self, surf, offset) -> None:
        """The trace of the staff over the floor."""
        if self.state != "reap" or self.t >= REAP:
            return
        color, s = self._colors(), self.side
        k = min(1.0, (self.t + 1) / 6)
        y = self.floor - offset[1]
        for tone, thick in ((color[1], 9), (color[3], 4)):
            x = self.x - s * 4 - offset[0]
            tip = x + s * REACH * k
            gpu_renderer.draw_polygon(surf, tone, [(x, y - 5), (tip - s * 12, y - 4 - thick), (tip, y - 4)])

    def render(self, surf, offset=(0, 0)) -> None:
        for coin, _, vy, bounces in self.coins:
            if vy < 0 and bounces == 3:
                coin.render(surf, offset)
        assets = self.game.assets
        self._render_light(surf, offset)
        self._render_pillars(surf, offset)
        self._render_mirrors(surf, offset)
        self._render_sweep(surf, offset)
        img, (x, y) = self._sprite()
        if self.flash:
            img = white_silhouette(img)
        if not (self.blinking and self.t // 4 % 2):
            surf.blit(img, (x - offset[0], y - offset[1]))
        if self.state == "spent":
            star = assets["boss/daze"][self.tick // 6 % 2]
            for k in range(3):
                a = self.tick * 0.09 + k * math.tau / 3
                sx = self.x + self.side * 9 + math.cos(a) * 14 - star.get_width() / 2
                surf.blit(star, (round(sx - offset[0]), round(self.y - 62 + math.sin(a) * 4 - offset[1])))
        self._render_lantern(surf, offset)
        self._render_moths(surf, offset)
        crests = self._effect("wave")
        for wave in self.waves:
            crest = crests[wave.age // 4 % len(crests)]
            if wave.direction < 0:
                crest = flip_x(crest)
            at = (round(wave.x) - crest.get_width() // 2 - offset[0], self.floor - crest.get_height() - offset[1])
            surf.blit(crest, at)


__all__ = ["HIGH", "LOW", "LampRoom", "Lamplighter", "Moth", "PHASES", "Pendulum", "Phase", "Pillar"]
