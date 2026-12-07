"""State management foundation (Issue 10).

This module introduces a minimal stack based state manager used to drive
high-level application states (Menu, Game, Pause, Store, etc.). Each state
handles events and updates and renders itself; `app.py` runs the loop.

Usage Example (see `app.py` for a runnable harness):

    sm = StateManager()
    sm.set(MenuState())
    while running:
        events = pygame.event.get()
        sm.handle(events)
        sm.update(dt)
        sm.render(screen)

Design Notes:
- States are kept deliberately light: no enforced inheritance beyond the
  abstract interface. This keeps adoption friction low for existing code.
- A stack is used to allow overlays (e.g. PauseState) without discarding
  the underlying GameState.
- Transition helpers `push`, `pop`, and `set` invoke lifecycle hooks to
  let states allocate / release resources (or pause timers later on).
"""

from __future__ import annotations

import math
from typing import List, Sequence

import pygame

from scripts.audio_service import ui_sound
from scripts.logger import get_logger
from scripts.ui_widgets import BackButton, PointerRouter, ScrollableListWidget

_state_log = get_logger("state")

# Menu actions and the sound each makes (StateManager.handle_actions)
MENU_SOUNDS = {
    "menu_up": "menu_move",
    "menu_down": "menu_move",
    "menu_select": "menu_select",
    "menu_back": "menu_back",
    "menu_quit": "menu_back",
}


class State:
    """Abstract base class for an application state.

    Subclasses should override lifecycle + loop hook methods. All methods
    are optional; the base implementations are no-ops to minimize friction
    during incremental migration.
    """

    name: str = "State"
    manager: "StateManager | None" = None
    # The menu screens show the title screen's living world behind them
    # (scripts/menu_demo.py): the manager plays it on while one is open
    living_backdrop: bool = False

    # Lifecycle -----------------------------------------------------
    def on_enter(self, previous: "State | None") -> None:  # pragma: no cover - default no-op
        pass

    def on_exit(self, next_state: "State | None") -> None:  # pragma: no cover - default no-op
        pass

    # Main loop hooks -----------------------------------------------
    def handle(self, events: Sequence[pygame.event.Event]) -> None:  # pragma: no cover - default no-op
        pass

    # New action-based hook (Issue 11). States migrating to InputRouter
    # should override this instead of `handle`.
    def handle_actions(self, actions: Sequence[str]) -> None:  # pragma: no cover
        pass

    def update(self, dt: float) -> None:  # pragma: no cover - default no-op
        pass

    def render(self, surface: pygame.Surface) -> None:  # pragma: no cover - default no-op
        pass

    # Mouse (see ui_widgets.PointerRouter) --------------------------
    def pointer_widgets(self) -> Sequence[ScrollableListWidget]:
        """The lists the mouse can point at; none by default."""
        return ()

    def pointer_select(self, widget: ScrollableListWidget, index: int) -> None:
        """The pointer is on row `index` of `widget` (hover or press)."""
        widget.select(index)

    def pointer_activate(self, widget: ScrollableListWidget, button: int) -> None:
        """A row of `widget` was clicked (it is already selected); the left button confirms it."""
        if button == 1:
            self.handle_actions(["menu_select"])

    def pointer_scroll(self, widget: ScrollableListWidget, steps: int) -> None:
        """The wheel turned `steps` rows (positive = down) over or beside `widget`."""
        widget.step(steps)

    # A submenu's clickable "back" (bottom left); None where Esc does not go back
    back: BackButton | None = None

    def pointer_back(self) -> None:
        """The back button or the mouse's thumb back button: same as Esc."""
        if self.back is not None:
            self.handle_actions(["menu_quit"])


class StateManager:
    """Stack-based state manager.

    Provides push/pop semantics and a `set` convenience to replace the
    current stack with a single state. Only the top state receives loop
    callbacks. This design allows overlay states (Pause) to be pushed on
    top of an active game state without discarding it.
    """

    def __init__(self) -> None:
        self._stack: List[State] = []
        self.pointer = PointerRouter()
        self._pointer_state: State | None = None  # the state the pointer last worked on
        self._menu_rendered = False
        self._preload_scheduled = False
        self._opaque: pygame.Surface | None = None
        self._demo_accum: float = 0.0
        _state_log.debug("StateManager init (empty stack)")

    # Introspection -------------------------------------------------
    @property
    def current(self) -> State | None:
        return self._stack[-1] if self._stack else None

    def stack_size(self) -> int:
        return len(self._stack)

    def find(self, state_type: type) -> State | None:
        """Topmost state on the stack of the given type (None if absent)."""
        for state in reversed(self._stack):
            if isinstance(state, state_type):
                return state
        return None

    # Transitions ---------------------------------------------------
    def push(self, state: State) -> None:
        state.manager = self
        prev = self.current
        self._stack.append(state)
        state.on_enter(prev)
        _state_log.debug("push", state.name, "-> stack:", [s.name for s in self._stack])

    def pop(self) -> State | None:
        if not self._stack:
            return None
        top = self._stack.pop()
        next_state = self.current
        top.on_exit(next_state)
        _state_log.debug("pop", top.name, "-> stack:", [s.name for s in self._stack])
        return top

    def set(self, state: State) -> None:
        state.manager = self
        # Exit all existing states (LIFO) before setting new root.
        while self._stack:
            popped = self._stack.pop()
            popped.on_exit(None if not self._stack else state)
            _state_log.debug("discard", popped.name)
        self._stack.append(state)
        state.on_enter(None)
        _state_log.debug("set", state.name, "(root)")

    # Loop dispatch -------------------------------------------------
    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        if self.current:
            if self.current is not self._pointer_state:
                self._pointer_state = self.current
                self.pointer.reset()
            self.pointer.process(self.current, events)
            self.current.handle(events)

    def handle_actions(self, actions: Sequence[str]) -> None:
        if self.current:
            # Menu keys click, choose or go back (one sound a frame)
            if getattr(self.current, "accepts_input", True):
                sound = next((MENU_SOUNDS[a] for a in actions if a in MENU_SOUNDS), None)
                if sound:
                    ui_sound(sound)
            # Prefer new action API when implemented by state.
            if hasattr(self.current, "handle_actions"):
                if actions:
                    _state_log.debug("actions ->", self.current.name, actions)
                self.current.handle_actions(actions)  # type: ignore[attr-defined]

    def update(self, dt: float) -> None:
        if self.current:
            self.current.update(dt)
            if self.current is not None and self.current.living_backdrop:
                from scripts import menu_demo
                from scripts.web_runtime import is_web

                if is_web() and dt > 0.0:
                    # Keep the background demo running at real-time 60 Hz speed in
                    # WebAssembly even if a heavy clip renders below 60 FPS.
                    step_s = 1.0 / 60.0
                    self._demo_accum = min(self._demo_accum + min(dt, 0.05), step_s * 3.0)
                    while self._demo_accum >= step_s:
                        menu_demo.tick()
                        self._demo_accum -= step_s
                else:
                    menu_demo.tick()
                if self._menu_rendered:
                    import os

                    from scripts.asset_manager import AssetManager, schedule_menu_preload
                    from scripts.web_runtime import is_web

                    if not self._preload_scheduled:
                        schedule_menu_preload()
                        self._preload_scheduled = True
                    ran = AssetManager.get().preload_step(budget_ms=2.0 if is_web() else 3.5)
                    if os.environ.get("NINJA_GAME_TESTING") != "1":
                        try:
                            from scripts.audio_service import MENU_MUSIC, AudioService

                            audio = AudioService._instance
                            if audio is not None:
                                if ran == 0 and audio._music_track != MENU_MUSIC:
                                    audio.play_music(MENU_MUSIC, loops=-1, fade_ms=900)
                                    if audio._ambience_name is not None:
                                        audio.stop_ambience(fade_frames=20)
                                    audio.set_wall_slide(False)
                                    audio.set_underwater(False)
                                audio.update()
                        except Exception:
                            pass

    def render(self, surface: pygame.Surface) -> None:
        if self.current:
            from scripts.web_runtime import is_web

            # On macOS, a non-SCALED window surface has an alpha channel with
            # alpha 0, so alpha overlays (scrim, shades, fades, cards) overwrite
            # the pixels beneath them instead of blending. Compose in an opaque
            # 24-bit buffer whenever the target carries an alpha channel.
            # On Emscripten, the canvas surface has alpha 255, so skip the extra
            # 1280x720 24->32-bit software conversion blit every frame.
            if (not is_web()) and (surface.get_flags() & pygame.SRCALPHA or surface.get_masks()[3]):
                size = surface.get_size()
                if self._opaque is None or self._opaque.get_size() != size:
                    self._opaque = pygame.Surface(size, 0, 24)
                self.current.render(self._opaque)
                surface.blit(self._opaque, (0, 0))
            else:
                self.current.render(surface)
            if self.current.living_backdrop:
                self._menu_rendered = True


# Minimal placeholder state implementations -------------------------
# These wrap (or will wrap) existing modules. For now they are simple
# stubs; future iterations will migrate logic from `menu.py` & `game.py`.


class MenuState(State):
    living_backdrop = True
    name = "MenuState"

    def __init__(self) -> None:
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
        from scripts.web_runtime import is_web

        self.options_keys = [
            "menu.play",
            "menu.multiplayer",
            "menu.levels",
            "menu.duel",
            "menu.armory",
            "menu.options",
        ]
        if not is_web():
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
        self._link_hits: list[tuple[pygame.Rect, str]] = []
        self._hover_pos: tuple[int, int] | None = None

    def pointer_widgets(self):
        return (self.list_widget,)

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        from scripts.web_runtime import open_url

        for e in events:
            if e.type == pygame.MOUSEMOTION:
                self._hover_pos = e.pos
            elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                for rect, url in self._link_hits:
                    if rect.collidepoint(e.pos):
                        ui_sound("menu_select")
                        open_url(url)
                        return

    def handle_actions(self, actions: Sequence[str]) -> None:
        for act in actions:
            if act == "menu_up":
                self.list_widget.move_up()
            elif act == "menu_down":
                self.list_widget.move_down()
            elif act == "menu_select":
                self.enter = True
            elif act == "menu_quit":
                self.quit_requested = True

    def update(self, dt: float) -> None:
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
        from scripts.level_info import level_info, level_number, medal_for_time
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
                demo.render(surface)
                drawn = True
            except Exception as exc:  # the menu works without it
                from scripts import menu_demo

                menu_demo.disable(exc)
        if not drawn:
            UI.render_menu_bg(surface, self.display, self.bg)
        surface.blit(self._scrim((w, h)), (0, 0))

        column_x = round(w * self.COLUMN_X)
        px = max(1, round(w / self.BASE_W))  # window pixels per game pixel
        logo = self._logo(px * self.LOGO_SCALE)
        if logo is not None:
            bob = round(math.sin(pygame.time.get_ticks() / 700)) * px * self.LOGO_SCALE
            logo_y = round(h * 0.06) + bob
            surface.blit(logo, (column_x - logo.get_width() // 2, logo_y))
            card_top = round(h * 0.06) + logo.get_height() + round(h * 0.04)
        else:
            UI.render_menu_title(surface, self.loc.translate("menu.title"), column_x, round(h * 0.14))
            card_top = round(h * 0.24)

        # Menu Card in left column
        spacing = self.list_widget.spacing
        n_opts = len(self.options)
        header_h = 46
        card_w = min(370, max(220, round(w * 0.30)))
        card_h = header_h + spacing * n_opts + 18
        card_top = min(card_top, max(20, h - card_h - 52))
        card = pygame.Rect(0, card_top, card_w, card_h)
        card.centerx = max(card_w // 2 + 16, min(column_x, w // 2 - card_w // 2 - 12))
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
        draw_selection_bar(surface, bar_rect)

        # Menu options inside the card (full-width hit rects for effortless clicking)
        font = UI.get_font(self.list_widget.font_size)
        self.list_widget.clear_hit_rects()
        for i, option in enumerate(self.options):
            ry = rows_y + i * spacing
            is_sel = i == self.list_widget.selected_index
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
            coin_rect = draw_coin_pill(surface, self.cm.coins, w - 20, 18, align="right")
            all_levels = self.progress.levels or []
            total_lvls = max(1, len(all_levels))
            cleared_lvls = sum(1 for lid in all_levels if str(lid) in self._best_times)
            unlocked_lvls = sum(1 for lid in all_levels if self.progress.is_unlocked(lid))
            gold_count = sum(1 for lid in all_levels if medal_for_time(lid, self._best_times.get(str(lid))) == "gold")
            prog_w = 228
            prog_h = 34
            prog_rect = pygame.Rect(coin_rect.left - 10 - prog_w, 18, prog_w, prog_h)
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
        from scripts.menu_theme import community_links, draw_link_pills
        from scripts.web_runtime import is_web

        hint = self.loc.translate("menu.title_hint_web" if is_web() else "menu.title_hint")
        hint_font = UI.get_font(14)
        UI.draw_text_with_outline(
            surface=surface,
            font=hint_font,
            text=hint,
            x=card.centerx,
            y=h - 26,
            text_color=TEXT_MUTED,
            center=True,
            scale=2,
        )
        if w >= 640:
            self._link_hits = draw_link_pills(
                surface,
                community_links(),
                right=w - 20,
                bottom=h - 14,
                hover_pos=self._hover_pos,
            )
        else:
            self._link_hits = []


def opaque_surface(size: tuple[int, int]) -> pygame.Surface:
    """A buffer without an alpha channel, for composing a screen's backdrop.

    A plain `pygame.Surface(size)` takes the window's format, which on macOS
    is ARGB: blending a translucent overlay onto it leaves the alpha below
    255, and outlined text blitted over such pixels shows its whole box
    (the window ignores the alpha). 24 bits have no alpha to lose.
    """
    return pygame.Surface(size, 0, 24)


def fresh_game_state(level) -> "GameState":
    """A new run of `level` from its start, with full lives and a fresh timer.

    A named map (str, app.py --map) is loaded by name; a campaign level is
    selected in the settings first, as the menu's Play does.
    """
    if isinstance(level, str):
        return GameState(level=level)
    from scripts.settings import settings

    settings.selected_level = level
    return GameState()


class GameState(State):
    name = "GameState"

    def __init__(self, level=None) -> None:
        from game import Game

        # Underlying Game object (entities, systems, assets)
        self._game = Game(fullscreen=False, level=level)
        # Death log (scripts/death_log.py): only when app.main() switched it on
        from scripts import death_log

        log = death_log.current()
        if log is not None:
            log.bind(self._game)
        # Allow renderer to query state flags (performance HUD toggle) without tight coupling
        try:
            setattr(self._game, "state_ref", self)
        except Exception:
            pass
        # The world as it stood at the flag (or the last death), without
        # HUD: the backdrop of the screen that follows (taken by render())
        self.level_complete_capture: pygame.Surface | None = None
        self._coins_at_start = self._game.cm.coins
        self._deaths_in_run = 0
        self._accum = 0.0  # placeholder for future fixed timestep accumulator
        self._initialized_audio = False
        # Hit-stop (Game.hitstop): input that comes in while the picture
        # holds waits for the next step, and the held time is left out of
        # the run's timer
        self._held_actions: list[str] = []
        self._held_events: list[pygame.event.Event] = []
        self._hold_ticks: int | None = None
        # Input buffering (jump/dash buffer + wall-jump grace): GameState-level
        # only so Game.step() physics stay unchanged for routes and replays.
        from scripts.input_buffer import InputBuffer

        self._input_buffer = InputBuffer()
        # One death sound per death, one fanfare per cleared level
        self._death_heard = False
        self._clear_heard = False
        self.request_pause = False
        self.game_over = False  # the last life is gone: GameOverState took over
        # Performance HUD (timings + counts) toggle (F1) - start disabled to match legacy debug overlay test expectation
        self.perf_enabled = False
        # Backward-compatible alias for existing test referencing debug_overlay
        self.debug_overlay = self.perf_enabled

    @property
    def game(self):  # convenience
        return self._game

    # ------------------------------------------------------------------
    # Lifecycle
    def on_enter(self, previous: "State | None") -> None:  # pragma: no cover - simple side-effect
        # Start background music / ambience (skip when under test to avoid mixer issues).
        import os

        # Initialize RNG service to ensure it's ready for gameplay
        from scripts.rng_service import RNGService

        RNGService.get()

        if os.environ.get("NINJA_GAME_TESTING") != "1" and not self._initialized_audio:
            try:  # Best-effort; audio is ancillary.
                # Each world + finale has its own 44.1 kHz stereo OGG track & ambient loop
                from scripts.audio_service import DEFAULT_AMBIENCE, DEFAULT_MUSIC, ambience_for, music_for

                meta = getattr(getattr(self._game, "tilemap", None), "meta_data", {}) or {}
                track = music_for(meta, level=getattr(self._game, "level", None)) if meta else DEFAULT_MUSIC
                amb = ambience_for(meta) if meta else DEFAULT_AMBIENCE
                has_water = bool(getattr(getattr(self._game, "tilemap", None), "water", None))

                # A new world's track fades in; the same one goes on and
                # comes back up from the level-complete screen's dim
                self._game.audio.play_music(track, loops=-1, fade_ms=1200, with_underwater=has_water)
                self._game.audio.dim_music(1.0, 45)
                self._game.audio.play_world_ambience(amb, fade_frames=40)
                self._game.audio.set_underwater(False, immediate=True)
                self._game.audio.set_wall_slide(False)
                self._game.audio.reset_combo()
                self._initialized_audio = True
            except Exception:  # pragma: no cover - audio optional in CI
                pass

    def on_exit(self, next_state: "State | None") -> None:  # pragma: no cover - simple persistence
        # Stop continuous gameplay sound loops cleanly when leaving the level
        try:
            audio = getattr(self._game, "audio", None)
            if audio is not None:
                if hasattr(audio, "set_wall_slide"):
                    audio.set_wall_slide(False)
                if hasattr(audio, "set_underwater"):
                    audio.set_underwater(False)
        except Exception:
            pass
        # Persist collectables & best times when leaving game state entirely (not just pausing).
        try:
            from scripts import death_log

            # (a game over already ended the attempt with its death line)
            if not self._game.endpoint and not self.game_over:
                death_log.record_quit(self._game)
        except Exception:  # pragma: no cover - logging never blocks leaving
            pass
        try:
            self._game.cm.save_collectables()
            # Commit any pending replay if we finished a level?
            # Actually, replay commit happens on level completion, which is inside update() usually.
            # But if we quit, we might want to abort.
            replay = getattr(self._game, "replay", None)
            if replay:
                replay.recording = None  # Abort on exit without finish
        except Exception:  # pragma: no cover
            pass

    def _holding(self) -> bool:
        return getattr(self._game, "hitstop", 0) > 0

    def handle_actions(self, actions: Sequence[str]) -> None:
        # Reset per-frame toggles
        self.request_pause = False
        for act in actions:
            if act == "pause_toggle":
                self.request_pause = True
            elif act == "debug_toggle":
                self.perf_enabled = not self.perf_enabled
                self.debug_overlay = self.perf_enabled  # keep alias in sync

        # After the flag the ninja takes no more input (the run is over)
        if self._game.endpoint:
            actions = []
        # During a hit-stop no tick runs, so the replay records nothing: the
        # actions wait for the next frame that steps
        if self._holding():
            self._held_actions.extend(a for a in actions if a not in ("pause_toggle", "debug_toggle"))
            return
        if self._held_actions:
            actions = self._held_actions + list(actions)
            self._held_actions = []

        # Pass actions to replay system
        replay = getattr(self._game, "replay", None)
        player = getattr(self._game, "player", None)
        if replay and player:
            replay.update(player, list(actions))

    def _on_jump_press(self) -> None:
        player = getattr(self._game, "player", None)
        if player is None:
            return
        if self._input_buffer.press_jump(player):
            self._game.audio.play(player.jump_kind)

    def _on_dash_press(self) -> None:
        player = getattr(self._game, "player", None)
        if player is None:
            return
        self._input_buffer.press_dash(player)

    def _record_buffered_action(self, action: str) -> None:
        replay = getattr(self._game, "replay", None)
        if replay is None:
            return
        recording = getattr(replay, "recording", None)
        if recording is None or not recording.data.inputs:
            return
        last = recording.data.inputs[-1]
        if last.get("tick") == replay.tick_counter - 1 and action not in last["inputs"]:
            last["inputs"].append(action)

    # Raw event handling (for continuous movement / jump / dash until migrated to action axes)
    def handle(self, events: Sequence[pygame.event.Event]) -> None:  # pragma: no cover - thin delegation
        # Delegate to legacy KeyboardManager in batch-processing mode to update movement flags
        if self._game.endpoint:  # the run is over: no jumps or dashes from the keys
            self._input_buffer.reset()
            return
        if self._holding():
            self._held_events.extend(events)
            return
        if self._held_events:
            events = self._held_events + list(events)
            self._held_events = []
        km = getattr(self._game, "km", None)
        if km and hasattr(km, "process_events"):
            try:
                km.process_events(events, on_jump=self._on_jump_press, on_dash=self._on_dash_press)
            except Exception:
                pass

    def update(self, dt: float) -> None:
        """Full simulation step (logic-only; rendering handled in render()).

        Level flow, camera and death/respawn, then one `Game.step()`.
        Visual layering & HUD composition live in `Renderer`.
        """
        g = self._game
        # Update internal clock to track FPS (Issue 50)
        g.clock.tick()

        # Update Audio Service (Ducking)
        g.audio.update()

        # If a PauseState render is freezing this frame, skip simulation changes.
        if getattr(g, "_paused_freeze", False):
            return

        # The level card and the end of a run (level end, game over) go on
        # through a hit-stop (scripts/transitions.py)
        if getattr(g, "level_card", None) is not None:
            g.level_card += 1
        if getattr(g, "outro", None) is not None:
            g.outro.tick()
            if g.outro.age == g.outro.HOLD and hasattr(g.outro, "flag_center"):
                self._burst_sparks(g)

        # Hit-stop: hold the picture (no camera move, no tick) and take the
        # held frames out of the run's time
        if self._hold_frame(g):
            return

        replay_mgr = getattr(g, "replay", None)

        # --- Core time & housekeeping --- (the clock stops at the flag, or
        # when the last life goes)
        if not g.endpoint and getattr(g, "outro", None) is None:
            g.timer.update(g.level)

        # --- Level completion (endpoint is set by Game.step's flag check) ---
        from scripts import death_log
        from scripts.constants import (
            DEAD_ANIM_FADE_START,
            RESPAWN_DEAD_THRESHOLD,
            TRANSITION_MAX,
        )
        from scripts.level_cache import list_levels

        if g.endpoint:
            if getattr(g, "outro", None) is None:  # the flag was set from outside step()
                self._begin_clear(g)
            g.movement = [False, False]  # the ninja comes to a stop
            g.transition = min(TRANSITION_MAX, g.transition + 1)  # (tools wait for it)
            if g.outro.done:
                # Level advance logic
                old_best_val = g.timer.update_best_time()
                is_new_best = old_best_val is not None

                if replay_mgr:
                    replay_mgr.commit_run(new_best=is_new_best)
                death_log.record_clear(g)

                # Award level-clear coin bonus (rebalanced economy)
                from scripts.collectableManager import level_clear_bonus

                no_death = self._deaths_in_run == 0 and getattr(g.player, "lives", 0) >= getattr(g, "start_lives", 3)
                clear_info = level_clear_bonus(g.level, no_death=no_death, new_best=is_new_best, cm=g.cm)
                g.cm.coins += clear_info["total"]
                g.cm.save_collectables()

                # Identify next level
                levels = list_levels()
                try:
                    current_level_index = levels.index(g.level)
                except ValueError:
                    current_level_index = 0

                next_level = None
                if g.level not in levels:
                    pass  # a named map outside the campaign: nothing comes after it, nothing unlocks
                elif current_level_index < len(levels) - 1:
                    next_level = levels[current_level_index + 1]
                    # Unlock next level
                    from scripts.progress_tracker import get_progress_tracker

                    get_progress_tracker().unlock(next_level)
                    # settings.set_level_to_playable(next_level) # handled by tracker now

                # Transition to Level Complete State
                if self.manager:
                    old_best_str = g.timer.format_time(old_best_val) if is_new_best else None
                    self.manager.set(
                        LevelCompleteState(
                            current_level=g.level,
                            next_level=next_level,
                            time_str=g.timer.text,
                            best_time_str=g.timer.best_time_text,
                            new_best=is_new_best,
                            old_best_str=old_best_str,
                            time_ms=g.timer.elapsed_time,
                            old_best_ms=old_best_val,
                            coins=g.cm.coins - self._coins_at_start,
                            clear_bonus=clear_info["total"],
                            backdrop=self.level_complete_capture,
                        )
                    )

        if g.transition < 0:
            g.transition += 1

        # --- Camera Update ---
        # Moved from Renderer.render to ensure it pauses (Issue 47)
        if hasattr(g, "player") and g.player:
            g.update_camera()

        # --- Death / respawn handling ---
        # Every death ends here, so the death log writes its line here, once
        # per death; the places where a death starts only name the cause.
        # (Note: legacy attribute 'lifes' renamed to 'lives' internally; we access both defensively.)
        # (A hit after the flag costs nothing: the level is cleared.)
        player_lives_attr = getattr(g.player, "lives", getattr(g.player, "lifes", 0))
        if player_lives_attr < 1 and not g.endpoint:
            g.dead += 1
            death_log.set_cause(g, "out_of_lives")  # unless R or a fall named one first
            if getattr(g, "outro", None) is None:
                self._begin_game_over(g)
        if g.dead and not g.endpoint:
            self._input_buffer.reset()
            g.dead += 1
            if g.dead >= DEAD_ANIM_FADE_START:
                g.transition = min(TRANSITION_MAX, g.transition + 1)
            if g.dead > RESPAWN_DEAD_THRESHOLD and player_lives_attr >= 1:
                # (load_level starts the replay recording over: nothing to abort here)
                self._deaths_in_run += 1
                death_log.record_death(g, restart=False)
                g.load_level(g.level, player_lives_attr, respawn=True)
            outro = getattr(g, "outro", None)
            if g.dead > RESPAWN_DEAD_THRESHOLD and player_lives_attr < 1 and (outro is None or outro.done):
                death_log.record_death(g, restart=True)
                if self.manager:
                    self.game_over = True
                    self.manager.set(
                        GameOverState(
                            level=g.level,
                            time_ms=g.timer.elapsed_time,
                            coins=g.cm.coins - self._coins_at_start,
                            best_time_str=g.timer.best_time_text,
                            backdrop=self.level_complete_capture,
                            progress=self._run_progress(g),
                        )
                    )
                    return
                # Without a state manager (tests, headless drivers) the level starts over
                g.load_level(g.level)

        # --- Input (legacy direct keyboard polling) ---
        # Retain existing KeyboardManager driven movement until action-based movement introduced.
        if hasattr(g, "km"):
            try:
                # Only mouse polling here; keyboard handled via handle(events)
                g.km.handle_mouse_input()
            except Exception:  # pragma: no cover - input optional in headless tests
                pass

        # --- Transition visual state (logic portion) ---
        if g.transition:
            # Only the numeric transition value is advanced here; actual
            # drawing of the transition effect occurs in Renderer.render.
            pass

        # --- World simulation (shared with TrainingEnv and prediction) ---
        was_wall_slide = False
        if g.dead or g.endpoint:
            self._input_buffer.reset()
        elif hasattr(g, "player") and g.player is not None:
            fired = self._input_buffer.consume_buffered(g.player)
            if "jump" in fired:
                g.audio.play(g.player.jump_kind)
                self._record_buffered_action("jump")
            if "dash" in fired:
                self._record_buffered_action("dash")
            was_wall_slide = bool(g.player.wall_slide)

        g.step()

        if g.dead or g.endpoint:
            self._input_buffer.reset()
        elif hasattr(g, "player") and g.player is not None:
            self._input_buffer.after_step(g.player, was_wall_slide=was_wall_slide)

        if g.endpoint and getattr(g, "outro", None) is None:
            self._begin_clear(g)
        self._event_sounds(g)
        self._reactive_audio(g)

    @staticmethod
    def _reactive_audio(g) -> None:
        """Drive underwater LPF crossfade and continuous wall-slide scrape from player state."""
        player = getattr(g, "player", None)
        audio = getattr(g, "audio", None)
        if player is None or audio is None:
            return
        set_uw = getattr(audio, "set_underwater", None)
        if callable(set_uw):
            submerged = bool(not g.dead and player.head_in_water(g.tilemap))
            set_uw(submerged)
        set_ws = getattr(audio, "set_wall_slide", None)
        if callable(set_ws):
            sliding = bool(
                not g.dead
                and not g.endpoint
                and player.wall_slide
                and player.water is None
                and player.velocity[1] > 0.15
            )
            if sliding:
                from scripts.constants import WALL_SLIDE_MAX_SPEED

                speed = min(1.0, max(0.25, player.velocity[1] / WALL_SLIDE_MAX_SPEED))
                set_ws(True, speed)
            else:
                set_ws(False, 0.0)

    def _begin_clear(self, g) -> None:
        """The flag is reached: the picture holds with a flash, sparks burst
        from the flag and the music steps back (scripts/transitions.py)."""
        from scripts.transitions import LevelOutro

        body = g.player.rect()
        flag = next((f for f in g.flags if body.colliderect(f)), None)
        center = flag.center if flag is not None else body.center
        g.outro = LevelOutro(center)
        g.hitstop = max(getattr(g, "hitstop", 0), LevelOutro.HOLD)
        g.audio.dim_music(0.4, 40)

    @staticmethod
    def _run_progress(g) -> float | None:
        """How far the run got, 0 at the start to 1 at the flag (as the crow
        flies), or None for a level without a flag."""
        import math

        start = getattr(g, "level_start", None)
        flags = getattr(g, "flags", None)
        player = getattr(g, "player", None)
        if not start or not flags or player is None:
            return None
        here = player.rect().center
        flag = min(flags, key=lambda f: math.dist(f.center, here)).center
        whole = math.dist(start, flag)
        if whole < 1:
            return None
        return max(0.0, min(1.0, 1 - math.dist(here, flag) / whole))

    @staticmethod
    def _begin_game_over(g) -> None:
        """The last life is gone: the picture holds with a soft flash, the
        world drains to grey and the music falls silent (scripts/transitions.py)."""
        from scripts.transitions import GameOverOutro

        g.outro = GameOverOutro()
        g.hitstop = max(getattr(g, "hitstop", 0), GameOverOutro.HOLD)
        g.audio.dim_music(0.0, 70)

    @staticmethod
    def _burst_sparks(g) -> None:
        """Sparks fly from the flag as the picture moves on after the hold."""
        import math

        from scripts.spark import Spark

        center = g.outro.flag_center
        for k in range(14):
            g.sparks.append(Spark(center, k * math.pi / 7 + 0.2, 1.6 + (k % 3) * 0.8))

    def _hold_frame(self, g) -> bool:
        """True while a hit-stop holds this frame (Game.hitstop counts down)."""
        now = pygame.time.get_ticks()
        if self._hold_ticks is not None:
            g.timer.adjust_for_pause(now - self._hold_ticks)
            self._hold_ticks = None
        if getattr(g, "hitstop", 0) <= 0:
            return False
        g.hitstop -= 1
        self._hold_ticks = now
        return True

    def _event_sounds(self, g) -> None:
        """A death sound when the ninja dies, a fanfare when the flag is reached."""
        if g.dead and not self._death_heard:
            g.audio.play("death")
            reset_combo = getattr(g.audio, "reset_combo", None)
            if callable(reset_combo):
                reset_combo()
            set_ws = getattr(g.audio, "set_wall_slide", None)
            if callable(set_ws):
                set_ws(False)
        self._death_heard = bool(g.dead)
        if g.endpoint and not self._clear_heard:
            g.audio.play("level_clear")
            g.audio.trigger_ducking(intensity=0.35)
        self._clear_heard = bool(g.endpoint)

    def render(self, surface: pygame.Surface) -> None:
        # Delegate full frame composition to unified Renderer (Issue 14).
        from scripts.renderer import Renderer

        if not hasattr(self, "_renderer"):
            # Lazy construct; avoids cost during test discovery when GameState unused.
            # Use renderer's own performance HUD (app-level HUD removed to avoid duplication).
            self._renderer = Renderer(show_perf=True)
        if getattr(self._game, "outro", None) is not None and self.level_complete_capture is None:
            shot = pygame.Surface(surface.get_size())
            self._renderer.render(self._game, shot, clean=True)
            self.level_complete_capture = shot
        self._renderer.render(self._game, surface)


class PauseState(State):
    name = "PauseState"

    # Visual language aligned with ResultScreen
    ACCENT = (68, 157, 209)
    BAR = (221, 110, 66)
    BAR_FILL = (68, 157, 209)
    BAR_ALPHA = 48
    PANEL = (8, 12, 24, 208)
    MUTED = (150, 175, 200)
    VEIL = (6, 8, 18)

    def __init__(self) -> None:
        from scripts.localization import LocalizationService

        self.loc = LocalizationService.get()
        self._ticks = 0
        self.closed = False
        self.return_to_menu = False
        self.restart_requested = False  # app.py starts the level over (fresh_game_state)
        self.quit_requested = False
        self._underlying: State | None = None  # set in on_enter
        self._set_options(["menu.resume", "menu.restart", "level_complete.menu"])
        self.bg: pygame.Surface | None = None
        # Darkening gradient veil, built once per size
        self._veil: pygame.Surface | None = None
        # The darkened game frame. A paused single-player game does not
        # change, so it is composed once instead of re-rendered every frame.
        self._backdrop: pygame.Surface | None = None
        self._panel_cache: dict = {}
        self._bar_y: float | None = None

    def _set_options(self, keys: list[str]) -> None:
        from scripts.ui_widgets import ScrollableListWidget

        self.options_keys = keys
        self.widget = ScrollableListWidget(
            [self.loc.translate(k) for k in keys], visible_rows=3, spacing=52, font_size=30
        )

    @property
    def can_restart(self) -> bool:
        """Only a single-player level can start over (a multiplayer world is shared)."""
        return self._underlying is None or isinstance(self._underlying, GameState)

    def on_enter(self, previous: "State | None") -> None:  # capture underlying
        import os

        self._underlying = previous
        self.pause_start_ticks = pygame.time.get_ticks()
        self._bar_y = None
        if not self.can_restart:
            self._set_options([k for k in self.options_keys if k != "menu.restart"])
        if os.environ.get("NINJA_GAME_TESTING") != "1":
            try:
                from scripts.audio_service import AudioService

                audio = AudioService.get()
                audio.set_wall_slide(False)
                audio.dim_music(0.45, 12)
            except Exception:
                pass

    def on_exit(self, next_state: "State | None") -> None:
        import os

        # Calculate pause duration and offset the game timer so elapsed time remains correct
        if hasattr(self, "pause_start_ticks") and self._underlying and hasattr(self._underlying, "game"):
            duration = pygame.time.get_ticks() - self.pause_start_ticks
            if hasattr(self._underlying.game, "timer"):
                self._underlying.game.timer.adjust_for_pause(duration)
        if os.environ.get("NINJA_GAME_TESTING") != "1":
            try:
                from scripts.audio_service import AudioService

                AudioService.get().dim_music(1.0, 12)
            except Exception:
                pass

    def pointer_widgets(self):
        return (self.widget,)

    def handle_actions(self, actions: Sequence[str]) -> None:
        for act in actions:
            if act in ("menu_up",):
                self.widget.move_up()
            elif act in ("menu_down",):
                self.widget.move_down()
            elif act in ("pause_close",):  # ESC resume
                self.closed = True
            elif act == "pause_menu":  # legacy direct key -> menu
                self.return_to_menu = True
                self.closed = True
            elif act == "pause_restart" and self.can_restart:  # R
                self.restart_requested = True
                self.closed = True
            elif act == "menu_select":
                # Use index to match key logic
                idx = self.widget.selected_index
                key = self.options_keys[idx]
                if key == "menu.resume":
                    self.closed = True
                elif key == "menu.restart":
                    self.restart_requested = True
                    self.closed = True
                elif key == "level_complete.menu":
                    self.return_to_menu = True
                    self.closed = True

    def update(self, dt: float) -> None:
        import os

        self._ticks += 1
        if os.environ.get("NINJA_GAME_TESTING") != "1":
            try:
                from scripts.audio_service import AudioService

                AudioService.get().update()
            except Exception:
                pass
        # Keep network connections alive while paused (multiplayer): the
        # underlying state is frozen, but heartbeats/snapshots must continue
        # or the server drops the client after its timeout.
        if self._underlying and hasattr(self._underlying, "network_idle_update"):
            self._underlying.network_idle_update()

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

    def render(self, surface: pygame.Surface) -> None:
        # Multiplayer keeps its world running underneath: redraw it every frame
        live = hasattr(self._underlying, "network_idle_update")
        if self._backdrop is None or self._backdrop.get_size() != surface.get_size():
            # Composed in an opaque buffer: on the window surface (per-pixel
            # alpha 0 on macOS) the overlay would replace the game picture
            # instead of darkening it
            self._backdrop = pygame.Surface(surface.get_size())
            self._render_backdrop(self._backdrop, blur=not live)
        elif live:
            self._render_backdrop(self._backdrop, blur=False)
        else:
            # The game is not drawn, but a frame is shown: keep the perf HUD's
            # frame intervals continuous (resuming is measured from here)
            renderer = getattr(self._underlying, "_renderer", None)
            if renderer is not None:
                renderer.perf_hud.note_frame()
        surface.blit(self._backdrop, (0, 0))

        from scripts.ui import UI

        w, h = surface.get_size()
        cx, cy = w // 2, h // 2

        # Subtitle: chapter + level name when pausing an active level
        level_id = getattr(getattr(self._underlying, "game", None), "level", None)
        chapter_line = ""
        lvl_title = ""
        if level_id is not None:
            from scripts.transitions import card_lines

            chapter_line, lvl_title = card_lines(level_id)

        # Panel geometry
        spacing = self.widget.spacing
        n_opts = max(1, len(self.options_keys))
        panel_w = min(440, max(220, w - 60))
        panel_h = 84 + spacing * n_opts
        panel = pygame.Rect(0, 0, panel_w, panel_h)
        panel.center = (cx, cy + 28)

        # Header above the panel
        if chapter_line:
            UI.draw_text_with_outline(
                surface=surface,
                font=UI.get_font(15),
                text=chapter_line,
                x=cx,
                y=panel.top - 96,
                text_color=self.MUTED,
                center=True,
                scale=2,
            )
        UI.draw_text_with_outline(
            surface=surface,
            font=UI.get_font(50),
            text=self.loc.translate("menu.paused"),
            x=cx,
            y=panel.top - 52,
            text_color=(255, 255, 255),
            center=True,
            scale=3,
        )

        # Card + drop shadow
        card, shadow = self._panel(panel.size)
        surface.blit(shadow, panel.move(8, 8))
        surface.blit(card, panel)

        # Optional level title + accent rule at top of card
        inner_left = panel.left + 32
        inner_right = panel.right - 32
        if lvl_title:
            UI.draw_text_with_outline(
                surface=surface,
                font=UI.get_font(18),
                text=lvl_title,
                x=cx,
                y=panel.top + 30,
                text_color=self.MUTED,
                center=True,
                scale=2,
            )
            rule = pygame.Surface((inner_right - inner_left, 2), pygame.SRCALPHA)
            rule.fill((*self.ACCENT, 110))
            surface.blit(rule, (inner_left, panel.top + 48))
            options_y = panel.top + 82
        else:
            options_y = panel.top + 60

        # Gliding selection highlight bar (same feel as ResultScreen)
        target_y = options_y + spacing * self.widget.visible_selected_local_index()
        self._bar_y = target_y if self._bar_y is None else self._bar_y + (target_y - self._bar_y) * 0.35
        bar_w = max(80, inner_right - inner_left + 12)
        bar = pygame.Surface((bar_w, spacing - 8), pygame.SRCALPHA)
        bar.fill((*self.BAR_FILL, self.BAR_ALPHA))
        bar.fill((*self.BAR, 210), (0, 0, 4, bar.get_height()))
        surface.blit(bar, bar.get_rect(center=(cx, round(self._bar_y))))

        # Options list (centered, keeps hit_rects clickable)
        self.widget.render(surface, cx, options_y)

        # Clean bottom-left footer hint
        hint = self.loc.translate("menu.enter_hint") + "  /  ESC " + self.loc.translate("menu.resume")
        if self.can_restart:
            hint += "  /  R " + self.loc.translate("menu.restart")
        UI.render_menu_ui_element(surface, hint, 20, h - 40)

    def _render_backdrop(self, surface: pygame.Surface, blur: bool = True) -> None:
        """The underlying game frame, softly blurred (once) and veiled."""
        if self._underlying and hasattr(self._underlying, "render"):
            underlying = self._underlying
            game_obj = getattr(underlying, "game", None)
            if game_obj is not None:
                setattr(game_obj, "_paused_freeze", True)
            underlying.render(surface)
            if game_obj is not None:
                setattr(game_obj, "_paused_freeze", False)
        size = surface.get_size()
        w, h = size
        if blur and w >= 64 and h >= 64:
            small = pygame.transform.smoothscale(surface, (max(1, w // 6), max(1, h // 6)))
            surface.blit(pygame.transform.smoothscale(small, size), (0, 0))
        if self._veil is None or self._veil.get_size() != size:
            veil = pygame.Surface(size, pygame.SRCALPHA)
            for y in range(0, h, 4):
                veil.fill((*self.VEIL, int(115 + 65 * y / max(1, h))), (0, y, w, 4))
            self._veil = veil
        surface.blit(self._veil, (0, 0))


# ---------------- Additional Menu Sub-States (Issue 12) -----------------


class LevelsState(State):
    """Level select in the unified Card Design System.

    Features chapter tabs across the top with cleared/unlocked progress bars,
    a card-framed level list with gliding selection bar and crisp pixel-art
    status/medal icons on the left, and a preview + medal target card on the
    right.
    """

    living_backdrop = True
    name = "LevelsState"

    VISIBLE_ROWS = 9
    ROW_SPACING = 44
    FADE_OUT = 14  # frames to black before the level starts
    SHAKE = 18  # frames a locked level's preview shakes

    def __init__(self) -> None:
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
        self._thumbs: dict = {}
        self.message: str | None = None
        self.message_timer: float = 0.0
        self.back: BackButton = BackButton(self.loc.translate("menu.back"))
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
        import json

        from scripts.timer import BEST_TIMES_FILE

        try:
            with open(BEST_TIMES_FILE) as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}
        times = {}
        for key, val in data.items():
            t = val.get("time") if isinstance(val, dict) else val
            if isinstance(t, (int, float)):
                times[key] = t
        return times

    def _best_time_ms(self, level) -> int | None:
        t = self.best_times.get(str(level))
        return int(t) if isinstance(t, (int, float)) else None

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
                self.manager.set(GameState())
                return
        if self.message_timer > 0:
            self.message_timer -= dt
            if self.message_timer <= 0:
                self.message = None

    def render(self, surface: pygame.Surface) -> None:
        from scripts.level_info import level_info, level_number, medal_for_time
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
        gold_all = sum(1 for lid in self._all_levels if medal_for_time(lid, self._best_time_ms(lid)) == "gold")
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
        avail_list_h = max(self.ROW_SPACING, left_card.bottom - 22 - list_top)
        self.widget.visible_rows = max(1, min(self.VISIBLE_ROWS, avail_list_h // self.ROW_SPACING))
        self.widget._ensure_visible()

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
            medal = medal_for_time(lvl, best_ms)
            selected = idx == self.widget.selected_index

            # 1. Crisp procedural pixel status icon (replaces downscaled padlock PNG)
            if not unlocked:
                icon = pixel_lock_icon(True, 2)
            elif medal is not None:
                icon = pixel_medal_icon(medal, 2)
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
                surface, code_font, code_txt, left_card.left + 50, ry - code_font.get_height() // 2, code_col, scale=1
            )

            # 3. Right-aligned mini best time
            time_w = 0
            if best_ms is not None:
                t_str = self._best_time_text(lvl)
                time_w = time_font.size(t_str)[0]
                t_col = MEDAL_TEXT_COLORS.get(medal or "none", TEXT_PRIMARY) if medal else TEXT_PRIMARY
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
            name_x = left_card.left + 108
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
                surface, ind_font, "v more", left_card.centerx, left_card.bottom - 12, TEXT_MUTED, center=True, scale=1
            )

        # --- Right Card: Selected Level Preview + Medal Targets ---
        self._play_rect = None
        if self.levels and 0 <= self.widget.selected_index < len(self.levels):
            lvl = self.levels[self.widget.selected_index]
            info = level_info(lvl)
            unlocked = self.progress.is_unlocked(lvl)
            best_ms = self._best_time_ms(lvl)
            medal = medal_for_time(lvl, best_ms)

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
                COIN_GOLD if medal == "gold" else (TEXT_PRIMARY if best_ms is not None else TEXT_LOCKED),
                scale=2,
            )

            # Earned medal pill on right of Row 1
            medal_key = f"levels.medal_{medal or 'none'}"
            medal_lbl = self.loc.translate(medal_key) if best_ms is not None else "NOT CLEARED"
            m_ic = pixel_medal_icon(medal or "none", 2)
            m_col = MEDAL_TEXT_COLORS.get(medal or "none", TEXT_LOCKED)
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

        self.back: BackButton = BackButton(self.loc.translate("menu.back"))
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
        names = list(self._slots(category)[0])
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
        names = [n for n in self._slots(category)[0] if n not in ("Default", "None")]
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

        key = (name, self.settings.selected_skin if name == "Default" else 0)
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
            img = pygame.transform.scale(img, (img.get_width() * scale, img.get_height() * scale))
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
            lo_txt = (
                f"FOCUS: {self.equipped('weapons')} / {self.equipped('gear')}"
                f"   SKIN: {self.equipped('skins')}   PASS: x{passes}"
            )
            lo_font = UI.get_font(12)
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

        y = stage_rect.bottom + 14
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
                pygame.draw.rect(surface, fill_col, pr, border_radius=2)
                pygame.draw.rect(surface, (14, 18, 28), pr, width=1, border_radius=2)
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
        for line in wrap_text(desc_font, text, card.w - 48)[:2]:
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


class OptionsState(State):
    living_backdrop = True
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
        self.widget = ScrollableListWidget([], visible_rows=7, spacing=self.ROW_SPACING, font_size=26)
        self.back: BackButton = BackButton(self.loc.translate("menu.back"))
        self.request_back = False
        self.enter = False
        self._panel_cache: dict = {}
        self._bar_y: float | None = None
        self._refresh_options()

    def pointer_widgets(self):
        return (self.widget,)

    def pointer_activate(self, widget, button: int) -> None:
        """Left click steps the value forward, right click back (like the arrow keys)."""
        self.handle_actions(["options_right" if button == 1 else "options_left"])

    def handle_actions(self, actions: Sequence[str]) -> None:
        from scripts.settings import CAMERA_STYLES, CAMERA_ZOOMS

        for a in actions:
            if a == "menu_up":
                self.widget.move_up()
            elif a == "menu_down":
                self.widget.move_down()
            elif a in ("menu_back", "menu_quit"):
                self.request_back = True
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
                    # Toggle mode
                    current = self.settings.ghost_mode
                    self.settings.ghost_mode = "last" if current == "best" else "best"
                elif idx == 4:
                    step = -1 if a == "options_left" else 1
                    i = CAMERA_STYLES.index(self.settings.camera_style)
                    self.settings.camera_style = CAMERA_STYLES[(i + step) % len(CAMERA_STYLES)]
                elif idx == 5:
                    from scripts.web_runtime import is_web

                    if not is_web():
                        # app.py switches the window when the setting changes
                        self.settings.fullscreen = not self.settings.fullscreen
                elif idx == 6:
                    step = -1 if a == "options_left" else 1
                    i = CAMERA_ZOOMS.index(self.settings.camera_zoom)
                    self.settings.camera_zoom = CAMERA_ZOOMS[(i + step) % len(CAMERA_ZOOMS)]

    @staticmethod
    def _apply_audio_volumes() -> None:
        try:
            from scripts.audio_service import AudioService

            AudioService.get().apply_volumes()
        except Exception:  # pragma: no cover - headless/no-mixer safe
            pass

    def _refresh_options(self) -> None:
        ghosts_status = (
            self.loc.translate("options.on") if self.settings.ghost_enabled else self.loc.translate("options.off")
        )
        from scripts.web_runtime import is_web

        fs_web = is_web()
        self.widget.options = [
            self.loc.translate("options.music_volume", int(round(self.settings.music_volume * 100))),
            self.loc.translate("options.sound_volume", int(round(self.settings.sound_volume * 100))),
            self.loc.translate("options.ghosts", ghosts_status),
            self.loc.translate("options.ghost_mode", self.settings.ghost_mode.upper()),
            self.loc.translate("options.camera", self.settings.camera_style.upper()),
            self.loc.translate(
                "options.fullscreen",
                (
                    "BROWSER"
                    if fs_web
                    else (
                        self.loc.translate("options.on")
                        if self.settings.fullscreen
                        else self.loc.translate("options.off")
                    )
                ),
            ),
            self.loc.translate("options.camera_zoom", self.settings.camera_zoom.upper()),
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
        from scripts.web_runtime import is_web

        on_txt = self.loc.translate("options.on").strip()
        off_txt = self.loc.translate("options.off").strip()
        fs_web = is_web()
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
                "text": "BROWSER" if fs_web else (on_txt if self.settings.fullscreen else off_txt),
                "active": False if fs_web else bool(self.settings.fullscreen),
            },
            {
                "label": "Camera Zoom",
                "kind": "pill",
                "text": self.settings.camera_zoom.upper(),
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
        bar = pygame.Surface((bar_w, spacing - 8), pygame.SRCALPHA)
        bar.fill((*self.BAR_FILL, self.BAR_ALPHA))
        bar.fill((*self.BAR, 210), (0, 0, 4, bar.get_height()))
        surface.blit(bar, bar.get_rect(center=(cx, round(self._bar_y))))

        label_font = UI.get_font(24)
        val_font = UI.get_font(20)
        self.widget.clear_hit_rects()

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
                pygame.draw.rect(surface, (20, 28, 44), track, border_radius=3)
                fill_w = round(track.w * val)
                if fill_w > 0:
                    fill_col = self.BAR if is_sel else self.ACCENT
                    pygame.draw.rect(
                        surface,
                        fill_col,
                        pygame.Rect(track.x, track.y, fill_w, track.h),
                        border_radius=3,
                    )
                # Subtle 10% step ticks
                for step in range(1, 10):
                    tx = track.x + round(track.w * step / 10)
                    pygame.draw.line(surface, (8, 12, 24), (tx, track.y + 2), (tx, track.bottom - 3))
                pygame.draw.rect(surface, (*self.ACCENT, 180), track, width=2, border_radius=3)
            else:
                pill_text = row["text"]
                pill_w = max(164, val_font.size(pill_text)[0] + 34)
                pill_h = 34
                pill_rect = pygame.Rect(inner_right - 18 - pill_w, ry - pill_h // 2, pill_w, pill_h)
                pill_surf = pygame.Surface(pill_rect.size, pygame.SRCALPHA)
                bg_col = self.PILL_ON_BG if row["active"] else self.PILL_OFF_BG
                pygame.draw.rect(pill_surf, bg_col, pill_surf.get_rect(), border_radius=5)
                edge_col = (*self.BAR, 230) if is_sel else (*self.ACCENT, 160)
                pygame.draw.rect(pill_surf, edge_col, pill_surf.get_rect(), width=2, border_radius=5)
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
        UI.render_menu_ui_element(surface, "Left/Right or Click to change", w - 20, h - 40, align="right")


class ResultScreen(State):
    """The screen after a run (LevelCompleteState, GameOverState).

    It fades in from black over the world as the run ended, blurred and
    graded. A header comes down from above, a panel with the run's numbers
    rises, and the options come last. A choice fades to black before the
    next state starts, and the music follows it.

    Input is ignored for a moment after it appears, so a key held from the
    level does not pick an option. A select before everything is in shows
    it all at once instead of picking. Esc picks "Menu".
    """

    # Frames of the screen's intro and outro
    INPUT_DELAY = 20
    FADE_IN = 16
    OPTIONS = (38, 56)  # the options fade in
    INTRO = 56
    FADE_OUT = 18
    ROW = 52  # px between the panel's rows
    PANEL_TOP = -118  # the panel's top, from the screen's middle
    # Colours
    ACCENT = (68, 157, 209)  # the panel's frame and line
    BAR = (221, 110, 66)  # the selected option's edge, and the band behind it
    BAR_FILL: tuple[int, int, int] | None = None  # the band's colour, if not BAR's
    BAR_ALPHA = 48
    VEIL = (6, 8, 18)  # over the backdrop, darker toward the bottom
    VEIL_ALPHA = (95, 75)  # the veil's alpha at the top, and how much it adds to the bottom
    MUTED = (150, 175, 200)  # the rows' labels
    PANEL = (8, 12, 24, 200)  # the panel's fill

    def __init__(self, level, options_keys: list[str], backdrop=None) -> None:
        from scripts.localization import LocalizationService
        from scripts.ui import UI

        self.loc = LocalizationService.get()
        self.level = level
        self.backdrop = backdrop  # the world as the run ended (GameState), window sized
        self.bg: pygame.Surface | None = None
        if backdrop is None:
            try:
                self.bg = pygame.image.load("data/images/background-big.png")
            except Exception:  # pragma: no cover - asset optional in tests
                pass
        self._ui = UI
        self.options_keys = options_keys
        self.widget = ScrollableListWidget(
            [self.loc.translate(k) for k in options_keys], visible_rows=len(options_keys), spacing=46, font_size=30
        )
        self.enter = False
        self._age = 0
        self._leaving: int | None = None  # frames since an option was picked
        self._choice: str | None = None
        self._cache: dict = {}
        self._backdrop: pygame.Surface | None = None  # the backdrop graded, once per size
        self._black: pygame.Surface | None = None
        self._layer: pygame.Surface | None = None
        self._bar_y: float | None = None  # the selection bar glides to the selected option
        self._options_y = 0  # the first option's middle (render)
        self._row_ys: list[int] = []

    @property
    def accepts_input(self) -> bool:
        return self._age >= self.INPUT_DELAY and self._leaving is None

    @property
    def intro_done(self) -> bool:
        return self._age >= self.INTRO

    def pointer_widgets(self):
        return (self.widget,) if self.intro_done else ()

    def handle_actions(self, actions: Sequence[str]) -> None:
        if not self.accepts_input:
            return
        for act in actions:
            if act == "menu_up":
                self.widget.move_up()
            elif act == "menu_down":
                self.widget.move_down()
            elif act == "menu_select":
                self.enter = True
            elif act in ("menu_quit", "menu_back") and "level_complete.menu" in self.options_keys:
                self.widget.selected_index = self.options_keys.index("level_complete.menu")
                self.enter = True

    # Sound ------------------------------------------------------------
    @staticmethod
    def _audio():
        import os

        if os.environ.get("NINJA_GAME_TESTING") == "1":
            return None
        try:
            from scripts.audio_service import AudioService

            return AudioService.get()
        except Exception:  # pragma: no cover - audio optional
            return None

    def _sound(self, name: str, volume: float = 1.0) -> None:
        audio = self._audio()
        if audio is not None:
            audio.play(name, volume=volume)

    def on_enter(self, previous: "State | None") -> None:
        audio = self._audio()
        if audio is not None:
            audio.set_wall_slide(False)
            audio.set_underwater(False)

    # Update -----------------------------------------------------------
    def update(self, dt: float) -> None:
        self._age += 1
        audio = self._audio()
        if audio is not None:
            audio.update()  # the music's dim eases here (no GameState runs)
        self._tick()

        if self.enter:
            self.enter = False
            if not self.intro_done:
                self._age = max(self._age, self.INTRO)  # show it all at once
            elif self._leaving is None:
                self._choice = self.options_keys[self.widget.selected_index]
                self._leaving = 0
                if audio is not None:
                    # into a level the music fades out (it comes back there); to the menu it comes back up
                    audio.dim_music(1.0 if self._choice == "level_complete.menu" else 0.0, self.FADE_OUT)

        if self._leaving is not None:
            self._leaving += 1
            if self._leaving >= self.FADE_OUT and self.manager:
                self._leave(self._choice)

    def _tick(self) -> None:
        """A frame of the screen's own effects and sounds."""

    def _leave(self, choice: str | None) -> None:
        """Start what `choice` picked."""
        raise NotImplementedError

    # Drawing helpers --------------------------------------------------
    def _phase(self, start: float, length: float) -> float:
        from scripts.transitions import clamp01

        return clamp01((self._age - start) / length)

    def _label(self, text: str, size: int, color, outline: int = 3, edge=(0, 0, 0)) -> pygame.Surface:
        """`text` in the menu font with an outline in `edge` (cached)."""
        key = (text, size, tuple(pygame.Color(color)), outline, tuple(pygame.Color(edge)))
        surf = self._cache.get(key)
        if surf is None:
            font = self._ui.get_font(size)
            base = font.render(text, True, color)
            shade = font.render(text, True, edge)
            pad = outline + 1
            surf = pygame.Surface((base.get_width() + 2 * pad, base.get_height() + 2 * pad), pygame.SRCALPHA)
            for ox in (-outline, 0, outline):
                for oy in (-outline, 0, outline):
                    if ox or oy:
                        surf.blit(shade, (pad + ox, pad + oy))
            surf.blit(base, (pad, pad))
            self._cache[key] = surf
        return surf

    @staticmethod
    def _put(surface, label: pygame.Surface, pos, anchor: str = "center", alpha: float = 1.0):
        """Blit `label` with its `anchor` at `pos`; the rect drawn on, or None."""
        if alpha <= 0:
            return None
        rect = label.get_rect(**{anchor: (round(pos[0]), round(pos[1]))})
        if alpha < 1:
            label = label.copy()
            label.set_alpha(round(255 * alpha))
        return surface.blit(label, rect)

    def _grade(self, picture: pygame.Surface) -> pygame.Surface:
        """The backdrop's look (a game over drains it to grey)."""
        return picture

    def _backdrop_for(self, size) -> pygame.Surface:
        """The world as the run ended, graded, blurred and veiled (built once per size)."""
        if self._backdrop is not None and self._backdrop.get_size() == size:
            return self._backdrop
        w, h = size
        src = self.backdrop
        if src is None:
            src = pygame.transform.scale(self.bg, size) if self.bg is not None else pygame.Surface(size)
        elif src.get_size() != size:
            src = pygame.transform.scale(src, size)
        src = self._grade(src)
        # A soft blur: down to a small picture and back up, smoothly
        small = pygame.transform.smoothscale(src, (max(1, w // 6), max(1, h // 6)))
        small = pygame.transform.smoothscale(small, (max(1, w // 14), max(1, h // 14)))
        out = opaque_surface(size)
        out.blit(pygame.transform.smoothscale(small, size), (0, 0))
        # Darker toward the bottom, where the text stands
        veil = pygame.Surface(size, pygame.SRCALPHA)
        for y in range(0, h, 4):
            veil.fill((*self.VEIL, int(self.VEIL_ALPHA[0] + self.VEIL_ALPHA[1] * y / h)), (0, y, w, 4))
        out.blit(veil, (0, 0))
        self._backdrop = out
        return out

    def _panel(self, size) -> tuple[pygame.Surface, pygame.Surface]:
        """The panel and its shadow (cached)."""
        key = ("panel", size)
        if key not in self._cache:
            card = pygame.Surface(size, pygame.SRCALPHA)
            card.fill(self.PANEL)
            pygame.draw.rect(card, (*self.ACCENT, 150), card.get_rect().inflate(-12, -12), 2)
            shadow = pygame.Surface(size, pygame.SRCALPHA)
            shadow.fill((0, 0, 0, 90))
            self._cache[key] = (card, shadow)
        return self._cache[key]

    def _coin(self, height: int) -> pygame.Surface | None:
        key = ("coin", height)
        if key not in self._cache:
            try:
                img = pygame.image.load("data/images/collectables/coin/0.png").convert_alpha()
                self._cache[key] = pygame.transform.scale(img, (img.get_width() * height // img.get_height(), height))
            except Exception:  # pragma: no cover - asset optional
                self._cache[key] = None
        return self._cache[key]

    # Render -----------------------------------------------------------
    def _render_header(self, surface, cx: int, cy: int) -> None:
        """The title and the level's name above the panel."""
        raise NotImplementedError

    def _rows(self) -> list[dict]:
        """The panel's rows: label (string key), value (text), color, and
        optionally alpha, scale (a punch) and coin (an icon before the value)."""
        return []

    def _render_extras(self, surface, panel: pygame.Rect) -> None:
        """Whatever the screen draws over the panel (a badge, confetti)."""

    def _render_chapter_and_name(self, surface, cx: int, cy: int, chapter_color, name_color) -> None:
        from scripts.level_info import level_name
        from scripts.transitions import card_lines, ease_out_cubic

        small, _ = card_lines(self.level)
        if small:
            k = self._phase(8, 16)
            self._put(
                surface,
                self._label(small, 15, chapter_color, 2),
                (cx, cy - 268 + 10 * (1 - k)),
                alpha=ease_out_cubic(k),
            )
        k = ease_out_cubic(self._phase(10, 18))
        self._put(surface, self._label(level_name(self.level), 40, name_color), (cx, cy - 160 + 12 * (1 - k)), alpha=k)

    def render(self, surface: pygame.Surface) -> None:
        from scripts.transitions import clamp01, ease_in_cubic, ease_out_cubic

        size = surface.get_size()
        w, h = size
        cx, cy = w // 2, h // 2

        surface.blit(self._backdrop_for(size), (0, 0))
        self._render_header(surface, cx, cy)

        # The panel rises
        rows = self._rows()
        spacing = self.widget.spacing
        k = ease_out_cubic(self._phase(10, 20))
        height = 116 + self.ROW * len(rows) + spacing * (len(self.options_keys) - 1)
        panel = pygame.Rect(0, 0, min(540, w - 60), height)
        panel.midtop = (cx, round(cy + self.PANEL_TOP + 16 * (1 - k)))
        if k > 0:
            card, shadow = self._panel(panel.size)
            card.set_alpha(round(255 * k))
            shadow.set_alpha(round(255 * k))
            surface.blit(shadow, panel.move(8, 8))
            surface.blit(card, panel)

        # Its rows
        left, right = panel.left + 44, panel.right - 44
        rows_alpha = ease_out_cubic(self._phase(14, 14))
        y = panel.top + 52
        self._row_ys = []
        for row in rows:
            self._row_ys.append(y)
            alpha = rows_alpha * row.get("alpha", 1.0)
            self._put(
                surface, self._label(self.loc.translate(row["label"]), 30, self.MUTED), (left, y), "midleft", rows_alpha
            )
            value = self._label(row["value"], 30, row.get("color", (255, 255, 255)))
            scale = row.get("scale", 1.0)
            if scale != 1.0:
                value = pygame.transform.scale(
                    value, (round(value.get_width() * scale), round(value.get_height() * scale))
                )
            drawn = self._put(surface, value, (right, y), "midright", alpha)
            icon = self._coin(22) if row.get("coin") else None
            if drawn is not None and icon is not None:
                self._put(surface, icon, (drawn.left - 6, y), "midright", alpha)
            y += self.ROW

        # A line, then the options over a bar that glides to the selected one
        y -= 12
        if rows_alpha > 0:
            line = pygame.Surface((right - left, 2), pygame.SRCALPHA)
            line.fill((*self.ACCENT, round(110 * rows_alpha)))
            surface.blit(line, (left, y))
        opt_alpha = ease_out_cubic(self._phase(self.OPTIONS[0], self.OPTIONS[1] - self.OPTIONS[0]))
        options_y = y + 40
        self._options_y = options_y
        if opt_alpha > 0:
            target = options_y + spacing * self.widget.visible_selected_local_index()
            self._bar_y = target if self._bar_y is None else self._bar_y + (target - self._bar_y) * 0.35
            bar = pygame.Surface((right - left + 24, spacing - 8), pygame.SRCALPHA)
            bar.fill((*(self.BAR_FILL or self.BAR), round(self.BAR_ALPHA * opt_alpha)))
            bar.fill((*self.BAR, round(200 * opt_alpha)), (0, 0, 4, bar.get_height()))
            surface.blit(bar, bar.get_rect(midleft=(left - 12, round(self._bar_y))))
        if opt_alpha >= 1:
            self.widget.render(surface, cx, options_y)
        elif opt_alpha > 0:
            if self._layer is None or self._layer.get_size() != size:
                self._layer = pygame.Surface(size, pygame.SRCALPHA)
            self._layer.fill((0, 0, 0, 0))
            self.widget.render(self._layer, cx, options_y)
            self._layer.set_alpha(round(255 * opt_alpha))
            surface.blit(self._layer, (0, 0))

        self._render_extras(surface, panel)

        if self.intro_done:
            self._ui.render_menu_ui_element(surface, self.loc.translate("menu.enter_hint"), 20, h - 40)

        # Black: fading in from the run's end, out to what comes next
        dark = 1 - ease_out_cubic(self._phase(0, self.FADE_IN))
        if self._leaving is not None:
            dark = max(dark, ease_in_cubic(clamp01(self._leaving / self.FADE_OUT)))
        if dark > 0:
            if self._black is None or self._black.get_size() != size:
                self._black = pygame.Surface(size)
            self._black.set_alpha(round(255 * dark))
            surface.blit(self._black, (0, 0))

    @staticmethod
    def _fmt(ms: float) -> str:
        ms = int(ms)
        return f"{(ms // 60000) % 60:02}:{(ms // 1000) % 60:02}.{ms % 1000 // 10:02}"


class LevelCompleteState(ResultScreen):
    """The level is cleared: its time, the best time and the coins, then what next.

    Over the world as it stood at the flag. The time counts up, and a new
    best time pops in with confetti.
    """

    name = "LevelCompleteState"
    COUNT = (18, 46)  # the time counts up between these frames
    VERDICT = 50  # the new-best badge (or the best line) comes in

    def __init__(
        self,
        current_level,
        next_level,
        time_str,
        best_time_str,
        new_best=False,
        old_best_str=None,
        time_ms=None,
        old_best_ms=None,
        coins=0,
        clear_bonus=0,
        backdrop=None,
    ):
        keys = (["level_complete.next_level"] if next_level else []) + ["level_complete.replay", "level_complete.menu"]
        super().__init__(current_level, keys, backdrop)
        self.current_level = current_level
        self.next_level = next_level
        self.time_str = time_str
        self.best_time_str = best_time_str
        self.new_best = new_best
        self.old_best_str = old_best_str
        self.time_ms = time_ms
        self.old_best_ms = old_best_ms
        self.coins = max(0, int(coins or 0))
        self.clear_bonus = max(0, int(clear_bonus or 0))
        self._verdict_shown = False
        self._burst = False
        self._confetti: list[list] = []
        self._rand = __import__("random").Random()  # looks only: never the game's seeded RNG
        self._link_hits: list[tuple[pygame.Rect, str]] = []
        self._hover_pos: tuple[int, int] | None = None

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        from scripts.web_runtime import open_url

        for e in events:
            if e.type == pygame.MOUSEMOTION:
                self._hover_pos = e.pos
            elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1 and self.intro_done:
                for rect, url in self._link_hits:
                    if rect.collidepoint(e.pos):
                        self._sound("menu_select")
                        open_url(url)
                        return

    def _tick(self) -> None:
        start, end = self.COUNT
        if start <= self._age < end and (self._age - start) % 3 == 0:
            self._sound("menu_move", 0.35)
        elif self._age == end:
            self._sound("coin")
        if self._age >= self.VERDICT and not self._verdict_shown:
            self._verdict_shown = True
            if self.new_best:
                self._sound("checkpoint")
                self._burst = True
        for bit in self._confetti:
            bit[2] *= 0.985
            bit[3] = bit[3] * 0.985 + 0.12
            bit[0] += bit[2]
            bit[1] += bit[3]
            bit[6] += bit[7]
            bit[8] -= 1
        self._confetti = [b for b in self._confetti if b[8] > 0]

    def _leave(self, choice) -> None:
        manager = self.manager
        if manager is None:
            return
        if choice == "level_complete.next_level":
            from scripts.settings import settings

            settings.selected_level = self.next_level
            manager.set(GameState())
        elif choice == "level_complete.replay":
            manager.set(fresh_game_state(self.current_level))
        else:
            manager.set(MenuState())

    def _render_header(self, surface, cx, cy) -> None:
        from scripts.transitions import GOLD, clamp01, ease_out_back

        k = self._phase(4, 22)
        title = self._label(self.loc.translate("level_complete.title"), 50, GOLD)
        self._put(surface, title, (cx, cy - 222 - 70 * (1 - ease_out_back(k))), alpha=clamp01(k * 3))
        self._render_chapter_and_name(surface, cx, cy, GOLD, self._ui.PM_COLOR)

    def _rows(self) -> list[dict]:
        from scripts.transitions import GOLD, ease_out_cubic

        age = self._age
        start, end = self.COUNT
        if self.time_ms is not None and age < end:
            time_text = self._fmt(self.time_ms * ease_out_cubic(self._phase(start, end - start)))
        else:
            time_text = self.time_str
        verdict = age >= self.VERDICT
        if self.new_best:
            best = {"value": self.best_time_str if verdict else (self.old_best_str or "--:--:--")}
        else:
            best = {"value": self.best_time_str, "alpha": ease_out_cubic(self._phase(self.VERDICT - 6, 10))}
        rows = [
            {
                "label": "level_complete.time_label",
                "value": time_text,
                "color": GOLD if self.new_best and verdict else (255, 255, 255),
                "scale": 1 + 0.18 * (1 - self._phase(end, 10)) if age >= end else 1.0,
            },
            {"label": "level_complete.best_label", **best},
            {
                "label": "level_complete.coins_label",
                "value": f"+{self.coins}" if self.coins else "0",
                "color": GOLD if self.coins else (255, 255, 255),
                "coin": True,
            },
        ]
        if self.clear_bonus > 0:
            rows.append(
                {
                    "label": "level_complete.bonus_label",
                    "value": f"+{self.clear_bonus}",
                    "color": GOLD,
                    "coin": True,
                }
            )
        return rows

    def _render_extras(self, surface, panel) -> None:
        import math

        from scripts.transitions import ease_out_back, ease_out_cubic

        w, h = surface.get_size()
        # The new-best badge pops in beside the time (on the panel's corner
        # where the window is too narrow)
        if self.new_best and self._age >= self.VERDICT and self._row_ys:
            scale = max(0.01, ease_out_back(self._phase(self.VERDICT, 14), 3.0))
            badge = self._badge(self.loc.translate("level_complete.new_best_badge"))
            bw, bh = round(badge.get_width() * scale), round(badge.get_height() * scale)
            pos = (panel.right + 28 + badge.get_width() // 2, self._row_ys[0])
            if pos[0] + badge.get_width() // 2 > w - 10:
                pos = (panel.right - badge.get_width() // 2, panel.top - 6)
            surface.blit(pygame.transform.scale(badge, (bw, bh)), badge.get_rect(size=(bw, bh), center=pos))
            if self._burst:
                self._burst = False
                self._spawn_confetti(pos, h / 720)
            if self.time_ms is not None and self.old_best_ms not in (None, float("inf")):
                gain = self._label(f"-{(self.old_best_ms - self.time_ms) / 1000:.2f}s", 15, (120, 230, 140), 2)
                self._put(surface, gain, (pos[0], pos[1] + 38), alpha=ease_out_cubic(self._phase(self.VERDICT + 6, 10)))

        for x, y, _vx, _vy, color, bit, spin, _spin_v, life in self._confetti:
            rect = pygame.Rect(0, 0, max(1, round(bit * abs(math.cos(spin)))), round(bit))
            rect.center = (round(x), round(y))
            if life > 15 or life % 2:
                surface.fill(color, rect)

        if self.intro_done and w >= 640:
            from scripts.menu_theme import community_links, draw_link_pills

            self._link_hits = draw_link_pills(
                surface,
                community_links(),
                right=w - 20,
                bottom=h - 14,
                hover_pos=self._hover_pos,
            )
        else:
            self._link_hits = []

    def _spawn_confetti(self, origin, scale: float) -> None:
        import math

        colors = [(255, 214, 102), (255, 255, 255), (68, 157, 209), (221, 110, 66), (120, 220, 140)]
        rand = self._rand
        for _ in range(70):
            angle = -math.pi / 2 + rand.uniform(-1.2, 1.2)
            speed = rand.uniform(3, 9)
            self._confetti.append(
                [
                    origin[0],
                    origin[1],
                    math.cos(angle) * speed,
                    math.sin(angle) * speed,
                    rand.choice(colors),
                    rand.uniform(5, 9) * scale,
                    rand.uniform(0, math.tau),
                    rand.uniform(0.15, 0.35),
                    rand.randint(60, 110),
                ]
            )

    def _badge(self, text: str) -> pygame.Surface:
        key = ("badge", text)
        surf = self._cache.get(key)
        if surf is None:
            label = self._ui.get_font(30).render(text, True, (40, 24, 0))
            surf = pygame.Surface((label.get_width() + 32, label.get_height() + 16), pygame.SRCALPHA)
            surf.fill((0, 0, 0))
            surf.fill((255, 214, 102), surf.get_rect().inflate(-6, -6))
            surf.fill((255, 236, 170), (3, 3, surf.get_width() - 6, 3))
            surf.blit(label, label.get_rect(center=surf.get_rect().center))
            self._cache[key] = surf
        return surf


class GameOverState(ResultScreen):
    """The last life is gone: try the level again or go to the menu.

    Over the world as it stood at the last death, faded and washed in the
    game's cyan. "Game Over" falls in letter by letter, each with a thud; the
    panel shows how long the run lasted and what it collected.

    The subtitle cheers the player on, by how far the run got (so close, past
    halfway, or one of a few kind words). Beside "Try Again" the ninja lies
    dizzy, then gets back up, ready to go again, and hops off on a retry.
    """

    name = "GameOverState"
    # Only the title is red; the rest wears the game's own colours, as the
    # level-complete screen does (its blue frame, orange bar, sky-blue labels)
    RED = (220, 40, 40)
    DEPTH = (8, 44, 66)  # the title's drop shadow: the backdrop's cyan, deep
    VEIL = (10, 70, 105)  # the game's cyan, deepened
    VEIL_ALPHA = (60, 80)
    PANEL = (10, 36, 56, 215)  # deep teal, not black, over the cyan
    BAR_FILL = (150, 215, 245)  # a light band: orange over teal turns to mud
    BAR_ALPHA = 40
    MUTED = (160, 205, 230)
    CHAPTER = (160, 205, 230)
    NAME = (255, 248, 235)
    SUBTITLE = (205, 235, 250)
    LETTERS = 6  # frame the first letter starts falling
    LETTER_GAP = 3  # frames between letters
    LETTER_FALL = 18
    PANEL_TOP = -96  # (room for the subtitle)
    CLOSE = 0.8  # this far to the flag is "so close"
    HALFWAY = 0.5
    CHEERS = ("game_over.subtitle", "game_over.cheer_1", "game_over.cheer_2", "game_over.cheer_3")
    _last_cheer: str | None = None  # never the same kind word twice in a row
    # The ninja beside "Try Again" (frames since the options start to come in)
    NINJA_SCALE = 3
    NINJA_DOWN = 34  # lies dizzy
    NINJA_TUCK = 8  # pulls its knees in
    NINJA_HOP = 12  # pops up
    NINJA_LAND = 8  # lands with a squash

    def __init__(self, level, time_ms=None, coins=0, best_time_str=None, backdrop=None, progress=None) -> None:
        super().__init__(level, ["game_over.retry", "level_complete.menu"], backdrop)
        self.time_ms = time_ms
        self.coins = max(0, int(coins or 0))
        self.best_time_str = best_time_str
        self.progress = progress
        self.subtitle = self._cheer(progress)
        self._ninja: dict | None = None  # the skin's poses, scaled (loaded on first draw)

    @classmethod
    def _cheer(cls, progress) -> str:
        """The subtitle: how far the run got, or a kind word."""
        import random

        from scripts.localization import LocalizationService

        loc = LocalizationService.get()
        if progress is not None and progress >= cls.CLOSE:
            return loc.translate("game_over.so_close", min(99, round(progress * 100)))
        if progress is not None and progress >= cls.HALFWAY:
            return loc.translate("game_over.halfway")
        pool = [k for k in cls.CHEERS if k != GameOverState._last_cheer] or list(cls.CHEERS)
        key = random.Random().choice(pool)  # looks only: never the game's seeded RNG
        GameOverState._last_cheer = key
        return loc.translate(key)

    def _letters(self) -> list[tuple[int, str]]:
        """(index, letter) of the title's letters that fall (no spaces)."""
        return [(i, c) for i, c in enumerate(self.loc.translate("game_over.title")) if not c.isspace()]

    def _tick(self) -> None:
        # A thud as each letter lands (an ease-out bounce first touches down at ~36 %)
        land = round(self.LETTER_FALL * 0.36)
        for n, _ in enumerate(self._letters()):
            if self._age == self.LETTERS + n * self.LETTER_GAP + land:
                self._sound("land", 0.55)
        # The ninja's hop up and its landing
        t = self._age - self.OPTIONS[0]
        if t == self.NINJA_DOWN + self.NINJA_TUCK:
            self._sound("jump", 0.3)
        elif t == self.NINJA_DOWN + self.NINJA_TUCK + self.NINJA_HOP:
            self._sound("land", 0.35)
        if self._leaving == 1 and self._choice == "game_over.retry":
            self._sound("jump", 0.4)

    def _leave(self, choice) -> None:
        manager = self.manager
        if manager is None:
            return
        if choice == "game_over.retry":
            manager.set(fresh_game_state(self.level))
        else:
            manager.set(MenuState())

    def _grade(self, picture):
        from scripts.transitions import GameOverOutro

        # Faded toward grey and washed in the game's cyan, not drained of colour
        out = pygame.transform.grayscale(picture)
        out.fill(GameOverOutro.TINT, special_flags=pygame.BLEND_MULT)
        picture = picture.copy()
        picture.set_alpha(80)
        out.blit(picture, (0, 0))
        return out

    def _render_header(self, surface, cx, cy) -> None:
        from scripts.transitions import ease_out_bounce

        text = self.loc.translate("game_over.title")
        font = self._ui.get_font(50)
        left = cx - font.size(text)[0] // 2
        y = cy - 222
        for n, (i, letter) in enumerate(self._letters()):
            k = self._phase(self.LETTERS + n * self.LETTER_GAP, self.LETTER_FALL)
            if k <= 0:
                continue
            x = left + font.size(text[:i])[0]
            drop = 150 * (1 - ease_out_bounce(k))
            alpha = min(1.0, k * 5)
            # A drop shadow on the ground that darkens as its letter comes down onto it
            shadow = self._label(letter, 50, self.DEPTH, 3, self.DEPTH)
            self._put(surface, shadow, (x - 4, y + 6), "midleft", 0.8 * min(1.0, k * 2.8) ** 2)
            self._put(surface, self._label(letter, 50, self.RED), (x - 4, y - drop), "midleft", alpha)
        self._render_chapter_and_name(surface, cx, cy, self.CHAPTER, self.NAME)
        k = self._phase(16, 14)
        self._put(
            surface,
            self._label(self.subtitle, 15, self.SUBTITLE, 2),
            (cx, cy - 118),
            alpha=k,
        )

    def _rows(self) -> list[dict]:
        return [
            {
                "label": "level_complete.time_label",
                "value": self._fmt(self.time_ms) if self.time_ms is not None else "--:--:--",
            },
            {"label": "level_complete.best_label", "value": self.best_time_str or "--:--:--"},
            {
                "label": "level_complete.coins_label",
                "value": f"+{self.coins}" if self.coins else "0",
                "color": (255, 214, 102) if self.coins else (255, 255, 255),
                "coin": True,
            },
        ]

    # The ninja -------------------------------------------------------------
    def _poses(self) -> dict:
        """The equipped skin's poses, scaled up (black is see-through, as in the game)."""
        if self._ninja is None:
            from scripts.collectableManager import CollectableManager as CM
            from scripts.settings import settings

            idx = getattr(settings, "selected_skin", 0)
            skin = CM.SKIN_PATHS[idx] if isinstance(idx, int) and 0 <= idx < len(CM.SKIN_PATHS) else "default"
            poses: dict = {}
            for name, files in (
                ("idle", [f"idle/{i:02}" for i in range(22)]),
                ("tuck", ["tuck/0"]),
                ("jump", ["jump/0"]),
            ):
                frames = []
                for f in files:
                    try:
                        img = pygame.image.load(f"data/images/entities/player/{skin}/{f}.png").convert()
                    except Exception:  # pragma: no cover - asset optional
                        continue
                    img.set_colorkey((0, 0, 0))
                    frames.append(pygame.transform.scale_by(img, self.NINJA_SCALE))
                poses[name] = frames
            if poses.get("idle"):
                # Flat on its back: the standing pose turned over
                poses["down"] = [pygame.transform.rotate(poses["idle"][0], 90)]
            self._ninja = poses
        return self._ninja

    def _render_extras(self, surface, panel) -> None:
        import math

        from scripts.transitions import ease_out_cubic

        poses = self._poses()
        if not poses.get("idle"):
            return
        alpha = ease_out_cubic(self._phase(self.OPTIONS[0], self.OPTIONS[1] - self.OPTIONS[0]))
        if alpha <= 0:
            return
        t = self._age - self.OPTIONS[0]
        up = self.NINJA_DOWN + self.NINJA_TUCK  # the hop starts
        landed = up + self.NINJA_HOP
        ground = self._options_y + self.widget.spacing // 2 - 4  # the bottom of "Try Again"'s band
        x = panel.left + 84
        lift, sx, sy = 0.0, 1.0, 1.0
        stars = False
        if self._leaving is not None and self._choice == "game_over.retry":
            # Off it goes, back into the level
            k = self._leaving / self.FADE_OUT
            pose, lift = (poses["jump"] or poses["idle"])[0], 60 * k * (2 - k)
            x += 40 * k
        elif t < self.NINJA_DOWN:
            pose, stars = poses["down"][0], True
        elif t < up:
            pose = poses["tuck"][0] if poses.get("tuck") else poses["idle"][0]
        elif t < landed:
            k = (t - up) / self.NINJA_HOP
            pose, lift = (poses["jump"] or poses["idle"])[0], 26 * math.sin(math.pi * k)
            sx, sy = 0.9, 1.1  # stretched in the air
        else:
            frames = poses["idle"]
            pose = frames[(t - landed) // 6 % len(frames)]
            k = (t - landed) / self.NINJA_LAND
            if k < 1:  # the squash of the landing, springing back
                squash = 0.22 * (1 - k) * math.cos(k * math.pi * 1.5)
                sx, sy = 1 + squash, 1 - squash
        if (sx, sy) != (1.0, 1.0):
            pose = pygame.transform.scale(pose, (round(pose.get_width() * sx), round(pose.get_height() * sy)))
        rect = pose.get_rect(midbottom=(round(x), round(ground - lift)))
        if alpha < 1:
            pose = pose.copy()
            pose.set_alpha(round(255 * alpha))
        # A soft shadow on the ground, smaller as it rises
        shadow_w = max(6, round(30 * (1 - min(lift, 40) / 60)))
        shade = pygame.Surface((shadow_w, 6), pygame.SRCALPHA)
        pygame.draw.ellipse(shade, (0, 0, 0, round(80 * alpha)), shade.get_rect())
        surface.blit(shade, shade.get_rect(center=(round(x), round(ground))))
        surface.blit(pose, rect)
        if stars:  # dizzy: three little stars circling over its head
            head = (rect.left + 12, rect.top - 8)
            for n in range(3):
                a = self._age * 0.12 + n * 2.094
                px, py = head[0] + 16 * math.cos(a), head[1] + 6 * math.sin(a)
                size = 4 if math.sin(a) > 0 else 3  # nearer stars are bigger
                color = (255, 226, 120, round(255 * alpha))
                star = pygame.Surface((2 * size + 1, 2 * size + 1), pygame.SRCALPHA)
                pygame.draw.line(star, color, (size, 0), (size, 2 * size))
                pygame.draw.line(star, color, (0, size), (2 * size, size))
                surface.blit(star, star.get_rect(center=(round(px), round(py))))


class WebMultiplayerInfoState(State):
    """Browser-friendly info screen for UDP online/LAN multiplayer (Desktop Edition)."""

    living_backdrop = True
    name = "WebMultiplayerInfoState"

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
        self.back: BackButton = BackButton(self.loc.translate("menu.back"))
        self.request_back = False
        self.enter = False
        self.status_msg = ""
        self._bar_y: float | None = None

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
            from scripts.web_runtime import GITHUB_URL, desktop_download_url, open_url

            idx = self.widget.selected_index
            if idx == 0:
                opened = open_url(desktop_download_url())
                self.status_msg = "Opened Desktop download in a new tab!" if opened else desktop_download_url()
            elif idx == 1:
                opened = open_url(GITHUB_URL)
                self.status_msg = "Opened GitHub repository in a new tab!" if opened else GITHUB_URL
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
                demo.render(surface)
                drawn = True
        except Exception:
            pass
        if not drawn:
            UI.render_menu_bg(surface, self.display, self.bg)
        veil = getattr(self, "_veil_surf", None)
        if veil is None or veil.get_size() != (w, h):
            veil = pygame.Surface((w, h), pygame.SRCALPHA)
            veil.fill((6, 10, 22, 168))
            self._veil_surf = veil
        surface.blit(veil, (0, 0))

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
            ("Free Windows / macOS / Linux build — RL Duel works here!", READY_CYAN),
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
