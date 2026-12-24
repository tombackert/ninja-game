"""Level listing with simple caching.

Provides list_levels() to return the available level IDs (ints) of the
data/maps directory in campaign order. Avoids repeated os.listdir() calls every
frame / menu open. Cache invalidates automatically if directory mtime
changes, or manually via invalidate_level_cache().
"""

from __future__ import annotations

import os
from typing import Any, Dict, List

MAPS_DIR = "data/maps"


_cache: Dict[str, Any] = {
    "levels": None,
    "mtime": None,
}


def _scan_levels() -> List[int]:
    try:
        entries = [f for f in os.listdir(MAPS_DIR) if f.endswith(".json")]
    except FileNotFoundError:
        return []
    levels = []
    for f in entries:
        name = f.rsplit(".", 1)[0]
        if name.isdigit():
            try:
                levels.append(int(name))
            except ValueError:
                pass
    from scripts.level_info import campaign_order

    present = set(levels)
    order = [lvl for lvl in campaign_order() if lvl in present]
    return order + sorted(present - set(order))


def list_levels() -> List[int]:
    """The level ids that have a map, in campaign order (data/levels.json,
    scripts/level_info.py), then the unlisted ones by id; cached by the
    directory's mtime."""
    try:
        mtime = os.path.getmtime(MAPS_DIR)
    except OSError:
        mtime = None
    # Refresh cache if empty or mtime changed
    if _cache["levels"] is None or _cache["mtime"] != mtime:
        _cache["levels"] = _scan_levels()
        _cache["mtime"] = mtime
    return list(_cache["levels"])  # type: ignore[arg-type]


def list_online_levels() -> List[int]:
    """list_levels() without the single-player ones: the server and its clients
    do not run boss fights (scripts/boss.py)."""
    from scripts.level_info import level_info

    return [lvl for lvl in list_levels() if not level_info(lvl).solo]


def invalidate_level_cache() -> None:
    """Force next list_levels() call to rescan directory."""
    _cache["levels"] = None
    _cache["mtime"] = None


__all__ = ["list_levels", "list_online_levels", "invalidate_level_cache", "MAPS_DIR"]
