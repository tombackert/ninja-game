"""Tests for Step 1: Shop Rework, Weapon Range Caps, Super Star, Mario Lose-on-Hit,
Item Blocks, Upgrades, Start Pass, and Level-Clear Coin Bonuses."""

import os

import pygame
import pytest

import scripts.collectableManager as cm_module
from game import Game
from scripts.collectableManager import MAX_UPGRADE_LEVEL, CollectableManager, level_clear_bonus
from scripts.constants import (
    GUN_MAX_RANGE,
    ITEM_PICKUP_GRAB_DELAY,
    RIFLE_MAX_RANGE,
    SUPER_STAR_DURATION_FRAMES,
    SUPER_STAR_UPGRADE_BONUS_FRAMES,
)
from scripts.entities import Enemy
from scripts.item_blocks import (
    ITEM_BLOCK,
    VARIANT_MYSTERY,
    VARIANT_SPENT,
    ItemBlockSystem,
)
from scripts.settings import settings

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
pygame.init()


@pytest.fixture()
def game(tmp_path, monkeypatch):
    monkeypatch.setattr(cm_module, "DATA_FILE", str(tmp_path / "collectables.json"))
    g = Game()
    g.load_level(0)
    old = (settings.selected_weapon, settings.selected_gear, settings.selected_skin)
    settings.selected_weapon = 0
    settings.selected_gear = 0
    settings.selected_skin = 0
    yield g
    settings.selected_weapon, settings.selected_gear, settings.selected_skin = old


def _place_item_block(game, tx: int, ty: int, variant: int = VARIANT_MYSTERY) -> None:
    game.tilemap.tilemap[f"{tx};{ty}"] = {
        "type": ITEM_BLOCK,
        "variant": variant,
        "pos": [tx, ty],
    }
    game.tilemap.invalidate_spatial_cache()
    game.item_blocks = ItemBlockSystem(game.tilemap)


# ---------------------------------------------------------------------------
# Weapon Range Caps & Upgrades
# ---------------------------------------------------------------------------


def test_gun_projectile_expires_at_max_range_with_visible_fade(game):
    p = game.player
    p.pos = [-3000.0, -3000.0]  # open air far from tiles
    game.cm.upgrades["Gun"] = 1
    p.grant_run_weapon("Gun", charges=5)
    p.shoot_cooldown = 0
    p.flip = False
    p.shoot()
    assert len(game.projectiles) == 1
    proj = list(game.projectiles)[0]
    assert proj["max_range"] == GUN_MAX_RANGE
    img_start = list(game.projectiles.get_draw_commands())[0][0]
    # Advance near the end of range (~85%) and check bullet visually shrinks/fades
    for _ in range(32):
        game.projectiles.update(game.tilemap, [], [])
    assert len(game.projectiles) == 1
    img_late = list(game.projectiles.get_draw_commands())[0][0]
    assert img_late.get_width() < img_start.get_width(), "bullet should visibly shrink/fade near max range"
    sparks_before = len(game.sparks)
    for _ in range(20):
        game.projectiles.update(game.tilemap, [], [])
    assert len(game.projectiles) == 0, "gun bullet must cap at GUN_MAX_RANGE"
    assert len(game.sparks) > sparks_before, "expiring bullet should emit visible end-of-range fizzle sparks"


def test_rifle_range_cap_and_lv3_pierce(game):
    p = game.player
    p.pos = [-3000.0, -3000.0]
    game.cm.rifle = 1
    game.cm.upgrades["Rifle"] = 3
    p.grant_run_weapon("Rifle")
    assert p.run_ammo == 6  # 4 base + 2 from Lv 3
    p.shoot_cooldown = 0
    p.flip = False
    p.shoot()
    proj = list(game.projectiles)[0]
    assert proj["max_range"] == RIFLE_MAX_RANGE
    assert proj["pierce"] is True
    for _ in range(70):
        game.projectiles.update(game.tilemap, [], [])
    assert len(game.projectiles) == 0


def test_sword_lv2_reflects_enemy_bullets(game):
    p = game.player
    game.cm.sword = 1
    game.cm.upgrades["Sword"] = 2
    p.grant_run_weapon("Sword")
    p.shoot_cooldown = 0
    p.flip = False
    game.projectiles.clear()
    proj = game.projectiles.spawn(p.rect().right + 5, p.rect().centery, -2.0, "enemy")
    p.shoot()
    assert proj in list(game.projectiles)
    assert proj["owner"] == "player"
    assert proj["vel"][0] > 0, "reflected bullet must reverse toward the enemy"


# ---------------------------------------------------------------------------
# Mario Lose-on-Hit Cascade & Super Star
# ---------------------------------------------------------------------------


def test_mario_lose_on_hit_cascade(game):
    p = game.player
    p.grant_run_weapon("Sword")
    p.grant_run_gear("Moon Boots")
    p.grant_run_gear("Shield")
    lives0 = p.lives

    # Hit 1: Shield absorbs without losing weapon or gear or life
    assert p.take_hit("bullet")
    assert p.lives == lives0
    assert p.run_shield == 0
    assert p.run_weapon == "Sword"
    assert p.run_gear == "Moon Boots"

    # Hit 2: Weapon knocked off (lives intact!)
    p.invulnerable = 0
    assert p.take_hit("bullet")
    assert p.lives == lives0
    assert p.run_weapon == "Default"
    assert p.run_gear == "Moon Boots"
    assert p.powerup_lost_fx > 0

    # Hit 3: Utility gear knocked off (lives intact!)
    p.invulnerable = 0
    assert p.take_hit("bullet")
    assert p.lives == lives0
    assert p.run_gear == "None"

    # Hit 4: Base ninja takes real life damage
    p.invulnerable = 0
    assert p.take_hit("bullet")
    assert p.lives == lives0 - 1


def test_super_star_invulnerability_contact_kill_and_duration(game):
    p = game.player
    game.cm.super_star = 1
    game.cm.upgrades["Super Star"] = 3
    dur = p.grant_super_star()
    assert dur == SUPER_STAR_DURATION_FRAMES + 2 * SUPER_STAR_UPGRADE_BONUS_FRAMES
    assert p.star_timer == dur

    # Immune to hits
    lives0 = p.lives
    assert p.take_hit("spikes") is False
    assert p.lives == lives0

    # Contact kills enemy and awards +2 coins at Lv 3
    enemy = Enemy(game, (p.pos[0], p.pos[1]), (8, 15), id=777)
    game.enemies = [enemy]
    coins0 = game.cm.coins
    p.update(game.tilemap, (0, 0))
    assert game.enemies == []
    assert game.cm.coins == coins0 + 2
    assert p.star_timer == dur - 1


# ---------------------------------------------------------------------------
# Item Blocks: Trigger, Pickup, Pool Weighting, Restore
# ---------------------------------------------------------------------------


def test_item_block_head_bonk_spawns_and_grants_pickup(game):
    p = game.player
    tx = int(p.rect().centerx // 16)
    ty = int(p.rect().top // 16) - 1
    _place_item_block(game, tx, ty, VARIANT_MYSTERY)

    # Simulate an upward collision directly under the unified Mystery Block
    p.pos[0] = tx * 16 + 4
    p.pos[1] = (ty + 1) * 16
    p.collisions["up"] = True
    game.item_blocks.update([p], game)
    assert game.tilemap.tilemap[f"{tx};{ty}"]["variant"] == VARIANT_SPENT
    assert len(game.item_blocks.pickups) == 1
    pickup = game.item_blocks.pickups[0]
    assert pickup.kind in (
        "Ninja Stars",
        "Shield",
        "Heart",
        "Gun",
        "Rifle",
        "Sword",
        "Grapple Hook",
        "Moon Boots",
        "Coin Magnet",
        "Super Star",
    )

    # Advance until grab-eligible, then touch pickup
    for _ in range(ITEM_PICKUP_GRAB_DELAY):
        game.item_blocks.update([], game)
    p.pos[0] = pickup.pos[0] - 4
    p.pos[1] = pickup.pos[1] - 7
    game.item_blocks.update([p], game)
    assert len(game.item_blocks.pickups) == 0
    assert p.run_weapon != "Default" or p.run_gear != "None" or p.run_shield >= 1 or p.star_timer > 0


def test_item_block_sword_slash_trigger_and_restore(game):
    p = game.player
    tx = int(p.rect().right // 16) + 1
    ty = int(p.rect().centery // 16)
    _place_item_block(game, tx, ty, VARIANT_MYSTERY)

    # Sword slash triggers adjacent Mystery Block
    p.pos[0] = tx * 16 - p.size[0] - 4
    p.pos[1] = ty * 16
    p.flip = False
    p.grant_run_weapon("Sword")
    p.shoot_cooldown = 0
    p.shoot()
    assert len(game.item_blocks.pickups) == 1
    assert game.tilemap.tilemap[f"{tx};{ty}"]["variant"] == VARIANT_SPENT

    # Restore resets block to unopened Mystery Block
    game.item_blocks.restore()
    assert game.tilemap.tilemap[f"{tx};{ty}"]["variant"] == VARIANT_MYSTERY
    assert len(game.item_blocks.pickups) == 0


def test_start_pass_consumes_token_on_fresh_non_tutorial_level(game):
    game.cm.sword = 1
    game.cm.moon_boots = 1
    game.cm.start_token = 2
    settings.selected_weapon = CollectableManager.WEAPONS.index("Sword")
    settings.selected_gear = CollectableManager.GEAR.index("Moon Boots")

    # Tutorial level 0 never consumes a Start Pass
    game.load_level(0)
    assert game.cm.start_token == 2
    assert game.player.run_weapon == "Default"

    # Real level consumes 1 pass and grants focused weapon + gear
    game.load_level(1)
    assert game.cm.start_token == 1
    assert game.player.run_weapon == "Sword"
    assert game.player.run_gear == "Moon Boots"

    # Respawn does not consume another pass and returns to base ninja
    game.load_level(1, lives=2, respawn=True)
    assert game.cm.start_token == 1
    assert game.player.run_weapon == "Default"


# ---------------------------------------------------------------------------
# Armory Upgrades & Level-Clear Economy Bonus
# ---------------------------------------------------------------------------


def test_upgrade_tiers_and_persistence(game):
    cm = game.cm
    cm.sword = 0
    cm.upgrades.clear()
    cm.coins = 2000

    assert cm.upgrade_item("Sword") == "not owned"
    assert cm.buy_collectable("Sword") == "success"
    assert cm.get_level("Sword") == 1
    p2 = cm.upgrade_price("Sword")
    assert p2 is not None and p2 > 0
    assert cm.upgrade_item("Sword") == "success"
    assert cm.get_level("Sword") == 2
    assert cm.upgrade_item("Sword") == "success"
    assert cm.get_level("Sword") == MAX_UPGRADE_LEVEL
    assert cm.upgrade_item("Sword") == "max level"
    assert cm.upgrade_price("Sword") is None

    reloaded = CollectableManager(None)
    assert reloaded.get_level("Sword") == MAX_UPGRADE_LEVEL


def test_level_clear_bonus_scales_with_chapter_and_charm(game):
    cm = game.cm
    cm.lucky_charm = 0
    cm.upgrades.clear()
    ch1 = level_clear_bonus(1, no_death=False, new_best=False, cm=cm)
    ch1_perfect = level_clear_bonus(1, no_death=True, new_best=True, cm=cm)
    ch7 = level_clear_bonus(40, no_death=False, new_best=False, cm=cm)
    assert ch1["total"] == 60
    assert ch1_perfect["total"] == 60 + 30 + 20
    assert ch7["total"] > ch1["total"]

    # Lv 3 Lucky Charm adds +30% clear bonus
    cm.lucky_charm = 1
    cm.upgrades["Lucky Charm"] = 3
    ch1_charm = level_clear_bonus(1, no_death=True, new_best=False, cm=cm)
    assert ch1_charm["charm_bonus"] == round(90 * 0.30)
    assert ch1_charm["total"] == 90 + ch1_charm["charm_bonus"]
