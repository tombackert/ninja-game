"""The hall of the Gatekeeper (scripts/boss.py): a shrine cut open to look into.

Its roof and walls are no tiles of the map. The pictures are painted whole
(tools/gen_hall_art.py): the wall behind the fight, and over it the roof, the
plastered walls and the floor. `CELLS` are the tiles that make them solid
(Tilemap.set_barrier). Six paper lanterns hang in it, dark until the fight
starts; `glow` says what each of them shows.
"""

from __future__ import annotations

import math
from typing import NamedTuple

LEFT, TOP = 7, 7  # tiles from the picture's corner to the hall's air
WIDE, HIGH = 20, 10  # the air, in tiles

# Solid tiles, as (first column, last column, row) from the air's top left: the
# walls over the gates, then the roof as it is drawn, up to its ridge
_ROWS = [(-2, -1, y) for y in range(-1, HIGH - 3)] + [(WIDE, WIDE + 1, y) for y in range(-1, HIGH - 3)]
_ROWS += [(-2, 21, -1), (-6, 25, -2), (-2, 21, -3), (-1, 20, -4), (1, 18, -5), (3, 16, -6), (4, 15, -7)]

LANTERNS = (22, 60, 97, 223, 260, 298)  # px from the air's left; they hang from the beam
LANTERN_Y = 9
DARK, WARM, GHOST = 0, 1, 2
LIGHT = {WARM: (255, 172, 82), GHOST: (110, 196, 255)}


def solid_cells(arena: tuple, rows=None) -> list[tuple[int, int]]:
    """The tiles the hall around the air tiles `arena` fills."""
    x0, y0 = arena[0], arena[1]
    return [(x0 + x, y0 + y) for first, last, y in rows or _ROWS for x in range(first, last + 1)]


class Layer(NamedTuple):
    """A strip of the land behind a hall's window (tools/gen_hall_views.py); it repeats to the sides."""

    name: str
    depth: float  # share of the camera's movement it follows: 0 stands still on the screen, 1 is the wall itself
    drift: float = 0.0  # px a tick that it moves to the left by itself
    sway: float = 0.0  # px its top swings to both sides


SLICE = 4  # px: what sways moves in rows this high


class Hall:
    """Other bosses' halls (scripts/guardians) name their own pictures, lamps and light."""

    ROWS: list = _ROWS
    PICTURE = "hall"  # data/images/entities/boss/<PICTURE>/{back,front}.png
    LAMP = "lantern"
    LAMPS: tuple = LANTERNS
    LAMP_Y = LANTERN_Y
    LIGHT = LIGHT
    VIEW: tuple = ()  # the layers behind the window, far to near; without any the level's backdrop shows
    WINDOW = (0, 0, 0, 0)  # the window's box in the air, px
    TURNS = False  # the light behind the window turns red while `turning`

    def __init__(self, game, arena: tuple) -> None:
        self.game = game
        self.x, self.y = arena[0] * 16, arena[1] * 16  # the air's top left
        self.glow = [DARK] * len(self.LAMPS)
        self.swing = [0.0] * len(self.LAMPS)  # how hard each still swings
        self.age = 0
        self.turning = False
        self.red = 0.0  # how far it has turned
        game.tilemap.set_barrier(solid_cells(arena, self.ROWS), True)

    def light(self, index: int, glow: int) -> None:
        self.glow[index] = glow
        self.swing[index] = 1.0

    def light_all(self, glow: int) -> None:
        for i in range(len(self.LAMPS)):
            self.light(i, glow)

    def shake(self) -> None:
        self.swing = [1.0] * len(self.LAMPS)

    def update(self) -> None:
        self.age += 1
        self.red = min(1.0, max(0.0, self.red + (0.012 if self.turning else -0.02)))
        self.swing = [s * 0.97 for s in self.swing]

    def _lantern_at(self, i: int, tick: int) -> tuple[float, float]:
        """The top of lantern `i`'s picture, its middle."""
        return self.x + self.LAMPS[i] + math.sin(tick * 0.11 + i * 1.9) * 3 * self.swing[i], self.y + self.LAMP_Y

    def lights(self, tick: int) -> list[tuple]:
        """The lanterns' light (scripts/lighting.py)."""
        out = []
        for i, glow in enumerate(self.glow):
            if glow:
                x, y = self._lantern_at(i, tick)
                flicker = 0.93 + 0.07 * math.sin(tick * 0.21 + i * 2.3)
                out.append((x, y + 24, 92, self.LIGHT[glow], 0.8 * flicker, 0.3 * flicker))
        return out

    def _render_layer(self, surf, offset, layer: Layer, image) -> None:
        """`layer` as far as the window shows it."""
        left, top, wide, high = self.WINDOW
        # How far the camera stands from where it holds the whole hall in the picture
        away = offset[0] + self.game.view_w / 2 - (self.x + WIDE * 8)
        middle = image.get_width() / 2 - wide / 2
        start = middle - away * (1 - layer.depth) + self.age * layer.drift
        x, y = self.x + left - offset[0], self.y + top - offset[1]
        rows = range(0, high, SLICE) if layer.sway else (0,)
        for row in rows:
            tall = min(SLICE, high - row) if layer.sway else high
            bend = layer.sway * (1 - row / high) * math.sin(self.age * 0.025 + row * 0.05)
            at, done = round(start + bend) % image.get_width(), 0
            while done < wide:
                part = min(wide - done, image.get_width() - at)
                surf.blit(image, (x + done, y + row), (at, row, part, tall))
                at, done = 0, done + part

    def render_view(self, surf, offset) -> None:
        """What lies behind the window."""
        for layer in self.VIEW:
            name = f"boss/{self.PICTURE}/view_{layer.name}"
            self._render_layer(surf, offset, layer, self.game.assets[name])
            if self.red > 0:
                image = self.game.assets[f"{name}_red"]
                image.set_alpha(round(255 * self.red))
                self._render_layer(surf, offset, layer, image)

    def render_back(self, surf, offset) -> None:
        """The wall at the back, before the level's tiles, and what its window opens to."""
        self.render_view(surf, offset)
        surf.blit(self.game.assets[f"boss/{self.PICTURE}/back"], (self.x - offset[0], self.y - offset[1]))

    def render_front(self, surf, offset, tick: int) -> None:
        """Roof, walls and floor over the level's tiles, and the lanterns."""
        at = (self.x - LEFT * 16 - offset[0], self.y - TOP * 16 - offset[1])
        surf.blit(self.game.assets[f"boss/{self.PICTURE}/front"], at)
        for i, glow in enumerate(self.glow):
            image = self.game.assets[f"boss/{self.LAMP}"][glow]
            x, y = self._lantern_at(i, tick)
            surf.blit(image, (round(x) - image.get_width() // 2 - offset[0], y - offset[1]))


__all__ = ["DARK", "GHOST", "Hall", "LANTERNS", "Layer", "WARM", "solid_cells"]
