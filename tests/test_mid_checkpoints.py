"""Every campaign level has one checkpoint banner, about halfway."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pytest  # noqa: E402

from scripts import map_format  # noqa: E402
from tools.worlds import physics as ph  # noqa: E402
from tools.worlds.hearts import route_states  # noqa: E402
from tools.worlds.mapfile import MapLevel  # noqa: E402
from tools.worlds.route import load_plan  # noqa: E402

LEVELS = range(43)
# Levels whose banner comes a little before the general limit of 0.3 of the route
EARLY = {
    2: 0.24,  # 8 s long: a better plan to the banner, and new blocks before the flag
    6: 0.28,  # the way back over the islands got longer without the climb up the tower's outside
}
# Banners off the way to the flag, on purpose
ASIDE = {1}  # 5 s long to the west; the banner is for those who explore the islands in the east
TILE = 16


def _banners(level: int) -> list[tuple[int, int]]:
    """Air tile each banner of the map stands on."""
    data = map_format.load(f"data/maps/{level}.json")["map_data"]
    tiles = [t for t in data["offgrid"] if t["type"] == "checkpoint"]
    spots = [(int(t["pos"][0]) // TILE, int(t["pos"][1]) // TILE + 1) for t in tiles]
    grid = [t["pos"] for t in data["tilemap"].values() if t["type"] == "checkpoint"]
    return spots + [(int(x), int(y) + 1) for x, y in grid]


@pytest.mark.parametrize("level", LEVELS)
def test_one_banner_per_level_with_ground_to_come_back_to(level):
    banners = _banners(level)
    assert len(banners) == 1
    x, y = banners[0]
    solid = MapLevel.load(level).solid
    assert (x, y) not in solid and (x, y - 1) not in solid
    assert (x, y + 1) in solid and solid[(x, y + 1)] not in ("crumble", "flamejet")


@pytest.mark.parametrize("level", [level for level in LEVELS if level not in ASIDE])
def test_the_planned_route_touches_the_banner_around_the_middle(level):
    plan = load_plan(level)
    if plan is None:
        pytest.skip("no planned route")
    ((x, y),) = _banners(level)
    states = route_states(MapLevel.load(level), plan["frame_list"])
    left, top, right, bottom = x * TILE, (y - 1) * TILE, (x + 1) * TILE, (y + 1) * TILE
    touched = [
        i
        for i, s in enumerate(states)
        if s[ph.X] < right and s[ph.X] + ph.PW > left and s[ph.Y] < bottom and s[ph.Y] + ph.PH > top
    ]
    assert touched, "the route runs past the banner"
    lo, hi = EARLY.get(level, 0.3), 0.67
    assert lo < touched[0] / len(states) < hi
