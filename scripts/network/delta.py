from typing import Any, Dict, List
from scripts.snapshot import SimulationSnapshot, EntitySnapshot, ProjectileSnapshot


def compute_delta(prev: SimulationSnapshot, curr: SimulationSnapshot) -> Dict[str, Any]:
    """
    Computes the difference between two snapshots.
    Returns a dictionary containing only changed fields.

    Uses ID-based matching for entities (MP-02) instead of index-based matching.
    This allows proper delta compression even when entities are reordered or
    added/removed dynamically in multiplayer.
    """
    delta = {}

    # 1. Global Fields
    if prev.tick != curr.tick:
        delta["tick"] = curr.tick
    if prev.score != curr.score:
        delta["score"] = curr.score
    if prev.dead_count != curr.dead_count:
        delta["dead_count"] = curr.dead_count
    if prev.transition != curr.transition:
        delta["transition"] = curr.transition
    if prev.rng_state != curr.rng_state:
        delta["rng_state"] = curr.rng_state  # Full tuple if changed
    if prev.collected != curr.collected:
        delta["collected"] = list(curr.collected)  # Small cumulative ID list
    if prev.level != curr.level:
        delta["level"] = curr.level
    if prev.mode != curr.mode:
        delta["mode"] = curr.mode
    if prev.phase != curr.phase:
        delta["phase"] = curr.phase
    if prev.round_timer != curr.round_timer:
        delta["round_timer"] = curr.round_timer
    if prev.round_elapsed != curr.round_elapsed:
        delta["round_elapsed"] = curr.round_elapsed
    if prev.round_number != curr.round_number:
        delta["round_number"] = curr.round_number
    if prev.winner_id != curr.winner_id:
        delta["winner_id"] = curr.winner_id
    if prev.finished_players != curr.finished_players:
        delta["finished_players"] = list(curr.finished_players)
    if prev.finish_times != curr.finish_times:
        delta["finish_times"] = dict(curr.finish_times)
    if prev.next_level != curr.next_level:
        delta["next_level"] = curr.next_level
    if prev.host_id != curr.host_id:
        delta["host_id"] = curr.host_id
    if prev.session_wins != curr.session_wins:
        delta["session_wins"] = dict(curr.session_wins)
    if prev.hazard_clock != curr.hazard_clock:
        delta["hazard_clock"] = curr.hazard_clock
    if prev.crumbles != curr.crumbles:
        delta["crumbles"] = [list(c) for c in curr.crumbles]  # Changes only when a block cracks or is back
    if prev.banners != curr.banners:
        delta["banners"] = list(curr.banners)

    # 2. Entities (Players) - ID-based matching (MP-02)
    players_delta = compute_entity_list_delta(prev.players, curr.players)
    if players_delta:
        delta.update({"players_" + k: v for k, v in players_delta.items()})

    # 3. Enemies - ID-based matching (MP-02)
    enemies_delta = compute_entity_list_delta(prev.enemies, curr.enemies)
    if enemies_delta:
        delta.update({"enemies_" + k: v for k, v in enemies_delta.items()})

    # 4. Projectiles - ID-based matching (MP-02)
    projectiles_delta = compute_projectile_list_delta(prev.projectiles, curr.projectiles)
    if projectiles_delta:
        delta.update({"projectiles_" + k: v for k, v in projectiles_delta.items()})

    return delta


def compute_entity_list_delta(prev_list: List[EntitySnapshot], curr_list: List[EntitySnapshot]) -> Dict[str, Any]:
    """Compute delta for entity list using ID-based matching."""
    if prev_list is curr_list or (not prev_list and not curr_list):
        return {}
    result: Dict[str, Any] = {}

    prev_by_id = {e.id: e for e in prev_list}
    added: List[Dict[str, Any]] = []
    changed: Dict[int, Dict[str, Any]] = {}

    for curr_e in curr_list:
        eid = curr_e.id
        prev_e = prev_by_id.pop(eid, None)
        if prev_e is None:
            added.append(asdict_shallow(curr_e))
        elif prev_e is not curr_e:
            diff = diff_entity(prev_e, curr_e)
            if diff:
                changed[eid] = diff

    if added:
        result["added"] = added
    if prev_by_id:
        result["removed"] = list(prev_by_id.keys())
    if changed:
        result["diff"] = changed

    return result


def compute_projectile_list_delta(
    prev_list: List[ProjectileSnapshot], curr_list: List[ProjectileSnapshot]
) -> Dict[str, Any]:
    """Compute delta for projectile list using ID-based matching."""
    if prev_list is curr_list or (not prev_list and not curr_list):
        return {}
    result: Dict[str, Any] = {}

    prev_by_id = {p.id: p for p in prev_list}
    added: List[Dict[str, Any]] = []
    changed: Dict[int, Dict[str, Any]] = {}

    for curr_p in curr_list:
        pid = curr_p.id
        prev_p = prev_by_id.pop(pid, None)
        if prev_p is None:
            added.append(asdict_shallow(curr_p))
        elif prev_p is not curr_p:
            diff = diff_projectile(prev_p, curr_p)
            if diff:
                changed[pid] = diff

    if added:
        result["added"] = added
    if prev_by_id:
        result["removed"] = list(prev_by_id.keys())
    if changed:
        result["diff"] = changed

    return result


def apply_delta(base: SimulationSnapshot, delta: Dict[str, Any]) -> SimulationSnapshot:
    """
    Applies a delta to a base snapshot to produce a new snapshot.

    Handles ID-based entity matching (MP-02) with added/removed/diff keys.
    """
    # Globals
    tick = delta.get("tick", base.tick)
    score = delta.get("score", base.score)
    dead_count = delta.get("dead_count", base.dead_count)
    transition = delta.get("transition", base.transition)
    rng_state = delta.get("rng_state", base.rng_state)
    collected = list(delta.get("collected", base.collected))
    level = delta.get("level", base.level)
    mode = delta.get("mode", base.mode)
    phase = delta.get("phase", base.phase)
    round_timer = delta.get("round_timer", base.round_timer)
    round_elapsed = delta.get("round_elapsed", base.round_elapsed)
    round_number = delta.get("round_number", base.round_number)
    winner_id = delta["winner_id"] if "winner_id" in delta else base.winner_id
    finished_players = list(delta.get("finished_players", base.finished_players))
    finish_times = dict(delta.get("finish_times", base.finish_times))
    next_level = delta["next_level"] if "next_level" in delta else base.next_level
    host_id = delta["host_id"] if "host_id" in delta else base.host_id
    session_wins = dict(delta.get("session_wins", base.session_wins))
    hazard_clock = delta.get("hazard_clock", base.hazard_clock)
    crumbles = [list(c) for c in delta.get("crumbles", base.crumbles)]
    banners = list(delta.get("banners", base.banners))

    # Players - ID-based delta (MP-02)
    players = apply_entity_list_delta(base.players, delta, "players_")

    # Enemies - ID-based delta (MP-02)
    enemies = apply_entity_list_delta(base.enemies, delta, "enemies_")

    # Projectiles - ID-based delta (MP-02)
    projectiles = apply_projectile_list_delta(base.projectiles, delta, "projectiles_")

    return SimulationSnapshot(
        tick=tick,
        rng_state=rng_state,
        players=players,
        enemies=enemies,
        projectiles=projectiles,
        score=score,
        dead_count=dead_count,
        transition=transition,
        collected=collected,
        level=level,
        mode=mode,
        phase=phase,
        round_timer=round_timer,
        round_elapsed=round_elapsed,
        round_number=round_number,
        winner_id=winner_id,
        finished_players=finished_players,
        finish_times=finish_times,
        next_level=next_level,
        host_id=host_id,
        session_wins=session_wins,
        hazard_clock=hazard_clock,
        crumbles=crumbles,
        banners=banners,
    )


def apply_entity_list_delta(
    base_list: List[EntitySnapshot], delta: Dict[str, Any], prefix: str
) -> List[EntitySnapshot]:
    """Apply ID-based delta to entity list (copy-on-write for unchanged entities)."""
    removed_ids = delta.get(prefix + "removed")
    diffs = delta.get(prefix + "diff")
    added = delta.get(prefix + "added")
    if not removed_ids and not diffs and not added:
        return list(base_list)

    by_id = {e.id: e for e in base_list}

    # Remove entities
    if removed_ids:
        for eid in removed_ids:
            by_id.pop(eid, None)

    # Apply diffs only to entities that actually changed (copy-on-write)
    if diffs:
        for eid_str, changes in diffs.items():
            eid = int(eid_str) if isinstance(eid_str, str) else eid_str
            existing = by_id.get(eid)
            if existing is not None:
                cloned = copy_entity(existing)
                apply_entity_diff(cloned, changes)
                by_id[eid] = cloned

    # Add new entities
    if added:
        for entity_data in added:
            entity = EntitySnapshot(**entity_data)
            by_id[entity.id] = entity

    return list(by_id.values())


def apply_projectile_list_delta(
    base_list: List[ProjectileSnapshot], delta: Dict[str, Any], prefix: str
) -> List[ProjectileSnapshot]:
    """Apply ID-based delta to projectile list (copy-on-write)."""
    removed_ids = delta.get(prefix + "removed")
    diffs = delta.get(prefix + "diff")
    added = delta.get(prefix + "added")
    if not removed_ids and not diffs and not added:
        return list(base_list)

    by_id = {p.id: p for p in base_list}

    # Remove projectiles
    if removed_ids:
        for pid in removed_ids:
            by_id.pop(pid, None)

    # Apply diffs to existing projectiles (copy-on-write)
    if diffs:
        for pid_str, changes in diffs.items():
            pid = int(pid_str) if isinstance(pid_str, str) else pid_str
            existing = by_id.get(pid)
            if existing is not None:
                cloned = copy_projectile(existing)
                apply_projectile_diff(cloned, changes)
                by_id[pid] = cloned

    # Add new projectiles
    if added:
        for proj_data in added:
            proj = ProjectileSnapshot(**proj_data)
            by_id[proj.id] = proj

    return list(by_id.values())


# --- Helpers ---


def asdict_shallow(obj):
    if isinstance(obj, EntitySnapshot) and obj.type == "enemy":
        return {
            "type": obj.type,
            "id": obj.id,
            "pos": list(obj.pos),
            "velocity": list(obj.velocity),
            "flip": obj.flip,
            "action": obj.action,
            "walking": obj.walking,
            "kind": obj.kind,
        }
    return obj.__dict__.copy()


def copy_entity(e: EntitySnapshot) -> EntitySnapshot:
    # Fast path for enemies: only 8 fields are ever non-default
    if e.type == "enemy":
        return EntitySnapshot(
            type="enemy",
            id=e.id,
            pos=list(e.pos),
            velocity=list(e.velocity),
            flip=e.flip,
            action=e.action,
            walking=e.walking,
            kind=e.kind,
        )
    # Dataclass, mutable fields (lists) need copy
    return EntitySnapshot(
        type=e.type,
        id=e.id,
        pos=list(e.pos),
        velocity=list(e.velocity),
        flip=e.flip,
        action=e.action,
        owner_id=e.owner_id,
        lives=e.lives,
        air_time=e.air_time,
        jumps=e.jumps,
        wall_slide=e.wall_slide,
        dashing=e.dashing,
        shoot_cooldown=e.shoot_cooldown,
        walking=e.walking,
        kind=e.kind,
        coins=e.coins,
        ammo=e.ammo,
        breath=e.breath,
        swim_cooldown=e.swim_cooldown,
        kick_side=e.kick_side,
        kick_y=e.kick_y,
        invulnerable=e.invulnerable,
        weapon=e.weapon,
        grapple_point=list(e.grapple_point) if e.grapple_point is not None else None,
        grapple_frames=e.grapple_frames,
        name=e.name,
        skin=e.skin,
        gear=e.gear,
        air_jumps=e.air_jumps,
        shield_ready=e.shield_ready,
        shield_rearm=e.shield_rearm,
        shield_charges=e.shield_charges,
        star_timer=e.star_timer,
        blocks=[list(b) for b in e.blocks],
        pickups=[list(b) for b in e.pickups],
        bubble=e.bubble,
    )


def copy_projectile(p: ProjectileSnapshot) -> ProjectileSnapshot:
    return ProjectileSnapshot(
        id=p.id,
        pos=list(p.pos),
        velocity=p.velocity,
        timer=p.timer,
        owner=p.owner,
        owner_id=p.owner_id,
        vy=p.vy,
        gravity=p.gravity,
        kind=p.kind,
        max_range=p.max_range,
        traveled=p.traveled,
    )


def diff_entity(a: EntitySnapshot, b: EntitySnapshot) -> Dict[str, Any]:
    d: Dict[str, Any] = {}
    if a.pos != b.pos:
        d["pos"] = list(b.pos)  # Always send full vector if changed
    if a.velocity != b.velocity:
        d["velocity"] = list(b.velocity)
    if a.flip != b.flip:
        d["flip"] = b.flip
    if a.action != b.action:
        d["action"] = b.action
    if a.type == "enemy" and b.type == "enemy":
        if a.walking != b.walking:
            d["walking"] = b.walking
        if a.kind != b.kind:
            d["kind"] = b.kind
        return d
    if a.owner_id != b.owner_id:
        d["owner_id"] = b.owner_id
    if a.lives != b.lives:
        d["lives"] = b.lives
    if a.air_time != b.air_time:
        d["air_time"] = b.air_time
    if a.jumps != b.jumps:
        d["jumps"] = b.jumps
    if a.wall_slide != b.wall_slide:
        d["wall_slide"] = b.wall_slide
    if a.dashing != b.dashing:
        d["dashing"] = b.dashing
    if a.shoot_cooldown != b.shoot_cooldown:
        d["shoot_cooldown"] = b.shoot_cooldown
    if a.walking != b.walking:
        d["walking"] = b.walking
    if a.kind != b.kind:
        d["kind"] = b.kind
    if a.coins != b.coins:
        d["coins"] = b.coins
    if a.ammo != b.ammo:
        d["ammo"] = b.ammo
    if a.breath != b.breath:
        d["breath"] = b.breath
    if a.swim_cooldown != b.swim_cooldown:
        d["swim_cooldown"] = b.swim_cooldown
    if a.kick_side != b.kick_side:
        d["kick_side"] = b.kick_side
    if a.kick_y != b.kick_y:
        d["kick_y"] = b.kick_y
    if a.invulnerable != b.invulnerable:
        d["invulnerable"] = b.invulnerable
    if a.weapon != b.weapon:
        d["weapon"] = b.weapon
    if a.grapple_point != b.grapple_point:
        d["grapple_point"] = list(b.grapple_point) if b.grapple_point is not None else None
    if a.grapple_frames != b.grapple_frames:
        d["grapple_frames"] = b.grapple_frames
    if a.name != b.name:
        d["name"] = b.name
    if a.skin != b.skin:
        d["skin"] = b.skin
    if a.gear != b.gear:
        d["gear"] = b.gear
    if a.air_jumps != b.air_jumps:
        d["air_jumps"] = b.air_jumps
    if a.shield_ready != b.shield_ready:
        d["shield_ready"] = b.shield_ready
    if a.shield_rearm != b.shield_rearm:
        d["shield_rearm"] = b.shield_rearm
    if a.shield_charges != b.shield_charges:
        d["shield_charges"] = b.shield_charges
    if a.star_timer != b.star_timer:
        d["star_timer"] = b.star_timer
    if a.blocks != b.blocks:
        d["blocks"] = [list(x) for x in b.blocks]
    if a.pickups != b.pickups:
        d["pickups"] = [list(x) for x in b.pickups]
    if a.bubble != b.bubble:
        d["bubble"] = b.bubble
    return d


def apply_entity_diff(e: EntitySnapshot, diff: Dict[str, Any]):
    for k, v in diff.items():
        setattr(e, k, v)


def diff_projectile(a: ProjectileSnapshot, b: ProjectileSnapshot) -> Dict[str, Any]:
    d = {}
    if a.pos != b.pos:
        d["pos"] = list(b.pos)
    if a.velocity != b.velocity:
        d["velocity"] = b.velocity
    if a.timer != b.timer:
        d["timer"] = b.timer
    if a.owner != b.owner:  # a sword parry turns an enemy's shot into the player's
        d["owner"] = b.owner
    if a.owner_id != b.owner_id:
        d["owner_id"] = b.owner_id
    if a.vy != b.vy:
        d["vy"] = b.vy
    if a.max_range != b.max_range:
        d["max_range"] = b.max_range
    if a.traveled != b.traveled:
        d["traveled"] = b.traveled
    # gravity and kind are constant
    return d


def apply_projectile_diff(p: ProjectileSnapshot, diff: Dict[str, Any]):
    for k, v in diff.items():
        setattr(p, k, v)
