"""What the editor draws over the level: the brush, the selection with its handles, paths of
moving elements, hints, notes and parts, how far a jump goes, what an enemy sees, the way of
the last playtest, what changed since the last commit, and the places the checks point at.

Everything is drawn onto a `Canvas`: the view of the map with its camera and zoom.
"""

from __future__ import annotations

import math
import time
from typing import Callable

import pygame

from scripts.checkpoints import CHECKPOINT
from scripts.enemy_kinds import BY_VARIANT
from scripts.ground import KINDS
from scripts.hazards import MOVING_PLATFORM, _assemble_platform_surface
from scripts.safe_start import SAFE_RADIUS
from scripts.utils import load_images
from tools.editor import catalog, ui
from tools.editor.selection import Clip, box_of, footprint, rows_of

TS = ui.TS
TRACK_DARK = (32, 30, 48)
TRACK_LIGHT = (110, 118, 150)
MARK_COLORS = {
    "hints": (70, 160, 255),
    "notes": (236, 190, 60),
    "parts": (176, 124, 255),
    "obstacles": (255, 132, 54),
    "scenery": (226, 84, 70),
    "boss": (214, 48, 74),
}
QUIET = ("notes", "obstacles")
SIGN = 15  # px on the screen
MARK_NAMES = {
    "hints": "Hints",
    "notes": "Notes",
    "parts": "Parts",
    "obstacles": "Obstacles",
    "scenery": "Scenery",
    "boss": "Boss hall",
    "route": "Route",
}
SELECTED = (255, 255, 255)
SELECTED_DIM = (20, 90, 220)
JUMP = (88, 214, 141)
DASH = (255, 170, 60)
TRAIL = (255, 70, 160)
ADDED = (70, 220, 120)
GONE = (255, 80, 80)
NEW = (250, 200, 60)
SKY = (120, 180, 230)
OUTLINE_CELLS = 6000  # a selection of more tiles shows its frame only
BRUSH_TILES = 400  # a box of more tiles shows its place only, not what will be there
SCALED_PICTURES = 400  # kept, and
SCALED_BUDGET = 24_000_000  # pixels of them
UNKNOWN = (255, 0, 200)  # a tile this version of the game has no picture for


class Canvas:
    """The view of the map while it is drawn."""

    def __init__(self, surf: pygame.Surface, cam, zoom: float, fonts: ui.Fonts):
        self.surf = surf
        self.cam = cam
        self.zoom = zoom
        self.fonts = fonts
        self.ox, self.oy = round(cam[0] * zoom), round(cam[1] * zoom)
        self.w, self.h = surf.get_size()
        self.tile = TS * zoom  # a whole number

    def at(self, wx: float, wy: float) -> tuple:
        """Screen px of world px."""
        return round(wx * self.zoom) - self.ox, round(wy * self.zoom) - self.oy

    def box(self, x0: int, y0: int, x1: int, y1: int) -> pygame.Rect:
        """Screen rect of the tiles x0..x1, y0..y1."""
        x, y = self.at(x0 * TS, y0 * TS)
        return pygame.Rect(x, y, round((x1 - x0 + 1) * self.tile), round((y1 - y0 + 1) * self.tile))

    def sees(self, rect: pygame.Rect) -> bool:
        return rect.right > 0 and rect.bottom > 0 and rect.x < self.w and rect.y < self.h

    def tiles(self) -> tuple:
        """(x0, y0, x1, y1) of the tiles in sight."""
        return (
            int(self.cam[0] // TS),
            int(self.cam[1] // TS),
            int((self.cam[0] + self.w / self.zoom) // TS),
            int((self.cam[1] + self.h / self.zoom) // TS),
        )

    def tint(self, rect: pygame.Rect, color, alpha: int) -> None:
        rect = rect.clip(self.surf.get_rect())
        if rect.w > 0 and rect.h > 0:
            layer = pygame.Surface(rect.size)
            layer.fill(color)
            layer.set_alpha(alpha)
            self.surf.blit(layer, rect)

    def frame(self, rect: pygame.Rect, color, width: int = 1) -> None:
        """A frame with a dark line around it: it shows on every ground."""
        pygame.draw.rect(self.surf, (0, 0, 0), rect.inflate(2, 2), 1)
        pygame.draw.rect(self.surf, color, rect, width)

    def label(
        self,
        text: str,
        pos: tuple,
        color,
        back=(18, 20, 26),
        width: int = 260,
        lines: int = 1,
        taken: list | None = None,
    ) -> pygame.Rect:
        """Small text on a plate, always in sight. `taken`: the plates so far, of what stays at its
        place in the level; one that would lie on them is left out."""
        font = self.fonts.small
        rows = ui.wrap_text(font, text, width)
        if len(rows) > lines:
            rows = [*rows[: lines - 1], ui.fit_text(self.fonts, rows[lines - 1] + " …", font, width)]
        h = font.get_linesize()
        r = pygame.Rect(pos[0], pos[1], max(font.size(row)[0] for row in rows) + 10, h * len(rows) + 4)
        if taken is None:
            r.clamp_ip(self.surf.get_rect().inflate(-4, -4))
        else:
            if r.collidelist(taken) >= 0:
                return r
            taken.append(r)
        if self.sees(r):
            self.tint(r, back, 215)
            pygame.draw.rect(self.surf, color, (r.x, r.y, 2, r.h))
            for i, row in enumerate(rows):
                self.surf.blit(self.fonts.text(row, font, ui.TEXT), (r.x + 6, r.y + 2 + i * h))
        return r


class Pictures:
    """The images of tiles, characters and moving elements at the zoom, kept while it holds."""

    def __init__(self, assets: dict):
        self.assets = assets
        self.sprites = [catalog.spawner_sprite(v, img) for v, img in enumerate(assets["spawners"])]
        self.parts = {"platform": load_images("tiles/moving_platform_body"), "saw": load_images("tiles/sawblade_spin")}
        self._scaled: dict = {}
        self._scaled_px = 0
        self._clips: dict = {}
        self._icons: dict = {}
        self._grid: tuple = (None, None)  # (for which view, the lines)
        self._unknown = pygame.Surface((TS, TS))
        self._unknown.fill(UNKNOWN)

    def scaled(self, key, zoom: float, make) -> pygame.Surface:
        key = (key, zoom)
        if key not in self._scaled:
            if len(self._scaled) > SCALED_PICTURES or self._scaled_px > SCALED_BUDGET:
                self._scaled.clear()
                self._scaled_px = 0
            src = make()
            w, h = src.get_size()
            size = (max(1, round(w * zoom)), max(1, round(h * zoom)))
            self._scaled[key] = ui.scale_image(src, size)
            self._scaled_px += size[0] * size[1]
        return self._scaled[key]

    def image(self, group: str, variant: int) -> pygame.Surface:
        """A tile's picture at its own size, whatever a map says it is."""
        if group == "spawners":
            return self.character(variant)[0]
        images = self.assets.get(group)
        return catalog.image_of(images, variant) if images else self._unknown

    def character(self, variant: int) -> tuple:
        """(picture, offset from its tile in world px) of who a spawner puts there."""
        return self.sprites[variant if 0 <= variant < len(self.sprites) else 1]

    def tile(self, group: str, variant: int, zoom: float) -> pygame.Surface:
        return self.scaled((group, variant), zoom, lambda: self.image(group, variant))

    def sprite(self, variant: int, zoom: float) -> tuple:
        """(image, offset from its tile in world px) of a spawner's character."""
        img, off = self.character(variant)
        return self.scaled(("sprite", variant), zoom, lambda: img), off

    def mover(self, kind: str, size: int, zoom: float) -> pygame.Surface:
        """A platform `size` tiles wide, or the saw blade (`size`: the frame of its turn)."""
        if kind == "platform":
            return self.scaled(
                ("platform", size), zoom, lambda: _assemble_platform_surface(size, self.parts["platform"] or None, TS)
            )
        saws = self.parts["saw"]
        return self.scaled(("saw", size % len(saws)), zoom, lambda: saws[size % len(saws)])

    def icon(self, group: str, variant: int, box: int) -> pygame.Surface:
        """A tile's picture to fit a `box` px square: whole-pixel steps when enlarged."""
        key = (group, variant, box)
        if key not in self._icons:
            img = self.image(group, variant)
            img = img.subsurface(img.get_bounding_rect())
            w, h = img.get_size()
            f = min(box / w, box / h)
            f = int(f) if f >= 1 else f
            self._icons[key] = ui.scale_image(img, (round(w * f), round(h * f)))
        return self._icons[key]

    def clip(self, clip: Clip) -> pygame.Surface:
        """A piece of a level at its own size, its water see-through."""
        if clip.serial in self._clips:
            return self._clips[clip.serial]
        w, h = max(1, clip.size[0]), max(1, clip.size[1])
        surf = pygame.Surface(((w + 2) * TS, (h + 2) * TS), pygame.SRCALPHA)
        for (x, y), flow in clip.water.items():
            img = self.image("water", flow).copy()
            img.set_alpha(130)
            surf.blit(img, ((x + 1) * TS, (y + 1) * TS))
        for (x, y), tile in clip.tiles.items():
            self._put(surf, tile, (x + 1) * TS, (y + 1) * TS)
        for tile in clip.offgrid:
            self._put(surf, tile, tile["pos"][0] + TS, tile["pos"][1] + TS)
        if len(self._clips) > 40:
            self._clips.clear()
        self._clips[clip.serial] = surf
        return surf

    def grid(self, size: tuple, tile: int, faint: bool) -> pygame.Surface:
        """The lines of a view and of ten tiles more: moved by a part of these they fit everywhere."""
        key = (size, tile, faint)
        if self._grid[0] != key:
            w, h = size[0] + 10 * tile, size[1] + 10 * tile
            layer = pygame.Surface((w, h), pygame.SRCALPHA)
            tenth, other = (34, 12) if faint else (52, 22)
            for strong, alpha in ((False, other), (True, tenth)):
                for x in range(0, w, tile * (10 if strong else 1)):
                    pygame.draw.line(layer, (0, 0, 0, alpha), (x, 0), (x, h))
                for y in range(0, h, tile * (10 if strong else 1)):
                    pygame.draw.line(layer, (0, 0, 0, alpha), (0, y), (w, y))
            self._grid = (key, layer)
        return self._grid[1]

    def _put(self, surf, tile: dict, x: float, y: float) -> None:
        group, variant = tile["type"], tile.get("variant", 0)
        if group == "spawners":
            img, off = self.character(variant)
            surf.blit(img, (x + off[0], y + off[1]))
        elif group == MOVING_PLATFORM:
            surf.blit(self.mover("platform", catalog.element(tile).width_tiles, 1), (x, y))
        else:
            surf.blit(self.image(group, variant), (x, y))


# --- the ground ------------------------------------------------------------------


def grid(c: Canvas, pics: Pictures, faint: bool = False) -> None:
    """Tile lines, where tiles are big enough for them to help; every tenth a little stronger."""
    if c.tile < 12:
        return
    tile = round(c.tile)
    c.surf.blit(pics.grid((c.w, c.h), tile, faint), (-(c.ox % (10 * tile)), -(c.oy % (10 * tile))))


def pending(c: Canvas, doc, pics: Pictures, cells) -> None:
    """Tiles the game's picture does not have yet: a stroke that is not over."""
    for cell in cells:
        r = c.box(*cell, *cell)
        if not c.sees(r):
            continue
        tile = doc.at(cell)
        flow = doc.water.get(cell)
        if tile is None and flow is None:
            c.tint(r, SKY, 200)
            continue
        if flow is not None:
            c.tint(r, (40, 120, 200), 120)
        if tile is not None:
            _tile(c, pics, tile)


def _tile(c: Canvas, pics: Pictures, tile: dict, at: tuple | None = None, alpha: int = 255) -> None:
    group, variant = tile["type"], tile.get("variant", 0)
    x, y = at if at is not None else (tile["pos"][0] * TS, tile["pos"][1] * TS)
    if group == "spawners":
        img, off = pics.sprite(variant, c.zoom)
        x, y = x + off[0], y + off[1]
    elif group == MOVING_PLATFORM:
        img = pics.mover("platform", catalog.element(tile).width_tiles, c.zoom)
    else:
        img = pics.tile(group, variant, c.zoom)
    if alpha < 255:
        img = img.copy()
        img.set_alpha(alpha)
    c.surf.blit(img, c.at(x, y))


def characters(c: Canvas, doc, pics: Pictures) -> None:
    """Who a spawner puts there (the plain-tiles look: in the game look the game draws them)."""
    for _cell, tile in doc.objects("spawners"):
        _tile(c, pics, tile)
    for tile in doc.offgrid:
        if tile["type"] == "spawners":
            _tile(c, pics, tile, tuple(tile["pos"]))


# --- moving elements ----------------------------------------------------------------


def mover(c: Canvas, pics: Pictures, tile: dict, body: bool, tick: int | None, alpha: int = 255) -> None:
    """The rail of a platform or saw with a ghost at its end; with `body` the element too, at
    its start or where it is at `tick`."""
    el = catalog.element(tile)
    plat = tile["type"] == MOVING_PLATFORM
    if plat:
        img = pics.mover("platform", el.width_tiles, c.zoom)
        hw, hh = el.w_px / 2, el.h_px / 2
        start = (el.x0 + hw, el.y0 + hh)
    else:
        img = pics.mover("saw", 0 if tick is None else tick // 3, c.zoom)
        hw, hh = img.get_width() / c.zoom / 2, img.get_height() / c.zoom / 2
        start = (el.cx0, el.cy0)
    end = (start[0] + el.dx_px, start[1] + el.dy_px)
    a, b = c.at(*start), c.at(*end)
    pad = img.get_width() + img.get_height()
    if not c.sees(pygame.Rect(min(a[0], b[0]), min(a[1], b[1]), abs(a[0] - b[0]), abs(a[1] - b[1])).inflate(pad, pad)):
        return
    moves = el.dx_px != 0.0 or el.dy_px != 0.0
    if moves:
        z = c.zoom
        pygame.draw.line(c.surf, TRACK_DARK, a, b, max(1, round(3 * z)))
        pygame.draw.line(c.surf, TRACK_LIGHT, a, b, max(1, round(z)))
        for p in (a, b):
            pygame.draw.circle(c.surf, TRACK_LIGHT, p, max(2, round(2 * z)))
        ghost = img.copy()
        ghost.set_alpha(min(alpha, 90))
        c.surf.blit(ghost, c.at(end[0] - hw, end[1] - hh))
    if not body:
        return
    at = (start[0] - hw, start[1] - hh)
    if tick is not None and moves:
        at = el.pos_at(tick) if plat else tuple(v - half for v, half in zip(el.center_at(tick), (hw, hh)))
    if alpha < 255:
        img = img.copy()
        img.set_alpha(alpha)
    c.surf.blit(img, c.at(*at))


def path_end(c: Canvas, tile: dict) -> pygame.Rect:
    """The handle at the end of a moving element's path."""
    el = catalog.element(tile)
    if tile["type"] == MOVING_PLATFORM:
        x, y = el.x0 + el.w_px / 2 + el.dx_px, el.y0 + el.h_px / 2 + el.dy_px
    else:
        x, y = el.cx0 + el.dx_px, el.cy0 + el.dy_px
    r = pygame.Rect(0, 0, 14, 14)
    r.center = c.at(x, y)
    return r


def handle(c: Canvas, rect: pygame.Rect, hot: bool) -> None:
    pygame.draw.rect(c.surf, (0, 0, 0), rect.inflate(2, 2), border_radius=3)
    pygame.draw.rect(c.surf, ui.ACCENT if hot else SELECTED, rect, border_radius=3)


# --- the selection --------------------------------------------------------------------


def _outline(c: Canvas, cells: set, color) -> None:
    x0, y0, x1, y1 = c.tiles()
    t = c.tile
    wide = 2 if t >= 12 else 1
    for x, y in cells:
        if not (x0 - 1 <= x <= x1 + 1 and y0 - 1 <= y <= y1 + 1):
            continue
        px, py = c.at(x * TS, y * TS)
        if (x, y - 1) not in cells:
            pygame.draw.line(c.surf, color, (px, py), (px + t, py), wide)
        if (x, y + 1) not in cells:
            pygame.draw.line(c.surf, color, (px, py + t), (px + t, py + t), wide)
        if (x - 1, y) not in cells:
            pygame.draw.line(c.surf, color, (px, py), (px, py + t), wide)
        if (x + 1, y) not in cells:
            pygame.draw.line(c.surf, color, (px + t, py), (px + t, py + t), wide)


def edge_of(doc, sel) -> set | tuple | None:
    """What the edge of a selection goes around: its cells, or just its box if it is a large one."""
    if len(sel.tiles) + len(sel.water) > OUTLINE_CELLS:
        return sel.bounds(doc)
    cells = set(sel.water)
    for cell in sel.tiles:
        w, h = footprint(doc.at(cell))
        cells.update((cell[0] + i, cell[1] + j) for i in range(w) for j in range(h))
    return cells


def selection(c: Canvas, doc, sel, edge: set | tuple | None) -> None:
    """The edge around what is selected (`edge_of`)."""
    if not sel:
        return
    if isinstance(edge, set):
        layer_color = SELECTED if (pygame.time.get_ticks() // 400) % 2 else SELECTED_DIM
        _outline(c, edge, layer_color)
    elif edge is not None:
        c.frame(c.box(*edge), SELECTED, 2)
    for i in sel.offgrid:
        x, y = doc.offgrid[i]["pos"]
        r = pygame.Rect(*c.at(x, y), round(c.tile), round(c.tile * (2 if doc.offgrid[i]["type"] == CHECKPOINT else 1)))
        c.frame(r, SELECTED, 2)
    for kind, i in sel.marks:
        rows = rows_of(doc, kind)
        if i < len(rows):
            c.frame(c.box(*box_of(kind, rows[i])), SELECTED, 2)


def box_handles(c: Canvas, box: tuple) -> dict:
    """The handles of a box: which of its sides each one moves -> place."""
    r = c.box(*box)
    out = {}
    for sx, x in ((-1, r.left), (0, r.centerx), (1, r.right)):
        for sy, y in ((-1, r.top), (0, r.centery), (1, r.bottom)):
            if (sx, sy) != (0, 0):
                place = pygame.Rect(0, 0, 10, 10)
                place.center = (x, y)
                out[(sx, sy)] = place
    return out


def marquee(c: Canvas, a: tuple, b: tuple) -> None:
    r = c.box(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
    c.tint(r, ui.ACCENT, 40)
    c.frame(r, SELECTED)
    size = f"{abs(a[0] - b[0]) + 1} × {abs(a[1] - b[1]) + 1}"
    c.label(size, (r.right + 6, r.bottom + 4), ui.ACCENT)


def clip(c: Canvas, pics: Pictures, piece: Clip, at: tuple, alpha: int = 200, frame: bool = True) -> None:
    """A piece of a level that is about to be put at tile `at`."""
    src = pics.clip(piece)
    place = c.box(at[0] - 1, at[1] - 1, at[0] + src.get_width() // TS - 2, at[1] + src.get_height() // TS - 2)
    # A whole level at the mouse, zoomed in, is a picture of gigabytes: only what is in sight is
    # made larger, in whole tiles
    seen = place.clip(c.surf.get_rect())
    if seen.w and seen.h:
        t = round(c.tile)
        x0, y0 = (seen.x - place.x) // t, (seen.y - place.y) // t
        x1, y1 = -((place.x - seen.right) // t), -((place.y - seen.bottom) // t)
        part = pygame.Rect(x0 * TS, y0 * TS, (x1 - x0) * TS, (y1 - y0) * TS)
        key = ("clip", piece.serial, tuple(part))
        img = pics.scaled(key, c.zoom, lambda: src.subsurface(part))
        img.set_alpha(alpha)
        c.surf.blit(img, (place.x + x0 * t, place.y + y0 * t))
    if frame and piece.size[0]:
        c.frame(c.box(at[0], at[1], at[0] + piece.size[0] - 1, at[1] + piece.size[1] - 1), ui.ACCENT)
    if c.zoom >= 0.5:
        for (x, y), tile in piece.tiles.items():
            if tile["type"] in catalog.MOVERS:
                _ghost_path(c, tile, at, x, y)


def _ghost_path(c: Canvas, tile: dict, at: tuple, x: int, y: int) -> None:
    dx, dy = catalog.path_of(tile)
    if dx or dy:
        a = c.at((at[0] + x + 0.5) * TS, (at[1] + y + 0.5) * TS)
        b = c.at((at[0] + x + dx + 0.5) * TS, (at[1] + y + dy + 0.5) * TS)
        pygame.draw.line(c.surf, TRACK_LIGHT, a, b, 2)
        pygame.draw.circle(c.surf, TRACK_LIGHT, b, 4)


# --- marks -----------------------------------------------------------------------------


def marks(c: Canvas, doc, kinds, hot: tuple | None = None, words: Callable[[str], str] = str) -> None:
    """Hints, notes, parts, obstacles, scenery and the boss's hall, with their words. `words`:
    what the player reads for the name of a hint. `hot`: the one that is open. What was only
    written down for whoever edits the level (QUIET) is a small sign until it is."""
    labels = []
    for kind in ("parts", "notes", "obstacles", "hints", "scenery", "boss"):
        if kind not in kinds:
            continue
        color = MARK_COLORS[kind]
        for i, row in enumerate(rows_of(doc, kind)):
            r = c.box(*box_of(kind, row))
            if not c.sees(r.inflate(300, 60)):
                continue
            is_hot = hot == (kind, i)
            if kind in QUIET and not is_hot:
                _sign(c, r, color)
                continue
            if is_hot or kind in ("scenery", "boss"):
                c.tint(r, color, 40)
            pygame.draw.rect(c.surf, color, r, 2 if is_hot else 1)
            if kind == "boss":
                for x, a, b in row.get("gates", []):
                    c.tint(c.box(x, a, x, b), color, 120)
            text = mark_text(kind, row, words)
            if kind == "hints" and not is_hot:
                text = text.split("\n")[0]
            if text and (is_hot or r.w >= 40 or c.zoom >= 1.5):
                width = 340 if is_hot else max(60, min(260, r.w - 12))
                place = (
                    max(r.x, 2) if r.right > 40 else r.x,
                    r.y + 2 if kind in ("hints", "scenery", "boss") else r.y - 21,
                )
                labels.append((not is_hot, text, place, color, width, 8 if is_hot else 1))
    taken: list = []
    for _later, text, place, color, width, lines in sorted(labels, key=lambda row: row[0]):
        c.label(text, place, color, width=width, lines=lines, taken=taken)


def sign_of(r: pygame.Rect) -> pygame.Rect:
    """Where the sign of a quiet mark is, whose box on the screen is `r`."""
    return pygame.Rect(r.x + 1, r.y + 1, SIGN, SIGN)


def _sign(c: Canvas, r: pygame.Rect, color) -> None:
    """A slip of paper with two lines on it; further out a dot."""
    r = sign_of(r)
    if not c.sees(r):
        return
    if c.zoom < 0.75:
        pygame.draw.circle(c.surf, (18, 20, 26), r.center, 4)
        pygame.draw.circle(c.surf, color, r.center, 3)
        return
    pygame.draw.rect(c.surf, (18, 20, 26), r, border_radius=3)
    pygame.draw.rect(c.surf, color, r.inflate(-2, -2), border_radius=2)
    for y, w in ((5, 8), (9, 5)):
        pygame.draw.line(c.surf, (18, 20, 26), (r.x + 4, r.y + y), (r.x + 3 + w, r.y + y), 1)


def mark_text(kind: str, row, words: Callable[[str], str] = str) -> str:
    if kind == "hints":
        return words(row.get("text", "")) or row.get("text", "")
    if kind == "notes":
        return row.get("text", "")
    if kind == "parts":
        return row.get("name", "")
    if kind == "obstacles":
        return row.get("label", "")
    if kind == "scenery":
        return row[0]
    return f"{row.get('kind', 'boss')}: the hall"


# --- how it plays ------------------------------------------------------------------------


def reach(c: Canvas, r) -> None:
    """How far a jump goes from a tile (tools/worlds/reach.py): green jumps, orange with a dash."""
    layer = pygame.Surface((c.w, c.h), pygame.SRCALPHA)
    for paths, color in ((r.dash, DASH), (r.jump, JUMP)):
        for path in paths:
            pts = [c.at(*p) for p in path[::2]]
            if len(pts) > 1:
                pygame.draw.lines(layer, (*color, 150), False, pts, 2)
    for cell, kind in r.stands.items():
        color = JUMP if kind == "jump" else DASH
        box = c.box(*cell, *cell)
        layer.fill((*color, 90), box)
        pygame.draw.line(layer, (*color, 255), box.bottomleft, (box.right - 1, box.bottom), 3)
    start = c.box(*r.start, *r.start)
    pygame.draw.rect(layer, (255, 255, 255, 230), start, 2)
    c.surf.blit(layer, (0, 0))


def sight(c: Canvas, doc, tile: dict, at: tuple) -> None:
    """What an enemy at world px `at` notices, and where it walks."""
    kind = BY_VARIANT.get(tile.get("variant", 0))
    if kind is None:
        return
    layer = pygame.Surface((c.w, c.h), pygame.SRCALPHA)
    if kind.sight_x:
        x, y = c.at(at[0] + 8 - kind.sight_x, at[1] + 8 - kind.sight_y)
        area = pygame.Rect(x, y, round(2 * kind.sight_x * c.zoom), round(2 * kind.sight_y * c.zoom))
        if area.w > 4 and area.h > 4:
            pygame.draw.ellipse(layer, (255, 90, 90, 46), area)
            pygame.draw.ellipse(layer, (255, 90, 90, 190), area, 2)
    if kind.speed:
        cell = (int(at[0] // TS), int(at[1] // TS))
        left, right = walk(doc, cell, kind.pace)
        a, b = c.at(left * TS, (cell[1] + 1) * TS), c.at((right + 1) * TS, (cell[1] + 1) * TS)
        pygame.draw.line(layer, (255, 210, 70, 230), a, b, 4)
    c.surf.blit(layer, (0, 0))


def walk(doc, cell: tuple, pace: int = 0) -> tuple:
    """The columns an enemy walks between: its ledge, or `pace` px to either side."""
    from scripts.tilemap import PHYSICS_TILES

    def solid(x, y):
        tile = doc.at((x, y))
        return tile is not None and tile["type"] in PHYSICS_TILES

    x, y = cell
    out = []
    for way in (-1, 1):
        n = 0
        limit = math.ceil(pace / TS) if pace else 40
        while n < limit and not solid(x + way * (n + 1), y) and solid(x + way * (n + 1), y + 1):
            n += 1
        out.append(x + way * n)
    return out[0], out[1]


def safe_places(c: Canvas, doc) -> None:
    """Around banners and flags no enemy may stand: shown while one is placed."""
    goals = [(cell[0], cell[1] + (t["type"] == CHECKPOINT)) for cell, t in doc.objects(CHECKPOINT, "flag")]
    goals += [
        (int(t["pos"][0] // TS), int(t["pos"][1] // TS) + (t["type"] == CHECKPOINT))
        for t in doc.offgrid
        if t["type"] in (CHECKPOINT, "flag")
    ]
    for x, y in goals:
        r = c.box(x - SAFE_RADIUS, y - SAFE_RADIUS, x + SAFE_RADIUS, y + SAFE_RADIUS)
        if c.sees(r):
            c.tint(r, (90, 210, 130), 50)
            pygame.draw.rect(c.surf, (90, 210, 130), r, 1)


def trail(c: Canvas, t) -> None:
    """The way of the last playtest, and where it ended badly."""
    for way in t.ways:
        pts = [c.at(*p) for p in way]
        if len(pts) > 1:
            pygame.draw.lines(c.surf, (0, 0, 0), False, pts, 4)
            pygame.draw.lines(c.surf, TRAIL, False, pts, 2)
    for x, y in t.deaths:
        px, py = c.at(x, y)
        for color, wide in (((0, 0, 0), 7), (GONE, 3)):
            pygame.draw.line(c.surf, color, (px - 7, py - 7), (px + 7, py + 7), wide)
            pygame.draw.line(c.surf, color, (px - 7, py + 7), (px + 7, py - 7), wide)


def way_of_plan(c: Canvas, points: list, failed: tuple | None = None) -> None:
    """The run of the saved plan."""
    pts = [c.at(*p) for p in points]
    if len(pts) > 1:
        pygame.draw.lines(c.surf, (0, 0, 0), False, pts, 4)
        pygame.draw.lines(c.surf, (255, 120, 30), False, pts, 2)
    if failed is not None:
        px, py = c.at(*failed)
        pygame.draw.circle(c.surf, (0, 0, 0), (px, py), 12, 5)
        pygame.draw.circle(c.surf, GONE, (px, py), 11, 3)


def changes(c: Canvas, pics: Pictures, diff, hot: set) -> None:
    """What is different from the last commit (tools/editor/diff.py). `hot`: the piece Shift C takes back."""
    for cells, color in ((diff.added, ADDED), (diff.changed, NEW)):
        for cell in cells:
            r = c.box(*cell, *cell)
            if c.sees(r):
                c.tint(r, color, 90)
        _outline(c, cells, color)
    for cell, tile in diff.gone.items():
        r = c.box(*cell, *cell)
        if c.sees(r):
            if tile is not None:
                _tile(c, pics, tile, alpha=110)
            c.tint(r, GONE, 70)
    _outline(c, set(diff.gone), GONE)
    if hot:
        xs, ys = [x for x, _y in hot], [y for _x, y in hot]
        c.frame(c.box(min(xs), min(ys), max(xs), max(ys)).inflate(8, 8), SELECTED, 2)


def findings(c: Canvas, found: list, hot=None) -> None:
    """The places the checks point at."""
    beat = 0.5 + 0.5 * math.sin(time.monotonic() * 5)
    for f in found:
        if f.at is None or f.waived:
            continue
        r = c.box(*f.at)
        if not c.sees(r):
            continue
        color = ui.ERR if f.severity == "error" else ui.WARN
        grow = round((10 if f is hot else 4) * beat) + 4
        pygame.draw.rect(c.surf, (0, 0, 0), r.inflate(grow + 2, grow + 2), 3, border_radius=4)
        pygame.draw.rect(c.surf, color, r.inflate(grow, grow), 2, border_radius=4)


def brush(c: Canvas, pics: Pictures, group: str, variant: int, cells: list, at: tuple | None = None) -> None:
    """What a click would paint. `at`: world px, off the grid."""
    tile = {"type": group, "variant": variant, "pos": [0, 0]}
    if at is not None:
        _tile(c, pics, tile, at, alpha=170)
        return
    if group in KINDS and len(cells) > 60:
        for cell in cells:
            c.tint(c.box(*cell, *cell), (120, 120, 130), 120)
    else:
        for x, y in cells:
            _tile(c, pics, tile, (x * TS, y * TS), alpha=170)
    if cells:
        xs, ys = [x for x, _ in cells], [y for _, y in cells]
        c.frame(c.box(min(xs), min(ys), max(xs), max(ys)), ui.CURSOR)


def brush_box(c: Canvas, pics: Pictures, group: str, variant: int, box: tuple, hollow: bool = False) -> None:
    """What a box of the brush's tile would paint: x0, y0, x1, y1. Of a large one only the place."""
    x0, y0, x1, y1 = box
    sides = [box]
    if hollow and x1 - x0 > 1 and y1 - y0 > 1:
        sides = [(x0, y0, x1, y0), (x0, y1, x1, y1), (x0, y0 + 1, x0, y1 - 1), (x1, y0 + 1, x1, y1 - 1)]
    if sum((x1 - x0 + 1) * (y1 - y0 + 1) for x0, y0, x1, y1 in sides) <= BRUSH_TILES:
        cells = [(x, y) for x0, y0, x1, y1 in sides for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]
        brush(c, pics, group, variant, cells)
        return
    for side in sides:
        c.tint(c.box(*side), (120, 120, 130), 120)
    c.frame(c.box(*box), ui.CURSOR)


__all__ = ["Canvas", "Pictures"]
