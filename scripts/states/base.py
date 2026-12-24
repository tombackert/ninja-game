"""Core application state base class and stack-based StateManager."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, List, Sequence

import pygame

from scripts import gpu_renderer, web_runtime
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
    # States that render directly onto a GPUSurface (WebGL SDL2 renderer)
    # without calling raw pygame.draw.* on the target surface set this True.
    gpu_native: bool = False

    @property
    def catch_up_key(self) -> object | None:
        """What runs here, if several updates may be made per drawn frame to
        keep real time on a slow machine (frame_pacer.CatchUp); None: always
        one update per frame. It changes when the time spent must not be made
        up, e.g. when a level was loaded."""
        return None

    # Lifecycle -----------------------------------------------------
    def on_enter(self, previous: "State | None") -> None:  # pragma: no cover - default no-op
        pass

    def on_exit(self, next_state: "State | None") -> None:  # pragma: no cover - default no-op
        pass

    # Main loop hooks -----------------------------------------------
    def handle(self, events: Sequence[pygame.event.Event]) -> None:  # pragma: no cover - default no-op
        pass

    # Action-based hook driven by InputRouter.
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

                caps = web_runtime.capabilities()
                if caps.demo_realtime_catchup and dt > 0.0:
                    # Keep the background demo running at real-time 60 Hz speed
                    # even if a heavy clip renders below 60 FPS.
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

                    if not self._preload_scheduled:
                        schedule_menu_preload()
                        self._preload_scheduled = True
                    ran = AssetManager.get().preload_step(budget_ms=caps.menu_preload_budget_ms)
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
            if gpu_renderer.is_gpu_surface(surface):
                if getattr(self.current, "gpu_native", False):
                    self.current.render(surface)
                else:
                    buf = surface.ctx.fallback_surface()  # type: ignore[attr-defined]
                    self.current.render(buf)
                    surface.ctx.present_fallback(buf)  # type: ignore[attr-defined]
            # When the target window surface can carry alpha=0 (e.g. non-SCALED
            # macOS windows), alpha overlays overwrite pixels beneath instead of
            # blending, so compose in an opaque 24-bit buffer first.
            elif (not web_runtime.capabilities().direct_target_present) and (
                surface.get_flags() & pygame.SRCALPHA or surface.get_masks()[3]
            ):
                size = surface.get_size()
                if self._opaque is None or self._opaque.get_size() != size:
                    self._opaque = pygame.Surface(size, 0, 24)
                self.current.render(self._opaque)
                surface.blit(self._opaque, (0, 0))
            else:
                self.current.render(surface)
            if self.current.living_backdrop:
                self._menu_rendered = True


@lru_cache(maxsize=4)
def _veil(size: tuple[int, int], color: tuple[int, int, int], alphas: tuple[int, int], row: int) -> pygame.Surface:
    w, h = size
    veil = pygame.Surface(size, pygame.SRCALPHA)
    for y in range(0, h, row):
        veil.fill((*color, int(alphas[0] + alphas[1] * y / h)), (0, y, w, row))
    return veil


def draw_veil(surface: Any, color: tuple[int, int, int], alphas: tuple[int, int]) -> None:
    """Darken `surface` with `color`, more toward the bottom, where the text
    stands: `alphas` are the veil's at the top and how much the bottom adds."""
    w, h = surface.get_size()
    if gpu_renderer.is_gpu_surface(surface):
        strip = _veil((1, max(1, h // 4)), color, alphas, 1)
        surface.draw_scaled(strip, (0, 0, w, h), blend_mode=gpu_renderer.BLEND_ALPHA)
    else:
        surface.blit(_veil((w, h), color, alphas, 4), (0, 0))


def soft_backdrop(surface: Any, small: pygame.Surface, color: tuple[int, int, int], alphas: tuple[int, int]) -> Any:
    """The small picture `small` enlarged softly to the size of `surface`,
    veiled (draw_veil), to draw on it."""
    size = surface.get_size()
    if gpu_renderer.is_gpu_surface(surface):
        ctx = surface.ctx
        source = ctx.target_surface("soft_small", small.get_size(), smooth=True)
        source.draw_scaled(small, (0, 0, *small.get_size()))
        picture = ctx.target_surface("soft_backdrop", size)
        picture.draw_scaled(source, (0, 0, *size))
        ctx.release(("soft_small",))
    else:
        picture = opaque_surface(size)
        picture.blit(pygame.transform.smoothscale(small, size), (0, 0))
    draw_veil(picture, color, alphas)
    return picture


def opaque_surface(size: tuple[int, int]) -> pygame.Surface:
    """A buffer without an alpha channel, for composing a screen's backdrop.

    A plain `pygame.Surface(size)` takes the window's format, which on macOS
    is ARGB: blending a translucent overlay onto it leaves the alpha below
    255, and outlined text blitted over such pixels shows its whole box
    (the window ignores the alpha). This one has no alpha to lose (and four
    bytes per pixel like the window, which 24 bits are slow to copy to).
    """
    return pygame.Surface(size, 0, 32)
