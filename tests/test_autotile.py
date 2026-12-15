"""Autotiling: each terrain tile's look from its same-type neighbors (scripts/tilemap.py)."""

import itertools
import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

from scripts.tilemap import AUTOTILE_MAP, AUTOTILE_SIDES, Tilemap, autotile_variant  # noqa: E402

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
