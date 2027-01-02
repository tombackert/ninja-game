"""The editor's route mode: the stops of the level's route, edited and planned in place.

R in the editor switches it on and off. While it is on, tiles stay as they are
and the mouse edits the route instead (tools/worlds/mapfile.py): drag a new stop,
click one to select it, right click deletes it; KEYS has the rest. The planner
works in a process of its own (tools/editor/jobs.py) and keeps what of the last
plan still gets there, so after a small change only the part around it is
searched again.

The planned path is drawn over the map, the stop the planner could not reach in
red. A change of the route takes the shown plan away.
"""

from __future__ import annotations

import json
import os
from typing import Callable

import pygame

from scripts.hazards import MOVING_PLATFORM, MovingPlatform
from scripts.tilemap import PHYSICS_TILES
from tools.editor import jobs
from tools.editor.document import Document
from tools.worlds.mapfile import MapLevel, route_from_json, route_to_json
from tools.worlds.physics import TS, Deck
from tools.worlds.planner import Waypoint

STOP = (40, 120, 255)
GROUND = (20, 160, 60)
GUIDE = (210, 140, 0)
SELECTED = (240, 0, 200)
FAILED = (230, 30, 30)
TRAIL = (255, 90, 0)
TRAIL_EVERY = 3  # frames per point of the drawn path
OUT_DIR = os.path.join("out", "editor", "plan")
# The keys of route mode, as the editor lists them: (keys, what they do)
KEYS = [
    ("Drag", "new stop"),
    ("Click", "select a stop"),
    ("Right click", "delete a stop"),
    ("Q  E", "select previous / next"),
    (",  .", "move it earlier / later"),
    ("F", "stand in it, on / off"),
    ("U", "only a guide, on / off"),
    ("Del", "delete the selected one"),
    ("N", "draft from the banners"),
    ("Shift N", "draft, replace the route"),
    ("L", "route from my best run"),
    ("Shift L", "best run, replace the route"),
    ("P", "save and plan the route"),
]


class RouteLayer:
    """The route of `doc`. `save` writes the map file (the editor's save); planning calls it
    first, so the plan belongs to the map on disk."""

    def __init__(self, doc: Document, save: Callable[[], object]):
        self.doc = doc
        self.map_id = doc.map_id
        self._save = save
        self.active = False
        self._selected: int | None = None
        self.drag_start: tuple | None = None
        self.status = ""
        self.trail: list | None = None
        self.failed_at: int | None = None
        self.job: jobs.Job | None = None
        self._planned: MapLevel | None = None  # the level the job plans
        self._overlay: pygame.Surface | None = None

    def toggle_active(self) -> None:
        """Route mode on or off (the editor's R)."""
        self.active = not self.active
        self.drag_start = None

    # --- the route -----------------------------------------------------------
    @property
    def rows(self) -> list[dict]:
        return self.doc.get("route", [])

    @property
    def route(self) -> list[Waypoint]:
        return route_from_json(self.rows)

    @property
    def selected(self) -> int | None:
        """The stop that is selected, as long as there is one (undo can take it away)."""
        return self._selected if self._selected is not None and self._selected < len(self.rows) else None

    @selected.setter
    def selected(self, i: int | None) -> None:
        self._selected = i

    def _set(self, route: list[Waypoint], label: str, selected: int | None = None) -> None:
        with self.doc.step(label):
            self.doc.set("route", route_to_json(route))
        self.selected = selected if selected is not None and 0 <= selected < len(route) else None
        self.trail = None
        self.failed_at = None

    def hit(self, tile: tuple) -> int | None:
        """The stop whose box holds tile (x, y); the latest of several."""
        x, y = tile
        for i in range(len(self.rows) - 1, -1, -1):
            w = self.rows[i]
            if w["x0"] <= x <= w["x1"] and w["y0"] <= y <= w["y1"]:
                return i
        return None

    def _solid(self, x: int, y: int) -> bool:
        t = self.doc.at((x, y))
        return t is not None and t["type"] in PHYSICS_TILES

    def add(self, a: tuple, b: tuple) -> int:
        """A stop over tiles a..b, after the selected one (else at the end); one to stand in
        when rock lies under its bottom row or a platform comes through. Returns its index."""
        x0, x1 = sorted((a[0], b[0]))
        y0, y1 = sorted((a[1], b[1]))
        ground = any(self._solid(x, y1 + 1) and not self._solid(x, y1) for x in range(x0, x1 + 1))
        decks = [Deck(MovingPlatform(tile, TS)) for _cell, tile in self.doc.objects(MOVING_PLATFORM)]
        ground = ground or Waypoint(x0, y0, x1, y1).on_platform(decks)
        route = self.route
        at = len(route) if self.selected is None else self.selected + 1
        route.insert(at, Waypoint(x0, y0, x1, y1, ground, f"{x0};{y0}"))
        self._set(route, "Add a stop", at)
        return at

    def delete(self, i: int) -> None:
        route = self.route
        del route[i]
        sel = self.selected
        if sel == i:
            sel = min(i, len(route) - 1)
        elif sel is not None and sel > i:
            sel -= 1
        self._set(route, "Delete a stop", sel)

    def toggle(self, field: str) -> None:
        if self.selected is None:
            return
        route = self.route
        w = route[self.selected]
        setattr(w, field, not getattr(w, field))
        self._set(route, "Change a stop", self.selected)

    def rename(self, label: str) -> None:
        if self.selected is not None:
            route = self.route
            route[self.selected].label = label
            self._set(route, "Name a stop", self.selected)

    def move(self, delta: int) -> None:
        """Move the selected stop `delta` places in the order."""
        if self.selected is None:
            return
        route = self.route
        j = self.selected + delta
        if 0 <= j < len(route):
            route[self.selected], route[j] = route[j], route[self.selected]
            self._set(route, "Order the stops", j)

    def select_step(self, delta: int) -> None:
        n = len(self.rows)
        if n == 0:
            return
        if self.selected is None:
            self.selected = 0 if delta > 0 else n - 1
        else:
            self.selected = (self.selected + delta) % n

    def _replace(self, make, force: bool, what: str) -> None:
        if self.rows and not force:
            self.status = f"There is a route already: Shift+{what} replaces it"
            return
        try:
            route = make(self.doc.level())
        except (OSError, ValueError) as e:
            self.status = f"No route: {e}"
            return
        self._set(route, "Draft the route")
        self.status = f"{len(route)} stops"

    def draft(self, force: bool = False) -> None:
        from tools.worlds.draft import draft_route

        self._replace(draft_route, force, "N")

    def from_replay(self, force: bool = False) -> None:
        from tools.worlds.draft import load_replay, replay_route

        self._replace(lambda ml: replay_route(ml, load_replay(self.map_id)), force, "L")

    # --- planning ----------------------------------------------------------------
    @property
    def planning(self) -> bool:
        return self.job is not None

    def plan(self, wait: bool = False) -> bool:
        """Save the map, then plan its route in the background (`wait`: here and now)."""
        if self.planning:
            return False
        ml = self.doc.level()
        if not ml.route:
            self.status = "No route to plan (N drafts one)"
            return False
        if ml.spawn_tile is None:
            self.status = "No start: put a player spawner on the map"
            return False
        if self._save() is False:
            self.status = "The map could not be saved"
            return False
        self.trail = None
        self.failed_at = None
        self.status = f"Planning {len(ml.route)} stops ..."
        self._planned = ml
        if wait:
            self._finish(jobs.plan(self.map_id, self.doc.path))
            return True
        os.makedirs(OUT_DIR, exist_ok=True)
        self.job = jobs.Job("Plan the route", "plan", self.map_id, self.doc.path, self._out)
        return True

    @property
    def _out(self) -> str:
        return os.path.join(OUT_DIR, f"{self.map_id}.json")

    def stop(self) -> None:
        """Give up planning (Esc)."""
        if self.job is not None:
            self.job.stop()
            self.job = None
            self.status = "Planning stopped"

    def poll(self) -> bool:
        """Take over a finished plan: show it, and save it when it gets to the flag. True if
        there was one."""
        job = self.job
        if job is None:
            return False
        if job.running:
            if job.all:
                self.status = f"Planning: stop {job.done + 1} of {job.all} ..."
            return False
        self.job = None
        if not job.ok:
            self.status = f"The planner broke: {job.outcome}"
            return True
        with open(self._out, encoding="utf-8") as f:
            self._finish(json.load(f))
        os.remove(self._out)
        return True

    def _finish(self, result: dict) -> None:
        ml, self._planned = self._planned, None
        assert ml is not None
        self.trail = [tuple(p) for p in result["trail"]]
        if not result["ok"]:
            i = self.failed_at = result["failed_at"]
            self.status = f"The ninja does not get to stop {i + 1} '{ml.route[i].label}'"
            return
        jobs.save(ml, result)
        n = len(result["frames"])
        kept = f", {result['kept']} of {len(ml.route)} stops as before" if result["kept"] else ""
        hazards = f". Hazard: {result['problems'][0]}" if result["problems"] else ""
        self.status = f"The route holds: {n / 60:.1f} s{kept}{hazards}"

    # --- input and drawing ---------------------------------------------------------
    def handle_event(self, event, tile: tuple) -> bool:
        """Act on a pygame event in route mode; True if it was the route's."""
        if event.type == pygame.MOUSEBUTTONDOWN:
            if event.button == 1:
                i = self.hit(tile)
                if i is None:
                    self.drag_start = tuple(tile)
                else:
                    self.selected = i
                return True
            if event.button == 3:
                i = self.hit(tile)
                if i is not None:
                    self.delete(i)
                return True
            return False
        if event.type == pygame.MOUSEBUTTONUP:
            if event.button == 1 and self.drag_start is not None:
                self.add(self.drag_start, tuple(tile))
                self.drag_start = None
            return event.button in (1, 3)
        if event.type == pygame.KEYDOWN:
            shift = bool(event.mod & pygame.KMOD_SHIFT)
            actions = {
                pygame.K_q: lambda: self.select_step(-1),
                pygame.K_e: lambda: self.select_step(1),
                pygame.K_COMMA: lambda: self.move(-1),
                pygame.K_PERIOD: lambda: self.move(1),
                pygame.K_f: lambda: self.toggle("ground"),
                pygame.K_u: lambda: self.toggle("guide"),
                pygame.K_DELETE: lambda: self.selected is not None and self.delete(self.selected),
                pygame.K_BACKSPACE: lambda: self.selected is not None and self.delete(self.selected),
                pygame.K_n: lambda: self.draft(shift),
                pygame.K_l: lambda: self.from_replay(shift),
                pygame.K_p: lambda: self.plan(),
            }
            if event.key in actions:
                actions[event.key]()
                return True
        return False

    def render(self, surf, scroll: tuple, font, tile: tuple | None = None, ts: int = 16, zoom: float = 1.0) -> None:
        """Draw the route onto `surf`, world px `scroll` at its top left, `zoom` screen px
        per world px."""
        if self._overlay is None or self._overlay.get_size() != surf.get_size():
            self._overlay = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
        overlay = self._overlay
        overlay.fill((0, 0, 0, 0))
        sx, sy = scroll
        route = self.route
        z = zoom
        thin = 1 if z < 2 else 2

        def pt(x: float, y: float) -> tuple:
            return round((x - sx) * z), round((y - sy) * z)

        def box(w) -> pygame.Rect:
            x, y = pt(w.x0 * ts, w.y0 * ts)
            return pygame.Rect(x, y, round((w.x1 - w.x0 + 1) * ts * z), round((w.y1 - w.y0 + 1) * ts * z))

        if self.trail:
            pts = [pt(x + 4, y + 7) for x, y in self.trail[::TRAIL_EVERY]]
            if len(pts) > 1:
                pygame.draw.lines(overlay, TRAIL + (230,), False, pts, thin + (1 if z >= 3 else 0))
        spawn = self.doc.start
        prev = pt(spawn[0] * ts + 8, spawn[1] * ts + 8) if spawn else None
        label_ok = ts * z >= 10  # numbers only where a box is big enough to read them
        for i, w in enumerate(route):
            r = box(w)
            color = FAILED if i == self.failed_at else GUIDE if w.guide else GROUND if w.ground else STOP
            if prev:
                pygame.draw.line(overlay, color + (140,), prev, r.center, thin)
            prev = r.center
            overlay.fill(color + (70,), r)
            sel = i == self.selected
            pygame.draw.rect(overlay, (SELECTED if sel else color) + (255,), r, thin + 1 if sel else thin)
            if w.ground:  # the floor the player stands on in it
                pygame.draw.line(overlay, color + (255,), (r.left, r.bottom - 1), (r.right - 1, r.bottom - 1), thin + 1)
            if label_ok or sel:
                img = font.render(str(i + 1), True, (255, 255, 255))
                tag = pygame.Rect(r.x, r.y - img.get_height() - 2, img.get_width() + 6, img.get_height() + 2)
                overlay.fill((SELECTED if sel else color) + (230,), tag)
                overlay.blit(img, (tag.x + 3, tag.y + 1))
        if self.drag_start is not None and tile is not None:
            a, b = self.drag_start, tile
            x, y = pt(min(a[0], b[0]) * ts, min(a[1], b[1]) * ts)
            r = pygame.Rect(x, y, round((abs(a[0] - b[0]) + 1) * ts * z), round((abs(a[1] - b[1]) + 1) * ts * z))
            overlay.fill(SELECTED + (50,), r)
            pygame.draw.rect(overlay, SELECTED + (255,), r, thin + 1)
        surf.blit(overlay, (0, 0))
