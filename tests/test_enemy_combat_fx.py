"""Tests for enemy hit-flash silhouettes and sprite-sampled disintegration FX (scripts/combat_fx.py)."""

import os

import pygame
import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
pygame.init()

import scripts.collectableManager as cm_module  # noqa: E402
from game import Game  # noqa: E402
from scripts.combat_fx import (  # noqa: E402
    FLASH_FRAMES,
    SHARD_WHITE_FRAMES,
    EnemyDisintegration,
    emit_enemy_death_fx,
    sample_sprite_shards,
    white_silhouette,
)
from scripts.enemy_kinds import KINDS  # noqa: E402
from scripts.entities import Enemy  # noqa: E402
from scripts.hazards import HazardSystem  # noqa: E402
from scripts.rng_service import RNGService  # noqa: E402
from scripts.settings import settings  # noqa: E402
from scripts.weapons.sword import SwordWeapon  # noqa: E402

FLOOR = 20


@pytest.fixture()
def game(tmp_path, monkeypatch):
    monkeypatch.setattr(cm_module, "DATA_FILE", str(tmp_path / "collectables.json"))
    g = Game()
    g.load_level(0)
    tm = {}
    for x in range(40):
        tm[f"{x};{FLOOR}"] = {"type": "stone", "variant": 1, "pos": [x, FLOOR]}
    g.tilemap.tilemap = tm
    g.tilemap.offgrid_tiles = []
    g.tilemap.kill_y = g.tilemap.kill_line()
    g.hazards = HazardSystem(g.tilemap)
    g.safe_zones = []
    g.enemies = []
    g.particles.clear()
    g.sparks.clear()
    g.projectiles.clear()
    g.dead = 0
    g.player.pos = [5 * 16 + 4, FLOOR * 16 - 15]
    g.player.velocity = [0, 0]
    g.player.dashing = 0
    g.player.collisions = {"up": False, "down": True, "right": False, "left": False}
    return g


def _spawn_enemy(g, tx: int, kind: str = "gunner", flip: bool = False) -> Enemy:
    e = Enemy(g, (tx * 16 + 4, FLOOR * 16 - 15), (8, 15), 900 + len(g.enemies), kind=kind)
    e.flip = flip
    e.collisions = {"up": False, "down": True, "right": False, "left": False}
    g.enemies.append(e)
    return e


def _combat_fx_particles(g) -> list[EnemyDisintegration]:
    return [p for p in g.particles if getattr(p, "type", None) == "combat_fx"]


def _non_transparent_colors(surf: pygame.Surface) -> set[tuple[int, int, int]]:
    colors: set[tuple[int, int, int]] = set()
    w, h = surf.get_size()
    for y in range(h):
        for x in range(w):
            c = surf.get_at((x, y))
            if c.a > 0:
                colors.add((c.r, c.g, c.b))
    return colors


# --- white_silhouette ------------------------------------------------------------------------


def test_white_silhouette_colorkey_flip_and_cache():
    src = pygame.Surface((8, 6))
    src.set_colorkey((0, 0, 0))
    src.fill((0, 0, 0))
    src.set_at((1, 2), (200, 40, 50))
    src.set_at((2, 4), (40, 180, 90))

    sil = white_silhouette(src, flip=False)
    assert sil.get_size() == (8, 6)
    assert tuple(sil.get_at((1, 2))) == (255, 255, 255, 255)
    assert tuple(sil.get_at((2, 4))) == (255, 255, 255, 255)
    assert tuple(sil.get_at((0, 0))) == (0, 0, 0, 0)
    assert tuple(sil.get_at((6, 2))) == (0, 0, 0, 0)

    # Flipped silhouette mirrors horizontal coordinates (x -> w - 1 - x)
    sil_flip = white_silhouette(src, flip=True)
    assert sil_flip is not sil
    assert tuple(sil_flip.get_at((6, 2))) == (255, 255, 255, 255)
    assert tuple(sil_flip.get_at((5, 4))) == (255, 255, 255, 255)
    assert tuple(sil_flip.get_at((1, 2))) == (0, 0, 0, 0)

    # Cached by (id(img), flip)
    assert white_silhouette(src, flip=False) is sil
    assert white_silhouette(src, flip=True) is sil_flip


# --- sample_sprite_shards --------------------------------------------------------------------


def test_sample_sprite_shards_extracts_authentic_enemy_palettes(game):
    palettes: dict[str, set[tuple[int, int, int]]] = {}
    for kind_name in KINDS:
        key = "enemy/idle" if kind_name == "gunner" else f"enemy/{kind_name}/idle"
        img = game.assets[key].img()
        samples = sample_sprite_shards(img, flip=False)
        assert 16 <= len(samples) <= 24
        # Distinct pixel coordinates, non-black colors
        coords = [(x, y) for x, y, _ in samples]
        assert len(coords) == len(set(coords))
        colors = {rgb for _, _, rgb in samples}
        assert (0, 0, 0) not in colors
        palettes[kind_name] = colors

        # Caching and flip symmetry
        assert sample_sprite_shards(img, flip=False) is samples
        flipped = sample_sprite_shards(img, flip=True)
        assert flipped is not samples
        assert len(flipped) == len(samples)

    # Signature colors per enemy kind are genuinely represented
    assert any(r > 150 and g < 80 for r, g, b in palettes["gunner"])  # red
    assert any(g > 130 and g > r and g > b for r, g, b in palettes["jumper"])  # green
    assert any(r > 110 and b > 140 and g < 90 for r, g, b in palettes["chaser"])  # purple
    assert any(g > 70 and b > 80 and r < 60 for r, g, b in palettes["thrower"])  # teal
    assert palettes["patrol"] != palettes["turret"]


# --- Enemy live hit_flash --------------------------------------------------------------------


def test_enemy_hit_flash_renders_white_and_decrements(game):
    enemy = _spawn_enemy(game, 12, kind="gunner")
    assert enemy.hit_flash == 0

    enemy.hit_flash = 3
    canvas = pygame.Surface((64, 64), pygame.SRCALPHA)
    offset = (enemy.pos[0] - 20, enemy.pos[1] - 20)
    enemy.render(canvas, offset=offset)

    colors = _non_transparent_colors(canvas)
    assert colors == {(255, 255, 255)}

    # Decrements across updates down to 0
    enemy.update(game.tilemap)
    assert enemy.hit_flash == 2
    enemy.update(game.tilemap)
    assert enemy.hit_flash == 1
    enemy.update(game.tilemap)
    assert enemy.hit_flash == 0
    enemy.update(game.tilemap)
    assert enemy.hit_flash == 0

    # Once hit_flash is 0, normal colored sprite renders
    canvas.fill((0, 0, 0, 0))
    enemy.render(canvas, offset=offset)
    normal_colors = _non_transparent_colors(canvas)
    assert normal_colors != {(255, 255, 255)}
    assert len(normal_colors) > 1


def test_enemy_hit_flash_armed_thrower_star(game):
    enemy = _spawn_enemy(game, 14, kind="thrower")
    enemy.hit_flash = 2
    canvas = pygame.Surface((64, 64), pygame.SRCALPHA)
    offset = (enemy.pos[0] - 20, enemy.pos[1] - 20)
    enemy.render(canvas, offset=offset)
    assert _non_transparent_colors(canvas) == {(255, 255, 255)}


# --- EnemyDisintegration lifecycle -----------------------------------------------------------


def test_enemy_disintegration_flash_shards_physics_and_termination(game):
    img = game.assets["enemy/jumper/idle"].img()
    fx = EnemyDisintegration((30.0, 30.0), img, flip=False, impact_vel=(6.0, 0.0))

    # Phase 1: pure white hit-flash for FLASH_FRAMES updates
    canvas = pygame.Surface((96, 96), pygame.SRCALPHA)
    for frame in range(FLASH_FRAMES):
        canvas.fill((0, 0, 0, 0))
        fx.render(canvas, offset=(0, 0))
        assert _non_transparent_colors(canvas) == {(255, 255, 255)}
        assert fx.update() is False

    assert fx.flash_left == 0
    assert len(fx.shards) >= 16

    # Record initial shard centroids to verify directional impact + gravity motion
    xs_start = [s.x for s in fx.shards]
    ys_start = [s.y for s in fx.shards]

    # First SHARD_WHITE_FRAMES updates render white-hot
    for _ in range(SHARD_WHITE_FRAMES):
        canvas.fill((0, 0, 0, 0))
        fx.render(canvas, offset=(0, 0))
        assert _non_transparent_colors(canvas) == {(255, 255, 255)}
        assert fx.update() is False

    # After white-hot frames, authentic non-white sprite colors appear
    canvas.fill((0, 0, 0, 0))
    fx.render(canvas, offset=(0, 0))
    phase2_colors = _non_transparent_colors(canvas)
    non_white = phase2_colors - {(255, 255, 255)}
    assert len(non_white) >= 1
    assert any(g > r and g > b for r, g, b in non_white)  # jumper green shards

    # Advance a few frames: positive impact_vel.x pushes average x rightward; gravity pulls down over time
    for _ in range(10):
        fx.update()
    assert fx.shards
    avg_x_after = sum(s.x for s in fx.shards) / len(fx.shards)
    avg_x_start = sum(xs_start) / len(xs_start)
    assert avg_x_after > avg_x_start + 3.0

    # Continue updating until termination; shards drop under gravity and finish cleanly
    terminated = False
    max_y = max(ys_start)
    for _ in range(60):
        if fx.shards:
            max_y = max(max_y, max(s.y for s in fx.shards))
        if fx.update():
            terminated = True
            break
    assert terminated is True
    assert max_y > max(ys_start)


# --- Kill paths, mock safety, predicting flag, and RNG isolation -----------------------------


def test_dash_kill_emits_combat_fx(game):
    enemy = _spawn_enemy(game, 8, kind="chaser")
    game.player.pos = [enemy.pos[0], enemy.pos[1]]
    game.player.dashing = 55
    game.player.velocity = [8.0, 0.0]

    dead = enemy.update(game.tilemap)
    assert dead is True
    fxs = _combat_fx_particles(game)
    assert len(fxs) == 1
    assert fxs[0].impact_vel[0] > 0


def test_stomp_kill_emits_combat_fx(game):
    enemy = _spawn_enemy(game, 10, kind="patrol")
    game.player.pos = [enemy.pos[0], enemy.pos[1] - 10]
    game.player.velocity = [0.0, 3.5]
    prev_bottom = enemy.rect().top - 1

    assert game.player.stomp(prev_bottom) is True
    fxs = _combat_fx_particles(game)
    assert len(fxs) == 1
    assert fxs[0].impact_vel[1] > 0


def test_projectile_kill_emits_combat_fx(game):
    enemy = _spawn_enemy(game, 10, kind="turret")
    cx, cy = enemy.rect().center
    game.projectiles.spawn(cx - 4, cy, 4.0, "player")

    summary = game.projectiles.update(game.tilemap, players=[game.player], enemies=game.enemies)
    assert summary["hits_enemy"] == 1
    fxs = _combat_fx_particles(game)
    assert len(fxs) == 1
    assert fxs[0].impact_vel == (4.0, 0.0)


def test_sword_slash_kill_emits_combat_fx(game):
    enemy = _spawn_enemy(game, 6, kind="jumper")
    game.player.pos = [enemy.pos[0] - 12, enemy.pos[1]]
    game.player.flip = False
    game.player.shoot_cooldown = 0
    game.cm.sword = 1
    old_weapon = settings.selected_weapon
    try:
        settings.selected_weapon = cm_module.CollectableManager.WEAPONS.index("Sword")
        result = SwordWeapon().fire(game.player)
    finally:
        settings.selected_weapon = old_weapon

    assert result is not None and result.spawned is True
    fxs = _combat_fx_particles(game)
    assert len(fxs) == 1
    assert fxs[0].impact_vel == (3.0, -0.8)


def test_flame_jet_burn_emits_combat_fx(game):
    # Place a flame jet right next to the enemy and advance clock to a burning tick
    tx = 12
    game.tilemap.tilemap[f"{tx};{FLOOR - 1}"] = {
        "type": "flamejet",
        "variant": 3,  # RIGHT
        "pos": [tx, FLOOR - 1],
    }
    game.hazards = HazardSystem(game.tilemap)
    enemy = _spawn_enemy(game, tx + 1, kind="thrower")
    jet = game.hazards.jets[0]
    while not jet.burning(game.hazards.clock):
        game.hazards.clock += 1

    burned = game.hazards.burn_enemies(game.enemies, game=game)
    assert burned == 1
    assert enemy.alive is False
    fxs = _combat_fx_particles(game)
    assert len(fxs) == 1
    assert fxs[0].impact_vel == (0.0, -1.5)


def test_mock_enemy_predicting_and_rng_isolation(game):
    # Mock enemy without animation fails gracefully
    class MockEnemy:
        def rect(self):
            return pygame.Rect(10, 10, 8, 15)

    assert emit_enemy_death_fx(game, MockEnemy()) is False
    assert _combat_fx_particles(game) == []

    # Predicting suppresses emission unless force=True
    enemy = _spawn_enemy(game, 10, kind="gunner")
    game.predicting = True
    assert emit_enemy_death_fx(game, enemy) is False
    assert _combat_fx_particles(game) == []

    assert emit_enemy_death_fx(game, enemy, force=True) is True
    fxs = _combat_fx_particles(game)
    assert len(fxs) == 1
    game.predicting = False

    # RNGService state must NEVER be touched by emit, update, or render
    RNGService.get().seed(4242)
    rng_before = RNGService.get().get_state()

    assert emit_enemy_death_fx(game, enemy, impact_vel=(5.0, -1.0)) is True
    fx = _combat_fx_particles(game)[-1]
    canvas = pygame.Surface((64, 64), pygame.SRCALPHA)
    for _ in range(50):
        fx.render(canvas, offset=(0, 0))
        if fx.update():
            break

    assert RNGService.get().get_state() == rng_before
