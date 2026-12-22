"""Crash-safe JSON files for the player's data (coins, settings, best times).

``write`` replaces a file in one step, so a crash or a full disk while saving
leaves the old file instead of an empty or cut-off one, and keeps the same
content as ``<file>.bak``. ``read`` returns the saved object; a file it cannot
read is moved to ``<file>.damaged`` (never overwritten by the next save) and
the last good copy takes its place. A missing file means a new player, even
if a copy exists: deleting a file resets it.
"""

from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, Optional

from scripts import web_runtime
from scripts.logger import get_logger

log = get_logger("save")

BACKUP_SUFFIX = ".bak"
DAMAGED_SUFFIX = ".damaged"
MAX_DAMAGED = 5  # damaged files kept per save file; the last one is replaced after that


def read(path: str) -> Optional[Dict[str, Any]]:
    """The JSON object saved in ``path``; None if there is none (missing, or damaged without a copy)."""
    if not os.path.exists(path):
        return None
    data = _parse(path)
    if data is not None:
        return data
    _set_aside(path)
    data = _parse(path + BACKUP_SUFFIX)
    log.warn(f"{path} is damaged:", "restored the last good copy" if data is not None else "starting with defaults")
    if data is not None:
        write(path, data)
    return data


def write(path: str, data: Dict[str, Any], *, sort_keys: bool = False) -> bool:
    """Save ``data`` in one step, with a copy; False (and the old file kept) if that fails."""
    payload = json.dumps(data, indent=4, sort_keys=sort_keys)
    try:
        _replace(path, payload, sync=True)
    except OSError as e:
        log.error(f"Could not save {path}:", e)
        return False
    try:
        _replace(path + BACKUP_SUFFIX, payload, sync=False)
    except OSError as e:
        log.warn(f"Could not write the copy of {path}:", e)
    web_runtime.sync_web_file(path, payload)
    return True


def number(value: Any, default: int = 0) -> int:
    """A saved whole number >= 0, or ``default`` for anything else."""
    if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        return default
    return int(value)


def _parse(path: str) -> Optional[Dict[str, Any]]:
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, RecursionError):  # ValueError: not JSON, or not UTF-8
        return None
    return data if isinstance(data, dict) else None


def _replace(path: str, payload: str, sync: bool) -> None:
    path = os.path.realpath(path)  # a linked file stays a link
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(payload)
        f.flush()
        if sync:
            # On the disk before the rename is, or a power cut could leave an empty file
            os.fsync(f.fileno())
    os.replace(tmp, path)


def _set_aside(path: str) -> None:
    """Move a damaged file out of the way of the next save."""
    names = [path + DAMAGED_SUFFIX] + [f"{path}{DAMAGED_SUFFIX}{n}" for n in range(2, MAX_DAMAGED + 1)]
    target = next((name for name in names if not os.path.exists(name)), names[-1])
    try:
        os.replace(path, target)
    except OSError as e:
        log.error(f"Could not keep the damaged {path}:", e)
        return
    try:
        # In the browser only localStorage outlives the page
        with open(target, "r", encoding="utf-8", errors="replace") as f:
            web_runtime.sync_web_file(target, f.read())
    except OSError:
        pass


__all__ = ["read", "write", "number", "BACKUP_SUFFIX", "DAMAGED_SUFFIX"]
