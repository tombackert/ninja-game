from __future__ import annotations

import heapq
from typing import Any, Dict, Tuple

import numpy as np

from scripts.constants import BREATH_FRAMES, DASH_DURATION_FRAMES, DASH_MIN_ACTIVE_ABS, MAX_FALL_SPEED
from scripts.snapshot import SimulationSnapshot

_INV_POS_SCALE = 1.0 / 256.0
_INV_DIST_SCALE = 1.0 / 512.0


class FeatureExtractor:
    """Converts game state or a SimulationSnapshot into structured RL observations.

    Supports two modes:
      - ``extract(snapshot, entity_id)`` / ``extract_from_game(game, entity_id)``:
        dict of lists (backward-compatible with legacy tests and adapters).
      - ``extract_vector(game, entity_id)``:
        flat, normalized ``np.float32`` vector including local terrain, hazards,
        water, goal/checkpoint vectors, enemies (with kind/threat flags), and
        projectiles (including arcing velocity). Zero snapshot allocations.
    """

    SELF_DIM = 14
    GOAL_DIM = 6
    ENEMY_DIM = 7
    PROJ_DIM = 6

    def __init__(
        self,
        grid_size: int = 13,
        max_enemies: int = 5,
        max_projectiles: int = 5,
        grid_w: int = 11,
        grid_h: int = 9,
    ):
        self.grid_size = grid_size
        self.max_enemies = max_enemies
        self.max_projectiles = max_projectiles
        self.grid_w = grid_w
        self.grid_h = grid_h
        self.grid_cells = grid_w * grid_h
        self.vector_size = (
            self.SELF_DIM
            + self.GOAL_DIM
            + 3 * self.grid_cells
            + self.max_enemies * self.ENEMY_DIM
            + self.max_projectiles * self.PROJ_DIM
        )
        self._buf: np.ndarray = np.zeros(self.vector_size, dtype=np.float32)

    # ------------------------------------------------------------------
    # Legacy Snapshot-based extraction (backward compatible)
    # ------------------------------------------------------------------
    def extract(self, snapshot: SimulationSnapshot, entity_id: int) -> Dict[str, Any]:
        me = next((p for p in snapshot.players if p.id == entity_id), None)
        if not me:
            return self._empty_observation()

        mx, my = me.pos[0], me.pos[1]
        obs: Dict[str, Any] = {
            "self": [
                mx,
                my,
                me.velocity[0],
                me.velocity[1],
                1.0 if me.flip else 0.0,
                me.lives,
                me.air_time,
                me.dashing,
            ]
        }

        enemies = sorted(
            snapshot.enemies,
            key=lambda e: (e.pos[0] - mx) ** 2 + (e.pos[1] - my) ** 2,
        )
        enemy_features = []
        for i in range(self.max_enemies):
            if i < len(enemies):
                e = enemies[i]
                enemy_features.extend([e.pos[0] - mx, e.pos[1] - my, e.velocity[0], e.velocity[1], 1.0])
            else:
                enemy_features.extend([0.0, 0.0, 0.0, 0.0, 0.0])
        obs["enemies"] = enemy_features

        projectiles = sorted(
            snapshot.projectiles,
            key=lambda p: (p.pos[0] - mx) ** 2 + (p.pos[1] - my) ** 2,
        )
        proj_features = []
        for i in range(self.max_projectiles):
            if i < len(projectiles):
                p = projectiles[i]
                owner_val = 1.0 if p.owner == "player" else -1.0
                proj_features.extend([p.pos[0] - mx, p.pos[1] - my, p.velocity, owner_val, 1.0])
            else:
                proj_features.extend([0.0, 0.0, 0.0, 0.0, 0.0])
        obs["projectiles"] = proj_features
        return obs

    # ------------------------------------------------------------------
    # Fast direct Game extraction (zero Snapshot / RNG copy allocations)
    # ------------------------------------------------------------------
    def extract_from_game(self, game: Any, entity_id: int | None = None) -> Dict[str, Any]:
        """Direct dict observation matching ``extract()`` without building a Snapshot."""
        me = self._resolve_player(game, entity_id)
        if me is None:
            return self._empty_observation()

        mx, my = me.pos[0], me.pos[1]
        obs: Dict[str, Any] = {
            "self": [
                mx,
                my,
                me.velocity[0],
                me.velocity[1],
                1.0 if me.flip else 0.0,
                me.lives,
                me.air_time,
                me.dashing,
            ]
        }

        enemies = game.enemies
        if len(enemies) > 1:
            enemies = sorted(enemies, key=lambda e: (e.pos[0] - mx) ** 2 + (e.pos[1] - my) ** 2)
        enemy_features = []
        n_en = len(enemies)
        for i in range(self.max_enemies):
            if i < n_en:
                e = enemies[i]
                enemy_features.extend([e.pos[0] - mx, e.pos[1] - my, e.velocity[0], e.velocity[1], 1.0])
            else:
                enemy_features.extend([0.0, 0.0, 0.0, 0.0, 0.0])
        obs["enemies"] = enemy_features

        projs = list(game.projectiles) if hasattr(game, "projectiles") else []
        if len(projs) > 1:
            projs.sort(key=lambda p: (p["pos"][0] - mx) ** 2 + (p["pos"][1] - my) ** 2)
        proj_features = []
        n_pr = len(projs)
        for i in range(self.max_projectiles):
            if i < n_pr:
                p = projs[i]
                owner_val = 1.0 if p["owner"] == "player" else -1.0
                proj_features.extend([p["pos"][0] - mx, p["pos"][1] - my, p["vel"][0], owner_val, 1.0])
            else:
                proj_features.extend([0.0, 0.0, 0.0, 0.0, 0.0])
        obs["projectiles"] = proj_features
        return obs

    def extract_vector(self, game: Any, entity_id: int | None = None) -> np.ndarray:
        """Rich, normalized flat ``np.float32`` vector for neural network policies."""
        me = self._resolve_player(game, entity_id)
        if me is None:
            return np.zeros(self.vector_size, dtype=np.float32)

        vec = [0.0] * self.vector_size
        mx, my = float(me.pos[0]), float(me.pos[1])
        vx, vy = float(me.velocity[0]), float(me.velocity[1])
        dashing = int(me.dashing)

        # 1. Self state (14) — pure Python list avoids per-element NumPy scalar dispatch
        v0 = vx / 8.0
        vec[0] = -1.5 if v0 < -1.5 else (1.5 if v0 > 1.5 else v0)
        v1 = vy / MAX_FALL_SPEED
        vec[1] = -1.5 if v1 < -1.5 else (1.5 if v1 > 1.5 else v1)
        vec[2] = -1.0 if me.flip else 1.0
        lv = float(me.lives) / 5.0
        vec[3] = 0.0 if lv < 0.0 else (1.0 if lv > 1.0 else lv)
        vec[4] = 1.0 if me.collisions.get("down") else 0.0
        vec[5] = 1.0 if me.wall_slide else 0.0
        at = float(me.air_time) / 120.0
        vec[6] = 1.0 if at > 1.0 else at
        vec[7] = float(me.jumps)
        ad = -dashing if dashing < 0 else dashing
        vec[8] = 1.0 if ad > DASH_MIN_ACTIVE_ABS else 0.0
        vec[9] = float(ad) / float(DASH_DURATION_FRAMES)
        inv = float(getattr(me, "invulnerable", 0)) / 60.0
        vec[10] = 1.0 if inv > 1.0 else inv
        vec[11] = 1.0 if getattr(me, "water", None) is not None else 0.0
        vec[12] = float(getattr(me, "breath", BREATH_FRAMES)) / float(BREATH_FRAMES)
        sc = float(getattr(me, "shoot_cooldown", 0)) / 30.0
        vec[13] = 1.0 if sc > 1.0 else sc

        # 2. Goal & checkpoint vectors (6)
        idx = self.SELF_DIM
        flags = getattr(game, "flags", None)
        if flags:
            if len(flags) == 1:
                best_f = flags[0]
            else:
                best_f = min(flags, key=lambda r: (r.centerx - mx) ** 2 + (r.centery - my) ** 2)
            dx_f = best_f.centerx - mx
            dy_f = best_f.centery - my
            fx = dx_f * _INV_POS_SCALE
            fy = dy_f * _INV_POS_SCALE
            fd = ((dx_f * dx_f + dy_f * dy_f) ** 0.5) * _INV_DIST_SCALE
            vec[idx] = -2.0 if fx < -2.0 else (2.0 if fx > 2.0 else fx)
            vec[idx + 1] = -2.0 if fy < -2.0 else (2.0 if fy > 2.0 else fy)
            vec[idx + 2] = 2.0 if fd > 2.0 else fd
        checkpoints = getattr(game, "checkpoints", None)
        if checkpoints:
            best_cp = None
            best_d2 = float("inf")
            for cp in checkpoints:
                if not getattr(cp, "reached", False):
                    r = cp.rect
                    d2 = (r.centerx - mx) ** 2 + (r.centery - my) ** 2
                    if d2 < best_d2:
                        best_d2 = d2
                        best_cp = r
            if best_cp is not None:
                cx_f = (best_cp.centerx - mx) * _INV_POS_SCALE
                cy_f = (best_cp.centery - my) * _INV_POS_SCALE
                vec[idx + 3] = -2.0 if cx_f < -2.0 else (2.0 if cx_f > 2.0 else cx_f)
                vec[idx + 4] = -2.0 if cy_f < -2.0 else (2.0 if cy_f > 2.0 else cy_f)
                vec[idx + 5] = 1.0
        idx += self.GOAL_DIM

        # 3. Local 3-channel terrain grid: solid, hazard, water
        tilemap = game.tilemap
        ensure = getattr(tilemap, "_ensure_spatial_cache", None)
        if ensure is not None:
            ensure()
            solids = tilemap._solid_tiles
        else:
            solids = {}
        water = getattr(tilemap, "water", None) or {}
        hazards = getattr(game, "hazards", None)
        zones = hazards.zones if hazards is not None else {}
        h_clock = hazards.clock if hazards is not None else 0

        ts = tilemap.tile_size
        cx = int((mx + 4.0) // ts)
        cy = int((my + 7.5) // ts)
        gw = self.grid_w
        gh = self.grid_h
        hw = gw // 2
        hh = gh // 2
        gx0 = cx - hw
        gy0 = cy - hh
        c0 = idx
        c1 = idx + self.grid_cells
        c2 = idx + 2 * self.grid_cells

        if solids:
            cell_i = c0
            for ty in range(gy0, gy0 + gh):
                for tx in range(gx0, gx0 + gw):
                    if (tx, ty) in solids:
                        vec[cell_i] = 1.0
                    cell_i += 1
        if zones:
            zget = zones.get
            cell_i = c1
            for ty in range(gy0, gy0 + gh):
                for tx in range(gx0, gx0 + gw):
                    zlist = zget((tx, ty))
                    if zlist:
                        lvl = 0.0
                        for _r, _cause, jet in zlist:
                            if jet is None:
                                lvl = 1.0
                                break
                            st = jet.state(h_clock)
                            if st == "burn":
                                lvl = 1.0
                                break
                            if st == "warn":
                                if lvl < 0.6:
                                    lvl = 0.6
                            elif lvl < 0.25:
                                lvl = 0.25
                        vec[cell_i] = lvl
                    cell_i += 1
        if water:
            cell_i = c2
            for ty in range(gy0, gy0 + gh):
                for tx in range(gx0, gx0 + gw):
                    if (tx, ty) in water:
                        vec[cell_i] = 1.0
                    cell_i += 1

        if hazards is not None:
            wx0 = gx0 * ts
            wy0 = gy0 * ts
            wx1 = (gx0 + gw) * ts
            wy1 = (gy0 + gh) * ts
            plats = getattr(hazards, "platforms", ())
            if (
                plats
                and wx1 > hazards._p_min_x
                and wx0 < hazards._p_max_x
                and wy1 > hazards._p_min_y
                and wy0 < hazards._p_max_y
            ):
                for plat in plats:
                    if wx1 <= plat.min_x or wx0 >= plat.max_x or wy1 <= plat.min_y or wy0 >= plat.max_y:
                        continue
                    pr = plat.rect_at(h_clock)
                    py = pr.top // ts - gy0
                    if 0 <= py < gh:
                        px0 = max(0, pr.left // ts - gx0)
                        px1 = min(gw - 1, (pr.right - 1) // ts - gx0)
                        row = c0 + py * gw
                        for px_i in range(px0, px1 + 1):
                            vec[row + px_i] = 1.0
            saws = getattr(hazards, "saws", ())
            if (
                saws
                and wx1 > hazards._s_min_x
                and wx0 < hazards._s_max_x
                and wy1 > hazards._s_min_y
                and wy0 < hazards._s_max_y
            ):
                for saw in saws:
                    if wx1 <= saw.min_x or wx0 >= saw.max_x or wy1 <= saw.min_y or wy0 >= saw.max_y:
                        continue
                    scx, scy = saw.center_at(h_clock)
                    r = saw.radius
                    sx0 = max(0, int((scx - r) // ts) - gx0)
                    sx1 = min(gw - 1, int((scx + r) // ts) - gx0)
                    sy0 = max(0, int((scy - r) // ts) - gy0)
                    sy1 = min(gh - 1, int((scy + r) // ts) - gy0)
                    for sy_i in range(sy0, sy1 + 1):
                        row = c1 + sy_i * gw
                        for sx_i in range(sx0, sx1 + 1):
                            vec[row + sx_i] = 1.0
        idx += 3 * self.grid_cells

        # 4. Nearest enemies (max_enemies * 7)
        enemies = game.enemies
        n_en = len(enemies)
        if n_en > self.max_enemies:
            enemies = heapq.nsmallest(
                self.max_enemies,
                enemies,
                key=lambda e: (e.pos[0] - mx) ** 2 + (e.pos[1] - my) ** 2,
            )
            n_en = self.max_enemies
        elif n_en > 1:
            enemies = sorted(enemies, key=lambda e: (e.pos[0] - mx) ** 2 + (e.pos[1] - my) ** 2)
        for i in range(n_en):
            e = enemies[i]
            kind = getattr(e, "kind", None)
            base = idx + i * self.ENEMY_DIM
            ex_f = (e.pos[0] - mx) * _INV_POS_SCALE
            ey_f = (e.pos[1] - my) * _INV_POS_SCALE
            evx = float(e.velocity[0]) / 4.0
            evy = float(e.velocity[1]) / MAX_FALL_SPEED
            vec[base] = -2.0 if ex_f < -2.0 else (2.0 if ex_f > 2.0 else ex_f)
            vec[base + 1] = -2.0 if ey_f < -2.0 else (2.0 if ey_f > 2.0 else ey_f)
            vec[base + 2] = -1.5 if evx < -1.5 else (1.5 if evx > 1.5 else evx)
            vec[base + 3] = -1.5 if evy < -1.5 else (1.5 if evy > 1.5 else evy)
            vec[base + 4] = 1.0 if getattr(kind, "contact", False) else 0.0
            vec[base + 5] = 1.0 if getattr(kind, "armed", False) else 0.0
            vec[base + 6] = 1.0
        idx += self.max_enemies * self.ENEMY_DIM

        # 5. Nearest projectiles (max_projectiles * 6)
        projs = list(game.projectiles) if hasattr(game, "projectiles") else []
        n_pr = len(projs)
        if n_pr > self.max_projectiles:
            projs = heapq.nsmallest(
                self.max_projectiles,
                projs,
                key=lambda p: (p["pos"][0] - mx) ** 2 + (p["pos"][1] - my) ** 2,
            )
            n_pr = self.max_projectiles
        elif n_pr > 1:
            projs.sort(key=lambda p: (p["pos"][0] - mx) ** 2 + (p["pos"][1] - my) ** 2)
        for i in range(n_pr):
            p = projs[i]
            base = idx + i * self.PROJ_DIM
            px_f = (p["pos"][0] - mx) * _INV_POS_SCALE
            py_f = (p["pos"][1] - my) * _INV_POS_SCALE
            pvx = float(p["vel"][0]) / 5.0
            pvy = float(p["vel"][1]) / 5.0
            vec[base] = -2.0 if px_f < -2.0 else (2.0 if px_f > 2.0 else px_f)
            vec[base + 1] = -2.0 if py_f < -2.0 else (2.0 if py_f > 2.0 else py_f)
            vec[base + 2] = -1.5 if pvx < -1.5 else (1.5 if pvx > 1.5 else pvx)
            vec[base + 3] = -1.5 if pvy < -1.5 else (1.5 if pvy > 1.5 else pvy)
            vec[base + 4] = 1.0 if p["owner"] == "player" else -1.0
            vec[base + 5] = 1.0

        return np.array(vec, dtype=np.float32)

    @staticmethod
    def _resolve_player(game: Any, entity_id: int | None) -> Any:
        if entity_id is None:
            return getattr(game, "player", None)
        p = getattr(game, "player", None)
        if p is not None and p.id == entity_id:
            return p
        return next((pl for pl in getattr(game, "players", ()) if pl.id == entity_id), None)

    def _empty_observation(self) -> Dict[str, Any]:
        return {
            "self": [0.0] * 8,
            "enemies": [0.0] * (5 * self.max_enemies),
            "projectiles": [0.0] * (5 * self.max_projectiles),
        }

    def goal_distance(self, game: Any, entity_id: int | None = None) -> Tuple[float, int]:
        """Return (euclidean px distance to nearest flag, count of reached checkpoints)."""
        me = self._resolve_player(game, entity_id)
        if me is None:
            return 0.0, 0
        flags = getattr(game, "flags", None)
        dist = 0.0
        if flags:
            mx, my = me.pos[0], me.pos[1]
            dist = float(min(((r.centerx - mx) ** 2 + (r.centery - my) ** 2) ** 0.5 for r in flags))
        checkpoints = getattr(game, "checkpoints", None) or ()
        cp_reached = sum(1 for cp in checkpoints if getattr(cp, "reached", False))
        return dist, cp_reached
