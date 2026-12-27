"""What a level has that its last commit had not, tile by tile (C in the editor)."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field

from scripts import map_format
from tools.editor.document import Document, cell_of


@dataclass
class Diff:
    known: bool = False  # the level is in the last commit
    added: set = field(default_factory=set)
    changed: set = field(default_factory=set)
    gone: dict = field(default_factory=dict)  # cell -> the tile that was there (None: water)
    other: list = field(default_factory=list)  # names of fields that differ: route, notes, ...

    def __bool__(self) -> bool:
        return bool(self.added or self.changed or self.gone or self.other)

    def piece(self, cell: tuple) -> set:
        """The change at a tile, with all that hangs together with it."""
        left = self.added | self.changed | set(self.gone)
        if cell not in left:
            return set()
        piece, edge = {cell}, [cell]
        while edge:
            x, y = edge.pop()
            near = {(x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)} & left - piece
            piece |= near
            edge += near
        return piece

    def text(self) -> str:
        if not self.known:
            return "not in the last commit yet"
        parts = [
            f"{len(cells)} {word}"
            for cells, word in ((self.added, "new"), (self.changed, "changed"), (self.gone, "gone"))
            if cells
        ]
        return ", ".join([*parts, *self.other]) or "as in the last commit"


PUT_BACK = "Take the change back"


def committed(path: str, rev: str = "HEAD") -> dict | None:
    """The map file as `rev` has it, None if it is not there (or this is no git clone)."""
    where = os.path.relpath(os.path.abspath(path), os.getcwd()).replace(os.sep, "/")
    try:
        out = subprocess.run(["git", "show", f"{rev}:./{where}"], capture_output=True, timeout=10, check=True)
        return map_format.loads(out.stdout.decode("utf-8"), map_format.map_id_of(path))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None


def compare(old: dict | None, doc: Document) -> Diff:
    if old is None:
        return Diff()
    was = Document(doc.name, old, doc.path)
    out = Diff(known=True)
    for key, tile in doc.tiles.items():
        before = was.tiles.get(key)
        if before is None:
            out.added.add(cell_of(key))
        elif before != tile and (before["type"] != tile["type"] or not map_format.is_ground(tile)):
            out.changed.add(cell_of(key))
    for key, tile in was.tiles.items():
        if key not in doc.tiles:
            out.gone[cell_of(key)] = tile
    for cell, flow in doc.water.items():
        if cell not in was.water:
            out.added.add(cell)
        elif was.water[cell] != flow:
            out.changed.add(cell)
    for cell in was.water:
        if cell not in doc.water:
            out.gone.setdefault(cell, None)
    names = {"offgrid", "route", "hints", "scenery", "boss", "background", "clouds"}
    names |= set(doc.map.extras) | set(was.map.extras)
    out.other = [name for name in sorted(names) if (doc.get(name) or None) != (was.get(name) or None)]
    return out


def put_back(doc: Document, old: dict, cells) -> bool:
    """Make these cells what the last commit had there (one step)."""
    was = Document(doc.name, old, doc.path)
    with doc.step(PUT_BACK):
        for cell in cells:
            doc.put(cell, was.at(cell))
            doc.pour(cell, was.water.get(cell))
    return bool(doc.done) and doc.done[-1].label == PUT_BACK
