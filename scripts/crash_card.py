"""The title menu's offer to report the last crash (scripts/crash_report.py wrote it down).

A card (scripts/corner_card.py) with the buttons "Report" and "No thanks".
"Report" opens a GitHub issue with the report filled in, which the player reads
and sends there. Either way the card does not come back for that crash.
"""

from __future__ import annotations

import pygame

from scripts import crash_report, web_runtime
from scripts.corner_card import FIRST, PAD, CornerCard


class CrashCard(CornerCard):
    max_lines = 4

    def __init__(self, report: crash_report.Report) -> None:
        super().__init__([])
        self.widget.set_options([self.loc.translate(f"crash.{key}") for key in ("report", "no", "close")])
        self.report = report
        self._gone = False
        self._no_browser = False

    @property
    def gone(self) -> bool:
        return self._gone

    def text(self) -> str:
        if self._no_browser:
            return self.loc.translate("crash.no_browser")
        return self.loc.translate("crash.text")

    def close(self) -> None:
        crash_report.dismiss()
        self.focused = False
        self._gone = True

    def activate(self) -> bool:
        if self.widget.selected_index == FIRST and not web_runtime.open_url(crash_report.issue_url(self.report.text)):
            self._no_browser, self._lines = True, None  # say where the report is instead
        else:
            self.close()
        return False

    def draw_title(self, surface: pygame.Surface, rect: pygame.Rect) -> None:
        from scripts.menu_theme import TEXT_PRIMARY, pixel_warning_icon
        from scripts.ui import UI

        surface.blit(pixel_warning_icon(), (rect.x + PAD, rect.y + 13))
        title = self.loc.translate("crash.title")
        UI.draw_text_with_outline(surface, UI.get_font(14), title, rect.x + 44, rect.y + 13, TEXT_PRIMARY)
