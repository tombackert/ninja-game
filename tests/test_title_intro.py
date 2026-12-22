"""The title screen's entrance (scripts/title_intro.py)."""

import math

import pygame
import pytest

from scripts import menu_demo, title_intro
from scripts.input_router import InputRouter
from scripts.state_manager import StateManager
from scripts.states.menu import MenuState

FRAME = 1 / 60


@pytest.fixture(autouse=True)
def _fresh_demo():
    pygame.init()
    pygame.display.set_mode((1280, 720))
    menu_demo.reset()
    yield
    menu_demo.reset()


def _opened() -> tuple[StateManager, MenuState]:
    sm = StateManager()
    menu = MenuState(intro=True)
    sm.set(menu)
    return sm, menu


def _press(sm: StateManager, key: int) -> None:
    """One frame of the main loop in which `key` goes down."""
    events = [pygame.event.Event(pygame.KEYDOWN, {"key": key, "unicode": "", "mod": 0})]
    sm.handle_actions(InputRouter().process(events, "MenuState"))
    sm.handle(events)
    sm.update(FRAME)


def test_only_the_start_of_the_game_plays_it():
    assert MenuState().intro is None  # (back from a level or a submenu)


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (480, 270)])
def test_it_plays_through_and_leaves_the_plain_menu(size):
    sm, menu = _opened()
    surface = pygame.Surface(size)
    frames = 0
    while menu.intro is not None:
        sm.update(FRAME)
        sm.render(surface)
        frames += 1
        assert frames < 200
    assert frames == pytest.approx(title_intro.END / FRAME, abs=2)
    assert menu.accepts_input


def test_it_begins_in_the_dark_with_the_menu_out_of_sight():
    _, menu = _opened()
    surface = pygame.Surface((1280, 720))
    menu.render(surface)
    for spot in ((640, 360), (300, 60), (300, 400), (1200, 30), (1200, 700)):
        assert surface.get_at(spot)[:3] == title_intro.DARK


@pytest.mark.parametrize("key", [pygame.K_RETURN, pygame.K_ESCAPE, pygame.K_DOWN, pygame.K_F5])
def test_a_key_ends_it_and_does_nothing_else(key):
    sm, menu = _opened()
    _press(sm, key)
    assert menu.intro is None
    assert not menu.start_game and not menu.quit_requested and menu.next_state is None
    assert menu.list_widget.selected_index == 0


def test_the_menu_works_right_after_it_was_ended():
    sm, menu = _opened()
    _press(sm, pygame.K_RETURN)
    _press(sm, pygame.K_RETURN)
    assert menu.start_game


def test_a_click_ends_it_and_chooses_nothing():
    sm, menu = _opened()
    menu.render(pygame.Surface((1280, 720)))
    spot = {"pos": (300, 300), "button": 1}
    sm.handle([pygame.event.Event(pygame.MOUSEBUTTONDOWN, spot)])
    sm.handle([pygame.event.Event(pygame.MOUSEBUTTONUP, spot)])
    sm.update(FRAME)
    assert menu.intro is None
    assert not menu.start_game and menu.next_state is None


def test_the_ninja_lands_where_the_worlds_ninja_is(monkeypatch):
    drawn = []
    monkeypatch.setattr(title_intro, "_draw", lambda surface, img, rect, alpha=255: drawn.append(rect.copy()))
    intro = title_intro.TitleIntro("default")
    intro.t = title_intro.LEAP[1] - 1e-6
    landing = (858.0, 402.0)
    intro.draw_ninja(pygame.Surface((1280, 720)), pygame.Rect(139, 43, 336, 124), 2, landing, 2.0)
    assert math.dist(drawn[-1].center, landing) <= 2
    assert drawn[-1].size == (title_intro.BOX[0] * 2, title_intro.BOX[1] * 2)


def test_the_worlds_ninja_is_on_screen_beside_the_menu():
    demo = menu_demo.menu_demo()
    assert demo is not None
    for _ in range(30):
        menu_demo.tick()
    (x, y), scale = demo.ninja_on_screen((1280, 720))
    assert 1280 * 0.45 < x < 1280 and 0 < y < 720
    assert scale > 0
