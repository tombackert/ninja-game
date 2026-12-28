"""Autotiling: each terrain tile's look from its same-type neighbors (scripts/tilemap.py)."""

import glob
import itertools
import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

from scripts import map_format  # noqa: E402
from scripts.autotile import AUTOTILE_MAP, AUTOTILE_SIDES, autotile_variant  # noqa: E402
from scripts.tilemap import Tilemap  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TYPES = {"#": "grass", "o": "stone", "^": "spikes"}


def autotiled(*rows: str) -> list[str]:
    """Autotile a map drawn as rows ('#' grass, 'o' stone, '^' spikes of variant 9,
    '.' empty, every terrain tile starting as variant 0) and draw its variants."""
    tm = Tilemap.__new__(Tilemap)
    tm.tilemap = {
        f"{x};{y}": {"type": TYPES[c], "variant": 9 if c == "^" else 0, "pos": [x, y]}
        for y, row in enumerate(rows)
        for x, c in enumerate(row)
        if c != "."
    }
    tm.autotile()
    return [
        "".join(str(tm.tilemap[f"{x};{y}"]["variant"]) if c != "." else "." for x, c in enumerate(row))
        for y, row in enumerate(rows)
    ]


def test_every_neighbor_set_has_a_variant_of_the_tilesets():
    sets = [s for n in range(5) for s in itertools.combinations(AUTOTILE_SIDES, n)]
    assert len(sets) == len(AUTOTILE_MAP) == 16
    for neighbors in sets:
        assert 0 <= autotile_variant(neighbors) <= 8, neighbors


def test_blocks_get_their_corners_edges_and_inside():
    assert autotiled("##", "##") == ["02", "64"]
    assert autotiled("###", "###", "###") == ["012", "783", "654"]


def test_one_tile_thin_shapes_take_the_closest_look():
    assert autotiled("#") == ["1"]
    assert autotiled("##") == ["02"]
    assert autotiled("####") == ["0112"]
    assert autotiled("#", "#") == ["1", "5"]
    assert autotiled("#", "#", "#", "#") == ["1", "7", "7", "5"]


def test_thin_shapes_on_blocks():
    assert autotiled(".#.", "###", "###") == [".1.", "082", "654"]
    assert autotiled("###", ".#.", ".#.") == ["012", ".7.", ".5."]
    assert autotiled("###.", "####") == ["012.", "6552"]


def test_only_terrain_of_the_same_type_joins_up():
    assert autotiled("#o#") == ["111"]
    assert autotiled("#^#", "###") == ["191", "614"]


def test_shipped_maps_are_autotiled():
    paths = sorted(glob.glob(os.path.join(ROOT, "data", "maps", "*.json"))) + [os.path.join(ROOT, "data", "menu.json")]
    assert len(paths) > 40
    for path in paths:
        data = map_format.load(path)
        tm = Tilemap.__new__(Tilemap)
        tm.tilemap = data["map_data"]["tilemap"] if "map_data" in data else data["tilemap"]
        shipped = {loc: tile.get("variant") for loc, tile in tm.tilemap.items()}
        tm.autotile()
        off = [loc for loc, tile in tm.tilemap.items() if tile.get("variant") != shipped[loc]]
        assert not off, (os.path.basename(path), off[:5])
