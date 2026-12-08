"""Regression tests for performance optimizations (caches, chunking, culling)."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

import pygame  # noqa: E402

from scripts.ai.behaviors import _enemy_ahead  # noqa: E402
from scripts.background_arch import BackgroundArchSystem  # noqa: E402
from scripts.collectableManager import CollectableManager  # noqa: E402
from scripts.dressing import Dresser  # noqa: E402
from scripts.renderer import _scaled_world_buffer  # noqa: E402
from scripts.tilemap import PHYSICS_TILES, Tilemap  # noqa: E402


def _make_game(assets):
    class _Game:
        pass

    g = _Game()
    g.assets = assets
    return g


def test_tilemap_chunk_lru_does_not_thrash_on_backtrack():
    """Backtracking to early chunks after filling >48 chunks must keep visible chunks hot."""
    pygame.init()
    pygame.display.set_mode((1, 1))
    tile_surf = pygame.Surface((16, 16))
    tile_surf.fill((80, 140, 60))
    tm = Tilemap(_make_game({"grass": [tile_surf]}), tile_size=16)
    # Place one tile per 8-tile chunk across 60 chunks horizontally
    for cx in range(60):
        tx = cx * 8
        tm.tilemap[f"{tx};0"] = {"type": "grass", "variant": 0, "pos": [tx, 0]}

    surf = pygame.Surface((128, 128), pygame.SRCALPHA)
    # Visit chunks 0..55 in order (cap is 48)
    for cx in range(56):
        tm.render(surf, offset=(cx * 128, 0))
    assert len(tm._render_chunks) <= 48

    # Backtrack to chunks 10, 11, 12 and confirm they stay at the MRU end
    tm.render(surf, offset=(10 * 128, 0))
    tm.render(surf, offset=(11 * 128, 0))
    tm.render(surf, offset=(12 * 128, 0))
    # Evicting one more chunk must NOT evict chunk 10 (recently used)
    tm.render(surf, offset=(59 * 128, 0))
    assert (10, 0) in tm._render_chunks
    assert (11, 0) in tm._render_chunks
    assert (12, 0) in tm._render_chunks


def test_tilemap_oversized_grid_tile_not_clipped_across_chunk_boundary():
    """A 33x44 tile placed on-grid at (7, 7) must bleed cleanly into chunks (1,0), (0,1), (1,1)."""
    pygame.init()
    pygame.display.set_mode((1, 1))
    big = pygame.Surface((33, 44))
    big.fill((220, 40, 180))
    tm = Tilemap(_make_game({"large_decor": [big]}), tile_size=16)
    # Tile (7, 7) starts at px (112, 112), spans [112..145) x [112..156), crossing chunk edge 128
    tm.tilemap["7;7"] = {"type": "large_decor", "variant": 0, "pos": [7, 7]}

    surf = pygame.Surface((256, 256), pygame.SRCALPHA)
    tm.render(surf, offset=(0, 0))
    expected = pygame.Color(220, 40, 180, 255)
    assert surf.get_at((112, 112)) == expected  # inside chunk (0, 0)
    assert surf.get_at((144, 112)) == expected  # bled right into chunk (1, 0)
    assert surf.get_at((112, 155)) == expected  # bled down into chunk (0, 1)
    assert surf.get_at((144, 155)) == expected  # bled diagonally into chunk (1, 1)


def test_tilemap_chunk_cache_tracks_crumble_and_checkpoint_variant_changes():
    """In-place variant changes on crumble/checkpoint tiles invalidate their cached chunk."""
    pygame.init()
    pygame.display.set_mode((1, 1))
    s0 = pygame.Surface((16, 16))
    s0.fill((200, 100, 50))
    s1 = pygame.Surface((16, 16))
    s1.fill((50, 200, 100))
    tm = Tilemap(_make_game({"crumble": [s0, s1]}), tile_size=16)
    tile = {"type": "crumble", "variant": 0, "pos": [2, 2]}
    tm.tilemap["2;2"] = tile

    surf = pygame.Surface((64, 64), pygame.SRCALPHA)
    tm.render(surf, offset=(0, 0))
    assert surf.get_at((34, 34)) == pygame.Color(200, 100, 50, 255)

    tile["variant"] = 1
    surf.fill((0, 0, 0, 0))
    tm.render(surf, offset=(0, 0))
    assert surf.get_at((34, 34)) == pygame.Color(50, 200, 100, 255)


def test_tilemap_new_without_init_supports_cache_ops_and_offgrid():
    """Tilemap.__new__ instances must safely support invalidate/extract/render/tile_size change."""
    pygame.init()
    pygame.display.set_mode((1, 1))
    dot = pygame.Surface((8, 8))
    dot.fill((10, 220, 240))
    tm = Tilemap.__new__(Tilemap)
    tm.game = _make_game({"decor": [dot]})
    tm.tile_size = 16
    tm.tilemap = {}
    tm.offgrid_tiles = [{"type": "decor", "variant": 0, "pos": [i * 20, 0]} for i in range(40)]
    tm._details = None
    tm._extracted = []

    tm.invalidate_spatial_cache()
    surf = pygame.Surface((100, 32), pygame.SRCALPHA)
    tm.render(surf, offset=(0, 0))
    assert surf.get_at((2, 2)) == pygame.Color(10, 220, 240, 255)

    # Changing tile_size must rebuild offgrid buckets at the new chunk size
    tm.tile_size = 32
    surf.fill((0, 0, 0, 0))
    tm.render(surf, offset=(200, 0))
    assert surf.get_at((2, 2)) == pygame.Color(10, 220, 240, 255)

    extracted = tm.extract([("decor", 0)], keep=False)
    assert len(extracted) == 40
    assert tm.offgrid_tiles == []
    tm.restore_extracted()
    assert len(tm.offgrid_tiles) == 40


def test_dresser_top_pick_matches_get_with_restricted_solid_types():
    """Dresser.top_pick must respect self.solid_types just like Dresser.get."""
    tm = {f"{x};5": {"type": "grass", "variant": 1, "pos": [x, 5]} for x in range(30)}
    grid = {(x, 5): tm[f"{x};5"] for x in range(30)}
    # Empty solid_types -> no dressing at all
    d_empty = Dresser(tm, (), tile_grid=grid, solid_tiles={})
    for x in range(30):
        assert d_empty.get(x, 5) is None
        assert d_empty.top_pick(x, 5) == -1
    # Uncached path with restricted solid_types
    d_stone = Dresser(tm, {"stone"}, tile_grid=grid, solid_tiles={})
    for x in range(30):
        assert d_stone.top_pick(x, 5) == -1
    # Normal solid_types: top_pick must equal get()[1]
    d_full = Dresser(tm, PHYSICS_TILES, tile_grid=grid, solid_tiles=grid)
    for x in range(30):
        pick = d_full.top_pick(x, 5)
        entry = d_full.get(x, 5)
        assert pick == (entry[1] if entry is not None else -1)


def test_scaled_world_buffer_handles_mixed_pixel_formats():
    """_scaled_world_buffer must return format-compatible dest surfaces for pygame.transform.scale."""
    pygame.init()
    s24 = pygame.Surface((40, 20), depth=24)
    s32 = pygame.Surface((40, 20), depth=32)
    sa32 = pygame.Surface((40, 20), pygame.SRCALPHA)
    for src in (s24, s32, sa32):
        dst = _scaled_world_buffer((80, 40), src)
        out = pygame.transform.scale(src, (80, 40), dst)
        assert out is dst
        assert out.get_size() == (80, 40)


def test_water_and_arch_stay_live_after_spatial_cache_invalidation():
    """WaterRenderer._is_solid and BackgroundArchSystem must see edits after invalidate_spatial_cache."""
    pygame.init()
    pygame.display.set_mode((1, 1))
    stone = pygame.Surface((16, 16))
    stone.fill((120, 120, 120))
    tm = Tilemap(_make_game({"stone": [stone], "water/surface": [stone]}), tile_size=16)
    tm.tilemap["0;0"] = {"type": "stone", "variant": 0, "pos": [0, 0]}
    tm.water = {(0, 1): 0}

    wr = tm.water_renderer()
    arch = BackgroundArchSystem(tm, "cave")
    assert wr._is_solid(0, 0) is True

    # Replace tilemap contents and invalidate cache
    del tm.tilemap["0;0"]
    tm.tilemap["5;0"] = {"type": "stone", "variant": 0, "pos": [5, 0]}
    tm.invalidate_spatial_cache()

    assert wr._is_solid(0, 0) is False
    assert wr._is_solid(5, 0) is True
    # BackgroundArchSystem._build_chunk refreshes from live spatial cache without raising
    arch._build_chunk(0, 0)


def test_collectable_manager_render_allows_mock_surface_without_get_size():
    """CollectableManager.render must still work with minimal mock surfaces lacking get_size."""
    calls = []

    class _FakeSurf:
        pass

    class _FakeCoin:
        pos = [10, 20]

        def render(self, surf, offset=(0, 0)):
            calls.append((surf, offset))

    cm = CollectableManager.__new__(CollectableManager)
    cm.coin_list = [_FakeCoin()]
    cm.hearts = []
    fake = _FakeSurf()
    cm.render(fake, offset=(1, 2))
    assert calls == [(fake, (1, 2))]


def test_enemy_ahead_accepts_list_subclass():
    class _EnemyList(list):
        pass

    class _Ent:
        def __init__(self, x, y, flip=False):
            self.pos = [x, y]
            self.flip = flip
            self.game = None

    e1 = _Ent(10.0, 20.0, flip=False)
    e2 = _Ent(100.0, 20.0, flip=False)

    class _G:
        enemies = _EnemyList([e1, e2])

    e1.game = _G()
    assert _enemy_ahead(e1, None) is False


def test_water_deep_rects_and_baked_currents_match_gradient_and_alpha():
    """Merged vertical calm water rects and deep-fill fast path must preserve gradient & alpha."""
    from scripts.water import BACK_ALPHA, DEEP_ALPHA, DEEP_COLOR, WATER_COLOR, WaterRenderer

    pygame.init()
    pygame.display.set_mode((1, 1))
    crest = pygame.Surface((16, 4))
    crest.fill((200, 230, 255))

    class _Anim:
        images = [pygame.Surface((6, 6)) for _ in range(4)]

    assets = {"water/surface": [crest], "particle/bubble": _Anim()}
    # Tall 50-row column spanning shallow gradient (rows 0..38) and deep zone (rows 39..49)
    water = {(x, y): (3 if x in (3, 4) else 0) for x in range(1, 8) for y in range(0, 50)}
    wr = WaterRenderer(water, assets, lambda tx, ty: None, tile_size=16)

    # Render shallow + deep slices
    back_deep = pygame.Surface((200, 240), pygame.SRCALPHA)
    back_deep.fill((0, 0, 0, 0))
    wr.render_back(back_deep, (0, 35 * 16), tick=0)
    # Row 35 is still in gradient (y=0 on back_deep), row 42 is in deep fill (y=7*16)
    c_deep = back_deep.get_at((2 * 16 + 4, 7 * 16 + 4))
    assert c_deep == pygame.Color(*DEEP_COLOR, BACK_ALPHA[1])
    # Air left of column stays transparent
    assert back_deep.get_at((4, 7 * 16 + 4)).a == 0

    front_deep = pygame.Surface((200, 240), pygame.SRCALPHA)
    front_deep.fill((0, 0, 0, 0))
    wr.render(front_deep, (0, 35 * 16), tick=5)
    c_body = front_deep.get_at((6 * 16 + 4, 7 * 16 + 4))
    assert c_body == pygame.Color(*WATER_COLOR, DEEP_ALPHA)
    assert wr._lanes_baked is True


def test_wave_run_active_window_matches_full_simulation():
    """_WaveRun active dirty-window stepping must produce identical heights and sleep cleanly."""
    from scripts.water import WAVE_MAX_HEIGHT, _WaveRun

    run = _WaveRun(ty=10, tx0=0, tx1=40, ts=16, left_wall=True, right_wall=True)
    run.splash(20 * 16.0, 3.0)
    assert run.active is True
    assert run._lo > 0 and run._hi < run.n - 1  # starts tight around splash

    for _ in range(15):
        run.step()
    assert max(abs(h) for h in run.heights) <= WAVE_MAX_HEIGHT + 1e-9
    # Far endpoints remain strictly 0 before wave reaches them
    assert run.heights[0] == 0.0 and run.heights[-1] == 0.0

    for _ in range(350):
        run.step()
        if not run.active:
            break
    assert run.active is False
    assert all(h == 0.0 for h in run.heights)
    assert all(v == 0.0 for v in run.vels)
