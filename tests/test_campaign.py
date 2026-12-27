"""The campaign order (data/levels.json, tools/campaign.py) and the code that follows it."""

import json
import os

import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ["NINJA_GAME_TESTING"] = "1"

from scripts import level_cache, level_info  # noqa: E402
from scripts.progress_tracker import ProgressTracker  # noqa: E402
from tools import campaign  # noqa: E402


def test_the_campaign_lists_every_map_once():
    assert campaign.problems(campaign.load(), campaign.map_ids()) == []


def test_levels_json_is_written_as_it_is_kept():
    with open(campaign.LEVELS_FILE, encoding="utf-8") as f:
        assert campaign.dumps(campaign.load()) == f.read()


def test_the_page_about_the_campaign_is_in_step():
    """docs/campaign.md takes its tables from data/levels.json: python -m tools.campaign docs."""
    with open(campaign.DOCS_FILE, encoding="utf-8") as f:
        page = f.read()
    assert campaign.docs_text(campaign.load(), page) == page
    levels = [level for chapter in campaign.load()["chapters"] for level in chapter["levels"]]
    assert all(level["setting"] and level["gameplay"] for level in levels)


def test_a_level_is_changed_in_place_and_keeps_the_order_of_its_fields():
    data = _data()
    campaign.change(data, 1, targets=[3, 5, 8], setting="Up", solo=True)
    assert list(campaign.entry(data, 1).items()) == [
        ("id", 1),
        ("name", "a1"),
        ("setting", "Up"),
        ("targets", [3, 5, 8]),
        ("solo", True),
    ]
    campaign.change(data, 1, targets=None, solo=False)
    assert campaign.entry(data, 1) == {"id": 1, "name": "a1", "setting": "Up"}
    assert campaign.order(data) == [0, 1, 2, 5]
    assert campaign.entry(data, 77) is None


def _data():
    return {
        "chapters": [
            {"name": "A", "levels": [{"id": 0, "name": "a0"}, {"id": 1, "name": "a1"}]},
            {"name": "B", "levels": [{"id": 2, "name": "b2"}, {"id": 5, "name": "b5"}]},
        ]
    }


def test_move_and_add_keep_ids_and_change_only_the_place():
    data = _data()
    campaign.move(data, 5, after=0)
    assert campaign.order(data) == [0, 5, 1, 2]
    campaign.move(data, 0, before=2)
    assert campaign.order(data) == [5, 1, 0, 2]
    campaign.add(data, 6, "new", "", after=1)
    assert campaign.order(data) == [5, 1, 6, 0, 2]
    assert campaign.next_id(data, [0, 1, 2, 5, 6, 9]) == 10
    with pytest.raises(SystemExit):
        campaign.add(data, 6, "again", "", after=0)


def test_problems_name_what_is_wrong():
    data = _data()
    data["chapters"][1]["levels"].append({"id": 1, "name": "a0"})
    found = campaign.problems(data, [0, 1, 2, 3])
    assert any("listed twice" in p for p in found)
    assert any("map 3 is not in the campaign" in p for p in found)
    assert any("level 5 is listed but has no map" in p for p in found)
    assert any("'a0' is used twice" in p for p in found)


@pytest.fixture
def small_campaign(tmp_path, monkeypatch):
    maps = tmp_path / "maps"
    maps.mkdir()
    for lvl in (0, 1, 2, 7, 9):
        (maps / f"{lvl}.json").write_text("{}")
    levels = tmp_path / "levels.json"
    data = _data()
    data["chapters"][0]["levels"].insert(1, {"id": 7, "name": "late"})  # 7 is played second
    data["chapters"][1]["levels"].pop()  # no map 5
    levels.write_text(json.dumps(data))
    monkeypatch.setattr(level_cache, "MAPS_DIR", str(maps))
    monkeypatch.setattr(level_info, "LEVELS_FILE", str(levels))
    level_info.reload()
    level_cache.invalidate_level_cache()
    yield
    level_info.reload()
    level_cache.invalidate_level_cache()


def test_levels_come_in_campaign_order_then_unlisted_by_id(small_campaign):
    assert level_cache.list_levels() == [0, 7, 1, 2, 9]
    assert level_info.level_number(7) == 2 and level_info.level_number(1) == 3


def test_finishing_a_level_unlocks_the_next_in_campaign_order(small_campaign):
    tracker = ProgressTracker()
    assert tracker.unlock_next(0) == 7
    assert tracker.unlock_next(7) == 1
