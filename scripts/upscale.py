"""Scaling the level up to the window without a GPU: the same pixels as
`pygame.transform.scale`, in about three quarters of the time.

Two or three rows of the window repeat one row of the level. So the level is
stretched sideways only, and its rows are then copied to where they show.
"""

from typing import Dict, List, Tuple

import pygame

from scripts.size_cache import SizeCache


class RowScaler:
    """Scales surfaces of one size and format to `size`."""

    def __init__(self, src: pygame.Surface, size: Tuple[int, int]) -> None:
        w, h = size
        src_h = src.get_height()
        alpha = src.get_flags() & pygame.SRCALPHA
        self._wide = pygame.Surface((w, src_h), alpha, src)
        # Which row of the level each row of the window shows, as scale() has it
        rows = pygame.Surface((1, src_h), 0, 32)
        for y in range(src_h):
            rows.set_at((0, y), (0, y >> 8, y & 255))
        rows = pygame.transform.scale(rows, (1, h))
        lines = []
        for y in range(src_h):
            line = self._wide.subsurface((0, y, w, 1))
            if alpha:
                line.set_alpha(None)  # Copied with its alpha, not blended
            lines.append(line)
        self._rows = []
        for y in range(h):
            _, high, low, _ = rows.get_at((0, y))
            self._rows.append(lines[high * 256 + low])
        # Per offset: every row and its place (an offset is a few pixels, so few come up)
        self._blits: Dict[Tuple[int, int], List[Tuple[pygame.Surface, Tuple[int, int]]]] = {}

    def draw(self, src: pygame.Surface, dst: pygame.Surface, offset: Tuple[int, int] = (0, 0)) -> None:
        """Copy `src`, scaled, onto `dst` at `offset`."""
        blits = self._blits.get(offset)
        if blits is None:
            if len(self._blits) >= 64:
                self._blits.clear()
            x, y0 = offset
            blits = self._blits[offset] = [(row, (x, y0 + y)) for y, row in enumerate(self._rows)]
        pygame.transform.scale(src, self._wide.get_size(), self._wide)
        dst.fblits(blits)


_scalers = SizeCache()


def row_scaler(src: pygame.Surface, size: Tuple[int, int]) -> RowScaler:
    """The scaler for surfaces like `src`, built once per size and format."""
    key = (src.get_size(), src.get_bitsize(), src.get_masks(), src.get_flags() & pygame.SRCALPHA)
    made = _scalers.at(size)
    scaler = made.get(key)
    if scaler is None:
        scaler = made[key] = RowScaler(src, size)
    return scaler


__all__ = ["RowScaler", "row_scaler"]
