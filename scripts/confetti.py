"""Confetti over the finished picture: from the level end on into the level-complete screen.

Pieces live on a 1280x720 picture, whatever the window's size, so one system
can be handed from the level to the screen after it. Looks only: it draws
from its own random numbers, never from the game's seeded ones.
"""

from __future__ import annotations

import math
import random

W, H = 1280, 720
COLORS = ((255, 214, 102), (255, 244, 200), (232, 58, 66), (72, 204, 186), (96, 178, 236), (255, 255, 255))
LIMIT = 220


class Confetti:
    def __init__(self) -> None:
        self.pieces: list[list] = []  # [x, y, vx, vy, color, size, turn, turn speed, sway, life]
        self._rand = random.Random()

    def burst(
        self,
        at: tuple[float, float],
        count: int = 80,
        speed: float = 11.0,
        angle: float = -90.0,
        spread: float = 60.0,
        life: tuple[int, int] = (90, 170),
    ) -> None:
        """Throw `count` pieces from `at` ((0, 0) to (1, 1) on the picture) toward `angle` degrees."""
        rand = self._rand
        for _ in range(min(count, LIMIT - len(self.pieces))):
            a = math.radians(angle + rand.uniform(-spread, spread))
            v = speed * rand.uniform(0.35, 1.0)
            self.pieces.append(
                [
                    at[0] * W,
                    at[1] * H,
                    math.cos(a) * v,
                    math.sin(a) * v,
                    rand.choice(COLORS),
                    rand.uniform(6, 11),
                    rand.uniform(0, math.tau),
                    rand.uniform(0.1, 0.32),
                    rand.uniform(0, math.tau),
                    rand.randint(*life),
                ]
            )

    def update(self) -> None:
        for p in self.pieces:
            p[2] *= 0.965
            p[3] = min(2.6, p[3] * 0.965 + 0.13)  # they flutter down, never plummet
            p[8] += 0.09
            p[0] += p[2] + 0.7 * math.sin(p[8])
            p[1] += p[3]
            p[6] += p[7]
            p[9] -= 1
        self.pieces = [p for p in self.pieces if p[9] > 0 and p[1] < H + 20]

    def render(self, surf) -> None:
        if not self.pieces:
            return
        w, h = surf.get_size()
        sx, sy = w / W, h / H
        for x, y, _vx, _vy, color, size, turn, _speed, _sway, life in self.pieces:
            if life < 24:
                size *= life / 24  # shrinks away
            face = math.cos(turn)
            pw = max(1, round(size * abs(face) * sx))
            ph = max(1, round(size * 0.72 * sy))
            if face < 0:  # its back is darker
                color = (color[0] * 3 // 4, color[1] * 3 // 4, color[2] * 3 // 4)
            surf.fill(color, (round(x * sx) - pw // 2, round(y * sy) - ph // 2, pw, ph))


__all__ = ["Confetti"]
