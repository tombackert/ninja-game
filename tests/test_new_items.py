"""Tests for the store expansion: new weapons, gear and skins.

Covers purchase flow, weapon physics (rifle, ninja stars, sword, grapple)
and passive gear effects (shield, moon boots, coin magnet, lucky charm).
"""

import os

import pygame
import pytest

import scripts.collectableManager as cm_module
from game import Game
from scripts.collectableManager import SKIN_DEFS, CollectableManager
from scripts.collectables import Collectables
from scripts.constants import (
    AIR_JUMP_VELOCITY,
    GRAPPLE_PULL_SPEED,
    RIFLE_PROJECTILE_SPEED,
    STAR_GRAVITY,
    STAR_SPEED_X,
)
from scripts.entities import Enemy
from scripts.settings import settings

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
pygame.init()


@pytest.fixture()
def game(tmp_path, monkeypatch):
    # Never touch the real save file from tests
    monkeypatch.setattr(cm_module, "DATA_FILE", str(tmp_path / "collectables.json"))
    g = Game()
    g.load_level(0)
    # Reset equip state and restore it afterwards
    old = (settings.selected_weapon, settings.selected_gear, settings.selected_skin)
    settings.selected_weapon = 0
    settings.selected_gear = 0
    settings.selected_skin = 0
    yield g
    settings.selected_weapon, settings.selected_gear, settings.selected_skin = old


def equip_weapon(name: str) -> None:
    settings.selected_weapon = CollectableManager.WEAPONS.index(name)


def equip_gear(name: str) -> None:
    settings.selected_gear = CollectableManager.GEAR.index(name)


# ---------------------------------------------------------------------------
# Store / registry
# ---------------------------------------------------------------------------


def test_all_items_but_the_won_skins_are_purchaseable(game):
    cm = game.cm
    won = {d.name for d in SKIN_DEFS if d.won}
    for name in cm._ITEM_DEFS:
        assert cm.is_purchaseable(name) == (name not in won), name


def test_buy_every_item_succeeds_and_persists(game):
    cm = game.cm
    for name in sorted(cm.PURCHASEABLES):
        idef = cm._ITEM_DEFS[name]
        cm.coins = idef.price
        if not cm.is_stackable(name):
            setattr(cm, idef.attr, 0)  # reset any pre-existing save values
        before = getattr(cm, idef.attr)
        assert cm.buy_collectable(name) == "success", name
        assert getattr(cm, idef.attr) == before + idef.increment
        assert cm.coins == 0
    # Reload from (patched) disk file
    fresh = CollectableManager(None)
    assert fresh.rifle >= 1
    assert fresh.coin_magnet >= 1
    assert fresh.lucky_charm >= 1
    assert fresh.super_star >= 1
    assert fresh.start_token >= 1
    assert fresh.ninja_stars >= 1


def test_buy_without_coins_fails(game):
    cm = game.cm
    cm.coins = 0
    for name in ("Rifle", "Sword", "Grapple Hook", "Coin Magnet", "Super Star", "Oni"):
        idef = cm.get_item_def(name)
        setattr(cm, idef.attr, 0)
        assert cm.buy_collectable(name) == "not enough coins"


def test_weapon_and_gear_lists_are_disjoint():
    assert set(CollectableManager.WEAPONS) & set(CollectableManager.GEAR) == set()
    # All non-default entries must exist in the item registry
    for entry in CollectableManager.WEAPONS[1:] + CollectableManager.GEAR[1:]:
        assert entry in CollectableManager._ITEM_DEFS


# ---------------------------------------------------------------------------
# Rifle
# ---------------------------------------------------------------------------


def test_rifle_consumes_ammo_and_spawns_fast_projectile(game):
    p = game.player
    p.grant_run_weapon("Rifle", charges=4)
    p.shoot_cooldown = 0
    p.flip = False
    result = p.shoot()
    assert result is not None and result.spawned
    assert result.ammo_used == 1
    assert p.run_ammo == 3
    projs = list(game.projectiles)
    assert len(projs) == 1
    assert projs[0]["vel"][0] == RIFLE_PROJECTILE_SPEED
    # Cooldown prevents immediate refire
    assert p.shoot_cooldown > 0
    assert p.shoot() is None


def test_rifle_clears_when_out_of_ammo(game):
    p = game.player
    p.grant_run_weapon("Rifle", charges=1)
    p.shoot_cooldown = 0
    result = p.shoot()
    assert result is not None and result.spawned
    assert p.run_weapon == "Default"
    assert p.run_ammo == 0


# ---------------------------------------------------------------------------
# Ninja stars
# ---------------------------------------------------------------------------


def test_star_throw_consumes_star_and_arcs(game):
    p = game.player
    p.grant_run_weapon("Ninja Stars", charges=2)
    p.shoot_cooldown = 0
    p.flip = False
    result = p.shoot()
    assert result is not None and result.spawned
    assert p.run_ammo == 1
    proj = list(game.projectiles)[0]
    assert proj["kind"] == "star"
    assert proj["pierce"] is True
    assert proj["vel"][0] == STAR_SPEED_X
    vy0 = proj["vel"][1]
    game.projectiles.update(game.tilemap, [], [])
    assert proj["vel"][1] == pytest.approx(vy0 + STAR_GRAVITY)


def test_star_pierces_enemies(game):
    p = game.player
    # Two enemies in a row far from tiles: spawn star directly between them
    e1 = Enemy(game, (p.pos[0] + 20, p.pos[1]), (8, 15), id=901)
    e2 = Enemy(game, (p.pos[0] + 30, p.pos[1]), (8, 15), id=902)
    game.enemies = [e1, e2]
    proj = game.projectiles.spawn(
        p.pos[0] + 15, p.pos[1] + 7, 3.0, "player", vy=0.0, gravity=0.0, kind="star", pierce=True
    )
    summary = game.projectiles.update(game.tilemap, [], game.enemies)
    assert summary["hits_enemy"] >= 1
    assert proj in list(game.projectiles), "piercing star must survive enemy hits"


def test_no_stars_no_throw(game):
    p = game.player
    p.run_weapon = "Ninja Stars"
    p.run_ammo = 0
    p.shoot_cooldown = 0
    assert p.shoot() is None


# ---------------------------------------------------------------------------
# Sword
# ---------------------------------------------------------------------------


def test_sword_kills_enemy_in_reach(game):
    p = game.player
    p.grant_run_weapon("Sword")
    p.shoot_cooldown = 0
    p.flip = False
    enemy = Enemy(game, (p.rect().right + 4, p.pos[1]), (8, 15), id=903)
    game.enemies = [enemy]
    coins_before = game.cm.coins
    result = p.shoot()
    assert result is not None and result.spawned
    assert game.enemies == []
    assert game.cm.coins == coins_before + 1
    assert result.ammo_used == 0
    assert p.slash_timer > 0  # VFX active


def test_sword_misses_enemy_behind(game):
    p = game.player
    p.grant_run_weapon("Sword")
    p.shoot_cooldown = 0
    p.flip = False  # facing right
    enemy = Enemy(game, (p.rect().left - 30, p.pos[1]), (8, 15), id=904)
    game.enemies = [enemy]
    p.shoot()
    assert game.enemies == [enemy], "enemy behind the player must survive"


def test_sword_destroys_enemy_projectiles(game):
    p = game.player
    game.cm.upgrades["Sword"] = 1
    p.grant_run_weapon("Sword")
    p.shoot_cooldown = 0
    p.flip = False
    game.projectiles.clear()
    game.projectiles.spawn(p.rect().right + 5, p.rect().centery, -1.0, "enemy")
    assert len(game.projectiles) == 1
    p.shoot()
    assert len(game.projectiles) == 0, "Lv 1 slash must destroy enemy projectiles"


# ---------------------------------------------------------------------------
# Grapple hook
# ---------------------------------------------------------------------------


def _place_solid_tile(game, tile_x, tile_y):
    game.tilemap.tilemap[f"{tile_x};{tile_y}"] = {
        "type": "stone",
        "variant": 0,
        "pos": [tile_x, tile_y],
    }


def test_grapple_attaches_and_pulls(game):
    p = game.player
    p.grant_run_weapon("Grapple Hook")
    p.shoot_cooldown = 0
    p.flip = False
    # Clear space then place a wall 4 tiles to the right of the player
    tile_size = game.tilemap.tile_size
    tx = int(p.rect().centerx // tile_size) + 4
    ty = int(p.rect().centery // tile_size)
    _place_solid_tile(game, tx, ty)
    result = p.shoot()
    assert result is not None and result.spawned
    assert p.grapple_point is not None
    x_before = p.pos[0]
    p.update(game.tilemap, (0, 0))
    assert p.pos[0] > x_before, "player must be pulled toward the anchor"
    assert abs(p.velocity[0]) <= GRAPPLE_PULL_SPEED + 1e-6


def test_every_weapon_sounds_like_itself(game, monkeypatch):
    heard = []
    monkeypatch.setattr(game.audio, "play", lambda name, loops=0, volume=1.0: heard.append(name))
    p = game.player
    p.flip = False
    game.enemies.clear()
    for weapon, sound in (("Gun", "shoot"), ("Rifle", "shoot"), ("Ninja Stars", "throw"), ("Sword", "sword")):
        p.grant_run_weapon(weapon)
        p.shoot_cooldown = 0
        heard.clear()
        assert p.shoot() is not None
        assert heard == [sound], weapon
    p.grant_run_weapon("Grapple Hook")
    p.shoot_cooldown = 0
    heard.clear()
    _place_solid_tile(game, p.rect().centerx // 16 + 4, p.rect().centery // 16)
    assert p.shoot() is not None and p.grapple_point is not None
    assert heard == ["grapple"]


def test_own_damage_does_not_sound_like_a_beaten_enemy(game, monkeypatch):
    heard = []
    monkeypatch.setattr(game.audio, "play", lambda name, loops=0, volume=1.0: heard.append(name))
    monkeypatch.setattr(game.audio, "play_combo", lambda name, group="coin", **kw: heard.append(name))
    game.player.invulnerable = 0
    assert game.player.take_hit("bullet")
    assert heard == ["hurt"]
    heard.clear()
    game.enemies[0].die(game.player)
    assert heard == ["hit"]


def test_grapple_whiffs_without_target(game):
    p = game.player
    p.grant_run_weapon("Grapple Hook")
    p.shoot_cooldown = 0
    p.flip = False
    # Move player into open air far from tiles
    p.pos = [-4000.0, -4000.0]
    result = p.shoot()
    assert result is not None and not result.spawned
    assert p.grapple_point is None
    assert p.shoot_cooldown > 0  # whiff cooldown applies


def test_grapple_releases_on_jump(game):
    p = game.player
    p.grapple_point = [p.pos[0] + 50, p.pos[1]]
    assert p.jump() is True
    assert p.grapple_point is None
    assert p.velocity[1] == AIR_JUMP_VELOCITY


# ---------------------------------------------------------------------------
# Gear: moon boots, shield, coin magnet, lucky charm
# ---------------------------------------------------------------------------


def test_moon_boots_allow_one_air_jump(game):
    p = game.player
    game.cm.upgrades["Moon Boots"] = 1
    p.grant_run_gear("Moon Boots")
    p.jumps = 0  # already used ground jump
    p.air_jumps = 1
    p.wall_slide = False
    assert p.jump() is True
    assert p.velocity[1] == AIR_JUMP_VELOCITY
    assert p.air_jumps == 0
    assert p.jump() is None or p.jump() is False or not p.jump()


def test_no_air_jump_without_moon_boots(game):
    p = game.player
    p.clear_run_powerups()
    p.jumps = 0
    p.air_jumps = 1
    assert not p.jump()


def test_shield_absorbs_hit_and_consumes_charge(game):
    p = game.player
    game.cm.upgrades["Shield"] = 1
    p.grant_run_gear("Shield")
    p.shield_ready = False
    p.shield_rearm = 0
    p.update(game.tilemap, (0, 0))  # arms the shield
    assert p.shield_ready is True
    lives_before = p.lives
    game.safe_zones = []  # away from the safe start
    game.projectiles.clear()
    game.projectiles.spawn(p.rect().centerx, p.rect().centery, 0.5, "enemy")
    summary = game.projectiles.update(game.tilemap, [p], [])
    assert summary["hits_player"] == 1
    assert p.lives == lives_before, "shield must absorb the hit"
    assert p.run_shield == 0
    assert p.shield_ready is False


def test_hit_without_shield_costs_life(game):
    p = game.player
    p.clear_run_powerups()
    lives_before = p.lives
    game.safe_zones = []  # away from the safe start
    game.projectiles.clear()
    game.projectiles.spawn(p.rect().centerx, p.rect().centery, 0.5, "enemy")
    game.projectiles.update(game.tilemap, [p], [])
    assert p.lives == lives_before - 1


def test_coin_magnet_pulls_coins(game):
    p = game.player
    p.grant_run_gear("Coin Magnet")
    coin = Collectables(game, (p.rect().centerx + 30, p.rect().centery), game.assets["coin"])
    game.cm.coin_list = [coin]
    x_before = coin.pos[0]
    game.cm.update(p.rect())
    assert coin.pos[0] < x_before, "coin must move toward the player"


def test_coin_magnet_ignores_far_coins(game):
    p = game.player
    p.grant_run_gear("Coin Magnet")
    coin = Collectables(game, (p.rect().centerx + 500, p.rect().centery), game.assets["coin"])
    game.cm.coin_list = [coin]
    x_before = coin.pos[0]
    game.cm.update(p.rect())
    assert coin.pos[0] == x_before


def test_lucky_charm_grants_extra_life(game):
    game.cm.lucky_charm = 1
    equip_gear("Lucky Charm")
    game.load_level(0)
    assert game.player.lives == 4  # 3 default + 1 charm
    equip_gear("None")
    game.load_level(0)
    assert game.player.lives == 3


# ---------------------------------------------------------------------------
# Skins
# ---------------------------------------------------------------------------


def test_all_skin_assets_registered(game):
    for skin_path in CollectableManager.SKIN_PATHS:
        for action in ("idle", "run", "jump", "slide", "wall_slide", "swim"):
            assert f"player/{skin_path}/{action}" in game.assets


def test_skins_share_the_default_animation_frames(game):
    # Every skin is drawn over the default motion: same frame counts per action
    for skin_path in CollectableManager.SKIN_PATHS:
        for action in ("idle", "run", "jump", "slide", "wall_slide", "swim"):
            frames = game.assets[f"player/{skin_path}/{action}"].images
            default = game.assets[f"player/default/{action}"].images
            assert len(frames) == len(default), (skin_path, action)
            assert len({img.get_size() for img in frames}) == 1, (skin_path, action)


def test_every_skin_has_a_title_and_description():
    for name in CollectableManager.SKINS:
        info = CollectableManager.SKIN_INFO[name]
        assert info.title.startswith(name) or name == "Default"
        assert info.description
        assert CollectableManager.display_name(name) == info.title


def test_owned_skin_is_not_sold_twice(game):
    cm = game.cm
    cm.kitsune = 0
    cm.coins = 10000
    assert cm.buy_collectable("Kitsune") == "success"
    assert cm.buy_collectable("Kitsune") == "already owned"
    assert cm.kitsune == 1 and cm.coins == 10000 - cm.ITEMS["Kitsune"]


def test_won_skins_are_not_for_sale_and_stay_hidden_until_won(game, monkeypatch):
    from scripts.states.armory import ArmoryState
    from scripts.weapons.armory import owned_skin

    won = [d for d in SKIN_DEFS if d.won]
    assert won and all(d.attr and not d.price for d in won)
    armory = ArmoryState("skins")
    armory.cm.coins = 100_000
    monkeypatch.setattr(armory.cm, "save_collectables", lambda: None)
    for skin in won:
        setattr(armory.cm, skin.attr, 0)
    _, for_sale = armory._category_progress("skins")
    assert armory.items_of("skins") == [d.name for d in SKIN_DEFS if not d.won]
    for total, skin in enumerate(won, for_sale + 1):
        index = CollectableManager.SKINS.index(skin.name)
        assert armory.cm.buy_collectable(skin.name) == "not purchaseable"
        assert owned_skin(armory.cm, index) == 0
        setattr(armory.cm, skin.attr, 1)
        assert armory.items_of("skins")[-1] == skin.name
        assert armory._category_progress("skins")[1] == total
        assert owned_skin(armory.cm, index) == index
    assert armory.cm.coins == 100_000


def test_a_won_skin_is_saved(game, tmp_path, monkeypatch):
    monkeypatch.setattr("scripts.collectableManager.DATA_FILE", str(tmp_path / "collectables.json"))
    cm = CollectableManager(game)
    cm.diver = 1
    cm.save_collectables()
    assert "Diver" in CollectableManager(game).list_owned_skins()


def test_developers_try_won_skins_on_without_winning_them(game, tmp_path, monkeypatch):
    from scripts.weapons.armory import owned_skin

    monkeypatch.setattr("scripts.collectableManager.DATA_FILE", str(tmp_path / "collectables.json"))
    monkeypatch.setenv("DEV_UNLOCK_SKINS", "1")
    cm = CollectableManager(game)
    diver = CollectableManager.SKINS.index("Diver")
    assert "Diver" in cm.list_shown_skins() and owned_skin(cm, diver) == diver
    assert "Homura" not in cm.list_owned_skins()  # those for sale are still bought
    cm.save_collectables()
    monkeypatch.delenv("DEV_UNLOCK_SKINS")
    assert "Diver" not in CollectableManager(game).list_shown_skins()


def test_every_skin_has_its_dash_glow():
    from scripts.lighting import DASH_GLOW_COLORS

    assert len(DASH_GLOW_COLORS) == len(SKIN_DEFS)


def test_replaced_skin_names_map_to_their_successors():
    # Replays and saves made before the redesign name the old skin folders
    for old, new in (("red", "homura"), ("berserker", "oni"), ("diamond", "crystal")):
        assert CollectableManager.SKIN_PATHS[CollectableManager.skin_index(old)] == new
    assert CollectableManager.skin_index("no-such-skin") == 0


def test_large_skin_frames_keep_feet_and_center_on_the_hitbox(game):
    # A 20x22 frame is drawn centered on the 14x18 box with the same bottom edge
    p = game.player
    p.pos = [100, 50]
    small = pygame.Surface((14, 18))
    large = pygame.Surface((20, 22))
    sx, sy = p.sprite_pos(small)
    lx, ly = p.sprite_pos(large)
    assert sx + 7 == lx + 10
    assert sy + 18 == ly + 22


def test_player_uses_selected_skin_animation(game):
    p = game.player
    for skin_idx in range(len(CollectableManager.SKIN_PATHS)):
        p.skin = skin_idx
        p.action = ""  # force set_action to rebuild animation
        p.set_action("idle")
        assert p.animation is not None


# ---------------------------------------------------------------------------
# Settings migration
# ---------------------------------------------------------------------------


def test_settings_clamp_out_of_range_equips(tmp_path, monkeypatch):
    import json

    from scripts.settings import Settings

    cfg = tmp_path / "settings.json"
    cfg.write_text(json.dumps({"selected_weapon": 99, "selected_gear": 42, "selected_skin": -3}))
    monkeypatch.setattr(Settings, "SETTINGS_FILE", str(cfg))
    s = Settings()
    assert s.selected_weapon == 0
    assert s.selected_gear == 0
    assert s.selected_skin == 0
