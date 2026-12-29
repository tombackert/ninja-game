"""Main title menu and web multiplayer info states."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Sequence

import pygame

from scripts import companions, gpu_renderer, web_runtime
from scripts.audio_service import ui_sound
from scripts.input_devices import DEVICES
from scripts.menu_theme import LinkClicks
from scripts.states.base import State
from scripts.states.levels import LevelsState
from scripts.title_intro import TitleIntro
from scripts.ui_widgets import BackButton, ScrollableListWidget
from scripts.version import VERSION

if TYPE_CHECKING:
    from scripts.corner_card import CornerCard

WHATS_NEW_URL = f"{web_runtime.CHANGELOG_URL}#v{VERSION}"


class MenuState(State):
    living_backdrop = True
    gpu_native = True
    name = "MenuState"

    def __init__(self, intro: bool = False) -> None:
        """`intro`: play the title's entrance first (when the game starts)."""
        from scripts.collectableManager import CollectableManager
        from scripts.displayManager import DisplayManager
        from scripts.localization import LocalizationService
        from scripts.progress_tracker import get_progress_tracker
        from scripts.settings import settings
        from scripts.ui import UI

        self.loc = LocalizationService.get()
        self.dm = DisplayManager()
        self.BASE_W = self.dm.BASE_W
        self.BASE_H = self.dm.BASE_H
        from scripts.asset_manager import AssetManager

        self.display = pygame.Surface((self.BASE_W, self.BASE_H), pygame.SRCALPHA)
        self.bg = AssetManager.get().get_image("background-big.png")
        self.settings = settings
        self.progress = get_progress_tracker()
        self.cm = CollectableManager(None)
        self.options_keys = [
            "menu.play",
            "menu.multiplayer",
            "menu.levels",
            "menu.duel",
            "menu.armory",
            "menu.options",
        ]
        if web_runtime.capabilities().can_quit:
            self.options_keys.append("menu.quit")
        self.options = [self.loc.translate(k) for k in self.options_keys]

        self.list_widget = ScrollableListWidget(self.options, visible_rows=len(self.options), spacing=42, font_size=24)
        self.selected = 0  # legacy compatibility
        self.enter = False
        self.quit_requested = False
        self.start_game = False
        self.next_state: str | None = None  # for submenu transitions
        self._ui = UI
        self._bar_y: float | None = None
        self._best_times: dict = LevelsState._load_best_times()
        self._golds = companions.golds()
        self._link_hits: list[tuple[pygame.Rect, str]] = []
        self._link_clicks = LinkClicks()
        self._hover_pos: tuple[int, int] | None = None
        self.intro: TitleIntro | None = None
        if intro:
            skin = settings.selected_skin
            paths = CollectableManager.SKIN_PATHS
            self.intro = TitleIntro(paths[skin] if 0 <= skin < len(paths) else "default")
        self.card: CornerCard | None = None
        self._offer_crash_report()
        self._offer_update()

    def on_enter(self, previous: "State | None") -> None:
        self.cm.load_collectables()  # the level just left has saved its coins only now

    def _offer_crash_report(self) -> None:
        """Show the card for a crash that was not offered yet; an update waits until it is closed."""
        from scripts import crash_report

        report = crash_report.pending()
        if report is not None:
            from scripts.crash_card import CrashCard

            self.card = CrashCard(report)

    def _offer_update(self) -> None:
        """Show the update card once a newer release is known (scripts/updater.py)."""
        if self.card is not None or not web_runtime.capabilities().supports_self_update:
            return
        from scripts import updater

        release = updater.available()
        if release is None:
            return
        from scripts.update_card import UpdateCard

        self.card = UpdateCard(release)
        if updater.taken_at_once():
            self.next_state = "Update"

    def pointer_widgets(self):
        return (self.list_widget,) if self.card is None else (self.list_widget, self.card.widget)

    def pointer_select(self, widget: ScrollableListWidget, index: int) -> None:
        if self.card is not None:
            self.card.focused = widget is self.card.widget
        widget.select(index)

    def pointer_scroll(self, widget: ScrollableListWidget, steps: int) -> None:
        if self.card is not None:
            self.card.focused = False
        self.list_widget.step(steps)  # wherever the pointer is: the card has nothing to scroll

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        from scripts.settings import settings

        if self.intro is not None and any(e.type in (pygame.KEYDOWN, pygame.MOUSEBUTTONDOWN) for e in events):
            self.intro = None  # a press ends the entrance and does nothing else
            return
        for e in events:
            if e.type == pygame.MOUSEMOTION:
                self._hover_pos = e.pos
        opened = self._link_clicks.process(events, self._link_hits)
        if opened == WHATS_NEW_URL:
            settings.mark_whats_new_seen()
        if opened is not None:
            ui_sound("menu_select")

    @property
    def accepts_input(self) -> bool:
        return self.intro is None

    def handle_actions(self, actions: Sequence[str]) -> None:
        if not self.accepts_input:
            return
        card = self.card
        for act in actions:
            if card is not None and card.focused and act in ("menu_up", "menu_down", "options_left", "options_right"):
                if card.move(act) and act.startswith("options"):  # (up and down click by themselves)
                    ui_sound("menu_move")
            elif card is not None and card.focused and act == "menu_back":
                card.close()
            elif act == "options_right":
                if card is not None and card.focus():
                    ui_sound("menu_move")
            elif act == "menu_up":
                self.list_widget.move_up()
            elif act == "menu_down":
                self.list_widget.move_down()
            elif act == "menu_select":
                self.enter = True
            elif act == "menu_quit" and web_runtime.capabilities().can_quit:
                self.quit_requested = True

    def update(self, dt: float) -> None:
        if self.card is not None and self.card.gone:
            self.card = None
        self._offer_update()
        if self.intro is not None:
            self.intro.update(dt)
            if self.intro.done:
                self.intro = None
        elif self.card is not None:
            self.card.update(dt)
        if self.enter and self.card is not None and self.card.focused:
            if self.card.activate():
                self.next_state = "Update"
            self.enter = False
        if self.enter:
            idx = self.list_widget.selected_index
            key = self.options_keys[idx]

            if key == "menu.play":
                self.start_game = True
            elif key == "menu.duel":
                self.next_state = "Duel"
            elif key == "menu.quit":
                self.quit_requested = True
            elif key == "menu.multiplayer":
                self.next_state = "Multiplayer"
            elif key == "menu.levels":
                self.next_state = "Levels"
            elif key == "menu.armory":
                self.next_state = "Armory"
            elif key == "menu.options":
                self.next_state = "Options"
            self.enter = False

    # The title screen: clips of every world playing behind a column
    # on the left (scripts/menu_demo.py), the logo over a card with the menu's rows
    COLUMN_X = 0.24  # center of the column, share of the window's width
    LOGO_SCALE = 2  # logo pixels per game pixel
    SCRIM_COLOR = (10, 14, 28)
    SCRIM_ALPHA = 192  # behind the column ...
    SCRIM_SOLID = 0.30  # ... up to this share of the window's width,
    SCRIM_WIDTH = 0.62  # then fading out by this share

    def _menu_demo(self):
        """The level playing behind the menu, or None (then the plain sky)."""
        from scripts import menu_demo

        return menu_demo.menu_demo()

    def _scrim(self, size: tuple[int, int]) -> pygame.Surface:
        """A dark shade behind the column, fading out to the right (built once per size)."""
        scrim = getattr(self, "_scrim_surf", None)
        if scrim is None or getattr(self, "_scrim_size", None) != size:
            w, h = size
            solid, end = int(w * self.SCRIM_SOLID), max(1, int(w * self.SCRIM_WIDTH))
            # Only allocate up to `end`: pixels to the right have alpha 0 and need not be blended.
            scrim = pygame.Surface((end, h), pygame.SRCALPHA)
            for x in range(end):
                t = 1.0 if x < solid else 1 - (x - solid) / max(1, end - solid)
                t = t * t * (3 - 2 * t)  # smoothstep: no visible edge where the fade starts
                scrim.fill((*self.SCRIM_COLOR, round(self.SCRIM_ALPHA * t)), (x, 0, 1, h))
            self._scrim_surf = scrim
            self._scrim_size = size
        return scrim

    def _logo(self, scale: int) -> pygame.Surface | None:
        logo = getattr(self, "_logo_surf", None)
        if logo is None or getattr(self, "_logo_scale", None) != scale:
            try:
                from scripts.asset_manager import AssetManager

                src = AssetManager.get().get_image("logo.png")
            except Exception:
                return None
            logo = pygame.transform.scale_by(src, scale)
            self._logo_surf, self._logo_scale = logo, scale
        return logo

    def render(self, surface: pygame.Surface) -> None:
        from scripts.level_info import level_info, level_number
        from scripts.menu_theme import (
            ACCENT_RIM,
            COIN_GOLD,
            PANEL_BG_DEEP,
            READY_CYAN,
            TEXT_MUTED,
            TEXT_PRIMARY,
            draw_card,
            draw_coin_pill,
            draw_divider,
            draw_pill,
            draw_progress_bar,
            draw_selection_bar,
            glide,
            pixel_medal_icon,
            truncate_text,
        )

        UI = self._ui
        w, h = surface.get_size()
        demo = self._menu_demo()
        drawn = False
        if demo is not None:
            try:
                # (on GPU draw a 1px-tall scrim strip stretched vertically; on CPU shade before upscale)
                def _draw_scrim(pic: pygame.Surface) -> None:
                    if gpu_renderer.is_gpu_surface(pic):
                        pw, ph = pic.get_size()
                        strip = self._scrim((pw, 1))
                        pic.draw_scaled(strip, (0, 0, strip.get_width(), ph), blend_mode=gpu_renderer.BLEND_ALPHA)  # type: ignore[attr-defined]
                    else:
                        pic.blit(self._scrim(pic.get_size()), (0, 0))

                demo.render(surface, overlay=_draw_scrim)
                drawn = True
            except Exception as exc:  # the menu works without it
                from scripts import menu_demo

                menu_demo.disable(exc)
        if not drawn:
            UI.render_menu_bg(surface, self.display, self.bg)
            surface.blit(self._scrim((w, h)), (0, 0))
        intro = self.intro
        if intro is not None:
            intro.draw_dark(surface)

        safe_top, safe_right, safe_bottom, safe_left = web_runtime.safe_area_insets(w, h)
        spacing = self.list_widget.spacing
        n_opts = len(self.options)
        header_h = 46
        card_w = min(370, max(220, round(w * 0.30)))
        card_h = header_h + spacing * n_opts + 18
        column_x = max(safe_left + card_w // 2 + 16, min(round(w * self.COLUMN_X), w // 2 - card_w // 2 - 12))
        px = max(1, round(min(w / self.BASE_W, h / self.BASE_H)))  # window pixels per game pixel
        logo = self._logo(px * self.LOGO_SCALE)
        if logo is not None:
            bob = round(math.sin(pygame.time.get_ticks() / 700)) * px * self.LOGO_SCALE
            logo_y = round(h * 0.06) + safe_top + bob
            logo_pos = (column_x - logo.get_width() // 2, logo_y)
            if intro is not None:
                intro.draw_logo(surface, logo, logo_pos, px)
            else:
                surface.blit(logo, logo_pos)
            card_top = round(h * 0.06) + safe_top + logo.get_height() + round(h * 0.04)
        else:
            UI.render_menu_title(surface, self.loc.translate("menu.title"), column_x, round(h * 0.14) + safe_top)
            card_top = round(h * 0.24) + safe_top

        # Menu Card in left column
        card_top = min(card_top, max(20 + safe_top, h - card_h - 52 - safe_bottom))
        card = pygame.Rect(0, card_top, card_w, card_h)
        card.centerx = column_x
        edge = 0  # how far outside their places the strips at the top and bottom are
        if intro is not None:
            card.x -= intro.menu_shift(card.right + 16)
            edge = intro.edge_shift(64)
        draw_card(surface, card)

        # Active level header inside top of card
        sel_lvl = self.settings.selected_level
        info = level_info(sel_lvl)
        num = level_number(sel_lvl)
        code = f"{info.chapter}-{num}" if info.chapter and num else f"L{sel_lvl}"
        badge_font = UI.get_font(13)
        title_font = UI.get_font(14)
        code_w = badge_font.size(code)[0]
        UI.draw_text_with_outline(surface, badge_font, code, card.left + 22, card.top + 16, READY_CYAN, scale=2)
        lvl_label = truncate_text(title_font, info.name, card.w - 48 - code_w)
        UI.draw_text_with_outline(
            surface, title_font, lvl_label, card.left + 32 + code_w, card.top + 15, TEXT_MUTED, scale=2
        )
        draw_divider(surface, card.left + 18, card.right - 18, card.top + 40)

        # Gliding selection highlight bar
        rows_y = card.top + header_h + spacing // 2 + 2
        sel_idx = self.list_widget.visible_selected_local_index()
        target_y = rows_y + spacing * max(0, sel_idx)
        self._bar_y = glide(self._bar_y, target_y)
        bar_rect = pygame.Rect(0, 0, card.w - 32, spacing - 8)
        bar_rect.center = (card.centerx, round(self._bar_y))
        in_card = self.card is not None and self.card.focused  # the selection is on the update card
        if not in_card:
            draw_selection_bar(surface, bar_rect)

        # Menu options inside the card (full-width hit rects for effortless clicking)
        font = UI.get_font(self.list_widget.font_size)
        self.list_widget.clear_hit_rects()
        for i, option in enumerate(self.options):
            ry = rows_y + i * spacing
            is_sel = i == self.list_widget.selected_index and not in_card
            color = UI.SELECTOR_COLOR if is_sel else TEXT_PRIMARY
            UI.draw_text_with_outline(
                surface=surface,
                font=font,
                text=option,
                x=card.centerx,
                y=ry,
                text_color=color,
                center=True,
                scale=3,
            )
            row_hit = pygame.Rect(card.left + 16, ry - spacing // 2, card.w - 32, spacing)
            self.list_widget.record_row(i, row_hit, pad_x=0)

        # Top-right compact HUD-style player profile strip (Coins + Campaign progress)
        if w >= 640:
            coin_rect = draw_coin_pill(surface, self.cm.coins, w - 20 - safe_right, 18 + safe_top - edge, align="right")
            all_levels = self.progress.levels or []
            total_lvls = max(1, len(all_levels))
            cleared_lvls = sum(1 for lid in all_levels if str(lid) in self._best_times)
            unlocked_lvls = sum(1 for lid in all_levels if self.progress.is_unlocked(lid))
            gold_count = len(self._golds.intersection(all_levels))
            prog_w = 228
            prog_h = 34
            prog_rect = pygame.Rect(coin_rect.left - 10 - prog_w, 18 + safe_top - edge, prog_w, prog_h)
            draw_pill(surface, prog_rect, bg=PANEL_BG_DEEP, border=ACCENT_RIM, radius=4)
            p_font = UI.get_font(12)
            UI.draw_text_with_outline(
                surface,
                p_font,
                f"CLEAR {cleared_lvls}/{total_lvls}",
                prog_rect.left + 10,
                prog_rect.top + 5,
                TEXT_MUTED,
                scale=1,
            )
            if gold_count > 0:
                g_ic = pixel_medal_icon("gold", 1)
                g_txt = str(gold_count)
                gw = p_font.size(g_txt)[0]
                surface.blit(g_ic, (prog_rect.right - 10 - gw - g_ic.get_width() - 3, prog_rect.top + 5))
                UI.draw_text_with_outline(
                    surface, p_font, g_txt, prog_rect.right - 10 - gw, prog_rect.top + 5, COIN_GOLD, scale=1
                )
            bar_r = pygame.Rect(prog_rect.left + 10, prog_rect.bottom - 10, prog_rect.w - 20, 5)
            draw_progress_bar(
                surface,
                bar_r,
                cleared_lvls / total_lvls,
                fill_color=READY_CYAN,
                secondary_fraction=unlocked_lvls / total_lvls,
            )

        # Clean bottom footer hint aligned to menu card
        from scripts.menu_theme import ACCENT, community_links, draw_link_pills
        from scripts.settings import settings

        # Only Esc quits: a controller's back button does nothing here
        quits = web_runtime.capabilities().can_quit and DEVICES.active is None
        hint_key = "menu.title_hint" if quits else "menu.enter_hint"
        hint = self.loc.translate(hint_key)
        hint_font = UI.get_font(14)
        UI.draw_text_with_outline(
            surface=surface,
            font=hint_font,
            text=hint,
            x=card.centerx,
            y=h - 26 - safe_bottom + edge,
            text_color=TEXT_MUTED,
            center=True,
            scale=2,
        )
        # Which version this is, small in the corner and in line with the hint
        version_font = UI.get_font(12)
        UI.draw_text_with_outline(
            surface,
            version_font,
            f"v{VERSION}",
            20 + safe_left,
            h - 26 - safe_bottom - version_font.get_height() // 2 + edge,
            TEXT_MUTED,
        )
        if w >= 640:
            # "What's new" opens the changelog at this version; a dot marks an update not yet looked at
            whats_new = ("What's new", WHATS_NEW_URL, ACCENT)
            card_open = self.card is not None and self.card.open and intro is None
            links = community_links()
            self._link_hits = draw_link_pills(
                surface,
                links if self.card is not None and card_open and self.card.has_news else [whats_new, *links],
                right=(w - 56 if web_runtime.is_web() else w - 20) - safe_right,
                bottom=h - 14 - safe_bottom + edge,
                hover_pos=self._hover_pos,
                dot_urls=(WHATS_NEW_URL,) if settings.whats_new_unseen else (),
            )
            if self.card is not None and intro is None:
                left, top = self._link_hits[0][0].topleft
                if card_open:
                    self.card.render(surface, w - 20 - safe_right, top - 14)
                else:
                    self.card.render_pill(surface, left - 8, h - 14 - safe_bottom)
        else:
            self._link_hits = []
        if intro is not None and logo is not None:
            landing, size = demo.ninja_on_screen((w, h)) if demo is not None else ((w * 0.67, h * 0.5), float(px))
            intro.draw_ninja(surface, logo.get_rect(topleft=logo_pos), px, landing, size)


class WebMultiplayerInfoState(State):
    """Browser-friendly info screen for UDP online/LAN multiplayer (Desktop Edition)."""

    living_backdrop = True
    gpu_native = True
    name = "WebMultiplayerInfoState"
    VEIL_COLOR = (6, 10, 22)
    VEIL_ALPHA = 168

    def __init__(self) -> None:
        from scripts.asset_manager import AssetManager
        from scripts.displayManager import DisplayManager
        from scripts.localization import LocalizationService
        from scripts.ui import UI

        self.loc = LocalizationService.get()
        self._ui = UI
        self.dm = DisplayManager()
        self.display = pygame.Surface((self.dm.BASE_W, self.dm.BASE_H), pygame.SRCALPHA)
        self.bg = AssetManager.get().get_image("background-big.png")
        self.options = [
            "Download Desktop Edition (Free)",
            "★ View Open-Source Repo on GitHub",
            "Back to Menu",
        ]
        self.widget = ScrollableListWidget(self.options, visible_rows=3, spacing=46, font_size=20)
        self.back: BackButton = BackButton()
        self.request_back = False
        self.enter = False
        self.status_msg = ""
        self._bar_y: float | None = None
        self._veil_surf: pygame.Surface | None = None

    def _veil(self, size: tuple[int, int]) -> pygame.Surface:
        """The even dark veil over the backdrop: one colour and one surface
        alpha, which blends far faster than per-pixel alpha in the browser."""
        veil = self._veil_surf
        if veil is None or veil.get_size() != size:
            veil = self._veil_surf = pygame.Surface(size)
            veil.fill(self.VEIL_COLOR)
            veil.set_alpha(self.VEIL_ALPHA)
        return veil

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
                self.request_back = True

    def update(self, dt: float) -> None:
        if self.enter:
            self.enter = False
            idx = self.widget.selected_index
            if idx == 0:
                url = web_runtime.desktop_download_url()
                opened = web_runtime.open_url(url)
                self.status_msg = "Opened Desktop download in a new tab!" if opened else url
            elif idx == 1:
                opened = web_runtime.open_url(web_runtime.GITHUB_URL)
                self.status_msg = "Opened GitHub repository in a new tab!" if opened else web_runtime.GITHUB_URL
            else:
                self.request_back = True

    def render(self, surface: pygame.Surface) -> None:
        from scripts.menu_theme import (
            ACCENT_RIM,
            COIN_GOLD,
            PANEL_BG_DEEP,
            PILL_ACTIVE_BG,
            READY_CYAN,
            SUCCESS_GREEN,
            TEXT_MUTED,
            TEXT_PRIMARY,
            draw_card,
            draw_divider,
            draw_pill,
            draw_selection_bar,
            glide,
        )

        UI = self._ui
        w, h = surface.get_size()
        drawn = False
        try:
            from scripts import menu_demo

            demo = menu_demo.menu_demo()
            if demo is not None:
                demo.render(
                    surface,
                    overlay=lambda pic: (
                        pic.fill_blend((*self.VEIL_COLOR, self.VEIL_ALPHA))  # type: ignore[attr-defined]
                        if gpu_renderer.is_gpu_surface(pic)
                        else pic.blit(self._veil(pic.get_size()), (0, 0))
                    ),
                )
                drawn = True
        except Exception:
            pass
        if not drawn:
            UI.render_menu_bg(surface, self.display, self.bg)
            surface.blit(self._veil((w, h)), (0, 0))

        card_w = min(820, w - 48)
        card_h = 410
        card = pygame.Rect((w - card_w) // 2, (h - card_h) // 2 - 10, card_w, card_h)
        draw_card(surface, card, bg=PANEL_BG_DEEP, rim=ACCENT_RIM)

        # Header + Desktop Edition badge
        title_font = UI.get_font(26)
        UI.draw_text_with_outline(
            surface,
            title_font,
            "Online & LAN Multiplayer",
            card.centerx,
            card.top + 38,
            TEXT_PRIMARY,
            center=True,
            scale=2,
        )
        badge_font = UI.get_font(12)
        badge_txt = "DESKTOP EDITION FEATURE"
        bw = badge_font.size(badge_txt)[0] + 22
        badge_rect = pygame.Rect(card.centerx - bw // 2, card.top + 66, bw, 24)
        draw_pill(surface, badge_rect, bg=PILL_ACTIVE_BG, border=(*READY_CYAN, 190), radius=4)
        UI.draw_text_with_outline(
            surface, badge_font, badge_txt, badge_rect.centerx, badge_rect.centery, READY_CYAN, center=True, scale=1
        )
        draw_divider(surface, card.left + 28, card.right - 28, card.top + 104)

        # Pitch lines
        body_font = UI.get_font(13)
        lines = [
            ("Race, Co-op & 1v1 Duel online with friend codes.", TEXT_PRIMARY),
            ("Direct UDP netcode is not available in web browsers.", TEXT_MUTED),
            ("Free for Windows / macOS — RL Duel works here!", READY_CYAN),
        ]
        ly = card.top + 128
        for txt, col in lines:
            UI.draw_text_with_outline(surface, body_font, txt, card.centerx, ly, col, center=True, scale=1)
            ly += 28
        draw_divider(surface, card.left + 28, card.right - 28, ly + 8)

        # Action rows
        rows_y = ly + 42
        spacing = self.widget.spacing
        sel_idx = self.widget.visible_selected_local_index()
        target_y = rows_y + spacing * max(0, sel_idx)
        self._bar_y = glide(self._bar_y, target_y)
        bar_rect = pygame.Rect(0, 0, card.w - 64, spacing - 8)
        bar_rect.center = (card.centerx, round(self._bar_y))
        draw_selection_bar(surface, bar_rect)

        opt_font = UI.get_font(self.widget.font_size)
        self.widget.clear_hit_rects()
        for i, label in enumerate(self.options):
            ry = rows_y + i * spacing
            is_sel = i == self.widget.selected_index
            base_col = COIN_GOLD if i == 1 else TEXT_PRIMARY
            col = UI.SELECTOR_COLOR if is_sel else base_col
            UI.draw_text_with_outline(surface, opt_font, label, card.centerx, ry, col, center=True, scale=2)
            row_hit = pygame.Rect(card.left + 32, ry - spacing // 2, card.w - 64, spacing)
            self.widget.record_row(i, row_hit, pad_x=0)

        if self.status_msg:
            st_font = UI.get_font(13)
            UI.draw_text_with_outline(
                surface, st_font, self.status_msg, card.centerx, card.bottom - 20, SUCCESS_GREEN, center=True, scale=1
            )

        self.back.render(surface, 20, 44)
