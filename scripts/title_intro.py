"""The title screen's entrance, played once when the game starts.

Out of the dark the ninja dashes across the screen and cuts the logo free,
somersaults off it into the world behind the menu and lands where the
living backdrop's ninja runs (scripts/menu_demo.py), as the world fades in
and the menu slides into place.

It takes `END` seconds and holds nobody up: any key or click ends it, and
MenuState then draws the menu as always. Looks only: MenuState owns it, asks
it where things are and draws the menu itself.
"""

from __future__ import annotations

from typing import Optional, Tuple

import pygame

from scripts import gpu_renderer, web_runtime
from scripts.audio_service import ui_sound
from scripts.settings import settings
from scripts.skin_preview import BOX, SkinPreview
from scripts.transitions import ease_in_cubic, ease_out_cubic

Point = Tuple[float, float]

# When each part begins and ends, in seconds
DASH = (0.10, 0.32)  # across the logo, which appears behind the ninja
FLASH = (0.30, 0.55)  # the fresh cut logo glows white
LEAP = (0.32, 0.90)  # the somersault into the world
MENU = (0.55, 0.92)  # the card slides in from the left ...
EDGES = (0.68, 1.05)  # ... then the strips at the top and bottom
WORLD = (0.86, 1.25)  # the dark lifts as the ninja lands
END = 1.25
# In the browser the page's loading screen is still fading out at first
WEB_LEAD = 0.30
MAX_STEP = 1 / 30  # a slow first frame does not skip the show

DARK = (10, 15, 28)  # the browser's loading screen has the same background
CUT = (214, 246, 255)
HERO_SCALE = 2  # ninja pixels per game pixel at the logo; 1 in the world
LEAP_HEIGHT = 0.10  # share of the window's height above the straight line
GHOSTS = ((0.075, 45), (0.050, 80), (0.025, 125))  # afterimages: (seconds ago, alpha)


def _part(t: float, span: Tuple[float, float]) -> float:
    """How far `t` is through `span`, 0 to 1."""
    return max(0.0, min(1.0, (t - span[0]) / (span[1] - span[0])))


def _draw(surface: pygame.Surface, img: pygame.Surface, rect: pygame.Rect, alpha: int = 255) -> None:
    """Draw `img` scaled to `rect` on a window of either kind."""
    if gpu_renderer.is_gpu_surface(surface):
        surface.draw_scaled(  # type: ignore[attr-defined]
            img, tuple(rect), blend_mode=gpu_renderer.BLEND_ALPHA, alpha=alpha, twin=settings.hd_graphics
        )
        return
    scaled = pygame.transform.scale(img, rect.size)
    if alpha < 255:
        scaled.set_alpha(alpha)
    surface.blit(scaled, rect)


class TitleIntro:
    def __init__(self, skin: str) -> None:
        self.t = -WEB_LEAD if web_runtime.is_web() else 0.0
        self.ninja = SkinPreview()
        self.ninja.set_skin(skin)
        self._whooshed = False
        self._dark: Optional[pygame.Surface] = None
        self._glow: Optional[pygame.Surface] = None

    @property
    def done(self) -> bool:
        return self.t >= END

    def update(self, dt: float) -> None:
        self.t += min(dt, MAX_STEP) if dt > 0 else 1 / 60
        if self.t >= DASH[0] and not self._whooshed:
            self._whooshed = True
            if not web_runtime.is_web():  # (a browser is silent until the first key or click)
                ui_sound("dash")

    # Where the menu is -------------------------------------------------
    def menu_shift(self, distance: int) -> int:
        """How far left of its place the menu's card is, sliding in over `distance`."""
        return round(distance * (1 - ease_out_cubic(_part(self.t, MENU))))

    def edge_shift(self, distance: int) -> int:
        """How far outside their places the strips at the top and bottom are."""
        return round(distance * (1 - ease_out_cubic(_part(self.t, EDGES))))

    # Drawing -----------------------------------------------------------
    def draw_dark(self, surface: pygame.Surface) -> None:
        """The dark over the world."""
        alpha = round(255 * (1 - _part(self.t, WORLD)))
        if alpha <= 0:
            return
        if gpu_renderer.is_gpu_surface(surface):
            surface.fill_blend((*DARK, alpha))  # type: ignore[attr-defined]
            return
        if self._dark is None or self._dark.get_size() != surface.get_size():
            self._dark = pygame.Surface(surface.get_size())
            self._dark.fill(DARK)
        self._dark.set_alpha(alpha)
        surface.blit(self._dark, (0, 0))

    def draw_logo(self, surface: pygame.Surface, logo: pygame.Surface, pos: Tuple[int, int], px: int) -> None:
        """The logo as far as the ninja has cut it free, with the cut and the glow."""
        place = logo.get_rect(topleft=pos)
        cut = round(self._dash_x(self.t, place, px)) - place.left
        if self.t < DASH[0] or cut <= 0:
            return
        surface.blit(logo, place, pygame.Rect(0, 0, min(cut, place.w), place.h))
        glow = 1 - _part(self.t, FLASH)
        if self.t >= FLASH[0] and glow > 0:
            if self._glow is None or self._glow.get_size() != logo.get_size():
                self._glow = pygame.mask.from_surface(logo).to_surface(
                    setcolor=(255, 255, 255, 255), unsetcolor=(0, 0, 0, 0)
                )
            _draw(surface, self._glow, place, round(255 * glow))
        # The cut: a line behind the ninja that thins out from its far end
        height = round(3 * glow) * px
        if height > 0:
            left = place.left - 24 * px + round((place.w + 24 * px) * ease_in_cubic(1 - glow))
            line = pygame.Rect(left, 0, place.left + cut - left, height)
            line.centery = self._cut_y(place)
            if line.w > 0:
                gpu_renderer.draw_rect(surface, CUT, line)

    def draw_ninja(self, surface: pygame.Surface, logo_rect: pygame.Rect, px: int, landing: Point, size: float) -> None:
        """The ninja and its afterimages. It lands at `landing`, `size` window pixels per pixel of its own."""
        if not DASH[0] <= self.t < LEAP[1]:
            return
        for ago, alpha in (*GHOSTS, (0.0, 255)):
            t = self.t - ago
            if t < DASH[0]:
                continue
            leap = _part(t, LEAP)
            start = (self._dash_x(LEAP[0], logo_rect, px), float(self._cut_y(logo_rect)))
            if leap <= 0:
                x, y, scale = self._dash_x(t, logo_rect, px), start[1], float(HERO_SCALE * px)
                img = self._frame("dash", (t - DASH[0]) / (DASH[1] - DASH[0]))
            else:
                x = start[0] + (landing[0] - start[0]) * leap
                y = start[1] + (landing[1] - start[1]) * leap**2
                y -= surface.get_height() * LEAP_HEIGHT * 4 * leap * (1 - leap)
                scale = HERO_SCALE * px + (size - HERO_SCALE * px) * leap
                img = self._frame("roll", leap)
            rect = pygame.Rect(0, 0, round(BOX[0] * scale), round(BOX[1] * scale))
            rect.center = (round(x), round(y))
            _draw(surface, img, rect, alpha)

    def _dash_x(self, t: float, logo_rect: pygame.Rect, px: int) -> float:
        """The ninja's center on its way from the window's left edge past the logo."""
        start, end = -BOX[0] * px, logo_rect.right + 8 * px
        return start + (end - start) * _part(t, DASH)

    @staticmethod
    def _cut_y(logo_rect: pygame.Rect) -> int:
        return logo_rect.top + round(logo_rect.h * 0.3)  # through the middle of "NINJA"

    def _frame(self, anim: str, share: float) -> pygame.Surface:
        frames = self.ninja.anim_frames(anim)
        return frames[min(len(frames) - 1, int(share * len(frames)))]


__all__ = ["DARK", "END", "TitleIntro"]
