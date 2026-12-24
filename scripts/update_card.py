"""The title menu's notice of a newer release (scripts/updater.py finds it).

A card (scripts/corner_card.py) with the version, the headline of its notes and
the buttons "Update now" and "What's new". Once closed, only a pill beside the
menu's links is left for that version; the next one gets a card again
(settings.update_dismissed).
"""

from __future__ import annotations

import pygame

from scripts import web_runtime
from scripts.corner_card import CLOSE, PAD, SLIDE_S, CornerCard
from scripts.settings import settings
from scripts.updater import Release

UPDATE, NEWS = range(2)  # the buttons beside CLOSE; the pill has only UPDATE

_slid_in: str | None = None  # the version whose card came in already: it slides once, not at every visit


class UpdateCard(CornerCard):
    has_news = True

    def __init__(self, release: Release) -> None:
        super().__init__([], slid_in=_slid_in == release.version)
        self.release = release
        self._set_buttons()

    @property
    def open(self) -> bool:
        """The whole card shows, not only the pill."""
        return settings.update_dismissed != self.release.version

    def text(self) -> str:
        return self.release.headline or self.loc.translate("update.no_headline")

    def _set_buttons(self) -> None:
        keys = ("update.now", "update.news", "update.close") if self.open else ("update.pill",)
        self.widget.set_options([self.loc.translate(key, self.release.version) for key in keys])
        self.widget.clear_hit_rects()

    def close(self) -> None:
        settings.update_dismissed = self.release.version
        self.focused = False
        self._set_buttons()

    def activate(self) -> bool:
        index = self.widget.selected_index
        if index == NEWS:
            web_runtime.open_url(f"{web_runtime.CHANGELOG_URL}#v{self.release.version}")
        elif index == CLOSE:
            self.close()
        return index == UPDATE

    def update(self, dt: float) -> None:
        global _slid_in
        super().update(dt)
        if self.t >= SLIDE_S:
            _slid_in = self.release.version

    def draw_title(self, surface: pygame.Surface, rect: pygame.Rect) -> None:
        from scripts.menu_theme import READY_CYAN, TEXT_PRIMARY, pixel_download_icon
        from scripts.ui import UI

        font = UI.get_font(14)
        surface.blit(pixel_download_icon(), (rect.x + PAD, rect.y + 14))
        title = self.loc.translate("update.title")
        x, y = rect.x + 44, rect.y + 13
        UI.draw_text_with_outline(surface, font, title, x, y, TEXT_PRIMARY)
        x += font.size(f"{title} ")[0]
        UI.draw_text_with_outline(surface, font, f"v{self.release.version}", x, y, READY_CYAN)

    def render_pill(self, surface: pygame.Surface, right: int, bottom: int) -> None:
        from scripts.menu_theme import READY_CYAN, draw_link_pills

        link = (self.widget.options[UPDATE], "update", READY_CYAN)
        hover = (right - 1, bottom - 1) if self.focused else None
        hits = draw_link_pills(surface, [link], right=right, bottom=bottom, hover_pos=hover, dot_urls=("update",))
        self.widget.hit_rects = [(UPDATE, hits[0][0])]
