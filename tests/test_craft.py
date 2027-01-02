"""Building a level without a window (tools/worlds/craft.py, docs/level-design.md): draw it
with letters, look at it, try it, and measure it against the levels drawn by hand."""

import os
import re
import shutil

import pygame
import pytest

from scripts import map_format
from tools.worlds import craft, physics as ph
from tools.worlds import route as route_mod
from tools.worlds.builder import SKETCH, Level
from tools.worlds.mapfile import MapLevel, level_id

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

HALL = """
    ##################################
    #................................#
    #...........oo...................#
    #...........##...................#
    #.S...o..........B....^^.......F.#
    ##################################
"""


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A project with only the levels drawn by hand, so that nothing is written into the real one."""
    data = tmp_path / "data"
    for name, source in (("data/maps", os.path.join(ROOT, "data", "maps")), ("plans", route_mod.PLANS_DIR)):
        (tmp_path / name).mkdir(parents=True)
        for level in craft.HAND_MADE:
            shutil.copy(os.path.join(source, f"{level}.json"), tmp_path / name)
    for name in set(os.listdir(os.path.join(ROOT, "data"))) - {"maps"}:
        os.symlink(os.path.join(ROOT, "data", name), data / name)
    monkeypatch.setattr(route_mod, "PLANS_DIR", str(tmp_path / "plans"))
    monkeypatch.chdir(tmp_path)
    yield tmp_path
    pygame.display.quit()


def _hall() -> Level:
    lv = Level("hall", "grass", "background-dusk.png")
    lv.sketch(0, 0, HALL)
    lv.wp(17, 4, 18, 4, ground=True, label="banner")
    lv.wp(31, 4, label="flag")
    return lv


def test_a_level_is_a_number_or_a_name():
    assert (level_id("26"), level_id("-1"), level_id("idol")) == (26, -1, "idol")


def test_fill_takes_any_shape():
    lv = Level("ring", "grass")
    lv.fill(3, 3, -3, -3, lambda x, y: 2 <= max(abs(x), abs(y)) < 3)
    assert set(lv.solid) == {(x, y) for x in range(-2, 3) for y in range(-2, 3) if max(abs(x), abs(y)) == 2}


def test_a_sketch_stands_where_it_was_put_and_leaves_the_rest_alone():
    lv = Level("s", "grass")
    lv.rect(10, 5, 14, 6)
    lv.sketch(
        10,
        4,
        """
        .o.g.
        ..x..
        """,
    )
    assert {xy: kind for xy, (kind, _v) in lv.objects.items()} == {(11, 4): "coin", (13, 4): "spawners"}
    assert (12, 5) not in lv.solid and len(lv.solid) == 9
    with pytest.raises(ValueError, match="'Q' is no sign"):
        lv.sketch(0, 0, "#Q")


def test_the_letters_that_are_printed_can_be_drawn_with(home):
    _hall().save()
    shown = craft.rows("hall", (0, 0, 33, 5)).split("\n")
    assert shown[0].split() == ["0", "10", "20", "30"] and shown[0].index("10") == 5 + 10
    drawn = [row.strip() for row in HALL.strip().split("\n")]
    drawn[3] = drawn[3][:17] + "B" + drawn[3][18:]  # the banner is two tiles tall
    assert [row[5:] for row in shown[1:]] == drawn


def test_every_letter_of_a_sketch_comes_back(home):
    lv = Level("all", "grass")
    signs = [s for s in SKETCH if s not in "xSFB"]
    for i, sign in enumerate(signs):
        lv.sketch(i * 2, 0, sign)
    map_format.save("data/maps/all.json", lv.data())  # not saved: enemies in the air break the rules
    assert craft.rows("all", (0, 0, len(signs) * 2 - 1, 0)).split("\n")[1][5:] == "".join(s + "." for s in signs)


def test_try_plans_plays_and_measures_a_level(home, capsys):
    _hall().save()
    assert craft.main(["try", "hall"]) == 0
    said = capsys.readouterr().out
    assert "planned: 2 stops" in said and "it reaches the flag" in said
    for picture in ("see", "film"):
        assert os.path.getsize(home / "out" / "craft" / "hall" / f"{picture}.png") > 0
    # the run is saved: what follows does not plan again
    assert craft.main(["film", "hall", "--n", "2"]) == 0
    assert craft.main(["see", "hall", "--box", "0", "0", "20", "5"]) == 0
    assert (home / "out" / "craft" / "hall" / "part.png").exists()


def test_try_says_where_the_way_ends(home, capsys):
    lv = _hall()
    lv.rect(20, 1, 20, 4)
    lv.save()
    assert craft.main(["try", "hall"]) == 1
    said = capsys.readouterr().out
    assert "gets to stop 1 of 2" in said and "not to 2 'flag'" in said
    assert re.search(r"it came as near as \(19, \d\)", said)
    assert (home / "out" / "craft" / "hall" / "stuck.png").exists()


def test_a_level_without_a_route_is_told_so(home, capsys):
    lv = Level("bare", "grass")
    lv.sketch(0, 0, HALL)
    lv.save()
    assert craft.main(["try", "bare"]) == 1
    assert "no route yet" in capsys.readouterr().out
    assert craft.main(["film", "bare"]) == 1


def _there_and_back() -> Level:
    """A hall whose route turns back for a stop that nobody needs."""
    lv = _hall()
    lv.route = []
    for x, label in ((10, "a"), (25, "b"), (6, "back"), (14, "again")):
        lv.wp(x, 4, x + 1, 4, ground=True, label=label)
    lv.wp(31, 4, label="flag")
    return lv


def test_a_way_past_the_stops_is_found_and_told(home, capsys):
    _there_and_back().save()
    assert craft.main(["try", "hall"]) in (0, 1)  # the banner is not on this way: no matter here
    said = capsys.readouterr().out
    assert "on its way to stop 2 the run is already at 4" in said and "craft review hall" in said
    assert craft.main(["review", "hall"]) == 0
    assert "already at 4 'again'" in capsys.readouterr().out
    assert (home / "out" / "craft" / "hall" / "review.png").exists()
    assert craft.main(["doubt", "hall", "2", "5"]) == 1
    said = capsys.readouterr().out
    assert "SHORTCUT from 2 to 5 'flag'" in said and "3 'back'" in said
    assert (home / "out" / "craft" / "hall" / "doubt-2-5.png").exists()
    assert craft.main(["doubt", "hall", "0", "1", "--via", "6", "4"]) == 0  # the planned way itself
    with pytest.raises(SystemExit):
        craft.main(["doubt", "hall", "5", "2"])


def test_a_strip_measures_as_one():
    """The numbers tell a corridor from a level that folds back over itself."""
    ml = MapLevel("hall", _hall().to_json())
    solids = ml.solids()
    s, frames = ph.spawn_state(*ml.spawn_px, solids), []
    while (s[ph.X] + 4) // ph.TS < 20:
        frames.append((1, False, False))
        s = ph.apply_frame(s, *frames[-1], solids)[0]
    m = craft.measure(ml, frames)
    assert m["one way"] == 1.0 and m["long"] > 5 and m["again"] < 0.5 and 0.9 < m["folds"] < 1.1
    marks = {line.split()[1]: line.strip()[0] for line in craft.measure_lines(m)}
    hand = craft.hand_made()
    assert set(hand) == set(craft.MEASURES) and marks  # it can be put beside the levels drawn by hand
    assert craft.measure_lines(m, hand)[1].strip().startswith("!")  # "folds"


def test_the_example_of_the_guide_works(home):
    with open(os.path.join(ROOT, "docs", "level-design.md"), encoding="utf-8") as f:
        guide = f.read()
    exec(re.search(r"```python\n(.*?)```", guide, re.S).group(1), {})
    ml = MapLevel.load("ring")
    assert ml.objects[(0, 0)][0] == "flag" and (12, 0) in ml.solid and (0, -12) not in ml.solid


def test_the_guide_names_every_letter():
    with open(os.path.join(ROOT, "docs", "level-design.md"), encoding="utf-8") as f:
        guide = f.read()
    letters = guide[guide.index("`Level.sketch` draws") :].split("\n")[0]
    assert [s for s in SKETCH if not re.search(rf"`[^`]*{re.escape(s)}[^`]*`", letters)] == []
