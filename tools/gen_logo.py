"""Draw the title screen's pixel-art logo: data/images/logo.png.

    python tools/gen_logo.py

The letters come from the game's own pixel font (data/font.ttf, an 8 px
grid) at twice its size for NINJA and its size for GAME, filled with a
warm gradient, outlined, given a top highlight and a hard drop shadow,
with the store's ninja star on either side of GAME. The image is kept at
pixel size; the menu scales it up by a whole number (scripts/menu_demo.py).
"""

from __future__ import annotations

import os

import pygame

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONT = os.path.join(ROOT, "data", "font.ttf")
STAR = os.path.join(ROOT, "data", "images", "star.png")
OUT = os.path.join(ROOT, "data", "images", "logo.png")

OUTLINE = (27, 24, 43)
SHADOW = (27, 24, 43, 150)
HIGHLIGHT = (255, 252, 236)
# Top to bottom: cream, sun, the menu's orange (UI.SELECTOR_COLOR), ember
GRADIENT = [(255, 236, 170), (255, 205, 100), (221, 110, 66), (170, 66, 50)]
GAME_COLOR = (233, 244, 250)
GAP = 3  # px between NINJA and GAME


def _mask(text: str, size: int, spacing: int = 0) -> pygame.Surface:
    """`text` in the pixel font, white on transparent, with `spacing` px between letters."""
    font = pygame.font.Font(FONT, size)
    glyphs = [font.render(ch, False, (255, 255, 255)) for ch in text]
    w = sum(g.get_width() for g in glyphs) + spacing * (len(glyphs) - 1)
    surf = pygame.Surface((w, font.get_height()), pygame.SRCALPHA)
    x = 0
    for g in glyphs:
        surf.blit(g, (x, 0))
        x += g.get_width() + spacing
    return surf.subsurface(surf.get_bounding_rect()).copy()


def _lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _gradient(y: int, h: int) -> tuple:
    t = y / max(1, h - 1) * (len(GRADIENT) - 1)
    i = min(int(t), len(GRADIENT) - 2)
    return _lerp(GRADIENT[i], GRADIENT[i + 1], t - i)


def _fill(mask: pygame.Surface, color_at) -> pygame.Surface:
    """`mask`'s pixels coloured by `color_at(x, y)`."""
    out = pygame.Surface(mask.get_size(), pygame.SRCALPHA)
    for y in range(mask.get_height()):
        for x in range(mask.get_width()):
            if mask.get_at((x, y)).a:
                out.set_at((x, y), color_at(x, y))
    return out


def _solid(mask: pygame.Surface, color) -> pygame.Surface:
    return _fill(mask, lambda _x, _y: color)


def _outlined(face: pygame.Surface, mask: pygame.Surface, shadow: int) -> pygame.Surface:
    """`face` with a 1 px outline around it and a hard shadow `shadow` px below."""
    w, h = mask.get_size()
    out = pygame.Surface((w + 2, h + 2 + shadow), pygame.SRCALPHA)
    edge = _solid(mask, OUTLINE)
    out.blit(_solid(mask, SHADOW), (1, 1 + shadow))
    for dy in range(shadow):  # the outline goes down with the shadow
        out.blit(_solid(mask, SHADOW), (1, 2 + dy))
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1)):
        out.blit(edge, (1 + dx, 1 + dy))
    out.blit(face, (1, 1))
    return out


def _highlight(mask: pygame.Surface, face: pygame.Surface) -> pygame.Surface:
    """A light top edge: each lit pixel with nothing lit above it."""
    for y in range(mask.get_height()):
        for x in range(mask.get_width()):
            if mask.get_at((x, y)).a and (y == 0 or not mask.get_at((x, y - 1)).a):
                face.set_at((x, y), HIGHLIGHT)
    return face


def build() -> pygame.Surface:
    ninja_mask = _mask("NINJA", 16, spacing=1)
    h = ninja_mask.get_height()
    ninja = _outlined(_highlight(ninja_mask, _fill(ninja_mask, lambda _x, y: _gradient(y, h))), ninja_mask, 2)

    game_mask = _mask("GAME", 8, spacing=2)
    game = _outlined(_solid(game_mask, GAME_COLOR), game_mask, 1)
    star = pygame.image.load(STAR).convert_alpha()

    # GAME between two stars, under NINJA, both centered
    row_w = game.get_width() + 2 * (star.get_width() + 3)
    w = max(ninja.get_width(), row_w)
    out = pygame.Surface((w, ninja.get_height() + GAP + max(game.get_height(), star.get_height())), pygame.SRCALPHA)
    out.blit(ninja, ((w - ninja.get_width()) // 2, 0))
    y = ninja.get_height() + GAP
    x = (w - row_w) // 2
    sy = y + (game.get_height() - 1 - star.get_height()) // 2
    out.blit(star, (x, sy))
    out.blit(game, (x + star.get_width() + 3, y))
    out.blit(pygame.transform.flip(star, True, False), (x + row_w - star.get_width(), sy))
    return out


def main() -> None:
    pygame.init()
    pygame.display.set_mode((1, 1))  # convert_alpha needs a display
    logo = build()
    pygame.image.save(logo, OUT)
    print(f"{OUT}: {logo.get_width()}x{logo.get_height()}")


if __name__ == "__main__":
    main()
