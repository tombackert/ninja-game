"""The Stone King, guardian of the desert: too large for his own throne hall.

He sits behind it and looks in. The ninja fights his hands; his head is out of reach
until one of them is stuck in the floor. Then the stones of that arm stand still, and
they are steps: up to his shoulder, and at his crown.

    slam     a fist follows the ninja, stops, falls, and is stuck: the way up is open
    sweep    a hand wipes the floor from wall to wall, later there and back
    crown    he throws his crown: it rolls along the floor, later it flies back higher
    sand     the floor runs toward a hand that lies open in it, dunes run with it. It
             closes on nothing and is stuck
    clap     (from the second phase) both hands come together where the ninja stood
    storm    (last phase) fist after fist, left and right. The last one is stuck

Six hits, two to a phase.
"""

from __future__ import annotations

import math
import random as _rand
from dataclasses import dataclass
from typing import Iterator, List, Optional

import pygame

from scripts import dust, gpu_renderer
from scripts.boss import HOP, UNHURT, WAKE, Shockwave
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
    follow: int  # a fist hangs over the ninja
    fists: int  # how many fall, one after the other
    stuck: int
    wave: float  # from a fist that is not stuck
    wind: int  # before a hand wipes
    wipes: int
    wipe: float
    roll: float  # the crown
    lanes: tuple  # px over the floor, one for each crossing
    flow: float  # the floor carries the ninja
    flows: int
    dunes: int  # frames from one to the next
    clap: int = 0
    claps: int = 0
    blows: int = 0


PHASES = (
    Phase(("slam", "sweep", "crown", "sand"),
          32, 74, 1, 230, 1.4, 48, 1, 2.3, 2.2, (11,), 0.42, 150, 110),
    Phase(("slam", "sweep", "crown", "sand", "clap"),
          26, 62, 1, 220, 1.4, 42, 1, 2.7, 2.5, (11, 38), 0.48, 150, 100, 46, 1),
    Phase(("slam", "sweep", "crown", "sand", "clap", "storm"),
          20, 62, 2, 210, 1.4, 38, 2, 2.7, 2.7, (11, 38), 0.52, 150, 96, 42, 1, 3),
)  # fmt: skip

HEAD_UP, HEAD_BOWED = 120, 102  # px over the floor to the middle of his face
LEAN = 12  # how far it leans toward a stuck hand
SHOULDER, SHOULDER_UP = 56, 84  # px from his middle, and over the floor: there a ninja can stand
HOME = (90, 30)  # where a hand lies on the sill: px from the middle, and over the floor
HANG = 92  # a fist over the ninja
LOCK = 22  # it no longer follows
DROP = 9
LIFT = 24  # until the next one
CHASE = 2.3
SUNK = 6
STEPS = 3  # stones between a fist and his shoulder
STEP_W = (36, 28, 28, 28, 46)
FAR = 50  # frames more, when the way to the hand is as long as the hall
PULL = 28
WALL = 24  # px from a wall to the middle of a hand that waits there
TURN = 28  # a hand that wiped turns round
DOFF = 44  # he takes the crown off
TOSS, CATCH, SWITCH = 30, 30, 16
CROWN_AT = (0, 29)  # where it sits over the middle of his face
DIG = 54
DUNE_SPEED = 1.0  # over the floor that carries it
SPREAD = 40
CLAP = 30
MEET = 80  # px from a wall: closer to it the hands do not meet
BEAT = 42  # from one fist of the storm to the next
HOVER = 24
RECOVER = 30
SURGE = 12  # frames after a fist until the sand runs from it
FISTS = (36, 32)  # what a falling fist hurts
HANDS = ("fist", "grip", "blade", "trap", "shut", "hold")
TOPS = {"fist": 40, "shut": 27}


class Throne(Hall):
    """Lotus columns and two gilded guards, and the desert behind the king.
    For the last third a red storm stands before the sun."""

    PICTURE = "king_hall"
    LAMP = "oil_lamp"
    LAMPS = (20, 46, 76, 244, 274, 300)
    LAMP_Y = 1
    LIGHT = {WARM: (255, 190, 104), GHOST: (120, 190, 255)}
    WINDOW = (58, 4, 204, 108)
    VIEW = (
        Layer("sky", 0.03),
        Layer("far", 0.07),
        Layer("birds", 0.1, 0.12),
        Layer("city", 0.16),
        Layer("dunes", 0.28),
        Layer("beads", 0.5, sway=2.0),
    )
    TURNS = True
    SUN = (160, 44, 60)

    def lights(self, tick: int) -> list[tuple]:
        out = super().lights(tick)
        x, y, r = self.SUN
        color = tuple(round(a + (b - a) * self.red) for a, b in zip((255, 238, 200), (255, 140, 84)))
        out.append((self.x + x, self.y + y, r * 2.8, color, 1.0, 0.1))
        return out


class Step(MovingPlatform):
    """A stone of his arm. It is there, or it is not; it never carries anybody along."""

    def __init__(self, wide: int, arena: pygame.Rect):
        super().__init__({"pos": (0, 0), "dx": 0, "dy": 0, "width": 1})
        self.w_px = self.rect.w = wide
        self.x0, self.y0 = arena.left, arena.bottom + 64
        self.min_x, self.max_x = arena.left - 32, arena.right + 32
        self.min_y, self.max_y = arena.top, arena.bottom + 80
        self.sync(0)

    def put(self, x: float, top: float) -> None:
        self.x0, self.y0 = round(x) - self.w_px // 2, round(top)

    def sync(self, tick: int, prev_tick: int | None = None) -> tuple[int, int, int, int]:
        self.ix, self.iy = self.x0, self.y0
        self.rect.topleft = (self.ix, self.iy)
        self.last_dx = self.last_dy = 0
        self._tick = tick
        return self.ix, self.iy, 0, 0


class Hand:
    def __init__(self, side: int, home: tuple):
        self.side = side  # -1 his hand on the left of the picture
        self.home = home
        self.x, self.y = float(home[0]), float(home[1])  # the middle of its foot
        self.pose = "grip"
        self.ahead = -side  # which way a blade looks

    def glide(self, x: float, y: float, share: float = 0.16, limit: float = 9.0) -> None:
        for axis, to in (("x", x), ("y", y)):
            now = getattr(self, axis)
            setattr(self, axis, now + max(-limit, min(limit, (to - now) * share)))

    def rect(self, wide: int, high: int) -> pygame.Rect:
        return pygame.Rect(round(self.x) - wide // 2, round(self.y) - high, wide, high)


class Crown:
    """Thrown: down to a wall, across the hall once for each lane, and back onto his head."""

    def __init__(self, start: tuple, side: int, lanes: tuple, speed: float, arena: pygame.Rect):
        self.x, self.y = start
        self.start = start
        self.side = side  # the wall it goes to first
        self.lanes, self.speed = lanes, speed
        self.arena = arena
        self.leg = -1
        self.age = self.t = 0

    def wall(self, side: int) -> float:
        return self.arena.left + 20 if side < 0 else self.arena.right - 20

    def rect(self) -> pygame.Rect:
        return pygame.Rect(round(self.x) - 13, round(self.y) - 8, 26, 16)

    @property
    def rolling(self) -> bool:
        return 0 <= self.leg < len(self.lanes) and self.lanes[self.leg] < 20

    def _arc(self, to: tuple, frames: int, high: float) -> bool:
        (x0, y0), (x1, y1) = self.start, to
        k = min(1.0, self.t / frames)
        self.x, self.y = x0 + (x1 - x0) * k, y0 + (y1 - y0) * k - high * 4 * k * (1 - k)
        return k >= 1

    def update(self, head: tuple) -> str:
        """One tick; what happened in it: "", "floor", "wall" or "caught"."""
        self.age += 1
        self.t += 1
        floor = self.arena.bottom
        if self.leg < 0:
            if not self._arc((self.wall(self.side), floor - self.lanes[0]), TOSS, 16):
                return ""
            self.leg, self.t = 0, 0
            return "floor"
        if self.leg >= len(self.lanes):
            return "caught" if self._arc(head, CATCH, 20) else ""
        lane = floor - self.lanes[self.leg]
        if self.t <= SWITCH and self.leg:  # up, or down, to its next lane
            before = floor - self.lanes[self.leg - 1]
            self.y = before + (lane - before) * self.t / SWITCH
            return ""
        to = self.wall(-self.side)
        self.x += math.copysign(self.speed * min(1.0, 0.4 + (self.t - (SWITCH if self.leg else 0)) / 20), to - self.x)
        if abs(to - self.x) > self.speed:
            return ""
        self.side = -self.side
        self.leg, self.t = self.leg + 1, 0
        self.start = (self.x, self.y)
        return "wall"


class StoneKing(Guardian):
    x: float
    y: float
    waves: List[Shockwave]
    KIND = "king_warden"
    SIZE = (36, 36)
    HITS = 6
    HITS_PER_PHASE = 2
    PHASES = PHASES
    MOVES = ("slam", "sweep", "crown", "sand", "clap", "storm")
    OPENERS = frozenset(("slam", "sand", "storm"))
    OPEN_EVERY = 2  # the way up takes long enough
    UNHURT = UNHURT
    HALL = Throne
    GATE = "king_gate"
    BROW = (0, 32)
    TALKS = ("king_warden_before", "king_warden_after")
    SUN = ((92, 20, 40), (244, 150, 60), (255, 220, 130))
    LOOKS = ("king_warden", "king_warden_rage", "king_warden_free")
    POSES = ("guard", "idle", "strain", "roar", "aim", "hurt", "dizzy", "bow")
    FINISH_POSE = "whole"
    EFFECTS = ("king_warden/whole", "marker", "king_body", "king_hand", "king_arm", "king_crown", "king_mound", "dune",
               "dune_rage", "sand_stream", "sand_stream_rage")  # fmt: skip
    SOUNDS = ("boss_roar", "boss_leap", "boss_slam", "boss_charge", "boss_hurt", "boss_defeat", "gate", "taiko", "bell",
              "blade", "land", "throw")  # fmt: skip
    face_active, face_after = "king_warden", "king_warden_free"
    title_signs = ("king", "ward")

    def __init__(self, game, spec: dict, brain=None):
        super().__init__(game, spec, brain)
        self.middle = self.arena.centerx
        self.hands = tuple(Hand(side, (self.middle + side * HOME[0], self.floor - HOME[1])) for side in (-1, 1))
        self.steps = [Step(w, self.arena) for w in STEP_W]
        game.hazards.hang(self.steps)
        self.hand = self.hands[0]  # the one that acts
        self.held: Optional[Hand] = None  # the one that is stuck
        self.open = 0.0  # how far his head has come down
        self.crown: Optional[Crown] = None
        self.flow = 0.0  # px a tick that the floor carries whoever stands on it
        self.run = 0.0  # how far it has run
        self.meet = 0.0
        self.met = False  # his hands have come together in this clap
        self.clank = 0
        self._settle()
        self._let_loose()

    def sights(self, side: int) -> list:
        """How near the ninja is to a wall."""
        return [abs(self.game.player.rect().centerx - self.middle) / (self.arena.w / 2)]

    # --- his body ---------------------------------------------------------------------
    def rect(self) -> pygame.Rect:
        w, h = self.SIZE
        return pygame.Rect(round(self.x) - w // 2, round(self.y) - h, w, h)

    def _settle(self) -> None:
        """Where his head is: over his shoulders, or down by a stuck hand."""
        to = 1.0 if self.held is not None else 0.0
        self.open += max(-0.06, min(0.06, to - self.open))
        k = self.open * self.open * (3 - 2 * self.open)
        lean = LEAN * self.held.side if self.held is not None else 0
        if self.state not in ("wait", "intro", "gone", "defeat"):
            lean += (1 - k) * max(-6.0, min(6.0, (self.game.player.rect().centerx - self.middle) * 0.05))
        self.x += (self.middle + lean - self.x) * 0.12
        self.y = self.floor - HEAD_UP + (HEAD_UP - HEAD_BOWED) * k + self.SIZE[1] / 2

    def shoulder(self, hand: Hand) -> tuple[float, float]:
        return self.middle + hand.side * SHOULDER, self.floor - SHOULDER_UP

    def stones(self, hand: Hand) -> list[tuple[float, float]]:
        """The tops of the stones between `hand` and his shoulder; an arm that is not stretched bends outward."""
        x1, y1 = self.shoulder(hand)
        x0, y0 = hand.x, hand.y - TOPS.get(hand.pose, 36)
        bend = max(0.0, 34 - abs(x1 - x0) * 0.4) * hand.side
        out = []
        for k in range(1, STEPS + 1):
            u = k / (STEPS + 1)
            x = x0 + (x1 - x0) * u + bend * math.sin(u * math.pi)
            out.append((min(max(x, self.arena.left + 15), self.arena.right - 15), y0 + (y1 - y0) * u))
        return out

    def _hold(self, hand: Hand) -> None:
        """`hand` is stuck: his arm is a way up, and nothing else moves."""
        self.held = hand
        self.waves.clear()
        tops = [(hand.x, hand.y - TOPS[hand.pose] + 2), *self.stones(hand), self.shoulder(hand)]
        for step, (x, top) in zip(self.steps, tops):
            step.put(x, top)
        emit_popup(self.game, "NOW!", (hand.x, self.floor - 62), GOLD, life=BIG_LIFE)
        self._enter("stuck")

    def _let_loose(self) -> None:
        self.held = None
        for step in self.steps:
            step.put(self.middle, self.floor + 64)

    def _home(self, *hands: Hand) -> None:
        for hand in hands or self.hands:
            hand.pose = "grip"
            hand.glide(*hand.home)

    def _near(self, x: float) -> Hand:
        """The hand on that side of the hall."""
        return self.hands[x >= self.middle]

    def _reach(self, x: float) -> float:
        return min(max(x, self.arena.left + 22.0), self.arena.right - 22.0)

    def _pound(self, x: float, volume: float = 1.0) -> None:
        self._sound("boss_slam", volume)
        self._shake(18)
        self.hall.shake()
        for dx in (-14, 14):
            dust.landing(self.game, (x + dx, self.floor), 1.0)
        self._grit(x, self.floor - 2, 10)

    def _grit(self, x: float, y: float, count: int, force: float = 1.0) -> None:
        chips = []
        colors = ((232, 124, 76), (255, 184, 108), (255, 236, 176)) if self.raging else (
            (200, 148, 96), (228, 184, 124), (248, 220, 160))  # fmt: skip
        for _ in range(count):
            velocity = (_rand.uniform(-2.0, 2.0) * force, _rand.uniform(-3.2, -0.6) * force)
            chips.append(
                dust.Debris((x + _rand.uniform(-14, 14), y), velocity, _rand.choice(colors), _rand.choice((1, 2, 2)),
                            _rand.randint(20, 40))
            )  # fmt: skip
        self._scatter(chips)

    def update(self, players) -> None:
        if self.state not in ("wait", "gone") and not self.game.dead:
            self._stream(players)
            if self.crown is not None:
                event = self.crown.update((self.x, self.rect().centery - CROWN_AT[1]))
                if event in ("floor", "wall"):
                    self._sound("blade" if event == "wall" else "boss_slam", 0.6)
                    self._shake(6)
                    self._sparks(5, (self.crown.x, self.crown.y + 8))
                elif event == "caught":
                    self.crown = None
                    self._sound("land")
        if self.state in ("wait", "intro", "rest", "hop", "hurt", "roar", "recover", "gone", "defeat"):
            self._home()
        self._settle()
        self.clank = max(0, self.clank - 1)
        super().update(players)

    def _stream(self, players) -> None:
        """The floor carries whoever stands on it."""
        if not self.flow:
            return
        self.run += self.flow
        for p in players:
            r = p.rect()
            if r.bottom >= self.floor - 1 and self.arena.left + 1 < r.left and r.right < self.arena.right - 1:
                p.pos[0] += self.flow
        if self.tick % 3 == 0:
            self._grit(_rand.uniform(self.arena.left, self.arena.right), self.floor - 1, 1, 0.5)

    def _recover(self, player, phase) -> None:
        if self.t >= RECOVER and self.crown is None:
            self._enter("rest")

    def _hop_away(self, player, after: str) -> None:
        """He has nowhere to hop: he takes his hands home, and for that long no hit counts."""
        self.after = after
        self._enter("hop")

    def _hop(self, player, phase) -> None:
        if self.t >= HOP:
            self.shaken = False
            self._enter(self.after)

    def _fall(self) -> None:
        pass

    # --- slam -----------------------------------------------------------------------------
    def _start_slam(self, player, phase) -> None:
        self.again = phase.fists - 1
        self.hand = self._near(player.rect().centerx)
        self._sound("boss_leap", 0.7)
        self._enter("hang")

    def _hang(self, player, phase) -> None:
        first = self.again == phase.fists - 1 and self.attack == "slam"
        follow = phase.follow if first else phase.follow * 3 // 4
        hand = self.hand
        self._home(self.hands[hand.side < 0])
        hand.pose = "fist"
        if self.t < follow - LOCK:
            hand.glide(self._reach(player.rect().centerx), self.floor - HANG, 0.2, CHASE + max(0.0, 5 - self.t * 0.2))
        elif self.t == follow - LOCK:
            self._sound("land", 0.8)
        if self.t >= follow:
            self._sound("boss_charge", 0.6)
            self._enter("drop")

    def _drop(self, player, phase) -> None:
        hand = self.hand
        k = min(1.0, (self.t + 1) / DROP)
        hand.y = self.floor - HANG * (1 - k * k)
        if k < 1:
            return
        self._pound(hand.x)
        if self.again:
            self.again -= 1
            self._enter("lift")
        else:
            self.game.hitstop = max(5, self.game.hitstop)
            hand.y = self.floor + SUNK
            self._hold(hand)

    def _lift(self, player, phase) -> None:
        if self.t == SURGE:
            for side in (-1, 1):
                self.waves.append(Shockwave(self.hand.x + side * 22, self.floor, side, phase.wave))
        if self.t >= LIFT:
            self.hand = self._near(player.rect().centerx)
            self._enter("hang")

    def _stuck(self, player, phase) -> None:
        hand = self.hand
        self._home(self.hands[hand.side < 0])
        if self.t % 34 == 20:  # he pulls at it
            self._sound("land", 0.6)
            self._grit(hand.x, self.floor - 2, 4, 0.7)
        if self.t >= phase.stuck + (FAR if self.attack == "sand" else 0):
            self._let_loose()
            self._sound("boss_leap", 0.7)
            self._grit(hand.x, self.floor - 2, 14)
            self._enter("pull")

    def _pull(self, player, phase) -> None:
        self.hand.glide(self.hand.x, self.floor - HANG, 0.12)
        if self.t >= PULL:
            self._enter("rest")

    # --- sweep ------------------------------------------------------------------------------
    def _start_sweep(self, player, phase) -> None:
        self.again = phase.wipes - 1
        self.hand = self.hands[player.rect().centerx < self.middle]  # from the other side
        self.hand.ahead = -self.hand.side
        self._enter("wind")

    def _wall(self, side: int) -> float:
        return float(self.arena.left + WALL if side < 0 else self.arena.right - WALL)

    def _wind(self, player, phase) -> None:
        hand = self.hand
        self._home(self.hands[hand.side < 0])
        hand.pose = "blade"
        hand.glide(self._wall(-hand.ahead), self.floor, 0.18)
        if self.t % 12 == 8:
            self._sound("land", 0.7)
            self._grit(hand.x, self.floor - 2, 3, 0.7)
        first = self.again == phase.wipes - 1
        if self.t >= (phase.wind if first else TURN):
            hand.y = float(self.floor)
            self._sound("boss_charge")
            self._enter("wipe")

    def _wipe(self, player, phase) -> None:
        hand = self.hand
        hand.x += hand.ahead * phase.wipe * min(1.0, 0.25 + self.t / 24)
        if self.t % 4 == 0:
            self._grit(hand.x + hand.ahead * 16, self.floor - 2, 2, 0.7)
        end = self._wall(hand.ahead)
        if (end - hand.x) * hand.ahead > 0:
            return
        hand.x = end
        self._pound(end, 0.7)
        if self.again:
            self.again -= 1
            hand.ahead = -hand.ahead
            self._enter("wind")
        else:
            self._enter("recover")

    # --- crown ----------------------------------------------------------------------------------
    def _start_crown(self, player, phase) -> None:
        # He throws it to the wall that is farther from the ninja
        self.hand = self.hands[player.rect().centerx < self.middle]
        self._enter("doff")

    def _doff(self, player, phase) -> None:
        hand = self.hand
        self._home(self.hands[hand.side < 0])
        hand.pose = "hold"
        hand.glide(self.x + hand.side * 30, self.floor - HEAD_UP - 12, 0.16)
        if self.t == DOFF - 18:
            self._sound("blade", 0.5)
            self._sparks(6, (self.x, self.rect().centery - CROWN_AT[1]))
        if self.t >= DOFF:
            self._sound("throw")
            start = (self.x, self.rect().centery - CROWN_AT[1])
            self.crown = Crown(start, hand.side, phase.lanes, phase.roll, self.arena)
            self._enter("bare")

    def _bare(self, player, phase) -> None:
        """Without his crown."""
        self._home()
        if self.crown is None:
            self._enter("recover")

    # --- sand --------------------------------------------------------------------------------------
    def _start_sand(self, player, phase) -> None:
        self.hand = self.hands[player.rect().centerx < self.middle]
        self._enter("dig")

    def _dig(self, player, phase) -> None:
        hand = self.hand
        self._home(self.hands[hand.side < 0])
        hand.pose = "trap"
        sink = 30 * max(0.0, 1 - self.t / 34)
        if self.t == 0:
            hand.x = self._wall(hand.side)
            self._sound("taiko")
        hand.y = self.floor + sink
        if self.t % 8 == 0:
            self._grit(hand.x, self.floor - 2, 4)
        if self.t % 18 == 0:
            self._shake(6)
        if self.t >= DIG:
            self._sound("boss_charge", 0.6)
            self.run = 0.0
            self._enter("flowing")

    def _flowing(self, player, phase) -> None:
        side = self.hand.side
        self.flow = side * phase.flow * min(1.0, (self.t + 1) / 30)
        if self.t % phase.dunes == 10 and self.t < phase.flows - 40:
            x = self.arena.left + 8 if side > 0 else self.arena.right - 8
            self.waves.append(Shockwave(x, self.floor, side, phase.flow + DUNE_SPEED))
        if self.t % 24 == 0:
            self._sound("land", 0.5)
            self._shake(4)
        if self.t >= phase.flows:
            self.flow = 0.0
            self.hand.pose = "shut"
            self._pound(self.hand.x)
            self.game.hitstop = max(5, self.game.hitstop)
            self._hold(self.hand)

    # --- clap ----------------------------------------------------------------------------------------
    def _start_clap(self, player, phase) -> None:
        self.again = phase.claps - 1
        self.met = False
        self._enter("spread")

    def _spread(self, player, phase) -> None:
        for hand in self.hands:
            hand.pose, hand.ahead = "blade", -hand.side
            hand.glide(self._wall(hand.side), self.floor, 0.18, 12.0)
        if self.t in (14, 28):
            self._sound("taiko", 0.8)
        if self.t >= SPREAD:
            left, right = self.arena.left + MEET, self.arena.right - MEET
            self.meet = float(min(max(player.rect().centerx, left), right))
            self._sound("boss_charge")
            self._enter("closing")

    def _closing(self, player, phase) -> None:
        k = min(1.0, (self.t + 1) / phase.clap)
        for hand in self.hands:
            start = self._wall(hand.side)
            hand.x = start + (self.meet + hand.side * 15 - start) * k**1.5
            hand.y = float(self.floor)
            if self.t % 4 == 0:
                self._grit(hand.x - hand.side * 16, self.floor - 2, 1, 0.7)
        if k < 1:
            return
        self.met = True
        self._pound(self.meet)
        self._sparks(10, (self.meet, self.floor - 18))
        if self.again:
            self.again -= 1
            self._enter("spread")
        else:
            self._enter("recover")

    # --- storm -----------------------------------------------------------------------------------------
    def _start_storm(self, player, phase) -> None:
        self.again = 0
        self.hand = self._near(player.rect().centerx)
        self._sound("boss_roar", 0.6)
        self._enter("storm")

    def _blow(self, hand: Hand) -> int:
        """Frames since `hand` was raised for its next blow; before the first, negative."""
        late = 0 if hand is self.hand else BEAT
        return (self.t - late) % (2 * BEAT) if self.t >= late else self.t - late

    def _storm(self, player, phase) -> None:
        for n, hand in enumerate((self.hand, self.hands[self.hand.side < 0])):
            hand.pose = "fist"
            t = self._blow(hand)
            count = 2 * ((self.t - n * BEAT) // (2 * BEAT)) + n
            if count >= phase.blows or t < 0:
                self._home(hand)
                continue
            if t < HOVER:
                hand.glide(self._reach(player.rect().centerx), self.floor - HANG, 0.3, 11.0)
            elif HOVER + 18 <= t < HOVER + 18 + DROP:
                k = (t - HOVER - 17) / DROP
                hand.y = self.floor - HANG * (1 - k * k)
                if t == HOVER + 17 + DROP:
                    hand.y = float(self.floor)
                    self._pound(hand.x, 0.8)
        if self.t >= (phase.blows - 1) * BEAT + 2 * BEAT:
            self.hand = self._near(player.rect().centerx)
            self._enter("hang")

    # --- what hurts, and what hurts him ---------------------------------------------------------------------
    def threats(self) -> Iterator[tuple[pygame.Rect, str, float]]:
        """Every place that costs a life this tick."""
        s, hand = self.state, self.hand
        if s == "drop":
            yield hand.rect(*FISTS), "fist", hand.x
        elif s in ("lift", "stuck") and self.t < 2 and hand.pose == "fist":
            yield hand.rect(*FISTS), "fist", hand.x
        elif s == "storm":
            for fist in self.hands:
                if HOVER + 18 <= self._blow(fist) < HOVER + 20 + DROP and fist.pose == "fist":
                    yield fist.rect(*FISTS), "fist", fist.x
        elif s == "wipe":
            yield hand.rect(26, 26), "hand", hand.x
        elif s == "closing" or (self.attack == "clap" and s in ("recover", "spread") and self.t < 2 and self.met):
            for palm in self.hands:
                yield palm.rect(28, 28), "hand", palm.x
        elif s == "flowing" and self.t > 12:
            yield hand.rect(40, 24), "hand", hand.x
        if self.crown is not None and self.crown.leg < len(self.crown.lanes):
            yield self.crown.rect(), "crown", self.crown.x
        for wave in self.waves:
            yield wave.rect(), "shockwave", wave.x

    def strike(self) -> bool:
        if self.state != "stuck":
            return False
        if not super().strike():
            return False
        self._let_loose()
        self.waves.clear()
        self.flow = 0.0
        return True

    def _hurt(self, player, phase) -> None:
        super()._hurt(player, phase)
        if self.state == "roar":
            self.hall.turning = self.raging

    def _touch(self, player) -> None:
        r, me = player.rect(), self.rect()
        dashing = abs(player.dashing) >= DASH_MIN_ACTIVE_ABS
        if r.colliderect(me):
            feet = self._feet.get(id(player), r.bottom)
            above = feet <= self._head + STOMP_MARGIN and player.velocity[1] > 0
            if self.state == "stuck":
                if dashing or above or player.star_timer > 0:
                    self.strike()
            elif dashing and not self.clank and self.state not in ("hurt", "hop", "roar"):
                self.clank = 20  # stone
                self._sound("land")
                self._sparks(5, r.center)
            if above:
                self._sound("stomp")
                player.velocity[1] = STOMP_BOUNCE_VELOCITY
                player.kick_side = 0
                player.air_time = 5
        if dashing:
            return
        for rect, cause, x in self.threats():
            if r.colliderect(rect):
                player.take_hit(cause, x)
                break

    def _defeat(self, player, phase) -> None:
        if self.t == 1:
            self.hall.turning = False
            self.crown = None
        super()._defeat(player, phase)

    # --- drawing (looks only) ------------------------------------------------------------------------------
    def _pose(self) -> tuple[str, int]:
        t, s = self.t, str(self.state)
        if s in ("wait", "intro"):
            if s == "wait" or (t < WAKE and not getattr(self.game, "boss_met", False)):
                return "guard", self.tick // 30
            return "roar", t // 6
        if s == "gone":
            return "bow", self.tick // 40
        if s == "stuck":
            return ("strain", t // 7) if t % 34 > 12 else ("dizzy", t // 7)
        if s in ("storm", "closing", "roar"):
            return "roar", t // 6
        if s in ("hang", "wind", "doff", "dig", "spread", "drop", "wipe"):
            return "aim", t // 8
        name = {"defeat": "hurt", "hop": "hurt"}.get(s, s)
        return (name if name in self.POSES else "idle"), self.tick // 12

    def _look(self) -> str:
        if self.state == "gone":
            return "king_warden_free"
        return "king_warden_rage" if self.raging and self.fighting else "king_warden"

    def lights(self) -> list:
        if self.finishing:
            return [(*self.arena.center, 900, (255, 255, 255), 1.0, 0.0)]
        out = self.hall.lights(self.tick)
        if self.state != "wait":
            out.append((self.x, self.y - 20, 100, (255, 226, 196), 0.7, 0.0))
            for hand in self.hands:
                out.append((hand.x, hand.y - 20, 60, (255, 226, 196), 0.5, 0.0))
        if self.crown is not None:
            out.append((self.crown.x, self.crown.y, 44, (255, 220, 120), 0.8, 0.3))
        if self.held is not None:
            glow = 0.5 + 0.2 * math.sin(self.tick * 0.12)
            out += [(x, y, 26, (255, 210, 110), glow, 0.2) for x, y in self.stones(self.held)]
        return out

    def _effect(self, name: str) -> list:
        return self.game.assets[f"boss/{name}{'_rage' if self.raging and self.fighting else ''}"]

    def _draw_arm(self, surf, offset, hand: Hand, rage: int) -> None:
        lit = hand is self.held
        stone = self.game.assets["boss/king_arm"][2 * rage + lit]
        shake = self.tick // 2 % 2 if lit and self.t % 34 > 22 and self.t > 40 else 0
        stones = self.stones(hand)
        for x, top in reversed(stones):
            surf.blit(stone, (round(x) - stone.get_width() // 2 - offset[0], round(top) - 2 - offset[1] + shake))
        if lit:  # a mark climbs the steps
            k = self.tick // 8 % (STEPS + 3)
            if k < STEPS:
                x, y = round(stones[k][0]) - offset[0], round(stones[k][1]) - 6 - offset[1]
                gpu_renderer.draw_polygon(surf, (255, 240, 170), [(x - 4, y), (x + 4, y), (x, y - 5)])

    def _draw_hand(self, surf, offset, hand: Hand, rage: int) -> None:
        img = self.game.assets["boss/king_hand"][HANDS.index(hand.pose) + rage * len(HANDS)]
        turned = hand.ahead < 0 if hand.pose == "blade" else hand.side > 0
        if turned:
            img = flip_x(img)
        x, y = round(hand.x) - img.get_width() // 2, round(hand.y) - img.get_height()
        t = self.t
        trembles = (
            (self.state == "hang" and hand is self.hand and t > 30 and abs(hand.y - self.floor + HANG) < 3)
            or (self.state in ("wind", "spread") and hand.pose == "blade")
            or (hand is self.held and t % 34 > 22)
        )
        x += self.tick // 2 % 2 if trembles else 0
        high = min(img.get_height(), self.floor - y)  # what is in the floor does not show
        surf.blit(img, (x - offset[0], y - offset[1]), (0, 0, img.get_width(), high))

    def _draw_head(self, surf, offset) -> None:
        pose, frame = self._pose()
        images = self.game.assets[f"boss/{self._look()}/{pose}"]
        img = images[max(0, frame) % len(images)]
        crown = self.game.assets["boss/king_crown"][0]
        if self.flash:
            img, crown = white_silhouette(img), white_silhouette(crown)
        x, y = round(self.x), round(self.rect().centery)
        if self.state == "stuck" and self.t % 34 > 22:
            x += self.tick // 2 % 2
        surf.blit(img, (x - 36 - offset[0], y - 50 - offset[1]))
        if self.crown is None:
            lift = 3 if self.state == "doff" and self.t > DOFF - 18 else 0
            surf.blit(crown, (x - 32 - offset[0], y - 51 - lift - offset[1]))

    def _draw_body(self, surf, offset, rage: int) -> None:
        img = self.game.assets["boss/king_body"][rage]
        breath = round(0.8 + 0.8 * math.sin(self.tick * 0.05)) if self.held is None else 0
        top = self.arena.top + 72 + breath
        high = self.arena.top + 112 - top
        surf.blit(img, (self.middle - img.get_width() // 2 - offset[0], top - offset[1]), (0, 0, img.get_width(), high))

    def _marks(self) -> Iterator[float]:
        """Where a fist comes down."""
        if self.state == "hang" and self.t > 18 or self.state == "drop":
            yield self.hand.x
        elif self.state == "storm":
            for hand in self.hands:
                if 12 < self._blow(hand) < HOVER + 18 + DROP and hand.y < self.floor - 60:
                    yield hand.x
        elif self.state == "closing" or (self.state == "spread" and self.t > SPREAD - 4):
            yield self.meet

    def render(self, surf, offset=(0, 0)) -> None:
        for coin, _, vy, bounces in self.coins:
            if vy < 0 and bounces == 3:
                coin.render(surf, offset)
        rage = int(self.raging and self.fighting)
        self._draw_body(surf, offset, rage)
        if self.flow:
            self._draw_stream(surf, offset)
        for x in self._marks():
            mark = self.game.assets["boss/marker"][self.t // 4 % 2]
            at = (round(x) - mark.get_width() // 2 - offset[0], self.floor - mark.get_height() + 4 - offset[1])
            surf.blit(mark, at)
        for hand in self.hands:
            self._draw_arm(surf, offset, hand, rage)
        self._draw_head(surf, offset)
        for hand in self.hands:
            self._draw_hand(surf, offset, hand, rage)
        if self.held is not None:
            img = self.game.assets["boss/king_mound"][0]
            surf.blit(img, (round(self.held.x) - 36 - offset[0], self.floor - 13 - offset[1]))
        if self.crown is not None:
            images = self.game.assets["boss/king_crown"]
            img = images[1 + self.crown.age // 3 % 4]
            surf.blit(img, (round(self.crown.x) - 32 - offset[0], round(self.crown.y) - 24 - offset[1]))
        crests = self._effect("dune")
        for wave in self.waves:
            crest = crests[wave.age // 4 % len(crests)]
            if wave.direction < 0:
                crest = flip_x(crest)
            at = (round(wave.x) - crest.get_width() // 2 - offset[0], self.floor - crest.get_height() + 1 - offset[1])
            surf.blit(crest, at)

    def _draw_stream(self, surf, offset) -> None:
        images = self._effect("sand_stream")
        img = images[self.tick // 8 % len(images)]
        wide, a = img.get_width(), self.arena
        at, x = round(-self.run) % wide, 0
        while x < a.w:
            part = min(wide - at, a.w - x)
            surf.blit(img, (a.left + x - offset[0], self.floor - 4 - offset[1]), (at, 0, part, img.get_height()))
            at, x = 0, x + part


__all__ = ["Crown", "Hand", "PHASES", "StoneKing", "Step", "Throne"]
