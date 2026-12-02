import json
import os
import traceback
from datetime import datetime

import pygame

from scripts import dressing
from scripts.constants import FALL_KILL_DEPTH
from scripts.entities import Enemy, Player
from scripts.logger import get_logger
from scripts.settings import settings
from scripts.utils import Animation
from scripts.water import WaterRenderer, water_from_rows, water_to_rows

log = get_logger("tilemap")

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
}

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
# things an entity can collide with (crumble: crumbling blocks, flamejet: flame jet nozzles, scripts/hazards.py)
PHYSICS_TILES = {"grass", "stone", "sand", "mars", "reef", "wreck", "crumble", "flamejet"}
AUTOTILE_TILES = {"grass", "stone", "sand", "mars", "reef", "wreck"}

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


class Tilemap:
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
        self._dress = None  # depth shading and edge dressing (scripts/dressing.py), planned on render
        self._dress_n = -1  # tile count it was planned for: an edit in the editor plans again
        # A fall ends here (px, see kill_line): None until a map is loaded
        self.kill_y = None
        self.enemies = []
        self.players = []
        self.meta_data = {}
        # Current save schema version (Issue 21)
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
        self._rects_around_cache: dict[tuple[int, int], tuple[pygame.Rect, ...]] = {}
        self._spatial_valid: bool = False
        self._spatial_len: int = -1
        self._spatial_tilemap_id: int = -1
        self._spatial_ts: int = -1
        self.save_dir = "data/saves"
        if not os.path.exists(self.save_dir):
            os.makedirs(self.save_dir)

    def invalidate_spatial_cache(self) -> None:
        """Mark the integer-keyed spatial collision caches dirty."""
        self._spatial_valid = False
        self._rects_around_cache.clear()

    def _rebuild_spatial_cache(self) -> None:
        """Build integer-tuple lookup tables from self.tilemap for zero-alloc queries."""
        ts = self.tile_size
        tile_grid: dict[tuple[int, int], dict] = {}
        solid_tiles: dict[tuple[int, int], dict] = {}
        solid_rects: dict[tuple[int, int], pygame.Rect] = {}
        phys = PHYSICS_TILES
        for tile in self.tilemap.values():
            pos = tile["pos"]
            xy = (pos[0], pos[1])
            tile_grid[xy] = tile
            if tile["type"] in phys:
                solid_tiles[xy] = tile
                solid_rects[xy] = pygame.Rect(pos[0] * ts, pos[1] * ts, ts, ts)
        self._tile_grid = tile_grid
        self._solid_tiles = solid_tiles
        self._solid_rects = solid_rects
        self._rects_around_cache.clear()
        self._spatial_valid = True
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

    def _cache_remove_tile(self, tile: dict) -> None:
        if not self._spatial_valid:
            return
        pos = tile["pos"]
        xy = (pos[0], pos[1])
        self._tile_grid.pop(xy, None)
        if xy in self._solid_tiles:
            self._solid_tiles.pop(xy, None)
            self._solid_rects.pop(xy, None)
            tx, ty = xy
            cache = self._rects_around_cache
            for dx, dy in NEIGHBOR_OFFSET:
                cache.pop((tx - dx, ty - dy), None)
        self._spatial_len = len(self.tilemap)

    def _cache_add_tile(self, tile: dict) -> None:
        if not self._spatial_valid:
            return
        pos = tile["pos"]
        xy = (pos[0], pos[1])
        self._tile_grid[xy] = tile
        if tile["type"] in PHYSICS_TILES:
            ts = self.tile_size
            self._solid_tiles[xy] = tile
            self._solid_rects[xy] = pygame.Rect(pos[0] * ts, pos[1] * ts, ts, ts)
            tx, ty = xy
            cache = self._rects_around_cache
            for dx, dy in NEIGHBOR_OFFSET:
                cache.pop((tx - dx, ty - dy), None)
        self._spatial_len = len(self.tilemap)

    def extract(self, id_pairs, keep=False):
        matches = []
        for tile in self.offgrid_tiles.copy():
            if (tile["type"], tile["variant"]) in id_pairs:
                matches.append(tile.copy())
                if not keep:
                    self.offgrid_tiles.remove(tile)
                    self._extracted.append((None, tile))

        for loc in self.tilemap.copy():
            tile = self.tilemap[loc]
            if (tile["type"], tile["variant"]) in id_pairs:
                matches.append(tile.copy())
                matches[-1]["pos"] = matches[-1]["pos"].copy()
                matches[-1]["pos"][0] *= self.tile_size
                matches[-1]["pos"][1] *= self.tile_size
                if not keep:
                    del self.tilemap[loc]
                    self._extracted.append((loc, tile))
                    self._cache_remove_tile(tile)

        return matches

    def restore_extracted(self):
        """Put back every tile extract() removed since load(), as a reload would."""
        # In removal order, so extracting again yields the same order (entity IDs)
        for loc, tile in self._extracted:
            if loc is None:
                self.offgrid_tiles.append(tile)
            else:
                self.tilemap[loc] = tile
                self._cache_add_tile(tile)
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

            # Perform migrations (Issue 21)
            data = self._migrate(data)

            self.meta_data = data.get("meta_data", {})
            self.version = self.meta_data.get("version", 1)
            self.level = self.meta_data.get("map", self.level)

            map_data = data.get("map_data", data)
            self.tilemap = map_data["tilemap"]
            self.tile_size = map_data["tile_size"]
            self.offgrid_tiles = map_data["offgrid"]
            self.water = water_from_rows(map_data.get("water", []))
            self.route = map_data.get("route", [])
            self.hints = map_data.get("hints", [])
            self._dress = None
            self._water_renderer = None
            self._extracted = []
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
        solid_rects = self._solid_rects
        tx, ty = key
        rects = tuple(r for dx, dy in NEIGHBOR_OFFSET if (r := solid_rects.get((tx + dx, ty + dy))) is not None)
        self._rects_around_cache[key] = rects
        return rects

    def autotile(self):
        for loc in self.tilemap:
            tile = self.tilemap[loc]
            neighbors = set()
            for shift in [(1, 0), (-1, 0), (0, -1), (0, 1)]:
                check_loc = str(tile["pos"][0] + shift[0]) + ";" + str(tile["pos"][1] + shift[1])
                if check_loc in self.tilemap:
                    if self.tilemap[check_loc]["type"] == tile["type"]:
                        neighbors.add(shift)
            neighbors = tuple(sorted(neighbors))
            if tile["type"] in AUTOTILE_TILES and neighbors in AUTOTILE_MAP:
                tile["variant"] = AUTOTILE_MAP[neighbors]
        self._dress = None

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

    def render(self, surf, offset=(0, 0)):
        for tile in self.offgrid_tiles:
            image = self.get_image(tile)
            if image:
                surf.blit(image, (tile["pos"][0] - offset[0], tile["pos"][1] - offset[1]))

        if getattr(self, "_dress", None) is None or self._dress_n != len(self.tilemap):
            self._dress = dressing.Dresser(self.tilemap, PHYSICS_TILES, AUTOTILE_TILES)
            self._dress_n = len(self.tilemap)
        dress = self._dress
        ts = self.tile_size
        # one row more above and below the view: dressing reaches into the next row
        for x in range(
            int(offset[0] // ts),
            int((offset[0] + surf.get_width()) // ts) + 1,
        ):
            for y in range(
                int(offset[1] // ts) - 1,
                int((offset[1] + surf.get_height()) // ts) + 2,
            ):
                loc = str(x) + ";" + str(y)
                if loc in self.tilemap:
                    tile = self.tilemap[loc]
                    image = self.get_image(tile)
                    if image:
                        pos = (
                            tile["pos"][0] * ts - offset[0],
                            tile["pos"][1] * ts - offset[1],
                        )
                        d = dress.get(x, y)
                        # Ground: darker the deeper it lies; a flat inside gets a detail now and then
                        if d is not None and d[0] is not None and image.get_size() == (ts, ts):
                            surf.blit(dressing.shaded(image, d[0]), pos)
                        else:
                            surf.blit(image, pos)
                        if tile["variant"] == 8 and tile["type"] in AUTOTILE_TILES:
                            pair = self.tile_detail_for(tile["type"])
                            if pair is not None:
                                h = detail_hash(x, y)
                                if h & 0xFF < DETAIL_SHARE:
                                    common, rare = pair
                                    pick = h >> 8
                                    frames = rare if rare and pick < RARE_SHARE else common
                                    frame = frames[pick % len(frames)]
                                    surf.blit(dressing.shaded(frame, d[0] if d is not None else None), pos)
                        if d is not None:
                            if d[1] >= 0:  # stands on the ground, sunk a pixel into its edge
                                sprite = dressing.top_sprite(tile["type"], d[1])
                                if sprite:
                                    surf.blit(sprite, (pos[0], pos[1] - ts + 1))
                            if d[2] >= 0:  # hangs under it
                                sprite = dressing.under_sprite(tile["type"], d[2])
                                if sprite:
                                    surf.blit(sprite, (pos[0], pos[1] + ts - 1))

    def kill_line(self):
        """y (px) below which a falling player is dead: FALL_KILL_DEPTH tiles under
        the level's lowest solid tile, where nothing can catch the fall any more.
        None for a level without solid tiles."""
        rows = [t["pos"][1] for t in self.tilemap.values() if t["type"] in PHYSICS_TILES]
        return (max(rows) + FALL_KILL_DEPTH) * self.tile_size if rows else None

    def water_renderer(self):
        if self._water_renderer is None:
            self._water_renderer = WaterRenderer(self.water, self.game.assets, self.solid_type, self.tile_size)
        return self._water_renderer

    def solid_type(self, tx, ty):
        """Type of the solid tile at tile (tx, ty), None if nothing solid is there."""
        t = self.tilemap.get(f"{tx};{ty}", {}).get("type")
        return t if t in PHYSICS_TILES else None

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
        counts: dict[str, int] = {}
        for tile in self.tilemap.values():
            t = tile.get("type")
            if t:
                counts[t] = counts.get(t, 0) + 1
        for tile in self.offgrid_tiles:
            t = tile.get("type")
            if t:
                counts[t] = counts.get(t, 0) + 1
        if self.water:
            counts["water"] = len(self.water)
        try:
            from scripts.tilemap import PHYSICS_TILES  # local import safe

            physics_total = sum(v for k, v in counts.items() if k in PHYSICS_TILES)
            if physics_total:
                counts["_physics"] = physics_total
        except Exception:
            pass
        return counts

    def extract_entities(self):
        pass
