"""A small card at the bottom right of the title menu.

It never blocks the menu: the mouse points at it, Right and Left move between
it and the menu. scripts/update_card.py offers a newer release on one,
scripts/crash_card.py to report a crash.
"""

from __future__ import annotations

from typing import Sequence

import pygame

from scripts.transitions import ease_out_cubic
from scripts.ui_widgets import ScrollableListWidget

FIRST, SECOND, CLOSE = range(3)  # the buttons: two in a row and the cross in the corner

WIDTH = 372
PAD = 16
LINE_H = 18
SLIDE_S = 0.35


def wrap(font: pygame.font.Font, text: str, width: int, max_lines: int) -> list[str]:
    """`text` in lines of at most `width` pixels; what does not fit is cut with ".."."""
    from scripts.menu_theme import truncate_text

    lines: list[str] = []
    for word in text.split():
        if lines and font.size(f"{lines[-1]} {word}")[0] <= width:
            lines[-1] += f" {word}"
        else:
            lines.append(word)
    if len(lines) > max_lines:
        lines[max_lines - 1 :] = [" ".join(lines[max_lines - 1 :])]
    return [truncate_text(font, line, width) for line in lines]


class CornerCard:
    max_lines = 2  # of the text
    has_news = False  # it has a "What's new" of its own, so the menu needs none

    def __init__(self, labels: Sequence[str], slid_in: bool = False) -> None:
        from scripts.localization import LocalizationService

        self.loc = LocalizationService.get()
        self.widget = ScrollableListWidget(list(labels))
        self.focused = False  # the menu's selection is here, not on its rows
        self.t = SLIDE_S if slid_in else 0.0
        self._lines: list[str] | None = None

    @property
    def open(self) -> bool:
        """The whole card shows."""
        return True

    @property
    def gone(self) -> bool:
        """Nothing is left of it: the menu forgets it."""
        return False

    def text(self) -> str:
        raise NotImplementedError

    def draw_title(self, surface: pygame.Surface, rect: pygame.Rect) -> None:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    def activate(self) -> bool:
        """Press the selected button; True if the update is to start."""
        raise NotImplementedError

    def render_pill(self, surface: pygame.Surface, right: int, bottom: int) -> None:
        """Draw what is left of the closed card, in line with the menu's link pills."""

    def focus(self) -> bool:
        """Take the selection from the menu; False while there is nothing to select yet."""
        if not self.widget.hit_rects:
            return False
        self.focused = True
        self.widget.select(FIRST)
        return True

    def move(self, action: str) -> bool:
        """Move the selection by a menu action; False if it did not move."""
        old = self.widget.selected_index
        if action == "options_left" and old == FIRST:
            self.focused = False
            return True
        if action == "options_left":
            new = old - 1
        elif action == "options_right":
            new = old + 1
        elif action == "menu_up":
            new = CLOSE
        else:
            new = SECOND if old == CLOSE else old
        self.widget.select(new)  # (ignores what is not there)
        return self.widget.selected_index != old

    def update(self, dt: float) -> None:
        self.t = min(SLIDE_S, self.t + min(dt, 1 / 30))

    # Drawing -----------------------------------------------------------
    def render(self, surface: pygame.Surface, right: int, bottom: int) -> None:
        """Draw the open card with its bottom right corner at (right, bottom)."""
        from scripts.menu_theme import BAR_ACCENT, TEXT_MUTED, draw_card, draw_divider, pixel_close_icon
        from scripts.ui import UI

        font = UI.get_font(12)
        if self._lines is None:
            self._lines = wrap(font, self.text(), WIDTH - 2 * PAD - 4, self.max_lines)
        rect = pygame.Rect(0, 0, WIDTH, 110 + LINE_H * len(self._lines))
        rect.bottomright = (right, bottom)
        slide = 1 - ease_out_cubic(self.t / SLIDE_S)
        rect.x += round((surface.get_width() - rect.x) * slide)
        draw_card(surface, rect, shadow_offset=6)

        self.draw_title(surface, rect)
        draw_divider(surface, rect.x + PAD, rect.right - PAD, rect.y + 40)
        for i, line in enumerate(self._lines):
            UI.draw_text_with_outline(surface, font, line, rect.x + PAD + 1, rect.y + 50 + i * LINE_H, TEXT_MUTED)

        button_w = (WIDTH - 2 * PAD - 8) // 2
        first = pygame.Rect(rect.x + PAD, rect.bottom - 44, button_w, 30)
        second = first.move(button_w + 8, 0)
        close = pygame.Rect(rect.right - 34, rect.y + 9, 26, 26)
        self._draw_button(surface, first, FIRST, primary=True)
        self._draw_button(surface, second, SECOND)
        selected = self.focused and self.widget.selected_index == CLOSE
        icon = pixel_close_icon(BAR_ACCENT if selected else TEXT_MUTED)
        surface.blit(icon, icon.get_rect(center=close.center))
        # Not clickable while it moves: it must not slide under a click meant for something else
        settled = self.t >= SLIDE_S
        self.widget.hit_rects = [(FIRST, first), (SECOND, second), (CLOSE, close)] if settled else []

    def _draw_button(self, surface: pygame.Surface, rect: pygame.Rect, index: int, primary: bool = False) -> None:
        from scripts.menu_theme import (
            ACCENT,
            BAR_ACCENT,
            PILL_ACTIVE_BG,
            PILL_BG,
            READY_CYAN,
            TEXT_PRIMARY,
            draw_pill,
        )
        from scripts.ui import UI

        selected = self.focused and self.widget.selected_index == index
        border = (*BAR_ACCENT, 255) if selected else (*READY_CYAN, 220) if primary else (*ACCENT, 120)
        draw_pill(surface, rect, bg=PILL_ACTIVE_BG if primary and not selected else PILL_BG, border=border)
        color = UI.SELECTOR_COLOR if selected else READY_CYAN if primary else TEXT_PRIMARY
        label = self.widget.options[index]
        UI.draw_text_with_outline(surface, UI.get_font(12), label, rect.centerx, rect.centery, color, center=True)
