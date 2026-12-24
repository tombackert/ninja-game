import math

from scripts import gpu_renderer


# At game size a spark this thin mostly falls between the pixels and is gone;
# HD graphics would show its last frames as a hairline (game px)
THINNEST = 0.4


class Spark:
    def __init__(self, pos, angle, speed):
        self.pos = list(pos)
        self.angle = angle
        self.speed = speed

    def update(self):
        self.pos[0] += math.cos(self.angle) * self.speed
        self.pos[1] += math.sin(self.angle) * self.speed

        self.speed = max(0, self.speed - 0.1)
        return not self.speed

    def render(self, surf, offset=(0, 0)):
        if self.speed < THINNEST and getattr(surf, "density", 1) != 1:
            return
        render_points = [
            (
                self.pos[0] + math.cos(self.angle) * self.speed * 3 - offset[0],
                self.pos[1] + math.sin(self.angle) * self.speed * 3 - offset[1],
            ),
            (
                self.pos[0] + math.cos(self.angle + math.pi * 0.5) * self.speed * 0.5 - offset[0],
                self.pos[1] + math.sin(self.angle + math.pi * 0.5) * self.speed * 0.5 - offset[1],
            ),
            (
                self.pos[0] + math.cos(self.angle + math.pi) * self.speed * 3 - offset[0],
                self.pos[1] + math.sin(self.angle + math.pi) * self.speed * 3 - offset[1],
            ),
            (
                self.pos[0] + math.cos(self.angle - math.pi * 0.5) * self.speed * 0.5 - offset[0],
                self.pos[1] + math.sin(self.angle - math.pi * 0.5) * self.speed * 0.5 - offset[1],
            ),
        ]

        gpu_renderer.draw_polygon(surf, (255, 255, 255), render_points)
