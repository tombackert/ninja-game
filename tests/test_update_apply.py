"""The update helper: swapping the installed app and taking that back (scripts/update_apply.py).

tools/updater_e2e.py runs the same with real builds.
"""

from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from scripts import update_apply
from scripts.update_apply import Swap, UpdateError, beside
from scripts.version import VERSION

ROOT = Path(__file__).resolve().parent.parent
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="starts scripts as programs")


def _version(folder: Path, text: str, exe: str = "Game.exe") -> list[Path]:
    """A two-part app like the Windows build: a program and the folder with its files."""
    (folder / "_internal" / "data").mkdir(parents=True)
    (folder / "_internal" / "data" / "a.txt").write_text(text)
    (folder / exe).write_text(text)
    return [folder / exe, folder / "_internal"]


def _swap(tmp_path: Path) -> tuple[Swap, Path]:
    new = _version(tmp_path / "download", "new")
    old = _version(tmp_path / "installed", "old", exe="Renamed by the player.exe")
    (tmp_path / "installed" / "notes.txt").write_text("the player's")
    return Swap(list(zip(new, old))), tmp_path / "installed"


def _content(folder: Path) -> dict[str, str]:
    return {p.relative_to(folder).as_posix(): p.read_text() for p in sorted(folder.rglob("*")) if p.is_file()}


def _installed(text: str) -> dict[str, str]:
    return {"Renamed by the player.exe": text, "_internal/data/a.txt": text, "notes.txt": "the player's"}


def test_swap_replaces_only_the_games_files(tmp_path) -> None:
    swap, installed = _swap(tmp_path)
    swap.prepare()
    swap.run()
    swap.clean()
    assert _content(installed) == _installed("new")


def test_undo_after_the_swap_restores_the_old_version(tmp_path) -> None:
    swap, installed = _swap(tmp_path)
    swap.prepare()
    swap.run()
    swap.undo()
    swap.clean()
    assert _content(installed) == _installed("old")


@pytest.mark.parametrize("fails_at", range(4))
def test_a_rename_that_fails_is_taken_back(tmp_path, monkeypatch, fails_at) -> None:
    swap, installed = _swap(tmp_path)
    swap.prepare()
    rename, calls = os.rename, []

    def failing(src, dst):
        calls.append(src)
        if len(calls) == fails_at + 1:
            raise PermissionError(errno.EACCES, "denied")
        rename(src, dst)

    monkeypatch.setattr(update_apply, "IN_USE_TIMEOUT_S", 0.0)
    monkeypatch.setattr(os, "rename", failing)
    with pytest.raises(PermissionError):
        swap.run()
    swap.undo()
    swap.clean()
    assert _content(installed) == _installed("old")


@pytest.mark.parametrize("dies_at", range(5))
def test_a_power_cut_during_the_swap_never_leaves_a_mixed_app(tmp_path, monkeypatch, dies_at) -> None:
    swap, installed = _swap(tmp_path)
    swap.prepare()
    rename, calls = os.rename, []

    def dying(src, dst):
        if len(calls) == dies_at:
            raise KeyboardInterrupt
        calls.append(src)
        rename(src, dst)

    monkeypatch.setattr(os, "rename", dying)
    try:
        swap.run()
    except KeyboardInterrupt:
        pass
    program, files = installed / "Renamed by the player.exe", installed / "_internal" / "data" / "a.txt"
    if program.exists():
        assert files.read_text() == program.read_text()
    else:
        assert beside(program, "old").read_text() == "old"  # and the old version is still there


def test_leftovers_of_an_earlier_update_do_not_get_in_the_way(tmp_path) -> None:
    swap, installed = _swap(tmp_path)
    for tag in ("new", "old"):
        beside(installed / "_internal", tag).mkdir()
        (beside(installed / "_internal", tag) / "junk").write_text("junk")
        beside(installed / "Renamed by the player.exe", tag).write_text("junk")
    swap.prepare()
    swap.run()
    swap.clean()
    assert _content(installed) == _installed("new")


def test_a_full_disk_stops_at_the_first_file(tmp_path, monkeypatch) -> None:
    swap, installed = _swap(tmp_path)

    def full(fd):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(os, "fsync", full)
    with pytest.raises(UpdateError) as e:
        swap.prepare()
    assert e.value.code == "space"
    assert _content(installed / "_internal") == {"data/a.txt": "old"}


def test_an_incomplete_download_is_refused(tmp_path) -> None:
    swap, _ = _swap(tmp_path)
    (tmp_path / "download" / "Game.exe").unlink()
    with pytest.raises(UpdateError):
        swap.prepare()


def test_errors_get_the_message_that_helps() -> None:
    assert update_apply.os_error(PermissionError(errno.EPERM, "")).code == "permission"
    assert update_apply.os_error(OSError(errno.EROFS, "")).code == "permission"
    assert update_apply.os_error(OSError(errno.ENOSPC, "")).code == "space"
    assert update_apply.os_error(OSError(errno.EIO, "")).code == "failed"


def test_the_lock_is_exclusive_and_ends_with_its_holder(tmp_path) -> None:
    with update_apply.lock(tmp_path, 0) as first, update_apply.lock(tmp_path, 0) as second:
        assert (first, second) == (True, False)
    with update_apply.lock(tmp_path, 0) as again:
        assert again


def test_the_language_between_versions_stays() -> None:
    """Installed games of every older version speak this; a change cuts them off from updates."""
    assert update_apply.PROTOCOL == 1
    assert update_apply.ARGUMENT == "--apply-update"
    assert (update_apply.WORK_DIR, update_apply.JOB, update_apply.STATUS) == ("updates", "job.json", "status.json")
    assert (update_apply.GO, update_apply.STARTED, update_apply.RESULT) == ("go", "started.json", "result.json")
    assert update_apply.LOCK == "update.lock"


# --- The helper as a process, between a game that quits and one that starts ---

GAME = """
import json, os, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, {root!r})
from scripts import update_apply
work = Path({work!r})
job = json.loads((work / "job.json").read_text())
job["pid"] = os.getpid()
(work / "job.json").write_text(json.dumps(job))
run = "import sys; from scripts import update_apply; sys.exit(update_apply.main(sys.argv[1]))"
helper = subprocess.Popen([sys.executable, "-c", run, str(work / "job.json")], cwd={root!r}, start_new_session=True)
while not (work / "status.json").exists():
    time.sleep(0.01)
print((work / "status.json").read_text())
if {locked}:
    Path(job["launch"]).parent.chmod(0o555)
if {go}:
    (work / "go").touch()
"""

NEW_GAME = """#!{python}
import json
from pathlib import Path
if {starts}:
    Path({work!r}, "started.json").write_text(json.dumps({{"version": {version!r}, "pid": 1}}))
"""


def _run_helper(
    tmp_path: Path, *, starts: bool = True, go: bool = True, version: str = VERSION, locked: bool = False
) -> tuple[dict, Path]:
    """Update a script that acts as the game; returns (the helper's status, the installed script)."""
    work = tmp_path / "user" / "updates"
    work.mkdir(parents=True)
    new, installed = tmp_path / "new", tmp_path / "games" / "installed"
    installed.parent.mkdir()
    new.write_text(NEW_GAME.format(python=sys.executable, starts=starts, work=str(work), version=VERSION))
    installed.write_text(f"#!/bin/sh\ntouch '{tmp_path}/old-runs'\n")
    new.chmod(0o755)
    installed.chmod(0o755)
    job = {"protocol": 1, "version": version, "pid": 0, "entries": [[str(new), str(installed)]]}
    (work / "job.json").write_text(json.dumps({**job, "launch": str(installed)}))
    game = textwrap.dedent(GAME.format(root=str(ROOT), work=str(work), go=go, locked=locked))
    done = subprocess.run([sys.executable, "-c", game], capture_output=True, text=True, timeout=60)
    with update_apply.lock(work.parent, 30) as ended:
        assert ended, "the helper did not end"
    installed.parent.chmod(0o755)
    assert locked or [p.name for p in installed.parent.iterdir()] == ["installed"]
    return json.loads(done.stdout), installed


@posix_only
def test_helper_updates_and_starts_the_new_version(tmp_path) -> None:
    status, installed = _run_helper(tmp_path)
    assert status == {"state": "ready", "version": VERSION}
    assert "started.json" in installed.read_text()
    assert not (tmp_path / "user/updates/result.json").exists()


@posix_only
def test_helper_puts_the_old_version_back_if_the_new_one_dies(tmp_path) -> None:
    _, installed = _run_helper(tmp_path, starts=False)
    _assert_old_version_is_back(tmp_path, installed, "start")


@posix_only
@pytest.mark.skipif(sys.platform != "win32" and os.geteuid() == 0, reason="root may write everywhere")
def test_helper_starts_the_old_version_if_the_swap_is_forbidden(tmp_path) -> None:
    """E.g. macOS's App Management, which only shows when the installed app is touched."""
    _, installed = _run_helper(tmp_path, locked=True)
    _assert_old_version_is_back(tmp_path, installed, "permission")


def _assert_old_version_is_back(tmp_path: Path, installed: Path, error: str) -> None:
    assert "old-runs" in installed.read_text()
    assert json.loads((tmp_path / "user/updates/result.json").read_text()) == {"error": error, "version": VERSION}
    deadline = time.monotonic() + 10
    while not (tmp_path / "old-runs").exists():
        assert time.monotonic() < deadline, "the old version was not started again"
        time.sleep(0.01)


@posix_only
def test_helper_changes_nothing_if_the_game_did_not_say_go(tmp_path) -> None:
    _, installed = _run_helper(tmp_path, go=False)
    assert "old-runs" in installed.read_text()
    assert not (tmp_path / "old-runs").exists()  # the player closed it: it stays closed


@posix_only
def test_helper_refuses_a_version_that_is_not_the_promised_one(tmp_path) -> None:
    status, installed = _run_helper(tmp_path, version="99.0.0", go=False)
    assert (status["state"], status["error"]) == ("failed", "damaged")
    assert "old-runs" in installed.read_text()
