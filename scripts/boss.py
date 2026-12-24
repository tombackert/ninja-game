"""Boss fights: one big enemy in an arena of its own.

A map with a boss names him in `map_data["boss"]` (tiles):

    {"kind": "gatekeeper", "arena": [x0, y0, x1, y1], "gates": [[x, y0, y1], [x, y0, y1]]}

`arena` is the hall's air (its floor is the row under y1). The first gate is
the way in, the second the way out; both are drawn and made solid here
(Tilemap.set_barrier), not by tiles of the map. The way out is shut until the
boss is beaten. Once the ninja stands clear of the way in, it falls shut
behind them, the camera holds the hall and the fight begins.

The Gatekeeper, an oni with an iron club, takes HITS hits, HITS_PER_PHASE to a
phase, and repeats the phase's cycle of attacks (`Phase.cycle`):

    slam    crouches, leaps onto where the ninja stood (a marker shows the
            spot) and sends a shockwave along the floor to each side: jump it
    throw   throws a fan of stars in arcs that land at fixed distances
    charge  paws the ground, then storms across the hall. Jump over him or
            dash through him: he runs into the wall and is dazed

Only while he is dazed does a hit count, and only one: a dash, a landing on
his head, a blade or a shot. At any other time they glance off, harmless to
both; touching him then costs a life, except where he recovers (HARMLESS).
From phase to phase he is faster; in the last he leaps twice and turns round
once to charge again, and a heart drops into the hall.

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

from scripts import dust
from scripts.combat_fx import white_silhouette
from scripts.constants import DASH_MIN_ACTIVE_ABS, STOMP_BOUNCE_VELOCITY, STOMP_MARGIN
from scripts.entities import flip_x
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
    dazed: int  # open to a hit


PHASES = (
    Phase(("slam", "charge"), 44, 38, 46, 46, 1.7, 34, 0, 50, 3.0, 200),
    Phase(("slam", "throw", "charge"), 34, 32, 42, 38, 2.0, 32, 3, 42, 3.4, 185),
    Phase(("slam", "throw", "charge"), 24, 26, 38, 30, 2.3, 26, 5, 36, 3.8, 175),
)
LAST = len(PHASES)

INTRO, INTRO_AGAIN = 110, 40  # frames from the shut gate to the first attack; after a respawn
ROAR = 56  # a new phase
HURT = 40
TURN = 26  # between the two charges of the last phase
CHARGE_LOCK = 14  # he no longer turns to the ninja this long before he charges
CHARGE_ROOM = 84  # px: closer than this he first hops to the far side
LEAP_HEIGHT, HOP_HEIGHT, HOP = 84, 34, 34
FALLING = 0.55  # share of a leap after which he comes down
STAR_SPEEDS = (1.3, 2.0, 2.8, 0.7, 3.5)  # the fan; the first `Phase.stars` of them
STAR_LIFT, STAR_GRAVITY = -1.2, 0.06
DEFEAT = 96  # from the last hit to the bursting end
COINS, BOUNCES = 30, 3  # the shower at the end; how often a coin bounces
GUARD_COOLDOWN = 30
GRACE = 24  # who stood in him while he was harmless has this long to step aside

WAVE_W, WAVE_H = 10, 12

# His pictures: data/images/entities/boss/<look>/<pose> (tools/gen_boss_art.py)
LOOKS = ("gatekeeper", "gatekeeper_rage")
POSES = (
    "guard", "idle", "roar", "crouch", "rise", "fall", "slam", "aim", "throw", "wind_up", "charge", "turn", "dazed",
    "hurt", "defeat",
)  # fmt: skip

SOUNDS = ("boss_roar", "boss_slam", "boss_charge", "boss_guard", "boss_hurt", "boss_defeat", "gate")

# States in which he does not hurt on touch
HARMLESS = {"wait", "intro", "recover", "hop", "turn", "dazed", "hurt", "roar", "defeat", "gone"}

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


class Boss:
    def __init__(self, game, spec: dict):
        self.game = game
        self.kind = spec["kind"]
        x0, y0, x1, y1 = spec["arena"]
        self.arena = pygame.Rect(x0 * 16, y0 * 16, (x1 - x0 + 1) * 16, (y1 - y0 + 1) * 16)
        self.beaten = getattr(game, "boss_beaten", False)
        way_in, way_out = spec["gates"]
        self.way_in = Gate(game.tilemap, way_in, False)
        self.way_out = Gate(game.tilemap, way_out, not self.beaten)
        self.floor = self.arena.bottom
        self.x = float(self.arena.right - 72)  # his middle ...
        self.y = float(self.floor)  # ... and his feet
        self.flip = True  # he looks at the way in
        self.hp = HITS
        self.state = "gone" if self.beaten else "wait"
        self.t = 0  # frames in this state
        self.tick = 0
        self.step = 0  # place in the phase's cycle
        self.waves: List[Shockwave] = []
        self.flash = 0  # frames he shows white after a hit
        self.guard = 0  # frames until a blow can glance off again
        self.grace = 0  # frames in which touching him is still harmless (GRACE)
        self.again = 0  # leaps or charges still to come in this attack
        self.after = "rest"  # what follows a hop
        self.jump = (self.x, self.x, 1, 0.0)  # from, to, frames, height of a leap or hop
        self.coins: List[list] = []  # [coin, vx, vy, bounces left] of the shower
        self._feet: dict = {}  # the players' feet a frame ago, to tell a landing from a touch
        self._head = self.rect().top

    # --- what others ask -----------------------------------------------------
    @property
    def phase(self) -> int:
        """1 to LAST, by the hits he has left."""
        return LAST - (max(1, self.hp) - 1) // HITS_PER_PHASE

    @property
    def fighting(self) -> bool:
        """From the shut gate to his last hit: the bar shows and the boss music plays."""
        return self.state not in ("wait", "defeat", "gone")

    @property
    def camera(self) -> Optional[tuple]:
        """What the camera holds on to instead of the ninja (px), or None."""
        return self.arena.center if self.fighting or self.state == "defeat" else None

    def rect(self) -> pygame.Rect:
        return pygame.Rect(round(self.x) - W // 2, round(self.y) - H, W, H)

    # --- the fight -----------------------------------------------------------
    def update(self, players) -> None:
        """One tick, after the players moved (Game.step)."""
        self.tick += 1
        self.flash = max(0, self.flash - 1)
        self.guard = max(0, self.guard - 1)
        if self.state in HARMLESS:
            self.grace = GRACE
        else:
            self.grace = 0 if self.state in ("leap", "charge") else max(0, self.grace - 1)
        if self.way_in.update():
            self._shake(10)
        self.way_out.update()
        self._drop_coins()
        if self.state == "gone":
            return
        player = self.game.player
        if not self.game.dead:
            getattr(self, "_" + self.state)(player, PHASES[self.phase - 1])
            self.t += 1
        self.waves = [w for w in self.waves if not w.update(self.arena.left, self.arena.right)]
        if not self.game.dead and self.state != "wait":
            for p in players:
                self._touch(p)
            if self.game.projectiles.destroy_in_rect(self.rect(), owner="player"):
                self.strike()
        self._feet = {id(p): p.rect().bottom for p in players}
        self._head = self.rect().top

    def _enter(self, state: str) -> None:
        self.state, self.t = state, -1  # (update counts on to 0)

    def _face(self, player) -> None:
        self.flip = player.rect().centerx < self.x

    def _bounds(self, x: float) -> float:
        return min(max(x, self.arena.left + W / 2 + 1), self.arena.right - W / 2 - 1)

    def _wait(self, player, phase) -> None:
        r = player.rect()
        if r.left >= self.way_in.rect.right + 4 and self.arena.colliderect(r):
            self.way_in.set(True)
            self._sound("gate")
            self._enter("intro")

    def _intro(self, player, phase) -> None:
        seen = getattr(self.game, "boss_met", False)
        if self.t == (0 if seen else 34):
            self._sound("boss_roar")
            self._shake(20)
        if self.t == 34 and not seen:
            # The level card's place and look (scripts/transitions.py)
            from scripts.localization import LocalizationService

            self.game._card_text = ("BOSS", LocalizationService.get().translate(f"boss.{self.kind}"))
            self.game.level_card = 0
        if self.t >= (INTRO_AGAIN if seen else INTRO):
            self.game.boss_met = True
            self._enter("rest")

    def bar_filled(self) -> float:
        """How far his health bar has filled up at the start of the fight (0..1)."""
        if self.state != "intro":
            return 1.0
        frames = INTRO_AGAIN if getattr(self.game, "boss_met", False) else INTRO
        return min(1.0, max(0.0, self.t / (frames * 0.8)))

    def _rest(self, player, phase) -> None:
        self._face(player)
        if self.t < phase.rest:
            return
        attack = phase.cycle[self.step % len(phase.cycle)]
        self.step += 1
        self.again = 1 if self.phase == LAST and attack != "throw" else 0
        if attack == "slam":
            self._enter("crouch")
        elif attack == "throw":
            self._enter("aim")
        elif abs(player.rect().centerx - self.x) < CHARGE_ROOM:
            self._hop_away(player, "wind_up")
        else:
            self._enter("wind_up")

    # The leap and its shockwaves
    def _crouch(self, player, phase) -> None:
        self._face(player)
        if self.t >= phase.crouch:
            self._sound("enemy_hop", 1.0)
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
        for side in (-1, 1):
            self.waves.append(Shockwave(self.x + side * (W // 2 + 2), self.floor, side, phase.wave))
        self._enter("recover")

    def _recover(self, player, phase) -> None:
        if self.t >= phase.recover:
            if self.again and phase.cycle[(self.step - 1) % len(phase.cycle)] == "slam":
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
        self._sound("enemy_hop", 1.0)
        self._enter("hop")

    def _hop(self, player, phase) -> None:
        if self._fly():
            dust.landing(self.game, (self.x, self.floor), 0.6)
            self._face(player)
            self._enter(self.after)

    # The stars
    def _aim(self, player, phase) -> None:
        self._face(player)
        if self.t >= phase.aim:
            side = -1 if self.flip else 1
            self._sound("shoot")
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

    # The charge
    def _wind_up(self, player, phase) -> None:
        if self.t < phase.wind_up - CHARGE_LOCK:
            self._face(player)
        if self.t % 12 == 4:
            dust.dash_kick(self.game, (self.x, self.floor), 1 if self.flip else -1)
            self._sound("land", 0.8)
        if self.t >= phase.wind_up:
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
            self._sound("boss_charge")
            self._enter("charge")

    def _dazed(self, player, phase) -> None:
        if self.t >= phase.dazed:
            self._enter("rest")

    # Hits
    def strike(self) -> bool:
        """A blow lands on him: it counts while he is dazed, else it glances off."""
        if self.state == "dazed":
            self.hp -= 1
            self.flash = 8
            self._sparks(16)
            self.game.hitstop = max(8, self.game.hitstop)
            self._shake(20)
            if self.hp <= 0:
                self.waves = []
                self._sound("boss_defeat")
                self.game.hitstop = 24
                self.game.boss_beaten = self.beaten = True
                self._enter("defeat")
            else:
                self._sound("boss_hurt")
                self._enter("hurt")
            return True
        if self.fighting and self.state not in ("intro", "hurt", "roar") and not self.guard:
            self.guard = GUARD_COOLDOWN
            self._sound("boss_guard")
            self._sparks(5)
            emit_popup(self.game, "GUARD", (self.x, self.rect().top - 8), WHITE)
        return False

    def slashed(self, area: pygame.Rect) -> bool:
        """The ninja's blade sweeps `area` (scripts/weapons/sword.py)."""
        return self.state != "wait" and self.rect().colliderect(area) and self.strike()

    def _hurt(self, player, phase) -> None:
        if self.t < HURT:
            return
        self.step = 0
        if self.hp % HITS_PER_PHASE == 0:  # his next phase
            self._sound("boss_roar")
            self._shake(24)
            self._enter("roar")
            if self.phase == LAST:
                self._drop_heart()
        else:
            self._hop_away(player, "rest")

    def _roar(self, player, phase) -> None:
        if self.t >= ROAR:
            self._hop_away(player, "rest")

    def _touch(self, player) -> None:
        """What the ninja's place does to him or to the ninja this tick."""
        r = player.rect()
        me = self.rect()
        if r.colliderect(me):
            feet = self._feet.get(id(player), r.bottom)
            if abs(player.dashing) >= DASH_MIN_ACTIVE_ABS or player.star_timer > 0:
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

    # The end
    def _defeat(self, player, phase) -> None:
        if self.t < DEFEAT:
            if self.t % 12 == 0:
                spot = (self.x + _rand.uniform(-14, 14), self.y - _rand.uniform(4, 34))
                self._sparks(7, spot)
                self._sound("hit", 0.7)
                self._shake(10)
                self.flash = 3
            return
        self._sound("crumble")
        self._shake(26)
        self._shatter()
        self._sparks(20)
        self._spill_coins()
        self.way_in.set(False)
        self.way_out.set(False)
        self._sound("gate")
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

    def _shatter(self) -> None:
        """He bursts into chips of his own colors."""
        img, pos = self._sprite()
        chips: list = []
        key = img.get_colorkey()
        for y in range(0, img.get_height(), 3):
            for x in range(0, img.get_width(), 3):
                c = img.get_at((x, y))
                if not c.a or (key is not None and tuple(c)[:3] == tuple(key)[:3]):
                    continue
                away = ((x - img.get_width() / 2) / 12, (y - img.get_height() / 2) / 14)
                speed = (away[0] + _rand.uniform(-0.6, 0.6), away[1] - _rand.uniform(0.6, 2.4))
                spot = (pos[0] + x, pos[1] + y)
                chips.append(dust.Debris(spot, speed, tuple(c)[:3], 2 + (x + y) % 2, 40 + _rand.randint(0, 30)))
        particles = getattr(self.game, "particles", None)
        if isinstance(particles, list):
            particles.extend(chips)

    # --- drawing (looks only) ------------------------------------------------
    def _pose(self) -> tuple[str, int]:
        """The animation he shows and its frame."""
        t = self.t
        s = self.state
        if s in ("wait", "intro"):
            if s == "wait" or (t < 34 and not getattr(self.game, "boss_met", False)):
                return "guard", self.tick // 30
            return "roar", t // 5
        if s == "leap":
            return ("fall" if t > self.jump[2] * FALLING else "rise"), 0
        if s == "hop":
            return "rise", 0
        if s == "recover":
            if PHASES[self.phase - 1].cycle[(self.step - 1) % len(PHASES[self.phase - 1].cycle)] == "throw":
                return "throw", t // 8 if t < 16 else 1
            return "slam", 0 if t < 5 else 1
        speed = {"rest": 9, "crouch": 7, "aim": 6, "wind_up": 6, "charge": 4, "dazed": 10, "roar": 5, "defeat": 6}
        name = {"rest": "idle"}.get(s, s)
        return name, t // speed.get(s, 8)

    def _sprite(self) -> tuple[pygame.Surface, tuple]:
        """His picture this frame and its top left in the world."""
        action, frame = self._pose()
        look = f"{self.kind}_rage" if self.phase == LAST and self.fighting else self.kind
        images = self.game.assets[f"boss/{look}/{action}"]
        img = images[max(0, frame) % len(images)]
        if self.flip:
            img = flip_x(img)
        x = round(self.x) - img.get_width() // 2
        if self.state == "defeat" or (self.state == "wind_up" and self.t > 10):  # he trembles
            x += self.tick // 2 % 2
        return img, (x, round(self.y) - img.get_height())

    def render_gates(self, surf, offset=(0, 0)) -> None:
        """Before the tiles: a raised gate is hidden in the wall above it."""
        image = self.game.assets["boss/gate"][0]
        self.way_in.render(surf, image, offset)
        self.way_out.render(surf, image, offset)

    def render(self, surf, offset=(0, 0)) -> None:
        for coin, _, vy, bounces in self.coins:
            if vy < 0 and bounces == BOUNCES:  # not yet among the level's coins
                coin.render(surf, offset)
        if self.state == "gone":
            return
        assets = self.game.assets
        if self.state == "leap":  # where he will come down
            mark = assets["boss/marker"][self.t // 4 % 2]
            spot = (round(self.jump[1]) - mark.get_width() // 2, self.floor - mark.get_height())
            surf.blit(mark, (spot[0] - offset[0], spot[1] - offset[1]))
        img, (x, y) = self._sprite()
        if self.flash:
            img = white_silhouette(img)
        surf.blit(img, (x - offset[0], y - offset[1]))
        if self.state == "dazed":
            star = assets["boss/daze"][self.tick // 6 % 2]
            for k in range(3):
                a = self.tick * 0.09 + k * math.tau / 3
                sx = self.x + math.cos(a) * 15 - star.get_width() / 2
                sy = self.y - H - 9 + math.sin(a) * 4
                surf.blit(star, (round(sx - offset[0]), round(sy - offset[1])))
        crests = assets["boss/wave"]
        for wave in self.waves:
            crest = crests[wave.age // 4 % len(crests)]
            if wave.direction < 0:
                crest = flip_x(crest)
            at = (round(wave.x) - crest.get_width() // 2 - offset[0], self.floor - crest.get_height() - offset[1])
            surf.blit(crest, at)


def make_boss(game) -> Optional[Boss]:
    """The boss of the loaded map, or None."""
    spec: Any = getattr(game.tilemap, "boss", None)
    if not spec:
        return None
    # Read his pictures and sounds now, not in the middle of the fight
    for look in LOOKS:
        for pose in POSES:
            game.assets[f"boss/{look}/{pose}"]
    preload = getattr(game.audio, "preload_sfx", None)
    if preload is not None:
        for name in SOUNDS:
            preload(name)
    return Boss(game, spec)


__all__ = ["Boss", "Gate", "HITS", "HITS_PER_PHASE", "LOOKS", "PHASES", "POSES", "Shockwave", "make_boss"]
