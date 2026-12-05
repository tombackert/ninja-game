"""Fast ego-centric observation builder for Shadow Duel (92 float32 features).

Supports opponent-relative canonicalization (`canonical=True`):
  - `facing_dir = +1` when opponent is to the right (`opp.cx >= me.cx`), else `-1`.
  - All horizontal positions, velocities, vectors, walls, corners, and action
    histories are mirrored by `facing_dir`, so the opponent is ALWAYS in the `+x`
    direction from the policy's point of view.
  - The policy outputs canonical actions (where "right" = toward opponent,
    "left" = away from opponent), mapped back to world Left/Right via
    `canonical_to_world_action(act, facing_dir)`.
  - This guarantees 100% left/right symmetry and eliminates directional collapse!
"""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np

from scripts.constants import DASH_DURATION_FRAMES, MAX_FALL_SPEED, SWORD_REACH
from scripts.duel.actions import (
    ACTION_EMBED,
    ACT_DASH_LEFT,
    ACT_DASH_RIGHT,
    ACT_IDLE,
    ACT_JUMP,
    ACT_JUMP_SLASH,
    ACT_LEFT_JUMP,
    ACT_RIGHT_JUMP,
    ACT_ROLL_LEFT,
    ACT_ROLL_RIGHT,
    ACT_SLASH_LEFT,
    ACT_SLASH_RIGHT,
    ACT_STAR_LEFT,
    ACT_STAR_RIGHT,
    MIRROR_ACTION,
    N_ACTIONS,
)
from scripts.duel.arena import ARENA_H_PX, ARENA_W_PX, TILE_SIZE
from scripts.duel.sim import (
    DUEL_INVULN_FRAMES,
    DUEL_MAX_HP,
    DUEL_SLASH_COOLDOWN,
    DUEL_STAR_COOLDOWN,
    DUEL_STAR_MAX_ACTIVE,
    PH,
    PW,
    DuelSim,
)

MAX_PROJS = 4
HIST_LEN = 4
OBS_DIM = 15 + 18 + MAX_PROJS * 7 + 13 + HIST_LEN * 3 + 6  # 92 floats

_INV_W = 1.0 / ARENA_W_PX
_INV_H = 1.0 / ARENA_H_PX
_INV_DIAG = 1.0 / math.hypot(ARENA_W_PX, ARENA_H_PX)


def canonical_dir(sim: DuelSim, fighter_id: int) -> int:
    """Return +1 if opponent is to the right (or equal x), -1 if to the left."""
    me = sim.fighters[fighter_id]
    opp = sim.fighters[1 - fighter_id]
    return 1 if opp.cx >= me.cx else -1


def canonical_to_world_action(canonical_act: int, facing_dir: int) -> int:
    """Map an opponent-relative canonical action to a world Left/Right action."""
    return canonical_act if facing_dir >= 0 else MIRROR_ACTION[canonical_act]


def legal_action_mask(sim: DuelSim, fighter_id: int) -> np.ndarray:
    """Boolean mask (length N_ACTIONS) of currently executable actions in canonical frame.

    100% fair: only checks the fighter's own cooldowns and jump availability (no
    opponent info), eliminating wasted exploration on dead cooldown buttons.
    Note: cooldowns are symmetric left/right, so the mask is identical in world
    and canonical coordinates!
    """
    me = sim.fighters[fighter_id]
    mask = np.ones(N_ACTIONS, dtype=np.bool_)
    # Dash unavailable while dashing or on cooldown
    if me.dashing != 0:
        mask[ACT_DASH_LEFT] = False
        mask[ACT_DASH_RIGHT] = False
    # Katana unavailable while on cooldown
    if me.slash_cooldown > 0:
        mask[ACT_SLASH_LEFT] = False
        mask[ACT_SLASH_RIGHT] = False
        mask[ACT_JUMP_SLASH] = False
    # Shuriken unavailable while on cooldown or at max active stars
    if me.star_cooldown > 0 or sum(1 for p in sim.projectiles if p.owner == fighter_id) >= DUEL_STAR_MAX_ACTIVE:
        mask[ACT_STAR_LEFT] = False
        mask[ACT_STAR_RIGHT] = False
    # Pure jump unavailable mid-air when no jump or wall-slide is available
    if me.jumps <= 0 and not me.wall_slide:
        mask[ACT_JUMP] = False
        mask[ACT_LEFT_JUMP] = False
        mask[ACT_RIGHT_JUMP] = False
    # Roll unavailable while already rolling, dashing, or wall-sliding
    if me.rolling or me.dash_active or me.wall_slide:
        mask[ACT_ROLL_LEFT] = False
        mask[ACT_ROLL_RIGHT] = False
    return mask


def _ray_dist(sim: DuelSim, x: float, y: float, dx: int, dy: int, max_tiles: int = 12) -> float:
    """Normalized tile raycast distance (0 = touching, 1 = clear up to max_tiles)."""
    tx = int(x // TILE_SIZE)
    ty = int(y // TILE_SIZE)
    solids = sim.arena.solids
    for step in range(1, max_tiles + 1):
        if (tx + dx * step, ty + dy * step) in solids:
            return (step - 1) / float(max_tiles)
    return 1.0


def extract_duel_obs(
    sim: DuelSim,
    fighter_id: int,
    action_history: Sequence[int] = (),
    out: np.ndarray | None = None,
    *,
    canonical: bool = True,
) -> np.ndarray:
    """Build the 92-float ego-centric observation for `fighter_id` (0 or 1)."""
    buf = np.zeros(OBS_DIM, dtype=np.float32) if out is None else out
    if out is not None:
        buf.fill(0.0)

    me = sim.fighters[fighter_id]
    opp = sim.fighters[1 - fighter_id]

    mcx, mcy = me.cx, me.cy
    ocx, ocy = opp.cx, opp.cy
    s = float(canonical_dir(sim, fighter_id)) if canonical else 1.0  # +1 or -1 horizontal sign

    # 1. Self state (15)
    norm_x = (mcx * _INV_W) * 2.0 - 1.0
    buf[0] = norm_x * s
    buf[1] = (mcy * _INV_H) * 2.0 - 1.0
    buf[2] = max(-1.5, min(1.5, (me.vx * s) / 8.0))
    buf[3] = max(-1.5, min(1.5, me.vy / MAX_FALL_SPEED))
    buf[4] = (-1.0 if me.flip else 1.0) * s
    buf[5] = 1.0 if me.col_down else 0.0
    buf[6] = 1.0 if me.wall_slide else 0.0
    buf[7] = float(me.jumps)
    buf[8] = 1.0 if me.dash_active else 0.0
    buf[9] = abs(me.dashing) / float(DASH_DURATION_FRAMES)
    buf[10] = me.slash_cooldown / float(DUEL_SLASH_COOLDOWN)
    buf[11] = me.star_cooldown / float(DUEL_STAR_COOLDOWN)
    buf[12] = me.invulnerable / float(DUEL_INVULN_FRAMES)
    buf[13] = me.hp / float(DUEL_MAX_HP)
    buf[14] = 1.0 if me.rolling else 0.0

    # 2. Opponent state relative to me (18) — in canonical frame, dx >= 0 ALWAYS!
    raw_dx = ocx - mcx
    dx = raw_dx * s
    dy = ocy - mcy
    dist = math.hypot(raw_dx, dy)
    opp_face = (-1.0 if opp.flip else 1.0) * s
    opp_facing_me = 1.0 if (opp_face < 0 if canonical else (opp_face * (-raw_dx) > 0)) else -1.0
    closing = (-(opp.vx * raw_dx + opp.vy * dy) / (dist + 1e-4)) / 8.0

    buf[15] = max(-1.5, min(1.5, dx * _INV_W * 2.0))
    buf[16] = max(-1.5, min(1.5, dy * _INV_H * 2.0))
    buf[17] = min(1.5, dist * _INV_DIAG * 1.5)
    buf[18] = max(-1.5, min(1.5, (opp.vx * s) / 8.0))
    buf[19] = max(-1.5, min(1.5, opp.vy / MAX_FALL_SPEED))
    buf[20] = opp_face
    buf[21] = 1.0 if opp.col_down else 0.0
    buf[22] = 1.0 if opp.wall_slide else 0.0
    buf[23] = 1.0 if opp.dash_active else 0.0
    buf[24] = abs(opp.dashing) / float(DASH_DURATION_FRAMES)
    buf[25] = 1.0 if opp.slash_active > 0 else 0.0
    buf[26] = opp.slash_cooldown / float(DUEL_SLASH_COOLDOWN)
    buf[27] = opp.star_cooldown / float(DUEL_STAR_COOLDOWN)
    buf[28] = opp.invulnerable / float(DUEL_INVULN_FRAMES)
    buf[29] = opp.hp / float(DUEL_MAX_HP)
    buf[30] = opp_facing_me
    buf[31] = max(-1.5, min(1.5, closing))
    buf[32] = (me.hp - opp.hp) / float(DUEL_MAX_HP)

    # 3. Projectiles (4 x 7 = 28) — prioritize closest hostile shuriken
    idx = 33
    projs = sim.projectiles
    parry_front = 0.0
    parry_back = 0.0
    my_stars = 0
    if projs:
        ordered = sorted(
            projs,
            key=lambda p: (0 if p.owner != fighter_id else 1, (p.x - mcx) ** 2 + (p.y - mcy) ** 2),
        )
        for p in projs:
            if p.owner == fighter_id:
                my_stars += 1
            else:
                pdx_w = p.x - mcx
                pdy_w = p.y - mcy
                if pdx_w * p.vx < 0 and abs(pdy_w) < 24:
                    # Predict 1-4 frames ahead for parry timing window
                    if abs(pdx_w) <= SWORD_REACH + 16:
                        if pdx_w * s >= 0:
                            parry_front = 1.0
                        else:
                            parry_back = 1.0
        for i in range(min(MAX_PROJS, len(ordered))):
            p = ordered[i]
            base = idx + i * 7
            pdx = (p.x - mcx) * s
            pdy = p.y - mcy
            pvx = p.vx * s
            approaching = 1.0 if (pdx * pvx < 0) else -1.0
            buf[base] = max(-1.5, min(1.5, pdx * _INV_W * 2.0))
            buf[base + 1] = max(-1.5, min(1.5, pdy * _INV_H * 2.0))
            buf[base + 2] = max(-1.5, min(1.5, pvx / 5.0))
            buf[base + 3] = max(-1.5, min(1.5, p.vy / 5.0))
            buf[base + 4] = -1.0 if p.owner != fighter_id else 1.0
            buf[base + 5] = approaching * (1.0 if p.parried else 0.5)
            buf[base + 6] = 1.0
    idx += MAX_PROJS * 7  # 61

    # 4. Tactical Arena Geometry Sensors (13) — mirrored consistently by `s`
    solids = sim.arena.solids
    tx = int(mcx // TILE_SIZE)
    ty = int(mcy // TILE_SIZE)
    w_left = _ray_dist(sim, mcx, mcy, -1, 0, 12)
    w_right = _ray_dist(sim, mcx, mcy, 1, 0, 12)
    p_up_l = (
        1.0
        if any((tx - k, ty - j) in solids and (tx - k, ty - j - 1) not in solids for k in (1, 2, 3) for j in (1, 2, 3))
        else 0.0
    )
    p_up_r = (
        1.0
        if any((tx + k, ty - j) in solids and (tx + k, ty - j - 1) not in solids for k in (1, 2, 3) for j in (1, 2, 3))
        else 0.0
    )
    foot_y = int((me.y + PH + 2) // TILE_SIZE)
    f_left = 1.0 if (int((me.x - 6) // TILE_SIZE), foot_y) in solids else 0.0
    f_right = 1.0 if (int((me.x + PW + 6) // TILE_SIZE), foot_y) in solids else 0.0
    c_left = 1.0 if mcx < 4.0 * TILE_SIZE else 0.0
    c_right = 1.0 if mcx > ARENA_W_PX - 4.0 * TILE_SIZE else 0.0

    if s < 0:
        w_left, w_right = w_right, w_left
        p_up_l, p_up_r = p_up_r, p_up_l
        f_left, f_right = f_right, f_left
        c_left, c_right = c_right, c_left

    buf[idx] = w_left  # wall behind me
    buf[idx + 1] = w_right  # wall ahead (behind opponent)
    buf[idx + 2] = _ray_dist(sim, mcx, mcy, 0, -1, 8)
    buf[idx + 3] = _ray_dist(sim, mcx, mcy, 0, 1, 8)
    buf[idx + 4] = p_up_l  # platform above-behind
    buf[idx + 5] = p_up_r  # platform above-ahead
    buf[idx + 6] = f_left
    buf[idx + 7] = f_right
    buf[idx + 8] = c_left  # my back is to a corner
    buf[idx + 9] = c_right  # opponent is pushed toward corner
    buf[idx + 10] = ((ARENA_W_PX * 0.5 - mcx) * s) * _INV_W * 2.0
    buf[idx + 11] = max(-1.0, min(1.0, (ocy - mcy) / 96.0))
    buf[idx + 12] = max(0.0, 1.0 - sim.tick / float(max(1, sim.max_ticks)))
    idx += 13  # 74

    # 5. Last 4 own actions (12 floats, direction mirrored by s when canonical)
    n_hist = len(action_history)
    for h in range(HIST_LEN):
        act_id = action_history[n_hist - 1 - h] if h < n_hist else ACT_IDLE
        e0, e1, e2 = ACTION_EMBED[act_id]
        base = idx + h * 3
        buf[base] = e0 * s
        buf[base + 1] = e1
        buf[base + 2] = e2
    idx += HIST_LEN * 3  # 86

    # 6. High-signal Combat Affordances (6 floats -> total 92)
    buf[idx] = 1.0 if me.dashing == 0 else 0.0  # can_dash
    buf[idx + 1] = 1.0 if me.slash_cooldown == 0 else 0.0  # can_slash
    buf[idx + 2] = 1.0 if (me.star_cooldown == 0 and my_stars < DUEL_STAR_MAX_ACTIVE) else 0.0  # can_star
    buf[idx + 3] = parry_front - parry_back  # +1 parry front, -1 parry back!
    buf[idx + 4] = 1.0 if (abs(raw_dx) <= SWORD_REACH + 6 and abs(dy) < 20 and opp.invulnerable == 0) else 0.0
    buf[idx + 5] = 1.0 if (26.0 <= abs(raw_dx) <= 84.0 and abs(dy) < 20 and opp.invulnerable == 0) else 0.0

    return buf
