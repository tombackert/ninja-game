from __future__ import annotations

from scripts.constants import STAR_COOLDOWN_FRAMES, STAR_GRAVITY, STAR_SPEED_X, STAR_SPEED_Y

from .base import FireResult, Weapon, clear_if_empty, equipped_weapon, inventory, spawn_kwargs, upgrade_level


class NinjaStarWeapon(Weapon):
    """Thrown shuriken: gravity arc, pierces enemies, consumes a star per throw."""

    name = "stars"

    def can_fire(self, player) -> bool:
        return (
            inventory(player).ninja_stars > 0
            and player.shoot_cooldown == 0
            and equipped_weapon(player) == "Ninja Stars"
        )

    def fire(self, player):
        if not self.can_fire(player):
            return None
        if player.services:
            player.services.play("shoot")
        else:
            player.game.audio.play("shoot")
        lv = upgrade_level(player, "Ninja Stars")
        speed_x = STAR_SPEED_X * (1.15 if lv >= 3 else 1.0)
        cooldown = 12 if lv >= 2 else STAR_COOLDOWN_FRAMES
        vx = -speed_x if player.flip else speed_x
        (player.services.projectiles.spawn if player.services else player.game.projectiles.spawn)(
            player.rect().centerx + (7 * (-1 if player.flip else 1)),
            player.rect().centery - 2,
            vx,
            "player",
            vy=STAR_SPEED_Y,
            gravity=STAR_GRAVITY,
            kind="star",
            pierce=True,
            **spawn_kwargs(player),
        )
        inventory(player).ninja_stars -= 1
        player.shoot_cooldown = cooldown
        clear_if_empty(player)
        return FireResult(spawned=True, ammo_used=1)
