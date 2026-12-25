"""What the player's keys and controller buttons do, and how to change it.

The remappable actions (`ACTIONS`) are bound in tables ``{action: [input, ...]}``:

- one for keyboard and mouse, ``settings.key_bindings["GameState"]``, of pygame
  keys and mouse buttons (`MOUSE`), which count as keys: `as_key` makes a click
  the press of one;
- one per controller family, ``settings.pad_table(family)``, of button names
  ("south", "l1", "dpad_up", ...: the position on the pad, see `PAD_BUTTONS`).

The campaign, multiplayer and Shadow Duel share a table. Block and shuriken
(`DUEL_ONLY`) exist in the duel alone, so such an action may share its button
with a move of the campaign (L1 dashes in a level and blocks in the duel): in
the duel it wins, as long as that move keeps a button of its own.

A controller button presses the key of its action (scripts/controller_input.py).
An action without a key has a virtual one for that (`VIRTUAL_KEYS`), which no
keyboard sends.

The functions that change a table return a new one: the Controls screen
(scripts/states/controls.py) shows what would happen before it is saved.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Optional, Sequence, Union

import pygame

from scripts import web_runtime

Input = Union[int, str]  # a pygame key, a mouse button (MOUSE) or the name of a controller button
Table = Dict[str, List[Any]]

ACTIONS = (
    "left",
    "right",
    "jump",
    "roll",
    "dash",
    "shoot",
    "block",
    "star",
    "checkpoint",
    "restart",
    "bubble",
    "pause_toggle",
)
DUEL_ONLY = ("block", "star")
CAMPAIGN = tuple(a for a in ACTIONS if a not in DUEL_ONLY)
# Only multiplayer co-op has it (scripts/bubble.py)
COOP_ONLY = ("bubble",)
# Campaign actions the duel does without (the save point's controller button restarts it)
NOT_IN_DUEL = ("checkpoint", *COOP_ONLY)

KEY_SLOTS = 3
PAD_SLOTS = 4

# Always pause and cannot be bound to anything else, so there is a way out of
# every level and every "press a key" (the menus' own keys are not remappable)
LOCKED = (pygame.K_ESCAPE, "start")

# Mouse buttons as keys no keyboard sends: pygame's button number -> key. The
# wheel (4, 5) is none of them; 6 and 7 are the thumb buttons, back and forward.
MOUSE = {button: 0x7D000000 + button for button in (1, 2, 3, 6, 7)}
MOUSE_LEFT, MOUSE_RIGHT = MOUSE[1], MOUSE[3]
# What repeats while a mouse button is held (a key does it once a press)
HOLD_REPEATS = ("shoot", "dash")

DEFAULT_KEYS: Table = {
    "left": [pygame.K_LEFT, pygame.K_a],
    "right": [pygame.K_RIGHT, pygame.K_d],
    "jump": [pygame.K_UP, pygame.K_w],
    "roll": [pygame.K_DOWN, pygame.K_s],
    "dash": [pygame.K_SPACE, MOUSE_RIGHT],
    "shoot": [pygame.K_x, MOUSE_LEFT],
    "block": [pygame.K_LSHIFT, pygame.K_RSHIFT],
    "star": [pygame.K_c, pygame.K_k],
    "checkpoint": [pygame.K_p],
    "restart": [pygame.K_r],
    "bubble": [pygame.K_b],
    "pause_toggle": [pygame.K_ESCAPE],
}

# Keys the game or the system uses itself: the overlays, fullscreen, "clear" in
# the Controls screen, the Windows / Command key and Caps Lock (which only
# reports every other press)
RESERVED_KEYS = frozenset(
    (
        pygame.K_F1,
        pygame.K_F2,
        pygame.K_F11,
        pygame.K_BACKSPACE,
        pygame.K_DELETE,
        pygame.K_LGUI,
        pygame.K_RGUI,
        pygame.K_CAPSLOCK,
    )
)
# Ctrl + W closes the tab, Alt opens the browser's menu, F5 reloads the page and
# the mouse's thumb buttons leave it
BROWSER_KEYS = frozenset(
    (
        pygame.K_LCTRL,
        pygame.K_RCTRL,
        pygame.K_LALT,
        pygame.K_RALT,
        pygame.K_F5,
        pygame.K_F6,
        pygame.K_F12,
        MOUSE[6],
        MOUSE[7],
    )
)

# Bindable controller buttons. D-pad left / right and the left stick always move.
PAD_BUTTONS = (
    "south",
    "east",
    "west",
    "north",
    "l1",
    "r1",
    "l2",
    "r2",
    "l3",
    "r3",
    "back",
    "touchpad",
    "dpad_up",
    "dpad_down",
)


def _pad(
    jump: str, dash: List[str], shoot: List[str], checkpoint: Sequence[str] = ("back",), bubble: str = "r3"
) -> Table:
    return {
        "jump": [jump, "dpad_up"],
        "roll": ["dpad_down"],
        "dash": dash,
        "shoot": shoot,
        "block": ["l1"],
        "star": ["north", "r2"],
        "checkpoint": list(checkpoint),
        "restart": [],
        "bubble": [bubble],
        "pause_toggle": ["start"],
    }


_XBOX_MOVES = ("south", ["east", "l1", "l2"], ["west", "north", "r1", "r2"])
DEFAULT_PADS: Dict[str, Table] = {
    # Shooter layout: R1 dashes, R2 shoots
    "playstation": _pad("south", ["east", "l1", "l2", "r1"], ["west", "north", "r2"], ("back", "touchpad")),
    "xbox": _pad(*_XBOX_MOVES),
    "generic": _pad(*_XBOX_MOVES, ("back", "touchpad")),
    # Switch: the right button (A) jumps, the bottom one (B) dashes
    "switch": _pad("east", ["south", "l1", "l2"], ["west", "north", "r1", "r2"]),
    # A single right Joy-Con held sideways: bottom (A) jumps, right (X) dashes
    "joycon": _pad("south", ["west", "l1", "l2"], ["east", "north", "r1", "r2"], bubble="l3"),
    # The buttons on a phone's screen (scripts/touch_controls.py); the stick down rolls
    "touch": {
        "jump": ["south"],
        "dash": ["east"],
        "shoot": ["west"],
        "star": ["north"],
        "block": ["l1"],
        "pause_toggle": ["start"],
    },
}

VIRTUAL_KEYS = {action: 0x7E000000 + i for i, action in enumerate(ACTIONS)}


def copy(table: Mapping[str, Sequence[Any]]) -> Table:
    return {action: list(inputs) for action, inputs in table.items()}


# --- reading ----------------------------------------------------------------


def owner(table: Mapping[str, Sequence[Any]], inp: Input, duel: bool = False) -> Optional[str]:
    """The action `inp` stands for in the campaign, or in the duel."""
    for action in (*DUEL_ONLY, *CAMPAIGN) if duel else CAMPAIGN:
        if inp in table.get(action, ()):
            return action
    return None


def _keys() -> Table:
    from scripts.settings import settings

    return settings.key_bindings["GameState"]


def is_key(key: int, action: str) -> bool:
    """Whether `key` is bound to `action` (or is its virtual key)."""
    return key in _keys().get(action, ()) or key == VIRTUAL_KEYS.get(action)


def key_action(key: int, duel: bool = False) -> Optional[str]:
    """The action `key` stands for, virtual keys included."""
    for action, virtual in VIRTUAL_KEYS.items():
        if key == virtual:
            return action
    return owner(_keys(), key, duel)


def as_key(event: pygame.event.Event) -> pygame.event.Event:
    """A mouse button's event as that of its key; any other event as it is."""
    if event.type in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP) and event.button in MOUSE:
        kind = pygame.KEYDOWN if event.type == pygame.MOUSEBUTTONDOWN else pygame.KEYUP
        return pygame.event.Event(kind, key=MOUSE[event.button], mod=0, unicode="")
    return event


def held_mouse_actions() -> List[str]:
    """The actions of the held mouse buttons that repeat (HOLD_REPEATS)."""
    held = [key for key, down in zip(MOUSE.values(), pygame.mouse.get_pressed(5)) if down]
    return [action for action in HOLD_REPEATS if any(is_key(key, action) for key in held)]


def key_for(action: str, duel: bool = False) -> int:
    """The key a controller presses for `action`: the first that does it."""
    keys = _keys()
    for key in keys.get(action, ()):
        if owner(keys, key, duel) == action:
            return key
    return VIRTUAL_KEYS[action]


def pad_action(family: str, button: str, duel: bool = False) -> Optional[str]:
    """The action a controller button stands for."""
    from scripts.settings import settings

    return owner(settings.pad_table(family), button, duel)


def missing_in_duel(table: Mapping[str, Sequence[Any]], action: str) -> bool:
    """True if nothing in `table` does `action` in the duel."""
    return action not in NOT_IN_DUEL and all(owner(table, i, duel=True) != action for i in table.get(action, ()))


def is_reserved(inp: Input) -> bool:
    """Whether `inp` cannot be bound."""
    if isinstance(inp, str):
        return inp not in PAD_BUTTONS
    return inp in LOCKED or inp in RESERVED_KEYS or (web_runtime.is_web() and inp in BROWSER_KEYS)


# --- changing ---------------------------------------------------------------


def _put(table: Table, action: str, slot: int, inp: Input) -> Table:
    out = copy(table)
    inputs = out.setdefault(action, [])
    if slot < len(inputs):
        inputs[slot] = inp
    else:
        inputs.append(inp)
    return out


def _clashes(after: Table, action: str, inp: Input) -> List[str]:
    """The actions that must give up `inp` now that `action` has it."""
    out = []
    for other in ACTIONS:
        if other == action or inp not in after.get(other, ()):
            continue
        if (other in DUEL_ONLY) != (action in DUEL_ONLY):
            campaign = action if other in DUEL_ONLY else other
            if not missing_in_duel(after, campaign):
                continue  # shared: the duel's own action wins there
        out.append(other)
    return out


def clashes(table: Table, action: str, slot: int, inp: Input) -> List[str]:
    """The actions that would lose `inp` if it were bound to `action`."""
    if inp in table.get(action, ()):
        return []
    return _clashes(_put(table, action, slot, inp), action, inp)


def assign(table: Table, action: str, slot: int, inp: Input) -> Table:
    """Bind `inp` to `action` in `slot` (the next free one if past the end).

    An action that has to give `inp` up gets the replaced input for it if
    there is one: the two swap. An input `action` already has changes slot."""
    inputs = table.get(action, [])
    old = inputs[slot] if slot < len(inputs) else None
    if old in LOCKED:
        return copy(table)
    if inp in inputs:
        out = copy(table)
        if old is not None:
            i = inputs.index(inp)
            out[action][slot], out[action][i] = inp, old
        return out
    out = _put(table, action, slot, inp)
    for other in _clashes(out, action, inp):
        i = out[other].index(inp)
        swapped = copy(out)
        if old is not None and old not in out[other]:
            swapped[other][i] = old
            if not _clashes(swapped, other, old):
                out, old = swapped, None
                continue
        del out[other][i]
    return out


def clear(table: Table, action: str, slot: int) -> Table:
    """Unbind one slot; the inputs after it move up."""
    out = copy(table)
    inputs = out.get(action, [])
    if slot < len(inputs) and inputs[slot] not in LOCKED:
        del inputs[slot]
    return out


# --- loading ----------------------------------------------------------------


def lock_pause(table: Table, inp: Input) -> None:
    """Make sure `inp` (Escape, Start) pauses and does nothing else."""
    for action in ACTIONS:
        if inp in table.get(action, ()):
            table[action] = [i for i in table[action] if i != inp]
    table["pause_toggle"] = [inp, *table.get("pause_toggle", ())]


def drop_taken(table: Table, saved: Mapping[str, Any]) -> None:
    """An action newer than the `saved` table came with its default: the player's
    own bindings keep what they have, so it gives up an input they already use."""
    for action in COOP_ONLY:
        if action not in saved:
            used = {i for other in CAMPAIGN if other != action for i in table.get(other, ())}
            table[action] = [i for i in table.get(action, ()) if i not in used]


def add_mouse(table: Table) -> None:
    """Give a table from before the mouse was in it the buttons that were fixed then."""
    for action in HOLD_REPEATS:
        for button in (i for i in DEFAULT_KEYS[action] if i in MOUSE.values()):
            table[action] = [i for i in table.get(action, ()) if i != button][: KEY_SLOTS - 1] + [button]


def read_pad_table(family: str, saved: Any) -> Table:
    """A family's table from the settings file: what makes no sense keeps its default."""
    table = copy(DEFAULT_PADS[family])
    if isinstance(saved, dict):
        for action, buttons in saved.items():
            if action in table and isinstance(buttons, list):
                known = [b for b in buttons if b in PAD_BUTTONS]
                table[action] = list(dict.fromkeys(known))
        drop_taken(table, saved)
    lock_pause(table, "start")
    return table
