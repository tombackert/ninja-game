"""The five Dragon Road chapter guardians for Chapters 2 through 6.

Each guardian honors `docs/story.md` and `docs/vibe.md`:
- Ch 2 (Underground, level 44): `RockWarden` — **The Stonebound** (岩守)
  The rock itself, grown around its gate. Seismic crystal spires, ceiling crystal
  rain, crag leap, and a rolling boulder charge.
- Ch 3 (Journey Across the World, level 45): `FireWarden` — **The Ember Keeper** (炎守)
  Keeper of the fire in the volcano where the Red Clan stole its flame. Marching
  magma pillars, volcanic ember volleys, cinder slash, and a caldera meteor dive.
- Ch 4 (The Sea, level 46): `TideWarden` — **The Tidebound** (潮守)
  The tide, with a will of its own. Crashing seafoam waves, abyssal geysers,
  bouncing sea pearls, and a riptide rush.
- Ch 5 (The Desert of Kings, level 47): `KingWarden` — **The Stone King** (王守)
  The king of stone risen from his throne. Solar scepter beams, sandstone
  obelisks, gilded sun-discs, and a heavy royal cleave.
- Ch 6 (Ancient Mars, level 48): `BeaconWarden` — **The Lamplighter** (灯守)
  An ancient stone-and-brass machine still waiting for its ships. Rotating
  lighthouse beam sweep, hovering signal-flare patrol, orb lanes, and overdrive surge.

Every guardian is 100% deterministic in `Game.step()`, winnable with bare hands,
allows every hit in any active state (PR #211), hops away blinking after a hit
(PR #215), and selects attacks with deterministic `mixed` anti-spam/opening
rules (`docs/experiments/rl-boss.md`).
"""

from __future__ import annotations

import math
from typing import Dict, List, Tuple, Type

from scripts import gpu_renderer
from scripts.guardian_base import (
    GUARDIAN_POSES,
    GUARDIAN_SOUNDS,
    LAST_PHASE,
    ArenaHazard,
    BossOrb,
    FinishPalette,
    GuardianBase,
    HallPalette,
    SweepBeam,
)


# ---------------------------------------------------------------------------
# Chapter 2: Underground — The Stonebound (rock_warden)
# ---------------------------------------------------------------------------
class RockWarden(GuardianBase):
    x: float
    y: float
    kind = "rock_warden"
    title_signs = ("rock", "ward")
    step_sfx = "step_stone"
    body_w, body_h = 30, 38
    opening_attack = "boulder"
    hall_palette = HallPalette(
        orb_calm=((228, 252, 255), (104, 212, 238), (30, 72, 128)),
        orb_rage=((242, 224, 255), (156, 112, 246), (52, 26, 108)),
        orb_open=((255, 252, 232), (255, 216, 146), (146, 124, 118)),
        light_calm=(132, 224, 248),
        light_rage=(186, 138, 255),
        light_open=(255, 232, 188),
        lantern_warm=(124, 222, 248),
        lantern_rage=(192, 132, 255),
    )
    finish_palette = FinishPalette(
        sky=(18, 20, 48),
        halo_outer=(74, 168, 228),
        halo_inner=(198, 246, 255),
        ink=(12, 10, 26),
        cut_rim=(136, 236, 255),
        debris=((180, 242, 255), (118, 206, 242), (192, 152, 255)),
    )

    def available_attacks(self) -> Tuple[str, ...]:
        if self.phase == 1:
            return ("quake", "boulder", "drop")
        return ("quake", "boulder", "drop", "slam_leap")

    def score_attack(self, name: str, player, dist_x: float, player_air: bool) -> float:
        if name == "boulder":
            return 2.0 if dist_x > 76 else 0.8
        if name == "quake":
            return 1.8 if not player_air else 0.7
        if name == "drop":
            return 1.7 if player_air or dist_x > 110 else 1.0
        return 1.6 if dist_x > 64 else 0.9

    def start_attack(self, name: str, target) -> None:
        if target is not None:
            self.flip = target.rect().centerx < self.x
            self.target_x = float(target.rect().centerx)
        self.rush_bounces = 1 if self.phase < LAST_PHASE else 2
        self._enter("windup")

    def step_attack(self, target) -> None:
        a = self.current_attack
        p = self.phase
        if a == "quake":
            warn_t = (32, 26, 22)[p - 1]
            if self.state == "windup" and self.t >= warn_t:
                self._sound("boss_slam")
                self._shake(12)
                self.hall.shake()
                count = (3, 4, 5)[p - 1]
                span = self.arena.width - 56
                start_x = self.arena.left + 28 + (14 if self.attack_count % 2 else 0)
                step = span / max(1, count - 1)
                for i in range(count):
                    hx = start_x + i * step
                    self.hazards.append(
                        ArenaHazard("spire", hx, self.floor, 16, 44, warn=(38, 32, 26)[p - 1] + i * 5, active=28)
                    )
                self._enter("recover")
            elif self.state == "recover" and self.t >= (44, 36, 28)[p - 1]:
                self._enter("rest")
        elif a == "drop":
            warn_t = (28, 24, 20)[p - 1]
            if self.state == "windup" and self.t >= warn_t:
                self._sound("boss_slam", 0.85)
                self._shake(10)
                count = (4, 5, 6)[p - 1]
                step = (self.arena.width - 48) / max(1, count - 1)
                offset = 12 if self.attack_count % 2 else 0
                for i in range(count):
                    hx = self.arena.left + 24 + offset + i * step
                    hx = min(self.arena.right - 22, hx)
                    self.hazards.append(
                        ArenaHazard(
                            "shard",
                            hx,
                            self.arena.top + 8,
                            12,
                            18,
                            warn=(34, 28, 24)[p - 1] + (i % 2) * 14,
                            active=90,
                            vy=1.6,
                            falling=True,
                        )
                    )
                self._enter("recover")
            elif self.state == "recover" and self.t >= (48, 38, 30)[p - 1]:
                self._enter("rest")
        elif a == "boulder":
            wind = (44, 38, 32)[p - 1]
            if self.state == "windup":
                if self.t == 1:
                    self.rush_dir = -1 if self.flip else 1
                if self.t >= wind:
                    self._sound("boss_charge")
                    self._shake(8)
                    self._enter("rush")
            elif self.state == "rush":
                spd = (3.0, 3.5, 4.0)[p - 1]
                self.x += self.rush_dir * spd
                margin = self._margin()
                hit_wall = (self.rush_dir < 0 and self.x <= self.arena.left + margin) or (
                    self.rush_dir > 0 and self.x >= self.arena.right - margin
                )
                if hit_wall:
                    self.x = max(self.arena.left + margin, min(self.arena.right - margin, self.x))
                    self._sound("boss_slam")
                    self._shake(14)
                    self.hall.shake()
                    self._sparks(16, (self.x + self.rush_dir * 12, self.y - 18))
                    if self.rush_bounces > 0:
                        self.rush_bounces -= 1
                        self.rush_dir = -self.rush_dir
                        self.flip = self.rush_dir < 0
                    else:
                        self._enter("dazed")
        elif a == "slam_leap":
            crouch = (30, 26, 22)[p - 1]
            if self.state == "windup":
                if target is not None and self.t < crouch - 8:
                    self.target_x = float(target.rect().centerx)
                    self.flip = self.target_x < self.x
                if self.t >= crouch:
                    margin = self._margin()
                    tx = max(self.arena.left + margin, min(self.arena.right - margin, self.target_x))
                    dur = (42, 38, 34)[p - 1]
                    self.jump = (self.x, tx, dur, 78)
                    self._sound("boss_leap")
                    self._enter("leap")
            elif self.state == "leap":
                x0, x1, dur, height = self.jump
                u = min(1.0, self.t / max(1, dur))
                self.x = x0 + (x1 - x0) * u
                self.y = self.floor - 4 * height * u * (1 - u)
                if self.t >= dur:
                    self.x, self.y = x1, float(self.floor)
                    self._sound("boss_slam")
                    self._shake(14)
                    self.hall.shake()
                    for side in (-1, 1):
                        sx = self.x + side * 42
                        if self.arena.left + 16 <= sx <= self.arena.right - 16:
                            self.hazards.append(ArenaHazard("spire", sx, self.floor, 16, 40, warn=20, active=24))
                    self._enter("recover")
            elif self.state == "recover" and self.t >= (38, 32, 26)[p - 1]:
                self._enter("rest")

    def attack_pose(self) -> Tuple[str, int]:
        if self.state == "windup":
            return "windup", self.t // 6
        if self.state == "leap":
            return "leap", 0 if self.t < self.jump[2] // 2 else 1
        if self.state == "rush":
            return "rush", self.t // 4
        if self.current_attack in ("drop", "quake"):
            return "special", self.t // 7
        return "attack", self.t // 7

    def render_custom(self, surf, offset: Tuple[int, int]) -> None:
        if self.state == "leap" and self.current_attack == "slam_leap":
            mark = self.game.assets["boss/marker"][self.t // 4 % 2]
            spot = (
                round(self.jump[1]) - mark.get_width() // 2 - offset[0],
                self.floor - mark.get_height() + 4 - offset[1],
            )
            surf.blit(mark, spot)


# ---------------------------------------------------------------------------
# Chapter 3: Journey Across the World — The Ember Keeper (fire_warden)
# ---------------------------------------------------------------------------
class FireWarden(GuardianBase):
    x: float
    y: float
    kind = "fire_warden"
    title_signs = ("flame", "ward")
    step_sfx = "step_stone"
    body_w, body_h = 26, 38
    opening_attack = "meteor"
    hall_palette = HallPalette(
        orb_calm=((255, 246, 206), (255, 164, 68), (148, 38, 22)),
        orb_rage=((255, 250, 222), (255, 92, 54), (112, 16, 28)),
        orb_open=((255, 252, 232), (255, 212, 132), (168, 108, 72)),
        light_calm=(255, 178, 92),
        light_rage=(255, 118, 78),
        light_open=(255, 228, 172),
        lantern_warm=(255, 166, 76),
        lantern_rage=(255, 106, 68),
    )
    finish_palette = FinishPalette(
        sky=(64, 16, 18),
        halo_outer=(228, 86, 34),
        halo_inner=(255, 210, 96),
        ink=(24, 8, 14),
        cut_rim=(255, 206, 108),
        debris=((255, 234, 148), (255, 152, 62), (234, 72, 42)),
    )

    def available_attacks(self) -> Tuple[str, ...]:
        if self.phase == 1:
            return ("pillar_sweep", "arc_fire", "meteor")
        return ("pillar_sweep", "arc_fire", "meteor", "flame_dash")

    def score_attack(self, name: str, player, dist_x: float, player_air: bool) -> float:
        if name == "meteor":
            return 1.9 if dist_x > 80 else 1.0
        if name == "pillar_sweep":
            return 1.8 if not player_air else 0.9
        if name == "arc_fire":
            return 1.7 if dist_x > 70 else 0.9
        return 1.6 if dist_x < 130 else 1.0

    def start_attack(self, name: str, target) -> None:
        if target is not None:
            self.flip = target.rect().centerx < self.x
            self.target_x = float(target.rect().centerx)
        self._enter("windup")

    def step_attack(self, target) -> None:
        a = self.current_attack
        p = self.phase
        if a == "pillar_sweep":
            warn_t = (30, 26, 20)[p - 1]
            if self.state == "windup" and self.t >= warn_t:
                self._sound("boss_slam")
                self._shake(10)
                direction = -1 if self.flip else 1
                count = (5, 6, 7)[p - 1]
                start = self.arena.right - 26 if direction < 0 else self.arena.left + 26
                step = (self.arena.width - 52) / max(1, count - 1)
                for i in range(count):
                    hx = start + direction * i * step
                    self.hazards.append(
                        ArenaHazard("magma", hx, self.floor, 15, 48, warn=24 + i * (11, 9, 8)[p - 1], active=24)
                    )
                self._enter("recover")
            elif self.state == "recover" and self.t >= (44, 34, 26)[p - 1]:
                self._enter("rest")
        elif a == "arc_fire":
            warn_t = (28, 24, 20)[p - 1]
            if self.state == "windup" and self.t >= warn_t:
                self._sound("throw")
                direction = -1 if self.flip else 1
                count = (3, 4, 5)[p - 1]
                for i in range(count):
                    spd = 1.4 + i * 0.65
                    vy = -3.4 - (i % 2) * 0.55
                    self.orbs.append(
                        BossOrb(
                            self.x + direction * 10,
                            self.y - 26,
                            direction * spd,
                            vy,
                            gravity=0.09,
                            radius=5,
                            bounces=1,
                            color=(255, 118, 42),
                            core=(255, 242, 168),
                        )
                    )
                self._enter("recover")
            elif self.state == "recover" and self.t >= (38, 30, 24)[p - 1]:
                self._enter("rest")
        elif a == "meteor":
            crouch = (32, 26, 22)[p - 1]
            if self.state == "windup":
                if target is not None and self.t < crouch - 8:
                    self.target_x = float(target.rect().centerx)
                    self.flip = self.target_x < self.x
                if self.t >= crouch:
                    margin = self._margin()
                    tx = max(self.arena.left + margin, min(self.arena.right - margin, self.target_x))
                    self.jump = (self.x, tx, (44, 38, 34)[p - 1], 96)
                    self._sound("boss_leap")
                    self._enter("leap")
            elif self.state == "leap":
                x0, x1, dur, height = self.jump
                u = min(1.0, self.t / max(1, dur))
                self.x = x0 + (x1 - x0) * u
                self.y = self.floor - 4 * height * u * (1 - u)
                if self.t >= dur:
                    self.x, self.y = x1, float(self.floor)
                    self._sound("boss_slam")
                    self._shake(16)
                    self.hall.shake()
                    self._sparks(18, (self.x, self.floor - 6))
                    for side in (-1, 1):
                        self.orbs.append(
                            BossOrb(
                                self.x + side * 10,
                                self.floor - 10,
                                side * (2.2, 2.6, 3.0)[p - 1],
                                -1.4,
                                gravity=0.08,
                                radius=5,
                                bounces=1,
                                color=(255, 118, 42),
                                core=(255, 246, 178),
                            )
                        )
                    # Halberd embeds in the floor -> signature punish opening!
                    self._enter("dazed")
        elif a == "flame_dash":
            wind = (36, 30, 26)[p - 1]
            if self.state == "windup":
                if self.t == 1:
                    self.rush_dir = -1 if self.flip else 1
                if self.t >= wind:
                    self._sound("boss_charge")
                    self._enter("rush")
            elif self.state == "rush":
                spd = (3.4, 3.9, 4.4)[p - 1]
                self.x += self.rush_dir * spd
                if self.t in (12, 26, 40):
                    self.hazards.append(ArenaHazard("magma", self.x, self.floor, 14, 36, warn=18, active=24))
                margin = self._margin()
                if (self.rush_dir < 0 and self.x <= self.arena.left + margin) or (
                    self.rush_dir > 0 and self.x >= self.arena.right - margin
                ):
                    self.x = max(self.arena.left + margin, min(self.arena.right - margin, self.x))
                    self._sound("boss_slam", 0.7)
                    self._enter("recover")
            elif self.state == "recover" and self.t >= (34, 28, 22)[p - 1]:
                self._enter("rest")

    def attack_pose(self) -> Tuple[str, int]:
        if self.state == "windup":
            return "windup", self.t // 6
        if self.state == "leap":
            return "leap", 0 if self.t < self.jump[2] // 2 else 1
        if self.state == "rush":
            return "rush", self.t // 4
        if self.current_attack == "pillar_sweep":
            return "special", self.t // 7
        return "attack", self.t // 7

    def render_custom(self, surf, offset: Tuple[int, int]) -> None:
        if self.state == "leap" and self.current_attack == "meteor":
            mark = self.game.assets["boss/marker"][self.t // 4 % 2]
            spot = (
                round(self.jump[1]) - mark.get_width() // 2 - offset[0],
                self.floor - mark.get_height() + 4 - offset[1],
            )
            surf.blit(mark, spot)


# ---------------------------------------------------------------------------
# Chapter 4: The Sea — The Tidebound (tide_warden)
# ---------------------------------------------------------------------------
class TideWarden(GuardianBase):
    x: float
    y: float
    kind = "tide_warden"
    title_signs = ("tide", "ward")
    step_sfx = "step_stone"
    body_w, body_h = 26, 38
    opening_attack = "whirl"
    hall_palette = HallPalette(
        orb_calm=((232, 254, 252), (104, 218, 224), (24, 96, 134)),
        orb_rage=((216, 252, 255), (66, 178, 232), (16, 48, 108)),
        orb_open=((255, 252, 232), (248, 220, 152), (92, 154, 168)),
        light_calm=(126, 232, 238),
        light_rage=(96, 198, 255),
        light_open=(252, 236, 196),
        lantern_warm=(124, 234, 230),
        lantern_rage=(106, 196, 255),
    )
    finish_palette = FinishPalette(
        sky=(12, 42, 68),
        halo_outer=(56, 176, 198),
        halo_inner=(210, 252, 248),
        ink=(8, 20, 34),
        cut_rim=(136, 246, 242),
        debris=((216, 254, 252), (104, 220, 234), (168, 236, 255)),
    )

    def available_attacks(self) -> Tuple[str, ...]:
        if self.phase == 1:
            return ("surge", "geyser", "whirl")
        return ("surge", "geyser", "whirl", "trident_fan")

    def score_attack(self, name: str, player, dist_x: float, player_air: bool) -> float:
        if name == "whirl":
            return 1.9 if dist_x > 80 else 0.9
        if name == "surge":
            return 1.8 if not player_air else 0.8
        if name == "geyser":
            return 1.6 if dist_x < 120 else 1.1
        return 1.7 if player_air or dist_x > 70 else 1.0

    def start_attack(self, name: str, target) -> None:
        if target is not None:
            self.flip = target.rect().centerx < self.x
            self.target_x = float(target.rect().centerx)
        self._enter("windup")

    def step_attack(self, target) -> None:
        a = self.current_attack
        p = self.phase
        if a == "surge":
            warn_t = (32, 26, 22)[p - 1]
            if self.state == "windup" and self.t >= warn_t:
                self._sound("splash")
                self._shake(8)
                direction = -1 if self.flip else 1
                spd = (2.3, 2.7, 3.1)[p - 1]
                start_x = self.x + direction * 16
                self.hazards.append(
                    ArenaHazard("geyser", start_x, self.floor, 18, 22, warn=12, active=110, vx=direction * spd)
                )
                if p == LAST_PHASE:
                    opp = self.arena.right - 20 if direction > 0 else self.arena.left + 20
                    self.hazards.append(
                        ArenaHazard("geyser", opp, self.floor, 16, 20, warn=32, active=100, vx=-direction * spd * 0.9)
                    )
                self._enter("recover")
            elif self.state == "recover" and self.t >= (44, 34, 28)[p - 1]:
                self._enter("rest")
        elif a == "geyser":
            warn_t = (28, 24, 20)[p - 1]
            if self.state == "windup" and self.t >= warn_t:
                self._sound("spring", 0.8)
                self._shake(8)
                count = (3, 4, 5)[p - 1]
                step = (self.arena.width - 54) / max(1, count - 1)
                shift = 12 if self.attack_count % 2 else 0
                for i in range(count):
                    hx = min(self.arena.right - 22, self.arena.left + 26 + shift + i * step)
                    self.hazards.append(
                        ArenaHazard(
                            "geyser", hx, self.floor, 16, 54, warn=(40, 34, 28)[p - 1] + (i % 2) * 10, active=28
                        )
                    )
                self._enter("recover")
            elif self.state == "recover" and self.t >= (44, 34, 26)[p - 1]:
                self._enter("rest")
        elif a == "trident_fan":
            warn_t = (26, 22, 18)[p - 1]
            if self.state == "windup" and self.t >= warn_t:
                self._sound("throw")
                direction = -1 if self.flip else 1
                count = (3, 4, 5)[p - 1]
                for i in range(count):
                    vx = direction * (1.7 + i * 0.55)
                    vy = -2.4 - (i % 2) * 0.65
                    self.orbs.append(
                        BossOrb(
                            self.x + direction * 10,
                            self.y - 24,
                            vx,
                            vy,
                            gravity=0.075,
                            radius=5,
                            bounces=1,
                            color=(64, 206, 226),
                            core=(232, 255, 255),
                        )
                    )
                self._enter("recover")
            elif self.state == "recover" and self.t >= (36, 28, 22)[p - 1]:
                self._enter("rest")
        elif a == "whirl":
            wind = (40, 34, 28)[p - 1]
            if self.state == "windup":
                if self.t == 1:
                    self.rush_dir = -1 if self.flip else 1
                if self.t >= wind:
                    self._sound("splash")
                    self._sound("boss_charge", 0.8)
                    self._enter("rush")
            elif self.state == "rush":
                spd = (3.2, 3.7, 4.2)[p - 1]
                self.x += self.rush_dir * spd
                margin = self._margin()
                if (self.rush_dir < 0 and self.x <= self.arena.left + margin) or (
                    self.rush_dir > 0 and self.x >= self.arena.right - margin
                ):
                    self.x = max(self.arena.left + margin, min(self.arena.right - margin, self.x))
                    self._sound("boss_slam", 0.85)
                    self._shake(12)
                    self.hall.shake()
                    self._enter("dazed")

    def attack_pose(self) -> Tuple[str, int]:
        if self.state == "windup":
            return "windup", self.t // 6
        if self.state == "rush":
            return "rush", self.t // 4
        if self.current_attack in ("surge", "geyser"):
            return "special", self.t // 7
        return "attack", self.t // 7


# ---------------------------------------------------------------------------
# Chapter 5: The Desert of Kings — The Stone King (king_warden)
# ---------------------------------------------------------------------------
class KingWarden(GuardianBase):
    x: float
    y: float
    kind = "king_warden"
    title_signs = ("king", "ward")
    step_sfx = "step_sand"
    body_w, body_h = 28, 40
    opening_attack = "royal_cleave"
    hall_palette = HallPalette(
        orb_calm=((255, 252, 224), (252, 206, 102), (176, 108, 42)),
        orb_rage=((255, 248, 224), (255, 146, 62), (146, 46, 26)),
        orb_open=((255, 254, 236), (255, 224, 152), (186, 142, 86)),
        light_calm=(255, 218, 128),
        light_rage=(255, 156, 86),
        light_open=(255, 238, 186),
        lantern_warm=(255, 208, 104),
        lantern_rage=(255, 134, 72),
    )
    finish_palette = FinishPalette(
        sky=(74, 38, 18),
        halo_outer=(232, 162, 54),
        halo_inner=(255, 240, 156),
        ink=(26, 14, 10),
        cut_rim=(255, 228, 124),
        debris=((255, 244, 178), (242, 192, 86), (212, 138, 62)),
    )

    def available_attacks(self) -> Tuple[str, ...]:
        if self.phase == 1:
            return ("scepter_beam", "sand_pillars", "royal_cleave")
        return ("scepter_beam", "sand_pillars", "royal_cleave", "crown_rings")

    def score_attack(self, name: str, player, dist_x: float, player_air: bool) -> float:
        if name == "royal_cleave":
            return 1.9 if dist_x < 130 else 1.0
        if name == "scepter_beam":
            return 1.8 if dist_x > 85 else 0.9
        if name == "sand_pillars":
            return 1.7 if not player_air else 0.8
        return 1.7 if player_air or dist_x > 75 else 1.0

    def start_attack(self, name: str, target) -> None:
        if target is not None:
            self.flip = target.rect().centerx < self.x
            self.target_x = float(target.rect().centerx)
        self._enter("windup")

    def step_attack(self, target) -> None:
        a = self.current_attack
        p = self.phase
        if a == "scepter_beam":
            warn_t = (24, 20, 16)[p - 1]
            if self.state == "windup" and self.t >= warn_t:
                direction = -1 if self.flip else 1
                angle = math.pi if direction < 0 else 0.0
                # Low beam to jump over; Phase 3 adds a second higher angled beam after
                by = self.floor - 13
                self.beams.append(
                    SweepBeam(
                        self.x + direction * 14,
                        by,
                        angle,
                        0.0,
                        self.arena.width - 16,
                        8,
                        warn=(34, 28, 24)[p - 1],
                        active=24,
                        color=(255, 178, 56),
                        core=(255, 252, 224),
                    )
                )
                if p == LAST_PHASE:
                    self.beams.append(
                        SweepBeam(
                            self.x + direction * 14,
                            self.floor - 36,
                            angle,
                            0.0,
                            self.arena.width - 16,
                            7,
                            warn=52,
                            active=22,
                            color=(255, 128, 52),
                            core=(255, 248, 212),
                        )
                    )
                self._enter("recover")
            elif self.state == "recover" and self.t >= (64, 56, 76)[p - 1]:
                self._enter("rest")
        elif a == "sand_pillars":
            warn_t = (28, 24, 20)[p - 1]
            if self.state == "windup" and self.t >= warn_t:
                self._sound("boss_slam")
                self._shake(12)
                count = (3, 4, 5)[p - 1]
                step = (self.arena.width - 56) / max(1, count - 1)
                shift = 14 if self.attack_count % 2 else 0
                for i in range(count):
                    hx = min(self.arena.right - 22, self.arena.left + 26 + shift + i * step)
                    self.hazards.append(
                        ArenaHazard("obelisk", hx, self.floor, 18, 46, warn=(38, 32, 26)[p - 1] + i * 6, active=28)
                    )
                self._enter("recover")
            elif self.state == "recover" and self.t >= (44, 36, 28)[p - 1]:
                self._enter("rest")
        elif a == "crown_rings":
            warn_t = (24, 20, 16)[p - 1]
            if self.state == "windup" and self.t >= warn_t:
                self._sound("boss_roar", 0.55)
                count = (3, 4, 5)[p - 1]
                tx = self.target_x if target is None else float(target.rect().centerx)
                ty = float(self.floor - 10) if target is None else float(target.rect().centery)
                for i in range(count):
                    spread = (i - (count - 1) / 2) * 20
                    self.orbs.append(
                        BossOrb(
                            self.x + spread,
                            self.y - 46 - abs(spread) * 0.2,
                            0.0,
                            0.0,
                            radius=5,
                            color=(248, 194, 62),
                            core=(255, 252, 224),
                            delay=20 + i * (14, 12, 10)[p - 1],
                            aim_target=(tx, ty),
                            launch_speed=(2.8, 3.2, 3.6)[p - 1],
                        )
                    )
                self._enter("recover")
            elif self.state == "recover" and self.t >= (52, 44, 38)[p - 1]:
                self._enter("rest")
        elif a == "royal_cleave":
            wind = (40, 34, 28)[p - 1]
            if self.state == "windup":
                if self.t == 1:
                    self.rush_dir = -1 if self.flip else 1
                if self.t >= wind:
                    self._sound("boss_charge")
                    self._enter("rush")
            elif self.state == "rush":
                spd = (2.8, 3.3, 3.8)[p - 1]
                self.x += self.rush_dir * spd
                margin = self._margin()
                reached = (self.rush_dir < 0 and self.x <= self.arena.left + margin) or (
                    self.rush_dir > 0 and self.x >= self.arena.right - margin
                )
                if reached or self.t >= 48:
                    self.x = max(self.arena.left + margin, min(self.arena.right - margin, self.x))
                    self._sound("boss_slam")
                    self._shake(14)
                    self.hall.shake()
                    for side in (-1, 1):
                        sx = self.x + side * 34
                        if self.arena.left + 14 <= sx <= self.arena.right - 14:
                            self.hazards.append(ArenaHazard("obelisk", sx, self.floor, 16, 36, warn=18, active=22))
                    self._enter("dazed")

    def attack_pose(self) -> Tuple[str, int]:
        if self.state == "windup":
            return "windup", self.t // 6
        if self.state == "rush":
            return "rush", self.t // 5
        if self.current_attack in ("scepter_beam", "crown_rings"):
            return "special", self.t // 7
        return "attack", self.t // 7


# ---------------------------------------------------------------------------
# Chapter 6: Ancient Mars — The Lamplighter (beacon_warden)
# ---------------------------------------------------------------------------
class BeaconWarden(GuardianBase):
    x: float
    y: float
    kind = "beacon_warden"
    title_signs = ("lamp", "ward")
    step_sfx = "step_stone"
    body_w, body_h = 26, 38
    opening_attack = "overdrive"
    hall_palette = HallPalette(
        orb_calm=((255, 252, 232), (246, 178, 98), (138, 56, 46)),
        orb_rage=((255, 240, 224), (244, 92, 74), (96, 22, 42)),
        orb_open=((255, 254, 240), (255, 218, 148), (168, 114, 92)),
        light_calm=(252, 194, 124),
        light_rage=(255, 118, 96),
        light_open=(255, 236, 196),
        lantern_warm=(255, 196, 112),
        lantern_rage=(255, 112, 86),
    )
    finish_palette = FinishPalette(
        sky=(64, 24, 34),
        halo_outer=(228, 116, 66),
        halo_inner=(255, 238, 178),
        ink=(24, 10, 20),
        cut_rim=(255, 224, 144),
        debris=((255, 244, 194), (246, 168, 92), (218, 96, 76)),
    )

    def available_attacks(self) -> Tuple[str, ...]:
        if self.phase == 1:
            return ("lens_sweep", "hover_drop", "overdrive")
        return ("lens_sweep", "hover_drop", "overdrive", "orb_lanes")

    def score_attack(self, name: str, player, dist_x: float, player_air: bool) -> float:
        if name == "overdrive":
            return 1.9 if dist_x > 80 else 0.9
        if name == "lens_sweep":
            return 1.8 if dist_x > 70 else 1.0
        if name == "hover_drop":
            return 1.7 if not player_air else 0.9
        return 1.7 if player_air or dist_x > 90 else 1.0

    def start_attack(self, name: str, target) -> None:
        if target is not None:
            self.flip = target.rect().centerx < self.x
            self.target_x = float(target.rect().centerx)
        self._enter("windup")

    def step_attack(self, target) -> None:
        a = self.current_attack
        p = self.phase
        if a == "lens_sweep":
            warn_t = (24, 20, 16)[p - 1]
            if self.state == "windup" and self.t >= warn_t:
                direction = -1 if self.flip else 1
                # Starts high diagonal and sweeps downward smoothly across the chamber
                start_ang = math.pi - 0.55 if direction < 0 else 0.55
                ang_vel = (0.015 if direction < 0 else -0.015) * (1.0, 1.15, 1.3)[p - 1]
                self.beams.append(
                    SweepBeam(
                        self.x + direction * 6,
                        self.y - 30,
                        start_ang,
                        ang_vel,
                        self.arena.width,
                        8,
                        warn=(34, 28, 24)[p - 1],
                        active=34,
                        color=(255, 168, 72) if p < LAST_PHASE else (255, 98, 74),
                        core=(255, 252, 226),
                    )
                )
                self._enter("recover")
            elif self.state == "recover" and self.t >= (68, 58, 50)[p - 1]:
                self._enter("rest")
        elif a == "hover_drop":
            wind = (22, 18, 16)[p - 1]
            if self.state == "windup":
                if self.t >= wind:
                    margin = self._margin() + 14
                    to_x = self.arena.right - margin if self.x < self.arena.centerx else self.arena.left + margin
                    self.jump = (self.x, float(to_x), (66, 56, 48)[p - 1], 46)
                    self.flip = to_x < self.x
                    self._sound("boss_leap", 0.75)
                    self._enter("leap")
            elif self.state == "leap":
                x0, x1, dur, height = self.jump
                u = min(1.0, self.t / max(1, dur))
                self.x = x0 + (x1 - x0) * u
                # Smooth hover arc: rises quickly, glides level, lands softly
                lift = math.sin(u * math.pi) ** 0.55
                self.y = self.floor - height * lift
                drops = (3, 4, 5)[p - 1]
                step_f = max(1, dur // (drops + 1))
                if self.t % step_f == 0 and self.t < dur - 6:
                    self.hazards.append(
                        ArenaHazard("flare", self.x, self.floor, 15, 42, warn=(34, 28, 24)[p - 1], active=24)
                    )
                if self.t >= dur:
                    self.x, self.y = x1, float(self.floor)
                    self._sound("land")
                    self._enter("recover")
            elif self.state == "recover" and self.t >= (34, 28, 22)[p - 1]:
                self._enter("rest")
        elif a == "orb_lanes":
            warn_t = (24, 20, 16)[p - 1]
            if self.state == "windup" and self.t >= warn_t:
                self._sound("throw")
                direction = -1 if self.flip else 1
                count = (3, 4, 5)[p - 1]
                spd = (2.4, 2.8, 3.3)[p - 1]
                for i in range(count):
                    # Alternating low (jumpable) and mid-high (run-under) signal lanes
                    oy = self.floor - (12 if i % 2 == 0 else 32)
                    self.orbs.append(
                        BossOrb(
                            self.x + direction * 12,
                            oy,
                            direction * spd,
                            0.0,
                            radius=5,
                            color=(255, 174, 76),
                            core=(255, 252, 226),
                            delay=i * 12,
                        )
                    )
                self._enter("recover")
            elif self.state == "recover" and self.t >= (46, 38, 30)[p - 1]:
                self._enter("rest")
        elif a == "overdrive":
            wind = (42, 36, 30)[p - 1]
            if self.state == "windup":
                if self.t == 1:
                    self.rush_dir = -1 if self.flip else 1
                if self.t >= wind:
                    self._sound("boss_charge")
                    self._enter("rush")
            elif self.state == "rush":
                spd = (3.4, 3.9, 4.4)[p - 1]
                self.x += self.rush_dir * spd
                margin = self._margin()
                if (self.rush_dir < 0 and self.x <= self.arena.left + margin) or (
                    self.rush_dir > 0 and self.x >= self.arena.right - margin
                ):
                    self.x = max(self.arena.left + margin, min(self.arena.right - margin, self.x))
                    self._sound("boss_slam")
                    self._shake(14)
                    self.hall.shake()
                    self._sparks(18, (self.x + self.rush_dir * 10, self.y - 22))
                    self._enter("dazed")

    def attack_pose(self) -> Tuple[str, int]:
        if self.state == "windup":
            return "windup", self.t // 6
        if self.state == "leap":
            return "leap", self.t // 6
        if self.state == "rush":
            return "rush", self.t // 4
        if self.current_attack in ("lens_sweep", "orb_lanes"):
            return "special", self.t // 7
        return "attack", self.t // 7

    def render_finish_accent(self, surf, middle: int, ground: int, k: float) -> None:
        # Twin tiny Martian moons flanking the giant beacon lens
        gpu_renderer.draw_circle(surf, (242, 186, 138), (middle - 96, ground - 118), 7)
        gpu_renderer.draw_circle(surf, (220, 152, 118), (middle + 108, ground - 102), 5)


GUARDIAN_CLASSES: Dict[str, Type[GuardianBase]] = {
    "rock_warden": RockWarden,
    "fire_warden": FireWarden,
    "tide_warden": TideWarden,
    "king_warden": KingWarden,
    "beacon_warden": BeaconWarden,
}

GUARDIAN_KINDS: Tuple[str, ...] = tuple(GUARDIAN_CLASSES)


def guardian_looks() -> Tuple[str, ...]:
    out: List[str] = []
    for k in GUARDIAN_KINDS:
        out.append(k)
        out.append(f"{k}_rage")
    return tuple(out)


def guardian_hall_assets() -> Tuple[str, ...]:
    out: List[str] = []
    for k in GUARDIAN_KINDS:
        out.extend((f"{k}_gate", f"{k}_lantern"))
    return tuple(out)


def make_guardian(game, spec: dict) -> GuardianBase:
    kind = spec["kind"]
    cls = GUARDIAN_CLASSES[kind]
    for look in (kind, f"{kind}_rage"):
        for pose in GUARDIAN_POSES:
            game.assets[f"boss/{look}/{pose}"]
    for name in (f"{kind}_gate", f"{kind}_lantern", "daze", "log", "marker"):
        game.assets[f"boss/{name}"]
    for part in ("back", "front"):
        game.assets[f"boss/{kind}_hall/{part}"]
    preload = getattr(game.audio, "preload_sfx", None)
    if preload is not None:
        for name in GUARDIAN_SOUNDS:
            preload(name)
    return cls(game, spec)


__all__ = [
    "BeaconWarden",
    "FireWarden",
    "GUARDIAN_CLASSES",
    "GUARDIAN_KINDS",
    "GUARDIAN_POSES",
    "GUARDIAN_SOUNDS",
    "KingWarden",
    "RockWarden",
    "TideWarden",
    "guardian_hall_assets",
    "guardian_looks",
    "make_guardian",
]
