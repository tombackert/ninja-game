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

                menu_demo.tick()
                if self._menu_rendered:
                    from scripts.asset_manager import AssetManager, schedule_menu_preload

                    if not self._preload_scheduled:
                        schedule_menu_preload()
                        self._preload_scheduled = True
                    AssetManager.get().preload_step(budget_ms=3.5)

    def render(self, surface: pygame.Surface) -> None:
        if self.current:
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
        from scripts.displayManager import DisplayManager
        from scripts.ui import UI
        from scripts.localization import LocalizationService

        self.loc = LocalizationService.get()
        self.dm = DisplayManager()
        self.BASE_W = self.dm.BASE_W
        self.BASE_H = self.dm.BASE_H
        from scripts.asset_manager import AssetManager

        self.display = pygame.Surface((self.BASE_W, self.BASE_H), pygame.SRCALPHA)
        self.bg = AssetManager.get().get_image("background-big.png")
        self.options_keys = [
            "menu.play",
            "menu.multiplayer",
            "menu.levels",
            "menu.store",
            "menu.accessories",
            "menu.options",
            "menu.quit",
        ]
        # Translate initially
        self.options = [self.loc.translate(k) for k in self.options_keys]

        self.list_widget = ScrollableListWidget(self.options, visible_rows=7, spacing=50, font_size=30)
        self.selected = 0  # legacy compatibility (to be removed)
        self.enter = False
        self.quit_requested = False
        self.start_game = False
        self.next_state: str | None = None  # for submenu transitions
        self._ui = UI

    def pointer_widgets(self):
        return (self.list_widget,)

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
            # Map translated choice back to key or index?
            # Safer to use index since we control the list order
            idx = self.list_widget.selected_index
            key = self.options_keys[idx]

            if key == "menu.play":
                self.start_game = True
            elif key == "menu.quit":
                self.quit_requested = True
            elif key == "menu.multiplayer":
                self.next_state = "Multiplayer"
            elif key == "menu.levels":
                self.next_state = "Levels"
            elif key == "menu.store":
                self.next_state = "Store"
            elif key == "menu.accessories":
                self.next_state = "Accessories"
            elif key == "menu.options":
                self.next_state = "Options"
            # Future: branch to other submenus (Levels/Store/etc.) via state transitions
            self.enter = False

    # The title screen: clips of every world playing behind a column
    # on the left (scripts/menu_demo.py), the logo over the menu's rows
    COLUMN_X = 0.25  # center of the column, share of the window's width
    LOGO_SCALE = 2  # logo pixels per game pixel
    SCRIM_COLOR = (18, 16, 34)
    SCRIM_ALPHA = 185  # behind the column ...
    SCRIM_SOLID = 0.3  # ... up to this share of the window's width,
    SCRIM_WIDTH = 0.62  # then fading out by this share

    def _menu_demo(self):
        """The level playing behind the menu, or None (then the plain sky)."""
        from scripts import menu_demo

        return menu_demo.menu_demo()

    def _scrim(self, size: tuple[int, int]) -> pygame.Surface:
        """A dark shade behind the column, fading out to the right (built once per size)."""
        scrim = getattr(self, "_scrim_surf", None)
        if scrim is None or scrim.get_size() != size:
            w, h = size
            scrim = pygame.Surface(size, pygame.SRCALPHA)
            solid, end = int(w * self.SCRIM_SOLID), max(1, int(w * self.SCRIM_WIDTH))
            for x in range(end):
                t = 1.0 if x < solid else 1 - (x - solid) / max(1, end - solid)
                t = t * t * (3 - 2 * t)  # smoothstep: no visible edge where the fade starts
                scrim.fill((*self.SCRIM_COLOR, round(self.SCRIM_ALPHA * t)), (x, 0, 1, h))
            self._scrim_surf = scrim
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
            # A slow bob of one logo pixel
            bob = round(math.sin(pygame.time.get_ticks() / 700)) * px * self.LOGO_SCALE
            surface.blit(logo, (column_x - logo.get_width() // 2, round(h * 0.09) + bob))
            rows_y = round(h * 0.09) + logo.get_height() + round(h * 0.08)
        else:
            UI.render_menu_title(surface, self.loc.translate("menu.title"), column_x, 200)
            rows_y = 300
        self.list_widget.render(surface, column_x, rows_y)
        hint = self.loc.translate("menu.title_hint")
        hint_w = UI.get_font(15).size(hint)[0]
        UI.render_menu_ui_element(surface, hint, column_x - hint_w // 2, h - 40)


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
                # Each world has its own music (AudioService.music_for)
                from scripts.audio_service import DEFAULT_MUSIC, music_for

                track = DEFAULT_MUSIC
                if hasattr(self._game, "tilemap") and hasattr(self._game.tilemap, "meta_data"):
                    track = music_for(self._game.tilemap.meta_data)

                # A new world's track fades in; the same one goes on and
                # comes back up from the level-complete screen's dim
                self._game.audio.play_music(track, loops=-1, fade_ms=1500)
                self._game.audio.dim_music(1.0, 60)
                self._game.audio.play_loop("ambience")
                self._initialized_audio = True
            except Exception:  # pragma: no cover - audio optional in CI
                pass

    def on_exit(self, next_state: "State | None") -> None:  # pragma: no cover - simple persistence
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
        self._underlying = previous
        self.pause_start_ticks = pygame.time.get_ticks()
        self._bar_y = None
        if not self.can_restart:
            self._set_options([k for k in self.options_keys if k != "menu.restart"])

    def on_exit(self, next_state: "State | None") -> None:
        # Calculate pause duration and offset the game timer so elapsed time remains correct
        if hasattr(self, "pause_start_ticks") and self._underlying and hasattr(self._underlying, "game"):
            duration = pygame.time.get_ticks() - self.pause_start_ticks
            if hasattr(self._underlying.game, "timer"):
                self._underlying.game.timer.adjust_for_pause(duration)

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
        self._ticks += 1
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
    """Level select: the level names on the left, the selected level's
    preview, chapter, setting and best time on the right.

    Enter (or a click) on an unlocked level plays it: the menu fades to
    black and the level opens. A locked one shakes its preview and says so.

    A locked level's preview is pixelated and dimmed under a padlock: the
    colours tell the world, the level itself stays a surprise.
    """

    living_backdrop = True

    name = "LevelsState"

    VISIBLE_ROWS = 9
    ROW_SPACING = 52
    THUMB_SCALE = 2  # thumbnails are 320x180 game pixels -> 640x360 on the 1280x720 menu
    FADE_OUT = 14  # frames to black before the level starts
    SHAKE = 18  # frames a locked level's preview shakes

    def __init__(self) -> None:
        from scripts.displayManager import DisplayManager
        from scripts.level_cache import list_levels
        from scripts.progress_tracker import get_progress_tracker
        from scripts.settings import settings
        from scripts.ui import UI
        from scripts.localization import LocalizationService

        self.loc = LocalizationService.get()
        self.dm = DisplayManager()
        self.display = pygame.Surface((self.dm.BASE_W, self.dm.BASE_H), pygame.SRCALPHA)
        self.bg = pygame.image.load("data/images/background-big.png")
        self._ui = UI
        self.settings = settings
        self.progress = get_progress_tracker()
        # Use tracker levels (already sorted) to populate list;
        # fallback to direct scan if empty.
        self.levels = self.progress.levels or list_levels()
        # Ensure currently selected level is visible
        selected = self.settings.selected_level
        if selected in self.levels:
            self.index = self.levels.index(selected)
        else:
            self.index = 0
        from scripts.level_info import level_name

        self.widget = ScrollableListWidget(
            [level_name(lvl) for lvl in self.levels],
            visible_rows=self.VISIBLE_ROWS,
            spacing=self.ROW_SPACING,
            font_size=24,
        )
        self.widget.selected_index = self.index
        self.widget._ensure_visible()
        self.best_times = self._load_best_times()
        self._thumbs: dict = {}  # (level, locked) -> scaled preview surface
        self.message: str | None = None
        self.message_timer: float = 0.0
        self.back: BackButton = BackButton(self.loc.translate("menu.back"))
        self.request_back = False
        self.enter = False
        self._leaving: int | None = None  # frames since a level was picked
        self._shake = 0  # frames left of a locked level's shake
        self._black: pygame.Surface | None = None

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

    def _best_time_text(self, level) -> str:
        t = self.best_times.get(str(level))
        if t is None:
            return "--:--.--"
        t = int(t)
        return f"{t // 60000 % 60:02}:{t // 1000 % 60:02}.{t % 1000 // 10:02}"

    def _thumbnail(self, level, locked: bool, size: tuple[int, int]) -> pygame.Surface:
        key = (level, locked, size)
        if key not in self._thumbs:
            from scripts.level_info import thumbnail_path

            path = thumbnail_path(level)
            surf = pygame.Surface(size)
            if path is None:
                surf.fill((24, 26, 44))
            else:
                img = pygame.image.load(path)
                if locked:  # only the colours of the world show through
                    img = pygame.transform.scale(img, (img.get_width() // 10, img.get_height() // 10))
                surf = pygame.transform.scale(img, size)
                if locked:
                    surf.fill((90, 90, 110), special_flags=pygame.BLEND_RGB_MULT)
            self._thumbs[key] = surf
        return self._thumbs[key]

    def pointer_widgets(self):
        return (self.widget,)

    def handle_actions(self, actions: Sequence[str]) -> None:
        if not self.accepts_input:  # the level is starting
            return
        for a in actions:
            if a == "menu_up":
                self.widget.move_up()
            elif a == "menu_down":
                self.widget.move_down()
            elif a == "menu_select":
                self.enter = True
            elif a in ("menu_back", "menu_quit"):
                self.request_back = True

    def update(self, dt: float) -> None:
        if self.enter:
            self.enter = False
            lvl = self.levels[self.widget.selected_index]
            # Use tracker authoritative unlock state
            if self.progress.is_unlocked(lvl):
                # Play it: the menu's Play goes on with this level too
                self.settings.selected_level = lvl
                self._leaving = 0
                self.message = None
            else:  # the preview says it's locked: shake it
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
        from scripts.level_info import level_info

        UI = self._ui
        W, H = surface.get_size()
        UI.render_menu_bg(surface, self.display, self.bg)
        UI.render_menu_title(surface, self.loc.translate("menu.select_level"), W // 2, 60)

        # Level list (left): padlock, name; the selection in the highlight colour
        font = UI.get_font(self.widget.font_size)
        list_x, list_y = int(W * 0.03), 150
        self.widget.clear_hit_rects()
        for i in range(self.widget.visible_rows):
            idx = self.widget._scroll_offset + i
            if idx >= len(self.levels):
                break
            lvl = self.levels[idx]
            y = list_y + i * self.widget.spacing
            unlocked = self.progress.is_unlocked(lvl)
            icon = "data/images/padlock-o.png" if unlocked else "data/images/padlock-c.png"
            UI.render_ui_img(surface, icon, list_x + 14, y, 0.14)
            if idx == self.widget.selected_index:
                color = UI.SELECTOR_COLOR
            else:
                color = UI.PM_COLOR if unlocked else "#5A6B80"
            text_y = y - font.get_height() // 2
            text_rect = UI.draw_text_with_outline(
                surface, font, self.widget.options[idx], list_x + 40, text_y, color, scale=3
            )
            # The padlock belongs to the row too
            self.widget.record_row(idx, text_rect.union(pygame.Rect(list_x, text_rect.top, 1, text_rect.height)))
        # scroll hints
        if self.widget._scroll_offset > 0:
            UI.render_menu_ui_element(surface, "...", list_x + 40, list_y - 50)
        if self.widget._scroll_offset + self.widget.visible_rows < len(self.levels):
            last_y = list_y + self.widget.visible_rows * self.widget.spacing
            UI.render_menu_ui_element(surface, "...", list_x + 40, last_y - 30)

        # Preview (right)
        if self.levels:
            lvl = self.levels[self.widget.selected_index]
            info = level_info(lvl)
            unlocked = self.progress.is_unlocked(lvl)
            tw, th = 320 * self.THUMB_SCALE * W // 1280, 180 * self.THUMB_SCALE * H // 720
            tx, ty = W - tw - int(W * 0.02), 120
            if self._shake:  # a locked level shakes its head
                import math

                tx += round(math.sin(self._shake * 1.9) * 10 * self._shake / self.SHAKE)
            frame = pygame.Rect(tx - 4, ty - 4, tw + 8, th + 8)
            pygame.draw.rect(surface, (22, 24, 48), frame)
            pygame.draw.rect(surface, UI.SELECTOR_COLOR if unlocked else "#5A6B80", frame, 3)
            surface.blit(self._thumbnail(lvl, not unlocked, (tw, th)), (tx, ty))
            if not unlocked:
                UI.render_ui_img(surface, "data/images/padlock-c.png", tx + tw // 2, ty + th // 2, 0.5)
            cx = tx + tw // 2
            y = ty + th + 30
            if info.chapter:
                chapter = f"Chapter {info.chapter}: {info.chapter_name}"
                UI.draw_text_with_outline(surface, UI.get_font(15), chapter, cx, y, UI.PM_COLOR, center=True, scale=2)
                y += 30
            if info.setting:
                for line in self._wrap(info.setting, UI.get_font(15), tw):
                    UI.draw_text_with_outline(
                        surface, UI.get_font(15), line, cx, y, UI.GAME_UI_COLOR, center=True, scale=2
                    )
                    y += 24
            best = f"{self.loc.translate('level_complete.best', self._best_time_text(lvl))}"
            UI.draw_text_with_outline(surface, UI.get_font(15), best, cx, y + 8, UI.PM_COLOR, center=True, scale=2)
            # What Enter does here
            prompt = self.loc.translate("menu.play_hint" if unlocked else "menu.locked")
            if unlocked:
                UI.draw_text_with_outline(
                    surface, UI.get_font(30), prompt, cx, y + 56, UI.SELECTOR_COLOR, center=True, scale=3
                )
            else:
                UI.draw_text_with_outline(surface, UI.get_font(20), prompt, cx, y + 50, "#5A6B80", center=True, scale=2)

        self.back.render(surface)
        if self.message:
            UI.render_menu_msg(surface, self.message, W // 2, H - 60)

        # Black as the picked level starts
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


class _ItemMenuState(State):
    """Store and accessories: a hub with the categories (weapons, gear,
    skins), each opening its own page laid out like the level select: the
    items on the left, the selected one's stage and details on the right.

    Esc / back leaves a category page for the hub, and the hub for the main
    menu. Subclasses list a category's items and say what ENTER does.
    """

    living_backdrop = True

    CATEGORIES = ("weapons", "gear", "skins")
    VISIBLE_ROWS = 8
    ROW_SPACING = 52
    STAGE_SCALE = 6  # stage of 96x56 game pixels -> 576x336
    ICON_SIZE = 44  # list row sprite, at most this many pixels across
    LOCKED_COLOR = "#5A6B80"
    DIM_UNOWNED = False  # grey out what you don't own (only where it can't be used)
    title_key = ""

    def __init__(self) -> None:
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
        self.widget = ScrollableListWidget(
            [self.loc.translate(f"accessories.{c}") for c in self.CATEGORIES],
            visible_rows=len(self.CATEGORIES),
            spacing=90,
            font_size=30,
        )
        self.category: str | None = None  # None: the hub
        self.items: list[str] = []
        self.item_widget = ScrollableListWidget(
            [], visible_rows=self.VISIBLE_ROWS, spacing=self.ROW_SPACING, font_size=24
        )
        self.preview = SkinPreview()
        self._scene = None  # the selected weapon's or gear's showcase (scripts/item_showcase.py)
        self._icons: dict = {}
        self.message: str | None = None
        self.message_timer = 0.0
        self.back: BackButton = BackButton(self.loc.translate("menu.back"))
        self.request_back = False
        self.enter = False

    # Subclass hooks ------------------------------------------------
    def items_of(self, category: str) -> list[str]:
        raise NotImplementedError

    def initial_index(self, category: str) -> int:
        return 0

    def activate(self, name: str) -> None:
        raise NotImplementedError

    def row_info(self, name: str) -> tuple[str, object]:
        """Text and colour at the right end of an item's row."""
        raise NotImplementedError

    def status(self, name: str) -> tuple[str, object]:
        """The selected item's status line (price, owned, equipped)."""
        raise NotImplementedError

    def hub_info(self, category: str) -> str:
        """Small line under a category on the hub."""
        raise NotImplementedError

    # Shared helpers ------------------------------------------------
    def owned(self, name: str) -> bool:
        return self.cm.get_amount(name) > 0

    def label(self, name: str) -> str:
        """Short name for the list; the card shows the full one."""
        return name

    def open_category(self, category: str) -> None:
        self.category = category
        self.items = self.items_of(category)
        self.item_widget.set_options([self.label(n) for n in self.items])
        self.item_widget.select(self.initial_index(category))

    def say(self, text: str, seconds: float = 1.5) -> None:
        self.message = text
        self.message_timer = seconds

    # State ---------------------------------------------------------
    def _active(self) -> ScrollableListWidget:
        return self.item_widget if self.category else self.widget

    def pointer_widgets(self):
        return (self._active(),)

    def handle_actions(self, actions: Sequence[str]) -> None:
        for a in actions:
            if a == "menu_up":
                self._active().move_up()
            elif a == "menu_down":
                self._active().move_down()
            elif a == "menu_select":
                self.enter = True
            elif a in ("menu_back", "menu_quit"):
                if self.category:
                    self.category = None
                    self.message = None
                else:
                    self.request_back = True

    def update(self, dt: float) -> None:
        self.preview.update(dt)
        if self.enter:
            self.enter = False
            if self.category is None:
                self.open_category(self.CATEGORIES[self.widget.selected_index])
            elif self.items:
                self.activate(self.items[self.item_widget.selected_index])
        if self.message_timer > 0:
            self.message_timer -= dt
            if self.message_timer <= 0:
                self.message = None

    def render(self, surface: pygame.Surface) -> None:
        UI = self._ui
        W, H = surface.get_size()
        UI.render_menu_bg(surface, self.display, self.bg)
        if self.category is None:
            self._render_hub(surface)
        else:
            self._render_page(surface)
        UI.render_menu_ui_element(surface, self.loc.translate("accessories.coins", self.cm.coins), 20, 20)
        self.back.render(surface)
        if self.message:
            UI.render_menu_msg(surface, self.message, W // 2, H - 60)

    def _render_hub(self, surface: pygame.Surface) -> None:
        UI = self._ui
        W, H = surface.get_size()
        UI.render_menu_title(surface, self.loc.translate(self.title_key), W // 2, 170)
        top = 300
        self.widget.render(surface, W // 2, top)
        font = UI.get_font(15)
        for i, category in enumerate(self.CATEGORIES):
            UI.draw_text_with_outline(
                surface,
                font,
                self.hub_info(category),
                W // 2,
                top + i * self.widget.spacing + 34,
                UI.GAME_UI_COLOR,
                center=True,
                scale=2,
            )
        UI.draw_text_with_outline(
            surface,
            UI.get_font(15),
            self.loc.translate("store.hub_hint"),
            W // 2,
            H - 32,
            UI.GAME_UI_COLOR,
            center=True,
            scale=2,
        )

    def _render_page(self, surface: pygame.Surface) -> None:
        UI = self._ui
        W, H = surface.get_size()
        UI.render_menu_title(surface, self.loc.translate(f"accessories.{self.category}"), W // 2, 60)

        # Items (left): padlock, name, and at the row's end its price or state
        font = UI.get_font(self.item_widget.font_size)
        info_font = UI.get_font(15)
        list_x, list_y, list_w = int(W * 0.03), 150, 560
        widget = self.item_widget
        widget.clear_hit_rects()
        for i in range(widget.visible_rows):
            idx = widget._scroll_offset + i
            if idx >= len(self.items):
                break
            name = self.items[idx]
            y = list_y + i * widget.spacing
            owned = self.owned(name)
            icon = "data/images/padlock-o.png" if owned else "data/images/padlock-c.png"
            UI.render_ui_img(surface, icon, list_x + 14, y, 0.14)
            selected = idx == widget.selected_index
            dim = self.DIM_UNOWNED and not owned
            sprite = self._icon(name)
            if sprite is not None:
                if dim:
                    sprite = sprite.copy()
                    sprite.set_alpha(120)
                bob = -2 if selected and int(self.preview.ticks // 15) % 2 else 0
                surface.blit(sprite, sprite.get_rect(center=(list_x + 40 + self.ICON_SIZE // 2, y + bob)))
            color = UI.SELECTOR_COLOR if selected else (self.LOCKED_COLOR if dim else UI.PM_COLOR)
            text_rect = UI.draw_text_with_outline(
                surface,
                font,
                widget.options[idx],
                list_x + 50 + self.ICON_SIZE,
                y - font.get_height() // 2,
                color,
                scale=3,
            )
            info, info_color = self.row_info(name)
            if info:
                surf_w = info_font.size(info)[0]
                UI.draw_text_with_outline(
                    surface,
                    info_font,
                    info,
                    list_x + list_w - surf_w,
                    y - info_font.get_height() // 2,
                    UI.SELECTOR_COLOR if selected else info_color,
                    scale=2,
                )
            row = text_rect.union(pygame.Rect(list_x, text_rect.top, list_w, text_rect.height))
            widget.record_row(idx, row)
        if widget._scroll_offset > 0:
            UI.render_menu_ui_element(surface, "...", list_x + 40, list_y - 50)
        if widget._scroll_offset + widget.visible_rows < len(self.items):
            UI.render_menu_ui_element(surface, "...", list_x + 40, list_y + widget.visible_rows * widget.spacing - 30)

        if not self.items:
            return
        name = self.items[widget.selected_index]
        self._render_card(surface, name)

    def _render_card(self, surface: pygame.Surface, name: str) -> None:
        """Stage in a frame like the level preview, details underneath."""
        from scripts.collectableManager import ITEM_DESCRIPTIONS
        from scripts.item_showcase import scene_for
        from scripts.skin_preview import STAGE, wrap_text

        UI = self._ui
        W, H = surface.get_size()
        sw, sh = STAGE[0] * self.STAGE_SCALE, STAGE[1] * self.STAGE_SCALE
        sx, sy = W - sw - int(W * 0.04), 120
        owned = self.owned(name)
        frame = pygame.Rect(sx - 4, sy - 4, sw + 8, sh + 8)
        pygame.draw.rect(surface, (22, 24, 48), frame)
        pygame.draw.rect(surface, UI.SELECTOR_COLOR if owned else self.LOCKED_COLOR, frame, 3)

        skin = self.cm.SKIN_INFO.get(name)
        if skin is not None:
            self.preview.set_skin(skin.path)
            title, text, scene = skin.title, skin.description, None
        else:
            # Weapons and gear: the equipped skin shows them off in action
            self.preview.set_skin(self.cm.SKIN_PATHS[self.settings.selected_skin], showcase=False)
            title, text = name, ITEM_DESCRIPTIONS.get(name, "")
            if self._scene is None or self._scene.name != name:
                self._scene = scene_for(name)
                self.preview.ticks = 0.0
            scene = self._scene
        self.preview.render_stage(surface, pygame.Rect(sx, sy, sw, sh), scene=scene)

        cx = sx + sw // 2
        y = sy + sh + 34
        UI.draw_text_with_outline(surface, UI.get_font(24), title, cx, y, UI.PM_COLOR, center=True, scale=3)
        y += 38
        status, color = self.status(name)
        UI.draw_text_with_outline(surface, UI.get_font(15), status, cx, y, color, center=True, scale=2)
        y += 32
        font = UI.get_font(15)
        for line in wrap_text(font, text, sw):
            UI.draw_text_with_outline(surface, font, line, cx, y, UI.GAME_UI_COLOR, center=True, scale=2)
            y += 24

    def _icon(self, name: str) -> pygame.Surface | None:
        """The item's sprite for its list row, scaled up (skins: their ninja)."""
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
            scale = max(1, min(3, self.ICON_SIZE // max(img.get_size())))
            img = pygame.transform.scale(img, (img.get_width() * scale, img.get_height() * scale))
        self._icons[key] = img
        return img


class StoreState(_ItemMenuState):
    name = "StoreState"
    title_key = "store.title"

    def items_of(self, category: str) -> list[str]:
        kind = {"weapons": "weapon", "gear": "gear", "skins": "skin"}[category]
        return [n for n, idef in self.cm._ITEM_DEFS.items() if idef.category == kind]

    def stackable(self, name: str) -> bool:
        idef = self.cm.get_item_def(name)
        return idef is not None and idef.category != "skin" and idef.increment > 1 or name == "Shield"

    def row_info(self, name: str):
        UI = self._ui
        if self.owned(name) and not self.stackable(name):
            return self.loc.translate("store.owned"), UI.GAME_UI_COLOR
        return f"${self.cm.ITEMS[name]}", UI.PM_COLOR

    def status(self, name: str):
        UI = self._ui
        price = self.cm.ITEMS[name]
        if self.stackable(name):
            return self.loc.translate("store.stack_status", price, self.cm.get_amount(name)), UI.PM_COLOR
        if self.owned(name):
            return self.loc.translate("store.owned"), UI.GAME_UI_COLOR
        return self.loc.translate("store.buy_status", price), UI.SELECTOR_COLOR

    def hub_info(self, category: str) -> str:
        items = [n for n in self.items_of(category) if not self.stackable(n)]
        owned = sum(1 for n in items if self.owned(n))
        return self.loc.translate("store.owned_count", owned, len(items))

    def activate(self, name: str) -> None:
        title = self.cm.display_name(name)
        result = self.cm.buy_collectable(name)
        if result == "success":
            self.say(self.loc.translate("store.buy_success", title, self.cm.ITEMS[name]))
        elif result == "not enough coins":
            self.say(self.loc.translate("store.not_enough"))
        elif result == "not purchaseable":
            self.say(self.loc.translate("store.not_purchaseable"))
        elif result == "already owned":
            self.say(self.loc.translate("store.already_owned", title))
        else:
            self.say(result)


class AccessoriesState(_ItemMenuState):
    name = "AccessoriesState"
    title_key = "accessories.title"
    DIM_UNOWNED = True

    def _slots(self, category: str):
        """(names, settings attribute) of an equip slot."""
        return {
            "weapons": (self.cm.WEAPONS, "selected_weapon"),
            "gear": (self.cm.GEAR, "selected_gear"),
            "skins": (self.cm.SKINS, "selected_skin"),
        }[category]

    def items_of(self, category: str) -> list[str]:
        return list(self._slots(category)[0])

    def equipped(self, category: str) -> str:
        names, attr = self._slots(category)
        return names[getattr(self.settings, attr)]

    def _open_category(self) -> str:
        """The category page that is open (rows exist only there, not in the hub)."""
        assert self.category is not None
        return self.category

    def initial_index(self, category: str) -> int:
        return getattr(self.settings, self._slots(category)[1])

    def row_info(self, name: str):
        if name == self.equipped(self._open_category()):
            return self.loc.translate("accessories.status_equipped"), self._ui.GAME_UI_COLOR
        return "", None

    def status(self, name: str):
        UI = self._ui
        if name == self.equipped(self._open_category()):
            return self.loc.translate("accessories.status_equipped"), UI.GAME_UI_COLOR
        if self.owned(name):
            return self.loc.translate("accessories.status_owned"), UI.SELECTOR_COLOR
        return self.loc.translate("accessories.status_locked", self.cm.ITEMS[name]), self.LOCKED_COLOR

    def hub_info(self, category: str) -> str:
        return self.cm.display_name(self.equipped(category))

    def activate(self, name: str) -> None:
        names, attr = self._slots(self._open_category())
        title = self.cm.display_name(name)
        if self.owned(name):
            setattr(self.settings, attr, names.index(name))
            self.say(self.loc.translate("accessories.equipped", title), 1.0)
        else:
            self.say(self.loc.translate("accessories.locked", title), 1.0)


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
    ROW_SPACING = 58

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
        self.widget = ScrollableListWidget([], visible_rows=6, spacing=self.ROW_SPACING, font_size=26)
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
        from scripts.settings import CAMERA_STYLES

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
                    # app.py switches the window when the setting changes
                    self.settings.fullscreen = not self.settings.fullscreen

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
        self.widget.options = [
            self.loc.translate("options.music_volume", int(round(self.settings.music_volume * 100))),
            self.loc.translate("options.sound_volume", int(round(self.settings.sound_volume * 100))),
            self.loc.translate("options.ghosts", ghosts_status),
            self.loc.translate("options.ghost_mode", self.settings.ghost_mode.upper()),
            self.loc.translate("options.camera", self.settings.camera_style.upper()),
            self.loc.translate(
                "options.fullscreen",
                self.loc.translate("options.on") if self.settings.fullscreen else self.loc.translate("options.off"),
            ),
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
                "text": on_txt if self.settings.fullscreen else off_txt,
                "active": bool(self.settings.fullscreen),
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
        self._verdict_shown = False
        self._burst = False
        self._confetti: list[list] = []
        self._rand = __import__("random").Random()  # looks only: never the game's seeded RNG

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
        return [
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
