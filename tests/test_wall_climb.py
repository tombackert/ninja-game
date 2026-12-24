"""One wall lifts a player for one full kick, not for ever (scripts/wall_kick.py).

Dashing into a wall, or back to the wall just kicked off, used to let wall jump
after wall jump climb any sheer wall. The first tests play that with the real
`Player`; the rest check that everything else about wall jumps stayed.
"""

from __future__ import annotations

import random

import pytest

from scripts.constants import (
    AIR_JUMP_VELOCITY,
    DASH_SPEED,
    WALL_JUMP_HORIZONTAL_VEL,
    WALL_JUMP_VERTICAL_VEL,
)
from scripts.duel.actions import DuelAction
from scripts.duel.sim import DuelSim
from scripts.input_buffer import InputBuffer
from scripts.settings import settings
from scripts.snapshot import SnapshotService
from scripts.state_manager import GameState
from scripts.tilemap import Tilemap
from scripts.wall_kick import kick
from tools.worlds import physics as ph
from tools.worlds.check_physics import real_state

FLOOR = 60  # tile row of the ground
TALL = 50  # rows of a wall nobody gets up
ROWS = 5  # a ground jump and one full kick lift the feet not quite this high


@pytest.fixture(autouse=True)
def _neutral_gear(monkeypatch):
    monkeypatch.setattr(settings, "selected_gear", 0)


def _notched(side: int, notch: int) -> set:
    """A wall whose face jumps back and forth by one tile every `notch` rows."""
    return {(side * x, FLOOR - 1 - k) for k in range(TALL) for x in (6, 7, 8) if x > 6 or (k // notch) % 2 == 0}


def _stage(walls: dict, more: set = frozenset()):
    """A flat floor with sheer walls {column: rows tall} and `more` tiles; the player stands at x = 0."""
    g = GameState(level=0).game
    g.enemies = []
    g.hazards = None
    g.flags = []
    g.checkpoints = []
    cells = {(x, FLOOR) for x in range(-20, 21)}
    cells |= {(x, FLOOR - 1 - k) for x, rows in walls.items() for k in range(rows)}
    cells |= more
    tm = Tilemap(g, tile_size=16)
    tm.tilemap = {f"{x};{y}": {"type": "stone", "variant": 0, "pos": [x, y]} for x, y in cells}
    tm.offgrid_tiles = []
    tm.water = {}
    tm.kill_y = (FLOOR + 10) * 16
    g.tilemap = tm
    p = g.player
    p.pos = [0, FLOOR * 16 - p.size[1]]
    p.velocity = [0, 0]
    p.jumps = 1
    p.air_jumps = 0
    for _ in range(5):
        p.update(tm, (0, 0))
    return g, p, ph.Terrain(cells)


def _tick(g, p, m: int, jump: bool = False, dash: bool = False) -> bool:
    jumped = bool(p.jump()) if jump else False
    if dash:
        p.dash()
    p.update(g.tilemap, (m, 0))
    return jumped


def _height(p) -> float:
    """Rows between the floor and the feet."""
    return (FLOOR * 16 - p.pos[1] - p.size[1]) / 16


def _to_the_wall(g, p, side: int) -> None:
    """A ground jump at the wall, held toward it until the player slides on it."""
    while abs(p.pos[0] - side * 5 * 16) > 40:
        _tick(g, p, side)
    _tick(g, p, side, jump=True)
    while not p.wall_slide:
        _tick(g, p, side)


# --- the exploit --------------------------------------------------------------------


def _dash_then_jump(p, t):  # the dash runs already when the jump comes
    return t % 61 in (3, 20), t % 61 == 0


def _same_frame(p, t):
    return t % 61 == 0, t % 61 == 0


def _jump_then_dash(p, t):  # off the wall, and straight back to it
    return p.wall_slide and t % 61 in (0, 25), t % 61 == 1


def _dash_back_at_the_top(p, t):  # ride the kick, dash back where it ends
    return p.wall_slide, not p.wall_slide and p.velocity[1] > -0.2


def _mash(p, t):
    return True, True


WAYS = [_dash_then_jump, _same_frame, _jump_then_dash, _dash_back_at_the_top, _mash]


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("way", WAYS)
def test_a_single_wall_cannot_be_climbed(way, side):
    g, p, _ = _stage({side * 6: TALL})
    _to_the_wall(g, p, side)
    best = 0.0
    for t in range(1800):
        jump, dash = way(p, t)
        _tick(g, p, side, jump, dash)
        best = max(best, _height(p))
    assert best < ROWS


@pytest.mark.parametrize("side", [-1, 1])
def test_nor_with_the_wall_jump_grace(side):
    g, p, _ = _stage({side * 6: TALL})
    _to_the_wall(g, p, side)
    ib = InputBuffer()
    best = 0.0
    off = 0  # frames since the wall was let go
    for _ in range(1800):
        was = p.wall_slide
        off = off + 1 if off or was else 0
        jumped = off > 2 and ib.press_jump(p)
        if p.velocity[1] > -0.3 and not was:
            ib.press_dash(p)
        ib.consume_buffered(p)
        p.update(g.tilemap, (-side if 0 < off <= 2 else side, 0))
        ib.after_step(p, was_wall_slide=was)
        if jumped:
            off = 0
        best = max(best, _height(p))
    assert best < ROWS


@pytest.mark.parametrize("seed", range(6))
def test_nor_by_pressing_anything(seed):
    """... and the level tools' replica plays every frame of it alike."""
    side = 1 if seed % 2 else -1
    g, p, solids = _stage({side * 6: TALL, -side * 18: TALL})
    rng = random.Random(seed)
    s = real_state(p)
    best, m = 0.0, side
    for _ in range(6000):
        if rng.random() < 0.05:
            m = rng.choice((side, side, side, 0, -side))
        jump, dash = rng.random() < 0.15, rng.random() < 0.1
        _tick(g, p, m, jump, dash)
        s, _down, dead = ph.apply_frame(s, m, jump, dash, solids)
        assert real_state(p) == s and not dead
        best = max(best, _height(p))
    assert best < ROWS


@pytest.mark.parametrize("notch", [1, 2, 3])
@pytest.mark.parametrize("side", [-1, 1])
def test_nor_can_an_uneven_wall(side, notch):
    """Another x on the same side is still the same wall. Any presses, the best of
    them gone on with: a search that got up 12 rows when it was not."""
    g, p, solids = _stage({}, _notched(side, notch))
    ground = real_state(p)
    rng = random.Random(notch)
    pool = [(ground, ())]
    for _ in range(120):
        found = {}
        for _ in range(100):
            s, past = rng.choice(pool)
            taps = []
            for _ in range(rng.randint(1, 3)):
                m = rng.choice((side, side, side, 0, -side))
                hold = [(m, False, False)] * (rng.choice((1, 2, 4, 8, 14)) - 1)
                taps += [(m, rng.random() < 0.6, rng.random() < 0.4), *hold]
            for tap in taps:
                s, down, dead = ph.apply_frame(s, *tap, solids)
                if dead or (down and s[ph.Y] < ground[ph.Y] - 24):  # a rest on a ledge is no climb
                    break
            else:
                found[s] = (s, (past, taps))
        pool = sorted([*pool, *found.values()], key=lambda e: e[0][ph.Y] + 4 * e[0][ph.VY])[:100]
    top, past = min(pool, key=lambda e: e[0][ph.Y])
    presses = []
    while past:
        past, taps = past
        presses = taps + presses
    for tap in presses:  # the real player gets just as far
        _tick(g, p, *tap)
    assert real_state(p) == top
    assert 3 < _height(p) < ROWS


def test_nor_in_the_shadow_duel():
    """Up the outer wall of a real arena, 13 rows of it without a ledge."""
    sim = DuelSim(arena_id=0)
    f = sim.fighters[0]
    assert not any((1, y) in sim.arena.solids for y in range(1, 14))
    f.x, f.y = 16, 13 * 16
    floor, top = None, f.y
    for t in range(1800):
        jump = f.col_down or (f.wall_slide and t % 7 == 0)
        sim._apply_tap_inputs(f, DuelAction(move=-1, jump=jump, dash=True))
        sim._step_fighter_physics(f, -1)
        if f.col_down:
            floor = f.y
        top = min(top, f.y)
    assert f.wall_jumps > 5
    assert (floor - top) / 16 < ROWS


# --- everything else stays --------------------------------------------------------------


@pytest.mark.parametrize("side", [-1, 1])
def test_kicks_without_a_dash_have_their_full_lift(side):
    g, p, _ = _stage({side * 6: TALL})
    _to_the_wall(g, p, side)
    p.pos[1] -= 400  # high up: many kicks before the floor
    kicks = 0
    while not p.collisions["down"]:
        if p.wall_slide:
            assert _tick(g, p, side, jump=True)
            assert p.velocity == [
                pytest.approx(-side * (WALL_JUMP_HORIZONTAL_VEL - 0.1)),
                pytest.approx(WALL_JUMP_VERTICAL_VEL + 0.1),
            ]
            kicks += 1
        else:
            _tick(g, p, side)
    assert kicks > 5


def test_two_facing_walls_are_climbed_as_before():
    g, p, _ = _stage({-2: TALL, 2: TALL})
    _tick(g, p, 1, jump=True)
    side = 1
    while _height(p) < 40:
        if p.wall_slide:
            side = -1 if p.collisions["right"] else 1
            assert _tick(g, p, side, jump=True)
            assert p.velocity[1] == pytest.approx(WALL_JUMP_VERTICAL_VEL + 0.1)
        else:
            _tick(g, p, side)
        assert not p.collisions["down"]


def test_a_dash_onto_a_wall_and_a_jump_off_it():
    g, p, _ = _stage({6: TALL})
    _tick(g, p, 1, jump=True)
    for _ in range(20):
        _tick(g, p, 1)
    _tick(g, p, 1, dash=True)
    while not p.wall_slide:
        _tick(g, p, 1)
    assert _tick(g, p, 1, jump=True)
    assert p.velocity[1] == pytest.approx(WALL_JUMP_VERTICAL_VEL + 0.1)


def test_a_dash_away_from_a_wall():
    g, p, _ = _stage({6: TALL})
    _to_the_wall(g, p, 1)
    _tick(g, p, 1, jump=True)
    _tick(g, p, -1)
    _tick(g, p, -1, dash=True)
    _tick(g, p, -1)
    assert p.velocity[0] == pytest.approx(-DASH_SPEED + 0.1)


def test_a_dash_back_to_the_wall_still_pushes_off_and_keeps_the_rise():
    """No press is swallowed: the kick pushes off and never slows the player."""
    g, p, _ = _stage({6: TALL})
    _to_the_wall(g, p, 1)
    _tick(g, p, 1, jump=True)
    _tick(g, p, 1)
    _tick(g, p, 1, dash=True)
    for _ in range(12):
        _tick(g, p, 1)
    assert p.wall_slide and p.kick_side == 1 and not p.dash_active()
    rise = p.velocity[1]
    assert rise < 0
    assert p.jump()
    assert p.jump_kind == "wall_jump"
    assert p.velocity[0] == -WALL_JUMP_HORIZONTAL_VEL
    assert p.velocity[1] == pytest.approx(rise, abs=0.1) and p.velocity[1] <= rise


def _kicked(walls: dict):
    """A player back on a wall above the kick off it: little lift left there."""
    g, p, _ = _stage(walls)
    _to_the_wall(g, p, 1)
    _tick(g, p, 1, jump=True)
    while p.velocity[1] < 0:
        _tick(g, p, 1)
    _tick(g, p, 1, dash=True)
    while not p.wall_slide:
        _tick(g, p, 1)
    assert kick(p.pos[1], p.velocity[1], p.kick_side, p.kick_y)[0] > -1
    return g, p


def test_landing_makes_the_walls_fresh():
    g, p = _kicked({6: TALL})
    while not p.collisions["down"]:
        _tick(g, p, 1)
    assert p.kick_side == 0


def test_a_slide_on_the_other_side_makes_the_walls_fresh():
    g, p, _ = _stage({-2: TALL, 2: TALL})
    _tick(g, p, 1, jump=True)
    while not p.wall_slide:
        _tick(g, p, 1)
    _tick(g, p, 1, jump=True)
    assert p.kick_side == 1
    while not p.wall_slide or p.collisions["right"]:
        _tick(g, p, -1)
    assert p.kick_side == 0


def test_an_air_jump_makes_the_walls_fresh():
    g, p, _ = _stage({6: TALL})
    p.grant_run_gear("Moon Boots")
    _tick(g, p, 0)  # on the ground: the air jump is there
    _to_the_wall(g, p, 1)
    _tick(g, p, 1, jump=True)
    while p.velocity[1] < 1:
        _tick(g, p, -1)
    assert p.kick_side == 1
    assert p.jump() and p.jump_kind == "double_jump"
    assert p.velocity[1] == AIR_JUMP_VELOCITY and p.kick_side == 0


def test_a_kick_spends_the_first_kicks_height():
    full = WALL_JUMP_VERTICAL_VEL
    assert kick(100.7, 1.0, 0, 0) == (full, 100)  # a fresh wall: the height to remember
    assert kick(100, 1.0, 1, 100) == (full, 100)
    assert kick(140, 1.0, 1, 100) == (full, 100)
    assert full < kick(85, 1.0, 1, 100)[0] < 0
    assert kick(60, 1.0, 1, 100) == (0.0, 100)
    assert kick(60, -1.5, 1, 100) == (-1.5, 100)  # never slows a rise


def test_snapshots_carry_the_kick():
    g, p = _kicked({6: TALL})
    data = SnapshotService.serialize(SnapshotService.capture(g, optimized=True))
    want = p.kick_side, p.kick_y
    assert want[0] == 1
    p.kick_side, p.kick_y = 0, 0
    SnapshotService.restore(g, SnapshotService.deserialize(data))
    assert (p.kick_side, p.kick_y) == want
    for old in data["players"]:  # a replay recorded before: the wall counts as fresh
        del old["kick_side"], old["kick_y"]
    SnapshotService.restore(g, SnapshotService.deserialize(data))
    assert (p.kick_side, p.kick_y) == (0, 0)
