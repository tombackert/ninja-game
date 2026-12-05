from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class FireResult:
    spawned: bool
    ammo_used: int = 0


class Weapon:
    """Base weapon interface.

    Subclasses override `can_fire` and `fire` to implement behavior.
    Stateless by default; stateful weapons can keep cooldowns etc.
    """

    name: str = "weapon"

    def can_fire(self, player) -> bool:  # pragma: no cover - trivial
        return False

    def fire(self, player) -> Optional[FireResult]:  # pragma: no cover - default
        return None


class NoneWeapon(Weapon):
    name = "none"

    def can_fire(self, player) -> bool:  # always false
        return False

    def fire(self, player):  # returns explicit result for clarity
        return FireResult(spawned=False, ammo_used=0)


# --- Who holds which weapon -------------------------------------------------
# Single player: temporary run powerup picked up from Item Blocks (or Start Pass),
# stored on `player.run_weapon` / `player.run_ammo` / `player.run_gear` / `player.run_shield`
# and lost on hit (Mario rule). Multiplayer: each player carries a Loadout
# (scripts/weapons/loadout.py) with their own weapon and ammo.


class RunInventory:
    """Adapter exposing a single-player `Player`'s temporary run powerup state
    with the same attribute interface as `Loadout` and `CollectableManager`."""

    __slots__ = ("player",)

    def __init__(self, player) -> None:
        self.player = player

    @property
    def gun(self) -> int:
        return 1 if getattr(self.player, "run_weapon", "Default") == "Gun" else 0

    @property
    def rifle(self) -> int:
        return 1 if getattr(self.player, "run_weapon", "Default") == "Rifle" else 0

    @property
    def sword(self) -> int:
        return 1 if getattr(self.player, "run_weapon", "Default") == "Sword" else 0

    @property
    def grapple_hook(self) -> int:
        return 1 if getattr(self.player, "run_weapon", "Default") == "Grapple Hook" else 0

    @property
    def ammo(self) -> int:
        return int(getattr(self.player, "run_ammo", 0))

    @ammo.setter
    def ammo(self, value: int) -> None:
        self.player.run_ammo = max(0, int(value))

    @property
    def ninja_stars(self) -> int:
        if getattr(self.player, "run_weapon", "Default") == "Ninja Stars":
            return int(getattr(self.player, "run_ammo", 0))
        return 0

    @ninja_stars.setter
    def ninja_stars(self, value: int) -> None:
        if getattr(self.player, "run_weapon", "Default") == "Ninja Stars":
            self.player.run_ammo = max(0, int(value))

    @property
    def shield(self) -> int:
        return int(getattr(self.player, "run_shield", 0))

    @shield.setter
    def shield(self, value: int) -> None:
        self.player.run_shield = max(0, int(value))

    @property
    def moon_boots(self) -> int:
        return 1 if getattr(self.player, "run_gear", "None") == "Moon Boots" else 0

    @property
    def coin_magnet(self) -> int:
        return 1 if getattr(self.player, "run_gear", "None") == "Coin Magnet" else 0

    @property
    def lucky_charm(self) -> int:
        return 1 if getattr(self.player, "run_gear", "None") == "Lucky Charm" else 0


def equipped_weapon(player) -> str:
    """Display name of the weapon `player` holds (CollectableManager.WEAPONS)."""
    loadout = getattr(player, "loadout", None)
    if loadout is not None:
        return loadout.weapon
    return getattr(player, "run_weapon", "Default")


def inventory(player):
    """What `player`'s weapons own and spend (ammo, stars, ownership counts)."""
    loadout = getattr(player, "loadout", None)
    if loadout is not None:
        return loadout
    return RunInventory(player)


def upgrade_level(player, name: str) -> int:
    """Upgrade tier (1..3) of `name` for `player` (defaults to 1 in multiplayer/tests)."""
    if getattr(player, "loadout", None) is not None:
        return 1
    cm = getattr(getattr(player, "game", None), "cm", None)
    get_lv = getattr(cm, "get_level", None)
    if callable(get_lv):
        return max(1, int(get_lv(name) or 1))
    return 1


def clear_if_empty(player) -> None:
    """In single player, clear a consumable run weapon once its pickup charges run out."""
    if getattr(player, "loadout", None) is not None:
        return
    if getattr(player, "run_ammo", 0) <= 0 and getattr(player, "run_weapon", "Default") in (
        "Gun",
        "Rifle",
        "Ninja Stars",
    ):
        player.run_weapon = "Default"
        player.run_ammo = 0
        from scripts.world_feedback import WHITE, emit_popup

        emit_popup(player.game, "EMPTY", (player.rect().centerx, player.rect().top - 4), WHITE)


def spawn_kwargs(player) -> dict:
    """Extra projectile spawn arguments: in multiplayer the shooter's ID
    (PvP hits and kill credit; single-player shots have no owner)."""
    if getattr(player, "loadout", None) is None:
        return {}
    return {"owner_id": player.id}
