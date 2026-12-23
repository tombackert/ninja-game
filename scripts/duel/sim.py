"""Core Shadow Duel 1v1 physics & combat simulation (Single Source of Truth).

Used identically by both headless RL training (`DuelEnv`) and the live playable
`DuelState` in the game. Mirrors Ninja Game's exact `Player` physics from
`scripts/entities.py` and `scripts/constants.py` with zero rendering/audio
overhead when `record_fx=False`, achieving 50,000+ ticks/sec in pure Python.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from scripts.constants import (
    DASH_DECEL_TRIGGER_FRAME,
    DASH_DURATION_FRAMES,
    DASH_MIN_ACTIVE_ABS,
    DASH_SPEED,
    GRAVITY_ACCEL,
    HORIZONTAL_FRICTION,
    JUMP_VELOCITY,
    MAX_FALL_SPEED,
    ROLL_AIR_FRAMES,
    ROLL_TURN_PX,
    STAR_GRAVITY,
    STOMP_MARGIN,
    SWORD_HITBOX_HEIGHT,
    SWORD_REACH,
    WALL_JUMP_HORIZONTAL_VEL,
    WALL_SLIDE_MAX_SPEED,
)
from scripts.duel.actions import ACTIONS, DuelAction
from scripts.duel.arena import ARENA_H_PX, ARENA_W_PX, TILE_SIZE, ArenaDef, get_arena
from scripts.wall_kick import kick_speed

PW, PH = 8, 15  # Exact Player hitbox from game.py

# Combat tuning (crisp, fair, skill-rewarding 1v1 pacing)
DUEL_MAX_HP = 5
DUEL_INVULN_FRAMES = 46  # ~0.77s i-frames after a hit (no stunlock, fast neutral reset)
DUEL_KNOCKBACK_X = 2.8
DUEL_KNOCKBACK_Y = -2.4
DUEL_STOMP_BOUNCE = -2.7
DUEL_CLASH_KNOCKBACK_X = 3.2
DUEL_CLASH_KNOCKBACK_Y = -1.9

DUEL_SLASH_COOLDOWN = 22
DUEL_SLASH_ACTIVE_FRAMES = 4  # blade hitbox active for first 4 frames of swing
DUEL_SLASH_VFX_FRAMES = 7
DUEL_PARRY_COOLDOWN_REFUND = 12  # parrying lets you act again faster!

DUEL_STAR_COOLDOWN = 44
DUEL_STAR_SPEED_X = 3.2
DUEL_STAR_SPEED_Y = -1.55
DUEL_STAR_MAX_ACTIVE = 2
DUEL_STAR_LIFETIME = 160
DUEL_PARRY_SPEED_MULT = 1.35

_NEIGHBOR_OFFSETS = (
    (-1, 0),
    (-1, -1),
    (0, -1),
    (1, -1),
    (1, 0),
    (0, 0),
    (-1, 1),
    (0, 1),
    (1, 1),
)


def _trunc(v: float) -> int:
    return int(v)


@dataclass
class DuelProjectile:
    owner: int  # 0 or 1
    x: float
    y: float
    vx: float
    vy: float
    age: int = 0
    parried: bool = False
    parry_count: int = 0


@dataclass
class FighterState:
    fighter_id: int
    x: float
    y: float
    vx: float = 0.0
    vy: float = 0.0
    flip: bool = False  # False = facing right, True = facing left
    air_time: int = 0
    jumps: int = 1
    wall_slide: bool = False
    wall_x: int = 0  # the wall slid on last, and the height of the first kick off it (scripts/wall_kick.py)
    kick_y: Optional[int] = None
    dashing: int = 0
    last_move: int = 0
    hp: int = DUEL_MAX_HP
    invulnerable: int = 0
    slash_cooldown: int = 0
    slash_active: int = 0  # frames remaining where blade hitbox is live
    slash_vfx: int = 0  # frames remaining to draw katana arc
    slash_hit_done: bool = False  # prevents double-hitting in one swing
    star_cooldown: int = 0
    rolling: bool = False
    roll_angle: float = 0.0
    roll_dir: int = 1
    col_left: bool = False
    col_right: bool = False
    col_up: bool = False
    col_down: bool = False
    # Telemetry for reward shaping & analytics
    wall_jumps: int = 0
    parries: int = 0
    clashes: int = 0
    stomps: int = 0
    dash_hits: int = 0
    slash_hits: int = 0
    star_hits: int = 0
    counter_hits: int = 0
    whiffed_slashes: int = 0
    whiffed_dashes: int = 0
    dash_connected: bool = False
    slash_connected: bool = False
    last_attack_frame: int = -999
    action_name: str = "idle"

    @property
    def cx(self) -> float:
        return self.x + PW * 0.5

    @property
    def cy(self) -> float:
        return self.y + PH * 0.5

    @property
    def dash_active(self) -> bool:
        return abs(self.dashing) > DASH_MIN_ACTIVE_ABS

    def slash_box(self) -> Tuple[float, float, float, float]:
        """(x, y, w, h) of this fighter's katana slash hitbox."""
        rx = _trunc(self.x)
        ry = _trunc(self.y)
        sx = rx - SWORD_REACH if self.flip else rx + PW
        sy = ry + PH // 2 - SWORD_HITBOX_HEIGHT // 2
        return (sx, sy, SWORD_REACH, SWORD_HITBOX_HEIGHT)


@dataclass
class TickSummary:
    """Compact per-tick combat summary returned by DuelSim.step_tick()."""

    hits: Tuple[int, int] = (0, 0)  # damage dealt BY fighter 0, BY fighter 1
    parries: Tuple[int, int] = (0, 0)
    clashes: int = 0
    stomps: Tuple[int, int] = (0, 0)
    counters: Tuple[int, int] = (0, 0)
    wall_jumps: Tuple[int, int] = (0, 0)
    whiff_slash: Tuple[int, int] = (0, 0)
    whiff_dash: Tuple[int, int] = (0, 0)


class DuelSim:
    """Deterministic 1v1 Ninja Duel simulation with exact Ninja Game movement physics."""

    def __init__(self, arena_id: int = 0, *, record_fx: bool = False, max_ticks: int = 2400) -> None:
        self.record_fx = record_fx
        self.max_ticks = max_ticks
        self.arena: ArenaDef = get_arena(arena_id)
        self._solid_boxes: Dict[Tuple[int, int], Tuple[int, int, int, int]] = {}
        self._neighbor_cache: Dict[Tuple[int, int], Tuple[Tuple[int, int, int, int], ...]] = {}
        self._set_arena(self.arena)

        self.tick: int = 0
        self.fighters: Tuple[FighterState, FighterState] = (
            FighterState(0, 0.0, 0.0),
            FighterState(1, 0.0, 0.0),
        )
        self.projectiles: List[DuelProjectile] = []
        self.fx_events: List[Tuple[str, Dict[str, Any]]] = []
        self.winner: Optional[int] = None  # 0, 1, or -1 for draw
        self.done: bool = False
        self.reset(arena_id=arena_id)

    def _set_arena(self, arena: ArenaDef) -> None:
        self.arena = arena
        ts = TILE_SIZE
        self._solid_boxes = {(tx, ty): (tx * ts, ty * ts, ts, ts) for (tx, ty) in arena.solids}
        self._neighbor_cache = {}

    def _nearby_solids(self, x: float, y: float) -> Tuple[Tuple[int, int, int, int], ...]:
        key = (int(x // TILE_SIZE), int(y // TILE_SIZE))
        cached = self._neighbor_cache.get(key)
        if cached is not None:
            return cached
        tx, ty = key
        sb = self._solid_boxes
        boxes = tuple(b for dx, dy in _NEIGHBOR_OFFSETS if (b := sb.get((tx + dx, ty + dy))) is not None)
        self._neighbor_cache[key] = boxes
        return boxes

    def is_solid_px(self, px: float, py: float) -> bool:
        return (int(px // TILE_SIZE), int(py // TILE_SIZE)) in self.arena.solids

    def reset(
        self,
        *,
        arena_id: Optional[int] = None,
        swap_spawns: bool = False,
        hp: int = DUEL_MAX_HP,
    ) -> None:
        if arena_id is not None and arena_id != self.arena.id:
            self._set_arena(get_arena(arena_id))
        s0, s1 = self.arena.spawns
        if swap_spawns:
            s0, s1 = s1, s0
        f0 = FighterState(0, s0[0], s0[1], flip=(s0[0] > s1[0]), hp=hp)
        f1 = FighterState(1, s1[0], s1[1], flip=(s1[0] > s0[0]), hp=hp)
        f0.col_down = True
        f1.col_down = True
        self.fighters = (f0, f1)
        self.projectiles = []
        self.fx_events = []
        self.tick = 0
        self.winner = None
        self.done = False

    def _emit(self, event: str, **data: Any) -> None:
        if self.record_fx:
            self.fx_events.append((event, data))

    @staticmethod
    def _kick_wall(f: FighterState, away: int) -> None:
        f.vx = away * WALL_JUMP_HORIZONTAL_VEL
        f.vy = kick_speed(f.y, f.vy, f.kick_y)
        if f.kick_y is None:
            f.kick_y = int(f.y)
        f.air_time = 5

    def _apply_tap_inputs(self, f: FighterState, act: DuelAction) -> int:
        """Apply single-frame tap triggers (face, jump, dash, slash, star, roll). Returns 1 if wall-jumped."""
        if act.face < 0:
            f.flip = True
        elif act.face > 0:
            f.flip = False

        wj = 0
        if act.jump:
            if f.wall_slide:
                if f.flip and (f.last_move < 0 or act.move < 0):
                    self._kick_wall(f, 1)
                    f.jumps = max(0, f.jumps - 1)
                    f.wall_jumps += 1
                    wj = 1
                    self._emit("wall_jump", fid=f.fighter_id, x=f.x, y=f.cy, dir=1)
                elif (not f.flip) and (f.last_move > 0 or act.move > 0):
                    self._kick_wall(f, -1)
                    f.jumps = max(0, f.jumps - 1)
                    f.wall_jumps += 1
                    wj = 1
                    self._emit("wall_jump", fid=f.fighter_id, x=f.x + PW, y=f.cy, dir=-1)
            elif f.jumps > 0:
                f.vy = JUMP_VELOCITY
                f.jumps -= 1
                f.air_time = 5
                self._emit("jump", fid=f.fighter_id, x=f.cx, y=f.y + PH)

        if act.dash and f.dashing == 0:
            f.dashing = -DASH_DURATION_FRAMES if f.flip else DASH_DURATION_FRAMES
            f.dash_connected = False
            f.last_attack_frame = self.tick
            self._emit("dash", fid=f.fighter_id, x=f.cx, y=f.cy, dir=(-1 if f.flip else 1))

        if act.slash and f.slash_cooldown == 0:
            f.slash_cooldown = DUEL_SLASH_COOLDOWN
            f.slash_active = DUEL_SLASH_ACTIVE_FRAMES
            f.slash_vfx = DUEL_SLASH_VFX_FRAMES
            f.slash_hit_done = False
            f.slash_connected = False
            f.last_attack_frame = self.tick
            self._emit("slash", fid=f.fighter_id, x=f.cx, y=f.cy, flip=f.flip)

        if act.star and f.star_cooldown == 0:
            active_mine = sum(1 for p in self.projectiles if p.owner == f.fighter_id)
            if active_mine < DUEL_STAR_MAX_ACTIVE:
                f.star_cooldown = DUEL_STAR_COOLDOWN
                dir_x = -1 if f.flip else 1
                sx = f.cx + 7 * dir_x
                sy = f.cy - 2
                self.projectiles.append(
                    DuelProjectile(
                        owner=f.fighter_id,
                        x=sx,
                        y=sy,
                        vx=dir_x * DUEL_STAR_SPEED_X,
                        vy=DUEL_STAR_SPEED_Y,
                    )
                )
                f.last_attack_frame = self.tick
                self._emit("throw", fid=f.fighter_id, x=sx, y=sy, dir=dir_x)

        if act.roll and not f.rolling and not f.dash_active and not f.wall_slide:
            direction = act.move if act.move != 0 else (-1 if f.flip else 1)
            if f.air_time > 4 or act.move != 0:
                f.rolling = True
                f.roll_angle = 0.0
                f.roll_dir = 1 if direction > 0 else -1

        return wj

    def _step_fighter_physics(self, f: FighterState, move_x: int) -> Tuple[float, bool, bool]:
        """Exact Ninja Game Player.update physics. Returns (prev_bottom, whiff_dash, whiff_slash)."""
        prev_bottom = _trunc(f.y) + PH
        prev_x = f.x
        was_airborne = f.air_time > 4
        fall_speed = f.vy

        f.col_left = f.col_right = f.col_up = f.col_down = False
        dx = move_x + f.vx
        dy = f.vy

        # Horizontal movement & tile collision
        f.x += dx
        rx = _trunc(f.x)
        ry = _trunc(f.y)
        if dx != 0.0:
            for bx, by, bw, bh in self._nearby_solids(f.x, f.y):
                if rx < bx + bw and bx < rx + PW and ry < by + bh and by < ry + PH:
                    if dx > 0.0:
                        rx = bx - PW
                        f.col_right = True
                    else:
                        rx = bx + bw
                        f.col_left = True
                    f.x = float(rx)

        # Vertical movement & tile collision
        f.y += dy
        rx = _trunc(f.x)
        ry = _trunc(f.y)
        if dy != 0.0:
            for bx, by, bw, bh in self._nearby_solids(f.x, f.y):
                if rx < bx + bw and bx < rx + PW and ry < by + bh and by < ry + PH:
                    if dy > 0.0:
                        ry = by - PH
                        f.col_down = True
                    else:
                        ry = by + bh
                        f.col_up = True
                    f.y = float(ry)

        # Orientation (matches PhysicsEntity.update_orientation)
        if move_x > 0:
            f.flip = False
        elif move_x < 0:
            f.flip = True
        f.last_move = move_x

        # Gravity
        f.vy = min(MAX_FALL_SPEED, f.vy + GRAVITY_ACCEL)
        if f.col_down or f.col_up:
            f.vy = 0.0

        # Timers
        if f.invulnerable > 0:
            f.invulnerable -= 1
        if f.slash_cooldown > 0:
            f.slash_cooldown -= 1
        if f.slash_vfx > 0:
            f.slash_vfx -= 1
        whiff_slash = False
        if f.slash_active > 0:
            f.slash_active -= 1
            if f.slash_active == 0 and not f.slash_connected:
                f.whiffed_slashes += 1
                whiff_slash = True
        if f.star_cooldown > 0:
            f.star_cooldown -= 1

        f.air_time += 1
        if f.col_down:
            if was_airborne and fall_speed >= 0.8:
                self._emit("land", fid=f.fighter_id, x=f.cx, y=f.y + PH, speed=fall_speed)
            f.air_time = 0
            f.jumps = 1
            f.kick_y = None

        # Wall slide
        f.wall_slide = False
        if (f.col_right or f.col_left) and f.air_time > 4:
            f.wall_slide = True
            if f.x != f.wall_x:  # another wall
                f.wall_x = int(f.x)
                f.kick_y = None
            f.vy = min(f.vy, WALL_SLIDE_MAX_SPEED)
            f.flip = not f.col_right

        # Roll advancement
        if f.rolling:
            if f.wall_slide or f.dash_active:
                f.rolling = False
            else:
                moved = f.x - prev_x
                if f.air_time > 4:
                    f.roll_angle += 360.0 / ROLL_AIR_FRAMES
                elif moved * f.roll_dir <= 0:
                    f.rolling = False
                else:
                    f.roll_angle += abs(moved) * 360.0 / ROLL_TURN_PX
                if f.roll_angle >= 360.0:
                    f.rolling = False

        # Animation state label (for renderer parity)
        if f.wall_slide:
            f.action_name = "wall_slide"
        elif f.dash_active:
            f.action_name = "dash"
        elif f.rolling:
            f.action_name = "roll"
        elif f.air_time > 4:
            f.action_name = "jump" if f.vy < 0 else "fall"
        elif move_x != 0:
            f.action_name = "run"
        else:
            f.action_name = "idle"

        # Dash decay & burst velocity (exact Player.update logic)
        whiff_dash = False
        was_dash_active = abs(f.dashing) > DASH_MIN_ACTIVE_ABS
        if f.dashing > 0:
            f.dashing = max(0, f.dashing - 1)
        elif f.dashing < 0:
            f.dashing = min(0, f.dashing + 1)
        if abs(f.dashing) > DASH_MIN_ACTIVE_ABS:
            f.vx = DASH_SPEED if f.dashing > 0 else -DASH_SPEED
            if abs(f.dashing) == DASH_DECEL_TRIGGER_FRAME:
                f.vx *= 0.1
        elif was_dash_active and not f.dash_connected:
            f.whiffed_dashes += 1
            whiff_dash = True

        # Horizontal friction
        if f.vx > 0.0:
            f.vx = max(0.0, f.vx - HORIZONTAL_FRICTION)
        elif f.vx < 0.0:
            f.vx = min(0.0, f.vx + HORIZONTAL_FRICTION)

        # Safety clamp inside arena bounds
        if f.x < TILE_SIZE:
            f.x = float(TILE_SIZE)
        elif f.x > ARENA_W_PX - TILE_SIZE - PW:
            f.x = float(ARENA_W_PX - TILE_SIZE - PW)
        if f.y < TILE_SIZE:
            f.y = float(TILE_SIZE)
        elif f.y > ARENA_H_PX - TILE_SIZE - PH:
            f.y = float(ARENA_H_PX - TILE_SIZE - PH)

        return prev_bottom, whiff_dash, whiff_slash

    @staticmethod
    def _overlap(ax: float, ay: float, aw: float, ah: float, bx: float, by: float, bw: float, bh: float) -> bool:
        return ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah

    def _deal_hit(self, attacker: FighterState, victim: FighterState, cause: str, *, counter: bool = False) -> bool:
        if victim.invulnerable > 0 or victim.hp <= 0:
            return False
        victim.hp -= 1
        victim.invulnerable = DUEL_INVULN_FRAMES
        away = 1.0 if victim.cx >= attacker.cx else -1.0
        victim.vx = away * DUEL_KNOCKBACK_X
        victim.vy = DUEL_KNOCKBACK_Y
        victim.dashing = 0
        victim.rolling = False
        if counter:
            attacker.counter_hits += 1
        self._emit(
            "hit",
            attacker=attacker.fighter_id,
            victim=victim.fighter_id,
            x=victim.cx,
            y=victim.cy,
            cause=cause,
            counter=counter,
        )
        return True

    def step_tick(
        self,
        act0_idx: int,
        act1_idx: int,
        *,
        is_tap: bool = True,
    ) -> TickSummary:
        """Advance the duel by one 60Hz tick."""
        if self.done:
            return TickSummary()

        self.tick += 1
        a0 = ACTIONS[act0_idx]
        a1 = ACTIONS[act1_idx]
        f0, f1 = self.fighters

        wj0 = self._apply_tap_inputs(f0, a0) if is_tap else 0
        wj1 = self._apply_tap_inputs(f1, a1) if is_tap else 0

        pb0, wd0, ws0 = self._step_fighter_physics(f0, a0.move)
        pb1, wd1, ws1 = self._step_fighter_physics(f1, a1.move)

        hits = [0, 0]
        parries = [0, 0]
        stomps = [0, 0]
        counters = [0, 0]
        clashes = 0

        # 1. Katana Parries (check active blade vs hostile shurikens BEFORE projectile hit!)
        for f in (f0, f1):
            if f.slash_active > 0:
                sx, sy, sw, sh = f.slash_box()
                for proj in self.projectiles:
                    if proj.owner != f.fighter_id and self._overlap(sx, sy, sw, sh, proj.x - 3, proj.y - 3, 6, 6):
                        proj.owner = f.fighter_id
                        proj.vx = -proj.vx * DUEL_PARRY_SPEED_MULT
                        proj.vy = -1.25
                        proj.age = 0
                        proj.parried = True
                        proj.parry_count += 1
                        f.slash_connected = True
                        f.slash_cooldown = max(4, f.slash_cooldown - DUEL_PARRY_COOLDOWN_REFUND)
                        f.parries += 1
                        parries[f.fighter_id] += 1
                        self._emit(
                            "parry",
                            fid=f.fighter_id,
                            x=proj.x,
                            y=proj.y,
                            parry_count=proj.parry_count,
                        )

        # 2. Projectiles movement, tile collisions & fighter hits
        alive_projs: List[DuelProjectile] = []
        for proj in self.projectiles:
            proj.vy += STAR_GRAVITY
            proj.x += proj.vx
            proj.y += proj.vy
            proj.age += 1
            if proj.age > DUEL_STAR_LIFETIME or self.is_solid_px(proj.x, proj.y):
                self._emit("star_wall", x=proj.x, y=proj.y, vx=proj.vx)
                continue
            target = f1 if proj.owner == 0 else f0
            attacker = f0 if proj.owner == 0 else f1
            # Dash gives i-frames through projectiles!
            if (
                not target.dash_active
                and target.invulnerable == 0
                and self._overlap(target.x, target.y, PW, PH, proj.x - 2, proj.y - 2, 5, 5)
            ):
                if self._deal_hit(attacker, target, "parry_star" if proj.parried else "star", counter=proj.parried):
                    attacker.star_hits += 1
                    hits[attacker.fighter_id] += 1
                    if proj.parried:
                        counters[attacker.fighter_id] += 1
                continue
            alive_projs.append(proj)
        self.projectiles = alive_projs

        # 3. Katana Melee Hits (beats dash-in from the front -> COUNTER!)
        for attacker, victim in ((f0, f1), (f1, f0)):
            if attacker.slash_active > 0 and not attacker.slash_hit_done and victim.invulnerable == 0:
                sx, sy, sw, sh = attacker.slash_box()
                if self._overlap(sx, sy, sw, sh, victim.x, victim.y, PW, PH):
                    # Simultaneous mutual slash -> blade clash!
                    if victim.slash_active > 0 and not victim.slash_hit_done:
                        vx0, vy0, vw0, vh0 = victim.slash_box()
                        if self._overlap(vx0, vy0, vw0, vh0, attacker.x, attacker.y, PW, PH):
                            attacker.slash_hit_done = victim.slash_hit_done = True
                            attacker.slash_connected = victim.slash_connected = True
                            push = 1.0 if attacker.cx >= victim.cx else -1.0
                            attacker.vx = push * DUEL_CLASH_KNOCKBACK_X
                            victim.vx = -push * DUEL_CLASH_KNOCKBACK_X
                            attacker.vy = victim.vy = DUEL_CLASH_KNOCKBACK_Y
                            attacker.clashes += 1
                            victim.clashes += 1
                            clashes += 1
                            self._emit(
                                "clash",
                                x=(attacker.cx + victim.cx) * 0.5,
                                y=(attacker.cy + victim.cy) * 0.5,
                                kind="blade",
                            )
                            continue
                    is_counter = victim.dash_active or (self.tick - victim.last_attack_frame <= 18)
                    if self._deal_hit(attacker, victim, "sword", counter=is_counter):
                        attacker.slash_hit_done = True
                        attacker.slash_connected = True
                        attacker.slash_hits += 1
                        hits[attacker.fighter_id] += 1
                        if is_counter:
                            counters[attacker.fighter_id] += 1

        # 4. Fighter-vs-Fighter Body Contact: Dash Clash, Dash Strike, and Aerial Stomp
        if self._overlap(f0.x, f0.y, PW, PH, f1.x, f1.y, PW, PH):
            if f0.dash_active and f1.dash_active:
                # Dramatic Dash Clash!
                push = 1.0 if f0.cx >= f1.cx else -1.0
                f0.vx = push * DUEL_CLASH_KNOCKBACK_X
                f1.vx = -push * DUEL_CLASH_KNOCKBACK_X
                f0.vy = f1.vy = DUEL_CLASH_KNOCKBACK_Y
                f0.dashing = f1.dashing = 0
                f0.dash_connected = f1.dash_connected = True
                f0.clashes += 1
                f1.clashes += 1
                clashes += 1
                self._emit("clash", x=(f0.cx + f1.cx) * 0.5, y=(f0.cy + f1.cy) * 0.5, kind="dash")
            else:
                # Single-sided dash strike
                for attacker, victim in ((f0, f1), (f1, f0)):
                    if attacker.dash_active and not attacker.dash_connected and victim.invulnerable == 0:
                        is_counter = self.tick - victim.last_attack_frame <= 18
                        if self._deal_hit(attacker, victim, "dash", counter=is_counter):
                            attacker.dash_connected = True
                            attacker.dash_hits += 1
                            hits[attacker.fighter_id] += 1
                            if is_counter:
                                counters[attacker.fighter_id] += 1
                # Aerial stomp (landing on head from above while neither is dashing)
                if not f0.dash_active and not f1.dash_active:
                    for attacker, victim, prev_b in ((f0, f1, pb0), (f1, f0, pb1)):
                        if victim.invulnerable == 0 and attacker.vy > 0.0 and prev_b <= _trunc(victim.y) + STOMP_MARGIN:
                            if self._deal_hit(attacker, victim, "stomp", counter=False):
                                attacker.vy = DUEL_STOMP_BOUNCE
                                attacker.air_time = 5
                                attacker.jumps = 1
                                attacker.kick_y = None
                                attacker.stomps += 1
                                stomps[attacker.fighter_id] += 1
                                hits[attacker.fighter_id] += 1

        # 5. Match termination check
        if f0.hp <= 0 and f1.hp <= 0:
            self.done = True
            self.winner = -1
            self._emit("ko", winner=-1)
        elif f1.hp <= 0:
            self.done = True
            self.winner = 0
            self._emit("ko", winner=0)
        elif f0.hp <= 0:
            self.done = True
            self.winner = 1
            self._emit("ko", winner=1)
        elif self.tick >= self.max_ticks:
            self.done = True
            if f0.hp > f1.hp:
                self.winner = 0
            elif f1.hp > f0.hp:
                self.winner = 1
            else:
                self.winner = -1
            self._emit("timeout", winner=self.winner)

        return TickSummary(
            hits=(hits[0], hits[1]),
            parries=(parries[0], parries[1]),
            clashes=clashes,
            stomps=(stomps[0], stomps[1]),
            counters=(counters[0], counters[1]),
            wall_jumps=(wj0, wj1),
            whiff_slash=(1 if ws0 else 0, 1 if ws1 else 0),
            whiff_dash=(1 if wd0 else 0, 1 if wd1 else 0),
        )
