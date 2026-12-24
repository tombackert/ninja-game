#!/usr/bin/env python3
"""End-to-end test of the crash reports (scripts/crash_report.py) with a real build.

    pyinstaller packaging/ninja-game.spec --noconfirm
    python tools/crash_e2e.py            # the desktop app in dist/
    python tools/crash_e2e.py --source   # the same start from source

Crashes the app twice in a scratch user folder, once with a Python exception
and once below Python (a segmentation fault), starts it again, and checks that
each crash left a readable report without the name of the user. Runs headless;
the desktop build runs it on Windows and macOS.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
MAC = sys.platform == "darwin"
APP = ROOT / "dist" / ("Ninja Game.app/Contents/MacOS/Ninja Game" if MAC else "Ninja Game/Ninja Game")
TIMEOUT_S = 90.0


def start(command: list[str], user: Path, crash: str, seconds: float) -> str:
    """Run the app until it crashes or `seconds` have passed; its smoke test result."""
    result = user / "result.txt"
    result.unlink(missing_ok=True)
    env = {
        **os.environ,
        "SDL_VIDEODRIVER": "dummy",
        "SDL_AUDIODRIVER": "dummy",
        "NINJA_GAME_USER_DIR": str(user),
        # (the smoke test also keeps the error dialog of a windowed build away)
        "NINJA_GAME_SMOKE_SECONDS": str(seconds),
        "NINJA_GAME_SMOKE_RESULT": str(result),
        "NINJA_GAME_TEST_CRASH": crash,
    }
    try:
        subprocess.run(command, env=env, timeout=TIMEOUT_S, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        print(f"  still running after {TIMEOUT_S:.0f} s, ended")
    return result.read_text() if result.exists() else ""


def check(ok: bool, what: str) -> bool:
    print(f"  {'ok  ' if ok else 'FAIL'} {what}")
    return ok


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("app", nargs="?", default=str(APP), help="the app's program (default: the build in dist/)")
    ap.add_argument("--source", action="store_true", help="test the source instead of a build")
    args = ap.parse_args()
    command = [sys.executable, str(ROOT / "packaging" / "desktop_main.py")] if args.source else [args.app]
    good = True
    with tempfile.TemporaryDirectory(prefix="ninja-crash-") as tmp:
        user = Path(tmp)
        crashes = user / "logs" / "crashes"

        def reports() -> list[Path]:
            return sorted(crashes.glob("crash-*.txt"), key=lambda path: path.stat().st_mtime)

        print("A Python exception")
        result = start(command, user, "python", 60)
        good &= check("crash test" in result, "the app crashed")
        good &= check(len(reports()) == 1, "and left one report")

        print("A crash below Python")
        result = start(command, user, "native", 60)
        good &= check(result == "", "the app was gone at once")
        good &= check(len(reports()) == 1 and len(list(crashes.glob("running-*.txt"))) == 1, "and left its trace")

        print("The next start")
        result = start(command, user, "", 5)
        good &= check(result == "ok\n", "the game runs")
        good &= check(len(reports()) == 2, "and has a report of each crash")
        for path, what in zip(reports(), ("RuntimeError: crash test", "atal")):
            text = path.read_text(encoding="utf-8")
            good &= check(all(part in text for part in ("Ninja Game ", "MenuState", what)), f"{path.name} is complete")
            good &= check(str(Path.home()) not in text, "and does not name the user")
            print("\n".join(f"    | {line}" for line in text.splitlines()))
    print("PASS" if good else "FAIL")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
