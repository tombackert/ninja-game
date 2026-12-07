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

Game layout by position, made for a single Joy-Con held sideways (its labels
in brackets; a Pro Controller has A right, B bottom, X top, Y left):

    right   (X)          jump
    bottom  (A)          dash
    top, left  (Y, B)    shoot
    SL / L / ZL          dash
    SR / R / ZR          shoot
    stick / D-pad        run, roll
    -                    save point
    +                    pause

A button presses the first key settings.key_bindings["GameState"] binds to
its action, so the controller always does what that key does on a keyboard.

Menus: stick / D-pad move through the list, the right button chooses, the
bottom one goes back, L / R switch tab (accessories) and + chooses. On a
non-Nintendo pad, choose and back swap places (A chooses on an Xbox pad).
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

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

SOUTH = getattr(pygame, "CONTROLLER_BUTTON_A", -1)
EAST = getattr(pygame, "CONTROLLER_BUTTON_B", -1)
WEST = getattr(pygame, "CONTROLLER_BUTTON_X", -1)
NORTH = getattr(pygame, "CONTROLLER_BUTTON_Y", -1)

_DPAD_LEFT = getattr(pygame, "CONTROLLER_BUTTON_DPAD_LEFT", -1)
_DPAD_RIGHT = getattr(pygame, "CONTROLLER_BUTTON_DPAD_RIGHT", -1)
_DPAD_DOWN = getattr(pygame, "CONTROLLER_BUTTON_DPAD_DOWN", -1)
_DPAD_UP = getattr(pygame, "CONTROLLER_BUTTON_DPAD_UP", -1)
_LEFTSHOULDER = getattr(pygame, "CONTROLLER_BUTTON_LEFTSHOULDER", -1)
_RIGHTSHOULDER = getattr(pygame, "CONTROLLER_BUTTON_RIGHTSHOULDER", -1)
_BACK = getattr(pygame, "CONTROLLER_BUTTON_BACK", -1)
_START = getattr(pygame, "CONTROLLER_BUTTON_START", -1)
_AXIS_TRIGGERLEFT = getattr(pygame, "CONTROLLER_AXIS_TRIGGERLEFT", -1)
_AXIS_TRIGGERRIGHT = getattr(pygame, "CONTROLLER_AXIS_TRIGGERRIGHT", -1)
_AXIS_LEFTX = getattr(pygame, "CONTROLLER_AXIS_LEFTX", -1)
_AXIS_LEFTY = getattr(pygame, "CONTROLLER_AXIS_LEFTY", -1)
_EV_ADDED = getattr(pygame, "CONTROLLERDEVICEADDED", -1)
_EV_REMOVED = getattr(pygame, "CONTROLLERDEVICEREMOVED", -1)
_EV_BTN_DOWN = getattr(pygame, "CONTROLLERBUTTONDOWN", -1)
_EV_BTN_UP = getattr(pygame, "CONTROLLERBUTTONUP", -1)
_EV_AXIS = getattr(pygame, "CONTROLLERAXISMOTION", -1)
_HAS_CONTROLLER_API = SOUTH != -1 and _EV_BTN_DOWN != -1

NINTENDO_NAMES = ("nintendo", "switch", "joy-con", "joycon", "pro controller")

Source = Tuple[int, str]  # (controller instance id, button or axis direction)


def is_nintendo(name: str) -> bool:
    low = (name or "").lower()
    return any(n in low for n in NINTENDO_NAMES)


# The game actions of the face buttons, by position
FACE_ACTIONS = {EAST: "jump", SOUTH: "dash", NORTH: "shoot", WEST: "shoot"}
# Used when settings binds no key to an action
FALLBACK_KEYS = {
    "jump": pygame.K_UP,
    "dash": pygame.K_SPACE,
    "shoot": pygame.K_x,
    "checkpoint": pygame.K_p,
}


def game_key(action: str) -> int:
    """The first key settings binds to a game action."""
    from scripts.settings import settings

    keys = settings.key_bindings.get("GameState", {}).get(action) or ()
    return keys[0] if keys else FALLBACK_KEYS[action]


def _back_key(state: str) -> int:
    if state == "PauseState" or state in TEXT_STATES:
        return pygame.K_ESCAPE
    # Escape quits the game from the title menu; Backspace is "back" everywhere
    return pygame.K_BACKSPACE


def button_key(button: int, state: str, nintendo: bool) -> Optional[int]:
    """The key a controller button stands for in `state`, or None."""
    if not _HAS_CONTROLLER_API:
        return None
    if button == _DPAD_LEFT:
        return pygame.K_LEFT
    if button == _DPAD_RIGHT:
        return pygame.K_RIGHT
    if button == _DPAD_DOWN:
        return pygame.K_DOWN

    if state in GAME_STATES:
        multiplayer = state == "MultiplayerGameState"
        if button == _DPAD_UP:
            return game_key("jump")
        if button in FACE_ACTIONS:
            return game_key(FACE_ACTIONS[button])
        if button == _LEFTSHOULDER:
            return game_key("dash")
        if button == _RIGHTSHOULDER:
            return game_key("shoot")
        if button == _BACK and not multiplayer:
            return game_key("checkpoint")  # save point
        if button == _START:
            return pygame.K_ESCAPE  # pause
        return None

    if button == _DPAD_UP:
        return pygame.K_UP
    confirm, back = (EAST, SOUTH) if nintendo else (SOUTH, EAST)
    if button == confirm:
        return pygame.K_RETURN
    if button == back:
        return _back_key(state)
    if button == _START:
        return pygame.K_ESCAPE if state == "PauseState" else pygame.K_RETURN
    if button in (_LEFTSHOULDER, _RIGHTSHOULDER):
        return pygame.K_TAB
    return None


def trigger_key(axis: int, state: str) -> Optional[int]:
    """ZL dashes and ZR shoots in the game; the triggers do nothing in menus."""
    if not _HAS_CONTROLLER_API or state not in GAME_STATES:
        return None
    if axis == _AXIS_TRIGGERLEFT:
        return game_key("dash")
    if axis == _AXIS_TRIGGERRIGHT:
        return game_key("shoot")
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

    def __init__(self, opener: Callable[[int], Any] = _open_controller) -> None:
        self._open = opener
        self._pads: Dict[int, object] = {}  # instance id -> Controller
        self._nintendo: Dict[int, bool] = {}
        self._held: Dict[Source, int] = {}  # what is down -> the key it pressed

    @staticmethod
    def start() -> "ControllerInput":
        """Start the controller subsystem; pads already plugged in arrive as
        CONTROLLERDEVICEADDED events on the first poll."""
        if not _HAS_CONTROLLER_API:
            return ControllerInput()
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
        if not _HAS_CONTROLLER_API:
            return list(events)
        out: List[pygame.event.Event] = []
        for e in events:
            if e.type == _EV_ADDED:
                self._add(e.device_index)
            elif e.type == _EV_REMOVED:
                self._remove(e.instance_id, out)
            elif e.type in (_EV_BTN_DOWN, _EV_BTN_UP):
                self._button(e, state, out)
            elif e.type == _EV_AXIS:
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
        if e.type == _EV_BTN_UP:
            self._release(source, out)
            return
        nintendo = self._nintendo.get(e.instance_id, True)
        self._press(source, button_key(e.button, state, nintendo), out)

    def _axis(self, e: pygame.event.Event, state: str, out: List[pygame.event.Event]) -> None:
        iid, value = e.instance_id, e.value / AXIS_MAX
        if e.axis in (_AXIS_TRIGGERLEFT, _AXIS_TRIGGERRIGHT):
            self._direction((iid, f"trigger{e.axis}"), value, trigger_key(e.axis, state), TRIGGER_PRESS, out)
        elif e.axis == _AXIS_LEFTX:
            self._direction((iid, "stick-left"), -value, pygame.K_LEFT, PRESS, out)
            self._direction((iid, "stick-right"), value, pygame.K_RIGHT, PRESS, out)
        elif e.axis == _AXIS_LEFTY:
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
