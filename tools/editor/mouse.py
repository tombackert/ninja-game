"""What the mouse does in the level: one class per tool.

The left button belongs to the tool, the right one always takes away, the middle
one (or Space) moves the view. A tool gets the tile under the mouse and its world
px; what it changes, it changes as one step (tools/editor/document.py), so one
drag is one undo.

    press -> drag ... -> release     or cancel (Esc)

`Float` is not in the tool row: it is a piece that hangs at the mouse until a
click puts it down, after paste, for an element, for a stamp.
"""

from __future__ import annotations

import pygame

from scripts.ground import KINDS
from scripts.safe_start import SAFE_RADIUS, beside
from scripts.tilemap import PHYSICS_TILES
from tools.editor import catalog, overlays, ui
from tools.editor import selection as sel_
from tools.editor.selection import Clip, Selection
from tools.editor.words import FIELDS

TS = ui.TS
FILL_LIMIT = 6000  # tiles a fill may touch
BOX_LIMIT = 20_000  # tiles of a box: as many as the largest levels have
FILL_EDGE = 3  # tiles around the map a fill may go: beyond it the place is open to the sky
SLACK = 4  # screen px the mouse may move before a press is a drag


def line_tiles(a: tuple, b: tuple) -> list:
    """Tiles on the line from a to b (both in), so a fast stroke leaves no gaps."""
    (x0, y0), (x1, y1) = a, b
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err, out = dx + dy, []
    while True:
        out.append((x0, y0))
        if (x0, y0) == (x1, y1):
            return out
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy


class Tool:
    name = ""
    label = ""
    tip = ""
    icon = staticmethod(ui.icon_brush)

    def __init__(self, ed):
        self.ed = ed

    def press(self, cell: tuple, world: tuple) -> None:
        pass

    def drag(self, cell: tuple, world: tuple) -> None:
        pass

    def release(self, cell: tuple, world: tuple) -> None:
        pass

    def cancel(self) -> bool:
        """Give up what is going on (Esc); False if nothing is."""
        return False

    def draw(self, c: overlays.Canvas, cell: tuple, world: tuple) -> None:
        pass


# --- painting ---------------------------------------------------------------------


def unsafe(ed, cell: tuple, group: str, variant: int) -> bool:
    """True (and says so) if this would put an enemy beside a checkpoint or a flag, or one of
    these beside an enemy: they are safe places (scripts/safe_start.py)."""
    doc = ed.doc
    if group == catalog.SPAWNER and variant != 0:
        bad = any(beside(cell, goal) for goal in goals_of(doc))
    elif group in (catalog.CHECKPOINT, catalog.FLAG):
        goal = (cell[0], cell[1] + (group == catalog.CHECKPOINT))
        bad = any(beside(at, goal) for at, v in spawners_of(doc) if v != 0)
    else:
        return False
    if bad:
        ed.flash(f"No enemy within {SAFE_RADIUS} tiles of a checkpoint or flag", ui.ERR)
    return bad


def goals_of(doc) -> list:
    """The tiles of the banners and flags (a banner stands on its lower one)."""
    kinds = (catalog.CHECKPOINT, catalog.FLAG)
    out = [(x, y + (t["type"] == catalog.CHECKPOINT)) for (x, y), t in doc.objects(*kinds)]
    for t in doc.offgrid:
        if t["type"] in kinds:
            out.append((int(t["pos"][0] // TS), int(t["pos"][1] // TS) + (t["type"] == catalog.CHECKPOINT)))
    return out


def spawners_of(doc) -> list:
    """(tile, variant) of every spawner, on the grid and off it."""
    out = [(cell, t.get("variant", 0)) for cell, t in doc.objects(catalog.SPAWNER)]
    out += [
        ((int(t["pos"][0] // TS), int(t["pos"][1] // TS)), t.get("variant", 0))
        for t in doc.offgrid
        if t["type"] == catalog.SPAWNER
    ]
    return out


def paint(ed, cell: tuple) -> bool:
    """The brush's tile at `cell` (in a step)."""
    group, variant, doc = ed.group, ed.variant, ed.doc
    if group == catalog.WATER:
        return doc.pour(cell, variant)
    old = doc.at(cell)
    if old is not None and old["type"] == group and (group in KINDS or old.get("variant", 0) == variant):
        return False
    if unsafe(ed, cell, group, variant):
        return False
    if group == catalog.SPAWNER and variant == 0:  # there is one start: it moves
        for at, t in list(doc.objects(catalog.SPAWNER)):
            if t.get("variant", 0) == 0:
                doc.put(at, None)
        if any(t["type"] == catalog.SPAWNER and t.get("variant", 0) == 0 for t in doc.offgrid):
            rest = [t for t in doc.offgrid if t["type"] != catalog.SPAWNER or t.get("variant", 0) != 0]
            doc.set("offgrid", rest)
    return doc.put(cell, {"type": group, "variant": variant})


def place_free(ed, world: tuple) -> None:
    """The brush's tile between the tiles, where the mouse is."""
    if ed.group in catalog.GRID_ONLY or (ed.group == catalog.SPAWNER and ed.variant == 0):
        paint(ed, (int(world[0] // TS), int(world[1] // TS)))
        return
    if unsafe(ed, (int(world[0] // TS), int(world[1] // TS)), ed.group, ed.variant):
        return
    tile = {"type": ed.group, "variant": ed.variant, "pos": [round(world[0]), round(world[1])]}
    ed.doc.set("offgrid", [*ed.doc.offgrid, tile])


def erase(ed, cell: tuple, world: tuple | None = None) -> None:
    """Take away what is at `cell` (in a step): with the water brush the water, else the tile, a
    platform whose body is there, or an object between the tiles: the one under `world`, without
    it those that start in the tile."""
    doc = ed.doc
    if ed.group == catalog.WATER and ed.tool.name in ("brush", "rect", "fill"):
        doc.pour(cell, None)
        return
    doc.put(cell, None)
    mover = ed.mover_at(((cell[0] + 0.5) * TS, (cell[1] + 0.5) * TS))
    if mover is not None:
        doc.put(tuple(mover["pos"]), None)
    if world is not None:
        gone = {ed.offgrid_at(world)}
    else:
        gone = sel_.in_box(doc, (*cell, *cell), marks=False).offgrid
    if gone - {None}:
        doc.set("offgrid", [t for k, t in enumerate(doc.offgrid) if k not in gone])


class Eraser(Tool):
    """The right button, whatever the tool."""

    name = "eraser"
    label = "Erase"

    def __init__(self, ed):
        super().__init__(ed)
        self.last: tuple | None = None
        self.box: tuple | None = None

    def press(self, cell, world):
        self.ed.doc.begin("Erase")
        self.last = cell
        if self.ed.tool.name == "mark":
            near = self.ed.mark_at(cell, world)
            if near is not None and near[0] in FIELDS:
                sel_.remove(self.ed.doc, Selection(marks={near[:2]}))
                self.ed.sel = Selection()
            return
        if self.ed.tool.name == "rect":
            self.box = cell
            return
        for c in self.ed.brush_cells(cell):
            erase(self.ed, c, world if c == cell else None)

    def drag(self, cell, world):
        if self.last is None or self.box is not None or self.ed.tool.name == "mark":
            return
        for at in line_tiles(self.last, cell):
            for c in self.ed.brush_cells(at):
                erase(self.ed, c, world if c == cell else None)
        self.last = cell

    def release(self, cell, world):
        if self.box is not None:
            found = sel_.in_box(self.ed.doc, span(self.box, cell), marks=False)
            water = self.ed.group == catalog.WATER
            gone = Selection(water=found.water) if water else Selection(found.tiles, offgrid=found.offgrid)
            sel_.remove(self.ed.doc, gone)
        self.last = self.box = None
        self.ed.doc.commit()

    def cancel(self):
        if self.last is None:
            return False
        self.last = self.box = None
        self.ed.doc.cancel()
        return True

    def draw(self, c, cell, world):
        if self.box is not None:
            x0, y0, x1, y1 = span(self.box, cell)
            c.tint(c.box(x0, y0, x1, y1), ui.ERR, 60)
            c.frame(c.box(x0, y0, x1, y1), ui.ERR)


def span(a: tuple, b: tuple) -> tuple:
    return min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])


def box_cells(a: tuple, b: tuple, hollow: bool = False) -> list:
    x0, y0, x1, y1 = span(a, b)
    return [
        (x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1) if not hollow or x in (x0, x1) or y in (y0, y1)
    ]


class Brush(Tool):
    name = "brush"
    label = "Brush"
    tip = "Paint tiles; Shift click draws a straight line from the last one"
    icon = staticmethod(ui.icon_brush)

    def __init__(self, ed):
        super().__init__(ed)
        self.last: tuple | None = None  # tile of the running stroke
        self.before: tuple | None = None  # the end of the last stroke

    def press(self, cell, world):
        ed = self.ed
        ed.doc.begin(f"Paint {catalog.GROUP_NAMES.get(ed.group, ed.group).lower()}")
        self.last = cell
        if not ed.snap:
            place_free(ed, world)
            return
        cells = [cell]
        if pygame.key.get_mods() & pygame.KMOD_SHIFT and self.before is not None:
            cells = line_tiles(self.before, cell)
        for at in cells:
            self._dab(at)

    def _dab(self, cell):
        for c in self.ed.brush_cells(cell):
            paint(self.ed, c)

    def drag(self, cell, world):
        ed = self.ed
        single = ed.group in catalog.MOVERS or (ed.group == catalog.SPAWNER and ed.variant == 0)
        if self.last is None or not ed.snap or single:
            return
        if cell != self.last:
            for at in line_tiles(self.last, cell):
                self._dab(at)
            self.last = cell

    def release(self, cell, world):
        if self.last is not None:
            self.before, self.last = self.last, None
            self.ed.doc.commit()

    def cancel(self):
        if self.last is None:
            return False
        self.last = None
        self.ed.doc.cancel()
        return True

    def draw(self, c, cell, world):
        ed = self.ed
        if self.last is not None:
            return
        pics = ed.pics
        if ed.group in (catalog.SPAWNER, catalog.CHECKPOINT, catalog.FLAG):
            overlays.safe_places(c, ed.doc)
        if ed.group in catalog.MOVERS and ed.mover_at(((cell[0] + 0.5) * TS, (cell[1] + 0.5) * TS)) is None:
            probe = {"type": ed.group, "variant": ed.variant, "pos": [cell[0], cell[1]]}
            overlays.mover(c, pics, probe, True, None, alpha=170)
            return
        shift = pygame.key.get_mods() & pygame.KMOD_SHIFT
        cells = line_tiles(self.before, cell) if shift and self.before is not None and ed.snap else [cell]
        cells = sorted({b for at in cells for b in ed.brush_cells(at)})
        overlays.brush(
            c, pics, ed.group, ed.variant, cells, None if ed.snap or ed.group in catalog.GRID_ONLY else world
        )


class Rect(Tool):
    name = "rect"
    label = "Box"
    tip = "Drag a box of tiles; Shift: only its frame. The right button clears a box"
    icon = staticmethod(ui.icon_rect)

    def __init__(self, ed):
        super().__init__(ed)
        self.start: tuple | None = None

    def press(self, cell, world):
        self.start = cell

    def cells(self, cell) -> list:
        return box_cells(self.start, cell, bool(pygame.key.get_mods() & pygame.KMOD_SHIFT))

    def release(self, cell, world):
        if self.start is None:
            return
        x0, y0, x1, y1 = span(self.start, cell)
        if (x1 - x0 + 1) * (y1 - y0 + 1) > BOX_LIMIT:
            self.start = None
            self.ed.flash(f"A box has at most {BOX_LIMIT:,} tiles: draw a smaller one", ui.WARN)
            return
        cells = self.cells(cell)
        self.start = None
        with self.ed.doc.step(f"Box of {catalog.GROUP_NAMES.get(self.ed.group, self.ed.group).lower()}"):
            for c in cells:
                paint(self.ed, c)

    def cancel(self):
        going, self.start = self.start is not None, None
        return going

    def draw(self, c, cell, world):
        ed = self.ed
        hollow = bool(pygame.key.get_mods() & pygame.KMOD_SHIFT)
        overlays.brush_box(c, ed.pics, ed.group, ed.variant, span(self.start or cell, cell), hollow)
        if self.start is not None:
            x0, y0, x1, y1 = span(self.start, cell)
            r = c.box(x0, y0, x1, y1)
            c.label(f"{x1 - x0 + 1} × {y1 - y0 + 1}", (r.right + 6, r.bottom + 4), ui.ACCENT)


class Fill(Tool):
    name = "fill"
    label = "Fill"
    tip = "Fill a closed room, or turn ground into another kind; water fills up to the click"
    icon = staticmethod(ui.icon_fill)

    def press(self, cell, world):
        ed, doc = self.ed, self.ed.doc
        found = self.area(cell)
        if isinstance(found, str):
            ed.flash(found, ui.WARN)
            return
        with doc.step(f"Fill with {catalog.GROUP_NAMES.get(ed.group, ed.group).lower()}"):
            for c in found:
                paint(ed, c)
        ed.flash(f"Filled {len(found)} tiles")

    def area(self, cell) -> set | str:
        """The tiles a click fills, or why it does not."""
        ed, doc = self.ed, self.ed.doc
        here = doc.at(cell)
        ground = here is not None and here["type"] in KINDS
        water = ed.group == catalog.WATER
        if ground and (water or ed.group not in KINDS):
            return "Only another kind of ground can take the place of ground"

        def open_to(c) -> bool:
            t = doc.at(c)
            if ground:
                return t is not None and t["type"] in KINDS
            if water:
                return c[1] >= cell[1] and (t is None or t["type"] not in PHYSICS_TILES)
            return t is None

        b = ui.map_bounds(doc.map)
        if b is None or not open_to(cell):
            return "Something is in the way here"
        x0, y0 = b.left // TS - FILL_EDGE, b.top // TS - FILL_EDGE
        x1, y1 = b.right // TS + FILL_EDGE, b.bottom // TS + FILL_EDGE
        seen, todo = {cell}, [cell]
        while todo:
            x, y = todo.pop()
            for near in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if near in seen or not open_to(near):
                    continue
                if not (x0 <= near[0] <= x1 and y0 <= near[1] <= y1):
                    return "This place is open: close it with a wall first"
                seen.add(near)
                todo.append(near)
            if len(seen) > FILL_LIMIT and not ground:
                return f"This room has more than {FILL_LIMIT} tiles"
        return seen

    def draw(self, c, cell, world):
        overlays.brush(c, self.ed.pics, self.ed.group, self.ed.variant, [cell])


class Pick(Tool):
    name = "pick"
    label = "Pick"
    tip = "Take the tile under the mouse as the brush (Option click with any tool)"
    icon = staticmethod(ui.icon_pick)

    def press(self, cell, world):
        if self.ed.pick_tile(cell, world):
            self.ed.use_tool("brush")

    def draw(self, c, cell, world):
        c.frame(c.box(*cell, *cell), ui.ACCENT, 2)


# --- selecting ------------------------------------------------------------------------


class Select(Tool):
    name = "select"
    label = "Select"
    tip = (
        "Click or drag a frame to select; drag to move, Option drag to copy, double click for the "
        "whole piece, or to change the words of a hint"
    )
    icon = staticmethod(ui.icon_select)

    def __init__(self, ed):
        super().__init__(ed)
        self.mode = ""  # "frame", "move", "copy", "handle"
        self.start: tuple = (0, 0)
        self.from_px: tuple = (0, 0)
        self.shift = False
        self.moved = False
        self.clip: Clip | None = None
        self.origin: tuple = (0, 0)
        self.grip = None  # what the handle does: a function of the tile, its label
        self._clicked: tuple = ((0, 0), 0)

    # what a press takes
    def press(self, cell, world):
        ed = self.ed
        self.start, self.from_px, self.moved = cell, ed.mouse, False
        mods = pygame.key.get_mods()
        self.shift = bool(mods & pygame.KMOD_SHIFT)
        now = pygame.time.get_ticks()
        twice = self._clicked[0] == cell and now - self._clicked[1] < 350
        self._clicked = (cell, now)
        if twice and self.write(ed.one_selected()):
            self.mode = ""
            return
        self.grip = self.handle_at(ed.mouse)
        if self.grip is not None:
            self.mode = "handle"
            ed.doc.begin(self.grip[1])
            return
        if twice and (piece := sel_.joined(ed.doc, cell)):
            ed.choose(piece)
            self.mode = "move"
            return
        found = ed.thing_at(cell, world)
        if self.shift and found:
            ed.sel.toggle(found)
            self.mode = ""
            return
        if found and not ed.sel.holds(found):
            ed.choose(found)
        if found:
            self.mode = "copy" if mods & pygame.KMOD_ALT else "move"
        else:
            self.mode = "frame"

    def write(self, one: tuple | None) -> bool:
        """A double click on a mark: type its words."""
        if one is None or one[0] != "mark" or one[1][0] not in FIELDS:
            return False
        self.ed.write_on(*one[1])
        return True

    def drag(self, cell, world):
        ed = self.ed
        if self.mode == "handle":
            self.grip[0](cell)
            return
        far = max(abs(ed.mouse[0] - self.from_px[0]), abs(ed.mouse[1] - self.from_px[1]))
        if not self.moved and far >= SLACK:
            self.moved = True
            if self.mode in ("move", "copy"):
                chosen = sel_.for_copy(ed.sel) if self.mode == "copy" else ed.sel
                self.clip = sel_.take(ed.doc, chosen)
                box = chosen.bounds(ed.doc)
                self.origin = (box[0], box[1]) if box else cell

    def shift_of(self, cell) -> tuple:
        return cell[0] - self.start[0], cell[1] - self.start[1]

    def release(self, cell, world):
        ed, doc = self.ed, self.ed.doc
        mode, self.mode = self.mode, ""
        clip, self.clip = self.clip, None
        if mode == "handle":
            doc.commit()
        elif mode == "frame":
            if self.moved:
                found = sel_.in_box(doc, span(self.start, cell), marks=ed.prefs["marks"])
                if self.shift:
                    ed.sel.add(found)
                else:
                    ed.choose(found)
                ed.flash(ed.selection_text() or "Nothing in there")
            elif not self.shift:
                ed.sel = Selection()
        elif mode in ("move", "copy") and self.moved and clip is not None:
            if mode == "copy":
                dx, dy = self.shift_of(cell)
                with doc.step("Copy the selection"):
                    ed.sel = sel_.drop(doc, clip, (self.origin[0] + dx, self.origin[1] + dy))
            else:
                self.move_selected(world, cell)

    def move_selected(self, world, cell):
        ed, doc = self.ed, self.ed.doc
        if ed.sel.offgrid and not (ed.sel.tiles or ed.sel.water or ed.sel.marks) and not ed.snap:
            z = ed.zoom
            dx, dy = ((ed.mouse[k] - self.from_px[k]) / z for k in (0, 1))
            rows = [dict(t, pos=list(t["pos"])) for t in doc.offgrid]
            for i in ed.sel.offgrid:
                rows[i]["pos"] = [round(rows[i]["pos"][0] + dx), round(rows[i]["pos"][1] + dy)]
            with doc.step("Move"):
                doc.set("offgrid", rows)
            return
        dx, dy = self.shift_of(cell)
        if dx or dy:
            with doc.step("Move the selection"):
                ed.sel = sel_.move(doc, ed.sel, dx, dy)

    def cancel(self):
        mode, self.mode = self.mode, ""
        self.clip = None
        if mode == "handle":
            self.ed.doc.cancel()
        return bool(mode)

    # handles of the one thing that is selected
    def handles(self, c: overlays.Canvas) -> list:
        """(place, what a drag to a tile does, name of the step, dashed) of each handle."""
        ed, doc = self.ed, self.ed.doc
        out = []
        one = ed.one_selected()
        if one is None:
            return out
        kind, where = one
        if kind == "tile" and (tile := doc.at(where)) is not None and tile["type"] in catalog.MOVERS:
            out.append((overlays.path_end(c, tile), lambda cell: self.path_to(where, cell), "Change the path"))
            if tile["type"] == catalog.MOVING_PLATFORM:
                w = catalog.element(tile).width_tiles
                r = c.box(where[0], where[1], where[0] + w - 1, where[1])
                grip = pygame.Rect(0, 0, 8, 16)
                grip.midleft = (r.right - 2, r.centery)
                out.append((grip, lambda cell: self.width_to(where, cell), "Change the width"))
        elif kind == "mark" and where[0] != "scenery":
            box = sel_.box_of(where[0], sel_.rows_of(doc, where[0])[where[1]])
            for (sx, sy), place in overlays.box_handles(c, box).items():
                out.append(
                    (place, lambda cell, sx=sx, sy=sy: self.box_to(where, sx, sy, cell), f"Resize {ed.one_name()}")
                )
        return out

    def handle_at(self, pos: tuple):
        ed = self.ed
        c = ed.canvas()
        v = ed.layout()["view"]
        at = (pos[0] - v.x, pos[1] - v.y)
        for place, act, label in self.handles(c):
            if place.inflate(8, 8).collidepoint(at):
                return act, label
        return None

    def path_to(self, where, cell):
        limit = catalog.PATH_MAX
        tile = self.ed.doc.at(where)
        if tile is None:
            return
        # the handle hangs at the middle of the element: a platform's path counts from its first tile
        half = (catalog.element(tile).width_tiles - 1) // 2 if tile["type"] == catalog.MOVING_PLATFORM else 0
        dx, dy = cell[0] - where[0] - half, cell[1] - where[1]
        if pygame.key.get_mods() & pygame.KMOD_SHIFT:  # straight only
            dx, dy = (dx, 0) if abs(dx) >= abs(dy) else (0, dy)
        self.ed.doc.change(where, dx=max(-limit, min(limit, dx)), dy=max(-limit, min(limit, dy)))

    def width_to(self, where, cell):
        self.ed.doc.change(where, width=max(1, min(catalog.PLATFORM_WIDTH_MAX, cell[0] - where[0] + 1)))

    def box_to(self, where, sx, sy, cell):
        kind, i = where
        rows = sel_.rows_of(self.ed.doc, kind)
        x0, y0, x1, y1 = sel_.box_of(kind, rows[i])
        if sx < 0:
            x0 = min(cell[0], x1)
        elif sx > 0:
            x1 = max(cell[0], x0)
        if sy < 0:
            y0 = min(cell[1], y1)
        elif sy > 0:
            y1 = max(cell[1], y0)
        rows[i] = sel_.with_box(kind, rows[i], (x0, y0, x1, y1))
        sel_.set_rows(self.ed.doc, kind, rows)

    def draw(self, c, cell, world):
        ed = self.ed
        if self.mode == "frame" and self.moved:
            overlays.marquee(c, self.start, cell)
        elif self.mode in ("move", "copy") and self.moved and self.clip is not None:
            dx, dy = self.shift_of(cell)
            at = (self.origin[0] + dx, self.origin[1] + dy)
            overlays.clip(c, ed.pics, self.clip, at)
            for kind, row in self.clip.marks:
                box = sel_.box_of(kind, sel_.shift_mark(kind, row, *at))
                c.frame(c.box(*box), overlays.MARK_COLORS.get(kind, ui.ACCENT))
            c.label(f"{dx:+d}, {dy:+d}", (c.box(*at, *at).x, c.box(*at, *at).y - 22), ui.ACCENT)
        elif not self.mode:
            found = ed.thing_at(cell, world)
            if found and not ed.sel.holds(found):
                for cc in found.tiles:
                    w, h = sel_.footprint(ed.doc.at(cc))
                    c.frame(c.box(cc[0], cc[1], cc[0] + w - 1, cc[1] + h - 1), ui.ACCENT)
                for i in found.offgrid:
                    r = ed.offgrid_rect(ed.doc.offgrid[i])
                    if r is not None:
                        c.frame(pygame.Rect(*c.at(r.x, r.y), round(r.w * c.zoom), round(r.h * c.zoom)), ui.ACCENT)
        v = ed.layout()["view"]
        mouse = (ed.mouse[0] - v.x, ed.mouse[1] - v.y)
        for place, _act, _label in self.handles(c):
            overlays.handle(c, place, place.inflate(8, 8).collidepoint(mouse))


class Mark(Tool):
    """Writes on the level: a frame for a new hint, or a click on one that is there. Then the
    words are typed. `kind` is also "notes" or "parts" (the buttons of the panel)."""

    name = "mark"
    label = "Hint"
    tip = "Drag a frame where the player reads it and type the words, or click a hint to change it"
    icon = staticmethod(ui.icon_hint)
    SIZE = {"hints": (9, 6), "notes": (2, 2), "parts": (24, 12)}  # of a click without a drag

    def __init__(self, ed):
        super().__init__(ed)
        self.kind = "hints"
        self.start: tuple | None = None

    def there(self, cell, world) -> tuple | None:
        """The mark of this kind under the mouse."""
        near = self.ed.mark_at(cell, world, self.kind)
        return near[:2] if near is not None else None

    def box(self, cell) -> tuple:
        """The frame from the press to `cell`; without a drag one that stands on the ground."""
        if self.start is not None and self.start != cell:
            return span(self.start, cell)
        w, h = self.SIZE[self.kind]
        x, y = cell
        if self.kind == "hints":
            y = self.ed.floor_under(x, y) - h
        return x - w // 2, y, x - w // 2 + w - 1, y + h - 1

    def press(self, cell, world):
        self.start = cell

    def release(self, cell, world):
        if self.start is None:
            return
        there = self.there(cell, world) if cell == self.start else None
        box, self.start = self.box(cell), None
        if there is not None:
            self.ed.write_on(*there)
        else:
            self.ed.new_mark(self.kind, box)

    def cancel(self):
        start, self.start = self.start, None
        return start is not None

    def draw(self, c, cell, world):
        color = overlays.MARK_COLORS[self.kind]
        there = self.there(cell, world) if self.start is None else None
        if there is not None:
            r = c.box(*sel_.box_of(self.kind, sel_.rows_of(self.ed.doc, self.kind)[there[1]]))
            c.frame(r, color, 2)
            c.label("Click: change the words", (r.x, r.y - 22), color)
            return
        x0, y0, x1, y1 = self.box(cell)
        r = c.box(x0, y0, x1, y1)
        c.tint(r, color, 40)
        c.frame(r, color, 1 if self.start is None else 2)
        c.label(f"New {self.kind.rstrip('s')}  {x1 - x0 + 1} × {y1 - y0 + 1}", (r.x, r.y - 22), color)


class Float(Tool):
    """A piece at the mouse: a click puts it down. An element or a stamp stays for the next
    place; something pasted is put down once (Shift: stays, too)."""

    name = "float"
    label = "Place"

    def __init__(self, ed, clip: Clip, stays: bool = False, what: str = "Paste"):
        super().__init__(ed)
        self.clip = clip
        self.stays = stays
        self.what = what

    def place(self, cell) -> tuple:
        w, h = self.clip.size
        return cell[0] - w // 2, cell[1] - h // 2

    def press(self, cell, world):
        ed = self.ed
        with ed.doc.step(self.what):
            new = sel_.drop(ed.doc, self.clip, self.place(cell))
            ed.bring_words()
        ed.sel = new
        if not self.stays and not pygame.key.get_mods() & pygame.KMOD_SHIFT:
            ed.floating = None
            ed.use_tool("select")

    def flip(self, axis: str) -> None:
        self.clip = sel_.flip(self.clip, axis)

    def cancel(self):
        self.ed.floating = None
        return True

    def draw(self, c, cell, world):
        at = self.place(cell)
        overlays.clip(c, self.ed.pics, self.clip, at)
        w, h = self.clip.size
        r = c.box(*at, *at)
        c.label(f"{self.clip.name or 'Piece'}  {w} × {h}", (r.x, r.y - 24), ui.ACCENT)


TOOLS = (Select, Brush, Rect, Fill, Pick, Mark)
