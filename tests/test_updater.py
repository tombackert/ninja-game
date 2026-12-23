"""Finding, downloading and offering an update in the game (scripts/updater.py, scripts/states/update.py)."""

from __future__ import annotations

import hashlib
import http.server
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pygame
import pytest

from scripts import update_apply, updater, web_runtime
from scripts.update_apply import UpdateError
from scripts.updater import Installation, Release

ROOT = Path(__file__).resolve().parent.parent
ZIP = "NinjaGame-windows.zip"
DATA = bytes(range(256)) * 2000


def _release_data(**changes) -> dict:
    asset = {"name": ZIP, "state": "uploaded", "size": 5, "digest": "sha256:" + "a" * 64}
    asset.update({k: changes.pop(k) for k in list(changes) if k in asset})
    return {"tag_name": "v99.0.0", "draft": False, "prerelease": False, "assets": [asset], **changes}


# --- Which releases are offered ---


def test_a_newer_release_is_offered_from_the_projects_own_address() -> None:
    release = updater.parse_release(_release_data(), ZIP)
    url = f"https://github.com/tombackert/ninja-game/releases/download/v99.0.0/{ZIP}"
    assert release == Release("99.0.0", url, 5, "a" * 64)


@pytest.mark.parametrize(
    "data",
    [
        _release_data(tag_name=f"v{updater.VERSION}"),
        _release_data(tag_name="v0.9.0"),
        _release_data(tag_name="v99.0.0-beta"),
        _release_data(tag_name="v99.0.0/../../../evil"),
        _release_data(draft=True),
        _release_data(prerelease=True),
        _release_data(assets=[]),  # the desktop files come minutes after the release
        _release_data(state="starter"),
        _release_data(digest=None),
        _release_data(digest="md5:abc"),
        _release_data(size=0),
        _release_data(size=1 << 40),
        _release_data(size="x"),
        {},
        [],
        None,
        "<html>hotel wifi login</html>",
    ],
)
def test_everything_else_is_not(data) -> None:
    assert updater.parse_release(data, ZIP) is None


def test_versions_compare_as_numbers(monkeypatch) -> None:
    monkeypatch.setattr(updater, "VERSION", "3.9.9")
    assert updater.parse_release(_release_data(tag_name="v3.10.0"), ZIP) is not None
    monkeypatch.setattr(updater, "VERSION", "3.10.0")
    assert updater.parse_release(_release_data(tag_name="v3.9.9"), ZIP) is None


@pytest.mark.parametrize(
    "server", ["http://evil.example", "http://127.0.0.1.evil.example:80", "http://127.0.0.1:80@evil.example", ""]
)
def test_only_this_computer_can_stand_in_for_github(monkeypatch, server) -> None:
    monkeypatch.setenv("NINJA_UPDATE_SERVER", server)
    monkeypatch.setenv("NINJA_UPDATE_NOW", "1")
    assert updater._source()[0].startswith("https://api.github.com/")
    assert updater._source()[1].startswith("https://github.com/")
    assert not updater.taken_at_once()


def test_a_redirect_must_stay_encrypted() -> None:
    request = urllib.request.Request("https://github.com/x")
    handler = updater._HttpsOnly()
    assert handler.redirect_request(request, None, 302, "", {}, "https://cdn.example/x") is not None
    with pytest.raises(urllib.error.URLError):
        handler.redirect_request(request, None, 302, "", {}, "http://cdn.example/x")


# --- Where the game can update itself ---


def _frozen(monkeypatch, exe: Path, platform: str) -> None:
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.touch()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(sys, "platform", platform)


def test_not_from_source(monkeypatch) -> None:
    monkeypatch.setattr(threading, "Thread", None)  # not even a check
    assert updater.installation() is None
    assert updater.begin() is None
    updater.first_frame_shown()


def test_the_mac_app_is_replaced_as_a_whole(monkeypatch, tmp_path) -> None:
    app = tmp_path.resolve() / "My Ninja.app"
    _frozen(monkeypatch, app / "Contents/MacOS/Ninja Game", "darwin")
    for machine, chip in (("arm64", "arm64"), ("x86_64", "intel")):
        monkeypatch.setattr("platform.machine", lambda machine=machine: machine)
        found = updater.installation()
        assert found == Installation(app, f"NinjaGame-mac-{chip}.zip", (("Ninja Game.app", app),))


def test_on_windows_only_the_games_two_entries_are(monkeypatch, tmp_path) -> None:
    exe = tmp_path.resolve() / "Desktop" / "Ninja Game.exe"
    _frozen(monkeypatch, exe, "win32")
    found = updater.installation()
    assert found is not None and found.zip_name == ZIP
    assert [path for _, path in found.entries] == [exe, exe.parent / "_internal"]


def test_not_under_the_itch_app(monkeypatch, tmp_path) -> None:
    app = tmp_path.resolve() / "ninja-game" / "Ninja Game.app"
    _frozen(monkeypatch, app / "Contents/MacOS/Ninja Game", "darwin")
    assert updater.installation() is not None
    (tmp_path / "ninja-game" / ".itch").mkdir()
    assert updater.installation() is None


def test_a_translocated_mac_app_is_told_to_move(tmp_path) -> None:
    app = Path("/private/var/folders/x/T/AppTranslocation/ABC/d/Ninja Game.app")
    blocked = updater.obstacle(Installation(app, "", (("Ninja Game.app", app),)))
    assert blocked is not None and blocked.code == "translocated"


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="needs a folder closed by chmod")
def test_no_write_access_is_found_before_the_download(tmp_path) -> None:
    app = Installation(tmp_path / "Ninja Game.exe", ZIP, (("", tmp_path / "Ninja Game.exe"),))
    app.launch.touch()
    assert updater.obstacle(app) is None
    assert [p.name for p in tmp_path.iterdir()] == ["Ninja Game.exe"]
    tmp_path.chmod(0o555)
    blocked = updater.obstacle(app)
    tmp_path.chmod(0o755)
    assert blocked is not None and blocked.code == "permission"


def test_the_build_makes_what_the_updater_looks_for() -> None:
    """The names in the zips and of the zips: installed versions look for exactly these."""
    workflow = (ROOT / ".github/workflows/desktop-build.yml").read_text(encoding="utf-8")
    for name in ("NinjaGame-windows.zip", "NinjaGame-mac-arm64.zip", "NinjaGame-mac-intel.zip"):
        assert f"zip: {name}" in workflow
    assert '--keepParent "dist/Ninja Game.app"' in workflow
    assert 'Compress-Archive -Path "dist/Ninja Game"' in workflow
    assert 'APP_NAME = "Ninja Game"' in (ROOT / "packaging/ninja-game.spec").read_text(encoding="utf-8")


# --- The download ---


@pytest.fixture
def serve(monkeypatch, tmp_path):
    """serve(answer) -> an Update whose download is answered by ``answer(handler)``."""
    servers = []
    monkeypatch.chdir(tmp_path)
    app = Installation(tmp_path / "game" / "Ninja Game.exe", ZIP, (("Ninja Game.exe", tmp_path / "game" / "x"),))
    (tmp_path / "game").mkdir()
    app.launch.touch()
    (tmp_path / "game" / "x").touch()
    monkeypatch.setattr(updater, "installation", lambda: app)
    monkeypatch.setattr(updater.Update, "_unpack", lambda self, archive: archive)
    monkeypatch.setattr(updater.Update, "_start_helper", lambda self, app, unpacked: None)

    def start(answer) -> updater.Update:
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                try:
                    answer(self)
                except OSError:
                    pass

            def log_message(self, *args) -> None:
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/x.zip"
        return updater.Update(Release("99.0.0", url, len(DATA), hashlib.sha256(DATA).hexdigest()))

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def _answer(body: bytes, length: int | None = None, status: int = 200):
    def answer(handler) -> None:
        handler.send_response(status)
        if length is not None:
            handler.send_header("Content-Length", str(length))
        handler.end_headers()
        handler.wfile.write(body)

    return answer


def _finish(job: updater.Update) -> str:
    deadline = time.monotonic() + 20
    while job.stage in ("download", "prepare"):
        assert time.monotonic() < deadline
        time.sleep(0.005)
    return job.stage if job.error is None else job.error.code


def test_a_complete_download_is_taken(serve, tmp_path) -> None:
    job = serve(_answer(DATA, len(DATA)))
    assert _finish(job) == "ready"
    assert job.received == len(DATA)
    assert (tmp_path / "updates" / "download.zip").read_bytes() == DATA
    assert job.commit() and (tmp_path / "updates" / "go").exists()


@pytest.mark.parametrize(
    "answer, code",
    [
        (_answer(DATA[:-1] + b"x", len(DATA)), "damaged"),
        (_answer(DATA + b"more", len(DATA) + 4), "damaged"),
        (_answer(DATA[:1000], len(DATA)), "network"),
        (_answer(DATA[:1000]), "network"),
        (_answer(b"", 0), "network"),
        (_answer(b"gone", 4, status=404), "network"),
        (_answer(b"busy", 4, status=503), "network"),
        (lambda handler: handler.wfile.write(b"\x00garbage\r\n\r\n"), "network"),
    ],
)
def test_every_other_download_is_refused(serve, answer, code) -> None:
    assert _finish(serve(answer)) == code


def test_an_endless_download_stops_at_the_promised_size(serve) -> None:
    def endless(handler) -> None:
        handler.send_response(200)
        handler.end_headers()
        while True:
            handler.wfile.write(DATA)

    job = serve(endless)
    assert _finish(job) == "damaged"
    assert job.received <= len(DATA) + (1 << 16)


def test_a_silent_server_does_not_hang_the_update(serve, monkeypatch) -> None:
    monkeypatch.setattr(updater, "HTTP_TIMEOUT_S", 0.2)
    release = threading.Event()

    def silent(handler) -> None:
        _answer(DATA[:1000], len(DATA))(handler)
        release.wait(10)

    job = serve(silent)
    assert _finish(job) == "network"
    release.set()


def test_cancel_stops_the_download(serve) -> None:
    def slow(handler) -> None:
        handler.send_response(200)
        handler.end_headers()
        while True:
            handler.wfile.write(b"x")
            time.sleep(0.01)

    job = serve(slow)
    job.cancel()
    assert _finish(job) == "cancelled"


def test_two_games_do_not_update_at_once(serve, monkeypatch, tmp_path) -> None:
    lock = update_apply.lock
    monkeypatch.setattr(update_apply, "lock", lambda root, timeout: lock(root, 0))
    with lock(tmp_path, 0):
        assert _finish(serve(_answer(DATA, len(DATA)))) == "busy"


def test_a_full_disk_is_found_before_the_download(serve, monkeypatch) -> None:
    monkeypatch.setattr(updater.shutil, "disk_usage", lambda path: type("Usage", (), {"free": len(DATA)}))
    assert _finish(serve(_answer(DATA, len(DATA)))) == "space"


def test_tidying_leaves_the_download_of_a_second_game_alone(serve, tmp_path) -> None:
    app = updater.installation()
    assert app is not None
    (tmp_path / "updates").mkdir()
    with update_apply.lock(tmp_path, 0):
        updater._tidy(app)
    assert (tmp_path / "updates").exists()
    updater._tidy(app)
    assert not (tmp_path / "updates").exists()


# --- Menu and update screen ---


@pytest.fixture
def screen(monkeypatch):
    pygame.init()
    if pygame.display.get_surface() is None:
        pygame.display.set_mode((1280, 720))

    class Job:
        def __init__(self, release: Release) -> None:
            self.release, self.stage, self.received, self.error = release, "download", 0, None
            self.cancelled = self.committed = False

        def cancel(self) -> None:
            self.cancelled = True

        def commit(self) -> bool:
            self.committed = True
            return True

    monkeypatch.setattr(updater, "Update", Job)
    monkeypatch.setattr(updater, "_available", Release("99.0.0", "", 100, ""))
    return pygame.Surface((1280, 720))


def test_the_menu_offers_the_update_above_quit(screen, monkeypatch) -> None:
    from scripts.state_manager import MenuState

    monkeypatch.setattr(updater, "_available", None)
    menu = MenuState()
    menu.list_widget.select(len(menu.options) - 1)
    menu.update(0.016)
    assert "menu.update" not in menu.options_keys
    monkeypatch.setattr(updater, "_available", Release("99.0.0", "", 100, ""))
    menu.update(0.016)
    menu.update(0.016)
    menu.render(screen)
    assert menu.options[-2:] == ["Update to v99.0.0", "Quit"]
    assert menu.options_keys[menu.list_widget.selected_index] == "menu.quit"  # the selection stays where it was
    assert len(menu.list_widget.hit_rects) == len(menu.options) == len(menu.options_keys)
    menu.list_widget.move_up()
    menu.handle_actions(["menu_select"])
    menu.update(0.016)
    assert menu.next_state == "Update"


def test_an_offer_known_before_the_menu_opens_is_not_lost(screen, monkeypatch) -> None:
    from scripts.state_manager import MenuState

    monkeypatch.setenv("NINJA_UPDATE_SERVER", "http://127.0.0.1:1")
    monkeypatch.setenv("NINJA_UPDATE_NOW", "1")
    menu = MenuState()
    assert "menu.update" in menu.options_keys
    assert menu.next_state == "Update"


def test_the_browser_offers_none(screen, monkeypatch) -> None:
    from scripts.state_manager import MenuState

    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    assert "menu.update" not in MenuState().options_keys


def test_the_screen_downloads_and_then_quits_the_game(screen) -> None:
    from scripts.states.update import CANCEL, UpdateState

    state = UpdateState()
    assert state.widget.options == [CANCEL]
    state.job.stage = "prepare"
    state.update(0.016)
    state.render(screen)
    assert state.widget.options == []  # too late to cancel
    state.handle_actions(["menu_quit", "menu_select"])
    state.update(0.016)
    assert not state.request_back and not state.quit_requested
    state.job.stage = "ready"
    state.update(0.016)
    assert state.job.committed and state.quit_requested


def test_cancel_goes_back(screen) -> None:
    from scripts.states.update import UpdateState

    state = UpdateState()
    state.handle_actions(["menu_select"])
    state.update(0.016)
    assert state.job.cancelled and state.request_back


def test_a_failed_update_can_be_tried_again(screen) -> None:
    from scripts.states.update import BACK, DOWNLOAD_PAGE, RETRY, UpdateState

    state = UpdateState()
    first = state.job
    first.stage, first.error = "failed", UpdateError("network")
    state.update(0.016)
    assert state.widget.options == [RETRY, DOWNLOAD_PAGE, BACK]
    state.handle_actions(["menu_select"])
    state.update(0.016)
    assert state.job is not first and state.error is None


def test_an_undone_update_is_explained_at_the_next_start(screen, monkeypatch) -> None:
    from scripts.states.update import BACK, DOWNLOAD_PAGE, UpdateState

    monkeypatch.setattr(updater, "_available", None)  # the check is still running
    state = UpdateState(UpdateError("start"))
    assert state.job is None and state.widget.options == [DOWNLOAD_PAGE, BACK]
    assert state._texts()[0] == "The update was undone"


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_every_error_has_help_that_fits_on_the_card(screen, monkeypatch, platform) -> None:
    from scripts.states import update
    from scripts.ui import UI

    monkeypatch.setattr(sys, "platform", platform)
    sources = "".join((ROOT / "scripts" / f).read_text(encoding="utf-8") for f in ("updater.py", "update_apply.py"))
    codes = set(re.findall(r'UpdateError\(\s*"(\w+)"', sources)) | {"in_use"}
    codes -= {"cancelled"} | ({"translocated"} if platform == "win32" else set())
    assert {"network", "damaged", "space", "permission", "start", "busy", "failed"} <= codes
    for code in codes:
        assert code == "failed" or update.help_lines(code) != update.help_lines("failed"), code
        state = update.UpdateState(UpdateError(code))
        state.render(screen)
        lines = state._texts()[1]
        assert len(lines) <= 4
        assert max(UI.get_font(14).size(line)[0] for line in lines) <= 820 - 40, lines
