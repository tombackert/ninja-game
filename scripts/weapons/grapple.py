from __future__ import annotations

from scripts.constants import (
    GRAPPLE_COOLDOWN_FRAMES,
    GRAPPLE_RANGE,
    GRAPPLE_RAY_STEP,
    GRAPPLE_WHIFF_COOLDOWN_FRAMES,
)

from .base import FireResult, Weapon, equipped_weapon, inventory, upgrade_level


class GrappleWeapon(Weapon):
    """Grapple hook: pulls the player to the first solid tile in facing direction.

    Pure mobility — no damage. The pull physics live in Player.update.
    """

    name = "grapple"

    def can_fire(self, player) -> bool:
        return (
            inventory(player).grapple_hook > 0
            and player.shoot_cooldown == 0
            and player.grapple_point is None
            and equipped_weapon(player) == "Grapple Hook"
        )

    def find_anchor(self, player):
        """Sample a horizontal ray in facing direction; return anchor pos or None."""
        tilemap = player.game.tilemap
        cx, cy = player.rect().center
        direction = -1 if player.flip else 1
        lv = upgrade_level(player, "Grapple Hook")
        max_range = GRAPPLE_RANGE + (15 if lv == 2 else (30 if lv >= 3 else 0))
        for dist in range(GRAPPLE_RAY_STEP, max_range + 1, GRAPPLE_RAY_STEP):
            probe = (cx + direction * dist, cy)
            if tilemap.solid_check(probe):
                return [probe[0], probe[1]]
        return None

    def fire(self, player):
        if not self.can_fire(player):
            return None
        anchor = self.find_anchor(player)
        if anchor is None:
            player.shoot_cooldown = GRAPPLE_WHIFF_COOLDOWN_FRAMES
            return FireResult(spawned=False, ammo_used=0)
        if player.services:
            player.services.play("grapple")
        else:
            player.game.audio.play("grapple")
        lv = upgrade_level(player, "Grapple Hook")
        cooldown = 28 if lv >= 3 else (36 if lv == 2 else GRAPPLE_COOLDOWN_FRAMES)
        player.grapple_point = anchor
        player.grapple_frames = 0
        player.shoot_cooldown = cooldown
        return FireResult(spawned=True, ammo_used=0)
