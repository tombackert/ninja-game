"""Pillars, arches and ruins behind the ground, by world.

Render-only and strictly deterministic: drawn onto ``game.display_2`` behind the
solid tiles (no foreground outline; under water they get its light and tint, in
the dark worlds they are lit by ``compose_lit``).

- **What they look like**: sprites, at one or two pixels per game pixel: a
  Japanese shrine's pillars, torii, garden walls, bamboo fences and clan banners
  on the sky islands (scripts/shrine.py); elsewhere (scripts/ruins.py) sandstone
  with painted bands in the desert, great worn blocks and round gates on Mars,
  marble and coral in the lagoon, basalt with glowing signs in the deep, hewn
  rock and iron in the caves.
- **Anchored to real geometry**: every pillar hangs from a real solid ceiling
  tile (reaching a solid floor tile within 2..10 tiles, or ending broken off
  under wide floating platforms); every ruin rests on a contiguous open-top
  solid platform (``>= 3`` tiles wide). Nothing ever floats, and nothing leans
  on a block that is hit, shoots fire or crumbles away. Where a pillar would
  stand in an archway, something low stands in front of it instead.
- **Opaque**: solid stone and metal, a little softer in contrast than the
  ground, so that clouds never show through and the ground stays in front.
- **Zero simulation RNG**: all placement derives from a pure integer tile hash
  (never touching ``RNGService`` or ``random``).
- **Pre-baked 16x16-tile chunk cache**: each non-empty chunk is baked once for
  each pixel density onto a tight ``SRCALPHA`` surface; empty chunks cache as
  ``None`` so steady-state rendering is just 2-6 cached blits in one
  ``fblits()`` call.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Dict, List, Optional, Tuple

import pygame

from scripts import hd, ruins, shrine
from scripts.tilemap import PHYSICS_TILES

# Game view size in base pixels (matches atmosphere.VIEW_W / VIEW_H)
VIEW_W, VIEW_H = 640, 360
# Tile chunk size for lazy architecture baking (16x16 tiles = 256x256 px)
CHUNK_TILES = 16
# Maximum vertical ceiling-to-floor span for a full support pillar (in tiles)
MAX_PILLAR_SPAN = 10
# Solid blocks that are no ground: nothing stands on them or hangs from them
BLOCK_TILES = frozenset(("crumble", "flamejet", "item_block"))
# Maximum horizontal run walk so huge solid strips stay O(1) per chunk
_MAX_RUN_SCAN = 128

_ChunkCacheEntry = Optional[Tuple[pygame.Surface, int, int]]


def _tile_hash(x: int, y: int, salt: int) -> int:
    """Pure deterministic 16-bit integer hash for tile (x, y); never touches RNG."""
    h = ((x * 83492791) ^ (y * 2654435761) ^ (salt * 97531)) & 0xFFFFFFFF
    h = (h * 2246822519) & 0xFFFFFFFF
    return (h >> 11) & 0xFFFF


@dataclass(frozen=True)
class ArchFeature:
    """Metadata record describing one placed background architectural feature."""

    kind: str  # "pillar_full" | "pillar_broken" | "ruin_wall" | "arch"
    tx0: int
    tx1: int
    ty_top: int  # anchor ceiling tile (pillars) or top open row (walls)
    ty_bot: int  # anchor floor tile (full pillars / walls) or lowest open row (broken pillars)


def _is_solid(tilemap, tx: int, ty: int) -> bool:
    solid_type = getattr(tilemap, "solid_type", None)
    if solid_type is not None:
        return solid_type(tx, ty) is not None
    t = tilemap.tilemap.get(f"{tx};{ty}", {}).get("type")
    return t in PHYSICS_TILES


class BackgroundArchSystem:
    """Chunk-cached biome-aware background ruins, columns and arches.

    Built lazily per 16x16-tile chunk; empty chunks cache as ``None`` so
    rendering only blits the few visible non-empty chunk surfaces onto
    ``game.display_2``.
    """

    def __init__(self, tilemap, world: str = "sky") -> None:
        self.tilemap = tilemap
        self.world = world
        self.tile_count = len(tilemap.tilemap)
        self.water_count = len(getattr(tilemap, "water", None) or ())
        self._chunks: Dict[tuple, _ChunkCacheEntry] = {}
        self._chunk_features: Dict[Tuple[int, int], List[ArchFeature]] = {}

    def stale(self, tilemap, world: str) -> bool:
        """True if the tilemap, world or water layout has changed."""
        return (
            tilemap is not self.tilemap
            or world != self.world
            or len(tilemap.tilemap) != self.tile_count
            or len(getattr(tilemap, "water", None) or ()) != self.water_count
        )

    def _find_horizontal_runs(
        self,
        ty: int,
        x_min: int,
        x_max: int,
        check_dy: int,
        solid_tiles: Optional[dict] = None,
    ) -> List[Tuple[int, int]]:
        """Find contiguous horizontal runs of solid tiles on row ``ty`` whose
        vertical neighbor ``ty + check_dy`` is non-solid, overlapping
        ``[x_min, x_max]``. Walks out to true run endpoints so chunk boundaries
        never alter placement decisions."""
        ty2 = ty + check_dy
        runs: List[Tuple[int, int]] = []
        if solid_tiles is not None:
            x = x_min
            while x <= x_max:
                if (x, ty) not in solid_tiles or (x, ty2) in solid_tiles:
                    x += 1
                    continue
                rx0 = x
                steps = 0
                while steps < _MAX_RUN_SCAN and (rx0 - 1, ty) in solid_tiles and (rx0 - 1, ty2) not in solid_tiles:
                    rx0 -= 1
                    steps += 1
                rx1 = x
                steps = 0
                while steps < _MAX_RUN_SCAN and (rx1 + 1, ty) in solid_tiles and (rx1 + 1, ty2) not in solid_tiles:
                    rx1 += 1
                    steps += 1
                runs.append((rx0, rx1))
                x = rx1 + 1
            return runs

        tm = self.tilemap

        def eligible(tx: int) -> bool:
            return _is_solid(tm, tx, ty) and not _is_solid(tm, tx, ty2)

        x = x_min
        while x <= x_max:
            if not eligible(x):
                x += 1
                continue
            # Walk left to true run start (bounded by _MAX_RUN_SCAN)
            rx0 = x
            steps = 0
            while steps < _MAX_RUN_SCAN and eligible(rx0 - 1):
                rx0 -= 1
                steps += 1
            # Walk right to true run end
            rx1 = x
            steps = 0
            while steps < _MAX_RUN_SCAN and eligible(rx1 + 1):
                rx1 += 1
                steps += 1
            runs.append((rx0, rx1))
            x = rx1 + 1
        return runs

    def _is_ground(self, tx: int, ty: int) -> bool:
        """True if the tile there is ground: a block that is hit, shoots fire or
        crumbles away carries nothing."""
        tm = self.tilemap
        solids = getattr(tm, "_solid_tiles", None)
        tile = solids.get((tx, ty)) if solids is not None else tm.tilemap.get(f"{tx};{ty}")
        return tile is not None and tile["type"] in PHYSICS_TILES and tile["type"] not in BLOCK_TILES

    def _pillars(
        self, ty_top: int, x_min: int, x_max: int, solid_tiles: Optional[dict] = None
    ) -> List[Tuple[int, int, bool]]:
        """The pillars hanging from tile row ``ty_top`` in columns ``x_min`` to
        ``x_max``: (column, the row they end above, if they stand on a floor)."""
        tm = self.tilemap
        bare = getattr(tm, "is_bare", None)  # a boss hall brings its own walls and pillars
        found: List[Tuple[int, int, bool]] = []
        for rx0, rx1 in self._find_horizontal_runs(ty_top, x_min, x_max, check_dy=1, solid_tiles=solid_tiles):
            run_w = rx1 - rx0 + 1
            if run_w < 2:
                continue
            margin = 1 if run_w >= 3 else 0
            px = rx0 + margin
            while px <= rx1 - margin:
                at, px = px, px + 4 + (_tile_hash(px, ty_top, 101) % 4)  # every 4..7 tiles along ceiling/bridge
                if not x_min <= at <= x_max or (bare is not None and bare(at, ty_top + 1)):
                    continue
                if not self._is_ground(at, ty_top):
                    continue
                # Scan downward 2..MAX_PILLAR_SPAN tiles for a solid floor
                floor_ty: Optional[int] = None
                for ty in range(ty_top + 2, ty_top + MAX_PILLAR_SPAN + 1):
                    if (at, ty) in solid_tiles if solid_tiles is not None else _is_solid(tm, at, ty):
                        floor_ty = ty
                        break
                if floor_ty is not None:
                    # Full ceiling-to-floor column
                    if self._is_ground(at, floor_ty):
                        found.append((at, floor_ty, True))
                elif run_w >= 3 and (_tile_hash(at, ty_top, 109) & 0xFF) < 96:
                    # Broken hanging ruin column under a floating platform (3..5 tiles)
                    found.append((at, ty_top + 4 + (_tile_hash(at, ty_top, 113) % 3), False))
        return found

    def _pillar_behind(self, tx0: int, tx1: int, top: int, floor: int, solid_tiles: Optional[dict]) -> bool:
        """True if a pillar would show in an arch over ``tx0`` to ``tx1``, from row ``top`` to its ``floor``."""
        return any(
            bottom > top
            for ty_top in range(floor - MAX_PILLAR_SPAN, floor - 1)
            for _, bottom, _ in self._pillars(ty_top, tx0, tx1, solid_tiles)
        )

    def _build_chunk(self, cx: int, cy: int, density: int = 1) -> _ChunkCacheEntry:
        tm = self.tilemap
        if hasattr(tm, "_ensure_spatial_cache"):
            tm._ensure_spatial_cache()
            solid_tiles: Optional[dict] = tm._solid_tiles
        else:
            solid_tiles = None
        ts = tm.tile_size
        chunk_px = CHUNK_TILES * ts
        x0, y0 = cx * CHUNK_TILES, cy * CHUNK_TILES
        x1, y1 = x0 + CHUNK_TILES - 1, y0 + CHUNK_TILES - 1
        chunk_wx, chunk_wy = x0 * ts, y0 * ts

        world = self.world if self.world in ruins.WORLDS else "sky"
        surf: Optional[pygame.Surface] = None
        features: List[ArchFeature] = []
        bare = getattr(tm, "is_bare", None)  # a boss hall brings its own walls and pillars

        def new_chunk() -> pygame.Surface:
            kind = pygame.Surface if density == 1 else hd.DenseSurface
            return kind((chunk_px * density, chunk_px * density), pygame.SRCALPHA)

        def choose(tiles: int, room: int, pick: int) -> Tuple[str, str, int]:
            return shrine.choose(tiles, room, pick) if world == "sky" else ruins.choose(world, tiles, room, pick)

        def draw_pillar(px: int, ty_top: int, ty_bot: int, whole: bool) -> None:
            assert surf is not None  # the caller made it
            mid = px * ts + ts // 2 - chunk_wx
            top, bottom = (ty_top + 1) * ts - chunk_wy, ty_bot * ts - chunk_wy
            pick = _tile_hash(px, ty_top, 131)
            if world == "sky":
                shrine.pillar(surf, mid, top, bottom, whole, pick, density)
            else:
                ruins.pillar(surf, world, mid, top, bottom, whole, pick, density)

        # 0. Scenery set by hand (map_data["scenery"])
        for sprite, sx, ground in getattr(tm, "scenery", None) or ():
            w, h = shrine.size(sprite)
            left, foot = sx * ts + (ts - w) // 2 - chunk_wx, ground * ts - chunk_wy
            if left < chunk_px and left + w > 0 and foot + 1 - h < chunk_px and foot + 1 > 0:
                if surf is None:
                    surf = new_chunk()
                shrine.stand(surf, sprite, left, w, foot, density)

        # 1. Support Pillars / Columns (hanging from solid ceilings / bridges)
        # Scan up to MAX_PILLAR_SPAN rows above chunk so tall pillars cross seamlessly
        for ty_top in range(y0 - MAX_PILLAR_SPAN, y1 + 1):
            for px, bottom, whole in self._pillars(ty_top, x0 - 1, x1 + 1, solid_tiles):
                if bottom > y0 and (ty_top + 1) <= y1:
                    if surf is None:
                        surf = new_chunk()
                    draw_pillar(px, ty_top, bottom, whole)
                    if x0 <= px <= x1 and y0 <= ty_top + 1 <= y1:
                        name = "pillar_full" if whole else "pillar_broken"
                        features.append(ArchFeature(name, px, px, ty_top, bottom))

        # 2. Ruined walls, archways and landmarks on open-top platforms
        # Scan up to 4 rows below chunk bottom because walls rise 1..3 tiles upward
        for ty_floor in range(y0, y1 + 5):
            floor_runs = self._find_horizontal_runs(ty_floor, x0 - 1, x1 + 1, check_dy=-1, solid_tiles=solid_tiles)
            for rx0, rx1 in floor_runs:
                run_w = rx1 - rx0 + 1
                if run_w < 3:
                    continue
                seg_x = rx0 + (_tile_hash(rx0, ty_floor, 203) % 2 if run_w >= 4 else 0)
                while seg_x <= rx1 - 1:
                    h = _tile_hash(seg_x, ty_floor, 211)
                    seg_w = min(2 + ((h >> 8) % 3), rx1 - seg_x + 1)
                    if seg_w < 2:
                        break
                    # Tasteful ~32% density so parallax and sky breathe
                    if (h & 0xFF) < 82:
                        seg_end = seg_x + seg_w - 1
                        here = seg_end >= x0 - 1 and seg_x <= x1 + 1
                        if here and bare is not None and bare(seg_x, ty_floor - 1):
                            here = False
                        if here and all(self._is_ground(tx, ty_floor) for tx in range(seg_x, seg_end + 1)):
                            # Compute open headroom above every tile in the segment (1..3 tiles)
                            col_heights: List[int] = []
                            for tx in range(seg_x, seg_end + 1):
                                open_h = 1
                                for k in (2, 3):
                                    is_s = (
                                        (tx, ty_floor - k) in solid_tiles
                                        if solid_tiles is not None
                                        else _is_solid(tm, tx, ty_floor - k)
                                    )
                                    if not is_s:
                                        open_h = k
                                    else:
                                        break
                                col_heights.append(open_h)

                            room = min(col_heights)
                            kind, piece, high = choose(seg_w, room, h >> 10)
                            if kind in ("arch", "torii") and self._pillar_behind(
                                seg_x, seg_end, ty_floor - high, ty_floor, solid_tiles
                            ):
                                kind, piece, high = choose(seg_w, 1, h >> 10)  # something low in front of it
                            if ty_floor - high <= y1 and ty_floor >= y0:
                                if surf is None:
                                    surf = new_chunk()
                                left, ground = seg_x * ts - chunk_wx, ty_floor * ts - chunk_wy
                                if world == "sky":
                                    shrine.stand(surf, piece, left, seg_w * ts, ground, density)
                                else:
                                    ruins.stand(surf, world, piece, left, seg_w * ts, ground, density)
                                if x0 <= seg_x <= x1 and y0 <= ty_floor - 1 <= y1:
                                    features.append(ArchFeature(kind, seg_x, seg_end, ty_floor - high, ty_floor))
                        seg_x += seg_w + 2 + ((h >> 6) % 3)
                    else:
                        seg_x += 3 + ((h >> 6) % 3)

        self._chunk_features[(cx, cy)] = features
        if surf is None:
            return None

        bbox = surf.get_bounding_rect()
        if bbox.width <= 0 or bbox.height <= 0:
            return None
        # (to whole game pixels)
        bx, by = bbox.x // density, bbox.y // density
        size = (-(-bbox.right // density) - bx) * density, (-(-bbox.bottom // density) - by) * density
        plain = pygame.Surface if density == 1 else hd.DenseSurface
        cropped = plain(size, pygame.SRCALPHA)
        cropped.blit(surf, (0, 0), (bx * density, by * density, *size))
        return (cropped, chunk_wx + bx, chunk_wy + by)

    def get_chunk(self, cx: int, cy: int, density: int = 1) -> _ChunkCacheEntry:
        """Fetch or lazily build the cached surface entry for chunk ``(cx, cy)`` at
        `density` pixels per game pixel."""
        key = (cx, cy) if density == 1 else (cx, cy, density)
        if key not in self._chunks:
            self._chunks[key] = self._build_chunk(*key)
        return self._chunks[key]

    def chunk_features(self, cx: int, cy: int) -> List[ArchFeature]:
        """Return architectural feature metadata placed in chunk ``(cx, cy)``."""
        key = (cx, cy)
        if key not in self._chunks:
            self._chunks[key] = self._build_chunk(cx, cy)
        return list(self._chunk_features.get(key, ()))

    def render(self, surf: pygame.Surface, offset: Tuple[int, int]) -> None:
        """Blit cached visible background architecture chunks onto ``surf``."""
        ox, oy = int(offset[0]), int(offset[1])
        sw, sh = surf.get_size()
        ts = self.tilemap.tile_size
        chunk_px = CHUNK_TILES * ts
        density = getattr(surf, "density", 1)  # (gpu_renderer.GPUSurface)

        cx0 = math.floor(ox / chunk_px)
        cx1 = math.floor((ox + sw) / chunk_px)
        cy0 = math.floor(oy / chunk_px)
        cy1 = math.floor((oy + sh) / chunk_px)

        blits: List[Tuple[pygame.Surface, Tuple[int, int]]] = []
        for cy in range(cy0, cy1 + 1):
            for cx in range(cx0, cx1 + 1):
                entry = self.get_chunk(cx, cy, density)
                if entry is not None:
                    chunk_surf, wx, wy = entry
                    blits.append((chunk_surf, (wx - ox, wy - oy)))

        if blits:
            surf.fblits(blits)


__all__ = ["BackgroundArchSystem", "ArchFeature", "CHUNK_TILES", "MAX_PILLAR_SPAN"]
