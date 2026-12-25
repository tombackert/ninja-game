"""Enemy combat visual effects: crisp hit-flash silhouettes and sprite-sampled disintegration.

Purely visual — these effects live in ``game.particles`` alongside dust and debris and draw
from Python's stdlib ``random`` module, NEVER touching ``RNGService.get()``. Simulation,
replays, AI training, and netcode determinism are completely unaffected.
"""

from __future__ import annotations

import math
import random as _rand
from typing import Any

import pygame

from scripts import gpu_renderer, hd

FLASH_FRAMES = 3
SHARD_WHITE_FRAMES = 2
_CACHE_LIMIT = 512
_TARGET_SHARD_MIN = 16
_TARGET_SHARD_MAX = 22
_EMBER_COUNT = 5

_WHITE_SILHOUETTES: dict[tuple[int, bool], pygame.Surface] = {}
_SHARD_SAMPLES: dict[tuple[int, bool], tuple[tuple[int, int, tuple[int, int, int]], ...]] = {}


def _cache_put(cache: dict[Any, Any], key: Any, value: Any) -> None:
    if len(cache) >= _CACHE_LIMIT:
        del cache[next(iter(cache))]
    cache[key] = value


def white_silhouette(img: pygame.Surface, flip: bool = False) -> pygame.Surface:
    """Return a cached pure-white RGBA silhouette matching the visible pixels of ``img``.

    Cleanly handles colorkeyed ``(0, 0, 0)`` surfaces as well as per-pixel ``SRCALPHA`` surfaces.
    """
    flipped = bool(flip)
    key = (id(img), flipped)
    cached = _WHITE_SILHOUETTES.get(key)
    if cached is not None:
        return cached

    def white(picture: pygame.Surface) -> pygame.Surface:
        src = pygame.transform.flip(picture, True, False) if flipped else picture
        rgba = pygame.Surface(src.get_size(), pygame.SRCALPHA)
        rgba.blit(src, (0, 0))
        return pygame.transform.solid_overlay(rgba, (255, 255, 255, 255))

    out = hd.derive(white(img), img, white)
    _cache_put(_WHITE_SILHOUETTES, key, out)
    return out


_SILHOUETTES: dict = {}


def silhouette(img: pygame.Surface, color: tuple[int, int, int]) -> pygame.Surface:
    """The visible pixels of ``img`` in one ``color`` (cached; holds ``img`` to keep its id alive)."""
    key = (id(img), color)
    hit = _SILHOUETTES.get(key)
    if hit is None or hit[0] is not img:

        def fill(picture: pygame.Surface) -> pygame.Surface:
            rgba = pygame.Surface(picture.get_size(), pygame.SRCALPHA)
            rgba.blit(picture, (0, 0))
            return pygame.transform.solid_overlay(rgba, (*color, 255))

        hit = _SILHOUETTES[key] = (img, hd.derive(fill(img), img, fill))
    return hit[1]


def _color_vibrancy(rgb: tuple[int, int, int]) -> int:
    r, g, b = rgb
    hi = max(r, g, b)
    lo = min(r, g, b)
    return hi + (hi - lo)


def sample_sprite_shards(
    img: pygame.Surface,
    flip: bool = False,
) -> tuple[tuple[int, int, tuple[int, int, int]], ...]:
    """Return cached ``(x, y, (r, g, b))`` samples from visible pixels of ``img``.

    Samples 2x2 cell centroids across the sprite, picking the most vivid visible pixel in each
    cell so every enemy kind disintegrates into its authentic palette rather than dark outlines.
    Yields 16-22 well-distributed distinct positions when enough visible pixels exist.
    """
    flipped = bool(flip)
    key = (id(img), flipped)
    cached = _SHARD_SAMPLES.get(key)
    if cached is not None:
        return cached

    w, h = img.get_size()
    colorkey = img.get_colorkey()
    ck_rgb = (colorkey[0], colorkey[1], colorkey[2]) if colorkey is not None else None

    cell_samples: list[tuple[int, int, tuple[int, int, int]]] = []
    all_visible: list[tuple[int, int, tuple[int, int, int]]] = []

    for cy in range(0, h, 2):
        y_end = min(h, cy + 2)
        for cx in range(0, w, 2):
            x_end = min(w, cx + 2)
            cell_px: list[tuple[int, int, tuple[int, int, int]]] = []
            for sy in range(cy, y_end):
                for sx in range(cx, x_end):
                    c = img.get_at((sx, sy))
                    rgb = (c.r, c.g, c.b)
                    if c.a == 0 or (ck_rgb is not None and rgb == ck_rgb):
                        continue
                    ox = (w - 1 - sx) if flipped else sx
                    sample = (ox, sy, rgb)
                    cell_px.append(sample)
                    all_visible.append(sample)
            if cell_px:
                avg_x = round(sum(p[0] for p in cell_px) / len(cell_px))
                avg_y = round(sum(p[1] for p in cell_px) / len(cell_px))
                best_rgb = max(cell_px, key=lambda p: _color_vibrancy(p[2]))[2]
                cell_samples.append((avg_x, avg_y, best_rgb))

    chosen: list[tuple[int, int, tuple[int, int, int]]]
    if len(cell_samples) > _TARGET_SHARD_MAX:
        n = len(cell_samples)
        chosen = [cell_samples[(i * n) // _TARGET_SHARD_MAX] for i in range(_TARGET_SHARD_MAX)]
    elif len(cell_samples) >= _TARGET_SHARD_MIN or len(all_visible) <= len(cell_samples):
        chosen = cell_samples
    else:
        target = min(_TARGET_SHARD_MAX, len(all_visible))
        n = len(all_visible)
        chosen = [all_visible[(i * n) // target] for i in range(target)]

    # Deduplicate coordinates while preserving order
    seen: set[tuple[int, int]] = set()
    unique: list[tuple[int, int, tuple[int, int, int]]] = []
    for ox, oy, rgb in chosen:
        if (ox, oy) not in seen:
            seen.add((ox, oy))
            unique.append((ox, oy, rgb))

    result = tuple(unique)
    _cache_put(_SHARD_SAMPLES, key, result)
    return result


class DisintegrationShard:
    """Single pixel-art shard or ember spark emitted after the enemy hit-flash."""

    __slots__ = ("x", "y", "vx", "vy", "color", "size", "life", "max_life", "gravity", "white_frames", "age")

    def __init__(
        self,
        x: float,
        y: float,
        vx: float,
        vy: float,
        color: tuple[int, int, int],
        size: int,
        life: int,
        gravity: float = 0.12,
        white_frames: int = SHARD_WHITE_FRAMES,
    ) -> None:
        self.x = x
        self.y = y
        self.vx = vx
        self.vy = vy
        self.color = color
        self.size = size
        self.life = life
        self.max_life = life
        self.gravity = gravity
        self.white_frames = white_frames
        self.age = 0


class EnemyDisintegration:
    """Two-phase visual-only death effect riding inside ``game.particles``.

    Phase 1 (``flash_left > 0``): holds a crisp pure-white silhouette of the killed enemy
    (and its weapon, if armed) across hit-stop plus ``FLASH_FRAMES`` updates, accented by a
    brief 1px white flash glint/ring on the first two frames.

    Phase 2: bursts into sprite-sampled pixel shards (white-hot for 2 frames before revealing
    authentic sprite colors) plus bright white ember sparks that arc with impact velocity,
    gravity, drag, and crisp shrink/flicker dissolve.
    """

    type = "combat_fx"

    def __init__(
        self,
        pos: tuple[float, float],
        img: pygame.Surface,
        flip: bool = False,
        impact_vel: tuple[float, float] = (0.0, 0.0),
        weapon: tuple[pygame.Surface, tuple[float, float], bool] | None = None,
    ) -> None:
        self.pos = [float(pos[0]), float(pos[1])]
        self.img = img
        self.flip = bool(flip)
        self.impact_vel = (float(impact_vel[0]), float(impact_vel[1]))
        self.weapon = weapon
        self.flash_left = FLASH_FRAMES
        self.flash_age = 0
        self.shards: list[DisintegrationShard] = []

    def _spawn_shards(self) -> None:
        samples = sample_sprite_shards(self.img, self.flip)
        w, h = self.img.get_size()
        cx = w * 0.5
        cy = h * 0.5
        ivx, ivy = self.impact_vel
        bias_x = max(-2.2, min(2.2, ivx * 0.32))
        bias_y = max(-1.8, min(1.4, ivy * 0.25))

        shards: list[DisintegrationShard] = []
        for sx, sy, color in samples:
            dx = sx - cx
            dy = sy - cy
            dist = math.hypot(dx, dy)
            if dist > 0.01:
                nx, ny = dx / dist, dy / dist
            else:
                angle = _rand.random() * math.tau
                nx, ny = math.cos(angle), math.sin(angle)
            out_speed = _rand.uniform(0.45, 1.35)
            vx = nx * out_speed + bias_x + _rand.uniform(-0.45, 0.45)
            vy = ny * out_speed + bias_y - _rand.uniform(0.35, 1.15)
            size = 2 if _rand.random() < 0.55 else 1
            life = _rand.randint(22, 34)
            shards.append(
                DisintegrationShard(
                    self.pos[0] + sx,
                    self.pos[1] + sy,
                    vx,
                    vy,
                    color,
                    size=size,
                    life=life,
                    gravity=0.12,
                    white_frames=SHARD_WHITE_FRAMES,
                )
            )

        # Bright white ember sparks for punchy silhouette break-up
        world_cx = self.pos[0] + cx
        world_cy = self.pos[1] + cy
        for _ in range(_EMBER_COUNT):
            angle = _rand.random() * math.tau
            speed = _rand.uniform(1.1, 2.2)
            vx = math.cos(angle) * speed + bias_x * 0.65
            vy = math.sin(angle) * speed + bias_y * 0.65 - 0.35
            shards.append(
                DisintegrationShard(
                    world_cx + _rand.uniform(-2.0, 2.0),
                    world_cy + _rand.uniform(-2.0, 2.0),
                    vx,
                    vy,
                    (255, 255, 255),
                    size=1,
                    life=_rand.randint(10, 18),
                    gravity=0.05,
                    white_frames=0,
                )
            )

        self.shards = shards

    def update(self) -> bool:
        if self.flash_left > 0:
            self.flash_left -= 1
            self.flash_age += 1
            if self.flash_left == 0:
                self._spawn_shards()
            return False

        alive: list[DisintegrationShard] = []
        for s in self.shards:
            s.vy = min(3.6, s.vy + s.gravity)
            s.x += s.vx
            s.y += s.vy
            s.vx *= 0.95
            s.vy *= 0.99
            s.age += 1
            s.life -= 1
            if s.life > 0:
                alive.append(s)
        self.shards = alive
        return len(self.shards) == 0

    def render(self, surf: pygame.Surface, offset: tuple[float, float] = (0, 0)) -> None:
        ox, oy = offset[0], offset[1]
        if self.flash_left > 0:
            x = round(self.pos[0] - ox)
            y = round(self.pos[1] - oy)
            sil = white_silhouette(self.img, self.flip)
            w, h = sil.get_size()
            cx = x + w // 2
            cy = y + h // 2
            if self.flash_age == 0:
                # Crisp 1px diagonal glint behind the silhouette on impact frame
                gpu_renderer.draw_line(surf, (255, 255, 255), (cx - 6, cy - 5), (cx + 6, cy + 5), 1)
                gpu_renderer.draw_line(surf, (255, 255, 255), (cx - 5, cy + 4), (cx + 5, cy - 4), 1)
            elif self.flash_age == 1:
                # Brief 1px expanding white shock ring
                gpu_renderer.draw_circle(surf, (255, 255, 255), (cx, cy), max(w, h) // 2 + 2, 1)
            surf.blit(sil, (x, y))
            if self.weapon is not None:
                w_img, (wx, wy), w_flip = self.weapon
                surf.blit(white_silhouette(w_img, w_flip), (round(wx - ox), round(wy - oy)))
            return

        for s in self.shards:
            if s.life <= 6 and s.life % 2 == 1:
                continue
            size = 1 if (s.size > 1 and s.life <= s.max_life // 3) else s.size
            color = (255, 255, 255) if s.age < s.white_frames else s.color
            surf.fill(color, (round(s.x - ox), round(s.y - oy), size, size))


def _capture_weapon(game: Any, enemy: Any, flip: bool) -> tuple[pygame.Surface, tuple[float, float], bool] | None:
    kind = getattr(enemy, "kind", None)
    if not getattr(kind, "armed", False):
        return None
    assets = getattr(game, "assets", None)
    if assets is None or not hasattr(assets, "get"):
        return None
    rect_fn = getattr(enemy, "rect", None)
    if not callable(rect_fn):
        return None
    rect = rect_fn()
    if getattr(kind, "projectile", None) == "star":
        star = assets.get("star")
        if isinstance(star, pygame.Surface) and not getattr(enemy, "pause", 0):
            hx = rect.centerx + (-6 if flip else 6) - star.get_width() // 2
            return (star, (float(hx), float(rect.top - 2)), False)
        return None
    gun = assets.get("gun")
    if isinstance(gun, pygame.Surface):
        if flip:
            return (gun, (float(rect.centerx - 4 - gun.get_width()), float(rect.centery)), True)
        return (gun, (float(rect.centerx + 4), float(rect.centery)), False)
    return None


def emit_enemy_death_fx(
    game: Any,
    enemy: Any,
    impact_vel: tuple[float, float] = (0.0, 0.0),
    *,
    force: bool = False,
) -> bool:
    """Spawn a hit-flash + sprite-sampled disintegration effect for a killed enemy.

    Returns ``True`` if an effect was queued, ``False`` if suppressed (e.g. prediction pass,
    no particle container, or minimal mock enemy lacking a sprite surface).
    """
    if not force and getattr(game, "predicting", False) is True:
        return False
    particles = getattr(game, "particles", None)
    if particles is None or not hasattr(particles, "append"):
        return False

    anim = getattr(enemy, "animation", None)
    img_fn = getattr(anim, "img", None) if anim is not None else None
    img = img_fn() if callable(img_fn) else None
    if not isinstance(img, pygame.Surface):
        return False

    flip = bool(getattr(enemy, "flip", False))
    sprite_pos_fn = getattr(enemy, "sprite_pos", None)
    if callable(sprite_pos_fn):
        pos = sprite_pos_fn(img)
    elif hasattr(enemy, "pos"):
        pos = (float(enemy.pos[0]), float(enemy.pos[1]))
    elif callable(getattr(enemy, "rect", None)):
        r = enemy.rect()
        pos = (float(r.x), float(r.y))
    else:
        return False

    weapon = _capture_weapon(game, enemy, flip)
    particles.append(EnemyDisintegration(pos, img, flip=flip, impact_vel=impact_vel, weapon=weapon))
    return True


__all__ = [
    "silhouette",
    "DisintegrationShard",
    "EnemyDisintegration",
    "FLASH_FRAMES",
    "SHARD_WHITE_FRAMES",
    "emit_enemy_death_fx",
    "sample_sprite_shards",
    "white_silhouette",
]
