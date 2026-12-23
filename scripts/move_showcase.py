"""The ninja's moves on the Controls screen: each action as a little looping scene.

The counterpart of scripts/item_showcase.py, on the same stage
(scripts/skin_preview.py) and in the same units: stage pixels and game ticks.
"""

from __future__ import annotations

import math

import pygame

from scripts import bubble, item_fx
from scripts.item_showcase import Dash, Scene, Shooting, Throwing, _hitbox
from scripts.skin_preview import GROUND_Y, STAGE, _load_image

MIDDLE = STAGE[0] // 2


class Run(Scene):
    """The ninja runs across the stage, again and again."""

    def __init__(self, name: str) -> None:
        super().__init__(name)
        self.left = name == "left"

    def draw(self, stage, preview, t):
        x = (t * 1.3 + MIDDLE) % (STAGE[0] + 24) - 12
        self.ninja(stage, preview, "run", STAGE[0] - x if self.left else x, GROUND_Y, self.left, t)


class RunBoth(Scene):
    """To the right, then to the left."""

    cycle = 120

    def draw(self, stage, preview, t):
        p = t % self.cycle / (self.cycle / 2)
        left = p >= 1
        self.ninja(stage, preview, "run", 20 + 56 * (2 - p if left else p), GROUND_Y, left, t)


class Jump(Scene):
    cycle = 80
    at, speed, gravity = 20, 1.9, 0.1

    def draw(self, stage, preview, t):
        s = t % self.cycle - self.at
        height = self.speed * s - self.gravity * s * s / 2
        if s < 0 or height <= 0:
            self.ninja(stage, preview, "idle", MIDDLE, GROUND_Y, t=t)
        else:
            self.ninja(stage, preview, "jump", MIDDLE, GROUND_Y - height, t=t)


class Roll(Scene):
    """A run with a roll in the middle."""

    cycle = 92

    def draw(self, stage, preview, t):
        p = t % self.cycle
        x = p * 1.3 - 12
        if 30 < x < 66:
            frames = preview.anim_frames("roll")
            # Player.update plays one frame a tick, once
            self.ninja(stage, preview, "roll", x, GROUND_Y, t=(x - 30) / 36 * len(frames) * 6)
        else:
            self.ninja(stage, preview, "run", x, GROUND_Y, t=t)


class Block(Scene):
    """A shuriken comes in and glances off the raised blade."""

    cycle = 90
    hit = 40

    def draw(self, stage, preview, t):
        fx = 34
        p = t % self.cycle
        since = p - self.hit
        rect = _hitbox(fx, GROUND_Y)
        edge = rect.right + 7
        self.ninja(stage, preview, "idle", fx, GROUND_Y, t=t)
        guard = 0 if -8 <= since < 8 else None  # frame 0 of a swing: the blade is up
        item_fx._held(stage, "Sword", item_fx.hand(rect, False), False, item_fx.sword_angle(guard))
        if since < 0:
            x, y = edge - since * 1.8, rect.centery - 2
        else:
            x, y = edge + since * 1.6, rect.centery - 2 - since * 1.4 + 0.03 * since * since
        star = item_fx.star_image(int(t * 20) % 360)
        stage.blit(star, (round(x) - star.get_width() // 2, round(y) - star.get_height() // 2))
        if 0 <= since < 10:
            item_fx.sparkle(stage, (edge, rect.centery - 2), 3 - int(since) // 3)


class SavePoint(Scene):
    """A ring of light where the ninja will start again."""

    cycle = 100

    def draw(self, stage, preview, t):
        p = t % self.cycle - 25
        self.ninja(stage, preview, "idle", MIDDLE, GROUND_Y, t=t)
        if 0 <= p < 45:
            for i, dx in enumerate((-10, -4, 4, 10)):
                y = GROUND_Y - 2 - (p + i * 7) % 30 * 0.8
                item_fx.sparkle(stage, (MIDDLE + dx, y), 2 - int(p) // 18, item_fx.GLOW)


class Restart(Scene):
    """The ninja fades away and is back where it started."""

    cycle = 130

    def draw(self, stage, preview, t):
        p = t % self.cycle
        if p < 60:
            self.ninja(stage, preview, "run", 22 + p * 0.85, GROUND_Y, t=t)
        elif p < 78:
            self.ninja(stage, preview, "idle", 73, GROUND_Y, alpha=round(255 * (78 - p) / 18))
        else:
            self.ninja(stage, preview, "idle", 22, GROUND_Y, t=t, alpha=round(min(255, (p - 78) * 14)))
            if p < 92:
                item_fx.sparkle(stage, (22, GROUND_Y - 9), 3 - int(p - 78) // 5, item_fx.GLOW)


class Pause(Scene):
    """The run stops in mid-step, and goes on."""

    cycle = 148

    def draw(self, stage, preview, t):
        p = t % self.cycle
        held = 40 <= p < 90
        ran = min(p, 40) if p < 90 else p - 50
        self.ninja(stage, preview, "run", ran * 1.2 - 10, GROUND_Y, t=ran)
        if held:
            shade = pygame.Surface(STAGE, pygame.SRCALPHA)
            shade.fill((8, 12, 24, 120))
            for x in (MIDDLE - 6, MIDDLE + 2):
                shade.fill((255, 255, 255), (x, 16, 4, 14))
            stage.blit(shade, (0, 0))


class InBubble(Scene):
    """The ninja floats up in a bubble, which bursts, and is back on its feet."""

    cycle = 190
    rise, burst = 24, 130

    def draw(self, stage, preview, t):
        p = t % self.cycle
        up = min(1.0, max(0.0, (p - self.rise) / 60))
        height = 16 * up * up * (3 - 2 * up) + (math.sin(p * 0.08) * 1.5 if up == 1 else 0)
        if p >= self.burst:
            height = max(0.0, height - 0.06 * (p - self.burst) ** 2)
        self.ninja(stage, preview, "idle", MIDDLE, GROUND_Y - height, t=t)
        center = (MIDDLE, GROUND_Y - 8 - height)
        if self.rise <= p < self.burst:
            bubble.render(stage, center, int(p))
        elif 0 <= p - self.burst < bubble.POP_FRAMES:
            bubble.render_pop(stage, (MIDDLE, GROUND_Y - 24), int(p - self.burst))


class AllBack(Scene):
    """Reset: the ninja stands ready."""

    def draw(self, stage, preview, t):
        star = _load_image("star.png")
        self.ninja(stage, preview, "idle", MIDDLE, GROUND_Y, t=t)
        stage.blit(star, (MIDDLE - star.get_width() // 2, GROUND_Y - 30 + round(t / 20) % 2))


_SCENES = {
    "move": RunBoth("move"),
    "left": Run("left"),
    "right": Run("right"),
    "jump": Jump("jump"),
    "roll": Roll("roll"),
    "dash": Dash("dash"),
    "shoot": Shooting("Gun"),
    "block": Block("block"),
    "star": Throwing("Ninja Stars"),
    "checkpoint": SavePoint("checkpoint"),
    "restart": Restart("restart"),
    "bubble": InBubble("bubble"),
    "pause_toggle": Pause("pause_toggle"),
    "reset": AllBack("reset"),
}


def scene_for(action: str) -> Scene:
    return _SCENES[action]
