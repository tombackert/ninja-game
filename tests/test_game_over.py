"""Game over (last life gone) and Restart in the pause menu."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402
import pytest  # noqa: E402

import app  # noqa: E402
from scripts import collectableManager, death_log  # noqa: E402
from scripts.collectableManager import CollectableManager  # noqa: E402
from scripts.constants import AIR_TIME_FATAL, QUICK_RESTART_TRANSITION, RESPAWN_DEAD_THRESHOLD  # noqa: E402
from scripts.input_router import InputRouter  # noqa: E402
from scripts.settings import settings  # noqa: E402
from scripts.state_manager import (  # noqa: E402
    GameOverState,
    GameState,
    MenuState,
    PauseState,
    StateManager,
    fresh_game_state,
)
import test_death_log as _dl  # noqa: E402

# The death log tests' scratch map, log folder and save redirection
MAP_ID = _dl.MAP_ID
maps = _dl.maps
deaths = _dl.deaths
scratch_saves = _dl.scratch_saves

REAL_SAVE = CollectableManager.save_collectables  # (scratch_saves switches it off)

DEATH_FRAMES = AIR_TIME_FATAL + 2 * RESPAWN_DEAD_THRESHOLD + 60


@pytest.fixture(autouse=True)
def campaign_level(monkeypatch):
    """Select the test map as the campaign level without writing data/settings.json."""
    monkeypatch.setattr(settings, "flush", lambda *a, **k: None)
    before = settings.selected_level
    settings.selected_level = MAP_ID
    yield
    settings._selected_level = before


def _running(sm: StateManager) -> GameState:
    pygame.init()
    sm.set(GameState())
    gs = sm.current
    assert isinstance(gs, GameState) and gs.game.level == MAP_ID
    for _ in range(5):
        gs.update(1 / 60)
    return gs


def _lose_last_life(sm: StateManager, gs: GameState) -> None:
    g = gs.game
    g.player.lives = 1
    g.player.pos = [12 * 16.0, 17 * 16.0]  # over the pit
    g.player.velocity = [0, 0]
    for _ in range(DEATH_FRAMES):
        if sm.current is not gs:
            return
        sm.update(1 / 60)
        if g.dead and g.player.lives > 0:
            g.player.lives = 0  # the fall takes the last life, as a bullet would
    raise AssertionError("no game over")


def _press(sm, router, key):
    actions = router.process([pygame.event.Event(pygame.KEYDOWN, {"key": key})], sm.current.name)
    sm.handle_actions(actions)
    sm.update(1 / 60)


def test_the_last_life_lost_shows_the_game_over_screen(maps, deaths):
    sm = StateManager()
    gs = _running(sm)
    _lose_last_life(sm, gs)
    over = sm.current
    assert isinstance(over, GameOverState) and over.level == MAP_ID
    # the death ends the attempt; leaving the game adds no "quit" line
    events = [line["event"] for line in death_log.read(MAP_ID, str(deaths))]
    assert events == ["death"]
    assert death_log.read(MAP_ID, str(deaths))[0]["restart"] is True
    over.render(pygame.Surface((1280, 720)))


def _fade_out(sm) -> None:
    """The frames the game over screen takes to fade out after a choice."""
    for _ in range(GameOverState.FADE_OUT):
        sm.update(1 / 60)


def test_game_over_ignores_input_at_first_then_try_again_starts_over(maps, deaths):
    sm = StateManager()
    router = InputRouter()
    _lose_last_life(sm, _running(sm))
    over = sm.current
    _press(sm, router, pygame.K_RETURN)  # still holding keys from play
    assert sm.current is over and over._leaving is None
    over._age = GameOverState.INPUT_DELAY
    _press(sm, router, pygame.K_RETURN)  # before all is in: shows it all instead of picking
    assert over.intro_done and over._leaving is None
    _press(sm, router, pygame.K_RETURN)  # "Try Again" is selected first
    assert sm.current is over  # fading out
    _fade_out(sm)
    fresh = sm.current
    assert isinstance(fresh, GameState) and fresh.game.level == MAP_ID
    assert fresh.game.player.lives == 3


def test_game_over_to_menu(maps, deaths):
    sm = StateManager()
    router = InputRouter()
    _lose_last_life(sm, _running(sm))
    sm.current._age = GameOverState.INTRO
    _press(sm, router, pygame.K_DOWN)
    _press(sm, router, pygame.K_RETURN)
    _fade_out(sm)
    assert isinstance(sm.current, MenuState)


def test_the_last_life_drains_the_world_to_grey_and_stops_the_clock(maps, deaths):
    from scripts.transitions import GameOverOutro

    sm = StateManager()
    gs = _running(sm)
    g = gs.game
    g.player.lives = 1
    g.player.take_hit("bullet")
    screen = pygame.Surface((320, 180))
    frames = 0
    clock = None
    while sm.current is gs:
        sm.update(1 / 60)
        sm.render(screen)
        pygame.time.wait(1)
        if isinstance(g.outro, GameOverOutro):
            clock = g.timer.elapsed_time if clock is None else clock
            assert g.timer.elapsed_time == clock  # the run's time stops at the last death
        frames += 1
        assert frames < 300
    assert isinstance(g.outro, GameOverOutro) and g.outro.done and g.outro.gray() == GameOverOutro.GRAY_MAX
    over = sm.current
    assert isinstance(over, GameOverState)
    assert over.time_ms == clock and over.backdrop is not None
    over.render(screen)


def test_restart_in_the_pause_menu_starts_the_level_over(maps, deaths):
    sm = StateManager()
    router = InputRouter()
    gs = _running(sm)
    gs.game.player.lives = 1
    sm.push(PauseState())
    pause = sm.current
    assert pause.options_keys == ["menu.resume", "menu.restart", "level_complete.menu"]
    _press(sm, router, pygame.K_DOWN)
    _press(sm, router, pygame.K_RETURN)
    assert pause.closed and pause.restart_requested and not pause.return_to_menu
    # what app.py does with it
    sm.pop()
    sm.set(fresh_game_state(sm.current.game.level))
    assert sm.current is not gs and sm.current.game.player.lives == 3


def test_r_restarts_from_the_pause_menu(maps):
    sm = StateManager()
    _running(sm)
    sm.push(PauseState())
    _press(sm, InputRouter(), pygame.K_r)
    assert sm.current.closed and sm.current.restart_requested


def test_a_restart_from_the_pause_menu_is_as_quick_as_the_key(maps):
    sm = StateManager()
    gs = _running(sm)
    g = gs.game
    for _ in range(30):
        gs.update(1 / 60)
    g.movement = [False, True]  # held when the game was paused, let go in the menu
    loads = g.loads
    sm.push(PauseState())
    _press(sm, InputRouter(), pygame.K_r)
    app._dispatch_state_transitions(sm, None, None)
    assert sm.current is gs and g.loads == loads + 1
    assert list(g.player.pos) == list(g.level_start) and g.movement == [False, False]
    assert g.level_card is None and g.transition == QUICK_RESTART_TRANSITION


def test_r_on_the_game_over_screen_is_one_more_try_at_once(maps, deaths):
    sm = StateManager()
    gs = _running(sm)
    _lose_last_life(sm, gs)
    over = sm.current
    over._age = GameOverState.INPUT_DELAY
    _press(sm, InputRouter(), pygame.K_r)
    fresh = sm.current
    assert isinstance(fresh, GameState) and fresh is not gs and fresh.game.level == MAP_ID
    assert fresh.game.level_card is None
    assert QUICK_RESTART_TRANSITION <= fresh.game.transition <= 0  # (not the long one of a new level)


def test_a_multiplayer_pause_offers_no_restart():
    class _Multiplayer:
        def network_idle_update(self):
            pass

    pygame.init()
    pause = PauseState()
    pause.on_enter(_Multiplayer())
    assert "menu.restart" not in pause.options_keys
    pause.handle_actions(["pause_restart"])
    assert not pause.restart_requested and not pause.closed


def test_a_named_map_restarts_by_name(maps, monkeypatch):
    seen = []
    monkeypatch.setattr(GameState, "__init__", lambda self, level=None: seen.append(level))
    fresh_game_state("calibration")
    assert seen == ["calibration"]


def test_the_game_over_backdrop_has_no_alpha_to_lose():
    """On macOS the window is ARGB: a backdrop in its format ended up with alpha 0
    under the red veil, and every outlined text showed its whole box."""
    pygame.init()
    over = GameOverState(level=MAP_ID)
    screen = pygame.Surface((1280, 720), pygame.SRCALPHA)  # the window's ARGB format
    over.render(screen)
    # (the headless display is not ARGB, so the buffer's own format is checked)
    assert over._backdrop.get_masks()[3] == 0
    assert screen.get_at((100, 600)).a == 255


def test_game_over_knows_how_far_the_run_got(maps, deaths):
    sm = StateManager()
    gs = _running(sm)
    g = gs.game
    assert g.level_start is not None and g.flags
    _lose_last_life(sm, gs)
    over = sm.current
    assert isinstance(over, GameOverState)
    assert over.progress is not None and 0 <= over.progress < GameOverState.CLOSE  # the pit is early on
    assert over.subtitle


def test_the_subtitle_cheers_by_how_far_the_run_got():
    pygame.init()
    assert "92%" in GameOverState(MAP_ID, progress=0.92).subtitle
    assert GameOverState(MAP_ID, progress=0.999).subtitle.count("99%") == 1  # never 100 % short of the flag
    halfway = GameOverState(MAP_ID, progress=0.6).subtitle
    assert halfway and "%" not in halfway
    early = [GameOverState(MAP_ID, progress=0.1).subtitle for _ in range(6)]
    assert all(a != b for a, b in zip(early, early[1:]))  # never the same kind word twice in a row
    assert GameOverState(MAP_ID).subtitle  # a level without a flag still gets one


def test_the_ninja_gets_back_up_beside_try_again():
    pygame.init()
    pygame.display.set_mode((1280, 720))
    sm = StateManager()
    over = GameOverState(MAP_ID, time_ms=1000)
    sm.set(over)
    screen = pygame.Surface((1280, 720))
    poses = over._poses()
    assert poses["idle"] and poses["down"] and poses["jump"]
    seen = set()
    for _ in range(GameOverState.OPTIONS[0] + 80):
        sm.update(1 / 60)
        over.render(screen)
        seen.add(over._age - GameOverState.OPTIONS[0] >= GameOverState.NINJA_DOWN)
    assert seen == {False, True}  # it lay down, then got up
    over.handle_actions(["menu_select"])  # Try Again: it hops off
    for _ in range(GameOverState.FADE_OUT - 1):
        sm.update(1 / 60)
        over.render(screen)


def _game_over_past_a_banner(sm) -> GameState:
    """A run that reached a banner and then lost its last life."""
    gs = _running(sm)
    g = gs.game
    g.tilemap.loaded_path = f"data/maps/{MAP_ID}.json"  # (the scratch map lies elsewhere): respawns keep the tiles
    g.player.pos = list(g.checkpoints[0].respawn)
    gs.update(1 / 60)
    assert g.player.checkpoints_reached == {0}
    g.cm.coins += 7
    _lose_last_life(sm, gs)
    return gs


def test_continue_goes_on_from_the_banner_with_full_lives(maps, deaths):
    sm = StateManager()
    router = InputRouter()
    gs = _game_over_past_a_banner(sm)
    g = gs.game
    over = sm.current
    assert over.options_keys == ["game_over.continue", "game_over.start_over", "level_complete.menu"]
    coins, ticks, died = g.cm.coins, g.timer.ticks, gs._deaths_in_run
    assert over.coins == coins - gs._coins_at_start == 7
    over.render(pygame.Surface((1280, 720)))
    over._age = GameOverState.INTRO
    _press(sm, router, pygame.K_RETURN)
    _fade_out(sm)
    assert sm.current is gs and not gs.game_over
    assert g.player.lives == g.start_lives
    assert g.player.pos == list(g.player.respawn_pos) != list(g.level_start)
    assert g.cm.coins == coins and 0 < ticks <= g.timer.ticks <= ticks + 1
    assert gs._deaths_in_run > died  # no no-death bonus
    assert g.checkpoints[0].hoisted
    events = [line["event"] for line in death_log.read(MAP_ID, str(deaths))]
    assert events == ["death", "continue"]  # and no "quit"
    for _ in range(90):  # plays on: clock, steering, a second game over
        sm.update(1 / 60)
    assert sm.current is gs and g.timer.ticks > ticks and g.dead == 0
    _lose_last_life(sm, gs)
    assert isinstance(sm.current, GameOverState) and sm.current.run is gs


def test_start_over_after_a_banner_is_a_new_run(maps, deaths):
    sm = StateManager()
    router = InputRouter()
    gs = _game_over_past_a_banner(sm)
    sm.current._age = GameOverState.INTRO
    _press(sm, router, pygame.K_DOWN)
    _press(sm, router, pygame.K_RETURN)
    _fade_out(sm)
    fresh = sm.current
    assert isinstance(fresh, GameState) and fresh is not gs
    assert fresh.game.timer.ticks <= 1 and not fresh.game.player.checkpoints_reached


def test_without_a_banner_there_is_nothing_to_continue(maps, deaths):
    sm = StateManager()
    gs = _running(sm)
    gs.game.cm.coins += 7
    _lose_last_life(sm, gs)
    assert sm.current.options_keys == ["game_over.retry", "level_complete.menu"]
    assert sm.current.coins == 7


@pytest.fixture
def wallet(tmp_path, monkeypatch):
    """The real save file, in a scratch folder; returns the coins in it."""
    monkeypatch.setattr(collectableManager, "DATA_FILE", str(tmp_path / "collectables.json"))
    monkeypatch.setattr(CollectableManager, "save_collectables", REAL_SAVE)
    return lambda: CollectableManager(None).coins


@pytest.mark.parametrize("way", ["menu", "restart", "game over"])
def test_the_coins_found_are_kept_without_reaching_the_flag(maps, deaths, wallet, way):
    sm = StateManager()
    gs = _running(sm)
    gs.game.cm.coins += 7
    if way == "game over":
        _lose_last_life(sm, gs)
        assert sm.current.coins == 7
    else:
        sm.push(PauseState())
        sm.current.handle_actions(["pause_menu" if way == "menu" else "pause_restart"])
        app._dispatch_state_transitions(sm, None, None)
        # (a restart keeps the level as it is loaded: GameState.quick_restart)
        assert isinstance(sm.current, MenuState) if way == "menu" else sm.current is gs
        assert (sm.current.cm if way == "menu" else sm.current.game.cm).coins == 7
    assert wallet() == 7
    sm.set(MenuState())  # a restarted level is left as well
    assert wallet() == 7 and sm.current.cm.coins == 7
