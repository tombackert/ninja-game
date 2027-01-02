import math

import pygame

from scripts import dust, hd, item_fx
from scripts.combat_fx import emit_enemy_death_fx, white_silhouette
from scripts.collectableManager import CollectableManager as cm
from scripts.constants import (
    AIR_APEX_WIDE,
    AIR_FALL_THIN,
    AIR_JUMP_VELOCITY,
    AIR_RISE_THIN,
    AIR_TIME_FATAL,
    BREATH_BUBBLE_FRAMES,
    BREATH_FRAMES,
    BREATH_WARN_FRAMES,
    DASH_DECEL_TRIGGER_FRAME,
    DASH_DURATION_FRAMES,
    DASH_MIN_ACTIVE_ABS,
    DASH_SPEED,
    DASH_STRETCH,
    DASH_TRAIL_ALPHA,
    DASH_TRAIL_EVERY,
    DASH_TRAIL_LEN,
    DASH_TRAIL_TICKS,
    GRAPPLE_ARRIVE_DIST,
    GRAPPLE_MAX_FRAMES,
    GRAPPLE_PULL_SPEED,
    GRAVITY_ACCEL,
    GUN_PICKUP_AMMO,
    HITSTOP_HIT_FRAMES,
    HITSTOP_KILL_FRAMES,
    HORIZONTAL_FRICTION,
    JUMP_STRETCH,
    JUMP_VELOCITY,
    LAND_FX_MIN_SPEED,
    LAND_SQUASH_MAX,
    LAND_SQUASH_MIN,
    MAX_FALL_SPEED,
    POWERUP_LOST_FX_FRAMES,
    RIFLE_PICKUP_AMMO,
    SQUASH_FRAMES,
    SHIELD_REARM_FRAMES,
    STAR_PICKUP_COUNT,
    SUPER_STAR_DURATION_FRAMES,
    SUPER_STAR_SPEED_MULT,
    SUPER_STAR_UPGRADE_BONUS_FRAMES,
    SUPER_STAR_WARN_FRAMES,
    ROLL_AIR_FRAMES,
    ROLL_END_SQUASH,
    ROLL_TURN_PX,
    CHEER_VELOCITY,
    SPIN_FRAMES,
    HIT_INVULNERABLE_FRAMES,
    HIT_KNOCKBACK_X,
    HIT_KNOCKBACK_Y,
    STOMP_BOUNCE_VELOCITY,
    STOMP_MARGIN,
    SWIM_STROKE_COOLDOWN,
    SWIM_STROKE_VELOCITY,
    WALL_JUMP_HORIZONTAL_VEL,
    WALL_SLIDE_MAX_SPEED,
    WATER_CURRENTS,
    WATER_DASH_SPEED,
    WATER_DRAG,
    WATER_GRAVITY,
    WATER_MAX_SINK,
    WATER_MOVE_SCALE,
)
from scripts.death_log import record_hit
from scripts.death_log import set_cause as set_death_cause
from scripts.effects_util import spawn_hit_sparks
from scripts.enemy_kinds import CLUSTER_HOLD, get_kind
from scripts.hazards import HazardSystem
from scripts.particle import Particle
from scripts.policy_service import PolicyService
from scripts.rng_service import RNGService
from scripts.safe_start import player_safe
from scripts.services import ServiceContainer
from scripts.spark import Spark
from scripts.wall_kick import kick


# Frame size anim_offset is measured for (player skins may draw larger frames)
SPRITE_BOX = (14, 18)
# Pictures of the run in which a foot comes down (tools/gen_figures.py)
RUN_CONTACTS = (1, 5)


class PhysicsEntity:
    def __init__(self, game, e_type, pos, size, id, services: ServiceContainer | None = None):
        # Retain original game reference for legacy code; prefer services if provided.
        self.game = game
        self.services = services  # May be None until systems initialized
        self.type = e_type
        self.pos = list(pos)
        self.size = size
        self.id = id
        self.velocity: list[float] = [0.0, 0.0]
        self.collisions = {"up": False, "down": False, "right": False, "left": False}

        self.alive = True
        self.action = ""
        self.anim_offset = (-3, -3)
        self.flip = False
        self.set_action("idle")

        self.last_movement = [0, 0]
        # Flow of the water the entity is in this frame (None: dry), see water_flow()
        self.water = None

    def rect(self):
        return pygame.Rect(self.pos[0], self.pos[1], self.size[0], self.size[1])

    def set_action(self, action):
        if action != self.action:
            self.action = action
            if self.type == "enemy":
                self.animation = self.game.assets[self.type + "/" + self.action].copy()
            if self.type == "player":
                skin = getattr(self, "skin", 0)
                self.animation = self.game.assets[self.type + "/" + cm.SKIN_PATHS[skin] + "/" + self.action].copy()

    # --- Physics step granular methods ---
    def begin_update(self):
        """Reset frame-specific collision flags.

        Called at start of each update cycle. Split out so tests can drive
        subsequent phases individually if desired.
        """
        self.collisions = {"up": False, "down": False, "right": False, "left": False}

    def water_flow(self, tilemap):
        """Flow of the water at the hitbox center (0 still, 1-4 a current), None if dry."""
        flood = getattr(tilemap, "flood", None)
        if type(flood) is pygame.Rect and flood.collidepoint(self.rect().center):
            return 0
        water = getattr(tilemap, "water", None)
        if not water or not isinstance(water, dict):  # dry level (or a stand-in tilemap)
            return None
        r = self.rect()
        return water.get((r.centerx // tilemap.tile_size, r.centery // tilemap.tile_size))

    def compute_frame_movement(self, movement):
        """Return tuple of (dx, dy) for this frame before collision response."""
        if self.water is None:
            return movement[0] + self.velocity[0], movement[1] + self.velocity[1]
        # In water: slower, and a current carries the entity along
        push = WATER_CURRENTS[self.water]
        return movement[0] * WATER_MOVE_SCALE + self.velocity[0] + push[0], movement[1] + self.velocity[1] + push[1]

    def apply_horizontal_movement(self, tilemap, frame_movement):
        self.pos[0] += frame_movement[0]
        entity_rect = self.rect()
        if frame_movement[0] != 0:
            for rect in tilemap.physics_rects_around(self.pos):  # narrow query
                if entity_rect.colliderect(rect):
                    if frame_movement[0] > 0:
                        entity_rect.right = rect.left
                        self.collisions["right"] = True
                    else:  # frame_movement[0] < 0
                        entity_rect.left = rect.right
                        self.collisions["left"] = True
                    self.pos[0] = entity_rect.x

    def apply_vertical_movement(self, tilemap, frame_movement):
        dy = frame_movement[1]
        prev_y = self.pos[1]
        self.pos[1] = prev_y + dy
        entity_rect = self.rect()
        if dy != 0:
            for rect in tilemap.physics_rects_around(self.pos):
                if entity_rect.colliderect(rect):
                    if dy > 0:
                        entity_rect.bottom = rect.top
                        self.collisions["down"] = True
                    else:  # dy < 0
                        entity_rect.top = rect.bottom
                        self.collisions["up"] = True
                    self.pos[1] = entity_rect.y
        if dy >= 0:
            hazards = getattr(self.game, "hazards", None)
            if type(hazards) is HazardSystem and hazards.platforms and getattr(self, "grapple_point", None) is None:
                plat_top = hazards.landing_platform_top(entity_rect, int(prev_y) + self.size[1])
                if plat_top is not None:
                    cand_y = plat_top - self.size[1]
                    if cand_y < self.pos[1]:
                        cand_rect = pygame.Rect(entity_rect.x, cand_y, self.size[0], self.size[1])
                        if any(cand_rect.colliderect(r) for r in tilemap.physics_rects_around((entity_rect.x, cand_y))):
                            plat_top = None
                    if plat_top is not None:
                        entity_rect.bottom = plat_top
                        self.collisions["down"] = True
                        self.pos[1] = entity_rect.y

    def update_orientation(self, movement):
        if movement[0] > 0:
            self.flip = False
        elif movement[0] < 0:
            self.flip = True
        self.last_movement = movement

    def apply_gravity(self):
        if self.water is None:
            self.velocity[1] = min(MAX_FALL_SPEED, self.velocity[1] + GRAVITY_ACCEL)
        else:
            # Water drags: a slow sink, and a fall into it slows at once
            self.velocity[1] = min(WATER_MAX_SINK, self.velocity[1] * WATER_DRAG + WATER_GRAVITY)
        if self.collisions["down"] or self.collisions["up"]:
            # Cancel vertical velocity if we contacted ceiling/floor this frame.
            self.velocity[1] = 0

    def finalize_update(self):
        self.animation.update()

    def update(self, tilemap, movement=(0, 0)):
        """Composite update preserved for backward compatibility.

        Steps:
          1. begin_update -> reset collisions; read the water at the start position
          2. compute_frame_movement
          3. apply_horizontal_movement
          4. apply_vertical_movement
          5. update_orientation
          6. apply_gravity (after collision resolution so we can nullify velocity)
          7. finalize_update (animation advance)
        """
        self.begin_update()
        self.water = self.water_flow(tilemap)
        frame_movement = self.compute_frame_movement(movement)
        self.apply_horizontal_movement(tilemap, frame_movement)
        self.apply_vertical_movement(tilemap, frame_movement)
        self.update_orientation(movement)
        self.apply_gravity()
        self.finalize_update()

    def sprite_pos(self, img, offset=(0, 0), pos=None):
        """Top-left to draw `img` at. anim_offset places a SPRITE_BOX frame; larger
        frames (horns, hats, capes) stay centered on it and share its bottom edge."""
        bw, bh = SPRITE_BOX
        px, py = self.pos if pos is None else pos
        return (
            px - offset[0] + self.anim_offset[0] - (img.get_width() - bw) // 2,
            py - offset[1] + self.anim_offset[1] - (img.get_height() - bh),
        )

    def squash_scale(self) -> tuple[float, float]:
        """(width, height) factors the sprite is drawn with (Player: squash & stretch)."""
        return (1.0, 1.0)

    def sprite_angle(self) -> float:
        """Degrees clockwise the sprite is drawn turned by (Player: the flip)."""
        return 0.0

    def blit_sprite(self, surf, img, offset=(0, 0), pos=None, flip=None, scale=None, angle=None):
        """Draw `img` flipped to the facing and squashed or stretched about
        the middle of its bottom edge, so the feet stay on the ground. A
        turned sprite spins about its middle instead (and is not squashed).
        pos, flip, scale and angle default to the entity's own."""
        x, y = self.sprite_pos(img, offset, pos)
        if self.flip if flip is None else flip:
            img = flip_x(img)
        angle = self.sprite_angle() if angle is None else angle
        if angle:
            # Turn the drawn pixels about their own middle, not the frame's
            box = img.get_bounding_rect()
            if not box.w or not box.h:
                box = img.get_rect()
            fine = hd.drawn_twin(img) if getattr(surf, "density", 1) != 1 else None
            if fine is None:
                turned = pygame.transform.rotate(img.subsurface(box), -angle)  # nearest pixel: stays crisp
            else:
                k = hd.DENSITY
                part = pygame.transform.rotate(fine.subsurface((box.x * k, box.y * k, box.w * k, box.h * k)), -angle)
                w, h = -(-part.get_width() // k), -(-part.get_height() // k)
                turned = hd.DenseSurface((w * k, h * k), pygame.SRCALPHA)
                turned.blit(part, ((w * k - part.get_width()) // 2, (h * k - part.get_height()) // 2))
                x, y = x + box.centerx - w / 2, y + box.centery - h / 2
                surf.blit(turned, (x, y))
                return
            surf.blit(turned, (x + box.centerx - turned.get_width() / 2, y + box.centery - turned.get_height() / 2))
            return
        sx, sy = self.squash_scale() if scale is None else scale
        if sx != 1.0 or sy != 1.0:
            w, h = img.get_size()
            nw, nh = max(1, round(w * sx)), max(1, round(h * sy))
            k = hd.DENSITY
            scaled = pygame.transform.scale(img, (nw, nh))
            img = hd.derive(scaled, img, lambda fine: pygame.transform.scale(fine, (nw * k, nh * k)))
            x += (w - nw) / 2
            y += h - nh
        surf.blit(img, (x, y))

    def render(self, surf, offset=(0, 0)):
        self.blit_sprite(surf, self.animation.img(), offset)


_AFTERIMAGES: dict = {}
_CONTENT_BOTTOMS: dict = {}
_FLIPPED_X: dict = {}


def _mirror(img: pygame.Surface) -> pygame.Surface:
    return pygame.transform.flip(img, True, False)


def flip_x(img: pygame.Surface) -> pygame.Surface:
    """Horizontally flipped copy of `img` (cached; holds `img` to keep its id alive)."""
    key = id(img)
    hit = _FLIPPED_X.get(key)
    if hit is None or hit[0] is not img:
        hit = _FLIPPED_X[key] = (img, hd.derive(_mirror(img), img, _mirror))
    return hit[1]


def _content_bottom(img: pygame.Surface) -> int:
    """Rows from the top of `img` down to below its lowest drawn pixel
    (cached; frames live as long as the game, so id() is a stable key)."""
    bottom = _CONTENT_BOTTOMS.get(id(img))
    if bottom is None:
        box = img.get_bounding_rect()
        bottom = _CONTENT_BOTTOMS[id(img)] = box.bottom if box.h else img.get_height()
    return bottom


def afterimage(img: pygame.Surface, alpha: int) -> pygame.Surface:
    """`img` stretched like the dashing ninja, at `alpha`, as a true RGBA
    surface. (Scaling a colorkeyed display-format frame directly gives a
    surface whose alpha bytes are junk: the whole box shows.) Cached per
    frame and alpha; frames live as long as the game, so id() is a stable key."""
    key = (id(img), alpha)
    out = _AFTERIMAGES.get(key)
    if out is None:
        size = (round(img.get_width() * DASH_STRETCH[0]), round(img.get_height() * DASH_STRETCH[1]))

        def ghost(picture: pygame.Surface, k: int = hd.DENSITY) -> pygame.Surface:
            rgba = pygame.Surface(picture.get_size(), pygame.SRCALPHA)
            rgba.blit(picture, (0, 0))  # the colorkey leaves the rest clear
            made = pygame.transform.scale(rgba, (size[0] * k, size[1] * k))
            made.fill((255, 255, 255, alpha), special_flags=pygame.BLEND_RGBA_MULT)
            return made

        out = _AFTERIMAGES[key] = hd.derive(ghost(img, 1), img, ghost)
    return out


# Frames an enemy shows its shoot animation after firing (4 images of 6,
# tools/gen_enemy_art.py); the thrower stands this long (THROW_PAUSE)
SHOT_POSE_FRAMES = 24


class Enemy(PhysicsEntity):
    def __init__(
        self,
        game,
        pos,
        size=(15, 8),
        id=0,
        services: ServiceContainer | None = None,
        policy: str | None = None,
        kind=None,
    ):
        """`kind`: an EnemyKind or its name (scripts/enemy_kinds.py, default the
        gunner); `policy` overrides the kind's behavior by name."""
        self.kind = get_kind(kind)  # before set_action picks the kind's animation
        super().__init__(game, "enemy", pos, size, id, services=services)
        self.walking = 0  # gunner: frames left of the current walk
        self.cooldown = 0  # turret: frames to the next shot; jumper: to the next hop; gunner: post-shot delay
        self.awake = False  # chaser: hunting the player; turret/gunner: locked on
        self.since_shot = CLUSTER_HOLD  # frames since this enemy last fired
        self.spawn = tuple(pos)  # where the level put it
        self.pays = True  # a coin when defeated: once per run (Game._load_level)
        self.home = self.pos[0]  # thrower/chaser: spawn anchor to pace/return around
        self.pause = 0  # thrower: frames it stands after a throw
        self.aim_timer = 0  # gunner: telegraph frames before firing
        self.idle_wait = 0  # gunner: bounded pause between patrol walks
        self.edge_wait = 0  # chaser: frames stuck at an edge before retreating home
        self.returning = False  # chaser: walking calmly back toward home
        self.turn_lock = 0  # prevents rapid flipping when boxed onto a 1-tile ledge
        self.hit_flash: int = 0  # cosmetic hit-flash frames (never serialized)
        self.policy = PolicyService.get(policy or self.kind.policy)

    def set_action(self, action):
        if action != self.action:
            self.action = action
            assets = self.game.assets
            # the kind's own animation, else the default enemy's; a kind
            # without an alert or shoot animation shows its idle one
            for key in (f"enemy/{self.kind.name}/{action}", f"enemy/{self.kind.name}/idle", f"enemy/{action}"):
                if key in assets:
                    break
            else:
                key = "enemy/idle"
            self.animation = assets[key].copy()

    def update(self, tilemap, movement=(0, 0)):
        if self.hit_flash > 0:
            self.hit_flash -= 1
        prev_aim = self.aim_timer
        prev_cd = self.cooldown
        prev_awake = self.awake
        # Delegate behavior to policy
        decision = self.policy.decide(self, self.game)

        # Acoustic pre-shot glint/charge telegraph (cosmetic only; never touches RNG or AI)
        if self.kind.armed and getattr(self.game, "replaying", False) is not True:
            telegraph = False
            if self.kind.name == "gunner":
                telegraph = self.aim_timer == 18 and prev_aim != 18
            elif self.kind.name == "turret":
                telegraph = self.awake and self.cooldown == 18 and (prev_cd != 18 or not prev_awake)
            elif self.kind.name == "thrower":
                telegraph = self.awake and self.cooldown == 14 and prev_cd > 14
            if telegraph:
                from scripts.audio_service import earshot_volume

                volume = earshot_volume(self.game, self.pos)
                if volume > 0.0:
                    if self.services:
                        self.services.play("enemy_telegraph", volume=volume)
                    elif getattr(self.game, "audio", None) is not None:
                        self.game.audio.play("enemy_telegraph", volume=volume)

        # Apply movement intent
        intent_movement = decision.get("movement", (0, 0))
        # Combine with external movement (if any) or replace?
        # Usually update's movement arg is external forces.
        combined_movement = (movement[0] + intent_movement[0], movement[1] + intent_movement[1])

        # Apply jump intent
        if decision.get("jump") and (self.collisions["down"] or decision.get("jump_velocity")):
            self.velocity[1] = decision.get("jump_velocity", JUMP_VELOCITY)
            if self.kind.hop_period and getattr(self.game, "replaying", False) is not True:
                self._hop_sound()

        self.since_shot += 1

        # Apply shooting intent
        shoot_dir = decision.get("shoot_direction", 0) if decision.get("shoot") else 0
        if shoot_dir != 0 and self.kind.armed:
            if self.services:
                self.services.play("shoot")
            else:
                self.game.audio.play("shoot")
            self.since_shot = 0
            # Spawn just past the gun barrel, clear of the enemy's own hitbox
            spawn_x = self.rect().centerx + (8 if shoot_dir > 0 else -8)
            (self.services.projectiles.spawn if self.services else self.game.projectiles.spawn)(
                spawn_x,
                self.rect().centery,
                shoot_dir * self.kind.bullet_speed,
                "enemy",
                max_range=self.kind.max_range,
            )

        # A thrown star: an arc (scripts/ai/behaviors.py, throw_velocity)
        throw = decision.get("throw")
        if throw and self.kind.armed:
            if self.services:
                self.services.play("throw")
            else:
                self.game.audio.play("throw")
            self.since_shot = 0
            vx, vy = throw
            r = self.rect()
            (self.services.projectiles.spawn if self.services else self.game.projectiles.spawn)(
                r.centerx + (6 if vx > 0 else -6),
                r.top + 3,
                vx,
                "enemy",
                vy=vy,
                gravity=self.kind.throw_gravity,
                kind="star",
                max_range=self.kind.max_range,
            )

        super().update(tilemap, movement=combined_movement)

        # Decay horizontal knockback/spring velocity on enemies and stop on walls
        vx = self.velocity[0]
        if vx != 0:
            if self.collisions["left"] or self.collisions["right"]:
                self.velocity[0] = 0
            elif vx > 0:
                self.velocity[0] = max(vx - HORIZONTAL_FRICTION, 0)
            else:
                self.velocity[0] = min(vx + HORIZONTAL_FRICTION, 0)

        hazards = getattr(self.game, "hazards", None)
        if type(hazards) is HazardSystem and hazards._spring_near:
            hazards.check_springs(self, self.game)

        if combined_movement[0] != 0:
            self.set_action("run")
        elif self.since_shot < SHOT_POSE_FRAMES:  # recoil, a throw's follow-through
            self.set_action("shoot")
        elif self.awake:  # turret with the player in sight, chaser awake but held up
            self.set_action("alert")
        else:
            self.set_action("idle")

        # Dash kill & projectile collision checks
        if abs(self.game.player.dashing) >= DASH_MIN_ACTIVE_ABS:
            if self.rect().colliderect(self.game.player.rect()):
                self.die(self.game.player)
                return True

    def _hop_sound(self) -> None:
        """A hopper's hop, heard only around the player (audio_service.earshot_volume)."""
        from scripts.audio_service import earshot_volume

        volume = earshot_volume(self.game, self.pos)
        if volume > 0.0:
            if self.services:
                self.services.play("enemy_hop", volume=volume)
            elif getattr(self.game, "audio", None) is not None:
                self.game.audio.play("enemy_hop", volume=volume)

    def die(self, killer=None, sound: str = "hit") -> None:
        """Effects and the coin of a kill (a dash or a stomp); the caller
        takes the enemy out of game.enemies. The picture holds a moment
        (hit-stop, GameState.update) so the kill lands."""
        rng = RNGService.get()
        self.game.screenshake = max(16, self.game.screenshake)
        self.game.hitstop = max(HITSTOP_KILL_FRAMES, getattr(self.game, "hitstop", 0))
        if self.services:
            self.services.play_combo(sound, group="kill")
        else:
            play_combo = getattr(self.game.audio, "play_combo", None)
            if callable(play_combo):
                play_combo(sound, group="kill")
            else:
                self.game.audio.play(sound)
        # Multiplayer servers credit the killing player; single player
        # falls back to the global coin counter.
        award = getattr(self.game, "award_coin", None)
        if award:
            award(getattr(killer, "id", None))
        elif self.pays:
            self.game.cm.coins += 1
        spawn_hit_sparks(self.game, self.rect().center)
        self.game.sparks.append(Spark(self.rect().center, 0, 5 + rng.random()))
        self.game.sparks.append(Spark(self.rect().center, math.pi, 5 + rng.random()))
        kv = getattr(killer, "velocity", None)
        if kv is not None and len(kv) >= 2 and (kv[0] != 0 or kv[1] != 0):
            impact_vel = (float(kv[0]), float(kv[1]))
        else:
            dashing = getattr(killer, "dashing", 0)
            if abs(dashing) >= DASH_MIN_ACTIVE_ABS:
                impact_vel = (float(DASH_SPEED if dashing > 0 else -DASH_SPEED), 0.0)
            else:
                impact_vel = (0.0, 0.0)
        emit_enemy_death_fx(self.game, self, impact_vel=impact_vel)
        from scripts.world_feedback import GOLD, emit_popup

        if award or self.pays:
            emit_popup(self.game, "+1", (self.rect().centerx, self.rect().top - 2), GOLD)

    # Collision with player projectiles handled centrally in ProjectileSystem.update

    def render(self, surf, offset=(0, 0)):
        get_size = getattr(surf, "get_size", None)
        if get_size is not None:
            sw, sh = get_size()
            sx = self.pos[0] - offset[0]
            sy = self.pos[1] - offset[1]
            if sx < -32 or sy < -32 or sx > sw + 32 or sy > sh + 32:
                return
        if self.hit_flash > 0:
            img = self.animation.img()
            surf.blit(white_silhouette(img, self.flip), self.sprite_pos(img, offset))
            if not self.kind.armed:
                return
            if self.kind.projectile == "star":
                star = self.game.assets.get("star") if hasattr(self.game.assets, "get") else None
                if star is not None and not self.pause:
                    hx = self.rect().centerx + (-6 if self.flip else 6) - star.get_width() // 2
                    surf.blit(white_silhouette(star, False), (hx - offset[0], self.rect().top - 2 - offset[1]))
                return
            gun = self.game.assets["gun"]
            if self.flip:
                surf.blit(
                    white_silhouette(gun, True),
                    (
                        self.rect().centerx - 4 - gun.get_width() - offset[0],
                        self.rect().centery - offset[1],
                    ),
                )
            else:
                surf.blit(
                    white_silhouette(gun, False),
                    (self.rect().centerx + 4 - offset[0], self.rect().centery - offset[1]),
                )
            return

        super().render(surf, offset=offset)

        if not self.kind.armed:
            return
        if self.kind.projectile == "star":
            # a star in the raised hand, ready to throw (gone for the follow-through)
            star = self.game.assets.get("star") if hasattr(self.game.assets, "get") else None
            if star is not None and not self.pause:
                hx = self.rect().centerx + (-6 if self.flip else 6) - star.get_width() // 2
                surf.blit(star, (hx - offset[0], self.rect().top - 2 - offset[1]))
            return
        gun = self.game.assets["gun"]
        r = self.rect()
        if self.flip:
            surf.blit(
                flip_x(gun),
                (
                    r.centerx - 4 - gun.get_width() - offset[0],
                    r.centery - offset[1],
                ),
            )
        else:
            surf.blit(
                gun,
                (r.centerx + 4 - offset[0], r.centery - offset[1]),
            )


class Player(PhysicsEntity):
    def __init__(
        self,
        game,
        pos,
        size,
        id,
        lives,
        respawn_pos,
        services: ServiceContainer | None = None,
    ):
        """Player entity.

        Parameter 'lives' replaces legacy 'lifes'.
        Internally we migrate to the proper English term 'lives'.
        Legacy attribute 'lifes' provided as property alias for old references.
        """
        self.skin = 0
        super().__init__(game, "player", pos, size, id, services=services)
        self.air_time = 0
        self.jumps = 1
        self.wall_slide = False
        self.kick_side = 0  # the first wall kick (scripts/wall_kick.py): its side (0 = the walls are fresh) ...
        self.kick_y = 0  # ... and its height
        self.carried = 0.0  # the trial: a drum's throw goes on sideways at this speed
        self.dashing = 0
        # Store canonical field _lives and expose property alias.
        self._lives = lives
        self.respawn_pos = respawn_pos
        self.shoot_cooldown = 10
        # Multiplayer: this player's unlocks and upgrade levels (scripts/weapons/armory.py);
        # None in single player, where the saved game's CollectableManager holds them.
        self.armory = None
        # Temporary run powerups from Item Blocks / Start Pass (Mario rule: lost on hit)
        self.run_weapon: str = "Default"
        self.run_ammo: int = 0
        self.run_gear: str = "None"
        self.run_shield: int = 0
        self.star_timer: int = 0
        self.star_max: int = SUPER_STAR_DURATION_FRAMES
        self.powerup_lost_fx: int = 0
        # Store item state (new game elements)
        self.air_jumps = 0  # extra air jumps left (moon boots)
        self.slash_timer = 0  # frames the sword slash VFX stays visible
        self.grapple_point = None  # active grapple anchor [x, y] or None
        self.grapple_frames = 0  # frames spent in current pull (safety timeout)
        self.shield_ready = False  # armed shield charge absorbs next hit
        self.shield_rearm = 0  # frames until next charge arms
        # Looks only (scripts/item_fx.py): frame count and animation timers
        self.fx_tick = 0
        self.fire_fx = 0  # frames left of the weapon's fire animation
        self.fire_fx_kind = None  # weapon it runs for
        self.grapple_whiff = False  # the last hook found nothing to bite
        self.shield_break_fx = 0  # frames left of the shield shattering
        self.moon_fx = 0  # frames left of the moon boots' burst
        self.moon_fx_pos = (0, 0)
        self._companion: tuple[float, float] | None = None  # floating charm's position (follows smoothly)
        # Co-op bubble (scripts/bubble.py, multiplayer only)
        self.bubble = False
        self.bubble_age = 0  # ticks since it formed
        self.bubble_push = 0  # ticks left of a push toward the teammate
        # Water world
        self.breath = BREATH_FRAMES  # frames left before drowning, full while the head is dry
        self.invulnerable = 0  # frames left blinking after a hit, nothing hits meanwhile (take_hit)
        self.swim_cooldown = 0  # frames until the next swim stroke
        # Game feel (looks and sound only)
        self.jump_kind = "jump"  # the last jump's sound: jump, wall_jump, double_jump or swim
        self.squash = 0  # frames left of a squash or stretch (squash_scale)
        self.squash_amount = 0.0  # > 0 wide and flat (landing), < 0 tall and thin (take-off)
        self.spin = 0  # frames left of an air jump's flip (sprite_angle)
        self.spin_dir = 1  # 1 clockwise (flying right), -1 counter-clockwise
        # Roll (down key): looks only, the ninja moves as it would running
        self.rolling = False
        self.roll_angle = 0.0  # degrees turned so far (distance rolled, or time in the air)
        self.roll_dir = 1  # 1 rolling right, -1 left
        # Dash afterimages: (tick, x, y, frame, flip) of the ticks dashed
        # through, sampled while drawing (render only, see _sample_trail)
        self._trail: list[tuple[int, float, float, pygame.Surface, bool]] = []
        self._trail_tick: int | None = None

    # Sounds and dust are for the ninja on screen: not for the replay ghost
    # (GhostPlayer), nor while a multiplayer client predicts (it re-runs ticks)
    FEEDBACK = True

    def feedback(self) -> bool:
        return self.FEEDBACK and getattr(self.game, "replaying", False) is not True

    def _sfx(self, name: str, volume: float = 1.0) -> None:
        if not self.feedback():
            return
        audio = self.services.audio if self.services else getattr(self.game, "audio", None)
        if audio is None:
            return
        if volume == 1.0:
            audio.play(name)
        else:
            audio.play(name, volume=volume)

    def _step_sfx(self, tilemap) -> str:
        """The footstep for the ground under the ninja."""
        from scripts.audio_service import surface_step_sfx

        r = self.rect()
        boss = getattr(self.game, "boss", None)
        if boss is not None and boss.arena.collidepoint(r.center):
            return boss.step_sfx  # his hall's floor, painted over plain tiles
        tile = tilemap.solid_check((r.centerx, r.bottom + 2))
        return surface_step_sfx(tile.get("type") if isinstance(tile, dict) else None)

    def _squash(self, amount: float) -> None:
        self.squash = SQUASH_FRAMES
        self.squash_amount = amount

    def dash_active(self) -> bool:
        return abs(self.dashing) > DASH_MIN_ACTIVE_ABS

    def in_free_air(self) -> bool:
        """Jumping or falling: not on the ground, a wall, in water or a dash."""
        return (
            self.air_time > 4
            and self.water is None
            and not self.wall_slide
            and not self.collisions.get("down")
            and not self.dash_active()
            and self.grapple_point is None
        )

    def air_stretch(self) -> float:
        """Squash amount the arc adds in the air (> 0 wide, < 0 thin): wide at
        the apex, thinner while rising, thinnest falling at full speed."""
        if not self.in_free_air():
            return 0.0
        vy = self.velocity[1]
        if vy < 0:
            t = min(1.0, -vy / -JUMP_VELOCITY)
            return AIR_APEX_WIDE - (AIR_APEX_WIDE + AIR_RISE_THIN) * t
        t = min(1.0, vy / MAX_FALL_SPEED)
        return AIR_APEX_WIDE - (AIR_APEX_WIDE + AIR_FALL_THIN) * t

    def squash_scale(self) -> tuple[float, float]:
        if self.rolling:
            return (1.0, 1.0)
        if self.dash_active():
            return DASH_STRETCH
        k = self.air_stretch()
        if self.squash:
            k += self.squash_amount * (self.squash / SQUASH_FRAMES) ** 1.5
        if not k:
            return (1.0, 1.0)
        return (1.0 + k, 1.0 - k)

    def _start_spin(self) -> None:
        self.spin = SPIN_FRAMES
        if self.velocity[0]:
            self.spin_dir = 1 if self.velocity[0] > 0 else -1
        else:
            self.spin_dir = -1 if self.flip else 1

    def sprite_angle(self) -> float:
        """An air jump: one forward flip over SPIN_FRAMES, fast off the
        jump, settling upright at the top of the arc (ease-out)."""
        if not self.spin or not self.in_free_air():
            return 0.0
        t = 1 - self.spin / SPIN_FRAMES
        return 360.0 * (1 - (1 - t) ** 2) * self.spin_dir

    def roll(self) -> bool:
        """Down key: a forward roll, the tucked ninja turning over once (head
        down over the shoulder, the pulled-in legs following). Looks only:
        the ninja keeps its speed and hitbox. On the ground the turn follows
        the distance covered (ROLL_TURN_PX a turn), so it needs the ninja
        running; in the air it is a tucked flip over ROLL_AIR_FRAMES that
        rolls on along the ground if it lands first."""
        if self.water is not None or self.dash_active() or self.rolling or self.wall_slide:
            return False
        direction = self.last_movement[0] if self.last_movement else 0
        if self.air_time > 4:
            self._start_roll(direction or (-1 if self.flip else 1), in_air=True)
            return True
        if not direction:
            return False  # standing: a roll on the spot would be a spin
        self._start_roll(direction)
        return True

    def cheer(self) -> None:
        """The flag is reached: a somersault on the spot (GameState, after the run is over)."""
        self.velocity = [0, CHEER_VELOCITY]
        self.air_time = 5
        self.collisions["down"] = False
        self._squash(-JUMP_STRETCH)
        self._start_spin()
        self._sfx("double_jump")
        if self.feedback():
            dust.takeoff(self.game, self.rect().midbottom)

    def _start_roll(self, direction: float, in_air: bool = False) -> None:
        self.rolling = True
        self.roll_angle = 0.0
        self.roll_dir = 1 if direction > 0 else -1
        self.spin = 0
        if not in_air:
            self._sfx("land", 0.3)
            if self.feedback():
                dust.takeoff(self.game, self.rect().midbottom)

    def _advance_roll(self, dx: float) -> None:
        """Turn on by this tick's distance (on the ground) or time (in the
        air); stop after one turn, or when the ninja stops or turns on the
        ground, grabs a wall, swims or dashes."""
        if not self.rolling:
            return
        if self.wall_slide or self.water is not None or self.dash_active():
            self.rolling = False
            return
        before = self.roll_angle
        on_ground = self.air_time <= 4
        if not on_ground:
            self.roll_angle += 360 / ROLL_AIR_FRAMES
        elif dx * self.roll_dir <= 0:
            self.rolling = False
            return
        else:
            self.roll_angle += abs(dx) * 360 / ROLL_TURN_PX
        if self.roll_angle >= 360:
            self.rolling = False
            if on_ground:
                self._squash(ROLL_END_SQUASH)  # springs up out of the roll
        elif on_ground and int(self.roll_angle // 90) > int(before // 90) and self.feedback():
            dust.roll_puff(self.game, self.rect().midbottom, -self.roll_dir)  # a puff each quarter turn

    def sprite_pos(self, img, offset=(0, 0), pos=None):
        """Roll frames are the tuck turned about its middle (square frames):
        on the ground the lowest pixel of each touches the ground, so the
        body rolls over it; in the air the middle stays where the tuck's is."""
        if self.action != "roll":
            return super().sprite_pos(img, offset, pos)
        px, py = self.pos if pos is None else pos
        ground = py + self.size[1]
        touching = img if self.air_time <= 4 else self.animation.images[0]
        return (
            px - offset[0] + (self.size[0] - img.get_width()) // 2,
            ground - offset[1] - _content_bottom(touching),
        )

    def _land(self, fall_speed: float) -> None:
        """Squash, dust and a thump, all the stronger the faster the fall."""
        strength = min(1.0, max(0.0, (fall_speed - 0.5) / (MAX_FALL_SPEED - 0.5)))
        self._squash(LAND_SQUASH_MIN + (LAND_SQUASH_MAX - LAND_SQUASH_MIN) * strength)
        self._sfx("land", 0.35 + 0.65 * strength)
        if self.feedback():
            dust.landing(self.game, self.rect().midbottom, strength)

    # --- New canonical attribute ---
    @property
    def lives(self):  # noqa: D401 simple property
        return self._lives

    @lives.setter
    def lives(self, value):
        self._lives = value

    # --- Backward compatibility alias (will be removed in later iteration) ---
    @property
    def lifes(self):  # type: ignore[override]
        return self._lives

    @lifes.setter
    def lifes(self, value):  # type: ignore[override]
        self._lives = value

    def shoot(self):
        from scripts.weapons import WEAPON_KEYS, equipped_weapon, get_weapon  # local import to avoid circulars

        name = equipped_weapon(self)
        weapon = get_weapon(WEAPON_KEYS.get(name, "none"))
        result = weapon.fire(self)
        if result is not None and name in item_fx.FIRE_FRAMES:
            self.fire_fx_kind = name
            self.fire_fx = item_fx.FIRE_FRAMES[name]
            self.grapple_whiff = name == "Grapple Hook" and not result.spawned
        return result

    # --- Run powerup & gear helpers ------------------------------------------
    def _upgrade_level(self, name: str) -> int:
        armory = getattr(self, "armory", None)
        if armory is not None:
            return armory.level(name)
        cm_obj = getattr(self.game, "cm", None)
        get_lv = getattr(cm_obj, "get_level", None)
        if callable(get_lv):
            return max(1, int(get_lv(name) or 1))
        return 1

    def grant_run_weapon(self, name: str, charges: int | None = None) -> int:
        """Equip a temporary in-level weapon (from an Item Block or Start Pass)."""
        if name not in cm.WEAPONS or name == "Default":
            self.run_weapon = "Default"
            self.run_ammo = 0
            return 0
        lv = self._upgrade_level(name)
        if charges is None:
            if name == "Gun":
                charges = GUN_PICKUP_AMMO + 2 * (lv - 1)
            elif name == "Rifle":
                charges = RIFLE_PICKUP_AMMO + (lv - 1)
            elif name == "Ninja Stars":
                charges = STAR_PICKUP_COUNT + (3 if lv == 2 else (7 if lv >= 3 else 0))
            else:
                charges = 0
        if self.run_weapon == name and charges > 0:
            self.run_ammo += charges
        else:
            self.run_weapon = name
            self.run_ammo = charges
            self.grapple_point = None
        return self.run_ammo

    def grant_run_gear(self, name: str) -> None:
        """Equip temporary run gear (Shield, Moon Boots, Coin Magnet) for this run."""
        if name == "Shield":
            lv = self._upgrade_level("Shield")
            add = 2 if lv >= 3 else 1
            self.run_shield = min(3, self.run_shield + add)
            self.shield_ready = True
            self.shield_rearm = 0
            if self.run_gear == "None":
                self.run_gear = "Shield"
        elif name in ("Moon Boots", "Coin Magnet", "Lucky Charm"):
            self.run_gear = name
            if name == "Moon Boots":
                self.air_jumps = self._max_air_jumps()

    def grant_super_star(self) -> int:
        """Activate timed Super Star invulnerability + speed + contact kills."""
        lv = self._upgrade_level("Super Star")
        dur = SUPER_STAR_DURATION_FRAMES + SUPER_STAR_UPGRADE_BONUS_FRAMES * (lv - 1)
        self.star_timer = dur
        self.star_max = dur
        return dur

    def clear_run_powerups(self) -> None:
        """Reset all temporary run powerups back to base ninja."""
        self.run_weapon = "Default"
        self.run_ammo = 0
        self.run_gear = "None"
        self.run_shield = 0
        self.shield_ready = False
        self.shield_rearm = 0
        self.star_timer = 0
        self.grapple_point = None

    def _max_air_jumps(self) -> int:
        return 2 if self._upgrade_level("Moon Boots") >= 3 else 1

    def _gear_inventory(self):
        """The run powerup adapter (what gear the player holds right now)."""
        from scripts.weapons.base import RunInventory

        return RunInventory(self)

    def gear_name(self) -> str:
        if self.run_shield > 0 and self.run_gear == "None":
            return "Shield"
        return self.run_gear

    def absorb_hit(self) -> bool:
        """Consume an armed shield charge instead of a life. Returns True if absorbed."""
        inv = self._gear_inventory()
        if not self.shield_ready or inv is None or getattr(inv, "shield", 0) <= 0:
            return False
        inv.shield -= 1
        self.shield_ready = False
        lv = self._upgrade_level("Shield")
        rearm_frames = 360 if lv >= 2 else SHIELD_REARM_FRAMES
        self.shield_rearm = rearm_frames
        if self.run_shield <= 0 and self.run_gear == "Shield":
            self.run_gear = "None"
        self.shield_break_fx = item_fx.SHIELD_BREAK_FRAMES
        spawn_hit_sparks(self.game, self.rect().center)
        from scripts.world_feedback import BIG_LIFE, CYAN, emit_popup

        emit_popup(self.game, "BLOCKED", (self.rect().centerx, self.rect().top - 4), CYAN, life=BIG_LIFE)
        return True

    def _lose_run_powerup(self) -> str | None:
        """Mario lose-on-hit rule: taking damage strips an active run weapon
        (or utility gear) instead of costing a life. Returns what was lost, or None."""
        from scripts.world_feedback import AMBER, BIG_LIFE, emit_popup

        if self.run_weapon != "Default":
            lost = self.run_weapon
            self.run_weapon = "Default"
            self.run_ammo = 0
            self.grapple_point = None
            self.powerup_lost_fx = POWERUP_LOST_FX_FRAMES
            emit_popup(
                self.game,
                f"{lost.upper()} LOST!",
                (self.rect().centerx, self.rect().top - 4),
                AMBER,
                life=BIG_LIFE,
            )
            return lost
        if self.run_gear in ("Moon Boots", "Coin Magnet"):
            lost = self.run_gear
            self.run_gear = "None"
            self.air_jumps = 0
            self.powerup_lost_fx = POWERUP_LOST_FX_FRAMES
            emit_popup(
                self.game,
                f"{lost.upper()} LOST!",
                (self.rect().centerx, self.rect().top - 4),
                AMBER,
                life=BIG_LIFE,
            )
            return lost
        return None

    def touch_damage(self) -> "tuple[str, float] | None":
        """What hurts the player where they stand this frame and where it is:
        (cause, x) with cause "spikes" or "flame" (scripts/hazards.py) or
        "enemy" (a kind that hurts on touch, unless the player dashes through
        it, which kills the enemy, or stands in a safe zone), or None."""
        rect = self.rect()
        hazards = getattr(self.game, "hazards", None)
        if isinstance(hazards, HazardSystem):
            touch = hazards.touching(rect)
            if touch:
                return touch[0], touch[1].centerx
        if (
            abs(self.dashing) < DASH_MIN_ACTIVE_ABS
            and getattr(self.game, "predicting", False) is not True
            and not player_safe(self.game, self)
        ):
            enemies = getattr(self.game, "enemies", None)
            if isinstance(enemies, list) and enemies:
                rl = rect.left
                rt = rect.top
                rr = rect.right
                rb = rect.bottom
                for enemy in enemies:
                    ep = enemy.pos
                    es = enemy.size
                    ex = ep[0]
                    if ex >= rr or ex + es[0] <= rl:
                        continue
                    ey = ep[1]
                    if ey >= rb or ey + es[1] <= rt:
                        continue
                    kind = getattr(enemy, "kind", None)
                    if getattr(enemy, "stomped", False) is True:
                        continue  # the client's copy of an enemy it just stomped
                    if getattr(kind, "contact", False) is True:
                        er = enemy.rect()
                        if er.colliderect(rect):
                            return "enemy", er.centerx
        return None

    def stomp(self, prev_bottom: float) -> bool:
        """Kill every enemy the player lands on this frame and bounce up.

        Landing on means: moving down and the feet were above the enemy's
        head (STOMP_MARGIN of slack) before this frame's step, now they are
        inside it. Any kind dies so, the ones that hurt on touch too (the
        stomp comes before Player.touch_damage). A game that only predicts
        (the multiplayer client, game.predicting) bounces but leaves the
        kill to the server; the enemy is marked so it does not hurt meanwhile.
        """
        enemies = getattr(self.game, "enemies", None)
        if not isinstance(enemies, list) or not enemies or self.water is not None:
            return False
        rect = self.rect()
        if rect.bottom <= prev_bottom and self.velocity[1] <= 0:
            return False  # not coming down
        rl = rect.left
        rt = rect.top
        rr = rect.right
        rb = rect.bottom
        stomped = None
        for e in enemies:
            if getattr(e, "stomped", False) is True:
                continue
            ep = e.pos
            es = e.size
            ex = ep[0]
            if ex >= rr or ex + es[0] <= rl:
                continue
            ey = ep[1]
            if ey >= rb or ey + es[1] <= rt:
                continue
            er = e.rect()
            if prev_bottom <= er.top + STOMP_MARGIN and er.colliderect(rect):
                if stomped is None:
                    stomped = [e]
                else:
                    stomped.append(e)
        if not stomped:
            return False
        predicting = getattr(self.game, "predicting", False) is True
        for enemy in stomped:
            if predicting:
                enemy.stomped = True
            else:
                enemy.die(self, sound="stomp")
                enemies.remove(enemy)
        self.velocity[1] = STOMP_BOUNCE_VELOCITY
        self.kick_side = 0
        self.air_time = 5  # in the air, as after a jump
        self._squash(-JUMP_STRETCH)
        return True

    def take_hit(self, cause: str, source_x: float | None = None) -> bool:
        """A hit costs a life — unless Super Star is active (immune), an armed
        shield blocks it, or in single player an active run powerup absorbs the
        hit and breaks (Mario lose-on-hit rule). Then the player blinks
        HIT_INVULNERABLE_FRAMES long and nothing hits them."""
        if self.invulnerable > 0 or self.star_timer > 0:
            return False
        absorbed = self.absorb_hit()
        lost_powerup = None if absorbed else self._lose_run_powerup()
        protected = absorbed or (lost_powerup is not None)
        if not protected:
            self.lives -= 1
        record_hit(self.game, self, protected, cause)
        self.invulnerable = HIT_INVULNERABLE_FRAMES
        if source_x is not None:
            away = 1 if self.rect().centerx >= source_x else -1
            self.velocity[0] = away * HIT_KNOCKBACK_X
            self.velocity[1] = HIT_KNOCKBACK_Y
            self.dashing = 0
            self.grapple_point = None
        if not absorbed:
            spawn_hit_sparks(self.game, self.rect().center)
        audio = self.services.audio if self.services else getattr(self.game, "audio", None)
        if audio is not None:
            audio.play("hurt")
            reset_combo = getattr(audio, "reset_combo", None)
            if callable(reset_combo):
                reset_combo("kill")
        self.game.screenshake = max(16, getattr(self.game, "screenshake", 0))
        self.game.hitstop = max(HITSTOP_HIT_FRAMES, getattr(self.game, "hitstop", 0))
        return True

    def head_in_water(self, tilemap) -> bool:
        """True if the player's eyes are under water (breath runs down)."""
        flood = getattr(tilemap, "flood", None)
        if type(flood) is pygame.Rect and flood.collidepoint(self.rect().centerx, self.rect().top + 2):
            return True
        water = getattr(tilemap, "water", None)
        if not water or not isinstance(water, dict):  # dry level (or a stand-in tilemap)
            return False
        r = self.rect()
        return (r.centerx // tilemap.tile_size, (r.top + 2) // tilemap.tile_size) in water

    def update(self, tilemap, movement=(0, 0)):
        # Water at the start position, as PhysicsEntity.update reads it
        head_wet = self.head_in_water(tilemap)

        # Grapple pull: steer velocity toward the anchor; gravity is
        # overwritten each frame while the pull is active.
        if self.grapple_point is not None:
            cx, cy = self.rect().center
            dx = self.grapple_point[0] - cx
            dy = self.grapple_point[1] - cy
            dist = math.hypot(dx, dy)
            if dist > 0:
                self.velocity[0] = dx / dist * GRAPPLE_PULL_SPEED
                self.velocity[1] = dy / dist * GRAPPLE_PULL_SPEED
            self.grapple_frames += 1
            self.kick_side = 0

        prev_bottom = self.rect().bottom
        fall_speed = self.velocity[1]
        airborne = self.air_time > 4  # as the jump animation reads it
        prev_x = self.pos[0]
        # Super Star speed boost on horizontal input
        eff_movement = (movement[0] * SUPER_STAR_SPEED_MULT, movement[1]) if self.star_timer > 0 else movement
        super().update(tilemap, movement=eff_movement)
        if self.water is None and self.velocity[1] > 1 and self.water_flow(tilemap) is not None:
            self._splash()

        # Grapple release: arrival, collision or safety timeout
        if self.grapple_point is not None:
            cx, cy = self.rect().center
            dx = self.grapple_point[0] - cx
            dy = self.grapple_point[1] - cy
            if (
                dx * dx + dy * dy <= GRAPPLE_ARRIVE_DIST**2
                or any(self.collisions.values())
                or self.grapple_frames > GRAPPLE_MAX_FRAMES
            ):
                self.grapple_point = None

        rng = RNGService.get()
        if self.shoot_cooldown > 0:
            self.shoot_cooldown -= 1
        if self.slash_timer > 0:
            self.slash_timer -= 1
        self.fx_tick += 1
        for timer in ("fire_fx", "shield_break_fx", "moon_fx", "powerup_lost_fx"):
            if getattr(self, timer) > 0:
                setattr(self, timer, getattr(self, timer) - 1)
        if self.swim_cooldown > 0:
            self.swim_cooldown -= 1
        if self.squash > 0:
            self.squash -= 1
        if self.spin > 0:
            self.spin -= 1

        # Super Star timed powerup: contact-kills any enemy touched
        if self.star_timer > 0:
            self.star_timer -= 1
            enemies = getattr(self.game, "enemies", None)
            if isinstance(enemies, list):
                prect = self.rect()
                predicting = getattr(self.game, "predicting", False) is True
                bonus_coin = self._upgrade_level("Super Star") >= 3
                for enemy in enemies.copy():
                    if enemy.rect().colliderect(prect):
                        if predicting:
                            enemy.stomped = True
                        else:
                            enemy.die(self, sound="hit")
                            if bonus_coin:
                                award = getattr(self.game, "award_coin", None)
                                if award is not None:  # multiplayer: the player's own score
                                    award(self.id)
                                else:
                                    cm_obj = getattr(self.game, "cm", None)
                                    if cm_obj is not None and enemy.pays:
                                        cm_obj.coins += 1
                            try:
                                enemies.remove(enemy)
                            except ValueError:
                                pass

        # Shield gear: arm a charge after the re-arm delay
        gear_inv = self._gear_inventory()
        has_shield = gear_inv is not None and getattr(gear_inv, "shield", 0) > 0
        if has_shield:
            if not self.shield_ready:
                if self.shield_rearm > 0:
                    self.shield_rearm -= 1
                if self.shield_rearm == 0:
                    self.shield_ready = True
        else:
            self.shield_ready = False

        self.air_time += 1
        if self.water is not None:
            # Swimming: the water holds the player, no fall; under the surface
            # the jumps recharge so the player can leap out once surfaced
            self.air_time = 0
            self.kick_side = 0
            if head_wet:
                self.jumps = 1
                self.air_jumps = self._max_air_jumps()
        if head_wet:
            self.breath -= 1
            if self.breath > 0 and self.breath % BREATH_BUBBLE_FRAMES == 0:
                self._bubbles(1, (self.rect().centerx, self.rect().top + 2))
            if self.breath in BREATH_WARN_FRAMES:
                self._sfx("breath_low")
        else:
            self.breath = BREATH_FRAMES

        # Landing on an enemy kills it; spikes, a flame or an enemy that
        # hurts on touch cost a life (skipped while Super Star is active)
        self.stomp(prev_bottom)
        if self.invulnerable > 0:
            self.invulnerable -= 1
        elif self.star_timer <= 0:
            touch = self.touch_damage()
            if touch:
                self.take_hit(*touch)
        if self.air_time > AIR_TIME_FATAL or self.breath <= 0 or self.fell_out(tilemap):
            if self.fell_out(tilemap):
                set_death_cause(self.game, "fell_out", self)
            elif self.breath <= 0:
                set_death_cause(self.game, "breath", self)
            else:
                set_death_cause(self.game, "air_time", self)
            if not self.game.dead and self.feedback():
                self.game.screenshake = max(16, self.game.screenshake)
                # Duck audio on death impact
                audio = self.services.audio if self.services else getattr(self.game, "audio", None)
                if audio is not None and hasattr(audio, "trigger_ducking"):
                    audio.trigger_ducking(intensity=0.2)
            self.game.dead += 1

        if not self.game.dead and self.lives > 0:
            hazards = getattr(self.game, "hazards", None)
            if type(hazards) is HazardSystem and hazards._spring_near:
                hazards.check_springs(self, self.game)

        if self.collisions["down"]:
            if airborne and self.water is None and fall_speed >= LAND_FX_MIN_SPEED:
                self._land(fall_speed)
            self.air_time = 0
            self.jumps = 1
            self.kick_side = 0
            self.air_jumps = self._max_air_jumps()  # moon boots double jump recharges on landing
            self.spin = 0

        self.wall_slide = False
        if (self.collisions["right"] or self.collisions["left"]) and self.air_time > 4:
            self.wall_slide = True
            self.spin = 0
            # The wall holds the player: still airborne, but a slide is no fall
            # toward AIR_TIME_FATAL (the count starts over on leaving the wall)
            self.air_time = 5
            self.velocity[1] = min(self.velocity[1], WALL_SLIDE_MAX_SPEED)
            if self.collisions["right"]:
                self.flip = False
            else:
                self.flip = True
            if self.kick_side != (-1 if self.flip else 1):
                self.kick_side = 0
            self.set_action("wall_slide")

        self._advance_roll(self.pos[0] - prev_x)

        if not self.wall_slide:
            if self.water is not None and not self.collisions["down"]:
                self.set_action("swim")
            elif self.dash_active():
                self.set_action("dash")
            elif self.rolling:
                self.set_action("roll")
                # The frame for how far the ninja has turned (one per step of the turn)
                steps = len(self.animation.images)
                self.animation.frame = int(self.roll_angle * steps / 360) % steps * self.animation.img_duration
            elif self.air_time > 4:
                # Rising: the jump pose; past the top of the arc: falling
                self.set_action("jump" if self.velocity[1] < 0 else "fall")
            elif movement[0] != 0:
                self.set_action("run")
            else:
                self.set_action("idle")

        # A footstep in the very pictures of the run where a foot comes down (cosmetic only)
        if (
            self.action == "run"
            and self.water is None
            and self.animation.frame % self.animation.img_duration == 0
            and self.animation.frame // self.animation.img_duration in RUN_CONTACTS
            and self.feedback()
        ):
            self._sfx(self._step_sfx(tilemap))

        # The dash used to throw a burst of particles at its start and end
        # and one every tick between. It shows its path with afterimages
        # now (render_trail) and kicks up dust; the RNG draws of those
        # particles stay, so recorded runs replay the same.
        if abs(self.dashing) in {DASH_DURATION_FRAMES, DASH_MIN_ACTIVE_ABS}:
            for _ in range(20):
                rng.random(), rng.random(), rng.randint(0, 7)
        if abs(self.dashing) == DASH_DURATION_FRAMES and self.feedback():
            back = -1 if self.dashing > 0 else 1
            if self.air_time <= 4:  # on the ground: the feet kick it up
                dust.dash_kick(self.game, self.rect().midbottom, back)
            elif self.water is None:  # in the air: a cloud where it pushed off
                dust.dash_burst(self.game, self.rect().center, back)
        if self.dashing > 0:
            self.dashing = max(0, self.dashing - 1)
        if self.dashing < 0:
            self.dashing = min(0, self.dashing + 1)
        if abs(self.dashing) > DASH_MIN_ACTIVE_ABS:
            self.velocity[0] = (
                abs(self.dashing) / self.dashing * (DASH_SPEED if self.water is None else WATER_DASH_SPEED)
            )
            if abs(self.dashing) == DASH_DECEL_TRIGGER_FRAME:
                self.velocity[0] *= 0.1
            rng.random(), rng.randint(0, 7)

        if self.carried:
            if self.in_free_air() and not (self.collisions["left"] or self.collisions["right"]):
                if self.velocity[0] == self.carried and self.velocity[1] < MAX_FALL_SPEED:
                    return  # the throw ends where the fall is at its fastest, and a dash or a hit ends it
            self.carried = 0.0
        if self.velocity[0] > 0:
            self.velocity[0] = max(self.velocity[0] - HORIZONTAL_FRICTION, 0)
        else:
            self.velocity[0] = min(self.velocity[0] + HORIZONTAL_FRICTION, 0)

    def _bubbles(self, count, pos):
        rng = RNGService.get()
        for _ in range(count):
            self.game.particles.append(
                Particle(
                    self.game,
                    "bubble",
                    (pos[0] + rng.random() * 6 - 3, pos[1]),
                    velocity=[rng.random() * 0.4 - 0.2, -0.4 - rng.random() * 0.4],
                    frame=rng.randint(0, 6),
                )
            )

    def _splash(self):
        """Spray where the player plunges into water."""
        self._sfx("splash")
        rng = RNGService.get()
        for _ in range(8):
            angle = math.pi + rng.random() * math.pi  # upward half
            speed = rng.random() * 1.2 + 0.6
            self.game.particles.append(
                Particle(
                    self.game,
                    "drop",
                    self.rect().midtop,
                    velocity=[math.cos(angle) * speed, math.sin(angle) * speed],
                    frame=rng.randint(0, 7),
                )
            )

    def render_breath(self, surf, offset=(0, 0)):
        """Breath meter over the head while it runs down: one bubble per sixth."""
        if self.breath >= BREATH_FRAMES or self.lives <= 0:
            return
        count = -(-self.breath * 6 // BREATH_FRAMES)  # ceil
        icon = self.game.assets.get("breath-low" if count <= 2 else "breath")
        if icon is None:
            return
        step = icon.get_width() + 1
        x = self.rect().centerx - (6 * step - 1) // 2 - offset[0]
        y = self.rect().top - icon.get_height() - 6 - offset[1]
        for i in range(count):
            surf.blit(icon, (x + i * step, y))

    # Weapon in hand: weapon display name -> ownership attr
    _HELD_WEAPON_ATTRS = {
        "Gun": "gun",
        "Rifle": "rifle",
        "Sword": "sword",
        "Grapple Hook": "grapple_hook",
        "Ninja Stars": "ninja_stars",
    }

    def blink_hidden(self) -> bool:
        """True on the frames a hit player is not drawn (they blink)."""
        inv = self.invulnerable
        return isinstance(inv, int) and inv > 0 and (inv // 4) % 2 == 1

    def _fx_since(self, left: int, total: int):
        """Frames since an animation of `total` frames started (None: over)."""
        return max(0, total - left - 1) if left > 0 else None

    def _owned_gear(self) -> str:
        """The equipped gear if the player owns it, else "None"."""
        name = self.gear_name()
        idef = cm._ITEM_DEFS.get(name)
        inv = self._gear_inventory()
        if idef is None or inv is None or getattr(inv, idef.attr, 0) <= 0:
            return "None"
        return name

    def render(self, surf, offset=(0, 0)):
        if self.blink_hidden():
            return
        ox, oy = int(offset[0]), int(offset[1])
        rect = self.rect().move(-ox, -oy)
        gear = self._owned_gear()
        tick = self.fx_tick

        # Behind the ninja: the floating charm or magnet, the magnet's reach
        if gear in ("Lucky Charm", "Coin Magnet"):
            target = item_fx.companion_spot(rect, self.flip, tick)
            world = (target[0] + ox, target[1] + oy)
            if self._companion is None or abs(self._companion[0] - world[0]) > 40:
                self._companion = world
            else:
                self._companion = (
                    self._companion[0] + (world[0] - self._companion[0]) * 0.2,
                    self._companion[1] + (world[1] - self._companion[1]) * 0.35,
                )
            spot = (self._companion[0] - ox, self._companion[1] - oy)
            if gear == "Coin Magnet":
                self._render_magnet(surf, rect, spot, ox, oy, tick)
            else:
                item_fx.omamori(surf, spot, tick)
        if gear == "Moon Boots" and self.water is None:
            charged = self.air_jumps > 0 and self.air_time > 4
            if charged or self.collisions.get("down"):
                item_fx.boot_glow(surf, rect, tick, charged)

        super().render(surf, offset=offset)
        if gear == "Moon Boots":
            self.blit_sprite(surf, item_fx.boots_overlay(self.animation.img()), offset)

        if not self.sprite_angle() and not self.rolling:  # it would hang beside a turning body
            self._render_held_weapon(surf, rect, tick, ox, oy)

        if gear == "Shield" or self.run_shield > 0:
            gear_inv = self._gear_inventory()
            rearm = 0.0
            lv = self._upgrade_level("Shield")
            rearm_total = 360 if lv >= 2 else SHIELD_REARM_FRAMES
            if (
                not self.shield_ready
                and gear_inv is not None
                and getattr(gear_inv, "shield", 0) > 0
                and self.shield_rearm > 0
            ):
                rearm = 1 - self.shield_rearm / rearm_total
            broke = self._fx_since(self.shield_break_fx, item_fx.SHIELD_BREAK_FRAMES)
            item_fx.shield(surf, rect.center, tick, self.shield_ready, rearm, broke)
        elif self.shield_break_fx:
            broke = self._fx_since(self.shield_break_fx, item_fx.SHIELD_BREAK_FRAMES)
            item_fx.shield(surf, rect.center, tick, False, 0.0, broke)
        if self.star_timer > 0:
            item_fx.super_star_aura(surf, rect, tick, self.star_timer, SUPER_STAR_WARN_FRAMES)
        if self.powerup_lost_fx > 0:
            since = self._fx_since(self.powerup_lost_fx, POWERUP_LOST_FX_FRAMES)
            if since is not None:
                item_fx.powerup_burst(surf, rect.center, since, POWERUP_LOST_FX_FRAMES)
        if self.moon_fx:
            since = self._fx_since(self.moon_fx, item_fx.MOON_JUMP_FRAMES)
            item_fx.moon_jump(surf, (self.moon_fx_pos[0] - ox, self.moon_fx_pos[1] - oy), since)
        if gear == "Lucky Charm" and tick < item_fx.CHARM_INTRO_FRAMES and self._companion is not None:
            item_fx.charm_heart(surf, (self._companion[0] - ox, self._companion[1] - oy), tick)

    def render_trail(self, surf, offset=(0, 0)) -> None:
        """Afterimages where the dash passed, oldest and faintest first. The
        Renderer draws them onto the level layer after the world's grade,
        which would wash half-transparent pixels out into a haze."""
        if self.blink_hidden():
            return
        self._sample_trail()
        tick = self.fx_tick
        for t, x, y, img, flip in self._trail:
            age = tick - t
            if age <= 0:
                continue  # under the ninja this tick
            ghost = afterimage(img, round(DASH_TRAIL_ALPHA * (1 - age / DASH_TRAIL_TICKS)))
            self.blit_sprite(surf, ghost, offset, pos=(x, y), flip=flip, scale=(1.0, 1.0), angle=0)

    def _sample_trail(self) -> None:
        """Once per tick (fx_tick): remember where a dash passed, drop
        afterimages older than DASH_TRAIL_TICKS. Drawing only; a pause or
        hit-stop frame draws the same tick again and adds nothing."""
        tick = self.fx_tick
        if tick == self._trail_tick:
            return
        self._trail_tick = tick
        if self.dash_active() and tick % DASH_TRAIL_EVERY == 0:
            self._trail.append((tick, self.pos[0], self.pos[1], self.animation.img(), self.flip))
        if self._trail:
            self._trail = [e for e in self._trail if 0 <= tick - e[0] < DASH_TRAIL_TICKS][-DASH_TRAIL_LEN:]

    def _render_magnet(self, surf, rect, spot, ox, oy, tick):
        from scripts.constants import MAGNET_RADIUS

        cm_obj = getattr(self.game, "cm", None)
        radius = cm_obj._magnet_stats()[0] if cm_obj is not None and hasattr(cm_obj, "_magnet_stats") else MAGNET_RADIUS
        coins = getattr(cm_obj, "coin_list", None) or []
        center = rect.center
        pulling = False
        for coin in coins:
            cx = coin.pos[0] + coin.size[0] / 2 - ox
            cy = coin.pos[1] + coin.size[1] / 2 - oy
            if (cx - center[0]) ** 2 + (cy - center[1]) ** 2 <= radius**2:
                pulling = True
                item_fx.pulled_coin(surf, (cx, cy), center, tick)
        if pulling:
            item_fx.magnet_field(surf, center, tick, radius)
        item_fx.magnet(surf, spot, tick, pulling)

    def _render_held_weapon(self, surf, rect, tick, ox, oy):
        from scripts.weapons import equipped_weapon, inventory

        name = equipped_weapon(self)
        owned_attr = self._HELD_WEAPON_ATTRS.get(name)
        if owned_attr is None or getattr(inventory(self), owned_attr, 0) <= 0:
            return
        since = None
        if self.fire_fx_kind == name:
            since = self._fx_since(self.fire_fx, item_fx.FIRE_FRAMES[name])
        grapple = None
        if self.grapple_point is not None:
            grapple = ((self.grapple_point[0] - ox, self.grapple_point[1] - oy), self.grapple_frames)
        item_fx.weapon(surf, name, rect, self.flip, tick, since, grapple, self.grapple_whiff)

    def fell_out(self, tilemap) -> bool:
        """Fallen below anything that could still catch the fall (Tilemap.kill_line):
        dead at once instead of after AIR_TIME_FATAL frames in the air."""
        kill_y = getattr(tilemap, "kill_y", None)
        return kill_y is not None and self.pos[1] > kill_y

    def jump(self):
        # Jump input releases an active grapple with a small upward boost
        # (skill move: swing release).
        if self.grapple_point is not None:
            self.grapple_point = None
            self.velocity[1] = AIR_JUMP_VELOCITY
            self.air_time = 5
            self.jump_kind = "double_jump"
            self._squash(-JUMP_STRETCH)
            self._start_spin()
            return True

        tilemap = getattr(self.game, "tilemap", None)
        if self.water_flow(tilemap) is not None and (self.head_in_water(tilemap) or not self.jumps):
            # Under water (or out of jumps at the surface): a swim stroke.
            # With the head above the surface the jump below leaps out.
            if self.swim_cooldown:
                return False
            self.velocity[1] = SWIM_STROKE_VELOCITY
            self.swim_cooldown = SWIM_STROKE_COOLDOWN
            self._bubbles(2, self.rect().midbottom)
            self.jump_kind = "swim"
            return True

        if self.wall_slide:
            if self.flip and self.last_movement[0] < 0:
                return self.wall_jump(-1)
            elif not self.flip and self.last_movement[0] > 0:
                return self.wall_jump(1)

        elif self.jumps:
            on_ground = self.air_time <= 4  # not a jump left over after walking off a ledge
            self.velocity[1] = JUMP_VELOCITY
            self.jumps -= 1
            self.air_time = 5
            self.jump_kind = "jump"
            self._squash(-JUMP_STRETCH)
            if on_ground and self.feedback():
                dust.takeoff(self.game, self.rect().midbottom)
            return True

        # Moon boots gear: extra air jump(s), stronger lift at Lv 2+
        elif (
            self.air_jumps > 0
            and self.gear_name() == "Moon Boots"
            and self._gear_inventory() is not None
            and getattr(self._gear_inventory(), "moon_boots", 0) > 0
        ):
            air_vy = -2.95 if self._upgrade_level("Moon Boots") >= 2 else AIR_JUMP_VELOCITY
            # Never let a buffered air jump downgrade a faster upward launch (e.g. spring pad)
            if self.velocity[1] <= air_vy:
                return False
            self.velocity[1] = air_vy
            self.kick_side = 0
            self.air_jumps -= 1
            self.air_time = 5
            self.jump_kind = "double_jump"
            self._squash(-JUMP_STRETCH)
            self._start_spin()
            self.moon_fx = item_fx.MOON_JUMP_FRAMES
            self.moon_fx_pos = self.rect().midbottom
            # The burst is drawn by item_fx.moon_jump. The draws of the dark
            # particles it replaced stay, so recorded runs replay the same.
            rng = RNGService.get()
            for _ in range(10):
                rng.random(), rng.random(), rng.randint(0, 7)
            return True

    def wall_jump(self, wall_dir: int) -> bool:
        """Kick off a wall on side `wall_dir` (-1 left wall, +1 right wall)."""
        if wall_dir not in (-1, 1):
            return False
        self.velocity[0] = -wall_dir * WALL_JUMP_HORIZONTAL_VEL
        self.velocity[1], self.kick_y = kick(self.pos[1], self.velocity[1], self.kick_side, self.kick_y)
        self.kick_side = wall_dir
        self.air_time = 5
        self.jumps = max(0, self.jumps - 1)
        self._wall_kick(self.rect().midleft if wall_dir == -1 else self.rect().midright, -wall_dir)
        return True

    def _wall_kick(self, wall_point, away: int) -> None:
        self.jump_kind = "wall_jump"
        self._squash(-JUMP_STRETCH * 0.8)
        if self.feedback():
            dust.wall_kick(self.game, wall_point, away)

    def dash(self) -> bool:
        if not self.dashing:
            self._sfx("dash")
            if self.flip:
                self.dashing = -DASH_DURATION_FRAMES
            else:
                self.dashing = DASH_DURATION_FRAMES
            return True
        return False
