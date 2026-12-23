"""The rating plays as players play: no wall jump during a dash (docs/design/level-building-process.md,
step 3 and section 4.6)."""

import os

import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("NINJA_GAME_TESTING", "1")

from tools.worlds import physics as ph  # noqa: E402
from tools.worlds import windows as W  # noqa: E402
from tools.worlds.mapfile import MapLevel  # noqa: E402
from tools.worlds.planner import Waypoint, dash_climb_press, dash_climbs, plan_segment  # noqa: E402
from tools.worlds.route import LEAD_IN, load_plan  # noqa: E402


def _block(h: int) -> ph.Terrain:
    """Flat ground with a sheer block `h` rows tall and 3 wide."""
    s = {(x, y) for x in range(-10, 40) for y in (20, 21)}
    s |= {(x, y) for x in range(15, 18) for y in range(20 - h, 20)}
    return ph.Terrain(s)


def _standing(solids, tx=10):
    s = ph.spawn_state(tx * 16, 19 * 16 + 1)
    for _ in range(60):
        s, _down, _dead = ph.step(s, 0, solids)
    return s


def _on_the_wall(solids):
    """Sliding down the block's west face, holding toward it."""
    s = ph.spawn_state(15 * 16 - ph.PW, 15 * 16)
    for _ in range(8):
        s, _down, _dead = ph.apply_frame(s, 1, False, False, solids)
    assert s[ph.WALL]
    return s


def test_which_presses_are_a_wall_jump_during_a_dash():
    solids = _block(8)
    wall = _on_the_wall(solids)
    assert not dash_climb_press(wall, False, solids)  # a plain wall jump
    assert dash_climb_press(wall, True, solids)  # with a dash pressed in the same frame
    dashing = wall[: ph.DASH] + (55,) + wall[ph.DASH + 1 :]
    assert dash_climb_press(dashing, False, solids)
    cooling = wall[: ph.DASH] + (40,) + wall[ph.DASH + 1 :]
    assert not dash_climb_press(cooling, False, solids)  # the dash is over: the push-off applies
    assert not dash_climb_press(_standing(solids), True, solids)  # a jump off the ground


@pytest.mark.parametrize("no_dash_climb", [False, True])
def test_a_tall_block_is_not_climbed_at_all(no_dash_climb):
    solids = _block(6)
    s = _standing(solids)
    goal = Waypoint(15, 13, 17, 13, ground=True)
    res = plan_segment(s, goal, solids, weight=5.0, max_expand=20000, kill_y=solids.kill_y, no_dash_climb=no_dash_climb)
    assert not res.ok


def test_a_low_block_is_climbed_without_a_wall_jump_during_a_dash():
    solids = _block(3)
    s = _standing(solids)
    goal = Waypoint(15, 16, 17, 16, ground=True)
    choice = W.most_forgiving(s, [goal], solids, dash_climb=False, nodes=4000)
    assert choice is not None and dash_climbs(s, choice.frames, solids) == 0


def test_seeds_with_a_wall_jump_during_a_dash_are_left_out():
    solids = _block(4)
    s = _standing(solids)
    goal = Waypoint(15, 15, 17, 15, ground=True)
    seed = plan_segment(s, goal, solids, weight=5.0, max_expand=20000, kill_y=solids.kill_y).frames
    assert dash_climbs(s, seed, solids) > 0
    choice = W.most_forgiving(s, [goal], solids, seeds=[seed], dash_climb=False, nodes=2000)
    assert choice is None or dash_climbs(s, choice.frames, solids) == 0
    assert W.most_forgiving(s, [goal], solids, seeds=[seed], dash_climb=True, nodes=2000) is not None


def test_an_element_that_needs_a_wall_jump_during_a_dash_is_flagged_and_rated_with_it():
    """The jump up to a ledge of level 3, from where its planned route stands before it."""
    solids = MapLevel.load(3).solids()
    plan = load_plan(3)
    at = next(i for i, wp in enumerate(plan["waypoints"]) if wp.label == "13;-55")
    start, n = plan["segments"][at]
    s = ph.spawn_state(*plan["spawn"])
    for f in plan["frame_list"][:start]:
        s, down, _dead = ph.apply_frame(s, *f, solids)
    assert down
    frames = [(0, False, False)] * LEAD_IN + plan["frame_list"][start : start + n]
    route = solids, (s[ph.X], s[ph.Y]), [plan["waypoints"][at]], frames, [(LEAD_IN, n)]
    (el,) = W.analyse_route(*route, dash_climb=False)
    assert el.trick and dash_climbs(el.start, el.frames, solids) > 0
    (el,) = W.analyse_route(*route, dash_climb=True)
    assert not el.trick


def test_the_rating_plays_without_them_by_default():
    assert W.DASH_CLIMB is False
