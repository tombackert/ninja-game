"""The title menu's notice of a newer release (scripts/updater.py finds it).

A small card at the bottom right: the version, the headline of its notes and
the buttons "Update now" and "What's new". It never blocks the menu: the mouse
points at it, Right and Left move between it and the menu. Once closed, only a
pill beside the menu's links is left for that version; the next one gets a
card again (settings.update_dismissed).
"""

from __future__ import annotations

import pygame

from scripts import web_runtime
from scripts.settings import settings
from scripts.transitions import ease_out_cubic
from scripts.ui_widgets import ScrollableListWidget
from scripts.updater import Release

UPDATE, NEWS, CLOSE = range(3)  # the buttons; the pill has only UPDATE

WIDTH = 372
PAD = 16
LINE_H = 18
MAX_LINES = 2  # of the headline
SLIDE_S = 0.35

_slid_in: str | None = None  # the version whose card came in already: it slides once, not at every visit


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


class UpdateCard:
    def __init__(self, release: Release) -> None:
        from scripts.localization import LocalizationService

        self.release = release
        self.loc = LocalizationService.get()
        self.widget = ScrollableListWidget([])
        self.focused = False  # the menu's selection is here, not on its rows
        self.t = SLIDE_S if _slid_in == release.version else 0.0
        self._lines: list[str] | None = None
        self._set_buttons()

    @property
    def open(self) -> bool:
        """The whole card shows, not only the pill."""
        return settings.update_dismissed != self.release.version

    def _set_buttons(self) -> None:
        keys = ("update.now", "update.news", "update.close") if self.open else ("update.pill",)
        self.widget.set_options([self.loc.translate(key, self.release.version) for key in keys])
        self.widget.clear_hit_rects()

    def close(self) -> None:
        settings.update_dismissed = self.release.version
        self.focused = False
        self._set_buttons()

    def focus(self) -> bool:
        """Take the selection from the menu; False while there is nothing to select yet."""
        if not self.widget.hit_rects:
            return False
        self.focused = True
        self.widget.select(UPDATE)
        return True

    def move(self, action: str) -> bool:
        """Move the selection by a menu action; False if it did not move."""
        old = self.widget.selected_index
        if action == "options_left" and old == UPDATE:
            self.focused = False
            return True
        if action == "options_left":
            new = old - 1
        elif action == "options_right":
            new = old + 1
        elif action == "menu_up":
            new = CLOSE
        else:
            new = NEWS if old == CLOSE else old
        self.widget.select(new)  # (ignores what is not there)
        return self.widget.selected_index != old

    def activate(self) -> bool:
        """Press the selected button; True if the update is to start."""
        index = self.widget.selected_index
        if index == NEWS:
            web_runtime.open_url(f"{web_runtime.CHANGELOG_URL}#v{self.release.version}")
        elif index == CLOSE:
            self.close()
        return index == UPDATE

    def update(self, dt: float) -> None:
        global _slid_in
        self.t = min(SLIDE_S, self.t + min(dt, 1 / 30))
        if self.t >= SLIDE_S:
            _slid_in = self.release.version

    # Drawing -----------------------------------------------------------
    def render(self, surface: pygame.Surface, right: int, bottom: int) -> None:
        """Draw the open card with its bottom right corner at (right, bottom)."""
        from scripts.menu_theme import (
            BAR_ACCENT,
            READY_CYAN,
            TEXT_MUTED,
            TEXT_PRIMARY,
            draw_card,
            draw_divider,
            pixel_close_icon,
            pixel_download_icon,
        )
        from scripts.ui import UI

        title_font, font = UI.get_font(14), UI.get_font(12)
        if self._lines is None:
            text = self.release.headline or self.loc.translate("update.no_headline")
            self._lines = wrap(font, text, WIDTH - 2 * PAD - 4, MAX_LINES)
        rect = pygame.Rect(0, 0, WIDTH, 110 + LINE_H * len(self._lines))
        rect.bottomright = (right, bottom)
        slide = 1 - ease_out_cubic(self.t / SLIDE_S)
        rect.x += round((surface.get_width() - rect.x) * slide)
        draw_card(surface, rect, shadow_offset=6)

        surface.blit(pixel_download_icon(), (rect.x + PAD, rect.y + 14))
        title = self.loc.translate("update.title")
        x, y = rect.x + 44, rect.y + 13
        UI.draw_text_with_outline(surface, title_font, title, x, y, TEXT_PRIMARY)
        x += title_font.size(f"{title} ")[0]
        UI.draw_text_with_outline(surface, title_font, f"v{self.release.version}", x, y, READY_CYAN)
        draw_divider(surface, rect.x + PAD, rect.right - PAD, rect.y + 40)
        for i, line in enumerate(self._lines):
            UI.draw_text_with_outline(surface, font, line, rect.x + PAD + 1, rect.y + 50 + i * LINE_H, TEXT_MUTED)

        button_w = (WIDTH - 2 * PAD - 8) // 2
        update = pygame.Rect(rect.x + PAD, rect.bottom - 44, button_w, 30)
        news = update.move(button_w + 8, 0)
        close = pygame.Rect(rect.right - 34, rect.y + 9, 26, 26)
        self._draw_button(surface, update, UPDATE, primary=True)
        self._draw_button(surface, news, NEWS)
        selected = self.focused and self.widget.selected_index == CLOSE
        icon = pixel_close_icon(BAR_ACCENT if selected else TEXT_MUTED)
        surface.blit(icon, icon.get_rect(center=close.center))
        # Not clickable while it moves: it must not slide under a click meant for something else
        settled = self.t >= SLIDE_S
        self.widget.hit_rects = [(UPDATE, update), (NEWS, news), (CLOSE, close)] if settled else []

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

    def render_pill(self, surface: pygame.Surface, right: int, bottom: int) -> None:
        """Draw what is left of the closed card, in line with the menu's link pills."""
        from scripts.menu_theme import READY_CYAN, draw_link_pills

        link = (self.widget.options[UPDATE], "update", READY_CYAN)
        hover = (right - 1, bottom - 1) if self.focused else None
        hits = draw_link_pills(surface, [link], right=right, bottom=bottom, hover_pos=hover, dot_urls=("update",))
        self.widget.hit_rects = [(UPDATE, hits[0][0])]
