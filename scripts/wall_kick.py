"""How high a wall jump lifts: one wall is good for one full kick.

Nothing else in the air gives height without end, but a dash carries the
player back to the wall they just kicked off before they have lost the height,
so wall jump after wall jump would climb any sheer wall. So a wall remembers
where it was first kicked: a wall jump from there or lower has its full lift,
one from higher up only what is left of the first one's height. The wall is
fresh again once the player lands, swims, touches another wall or is lifted by
something else (an air jump, a grapple, a stomp, a spring).

Falling back to the wall without a dash always ends below the last kick, so
this only ever shows after a dash back to the same wall. Shared by the player,
the level tools' replica (tools/worlds/physics.py) and the Shadow Duel.
"""

from __future__ import annotations

import math

from scripts.constants import GRAVITY_ACCEL, WALL_JUMP_VERTICAL_VEL


def kick_speed(y: float, vy: float, kick_y: int | None) -> float:
    """Vertical speed after a wall jump at height `y` (px, down is positive) at
    speed `vy`, off a wall first kicked at `kick_y` (None: a fresh one)."""
    if kick_y is None or y >= kick_y:
        return WALL_JUMP_VERTICAL_VEL
    left = WALL_JUMP_VERTICAL_VEL**2 - 2 * GRAVITY_ACCEL * (kick_y - y)
    return min(vy, -math.sqrt(left) if left > 0 else 0.0)  # never slows a rise
