"""What follows from the level while it is drawn: the checks and what is new since the last commit.

Both are worked out a moment after the last change, the checks in a thread of
their own with a copy of the level, so that drawing never waits for them.
"""

from __future__ import annotations

import threading
import time

from tools import campaign
from tools.editor import diff
from tools.editor.document import CARD_LINE, Document
from tools.worlds import lint
from tools.worlds.lint import Finding

REST = 0.35  # s without a change before the checks run


class Checks:
    """The findings of tools/worlds/lint.py for a level, kept up to date."""

    def __init__(self, doc: Document):
        self.doc = doc
        self.found: list[Finding] = []
        self.version = -1  # of the level the findings belong to
        self.plan: dict | None = None  # the saved plan of its route
        self.way: list | None = None  # the plan's run, px of the ninja's middle
        self.broke = ""
        self._thread: threading.Thread | None = None
        self._result: tuple | None = None
        self._seen = (-1, 0.0)  # (version, since when)
        self._plan_changed = False
        self.load_plan()

    def load_plan(self) -> None:
        """Read the saved plan (again: a new one was made)."""
        from tools.worlds.route import load_plan

        try:
            self.plan = load_plan(self.doc.map_id)
        except (OSError, ValueError, KeyError):
            self.plan = None
        self._plan_changed = True

    # --- reading ---------------------------------------------------------------------
    @property
    def fresh(self) -> bool:
        return self.version == self.doc.version and not self._plan_changed

    @property
    def errors(self) -> list[Finding]:
        return lint.errors(self.found)

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.found if f.severity == lint.WARNING and not f.waived]

    @property
    def route_text(self) -> tuple[str, bool]:
        """(how the route stands, whether that is good)."""
        if not self.doc.get("route"):
            return "No route yet", False
        if self.plan is None:
            return "The route is not planned yet", False
        wrong = next((f for f in self.found if f.rule == "plan"), None)
        if wrong is not None:
            return wrong.text[:1].upper() + wrong.text[1:], False
        return f"The planned run gets to the flag in {self.plan['frames'] / 60:.1f} s", True

    @property
    def needs_plan(self) -> bool:
        return bool(self.doc.get("route")) and (self.plan is None or any(f.rule == "plan" for f in self.found))

    # --- keeping up --------------------------------------------------------------------
    def update(self) -> bool:
        """Call every frame; True when there are new findings."""
        new = False
        if self._result is not None and self._thread is not None and not self._thread.is_alive():
            self.version, self.found, self.way, self.broke = self._result
            self._result = self._thread = None
            new = True
        now = time.monotonic()
        if self._seen[0] != self.doc.version:
            self._seen = (self.doc.version, now)
        if self.fresh or self._thread is not None or self.doc.in_step or now - self._seen[1] < REST:
            return new
        self.run()
        return new

    def run(self, wait: bool = False) -> None:
        version, ml, plan = self.doc.version, self.doc.level(), self.plan
        ml.words = self.doc.side.get("words") or {}
        if self.doc.side.get("entry"):
            saved = campaign.card(self.doc.map_id) or {}
            line = ml.words.get(CARD_LINE, saved.get(campaign.CARD_LINE, ""))
            ml.card = {**self.doc.side["entry"], campaign.CARD_LINE: line}
        self._plan_changed = False

        def work():
            try:
                found = lint.lint(ml, plan)
            except Exception as e:  # a half drawn level may be anything; say so instead of stopping
                self._result = (version, [], None, f"{type(e).__name__}: {e}")
                return
            run = getattr(ml, "played", None)
            way = [(s[0] + 4, s[1] + 7) for s in run["states"][::3]] if run else None
            self._result = (version, found, way, "")

        self._thread = threading.Thread(target=work, daemon=True)
        self._thread.start()
        if wait:
            self._thread.join()
            self.update()


class Changes:
    """What is different from the last commit, worked out while it is shown."""

    def __init__(self, doc: Document):
        self.doc = doc
        self.old: dict | None = None
        self.diff = diff.Diff()
        self._version = -1

    def look(self) -> None:
        """Read the last commit (again)."""
        self.old = diff.committed(self.doc.path)
        self._version = -1

    def update(self) -> None:
        if self._version != self.doc.version and not self.doc.in_step:
            self._version = self.doc.version
            self.diff = diff.compare(self.old, self.doc)
