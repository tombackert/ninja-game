"""How a level opens and ends on screen: the iris, the clear outro and the level card.

All of it is looks only. `Game.step()` never reads it, so replays, training
and the netcode simulate the same with it.

- The iris is a black screen with a round hole on the ninja. It opens when a
  level starts or the ninja respawns (`Game.transition` < 0) and closes when
  the ninja dies (`Game.transition` > 0).
- `LevelOutro` is the level end. The picture holds for a moment at the flag
  with a flash and a ring of light. Then the iris closes to a spotlight on
  the ninja, waits there and shuts. `GameState` ticks it every frame and
  opens the level-complete screen once it is done.
- The level card names the chapter and the level for the first seconds of
  a level (`Game.level_card` counts its frames).
"""

from __future__ import annotations

import math
from typing import Optional

import pygame

from scripts.constants import TRANSITION_MAX

IRIS_SPOT = 30  # game px: the spotlight the outro holds on the ninja
GOLD = (255, 214, 102)


# Easing (t from 0 to 1) ----------------------------------------------------
def ease_out_cubic(t: float) -> float:
    return 1 - (1 - t) ** 3


def ease_in_cubic(t: float) -> float:
    return t**3


def ease_in_out_cubic(t: float) -> float:
    return 4 * t**3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def ease_out_back(t: float, overshoot: float = 1.70158) -> float:
    c3 = overshoot + 1
    return 1 + c3 * (t - 1) ** 3 + overshoot * (t - 1) ** 2


def ease_in_back(t: float, overshoot: float = 1.70158) -> float:
    return (overshoot + 1) * t**3 - overshoot * t**2


def clamp01(t: float) -> float:
    return 0.0 if t < 0 else 1.0 if t > 1 else t


# The outro -----------------------------------------------------------------
class LevelOutro:
    """The level end, frame by frame from the touch of the flag."""

    HOLD = 8  # the picture holds (hit-stop) with the flash
    CLOSE = 26  # the iris closes from the whole screen to the spotlight
    LINGER = 20  # the spotlight stays on the ninja
    SHUT = 14  # the spotlight shuts
    BLACK = 6  # black before the level-complete screen
    FLASH = 14
    RING = 34

    def __init__(self, flag_center: tuple[float, float]) -> None:
        self.flag_center = flag_center
        self.age = 0

    @property
    def total(self) -> int:
        return self.HOLD + self.CLOSE + self.LINGER + self.SHUT + self.BLACK

    @property
    def done(self) -> bool:
        return self.age >= self.total

    def tick(self) -> None:
        self.age += 1

    def iris_radius(self, far: float) -> Optional[float]:
        """The hole's radius in game px; None while the whole screen shows."""
        a = self.age - self.HOLD
        if a < 0:
            return None
        if a < self.CLOSE:
            return IRIS_SPOT + (far - IRIS_SPOT) * (1 - ease_in_out_cubic(a / self.CLOSE))
        a -= self.CLOSE
        if a < self.LINGER:
            return IRIS_SPOT + math.sin(a / self.LINGER * math.pi) * 2  # a breath
        a -= self.LINGER
        if a < self.SHUT:
            # opens a little first, then snaps shut
            return max(0.0, IRIS_SPOT * (1 - ease_in_back(a / self.SHUT, 2.2)))
        return 0.0

    def flash_alpha(self) -> int:
        k = 1 - self.age / self.FLASH
        return int(150 * k * k) if k > 0 else 0

    def render_world(self, surf: pygame.Surface, offset) -> None:
        """Two rings of light running out from the flag."""
        for delay, reach in ((0, 46), (7, 30)):
            a = self.age - delay
            if not 0 <= a < self.RING:
                continue
            p = a / self.RING
            radius = 3 + reach * ease_out_cubic(p)
            width = max(1, round(3 * (1 - p)))
            color = GOLD if delay == 0 else (255, 255, 255)
            center = (self.flag_center[0] - offset[0], self.flag_center[1] - offset[1])
            if p < 0.75 or a % 2 == 0:  # flickers out
                pygame.draw.circle(surf, color, center, radius, width)


# The iris ------------------------------------------------------------------
def iris_center(game) -> tuple[float, float]:
    """Where the hole is: on the ninja (game px on screen)."""
    player = getattr(game, "player", None)
    if player is None:
        return game.BASE_W / 2, game.BASE_H / 2
    cx, cy = player.rect().center
    # on the screen's edge when the ninja is off it (fell out of the map)
    return (
        min(max(cx - game.scroll[0], 0), game.BASE_W),
        min(max(cy - game.scroll[1], 0), game.BASE_H),
    )


def far_radius(game, center) -> float:
    """The radius that uncovers the whole screen around `center`."""
    cx, cy = center
    return max(math.hypot(x - cx, y - cy) for x in (0, game.BASE_W) for y in (0, game.BASE_H)) + 2


def iris_radius(game, center) -> Optional[float]:
    """The hole's radius in game px this frame; None without an iris."""
    far = far_radius(game, center)
    outro = getattr(game, "outro", None)
    if outro is not None:
        return outro.iris_radius(far)
    t = getattr(game, "transition", 0)
    if not t:
        return None
    p = clamp01(abs(t) / TRANSITION_MAX)
    if t < 0:  # opening: -30 .. -1
        return far * ease_out_cubic(1 - p)
    return far * (1 - p)  # closing (a death): 1 .. 30


class Iris:
    """Draws the iris at game resolution (its edge in game pixels, like
    the art) and scales it to the window."""

    KEY = (255, 0, 255)

    def __init__(self) -> None:
        self._mask: Optional[pygame.Surface] = None
        self._big: Optional[pygame.Surface] = None

    def render(self, frame: pygame.Surface, game, offset=(0, 0)) -> bool:
        center = iris_center(game)
        radius = iris_radius(game, center)
        if radius is None or radius >= far_radius(game, center):
            return False
        size = (game.BASE_W, game.BASE_H)
        if self._mask is None or self._mask.get_size() != size:
            self._mask = pygame.Surface(size)
            self._mask.set_colorkey(self.KEY)
        if radius < 1:  # closed: plain black
            frame.fill((0, 0, 0))
            return True
        mask = self._mask
        mask.fill((0, 0, 0))
        pygame.draw.circle(mask, self.KEY, (round(center[0]), round(center[1])), round(radius))
        out = frame.get_size()
        if out != size:
            if self._big is None or self._big.get_size() != out:
                self._big = pygame.Surface(out)
                self._big.set_colorkey(self.KEY)
            pygame.transform.scale(mask, out, self._big)
            mask = self._big
        frame.blit(mask, offset)
        return True


# The level card ------------------------------------------------------------
CARD_IN = 14  # frames after the level starts before the card comes in
CARD_RISE = 18
CARD_HOLD = 96
CARD_OUT = 22
CARD_FRAMES = CARD_IN + CARD_RISE + CARD_HOLD + CARD_OUT


def card_lines(level) -> tuple[str, str]:
    """The card's small line (chapter, level number in it) and its big one (the level's name)."""
    from scripts.level_info import level_info, level_number

    info = level_info(level)
    if not info.chapter:
        return "", info.name
    return f"{info.chapter_name}  {info.chapter}-{level_number(level)}".upper(), info.name


def render_card(surface: pygame.Surface, game) -> Optional[pygame.Rect]:
    """Draw the level card on the HUD layer (game resolution); return the area drawn on."""
    age = getattr(game, "level_card", None)
    if age is None or age < CARD_IN or age >= CARD_FRAMES:
        return None
    from scripts.ui import UI

    a = age - CARD_IN
    if a < CARD_RISE:
        k = ease_out_cubic(a / CARD_RISE)
    elif a < CARD_RISE + CARD_HOLD:
        k = 1.0
    else:
        k = 1 - ease_in_cubic((a - CARD_RISE - CARD_HOLD) / CARD_OUT)
    if k <= 0:
        return None
    small, big = getattr(game, "_card_text", None) or (None, None)
    if big is None:
        small, big = card_lines(game.level)
        game._card_text = (small, big)

    w = surface.get_width()
    cy = round(game.BASE_H * 0.3 + (1 - k) * 8)
    band_h = 46
    band = _CACHE.get(("band", w))
    if band is None:
        # A dark band that fades out to both sides
        band = _CACHE[("band", w)] = pygame.Surface((w, band_h), pygame.SRCALPHA)
        for x in range(0, w, 4):
            edge = 1 - abs(x + 2 - w / 2) / (w / 2)
            band.fill((8, 10, 18, int(150 * min(1.0, edge * 2.2))), (x, 0, 4, band_h))
    alpha = int(255 * k)
    band.set_alpha(alpha)
    top = cy - band_h // 2
    surface.blit(band, (0, top))
    area = pygame.Rect(0, top, w, band_h)

    big_font = UI.get_font(16)
    text = _outlined(big_font, big, (255, 255, 255), alpha)
    rect = text.get_rect(center=(w // 2, cy + 5))
    surface.blit(text, rect)
    if small:
        small_font = UI.get_font(8)
        label = _outlined(small_font, small, GOLD, alpha)
        lrect = label.get_rect(center=(w // 2, cy - 11))
        surface.blit(label, lrect)
        # Hairlines either side of the small line
        reach = int(46 * k)
        color = (*GOLD, alpha)
        y = lrect.centery
        pygame.draw.line(surface, color, (lrect.left - 8 - reach, y), (lrect.left - 8, y))
        pygame.draw.line(surface, color, (lrect.right + 7, y), (lrect.right + 7 + reach, y))
    return area


_CACHE: dict = {}  # the card's band and texts, built once


def _outlined(font, text: str, color, alpha: int) -> pygame.Surface:
    """`text` with a 1 px black outline, at `alpha`."""
    key = ("text", text, font.get_height(), color)
    surf = _CACHE.get(key)
    if surf is None:
        base = font.render(text, True, color)
        shade = font.render(text, True, (0, 0, 0))
        surf = _CACHE[key] = pygame.Surface((base.get_width() + 2, base.get_height() + 2), pygame.SRCALPHA)
        for ox, oy in ((0, 1), (2, 1), (1, 0), (1, 2), (0, 0), (2, 0), (0, 2), (2, 2)):
            surf.blit(shade, (ox, oy))
        surf.blit(base, (1, 1))
    surf.set_alpha(alpha)
    return surf


__all__ = [
    "Iris",
    "LevelOutro",
    "card_lines",
    "render_card",
    "iris_radius",
    "iris_center",
    "far_radius",
    "ease_out_cubic",
    "ease_in_cubic",
    "ease_in_out_cubic",
    "ease_out_back",
    "ease_in_back",
    "clamp01",
    "CARD_FRAMES",
    "GOLD",
]
