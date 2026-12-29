"""Campaign level selection menu state."""

from __future__ import annotations

import math
from typing import Sequence

import pygame

from scripts import companions, hd
from scripts.audio_service import ui_sound
from scripts.collectableManager import EVERY_WORLD
from scripts.states.base import State
from scripts.ui_widgets import BackButton, Buttons, ScrollableListWidget


class LevelsState(State):
    """The levels, world by world, built like the Armory (scripts/states/armory.py).

    On top stands the world, below it one tab for each. Left are how much of it
    is done and its levels, with one thing each on the right: the medal, a check mark for a level
    done without one, a padlock for one still to be reached. Under them stands
    whoever walks ahead in this world: a mere outline until all its gold
    medals are won (scripts/companions.py). Right is the picture of the
    selected level, the best time, the times its medals ask for and the
    button that starts it.
    A click selects a level, a click on the selected one starts it.
    """

    living_backdrop = True
    gpu_native = True
    name = "LevelsState"

    ROW_SPACING = (38, 54)  # px a row takes: at least, and at most if the whole world still fits
    AHEAD_H = 84  # below the list: who walks ahead
    FADE_OUT = 14  # frames to black before the level starts
    SHAKE = 18  # frames a locked level's preview shakes
    PICTURE = (320, 180)  # a preview (tools/thumbnails.py)

    def __init__(self) -> None:
        from scripts.collectableManager import CollectableManager
        from scripts.displayManager import DisplayManager
        from scripts.level_cache import list_levels
        from scripts.level_info import ChapterInfo, chapters, level_info, level_name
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
            spacing=self.ROW_SPACING[0],
            font_size=19,
        )
        self.widget.select(initial_row)

        self.best_times = self._load_best_times()
        self.golds = companions.golds()
        self._golden = [lvl for lvl in self._all_levels if level_info(lvl).gold_ms > 0]  # that have a gold medal
        self.cm = CollectableManager(None)
        if companions.join(self.cm, self.golds):  # won before anybody could join
            self.cm.save_collectables()
        self._figures: dict = {}
        self._icons: dict = {}
        self._thumbs: dict = {}
        self.back: BackButton = BackButton()
        self.request_back = False
        self.enter = False
        self._leaving: int | None = None
        self._shake = 0
        self._black: pygame.Surface | None = None
        self._bar_y: float | None = None
        self._buttons = Buttons()  # "play", and each world's tab by its index in `chapters`
        self._hovered_row: int | None = None
        self._pointed_row = 0  # the row a click started on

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
        self._hovered_row = None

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

    def _is_old_gold(self, level) -> bool:
        """Whether its gold is from before companions.CLOCK_FIXED: it does not count."""
        return self._medal(level) == "gold" and level not in self.golds

    def _level_before(self, level) -> int | None:
        """The level that opens `level`."""
        index = self._all_levels.index(level) if level in self._all_levels else 0
        return self._all_levels[index - 1] if index else None

    def _thumbnail(self, level, size: tuple[int, int]) -> pygame.Surface:
        key = (level, size)
        if key not in self._thumbs:
            from scripts.level_info import thumbnail_path

            path = thumbnail_path(level)
            surf = pygame.Surface(size)
            if path is None:
                surf.fill((20, 26, 44))
            else:
                # Enlarged by whole pixels first, so they all come out equally wide
                picture = pygame.image.load(path).convert(24)
                times = -(-size[0] // picture.get_width())
                surf = pygame.transform.smoothscale(pygame.transform.scale_by(picture, times), size)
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

    def _render_ahead(self, surface: pygame.Surface, rect: pygame.Rect, skin) -> None:
        """Who walks ahead in this world, and how many of the gold medals they ask for are won."""
        from scripts.menu_theme import COIN_GOLD, TEXT_MUTED, TEXT_PRIMARY, truncate_text

        UI = self._ui
        joined = self.cm.get_amount(skin.name) > 0
        figure = self._figure(skin, joined)
        surface.blit(figure, figure.get_rect(midbottom=(rect.left + 42, rect.bottom)))

        font = UI.get_font(13)
        x, y, right = rect.left + 74, rect.top + 24, rect.right - 14
        kind = "levels.joined" if joined else "levels.ahead"
        hint = truncate_text(font, self._own_words(f"{kind}_hint", skin), right - x)
        UI.draw_text_with_outline(surface, font, hint, x, y + 24 - font.get_height() // 2, TEXT_MUTED, scale=1)

        y -= font.get_height() // 2
        if not joined and skin.won != EVERY_WORLD:  # (all gold medals are counted at the top)
            won, needed = companions.progress(skin, self.golds)
            count = f"{won}/{needed}"
            right -= font.size(count)[0]
            UI.draw_text_with_outline(surface, font, count, right, y, COIN_GOLD if won else TEXT_MUTED, scale=1)
            medal = self._icon("gold", pale=not won)
            right -= medal.get_width() + 8
            surface.blit(medal, medal.get_rect(midleft=(right, rect.top + 24)))
            right -= 10
        title = truncate_text(font, self._own_words(kind, skin), right - x)
        UI.draw_text_with_outline(surface, font, title, x, y, COIN_GOLD if joined else TEXT_PRIMARY, scale=1)

    def _own_words(self, key: str, skin) -> str:
        """The words for `skin` under `key`, or those for everybody else."""
        own = self.loc.translate(f"{key}.{skin.attr}")
        return own if own != f"{key}.{skin.attr}" else self.loc.translate(key, skin.name)

    def pointer_widgets(self):
        return (self.widget,)

    def pointer_select(self, widget: ScrollableListWidget, index: int) -> None:
        """Pointing at a row does not select it yet: on its way to the button
        the pointer crosses other rows, and the level must not change under it."""
        self._pointed_row = index

    def pointer_activate(self, widget: ScrollableListWidget, button: int) -> None:
        """A click selects a level; on the one already selected it starts it."""
        if self._pointed_row != widget.selected_index:
            widget.select(self._pointed_row)
        elif button == 1:
            self.enter = True

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        if not self.accepts_input:
            return
        for e in events:
            if e.type == pygame.MOUSEMOTION and not getattr(e, "touch", False):
                self._hovered_row = self.widget.index_at(e.pos)
            clicked = self._buttons.clicked(e)
            if clicked == "play":
                ui_sound("menu_select")
                self.enter = True
            elif isinstance(clicked, int):
                ui_sound("menu_move")
                self.select_chapter(clicked)
                return

    def handle_actions(self, actions: Sequence[str]) -> None:
        if not self.accepts_input:
            return
        if actions:
            self._hovered_row = None  # the keys took over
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

    def render(self, surface: pygame.Surface) -> None:
        from scripts import web_runtime
        from scripts.menu_theme import (
            TEXT_LOCKED,
            TEXT_MUTED,
            TEXT_PRIMARY,
            draw_count_pill,
            draw_tab,
        )

        UI = self._ui
        W, H = surface.get_size()
        safe_top, safe_right, safe_bottom, safe_left = web_runtime.safe_area_insets(W, H)
        UI.render_menu_bg(surface, self.display, self.bg)
        self._buttons.clear()

        # The world, and all gold medals on the road
        pad_x = max(16, min(28, W // 40))
        left_x = max(pad_x, safe_left + 12)
        right_x = W - max(pad_x, safe_right + 12)
        world = self.chapters[self.chapter_index]
        UI.draw_text_with_outline(surface, UI.get_font(34), world.name, left_x, 18 + safe_top, TEXT_PRIMARY, scale=3)
        won = f"{len(self.golds.intersection(self._golden))}/{len(self._golden)}"
        draw_count_pill(surface, self._icon("gold"), won, right_x, 18 + safe_top)

        # The worlds by number; whatever is no world of the campaign by name
        tab = pygame.Rect(left_x, 68 + safe_top, 0, 34)
        for i, ch in enumerate(self.chapters):
            text = str(ch.number or ch.name)
            tab.w = max(64, UI.get_font(16).size(text)[0] + 32)
            reached = any(map(self.progress.is_unlocked, ch.level_ids))
            draw_tab(
                surface,
                tab,
                text,
                active=i == self.chapter_index,
                hovered=i == self._buttons.hovered,
                color=TEXT_MUTED if reached else TEXT_LOCKED,
            )
            self._buttons[i] = tab.copy()
            tab.x = tab.right + 10

        body_top = 116 + safe_top
        body = pygame.Rect(left_x, body_top, max(320, right_x - left_x), max(120, H - 56 - safe_bottom - body_top))
        col_gap = 18
        left_w = max(250, min(560, round((body.w - col_gap) * 0.46)))
        self._render_list(surface, pygame.Rect(body.left, body.top, left_w, body.h))
        left = body.left + left_w + col_gap
        if 0 <= self.widget.selected_index < len(self.levels):
            level = self.levels[self.widget.selected_index]
            self._render_detail(surface, pygame.Rect(left, body.top, body.right - left, body.h), level)

        self.back.render(surface)
        hint = self.loc.translate("levels.hint")
        font = UI.get_font(14)
        UI.draw_text_with_outline(
            surface, font, hint, right_x - font.size(hint)[0], H - 36 - safe_bottom, TEXT_MUTED, scale=2
        )

        # Fade to black as the picked level starts
        if self._leaving is not None:
            from scripts.transitions import clamp01, ease_in_cubic

            if self._black is None or self._black.get_size() != (W, H):
                self._black = pygame.Surface((W, H))
            self._black.set_alpha(round(255 * ease_in_cubic(clamp01(self._leaving / self.FADE_OUT))))
            surface.blit(self._black, (0, 0))

    def _icon(self, kind: str, pale: bool = False) -> pygame.Surface:
        """A padlock, a check mark or a medal ("gold" ...); `pale` if it is not won or not open."""
        icon = self._icons.get((kind, pale))
        if icon is None:
            from scripts.menu_theme import READY_CYAN, pixel_check_icon, pixel_lock_icon, pixel_medal_icon

            if kind == "lock":
                icon = pixel_lock_icon(True, 2)
            elif kind == "check":
                icon = pixel_check_icon(READY_CYAN, 2)
            else:
                icon = pixel_medal_icon(kind, 2)
            if pale:
                icon = icon.copy()
                icon.set_alpha(130)
            self._icons[kind, pale] = icon
        return icon

    def _render_list(self, surface: pygame.Surface, card: pygame.Rect) -> None:
        """The levels of the open world, and who walks ahead in it."""
        from scripts.level_info import level_number
        from scripts.menu_theme import (
            TEXT_LOCKED,
            TEXT_MUTED,
            TEXT_PRIMARY,
            draw_card,
            draw_selection_bar,
            glide,
            truncate_text,
        )

        UI = self._ui
        draw_card(surface, card)
        widget = self.widget
        low, high = self.ROW_SPACING
        ahead = companions.ahead_in(self.chapters[self.chapter_index].name)
        if card.h < 3 * low + self.AHEAD_H:
            ahead = None  # a low window keeps its rows
        self._render_progress(surface, pygame.Rect(card.left + 28, card.top + 20, card.w - 56, 8))
        top = card.top + 46
        room = card.bottom - (self.AHEAD_H if ahead else 24) - top
        spacing = max(low, min(high, room // max(1, len(self.levels))))
        widget.spacing = spacing
        widget.visible_rows = max(1, room // spacing)
        widget._ensure_visible()
        widget.scroll(0)  # with more room than before there may be nothing left to scroll
        if ahead is not None:
            self._render_ahead(surface, pygame.Rect(card.left + 14, card.bottom - 78, card.w - 28, 64), ahead)

        def row_rect(local: int) -> pygame.Rect:
            return pygame.Rect(card.left + 14, top + local * spacing, card.w - 28, spacing)

        local_sel = widget.visible_selected_local_index()
        if 0 <= local_sel < widget.visible_rows and self.levels:
            self._bar_y = glide(self._bar_y, row_rect(local_sel).centery)
            bar = row_rect(0).inflate(0, -6)
            bar.centery = round(self._bar_y)
            draw_selection_bar(surface, bar)

        font, number_font = UI.get_font(widget.font_size), UI.get_font(14)
        widget.clear_hit_rects()
        for i, name in enumerate(widget.visible_options()):
            idx = widget._scroll_offset + i
            level = self.levels[idx]
            row = row_rect(i)
            y = row.centery
            unlocked = self.progress.is_unlocked(level)
            selected = idx == widget.selected_index
            widget.record_row(idx, row, pad_x=0)
            if idx == self._hovered_row and not selected:
                draw_selection_bar(surface, row.inflate(0, -6), alpha=24, edge_w=0)

            number = str(level_number(level) or level)
            color = TEXT_MUTED if unlocked else TEXT_LOCKED
            UI.draw_text_with_outline(surface, number_font, number, row.left + 42, y + 2, color, center=True, scale=1)

            # One thing on the right: the medal, that it is done, or that it is locked
            right = row.right - 14
            medal = self._medal(level)
            icon = None
            if not unlocked:
                icon = self._icon("lock", pale=True)
            elif medal is not None:
                icon = self._icon(medal, pale=self._is_old_gold(level))
            elif self._best_time_ms(level) is not None:
                icon = self._icon("check")
            if icon is not None:
                surface.blit(icon, icon.get_rect(midright=(right, y)))
                right -= icon.get_width() + 6

            x = row.left + 74
            if selected:
                color = UI.SELECTOR_COLOR
            else:
                color = TEXT_PRIMARY if unlocked else TEXT_LOCKED
            text = truncate_text(font, name, max(60, right - x))
            UI.draw_text_with_outline(surface, font, text, x, y - font.get_height() // 2, color, scale=2)

        widget.render_more(surface, card.centerx, top - 9, row_rect(widget.visible_rows).top + 7)

    def _render_progress(self, surface: pygame.Surface, rect: pygame.Rect) -> None:
        """How much of the open world is done, and dimmed behind it how much is open."""
        from scripts.menu_theme import COIN_GOLD, READY_CYAN, TEXT_MUTED, draw_progress_bar

        total = len(self.levels)
        done = sum(str(level) in self.best_times for level in self.levels)
        unlocked = sum(map(self.progress.is_unlocked, self.levels))
        complete = done == total
        count = f"{done}/{total}"
        font = self._ui.get_font(14)
        w, h = font.size(count)
        self._ui.draw_text_with_outline(
            surface, font, count, rect.right - w, rect.centery - h // 2, COIN_GOLD if complete else TEXT_MUTED, scale=1
        )
        draw_progress_bar(
            surface,
            pygame.Rect(rect.left, rect.top, rect.w - w - 14, rect.h),
            done / max(1, total),
            fill_color=COIN_GOLD if complete else READY_CYAN,
            secondary_fraction=unlocked / max(1, total),
        )

    def _render_detail(self, surface: pygame.Surface, card: pygame.Rect, level) -> None:
        """The picture of the selected level, what it asks for, and the button that starts it."""
        from scripts.level_info import level_info, level_name, level_number
        from scripts.menu_theme import (
            MEDAL_TEXT_COLORS,
            PANEL_BG_DEEP,
            TEXT_LOCKED,
            TEXT_MUTED,
            TEXT_PRIMARY,
            draw_button,
            draw_card,
            draw_media_frame,
            draw_pill,
            format_target_ms,
            format_time_ms,
            pixel_lock_icon,
        )
        from scripts.skin_preview import wrap_evenly

        UI = self._ui
        draw_card(surface, card)
        info = level_info(level)
        unlocked = self.progress.is_unlocked(level)

        def line(text: str, size: int, y: int, color) -> None:
            font = UI.get_font(size)
            UI.draw_text_with_outline(
                surface, font, text, card.centerx, y, color, center=True, scale=2 if size > 14 else 1
            )

        # The picture, under a padlock as long as the level is locked
        fits = min((card.w - 48) / self.PICTURE[0], card.h * 0.52 / self.PICTURE[1])
        fits = max(1, int(fits * 2)) / 2  # by halves, or its pixels come out uneven
        picture = pygame.Rect(0, card.top + 24, round(self.PICTURE[0] * fits), round(self.PICTURE[1] * fits))
        picture.centerx = card.centerx
        if self._shake:
            picture.x += round(math.sin(self._shake * 1.9) * 10 * self._shake / self.SHAKE)
        draw_media_frame(surface, picture)
        surface.blit(self._thumbnail(level, picture.size), picture)
        if not unlocked:
            lock = pixel_lock_icon(True, 5)
            badge = pygame.Rect(0, 0, lock.get_width() + 26, lock.get_height() + 20)
            badge.center = picture.center
            draw_pill(surface, badge, bg=PANEL_BG_DEEP, border=(120, 140, 168, 200), radius=6)
            surface.blit(lock, lock.get_rect(center=badge.center))

        # Its name and what it is like there
        y = picture.bottom + 32
        number = f"{info.chapter}-{level_number(level)}  " if info.chapter else ""
        line(number + info.name, 22, y, TEXT_PRIMARY)
        y += 28
        for text in wrap_evenly(UI.get_font(14), info.setting, card.w - 56):
            line(text, 14, y, TEXT_MUTED)
            y += 20

        button = pygame.Rect(card.left + 24, card.bottom - 24 - 44, card.w - 48, 44)
        if not unlocked:
            before = self._level_before(level)
            if before is not None:
                line(self.loc.translate("levels.locked", level_name(before)), 14, button.centery, TEXT_MUTED)
            return

        self._buttons["play"] = button
        hovered = self._buttons.hovered == "play"
        draw_button(surface, button, self.loc.translate("levels.key"), self.loc.translate("menu.play"), hovered=hovered)

        # The times its medals ask for, those won in their colour, and the best time so far
        y = button.top - 24
        best = self._best_time_ms(level)
        old_gold = self._is_old_gold(level)
        if info.gold_ms > 0:
            font = UI.get_font(14)
            column = min(130, (card.w - 48) // 3)
            for i, (tier, target) in enumerate(
                (("gold", info.gold_ms), ("silver", info.silver_ms), ("bronze", info.bronze_ms))
            ):
                won = level in self.golds or (best is not None and best <= target and not (old_gold and tier == "gold"))
                icon = self._icon(tier, pale=not won)
                text = format_target_ms(target)
                x = card.centerx + (i - 1) * column - (icon.get_width() + 8 + font.size(text)[0]) // 2
                surface.blit(icon, icon.get_rect(midleft=(x, y)))
                color = MEDAL_TEXT_COLORS[tier] if won else TEXT_LOCKED
                UI.draw_text_with_outline(
                    surface, font, text, x + icon.get_width() + 8, y - font.get_height() // 2, color, scale=1
                )
            y -= 27
        if best is not None:
            if old_gold:
                line(self.loc.translate("levels.old_gold"), 13, y, TEXT_MUTED)
                y -= 21
            line(self.loc.translate("levels.best", format_time_ms(best)), 14, y, TEXT_PRIMARY)
