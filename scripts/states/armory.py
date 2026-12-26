"""Armory (weapons, gear, and ninja skins) menu state."""

from __future__ import annotations

import math
from typing import Sequence

import pygame

from scripts import gpu_renderer, hd

from scripts.audio_service import ui_sound
from scripts.states.base import State
from scripts.ui_widgets import BackButton, ScrollableListWidget


class ArmoryState(State):
    """Unified Armory / Shop screen combining Store & Accessories in one place.

    Top category tabs (Weapons / Gear / Skins) let players browse, buy, and
    immediately equip items without bouncing between two separate menus:
    - Unowned item + ENTER -> Buy & automatically Equip
    - Owned item + ENTER   -> Equip immediately
    - Stackable item (Ammo, Ninja Stars, Shield) -> Buy more with ENTER (when
      already equipped / supply) or B (anytime) or by clicking the Buy button.
    """

    living_backdrop = True
    gpu_native = True
    name = "ArmoryState"

    CATEGORIES = ("weapons", "gear", "skins")
    VISIBLE_ROWS = 8
    ROW_SPACING = 48
    ICON_SIZE = 34
    SHAKE = 16

    def __init__(self, initial_category: str = "weapons") -> None:
        from scripts.collectableManager import CollectableManager
        from scripts.displayManager import DisplayManager
        from scripts.localization import LocalizationService
        from scripts.settings import settings
        from scripts.skin_preview import SkinPreview
        from scripts.ui import UI

        self.loc = LocalizationService.get()
        self.dm = DisplayManager()
        self.display = pygame.Surface((self.dm.BASE_W, self.dm.BASE_H), pygame.SRCALPHA)
        self.bg = pygame.image.load("data/images/background-big.png")
        self._ui = UI
        self.settings = settings
        self.cm = CollectableManager(None)
        self.preview = SkinPreview()
        self._scene = None
        self._icons: dict = {}

        self.category: str = initial_category if initial_category in self.CATEGORIES else "weapons"
        self.items: list[str] = []
        self.item_widget = ScrollableListWidget(
            [], visible_rows=self.VISIBLE_ROWS, spacing=self.ROW_SPACING, font_size=19
        )
        # Keep `widget` alias pointing to active list for convenience
        self.widget = self.item_widget

        self.message: str | None = None
        self.message_color: tuple[int, int, int] = (106, 236, 146)
        self.message_timer = 0.0
        self._coin_flash = 0
        self._shake = 0
        self._bar_y: float | None = None
        self._tab_rects: list[tuple[str, pygame.Rect]] = []
        self._hovered_tab: str | None = None
        self._primary_rect: pygame.Rect | None = None
        self._buy_more_rect: pygame.Rect | None = None
        self._hovered_cta: str | None = None

        self.back: BackButton = BackButton()
        self.request_back = False
        self.enter = False
        self._buy_more_requested = False
        self._upgrade_requested = False

        self.open_category(self.category)

    # Category & item helpers ---------------------------------------
    def _slots(self, category: str):
        return {
            "weapons": (self.cm.WEAPONS, "selected_weapon"),
            "gear": (self.cm.GEAR, "selected_gear"),
            "skins": (self.cm.SKINS, "selected_skin"),
        }[category]

    def items_of(self, category: str) -> list[str]:
        """All focusable items in the category, plus Start Pass in Gear."""
        names = list(self.cm.list_shown_skins() if category == "skins" else self._slots(category)[0])
        if category == "gear" and "Start Pass" not in names:
            names.append("Start Pass")
        return names

    def is_equippable(self, name: str, category: str | None = None) -> bool:
        cat = category or self.category
        return name in self._slots(cat)[0]

    def stackable(self, name: str) -> bool:
        return self.cm.is_stackable(name)

    def upgradeable(self, name: str) -> bool:
        return self.cm.upgrade_price(name) is not None

    def owned(self, name: str) -> bool:
        return self.cm.get_amount(name) > 0

    def equipped(self, category: str | None = None) -> str:
        cat = category or self.category
        names, attr = self._slots(cat)
        idx = getattr(self.settings, attr)
        return names[idx] if 0 <= idx < len(names) else names[0]

    def is_equipped(self, name: str, category: str | None = None) -> bool:
        return self.is_equippable(name, category) and name == self.equipped(category)

    def _category_progress(self, category: str) -> tuple[int, int]:
        """(owned_count, total_count) of permanent/equippable items in `category`."""
        names = [n for n in self.items_of(category) if n not in ("Default", "None", "Start Pass")]
        return sum(1 for n in names if self.owned(n)), len(names)

    def open_category(self, category: str) -> None:
        if category not in self.CATEGORIES:
            return
        self.category = category
        self.items = self.items_of(category)
        self.item_widget.set_options(self.items)
        # Focus the currently equipped item in this category
        eq = self.equipped(category)
        if eq in self.items:
            self.item_widget.select(self.items.index(eq))
        self._bar_y = None
        self._shake = 0

    def _step_category(self, step: int) -> None:
        idx = self.CATEGORIES.index(self.category)
        self.open_category(self.CATEGORIES[(idx + step) % len(self.CATEGORIES)])

    def say(self, text: str, seconds: float = 1.8, color: tuple[int, int, int] = (106, 236, 146)) -> None:
        self.message = text
        self.message_color = color
        self.message_timer = seconds

    def _equip(self, name: str) -> None:
        names, attr = self._slots(self.category)
        if name in names:
            setattr(self.settings, attr, names.index(name))
            self.settings._dirty = True
            self.settings.flush()

    def _buy(self, name: str, auto_equip: bool = False) -> None:
        from scripts.menu_theme import SUCCESS_GREEN, WARN_RED

        title = self.cm.display_name(name)
        price = self.cm.ITEMS.get(name, 0)
        result = self.cm.buy_collectable(name)
        if result == "success":
            if auto_equip and self.is_equippable(name):
                self._equip(name)
                self.say(self.loc.translate("armory.bought_equipped", title), 2.0, SUCCESS_GREEN)
            else:
                self.say(self.loc.translate("store.buy_success", title, price), 1.8, SUCCESS_GREEN)
        elif result == "not enough coins":
            self._coin_flash = 20
            self._shake = self.SHAKE
            short = max(0, price - self.cm.coins)
            self.say(f"{self.loc.translate('store.not_enough')} (-${short})", 1.8, WARN_RED)
        elif result == "already owned":
            if self.is_equippable(name):
                self._equip(name)
                self.say(self.loc.translate("accessories.equipped", title), 1.4, SUCCESS_GREEN)
            else:
                self.say(self.loc.translate("store.already_owned", title), 1.4, WARN_RED)
        else:
            self.say(result, 1.5, WARN_RED)

    def _upgrade(self, name: str) -> None:
        from scripts.menu_theme import READY_CYAN, SUCCESS_GREEN, WARN_RED

        title = self.cm.display_name(name)
        cost = self.cm.upgrade_price(name)
        result = self.cm.upgrade_item(name)
        if result == "success":
            lv = self.cm.get_level(name)
            self.say(self.loc.translate("armory.upgraded", title, lv), 2.0, SUCCESS_GREEN)
        elif result == "not enough coins":
            self._coin_flash = 20
            self._shake = self.SHAKE
            short = max(0, (cost or 0) - self.cm.coins)
            self.say(f"{self.loc.translate('store.not_enough')} (-${short})", 1.8, WARN_RED)
        elif result == "max level":
            self.say(self.loc.translate("armory.max_level", title), 1.4, READY_CYAN)
        else:
            self.say(result, 1.5, WARN_RED)

    def activate(self, name: str) -> None:
        """Primary action: unlock & focus, focus, or buy stackable (never auto-upgrades)."""
        from scripts.menu_theme import READY_CYAN, SUCCESS_GREEN

        title = self.cm.display_name(name)
        if not self.is_equippable(name):
            # Consumable (Start Pass)
            self._buy(name, auto_equip=False)
            return

        if not self.owned(name):
            # Unlock into Item-Block pool AND set as Focus in one step
            self._buy(name, auto_equip=True)
            return

        if not self.is_equipped(name):
            self._equip(name)
            self.say(self.loc.translate("accessories.equipped", title), 1.4, SUCCESS_GREEN)
            return

        # Already focused: never auto-spend on Enter (upgrades use the dedicated Upgrade button / U)
        self.say(self.loc.translate("armory.already_equipped", title), 1.2, READY_CYAN)

    # State hooks ---------------------------------------------------
    def pointer_widgets(self):
        return (self.item_widget,)

    def pointer_activate(self, widget: ScrollableListWidget, button: int) -> None:
        """Left list clicks only select/inspect an item; actions live on the right detail panel."""
        return

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        for e in events:
            if e.type == pygame.KEYDOWN and e.key == pygame.K_b:
                self._buy_more_requested = True
            elif e.type == pygame.KEYDOWN and e.key == pygame.K_u:
                self._upgrade_requested = True
            elif e.type == pygame.MOUSEMOTION:
                self._hovered_tab = next((cat for cat, r in self._tab_rects if r.collidepoint(e.pos)), None)
                if self._primary_rect is not None and self._primary_rect.collidepoint(e.pos):
                    self._hovered_cta = "primary"
                elif self._buy_more_rect is not None and self._buy_more_rect.collidepoint(e.pos):
                    self._hovered_cta = "buy_more"
                else:
                    self._hovered_cta = None
            elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                for cat, r in self._tab_rects:
                    if r.collidepoint(e.pos):
                        ui_sound("menu_move")
                        self.open_category(cat)
                        return
                if self._primary_rect is not None and self._primary_rect.collidepoint(e.pos):
                    ui_sound("menu_select")
                    self.enter = True
                elif self._buy_more_rect is not None and self._buy_more_rect.collidepoint(e.pos):
                    ui_sound("menu_select")
                    if self.items and 0 <= self.item_widget.selected_index < len(self.items):
                        sel = self.items[self.item_widget.selected_index]
                        if self.upgradeable(sel):
                            self._upgrade_requested = True
                        else:
                            self._buy_more_requested = True

    def handle_actions(self, actions: Sequence[str]) -> None:
        for a in actions:
            if a == "menu_up":
                self.item_widget.move_up()
            elif a == "menu_down":
                self.item_widget.move_down()
            elif a == "options_left":
                ui_sound("menu_move")
                self._step_category(-1)
            elif a in ("options_right", "accessories_switch"):
                ui_sound("menu_move")
                self._step_category(1)
            elif a == "menu_select":
                self.enter = True
            elif a in ("menu_back", "menu_quit"):
                self.request_back = True

    def update(self, dt: float) -> None:
        self.preview.update(dt)
        if self.enter:
            self.enter = False
            if self.items and 0 <= self.item_widget.selected_index < len(self.items):
                self.activate(self.items[self.item_widget.selected_index])
        if self._buy_more_requested:
            self._buy_more_requested = False
            if self.items and 0 <= self.item_widget.selected_index < len(self.items):
                name = self.items[self.item_widget.selected_index]
                if self.stackable(name):
                    self._buy(name, auto_equip=False)
        if self._upgrade_requested:
            self._upgrade_requested = False
            if self.items and 0 <= self.item_widget.selected_index < len(self.items):
                name = self.items[self.item_widget.selected_index]
                if self.cm.get_level(name) > 0:
                    self._upgrade(name)
        if self._coin_flash > 0:
            self._coin_flash -= 1
        if self._shake > 0:
            self._shake -= 1
        if self.message_timer > 0:
            self.message_timer -= dt
            if self.message_timer <= 0:
                self.message = None

    # Rendering -----------------------------------------------------
    def _icon(self, name: str) -> pygame.Surface | None:
        from scripts.collectableManager import ITEM_ICONS
        from scripts.item_fx import image
        from scripts.skin_preview import _load_frames

        fine = bool(self.settings.hd_graphics)
        key = (name, self.settings.selected_skin if name == "Default" else 0, fine)
        if key in self._icons:
            return self._icons[key]
        img = None
        skin = self.cm.SKIN_INFO.get(name)
        if name == "Default" and skin is None:
            skin = self.cm.SKIN_INFO.get(self.cm.SKINS[self.settings.selected_skin])
        if skin is not None:
            img = _load_frames(skin.path, "idle")[0]
        elif name in ITEM_ICONS:
            img = image(ITEM_ICONS[name])
        if img is not None:
            scale = max(1, min(2, self.ICON_SIZE // max(1, max(img.get_size()))))
            size = (img.get_width() * scale, img.get_height() * scale)
            img = hd.twin(img) if fine and scale == hd.DENSITY else pygame.transform.scale(img, size)
        self._icons[key] = img
        return img

    def render(self, surface: pygame.Surface) -> None:
        from scripts.menu_theme import (
            ACCENT_RIM,
            BAR_ACCENT,
            COIN_GOLD,
            PANEL_BG_DEEP,
            PILL_ACTIVE_BG,
            PILL_BG,
            PILL_GOLD_BG,
            PILL_SUCCESS_BG,
            PILL_WARN_BG,
            READY_CYAN,
            SUCCESS_GREEN,
            TEXT_MUTED,
            TEXT_PRIMARY,
            WARN_RED,
            draw_card,
            draw_coin_pill,
            draw_divider,
            draw_pill,
            draw_progress_bar,
            draw_selection_bar,
            glide,
            pixel_check_icon,
            pixel_lock_icon,
            truncate_text,
        )

        UI = self._ui
        W, H = surface.get_size()
        UI.render_menu_bg(surface, self.display, self.bg)

        pad_x = max(16, min(28, W // 40))

        # --- Top Header: Title + Coin Pill ---
        UI.draw_text_with_outline(
            surface, UI.get_font(34), self.loc.translate("armory.title"), pad_x, 18, TEXT_PRIMARY, scale=3
        )
        draw_coin_pill(surface, self.cm.coins, W - pad_x, 18, align="right", highlight=self._coin_flash > 0)

        # --- Category Tab Strip + Current Loadout Summary ---
        tab_y = 68
        tab_h = 34
        tab_gap = 10
        tab_w = max(140, min(214, (W - pad_x * 2) // 5))
        tab_font = UI.get_font(14)
        self._tab_rects = []
        for ti, cat in enumerate(self.CATEGORIES):
            tx = pad_x + ti * (tab_w + tab_gap)
            rect = pygame.Rect(tx, tab_y, tab_w, tab_h)
            self._tab_rects.append((cat, rect))
            active = cat == self.category
            hovered = cat == self._hovered_tab
            owned_c, total_c = self._category_progress(cat)
            label = f"{self.loc.translate(f'accessories.{cat}')}  {owned_c}/{total_c}"
            bg = PILL_ACTIVE_BG if active else (PILL_BG if hovered else PANEL_BG_DEEP)
            border = (*BAR_ACCENT, 240) if active else ((*READY_CYAN, 200) if hovered else ACCENT_RIM)
            draw_pill(surface, rect, bg=bg, border=border, radius=4)
            UI.draw_text_with_outline(
                surface,
                tab_font,
                label,
                rect.centerx,
                rect.centery,
                TEXT_PRIMARY if (active or hovered) else TEXT_MUTED,
                center=True,
                scale=2,
            )

        # Compact Loadout summary pill on the right of the tab bar
        tabs_right = pad_x + len(self.CATEGORIES) * (tab_w + tab_gap)
        loadout_avail = W - pad_x - tabs_right - 8
        if loadout_avail >= 260:
            lo_rect = pygame.Rect(W - pad_x - min(540, loadout_avail), tab_y, min(540, loadout_avail), tab_h)
            draw_pill(surface, lo_rect, bg=PANEL_BG_DEEP, border=ACCENT_RIM, radius=4)
            passes = self.cm.get_amount("Start Pass")
            lo_txt = f"FOCUS: {self.equipped('weapons')} / {self.equipped('gear')}   SKIN: {self.equipped('skins')}"
            if passes:
                lo_txt += f"   PASS: x{passes}"
            # As large as fits
            lo_font = next((f for f in map(UI.get_font, (12, 11)) if f.size(lo_txt)[0] <= lo_rect.w - 20), None)
            lo_font = lo_font or UI.get_font(10)
            lo_txt = truncate_text(lo_font, lo_txt, lo_rect.w - 20)
            UI.draw_text_with_outline(
                surface, lo_font, lo_txt, lo_rect.centerx, lo_rect.centery, TEXT_MUTED, center=True, scale=1
            )

        # --- Two-Column Card Body ---
        body_top = tab_y + tab_h + 14
        body_bottom = max(body_top + 120, H - 56)
        body_h = body_bottom - body_top
        col_gap = 18
        left_w = max(250, min(580, round((W - pad_x * 2 - col_gap) * 0.46)))
        right_w = max(220, W - pad_x * 2 - col_gap - left_w)
        left_card = pygame.Rect(pad_x, body_top, left_w, body_h)
        right_card = pygame.Rect(left_card.right + col_gap, body_top, right_w, body_h)

        draw_card(surface, left_card)
        draw_card(surface, right_card)

        # --- Left Card: Category Progress + Item List ---
        owned_c, total_c = self._category_progress(self.category)
        cat_title = self.loc.translate(f"accessories.{self.category}")
        hdr_font = UI.get_font(16)
        UI.draw_text_with_outline(
            surface, hdr_font, cat_title, left_card.left + 18, left_card.top + 14, READY_CYAN, scale=2
        )
        prog_str = self.loc.translate("store.owned_count", owned_c, total_c)
        pw = hdr_font.size(prog_str)[0]
        UI.draw_text_with_outline(
            surface, hdr_font, prog_str, left_card.right - 18 - pw, left_card.top + 14, TEXT_MUTED, scale=2
        )
        draw_progress_bar(
            surface,
            pygame.Rect(left_card.left + 18, left_card.top + 38, left_card.w - 36, 7),
            owned_c / max(1, total_c),
            fill_color=COIN_GOLD if owned_c == total_c and total_c > 0 else READY_CYAN,
        )
        draw_divider(surface, left_card.left + 16, left_card.right - 16, left_card.top + 54)

        list_top = left_card.top + 66
        avail_h = max(self.ROW_SPACING, left_card.bottom - 18 - list_top)
        widget = self.item_widget
        widget.visible_rows = max(1, min(self.VISIBLE_ROWS, avail_h // self.ROW_SPACING))
        widget._ensure_visible()

        # Gliding selection bar
        local_sel = widget.visible_selected_local_index()
        if 0 <= local_sel < widget.visible_rows and self.items:
            target_y = list_top + local_sel * self.ROW_SPACING + self.ROW_SPACING // 2
            self._bar_y = glide(self._bar_y, target_y)
            bar_r = pygame.Rect(left_card.left + 14, 0, left_card.w - 28, self.ROW_SPACING - 6)
            bar_r.centery = round(self._bar_y)
            draw_selection_bar(surface, bar_r)

        font = UI.get_font(widget.font_size)
        badge_font = UI.get_font(12)
        widget.clear_hit_rects()
        for i in range(widget.visible_rows):
            idx = widget._scroll_offset + i
            if idx >= len(self.items):
                break
            name = self.items[idx]
            ry = list_top + i * self.ROW_SPACING + self.ROW_SPACING // 2
            owned = self.owned(name)
            equipped = self.is_equipped(name)
            selected = idx == widget.selected_index

            # 1. Crisp pixel status icon
            if equipped:
                st_ic = pixel_check_icon(READY_CYAN, 2)
            elif owned:
                st_ic = pixel_check_icon(SUCCESS_GREEN, 2)
            else:
                st_ic = pixel_lock_icon(True, 2)
            surface.blit(st_ic, st_ic.get_rect(center=(left_card.left + 28, ry)))

            # 2. Item sprite
            sprite = self._icon(name)
            if sprite is not None:
                if not owned:
                    sprite = sprite.copy()
                    sprite.set_alpha(135)
                bob = -2 if selected and int(self.preview.ticks // 15) % 2 else 0
                surface.blit(sprite, sprite.get_rect(center=(left_card.left + 64, ry + bob)))

            # 3. Right status / price / upgrade level badge pill
            price = self.cm.ITEMS.get(name, 0)
            amt = self.cm.get_amount(name)
            lv = self.cm.get_level(name)
            if equipped:
                if lv > 0:
                    lv_tag = "MAX" if lv >= 3 else f"LV{lv}"
                    b_txt = f"{self.loc.translate('armory.equipped_badge')} {lv_tag}"
                else:
                    b_txt = self.loc.translate("armory.equipped_badge")
                b_bg, b_border, b_col = PILL_SUCCESS_BG, (*READY_CYAN, 220), READY_CYAN
            elif owned and not self.stackable(name):
                b_txt = ("MAX" if lv >= 3 else f"LV {lv}/3") if lv > 0 else self.loc.translate("armory.owned_badge")
                b_bg, b_border, b_col = PILL_BG, (*SUCCESS_GREEN, 175), SUCCESS_GREEN
            elif self.stackable(name) and owned:
                b_txt = f"x{amt}  ${price}"
                can_buy = self.cm.coins >= price
                b_bg = PILL_GOLD_BG if can_buy else PILL_BG
                b_border = (*COIN_GOLD, 200) if can_buy else (92, 108, 128, 160)
                b_col = COIN_GOLD if can_buy else TEXT_MUTED
            else:
                b_txt = f"${price}"
                can_buy = self.cm.coins >= price
                b_bg = PILL_GOLD_BG if can_buy else PILL_WARN_BG
                b_border = (*COIN_GOLD, 210) if can_buy else (*WARN_RED, 160)
                b_col = COIN_GOLD if can_buy else WARN_RED

            bw = badge_font.size(b_txt)[0] + 16
            bh = 24
            badge_r = pygame.Rect(left_card.right - 18 - bw, ry - bh // 2, bw, bh)
            draw_pill(surface, badge_r, bg=b_bg, border=b_border, radius=3, outer_border=False)
            UI.draw_text_with_outline(
                surface, badge_font, b_txt, badge_r.centerx, badge_r.centery, b_col, center=True, scale=1
            )

            # 4. Item label
            name_x = left_card.left + 90
            max_nw = max(60, badge_r.left - 10 - name_x)
            name_txt = truncate_text(font, name, max_nw)
            name_col = UI.SELECTOR_COLOR if selected else (TEXT_PRIMARY if owned else TEXT_MUTED)
            UI.draw_text_with_outline(surface, font, name_txt, name_x, ry - font.get_height() // 2, name_col, scale=2)

            row_hit = pygame.Rect(left_card.left + 14, ry - self.ROW_SPACING // 2, left_card.w - 28, self.ROW_SPACING)
            widget.record_row(idx, row_hit, pad_x=0)

        # --- Right Card: Live Showcase Stage + Details + Action Buttons ---
        self._primary_rect = None
        self._buy_more_rect = None
        if self.items and 0 <= widget.selected_index < len(self.items):
            self._render_detail_card(surface, right_card, self.items[widget.selected_index])

        # --- Footer ---
        self.back.render(surface)
        hint = self.loc.translate("armory.hint")
        h_font = UI.get_font(14)
        UI.draw_text_with_outline(surface, h_font, hint, W - pad_x - h_font.size(hint)[0], H - 36, TEXT_MUTED, scale=2)

    def _render_detail_card(self, surface: pygame.Surface, card: pygame.Rect, name: str) -> None:
        from scripts.collectableManager import ITEM_DESCRIPTIONS
        from scripts.item_showcase import scene_for
        from scripts.menu_theme import (
            ACCENT,
            BAR_ACCENT,
            COIN_GOLD,
            PILL_ACTIVE_BG,
            PILL_GOLD_BG,
            PILL_SUCCESS_BG,
            PILL_WARN_BG,
            READY_CYAN,
            SUCCESS_GREEN,
            TEXT_MUTED,
            TEXT_PRIMARY,
            WARN_RED,
            draw_divider,
            draw_media_frame,
            draw_pill,
        )
        from scripts.skin_preview import STAGE, wrap_text

        UI = self._ui
        owned = self.owned(name)
        equipped = self.is_equipped(name)
        stack = self.stackable(name)
        price = self.cm.ITEMS.get(name, 0)
        can_buy = self.cm.coins >= price

        # Stage fitted cleanly inside top of right card
        max_sw = max(96, card.w - 40)
        max_sh = max(56, min(260, round(card.h * 0.48)))
        scale = max(1, min(max_sw // STAGE[0], max_sh // STAGE[1]))
        sw, sh = STAGE[0] * scale, STAGE[1] * scale
        sx = card.centerx - sw // 2
        sy = card.top + 18
        if self._shake:
            sx += round(math.sin(self._shake * 1.9) * 8 * self._shake / self.SHAKE)
        stage_rect = pygame.Rect(sx, sy, sw, sh)
        frame_col = READY_CYAN if equipped else (BAR_ACCENT if owned else ACCENT)
        draw_media_frame(surface, stage_rect, border_color=frame_col)

        skin = self.cm.SKIN_INFO.get(name)
        if skin is not None:
            self.preview.set_skin(skin.path)
            title, text, scene = skin.title, skin.description, None
        else:
            self.preview.set_skin(self.cm.SKIN_PATHS[self.settings.selected_skin], showcase=False)
            title, text = name, ITEM_DESCRIPTIONS.get(name, "")
            if self._scene is None or self._scene.name != name:
                self._scene = scene_for(name)
                self.preview.ticks = 0.0
            scene = self._scene
        self.preview.render_stage(surface, stage_rect, scene=scene)

        # Title + stock / upgrade level pips
        from scripts.collectableManager import MAX_UPGRADE_LEVEL, UPGRADE_PERKS

        y = stage_rect.bottom + 20
        UI.draw_text_with_outline(surface, UI.get_font(22), title, card.centerx, y, TEXT_PRIMARY, center=True, scale=2)
        y += 24

        lv = self.cm.get_level(name)
        up_cost = self.cm.upgrade_price(name)
        can_upgrade = up_cost is not None and self.cm.coins >= up_cost

        if stack:
            idef = self.cm.get_item_def(name)
            inc = idef.increment if idef else 1
            stock_txt = f"{self.loc.translate('armory.in_stock', self.cm.get_amount(name))}   (+{inc} for ${price})"
            UI.draw_text_with_outline(
                surface, UI.get_font(14), stock_txt, card.centerx, y, READY_CYAN, center=True, scale=2
            )
            y += 22
        elif name in UPGRADE_PERKS:
            perks = UPGRADE_PERKS[name]
            # Visual 3-pip level indicator + clear current/next summary
            pip_w, pip_h, pip_gap = 22, 6, 6
            total_pw = MAX_UPGRADE_LEVEL * pip_w + (MAX_UPGRADE_LEVEL - 1) * pip_gap
            px0 = card.centerx - total_pw // 2
            for p_i in range(MAX_UPGRADE_LEVEL):
                pr = pygame.Rect(px0 + p_i * (pip_w + pip_gap), y, pip_w, pip_h)
                filled = p_i < lv
                fill_col = COIN_GOLD if lv >= MAX_UPGRADE_LEVEL else (READY_CYAN if filled else (46, 58, 78))
                gpu_renderer.draw_rect(surface, fill_col, pr, border_radius=2)
                gpu_renderer.draw_rect(surface, (14, 18, 28), pr, width=1, border_radius=2)
            y += 14
            if lv > 0:
                tier_txt = f"Level {lv}/{MAX_UPGRADE_LEVEL}: {perks[lv - 1]}"
                UI.draw_text_with_outline(
                    surface, UI.get_font(13), tier_txt, card.centerx, y, READY_CYAN, center=True, scale=1
                )
                y += 18
                if lv < MAX_UPGRADE_LEVEL:
                    next_txt = f"Next (Lv {lv + 1}): {perks[lv]}"
                    UI.draw_text_with_outline(
                        surface, UI.get_font(12), next_txt, card.centerx, y, COIN_GOLD, center=True, scale=1
                    )
                    y += 18
            else:
                tier_txt = f"Lv 1: {perks[0]}"
                UI.draw_text_with_outline(
                    surface, UI.get_font(13), tier_txt, card.centerx, y, READY_CYAN, center=True, scale=1
                )
                y += 18

        # Description
        desc_font = UI.get_font(13)
        rows = max(2, (card.bottom - 104 - y) // 18)  # down to the buttons
        for line in wrap_text(desc_font, text, card.w - 48)[:rows]:
            UI.draw_text_with_outline(surface, desc_font, line, card.centerx, y, TEXT_MUTED, center=True, scale=1)
            y += 18

        y = max(y + 6, card.bottom - 104)
        draw_divider(surface, card.left + 20, card.right - 20, y)
        y += 12

        # Action CTA Pill(s) — dedicated buttons, never overloaded onto a double-click!
        inner_w = card.w - 40
        cta_h = 40
        idef = self.cm.get_item_def(name)
        inc = idef.increment if idef else 1

        if not self.is_equippable(name):
            # Stackable consumable (Start Pass)
            rect = pygame.Rect(card.left + 20, y, inner_w, cta_h)
            self._primary_rect = rect
            bg = PILL_GOLD_BG if can_buy else PILL_WARN_BG
            border = (
                (*BAR_ACCENT, 240)
                if self._hovered_cta == "primary"
                else ((*COIN_GOLD, 220) if can_buy else (*WARN_RED, 180))
            )
            draw_pill(surface, rect, bg=bg, border=border, radius=5)
            lbl = self.loc.translate("armory.buy_more", inc, price)
            UI.draw_text_with_outline(
                surface,
                UI.get_font(18),
                lbl,
                rect.centerx,
                rect.centery,
                COIN_GOLD if can_buy else WARN_RED,
                center=True,
                scale=2,
            )
        elif not owned:
            # Unlock into Item-Block pool & Focus
            rect = pygame.Rect(card.left + 20, y, inner_w, cta_h)
            self._primary_rect = rect
            bg = PILL_GOLD_BG if can_buy else PILL_WARN_BG
            border = (
                (*BAR_ACCENT, 240)
                if self._hovered_cta == "primary"
                else ((*COIN_GOLD, 220) if can_buy else (*WARN_RED, 180))
            )
            draw_pill(surface, rect, bg=bg, border=border, radius=5)
            lbl = (
                self.loc.translate("armory.buy_equip", price)
                if can_buy
                else f"Need ${price}  (${price - self.cm.coins} short)"
            )
            UI.draw_text_with_outline(
                surface,
                UI.get_font(18),
                lbl,
                rect.centerx,
                rect.centery,
                COIN_GOLD if can_buy else WARN_RED,
                center=True,
                scale=2,
            )
        elif not equipped:
            if up_cost is not None:
                # Split buttons: [ENTER Set Focus] + [U Upgrade Lv N ($cost)]
                half_w = (inner_w - 10) // 2
                r1 = pygame.Rect(card.left + 20, y, half_w, cta_h)
                r2 = pygame.Rect(r1.right + 10, y, inner_w - half_w - 10, cta_h)
                self._primary_rect = r1
                self._buy_more_rect = r2
                draw_pill(
                    surface,
                    r1,
                    bg=PILL_ACTIVE_BG,
                    border=(*BAR_ACCENT, 240) if self._hovered_cta == "primary" else (*READY_CYAN, 210),
                    radius=5,
                )
                UI.draw_text_with_outline(
                    surface,
                    UI.get_font(15),
                    self.loc.translate("armory.equip"),
                    r1.centerx,
                    r1.centery,
                    TEXT_PRIMARY,
                    center=True,
                    scale=2,
                )
                draw_pill(
                    surface,
                    r2,
                    bg=PILL_GOLD_BG if can_upgrade else PILL_WARN_BG,
                    border=(
                        (*BAR_ACCENT, 240)
                        if self._hovered_cta == "buy_more"
                        else ((*COIN_GOLD, 210) if can_upgrade else (*WARN_RED, 170))
                    ),
                    radius=5,
                )
                UI.draw_text_with_outline(
                    surface,
                    UI.get_font(14),
                    self.loc.translate("armory.upgrade_btn", lv + 1, up_cost),
                    r2.centerx,
                    r2.centery,
                    COIN_GOLD if can_upgrade else WARN_RED,
                    center=True,
                    scale=2,
                )
            else:
                rect = pygame.Rect(card.left + 20, y, inner_w, cta_h)
                self._primary_rect = rect
                draw_pill(
                    surface,
                    rect,
                    bg=PILL_ACTIVE_BG,
                    border=(*BAR_ACCENT, 240) if self._hovered_cta == "primary" else (*READY_CYAN, 215),
                    radius=5,
                )
                UI.draw_text_with_outline(
                    surface,
                    UI.get_font(18),
                    self.loc.translate("armory.equip"),
                    rect.centerx,
                    rect.centery,
                    TEXT_PRIMARY,
                    center=True,
                    scale=2,
                )
        else:
            # Already focused: status pill on left (non-clickable!), separate Upgrade button on right
            if up_cost is not None:
                half_w = (inner_w - 10) // 2
                r1 = pygame.Rect(card.left + 20, y, half_w, cta_h)
                r2 = pygame.Rect(r1.right + 10, y, inner_w - half_w - 10, cta_h)
                self._buy_more_rect = r2
                draw_pill(surface, r1, bg=PILL_SUCCESS_BG, border=(*SUCCESS_GREEN, 200), radius=5)
                UI.draw_text_with_outline(
                    surface,
                    UI.get_font(16),
                    self.loc.translate("armory.equipped_badge"),
                    r1.centerx,
                    r1.centery,
                    SUCCESS_GREEN,
                    center=True,
                    scale=2,
                )
                draw_pill(
                    surface,
                    r2,
                    bg=PILL_GOLD_BG if can_upgrade else PILL_WARN_BG,
                    border=(
                        (*BAR_ACCENT, 240)
                        if self._hovered_cta == "buy_more"
                        else ((*COIN_GOLD, 210) if can_upgrade else (*WARN_RED, 170))
                    ),
                    radius=5,
                )
                UI.draw_text_with_outline(
                    surface,
                    UI.get_font(14),
                    self.loc.translate("armory.upgrade_btn", lv + 1, up_cost),
                    r2.centerx,
                    r2.centery,
                    COIN_GOLD if can_upgrade else WARN_RED,
                    center=True,
                    scale=2,
                )
            else:
                rect = pygame.Rect(card.left + 20, y, inner_w, cta_h)
                draw_pill(surface, rect, bg=PILL_SUCCESS_BG, border=(*SUCCESS_GREEN, 200), radius=5)
                badge_lbl = (
                    f"{self.loc.translate('armory.equipped_badge')}  (MAX)"
                    if lv >= MAX_UPGRADE_LEVEL
                    else self.loc.translate("armory.equipped_badge")
                )
                UI.draw_text_with_outline(
                    surface,
                    UI.get_font(18),
                    badge_lbl,
                    rect.centerx,
                    rect.centery,
                    SUCCESS_GREEN,
                    center=True,
                    scale=2,
                )

        # Inline toast feedback under CTA
        if self.message:
            toast_y = y + cta_h + 14
            UI.draw_text_with_outline(
                surface, UI.get_font(14), self.message, card.centerx, toast_y, self.message_color, center=True, scale=2
            )


# Backward-compatible aliases (Store and Accessories are now unified into ArmoryState)
StoreState = ArmoryState
AccessoriesState = ArmoryState
