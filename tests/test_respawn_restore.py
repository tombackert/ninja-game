"""A respawn restores the level from memory, exactly as re-reading the map would."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402

from game import Game  # noqa: E402
from scripts.constants import HEART_COINS  # noqa: E402
from scripts.item_blocks import apply_powerup  # noqa: E402

LEVEL = 6  # coins, enemies, and coins and spawners placed offgrid


def _state(g):
    return (
        sorted((loc, t["type"], t["variant"], tuple(t["pos"])) for loc, t in g.tilemap.tilemap.items()),
        [(t["type"], t["variant"], tuple(t["pos"])) for t in g.tilemap.offgrid_tiles],
        [(e.id, list(e.pos)) for e in g.enemies],
        [list(c.pos) for c in g.cm.coin_list],
        [list(p.pos) for p in g.players],
    )


def _play(g):
    """Change what a run changes: defeat an enemy, collect a coin, move."""
    g.enemies.pop(0)
    g.cm.coin_list.pop(0)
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


def test_a_respawn_takes_back_the_coins_it_puts_back():
    pygame.init()
    g = Game()
    g.cm.coins = 500
    g.load_level(LEVEL)
    lying = len(g.cm.coin_list)
    first = _collect(g, 5)
    g.enemies[0].die(killer=g.player)  # enemies come back as well
    assert g.cm.coins == 500 + first + 1

    g.load_level(LEVEL, lives=2, respawn=True)
    assert g.cm.coins == 500 and len(g.cm.coin_list) == lying
    second = _collect(g, 2)
    assert g.cm.coins == 500 + second  # without the first ones

    g.load_level(LEVEL)  # a new run: the coins of the last one are safe
    assert g.cm.coins == 500 + second
    _collect(g, 2)
    g.load_level(LEVEL, respawn=True)
    assert g.cm.coins == 500 + second


def test_coins_for_what_does_not_come_back_survive_a_respawn():
    pygame.init()
    g = Game()
    g.load_level(LEVEL)
    before = g.cm.coins
    apply_powerup(g.player, g, "Heart", (0, 0), (3, 4))  # full lives: it pays coins
    found = _collect(g, 3)
    assert g.cm.coins == before + HEART_COINS + found
    g.load_level(LEVEL, respawn=True)
    assert g.cm.coins == before + HEART_COINS
