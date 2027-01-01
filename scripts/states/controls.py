"""Options -> Controls: what the keys and controller buttons do, and changing it.

Two pages, keyboard & mouse and controller, share one layout: the actions with their
slots on the left, the ninja showing the selected action on the right. Enter (or
a click) on a slot asks for the new key; the next press is bound. A key another
action already uses asks first and then swaps the two (scripts/bindings.py).

There is always a way out: the menus' own keys cannot be changed, Escape and
Start always pause, and both cancel while a key is asked for.

The controller page is about the controller used last (scripts/input_devices.py)
and follows it when one is plugged in or removed. Buttons are saved per family.
"""

from __future__ import annotations

import math
from typing import List, Optional, Sequence, Tuple

import pygame

from scripts import bindings, input_glyphs, web_runtime
from scripts.audio_service import ui_sound
from scripts.input_devices import (
    DEVICES,
    FAMILY_NAMES,
    PAD_BUTTON,
    Pad,
    input_label,
    menu_buttons,
)
from scripts.menu_theme import (
    ACCENT,
    ACCENT_RIM,
    AMBER,
    BAR_ACCENT,
    PANEL_BG_DEEP,
    PILL_ACTIVE_BG,
    PILL_BG,
    PILL_SUCCESS_BG,
    PILL_WARN_BG,
    READY_CYAN,
    SUCCESS_GREEN,
    TEXT_LOCKED,
    TEXT_MUTED,
    TEXT_PRIMARY,
    WARN_RED,
    draw_card,
    draw_divider,
    draw_media_frame,
    draw_pill,
    draw_selection_bar,
    glide,
    pixel_lock_icon,
    pixel_status_dot,
    truncate_text,
)
from scripts.states.base import State
from scripts.ui_widgets import BackButton, ScrollableListWidget

KEYS, PAD = "keys", "pad"
RESET = "reset"
MOVE = "move"  # the controller's stick and D-pad: shown, not changeable
GROUPS = (
    ("movement", ("left", "right", MOVE, "jump", "roll", "dash")),
    ("combat", ("shoot", "block", "star")),
    ("game", ("checkpoint", "restart", "bubble", "pause_toggle")),
)
# A cell of the slot grid as one number, for the pointer: row * CELLS + slot
CELLS = 8
MESSAGE_TIME = 2.6
# Seconds a new question ignores clicks: the second of a double click is no answer
CLICK_GUARD = 0.3


class ControlsState(State):
    gpu_native = True
    living_backdrop = True
    name = "ControlsState"

    ROW_H = 32
    GROUP_H = 26
    SLOT_H = 28

    def __init__(self) -> None:
        from scripts.collectableManager import CollectableManager
        from scripts.displayManager import DisplayManager
        from scripts.localization import LocalizationService
        from scripts.settings import settings
        from scripts.skin_preview import SkinPreview
        from scripts.ui import UI

        self._ui = UI
        self.loc = LocalizationService.get()
        self.settings = settings
        self.dm = DisplayManager()
        self.display = pygame.Surface((self.dm.BASE_W, self.dm.BASE_H), pygame.SRCALPHA)
        self.bg = pygame.image.load("data/images/background-big.png")
        self.preview = SkinPreview()
        self.preview.set_skin(CollectableManager.SKIN_PATHS[settings.selected_skin], showcase=False)
        self.back: BackButton = BackButton()
        self.request_back = False

        self.page = PAD if DEVICES.active is not None and not DEVICES.touch else KEYS
        self.row = 0
        self.slot = 0
        self._pads = DEVICES.names()

        # What is open on top of the page: None, "listen", "clash" or "reset"
        self.dialog: Optional[str] = None
        self.choice = 0  # its selected button
        self.pending: Optional[bindings.Input] = None  # the input a clash is about
        self._armed = False  # the press that opened "listen" is over
        self._asked_at = 0.0  # when it opened
        self._cancel_rect: Optional[pygame.Rect] = None  # its prompts, which the mouse can click
        self._clear_rect: Optional[pygame.Rect] = None
        self.notice = ""  # why the last press could not be bound

        self.message = ""
        self.message_color = SUCCESS_GREEN
        self._message_left = 0.0
        self._time = 0.0
        self._bar_y: Optional[float] = None

        self.grid = ScrollableListWidget([])
        self.tabs = ScrollableListWidget([KEYS, PAD])
        self.buttons = ScrollableListWidget([])
        self._hovered_tab: Optional[int] = None
        self._scaled: dict = {}
        self._veil: Optional[pygame.Surface] = None

    # --- what the page shows ------------------------------------------------

    @property
    def pad(self) -> Optional[Pad]:
        return DEVICES.shown

    @property
    def family(self) -> str:
        pad = self.pad
        return pad.family if self.page == PAD and pad is not None else "generic"

    @property
    def empty(self) -> bool:
        """The controller page without a controller."""
        return self.page == PAD and self.pad is None

    @property
    def table(self) -> bindings.Table:
        if self.page == PAD:
            return self.settings.pad_table(self.family)
        keys = self.settings.key_bindings["GameState"]
        return {action: keys.get(action, []) for action in bindings.ACTIONS}

    @property
    def defaults(self) -> bindings.Table:
        return bindings.DEFAULT_PADS[self.family] if self.page == PAD else bindings.DEFAULT_KEYS

    def _shows(self, action: str) -> bool:
        return action not in ("left", "right") if self.page == PAD else action != MOVE

    @property
    def rows(self) -> List[str]:
        """The actions on the page, then the reset."""
        return [a for _, actions in GROUPS for a in actions if self._shows(a)] + [RESET]

    @property
    def action(self) -> str:
        return self.rows[self.row]

    @property
    def slots(self) -> int:
        return bindings.PAD_SLOTS if self.page == PAD else bindings.KEY_SLOTS

    def inputs(self, action: str) -> List[bindings.Input]:
        return self.table.get(action, [])

    def text(self, key: str, *args) -> str:
        return self.loc.translate(f"controls.{key}", *args)

    def label(self, inp: bindings.Input) -> str:
        return input_label(inp, self.family)

    def say(self, text: str, color=SUCCESS_GREEN) -> None:
        self.message, self.message_color, self._message_left = text, color, MESSAGE_TIME

    # --- input --------------------------------------------------------------

    @property
    def accepts_input(self) -> bool:
        """While a key is asked for, keys and clicks are answers and do nothing in the menu."""
        return self.dialog != "listen"

    def handle_actions(self, actions: Sequence[str]) -> None:
        for action in actions:
            if self.dialog == "listen":
                return
            if self.dialog is not None:
                self._dialog_action(action)
            elif action in ("menu_back", "menu_quit"):
                self.request_back = True
            elif action == "accessories_switch":
                ui_sound("menu_move")
                self.open_page(KEYS if self.page == PAD else PAD)
            elif self.empty:
                continue
            elif action in ("menu_up", "menu_down"):
                self.row = (self.row + (1 if action == "menu_down" else -1)) % len(self.rows)
                self._clamp()
            elif action in ("options_left", "options_right") and self.action not in (RESET, MOVE):
                ui_sound("menu_move")
                self.slot = (self.slot + (1 if action == "options_right" else -1)) % self.slots
            elif action == "menu_select":
                self.activate()

    def _dialog_action(self, action: str) -> None:
        if action in ("options_left", "options_right", "menu_up", "menu_down", "accessories_switch"):
            self.choice = 1 - self.choice
        elif action in ("menu_back", "menu_quit"):
            self.dialog = None
        elif action == "menu_select":
            self._choose()

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        for e in events:
            if self.dialog == "listen":
                if self._armed:
                    self._listen(e)
            elif e.type == pygame.KEYDOWN and e.key == pygame.K_DELETE and self.dialog is None and not self.empty:
                self.clear_slot()
            elif e.type == pygame.MOUSEMOTION:
                self._hovered_tab = self.tabs.index_at(e.pos)

    def open_page(self, page: str) -> None:
        if page != self.page:
            action = self.action
            self.page = page
            self.slot = 0
            self.row = self.rows.index(action) if action in self.rows else 0
            self._bar_y = None

    def _clamp(self) -> None:
        self.row = min(self.row, len(self.rows) - 1)
        self.slot = 0 if self.action in (RESET, MOVE) else min(self.slot, self.slots - 1)

    def activate(self) -> None:
        """Enter or a click on the selected cell."""
        if self.action == RESET:
            if self.table == self.defaults:
                self.say(self.text("was_default"), READY_CYAN)
            else:
                self.dialog, self.choice = "reset", 1
        elif not self._is_locked():
            self.dialog, self.notice, self._armed = "listen", "", False
            self._asked_at = self._time
            self._cancel_rect = self._clear_rect = None
            DEVICES.capturing = True

    def _is_locked(self) -> bool:
        """Whether the selected slot is fixed; says so."""
        if self.action == MOVE:
            self.say(self.text("locked", self.text(MOVE)), AMBER)
            return True
        inputs = self.inputs(self.action)
        if self.slot < len(inputs) and inputs[self.slot] in bindings.LOCKED:
            self.say(self.text("locked", self.label(inputs[self.slot])), AMBER)
            return True
        return False

    def clear_slot(self) -> None:
        inputs = self.inputs(self.action)
        if self.action == RESET or self._is_locked() or self.slot >= len(inputs):
            return
        ui_sound("menu_back")
        gone = self.label(inputs[self.slot])
        self._save(bindings.clear(self.table, self.action, self.slot))
        self.say(self.text("cleared", gone), READY_CYAN)

    # --- asking for a key ---------------------------------------------------

    def _stop_listening(self) -> None:
        self.dialog = None
        DEVICES.capturing = False

    def _listen(self, e: pygame.event.Event) -> None:
        if e.type == pygame.MOUSEBUTTONDOWN:
            self._listen_mouse(e)
        elif e.type == PAD_BUTTON and e.button == "start":
            ui_sound("menu_back")
            self._stop_listening()
        elif e.type == pygame.KEYDOWN:
            if e.key == pygame.K_ESCAPE:
                ui_sound("menu_back")
                self._stop_listening()
            elif e.key in (pygame.K_BACKSPACE, pygame.K_DELETE):
                self._stop_listening()
                self.clear_slot()
            elif self.page == KEYS:
                self._pressed(e.key)
        elif e.type == PAD_BUTTON and self.page == PAD and e.family == self.family:
            self._pressed(e.button)

    def _listen_mouse(self, e: pygame.event.Event) -> None:
        if self._clear_rect is not None and self._clear_rect.collidepoint(e.pos):
            self._stop_listening()
            self.clear_slot()
        elif (
            self.page == PAD
            or getattr(e, "touch", False)  # a finger is no mouse button
            or (self._cancel_rect is not None and self._cancel_rect.collidepoint(e.pos))
        ):
            ui_sound("menu_back")
            self._stop_listening()
        elif e.button in bindings.MOUSE and self._time - self._asked_at >= CLICK_GUARD:
            self._pressed(bindings.MOUSE[e.button])

    def _pressed(self, inp: bindings.Input) -> None:
        if bindings.is_reserved(inp):
            ui_sound("menu_back")
            browser = inp in bindings.BROWSER_KEYS and inp not in bindings.RESERVED_KEYS
            self.notice = self.text("reserved_web" if browser else "reserved", self.label(inp))
            return
        self._stop_listening()
        if bindings.clashes(self.table, self.action, self.slot, inp):
            ui_sound("menu_move")
            self.dialog, self.choice, self.pending = "clash", 0, inp
        else:
            self._bind(inp)

    def _bind(self, inp: bindings.Input) -> None:
        ui_sound("menu_select")
        action = self.action
        self._save(bindings.assign(self.table, action, self.slot, inp))
        self.slot = self.inputs(action).index(inp)
        self.say(self.text("saved", self.text(action), self.label(inp)))

    def _save(self, table: bindings.Table) -> None:
        if self.page == PAD:
            self.settings.bind_pad(self.family, table)
        else:
            self.settings.bind_keys(table)

    def _choose(self) -> None:
        """The selected button of the open dialog."""
        dialog, self.dialog = self.dialog, None
        if self.choice != 0:
            return
        if dialog == "clash" and self.pending is not None:
            self._bind(self.pending)
        elif dialog == "reset":
            self._save(self.defaults)
            self.say(self.text("reset_done"))

    # --- mouse --------------------------------------------------------------

    def pointer_widgets(self):
        return (self.buttons,) if self.dialog is not None else (self.grid, self.tabs)

    def pointer_select(self, widget: ScrollableListWidget, index: int) -> None:
        if widget is self.buttons:
            self.choice = index
        elif widget is self.tabs:
            self._hovered_tab = index
        elif widget is self.grid:
            self.row, slot = divmod(index, CELLS)
            self.slot = slot
            self._clamp()

    def pointer_activate(self, widget: ScrollableListWidget, button: int) -> None:
        if widget is self.buttons:
            if button == 1:
                self._choose()
        elif widget is self.tabs:
            if self._hovered_tab is not None:
                self.open_page((KEYS, PAD)[self._hovered_tab])
        elif button == 1:
            self.activate()
        else:
            self.clear_slot()

    def pointer_scroll(self, widget: ScrollableListWidget, steps: int) -> None:
        if self.dialog is None and not self.empty:
            self.row = max(0, min(len(self.rows) - 1, self.row + steps))
            self._clamp()

    # --- time ---------------------------------------------------------------

    def on_exit(self, next_state: "State | None") -> None:
        DEVICES.capturing = False

    def update(self, dt: float) -> None:
        self._time += dt
        self.preview.update(dt)
        if self.dialog == "listen":
            self._armed = True
        if self._message_left > 0:
            self._message_left -= dt
            if self._message_left <= 0:
                self.message = ""
        self._follow_pads()

    def _follow_pads(self) -> None:
        """Say who came and went; a dialog about a controller that is gone closes."""
        names = DEVICES.names()
        if names == self._pads:
            return
        before, self._pads = list(self._pads), names
        for name in names:
            if name in before:
                before.remove(name)
            else:
                self.say(self.text("connected"))
        if before:
            self.say(self.text("disconnected"), AMBER)
        if self.page == PAD:
            if self.dialog is not None:
                self._stop_listening()
            self._clamp()

    # --- drawing ------------------------------------------------------------

    def _glyph(self, glyph: input_glyphs.Glyph, height: int = 16, scale: int = 2) -> pygame.Surface:
        key = (glyph, height, scale)
        surf = self._scaled.get(key)
        if surf is None:
            surf = self._scaled[key] = pygame.transform.scale_by(input_glyphs.draw(glyph, height), scale)
        return surf

    def _write(self, surface, size: int, text: str, x: int, y: int, color, *, align: str = "left", scale: int = 2):
        """Outlined text, `y` its vertical middle."""
        font = self._ui.get_font(size)
        w, h = font.size(text)
        left = {"left": x, "center": x - w // 2, "right": x - w}[align]
        pad = scale + 1  # the outline's margin in the cached text
        self._ui.draw_text_with_outline(surface, font, text, left - pad, y - h // 2 - pad, color, scale=scale)
        return left + w

    def render(self, surface: pygame.Surface) -> None:
        UI = self._ui
        W, H = surface.get_size()
        UI.render_menu_bg(surface, self.display, self.bg)
        for widget in (self.grid, self.tabs, self.buttons):
            widget.clear_hit_rects()

        pad_x = max(16, min(28, W // 40))
        self._write(surface, 34, self.text("title"), pad_x + 2, 38, TEXT_PRIMARY, scale=3)
        self._render_tabs(surface, pad_x, W)

        body = pygame.Rect(pad_x, 116, W - 2 * pad_x, max(200, H - 56 - 116))
        if self.empty:
            self._render_empty(surface, body)
        else:
            right_w = max(250, min(424, round(body.w * 0.35)))
            left = pygame.Rect(body.x, body.y, body.w - right_w - 18, body.h)
            self._render_actions(surface, left)
            self._render_detail(surface, pygame.Rect(left.right + 18, body.y, right_w, body.h))

        self.back.render(surface)
        if self.dialog is None:
            self._render_footer(surface, W - pad_x, H - 29)
        else:
            self._render_dialog(surface)

    def _render_tabs(self, surface: pygame.Surface, x: int, W: int) -> None:
        tab_w = max(120, min(250, W // 5))
        for i, page in enumerate((KEYS, PAD)):
            rect = pygame.Rect(x + i * (tab_w + 10), 68, tab_w, 34)
            active, hovered = page == self.page, i == self._hovered_tab
            draw_pill(
                surface,
                rect,
                bg=PILL_ACTIVE_BG if active else (PILL_BG if hovered else PANEL_BG_DEEP),
                border=(*BAR_ACCENT, 240) if active else ((*READY_CYAN, 200) if hovered else ACCENT_RIM),
            )
            color = TEXT_PRIMARY if active or hovered else TEXT_MUTED
            self._write(surface, 14, self.text(f"tab_{page}"), rect.centerx, rect.centery, color, align="center")
            self.tabs.hit_rects.append((i, rect))

        # The controller in use, on both pages
        pad = self.pad
        left = x + 2 * (tab_w + 10)
        rect = pygame.Rect(0, 68, min(500, W - x - left), 34)
        rect.right = W - x
        draw_pill(surface, rect, bg=PANEL_BG_DEEP, border=ACCENT_RIM)
        dot = pixel_status_dot(SUCCESS_GREEN if pad is not None else TEXT_LOCKED, 2)
        surface.blit(dot, dot.get_rect(midleft=(rect.x + 12, rect.centery)))
        text = pad.name if pad is not None else self.text("no_pad")
        if len(DEVICES.names()) > 1:
            text += f"  +{len(DEVICES.names()) - 1}"
        text = truncate_text(self._ui.get_font(12), text, rect.w - 48)
        color = TEXT_PRIMARY if pad is not None else TEXT_MUTED
        self._write(surface, 12, text, rect.x + 34, rect.centery, color, scale=1)

    def _render_empty(self, surface: pygame.Surface, card: pygame.Rect) -> None:
        draw_card(surface, card)
        cx, cy = card.centerx, card.centery
        bob = round(2 * math.sin(self._time * 2.2)) * 2
        x = cx - 150
        for button in ("dpad_sides", "south", "west", "north", "east"):
            glyph = self._glyph(f"generic:{button}", 14, 3)
            surface.blit(glyph, glyph.get_rect(center=(x, cy - 96 + bob)))
            x += 75
        self._write(surface, 24, self.text("no_pad_title"), cx, cy - 20, TEXT_PRIMARY, align="center")
        key = "no_pad_help_web" if web_runtime.is_web() else "no_pad_help"
        self._write(surface, 14, self.text(key), cx, cy + 26, TEXT_MUTED, align="center")
        self._write(surface, 14, self.text("no_pad_kinds"), cx, cy + 54, TEXT_MUTED, align="center")

    def _render_actions(self, surface: pygame.Surface, card: pygame.Rect) -> None:
        draw_card(surface, card)
        rows = self.rows
        x, right = card.x + 20, card.right - 18
        slot_area = round(card.w * 0.70) if self.page == PAD else round(card.w * 0.58)
        slot_w = (slot_area + 8) // self.slots - 8

        # Where each row sits, to glide the selection bar before the rows are drawn
        y = card.y + 10
        centers: List[int] = []
        heads: List[Tuple[str, int]] = []
        for group, actions in GROUPS:
            heads.append((group, y + self.GROUP_H // 2 + 2))
            y += self.GROUP_H
            for action in actions:
                if self._shows(action):
                    centers.append(y + self.ROW_H // 2)
                    y += self.ROW_H
        centers.append(card.bottom - 14 - self.ROW_H // 2)

        for group, gy in heads:
            end = self._write(surface, 12, self.text(f"group_{group}"), x, gy, READY_CYAN, scale=1)
            draw_divider(surface, end + 12, right, gy)
        draw_divider(surface, x, right, centers[-1] - self.ROW_H // 2 - 7)

        self._bar_y = glide(self._bar_y, centers[self.row])
        bar = pygame.Rect(card.x + 12, round(self._bar_y) - self.ROW_H // 2, card.w - 24, self.ROW_H - 1)
        draw_selection_bar(surface, bar)

        for i, action in enumerate(rows):
            cy = centers[i]
            color = BAR_ACCENT if i == self.row else TEXT_PRIMARY if action != RESET else TEXT_MUTED
            end = self._write(surface, 16, self.text(action), x + 4, cy, color)
            if action in bindings.DUEL_ONLY:
                self._render_tag(surface, end + 10, cy, "duel_tag")
            elif action in bindings.COOP_ONLY:
                self._render_tag(surface, end + 10, cy, "coop_tag")
            if action not in (RESET, MOVE):
                self._render_slots(surface, i, action, right, cy, slot_w)
            elif action == MOVE:
                glyphs = [self._glyph(f"{self.family}:stick", 14), self._glyph(f"{self.family}:dpad_sides", 14)]
                gx = right - (slot_w + 8) * self.slots + 8
                box = pygame.Rect(gx, cy - self.SLOT_H // 2, slot_w, self.SLOT_H)
                draw_pill(surface, box, bg=PANEL_BG_DEEP, border=(*TEXT_LOCKED, 120), outer_border=False)
                gx = box.centerx - (sum(g.get_width() for g in glyphs) + 8) // 2
                for glyph in glyphs:
                    surface.blit(glyph, glyph.get_rect(midleft=(gx, cy)))
                    gx += glyph.get_width() + 8
                self._render_lock(surface, box)
            # Behind the slots' own areas (the first hit counts): the whole row
            row_rect = pygame.Rect(card.x + 12, cy - self.ROW_H // 2, card.w - 24, self.ROW_H)
            self.grid.hit_rects.append((i * CELLS, row_rect))

    def _render_tag(self, surface: pygame.Surface, x: int, cy: int, tag: str) -> None:
        text = self.text(tag)
        rect = pygame.Rect(x, cy - 9, self._ui.get_font(8).size(text)[0] + 12, 18)
        draw_pill(surface, rect, bg=PILL_BG, border=(*AMBER, 150), radius=3, outer_border=False)
        self._write(surface, 8, text, rect.centerx, rect.centery, AMBER, align="center", scale=1)

    @staticmethod
    def _render_lock(surface: pygame.Surface, box: pygame.Rect) -> None:
        lock = pixel_lock_icon(True, 1)
        surface.blit(lock, lock.get_rect(center=(box.right - 2, box.top + 4)))

    def _render_slots(self, surface, row: int, action: str, right: int, cy: int, slot_w: int) -> None:
        inputs = self.inputs(action)
        for slot in range(self.slots):
            left = right - (slot_w + 8) * (self.slots - slot) + 8
            box = pygame.Rect(left, cy - self.SLOT_H // 2, slot_w, self.SLOT_H)
            selected = row == self.row and slot == self.slot
            unset = not inputs and slot == 0
            missing = unset and self._is_missed(action)
            locked = slot < len(inputs) and inputs[slot] in bindings.LOCKED
            if selected:
                bg, border = PILL_ACTIVE_BG, (*BAR_ACCENT, 245)
            elif missing:
                bg, border = PILL_WARN_BG, (*AMBER, 150)
            elif slot < len(inputs):
                bg, border = PILL_BG, (*(TEXT_LOCKED if locked else ACCENT), 130)
            else:
                bg, border = (*PANEL_BG_DEEP[:3], 120), (*TEXT_LOCKED, 60)
            draw_pill(surface, box, bg=bg, border=border, outer_border=False)
            if slot < len(inputs):
                glyph = self._glyph(input_glyphs.glyph_of(inputs[slot], self.family), 14)
                if glyph.get_width() > slot_w - 4:
                    glyph = self._glyph(input_glyphs.glyph_of(inputs[slot], self.family), 14, 1)
                surface.blit(glyph, glyph.get_rect(center=box.center))
                if locked:
                    self._render_lock(surface, box)
            elif unset:
                color = AMBER if missing else TEXT_LOCKED
                self._write(surface, 12, self.text("not_set"), *box.center, color, align="center", scale=1)
            elif selected:
                self._write(surface, 16, "+", *box.center, TEXT_PRIMARY, align="center")
            self.grid.hit_rects.append((row * CELLS + slot, box.inflate(8, self.ROW_H - self.SLOT_H)))

    def _render_detail(self, surface: pygame.Surface, card: pygame.Rect) -> None:
        from scripts.move_showcase import scene_for
        from scripts.skin_preview import STAGE, wrap_text

        draw_card(surface, card)
        action = self.action
        scale = max(1, min((card.w - 28) // STAGE[0], (card.h // 2) // STAGE[1]))
        stage = pygame.Rect(0, card.y + 18, STAGE[0] * scale, STAGE[1] * scale)
        stage.centerx = card.centerx
        draw_media_frame(surface, stage)
        self.preview.render_stage(surface, stage, scene=scene_for(action))

        y = stage.bottom + 34
        title = self.text(action)
        size = 24 if self._ui.get_font(24).size(title)[0] <= card.w - 28 else 16
        self._write(surface, size, title, card.centerx, y, TEXT_PRIMARY, align="center")
        y += 34
        font = self._ui.get_font(14)
        for text, color in self._about(action):
            for line in wrap_text(font, text, card.w - 40):
                self._write(surface, 14, line, card.centerx, y, color, align="center", scale=1)
                y += 20
            y += 8

        if self.message:
            rect = pygame.Rect(card.x + 16, card.bottom - 52, card.w - 32, 36)
            good = self.message_color == SUCCESS_GREEN
            draw_pill(surface, rect, bg=PILL_SUCCESS_BG if good else PILL_BG, border=(*self.message_color, 210))
            text = truncate_text(font, self.message, rect.w - 20)
            self._write(surface, 14, text, *rect.center, self.message_color, align="center", scale=1)

    def _is_missed(self, action: str) -> bool:
        """Whether an action with nothing set is worth a warning.

        A controller restarts from the pause menu, too, and has no button to spare for save points."""
        return self.page == KEYS or action not in ("restart", "checkpoint")

    def _about(self, action: str) -> List[Tuple[str, Tuple[int, int, int]]]:
        """The description of an action and what is worth knowing about its bindings."""
        key = "about.checkpoint_pad" if action == "checkpoint" and self.page == PAD else f"about.{action}"
        always = self.label("start") if self.page == PAD else self.label(pygame.K_ESCAPE)
        lines = [(self.text(key, always), TEXT_MUTED)]
        if action in (RESET, MOVE):
            return lines
        inputs = self.inputs(action)
        if not inputs:
            if self._is_missed(action):
                lines.append((self.text("unbound"), AMBER))
        elif action not in bindings.DUEL_ONLY and action not in bindings.NOT_IN_DUEL:
            if bindings.missing_in_duel(self.table, action):
                lines.append((self.text("no_duel"), AMBER))
            elif self.slot < len(inputs):
                inp = inputs[self.slot]
                meant = bindings.owner(self.table, inp, duel=True)
                if meant is not None and meant != action:
                    lines.append((self.text("shared", self.label(inp), self.text(meant)), READY_CYAN))
        return lines

    def _prompts(self) -> List[Tuple[input_glyphs.Glyph, str]]:
        """What the buttons do here, on the device in use."""
        pad = DEVICES.active
        if DEVICES.touch:
            return []
        if pad is None:
            select, clear, tab = "ENTER", "DEL", "TAB"
        else:
            select, clear, tab = (f"{pad.family}:{b}" for b in (menu_buttons(pad.family)[0], "west", "l1"))
        prompts = [(tab, self.text("foot_tab"))]
        if not self.empty:
            prompts += [(clear, self.text("foot_clear")), (select, self.text("foot_change"))]
        return prompts

    def _render_footer(self, surface: pygame.Surface, right: int, cy: int) -> None:
        for glyph, text in self._prompts():
            left = right - self._ui.get_font(14).size(text)[0]
            self._write(surface, 14, text, left, cy, TEXT_MUTED)
            cap = self._glyph(glyph, 14)
            surface.blit(cap, cap.get_rect(midright=(left - 10, cy)))
            right = left - 10 - cap.get_width() - 26

    # --- dialogs ------------------------------------------------------------

    def _render_dialog(self, surface: pygame.Surface) -> None:
        size = surface.get_size()
        if self._veil is None or self._veil.get_size() != size:
            self._veil = pygame.Surface(size)
            self._veil.fill((4, 6, 14))
            self._veil.set_alpha(170)
        surface.blit(self._veil, (0, 0))
        height = 290 if self.dialog == "listen" else 206 + 30 * len(self._question()[1])
        card = pygame.Rect(0, 0, min(660, size[0] - 40), height)
        card.center = (size[0] // 2, size[1] // 2)
        draw_card(surface, card, bg=(*PANEL_BG_DEEP[:3], 246), rim=(*BAR_ACCENT, 220))
        if self.dialog == "listen":
            self._render_listen(surface, card)
        else:
            self._render_question(surface, card)

    def _render_listen(self, surface: pygame.Surface, card: pygame.Rect) -> None:
        cx = card.centerx
        self._write(surface, 16, self.text(self.action), cx, card.y + 36, BAR_ACCENT, align="center")
        title = self.text("press_button" if self.page == PAD else "press_key")
        self._write(surface, 32, title, cx, card.y + 82, TEXT_PRIMARY, align="center", scale=3)

        # An empty slot, breathing, with what it holds now
        glow = 0.5 + 0.5 * math.sin(self._time * 5)
        box = pygame.Rect(0, 0, 190, 58)
        box.center = (cx, card.y + 150)
        # A few steps of brightness, so the pill cache is not filled up
        draw_pill(surface, box, bg=PILL_ACTIVE_BG, border=(*BAR_ACCENT, 95 + 40 * round(glow * 4)))
        inputs = self.inputs(self.action)
        if self.slot < len(inputs):
            glyph = self._glyph(input_glyphs.glyph_of(inputs[self.slot], self.family), 16)
            glyph = glyph.copy()
            glyph.set_alpha(90 + round(90 * glow))
            surface.blit(glyph, glyph.get_rect(center=box.center))
        else:
            self._write(surface, 24, "." * (1 + int(self._time * 2.5) % 3), *box.center, TEXT_PRIMARY, align="center")

        if self.notice:
            self._write(surface, 14, self.notice, cx, card.y + 206, AMBER, align="center", scale=1)
        elif self.page == KEYS and not DEVICES.touch:
            self._write(surface, 14, self.text("press_mouse"), cx, card.y + 206, TEXT_MUTED, align="center", scale=1)
        cancel = "TAP" if DEVICES.touch else f"{self.family}:start" if self.page == PAD else "ESC"
        prompts = [(cancel, self.text("foot_cancel"))]
        if self.slot < len(inputs) and (DEVICES.active is None or DEVICES.touch):
            prompts.append(("DEL", self.text("foot_clear")))
        font = self._ui.get_font(14)
        width = sum(self._glyph(g, 14).get_width() + 10 + font.size(t)[0] for g, t in prompts) + 34 * (len(prompts) - 1)
        x, y = cx - width // 2, card.bottom - 36
        rects: List[pygame.Rect] = []
        for glyph_name, text in prompts:
            cap = self._glyph(glyph_name, 14)
            surface.blit(cap, cap.get_rect(midleft=(x, y)))
            end = self._write(surface, 14, text, x + cap.get_width() + 10, y, TEXT_MUTED)
            rects.append(pygame.Rect(x - 10, y - 20, end - x + 20, 40))
            x = end + 34
        self._cancel_rect, self._clear_rect = rects[0], rects[1] if len(rects) > 1 else None

    def _question(self) -> Tuple[str, List[Tuple[str, Tuple[int, int, int]]], str]:
        """(title, lines, label of the button that goes ahead) of the open question."""
        if self.dialog == "reset" or self.pending is None:
            lines = [(self.text("reset_text"), TEXT_MUTED)]
            if self.page == PAD:
                lines.insert(0, (self.text("reset_family", FAMILY_NAMES[self.family]), READY_CYAN))
            title = "reset_pad_title" if self.page == PAD else "reset_keys_title"
            return self.text(title), lines, self.text("do_reset")
        inp = self.pending
        others = bindings.clashes(self.table, self.action, self.slot, inp)
        after = bindings.assign(self.table, self.action, self.slot, inp)
        lines = [(self.text("clash_now", ", ".join(self.text(o) for o in others)), TEXT_MUTED)]
        swap = False
        for other in others:
            gained = [i for i in after[other] if i not in self.table[other]]
            if gained:
                swap = True
                lines.append((self.text("clash_swap", self.text(other), self.label(gained[0])), READY_CYAN))
            elif after[other]:
                kept = ", ".join(self.label(i) for i in after[other])
                lines.append((self.text("clash_keeps", self.text(other), kept), READY_CYAN))
            else:
                lines.append((self.text("clash_none", self.text(other)), AMBER))
            if after[other] and bindings.missing_in_duel(after, other):
                lines.append((self.text("clash_duel", self.text(other)), AMBER))
        return self.text("clash_title", self.label(inp)), lines, self.text("do_swap" if swap else "do_replace")

    def _render_question(self, surface: pygame.Surface, card: pygame.Rect) -> None:
        title, lines, go = self._question()
        cx = card.centerx
        self._write(surface, 24, title, cx, card.y + 50, TEXT_PRIMARY, align="center")
        y = card.y + 104
        for text, color in lines:
            self._write(surface, 16, text, cx, y, color, align="center")
            y += 30
        button_w = min(230, (card.w - 60) // 2)
        for i, label in enumerate((go, self.text("do_cancel"))):
            rect = pygame.Rect(0, card.bottom - 72, button_w, 44)
            rect.centerx = cx + (button_w // 2 + 8) * (1 if i else -1)
            on = i == self.choice
            risky = self.dialog == "reset" and i == 0
            draw_pill(
                surface,
                rect,
                bg=(PILL_WARN_BG if risky else PILL_ACTIVE_BG) if on else PILL_BG,
                border=(*(BAR_ACCENT if on else WARN_RED if risky else ACCENT), 245 if on else 130),
                radius=5,
            )
            color = TEXT_PRIMARY if on else TEXT_MUTED
            self._write(surface, 16, label, *rect.center, color, align="center")
            self.buttons.hit_rects.append((i, rect))


__all__ = ["ControlsState"]
