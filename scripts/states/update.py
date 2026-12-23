"""The update screen of the desktop app (scripts/updater.py does the work)."""

from __future__ import annotations

import sys
from typing import Sequence

import pygame

from scripts import gpu_renderer, updater, web_runtime
from scripts.states.base import State
from scripts.ui_widgets import ScrollableListWidget
from scripts.update_apply import UpdateError
from scripts.version import VERSION

RETRY = "Try again"
DOWNLOAD_PAGE = "Open the download page"
BACK = "Back to Menu"
CANCEL = "Cancel"

# What the player can do, by UpdateError.code
_HELP: dict[str, tuple[str, ...]] = {
    "network": ("The download was interrupted.", "Check your internet connection and try again."),
    "damaged": ("The download did not match the release on GitHub.", "Try again in a few minutes."),
    "space": ("There is not enough free disk space.", "Free up about 300 MB and try again."),
    "busy": ("Another window of the game is updating right now.", "Close the other windows and try again."),
    "in_use": ("The game's files are still in use.", "Close all other windows of the game and try again."),
    "start": ("The new version does not start on this computer.", "Please report this on GitHub."),
    "failed": ("Something unexpected went wrong.", "Details are in logs/update.log next to your saves."),
}
_HELP_MAC = {
    "translocated": (
        "macOS runs the game from a protected temporary place.",
        "Quit, move Ninja Game into your Applications folder",
        "with the Finder, and start it from there.",
    ),
    "permission": (
        "macOS does not let the game replace itself.",
        "Allow Ninja Game in the System Settings under",
        "Privacy & Security > App Management, then try again.",
    ),
}
_HELP_WINDOWS = {
    "permission": (
        "Windows does not let the game change its own folder.",
        "Move the Ninja Game folder out of protected places like",
        "Program Files, e.g. to your Documents, then try again.",
    ),
}


def help_lines(code: str) -> tuple[str, ...]:
    by_system = _HELP_MAC if sys.platform == "darwin" else _HELP_WINDOWS
    return by_system.get(code) or _HELP.get(code) or _HELP["failed"]


class UpdateState(State):
    """Downloads the offered release at once; with ``undone``, says why the last update was."""

    living_backdrop = True
    gpu_native = True
    name = "UpdateState"
    VEIL_COLOR = (6, 10, 22)
    VEIL_ALPHA = 168

    def __init__(self, undone: UpdateError | None = None) -> None:
        from scripts.asset_manager import AssetManager
        from scripts.displayManager import DisplayManager
        from scripts.ui import UI

        self._ui = UI
        dm = DisplayManager()
        self.display = pygame.Surface((dm.BASE_W, dm.BASE_H), pygame.SRCALPHA)
        self.bg = AssetManager.get().get_image("background-big.png")
        self.widget = ScrollableListWidget([], visible_rows=3, spacing=46, font_size=20)
        self.undone = undone
        self.job: updater.Update | None = None
        self.request_back = False
        self.quit_requested = False
        self.enter = False
        self._bar_y: float | None = None
        self._veil_surf: pygame.Surface | None = None
        if undone is None:
            self._start()
        self._sync_options()

    # Logic ----------------------------------------------------------
    def _start(self) -> None:
        release = updater.available()
        if release is None:
            self.request_back = True
            return
        self.undone = None
        self.job = updater.Update(release)

    @property
    def error(self) -> UpdateError | None:
        return self.undone or (self.job.error if self.job is not None and self.job.stage == "failed" else None)

    def _options(self) -> list[str]:
        if self.error is not None:
            return [*([RETRY] if updater.available() else []), DOWNLOAD_PAGE, BACK]
        return [CANCEL] if self.job is not None and self.job.stage == "download" else []

    def _sync_options(self) -> None:
        options = self._options()
        if options != self.widget.options:
            self.widget.set_options(options)
            self._bar_y = None

    def pointer_widgets(self):
        return (self.widget,)

    def handle_actions(self, actions: Sequence[str]) -> None:
        for act in actions:
            if act == "menu_up":
                self.widget.move_up()
            elif act == "menu_down":
                self.widget.move_down()
            elif act == "menu_select":
                self.enter = True
            elif act in ("menu_back", "menu_quit"):
                self._leave()

    def _leave(self) -> None:
        if self.error is not None:
            self.request_back = True
        elif self.job is not None and self.job.stage == "download":
            self.job.cancel()
            self.request_back = True

    def update(self, dt: float) -> None:
        if self.enter:
            self.enter = False
            options, index = self.widget.options, self.widget.selected_index
            choice = options[index] if 0 <= index < len(options) else None
            if choice == RETRY:
                self._start()
            elif choice == DOWNLOAD_PAGE:
                web_runtime.open_url(web_runtime.RELEASES_URL)
            elif choice in (BACK, CANCEL):
                self._leave()
        if self.job is not None and self.job.stage == "ready" and not self.quit_requested:
            self.quit_requested = self.job.commit()
        self._sync_options()

    # Drawing --------------------------------------------------------
    def _veil(self, size: tuple[int, int]) -> pygame.Surface:
        veil = self._veil_surf
        if veil is None or veil.get_size() != size:
            veil = self._veil_surf = pygame.Surface(size)
            veil.fill(self.VEIL_COLOR)
            veil.set_alpha(self.VEIL_ALPHA)
        return veil

    def _draw_backdrop(self, surface: pygame.Surface) -> None:
        from scripts import menu_demo

        def shade(pic: pygame.Surface) -> None:
            if gpu_renderer.is_gpu_surface(pic):
                pic.fill_blend((*self.VEIL_COLOR, self.VEIL_ALPHA))  # type: ignore[attr-defined]
            else:
                pic.blit(self._veil(pic.get_size()), (0, 0))

        demo = menu_demo.menu_demo()
        if demo is not None:
            try:
                demo.render(surface, overlay=shade)
                return
            except Exception as exc:  # the screen works without it
                menu_demo.disable(exc)
        self._ui.render_menu_bg(surface, self.display, self.bg)
        surface.blit(self._veil(surface.get_size()), (0, 0))

    def _texts(self) -> tuple[str, tuple[str, ...]]:
        """(title, lines below it)"""
        if self.error is not None:
            kept = f"You are still playing v{VERSION}; your saves are untouched."
            title = "The update was undone" if self.undone else "The update did not work"
            return title, (*help_lines(self.error.code), kept)
        if self.job is None:
            return "", ()
        if self.job.stage == "download":
            mb = 1024 * 1024
            done, total = self.job.received / mb, self.job.release.size / mb
            return f"Updating to v{self.job.release.version}", (f"Downloading: {done:.1f} of {total:.1f} MB",)
        return f"Updating to v{self.job.release.version}", ("Installing. The game restarts by itself in a moment.",)

    def render(self, surface: pygame.Surface) -> None:
        from scripts.menu_theme import (
            ACCENT_RIM,
            PANEL_BG_DEEP,
            TEXT_MUTED,
            TEXT_PRIMARY,
            draw_card,
            draw_divider,
            draw_progress_bar,
            draw_selection_bar,
            glide,
        )

        UI = self._ui
        w, h = surface.get_size()
        self._draw_backdrop(surface)
        card = pygame.Rect(0, 0, min(820, w - 48), 380)
        card.center = (w // 2, h // 2 - 10)
        draw_card(surface, card, bg=PANEL_BG_DEEP, rim=ACCENT_RIM)

        title, lines = self._texts()
        UI.draw_text_with_outline(
            surface, UI.get_font(26), title, card.centerx, card.top + 40, TEXT_PRIMARY, center=True, scale=2
        )
        draw_divider(surface, card.left + 28, card.right - 28, card.top + 76)
        y = card.top + 106
        for i, line in enumerate(lines):
            last = self.error is not None and i == len(lines) - 1
            color = TEXT_MUTED if last else TEXT_PRIMARY
            UI.draw_text_with_outline(surface, UI.get_font(14), line, card.centerx, y, color, center=True, scale=1)
            y += 27
        if self.error is None and self.job is not None:
            bar = pygame.Rect(card.left + 60, card.top + 146, card.w - 120, 18)
            draw_progress_bar(surface, bar, self.job.received / self.job.release.size)

        self.widget.clear_hit_rects()
        spacing = self.widget.spacing
        options = self.widget.options
        if not options:
            return
        rows_y = card.bottom - 22 - spacing // 2 - spacing * (len(options) - 1)
        self._bar_y = glide(self._bar_y, rows_y + spacing * self.widget.selected_index)
        bar_rect = pygame.Rect(0, 0, card.w - 64, spacing - 8)
        bar_rect.center = (card.centerx, round(self._bar_y))
        draw_selection_bar(surface, bar_rect)
        for i, label in enumerate(options):
            ry = rows_y + i * spacing
            color = UI.SELECTOR_COLOR if i == self.widget.selected_index else TEXT_PRIMARY
            UI.draw_text_with_outline(
                surface, UI.get_font(self.widget.font_size), label, card.centerx, ry, color, center=True, scale=2
            )
            row = pygame.Rect(card.left + 32, ry - spacing // 2, card.w - 64, spacing)
            self.widget.record_row(i, row, pad_x=0)
