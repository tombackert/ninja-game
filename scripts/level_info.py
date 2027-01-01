"""Level names, chapters, medal target times and preview thumbnails for the menus.

Levels keep their numeric ids everywhere (map files, saves, replays, best
times); this module only gives them the names of the campaign
(docs/campaign.md), read from data/levels.json, and their order: the
campaign is played in the order that file lists them, so a map added later
(a new id) can go anywhere. A level that is not listed there, e.g. a new
map, is shown as "Level <id>" and comes after the campaign.

Thumbnails are rendered by tools/thumbnails.py into data/thumbnails/levels/.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

LEVELS_FILE = "data/levels.json"
THUMBNAIL_DIR = "data/thumbnails/levels"


@dataclass(frozen=True)
class LevelInfo:
    id: int
    name: str
    setting: str = ""
    chapter: int = 0  # 1-based; 0 = not in the campaign
    chapter_name: str = ""
    gold_ms: int = 0
    silver_ms: int = 0
    bronze_ms: int = 0
    solo: bool = False  # single player only (a boss fight)


@dataclass(frozen=True)
class ChapterInfo:
    number: int  # 1-based (0 = Extra / unlisted)
    name: str
    level_ids: Tuple[int, ...]


_cache: Optional[Dict[int, LevelInfo]] = None
_chapters_cache: Optional[List[ChapterInfo]] = None


def _load() -> Dict[int, LevelInfo]:
    global _cache, _chapters_cache
    if _cache is None:
        try:
            with open(LEVELS_FILE, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return {}  # not kept: the next one to ask may find it
        _cache = {}
        _chapters_cache = []
        for number, chapter in enumerate(data.get("chapters", []), start=1):
            ch_ids: List[int] = []
            ch_name = chapter.get("name", "")
            for lvl in chapter.get("levels", []):
                lid = int(lvl["id"])
                ch_ids.append(lid)
                targets = list(lvl.get("targets") or ())
                gold_ms = int(round(targets[0] * 1000)) if len(targets) >= 1 else 0
                silver_ms = int(round(targets[1] * 1000)) if len(targets) >= 2 else 0
                bronze_ms = int(round(targets[2] * 1000)) if len(targets) >= 3 else 0
                _cache[lid] = LevelInfo(
                    id=lid,
                    name=lvl["name"],
                    setting=lvl.get("setting", ""),
                    chapter=number,
                    chapter_name=ch_name,
                    gold_ms=gold_ms,
                    silver_ms=silver_ms,
                    bronze_ms=bronze_ms,
                    solo=bool(lvl.get("solo")),
                )
            _chapters_cache.append(ChapterInfo(number=number, name=ch_name, level_ids=tuple(ch_ids)))
    return _cache


def chapters() -> List[ChapterInfo]:
    """Ordered list of campaign chapters and their level IDs."""
    _load()
    return list(_chapters_cache or ())


def level_info(level) -> LevelInfo:
    """The campaign entry of `level`, or a "Level <id>" stand-in."""
    try:
        key = int(level)
    except (TypeError, ValueError):  # a named map (e.g. "calibration")
        return LevelInfo(id=-1, name=str(level))
    return _load().get(key) or LevelInfo(id=key, name=f"Level {key}")


def level_name(level) -> str:
    return level_info(level).name


def chapter_of(level) -> int:
    return level_info(level).chapter


def campaign_order() -> List[int]:
    """The ids of the campaign's levels in the order they are played: as
    data/levels.json lists them, which need not be by id (a map added later
    can sit anywhere)."""
    return list(_load())


def level_number(level) -> int:
    """The place of `level` in its chapter, from 1; 0 outside the campaign."""
    info = level_info(level)
    if not info.chapter:
        return 0
    in_chapter = [i.id for i in _load().values() if i.chapter == info.chapter]
    return in_chapter.index(info.id) + 1


def ends_chapter(level) -> bool:
    """Whether `level` is the last one of its chapter."""
    info = level_info(level)
    return bool(info.chapter) and chapters()[info.chapter - 1].level_ids[-1] == info.id


def medal_for_time(level, time_ms: int | float | None) -> Optional[str]:
    """Return 'gold', 'silver', 'bronze', or None for a recorded best time."""
    if time_ms is None:
        return None
    info = level_info(level)
    if info.gold_ms <= 0:
        return None
    t = int(time_ms)
    if t <= info.gold_ms:
        return "gold"
    if info.silver_ms > 0 and t <= info.silver_ms:
        return "silver"
    if info.bronze_ms > 0 and t <= info.bronze_ms:
        return "bronze"
    return None


def next_medal_target(level, time_ms: int | float | None) -> Optional[Tuple[str, int]]:
    """Next unachieved medal tier and its target time in ms, or None if gold is reached."""
    info = level_info(level)
    if info.gold_ms <= 0:
        return None
    tier = medal_for_time(level, time_ms)
    if tier == "gold":
        return None
    if tier == "silver":
        return ("gold", info.gold_ms)
    if tier == "bronze":
        return ("silver", info.silver_ms)
    return ("bronze", info.bronze_ms)


def thumbnail_path(level) -> Optional[str]:
    """The preview image of `level`, or None if none has been rendered."""
    path = os.path.join(THUMBNAIL_DIR, f"{level}.png")
    return path if os.path.exists(path) else None


def reload() -> None:
    """Forget the cached names (tests, or after editing data/levels.json)."""
    global _cache, _chapters_cache
    _cache = None
    _chapters_cache = None


__all__ = [
    "LevelInfo",
    "ChapterInfo",
    "chapters",
    "chapter_of",
    "level_info",
    "level_name",
    "level_number",
    "campaign_order",
    "medal_for_time",
    "next_medal_target",
    "thumbnail_path",
    "reload",
    "LEVELS_FILE",
    "THUMBNAIL_DIR",
]
