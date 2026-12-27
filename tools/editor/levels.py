"""The levels that are open in the editor, and what of a level is kept outside its map file.

`Levels` is the part of the editor that opens, saves and places levels: the map
files, the entry of a level in data/levels.json (its name, story and medal
times, its place in the campaign), and in data/strings.json the words of its
hints and the line on its card. Every level that was opened stays open until the editor
closes, with its undo, its view and what is not saved.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass

import pygame

from scripts.ground import KINDS
from scripts.settings import settings
from tools import campaign
from tools.editor import catalog, ui
from tools.editor.checks import Changes, Checks
from tools.editor.document import CARD_LINE, Document, new_map
from tools.editor.look import GameLook
from tools.editor.play import Trail
from tools.editor.route import RouteLayer
from tools.editor.selection import Selection
from tools.editor.tiles import WorldView

DISK_SECONDS = 1.0  # between two looks at the map file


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
        self.route = RouteLayer(doc, ed.save)
        self.checks = Checks(doc)
        self.changes = Changes(doc)
        self.sel = Selection()
        self.trail: Trail | None = None
        self.cam = [0.0, 0.0]
        self.zoom = ui.DEFAULT_ZOOM
        self.zoom_f = self.zoom
        self.banner: Banner | None = None
        self.hot = None  # the finding a click brought into view
        doc.listeners.append(self._changed)
        self.fill_side()

    def _changed(self, cells: set | None) -> None:
        if cells is None:
            self.tiles.invalidate_all()
        else:
            self.tiles.invalidate_tiles(cells)

    def fill_side(self) -> None:
        """The level's entry in the campaign, the words of its hints and the line on its card."""
        doc = self.doc
        entry = campaign.entry(campaign.load(), doc.map_id) if isinstance(doc.map_id, int) else None
        doc.side = {"entry": dict(entry)} if entry else {}
        self.saved_side = json.loads(json.dumps(doc.side))

    @property
    def title(self) -> str:
        entry = self.doc.get("entry")
        return entry["name"] if entry else self.doc.name

    @property
    def unsaved(self) -> bool:
        return self.doc.unsaved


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
            if data is None and not os.path.exists(path):
                data = new_map(int(name) if name.isdigit() else name)
                self.flash(f"{name} is a new level: it is written when you save it")
            level = OpenLevel(self, Document(name, data))
            self.levels[name] = level
            left = level.doc.recovery() if data is None else None
            if left is not None:
                level.banner = Banner(
                    "Work on this level was not saved the last time",
                    [("Bring it back", lambda: self._recover(level, left)), ("Forget it", lambda: self._forget(level))],
                )
        self.level = self.levels[name]
        if self.level.cam == [0.0, 0.0]:
            self.center_on_start()
        pygame.display.set_caption(" · ".join(t for t in ("Ninja Editor", self.place_of(name), self.level.title) if t))
        if name.isdigit():
            settings.set_editor_level(int(name))
        if self.group in KINDS:
            self.group = self.ground_kind()
        return self.level

    def _recover(self, level: OpenLevel, data: dict) -> None:
        level.banner = None
        level.doc.replace(data, "Bring back unsaved work")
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

    def save(self, level: OpenLevel | None = None) -> bool:
        """Write the level: its map, its entry in the campaign, the words of its hints."""
        level = level or self.level
        doc = level.doc
        self.ui.blur()
        if doc.changed_on_disk() and doc.unsaved and level.banner is None:
            self._ask_about_disk(level)
            self.flash("The map file was changed by something else: choose first", ui.WARN)
            return False
        try:
            doc.save()
            self._save_side(level)
        except (OSError, SystemExit) as e:
            self.flash(f"Could not save {doc.path}: {e}", ui.ERR)
            return False
        self.flash(f"Saved {doc.path}  ·  {time.strftime('%H:%M:%S')}", ui.OK)
        if level.checks.needs_plan and not level.route.planning and level.checks.plan is not None:
            level.route.plan()  # the change broke the run: search it again around the change
        return True

    def _save_side(self, level: OpenLevel) -> None:
        side = level.doc.side
        if side.get("entry") != level.saved_side.get("entry") and side.get("entry"):
            data = campaign.load()
            campaign.change(data, level.doc.map_id, **side["entry"])
            old = campaign.entry(data, level.doc.map_id) or {}
            for name in [n for n in old if n not in side["entry"]]:
                del old[name]
            campaign.save(data)
            campaign.write_docs(data)
        if side.get("words"):
            strings = campaign.load_strings()
            texts = strings[campaign.LANGUAGE]
            for name, words in side["words"].items():
                if name == CARD_LINE:
                    name = campaign.line_keys(campaign.load(), texts)[level.doc.map_id]
                texts[name] = words
            campaign.save_strings(strings)
            self._texts = None
        level.saved_side = json.loads(json.dumps(side))

    def save_all(self) -> bool:
        """Save every level that is not; False if one of them could not be."""
        saved = [self.save(level) for level in self.levels.values() if level.unsaved]
        return all(saved)

    def add_to_campaign(self, after: int) -> None:
        """Give a draft the next free id and its place in the campaign, after level `after`."""
        doc = self.doc
        data, before = campaign.load(), campaign.load()
        new = campaign.next_id(data, campaign.map_ids())
        name = doc.name.replace("-", " ").replace("_", " ").title()
        names = {entry["name"] for chapter in data["chapters"] for entry in chapter["levels"]}
        if name in names:
            name = f"{name} {new}"
        campaign.add(data, new, name, "", after=after, gameplay="")
        fresh = Document(str(new), doc.copy())
        fresh.map_id = new
        fresh.map.meta_data["map"] = new
        fresh.save()
        campaign.rearrange(before, data)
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

        self._places = self._texts = self._lines = None
        level_info.reload()
        level_cache.invalidate_level_cache()

    def _ask_about_disk(self, level: OpenLevel) -> None:
        def theirs():
            level.banner = None
            level.doc.reload()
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

    def hint_words(self, name: str) -> str:
        """What the player reads for the hint text `name`."""
        words = self.doc.get("words", {})
        return words[name] if name in words else self._strings().get(name, "")

    def set_hint_words(self, text: str) -> None:
        one = self.one_selected()
        if one is None or one[0] != "mark" or one[1][0] != "hints":
            return
        name = self.doc.get("hints")[one[1][1]]["text"]
        with self.doc.step("Change the words of a hint"):
            self.doc.set("words", {**self.doc.get("words", {}), name: text.strip()})

    def card_line(self) -> str:
        """The line of the story on the level's card (scripts/story.level_line)."""
        words = self.doc.get("words", {})
        if CARD_LINE in words:
            return words[CARD_LINE]
        texts = self._strings()
        if self._lines is None:
            self._lines = campaign.line_keys(campaign.load(), texts)
        return texts.get(self._lines.get(self.doc.map_id, ""), "")

    def set_card_line(self, text: str) -> None:
        with self.doc.step("Change the line on the level card"):
            self.doc.set("words", {**self.doc.get("words", {}), CARD_LINE: " ".join(text.split())})

    def _strings(self) -> dict:
        if self._texts is None:
            self._texts = campaign.load_strings()[campaign.LANGUAGE]
        return self._texts
