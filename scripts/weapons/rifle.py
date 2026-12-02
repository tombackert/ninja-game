from __future__ import annotations

from scripts.constants import RIFLE_AMMO_COST, RIFLE_COOLDOWN_FRAMES, RIFLE_MAX_RANGE, RIFLE_PROJECTILE_SPEED

from .base import FireResult, Weapon, clear_if_empty, equipped_weapon, inventory, spawn_kwargs, upgrade_level


class RifleWeapon(Weapon):
    """Long-range sniper rifle: fast capped-range bullet, piercing at Lv 3."""

    name = "rifle"

    @staticmethod
    def _shot_cost(player) -> int:
        # Multiplayer draws from shared mp_ammo pool (2 per shot); single-player run
        # pickup carries an explicit shot magazine (1 per shot).
        return RIFLE_AMMO_COST if getattr(player, "loadout", None) is not None else 1

    def can_fire(self, player) -> bool:
        inv = inventory(player)
        return (
            inv.rifle > 0
            and inv.ammo >= self._shot_cost(player)
            and player.shoot_cooldown == 0
            and equipped_weapon(player) == "Rifle"
        )

    def fire(self, player):
        if not self.can_fire(player):
            return None
        if player.services:
            player.services.play("shoot")
        else:
            player.game.audio.play("shoot")
        lv = upgrade_level(player, "Rifle")
        cost = self._shot_cost(player)
        cooldown = 20 if lv >= 2 else RIFLE_COOLDOWN_FRAMES
        pierce = lv >= 3
        direction = -RIFLE_PROJECTILE_SPEED if player.flip else RIFLE_PROJECTILE_SPEED
        (player.services.projectiles.spawn if player.services else player.game.projectiles.spawn)(
            player.rect().centerx + (9 * (-1 if player.flip else 1)),
            player.rect().centery,
            direction,
            "player",
            pierce=pierce,
            max_range=RIFLE_MAX_RANGE,
            **spawn_kwargs(player),
        )
        inventory(player).ammo -= cost
        player.shoot_cooldown = cooldown
        clear_if_empty(player)
        return FireResult(spawned=True, ammo_used=cost)
