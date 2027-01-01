"""Every key and command of the editor, in one table.

The keys, the Keys panel, the tips of the buttons and the command palette (Cmd K)
all read it, so they cannot tell different stories. A new command is a line here.

Keys are written as people read them: "Cmd Shift Z", "G", "[". Cmd is Ctrl off the
Mac, Option is Alt.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Any, Callable

import pygame

MAC = sys.platform == "darwin"
NAMED = {
    "Esc": pygame.K_ESCAPE,
    "Return": pygame.K_RETURN,
    "Tab": pygame.K_TAB,
    "Home": pygame.K_HOME,
    "Del": pygame.K_DELETE,
    "Backspace": pygame.K_BACKSPACE,
    "PgUp": pygame.K_PAGEUP,
    "PgDn": pygame.K_PAGEDOWN,
    **{f"F{n}": getattr(pygame, f"K_F{n}") for n in range(1, 13)},
}
PUT_BACK = "Take a change back"
DURING_A_STROKE = ("Undo", "Close, then save and quit", "Brush smaller", "Brush larger", "Square brush")
KEYPAD = {"0": pygame.K_KP0, "1": pygame.K_KP1, "+": pygame.K_KP_PLUS, "-": pygame.K_KP_MINUS}


@dataclass(frozen=True)
class Command:
    name: str
    keys: tuple  # the first one is shown
    run: Callable[[], Any]
    group: str
    more: str = ""  # said in the palette, after the name
    when: Callable[[Any], bool] = field(default=lambda ed: True)
    repeats: bool = False  # goes on while the key is held
    shown: bool = True  # in the Keys panel

    @property
    def always(self) -> bool:
        """Also while a mouse button is down in the level: what only looks at it, and what ends that."""
        return self.group == "View" and self.name != PUT_BACK or self.name in DURING_A_STROKE


def table(ed) -> list[Command]:
    """The commands of an editor."""

    def tiles(e) -> bool:
        return not e.route.active

    def mover(e) -> bool:
        return e.hovered_mover() is not None

    def tool(name: str) -> Callable[[], None]:
        return lambda: ed.use_tool(name)

    def tab(name: str) -> Callable[[], None]:
        def show():
            ed.panel_tab = name
            ed.show_panel()

        return show

    def palette(name: str) -> Callable[[], None]:
        def show():
            if ed.wide:
                ed.toggle_wide()
            ed.palette_tab = name
            if ed.route.active:
                ed.toggle_route_mode()

        return show

    def page(name: str) -> Callable[[], None]:
        from tools.editor import pages

        def show():
            ed.settle()
            ed.page = getattr(pages, name)(ed)

        return show

    def width(step: int) -> Callable[[], None]:
        return lambda: ed.resize_platform(ed.hovered_mover(), step)

    c = Command
    return [
        # tools
        c("Select and move", ("V",), tool("select"), "Tools", "frame, move, handles", tiles),
        c("Brush", ("B",), tool("brush"), "Tools", "Shift click: a line", tiles),
        c("Box", ("U",), tool("rect"), "Tools", "Shift: only its frame", tiles),
        c("Fill a room", ("F",), tool("fill"), "Tools", "or change the kind of ground", tiles),
        c("Pick a tile", ("I",), tool("pick"), "Tools", "or Option click", tiles),
        c("Write a hint", ("Shift Q",), lambda: ed.write_mark("hints"), "Tools", "a frame, then its words", tiles),
        c("Elements", ("E",), palette("elements"), "Tools", "ready parts, made to measure", tiles),
        c("Snap to the grid", ("G",), lambda: ed.toggle_snap(), "Tools", "off: place freely", tiles),
        c("Square brush", ("M",), lambda: ed.toggle_square(), "Tools", "", tiles),
        c("Brush smaller", ("[",), lambda: ed.resize_brush(-1), "Tools", "", tiles, True),
        c("Brush larger", ("]",), lambda: ed.resize_brush(1), "Tools", "", tiles, True),
        c("Auto-tile every edge", ("T",), lambda: ed.fit_edges(), "Tools", "they fit while you paint", tiles),
        # edit
        c("Undo", ("Cmd Z",), lambda: ed.undo(), "Edit", repeats=True),
        c("Redo", ("Cmd Shift Z", "Cmd Y"), lambda: ed.undo(redo=True), "Edit", repeats=True),
        c("Copy", ("Cmd C",), lambda: ed.copy(), "Edit", "also into another level", tiles),
        c("Cut", ("Cmd X",), lambda: ed.copy(cut=True), "Edit", "", tiles),
        c("Paste", ("Cmd V",), lambda: ed.paste(), "Edit", "Shift click: once more", tiles),
        c("Duplicate", ("Cmd D",), lambda: ed.duplicate(), "Edit", "", tiles),
        c("Select everything", ("Cmd A",), lambda: ed.select_all(), "Edit", "", tiles),
        c("Delete the selection", ("Del", "Backspace"), lambda: ed.delete(), "Edit", "", tiles),
        c("Mirror left to right", ("X",), lambda: ed.flip("x"), "Edit", "", tiles),
        c("Mirror upside down", ("Y",), lambda: ed.flip("y"), "Edit", "", tiles),
        # over a platform or saw
        c("Platform narrower", (",",), width(-1), "Platform or saw", "", mover, True),
        c("Platform wider", (".",), width(1), "Platform or saw", "", mover, True),
        # view
        c("The game's look / plain tiles", ("Tab",), lambda: ed.toggle_look(), "View"),
        c("Everything moves", ("P",), lambda: ed.toggle_motion(), "View", "platforms, saws, enemies", tiles),
        c("Whole map, or the selection", ("0",), lambda: ed.fit_map(), "View"),
        c("Default zoom", ("1",), lambda: ed.reset_zoom(), "View"),
        c("Zoom in", ("+", "="), lambda: ed.zoom_by(1.5), "View", repeats=True),
        c("Zoom out", ("-",), lambda: ed.zoom_by(1 / 1.5), "View", repeats=True),
        c("Small map", ("N",), lambda: ed.toggle("map"), "View", "click it to go there", tiles),
        c("Hints, notes, parts", ("Q",), lambda: ed.toggle("marks", "Hints, notes and parts"), "View", "", tiles),
        c("How far a jump goes", ("J",), lambda: ed.toggle_reach(), "View", "orange: with a dash", tiles),
        c("What is new", ("C",), lambda: ed.toggle_changes(), "View", "since the last commit", tiles),
        c(PUT_BACK, ("Shift C",), lambda: ed.take_back(), "View", "the one under the mouse", tiles),
        c("Go to the start", ("Home",), lambda: ed.center_on_start(), "View", shown=False),
        c("Right panel", ("H",), lambda: ed.show_panel() if ed.wide else ed.toggle("panel"), "View"),
        c("Only the level", ("Shift H",), lambda: ed.toggle_wide(), "View", "the bars come at the edges"),
        c("Full screen", ("Shift F", "F11"), lambda: ed.toggle_fullscreen(), "View"),
        # play
        c("Play from the mouse", ("Return", "F5"), lambda: ed.start_play(), "Play", "F5: again, Esc: back"),
        c("Play from the start", ("Shift Return",), lambda: ed.start_play(here=False), "Play"),
        c("Watch the planned run", ("F8",), lambda: ed.start_play(plan=True), "Play", "F6: slow, F7: unhurt"),
        c("Sound while playing", ("F9",), lambda: ed.toggle_sound(), "Play", "on / off"),
        # the level
        c("Save", ("Cmd S", "O"), lambda: ed.save() and None, "Level"),
        c("Levels", ("Cmd O",), lambda: ed.open_browser(), "Level", "open, new, order"),
        c("New level", ("Cmd N",), page("NewLevel"), "Level"),
        c("Level before", ("PgUp",), lambda: ed.neighbour(-1), "Level"),
        c("Level after", ("PgDn",), lambda: ed.neighbour(1), "Level"),
        c("Name, story, sky, medals", ("L",), tab("level"), "Level", "", tiles),
        c("Checks", ("K",), tab("checks"), "Level", "", tiles),
        c("Route mode", ("R",), lambda: ed.toggle_route_mode(), "Level"),
        c("Make ready", ("Cmd R",), lambda: ed.make_ready(), "Level", "plan, play, picture, checks"),
        c("Find a command", ("Cmd K",), page("Palette"), "Level", "", shown=True),
        c("Close, then save and quit", ("Esc",), lambda: ed.escape(), "Level"),
        # no keys: from the palette
        c("Add a note", (), lambda: ed.write_mark("notes"), "Marks", "for you, not in the game"),
        c("Add a part", (), lambda: ed.write_mark("parts"), "Marks", "names a stretch of the level"),
        c("Add scenery", (), lambda: ed.add_scenery(), "Marks", "gates, lanterns, fences"),
        c("Stamps", (), palette("stamps"), "Tools", "pieces of your own"),
        c("Tiles", (), palette("tiles"), "Tools"),
        c("Save every open level", (), lambda: ed.save_all() and None, "Level"),
        c("All keys", (), tab("keys"), "View"),
    ]


# What the mouse does, for the Keys panel: (keys, what they do)
MOUSE = [
    ("Right drag", "take away, with any tool"),
    ("Wheel", "zoom at the mouse"),
    ("Space drag", "move the view (W A S D too)"),
    ("Shift Wheel", "next variant, brush size"),
    ("Option click", "pick the tile there"),
    ("Double click", "select the whole piece"),
    ("Option drag", "copy the selection"),
    ("Arrows", "nudge the selection"),
]
MOVER = [
    ("Shift Arrows", "move the path's end"),
    ("Option Wheel", "slower / faster"),
]


def shown_key(keys: str) -> str:
    """A key as this computer writes it."""
    return keys if MAC else keys.replace("Cmd", "Ctrl").replace("Option", "Alt")


def matches(keys: str, event) -> bool:
    """`event` is this key ("Cmd Shift Z")."""
    *mods, key = keys.split(" ")
    cmd = bool(event.mod & (pygame.KMOD_META | pygame.KMOD_CTRL))
    if cmd != ("Cmd" in mods):
        return False
    shift = bool(event.mod & pygame.KMOD_SHIFT)
    if len(key) == 1 and not key.isalpha():  # where these are differs from keyboard to keyboard
        if event.unicode and event.unicode.isprintable() and event.unicode != " ":
            return event.unicode == key
        return event.key == ord(key) or event.key == KEYPAD.get(key)
    if shift != ("Shift" in mods):
        return False
    if key in NAMED:
        return event.key == NAMED[key] or (key == "Return" and event.key == pygame.K_KP_ENTER)
    return event.key == ord(key.lower())


def find(commands: list[Command], event, ed) -> Command | None:
    return next((c for c in commands if any(matches(k, event) for k in c.keys) and c.when(ed)), None)


def key_of(commands: list[Command], name: str) -> str:
    """The key of a command by its name, for a tip."""
    c = next((c for c in commands if c.name == name), None)
    return shown_key(c.keys[0]) if c is not None and c.keys else ""
