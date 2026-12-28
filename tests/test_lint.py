"""The rules every level keeps (tools/worlds/lint.py), on every level and one by one."""

import copy
import os

import pytest

from scripts import map_format
from scripts.level_cache import list_levels
from tools.worlds import lint as L
from tools.worlds.builder import Level
from tools.worlds.mapfile import MapLevel
from tools.worlds.route import PLANS_DIR, plan_route


@pytest.mark.parametrize("level", list_levels())
def test_every_level_keeps_the_rules(level):
    """A level that breaks one on purpose says so in its map: "waivers"."""
    assert [str(f) for f in L.errors(L.lint_level(level))] == []


def _drafts() -> list[str]:
    """The levels with a name whose way is planned: finished, but without a place in the campaign."""
    names = (os.path.splitext(name)[0] for name in os.listdir(PLANS_DIR) if name.endswith(".json"))
    return sorted(name for name in names if not name.isdigit() and name != "calibration")


@pytest.mark.parametrize("name", _drafts())
def test_every_planned_draft_keeps_the_rules(name):
    assert [str(f) for f in L.errors(L.lint_level(name))] == []


def test_the_calibration_course_is_built_right():
    ml = MapLevel.load("calibration")
    assert [str(f) for f in L.errors(L.lint(ml, rules=L.STRUCTURE))] == []


def _level() -> Level:
    """Two halls of 40 tiles with the banner between them; nothing to find in it."""
    lv = Level(9100, "stone")
    lv.rect(0, 20, 60, 24)
    lv.rect(0, 5, 0, 19)
    lv.rect(60, 5, 60, 19)
    lv.rect(20, 10, 30, 10)
    lv.water(40, 20, 44, 22)
    lv.carve(41, 20, 43, 21)
    lv.spawn(3, 19)
    lv.checkpoint(28, 19)
    lv.flag(57, 19)
    lv.enemy(14, 19, "chaser")
    lv.coins(22, 9, 26)
    lv.wp(28, 19, 30, 19, ground=True, label="banner")
    lv.wp(57, 19, label="flag")
    return lv


def _map(lv: Level | None = None) -> dict:
    return copy.deepcopy((lv or _level()).to_json())


def _plan(data: dict) -> dict:
    ml = MapLevel(9100, data)
    res = plan_route(ml.solids(), ml.spawn_px, ml.route, ml.kill_y(), verbose=False)
    assert res.ok
    return {"spawn": ml.spawn_px, "frame_list": res.frames, "waypoints": ml.route}


@pytest.fixture(scope="module")
def planned():
    data = _map()
    return data, _plan(data)


def test_a_sound_level_has_no_findings(planned):
    data, plan = planned
    assert L.lint(MapLevel(9100, data), plan) == []


def _put(data, kind, x, y, variant=0, **fields):
    data["map_data"]["tilemap"][f"{x};{y}"] = {"type": kind, "variant": variant, "pos": [x, y], **fields}


def _take(data, *tiles):
    for x, y in tiles:
        del data["map_data"]["tilemap"][f"{x};{y}"]


def _md(data):
    return data["map_data"]


def _pocket(data, x, y):
    """A coin in a hole of the rock."""
    _put(data, "coin", x, y)
    for tile in ((x - 1, y), (x + 1, y), (x, y + 1)):
        _put(data, "stone", *tile)


COIN = {"type": "coin", "variant": 0, "pos": [90, 90]}
HALL = {"kind": "gatekeeper", "arena": [31, 12, 50, 19], "gates": []}
BREAK = {
    # rule: (what is done to the sound level, a word of what is found, the tile it is found at)
    "start": (lambda d: _put(d, "spawners", 9, 19), "second start", (9, 19)),
    "flag": (lambda d: _take(d, (57, 20)), "hangs", (57, 19)),
    "banner": (lambda d: _put(d, "crumble", 28, 20), "come back to", (28, 19)),
    "route": (lambda d: _md(d)["route"].pop(), "does not end at the flag", (28, 19)),
    "plan": (lambda d: [_put(d, "stone", 50, y, 7) for y in range(5, 20)], "plan the route again", None),
    "banner-middle": (lambda d: _md(d)["offgrid"][0].update(pos=[8 * 16, 18 * 16]), "not about halfway", (8, 18)),
    "enemy": (lambda d: _put(d, "spawners", 12, 15, 2), "no floor", (12, 15)),
    "enemy-room": (lambda d: [_put(d, "stone", x, 19, 1) for x in (12, 17)], "tiles to run", (14, 19)),
    "sealed": (lambda d: _pocket(d, 5, 25), "walled in", (5, 25)),
    "double": (lambda d: _md(d)["offgrid"].extend([dict(COIN), dict(COIN)]), "same place", (5, 5)),
    "mounted": (lambda d: _put(d, "spikes", 12, 12), "hang in the air", (12, 12)),
    "mover-path": (lambda d: _put(d, "sawblade", 57, 12, dx=4, dy=0), "runs through the rock at (60, 12)", (57, 12)),
    "water": (lambda d: _take(d, (40, 21), (39, 21)), "runs out", (39, 21)),
    "hint": (lambda d: _md(d).update(hints=[{"box": [1, 1, 2, 2], "text": "hint.nothing"}]), "no text", (1, 1)),
    "look": (lambda d: d["meta_data"].update(background="background-moon.png"), "no picture", None),
    "scenery": (lambda d: _md(d).update(scenery=[["torii/48x46", 9, 12]]), "stands on nothing", (9, 12)),
    "boss": (lambda d: _md(d).update(boss=dict(HALL)), "hole", (41, 20)),
}


@pytest.mark.parametrize("rule", [r.name for r in L.RULES if r.name != "card"])
def test_a_broken_level_is_told_where(planned, rule):
    data, plan = copy.deepcopy(planned[0]), planned[1]
    do, text, at = BREAK[rule]
    do(data)
    found = [f for f in L.lint(MapLevel(9100, data), plan) if f.rule == rule]
    assert found and text in found[0].text
    if at is not None:
        assert found[0].at[:2] == at


def test_a_level_of_the_campaign_has_all_that_its_card_shows(planned):
    ml = MapLevel(9100, copy.deepcopy(planned[0]))
    assert L.lint(ml, rules=("card",)) == []  # a draft has no card
    ml.card = {"name": "New", "setting": "Clouds", "line": "One line.", "gameplay": "Jumps", "targets": [1, 2, 3]}
    assert L.lint(ml, rules=("card",)) == []
    ml.card = {"name": "New", "setting": "Clouds", "line": "One line, " * 30, "gameplay": "Jumps"}
    assert [f.text.split(":")[0] for f in L.lint(ml, rules=("card",))] == [
        "no medal times yet",
        "the line of the tale is too long for the level card",
    ]


def test_a_level_can_waive_a_rule_and_says_why(planned):
    data = copy.deepcopy(planned[0])
    _put(data, "spikes", 12, 12)
    data["map_data"]["waivers"] = [{"rule": "mounted", "why": "they fall"}, {"rule": "sealed", "why": "a secret"}]
    found = L.lint(MapLevel(9100, data), planned[1])
    assert L.errors(found) == []
    assert [(f.rule, f.waived) for f in found] == [("waiver", ""), ("mounted", "they fall")]
    assert "sealed" in found[0].text  # a waiver nobody needs is told, so that it goes


def test_the_saved_plan_is_played_on_the_map_as_it_is_now(planned):
    data, plan = copy.deepcopy(planned[0]), planned[1]
    ml = MapLevel(9100, data)
    run = L.play_plan(ml, plan)
    assert run["missed"] is None and len(run["arrivals"]) == 2
    _put(data, "stone", 5, 15, 1)  # beside the way: the plan still holds
    assert L.lint(MapLevel(9100, data), plan, rules=["plan"]) == []
    _take(data, *[(x, y) for x in range(45, 50) for y in range(20, 25)])
    (hole,) = L.lint(MapLevel(9100, data), plan, rules=["plan"])
    assert "plan the route again" in hole.text


def test_code_cannot_save_a_broken_level(tmp_path):
    lv = _level()
    lv.spikes(12, 12)
    with pytest.raises(ValueError, match="hang in the air"):
        lv.save(str(tmp_path))
    assert not list(tmp_path.iterdir())


def test_the_maps_lose_nothing_to_the_lint(planned):
    data = copy.deepcopy(planned[0])
    before = map_format.dumps(data)
    L.lint(MapLevel(9100, data), planned[1])
    assert map_format.dumps(data) == before
