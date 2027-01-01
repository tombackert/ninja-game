"""Tests for one-key instant restart (R) during single-player gameplay."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("NINJA_GAME_TESTING", "1")

import pygame  # noqa: E402
import pytest  # noqa: E402

from scripts.collectableManager import CollectableManager  # noqa: E402
from scripts.constants import QUICK_RESTART_TRANSITION  # noqa: E402
from scripts.settings import settings  # noqa: E402
from scripts.states.game import GameState  # noqa: E402
from scripts.story import Talk  # noqa: E402


@pytest.fixture(autouse=True)
def _no_settings_io(monkeypatch):
    monkeypatch.setattr(settings, "_ghost_enabled", True)
    monkeypatch.setattr(settings, "_ghost_mode", "best")


def _press_r(gs: GameState) -> None:
    gs.handle([pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_r})])


def test_instant_restart_resets_run_immediately_without_losing_a_life(monkeypatch):
    gs = GameState(level=1)
    g = gs.game
    monkeypatch.setattr(g.cm, "save_collectables", lambda: None)

    start_pos = list(g.level_start)
    # Move forward, lose a life, simulate reaching a checkpoint, advance ghost & timer
    g.player.lives = 1
    g.player.pos = [start_pos[0] + 64.0, start_pos[1]]
    g.player.respawn_pos = [start_pos[0] + 64.0, start_pos[1]]
    g.player.checkpoints_reached = {0}
    g.saves = 0
    for _ in range(20):
        gs.update(1 / 60)
    assert g.replay.ghost is not None and g.replay.ghost.tick > 0

    _press_r(gs)

    assert g.dead == 0
    assert g.player.lives == g.start_lives
    assert list(g.player.pos) == start_pos
    assert list(g.player.respawn_pos) == start_pos
    assert not getattr(g.player, "checkpoints_reached", None)
    assert g.saves == 1
    assert g.transition == QUICK_RESTART_TRANSITION
    assert g.level_card is None
    assert g.replay.ghost is not None and g.replay.ghost.tick == 0
    assert g.replay.recording is not None and g.replay.recording.data.duration_frames == 0


def test_instant_restart_aborts_death_fade_immediately(monkeypatch):
    gs = GameState(level=1)
    g = gs.game
    monkeypatch.setattr(g.cm, "save_collectables", lambda: None)

    g.dead = 15
    g.player.lives = 1
    _press_r(gs)

    assert g.dead == 0
    assert g.player.lives == g.start_lives
    assert g.outro is None
    assert g.transition == QUICK_RESTART_TRANSITION


def test_instant_restart_preserves_collected_coins(monkeypatch):
    gs = GameState(level=1)
    g = gs.game
    saved = []
    monkeypatch.setattr(g.cm, "save_collectables", lambda: saved.append(g.cm.coins))

    before = g.cm.coins
    g.cm.coins = before + 7
    _press_r(gs)

    assert g.cm.coins == before + 7
    assert saved == [before + 7]


def test_instant_restart_ignored_at_flag_and_during_conversation(monkeypatch):
    gs = GameState(level=1)
    g = gs.game
    monkeypatch.setattr(g.cm, "save_collectables", lambda: None)

    loads_before = g.loads
    g.talk = Talk("boss_before")
    _press_r(gs)
    assert g.loads == loads_before

    g.talk = None
    g.endpoint = True
    _press_r(gs)
    assert g.loads == loads_before


def test_instant_restart_clears_boss_barriers(monkeypatch):
    gs = GameState(level=42)
    g = gs.game
    monkeypatch.setattr(g.cm, "save_collectables", lambda: None)

    g.tilemap.set_barrier([(0, 0)], True)
    assert (0, 0) in g.tilemap.barriers
    _press_r(gs)
    assert (0, 0) not in g.tilemap.barriers
    assert g.boss is not None and not g.boss.awake


def test_nothing_pays_twice_after_an_instant_restart(monkeypatch):
    gs = GameState(level=4)
    g = gs.game
    monkeypatch.setattr(g.cm, "save_collectables", lambda: None)
    coins = len(g.cm.coin_list)
    assert coins
    g.player.pos = list(g.cm.coin_list[0].pos)
    for _ in range(3):
        g.cm.update(g.player.rect())
    left, purse = len(g.cm.coin_list), g.cm.coins
    assert left < coins
    _press_r(gs)
    assert (len(g.cm.coin_list), g.cm.coins) == (left, purse)


def test_a_start_pass_counts_for_every_try_at_the_level(monkeypatch):
    gs = GameState(level=0)
    g = gs.game
    monkeypatch.setattr(g.cm, "save_collectables", lambda: None)
    g.cm.sword, g.cm.start_token = 1, 2
    monkeypatch.setattr(settings, "flush", lambda: None)
    before = settings.selected_weapon
    settings.selected_weapon = CollectableManager.WEAPONS.index("Sword")
    g.load_level(1)
    assert (g.cm.start_token, g.player.run_weapon) == (1, "Sword")
    _press_r(gs)
    _press_r(gs)
    assert (g.cm.start_token, g.player.run_weapon) == (1, "Sword")
    # Without one on this level a restart takes none
    g.load_level(0)
    g.level = 1
    g.start_pass = False
    _press_r(gs)
    assert (g.cm.start_token, g.player.run_weapon) == (1, "Default")
    settings.selected_weapon = before


def test_a_boss_beaten_stands_again_after_an_instant_restart(monkeypatch):
    gs = GameState(level=42)
    g = gs.game
    monkeypatch.setattr(g.cm, "save_collectables", lambda: None)
    g.boss_beaten = True
    _press_r(gs)
    assert g.boss is not None and not g.boss.beaten


def test_keys_held_over_the_restart_are_part_of_the_recorded_run(monkeypatch):
    gs = GameState(level=1)
    g = gs.game
    monkeypatch.setattr(g.cm, "save_collectables", lambda: None)
    gs.handle([pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_RIGHT})])
    for _ in range(5):
        gs.update(1 / 60)
    _press_r(gs)
    gs.handle_actions([])
    assert g.movement[1]
    assert "right" in g.replay.recording.data.inputs[0]["inputs"]
