"""How a level is written down: data/maps/<id>.json.

A map file is the only source of its level. The game, the editor and every
level tool read it through this module, and it is made to be read and compared
by people too: the ground is drawn in rows of characters, everything else has a
line of its own, and what follows from the rest is not in it. So `git diff`
shows an edit as what it is, two blocks less in a row or one enemy moved.

    {
     "format": 3,
     "meta": {"background": "background-lagoon.png"},
     "about": ["The idea of the level, a paragraph a line."],
     "ground": {
      "at": [0, 8],                      the tile of the first character
      "key": {"g": "grass", "s": "stone"},
      "rows": [
       "ggggg....sss",                   "." is air; none at the end of a row
       "sssss"
      ]
     },
     "objects": [                        all other tiles of the grid, in the order
      {"type": "spawners", "variant": 0, "pos": [2, 7]},        the game sets them up
      ...
     ],
     "offgrid": [...],                   objects between the tiles (pos in pixels)
     "water": [[12, 0, 4, 0]],           runs [row, from, to, flow] (scripts/water.py)
     "route": [...],                     the planner's waypoints (tools/worlds/mapfile.py)
     "hints": [...], "boss": {...}, "scenery": [...],
     "obstacles": [...],                 for the shortcut checker (tools/worlds/shortcuts.py)
     "waivers": [{"rule": "sealed", "why": "..."}],     for the lint (tools/worlds/lint.py)
     "parts": [{"at": [0, 8, 22, 30], "name": "Beach"}],        for whoever edits the level
     "notes": [{"at": [6, 9, 9, 12], "text": "a rest before the climb"}]        next
    }

Only "format" and "ground" are always there. How a ground tile looks (its
variant) follows from its neighbors (scripts/autotile.py); one that was set by
hand is listed under "looks" as [x, y, variant].

In memory a map keeps the shape it always had (schema version 2, also that of
the saved games): {"meta_data", "entities_data", "map_data"} with
map_data["tilemap"] = {"x;y": {"type", "variant", "pos"}}. `loads` still reads
files written that way.
"""

from __future__ import annotations

import hashlib
import json
import os

from scripts.autotile import BY_BITS, variant_at

FORMAT = 3
SCHEMA = 2  # of a map in memory, and of the saved games
TILE_SIZE = 16
AIR = "."
# The letter of each ground (scripts/ground.py KINDS)
LETTERS = {"grass": "g", "stone": "s", "sand": "a", "mars": "m", "reef": "r", "wreck": "w", "jungle": "j"}
# The rows start at a multiple of this, so that ground added on the left rarely moves them all
SNAP = 16
# Lists of map_data written one entry per line, in this order; further keys follow as they come
LISTS = ("offgrid", "water", "route", "hints", "scenery", "obstacles", "waivers", "parts", "notes")
# Left over in old files: the run's clock, the map's own id and the one song of the first versions
_JUNK_META = ("timer", "map", "version")
_OLD_MUSIC = "data/music/music_0.wav"


class MapError(ValueError):
    """A map file that cannot be read, with the reason."""


def empty_map(map_id=None) -> dict:
    """A map with nothing in it, as it is held in memory."""
    return {
        "meta_data": {"version": SCHEMA} if map_id is None else {"map": map_id, "version": SCHEMA},
        "entities_data": {"players": [], "enemies": []},
        "map_data": {"tilemap": {}, "tile_size": TILE_SIZE, "offgrid": []},
    }


def map_id_of(path: str):
    """The id a map file is named after: a number for a campaign level, else its name."""
    name = os.path.splitext(os.path.basename(path))[0]
    return int(name) if name.isdigit() else name


# --- reading -----------------------------------------------------------------


def load(path: str) -> dict:
    """The map in file `path`, in any format."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    try:
        return loads(text, map_id_of(path))
    except (KeyError, IndexError, TypeError, ValueError) as e:
        raise MapError(f"{path}: {type(e).__name__}: {e}") from e


def loads(text: str, map_id=None) -> dict:
    raw = json.loads(text)
    fmt = raw.get("format") if isinstance(raw, dict) else None
    if fmt is None:
        return raw  # schema 1 or 2, as it is in memory
    if fmt != FORMAT:
        raise MapError(f"format {fmt}, this version reads up to {FORMAT}")
    data = empty_map(map_id)
    data["meta_data"] = {**data["meta_data"], **raw.get("meta", {})}
    md = data["map_data"]
    md["tile_size"] = raw.get("tile_size", TILE_SIZE)
    tilemap = md["tilemap"] = _read_ground(raw["ground"])
    for x, y, variant in raw.get("looks", ()):
        tilemap[f"{x};{y}"]["variant"] = variant
    for tile in raw.get("objects", ()):
        x, y = tile["pos"]
        key = f"{x};{y}"
        if key in tilemap:
            raise MapError(f"{tile['type']} at {x},{y}: {tilemap[key]['type']} is there already")
        tilemap[key] = tile
    for key, value in raw.items():
        if key not in ("format", "meta", "tile_size", "ground", "looks", "objects"):
            md[key] = value
    return data


def _read_ground(ground: dict) -> dict:
    ox, oy = ground["at"]
    key = ground["key"]
    rows = ground["rows"]
    width = max(map(len, rows), default=0) + 1  # one of air on the right, also the left neighbor of column 0
    padded = [row.ljust(width, AIR) for row in rows]
    none = AIR * width
    tilemap: dict = {}
    look = BY_BITS
    for j, row in enumerate(padded):
        above = padded[j - 1] if j else none
        below = padded[j + 1] if j + 1 < len(padded) else none
        y = oy + j
        for i, letter in enumerate(row):
            if letter == AIR:
                continue
            # (bits in the order of autotile.AUTOTILE_SIDES: right, left, above, below)
            bits = (row[i + 1] == letter) | (row[i - 1] == letter) << 1
            bits |= (above[i] == letter) << 2 | (below[i] == letter) << 3
            x = ox + i
            tilemap[f"{x};{y}"] = {"type": key[letter], "variant": look[bits], "pos": [x, y]}
    return tilemap


def load_meta(path: str) -> dict:
    """The meta data (background, clouds, music) of a map file: from its first lines, without reading all of it."""
    with open(path, encoding="utf-8") as f:
        first, version, meta = (f.readline() for _ in range(3))
    if (first, version) != ("{\n", f' "format": {FORMAT},\n'):
        return load(path).get("meta_data", {})
    name = ' "meta": '
    return json.loads(meta[len(name) :].strip().rstrip(",")) if meta.startswith(name) else {}


# --- writing -----------------------------------------------------------------


def save(path: str, data: dict) -> None:
    """Write map `data` to `path`, all or nothing: whoever reads the file while the
    editor saves (a running game, git) sees the old map or the new one."""
    write_text(path, dumps(data))


def write_text(path: str, text: str) -> None:
    part = f"{path}.{os.getpid()}.part"
    try:
        with open(part, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(part, path)
    finally:
        if os.path.exists(part):
            os.remove(part)


def dumps(data: dict) -> str:
    """Map `data` (in memory shape) as the text of its file. The same map is always the
    same text, whatever order its ground was drawn in."""
    md = data.get("map_data", data)
    out = [f' "format": {FORMAT}']
    meta = {k: v for k, v in sorted((data.get("meta_data") or {}).items()) if k not in _JUNK_META}
    if meta.get("music") == _OLD_MUSIC:
        del meta["music"]
    if meta:
        out.append(f' "meta": {_line(meta)}')
    if md.get("tile_size", TILE_SIZE) != TILE_SIZE:
        out.append(f' "tile_size": {md["tile_size"]}')
    out += _list_text("about", md.get("about"))
    kinds = {}
    objects = []
    for tile in md["tilemap"].values():
        x, y = tile["pos"]
        if is_ground(tile):
            kinds[(int(x), int(y))] = tile["type"]
        else:
            objects.append({"type": tile["type"], "variant": tile.get("variant", 0), "pos": tile["pos"], **tile})
    out.append(_ground_text(kinds))
    looks = []
    for tile in md["tilemap"].values():
        if is_ground(tile):
            x, y = int(tile["pos"][0]), int(tile["pos"][1])
            if tile.get("variant", 0) != variant_at(kinds, x, y):
                looks.append([x, y, tile.get("variant", 0)])
    out += _list_text("looks", sorted(looks, key=lambda t: (t[1], t[0])))
    out += _list_text("objects", objects)
    out += [line for key in LISTS for line in _list_text(key, md.get(key))]
    for key, value in sorted(md.items()):
        if key not in ("tilemap", "tile_size", "about", *LISTS) and value not in (None, [], {}):
            out += _list_text(key, value) if isinstance(value, list) else [f" {_line(key)}: {_line(value)}"]
    return "{\n" + ",\n".join(out) + "\n}\n"


def is_ground(tile: dict) -> bool:
    """True for a tile that the rows draw: ground with nothing else to say."""
    return tile["type"] in LETTERS and len(tile) <= 3


def _line(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def _list_text(key: str, rows) -> list:
    if not rows:
        return []
    return [f' "{key}": [\n' + ",\n".join(f"  {_line(row)}" for row in rows) + "\n ]"]


def _ground_text(kinds: dict) -> str:
    if kinds:
        x0 = min(x for x, _ in kinds) // SNAP * SNAP
        y0, y1 = min(y for _, y in kinds), max(y for _, y in kinds)
        lines = [[AIR] * (max(x for x, _ in kinds) - x0 + 1) for _ in range(y1 - y0 + 1)]
        for (x, y), kind in kinds.items():
            lines[y - y0][x - x0] = LETTERS[kind]
        rows = ["".join(line).rstrip(AIR) for line in lines]
    else:
        x0 = y0 = 0
        rows = []
    used = set(kinds.values())
    key = {letter: kind for kind, letter in LETTERS.items() if kind in used}
    body = ",\n".join(f'   "{row}"' for row in rows)
    return (
        f' "ground": {{\n  "at": [{x0}, {y0}],\n  "key": {_line(key)},\n  "rows": ['
        + (f"\n{body}\n  " if rows else "")
        + "]\n }"
    )


# --- comparing ---------------------------------------------------------------


def play_hash(path: str) -> str:
    """A short name for how the map in file `path` plays: the same for two maps with the
    same ground, objects and water, whatever their notes, route, sky or music. The death
    log (scripts/death_log.py) marks its lines with it."""
    with open(path, encoding="utf-8") as f:
        raw = json.loads(f.read())
    if "format" not in raw:
        raw = json.loads(dumps(raw))
    plays = [raw.get(key) for key in ("ground", "objects", "offgrid", "water", "boss")]
    return hashlib.sha1(json.dumps(plays, sort_keys=True).encode()).hexdigest()[:12]


__all__ = [
    "FORMAT",
    "MapError",
    "dumps",
    "empty_map",
    "load",
    "load_meta",
    "loads",
    "map_id_of",
    "play_hash",
    "save",
    "write_text",
]
