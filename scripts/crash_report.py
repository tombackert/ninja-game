"""Crash reports: what is left of a crash, and the offer to report it.

A crash leaves a text file in ``logs/crashes/`` next to the player's saves:
version, system, the last screens and levels, and where in the code it
happened. The last ``KEEP`` are kept. The next title menu offers the newest one
(scripts/crash_card.py): "Report" opens a filled-in GitHub issue in the
browser, which the player reads and sends there. The game itself sends nothing.

``watch`` surrounds a whole run (app.py, server.py) and catches both kinds:

- An exception that ends the run is written down at once.
- A crash below Python (in SDL, a graphics driver) ends the process on the
  spot. For that the run keeps a file ``running-*.txt`` open, into which
  ``faulthandler`` writes with its last breath; the next start turns it into a
  report. A run that ends in any other way leaves no report.

In the browser a crash only stops the picture: the page then shows a button to
reload, and the report waits in ``localStorage`` (web_runtime.CRASH_FILE).

The player's home folder, and with it the user name, is cut out of every
report. ``NINJA_GAME_TEST_CRASH=python`` or ``native`` crashes the game half a
second after its first frame, for tools/crash_e2e.py.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import faulthandler
import os
from pathlib import Path
import platform
import re
import sys
import time
import traceback
from typing import Any, Iterator, List, Optional, TextIO
from urllib.parse import quote_plus

import pygame

from scripts import web_runtime
from scripts.logger import get_logger
from scripts.version import VERSION

log = get_logger("crash")

DIR = os.path.dirname(web_runtime.CRASH_FILE)
KEEP = 10
PLACES = 8  # the last screens and levels a report names
DETAILS = (("mode", "_mode"), ("arena", "arena_id"))  # of a screen, and its attribute
STALE_S = 24 * 3600.0  # after that a running-*.txt belongs to a run that was killed

NEW, SEEN, RUNNING = "crash-", "seen-", "running-"  # how the files' names start
# How faulthandler begins, on macOS and Linux and on Windows
NATIVE = re.compile(r"^(?:Fatal Python error|Windows fatal exception)", re.M)
FRAME = re.compile(r'^\s+File "(.+)", line (\d+),? in (.+)$')

# Windows passes on addresses of up to 2083 characters
MAX_URL = 2000
MAX_LINE = 300


class _Run:
    """What is known about the run that is going on."""

    def __init__(self, edition: str) -> None:
        self.started = time.monotonic()
        self.header = f"Ninja Game {VERSION}, {edition}\n{_system()}\nStarted {time.strftime('%Y-%m-%d %H:%M:%S')}"
        self.places: List[str] = []
        self.screen: Any = None  # (state, level) of the last frame
        self.file: Optional[TextIO] = None
        self.path = ""
        self.test_crash = os.environ.get("NINJA_GAME_TEST_CRASH", "")
        self.frames = 0


_run: Optional[_Run] = None


@dataclass(frozen=True)
class Report:
    path: str
    text: str


@contextmanager
def watch(edition: str = "") -> Iterator[None]:
    """Surrounds a run of the game or the server; an exception goes on after it was written down."""
    global _run
    outer, faults = _run, faulthandler.is_enabled()
    run = _run = _Run(edition or _edition())
    _collect()
    _open(run)
    try:
        yield
    except Exception as exc:
        _record(run, exc)
        raise
    finally:
        _close(run, faults)
        _run = outer


def note(manager: Any) -> None:
    """Remember the screen and level the player is on (called every frame)."""
    run = _run
    if run is None:
        return
    state = manager.current
    game = getattr(state, "_game", None)
    screen = (getattr(state, "name", None), getattr(game, "level", None))
    if screen != run.screen:
        if run.screen is None:
            at(_renderer())
        run.screen = screen
        parts = [str(screen[0])]
        parts += [f"level {screen[1]}"] if screen[1] is not None else []
        parts += [f"{key} {getattr(state, name)}" for key, name in DETAILS if getattr(state, name, None) is not None]
        at(", ".join(parts))
    if run.test_crash:
        run.frames += 1
        if run.frames > 30:
            _crash_now(run.test_crash)


def at(place: str) -> None:
    """Add where the run is now, unless it was there already."""
    run = _run
    if run is None or (run.places and run.places[-1].partition("  ")[2] == place):
        return
    line = f"+{time.monotonic() - run.started:.0f} s  {place}"
    run.places = [*run.places[1 - PLACES :], line]
    _write(run, line + "\n")


def pending() -> Optional[Report]:
    """The newest crash that was not offered yet."""
    for path in reversed(_files(NEW)):
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            continue
        if text:
            return Report(path, text)
    return None


def dismiss() -> None:
    """The player has seen the offer: it does not come back for the crashes so far."""
    for path in _files(NEW):
        try:
            os.replace(path, os.path.join(DIR, SEEN + os.path.basename(path)))
        except OSError as exc:
            log.warn(f"could not put {path} aside:", exc)
    web_runtime.sync_web_file(web_runtime.CRASH_FILE, "")


def issue_url(text: str) -> str:
    """The address of a new GitHub issue with the report filled in.

    Long reports lose the calls furthest from the crash, so that every system
    can open the address; the file keeps them all.
    """
    lines = _condense(text)
    native = NATIVE.search(text) is not None
    frames = [i for i, line in enumerate(lines) if line.startswith("  ")]
    # The innermost call is the first one from faulthandler and the last one in a traceback
    drop = frames[:0:-1] if native else frames[:-1]
    title = _title(lines, native)
    while True:
        url = _url(title, "\n".join(line for line in lines if line))
        if len(url) <= MAX_URL:
            return url
        if drop:
            lines[drop.pop(0)] = ""
        else:  # no calls left: a very long message
            lines = [line[: len(line) * 2 // 3] for line in lines]
            title = title[: max(20, len(title) * 2 // 3)]


# --- What a report says ---


def _edition() -> str:
    if web_runtime.is_web():
        return "browser"
    return "desktop app" if getattr(sys, "frozen", False) else "from source"


def _system() -> str:
    versions = f"Python {platform.python_version()}, pygame-ce {pygame.version.ver}"
    versions += f", SDL {'.'.join(map(str, pygame.get_sdl_version()))}"
    if web_runtime.is_web():
        return f"{web_runtime.user_agent() or 'unknown browser'}\n{versions}"
    # (not platform.platform(): on Windows it asks a system service, which can take seconds)
    if sys.platform == "win32":
        v = sys.getwindowsversion()
        name = f"Windows {v.major}.{v.minor}.{v.build} {os.environ.get('PROCESSOR_ARCHITECTURE', '')}"
    elif sys.platform == "darwin":
        name = f"macOS {platform.mac_ver()[0]} {os.uname().machine}"
    else:
        name = f"{os.uname().sysname} {os.uname().release} {os.uname().machine}"
    return f"{name}\n{versions}"


def _renderer() -> str:
    from scripts import gpu_renderer
    from scripts.settings import settings

    if not gpu_renderer.active():
        return "software renderer"
    return f"GPU renderer, HD graphics {'on' if settings.hd_graphics else 'off'}"


def _clean(text: str) -> str:
    """``text`` without the player's home folder."""
    home = os.path.expanduser("~")
    if len(home) > 1:
        for spelling in (home, home.replace("\\", "\\\\"), home.replace("\\", "/")):
            text = text.replace(spelling, "~")
    return text


def _condense(text: str) -> List[str]:
    """The report's lines for an issue: each call on one short line, without the source code below it."""
    lines = []
    for line in text.splitlines():
        frame = FRAME.match(line)
        if frame:
            path = frame[1].replace("\\", "/")
            # The game's own files by their place in the game, others by their name
            start = path.rfind("scripts/")
            lines.append(f"  {path[start:] if start >= 0 else os.path.basename(path)}:{frame[2]} {frame[3]}")
        elif line and not line.startswith((" ", "Extension modules")):
            lines.append(line[:MAX_LINE])
    return lines


def _title(lines: List[str], native: bool) -> str:
    frames = [line for line in lines if line.startswith("  ")]
    if native:
        what = next((line for line in lines if NATIVE.match(line)), "")
    else:
        what = next((line for line in reversed(lines) if line and not line.startswith("  ")), "")
    where = frames[0 if native else -1].split()[0] if frames else ""
    return f"Crash: {what[:100]}" + (f" ({where})" if where else "")


def _url(title: str, report: str) -> str:
    body = f"What were you doing when it happened?\n\n\n---\n```text\n{report}\n```\n"
    query = f"title={quote_plus(title, safe='/:(),')}&body={quote_plus(body, safe='/:(),')}"
    return f"{web_runtime.GITHUB_URL}/issues/new?{query}"


# --- Files: trouble with them never stops the game ---


def _files(start: str) -> List[str]:
    """The files whose name starts like this, oldest first."""
    try:
        paths = [os.path.join(DIR, name) for name in os.listdir(DIR) if name.startswith(start)]
        return sorted(paths, key=os.path.getmtime)
    except OSError:
        return []


def _save(text: str, name: str) -> None:
    path = os.path.join(DIR, os.path.basename(web_runtime.CRASH_FILE) if web_runtime.is_web() else name)
    os.makedirs(DIR, exist_ok=True)
    with open(path, "w", encoding="utf-8", errors="replace") as f:
        f.write(text)
    web_runtime.sync_web_file(web_runtime.CRASH_FILE, text)
    log.error(f"The game crashed. Report: {os.path.abspath(path)}")
    try:
        for old in sorted(_files(NEW) + _files(SEEN), key=os.path.getmtime)[:-KEEP]:
            os.remove(old)
    except OSError as exc:
        log.warn("could not remove old crash reports:", exc)


def _name() -> str:
    return f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}.txt"


def _record(run: _Run, exc: Exception) -> None:
    try:
        from scripts.settings import settings

        trace = "".join(traceback.format_exception(exc))
        # (a level that crashes while it loads is not among the places yet)
        crashed = f"Crashed after {time.monotonic() - run.started:.0f} s, level {settings.selected_level} selected"
        _save(_clean("\n\n".join([f"{run.header}\n{crashed}", "\n".join(run.places), trace])), NEW + _name())
    except Exception as error:  # the crash itself is what matters
        log.error("could not write the crash report:", error)
    if web_runtime.is_web():
        web_runtime.show_crash_screen()


def _collect() -> None:
    """Turn what earlier runs left behind when they crashed below Python into reports."""
    for path in _files(RUNNING):
        try:
            text = Path(path).read_text(encoding="utf-8", errors="replace")
            dump = NATIVE.search(text)
            if dump:
                header, _, places = text[: dump.start()].partition("\n\n")
                trail = "\n".join(places.strip().splitlines()[-PLACES:])
                report = "\n\n".join([header, trail, text[dump.start() :]])
                _save(_clean(report), NEW + os.path.basename(path).removeprefix(RUNNING))
            elif time.time() - os.path.getmtime(path) < STALE_S:
                continue  # perhaps another window of the game
            os.remove(path)
        except OSError as exc:  # (Windows: still open in another window)
            log.debug(f"left {path}:", exc)


def _open(run: _Run) -> None:
    if web_runtime.is_web():
        return  # there is no process that could end
    try:
        os.makedirs(DIR, exist_ok=True)
        run.path = os.path.abspath(os.path.join(DIR, RUNNING + _name()))
        run.file = open(run.path, "w", encoding="utf-8", errors="replace")
        _write(run, run.header + "\n\n")
        faulthandler.enable(run.file, all_threads=False)
    except (OSError, RuntimeError, ValueError) as exc:
        log.warn("crashes below Python will not be reported:", exc)


def _write(run: _Run, text: str) -> None:
    if run.file is not None:
        try:
            run.file.write(text)
            run.file.flush()  # faulthandler writes past Python's buffer
        except (OSError, ValueError):
            pass


def _close(run: _Run, faults: bool) -> None:
    if run.file is None:
        return
    try:
        faulthandler.disable()
        if faults and sys.__stderr__ is not None:
            faulthandler.enable(sys.__stderr__)
        run.file.close()
        os.remove(run.path)
    except (OSError, RuntimeError, ValueError) as exc:
        log.warn(f"could not remove {run.path}:", exc)


def _crash_now(kind: str) -> None:
    if kind == "native":
        faulthandler._sigsegv()  # type: ignore[attr-defined]
    raise RuntimeError("crash test (NINJA_GAME_TEST_CRASH)")


__all__ = ["Report", "at", "dismiss", "issue_url", "note", "pending", "watch"]
