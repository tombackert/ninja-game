"""Updates the desktop app from inside the game (title menu: scripts/update_card.py).

Once per start a background thread asks GitHub for the latest release. If that
is newer, the menu offers it; ``scripts/states/update.py`` then runs an
``Update``: download the zip for this system, check its size and SHA-256
against the release, unpack it, and start the new version as the helper that
swaps the app once the game has quit (``scripts/update_apply.py``).

What is trusted: HTTPS to GitHub and the account that publishes the releases,
the same as for a download by hand. The checksum comes from the same place, so
it catches damaged downloads, not a hijacked account.

Only in the packaged app (``installation``), not from source, in the browser or
under the itch.io app, which updates games itself. Nothing here raises into the
game: without a network, or on any error while checking, there is no offer.

``NINJA_UPDATE_SERVER`` points at another release server for tests
(``tools/updater_e2e.py``); only this computer's own address is accepted. With
it, ``NINJA_UPDATE_NOW=1`` takes the offer without a click.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from scripts import update_apply
from scripts.logger import get_logger
from scripts.update_apply import UpdateError
from scripts.version import VERSION

log = get_logger("update")

REPO = "tombackert/ninja-game"
HTTP_TIMEOUT_S = 15.0  # without a byte
HELPER_TIMEOUT_S = 180.0  # to copy the new version next to the old one
MAX_ANSWER = 4 << 20
MAX_ZIP = 1 << 30
DISK_RATIO = 8  # free space needed / zip size: the zip, the unpacked app and its copy (2.2 each in v3.6), spare


# --- The installed app ---


@dataclass(frozen=True)
class Installation:
    launch: Path  # what starts the game: the .app, or the .exe
    zip_name: str  # the release file for this system
    entries: Tuple[Tuple[str, Path], ...]  # (path in the zip, installed path)

    @property
    def folder(self) -> Path:
        return self.launch.parent


def installation() -> Optional[Installation]:
    """The packaged app this game runs from; None where it cannot update itself."""
    if not getattr(sys, "frozen", False):
        return None
    exe = Path(sys.executable).resolve()
    if any((folder / ".itch").is_dir() for folder in exe.parents):
        return None  # installed through the itch.io app
    if sys.platform == "darwin":
        import platform

        app = exe.parents[2]
        if app.suffix != ".app":
            return None
        chip = "arm64" if platform.machine() == "arm64" else "intel"
        return Installation(app, f"NinjaGame-mac-{chip}.zip", (("Ninja Game.app", app),))
    if sys.platform == "win32":
        # Only these two are the game's: the folder around them may be the player's
        entries = (("Ninja Game/Ninja Game.exe", exe), ("Ninja Game/_internal", exe.parent / "_internal"))
        return Installation(exe, "NinjaGame-windows.zip", entries)
    return None


def obstacle(app: Installation) -> Optional[UpdateError]:
    """Why this app may not be replaced, found out before downloading anything."""
    if "/AppTranslocation/" in app.launch.as_posix():
        return UpdateError("translocated", str(app.launch))
    probe = app.folder / f".update-probe-{os.getpid()}"  # os.access() does not know on Windows
    try:
        probe.touch()
        probe.unlink()
    except OSError as e:
        return update_apply.os_error(e)
    if not all(os.access(path, os.W_OK) for _, path in app.entries):
        return UpdateError("permission", f"no write access: {app.launch}")
    return None


# --- Releases ---


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    size: int
    sha256: str
    headline: str = ""  # the first point of its notes


def _headline(notes: Any) -> str:
    """The title of the first point in a release's notes ("- **Title:** text"), or ""."""
    point = re.search(r"^[-*] \*\*(.{1,200}?)\*\*", notes, re.MULTILINE) if isinstance(notes, str) else None
    if point is None:
        return ""
    return "".join(c for c in point[1] if c.isprintable() and c != "`").strip().rstrip(":")


def _version_key(version: str) -> Tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def _test_server() -> Optional[str]:
    server = os.environ.get("NINJA_UPDATE_SERVER", "")
    return server if re.fullmatch(r"http://127\.0\.0\.1:\d+", server) else None


def taken_at_once() -> bool:
    """Whether a test wants the update without a click in the menu."""
    return _test_server() is not None and os.environ.get("NINJA_UPDATE_NOW") == "1"


def _source() -> Tuple[str, str]:
    """(address of the latest release's description, address below which its files are)"""
    test_server = _test_server()
    if test_server is not None:
        return f"{test_server}/latest", f"{test_server}/download"
    return f"https://api.github.com/repos/{REPO}/releases/latest", f"https://github.com/{REPO}/releases/download"


class _HttpsOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        if not newurl.startswith("https://"):
            raise urllib.error.URLError(f"redirect to an address without https: {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url: str) -> Any:
    import certifi

    # The bundled app has no root certificates of its own (scripts/network/online.py)
    https = urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where()))
    request = urllib.request.Request(url, headers={"User-Agent": "ninja-game"})
    return urllib.request.build_opener(https, _HttpsOnly).open(request, timeout=HTTP_TIMEOUT_S)


def parse_release(data: Any, zip_name: str) -> Optional[Release]:
    """The release GitHub describes in ``data`` if it is newer than this game and complete."""
    try:
        tag = re.fullmatch(r"v(\d{1,6}\.\d{1,6}\.\d{1,6})", data["tag_name"])
        if tag is None or data["draft"] or data["prerelease"] or _version_key(tag[1]) <= _version_key(VERSION):
            return None
        # A release appears before all of its files are uploaded
        asset = next((a for a in data["assets"] if a["name"] == zip_name and a["state"] == "uploaded"), None)
        digest = re.fullmatch(r"sha256:([0-9a-f]{64})", asset["digest"]) if asset else None
        if asset is None or digest is None or not 0 < int(asset["size"]) <= MAX_ZIP:
            return None
        url = f"{_source()[1]}/v{tag[1]}/{zip_name}"
        return Release(tag[1], url, int(asset["size"]), digest[1], _headline(data.get("body")))
    except (KeyError, TypeError, ValueError):
        return None


def fetch_latest(zip_name: str) -> Optional[Release]:
    with _open(_source()[0]) as response:
        return parse_release(json.loads(response.read(MAX_ANSWER)), zip_name)


# --- At the start of the game ---

_available: Optional[Release] = None


def available() -> Optional[Release]:
    """The newer release, once the check at the start has found one."""
    return _available


def begin() -> Optional[UpdateError]:
    """Call once at the start: looks for a new release in the background.
    Returns why the last update was undone, if it was."""
    app = installation()
    if app is None:
        return None
    result = update_apply.read_json(_work_dir() / update_apply.RESULT)
    threading.Thread(target=_check, args=(app,), name="update-check", daemon=True).start()
    if result is None:
        return None
    log.warn("the last update was undone:", result)
    return UpdateError(str(result.get("error", "failed")), "undone")


def first_frame_shown() -> None:
    """This version works: tell the update helper, if one waits for it, and tidy up after it."""
    app = installation()
    if app is None:
        return
    if (_work_dir() / update_apply.JOB).exists():
        with contextlib.suppress(OSError):
            update_apply.write_json(_work_dir() / update_apply.STARTED, {"version": VERSION, "pid": os.getpid()})
    leftovers = [update_apply.beside(path, tag) for _, path in app.entries for tag in ("new", "old")]
    if any(path.exists() for path in [_work_dir(), *leftovers]):
        threading.Thread(target=_tidy, args=(app,), name="update-tidy", daemon=True).start()


def _user_root() -> Path:
    return Path.cwd()  # packaging/desktop_main.py starts the game in the player's folder


def _work_dir() -> Path:
    return _user_root() / update_apply.WORK_DIR


def _check(app: Installation) -> None:
    global _available
    try:
        _available = fetch_latest(app.zip_name)
        log.info("newer release:", _available.version if _available else "none")
    except Exception as e:  # offline, a proxy's login page, GitHub's rate limit, ...
        log.info("no answer about new releases:", repr(e))


def _tidy(app: Installation) -> None:
    """Delete what an update left behind, once its helper has ended."""
    root = _user_root()
    # Without this file a second game is just updating: leave its download alone
    ended = (_work_dir() / update_apply.STARTED).exists()
    try:
        with update_apply.lock(root, timeout=60.0 if ended else 0.0) as held:
            if held:
                update_apply.remove(_work_dir())
                update_apply.Swap([(Path(), path) for _, path in app.entries]).clean()
    except OSError as e:
        log.warn("could not tidy up after an update:", repr(e))


# --- One update ---


class Update:
    """Downloads and prepares ``release`` in a thread; the update screen polls it.

    ``stage`` goes from "download" over "prepare" to "ready", or ends in
    "failed" (see ``error``) or "cancelled". When "ready", call ``commit`` and
    quit at once: the helper swaps the app as soon as the game has ended.
    """

    def __init__(self, release: Release) -> None:
        self.release = release
        self.stage = "download"
        self.received = 0
        self.error: Optional[UpdateError] = None
        self._cancel = threading.Event()
        self._root = _user_root()
        self._work = _work_dir()
        threading.Thread(target=self._run, name="update", daemon=True).start()

    def cancel(self) -> None:
        self._cancel.set()

    def commit(self) -> bool:
        """Tell the helper to go ahead; True if the game must quit now."""
        try:
            (self._work / update_apply.GO).touch()
        except OSError as e:
            self.error = _classify(e)
            self.stage = "failed"
            return False
        return True

    def _run(self) -> None:
        try:
            app = installation()
            if app is None:
                raise UpdateError("failed", "not a packaged app")
            blocked = obstacle(app)
            if blocked is not None:
                raise blocked
            # A cancelled download may hold it until its connection times out
            with update_apply.lock(self._root, timeout=HTTP_TIMEOUT_S + 5) as held:
                if not held:
                    raise UpdateError("busy")
                update_apply.remove(self._work)
                self._work.mkdir()
                need = self.release.size * DISK_RATIO
                if min(shutil.disk_usage(p).free for p in (self._work, app.folder)) < need:
                    raise UpdateError("space", f"{need} bytes needed")
                archive = self._work / "download.zip"
                self._download(archive)
                self.stage = "prepare"
                unpacked = self._unpack(archive)
            self._start_helper(app, unpacked)
            self.stage = "ready"
        except Exception as e:
            if self._cancel.is_set():
                self.stage = "cancelled"
            else:
                self.error = _classify(e)
                self.stage = "failed"
                log.warn("update failed:", self.error.code, repr(e))

    def _download(self, target: Path) -> None:
        digest = hashlib.sha256()
        with _open(self.release.url) as response, open(target, "wb") as f:
            while self.received <= self.release.size:
                chunk = response.read1(1 << 16)  # what has arrived: a slow line must not delay Cancel
                if self._cancel.is_set():
                    raise UpdateError("cancelled")
                if not chunk:
                    break
                f.write(chunk)
                digest.update(chunk)
                self.received += len(chunk)
        if self.received < self.release.size:
            raise UpdateError("network", f"ended after {self.received} of {self.release.size} bytes")
        if self.received != self.release.size or digest.hexdigest() != self.release.sha256:
            raise UpdateError("damaged", "size or SHA-256 differs from the release")

    def _unpack(self, archive: Path) -> Path:
        target = self._work / "new"
        if sys.platform == "darwin":  # zipfile loses the links and permissions an .app needs
            command = ["/usr/bin/ditto", "-x", "-k", str(archive), str(target)]
            done = subprocess.run(command, capture_output=True, text=True)
            if done.returncode != 0:
                raise UpdateError("space" if "No space" in done.stderr else "damaged", done.stderr.strip())
        else:
            with zipfile.ZipFile(archive) as z:
                z.extractall(target)
        archive.unlink()
        return target

    def _start_helper(self, app: Installation, unpacked: Path) -> None:
        entries: List[Tuple[str, str]] = [(str(unpacked / name), str(path)) for name, path in app.entries]
        program = Path(entries[0][0])
        if app.launch.suffix == ".app":
            program = program / "Contents" / "MacOS" / "Ninja Game"
        job: Dict[str, Any] = {
            "protocol": update_apply.PROTOCOL,
            "version": self.release.version,
            "pid": os.getpid(),
            "entries": entries,
            "launch": str(app.launch),
        }
        job_path = self._work / update_apply.JOB
        update_apply.write_json(job_path, job)
        try:
            helper = subprocess.Popen(
                [str(program), update_apply.ARGUMENT, str(job_path)],
                cwd=self._root,
                env=update_apply.child_env(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,  # outlives the game (POSIX)
            )
        except OSError as e:
            raise UpdateError("start", repr(e)) from e
        deadline = time.monotonic() + HELPER_TIMEOUT_S
        while True:
            ended = helper.poll() is not None
            status = update_apply.read_json(self._work / update_apply.STATUS)
            if status is not None and status.get("state") == "ready":
                return
            if status is not None:
                raise UpdateError(str(status.get("error", "failed")), str(status.get("detail", "")))
            if ended:
                raise UpdateError("start", f"the helper ended with exit code {helper.returncode}")
            if time.monotonic() > deadline:
                helper.kill()
                raise UpdateError("failed", "the helper did not answer")
            time.sleep(0.05)


def _classify(e: Exception) -> UpdateError:
    if isinstance(e, UpdateError):
        return e
    if isinstance(e, zipfile.BadZipFile):
        return UpdateError("damaged", str(e))
    # Everything the network layer raises is an OSError too, but without a file name
    if isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError, ssl.SSLError)):
        return UpdateError("network", str(e))
    if isinstance(e, OSError):
        return update_apply.os_error(e)
    if type(e).__module__ == "http.client":
        return UpdateError("network", repr(e))
    return UpdateError("failed", repr(e))
