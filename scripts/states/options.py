"""Options menu state (audio, ghosts, camera, fullscreen, HD graphics; the way to the Controls screen)."""

from __future__ import annotations

from typing import Sequence

import pygame

from scripts import gpu_renderer

from scripts import web_runtime
from scripts.audio_service import ui_sound
from scripts.input_devices import DEVICES
from scripts.states.base import State
from scripts.ui_widgets import BackButton, ScrollableListWidget


class OptionsState(State):
    living_backdrop = True
    gpu_native = True
    name = "OptionsState"

    # Visual language aligned with ResultScreen & PauseState
    ACCENT = (68, 157, 209)
    BAR = (221, 110, 66)
    BAR_FILL = (68, 157, 209)
    BAR_ALPHA = 48
    PANEL = (8, 12, 24, 212)
    MUTED = (150, 175, 200)
    PILL_ON_BG = (36, 120, 148, 210)
    PILL_OFF_BG = (28, 36, 56, 210)
    ROW_SPACING = 52
    VOLUMES = ("music_volume", "sound_volume")  # the first rows
    FULLSCREEN_ROW = 5
    CONTROLS_ROW = 8

    def __init__(self) -> None:
        from scripts.displayManager import DisplayManager
        from scripts.settings import settings
        from scripts.ui import UI
        from scripts.localization import LocalizationService

        self.loc = LocalizationService.get()
        self.dm = DisplayManager()
        self.display = pygame.Surface((self.dm.BASE_W, self.dm.BASE_H), pygame.SRCALPHA)
        self.bg = pygame.image.load("data/images/background-big.png")
        self._ui = UI
        self.settings = settings
        self.widget = ScrollableListWidget([], visible_rows=9, spacing=self.ROW_SPACING, font_size=26)
        self.back: BackButton = BackButton()
        self.request_back = False
        self.request_controls = False  # app.py opens ControlsState
        self._panel_cache: dict = {}
        self._pill_cache: dict = {}
        self._bar_y: float | None = None
        self._tracks: list[pygame.Rect] = []  # the volumes' bars, where the last render drew them
        self._sliding: int | None = None  # the volume the pointer holds
        self._refresh_options()

    def pointer_widgets(self):
        return (self.widget,) if self._sliding is None else ()

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        """A press on a volume's bar sets it, and it follows the pointer until that lets go."""
        for e in events:
            if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                bars = [track.inflate(48, self.ROW_SPACING - track.h) for track in self._tracks]
                self._sliding = next((i for i, bar in enumerate(bars) if bar.collidepoint(e.pos)), None)
            elif e.type != pygame.MOUSEMOTION and not (e.type == pygame.MOUSEBUTTONUP and e.button == 1):
                continue
            if self._sliding is not None:
                self._slide(self._sliding, e.pos[0])
            if e.type == pygame.MOUSEBUTTONUP:
                self._sliding = None

    def _slide(self, row: int, x: int) -> None:
        name, track = self.VOLUMES[row], self._tracks[row]
        before = getattr(self.settings, name)
        setattr(self.settings, name, (x - track.x) / track.w)  # (it rounds to whole steps)
        if getattr(self.settings, name) != before:
            self._apply_audio_volumes()
            ui_sound("menu_move")

    def pointer_activate(self, widget, button: int) -> None:
        """Left click steps the value forward, right click back (like the arrow keys)."""
        self.handle_actions(["options_right" if button == 1 else "options_left"])

    def handle_actions(self, actions: Sequence[str]) -> None:
        from scripts.settings import CAMERA_STYLES, CAMERA_ZOOMS, GHOST_MODES

        for a in actions:
            if a == "menu_up":
                self.widget.move_up()
            elif a == "menu_down":
                self.widget.move_down()
            elif a in ("menu_back", "menu_quit"):
                self.request_back = True
            elif a == "menu_select":
                if self.widget.selected_index == self.CONTROLS_ROW:
                    self.request_controls = True
            elif a == "options_left" or a == "options_right":
                # Cycle or toggle
                idx = self.widget.selected_index
                if idx == 0:
                    change = -0.1 if a == "options_left" else 0.1
                    self.settings.music_volume += change
                    self._apply_audio_volumes()
                elif idx == 1:
                    change = -0.1 if a == "options_left" else 0.1
                    self.settings.sound_volume += change
                    self._apply_audio_volumes()
                elif idx == 2:
                    self.settings.ghost_enabled = not self.settings.ghost_enabled
                elif idx == 3:
                    step = -1 if a == "options_left" else 1
                    i = GHOST_MODES.index(self.settings.ghost_mode)
                    self.settings.ghost_mode = GHOST_MODES[(i + step) % len(GHOST_MODES)]
                elif idx == 4:
                    step = -1 if a == "options_left" else 1
                    i = CAMERA_STYLES.index(self.settings.camera_style)
                    self.settings.camera_style = CAMERA_STYLES[(i + step) % len(CAMERA_STYLES)]
                elif idx == self.FULLSCREEN_ROW:
                    if web_runtime.capabilities().can_toggle_fullscreen:
                        # app.py switches the window when the setting changes
                        self.settings.fullscreen = not self.settings.fullscreen
                    elif DEVICES.touch:
                        web_runtime.toggle_page_fullscreen()
                elif idx == 6:
                    step = -1 if a == "options_left" else 1
                    i = CAMERA_ZOOMS.index(self.settings.camera_zoom)
                    self.settings.camera_zoom = CAMERA_ZOOMS[(i + step) % len(CAMERA_ZOOMS)]
                elif idx == 7:
                    if gpu_renderer.active():  # (the software renderer has no HD)
                        self.settings.hd_graphics = not self.settings.hd_graphics
                elif idx == self.CONTROLS_ROW and a == "options_right":
                    self.request_controls = True

    @staticmethod
    def _apply_audio_volumes() -> None:
        try:
            from scripts.audio_service import AudioService

            AudioService.get().apply_volumes()
        except Exception:  # pragma: no cover - headless/no-mixer safe
            pass

    def _fullscreen_display(self, *, strip: bool = False) -> tuple[str, bool]:
        """Return ``(label_text, is_active)`` for the Fullscreen option row."""
        caps = web_runtime.capabilities()
        if not caps.can_toggle_fullscreen:
            page = web_runtime.page_fullscreen() if DEVICES.touch else ""
            if page:
                return (self.loc.translate(f"options.{page}").strip(), page == "on")
            return (caps.fullscreen_locked_label or self.loc.translate("options.off").strip(), False)
        key = "options.on" if self.settings.fullscreen else "options.off"
        label = self.loc.translate(key)
        return (label.strip() if strip else label, bool(self.settings.fullscreen))

    def _hd_display(self, *, strip: bool = False) -> tuple[str, bool]:
        """Return ``(label_text, is_active)`` for the HD Graphics option row."""
        if not gpu_renderer.active():
            return (self.loc.translate("options.needs_gpu"), False)
        on = bool(self.settings.hd_graphics)
        label = self.loc.translate("options.on" if on else "options.off")
        return (label.strip() if strip else label, on)

    def _refresh_options(self) -> None:
        ghosts_status = (
            self.loc.translate("options.on") if self.settings.ghost_enabled else self.loc.translate("options.off")
        )
        fs_label, _ = self._fullscreen_display()
        self.widget.options = [
            self.loc.translate("options.music_volume", int(round(self.settings.music_volume * 100))),
            self.loc.translate("options.sound_volume", int(round(self.settings.sound_volume * 100))),
            self.loc.translate("options.ghosts", ghosts_status),
            self.loc.translate("options.ghost_mode", self.settings.ghost_mode.upper()),
            self.loc.translate("options.camera", self.settings.camera_style.upper()),
            self.loc.translate("options.fullscreen", fs_label),
            self.loc.translate("options.camera_zoom", self.settings.camera_zoom.upper()),
            self.loc.translate("options.hd_graphics", self._hd_display()[0]),
            self.loc.translate("options.controls"),
        ]

    def update(self, dt: float) -> None:
        self._refresh_options()

    def _panel(self, size: tuple[int, int]) -> tuple[pygame.Surface, pygame.Surface]:
        cached = self._panel_cache.get(size)
        if cached is None:
            card = pygame.Surface(size, pygame.SRCALPHA)
            card.fill(self.PANEL)
            pygame.draw.rect(card, (*self.ACCENT, 150), card.get_rect().inflate(-12, -12), 2)
            shadow = pygame.Surface(size, pygame.SRCALPHA)
            shadow.fill((0, 0, 0, 90))
            cached = self._panel_cache[size] = (card, shadow)
        return cached

    def _option_rows(self) -> list[dict]:
        on_txt = self.loc.translate("options.on").strip()
        off_txt = self.loc.translate("options.off").strip()
        fs_label, fs_active = self._fullscreen_display(strip=True)
        hd_label, hd_active = self._hd_display(strip=True)
        return [
            {"label": "Music Volume", "kind": "slider", "value": float(self.settings.music_volume)},
            {"label": "Sound Volume", "kind": "slider", "value": float(self.settings.sound_volume)},
            {
                "label": "Ghosts",
                "kind": "pill",
                "text": on_txt if self.settings.ghost_enabled else off_txt,
                "active": bool(self.settings.ghost_enabled),
            },
            {
                "label": "Ghost Mode",
                "kind": "pill",
                "text": self.settings.ghost_mode.upper(),
                "active": True,
            },
            {
                "label": "Camera",
                "kind": "pill",
                "text": self.settings.camera_style.upper(),
                "active": True,
            },
            {
                "label": "Fullscreen",
                "kind": "pill",
                "text": fs_label,
                "active": fs_active,
            },
            {
                "label": "Camera Zoom",
                "kind": "pill",
                "text": self.settings.camera_zoom.upper(),
                "active": True,
            },
            {
                "label": "HD Graphics",
                "kind": "pill",
                "text": hd_label,
                "active": hd_active,
            },
            {
                "label": self.loc.translate("options.controls"),
                "kind": "link",
                "text": self.loc.translate("options.customize"),
                "active": True,
            },
        ]

    def render(self, surface: pygame.Surface) -> None:
        UI = self._ui
        UI.render_menu_bg(surface, self.display, self.bg)

        w, h = surface.get_size()
        cx, cy = w // 2, h // 2
        rows = self._option_rows()
        spacing = self.ROW_SPACING
        panel_w = min(680, max(320, w - 80))
        panel_h = 64 + spacing * len(rows)
        panel = pygame.Rect(0, 0, panel_w, panel_h)
        panel.center = (cx, cy + 28)

        # Title above card
        UI.draw_text_with_outline(
            surface=surface,
            font=UI.get_font(50),
            text=self.loc.translate("options.title"),
            x=cx,
            y=panel.top - 56,
            text_color=(255, 255, 255),
            center=True,
            scale=3,
        )

        # Card + drop shadow
        card, shadow = self._panel(panel.size)
        surface.blit(shadow, panel.move(8, 8))
        surface.blit(card, panel)

        inner_left = panel.left + 38
        inner_right = panel.right - 38
        start_y = panel.top + 32 + spacing // 2

        # Gliding selection highlight bar
        sel = self.widget.selected_index
        target_y = start_y + spacing * max(0, sel)
        self._bar_y = target_y if self._bar_y is None else self._bar_y + (target_y - self._bar_y) * 0.35
        bar_w = max(80, inner_right - inner_left + 20)
        if gpu_renderer.is_gpu_surface(surface):
            bar_rect = pygame.Rect(0, 0, bar_w, spacing - 8)
            bar_rect.center = (cx, round(self._bar_y))
            surface.fill_blend((*self.BAR_FILL, self.BAR_ALPHA), bar_rect)  # type: ignore[attr-defined]
            surface.fill_blend((*self.BAR, 210), (bar_rect.x, bar_rect.y, 4, bar_rect.h))  # type: ignore[attr-defined]
        else:
            bar = pygame.Surface((bar_w, spacing - 8), pygame.SRCALPHA)
            bar.fill((*self.BAR_FILL, self.BAR_ALPHA))
            bar.fill((*self.BAR, 210), (0, 0, 4, bar.get_height()))
            surface.blit(bar, bar.get_rect(center=(cx, round(self._bar_y))))

        label_font = UI.get_font(24)
        val_font = UI.get_font(20)
        self.widget.clear_hit_rects()
        self._tracks = []

        for i, row in enumerate(rows):
            ry = start_y + i * spacing
            is_sel = i == sel
            lbl_col = UI.SELECTOR_COLOR if is_sel else self.MUTED
            UI.draw_text_with_outline(
                surface=surface,
                font=label_font,
                text=row["label"],
                x=inner_left,
                y=ry - label_font.get_height() // 2,
                text_color=lbl_col,
                scale=2,
            )

            if row["kind"] == "slider":
                val = max(0.0, min(1.0, row["value"]))
                pct_str = f"{int(round(val * 100))}%"
                pct_box_w = val_font.size("100%")[0]
                pct_w = val_font.size(pct_str)[0]
                pct_x = inner_right - pct_w
                UI.draw_text_with_outline(
                    surface=surface,
                    font=val_font,
                    text=pct_str,
                    x=pct_x,
                    y=ry - val_font.get_height() // 2,
                    text_color=(255, 255, 255) if is_sel else self.MUTED,
                    scale=2,
                )
                track_w = min(168, max(80, panel_w // 4))
                track_h = 14
                track = pygame.Rect(inner_right - pct_box_w - 16 - track_w, ry - track_h // 2, track_w, track_h)
                gpu_renderer.draw_rect(surface, (20, 28, 44), track, border_radius=3)
                fill_w = round(track.w * val)
                if fill_w > 0:
                    fill_col = self.BAR if is_sel else self.ACCENT
                    gpu_renderer.draw_rect(
                        surface,
                        fill_col,
                        pygame.Rect(track.x, track.y, fill_w, track.h),
                        border_radius=3,
                    )
                # Subtle 10% step ticks
                for step in range(1, 10):
                    tx = track.x + round(track.w * step / 10)
                    gpu_renderer.draw_line(surface, (8, 12, 24), (tx, track.y + 2), (tx, track.bottom - 3))
                gpu_renderer.draw_rect(surface, (*self.ACCENT, 180), track, width=2, border_radius=3)
                self._tracks.append(track)
                knob = pygame.Rect(0, 0, 10, 26)
                knob.center = (track.x + fill_w, ry)
                gpu_renderer.draw_rect(surface, (8, 12, 24), knob.inflate(4, 4), border_radius=3)
                gpu_renderer.draw_rect(surface, (255, 255, 255) if is_sel else self.MUTED, knob, border_radius=2)
            else:
                pill_text = row["text"]
                pill_w = max(164, val_font.size(pill_text)[0] + 34)
                pill_h = 34
                pill_rect = pygame.Rect(inner_right - 18 - pill_w, ry - pill_h // 2, pill_w, pill_h)
                bg_col = self.PILL_ON_BG if row["active"] else self.PILL_OFF_BG
                edge_col = (*self.BAR, 230) if is_sel else (*self.ACCENT, 160)
                pill_key = (pill_rect.size, bg_col, edge_col)
                pill_surf = self._pill_cache.get(pill_key)
                if pill_surf is None:
                    if len(self._pill_cache) >= 32:
                        self._pill_cache.clear()
                    pill_surf = pygame.Surface(pill_rect.size, pygame.SRCALPHA)
                    pygame.draw.rect(pill_surf, bg_col, pill_surf.get_rect(), border_radius=5)
                    pygame.draw.rect(pill_surf, edge_col, pill_surf.get_rect(), width=2, border_radius=5)
                    self._pill_cache[pill_key] = pill_surf
                surface.blit(pill_surf, pill_rect)
                UI.draw_text_with_outline(
                    surface=surface,
                    font=val_font,
                    text=pill_text,
                    x=pill_rect.centerx,
                    y=pill_rect.centery,
                    text_color=(255, 255, 255) if (is_sel or row["active"]) else self.MUTED,
                    center=True,
                    scale=2,
                )
                if is_sel:
                    if row["kind"] != "link":  # nothing to step back to
                        UI.draw_text_with_outline(
                            surface=surface,
                            font=val_font,
                            text="<",
                            x=pill_rect.left - 14,
                            y=pill_rect.centery,
                            text_color=UI.SELECTOR_COLOR,
                            center=True,
                            scale=2,
                        )
                    UI.draw_text_with_outline(
                        surface=surface,
                        font=val_font,
                        text=">",
                        x=pill_rect.right + 14,
                        y=pill_rect.centery,
                        text_color=UI.SELECTOR_COLOR,
                        center=True,
                        scale=2,
                    )

            row_hit = pygame.Rect(inner_left - 10, ry - spacing // 2, inner_right - inner_left + 20, spacing)
            self.widget.record_row(i, row_hit, pad_x=0)

        self.back.render(surface)
        hint = "options.open_hint" if sel == self.CONTROLS_ROW else "options.hint"
        UI.render_menu_ui_element(surface, self.loc.translate(hint), w - 20, h - 40, align="right")
