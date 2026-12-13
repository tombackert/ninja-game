"""Regression: a long wall-slide must not count as a fatal fall (AIR_TIME_FATAL),
neither in single player nor on the multiplayer server, while a real fall off
the wall still does."""

from __future__ import annotations

import pygame
import pytest

from scripts.constants import AIR_TIME_FATAL
from scripts.network.headless_game import MODE_COOP, HeadlessGame
from scripts.settings import settings
from scripts.state_manager import GameState
from scripts.tilemap import Tilemap

SLIDE_FRAMES = AIR_TIME_FATAL + 60


@pytest.fixture(autouse=True)
def _neutral_gear(monkeypatch):
    """Keep the tests independent of local data/settings.json gear."""
    monkeypatch.setattr(settings, "selected_gear", 0)


def _tall_wall(tm: Tilemap, p) -> None:
    """One tall stone wall at x=12 (y=-20..9), nothing else; `p` flush against it, high up."""
    tm.tilemap = {f"12;{y}": {"type": "stone", "variant": 0, "pos": [12, y]} for y in range(-20, 10)}
    tm.offgrid_tiles = []
    tm.water = {}
    tm.kill_y = None  # only AIR_TIME_FATAL can end a fall here
    p.pos = [12 * 16 - p.size[0], -18 * 16]
    p.velocity = [0, 0]
    p.air_time = 10
    p.jumps = 0
    p.air_jumps = 0
    p.wall_slide = False
    p.dashing = 0


def _single_player():
    state = GameState(level=0)
    g = state.game
    g.enemies = []
    g.replay.ghost = None
    g.tilemap = Tilemap(g, tile_size=16)
    g.hazards = None
    g.flags = []
    g.checkpoints = []
    _tall_wall(g.tilemap, g.player)
    state._input_buffer.reset()
    return state, g, g.player


def _step(state: GameState) -> None:
    state.handle([])
    state.update(1 / 60)


def test_long_wall_slide_does_not_kill():
    state, g, p = _single_player()
    lives = p.lives
    g.movement = [False, True]  # hold toward the wall

    for _ in range(SLIDE_FRAMES):
        _step(state)
        assert g.dead == 0

    assert p.wall_slide is True
    assert p.lives == lives


def test_falling_off_the_wall_is_still_fatal():
    state, g, p = _single_player()
    g.movement = [False, True]
    for _ in range(SLIDE_FRAMES):
        _step(state)
    assert g.dead == 0

    # Let go and push away: a free fall with nothing below
    g.movement = [True, False]
    for _ in range(AIR_TIME_FATAL + 10):
        _step(state)
        if g.dead:
            break
    assert p.wall_slide is False
    assert g.dead > 0


def test_long_wall_slide_does_not_cost_a_life_on_the_server():
    pygame.init()
    hg = HeadlessGame(level=0, mode=MODE_COOP, countdown_ticks=1, host_controlled=True)
    p = hg.add_player(1, name="A")
    hg.start_round()
    while hg.phase != "playing":
        hg.simulate_tick()
    hg.enemies = []
    _tall_wall(hg.tilemap, p)
    lives = p.lives

    for _ in range(SLIDE_FRAMES):
        hg._pending_inputs[1] = (1, 0)  # hold toward the wall
        hg.simulate_tick()

    assert p.wall_slide is True
    assert p.lives == lives
