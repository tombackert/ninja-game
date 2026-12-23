"""Local lights, emissive glows, ambient fixtures and water godrays (scripts/lighting.py)."""

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("NINJA_GAME_TESTING", "1")

import pygame
import pytest

from game import Game
from scripts.atmosphere import WORLDS, Atmosphere, light_fade
from scripts.banners import checkpoint_banners
from scripts.checkpoints import Checkpoint, FURLED, HOISTED
from scripts.lighting import (
    WaterGodrays,
    WorldFixtures,
    collect_lights,
    fixture_sprites,
    radial_glow,
)
from scripts.rng_service import RNGService
from scripts.state_manager import GameState


@pytest.fixture(scope="module", autouse=True)
def pygame_init():
    pygame.init()
    yield


def test_radial_glow_falloff_quantization_and_cache():
    assert radial_glow(24, 24, (255, 160, 60), 0.0) is None
    assert radial_glow(0, 24, (255, 160, 60), 0.5) is None
    a = radial_glow(24, 24, (255, 160, 60), 0.5)
    b = radial_glow(24, 24, (255, 160, 60), 0.502)  # same 8-step bucket -> cached
    assert a is not None and a is b
    assert a.get_size() == (48, 48)
    center = a.get_at((24, 24))
    corner = a.get_at((0, 0))
    assert center.r > center.g > center.b > 0
    assert (corner.r, corner.g, corner.b) == (0, 0, 0)


def test_compose_lit_local_light_illuminates_dark_cave_area():
    atmo = Atmosphere("background-cave.png")
    world = pygame.Surface((641, 361), pygame.SRCALPHA)
    world.fill((120, 120, 120, 255))

    plain = pygame.Surface((641, 361))
    atmo.compose_lit(plain, world, (0.0, 0.0), light_at=(80, 180))

    lit = pygame.Surface((641, 361))
    torch_light = [(480.0, 180.0, 64, (255, 162, 68), 0.9, 0.3)]
    atmo.compose_lit(lit, world, (0.0, 0.0), light_at=(80, 180), lights=torch_light)

    # Far from the player, the local torch punches through darkness and adds warm glow
    plain_px = plain.get_at((480, 180))
    lit_px = lit.get_at((480, 180))
    assert sum(lit_px[:3]) > sum(plain_px[:3]) + 100
    assert lit_px.r > lit_px.b  # warm orange-amber tint
    # Distant untouched corner stays unchanged
    assert lit.get_at((10, 350)) == plain.get_at((10, 350))


def test_light_fade_keeps_the_middle_and_dims_toward_the_edges():
    w, h, dim = 480, 270, 0.7
    along = [light_fade(w / 2 + t * w / 2, h / 2, w, h, dim) for t in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0, 1.3)]
    assert along[0] == along[1] == along[2] == 1.0  # the middle keeps all of its light
    assert all(a >= b for a, b in zip(along, along[1:]))
    assert along[-2] == along[-1] == pytest.approx(1 - dim)  # at the edge and beyond: dimmed, never gone
    assert light_fade(0, 0, w, h, dim) == pytest.approx(1 - dim)
    assert light_fade(0, 0, w, h, 0.0) == 1.0


def test_cave_lights_glow_as_brightly_at_the_screen_edge_as_in_the_middle():
    atmo = Atmosphere("background-cave.png")
    world = pygame.Surface((481, 271), pygame.SRCALPHA)
    world.fill((90, 90, 90, 255))
    plain = pygame.Surface((481, 271))
    atmo.compose_lit(plain, world, (0.0, 0.0), light_at=(240, 30))

    def gain(x: int, y: int) -> int:
        lit = pygame.Surface((481, 271))
        atmo.compose_lit(lit, world, (0.0, 0.0), light_at=(240, 30), lights=[(x, y, 64, (255, 162, 68), 0.9, 0.3)])
        px = lit.get_at((x, y))
        assert px.r > px.g > px.b  # the torch's warm colour stays
        return sum(px[:3]) - sum(plain.get_at((x, y))[:3])

    middle, edge = gain(240, 200), gain(470, 200)
    assert edge >= 0.9 * middle  # a light in the dark far off keeps its glow


def test_open_world_render_glows_brightens_local_area_and_respects_scale():
    atmo = Atmosphere("background-mars.png")
    base = pygame.Surface((1280, 720))
    base.fill((90, 60, 50))
    lights = [(160.0, 90.0, 40, (72, 232, 255), 0.6, 0.35)]

    glowing = base.copy()
    atmo.render_glows(glowing, (0.0, 0.0), lights)
    hit = glowing.get_at((320, 180))  # 2x scale of (160, 90)
    far = glowing.get_at((1000, 600))
    assert hit.b > 50 + 25 and hit.g > 60 + 20
    assert far == pygame.Color(90, 60, 50, 255)

    disabled = base.copy()
    atmo.glow_scale = 0.0
    atmo.render_glows(disabled, (0.0, 0.0), lights)
    assert disabled.get_at((320, 180)) == pygame.Color(90, 60, 50, 255)


def test_every_world_defines_valid_glow_scale():
    for name, spec in WORLDS.items():
        assert 0.5 <= spec["glow_scale"] <= 1.2, name


def test_collect_lights_covers_flame_jets_projectiles_dash_checkpoints_and_coins():
    g = Game(fullscreen=False, level=12)
    g.replay.ghost = None
    g.scroll = [0.0, 0.0]

    # Position player and active dash trail inside the view
    p = g.player
    p.pos = [120.0, 120.0]
    p.dash()
    p.fx_tick = 10
    p._trail = [(7, 100.0, 120.0, p.animation.img(), False)]

    # Add a player bullet, rifle shot, ninja star, and enemy bullet
    g.projectiles.clear()
    g.projectiles.spawn(150.0, 120.0, 4.0, "player")
    g.projectiles.spawn(170.0, 120.0, 8.0, "player")
    g.projectiles.spawn(190.0, 120.0, 3.5, "player", kind="star")
    g.projectiles.spawn(210.0, 120.0, -2.5, "enemy")

    # Add furled & hoisted checkpoints in view
    cp_furled = Checkpoint(
        {"type": "checkpoint", "variant": FURLED, "pos": [240, 100]},
        pygame.Rect(240, 100, 16, 32),
        (240, 116),
    )
    cp_hoisted = Checkpoint(
        {"type": "checkpoint", "variant": HOISTED, "pos": [300, 100]},
        pygame.Rect(300, 100, 16, 32),
        (300, 116),
    )
    g.checkpoints = [cp_furled, cp_hoisted]

    # Ensure a burning flame jet is in view
    assert g.hazards.jets, "level 12 should have flame jets"
    jet = g.hazards.jets[0]
    g.hazards.clock = (jet.period - jet.phase) % jet.period + 5
    g.scroll = [jet.pos[0] * 16 - 320, jet.pos[1] * 16 - 180]
    # Keep our synthetic entities inside the jet's view
    ox, oy = g.scroll
    p.pos = [ox + 120.0, oy + 120.0]
    p._trail = [(7, ox + 100.0, oy + 120.0, p.animation.img(), False)]
    for idx, proj in enumerate(g.projectiles):
        proj["pos"] = [ox + 150.0 + idx * 20.0, oy + 120.0]
    cp_furled.rect.topleft = (int(ox + 240), int(oy + 100))
    cp_hoisted.rect.topleft = (int(ox + 300), int(oy + 100))
    if g.cm.coin_list:
        g.cm.coin_list[0].pos = [ox + 360.0, oy + 120.0]

    lights = collect_lights(g, g.atmosphere)

    # Must contain lights near each dynamic source
    def has_near(wx, wy, tol=28):
        return any(abs(lx - wx) <= tol and abs(ly - wy) <= tol for lx, ly, *_ in lights)

    assert has_near(jet.pos[0] * 16 + 8, jet.pos[1] * 16 + 8, tol=48)  # flame jet
    assert has_near(ox + 150, oy + 120, tol=4)  # player bullet
    assert has_near(ox + 170, oy + 120, tol=4)  # rifle shot
    assert has_near(ox + 190, oy + 120, tol=4)  # ninja star
    assert has_near(ox + 210, oy + 120, tol=4)  # enemy bullet
    assert has_near(ox + 104, oy + 127, tol=6)  # dash afterimage
    (fx, fy, _), (hx, hy, _) = (banner.light(g) for banner in checkpoint_banners(g))
    assert abs(fx - (ox + 244)) <= 1 and oy + 86 <= fy <= oy + 120  # at the lantern
    assert has_near(fx, fy, tol=1) and has_near(hx, hy, tol=1)  # furled and hoisted checkpoint
    if g.cm.coin_list:
        assert has_near(ox + 366, oy + 128, tol=4)  # coin

    # Hoisted checkpoint glows stronger and wider than furled checkpoint
    hoisted_l = next(lt for lt in lights if (lt[0], lt[1]) == (hx, hy))
    furled_l = next(lt for lt in lights if (lt[0], lt[1]) == (fx, fy))
    assert hoisted_l[2] > furled_l[2] and hoisted_l[5] > furled_l[5]


def test_world_fixtures_are_deterministic_and_populate_cave_mars_and_deep():
    assert len(fixture_sprites()["torch"]) == 3

    # Cave level 10 (pure stone): torches and crystals of the decor plan, deterministic
    g_cave = Game(fullscreen=False, level=10)
    f1 = WorldFixtures(g_cave.tilemap, "cave")
    f2 = WorldFixtures(g_cave.tilemap, "cave")
    e1 = f1.visible_entries((g_cave.player.pos[0] - 320, g_cave.player.pos[1] - 180), margin=400)
    e2 = f2.visible_entries((g_cave.player.pos[0] - 320, g_cave.player.pos[1] - 180), margin=400)
    assert e1 == e2
    kinds = {e[0] for e in e1}
    assert "torch" in kinds
    assert "crystal" in kinds

    # Mars level 15: cyan Mars crystals emit lights
    g_mars = Game(fullscreen=False, level=15)
    fm = WorldFixtures(g_mars.tilemap, "mars")
    mars_entries = fm.visible_entries((0.0, 0.0), margin=2000)
    assert any(e[6][2] > e[6][0] for e in mars_entries)  # cyan crystal lights

    # Deep sea level 25: bioluminescent crystals and/or coral glow
    g_deep = Game(fullscreen=False, level=25)
    fd = WorldFixtures(g_deep.tilemap, "deep")
    deep_entries = fd.visible_entries((0.0, 0.0), margin=2000)
    assert any(e[0] == "crystal" for e in deep_entries)


def test_many_glows_together_never_bleach_to_white():
    from scripts.atmosphere import ADD_CAP
    from scripts.lighting import radial_glow

    atmo = Atmosphere(None)
    out = pygame.Surface((200, 120))
    out.fill((60, 60, 60))
    glow = radial_glow(30, 30, (255, 220, 160), 0.6)
    assert glow is not None
    atmo._add_capped(out, [(glow, (70, 30))] * 12)  # torches, crystals, coins, a dash on one spot
    r, g, b, _a = out.get_at((100, 60))
    assert max(r, g, b) <= 60 + ADD_CAP
    assert r > 60 + ADD_CAP // 2  # it still glows
    assert out.get_at((5, 5))[:3] == (60, 60, 60)  # and only where the lights are


def test_add_capped_clusters_match_full_buffer_reference():
    from scripts.atmosphere import ADD_CAP

    atmo = Atmosphere(None)
    g_lo = radial_glow(20, 20, (255, 210, 76), 0.12)
    g_hi = radial_glow(24, 24, (255, 220, 160), 0.55)
    assert g_lo is not None and g_hi is not None
    # Mix of isolated low-peak, isolated high-peak, and overlapping cluster
    blits = [(g_lo, (10, 10)), (g_hi, (180, 10)), (g_lo, (80, 50)), (g_hi, (90, 55)), (g_hi, (95, 60))]
    # Peak channel each glow can add: max(color) * strength + 4 (radial_glow rounding)
    lo, hi = 255 * 0.12 + 4, 255 * 0.55 + 4
    peaks = [lo, hi, lo, hi, hi]

    got = pygame.Surface((260, 140))
    got.fill((40, 50, 60))
    atmo._add_capped(got, blits, peaks)

    ref = pygame.Surface((260, 140))
    ref.fill((40, 50, 60))
    buf = pygame.Surface(ref.get_size())
    buf.fill((0, 0, 0))
    buf.fblits(blits, pygame.BLEND_RGB_ADD)
    buf.fill((ADD_CAP, ADD_CAP, ADD_CAP), special_flags=pygame.BLEND_RGB_MIN)
    ref.blit(buf, (0, 0), special_flags=pygame.BLEND_RGB_ADD)

    assert pygame.image.tobytes(got, "RGB") == pygame.image.tobytes(ref, "RGB")


def test_water_godrays_exclude_pockets_and_clip_to_water_alpha():
    g = Game(fullscreen=False, level=21)  # Lagoon
    godrays = WaterGodrays(g.tilemap)
    assert godrays.rays, "Lagoon level 21 should generate water godrays"

    # Air pockets must never host godrays
    g_pockets = Game(fullscreen=False, level=22)
    wr = g_pockets.tilemap.water_renderer()
    pocket_cells = set().union(*(p.region for p in wr.pockets))
    gr22 = WaterGodrays(g_pockets.tilemap)
    assert gr22.rays
    for _wx, wy, _si, _ch, _ph, anchor_x in gr22.rays:
        tx = int(anchor_x) // g_pockets.tilemap.tile_size
        ty = wy // g_pockets.tilemap.tile_size
        assert (tx, ty - 1) not in pocket_cells

    # BLEND_RGB_ADD brightens water (alpha > 0) and leaves open air (alpha == 0) transparent
    wx, wy, _si, _ch, _ph, anchor_x = godrays.rays[0]
    offset = (int(anchor_x) - 200, wy - 80)
    surf = pygame.Surface((641, 361), pygame.SRCALPHA)
    surf.fill((0, 0, 0, 0))
    g.tilemap.render_water_back(surf, offset, tick=0)
    before = surf.copy()
    godrays.render(surf, offset, "lagoon", frame=0)

    # Pixel right above water surface (open air) stays transparent
    air_px = surf.get_at((200, 70))
    assert air_px.a == 0
    # Pixels in the water below the anchor brighten
    lit_count = sum(
        1
        for dy in range(4, 60, 4)
        for dx in range(-12, 30, 4)
        if surf.get_at((200 + dx, 80 + dy)).a > 0
        and sum(surf.get_at((200 + dx, 80 + dy))[:3]) > sum(before.get_at((200 + dx, 80 + dy))[:3])
    )
    assert lit_count > 10


@pytest.mark.parametrize("level", [12, 18, 21, 25])
def test_lighting_and_godrays_preserve_simulation_determinism(level):
    """Rendering cave torches/crystals, Mars glows, lagoon godrays and deep-sea
    lighting must never perturb RNGService or simulation state."""

    def run(render: bool):
        state = GameState()
        g = state.game
        RNGService.get().seed(4321)
        g.level = level
        g.load_level(level)
        g.replay.ghost = None
        g.movement = [False, True]
        surface = pygame.Surface((g.BASE_W, g.BASE_H))
        for t in range(90):
            if t == 20:
                g.player.dash()
            state.update(1 / 60)
            if render:
                state.render(surface)
        enemies = [(e.id, list(e.pos), e.action) for e in g.enemies]
        return (
            RNGService.get().get_state(),
            enemies,
            list(g.player.pos),
            g.player.lives,
            g.hazards.clock,
        )

    assert run(render=False) == run(render=True)
