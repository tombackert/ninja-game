"""How high a wall jump lifts: a wall is good for one full kick.

A dash carries the player back to the wall they just kicked off before they
have lost the height, so wall jump after wall jump would climb any wall. So the
first kick is remembered, by the side the wall is on (`kick_side`, -1 left, 1
right) and its height (`kick_y`). A wall jump on that side from there or lower
has its full lift, one from higher up only what is left of the first one's.

The walls are fresh again (`kick_side` 0) once the player slides on the other
side, lands, swims or is lifted by something else (an air jump, a grapple, a
stomp, a spring). Not by another wall on the same side: a wall with notches is
many of those. Falling back to the wall without a dash ends below the kick, so
the rule only ever shows after a dash back.

Shared by the player, the level tools' replica (tools/worlds/physics.py) and the
Shadow Duel.
"""

from __future__ import annotations

import math

from scripts.constants import GRAVITY_ACCEL, WALL_JUMP_VERTICAL_VEL


more = 0  # the trial: px above the first kick that still have a full one (T in tools/play.py)


def kick(y: float, vy: float, kick_side: int, kick_y: int) -> tuple[float, int]:
    """A wall jump at height `y` (px, down is positive) and vertical speed `vy`:
    the new vertical speed and the `kick_y` to remember."""
    if not kick_side:
        return WALL_JUMP_VERTICAL_VEL, math.floor(y)
    top = kick_y - more
    if y >= top:
        return WALL_JUMP_VERTICAL_VEL, kick_y
    left = WALL_JUMP_VERTICAL_VEL**2 - 2 * GRAVITY_ACCEL * (top - y)
    return min(vy, -math.sqrt(left) if left > 0 else 0.0), kick_y  # never slows a rise
