from dataclasses import dataclass, field
import math
from typing import Any, List, Tuple, Dict

from scripts.constants import BREATH_FRAMES
from scripts.rng_service import RNGService


def _int_attr(obj: Any, name: str, default: int = 0) -> int:
    """Read an optional int attribute; non-int values (mocks) become `default`."""
    value = getattr(obj, name, default)
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def _bool_attr(obj: Any, name: str, default: bool = False) -> bool:
    """Read an optional bool attribute; non-bool values (mocks) become `default`."""
    value = getattr(obj, name, default)
    return value if isinstance(value, bool) else default


def _weapon_of(player: Any) -> str:
    """The weapon a player holds (run powerup; "" without one)."""
    weapon = getattr(player, "run_weapon", "")
    return weapon if isinstance(weapon, str) and weapon != "Default" else ""


def _gear_of(player: Any) -> str:
    """The gear a player wears (run powerup; "None" if unset)."""
    gear = getattr(player, "run_gear", "None")
    return gear if isinstance(gear, str) and gear else "None"


def _blocks_of(game: Any, player_id: int) -> Tuple[List[List[int]], List[List[Any]]]:
    """A multiplayer player's own Item Blocks: the ones they opened and the
    pickups waiting for them (scripts/item_blocks.py, PlayerItemBlocks)."""
    blocks = getattr(game, "item_blocks", None)
    opened_by = getattr(blocks, "opened_by", None)
    pickups_of = getattr(blocks, "pickups_of", None)
    if not callable(opened_by) or not callable(pickups_of):
        return [], []
    return opened_by(player_id), pickups_of(player_id)


def _grapple_of(player: Any) -> List[float] | None:
    point = getattr(player, "grapple_point", None)
    return [float(point[0]), float(point[1])] if isinstance(point, (list, tuple)) else None


@dataclass
class EntitySnapshot:
    type: str
    id: int
    pos: List[float]
    velocity: List[float]
    flip: bool
    action: str
    owner_id: int | None = None  # Player ID who controls this entity (for multiplayer authority)
    lives: int = 0  # Player specific
    air_time: int = 0
    jumps: int = 0
    wall_slide: bool = False
    dashing: int = 0
    shoot_cooldown: int = 0
    walking: int = 0  # Enemy specific
    kind: str = ""  # Enemy specific: its kind (scripts/enemy_kinds.py)
    coins: int = 0  # Player specific (multiplayer score)
    ammo: int = 0  # Player specific: shots / stars left of the held run weapon
    breath: int = BREATH_FRAMES  # Player specific (water world)
    swim_cooldown: int = 0  # Player specific (water world)
    kick_side: int = 0  # Player specific: the first wall kick's side and height (scripts/wall_kick.py)
    kick_y: int = 0
    invulnerable: int = 0  # Player specific: frames left blinking after a hit
    weapon: str = ""  # Player specific: the run weapon they hold ("" = none)
    grapple_point: List[float] | None = None  # Player specific: active grapple anchor
    grapple_frames: int = 0  # Player specific: frames spent in the current pull
    name: str = ""  # Player specific (multiplayer): display name
    skin: int = 0  # Player specific (multiplayer): equipped skin index
    gear: str = "None"  # Player specific: the run gear they wear
    air_jumps: int = 0  # Player specific: Moon Boots mid-air jumps remaining
    shield_ready: bool = False  # Player specific: Shield bubble currently armed
    shield_rearm: int = 0  # Player specific: frames until Shield re-arms
    shield_charges: int = 0  # Player specific: remaining shield charges (run powerup)
    star_timer: int = 0  # Player specific: frames of Super Star left
    blocks: List[List[int]] = field(default_factory=list)  # Player specific (multiplayer): own opened Item Blocks
    pickups: List[List[Any]] = field(default_factory=list)  # Player specific (multiplayer): own [tx, ty, kind] waiting
    bubble: bool = False  # Player specific (co-op): floats back to the team (scripts/bubble.py)


@dataclass
class ProjectileSnapshot:
    id: int  # Unique projectile ID for network sync
    pos: List[float]
    velocity: float
    timer: float
    owner: str
    owner_id: int | None = None  # Player ID who fired this projectile
    vy: float = 0.0  # vertical speed (arcing projectiles: thrown stars)
    gravity: float = 0.0
    kind: str = "bullet"  # "bullet" or "star" (drawn spinning)
    max_range: float | None = None  # px it may fly (None: no limit) ...
    traveled: float = 0.0  # ... and has flown


@dataclass
class SimulationSnapshot:
    tick: int
    rng_state: Tuple[Any, ...]
    players: List[EntitySnapshot] = field(default_factory=list)
    enemies: List[EntitySnapshot] = field(default_factory=list)
    projectiles: List[ProjectileSnapshot] = field(default_factory=list)
    score: int = 0
    dead_count: int = 0
    transition: int = 0
    # IDs of collectables picked up so far this level (cumulative, multiplayer)
    collected: List[int] = field(default_factory=list)
    # Authoritative multiplayer round loop state
    level: int = 0
    mode: str = "race"  # "race" | "coop"
    phase: str = "playing"  # "lobby" | "countdown" | "playing" | "finished"
    round_timer: int = 0  # ticks left in countdown or finish results screen
    round_elapsed: int = 0  # ticks played in the current round
    round_number: int = 1  # increments on every level transition
    winner_id: int | None = None  # winning player id in race mode (None in coop)
    finished_players: List[int] = field(default_factory=list)
    finish_times: Dict[str, int] = field(default_factory=dict)  # str(player_id) -> ticks
    next_level: int | None = None
    host_id: int | None = None  # authoritative player ID of the session host
    session_wins: Dict[str, int] = field(default_factory=dict)  # str(player_id) -> wins/clears
    hazard_clock: int = 0  # deterministic clock of HazardSystem (flames, moving platforms, saws)
    # Crumbling blocks stepped on: [index into HazardSystem.crumble_keys, tick it cracked]
    crumbles: List[List[int]] = field(default_factory=list)
    # Hoisted checkpoint banners: indices into the level's checkpoints (co-op, where they count for the team)
    banners: List[int] = field(default_factory=list)


class SnapshotService:
    @staticmethod
    def capture(
        game,
        optimized: bool = False,
        include_rng: bool = True,
        network: bool = False,
    ) -> SimulationSnapshot:
        """Capture the current simulation state.

        Args:
            game: Game-like object with players/enemies/projectiles.
            optimized: Skip enemies, projectiles and RNG (fast player-only capture).
            include_rng: Capture RNG state. Network snapshots set this to False —
                the Mersenne state is ~5KB of JSON and clients never restore it.
            network: Compact enemy state for network transmission (suppresses
                sub-pixel grounded floor-bounce oscillation and unused AI timers
                so stationary enemies produce zero delta traffic).
        """
        rng_state = () if (optimized or not include_rng) else RNGService.get().get_state()

        # Capture Players (Always needed)
        players: List[EntitySnapshot] = []
        for p in game.players:
            # Handle both property and direct attribute for lives during migration
            lives_val = getattr(p, "lives", getattr(p, "lifes", 0))
            opened, waiting = _blocks_of(game, p.id)
            player_snap = EntitySnapshot(
                type="player",
                id=p.id,
                pos=list(p.pos),
                velocity=list(p.velocity),
                flip=p.flip,
                action=p.action,
                owner_id=p.id,  # Players own themselves
                lives=lives_val,
                air_time=p.air_time,
                jumps=p.jumps,
                wall_slide=p.wall_slide,
                dashing=p.dashing,
                shoot_cooldown=p.shoot_cooldown,
                coins=_int_attr(p, "mp_coins"),
                ammo=_int_attr(p, "run_ammo"),
                breath=_int_attr(p, "breath", BREATH_FRAMES),
                swim_cooldown=_int_attr(p, "swim_cooldown"),
                kick_side=_int_attr(p, "kick_side"),
                kick_y=_int_attr(p, "kick_y"),
                invulnerable=_int_attr(p, "invulnerable"),
                weapon=_weapon_of(p),
                grapple_point=_grapple_of(p),
                grapple_frames=_int_attr(p, "grapple_frames"),
                name=str(getattr(p, "mp_name", "") or ""),
                skin=_int_attr(p, "skin"),
                gear=_gear_of(p),
                air_jumps=_int_attr(p, "air_jumps"),
                shield_ready=_bool_attr(p, "shield_ready"),
                shield_rearm=_int_attr(p, "shield_rearm"),
                shield_charges=_int_attr(p, "run_shield"),
                star_timer=_int_attr(p, "star_timer"),
                blocks=opened,
                pickups=waiting,
                bubble=_bool_attr(p, "bubble"),
            )
            players.append(player_snap)

        # Capture Enemies (Skip if optimized)
        enemies: List[EntitySnapshot] = []
        if not optimized and game.enemies:
            _floor = math.floor
            _round = round
            _append_e = enemies.append
            if network:
                for e in game.enemies:
                    pos = e.pos
                    vel = e.velocity
                    ex = _round(float(pos[0]), 1)
                    ey_raw = float(pos[1])
                    evx = _round(float(vel[0]), 1)
                    evy_raw = float(vel[1])
                    # Stationary grounded enemies oscillate y by 0.0 -> 0.1 -> 0.3 -> 0.6 -> 0.0
                    # because pygame.Rect truncates pos[1] to int; collapse that no-op bounce
                    # so idle enemies produce zero delta traffic.
                    ey_floor = _floor(ey_raw)
                    if 0.0 <= evy_raw <= 0.45 and (ey_raw - ey_floor) < 0.95:
                        ey = float(ey_floor)
                        evy = 0.0
                    else:
                        ey = _round(ey_raw, 1)
                        evy = _round(evy_raw, 1)
                    kind_obj = getattr(e, "kind", None)
                    _append_e(
                        EntitySnapshot(
                            type="enemy",
                            id=e.id,
                            pos=[ex, ey],
                            velocity=[evx, evy],
                            flip=e.flip,
                            action=e.action,
                            owner_id=None,
                            walking=0,
                            kind=kind_obj.name if kind_obj is not None else "",
                        )
                    )
            else:
                for e in game.enemies:
                    kind_obj = getattr(e, "kind", None)
                    _append_e(
                        EntitySnapshot(
                            type="enemy",
                            id=e.id,
                            pos=list(e.pos),
                            velocity=list(e.velocity),
                            flip=e.flip,
                            action=e.action,
                            owner_id=None,
                            walking=e.walking,
                            kind=kind_obj.name if kind_obj is not None else "",
                        )
                    )

        # Capture Projectiles (Skip if optimized)
        projectiles: List[ProjectileSnapshot] = []
        if not optimized and hasattr(game, "projectiles"):
            # Iterate over the system (yields dicts)
            for p in game.projectiles:
                proj_snap = ProjectileSnapshot(
                    id=p.get("id", 0),
                    pos=list(p["pos"]),
                    velocity=p["vel"][0],
                    timer=p["age"],
                    owner=p["owner"],
                    owner_id=p.get("owner_id"),
                    vy=p["vel"][1],
                    gravity=p.get("gravity", 0.0),
                    kind=p.get("kind", "bullet"),
                    max_range=p.get("max_range"),
                    traveled=p.get("traveled", 0.0),
                )
                projectiles.append(proj_snap)

        raw_level = getattr(game, "level", 0)
        level_val = raw_level if isinstance(raw_level, int) else 0
        raw_mode = getattr(game, "mode", "race")
        mode_val = raw_mode if isinstance(raw_mode, str) else "race"
        raw_phase = getattr(game, "phase", "playing")
        phase_val = raw_phase if isinstance(raw_phase, str) else "playing"
        raw_winner = getattr(game, "winner_id", None)
        winner_val = raw_winner if isinstance(raw_winner, int) else None
        raw_next = getattr(game, "next_level", None)
        next_val = raw_next if isinstance(raw_next, int) else None
        raw_finish_times = getattr(game, "finish_times", None)
        finish_times_val = (
            {str(k): int(v) for k, v in raw_finish_times.items()} if isinstance(raw_finish_times, dict) else {}
        )
        raw_finished = getattr(game, "finished_players", None)
        finished_val = [int(pid) for pid in raw_finished] if isinstance(raw_finished, list) else []
        raw_host_id = getattr(game, "host_id", None)
        host_id_val = raw_host_id if isinstance(raw_host_id, int) else None
        raw_session_wins = getattr(game, "session_wins", None)
        session_wins_val = (
            {str(k): int(v) for k, v in raw_session_wins.items()} if isinstance(raw_session_wins, dict) else {}
        )

        hazards_obj = getattr(game, "hazards", None)
        hazard_clock_val = _int_attr(hazards_obj, "clock", 0) if hazards_obj is not None else 0
        crumble_state = getattr(hazards_obj, "crumble_state", None)
        crumbles_val = crumble_state() if callable(crumble_state) else []
        checkpoints = getattr(game, "checkpoints", ()) if mode_val == "coop" else ()

        return SimulationSnapshot(
            tick=getattr(game, "tick", 0),
            rng_state=rng_state,
            players=players,
            enemies=enemies,
            projectiles=projectiles,
            score=game.cm.coins if hasattr(game, "cm") else 0,
            dead_count=game.dead,
            transition=game.transition,
            collected=list(getattr(game, "collected_ids", [])),
            level=level_val,
            mode=mode_val,
            phase=phase_val,
            round_timer=_int_attr(game, "round_timer"),
            round_elapsed=_int_attr(game, "round_elapsed"),
            round_number=_int_attr(game, "round_number", 1),
            winner_id=winner_val,
            finished_players=finished_val,
            finish_times=finish_times_val,
            next_level=next_val,
            host_id=host_id_val,
            session_wins=session_wins_val,
            hazard_clock=hazard_clock_val,
            crumbles=crumbles_val,
            banners=[i for i, cp in enumerate(checkpoints) if cp.hoisted],
        )

    @staticmethod
    def restore(game, snapshot: SimulationSnapshot) -> None:
        # Restore RNG (only if captured)
        if snapshot.rng_state:
            RNGService.get().set_state(snapshot.rng_state)

        # Restore tick counter and deterministic hazard clock
        if hasattr(game, "tick"):
            game.tick = snapshot.tick
        hazards = getattr(game, "hazards", None)
        if hazards is not None and hasattr(hazards, "sync_clock"):
            hazards.sync_clock(snapshot.hazard_clock)
        if hazards is not None and hasattr(hazards, "load_crumble_state"):
            hazards.load_crumble_state(snapshot.crumbles)
            hazards.settle_crumbles()

        # Restore Globals
        game.dead = snapshot.dead_count
        game.transition = snapshot.transition
        if hasattr(game, "cm"):
            game.cm.coins = snapshot.score

        # Restore Players
        for i, p_snap in enumerate(snapshot.players):
            if i < len(game.players):
                p = game.players[i]
                p.pos = list(p_snap.pos)
                p.velocity = list(p_snap.velocity)
                p.flip = p_snap.flip
                p.set_action(p_snap.action)
                # Set lives (using canonical setter)
                p.lives = p_snap.lives
                p.air_time = p_snap.air_time
                p.jumps = p_snap.jumps
                p.wall_slide = p_snap.wall_slide
                p.dashing = p_snap.dashing
                p.shoot_cooldown = p_snap.shoot_cooldown
                p.breath = p_snap.breath
                p.swim_cooldown = p_snap.swim_cooldown
                p.kick_side, p.kick_y = p_snap.kick_side, p_snap.kick_y
                p.invulnerable = p_snap.invulnerable
                p.grapple_point = list(p_snap.grapple_point) if p_snap.grapple_point else None
                p.grapple_frames = p_snap.grapple_frames
                p.air_jumps = p_snap.air_jumps
                p.shield_ready = p_snap.shield_ready
                p.shield_rearm = p_snap.shield_rearm

        # Restore Enemies
        for i, e_snap in enumerate(snapshot.enemies):
            if i < len(game.enemies):
                e = game.enemies[i]
                e.pos = list(e_snap.pos)
                e.velocity = list(e_snap.velocity)
                e.flip = e_snap.flip
                e.set_action(e_snap.action)
                e.walking = e_snap.walking

        # Restore Projectiles
        if hasattr(game, "projectiles"):
            game.projectiles.clear()
            # Rehydrate dicts directly into the system's private list
            # to avoid side effects of spawn() (sparks/sounds).
            if hasattr(game.projectiles, "_projectiles"):
                for proj_snap in snapshot.projectiles:
                    proj = {
                        "id": proj_snap.id,
                        "pos": list(proj_snap.pos),
                        "vel": [proj_snap.velocity, proj_snap.vy],
                        "age": proj_snap.timer,
                        "owner": proj_snap.owner,
                        "owner_id": proj_snap.owner_id,
                        "gravity": proj_snap.gravity,
                        "kind": proj_snap.kind,
                        "max_range": proj_snap.max_range,
                        "traveled": proj_snap.traveled,
                    }
                    game.projectiles._projectiles.append(proj)

    @staticmethod
    def serialize(snapshot: SimulationSnapshot) -> Dict[str, Any]:
        """Fast direct dict serialization (avoids slow recursive dataclasses.asdict)."""
        return {
            "tick": snapshot.tick,
            "rng_state": snapshot.rng_state,
            "players": [
                {
                    "type": e.type,
                    "id": e.id,
                    "pos": list(e.pos),
                    "velocity": list(e.velocity),
                    "flip": e.flip,
                    "action": e.action,
                    "owner_id": e.owner_id,
                    "lives": e.lives,
                    "air_time": e.air_time,
                    "jumps": e.jumps,
                    "wall_slide": e.wall_slide,
                    "dashing": e.dashing,
                    "shoot_cooldown": e.shoot_cooldown,
                    "walking": e.walking,
                    "kind": e.kind,
                    "coins": e.coins,
                    "ammo": e.ammo,
                    "breath": e.breath,
                    "swim_cooldown": e.swim_cooldown,
                    "kick_side": e.kick_side,
                    "kick_y": e.kick_y,
                    "invulnerable": e.invulnerable,
                    "weapon": e.weapon,
                    "grapple_point": list(e.grapple_point) if e.grapple_point is not None else None,
                    "grapple_frames": e.grapple_frames,
                    "name": e.name,
                    "skin": e.skin,
                    "gear": e.gear,
                    "air_jumps": e.air_jumps,
                    "shield_ready": e.shield_ready,
                    "shield_rearm": e.shield_rearm,
                    "shield_charges": e.shield_charges,
                    "star_timer": e.star_timer,
                    "blocks": [list(b) for b in e.blocks],
                    "pickups": [list(b) for b in e.pickups],
                    "bubble": e.bubble,
                }
                for e in snapshot.players
            ],
            "enemies": [
                {
                    "type": e.type,
                    "id": e.id,
                    "pos": list(e.pos),
                    "velocity": list(e.velocity),
                    "flip": e.flip,
                    "action": e.action,
                    "walking": e.walking,
                    "kind": e.kind,
                }
                for e in snapshot.enemies
            ],
            "projectiles": [
                {
                    "id": p.id,
                    "pos": list(p.pos),
                    "velocity": p.velocity,
                    "timer": p.timer,
                    "owner": p.owner,
                    "owner_id": p.owner_id,
                    "vy": p.vy,
                    "gravity": p.gravity,
                    "kind": p.kind,
                    "max_range": p.max_range,
                    "traveled": p.traveled,
                }
                for p in snapshot.projectiles
            ],
            "score": snapshot.score,
            "dead_count": snapshot.dead_count,
            "transition": snapshot.transition,
            "collected": list(snapshot.collected),
            "level": snapshot.level,
            "mode": snapshot.mode,
            "phase": snapshot.phase,
            "round_timer": snapshot.round_timer,
            "round_elapsed": snapshot.round_elapsed,
            "round_number": snapshot.round_number,
            "winner_id": snapshot.winner_id,
            "finished_players": list(snapshot.finished_players),
            "finish_times": dict(snapshot.finish_times),
            "next_level": snapshot.next_level,
            "host_id": snapshot.host_id,
            "session_wins": dict(snapshot.session_wins),
            "hazard_clock": snapshot.hazard_clock,
            "crumbles": [list(c) for c in snapshot.crumbles],
            "banners": list(snapshot.banners),
        }

    @staticmethod
    def deserialize(data: Dict[str, Any]) -> SimulationSnapshot:
        # Reconstruct nested dataclasses
        players = [EntitySnapshot(**p) for p in data.get("players", [])]
        enemies = [EntitySnapshot(**e) for e in data.get("enemies", [])]
        projectiles = [ProjectileSnapshot(**p) for p in data.get("projectiles", [])]

        # Handle tuple conversion for rng_state if it came back as a list from JSON
        rng_state = data.get("rng_state")
        if isinstance(rng_state, list):
            # RNG state is (version, internal_state, gaussian_next)
            # internal_state is also a tuple/list.
            # We need to ensure deeply nested structure is tuple where expected?
            # python's random.setstate is picky.
            # format: (3, (val, val, ...), None)
            if len(rng_state) >= 2 and isinstance(rng_state[1], list):
                rng_state[1] = tuple(rng_state[1])
            rng_state = tuple(rng_state)
        if rng_state is None:
            rng_state = ()

        return SimulationSnapshot(
            tick=data.get("tick", 0),
            rng_state=rng_state,
            players=players,
            enemies=enemies,
            projectiles=projectiles,
            score=data.get("score", 0),
            dead_count=data.get("dead_count", 0),
            transition=data.get("transition", 0),
            collected=list(data.get("collected", [])),
            level=data.get("level", 0),
            mode=data.get("mode", "race"),
            phase=data.get("phase", "playing"),
            round_timer=data.get("round_timer", 0),
            round_elapsed=data.get("round_elapsed", 0),
            round_number=data.get("round_number", 1),
            winner_id=data.get("winner_id"),
            finished_players=list(data.get("finished_players", [])),
            finish_times={str(k): int(v) for k, v in data.get("finish_times", {}).items()},
            next_level=data.get("next_level"),
            host_id=data.get("host_id"),
            session_wins={str(k): int(v) for k, v in data.get("session_wins", {}).items()},
            hazard_clock=data.get("hazard_clock", data.get("round_elapsed", 0)),
            crumbles=[list(c) for c in data.get("crumbles", [])],
            banners=list(data.get("banners", [])),
        )
