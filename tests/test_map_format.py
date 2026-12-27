"""The map files (scripts/map_format.py): lossless, one way to write a map, small diffs."""

import copy
import difflib
import glob
import json
import os

import pytest

from scripts import map_format
from scripts.autotile import variant_at

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAPS = sorted(glob.glob(os.path.join(ROOT, "data", "maps", "*.json")))


def _map(rows=("ggg..", "sss"), at=(0, 5), **more) -> dict:
    raw = {"format": 3, "ground": {"at": list(at), "key": {"g": "grass", "s": "stone"}, "rows": list(rows)}, **more}
    return map_format.loads(json.dumps(raw), 7)


@pytest.mark.parametrize("path", MAPS, ids=[os.path.basename(p) for p in MAPS])
def test_a_map_file_is_written_the_one_way_the_editor_writes_it(path):
    """So a save in the editor changes the lines that were edited and no other."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    data = map_format.load(path)
    assert map_format.dumps(data) == text
    assert map_format.load_meta(path) == {k: v for k, v in data["meta_data"].items() if k not in ("map", "version")}


def test_ground_objects_and_everything_else_come_back_as_they_were():
    data = map_format.empty_map(7)
    data["meta_data"].update(background="background-mars.png", clouds=False)
    md = data["map_data"]
    for x, y, kind in ((-3, 0, "mars"), (-2, 0, "mars"), (40, 9, "stone")):
        md["tilemap"][f"{x};{y}"] = {"type": kind, "variant": 1, "pos": [x, y]}
    md["tilemap"]["-3;0"]["variant"] = 0
    md["tilemap"]["-2;0"]["variant"] = 5  # set by hand: its neighbors would give 2
    objects = [
        {"type": "spawners", "variant": 0, "pos": [-3, -1]},
        {"type": "flamejet", "variant": 2, "pos": [5, 5], "period": 140, "on": 40, "phase": 10},
        {"type": "spawners", "variant": 3, "pos": [-2, -1]},
    ]
    for tile in objects:
        md["tilemap"]["{};{}".format(*tile["pos"])] = tile
    md["offgrid"] = [{"type": "checkpoint", "variant": 0, "pos": [80, 448]}]
    md["water"] = [[3, 0, 9, 2]]
    md["notes"] = [{"at": [1, 2], "text": 'the "long" way, über den Berg'}]
    md["obstacles"] = [{"name": "x", "box": [0, 0, 1, 1]}]
    md["something_new"] = {"a": 1}
    text = map_format.dumps(data)
    back = map_format.loads(text, 7)
    assert back["meta_data"] == data["meta_data"]
    assert back["map_data"] == md
    assert [t for t in back["map_data"]["tilemap"].values() if t["type"] not in map_format.LETTERS] == objects
    assert map_format.dumps(back) == text
    assert '"looks"' in text and "über" in text


def test_old_files_still_load_and_lose_only_their_clutter(tmp_path):
    old = {
        "meta_data": {
            "map": "test_level",
            "music": "data/music/music_0.wav",
            "timer": {"current_time": "00:00:00", "start_time": "00:00:00"},
            "version": 2,
            "background": "background-desert.png",
        },
        "entities_data": {"players": [], "enemies": []},
        "map_data": {"tilemap": {"1;2": {"type": "sand", "variant": 1, "pos": [1, 2]}}, "tile_size": 16, "offgrid": []},
    }
    path = tmp_path / "9.json"
    path.write_text(json.dumps(old))
    data = map_format.load(str(path))
    assert data == old
    map_format.save(str(path), data)
    new = map_format.load(str(path))
    assert new["map_data"] == old["map_data"]
    assert new["meta_data"] == {"map": 9, "version": 2, "background": "background-desert.png"}
    assert os.listdir(tmp_path) == ["9.json"]  # nothing left of the way it was written


def test_the_order_the_ground_was_drawn_in_leaves_no_trace_but_that_of_the_objects_stays():
    data = _map(
        objects=[{"type": "spawners", "variant": 1, "pos": [4, 4]}, {"type": "spawners", "variant": 0, "pos": [0, 4]}]
    )
    turned = copy.deepcopy(data)
    tiles = turned["map_data"]["tilemap"]
    ground = [k for k, t in tiles.items() if t["type"] in map_format.LETTERS]
    for key in reversed(ground):
        tiles[key] = tiles.pop(key)
    assert map_format.dumps(turned) == map_format.dumps(data)
    first = tiles.pop("4;4")
    tiles["4;4"] = first  # the enemies now start in another order, and the game goes by it
    assert map_format.dumps(turned) != map_format.dumps(data)


def test_a_small_edit_is_a_small_diff():
    path = os.path.join(ROOT, "data", "maps", "10.json")
    data = map_format.load(path)
    before = map_format.dumps(data)
    tiles = data["map_data"]["tilemap"]
    x, y = next(t["pos"] for t in tiles.values() if t["type"] == "stone")
    del tiles[f"{x};{y}"]
    kinds = {tuple(t["pos"]): t["type"] for t in tiles.values()}
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):  # as the editor does: the neighbors join up anew
        near = tiles.get(f"{x + dx};{y + dy}")
        if near and near["type"] in map_format.LETTERS:
            near["variant"] = variant_at(kinds, x + dx, y + dy)
    diff = list(difflib.unified_diff(before.splitlines(), map_format.dumps(data).splitlines(), n=0, lineterm=""))
    assert len(diff) == 5  # two lines of file names, one of the place, one row taken out and one put in


@pytest.mark.parametrize(
    "broken",
    [
        {"objects": [{"type": "coin", "variant": 0, "pos": [0, 5]}]},  # inside the ground
        {"ground": {"at": [0, 0], "key": {"g": "grass"}, "rows": ["gx"]}},
        {"format": 99},
    ],
)
def test_a_broken_file_says_so_with_its_name(tmp_path, broken):
    raw = json.loads(map_format.dumps(_map())) | broken
    path = tmp_path / "3.json"
    path.write_text(json.dumps(raw))
    with pytest.raises(map_format.MapError, match="3.json"):
        map_format.load(str(path))


def test_a_failed_save_leaves_the_old_map(tmp_path):
    path = tmp_path / "3.json"
    map_format.save(str(path), _map())
    before = path.read_text()
    with pytest.raises(AttributeError):
        map_format.save(str(path), _map(objects=[{"type": "coin", "variant": 0, "pos": [9, 9]}]) | {"map_data": None})
    assert path.read_text() == before and os.listdir(tmp_path) == ["3.json"]


def test_the_play_hash_goes_by_what_plays(tmp_path):
    path = str(tmp_path / "3.json")
    data = _map()
    map_format.save(path, data)
    name = map_format.play_hash(path)
    data["map_data"]["notes"] = [{"at": [0, 0], "text": "better so"}]
    data["map_data"]["route"] = [{"x0": 1, "y0": 4, "x1": 1, "y1": 4}]
    data["meta_data"]["background"] = "background-mars.png"
    map_format.save(path, data)
    assert map_format.play_hash(path) == name
    with open(path, "w") as f:
        json.dump(data, f)  # the same map in the old format
    assert map_format.play_hash(path) == name
    del data["map_data"]["tilemap"]["0;5"]
    map_format.save(path, data)
    assert map_format.play_hash(path) != name
