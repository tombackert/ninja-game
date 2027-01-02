"""The sky islands' own architecture: lacquered pillars, torii, garden walls with
tiled roofs, bamboo fences and the Red Clan's banners.

scripts/background_arch.py decides where they stand and bakes them into its
chunks; here is what they look like: sprites from tools/gen_shrine_art.py, at
the chunk's pixel density (scripts/hd.py).
"""

from __future__ import annotations

import pygame

from scripts import hd

STANDING = ("banner/", "fence/", "pillar/", "torii/", "wall/")  # keep plants from their feet; no other scenery does
SHAFT_SPARE = 16  # px of the shaft's strip a pillar of full height leaves over


def _art(name: str, density: int) -> pygame.Surface:
    from scripts.asset_manager import AssetManager

    image = AssetManager.get().get_image_alpha(f"shrine/{name}.png")
    return image if density == 1 else hd.twin(image)


def _put(surf: pygame.Surface, name: str, x: int, y: int, density: int, area=None) -> None:
    """Blit piece `name` (or its part `area`) with its top left at (x, y), all in game pixels."""
    if area is not None:
        area = tuple(v * density for v in area)
    surf.blit(_art(name, density), (x * density, y * density), area)


def pillar(surf: pygame.Surface, cx: int, top: int, bottom: int, whole: bool, pick: int, density: int) -> None:
    """A pillar around column `cx` from the ceiling at `top` down to `bottom`:
    onto its footing stone, or `whole` False: splintered in the air."""
    end = bottom - (6 if whole else 16)
    _put(surf, "pillar/shaft", cx - 5, top, density, (0, pick % SHAFT_SPARE, 10, end - top))
    if whole:
        _put(surf, "pillar/foot", cx - 9, bottom - 8, density)
    else:
        _put(surf, "pillar/broken", cx - 5, end, density)
    _put(surf, "pillar/cap", cx - 9, top, density)


def choose(tiles: int, room: int, pick: int) -> tuple[str, str, int]:
    """What stands on `tiles` tiles of ground with `room` free tiles over them:
    (kind, sprite, its height in tiles)."""
    if room >= 2:
        if tiles >= 3 and pick % 8 < 3:
            if room == 2:
                return "torii", "torii/48x31", 2
            return "torii", "torii/64x46" if tiles == 4 else "torii/48x46", 3
        if room >= 3 and pick % 8 == 3:
            return "banner", f"banner/{(pick >> 3) % 3}", 3
        if pick % 8 != 4:
            return "wall", f"wall/{tiles}_{(pick >> 3) % 3}", 2
    return "fence", f"fence/{tiles}", 1


def size(sprite: str) -> tuple[int, int]:
    """How wide and how high `sprite` is, in game pixels."""
    from scripts.asset_manager import AssetManager

    return AssetManager.get().get_image_alpha(f"shrine/{sprite}.png").get_size()


def stand(surf: pygame.Surface, sprite: str, x: int, width: int, ground: int, density: int) -> None:
    """Put `sprite` in the middle of `width` pixels from `x`, its foot one pixel in the ground."""
    w, h = size(sprite)
    _put(surf, sprite, x + (width - w) // 2, ground + 1 - h, density)


__all__ = ["choose", "pillar", "stand"]
