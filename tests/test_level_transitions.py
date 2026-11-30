"""The level end, the level-complete screen and the level start (scripts/transitions.py)."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402
import pytest  # noqa: E402

from scripts.constants import TRANSITION_START  # noqa: E402
from scripts.settings import settings  # noqa: E402
from scripts.state_manager import GameState, LevelCompleteState, MenuState, StateManager  # noqa: E402
from scripts.transitions import IRIS_SPOT, LevelOutro, card_lines, iris_center, iris_radius  # noqa: E402
import test_death_log as _dl  # noqa: E402

MAP_ID = _dl.MAP_ID
maps = _dl.maps
scratch_saves = _dl.scratch_saves
FLAG = (58 * 16.0, (_dl.GROUND - 1) * 16.0)


@pytest.fixture(autouse=True)
def campaign_level(monkeypatch):
    """Select the test map without writing data/settings.json."""
    monkeypatch.setattr(settings, "flush", lambda *a, **k: None)
    before = settings.selected_level
    settings.selected_level = MAP_ID
    yield
    settings._selected_level = before


def _playing(maps) -> tuple[StateManager, GameState]:
    pygame.init()
    sm = StateManager()
    sm.set(GameState())
    gs = sm.current
    assert gs.game.level == MAP_ID
    for _ in range(5):
        sm.update(1 / 60)
    return sm, gs


def _to_flag(sm, gs) -> None:
    gs.game.player.pos = list(FLAG)
    gs.game.player.velocity = [0, 0]
    sm.update(1 / 60)
    assert gs.game.endpoint and gs.game.outro is not None


def test_a_level_opens_on_the_ninja_with_the_camera_already_there(maps):
    sm, gs = _playing(maps)
    g = gs.game
    g.load_level(MAP_ID)
    assert g.transition == TRANSITION_START
    cx, cy = iris_center(g)
    assert abs(cx - g.view_w / 2) <= 1 and abs(cy - g.view_h / 2) <= 1
    # The iris grows as the level opens and is gone once it is open
    radii = []
    for t in (-30, -20, -10, -1):
        g.transition = t
        radii.append(iris_radius(g, (cx, cy)))
    assert radii == sorted(radii) and radii[0] < 1
    g.transition = 0
    assert iris_radius(g, (cx, cy)) is None


def test_the_flag_holds_the_picture_stops_the_clock_and_takes_no_more_input(maps):
    sm, gs = _playing(maps)
    g = gs.game
    _to_flag(sm, gs)
    assert g.hitstop > 0  # the picture holds at the flag
    time_at_flag = g.timer.elapsed_time
    g.movement = [False, True]
    gs.handle_actions(["jump"])
    for _ in range(LevelOutro.HOLD + 10):
        sm.update(1 / 60)
        pygame.time.wait(1)
    assert g.timer.elapsed_time == time_at_flag  # the time is the time at the flag
    assert g.movement == [False, False]  # the ninja comes to a stop
    assert g.sparks  # burst from the flag once the hold ends


def test_the_outro_closes_to_a_spotlight_then_shuts():
    outro = LevelOutro((0, 0))
    far = 400.0
    assert outro.iris_radius(far) is None  # the hold shows the whole picture
    seen = []
    while not outro.done:
        outro.tick()
        seen.append(outro.iris_radius(far))
    radii = [r for r in seen if r is not None]
    assert radii[0] > 300 and radii[-1] == 0
    assert any(abs(r - IRIS_SPOT) < 3 for r in radii)  # the spotlight on the ninja
    assert outro.flash_alpha() == 0


def test_the_level_complete_screen_comes_after_the_outro_with_the_run_and_a_backdrop(maps):
    sm, gs = _playing(maps)
    g = gs.game
    screen = pygame.Surface((320, 180))
    _to_flag(sm, gs)
    time_at_flag = g.timer.elapsed_time
    frames = 0
    while isinstance(sm.current, GameState):
        sm.render(screen)
        sm.update(1 / 60)
        frames += 1
        assert frames < 200
    assert frames >= g.outro.total - 2
    done = sm.current
    assert isinstance(done, LevelCompleteState)
    assert done.time_ms == time_at_flag and done.time_str == g.timer.format_time(time_at_flag)
    assert done.backdrop is not None and done.backdrop.get_size() == (320, 180)
    assert done.new_best  # the first clear of the map
    done.render(screen)  # draws over the backdrop


def test_the_level_complete_screen_ignores_early_keys_and_fades_out_on_a_choice(maps):
    pygame.init()
    sm = StateManager()
    lcs = LevelCompleteState(MAP_ID, None, "00:12.34", "00:10.00", time_ms=12340, old_best_ms=10000)
    sm.set(lcs)
    screen = pygame.Surface((640, 360))
    assert not lcs.accepts_input
    lcs.handle_actions(["menu_select"])  # a key held from the level
    sm.update(1 / 60)
    assert lcs.enter is False and lcs._leaving is None
    for _ in range(LevelCompleteState.INPUT_DELAY):
        sm.update(1 / 60)
    # A select before everything is in shows it all instead of picking
    lcs.handle_actions(["menu_select"])
    sm.update(1 / 60)
    assert lcs.intro_done and lcs._leaving is None
    lcs.render(screen)
    # Menu is the last option; choosing it fades out first
    lcs.handle_actions(["menu_down"])
    assert lcs.options_keys[lcs.widget.selected_index] == "level_complete.menu"
    lcs.handle_actions(["menu_select"])
    for _ in range(LevelCompleteState.FADE_OUT - 1):
        sm.update(1 / 60)
        lcs.render(screen)
        assert sm.current is lcs
    sm.update(1 / 60)
    assert isinstance(sm.current, MenuState)


def test_a_respawn_shows_no_level_card_but_a_new_level_does(maps):
    sm, gs = _playing(maps)
    g = gs.game
    assert g.level_card is not None
    g.load_level(MAP_ID, respawn=True)
    assert g.level_card is None
    g.load_level(MAP_ID)
    assert g.level_card == 0


def test_the_level_card_names_chapter_and_place_in_it():
    assert card_lines(41) == ("SKY ISLANDS  1-2", "First Steps")  # the place in the campaign, not the id
    assert card_lines(1) == ("SKY ISLANDS  1-3", "Island Hop")
    assert card_lines(9) == ("UNDERGROUND  2-1", "Root Caves")
    assert card_lines("calibration") == ("", "calibration")


def test_enter_in_the_level_menu_plays_the_level_after_a_fade(maps):
    from scripts.state_manager import LevelsState

    pygame.init()
    sm = StateManager()
    levels = LevelsState()
    sm.set(levels)
    levels.progress.is_unlocked = lambda lvl: True
    levels.levels[0] = MAP_ID  # the test map in the first row
    levels.widget.selected_index = 0
    settings.selected_level = levels.levels[1]
    screen = pygame.Surface((1280, 720))
    levels.handle_actions(["menu_select"])
    for _ in range(LevelsState.FADE_OUT - 1):
        sm.update(1 / 60)
        levels.render(screen)
        assert sm.current is levels
        levels.handle_actions(["menu_back"])  # no way back once it starts
    assert not levels.request_back
    sm.update(1 / 60)
    assert isinstance(sm.current, GameState) and sm.current.game.level == MAP_ID
    assert sm.current.game.level_card == 0  # it opens like any level


def test_a_locked_level_in_the_level_menu_stays_put_and_shakes():
    from scripts.state_manager import LevelsState

    pygame.init()
    sm = StateManager()
    levels = LevelsState()
    sm.set(levels)
    levels.progress.is_unlocked = lambda lvl: False
    levels.handle_actions(["menu_select"])
    sm.update(1 / 60)
    levels.render(pygame.Surface((1280, 720)))
    assert sm.current is levels and levels._leaving is None
    assert levels._shake > 0
