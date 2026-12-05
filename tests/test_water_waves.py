"""Reactive spring-based water surface waves & splash droplets tests."""

import os
from types import SimpleNamespace

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402
import pytest  # noqa: E402

from game import Game  # noqa: E402
from scripts.entities import Enemy  # noqa: E402
from scripts.rng_service import RNGService  # noqa: E402
from scripts.water import (  # noqa: E402
    CREST_FOAM_COLOR,
    WAVE_MAX_HEIGHT,
    WAVE_STEP,
    WaterRenderer,
)

SURFACE = 10
FLOOR = 24


def _solid(x: int, y: int) -> dict:
    return {"type": "reef", "variant": 1, "pos": [x, y]}


def _blank(size=(400, 300)) -> pygame.Surface:
    surf = pygame.Surface(size, pygame.SRCALPHA)
    surf.fill((0, 0, 0, 0))
    return surf


@pytest.fixture
def g():
    pygame.init()
    game = Game()
    game.enemies.clear()
    game.projectiles.clear()
    return game


def _make_pool(g, *, width=20, surface=SURFACE, floor=FLOOR):
    """Build a walled pool spanning tx in [1..width], ty in [surface..floor-1]."""
    tm = g.tilemap
    tm.tilemap = {f"{x};{floor}": _solid(x, floor) for x in range(0, width + 2)}
    for y in range(0, floor):
        tm.tilemap[f"0;{y}"] = _solid(0, y)
        tm.tilemap[f"{width + 1};{y}"] = _solid(width + 1, y)
    tm.water = {(x, y): 0 for x in range(1, width + 1) for y in range(surface, floor)}
    tm._water_renderer = None
    tm.kill_y = tm.kill_line()
    g.flags = []
    p = g.player
    p.pos = [160.0, (surface - 4) * 16.0]
    p.velocity = [0.0, 0.0]
    p.air_time = 0
    p.dashing = 0
    return tm


def test_wave_runs_created_only_on_open_air_crests(g):
    tm = _make_pool(g, width=20)
    # Ceiling over (5, SURFACE) and solid island inside water at (10, SURFACE), (11, SURFACE)
    tm.tilemap[f"5;{SURFACE - 1}"] = _solid(5, SURFACE - 1)
    tm.tilemap[f"10;{SURFACE}"] = _solid(10, SURFACE)
    tm.tilemap[f"11;{SURFACE}"] = _solid(11, SURFACE)
    tm._water_renderer = None

    wr = tm.water_renderer()
    runs = sorted((r.ty, r.tx0, r.tx1, r.left_wall, r.right_wall, r.n, r.active) for r in wr.waves.runs)
    assert runs == [
        (SURFACE, 1, 4, True, False, 4 * 16 // WAVE_STEP + 1, False),
        (SURFACE, 6, 9, False, True, 4 * 16 // WAVE_STEP + 1, False),
        (SURFACE, 12, 20, True, True, 9 * 16 // WAVE_STEP + 1, False),
    ]
    assert wr.waves.active is False


def test_disturb_propagates_spawns_droplets_and_damps_to_calm(g):
    tm = _make_pool(g, width=20)
    wr = tm.water_renderer()
    run = wr.waves.runs[0]
    assert not run.active

    center_x = 10.5 * 16.0
    surface_y = SURFACE * 16.0
    assert wr.disturb(center_x, surface_y, strength=3.0, spawn_drops=True) is True
    assert run.active is True
    assert 6 <= len(wr._drops) <= 14

    mid_idx = round((center_x - run.x0) / WAVE_STEP)
    # Advance a few frames: displacement builds at center and propagates to distant neighbors
    for _ in range(10):
        wr.update()
    assert abs(run.heights[mid_idx]) > 0.2
    assert abs(run.heights[mid_idx + 5]) > 0.2
    assert abs(run.heights[mid_idx - 5]) > 0.2
    assert max(abs(h) for h in run.heights) <= WAVE_MAX_HEIGHT + 1e-9

    # Eventually rebounds upward (negative height) before damping smoothly to calm
    saw_upward_crest = any(h < -0.25 for h in run.heights)
    for _ in range(300):
        wr.update()
        if any(h < -0.25 for h in run.heights):
            saw_upward_crest = True
        if not run.active and not wr._drops:
            break
    assert saw_upward_crest is True
    assert run.active is False
    assert wr._drops == []
    assert all(h == 0.0 for h in run.heights)
    assert all(v == 0.0 for v in run.vels)


def test_disturb_ignores_ceiling_covered_water_and_respects_spawn_drops_flag(g):
    tm = _make_pool(g, width=10)
    for x in range(1, 11):
        tm.tilemap[f"{x};{SURFACE - 1}"] = _solid(x, SURFACE - 1)
    tm._water_renderer = None
    wr = tm.water_renderer()
    assert wr.waves.runs == []
    assert wr.disturb(80.0, SURFACE * 16.0, 2.5) is False

    # Open pool with spawn_drops=False disturbs wave without droplets
    tm = _make_pool(g, width=10)
    wr2 = tm.water_renderer()
    assert wr2.disturb(80.0, SURFACE * 16.0, 2.5, spawn_drops=False) is True
    assert wr2.waves.active is True
    assert wr2._drops == []


def test_player_entry_exit_and_skimming_drive_waves(g):
    tm = _make_pool(g, width=20)
    wr = tm.water_renderer()
    run = wr.waves.runs[0]
    p = g.player

    # Frame 1: player in air above pool -> recorded without false splash
    p.pos = [160.0, (SURFACE - 2) * 16.0]
    p.velocity = [0.0, 4.0]
    wr.update(g)
    assert not run.active
    assert wr._drops == []

    # Frame 2: player plunges into water -> downward wave impulse + droplets
    p.pos = [160.0, SURFACE * 16.0 + 2.0]
    p.velocity = [0.0, 4.5]
    wr.update(g)
    assert run.active is True
    assert 6 <= len(wr._drops) <= 14
    mid_idx = round((p.pos[0] + p.size[0] * 0.5 - run.x0) / WAVE_STEP)
    assert run.heights[mid_idx] > 0.5  # downward trough on impact

    # Let waves settle while player stays submerged and still
    p.velocity = [0.0, 0.0]
    for _ in range(250):
        wr.update(g)
        if not run.active and not wr._drops:
            break
    assert not run.active

    # Surface skimming: player moves horizontally across top row -> wakes surface
    p.pos = [140.0, SURFACE * 16.0 - 2.0]
    wr.update(g)
    for _ in range(8):
        p.pos[0] += 2.2
        p.velocity = [2.2, 0.0]
        wr.update(g)
    assert run.active is True
    assert max(abs(h) for h in run.heights) > 0.25

    # Let settle again, then leap OUT of water -> upward ripple + droplets
    p.velocity = [0.0, 0.0]
    for _ in range(250):
        wr.update(g)
        if not run.active and not wr._drops:
            break
    assert not run.active
    p.pos = [160.0, SURFACE * 16.0 + 1.0]
    wr.update(g)
    p.pos = [160.0, (SURFACE - 2) * 16.0]
    p.velocity = [0.0, -3.5]
    wr.update(g)
    assert run.active is True
    assert 6 <= len(wr._drops) <= 14
    exit_idx = round((p.pos[0] + p.size[0] * 0.5 - run.x0) / WAVE_STEP)
    assert run.heights[exit_idx] < -0.2  # upward ripple on exit


def test_enemies_and_projectiles_splash_and_prune_stale_ids(g):
    tm = _make_pool(g, width=20)
    wr = tm.water_renderer()
    run = wr.waves.runs[0]
    g.players[0].pos = [32.0, 16.0]  # far above water

    # Enemy plunges in
    enemy = Enemy(g, (120.0, (SURFACE - 2) * 16.0), (8, 15), 42)
    enemy.velocity = [0.0, 3.0]
    g.enemies.append(enemy)
    wr.update(g)
    assert id(enemy) in wr._tracked

    enemy.pos[1] = SURFACE * 16.0 + 2.0
    wr.update(g)
    assert run.active is True
    assert len(wr._drops) >= 6

    # Removing enemy prunes its ID from _tracked
    enemy_id = id(enemy)
    g.enemies.clear()
    wr.update(g)
    assert enemy_id not in wr._tracked

    # Let settle, then test projectile entry (both real ProjectileSystem and .projectiles container)
    for _ in range(250):
        wr.update(g)
        if not run.active and not wr._drops:
            break
    assert not run.active

    proj = g.projectiles.spawn(200.0, (SURFACE - 1) * 16.0, 0.0, "player", vy=4.0)
    wr.update(g)
    proj_id = id(proj)
    assert proj_id in wr._tracked
    proj["pos"][1] = SURFACE * 16.0 + 3.0
    wr.update(g)
    assert run.active is True
    assert len(wr._drops) >= 6

    g.projectiles.clear()
    wr.update(g)
    assert proj_id not in wr._tracked

    # Also verify duck-typed `game.projectiles.projectiles` container
    mock_proj = SimpleNamespace(pos=[240.0, (SURFACE - 1) * 16.0], velocity=[0.0, 3.5])
    mock_game = SimpleNamespace(players=[], enemies=[], projectiles=SimpleNamespace(projectiles=[mock_proj]))
    wr2 = WaterRenderer(tm.water, g.assets, tm.solid_type, tm.tile_size)
    wr2.update(mock_game)
    mock_proj.pos[1] = SURFACE * 16.0 + 2.0
    wr2.update(mock_game)
    assert wr2.waves.active is True


def test_active_wave_rendering_displaces_crest_and_clips_solid_tiles(g):
    tm = _make_pool(g, width=20)
    # Add solid ceiling over (5, SURFACE) and solid island inside water at (10, SURFACE)
    tm.tilemap[f"5;{SURFACE - 1}"] = _solid(5, SURFACE - 1)
    tm.tilemap[f"10;{SURFACE}"] = _solid(10, SURFACE)
    tm._water_renderer = None
    wr = tm.water_renderer()

    # Baseline calm surfaces
    calm_front = _blank()
    calm_back = _blank()
    wr.render_back(calm_back, (0, 0), tick=0)
    wr.render(calm_front, (0, 0), tick=0)

    # Trigger strong splashes right next to walls, ceiling column, and island
    wr.disturb(1 * 16.0 + 4.0, SURFACE * 16.0, strength=-4.5)  # upward rise next to left wall
    wr.disturb(4 * 16.0 + 12.0, SURFACE * 16.0, strength=-4.5)  # upward rise next to ceiling (5, SURFACE-1)
    wr.disturb(9 * 16.0 + 12.0, SURFACE * 16.0, strength=4.5)  # downward dip next to solid island (10, SURFACE)
    wr.disturb(15 * 16.0, SURFACE * 16.0, strength=-4.5)  # open mid-pool upward rise + droplets
    for _ in range(3):
        wr.update()

    front = _blank()
    back = _blank()
    wr.render_back(back, (0, 0), tick=8)
    wr.render(front, (0, 0), tick=8)

    # 1. Upward wave crest draws visible pixels in open air above SURFACE * 16
    air_y_range = range(SURFACE * 16 - 5, SURFACE * 16)
    risen_front = [
        front.get_at((x, y)) for x in range(14 * 16, 16 * 16) for y in air_y_range if front.get_at((x, y)).a > 0
    ]
    risen_back = [
        back.get_at((x, y)) for x in range(14 * 16, 16 * 16) for y in air_y_range if back.get_at((x, y)).a > 0
    ]
    assert len(risen_front) > 0
    assert len(risen_back) > 0
    # Crisp bright white-cyan foam highlight appears on displaced crest (composited over body tint)
    assert any(
        abs(c.r - CREST_FOAM_COLOR[0]) <= 12
        and abs(c.g - CREST_FOAM_COLOR[1]) <= 12
        and abs(c.b - CREST_FOAM_COLOR[2]) <= 12
        and c.a >= 220
        for c in risen_front
    )

    # 2. Downward trough clips the top row of SURFACE * 16 in back & front
    dipped_back_clear = any(back.get_at((x, SURFACE * 16)).a == 0 for x in range(8 * 16, 10 * 16))
    assert dipped_back_clear is True

    # 3. Splash droplets appear higher in open air above the wave crest clamp
    high_air_drops = sum(
        1 for x in range(16, 21 * 16) for y in range(SURFACE * 16 - 24, SURFACE * 16 - 6) if front.get_at((x, y)).a > 0
    )
    assert high_air_drops > 0

    # 4. Solid-tile clipping invariant: ZERO front pixels on any solid tile,
    # and ZERO extra back pixels beyond calm submerged rounded-corner patches!
    dry_solid_tiles = [
        (0, SURFACE - 1),
        (0, SURFACE),
        (21, SURFACE - 1),
        (21, SURFACE),
        (5, SURFACE - 1),
    ]
    for tx, ty in dry_solid_tiles + [(10, SURFACE)]:
        for dy in range(16):
            for dx in range(16):
                px, py = tx * 16 + dx, ty * 16 + dy
                assert front.get_at((px, py)).a == 0, f"front drew on solid tile {(tx, ty)} at {(px, py)}"
                assert back.get_at((px, py)) == calm_back.get_at(
                    (px, py)
                ), f"active wave altered back on solid tile {(tx, ty)} at {(px, py)}"
    for tx, ty in dry_solid_tiles:
        for dy in range(16):
            for dx in range(16):
                assert back.get_at((tx * 16 + dx, ty * 16 + dy)).a == 0
    # Island interior stays strictly clear in back too
    assert back.get_at((10 * 16 + 8, SURFACE * 16 + 8)).a == 0


def test_waves_never_touch_rng_service_or_entity_physics_and_are_deterministic(g):
    tm = _make_pool(g, width=20)
    RNGService.initialize(12345)
    rng_state_before = RNGService.get().get_state()

    wr_a = WaterRenderer(tm.water, g.assets, tm.solid_type, tm.tile_size)
    wr_b = WaterRenderer(tm.water, g.assets, tm.solid_type, tm.tile_size)

    p = g.player
    p.pos = [160.0, (SURFACE - 2) * 16.0]
    p.velocity = [1.5, 4.0]
    pos_snapshot = list(p.pos)
    vel_snapshot = list(p.velocity)

    wr_a.update(g)
    wr_b.update(g)
    assert p.pos == pos_snapshot
    assert p.velocity == vel_snapshot

    p.pos = [162.0, SURFACE * 16.0 + 3.0]
    pos_snapshot = list(p.pos)
    wr_a.update(g)
    wr_b.update(g)
    assert p.pos == pos_snapshot
    assert p.velocity == vel_snapshot

    surf = _blank()
    for tick in range(10):
        wr_a.update(g)
        wr_b.update(g)
        wr_a.render_back(surf, (0, 0), tick=tick)
        wr_a.render(surf, (0, 0), tick=tick)

    # RNGService state is completely untouched
    assert RNGService.get().get_state() == rng_state_before

    # Private RNG determinism: both renderers match bit-for-bit
    assert wr_a.waves.runs[0].heights == wr_b.waves.runs[0].heights
    assert wr_a.waves.runs[0].vels == wr_b.waves.runs[0].vels
    assert [(d.x, d.y, d.vx, d.vy, d.life) for d in wr_a._drops] == [
        (d.x, d.y, d.vx, d.vy, d.life) for d in wr_b._drops
    ]
