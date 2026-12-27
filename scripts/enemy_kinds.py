"""Enemy kinds: the difficulty dial of a level is which enemies stand where.

Every enemy of a kind behaves the same in every level (no scaling with the
level number, as in Super Mario Bros.): a level gets harder by placing
harder kinds, more of them, or in worse spots. The kind is stored in the
map as the variant of the enemy's spawner tile, so old maps (variant 1)
keep their classic gunner and the editor places a kind by its spawner
image (data/images/tiles/spawners/<variant>.png).

    variant  kind    threat
    1        gunner  wanders, stops and fires along its line of sight
    2        patrol  walks its platform edge to edge, kills on touch, no gun
    3        turret  stands, turns to the player, fires on a fixed beat
    4        chaser  wakes when the player comes near and runs at them, kills on touch
    5        jumper  hops along its platform, kills on touch: no jumping over it
    6        thrower paces a few tiles to and fro, throws ninja stars in an arc
                     aimed at the player, on a fixed beat

"Kills on touch" means a hit like a bullet's: a life lost (Player.take_hit),
the player thrown back and blinking for a moment, no respawn. A dash kills
every kind, and so does landing on it from above, which bounces the player
up a little (Player.stomp): a touch hurts only from the side or below.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EnemyKind:
    name: str
    variant: int  # spawner variant in the map
    policy: str  # behavior (scripts/ai/behaviors.py)
    speed: float = 0.0  # px per frame while walking
    bullet_speed: float = 0.0  # px per frame; 0: carries no gun
    sight_x: int = 0  # reach: notices and attacks a player inside the ellipse this wide (px, half its width) ...
    sight_y: int = 0  # ... and this high (half its height), see `sees`
    max_range: float | None = None  # px a shot flies before it fizzles out; None: no limit
    fire_period: int = 0  # turret: frames between shots
    contact: bool = False  # touching it costs a life (unless dashing)
    hop_period: int = 0  # jumper: frames on the ground between hops
    hop_velocity: float = 0.0  # jumper: vertical speed of a hop
    projectile: str = "bullet"  # what it fires: "bullet" (straight, from a gun) or "star" (thrown in an arc)
    throw_vy: float = 0.0  # thrower: upward speed a star leaves the hand with
    throw_gravity: float = 0.0  # thrower: a star's gravity per frame
    pace: int = 0  # thrower: px it walks to either side of where it spawned

    @property
    def armed(self) -> bool:
        return self.bullet_speed > 0

    def sees(self, dx: float, dy: float, reach: float = 1.0) -> bool:
        """A player dx, dy px away is inside this kind's reach: an ellipse around
        the enemy, `reach` times its size."""
        a, b = self.sight_x, self.sight_y
        return (dx * b) ** 2 + (dy * a) ** 2 < (reach * a * b) ** 2


# Every reach fits into the closest view (settings.CAMERA_ZOOM_SIZES "closer":
# 176 px to either side of the player, 99 px up and down), so whatever attacks
# is in the picture. The ellipse of a gun is flat, as its bullets fly level: far
# off it fires only at a player on its own height, whom the shot can hit, close
# by also at one a ledge higher or lower.
SIGHT_X = 160
# A bullet flies as far as its shooter sees: it still reaches a player who stands
# where the enemy opens fire, and hits nobody further off.
BULLET_RANGE = SIGHT_X

GUNNER = EnemyKind(
    "gunner", 1, "gunner", speed=0.6, bullet_speed=1.9, sight_x=SIGHT_X, sight_y=24, max_range=BULLET_RANGE
)
PATROL = EnemyKind("patrol", 2, "patrol", speed=0.6, contact=True)
TURRET = EnemyKind(
    "turret", 3, "turret", bullet_speed=2.2, sight_x=SIGHT_X, sight_y=32, max_range=BULLET_RANGE, fire_period=96
)
CHASER = EnemyKind("chaser", 4, "chaser", speed=1.0, sight_x=144, sight_y=48, contact=True)
JUMPER = EnemyKind("jumper", 5, "jumper", speed=0.7, contact=True, hop_period=50, hop_velocity=-2.6)
# A turret on its feet: paces 5 tiles (2.5 to either side) and lobs stars over
# cover, so a ledge above or below it is no shelter: its ellipse is the
# highest. bullet_speed caps how fast a star flies sideways; it only throws at a
# player it can reach. The longest arc to a player in its reach is 178 px, so a
# star that misses ends soon after and does not fall on across the level.
THROWER = EnemyKind(
    "thrower",
    6,
    "thrower",
    speed=0.45,
    bullet_speed=3.0,
    sight_x=144,
    sight_y=96,
    max_range=192,
    fire_period=110,
    projectile="star",
    throw_vy=-2.2,
    throw_gravity=0.08,
    pace=40,
)

KINDS = {k.name: k for k in (GUNNER, PATROL, TURRET, CHASER, JUMPER, THROWER)}
BY_VARIANT = {k.variant: k for k in KINDS.values()}
ENEMY_VARIANTS = tuple(sorted(BY_VARIANT))
DEFAULT = GUNNER

# Tilemap.extract ids of every spawner: the player's (0) and each enemy kind's
SPAWNER_IDS = [("spawners", 0)] + [("spawners", v) for v in ENEMY_VARIANTS]

# Shot spacing within a cluster (backlog): an armed enemy holds its fire
# while another one this close fired within the last CLUSTER_HOLD frames.
CLUSTER_RADIUS = 80
CLUSTER_HOLD = 40


def kind_for_variant(variant: int) -> EnemyKind:
    """Kind of an enemy spawner variant (unknown variants: the classic gunner)."""
    return BY_VARIANT.get(variant, DEFAULT)


def get_kind(kind: "str | EnemyKind | None") -> EnemyKind:
    if isinstance(kind, EnemyKind):
        return kind
    if kind is None:
        return DEFAULT
    if kind not in KINDS:
        raise ValueError(f"unknown enemy kind {kind!r} (known: {', '.join(KINDS)})")
    return KINDS[kind]
