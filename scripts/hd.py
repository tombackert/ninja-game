"""HD graphics: the world drawn at twice the pixel density, by the GPU.

On (the "HD Graphics" option, SDL2 GPU renderer only), the renderer's world
targets hold `DENSITY` x `DENSITY` pixels per game pixel. Code that draws the
world does not change: it speaks game pixels, `gpu_renderer.GPUSurface` scales
positions on the GPU, and each image is swapped for its twin when its texture
is uploaded, once:

- art: Scale2x (EPX), which rounds staircase edges without blur or new colours;
- light (drawn with a blend flag: glows, light pools, the vignette): as it is,
  filtered smoothly by the GPU;
- lettering (`plain`): as it is, Scale2x would bend its strokes; and rows of
  one color, which it would only make four times as large;
- images already drawn at that density (`DenseSurface`: render chunks).

The picture is then enlarged by a whole number and filtered down to the
window, which keeps pixels even at every camera zoom and fullscreen size.
"""

from __future__ import annotations

from typing import Tuple
import weakref

import pygame

DENSITY = 2  # pixels per game pixel, each way


class DenseSurface(pygame.Surface):
    """An image that already has `DENSITY` pixels per game pixel."""


_TWINS: "weakref.WeakKeyDictionary[pygame.Surface, pygame.Surface]" = weakref.WeakKeyDictionary()
_PLAIN: "weakref.WeakSet[pygame.Surface]" = weakref.WeakSet()


def twin(art: pygame.Surface) -> pygame.Surface:
    """`art` at `DENSITY` (kept as long as `art` lives), to compose images from."""
    hit = _TWINS.get(art)
    if hit is None:
        hit = _TWINS[art] = pygame.transform.scale2x(art)
    return hit


def plain(surf: pygame.Surface) -> pygame.Surface:
    """Mark `surf` to keep its square pixels (lettering, gradients); returns it."""
    _PLAIN.add(surf)
    return surf


def texture_source(surf: pygame.Surface) -> Tuple[pygame.Surface, int]:
    """The pixels to upload for `surf` drawn onto a dense target, and their density."""
    if isinstance(surf, DenseSurface):
        return surf, DENSITY
    if surf in _PLAIN:
        return surf, 1
    return pygame.transform.scale2x(surf), DENSITY


__all__ = ["DENSITY", "DenseSurface", "plain", "texture_source", "twin"]
