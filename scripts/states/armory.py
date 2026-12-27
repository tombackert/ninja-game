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
    """Everything there is to buy, own and choose, in three tabs.

    Left stand the names: a price on what is for sale, the level of what can
    be upgraded, and one check mark on what is chosen (the favorite weapon and
    gear, the skin the ninja wears). Right is the selected item in action, a
    line on what it does, and the one or two things to do with it now:
    - for sale: ENTER buys and chooses it
    - owned: ENTER chooses it, U upgrades it
    - Start Pass: every ENTER buys one more
    Nothing happens on a click in the list but the selection, so no coin is
    ever spent by looking around.
    """

    living_backdrop = True
    gpu_native = True
    name = "ArmoryState"

    CATEGORIES = ("weapons", "gear", "skins")
    VISIBLE_ROWS = 8
    ROW_SPACING = 54
    SHAKE = 16
    BUTTON_H = 44
    # What a player reads where the item's own name says little: (category, item) -> strings.json
    LABELS = {
        ("weapons", "Default"): "armory.no_weapon",
        ("gear", "None"): "armory.no_gear",
        ("skins", "Default"): "armory.default_skin",
    }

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
        self._lines: dict = {}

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
        # What the last render drew to click on: "primary", "upgrade" or a category
        self._buttons: dict[str, pygame.Rect] = {}
        self._hovered: str | None = None
        self._pressed: str | None = None
        self._hovered_row: int | None = None
        self._pointed_row = 0  # the row a click started on

        self.back: BackButton = BackButton()
        self.request_back = False
        self.enter = False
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
        """All items of the category, plus the Start Pass in Gear."""
        names = list(self.cm.list_shown_skins() if category == "skins" else self._slots(category)[0])
        if category == "gear":
            names.append("Start Pass")
        return names

    def label(self, name: str) -> str:
        """What the player reads for an item of the open category."""
        key = self.LABELS.get((self.category, name))
        return self.loc.translate(key) if key else name

    def is_equippable(self, name: str, category: str | None = None) -> bool:
        return name in self._slots(category or self.category)[0]

    def owned(self, name: str) -> bool:
        return self.cm.get_amount(name) > 0

    def equipped(self, category: str | None = None) -> str:
        names, attr = self._slots(category or self.category)
        idx = getattr(self.settings, attr)
        return names[idx] if 0 <= idx < len(names) else names[0]

    def is_equipped(self, name: str, category: str | None = None) -> bool:
        return self.is_equippable(name, category) and self.owned(name) and name == self.equipped(category)

    def selected(self) -> str | None:
        index = self.item_widget.selected_index
        return self.items[index] if 0 <= index < len(self.items) else None

    def open_category(self, category: str) -> None:
        if category not in self.CATEGORIES:
            return
        self.category = category
        self.items = self.items_of(category)
        self.item_widget.set_options(self.items)
        # Start on what is chosen in this category
        eq = self.equipped(category)
        if eq in self.items:
            self.item_widget.select(self.items.index(eq))
        self._bar_y = None
        self._shake = 0
        self._hovered_row = None
        self.message = None

    def _step_category(self, step: int) -> None:
        idx = self.CATEGORIES.index(self.category)
        self.open_category(self.CATEGORIES[(idx + step) % len(self.CATEGORIES)])

    def say(self, text: str, seconds: float = 1.8, color: tuple[int, int, int] = (106, 236, 146)) -> None:
        self.message = text
        self.message_color = color
        self.message_timer = seconds

    def _equip(self, name: str) -> None:
        names, attr = self._slots(self.category)
        setattr(self.settings, attr, names.index(name))
        self.settings._dirty = True
        self.settings.flush()

    def _refuse(self) -> None:
        """Not enough coins."""
        self._coin_flash = 20
        self._shake = self.SHAKE

    def _buy(self, name: str) -> None:
        result = self.cm.buy_collectable(name)
        if result == "success":
            if self.is_equippable(name):
                self._equip(name)
            bought = "armory.joined" if self.category == "skins" else "armory.bought"
            self.say(self.loc.translate(bought, self.label(name)))
        elif result == "not enough coins":
            self._refuse()  # how many are missing stands over the button

    def _upgrade(self, name: str) -> None:
        from scripts.menu_theme import WARN_RED

        cost = self.cm.upgrade_price(name)
        result = self.cm.upgrade_item(name)
        if result == "success":
            self.say(self.loc.translate("armory.upgraded", self.label(name), self.cm.get_level(name)))
        elif result == "not enough coins" and cost is not None:
            self._refuse()
            self.say(self.loc.translate("armory.to_go", f"{cost - self.cm.coins:,}"), color=WARN_RED)

    def activate(self, name: str) -> None:
        """ENTER: buy it, or choose it. An upgrade has its own button, so a second ENTER never spends coins."""
        if not self.is_equippable(name) or not self.owned(name):
            self._buy(name)
        elif not self.is_equipped(name):
            self._equip(name)

    # State hooks ---------------------------------------------------
    def pointer_widgets(self):
        return (self.item_widget,)

    def pointer_select(self, widget: ScrollableListWidget, index: int) -> None:
        """Pointing at a row does not select it yet: on its way to the buttons
        the pointer crosses other rows, and the item must not change under it."""
        self._pointed_row = index

    def pointer_activate(self, widget: ScrollableListWidget, button: int) -> None:
        """A click in the list only selects; what costs coins has its button on the right."""
        widget.select(self._pointed_row)

    def _button_at(self, pos) -> str | None:
        return next((what for what, rect in self._buttons.items() if rect.collidepoint(pos)), None)

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        for e in events:
            if e.type == pygame.KEYDOWN and e.key == pygame.K_u:
                self._upgrade_requested = True
            elif e.type == pygame.MOUSEMOTION and not getattr(e, "touch", False):
                self._hovered = self._button_at(e.pos)
                self._hovered_row = self.item_widget.index_at(e.pos)
            elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                self._pressed = self._button_at(e.pos)
            elif e.type == pygame.MOUSEBUTTONUP and e.button == 1:
                pressed, self._pressed = self._pressed, None
                if pressed is None or pressed != self._button_at(e.pos):
                    continue
                if pressed in self.CATEGORIES:
                    ui_sound("menu_move")
                    self.open_category(pressed)
                    return
                ui_sound("menu_select")
                if pressed == "upgrade":
                    self._upgrade_requested = True
                else:
                    self.enter = True

    def handle_actions(self, actions: Sequence[str]) -> None:
        if actions:
            self._hovered_row = None  # the keys took over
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
        enter, self.enter = self.enter, False
        upgrade, self._upgrade_requested = self._upgrade_requested, False
        name = self.selected()
        if name is not None:
            if enter:
                self.activate(name)
            if upgrade:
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
    def _icon(self, name: str) -> pygame.Surface:
        """The picture beside an item's name: the skin, the weapon, or the ninja itself with neither."""
        from scripts.collectableManager import ITEM_ICONS
        from scripts.item_fx import image
        from scripts.skin_preview import _load_frames

        fine = bool(self.settings.hd_graphics)
        skin = name if self.category == "skins" else (self.equipped("skins") if name in ("Default", "None") else None)
        key = (skin or name, fine)
        if key not in self._icons:
            img = _load_frames(self.cm.SKIN_INFO[skin].path, "idle")[0] if skin else image(ITEM_ICONS[name])
            self._icons[key] = self._enlarged(img, fine)
        return self._icons[key]

    @staticmethod
    def _enlarged(img: pygame.Surface, fine: bool) -> pygame.Surface:
        return hd.twin(img) if fine else pygame.transform.scale_by(img, hd.DENSITY)

    def _wrapped(self, font: pygame.font.Font, text: str, width: int) -> list[str]:
        """`text` in as few lines as fit into `width`, all about as long: no last word on its own."""
        from scripts.skin_preview import wrap_text

        key = (text, font.get_height(), width)
        if key not in self._lines:
            lines = wrap_text(font, text, width)
            for narrower in range(width, width // 2, -12):
                if len(tighter := wrap_text(font, text, narrower)) > len(lines):
                    break
                lines = tighter
            self._lines[key] = lines
        return self._lines[key]

    def _draw_level(self, surface: pygame.Surface, center: tuple[int, int], level: int, pip: tuple[int, int]) -> None:
        """The upgrade level as filled pips."""
        from scripts.collectableManager import MAX_UPGRADE_LEVEL
        from scripts.menu_theme import COIN_GOLD, READY_CYAN

        w, h = pip
        gap = max(3, w // 4)
        x = center[0] - (MAX_UPGRADE_LEVEL * (w + gap) - gap) // 2
        full = COIN_GOLD if level >= MAX_UPGRADE_LEVEL else READY_CYAN
        for i in range(MAX_UPGRADE_LEVEL):
            rect = pygame.Rect(x + i * (w + gap), center[1] - h // 2, w, h)
            gpu_renderer.draw_rect(surface, full if i < level else (58, 72, 96), rect, border_radius=1)

    def _draw_price(self, surface: pygame.Surface, size: int, price: int, left: int, y: int, color) -> None:
        from scripts.menu_theme import pixel_coin_icon

        coin = pixel_coin_icon(size)
        if coin is not None:
            surface.blit(coin, coin.get_rect(midleft=(left, y)))
            left += coin.get_width() + size // 3
        font = self._ui.get_font(size)
        self._ui.draw_text_with_outline(
            surface, font, f"{price:,}", left, y - font.get_height() // 2 - 1, color, scale=2 if size > 14 else 1
        )

    def _price_width(self, size: int, price: int) -> int:
        from scripts.menu_theme import pixel_coin_icon

        coin = pixel_coin_icon(size)
        return self._ui.get_font(size).size(f"{price:,}")[0] + (coin.get_width() + size // 3 if coin is not None else 0)

    def _draw_button(
        self, surface: pygame.Surface, what: str, rect: pygame.Rect, prompt: str, text: str, price: int | None = None
    ) -> None:
        """A button: the key that presses it, what it does and what that costs. Quiet if the coins do not suffice."""
        from scripts.input_devices import DEVICES
        from scripts.menu_theme import (
            BAR_ACCENT,
            COIN_GOLD,
            PILL_ACTIVE_BG,
            PILL_BG,
            READY_CYAN,
            TEXT_MUTED,
            TEXT_PRIMARY,
            draw_pill,
        )

        self._buttons[what] = rect
        ready = price is None or self.cm.coins >= price
        bg = PILL_ACTIVE_BG if ready else PILL_BG
        rim = (*BAR_ACCENT, 240) if self._hovered == what else ((*READY_CYAN, 200) if ready else (*TEXT_MUTED, 90))
        draw_pill(surface, rect, bg=bg, border=rim, radius=5)

        UI = self._ui
        font, key_font = UI.get_font(16), UI.get_font(12)
        key = "" if DEVICES.touch else self.loc.translate(prompt)
        gap = 14
        widths = [key_font.size(key)[0] if key else 0, font.size(text)[0], self._price_width(16, price) if price else 0]
        x = rect.centerx - (sum(widths) + gap * (sum(map(bool, widths)) - 1)) // 2
        if key:
            UI.draw_text_with_outline(
                surface,
                key_font,
                key,
                x,
                rect.centery - key_font.get_height() // 2,
                READY_CYAN if ready else TEXT_MUTED,
                scale=1,
            )
            x += widths[0] + gap
        color = TEXT_PRIMARY if ready else TEXT_MUTED
        UI.draw_text_with_outline(surface, font, text, x, rect.centery - font.get_height() // 2 - 1, color, scale=2)
        if price:
            self._draw_price(surface, 16, price, x + widths[1] + gap, rect.centery, COIN_GOLD if ready else TEXT_MUTED)

    def render(self, surface: pygame.Surface) -> None:
        from scripts.menu_theme import BAR_ACCENT, PILL_ACTIVE_BG, TEXT_MUTED, TEXT_PRIMARY, draw_coin_pill, draw_pill

        UI = self._ui
        W, H = surface.get_size()
        UI.render_menu_bg(surface, self.display, self.bg)
        self._buttons = {}

        pad_x = max(16, min(28, W // 40))
        UI.draw_text_with_outline(
            surface, UI.get_font(34), self.loc.translate("armory.title"), pad_x, 18, TEXT_PRIMARY, scale=3
        )
        draw_coin_pill(surface, self.cm.coins, W - pad_x, 18, align="right", highlight=self._coin_flash > 0)

        # Tabs: only the open one is a shape
        tab_font = UI.get_font(16)
        tab_w = max(120, min(170, (W - pad_x * 2) // 5))
        tab = pygame.Rect(pad_x, 68, tab_w, 34)
        for cat in self.CATEGORIES:
            active = cat == self.category
            if active:
                draw_pill(surface, tab, bg=PILL_ACTIVE_BG, border=(*BAR_ACCENT, 240), radius=4)
            color = TEXT_PRIMARY if active or self._hovered == cat else TEXT_MUTED
            UI.draw_text_with_outline(
                surface, tab_font, self.loc.translate(f"armory.{cat}"), *tab.center, color, center=True, scale=2
            )
            self._buttons[cat] = tab
            tab = tab.move(tab_w + 10, 0)

        body = pygame.Rect(pad_x, 116, W - pad_x * 2, max(120, H - 56 - 116))
        col_gap = 18
        left_w = max(250, min(560, round((body.w - col_gap) * 0.45)))
        self._render_list(surface, pygame.Rect(body.left, body.top, left_w, body.h))
        left = body.left + left_w + col_gap
        name = self.selected()
        if name is not None:
            self._render_detail(surface, pygame.Rect(left, body.top, body.right - left, body.h), name)

        self.back.render(surface)
        hint = self.loc.translate("armory.hint")
        font = UI.get_font(14)
        UI.draw_text_with_outline(surface, font, hint, W - pad_x - font.size(hint)[0], H - 36, TEXT_MUTED, scale=2)

    def _render_list(self, surface: pygame.Surface, card: pygame.Rect) -> None:
        """The items of the open tab, and where the selected one turns up in a level."""
        from scripts.item_blocks import POOL_GEAR, POOL_WEAPONS
        from scripts.menu_theme import (
            COIN_GOLD,
            READY_CYAN,
            TEXT_MUTED,
            TEXT_PRIMARY,
            draw_card,
            draw_selection_bar,
            glide,
            pixel_check_icon,
            truncate_text,
        )

        UI = self._ui
        draw_card(surface, card)
        widget = self.item_widget
        top = card.top + 28
        widget.visible_rows = max(1, min(self.VISIBLE_ROWS, (card.h - 56) // self.ROW_SPACING))
        widget._ensure_visible()

        def row_rect(local: int) -> pygame.Rect:
            return pygame.Rect(card.left + 14, top + local * self.ROW_SPACING, card.w - 28, self.ROW_SPACING)

        local_sel = widget.visible_selected_local_index()
        if 0 <= local_sel < widget.visible_rows and self.items:
            self._bar_y = glide(self._bar_y, row_rect(local_sel).centery)
            bar = row_rect(0).inflate(0, -6)
            bar.centery = round(self._bar_y)
            draw_selection_bar(surface, bar)

        font = UI.get_font(widget.font_size)
        amount_font = UI.get_font(15)
        widget.clear_hit_rects()
        for i, name in enumerate(widget.visible_options()):
            idx = widget._scroll_offset + i
            row = row_rect(i)
            y = row.centery
            owned = self.owned(name)
            selected = idx == widget.selected_index
            widget.record_row(idx, row, pad_x=0)
            if idx == self._hovered_row and not selected:
                draw_selection_bar(surface, row.inflate(0, -6), alpha=24, edge_w=0)

            icon = self._icon(name)
            bob = -2 if selected and int(self.preview.ticks // 15) % 2 else 0
            surface.blit(icon, icon.get_rect(center=(row.left + 42, y + bob)))

            # One thing on the right: the price, the level, or how many there are
            right = row.right - 14
            price = self.cm.ITEMS.get(name, 0)
            level = self.cm.get_level(name)
            if not self.is_equippable(name) and owned:
                amount = f"x{self.cm.get_amount(name)}"
                right -= amount_font.size(amount)[0]
                UI.draw_text_with_outline(
                    surface, amount_font, amount, right, y - amount_font.get_height() // 2, TEXT_PRIMARY, scale=1
                )
            elif not owned:
                right -= self._price_width(15, price)
                self._draw_price(surface, 15, price, right, y, COIN_GOLD if self.cm.coins >= price else TEXT_MUTED)
            elif level > 0:
                right -= 45
                self._draw_level(surface, (right + 22, y), level, (12, 6))
            if self.is_equipped(name):
                check = pixel_check_icon(READY_CYAN, 2)
                right = (right if level > 0 else right + 14) - 14 - check.get_width()
                surface.blit(check, check.get_rect(midleft=(right, y)))

            x = row.left + 80
            if selected:
                color = UI.SELECTOR_COLOR
            else:
                color = TEXT_PRIMARY if owned else TEXT_MUTED
            text = truncate_text(font, self.label(name), max(60, right - 12 - x))
            UI.draw_text_with_outline(surface, font, text, x, y - font.get_height() // 2, color, scale=2)

        more_font = UI.get_font(12)
        last = widget._scroll_offset + widget.visible_rows
        for more, text, y in (
            (widget._scroll_offset > 0, "^ more", top - 11),
            (last < len(self.items), "v more", row_rect(widget.visible_rows).top + 11),
        ):
            if more:
                UI.draw_text_with_outline(surface, more_font, text, card.centerx, y, TEXT_MUTED, center=True, scale=1)

        from_blocks = (*POOL_WEAPONS, *POOL_GEAR, "Default", "None")
        if (
            self.category != "skins"
            and self.selected() in from_blocks
            and card.bottom - row_rect(len(self.items)).top >= 84
        ):
            self._render_block_note(surface, pygame.Rect(card.left + 14, card.bottom - 84, card.w - 28, 64))

    def _render_block_note(self, surface: pygame.Surface, rect: pygame.Rect) -> None:
        """A ? block, and that weapons and gear come out of it."""
        from scripts.item_fx import image
        from scripts.menu_theme import TEXT_MUTED

        fine = bool(self.settings.hd_graphics)
        key = ("? block", fine)
        if key not in self._icons:
            self._icons[key] = self._enlarged(image("tiles/item_block/0.png"), fine)
        block = self._icons[key]
        surface.blit(block, block.get_rect(center=(rect.left + 42, rect.centery)))
        font = self._ui.get_font(13)
        lines = self._wrapped(font, self.loc.translate("armory.blocks"), rect.w - 94)
        y = rect.centery - len(lines) * 10
        for line in lines:
            self._ui.draw_text_with_outline(surface, font, line, rect.left + 80, y, TEXT_MUTED, scale=1)
            y += 20

    def _describe(self, name: str) -> tuple[str, str]:
        """(small line under the name, what it does or who it is)"""
        from scripts.collectableManager import ITEM_DESCRIPTIONS

        skin = self.cm.SKIN_INFO.get(name) if self.category == "skins" else None
        if skin is not None:
            epithet = skin.title.partition(" (")[2].rstrip(")")
            return ("" if name == "Default" else epithet), skin.description
        if name == "Start Pass":
            # As Game._apply_start_pass: the charm is worn anyway
            taken = [self.equipped("weapons"), self.equipped("gear")]
            taken = [n for n in taken if n not in ("Default", "None", "Lucky Charm") and self.owned(n)]
            if taken:
                return "", self.loc.translate("armory.pass_brings", self.loc.translate("armory.and").join(taken))
        return "", ITEM_DESCRIPTIONS.get(name, "")

    def _render_detail(self, surface: pygame.Surface, card: pygame.Rect, name: str) -> None:
        """The selected item in action, what it does, and what to do with it."""
        from scripts.collectableManager import UPGRADE_PERKS
        from scripts.item_showcase import scene_for
        from scripts.menu_theme import (
            READY_CYAN,
            TEXT_MUTED,
            TEXT_PRIMARY,
            WARN_RED,
            draw_card,
            draw_media_frame,
            pixel_check_icon,
        )
        from scripts.skin_preview import STAGE

        UI = self._ui
        draw_card(surface, card)

        def line(text: str, size: int, y: int, color) -> None:
            font = UI.get_font(size)
            UI.draw_text_with_outline(
                surface, font, text, card.centerx, y, color, center=True, scale=2 if size > 14 else 1
            )

        # The stage
        scale = max(1, min((card.w - 48) // STAGE[0], round(card.h * 0.52) // STAGE[1]))
        stage = pygame.Rect(0, card.top + 24, STAGE[0] * scale, STAGE[1] * scale)
        stage.centerx = card.centerx
        draw_media_frame(surface, stage)
        skin = self.cm.SKIN_INFO.get(name) if self.category == "skins" else None
        if skin is not None:
            self.preview.set_skin(skin.path)
            self._scene = None
        else:
            self.preview.set_skin(self.cm.SKIN_PATHS[self.settings.selected_skin], showcase=False)
            if self._scene is None or self._scene.name != name:
                self._scene = scene_for(name)
                self.preview.ticks = 0.0
        self.preview.render_stage(surface, stage, scene=self._scene)

        # Its name and one or two lines about it
        y = stage.bottom + 32
        line(self.label(name), 24, y, TEXT_PRIMARY)
        y += 28
        epithet, text = self._describe(name)
        if epithet:
            line(epithet, 14, y, TEXT_MUTED)
            y += 24
        for row in self._wrapped(UI.get_font(14), text, card.w - 56):
            line(row, 14, y, TEXT_MUTED)
            y += 20

        # What to do with it
        buttons = pygame.Rect(card.left + 24, card.bottom - 24 - self.BUTTON_H, card.w - 48, self.BUTTON_H)
        if self._shake:
            buttons.x += round(math.sin(self._shake * 1.9) * 6 * self._shake / self.SHAKE)
        owned = self.owned(name)
        price = self.cm.ITEMS.get(name, 0)
        level = self.cm.get_level(name)
        upgrade = self.cm.upgrade_price(name)
        note_y = buttons.top - 22  # the line right above the buttons
        if not self.is_equippable(name) or not owned:
            self._draw_button(surface, "primary", buttons, "armory.key", self.loc.translate("armory.buy"), price)
            if self.cm.coins < price:
                color = WARN_RED if self._coin_flash else TEXT_MUTED
                line(self.loc.translate("armory.to_go", f"{price - self.cm.coins:,}"), 13, note_y, color)
            elif not self.is_equippable(name):
                line(self.loc.translate("armory.in_stock", self.cm.get_amount(name)), 13, note_y, TEXT_MUTED)
        else:
            choose = buttons.copy()
            if upgrade is not None:
                choose.w = round((buttons.w - 12) * 0.54)
                right = pygame.Rect(choose.right + 12, choose.y, buttons.right - choose.right - 12, choose.h)
                self._draw_button(
                    surface, "upgrade", right, "armory.upgrade_key", self.loc.translate("armory.upgrade"), upgrade
                )
            kind = "skin" if self.category == "skins" else "item"
            if self.is_equipped(name):
                # Not a button: it is so already
                text = self.loc.translate(f"armory.chosen_{kind}")
                font = UI.get_font(16)
                check = pixel_check_icon(READY_CYAN, 2)
                x = choose.centerx - (check.get_width() + 12 + font.size(text)[0]) // 2
                surface.blit(check, check.get_rect(midleft=(x, choose.centery)))
                UI.draw_text_with_outline(
                    surface,
                    font,
                    text,
                    x + check.get_width() + 12,
                    choose.centery - font.get_height() // 2 - 1,
                    READY_CYAN,
                    scale=2,
                )
            else:
                self._draw_button(surface, "primary", choose, "armory.key", self.loc.translate(f"armory.choose_{kind}"))
            if level > 0:
                perks = UPGRADE_PERKS[name]
                if upgrade is not None:
                    line(self.loc.translate("armory.next_level", perks[level]), 13, note_y, TEXT_MUTED)
                line(perks[level - 1], 14, note_y - 22, TEXT_PRIMARY)
                self._draw_level(surface, (card.centerx, note_y - 40), level, (24, 6))

        # What just happened, over the lower edge of the stage
        if self.message:
            self._draw_message(surface, (stage.centerx, stage.bottom - 24))

    def _draw_message(self, surface: pygame.Surface, center: tuple[int, int]) -> None:
        from scripts.menu_theme import PANEL_BG_DEEP, draw_pill

        font = self._ui.get_font(15)
        assert self.message is not None
        rect = pygame.Rect(0, 0, font.size(self.message)[0] + 32, 32)
        rect.center = center
        draw_pill(surface, rect, bg=PANEL_BG_DEEP, border=(*self.message_color, 200), radius=4)
        self._ui.draw_text_with_outline(
            surface, font, self.message, *rect.center, self.message_color, center=True, scale=1
        )


# Backward-compatible aliases (Store and Accessories are now unified into ArmoryState)
StoreState = ArmoryState
AccessoriesState = ArmoryState
