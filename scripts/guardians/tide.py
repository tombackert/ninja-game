"""The Tidebound, guardian of the sea: a crab with a drowned captain's face, and the tide obeys her.

Her hall lies under the tide line. At low water the fight is on the floor, among three
rafts that lie there. When she drums, the sea comes in: the rafts float, the ninja stands
on them or swims, and she hunts from below.

    snap     the great claw drawn back, then shut, far ahead
    bubbles  a string of them drifts through the hall, some low, some high
    climb    up the wall and along the roof, then down on the ninja. She lands on
             her back: that is the opening
    tide     the water rises. Her crest shows where she is; where it boils she breaks
             through. Then the sea runs out from under her: open
    cast     (from the second phase) the captain's anchor, to where the ninja stands;
             she hauls herself after it along the floor
    ride     (last phase) she comes on a wave, too high to jump: dash through its foot.
             It breaks at the wall, and she with it

Six hits, two to a phase. In the water, on the roof, on the chain and on the wave she
is out of reach: who dashes through her then leaves a log.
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
    reach: int  # the claw is drawn back
    snaps: int
    bubbles: int
    stalk: int  # she follows the ninja along the roof
    drops: int
    tipped: int
    wave: float
    strikes: int  # out of the water
    follow: int  # her crest follows the ninja, then the water boils
    boil: int
    stranded: int
    swing: int = 0
    casts: int = 0
    haul: float = 0.0
    draw: int = 0  # the water runs back before her wave
    ride: float = 0.0


PHASES = (
    Phase(("snap", "bubbles", "climb", "tide"),
          38, 40, 1, 4, 84, 1, 170, 1.5, 2, 48, 44, 150),
    Phase(("snap", "bubbles", "climb", "tide", "cast"),
          32, 36, 2, 5, 74, 1, 160, 1.55, 3, 44, 40, 140, 50, 1, 3.4),
    Phase(("snap", "bubbles", "climb", "tide", "cast", "ride"),
          26, 32, 2, 6, 64, 2, 150, 1.65, 3, 40, 36, 130, 44, 1, 3.8, 56, 2.4),
)  # fmt: skip

RAFTS = (60, 160, 260)  # px from the hall's left to the middle of each
RAFT_W, AFLOAT, AGROUND = 48, 5, 10  # how wide; its deck over the water, and over the floor
DUNKED = 66  # frames a raft is under after she came up through it
HIGH_TIDE = 30  # px
RISES, FALLS = 0.5, 0.75  # px a frame
DRUM = 76  # frames she calls the tide
DIVE = 22
CREST = 1.7  # how fast she follows under water
RISE, RISE_UP = 42, 60  # frames and px out of the water
RISE_W = 15  # half as wide as her claws
SPOUT = 20  # frames the water stands under her
LUNGE, LUNGE_TO = 12, 78  # frames and px of a snap
REACH_X = (14, 48)  # px ahead of her that the shut claw hurts
NEXT_SNAP = 24
RECOVER, SNAPPED = 46, 40
BLOW_EVERY = 15
BUBBLE_R, BUBBLE_SPEED, BUBBLE_LIFE = 8, 1.35, 250
LANES = (10, 46, 24, 58, 12, 44)  # px over the floor where each of a string drifts
SCUTTLE, UP = 3.0, 26  # px a frame to the wall; frames up it
ROOF = 30  # px below the roof to her feet, as she hangs
CRAWL = 1.9
LET_GO, FALLING, FALL_AGAIN = 20, 18, 26
SURGE = 12  # frames after her fall until the waves run
CAST, TAUT = 26, 16  # the anchor flies, then the chain is taut
NEAR = 76  # px: closer than this she casts beyond the ninja
SWELL = 30  # px over the floor she stands on her wave
SWELL_W = 24  # half as wide as it hurts
WASHED = 104
FOAMS = ((72, 176, 186), (140, 216, 212), (214, 246, 236), (255, 255, 255))
GLOWS = ((196, 72, 80), (244, 132, 96), (255, 206, 150), (255, 246, 224))


class Strand(Hall):
    """A junk keel up over a stone arch, and the bay behind it: shells for lanterns.
    For the last third the sun goes down."""

    PICTURE = "tide_hall"
    LAMP = "conch"
    LAMPS = (22, 50, 84, 236, 270, 298)
    LAMP_Y = 1
    LIGHT = {WARM: (255, 206, 130), GHOST: (255, 110, 96)}
    WINDOW = (98, 4, 124, 112)
    VIEW = (
        Layer("sky", 0.03),
        Layer("far", 0.08),
        Layer("gulls", 0.1, 0.1),
        Layer("ships", 0.14, 0.03),
        Layer("sea", 0.2),
        Layer("wave", 0.32, 0.22),
        Layer("nets", 0.46, sway=2.0),
    )
    TURNS = True
    SUN = (160, 52, 54)

    def lights(self, tick: int) -> list[tuple]:
        out = super().lights(tick)
        x, y, r = self.SUN
        color = tuple(round(a + (b - a) * self.red) for a, b in zip((220, 246, 226), (255, 150, 80)))
        out.append((self.x + x, self.y + y, r * 2.6, color, 0.95, 0.14))
        return out


class Raft(MovingPlatform):
    """Planks on two casks: on the floor, or on the water."""

    def __init__(self, x: int, floor: int):
        self.deck = float(floor - AGROUND)  # where its planks are
        super().__init__({"pos": (0, 0), "dx": 0, "dy": 0, "width": RAFT_W // 16})
        self.floor = floor
        self.x0 = self.ix = self.rect.x = self.min_x = x - RAFT_W // 2
        self.y0 = self.iy = self.rect.y = floor - AGROUND
        self.max_x, self.min_y, self.max_y = self.rect.right, floor - HIGH_TIDE - 20, floor
        self.under = 0  # frames until it comes up again

    def float_on(self, level: float, tick: int) -> None:
        """Where it will be at the next tick (HazardSystem moves it, and who stands on it)."""
        self.under = max(0, self.under - 1)
        to = self.floor - max(AGROUND, level + AFLOAT)
        if level > 12:
            to += math.sin(tick * 0.05 + self.x0)
        if self.under:
            to = self.floor - AGROUND / 2
        self.deck += max(-1.5, min(2.5, to - self.deck))

    def pos_at(self, tick: int) -> tuple[int, int]:
        return self.x0, round(self.deck)


class Bubble:
    """Drifts through the hall at the height of its lane."""

    def __init__(self, x: float, y: float, side: int, lane: int):
        self.x, self.y, self.side, self.lane = x, y, side, lane
        self.age = 0
        self.burst = 0

    def rect(self) -> pygame.Rect:
        r = BUBBLE_R - 2
        return pygame.Rect(round(self.x) - r, round(self.y) - r, 2 * r, 2 * r)

    def update(self, arena: pygame.Rect, level: float) -> bool:
        if self.burst:
            self.burst += 1
            return self.burst > 7
        self.age += 1
        self.x += self.side * BUBBLE_SPEED * min(1.0, 0.5 + self.age / 40)
        to = arena.bottom - max(self.lane + 4 * math.sin(self.age * 0.06), level + BUBBLE_R)
        self.y += (to - self.y) * 0.06
        if self.age > BUBBLE_LIFE or not arena.left + BUBBLE_R < self.x < arena.right - BUBBLE_R:
            self.burst = 1
        return False


class Anchor:
    """In the air, then in the floor."""

    def __init__(self, x: float, y: float, to: float, floor: int):
        self.x0, self.y0, self.to, self.floor = x, y, to, floor
        self.x, self.y = x, y
        self.age = 0

    @property
    def flying(self) -> bool:
        return self.age < CAST

    def rect(self) -> pygame.Rect:
        if self.flying:
            return pygame.Rect(round(self.x) - 9, round(self.y) - 9, 18, 18)
        return pygame.Rect(round(self.x) - 12, self.floor - 30, 24, 30)

    def update(self) -> bool:
        """One tick; True in which it hits the floor."""
        self.age += 1
        k = min(1.0, self.age / CAST)
        self.x = self.x0 + (self.to - self.x0) * k
        self.y = self.y0 + (self.floor - 14 - self.y0) * k - 46 * 4 * k * (1 - k)
        return self.age == CAST


class Tidebound(Guardian):
    x: float
    y: float
    slow: int
    grace: int
    waves: List[Shockwave]
    KIND = "tide_warden"
    SIZE = (40, 30)
    HITS = 6
    HITS_PER_PHASE = 2
    PHASES = PHASES
    MOVES = ("snap", "bubbles", "climb", "tide", "cast", "ride")
    OPENERS = frozenset(("climb", "tide"))
    HARMLESS = HARMLESS | {"tipped", "washed", "call", "dive", "under", "ebb", "wall", "roof", "let_go", "draw"}
    AWAY = frozenset(("dive", "under", "wall", "roof", "let_go"))  # nobody reaches her
    ARMORED = frozenset(("haul", "ride"))
    UNHURT = UNHURT | AWAY | ARMORED
    HALL = Strand
    GATE = "tide_gate"
    BROW = (3, 32)
    TALKS = ("tide_warden_before", "tide_warden_after")
    SUN = ((16, 54, 84), (240, 128, 92), (255, 220, 164))
    LOOKS = ("tide_warden", "tide_warden_rage", "tide_warden_free")
    POSES = ("guard", "idle", "reach", "snap", "blow", "call", "swing", "cast", "haul", "climb", "drop", "tipped",
             "rise", "ride", "dizzy", "hurt", "roar", "defeat", "bow")  # fmt: skip
    EFFECTS = ("marker", "log", "surge", "surge_rage", "daze", "raft", "chain_iron", "hook", "bubble", "bubble_rage",
               "breaker", "breaker_rage", "spout", "spout_rage", "boil", "boil_rage", "surface",
               "surface_rage")  # fmt: skip
    SOUNDS = ("boss_roar", "boss_leap", "boss_slam", "boss_charge", "boss_hurt", "boss_defeat", "gate", "taiko", "bell",
              "blade", "smoke", "land", "stomp", "throw", "splash")  # fmt: skip
    face_active, face_after = "tide_warden", "tide_warden_free"
    title_signs = ("tide", "ward")

    def __init__(self, game, spec: dict, brain=None):
        super().__init__(game, spec, brain)
        self.rafts = [Raft(self.arena.left + x, self.floor) for x in RAFTS]
        game.hazards.hang(self.rafts)
        self.level = 0.0  # px the water stands over the floor
        self.high = False  # the tide comes in
        self.bubbles: List[Bubble] = []
        self.anchor: Optional[Anchor] = None
        self.spout = (0.0, 99)  # where she broke through, and how long ago
        self.target = 0.0  # where she comes down
        self._flood()

    def sights(self, side: int) -> list:
        """How high the water stands, whether the ninja is on a raft, and whether they swim."""
        p = self.game.player
        r = p.rect()
        on = any(
            f.rect.left < r.right and r.left < f.rect.right and abs(r.bottom - f.rect.top) <= 2 for f in self.rafts
        )
        return [self.level / HIGH_TIDE, float(on), float(p.water is not None)]

    # --- the water ---------------------------------------------------------------
    def _flood(self) -> None:
        """What is under water (PhysicsEntity.water_flow)."""
        deep = round(self.level)
        a = self.arena
        self.game.tilemap.flood = pygame.Rect(a.left - 32, self.floor - deep, a.w + 64, deep) if deep > 8 else None

    def _tide(self) -> None:
        before = self.level
        if self.high:
            self.level = min(float(HIGH_TIDE), self.level + RISES)
        else:
            self.level = max(0.0, self.level - FALLS)
        for raft in self.rafts:
            raft.float_on(self.level, self.tick)
        if self.level != before or self.level:
            self._flood()

    @property
    def surface(self) -> float:
        return self.floor - self.level

    def _colors(self) -> tuple:
        return GLOWS if self.raging else FOAMS

    def _spray(self, x: float, y: float, count: int, force: float = 1.0) -> None:
        chips = []
        for _ in range(count):
            velocity = (_rand.uniform(-1.8, 1.8) * force, _rand.uniform(-3.6, -0.6) * force)
            color, size = _rand.choice(self._colors()[1:]), _rand.choice((1, 1, 2, 2))
            chips.append(dust.Debris((x + _rand.uniform(-9, 9), y), velocity, color, size, _rand.randint(20, 42)))
        self._scatter(chips)

    def update(self, players) -> None:
        if not self.game.dead and self.state not in ("wait", "gone"):
            self._tide()
            self.bubbles = [b for b in self.bubbles if not b.update(self.arena, self.level)]
            if self.anchor is not None and self.anchor.update():
                self._sound("boss_slam", 0.8)
                self._shake(12)
                dust.landing(self.game, (self.anchor.x, self.floor), 1.0)
        self.spout = (self.spout[0], self.spout[1] + 1)
        super().update(players)

    def _blow(self, x: float, volume: float = 1.0) -> None:
        """She meets the floor at `x`."""
        self._sound("boss_slam", volume)
        self._shake(16)
        self.hall.shake()
        self._spray(x, self.floor - 2, 12)
        for dx in (-10, 10):
            dust.landing(self.game, (x + dx, self.floor), 1.0)

    @property
    def side(self) -> int:
        return -1 if self.flip else 1

    def _open(self, state: str) -> None:
        spot = min(max(self.x, self.arena.left + 26), self.arena.right - 26)
        emit_popup(self.game, "NOW!", (spot, self.floor - 56), GOLD, life=BIG_LIFE)
        self._enter(state)

    def _recover(self, player, phase) -> None:
        if self.t >= (SNAPPED if self.attack == "snap" else RECOVER):
            self._enter("rest")

    # --- snap ----------------------------------------------------------------------
    def _start_snap(self, player, phase) -> None:
        self.again = phase.snaps - 1
        self._enter("reach")

    def _reach(self, player, phase) -> None:
        first = self.again == phase.snaps - 1
        warn = phase.reach if first else NEXT_SNAP
        if self.t < warn - 10:
            self._face(player)
        if self.t == warn - 10:
            self._sound("land", 0.8)
        if self.t >= warn:
            self._sound("boss_charge", 0.7)
            dust.dash_kick(self.game, (self.x, self.floor), -self.side)
            self.jump = (self.x, self._bounds(self.x + self.side * LUNGE_TO), LUNGE, 0.0)
            self._enter("snap")

    def _snap(self, player, phase) -> None:
        x0, x1, frames, _ = self.jump
        k = min(1.0, (self.t + 1) / frames)
        self.x = x0 + (x1 - x0) * (1 - (1 - k) ** 2)
        if self.t == frames - 4:
            self._sound("blade", 0.7)
        if self.t < frames + 6:
            return
        if self.again:
            self.again -= 1
            self._enter("reach")
        else:
            self._enter("recover")

    def claw(self) -> pygame.Rect:
        near, far = REACH_X
        left = self.x + near if self.side > 0 else self.x - far
        return pygame.Rect(round(left), self.floor - 28, far - near, 22)

    # --- bubbles ----------------------------------------------------------------------
    def _start_bubbles(self, player, phase) -> None:
        if abs(player.rect().centerx - self.x) < 90:
            self._hop_away(player, "blowing")
        else:
            self._enter("blowing")

    def _blowing(self, player, phase) -> None:
        if self.t < 20:
            self._face(player)
            return
        n, rest = divmod(self.t - 24, BLOW_EVERY)
        if rest == 0 and 0 <= n < phase.bubbles:
            self._sound("splash", 0.35)
            lane = LANES[(n + self.step) % len(LANES)]
            self.bubbles.append(Bubble(self.x + self.side * 16, self.floor - 20, self.side, lane))
        if n >= phase.bubbles:
            self._enter("recover")

    # --- climb ---------------------------------------------------------------------------
    def _start_climb(self, player, phase) -> None:
        self.again = phase.drops - 1
        self.flip = self.x < self.arena.centerx
        self._enter("scuttle")

    def _scuttle(self, player, phase) -> None:
        to = self.x + self.side * SCUTTLE
        self.x = self._bounds(to)
        if self.t % 7 == 0:
            dust.dash_kick(self.game, (self.x - self.side * 12, self.floor), -self.side)
        if self.x != to:
            self._sound("boss_leap", 0.7)
            self._enter("wall")

    def _wall(self, player, phase) -> None:
        k = min(1.0, (self.t + 1) / UP)
        self.y = self.floor - (self.arena.h - ROOF) * k
        if self.t % 6 == 0:
            self._sound("land", 0.6)
        if k >= 1:
            self._enter("roof")

    def _roof(self, player, phase) -> None:
        gap = player.rect().centerx - self.x
        self.flip = gap < 0
        self.x = self._bounds(self.x + max(-CRAWL, min(CRAWL, gap)))
        self.target = self.x
        if self.t % 9 == 0:
            self._sound("land", 0.45)
            self._spray(self.x, self.arena.top + 34, 2, 0.3)
        stalk = phase.stalk if self.again == phase.drops - 1 else phase.stalk * 2 // 3
        if self.t >= stalk and (abs(gap) < 30 or self.t >= 2 * stalk):
            self._sound("boss_leap", 0.6)
            self._enter("let_go")

    def _let_go(self, player, phase) -> None:
        if self.t >= LET_GO:
            self._enter("plunge")

    def _plunge(self, player, phase) -> None:
        k = min(1.0, (self.t + 1) / FALLING)
        self.y = self.floor - (self.arena.h - ROOF) * (1 - k * k)
        if k < 1:
            return
        self._blow(self.x)
        if self.again:
            self.again -= 1
            self._enter("leap_up")
        else:
            self.game.hitstop = max(5, self.game.hitstop)
            self._open("tipped")

    def _surge(self, phase) -> None:
        """What her fall sets going, a moment later."""
        if self.t == SURGE:
            self._sound("splash", 0.6)
            for side in (-1, 1):
                self.waves.append(Shockwave(self.x + side * 24, self.floor, side, phase.wave))

    def _leap_up(self, player, phase) -> None:
        """Back to the roof at once."""
        self._surge(phase)
        k = min(1.0, max(0, self.t - FALL_AGAIN) / 16)
        if self.t == FALL_AGAIN:
            self._sound("boss_leap")
        self.y = self.floor - (self.arena.h - ROOF) * (1 - (1 - k) ** 2)
        if k >= 1:
            self._enter("roof")

    def _tipped(self, player, phase) -> None:
        if self.attack == "climb":
            self._surge(phase)
        if self.t % 30 == 12:
            self._sound("land", 0.5)
        if self.t >= (phase.tipped if self.attack == "climb" else phase.stranded):
            self._enter("rest")

    # --- tide --------------------------------------------------------------------------------
    def _start_tide(self, player, phase) -> None:
        self.again = phase.strikes
        self._enter("call")

    def _call(self, player, phase) -> None:
        if self.t % 19 == 0:
            self._sound("taiko")
            self._shake(6)
        if self.t == 12:
            self.high = True
            self._sound("splash", 0.7)
        if self.t >= DRUM:
            self._sound("splash")
            self._spray(self.x, self.surface, 14)
            self._enter("dive")

    def _dive(self, player, phase) -> None:
        if self.t >= DIVE:
            self._enter("under")

    def _under(self, player, phase) -> None:
        if self.t < phase.follow:
            gap = player.rect().centerx - self.x
            self.flip = gap < 0
            self.x = self._bounds(self.x + max(-CREST, min(CREST, gap)))
            self.target = self.x
        elif self.t == phase.follow:
            self._sound("splash", 0.5)
        if self.t >= phase.follow + phase.boil:
            self._sound("splash")
            self._sound("boss_leap")
            self._shake(12)
            self._spray(self.x, self.surface, 20, 1.2)
            self.spout = (self.x, 0)
            for raft in self.rafts:
                if abs(raft.rect.centerx - self.x) < RAFT_W // 2 + 8:
                    raft.under = DUNKED
            self._enter("rise")

    def _rise(self, player, phase) -> None:
        k = min(1.0, (self.t + 1) / RISE)
        self.y = self.floor - RISE_UP * math.sin(k * math.pi) ** 0.7
        if self.t == 8:
            self._sound("blade", 0.6)
        if k < 1:
            return
        self.y = float(self.floor)
        self._sound("splash", 0.7)
        self._spray(self.x, self.surface, 10)
        self.again -= 1
        if self.again > 0:
            self._enter("under")
        else:
            self.high = False
            self._enter("ebb")

    def _ebb(self, player, phase) -> None:
        """The sea runs out from under her."""
        if self.level <= 4:
            self._sound("boss_hurt", 0.6)
            self._open("tipped")

    def claws(self) -> pygame.Rect:
        """Over her as she breaks through, and for as long as it stands the water under her: the floor is no shelter."""
        top = round(self.y) - 54
        down = self.floor if self.t < SPOUT else top + 30
        return pygame.Rect(round(self.x) - RISE_W, top, 2 * RISE_W, down - top)

    # --- cast -----------------------------------------------------------------------------------
    def _start_cast(self, player, phase) -> None:
        self.again = phase.casts - 1
        self._enter("swing")

    def _swing(self, player, phase) -> None:
        if self.t < phase.swing - 8:
            self._face(player)
            x = player.rect().centerx
            if abs(x - self.x) < NEAR:
                x = self.x + self.side * NEAR
            self.target = min(max(x, self.arena.left + 16), self.arena.right - 16)
        if self.t % 13 == 3:
            self._sound("throw", 0.7)
        if self.t >= phase.swing:
            self._sound("throw")
            self.anchor = Anchor(self.x + self.side * 24, self.floor - 50, self.target, self.floor)
            self._enter("cast")

    def _cast(self, player, phase) -> None:
        if self.t >= CAST + TAUT:
            self.dodged = False
            self._sound("boss_charge")
            self._enter("haul")

    def _haul(self, player, phase) -> None:
        to = self.target - self.side * 18
        step = phase.haul * min(1.0, 0.5 + self.t / 16)
        if self.t % 6 == 0:
            dust.dash_kick(self.game, (self.x - self.side * 14, self.floor), -self.side)
        if abs(to - self.x) > step:
            self.x = self._bounds(self.x + step * (1 if to > self.x else -1))
            if self.t < 120:
                return
        self._blow(self.x, 0.7)
        self.anchor = None
        if self.again:
            self.again -= 1
            self._enter("swing")
        else:
            self._enter("washed")

    # --- ride --------------------------------------------------------------------------------------
    def _start_ride(self, player, phase) -> None:
        left = player.rect().centerx > self.arena.centerx
        if abs(self.x - self._bounds(self.arena.left if left else self.arena.right)) > 30:
            self._hop_away(player, "draw")
        else:
            self._enter("draw")

    def _draw(self, player, phase) -> None:
        self.flip = self.x > self.arena.centerx
        if self.t % 16 == 2:
            self._sound("taiko", 0.8)
        if self.t >= phase.draw:
            self.dodged = False
            self._sound("boss_roar", 0.6)
            self._sound("splash")
            self._enter("ride")

    def _ride(self, player, phase) -> None:
        self.y = self.floor - SWELL * min(1.0, (self.t + 1) / 14)
        to = self.x + self.side * phase.ride * min(1.0, 0.3 + self.t / 30)
        self.x = self._bounds(to)
        if self.t % 4 == 0:
            self._spray(self.x + self.side * 20, self.floor - 20, 2, 0.6)
        if self.x == to:
            return
        self.y = float(self.floor)
        self._sound("splash")
        self._spray(self.x + self.side * 10, self.floor - 20, 26, 1.3)
        self._blow(self.x)
        self._enter("washed")

    def breaker(self) -> pygame.Rect:
        return pygame.Rect(round(self.x) - SWELL_W, self.floor - 36, 2 * SWELL_W, 36)

    def _washed(self, player, phase) -> None:
        if self.t >= (WASHED if self.attack == "ride" else WASHED * 2 // 3):
            self._enter("rest")

    # --- hits ----------------------------------------------------------------------------------------------
    def strike(self) -> bool:
        if not super().strike():
            return False
        # A blow that lands takes the sea from her
        self.waves.clear()
        for b in self.bubbles:
            b.burst = max(1, b.burst)
        self.anchor = None
        self.high = False
        return True

    def _hurt(self, player, phase) -> None:
        super()._hurt(player, phase)
        if self.state == "roar":
            self.hall.turning = self.raging

    def _touch(self, player) -> None:
        r, me = player.rect(), self.rect()
        dashing = abs(player.dashing) >= DASH_MIN_ACTIVE_ABS
        for b in self.bubbles:
            if not b.burst and r.colliderect(b.rect()):
                b.burst = 1
                self._sound("splash", 0.4)
                if not dashing:
                    player.take_hit("bubble", b.x)
        if self.state in self.AWAY:
            return
        if r.colliderect(me):
            feet = self._feet.get(id(player), r.bottom)
            above = feet <= self._head + STOMP_MARGIN and player.velocity[1] > 0
            if self.state in self.ARMORED:
                if dashing:
                    self._substitute(player)
                elif above and self.state == "haul":  # her shell carries
                    self._bounce(player)
                elif not self.grace:
                    player.take_hit(self.KIND, me.centerx)
            elif dashing or player.star_timer > 0:
                self.strike()
            elif above:
                self.strike()
                self._bounce(player)
            elif not self.grace:
                player.take_hit(self.KIND, me.centerx)
        if dashing:
            if self.state == "ride" and r.colliderect(self.breaker()):
                self._substitute(player)
            return
        if self.state == "snap" and 2 <= self.t < LUNGE + 3 and r.colliderect(self.claw()):
            player.take_hit("claw", self.x)
        if self.state == "rise" and 2 <= self.t < RISE - 8 and r.colliderect(self.claws()):
            player.take_hit("claw", self.x)
        if self.state == "ride" and self.t > 8 and r.colliderect(self.breaker()):
            player.take_hit("breaker", self.x)
        a = self.anchor
        if a is not None and a.age < CAST + 4 and r.colliderect(a.rect()):
            player.take_hit("anchor", a.x)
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
        if s == "snap":
            return "snap", 0 if t < LUNGE - 4 else 1
        if s == "recover":
            return ("snap", 1) if self.attack == "snap" and t < 24 else ("idle", t // 9)
        if s == "rise":
            return "rise", 0 if t < 8 else 1
        if s in ("let_go", "plunge"):
            return "drop", 0
        if s == "leap_up":
            return ("idle", 0) if t < FALL_AGAIN else ("drop", 0)
        speed = {"rest": 9, "reach": 5, "blowing": 8, "call": 9, "swing": 4, "haul": 3, "scuttle": 4, "wall": 4,
                 "roof": 5,
                 "tipped": 7, "washed": 10, "ride": 5, "roar": 5, "defeat": 14, "under": 24, "draw": 7}  # fmt: skip
        name = {"rest": "idle", "blowing": "blow", "hop": "drop", "scuttle": "climb", "wall": "climb", "roof": "climb",
                "dive": "guard", "under": "guard", "ebb": "dizzy", "washed": "dizzy", "draw": "call"}.get(s,
                                        s)  # fmt: skip
        return name, t // speed.get(s, 8)

    def _look(self) -> str:
        if self.state == "gone":
            return "tide_warden_free"
        return "tide_warden_rage" if self.raging and self.fighting else "tide_warden"

    def _sprite(self) -> tuple[pygame.Surface, tuple]:
        pose, frame = self._pose()
        images = self.game.assets[f"boss/{self._look()}/{pose}"]
        img = images[max(0, frame) % len(images)]
        if self.flip:
            img = flip_x(img)
        w, h = img.get_size()
        x, y = round(self.x) - w // 2, round(self.y) - h
        if self.state == "wall":  # her feet on the wall
            right = self.x > self.arena.centerx
            img = _turned(img, 1 if right else 3)
            x = self.arena.right - h if right else self.arena.left
            y = round(self.y) - 15 - w // 2
        elif self.state in ("roof", "let_go"):
            img = _turned(img, 2)
            y = self.arena.top
        if self.state in ("let_go", "draw") or (self.state == "reach" and self.t > 8):
            x += self.tick // 2 % 2
        return img, (x, y)

    def lights(self) -> list:
        if self.finishing:
            return [(*self.arena.center, 900, (255, 255, 255), 1.0, 0.0)]
        out = self.hall.lights(self.tick)
        color = self._colors()[1]
        out += [(b.x, b.y, 22, color, 0.5, 0.16) for b in self.bubbles if not b.burst]
        out += [(w.x, self.floor - 8, 40, color, 0.6, 0.2) for w in self.waves]
        if self.level > 2:
            for dx in (60, 160, 260):
                out.append((self.arena.left + dx, self.surface, 84, color, 0.6 * self.level / HIGH_TIDE, 0.05))
        if self.state != "wait":
            out.append((self.x, self.y - 20, 76, (255, 232, 210), 0.6, 0.0))  # she never melts into the dark
        return out

    def _effect(self, name: str) -> list:
        return self.game.assets[f"boss/{name}{'_rage' if self.raging else ''}"]

    def _render_marks(self, surf, offset) -> None:
        """Where she or the anchor comes down."""
        where = None
        if self.state in ("let_go", "plunge") or (self.state == "roof" and self.tick // 6 % 2):
            where = self.target
        elif self.state == "swing" or (self.anchor is not None and self.anchor.flying):
            where = self.target
        if where is not None:
            mark = self.game.assets["boss/marker"][self.t // 4 % 2]
            surf.blit(
                mark, (round(where) - mark.get_width() // 2 - offset[0], self.floor - mark.get_height() + 4 - offset[1])
            )

    def _render_anchor(self, surf, offset) -> None:
        a = self.anchor
        if a is None:
            return
        link = self.game.assets["boss/chain_iron"][0]
        x0, y0 = self.x + self.side * 30, self.y - 20
        ring = (a.x, a.y - 16)
        long = math.hypot(ring[0] - x0, ring[1] - y0)
        count = max(1, int(long // 11))
        slack = 14 * max(0.0, 1 - a.age / (CAST + 6))
        for k in range(count):
            u = (k + 0.5) / count
            x, y = x0 + (ring[0] - x0) * u, y0 + (ring[1] - y0) * u + slack * 4 * u * (1 - u)
            surf.blit(link, (round(x) - 6 - offset[0], round(y) - 3 - offset[1]))
        images = self.game.assets["boss/hook"]
        img = images[a.age // 3 % 8 if a.flying else 0]
        surf.blit(img, (round(a.x) - 24 - offset[0], round(a.y) - 24 - offset[1] + (0 if a.flying else 4)))

    def _render_breaker(self, surf, offset) -> None:
        images = self._effect("breaker")
        img = images[self.tick // 4 % len(images)]
        if self.flip:
            img = flip_x(img)
        rise = img.get_height()
        if self.state == "draw":  # it gathers behind her
            rise = rise * max(0, self.t - 18) // (2 * self.PHASES[self.phase - 1].draw)
        elif self.t < 14:
            rise = rise * (self.t + 14) // 28
        x = round(self.x) - img.get_width() // 2 - self.side * 12
        surf.blit(img, (x - offset[0], self.floor - rise - offset[1]), (0, 0, img.get_width(), rise))

    def render(self, surf, offset=(0, 0)) -> None:
        for coin, _, vy, bounces in self.coins:
            if vy < 0 and bounces == 3:
                coin.render(surf, offset)
        assets = self.game.assets
        raft = assets["boss/raft"][0]
        for f in self.rafts:
            surf.blit(raft, (f.rect.centerx - raft.get_width() // 2 - offset[0], f.rect.top - 2 - offset[1]))
        self._render_marks(surf, offset)
        x, age = self.spout
        if age < 20:
            img = self._effect("spout")[age // 5]
            surf.blit(
                img,
                (round(x) - img.get_width() // 2 - offset[0], round(self.surface) - img.get_height() + 4 - offset[1]),
            )
        img, (x, y) = self._sprite()
        if self.flash:
            img = white_silhouette(img)
        if not (self.blinking and self.t // 4 % 2):
            surf.blit(img, (x - offset[0], y - offset[1]))
        if self.state in ("ride", "draw"):
            self._render_breaker(surf, offset)
        self._render_anchor(surf, offset)
        if self.state in ("tipped", "washed"):
            star = assets["boss/daze"][self.tick // 6 % 2]
            for k in range(3):
                a = self.tick * 0.09 + k * math.tau / 3
                sx = self.x + math.cos(a) * 16 - star.get_width() / 2
                surf.blit(star, (round(sx - offset[0]), round(self.y - 54 + math.sin(a) * 4 - offset[1])))
        images = self._effect("bubble")
        for b in self.bubbles:
            img = images[3 if b.burst else (self.tick // 9 + b.lane) % 3]
            surf.blit(img, (round(b.x) - 10 - offset[0], round(b.y) - 10 - offset[1]))
        if self.log is not None and (self.log[4] < 54 or self.log[4] % 2):
            turned = _turned(assets["boss/log"][0], self.log[4] // 7 % 4 if self.log[4] < 40 else 1)
            at = (round(self.log[0]) - turned.get_width() // 2, round(self.log[1]) - turned.get_height())
            surf.blit(turned, (at[0] - offset[0], at[1] - offset[1]))
        crests = self._effect("surge")
        for wave in self.waves:
            crest = crests[wave.age // 4 % len(crests)]
            if wave.direction < 0:
                crest = flip_x(crest)
            at = (round(wave.x) - crest.get_width() // 2 - offset[0], self.floor - crest.get_height() - offset[1])
            surf.blit(crest, at)

    def render_over(self, surf, offset=(0, 0)) -> None:
        """The water lies over everybody who is in it."""
        if self.level >= 1:
            a, deep = self.arena, round(self.level)
            left, top = a.left - offset[0], self.floor - deep - offset[1]
            body = _water(a.w, self.raging)
            surf.blit(body, (left, top), (0, 0, a.w, deep))
            images = self._effect("surface")
            crest = images[self.tick // 6 % len(images)]
            wide = crest.get_width()
            for x in range(0, a.w, wide):
                surf.blit(crest, (left + x, top - 3), (0, 0, min(wide, a.w - x), crest.get_height()))
            if self.state == "under":
                boiling = self.t >= self.PHASES[self.phase - 1].follow
                if boiling or self.tick // 8 % 2:
                    images = self._effect("boil")
                    img = images[self.tick // (3 if boiling else 7) % len(images)]
                    part = img.get_width() if boiling else img.get_width() // 2
                    at = (round(self.x) - part // 2 - offset[0], top - img.get_height() + 4)
                    surf.blit(img, at, ((img.get_width() - part) // 2, 0, part, img.get_height()))
        super().render_over(surf, offset)


_WATERS: dict = {}


def _water(wide: int, red: bool) -> pygame.Surface:
    """A body of water, clear at the top and deeper below."""
    if (wide, red) not in _WATERS:
        img = pygame.Surface((wide, HIGH_TIDE + 2), pygame.SRCALPHA)
        light, deep = ((214, 96, 84), (92, 26, 74)) if red else ((70, 172, 184), (16, 78, 116))
        for y in range(HIGH_TIDE + 2):
            k = (y // 3 * 3) / HIGH_TIDE
            color = tuple(round(a + (b - a) * k) for a, b in zip(light, deep))
            img.fill((*color, round(96 + 70 * k)), (0, y, wide, 1))
        _WATERS[wide, red] = img
    return _WATERS[wide, red]


__all__ = ["Anchor", "Bubble", "PHASES", "Phase", "RAFTS", "Raft", "Strand", "Tidebound"]
