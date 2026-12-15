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

from scripts import gpu_renderer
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


def ease_out_bounce(t: float) -> float:
    """Falls and bounces twice before it settles (first touches down at t = 0.36)."""
    n, d = 7.5625, 2.75
    if t < 1 / d:
        return n * t * t
    if t < 2 / d:
        t -= 1.5 / d
        return n * t * t + 0.75
    if t < 2.5 / d:
        t -= 2.25 / d
        return n * t * t + 0.9375
    t -= 2.625 / d
    return n * t * t + 0.984375


def ease_in_back(t: float, overshoot: float = 1.70158) -> float:
    return (overshoot + 1) * t**3 - overshoot * t**2


def clamp01(t: float) -> float:
    return 0.0 if t < 0 else 1.0 if t > 1 else t


# The outros ----------------------------------------------------------------
class Outro:
    """The end of a run, frame by frame: the picture holds with a flash,
    then the iris closes to a spotlight on the ninja, waits and shuts."""

    HOLD = 8  # the picture holds (hit-stop) with the flash
    CLOSE = 26  # the iris closes from the whole screen to the spotlight
    LINGER = 20  # the spotlight stays on the ninja
    SHUT = 14  # the spotlight shuts
    BLACK = 6  # black before the next screen
    FLASH = 14
    FLASH_PEAK = 150
    FLASH_COLOR = (255, 250, 230)
    RIM: Optional[tuple] = None  # a coloured edge on the iris
    HERO = False  # the ninja is drawn in colour over a grey world (GameOverOutro)

    def __init__(self) -> None:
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
            return max(0.0, IRIS_SPOT * (1 - self.shut(a / self.SHUT)))
        return 0.0

    @staticmethod
    def shut(t: float) -> float:
        """How far the spotlight has shut (0..1): it opens a little first, then snaps shut."""
        return ease_in_back(t, 2.2)

    def flash_alpha(self) -> int:
        k = 1 - self.age / self.FLASH
        return int(self.FLASH_PEAK * k * k) if k > 0 else 0

    TINT: Optional[tuple] = None  # multiplied into the grey

    def gray(self) -> float:
        """How grey the world is (0..1)."""
        return 0.0

    def render_world(self, surf: pygame.Surface, offset) -> None:
        """Effects in the world, under the HUD (game px)."""


class LevelOutro(Outro):
    """The level end, from the touch of the flag."""

    RING = 34

    def __init__(self, flag_center: tuple[float, float]) -> None:
        super().__init__()
        self.flag_center = flag_center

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
                gpu_renderer.draw_circle(surf, color, center, radius, width)


class GameOverOutro(Outro):
    """The last life lost: a soft flash, the world fades to a cyan-washed
    grey and a slow iris with a red rim closes on the ninja, who keeps his colour."""

    HOLD = 14
    CLOSE = 30
    LINGER = 30
    SHUT = 16
    BLACK = 12
    FLASH = 18
    FLASH_PEAK = 90
    FLASH_COLOR = (255, 245, 235)  # a soft white
    RIM = (150, 24, 24)
    HERO = True
    TINT = (150, 225, 255)  # the grey world washed in the game's cyan
    GRAY_MAX = 0.85  # a little of its colour stays

    @staticmethod
    def shut(t: float) -> float:
        return ease_in_cubic(t)  # heavy, no snap

    def gray(self) -> float:
        return self.GRAY_MAX * ease_in_out_cubic(clamp01((self.age - 4) / (self.HOLD + self.CLOSE - 4)))


# The iris ------------------------------------------------------------------
def iris_center(game) -> tuple[float, float]:
    """Where the hole is: on the ninja (game px on screen)."""
    view_w = getattr(game, "view_w", game.BASE_W)
    view_h = getattr(game, "view_h", game.BASE_H)
    player = getattr(game, "player", None)
    if player is None:
        return view_w / 2, view_h / 2
    cx, cy = player.rect().center
    # on the screen's edge when the ninja is off it (fell out of the map)
    return (
        min(max(cx - game.scroll[0], 0), view_w),
        min(max(cy - game.scroll[1], 0), view_h),
    )


def far_radius(game, center) -> float:
    """The radius that uncovers the whole screen around `center`."""
    view_w = getattr(game, "view_w", game.BASE_W)
    view_h = getattr(game, "view_h", game.BASE_H)
    cx, cy = center
    return max(math.hypot(x - cx, y - cy) for x in (0, view_w) for y in (0, view_h)) + 2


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
        size = (getattr(game, "view_w", game.BASE_W), getattr(game, "view_h", game.BASE_H))
        if self._mask is None or self._mask.get_size() != size:
            self._mask = pygame.Surface(size)
            self._mask.set_colorkey(self.KEY)
        if radius < 1:  # closed: plain black
            frame.fill((0, 0, 0))
            return True
        mask = self._mask
        mask.fill((0, 0, 0))
        at = (round(center[0]), round(center[1]))
        pygame.draw.circle(mask, self.KEY, at, round(radius))
        rim = getattr(getattr(game, "outro", None), "RIM", None)
        if rim is not None:
            pygame.draw.circle(mask, rim, at, round(radius) + 1, 2)
        out = frame.get_size()
        if gpu_renderer.is_gpu_surface(frame):
            frame.draw_ephemeral_scaled(  # type: ignore[attr-defined]
                mask, (offset[0], offset[1], out[0], out[1]), blend_mode=gpu_renderer.BLEND_ALPHA
            )
            return True
        if out != size:
            if self._big is None or self._big.get_size() != out:
                self._big = pygame.Surface(out)
                self._big.set_colorkey(self.KEY)
            pygame.transform.scale(mask, out, self._big)
            mask = self._big
        frame.blit(mask, offset)
        return True


def render_hero(frame: pygame.Surface, game, render_scroll, scale, shift) -> None:
    """The ninja in colour over the grey world, outlined like the level art,
    as he stood when the last life went (the dead are not drawn in the level)."""
    player = getattr(game, "player", None)
    if player is None:
        return
    pad = 28  # room for the weapon around the body
    r = player.rect()
    blinking = player.invulnerable
    player.invulnerable = 0  # (no blinking: he does not move again)
    sprite = pygame.Surface((r.w + 2 * pad, r.h + 2 * pad), pygame.SRCALPHA)
    player.render(sprite, offset=(r.x - pad, r.y - pad))
    player.invulnerable = blinking
    outline = sprite.copy()
    outline.fill((0, 0, 0, 127), special_flags=pygame.BLEND_RGBA_SUB)
    outline = pygame.transform.solid_overlay(outline, (0, 0, 0, 180))
    body = pygame.Surface(sprite.get_size(), pygame.SRCALPHA)
    for o in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        body.blit(outline, o)
    body.blit(sprite, (0, 0))
    sx, sy = scale
    if (sx, sy) != (1, 1):
        body = pygame.transform.scale(body, (round(body.get_width() * sx), round(body.get_height() * sy)))
    x = (r.x - pad - render_scroll[0]) * sx + shift[0]
    y = (r.y - pad - render_scroll[1]) * sy + shift[1]
    frame.blit(body, (round(x), round(y)))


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
        gpu_renderer.draw_line(surface, color, (lrect.left - 8 - reach, y), (lrect.left - 8, y))
        gpu_renderer.draw_line(surface, color, (lrect.right + 7, y), (lrect.right + 7 + reach, y))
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
    "Outro",
    "LevelOutro",
    "GameOverOutro",
    "card_lines",
    "render_hero",
    "render_card",
    "iris_radius",
    "iris_center",
    "far_radius",
    "ease_out_cubic",
    "ease_in_cubic",
    "ease_in_out_cubic",
    "ease_out_back",
    "ease_in_back",
    "ease_out_bounce",
    "clamp01",
    "CARD_FRAMES",
    "GOLD",
]
