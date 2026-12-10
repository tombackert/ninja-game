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
  (itch.io / pygbag), where ``pygame._sdl2.controller`` is not shipped.
  Supports standard-mapped pads plus a raw-HID fallback for PlayStation pads
  (e.g. Firefox DualSense without standard mapping).
- Desktop raw ``pygame.joystick`` fallback for any controller SDL2 opens as a
  raw joystick without a GameControllerDB entry.

Buttons are read by *position* (``SDL_GAMECONTROLLER_USE_BUTTON_LABELS=0``), so
"south" is the bottom face button on every controller: B on a Switch, A on an
Xbox pad, Cross (X) on a PlayStation DualSense/DualShock pad.

Gameplay layout:
- Nintendo Switch single sideways Joy-Con (R) (macOS Safari / SDL2 report
  printed labels A=south, B=east, X=west, Y=north):
    bottom  (A)                jump
    right   (X), SL            dash
    top, left  (Y, B), SR      shoot
    stick                      run, roll
    +                          pause

- Nintendo Switch Pro Controller / combined Joy-Con (L/R):
    right   (A)                jump
    bottom  (B), L / ZL        dash
    top, left  (X, Y), R / ZR  shoot
    stick / D-pad              run, roll
    -                          save point
    +                          pause

- PlayStation (PS5 DualSense / PS4):
    bottom  (Cross)            jump
    right   (Circle)           dash
    left, top  (Square / Tri)  shoot  (Duel: Square=katana, Triangle=shuriken)
    L1 / L2 / R1               dash   (Duel: L1=block/parry, L2/R1=dash)
    R2                         shoot  (Duel: R2=shuriken)
    stick / D-pad              run, roll
    Create / Touchpad          save point  (Duel: restart/setup)
    Options                    pause       (Duel: leave)

- Xbox & other standard pads:
    bottom  (A)                jump
    right   (B)                dash
    left, top  (X, Y)          shoot  (Duel: X=katana, Y=shuriken)
    LB / LT                    dash   (Duel: LB=block/parry, LT=dash)
    RB / RT                    shoot  (Duel: RB=katana, RT=shuriken)
    stick / D-pad              run, roll
    View                       save point  (Duel: restart/setup)
    Menu                       pause       (Duel: leave)

A button presses the first key ``settings.key_bindings["GameState"]`` binds to
its action, so the controller always does what that key does on a keyboard.

Menus: stick / D-pad move through the list, Confirm/Back follow the pad's
convention (Switch: right confirms, bottom goes back; PS5/Xbox: bottom
confirms, right goes back), L/R (L1/R1) switch tabs, and Start/Options chooses
(or resumes from pause).
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

# Must be set before pygame.init() / controller.init() (read when a pad opens)
os.environ.setdefault("SDL_GAMECONTROLLER_USE_BUTTON_LABELS", "0")
os.environ.setdefault("SDL_JOYSTICK_HIDAPI_PS5", "1")

import pygame  # noqa: E402

from scripts import web_runtime  # noqa: E402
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

NINTENDO_NAMES = ("nintendo", "switch", "joy-con", "joycon", "pro controller", "057e")
JOYCON_R_NAMES = ("joy-con (r)", "joycon (r)", "joy-con r", "2007")
PLAYSTATION_NAMES = (
    "dualsense",
    "dualshock",
    "playstation",
    "ps5",
    "ps4",
    "054c",
    "0ce6",
    "0df2",
    "09cc",
    "05c4",
)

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

Source = Tuple[int, str]  # (controller instance id, button or axis direction)
WebPoller = Callable[[], List[Dict[str, Any]]]


def is_nintendo(name: str) -> bool:
    low = (name or "").lower()
    return any(n in low for n in NINTENDO_NAMES)


def is_joycon_r(name: str) -> bool:
    """Return True for a single Right Joy-Con (R), not a combined L/R pair."""
    low = (name or "").lower()
    return any(n in low for n in JOYCON_R_NAMES)


def is_playstation(name: str) -> bool:
    low = (name or "").lower()
    return any(p in low for p in PLAYSTATION_NAMES)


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


def _face_actions(nintendo: bool, joycon_r: bool = False) -> Dict[int, str]:
    if joycon_r:
        # Single sideways Joy-Con (R) on macOS (Safari GCController & SDL2):
        # SOUTH=A (bottom, jump), WEST=X (right, dash), NORTH=Y & EAST=B (shoot)
        return {SOUTH: "jump", WEST: "dash", NORTH: "shoot", EAST: "shoot"}
    if nintendo:
        return {EAST: "jump", SOUTH: "dash", NORTH: "shoot", WEST: "shoot"}
    # PlayStation (Cross=jump, Circle=dash) and Xbox (A=jump, B=dash)
    return {SOUTH: "jump", EAST: "dash", NORTH: "shoot", WEST: "shoot"}


# Kept for compatibility with callers inspecting the default positional table
FACE_ACTIONS = _face_actions(True)


def button_key(
    button: int,
    state: str,
    nintendo: bool,
    playstation: bool = False,
    joycon_r: bool = False,
) -> Optional[int]:
    """The key a controller button stands for in `state`, or None."""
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
        face = _face_actions(nintendo, joycon_r=joycon_r)
        if button in face:
            return game_key(face[button])
        if button == _LEFTSHOULDER:
            return game_key("dash")
        if button == _RIGHTSHOULDER:
            # Shooter layout on PS5/PlayStation: R1 dashes, R2 shoots
            return game_key("dash") if playstation else game_key("shoot")
        if button in (_BACK, _TOUCHPAD) and not multiplayer:
            return game_key("checkpoint")  # save point
        if button == _START:
            return pygame.K_ESCAPE  # pause
        return None

    if state in DUEL_STATES:
        if button == _DPAD_UP:
            return game_key("jump")
        if joycon_r:
            jump_btn, dash_btn, katana_btn = SOUTH, WEST, EAST
        elif nintendo:
            jump_btn, dash_btn, katana_btn = EAST, SOUTH, WEST
        else:
            jump_btn, dash_btn, katana_btn = SOUTH, EAST, WEST
        if button == jump_btn:
            return game_key("jump")
        if button == dash_btn:
            return game_key("dash")
        if button == katana_btn:
            return game_key("shoot")  # katana slash
        if button == _RIGHTSHOULDER:
            return game_key("dash") if playstation else game_key("shoot")
        if button == NORTH:
            return pygame.K_c  # shuriken
        if button == _LEFTSHOULDER:
            return pygame.K_LSHIFT  # block / parry
        if button in (_BACK, _TOUCHPAD):
            return pygame.K_r  # restart / setup
        if button == _START:
            return pygame.K_ESCAPE  # leave duel
        return None

    if button == _DPAD_UP:
        return pygame.K_UP
    if joycon_r:
        confirm, back = SOUTH, EAST  # A confirms, B goes back
    else:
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
    """L2/ZL dashes and R2/ZR shoots (or throws shuriken in Duel); idle in menus."""
    if state in GAME_STATES:
        if axis == _AXIS_TRIGGERLEFT:
            return game_key("dash")
        if axis == _AXIS_TRIGGERRIGHT:
            return game_key("shoot")
        return None
    if state in DUEL_STATES:
        if axis == _AXIS_TRIGGERLEFT:
            return game_key("dash")
        if axis == _AXIS_TRIGGERRIGHT:
            return pygame.K_c  # shuriken
    return None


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
    ) -> None:
        self._open = opener
        self._joy_open = joy_opener
        self._web_poller = web_poller
        self._is_sdl_controller_fn = is_sdl_controller
        self._pads: Dict[int, object] = {}  # SDL instance id -> Controller
        self._raw_joys: Dict[int, object] = {}  # SDL instance id -> raw Joystick fallback
        self._raw_ps: Dict[int, bool] = {}  # raw Joystick instance id -> PlayStation raw HID
        self._web_pads: Dict[int, str] = {}  # synthetic negative id -> browser gamepad id
        self._nintendo: Dict[int, bool] = {}
        self._joycon_r: Dict[int, bool] = {}
        self._playstation: Dict[int, bool] = {}
        self._held: Dict[Source, int] = {}  # what is down -> the key it pressed

    @staticmethod
    def start() -> "ControllerInput":
        """Start controller input for desktop (SDL2) or browser (Gamepad API)."""
        if web_runtime.is_web():
            return ControllerInput(web_poller=web_runtime.poll_web_gamepads)

        mod = _controller_module()
        if mod is not None and _HAS_CONTROLLER_API:
            try:
                mod.init()
            except Exception as exc:  # pragma: no cover - SDL without controller support
                log.warn(f"controller support unavailable: {exc}")
                mod = None

        pads = ControllerInput(
            is_sdl_controller=(lambda idx: bool(mod.is_controller(idx))) if mod is not None else (lambda _idx: False)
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
        return len(self._pads) + len(self._raw_joys) + len(self._web_pads)

    def translate(self, events: Iterable[pygame.event.Event], state: str) -> List[pygame.event.Event]:
        out: List[pygame.event.Event] = []
        for e in events:
            etype = e.type
            if _HAS_CONTROLLER_API and etype == _EV_ADDED:
                self._add(e.device_index)
            elif _HAS_CONTROLLER_API and etype == _EV_REMOVED:
                self._remove(e.instance_id, out)
            elif _HAS_CONTROLLER_API and etype in (_EV_BTN_DOWN, _EV_BTN_UP):
                self._button(e.instance_id, e.button, etype == _EV_BTN_DOWN, state, out)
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
        self._nintendo[iid] = is_nintendo(name)
        self._joycon_r[iid] = is_joycon_r(name)
        self._playstation[iid] = is_playstation(name)
        log.info(f"controller connected: {name or iid}")

    def _remove(self, iid: int, out: List[pygame.event.Event]) -> None:
        self._pads.pop(iid, None)
        self._raw_joys.pop(iid, None)
        self._raw_ps.pop(iid, None)
        self._web_pads.pop(iid, None)
        self._nintendo.pop(iid, None)
        self._joycon_r.pop(iid, None)
        self._playstation.pop(iid, None)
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
        self._nintendo[iid] = is_nintendo(name)
        self._joycon_r[iid] = is_joycon_r(name)
        self._playstation[iid] = is_playstation(name)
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
                self._nintendo[iid] = is_nintendo(name)
                self._joycon_r[iid] = is_joycon_r(name)
                self._playstation[iid] = is_playstation(name)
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
                self._direction(
                    (iid, f"trigger{trig_axis}"),
                    val,
                    trigger_key(trig_axis, state),
                    TRIGGER_PRESS,
                    out,
                )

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
                self._stick_x(iid, float(axes[0]), out)
            if len(axes) >= 2:
                self._stick_y(iid, float(axes[1]), state, out)

        for old_iid in [pid for pid in self._web_pads if pid not in seen_ids]:
            self._remove(old_iid, out)

    # --- raw desktop joystick fallback ---------------------------------

    def _raw_joy_button(self, iid: int, raw_btn: int, pressed: bool, state: str, out: List[pygame.event.Event]) -> None:
        table = _PS_RAW_BUTTONS if self._raw_ps.get(iid) else _W3C_STANDARD_BUTTONS
        if raw_btn in (6, 7):
            trig_axis = _AXIS_TRIGGERLEFT if raw_btn == 6 else _AXIS_TRIGGERRIGHT
            self._direction(
                (iid, f"trigger{trig_axis}"),
                1.0 if pressed else 0.0,
                trigger_key(trig_axis, state),
                TRIGGER_PRESS,
                out,
            )
            return
        logical = table.get(raw_btn)
        if logical is not None:
            self._button(iid, logical, pressed, state, out)

    def _raw_joy_axis(self, iid: int, raw_axis: int, value: float, state: str, out: List[pygame.event.Event]) -> None:
        if raw_axis == 0:
            self._stick_x(iid, value, out)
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

    def _set_button(self, iid: int, button: int, pressed: bool, state: str, out: List[pygame.event.Event]) -> None:
        source = (iid, f"button{button}")
        if pressed:
            if source not in self._held:
                nintendo = self._nintendo.get(iid, False)
                playstation = self._playstation.get(iid, False)
                joycon_r = self._joycon_r.get(iid, False)
                self._press(source, button_key(button, state, nintendo, playstation, joycon_r), out)
        elif source in self._held:
            self._release(source, out)

    def _button(self, iid: int, button: int, pressed: bool, state: str, out: List[pygame.event.Event]) -> None:
        source = (iid, f"button{button}")
        if not pressed:
            self._release(source, out)
            return
        nintendo = self._nintendo.get(iid, False)
        playstation = self._playstation.get(iid, False)
        joycon_r = self._joycon_r.get(iid, False)
        self._press(source, button_key(button, state, nintendo, playstation, joycon_r), out)

    def _stick_x(self, iid: int, value: float, out: List[pygame.event.Event]) -> None:
        self._direction((iid, "stick-left"), -value, pygame.K_LEFT, PRESS, out)
        self._direction((iid, "stick-right"), value, pygame.K_RIGHT, PRESS, out)

    def _stick_y(self, iid: int, value: float, state: str, out: List[pygame.event.Event]) -> None:
        # In gameplay the stick only rolls: pushing up must not jump
        in_play = state in PLAY_STATES
        up = None if in_play else pygame.K_UP
        down_press = ROLL_PRESS if in_play else PRESS
        self._direction((iid, "stick-up"), -value, up, PRESS, out)
        self._direction((iid, "stick-down"), value, pygame.K_DOWN, down_press, out)

    def _axis(self, iid: int, axis: int, value: float, state: str, out: List[pygame.event.Event]) -> None:
        if axis in (_AXIS_TRIGGERLEFT, _AXIS_TRIGGERRIGHT):
            self._direction((iid, f"trigger{axis}"), value, trigger_key(axis, state), TRIGGER_PRESS, out)
        elif axis == _AXIS_LEFTX:
            self._stick_x(iid, value, out)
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


__all__ = ["ControllerInput", "button_key", "trigger_key", "is_joycon_r", "is_nintendo", "is_playstation"]
