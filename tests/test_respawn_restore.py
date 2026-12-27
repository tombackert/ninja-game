"""A respawn restores the level from memory, exactly as re-reading the map would."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402
import pytest  # noqa: E402

from game import Game  # noqa: E402
from scripts.constants import HEART_COINS  # noqa: E402
from scripts.item_blocks import apply_powerup  # noqa: E402
from scripts.training_env import TrainingEnv  # noqa: E402

LEVEL = 6  # coins, enemies, and coins and spawners placed offgrid
BLOCK_LEVEL = 7  # ? blocks


def _state(g):
    return (
        sorted((loc, t["type"], t["variant"], tuple(t["pos"])) for loc, t in g.tilemap.tilemap.items()),
        [(t["type"], t["variant"], tuple(t["pos"])) for t in g.tilemap.offgrid_tiles],
        [(e.id, list(e.pos)) for e in g.enemies],
        [list(c.pos) for c in g.cm.coin_list],
        [list(p.pos) for p in g.players],
    )


def _play(g):
    """Change what a run changes and a respawn at the start puts back: defeat an enemy, pull a coin, move."""
    g.enemies.pop(0)
    g.cm.coin_list[0].pos[0] += 9
    g.player.pos = [0.0, 0.0]


def test_respawn_restores_the_level_without_reading_the_map(monkeypatch):
    pygame.init()
    g = Game()
    g.load_level(LEVEL)
    assert g.enemies and g.cm.coin_list

    _play(g)
    g.tilemap.loaded_path = None  # previous behaviour: parse the map file again
    g.load_level(LEVEL, lives=2, respawn=True)
    reloaded = _state(g)

    _play(g)
    loads = []
    monkeypatch.setattr(g.tilemap, "load", lambda *a, **k: loads.append(a))
    g.load_level(LEVEL, lives=2, respawn=True)

    assert loads == []
    assert _state(g) == reloaded


def test_other_level_is_read_from_its_file():
    pygame.init()
    g = Game()
    g.load_level(LEVEL)
    g.load_level(0, respawn=True)

    assert g.tilemap.loaded_path == "data/maps/0.json"


def _collect(g, n) -> int:
    """The ninja takes `n` coins; how many that were (some lie on top of each other)."""
    lying = len(g.cm.coin_list)
    for coin in g.cm.coin_list[:n]:
        g.cm.update(coin.rect.copy())
    return lying - len(g.cm.coin_list)


def _at_the_banner(g):
    """From here on a respawn goes on with the run (Game.midway)."""
    g.player.respawn_pos = [g.level_start[0] + 32, g.level_start[1]]


def _open_block(g):
    g.item_blocks._trigger(next(iter(g.item_blocks.blocks)), g.player, g)
    return [entry["spent"] for entry in g.item_blocks.blocks.values()]


def _start(level=LEVEL, coins=500):
    pygame.init()
    g = Game()
    g.cm.coins = coins
    g.load_level(level)
    return g


def test_a_respawn_at_the_banner_leaves_the_level_as_it_was():
    g = _start()
    _at_the_banner(g)
    found = _collect(g, 5)
    lying = [tuple(c.pos) for c in g.cm.coin_list]
    g.cm.coin_list[0].pos[0] += 9  # a coin magnet pulls it
    defeated = g.enemies.pop(1)
    defeated.die(killer=g.player)
    standing = [e.spawn for e in g.enemies]
    g.enemies[0].pos[0] += 5
    assert g.cm.coins == 500 + found + 1

    for lives in (2, 1):
        g.load_level(LEVEL, lives=lives, respawn=True)
        assert g.cm.coins == 500 + found + 1
        assert [tuple(c.pos) for c in g.cm.coin_list] == lying
        assert [tuple(c.rect.topleft) for c in g.cm.coin_list] == [(int(x), int(y)) for x, y in lying]
        assert [e.spawn for e in g.enemies] == standing and tuple(g.enemies[0].pos) == standing[0]
    assert not [t for t in g.tilemap.offgrid_tiles if t["type"] == "coin"]  # none is left as a mere picture


def test_opened_blocks_stay_open_after_a_respawn_at_the_banner():
    g = _start(BLOCK_LEVEL)
    _at_the_banner(g)
    spent = _open_block(g)
    assert any(spent) and len(g.item_blocks.pickups) == 1
    g.load_level(BLOCK_LEVEL, lives=2, respawn=True)
    assert [entry["spent"] for entry in g.item_blocks.blocks.values()] == spent
    assert len(g.item_blocks.pickups) == 1  # what came out still waits
    g.load_level(BLOCK_LEVEL)
    assert not any(entry["spent"] for entry in g.item_blocks.blocks.values())


def test_a_respawn_at_the_start_brings_back_all_but_the_coins():
    """The clock starts again, so the enemies and blocks are back; nothing pays twice."""
    g = _start(BLOCK_LEVEL)
    enemies = [e.spawn for e in g.enemies]
    found = _collect(g, 5)
    lying = len(g.cm.coin_list)
    _open_block(g)
    apply_powerup(g.player, g, "Heart", (0, 0), (3, 4))  # full lives: it pays coins
    g.enemies.pop(0).die(killer=g.player)
    coins = 500 + found + HEART_COINS + 1
    assert g.cm.coins == coins

    for _ in range(2):
        g.load_level(BLOCK_LEVEL, lives=2, respawn=True)
        assert g.cm.coins == coins and len(g.cm.coin_list) == lying and g.hearts_taken == {(3, 4)}
        assert [e.spawn for e in g.enemies] == enemies
        assert not any(entry["spent"] for entry in g.item_blocks.blocks.values()) and not g.item_blocks.pickups
        g.enemies.pop(0).die(killer=g.player)
        assert g.cm.coins == coins
    g.enemies.pop(0).die(killer=g.player)  # another one
    assert g.cm.coins == coins + 1

    g.load_level(BLOCK_LEVEL)  # a new run
    assert len(g.cm.coin_list) == lying + found and all(e.pays for e in g.enemies)


@pytest.mark.parametrize("weapon", ["sword", "bullet"])
def test_a_defeated_enemy_pays_once_whatever_strikes_it(weapon):
    g = _start()
    for pays in (True, False):
        enemy = g.enemies[0]
        enemy.pays = pays
        coins, count = g.cm.coins, len(g.enemies)
        if weapon == "sword":
            g.player.grant_run_weapon("Sword")
            g.player.pos = [enemy.pos[0] - 8, enemy.pos[1]]
            g.player.flip, g.player.shoot_cooldown = False, 0
            g.player.shoot()
        else:
            x, y = enemy.rect().center
            g.projectiles.spawn(x, y, 0.1, "player")
            g.projectiles.update(g.tilemap, [], g.enemies)
        assert len(g.enemies) < count and g.cm.coins == coins + (count - len(g.enemies)) * pays


def test_a_training_episode_is_a_new_run():
    env = TrainingEnv(level_id=LEVEL)
    env.reset()
    g = env.game
    lying, enemies = len(g.cm.coin_list), len(g.enemies)
    _collect(g, 5)
    g.enemies.pop(0)
    env.reset()
    assert len(g.cm.coin_list) == lying and len(g.enemies) == enemies and all(e.pays for e in g.enemies)
