"""The levels that are open in the editor, and what of a level is kept outside its map file.

`Levels` is the part of the editor that opens, saves and places levels: the map
files, the entry of a level in data/levels.json (its name, story and medal
times, its place in the campaign), and what the player reads in it (words.py).
Every level that was opened stays open until the editor closes, with its undo, its
view and what is not saved.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from typing import Any, Callable, Hashable

import pygame

from scripts.ground import KINDS
from scripts.settings import settings
from tools import campaign
from tools.editor import catalog, ui
from tools.editor.checks import Changes, Checks
from tools.editor.document import Document, new_map
from tools.editor.look import GameLook
from tools.editor.play import Trail
from tools.editor.route import RouteLayer
from tools.editor.selection import MARKS, Selection, rows_of
from tools.editor.tiles import WorldView
from tools.editor.words import names_in

DISK_SECONDS = 1.0  # between two looks at the map file
DRAWN = 3  # levels that keep their pictures, up to 100 MB each: the one in front and those before it


@dataclass
class Banner:
    """A line over the level that waits for an answer."""

    text: str
    answers: list  # (label, action)


class OpenLevel:
    """One level that is open: the document and all that shows it. It stays as it is while
    another one is in front: its undo, its view, what is not saved yet."""

    def __init__(self, ed, doc: Document):
        self.doc = doc
        self.look = GameLook(doc)
        self.tiles = WorldView(doc.map, ed.assets, ed.water_icons, skip=("spawners", *catalog.MOVERS))
        self.route = RouteLayer(doc, lambda: ed.save(self, plan=False))
        self.checks = Checks(doc)
        self.changes = Changes(doc)
        self._sel = Selection()
        self._sel_of: tuple = (-1, {})  # (version, how long the lists were) the selection holds for
        self.plan_due = False  # the level was saved: if its run broke, it is planned again
        self.trail: Trail | None = None
        self.cam = [0.0, 0.0]
        self.zoom = ui.DEFAULT_ZOOM
        self.zoom_f = self.zoom
        self.banner: Banner | None = None
        self.hot = None  # the finding a click brought into view
        self._known: tuple = ((), {})  # (the state of the level, what was worked out from it)
        doc.listeners.append(self._changed)
        self.fill_side()

    def _changed(self, cells: set | None, tiles: bool) -> None:
        if cells is None:
            self.tiles.invalidate_all()
        else:
            self.tiles.invalidate_tiles(cells, objects=not tiles)

    @property
    def sel(self) -> Selection:
        """What is selected, without what has left the level since (erased, undone, loaded again)."""
        if self._sel_of[0] != self.doc.version:
            before, lists = self._sel_of[1], list_lengths(self.doc)
            if self._sel:
                self._sel.prune(self.doc, {kind for kind, n in lists.items() if n != before.get(kind)})
            self._sel_of = (self.doc.version, lists)
        return self._sel

    @sel.setter
    def sel(self, value: Selection) -> None:
        self._sel, self._sel_of = value, (self.doc.version, list_lengths(self.doc))

    def once(self, what: Hashable, make: Callable[[], Any]) -> Any:
        """`make()`, worked out once for each state of the level and of what is selected in it:
        the window is drawn 60 times a second, a level has 20,000 tiles."""
        key = (self.doc.version, self.sel.revision)
        if self._known[0] != key:
            self._known = (key, {})
        known = self._known[1]
        if what not in known:
            known[what] = make()
        return known[what]

    def let_go(self) -> None:
        """Give back the pictures: another level is in front. What was drawn in it, and its undo, stay."""
        self.look.let_go()
        self.tiles.invalidate_all()

    def fill_side(self) -> None:
        """The level's entry in the campaign, and which texts its hints show."""
        doc = self.doc
        entry = campaign.entry(campaign.load(), doc.map_id) if isinstance(doc.map_id, int) else None
        doc.side = {"entry": dict(entry)} if entry else {}
        self.saved_side = json.loads(json.dumps(doc.side))
        self.hint_names = names_in(doc)  # of the texts its hints show, as it was saved last
        self.words_before: dict = {}  # the texts this level changed in the file, as they were

    @property
    def title(self) -> str:
        entry = self.doc.get("entry")
        return entry["name"] if entry else self.doc.name

    @property
    def unsaved(self) -> bool:
        return self.doc.unsaved


def list_lengths(doc: Document) -> dict:
    """How many there are of what a selection knows by its place in a list."""
    return {"offgrid": len(doc.offgrid), **{kind: len(rows_of(doc, kind)) for kind in MARKS}}


class Levels:
    """The part of the editor (app.py) that keeps the levels."""

    @property
    def doc(self) -> Document:
        return self.level.doc

    @property
    def sel(self) -> Selection:
        return self.level.sel

    @sel.setter
    def sel(self, value: Selection) -> None:
        self.level.sel = value

    @property
    def route(self) -> RouteLayer:
        return self.level.route

    @property
    def zoom(self) -> float:
        return self.level.zoom

    @property
    def cam(self) -> list:
        return self.level.cam

    @cam.setter
    def cam(self, value) -> None:
        self.level.cam = list(value)

    def open(self, name: str, data: dict | None = None) -> OpenLevel:
        """Bring level `name` to the front; `data`: a new one, with this content."""
        name = str(name)
        if self.levels:
            self.settle()
        if name not in self.levels:
            path = os.path.join(campaign.MAPS_DIR, f"{name}.json")
            made = data is not None
            if data is None and not os.path.exists(path):
                data = new_map(int(name) if name.isdigit() else name)
                self.flash(f"{name} is a new level: it is written when you save it")
            try:
                level = OpenLevel(self, Document(name, data))
            except (OSError, ValueError) as e:  # half merged, written by hand
                if not self.levels:
                    raise
                self.flash(f"The map file cannot be read: {e}", ui.ERR)
                return self.level
            self.levels[name] = level
            left = level.doc.recovery() if not made else None
            if left is not None:
                back = lambda: self._recover(level, *left)  # noqa: E731
                level.banner = Banner(
                    "Work on this level was not saved the last time",
                    [("Bring it back", back), ("Forget it", lambda: self._forget(level))],
                )
        self.level = self.levels[name]
        self.recent = [self.level, *(level for level in self.recent if level is not self.level)]
        for level in self.recent[DRAWN:]:
            level.let_go()
        del self.recent[DRAWN:]
        if self.level.cam == [0.0, 0.0]:
            self.center_on_start()
        pygame.display.set_caption(" · ".join(t for t in ("Ninja Editor", self.place_of(name), self.level.title) if t))
        if name.isdigit():
            settings.set_editor_level(int(name))
        if self.group in KINDS:
            self.group = self.ground_kind()
        return self.level

    def keep_aside(self, now_too: bool = False) -> None:
        """Keep a copy of what is not saved, of every level, for after a crash."""
        for level in self.levels.values():
            side = {}
            if level.doc.side.get("entry") != level.saved_side.get("entry"):
                side["entry"] = level.doc.side.get("entry")
            if words := self.new_words(level):
                side["words"] = words
            level.doc.autosave(now_too, side)

    def _recover(self, level: OpenLevel, data: dict, side: dict) -> None:
        level.banner = None
        level.doc.replace(data, "Bring back unsaved work", side)
        self.flash("The unsaved work is back (undo takes it away again)", ui.OK)

    def _forget(self, level: OpenLevel) -> None:
        level.banner = None
        level.doc.forget_recovery()

    def neighbour(self, step: int) -> None:
        """The level before or after this one in the campaign."""
        ids = [str(i) for i in campaign.order(campaign.load())]
        if self.doc.name not in ids:
            self.flash("This level is not in the campaign", ui.DIM)
            return
        i = ids.index(self.doc.name) + step
        if 0 <= i < len(ids):
            self.open(ids[i])
        else:
            self.flash("There is no level " + ("before" if step < 0 else "after") + " this one", ui.DIM)

    def place_of(self, name: str) -> str:
        """ "1-8": the level's place in the campaign as the game shows it, "" for a draft."""
        if self._places is None:
            self._places = {
                str(entry["id"]): f"{c}-{k}"
                for c, chapter in enumerate(campaign.load().get("chapters", []), start=1)
                for k, entry in enumerate(chapter["levels"], start=1)
            }
        return self._places.get(name, "")

    def save(self, level: OpenLevel | None = None, plan: bool = True) -> bool:
        """Write the level: its map, its entry in the campaign, the words of its hints. With
        `plan` its route is searched again if the planned run no longer gets through."""
        level = level or self.level
        doc = level.doc
        self.ui.blur()
        if doc.changed_on_disk() and doc.unsaved:
            if level is not self.level:
                self.open(doc.name)  # the question is asked over its level
            self._ask_about_disk(level)
            self.flash("The map file was changed by something else: choose first", ui.WARN)
            return False
        try:
            doc.save()
            self._save_side(level)
        except (OSError, ValueError, KeyError, SystemExit) as e:
            doc.not_saved()  # (the map may be: its name, its story or its hints are not)
            self.flash(f"Could not save {doc.path}: {type(e).__name__}: {e}", ui.ERR)
            return False
        self.flash(f"Saved {doc.path}  ·  {time.strftime('%H:%M:%S')}", ui.OK)
        level.plan_due = plan
        self.plan_if_due(level)
        return True

    def plan_if_due(self, level: OpenLevel) -> None:
        """After a save, once the checks know the level as it was saved: search a run that broke
        again, around the change. A level that never had a plan waits until it is asked for."""
        busy = level.route.planning or (self.job is not None and self.job_level is level)
        if not level.plan_due or busy or not level.checks.fresh:
            return
        level.plan_due = False
        if level.checks.needs_plan and level.checks.plan is not None and not level.unsaved:
            level.route.plan()

    def _save_side(self, level: OpenLevel) -> None:
        side = level.doc.side
        entry, saved = side.get("entry"), level.saved_side.get("entry") or {}
        if entry and entry != saved:  # only what was changed here: the file may have moved on
            data = campaign.load()
            campaign.change(data, level.doc.map_id, **{k: v for k, v in entry.items() if v != saved.get(k)})
            now = campaign.entry(data, level.doc.map_id) or {}
            for name in [n for n in saved if n not in entry]:
                now.pop(name, None)
            campaign.save(data)
            campaign.write_docs(data)
        self.save_words(level)
        level.saved_side = json.loads(json.dumps(side))

    def save_all(self) -> bool:
        """Save every level that is not; False if one of them could not be."""
        saved = [self.save(level) for level in self.levels.values() if level.unsaved]
        return all(saved)

    def add_to_campaign(self, after: int | None = None, before: int | None = None) -> None:
        """Give a draft the next free id and its place in the campaign, after or before a level."""
        doc = self.doc
        data, was = campaign.load(), campaign.load()
        new = campaign.next_id(data, campaign.map_ids())
        name = doc.name.replace("-", " ").replace("_", " ").title()
        names = {entry["name"] for chapter in data["chapters"] for entry in chapter["levels"]}
        if name in names:
            name = f"{name} {new}"
        campaign.add(data, new, name, "", after=after, before=before, gameplay="")
        fresh = Document(str(new), doc.copy())
        fresh.map_id = new
        fresh.map.meta_data["map"] = new
        fresh.save()
        campaign.rearrange(was, data)
        self.save_words(self.level)
        old = self.levels.pop(doc.name)
        old.doc.forget_recovery()
        if os.path.exists(doc.path):
            os.remove(doc.path)  # the draft goes on under its number
        self._reset_level_names()
        self.open(str(new))
        self.panel_tab = "level"
        self.flash(f"In the campaign as {self.place_of(str(new))}, level id {new}. Now its name and story", ui.OK)

    def move_level(self, lvl: int, after: int | None = None, before: int | None = None) -> None:
        data, old = campaign.load(), campaign.load()
        campaign.move(data, lvl, after=after, before=before)
        campaign.rearrange(old, data)
        self._reset_level_names()

    def _reset_level_names(self) -> None:
        """The lists of levels are read again, the game's own, too."""
        from scripts import level_cache, level_info

        self._places = self._texts = self._lines = self._shown = None
        level_info.reload()
        level_cache.invalidate_level_cache()

    def _ask_about_disk(self, level: OpenLevel) -> None:
        def theirs():
            try:
                level.doc.reload()
            except (OSError, ValueError) as e:
                self.flash(f"The map file cannot be read: {e}", ui.ERR)
                return
            level.banner = None
            level.sel.clear()
            self.flash("Loaded the changed file (undo brings yours back)", ui.OK)

        def mine():
            level.banner = None
            level.doc.keep_mine()

        level.banner = Banner(
            "The map file was changed by something else, and you have unsaved changes",
            [("Load the file", theirs), ("Keep mine", mine)],
        )

    def look_at_disk(self) -> None:
        """A map file that something else wrote (git, a script) is loaded again."""
        now = time.monotonic()
        if now - self._disk_at < DISK_SECONDS or self.doc.in_step or self.play is not None:
            return
        self._disk_at = now
        doc = self.doc
        if self.level.banner is not None or not doc.changed_on_disk():
            return
        if doc.unsaved:
            self._ask_about_disk(self.level)
            return
        try:
            doc.reload()
        except (OSError, ValueError, KeyError) as e:
            self.flash(f"The map file cannot be read: {e}", ui.ERR)
            doc.keep_mine()
            return
        self.sel.clear()
        self.level.checks.load_plan()
        self.flash("The map file has changed: loaded it again")

    # --- what is kept beside the map ---------------------------------------------------
    def edit_entry(self, **fields) -> None:
        """Change the level's entry in the campaign (written with the next save)."""
        entry = {**self.doc.get("entry", {}), **fields}
        entry = {k: v for k, v in entry.items() if v or k in ("id", "name", "setting")}
        if not entry.get("name"):
            self.flash("A level needs a name", ui.WARN)
            return
        with self.doc.step("Change the " + " and ".join(catalog.ENTRY_NAMES.get(f, f) for f in fields)):
            self.doc.set("entry", entry)

    def set_target(self, i: int, text: str) -> None:
        """A medal time from what was typed, in seconds."""
        try:
            value = float(text.replace(",", ".") or 0)
        except ValueError:
            self.flash(f"{text!r} is no time in seconds", ui.WARN)
            return
        targets = list(self.doc.get("entry", {}).get("targets") or [0, 0, 0])
        targets[i] = int(value) if value == int(value) else value
        if all(targets) and not targets[0] < targets[1] < targets[2]:
            self.flash("Gold is the shortest time, then silver, then bronze", ui.WARN)
            return
        self.edit_entry(targets=targets if any(targets) else None)

    def suggest_targets(self) -> None:
        """Medal times from the planned run, as the other levels have them."""
        plan = self.level.checks.plan
        if plan is None:
            self.flash("The route is not planned yet: then its time says what to aim for", ui.WARN)
            return
        times = campaign.medal_times(plan["frames"] / 60)
        self.edit_entry(targets=times)
        self.flash(f"{times[0]}, {times[1]} and {times[2]} s for a planned run of {plan['frames'] / 60:.1f} s")

    def set_field(self, name: str, value, label: str) -> None:
        with self.doc.step(label):
            self.doc.set(name, value)
