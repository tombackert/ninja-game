"""What opens over the level: the level browser, a new level, questions, the command palette.

A page has the keys and the mouse while it is there. Esc or a click beside it
closes it.
"""

from __future__ import annotations

import os
from typing import Any, Callable

import pygame

from scripts import level_info, map_format
from tools import campaign
from tools.editor import commands, panels, ui
from tools.editor.document import RECOVERY_DIR, Document, left_behind, new_map

CARD = (196, 146)
THUMB = (188, 106)
GAP = 10


class Page:
    size = (560, 420)

    def __init__(self, ed):
        self.ed = ed

    def rect(self) -> pygame.Rect:
        w, h = self.ed.screen.get_size()
        r = pygame.Rect(0, 0, min(self.size[0], w - 40), min(self.size[1], h - 40))
        r.center = (w // 2, h // 2)
        return r

    def close(self) -> None:
        self.ed.ui.typing = None
        self.ed.page = None

    def key(self, event) -> None:
        """A key no text field took."""
        if event.key == pygame.K_ESCAPE:
            self.close()

    def typed(self, event) -> None:
        """A key the text field took (Return and Esc end the typing)."""

    def draw(self, u: ui.Ui) -> None:
        """The frame and the paper; the page itself draws on."""
        u.hit(u.surf.get_rect(), self.close)
        r = self.rect()
        u.panel(r, ui.PANEL, 12, ui.BORDER)
        u.hit(r)


class Dialog(Page):
    """A question with its answers: (label, action, the usual one)."""

    size = (460, 190)

    def __init__(self, ed, title: str, text: str, answers: list):
        super().__init__(ed)
        self.title = title
        self.text = text
        self.answers = [(a[0], a[1], len(a) > 2 and a[2]) for a in answers]

    def answer(self, action: Callable[[], Any] | None) -> None:
        self.close()
        if action is not None:
            action()

    def key(self, event) -> None:
        super().key(event)
        if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            usual = next((a for _l, a, strong in self.answers if strong), None)
            if usual is not None:
                self.answer(usual)

    def draw(self, u) -> None:
        super().draw(u)
        r = self.rect()
        u.text(self.title, (r.x + 24, r.y + 22), u.fonts.title)
        u.paragraph(self.text, r.x + 24, r.y + 54, r.w - 48, lines=4)
        x = r.right - 20
        for label, action, strong in reversed(self.answers):
            w = u.fonts.small.size(label)[0] + 32
            b = pygame.Rect(x - w, r.bottom - 50, w, 32)
            u.button(b, label, lambda a=action: self.answer(a), strong=strong)
            x = b.left - 10


class Finder(Page):
    """A list to choose from by typing a part of a name."""

    size = (560, 440)
    ask = ""  # what the empty field says
    row_h = 32

    def __init__(self, ed):
        super().__init__(ed)
        self.query = ""
        self.at = 0
        ed.ui.focus(ui.TextField("find", "", self._search, live=True))

    def rows(self) -> list:
        """What there is: (text to search in, what `run` gets)."""
        return []

    def run(self, row) -> None:
        pass

    def draw_row(self, u, r: pygame.Rect, row) -> None:
        pass

    def _search(self, text: str) -> None:
        self.query, self.at = text, 0

    def found(self) -> list:
        words = self.query.lower().split()
        hits = [(text.lower(), row) for text, row in self.rows() if all(w in text.lower() for w in words)]
        if words:
            hits.sort(key=lambda hit: not hit[0].startswith(self.query.lower()))
        return [row for _text, row in hits]

    def choose(self, row) -> None:
        self.close()
        self.run(row)

    def typed(self, event) -> None:
        rows = self.found()
        if event.key == pygame.K_ESCAPE:
            self.close()
        elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER) and rows:
            self.choose(rows[min(self.at, len(rows) - 1)])
        elif event.key in (pygame.K_DOWN, pygame.K_UP):
            self.at = max(0, min(len(rows) - 1, self.at + (1 if event.key == pygame.K_DOWN else -1)))

    def draw(self, u) -> None:
        super().draw(u)
        r = self.rect()
        field = pygame.Rect(r.x + 16, r.y + 16, r.w - 32, 36)
        u.field(field, "find", self.query, self._search, hint=self.ask, live=True, font=u.fonts.ui)
        rows = self.found()
        visible = (r.h - 76) // self.row_h
        first = max(0, min(self.at - visible + 1, len(rows) - visible)) if self.at >= visible else 0
        for i, item in enumerate(rows[first : first + visible]):
            row = pygame.Rect(r.x + 12, r.y + 64 + i * self.row_h, r.w - 24, self.row_h - 2)
            if first + i == self.at or u.over(row):
                u.panel(row, ui.ACCENT_DIM if first + i == self.at else ui.PANEL_2, 6)
            self.draw_row(u, row, item)
            u.hit(row, lambda item=item: self.choose(item))
        if not rows:
            u.text("Nothing like that", (r.x + 26, r.y + 72), u.fonts.small, ui.DIM)


class Palette(Finder):
    """Every command by its name (Cmd K)."""

    ask = "What do you want to do?"

    def rows(self) -> list:
        shown = [c for c in self.ed.commands if c.when(self.ed) and c.name != "Find a command"]
        return [(f"{c.name} {c.more} {c.group}", c) for c in shown]

    def run(self, row) -> None:
        row.run()

    def draw_row(self, u, r, row) -> None:
        t = u.text(row.name, (r.x + 10, r.centery), u.fonts.ui, ui.TEXT, "midleft")
        u.text(row.more, (t.right + 12, r.centery), u.fonts.small, ui.FAINT, "midleft", r.right - t.right - 110)
        if row.keys:
            key = commands.shown_key(row.keys[0])
            w = ui.key_chip_width(u.fonts, key)
            ui.key_chip(u.surf, u.fonts, key, (r.right - w - 8, r.y + 6))


class HintTexts(Finder):
    """The words of every hint in the game, for hint `i` to show, too."""

    size = (680, 520)
    ask = "Which words?"
    row_h = 44

    def __init__(self, ed, i: int):
        super().__init__(ed)
        self.i = i

    def rows(self) -> list:
        return [(words, (name, words)) for name, words in self.ed.hint_texts()]

    def run(self, row) -> None:
        self.ed.take_text(self.i, row[0])

    def draw_row(self, u, r, row) -> None:
        title, _, rest = row[1].partition("\n")
        u.text(title, (r.x + 10, r.y + 12), u.fonts.small, ui.TEXT, "midleft", r.w - 20)
        u.text(rest.replace("\n", " "), (r.x + 10, r.y + 30), u.fonts.small, ui.FAINT, "midleft", r.w - 20)


class NewLevel(Page):
    """A new level: its name, its sky, and what it starts with."""

    size = (560, 420)

    def __init__(self, ed, copy_of: Document | None = None):
        super().__init__(ed)
        self.name = f"{copy_of.name} copy" if copy_of is not None else ""
        self.sky: str | None = ed.doc.get("background") if copy_of is None else copy_of.get("background")
        self.copy_of = copy_of
        ed.ui.focus(ui.TextField("new level", self.name, self.set_name, live=True))

    def key(self, event) -> None:
        super().key(event)
        if event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.make()

    def typed(self, event) -> None:
        if event.key == pygame.K_ESCAPE:
            self.close()
        elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            self.make()

    def problem(self) -> str:
        from tools.editor.selection import slug

        name = slug(self.name) if self.name.strip() else ""
        if not name:
            return "Give it a name"
        if name.isdigit():
            return "A draft has a name, no number: it gets one when it joins the campaign"
        if name in self.ed.levels or os.path.exists(os.path.join(campaign.MAPS_DIR, f"{name}.json")):
            return f"There is a map {name!r} already"
        return ""

    def make(self) -> None:
        from tools.editor.selection import slug

        if self.problem():
            self.ed.flash(self.problem(), ui.WARN)
            return
        name = slug(self.name)
        if self.copy_of is not None:
            data = self.copy_of.copy()
            data["meta_data"]["map"] = name
            if self.sky:
                data["meta_data"]["background"] = self.sky
            else:
                data["meta_data"].pop("background", None)
        else:
            data = new_map(name, self.sky)
        self.close()
        self.ed.open(name, data)
        self.ed.flash(f"{name}: a draft. Save writes it, the Level panel puts it into the campaign", ui.OK)

    def set_name(self, text: str) -> None:
        self.name = text

    def draw(self, u) -> None:
        super().draw(u)
        ed, r = self.ed, self.rect()
        x, y, w = r.x + 24, r.y + 22, r.w - 48
        u.text("New level" if self.copy_of is None else "A copy of this level", (x, y), u.fonts.title)
        y += 40
        u.text("Name", (x, y), u.fonts.small, ui.DIM)
        field = pygame.Rect(x, y + 20, w, 36)
        u.field(field, "new level", self.name, self.set_name, hint="lantern-bridge", live=True, font=u.fonts.ui)
        y += 74
        u.text("World", (x, y), u.fonts.small, ui.DIM)
        y += 22
        cell = (w - 3 * 10) // 4
        for i, (image, name) in enumerate(panels.SKIES):
            b = pygame.Rect(x + (i % 4) * (cell + 10), y + (i // 4) * 98, cell, 68)
            u.surf.blit(ed.sky_picture(image, b.size), b)
            on = image == self.sky
            pygame.draw.rect(u.surf, ui.ACCENT if on else ui.BORDER, b, 3 if on else 1, border_radius=4)
            u.text(name, (b.centerx, b.bottom + 11), u.fonts.small, ui.TEXT if on else ui.DIM, "center")
            u.hit(b, lambda image=image: setattr(self, "sky", image))
        y = r.bottom - 52
        wrong = self.problem()
        u.text(wrong if self.name.strip() else "It stays a draft until you put it into the campaign", (x, y + 8),
               u.fonts.small, ui.WARN if wrong and self.name.strip() else ui.FAINT, width=w - 230)  # fmt: skip
        u.button(pygame.Rect(r.right - 124, y, 100, 32), "Make it", self.make, strong=not wrong, enabled=not wrong)
        u.button(pygame.Rect(r.right - 214, y, 80, 32), "Cancel", self.close)


class Browser(Page):
    """Every level with its picture: open one, find one, put one elsewhere."""

    def __init__(self, ed, choosing: bool = False):
        """`choosing`: a click puts the draft that is open next to that level (into the campaign)."""
        super().__init__(ed)
        self.choosing = choosing
        self.query = ""
        self.data = campaign.load()
        self.pictures: dict = {}
        self.moving: int | None = None  # the level to be put elsewhere
        self.left = left_behind()  # levels with work that was not saved the last time
        ids = {str(i) for i in campaign.order(self.data)}
        self.drafts = sorted(
            {f[:-5] for f in os.listdir(campaign.MAPS_DIR) if f.endswith(".json")} - ids
            | {name for name in {*ed.levels, *self.left} if name not in ids}
        )
        self._show_current()

    def rect(self) -> pygame.Rect:
        w, h = self.ed.screen.get_size()
        return pygame.Rect(30, 24, w - 60, h - 48)

    def cols(self) -> int:
        return max(1, (self.rect().w - 48 + GAP) // (CARD[0] + GAP))

    def _show_current(self) -> None:
        """Start with the open level in sight."""
        cols, y = self.cols(), 0
        for chapter in self.data["chapters"]:
            ids = [str(level["id"]) for level in chapter["levels"]]
            rows = (len(ids) + cols - 1) // cols
            if self.ed.doc.name in ids:
                y += 34 + ids.index(self.ed.doc.name) // cols * (CARD[1] + GAP)
                break
            y += 34 + rows * (CARD[1] + GAP) + 10
        else:
            y = 0
        self.ed.scrolls["browser"] = max(0, y - 160)

    def sections(self) -> list:
        """(title, [(name of the map, title, place)])."""
        words = self.query.lower().split()

        def fits(*texts) -> bool:
            return all(any(w in t.lower() for t in texts) for w in words)

        out = []
        for c, chapter in enumerate(self.data["chapters"], start=1):
            rows = [
                (str(level["id"]), level["name"], f"{c}-{k}")
                for k, level in enumerate(chapter["levels"], start=1)
                if fits(level["name"], f"{c}-{k}", chapter["name"], level.get("setting", ""), str(level["id"]))
            ]
            if rows:
                out.append((f"{c}  {chapter['name']}", rows))
        drafts = [(name, name, "") for name in self.drafts if fits(name)]
        if drafts and not self.choosing and self.moving is None:
            out.append(("Drafts and test maps", drafts))
        return out

    def _search(self, text: str) -> None:
        self.query = text
        self.ed.scrolls["browser"] = 0

    def typed(self, event) -> None:
        if event.key == pygame.K_ESCAPE:
            self.close()
        elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
            sections = self.sections()
            if sections and self.query:
                self.pick(sections[0][1][0][0])

    def key(self, event) -> None:
        if event.key == pygame.K_ESCAPE and self.moving is not None:
            self.moving = None
            return
        super().key(event)
        if event.unicode and event.unicode.isprintable() and not event.mod & (pygame.KMOD_META | pygame.KMOD_CTRL):
            field = ui.TextField("browser", event.unicode, self._search, live=True)
            field.mark = None
            self.ed.ui.focus(field)
            self._search(event.unicode)

    # --- what a click does ----------------------------------------------------------------
    def pick(self, name: str) -> None:
        """Open a level; or, when one is to be placed: after this one, with Shift before it."""
        ed = self.ed
        side = "before" if pygame.key.get_mods() & pygame.KMOD_SHIFT else "after"
        if self.choosing:
            self.close()
            ed.add_to_campaign(**{side: int(name)})
        elif self.moving is not None:
            if name != str(self.moving):
                ed.move_level(self.moving, **{side: int(name)})
                self.data = campaign.load()
                ed.flash(f"{level_info.level_info(self.moving).name} is now {ed.place_of(str(self.moving))}", ui.OK)
            self.moving = None
        else:
            self.close()
            ed.open(name)

    def move(self, name: str) -> None:
        self.moving = int(name)

    def copy(self, name: str) -> None:
        try:
            doc = self.ed.levels[name].doc if name in self.ed.levels else Document(name)
        except (OSError, ValueError) as e:
            self.ed.flash(f"The map file cannot be read: {e}", ui.ERR)
            return
        self.close()
        self.ed.page = NewLevel(self.ed, doc)

    @staticmethod
    def _draft(name: str) -> Document:
        """A level that is not open, for its picture: one that was never saved as it was left."""
        path = f"{campaign.MAPS_DIR}/{name}.json"
        return Document(name, map_format.load(path if os.path.exists(path) else f"{RECOVERY_DIR}/{name}.json"))

    def picture(self, name: str) -> pygame.Surface:
        if name not in self.pictures:
            path = level_info.thumbnail_path(name)
            if path is not None:
                img = pygame.image.load(path).convert()
            else:
                img = pygame.Surface((320, 180))
                img.fill(ui.CANVAS)
                try:
                    small = panels.minimap(self.ed.levels[name].doc if name in self.ed.levels else self._draft(name))
                except (OSError, ValueError, KeyError):
                    small = None
                if small is not None:
                    img.blit(small[0], small[0].get_rect(center=(160, 90)))
            self.pictures[name] = pygame.transform.smoothscale(img, THUMB)
        return self.pictures[name]

    def draw(self, u) -> None:
        super().draw(u)
        ed, r = self.ed, self.rect()
        title = "Levels"
        if self.choosing:
            title = f"Which level does {ed.doc.name!r} come after?"
        elif self.moving is not None:
            title = f"Which level does {level_info.level_info(self.moving).name!r} come after?"
        t = u.text(title, (r.x + 24, r.y + 24), u.fonts.big)
        if self.moving is not None or self.choosing:
            u.text(
                "Shift click: before it  ·  Esc: leave everything as it is",
                (t.right + 16, r.y + 34),
                u.fonts.small,
                ui.DIM,
            )
        x = r.right - 24
        b = pygame.Rect(x - 80, r.y + 20, 80, 34)
        u.button(b, "Close", self.close)
        if not self.choosing:
            b = pygame.Rect(b.left - 118, b.y, 108, 34)
            u.button(b, "New level", self.new, strong=True, tip=panels.tip(ed, "New level"))
        field = pygame.Rect(b.left - 270, b.y, 260, 34)
        if field.left > t.right + 20:
            hint = "Find a level by name, place, story"
            u.field(field, "browser", self.query, self._search, hint=hint, live=True)
        area = pygame.Rect(r.x + 8, r.y + 70, r.w - 16, r.h - 82)
        cols = self.cols()
        sections = self.sections()
        content = sum(44 + (len(rows) + cols - 1) // cols * (CARD[1] + GAP) for _t, rows in sections) + 10
        y = area.y - ed.scroll_area("browser", area, content)
        if not sections:
            u.text("No level like that", (area.x + 16, area.y + 16), u.fonts.ui, ui.DIM)
        for title, rows in sections:
            u.text(title, (area.x + 16, y + 6), u.fonts.bold, ui.DIM)
            y += 34
            for i, row in enumerate(rows):
                card = pygame.Rect(area.x + 16 + (i % cols) * (CARD[0] + GAP), y + i // cols * (CARD[1] + GAP), *CARD)
                if card.bottom > area.top and card.top < area.bottom:
                    self.card(u, card, *row)
            y += (len(rows) + cols - 1) // cols * (CARD[1] + GAP) + 10
        u.end_scroll()

    def card(self, u, r: pygame.Rect, name: str, title: str, place: str) -> None:
        ed = self.ed
        hover = u.over(r)
        here = name == ed.doc.name
        moved = self.moving is not None and name == str(self.moving)
        u.panel(r, ui.PANEL_3 if hover else ui.PANEL_2, 8, ui.ACCENT if here or moved else ui.BORDER)
        img = self.picture(name)
        u.surf.blit(img, (r.x + 4, r.y + 4))
        text = (
            u.text(place, (r.x + 10, r.bottom - 26), u.fonts.small, ui.DIM) if place else pygame.Rect(r.x + 4, 0, 0, 0)
        )
        u.text(title, (text.right + 6, r.bottom - 26), u.fonts.small, ui.TEXT, width=r.right - text.right - 28)
        opened = ed.levels.get(name)
        if opened is not None:
            color = ui.WARN if opened.unsaved else ui.ERR if opened.checks.errors else ui.OK
            pygame.draw.circle(u.surf, color, (r.right - 12, r.bottom - 18), 4)
        elif name in self.left:
            pygame.draw.circle(u.surf, ui.WARN, (r.right - 12, r.bottom - 18), 4)
        tip = "Not saved yet" if opened is not None and opened.unsaved else ""
        if opened is None and name in self.left:
            tip = "Work on it was not saved the last time: open it to bring it back"
        if not tip and u.fonts.small.size(title)[0] > r.right - text.right - 28:
            tip = title
        u.hit(r, lambda: self.pick(name), tip)
        if hover and not self.choosing and self.moving is None:
            b = pygame.Rect(r.right - 56, r.y + 8, 48, 22)
            u.button(b, "Copy", lambda: self.copy(name), tip="A new draft that starts as this level")
            if place:
                b = pygame.Rect(b.left - 54, r.y + 8, 50, 22)
                u.button(b, "Move", lambda: self.move(name), tip="Give it another place in the campaign")

    def new(self) -> None:
        self.close()
        self.ed.page = NewLevel(self.ed)
