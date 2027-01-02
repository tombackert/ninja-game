"""Boss fights: one big enemy in an arena of its own.

A map with a boss names him in `map_data["boss"]` (tiles):

    {"kind": "gatekeeper", "arena": [x0, y0, x1, y1], "gates": [[x, y0, y1], [x, y0, y1]]}

`arena` is the hall's air (its floor is the row under y1). The first gate is
the way in, the second the way out; they, the hall's roof and its walls
(scripts/shrine_hall.py) are drawn and made solid here (Tilemap.set_barrier),
not by tiles of the map. The way out is shut until the boss is beaten. Once the
ninja stands clear of the way in, it falls shut behind them, the camera holds
the hall, the lanterns light up one by one, the two talk (scripts/story.py)
and the fight begins.

The Gatekeeper is an oni with an iron club, bound by the Red Clan's paper seal
on his brow. He takes HITS hits, HITS_PER_PHASE to a phase, and repeats the
phase's cycle of attacks (`Phase.cycle`):

    slam    crouches, leaps onto where the ninja stood (a marker shows the
            spot) and sends a shockwave along the floor to each side: jump it
    throw   throws a fan of stars in arcs that land at fixed distances
    flames  calls ghost fire: blue sparks on the floor show where pillars of it
            will rise, `Phase.flames` times, each time in the gaps of the last
    charge  paws the ground, then storms across the hall. Jump over him or
            dash through him (he only hits a log): he runs into the wall and
            is dazed

A hit counts at any time of the fight: a dash, a landing on his head, a blade
or a shot. It breaks off what he is doing. No other counts while he reels from
it (UNHURT) and while he then hops away, blinking (`Boss.blinking`): else a
ninja could land on his head again and again until he is beaten. Any other touch
costs a life, except where he recovers or sits dazed (HARMLESS). From phase to
phase he is faster; in the last the lanterns burn with ghost light, he leaps
twice and turns round once to charge again, and a heart drops into the hall.
The last hit burns the seal: he kneels, bows and opens the way.

`Boss.update` is part of `Game.step()`: fixed timings and the ninja's
position, no random numbers. Dust, chips and shaking draw from Python's
`random` like scripts/dust.py. A respawn sets the fight up anew
(`Game._load_level`); once beaten he stays beaten for the run.
"""

from __future__ import annotations

import math
import random as _rand
from dataclasses import dataclass
from typing import Any, List, Optional

import pygame

from scripts import dust, gpu_renderer, hd, story
from scripts.combat_fx import silhouette, white_silhouette
from scripts.constants import DASH_MIN_ACTIVE_ABS, STOMP_BOUNCE_VELOCITY, STOMP_MARGIN
from scripts.entities import flip_x
from scripts.shrine_hall import DARK, GHOST, LANTERNS, WARM, Hall
from scripts.spark import Spark
from scripts.world_feedback import BIG_LIFE, GOLD, WHITE, emit_popup

W, H = 26, 36  # hitbox (px); the sprite is larger (tools/gen_boss_art.py)
HITS = 6
HITS_PER_PHASE = 2


@dataclass(frozen=True)
class Phase:
    """The attacks of a phase and their timing (frames; speeds in px a frame)."""

    cycle: tuple
    rest: int  # stands between two attacks
    crouch: int  # warning before a leap ...
    leap: int  # ... and the time in the air
    recover: int  # stands harmless after a slam or a throw
    wave: float  # speed of the shockwaves
    aim: int  # warning before a throw
    stars: int
    wind_up: int  # warning before a charge ...
    charge: float  # ... and its speed
    dazed: int  # sits at the wall after a charge
    flames: int = 0  # how often ghost fire rises


PHASES = (
    Phase(("slam", "charge"), 44, 38, 46, 46, 1.7, 34, 0, 50, 3.0, 200),
    Phase(("slam", "throw", "charge"), 34, 32, 42, 38, 2.0, 32, 3, 42, 3.4, 185),
    Phase(("slam", "flames", "charge"), 24, 26, 38, 30, 2.3, 26, 5, 36, 3.8, 175, 3),
)
LAST = len(PHASES)

# His entrance, in frames from the falling gate: a lantern lights up every
# LAMP frames, he opens his eyes at WAKE and attacks after INTRO. After a
# respawn all of it takes INTRO_AGAIN
INTRO, INTRO_AGAIN = 214, 40
LAMP_FROM, LAMP, TALK_AT, WAKE = 30, 13, 116, 124
ROAR = 64  # a new phase
HURT = 40
TURN = 26  # between the two charges of the last phase
CHARGE_LOCK = 14  # he no longer turns to the ninja this long before he charges
CHARGE_ROOM = 84  # px: closer than this he first hops to the far side
LEAP_HEIGHT, HOP_HEIGHT, HOP = 84, 34, 34
FALLING = 0.55  # share of a leap after which he comes down
STAR_SPEEDS = (1.3, 2.0, 2.8, 0.7, 3.5)  # the fan; the first `Phase.stars` of them
STAR_LIFT, STAR_GRAVITY = -1.2, 0.06
FINISH = 58  # the picture of the last blow holds this long
DEFEAT = 104  # from the last hit until he is free
THANKS = 130  # until he speaks after that: the last coin lies still. Then he opens the gates
SLOW = 22  # frames in slow motion (half speed) after a hit, less after a dodged charge
FLAME_GAP = 64  # px between two pillars of ghost fire
FLAME_WARN, FLAME_BURN = 48, 34  # sparks on the floor, then the fire
FLAME_EVERY = 60  # frames from one row of them to the next
FLAME_W, FLAME_H = 14, 50
COINS, BOUNCES = 30, 3  # the shower at the end; how often a coin bounces
FALL = 0.3  # how fast he comes down when he is hit in the air (px a frame, each frame)
GRACE = 24  # who stood in him while he was harmless has this long to step aside

WAVE_W, WAVE_H = 10, 12
INK = (26, 8, 22)
CUT_PARTS = 10  # straight pieces a blade's trace is drawn with
CUT_BOW = 0.12  # how far a cut bows, a share of its length
CUT_RIM = (255, 190, 150)  # light around the white blade (never red: the game shows no blood)

# His pictures: data/images/entities/boss/<look>/<pose> (tools/gen_boss_art.py)
LOOKS = ("gatekeeper", "gatekeeper_rage")
POSES = (
    "guard", "idle", "roar", "crouch", "rise", "fall", "slam", "aim", "throw", "wind_up", "charge", "turn", "dazed",
    "hurt", "defeat", "call", "bow",
)  # fmt: skip
EFFECTS = ("gate", "wave", "wave_rage", "marker", "daze", "ghost", "spark", "log", "lantern")

SOUNDS = (
    "boss_roar", "boss_leap", "boss_slam", "boss_charge", "boss_hurt", "boss_defeat", "gate", "taiko", "bell",
    "ghost_fire", "blade", "smoke",
)  # fmt: skip

# States in which he does not hurt on touch
HARMLESS = {"wait", "intro", "recover", "hop", "turn", "dazed", "hurt", "roar", "defeat", "gone"}
# ... and in which no hit counts (nor does one while he is `blinking`)
UNHURT = {"wait", "intro", "hurt", "roar", "defeat", "gone"}

GATE_FRAMES = 14  # a gate falls shut in this time and rises in three times it


class Gate:
    """A gate of the hall in column `x`, tiles y0..y1: solid from the moment it
    starts to fall until it starts to rise."""

    def __init__(self, tilemap, span, shut: bool):
        x, y0, y1 = span
        self.tilemap = tilemap
        self.cells = [(x, y) for y in range(y0, y1 + 1)]
        self.rect = pygame.Rect(x * 16, y0 * 16, 16, (y1 - y0 + 1) * 16)
        self.shut = shut
        self.drop = 1.0 if shut else 0.0  # how far it is down
        tilemap.set_barrier(self.cells, shut)

    def set(self, shut: bool) -> None:
        self.shut = shut
        self.tilemap.set_barrier(self.cells, shut)

    def update(self) -> bool:
        """Move on; True in the frame it hits the floor."""
        before = self.drop
        if self.shut:
            self.drop = min(1.0, self.drop + 1 / GATE_FRAMES)
        else:
            self.drop = max(0.0, self.drop - 1 / (3 * GATE_FRAMES))
        return self.shut and before < 1.0 <= self.drop

    def render(self, surf, image, offset) -> None:
        if self.drop > 0:
            y = self.rect.y - round((1 - self.drop * self.drop) * self.rect.h)
            surf.blit(image, (self.rect.x - offset[0], y - offset[1]))


class Shockwave:
    """A crest of dust running along the floor until it meets the wall."""

    def __init__(self, x: float, floor: int, direction: int, speed: float):
        self.x, self.floor, self.direction, self.speed = x, floor, direction, speed
        self.age = 0

    def rect(self) -> pygame.Rect:
        return pygame.Rect(round(self.x) - WAVE_W // 2, self.floor - WAVE_H, WAVE_W, WAVE_H)

    def update(self, left: int, right: int) -> bool:
        self.age += 1
        self.x += self.direction * self.speed
        return not left + WAVE_W // 2 < self.x < right - WAVE_W // 2


class GhostFire:
    """A pillar of ghost fire at `x`: a spark on the floor, then the flame."""

    def __init__(self, x: float, floor: int):
        self.x, self.floor = x, floor
        self.age = 0

    @property
    def burning(self) -> bool:
        return FLAME_WARN <= self.age < FLAME_WARN + FLAME_BURN - 6  # (it dies down harmless)

    def rect(self) -> pygame.Rect:
        return pygame.Rect(round(self.x) - FLAME_W // 2, self.floor - FLAME_H, FLAME_W, FLAME_H)

    def update(self) -> bool:
        self.age += 1
        return self.age >= FLAME_WARN + FLAME_BURN


class Slash:
    """The trace of a blow: a white crescent that thins out (looks only)."""

    LIFE = 14

    def __init__(self, x: float, y: float, angle: float, length: float):
        self.x, self.y, self.angle, self.length = x, y, angle, length
        self.age = 0

    def render(self, surf, offset) -> None:
        k = self.age / self.LIFE
        x, y = self.x - offset[0], self.y - offset[1]
        for color, wide in ((CUT_RIM, 1.5), (WHITE, 1.0)):
            draw_cut(surf, color, x, y, self.angle, self.length, 7 * wide * (1 - k), k * 0.7)


def draw_cut(surf, color, x: float, y: float, angle: float, length: float, width: float, start: float = 0.0) -> None:
    """A blade's trace through (x, y): from `start` (0..1) of its `length` on, bowed and pointed at both ends."""
    ux, uy = math.cos(angle), math.sin(angle)
    before = None
    for i in range(CUT_PARTS + 1):
        t = start + (1 - start) * i / CUT_PARTS
        along = (t - 0.5) * length
        bow = math.sin(t * math.pi) * abs(length) * CUT_BOW
        half = math.sin(i / CUT_PARTS * math.pi) * width / 2
        edge = []
        for across in (-half - bow, half - bow):
            edge.append((x + ux * along - uy * across, y + uy * along + ux * across))
        if before is not None:  # (piece by piece: the GPU fills only convex shapes)
            gpu_renderer.draw_polygon(surf, color, (before[0], edge[0], edge[1], before[1]))
        before = edge


class Boss:
    """The Gatekeeper, and what every boss after him shares (scripts/guardians)."""

    SIZE = (W, H)
    HITS = HITS
    HITS_PER_PHASE = HITS_PER_PHASE
    PHASES: tuple = PHASES
    HARMLESS = HARMLESS
    UNHURT = UNHURT
    HALL: type = Hall
    TALKS = ("boss_before", "boss_after")
    CRY = "boss_roar"  # when he wakes, and when a phase begins
    step_sfx = "step_wood"  # the ninja's feet on the hall's boards
    GATE = "gate"  # the picture of his gates
    BROW = (8, 30)  # the seal on it: px before him, and over the floor
    FINISH_POSE = "hurt"  # his picture when the last blow is held
    SUN = ((108, 14, 34), (226, 58, 48), (255, 132, 78))  # the picture of the last blow: sky, sun, its heart

    def __init__(self, game, spec: dict):
        self.game = game
        self.kind = spec["kind"]
        x0, y0, x1, y1 = spec["arena"]
        self.arena = pygame.Rect(x0 * 16, y0 * 16, (x1 - x0 + 1) * 16, (y1 - y0 + 1) * 16)
        self.beaten = getattr(game, "boss_beaten", False)
        way_in, way_out = spec["gates"]
        self.way_in = Gate(game.tilemap, way_in, False)
        self.way_out = Gate(game.tilemap, way_out, not self.beaten)
        self.hall = self.HALL(game, spec["arena"])
        self.floor = self.arena.bottom
        self.x = float(self.arena.right - 72)  # his middle ...
        self.y = float(self.floor)  # ... and his feet
        self.flip = True  # he looks at the way in
        self.hp = self.HITS
        self.state = "gone" if self.beaten else "wait"
        self.t = 0  # frames in this state
        self.tick = 0
        self.step = 0  # place in the phase's cycle
        self.attack = ""  # the attack he began last
        self.waves: List[Shockwave] = []
        self.flames: List[GhostFire] = []
        self.slow = 0  # frames of slow motion left
        self.dodged = False  # the ninja left him a log in this charge
        self.log: Optional[list] = None  # [x, y, vx, vy, age]
        self.slashes: List[Slash] = []
        self.finish_side = 1  # which way the last blow goes
        self.title = 0  # frames his name shows (scripts/story.py)
        self.flash = 0  # frames he shows white after a hit
        self.grace = 0  # frames in which touching him is still harmless (GRACE)
        self.again = 0  # leaps or charges still to come in this attack
        self.after = "rest"  # what follows a hop
        self.shaken = False  # from a hit until he stands again
        self.jump = (self.x, self.x, 1, 0.0)  # from, to, frames, height of a leap or hop
        self.coins: List[list] = []  # [coin, vx, vy, bounces left] of the shower
        self._feet: dict = {}  # the players' feet a frame ago, to tell a landing from a touch
        self._head = self.rect().top
        if self.beaten:
            self.t = THANKS + 1  # he has said it already
            self.hall.light_all(WARM)

    # --- what others ask -----------------------------------------------------
    @property
    def phase(self) -> int:
        """1 to the last, by the hits he has left."""
        return len(self.PHASES) - (max(1, self.hp) - 1) // self.HITS_PER_PHASE

    @property
    def raging(self) -> bool:
        """He is in his last phase."""
        return self.phase == len(self.PHASES)

    @property
    def fighting(self) -> bool:
        """From the shut gate to his last hit."""
        return self.state not in ("wait", "defeat", "gone")

    @property
    def blinking(self) -> bool:
        """He hops away from a hit: no other counts until he is down."""
        return self.state == "hop" and self.shaken

    @property
    def awake(self) -> bool:
        """He has opened his eyes: the bar shows and the boss music plays."""
        met = getattr(self.game, "boss_met", False)
        return self.fighting and (self.state != "intro" or met or self.t >= WAKE)

    @property
    def finishing(self) -> bool:
        """The picture holds the last blow (render_over)."""
        return self.state == "defeat" and self.t <= 0 and self.game.hitstop > 0

    @property
    def camera(self) -> Optional[tuple]:
        """What the camera holds on to instead of the ninja (px), or None."""
        thanks = self.state == "gone" and self.t <= THANKS
        return self.arena.center if self.fighting or self.state == "defeat" or thanks else None

    def rect(self) -> pygame.Rect:
        w, h = self.SIZE
        return pygame.Rect(round(self.x) - w // 2, round(self.y) - h, w, h)

    # --- the fight -----------------------------------------------------------
    def update(self, players) -> None:
        """One tick, after the players moved (Game.step)."""
        self.tick += 1
        self.flash = max(0, self.flash - 1)
        if self.state in self.HARMLESS:
            self.grace = GRACE
        else:
            self.grace = 0 if self.state in ("leap", "charge") else max(0, self.grace - 1)
        if self.way_in.update():
            self._shake(10)
        self.way_out.update()
        self._drop_coins()
        self.hall.update()
        self._effects()
        if self.state == "gone":
            self.t += 1
            if self.t == THANKS:
                story.say(self.game, self.TALKS[1])
            elif self.t == THANKS + 1:
                self.way_in.set(False)
                self.way_out.set(False)
                self._sound("gate")
            return
        player = self.game.player
        if not self.game.dead:
            getattr(self, "_" + self.state)(player, self.PHASES[self.phase - 1])
            self.t += 1
        self.waves = [w for w in self.waves if not w.update(self.arena.left, self.arena.right)]
        self.flames = [f for f in self.flames if not f.update()]
        if not self.game.dead and self.state != "wait":
            for p in players:
                self._touch(p)
            if self.game.projectiles.destroy_in_rect(self.rect(), owner="player"):
                self.strike()
        self._feet = {id(p): p.rect().bottom for p in players}
        self._head = self.rect().top

    def _effects(self) -> None:
        """Slow motion, his name, the log and the traces of blows."""
        if self.slow:
            self.slow -= 1
            if self.slow % 2 and not self.game.dead:
                self.game.hitstop = max(1, self.game.hitstop)
        if self.title:
            self.title += 1
        for slash in self.slashes:
            slash.age += 1
        self.slashes = [s for s in self.slashes if s.age < Slash.LIFE]
        if self.log is not None:
            x, y, vx, vy, age = self.log
            vy += 0.22
            y += vy
            if y > self.floor and vy > 0:
                y, vy = float(self.floor), -vy * 0.45
            self.log = [x + vx, y, vx * 0.98, vy, age + 1] if age < 70 else None

    def _enter(self, state: str) -> None:
        self.state, self.t = state, -1  # (update counts on to 0)

    def _face(self, player) -> None:
        self.flip = player.rect().centerx < self.x

    def _bounds(self, x: float) -> float:
        half = self.SIZE[0] / 2 + 1
        return min(max(x, self.arena.left + half), self.arena.right - half)

    def _wait(self, player, phase) -> None:
        r = player.rect()
        if r.left >= self.way_in.rect.right + 4 and self.arena.colliderect(r):
            self.way_in.set(True)
            self._sound("gate")
            if getattr(self.game, "boss_met", False):
                self.hall.light_all(WARM)
            self._enter("intro")

    def _intro(self, player, phase) -> None:
        seen = getattr(self.game, "boss_met", False)
        if self.t == (0 if seen else WAKE):
            self._sound(self.CRY)
            self._shake(26)
            self.hall.shake()
            self.title = 0 if seen else 1
        if not seen:
            lamp, rest = divmod(self.t - LAMP_FROM, LAMP)
            if rest == 0 and 0 <= lamp < len(LANTERNS):
                # From both ends of the hall to him, with a drum
                self.hall.light((0, 5, 1, 4, 2, 3)[lamp], WARM)
                self._sound("taiko")
            if self.t == TALK_AT:
                story.say(self.game, self.TALKS[0])
        if self.t >= (INTRO_AGAIN if seen else INTRO):
            self.game.boss_met = True
            self._enter("rest")

    def bar_filled(self) -> float:
        """How far his health bar has filled up at the start of the fight (0..1)."""
        if self.state != "intro":
            return 1.0
        start, end = (0, INTRO_AGAIN) if getattr(self.game, "boss_met", False) else (WAKE, INTRO)
        return min(1.0, max(0.0, (self.t - start) / ((end - start) * 0.8)))

    def _rest(self, player, phase) -> None:
        self._face(player)
        if self.t < phase.rest:
            return
        self._attack(phase.cycle[self.step % len(phase.cycle)], player)

    def _attack(self, attack: str, player) -> None:
        """Begin an attack with its warning."""
        self.step += 1
        self.attack = attack
        self.again = 1 if self.raging and attack in ("slam", "charge") else 0
        if attack == "slam":
            self._enter("crouch")
        elif attack == "throw":
            self._enter("aim")
        elif attack == "flames":
            self._sound("boss_roar", 0.6)
            self._enter("call")
        elif abs(player.rect().centerx - self.x) < CHARGE_ROOM:
            self._hop_away(player, "wind_up")
        else:
            self._enter("wind_up")

    # The leap and its shockwaves
    def _crouch(self, player, phase) -> None:
        self._face(player)
        if self.t >= phase.crouch:
            self._sound("boss_leap")
            dust.landing(self.game, (self.x, self.floor), 0.5)
            self.jump = (self.x, self._bounds(player.rect().centerx), phase.leap, LEAP_HEIGHT)
            self._enter("leap")

    def _fly(self) -> bool:
        """Follow the arc of `jump`; True once he is down."""
        x0, x1, frames, height = self.jump
        k = min(1.0, (self.t + 1) / frames)
        self.x = x0 + (x1 - x0) * k
        self.y = self.floor - height * 4 * k * (1 - k)
        return k >= 1.0

    def _leap(self, player, phase) -> None:
        if not self._fly():
            return
        self._sound("boss_slam")
        self._shake(18)
        dust.landing(self.game, (self.x - 8, self.floor), 1.0)
        dust.landing(self.game, (self.x + 8, self.floor), 1.0)
        self.hall.shake()
        for side in (-1, 1):
            self.waves.append(Shockwave(self.x + side * (W // 2 + 2), self.floor, side, phase.wave))
        self._enter("recover")

    def _recover(self, player, phase) -> None:
        if self.t >= phase.recover:
            if self.again and self.attack == "slam":
                self.again -= 1
                self._enter("crouch")
            else:
                self._enter("rest")

    def _hop_away(self, player, after: str) -> None:
        """To the side of the hall that is farther from the ninja, harmless on the way."""
        left = player.rect().centerx > self.arena.centerx
        to = self._bounds(self.arena.left if left else self.arena.right)
        self.after = after
        self.jump = (self.x, to, HOP, HOP_HEIGHT)
        self.flip = to < self.x
        self._sound("boss_leap")
        self._enter("hop")

    def _hop(self, player, phase) -> None:
        if self._fly():
            dust.landing(self.game, (self.x, self.floor), 0.6)
            self._face(player)
            self._enter(self.after)
            self.shaken = False

    # The stars
    def _aim(self, player, phase) -> None:
        self._face(player)
        if self.t >= phase.aim:
            side = -1 if self.flip else 1
            self._sound("throw")
            for speed in STAR_SPEEDS[: phase.stars]:
                self.game.projectiles.spawn(
                    self.x + side * 14,
                    self.y - 30,
                    side * speed,
                    "enemy",
                    vy=STAR_LIFT,
                    gravity=STAR_GRAVITY,
                    kind="star",
                )
            self._enter("recover")
            self.again = 0

    # The ghost fire
    def _call(self, player, phase) -> None:
        self._face(player)
        volley, rest = divmod(self.t, FLAME_EVERY)
        if volley >= phase.flames:
            if not self.flames:
                self._enter("rest")
            return
        if rest == 0:
            self._light_floor(player.rect().centerx if volley == 0 else self._last_fire + FLAME_GAP / 2)
        elif rest == FLAME_WARN and self.flames:
            self._sound("ghost_fire")
            self._shake(8)

    _last_fire = 0.0  # where one pillar of the last volley stood

    def _light_floor(self, x: float) -> None:
        """Sparks for a row of pillars, one of them at `x`."""
        self._last_fire = x
        left, right = self.arena.left + 10, self.arena.right - 10
        x -= (x - left) // FLAME_GAP * FLAME_GAP
        while x <= right:
            self.flames.append(GhostFire(x, self.floor))
            x += FLAME_GAP

    # The charge
    def _wind_up(self, player, phase) -> None:
        if self.t < phase.wind_up - CHARGE_LOCK:
            self._face(player)
        if self.t % 12 == 4:
            dust.dash_kick(self.game, (self.x, self.floor), 1 if self.flip else -1)
            self._sound("land", 0.8)
        if self.t >= phase.wind_up:
            self._start_charge()

    def _start_charge(self) -> None:
        self.dodged = False
        self._sound("boss_charge")
        self._enter("charge")

    def _charge(self, player, phase) -> None:
        side = -1 if self.flip else 1
        to = self.x + side * phase.charge
        self.x = self._bounds(to)
        if self.t % 5 == 0:
            dust.dash_kick(self.game, (self.x - side * 10, self.floor), -side)
        if self.x == to:
            return
        self._sound("boss_slam")
        self._shake(20)
        wall = pygame.Rect(self.arena.right - 4 if side > 0 else self.arena.left, self.floor - 40, 4, 36)
        dust.rubble(self.game, wall)
        if self.again:
            self.again -= 1
            self._enter("turn")
            return
        self.game.hitstop = max(4, self.game.hitstop)
        spot = min(max(self.x, self.arena.left + 26), self.arena.right - 26)  # clear of the wall
        emit_popup(self.game, "NOW!", (spot, self.rect().top - 16), GOLD, life=BIG_LIFE)
        self._enter("dazed")

    def _turn(self, player, phase) -> None:
        if self.t == TURN // 2:
            self.flip = not self.flip
        if self.t >= TURN:
            self._start_charge()

    def _dazed(self, player, phase) -> None:
        if self.t >= phase.dazed:
            self._enter("rest")

    # Hits
    def strike(self) -> bool:
        """A blow lands on him; True if it counts."""
        if self.state in self.UNHURT or self.blinking:
            return False
        self.shaken = True
        self.hp -= 1
        self.flash = 8
        self._sparks(16)
        self.game.hitstop = max(8, self.game.hitstop)
        self._shake(20)
        self._sound("blade")
        ninja = self.game.player.rect()
        side = 1 if ninja.centerx <= self.x else -1  # the way the blow goes
        middle = self.rect().center
        self.slashes = [
            Slash(*middle, 0.5 * side, 96 * side),
            Slash(middle[0], middle[1] - 4, -0.7 * side, 70 * side),
        ]
        if self.hp <= 0:
            self.waves, self.flames = [], []
            self._sound("boss_defeat")
            self.game.hitstop = FINISH
            self.finish_side = side
            self.game.boss_beaten = self.beaten = True
            self._enter("defeat")
        else:
            self.slow = SLOW
            self._sound("boss_hurt")
            self._enter("hurt")
        return True

    def slashed(self, area: pygame.Rect) -> bool:
        """The ninja's blade sweeps `area` (scripts/weapons/sword.py)."""
        return self.rect().colliderect(area) and self.strike()

    def _fall(self) -> None:
        """Down to the floor, if the blow met him in the air."""
        if self.y < self.floor:
            self.y = min(float(self.floor), self.y + max(0, self.t) * FALL)
            if self.y == self.floor:
                dust.landing(self.game, (self.x, self.floor), 0.8)

    def _hurt(self, player, phase) -> None:
        self._fall()
        if self.t < HURT:
            return
        if self.hp % self.HITS_PER_PHASE == 0:  # his next phase
            self.step = 0
            self._sound(self.CRY)
            self._shake(24)
            self._enter("roar")
            self.hall.shake()
            if self.raging:
                self.hall.light_all(DARK)
                self._drop_heart()
        else:
            self._hop_away(player, "rest")

    def _roar(self, player, phase) -> None:
        lamp, rest = divmod(self.t - 10, 7)
        if self.raging and rest == 0 and 0 <= lamp < len(LANTERNS):  # the lanterns turn
            self.hall.light(lamp, GHOST)
            self._sound("taiko", 0.8)
        if self.t >= ROAR:
            self._hop_away(player, "rest")

    def _touch(self, player) -> None:
        """What the ninja's place does to him or to the ninja this tick."""
        r = player.rect()
        me = self.rect()
        if r.colliderect(me):
            feet = self._feet.get(id(player), r.bottom)
            dashing = abs(player.dashing) >= DASH_MIN_ACTIVE_ABS
            if dashing and self.state == "charge":
                self._substitute(player)
            elif dashing or player.star_timer > 0:
                self.strike()
            elif feet <= self._head + STOMP_MARGIN and player.velocity[1] > 0:
                self.strike()
                self._sound("stomp")
                player.velocity[1] = STOMP_BOUNCE_VELOCITY
                player.kick_side = 0
                player.air_time = 5
            elif not self.grace:
                player.take_hit("boss", me.centerx)
        if abs(player.dashing) < DASH_MIN_ACTIVE_ABS:
            for wave in self.waves:
                if r.colliderect(wave.rect()):
                    player.take_hit("shockwave", wave.x)
            for fire in self.flames:
                if fire.burning and r.colliderect(fire.rect()):
                    player.take_hit("flame", fire.x)

    def _substitute(self, player) -> None:
        """The ninja dashed through his charge: he only hits a log."""
        if self.dodged:
            return
        self.dodged = True
        r = player.rect()
        side = -1 if self.flip else 1
        self.log = [float(r.centerx), float(r.bottom), side * 1.6, -3.4, 0]
        for spot in ((r.centerx, r.bottom), (r.centerx, r.centery), (r.centerx, r.top)):
            dust.landing(self.game, spot, 0.9)
        self._sound("smoke")
        self.slow = max(self.slow, SLOW // 2)
        emit_popup(self.game, "KAWARIMI!", (r.centerx, r.top - 18), WHITE)

    # The end
    def _defeat(self, player, phase) -> None:
        self._fall()
        if self.t == 1:  # back from the picture of the last blow
            self.flash = 4
            self._shake(24)
            self.hall.light_all(DARK)
        if self.t < DEFEAT:
            if 6 <= self.t < 60 and self.t % 3 == 0:
                self._ashes()
            lamp, rest = divmod(self.t - 44, 9)
            if rest == 0 and 0 <= lamp < len(LANTERNS):
                self.hall.light(lamp, WARM)
            return
        self._sound("bell")
        self._petals()
        self._spill_coins()
        self._enter("gone")

    def _drop_heart(self) -> None:
        from scripts import item_fx
        from scripts.collectables import HEART_IMAGE, Heart

        spot = [self.arena.centerx - 8, self.floor - 20]
        self.game.cm.hearts.append(Heart(spot, item_fx.image(HEART_IMAGE)))  # in every fight anew
        self._sparks(6, (spot[0] + 8, spot[1] + 8))

    def _spill_coins(self) -> None:
        """A shower of coins; once they fall, the ninja picks them up like any other."""
        from scripts.collectables import Collectables

        for i in range(COINS):
            coin = Collectables(self.game, (self.x - 8, self.y - 30), self.game.assets["coin"])
            spread = i * 0.618 % 1 * 2 - 1
            self.coins.append([coin, spread * 2.4, -2.2 - i / COINS * 2.0, BOUNCES])

    def _drop_coins(self) -> None:
        """Move the coins of the shower: they fall and bounce until they lie."""
        flying = []
        for item in self.coins:
            coin, vx, vy, bounces = item
            rising = vy < 0 and bounces == BOUNCES
            x, y = coin.pos[0] + vx, coin.pos[1] + vy
            if not self.arena.left <= x <= self.arena.right - 16:
                vx, x = -vx, coin.pos[0]
            vy += 0.14
            if rising and vy >= 0:
                self.game.cm.coin_list.append(coin)
            if y >= self.floor - 16:
                y = float(self.floor - 16)
                vy, vx, bounces = -vy * 0.55, vx * 0.7, bounces - 1
            coin.home = (x, float(self.floor - 16))  # (after a respawn it lies there)
            coin.pos[:] = [x, y]
            coin.rect.topleft = (round(x), round(y))
            item[1:] = [vx, vy, bounces]
            if bounces > 0:
                flying.append(item)
        self.coins = flying

    # --- effects -------------------------------------------------------------
    def _sound(self, name: str, volume: float = 1.0) -> None:
        if volume == 1.0:
            self.game.audio.play(name)
        else:
            self.game.audio.play(name, volume=volume)

    def _shake(self, frames: int) -> None:
        self.game.screenshake = max(frames, self.game.screenshake)

    def _sparks(self, count: int, spot=None) -> None:
        center = spot or self.rect().center
        for k in range(count):
            angle = k * math.tau / count + _rand.random() * 0.4
            self.game.sparks.append(Spark(center, angle, 2 + _rand.random() * 2.5))

    def _scatter(self, chips: list) -> None:
        particles = getattr(self.game, "particles", None)
        if isinstance(particles, list):
            particles.extend(chips)

    def _ashes(self) -> None:
        """The seal on his brow burns away."""
        side = -1 if self.flip else 1
        ahead, high = self.BROW
        spot = (self.x + side * ahead + _rand.uniform(-3, 3), self.y - high + _rand.uniform(-3, 5))
        color = _rand.choice(((255, 236, 200), (255, 206, 110), (255, 150, 60), (90, 70, 80)))
        speed = (_rand.uniform(-0.8, 0.8), _rand.uniform(-2.6, -1.2))
        self._scatter([dust.Debris(spot, speed, color, _rand.choice((1, 2, 2)), _rand.randint(24, 44))])

    def _petals(self) -> None:
        """Cherry petals burst from where he kneels."""
        petals = []
        for k in range(70):
            a = k * math.tau / 70 + _rand.uniform(-0.1, 0.1)
            speed = _rand.uniform(1.2, 5.2)
            color = _rand.choice(((255, 226, 236), (250, 186, 208), (238, 142, 176)))
            velocity = (math.cos(a) * speed, math.sin(a) * speed - 2.4)
            petals.append(dust.Debris((self.x, self.y - 20), velocity, color, 2, _rand.randint(40, 90)))
        self._scatter(petals)

    # --- drawing (looks only) ------------------------------------------------
    def _pose(self) -> tuple[str, int]:
        """The animation he shows and its frame."""
        t = self.t
        s = self.state
        if s == "gone":
            return "bow", self.tick // 40
        if s in ("wait", "intro"):
            if s == "wait" or (t < WAKE and not getattr(self.game, "boss_met", False)):
                return "guard", self.tick // 30
            return "roar", t // 5
        if s == "leap":
            return ("fall" if t > self.jump[2] * FALLING else "rise"), 0
        if s == "hop":
            return "rise", 0
        if s == "recover":
            if self.attack == "throw":
                return "throw", t // 8 if t < 16 else 1
            return "slam", 0 if t < 5 else 1
        speed = {
            "rest": 9,
            "crouch": 7,
            "aim": 6,
            "wind_up": 6,
            "charge": 4,
            "dazed": 10,
            "roar": 5,
            "defeat": 14,
            "call": 6,
        }
        name = {"rest": "idle"}.get(s, s)
        return name, t // speed.get(s, 8)

    def _sprite(self) -> tuple[pygame.Surface, tuple]:
        """His picture this frame and its top left in the world."""
        action, frame = self._pose()
        look = f"{self.kind}_rage" if self.raging and self.fighting else self.kind
        images = self.game.assets[f"boss/{look}/{action}"]
        img = images[max(0, frame) % len(images)]
        if self.flip:
            img = flip_x(img)
        x = round(self.x) - img.get_width() // 2
        if self.state == "wind_up" and self.t > 10:  # he trembles
            x += self.tick // 2 % 2
        return img, (x, round(self.y) - img.get_height())

    def lights(self) -> list:
        """What shines in the fight, for scripts/lighting.py: (x, y, radius, color, strength, glow)."""
        if self.finishing:
            return [(*self.arena.center, 900, (255, 255, 255), 1.0, 0.0)]  # the picture is not in the dusk
        out = self.hall.lights(self.tick)
        for fire in self.flames:
            k = 1.0 if fire.burning else 0.4
            out.append((fire.x, self.floor - 26 * k, 30 + 42 * k, (110, 190, 255), 0.8 * k, 0.34 * k))
        color = (120, 200, 255) if self.raging else (255, 170, 80)
        out += [(w.x, self.floor - 10, 44, color, 0.7, 0.3) for w in self.waves]
        return out

    def render_back(self, surf, offset=(0, 0)) -> None:
        """Before the tiles: the hall's back wall; a raised gate is hidden behind the walls."""
        self.hall.render_back(surf, offset)
        image = self.game.assets[f"boss/{self.GATE}"][0]
        self.way_in.render(surf, image, offset)
        self.way_out.render(surf, image, offset)

    def render_hall(self, surf, offset=(0, 0)) -> None:
        """Over the tiles: the hall's roof, walls and lanterns."""
        self.hall.render_front(surf, offset, self.tick)

    def render_over(self, surf, offset=(0, 0)) -> None:
        """Over the ninja: the traces of blows."""
        for slash in self.slashes:
            slash.render(surf, offset)

    def render_finish(self, surf) -> None:
        """The last blow, held: two shadows before a red sun and one white cut."""
        k = 1 - self.game.hitstop / FINISH
        w, h = surf.get_size()
        middle, ground = w // 2, h * 2 // 3
        sky, sun, heart = self.SUN
        surf.fill(sky)
        gpu_renderer.draw_circle(surf, sun, (middle, ground - 62), h * 0.36 + 10 * k)
        gpu_renderer.draw_circle(surf, heart, (middle, ground - 62), h * 0.32 + 10 * k)
        surf.fill(INK, (0, ground, w, h - ground))
        images = self.game.assets[f"boss/{self.kind}/{self.FINISH_POSE}"]
        img = silhouette(flip_x(images[0]) if self.flip else images[0], INK)
        surf.blit(img, (middle - img.get_width() // 2, ground - img.get_height()))
        # The ninja has already come through on the other side
        side = self.finish_side
        ninja = self.game.player.animation.img()
        ninja = silhouette(flip_x(ninja) if side < 0 else ninja, INK)
        far = middle + side * (54 + 30 * k)
        surf.blit(ninja, (round(far) - ninja.get_width() // 2, ground - ninja.get_height()))
        cut = min(1.0, 0.2 + k * 5)
        thick = 10 * (1 - max(0.0, k - 0.3) / 0.7)
        length = w * 1.05 * cut
        high = ground - 34 + length * CUT_BOW  # the bow's middle goes through him, long or short
        for color, wide in ((CUT_RIM, 1.7), (WHITE, 1.0)):
            draw_cut(surf, color, middle, high, -0.1 * side, side * length, thick * wide)

    def render(self, surf, offset=(0, 0)) -> None:
        for coin, _, vy, bounces in self.coins:
            if vy < 0 and bounces == BOUNCES:  # not yet among the level's coins
                coin.render(surf, offset)
        assets = self.game.assets
        if self.state == "leap":  # where he will come down
            mark = assets["boss/marker"][self.t // 4 % 2]
            spot = (round(self.jump[1]) - mark.get_width() // 2, self.floor - mark.get_height() + 4)
            surf.blit(mark, (spot[0] - offset[0], spot[1] - offset[1]))
        img, (x, y) = self._sprite()
        if self.flash:
            img = white_silhouette(img)
        if not (self.blinking and self.t // 4 % 2):  # as the ninja does after a hit
            surf.blit(img, (x - offset[0], y - offset[1]))
        if self.state == "dazed":
            star = assets["boss/daze"][self.tick // 6 % 2]
            for k in range(3):
                a = self.tick * 0.09 + k * math.tau / 3
                sx = self.x + math.cos(a) * 15 - star.get_width() / 2
                sy = self.y - H - 9 + math.sin(a) * 4
                surf.blit(star, (round(sx - offset[0]), round(sy - offset[1])))
        for fire in self.flames:
            age = fire.age - FLAME_WARN
            image = assets["boss/spark"][fire.age // 5 % 4]
            if age >= 0:
                image = assets["boss/ghost"][age // 4 % 4]
            left, foot = round(fire.x) - image.get_width() // 2 - offset[0], self.floor - offset[1] + 1
            tall = image.get_height()
            if 0 <= age < 4 or age >= FLAME_BURN - 6:  # it shoots up, and sinks back into the floor
                tall = tall * min(age + 1, FLAME_BURN - age) // 6 + 6
            surf.blit(image, (left, foot - tall), (0, 0, image.get_width(), tall))
        if self.log is not None and (self.log[4] < 54 or self.log[4] % 2):
            turned = _turned(assets["boss/log"][0], self.log[4] // 7 % 4 if self.log[4] < 40 else 1)
            at = (round(self.log[0]) - turned.get_width() // 2, round(self.log[1]) - turned.get_height())
            surf.blit(turned, (at[0] - offset[0], at[1] - offset[1]))
        crests = assets["boss/wave_rage" if self.raging else "boss/wave"]
        for wave in self.waves:
            crest = crests[wave.age // 4 % len(crests)]
            if wave.direction < 0:
                crest = flip_x(crest)
            at = (round(wave.x) - crest.get_width() // 2 - offset[0], self.floor - crest.get_height() - offset[1])
            surf.blit(crest, at)


_TURNED: dict = {}


def _turned(img: pygame.Surface, quarters: int) -> pygame.Surface:
    """`img` turned by quarters of a circle."""
    if quarters not in _TURNED or _TURNED[quarters][0] is not img:

        def turn(picture: pygame.Surface) -> pygame.Surface:
            return pygame.transform.rotate(picture, 90 * quarters)

        _TURNED[quarters] = (img, hd.derive(turn(img), img, turn))
    return _TURNED[quarters][1]


def make_boss(game) -> Optional[Any]:
    """The boss of the loaded map, or None."""
    spec: Any = getattr(game.tilemap, "boss", None)
    if not spec:
        return None
    from scripts.guardians import GUARDIANS

    if spec["kind"] in GUARDIANS:
        return GUARDIANS[spec["kind"]].make(game, spec)
    # Read his pictures and sounds now, not in the middle of the fight
    for look in LOOKS:
        for pose in POSES:
            game.assets[f"boss/{look}/{pose}"]
    for name in (*EFFECTS, "hall/back", "hall/front"):
        game.assets[f"boss/{name}"]
    preload = getattr(game.audio, "preload_sfx", None)
    if preload is not None:
        for name in SOUNDS:
            preload(name)
    return Boss(game, spec)


__all__ = [
    "Boss",
    "EFFECTS",
    "Gate",
    "GhostFire",
    "HITS",
    "HITS_PER_PHASE",
    "LOOKS",
    "PHASES",
    "POSES",
    "Shockwave",
    "make_boss",
]
