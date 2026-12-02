"""Diverse scripted/rule-based ninja opponents for Shadow Duel.

Serves two critical roles:
  1. Curriculum & league diversity during RL training so the policy faces rushers,
     zoners, acrobats, and a strong rule-based Tactician boss.
  2. Honest, tough baseline benchmark to PROVE the ROI of RL vs hand-coded AI!
"""

from __future__ import annotations

import math
import random
from abc import ABC, abstractmethod
from typing import Dict, Type

from scripts.constants import SWORD_REACH
from scripts.duel.actions import (
    ACT_DASH_LEFT,
    ACT_DASH_RIGHT,
    ACT_IDLE,
    ACT_JUMP,
    ACT_JUMP_SLASH,
    ACT_LEFT,
    ACT_LEFT_JUMP,
    ACT_RIGHT,
    ACT_RIGHT_JUMP,
    ACT_ROLL_LEFT,
    ACT_ROLL_RIGHT,
    ACT_SLASH_LEFT,
    ACT_SLASH_RIGHT,
    ACT_STAR_LEFT,
    ACT_STAR_RIGHT,
)
from scripts.duel.arena import ARENA_W_PX, TILE_SIZE
from scripts.duel.sim import DuelSim


class DuelBot(ABC):
    """Base class for scripted Duel opponents."""

    name: str = "base"

    def __init__(self, seed: int = 0) -> None:
        self.rng = random.Random(seed)

    def reset(self, seed: int | None = None) -> None:
        if seed is not None:
            self.rng.seed(seed)

    @abstractmethod
    def act(self, sim: DuelSim, fighter_id: int) -> int:
        pass


def _incoming_star(sim: DuelSim, fighter_id: int, max_dist: float = 52.0):
    """Return the closest hostile projectile heading toward `fighter_id` within `max_dist`, or None."""
    me = sim.fighters[fighter_id]
    best = None
    best_d = max_dist * max_dist
    for p in sim.projectiles:
        if p.owner == fighter_id:
            continue
        dx = p.x - me.cx
        dy = p.y - me.cy
        if dx * p.vx >= 0:
            continue  # moving away
        d2 = dx * dx + dy * dy
        if d2 < best_d and abs(dy) < 26:
            best_d = d2
            best = p
    return best


class PassiveBot(DuelBot):
    """Beginner warmup opponent: slow pacing, occasional jump and attack."""

    name = "passive"

    def act(self, sim: DuelSim, fighter_id: int) -> int:
        me = sim.fighters[fighter_id]
        opp = sim.fighters[1 - fighter_id]
        dx = opp.cx - me.cx
        dist = abs(dx)
        if dist < 24 and me.slash_cooldown == 0 and self.rng.random() < 0.35:
            return ACT_SLASH_RIGHT if dx >= 0 else ACT_SLASH_LEFT
        if dist > 90 and me.star_cooldown == 0 and self.rng.random() < 0.12:
            return ACT_STAR_RIGHT if dx >= 0 else ACT_STAR_LEFT
        if self.rng.random() < 0.15:
            return ACT_IDLE
        if self.rng.random() < 0.08:
            return ACT_RIGHT_JUMP if dx >= 0 else ACT_LEFT_JUMP
        return ACT_RIGHT if dx >= 0 else ACT_LEFT


class RusherBot(DuelBot):
    """Aggressive melee brawler: chases relentlessly, dashes in, slashes at close range."""

    name = "rusher"

    def act(self, sim: DuelSim, fighter_id: int) -> int:
        me = sim.fighters[fighter_id]
        opp = sim.fighters[1 - fighter_id]
        dx = opp.cx - me.cx
        dy = opp.cy - me.cy

        # React to incoming star with dash-through
        star = _incoming_star(sim, fighter_id, 40.0)
        if star is not None and me.dashing == 0:
            return ACT_DASH_RIGHT if dx >= 0 else ACT_DASH_LEFT

        # Close melee slash
        if abs(dx) <= SWORD_REACH + 5 and abs(dy) < 20 and me.slash_cooldown == 0:
            return ACT_SLASH_RIGHT if dx >= 0 else ACT_SLASH_LEFT

        # Dash strike at medium distance
        if 30 < abs(dx) < 88 and abs(dy) < 22 and me.dashing == 0 and opp.invulnerable < 8:
            return ACT_DASH_RIGHT if dx >= 0 else ACT_DASH_LEFT

        # Chase vertically if opponent is higher
        if dy < -20 and (me.col_down or me.wall_slide):
            return ACT_RIGHT_JUMP if dx >= 0 else ACT_LEFT_JUMP

        # Jump over obstacles if blocked
        if (me.col_left and dx < 0) or (me.col_right and dx > 0):
            return ACT_RIGHT_JUMP if dx >= 0 else ACT_LEFT_JUMP

        return ACT_RIGHT if dx >= 0 else ACT_LEFT


class ZonerBot(DuelBot):
    """Ranged shuriken specialist: holds distance, climbs platforms, parries, punishes approach."""

    name = "zoner"

    def act(self, sim: DuelSim, fighter_id: int) -> int:
        me = sim.fighters[fighter_id]
        opp = sim.fighters[1 - fighter_id]
        dx = opp.cx - me.cx
        dy = opp.cy - me.cy
        dist = abs(dx)

        # Parry incoming shurikens
        star = _incoming_star(sim, fighter_id, 30.0)
        if star is not None and me.slash_cooldown == 0:
            return ACT_SLASH_RIGHT if star.x >= me.cx else ACT_SLASH_LEFT

        # Counter-slash if rusher gets in face
        if dist <= SWORD_REACH + 6 and abs(dy) < 20 and me.slash_cooldown == 0:
            return ACT_SLASH_RIGHT if dx >= 0 else ACT_SLASH_LEFT

        # Throw shuriken whenever at mid-long range
        if dist > 56 and me.star_cooldown == 0 and abs(dy) < 70:
            return ACT_STAR_RIGHT if dx >= 0 else ACT_STAR_LEFT

        # Escape corner if backed up against wall
        near_left = me.cx < 4.5 * TILE_SIZE
        near_right = me.cx > ARENA_W_PX - 4.5 * TILE_SIZE
        if (near_left and dx > 0 and dist < 85) or (near_right and dx < 0 and dist < 85):
            if me.dashing == 0:
                return ACT_DASH_RIGHT if near_left else ACT_DASH_LEFT
            return ACT_RIGHT_JUMP if near_left else ACT_LEFT_JUMP

        # Maintain ideal zoning distance (~110px)
        if dist < 90:
            away_right = dx < 0
            if me.col_down and self.rng.random() < 0.25:
                return ACT_RIGHT_JUMP if away_right else ACT_LEFT_JUMP
            return ACT_RIGHT if away_right else ACT_LEFT
        if dist > 165:
            return ACT_RIGHT if dx >= 0 else ACT_LEFT

        # Seek higher ground occasionally
        if me.col_down and me.y > 140 and self.rng.random() < 0.15:
            return ACT_RIGHT_JUMP if dx < 0 else ACT_LEFT_JUMP
        return ACT_IDLE


class AcrobatBot(DuelBot):
    """Vertical aerial specialist: wall-jumps, hunts high ground, dives for stomps & air slashes."""

    name = "acrobat"

    def act(self, sim: DuelSim, fighter_id: int) -> int:
        me = sim.fighters[fighter_id]
        opp = sim.fighters[1 - fighter_id]
        dx = opp.cx - me.cx
        dy = opp.cy - me.cy

        # Wall-jump immediately off walls to gain height
        if me.wall_slide and me.y > 75:
            return ACT_LEFT_JUMP if me.flip else ACT_RIGHT_JUMP

        # Dodge incoming star
        star = _incoming_star(sim, fighter_id, 36.0)
        if star is not None:
            if me.slash_cooldown == 0 and abs(star.x - me.cx) < 28:
                return ACT_SLASH_RIGHT if star.x >= me.cx else ACT_SLASH_LEFT
            if me.col_down:
                return ACT_JUMP

        # Dive onto opponent's head if above them
        if me.cy < opp.cy - 14 and abs(dx) < 42:
            if abs(dx) <= 18 and abs(dy) < 22 and me.slash_cooldown == 0:
                return ACT_JUMP_SLASH
            return ACT_RIGHT if dx > 3 else (ACT_LEFT if dx < -3 else ACT_IDLE)

        # Close slash
        if abs(dx) <= SWORD_REACH + 4 and abs(dy) < 18 and me.slash_cooldown == 0:
            return ACT_SLASH_RIGHT if dx >= 0 else ACT_SLASH_LEFT

        # Dash in from elevated position or mid-range
        if 35 < abs(dx) < 82 and abs(dy) < 20 and me.dashing == 0 and opp.invulnerable == 0:
            return ACT_DASH_RIGHT if dx >= 0 else ACT_DASH_LEFT

        # Constantly jump up toward ledges / opponent
        if me.col_down and (dy < 10 or self.rng.random() < 0.35):
            return ACT_RIGHT_JUMP if dx >= 0 else ACT_LEFT_JUMP

        if abs(dx) > 95 and me.star_cooldown == 0 and self.rng.random() < 0.25:
            return ACT_STAR_RIGHT if dx >= 0 else ACT_STAR_LEFT

        return ACT_RIGHT if dx >= 0 else ACT_LEFT


class TacticianBot(DuelBot):
    """Strong hand-crafted rule-based boss (the ROI benchmark!).

    Combines reactive projectile parrying, counter-slashing incoming dashes,
    cooldown-aware spacing footsies, high-ground stomp pursuit, shuriken baits,
    and corner-escape wall-jumps.
    """

    name = "tactician"

    def act(self, sim: DuelSim, fighter_id: int) -> int:
        me = sim.fighters[fighter_id]
        opp = sim.fighters[1 - fighter_id]
        dx = opp.cx - me.cx
        dy = opp.cy - me.cy
        dist = math.hypot(dx, dy)
        toward = 1 if dx >= 0 else -1

        # 1. Highest priority: PARRY incoming shuriken in blade reach!
        star = _incoming_star(sim, fighter_id, 34.0)
        if star is not None:
            sdx = star.x - me.cx
            if abs(sdx) <= SWORD_REACH + 10 and me.slash_cooldown == 0:
                return ACT_SLASH_RIGHT if sdx >= 0 else ACT_SLASH_LEFT
            if me.dashing == 0:
                return ACT_DASH_RIGHT if toward > 0 else ACT_DASH_LEFT
            if me.col_down:
                return ACT_RIGHT_JUMP if toward > 0 else ACT_LEFT_JUMP

        # 2. Counter-slash an enemy dashing straight at us!
        if opp.dash_active and abs(dx) <= SWORD_REACH + 24 and abs(dy) < 22 and (opp.vx * dx < 0):
            if me.slash_cooldown == 0:
                return ACT_SLASH_RIGHT if dx >= 0 else ACT_SLASH_LEFT
            if me.dashing == 0:
                return ACT_DASH_RIGHT if dx >= 0 else ACT_DASH_LEFT  # clash!

        # 3. Direct melee punish when opponent is vulnerable
        if abs(dx) <= SWORD_REACH + 5 and abs(dy) < 18 and me.slash_cooldown == 0 and opp.invulnerable <= 4:
            return ACT_SLASH_RIGHT if dx >= 0 else ACT_SLASH_LEFT

        # 4. If opponent is invulnerable after taking a hit, disengage & grab high ground!
        if opp.invulnerable > 12:
            if me.wall_slide:
                return ACT_LEFT_JUMP if me.flip else ACT_RIGHT_JUMP
            if abs(dx) < 75:
                away_right = dx < 0
                if me.cx < 4 * TILE_SIZE:
                    away_right = True
                elif me.cx > ARENA_W_PX - 4 * TILE_SIZE:
                    away_right = False
                if me.col_down and self.rng.random() < 0.35:
                    return ACT_RIGHT_JUMP if away_right else ACT_LEFT_JUMP
                return ACT_RIGHT if away_right else ACT_LEFT
            return ACT_IDLE

        # 5. Aerial stomp alignment when holding high ground
        if me.cy < opp.cy - 18 and abs(dx) < 40 and not opp.dash_active:
            if abs(dx) <= 16 and abs(dy) < 26 and me.slash_cooldown == 0:
                return ACT_JUMP_SLASH
            return ACT_RIGHT if dx > 2 else (ACT_LEFT if dx < -2 else ACT_IDLE)

        # 6. Punish opponent whiff or cooldown window with Dash Strike
        opp_vulnerable = opp.slash_cooldown > 10 or opp.star_cooldown > 25 or abs(opp.dashing) > 0
        if 28 < abs(dx) < 84 and abs(dy) < 18 and me.dashing == 0 and (opp_vulnerable or self.rng.random() < 0.25):
            return ACT_DASH_RIGHT if toward > 0 else ACT_DASH_LEFT

        # 7. Shuriken poke to force opponent to jump/dash
        if 64 < abs(dx) < 210 and abs(dy) < 64 and me.star_cooldown == 0 and opp.invulnerable == 0:
            return ACT_STAR_RIGHT if toward > 0 else ACT_STAR_LEFT

        # 8. Wall-jump out of corner pressure
        if me.wall_slide and dist < 95:
            return ACT_LEFT_JUMP if me.flip else ACT_RIGHT_JUMP

        # 9. Cooldown-aware footsies: space cleanly while dash is recharging
        if abs(me.dashing) > 0 and abs(dx) < 55:
            # Back off slightly to bait
            away_right = dx < 0
            if me.cx < 3.5 * TILE_SIZE:
                away_right = True
            elif me.cx > ARENA_W_PX - 3.5 * TILE_SIZE:
                away_right = False
            if me.col_down and self.rng.random() < 0.18:
                return ACT_ROLL_RIGHT if away_right else ACT_ROLL_LEFT
            return ACT_RIGHT if away_right else ACT_LEFT

        # 10. Climb to match or exceed opponent height
        if dy < -22 and (me.col_down or me.wall_slide):
            return ACT_RIGHT_JUMP if toward > 0 else ACT_LEFT_JUMP
        if (me.col_left and toward < 0) or (me.col_right and toward > 0):
            return ACT_RIGHT_JUMP if toward > 0 else ACT_LEFT_JUMP

        # Approach with occasional feint jump
        if me.col_down and 50 < dist < 110 and self.rng.random() < 0.12:
            return ACT_RIGHT_JUMP if toward > 0 else ACT_LEFT_JUMP
        return ACT_RIGHT if toward > 0 else ACT_LEFT


BOT_REGISTRY: Dict[str, Type[DuelBot]] = {
    "passive": PassiveBot,
    "rusher": RusherBot,
    "zoner": ZonerBot,
    "acrobat": AcrobatBot,
    "tactician": TacticianBot,
}


def make_bot(name: str, seed: int = 0) -> DuelBot:
    if name not in BOT_REGISTRY:
        raise ValueError(f"Unknown duel bot {name!r} (known: {list(BOT_REGISTRY)})")
    return BOT_REGISTRY[name](seed=seed)
