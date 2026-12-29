"""Shared foundation for the Dragon Road chapter guardians (Chapters 2-6).

Bakes in every gameplay lesson learned from Chapter 1's Gatekeeper (PR #211,
PR #215) and the policy-led boss trial (`docs/experiments/rl-boss.md`):

- **Every hit counts (PR #211):** no blocking / "GUARD". A dash, head stomp,
  sword slash, bullet or throwing star hurts the guardian in any active state,
  breaks off the current attack cleanly and brings an airborne guardian down.
- **No chain-stomp hole (PR #215):** after each hit the guardian hops away
  blinking (`blinking = True`), harmless and invulnerable until landing.
- **Rule-governed adaptive picker (`rl-boss.md` `mixed` rules):** attacks are
  hand-crafted with clear readable warnings and rests, chosen deterministically
  from the ninja's distance and height under strict rules — never the same
  attack twice running, and an opening attack (which leaves the guardian dazed
  when dodged) at least every fourth turn.
- **Four Traits (`docs/vibe.md`):** every chamber frames dark silhouettes in
  front of one wide calm light source (`GuardianHall`), every fight ends in a
  still silhouette cut freeze-frame (`render_finish`), every guardian is
  winnable with bare hands, and the Red Clan's seal burns away cleanly with no
  blood and nobody dying (`docs/story.md`).
"""

from __future__ import annotations

import math
import random as _rand
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import pygame

from scripts import dust, gpu_renderer, hd, story
from scripts.boss import (
    BOUNCES,
    COINS,
    CUT_BOW,
    FALL,
    FINISH,
    GRACE,
    HITS,
    HITS_PER_PHASE,
    HOP,
    HOP_HEIGHT,
    HURT,
    INTRO,
    INTRO_AGAIN,
    LAMP,
    LAMP_FROM,
    ROAR,
    SLOW,
    TALK_AT,
    THANKS,
    WAKE,
    Gate,
    Slash,
    _turned,
    draw_cut,
)
from scripts.combat_fx import silhouette, white_silhouette
from scripts.constants import DASH_MIN_ACTIVE_ABS, STOMP_BOUNCE_VELOCITY, STOMP_MARGIN
from scripts.entities import flip_x
from scripts.shrine_hall import LEFT, TOP, solid_cells
from scripts.spark import Spark
from scripts.world_feedback import BIG_LIFE, GOLD, WHITE, emit_popup

RGB = Tuple[int, int, int]

# Shared pose list for all chapter guardians (1x + 2x HD in tools/gen_guardian_art.py)
GUARDIAN_POSES = (
    "guard",
    "idle",
    "roar",
    "windup",
    "attack",
    "special",
    "leap",
    "rush",
    "dazed",
    "hurt",
    "defeat",
    "bow",
)

# Existing accepted sounds only (`docs/sounds.md`): zero audio file changes needed
GUARDIAN_SOUNDS = (
    "boss_roar",
    "boss_leap",
    "boss_slam",
    "boss_charge",
    "boss_hurt",
    "boss_defeat",
    "gate",
    "taiko",
    "bell",
    "blade",
    "ghost_fire",
    "smoke",
    "throw",
    "splash",
    "crumble",
    "spring",
)

LAST_PHASE = 3
DEFEAT_LEN = 104
LANTERNS = (26, 68, 252, 294)  # four sconces/lamps flanking the central focal light
LANTERN_Y = 9
RING_X, RING_Y, RING_R = 160, 78, 58
DARK, WARM, RAGE = 0, 1, 2
UNHURT = {"wait", "intro", "hurt", "roar", "defeat", "gone"}
HARMLESS = {"wait", "intro", "hurt", "roar", "dazed", "defeat", "gone"}
OPENING_CADENCE = 4  # guaranteed opening attack at least every Nth move (mixed rule)


@dataclass(frozen=True)
class HallPalette:
    """Visual lighting & focal-orb palette for a guardian's chamber."""

    orb_calm: Tuple[RGB, RGB, RGB]  # (inner, mid, outer) Phase 1-2
    orb_rage: Tuple[RGB, RGB, RGB]  # (inner, mid, outer) Phase 3
    orb_open: Tuple[RGB, RGB, RGB]  # (inner, mid, outer) freed / gate open
    light_calm: RGB
    light_rage: RGB
    light_open: RGB
    lantern_warm: RGB
    lantern_rage: RGB


@dataclass(frozen=True)
class FinishPalette:
    """Two-colour Kurosawa silhouette finale (`render_finish`) palette."""

    sky: RGB
    halo_outer: RGB
    halo_inner: RGB
    ink: RGB
    cut_rim: RGB
    debris: Tuple[RGB, ...]


@dataclass
class ArenaHazard:
    """Deterministic telegraphed floor/air hazard (spire, pillar, geyser, obelisk, flare)."""

    kind: str  # visual style key
    x: float
    y: float  # anchor y (floor for rising hazards, ceiling for falling ones)
    width: int
    height: int
    warn: int
    active: int
    age: int = 0
    vx: float = 0.0
    vy: float = 0.0
    falling: bool = False

    @property
    def live(self) -> bool:
        return self.warn <= self.age < self.warn + self.active

    @property
    def done(self) -> bool:
        return self.age >= self.warn + self.active

    def rect(self, arena_bottom: int) -> pygame.Rect:
        if self.falling:
            return pygame.Rect(
                round(self.x - self.width / 2),
                round(self.y),
                self.width,
                self.height,
            )
        active_age = max(0, self.age - self.warn)
        # Smooth shoot-up and retract envelope so visuals match hitbox cleanly
        if active_age < 4:
            scale = (active_age + 1) / 4.0
        elif self.active - active_age < 5:
            scale = max(0.2, (self.active - active_age) / 5.0)
        else:
            scale = 1.0
        h = max(6, round(self.height * scale))
        return pygame.Rect(round(self.x - self.width / 2), arena_bottom - h, self.width, h)


@dataclass
class BossOrb:
    """Deterministic projectile thrown or summoned by a guardian."""

    x: float
    y: float
    vx: float
    vy: float
    gravity: float = 0.0
    radius: int = 5
    bounces: int = 0
    color: RGB = (255, 200, 120)
    core: RGB = (255, 250, 230)
    age: int = 0
    delay: int = 0  # hover telegraph frames before launching
    aim_target: Optional[Tuple[float, float]] = None
    launch_speed: float = 0.0


@dataclass
class SweepBeam:
    """Telegraphed straight or sweeping solar/beacon light ray."""

    x0: float
    y0: float
    angle: float  # radians
    ang_vel: float  # radians per frame during active sweep
    length: float
    width: int
    warn: int
    active: int
    color: RGB
    core: RGB
    age: int = 0

    @property
    def live(self) -> bool:
        return self.warn <= self.age < self.warn + self.active

    @property
    def done(self) -> bool:
        return self.age >= self.warn + self.active

    def end(self) -> Tuple[float, float]:
        return self.x0 + math.cos(self.angle) * self.length, self.y0 + math.sin(self.angle) * self.length


def _paint_orb(k: int, inner: RGB, mid: RGB, outer: RGB) -> pygame.Surface:
    r = (RING_R + 6) * k
    surf = pygame.Surface((r * 2, r * 2), pygame.SRCALPHA)
    steps = 24
    for step in range(steps, 0, -1):
        frac = step / steps
        t = 1.0 - frac
        if t < 0.5:
            u = t * 2.0
            col = tuple(round(outer[i] + (mid[i] - outer[i]) * u) for i in range(3))
        else:
            u = (t - 0.5) * 2.0
            col = tuple(round(mid[i] + (inner[i] - mid[i]) * u) for i in range(3))
        pygame.draw.circle(surf, col, (r, r), max(1, round(r * frac)))
    return surf


_ORB_CACHE: Dict[Tuple[RGB, RGB, RGB], pygame.Surface] = {}


def _get_orb(colors: Tuple[RGB, RGB, RGB]) -> pygame.Surface:
    surf = _ORB_CACHE.get(colors)
    if surf is None:
        surf = _ORB_CACHE[colors] = hd.painted(_paint_orb, *colors)
    return surf


class GuardianHall:
    """20x10-tile carved guardian chamber with one calm focal light and four sconces."""

    def __init__(self, game, arena: tuple, kind: str, palette: HallPalette) -> None:
        self.game = game
        self.kind = kind
        self.palette = palette
        self.x, self.y = arena[0] * 16, arena[1] * 16
        self.glow = [DARK] * len(LANTERNS)
        self.swing = [0.0] * len(LANTERNS)
        self.mode = "calm"  # "calm" | "rage" | "open"
        game.tilemap.set_barrier(solid_cells(arena), True)

    def light(self, index: int, glow: int) -> None:
        self.glow[index] = glow
        self.swing[index] = 1.0

    def light_all(self, glow: int) -> None:
        for i in range(len(LANTERNS)):
            self.light(i, glow)

    def set_mode(self, mode: str) -> None:
        self.mode = mode

    def shake(self) -> None:
        self.swing = [1.0] * len(LANTERNS)

    def update(self) -> None:
        self.swing = [s * 0.97 for s in self.swing]

    def _lantern_at(self, i: int, tick: int) -> Tuple[float, float]:
        return self.x + LANTERNS[i] + math.sin(tick * 0.1 + i * 1.8) * 2.5 * self.swing[i], self.y + LANTERN_Y

    def lights(self, tick: int) -> List[tuple]:
        pulse = 0.95 + 0.05 * math.sin(tick * 0.045)
        if self.mode == "open":
            pcol, rad, strength = self.palette.light_open, 290, 0.96
        elif self.mode == "rage":
            pcol, rad, strength = self.palette.light_rage, 265, 0.90 * pulse
        else:
            pcol, rad, strength = self.palette.light_calm, 260, 0.88 * pulse
        out = [(self.x + RING_X, self.y + RING_Y, rad, pcol, strength, 0.24 * pulse)]
        for i, glow in enumerate(self.glow):
            if glow:
                lx, ly = self._lantern_at(i, tick)
                col = self.palette.lantern_rage if glow == RAGE else self.palette.lantern_warm
                fl = 0.93 + 0.07 * math.sin(tick * 0.19 + i * 2.1)
                out.append((lx, ly + 20, 86, col, 0.74 * fl, 0.26 * fl))
        return out

    def render_back(self, surf, offset) -> None:
        colors = (
            self.palette.orb_open
            if self.mode == "open"
            else self.palette.orb_rage if self.mode == "rage" else self.palette.orb_calm
        )
        orb = _get_orb(colors)
        ox = self.x + RING_X - orb.get_width() // 2 - offset[0]
        oy = self.y + RING_Y - orb.get_height() // 2 - offset[1]
        surf.blit(orb, (ox, oy))
        surf.blit(self.game.assets[f"boss/{self.kind}_hall/back"], (self.x - offset[0], self.y - offset[1]))

    def render_front(self, surf, offset, tick: int) -> None:
        at = (self.x - LEFT * 16 - offset[0], self.y - TOP * 16 - offset[1])
        surf.blit(self.game.assets[f"boss/{self.kind}_hall/front"], at)
        lanterns = self.game.assets[f"boss/{self.kind}_lantern"]
        for i, glow in enumerate(self.glow):
            image = lanterns[min(glow, len(lanterns) - 1)]
            lx, ly = self._lantern_at(i, tick)
            surf.blit(image, (round(lx) - image.get_width() // 2 - offset[0], ly - offset[1]))


class GuardianBase:
    """Shared deterministic boss framework for Chapter 2-6 guardians."""

    kind: str = ""
    title_signs: Tuple[str, str] = ("gate", "guard")
    step_sfx: str = "step_stone"
    body_w: int = 26
    body_h: int = 38
    hall_palette: HallPalette
    finish_palette: FinishPalette
    opening_attack: str = ""
    sealed: bool = True
    x: float = 0.0
    y: float = 0.0
    vy: float = 0.0

    def __init__(self, game, spec: dict) -> None:
        self.game = game
        x0, y0, x1, y1 = spec["arena"]
        self.arena = pygame.Rect(x0 * 16, y0 * 16, (x1 - x0 + 1) * 16, (y1 - y0 + 1) * 16)
        self.floor = self.arena.bottom
        self.hall = GuardianHall(game, spec["arena"], self.kind, self.hall_palette)
        self.beaten = getattr(game, "boss_beaten", False)
        self.way_in = Gate(game.tilemap, spec["gates"][0], False)
        self.way_out = Gate(game.tilemap, spec["gates"][1], not self.beaten)

        self.face_active = self.kind
        self.face_after = f"{self.kind}_free"
        self.x = float(self.arena.right - 60)
        self.y = float(self.floor)
        self.vy = 0.0
        self.flip = True
        self.hp = 0 if self.beaten else HITS
        self.phase = 1
        self.state = "gone" if self.beaten else "wait"
        self.t = 0
        self.tick = 0
        self.title = 0
        self.flash = 0
        self.blinking = False
        self.grace = 0
        self.finish_side = 1

        # Adaptive rule-governed move selection (`rl-boss.md` `mixed` invariant)
        self.current_attack = ""
        self.last_attack = ""
        self.since_opening = 0
        self.attack_count = 0

        # Movement / sub-state helpers
        self.jump: Tuple[float, float, int, int] = (0.0, 0.0, 1, HOP_HEIGHT)  # (from_x, to_x, frames, height)
        self.rush_dir = -1
        self.rush_bounces = 0
        self.after_hop: Optional[str] = None
        self.target_x = float(self.arena.centerx)

        # Active combat entities & FX
        self.hazards: List[ArenaHazard] = []
        self.orbs: List[BossOrb] = []
        self.beams: List[SweepBeam] = []
        self.slashes: List[Slash] = []
        self.log: Optional[list] = None
        self.coins: List[list] = []
        self.talk_done = False

    # --- status properties (contract with Renderer, HUD, GameState, Story) ---
    @property
    def fighting(self) -> bool:
        return self.state not in ("wait", "defeat", "gone")

    @property
    def awake(self) -> bool:
        met = getattr(self.game, "boss_met", False)
        return self.fighting and (self.state != "intro" or met or self.t >= WAKE)

    @property
    def finishing(self) -> bool:
        return self.state == "defeat" and self.game.hitstop > 0

    @property
    def camera(self) -> Optional[Tuple[int, int]]:
        if self.state in ("wait", "gone"):
            return None
        return self.arena.center

    def bar_filled(self) -> float:
        if self.state != "intro":
            return 1.0
        start, end = (0, INTRO_AGAIN) if getattr(self.game, "boss_met", False) else (WAKE, INTRO)
        return max(0.0, min(1.0, (self.t - start) / max(1, end - start)))

    def rect(self) -> pygame.Rect:
        return pygame.Rect(round(self.x - self.body_w / 2), round(self.y - self.body_h), self.body_w, self.body_h)

    def _enter(self, state: str) -> None:
        self.state = state
        self.t = 0

    def _margin(self) -> float:
        return self.body_w / 2 + 12.0

    # --- subclass hooks ------------------------------------------------------
    def rest_frames(self) -> int:
        return (42, 32, 22)[self.phase - 1]

    def dazed_frames(self) -> int:
        return (165, 150, 135)[self.phase - 1]

    def available_attacks(self) -> Tuple[str, ...]:
        raise NotImplementedError

    def score_attack(self, name: str, player, dist_x: float, player_air: bool) -> float:
        return 1.0

    def start_attack(self, name: str, target) -> None:
        raise NotImplementedError

    def step_attack(self, target) -> None:
        raise NotImplementedError

    def attack_pose(self) -> Tuple[str, int]:
        return "attack", self.t // 6

    def extra_lights(self) -> List[tuple]:
        return []

    def render_custom(self, surf, offset: Tuple[int, int]) -> None:
        pass

    def render_finish_accent(self, surf, middle: int, ground: int, k: float) -> None:
        pass

    # --- rule-governed adaptive attack selection (`mixed` rules) -------------
    def _pick_attack(self, target) -> str:
        pool = list(self.available_attacks())
        if self.since_opening >= OPENING_CADENCE - 1 and self.opening_attack in pool:
            choice = self.opening_attack
        else:
            candidates = [a for a in pool if a != self.last_attack] or pool
            if target is not None:
                dist_x = abs(target.rect().centerx - self.x)
                player_air = target.rect().bottom < self.floor - 16
            else:
                dist_x, player_air = 120.0, False
            # Deterministic contextual scoring with rotation tie-breaker
            best_score = -1e9
            choice = candidates[0]
            for i, name in enumerate(candidates):
                sc = self.score_attack(name, target, dist_x, player_air)
                # Gentle deterministic rotation prevents narrow-range oscillation
                sc += 0.08 * ((i + self.attack_count) % len(candidates))
                if sc > best_score:
                    best_score = sc
                    choice = name
        self.last_attack = choice
        self.current_attack = choice
        self.attack_count += 1
        if choice == self.opening_attack:
            self.since_opening = 0
        else:
            self.since_opening += 1
        return choice

    # --- main simulation step (100% deterministic in Game.step) --------------
    def update(self, players) -> None:
        self.tick += 1
        self.t += 1
        if self.flash:
            self.flash -= 1
        if self.title:
            self.title += 1
        if self.grace:
            self.grace -= 1
        if self.way_in.update():
            self._sound("gate")
            self._shake(6)
        self.way_out.update()
        self.hall.update()
        for slash in self.slashes:
            slash.age += 1
        self.slashes = [s for s in self.slashes if s.age < Slash.LIFE]
        if self.log is not None:
            self.log[0] += self.log[2]
            self.log[1] += self.log[3]
            self.log[3] += 0.14
            self.log[4] += 1
            if self.log[1] >= self.floor:
                self.log[1], self.log[2], self.log[3] = float(self.floor), self.log[2] * 0.6, -abs(self.log[3]) * 0.35
            if self.log[4] > 76:
                self.log = None
        if self.coins:
            self._update_coins()

        target = next((p for p in players if p.lives > 0), None)
        if self.state == "wait":
            if target is not None and target.rect().left >= self.arena.left + 4:
                self.way_in.set(True)
                self._enter("intro")
            return
        if self.state == "gone":
            return
        if self.state == "defeat":
            self._step_defeat()
            return
        if self.state == "intro":
            self._step_intro()
            return

        if self.state == "hurt":
            self._step_hurt()
        elif self.state == "roar":
            self._step_roar()
        elif self.state == "hop":
            self._step_hop()
        elif self.state == "dazed":
            if self.t >= self.dazed_frames():
                self.grace = GRACE
                self._enter("rest")
        elif self.state == "rest":
            if target is not None:
                self.flip = target.rect().centerx < self.x
            if self.t >= self.rest_frames():
                move = self._pick_attack(target)
                self.start_attack(move, target)
        else:
            self.step_attack(target)

        self._step_hazards(players)
        self._step_orbs(players)
        self._step_beams(players)
        self._check_player_hits(players)
        self._check_projectiles()

    def _step_intro(self) -> None:
        seen = getattr(self.game, "boss_met", False)
        if self.t == 1 and seen:
            self.hall.light_all(WARM)
            self._sound("boss_roar")
        if not seen:
            for i in range(len(LANTERNS)):
                if self.t == LAMP_FROM + i * LAMP:
                    self.hall.light(i, WARM)
                    self._sound("taiko")
            if self.t == TALK_AT:
                story.say(self.game, f"{self.kind}_before")
            if self.t == WAKE:
                self.title = 1
                self._sound("boss_roar")
                self._shake(16)
                self.hall.shake()
        if self.t >= (INTRO_AGAIN if seen else INTRO):
            self.game.boss_met = True
            self._enter("rest")

    def _step_hurt(self) -> None:
        if self.y < self.floor:
            self.vy += FALL
            self.y = min(float(self.floor), self.y + self.vy)
        if self.t < HURT or self.y < self.floor:
            return
        self.vy = 0.0
        new_phase = min(LAST_PHASE, (HITS - self.hp) // HITS_PER_PHASE + 1)
        if new_phase > self.phase:
            self.phase = new_phase
            if self.phase == LAST_PHASE:
                self.hall.light_all(RAGE)
                self.hall.set_mode("rage")
                self._drop_heart()
            self._sound("boss_roar")
            self._shake(18)
            self.hall.shake()
            self._enter("roar")
            return
        self._start_hop(blinking=True)

    def _step_roar(self) -> None:
        if self.t >= ROAR:
            self._enter("rest")

    def _start_hop(self, blinking: bool = True, to_x: Optional[float] = None, after: Optional[str] = None) -> None:
        margin = self._margin()
        if to_x is None:
            left_spot = self.arena.left + margin + 12
            right_spot = self.arena.right - margin - 12
            to_x = right_spot if self.x < self.arena.centerx else left_spot
        self.jump = (self.x, float(to_x), HOP, HOP_HEIGHT)
        self.blinking = blinking
        self.after_hop = after
        self.flip = to_x < self.x
        self._sound("boss_leap")
        self._enter("hop")

    def _step_hop(self) -> None:
        x0, x1, dur, height = self.jump
        u = min(1.0, self.t / max(1, dur))
        self.x = x0 + (x1 - x0) * u
        self.y = self.floor - 4 * height * u * (1 - u)
        if self.t >= dur:
            self.x, self.y = x1, float(self.floor)
            self.blinking = False
            self._sound("land")
            nxt = self.after_hop
            self.after_hop = None
            if nxt:
                self._enter(nxt)
            else:
                self._enter("rest")

    def _step_defeat(self) -> None:
        if self.y < self.floor:
            self.vy += FALL
            self.y = min(float(self.floor), self.y + self.vy)
        if self.t < DEFEAT_LEN:
            if self.sealed and self.t % 4 == 0:
                self._ashes()
            if self.t in (18, 38, 56, 74, 92):
                spot = (self.x + _rand.uniform(-14, 14), self.y - _rand.uniform(10, self.body_h))
                self._sparks(12, spot)
                self._shake(6)
            return
        if self.t == DEFEAT_LEN:
            self._sound("bell")
            self._shake(14)
            self._sparks(36)
            self._celebrate_particles()
            self._shower_coins()
            self.hall.set_mode("open")
            self.hall.light_all(WARM)
        if self.t == DEFEAT_LEN + THANKS:
            if not self.talk_done:
                self.talk_done = True
                story.say(self.game, f"{self.kind}_after")
            self.way_in.set(False)
            self.way_out.set(False)
            self._sound("gate")
            self._enter("gone")

    # --- shared combat interaction (PR #211 + PR #215 invariants!) -----------
    def strike(self, spot=None, direction: Optional[int] = None) -> bool:
        """Land a hit on the guardian. Counts in EVERY active state (never blocked)."""
        if self.state in UNHURT or self.blinking:
            return False
        self.hp = max(0, self.hp - 1)
        self.flash = 8
        self.vy = 0.0
        # Cancel active hazards cleanly so no unfair leftover hits linger
        self.hazards.clear()
        self.orbs.clear()
        self.beams.clear()
        side = direction if direction in (-1, 1) else (-1 if self.flip else 1)
        cx, cy = spot or self.rect().center
        self.slashes.append(Slash(cx, cy, -0.22 * side, side * (86 if self.hp == 0 else 58)))
        self._sparks(24 if self.hp else 42, spot)
        self._sound("blade")
        if self.hp <= 0:
            self.finish_side = side
            self.game.hitstop = FINISH
            self.game.boss_beaten = self.beaten = True
            self._sound("boss_defeat")
            self._shake(20)
            self.hall.shake()
            self._enter("defeat")
            return True
        self._sound("boss_hurt")
        self._shake(12)
        self.game.hitstop = SLOW
        self._enter("hurt")
        return True

    def slashed(self, hit_rect: pygame.Rect) -> bool:
        """Sword slash from player."""
        if self.state in UNHURT or self.blinking:
            return False
        if not hit_rect.colliderect(self.rect().inflate(6, 4)):
            return False
        side = 1 if hit_rect.centerx >= self.x else -1
        return self.strike(hit_rect.center, side)

    def _check_player_hits(self, players) -> None:
        me = self.rect()
        for player in players:
            if player.lives <= 0 or player.invulnerable > 0:
                continue
            pr = player.rect()
            if not pr.colliderect(me):
                continue
            # 1. Active dash hits the guardian (and triggers log substitution if rushing!)
            if abs(player.dashing) >= DASH_MIN_ACTIVE_ABS:
                side = 1 if player.dashing > 0 else -1
                if self.state == "rush" and self.log is None:
                    self._spawn_log(pr.centerx, pr.bottom, -side)
                if self.strike(pr.center, side):
                    return
                continue
            # 2. Stomp from above kills/strikes and bounces the ninja cleanly up
            prev_bottom = getattr(player, "prev_bottom", pr.bottom)
            if player.velocity[1] >= 0 and prev_bottom <= me.top + STOMP_MARGIN + 6 and not self.blinking:
                if self.strike((pr.centerx, me.top), -1 if player.flip else 1):
                    player.velocity[1] = STOMP_BOUNCE_VELOCITY
                    player.air_time = 5
                    self._sound("stomp")
                    return
            # 3. Otherwise passive contact only hurts if boss is in an offensive state
            if self.state not in HARMLESS and not self.blinking and not self.grace:
                player.take_hit("boss", me.centerx)

    def _check_projectiles(self) -> None:
        if self.state in UNHURT or self.blinking:
            return
        me = self.rect()
        ps = getattr(self.game, "projectiles", None)
        if ps is None:
            return
        items = getattr(ps, "projectiles", None)
        if not items:
            return
        kept = []
        hit_done = False
        for proj in items:
            if hit_done:
                kept.append(proj)
                continue
            # Player projectiles have owner != "enemy" (owner is player id or None/0)
            if getattr(proj, "owner", None) == "enemy" or getattr(proj, "from_enemy", False):
                kept.append(proj)
                continue
            pr = (
                proj.rect()
                if hasattr(proj, "rect")
                else pygame.Rect(round(proj.pos[0] - 3), round(proj.pos[1] - 3), 6, 6)
            )
            if pr.colliderect(me):
                side = 1 if getattr(proj, "vx", 1) >= 0 else -1
                if self.strike(pr.center, side):
                    hit_done = True
                    continue
            kept.append(proj)
        if hit_done:
            ps.projectiles = kept

    # --- hazards, orbs, beams ------------------------------------------------
    def _step_hazards(self, players) -> None:
        kept = []
        for h in self.hazards:
            h.age += 1
            if h.falling and h.age >= h.warn:
                h.y += h.vy
                h.vy = min(5.5, h.vy + 0.24)
                if h.y + h.height >= self.floor:
                    self._sound("crumble", 0.55)
                    self._sparks(6, (h.x, self.floor - 2))
                    continue
            else:
                h.x += h.vx
            if h.age == h.warn and not h.falling:
                self._sound("ghost_fire" if h.kind in ("magma", "flare") else "boss_slam", 0.55)
            if h.live:
                hr = h.rect(self.floor)
                for p in players:
                    if p.lives > 0 and p.invulnerable <= 0 and abs(p.dashing) < DASH_MIN_ACTIVE_ABS:
                        if p.rect().colliderect(hr):
                            p.take_hit("boss", hr.centerx)
            if not h.done:
                kept.append(h)
        self.hazards = kept

    def _step_orbs(self, players) -> None:
        kept = []
        for orb in self.orbs:
            orb.age += 1
            if orb.delay > 0:
                orb.delay -= 1
                if orb.delay == 0 and orb.aim_target is not None and orb.launch_speed > 0:
                    dx = orb.aim_target[0] - orb.x
                    dy = orb.aim_target[1] - orb.y
                    n = math.hypot(dx, dy) or 1.0
                    orb.vx = dx / n * orb.launch_speed
                    orb.vy = dy / n * orb.launch_speed
                    self._sound("throw", 0.7)
                kept.append(orb)
                continue
            orb.x += orb.vx
            orb.y += orb.vy
            orb.vy += orb.gravity
            if orb.y + orb.radius >= self.floor:
                if orb.bounces > 0:
                    orb.y = float(self.floor - orb.radius)
                    orb.vy = -abs(orb.vy) * 0.72
                    orb.bounces -= 1
                    self._sound("land", 0.45)
                else:
                    self._sparks(5, (orb.x, self.floor - 2))
                    continue
            if not (
                self.arena.left - 8 <= orb.x <= self.arena.right + 8 and self.arena.top - 24 <= orb.y <= self.floor + 8
            ):
                continue
            hit_p = False
            or_rect = pygame.Rect(round(orb.x - orb.radius), round(orb.y - orb.radius), orb.radius * 2, orb.radius * 2)
            for p in players:
                if p.lives > 0 and p.invulnerable <= 0 and abs(p.dashing) < DASH_MIN_ACTIVE_ABS:
                    if p.rect().colliderect(or_rect):
                        p.take_hit("boss", round(orb.x))
                        hit_p = True
                        break
            if not hit_p and orb.age < 240:
                kept.append(orb)
        self.orbs = kept

    def _step_beams(self, players) -> None:
        kept = []
        for b in self.beams:
            b.age += 1
            if b.age == b.warn:
                self._sound("ghost_fire", 0.7)
                self._shake(6)
            if b.live:
                b.angle += b.ang_vel
                ex, ey = b.end()
                for p in players:
                    if p.lives > 0 and p.invulnerable <= 0 and abs(p.dashing) < DASH_MIN_ACTIVE_ABS:
                        if _segment_hits_rect(b.x0, b.y0, ex, ey, b.width * 0.5, p.rect()):
                            p.take_hit("boss", round(b.x0))
            if not b.done:
                kept.append(b)
        self.beams = kept

    # --- rewards & particles -------------------------------------------------
    def _drop_heart(self) -> None:
        from scripts import item_fx
        from scripts.collectables import HEART_IMAGE, Heart

        spot = [self.arena.centerx - 8, self.floor - 20]
        self.game.cm.hearts.append(Heart(spot, item_fx.image(HEART_IMAGE)))
        self._sparks(6, (spot[0] + 8, spot[1] + 8))
        emit_popup(self.game, "+1", (spot[0] + 8, spot[1]), GOLD, life=BIG_LIFE)

    def _shower_coins(self) -> None:
        from scripts.collectables import Collectables

        for i in range(COINS):
            coin = Collectables(self.game, (self.x - 8, self.y - 30), self.game.assets["coin"])
            spread = i * 0.618 % 1 * 2 - 1
            self.coins.append([coin, spread * 2.4, -2.2 - i / COINS * 2.0, BOUNCES])

    def _update_coins(self) -> None:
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
            coin.home = (x, float(self.floor - 16))
            coin.pos[:] = [x, y]
            coin.rect.topleft = (round(x), round(y))
            item[1:] = [vx, vy, bounces]
            if bounces > 0:
                flying.append(item)
        self.coins = flying

    def _spawn_log(self, x: float, y: float, side: int) -> None:
        self.log = [float(x), float(y), side * 1.8, -2.6, 0]
        self._sound("smoke")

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
        side = -1 if self.flip else 1
        spot = (self.x + side * 6 + _rand.uniform(-3, 3), self.y - self.body_h + 6 + _rand.uniform(-3, 5))
        color = _rand.choice(((255, 236, 200), (255, 206, 110), (255, 150, 60), (90, 70, 80)))
        speed = (_rand.uniform(-0.8, 0.8), _rand.uniform(-2.6, -1.2))
        self._scatter([dust.Debris(spot, speed, color, _rand.choice((1, 2, 2)), _rand.randint(24, 44))])

    def _celebrate_particles(self) -> None:
        chips = []
        colors = self.finish_palette.debris
        for k in range(60):
            a = k * math.tau / 60 + _rand.uniform(-0.1, 0.1)
            spd = _rand.uniform(1.2, 4.8)
            vel = (math.cos(a) * spd, math.sin(a) * spd - 2.2)
            chips.append(dust.Debris((self.x, self.y - 20), vel, _rand.choice(colors), 2, _rand.randint(36, 82)))
        self._scatter(chips)

    # --- rendering -----------------------------------------------------------
    def _pose(self) -> Tuple[str, int]:
        s = self.state
        if s == "gone":
            return "bow", self.tick // 38
        if s == "wait":
            return "guard", self.tick // 28
        if s == "intro":
            if self.t < WAKE and not getattr(self.game, "boss_met", False):
                return "guard", self.tick // 28
            return "roar", self.t // 6
        if s == "rest":
            return "idle", self.t // 9
        if s == "hop":
            return "leap", 0
        if s in ("roar", "dazed", "hurt", "defeat"):
            return s, self.t // (14 if s == "defeat" else 8)
        return self.attack_pose()

    def _sprite(self) -> Tuple[pygame.Surface, Tuple[int, int]]:
        action, frame = self._pose()
        look = f"{self.kind}_rage" if self.phase == LAST_PHASE and self.fighting else self.kind
        images = self.game.assets[f"boss/{look}/{action}"]
        img = images[max(0, frame) % len(images)]
        if self.flip:
            img = flip_x(img)
        x = round(self.x) - img.get_width() // 2
        if self.state == "windup" and self.t > 8:
            x += self.tick // 2 % 2
        return img, (x, round(self.y) - img.get_height())

    def lights(self) -> list:
        if self.finishing:
            return [(*self.arena.center, 900, (255, 255, 255), 1.0, 0.0)]
        out = self.hall.lights(self.tick)
        for h in self.hazards:
            k = 1.0 if h.live else 0.4
            col = self.hall_palette.light_rage if self.phase == LAST_PHASE else self.hall_palette.light_calm
            out.append((h.x, self.floor - 22 * k if not h.falling else h.y + 8, 36 + 38 * k, col, 0.72 * k, 0.28 * k))
        for orb in self.orbs:
            out.append((orb.x, orb.y, 44, orb.color, 0.65, 0.25))
        for b in self.beams:
            if b.live:
                ex, ey = b.end()
                out.append(((b.x0 + ex) * 0.5, (b.y0 + ey) * 0.5, 96, b.color, 0.8, 0.3))
        out.extend(self.extra_lights())
        return out

    def render_back(self, surf, offset=(0, 0)) -> None:
        self.hall.render_back(surf, offset)
        image = self.game.assets[f"boss/{self.kind}_gate"][0]
        self.way_in.render(surf, image, offset)
        self.way_out.render(surf, image, offset)

    def render_hall(self, surf, offset=(0, 0)) -> None:
        self.hall.render_front(surf, offset, self.tick)

    def render_over(self, surf, offset=(0, 0)) -> None:
        for slash in self.slashes:
            slash.render(surf, offset)

    def render_finish(self, surf) -> None:
        """Kurosawa-style silhouette finale unique to each guardian's light and sky."""
        fp = self.finish_palette
        k = 1 - self.game.hitstop / FINISH
        w, h = surf.get_size()
        middle, ground = w // 2, h * 2 // 3
        surf.fill(fp.sky)
        gpu_renderer.draw_circle(surf, fp.halo_outer, (middle, ground - 62), h * 0.37 + 10 * k)
        gpu_renderer.draw_circle(surf, fp.halo_inner, (middle, ground - 62), h * 0.32 + 10 * k)
        self.render_finish_accent(surf, middle, ground, k)
        surf.fill(fp.ink, (0, ground, w, h - ground))
        images = self.game.assets[f"boss/{self.kind}/hurt"]
        img = silhouette(flip_x(images[0]) if self.flip else images[0], fp.ink)
        surf.blit(img, (middle - img.get_width() // 2, ground - img.get_height()))
        side = self.finish_side
        ninja = self.game.player.animation.img()
        ninja = silhouette(flip_x(ninja) if side < 0 else ninja, fp.ink)
        far = middle + side * (56 + 28 * k)
        surf.blit(ninja, (round(far) - ninja.get_width() // 2, ground - ninja.get_height()))
        cut = min(1.0, 0.2 + k * 5)
        thick = 9.0 * (1 - max(0.0, k - 0.3) / 0.7)
        length = w * 1.05 * cut
        high = ground - 30 + length * CUT_BOW
        for color, wide in ((fp.cut_rim, 1.75), (WHITE, 1.0)):
            draw_cut(surf, color, middle, high, -0.09 * side, side * length, thick * wide)

    def render(self, surf, offset=(0, 0)) -> None:
        ox, oy = offset
        for coin, _, vy, bounces in self.coins:
            if vy < 0 and bounces == BOUNCES:
                coin.render(surf, offset)
        self.render_custom(surf, offset)
        self._render_hazards(surf, ox, oy)
        self._render_beams(surf, ox, oy)
        img, (x, y) = self._sprite()
        if self.flash:
            img = white_silhouette(img)
        if not (self.blinking and self.t // 4 % 2):
            surf.blit(img, (x - ox, y - oy))
        if self.state == "dazed":
            star = self.game.assets["boss/daze"][self.tick // 6 % 2]
            for k in range(3):
                a = self.tick * 0.09 + k * math.tau / 3
                sx = self.x + math.cos(a) * 16 - star.get_width() / 2
                sy = self.y - self.body_h - 8 + math.sin(a) * 4
                surf.blit(star, (round(sx - ox), round(sy - oy)))
        self._render_orbs(surf, ox, oy)
        if self.log is not None and (self.log[4] < 54 or self.log[4] % 2):
            turned = _turned(self.game.assets["boss/log"][0], self.log[4] // 7 % 4 if self.log[4] < 40 else 1)
            at = (round(self.log[0]) - turned.get_width() // 2, round(self.log[1]) - turned.get_height())
            surf.blit(turned, (at[0] - ox, at[1] - oy))

    def _render_hazards(self, surf, ox: int, oy: int) -> None:
        palettes = {
            "spire": ((46, 132, 186), (132, 232, 255), (235, 252, 255)),
            "shard": ((68, 152, 220), (160, 236, 255), (242, 252, 255)),
            "magma": ((196, 54, 28), (255, 146, 54), (255, 244, 186)),
            "geyser": ((32, 138, 176), (118, 224, 240), (236, 252, 255)),
            "obelisk": ((142, 98, 48), (224, 178, 92), (255, 238, 176)),
            "flare": ((196, 102, 34), (255, 192, 82), (255, 250, 214)),
        }
        for h in self.hazards:
            dark, mid, hi = palettes.get(h.kind, palettes["magma"])
            if not h.live:
                # Crisp readable telegraph shimmer before eruption or drop
                pulse = 0.5 + 0.5 * math.sin(h.age * 0.45)
                w = max(6, round(h.width * (0.7 + 0.35 * pulse)))
                wy = round(h.y - oy) if h.falling else self.floor - 4 - oy
                surf.fill(dark, (round(h.x - w / 2 - ox), wy, w, 4))
                surf.fill(hi, (round(h.x - w / 4 - ox), wy + 1, max(2, w // 2), 2))
            else:
                r = h.rect(self.floor)
                dr = pygame.Rect(r.x - ox, r.y - oy, r.w, r.h)
                if h.kind in ("spire", "shard"):
                    pts = (
                        [(dr.centerx, dr.top), (dr.right, dr.bottom), (dr.left, dr.bottom)]
                        if not h.falling
                        else [(dr.left, dr.top), (dr.right, dr.top), (dr.centerx, dr.bottom)]
                    )
                    gpu_renderer.draw_polygon(surf, dark, pts)
                    inner = (
                        [(dr.centerx, dr.top + 3), (dr.right - 2, dr.bottom), (dr.left + 2, dr.bottom)]
                        if not h.falling
                        else [(dr.left + 2, dr.top), (dr.right - 2, dr.top), (dr.centerx, dr.bottom - 3)]
                    )
                    gpu_renderer.draw_polygon(surf, mid, inner)
                    gpu_renderer.draw_line(surf, hi, (dr.centerx, dr.top + 2), (dr.centerx, dr.bottom - 2), 1)
                else:
                    surf.fill(dark, dr)
                    surf.fill(mid, dr.inflate(-2, -2))
                    surf.fill(hi, (dr.centerx - max(1, dr.w // 6), dr.top + 1, max(2, dr.w // 3), max(2, dr.h - 2)))

    def _render_orbs(self, surf, ox: int, oy: int) -> None:
        for orb in self.orbs:
            cx, cy = round(orb.x - ox), round(orb.y - oy)
            r = orb.radius + (1 if orb.delay > 0 and orb.age // 3 % 2 else 0)
            gpu_renderer.draw_circle(surf, orb.color, (cx, cy), r + 1)
            gpu_renderer.draw_circle(surf, orb.core, (cx, cy), max(2, r - 2))

    def _render_beams(self, surf, ox: int, oy: int) -> None:
        for b in self.beams:
            ex, ey = b.end()
            p0 = (round(b.x0 - ox), round(b.y0 - oy))
            p1 = (round(ex - ox), round(ey - oy))
            if not b.live:
                # Thin crisp telegraph sightline
                if b.age // 3 % 2 == 0:
                    gpu_renderer.draw_line(surf, b.color, p0, p1, 1)
                    gpu_renderer.draw_circle(surf, b.core, p0, 4)
            else:
                gpu_renderer.draw_line(surf, b.color, p0, p1, b.width + 4)
                gpu_renderer.draw_line(surf, b.core, p0, p1, max(2, b.width - 1))
                gpu_renderer.draw_circle(surf, b.core, p0, b.width)


def _segment_hits_rect(x0: float, y0: float, x1: float, y1: float, pad: float, rect: pygame.Rect) -> bool:
    """True when line segment (x0,y0)-(x1,y1) comes within `pad` px of `rect`."""
    cx, cy = rect.centerx, rect.centery
    rx, ry = rect.w * 0.5 + pad, rect.h * 0.5 + pad
    vx, vy = x1 - x0, y1 - y0
    l2 = vx * vx + vy * vy
    t = 0.0 if l2 <= 1e-6 else max(0.0, min(1.0, ((cx - x0) * vx + (cy - y0) * vy) / l2))
    px, py = x0 + vx * t, y0 + vy * t
    return abs(px - cx) <= rx and abs(py - cy) <= ry


__all__ = [
    "ArenaHazard",
    "BossOrb",
    "DARK",
    "FinishPalette",
    "GUARDIAN_POSES",
    "GUARDIAN_SOUNDS",
    "GuardianBase",
    "GuardianHall",
    "HallPalette",
    "LANTERNS",
    "LAST_PHASE",
    "RAGE",
    "SweepBeam",
    "WARM",
]
