"""Who joins the ninja for gold medals, and how far along that is.

All gold medals of a world win its companion, all of the campaign the golden
headband: the skins with `SkinDef.won` (scripts/collectableManager.py). A
companion walks ahead on the road; only who is fast enough catches up.

A gold medal is kept with the level's best time (`"gold": true` in
data/best_times.json), so it stays won when a level or its target times change.
A companion once won stays too, also when its world gets another level.
"""

from __future__ import annotations

from typing import Any, Dict, FrozenSet, List, Optional, Tuple

from scripts.collectableManager import EVERY_WORLD, SKIN_DEFS, CollectableManager, SkinDef
from scripts.level_info import chapters, level_info, medal_for_time

# Until v3.6.7 the clock started over at a checkpoint: a best time from before
# may be only the end of a run, and wins nothing until the level is run again
CLOCK_FIXED = "2026-12-24"


def is_gold(level, entry: Any) -> bool:
    """Whether what is saved for `level` (an entry of data/best_times.json) counts as gold."""
    if not isinstance(entry, dict):
        return False
    if entry.get("gold") is True:
        return True
    since = entry.get("timestamp")
    return isinstance(since, str) and since >= CLOCK_FIXED and medal_for_time(level, entry.get("time")) == "gold"


def golds(best_times: Optional[Dict[str, Any]] = None) -> FrozenSet[int]:
    """The campaign's levels whose gold medal counts (`best_times`: the saved ones by default)."""
    if best_times is None:
        from scripts.timer import read_best_times

        best_times = read_best_times()
    levels = (level for ch in chapters() for level in ch.level_ids)
    return frozenset(level for level in levels if is_gold(level, best_times.get(str(level))))


def levels_for(skin: SkinDef) -> Tuple[int, ...]:
    """The levels that ask for gold to win `skin`."""
    worlds = [ch for ch in chapters() if skin.won in (ch.name, EVERY_WORLD)]
    return tuple(level for ch in worlds for level in ch.level_ids if level_info(level).gold_ms > 0)


def ahead_in(world: str) -> Optional[SkinDef]:
    """Who walks ahead in `world`; in a world of the campaign without a companion of
    its own the golden headband, None outside the campaign."""
    if world not in {ch.name for ch in chapters()}:
        return None
    own = next((d for d in SKIN_DEFS if d.won == world), None)
    return own or next((d for d in SKIN_DEFS if d.won == EVERY_WORLD), None)


def progress(skin: SkinDef, won: FrozenSet[int]) -> Tuple[int, int]:
    """(gold medals won, gold medals needed) for `skin`."""
    levels = levels_for(skin)
    return sum(level in won for level in levels), len(levels)


def join(cm: CollectableManager, won: FrozenSet[int]) -> List[SkinDef]:
    """Give `cm` the companions that `won` (`golds`) catches up with; returns the new
    ones. The caller saves."""
    new = []
    for skin in SKIN_DEFS:
        if not skin.won or getattr(cm, skin.attr) > 0:
            continue
        levels = levels_for(skin)
        if levels and won.issuperset(levels):
            setattr(cm, skin.attr, 1)
            new.append(skin)
    return new
