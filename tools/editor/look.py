"""The level as the game draws it, under the editor's tools.

`StudioGame` is a real `Game` on the level that is being edited, unsaved changes
and all, in the editor's window and without the player's saves. `GameLook` draws
it with the game's own `Renderer`:

- from 75 % up the picture is live: sky, plants in the wind, water, and with P
  the enemies, platforms, saws and flames in motion;
- further out it is put together from still pieces of `PIECE` px, each drawn once
  by the same renderer, so that the whole level is on the screen at once.

Dark worlds are lit evenly while you edit (`work_light`); playing shows them as
they are.
"""

from __future__ import annotations

import math
import time
import traceback
from collections import OrderedDict
from typing import Callable

import pygame

from game import Game
from scripts.ground import KINDS
from scripts.menu_demo import NoReplay, Silent
from scripts.renderer import Renderer
from scripts.settings import CAMERA_ZOOM_SIZES, settings
from tools.editor import ui
from tools.editor.document import Document

TS = ui.TS
LIVE_ZOOM = 0.75  # from here up the game draws live
PIECE = 256  # px of the level per still piece (whole tiles)
PIECE_MARGIN = 32  # drawn around a piece and cut off: plants and pillars reach over its edge
PIECE_SECONDS = 0.02  # per frame, for drawing pieces
ROCK = (38, 40, 52)  # what stands for the ground of a piece until it is drawn
SCALED_BUDGET = 40_000_000  # pixels of scaled pieces kept
REST = 1.2  # a slow picture rests for this times what it cost: the editor moves on meanwhile
GAME = (640, 360)  # what the game shows of a level


class StudioGame(Game):
    """A Game on a level that is being edited: no window, saves or replays of its own. `data`
    gives the level as it is now, new each time: the game takes coins and enemies out of it."""

    allow_camera_zoom: bool = False

    def __init__(self, data: Callable[[], dict], level, audio=None) -> None:
        self._data = data
        self.silent = audio is None
        super().__init__(fullscreen=False, audio=audio or Silent(), replay=NoReplay(), level=level)

    def _open_window(self, fullscreen: bool) -> pygame.Surface:
        window = pygame.display.get_surface()
        return window if window is not None else pygame.display.set_mode((self.WIN_W, self.WIN_H))

    def take(self) -> None:
        """Go on with the level as it is now. This happens after every stroke, so the heap is not
        tidied for it as for a level that is going to be played (scripts/heap.py)."""
        clock = self.hazards.clock
        sky, looks = self.tilemap.meta_data.get("background"), self.atmosphere
        self._load_level(self.level, lives=3, respawn=False)
        if self.tilemap.meta_data.get("background") == sky:
            self.atmosphere = looks  # (its layers and motes stay where they are)
        self.hazards.clock = clock

    def load_level(self, map_id, lives=3, respawn=False):
        self.tilemap.source = self._data
        self.cm.save_collectables = _nothing  # coins picked up here are not the player's
        super().load_level(map_id, lives, respawn)

    def _apply_start_pass(self, map_id, again=False) -> None:
        """A start pass is for real runs."""

    def frame(self, size: tuple) -> None:
        """Show `size` px of the level."""
        if (self.BASE_W, self.BASE_H) != size:
            self.BASE_W, self.BASE_H = size
        self.sync_camera_zoom()

    def _target_view_size(self) -> tuple[int, int]:
        """What `frame` asked for, and nothing else: in the editor the picture has the shape of a
        view or a piece of the map, never that of the window the game would fill. While it is
        played, the player's camera is as near as in the game: more shows only at the sides."""
        if not self.allow_camera_zoom:
            return self.BASE_W, self.BASE_H
        w, h = CAMERA_ZOOM_SIZES.get(settings.camera_zoom, GAME)
        return round(w * self.BASE_W / GAME[0]), round(h * self.BASE_H / GAME[1])

    def work_light(self) -> None:
        """Every place as bright as day: a dark world's light would follow the ninja."""
        self.atmosphere.light = None
        self.atmosphere.owns_background = False

    def idle(self) -> None:
        """One tick of the level by itself: everything moves but the ninja."""
        self.tick += 1
        self.hazards.update((), self, enemies=self.enemies)
        self.projectiles.update(self.tilemap, [], self.enemies)
        self.clouds.update()
        for enemy in self.enemies.copy():
            if enemy.update(self.tilemap, (0, 0)):
                self.enemies.remove(enemy)
        self.particle_system.update()


class NotYet(Exception):
    """The level lacks something the game cannot do without."""


def _nothing(*_args, **_kwargs):
    return None


class GameLook:
    def __init__(self, doc: Document):
        self.doc = doc
        self.game: StudioGame | None = None
        self.renderer = Renderer(show_perf=False)
        self.version = -1  # of the level the game has
        self._stale = True  # something the game shows has changed since it took the level
        self.error = ""  # why the game cannot show the level
        self.running = False  # P: enemies, platforms and flames move
        self.changed: set | None = None  # cells changed since the game took the level (None: many)
        self._cells: set = set()
        self._frame: pygame.Surface | None = None
        self._frame_at: tuple = ()  # (camera, zoom, size) of the frame
        self._cost = 0.0
        self._next = 0.0
        self._scaled: pygame.Surface | None = None
        self.pieces: dict = {}  # (px, py) -> Surface | None
        self.small: OrderedDict = OrderedDict()  # (px, py) at the zoom of `_small_zoom`
        self._small_px = 0
        self._small_zoom = 0.0
        self._sky: tuple = ()
        doc.listeners.append(self._touched)

    # --- keeping up with the level -----------------------------------------------
    def _touched(self, cells: set | None, tiles: bool = True) -> None:
        self._stale = True
        if cells is None:
            self._cells = set()
            self.pieces.clear()
            self._drop_small()
            self.version = -1
            return
        if tiles:
            self._cells |= cells
        # what stands and hangs on a tile reaches over to its neighbors
        reach = {
            ((x * TS + dx) // PIECE, (y * TS + dy) // PIECE)
            for x, y in cells
            for dx in (-PIECE_MARGIN * 2, TS + PIECE_MARGIN * 2)
            for dy in (-PIECE_MARGIN * 3, TS + PIECE_MARGIN * 3)
        }
        for key in reach:
            self.pieces.pop(key, None)
            self._forget_small(key)

    @property
    def pending(self) -> set:
        """Cells the picture does not show as they are yet: the editor draws them on top."""
        return self._cells if self.version != self.doc.version else set()

    def sync(self) -> bool:
        """Take the level over if it has changed; False while the game cannot show it."""
        if self.version == self.doc.version:
            return self.ready
        if self.doc.in_step and self.game is not None:
            return True  # (in the middle of a brush stroke the tiles are drawn on top)
        if not self._stale and self.ready:  # words, the route, a note: nothing the game shows
            self.version = self.doc.version
            return True
        try:
            if self.game is None:
                self.game = StudioGame(self.doc.copy, self.doc.map_id)
            else:
                self.game.take()
            self.game.work_light()
            if not self.game.players:
                raise NotYet("the level has no start: put a player spawner on it")
        except Exception as e:  # whatever a half drawn level does to the game: the tiles still show
            self._broke(e)
            return False
        self.error = ""
        self._taken()
        self._next = 0.0
        return True

    def _taken(self) -> None:
        self.version = self.doc.version
        self._stale = False
        self._cells = set()

    def _broke(self, e: Exception) -> None:
        """The game cannot show the level as it is: the editor says why and draws its tiles,
        until the level changes."""
        if isinstance(e, NotYet):
            self.error = str(e)
        else:
            self.error = f"{type(e).__name__}: {e}"
            traceback.print_exc()
        self._taken()
        self._stale = True  # (the next change, whatever it is, tries again)
        self._frame = None

    @property
    def ready(self) -> bool:
        return self.game is not None and not self.error

    def restart(self) -> None:
        """Everything that moves goes back to where it starts."""
        self.version = -1
        self._stale = True

    def let_go(self) -> None:
        """Give back the memory: nobody looks at this level now. It is all drawn again when
        somebody does."""
        self.game = None
        self._frame = self._scaled = None
        self._sky = ()
        self.pieces.clear()
        self._drop_small()
        self.restart()

    def update(self) -> None:
        if self.running and self.ready:
            assert self.game is not None
            try:
                self.game.idle()
            except Exception as e:  # as in `sync`
                self._broke(e)

    # --- the live picture -----------------------------------------------------------
    def draw(self, surf: pygame.Surface, cam, zoom: float) -> bool:
        """The level onto `surf` (the viewport) with world px `cam` at its top left.
        False if the game cannot show it (`error`)."""
        self.sync()
        if not self.ready:
            return False
        try:
            if zoom >= LIVE_ZOOM:
                self._draw_live(surf, cam, zoom)
            else:
                self._draw_still(surf, cam, zoom)
        except Exception as e:  # as in `sync`
            self._broke(e)
            return False
        return True

    def _draw_live(self, surf, cam, zoom: float) -> None:
        assert self.game is not None
        sw, sh = surf.get_size()
        size = tuple(math.ceil((side / zoom + 1) / TS) * TS for side in (sw, sh))
        at = (math.floor(cam[0]), math.floor(cam[1]))
        now = time.monotonic()
        fits = self._frame is not None and self._frame_at[1:] == (zoom, size)
        if not fits or now >= self._next:
            started = time.perf_counter()
            self.game.frame(size)
            self.game.scroll = [float(at[0]), float(at[1])]
            if self._frame is None or self._frame.get_size() != size:
                self._frame = pygame.Surface(size)
            self.renderer.render(self.game, self._frame, clean=True)
            self._frame_at = (at, zoom, size)
            self._scaled = None
            self._cost = time.perf_counter() - started
            self._next = time.monotonic() + (self._cost * REST if self._cost > 0.012 else 0.0)
        frame = self._frame
        assert frame is not None
        if zoom != 1:
            if self._scaled is None:
                want = (round(size[0] * zoom), round(size[1] * zoom))
                scale = pygame.transform.scale if zoom > 1 else pygame.transform.smoothscale
                self._scaled = scale(frame, want)
            frame = self._scaled
        fx, fy = self._frame_at[0]
        x = round(fx * zoom) - round(cam[0] * zoom)
        y = round(fy * zoom) - round(cam[1] * zoom)
        if (x > 0 or y > 0 or x + frame.get_width() < sw or y + frame.get_height() < sh) and fits:
            self._draw_sky(surf)
        surf.blit(frame, (x, y))

    # --- still pieces ------------------------------------------------------------------
    def _draw_sky(self, surf) -> None:
        """The world's sky behind the pieces: as much of the picture as fills the view."""
        assert self.game is not None
        image = self.game.assets["background"]
        key = (id(image), surf.get_size())
        if not self._sky or self._sky[0] != key:
            (w, h), (iw, ih) = surf.get_size(), image.get_size()
            k = min(iw / w, ih / h)
            opaque = pygame.Surface((max(1, round(w * k)), max(1, round(h * k))))
            opaque.blit(image, ((opaque.get_width() - iw) // 2, 0))
            self._sky = (key, pygame.transform.smoothscale(opaque, surf.get_size()))
        surf.blit(self._sky[1], (0, 0))

    def _draw_still(self, surf, cam, zoom: float) -> None:
        self._draw_sky(surf)
        assert self.game is not None
        self.game.atmosphere.render_layers(surf, (math.floor(cam[0]), math.floor(cam[1])))
        side = round(PIECE * zoom)
        ox, oy = round(cam[0] * zoom), round(cam[1] * zoom)
        sw, sh = surf.get_size()
        deadline = time.perf_counter() + PIECE_SECONDS
        inside = self._pieces_of_map()
        for px in range(math.floor(ox / side), math.floor((ox + sw) / side) + 1):
            for py in range(math.floor(oy / side), math.floor((oy + sh) / side) + 1):
                if (px, py) not in inside:
                    continue
                img = self.small_piece((px, py), zoom, deadline)
                if img is None and (px, py) not in self.pieces:
                    img = self._rough(px, py, side)
                if img is not None:
                    surf.blit(img, (px * side - ox, py * side - oy))

    def _rough(self, px: int, py: int, side: int) -> pygame.Surface:
        """The ground of a piece as a dark shape: the level is all there from the first frame on."""
        n = PIECE // TS
        img = pygame.Surface((n, n), pygame.SRCALPHA)
        for y in range(n):
            for x in range(n):
                tile = self.doc.at((px * n + x, py * n + y))
                if tile is not None and tile["type"] in KINDS:
                    img.set_at((x, y), ROCK)
        return pygame.transform.scale(img, (side, side))

    def _pieces_of_map(self) -> "_Area":
        b = ui.map_bounds(self.doc.map) or pygame.Rect(0, 0, 0, 0)
        b = b.inflate(6 * TS, 6 * TS)
        x0, y0 = b.left // PIECE, b.top // PIECE
        return _Area(x0, y0, (b.right - 1) // PIECE, (b.bottom - 1) // PIECE)

    def piece(self, key: tuple, deadline: float | None = None) -> pygame.Surface | None:
        """PIECE x PIECE px of the level without its sky; None while there is no time to draw it."""
        if key in self.pieces:
            return self.pieces[key]
        if self.version != self.doc.version or (deadline is not None and time.perf_counter() > deadline):
            return None
        assert self.game is not None
        g = self.game
        side = PIECE + 2 * PIECE_MARGIN
        g.frame((side, side))
        g.scroll = [float(key[0] * PIECE - PIECE_MARGIN), float(key[1] * PIECE - PIECE_MARGIN)]
        clouds, g.show_clouds = g.show_clouds, False
        try:
            full = self.renderer.render_level(g)
        finally:
            g.show_clouds = clouds
        img = full.subsurface((PIECE_MARGIN, PIECE_MARGIN, PIECE, PIECE)).copy()
        self.pieces[key] = img if img.get_bounding_rect().w else None
        return self.pieces[key]

    def small_piece(self, key: tuple, zoom: float, deadline: float | None = None) -> pygame.Surface | None:
        if zoom != self._small_zoom:
            self._drop_small()
            self._small_zoom = zoom
        if key in self.small:
            self.small.move_to_end(key)
            return self.small[key]
        raw = self.piece(key, deadline)
        if key not in self.pieces:
            return None
        side = max(1, round(PIECE * zoom))
        img = None if raw is None else pygame.transform.smoothscale(raw, (side, side))
        self.small[key] = img
        self._small_px += side * side
        while self._small_px > SCALED_BUDGET:
            self.small.popitem(last=False)
            self._small_px -= side * side
        return img

    def _forget_small(self, key: tuple) -> None:
        if key in self.small:
            del self.small[key]
            side = max(1, round(PIECE * self._small_zoom))
            self._small_px -= side * side

    def _drop_small(self) -> None:
        self.small.clear()
        self._small_px = 0


class _Area:
    """Pieces x0..x1, y0..y1."""

    def __init__(self, x0: int, y0: int, x1: int, y1: int):
        self.box = (x0, y0, x1, y1)

    def __contains__(self, key: tuple) -> bool:
        x0, y0, x1, y1 = self.box
        return x0 <= key[0] <= x1 and y0 <= key[1] <= y1

    def __iter__(self):
        x0, y0, x1, y1 = self.box
        return ((x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1))


__all__ = ["GAME", "GameLook", "LIVE_ZOOM", "StudioGame"]
