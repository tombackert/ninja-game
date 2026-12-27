"""The level end, the level-complete screen and the level start (scripts/transitions.py)."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402
import pytest  # noqa: E402

from scripts.banners import SNAP  # noqa: E402
from scripts.constants import TRANSITION_START  # noqa: E402
from scripts.level_info import chapters, level_info  # noqa: E402
from scripts.settings import settings  # noqa: E402
from scripts.state_manager import GameState, LevelCompleteState, MenuState, StateManager  # noqa: E402
from scripts.transitions import LevelOutro, card_lines, iris_center, iris_radius, on_picture, zoom_crop  # noqa: E402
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
    for _ in range(SNAP + 1):
        sm.update(1 / 60)
        pygame.time.wait(1)
    assert g.timer.elapsed_time == time_at_flag  # the time is the time at the flag
    assert g.movement == [False, False]  # the ninja comes to a stop
    assert g.sparks  # burst from the flag as it snaps tight at the top
    assert g.outro.confetti.pieces


def test_the_camera_moves_in_on_the_flag_without_ever_leaving_the_picture(maps):
    sm, gs = _playing(maps)
    g = gs.game
    assert zoom_crop(g, (1280, 720)) is None  # nothing changes while playing
    _to_flag(sm, gs)
    outro = g.outro
    zooms = []
    while isinstance(sm.current, GameState):
        zooms.append(outro.zoom)
        assert outro.iris_radius(400.0) is None  # it never goes black
        crop = zoom_crop(g, (1280, 720))
        if crop is not None:
            assert pygame.Rect(0, 0, 1280, 720).contains(pygame.Rect(crop))
        sm.update(1 / 60)
    assert zooms == sorted(zooms) and zooms[0] == 1 and zooms[-1] == LevelOutro.ZOOM
    x, y = on_picture(g, outro.focus)
    assert 0 <= x <= 1 and 0 <= y <= 1
    assert outro.flash_alpha() == 0 and outro.bars() == 1


def test_a_key_hurries_the_level_end_but_not_before_the_flag_is_up():
    outro = LevelOutro((0, 0))
    outro.hurry()
    assert outro.rate == 1 and LevelOutro.HURRY_FROM > SNAP
    while outro.age < LevelOutro.HURRY_FROM:
        outro.tick()
    outro.hurry()
    left = 0
    while not outro.done:
        outro.tick()
        left += 1
    assert left < (LevelOutro.TOTAL - LevelOutro.HURRY_FROM) / 3


@pytest.mark.parametrize("size", [(1280, 720), (640, 360), (1512, 945)])
@pytest.mark.parametrize("time_ms", [1, 60000, 99999999])
def test_the_level_complete_screen_draws_every_result(size, time_ms):
    """Gold to no medal, a first clear and a slower run, with and without a next level."""
    pygame.init()
    screen = pygame.Surface(size)
    bonus = {"base": 60, "no_death": 30, "new_best": 20, "charm_bonus": 27, "total": 137}
    for level, following, best in ((5, 6, None), (5, None, 50000), (MAP_ID, None, 50000)):
        lcs = LevelCompleteState(
            level,
            following,
            "00:01.00",
            "00:50.00",
            new_best=best is None,
            time_ms=time_ms,
            old_best_ms=best,
            coins=170,
            bonus=bonus,
        )
        assert [n for _, n in lcs.parts] == [33, 60, 30, 20, 27] and sum(n for _, n in lcs.parts) == lcs.coins
        for age in range(LevelCompleteState.INTRO + 2):
            lcs.update(1 / 60)
            if age % 6 == 0:
                lcs.render(screen)
        assert lcs.intro_done
        assert 0 <= lcs._progress() <= 1


def test_the_time_bar_reaches_a_notch_exactly_with_its_medal():
    from scripts.level_info import level_info, medal_for_time
    from scripts.states.level_complete import NOTCHES, TIERS

    info = level_info(5)
    for tier, notch, ms in zip(TIERS, NOTCHES, (info.bronze_ms, info.silver_ms, info.gold_ms)):
        assert medal_for_time(5, ms) == tier
        lcs = LevelCompleteState(5, 6, "", "", time_ms=ms)
        assert lcs._bar_share(ms) == pytest.approx(notch)
        assert lcs._bar_share(ms + 1000) < notch < lcs._bar_share(ms - 1000)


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
    assert lcs.options_keys == ["level_complete.replay", "level_complete.levels", "level_complete.menu"]
    lcs.handle_actions(["menu_down"])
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
    for number, chapter in enumerate(chapters(), start=1):
        first, last = chapter.level_ids[0], chapter.level_ids[-1]
        world = chapter.name.upper()
        assert card_lines(first) == (f"{world}  {number}-1", level_info(first).name)  # the place, not the id
        assert card_lines(last) == (f"{world}  {number}-{len(chapter.level_ids)}", level_info(last).name)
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


def test_a_locked_level_shows_its_whole_preview_under_a_padlock(monkeypatch):
    from scripts import menu_theme
    from scripts.state_manager import LevelsState

    pygame.init()
    frames = []
    monkeypatch.setattr(menu_theme, "draw_media_frame", lambda surface, rect, **_: frames.append(rect.copy()))
    levels = LevelsState()

    def preview(unlocked: bool) -> pygame.Surface:
        levels.progress.is_unlocked = lambda lvl: unlocked
        screen = pygame.Surface((1280, 720))
        levels.render(screen)
        return screen.subsurface(frames[-1]).copy()

    locked, opened = preview(False), preview(True)
    padlock = pygame.mask.from_threshold(locked, (0, 0, 0), (1, 1, 1, 255), opened)
    padlock.invert()  # where the two differ
    (box,) = padlock.get_bounding_rects()
    assert box.center == pytest.approx(locked.get_rect().center, abs=2)
    assert box.w * box.h < locked.get_width() * locked.get_height() * 0.1
