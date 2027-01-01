"""Game controller support (Switch Joy-Cons, Pro Controller, PS5 DualSense, Xbox).

The game reads its input as keyboard events: the InputRouter turns keys into
menu and pause actions, and the KeyboardManager (and Shadow Duel) drive the
ninja straight from the keys. Rather than teach every state about controllers,
this module turns controller buttons and sticks into the key presses a keyboard
player would make, so menus, the campaign, Shadow Duel, pause, result screens
and multiplayer all work with a controller without each needing its own code.

Three backends feed the same translator:
- Desktop SDL2 GameController (``pygame._sdl2.controller``) for Switch, PS5
  DualSense / DualSense Edge, PS4 DualShock, Xbox and other SDL-mapped pads.
- Browser W3C Gamepad API (``web_runtime.poll_web_gamepads``) on HTML5/WASM
  (itch.io / pygbag), where ``pygame._sdl2.controller`` is not shipped. The
  controls on a phone's screen come this way, too (scripts/touch_controls.py).
  Supports standard-mapped pads plus a raw-HID fallback for PlayStation pads
  (e.g. Firefox DualSense without standard mapping).
- Desktop raw ``pygame.joystick`` fallback for any controller SDL2 opens as a
  raw joystick without a GameControllerDB entry.

Buttons are read by *position* (``SDL_GAMECONTROLLER_USE_BUTTON_LABELS=0``), so
"south" is the bottom face button on every controller: B on a Switch, A on an
Xbox pad, Cross (X) on a PlayStation DualSense/DualShock pad.

The device names give each pad a family (scripts/input_devices.py), and each
family has a table of what its buttons do (scripts/bindings.py: `DEFAULT_PADS`,
changed by the player in Options -> Controls). The defaults:

=================  ===============  ===============  ===============  ===============
action             PlayStation      Xbox, others     Switch           Joy-Con (R) [1]
=================  ===============  ===============  ===============  ===============
jump               Cross, D-pad up  A, D-pad up      A, D-pad up      A
dash               Circle, L1 L2 R1 B, LB LT         B, L ZL          X, SL
shoot / katana     Square Tri., R2  X Y, RB RT       Y X, R ZR        B Y, SR
block (duel)       L1               LB               L                SL
shuriken (duel)    Triangle, R2     Y, RT            X, ZR            Y
start over [2]     Create           View             -                -
save point         touchpad         [3]              [3]              [3]
pause              Options          Menu             +                +
=================  ===============  ===============  ===============  ===============

[1] held sideways; macOS Safari / SDL2 report its printed labels as A=south,
B=east, X=west, Y=north.   [2] the duel too, and the pause menu and the screens
after a run.   [3] to be set in Options -> Controls.

The left stick and D-pad left / right always move, the stick down rolls and
Start / Options always pauses. A button presses the key bound to its action, so
the controller always does what that key does on a keyboard.

Menus (not remappable): stick / D-pad move through the list, Confirm/Back follow
the pad's convention (Switch: right confirms, bottom goes back; PS5/Xbox: bottom
confirms, right goes back), L/R (L1/R1) switch tabs, the left button upgrades,
removes or clears where a menu has that, and Start/Options chooses (or resumes
from pause).
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

# Must be set before pygame.init() / controller.init() (read when a pad opens)
os.environ.setdefault("SDL_GAMECONTROLLER_USE_BUTTON_LABELS", "0")
os.environ.setdefault("SDL_JOYSTICK_HIDAPI_PS5", "1")

import pygame  # noqa: E402

from scripts import bindings, web_runtime  # noqa: E402
from scripts.input_devices import (  # noqa: E402
    DEVICES,
    PAD_BUTTON,
    Devices,
    is_joycon_r,
    is_nintendo,
    is_playstation,
    menu_buttons,
)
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
DUEL_STATES = frozenset({"DuelGameState", "DuelNetGameState"})
PLAY_STATES = GAME_STATES | DUEL_STATES
# Text entry: Backspace deletes a letter there, so back is Escape
TEXT_STATES = frozenset({"JoinGameState", "FriendsState", "JoiningState"})

# Logical button/axis IDs matching SDL2's canonical enum values (work even if a
# pygame build omits the CONTROLLER_* attributes, e.g. on web builds)
SOUTH = getattr(pygame, "CONTROLLER_BUTTON_A", 0)
EAST = getattr(pygame, "CONTROLLER_BUTTON_B", 1)
WEST = getattr(pygame, "CONTROLLER_BUTTON_X", 2)
NORTH = getattr(pygame, "CONTROLLER_BUTTON_Y", 3)

_BACK = getattr(pygame, "CONTROLLER_BUTTON_BACK", 4)
_START = getattr(pygame, "CONTROLLER_BUTTON_START", 6)
_LEFTSTICK = getattr(pygame, "CONTROLLER_BUTTON_LEFTSTICK", 7)
_RIGHTSTICK = getattr(pygame, "CONTROLLER_BUTTON_RIGHTSTICK", 8)
_LEFTSHOULDER = getattr(pygame, "CONTROLLER_BUTTON_LEFTSHOULDER", 9)
_RIGHTSHOULDER = getattr(pygame, "CONTROLLER_BUTTON_RIGHTSHOULDER", 10)
_DPAD_UP = getattr(pygame, "CONTROLLER_BUTTON_DPAD_UP", 11)
_DPAD_DOWN = getattr(pygame, "CONTROLLER_BUTTON_DPAD_DOWN", 12)
_DPAD_LEFT = getattr(pygame, "CONTROLLER_BUTTON_DPAD_LEFT", 13)
_DPAD_RIGHT = getattr(pygame, "CONTROLLER_BUTTON_DPAD_RIGHT", 14)
# SDL_CONTROLLER_BUTTON_TOUCHPAD == 20 (PS4/PS5 touchpad click)
_TOUCHPAD = getattr(pygame, "CONTROLLER_BUTTON_TOUCHPAD", 20)

_AXIS_LEFTX = getattr(pygame, "CONTROLLER_AXIS_LEFTX", 0)
_AXIS_LEFTY = getattr(pygame, "CONTROLLER_AXIS_LEFTY", 1)
_AXIS_TRIGGERLEFT = getattr(pygame, "CONTROLLER_AXIS_TRIGGERLEFT", 4)
_AXIS_TRIGGERRIGHT = getattr(pygame, "CONTROLLER_AXIS_TRIGGERRIGHT", 5)

_EV_ADDED = getattr(pygame, "CONTROLLERDEVICEADDED", -1)
_EV_REMOVED = getattr(pygame, "CONTROLLERDEVICEREMOVED", -1)
_EV_BTN_DOWN = getattr(pygame, "CONTROLLERBUTTONDOWN", -1)
_EV_BTN_UP = getattr(pygame, "CONTROLLERBUTTONUP", -1)
_EV_AXIS = getattr(pygame, "CONTROLLERAXISMOTION", -1)

_EV_JOY_ADDED = getattr(pygame, "JOYDEVICEADDED", -1)
_EV_JOY_REMOVED = getattr(pygame, "JOYDEVICEREMOVED", -1)
_EV_JOY_BTN_DOWN = getattr(pygame, "JOYBUTTONDOWN", -1)
_EV_JOY_BTN_UP = getattr(pygame, "JOYBUTTONUP", -1)
_EV_JOY_AXIS = getattr(pygame, "JOYAXISMOTION", -1)
_EV_JOY_HAT = getattr(pygame, "JOYHATMOTION", -1)

_HAS_CONTROLLER_API = _EV_BTN_DOWN != -1 and _EV_ADDED != -1

# SDL button / trigger axis -> its name in the binding tables (scripts/bindings.py)
BUTTON_NAMES: Dict[int, str] = {
    SOUTH: "south",
    EAST: "east",
    WEST: "west",
    NORTH: "north",
    _BACK: "back",
    _START: "start",
    _LEFTSTICK: "l3",
    _RIGHTSTICK: "r3",
    _LEFTSHOULDER: "l1",
    _RIGHTSHOULDER: "r1",
    _DPAD_UP: "dpad_up",
    _DPAD_DOWN: "dpad_down",
    _DPAD_LEFT: "dpad_left",
    _DPAD_RIGHT: "dpad_right",
    _TOUCHPAD: "touchpad",
}
TRIGGER_NAMES: Dict[int, str] = {_AXIS_TRIGGERLEFT: "l2", _AXIS_TRIGGERRIGHT: "r2"}

# W3C Standard Gamepad button index -> logical SDL button
_W3C_STANDARD_BUTTONS: Dict[int, int] = {
    0: SOUTH,
    1: EAST,
    2: WEST,
    3: NORTH,
    4: _LEFTSHOULDER,
    5: _RIGHTSHOULDER,
    8: _BACK,
    9: _START,
    10: _LEFTSTICK,
    11: _RIGHTSTICK,
    12: _DPAD_UP,
    13: _DPAD_DOWN,
    14: _DPAD_LEFT,
    15: _DPAD_RIGHT,
    17: _TOUCHPAD,
}

# Raw PlayStation DualSense / DualShock HID button index -> logical SDL button
# (used when Firefox/OS drops to mapping == "" or desktop SDL lacks a mapping)
_PS_RAW_BUTTONS: Dict[int, int] = {
    0: WEST,  # Square
    1: SOUTH,  # Cross
    2: EAST,  # Circle
    3: NORTH,  # Triangle
    4: _LEFTSHOULDER,  # L1
    5: _RIGHTSHOULDER,  # R1
    8: _BACK,  # Create / Share
    9: _START,  # Options
    10: _LEFTSTICK,  # L3
    11: _RIGHTSTICK,  # R3
    13: _TOUCHPAD,  # Touchpad click (raw DualSense / DualShock HID)
}

_HAT_DIRS: Tuple[Tuple[bool, bool, bool, bool], ...] = (
    (True, False, False, False),  # 0: Up
    (True, False, False, True),  # 1: Up-Right
    (False, False, False, True),  # 2: Right
    (False, True, False, True),  # 3: Down-Right
    (False, True, False, False),  # 4: Down
    (False, True, True, False),  # 5: Down-Left
    (False, False, True, False),  # 6: Left
    (True, False, True, False),  # 7: Up-Left
)

Source = Tuple[int, str]  # (controller instance id, button name or stick direction)
NO_KEY = 0  # a held button that pressed no key (pygame.K_UNKNOWN)
WebPoller = Callable[[], List[Dict[str, Any]]]


# D-pad buttons that move, whatever the binding tables say: action, menu key
_MOVES = {"dpad_left": ("left", pygame.K_LEFT), "dpad_right": ("right", pygame.K_RIGHT)}
# Where the button that starts the level over works outside of it
RETRY_STATES = frozenset({"PauseState", "LevelCompleteState", "GameOverState"})
# What the left face button does in the menus that have a third action
WEST_KEYS = {
    "ArmoryState": pygame.K_u,  # upgrade
    "FriendsState": pygame.K_DELETE,  # remove a friend
    "ControlsState": pygame.K_DELETE,  # clear a binding
}


def _back_key(state: str) -> int:
    if state == "PauseState" or state in TEXT_STATES:
        return pygame.K_ESCAPE
    # Escape quits the game from the title menu; Backspace is "back" everywhere
    return pygame.K_BACKSPACE


def _play_key(button: str, state: str, family: str) -> Optional[int]:
    """The key of what a button is bound to, in a level or a duel."""
    duel = state in DUEL_STATES
    action = _MOVES[button][0] if button in _MOVES else bindings.pad_action(family, button, duel)
    if action is None:
        return None
    if action == "pause_toggle":
        return pygame.K_ESCAPE  # pause, or leave the duel
    if duel and action == "checkpoint":
        action = "restart"  # the duel has no save points
    if state == "MultiplayerGameState" and action in ("checkpoint", "restart"):
        return None
    return bindings.key_for(action, duel)


def button_key(button: str, state: str, family: str) -> Optional[int]:
    """The key a controller button (its name) stands for in `state`, or None."""
    if state in PLAY_STATES:
        return _play_key(button, state, family)
    if button in _MOVES:
        return _MOVES[button][1]
    confirm, back = menu_buttons(family)
    if button == confirm:
        return pygame.K_RETURN
    if button == back:
        return _back_key(state)
    if button == "west":
        return WEST_KEYS.get(state)
    if button == "start":
        return pygame.K_ESCAPE if state == "PauseState" else pygame.K_RETURN
    if state in RETRY_STATES and bindings.pad_action(family, button) == "restart":
        return bindings.key_for("restart")
    return {"dpad_up": pygame.K_UP, "dpad_down": pygame.K_DOWN, "l1": pygame.K_TAB, "r1": pygame.K_TAB}.get(button)


def _decode_hid_hat(value: float) -> Tuple[bool, bool, bool, bool]:
    """Decode an 8-way HID hat encoded onto a [-1, +1] axis (e.g. Firefox DualSense)."""
    if value < -1.05 or value > 1.05:
        return (False, False, False, False)
    step = round((value + 1.0) * 3.5)
    if 0 <= step <= 7:
        expected = step * (2.0 / 7.0) - 1.0
        if abs(value - expected) < 0.08:
            return _HAT_DIRS[step]
    return (False, False, False, False)


def _key_event(kind: int, key: int) -> pygame.event.Event:
    return pygame.event.Event(kind, {"key": key, "mod": 0, "unicode": "", "scancode": 0, "controller": True})


def _controller_module() -> Any:  # pragma: no cover - platform dependent
    try:
        from pygame._sdl2 import controller

        return controller
    except Exception:
        return None


def _open_controller(device_index: int) -> Any:  # pragma: no cover - needs a real pad
    mod = _controller_module()
    if mod is None:
        raise RuntimeError("pygame._sdl2.controller unavailable")
    return mod.Controller(device_index)


def _open_joystick(device_index: int) -> Any:  # pragma: no cover - needs a real pad
    joy = pygame.joystick.Joystick(device_index)
    if hasattr(joy, "init"):
        joy.init()
    return joy


class ControllerInput:
    """Turns controller events into the key events a keyboard player makes.

    Call ``translate(events, state_name)`` once per frame on the polled events:
    it returns them with the controller events replaced by key events. Each
    pressed button or stick direction remembers the key it pressed, so the key
    is let go even if the state (and with it the layout) changed while the
    button was held.
    """

    def __init__(
        self,
        opener: Callable[[int], Any] = _open_controller,
        *,
        web_poller: Optional[WebPoller] = None,
        joy_opener: Callable[[int], Any] = _open_joystick,
        is_sdl_controller: Optional[Callable[[int], bool]] = None,
        devices: Optional[Devices] = None,
    ) -> None:
        self.devices = Devices() if devices is None else devices
        self._open = opener
        self._joy_open = joy_opener
        self._web_poller = web_poller
        self._is_sdl_controller_fn = is_sdl_controller
        self._pads: Dict[int, object] = {}  # SDL instance id -> Controller
        self._raw_joys: Dict[int, object] = {}  # SDL instance id -> raw Joystick fallback
        self._raw_ps: Dict[int, bool] = {}  # raw Joystick instance id -> PlayStation raw HID
        self._web_pads: Dict[int, str] = {}  # synthetic negative id -> browser gamepad id
        self._held: Dict[Source, int] = {}  # what is down -> the key it pressed

    @staticmethod
    def start() -> "ControllerInput":
        """Start controller input for desktop (SDL2) or browser (Gamepad API)."""
        if web_runtime.is_web():
            return ControllerInput(web_poller=web_runtime.poll_web_gamepads, devices=DEVICES)

        mod = _controller_module()
        if mod is not None and _HAS_CONTROLLER_API:
            try:
                mod.init()
            except Exception as exc:  # pragma: no cover - SDL without controller support
                log.warn(f"controller support unavailable: {exc}")
                mod = None

        pads = ControllerInput(
            is_sdl_controller=(lambda idx: bool(mod.is_controller(idx))) if mod is not None else (lambda _idx: False),
            devices=DEVICES,
        )

        # Open controllers already plugged in / paired via Bluetooth before start()
        if mod is not None:
            try:
                for i in range(mod.get_count()):
                    if mod.is_controller(i):
                        pads._add(i)
            except Exception as exc:  # pragma: no cover - SDL quirk
                log.warn(f"could not scan controllers: {exc}")

        try:
            if not pygame.joystick.get_init():
                pygame.joystick.init()
            for i in range(pygame.joystick.get_count()):
                if not pads._is_sdl_controller(i):
                    pads._add_raw_joystick(i)
        except Exception as exc:  # pragma: no cover - headless/no-joystick safe
            log.warn(f"joystick fallback unavailable: {exc}")

        return pads

    @property
    def connected(self) -> int:
        return len(self.devices.pads)

    def translate(self, events: Iterable[pygame.event.Event], state: str) -> List[pygame.event.Event]:
        out: List[pygame.event.Event] = []
        for e in events:
            etype = e.type
            if _HAS_CONTROLLER_API and etype == _EV_ADDED:
                self._add(e.device_index)
            elif _HAS_CONTROLLER_API and etype == _EV_REMOVED:
                self._remove(e.instance_id, out)
            elif _HAS_CONTROLLER_API and etype in (_EV_BTN_DOWN, _EV_BTN_UP):
                self._set_button(e.instance_id, e.button, etype == _EV_BTN_DOWN, state, out)
            elif _HAS_CONTROLLER_API and etype == _EV_AXIS:
                self._axis(e.instance_id, e.axis, e.value / AXIS_MAX, state, out)
            elif etype == _EV_JOY_ADDED:
                if self._web_poller is None and not self._is_sdl_controller(e.device_index):
                    self._add_raw_joystick(e.device_index)
            elif etype == _EV_JOY_REMOVED:
                if e.instance_id in self._raw_joys:
                    self._remove_raw_joystick(e.instance_id, out)
            elif etype in (_EV_JOY_BTN_DOWN, _EV_JOY_BTN_UP):
                if e.instance_id in self._raw_joys:
                    self._raw_joy_button(e.instance_id, e.button, etype == _EV_JOY_BTN_DOWN, state, out)
            elif etype == _EV_JOY_AXIS:
                if e.instance_id in self._raw_joys:
                    self._raw_joy_axis(e.instance_id, e.axis, float(e.value), state, out)
            elif etype == _EV_JOY_HAT:
                if e.instance_id in self._raw_joys:
                    self._raw_joy_hat(e.instance_id, e.value, state, out)
            else:
                finger = getattr(e, "touch", False)  # SDL makes mouse events of a tap on the picture
                if etype in (pygame.KEYDOWN, pygame.MOUSEBUTTONDOWN) and not finger:
                    self.devices.use(None)
                out.append(e)

        if self._web_poller is not None:
            self._poll_web_pads(state, out)

        return out

    # --- devices -------------------------------------------------------

    def _is_sdl_controller(self, device_index: int) -> bool:
        if self._is_sdl_controller_fn is not None:
            try:
                return bool(self._is_sdl_controller_fn(device_index))
            except Exception:
                return False
        return True  # tests passing only a custom opener treat SDL controller as primary

    def _add(self, device_index: int) -> None:
        try:
            pad = self._open(device_index)
        except Exception as exc:
            log.warn(f"could not open controller {device_index}: {exc}")
            return
        iid = pad.as_joystick().get_instance_id()
        if iid in self._pads:
            return
        # If previously opened as raw joystick, upgrade cleanly to SDL GameController
        self._raw_joys.pop(iid, None)
        self._raw_ps.pop(iid, None)
        self._pads[iid] = pad
        name = getattr(pad, "name", "") or ""
        self.devices.add(iid, name)
        log.info(f"controller connected: {name or iid}")

    def _remove(self, iid: int, out: List[pygame.event.Event]) -> None:
        self._pads.pop(iid, None)
        self._raw_joys.pop(iid, None)
        self._raw_ps.pop(iid, None)
        self._web_pads.pop(iid, None)
        self.devices.remove(iid)
        for source in [s for s in self._held if s[0] == iid]:
            self._release(source, out)
        log.info(f"controller disconnected: {iid}")

    def _add_raw_joystick(self, device_index: int) -> None:
        try:
            joy = self._joy_open(device_index)
        except Exception as exc:
            log.warn(f"could not open joystick {device_index}: {exc}")
            return
        iid = joy.get_instance_id()
        if iid in self._pads or iid in self._raw_joys:
            return
        name = joy.get_name() if hasattr(joy, "get_name") else getattr(joy, "name", "")
        name = str(name or "")
        self._raw_joys[iid] = joy
        self._raw_ps[iid] = is_playstation(name)
        self.devices.add(iid, name)
        log.info(f"joystick connected: {name or iid}")

    def _remove_raw_joystick(self, iid: int, out: List[pygame.event.Event]) -> None:
        self._remove(iid, out)

    # --- browser Gamepad API -------------------------------------------

    def _poll_web_pads(self, state: str, out: List[pygame.event.Event]) -> None:
        if self._web_poller is None:
            return
        try:
            snapshots = self._web_poller()
        except Exception:
            return

        seen_ids: set[int] = set()
        for snap in snapshots:
            idx = int(snap.get("i", 0))
            iid = -(idx + 1)
            seen_ids.add(iid)
            name = str(snap.get("id", "") or "")
            mapping = str(snap.get("m", "") or "")
            if iid not in self._web_pads:
                self._web_pads[iid] = name
                if self.devices.add(iid, name).touch:  # (they come with the first touch)
                    self.devices.use(iid)
                log.info(f"web controller connected: {name or idx} (mapping={mapping or 'raw'})")

            mask = int(snap.get("p", 0))
            vals: Sequence[float] = snap.get("v") or ()
            axes: Sequence[float] = snap.get("a") or ()
            raw_ps = mapping != "standard" and is_playstation(name)
            btn_table = _PS_RAW_BUTTONS if raw_ps else _W3C_STANDARD_BUTTONS

            # Digital face / shoulder / start / back / touchpad / (standard) d-pad buttons
            for raw_idx, logical_btn in btn_table.items():
                pressed = (
                    bool(mask & (1 << raw_idx))
                    if raw_idx < 30
                    else (raw_idx < len(vals) and float(vals[raw_idx]) > TRIGGER_PRESS)
                )
                self._set_button(iid, logical_btn, pressed, state, out)

            # Triggers (W3C standard buttons 6 & 7 carry analog 0..1 values; raw PS digital 6 & 7)
            for raw_idx, trig_axis in ((6, _AXIS_TRIGGERLEFT), (7, _AXIS_TRIGGERRIGHT)):
                pressed = bool(mask & (1 << raw_idx))
                val = float(vals[raw_idx]) if raw_idx < len(vals) else 0.0
                if pressed and val == 0.0:
                    val = 1.0
                elif raw_ps:
                    val = 1.0 if pressed else 0.0
                self._trigger(iid, trig_axis, val, state, out)

            # Raw PlayStation D-pad (Firefox HID hat on axis 9, or fallback buttons 12..15)
            if raw_ps:
                if len(axes) >= 10:
                    up, down, left, right = _decode_hid_hat(float(axes[9]))
                    self._set_button(iid, _DPAD_UP, up, state, out)
                    self._set_button(iid, _DPAD_DOWN, down, state, out)
                    self._set_button(iid, _DPAD_LEFT, left, state, out)
                    self._set_button(iid, _DPAD_RIGHT, right, state, out)
                elif len(vals) >= 16:
                    for raw_idx, logical_btn in (
                        (12, _DPAD_UP),
                        (13, _DPAD_DOWN),
                        (14, _DPAD_LEFT),
                        (15, _DPAD_RIGHT),
                    ):
                        self._set_button(iid, logical_btn, bool(mask & (1 << raw_idx)), state, out)

            # Left analog stick (axes 0, 1)
            if len(axes) >= 1:
                self._stick_x(iid, float(axes[0]), state, out)
            if len(axes) >= 2:
                self._stick_y(iid, float(axes[1]), state, out)

        for old_iid in [pid for pid in self._web_pads if pid not in seen_ids]:
            self._remove(old_iid, out)

    # --- raw desktop joystick fallback ---------------------------------

    def _raw_joy_button(self, iid: int, raw_btn: int, pressed: bool, state: str, out: List[pygame.event.Event]) -> None:
        table = _PS_RAW_BUTTONS if self._raw_ps.get(iid) else _W3C_STANDARD_BUTTONS
        if raw_btn in (6, 7):
            trig_axis = _AXIS_TRIGGERLEFT if raw_btn == 6 else _AXIS_TRIGGERRIGHT
            self._trigger(iid, trig_axis, 1.0 if pressed else 0.0, state, out)
            return
        logical = table.get(raw_btn)
        if logical is not None:
            self._set_button(iid, logical, pressed, state, out)

    def _raw_joy_axis(self, iid: int, raw_axis: int, value: float, state: str, out: List[pygame.event.Event]) -> None:
        if raw_axis == 0:
            self._stick_x(iid, value, state, out)
        elif raw_axis == 1:
            self._stick_y(iid, value, state, out)

    def _raw_joy_hat(self, iid: int, hat: Tuple[int, int], state: str, out: List[pygame.event.Event]) -> None:
        hx, hy = hat
        self._set_button(iid, _DPAD_LEFT, hx < 0, state, out)
        self._set_button(iid, _DPAD_RIGHT, hx > 0, state, out)
        self._set_button(iid, _DPAD_UP, hy > 0, state, out)
        self._set_button(iid, _DPAD_DOWN, hy < 0, state, out)

    # --- shared translation --------------------------------------------

    def _press(self, source: Source, key: Optional[int], out: List[pygame.event.Event]) -> None:
        if source in self._held:
            return
        iid, button = source
        self.devices.use(iid)
        if self.devices.capturing:
            # The Controls screen asks for a button: name it, and press no key until it is let go
            if not button.startswith("stick"):
                self._held[source] = NO_KEY
                out.append(pygame.event.Event(PAD_BUTTON, {"button": button, "family": self._family(iid)}))
            return
        if key is None:
            return
        self._held[source] = key
        # Another source may already hold this key (D-pad and stick at once)
        if list(self._held.values()).count(key) == 1:
            out.append(_key_event(pygame.KEYDOWN, key))

    def _release(self, source: Source, out: List[pygame.event.Event]) -> None:
        key = self._held.pop(source, NO_KEY)
        if key != NO_KEY and key not in self._held.values():
            out.append(_key_event(pygame.KEYUP, key))

    def _family(self, iid: int) -> str:
        pad = self.devices.pads.get(iid)
        return pad.family if pad is not None else "generic"

    def _set_button(self, iid: int, button: int, pressed: bool, state: str, out: List[pygame.event.Event]) -> None:
        name = BUTTON_NAMES.get(button)
        if name is None:
            return
        if pressed:
            self._press((iid, name), button_key(name, state, self._family(iid)), out)
        else:
            self._release((iid, name), out)

    def _trigger(self, iid: int, axis: int, value: float, state: str, out: List[pygame.event.Event]) -> None:
        name = TRIGGER_NAMES[axis]
        self._direction((iid, name), value, button_key(name, state, self._family(iid)), TRIGGER_PRESS, out)

    def _stick_x(self, iid: int, value: float, state: str, out: List[pygame.event.Event]) -> None:
        left, right = pygame.K_LEFT, pygame.K_RIGHT
        if state in PLAY_STATES:
            duel = state in DUEL_STATES
            left, right = bindings.key_for("left", duel), bindings.key_for("right", duel)
        self._direction((iid, "stick-left"), -value, left, PRESS, out)
        self._direction((iid, "stick-right"), value, right, PRESS, out)

    def _stick_y(self, iid: int, value: float, state: str, out: List[pygame.event.Event]) -> None:
        # In gameplay the stick only rolls: pushing up must not jump
        up: Optional[int] = pygame.K_UP
        down, down_press = pygame.K_DOWN, PRESS
        if state in PLAY_STATES:
            up, down, down_press = None, bindings.key_for("roll", state in DUEL_STATES), ROLL_PRESS
        self._direction((iid, "stick-up"), -value, up, PRESS, out)
        self._direction((iid, "stick-down"), value, down, down_press, out)

    def _axis(self, iid: int, axis: int, value: float, state: str, out: List[pygame.event.Event]) -> None:
        if axis in TRIGGER_NAMES:
            self._trigger(iid, axis, value, state, out)
        elif axis == _AXIS_LEFTX:
            self._stick_x(iid, value, state, out)
        elif axis == _AXIS_LEFTY:
            self._stick_y(iid, value, state, out)

    def _direction(
        self, source: Source, amount: float, key: Optional[int], press: float, out: List[pygame.event.Event]
    ) -> None:
        if source in self._held:
            if amount < RELEASE:
                self._release(source, out)
        elif amount > press:
            self._press(source, key, out)


__all__ = ["ControllerInput", "button_key", "is_joycon_r", "is_nintendo", "is_playstation"]
