"""Springs, moving platforms and saws in the physics replica and the route planner."""

import random

import pytest

from scripts.hazards import CRUMBLE_RETURN
from tools.worlds import physics as ph
from tools.worlds.builder import Level
from tools.worlds.cache import Store, tiles_hash
from tools.worlds.hazard_check import check_route
from tools.worlds.planner import Waypoint
from tools.worlds.route import FIXES, plan_route


def _room(w=40, h=22) -> Level:
    lv = Level(0, "stone")
    lv.rect(0, h - 2, w, h)
    lv.rect(0, 0, 0, h)
    lv.rect(w, 0, w, h)
    lv.spawn(5, h - 3)
    return lv


def _crowded(seed: int) -> Level:
    """A room full of ledges, platforms on every kind of track (also through the ledges),
    springs that throw every way and a saw."""
    rng = random.Random(seed)
    lv = _room()
    for _ in range(7):
        x, y = rng.randint(3, 34), rng.randint(6, 17)
        lv.rect(x, y, x + rng.randint(0, 3), y)

    def free() -> tuple:
        while True:
            xy = rng.randint(2, 37), rng.randint(5, 19)
            if xy not in lv.solid and xy not in lv.objects:
                return xy

    for _ in range(8):
        dx, dy = rng.choice((0, 4, -5, 3)), rng.choice((0, 4, -6, -3))
        period, phase = rng.choice((90, 120, 200)), rng.randint(0, 99)
        motion = rng.choice(("sine", "linear"))
        lv.moving_platform(*free(), dx, dy, width=rng.randint(1, 4), period=period, phase=phase, motion=motion)
    for facing in ("up", "up", "down", "left", "right"):
        if rng.random() < 0.4:
            lv.spring(*free(), facing, power=rng.choice((3, 6)))
        else:
            lv.spring(*free(), facing)
    lv.sawblade(*free(), dx=5)
    return lv


def _on_deck(solids, rng) -> tuple:
    """A player who stands on one of the platforms at some time."""
    deck, clock = rng.choice(solids.things.decks), rng.randint(0, 400)
    x, y = deck.path[clock % deck.period]
    s = ph.spawn_state(float(x + rng.randint(0, max(0, deck.w - ph.PW))), float(y - ph.PH), solids)
    return (*s[: ph.CLOCK], clock)


@pytest.mark.parametrize("seed", range(6))
def test_the_replica_rides_and_bounces_like_the_game(seed):
    from tools.editor.look import StudioGame
    from tools.worlds.check_physics import compare

    lv = _crowded(seed)
    solids = lv.solids()
    rng = random.Random(seed)
    spots = [_on_deck(solids, rng) for _ in range(40)]
    assert compare(StudioGame(lv.data, 0), f"seed {seed}", solids, 6000, seed, spots) == 0


def test_a_level_where_nothing_moves_has_no_clock():
    lv = _room()
    lv.spring(9, 19)
    solids = lv.solids()
    assert not solids.moves
    assert len(ph.spawn_state(0, 0, solids)) == ph.CLOCK
    lv.sawblade(20, 10)
    assert len(ph.spawn_state(0, 0, lv.solids())) == ph.CLOCK + 1


def test_a_spring_lifts_a_route_where_no_jump_reaches():
    def plan(spring: bool):
        lv = _room()
        lv.rect(13, 15, 18, 15)  # four tiles up: too high for a jump
        if spring:
            lv.spring(10, 19)
        stops = [Waypoint(9, 16, 11, 19, label="on the spring"), Waypoint(13, 14, 18, 14, ground=True)]
        quick = (("quick", {"weight": 5.0, "max_expand": 6000, **FIXES}),)
        return plan_route(lv.solids(), (80, 304), stops, 10**6, verbose=False, tries=quick)

    assert plan(True).ok
    assert not plan(False).ok


def test_a_route_waits_for_the_platform_and_rides_it(tmp_path):
    lv = Level(0, "stone")
    lv.rect(0, 20, 6, 22)
    lv.rect(40, 20, 46, 22)  # 33 tiles of nothing between them
    lv.moving_platform(7, 20, dx=29, width=3, period=600, phase=300)  # it starts on the far side
    solids = lv.solids()
    stops = [Waypoint(7, 17, 39, 19, ground=True, label="aboard"), Waypoint(41, 19, 45, 19, ground=True)]
    store = Store("route", "test", str(tmp_path))
    res = plan_route(solids, (32, 304), stops, 10**6, verbose=False, cache=store)
    assert res.ok
    again = plan_route(lv.solids(), (32, 304), stops, 10**6, verbose=False, cache=store)
    assert again.frames == res.frames and store.hits == len(stops)
    assert len(res.frames) > 400  # the wait and the ride
    assert solids.moves and res.end[ph.CLOCK] == len(res.frames)


def test_a_stop_on_a_platforms_track_is_one_to_stand_in():
    """From platform to platform, each only now and then in reach of the next: who just jumps through the
    stops has nothing under the feet to wait on and never gets to the last one."""
    lv = Level(0, "stone")
    lv.rect(0, 33, 6, 35)
    lv.rect(15, 18, 18, 18)
    lv.moving_platform(8, 31, dx=0, dy=-4, width=3)
    lv.moving_platform(13, 23, dx=0, dy=4, width=3)
    lv.moving_platform(8, 23, dx=0, dy=-5, width=3)
    solids = lv.solids()
    boxes = ((8, 26, 10, 28), (13, 25, 15, 27), (13, 21, 15, 23), (8, 17, 10, 19))
    stops = [*(Waypoint(*box) for box in boxes), Waypoint(15, 15, 18, 17, ground=True)]
    assert [w.on_platform(solids.things.decks) for w in stops] == [True] * 4 + [False]
    assert plan_route(solids, (32, 512), stops, 10**6, verbose=False).ok


def test_a_stop_on_a_platforms_track_can_be_passed_where_nobody_gets_onto_it():
    lv = Level(0, "stone")
    lv.rect(0, 20, 20, 22)
    lv.moving_platform(8, 8, dx=4, width=3)  # far too high
    stops = [Waypoint(8, 6, 14, 18), Waypoint(18, 19, 19, 19, ground=True)]
    solids = lv.solids()
    assert stops[0].on_platform(solids.things.decks)
    assert plan_route(solids, (32, 304), stops, 10**6, verbose=False).ok


def test_a_route_waits_for_a_fallen_block_where_platforms_move():
    lv = Level(0, "stone")
    lv.rect(0, 20, 4, 22)
    lv.rect(9, 20, 14, 22)
    lv.crumble(5, 20, 8)
    lv.moving_platform(30, 10)
    solids, tiles = lv.solids(), lv.data()["map_data"]["tilemap"]
    there_and_back = [Waypoint(7, 19, 7, 19, True), Waypoint(10, 19, 12, 19, True), Waypoint(7, 19, 7, 19, True)]
    spawn = (32, 304)
    res = plan_route(solids, spawn, there_and_back, 10**6, verbose=False, tiles=tiles)
    assert res.ok and len(res.frames) > CRUMBLE_RETURN
    assert check_route(tiles, spawn, res.frames, solids) == []


def test_a_saw_kills_in_the_search_so_a_route_goes_when_it_is_away():
    lv = Level(0, "stone")
    lv.rect(0, 20, 30, 22)
    lv.rect(0, 10, 30, 17)  # a passage two tiles high: no way over the saw
    lv.sawblade(6, 19, dx=18, period=240)
    solids = lv.solids()
    s, k = ph.spawn_state(8 * 16, 19 * 16 + 1, solids), 0
    dead = False
    while not dead and k < 400:
        s, _down, dead = ph.step(s, 0, solids)
        k += 1
    assert dead  # whoever stands there is caught


def test_the_caches_tell_platforms_apart():
    def level(dx):
        lv = _room()
        lv.moving_platform(10, 10, dx=dx)
        return lv.solids()

    assert tiles_hash(level(4), (0, 0, 3, 3)) != tiles_hash(level(5), (0, 0, 3, 3))
    assert tiles_hash(level(4), None) != tiles_hash(level(5), None)
