"""What a multiplayer player brings from their single-player save (Armory).

Multiplayer plays like the campaign: everybody starts bare-handed and finds
weapons and gear in the Mystery Item Blocks (scripts/item_blocks.py). What
can drop for a player comes from *their own* save, as in the campaign: the
items they unlocked (with their upgrade levels) and their Armory focus
(3x drop weight). Players do not need the same unlocks: every player opens
every block for themselves and rolls from their own pool.

The client sends its Armory once with the connect request (``armory`` in
the payload, ``Armory.to_payload``); the server validates it
(``Armory.from_payload``) and keeps it on the player (``player.armory``,
None in single player). The Lucky Charm is the one item a player wears from
the start: focused and owned, it gives +1 life on every round start.
"""

from __future__ import annotations

from typing import Any, Dict

# Items an Armory can hold (CollectableManager.WEAPONS / GEAR without the empty slot)
ARMORY_WEAPONS = ("Gun", "Rifle", "Ninja Stars", "Sword", "Grapple Hook")
ARMORY_GEAR = ("Shield", "Moon Boots", "Coin Magnet", "Lucky Charm", "Super Star")
MAX_LEVEL = 3


class Armory:
    """A player's unlocked items with their upgrade levels, and their focus."""

    __slots__ = ("levels", "focus_weapon", "focus_gear")

    def __init__(
        self,
        levels: Dict[str, int] | None = None,
        focus_weapon: str = "Default",
        focus_gear: str = "None",
    ) -> None:
        self.levels: Dict[str, int] = {}
        for name, lv in (levels or {}).items():
            if name in ARMORY_WEAPONS or name in ARMORY_GEAR:
                if isinstance(lv, int) and not isinstance(lv, bool) and lv > 0:
                    self.levels[name] = min(MAX_LEVEL, lv)
        self.focus_weapon = focus_weapon if focus_weapon in ARMORY_WEAPONS else "Default"
        self.focus_gear = focus_gear if focus_gear in ARMORY_GEAR else "None"

    def owns(self, name: str) -> bool:
        return name in self.levels

    def level(self, name: str) -> int:
        """Upgrade tier (1..3) of an owned item; 1 for anything else (the base item)."""
        return self.levels.get(name, 1)

    @property
    def lucky_charm(self) -> bool:
        """Wears the Lucky Charm: focused and owned."""
        return self.focus_gear == "Lucky Charm" and self.owns("Lucky Charm")

    def to_payload(self) -> Dict[str, Any]:
        return {"levels": dict(self.levels), "weapon": self.focus_weapon, "gear": self.focus_gear}

    @classmethod
    def from_payload(cls, raw: Any) -> "Armory":
        """An Armory from an untrusted connect payload (anything invalid is dropped)."""
        if not isinstance(raw, dict):
            return cls()
        levels = raw.get("levels")
        weapon = raw.get("weapon")
        gear = raw.get("gear")
        return cls(
            levels if isinstance(levels, dict) else None,
            weapon if isinstance(weapon, str) else "Default",
            gear if isinstance(gear, str) else "None",
        )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"Armory({self.levels}, focus={self.focus_weapon}/{self.focus_gear})"


def brought_armory(cm) -> Armory:
    """The Armory this player brings into multiplayer: the items `cm` (their
    saved game) owns with their upgrade levels, and the focus selected in
    single player (settings.selected_weapon / selected_gear)."""
    from scripts.collectableManager import CollectableManager
    from scripts.settings import settings

    levels: Dict[str, int] = {}
    for name in ARMORY_WEAPONS + ARMORY_GEAR:
        try:
            owned = cm.get_amount(name) > 0
        except Exception:
            owned = False
        if not owned:
            continue
        try:
            lv = int(cm.get_level(name) or 1)
        except Exception:
            lv = 1
        levels[name] = max(1, lv)
    try:
        weapon = CollectableManager.WEAPONS[settings.selected_weapon]
    except (IndexError, TypeError):
        weapon = "Default"
    try:
        gear = CollectableManager.GEAR[settings.selected_gear]
    except (IndexError, TypeError):
        gear = "None"
    return Armory(levels, weapon, gear)


def owned_skin(cm, skin_index: int) -> int:
    """`skin_index` if valid and owned in `cm` (or free default), else 0."""
    from scripts.collectableManager import SKIN_DEFS, dev_unlock_skins

    if not isinstance(skin_index, int) or isinstance(skin_index, bool):
        return 0
    if skin_index <= 0 or skin_index >= len(SKIN_DEFS):
        return 0
    skin = SKIN_DEFS[skin_index]
    if not skin.attr or getattr(cm, skin.attr, 0) > 0 or (skin.won and dev_unlock_skins()):
        return skin_index
    return 0


def brought_skin(cm) -> int:
    """The skin index this player brings into multiplayer: the one equipped
    in single player (settings.selected_skin), if owned in `cm`."""
    from scripts.settings import settings

    return owned_skin(cm, getattr(settings, "selected_skin", 0))


__all__ = [
    "ARMORY_GEAR",
    "ARMORY_WEAPONS",
    "Armory",
    "brought_armory",
    "brought_skin",
    "owned_skin",
]
