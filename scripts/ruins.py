"""The pillars and ruins behind the ground: what stands where, and its sprites.

scripts/background_arch.py finds the places and bakes these pictures into its
chunks, at the chunk's pixel density (scripts/hd.py). tools/gen_ruins.py draws
one sheet for each world, with the same cells.
"""

from __future__ import annotations

from typing import Dict, NamedTuple, Tuple

import pygame

from scripts import hd

WORLDS = ("desert", "mars", "lagoon", "deep", "cave", "jungle")  # (the sky islands: scripts/shrine.py)
SHAFT_H = 176
SHAFT_SPARE = 16  # px of the shaft's strip a pillar of full height leaves over


class Cell(NamedTuple):
    """Where a picture lies on its world's sheet, in game pixels."""

    x: int
    y: int
    w: int
    h: int


def _cells() -> Tuple[Dict[str, Cell], Tuple[int, int]]:
    cells = {
        "shaft": Cell(0, 0, 14, SHAFT_H),
        "cap": Cell(14, 0, 22, 13),
        "foot": Cell(14, 13, 22, 11),
        "broken": Cell(14, 24, 14, 20),
    }
    x = 36
    for tiles in (2, 3, 4):  # walls: a column for each width
        y = 0
        for name, h in ((f"low{tiles}_0", 15), (f"low{tiles}_1", 15), (f"wall{tiles}_0", 31), (f"wall{tiles}_1", 31)):
            cells[name] = Cell(x, y, tiles * 16, h)
            y += h
        x += tiles * 16
    cells["gate3"] = Cell(36, 92, 48, 46)
    cells["gate4"] = Cell(84, 92, 64, 46)
    cells["mark"] = Cell(36, 138, 48, 46)
    cells["arch3"] = Cell(84, 138, 48, 31)
    cells["arch4"] = Cell(132, 138, 64, 31)
    return cells, (196, 184)


CELLS, SHEET = _cells()

_SHEETS: Dict[str, pygame.Surface] = {}


def sheet_of(world: str) -> pygame.Surface:
    sheet = _SHEETS.get(world)
    if sheet is None:
        from scripts.asset_manager import AssetManager

        sheet = _SHEETS[world] = AssetManager.get().get_image_alpha(f"ruins/{world}.png")
    return sheet


def _put(surf: pygame.Surface, world: str, name: str, x: int, y: int, k: int, rows: Tuple[int, int] = (0, 0)) -> None:
    """Blit piece `name` (or `rows`: from, count) with its top left at (x, y), in game pixels."""
    sheet = sheet_of(world)
    cell = CELLS[name]
    skip, high = rows if rows[1] else (0, cell.h)
    area = (cell.x * k, (cell.y + skip) * k, cell.w * k, high * k)
    surf.blit(sheet if k == 1 else hd.twin(sheet), (x * k, y * k), area)


def pillar(
    surf: pygame.Surface, world: str, cx: int, top: int, bottom: int, whole: bool, pick: int, density: int
) -> None:
    """A pillar around column `cx` from the ceiling at `top` down to `bottom`, onto its
    foot; or, `whole` False, broken off there."""
    cap, foot, broken = CELLS["cap"], CELLS["foot"], CELLS["broken"]
    end = bottom - (4 if whole else broken.h)
    shaft_x = cx - CELLS["shaft"].w // 2
    _put(surf, world, "shaft", shaft_x, top, density, (pick % SHAFT_SPARE, max(1, end - top)))
    if whole:
        _put(surf, world, "foot", cx - foot.w // 2, bottom + 1 - foot.h, density)
    else:
        _put(surf, world, "broken", shaft_x, end, density)
    _put(surf, world, "cap", cx - cap.w // 2, top, density)


def choose(world: str, tiles: int, room: int, pick: int) -> Tuple[str, str, int]:
    """What stands on `tiles` tiles of ground with `room` free tiles over them:
    (kind, piece, its height in tiles)."""
    side = (pick >> 3) & 1
    if room >= 3 and tiles >= 3:
        if pick % 8 < 2 and world != "mars":
            return "ruin_wall", "mark", 3
        if pick % 8 < 5:
            return "arch", f"gate{tiles}", 3
    if room >= 2:
        if tiles >= 3 and pick % 8 < 4:
            return "arch", f"arch{tiles}", 2
        if pick % 8 < 7:
            return "ruin_wall", f"wall{tiles}_{side}", 2
    return "ruin_wall", f"low{tiles}_{side}", 1


def stand(surf: pygame.Surface, world: str, piece: str, x: int, width: int, ground: int, density: int) -> None:
    """Put `piece` in the middle of `width` pixels from `x`, its foot one pixel in the ground."""
    cell = CELLS[piece]
    _put(surf, world, piece, x + (width - cell.w) // 2, ground + 1 - cell.h, density)


__all__ = ["CELLS", "SHEET", "WORLDS", "choose", "pillar", "stand"]
