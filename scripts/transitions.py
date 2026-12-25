"""How a level opens and ends on screen: the iris, the level end and the level card.

All of it is looks only. `Game.step()` never reads it, so replays, training
and the netcode simulate the same with it.

- The iris is a black screen with a round hole on the ninja. It opens when a
  level starts or the ninja respawns (`Game.transition` < 0) and closes when
  the ninja dies (`Game.transition` > 0).
- `LevelOutro` is the level end. The picture holds for a moment at the flag
  with a flash; then the flag flies up in gold (scripts/banners.py), the
  camera moves in between two dark bars, the ninja somersaults and confetti
  bursts from the pole. `GameState` ticks it every frame and hands its last
  picture to the level-complete screen, which goes on from it without a cut.
- `GameOverOutro` closes the iris on the ninja in a world gone grey.
- The level card names the chapter and the level for the first seconds of
  a level (`Game.level_card` counts its frames).
"""

from __future__ import annotations

import math
from typing import Optional

import pygame

from scripts import gpu_renderer, hd
from scripts.constants import TRANSITION_MAX

IRIS_SPOT = 30  # game px: the spotlight the outro holds on the ninja
GOLD = (255, 214, 102)
WHITE = (255, 255, 255)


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
    hero: Optional[tuple] = None  # (scale and density, his picture), made once
    zoom = 1.0  # how far the camera has moved in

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

    def render_screen(self, surf) -> None:
        """Effects over the finished picture (window px)."""


class LevelOutro(Outro):
    """The level end, from the touch of the flag to the level-complete screen."""

    TOTAL = 112
    FLASH = 12
    FLASH_PEAK = 120
    RING = 30
    ZOOM = 1.5  # whole pixels again at the end: the 2x picture becomes a 3x one
    ZOOM_FROM, ZOOM_FRAMES = 6, 74
    BARS_FROM, BARS_FRAMES = 6, 30
    CHEER = 24  # from here on the ninja somersaults, once it stands
    HURRY_FROM = 44  # a key pressed from here on plays the rest faster

    def __init__(self, flag_center: tuple[float, float]) -> None:
        from scripts.confetti import Confetti

        super().__init__()
        self.flag_center = flag_center
        self.confetti = Confetti()
        self.focus = flag_center  # what the camera moves in on (world px)
        self.cheered = False
        self.burst = False
        self.rate = 1

    @property
    def total(self) -> int:
        return self.TOTAL

    def tick(self) -> None:
        self.age = min(self.total, self.age + self.rate)
        self.confetti.update()

    def hurry(self) -> None:
        if self.age >= self.HURRY_FROM:
            self.rate = 4

    def iris_radius(self, far: float) -> Optional[float]:
        return None  # no black: the level-complete screen goes on from the picture

    @property
    def zoom(self) -> float:  # type: ignore[override]
        k = ease_in_out_cubic(clamp01((self.age - self.ZOOM_FROM) / self.ZOOM_FRAMES))
        return 1 + (self.ZOOM - 1) * k

    def bars(self) -> float:
        """How far the dark bars are in (0..1)."""
        return ease_out_cubic(clamp01((self.age - self.BARS_FROM) / self.BARS_FRAMES))

    def render_world(self, surf: pygame.Surface, offset) -> None:
        """A ring of light from the touch, two more from the flag's snap."""
        from scripts.banners import SNAP

        x, y = self.flag_center[0] - offset[0], self.flag_center[1] - offset[1]
        for start, reach, up, color in ((1, 34, 0, (255, 255, 255)), (SNAP, 64, 34, GOLD), (SNAP + 5, 44, 34, WHITE)):
            a = self.age - start
            if not 0 <= a < self.RING:
                continue
            p = a / self.RING
            if p < 0.7 or a % 2 == 0:  # flickers out
                width = max(1, round(3 * (1 - p)))
                gpu_renderer.draw_circle(surf, color, (x, y - up), 3 + reach * ease_out_cubic(p), width)

    def render_screen(self, surf) -> None:
        self.confetti.render(surf)
        render_bars(surf, self.bars())


BAR_SHARE = 0.085  # of the picture's height, each


def render_bars(surf, k: float) -> None:
    """The dark bars above and below the picture, in as far as `k` (0..1)."""
    w, h = surf.get_size()
    bar = round(h * BAR_SHARE * k)
    if bar > 0:
        surf.fill((0, 0, 0), (0, 0, w, bar))
        surf.fill((0, 0, 0), (0, h - bar, w, bar))


def zoom_crop(game, size) -> Optional[tuple[int, int, int, int]]:
    """The part of a `size` picture of the world that fills the screen while
    the level end's camera moves in, or None for all of it."""
    outro = getattr(game, "outro", None)
    if outro is None or outro.zoom <= 1.0:
        return None
    zoom = outro.zoom
    w, h = size
    view_w = getattr(game, "view_w", game.BASE_W)
    view_h = getattr(game, "view_h", game.BASE_H)
    fx = (outro.focus[0] - game.scroll[0]) * w / view_w
    fy = (outro.focus[1] - game.scroll[1]) * h / view_h
    cw, ch = round(w / zoom), round(h / zoom)
    # From the picture's middle to the focus as it moves in
    k = clamp01((zoom - 1) / (outro.ZOOM - 1))
    x = w / 2 + (fx - w / 2) * k - cw / 2
    y = h / 2 + (fy - h / 2) * k - ch / 2
    return (round(min(max(x, 0), w - cw)), round(min(max(y, 0), h - ch)), cw, ch)


def on_picture(game, pos) -> tuple[float, float]:
    """Where a point of the world is in the picture, from (0, 0) to (1, 1)."""
    view = (getattr(game, "view_w", game.BASE_W), getattr(game, "view_h", game.BASE_H))
    scale = 1000  # fine enough to place an effect
    x, y, w, h = zoom_crop(game, (scale, scale)) or (0, 0, scale, scale)
    px = (pos[0] - game.scroll[0]) / view[0] * scale
    py = (pos[1] - game.scroll[1]) / view[1] * scale
    return (px - x) / w, (py - y) / h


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


def iris_closed(game) -> bool:
    """Whether the iris covers the whole picture."""
    radius = iris_radius(game, iris_center(game))
    return radius is not None and radius < 1


def iris_area(game) -> Optional[pygame.Rect]:
    """The part of the picture (game px on screen) the iris leaves open, with
    its rim; None while it shows the whole."""
    center = iris_center(game)
    radius = iris_radius(game, center)
    if radius is None or radius >= far_radius(game, center):
        return None
    r = round(radius) + 3
    return pygame.Rect(round(center[0]) - r, round(center[1]) - r, 2 * r + 1, 2 * r + 1)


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


HERO_PAD = 28  # game px around the ninja's body: room for the weapon


def render_hero(frame: pygame.Surface, game, render_scroll, scale, shift, density: int = 1) -> None:
    """The ninja in colour over the grey world, outlined like the level art,
    as he stood when the last life went (the dead are not drawn in the level).
    `density`: the world's pixels per game pixel (scripts/hd.py)."""
    player = getattr(game, "player", None)
    if player is None:
        return
    r = player.rect()
    outro = game.outro
    if outro.hero is None or outro.hero[0] != (scale, density):  # (he does not move again)
        outro.hero = ((scale, density), _hero_sprite(player, scale, density))
    x = (r.x - HERO_PAD - render_scroll[0]) * scale[0] + shift[0]
    y = (r.y - HERO_PAD - render_scroll[1]) * scale[1] + shift[1]
    frame.blit(outro.hero[1], (round(x), round(y)))


def _hero_sprite(player, scale, density: int) -> pygame.Surface:
    """The ninja with his outline at window pixels, `HERO_PAD` around him."""
    pad = HERO_PAD
    r = player.rect()
    blinking = player.invulnerable
    player.invulnerable = 0  # (no blinking)
    size = (r.w + 2 * pad, r.h + 2 * pad)
    ctx = gpu_renderer.context() if density != 1 else None
    if ctx is None:
        sprite = pygame.Surface(size, pygame.SRCALPHA)
        player.render(sprite, offset=(r.x - pad, r.y - pad))
        if density != 1:
            sprite = hd.twin(sprite)
    else:  # drawn by the GPU as in the level, with the same twins
        target = ctx.target_surface("hero", size, density)
        target.fill((0, 0, 0, 0))
        player.render(target, offset=(r.x - pad, r.y - pad))
        sprite = target.to_surface(pygame.Surface((size[0] * density, size[1] * density), pygame.SRCALPHA))
        ctx.release(["hero"])
    player.invulnerable = blinking
    outline = sprite.copy()
    outline.fill((0, 0, 0, 127), special_flags=pygame.BLEND_RGBA_SUB)
    outline = pygame.transform.solid_overlay(outline, (0, 0, 0, 180))
    body = pygame.Surface(sprite.get_size(), pygame.SRCALPHA)
    for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        body.blit(outline, (ox * density, oy * density))
    body.blit(sprite, (0, 0))
    sx, sy = scale
    if (sx, sy) != (density, density):
        size = (round(body.get_width() * sx / density), round(body.get_height() * sy / density))
        if density != 1:  # filtered down from twice the size, as the world around him
            body = pygame.transform.scale(body, (size[0] * density, size[1] * density))
            body = pygame.transform.smoothscale(body, size)
        else:
            body = pygame.transform.scale(body, size)
    return body


# The level card ------------------------------------------------------------
CARD_IN = 14  # frames after the level starts before the card comes in
CARD_RISE = 18
CARD_HOLD = 96
CARD_OUT = 22
CARD_FRAMES = CARD_IN + CARD_RISE + CARD_HOLD + CARD_OUT
STORY_HOLD = 90  # the card stays this much longer with a line of the story on it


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
    if age is None or age < CARD_IN:
        return None
    story = _story_line(game)
    hold = CARD_HOLD + (STORY_HOLD if story else 0)
    if age >= CARD_IN + CARD_RISE + hold + CARD_OUT:
        return None
    from scripts.ui import UI

    a = age - CARD_IN
    if a < CARD_RISE:
        k = ease_out_cubic(a / CARD_RISE)
    elif a < CARD_RISE + hold:
        k = 1.0
    else:
        k = 1 - ease_in_cubic((a - CARD_RISE - hold) / CARD_OUT)
    if k <= 0:
        return None
    small, big = getattr(game, "_card_text", None) or (None, None)
    if big is None:
        small, big = card_lines(game.level)
        game._card_text = (small, big)

    w = surface.get_width()
    cy = round(game.BASE_H * 0.3 + (1 - k) * 8)
    band_h = 64 if story else 46
    band = _CACHE.get(("band", w, band_h))
    if band is None:
        # A dark band that fades out to both sides
        band = _CACHE[("band", w, band_h)] = pygame.Surface((w, band_h), pygame.SRCALPHA)
        for x in range(0, w, 4):
            edge = 1 - abs(x + 2 - w / 2) / (w / 2)
            band.fill((8, 10, 18, int(150 * min(1.0, edge * 2.2))), (x, 0, 4, band_h))
    alpha = int(255 * k)
    band.set_alpha(alpha)
    top = cy - 23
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
    if story:
        line = _outlined(UI.get_font(8), story, (246, 238, 222), alpha)
        surface.blit(line, line.get_rect(center=(w // 2, cy + 26)))
    return area


def _story_line(game) -> str:
    """What the story says about the level, if it does ("story.level_<id>" of data/strings.json)."""
    if getattr(game, "_card_text", None) and game._card_text[1] != card_lines(game.level)[1]:
        return ""  # the card says something else
    from scripts.localization import LocalizationService

    key = f"story.level_{game.level}"
    line = LocalizationService.get().translate(key)
    return "" if line == key else line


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
    "render_bars",
    "zoom_crop",
    "on_picture",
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
