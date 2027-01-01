"""The connected controllers and the device the player used last.

`ControllerInput` (scripts/controller_input.py) keeps `DEVICES` up to date; the
Controls screen shows it, and the hints name the buttons of the device in use:
`prompt("select")` is ENTER, Cross or A. Menu texts (data/strings.json) write
such a button as ``<select>``, which `fill_prompts` replaces.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional

import pygame

from scripts import bindings

# Posted instead of key events while `Devices.capturing`: button (its name), family
PAD_BUTTON = pygame.event.custom_type()

TOUCH_NAME = "Touch controls"  # as the page calls them (packaging/touch_controls.js)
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
XBOX_NAMES = ("xbox", "x360", "xinput", "045e")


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


def family_of(name: str) -> str:
    """The controller family (a key of bindings.DEFAULT_PADS) of a device name."""
    if name == TOUCH_NAME:
        return "touch"
    if is_joycon_r(name):
        return "joycon"
    if is_nintendo(name):
        return "switch"
    if is_playstation(name):
        return "playstation"
    if any(n in (name or "").lower() for n in XBOX_NAMES):
        return "xbox"
    return "generic"


def display_name(name: str) -> str:
    """A device name without what browsers add to it (ids, "STANDARD GAMEPAD")."""
    name = re.sub(r"\s*\((?:STANDARD GAMEPAD\b.*|Vendor:.*)\)\s*$", "", name or "")
    name = re.sub(r"^[0-9a-fA-F]{1,4}-[0-9a-fA-F]{1,4}-", "", name)
    name = re.sub(r"\s+(?:Extended|Standard) Gamepad$", "", name)
    return name.strip() or "Controller"


FAMILY_NAMES = {
    "playstation": "PlayStation",
    "xbox": "Xbox",
    "switch": "Nintendo Switch",
    "joycon": "Joy-Con (R)",
    "generic": "Standard",
}

_DPAD = {
    "dpad_up": "D-PAD UP",
    "dpad_down": "D-PAD DOWN",
    "dpad_left": "D-PAD LEFT",
    "dpad_right": "D-PAD RIGHT",
    "stick_down": "STICK DOWN",
}
_XBOX = {
    "south": "A",
    "east": "B",
    "west": "X",
    "north": "Y",
    "l1": "LB",
    "r1": "RB",
    "l2": "LT",
    "r2": "RT",
    "l3": "LS",
    "r3": "RS",
    "back": "VIEW",
    "start": "MENU",
    "touchpad": "PAD",
    **_DPAD,
}
_SWITCH = {
    **_XBOX,
    "south": "B",
    "east": "A",
    "west": "Y",
    "north": "X",
    "l1": "L",
    "r1": "R",
    "l2": "ZL",
    "r2": "ZR",
    "back": "-",
    "start": "+",
}
# What is printed on the buttons, by family and position
BUTTON_LABELS: Dict[str, Dict[str, str]] = {
    "playstation": {
        **_XBOX,
        "south": "CROSS",
        "east": "CIRCLE",
        "west": "SQUARE",
        "north": "TRIANGLE",
        "l1": "L1",
        "r1": "R1",
        "l2": "L2",
        "r2": "R2",
        "l3": "L3",
        "r3": "R3",
        "back": "CREATE",
        "start": "OPTIONS",
        "touchpad": "PAD",
    },
    "xbox": _XBOX,
    "generic": {**_XBOX, "back": "BACK", "start": "START"},
    "switch": _SWITCH,
    "joycon": {**_SWITCH, "south": "A", "east": "B", "west": "X", "north": "Y", "l1": "SL", "r1": "SR"},
    "touch": {
        **_XBOX,
        "south": "JUMP",
        "east": "DASH",
        "west": "ATTACK",
        "north": "SHURIKEN",
        "l1": "BLOCK",
        "start": "X",
    },
}

# The buttons that choose and go back in the menus: Nintendo confirms on the right
_CONFIRM_BACK = {"switch": ("east", "south")}


def menu_buttons(family: str) -> tuple[str, str]:
    """(confirm, back) of a controller family."""
    return _CONFIRM_BACK.get(family, ("south", "east"))


@dataclass(frozen=True)
class Pad:
    iid: int
    name: str
    family: str

    @property
    def touch(self) -> bool:
        """These are the controls on a phone's screen, not a controller."""
        return self.family == "touch"


class Devices:
    """Connected controllers, in the order they were connected."""

    def __init__(self) -> None:
        self.pads: Dict[int, Pad] = {}
        self._active: Optional[int] = None  # the controller used last; None: keyboard and mouse
        self.revision = 0  # goes up when the hints may have to name other buttons
        # True while the Controls screen waits for a button: ControllerInput then
        # posts PAD_BUTTON events instead of the keys the buttons stand for
        self.capturing = False

    @property
    def active(self) -> Optional[Pad]:
        """The controller in use, or None for keyboard and mouse."""
        return self.pads.get(self._active) if self._active is not None else None

    @property
    def shown(self) -> Optional[Pad]:
        """The controller the Controls screen is about: the one used last, else the newest."""
        real = [pad for pad in self.pads.values() if not pad.touch]
        return self.active if self.active in real else next(reversed(real), None)

    @property
    def touch(self) -> bool:
        """The player uses the controls on the screen."""
        return self.active is not None and self.active.touch

    def names(self) -> List[str]:
        """The connected controllers."""
        return [pad.name for pad in self.pads.values() if not pad.touch]

    def add(self, iid: int, name: str) -> Pad:
        pad = self.pads[iid] = Pad(iid, display_name(name), family_of(name))
        self.revision += 1
        return pad

    def remove(self, iid: int) -> None:
        self.pads.pop(iid, None)
        if self._active == iid:
            self._active = None
        self.revision += 1

    def use(self, iid: Optional[int]) -> None:
        """The player pressed something on controller `iid` (None: keyboard or mouse)."""
        if iid != self._active:
            self._active = iid
            self.revision += 1


DEVICES = Devices()
KEYBOARD = "keyboard"  # and mouse


def device_in_use() -> str:
    """KEYBOARD, or the family of the controller used last."""
    return DEVICES.active.family if DEVICES.active is not None else KEYBOARD


_KEY_LABELS = {
    "escape": "ESC",
    "return": "ENTER",
    "enter": "NUM ENTER",
    "left shift": "L SHIFT",
    "right shift": "R SHIFT",
    "left ctrl": "L CTRL",
    "right ctrl": "R CTRL",
    "left alt": "L ALT",
    "right alt": "R ALT",
    "alt gr": "ALT GR",
    "page up": "PG UP",
    "page down": "PG DN",
    "insert": "INS",
    "print screen": "PRINT",
    "scroll lock": "SCROLL",
    "numlock": "NUM LK",
}


_MOUSE_LABELS = dict(zip(bindings.MOUSE.values(), ("LEFT CLICK", "MIDDLE CLICK", "RIGHT CLICK", "MOUSE 4", "MOUSE 5")))


def key_label(key: int) -> str:
    """What is printed on a key: "SPACE", "L SHIFT", "Ö", "NUM 4"; or a mouse button's short name."""
    if key in _MOUSE_LABELS:
        return _MOUSE_LABELS[key]
    name = pygame.key.name(key)
    if name in _KEY_LABELS:
        return _KEY_LABELS[name]
    if len(name) == 3 and name[0] == "[" and name[2] == "]":
        return f"NUM {name[1]}"
    upper = name.upper()
    return (name if len(name) == 1 and len(upper) > 1 else upper) or f"KEY {key & 0xFFFF}"


def input_label(inp: bindings.Input, family: str = "generic") -> str:
    """The name of a key, or of a button on a controller of `family`."""
    return BUTTON_LABELS[family][inp] if isinstance(inp, str) else key_label(inp)


def action_inputs(action: str, duel: bool = False, device: Optional[str] = None) -> tuple[List[bindings.Input], str]:
    """What does `action` on `device` (KEYBOARD or a controller family; None: the one in use):
    its keys or buttons, and the controller family."""
    from scripts.settings import settings

    family = device or device_in_use()
    if family != KEYBOARD:
        if action in ("left", "right"):
            return [f"dpad_{action}"], family
        table = settings.pad_table(family)
        if duel and action == "restart" and not table.get(action):
            action = "checkpoint"  # the save point button restarts a duel, too
    else:
        table = settings.key_bindings["GameState"]
    inputs: List[bindings.Input] = [i for i in table.get(action, ()) if bindings.owner(table, i, duel) == action]
    if family == KEYBOARD:
        return inputs, "generic"
    return inputs or (["stick_down"] if action == "roll" else []), family


def main_input(action: str, duel: bool = False) -> tuple[Optional[bindings.Input], str]:
    """The key or button to name if there is room for one, and the controller family: a letter if one is bound."""
    inputs, family = action_inputs(action, duel)
    letter = next((i for i in inputs if isinstance(i, int) and len(key_label(i)) == 1), None)
    return letter or (inputs[0] if inputs else None), family


def action_label(action: str, duel: bool = False) -> str:
    """The key or button for `action` in a line of text ("-" if there is none)."""
    inp, family = main_input(action, duel)
    return "-" if inp is None else input_label(inp, family)


_KEYBOARD_PROMPTS = {"select": "ENTER", "back": "ESC", "delete": "DEL", "upgrade": "U", "tab": "TAB"}
# Buttons with a job in some menus only (controller_input.WEST_KEYS)
_PAD_PROMPTS = {"delete": "west", "upgrade": "west"}


def prompt(token: str) -> str:
    """The button that does `token` in the menus, on the device in use."""
    pad = DEVICES.active
    if pad is None:
        return _KEYBOARD_PROMPTS[token]
    if pad.touch:
        return "TAP"
    labels = BUTTON_LABELS[pad.family]
    if token == "tab":
        return f"{labels['l1']}/{labels['r1']}"
    confirm, back = menu_buttons(pad.family)
    return labels[{"select": confirm, "back": back, **_PAD_PROMPTS}[token]]


_PROMPT = re.compile(r"<(" + "|".join(_KEYBOARD_PROMPTS) + r")>")


def fill_prompts(text: str) -> str:
    """`text` with each ``<select>``, ``<back>``, ... replaced by its button."""
    return _PROMPT.sub(lambda m: prompt(m.group(1)), text) if "<" in text else text
