"""The level tools' compiled code (tools/worlds/compiled.py) is the Python code, only faster."""

import json
import os
import random
import subprocess
import sys

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("NINJA_GAME_TESTING", "1")

import pytest  # noqa: E402

from scripts.hazards import Sawblade  # noqa: E402
from tools import gold_runs  # noqa: E402
from tools.worlds import compiled, physics as ph  # noqa: E402
from tools.worlds.cache import Probe  # noqa: E402
from tools.worlds.mapfile import MapLevel  # noqa: E402
from tools.worlds.planner import SegmentSearch, Waypoint, can_land, plan_segment, walls  # noqa: E402
from tools.worlds.route import RIDE, TRIES, load_plan  # noqa: E402

# One each with plain rock, spikes, every current, and all that moves: platforms, saws, flames, springs
LEVELS = (4, 12, 22, 0, "ammonite", "idol", "wheel")


def _played(level) -> tuple:
    """Terrain and plan of a level, and the states after each frame of it."""
    solids, plan = MapLevel.load(level).solids(), load_plan(level)
    states = [(ph.spawn_state(*plan["spawn"], solids), False)]
    for frame in plan["frame_list"]:
        states.append(ph.apply_frame(states[-1][0], *frame, solids)[:2])
    return solids, plan, states


def _everything(level) -> list:
    """What the compiled functions say in a level, from places along its route: steps with keys pressed at
    random, landings, and searches of every kind with what they spent and read."""
    solids, plan, states = _played(level)
    rng, out = random.Random(7), []
    for _ in range(12):
        s, _down = rng.choice(states)
        for _ in range(60):
            s, down, dead = ph.apply_frame(s, rng.choice((-1, 1, 1)), rng.random() < 0.2, rng.random() < 0.1, solids)
            out.append((s, down, dead))
            if dead:
                break
        out.append([can_land(s, solids, dash=dash, frames=40) for dash in (False, True)])
    at, n = plan["segments"][len(plan["segments"]) // 2]
    (s, down), goal = states[at + n], plan["waypoints"][len(plan["segments"]) // 2 + 1]
    wall = walls({(int(goal.x0) + dx, int(goal.y0) + dy) for dx in (-2, 1) for dy in range(-3, 4)})
    ride = (("ride", RIDE),) if solids.moves else ()
    for _name, how in (*TRIES, *ride, ("walls", {"field": True, "blocked": wall, "no_dash_climb": True})):
        with Probe() as probe:
            how = {**how, "max_expand": 40}
            search = SegmentSearch(s, goal, solids, kill_y=solids.kill_y, start_down=down, **how)
            found = [(r.frames, r.end) for r in (search.next_arrival() for _ in range(2)) if r]
        out.append((found, search.expanded, search.hit_limit, search.exhausted, probe.box()))
    return out


def _gold(level) -> list:
    """The nodes of a short beam search."""
    search = gold_runs.Search(gold_runs.Course(level), 40, 4, 12, 90)
    run = search.run()
    return [run, [gold_runs._node(search.nodes, n) for n in range(len(search.nodes))]]


def _plain(value) -> str:
    return json.dumps(value, default=lambda v: v.item())


def test_it_is_compiled_here():
    """(CI must not go the slow way unnoticed.)"""
    assert compiled.numba is not None or not os.environ.get("CI")


@pytest.mark.skipif(compiled.numba is None, reason="nothing is compiled without Numba")
def test_the_interpreter_says_the_same():
    """Numba could take a number for one of another type, or round differently: to the last bit."""
    code = "import tests.test_worlds_compiled as t; print(t._plain([[*map(t._everything, t.LEVELS)], t._gold(12)]))"
    env = {**os.environ, "NUMBA_DISABLE_JIT": "1", "PYGAME_HIDE_SUPPORT_PROMPT": "1"}
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True)
    assert done.stdout.splitlines()[-1] == _plain([[*map(_everything, LEVELS)], _gold(12)])


def test_what_the_gold_runs_compile_can_be_read_by_others():
    """Run as a command, a module is called __main__. Kept code that names a class of it could not be loaded
    by any other program (it broke on macOS, where the command's child processes are started afresh)."""
    code = (
        "import runpy; from tools import gold_runs; gold_runs.main = lambda: print('by name') or 0;"
        "runpy.run_module('tools.gold_runs', run_name='__main__')"
    )
    env = {**os.environ, "PYGAME_HIDE_SUPPORT_PROMPT": "1"}
    done = subprocess.run([sys.executable, "-W", "ignore", "-c", code], env=env, capture_output=True, text=True)
    assert done.stdout.splitlines()[-1:] == ["by name"], done.stderr


def test_a_saw_cuts_as_in_the_game():
    saw = {"type": "sawblade", "variant": 0, "pos": [10, 10], "dx": 3, "dy": 1, "period": 90}
    solids = ph.terrain_of([(0, 40)], {}, [saw])
    ground, real, rng, met = ph.ground_of(solids), Sawblade(saw, ph.TS), random.Random(1), set()
    for _ in range(3000):
        x, y, tick = rng.randint(130, 250), rng.randint(130, 200), rng.randint(1, 400)
        cut = real.hits_box(x, y, x + ph.PW, y + ph.PH, tick)
        assert ph._cut_or_burned(x, y, tick, ground) == cut
        met.add(cut)
    assert met == {True, False}


def test_a_changed_level_is_read_again():
    solids = ph.Terrain({(x, 20) for x in range(40)})
    s, goal = ph.spawn_state(5 * 16, 19 * 16), Waypoint(20, 19, 21, 19, ground=True)
    assert plan_segment(s, goal, solids, max_expand=500).ok
    solids.update({(12, y) for y in range(-60, 20)})  # a wall too high to climb
    assert not plan_segment(s, goal, solids, max_expand=500).ok


def test_a_goal_or_a_hazard_can_be_python_code():
    class Anywhere:
        def contains(self, s, down):
            return s[ph.X] > 200

        def distance(self, s):
            return max(0.0, 200 - s[ph.X])

    solids, start = ph.Terrain({(x, 20) for x in range(40)}), ph.spawn_state(80, 19 * 16)
    free = plan_segment(start, Anywhere(), solids, max_expand=500)
    assert free.ok and 200 < free.end[ph.X] < 212
    late = plan_segment(start, Anywhere(), solids, max_expand=3000, hazard=lambda t, s: s[ph.X] > 110 and t < 40)
    assert late.ok and len(late.frames) > len(free.frames)
