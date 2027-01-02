"""The tutorial (level 0) explains everything the game asks for, and its shadow shows the hard moves.

Who adds a hazard, an enemy or an action finds the first test red until Training Grounds has it
and says what it is.
"""

from __future__ import annotations

import json
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("NINJA_GAME_TESTING", "1")

import pytest  # noqa: E402

from game import Game  # noqa: E402
from scripts import bindings, hints, lessons, map_format  # noqa: E402
from scripts.enemy_kinds import BY_VARIANT, KINDS  # noqa: E402
from scripts.hazards import HAZARD_TILES, MOVING_PLATFORM, SAWBLADE, SPRING  # noqa: E402
from scripts.rng_service import RNGService  # noqa: E402
from tools import gen_gold_ghosts  # noqa: E402

LEVEL = 0
MAP = map_format.load("data/maps/0.json")["map_data"]
STRINGS = json.loads(open("data/strings.json", encoding="utf-8").read())["en-US"]

# What stands in the tutorial, and the hint that says what it is
EXPLAINED = {
    "spikes": "hint.spikes",
    "crumble": "hint.crumble",
    "flamejet": "hint.flamejet",
    MOVING_PLATFORM: "hint.platform",
    SAWBLADE: "hint.saw",
    SPRING: "hint.spring",
    "item_block": "hint.item_block",
    "heart": "hint.heart",
    "checkpoint": "hint.checkpoint",
    "flag": "hint.flag",
    "coin": "hint.run",
}
# Actions a newcomer cannot do in the campaign yet
ELSEWHERE = {
    "block": "only in Shadow Duel",
    "star": "only in Shadow Duel",
    "bubble": "only in co-op, which explains it by itself (hint.bubble)",
    "checkpoint": "needs a save point, bought in the Armory; the banner is the tutorial's",
    "restart": "in the pause menu, which hint.pause names",
}


def boxes(key):
    return [h["box"] for h in MAP["hints"] if h["text"] == key]


def told(key, x, y):
    """Whether somebody at the tile, or standing on it, reads the hint."""
    return any(x0 <= x <= x1 and y0 - 1 <= y <= y1 + 1 for x0, y0, x1, y1 in boxes(key))


def places(tile_type):
    ts = MAP["tile_size"]
    on_grid = [t["pos"] for t in MAP["tilemap"].values() if t["type"] == tile_type]
    return on_grid + [[c // ts for c in t["pos"]] for t in MAP["offgrid"] if t["type"] == tile_type]


def test_every_enemy_waits_in_the_tutorial_and_has_its_hint():
    spawns = [t for t in MAP["tilemap"].values() if t["type"] == "spawners" and t["variant"] in BY_VARIANT]
    assert {BY_VARIANT[t["variant"]].name for t in spawns} == set(KINDS)
    for t in spawns:
        kind = BY_VARIANT[t["variant"]].name
        assert told(f"hint.enemy_{kind}", *t["pos"]), kind


def test_every_hazard_and_helper_is_there_and_has_its_hint():
    assert set(HAZARD_TILES) <= set(EXPLAINED), "a new hazard: put it into Training Grounds, with a hint"
    for tile_type, key in EXPLAINED.items():
        assert any(told(key, *pos) for pos in places(tile_type)), tile_type


def test_water_breath_and_current_have_their_hints():
    rows = MAP["water"]  # [row, x0, x1, kind]
    for key in ("hint.swim", "hint.breath", "hint.current"):
        assert any(told(key, x, y) for y, x0, x1, _ in rows for x in (x0, x1)), key


def test_every_action_is_told_in_the_tutorial():
    text = " ".join(STRINGS[h["text"]] for h in MAP["hints"])
    named = {action for token in hints._TOKEN.findall(text) for action in token.split("+")}
    assert named | set(ELSEWHERE) == set(bindings.ACTIONS)
    assert not named & set(ELSEWHERE)
    for key in ("hint.wall_slide", "hint.wall_jump", "hint.fall", "hint.lift"):  # (have no action of their own)
        assert boxes(key), key


# --- The shadow (scripts/lessons.py) ---


@pytest.fixture
def game():
    g = Game(fullscreen=False, level=LEVEL)
    g.timer.best_times = {}  # (his first time here: no companion runs along)
    g.replay.on_level_load(LEVEL, g.player)
    return g


def stand_at(game, key):
    x0, _y0, x1, y1 = boxes(key)[0]
    game.player.pos = [(x0 + x1) // 2 * 16, y1 * 16]


def test_the_shadow_comes_to_whoever_stays_and_goes_with_him(game):
    shown = game.replay.lessons
    stand_at(game, "hint.dash")
    for _ in range(lessons.WAIT - 1):
        shown.step(game.player)
    assert shown.now == "dash landing" and shown.stayed < lessons.WAIT
    shadow = shown.shadows["dash landing"]
    start = None
    far = 0
    for _ in range(lessons.WAIT):
        shown.step(game.player)
        start = start or list(shadow.entity.pos)
        far = max(far, shadow.entity.pos[0] - start[0])
    assert far > 6 * 16  # over the gap
    stand_at(game, "hint.run")
    shown.step(game.player)
    assert shown.now is None


def test_the_shadow_shows_its_move_again(game):
    shadow = game.replay.lessons.shadows["cliff top"]
    shadow.reset()
    seen = []
    for _ in range(3 * (shadow.gold_frames + 100)):
        shadow.step()
        seen.append(shadow.tick)
    assert seen.count(1) >= 2


def test_the_shadow_changes_nothing_in_the_game(game):
    stand_at(game, "hint.wall_jump")
    place, rng = list(game.player.pos), RNGService.get().get_state()
    for _ in range(2 * lessons.WAIT):
        game.replay.lessons.step(game.player)
        game.replay.lessons.render(game.display, (0, 0))
    assert game.player.pos == place
    assert RNGService.get().get_state() == rng


def test_the_companion_runs_without_the_shadow(game):
    game.timer.best_times = {"0": {"time": 200_000}}
    game.replay.on_level_load(LEVEL, game.player)
    assert game.replay.ghost is not None
    assert game.replay.lessons is None


def test_a_level_without_moves_to_show_has_no_shadow(game):
    game.replay.on_level_load(1, game.player)
    assert game.replay.lessons is None


def test_the_shadows_moves_fit_the_map():
    """If not: python -m tools.gen_gold_ghosts"""
    kept = json.loads(open("data/gold_ghosts.json", encoding="utf-8").read())["lessons"]
    assert kept == {str(LEVEL): gen_gold_ghosts.build_lessons(LEVEL)}
