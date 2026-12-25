"""HD graphics: the world drawn at twice the pixel density, by the GPU.

On (the "HD Graphics" option, SDL2 GPU renderer only), the renderer's world
targets hold `DENSITY` x `DENSITY` pixels per game pixel. Code that draws the
world does not change: it speaks game pixels, `gpu_renderer.GPUSurface` scales
positions on the GPU, and each image is swapped for its twin when its texture
is uploaded, once:

- art drawn at that density (data/images_hd/, the same path as in data/images/,
  twice the size; AssetManager hands it to `drawn`): that picture, turned,
  flipped or tinted like the art (`derive`);
- pictures drawn in code (`painted`): drawn again, at that density;
- other art: Scale2x (EPX), which rounds staircase edges without blur or new
  colours;
- light (drawn with a blend flag: glows, light pools, the vignette): as it is,
  filtered smoothly by the GPU;
- lettering (`plain`): as it is, Scale2x would bend its strokes; and rows of
  one color, which it would only make four times as large;
- images already drawn at that density (`DenseSurface`: render chunks).

The picture is then enlarged by a whole number and filtered down to the
window, which keeps pixels even at every camera zoom and fullscreen size.
"""

from __future__ import annotations

import os
from typing import Callable, Optional, Tuple
import weakref

import pygame

DENSITY = 2  # pixels per game pixel, each way
ART_ROOT = os.path.join("data", "images_hd")


class DenseSurface(pygame.Surface):
    """An image that already has `DENSITY` pixels per game pixel."""


_TWINS: "weakref.WeakKeyDictionary[pygame.Surface, pygame.Surface]" = weakref.WeakKeyDictionary()
_PLAIN: "weakref.WeakSet[pygame.Surface]" = weakref.WeakSet()


# How to get the picture drawn at `DENSITY` for an image, where there is one
_DRAWN: "weakref.WeakKeyDictionary[pygame.Surface, Callable[[], pygame.Surface]]" = weakref.WeakKeyDictionary()


def drawn(art: pygame.Surface, rel_path: str) -> None:
    """Note the art drawn at `DENSITY` for data/images/`rel_path`, if there is any.
    It is read when it is first shown: never with HD graphics off."""
    path = os.path.join(ART_ROOT, rel_path)
    if os.path.isfile(path):
        _DRAWN[art] = lambda: _load(path)


def _load(path: str) -> pygame.Surface:
    raw = pygame.image.load(path)
    if raw.get_flags() & pygame.SRCALPHA:
        out = raw.convert(32, pygame.SRCALPHA)  # (13 times as fast as a blit)
        out.set_alpha(255)  # (`convert` turns blending off)
        return out
    out = pygame.Surface(raw.get_size(), pygame.SRCALPHA if raw.get_colorkey() is not None else 0, 32)
    out.blit(raw, (0, 0))
    return out


def derive(
    out: pygame.Surface, art: pygame.Surface, change: Callable[[pygame.Surface], pygame.Surface], once: bool = False
) -> pygame.Surface:
    """Note that `out` is `art` after `change`, so that its twin is `art`'s after the
    same change (which must keep the scale); returns `out`. Without a drawn twin
    `out` keeps the machine-made one. `once`: nothing else is made from `art`,
    so its twin need not be kept."""
    if art in _DRAWN:

        def make() -> pygame.Surface:
            fine = twin(art)
            if once:
                _TWINS.pop(art, None)
            return change(fine)

        _DRAWN[out] = make
    return out


def painted(paint: Callable[..., pygame.Surface], *args) -> pygame.Surface:
    """A picture drawn in code: `paint(k, *args)` draws it at `k` pixels per game
    pixel, now at 1 and at `DENSITY` when it is first shown with HD graphics."""
    out = paint(1, *args)
    _DRAWN[out] = lambda: paint(DENSITY, *args)
    return out


def drawn_twin(art: pygame.Surface) -> Optional[pygame.Surface]:
    """The twin of `art` if it was drawn, None if it is machine-made."""
    return twin(art) if art in _DRAWN else None


def _make(art: pygame.Surface) -> pygame.Surface:
    source = _DRAWN.get(art)
    return pygame.transform.scale2x(art) if source is None else source()


def twin(art: pygame.Surface) -> pygame.Surface:
    """`art` at `DENSITY` (kept as long as `art` lives), to compose images from."""
    hit = _TWINS.get(art)
    if hit is None:
        hit = _TWINS[art] = _make(art)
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
    return _TWINS.get(surf) or _make(surf), DENSITY


__all__ = ["DENSITY", "DenseSurface", "derive", "drawn", "drawn_twin", "painted", "plain", "texture_source", "twin"]
