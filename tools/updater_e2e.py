#!/usr/bin/env python3
"""End-to-end test of the desktop app's updater with real builds.

    pyinstaller packaging/ninja-game.spec --noconfirm
    python tools/updater_e2e.py                      # builds a v99.0.0 of this source to update to
    python tools/updater_e2e.py --only update crash  # some scenarios
    python tools/updater_e2e.py --published NinjaGame-mac-arm64.zip   # also update from a published version

Each scenario installs the old build into a folder of its own, serves the new
one from this computer the way GitHub does, lets the game take the update
without a click (NINJA_UPDATE_NOW) and then checks what is installed, what runs
and that the player's files are untouched. Runs headless, on macOS and Windows;
the desktop build runs it before anything is published, since a broken updater
cannot be repaired by an update. Needs PyInstaller only to build.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import hashlib
import http.server
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from typing import Callable, Dict, Iterator, Optional

ROOT = Path(__file__).resolve().parent.parent
MAC = sys.platform == "darwin"
APP = "Ninja Game.app" if MAC else "Ninja Game"
NEW_VERSION = "99.0.0"
# For a whole update: download, unpack, copy, swap and start. Longer than the game gives
# the copy alone (HELPER_TIMEOUT_S in scripts/updater.py), so a slow runner is no failure.
TIMEOUT_S = 300.0
SAVE = '{"coins": 4711}'


# --- Builds ---


def build_new(target: Path) -> Path:
    """Build this source as v99.0.0, from a copy so that the checkout stays as it is."""
    source = target / "source"
    source.mkdir(parents=True)
    for name in ("scripts", "data", "packaging"):
        shutil.copytree(ROOT / name, source / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("app.py", "game.py", "server.py"):
        shutil.copy2(ROOT / name, source / name)
    version = source / "scripts" / "version.py"
    text, count = re.subn(r'^VERSION = "[\d.]+"$', f'VERSION = "{NEW_VERSION}"', version.read_text(), flags=re.M)
    assert count == 1, "no VERSION in scripts/version.py"
    version.write_text(text)
    command = [sys.executable, "-m", "PyInstaller", "packaging/ninja-game.spec", "--noconfirm", "--log-level", "WARN"]
    subprocess.run(command, cwd=source, env={**os.environ, "NINJA_GAME_VERSION": NEW_VERSION}, check=True)
    return source / "dist" / APP


def unpack(archive: Path, target: Path) -> Path:
    target.mkdir()
    if MAC:
        subprocess.run(["ditto", "-x", "-k", str(archive), str(target)], check=True)
    else:
        shutil.unpack_archive(archive, target)
    return target / APP


def pack(app: Path, archive: Path) -> None:
    """The same way as .github/workflows/desktop-build.yml."""
    if MAC:
        subprocess.run(["ditto", "-c", "-k", "--keepParent", str(app), str(archive)], check=True)
    else:
        command = f"Compress-Archive -Path '{app}' -DestinationPath '{archive}'"
        subprocess.run(["pwsh", "-NoProfile", "-Command", command], check=True)


def copy_app(app: Path, target: Path) -> Path:
    shutil.copytree(app, target / APP, symlinks=True)
    return target / APP


def program(app: Path) -> Path:
    return app / "Contents" / "MacOS" / "Ninja Game" if MAC else app / "Ninja Game.exe"


def data_dir(app: Path) -> Path:
    return app / "Contents" / "Resources" / "data" if MAC else app / "_internal" / "data"


def sign(app: Path) -> None:
    if MAC:  # the same ad-hoc signature PyInstaller makes, after changing the app
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app)], check=True, capture_output=True)


def fingerprint(folder: Path) -> Dict[str, str]:
    """Every file, link and permission below ``folder``."""
    result = {}
    for path in sorted(folder.rglob("*")):
        name = path.relative_to(folder).as_posix()
        if path.is_symlink():
            result[name] = "-> " + os.readlink(path)
        elif path.is_file():
            executable = bool(path.stat().st_mode & stat.S_IXUSR) if MAC else False
            result[name] = f"{hashlib.sha256(path.read_bytes()).hexdigest()} {executable}"
    return result


# --- A release server on this computer ---


class Server:
    def __init__(self, archive: Path, version: str = NEW_VERSION, serve: Optional[Callable] = None) -> None:
        data = archive.read_bytes()
        names = ("NinjaGame-windows.zip", "NinjaGame-mac-arm64.zip", "NinjaGame-mac-intel.zip")
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        latest = {
            "tag_name": f"v{version}",
            "draft": False,
            "prerelease": False,
            "assets": [{"name": n, "state": "uploaded", "size": len(data), "digest": digest} for n in names],
        }
        self.downloads = 0
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                body = json.dumps(latest).encode()
                if self.path != "/latest":
                    server.downloads += 1
                    body = data
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                with contextlib.suppress(OSError):
                    if body is data and serve is not None:
                        serve(self.wfile, data)
                    else:
                        self.wfile.write(body)

            def log_message(self, *args: object) -> None:
                pass

        self._http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._http.server_port}"
        threading.Thread(target=self._http.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._http.shutdown()
        self._http.server_close()


# --- One player's computer ---


class Player:
    def __init__(self, folder: Path, old: Path) -> None:
        self.install = folder / "Meine Spiele ü"  # spaces and umlauts, like real user names
        self.install.mkdir(parents=True)
        self.app = copy_app(old, self.install)
        self.neighbour = (self.install if MAC else self.app) / "my notes.txt"
        self.neighbour.write_text("not part of the game")
        self.user = folder / "user"
        (self.user / "data").mkdir(parents=True)
        self.save = self.user / "data" / "collectables.json"
        self.save.write_text(SAVE)
        self.log = folder / "game.log"
        self.game: Optional[subprocess.Popen] = None

    def start(self, server: Server, now: bool = True) -> None:
        env = {
            **os.environ,
            "NINJA_UPDATE_SERVER": server.url,
            "NINJA_UPDATE_NOW": "1" if now else "0",
            "NINJA_GAME_USER_DIR": str(self.user),
            "SDL_VIDEODRIVER": "dummy",
            "SDL_AUDIODRIVER": "dummy",
        }
        with open(self.log, "w") as out:
            self.game = subprocess.Popen([str(program(self.app))], env=env, stdout=out, stderr=out, cwd=self.install)

    def output(self) -> str:
        text = self.log.read_text(errors="replace") if self.log.exists() else ""
        update_log = self.user / "logs" / "update.log"
        return text + (update_log.read_text(errors="replace") if update_log.exists() else "")

    def wait(self, what: str, condition: Callable[[], bool], timeout: float = TIMEOUT_S) -> None:
        deadline = time.monotonic() + timeout
        while not condition():
            if time.monotonic() > deadline:
                raise AssertionError(f"timed out waiting for: {what}")
            time.sleep(0.05)

    def wait_failed(self, code: str) -> None:
        self.wait(f"update failed: {code}", lambda: f"update failed: {code}" in self.output())
        assert self.game is not None and self.game.poll() is None, "the game must go on after a failed update"

    def running(self) -> list[int]:
        """Processes that run from this player's folders."""
        root = str(self.install.parent) + os.sep
        if MAC:
            lines = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout.splitlines()
            return [int(line.split()[0]) for line in lines if line.split(None, 1)[1].startswith(root)]
        script = "Get-CimInstance Win32_Process | ForEach-Object { \"$($_.ProcessId)|$($_.ExecutablePath)\" }"
        out = subprocess.run(["pwsh", "-NoProfile", "-Command", script], capture_output=True, text=True).stdout
        pairs = [line.split("|", 1) for line in out.splitlines() if "|" in line]
        return [int(pid) for pid, path in pairs if path.lower().startswith(root.lower())]

    def stop(self) -> None:
        for pid in self.running():
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGTERM if not MAC else signal.SIGKILL)
        if self.game is not None:
            self.game.wait(20)

    def check_untouched(self) -> None:
        assert json.loads(self.save.read_text())["coins"] == 4711, "the player's save changed"
        assert self.neighbour.read_text() == "not part of the game", "a file next to the game changed"

    def check_installed(self, app: Path) -> None:
        installed = fingerprint(self.app)
        installed.pop(self.neighbour.name, None)
        assert installed == fingerprint(app), "the installed files are not those of the expected version"
        leftovers = [p.name for p in self.neighbour.parent.iterdir() if ".update-" in p.name]
        assert not leftovers, f"left behind: {leftovers}"
        if MAC:
            subprocess.run(["codesign", "--verify", "--deep", "--strict", str(self.app)], check=True)
        self.check_untouched()


# --- Scenarios ---


class Lab:
    def __init__(self, folder: Path, old: Path, new: Path) -> None:
        self.folder, self.old, self.new = folder, old, new
        self.archive = folder / "new.zip"
        pack(new, self.archive)

    @contextlib.contextmanager
    def player(self, name: str, archive: Optional[Path] = None, **server_args) -> Iterator[tuple[Player, Server]]:
        player = Player(self.folder / name, self.old)
        server = Server(archive or self.archive, **server_args)
        try:
            yield player, server
        except BaseException:
            print(f"--- {name}: output of the game and the helper\n{player.output()}", file=sys.stderr)
            raise
        finally:
            player.stop()
            server.close()

    def variant(self, name: str, change: Callable[[Path], None]) -> Path:
        """The new version, changed by ``change``, as a zip."""
        folder = self.folder / f"{name}-build"
        folder.mkdir()
        app = copy_app(self.new, folder)
        change(app)
        archive = folder / "new.zip"
        pack(app, archive)
        return archive


def scenario_update(lab: Lab) -> None:
    """The update works: new files, new version runs, nothing left behind."""
    with lab.player("update") as (p, server):
        p.start(server)
        p.wait("the new version runs", lambda: f"{NEW_VERSION} runs" in p.output())
        assert p.game is not None
        assert p.game.wait(10) == 0, "the old game did not quit cleanly"
        p.wait("tidied up", lambda: not (p.user / "updates").exists())
        p.check_installed(lab.new)
        assert len(p.running()) == 1, f"processes: {p.running()}"
        assert server.downloads == 1


def scenario_crash(lab: Lab) -> None:
    """The new version crashes at the start: the old one comes back and says so."""

    def without_images(app: Path) -> None:
        shutil.rmtree(data_dir(app) / "images")
        link = app / "Contents" / "Frameworks" / "data"
        if MAC and not link.is_symlink():
            shutil.rmtree(link / "images", ignore_errors=True)
        sign(app)

    with lab.player("crash", archive=lab.variant("crash", without_images)) as (p, server):
        p.start(server)
        p.wait("put back", lambda: "putting the old version back" in p.output())
        p.wait("tidied up", lambda: not (p.user / "updates").exists())
        p.check_installed(lab.old)
        assert len(p.running()) == 1, f"processes: {p.running()}"


def scenario_unrunnable(lab: Lab) -> None:
    """The new version cannot run here at all: nothing is replaced, the game goes on."""

    def garbage(app: Path) -> None:
        program(app).write_bytes(b"this is no program")

    with lab.player("unrunnable", archive=lab.variant("unrunnable", garbage)) as (p, server):
        p.start(server)
        p.wait_failed("start")
        p.check_installed(lab.old)


def scenario_wrong_version(lab: Lab) -> None:
    """A release whose app has another version than its tag would be offered forever."""
    with lab.player("wrong_version", version="99.0.1") as (p, server):
        p.start(server)
        p.wait_failed("damaged")
        p.check_installed(lab.old)


def scenario_damaged(lab: Lab) -> None:
    """One wrong bit in the download."""

    def flip(out, data: bytes) -> None:
        middle = len(data) // 2
        out.write(data[:middle] + bytes([data[middle] ^ 1]) + data[middle + 1 :])

    with lab.player("damaged", serve=flip) as (p, server):
        p.start(server)
        p.wait_failed("damaged")
        p.check_installed(lab.old)


def scenario_interrupted(lab: Lab) -> None:
    """The connection breaks halfway."""
    with lab.player("interrupted", serve=lambda out, data: out.write(data[: len(data) // 2])) as (p, server):
        p.start(server)
        p.wait_failed("network")
        p.check_installed(lab.old)


def scenario_no_access(lab: Lab) -> None:
    """A folder the game may not write to: said before anything is downloaded."""
    with lab.player("no_access") as (p, server):
        folder = p.install if MAC else p.app
        everyone = "*S-1-1-0"
        if MAC:
            folder.chmod(0o555)
        else:
            subprocess.run(["icacls", str(folder), "/deny", f"{everyone}:(WD,AD)"], check=True, capture_output=True)
        try:
            p.start(server)
            p.wait_failed("permission")
            assert server.downloads == 0
            p.check_installed(lab.old)
        finally:
            if MAC:
                folder.chmod(0o755)
            else:
                subprocess.run(["icacls", str(folder), "/remove:d", everyone], check=True, capture_output=True)


def scenario_closed(lab: Lab) -> None:
    """The game dies while the helper copies: no update behind the player's back."""
    with lab.player("closed") as (p, server):
        p.start(server)
        # Not job.json: the game writes it before it starts the helper, and must not die in between
        p.wait("the helper copies", lambda: any(".update-new" in f.name for f in p.neighbour.parent.iterdir()))
        assert p.game is not None
        p.game.kill()
        p.game.wait(10)
        p.wait("the helper gives up", lambda: "nothing was changed" in p.output() and not p.running())
        p.check_installed(lab.old)
        p.start(server, now=False)  # the next start tidies up
        p.wait("tidied up", lambda: not (p.user / "updates").exists())


def scenario_no_offer(lab: Lab) -> None:
    """The same or an older version is no update."""
    with lab.player("no_offer", version="0.0.1") as (p, server):
        p.start(server)
        p.wait("the check", lambda: "newer release: none" in p.output())
        assert server.downloads == 0 and p.game is not None and p.game.poll() is None


SCENARIOS = {
    name.removeprefix("scenario_"): function for name, function in list(globals().items()) if name[:9] == "scenario_"
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--old", type=Path, default=ROOT / "dist" / APP, help="the build to update from")
    parser.add_argument("--published", type=Path, help="zip of a published version to update from as well")
    parser.add_argument("--new", type=Path, help=f"build of v{NEW_VERSION} to update to (default: build it)")
    parser.add_argument("--only", nargs="+", choices=SCENARIOS, default=list(SCENARIOS))
    parser.add_argument("--jobs", type=int, default=3, help="scenarios at the same time")
    args = parser.parse_args()
    # resolve(): macOS's temporary folder is a link, and processes are found by path
    with tempfile.TemporaryDirectory(prefix="ninja-update-", ignore_cleanup_errors=True) as tmp:
        folder = Path(tmp).resolve()
        lab = Lab(folder, args.old.resolve(), args.new.resolve() if args.new else build_new(folder / "build"))
        runs = [(name, SCENARIOS[name], lab) for name in args.only]
        if args.published:
            (folder / "published").mkdir()
            old = unpack(args.published, folder / "published" / "old")
            runs.append(("published", scenario_update, Lab(folder / "published", old, lab.new)))
        failed = []

        def run(job: tuple[str, Callable[[Lab], None], Lab]) -> None:
            name, scenario, lab = job
            begin = time.monotonic()
            try:
                scenario(lab)
                print(f"ok    {name:<14} {time.monotonic() - begin:5.1f} s", flush=True)
            except Exception:
                failed.append(name)
                print(f"FAIL  {name}\n{traceback.format_exc()}", flush=True)

        with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
            list(pool.map(run, runs))
    print(f"{len(runs) - len(failed)} of {len(runs)} scenarios passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
