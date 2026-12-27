"""The level as plain tiles, at any zoom: the editor's other look (Tab).

The map is drawn from chunks of CHUNK x CHUNK tiles: each chunk is drawn once at
the map's own size (1 px per world px) and scaled to the zoom once, so a whole
map of 20,000 tiles stays a few hundred blits a frame. An edit redraws only the
chunks it touched. Zooms are multiples of 1/16, so a tile is a whole number of
screen pixels and chunks meet without seams.
"""

from __future__ import annotations

import math
from collections import OrderedDict

import pygame

from tools.editor.ui import TS, scale_image

CHUNK = 16  # tiles per chunk side
CHUNK_PX = CHUNK * TS
SCALED_BUDGET = 48_000_000  # pixels of scaled chunks kept for the current zoom


class WorldView:
    """The map (tiles, offgrid objects, water) drawn in chunks at a zoom.

    `assets` maps a tile type to its images; `skip` names tile types drawn
    elsewhere (the spawners, as their characters); `water_icons[flow]` is the
    image a water tile shows."""

    def __init__(self, tilemap, assets: dict, water_icons: list, skip: tuple = ("spawners",)):
        self.tilemap = tilemap
        self.assets = assets
        self.water_icons = water_icons
        self.skip = set(skip)
        self.raw: dict = {}  # (cx, cy) -> Surface | None at 1 px per world px
        self.scaled: OrderedDict = OrderedDict()  # (cx, cy) -> Surface at self.zoom
        self.scaled_px = 0
        self.zoom: float | None = None
        self._offgrid_index: dict | None = None

    # -- invalidation --
    def invalidate_all(self) -> None:
        self.raw.clear()
        self.scaled.clear()
        self.scaled_px = 0
        self._offgrid_index = None

    def invalidate_tiles(self, tiles) -> None:
        for tx, ty in tiles:
            self._drop((tx // CHUNK, ty // CHUNK))

    def invalidate_px_rect(self, rect: pygame.Rect) -> None:
        """Chunks under a world-px rect (an offgrid tile) and the offgrid index."""
        self._offgrid_index = None
        for cx in range(rect.left // CHUNK_PX, (rect.right - 1) // CHUNK_PX + 1):
            for cy in range(rect.top // CHUNK_PX, (rect.bottom - 1) // CHUNK_PX + 1):
                self._drop((cx, cy))

    def _drop(self, key) -> None:
        self.raw.pop(key, None)
        img = self.scaled.pop(key, None)
        if img is not None:
            self.scaled_px -= img.get_width() * img.get_height()

    # -- building --
    def image(self, tile: dict) -> pygame.Surface | None:
        imgs = self.assets.get(tile["type"])
        if not imgs:
            return None
        v = tile.get("variant", 0)
        return imgs[v] if 0 <= v < len(imgs) else None

    def offgrid_rect(self, tile: dict) -> pygame.Rect | None:
        img = self.image(tile)
        if img is None:
            return None
        return pygame.Rect(int(tile["pos"][0]), int(tile["pos"][1]), img.get_width(), img.get_height())

    def _offgrid_by_chunk(self) -> dict:
        if self._offgrid_index is None:
            index: dict = {}
            for tile in self.tilemap.offgrid_tiles:
                if tile["type"] in self.skip:
                    continue
                r = self.offgrid_rect(tile)
                if r is None:
                    continue
                for cx in range(r.left // CHUNK_PX, (r.right - 1) // CHUNK_PX + 1):
                    for cy in range(r.top // CHUNK_PX, (r.bottom - 1) // CHUNK_PX + 1):
                        index.setdefault((cx, cy), []).append(tile)
            self._offgrid_index = index
        return self._offgrid_index

    def _build(self, key) -> pygame.Surface | None:
        cx, cy = key
        ox, oy = cx * CHUNK_PX, cy * CHUNK_PX
        surf = None

        def canvas():
            nonlocal surf
            if surf is None:
                surf = pygame.Surface((CHUNK_PX, CHUNK_PX), pygame.SRCALPHA)
            return surf

        for tile in self._offgrid_by_chunk().get(key, ()):  # under the grid tiles, as in the game
            img = self.image(tile)
            canvas().blit(img, (int(tile["pos"][0]) - ox, int(tile["pos"][1]) - oy))
        tm, water = self.tilemap.tilemap, self.tilemap.water
        for tx in range(cx * CHUNK, cx * CHUNK + CHUNK):
            for ty in range(cy * CHUNK, cy * CHUNK + CHUNK):
                tile = tm.get(f"{tx};{ty}")
                if tile is not None and tile["type"] not in self.skip:
                    img = self.image(tile)
                    if img is not None:
                        canvas().blit(img, (tx * TS - ox, ty * TS - oy))
                flow = water.get((tx, ty))
                if flow is not None and 0 <= flow < len(self.water_icons):
                    canvas().blit(self.water_icons[flow], (tx * TS - ox, ty * TS - oy))
        return surf

    def chunk(self, key, zoom: float) -> pygame.Surface | None:
        if zoom != self.zoom:
            self.scaled.clear()
            self.scaled_px = 0
            self.zoom = zoom
        if key in self.scaled:
            self.scaled.move_to_end(key)
            return self.scaled[key]
        if key not in self.raw:
            self.raw[key] = self._build(key)
        raw = self.raw[key]
        img = None
        if raw is not None:
            size = round(CHUNK_PX * zoom)
            img = scale_image(raw, (size, size))
            self.scaled_px += size * size
        self.scaled[key] = img
        while self.scaled_px > SCALED_BUDGET and len(self.scaled) > 1:
            _, old = self.scaled.popitem(last=False)
            if old is not None:
                self.scaled_px -= old.get_width() * old.get_height()
        return img

    def render(self, surf: pygame.Surface, cam: tuple, zoom: float) -> None:
        """Draw the map onto `surf` (the viewport) with world px `cam` at its top left."""
        size = round(CHUNK_PX * zoom)
        ox, oy = round(cam[0] * zoom), round(cam[1] * zoom)
        w, h = surf.get_size()
        for cx in range(math.floor(ox / size), math.floor((ox + w) / size) + 1):
            for cy in range(math.floor(oy / size), math.floor((oy + h) / size) + 1):
                img = self.chunk((cx, cy), zoom)
                if img is not None:
                    surf.blit(img, (cx * size - ox, cy * size - oy))
