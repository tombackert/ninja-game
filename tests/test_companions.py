"""The skins won with gold medals (scripts/companions.py) and where the game shows them."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import json  # noqa: E402

import pygame  # noqa: E402
import pytest  # noqa: E402

from scripts import companions, timer  # noqa: E402
from scripts.collectableManager import EVERY_WORLD, SKIN_DEFS, CollectableManager  # noqa: E402
from scripts.level_info import chapters, level_info  # noqa: E402
from scripts.localization import LocalizationService  # noqa: E402
from scripts.states.level_complete import LevelCompleteState  # noqa: E402
from scripts.states.levels import LevelsState  # noqa: E402
import test_death_log as _dl  # noqa: E402
from test_level_transitions import _playing, _to_flag, campaign_level  # noqa: E402, F401

maps = _dl.maps

WON = [d for d in SKIN_DEFS if d.won]
PILOT = next(d for d in WON if d.attr == "pilot")
FIRST = next(d for d in WON if d.won == EVERY_WORLD)
SKY, UNDERGROUND = chapters()[0], chapters()[1]
NEW, OLD = "2026-12-26 10:00:00", "2026-05-26 10:00:00"  # after and before CLOCK_FIXED


@pytest.fixture(autouse=True)
def saves(tmp_path, monkeypatch):
    pygame.init()
    monkeypatch.setattr(timer, "BEST_TIMES_FILE", str(tmp_path / "best_times.json"))
    monkeypatch.setattr("scripts.collectableManager.DATA_FILE", str(tmp_path / "collectables.json"))
    monkeypatch.delenv("DEV_UNLOCK_SKINS", raising=False)


def _write(times: dict) -> None:
    with open(timer.BEST_TIMES_FILE, "w") as f:
        json.dump({str(level): entry for level, entry in times.items()}, f)


def _gold(levels) -> dict:
    return {level: {"time": level_info(level).gold_ms, "timestamp": NEW, "gold": True} for level in levels}


def _run(level, ms) -> dict:
    """Clear `level` in `ms`; what is saved for it afterwards."""
    t = timer.Timer(level)
    t.elapsed_time = ms
    t.update_best_time()
    return timer.read_best_times()[str(level)]


def test_every_world_asks_for_its_own_gold_medals():
    names = {ch.name for ch in chapters()}
    worlds = [d.won for d in WON if d is not FIRST]
    assert set(worlds) <= names and len(set(worlds)) == len(worlds)
    assert companions.levels_for(PILOT) == SKY.level_ids
    assert set(companions.levels_for(FIRST)) == {level for ch in chapters() for level in ch.level_ids}
    # In a world without a companion the golden headband is ahead, outside the campaign nobody
    assert {companions.ahead_in(name) for name in names - set(worlds)} <= {FIRST}
    assert companions.ahead_in(SKY.name) is PILOT
    assert companions.ahead_in("Extra") is None


def test_every_companion_has_words():
    loc = LocalizationService.get()
    for skin in WON:
        assert loc.translate(f"levels.ahead.{skin.attr}") != f"levels.ahead.{skin.attr}"


def test_a_gold_time_from_the_old_clock_does_not_count():
    gold = level_info(0).gold_ms
    assert companions.is_gold(0, {"time": gold, "timestamp": NEW})
    assert not companions.is_gold(0, {"time": gold + 1, "timestamp": NEW})
    assert not companions.is_gold(0, {"time": gold, "timestamp": OLD})
    assert not companions.is_gold(0, {"time": gold})
    assert not companions.is_gold(0, gold)
    # Once won it stays, also when the level's target gets faster
    assert companions.is_gold(0, {"time": gold + 5000, "timestamp": OLD, "gold": True})


def test_a_run_saves_its_gold_medal():
    gold = level_info(0).gold_ms
    assert "gold" not in _run(0, gold + 1)
    assert _run(0, gold)["gold"] is True
    assert _run(0, gold + 9000) == _run(0, gold)
    assert companions.golds() == {0}


def test_gold_counts_also_when_an_old_time_stays_the_best():
    gold = level_info(0).gold_ms
    _write({0: {"time": gold - 5000, "timestamp": OLD}})
    assert companions.golds() == frozenset()
    t = timer.Timer(0)
    t.elapsed_time = gold - 100
    assert t.update_best_time() is None  # no new best
    assert timer.read_best_times()["0"] == {"time": gold - 5000, "timestamp": OLD, "gold": True}
    assert companions.golds() == {0}


def test_who_is_won_joins_once_and_stays():
    cm = CollectableManager(None)
    almost = frozenset(SKY.level_ids[:-1])
    assert companions.join(cm, almost) == [] and companions.progress(PILOT, almost) == (len(almost), len(almost) + 1)
    assert companions.join(cm, frozenset(SKY.level_ids)) == [PILOT]
    assert companions.join(cm, frozenset(SKY.level_ids)) == []
    assert companions.join(cm, frozenset()) == [] and cm.pilot == 1
    everything = frozenset(level for ch in chapters() for level in ch.level_ids)
    assert companions.join(cm, everything) == [d for d in WON if d is not PILOT]


def test_the_last_gold_medal_of_a_world_brings_its_companion(maps, monkeypatch):  # noqa: F811
    monkeypatch.setattr(companions, "golds", lambda best_times=None: frozenset(SKY.level_ids))
    sm, gs = _playing(maps)
    _to_flag(sm, gs)
    for _ in range(300):
        sm.update(1 / 60)
        if isinstance(sm.current, LevelCompleteState):
            break
    assert [skin for skin, _ in sm.current.joined] == [PILOT]
    assert CollectableManager(None).pilot == 1


@pytest.mark.parametrize("size", [(1280, 720), (640, 360)])
def test_the_level_complete_screen_waits_for_who_joins(size):
    screen = pygame.Surface(size)
    lcs = LevelCompleteState(8, 42, "01:00.00", "01:00.00", new_best=True, time_ms=60000, joined=[PILOT, FIRST])
    assert lcs.INTRO > LevelCompleteState.JOIN + LevelCompleteState.JOIN_GAP
    for age in range(lcs.INTRO + 2):
        lcs.update(1 / 60)
        if age % 6 == 0:
            lcs.render(screen)
    assert lcs.intro_done
    lcs.enter = True
    for _ in range(LevelCompleteState.FADE_OUT - 1):  # all of them dash off
        lcs.update(1 / 60)
        lcs.render(screen)


@pytest.mark.parametrize("size", [(1280, 720), (1920, 1080), (640, 360)])
def test_the_level_select_shows_who_walks_ahead(size):
    old = {SKY.level_ids[2]: {"time": 1000, "timestamp": OLD}}
    _write({**_gold(SKY.level_ids[:2]), **old, **_gold(UNDERGROUND.level_ids)})
    screen = pygame.Surface(size)
    lvls = LevelsState()
    miner = companions.ahead_in(UNDERGROUND.name)
    # Whoever was won before anybody could join is there right away, and saved
    assert lvls.cm.get_amount(miner.name) == 1 == CollectableManager(None).get_amount(miner.name)
    assert lvls.cm.get_amount(PILOT.name) == 0
    assert companions.progress(PILOT, lvls.golds) == (2, len(SKY.level_ids))
    for ci in range(len(lvls.chapters)):
        lvls.select_chapter(ci)
        for row in range(len(lvls.levels)):
            lvls.widget.select(row)
            lvls.render(screen)
            if size[1] >= 720:  # the whole world at a glance
                assert [i for i, _ in lvls.widget.hit_rects] == list(range(len(lvls.levels)))
    if size[1] >= 720:
        assert {path for path, _ in lvls._figures} == {d.path for d in WON}
        assert lvls._figure(miner, True).get_size() == lvls._figure(miner, False).get_size()
