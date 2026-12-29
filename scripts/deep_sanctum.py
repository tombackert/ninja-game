"""The Deep Sea Sanctum (scripts/deep_warden.py): an ancient gate hall on the trench floor.

Mirrors `scripts/shrine_hall.py` with the same 20x10-tile (`320x160` px) interior air
and solid barrier layout (`solid_cells`). Behind the transparent circular opening in
`deep_hall/back.png` shines a calm luminous abyssal pearl orb — widening into warm
golden road light once the Red Shadow falls back through the gate.
"""

from __future__ import annotations

import math

import pygame

from scripts import hd
from scripts.shrine_hall import solid_cells

LEFT, TOP = 7, 7  # tiles from the picture's corner to the sanctum's air
WIDE, HIGH = 20, 10
RING_X, RING_Y, RING_R = 160, 80, 58

LANTERNS = (26, 68, 252, 294)  # px from the air's left
LANTERN_Y = 9
DARK, PEARL, CYAN, CRIMSON = 0, 1, 2, 3
LANTERN_LIGHT = {
    PEARL: (132, 224, 242),
    CYAN: (120, 206, 255),
    CRIMSON: (255, 134, 96),
}


def _paint_portal_disc(k: int, inner: tuple, mid: tuple, outer: tuple) -> pygame.Surface:
    """Calm luminous circular portal backdrop drawn at density `k` behind the stone gate ring."""
    r = (RING_R + 4) * k
    surf = pygame.Surface((r * 2, r * 2), pygame.SRCALPHA)
    steps = 24
    for step in range(steps, 0, -1):
        frac = step / steps
        t = 1.0 - frac
        if t < 0.5:
            u = t * 2.0
            col = tuple(round(outer[i] + (mid[i] - outer[i]) * u) for i in range(3))
        else:
            u = (t - 0.5) * 2.0
            col = tuple(round(mid[i] + (inner[i] - mid[i]) * u) for i in range(3))
        pygame.draw.circle(surf, col, (r, r), max(1, round(r * frac)))
    return surf


_PORTAL_ORBS = {
    PEARL: hd.painted(_paint_portal_disc, (220, 248, 252), (128, 214, 232), (38, 104, 146)),
    CYAN: hd.painted(_paint_portal_disc, (228, 248, 255), (96, 178, 234), (24, 68, 132)),
    CRIMSON: hd.painted(_paint_portal_disc, (255, 226, 198), (220, 102, 92), (82, 24, 52)),
    "open": hd.painted(_paint_portal_disc, (255, 252, 234), (255, 214, 144), (168, 128, 118)),
}


class DeepSanctum:
    def __init__(self, game, arena: tuple) -> None:
        self.game = game
        self.x, self.y = arena[0] * 16, arena[1] * 16
        self.glow = [DARK] * len(LANTERNS)
        self.swing = [0.0] * len(LANTERNS)
        self.portal_mode: int | str = PEARL
        self.portal_open = 0.0  # 0 closed -> 1 radiant open road
        game.tilemap.set_barrier(solid_cells(arena), True)

    def light(self, index: int, glow: int) -> None:
        self.glow[index] = glow
        self.swing[index] = 1.0

    def light_all(self, glow: int) -> None:
        for i in range(len(LANTERNS)):
            self.light(i, glow)

    def set_portal(self, mode: int | str) -> None:
        self.portal_mode = mode

    def shake(self) -> None:
        self.swing = [1.0] * len(LANTERNS)

    def update(self) -> None:
        self.swing = [s * 0.97 for s in self.swing]
        if self.portal_mode == "open":
            self.portal_open = min(1.0, self.portal_open + 1 / 48)

    def _lantern_at(self, i: int, tick: int) -> tuple[float, float]:
        return self.x + LANTERNS[i] + math.sin(tick * 0.09 + i * 1.7) * 2.5 * self.swing[i], self.y + LANTERN_Y

    def lights(self, tick: int) -> list[tuple]:
        """Calm dominant gate-orb illumination plus hanging tide-lantern pools."""
        pulse = 0.95 + 0.05 * math.sin(tick * 0.04)
        if self.portal_mode == "open":
            pcol = (255, 232, 186)
            p_rad, p_str = 290, 0.96
        elif self.portal_mode == CRIMSON:
            pcol = (255, 166, 134)
            p_rad, p_str = 260, 0.88 * pulse
        elif self.portal_mode == CYAN:
            pcol = (146, 214, 255)
            p_rad, p_str = 260, 0.88 * pulse
        else:
            pcol = (162, 234, 246)
            p_rad, p_str = 260, 0.90 * pulse
        # Wide calm illumination so the sanctum fulfills Vibe Trait #1 ('In the Light')
        out = [(self.x + RING_X, self.y + RING_Y, p_rad, pcol, p_str, 0.24 * pulse)]
        for i, glow in enumerate(self.glow):
            if glow:
                x, y = self._lantern_at(i, tick)
                fl = 0.93 + 0.07 * math.sin(tick * 0.18 + i * 2.1)
                out.append((x, y + 20, 84, LANTERN_LIGHT[glow], 0.72 * fl, 0.26 * fl))
        return out

    def render_back(self, surf, offset) -> None:
        orb = _PORTAL_ORBS[self.portal_mode]
        ox = self.x + RING_X - orb.get_width() // 2 - offset[0]
        oy = self.y + RING_Y - orb.get_height() // 2 - offset[1]
        surf.blit(orb, (ox, oy))
        surf.blit(self.game.assets["boss/deep_hall/back"], (self.x - offset[0], self.y - offset[1]))

    def render_front(self, surf, offset, tick: int) -> None:
        at = (self.x - LEFT * 16 - offset[0], self.y - TOP * 16 - offset[1])
        surf.blit(self.game.assets["boss/deep_hall/front"], at)
        for i, glow in enumerate(self.glow):
            image = self.game.assets["boss/deep_lantern"][glow]
            x, y = self._lantern_at(i, tick)
            surf.blit(image, (round(x) - image.get_width() // 2 - offset[0], y - offset[1]))


__all__ = ["CRIMSON", "CYAN", "DARK", "DeepSanctum", "LANTERNS", "PEARL", "solid_cells"]
