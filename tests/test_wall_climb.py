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
from scripts.duel.sim import PH as DUEL_H
from scripts.duel.sim import DuelSim
from scripts.input_buffer import InputBuffer
from scripts.settings import settings
from scripts.snapshot import SnapshotService
from scripts.state_manager import GameState
from scripts.tilemap import Tilemap
from scripts.wall_kick import kick_speed
from tools.worlds import physics as ph
from tools.worlds.check_physics import real_state

FLOOR = 60  # tile row of the ground
ROWS = 5  # a ground jump and one full kick lift the feet not quite this high


@pytest.fixture(autouse=True)
def _neutral_gear(monkeypatch):
    monkeypatch.setattr(settings, "selected_gear", 0)


def _stage(walls: dict):
    """A flat floor with sheer walls {column: rows tall}; the player stands at x = 0."""
    g = GameState(level=0).game
    g.enemies = []
    g.hazards = None
    g.flags = []
    g.checkpoints = []
    cells = {(x, FLOOR) for x in range(-20, 21)}
    cells |= {(x, FLOOR - 1 - k) for x, rows in walls.items() for k in range(rows)}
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
    g, p, _ = _stage({side * 6: 50})
    _to_the_wall(g, p, side)
    best = 0.0
    for t in range(1800):
        jump, dash = way(p, t)
        _tick(g, p, side, jump, dash)
        best = max(best, _height(p))
    assert best < ROWS


@pytest.mark.parametrize("side", [-1, 1])
def test_nor_with_the_wall_jump_grace(side):
    g, p, _ = _stage({side * 6: 50})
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
    g, p, solids = _stage({side * 6: 50, -side * 18: 50})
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


def test_nor_in_the_shadow_duel():
    from scripts.duel.actions import DuelAction

    sim = DuelSim()
    f = sim.fighters[0]
    wall = {(6, y) for y in range(-50, 14)} | {(x, 14) for x in range(-20, 21)}
    sim._nearby_solids = lambda x, y: tuple(
        (tx * 16, ty * 16, 16, 16)
        for tx in range(int(x // 16) - 1, int(x // 16) + 2)
        for ty in range(int(y // 16) - 1, int(y // 16) + 2)
        if (tx, ty) in wall
    )
    f.x, f.y = 6 * 16 - 8, 10 * 16
    f.air_time = 10
    f.jumps = 0
    top = f.y
    for t in range(1800):
        sim._apply_tap_inputs(f, DuelAction(move=1, jump=f.wall_slide and t % 7 == 0, dash=True))
        sim._step_fighter_physics(f, 1)
        if f.col_down:
            break
        top = min(top, f.y)
    assert 10 * 16 - top < 4 * 16
    assert f.y <= 14 * 16 - DUEL_H


# --- everything else stays --------------------------------------------------------------


@pytest.mark.parametrize("side", [-1, 1])
def test_kicks_without_a_dash_have_their_full_lift(side):
    g, p, _ = _stage({side * 6: 50})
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
    g, p, _ = _stage({-2: 50, 2: 50})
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
    g, p, _ = _stage({6: 50})
    _tick(g, p, 1, jump=True)
    for _ in range(20):
        _tick(g, p, 1)
    _tick(g, p, 1, dash=True)
    while not p.wall_slide:
        _tick(g, p, 1)
    assert _tick(g, p, 1, jump=True)
    assert p.velocity[1] == pytest.approx(WALL_JUMP_VERTICAL_VEL + 0.1)


def test_a_dash_away_from_a_wall():
    g, p, _ = _stage({6: 50})
    _to_the_wall(g, p, 1)
    _tick(g, p, 1, jump=True)
    _tick(g, p, -1)
    _tick(g, p, -1, dash=True)
    _tick(g, p, -1)
    assert p.velocity[0] == pytest.approx(-DASH_SPEED + 0.1)


def test_a_dash_back_to_the_wall_still_pushes_off_and_keeps_the_rise():
    """No press is swallowed: the kick pushes off and never slows the player."""
    g, p, _ = _stage({6: 50})
    _to_the_wall(g, p, 1)
    _tick(g, p, 1, jump=True)
    _tick(g, p, 1)
    _tick(g, p, 1, dash=True)
    for _ in range(12):
        _tick(g, p, 1)
    assert p.wall_slide and p.kick_y is not None and not p.dash_active()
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
    assert p.kick_y is not None and kick_speed(p.pos[1], p.velocity[1], p.kick_y) > -1
    return g, p


def test_landing_another_wall_and_an_air_jump_make_a_wall_fresh(monkeypatch):
    g, p = _kicked({6: 50})
    while not p.collisions["down"]:
        _tick(g, p, 1)
    assert p.kick_y is None

    g, p = _kicked({6: 50})
    p.wall_x = 0  # slid on another wall meanwhile
    _tick(g, p, 1)
    assert p.kick_y is None and p.wall_x == 6 * 16 - 8

    g, p = _kicked({6: 50})
    monkeypatch.setattr(p, "gear_name", lambda: "Moon Boots")
    monkeypatch.setattr(p, "_gear_inventory", lambda: type("Gear", (), {"moon_boots": 1, "shield": 0})())
    p.wall_slide, p.jumps, p.air_jumps, p.velocity[1] = False, 0, 1, 1.0
    assert p.jump()
    assert p.velocity[1] == AIR_JUMP_VELOCITY and p.kick_y is None


def test_kick_speed_spends_the_first_kicks_height():
    assert kick_speed(100, 1.0, None) == WALL_JUMP_VERTICAL_VEL
    assert kick_speed(100, 1.0, 100) == WALL_JUMP_VERTICAL_VEL
    assert kick_speed(140, 1.0, 100) == WALL_JUMP_VERTICAL_VEL
    assert WALL_JUMP_VERTICAL_VEL < kick_speed(85, 1.0, 100) < 0
    assert kick_speed(60, 1.0, 100) == 0.0
    assert kick_speed(60, -1.5, 100) == -1.5  # never slows a rise


def test_snapshots_carry_the_kick():
    g, p = _kicked({6: 50})
    data = SnapshotService.serialize(SnapshotService.capture(g, optimized=True))
    want = p.wall_x, p.kick_y
    p.wall_x, p.kick_y = 0, None
    SnapshotService.restore(g, SnapshotService.deserialize(data))
    assert (p.wall_x, p.kick_y) == want
    for old in data["players"]:  # a replay recorded before: the wall counts as fresh
        del old["wall_x"], old["kick_y"]
    SnapshotService.restore(g, SnapshotService.deserialize(data))
    assert (p.wall_x, p.kick_y) == (0, None)
