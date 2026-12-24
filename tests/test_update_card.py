"""The title menu's card for a newer release (scripts/update_card.py)."""

from __future__ import annotations

import json
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame  # noqa: E402
import pytest  # noqa: E402

from scripts import update_card, updater, web_runtime  # noqa: E402
from scripts.settings import Settings, settings  # noqa: E402
from scripts.state_manager import MenuState, StateManager  # noqa: E402
from scripts.states.menu import WHATS_NEW_URL  # noqa: E402
from scripts.corner_card import CLOSE, PAD, WIDTH  # noqa: E402
from scripts.update_card import NEWS, UPDATE  # noqa: E402
from scripts.updater import Release  # noqa: E402

RELEASE = Release("99.0.0", "", 100, "", "New Mars world")


@pytest.fixture(autouse=True)
def _offer(monkeypatch):
    pygame.init()
    if pygame.display.get_surface() is None:
        pygame.display.set_mode((1280, 720))
    monkeypatch.setattr(updater, "_available", RELEASE)
    monkeypatch.setattr(update_card, "_slid_in", None)
    monkeypatch.setattr(settings, "_update_dismissed", "")
    monkeypatch.setattr(settings, "flush", lambda *a, **k: None)


def _render(menu: MenuState) -> None:
    menu.render(pygame.Surface((1280, 720)))


def _shown() -> tuple[StateManager, MenuState]:
    """The menu with its card in place."""
    sm, menu = StateManager(), MenuState()
    sm.set(menu)
    for _ in range(60):
        menu.update(1 / 60)
    _render(menu)
    return sm, menu


def _click(sm: StateManager, index: int) -> None:
    pos = dict(sm.current.card.widget.hit_rects)[index].center
    sm.handle([pygame.event.Event(pygame.MOUSEMOTION, {"pos": pos, "rel": (0, 0), "buttons": (0, 0, 0)})])
    for kind in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
        sm.handle([pygame.event.Event(kind, {"pos": pos, "button": 1})])
    sm.current.update(1 / 60)


def test_the_card_comes_in_without_touching_the_menu(monkeypatch) -> None:
    monkeypatch.setattr(updater, "_available", None)
    menu = MenuState()
    menu.update(1 / 60)
    _render(menu)
    before = list(menu.options), list(menu.list_widget.hit_rects)
    assert menu.card is None
    monkeypatch.setattr(updater, "_available", RELEASE)
    menu.update(1 / 60)
    _render(menu)
    assert menu.card.open and menu.card.widget.hit_rects == []  # not clickable while it slides in
    menu.handle_actions(["options_right"])
    assert not menu.card.focused
    for _ in range(60):
        menu.update(1 / 60)
    _render(menu)
    assert [i for i, _ in menu.card.widget.hit_rects] == [UPDATE, NEWS, CLOSE]
    assert (menu.options, menu.list_widget.hit_rects) == before


def test_it_slides_in_only_once() -> None:
    _shown()
    again = MenuState()
    _render(again)
    assert again.card.widget.hit_rects


def test_the_mouse_updates() -> None:
    sm, menu = _shown()
    _click(sm, UPDATE)
    assert menu.next_state == "Update"


def test_whats_new_opens_the_notes_of_the_new_version(monkeypatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(web_runtime, "open_url", lambda url: opened.append(url) or True)
    sm, menu = _shown()
    assert WHATS_NEW_URL not in [url for _, url in menu._link_hits]  # the card has the only "What's new"
    _click(sm, NEWS)
    assert opened == [f"{web_runtime.CHANGELOG_URL}#v99.0.0"]
    assert menu.card.open and menu.next_state is None


def test_closed_it_leaves_a_pill_that_updates() -> None:
    sm, menu = _shown()
    _click(sm, CLOSE)
    assert not menu.card.open and not menu.card.focused and menu.next_state is None
    _render(menu)
    assert menu.card.widget.options == ["Update v99.0.0"]
    assert WHATS_NEW_URL in [url for _, url in menu._link_hits]
    pill = menu.card.widget.hit_rects[0][1]
    assert not any(pill.colliderect(rect) for rect, _ in menu._link_hits)
    assert not MenuState().card.open  # nor does it come back on the next visit
    _click(sm, UPDATE)
    assert menu.next_state == "Update"


def test_the_keys_reach_every_button() -> None:
    sm, menu = _shown()
    card, rows = menu.card, menu.list_widget
    sm.handle_actions(["menu_down"])
    sm.handle_actions(["options_right"])
    assert card.focused and card.widget.selected_index == UPDATE
    sm.handle_actions(["options_right"])
    assert card.widget.selected_index == NEWS
    sm.handle_actions(["menu_up"])
    assert card.widget.selected_index == CLOSE
    sm.handle_actions(["options_right"])  # nothing further right
    assert card.widget.selected_index == CLOSE
    sm.handle_actions(["menu_down"])
    sm.handle_actions(["options_left"])
    assert card.focused and card.widget.selected_index == UPDATE
    sm.handle_actions(["options_left"])
    assert not card.focused and rows.selected_index == 1  # back on the row it came from
    sm.handle_actions(["options_right"])
    sm.handle_actions(["menu_select"])
    menu.update(1 / 60)
    assert menu.next_state == "Update"


def test_back_closes_the_card_only_while_it_is_selected() -> None:
    sm, menu = _shown()
    sm.handle_actions(["menu_back"])
    assert menu.card.open
    sm.handle_actions(["options_right"])
    sm.handle_actions(["menu_back"])
    assert not menu.card.open and not menu.quit_requested


def test_the_pointer_takes_the_selection_back_to_the_menu() -> None:
    sm, menu = _shown()
    sm.handle_actions(["options_right"])
    pos = dict(menu.list_widget.hit_rects)[2].center
    sm.handle([pygame.event.Event(pygame.MOUSEMOTION, {"pos": pos, "rel": (0, 0), "buttons": (0, 0, 0)})])
    assert not menu.card.focused and menu.list_widget.selected_index == 2


def test_the_next_version_gets_a_card_again(monkeypatch) -> None:
    monkeypatch.setattr(settings, "_update_dismissed", "98.0.0")
    assert MenuState().card.open


def test_the_closed_card_is_remembered(tmp_path) -> None:
    class Own(Settings):
        SETTINGS_FILE = str(tmp_path / "settings.json")

    Own().update_dismissed = "99.0.0"
    assert json.loads((tmp_path / "settings.json").read_text())["update_dismissed"] == "99.0.0"
    assert Own().update_dismissed == "99.0.0"


@pytest.mark.parametrize("headline", ["", "Short", "Clean black bars in fullscreen on non-16:9 screens", "W" * 200])
def test_any_headline_fits(monkeypatch, headline) -> None:
    from scripts.ui import UI

    monkeypatch.setattr(updater, "_available", Release("99.0.0", "", 100, "", headline))
    _, menu = _shown()
    lines = menu.card._lines
    assert 1 <= len(lines) <= update_card.UpdateCard.max_lines
    assert all(UI.get_font(12).size(line)[0] <= WIDTH - 2 * PAD for line in lines)
