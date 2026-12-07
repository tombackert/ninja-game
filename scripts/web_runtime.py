"""Web (Emscripten / pygbag) runtime bridge and community links.

Kept free of pygame imports so it can run before pygame or Settings initialize
(e.g. to restore browser ``localStorage`` saves into Emscripten's MEMFS).
"""

from __future__ import annotations

import os
import sys
import webbrowser
from typing import Optional

GITHUB_URL = "https://github.com/tombackert/ninja-game"
RELEASES_URL = "https://github.com/tombackert/ninja-game/releases/latest"
DISCUSSIONS_URL = "https://github.com/tombackert/ninja-game/discussions"
# Public itch.io game page (can be overridden via packaging/build_web.py --itch-url)
ITCH_URL = "https://tombackert.itch.io/ninja-game"

STORAGE_PREFIX = "ninja_game_v1:"
PERSISTED_FILES = (
    "data/settings.json",
    "data/best_times.json",
    "data/collectables.json",
)

# Audible first-launch defaults in the browser when no saved settings exist yet.
WEB_DEFAULT_MUSIC_VOLUME = 0.5
WEB_DEFAULT_SOUND_VOLUME = 0.7


def is_web() -> bool:
    """Return True when running inside Emscripten / pygbag in a browser."""
    return sys.platform == "emscripten"


def _browser_window():
    if not is_web():
        return None
    try:
        import platform

        return getattr(platform, "window", None)
    except Exception:
        return None


def is_page_hidden() -> bool:
    """Return True when the browser tab is hidden/backgrounded (web only)."""
    win = _browser_window()
    if win is None:
        return False
    try:
        return bool(getattr(win.document, "hidden", False))
    except Exception:
        return False


def feedback_url() -> str:
    """Best available URL for player reviews & feedback."""
    if ITCH_URL:
        return ITCH_URL
    win = _browser_window()
    if win is not None:
        try:
            ref = str(getattr(win.document, "referrer", "") or "")
            if ".itch.io/" in ref:
                return ref.split("#", 1)[0].split("?", 1)[0]
        except Exception:
            pass
    return DISCUSSIONS_URL


def desktop_download_url() -> str:
    """URL for the free Desktop Edition (Windows/macOS/Linux with UDP multiplayer)."""
    return RELEASES_URL


def open_url(url: str) -> bool:
    """Open ``url`` in a new browser tab (web) or system browser (desktop)."""
    if not url:
        return False
    win = _browser_window()
    if win is not None:
        try:
            win.open(url, "_blank", "noopener,noreferrer")
            return True
        except Exception:
            return False
    try:
        return bool(webbrowser.open_new_tab(url))
    except Exception:
        return False


def _storage_key(path: str) -> str:
    norm = path.replace("\\", "/").lstrip("./")
    return f"{STORAGE_PREFIX}{norm}"


def _local_storage():
    win = _browser_window()
    if win is None:
        return None
    try:
        return getattr(win, "localStorage", None)
    except Exception:
        return None


def restore_web_storage(paths: tuple[str, ...] = PERSISTED_FILES) -> int:
    """Copy persisted JSON files from browser ``localStorage`` into MEMFS.

    Call once at web startup before ``scripts.settings`` loads. Safe no-op on
    desktop or in sandboxed/private iframes where ``localStorage`` is blocked.
    """
    storage = _local_storage()
    if storage is None:
        return 0
    restored = 0
    for path in paths:
        try:
            raw: Optional[str] = storage.getItem(_storage_key(path))
            if raw is None or raw == "":
                continue
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(str(raw))
            restored += 1
        except Exception:
            continue
    return restored


def sync_web_file(path: str, content: str) -> bool:
    """Mirror a saved JSON file into browser ``localStorage`` on web builds."""
    storage = _local_storage()
    if storage is None:
        return False
    try:
        storage.setItem(_storage_key(path), content)
        return True
    except Exception:
        return False


__all__ = [
    "DISCUSSIONS_URL",
    "GITHUB_URL",
    "ITCH_URL",
    "PERSISTED_FILES",
    "RELEASES_URL",
    "STORAGE_PREFIX",
    "WEB_DEFAULT_MUSIC_VOLUME",
    "WEB_DEFAULT_SOUND_VOLUME",
    "desktop_download_url",
    "feedback_url",
    "is_page_hidden",
    "is_web",
    "open_url",
    "restore_web_storage",
    "sync_web_file",
]
