"""Level 9 "Root Caves" keeps its enemies fair: nothing sealed away, no attack
on the checkpoint or on the landing below the long shaft, no shooter in a
passage where its shots cannot be dodged."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pytest  # noqa: E402

from scripts.enemy_kinds import kind_for_variant  # noqa: E402
from tools.worlds.mapfile import MapLevel  # noqa: E402

LANDING = (95, 44)  # where the 48-tile shaft lets the player out, blind
TILE = 16


@pytest.fixture(scope="module")
def level():
    return MapLevel.load(9)


def _enemies(level):
    return [
        (xy, kind_for_variant(variant))
        for xy, (type_, variant) in level.objects.items()
        if type_ == "spawners" and variant != 0
    ]


def _reachable(level):
    """Every air tile connected to the start (crumbling blocks give way)."""
    xs, ys = [x for x, _ in level.solid], [y for _, y in level.solid]
    left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
    seen, todo = {level.spawn_tile}, [level.spawn_tile]
    while todo:
        x, y = todo.pop()
        for tile in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            inside = left <= tile[0] <= right and top <= tile[1] <= bottom
            if inside and tile not in seen and level.solid.get(tile) in (None, "crumble"):
                seen.add(tile)
                todo.append(tile)
    return seen


def _walk(level, x, y):
    """The columns an enemy on air tile (x, y) can walk to."""
    left = right = x
    while not level.is_solid(left - 1, y) and level.is_solid(left - 1, y + 1):
        left -= 1
    while not level.is_solid(right + 1, y) and level.is_solid(right + 1, y + 1):
        right += 1
    return left, right


def _threatens(level, xy, kind, spot):
    """It can walk to `spot`, or shoot along its height from where it walks."""
    left, right = _walk(level, *xy)
    if xy[1] == spot[1] and left <= spot[0] <= right:
        return True
    if not kind.armed or abs(xy[1] - spot[1]) * TILE >= kind.sight_y:
        return False
    near = min(max(spot[0], left), right)
    between = range(min(near, spot[0]), max(near, spot[0]) + 1)
    return abs(near - spot[0]) * TILE < kind.sight_x and not any(level.is_solid(x, xy[1]) for x in between)


def test_every_enemy_and_coin_can_be_reached(level):
    air = _reachable(level)
    assert all(xy in air and level.is_solid(xy[0], xy[1] + 1) for xy, _kind in _enemies(level))
    assert all(xy in air for xy, (type_, _v) in level.objects.items() if type_ == "coin")


def test_nothing_attacks_the_banner_or_the_shaft_landing(level):
    (banner,) = level.checkpoint_tiles
    for spot in (banner, LANDING):
        assert [(xy, kind.name) for xy, kind in _enemies(level) if _threatens(level, xy, kind, spot)] == []


def test_shooters_leave_room_to_answer(level):
    """In a passage two tiles high a shot is hard to dodge: a shooter stands
    under more air than that, or on a ledge so short that one dash gets there."""
    for (x, y), kind in _enemies(level):
        if kind.armed:
            left, right = _walk(level, x, y)
            high = not level.is_solid(x, y - 1) and not level.is_solid(x, y - 2)
            assert high or right - left < 4, (kind.name, x, y)
