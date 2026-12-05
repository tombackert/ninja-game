"""Multiplayer coins go into the campaign wallet: the server counts what each
player earns in the session (never reset between rounds, the level-clear
bonus at the flag), and each client adds it to its own saved coins."""

from __future__ import annotations

import os

import pygame
import pytest

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

from scripts.collectableManager import level_clear_bonus  # noqa: E402
from scripts.multiplayer_state import MultiplayerGameState  # noqa: E402
from scripts.network.headless_game import MODE_COOP, HeadlessGame  # noqa: E402
from scripts.weapons.armory import Armory  # noqa: E402


@pytest.fixture(autouse=True)
def init_pygame():
    pygame.init()
    yield


def _play(hg: HeadlessGame) -> None:
    hg.start_round()
    while hg.phase != "playing":
        hg.simulate_tick()


def _finish(hg: HeadlessGame, player) -> None:
    flag = hg.flags[0]
    player.pos = [float(flag.x), float(flag.y)]
    player.velocity = [0, 0]
    hg.simulate_tick()


def _clear_bonus(level: int, **kw) -> int:
    return level_clear_bonus(level, **kw)["total"]


def test_coins_carry_over_rounds_and_levels():
    hg = HeadlessGame(level=0, mode=MODE_COOP, countdown_ticks=1, host_controlled=True)
    p = hg.add_player(1, name="Tom")
    _play(hg)
    hg.award_coin(1, 5)
    _finish(hg, p)
    assert hg.phase == "finished"
    earned = p.mp_coins
    assert earned == 5 + _clear_bonus(0, no_death=True)

    hg.advance_level(hg.next_level)
    _play(hg)
    assert p.mp_coins == earned  # a new round or level keeps the session's coins


def test_clear_bonus_without_no_death_bonus_after_a_lost_life():
    hg = HeadlessGame(level=0, mode=MODE_COOP, countdown_ticks=1, host_controlled=True)
    p = hg.add_player(1, name="Tom")
    _play(hg)
    p.lives -= 1  # a hit
    hg.simulate_tick()
    _finish(hg, p)
    assert p.mp_coins == _clear_bonus(0, no_death=False)


def test_clear_bonus_counts_the_upgraded_lucky_charm():
    hg = HeadlessGame(level=0, mode=MODE_COOP, countdown_ticks=1, host_controlled=True)
    p = hg.add_player(1, name="Tom", armory=Armory({"Lucky Charm": 3}))
    _play(hg)
    _finish(hg, p)
    assert p.mp_coins == _clear_bonus(0, no_death=True, charm_level=3) > _clear_bonus(0, no_death=True)


class _Cm:
    def __init__(self, coins: int) -> None:
        self.coins = coins
        self.saved: list[int] = []

    def save_collectables(self) -> None:
        self.saved.append(self.coins)


class _Game:
    def __init__(self, coins: int) -> None:
        self.cm = _Cm(coins)


def _client(wallet: int) -> MultiplayerGameState:
    state = MultiplayerGameState(player_name="Tom")
    state._game = _Game(wallet)
    state._autopilot = ""
    state._wallet_base = wallet
    return state


def test_client_adds_earned_coins_to_the_saved_wallet():
    state = _client(500)
    state._credit_coins(3)
    state._credit_coins(10)
    assert state._game.cm.coins == 510  # the HUD shows the wallet, as in the campaign
    state._credit_coins(0)  # rejoined: the server counts from 0 again
    state._credit_coins(4)
    assert state._game.cm.coins == 514
    state._save_wallet()
    assert state._game.cm.saved == [514]


def test_client_saves_nothing_without_earnings_or_in_scripted_runs():
    state = _client(500)
    state._save_wallet()
    assert state._game.cm.saved == []
    state._autopilot = "runner"
    state._credit_coins(7)
    state._save_wallet()
    assert state._game.cm.saved == []
