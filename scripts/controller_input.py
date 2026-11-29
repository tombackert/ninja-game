"""Game controller support (Switch Joy-Cons, Pro Controller, Xbox, PlayStation).

The game reads its input as keyboard events: the InputRouter turns keys into
menu and pause actions, and the KeyboardManager drives the ninja straight from
the keys. Rather than teach every state about controllers, this module turns
controller buttons and sticks into the key presses a keyboard player would
make, so menus, the game, pause, the result screens and multiplayer all work
with a controller without each needing its own code.

Buttons are read by *position* (SDL_GAMECONTROLLER_USE_BUTTON_LABELS=0), so
"south" is the bottom face button on every controller: B on a Switch, A on
an Xbox pad, the cross on a PlayStation pad.

Layout (Switch labels):

    Game                         Menus
    stick / D-pad   run, roll    stick / D-pad   move through the list
    A, X            jump         A               choose
    Y, L, ZL        dash         B               back
    B, R, ZR        shoot        L / R           switch tab (accessories)
    -               save point   +               choose
    +               pause

Jump sits on the right face button as in the Mario games; on a single
Joy-Con held sideways that is the right one of the four buttons.

On a non-Nintendo pad, choose and back swap places (A chooses on an Xbox pad).
"""

from __future__ import annotations

import os
from typing import Callable, Dict, Iterable, List, Optional, Tuple

# Must be set before the controller subsystem starts (read when a pad opens)
os.environ.setdefault("SDL_GAMECONTROLLER_USE_BUTTON_LABELS", "0")

import pygame  # noqa: E402

from scripts.logger import get_logger  # noqa: E402

log = get_logger("controller")

# Stick hysteresis: a direction presses past PRESS and lets go under RELEASE,
# so a stick resting near the threshold does not flicker the key
AXIS_MAX = 32767
PRESS = 0.5
RELEASE = 0.35
# Stick down rolls only when pushed clearly down, not on a diagonal run
ROLL_PRESS = 0.75
# The triggers count as pressed past this
TRIGGER_PRESS = 0.5

GAME_STATES = frozenset({"GameState", "MultiplayerGameState"})
# Text entry: Backspace deletes a letter there, so back is Escape
TEXT_STATES = frozenset({"JoinGameState", "FriendsState", "JoiningState"})

SOUTH = pygame.CONTROLLER_BUTTON_A
EAST = pygame.CONTROLLER_BUTTON_B
WEST = pygame.CONTROLLER_BUTTON_X
NORTH = pygame.CONTROLLER_BUTTON_Y

NINTENDO_NAMES = ("nintendo", "switch", "joy-con", "joycon", "pro controller")

Source = Tuple[int, str]  # (controller instance id, button or axis direction)


def is_nintendo(name: str) -> bool:
    low = (name or "").lower()
    return any(n in low for n in NINTENDO_NAMES)


def _back_key(state: str) -> int:
    if state == "PauseState" or state in TEXT_STATES:
        return pygame.K_ESCAPE
    # Escape quits the game from the title menu; Backspace is "back" everywhere
    return pygame.K_BACKSPACE


def button_key(button: int, state: str, nintendo: bool) -> Optional[int]:
    """The key a controller button stands for in `state`, or None."""
    if button == pygame.CONTROLLER_BUTTON_DPAD_LEFT:
        return pygame.K_LEFT
    if button == pygame.CONTROLLER_BUTTON_DPAD_RIGHT:
        return pygame.K_RIGHT
    if button == pygame.CONTROLLER_BUTTON_DPAD_DOWN:
        return pygame.K_DOWN

    if state in GAME_STATES:
        multiplayer = state == "MultiplayerGameState"
        if button == pygame.CONTROLLER_BUTTON_DPAD_UP:
            return pygame.K_UP
        if button in (EAST, NORTH):
            return pygame.K_UP  # jump, the right button as in Mario (Space dashes in multiplayer)
        if button in (WEST, pygame.CONTROLLER_BUTTON_LEFTSHOULDER):
            return pygame.K_SPACE  # dash in both modes
        if button in (SOUTH, pygame.CONTROLLER_BUTTON_RIGHTSHOULDER):
            return pygame.K_c if multiplayer else pygame.K_x  # shoot
        if button == pygame.CONTROLLER_BUTTON_BACK and not multiplayer:
            return pygame.K_p  # save point
        if button == pygame.CONTROLLER_BUTTON_START:
            return pygame.K_ESCAPE  # pause
        return None

    if button == pygame.CONTROLLER_BUTTON_DPAD_UP:
        return pygame.K_UP
    confirm, back = (EAST, SOUTH) if nintendo else (SOUTH, EAST)
    if button == confirm:
        return pygame.K_RETURN
    if button == back:
        return _back_key(state)
    if button == pygame.CONTROLLER_BUTTON_START:
        return pygame.K_ESCAPE if state == "PauseState" else pygame.K_RETURN
    if button in (pygame.CONTROLLER_BUTTON_LEFTSHOULDER, pygame.CONTROLLER_BUTTON_RIGHTSHOULDER):
        return pygame.K_TAB
    return None


def trigger_key(axis: int, state: str) -> Optional[int]:
    """ZL dashes and ZR shoots in the game; the triggers do nothing in menus."""
    if state not in GAME_STATES:
        return None
    if axis == pygame.CONTROLLER_AXIS_TRIGGERLEFT:
        return pygame.K_SPACE
    if axis == pygame.CONTROLLER_AXIS_TRIGGERRIGHT:
        return pygame.K_c if state == "MultiplayerGameState" else pygame.K_x
    return None


def _key_event(kind: int, key: int) -> pygame.event.Event:
    return pygame.event.Event(kind, {"key": key, "mod": 0, "unicode": "", "scancode": 0, "controller": True})


def _open_controller(device_index: int):  # pragma: no cover - needs a real pad
    from pygame._sdl2 import controller

    return controller.Controller(device_index)


class ControllerInput:
    """Turns controller events into the key events a keyboard player makes.

    Call `translate(events, state_name)` once per frame on the polled events:
    it returns them with the controller events replaced by key events. Each
    pressed button or stick direction remembers the key it pressed, so the
    key is let go even if the state (and with it the layout) changed while
    the button was held.
    """

    def __init__(self, opener: Callable[[int], object] = _open_controller) -> None:
        self._open = opener
        self._pads: Dict[int, object] = {}  # instance id -> Controller
        self._nintendo: Dict[int, bool] = {}
        self._held: Dict[Source, int] = {}  # what is down -> the key it pressed

    @staticmethod
    def start() -> "ControllerInput":
        """Start the controller subsystem; pads already plugged in arrive as
        CONTROLLERDEVICEADDED events on the first poll."""
        try:
            from pygame._sdl2 import controller

            controller.init()
        except Exception as exc:  # pragma: no cover - SDL without controller support
            log.warn(f"controller support unavailable: {exc}")
        return ControllerInput()

    @property
    def connected(self) -> int:
        return len(self._pads)

    def translate(self, events: Iterable[pygame.event.Event], state: str) -> List[pygame.event.Event]:
        out: List[pygame.event.Event] = []
        for e in events:
            if e.type == pygame.CONTROLLERDEVICEADDED:
                self._add(e.device_index)
            elif e.type == pygame.CONTROLLERDEVICEREMOVED:
                self._remove(e.instance_id, out)
            elif e.type in (pygame.CONTROLLERBUTTONDOWN, pygame.CONTROLLERBUTTONUP):
                self._button(e, state, out)
            elif e.type == pygame.CONTROLLERAXISMOTION:
                self._axis(e, state, out)
            elif e.type in (pygame.JOYBUTTONDOWN, pygame.JOYBUTTONUP, pygame.JOYAXISMOTION, pygame.JOYHATMOTION):
                continue  # the same input again, as raw joystick events
            else:
                out.append(e)
        return out

    # --- devices -------------------------------------------------------

    def _add(self, device_index: int) -> None:
        try:
            pad = self._open(device_index)
        except Exception as exc:
            log.warn(f"could not open controller {device_index}: {exc}")
            return
        iid = pad.as_joystick().get_instance_id()
        if iid in self._pads:
            return
        self._pads[iid] = pad
        name = getattr(pad, "name", "") or ""
        self._nintendo[iid] = is_nintendo(name)
        log.info(f"controller connected: {name or iid}")

    def _remove(self, iid: int, out: List[pygame.event.Event]) -> None:
        self._pads.pop(iid, None)
        self._nintendo.pop(iid, None)
        for source in [s for s in self._held if s[0] == iid]:
            self._release(source, out)
        log.info(f"controller disconnected: {iid}")

    # --- input ---------------------------------------------------------

    def _press(self, source: Source, key: Optional[int], out: List[pygame.event.Event]) -> None:
        if key is None or source in self._held:
            return
        self._held[source] = key
        # Another source may already hold this key (D-pad and stick at once)
        if list(self._held.values()).count(key) == 1:
            out.append(_key_event(pygame.KEYDOWN, key))

    def _release(self, source: Source, out: List[pygame.event.Event]) -> None:
        key = self._held.pop(source, None)
        if key is not None and key not in self._held.values():
            out.append(_key_event(pygame.KEYUP, key))

    def _button(self, e: pygame.event.Event, state: str, out: List[pygame.event.Event]) -> None:
        source = (e.instance_id, f"button{e.button}")
        if e.type == pygame.CONTROLLERBUTTONUP:
            self._release(source, out)
            return
        nintendo = self._nintendo.get(e.instance_id, True)
        self._press(source, button_key(e.button, state, nintendo), out)

    def _axis(self, e: pygame.event.Event, state: str, out: List[pygame.event.Event]) -> None:
        iid, value = e.instance_id, e.value / AXIS_MAX
        if e.axis in (pygame.CONTROLLER_AXIS_TRIGGERLEFT, pygame.CONTROLLER_AXIS_TRIGGERRIGHT):
            self._direction((iid, f"trigger{e.axis}"), value, trigger_key(e.axis, state), TRIGGER_PRESS, out)
        elif e.axis == pygame.CONTROLLER_AXIS_LEFTX:
            self._direction((iid, "stick-left"), -value, pygame.K_LEFT, PRESS, out)
            self._direction((iid, "stick-right"), value, pygame.K_RIGHT, PRESS, out)
        elif e.axis == pygame.CONTROLLER_AXIS_LEFTY:
            # In the game the stick only rolls: pushing up must not jump
            up = None if state in GAME_STATES else pygame.K_UP
            down_press = ROLL_PRESS if state in GAME_STATES else PRESS
            self._direction((iid, "stick-up"), -value, up, PRESS, out)
            self._direction((iid, "stick-down"), value, pygame.K_DOWN, down_press, out)

    def _direction(
        self, source: Source, amount: float, key: Optional[int], press: float, out: List[pygame.event.Event]
    ) -> None:
        if source in self._held:
            if amount < RELEASE:
                self._release(source, out)
        elif amount > press:
            self._press(source, key, out)


__all__ = ["ControllerInput", "button_key", "trigger_key", "is_nintendo"]
