"""AssetManager

Centralized lazy loading, caching, and budgeted menu preloading for images,
animations and sounds. Replaces scattered `load_image`, `load_images`, and
direct `pygame.mixer.Sound` usage across the codebase. Provides a single import
side-effect location for Pygame resource I/O to simplify future headless /
asset pipeline changes.

Design:
- Singleton-style access via `AssetManager.get()`
  (lightweight; thread-safety not required now).
- Image cache keyed by relative path under data/images/ *without* leading slash.
- Animation builder caches underlying frame lists;
  each `get_animation` returns a *fresh* Animation copy so
  per-entity state (frame index) is not shared.
- Sound cache keyed by relative path under data/sfx/.
- `LazyAssetMap`: dict subclass used by `Game.assets` so unused skins, enemy
  kinds and world tiles load on first access rather than stalling startup.
- Incremental budgeted preloader (`enqueue_preload` / `preload_step`): warms up
  audio, selected-level assets, HUD icons and core sprites across idle menu
  frames without hitching startup or the first level start.
"""

from __future__ import annotations

import os
import time
from collections import deque
from functools import partial
from typing import Any, Callable, Deque, Dict, Iterator, List, Set, Tuple

import pygame

from scripts import hd
from scripts.utils import BASE_IMG_PATH, Animation, frame_order

IMG_ROOT = BASE_IMG_PATH  # 'data/images/'
SFX_ROOT = "data/sfx/"


_MISSING = object()


class LazyAssetMap(dict):
    """Dictionary whose entries materialize lazily on first access.

    Keeps full ``dict`` compatibility (``key in assets``, ``assets[key]``,
    ``assets.get(key)``, ``assets[key] = val``, ``keys()``, ``len()``) while
    avoiding eager image decoding for assets a level never touches (e.g.
    unselected store skins, enemy kinds from later worlds, or unused tile sets).
    """

    def __init__(self, loaders: Dict[str, Callable[[], Any]] | None = None) -> None:
        super().__init__()
        self._loaders: Dict[str, Callable[[], Any]] = dict(loaders) if loaders else {}

    def register(self, key: str, loader: Callable[[], Any]) -> None:
        self._loaders[key] = loader

    def __missing__(self, key: str) -> Any:
        loader = self._loaders.get(key)
        if loader is None:
            raise KeyError(key)
        value = loader()
        dict.__setitem__(self, key, value)
        return value

    def __contains__(self, key: object) -> bool:
        return dict.__contains__(self, key) or key in self._loaders

    def get(self, key: str, default: Any = None) -> Any:
        val = dict.get(self, key, _MISSING)
        if val is not _MISSING:
            return val
        if key in self._loaders:
            return self[key]
        return default

    def __len__(self) -> int:
        extra = sum(1 for k in self._loaders if not dict.__contains__(self, k))
        return super().__len__() + extra

    def __iter__(self) -> Iterator[str]:
        seen = set(super().keys())
        yield from super().keys()
        for k in self._loaders:
            if k not in seen:
                yield k

    def keys(self):  # type: ignore[override]
        return list(self.__iter__())


class AssetManager:
    _instance: "AssetManager | None" = None

    def __init__(self) -> None:
        self._images: Dict[str, pygame.Surface] = {}
        self._images_alpha: Dict[str, pygame.Surface] = {}
        self._image_frames: Dict[str, List[pygame.Surface]] = {}
        self._animations: Dict[str, List[pygame.Surface]] = {}
        self._sounds: Dict[str, pygame.mixer.Sound] = {}
        self._dir_exists: Dict[str, bool] = {}
        self._preload_queue: Deque[Tuple[str, Callable[[], Any]]] = deque()
        self._preload_enqueued: Set[str] = set()
        self._preload_done: Set[str] = set()

    # Singleton accessor -------------------------------------------------
    @classmethod
    def get(cls) -> "AssetManager":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    # Directory helpers --------------------------------------------------
    def has_image_dir(self, rel_dir: str) -> bool:
        hit = self._dir_exists.get(rel_dir)
        if hit is None:
            hit = os.path.isdir(os.path.join(IMG_ROOT, rel_dir))
            self._dir_exists[rel_dir] = hit
        return hit

    # Image helpers ------------------------------------------------------
    def get_image(self, rel_path: str) -> pygame.Surface:
        surf = self._images.get(rel_path)
        if surf is None:
            full = os.path.join(IMG_ROOT, rel_path)
            raw = pygame.image.load(full)
            # When no display mode set (headless tests or SDL2 WebGL window),
            # convert() raises error. Flatten RGBA PNGs onto opaque black so
            # set_colorkey((0, 0, 0)) matches convert() identically.
            if pygame.display.get_init() and pygame.display.get_surface():
                try:
                    raw = raw.convert()
                except pygame.error:
                    pass
            elif raw.get_flags() & pygame.SRCALPHA:
                opaque = pygame.Surface(raw.get_size(), 0, 32)
                opaque.fill((0, 0, 0))
                opaque.blit(raw, (0, 0))
                raw = opaque
            raw.set_colorkey((0, 0, 0))
            surf = raw
            hd.drawn(surf, rel_path)
            self._images[rel_path] = surf
        return surf

    def get_image_alpha(self, rel_path: str) -> pygame.Surface:
        """Load an image preserving per-pixel alpha (or colorkeying black to alpha)."""
        surf = self._images_alpha.get(rel_path)
        if surf is None:
            full = os.path.join(IMG_ROOT, rel_path)
            raw = pygame.image.load(full)
            rgba = pygame.Surface(raw.get_size(), pygame.SRCALPHA)
            if raw.get_alpha() is None and not (raw.get_flags() & pygame.SRCALPHA):
                raw.set_colorkey((0, 0, 0))
            rgba.blit(raw, (0, 0))
            surf = rgba
            hd.drawn(surf, rel_path)
            self._images_alpha[rel_path] = surf
        return surf

    def get_image_frames(self, rel_dir: str) -> List[pygame.Surface]:
        frames = self._image_frames.get(rel_dir)
        if frames is None:
            full_dir = os.path.join(IMG_ROOT, rel_dir)
            frames = []
            for img_name in sorted(os.listdir(full_dir), key=frame_order):
                frames.append(self.get_image(os.path.join(rel_dir, img_name)))
            self._image_frames[rel_dir] = frames
        return frames

    # Animations ---------------------------------------------------------
    def get_animation(self, rel_dir: str, img_dur: int = 5, loop: bool = True) -> Animation:
        # Cache raw frames; always return a new Animation wrapper
        frames = self.get_image_frames(rel_dir)
        return Animation(frames, img_dur, loop)

    # Sounds -------------------------------------------------------------
    def get_sound(self, rel_path: str) -> pygame.mixer.Sound:
        snd = self._sounds.get(rel_path)
        if snd is None:
            full = os.path.join(SFX_ROOT, rel_path)
            if not os.path.exists(full) and full.endswith(".wav"):
                ogg = full[:-4] + ".ogg"
                if os.path.exists(ogg):
                    full = ogg
            snd = pygame.mixer.Sound(full)
            self._sounds[rel_path] = snd
        return snd

    # Incremental preloading ---------------------------------------------
    def enqueue_preload(self, key: str, loader: Callable[[], Any]) -> None:
        """Register a small preload task once per key (FIFO order)."""
        if key in self._preload_enqueued or key in self._preload_done:
            return
        self._preload_enqueued.add(key)
        self._preload_queue.append((key, loader))

    def preload_pending(self) -> int:
        return len(self._preload_queue)

    def clear_preload(self) -> None:
        self._preload_queue.clear()
        self._preload_enqueued.clear()

    def preload_step(self, budget_ms: float = 2.0) -> int:
        """Run queued preload tasks until ``budget_ms`` elapses (at least one task).

        Purely populates immutable asset/audio caches; never touches RNG or
        gameplay state. Returns the number of tasks executed this step.
        """
        if not self._preload_queue:
            return 0
        deadline = time.perf_counter() + max(0.0, budget_ms) / 1000.0
        ran = 0
        while self._preload_queue:
            key, loader = self._preload_queue.popleft()
            self._preload_enqueued.discard(key)
            if key in self._preload_done:
                continue
            try:
                loader()
            except Exception:
                pass
            self._preload_done.add(key)
            ran += 1
            if time.perf_counter() >= deadline:
                break
        return ran


def _preload_vignette(strength: float) -> None:
    if pygame.display.get_init():
        from scripts import gpu_renderer

        surf = pygame.display.get_surface() or gpu_renderer.screen_surface()
        if surf is not None:
            from scripts import atmosphere as atmo

            atmo.vignette(surf.get_size(), strength)


def _preload_rss_warmup() -> None:
    from scripts.perf_hud import current_rss_mb

    current_rss_mb()


def _preload_audio_sfx(name: str) -> None:
    from scripts.audio_service import AudioService

    AudioService.get().preload_sfx(name)


def _preload_audio_variant(name: str, idx: int) -> None:
    from scripts.audio_service import AudioService

    AudioService.get().preload_variant(name, idx)


def _preload_menu_music() -> None:
    from scripts.audio_service import MENU_MUSIC, AudioService

    audio = AudioService.get()
    if audio._music_track is None:
        audio.play_music(MENU_MUSIC, loops=-1, fade_ms=900)


def schedule_menu_preload(
    level: int | str | None = None,
    skin_index: int | None = None,
    weapon_index: int | None = None,
    gear_index: int | None = None,
) -> None:
    """Queue incremental warmup tasks for idle menu frames.

    Warms up audio (mixer + SFX + pitch variants), the selected level's world
    parallax/vignette/tiles, HUD icons and glyphs, active player skin animations,
    and core gameplay sprites so the transition Menu -> Play stays hitch-free.
    Unselected store skins remain lazy until equipped or referenced.
    """
    am = AssetManager.get()
    from scripts.settings import settings

    if level is None:
        level = settings.selected_level
    if skin_index is None:
        skin_index = settings.selected_skin
    if weapon_index is None:
        weapon_index = settings.selected_weapon
    if gear_index is None:
        gear_index = settings.selected_gear

    # 1. Audio service + SFX files (skipped in unit tests where audio is muted)
    if os.environ.get("NINJA_GAME_TESTING") != "1":
        from scripts.audio_service import PITCH_VARIANTS, SFX_NAMES, VARIED, AudioService

        am.enqueue_preload("audio:init", AudioService.get)
        am.enqueue_preload("audio:menu_music", _preload_menu_music)
        for sfx_name in SFX_NAMES:
            am.enqueue_preload(f"audio:sfx:{sfx_name}", partial(_preload_audio_sfx, sfx_name))

    # 2. HUD icons, digit glyphs, level metadata & perf RSS helper
    from scripts.hud import preload_hud_assets

    am.enqueue_preload(
        f"hud:icons:{weapon_index}:{gear_index}",
        partial(preload_hud_assets, weapon_index, gear_index),
    )
    am.enqueue_preload("perf:rss_warmup", _preload_rss_warmup)

    # 3. Selected level's sky, parallax layers & vignette (plus sky world for level 0)
    from scripts import atmosphere as atmo
    from scripts import menu_demo

    worlds_to_warm: List[str] = []
    sel_world = menu_demo.world_of(level)
    worlds_to_warm.append(sel_world)
    if "sky" not in worlds_to_warm:
        worlds_to_warm.append("sky")
    for world in worlds_to_warm:
        spec = atmo.WORLDS.get(world)
        if spec:
            for idx in range(len(spec.get("layers", ()))):
                rel = f"parallax/{world}/{idx}.png"
                am.enqueue_preload(f"img:{rel}", partial(am.get_image, rel))
            vig_strength = spec.get("grade", {}).get("vignette", 0.0)
            if vig_strength > 0:
                am.enqueue_preload(f"vignette:{world}", partial(_preload_vignette, vig_strength))

    # 4. Active player skin animations
    from scripts.collectableManager import CollectableManager

    skin_path = (
        CollectableManager.SKIN_PATHS[skin_index]
        if isinstance(skin_index, int) and 0 <= skin_index < len(CollectableManager.SKIN_PATHS)
        else "default"
    )
    for action in ("idle", "run", "jump", "fall", "dash", "roll", "slide", "wall_slide", "swim"):
        rel_dir = f"entities/player/{skin_path}/{action}"
        am.enqueue_preload(f"frames:{rel_dir}", partial(am.get_image_frames, rel_dir))

    # 5. Core gameplay images, particles, pickups, default enemy
    for rel in (
        "background-big.png",
        "entities/player.png",
        "breath.png",
        "breath-low.png",
        "gun.png",
        "star.png",
        "projectile.png",
    ):
        am.enqueue_preload(f"img:{rel}", partial(am.get_image, rel))
    for rel_dir in (
        "clouds",
        "tiles/collectables/flag",
        "tiles/collectables/checkpoint",
        "collectables/coin",
        "particles/leaf",
        "particles/particle",
        "particles/bubble",
        "entities/enemy/idle",
        "entities/enemy/run",
    ):
        am.enqueue_preload(f"frames:{rel_dir}", partial(am.get_image_frames, rel_dir))

    # 6. Core tile sets + detail/dressing for the selected world first, then the rest
    world_tiles = {
        "sky": ("grass", "stone", "decor"),
        "cave": ("stone", "grass", "decor"),
        "desert": ("sand", "stone", "decor"),
        "mars": ("mars", "stone", "decor"),
        "sea": ("reef", "wreck", "water/surface", "decor"),
    }
    ordered_tiles: List[str] = []
    for t in (
        *world_tiles.get(sel_world, ()),
        "grass",
        "stone",
        "decor",
        "spikes",
        "crumble",
        "flamejet",
        "moving_platform_body",
        "sawblade_spin",
        "spring_anim",
        "sand",
        "mars",
        "reef",
        "wreck",
        "water/surface",
    ):
        if t not in ordered_tiles:
            ordered_tiles.append(t)
    for t in ordered_tiles:
        rel_dir = t if "/" in t else f"tiles/{t}"
        am.enqueue_preload(f"frames:{rel_dir}", partial(am.get_image_frames, rel_dir))

    from scripts import deep_detail, dressing, ground, living_decor
    from scripts.tilemap import AUTOTILE_TILES, Tilemap

    for world in worlds_to_warm:
        for name, task in living_decor.preload_tasks(world):
            am.enqueue_preload(name, task)

    for t in ordered_tiles:
        if t in AUTOTILE_TILES:
            am.enqueue_preload(f"tile_detail:{t}", partial(Tilemap.preload_tile_detail, t))
        if t in dressing.DECOR_TOP:
            am.enqueue_preload(f"dressing:{t}", partial(dressing.sprites_for, t))
        if t in deep_detail.CATALOG:
            am.enqueue_preload(f"deep_detail:{t}", partial(deep_detail.sprites_for, t))
        if t in ground.KINDS:
            am.enqueue_preload(f"ground:{t}", partial(ground.sheets, t, hd.DENSITY if settings.hd_graphics else 1))

    # 7. Additional enemy kinds (low priority)
    from scripts.enemy_kinds import KINDS

    for kind in KINDS:
        if kind == "gunner":
            continue
        for action in ("idle", "run", "alert", "shoot"):
            rel_dir = f"entities/enemy/{kind}/{action}"
            if am.has_image_dir(rel_dir):
                am.enqueue_preload(f"frames:{rel_dir}", partial(am.get_image_frames, rel_dir))

    # 8. Audio pitch variants (after visuals are warm)
    if os.environ.get("NINJA_GAME_TESTING") != "1":
        for sfx_name in sorted(VARIED):
            for idx in range(len(PITCH_VARIANTS)):
                am.enqueue_preload(
                    f"audio:variant:{sfx_name}:{idx}",
                    partial(_preload_audio_variant, sfx_name, idx),
                )


__all__ = ["AssetManager", "LazyAssetMap", "schedule_menu_preload"]
