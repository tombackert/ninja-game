"""Behaviors of the enemy kinds (scripts/enemy_kinds.py).

A policy reads its numbers (speed, sight, fire period) from the enemy's
kind and never from the level number: a gunner in level 40 is the gunner
of level 1. Policies return intents; `Enemy.update` applies them.
"""

from __future__ import annotations

import math
from typing import Any, Dict

from scripts.ai.core import Policy
from scripts.constants import GRAVITY_ACCEL
from scripts.enemy_kinds import CLUSTER_HOLD, CLUSTER_RADIUS, DEFAULT, EnemyKind
from scripts.hazards import SPIKES, HazardSystem
from scripts.rng_service import RNGService
from scripts.safe_start import in_safe_zone, player_safe

FEET = 23  # px below the enemy's top where the ground ahead is probed
PROBE = 7  # px ahead of the enemy's center
TURRET_WINDUP = 40  # frames a turret (or thrower) waits after the player comes into sight
TURRET_TURN_DELAY = 18  # brief aim grace when the player crosses behind an awake turret
GUNNER_AIM_FRAMES = 28  # visible aim telegraph before a gunner fires
GUNNER_RECOVER = 85  # frames after a shot before the gunner locks on again
THROW_PAUSE = 24  # frames a thrower stands still after a throw
THROW_TELEGRAPH = 14  # frames before a throw where the thrower stops pacing and aims
THROW_FLAT_VY = -1.45  # fallback lower arc when a ceiling blocks the signature high lob
CHASER_GIVE_UP = 1.5  # a chaser stays awake up to this many times its sight
CHASER_GAP_WAKE_X = 64  # px: across a floor gap, wait until the player closes in before charging
CHASER_EDGE_PATIENCE = 60  # frames a chaser snarls at a cliff edge before prowling back home
ALLY_BUMP_DIST = 12  # px ahead where two walking enemies turn away instead of overlapping


def _kind(entity: Any) -> EnemyKind:
    kind = getattr(entity, "kind", None)
    return kind if isinstance(kind, EnemyKind) else DEFAULT


def _intent() -> Dict[str, Any]:
    return {"movement": (0, 0), "shoot": False, "shoot_direction": 0, "jump": False}


def _to_player(entity: Any) -> tuple:
    player = entity.game.player
    return player.pos[0] - entity.pos[0], player.pos[1] - entity.pos[1]


def _is_solid(tilemap: Any, pos: tuple[float, float]) -> bool:
    """True when `pos` lies inside a solid tile (safe on both Tilemap and unit-test mocks)."""
    res = tilemap.solid_check(pos)
    return isinstance(res, dict) or res is True


def _has_los(tilemap: Any, x0: float, y0: float, x1: float, y1: float) -> bool:
    """True if no solid tile blocks the straight line between (x0, y0) and (x1, y1)."""
    dx = x1 - x0
    dy = y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 12:
        return True
    step = 8.0
    d = step
    limit = dist - 6.0
    while d < limit:
        t = d / dist
        if _is_solid(tilemap, (x0 + dx * t, y0 + dy * t)):
            return False
        d += step
    return True


def _entity_has_los(entity: Any, tilemap: Any) -> bool:
    er = entity.rect()
    pr = entity.game.player.rect()
    return _has_los(tilemap, er.centerx, er.centery, pr.centerx, pr.centery)


def _ground_ahead(entity: Any, tilemap: Any, ahead: int = PROBE, flip: bool | None = None) -> bool:
    facing_left = entity.flip if flip is None else flip
    x = entity.rect().centerx + (-ahead if facing_left else ahead)
    probe_y = entity.pos[1] + FEET
    if tilemap.solid_check((x, probe_y)):
        return True
    hazards = getattr(entity.game, "hazards", None)
    if isinstance(hazards, HazardSystem) and hazards.platforms:
        return hazards.has_platform_at((x, probe_y - 6))
    return False


def _gap_between(entity: Any, tilemap: Any, dx: float) -> bool:
    """True if there is a floor drop-off between the enemy and the player's X on this floor row."""
    dist = abs(dx)
    if dist < 16:
        return False
    cx = entity.rect().centerx
    fy = entity.pos[1] + FEET
    step = -12 if dx < 0 else 12
    d = 12
    limit = min(dist, 160.0)
    while d < limit:
        if not tilemap.solid_check((cx + (d if step > 0 else -d), fy)):
            return True
        d += 12
    return False


def _spikes_ahead(entity: Any, tilemap: Any, ahead: int = PROBE, flip: bool | None = None) -> bool:
    """Spikes or a flame jet's reach in the tile ahead at body height: enemies
    keep out of both (a flame burns them, see HazardSystem.burn_enemies)."""
    tiles = getattr(tilemap, "tilemap", None)
    if not isinstance(tiles, dict):
        return False
    hazards: Any = getattr(entity.game, "hazards", None)
    is_hz = type(hazards) is HazardSystem
    zones = hazards.zones if is_hz else None
    has_saws = bool(hazards.saws) if is_hz else False
    grid = None
    has_spikes = True
    if getattr(tilemap, "_spatial_valid", False) and tilemap._spatial_len == len(tiles):
        grid = tilemap._tile_grid
        has_spikes = bool(tilemap._by_type.get(SPIKES))
    elif hasattr(tilemap, "_ensure_spatial_cache"):
        tilemap._ensure_spatial_cache()
        grid = tilemap._tile_grid
        has_spikes = bool(tilemap._by_type.get(SPIKES))
    if not has_spikes and not zones and not has_saws:
        return False
    ts = tilemap.tile_size
    facing_left = entity.flip if flip is None else flip
    cx = int(entity.pos[0]) + (entity.size[0] >> 1)
    probe_x = int(cx + (-ahead if facing_left else ahead))
    x = probe_x // ts
    ey = entity.pos[1]
    ty0 = int(ey + 8) // ts
    ty1 = int(ey + 14) // ts
    for ty in (ty0,) if ty0 == ty1 else (ty0, ty1):
        if has_spikes:
            tile = grid.get((x, ty)) if grid is not None else tiles.get(f"{x};{ty}")
            if tile is not None and tile["type"] == SPIKES:
                return True
        if zones:
            for _r, cause, _j in zones.get((x, ty), ()):
                if cause == "flame":
                    return True
    if has_saws:
        if hazards.saw_hits_box(probe_x - 3, ey + 2, probe_x + 3, ey + 14):
            return True
    return False


def _zone_ahead(entity: Any, ahead: int = PROBE, flip: bool | None = None) -> bool:
    """The point `ahead` px in front of the enemy at body height lies in a
    start zone it is not in yet (scripts/safe_start.py): enemies keep out."""
    r = entity.rect()
    facing_left = entity.flip if flip is None else flip
    x = r.centerx + (-ahead if facing_left else ahead)
    return in_safe_zone(entity.game, (x, r.centery)) and not in_safe_zone(entity.game, r.center)


def _enemy_ahead(entity: Any, tilemap: Any) -> bool:
    """Another grounded enemy right in front of this walker (Goomba-style spacing):
    turns away only when the reverse direction is safe, avoiding corner jitters."""
    enemies = getattr(entity.game, "enemies", None)
    if not isinstance(enemies, list) or len(enemies) < 2:
        return False
    epos = entity.pos
    ex, ey = epos[0], epos[1]
    facing_left = entity.flip
    if facing_left:
        neg_dist = -ALLY_BUMP_DIST
        for other in enemies:
            opos = other.pos
            odx = opos[0] - ex
            if neg_dist < odx < 0 and other is not entity and abs(opos[1] - ey) <= 10:
                if (
                    _ground_ahead(entity, tilemap, flip=False)
                    and not _spikes_ahead(entity, tilemap, flip=False)
                    and not _zone_ahead(entity, flip=False)
                ):
                    return True
    else:
        for other in enemies:
            opos = other.pos
            odx = opos[0] - ex
            if 0 < odx < ALLY_BUMP_DIST and other is not entity and abs(opos[1] - ey) <= 10:
                if (
                    _ground_ahead(entity, tilemap, flip=True)
                    and not _spikes_ahead(entity, tilemap, flip=True)
                    and not _zone_ahead(entity, flip=True)
                ):
                    return True
    return False


def _walk(entity: Any, tilemap: Any, speed: float, avoid_allies: bool = True) -> float:
    """One step of walking in the facing direction; turns at walls, edges,
    spikes, start zones and close allies. Returns horizontal movement (0 on a turn)."""
    turn_lock = getattr(entity, "turn_lock", 0)
    if isinstance(turn_lock, int) and turn_lock > 0:
        entity.turn_lock = turn_lock - 1
    facing_wall = entity.collisions["left"] if entity.flip else entity.collisions["right"]
    if _ground_ahead(entity, tilemap):
        if (
            facing_wall
            or _spikes_ahead(entity, tilemap)
            or _zone_ahead(entity)
            or (avoid_allies and _enemy_ahead(entity, tilemap))
        ):
            if not (isinstance(turn_lock, int) and turn_lock > 0):
                entity.flip = not entity.flip
                entity.turn_lock = 8
            return 0
        return -speed if entity.flip else speed
    # Edge of the platform: flip once, then wait briefly if both sides are edges (1-tile pillar)
    if not (isinstance(turn_lock, int) and turn_lock > 0):
        entity.flip = not entity.flip
        if not _ground_ahead(entity, tilemap):
            entity.turn_lock = 16
    return 0


def _grounded(entity: Any, tilemap: Any) -> bool:
    """Standing on solid ground or a moving platform (not rising)."""
    if entity.velocity[1] < 0:
        return False
    r = entity.rect()
    if tilemap.solid_check((r.centerx, r.bottom + 1)):
        return True
    hazards = getattr(entity.game, "hazards", None)
    if type(hazards) is HazardSystem and hazards.platforms:
        return hazards.has_platform_at((r.centerx, r.bottom + 1))
    return False


def _cluster_clear(entity: Any) -> bool:
    """No other enemy close by fired a moment ago (spreads a cluster's shots)."""
    for other in getattr(entity.game, "enemies", ()):
        if other is entity or getattr(other, "since_shot", CLUSTER_HOLD) >= CLUSTER_HOLD:
            continue
        if abs(other.pos[0] - entity.pos[0]) <= CLUSTER_RADIUS and abs(other.pos[1] - entity.pos[1]) <= CLUSTER_RADIUS:
            return False
    return True


def _in_sight(kind: EnemyKind, dx: float, dy: float) -> bool:
    return abs(dx) < kind.sight_x and abs(dy) < kind.sight_y


def _target(entity: Any) -> bool:
    """The player may be attacked: not in a start zone (scripts/safe_start.py)."""
    return not player_safe(entity.game, entity.game.player)


class GunnerPolicy(Policy):
    """Patrols its platform; when the player comes into clear line of sight and
    the gunner is ready, stops, faces them for a readable aim beat, fires one
    shot, then repositions by walking again."""

    def decide(self, entity: Any, context: Any) -> Dict[str, Any]:
        kind = _kind(entity)
        rng = RNGService.get()
        tilemap = entity.game.tilemap
        result = _intent()

        entity.cooldown = max(0, getattr(entity, "cooldown", 0) - 1)
        dx, dy = _to_player(entity)
        can_engage = _in_sight(kind, dx, dy) and _target(entity) and _entity_has_los(entity, tilemap)

        aim_timer = getattr(entity, "aim_timer", 0)
        if aim_timer > 0:
            if not can_engage:
                entity.aim_timer = 0
                entity.awake = False
            else:
                entity.flip = dx < 0
                entity.awake = True
                entity.aim_timer = aim_timer - 1
                if entity.aim_timer == 0:
                    if _cluster_clear(entity):
                        result["shoot"] = True
                        result["shoot_direction"] = -1 if entity.flip else 1
                        entity.cooldown = GUNNER_RECOVER
                        entity.awake = False
                        entity.walking = rng.randint(45, 95)
                    else:
                        # Another nearby shooter just fired: hold aim briefly
                        entity.aim_timer = 12
                return result

        # Ready to lock on when the player enters clear line of sight
        if can_engage and entity.cooldown == 0:
            entity.walking = 0
            entity.flip = dx < 0
            entity.awake = True
            entity.aim_timer = GUNNER_AIM_FRAMES
            return result

        entity.awake = False
        if entity.walking > 0:
            result["movement"] = (_walk(entity, tilemap, kind.speed), 0)
            entity.walking = max(0, entity.walking - 1)
            if entity.walking == 0:
                entity.idle_wait = rng.randint(25, 60)
        else:
            idle_wait = getattr(entity, "idle_wait", 0)
            if idle_wait > 0:
                entity.idle_wait = idle_wait - 1
            else:
                entity.walking = rng.randint(40, 110)
        return result


# Old name of the gunner (maps, tests and tools that ask for it by name)
ScriptedEnemyPolicy = GunnerPolicy


class PatrolPolicy(Policy):
    """Walks its platform from edge to edge without a pause. No gun."""

    def decide(self, entity: Any, context: Any) -> Dict[str, Any]:
        result = _intent()
        result["movement"] = (_walk(entity, entity.game.tilemap, _kind(entity).speed), 0)
        return result


class TurretPolicy(Policy):
    """Stands still, turns to the player and fires on a fixed beat while the
    player is in clear line of sight (first shot after a wind-up)."""

    def decide(self, entity: Any, context: Any) -> Dict[str, Any]:
        kind = _kind(entity)
        tilemap = entity.game.tilemap
        result = _intent()
        dx, dy = _to_player(entity)
        prev_flip = entity.flip
        entity.cooldown = max(0, getattr(entity, "cooldown", 0) - 1)
        if not _in_sight(kind, dx, dy) or not _target(entity) or not _entity_has_los(entity, tilemap):
            entity.awake = False
            return result
        new_flip = dx < 0
        entity.flip = new_flip
        if not getattr(entity, "awake", False):  # the player just came into sight
            entity.awake = True
            entity.cooldown = max(entity.cooldown, TURRET_WINDUP)
        elif new_flip != prev_flip:
            # Give a fair reaction window when the player jumps directly over the turret
            entity.cooldown = max(entity.cooldown, TURRET_TURN_DELAY)
        if entity.cooldown == 0 and _cluster_clear(entity):
            result["shoot"] = True
            result["shoot_direction"] = -1 if dx < 0 else 1
            entity.cooldown = kind.fire_period
        return result


# Old name of the turret
ShooterPolicy = TurretPolicy


class ChaserPolicy(Policy):
    """Sleeps until the player is in clear sight and reachable (never sprinting
    prematurely to camp an edge while the player is far across a chasm). When
    blocked at a cliff edge for too long, calms down and prowls back home."""

    def decide(self, entity: Any, context: Any) -> Dict[str, Any]:
        kind = _kind(entity)
        tilemap = entity.game.tilemap
        result = _intent()
        dx, dy = _to_player(entity)
        in_sight = _in_sight(kind, dx, dy) and _target(entity) and _entity_has_los(entity, tilemap)
        gap = _gap_between(entity, tilemap, dx) if in_sight else False

        if in_sight:
            # Across a chasm, wait until the player actually closes in before charging
            if not gap or abs(dx) <= CHASER_GAP_WAKE_X:
                entity.awake = True
                entity.returning = False
            else:
                entity.flip = dx < 0
        elif abs(dx) > kind.sight_x * CHASER_GIVE_UP or abs(dy) > kind.sight_y * CHASER_GIVE_UP or not _target(entity):
            if getattr(entity, "awake", False):
                entity.awake = False
                entity.edge_wait = 0
                entity.returning = True

        if getattr(entity, "awake", False):
            if abs(dx) < 4 or not _target(entity):
                return result
            entity.flip = dx < 0
            wall_blocked = entity.collisions["left"] if entity.flip else entity.collisions["right"]
            edge_blocked = not _ground_ahead(entity, tilemap)
            blocked = wall_blocked or edge_blocked or _spikes_ahead(entity, tilemap) or _zone_ahead(entity)
            if not blocked:
                entity.edge_wait = 0
                result["movement"] = (-kind.speed if entity.flip else kind.speed, 0)
            else:
                # Don't camp the landing lip forever when the player stays across a gap
                if edge_blocked and (gap or abs(dx) > 48 or abs(dy) > 32):
                    wait = getattr(entity, "edge_wait", 0) + 1
                    entity.edge_wait = wait
                    if wait >= CHASER_EDGE_PATIENCE:
                        entity.awake = False
                        entity.edge_wait = 0
                        entity.returning = True
            return result

        # Calmly prowl back toward home after losing aggro or backing off a cliff edge
        if getattr(entity, "returning", False):
            home = getattr(entity, "home", entity.pos[0])
            dh = home - entity.pos[0]
            if abs(dh) <= 6:
                entity.returning = False
                return result
            entity.flip = dh < 0
            blocked = (
                (entity.collisions["left"] if entity.flip else entity.collisions["right"])
                or not _ground_ahead(entity, tilemap)
                or _spikes_ahead(entity, tilemap)
                or _zone_ahead(entity)
            )
            if blocked:
                entity.returning = False
            else:
                return_speed = kind.speed * 0.5
                result["movement"] = (-return_speed if entity.flip else return_speed, 0)
        return result


class JumperPolicy(Policy):
    """Hops along its platform: a pause on the ground, then a hop forward.
    Turns before a hop that would land in a gap, hit a wall or bonk a low ceiling."""

    def decide(self, entity: Any, context: Any) -> Dict[str, Any]:
        kind = _kind(entity)
        result = _intent()
        tilemap = entity.game.tilemap
        if not _grounded(entity, tilemap):
            result["movement"] = (-kind.speed if entity.flip else kind.speed, 0)
            return result
        entity.cooldown = max(0, getattr(entity, "cooldown", 0) - 1)
        if entity.cooldown:
            return result
        # Air time of a hop (up and down again) and how far it carries
        reach = int(kind.speed * (2 * -kind.hop_velocity / GRAVITY_ACCEL)) + PROBE
        for _ in range(2):
            if (
                _ground_ahead(entity, tilemap, reach)
                and not _ground_ahead_blocked(entity, tilemap, reach)
                and not _hop_ceiling_blocked(entity, tilemap, reach)
                and not _hazards_along_hop(entity, tilemap, reach)
                and not _zone_ahead(entity, reach)
            ):
                break
            entity.flip = not entity.flip
        else:
            entity.cooldown = kind.hop_period  # boxed in: wait, try again later
            return result
        result["jump"] = True
        result["jump_velocity"] = kind.hop_velocity
        result["movement"] = (-kind.speed if entity.flip else kind.speed, 0)
        entity.cooldown = kind.hop_period
        return result


def _ground_ahead_blocked(entity: Any, tilemap: Any, reach: int) -> bool:
    """A wall at body height between the jumper and where its hop lands."""
    step = -1 if entity.flip else 1
    cx = entity.rect().centerx
    y = entity.pos[1] + 8
    return any(_is_solid(tilemap, (cx + step * d, y)) for d in range(PROBE, reach + 1, 8))


def _hazards_along_hop(entity: Any, tilemap: Any, reach: int) -> bool:
    """Spikes or a flame jet along the hop or at its landing spot."""
    return any(_spikes_ahead(entity, tilemap, d) for d in range(PROBE, reach + 1, 8)) or _spikes_ahead(
        entity, tilemap, reach
    )


def _hop_ceiling_blocked(entity: Any, tilemap: Any, reach: int) -> bool:
    """A low ceiling along the upper part of the hop arc that would cut the jump short."""
    step = -1 if entity.flip else 1
    cx = entity.rect().centerx
    top = entity.pos[1]
    for d in range(8, max(9, reach - 4), 10):
        x = cx + step * d
        if _is_solid(tilemap, (x, top - 16)) or _is_solid(tilemap, (x, top - 28)):
            return True
    return False


def throw_velocity(kind: EnemyKind, dx: float, dy: float, vy_override: float | None = None) -> tuple | None:
    """(vx, vy) of a star thrown with upward speed and gravity that comes down
    on a target dx, dy px away (dy positive down), or None if out of reach."""
    vy = kind.throw_vy if vy_override is None else vy_override
    g = kind.throw_gravity
    disc = vy * vy + 2 * g * dy
    if g <= 0 or disc < 0:
        return None
    t = (-vy + disc**0.5) / g  # frames until it comes down through the target's height
    if t <= 1e-6:
        return None
    vx = dx / t
    if abs(vx) > kind.bullet_speed:
        return None
    return vx, vy


def _arc_clear(
    tilemap: Any,
    x0: float,
    y0: float,
    vx: float,
    vy: float,
    gravity: float,
    dx: float,
    dy: float,
) -> bool:
    """True if a star launched from (x0, y0) with (vx, vy, gravity) clears solid
    tiles along its arc to the target (never throwing straight into ceilings/walls)."""
    disc = vy * vy + 2 * gravity * dy
    if gravity <= 0 or disc < 0:
        return False
    total = int((-vy + disc**0.5) / gravity)
    stop = max(2, total - 3)
    x, y, cur_vy = x0, y0, vy
    for frame in range(1, stop + 1):
        cur_vy += gravity
        x += vx
        y += cur_vy
        if frame % 2 == 0 or frame <= 4:
            if _is_solid(tilemap, (x, y)):
                return False
    return True


def _pick_throw(kind: EnemyKind, tilemap: Any, sx: float, sy: float, dx: float, dy: float) -> tuple | None:
    """Try the signature high arc first; fall back to a flatter arc if an overhang blocks it."""
    for vy_opt in (None, THROW_FLAT_VY):
        vel = throw_velocity(kind, dx, dy, vy_override=vy_opt)
        if vel is None:
            continue
        vx, vy = vel
        if _arc_clear(tilemap, sx, sy, vx, vy, kind.throw_gravity, dx, dy):
            return vx, vy
    return None


class ThrowerPolicy(Policy):
    """Paces `kind.pace` px to either side of where it spawned (turning early at
    walls, edges and hazards) and, on a fixed beat while the player is in sight
    and reachable along an unobstructed arc, pauses briefly to aim and throws."""

    def decide(self, entity: Any, context: Any) -> Dict[str, Any]:
        kind = _kind(entity)
        tilemap = entity.game.tilemap
        result = _intent()
        entity.cooldown = max(0, getattr(entity, "cooldown", 0) - 1)
        player = entity.game.player
        r = entity.rect()
        dx = player.rect().centerx - r.centerx
        dy = player.rect().centery - (r.top + 3)
        if getattr(entity, "pause", 0) > 0:  # the follow-through of a throw
            entity.pause -= 1
            return result
        if _in_sight(kind, dx, dy) and _target(entity):
            if not getattr(entity, "awake", False):  # the player just came into sight
                entity.awake = True
                entity.cooldown = max(entity.cooldown, TURRET_WINDUP)
            sx = r.centerx + (-6 if dx < 0 else 6)
            sy = r.top + 3
            if entity.cooldown == 0 and _cluster_clear(entity):
                velocity = _pick_throw(kind, tilemap, sx, sy, dx, dy)
                if velocity is not None:
                    entity.flip = dx < 0
                    result["throw"] = velocity
                    entity.cooldown = kind.fire_period
                    entity.pause = THROW_PAUSE
                    return result
                # Arc blocked by wall/ceiling: wait briefly before re-checking
                entity.cooldown = 15
            elif 0 < entity.cooldown <= THROW_TELEGRAPH:
                # Readable pre-throw telegraph: stop pacing and face the player
                if _pick_throw(kind, tilemap, sx, sy, dx, dy) is not None:
                    entity.flip = dx < 0
                    return result
        else:
            entity.awake = False
        # Pace around home
        home = getattr(entity, "home", entity.pos[0])
        if entity.pos[0] - home > kind.pace and not entity.flip:
            entity.flip = True
        elif home - entity.pos[0] > kind.pace and entity.flip:
            entity.flip = False
        result["movement"] = (_walk(entity, tilemap, kind.speed), 0)
        return result
