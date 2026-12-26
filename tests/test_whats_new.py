"""The title menu's "What's new" link and the dot that marks an update not yet looked at."""

from __future__ import annotations

import json
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame  # noqa: E402
import pytest  # noqa: E402

from scripts import web_runtime  # noqa: E402
from scripts.settings import Settings  # noqa: E402
from scripts.version import VERSION  # noqa: E402


def _settings(tmp_path, saved: dict | None) -> Settings:
    path = tmp_path / "settings.json"
    if saved is not None:
        path.write_text(json.dumps(saved))

    class Own(Settings):  # reads no file but this one, whatever other tests saved
        SETTINGS_FILE = str(path)

    return Own()


def test_a_new_player_starts_up_to_date(tmp_path) -> None:
    assert not _settings(tmp_path, None).whats_new_unseen


def test_a_save_from_before_the_update_has_news_until_opened(tmp_path) -> None:
    s = _settings(tmp_path, {"music_volume": 0.5})
    assert s.whats_new_unseen
    s.mark_whats_new_seen()
    assert not s.whats_new_unseen
    assert not _settings(tmp_path, json.loads((tmp_path / "settings.json").read_text())).whats_new_unseen


def test_a_save_that_saw_an_older_version_has_news(tmp_path) -> None:
    assert _settings(tmp_path, {"whats_new_seen": "0.0.1"}).whats_new_unseen
    assert not _settings(tmp_path, {"whats_new_seen": VERSION}).whats_new_unseen


def test_the_menu_link_opens_this_version_and_clears_the_dot(monkeypatch: pytest.MonkeyPatch) -> None:
    pygame.init()
    if pygame.display.get_surface() is None:
        pygame.display.set_mode((1280, 720))
    from scripts.settings import settings
    from scripts.state_manager import MenuState
    from scripts.states.menu import WHATS_NEW_URL

    monkeypatch.setattr(settings, "_whats_new_seen", "")
    monkeypatch.setattr(settings, "flush", lambda *a, **k: None)
    opened: list[str] = []
    monkeypatch.setattr(web_runtime, "open_url", lambda url: opened.append(url) or True)

    menu = MenuState()
    surf = pygame.Surface((1280, 720))
    menu.render(surf)
    rect, url = menu._link_hits[0]
    assert url == WHATS_NEW_URL == f"{web_runtime.CHANGELOG_URL}#v{VERSION}"
    assert surf.get_at((rect.right - 2, rect.top + 2))[:3] == pygame.Color("#DD6E42")[:3]  # the dot

    menu.handle([pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"button": 1, "pos": rect.center})])
    assert settings.whats_new_unseen
    menu.handle([pygame.event.Event(pygame.MOUSEBUTTONUP, {"button": 1, "pos": rect.center})])
    assert opened == [WHATS_NEW_URL]
    assert not settings.whats_new_unseen

    surf.fill((0, 0, 0))
    menu.render(surf)
    assert surf.get_at((rect.right - 2, rect.top + 2))[:3] != pygame.Color("#DD6E42")[:3]
