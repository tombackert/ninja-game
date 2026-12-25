"""On-screen controls for phones and tablets (the browser build).

The page draws a stick and buttons over the canvas (packaging/touch_controls.js)
and reports them as one more gamepad. So `ControllerInput` turns them into keys
as it does with any controller, and no state knows about fingers. Its family is
"touch" (scripts/input_devices.py): the hints show the buttons as the page draws them.

This module says which buttons the page shows, by the state on screen. The menus
need none: there a finger is the mouse (`ui_widgets.PointerRouter`).
"""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, Optional, Tuple

from scripts import web_runtime

# Action -> its button: the name in bindings.DEFAULT_PADS["touch"] and the number
# of the W3C Standard Gamepad's button in that position
BUTTONS: Dict[str, Tuple[str, int]] = {
    "jump": ("south", 0),
    "dash": ("east", 1),
    "shoot": ("west", 2),
    "star": ("north", 3),
    "block": ("l1", 4),
    "pause_toggle": ("start", 9),
}

# The pictures on the buttons, for the page and for the hints (input_glyphs)
ICONS: Dict[str, Tuple[str, ...]] = {
    "jump": (
        ".....#.....",
        "....###....",
        "...#####...",
        "..#######..",
        ".#########.",
        "....###....",
        "....###....",
        "....###....",
        "....###....",
        "....###....",
        "...........",
    ),
    "dash": (
        "...........",
        ".##...##...",
        "..##...##..",
        "...##...##.",
        "....##...##",
        ".....##...#",
        "....##...##",
        "...##...##.",
        "..##...##..",
        ".##...##...",
        "...........",
    ),
    "shoot": (
        "....###....",
        "..##.#.##..",
        ".#...#...#.",
        ".#.......#.",
        "#.........#",
        "###..#..###",
        "#.........#",
        ".#.......#.",
        ".#...#...#.",
        "..##.#.##..",
        "....###....",
    ),
    "katana": (
        ".........##",
        "........###",
        ".......###.",
        "......###..",
        ".....###...",
        "....###....",
        "#..###.....",
        "##.##......",
        ".###.......",
        ".####......",
        "##..##.....",
    ),
    "star": (
        ".....#.....",
        ".....#.....",
        "....###....",
        "....###....",
        "..###.###..",
        "###.....###",
        "..###.###..",
        "....###....",
        "....###....",
        ".....#.....",
        ".....#.....",
    ),
    "block": (
        ".#########.",
        ".#########.",
        ".####.####.",
        ".####.####.",
        ".##.....##.",
        ".####.####.",
        ".####.####.",
        "..###.###..",
        "..#######..",
        "...#####...",
        ".....#.....",
    ),
    "pause_toggle": (
        "...........",
        "..###.###..",
        "..###.###..",
        "..###.###..",
        "..###.###..",
        "..###.###..",
        "..###.###..",
        "..###.###..",
        "..###.###..",
        "..###.###..",
        "...........",
    ),
    "leave": (
        "...........",
        ".##.....##.",
        ".###...###.",
        "..###.###..",
        "...#####...",
        "....###....",
        "...#####...",
        "..###.###..",
        ".###...###.",
        ".##.....##.",
        "...........",
    ),
}

# What the page shows: (action, icon) of each button, and whether there is a stick
Layout = Tuple[Tuple[Tuple[str, str], ...], bool]
NOTHING: Layout = ((), False)


def icon_of(button: str) -> Optional[str]:
    """The icon on the on-screen button of that name ("south"), or None."""
    return next((action for action, (name, _) in BUTTONS.items() if name == button), None)


def layout_for(state: Any) -> Layout:
    """The controls `state` needs now."""
    name = getattr(state, "name", "")
    if name == "GameState":
        game = state.game
        if game.talk is not None:  # a tap anywhere turns its page
            return (("pause_toggle", "leave"),), False
        if game.endpoint or getattr(game, "outro", None) is not None:
            return NOTHING  # the run is over; a tap hurries on
        from scripts.weapons import equipped_weapon

        armed = equipped_weapon(game.player) != "Default"
        shoot = (("shoot", "shoot"),) if armed else ()
        return (("jump", "jump"), ("dash", "dash"), *shoot, ("pause_toggle", "pause_toggle")), True
    if name == "DuelGameState" and state.phase != "match_end":
        leave = ("pause_toggle", "leave")  # there is no pause in a duel
        if state.showcase:
            return (leave,), False
        moves = (("jump", "jump"), ("dash", "dash"), ("shoot", "katana"), ("block", "block"), ("star", "star"))
        return (*moves, leave), True
    return NOTHING


class TouchControls:
    """Tells the page which controls to show, when that changes."""

    def __init__(self, send: Callable[[str], None] = web_runtime.show_touch_controls) -> None:
        self._send = send
        self._shown: Layout = NOTHING

    def follow(self, state: Any) -> None:
        """Show what `state` needs (call it once a frame)."""
        layout = layout_for(state)
        if layout == self._shown:
            return
        self._shown = layout
        buttons, stick = layout
        page = [{"id": action, "button": BUTTONS[action][1], "icon": ICONS[icon]} for action, icon in buttons]
        self._send(json.dumps({"stick": stick, "buttons": page}))


__all__ = ["BUTTONS", "ICONS", "NOTHING", "TouchControls", "icon_of", "layout_for"]
