"""What a crash leaves behind and how it is offered (scripts/crash_report.py, scripts/crash_card.py)."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame  # noqa: E402
import pytest  # noqa: E402

from scripts import crash_report, updater, web_runtime  # noqa: E402
from scripts.corner_card import CLOSE, FIRST, SECOND  # noqa: E402
from scripts.crash_card import CrashCard  # noqa: E402
from scripts.state_manager import MenuState, StateManager  # noqa: E402
from scripts.update_card import UpdateCard  # noqa: E402
from scripts.version import VERSION  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
# As faulthandler writes it (Python 3.12), for a crash in a graphics driver
DUMP = """Fatal Python error: Segmentation fault

Current thread 0x00000001f0a3 (most recent call first):
  File "scripts/gpu_renderer.py", line 881 in to_surface
  File "scripts/states/game.py", line 375 in render
  File "app.py", line 440 in _run

Extension modules: pygame.base, pygame.constants (total: 2)
"""


@pytest.fixture(autouse=True)
def folder(monkeypatch, tmp_path) -> Path:
    monkeypatch.setattr(crash_report, "DIR", str(tmp_path / "crashes"))
    monkeypatch.delenv("NINJA_GAME_TEST_CRASH", raising=False)
    monkeypatch.setattr(updater, "_available", None)
    return tmp_path / "crashes"


def _manager(name: str = "GameState", level: int | None = 9, **details) -> SimpleNamespace:
    return SimpleNamespace(current=SimpleNamespace(name=name, _game=SimpleNamespace(level=level), **details))


def _crash(message: str = "boom") -> None:
    with pytest.raises(RuntimeError), crash_report.watch():
        crash_report.note(_manager())
        raise RuntimeError(message)


def _names(folder: Path) -> list[str]:
    return sorted(p.name.split("-")[0] for p in folder.iterdir())


def _issue(text: str) -> tuple[str, str, str]:
    url = crash_report.issue_url(text)
    query = parse_qs(urlsplit(url).query)
    return url, query["title"][0], query["body"][0]


# --- Writing it down ---


def test_an_exception_leaves_a_report_and_goes_on(folder) -> None:
    with pytest.raises(RuntimeError, match="boom"), crash_report.watch():
        crash_report.note(_manager("MenuState", None))
        crash_report.note(_manager("MultiplayerGameState", 5, _mode="coop"))
        crash_report.note(_manager("MultiplayerGameState", 5, _mode="coop"))
        raise RuntimeError("boom")
    assert _names(folder) == ["crash"]
    text = crash_report.pending().text
    assert text.startswith(f"Ninja Game {VERSION}, from source\n")
    assert f"Python {sys.version_info.major}.{sys.version_info.minor}" in text and pygame.version.ver in text
    assert "s  MenuState\n" in text and text.count("MultiplayerGameState, level 5, mode coop") == 1
    assert "Traceback (most recent call last)" in text and text.endswith("RuntimeError: boom")


@pytest.mark.parametrize("end", [None, SystemExit(0), KeyboardInterrupt()])
def test_a_run_that_ends_without_a_crash_leaves_nothing(folder, end) -> None:
    try:
        with crash_report.watch():
            assert _names(folder) == ["running"]
            if end is not None:
                raise end
    except (SystemExit, KeyboardInterrupt):
        pass
    assert _names(folder) == [] and crash_report.pending() is None


def test_the_player_stays_unnamed(monkeypatch) -> None:
    monkeypatch.setenv("HOME", "/Users/jane.doe")
    monkeypatch.setenv("USERPROFILE", "/Users/jane.doe")
    _crash("no such file: /Users/jane.doe/Library/save.json")
    text = crash_report.pending().text
    assert "jane" not in text and "~/Library/save.json" in text


def test_a_crash_below_python_is_reported_at_the_next_start(folder) -> None:
    folder.mkdir()
    places = "".join(f"+{i} s  GameState, level {i}\n" for i in range(20))
    (folder / "running-20261224-1.txt").write_text(f"Ninja Game 3.6.7, desktop app\nmacOS\n\n{places}{DUMP}")
    # Another window of the game, and a run that was killed yesterday
    for name in ("running-20261224-2.txt", "running-20261223-3.txt"):
        (folder / name).write_text("Ninja Game 3.6.7, desktop app\n\n+1 s  MenuState\n")
    long_ago = time.time() - 2 * crash_report.STALE_S
    os.utime(folder / "running-20261223-3.txt", (long_ago, long_ago))
    with crash_report.watch():
        report = crash_report.pending()
    assert sorted(p.name for p in folder.iterdir()) == ["crash-20261224-1.txt", "running-20261224-2.txt"]
    assert report.text.startswith("Ninja Game 3.6.7, desktop app\nmacOS\n\n+12 s  GameState, level 12\n")
    assert "+19 s  GameState, level 19\n\nFatal Python error: Segmentation fault" in report.text


@pytest.mark.skipif(sys.platform != "linux", reason="macOS shows a crash dialog; tools/crash_e2e.py covers it")
def test_a_real_crash_below_python(folder) -> None:
    code = (
        "import faulthandler, sys; from scripts import crash_report; crash_report.DIR = sys.argv[1]\n"
        "with crash_report.watch(): crash_report.at('level 7'); faulthandler._sigsegv()"
    )
    assert subprocess.run([sys.executable, "-c", code, str(folder)], cwd=ROOT, capture_output=True).returncode != 0
    assert _names(folder) == ["running"]
    with crash_report.watch():
        text = crash_report.pending().text
    assert "s  level 7" in text and "Fatal Python error: Segmentation fault" in text


def test_only_the_last_crashes_are_kept(folder) -> None:
    folder.mkdir()
    for i in range(crash_report.KEEP + 3):
        path = folder / f"{'seen-' if i % 2 else ''}crash-{i:02}.txt"
        path.write_text("old")
        os.utime(path, (i, i))
    _crash()
    left = [p.name for p in folder.iterdir()]
    assert len(left) == crash_report.KEEP and "crash-02.txt" not in left and "crash-12.txt" in left


def test_trouble_with_the_disk_never_hides_the_crash(monkeypatch, tmp_path) -> None:
    (tmp_path / "file").write_text("")
    monkeypatch.setattr(crash_report, "DIR", str(tmp_path / "file" / "crashes"))
    _crash()
    assert crash_report.pending() is None


# --- The issue ---


def test_the_issue_says_what_happened_and_where() -> None:
    _crash()
    url, title, body = _issue(crash_report.pending().text)
    assert url.startswith("https://github.com/tombackert/ninja-game/issues/new?")
    assert title.startswith("Crash: RuntimeError: boom (test_crash_report.py:")
    assert VERSION in body and "GameState, level 9" in body and str(ROOT) not in body
    assert "raise RuntimeError" not in body  # the calls, not the code below them


def test_the_issue_of_a_crash_below_python_starts_at_the_innermost_call() -> None:
    _, title, body = _issue(f"Ninja Game 3.6.7\n\n+1 s  MenuState\n\n{DUMP}")
    assert title == "Crash: Fatal Python error: Segmentation fault (scripts/gpu_renderer.py:881)"
    assert "scripts/states/game.py:375 render" in body and "Extension modules" not in body


@pytest.mark.parametrize("native", [False, True])
def test_every_address_is_short_enough_to_open(native) -> None:
    calls = [f'  File "scripts/states/game.py", line {i}{"" if native else ","} in call_{i}' for i in range(300)]
    if native:
        text = "Ninja Game\n\nFatal Python error: Aborted\n\nCurrent thread 0x1 (most recent call first):\n"
        url, _, body = _issue(text + "\n".join(calls))
        inner, outer = "call_0\n", "call_299"
    else:
        text = "Ninja Game\n\nTraceback (most recent call last):\n" + "\n".join(calls) + "\nValueError: broken"
        url, _, body = _issue(text)
        assert "ValueError: broken" in body
        inner, outer = "call_299\n", "call_0\n"
    assert 1500 < len(url) <= crash_report.MAX_URL
    assert inner in body and outer not in body


def test_an_endless_message_is_cut() -> None:
    text = "Ninja Game\n\nTraceback (most recent call last):\n" + "\n".join("ValueError: ü忍" * 90 for _ in range(30))
    assert len(crash_report.issue_url(text)) <= crash_report.MAX_URL


# --- In the browser ---


def test_the_browser_keeps_the_report_over_a_reload(monkeypatch, folder, tmp_path) -> None:
    stored: dict[str, str] = {}
    shown: list[str] = []
    page = SimpleNamespace(
        __ninjaCrashed=lambda: shown.append("crashed"),
        navigator=SimpleNamespace(userAgent="Mozilla/5.0 Firefox"),
        localStorage=SimpleNamespace(getItem=stored.get, setItem=stored.__setitem__),
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(crash_report, "DIR", os.path.dirname(web_runtime.CRASH_FILE))
    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: page)
    _crash()
    assert shown == ["crashed"]
    os.remove(web_runtime.CRASH_FILE)  # a reload starts with an empty disk
    assert web_runtime.restore_web_storage() == 1
    text = crash_report.pending().text
    assert "browser" in text.splitlines()[0] and "Mozilla/5.0 Firefox" in text
    crash_report.dismiss()
    os.remove(crash_report._files(crash_report.SEEN)[0])
    assert web_runtime.restore_web_storage() == 0 and crash_report.pending() is None


def test_the_page_has_a_crash_screen() -> None:
    page = (ROOT / "packaging" / "web.tmpl").read_text(encoding="utf-8")
    for token in ("window.__ninjaCrashed = function", 'id="crashed" hidden', 'onclick="location.reload()"'):
        assert token in page


# --- The card in the title menu ---


@pytest.fixture
def opened(monkeypatch) -> list[str]:
    pygame.init()
    if pygame.display.get_surface() is None:
        pygame.display.set_mode((1280, 720))
    urls: list[str] = []
    monkeypatch.setattr(web_runtime, "open_url", lambda url: urls.append(url) or True)
    return urls


def _menu() -> tuple[StateManager, MenuState]:
    sm, menu = StateManager(), MenuState()
    sm.set(menu)
    for _ in range(60):
        menu.update(1 / 60)
    menu.render(pygame.Surface((1280, 720)))
    return sm, menu


def _click(sm: StateManager, index: int) -> None:
    pos = dict(sm.current.card.widget.hit_rects)[index].center
    sm.handle([pygame.event.Event(pygame.MOUSEMOTION, {"pos": pos, "rel": (0, 0), "buttons": (0, 0, 0)})])
    for kind in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP):
        sm.handle([pygame.event.Event(kind, {"pos": pos, "button": 1})])
    sm.current.update(1 / 60)
    sm.current.update(1 / 60)


def test_the_whole_game_crashes_and_the_next_menu_offers_to_report_it(monkeypatch, folder, opened) -> None:
    import app

    monkeypatch.setenv("NINJA_GPU", "0")
    monkeypatch.setenv("NINJA_GAME_TEST_CRASH", "python")
    with pytest.raises(RuntimeError, match="crash test"):
        asyncio.run(app.run_async([]))
    pygame.display.set_mode((1280, 720))
    assert "s  software renderer\n" in crash_report.pending().text and "s  MenuState\n" in crash_report.pending().text
    sm, menu = _menu()
    assert isinstance(menu.card, CrashCard)
    assert " ".join(menu.card._lines) == menu.card.text()  # nothing cut
    _click(sm, FIRST)
    assert len(opened) == 1 and "issues/new" in opened[0] and "crash+test" in opened[0]
    assert menu.card is None and menu.next_state is None and not menu.start_game
    assert MenuState().card is None  # nor does it come back
    assert _names(folder) == ["seen"]  # but the file stays


@pytest.mark.parametrize("button", [SECOND, CLOSE])
def test_no_thanks_sends_nothing(opened, button) -> None:
    _crash()
    sm, menu = _menu()
    _click(sm, button)
    assert opened == [] and menu.card is None and MenuState().card is None


def test_the_keys_reach_it_and_back_closes_it(opened) -> None:
    _crash()
    sm, menu = _menu()
    for action in ("options_right", "options_right"):
        sm.handle_actions([action])
    assert menu.card.focused and menu.card.widget.selected_index == SECOND
    sm.handle_actions(["menu_back"])
    menu.update(1 / 60)
    assert menu.card is None and opened == []
    sm.handle_actions(["menu_down"])
    assert menu.list_widget.selected_index == 1  # the menu has the selection again


def test_without_a_browser_it_says_where_the_report_is(monkeypatch, opened) -> None:
    monkeypatch.setattr(web_runtime, "open_url", lambda url: False)
    _crash()
    sm, menu = _menu()
    _click(sm, FIRST)
    assert crash_report.pending() is not None and "logs/crashes" in menu.card.text()
    menu.render(pygame.Surface((1280, 720)))
    assert " ".join(menu.card._lines) == menu.card.text()  # nothing cut


def test_an_update_waits_until_the_crash_card_is_closed(monkeypatch, opened) -> None:
    monkeypatch.setattr(updater, "_available", updater.Release("99.0.0", "", 100, "", "New"))
    _crash()
    sm, menu = _menu()
    assert isinstance(menu.card, CrashCard)
    _click(sm, SECOND)
    assert isinstance(menu.card, UpdateCard)
