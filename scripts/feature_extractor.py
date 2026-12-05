from __future__ import annotations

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
        buf = self._buf
        buf.fill(0.0)
        me = self._resolve_player(game, entity_id)
        if me is None:
            return buf.copy()

        mx, my = float(me.pos[0]), float(me.pos[1])
        vx, vy = float(me.velocity[0]), float(me.velocity[1])
        dashing = int(me.dashing)

        # 1. Self state (14) — pure Python clamps avoid np.clip scalar dispatch overhead
        buf[0] = max(-1.5, min(1.5, vx / 8.0))
        buf[1] = max(-1.5, min(1.5, vy / MAX_FALL_SPEED))
        buf[2] = -1.0 if me.flip else 1.0
        buf[3] = min(1.0, max(0.0, float(me.lives) / 5.0))
        buf[4] = 1.0 if me.collisions.get("down") else 0.0
        buf[5] = 1.0 if me.wall_slide else 0.0
        buf[6] = min(1.0, float(me.air_time) / 120.0)
        buf[7] = float(me.jumps)
        buf[8] = 1.0 if abs(dashing) > DASH_MIN_ACTIVE_ABS else 0.0
        buf[9] = float(abs(dashing)) / float(DASH_DURATION_FRAMES)
        buf[10] = min(1.0, float(getattr(me, "invulnerable", 0)) / 60.0)
        buf[11] = 1.0 if getattr(me, "water", None) is not None else 0.0
        buf[12] = float(getattr(me, "breath", BREATH_FRAMES)) / float(BREATH_FRAMES)
        buf[13] = min(1.0, float(getattr(me, "shoot_cooldown", 0)) / 30.0)

        # 2. Goal & checkpoint vectors (6)
        idx = self.SELF_DIM
        flags = getattr(game, "flags", None)
        if flags:
            best_f = min(flags, key=lambda r: (r.centerx - mx) ** 2 + (r.centery - my) ** 2)
            dx_f = best_f.centerx - mx
            dy_f = best_f.centery - my
            buf[idx] = max(-2.0, min(2.0, dx_f * _INV_POS_SCALE))
            buf[idx + 1] = max(-2.0, min(2.0, dy_f * _INV_POS_SCALE))
            buf[idx + 2] = min(2.0, ((dx_f * dx_f + dy_f * dy_f) ** 0.5) * _INV_DIST_SCALE)
        checkpoints = getattr(game, "checkpoints", None)
        if checkpoints:
            unreached = [cp for cp in checkpoints if not getattr(cp, "reached", False)]
            if unreached:
                best_cp = min(unreached, key=lambda c: (c.rect.centerx - mx) ** 2 + (c.rect.centery - my) ** 2)
                buf[idx + 3] = max(-2.0, min(2.0, (best_cp.rect.centerx - mx) * _INV_POS_SCALE))
                buf[idx + 4] = max(-2.0, min(2.0, (best_cp.rect.centery - my) * _INV_POS_SCALE))
                buf[idx + 5] = 1.0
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
        hw = self.grid_w // 2
        hh = self.grid_h // 2
        c0 = idx
        c1 = idx + self.grid_cells
        c2 = idx + 2 * self.grid_cells

        cell_i = 0
        for dy in range(-hh, self.grid_h - hh):
            ty = cy + dy
            for dx in range(-hw, self.grid_w - hw):
                xy = (cx + dx, ty)
                if xy in solids:
                    buf[c0 + cell_i] = 1.0
                if zones:
                    zlist = zones.get(xy)
                    if zlist:
                        lvl = 0.0
                        for _r, cause, jet in zlist:
                            if jet is None:
                                lvl = 1.0
                                break
                            st = jet.state(h_clock)
                            if st == "burn":
                                lvl = 1.0
                                break
                            if st == "warn":
                                lvl = max(lvl, 0.6)
                            else:
                                lvl = max(lvl, 0.25)
                        buf[c1 + cell_i] = lvl
                if water and xy in water:
                    buf[c2 + cell_i] = 1.0
                cell_i += 1
        if hazards is not None:
            gw = self.grid_w
            gh = self.grid_h
            gx0 = cx - hw
            gy0 = cy - hh
            for plat in getattr(hazards, "platforms", ()):
                pr = plat.rect_at(h_clock)
                py = pr.top // ts - gy0
                if 0 <= py < gh:
                    px0 = max(0, pr.left // ts - gx0)
                    px1 = min(gw - 1, (pr.right - 1) // ts - gx0)
                    for px_i in range(px0, px1 + 1):
                        buf[c0 + py * gw + px_i] = 1.0
            for saw in getattr(hazards, "saws", ()):
                scx, scy = saw.center_at(h_clock)
                r = saw.radius
                sx0 = max(0, int((scx - r) // ts) - gx0)
                sx1 = min(gw - 1, int((scx + r) // ts) - gx0)
                sy0 = max(0, int((scy - r) // ts) - gy0)
                sy1 = min(gh - 1, int((scy + r) // ts) - gy0)
                for sy_i in range(sy0, sy1 + 1):
                    row = c1 + sy_i * gw
                    for sx_i in range(sx0, sx1 + 1):
                        buf[row + sx_i] = 1.0
        idx += 3 * self.grid_cells

        # 4. Nearest enemies (max_enemies * 7)
        enemies = game.enemies
        if len(enemies) > 1:
            enemies = sorted(enemies, key=lambda e: (e.pos[0] - mx) ** 2 + (e.pos[1] - my) ** 2)
        for i in range(min(self.max_enemies, len(enemies))):
            e = enemies[i]
            kind = getattr(e, "kind", None)
            base = idx + i * self.ENEMY_DIM
            buf[base] = max(-2.0, min(2.0, (e.pos[0] - mx) * _INV_POS_SCALE))
            buf[base + 1] = max(-2.0, min(2.0, (e.pos[1] - my) * _INV_POS_SCALE))
            buf[base + 2] = max(-1.5, min(1.5, float(e.velocity[0]) / 4.0))
            buf[base + 3] = max(-1.5, min(1.5, float(e.velocity[1]) / MAX_FALL_SPEED))
            buf[base + 4] = 1.0 if getattr(kind, "contact", False) else 0.0
            buf[base + 5] = 1.0 if getattr(kind, "armed", False) else 0.0
            buf[base + 6] = 1.0
        idx += self.max_enemies * self.ENEMY_DIM

        # 5. Nearest projectiles (max_projectiles * 6)
        projs = list(game.projectiles) if hasattr(game, "projectiles") else []
        if len(projs) > 1:
            projs.sort(key=lambda p: (p["pos"][0] - mx) ** 2 + (p["pos"][1] - my) ** 2)
        for i in range(min(self.max_projectiles, len(projs))):
            p = projs[i]
            base = idx + i * self.PROJ_DIM
            buf[base] = max(-2.0, min(2.0, (p["pos"][0] - mx) * _INV_POS_SCALE))
            buf[base + 1] = max(-2.0, min(2.0, (p["pos"][1] - my) * _INV_POS_SCALE))
            buf[base + 2] = max(-1.5, min(1.5, float(p["vel"][0]) / 5.0))
            buf[base + 3] = max(-1.5, min(1.5, float(p["vel"][1]) / 5.0))
            buf[base + 4] = 1.0 if p["owner"] == "player" else -1.0
            buf[base + 5] = 1.0

        return buf.copy()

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
