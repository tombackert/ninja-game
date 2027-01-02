"""Several levels in a row without the player's save (tools/play.py)."""

import json
import os

import pytest

from scripts.save_file import read
from tools import play


def _json(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def saves(tmp_path):
    folder = tmp_path / "saves"
    folder.mkdir()
    (folder / "settings.json").write_text(json.dumps({"music_volume": 0.3, "playable_levels": {"5": True}}))
    return folder


def test_a_draft_has_a_number_that_stays_and_medals_from_its_planned_run():
    wheel = play.find("wheel")
    assert wheel.id == play.find(str(wheel.path)).id == play.draft_id("wheel") and wheel.id >= play.DRAFT_IDS[0]
    assert wheel.name == "Wheel"
    assert wheel.targets[0] < wheel.targets[1] < wheel.targets[2]


def test_a_level_of_the_campaign_keeps_its_card():
    galleon = play.find("23")
    assert (galleon.id, galleon.name) == (23, "Sunken Galleon") and len(galleon.targets) == 3


def test_an_unknown_level_says_which_map_is_missing():
    with pytest.raises(SystemExit, match="nowhere.json is missing"):
        play.find("nowhere")


def test_the_levels_are_a_campaign_of_their_own_beside_the_save(tmp_path, saves):
    entries = [play.find("wheel"), play.find("23")]
    play.prepare(entries, 1, tmp_path / "play", saves)
    data = tmp_path / "play" / "data"
    chapters = _json(data / "levels.json")["chapters"]
    assert [level["id"] for level in chapters[0]["levels"]] == [entries[0].id, 23]
    assert sorted(os.listdir(data / "maps")) == sorted(f"{entry.id}.json" for entry in entries)
    assert (data / "images").is_symlink() and not (data / "strings.json").is_symlink()
    settings = read(str(data / "settings.json"))
    assert settings["selected_level"] == 23 and settings["music_volume"] == 0.3
    assert settings["playable_levels"] == {str(entries[0].id): True, "23": True}
    assert _json(saves / "settings.json")["playable_levels"] == {"5": True}


def test_a_second_test_play_keeps_what_was_played_and_drops_the_other_maps(tmp_path, saves):
    home = tmp_path / "play"
    play.prepare([play.find("wheel"), play.find("23")], 0, home, saves)
    (home / "data" / "best_times.json").write_text("{}")
    play.prepare([play.find("23")], 0, home, saves)
    assert os.listdir(home / "data" / "maps") == ["23.json"]
    assert (home / "data" / "best_times.json").is_file()
