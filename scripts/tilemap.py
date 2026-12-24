import json
import os
import traceback
from collections import OrderedDict
from datetime import datetime

import pygame

from scripts import decor, deep_detail, dressing, gpu_renderer, hd
from scripts.constants import FALL_KILL_DEPTH
from scripts.entities import Enemy, Player
from scripts.logger import get_logger
from scripts.settings import settings
from scripts.utils import Animation
from scripts.water import WaterRenderer, water_from_rows, water_to_rows

log = get_logger("tilemap")

# The neighbors an autotile joins up with: right, left, above, below
AUTOTILE_SIDES = ((1, 0), (-1, 0), (0, -1), (0, 1))
# Autotile variant for each set of same-type neighbors (sorted offsets), all 16.
# Variants 0-8 are the corners, edges and inside of a block at least 2 tiles
# thick; shapes 1 tile thin have no art of their own and take the closest look.
AUTOTILE_MAP = {
    tuple(sorted([(1, 0), (0, 1)])): 0,
    tuple(sorted([(1, 0), (0, 1), (-1, 0)])): 1,
    tuple(sorted([(-1, 0), (0, 1)])): 2,
    tuple(sorted([(-1, 0), (0, -1), (0, 1)])): 3,
    tuple(sorted([(-1, 0), (0, -1)])): 4,
    tuple(sorted([(-1, 0), (0, -1), (1, 0)])): 5,
    tuple(sorted([(1, 0), (0, -1)])): 6,
    tuple(sorted([(1, 0), (0, -1), (0, 1)])): 7,
    tuple(sorted([(1, 0), (-1, 0), (0, 1), (0, -1)])): 8,
    # 1 tile thin: a lone block or a platform shows its top edge, ...
    (): 1,
    tuple(sorted([(1, 0), (-1, 0)])): 1,
    ((1, 0),): 0,
    ((-1, 0),): 2,
    # ... a pillar its top edge, then its left edge down to its bottom
    ((0, 1),): 1,
    tuple(sorted([(0, -1), (0, 1)])): 7,
    ((0, -1),): 5,
}


def autotile_variant(neighbors) -> int:
    """Autotile variant for a tile whose same-type neighbors are `neighbors` (offsets)."""
    return AUTOTILE_MAP[tuple(sorted(neighbors))]


NEIGHBOR_OFFSET = [
    (-1, 0),
    (-1, -1),
    (0, -1),
    (1, -1),
    (1, 0),
    (0, 0),
    (-1, 1),
    (0, 1),
    (1, 1),
]
# Solid tiles (crumble/flamejet: hazards.py, item_block: item_blocks.py)
PHYSICS_TILES = {"grass", "stone", "sand", "mars", "reef", "wreck", "crumble", "flamejet", "item_block"}
AUTOTILE_TILES = {"grass", "stone", "sand", "mars", "reef", "wreck"}
# The flag and the checkpoint: drawn alive by scripts/banners.py, on the grid or offgrid
BANNER_TILES = {"flag", "checkpoint"}
# Drawn dynamically (HazardSystem.render, banners.py) rather than baked into static chunks
DYNAMIC_TILES = {"moving_platform", "sawblade", "spring"} | BANNER_TILES

# Share (of 256) of the autotiles' flat insides that get a detail overlay
DETAIL_SHARE = 110
# Share (of 256) of those details that are a rare find (a bone, a shell, ore)
RARE_SHARE = 8
# The detail overlays by tile type, loaded lazily per tileset (Tilemap.tile_detail_for)
_DETAILS: dict = {}


def detail_hash(x: int, y: int) -> int:
    """Stable pseudo-random 16-bit number for tile (x, y): the low byte decides
    whether the tile gets a detail, the high byte which one."""
    h = ((x * 73856093) ^ (y * 19349663)) & 0xFFFFFFFF
    h = (h * 2654435761) & 0xFFFFFFFF
    return (h >> 13) & 0xFFFF


# Decor that maps used to place by hand (tiles/decor, tiles/large_decor). All
# decor is planned from the tiles now (scripts/decor.py), so a map that still
# holds some (an old save) loads without it.
HAND_DECOR = frozenset(("decor", "large_decor"))


def drop_hand_decor(tilemap: dict, offgrid: list) -> None:
    """Take the hand-placed decor out of a map's tiles, in place."""
    if tilemap:
        hand = HAND_DECOR
        bad = [k for k, t in tilemap.items() if t["type"] in hand]
        for key in bad:
            del tilemap[key]
    if offgrid and any(t.get("type") in HAND_DECOR for t in offgrid):
        offgrid[:] = [t for t in offgrid if t.get("type") not in HAND_DECOR]


class Tilemap:
    # Safe class defaults so tests creating Tilemap.__new__(Tilemap) work cleanly
    _spatial_valid: bool = False
    _spatial_version: int = 0
    _spatial_len: int = -1
    _spatial_tilemap_id: int = -1
    _spatial_ts: int = -1
    _chunk_dress = None
    _deep = None  # strata and multi-tile features in deep ground (scripts/deep_detail.py)
    _chunk_ts: int = -1
    _chunk_tilemap_id: int = -1
    _chunk_tile_len: int = -1
    _chunk_assets_id: int = -1
    _offgrid_cache_id: int = -1
    _offgrid_cache_len: int = -1
    _offgrid_chunk_px: int = -1
    _offgrid_max_w: int = 64
    _offgrid_max_h: int = 64
    _max_solid_y: int | None = None
    _min_solid_x: int | None = None
    boss = None
    scenery: list = []
    barriers: dict[tuple[int, int], dict] = {}

    def __init__(self, game, tile_size=16):
        self.game = game
        self.level = settings.get_selected_editor_level()
        self.tile_size = tile_size
        self.tilemap = {}
        self.offgrid_tiles = []
        # Water layer (see scripts/water.py): (tx, ty) -> flow
        self.water = {}
        self._water_renderer = None
        # Detail overlays for the autotiles' insides (tile_detail), loaded on first render
        self._details = None
        # Intended route for the planner (map_data.route, tools/worlds/mapfile.py): rows
        # kept as loaded so a save in the editor writes them back unchanged
        self.route = []
        self.hints = []  # control hints of the tutorial levels (scripts/hints.py)
        self.boss = None  # the level's boss and his hall (scripts/boss.py)
        self.scenery = []  # [sprite of data/images/shrine/, column, ground row]: torii along a path
        self.barriers = {}  # tiles made solid for a while (set_barrier)
        self._dress = None  # depth shading and edge dressing (scripts/dressing.py), planned on render
        self._dress_n = -1  # tile count it was planned for: an edit in the editor plans again
        self._deep = None  # strata and multi-tile features in deep ground, planned with _dress
        # A fall ends here (px, see kill_line): None until a map is loaded
        self.kill_y = None
        self.enemies = []
        self.players = []
        self.meta_data = {}
        # Current save schema version
        self.version = 2
        # Cache for tile type counts (recomputed on perf overlay rebuild cycles)
        self._cached_type_counts = None  # type: ignore[assignment]
        # Map file in memory and the tiles extract() removed from it since,
        # so a respawn can restore the level without reading the file again
        self.loaded_path = None
        self._extracted = []
        # Integer-keyed spatial caches for fast collision/solid queries (rebuilt lazily)
        self._tile_grid: dict[tuple[int, int], dict] = {}
        self._solid_tiles: dict[tuple[int, int], dict] = {}
        self._solid_rects: dict[tuple[int, int], pygame.Rect] = {}
        self._by_type: dict[str, dict[str, dict]] = {}
        self._type_counts: dict[str, int] = {}
        self._max_solid_y: int | None = None
        self._min_solid_x: int | None = None
        self._rects_around_cache: dict[tuple[int, int], tuple[pygame.Rect, ...]] = {}
        self._spatial_valid: bool = False
        self._spatial_len: int = -1
        self._spatial_tilemap_id: int = -1
        self._spatial_ts: int = -1
        # Chunked render cache (8x8-tile SRCALPHA surfaces, true LRU) & spatial offgrid index
        self._render_chunks: OrderedDict[tuple[int, ...], tuple] = OrderedDict()
        self._chunk_dress = None
        self._chunk_ts: int = -1
        self._chunk_tilemap_id: int = -1
        self._chunk_tile_len: int = -1
        self._chunk_assets_id: int = -1
        self._offgrid_chunks: dict[tuple[int, int], list[tuple[int, dict]]] = {}
        self._offgrid_cache_id: int = -1
        self._offgrid_cache_len: int = -1
        self._offgrid_chunk_px: int = -1
        self._offgrid_max_w: int = 64
        self._offgrid_max_h: int = 64
        self.save_dir = "data/saves"
        os.makedirs(self.save_dir, exist_ok=True)  # another process may make it at the same time

    def invalidate_spatial_cache(self) -> None:
        """Mark the integer-keyed spatial collision and render caches dirty."""
        self._spatial_valid = False
        self._spatial_version = getattr(self, "_spatial_version", 0) + 1
        self._rects_around_cache = {}
        self._render_chunks = OrderedDict()
        self._offgrid_chunks = {}
        self._offgrid_cache_len = -1
        if hasattr(self, "_decor_plans"):
            self._decor_plans: dict = {}

    def invalidate_render_cache(self) -> None:
        """Drop cached tilemap render chunks and offgrid spatial buckets."""
        self._render_chunks = OrderedDict()
        self._offgrid_chunks = {}
        self._offgrid_cache_len = -1

    def _rebuild_spatial_cache(self) -> None:
        """Build integer-tuple lookup tables and non-bulk per-type index in a single pass."""
        ts = self.tile_size
        tile_grid: dict[tuple[int, int], dict] = {}
        solid_tiles: dict[tuple[int, int], dict] = {}
        by_type: dict[str, dict[str, dict]] = {}
        type_counts: dict[str, int] = {}
        phys = PHYSICS_TILES
        bulk = AUTOTILE_TILES
        max_solid_y: int | None = None
        min_solid_x: int | None = None
        for loc, tile in self.tilemap.items():
            pos = tile["pos"]
            px, py = pos[0], pos[1]
            xy = (px, py)
            tile_grid[xy] = tile
            ttype = tile["type"]
            type_counts[ttype] = type_counts.get(ttype, 0) + 1
            if ttype not in bulk:
                bucket = by_type.get(ttype)
                if bucket is None:
                    by_type[ttype] = {loc: tile}
                else:
                    bucket[loc] = tile
            if ttype in phys:
                solid_tiles[xy] = tile
                if max_solid_y is None or py > max_solid_y:
                    max_solid_y = py
                if min_solid_x is None or px < min_solid_x:
                    min_solid_x = px
        solid_tiles.update(self.barriers)
        self._tile_grid = tile_grid
        self._solid_tiles = solid_tiles
        self._solid_rects = {}
        self._by_type = by_type
        self._type_counts = type_counts
        self._max_solid_y = max_solid_y
        self._min_solid_x = min_solid_x
        self._rects_around_cache = {}
        self._render_chunks = OrderedDict()
        self._spatial_valid = True
        self._spatial_version = getattr(self, "_spatial_version", 0) + 1
        self._spatial_len = len(self.tilemap)
        self._spatial_tilemap_id = id(self.tilemap)
        self._spatial_ts = ts

    def _ensure_spatial_cache(self) -> None:
        if (
            not self._spatial_valid
            or self._spatial_len != len(self.tilemap)
            or self._spatial_tilemap_id != id(self.tilemap)
            or self._spatial_ts != self.tile_size
        ):
            self._rebuild_spatial_cache()

    def tiles_of_type(self, *types: str):
        """Iterate grid tiles matching any of `types` in insertion order."""
        self._ensure_spatial_cache()
        by_type = self._by_type
        bulk = AUTOTILE_TILES
        for t in types:
            if t in bulk:
                for tile in self.tilemap.values():
                    if tile["type"] == t:
                        yield tile
            else:
                bucket = by_type.get(t)
                if bucket:
                    yield from bucket.values()

    def _invalidate_chunks_for_tile(self, tx: int, ty: int) -> None:
        """Drop cached render chunks affected by a tile edit at (tx, ty)."""
        chunks = getattr(self, "_render_chunks", None)
        if not chunks:
            return
        cx = tx // 8
        cy = ty // 8
        chunks.pop((cx, cy), None)
        # Top/under dressing and oversized sprites can cross into adjacent chunks
        rem_y = ty & 7
        if rem_y == 0:
            chunks.pop((cx, cy - 1), None)
        elif rem_y >= 6:
            chunks.pop((cx, cy + 1), None)
        if (tx & 7) >= 6:
            chunks.pop((cx + 1, cy), None)
            if rem_y >= 6:
                chunks.pop((cx + 1, cy + 1), None)

    def _cache_remove_tile(self, tile: dict, loc: str | None = None) -> None:
        if not self._spatial_valid:
            return
        pos = tile["pos"]
        xy = (pos[0], pos[1])
        self._tile_grid.pop(xy, None)
        ttype = tile["type"]
        cnt = self._type_counts.get(ttype, 0)
        if cnt > 1:
            self._type_counts[ttype] = cnt - 1
        elif cnt == 1:
            self._type_counts.pop(ttype, None)
        if ttype not in AUTOTILE_TILES:
            bucket = self._by_type.get(ttype)
            if bucket is not None:
                if loc is None:
                    loc = f"{pos[0]};{pos[1]}"
                bucket.pop(loc, None)
        if xy in self._solid_tiles:
            self._solid_tiles.pop(xy, None)
            self._solid_rects.pop(xy, None)
            if pos[1] == self._max_solid_y:
                self._max_solid_y = max((y for _, y in self._solid_tiles), default=None)
            if pos[0] == self._min_solid_x:
                self._min_solid_x = min((x for x, _ in self._solid_tiles), default=None)
            tx, ty = xy
            cache = self._rects_around_cache
            for dx, dy in NEIGHBOR_OFFSET:
                cache.pop((tx - dx, ty - dy), None)
        self._invalidate_chunks_for_tile(pos[0], pos[1])
        self._spatial_len = len(self.tilemap)

    def _cache_add_tile(self, tile: dict, loc: str | None = None) -> None:
        if not self._spatial_valid:
            return
        pos = tile["pos"]
        xy = (pos[0], pos[1])
        self._tile_grid[xy] = tile
        ttype = tile["type"]
        self._type_counts[ttype] = self._type_counts.get(ttype, 0) + 1
        if ttype not in AUTOTILE_TILES:
            if loc is None:
                loc = f"{pos[0]};{pos[1]}"
            bucket = self._by_type.get(ttype)
            if bucket is None:
                self._by_type[ttype] = {loc: tile}
            else:
                bucket[loc] = tile
        if ttype in PHYSICS_TILES:
            self._solid_tiles[xy] = tile
            self._solid_rects.pop(xy, None)
            if self._max_solid_y is None or pos[1] > self._max_solid_y:
                self._max_solid_y = pos[1]
            if self._min_solid_x is None or pos[0] < self._min_solid_x:
                self._min_solid_x = pos[0]
            tx, ty = xy
            cache = self._rects_around_cache
            for dx, dy in NEIGHBOR_OFFSET:
                cache.pop((tx - dx, ty - dy), None)
        self._invalidate_chunks_for_tile(pos[0], pos[1])
        self._spatial_len = len(self.tilemap)

    def set_barrier(self, cells, solid: bool) -> None:
        """Make air tiles solid, or air again, without a tile of the map: the
        gates of a boss's hall (scripts/boss.py), which draws them itself."""
        self._ensure_spatial_cache()
        for x, y in cells:
            if solid:
                self.barriers[(x, y)] = self._solid_tiles[(x, y)] = {"type": "stone", "variant": 0, "pos": [x, y]}
            elif self.barriers.pop((x, y), None) is not None:
                self._solid_tiles.pop((x, y), None)
            self._solid_rects.pop((x, y), None)
            for dx, dy in NEIGHBOR_OFFSET:
                self._rects_around_cache.pop((x - dx, y - dy), None)

    def is_bare(self, x: int, y: int) -> bool:
        """Tile (x, y) is set by hand and stays free of the decor that grows by
        itself: a boss's hall (scripts/shrine_hall.py), the scenery's places."""
        if self.boss:
            x0, y0, x1, y1 = self.boss["arena"]
            if x0 - 3 <= x <= x1 + 3 and y0 - 7 <= y <= y1 + 1:
                return True
        return any(abs(x - sx) <= 2 and sy - 5 <= y <= sy for _, sx, sy in self.scenery)

    def extract(self, id_pairs, keep=False):
        pairs = set(id_pairs)
        if not pairs:
            return []
        types = {p[0] for p in pairs}
        matches = []
        offgrid = self.offgrid_tiles
        if offgrid:
            if keep:
                for tile in offgrid:
                    if (tile["type"], tile["variant"]) in pairs:
                        matches.append(tile.copy())
            else:
                kept = []
                removed_any = False
                extracted = self._extracted
                for tile in offgrid:
                    if (tile["type"], tile["variant"]) in pairs:
                        matches.append(tile.copy())
                        extracted.append((None, tile))
                        removed_any = True
                    else:
                        kept.append(tile)
                if removed_any:
                    offgrid[:] = kept
                    self._offgrid_chunks = {}
                    self._offgrid_cache_len = -1

        self._ensure_spatial_cache()
        by_type = self._by_type
        type_counts = self._type_counts
        ts = self.tile_size
        if len(types) == 1:
            only_type = next(iter(types))
            if not type_counts.get(only_type):
                return matches
            if only_type not in AUTOTILE_TILES:
                bucket = by_type.get(only_type)
                if not bucket:
                    return matches
                candidates = list(bucket.items())
            else:
                candidates = list(self.tilemap.items())
        else:
            if not any(type_counts.get(t) for t in types):
                return matches
            candidates = list(self.tilemap.items())

        tm = self.tilemap
        extracted = self._extracted
        for loc, tile in candidates:
            if (tile["type"], tile["variant"]) in pairs:
                copied = tile.copy()
                p = copied["pos"]
                copied["pos"] = [p[0] * ts, p[1] * ts]
                matches.append(copied)
                if not keep:
                    del tm[loc]
                    extracted.append((loc, tile))
                    self._cache_remove_tile(tile, loc)

        return matches

    def restore_extracted(self):
        """Put back every tile extract() removed since load(), as a reload would."""
        # In removal order, so extracting again yields the same order (entity IDs)
        restored_offgrid = False
        for loc, tile in self._extracted:
            if loc is None:
                self.offgrid_tiles.append(tile)
                restored_offgrid = True
            else:
                self.tilemap[loc] = tile
                self._cache_add_tile(tile, loc)
        if restored_offgrid:
            self._offgrid_chunks = {}
            self._offgrid_cache_len = -1
        self._extracted = []

    def tiles_around(self, pos):
        self._ensure_spatial_cache()
        grid = self._tile_grid
        ts = self.tile_size
        tx = int(pos[0] // ts)
        ty = int(pos[1] // ts)
        tiles = []
        for dx, dy in NEIGHBOR_OFFSET:
            tile = grid.get((tx + dx, ty + dy))
            if tile is not None:
                tiles.append(tile)
        return tiles

    def save(self, path):
        game_state = self.to_json()
        try:
            with open(path, "w") as f:
                # compact: indentation alone made big maps several MB
                json.dump(game_state, f, separators=(",", ":"))
            log.info("Game saved", path)
            return True
        except Exception as e:
            log.error("Error saving tilemap", e)
            return False

    def to_json(self) -> dict:
        """The map as `save` writes it (meta, entities, map data with water and route)."""
        game_state = {}

        meta_data = self.meta_data.copy()
        if not meta_data:
            meta_data = {
                "map": self.level,
                "timer": {
                    "current_time": "00:00:00",
                    "start_time": "00:00:00",
                },
            }

        entity_data = {
            "players": [
                {
                    "id": player.id,
                    "pos": player.pos,
                    "velocity": player.velocity,
                    "air_time": player.air_time,
                    "action": player.action,
                    "flip": player.flip,
                    "alive": player.alive,
                    # Write new canonical key 'lives' (legacy 'lifes' supported on load)
                    "lives": getattr(player, "lives", getattr(player, "lifes", 0)),
                    "respawn_pos": player.respawn_pos,
                }
                for player in self.players
            ],
            "enemies": [
                {
                    "id": enemy.id,
                    "pos": enemy.pos,
                    "velocity": enemy.velocity,
                    "alive": enemy.alive,
                }
                for enemy in self.enemies
            ],
        }

        tilemap_data = {
            "tilemap": self.tilemap,
            "tile_size": self.tile_size,
            "offgrid": self.offgrid_tiles,
        }
        if self.water:
            tilemap_data["water"] = water_to_rows(self.water)
        if self.route:
            tilemap_data["route"] = self.route
        if self.hints:
            tilemap_data["hints"] = self.hints
        if self.boss:
            tilemap_data["boss"] = self.boss
        if self.scenery:
            tilemap_data["scenery"] = self.scenery
        # Persist version inside meta_data for forward detection
        meta_data["version"] = self.version
        game_state["meta_data"] = meta_data
        game_state["entities_data"] = entity_data
        game_state["map_data"] = tilemap_data
        return game_state

    def _migrate(self, data: dict) -> dict:
        """Migrate legacy save data in-place returning upgraded dict.

        Supported migrations:
          - v1 -> v2: inject meta_data.version, ensure players use 'lives' key
        """
        meta = data.get("meta_data") or {}
        detected_version = meta.get("version", 1)
        if detected_version == 1:
            # Add lives key if only legacy 'lifes' present
            entities_data = data.get("entities_data", {})
            for p in entities_data.get("players", []):
                if "lives" not in p and "lifes" in p:
                    p["lives"] = p["lifes"]
            meta["version"] = 2
            data["meta_data"] = meta
            detected_version = 2
        # Future migrations would chain here.
        return data

    def load(self, path, load_entities=True):
        try:
            with open(path, "r") as f:
                data = json.load(f)

            # Perform schema migrations
            data = self._migrate(data)

            self.meta_data = data.get("meta_data", {})
            self.version = self.meta_data.get("version", 1)
            self.level = self.meta_data.get("map", self.level)

            map_data = data.get("map_data", data)
            self.tilemap = map_data["tilemap"]
            self.tile_size = map_data["tile_size"]
            self.offgrid_tiles = map_data["offgrid"]
            drop_hand_decor(self.tilemap, self.offgrid_tiles)
            self.water = water_from_rows(map_data.get("water", []))
            self.route = map_data.get("route", [])
            self.hints = map_data.get("hints", [])
            self.boss = map_data.get("boss")
            self.scenery = map_data.get("scenery", [])
            self.barriers = {}
            self._dress = None
            self._water_renderer = None
            self._extracted = []
            self._offgrid_chunks = {}
            self._offgrid_cache_len = -1
            self.loaded_path = path
            self._rebuild_spatial_cache()
            self.kill_y = self.kill_line()

            self.players = []
            self.enemies = []

            if load_entities:
                entities_data = data.get("entities_data", {})

                for player_data in entities_data.get("players", []):
                    # Backward compatibility: accept 'lifes' or 'lives'. Prefer 'lives'.
                    lives_value = player_data.get("lives", player_data.get("lifes", 3))
                    player = Player(
                        self.game,
                        player_data["pos"],
                        (8, 15),
                        player_data["id"],
                        lives=lives_value,
                        respawn_pos=player_data["respawn_pos"],
                    )
                    player.velocity = player_data.get("velocity", [0, 0])
                    player.air_time = player_data.get("air_time", 0)
                    player.action = player_data.get("action", "idle")
                    player.flip = player_data.get("flip", False)
                    player.alive = player_data.get("alive", True)
                    player.respawn_pos = player_data.get("respawn_pos", [0, 0])
                    self.players.append(player)

                for enemy_data in entities_data.get("enemies", []):
                    enemy = Enemy(self.game, enemy_data["pos"], (8, 15), enemy_data["id"])
                    enemy.velocity = enemy_data.get("velocity", [0, 0])
                    enemy.alive = enemy_data.get("alive", True)
                    self.enemies.append(enemy)

            # print(f"Tilemap loaded from {path}")
            # Precompute immutable type counts for performance HUD (done once per level load)
            try:
                self._cached_type_counts = self._recompute_type_counts()
            except Exception:
                pass
        except Exception as e:
            traceback.print_exc()
            log.error("Error while loading Tilemap", e)

    def solid_check(self, pos):
        self._ensure_spatial_cache()
        ts = self.tile_size
        return self._solid_tiles.get((int(pos[0] // ts), int(pos[1] // ts)))

    def water_at(self, pos):
        """Flow of the water at pixel `pos` (0 still, 1-4 a current), None if dry."""
        return self.water.get((int(pos[0] // self.tile_size), int(pos[1] // self.tile_size)))

    def physics_rects_around(self, pos):
        if (
            not self._spatial_valid
            or self._spatial_len != len(self.tilemap)
            or self._spatial_tilemap_id != id(self.tilemap)
            or self._spatial_ts != self.tile_size
        ):
            self._rebuild_spatial_cache()
        ts = self.tile_size
        key = (int(pos[0] // ts), int(pos[1] // ts))
        cached = self._rects_around_cache.get(key)
        if cached is not None:
            return cached
        solid_tiles = self._solid_tiles
        solid_rects = self._solid_rects
        tx, ty = key
        rects_list = []
        for dx, dy in NEIGHBOR_OFFSET:
            nxy = (tx + dx, ty + dy)
            r = solid_rects.get(nxy)
            if r is None:
                if nxy not in solid_tiles:
                    continue
                r = pygame.Rect(nxy[0] * ts, nxy[1] * ts, ts, ts)
                solid_rects[nxy] = r
            rects_list.append(r)
        rects = tuple(rects_list)
        self._rects_around_cache[key] = rects
        return rects

    def autotile(self):
        tilemap = self.tilemap
        for tile in tilemap.values():
            ttype = tile["type"]
            if ttype not in AUTOTILE_TILES:
                continue
            x, y = tile["pos"]
            neighbors = [
                (dx, dy)
                for dx, dy in AUTOTILE_SIDES
                if (n := tilemap.get(f"{x + dx};{y + dy}")) is not None and n["type"] == ttype
            ]
            tile["variant"] = autotile_variant(neighbors)
        self._dress = None
        self._render_chunks = OrderedDict()

    @staticmethod
    def _load_detail_strip(rel: str) -> list:
        from scripts.asset_manager import AssetManager

        try:
            sheet = AssetManager.get().get_image(rel)
        except (FileNotFoundError, OSError, pygame.error):
            return []
        size = sheet.get_height()
        out = []
        for n in range(sheet.get_width() // size):
            frame = sheet.subsurface((n * size, 0, size, size)).copy()
            frame.set_colorkey((0, 0, 0))
            out.append(frame)
        return out

    @classmethod
    def preload_tile_detail(cls, kind: str):
        """Load detail overlays for a single autotile type (cached session-wide)."""
        if kind not in AUTOTILE_TILES:
            return None
        if kind not in _DETAILS:
            common = cls._load_detail_strip(f"tile_detail/{kind}.png")
            _DETAILS[kind] = (common, cls._load_detail_strip(f"tile_detail/{kind}-rare.png")) if common else None
        return _DETAILS[kind]

    def tile_detail_for(self, kind: str):
        """Detail overlays (common, rare) for `kind`, loaded lazily per tileset."""
        return self.preload_tile_detail(kind)

    def tile_detail(self):
        """Overlays for the flat insides of autotiles (tools/gen_tile_detail.py),
        by tile type: (common overlays, rare finds). Loads any remaining sets."""
        if self._details is None:
            for kind in AUTOTILE_TILES:
                self.preload_tile_detail(kind)
            self._details = {k: v for k, v in _DETAILS.items() if v is not None}
        return self._details

    def _ensure_offgrid_chunks(self, chunk_px: int) -> dict:
        offgrid = self.offgrid_tiles
        if (
            self._offgrid_cache_id != id(offgrid)
            or self._offgrid_cache_len != len(offgrid)
            or self._offgrid_chunk_px != chunk_px
        ):
            buckets: dict[tuple[int, int], list[tuple[int, dict]]] = {}
            for idx, tile in enumerate(offgrid):
                pos = tile["pos"]
                key = (int(pos[0]) // chunk_px, int(pos[1]) // chunk_px)
                bucket = buckets.get(key)
                if bucket is None:
                    buckets[key] = [(idx, tile)]
                else:
                    bucket.append((idx, tile))
            self._offgrid_chunks = buckets
            self._offgrid_cache_id = id(offgrid)
            self._offgrid_cache_len = len(offgrid)
            self._offgrid_chunk_px = chunk_px
        return self._offgrid_chunks

    def _build_render_chunk(self, cx: int, cy: int, dress, density: int = 1) -> tuple:
        """Compose a chunk's still tiles and sprites into one image, `density`
        pixels per game pixel (HD graphics: from the twins of the art)."""
        ts = self.tile_size
        chunk_px = 8 * ts
        x0 = cx * 8
        y0 = cy * 8
        x1 = x0 + 8
        y1 = y0 + 8
        tile_grid = self._tile_grid
        assets_get = self.game.assets.get
        csurf = None
        watch = []
        has_anim = False
        autotiles = AUTOTILE_TILES
        dress_get = dress.get
        shaded = dressing.shaded
        deep = self._deep
        deep_get = deep.get if deep is not None and deep.dresser is dress and deep.tile_grid is tile_grid else None
        deep_lit = deep_detail.lit

        def art(img: pygame.Surface) -> pygame.Surface:
            return img if density == 1 else hd.twin(img)

        def new_chunk() -> pygame.Surface:
            kind = pygame.Surface if density == 1 else hd.DenseSurface
            return kind((chunk_px * density, chunk_px * density), pygame.SRCALPHA)

        for x in range(x0 - 2, x1):
            in_x = x >= x0
            for y in range(y0 - 2, y1 + 1):
                tile = tile_grid.get((x, y))
                if tile is None:
                    continue
                ttype = tile["type"]
                if ttype in DYNAMIC_TILES:
                    continue
                variant = tile["variant"]
                asset = assets_get(ttype)
                if asset is None:
                    if in_x and y >= y0 - 1:
                        log.warn(f"Missing asset for tile type {ttype}")
                    continue
                if type(asset) is list:
                    if 0 <= variant < len(asset):
                        image = asset[variant]
                    else:
                        if in_x and y >= y0 - 1:
                            log.warn(f"Variant index {variant} out of bounds for tile type {ttype}")
                        continue
                elif isinstance(asset, pygame.Surface):
                    image = asset
                elif isinstance(asset, Animation):
                    frame = asset.get_current_frame()
                    if isinstance(frame, pygame.Surface):
                        image = frame
                    else:
                        if in_x and y >= y0 - 1:
                            log.warn(f"Animation frame not Surface for tile type {ttype}")
                        continue
                else:
                    if in_x and y >= y0 - 1:
                        log.warn(f"Unexpected asset type for tile type {ttype}: {type(asset)}")
                    continue

                px = (tile["pos"][0] - x0) * ts
                py = (tile["pos"][1] - y0) * ts
                iw, ih = image.get_size()
                base_vis = px + iw > 0 and px < chunk_px and py + ih > 0 and py < chunk_px
                if not base_vis:
                    continue
                d = dress_get(x, y)
                if ttype == "crumble":
                    watch.append((tile, variant))
                if isinstance(asset, Animation):
                    has_anim = True
                if csurf is None:
                    csurf = new_chunk()
                at = (px * density, py * density)
                if d is not None and d[0] is not None and iw == ts and ih == ts:
                    csurf.blit(shaded(art(image), d[0]), at)
                else:
                    csurf.blit(art(image), at)
                if variant == 8 and ttype in autotiles:
                    corners = d[0] if d is not None else None
                    deep_hit = deep_get(x, y, ttype) if deep_get is not None else None
                    piece = None
                    if deep_hit is not None:
                        strata, piece = deep_hit
                        strata = deep_lit(art(strata), corners, fade=True) if strata is not None else None
                        if strata is not None:
                            csurf.blit(strata, at)
                        if piece is not None:  # a feature replaces the tile's small detail
                            csurf.blit(deep_lit(art(piece), corners), at)
                    pair = self.tile_detail_for(ttype) if piece is None else None
                    if pair is not None:
                        h = detail_hash(x, y)
                        if h & 0xFF < DETAIL_SHARE:
                            common, rare = pair
                            pick = h >> 8
                            frames = rare if rare and pick < RARE_SHARE else common
                            frame = frames[pick % len(frames)]
                            csurf.blit(shaded(art(frame), d[0] if d is not None else None), at)

        # The small sprites standing on and hanging under the ground (scripts/decor.py);
        # trees, crystals, torches and lanterns live (scripts/living_decor.py).
        # Small sprites reach at most 1 tile (`ts`) beyond their ground tile.
        wx0, wy0 = x0 * ts, y0 * ts
        plan = decor.plan_for(self, decor.world_of(self))
        if isinstance(plan, decor.DecorPlan):
            props = plan.props_in(wx0, wy0, wx0 + chunk_px, wy0 + chunk_px, reach=ts)
        else:
            props = plan.props_in(wx0, wy0, wx0 + chunk_px, wy0 + chunk_px)
        for prop in props:
            if prop.kind in decor.LIVING:
                continue
            sprite = decor.sprite(prop)
            if sprite is None:
                continue
            if csurf is None:
                csurf = new_chunk()
            csurf.blit(art(sprite), ((prop.x - wx0) * density, (prop.y - wy0) * density))

        if density != 1 and csurf is not None and (ctx := gpu_renderer.context()) is not None:
            csurf = ctx.uploaded(csurf)
        entry = (csurf, tuple(watch), has_anim)
        chunks = self._render_chunks
        key = (cx, cy) if density == 1 else (cx, cy, density)
        if key in chunks:
            chunks.move_to_end(key)
        elif len(chunks) >= 48:
            chunks.popitem(last=False)
        chunks[key] = entry
        return entry

    def render(self, surf, offset=(0, 0)):
        ts = self.tile_size
        chunk_px = 8 * ts
        offgrid_chunk_px = 16 * ts
        ox, oy = offset[0], offset[1]
        sw, sh = surf.get_size()
        density = getattr(surf, "density", 1)  # (gpu_renderer.GPUSurface)

        offgrid = self.offgrid_tiles
        if offgrid:
            if len(offgrid) <= 32:
                for tile in offgrid:
                    if tile["type"] in BANNER_TILES:
                        continue
                    image = self.get_image(tile)
                    if image:
                        surf.blit(image, (tile["pos"][0] - ox, tile["pos"][1] - oy))
            else:
                buckets = self._ensure_offgrid_chunks(offgrid_chunk_px)
                max_w = self._offgrid_max_w
                max_h = self._offgrid_max_h
                min_x = ox - max_w
                max_x = ox + sw
                min_y = oy - max_h
                max_y = oy + sh
                bx0 = int(min_x // offgrid_chunk_px)
                bx1 = int(max_x // offgrid_chunk_px)
                by0 = int(min_y // offgrid_chunk_px)
                by1 = int(max_y // offgrid_chunk_px)
                visible = []
                for bx in range(bx0, bx1 + 1):
                    for by in range(by0, by1 + 1):
                        bucket = buckets.get((bx, by))
                        if bucket:
                            for idx, tile in bucket:
                                tx_px, ty_px = tile["pos"]
                                if min_x <= tx_px < max_x and min_y <= ty_px < max_y:
                                    visible.append((idx, tile))
                if visible:
                    if len(visible) > 1:
                        visible.sort(key=lambda item: item[0])
                    get_image = self.get_image
                    blit = surf.blit
                    for _idx, tile in visible:
                        if tile["type"] in BANNER_TILES:
                            continue
                        image = get_image(tile)
                        if image:
                            iw, ih = image.get_size()
                            if iw > self._offgrid_max_w:
                                self._offgrid_max_w = iw
                            if ih > self._offgrid_max_h:
                                self._offgrid_max_h = ih
                            blit(image, (tile["pos"][0] - ox, tile["pos"][1] - oy))

        self._ensure_spatial_cache()
        if getattr(self, "_dress", None) is None or self._dress_n != len(self.tilemap):
            self._dress = dressing.Dresser(
                self.tilemap,
                PHYSICS_TILES,
                AUTOTILE_TILES,
                tile_grid=self._tile_grid,
                solid_tiles=self._solid_tiles,
                min_x=self._min_solid_x,
            )
            self._dress_n = len(self.tilemap)
        dress = self._dress
        deep = self._deep
        if deep is None or deep.dresser is not dress or deep.tile_grid is not self._tile_grid:
            self._deep = deep_detail.DeepPlanner(dress, self._tile_grid)

        if (
            self._chunk_dress is not dress
            or self._chunk_ts != ts
            or self._chunk_tilemap_id != id(self.tilemap)
            or self._chunk_tile_len != len(self.tilemap)
            or self._chunk_assets_id != id(self.game.assets)
        ):
            self._render_chunks.clear()
            self._chunk_dress = dress
            self._chunk_ts = ts
            self._chunk_tilemap_id = id(self.tilemap)
            self._chunk_tile_len = len(self.tilemap)
            self._chunk_assets_id = id(self.game.assets)

        if sw <= 0 or sh <= 0 or not self.tilemap:
            return

        cx0 = int(ox // chunk_px)
        cx1 = int((ox + sw - 1) // chunk_px)
        cy0 = int(oy // chunk_px)
        cy1 = int((oy + sh - 1) // chunk_px)
        chunks = self._render_chunks
        move_to_end = chunks.move_to_end
        build = self._build_render_chunk
        blit = surf.blit
        for cx in range(cx0, cx1 + 1):
            dx = cx * chunk_px - ox
            for cy in range(cy0, cy1 + 1):
                key = (cx, cy) if density == 1 else (cx, cy, density)
                entry = chunks.get(key)
                if entry is None:
                    entry = build(cx, cy, dress, density)
                else:
                    watch = entry[1]
                    if entry[2] or (watch and any(t["variant"] != v for t, v in watch)):
                        entry = build(cx, cy, dress, density)
                    else:
                        move_to_end(key)
                csurf = entry[0]
                if csurf is not None:
                    blit(csurf, (dx, cy * chunk_px - oy))

    def kill_line(self):
        """y (px) below which a falling player is dead: FALL_KILL_DEPTH tiles under
        the level's lowest solid tile, where nothing can catch the fall any more.
        None for a level without solid tiles."""
        self._ensure_spatial_cache()
        if self._max_solid_y is None:
            return None
        return (self._max_solid_y + FALL_KILL_DEPTH) * self.tile_size

    def water_renderer(self):
        if self._water_renderer is None:
            self._ensure_spatial_cache()
            self._water_renderer = WaterRenderer(
                self.water,
                self.game.assets,
                self.solid_type,
                self.tile_size,
                solid_tiles=self._solid_tiles,
            )
        return self._water_renderer

    def solid_type(self, tx, ty):
        """Type of the solid tile at tile (tx, ty), None if nothing solid is there."""
        self._ensure_spatial_cache()
        t = self._solid_tiles.get((tx, ty))
        return t["type"] if t is not None else None

    def render_water_back(self, surf, offset=(0, 0), tick=0):
        """Draw the sea and the air pockets' rock behind the level (before the tiles)."""
        if self.water:
            self.water_renderer().render_back(surf, offset, tick)

    def render_water_rock(self, surf, offset=(0, 0)):
        """Draw the air pockets' rounded rock (right after the tiles)."""
        if self.water:
            self.water_renderer().render_rock(surf, offset)

    def render_water(self, surf, offset=(0, 0), tick=0):
        """Draw the water's tint, crest and currents over everything drawn so far."""
        if self.water:
            self.water_renderer().render(surf, offset, tick)

    def get_image(self, tile):
        asset = self.game.assets.get(tile["type"])
        if asset is None:
            log.warn(f"Missing asset for tile type {tile['type']}")
            return None

        if isinstance(asset, list):
            if 0 <= tile["variant"] < len(asset):
                return asset[tile["variant"]]
            else:
                log.warn(f"Variant index {tile['variant']} out of bounds for tile type {tile['type']}")
                return None
        elif isinstance(asset, pygame.Surface):
            return asset
        elif isinstance(asset, Animation):
            frame = asset.get_current_frame()
            if isinstance(frame, pygame.Surface):
                return frame
            else:
                log.warn(f"Animation frame not Surface for tile type {tile['type']}")
                return None
        else:
            log.warn(f"Unexpected asset type for tile type {tile['type']}: {type(asset)}")
            return None

    def save_game(self):
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        filename = f"round-{self.level}-{timestamp}.json"
        save_path = os.path.join(self.save_dir, filename)

        self.meta_data = {
            "map": self.game.level,
            "timer": {
                "current_time": self.game.timer.text,
                "start_time": self.game.timer.start_time,
            },
        }

        self.players = self.game.players
        self.enemies = self.game.enemies

        success = self.save(save_path)
        if success:
            return True, filename
        else:
            return False, ""

    def load_game(self, game_state):
        pass

    def get_player_count(self):
        return len(self.players)

    def get_enemy_count(self):
        return len(self.enemies)

    # ------------------------------------------------------------------
    # Introspection helpers for performance HUD
    def get_type_counts(self, throttle: bool = True) -> dict:
        """Return cached counts of tiles by *type* (including offgrid).

        Tiles do not change during gameplay (except collectables handled
        separately), so we precompute once at level load and simply
        return the snapshot here. The parameter `throttle` is retained
        for backward compatibility but no longer affects behaviour.
        """
        if self._cached_type_counts is None:
            # Fallback (should be precomputed at load time)
            self._cached_type_counts = self._recompute_type_counts()
        return self._cached_type_counts

    # Internal helper to build counts (called once at load)
    def _recompute_type_counts(self) -> dict:
        self._ensure_spatial_cache()
        counts: dict[str, int] = dict(self._type_counts)
        for tile in self.offgrid_tiles:
            t = tile.get("type")
            if t:
                counts[t] = counts.get(t, 0) + 1
        if self.water:
            counts["water"] = len(self.water)
        physics_total = sum(v for k, v in counts.items() if k in PHYSICS_TILES)
        if physics_total:
            counts["_physics"] = physics_total
        return counts

    def extract_entities(self):
        pass
