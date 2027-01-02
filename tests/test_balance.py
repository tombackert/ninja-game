"""How much of everything a level needs (tools/worlds/balance.py, docs/level-design.md)."""

import pytest

from scripts.level_info import campaign_order, level_info
from tools.worlds import balance
from tools.worlds.builder import Level
from tools.worlds.mapfile import MapLevel
from tools.worlds.route import load_plan

LONG = 60  # tiles
RUN = [(0, False, False)] * 30 + [(1, False, False)] * 660


def _walk(patrol: int | None = None, crumble: tuple | None = None) -> MapLevel:
    """A long floor with the start at its left end and the flag at the right one."""
    lv = Level("walk", "grass", "background-dusk.png")
    lv.rect(-2, 1, LONG, 3)
    lv.spawn(0, 0)
    lv.flag(LONG - 2, 0)
    if patrol is not None:
        lv.enemy(patrol, 0, "patrol")
    if crumble is not None:
        lv.carve(crumble[0], 1, crumble[1], 3)
        lv.crumble(crumble[0], 1, crumble[1])
    return MapLevel("walk", lv.to_json())


def _scale(**there) -> balance.Scale:
    return balance.weigh(_walk(**there), RUN)


def test_an_open_walk_is_calm_and_an_enemy_breaks_the_calm_where_it_stands():
    assert _scale().calm == 1
    scale = _scale(patrol=30)
    hurt = [m.at[0] / balance.TS for m, h in zip(scale.moments, scale.hurts) if h]
    assert 0.5 < scale.calm < 0.9 and scale.by_level == 0
    assert 20 < min(hurt) and max(hurt) < 41  # as far as it walks in three seconds


def test_what_the_level_does_itself_counts_without_any_enemy():
    """Ground that gives way under a player who stands still is tension of the level's own."""
    scale = _scale(crumble=(20, 30))
    assert scale.by_level > 0.1 and scale.by_foes == 0


def test_nobody_is_hurt_at_the_start_and_the_flag():
    scale = _scale(patrol=3)
    assert not any(h for m, h in zip(scale.moments, scale.hurts) if m.safe)
    assert any(m.safe for m in scale.moments)


def test_a_quiet_level_gets_enemies_until_it_is_right():
    ml = _walk()
    scale = balance.weigh(ml, RUN)
    lines, more, right = balance.report(ml, scale)
    assert not right and "too quiet" in lines[0] and len(more) >= 2
    for foe in more:
        ml.objects[foe.tile] = ("spawners", foe.kind.variant)
    after = balance.weigh(ml, RUN, scale.moments)
    assert after.calm <= balance.CALM_DRAFT and balance.verdict(after, balance.CALM_DRAFT) != "too quiet"


def test_the_more_tension_the_more_there_is_to_take():
    quiet, tense = balance.gifts(8), balance.gifts(60)
    assert quiet["hearts"][1] == 0 and tense["hearts"][1] == 1  # never more than one
    assert quiet["item blocks"][1] == 1 and tense["item blocks"][1] == balance.BLOCKS_MOST
    assert quiet["coins"][1] < tense["coins"][0]


def test_every_world_begins_gently_and_ends_tight():
    for level in campaign_order():
        want = balance.wanted_calm(level)
        assert (want is None) == (level_info(level).solo or level == balance.TUTORIAL)
    assert balance.wanted_calm(41) > balance.wanted_calm(7) and balance.wanted_calm(9) > balance.wanted_calm(10)
    assert balance.wanted_calm("idol") == balance.CALM_DRAFT


@pytest.mark.parametrize("level", range(3, 10))
def test_the_levels_the_author_drew_are_right(level):
    """The measure comes from them: whoever changes it must still find them good."""
    ml = MapLevel.load(level)
    scale = balance.weigh(ml, load_plan(level)["frame_list"])
    assert balance.verdict(scale, balance.wanted_calm(level)) == ""
