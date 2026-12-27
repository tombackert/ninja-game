"""Campaign level selection menu state."""

from __future__ import annotations

import math
from typing import Sequence

import pygame

from scripts import companions, hd
from scripts.audio_service import ui_sound
from scripts.states.base import State
from scripts.ui_widgets import BackButton, ScrollableListWidget


class LevelsState(State):
    """Level select in the unified Card Design System.

    Features chapter tabs across the top with cleared/unlocked progress bars,
    a card-framed level list with gliding selection bar and crisp pixel-art
    status/medal icons on the left, and a preview + medal target card on the
    right. Below the list stands whoever walks ahead in this world: a mere
    outline until all its gold medals are won (scripts/companions.py).
    """

    living_backdrop = True
    gpu_native = True
    name = "LevelsState"

    VISIBLE_ROWS = 9
    ROW_SPACING = 44
    AHEAD_H = 76  # the strip below the list: who walks ahead
    FADE_OUT = 14  # frames to black before the level starts
    SHAKE = 18  # frames a locked level's preview shakes

    def __init__(self) -> None:
        from scripts.collectableManager import CollectableManager
        from scripts.displayManager import DisplayManager
        from scripts.level_cache import list_levels
        from scripts.level_info import ChapterInfo, chapters, level_name
        from scripts.localization import LocalizationService
        from scripts.progress_tracker import get_progress_tracker
        from scripts.settings import settings
        from scripts.ui import UI

        self.loc = LocalizationService.get()
        self.dm = DisplayManager()
        self.display = pygame.Surface((self.dm.BASE_W, self.dm.BASE_H), pygame.SRCALPHA)
        self.bg = pygame.image.load("data/images/background-big.png")
        self._ui = UI
        self.settings = settings
        self.progress = get_progress_tracker()
        self._all_levels = list(self.progress.levels or list_levels())

        # Group available levels into campaign chapters (+ Extra if any unlisted maps exist)
        all_set = set(self._all_levels)
        grouped: list[ChapterInfo] = []
        seen: set[int] = set()
        for ch in chapters():
            present = tuple(lid for lid in ch.level_ids if lid in all_set)
            if present:
                grouped.append(ChapterInfo(number=ch.number, name=ch.name, level_ids=present))
                seen.update(present)
        extras = tuple(lid for lid in self._all_levels if lid not in seen)
        if extras:
            grouped.append(ChapterInfo(number=0, name="Extra", level_ids=extras))
        if not grouped:
            grouped.append(ChapterInfo(number=1, name="Campaign", level_ids=tuple(self._all_levels)))
        self.chapters: list[ChapterInfo] = grouped

        # Open the chapter containing the currently selected level
        selected = self.settings.selected_level
        self.chapter_index = 0
        initial_row = 0
        for ci, ch in enumerate(self.chapters):
            if selected in ch.level_ids:
                self.chapter_index = ci
                initial_row = ch.level_ids.index(selected)
                break

        self.levels: list[int] = list(self.chapters[self.chapter_index].level_ids)
        self.index = initial_row
        self.widget = ScrollableListWidget(
            [level_name(lvl) for lvl in self.levels],
            visible_rows=self.VISIBLE_ROWS,
            spacing=self.ROW_SPACING,
            font_size=18,
        )
        self.widget.selected_index = initial_row
        self.widget._ensure_visible()

        self.best_times = self._load_best_times()
        self.golds = companions.golds()
        self.cm = CollectableManager(None)
        if companions.join(self.cm, self.golds):  # won before anybody could join
            self.cm.save_collectables()
        self._figures: dict = {}
        self._thumbs: dict = {}
        self.message: str | None = None
        self.message_timer: float = 0.0
        self.back: BackButton = BackButton()
        self.request_back = False
        self.enter = False
        self._leaving: int | None = None
        self._shake = 0
        self._black: pygame.Surface | None = None
        self._bar_y: float | None = None
        self._tab_rects: list[tuple[int, pygame.Rect]] = []
        self._hovered_tab: int | None = None
        self._play_rect: pygame.Rect | None = None
        self._play_hovered = False

    def select_chapter(self, chapter_index: int) -> None:
        """Switch active chapter tab and refresh the visible level list."""
        from scripts.level_info import level_name

        if not self.chapters:
            return
        idx = chapter_index % len(self.chapters)
        if idx == self.chapter_index and self.levels:
            return
        self.chapter_index = idx
        self.levels = list(self.chapters[idx].level_ids)
        self.widget.set_options([level_name(lvl) for lvl in self.levels])
        # Default to the selected level if in this chapter, else first unlocked or row 0
        if self.settings.selected_level in self.levels:
            row = self.levels.index(self.settings.selected_level)
        else:
            unlocked_rows = [i for i, lvl in enumerate(self.levels) if self.progress.is_unlocked(lvl)]
            row = unlocked_rows[-1] if unlocked_rows else 0
        self.widget.select(row)
        self._bar_y = None
        self._shake = 0

    @property
    def accepts_input(self) -> bool:
        return self._leaving is None

    @staticmethod
    def _load_best_times() -> dict:
        from scripts.timer import read_best_times

        return {key: val["time"] if isinstance(val, dict) else val for key, val in read_best_times().items()}

    def _best_time_ms(self, level) -> int | None:
        t = self.best_times.get(str(level))
        return int(t) if isinstance(t, (int, float)) else None

    def _medal(self, level) -> str | None:
        """The level's medal; one of gold counts for companions if it is in `golds`."""
        from scripts.level_info import medal_for_time

        return "gold" if level in self.golds else medal_for_time(level, self._best_time_ms(level))

    def _best_time_text(self, level) -> str:
        from scripts.menu_theme import format_time_ms

        return format_time_ms(self._best_time_ms(level))

    def _chapter_stats(self, ch) -> tuple[int, int, int]:
        """Return (cleared, unlocked, total) counts for a chapter."""
        total = len(ch.level_ids)
        cleared = sum(1 for lid in ch.level_ids if str(lid) in self.best_times)
        unlocked = sum(1 for lid in ch.level_ids if self.progress.is_unlocked(lid))
        return cleared, unlocked, total

    def _thumbnail(self, level, locked: bool, size: tuple[int, int]) -> pygame.Surface:
        key = (level, locked, size)
        if key not in self._thumbs:
            from scripts.level_info import thumbnail_path

            path = thumbnail_path(level)
            surf = pygame.Surface(size)
            if path is None:
                surf.fill((20, 26, 44))
            else:
                img = pygame.image.load(path)
                if locked:  # only the colours of the world show through
                    img = pygame.transform.scale(img, (max(1, img.get_width() // 10), max(1, img.get_height() // 10)))
                surf = pygame.transform.scale(img, size)
                if locked:
                    surf.fill((82, 88, 112), special_flags=pygame.BLEND_RGB_MULT)
            self._thumbs[key] = surf
        return self._thumbs[key]

    def _figure(self, skin, joined: bool) -> pygame.Surface:
        """`skin` standing there, or its mere outline until it is won."""
        key = (skin.path, joined)
        figure = self._figures.get(key)
        if figure is None:
            from scripts.skin_preview import SkinPreview

            preview = SkinPreview()
            preview.set_skin(skin.path)
            art = preview.anim_frames("idle")[0]

            def paint(picture: pygame.Surface) -> pygame.Surface:
                if joined:
                    return pygame.transform.scale_by(picture, 3)
                shape = pygame.mask.from_surface(picture)
                out = pygame.Surface(picture.get_size(), pygame.SRCALPHA)
                rim = shape.to_surface(setcolor=(120, 146, 184, 255), unsetcolor=(0, 0, 0, 0))
                for at in ((0, 1), (2, 1), (1, 0), (1, 2)):
                    out.blit(rim, (at[0] - 1, at[1] - 1))
                out.blit(shape.to_surface(setcolor=(44, 56, 82, 255), unsetcolor=(0, 0, 0, 0)), (0, 0))
                return pygame.transform.scale_by(out, 3)

            figure = self._figures[key] = hd.derive(paint(art), art, paint)
        return figure

    def _render_ahead(self, surface: pygame.Surface, card: pygame.Rect, skin) -> None:
        """Who walks ahead in this world, and how many of the gold medals they ask for are won."""
        from scripts.menu_theme import (
            COIN_GOLD,
            TEXT_MUTED,
            TEXT_PRIMARY,
            draw_divider,
            pixel_medal_icon,
            truncate_text,
        )

        UI = self._ui
        top = card.bottom - self.AHEAD_H
        gap = 42 if self.widget._scroll_offset + self.widget.visible_rows < len(self.levels) else 0  # for "v more"
        draw_divider(surface, card.left + 16, card.centerx - gap, top)
        draw_divider(surface, card.centerx + gap, card.right - 16, top)
        joined = self.cm.get_amount(skin.name) > 0
        figure = self._figure(skin, joined)
        surface.blit(figure, figure.get_rect(midbottom=(card.left + 50, card.bottom - 7)))

        won, needed = companions.progress(skin, self.golds)
        count = f"{won}/{needed}"
        font = UI.get_font(16)
        right = card.right - 20 - font.size(count)[0]
        y = top + 24
        UI.draw_text_with_outline(
            surface, font, count, right, y - font.get_height() // 2, COIN_GOLD if won else TEXT_MUTED, scale=2
        )
        medal = pixel_medal_icon("gold" if won else "none", 2)
        right -= medal.get_width() + 8
        surface.blit(medal, medal.get_rect(midleft=(right, y)))

        kind = "levels.joined" if joined else "levels.ahead"
        x = card.left + 92
        title = self._own_words(kind, skin)
        title_font = next((f for f in map(UI.get_font, (16, 14, 12)) if f.size(title)[0] <= right - 14 - x), None)
        title_font = title_font or UI.get_font(12)
        UI.draw_text_with_outline(
            surface,
            title_font,
            truncate_text(title_font, title, right - 14 - x),
            x,
            y - title_font.get_height() // 2,
            COIN_GOLD if joined else TEXT_PRIMARY,
            scale=2,
        )
        hint_font = UI.get_font(12)
        hint = truncate_text(hint_font, self._own_words(f"{kind}_hint", skin), card.right - 20 - x)
        UI.draw_text_with_outline(surface, hint_font, hint, x, top + 46, TEXT_MUTED, scale=1)

    def _own_words(self, key: str, skin) -> str:
        """The words for `skin` under `key`, or those for everybody else."""
        own = self.loc.translate(f"{key}.{skin.attr}")
        return own if own != f"{key}.{skin.attr}" else self.loc.translate(key, skin.name)

    def pointer_widgets(self):
        return (self.widget,)

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        if not self.accepts_input:
            return
        for e in events:
            if e.type == pygame.MOUSEMOTION:
                self._hovered_tab = next((ci for ci, r in self._tab_rects if r.collidepoint(e.pos)), None)
                self._play_hovered = bool(self._play_rect is not None and self._play_rect.collidepoint(e.pos))
            elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                for ci, r in self._tab_rects:
                    if r.collidepoint(e.pos):
                        ui_sound("menu_move")
                        self.select_chapter(ci)
                        return
                if self._play_rect is not None and self._play_rect.collidepoint(e.pos):
                    ui_sound("menu_select")
                    self.enter = True

    def handle_actions(self, actions: Sequence[str]) -> None:
        if not self.accepts_input:
            return
        for a in actions:
            if a == "menu_up":
                self.widget.move_up()
            elif a == "menu_down":
                self.widget.move_down()
            elif a == "options_left":
                ui_sound("menu_move")
                self.select_chapter(self.chapter_index - 1)
            elif a in ("options_right", "accessories_switch"):
                ui_sound("menu_move")
                self.select_chapter(self.chapter_index + 1)
            elif a == "menu_select":
                self.enter = True
            elif a in ("menu_back", "menu_quit"):
                self.request_back = True

    def update(self, dt: float) -> None:
        if self.enter:
            self.enter = False
            if self.levels and 0 <= self.widget.selected_index < len(self.levels):
                lvl = self.levels[self.widget.selected_index]
                if self.progress.is_unlocked(lvl):
                    self.settings.selected_level = lvl
                    self._leaving = 0
                    self.message = None
                else:
                    self._shake = self.SHAKE
        if self._shake > 0:
            self._shake -= 1
        if self._leaving is not None:
            self._leaving += 1
            if self._leaving >= self.FADE_OUT and self.manager:
                from scripts.states.game import GameState
                from scripts.states.story import story_first

                self.manager.set(story_first(GameState))
                return
        if self.message_timer > 0:
            self.message_timer -= dt
            if self.message_timer <= 0:
                self.message = None

    def render(self, surface: pygame.Surface) -> None:
        from scripts.level_info import level_info, level_number
        from scripts.menu_theme import (
            ACCENT_RIM,
            BAR_ACCENT,
            COIN_GOLD,
            MEDAL_TEXT_COLORS,
            PANEL_BG_DEEP,
            PILL_ACTIVE_BG,
            PILL_BG,
            PILL_GOLD_BG,
            PILL_SUCCESS_BG,
            READY_CYAN,
            SUCCESS_GREEN,
            TEXT_LOCKED,
            TEXT_MUTED,
            TEXT_PRIMARY,
            draw_card,
            draw_divider,
            draw_media_frame,
            draw_pill,
            draw_progress_bar,
            draw_selection_bar,
            format_target_ms,
            glide,
            pixel_check_icon,
            pixel_lock_icon,
            pixel_medal_icon,
            pixel_play_icon,
            truncate_text,
        )

        UI = self._ui
        W, H = surface.get_size()
        UI.render_menu_bg(surface, self.display, self.bg)

        pad_x = max(16, min(28, W // 40))

        # --- Top Header ---
        UI.draw_text_with_outline(
            surface, UI.get_font(34), self.loc.translate("menu.select_level"), pad_x, 18, TEXT_PRIMARY, scale=3
        )
        # Overall campaign progress + gold medal pill (top-right)
        total_all = max(1, len(self._all_levels))
        cleared_all = sum(1 for lid in self._all_levels if str(lid) in self.best_times)
        gold_all = len(self.golds.intersection(self._all_levels))
        if W >= 600:
            stat_font = UI.get_font(14)
            stat_txt = f"CAMPAIGN  {cleared_all}/{total_all}"
            gold_txt = str(gold_all)
            g_ic = pixel_medal_icon("gold", 2)
            sw = stat_font.size(stat_txt)[0]
            gw = stat_font.size(gold_txt)[0]
            pill_w = 16 + sw + 18 + g_ic.get_width() + 5 + gw + 14
            stat_rect = pygame.Rect(W - pad_x - pill_w, 20, pill_w, 34)
            draw_pill(surface, stat_rect, bg=PANEL_BG_DEEP, border=ACCENT_RIM, radius=4)
            UI.draw_text_with_outline(
                surface,
                stat_font,
                stat_txt,
                stat_rect.left + 14,
                stat_rect.centery - stat_font.get_height() // 2,
                TEXT_MUTED,
                scale=2,
            )
            gx = stat_rect.right - 14 - gw
            surface.blit(g_ic, (gx - g_ic.get_width() - 5, stat_rect.centery - g_ic.get_height() // 2))
            UI.draw_text_with_outline(
                surface, stat_font, gold_txt, gx, stat_rect.centery - stat_font.get_height() // 2, COIN_GOLD, scale=2
            )

        # --- Chapter Tabs ---
        tab_y = 68
        tab_h = 34
        tab_gap = 8
        n_tabs = max(1, len(self.chapters))
        avail_w = W - pad_x * 2
        tab_w = max(58, (avail_w - tab_gap * (n_tabs - 1)) // n_tabs)
        tab_font = UI.get_font(13)
        self._tab_rects = []
        for ci, ch in enumerate(self.chapters):
            tx = pad_x + ci * (tab_w + tab_gap)
            rect = pygame.Rect(tx, tab_y, tab_w, tab_h)
            self._tab_rects.append((ci, rect))
            cleared_c, unlocked_c, total_c = self._chapter_stats(ch)
            active = ci == self.chapter_index
            hovered = ci == self._hovered_tab
            locked_ch = unlocked_c == 0
            if active:
                bg = PILL_ACTIVE_BG
                border = (*BAR_ACCENT, 240)
                tcol = TEXT_PRIMARY
            elif hovered:
                bg = PILL_BG
                border = (*READY_CYAN, 200)
                tcol = TEXT_PRIMARY
            else:
                bg = PANEL_BG_DEEP
                border = (64, 82, 108, 160) if locked_ch else ACCENT_RIM
                tcol = TEXT_LOCKED if locked_ch else TEXT_MUTED
            draw_pill(surface, rect, bg=bg, border=border, radius=4)

            ch_label = f"CH {ch.number}" if ch.number else "EXTRA"
            prog_label = f"{cleared_c}/{total_c}"
            label_text = f"{ch_label}  {prog_label}" if tab_w >= 115 else ch_label
            if locked_ch and tab_w >= 90:
                lock_sm = pixel_lock_icon(True, 1)
                tw_txt = tab_font.size(ch_label)[0]
                start_x = rect.centerx - (lock_sm.get_width() + 5 + tw_txt) // 2
                surface.blit(lock_sm, (start_x, rect.centery - lock_sm.get_height() // 2))
                UI.draw_text_with_outline(
                    surface,
                    tab_font,
                    ch_label,
                    start_x + lock_sm.get_width() + 5,
                    rect.centery - tab_font.get_height() // 2,
                    tcol,
                    scale=1,
                )
            else:
                UI.draw_text_with_outline(
                    surface, tab_font, label_text, rect.centerx, rect.centery, tcol, center=True, scale=2
                )

        # --- Two-Column Card Body ---
        body_top = tab_y + tab_h + 14
        body_bottom = max(body_top + 120, H - 56)
        body_h = body_bottom - body_top
        col_gap = 18
        left_w = max(240, min(585, round((W - pad_x * 2 - col_gap) * 0.47)))
        right_w = max(220, W - pad_x * 2 - col_gap - left_w)
        left_card = pygame.Rect(pad_x, body_top, left_w, body_h)
        right_card = pygame.Rect(left_card.right + col_gap, body_top, right_w, body_h)

        draw_card(surface, left_card)
        draw_card(surface, right_card)

        # --- Left Card: Chapter Header + Progress + Level List ---
        cur_ch = self.chapters[self.chapter_index]
        ch_cleared, ch_unlocked, ch_total = self._chapter_stats(cur_ch)
        ch_title = f"Chapter {cur_ch.number}: {cur_ch.name}" if cur_ch.number else cur_ch.name
        ch_frac_str = f"{ch_cleared}/{ch_total}"

        ch_font = UI.get_font(16)
        frac_w = ch_font.size(ch_frac_str)[0]
        max_ch_w = max(80, left_card.w - 36 - frac_w - 16)
        title_font = ch_font
        for sz in (14, 12):
            if title_font.size(ch_title)[0] <= max_ch_w:
                break
            title_font = UI.get_font(sz)
        ch_title_draw = truncate_text(title_font, ch_title, max_ch_w)
        ch_title_y = left_card.top + 14 + (ch_font.get_height() - title_font.get_height()) // 2
        UI.draw_text_with_outline(
            surface, title_font, ch_title_draw, left_card.left + 18, ch_title_y, READY_CYAN, scale=2
        )
        UI.draw_text_with_outline(
            surface,
            ch_font,
            ch_frac_str,
            left_card.right - 18 - frac_w,
            left_card.top + 14,
            COIN_GOLD if ch_cleared == ch_total and ch_total > 0 else TEXT_PRIMARY,
            scale=2,
        )
        pbar_rect = pygame.Rect(left_card.left + 18, left_card.top + 38, left_card.w - 36, 7)
        draw_progress_bar(
            surface,
            pbar_rect,
            ch_cleared / max(1, ch_total),
            fill_color=COIN_GOLD if ch_cleared == ch_total and ch_total > 0 else READY_CYAN,
            secondary_fraction=ch_unlocked / max(1, ch_total),
        )
        draw_divider(surface, left_card.left + 16, left_card.right - 16, left_card.top + 54)

        # Dynamically fit visible rows to card height
        list_top = left_card.top + 66
        list_bottom = left_card.bottom
        ahead = companions.ahead_in(cur_ch.name)
        if left_card.h < 66 + 22 + 3 * self.ROW_SPACING + self.AHEAD_H:
            ahead = None  # a low window keeps its rows
        if ahead is not None:
            list_bottom -= self.AHEAD_H - 12  # (the hint for more rows sits in the line above the strip)
        avail_list_h = max(self.ROW_SPACING, list_bottom - 22 - list_top)
        self.widget.visible_rows = max(1, min(self.VISIBLE_ROWS, avail_list_h // self.ROW_SPACING))
        self.widget._ensure_visible()
        if ahead is not None:
            self._render_ahead(surface, left_card, ahead)

        # Gliding selection highlight bar inside Left Card
        local_sel = self.widget.visible_selected_local_index()
        if 0 <= local_sel < self.widget.visible_rows and self.levels:
            target_y = list_top + local_sel * self.ROW_SPACING + self.ROW_SPACING // 2
            self._bar_y = glide(self._bar_y, target_y)
            bar_r = pygame.Rect(left_card.left + 14, 0, left_card.w - 28, self.ROW_SPACING - 6)
            bar_r.centery = round(self._bar_y)
            draw_selection_bar(surface, bar_r)

        font = UI.get_font(self.widget.font_size)
        code_font = UI.get_font(13)
        time_font = UI.get_font(13)
        self.widget.clear_hit_rects()
        for i in range(self.widget.visible_rows):
            idx = self.widget._scroll_offset + i
            if idx >= len(self.levels):
                break
            lvl = self.levels[idx]
            ry = list_top + i * self.ROW_SPACING + self.ROW_SPACING // 2
            unlocked = self.progress.is_unlocked(lvl)
            best_ms = self._best_time_ms(lvl)
            medal = self._medal(lvl)
            old_gold = medal == "gold" and lvl not in self.golds  # from before CLOCK_FIXED: it does not count
            selected = idx == self.widget.selected_index

            # 1. Crisp procedural pixel status icon (replaces downscaled padlock PNG)
            if not unlocked:
                icon = pixel_lock_icon(True, 2)
            elif medal is not None:
                icon = pixel_medal_icon(medal, 2)
                if old_gold:
                    icon = icon.copy()
                    icon.set_alpha(110)
            elif best_ms is not None:
                icon = pixel_check_icon(SUCCESS_GREEN, 2)
            else:
                icon = pixel_play_icon(BAR_ACCENT if selected else READY_CYAN, 2)
            surface.blit(icon, icon.get_rect(center=(left_card.left + 30, ry)))

            # 2. Chapter-level number code
            num = level_number(lvl)
            code_txt = f"{cur_ch.number}-{num}" if cur_ch.number and num else f"#{lvl}"
            code_col = READY_CYAN if (selected and unlocked) else (TEXT_MUTED if unlocked else TEXT_LOCKED)
            UI.draw_text_with_outline(
                surface, code_font, code_txt, left_card.left + 48, ry - code_font.get_height() // 2, code_col, scale=1
            )

            # 3. Right-aligned mini best time
            time_w = 0
            if best_ms is not None:
                t_str = self._best_time_text(lvl)
                time_w = time_font.size(t_str)[0]
                t_col = MEDAL_TEXT_COLORS.get(medal, TEXT_PRIMARY) if medal and not old_gold else TEXT_PRIMARY
                UI.draw_text_with_outline(
                    surface,
                    time_font,
                    t_str,
                    left_card.right - 20 - time_w,
                    ry - time_font.get_height() // 2,
                    t_col,
                    scale=1,
                )
            elif unlocked:
                t_str = "--:--.--"
                time_w = time_font.size(t_str)[0]
                UI.draw_text_with_outline(
                    surface,
                    time_font,
                    t_str,
                    left_card.right - 20 - time_w,
                    ry - time_font.get_height() // 2,
                    TEXT_LOCKED,
                    scale=1,
                )

            # 4. Level name (trimmed safely if needed)
            name_x = left_card.left + 114  # clear of a two-digit level's number
            max_name_w = max(60, left_card.right - 28 - time_w - name_x)
            name_txt = truncate_text(font, self.widget.options[idx], max_name_w)
            if selected:
                name_col = UI.SELECTOR_COLOR if unlocked else TEXT_MUTED
            else:
                name_col = TEXT_PRIMARY if unlocked else TEXT_LOCKED
            UI.draw_text_with_outline(surface, font, name_txt, name_x, ry - font.get_height() // 2, name_col, scale=2)

            row_hit = pygame.Rect(left_card.left + 14, ry - self.ROW_SPACING // 2, left_card.w - 28, self.ROW_SPACING)
            self.widget.record_row(idx, row_hit, pad_x=0)

        # Scroll indicators
        ind_font = UI.get_font(12)
        if self.widget._scroll_offset > 0:
            UI.draw_text_with_outline(
                surface, ind_font, "^ more", left_card.centerx, left_card.top + 61, TEXT_MUTED, center=True, scale=1
            )
        if self.widget._scroll_offset + self.widget.visible_rows < len(self.levels):
            UI.draw_text_with_outline(
                surface, ind_font, "v more", left_card.centerx, list_bottom - 12, TEXT_MUTED, center=True, scale=1
            )

        # --- Right Card: Selected Level Preview + Medal Targets ---
        self._play_rect = None
        if self.levels and 0 <= self.widget.selected_index < len(self.levels):
            lvl = self.levels[self.widget.selected_index]
            info = level_info(lvl)
            unlocked = self.progress.is_unlocked(lvl)
            best_ms = self._best_time_ms(lvl)
            medal = self._medal(lvl)
            old_gold = medal == "gold" and lvl not in self.golds

            # Thumbnail fitted proportionally inside top of right card
            max_tw = max(120, right_card.w - 40)
            max_th = max(80, min(252, round(right_card.h * 0.48)))
            tw = min(max_tw, round(max_th * 16 / 9))
            th = round(tw * 9 / 16)
            tx = right_card.centerx - tw // 2
            ty = right_card.top + 18
            if self._shake:
                tx += round(math.sin(self._shake * 1.9) * 10 * self._shake / self.SHAKE)
            thumb_rect = pygame.Rect(tx, ty, tw, th)
            draw_media_frame(surface, thumb_rect, border_color=BAR_ACCENT if unlocked else TEXT_LOCKED)
            surface.blit(self._thumbnail(lvl, not unlocked, (tw, th)), thumb_rect.topleft)

            if not unlocked:
                # Crisp pixel-art padlock medallion over dimmed thumbnail
                lock_big = pixel_lock_icon(True, 5)
                badge_r = pygame.Rect(0, 0, lock_big.get_width() + 26, lock_big.get_height() + 20)
                badge_r.center = thumb_rect.center
                draw_pill(surface, badge_r, bg=PANEL_BG_DEEP, border=(120, 140, 168, 200), radius=6)
                surface.blit(lock_big, lock_big.get_rect(center=badge_r.center))

            # Level Title + flavor setting
            cy = thumb_rect.bottom + 18
            num = level_number(lvl)
            title_line = f"{info.chapter}-{num}  {info.name}" if info.chapter and num else info.name
            UI.draw_text_with_outline(
                surface, UI.get_font(22), title_line, right_card.centerx, cy, TEXT_PRIMARY, center=True, scale=2
            )
            cy += 24
            if info.setting:
                set_font = UI.get_font(13)
                lines = self._wrap(info.setting, set_font, right_card.w - 44)[:2]
                for line in lines:
                    UI.draw_text_with_outline(
                        surface, set_font, line, right_card.centerx, cy, TEXT_MUTED, center=True, scale=1
                    )
                    cy += 18
            cy += 6
            draw_divider(surface, right_card.left + 20, right_card.right - 20, cy)
            cy += 12

            # Best Time & Medal Targets sub-panel
            inner_w = right_card.w - 40
            has_targets = info.gold_ms > 0
            box_h = 92 if has_targets else 44
            med_box = pygame.Rect(right_card.left + 20, cy, inner_w, box_h)
            draw_pill(surface, med_box, bg=PANEL_BG_DEEP, border=ACCENT_RIM, radius=4, outer_border=False)

            # Row 1 inside sub-panel: Best Time + Earned Medal badge
            lbl_f = UI.get_font(14)
            val_f = UI.get_font(18)
            best_lbl = "BEST TIME"
            best_lbl_w = lbl_f.size(best_lbl)[0]
            UI.draw_text_with_outline(
                surface, lbl_f, best_lbl, med_box.left + 14, med_box.top + 13, TEXT_MUTED, scale=1
            )
            UI.draw_text_with_outline(
                surface,
                val_f,
                self._best_time_text(lvl),
                med_box.left + 14 + best_lbl_w + 16,
                med_box.top + 10,
                COIN_GOLD if lvl in self.golds else (TEXT_PRIMARY if best_ms is not None else TEXT_LOCKED),
                scale=2,
            )

            # Earned medal pill on right of Row 1
            medal_key = "levels.medal_old" if old_gold else f"levels.medal_{medal or 'none'}"
            medal_lbl = self.loc.translate(medal_key) if best_ms is not None else "NOT CLEARED"
            m_ic = pixel_medal_icon(medal or "none", 2)
            m_col = MEDAL_TEXT_COLORS.get(medal or "none", TEXT_LOCKED)
            if old_gold:
                m_ic = m_ic.copy()
                m_ic.set_alpha(110)
            mw = lbl_f.size(medal_lbl)[0]
            mx = med_box.right - 14 - mw
            surface.blit(m_ic, (mx - m_ic.get_width() - 6, med_box.top + 10))
            UI.draw_text_with_outline(surface, lbl_f, medal_lbl, mx, med_box.top + 13, m_col, scale=1)

            # Row 2 inside sub-panel: Gold / Silver / Bronze target chips
            if has_targets:
                draw_divider(surface, med_box.left + 12, med_box.right - 12, med_box.top + 42)
                chip_gap = 10
                chip_w = (med_box.w - 28 - chip_gap * 2) // 3
                chip_h = 34
                chip_y = med_box.top + 50
                targets = (
                    ("gold", info.gold_ms, PILL_GOLD_BG),
                    ("silver", info.silver_ms, PILL_ACTIVE_BG),
                    ("bronze", info.bronze_ms, (74, 46, 28, 210)),
                )
                t_font = UI.get_font(13)
                for ti, (tier, target_ms, hit_bg) in enumerate(targets):
                    cx = med_box.left + 14 + ti * (chip_w + chip_gap)
                    chip_r = pygame.Rect(cx, chip_y, chip_w, chip_h)
                    achieved = best_ms is not None and best_ms <= target_ms
                    if tier == "gold":
                        achieved = lvl in self.golds
                    c_bg = hit_bg if achieved else PILL_BG
                    c_border = (*MEDAL_TEXT_COLORS[tier], 225) if achieved else (68, 88, 114, 140)
                    draw_pill(surface, chip_r, bg=c_bg, border=c_border, radius=4, outer_border=False)
                    ic = pixel_medal_icon(tier, 2)
                    if not achieved:
                        ic = ic.copy()
                        ic.set_alpha(125)
                    t_txt = format_target_ms(target_ms)
                    tw_t = t_font.size(t_txt)[0]
                    content_w = ic.get_width() + 6 + tw_t
                    sx = chip_r.centerx - content_w // 2
                    surface.blit(ic, (sx, chip_r.centery - ic.get_height() // 2))
                    UI.draw_text_with_outline(
                        surface,
                        t_font,
                        t_txt,
                        sx + ic.get_width() + 6,
                        chip_r.centery - t_font.get_height() // 2,
                        MEDAL_TEXT_COLORS[tier] if achieved else TEXT_MUTED,
                        scale=1,
                    )

            # Bottom Play / Locked CTA pill
            cta_h = 40
            cta_y = min(right_card.bottom - cta_h - 14, med_box.bottom + 14)
            cta_rect = pygame.Rect(right_card.left + 20, cta_y, inner_w, cta_h)
            if unlocked:
                self._play_rect = cta_rect
                cta_bg = PILL_SUCCESS_BG if self._play_hovered else PILL_ACTIVE_BG
                cta_border = (*BAR_ACCENT, 245) if self._play_hovered else (*READY_CYAN, 210)
                draw_pill(surface, cta_rect, bg=cta_bg, border=cta_border, radius=5)
                UI.draw_text_with_outline(
                    surface,
                    UI.get_font(20),
                    self.loc.translate("menu.play_hint"),
                    cta_rect.centerx,
                    cta_rect.centery,
                    TEXT_PRIMARY if self._play_hovered else UI.SELECTOR_COLOR,
                    center=True,
                    scale=2,
                )
            else:
                draw_pill(surface, cta_rect, bg=PANEL_BG_DEEP, border=(78, 92, 114, 160), radius=5)
                UI.draw_text_with_outline(
                    surface,
                    UI.get_font(16),
                    self.loc.translate("menu.locked"),
                    cta_rect.centerx,
                    cta_rect.centery,
                    TEXT_LOCKED,
                    center=True,
                    scale=2,
                )

        # --- Footer ---
        self.back.render(surface)
        UI.draw_text_with_outline(
            surface,
            UI.get_font(14),
            self.loc.translate("levels.hint"),
            W - pad_x - UI.get_font(14).size(self.loc.translate("levels.hint"))[0],
            H - 36,
            TEXT_MUTED,
            scale=2,
        )
        if self.message:
            UI.render_menu_msg(surface, self.message, W // 2, H - 64)

        # Fade to black as the picked level starts
        if self._leaving is not None:
            from scripts.transitions import clamp01, ease_in_cubic

            if self._black is None or self._black.get_size() != (W, H):
                self._black = pygame.Surface((W, H))
            self._black.set_alpha(round(255 * ease_in_cubic(clamp01(self._leaving / self.FADE_OUT))))
            surface.blit(self._black, (0, 0))

    @staticmethod
    def _wrap(text: str, font, width: int) -> list[str]:
        lines: list[str] = []
        for word in text.split():
            if lines and font.size(lines[-1] + " " + word)[0] <= width:
                lines[-1] += " " + word
            else:
                lines.append(word)
        return lines
