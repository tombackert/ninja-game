"""ProjectileSystem.

Centralizes all projectile lifetime, movement and collision handling that was
previously scattered across `ui.render_game_elements`, `Player.shoot` and
`Enemy.update` loops. This improves testability (headless updates) and clears
the way for future networking / rollback (single source of truth for spawn &
resolve) and weapon extensibility.

Data Model: lightweight dict per projectile to remain flexible while legacy
code still spawns positional lists. Future refactors can swap
to a dataclass once services injection pattern is in place.

Projectile record fields:
    id: int (unique projectile ID for network sync, MP-02)
    pos: [x: float, y: float]
    vel: [vx: float, vy: float] (currently only horizontal)
    age: int (frames since spawn)
    owner: str ("player" | "enemy") for future friendly-fire logic
    owner_id: int | None (player ID who fired, for multiplayer)
    max_range: float | None (px it may fly; None: no limit)
    traveled: float (px flown so far)

Public API:
    spawn(x, y, vx, owner, owner_id=None): -> projectile dict
    update(tilemap, players, enemies) -> collisions summary dict
    iter() -> iterator over active projectiles (for rendering)
    clear() -> remove all

Rendering Responsibility:
The system does NOT blit surfaces – the Renderer/UI queries active
projectiles and draws them (preserving separation of simulation & presentation).

Collision Rules (parity with prior logic):
  * Solid tile: remove projectile & spawn impact sparks.
  * Flown `max_range` px (if it has one): remove & spawn sparks.
  * Age > PROJECTILE_LIFETIME_FRAMES: remove.
  * Hit enemy (player owned) or player (enemy owned) while player not dashing
    aggressively: remove, apply damage/effects.
  * Enemy owned entering a safe zone (scripts/safe_start.py): remove.

Tests (added in `tests/test_projectile_system.py`) cover:
  * Lifetime expiry.
  * Enemy hit removal (coins increment).
  * Player hit decrements lives (and respects dashing small window logic
    equivalently by skipping high dashing magnitude check for simplicity).
"""

from __future__ import annotations

from typing import Any, Dict, Iterator, List, Optional

import pygame

from scripts import death_log
from scripts.combat_fx import emit_enemy_death_fx
from scripts.constants import DASH_MIN_ACTIVE_ABS, PROJECTILE_LIFETIME_FRAMES, PROJECTILE_SPEED
from scripts.effects_util import spawn_hit_sparks, spawn_projectile_sparks
from scripts.entity_id import EntityIDGenerator
from scripts.safe_start import in_safe_zone


def range_spent(proj: Dict[str, Any]) -> float:
    """Share of its range a projectile has flown (>= 1: it ends here); 0 without a range."""
    max_range = proj.get("max_range")
    return proj.get("traveled", 0.0) / max_range if max_range else 0.0


def range_fade(proj: Dict[str, Any]) -> float:
    """How far a projectile has faded: 0 up to 65 % of its range, 1 at its end."""
    return min(1.0, max(0.0, (range_spent(proj) - 0.65) / 0.35))


class ProjectileSystem:
    def __init__(self, game):
        self.game = game
        self._projectiles: List[Dict[str, Any]] = []
        self._id_gen = EntityIDGenerator.get()

    # --- Collection Protocol -------------------------------------------------
    def __len__(self) -> int:  # pragma: no cover - trivial
        return len(self._projectiles)

    def __iter__(self) -> Iterator[Dict[str, Any]]:  # pragma: no cover - trivial
        return iter(self._projectiles)

    # --- API -----------------------------------------------------------------
    def spawn(
        self,
        x: float,
        y: float,
        vx: float,
        owner: str,
        owner_id: Optional[int] = None,
        vy: float = 0.0,
        gravity: float = 0.0,
        kind: str = "bullet",
        pierce: bool = False,
        max_range: Optional[float] = None,
    ):
        proj = {
            "id": self._id_gen.next_id(),
            "pos": [x, y],
            "vel": [vx, vy],
            "age": 0,
            "owner": owner,
            "owner_id": owner_id,
            "gravity": gravity,
            "kind": kind,
            "pierce": pierce,
            "max_range": max_range,
            "traveled": 0.0,
        }
        self._projectiles.append(proj)
        spawn_projectile_sparks(self.game, proj["pos"], vx)
        return proj

    def destroy_in_rect(self, rect: pygame.Rect, owner: str = "enemy") -> int:
        """Remove projectiles of `owner` overlapping `rect` (sword parry).

        Returns the number of destroyed projectiles.
        """
        destroyed = 0
        for proj in self._projectiles.copy():
            if proj["owner"] != owner:
                continue
            if rect.collidepoint(proj["pos"][0], proj["pos"][1]):
                self._projectiles.remove(proj)
                spawn_projectile_sparks(self.game, proj["pos"], proj["vel"][0])
                destroyed += 1
        return destroyed

    def reflect_in_rect(
        self,
        rect: pygame.Rect,
        owner: str = "enemy",
        owner_id: Optional[int] = None,
        max_range: float = 240.0,
    ) -> int:
        """Reflect projectiles of `owner` overlapping `rect` back as player shots (Sword Lv 2+)."""
        reflected = 0
        for proj in self._projectiles:
            if proj["owner"] != owner:
                continue
            if rect.collidepoint(proj["pos"][0], proj["pos"][1]):
                proj["owner"] = "player"
                proj["owner_id"] = owner_id
                proj["vel"][0] = -proj["vel"][0] * 1.4
                proj["vel"][1] = -abs(proj["vel"][1]) * 0.5
                proj["age"] = 0
                proj["traveled"] = 0.0
                proj["max_range"] = max_range
                spawn_projectile_sparks(self.game, proj["pos"], proj["vel"][0])
                reflected += 1
        return reflected

    def clear(self):  # pragma: no cover - utility
        self._projectiles.clear()

    # --- Simulation ----------------------------------------------------------
    def update(self, tilemap, players, enemies):
        """Advance all projectiles one frame.

        Returns a summary dict for potential instrumentation / tests.
        """
        removed = 0
        hits_player = 0
        hits_enemy = 0
        for proj in self._projectiles.copy():
            # Movement (vy/gravity used by arcing projectiles like ninja stars)
            water = getattr(tilemap, "water", None)
            in_water = bool(water) and isinstance(water, dict) and tilemap.water_at(proj["pos"]) is not None
            speed_scale = 0.65 if in_water else 1.0
            proj["vel"][1] += proj.get("gravity", 0.0) * (0.5 if in_water else 1.0)
            dx = proj["vel"][0] * speed_scale
            dy = proj["vel"][1] * speed_scale
            proj["pos"][0] += dx
            proj["pos"][1] += dy
            proj["age"] += 1
            proj["traveled"] = proj.get("traveled", 0.0) + (dx * dx + dy * dy) ** 0.5

            # Tile collision
            if tilemap.solid_check(proj["pos"]):
                self._projectiles.remove(proj)
                spawn_projectile_sparks(self.game, proj["pos"], proj["vel"][0])
                removed += 1
                continue

            # Range cap & lifetime expiry
            if range_spent(proj) >= 1.0:
                self._projectiles.remove(proj)
                spawn_projectile_sparks(self.game, proj["pos"], -proj["vel"][0])
                removed += 1
                continue
            if proj["age"] > PROJECTILE_LIFETIME_FRAMES:
                self._projectiles.remove(proj)
                removed += 1
                continue

            # Entity collisions
            if proj["owner"] == "player":
                # Check enemies
                rect = pygame.Rect(proj["pos"][0], proj["pos"][1], 4, 4)
                hit_something = False
                for enemy in enemies.copy():
                    if enemy.rect().colliderect(rect):
                        pierce = proj.get("pierce", False)
                        if not pierce and proj in self._projectiles:
                            self._projectiles.remove(proj)
                            removed += 1
                        self.game.screenshake = max(16, self.game.screenshake)
                        play_combo = getattr(self.game.audio, "play_combo", None)
                        if callable(play_combo):
                            play_combo("hit", group="kill")
                        else:
                            self.game.audio.play("hit")
                        # Multiplayer servers credit the shooter; single player
                        # falls back to the global coin counter.
                        award = getattr(self.game, "award_coin", None)
                        if award:
                            award(proj.get("owner_id"))
                        elif getattr(enemy, "pays", True):
                            self.game.cm.coins += 1
                        spawn_hit_sparks(self.game, enemy.rect().center)
                        emit_enemy_death_fx(self.game, enemy, impact_vel=(proj["vel"][0], proj["vel"][1]))
                        hits_enemy += 1
                        hit_something = not pierce
                        # Mark and remove enemy immediately for clarity
                        if hasattr(enemy, "alive"):
                            enemy.alive = False
                        try:
                            enemies.remove(enemy)
                        except ValueError:
                            pass
                        if not pierce:
                            break
                # PvP: player projectiles hit other players (multiplayer Race mode —
                # single-player spawns have owner_id None, and Co-op disables friendly fire)
                if not hit_something and proj.get("owner_id") is not None and getattr(self.game, "friendly_fire", True):
                    for player in players:
                        if getattr(player, "id", None) == proj.get("owner_id"):
                            continue  # never hit the shooter
                        if self._can_hit(player, rect):
                            if proj in self._projectiles:
                                self._projectiles.remove(proj)
                                self._hit(player, proj)
                                hits_player += 1
                                removed += 1
                            break
            else:  # enemy owned
                # The start, banners and flags are safe: enemy shots vanish where they enter their zones
                if in_safe_zone(self.game, proj["pos"]):
                    self._projectiles.remove(proj)
                    spawn_projectile_sparks(self.game, proj["pos"], proj["vel"][0])
                    removed += 1
                    continue
                # Player damage (skip if heavily dashing similar to old logic)
                rect = pygame.Rect(proj["pos"][0], proj["pos"][1], 4, 4)
                for player in players:
                    if self._can_hit(player, rect):
                        if proj in self._projectiles:
                            self._projectiles.remove(proj)
                            self._hit(player, proj)
                            hits_player += 1
                            removed += 1
                        break

        return {
            "removed": removed,
            "hits_player": hits_player,
            "hits_enemy": hits_enemy,
            "active": len(self._projectiles),
        }

    @staticmethod
    def _can_hit(player, rect) -> bool:
        """A projectile hits a player it touches, unless they dash, have Super Star,
        or still blink from the last hit (Player.take_hit)."""
        star = getattr(player, "star_timer", 0)
        if isinstance(star, int) and star > 0:
            return False
        blinking = getattr(player, "invulnerable", 0)
        if isinstance(blinking, int) and blinking > 0:
            return False
        return abs(player.dashing) < DASH_MIN_ACTIVE_ABS and player.rect().colliderect(rect)

    def _hit(self, player, proj) -> None:
        """Cost `player` a life (Player.take_hit: shield, blinking, log)."""
        take_hit = getattr(player, "take_hit", None)
        if callable(take_hit):
            take_hit("star" if proj.get("kind") == "star" else "bullet")
            return
        absorbed = self._try_absorb(player)  # a stand-in player without take_hit
        if not absorbed:
            player.lives -= 1
        death_log.record_hit(self.game, player, absorbed)
        self.game.audio.play("hurt")
        self.game.screenshake = max(16, self.game.screenshake)
        spawn_hit_sparks(self.game, player.rect().center)

    @staticmethod
    def _try_absorb(player) -> bool:
        """Let an armed shield absorb the hit instead of costing a life."""
        absorb = getattr(player, "absorb_hit", None)
        return bool(absorb and absorb())

    # --- Rendering Data ------------------------------------------------------
    def get_draw_commands(self):
        """Yield tuples (image, draw_x, draw_y) for active projectiles.

        Keeps renderer/UI unaware of internal structure details.
        """
        from scripts import item_fx

        for proj in self._projectiles:
            x, y = proj["pos"]
            vo = proj.get("visual_offset")
            if vo is not None:
                x += vo[0]
                y += vo[1]
            vx, vy = proj["vel"]
            if proj.get("kind") == "star":
                # Spinning, with a faint after-image of the turn before
                angle = (proj["age"] * 20) % 360
                ghost = item_fx.star_image((angle - 20) % 360, ghost=True)
                yield ghost, x - vx * 1.5 - ghost.get_width() / 2, y - vy * 1.5 - ghost.get_height() / 2
                img = item_fx.enemy_bullet_image(item_fx.star_image(angle), range_fade(proj))
            elif proj.get("owner") == "player":
                # The ninja's bullets: head at the position, tracer behind; fades near max_range
                img = item_fx.bullet_image(abs(vx) > PROJECTILE_SPEED + 0.5, vx < 0, fade=range_fade(proj))
                head = img.get_width() - 1
                yield img, (x - head if vx >= 0 else x - 1), y - img.get_height() / 2
                continue
            else:
                img = item_fx.enemy_bullet_image(self.game.assets["projectile"], range_fade(proj))
            yield img, x - img.get_width() / 2, y - img.get_height() / 2


__all__ = ["ProjectileSystem", "range_fade", "range_spent"]
