"""The version number in the corner of the title menu."""

import pygame
import pytest

from scripts.states.menu import MenuState
from scripts.ui import UI
from scripts.version import VERSION


def test_the_version_stands_at_the_bottom_left_clear_of_the_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    pygame.init()
    pygame.display.set_mode((1280, 720))
    drawn: dict[str, pygame.Rect] = {}
    draw = UI.draw_text_with_outline

    def record(surface, font, text, *args, **kwargs):
        drawn[text] = draw(surface, font, text, *args, **kwargs)
        return drawn[text]

    monkeypatch.setattr(UI, "draw_text_with_outline", staticmethod(record))
    menu = MenuState()
    menu.render(pygame.Surface((1280, 720)))

    version = drawn[f"v{VERSION}"]
    hint = drawn[menu.loc.translate("menu.title_hint")]
    assert version.left < 40 and version.right + 20 < hint.left
    assert hint.top <= version.top and version.bottom <= hint.bottom  # on the same line
