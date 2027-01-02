"""The level editor: `python editor.py [level]` (docs/level-editor.md).

`Editor` is the window: the view, the mouse and the keys, playing, and drawing it
all. What is around it:

- levels.py     the levels that are open, saving them, the campaign
- actions.py    what can be done with a level: brush, selection, objects, undo, checks
- commands.py   every key and command, in one table
- mouse.py      the tools
- panels.py     the bars at the sides; pages.py: the level browser, dialogs, the palette
- document.py   a level, its steps and its file; selection.py: what is selected, clips, stamps
- look.py       the level as the game draws it; tiles.py: as plain tiles
- play.py       playing the level in place
- overlays.py   what is drawn over the level
- checks.py     the checks that run while you draw; jobs.py: planning in the background
- route.py      the route and its planner
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback
import warnings

import pygame

from scripts import map_format
from scripts.localization import LocalizationService
from scripts.settings import settings
from tools import campaign
from tools.editor import catalog, commands, jobs, mouse, overlays, pages, panels, ui
from tools.editor.actions import Actions
from tools.editor.levels import Banner, Levels, OpenLevel
from tools.editor.play import Playtest
from tools.editor.selection import Clip
from tools.editor.words import Words, names_in
from tools.worlds import reach

TS = ui.TS
TOP_H = 52
PLAY_H = 30  # of the bar over a playtest: it fits under the hints of the tutorial
STATUS_H = 34
LEFT_W = 288
RIGHT_W = 330
MIN_SIZE = (1000, 620)
WHEEL_STEP, TRACKPAD_STEP = 40, 10  # px a list scrolls for one step (SDL calls 10 px of a trackpad one)
PAN_SPEED = 900  # screen px per second (keys)
MESSAGE_SECONDS = 6.0
QUIT_SECONDS = 2.5  # in which a second Esc saves and quits
BAR_SECONDS = 2.5  # the bar over a playtest stays after the mouse has moved
BAR_SLIDE = 0.2  # of them, in which it slides out
EDGE = 6  # px of the window's edge that bring the bars back while only the level shows
PREFS = os.path.join("out", "editor", "state.json")
PAN_KEYS = (
    pygame.K_a,
    pygame.K_d,
    pygame.K_w,
    pygame.K_s,
    pygame.K_LEFT,
    pygame.K_RIGHT,
    pygame.K_UP,
    pygame.K_DOWN,
)
ARROWS = {pygame.K_LEFT: (-1, 0), pygame.K_RIGHT: (1, 0), pygame.K_UP: (0, -1), pygame.K_DOWN: (0, 1)}
# What the editor remembers from one day to the next
DEFAULTS = {
    "look": "game",  # "game" or "tiles"
    "panel": True,
    "marks": True,
    "map": False,
    "sound": True,
    "last": "",
    "tab": "level",
}
CHOICES = {"look": ("game", "tiles"), "tab": tuple(panels.TABS)}


class Editor(Actions, Levels, Words):
    def __init__(self, name: str | None = None):
        """`name`: the level to open, a campaign id or the name of another map; without one the
        last one, with the browser over it."""
        pygame.init()
        pygame.display.set_mode(self._start_size(), pygame.RESIZABLE)
        self.screen = self._canvas()
        try:
            self._window().minimum_size = MIN_SIZE
        except (AttributeError, pygame.error):
            pass
        pygame.key.set_repeat(300, 40)
        self.clock = pygame.time.Clock()
        self.fonts = ui.Fonts()
        self.ui = ui.Ui(self.fonts)
        self.prefs = {**DEFAULTS, **self._load_prefs()}

        self.assets = catalog.load_assets()
        self.water_icons = []
        for img in self.assets["water"]:
            icon = img.copy()
            icon.set_alpha(150)
            self.water_icons.append(icon)
        self.pics = overlays.Pictures(self.assets)

        # The brush
        self.group = "grass"
        self.variant = 0
        self.snap = True
        self.square = False
        self.size = 3
        # The tools
        self.tools: dict = {t.name: t(self) for t in mouse.TOOLS}
        self.tool: mouse.Tool = self.tools["brush"]
        self.eraser = mouse.Eraser(self)
        self.floating: mouse.Float | None = None
        self.busy: mouse.Tool | None = None  # the tool whose button is down
        self.clipboard: Clip | None = None
        self.element: tuple | None = None  # (name, values) of the element at the mouse
        self.commands = commands.table(self)

        # The window
        self.palette_tab = "tiles"  # "tiles", "elements", "stamps"
        self.panel_tab = str(self.prefs["tab"])
        self.scrolls: dict = {}  # name of a scrolled area -> offset
        self.rolled_at = 0.0  # when the wheel last moved by less than a step, as a trackpad does
        self.heights: dict = {}  # name of a panel -> how high it was drawn last
        self.followed: tuple | None = None  # the stop the route panel was scrolled to
        self.waiving = ""  # the rule a reason is asked for
        self.message_seconds = MESSAGE_SECONDS
        self.wide = False  # only the level: the bars come at the window's edges
        self.peek = ""  # the one that is out then: "top" or "status"
        self.bar_at = 0.0  # since when the bar over a playtest is out
        self.away = False  # another window is in front: a playtest waits
        self.page: pages.Page | None = None
        self.message = ("", ui.DIM, 0.0)
        self.mouse = (0, 0)
        self.keys_held: set = set()
        self.keys_down: set = set()
        self.panning_from: tuple | None = None  # (mouse, cam) while the view is dragged
        self.space = False
        self.show_reach = False
        self.show_changes = False
        self.quit_since = -99.0
        self.closing = False
        self._reach: tuple = (None, None)
        self._minimap: tuple = (None, None, 0.0)
        self._disk_at = 0.0
        self._places: dict | None = None  # level -> "1-8"
        self._texts: dict | None = None  # data/strings.json
        self._lines: dict | None = None  # which of them is on the card of a level
        self._shown: dict | None = None  # name of a hint's text -> the levels that show it
        self._gone: dict = {}  # the texts that were taken out of the file, for undo
        self._stamps: dict | None = None
        self._clips: dict = {}  # elements for their cards
        self._skies: dict = {}

        self.play: Playtest | None = None
        self.job: jobs.Job | None = None  # "make ready"
        self.job_level: OpenLevel  # the level it is for
        self.levels: dict[str, OpenLevel] = {}  # every level that was opened, by name
        self.level: OpenLevel
        self.recent: list[OpenLevel] = []  # those that keep their pictures, the one in front first
        wanted = str(name) if name not in (None, "") else ""
        names = [wanted] if wanted else [self._last_level(), *map(str, campaign.order(campaign.load()))]
        for first in names:
            try:
                self.open(first)
                break
            except (OSError, ValueError) as e:
                wrong = e
        else:
            raise SystemExit(f"This level cannot be opened. {wrong}")
        if not wanted:
            self.page = pages.Browser(self)

    # --- setup ---------------------------------------------------------------------
    @staticmethod
    def _canvas() -> pygame.Surface:
        """What everything is drawn on: the window, or a surface of its size if the window has an
        alpha channel, as on a Mac. A copy of a scaled picture can bring an alpha of 0 into such
        a window, and there it shows black. Where a window gets smaller than MIN_SIZE (not every
        desktop keeps to it), it shows a part: the bars always have their room."""
        window = pygame.display.get_surface()
        size = tuple(max(have, least) for have, least in zip(window.get_size(), MIN_SIZE, strict=True))
        if size == window.get_size() and not window.get_masks()[3]:
            return window
        return pygame.Surface(size, 0, 32, (0xFF0000, 0xFF00, 0xFF, 0))

    @staticmethod
    def _start_size() -> tuple:
        """Most of the screen, leaving room for the menu bar, the dock and the title bar."""
        try:
            w, h = pygame.display.get_desktop_sizes()[0]
        except (pygame.error, IndexError):
            w, h = 1600, 1000
        return max(MIN_SIZE[0], min(1760, w - 80)), max(MIN_SIZE[1], min(1040, h - 170))

    @staticmethod
    def _load_prefs() -> dict:
        try:
            with open(PREFS, encoding="utf-8") as f:
                kept = json.load(f)
        except (OSError, ValueError):
            return {}
        if not isinstance(kept, dict):
            return {}
        known = {k: v for k, v in kept.items() if type(v) is type(DEFAULTS.get(k))}
        return {k: v for k, v in known.items() if k not in CHOICES or v in CHOICES[k]}

    def save_prefs(self) -> None:
        self.prefs["tab"] = self.panel_tab
        self.prefs["last"] = self.doc.name
        try:
            os.makedirs(os.path.dirname(PREFS), exist_ok=True)
            map_format.write_text(PREFS, json.dumps(self.prefs, indent=1))
        except OSError:
            pass  # (it only remembers less)

    def _last_level(self) -> str:
        last = str(self.prefs["last"])
        if last and os.path.exists(os.path.join(campaign.MAPS_DIR, f"{last}.json")):
            return last
        return str(campaign.order(campaign.load())[0])

    @staticmethod
    def _window():
        with warnings.catch_warnings():  # from_display_module is deprecated, but the only handle on this window
            warnings.simplefilter("ignore", DeprecationWarning)
            return pygame.Window.from_display_module()

    @property
    def full(self) -> bool:
        """The editor has the whole screen, also by the green button of a Mac's window, which
        pygame does not call full screen."""
        return pygame.display.is_fullscreen() or pygame.display.get_window_size() in pygame.display.get_desktop_sizes()

    def toggle_fullscreen(self) -> None:
        """The whole screen, and back to the window."""
        try:
            full, window = self.full, self._window()
            if not pygame.display.is_fullscreen():
                window.set_fullscreen(desktop=True)
            if full:
                window.set_windowed()
        except (AttributeError, pygame.error) as e:
            self.flash(f"No full screen here: {e}", ui.WARN)
        self.screen = self._canvas()

    # --- the view ------------------------------------------------------------------------
    def layout(self) -> dict:
        w, h = self.screen.get_size()
        if self.wide:
            return {
                "top": pygame.Rect(0, 0 if self.peek == "top" else -TOP_H, w, TOP_H),
                "left": pygame.Rect(0, 0, 0, h),
                "right": pygame.Rect(w, 0, 0, h),
                "view": pygame.Rect(0, 0, w, h),
                "status": pygame.Rect(0, h - STATUS_H if self.peek == "status" else h, w, STATUS_H),
            }
        right = RIGHT_W if self.prefs["panel"] else 0
        left = LEFT_W
        mid = h - TOP_H - STATUS_H
        return {
            "top": pygame.Rect(0, 0, w, TOP_H),
            "left": pygame.Rect(0, TOP_H, left, mid),
            "right": pygame.Rect(w - right, TOP_H, right, mid),
            "view": pygame.Rect(left, TOP_H, max(1, w - left - right), max(1, mid)),
            "status": pygame.Rect(0, h - STATUS_H, w, STATUS_H),
        }

    def world_at(self, pos) -> tuple:
        v = self.layout()["view"]
        return (pos[0] - v.x) / self.zoom + self.cam[0], (pos[1] - v.y) / self.zoom + self.cam[1]

    def tile_at(self, pos) -> tuple:
        x, y = self.world_at(pos)
        return int(x // TS), int(y // TS)

    def to_screen(self, wx: float, wy: float) -> tuple:
        """Px of world px (wx, wy) inside the viewport."""
        z = self.zoom
        return round(wx * z) - round(self.cam[0] * z), round(wy * z) - round(self.cam[1] * z)

    def canvas(self, surf: pygame.Surface | None = None) -> overlays.Canvas:
        if surf is None:
            surf = self.screen.subsurface(self.layout()["view"])
        return overlays.Canvas(surf, self.cam, self.zoom, self.fonts)

    def set_zoom(self, z: float, anchor=None) -> None:
        """Zoom to `z`, keeping the world point under `anchor` (screen px; default the view's
        middle) in place."""
        v = self.layout()["view"]
        anchor = anchor or v.center
        wx, wy = self.world_at(anchor)
        level = self.level
        level.zoom_f = max(ui.MIN_ZOOM, min(ui.MAX_ZOOM, z))
        level.zoom = ui.clamp_zoom(level.zoom_f)
        self.cam = [wx - (anchor[0] - v.x) / self.zoom, wy - (anchor[1] - v.y) / self.zoom]

    def zoom_by(self, factor: float, anchor=None) -> None:
        self.set_zoom(self.level.zoom_f * factor, anchor)

    def center_on(self, wx: float, wy: float) -> None:
        v = self.layout()["view"]
        self.cam = [wx - v.w / 2 / self.zoom, wy - v.h / 2 / self.zoom]

    def center_on_start(self) -> None:
        """On the player's spawner (else the map's middle)."""
        start = self.doc.start
        if start is not None:
            self.center_on(start[0] * TS + 8, start[1] * TS + 8)
        else:
            b = ui.map_bounds(self.doc.map)
            self.center_on(*(b.center if b else (0, 0)))

    def reset_zoom(self) -> None:
        self.set_zoom(ui.DEFAULT_ZOOM)
        self.flash(f"Zoom {ui.zoom_label(self.zoom)} (default)")

    def fit(self, box: pygame.Rect, most: float = ui.MAX_ZOOM) -> None:
        """Zoom until the world px `box` fills the view."""
        v = self.layout()["view"]
        z = min((v.w - 40) / max(box.w, 1), (v.h - 40) / max(box.h, 1), most)
        self.level.zoom_f = max(ui.MIN_ZOOM, min(ui.MAX_ZOOM, z))
        self.level.zoom = max(ui.MIN_ZOOM, int(self.level.zoom_f / ui.ZOOM_STEP) * ui.ZOOM_STEP)
        self.center_on(*box.center)

    def fit_map(self) -> None:
        """The selection if there is one, else the whole map."""
        box = self.sel.bounds(self.doc) if self.sel else None
        if box is not None:
            x0, y0, x1, y1 = box
            self.fit(pygame.Rect(x0 * TS, y0 * TS, (x1 - x0 + 1) * TS, (y1 - y0 + 1) * TS), 4.0)
            self.flash("The selection. Again with nothing selected: the whole map")
            return
        b = ui.map_bounds(self.doc.map)
        if b is None:
            return
        self.fit(b)
        self.flash(f"Whole map: {b.w // TS} x {b.h // TS} tiles at {ui.zoom_label(self.zoom)}")

    def go_to(self, box: tuple) -> None:
        """Bring tiles into the middle of the view."""
        self.center_on((box[0] + box[2] + 1) / 2 * TS, (box[1] + box[3] + 1) / 2 * TS)
        if self.zoom < 1:
            self.set_zoom(1.5)

    # --- playing ----------------------------------------------------------------------------------------
    def start_play(self, here: bool = True, plan: bool = False) -> None:
        """Play the level as it is on the screen: from the mouse, from its start, or its plan."""
        self.settle()
        at = self.tile_at(self.mouse) if here and self.over_view else None
        frames = None
        if plan:
            self.level.checks.load_plan()
            frames = self.level.checks.plan
            if frames is None:
                self.flash("The route has no plan yet: R, then P", ui.WARN)
                return
        LocalizationService.get().learn({name: self.hint_words(name) for name in names_in(self.doc)})
        try:
            self.play = Playtest(self.doc, at, frames, sound=bool(self.prefs["sound"]))
        except Exception as e:  # whatever a half drawn level does to the game
            self.flash(f"The level cannot be played yet: {e}", ui.ERR)
            self.play = None
            return
        self.bar_at = time.monotonic()
        pygame.key.set_repeat()  # a held key is one key to the game
        self.keys_down.clear()

    def stop_play(self) -> None:
        if self.play is None:
            return
        trail = self.play.stop()
        x, y = self.play.camera()
        self.play = None
        pygame.mouse.set_visible(True)
        pygame.key.set_repeat(300, 40)
        self.keys_down.clear()
        self.level.trail = trail if trail else None
        self.center_on(x, y)
        self.flash(trail.text(), ui.OK if trail.finished else ui.TEXT)

    def toggle_sound(self) -> None:
        self.toggle("sound", "Sound while playing")
        if self.play is not None:
            self.play.set_sound(bool(self.prefs["sound"]))

    # --- pages, panels ---------------------------------------------------------------------------------------
    def open_browser(self) -> None:
        self.settle()
        self.page = pages.Browser(self)

    def open_hint_texts(self, i: int) -> None:
        self.settle()
        self.page = pages.HintTexts(self, i)

    def open_place(self) -> None:
        """Ask where in the campaign the draft goes."""
        if not self.doc.unsaved or self.save():
            self.page = pages.Browser(self, choosing=True)

    def ask(self, title: str, text: str, answers: list) -> None:
        self.page = pages.Dialog(self, title, text, [*answers, ("Leave it", None)])

    def scroll_area(self, name: str, area: pygame.Rect, content: int) -> int:
        """Begin a scrolled area that remembers its place; its offset."""

        def move(at: int) -> None:
            self.scrolls[name] = at

        self.scrolls[name] = self.ui.scroll(area, content, self.scrolls.get(name, 0), move)
        return self.scrolls[name]

    def sky_picture(self, image: str | None, size: tuple) -> pygame.Surface:
        """A world's sky, small."""
        key = (image, tuple(size))
        if key not in self._skies:
            full = pygame.image.load(os.path.join("data", "images", image or "background-big.png")).convert()
            self._skies[key] = pygame.transform.smoothscale(full, size)
        return self._skies[key]

    # --- small things -----------------------------------------------------------------------------------------
    def flash(self, text: str, color=ui.TEXT) -> None:
        self.message = (text, color, time.monotonic())

    def toggle_wide(self) -> None:
        """Nothing but the level, and everything around it again."""
        middle = self.world_at(self.layout()["view"].center)
        self.wide, self.peek = not self.wide, ""
        self.center_on(*middle)
        at_edge = "Only the level. The bars are at the window's upper and lower edge, Esc brings all of them back"
        self.flash(at_edge if self.wide else "")

    def show_panel(self) -> None:
        """The right panel, wherever it was."""
        self.prefs["panel"] = True
        if self.wide:
            self.toggle_wide()

    def look_for_bars(self) -> None:
        """Only the level shows: the mouse at the upper or lower edge brings the bar that belongs there."""
        if not self.wide or self.page is not None or self.busy is not None or self.panning_from is not None:
            return
        y, h = self.mouse[1], self.screen.get_height()
        if not pygame.mouse.get_focused():
            self.peek = ""
        elif not self.peek or not self.layout()[self.peek].inflate(0, 2 * EDGE).collidepoint(self.mouse):
            self.peek = "top" if y < EDGE else "status" if y >= h - EDGE else ""

    def toggle(self, name: str, text: str = "") -> None:
        self.prefs[name] = not self.prefs[name]
        if text:
            self.flash(f"{text} {'on' if self.prefs[name] else 'off'}")

    def toggle_look(self) -> None:
        self.prefs["look"] = "tiles" if self.prefs["look"] == "game" else "game"
        self.flash("As the game draws it" if self.prefs["look"] == "game" else "Plain tiles")

    def toggle_motion(self) -> None:
        look = self.level.look
        look.running = not look.running
        self.flash("Everything moves" if look.running else "Everything stands still at its start")
        if not look.running:
            look.restart()

    def toggle_reach(self) -> None:
        self.show_reach = not self.show_reach
        self.flash("How far a jump goes from the ground under the mouse" if self.show_reach else "Jumps hidden")

    def toggle_changes(self) -> None:
        self.show_changes = not self.show_changes
        if self.show_changes:
            self.level.changes.look()
            self.level.changes.update()
            found = self.level.changes.diff
            more = (
                f". {commands.shown_key('Shift C')} takes back the one under the mouse" if found.known and found else ""
            )
            self.flash("Since the last commit: " + found.text() + more)

    def toggle_route_mode(self) -> None:
        self.settle()
        self.route.toggle_active()
        self.flash("Route mode" if self.route.active else "Tiles mode")

    def escape(self) -> bool:
        """One thing less: False when the editor should close."""
        if self.cancel_stroke():
            return True
        if self.floating is not None:
            self.floating = self.element = None
            return True
        if self.sel:
            self.deselect()
            return True
        if self.level.trail is not None or self.show_changes or self.show_reach:
            self.level.trail = None
            self.show_changes = self.show_reach = False
            return True
        if self.route.planning:
            self.route.stop()
            return True
        if self.route.active:
            self.toggle_route_mode()
            return True
        if self.wide:
            self.toggle_wide()
            return True
        now = time.monotonic()
        if now - self.quit_since > QUIT_SECONDS:
            self.quit_since = now
            self.flash("Esc again saves and quits")
            return True
        return not self.save_all()

    def ask_to_close(self) -> bool:
        """The window's close button: True if it may close at once."""
        self.settle()
        names = [f"{self.place_of(n)} {level.title}".strip() for n, level in self.levels.items() if level.unsaved]
        if not names or self.closing:
            return True

        def close():
            self.closing = True

        self.page = pages.Dialog(
            self,
            "Save before you go?",
            "Not saved yet: " + ", ".join(names),
            [
                ("Save", lambda: self.save_all() and close(), True),
                ("Do not save", lambda: (self._throw_away(), close()), False),
                ("Stay here", None, False),
            ],
        )
        return False

    def _throw_away(self) -> None:
        for level in self.levels.values():
            level.doc.forget_recovery()

    # --- events ------------------------------------------------------------------------------------------------
    def handle_event(self, event) -> bool:
        """Act on one event; False when the editor should close."""
        if event.type == pygame.QUIT:
            self.stop_play()  # (the question stands over the level)
            return not self.ask_to_close()
        if event.type in (pygame.VIDEORESIZE, pygame.WINDOWSIZECHANGED):
            self.screen = self._canvas()
            return True
        if event.type in (pygame.WINDOWFOCUSLOST, pygame.WINDOWFOCUSGAINED):
            self.leave(event.type == pygame.WINDOWFOCUSLOST)
            return True
        if event.type in (pygame.KEYDOWN, pygame.MOUSEBUTTONDOWN):
            self.leave(False)  # whatever became of the event for it
        if event.type == pygame.MOUSEMOTION:
            self.mouse = event.pos
        elif event.type == pygame.KEYUP:
            self.keys_held.discard(event.key)
            self.keys_down.discard(event.key)
            if event.key == pygame.K_SPACE:
                self.space = False
        if self.play is not None:
            return self._play_event(event)
        if event.type == pygame.MOUSEMOTION:
            self._moved(event)
        elif event.type == pygame.MOUSEWHEEL:
            self._wheel(event)
        elif event.type == pygame.MOUSEBUTTONDOWN and event.button in (1, 2, 3):
            self.mouse = event.pos
            self._pressed(event)
        elif event.type == pygame.MOUSEBUTTONUP and event.button in (1, 2, 3):
            self.mouse = event.pos
            self._released(event)
        elif event.type == pygame.KEYDOWN:
            return self._key(event)
        return not self.closing

    def _play_event(self, event) -> bool:
        play = self.play
        assert play is not None
        if event.type == pygame.MOUSEMOTION:
            self.bar_at = time.monotonic()
        if event.type == pygame.KEYDOWN:
            keys = {
                pygame.K_ESCAPE: self.stop_play,
                pygame.K_F5: play.restart,
                pygame.K_F6: lambda: setattr(play, "slow", not play.slow),
                pygame.K_F7: lambda: setattr(play, "unhurt", not play.unhurt),
                pygame.K_F9: self.toggle_sound,
                pygame.K_F11: self.toggle_fullscreen,
            }
            if event.key in keys:
                self.bar_at = time.monotonic()  # it shows what the key did
                keys[event.key]()
                return True
        if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1 and self.ui.press(event.pos):
            return True
        if event.type in (pygame.KEYDOWN, pygame.KEYUP, pygame.MOUSEBUTTONDOWN):  # (a click goes on in a talk)
            play.handle(event)
        return True

    def _moved(self, event) -> None:
        if self.panning_from is not None:
            (mx, my), (cx, cy) = self.panning_from
            self.cam = [cx - (event.pos[0] - mx) / self.zoom, cy - (event.pos[1] - my) / self.zoom]
            return
        if self.ui.drag_to(event.pos):
            return
        if self.busy is not None:
            self.busy.drag(self.tile_at(event.pos), self.world_at(event.pos))

    def _pressed(self, event) -> None:
        in_view = self.over_view
        if self.page is None and (event.button == 2 or (event.button == 1 and self.space)) and in_view:
            self.panning_from = (event.pos, tuple(self.cam))
            return
        if self.busy is not None:
            return  # (one button at a time: the other one is still drawing)
        if event.button == 1 and self.ui.press(event.pos):
            return
        if not in_view:
            return
        self.ui.blur()  # what is typed counts before the level changes
        cell, world = self.tile_at(event.pos), self.world_at(event.pos)
        if self.route.active:
            self.route.handle_event(event, cell)
            return
        if event.button == 3 and self.floating is not None:
            self.floating = self.element = None
            return
        alt = pygame.key.get_mods() & pygame.KMOD_ALT
        if event.button == 1 and alt and self.floating is None and self.tool.name in ("brush", "rect", "fill"):
            self.pick_tile(cell, world)
            return
        self.busy = self.eraser if event.button == 3 else self.floating or self.tool
        self.busy.press(cell, world)

    def _released(self, event) -> None:
        if event.button in (1, 2) and self.panning_from is not None:
            self.panning_from = None
            return
        if event.button == 1 and self.ui.release():
            return
        cell, world = self.tile_at(event.pos), self.world_at(event.pos)
        if self.route.active:
            self.route.handle_event(event, cell)
            return
        busy = self.busy
        if busy is not None and (event.button == 3) == (busy is self.eraser):
            self.busy = None
            busy.drag(cell, world)
            busy.release(cell, world)

    def _wheel(self, event) -> None:
        y = getattr(event, "precise_y", event.y)
        x = getattr(event, "precise_x", event.x)
        if y != int(y):
            self.rolled_at = time.monotonic()
        step = TRACKPAD_STEP if time.monotonic() - self.rolled_at < 0.5 else WHEEL_STEP
        if self.ui.wheel(self.mouse, event.y, round(y * step) or (y > 0) - (y < 0)):
            return
        if not self.over_view:
            return
        mods = pygame.key.get_mods()
        mover = self.hovered_mover()
        steps = event.y or event.x  # (whole ones: a trackpad sends many small parts of them)
        if mods & pygame.KMOD_ALT and mover is not None:
            if steps:
                self.change_period(mover, 1 if steps < 0 else -1)
            return
        if mods & pygame.KMOD_SHIFT and not self.route.active:
            if steps:
                self.step_variant(-1 if steps > 0 else 1)
            return
        if y:
            self.zoom_by(1.18**y, self.mouse)
        if x:
            self.cam[0] += x * 40 / self.zoom

    def _key(self, event) -> bool:
        first = event.key not in self.keys_down
        self.keys_down.add(event.key)
        if self.page is None and self.ui.typing is not None and self.ui.typing.leaves(event):
            if commands.find(self.commands, event, self) is not None:
                self.ui.blur()  # Cmd S saves what is being typed, too
        if self.ui.type_key(event):
            if self.page is not None:
                self.page.typed(event)
            return True
        if self.page is not None:
            self.page.key(event)
            return not self.closing
        command = commands.find(self.commands, event, self)
        plain = not event.mod & (pygame.KMOD_CTRL | pygame.KMOD_META)
        if self.route.active and plain and event.key != pygame.K_ESCAPE:
            if self.route.handle_event(event, self.tile_at(self.mouse)):
                if self.route.status:
                    self.flash(self.route.status)
                return True
        if plain and event.key in ARROWS and self._arrow(event):
            return True
        if command is not None:
            if self.drawing and not command.always:
                self.flash("Let go of the mouse button first (Esc takes back what it did)", ui.WARN)
                return True
            if first or command.repeats:
                return command.run() is not False
            return True
        if plain and event.key in PAN_KEYS:
            self.keys_held.add(event.key)
        elif event.key == pygame.K_SPACE:
            self.space = True
        return True

    @property
    def drawing(self) -> bool:
        """A button is down in the level: a stroke, a box, a move or a new stop is not finished yet."""
        return self.busy is not None or self.route.drag_start is not None

    def _arrow(self, event) -> bool:
        """Arrows move a path's end (with Shift, over a platform or saw) or the selection."""
        dx, dy = ARROWS[event.key]
        mover = self.hovered_mover()
        if event.mod & pygame.KMOD_SHIFT and mover is not None:
            self.nudge_path(mover, dx, dy)
            return True
        if self.sel and self.tool.name == "select" and not self.route.active and not self.drawing:
            far = 5 if event.mod & pygame.KMOD_SHIFT else 1
            self.nudge(dx * far, dy * far)
            return True
        return False

    # --- per frame ---------------------------------------------------------------------------------------------
    def leave(self, away: bool) -> None:
        """Another window comes to the front, or the editor again: a playtest waits, in silence."""
        if away == self.away:
            return
        self.away = away
        if self.play is not None:
            self.bar_at = time.monotonic()
            self.play.game.movement = [False, False]
            self.play.set_sound(bool(self.prefs["sound"]) and not away)

    def update(self, dt: float) -> None:
        if self.play is not None and self.away:
            return
        if self.play is not None:
            try:
                self.play.update()
            except Exception as e:
                self._play_broke(e)
                return
            if self.play.over:
                self.stop_play()
            return
        held = self.keys_held
        dx = (pygame.K_d in held or pygame.K_RIGHT in held) - (pygame.K_a in held or pygame.K_LEFT in held)
        dy = (pygame.K_s in held or pygame.K_DOWN in held) - (pygame.K_w in held or pygame.K_UP in held)
        if dx or dy:
            self.cam[0] += dx * PAN_SPEED * dt / self.zoom
            self.cam[1] += dy * PAN_SPEED * dt / self.zoom
        # keys held while the window lost focus never send KEYUP
        if (held or self.keys_down) and not pygame.key.get_focused():
            held.clear()
            self.keys_down.clear()
        self.look_for_bars()
        self.level.look.update()
        self.level.checks.update()
        self.plan_if_due(self.level)
        if self.show_changes:
            self.level.changes.update()
        self.poll_jobs()
        self.look_at_disk()
        self.keep_aside()

    # --- drawing -------------------------------------------------------------------------------------------------
    def draw(self) -> None:
        lay = self.layout()
        self.ui.begin(self.screen, self.mouse)
        if self.play is not None:
            self.draw_play()
            self.ui.tooltip()
            return
        self.screen.fill(ui.BG)
        self.draw_view(lay["view"])
        panels.top(self, lay["top"])
        if not self.wide:
            panels.left(self, lay["left"])
            if self.prefs["panel"]:
                panels.right(self, lay["right"])
        panels.status(self, lay["status"])
        if self.wide and self.peek != "status":
            panels.message(self, lay["view"])
        if self.page is not None:
            shade = pygame.Surface(self.screen.get_size())
            shade.set_alpha(150)
            self.screen.blit(shade, (0, 0))
            self.ui.cover()
            self.page.draw(self.ui)
        self.ui.tooltip()

    def _play_broke(self, e: Exception) -> None:
        """What a half drawn level does to the game ends the test, not the editor."""
        traceback.print_exc()
        self.stop_play()
        self.flash(f"The game stopped here: {type(e).__name__}: {e}", ui.ERR)

    def draw_play(self) -> None:
        """The game in the whole window. Its bar is over it, for as long as the mouse moves."""
        assert self.play is not None
        try:
            self.play.draw(self.screen)
        except Exception as e:
            self._play_broke(e)
            return
        left = BAR_SECONDS - (0 if self.away else time.monotonic() - self.bar_at)
        pygame.mouse.set_visible(left > 0)
        if left > 0:  # (at the bottom: hearts, coins and time are at the top)
            w, h = self.screen.get_size()
            panels.play_bar(self, pygame.Rect(0, h - round(PLAY_H * min(1.0, left / BAR_SLIDE)), w, PLAY_H))

    def draw_view(self, rect: pygame.Rect) -> None:
        surf = self.screen.subsurface(rect)
        level, doc = self.level, self.doc
        c = self.canvas(surf)
        game = self.prefs["look"] == "game" and level.look.draw(surf, self.cam, self.zoom)
        inside = self.over_view and self.ui.held is None
        cell, world = self.tile_at(self.mouse), self.world_at(self.mouse)
        tick = int(time.monotonic() * 60) if level.look.running else None
        if game:
            overlays.pending(c, doc, self.pics, level.look.pending)
        else:
            surf.fill(ui.CANVAS)
            level.tiles.render(surf, self.cam, self.zoom)
            for _cell, tile in doc.objects(*catalog.MOVERS):
                overlays.mover(c, self.pics, tile, True, tick)
            overlays.characters(c, doc, self.pics)
        overlays.grid(c, self.pics, faint=game)

        route = self.route.active
        hovered = self.hovered_mover() if inside or self.sel else None
        if game and hovered is not None:
            overlays.mover(c, self.pics, hovered, False, None)
        if self.show_changes:
            found = level.changes.diff
            overlays.changes(c, self.pics, found, found.piece(cell) if inside else set())
        if self.prefs["marks"]:
            hot = next(iter(self.sel.marks), None) if len(self.sel.marks) == 1 else None
            if hot is None and inside and self.floating is None and self.busy is None and not route:
                near = self.mark_at(cell, world)
                if near is not None and (self.tool.name == "select" or near[0] in overlays.QUIET):
                    hot = near[:2]
            overlays.marks(c, doc, overlays.MARK_COLORS, hot, self.hint_words)
            if hot is not None and hot[0] == "hints" and hot in self.sel.marks:
                panels.hint_preview(self, rect, self.hint_words(doc.get("hints")[hot[1]]["text"]))
        if level.trail is not None:
            overlays.trail(c, level.trail)
        if self.panel_tab == "checks" and self.prefs["panel"]:
            if level.checks.way and not route:
                overlays.way_of_plan(c, level.checks.way)
            overlays.findings(c, level.checks.found, level.hot)
        self.draw_sight(c, cell, inside)
        if self.show_reach and inside:
            self.draw_reach(c, cell)
        if not route:
            overlays.selection(c, doc, self.sel, level.once("edge", lambda: overlays.edge_of(doc, self.sel)))
        if route:
            self.route.render(surf, self.cam, self.fonts.small, cell if inside else None, TS, zoom=self.zoom)
        elif (inside or self.busy is not None) and self.panning_from is None and not self.space:
            (self.busy or self.floating or self.tool).draw(c, cell, world)
        elif self.tool.name == "select":
            for place, _act, _label in self.tools["select"].handles(c):
                overlays.handle(c, place, False)
        if self.prefs["map"]:
            self.draw_minimap(rect)
        if level.banner is not None:
            panels.banner(self, rect, level.banner)
        elif self.prefs["look"] == "game" and level.look.error:
            panels.banner(self, rect, Banner(f"The game cannot show this level: {level.look.error}", []))
        pygame.draw.rect(self.screen, ui.BORDER, rect, 1)

    def draw_sight(self, c: overlays.Canvas, cell: tuple, inside: bool) -> None:
        """What the enemy sees that is selected, under the mouse or about to be placed."""
        one = self.one_selected()
        if one is not None and one[0] in ("tile", "offgrid"):
            tile = self.doc.at(one[1]) if one[0] == "tile" else self.doc.offgrid[one[1]]
            if tile is not None and tile["type"] == catalog.SPAWNER and tile.get("variant", 0):
                k = TS if one[0] == "tile" else 1
                overlays.sight(c, self.doc, tile, (tile["pos"][0] * k, tile["pos"][1] * k))
                return
        if not inside or self.floating is not None or self.route.active:
            return
        if self.tool.name == "brush" and self.group == catalog.SPAWNER and self.variant and self.busy is None:
            overlays.sight(c, self.doc, {"type": self.group, "variant": self.variant}, (cell[0] * TS, cell[1] * TS))

    def draw_reach(self, c: overlays.Canvas, cell: tuple) -> None:
        """How far the ninja jumps from the ground under the mouse."""
        key = (self.doc.version, cell)
        if self._reach[0] != key:
            solids = (
                self.doc.level().solids() if self._reach[0] is None or self._reach[0][0] != key[0] else self._solids
            )
            self._solids = solids
            spot = reach.standing(solids, cell)
            self._reach = (key, reach.reach_from(spot, solids) if spot is not None else None)
        if self._reach[1] is not None:
            overlays.reach(c, self._reach[1])

    def draw_minimap(self, view: pygame.Rect) -> None:
        """The whole level small in the corner; a click or drag there moves the view."""
        doc = self.doc
        now = time.monotonic()
        key = (doc.name, doc.version)
        if self._minimap[0] != key and (now - self._minimap[2] > 0.3 or self._minimap[0] is None) and not doc.in_step:
            self._minimap = (key, panels.minimap(doc), now)
        img, bounds = self._minimap[1] or (None, None)
        if img is None:
            return
        r = img.get_rect(bottomright=(view.right - 12, view.bottom - 12))
        self.ui.panel(r.inflate(8, 8), ui.PANEL, 6, ui.BORDER)
        self.screen.blit(img, r)
        k = r.w / bounds.w
        w, h = view.w / self.zoom, view.h / self.zoom
        seen = pygame.Rect(
            r.x + (self.cam[0] - bounds.x) * k, r.y + (self.cam[1] - bounds.y) * k, max(4, w * k), max(4, h * k)
        )
        pygame.draw.rect(self.screen, ui.TEXT, seen.clip(r.inflate(4, 4)), 1)

        def jump(pos):
            self.center_on(bounds.x + (pos[0] - r.x) / k, bounds.y + (pos[1] - r.y) / k)

        self.ui.hit(r, None, "", drag=jump)

    def run(self) -> None:
        """Edit until the window closes; EDITOR_MAX_FRAMES ends it by itself (for tests)."""
        frames = os.environ.get("EDITOR_MAX_FRAMES")
        left = int(frames) if frames else -1
        try:
            while left and self.frame(self.clock.tick(60) / 1000):
                left -= 1
        except BaseException:  # (Ctrl C in the terminal, too)
            self.keep_aside(now_too=True)  # nothing drawn is lost: the next start offers it
            self.stop_jobs()
            raise
        self.close()

    def frame(self, dt: float) -> bool:
        """One round: what happened, what follows, what is seen. False when it is over."""
        for event in pygame.event.get():
            if not self.handle_event(event):
                return False
        if self.closing:
            return False
        self.update(dt)
        self.draw()
        self.show()
        return True

    def show(self) -> None:
        """Bring what was drawn to the window."""
        window = pygame.display.get_surface()
        if self.screen is not window:
            window.blit(self.screen, (0, 0))
        pygame.display.flip()

    def stop_jobs(self) -> None:
        """What works for the editor in the background ends with it."""
        for level in self.levels.values():
            if level.route.job is not None:
                level.route.stop()
        if self.job is not None:
            self.job.stop()

    def close(self) -> None:
        self.stop_jobs()
        self.save_prefs()
        settings.save_settings()
        pygame.quit()


def main() -> None:
    Editor(sys.argv[1] if len(sys.argv) > 1 else None).run()
