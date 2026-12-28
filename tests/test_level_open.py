"""A level is changed by code through its map file (tools/worlds/builder.py Level.open)."""

import pytest

from scripts import map_format
from scripts.level_cache import list_levels
from tools.worlds.builder import Level


@pytest.mark.parametrize("level", list_levels())
def test_every_level_opens_and_comes_back_as_it_is(level):
    """Nothing the editor put on the map is lost when a script changes the level."""
    with open(f"data/maps/{level}.json", encoding="utf-8") as f:
        assert map_format.dumps(Level.open(level).to_json()) == f.read()


def test_a_change_by_code_keeps_everything_else(tmp_path):
    lv = Level.open(21)
    lv.rect(1, 20, 3, 20)
    lv.coin(2, 19)
    lv.looks[(2, 20)] = 7
    lv.note(1, 19, 3, 20, "a ledge to rest on")
    path = lv.save(str(tmp_path))
    old, new = map_format.load("data/maps/21.json")["map_data"], map_format.load(path)["map_data"]
    added = {"1;20", "2;20", "3;20", "2;19"}
    assert set(new["tilemap"]) - set(old["tilemap"]) == added
    assert {k: t for k, t in new["tilemap"].items() if k not in added} == old["tilemap"]
    assert new["tilemap"]["2;20"]["variant"] == 7
    assert new["notes"][:-1] == old["notes"] and new["about"] == old["about"] and new["route"] == old["route"]
    order = [t["pos"] for t in new["tilemap"].values() if t["type"] not in map_format.LETTERS]
    assert order[:-1] == [t["pos"] for t in old["tilemap"].values() if t["type"] not in map_format.LETTERS]
    assert order[-1] == [2, 19]  # new objects come last: the enemies start in the order they did


def test_a_level_from_scratch_never_replaces_a_map(tmp_path):
    def small():
        lv = Level(7, "stone")
        lv.rect(0, 5, 9, 6)
        lv.spawn(1, 4)
        lv.flag(8, 4)
        return lv

    lv = small()
    path = lv.save(str(tmp_path))
    lv.coin(4, 4)
    lv.save(str(tmp_path))  # its own file: fine
    before = open(path).read()
    with pytest.raises(FileExistsError, match="Level.open"):
        small().save(str(tmp_path))
    assert open(path).read() == before
    small().save(str(tmp_path), overwrite=True)
    assert open(path).read() != before
