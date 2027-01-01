"""The Red Shadow, guardian of the deepest gate: a ninja like you.

One of the Red Clan who stands there of his own will, without a seal
(docs/story.md). He waits in front of the one light of the sea, and then he is
one cut. His attacks:

    iai      (low, high) hand on the hilt; a line shows where the blade will
             go. Then he is at the other wall. Low: jump. High: stay down.
             Two cuts in the second phase, three in the last, each with a line
             of its own. Then he turns his back and puts the blade away: open
    stars    leaps up a wall, clings there and throws a fan; then the next wall
    drop     gone in smoke. His shadow follows the ninja, stands still, and he
             comes down on it. The blade sticks in the floor for a moment
    rush     runs at the ninja and cuts two or three times. Who dashes through
             him leaves him a log, and he stumbles: open
    mirror   (last phase) three of him, each with a line. They cut one after
             the other. Only he wears the red scarf: who hits him ends it

He takes nine hits, three to a phase. In the last the sun goes down red behind
the gate. Beaten, he lays down his blade and falls back through the gate.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional

import pygame

from scripts import dust, gpu_renderer
from scripts.boss import (
    BIG_LIFE,
    CUT_RIM,
    DEFEAT,
    HOP,
    HOP_HEIGHT,
    SLOW,
    THANKS,
    UNHURT,
    WHITE,
    Shockwave,
    _turned,
    draw_cut,
)
from scripts.combat_fx import silhouette, white_silhouette
from scripts.constants import DASH_MIN_ACTIVE_ABS, STOMP_BOUNCE_VELOCITY, STOMP_MARGIN
from scripts.entities import afterimage, flip_x
from scripts.guardians.base import Guardian
from scripts.shrine_hall import DARK, GHOST, WARM, Hall
from scripts.world_feedback import GOLD, emit_popup

LOW, HIGH = 0, 1
LINE_Y = (7, 34)  # px over the floor: the middle of a low and of a high cut
LINE_HALF = (7, 17)  # half its height: a low one is jumped, under a high one the ninja stands


@dataclass(frozen=True)
class Phase:
    """Frames, and px a frame."""

    moves: tuple
    rest: int
    draw: int  # a line shows before the first cut ...
    again: int  # ... and before the next ones
    cuts: int
    sheathe: int  # his back is turned after the last
    aim: int  # on the wall before the stars
    stars: int
    star: float  # their speed
    walls: int  # fans in a row
    stalk: int  # his shadow follows the ninja ...
    drops: int  # ... so often in a row
    stuck: int  # the blade sticks in the floor
    stance: int  # before he runs
    run: float
    slashes: int
    breath: int  # stands harmless after the last of them


PHASES = (
    Phase(("iai_low", "iai_high", "stars", "drop", "rush"),
          38, 56, 0, 1, 156, 36, 3, 2.1, 1, 76, 1, 70, 31, 2.2, 2, 50),
    Phase(("iai_low", "iai_high", "stars", "drop", "rush"),
          30, 48, 68, 2, 144, 31, 4, 2.4, 2, 66, 2, 60, 27, 2.45, 3, 44),
    Phase(("iai_low", "iai_high", "stars", "drop", "rush", "mirror"),
          22, 42, 62, 3, 132, 27, 4, 2.6, 2, 58, 2, 54, 24, 2.7, 3, 40),
)  # fmt: skip

CUT = 8  # frames a cut takes across the hall
LUNGE_WARN, LUNGE, LUNGE_END = 13, 7, 12  # one slash of a rush: drawn back, cutting, following through
REACH_X, REACH_Y = 34, 28  # how far it reaches
SLASH_AT = 36  # px from the ninja he stops running and cuts
RUN_MAX = 84  # frames he runs at most
STUMBLE = 96  # frames he is open after he cut a log
CLIMB, CLING_Y = 26, 88  # frames up to the wall; his feet over the floor there
FAN = 0.24  # rad between two stars
LOCK = 20  # his shadow stands still this long before he comes down ...
PLUNGE, PLUNGE_FROM = 9, 122  # ... in so many frames from so high
NEXT_DROP = 16
WAVE_AT, WAVE = 18, 1.6  # after the last drop the floor breaks: so many frames later, in px a frame
STALK_SPEED = 1.9
SPLIT, EACH = 76, 56  # the first of the mirrors cuts after so long, then one every so often
MIRROR_LINE = 44  # frames a mirror's line shows
MIRROR_IN = 84  # the third stands so far from the wall
LEAVE = 76  # frames from his thanks until he is through the gate


class Sanctum(Hall):
    """The shrine that sank with the deepest gate: glass floats for lanterns."""

    PICTURE = "shadow_hall"
    LAMP = "float"
    LAMPS = (22, 46, 70, 250, 274, 298)
    LAMP_Y = 9
    LIGHT = {WARM: (120, 226, 232), GHOST: (255, 84, 72)}
    SUN = (160, 62, 58)  # the gate's round opening in the hall's air: x, y, radius

    def __init__(self, game, arena: tuple) -> None:
        super().__init__(game, arena)
        self.red = 0.0  # how far the red light has come up in the gate
        self.turning = False
        self.age = 0

    def update(self) -> None:
        super().update()
        self.age += 1
        self.red = min(1.0, max(0.0, self.red + (0.012 if self.turning else -0.02)))

    def render_back(self, surf, offset) -> None:
        """The sun of the sea, a school of fish before it, the red one that rises, and the wall around them."""
        cx, cy, r = self.x + self.SUN[0] - offset[0], self.y + self.SUN[1] - offset[1], self.SUN[2]
        for color, size in (((52, 142, 184), 50), ((84, 176, 206), 44), ((168, 228, 234), 34), ((226, 250, 248), 30)):
            gpu_renderer.draw_circle(surf, color, (cx, cy + 4), size)
        for k in range(9):  # (they swim behind the wall: its ring cuts them off)
            x = (self.age * 0.22 + k * 9 + k % 3 * 5) % 190 - 95
            y = -18.0 + (k * 7) % 19 + 3 * math.sin(self.age * 0.03 + k)
            if abs(x) < r:
                surf.fill((24, 66, 92), (round(cx + x), round(cy + y), 4, 1))
                surf.fill((24, 66, 92), (round(cx + x) - 1, round(cy + y) - 1 + self.age // 8 % 2, 1, 2))
        if self.red > 0:
            up = 1 - (1 - self.red) ** 2
            gpu_renderer.draw_circle(surf, (116, 18, 40), (cx, cy), r)
            sun = cy + (1 - up) * 2 * r
            for color, size in (((206, 44, 48), 42), ((246, 92, 62), 38), ((255, 148, 92), 30)):
                gpu_renderer.draw_circle(surf, color, (cx, round(min(sun, cy + 2 * r))), round(size * up))
        super().render_back(surf, offset)

    def lights(self, tick: int) -> list[tuple]:
        x, y, r = self.SUN
        color = tuple(round(a + (b - a) * self.red) for a, b in zip((150, 232, 240), (255, 96, 72)))
        return [*super().lights(tick), (self.x + x, self.y + y, r * 2.3, color, 0.9, 0.16)]


class RedShadow(Guardian):
    x: float
    y: float
    slow: int
    KIND = "deep_warden"
    SIZE = (16, 32)
    HITS = 9
    HITS_PER_PHASE = 3
    PHASES = PHASES
    MOVES = ("iai_low", "iai_high", "stars", "drop", "rush", "mirror")
    OPENERS = frozenset(("iai_low", "iai_high", "mirror"))
    UNHURT = UNHURT | {"vanish", "cut", "plunge"}
    HALL = Sanctum
    GATE = "shadow_gate"
    CRY = "taiko"
    TALKS = ("deep_warden_before", "deep_warden_after")
    SUN = ((14, 40, 68), (96, 196, 222), (214, 248, 250))
    LOOKS = ("deep_warden", "deep_warden_rage", "deep_warden_mirror")
    POSES = ("guard", "idle", "draw", "cut", "sheathe", "leap", "cling", "throw", "plunge", "stuck", "stance", "run",
             "wind", "slash", "stumble", "hurt", "roar", "defeat", "bow")  # fmt: skip
    EFFECTS = ("marker",)
    SOUNDS = ("blade", "sword", "throw", "dash", "smoke", "jump", "land", "taiko", "bell", "gate", "boss_slam",
              "boss_hurt", "boss_defeat")  # fmt: skip
    face_active, face_after = "deep_warden", "deep_warden_free"
    title_signs = ("red", "shadow")

    def __init__(self, game, spec: dict, brain=None):
        super().__init__(game, spec, brain)
        self.line: Optional[int] = None  # LOW or HIGH while it shows
        self.lines: List[int] = []  # the cuts still to come
        self.start = self.x  # where the cut began
        self.mirrors: List[list] = []  # [x, line, state "ready" / "cut" / "gone", frames in it, is it him]
        self.trail: List[tuple] = []  # afterimages: (tick, x, y, picture)
        self.slashed_log = False
        self.cuts: List[list] = []  # traces of cuts: [x0, x1, y, age]
        if self.beaten:
            self.t = THANKS + 2 * LEAVE  # he is through the gate

    # --- helpers ---------------------------------------------------------------
    def _puff(self, x: float, y: float, strength: float = 1.0) -> None:
        for dx, dy in ((-6, 0), (6, -4), (0, -12), (-4, -22), (5, -28)):
            dust.landing(self.game, (x + dx, y + dy), 0.9 * strength)

    def _band(self, x0: float, x1: float, line: int) -> pygame.Rect:
        left, right = min(x0, x1), max(x0, x1)
        half = LINE_HALF[line]
        return pygame.Rect(round(left) - 6, self.floor - LINE_Y[line] - half, round(right - left) + 12, 2 * half)

    def _far_wall(self, player) -> float:
        left = player.rect().centerx > self.arena.centerx
        return self._bounds(self.arena.left if left else self.arena.right)

    def _open(self, state: str) -> None:
        """He stands open: the sign for it, and the calm."""
        spot = min(max(self.x, self.arena.left + 26), self.arena.right - 26)
        emit_popup(self.game, "NOW!", (spot, self.rect().top - 16), GOLD, life=BIG_LIFE)
        self._enter(state)

    def _enter(self, state: str) -> None:
        if state in ("hurt", "defeat", "vanish"):
            self.line, self.lines, self.mirrors = None, [], []
        super()._enter(state)

    def update(self, players) -> None:
        super().update(players)
        for cut in self.cuts:
            cut[3] += 1
        self.cuts = [c for c in self.cuts if c[3] < 16]
        self.trail = [g for g in self.trail if self.tick - g[0] < 12]
        if self.state in ("cut", "plunge", "rush") and self.tick % 2 == 0:
            img, at = self._sprite()
            self.trail.append((self.tick, *at, img))

    # --- iai: one line, one cut ---------------------------------------------------
    def _start_iai(self, player, phase, first: int) -> None:
        other = 1 - first
        self.lines = [[first], [first, other], [first, first, other]][phase.cuts - 1]
        if abs(self.x - self._far_wall(player)) > 30:
            self._hop_away(player, "draw")
        else:
            self._enter("draw")

    def _start_iai_low(self, player, phase) -> None:
        self._start_iai(player, phase, LOW)

    def _start_iai_high(self, player, phase) -> None:
        self._start_iai(player, phase, HIGH)

    def _draw(self, player, phase) -> None:
        if self.t == 0:
            self.flip = self.x > self.arena.centerx  # across the whole hall
            self.line = self.lines.pop(0)
            self._sound("taiko", 0.8)
        first = len(self.lines) == phase.cuts - 1
        if self.t >= (phase.draw if first else phase.again):
            self.start = self.x
            self._sound("sword")
            self._sound("dash", 0.8)
            self._enter("cut")

    def _cut(self, player, phase) -> None:
        to = self._bounds(self.arena.left if self.flip else self.arena.right)
        k = min(1.0, (self.t + 1) / CUT)
        self.x = self.start + (to - self.start) * k
        if k < 1:
            return
        self.cuts.append([self.start, self.x, self.floor - LINE_Y[self.line or 0], 0])
        dust.dash_kick(self.game, (self.x, self.floor), 1 if self.flip else -1)
        self._shake(6)
        self.line = None
        if self.lines:
            self._enter("draw")
        else:
            self._open("sheathe")

    def _sheathe(self, player, phase) -> None:
        if self.t == phase.sheathe - 12:
            self._sound("land", 0.7)  # the blade is home
        if self.t >= phase.sheathe:
            self._enter("rest")

    # --- stars from the walls --------------------------------------------------------
    def _start_stars(self, player, phase) -> None:
        self.again = phase.walls - 1
        self._climb_to(self._far_wall(player))

    def _climb_to(self, x: float) -> None:
        self.jump = (self.x, x, CLIMB, self.y)
        self.flip = x < self.x
        self._sound("jump", 0.8)
        dust.landing(self.game, (self.x, self.y), 0.5)
        self._enter("climb")

    def _climb(self, player, phase) -> None:
        x0, x1, frames, y0 = self.jump
        k = min(1.0, (self.t + 1) / frames)
        y1 = self.floor - CLING_Y
        self.x = x0 + (x1 - x0) * k
        self.y = y0 + (y1 - y0) * k - 18 * 4 * k * (1 - k)
        if k >= 1:
            self.flip = self.x > self.arena.centerx  # back to the wall, he looks into the hall
            self._enter("cling")

    def _cling(self, player, phase) -> None:
        if self.t == phase.aim:
            self._sound("throw")
            r = player.rect()
            hand = (self.x + (-8 if self.flip else 8), self.y - 22)
            middle = math.atan2(r.centery - hand[1], r.centerx - hand[0])
            for k in range(phase.stars):
                a = middle + (k - (phase.stars - 1) / 2) * FAN
                self.game.projectiles.spawn(
                    *hand, math.cos(a) * phase.star, "enemy", vy=math.sin(a) * phase.star, kind="star"
                )
        if self.t >= phase.aim + 22:
            if self.again:
                self.again -= 1
                right = self.x < self.arena.centerx
                self._climb_to(self._bounds(self.arena.right if right else self.arena.left))
            else:
                self._enter("descend")

    def _fall_down(self) -> bool:
        self.y = min(float(self.floor), self.y + 1 + self.t * 0.3)
        return self.y >= self.floor

    def _land(self) -> None:
        dust.landing(self.game, (self.x, self.floor), 0.7)
        self._sound("land", 0.8)

    def _descend(self, player, phase) -> None:
        if self._fall_down():
            self._land()
            self._enter("breath")

    # --- the drop -------------------------------------------------------------------
    def _start_drop(self, player, phase) -> None:
        self.again = phase.drops - 1
        self._vanish_now(player)

    def _vanish_now(self, player) -> None:
        self._puff(self.x, self.y)
        self._sound("smoke")
        self._enter("vanish")

    def _vanish(self, player, phase) -> None:
        stalk = phase.stalk if self.again == phase.drops - 1 else phase.stalk * 2 // 3
        if self.t < stalk - LOCK:
            gap = player.rect().centerx - self.x
            # It is over the hall in no time, then as quick as a run and a half
            speed = 9 if self.t < 14 else STALK_SPEED
            self.x = self._bounds(self.x + max(-speed, min(speed, gap)))
        self.y = float(self.floor - PLUNGE_FROM)
        if self.t >= stalk:
            self._sound("dash")
            self.flip = player.rect().centerx < self.x
            self._enter("plunge")

    def _plunge(self, player, phase) -> None:
        k = min(1.0, (self.t + 1) / PLUNGE)
        self.y = self.floor - PLUNGE_FROM * (1 - k * k)
        if k < 1:
            return
        self._sound("boss_slam", 0.8)
        self._shake(14)
        self._land()
        self.hall.shake()
        self._enter("stuck")

    def _stuck(self, player, phase) -> None:
        if self.again:
            if self.t >= NEXT_DROP:
                self.again -= 1
                self._vanish_now(player)
            return
        if self.phase > 1 and self.t == WAVE_AT:
            self._shake(8)
            self._sound("land")
            for side in (-1, 1):
                self.waves.append(Shockwave(self.x + side * 10, self.floor, side, WAVE))
        if self.t >= phase.stuck:
            self._enter("rest")

    # --- the rush --------------------------------------------------------------------
    def _start_rush(self, player, phase) -> None:
        self.again = phase.slashes
        self.dodged = False
        self._sound("taiko", 0.6)
        self._enter("stance")

    def _stance(self, player, phase) -> None:
        self._face(player)
        if self.t >= phase.stance:
            self._enter("rush")

    def _rush(self, player, phase) -> None:
        self._face(player)
        gap = abs(player.rect().centerx - self.x)
        if gap <= SLASH_AT or self.t >= RUN_MAX:
            self._enter("slash")
            return
        self.x = self._bounds(self.x + (-1 if self.flip else 1) * phase.run)
        if self.t % 9 == 0:
            dust.dash_kick(self.game, (self.x, self.floor), 1 if self.flip else -1)

    def _slash(self, player, phase) -> None:
        if self.t == LUNGE_WARN:
            self._sound("sword")
        if LUNGE_WARN <= self.t < LUNGE_WARN + LUNGE:
            self.x = self._bounds(self.x + (-1 if self.flip else 1) * 2.6)
        if self.t >= LUNGE_WARN + LUNGE + LUNGE_END:
            self.again -= 1
            self._enter("rush" if self.again else "breath")

    def blade(self) -> Optional[pygame.Rect]:
        """What his blade sweeps this frame of a rush."""
        if self.state == "slash" and LUNGE_WARN <= self.t < LUNGE_WARN + LUNGE:
            left = round(self.x) - REACH_X if self.flip else round(self.x)
            return pygame.Rect(left, self.floor - REACH_Y, REACH_X, REACH_Y)
        return None

    def _breath(self, player, phase) -> None:
        if self.t >= phase.breath:
            self._enter("rest")

    def _stumble(self, player, phase) -> None:
        if self.t < 12:
            self.x = self._bounds(self.x + (-1 if self.flip else 1) * 1.6)
        if self.t >= STUMBLE:
            self._enter("rest")

    # --- the mirror -------------------------------------------------------------------
    def _start_mirror(self, player, phase) -> None:
        self._puff(self.x, self.y)
        self._sound("smoke")
        here, there = self._bounds(self.arena.left), self._bounds(self.arena.right)
        if player.rect().centerx < self.arena.centerx:
            here, there = there, here
        spots = (here, there, here + (MIRROR_IN if here < there else -MIRROR_IN))
        true = (self.step * 7 + self.hp) % 3
        lines = ((LOW, HIGH, LOW), (HIGH, LOW, LOW), (LOW, LOW, HIGH))[self.step % 3]
        self.mirrors = [[x, line, "ready", 0, k == true] for k, (x, line) in enumerate(zip(spots, lines))]
        self._enter("mirror")
        self._be_mirror()

    def _be_mirror(self) -> None:
        """He stands where his own mirror does."""
        for x, _, state, _, true in self.mirrors:
            if true and state == "ready":
                self.x, self.y = float(x), float(self.floor)
                self.flip = x > self.arena.centerx

    def _mirror(self, player, phase) -> None:
        for k, m in enumerate(self.mirrors):
            m[3] += 1
            if m[2] == "ready" and self.t == SPLIT + k * EACH:
                m[2], m[3] = "cut", 0
                self._sound("sword")
                self._sound("dash", 0.7)
            elif m[2] == "ready" and self.t == SPLIT + k * EACH - MIRROR_LINE:
                self._sound("taiko", 0.7)
            elif m[2] == "cut" and m[3] >= CUT:
                m[2] = "gone"
                x0, x1 = m[0], self._across(m[0])
                self.cuts.append([x0, x1, self.floor - LINE_Y[m[1]], 0])
                self._shake(5)
                if m[4]:
                    self.x = x1
                    self.flip = x1 > self.arena.centerx
                else:
                    self._puff(x1, self.floor, 0.6)
        if all(m[2] == "gone" for m in self.mirrors):
            self.mirrors = []
            self._open("sheathe")

    def _across(self, x: float) -> float:
        """The wall a cut from `x` ends at."""
        return self._bounds(self.arena.right if x < self.arena.centerx else self.arena.left)

    def _mirror_x(self, m: list) -> float:
        k = min(1.0, (m[3] + 1) / CUT) if m[2] == "cut" else 0.0
        return m[0] + (self._across(m[0]) - m[0]) * k

    # --- hits -------------------------------------------------------------------------
    def strike(self) -> bool:
        if self.state == "mirror" and self.t < 20:
            return False  # still in the smoke
        x, mirrors = self.x, self.mirrors
        if not super().strike():
            return False
        for m in mirrors:
            if not m[4]:
                self._puff(self._mirror_x(m), self.floor, 0.6)
        self.x = x
        self.waves.clear()  # a blow that lands stills the floor
        return True

    def _hop_away(self, player, after: str) -> None:
        super()._hop_away(player, after)
        self.jump = (*self.jump[:2], HOP, HOP_HEIGHT + 14)

    def _hurt(self, player, phase) -> None:
        before = self.state
        super()._hurt(player, phase)
        if before != self.state == "roar" and self.raging:
            self.hall.turning = True

    def _touch(self, player) -> None:
        r, me = player.rect(), self.rect()
        dashing = abs(player.dashing) >= DASH_MIN_ACTIVE_ABS
        hidden = self.state in ("vanish", "wait")
        if r.colliderect(me) and not hidden:
            feet = self._feet.get(id(player), r.bottom)
            if dashing and self.state in ("cut", "rush", "slash"):
                self._substitute(player)
            elif dashing or player.star_timer > 0:
                self.strike()
            elif feet <= self._head + STOMP_MARGIN and player.velocity[1] > 0 and self.state != "plunge":
                if self.strike():
                    self._sound("stomp")
                    player.velocity[1] = STOMP_BOUNCE_VELOCITY
                    player.kick_side = 0
                    player.air_time = 5
            elif self.state == "plunge":
                player.take_hit("deep_warden", me.centerx)
        if dashing:
            for m in self.mirrors:  # one that is not him bursts
                if not m[4] and m[2] == "ready" and self.t >= 20:
                    if r.colliderect((round(m[0]) - 9, self.floor - 32, 18, 32)):
                        m[2] = "gone"
                        self._puff(m[0], self.floor)
                        self._sound("smoke")
            return
        if self.state == "cut" and r.colliderect(self._band(self.start, self.x, self.line or 0)):
            player.take_hit("deep_warden", self.start)
        for m in self.mirrors:
            if m[2] == "cut" and r.colliderect(self._band(m[0], self._mirror_x(m), m[1])):
                player.take_hit("deep_warden", m[0])
        blade = self.blade()
        if blade is not None and r.colliderect(blade):
            player.take_hit("deep_warden", self.x)
        for wave in self.waves:
            if r.colliderect(wave.rect()):
                player.take_hit("shockwave", wave.x)

    def _substitute(self, player) -> None:
        """He cut a log. In a rush he stumbles over it."""
        rushing = self.state in ("rush", "slash")
        if not self.dodged:
            super()._substitute(player)
            self.slow = max(self.slow, SLOW // 2)
            if rushing:
                self._sound("boss_hurt", 0.7)
                self._open("stumble")

    def _attack(self, attack: str, player) -> None:
        self.dodged = False
        super()._attack(attack, player)

    # --- the end: he falls back through the gate -------------------------------------------
    def _defeat(self, player, phase) -> None:
        self._fall()
        if self.t == 1:
            self.flash = 4
            self._shake(20)
            self.hall.light_all(DARK)
            self.hall.turning = False
        if self.t < DEFEAT:
            lamp, rest = divmod(self.t - 44, 9)
            if rest == 0 and 0 <= lamp < len(self.hall.LAMPS):
                self.hall.light(lamp, WARM)
            return
        self._sound("bell")
        self._spill_coins()
        self._enter("gone")

    @property
    def leaving(self) -> float:
        """How far he is on his way through the gate, 0 to 1."""
        return min(1.0, max(0.0, (self.t - THANKS - 12) / LEAVE)) if self.state == "gone" else 0.0

    @property
    def camera(self) -> Optional[tuple]:
        if self.state == "gone" and self.t <= THANKS + LEAVE // 2:
            return self.arena.center
        return super().camera

    # --- drawing (looks only) -----------------------------------------------------------------
    def _pose(self) -> tuple[str, int]:
        t, s = self.t, self.state
        if s in ("wait", "intro"):
            return "guard", self.tick // 14
        if s == "gone":
            return ("leap", 0) if self.leaving > 0 else ("bow", self.tick // 40)
        if s == "slash":
            return ("wind", 0) if t < LUNGE_WARN else ("slash", 0 if t < LUNGE_WARN + LUNGE else 1)
        if s == "cling":
            phase = self.PHASES[self.phase - 1]
            return ("throw", 0) if t >= phase.aim else ("cling", t // 6)
        if s in ("climb", "hop"):
            return "leap", t // 6 % 2
        if s == "descend":
            return "leap", 1
        if s == "breath":
            return "idle", t // 6
        if s == "mirror":
            true = next((m for m in self.mirrors if m[4]), None)
            return ("cut", 0) if true is not None and true[2] == "cut" else ("draw", t // 8)
        speed = {"rest": 8, "draw": 8, "run": 4, "rush": 4, "sheathe": 26, "stumble": 9, "defeat": 16, "roar": 6}
        name = str({"rest": "idle", "rush": "run"}.get(s, s))
        return name, t // speed.get(s, 8)

    def _look(self) -> str:
        return "deep_warden_rage" if self.raging and self.fighting else "deep_warden"

    def _picture(self, look: str, pose: str, frame: int, flip: bool) -> pygame.Surface:
        images = self.game.assets[f"boss/{look}/{pose}"]
        # (the blade is put away once; everything else goes round)
        img = images[min(max(0, frame), len(images) - 1) if pose == "sheathe" else max(0, frame) % len(images)]
        return flip_x(img) if flip else img

    def _sprite(self) -> tuple[pygame.Surface, tuple]:
        img = self._picture(self._look(), *self._pose(), self.flip)
        x = round(self.x) - img.get_width() // 2
        if self.state == "draw" and self.line is not None and self.t > 20:
            x += self.tick // 2 % 2
        return img, (x, round(self.y) - img.get_height())

    def _line_age(self) -> list:
        """The lines that show now: (from x, LOW or HIGH, how close the cut is, 0 to 1)."""
        out = []
        if self.state == "draw" and self.line is not None:
            phase = self.PHASES[self.phase - 1]
            total = phase.draw if len(self.lines) == phase.cuts - 1 else phase.again
            out.append((self.x, self.line, self.t / total))
        for k, m in enumerate(self.mirrors):
            left = SPLIT + k * EACH - self.t
            if m[2] == "ready" and 0 < left <= MIRROR_LINE:
                out.append((m[0], m[1], 1 - left / MIRROR_LINE))
        return out

    def lights(self) -> list:
        if self.finishing:
            return [(*self.arena.center, 900, (255, 255, 255), 1.0, 0.0)]
        out = self.hall.lights(self.tick)
        color = (255, 96, 72)
        for x, line, k in self._line_age():
            out.append((x, self.floor - LINE_Y[line], 30 + 20 * k, color, 0.5 + 0.4 * k, 0.2 * k))
        out += [(w.x, self.floor - 8, 40, color, 0.6, 0.25) for w in self.waves]
        return out

    def _render_line(self, surf, offset, x: float, line: int, k: float) -> None:
        """A thread of light where the blade will go; a low one on the floor, a high one at the head."""
        left, right = self.arena.left - offset[0], self.arena.right - offset[0]
        y = self.floor - LINE_Y[line] - offset[1]
        grown = min(1.0, k * 2.6)
        from_left = x < self.arena.centerx
        if from_left and x > self.arena.left + 40:  # the third mirror: nothing happens behind him
            left = round(x) - offset[0]
        elif not from_left and x < self.arena.right - 40:
            right = round(x) - offset[0]
        length = round((right - left) * grown)
        start = left if from_left else right - length
        late = k > 0.72
        color = WHITE if late and self.tick // 2 % 2 else (255, 92, 74)
        surf.fill(color, (start, y, length, 2 if late else 1))
        # Ticks that point away from the safe side: up from a low line, down from a high one
        for n in range(1, 10):
            tx = left + n * 32
            if start <= tx < start + length:
                for i in range(3):
                    way = -1 if line == LOW else 1
                    surf.fill(color, (tx - 2 + i, y + way * (3 - i + 1), 5 - 2 * i, 1))

    def render(self, surf, offset=(0, 0)) -> None:
        for coin, _, vy, bounces in self.coins:
            if vy < 0 and bounces == 3:
                coin.render(surf, offset)
        for x, line, k in self._line_age():
            self._render_line(surf, offset, x, line, k)
        for tick, x, y, img in self.trail:
            ghost = afterimage(img, round(150 * (1 - (self.tick - tick) / 12)))
            surf.blit(ghost, (x - offset[0], y - offset[1]))
        if self.state == "vanish":
            phase = self.PHASES[self.phase - 1]
            stalk = phase.stalk if self.again == phase.drops - 1 else phase.stalk * 2 // 3
            locked = self.t >= stalk - LOCK
            mark = self.game.assets["boss/marker"][self.tick // (3 if locked else 8) % 2]
            at = (round(self.x) - mark.get_width() // 2, self.floor - mark.get_height() + 4)
            if locked or self.t // 3 % 2 or self.t > 14:
                surf.blit(mark, (at[0] - offset[0], at[1] - offset[1]))
        elif self.state == "mirror":
            self._render_mirrors(surf, offset)
        elif self.leaving < 1:
            self._render_him(surf, offset)
        if self.log is not None and (self.log[4] < 54 or self.log[4] % 2):
            turned = _turned(self.game.assets["boss/log"][0], self.log[4] // 7 % 4 if self.log[4] < 40 else 1)
            at = (round(self.log[0]) - turned.get_width() // 2, round(self.log[1]) - turned.get_height())
            surf.blit(turned, (at[0] - offset[0], at[1] - offset[1]))
        crests = self.game.assets["boss/wave_rage"]
        for wave in self.waves:
            crest = crests[wave.age // 4 % len(crests)]
            if wave.direction < 0:
                crest = flip_x(crest)
            at = (round(wave.x) - crest.get_width() // 2 - offset[0], self.floor - crest.get_height() - offset[1])
            surf.blit(crest, at)

    def _render_him(self, surf, offset) -> None:
        img, (x, y) = self._sprite()
        if self.flash:
            img = white_silhouette(img)
        k = self.leaving
        if k > 0:  # a leap back into the light; there he is only a shadow, and then not even that
            sx, sy, _ = self.hall.SUN
            x += (self.hall.x + sx - self.x) * k
            y += (self.hall.y + sy + 20 - self.y) * k - 50 * k * (1 - k)
            img = afterimage(silhouette(img, (10, 20, 38)), round(255 * min(1.0, 2.2 * (1 - k))))
        if not (self.blinking and self.t // 4 % 2):
            surf.blit(img, (round(x) - offset[0], round(y) - offset[1]))

    def _render_mirrors(self, surf, offset) -> None:
        for m in self.mirrors:
            if m[2] == "gone" or (self.t < 20 and self.t // 2 % 2):
                continue
            x = self._mirror_x(m)
            pose, frame = ("cut", 0) if m[2] == "cut" else ("draw", self.t // 8)
            look = self._look() if m[4] else "deep_warden_mirror"
            img = self._picture(look, pose, frame, m[0] > self.arena.centerx)
            at = (round(x) - img.get_width() // 2 - offset[0], self.floor - img.get_height() - offset[1])
            surf.blit(img, at)

    def render_over(self, surf, offset=(0, 0)) -> None:
        """Over the ninja: the traces of his cuts, then those of the ninja's."""
        for x0, x1, y, age in self.cuts:
            k = age / 16
            middle, length = (x0 + x1) / 2 - offset[0], (x1 - x0) * 1.06
            for color, wide in ((CUT_RIM, 1.6), (WHITE, 1.0)):
                flat_cut(surf, color, middle, y - offset[1], length, 6 * wide * (1 - k), k * 0.8)
        blade = self.blade()
        if blade is not None or (self.state == "slash" and self.t < LUNGE_WARN + LUNGE + 5 and self.t >= LUNGE_WARN):
            k = (self.t - LUNGE_WARN) / (LUNGE + 5)
            side = -1 if self.flip else 1
            tilt = (0.5, -0.5)[self.again % 2] * side
            x, y = self.x + side * 20 - offset[0], self.floor - 15 - offset[1]
            for color, wide in ((CUT_RIM, 1.6), (WHITE, 1.0)):
                draw_cut(surf, color, x, y, tilt, side * 46, 7 * wide * (1 - k), k * 0.6)
        super().render_over(surf, offset)


def flat_cut(surf, color, x: float, y: float, length: float, width: float, start: float) -> None:
    """A cut without a bow, straight across the hall."""
    left = x - length / 2 + start * length
    right = x + length / 2
    half = width / 2
    if half > 0.3:
        points = ((left, y), ((left + right) / 2, y - half), (right, y), ((left + right) / 2, y + half))
        gpu_renderer.draw_polygon(surf, color, points)


__all__ = ["PHASES", "RedShadow", "Sanctum"]
