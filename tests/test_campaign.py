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


def _story():
    """Two chapters, one with a last word of its own, and the lines on their level cards."""
    data = {
        "chapters": [
            {"name": "One", "levels": [{"id": n, "name": f"a{n}"} for n in (0, 1, 2)]},
            {"name": "Two", "levels": [{"id": n, "name": f"b{n}"} for n in (3, 4)]},
        ]
    }
    lines = {"1.1": "zero", "1.2": "one", "1.end": "two", "2.1": "three", "2.2": "four"}
    return data, {"menu": "Menu", **{f"story.chapter_{k}": v for k, v in lines.items()}, "last": "Last"}


def _told(data, texts):
    return {lvl: texts.get(key) for lvl, key in campaign.line_keys(data, texts).items()}


def test_the_levels_keep_their_lines_when_one_comes_in_or_leaves_the_chapter():
    before, texts = _story()
    assert _told(before, texts) == {0: "zero", 1: "one", 2: "two", 3: "three", 4: "four"}
    after, _ = _story()
    campaign.add(after, 9, "new", "New", after=0)
    new = campaign.carry_lines(before, after, texts)
    assert _told(after, new) == {0: "zero", 9: None, 1: "one", 2: "two", 3: "three", 4: "four"}
    assert list(new)[0] == "menu" and list(new)[-1] == "last" and "story.chapter_1.2" not in new
    # into another chapter: it takes its line along, and none is left over
    after, _ = _story()
    campaign.move(after, 1, before=4)
    new = campaign.carry_lines(before, after, texts)
    assert _told(after, new) == {0: "zero", 2: "two", 3: "three", 1: "one", 4: "four"}
    assert sorted(new.values()) == sorted(texts.values())
    # within a chapter the story stays in order: the lines belong to the places
    after, _ = _story()
    campaign.move(after, 0, after=1)
    assert campaign.carry_lines(before, after, texts) == texts


def test_a_level_comes_with_a_card_and_medal_times():
    data, texts = _story()
    assert campaign.card(1, data, texts) == {"id": 1, "name": "a1", "line": "one"}
    assert campaign.card("a-draft", data, texts) is None
    assert campaign.medal_times(60) == [60, 90, 125]
    for seconds in (1, 5, 14, 16, 300):
        gold, silver, bronze = campaign.medal_times(seconds)
        assert 0 < gold < silver < bronze


def test_a_campaign_that_could_not_be_read_is_read_again(monkeypatch, tmp_path):
    level_info.reload()
    with monkeypatch.context() as elsewhere:
        elsewhere.chdir(tmp_path)
        assert level_info.campaign_order() == []
    assert level_info.campaign_order()
