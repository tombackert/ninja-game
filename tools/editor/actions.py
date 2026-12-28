"""What the editor can do with a level: the brush, the selection, objects, marks, undo, checks.

`Actions` is the part of the editor (app.py) behind the keys, the buttons and the
command palette. Each action is one step of the document, and says in the status
line what it did.
"""

from __future__ import annotations

import os

import pygame

from scripts.autotile import variant_at
from scripts.ground import KINDS
from tools.editor import catalog, diff, jobs, mouse, overlays, ui
from tools.editor import selection as sel_
from tools.editor.selection import Clip, Selection
from tools.editor.words import FIELDS

TS = ui.TS
MARK_TIP = "Drag a frame, then type the words"
SHRINE = os.path.join("data", "images", "shrine")


class Actions:
    # --- what is under the mouse ------------------------------------------------------------
    @property
    def over_view(self) -> bool:
        if self.page is not None or self.play is not None:
            return False
        lay = self.layout()
        return lay["view"].collidepoint(self.mouse) and not any(
            lay[k].collidepoint(self.mouse) for k in ("top", "status")
        )

    def mover_at(self, world: tuple) -> dict | None:
        """The platform or saw whose start covers world px `world` (a platform's whole width)."""
        x, y = int(world[0] // TS), int(world[1] // TS)
        for dx in range(catalog.PLATFORM_WIDTH_MAX):
            tile = self.doc.at((x - dx, y))
            if tile is not None and tile["type"] in catalog.MOVERS and dx < sel_.footprint(tile)[0]:
                return tile
        return None

    def hovered_mover(self) -> dict | None:
        """The platform or saw the keys act on: under the mouse, else the one selected."""
        if self.route.active:
            return None
        if self.over_view and (tile := self.mover_at(self.world_at(self.mouse))) is not None:
            return tile
        one = self.one_selected()
        tile = self.doc.at(one[1]) if one is not None and one[0] == "tile" else None
        return tile if tile is not None and tile["type"] in catalog.MOVERS else None

    def offgrid_rect(self, tile: dict) -> pygame.Rect | None:
        if tile["type"] == "spawners":
            img, off = self.pics.sprites[tile["variant"] if tile["variant"] < len(self.pics.sprites) else 1]
            return pygame.Rect(int(tile["pos"][0]) + off[0], int(tile["pos"][1]) + off[1], *img.get_size())
        return self.level.tiles.offgrid_rect(tile)

    def offgrid_at(self, world: tuple) -> int | None:
        """The place in Document.offgrid of the topmost object between the tiles there."""
        for i in range(len(self.doc.offgrid) - 1, -1, -1):
            r = self.offgrid_rect(self.doc.offgrid[i])
            if r is not None and r.collidepoint(world):
                return i
        return None

    def thing_at(self, cell: tuple, world: tuple) -> Selection:
        """What a click there takes: an object, a mark by its frame, a tile, a mark, water."""
        doc = self.doc
        i = self.offgrid_at(world)
        if i is not None:
            return Selection(offgrid={i})
        mover = self.mover_at(world)
        if mover is not None:
            return Selection(tiles={(mover["pos"][0], mover["pos"][1])})
        tile = doc.at(cell)
        if tile is None and (up := doc.at((cell[0], cell[1] - 1))) is not None and up["type"] in sel_.TALL:
            return Selection(tiles={(cell[0], cell[1] - 1)})
        if tile is not None and tile["type"] not in KINDS:
            return Selection(tiles={cell})
        mark = self.mark_at(cell, world) if self.prefs["marks"] else None
        if tile is not None and (mark is None or not mark[2]):
            return Selection(tiles={cell})
        if mark is not None:
            return Selection(marks={(mark[0], mark[1])})
        return Selection(water={cell}) if cell in doc.water else Selection()

    def mark_at(self, cell: tuple, world: tuple, only: str = "") -> tuple | None:
        """(kind, place, on its frame) of the smallest mark there, or of the `only` kind."""
        found = []
        near, sign = 5 / self.zoom, overlays.SIGN / self.zoom
        for kind in (only,) if only else overlays.MARK_COLORS:
            for i, row in enumerate(sel_.rows_of(self.doc, kind)):
                x0, y0, x1, y1 = sel_.box_of(kind, row)
                if kind in overlays.QUIET and (kind, i) not in self.sel.marks:  # it is taken by its sign
                    if 0 <= world[0] - x0 * TS <= sign and 0 <= world[1] - y0 * TS <= sign:
                        found.append((False, 0, kind, i))
                    continue
                if x0 <= cell[0] <= x1 and y0 <= cell[1] <= y1:
                    edges = (world[0] - x0 * TS, (x1 + 1) * TS - world[0], world[1] - y0 * TS, (y1 + 1) * TS - world[1])
                    on_frame = min(edges) <= near
                    if kind == "parts" and not on_frame:
                        continue  # (parts cover the level: they are taken by their frame only)
                    found.append((not on_frame, (x1 - x0 + 1) * (y1 - y0 + 1), kind, i))
        if not found:
            return None
        inside, _area, kind, i = min(found)
        return kind, i, not inside

    def one_selected(self) -> tuple | None:
        """("tile", cell), ("offgrid", i) or ("mark", (kind, i)) if just that is selected."""
        sel = self.sel
        if len(sel.tiles) + len(sel.offgrid) + len(sel.marks) != 1 or sel.water - sel.tiles:
            return None
        if sel.tiles:
            return "tile", next(iter(sel.tiles))
        if sel.offgrid:
            return "offgrid", next(iter(sel.offgrid))
        return "mark", next(iter(sel.marks))

    def one_name(self) -> str:
        one = self.one_selected()
        if one is None:
            return "the selection"
        kind, where = one
        if kind == "tile":
            return catalog.name_of(self.doc.at(where) or {"type": "tile"})
        if kind == "offgrid":
            return catalog.name_of(self.doc.offgrid[where])
        return {"boss": "the boss hall", "scenery": "scenery"}.get(where[0], where[0].rstrip("s"))

    def selection_text(self) -> str:
        """ "12 tiles, 2 hints, 1 stop"."""
        sel = self.sel
        ground = sum(1 for c in sel.tiles if (self.doc.at(c) or {}).get("type") in KINDS)
        counts = [(ground, "tile"), (len(sel.tiles) - ground + len(sel.offgrid), "object"), (len(sel.water), "water")]
        names = {"route": "stop", "scenery": "scenery", "boss": "boss"}
        for kind in sel_.MARKS:
            counts.append((sum(1 for k, _i in sel.marks if k == kind), names.get(kind, kind.rstrip("s"))))
        plural = {"tile", "object", "stop", "hint", "note", "part", "obstacle"}
        return ", ".join(f"{n} {word}{'s' if n != 1 and word in plural else ''}" for n, word in counts if n)

    # --- the brush ----------------------------------------------------------------------------
    def ground_kind(self) -> str:
        """The ground most of this level is made of."""
        counts: dict = {}
        for tile in self.doc.tiles.values():
            if tile["type"] in KINDS:
                counts[tile["type"]] = counts.get(tile["type"], 0) + 1
        return max(counts, key=lambda k: counts[k]) if counts else "grass"

    def select_tile(self, group: str, variant: int) -> None:
        """Take a tile of the palette as the brush."""
        self.group, self.variant = group, variant
        self.floating = self.element = None
        if self.tool.name not in ("brush", "rect", "fill"):
            self.tool = self.tools["brush"]

    def pick_tile(self, cell: tuple, world: tuple) -> bool:
        """The brush becomes what is under the mouse."""
        i = self.offgrid_at(world)
        tile = self.doc.offgrid[i] if i is not None else self.mover_at(world) or self.doc.at(cell)
        if tile is None:
            if cell not in self.doc.water:
                return False
            tile = {"type": catalog.WATER, "variant": self.doc.water[cell]}
        self.group = tile["type"]
        self.variant = 0 if tile["type"] in KINDS else tile.get("variant", 0)
        self.flash(f"Brush: {catalog.name_of(tile)}")
        return True

    def brush_cells(self, cell: tuple) -> list:
        """Tiles under the brush: the one under the mouse, or the square around it."""
        single = self.group in catalog.MOVERS or (self.group == catalog.SPAWNER and self.variant == 0)
        if not self.square or single or self.tool.name not in ("brush", "select"):
            return [tuple(cell)]
        r = range(-(self.size // 2), self.size - self.size // 2)
        return [(cell[0] + x, cell[1] + y) for x in r for y in r]

    def resize_brush(self, delta: int) -> None:
        self.square = True
        self.size = max(1, min(25, self.size + delta))

    def toggle_snap(self) -> None:
        self.snap = not self.snap
        self.flash("Snap to grid on" if self.snap else "Snap to grid off: free placement")

    def toggle_square(self) -> None:
        self.square = not self.square

    def step_variant(self, step: int) -> None:
        """Shift Wheel: the next variant; for ground, which has none, the size of the brush."""
        if self.group in KINDS:
            self.resize_brush(-step)
            return
        self.variant = (self.variant + step) % len(self.assets[self.group])

    def use_tool(self, name: str) -> None:
        self.settle()
        self.tool = self.tools[name]
        if name == "mark":
            self.tool.kind = "hints"  # (write_mark asks it for a note or a part)

    def fit_edges(self) -> None:
        """Every ground tile gets the edge its neighbours ask for (they do while you paint)."""
        doc = self.doc
        kinds = {(int(t["pos"][0]), int(t["pos"][1])): t["type"] for t in doc.tiles.values() if t["type"] in KINDS}
        with doc.step("Auto-tile"):
            for (x, y), kind in kinds.items():
                tile = doc.at((x, y))
                doc.put((x, y), {**tile, "type": kind, "variant": variant_at(kinds, x, y)})
        changed = bool(doc.done) and doc.done[-1].label == "Auto-tile"
        self.flash("Edges auto-tiled" if changed else "Auto-tile: nothing to change", ui.TEXT if changed else ui.DIM)

    # --- the selection ---------------------------------------------------------------------------
    def choose(self, sel: Selection) -> None:
        """Select something and show its settings."""
        self.sel = sel
        if sel:
            self.panel_tab = "properties"

    def select_all(self) -> None:
        self.use_tool("select")
        self.sel = sel_.everything(self.doc)
        self.flash(self.selection_text())

    def copy(self, cut: bool = False) -> None:
        if not self.sel:
            self.flash("Nothing is selected", ui.DIM)
            return
        chosen = self.sel if cut else sel_.for_copy(self.sel)
        self.clipboard = sel_.take(self.doc, chosen)
        self.flash(("Cut " if cut else "Copied ") + self.selection_text())
        if cut:
            with self.doc.step("Cut"):
                sel_.remove(self.doc, self.sel)
            self.sel = Selection()

    def paste(self) -> None:
        if self.clipboard is None:
            self.flash("Nothing was copied yet", ui.DIM)
            return
        self.hold(self.clipboard, "Paste")

    def duplicate(self) -> None:
        if self.sel:
            self.hold(sel_.take(self.doc, sel_.for_copy(self.sel)), "Duplicate")

    def hold(self, clip: Clip, what: str, stays: bool = False) -> None:
        """A piece at the mouse, to be put down with a click."""
        self.settle()
        self.floating = mouse.Float(self, clip, stays, what)
        self.flash("Click to place it. X and Y mirror it, Esc puts it away")

    def hold_element(self, name: str, **values) -> None:
        """An element at the mouse, made with these numbers."""
        from tools.worlds.elements import ELEMENTS

        el = ELEMENTS[name]
        kept = self.element[1] if self.element is not None and self.element[0] == name else {}
        values = {**el.defaults(), **kept, **values}
        clip = sel_.element_clip(el, values, self.ground_kind_for_element(), self.doc.map_id)
        self.hold(clip, f"Place {name.lower()}", stays=True)
        self.element = (name, values)
        self.panel_tab = "properties"

    def ground_kind_for_element(self) -> str:
        return self.group if self.group in KINDS else self.ground_kind()

    def delete(self) -> None:
        if not self.sel:
            self.flash("Nothing is selected", ui.DIM)
            return
        text = self.selection_text()
        with self.doc.step("Delete"):
            sel_.remove(self.doc, self.sel)
        self.sel = Selection()
        self.flash(f"Deleted {text}")

    def nudge(self, dx: int, dy: int) -> None:
        if self.sel:
            with self.doc.step("Move the selection", merge="nudge"):
                self.sel = sel_.move(self.doc, self.sel, dx, dy)

    def flip(self, axis: str) -> None:
        """Mirror what hangs at the mouse, else the selection where it is."""
        if self.floating is not None:
            self.floating.flip(axis)
            return
        if not self.sel:
            self.flash("Nothing to mirror: select something first", ui.DIM)
            return
        doc, box = self.doc, self.sel.bounds(self.doc)
        assert box is not None
        clip = sel_.flip(sel_.take(doc, self.sel), axis)
        with doc.step("Mirror"):
            sel_.remove(doc, self.sel)
            self.sel = sel_.drop(doc, clip, (box[0], box[1]))

    def deselect(self) -> None:
        self.sel = Selection()

    def save_stamp(self, name: str) -> None:
        if not self.sel or not name.strip():
            return
        clip = sel_.take(self.doc, sel_.for_copy(self.sel), name.strip())

        def keep():
            path = clip.save(name)
            self._stamps = None
            self.flash(f"Stamp kept in {path}", ui.OK)

        old = sel_.slug(name)
        if old in sel_.stamps():
            self.ask("Replace the stamp?", f"There is a stamp {old!r} already.", [("Replace it", keep)])
        else:
            keep()

    # --- moving elements and other objects ----------------------------------------------------------
    def edit_mover(self, tile: dict, **fields) -> None:
        """Change a platform's or saw's fields as one step (more of the same join it)."""
        cell = (tile["pos"][0], tile["pos"][1])
        with self.doc.step("Change the " + catalog.GROUP_NAMES[tile["type"]].lower(), merge=f"{cell} {sorted(fields)}"):
            self.doc.change(cell, **fields)
        self.flash(catalog.mover_text(self.doc.at(cell)))

    def nudge_path(self, tile: dict, ddx: int, ddy: int) -> None:
        dx, dy = catalog.path_of(tile)
        limit = catalog.PATH_MAX
        self.edit_mover(tile, dx=max(-limit, min(limit, dx + ddx)), dy=max(-limit, min(limit, dy + ddy)))

    def resize_platform(self, tile: dict, delta: int) -> None:
        if tile["type"] != catalog.MOVING_PLATFORM:
            self.flash("Only platforms have a width", ui.DIM)
            return
        w = catalog.element(tile).width_tiles
        self.edit_mover(tile, width=max(1, min(catalog.PLATFORM_WIDTH_MAX, w + delta)))

    def change_period(self, tile: dict, steps: int) -> None:
        lo, hi = catalog.PERIOD_RANGE
        period = max(lo, min(hi, catalog.element(tile).period + steps * catalog.PERIOD_STEP))
        self.edit_mover(tile, period=period)

    def set_prop(self, prop: catalog.Prop, value) -> None:
        """Set a property of every selected object that has it."""
        doc = self.doc
        with doc.step(f"Change {prop.label.lower()}", merge=f"prop {prop.name}"):
            for cell in sorted(self.sel.tiles):
                tile = doc.at(cell)
                if tile is None or prop not in catalog.props_of(tile):
                    continue
                if prop.name == "variant" and mouse.unsafe(self, cell, tile["type"], value):
                    continue
                doc.change(cell, {prop.name: prop.default(tile)}, **{prop.name: value})

    def edit_mark(self, kind: str, i: int, **fields) -> None:
        rows = sel_.rows_of(self.doc, kind)
        if i >= len(rows):
            return  # (it went while its words were typed)
        if kind == "scenery":
            rows[i] = [fields.get("sprite", rows[i][0]), *rows[i][1:]]
        else:
            rows[i] = {**rows[i], **fields}
        with self.doc.step(f"Change {self.one_name()}", merge=f"mark {kind} {i} {sorted(fields)}"):
            sel_.set_rows(self.doc, kind, rows)

    def write_mark(self, kind: str) -> None:
        """A new hint, note or part: over the selection, else the tool that draws its frame."""
        box = self.sel.bounds(self.doc) if self.sel and self.one_selected() is None else None
        self.prefs["marks"] = True
        if box is not None:
            self.new_mark(kind, box)
            self.flash(f"A new {kind.rstrip('s')} over the selection: write its words on the right")
            return
        self.use_tool("mark")
        self.tools["mark"].kind = kind
        self.flash({"hints": MARK_TIP + "; or click a hint that is there"}.get(kind, MARK_TIP))

    def new_mark(self, kind: str, box: tuple) -> None:
        """Put a hint, note or part there, and type its words."""
        name = self.new_hint_name()
        row = {sel_.BOX_KEY[kind]: list(box), FIELDS[kind]: name if kind == "hints" else ""}
        rows = sel_.rows_of(self.doc, kind)
        with self.doc.step(f"Add a {kind.rstrip('s')}"):
            sel_.set_rows(self.doc, kind, [*rows, row])
            if kind == "hints":
                self._keep(name, "")
        self.write_on(kind, len(rows))

    def add_scenery(self) -> None:
        """A gate, over the selection or in the middle of the view; the panel changes it."""
        doc = self.doc
        box = self.sel.bounds(doc) if self.sel else None
        x, y = box[:2] if box is not None else self.tile_at(self.layout()["view"].center)
        rows = sel_.rows_of(doc, "scenery")
        with doc.step("Add scenery"):
            sel_.set_rows(doc, "scenery", [*rows, ["torii/48x46", x, self.floor_under(x, y)]])
        self.use_tool("select")
        self.prefs["marks"] = True
        self.choose(Selection(marks={("scenery", len(rows))}))

    def floor_under(self, x: int, y: int) -> int:
        """The row of the first ground at or under a tile."""
        for down in range(40):
            tile = self.doc.at((x, y + down))
            if tile is not None and tile["type"] in KINDS:
                return y + down
        return y + 1

    # --- undo -------------------------------------------------------------------------------------------
    def undo(self, redo: bool = False) -> None:
        self.cancel_stroke()
        label = self.doc.redo() if redo else self.doc.undo()
        if label is None:
            self.flash("Nothing to redo" if redo else "Nothing to undo", ui.DIM)
            return
        self.route.trail = self.route.failed_at = None
        self.flash(("Redone: " if redo else "Undone: ") + label)

    def settle(self) -> None:
        """Finish what is going on with the mouse and the keys before something else begins."""
        self.ui.blur()
        self.cancel_stroke()
        self.floating = None
        self.element = None
        self.panning_from = None
        self.keys_held.clear()

    def cancel_stroke(self) -> bool:
        """Stop what the mouse is doing and take it back."""
        busy, self.busy = self.busy, None
        if busy is not None and busy.cancel():
            return True
        if self.route.drag_start is not None:
            self.route.drag_start = None
            return True
        return False

    # --- elements, stamps, scenery to pick from ---------------------------------------------
    def element_clip(self, name: str, kind: str) -> Clip:
        """An element at its default size, for its card."""
        from tools.worlds.elements import ELEMENTS

        key = (name, kind)
        if key not in self._clips:
            self._clips[key] = sel_.element_clip(ELEMENTS[name], None, kind, self.doc.map_id)
        return self._clips[key]

    def set_ground(self, kind: str) -> None:
        """What the element at the mouse is made of."""
        self.group, self.variant = kind, 0
        if self.element is not None:
            self.hold_element(self.element[0])

    def stamp_clips(self) -> dict:
        """The stamps by name; read again when one is added or thrown away."""
        if self._stamps is None:
            self._stamps = {}
            for name, path in sel_.stamps().items():
                try:
                    self._stamps[name] = sel_.load_stamp(path)
                except (OSError, ValueError, KeyError) as e:  # half merged, written by hand
                    self.flash(f"The stamp cannot be read: {e}", ui.ERR)
        return self._stamps

    def drop_stamp(self, name: str) -> None:
        def gone():
            os.remove(sel_.stamps()[name])
            self._stamps = None
            self.flash(f"The stamp {name!r} is gone")

        self.ask("Throw the stamp away?", f"{name}: git still has it if it was committed.", [("Throw away", gone)])

    @staticmethod
    def scenery_choices() -> list:
        """The pictures scenery can show: (name in the map, label)."""
        out = []
        for folder in sorted(os.listdir(SHRINE)):
            for file in sorted(os.listdir(os.path.join(SHRINE, folder))):
                name = f"{folder}/{os.path.splitext(file)[0]}"
                out.append((name, name))
        return out

    def level_facts(self) -> str:
        """Size and content of the level in words, counted once for each state of it."""
        doc = self.doc
        if self.level.facts[0] == doc.version:
            return self.level.facts[1]
        b = ui.map_bounds(doc.map)
        counts: dict = {}
        for tile in [*doc.tiles.values(), *doc.offgrid]:
            if tile["type"] not in KINDS:
                name = catalog.count_name(tile)
                counts[name] = counts.get(name, 0) + 1
        size = f"{b.w // TS} × {b.h // TS} tiles" if b is not None else "Nothing yet"
        rows = [f"{n} {name}{'s' if n != 1 else ''}" for name, n in sorted(counts.items(), key=lambda kv: -kv[1])]
        if doc.water:
            rows.append(f"{len(doc.water)} tiles of water")
        self.level.facts = (doc.version, ", ".join([size, *rows]) + ".")
        return self.level.facts[1]

    # --- checks, plans, "ready" ---------------------------------------------------------------------------
    def take_back(self) -> None:
        """Make the change under the mouse what the last commit had there."""
        if not self.show_changes:
            self.toggle_changes()
        changes = self.level.changes
        changes.update()
        piece = changes.diff.piece(self.tile_at(self.mouse)) if self.over_view else set()
        if changes.old is None or not piece:
            if changes.diff:
                self.flash("Point at a change to take it back")
            return
        diff.put_back(self.doc, changes.old, piece)
        changes.update()
        self.flash(f"As in the last commit again: {len(piece)} {'tile' if len(piece) == 1 else 'tiles'}")

    def make_ready(self) -> None:
        """All a changed level needs before a commit (tools/editor/jobs.py), in the background."""
        if self.job is not None:
            return
        if self.route.planning:
            self.route.stop()
        if not self.doc.get("route"):
            self.route.draft()
            if not self.doc.get("route"):
                self.flash(self.route.status, ui.WARN)
                return
        if self.save(plan=False):
            self.job = jobs.Job("Make ready", "ready", self.doc.name)
            self.job_level = self.level

    def poll_jobs(self) -> None:
        for level in self.levels.values():
            if level.route.poll():
                level.checks.load_plan()
                good = level.route.failed_at is None and level.route.trail is not None
                self.flash(level.route.status, ui.OK if good else ui.WARN)
        job = self.job
        if job is not None and not job.running:
            self.job = None
            self.job_level.checks.load_plan()
            self.flash(job.outcome, ui.OK if job.ok else ui.WARN)

    def show_finding(self, found) -> None:
        self.level.hot = found
        if found.at is not None:
            self.go_to(found.at)
        self.flash(found.text, ui.ERR if found.severity == "error" else ui.WARN)

    def ask_waiver(self, rule: str) -> None:
        """Ask for the reason in the panel."""
        self.waiving = "" if self.waiving == rule else rule

    def waive(self, rule: str, why: str) -> None:
        """The level breaks a rule on purpose: the map says why."""
        rows = [row for row in self.doc.get("waivers", []) if row["rule"] != rule]
        if why.strip():
            rows.append({"rule": rule, "why": why.strip()})
        self.waiving = ""
        with self.doc.step("Allow it here" if why.strip() else "Check it again"):
            self.doc.set("waivers", rows)
