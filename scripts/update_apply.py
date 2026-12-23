"""The update helper: swaps the installed desktop app for a downloaded one.

``scripts/updater.py`` (in the running game) downloads and unpacks the new
version, then starts *the new version's own binary* from the download folder
as ``<app> --apply-update <job.json>`` (``packaging/desktop_main.py``), which
runs ``main`` here. So a version that cannot run on this computer fails before
anything was touched. The steps:

1. Copy the new version next to the installed one, check it and report
   ``ready``. No write access, a full disk or a damaged copy end here, while
   the game still runs and can say so.
2. Wait until the game has quit. It must have left a ``go`` file: a game that
   crashed or was closed meanwhile is not updated.
3. Swap by renaming: installed -> ``*.update-old``, new -> installed.
4. Start the new version and wait until it has drawn its first frame
   (``started``). If it ends before that, or a rename failed, put the old
   version back, start it and leave it the reason (``result.json``).
5. Delete the old version.

The files in the work folder are how the versions talk to each other: the
helper and the started game are the new version, the game that updates is any
older one. Changing their names or fields cuts those players off from updates
(``tests/test_update_apply.py`` pins them). Standard library only: this runs
without the game's data and without a window.
"""

from __future__ import annotations

import contextlib
import errno
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from scripts.version import VERSION

ARGUMENT = "--apply-update"
PROTOCOL = 1

# In the work folder (<user folder>/updates)
WORK_DIR = "updates"
JOB = "job.json"  # game -> helper: what to replace
STATUS = "status.json"  # helper -> game: "ready" or "failed"
GO = "go"  # game -> helper: quitting for the update
STARTED = "started.json"  # new version -> helper: drew its first frame
RESULT = "result.json"  # helper -> old version: why the update was undone
LOCK = "update.lock"  # next to the work folder; held while anyone uses it

QUIT_TIMEOUT_S = 60.0  # for the game to end after "go"
IN_USE_TIMEOUT_S = 30.0  # Windows: virus scanners hold on to fresh files for a while
POLL_S = 0.05


class UpdateError(Exception):
    """An update that cannot go on. ``code`` picks the message the player sees
    (``scripts/states/update.py``), ``detail`` is for the log."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


def os_error(e: OSError) -> UpdateError:
    if e.errno == errno.ENOSPC or getattr(e, "winerror", None) == 112:
        return UpdateError("space", str(e))
    if isinstance(e, PermissionError) or e.errno == errno.EROFS:
        return UpdateError("permission", str(e))
    return UpdateError("failed", str(e))


# --- Files both sides use ---


def write_json(path: Path, data: Dict[str, Any]) -> None:
    """Write in one step: the other process never reads half a file."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    _retry(lambda: os.replace(tmp, path), 2.0)  # Windows: refused while the other side reads it


def read_json(path: Path) -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


@contextlib.contextmanager
def lock(user_root: Path, timeout: float) -> Iterator[bool]:
    """Hold the update lock (yields False if someone else keeps it for ``timeout``
    seconds). The system frees it when its process ends, however that happens."""
    with open(user_root / LOCK, "a+b") as f:
        deadline = time.monotonic() + timeout
        held = _try_lock(f)
        while not held and time.monotonic() < deadline:
            time.sleep(POLL_S)
            held = _try_lock(f)
        try:
            yield held  # closing the file frees it, on Windows only some time later
        finally:
            if held and sys.platform == "win32":
                import msvcrt

                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def _try_lock(f: Any) -> bool:
    try:
        if sys.platform == "win32":
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def beside(path: Path, tag: str) -> Path:
    """``Ninja Game.app`` -> ``Ninja Game.update-old.app``: still an app that starts."""
    return path.with_name(f"{path.stem}.update-{tag}{path.suffix}")


def remove(path: Path) -> None:
    def attempt() -> None:
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)

    _retry(attempt, IN_USE_TIMEOUT_S)


def _retry(action: Callable[[], None], timeout: float) -> None:
    """Windows refuses to rename or delete what another process has open; that passes."""
    deadline = time.monotonic() + (timeout if sys.platform == "win32" else 0.0)
    while True:
        try:
            return action()
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(POLL_S)


# --- The swap ---


def _copy_file(src: str, dst: str) -> str:
    try:
        with open(src, "rb") as fin, open(dst, "wb") as fout:
            shutil.copyfileobj(fin, fout, 1 << 20)
            fout.flush()
            os.fsync(fout.fileno())  # on the disk before the rename is: a power cut must not leave empty files
        shutil.copystat(src, dst)
    except OSError as e:
        raise os_error(e) from e  # copytree would collect an OSError and go on with the next file
    return dst


class Swap:
    """Replaces each installed path with its new one, and can take that back."""

    def __init__(self, entries: List[Tuple[Path, Path]]) -> None:
        self.entries = entries  # (unpacked new version, installed path)
        self._renamed: List[Tuple[Path, Path]] = []

    def prepare(self) -> None:
        """Copy the new version next to the installed one (same disk, so renaming does the rest)."""
        self.clean()
        for src, dst in self.entries:
            if not src.exists() or not dst.exists():
                raise UpdateError("failed", f"missing: {src if dst.exists() else dst}")
            if not os.access(dst, os.W_OK):
                raise UpdateError("permission", f"no write access: {dst}")
            new = beside(dst, "new")
            if src.is_dir():
                shutil.copytree(src, new, symlinks=True, copy_function=_copy_file)
            else:
                _copy_file(str(src), str(new))
            if sys.platform == "darwin" and new.suffix == ".app":
                check = subprocess.run(
                    ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(new)], capture_output=True, text=True
                )
                if check.returncode != 0:
                    raise UpdateError("damaged", check.stderr.strip())

    def run(self) -> None:
        # The program file goes first and comes last: if the power fails in
        # between, there is no program that starts with half of its files.
        for _, dst in self.entries:
            self._rename(dst, beside(dst, "old"))
        for _, dst in reversed(self.entries):
            self._rename(beside(dst, "new"), dst)

    def undo(self) -> None:
        while self._renamed:
            src, dst = self._renamed[-1]
            _retry(lambda: os.rename(dst, src), IN_USE_TIMEOUT_S)
            self._renamed.pop()

    def clean(self) -> None:
        for _, dst in self.entries:
            for tag in ("new", "old"):
                remove(beside(dst, tag))

    def _rename(self, src: Path, dst: Path) -> None:
        _retry(lambda: os.rename(src, dst), IN_USE_TIMEOUT_S)
        self._renamed.append((src, dst))


# --- Processes ---


def _parent_watch(pid: int) -> Callable[[], bool]:
    """A function that tells whether the game that started this helper still runs."""
    if sys.platform == "win32":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        handle = kernel32.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE; keeps the pid from being reused
        if not handle:
            return lambda: False
        return lambda: kernel32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT
    return lambda: os.getppid() == pid


def child_env() -> Dict[str, str]:
    """For starting another copy of the app: PyInstaller must not take it for a part of this one."""
    return {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}


def launch(path: Path) -> subprocess.Popen:
    """Start the installed app; the returned process ends when the app does."""
    if path.suffix == ".app":
        # As from the Finder, so macOS asks for and remembers permissions for the
        # app itself, not for this helper. It does not pass the environment on.
        command = ["/usr/bin/open", "-n", "-W"]
        for name, value in os.environ.items():
            if name.startswith(("NINJA_", "SDL_")):
                command += ["--env", f"{name}={value}"]
        command.append(str(path))
    else:
        command = [str(path)]
    return subprocess.Popen(
        command,
        cwd=path.parent if path.suffix != ".app" else None,
        env=child_env(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


# --- The helper ---


def _started(work: Path) -> Optional[Dict[str, Any]]:
    data = read_json(work / STARTED)
    return data if data is not None and data.get("version") == VERSION else None


def awaiting_first_frame(user_root: Path) -> bool:
    """Whether this start of the game is the one an update helper watches."""
    return (user_root / WORK_DIR / GO).exists() and not (user_root / WORK_DIR / STARTED).exists()


def _apply(work: Path, job: Dict[str, Any], log: Callable[[str], None]) -> int:
    if job.get("protocol") != PROTOCOL:
        raise UpdateError("failed", f"unknown protocol: {job.get('protocol')}")
    if job["version"] != VERSION:
        # The next start would offer the same update again, forever
        raise UpdateError("damaged", f"expected version {job['version']}, this is {VERSION}")
    swap = Swap([(Path(src), Path(dst)) for src, dst in job["entries"]])
    app = Path(job["launch"])
    game_runs = _parent_watch(int(job["pid"]))
    try:
        swap.prepare()
    except (OSError, shutil.Error, UpdateError):
        with contextlib.suppress(OSError):
            swap.clean()
        raise
    log(f"copied {VERSION} next to {app}")
    write_json(work / STATUS, {"state": "ready", "version": VERSION})

    gone = None
    while game_runs():
        if gone is None and (work / GO).exists():
            gone = time.monotonic() + QUIT_TIMEOUT_S
        if gone is not None and time.monotonic() > gone:
            log("the game did not quit; nothing was changed")
            swap.clean()
            return 1
        time.sleep(POLL_S)
    if not (work / GO).exists():
        log("the game was closed before the update; nothing was changed")
        swap.clean()
        return 1

    error: Optional[UpdateError] = None
    try:
        swap.run()
        log("swapped, starting the new version")
        with contextlib.suppress(OSError):
            (work / STARTED).unlink()
        process = launch(app)
        while (started := _started(work)) is None and process.poll() is None:
            time.sleep(POLL_S)
        started = started or _started(work)
        if started is None:
            error = UpdateError("start", f"the new version ended (exit {process.poll()}) before its first frame")
        elif app.suffix == ".app":
            process.terminate()  # only `open -W`, which waits for the game
    except OSError as e:
        error = os_error(e)
        if error.code == "permission" and sys.platform == "win32":
            error.code = "in_use"
    if error is None:
        log(f"{VERSION} runs (pid {(started or {}).get('pid')})")
        swap.clean()
        return 0

    log(f"{error.code}: {error.detail}; putting the old version back")
    swap.undo()
    write_json(work / RESULT, {"error": error.code, "version": VERSION})
    with contextlib.suppress(OSError):
        swap.clean()
    launch(app)
    return 1


def main(job_path: str) -> int:
    work = Path(job_path).resolve().parent
    user_root = work.parent
    (user_root / "logs").mkdir(exist_ok=True)
    with open(user_root / "logs" / "update.log", "a", encoding="utf-8") as log_file:

        def log(text: str) -> None:
            log_file.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
            log_file.flush()

        with lock(user_root, timeout=5.0) as held:
            try:
                if not held:
                    raise UpdateError("busy", "another update is running")
                job = read_json(work / JOB)
                if job is None:
                    raise UpdateError("failed", f"no job in {work}")
                return _apply(work, job, log)
            except Exception as e:
                error = e if isinstance(e, UpdateError) else os_error(e) if isinstance(e, OSError) else None
                code = error.code if error else "failed"
                log(f"failed: {code}: {e!r}")
                write_json(work / STATUS, {"state": "failed", "error": code, "detail": str(e)})
                return 1
