"""A multiplayer player's weapon (Loadout).

In multiplayer every player brings the weapon they equipped in single
player, if they own it: unlocked weapons carry over, nobody gets one for
free. Several players share one game on the server, so the weapon and its
ammo live on the player (``player.loadout``) instead of in the saved game's
CollectableManager. The weapons (scripts/weapons/) read it through
``inventory(player)``.

Ammo is the per-player multiplayer pool (``player.mp_ammo``: start ammo plus
pickups, never saved); thrown stars draw from it too.
"""

from __future__ import annotations

# Weapon display name -> CollectableManager ownership attribute
WEAPON_ATTRS = {
    "Gun": "gun",
    "Rifle": "rifle",
    "Ninja Stars": "ninja_stars",
    "Sword": "sword",
    "Grapple Hook": "grapple_hook",
}

# Passive gear display name -> CollectableManager ownership attribute
GEAR_ATTRS = {
    "Shield": "shield",
    "Moon Boots": "moon_boots",
    "Coin Magnet": "coin_magnet",
    "Lucky Charm": "lucky_charm",
    "Super Star": "super_star",
}


def owned_weapon(cm, name: str) -> str:
    """`name` if the inventory `cm` owns that weapon, else "Default" (none)."""
    attr = WEAPON_ATTRS.get(name)
    if attr is None or getattr(cm, attr, 0) <= 0:
        return "Default"
    return name


def brought_weapon(cm) -> str:
    """The weapon this player brings into multiplayer: the one equipped in
    single player (settings.selected_weapon), if `cm` (their saved game) owns it."""
    from scripts.collectableManager import CollectableManager
    from scripts.settings import settings

    try:
        name = CollectableManager.WEAPONS[settings.selected_weapon]
    except (IndexError, TypeError):
        return "Default"
    return owned_weapon(cm, name)


def owned_gear(cm, name: str) -> str:
    """`name` if the inventory `cm` owns that passive gear, else "None"."""
    attr = GEAR_ATTRS.get(name)
    if attr is None or getattr(cm, attr, 0) <= 0:
        return "None"
    return name


def brought_gear(cm) -> str:
    """The passive gear this player brings into multiplayer: the one equipped
    in single player (settings.selected_gear), if `cm` owns it."""
    from scripts.collectableManager import CollectableManager
    from scripts.settings import settings

    try:
        name = CollectableManager.GEAR[settings.selected_gear]
    except (IndexError, TypeError):
        return "None"
    return owned_gear(cm, name)


def owned_skin(cm, skin_index: int) -> int:
    """`skin_index` if valid and owned in `cm` (or free default), else 0."""
    from scripts.collectableManager import SKIN_DEFS

    if not isinstance(skin_index, int) or isinstance(skin_index, bool):
        return 0
    if skin_index <= 0 or skin_index >= len(SKIN_DEFS):
        return 0
    attr = SKIN_DEFS[skin_index].attr
    if not attr or getattr(cm, attr, 0) > 0:
        return skin_index
    return 0


def brought_skin(cm) -> int:
    """The skin index this player brings into multiplayer: the one equipped
    in single player (settings.selected_skin), if owned in `cm`."""
    from scripts.settings import settings

    return owned_skin(cm, getattr(settings, "selected_skin", 0))


class Loadout:
    """One multiplayer player's weapon & passive gear, shaped like the
    CollectableManager fields the weapons and Player read."""

    def __init__(self, player, weapon: str = "Default", gear: str = "None") -> None:
        self.player = player
        self.weapon = weapon if weapon in WEAPON_ATTRS else "Default"
        self.gear = gear if gear in GEAR_ATTRS else "None"

    def _owns(self, name: str) -> int:
        return 1 if self.weapon == name else 0

    def _owns_gear(self, name: str) -> int:
        return 1 if self.gear == name else 0

    @property
    def gun(self) -> int:
        return self._owns("Gun")

    @property
    def rifle(self) -> int:
        return self._owns("Rifle")

    @property
    def sword(self) -> int:
        return self._owns("Sword")

    @property
    def grapple_hook(self) -> int:
        return self._owns("Grapple Hook")

    @property
    def ammo(self) -> int:
        return getattr(self.player, "mp_ammo", 0)

    @ammo.setter
    def ammo(self, value: int) -> None:
        self.player.mp_ammo = value

    @property
    def ninja_stars(self) -> int:
        return self.ammo if self.weapon == "Ninja Stars" else 0

    @ninja_stars.setter
    def ninja_stars(self, value: int) -> None:
        if self.weapon == "Ninja Stars":
            self.ammo = value

    @property
    def shield(self) -> int:
        return getattr(self.player, "mp_shield", 0) if self.gear == "Shield" else 0

    @shield.setter
    def shield(self, value: int) -> None:
        if self.gear == "Shield":
            self.player.mp_shield = max(0, int(value))

    @property
    def moon_boots(self) -> int:
        return self._owns_gear("Moon Boots")

    @property
    def coin_magnet(self) -> int:
        return self._owns_gear("Coin Magnet")

    @property
    def lucky_charm(self) -> int:
        return self._owns_gear("Lucky Charm")


__all__ = [
    "Loadout",
    "WEAPON_ATTRS",
    "GEAR_ATTRS",
    "brought_weapon",
    "owned_weapon",
    "brought_gear",
    "owned_gear",
    "brought_skin",
    "owned_skin",
]
