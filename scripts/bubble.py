"""The co-op bubble: a fallen player floats back to the team instead of
restarting (as in New Super Mario Bros.).

In co-op, a player who dies while a teammate is still on the way goes into a
bubble. It comes in from the edge of the teammate's screen (or from where they
died, if that is in the picture), drifts slowly through walls to the nearest
teammate and hovers over their head. The player inside can steer it left and
right, and a jump press pushes it toward the teammate. A teammate who touches
the bubble pops it, and the player goes on from there. Nothing hurts a player in
a bubble and they touch nothing: no coins, flags, checkpoints or enemies. When
nobody is left to pop it, the whole team starts again from the checkpoint.

The bubble key gets a player into one at any time, to be carried past something
too hard or out of a fall, and costs neither a life nor a powerup. The last one
on their feet cannot use it.

The server alone moves and pops bubbles (scripts/network/headless_game.py), once
per tick; clients draw them from the snapshots (`EntitySnapshot.bubble`), their
own included. This module holds the motion and the looks.
"""

from __future__ import annotations

import math
from typing import Any, Optional, Sequence

import pygame

from scripts.constants import BREATH_FRAMES

HOVER = 44  # px over the teammate's middle: within a jump, out of the way of a run
MIN_FRAMES = 45  # a fresh bubble does not pop yet, even right beside a teammate
SPEED = 0.9  # px per tick on the way through the picture: slow and steady
# The picture around the teammate, half its size (settings.CAMERA_ZOOM_SIZES): in
# the close view and in the wide one, with room for the bubble. It never gets
# further away than the edge of the wide one, and hurries into the close one.
CLOSE = (240 + 13, 135 + 13)
WIDE = (320 + 13, 180 + 13)
HURRY = 3.0
STEER = 0.9  # px per tick added by holding left or right
PUSH_FRAMES = 20  # a jump press heads for the teammate this long
PUSH_SPEED = 1.2
EASE = 0.12  # share of the way to the wanted velocity per tick
GRACE = 60  # frames nothing hits a player fresh out of a bubble
RADIUS = 13
POP_FRAMES = 18  # length of the popping animation


def enter(player: Any) -> None:
    """Put `player` into a bubble where they are."""
    player.bubble = True
    player.bubble_age = 0
    player.bubble_push = 0
    player.velocity = [0, 0]
    player.air_time = 0
    player.dashing = 0
    player.invulnerable = 0
    player.rolling = False
    player.roll_angle = 0.0
    player.wall_slide = False
    player.grapple_point = None
    player.grapple_frames = 0
    player.set_action("idle")


def leave(player: Any, pos: Sequence[float]) -> None:
    """Take `player` out of the bubble, standing at `pos`."""
    player.bubble = False
    player.pos = [pos[0], pos[1]]
    player.velocity = [0, 0]
    player.air_time = 0
    player.jumps = 1
    player.kick_y = None
    player.breath = BREATH_FRAMES


def nearest(player: Any, team: Sequence[Any]) -> Optional[Any]:
    """The teammate closest to `player`."""
    x, y = player.pos
    return min(team, key=lambda p: math.hypot(p.pos[0] - x, p.pos[1] - y), default=None)


def hover(mate: Any, tilemap: Any) -> int:
    """How high over `mate` a bubble waits: lower under a low ceiling, where a
    jump would not reach it (in a narrow tunnel it comes down to them)."""
    rect = mate.rect()
    for up in range(4, HOVER + 1, 4):
        if any(tilemap.solid_check((x, rect.top - up)) for x in (rect.left, rect.right - 1)):
            return up - 4
    return HOVER


def drift(player: Any, mate: Any, tilemap: Any, steer: float = 0, push: bool = False) -> None:
    """One tick of a bubble on its way to `mate`."""
    player.bubble_age += 1
    if push:
        player.bubble_push = PUSH_FRAMES
    pushing = player.bubble_push > 0
    if pushing:
        player.bubble_push -= 1
    player.pos = [min(max(player.pos[i], mate.pos[i] - WIDE[i]), mate.pos[i] + WIDE[i]) for i in (0, 1)]
    outside = any(abs(player.pos[i] - mate.pos[i]) > CLOSE[i] for i in (0, 1))
    dx = mate.pos[0] - player.pos[0]
    dy = mate.pos[1] - player.pos[1] - (0 if pushing else hover(mate, tilemap))
    if abs(dx) < 2 * RADIUS and mate.velocity[1] < 0:
        dy = max(dy, 0)  # they jump for it: it does not dodge upward
    dist = math.hypot(dx, dy)
    speed = HURRY if outside else SPEED + (PUSH_SPEED if pushing else 0)
    speed = min(speed, dist / 8)  # settles on its place instead of trembling around it
    want = (dx / dist * speed, dy / dist * speed) if dist > 0 else (0.0, 0.0)
    vx, vy = player.velocity
    vx += (want[0] + steer * STEER - vx) * EASE
    vy += (want[1] - vy) * EASE
    player.velocity = [vx, vy]
    player.pos = [player.pos[0] + vx, player.pos[1] + vy]
    if steer:
        player.flip = steer < 0


def landing(player: Any, helper: Any, tilemap: Any) -> Sequence[float]:
    """Where a popped bubble lets the player out: right there, unless that is
    inside rock; then where the teammate stands."""
    rect = player.rect()
    corners = (
        rect.topleft,
        (rect.right - 1, rect.top),
        (rect.left, rect.bottom - 1),
        (rect.right - 1, rect.bottom - 1),
    )
    return helper.pos if any(tilemap.solid_check(c) for c in corners) else player.pos


def popped_by(player: Any, team: Sequence[Any]) -> Optional[Any]:
    """The teammate who touches the bubble, once it may pop."""
    if player.bubble_age < MIN_FRAMES:
        return None
    ball = pygame.Rect(0, 0, 2 * RADIUS - 4, 2 * RADIUS - 4)
    ball.center = player.rect().center
    return next((p for p in team if ball.colliderect(p.rect())), None)


# --- looks -------------------------------------------------------------------


def render(surf: Any, center: Sequence[float], tick: int) -> None:
    """The bubble around the ninja: a clear film that wobbles, with a gleam."""
    wob = math.sin(tick * 0.1)
    w, h = round(2 * RADIUS + 2 + wob), round(2 * RADIUS + 2 - wob)
    ball = pygame.Surface((w, h), pygame.SRCALPHA)
    area = ball.get_rect()
    pygame.draw.ellipse(ball, (120, 205, 255, 60), area)
    pygame.draw.ellipse(ball, (200, 240, 255, 60), area.inflate(-4, -4), 1)
    pygame.draw.ellipse(ball, (190, 235, 255, 225), area, 1)
    pygame.draw.lines(ball, (255, 255, 255, 235), False, [(6, 10), (7, 7), (10, 5)])
    ball.set_at((13, 4), (255, 255, 255, 235))
    pygame.draw.line(ball, (255, 170, 225, 150), (w - 8, h - 7), (w - 6, h - 9))
    surf.blit(ball, (round(center[0] - w / 2), round(center[1] - h / 2)))


def render_pop(surf: Any, center: Sequence[float], since: int) -> None:
    """The film bursts: it flashes, then its drops fly apart and fall."""
    k = since / POP_FRAMES
    r = round(RADIUS + 11 * (1 - (1 - k) ** 2))
    size = 2 * r + 12
    burst = pygame.Surface((size, size), pygame.SRCALPHA)
    mid = size // 2
    alpha = round(255 * (1 - k * k))
    if since < 4:
        pygame.draw.circle(burst, (225, 246, 255, 150 - 35 * since), (mid, mid), r)
        pygame.draw.circle(burst, (255, 255, 255, alpha), (mid, mid), r, 1)
    for i in range(12):
        a = i * math.tau / 12 + 0.3
        reach = r - (i % 3) * 2
        x, y = mid + math.cos(a) * reach, mid + math.sin(a) * reach + 5 * k * k
        side = 3 if i % 3 == 0 and k < 0.6 else 2
        pygame.draw.rect(burst, (150, 215, 255, alpha), (round(x) - 1, round(y) - 1, side, side))
        burst.set_at((round(x) - 1, round(y) - 1), (255, 255, 255, alpha))
    surf.blit(burst, (round(center[0]) - mid, round(center[1]) - mid))
