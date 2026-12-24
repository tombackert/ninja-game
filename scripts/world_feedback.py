"""Floating world-space feedback popups (coins, hearts, kills, checkpoints).

Purely visual: popups never touch the simulation RNG or gameplay state, so
replays, netcode prediction and training stay 100% deterministic. They are
drawn in base game coordinates (640x360) on top of the graded world layer
so they stay bright and readable in caves, water and sunlit skies alike.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple

import pygame

from scripts import hd

Color = Tuple[int, int, int]

# Palette aligned with ResultScreen & item_fx
GOLD: Color = (255, 222, 92)
HEART_RED: Color = (255, 112, 128)
CYAN: Color = (140, 232, 255)
AMBER: Color = (255, 240, 148)
WHITE: Color = (248, 248, 252)

MAX_POPUPS = 24
DEFAULT_LIFE = 42
BIG_LIFE = 58
POP_FRAMES = 5
FADE_FRAC = 0.38  # last 38% of lifetime fades smoothly out
FONT_SIZE = 8
OUTLINE: Color = (10, 12, 20)

# Small bounded cache of pre-rendered outlined popup labels: (text, color) -> Surface
_LABEL_CACHE: Dict[Tuple[str, Color], pygame.Surface] = {}
_CACHE_LIMIT = 64


def _label_surface(text: str, color: Color) -> pygame.Surface:
    key = (text, color)
    surf = _LABEL_CACHE.get(key)
    if surf is not None:
        return surf
    from scripts.ui import UI

    font = UI.get_font(FONT_SIZE)
    base = font.render(text, False, color)
    edge = font.render(text, False, OUTLINE)
    w, h = base.get_size()
    surf = pygame.Surface((w + 2, h + 2), pygame.SRCALPHA)
    for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1)):
        surf.blit(edge, (1 + ox, 1 + oy))
    surf.blit(base, (1, 1))
    if len(_LABEL_CACHE) >= _CACHE_LIMIT:
        _LABEL_CACHE.pop(next(iter(_LABEL_CACHE)))
    _LABEL_CACHE[key] = surf
    return surf


@dataclass
class WorldPopup:
    text: str
    x: float
    y: float
    color: Color
    life: int = DEFAULT_LIFE
    age: int = 0
    rise: float = 0.55

    @property
    def alive(self) -> bool:
        return self.age < self.life

    def update(self) -> None:
        # Smooth upward drift that settles gently toward the end
        t = self.age / max(1, self.life)
        self.y -= self.rise * (1.0 - 0.72 * t)
        self.age += 1

    def alpha(self) -> int:
        fade_start = int(self.life * (1.0 - FADE_FRAC))
        if self.age <= fade_start:
            return 255
        rem = max(0, self.life - self.age)
        span = max(1, self.life - fade_start)
        return max(0, min(255, round(255 * rem / span)))


class PopupSystem:
    """Manages floating world-space popups for one level session."""

    def __init__(self) -> None:
        self.items: List[WorldPopup] = []

    def clear(self) -> None:
        self.items.clear()

    def spawn(
        self,
        text: str,
        pos: Tuple[float, float],
        color: Color = GOLD,
        *,
        life: int = DEFAULT_LIFE,
        rise: float = 0.55,
    ) -> None:
        x, y = float(pos[0]), float(pos[1])
        # Stack neatly if another popup just appeared right on top of this spot
        for existing in reversed(self.items):
            if existing.age < 10 and abs(existing.x - x) < 12 and abs(existing.y - y) < 9:
                y = existing.y - 8.5
                break
        self.items.append(WorldPopup(text=text, x=x, y=y, color=color, life=life, rise=rise))
        if len(self.items) > MAX_POPUPS:
            del self.items[: len(self.items) - MAX_POPUPS]

    def update(self) -> None:
        if not self.items:
            return
        alive: List[WorldPopup] = []
        for item in self.items:
            item.update()
            if item.alive:
                alive.append(item)
        self.items = alive

    def render(self, surf: pygame.Surface, offset: Tuple[float, float]) -> None:
        if not self.items:
            return
        ox, oy = offset
        sw, sh = surf.get_size()
        for item in self.items:
            sx = round(item.x - ox)
            sy = round(item.y - oy)
            if sx < -48 or sx > sw + 48 or sy < -24 or sy > sh + 24:
                continue
            label = _label_surface(item.text, item.color)
            if item.age < POP_FRAMES:
                # Subtle pop-in bounce on spawn
                bump = 1.0 + 0.22 * (1.0 - item.age / POP_FRAMES)
                w, h = label.get_size()
                draw = pygame.transform.scale(label, (max(1, round(w * bump)), max(1, round(h * bump))))
            else:
                draw = label
            a = item.alpha()
            if a < 255:
                draw = draw.copy()
                draw.set_alpha(a)
            rect = draw.get_rect(center=(sx, sy))
            surf.blit(hd.plain(draw), rect)


def emit_popup(
    game,
    text: str,
    pos: Tuple[float, float],
    color: Color = GOLD,
    *,
    life: int = DEFAULT_LIFE,
    rise: float = 0.55,
) -> None:
    """Safely emit a popup on `game` if it has a PopupSystem and isn't predicting."""
    if getattr(game, "predicting", False) is True:
        return
    popups = getattr(game, "popups", None)
    if popups is not None:
        popups.spawn(text, pos, color, life=life, rise=rise)


__all__ = [
    "AMBER",
    "BIG_LIFE",
    "CYAN",
    "DEFAULT_LIFE",
    "GOLD",
    "HEART_RED",
    "WHITE",
    "PopupSystem",
    "WorldPopup",
    "emit_popup",
]
