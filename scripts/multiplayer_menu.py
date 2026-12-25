"""Multiplayer menu states (MP-08) in the unified Card Design System.

Host/join flow:
- ``MultiplayerMenuState``: host, join a friend, join by address; shows
  this installation's friend code in a HUD pill.
- ``HostSetupState``: pick campaign level and Race/Co-op mode inside a
  two-column card layout before spawning the dedicated server.
- ``FriendsState``: friends by code with crisp pixel status dots, who of them
  is hosting; add/remove friends inside a card.
- ``JoiningState``: finds the friend's game through the rendezvous and
  punches a direct path to it (scripts/network/online.py).
- ``JoinGameState``: enter the host's address (ip[:port]) in a styled card
  input field and connect (remembers the last one).
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pygame

from scripts.input_devices import prompt
from scripts.level_info import level_name
from scripts.network.online import Background, Identity, JoinOnline, call_rendezvous, normalize_code
from scripts.state_manager import State
from scripts.ui_widgets import BackButton, ScrollableListWidget

DEFAULT_PORT = 7777


def get_lan_ip() -> str:
    """Best-effort LAN IP discovery (no packets are actually sent)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
        finally:
            s.close()
    except OSError:
        return "127.0.0.1"


def default_player_name() -> str:
    return os.environ.get("NINJA_PLAYER_NAME") or os.environ.get("USER") or "Player"


def start_host_server(
    level: int,
    port: int = DEFAULT_PORT,
    name: str = "",
    mode: str = "race",
    host_token: str = "",
) -> subprocess.Popen:
    """Spawn the dedicated server subprocess for a hosted game (online: friends join by code)."""
    cmd = [
        sys.executable,
        "server.py",
        "--port",
        str(port),
        "--level",
        str(level),
        "--mode",
        mode,
        "--parent-pid",
        str(os.getpid()),
    ]
    if host_token:
        cmd += ["--host-token", host_token]
    if name:
        cmd += ["--online", "--name", name]
    return subprocess.Popen(cmd, cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def parse_address(text: str) -> Tuple[str, int]:
    """Parse 'host' or 'host:port' into an address tuple."""
    text = text.strip()
    if ":" in text:
        host, _, port_str = text.rpartition(":")
        try:
            return host or "127.0.0.1", int(port_str)
        except ValueError:
            return text, DEFAULT_PORT
    return text or "127.0.0.1", DEFAULT_PORT


class MultiplayerMenuState(State):
    """Submenu: Host Game / Join Friend / Join by IP / Back."""

    gpu_native = True
    living_backdrop = True
    name = "MultiplayerMenuState"

    def __init__(self) -> None:
        from scripts.displayManager import DisplayManager
        from scripts.localization import LocalizationService
        from scripts.ui import UI

        self.loc = LocalizationService.get()
        self._ui = UI
        self.dm = DisplayManager()
        self.display = pygame.Surface((self.dm.BASE_W, self.dm.BASE_H), pygame.SRCALPHA)
        self.bg = pygame.image.load("data/images/background-big.png")
        self.options_keys = ["mp.host", "mp.friends", "mp.join", "mp.back"]
        self.code = Identity.load().code
        self.widget = ScrollableListWidget(
            [self.loc.translate(k) for k in self.options_keys],
            visible_rows=4,
            spacing=54,
            font_size=26,
        )
        self.enter = False
        self.request_back = False
        self.next_action: Optional[str] = None
        self.error: Optional[str] = None
        self._bar_y: Optional[float] = None

    def pointer_widgets(self):
        return (self.widget,)

    def pointer_back(self) -> None:
        """The mouse's back button (the list has its own Back row)."""
        self.request_back = True

    def handle_actions(self, actions: Sequence[str]) -> None:
        for act in actions:
            if act == "menu_up":
                self.widget.move_up()
            elif act == "menu_down":
                self.widget.move_down()
            elif act == "menu_select":
                self.enter = True
            elif act in ("menu_back", "menu_quit"):
                self.request_back = True

    def update(self, dt: float) -> None:
        if self.enter:
            key = self.options_keys[self.widget.selected_index]
            if key == "mp.host":
                self.next_action = "host"
            elif key == "mp.friends":
                self.next_action = "friends"
            elif key == "mp.join":
                self.next_action = "join"
            else:
                self.request_back = True
            self.enter = False

    def render(self, surface: pygame.Surface) -> None:
        from scripts.menu_theme import (
            ACCENT_RIM,
            PANEL_BG_DEEP,
            PILL_WARN_BG,
            READY_CYAN,
            TEXT_MUTED,
            TEXT_PRIMARY,
            WARN_RED,
            draw_card,
            draw_divider,
            draw_pill,
            draw_selection_bar,
            glide,
        )

        UI = self._ui
        W, H = surface.get_size()
        cx, cy = W // 2, H // 2
        UI.render_menu_bg(surface, self.display, self.bg)

        spacing = self.widget.spacing
        panel_w = min(500, max(280, W - 80))
        panel_h = 98 + spacing * len(self.options_keys)
        panel = pygame.Rect(0, 0, panel_w, panel_h)
        panel.center = (cx, cy + 22)

        # Title above card (same hierarchy as PauseState / OptionsState)
        UI.draw_text_with_outline(
            surface=surface,
            font=UI.get_font(48),
            text=self.loc.translate("mp.title"),
            x=cx,
            y=panel.top - 52,
            text_color=TEXT_PRIMARY,
            center=True,
            scale=3,
        )

        draw_card(surface, panel)

        # Friend code badge at top of card
        code_pill = pygame.Rect(panel.left + 26, panel.top + 18, panel.w - 52, 34)
        draw_pill(surface, code_pill, bg=PANEL_BG_DEEP, border=ACCENT_RIM, radius=4, outer_border=False)
        lbl_f = UI.get_font(14)
        code_f = UI.get_font(16)
        UI.draw_text_with_outline(
            surface,
            lbl_f,
            "FRIEND CODE",
            code_pill.left + 14,
            code_pill.centery - lbl_f.get_height() // 2,
            TEXT_MUTED,
            scale=1,
        )
        cw = code_f.size(self.code)[0]
        UI.draw_text_with_outline(
            surface,
            code_f,
            self.code,
            code_pill.right - 14 - cw,
            code_pill.centery - code_f.get_height() // 2,
            READY_CYAN,
            scale=2,
        )
        draw_divider(surface, panel.left + 24, panel.right - 24, panel.top + 64)

        # Gliding selection highlight bar
        options_y = panel.top + 80 + spacing // 2
        target_y = options_y + spacing * max(0, self.widget.selected_index)
        self._bar_y = glide(self._bar_y, target_y)
        bar_rect = pygame.Rect(panel.left + 22, 0, panel.w - 44, spacing - 8)
        bar_rect.centery = round(self._bar_y)
        draw_selection_bar(surface, bar_rect)

        # Options rows (full-width click targets)
        font = UI.get_font(self.widget.font_size)
        self.widget.clear_hit_rects()
        for i, label in enumerate(self.widget.options):
            ry = options_y + i * spacing
            is_sel = i == self.widget.selected_index
            color = UI.SELECTOR_COLOR if is_sel else TEXT_PRIMARY
            UI.draw_text_with_outline(
                surface=surface,
                font=font,
                text=label,
                x=cx,
                y=ry,
                text_color=color,
                center=True,
                scale=3,
            )
            row_hit = pygame.Rect(panel.left + 22, ry - spacing // 2, panel.w - 44, spacing)
            self.widget.record_row(i, row_hit, pad_x=0)

        # Error banner pill below card if present
        if self.error:
            err_f = UI.get_font(15)
            ew = min(panel_w, err_f.size(self.error)[0] + 32)
            err_r = pygame.Rect(cx - ew // 2, panel.bottom + 14, ew, 34)
            draw_pill(surface, err_r, bg=PILL_WARN_BG, border=(*WARN_RED, 220), radius=4)
            UI.draw_text_with_outline(
                surface, err_f, self.error, err_r.centerx, err_r.centery, WARN_RED, center=True, scale=2
            )

        # Clean bottom footer hint
        hint = f"{self.loc.translate('menu.enter_hint')}  /  {prompt('back')} {self.loc.translate('mp.back')}"
        h_font = UI.get_font(14)
        UI.draw_text_with_outline(surface, h_font, hint, cx, H - 28, TEXT_MUTED, center=True, scale=2)


class JoinGameState(State):
    """Text entry for the host address inside a styled card, then connect."""

    gpu_native = True
    living_backdrop = True
    name = "JoinGameState"

    def __init__(self, initial: str = "") -> None:
        from scripts.displayManager import DisplayManager
        from scripts.localization import LocalizationService
        from scripts.ui import UI

        self.loc = LocalizationService.get()
        self._ui = UI
        self.dm = DisplayManager()
        self.display = pygame.Surface((self.dm.BASE_W, self.dm.BASE_H), pygame.SRCALPHA)
        self.bg = pygame.image.load("data/images/background-big.png")
        self.text = initial or "127.0.0.1"
        self.back: BackButton = BackButton()
        self.request_back = False
        self.join_request: Optional[Tuple[str, int]] = None
        self._connect_rect: Optional[pygame.Rect] = None
        self._connect_hovered = False

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        for e in events:
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_BACKSPACE:
                    self.text = self.text[:-1]
                elif e.unicode and (e.unicode.isalnum() or e.unicode in ".:-_"):
                    if len(self.text) < 40:
                        self.text += e.unicode
            elif e.type == pygame.MOUSEMOTION:
                self._connect_hovered = bool(self._connect_rect is not None and self._connect_rect.collidepoint(e.pos))
            elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                if self._connect_rect is not None and self._connect_rect.collidepoint(e.pos) and self.text.strip():
                    self.join_request = parse_address(self.text)

    def handle_actions(self, actions: Sequence[str]) -> None:
        for act in actions:
            if act == "menu_select" and self.text.strip():
                self.join_request = parse_address(self.text)
            elif act == "menu_quit":
                self.request_back = True

    def render(self, surface: pygame.Surface) -> None:
        from scripts.menu_theme import (
            BAR_ACCENT,
            PANEL_BG_DEEP,
            PILL_ACTIVE_BG,
            READY_CYAN,
            TEXT_MUTED,
            TEXT_PRIMARY,
            draw_card,
            draw_pill,
        )

        UI = self._ui
        W, H = surface.get_size()
        cx, cy = W // 2, H // 2
        UI.render_menu_bg(surface, self.display, self.bg)

        panel_w = min(560, max(280, W - 80))
        panel_h = 220
        panel = pygame.Rect(0, 0, panel_w, panel_h)
        panel.center = (cx, cy + 16)

        UI.draw_text_with_outline(
            surface=surface,
            font=UI.get_font(46),
            text=self.loc.translate("mp.join_title"),
            x=cx,
            y=panel.top - 52,
            text_color=TEXT_PRIMARY,
            center=True,
            scale=3,
        )

        draw_card(surface, panel)

        UI.draw_text_with_outline(
            surface, UI.get_font(15), "HOST ADDRESS (IP[:PORT])", panel.left + 28, panel.top + 24, TEXT_MUTED, scale=2
        )

        # Recessed input box with blinking caret
        box = pygame.Rect(panel.left + 28, panel.top + 54, panel.w - 56, 54)
        draw_pill(surface, box, bg=PANEL_BG_DEEP, border=(*READY_CYAN, 220), radius=5, outer_border=False)
        blink = (pygame.time.get_ticks() // 450) % 2 == 0
        display_txt = self.text + ("_" if blink else " ")
        UI.draw_text_with_outline(
            surface=surface,
            font=UI.get_font(26),
            text=display_txt,
            x=box.centerx,
            y=box.centery,
            text_color=TEXT_PRIMARY,
            center=True,
            scale=2,
        )

        # Connect CTA pill
        cta = pygame.Rect(panel.left + 28, box.bottom + 24, panel.w - 56, 42)
        self._connect_rect = cta
        draw_pill(
            surface,
            cta,
            bg=PILL_ACTIVE_BG,
            border=(*BAR_ACCENT, 240) if self._connect_hovered else (*READY_CYAN, 200),
            radius=5,
        )
        UI.draw_text_with_outline(
            surface,
            UI.get_font(18),
            self.loc.translate("mp.connect_btn"),
            cta.centerx,
            cta.centery,
            TEXT_PRIMARY if self._connect_hovered else UI.SELECTOR_COLOR,
            center=True,
            scale=2,
        )

        self.back.render(surface)
        hint = self.loc.translate("mp.join_hint")
        h_font = UI.get_font(14)
        UI.draw_text_with_outline(surface, h_font, hint, W - 24 - h_font.size(hint)[0], H - 36, TEXT_MUTED, scale=2)


class _MenuScreen(State):
    """Background, header and footer shared by the online menu screens."""

    gpu_native = True
    living_backdrop = True

    def __init__(self) -> None:
        from scripts.displayManager import DisplayManager
        from scripts.localization import LocalizationService
        from scripts.ui import UI

        self.loc = LocalizationService.get()
        self._ui = UI
        self.dm = DisplayManager()
        self.display = pygame.Surface((self.dm.BASE_W, self.dm.BASE_H), pygame.SRCALPHA)
        self.bg = pygame.image.load("data/images/background-big.png")
        self.back: BackButton = BackButton()

    def _render_frame(self, surface: pygame.Surface, title: str, hint: str, *, title_y: int = 52) -> None:
        """Background, crisp title, pill back button bottom-left, and muted hint bottom-right."""
        from scripts.menu_theme import TEXT_MUTED, TEXT_PRIMARY

        UI = self._ui
        W, H = surface.get_size()
        UI.render_menu_bg(surface, self.display, self.bg)
        UI.draw_text_with_outline(
            surface=surface,
            font=UI.get_font(42),
            text=title,
            x=W // 2,
            y=title_y,
            text_color=TEXT_PRIMARY,
            center=True,
            scale=3,
        )
        self.back.render(surface)
        if hint:
            h_font = UI.get_font(14)
            UI.draw_text_with_outline(surface, h_font, hint, W - 24 - h_font.size(hint)[0], H - 36, TEXT_MUTED, scale=2)


class FriendsState(_MenuScreen):
    """Friends by code: who is hosting right now; Enter joins, the last row adds a friend.

    Typing a code needs letters, so only the arrow keys move the selection
    here (W/S would be part of a code). Delete or Backspace on a friend
    asks once, the second press removes it.
    """

    name = "FriendsState"
    STATUS_POLL_S = 3.0
    ROW_SPACING = 46

    def __init__(self) -> None:
        super().__init__()
        self.identity = Identity.load()
        self.status: Dict[str, Dict[str, Any]] = {}
        self.status_error = ""
        self._call: Optional[Background] = None
        self._next_poll = 0.0
        self.selected = 0
        self._row_hits = ScrollableListWidget([], spacing=self.ROW_SPACING)
        self.adding = False
        self.text = ""
        self.message = ""
        self._confirm_remove: Optional[str] = None
        self.request_back = False
        self.join_request: Optional[Tuple[str, str]] = None
        self._bar_y: Optional[float] = None

    @property
    def rows(self) -> List[Optional[Dict[str, str]]]:
        """The friends, then None for the "add friend" row."""
        return [*self.identity.friends, None]

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        for e in events:
            if e.type != pygame.KEYDOWN:
                continue
            if self.adding:
                if e.key == pygame.K_BACKSPACE:
                    self.text = self.text[:-1]
                elif e.unicode and (e.unicode.isalnum() or e.unicode == "-") and len(self.text) < 12:
                    self.text += e.unicode.upper()
            elif e.key in (pygame.K_DELETE, pygame.K_BACKSPACE):
                friend = self.rows[self.selected]
                if friend is None:
                    continue
                if self._confirm_remove == friend["code"]:
                    self.identity.remove_friend(friend["code"])
                    self.selected = min(self.selected, len(self.rows) - 1)
                    self._confirm_remove = None
                    self.message = ""
                else:
                    self._confirm_remove = friend["code"]
                    self.message = self.loc.translate("mp.remove_confirm").format(name=_friend_label(friend))

    def pointer_widgets(self):
        return () if self.adding else (self._row_hits,)

    def pointer_select(self, widget, index: int) -> None:
        if index != self.selected:
            self.selected = index
            self._confirm_remove = None
            self.message = ""

    def pointer_scroll(self, widget, steps: int) -> None:
        self.pointer_select(widget, max(0, min(len(self.rows) - 1, self.selected + steps)))

    def handle_actions(self, actions: Sequence[str]) -> None:
        for act in actions:
            if act == "menu_quit":
                if self.adding:
                    self.adding = False
                    self.message = ""
                else:
                    self.request_back = True
            elif act == "menu_select":
                self._select()
            elif act in ("menu_up", "menu_down") and not self.adding:
                step = -1 if act == "menu_up" else 1
                self.selected = (self.selected + step) % len(self.rows)
                self._confirm_remove = None
                self.message = ""

    def _select(self) -> None:
        if self.adding:
            code = normalize_code(self.text)
            if code is None:
                self.message = self.loc.translate("mp.code_invalid")
            elif code == self.identity.code:
                self.message = self.loc.translate("mp.code_own")
            elif not self.identity.add_friend(code):
                self.message = self.loc.translate("mp.code_known")
            else:
                self.adding = False
                self.text = ""
                self.message = ""
                self.selected = len(self.identity.friends) - 1
                self._next_poll = 0.0
            return
        friend = self.rows[self.selected]
        if friend is None:
            self.adding = True
            self.text = ""
            self.message = ""
            return
        status = self.status.get(friend["code"], {})
        if status.get("hosting"):
            self.join_request = (friend["code"], status.get("name") or _friend_label(friend))
        else:
            self.message = self.loc.translate("mp.not_hosting").format(name=_friend_label(friend))

    def update(self, dt: float) -> None:
        now = time.monotonic()
        if self._call is not None and self._call.done:
            call, self._call = self._call, None
            if call.error is not None:
                self.status_error = self.loc.translate("mp.rendezvous_unreachable")
            else:
                self.status_error = ""
                self.status = call.result.get("friends", {})
                for code, st in self.status.items():
                    if st.get("name"):
                        self.identity.set_friend_name(code, st["name"])
        codes = [f["code"] for f in self.identity.friends]
        if self._call is None and codes and now >= self._next_poll:
            self._next_poll = now + self.STATUS_POLL_S
            self._call = Background(call_rendezvous, "/v1/status", {"codes": codes})

    def render(self, surface: pygame.Surface) -> None:
        from scripts.menu_theme import (
            ACCENT_RIM,
            AMBER,
            PANEL_BG_DEEP,
            PILL_BG,
            PILL_SUCCESS_BG,
            READY_CYAN,
            SUCCESS_GREEN,
            TEXT_LOCKED,
            TEXT_MUTED,
            TEXT_PRIMARY,
            WARN_RED,
            draw_card,
            draw_divider,
            draw_pill,
            draw_selection_bar,
            glide,
            pixel_status_dot,
        )

        UI = self._ui
        W, H = surface.get_size()
        cx = W // 2
        hint = self.loc.translate("mp.add_hint" if self.adding else "mp.friends_hint")
        self.back.label = "menu.cancel" if self.adding else "menu.back"
        self._render_frame(surface, self.loc.translate("mp.friends_title"), hint, title_y=52)

        rows = self.rows
        n_rows = len(rows)
        panel_w = min(660, max(300, W - 80))
        extra_msg_h = 34 if (self.message or self.status_error) else 0
        panel_h = min(H - 170, max(220, 108 + n_rows * self.ROW_SPACING + extra_msg_h))
        panel = pygame.Rect(cx - panel_w // 2, 106, panel_w, panel_h)
        draw_card(surface, panel)

        # Header inside card: your friend code pill
        code_r = pygame.Rect(panel.left + 24, panel.top + 18, panel.w - 48, 34)
        draw_pill(surface, code_r, bg=PANEL_BG_DEEP, border=ACCENT_RIM, radius=4, outer_border=False)
        lbl_f = UI.get_font(14)
        code_f = UI.get_font(16)
        UI.draw_text_with_outline(
            surface,
            lbl_f,
            "YOUR FRIEND CODE",
            code_r.left + 14,
            code_r.centery - lbl_f.get_height() // 2,
            TEXT_MUTED,
            scale=1,
        )
        cw = code_f.size(self.identity.code)[0]
        UI.draw_text_with_outline(
            surface,
            code_f,
            self.identity.code,
            code_r.right - 14 - cw,
            code_r.centery - code_f.get_height() // 2,
            READY_CYAN,
            scale=2,
        )
        draw_divider(surface, panel.left + 22, panel.right - 22, panel.top + 64)

        # Gliding selection highlight bar
        list_top = panel.top + 78
        if not self.adding and rows:
            target_y = list_top + self.selected * self.ROW_SPACING + self.ROW_SPACING // 2
            self._bar_y = glide(self._bar_y, target_y)
            bar_r = pygame.Rect(panel.left + 20, 0, panel.w - 40, self.ROW_SPACING - 6)
            bar_r.centery = round(self._bar_y)
            draw_selection_bar(surface, bar_r)

        row_f = UI.get_font(18)
        st_f = UI.get_font(13)
        self._row_hits.clear_hit_rects()
        for i, friend in enumerate(rows):
            ry = list_top + i * self.ROW_SPACING + self.ROW_SPACING // 2
            if ry + self.ROW_SPACING // 2 > panel.bottom - 14 - extra_msg_h:
                break
            is_sel = i == self.selected
            if friend is None:
                if self.adding:
                    inp_r = pygame.Rect(panel.left + 24, ry - 18, panel.w - 48, 36)
                    draw_pill(surface, inp_r, bg=PANEL_BG_DEEP, border=(*READY_CYAN, 230), radius=4, outer_border=False)
                    blink = (pygame.time.get_ticks() // 450) % 2 == 0
                    txt = "> " + self.text + ("_" if blink else " ")
                    UI.draw_text_with_outline(
                        surface,
                        row_f,
                        txt,
                        inp_r.left + 14,
                        inp_r.centery - row_f.get_height() // 2,
                        TEXT_PRIMARY,
                        scale=2,
                    )
                else:
                    txt = self.loc.translate("mp.add_friend")
                    col = UI.SELECTOR_COLOR if is_sel else READY_CYAN
                    UI.draw_text_with_outline(
                        surface, row_f, txt, panel.left + 36, ry - row_f.get_height() // 2, col, scale=2
                    )
            else:
                status = self.status.get(friend["code"])
                if status is None:
                    dot_col = AMBER
                    badge_txt = "..."
                    b_bg, b_border, b_col = PILL_BG, (*AMBER, 180), AMBER
                elif status.get("hosting"):
                    dot_col = SUCCESS_GREEN
                    badge_txt = self.loc.translate("mp.hosting_level").format(level=level_name(status.get("level", 0)))
                    b_bg, b_border, b_col = PILL_SUCCESS_BG, (*SUCCESS_GREEN, 220), SUCCESS_GREEN
                else:
                    dot_col = TEXT_LOCKED
                    badge_txt = self.loc.translate("mp.offline")
                    b_bg, b_border, b_col = PILL_BG, (82, 98, 120, 150), TEXT_LOCKED

                dot = pixel_status_dot(dot_col, 2)
                surface.blit(dot, dot.get_rect(center=(panel.left + 36, ry)))

                name_col = UI.SELECTOR_COLOR if is_sel else TEXT_PRIMARY
                UI.draw_text_with_outline(
                    surface,
                    row_f,
                    _friend_label(friend),
                    panel.left + 58,
                    ry - row_f.get_height() // 2,
                    name_col,
                    scale=2,
                )

                bw = st_f.size(badge_txt)[0] + 18
                bh = 24
                badge_r = pygame.Rect(panel.right - 26 - bw, ry - bh // 2, bw, bh)
                draw_pill(surface, badge_r, bg=b_bg, border=b_border, radius=3, outer_border=False)
                UI.draw_text_with_outline(
                    surface, st_f, badge_txt, badge_r.centerx, badge_r.centery, b_col, center=True, scale=1
                )

            row_hit = pygame.Rect(panel.left + 20, ry - self.ROW_SPACING // 2, panel.w - 40, self.ROW_SPACING)
            self._row_hits.record_row(i, row_hit, pad_x=0)

        # Inline message / status error at bottom of card
        msg = self.message or self.status_error
        if msg:
            msg_col = WARN_RED if (self.status_error or self._confirm_remove) else AMBER
            UI.draw_text_with_outline(
                surface, UI.get_font(14), msg, cx, panel.bottom - 20, msg_col, center=True, scale=2
            )


class JoiningState(_MenuScreen):
    """Shows the way to a friend's game inside a styled card; Enter retries a failure."""

    name = "JoiningState"

    def __init__(self, code: str, friend_name: str) -> None:
        super().__init__()
        self.code = code
        self.friend_name = friend_name
        self.request_back = False
        self.result: Optional[Tuple[Any, Tuple[str, int], str]] = None
        self.session = JoinOnline(Identity.load(), code, default_player_name())

    def handle_actions(self, actions: Sequence[str]) -> None:
        for act in actions:
            if act == "menu_quit":
                self.session.cancel()
                self.request_back = True
            elif act == "menu_select" and self.session.phase == "failed":
                self.session = JoinOnline(Identity.load(), self.code, default_player_name())

    def update(self, dt: float) -> None:
        self.session.update()
        if self.session.phase == "connected" and self.session.result is not None:
            transport, addr = self.session.result
            self.result = (transport, addr, self.session.path_kind)

    def render(self, surface: pygame.Surface) -> None:
        from scripts.menu_theme import (
            ACCENT_RIM,
            BAR_ACCENT,
            PILL_ACTIVE_BG,
            READY_CYAN,
            SUCCESS_GREEN,
            TEXT_MUTED,
            TEXT_PRIMARY,
            WARN_RED,
            draw_card,
            draw_pill,
            pixel_status_dot,
        )

        UI = self._ui
        W, H = surface.get_size()
        cx, cy = W // 2, H // 2
        phase = self.session.phase
        hint = self.loc.translate("mp.retry_hint") if phase == "failed" else ""
        self.back.label = "menu.back" if phase == "failed" else "menu.cancel"
        self._render_frame(surface, self.loc.translate("mp.joining_title"), hint, title_y=max(52, cy - 140))

        panel_w = min(560, max(280, W - 80))
        panel_h = 160
        panel = pygame.Rect(0, 0, panel_w, panel_h)
        panel.center = (cx, cy + 10)
        rim = (*WARN_RED, 210) if phase == "failed" else ((*SUCCESS_GREEN, 210) if phase == "connected" else ACCENT_RIM)
        draw_card(surface, panel, rim=rim)

        name = self.session.host_name or self.friend_name
        if phase == "failed":
            text = self.loc.translate("mp.join_failed").format(name=name, error=self.session.error)
            col = WARN_RED
        else:
            text = self.loc.translate("mp.phase_" + phase).format(name=name)
            col = SUCCESS_GREEN if phase == "connected" else TEXT_PRIMARY

        UI.draw_text_with_outline(surface, UI.get_font(18), text, cx, panel.top + 56, col, center=True, scale=2)

        if phase == "failed":
            cta = pygame.Rect(panel.left + 80, panel.bottom - 56, panel.w - 160, 38)
            draw_pill(surface, cta, bg=PILL_ACTIVE_BG, border=(*BAR_ACCENT, 230), radius=5)
            UI.draw_text_with_outline(
                surface,
                UI.get_font(16),
                self.loc.translate("mp.retry_hint"),
                cta.centerx,
                cta.centery,
                UI.SELECTOR_COLOR,
                center=True,
                scale=2,
            )
        else:
            # Animated 3-dot progress indicator
            active_dot = (pygame.time.get_ticks() // 260) % 3
            for i in range(3):
                c = READY_CYAN if i == active_dot else TEXT_MUTED
                dot = pixel_status_dot(c, 2)
                surface.blit(dot, dot.get_rect(center=(cx + (i - 1) * 26, panel.bottom - 38)))


def _friend_label(friend: Dict[str, str]) -> str:
    return friend.get("name") or friend["code"]


class HostSetupState(_MenuScreen):
    """Host lobby setup: pick the mode (Race, Co-op or Duel) and a campaign level, for a duel an arena."""

    name = "HostSetupState"
    VISIBLE_ROWS = 10
    ROW_SPACING = 42
    MODES = ("race", "coop", "duel")

    def __init__(self, initial_level: Optional[int] = None, initial_mode: Optional[str] = None) -> None:
        super().__init__()
        from scripts.level_cache import list_online_levels
        from scripts.settings import settings

        self.levels: List[int] = list_online_levels() or [0]
        selected = settings.selected_level if initial_level is None else initial_level
        self.index = self.levels.index(selected) if selected in self.levels else 0
        # Starts in the mode hosted last time, so a re-host keeps Race or Co-op
        mode = settings.mp_mode if initial_mode is None else initial_mode
        self.mode_index = self.MODES.index(mode) if mode in self.MODES else 0
        self.level_widget = ScrollableListWidget(
            [level_name(lvl) for lvl in self.levels],
            visible_rows=self.VISIBLE_ROWS,
            spacing=self.ROW_SPACING,
            font_size=19,
        )
        self.level_widget.selected_index = self.index
        self.level_widget._ensure_visible()
        # A duel is fought in one of the Shadow Duel arenas instead of a level
        from scripts.duel.arena import ARENAS

        self.arenas: List[int] = list(range(len(ARENAS)))
        self.arena_widget = ScrollableListWidget(
            [a.name for a in ARENAS],
            visible_rows=self.VISIBLE_ROWS,
            spacing=self.ROW_SPACING,
            font_size=19,
        )
        self._thumbs: Dict[Tuple[int, Tuple[int, int]], pygame.Surface] = {}
        self._mode_rect: Optional[pygame.Rect] = None
        self._mode_pills: List[pygame.Rect] = []  # one per mode, as last drawn
        self._host_rect: Optional[pygame.Rect] = None
        self._host_hovered = False
        self._bar_y: Optional[float] = None
        self.request_back = False
        self.host_request: Optional[Tuple[int, str]] = None

    @property
    def duel(self) -> bool:
        return self.selected_mode == "duel"

    @property
    def widget(self) -> ScrollableListWidget:
        """The list on the left: the levels, or in a duel the arenas."""
        return self.arena_widget if self.duel else self.level_widget

    @property
    def items(self) -> List[int]:
        return self.arenas if self.duel else self.levels

    @property
    def selected_level(self) -> int:
        """The level to host, or in a duel the arena."""
        return self.items[self.widget.selected_index]

    @property
    def selected_mode(self) -> str:
        return self.MODES[self.mode_index]

    def toggle_mode(self, step: int = 1) -> None:
        from scripts.settings import settings

        self.mode_index = (self.mode_index + step) % len(self.MODES)
        settings.mp_mode = self.selected_mode

    def pointer_widgets(self):
        return (self.widget,)

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        for e in events:
            if e.type == pygame.KEYDOWN and e.key == pygame.K_SPACE:
                self.toggle_mode(1)
            elif e.type == pygame.MOUSEMOTION:
                self._host_hovered = bool(self._host_rect is not None and self._host_rect.collidepoint(e.pos))
            elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                if self._mode_rect is not None and self._mode_rect.collidepoint(e.pos):
                    # a mode's pill picks it, the rest of the box steps to the next one
                    hit = [i for i, r in enumerate(self._mode_pills) if r.collidepoint(e.pos)]
                    self.toggle_mode(hit[0] - self.mode_index if hit else 1)
                elif self._host_rect is not None and self._host_rect.collidepoint(e.pos):
                    self.host_request = (self.selected_level, self.selected_mode)

    def handle_actions(self, actions: Sequence[str]) -> None:
        for act in actions:
            if act == "menu_up":
                self.widget.move_up()
            elif act == "menu_down":
                self.widget.move_down()
            elif act in ("options_left", "menu_left"):
                self.toggle_mode(-1)
            elif act in ("options_right", "menu_right", "accessories_switch"):
                self.toggle_mode(1)
            elif act == "menu_select":
                self.host_request = (self.selected_level, self.selected_mode)
            elif act in ("menu_back", "menu_quit"):
                self.request_back = True

    def _thumbnail(self, level: int, size: Tuple[int, int]) -> pygame.Surface:
        if self.duel:
            from scripts.asset_manager import AssetManager
            from scripts.duel.arena_art import get_arena_thumbnail

            return get_arena_thumbnail(level, AssetManager.get(), size)
        key = (level, size)
        if key not in self._thumbs:
            from scripts.level_info import thumbnail_path

            path = thumbnail_path(level)
            surf = pygame.Surface(size)
            if path is None:
                surf.fill((20, 26, 44))
            else:
                img = pygame.image.load(path)
                surf = pygame.transform.scale(img, size)
            self._thumbs[key] = surf
        return self._thumbs[key]

    def render(self, surface: pygame.Surface) -> None:
        from scripts.level_info import level_info, level_number
        from scripts.menu_theme import (
            ACCENT_RIM,
            BAR_ACCENT,
            PANEL_BG_DEEP,
            PILL_ACTIVE_BG,
            PILL_BG,
            PILL_SUCCESS_BG,
            READY_CYAN,
            TEXT_MUTED,
            TEXT_PRIMARY,
            draw_card,
            draw_divider,
            draw_media_frame,
            draw_pill,
            draw_selection_bar,
            glide,
            truncate_text,
        )

        UI = self._ui
        W, H = surface.get_size()
        pad_x = max(16, min(28, W // 40))

        self._render_frame(
            surface,
            self.loc.translate("mp.host_setup_title"),
            self.loc.translate("mp.host_setup_hint"),
            title_y=40,
        )

        # Two-column card layout
        body_top = 86
        body_bottom = max(body_top + 140, H - 56)
        body_h = body_bottom - body_top
        col_gap = 18
        left_w = max(240, min(520, round((W - pad_x * 2 - col_gap) * 0.43)))
        right_w = max(220, W - pad_x * 2 - col_gap - left_w)
        left_card = pygame.Rect(pad_x, body_top, left_w, body_h)
        right_card = pygame.Rect(left_card.right + col_gap, body_top, right_w, body_h)

        draw_card(surface, left_card)
        draw_card(surface, right_card)

        # --- Left Card: Campaign Level (or Duel Arena) Selector ---
        items = self.items
        heading = "SELECT ARENA" if self.duel else "SELECT LEVEL"
        UI.draw_text_with_outline(
            surface, UI.get_font(16), heading, left_card.left + 18, left_card.top + 14, READY_CYAN, scale=2
        )
        cnt_str = f"{self.widget.selected_index + 1}/{len(items)}"
        cnt_f = UI.get_font(14)
        UI.draw_text_with_outline(
            surface,
            cnt_f,
            cnt_str,
            left_card.right - 18 - cnt_f.size(cnt_str)[0],
            left_card.top + 15,
            TEXT_MUTED,
            scale=2,
        )
        draw_divider(surface, left_card.left + 16, left_card.right - 16, left_card.top + 42)

        list_top = left_card.top + 54
        avail_h = max(self.ROW_SPACING, left_card.bottom - 20 - list_top)
        self.widget.visible_rows = max(1, min(self.VISIBLE_ROWS, avail_h // self.ROW_SPACING))
        self.widget._ensure_visible()

        local_sel = self.widget.visible_selected_local_index()
        if 0 <= local_sel < self.widget.visible_rows and items:
            target_y = list_top + local_sel * self.ROW_SPACING + self.ROW_SPACING // 2
            self._bar_y = glide(self._bar_y, target_y)
            bar_r = pygame.Rect(left_card.left + 14, 0, left_card.w - 28, self.ROW_SPACING - 6)
            bar_r.centery = round(self._bar_y)
            draw_selection_bar(surface, bar_r)

        font = UI.get_font(self.widget.font_size)
        code_f = UI.get_font(13)
        self.widget.clear_hit_rects()
        for i in range(self.widget.visible_rows):
            idx = self.widget._scroll_offset + i
            if idx >= len(items):
                break
            lvl = items[idx]
            ry = list_top + i * self.ROW_SPACING + self.ROW_SPACING // 2
            is_sel = idx == self.widget.selected_index

            if self.duel:
                code = f"A{lvl + 1}"
            else:
                info = level_info(lvl)
                num = level_number(lvl)
                code = f"{info.chapter}-{num}" if info.chapter and num else f"#{lvl}"
            UI.draw_text_with_outline(
                surface,
                code_f,
                code,
                left_card.left + 26,
                ry - code_f.get_height() // 2,
                READY_CYAN if is_sel else TEXT_MUTED,
                scale=1,
            )

            name_x = left_card.left + 94  # clear of a two-digit level's number
            max_nw = max(60, left_card.right - 22 - name_x)
            name_txt = truncate_text(font, self.widget.options[idx], max_nw)
            UI.draw_text_with_outline(
                surface,
                font,
                name_txt,
                name_x,
                ry - font.get_height() // 2,
                UI.SELECTOR_COLOR if is_sel else TEXT_PRIMARY,
                scale=2,
            )
            row_hit = pygame.Rect(left_card.left + 14, ry - self.ROW_SPACING // 2, left_card.w - 28, self.ROW_SPACING)
            self.widget.record_row(idx, row_hit, pad_x=0)

        ind_f = UI.get_font(12)
        if self.widget._scroll_offset > 0:
            UI.draw_text_with_outline(
                surface, ind_f, "^ more", left_card.centerx, left_card.top + 49, TEXT_MUTED, center=True, scale=1
            )
        if self.widget._scroll_offset + self.widget.visible_rows < len(items):
            UI.draw_text_with_outline(
                surface, ind_f, "v more", left_card.centerx, left_card.bottom - 12, TEXT_MUTED, center=True, scale=1
            )

        # --- Right Card: Level Preview + Segmented Mode Toggle + Host CTA ---
        lvl = self.selected_level
        info = level_info(lvl)
        max_tw = max(120, right_card.w - 40)
        max_th = max(80, min(252, round(right_card.h * 0.46)))
        tw = min(max_tw, round(max_th * 16 / 9))
        th = round(tw * 9 / 16)
        tx = right_card.centerx - tw // 2
        ty = right_card.top + 18
        thumb_r = pygame.Rect(tx, ty, tw, th)
        draw_media_frame(surface, thumb_r, border_color=BAR_ACCENT)
        surface.blit(self._thumbnail(lvl, (tw, th)), thumb_r.topleft)

        # Level title & chapter subtitle (an arena's name and what a duel is)
        cy = thumb_r.bottom + 18
        if self.duel:
            title_line = self.widget.options[self.widget.selected_index]
            subtitle = "Shadow Duel · 1 vs 1 · no AI"
        else:
            num = level_number(lvl)
            title_line = f"{info.chapter}-{num}  {level_name(lvl)}" if info.chapter and num else level_name(lvl)
            subtitle = f"Chapter {info.chapter}: {info.chapter_name}" if info.chapter_name else ""
        UI.draw_text_with_outline(
            surface, UI.get_font(22), title_line, right_card.centerx, cy, TEXT_PRIMARY, center=True, scale=2
        )
        cy += 24
        if subtitle:
            UI.draw_text_with_outline(
                surface,
                UI.get_font(14),
                subtitle,
                right_card.centerx,
                cy,
                TEXT_MUTED,
                center=True,
                scale=1,
            )
            cy += 20
        draw_divider(surface, right_card.left + 20, right_card.right - 20, cy + 4)
        cy += 16

        # Mode selector sub-panel (clickable as a whole -> preserves self._mode_rect)
        inner_w = right_card.w - 40
        mode_h = 90
        mode_rect = pygame.Rect(right_card.left + 20, cy, inner_w, mode_h)
        self._mode_rect = mode_rect
        draw_pill(surface, mode_rect, bg=PANEL_BG_DEEP, border=ACCENT_RIM, radius=5, outer_border=False)

        # Segmented pills: Race vs Co-op vs Duel
        seg_gap = 10
        seg_w = (mode_rect.w - 28 - seg_gap * (len(self.MODES) - 1)) // len(self.MODES)
        seg_h = 34
        seg_y = mode_rect.top + 12
        self._mode_pills = []
        for mi, m in enumerate(self.MODES):
            sr = pygame.Rect(mode_rect.left + 14 + mi * (seg_w + seg_gap), seg_y, seg_w, seg_h)
            self._mode_pills.append(sr)
            active = mi == self.mode_index
            draw_pill(
                surface,
                sr,
                bg=PILL_ACTIVE_BG if active else PILL_BG,
                border=(*BAR_ACCENT, 240) if active else (74, 94, 120, 140),
                radius=4,
                outer_border=False,
            )
            m_lbl = self.loc.translate(f"mp.mode_{m}")
            UI.draw_text_with_outline(
                surface,
                UI.get_font(16),
                m_lbl,
                sr.centerx,
                sr.centery,
                UI.SELECTOR_COLOR if active else TEXT_MUTED,
                center=True,
                scale=2,
            )

        desc_key = f"mp.mode_{self.selected_mode}_desc"
        UI.draw_text_with_outline(
            surface,
            UI.get_font(13),
            self.loc.translate(desc_key),
            mode_rect.centerx,
            mode_rect.bottom - 20,
            TEXT_MUTED,
            center=True,
            scale=1,
        )

        # Start Hosting CTA pill
        cta_h = 40
        cta_y = min(right_card.bottom - cta_h - 14, mode_rect.bottom + 14)
        cta_r = pygame.Rect(right_card.left + 20, cta_y, inner_w, cta_h)
        self._host_rect = cta_r
        draw_pill(
            surface,
            cta_r,
            bg=PILL_SUCCESS_BG if self._host_hovered else PILL_ACTIVE_BG,
            border=(*BAR_ACCENT, 245) if self._host_hovered else (*READY_CYAN, 215),
            radius=5,
        )
        UI.draw_text_with_outline(
            surface,
            UI.get_font(18),
            self.loc.translate("mp.host_btn"),
            cta_r.centerx,
            cta_r.centery,
            TEXT_PRIMARY if self._host_hovered else UI.SELECTOR_COLOR,
            center=True,
            scale=2,
        )


__all__ = [
    "MultiplayerMenuState",
    "HostSetupState",
    "FriendsState",
    "JoiningState",
    "JoinGameState",
    "start_host_server",
    "get_lan_ip",
    "default_player_name",
    "parse_address",
    "DEFAULT_PORT",
]
