"""What the player reads in a level: its hints and the line on its card.

`Words` is the part of the editor (app.py) that finds, changes and saves these texts.
They are kept in data/strings.json under a name, a map only holds the name (scripts/hints.py).
Nobody has to think of one: a new hint gets a name of its own ("hint.12.3", `OWN`), and that
goes from the file again with the last hint that used it. Several hints can share a text, in
one level or in many. The editor then says where else it is read, and gives a hint words of
its own if asked to.

What is written but not saved is in the document (Document.side["words"]), so undo knows it.
"""

from __future__ import annotations

import os
import re

from scripts import hints
from tools import campaign
from tools.editor import ui
from tools.editor import selection as sel_
from tools.editor.document import CARD_LINE
from tools.editor.selection import STAMPS_DIR, Selection

OWN = re.compile(r"hint\..+\.\d+")  # the names the editor gives
# Which field of a mark is the words on it
FIELDS = {"hints": "text", "notes": "text", "parts": "name", "obstacles": "label"}
# The keys a hint can show, for the buttons beside its words: name, what it is in the text
KEYS = (
    ("Run", "[left+right]"),
    ("Jump", "[jump]"),
    ("Dash", "[dash]"),
    ("Roll", "[roll]"),
    ("Shoot", "[shoot]"),
    ("Pause", "[pause_toggle]"),
)


def names_in(doc) -> set[str]:
    """The names of the texts a level's hints show."""
    return {row["text"] for row in doc.get("hints", ())}


class Words:
    # --- the words of a mark ------------------------------------------------------------
    def words_of(self, kind: str, i: int) -> str:
        row = sel_.rows_of(self.doc, kind)[i]
        return self.hint_words(row["text"]) if kind == "hints" else row.get(FIELDS[kind], "")

    def set_words(self, kind: str, i: int, text: str) -> None:
        if kind != "hints":
            self.edit_mark(kind, i, **{FIELDS[kind]: text})
            return
        hints_ = self.doc.get("hints", ())
        if i >= len(hints_):
            return  # (it went while its words were typed)
        rows = [row.rstrip() for row in text.strip().split("\n")]
        with self.doc.step("Change the words of a hint"):
            self._keep(hints_[i]["text"], "\n".join(rows))

    def write_on(self, kind: str, i: int) -> None:
        """Select a mark and type its words."""
        self.use_tool("select")
        self.choose(Selection(marks={(kind, i)}))
        self.show_panel()
        self.ui.focus(
            ui.TextField(
                f"{kind} {i} words",
                self.words_of(kind, i),
                lambda text: self.set_words(kind, i, text),
                lines=kind in ("hints", "notes"),
            )
        )

    def add_key(self, i: int, token: str) -> None:
        """Put a key into the words of hint `i`, where the typing is."""
        if self.ui.typing is None:
            self.write_on("hints", i)
            self.ui.typing.mark = None  # behind the words, not in their place
        self.ui.typing.insert(token)

    # --- the texts ------------------------------------------------------------------------
    def hint_words(self, name: str) -> str:
        """What the player reads for the hint text `name`: as it is being typed, as it was
        changed in this level or in another open one, or as it is saved."""
        typing = self.ui.typing
        one = self.one_selected()
        if typing is not None and one is not None and one[0] == "mark" and one[1][0] == "hints":
            rows = self.doc.get("hints", ())
            if typing.key == f"hints {one[1][1]} words" and rows[one[1][1]]["text"] == name:
                return typing.text
        for level in (self.level, *self.levels.values()):
            words = self.new_words(level)
            if name in words:
                return words[name]
        return self._strings().get(name) or self._gone.get(name, "")

    @staticmethod
    def new_words(level) -> dict:
        """The texts of an open level that are not in the file yet, by name. A change that was
        saved and then undone is one, too: the text as it was before."""
        now, saved = level.doc.side.get("words", {}), level.saved_side.get("words", {})
        undone = {name: text for name, text in level.words_before.items() if name in saved and name not in now}
        return {**undone, **{name: text for name, text in now.items() if text != saved.get(name)}}

    def _keep(self, name: str, text: str) -> None:
        self.doc.set("words", {**self.doc.get("words", {}), name: text})

    def new_hint_name(self) -> str:
        """A free name for a text that only this level has."""
        words = {name for level in self.levels.values() for name in level.doc.side.get("words", {})}
        taken = words | set(self._strings()) | set(self._gone) | names_in(self.doc)
        n = 1
        while f"hint.{self.doc.name}.{n}" in taken:
            n += 1
        return f"hint.{self.doc.name}.{n}"

    def own_words(self, i: int) -> None:
        """Hint `i` gets a copy of its text: a change to it is a change here only."""
        name, words = self.new_hint_name(), self.words_of("hints", i)
        rows = sel_.rows_of(self.doc, "hints")
        rows[i] = {**rows[i], "text": name}
        with self.doc.step("Give a hint its own words"):
            sel_.set_rows(self.doc, "hints", rows)
            self._keep(name, words)
        self.write_on("hints", i)

    def take_text(self, i: int, name: str) -> None:
        """Hint `i` shows a text that is there already."""
        if i >= len(self.doc.get("hints", ())):
            return  # (it went while the text was chosen: the file has changed)
        with self.doc.step("Take another text for a hint"):
            rows = sel_.rows_of(self.doc, "hints")
            rows[i] = {**rows[i], "text": name}
            sel_.set_rows(self.doc, "hints", rows)

    def hint_texts(self) -> list[tuple[str, str]]:
        """(name, words) of every text a hint can show."""
        names = [n for n in self._strings() if n.startswith("hint.") and not n.endswith(".touch")]
        for level in self.levels.values():
            names += [n for n in level.doc.side.get("words", {}) if n != CARD_LINE and n not in names]
        return [(n, words) for n in names if n != hints.BUBBLE and (words := self.hint_words(n))]

    def also_in(self, name: str, level=None) -> list[str]:
        """The levels (and stamps) but `level`, the one in front, that show the text `name`."""
        but = (level or self.level).doc.name
        if self._shown is None:
            self._shown = {}
            for folder, what in ((campaign.MAPS_DIR, ""), (STAMPS_DIR, "stamp ")):
                for file in sorted(os.listdir(folder)) if os.path.isdir(folder) else ():
                    with open(os.path.join(folder, file), encoding="utf-8") as f:
                        for found in set(re.findall(r'"(hint\.[^"]+)"', f.read())):
                            self._shown.setdefault(found, []).append(what + file.removesuffix(".json"))
        saved = [n for n in self._shown.get(name, ()) if n not in self.levels]
        opened = [n for n, other in self.levels.items() if name in names_in(other.doc)]
        return sorted((n for n in saved + opened if n != but), key=lambda n: (not n.isdigit(), n.zfill(4)))

    def bring_words(self) -> None:
        """After hints came from elsewhere (in the same step): the words that are not saved yet."""
        words = self.doc.get("words", {})
        for name in names_in(self.doc) - set(words) - set(self._strings()):
            self._keep(name, self.hint_words(name))

    # --- the line on the level's card ----------------------------------------------------------
    def card_line(self) -> str:
        """The line of the story on the level's card (scripts/story.level_line)."""
        words, texts = self.new_words(self.level), self._strings()
        if CARD_LINE in words:
            return words[CARD_LINE]
        if self._lines is None:
            self._lines = campaign.line_keys(campaign.load(), texts)
        return texts.get(self._lines.get(self.doc.map_id, ""), "")

    def set_card_line(self, text: str) -> None:
        with self.doc.step("Change the line on the level card"):
            self._keep(CARD_LINE, " ".join(text.split()))

    # --- the file ----------------------------------------------------------------------------------
    def _strings(self) -> dict:
        if self._texts is None:
            self._texts = campaign.load_strings()[campaign.LANGUAGE]
        return self._texts

    def save_words(self, level) -> None:
        """Write the texts of a level that was just saved. A text with a name of its own goes
        when no hint shows it any more (undo and another save bring it back)."""
        strings = campaign.load_strings()
        texts = strings[campaign.LANGUAGE]
        before = dict(texts)
        self._texts, self._shown = texts, None
        shown, words = names_in(level.doc), self.new_words(level)
        if CARD_LINE in words:
            key = campaign.line_keys(campaign.load(), texts)[level.doc.map_id]
            level.words_before.setdefault(CARD_LINE, texts.get(key, ""))
            texts[key] = words.pop(CARD_LINE)
        for name in shown - set(words) - set(texts):
            if text := self.hint_words(name):
                words[name] = text
        for name, text in words.items():
            if name in shown or not OWN.fullmatch(name):
                level.words_before.setdefault(name, texts.get(name, ""))
                _put(texts, name, text)
            else:  # its hint was taken away before a save: not in the file, but an undo needs it
                self._gone[name] = text
        for name in level.hint_names - shown:
            if name in texts and OWN.fullmatch(name) and not self.also_in(name, level):
                self._gone[name] = texts.pop(name)
        level.hint_names = shown
        if texts != before:
            campaign.save_strings(strings)


def _put(texts: dict, name: str, text: str) -> None:
    """Set a text; a new one goes behind the other hints."""
    if name not in texts:
        rows = list(texts.items())
        at = max((i for i, (n, _t) in enumerate(rows) if n.startswith("hint.")), default=len(rows) - 1)
        rows.insert(at + 1, (name, text))
        texts.clear()
        texts.update(rows)
    texts[name] = text


__all__ = ["FIELDS", "KEYS", "OWN", "Words", "names_in"]
