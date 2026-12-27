from __future__ import annotations

import math

import pygame

from scripts.combat_fx import emit_enemy_death_fx
from scripts.constants import (
    HITSTOP_KILL_FRAMES,
    SWORD_COOLDOWN_FRAMES,
    SWORD_HITBOX_HEIGHT,
    SWORD_REACH,
    SWORD_SLASH_VFX_FRAMES,
)
from scripts.effects_util import spawn_hit_sparks
from scripts.spark import Spark

from .base import FireResult, Weapon, equipped_weapon, inventory, upgrade_level


class SwordWeapon(Weapon):
    """Melee slash: kills enemies in reach and parries enemy projectiles
    (reflecting them back at Lv 2+, wider reach at Lv 3).

    No ammo cost — balanced by melee range and lose-on-hit rule.
    """

    name = "sword"

    def can_fire(self, player) -> bool:
        return inventory(player).sword > 0 and player.shoot_cooldown == 0 and equipped_weapon(player) == "Sword"

    def slash_rect(self, player) -> pygame.Rect:
        lv = upgrade_level(player, "Sword")
        reach = SWORD_REACH + (4 if lv >= 3 else 0)
        prect = player.rect()
        x = prect.left - reach if player.flip else prect.right
        y = prect.centery - SWORD_HITBOX_HEIGHT // 2
        return pygame.Rect(x, y, reach, SWORD_HITBOX_HEIGHT)

    def fire(self, player):
        if not self.can_fire(player):
            return None
        game = player.game
        if player.services:
            player.services.play("sword")
        else:
            game.audio.play("sword")
        player.shoot_cooldown = SWORD_COOLDOWN_FRAMES
        player.slash_timer = SWORD_SLASH_VFX_FRAMES

        hit_rect = self.slash_rect(player)
        facing = -1 if player.flip else 1
        kills = 0
        for enemy in game.enemies.copy():
            if enemy.rect().colliderect(hit_rect):
                game.screenshake = max(16, game.screenshake)
                game.hitstop = max(HITSTOP_KILL_FRAMES, getattr(game, "hitstop", 0))
                if player.services:
                    player.services.play_combo("hit", group="kill")
                else:
                    play_combo = getattr(game.audio, "play_combo", None)
                    if callable(play_combo):
                        play_combo("hit", group="kill")
                    else:
                        game.audio.play("hit")
                award = getattr(game, "award_coin", None)
                if award:
                    award(getattr(player, "id", None))
                elif getattr(enemy, "pays", True):
                    game.cm.coins += 1
                spawn_hit_sparks(game, enemy.rect().center)
                game.sparks.append(Spark(enemy.rect().center, 0, 5))
                game.sparks.append(Spark(enemy.rect().center, math.pi, 5))
                emit_enemy_death_fx(game, enemy, impact_vel=(facing * 3.0, -0.8))
                if hasattr(enemy, "alive"):
                    enemy.alive = False
                try:
                    game.enemies.remove(enemy)
                except ValueError:  # pragma: no cover - defensive
                    pass
                kills += 1

        boss = getattr(game, "boss", None)
        if boss is not None and boss.slashed(hit_rect):
            kills += 1

        # Trigger adjacent Item Blocks when slashed
        item_blocks = getattr(game, "item_blocks", None)
        if item_blocks is not None and hasattr(item_blocks, "hit_rect"):
            item_blocks.hit_rect(hit_rect, player, game)

        # Multiplayer: the blade hits other players in Race mode (Co-op disables friendly fire)
        if getattr(player, "armory", None) is not None and getattr(game, "friendly_fire", True):
            for other in getattr(game, "players", []):
                if other is not player and other.rect().colliderect(hit_rect):
                    other.take_hit("sword", source_x=player.rect().centerx)

        # Parry: Lv 2+ reflects enemy bullets back; Lv 1 destroys them
        lv = upgrade_level(player, "Sword")
        reflect = getattr(game.projectiles, "reflect_in_rect", None)
        if lv >= 2 and callable(reflect):
            reflected = reflect(hit_rect, owner="enemy", owner_id=getattr(player, "id", None))
            if reflected > 0:
                (player.services or game.audio).play("blade")
                from scripts.world_feedback import CYAN, emit_popup

                emit_popup(game, "PARRY!", (hit_rect.centerx, hit_rect.top - 2), CYAN)
        else:
            destroy = getattr(game.projectiles, "destroy_in_rect", None)
            if destroy:
                destroy(hit_rect, owner="enemy")

        return FireResult(spawned=kills > 0, ammo_used=0)
