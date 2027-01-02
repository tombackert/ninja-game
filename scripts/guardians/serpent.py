"""The temple serpent, guardian of the jungle. She lives in the walls of her temple.

Four stone mouths are her ways in and out. What the ninja has to learn about her: her
mouth bites, and her back carries. Wherever she lies in the hall a ninja can land on her
and walk along her, and that is the way to the seal on her brow.

    bite     looks out of a mouth up in the wall, follows the ninja, and strikes. Her fangs
             stick in the floor: open. Later she strikes two and three times, from left and right
    glide    crosses the hall on the floor, from one low mouth to the other: jump her head,
             land on her back. Later she comes back in leaps, and between two of them nothing is hit
    tail     lays her tail along the floor, and waves run through it to its end: a skipping rope
    venom    spits drops at where the ninja stands; each leaves a pool for a while
    flood    (from the second phase) lies down across the hall, and venom rises from the floor.
             Her back is the only way, and her brow is at the end of it: open
    coil     (last phase) winds herself around the ninja and draws tight. A dash goes through her,
             and then she has tied a knot: open

Six hits, two to a phase. Nothing else than her open brow can be hurt.
"""

from __future__ import annotations

import math
import random as _rand
from dataclasses import dataclass
from typing import Any, Iterator, List, Optional

import numpy as np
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
    aim: int  # she looks at the ninja before she strikes ...
    bites: int
    stuck: int
    lurk: int  # eyes in a low mouth
    speed: float  # of her gliding
    leaps: int  # crossings in leaps after the first
    rattle: int
    lashes: int  # waves through her tail
    lash: float
    drops: int
    every: int  # from one drop to the next
    flood: int = 0  # the venom stands so long
    spits: int = 0  # frames from one drop along her back to the next
    squeeze: int = 0
    knot: int = 0


PHASES = (
    Phase(("bite", "glide", "tail", "venom"), 34, 62, 1, 150, 54, 2.3, 0, 46, 1, 2.3, 2, 56),
    Phase(("bite", "glide", "tail", "venom", "flood"), 28, 54, 2, 140, 50, 2.4, 1, 42, 1, 2.4, 2, 52, 340, 112),
    Phase(("bite", "glide", "tail", "venom", "flood", "coil"),
          22, 50, 2, 130, 46, 2.6, 1, 38, 2, 2.5, 3, 48, 330, 98, 90, 150),
)  # fmt: skip

# px from the hall's top left. The same numbers as in tools/gen_serpent_hall.py
UPPER = ((56, 50), (264, 50))
LOWER = ((28, 122), (292, 122))
GIRTH = 12  # half her height
SLICE, ANGLES, APART = 36, 32, 5  # a slice of her: its picture, the ways it can lie, px from one to the next
NECK = 38  # the joint of her neck in the picture of her head
PITCHES = tuple(range(-60, 91, 15))
OUT = 34  # so far she looks out of a mouth
LUNGE, LOCK, YANK = 14, 26, 15
AGAIN = 0.72  # a second bite comes sooner
REACH = (34, 286)  # where she can bite
STUCK_HIGH = 25  # her joint over the floor while her fangs are in it
LONG = 214  # from her nose to the end of her tail, when she glides
TOUCHES = ((80, 160, 240), (108, 212))  # where she comes down between two leaps
LEAP = 62  # the height of a leap
WHIP = 6.0
LASH_EVERY, LASH_W, LASH_H = 90, 10, 18
FLIGHT, ARC = 62, 38  # a drop
POOL, POOL_W = 86, 13  # how long a pool stays, and half its width
SPAN = 3.8
BROW_AT = (274, 96)  # where her head waits at the end of the bridge
RISE, DEEP = 46, 11  # frames until the venom stands, and how high
BOLT = 1.9
RING, KNOT = 47, 27  # the radius of her coil, open and tight
WIND = 34
RECOVER = 26
RIDE = 0.35  # the share of her speed that carries whoever stands on her
HIDDEN = 14  # with so little of her out of the wall nothing of her can be met
OPEN = frozenset(("stuck", "bridge", "knot"))
TAPER = (4.4, 5.8, 7.0, 8.2, 9.4, 10.6)  # half her height at the end of her tail, every THINS px one more
THINS = 15
SKINS = 3 + len(TAPER)  # pictures of a slice in one light: skin, band, diamond, then the tail


class Temple(Hall):
    """Faces in every wall. Behind the window the jungle, and the sun over another temple."""

    PICTURE = "serpent_hall"
    LAMP = "pod"
    LAMPS = (14, 88, 122, 198, 232, 306)
    LAMP_Y = 1
    LIGHT = {WARM: (255, 206, 120), GHOST: (130, 200, 255)}
    ROWS = (
        [(-2, -1, y) for y in range(7)]
        + [(20, 21, y) for y in range(7)]
        + [(-2, 21, -1), (-2, 21, -2), (0, 19, -3), (2, 17, -4), (4, 15, -5), (6, 13, -6)]
    )
    WINDOW = (100, 4, 120, 104)
    VIEW = (
        Layer("sky", 0.03),
        Layer("far", 0.08),
        Layer("trees", 0.17),
        Layer("birds", 0.2, 0.3),
        Layer("near", 0.32),
        Layer("lianas", 0.5, sway=2.4),
    )
    TURNS = True
    SUN = (184, 44, 40)

    def lights(self, tick: int) -> list[tuple]:
        out = super().lights(tick)
        x, y, r = self.SUN
        color = tuple(round(a + (b - a) * self.red) for a, b in zip((255, 252, 220), (255, 170, 130)))
        out.append((self.x + x, self.y + y, r * 3.2, color, 0.9, 0.08))
        return out


def curve(points: list, step: float = 1.0) -> np.ndarray:
    """A smooth line through `points`, one of its own points every `step` px."""
    p = np.asarray(points, float)
    p = np.vstack((2 * p[0] - p[1], p, 2 * p[-1] - p[-2]))
    t = np.linspace(0, 1, 24, endpoint=False)[:, None]
    parts = []
    for a, b, c, d in zip(p, p[1:], p[2:], p[3:]):
        parts.append(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t**2 + (3 * b - a - 3 * c + d) * t**3))
    line = np.vstack((*parts, p[-2:-1]))
    far = np.concatenate(([0.0], np.cumsum(np.hypot(*np.diff(line, axis=0).T))))
    at = np.arange(0, far[-1], step)
    return np.column_stack((np.interp(at, far, line[:, 0]), np.interp(at, far, line[:, 1])))


class Way:
    """The line she follows. What of her is before its start, or behind its end, is in the wall."""

    def __init__(self, line: np.ndarray, side: int, through: bool = False):
        self.line = line
        self.side = side  # 1: she sets off to the right, so her back is on the left of the way
        self.through = through  # it ends in another mouth
        ahead = np.diff(line, axis=0, append=2 * line[-1:] - line[-2:-1])
        self.angle = np.arctan2(ahead[:, 1], ahead[:, 0])

    def __len__(self) -> int:
        return len(self.line)

    def at(self, s: float) -> tuple[float, float]:
        x, y = self.line[int(min(max(s, 0), len(self.line) - 1))]
        return float(x), float(y)

    def turn(self, s: float) -> float:
        return float(self.angle[int(min(max(s, 0), len(self.line) - 1))])

    def back(self, s: float, high: float = GIRTH) -> tuple[float, float]:
        """`high` px over her middle, on the side of her back."""
        (x, y), a = self.at(s), self.turn(s)
        return x + math.sin(a) * high * self.side, y - math.cos(a) * high * self.side


class Back(MovingPlatform):
    """Where her back is under the ninja. It goes along with them, so they walk up and down with her."""

    WIDE = 20

    def __init__(self, arena: pygame.Rect):
        super().__init__({"pos": (0, 0), "dx": 0, "dy": 0, "width": 1})
        self.w_px = self.rect.w = self.WIDE
        self.iy: int
        self.parked = (arena.left, arena.bottom + 64)
        self.to = self.parked
        self.min_x, self.max_x = arena.left - 32, arena.right + 32
        self.min_y, self.max_y = arena.top - 32, arena.bottom + 80
        self.sync(0)

    def put(self, x: float, top: float) -> None:
        self.to = (round(x) - self.w_px // 2, round(top))

    def park(self) -> None:
        self.to = self.parked

    def sync(self, tick: int, prev_tick: int | None = None) -> tuple[int, int, int, int]:
        x, y = self.to
        # It is not she who moved to the side, but the ninja who went along her
        rise = y - self.iy if abs(y - self.iy) <= 7 else 0
        before = (x, y - rise)
        self.ix, self.iy = x, y
        self.rect.topleft = (x, y)
        self.last_dx, self.last_dy = 0, rise
        self._tick = tick
        return *before, 0, rise


class Drop:
    """Venom: in an arc to the floor, or straight along her back (`along`: how far from her start)."""

    def __init__(self, x: float, y: float, to: float, floor: int, along: Optional[float] = None):
        self.x0, self.y0 = self.x, self.y = x, y
        self.to, self.floor, self.along = to, floor, along
        self.age = 0

    def rect(self) -> pygame.Rect:
        return pygame.Rect(round(self.x) - 5, round(self.y) - 5, 10, 10)

    def update(self, way: Way) -> bool:
        """One tick; True once it is gone."""
        self.age += 1
        if self.along is not None:
            self.along -= BOLT
            self.x, self.y = way.back(self.along, GIRTH + 7)
            return self.along < 12
        k = self.age / FLIGHT
        self.x = self.x0 + (self.to - self.x0) * k
        self.y = self.y0 + (self.floor - 3 - self.y0) * k * k - ARC * 4 * k * (1 - k) * 0.5
        return k >= 1


class TempleSerpent(Guardian):
    x: float
    y: float
    t: int
    waves: List[Shockwave]
    KIND = "serpent_warden"
    SIZE = (34, 28)
    HITS = 6
    HITS_PER_PHASE = 2
    PHASES = PHASES
    MOVES = ("bite", "glide", "tail", "venom", "flood", "coil")
    OPENERS = frozenset(("bite", "flood", "coil"))
    OPEN_EVERY = 2
    UNHURT = UNHURT
    HALL = Temple
    GATE = "serpent_gate"
    BROW = (6, 20)
    TALKS = ("serpent_warden_before", "serpent_warden_after")
    SUN = ((52, 10, 62), (232, 76, 104), (255, 196, 128))
    LOOKS = ("serpent_warden", "serpent_warden_rage", "serpent_warden_free")
    POSES = ("idle", "lick", "swim", "bite", "rear", "roar", "stuck", "dizzy", "spit", "hurt", "rest")
    FINISH_POSE = "whole"
    EFFECTS = ("serpent_warden/whole", "marker", "serpent_body", "serpent_rattle", "serpent_eyes", "hole_shade",
               "venom", "venom_rage", "pool", "pool_rage")  # fmt: skip
    SOUNDS = ("boss_roar", "boss_leap", "boss_slam", "boss_charge", "boss_hurt", "boss_defeat", "gate", "taiko", "bell",
              "blade", "land", "throw", "smoke")  # fmt: skip
    face_active, face_after = "serpent_warden", "serpent_warden_free"
    title_signs = ("serpent", "ward")

    def __init__(self, game, spec: dict, brain: Any = None):
        super().__init__(game, spec, brain)
        self.left, self.top = self.arena.topleft
        self.back = Back(self.arena)
        game.hazards.hang([self.back])
        self.home = 1  # the mouth up in the wall she looks out of
        self.low = 0  # the one below she uses
        self.way = self._look_out(1)
        self.peeking = True
        self.s = 0.0  # how far her front is along the way
        self.long = math.inf  # ... and how much of her follows
        self.tail = False  # it is not her head that comes first
        self.flow = 0.0  # px a tick that she moves to the side under a ninja
        self.target = 0.0  # where she bites
        self.drops: List[Drop] = []
        self.pools: List[list] = []  # [x, age]
        self.sea = 0.0  # how high the venom stands, 0 to 1
        self.ring = [0.0, 0.0, 1]  # middle, radius, which way round
        self.held: set = set()  # who is in her coil
        self.slid = True  # she is all in the wall
        self.clank = 0
        if self.beaten:
            self._lie_down(self.arena.centerx)
        self._place()

    def sights(self, side: int) -> list:
        """How near the ninja is to a wall, and how much of the floor is taken."""
        near = abs(self.game.player.rect().centerx - self.arena.centerx) / (self.arena.w / 2)
        return [near, len(self.pools) / 5]

    # --- the ways she takes --------------------------------------------------------------
    def _way(self, points: list, through: bool = False) -> Way:
        """Through `points`, px from the hall's top left."""
        line = curve([(self.left + x, self.top + y) for x, y in points])
        return Way(line, 1 if points[1][0] >= points[0][0] else -1, through)

    @staticmethod
    def _mirror(points: list, side: int) -> list:
        """`points` as they are for a start on the left, or mirrored for one on the right."""
        return points if side == 0 else [(320 - x, y) for x, y in points]

    def _look_out(self, hole: int) -> Way:
        return self._way(self._mirror([(56, 50), (78, 53), (98, 55)], hole))

    def _hang_down(self) -> Way:
        """To talk to who came in."""
        return self._way([(264, 50), (240, 52), (218, 66), (204, 92), (186, 102)])

    def _strike_way(self, hole: int, target: float) -> Way:
        x0, y0 = UPPER[hole]
        to = target - self.left
        out = 1 if hole == 0 else -1
        side = 1 if to >= x0 else -1
        joint = to - side * 15
        far = abs(joint - x0)
        bend = x0 + out * 26 if far < 50 else x0 + (joint - x0) * 0.5
        points = [(x0, y0), (x0 + out * 22, y0 + 3), (bend, y0 + 16 if far < 50 else y0 + 10)]
        points += [(joint - side * 8, 160 - STUCK_HIGH - 30), (joint, 160 - STUCK_HIGH)]
        way = self._way(points)
        way.side = out
        return way

    def _floor_way(self, hole: int) -> Way:
        low = [(28, 122), (46, 134), (78, 146), (120, 143), (160, 147), (200, 143), (242, 146), (274, 134), (292, 122)]
        return self._way(self._mirror(low, hole), True)

    def _leap_way(self, hole: int, touches: tuple) -> Way:
        points: list = [(28, 122)]
        marks = (20, *touches, 300)
        for a, b in zip(marks, marks[1:]):
            high = min(1.0, (b - a) / 74)
            points += [((max(a, 28) + min(b, 292)) / 2, 142 - LEAP * high)]
            points += [(b, 143)] if b != 300 else [(292, 122)]
        return self._way(self._mirror(points, hole), True)

    def _tail_way(self, hole: int) -> Way:
        low = [(28, 122), (40, 135), (58, 145), (84, 148), (160, 148), (240, 148), (300, 148)]
        return self._way(self._mirror(low, hole))

    def _bridge_way(self, hole: int) -> Way:
        x, y = BROW_AT
        points = [(28, 122), (48, 132), (86, 137), (140, 136), (196, 138), (238, 135), (266, 122), (x + 4, 108), (x, y)]
        return self._way(self._mirror(points, hole))

    def _ring_way(self, x: float, radius: float, hole: int, turns: float) -> Way:
        """Out of an upper mouth and `turns` times around `x`; what is under the floor does not show."""
        side = 1 if hole == 0 else -1
        cx, cy = x - self.left, 160 - radius + 10
        a = np.arange(0, turns * math.tau, 1 / radius)
        circle = np.column_stack((cx + side * np.sin(a) * radius, cy - np.cos(a) * radius))
        x0, y0 = UPPER[hole]
        lead = curve([(x0, y0), (x0 + side * 20, y0 + 2), ((x0 + side * 20 + cx) / 2, min(cy - radius - 4, y0 + 20)),
                      (cx - side * radius * 0.5, cy - radius * 0.93), (cx, cy - radius)])  # fmt: skip
        return Way(np.vstack((lead, circle)) + (self.left, self.top), side)

    def _knot_way(self, x: float, hole: int) -> Way:
        ring = self._ring_way(x, KNOT, hole, 1.02)
        side = ring.side
        cx, top = x, self.floor - 2 * KNOT + 10
        end = curve([tuple(ring.line[-1]), (cx + side * 22, top + 3), (cx + side * 38, self.floor - STUCK_HIGH - 12),
                     (cx + side * 42, self.floor - STUCK_HIGH)])  # fmt: skip
        return Way(np.vstack((ring.line, end[1:])), side)

    def _lie_down(self, x: float) -> None:
        """Her head on the floor, asleep."""
        at = min(max(x - self.left, 120), 200)
        hole = 0 if at < 160 else 1
        points = [(56, 50), (82, 54), (100, 84), (104, 126), (126, 147), (160, 147)]
        self.home = hole
        self.way, self.peeking = self._way(self._mirror(points, hole)), False
        self.s, self.long, self.tail = float(len(self.way) - 1), math.inf, False

    # --- where she is --------------------------------------------------------------------
    def _go(self, way: Way, s: float = 0.0, long: float = math.inf, tail: bool = False) -> None:
        self.way, self.s, self.long, self.tail = way, s, long, tail
        self.peeking = False

    def _peek(self, speed: float = 2.4) -> None:
        """Out of a mouth up in the wall, swaying."""
        if not self.peeking:
            if not self._pull(8):
                return
            far = self.game.player.rect().centerx < self.arena.centerx
            self.home = 1 if far else 0
            self._go(self._look_out(self.home))
            self.peeking = True
        to = OUT + 2.4 * math.sin(self.tick * 0.07)
        self.s += max(-speed, min(speed, to - self.s))

    def _pull(self, speed: float) -> bool:
        """Back into the wall; True once she is in it."""
        if self.way.through:  # she only goes on
            self.s += speed
            return self.s - self.long >= len(self.way)
        self.s = max(0.0, self.s - speed)
        return self.s <= 0

    @property
    def out(self) -> bool:
        """Her head can be met."""
        return not self.tail and HIDDEN < self.s < len(self.way)

    @property
    def pitch(self) -> tuple[float, bool]:
        """How her head lies: degrees nose down, and whether she looks to the left."""
        a = self.way.turn(self.s)
        left = math.cos(a) < -0.02 or (abs(math.cos(a)) <= 0.02 and self.way.side < 0)
        return math.degrees(math.atan2(math.sin(a), abs(math.cos(a)))), left

    def _place(self) -> None:
        """Her head is where the front of the way is."""
        x, y = self.way.at(self.s)
        if self.state in ("glide", "lunge", "span"):
            a = self.way.turn(self.s)
            x, y = x + math.cos(a) * 10, y + math.sin(a) * 10
        elif self.state in ("stuck", "knot"):
            x, y = x + self.way.side * 7, y + 6
        else:
            x += -7 if self.flip else 7
        self.x, self.y = x, y + self.SIZE[1] / 2

    def rect(self) -> pygame.Rect:
        w, h = self.SIZE
        if not getattr(self, "way", None) or not self.out:
            return pygame.Rect(round(self.x), round(self.y), 0, 0)
        return pygame.Rect(round(self.x) - w // 2, round(self.y) - h, w, h)

    def _hump(self, s: float) -> float:
        """How high a wave lifts her tail there."""
        out = 0.0
        for wave in self.waves:
            out = max(out, LASH_H * math.exp(-(((self.way.at(s)[0] - wave.x) / 11) ** 2)))
        return out

    def slices(self) -> Iterator[tuple[float, float, float, float]]:
        """All of her that is out of the wall, the far end first: how far behind her front, x, y, her angle."""
        most = min(self.long, self.s, 900.0)
        apart = APART / 2 if self.tail else APART  # a wave pulls them apart
        k = int(most // apart)
        while k >= 0:
            s = self.s - k * apart
            if s < len(self.way):
                x, y = self.way.at(s)
                a = self.way.turn(s)
                if self.tail and self.waves:
                    up = self._hump(s)
                    a = math.atan2(math.sin(a) * 6 - self._hump(s + 3) + self._hump(s - 3), math.cos(a) * 6)
                    y -= up
                if self.tail:  # thin as it is, it lies on the floor
                    y += GIRTH - self.girth(k * apart)[0]
                yield k * apart, x, y, a
            k -= 1

    def girth(self, behind: float) -> tuple[float, int]:
        """Half her height so far behind her front, and its picture."""
        end = behind / 1.6 if self.tail else self.long - behind
        if end < THINS * len(TAPER):
            k = max(0, int(end // THINS))
            return TAPER[k], 3 + k
        k = int(behind // APART) % 18
        return float(GIRTH), 2 if k == 1 else 1 if k < 3 else 0

    def _carry(self, players) -> None:
        """Her back is under the ninja, if any of her is."""
        p = self.game.player
        r = p.rect()
        best = None
        if not self.tail and self.state not in ("wait", "gone", "defeat", "hurt") and self.s > HIDDEN:
            reach = self.s - 16  # her head is no place to stand on
            for behind, x, y, a in self.slices():
                up = math.cos(a) * self.way.side
                if behind < 16 or up < 0.55 or abs(x - r.centerx) > 4 or self.s - behind > reach:
                    continue
                top = y - self.girth(behind)[0] / max(up, 0.7) + (r.centerx - x) * math.tan(a)
                if top >= r.bottom - 7 and (best is None or top < best):
                    best = top
        if best is None or best > self.floor - 3:
            self.back.park()
            return
        standing = abs(r.bottom - self.back.iy) <= 2 and p.collisions["down"]
        self.back.put(r.centerx, best)
        if standing and self.flow:
            x = p.pos[0] + self.flow
            if self.arena.left < x and x + p.size[0] < self.arena.right:
                p.pos[0] = x

    # --- the fight -----------------------------------------------------------------------
    def update(self, players) -> None:
        self.clank = max(0, self.clank - 1)
        self.flow = 0.0
        if self.state not in ("wait", "gone") and not self.game.dead:
            self.drops = [d for d in self.drops if not self._lands(d)]
            for pool in self.pools:
                pool[1] += 1
            self.pools = [p for p in self.pools if p[1] < POOL]
            if self.state != "bridge":
                self.sea = max(0.0, self.sea - 0.05)
            if self.state in ("wind", "squeeze"):
                self._keep_in(players)
        if self.state in ("intro", "wait", "rest", "recover", "roar"):
            self._face(self.game.player)
        super().update(players)
        self._place()
        self._carry(players)

    def _enter(self, state: str) -> None:
        super()._enter(state)
        self.slid = False
        if state not in ("wind", "squeeze"):
            self.held.clear()

    def _lands(self, drop: Drop) -> bool:
        if not drop.update(self.way):
            return False
        if drop.along is None:
            self.pools.append([drop.to, 0])
            self._sound("smoke", 0.5)
            self._splash(drop.to, self.floor - 2, 6)
        return True

    def _splash(self, x: float, y: float, count: int) -> None:
        colors = ((112, 48, 184), (180, 92, 240), (228, 168, 255)) if self.raging else (
            (60, 156, 40), (132, 216, 56), (212, 252, 112))  # fmt: skip
        drops = []
        for _ in range(count):
            velocity = (_rand.uniform(-1.4, 1.4), _rand.uniform(-2.4, -0.6))
            drops.append(dust.Debris((x + _rand.uniform(-6, 6), y), velocity, _rand.choice(colors),
                                     _rand.choice((1, 2)), _rand.randint(16, 30)))  # fmt: skip
        self._scatter(drops)

    def _grit(self, x: float, y: float, count: int, force: float = 1.0) -> None:
        chips = []
        for _ in range(count):
            velocity = (_rand.uniform(-1.8, 1.8) * force, _rand.uniform(-2.8, -0.5) * force)
            color = _rand.choice(((110, 110, 98), (152, 148, 124), (196, 188, 152), (58, 128, 68)))
            chips.append(dust.Debris((x + _rand.uniform(-10, 10), y), velocity, color, _rand.choice((1, 2, 2)),
                                     _rand.randint(18, 36)))  # fmt: skip
        self._scatter(chips)

    def _pound(self, x: float, volume: float = 1.0) -> None:
        self._sound("boss_slam", volume)
        self._shake(14)
        self.hall.shake()
        for dx in (-10, 10):
            dust.landing(self.game, (x + dx, self.floor), 0.9)
        self._grit(x, self.floor - 2, 9)

    def _hole(self, holes: tuple, which: int) -> tuple[float, float]:
        return self.left + holes[which][0], self.top + holes[which][1]

    def _intro(self, player, phase) -> None:
        if not getattr(self.game, "boss_met", False):
            if self.t == 62:
                self._go(self._hang_down())
                self._sound("boss_leap", 0.5)
            if self.t > 62:
                self.s = min(len(self.way) - 1.0, self.s + 2.6)
        super()._intro(player, phase)

    def _rest(self, player, phase) -> None:
        self._peek()
        super()._rest(player, phase)

    def _recover(self, player, phase) -> None:
        self._peek()
        if self.t >= RECOVER:
            self._enter("rest")

    def _hop_away(self, player, after: str) -> None:
        """Back into the wall. Until she looks out again no hit counts."""
        self.after = after
        self._enter("hop")

    def _hop(self, player, phase) -> None:
        if self._pull(9) or self.t >= HOP + 20:
            if self.t >= HOP // 2:
                self.shaken = False
                self._enter(self.after)

    def _fall(self) -> None:
        pass

    # --- bite ---------------------------------------------------------------------------------------
    def _start_bite(self, player, phase) -> None:
        self.again = phase.bites - 1
        self.target = float(player.rect().centerx)
        self._enter("aim")

    def _aim(self, player, phase) -> None:
        first = self.again == phase.bites - 1
        aim = phase.aim if first else round(phase.aim * AGAIN)
        if first:
            self._peek(3.0)
        else:
            self.s += max(-4.0, min(4.0, OUT - self.s))
        x, _ = self._hole(UPPER, self.home)
        if self.t < aim - LOCK:
            want = min(max(player.rect().centerx, self.left + REACH[0]), self.left + REACH[1])
            self.target = float(want)
            self.flip = self.target < x
        elif self.t == aim - LOCK:
            self._sound("land", 0.8)
        if self.t >= aim:
            self._go(self._strike_way(self.home, self.target), self.s)
            self._sound("boss_charge", 0.7)
            self._enter("lunge")

    def _lunge(self, player, phase) -> None:
        k = min(1.0, (self.t + 1) / LUNGE)
        end = len(self.way) - 1.0
        self.s = OUT + (end - OUT) * k**1.5
        if k < 1:
            return
        self._pound(self.target)
        if self.again:
            self.again -= 1
            self._enter("yank")
            return
        self.game.hitstop = max(5, self.game.hitstop)
        emit_popup(self.game, "NOW!", (self._clear(self.target), self.floor - 62), GOLD, life=BIG_LIFE)
        self._enter("stuck")

    def _clear(self, x: float) -> float:
        return min(max(x, self.arena.left + 26.0), self.arena.right - 26.0)

    def _yank(self, player, phase) -> None:
        if self.t < 3:
            return
        if self._pull(len(self.way) / YANK):
            self.home = 1 - self.home
            self._go(self._look_out(self.home))
            self.peeking = True
            self._enter("aim")

    def _stuck(self, player, phase) -> None:
        if self.t % 30 == 18:  # she pulls at it
            self._sound("land", 0.6)
            self._grit(self.target, self.floor - 2, 4, 0.7)
        if self.t >= phase.stuck:
            self._sound("boss_leap", 0.6)
            self._grit(self.target, self.floor - 2, 10)
            self._enter("rest")

    # --- glide ---------------------------------------------------------------------------
    def _start_glide(self, player, phase) -> None:
        self.again = phase.leaps
        self.low = 1 if player.rect().centerx < self.arena.centerx else 0  # from the far side
        self._enter("lurk")

    def _lurk(self, player, phase) -> None:
        """Gone; then two eyes in a mouth below."""
        if not self.slid:
            self.slid = self._pull(6)
        if self.t in (12, 30):
            self._sound("taiko", 0.7)
        if self.t < phase.lurk or not self.slid:
            return
        if self.attack == "flood":
            self._go(self._bridge_way(self.low))
            self._sound("boss_leap", 0.7)
            self._enter("span")
            return
        leaping = self.again < phase.leaps
        self._go(self._leap_way(self.low, self._touches()) if leaping else self._floor_way(self.low), 0.0, LONG)
        self._sound("boss_charge", 0.8)
        self._enter("glide")

    def _touches(self) -> tuple:
        return TOUCHES[self.step % 2]

    def _glide(self, player, phase) -> None:
        leaping = self.again < phase.leaps
        speed = phase.speed * (1.1 if leaping else 1.0)
        before = self.way.turn(self.s)
        self.s += speed
        self.flow = speed * RIDE * self.way.side
        if self.s < len(self.way):
            x, y = self.way.at(self.s)
            if y > self.floor - 22 and self.t % 4 == 0:
                self._grit(x, self.floor - 2, 1, 0.7)
            if leaping and math.sin(before) > 0.1 and math.sin(self.way.turn(self.s)) <= 0.1 and y > self.floor - 30:
                self._pound(x, 0.6)
        if self.s - self.long < len(self.way):
            return
        if self.again:
            self.again -= 1
            self.low = 1 - self.low
            self._enter("lurk")
        else:
            self._go(self._look_out(self.home))
            self._enter("recover")

    # --- tail ---------------------------------------------------------------------------------------------
    def _start_tail(self, player, phase) -> None:
        self.again = phase.lashes
        self.low = 1 if player.rect().centerx < self.arena.centerx else 0
        self._enter("rattle")

    def _rattle(self, player, phase) -> None:
        if not self.slid:
            self.slid = self._pull(6)
            if self.slid:
                self._go(self._tail_way(self.low), 0.0, math.inf, True)
        if self.slid:
            self.s = min(22.0, self.s + 1.6)
        if self.t % 9 == 6:
            self._sound("taiko", 0.5)
        if self.t >= phase.rattle and self.slid:
            self._sound("blade")
            self._enter("whip")

    def _whip(self, player, phase) -> None:
        self.s = min(len(self.way) - 1.0, self.s + WHIP)
        if self.t % 3 == 0:
            self._grit(self.way.at(self.s)[0], self.floor - 2, 1, 0.8)
        if self.s >= len(self.way) - 1:
            self._pound(self.way.at(self.s)[0], 0.5)
            self._enter("lash")

    def _lash(self, player, phase) -> None:
        if self.again and self.t % LASH_EVERY == 20:
            self.again -= 1
            self._sound("boss_leap", 0.8)
            self.waves.append(Shockwave(self._hole(LOWER, self.low)[0] + self.way.side * 22, self.floor, self.way.side,
                                        phase.lash))  # fmt: skip
        elif not self.again and not self.waves and self.t % LASH_EVERY > 24:
            self._enter("coilup")

    def _coilup(self, player, phase) -> None:
        if self._pull(7):
            self._go(self._look_out(self.home))
            self._enter("recover")

    # --- venom ---------------------------------------------------------------------------
    def _start_venom(self, player, phase) -> None:
        self.again = phase.drops
        self._enter("spit")

    def _spit(self, player, phase) -> None:
        self._peek(3.0)
        self._face(player)
        if self.t < 26:
            return
        if (self.t - 26) % phase.every == 0:
            if not self.again:
                self._enter("recover")
                return
            self.again -= 1
            self._sound("throw")
            x, y = self.way.at(self.s)
            to = min(max(float(player.rect().centerx), self.arena.left + 10.0), self.arena.right - 10.0)
            self.drops.append(Drop(x + (-24 if self.flip else 24), y + 2, to, self.floor))

    # --- flood ---------------------------------------------------------------------------
    def _start_flood(self, player, phase) -> None:
        # Her body comes out beside the ninja, her head ends on the far side
        self.low = 0 if player.rect().centerx < self.arena.centerx else 1
        self.again = 0
        self._enter("lurk")

    def _span(self, player, phase) -> None:
        end = len(self.way) - 1.0
        self.s = min(end, self.s + SPAN)
        self.flow = SPAN * RIDE * self.way.side
        if self.t % 7 == 0:
            self._splash(_rand.uniform(self.arena.left + 8, self.arena.right - 8), self.floor - 2, 1)
        if self.s >= end and self.t >= len(self.way) / SPAN + 12:
            self._sound("smoke")
            emit_popup(self.game, "NOW!", (self._clear(self.way.at(end)[0]), self.top + 54), GOLD, life=BIG_LIFE)
            self._enter("bridge")

    def _bridge(self, player, phase) -> None:
        left = phase.flood - self.t
        self.sea = min(1.0, self.t / RISE, max(0.0, left / 20))
        if self.t % 6 == 0:
            self._splash(_rand.uniform(self.arena.left + 8, self.arena.right - 8), self.floor - DEEP * self.sea, 1)
        if self.t % phase.spits == phase.spits - 30 and left > 60:
            self._sound("throw", 0.8)
            at = len(self.way) - 26.0
            self.drops.append(Drop(*self.way.back(at, GIRTH + 7), 0.0, self.floor, at))
        if left <= 0:
            self._sound("boss_leap", 0.6)
            self.drops.clear()
            self._enter("rest")

    @property
    def sea_top(self) -> float:
        return self.floor - DEEP * self.sea

    # --- coil -----------------------------------------------------------------------------------------------------
    def _start_coil(self, player, phase) -> None:
        self._enter("dive")

    def _dive(self, player, phase) -> None:
        """Gone for a moment, and the floor trembles around the ninja."""
        if not self.slid:
            self.slid = self._pull(6)
        self.ring[0] = self._around(player)
        if self.t % 6 == 0:
            for side in (-1, 1):
                self._grit(self.ring[0] + side * RING, self.floor - 2, 2, 0.8)
        if self.t in (4, 20, 36):
            self._sound("taiko", 0.8)
            self._shake(6)
        if self.t >= 44 and self.slid:
            hole = 1 if player.rect().centerx < self.arena.centerx else 0
            self.home = hole
            self.ring = [self._around(player), float(RING), 1 if hole == 0 else -1]
            self._go(self._ring_way(self.ring[0], RING, hole, 1.02))
            self._sound("boss_charge")
            self._enter("wind")

    def _around(self, player) -> float:
        x = float(player.rect().centerx)
        return min(max(x, self.arena.left + RING + 14.0), self.arena.right - RING - 14.0)

    def _wind(self, player, phase) -> None:
        want = self._around(player)
        self.ring[0] += max(-2.0, min(2.0, want - self.ring[0]))
        self.way = self._ring_way(self.ring[0], RING, self.home, 1.02)
        k = min(1.0, (self.t + 1) / WIND)
        self.s = (len(self.way) - 1) * k
        if k < 1:
            return
        self._pound(self.ring[0], 0.7)
        for p in (player,):
            if abs(p.rect().centerx - self.ring[0]) < RING - 4:
                self.held.add(id(p))
        self._enter("squeeze")

    def _squeeze(self, player, phase) -> None:
        k = min(1.0, (self.t + 1) / phase.squeeze)
        self.ring[1] = RING + (KNOT - RING) * k**1.4
        self.way = self._ring_way(self.ring[0], self.ring[1], self.home, 1.02)
        self.s = len(self.way) - 1.0
        if self.t % 12 == 0:
            self._sound("land", 0.5 + 0.4 * k)
            self._shake(4 + round(6 * k))
        if k < 1:
            return
        if id(player) in self.held:
            player.take_hit("coil", self.ring[0])
        self._go(self._knot_way(self.ring[0], self.home))
        self.s = len(self.way) - 1.0
        self.target = self.way.at(self.s)[0] + self.way.side * 15
        self._pound(self.target)
        self.game.hitstop = max(5, self.game.hitstop)
        emit_popup(self.game, "NOW!", (self._clear(self.target), self.floor - 66), GOLD, life=BIG_LIFE)
        self._enter("knot")

    def _keep_in(self, players) -> None:
        """Her coil is a wall for who does not dash."""
        x, radius, _ = self.ring
        for p in players:
            if id(p) not in self.held:
                continue
            away = p.rect().centerx - x
            if abs(away) > radius - 2:
                self.held.discard(id(p))
                self._sound("smoke", 0.6)
                dust.landing(self.game, (p.rect().centerx, self.floor), 0.6)
                continue
            if abs(p.dashing) >= DASH_MIN_ACTIVE_ABS:
                continue
            room = max(3.0, math.sqrt(max(0.0, radius**2 - (radius - 18) ** 2)) - GIRTH - 1)
            if abs(away) > room:
                p.pos[0] -= away - math.copysign(room, away)
            roof = self.floor + 10 - 2 * radius + GIRTH + 2
            if p.rect().top < roof and p.velocity[1] < 0:
                p.velocity[1] = 0.0

    def _knot(self, player, phase) -> None:
        if self.t % 30 == 18:
            self._sound("land", 0.6)
            self._grit(self.target, self.floor - 2, 4, 0.7)
        if self.t >= phase.knot:
            self._sound("boss_leap", 0.6)
            self._enter("rest")

    # --- what hurts, and what hurts her --------------------------------------------------
    def threats(self) -> Iterator[tuple[pygame.Rect, str, float]]:
        """Every place that costs a life this tick."""
        s = self.state
        if s in ("glide", "lunge") and self.out or (s in ("yank", "stuck") and self.t < 2):
            yield self.rect().inflate(-12, -12), "serpent_warden", self.x
        if self.tail:
            for wave in self.waves:
                yield pygame.Rect(round(wave.x) - LASH_W // 2, self.floor - LASH_H, LASH_W, LASH_H), "tail", wave.x
        for drop in self.drops:
            yield drop.rect(), "venom", drop.x
        for x, age in self.pools:
            if 4 < age < POOL - 16:
                yield pygame.Rect(round(x) - POOL_W + 2, self.floor - 5, 2 * POOL_W - 4, 5), "venom", x
        if self.sea > 0.5 and s == "bridge":
            top = round(self.sea_top) + 4
            yield pygame.Rect(self.arena.left, top, self.arena.w, self.floor - top), "venom", self.arena.centerx

    def strike(self) -> bool:
        if self.state not in OPEN or not super().strike():
            return False
        self.drops.clear()
        self.pools.clear()
        return True

    def _hurt(self, player, phase) -> None:
        if self.t < 10:
            self.s = max(0.0, self.s - 1.2)
        super()._hurt(player, phase)
        if self.state == "roar":
            self.hall.turning = self.raging

    def _roar(self, player, phase) -> None:
        self._peek(4.0)
        super()._roar(player, phase)

    def _touch(self, player) -> None:
        r, me = player.rect(), self.rect()
        dashing = abs(player.dashing) >= DASH_MIN_ACTIVE_ABS
        if me.w and r.colliderect(me):
            feet = self._feet.get(id(player), r.bottom)
            above = feet <= self._head + STOMP_MARGIN and player.velocity[1] > 0
            if self.state in OPEN:
                if dashing or above or player.star_timer > 0:
                    self.strike()
            elif dashing and not self.clank and self.state not in ("hurt", "hop", "roar"):
                self.clank = 20  # her scales
                self._sound("land")
                self._sparks(5, r.center)
            if above:  # whoever lands on her brow is thrown off it
                self._sound("stomp")
                player.velocity[1] = STOMP_BOUNCE_VELOCITY
                player.kick_side = 0
                player.air_time = 5
                return
        if dashing:
            return
        for rect, cause, x in self.threats():
            if r.colliderect(rect):
                player.take_hit(cause, x)
                break

    def _defeat(self, player, phase) -> None:
        if self.t == 1:
            self.hall.turning = False
            self.pools.clear()
            self._lie_down(self.x)
        super()._defeat(player, phase)

    # --- drawing (looks only) ------------------------------------------------------------
    def _pose(self) -> tuple[str, int]:
        t, s = self.t, str(self.state)
        if s in ("wait", "intro"):
            if s == "intro" and t >= WAKE:
                return "roar", t // 6
            return ("lick", t // 6) if t % 50 > 26 else ("idle", t // 20)
        if s == "gone":
            return "rest", self.tick // 40
        if s in ("glide", "span", "lunge", "yank", "wind", "squeeze"):
            pitch = self.pitch[0]
            frame = min(range(len(PITCHES)), key=lambda k: abs(PITCHES[k] - pitch))
            return "swim" if s in ("span", "yank") else "bite", frame
        if s in ("stuck", "knot"):
            return ("stuck", t // 6) if t % 30 > 10 else ("dizzy", t // 7)
        if s == "aim":
            return "rear", t // 6
        if s == "roar":
            return "roar", t // 6
        if s == "bridge":
            phase = self.PHASES[self.phase - 1]
            near = (t - (phase.spits - 30)) % phase.spits
            return ("spit", 1) if near < 10 else ("spit", 0) if near > phase.spits - 16 else ("idle", t // 20)
        if s == "spit":
            every = self.PHASES[self.phase - 1].every
            return ("spit", 1) if (t - 26) % every < 10 and t >= 26 else ("spit", 0)
        if s in ("hurt", "hop", "defeat"):
            return "hurt", t // 6
        return ("lick", t // 5) if self.tick % 90 > 70 else ("idle", self.tick // 24)

    def _look(self) -> str:
        if self.state == "gone" or (self.state == "defeat" and self.t > 40):
            return "serpent_warden_free"
        return "serpent_warden_rage" if self.raging and self.fighting else "serpent_warden"

    def _effect(self, name: str) -> list:
        return self.game.assets[f"boss/{name}{'_rage' if self.raging and self.fighting else ''}"]

    def lights(self) -> list:
        if self.finishing:
            return [(*self.arena.center, 900, (255, 255, 255), 1.0, 0.0)]
        out = self.hall.lights(self.tick)
        for n, (_, x, y, _) in enumerate(self.slices()):
            if n % 9 == 0:
                out.append((x, y, 46, (226, 255, 226), 0.45, 0.0))
        if self.out:
            out.append((self.x, self.y - 14, 70, (255, 240, 210), 0.7, 0.0))
        venom = (196, 120, 255) if self.raging and self.fighting else (150, 255, 90)
        out += [(d.x, d.y, 34, venom, 0.8, 0.3) for d in self.drops]
        out += [(x, self.floor - 4, 30, venom, 0.5, 0.2) for x, _ in self.pools]
        if self.sea > 0:
            out += [(self.arena.left + 40 + k * 60, self.sea_top, 62, venom, 0.7 * self.sea, 0.2) for k in range(5)]
        return out

    def _blit_slice(self, surf, offset, img, x: float, y: float, a: float, side: int) -> None:
        """One of the ANGLES pictures of a strip, her back on the right side."""
        if side < 0:  # the same slice in a mirror
            img, a = flip_x(img), math.pi - a
        k = round(a / math.tau * ANGLES) % ANGLES
        if side < 0:
            k = ANGLES - 1 - k
        high = min(SLICE, round(self.floor + SLICE / 2 - y))  # what is under the floor does not show
        if high > 0:
            at = (round(x) - SLICE // 2 - offset[0], round(y) - SLICE // 2 - offset[1])
            surf.blit(img, at, (k * SLICE, 0, SLICE, high))

    def _draw_body(self, surf, offset) -> None:
        images = self.game.assets["boss/serpent_body"]
        light = SKINS if self.raging and self.fighting else 0
        bands = []
        for behind, x, y, a in self.slices():
            picture = self.girth(behind)[1]
            if picture == 2:  # the diamond lies over its neighbours
                bands.append((x, y, a))
                picture = 1
            self._blit_slice(surf, offset, images[light + picture], x, y, a, self.way.side)
            if picture == 1 and bands and len(bands[-1]) == 3 and behind % 90 == 0:
                x, y, a = bands.pop()
                self._blit_slice(surf, offset, images[light + 2], x, y, a, self.way.side)
        if self.tail and self.s > 2:
            x, y = self.way.at(self.s)
            a = self.way.turn(self.s) + (0.3 * math.sin(self.tick * 1.1) if self.state == "rattle" else 0.0)
            img = self.game.assets["boss/serpent_rattle"][0]
            self._blit_slice(
                surf, offset, img, x + math.cos(a) * 6, y + GIRTH - TAPER[0] - self._hump(self.s), a, self.way.side
            )

    def _draw_head(self, surf, offset) -> None:
        pose, frame = self._pose()
        images = self.game.assets[f"boss/{self._look()}/{pose}"]
        img = images[max(0, frame) % len(images)]
        if self.state in ("glide", "span", "lunge", "yank", "wind", "squeeze"):
            flip = self.pitch[1]
        elif self.attack == "flood" and self.state in ("bridge", "hurt"):
            flip = self.way.side > 0  # she looks back along herself
        else:
            flip = self.flip if self.peeking else self.way.side < 0
        img = flip_x(img) if flip else img
        if self.flash:
            img = white_silhouette(img)
        x, y = self.way.at(self.s)
        if self.state in ("stuck", "knot") and self.t % 30 > 16:
            x += self.tick // 2 % 2
        joint = img.get_width() - NECK if flip else NECK
        at = (round(x) - joint - offset[0], round(y) - NECK - offset[1])
        if self.state == "wind":  # she passes under the floor
            high = round(self.floor - y) + NECK
            if high > 0:
                surf.blit(img, at, (0, 0, img.get_width(), min(img.get_height(), high)))
            return
        surf.blit(img, at)

    def _draw_eyes(self, surf, offset) -> None:
        """She is in the wall, and looks out."""
        s = self.state
        if s == "lurk" and self.slid:
            hole = self._hole(LOWER, self.low)
        elif s == "intro" and 20 < self.t < 60:
            hole = self._hole(*(((LOWER, 0), (LOWER, 1), (UPPER, 0), (UPPER, 1))[(self.t - 20) // 10]))
        else:
            return
        if self.tick % 47 < 3:
            return
        img = self.game.assets["boss/serpent_eyes"][int(self.raging)]
        surf.blit(img, (round(hole[0]) - img.get_width() // 2 - offset[0], round(hole[1]) - 5 - offset[1]))

    def _shade(self, surf, offset) -> None:
        """Where she comes out of the dark."""
        if self.s < 1:
            return
        img = self.game.assets["boss/hole_shade"][0]
        ends = [self.way.at(0)] + (
            [self.way.at(len(self.way))] if self.way.through and self.s > len(self.way) - 20 else []
        )
        for x, y in ends:
            surf.blit(img, (round(x) - 17 - offset[0], round(y) - 17 - offset[1]))

    def _marks(self) -> Iterator[float]:
        """Where she comes down."""
        phase = self.PHASES[self.phase - 1]
        if self.state == "aim" and self.t > 14 or self.state == "lunge":
            yield self.target
        elif self.attack == "glide" and self.again < phase.leaps and self.state in ("lurk", "glide"):
            for x in self._touches():
                at = self.left + (x if self.low == 0 else 320 - x)
                if self.state == "lurk" or (at - self.way.at(self.s)[0]) * self.way.side > 0:
                    yield at
        for drop in self.drops:
            if drop.along is None:
                yield drop.to

    def _draw_venom(self, surf, offset) -> None:
        images = self._effect("pool")
        img = images[self.tick // 9 % len(images)]
        wide = img.get_width()
        for x, age in self.pools:
            k = min(1.0, age / 6, (POOL - age) / 24)
            half = round(POOL_W * k)
            if half > 0:
                at = (round(x) - half - offset[0], self.floor - 5 - offset[1])
                surf.blit(img, at, (wide // 2 - half, 2, 2 * half, 6))
        if self.sea > 0:
            high = round(DEEP * self.sea)
            for x in range(self.arena.left, self.arena.right, wide):
                surf.blit(img, (x - offset[0], self.floor - high - offset[1]), (0, 0, wide, high + 1))
        images = self._effect("venom")
        for drop in self.drops:
            img = images[drop.age // 4 % len(images)]
            surf.blit(img, (round(drop.x) - 8 - offset[0], round(drop.y) - 8 - offset[1]))

    def render(self, surf, offset=(0, 0)) -> None:
        for coin, _, vy, bounces in self.coins:
            if vy < 0 and bounces == 3:
                coin.render(surf, offset)
        self._draw_eyes(surf, offset)
        for x in self._marks():
            mark = self.game.assets["boss/marker"][self.tick // 4 % 2]
            at = (round(x) - mark.get_width() // 2 - offset[0], self.floor - mark.get_height() + 4 - offset[1])
            surf.blit(mark, at)
        if self.s > 0:
            self._draw_body(surf, offset)
            self._shade(surf, offset)
            if not self.tail and 4 < self.s < len(self.way):
                self._draw_head(surf, offset)
        self._draw_venom(surf, offset)
        if self.state == "bridge" and self.t < 150:  # a mark walks along her to her brow
            k = 40 + (self.tick * 3) % max(1, len(self.way) - 80)
            x, y = self.way.back(k, GIRTH + 5)
            x, y = round(x) - offset[0], round(y) - offset[1]
            tip = 5 * self.way.side
            gpu_renderer.draw_polygon(surf, (255, 240, 170), [(x, y - 4), (x, y + 4), (x + tip, y)])


__all__ = ["Back", "Drop", "PHASES", "Temple", "TempleSerpent", "Way", "curve"]
