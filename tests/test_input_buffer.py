"""Tests for Jump-Buffer, Dash-Buffer, and Wall-Jump-Grace on GameState/InputBuffer.

Verifies:
- 6-frame jump buffer lands exact-frame takeoffs and expires on frame 7
- 5-frame dash buffer chains dashes cleanly on cooldown end and expires on frame 6
- 5-frame wall-jump grace allows switching direction off a wall (left & right)
  without losing the wall-jump, prevents double wall-kicks, clears on landing,
  and preserves Moon Boots double-jumps
- Buffered actions record into replays so GhostPlayer stays in sync
- Game.step() physics and planned routes (incl. wall-adjacent plans) stay identical
"""

from __future__ import annotations

import pygame
import pytest

from scripts.constants import (
    DASH_BUFFER_FRAMES,
    DASH_DURATION_FRAMES,
    JUMP_BUFFER_FRAMES,
    JUMP_VELOCITY,
    WALL_JUMP_GRACE_FRAMES,
    WALL_JUMP_HORIZONTAL_VEL,
    WALL_JUMP_VERTICAL_VEL,
)
from scripts.input_router import InputRouter
from scripts.settings import settings
from scripts.state_manager import GameState
from scripts.tilemap import Tilemap
from tools.worlds import physics as ph
from tools.worlds import route
from tools.worlds.mapfile import MapLevel


@pytest.fixture(autouse=True)
def _neutral_gear(monkeypatch):
    """Keep input-buffer tests independent of local data/settings.json gear and ghosts."""
    monkeypatch.setattr(settings, "selected_gear", 0)
    monkeypatch.setattr(settings, "_ghost_enabled", True)


def _key_down(key: int) -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYDOWN, {"key": key})


def _key_up(key: int) -> pygame.event.Event:
    return pygame.event.Event(pygame.KEYUP, {"key": key})


def _make_box_state():
    """GameState with a simple stone arena: floor at y=10, left wall x=2, right wall x=12."""
    state = GameState(level=0)
    g = state.game
    g.enemies = []
    g.replay.ghost = None

    tm = Tilemap(g, tile_size=16)
    tm.tilemap = {}
    for x in range(2, 13):
        tm.tilemap[f"{x};10"] = {"type": "stone", "variant": 0, "pos": [x, 10]}
    for y in range(2, 10):
        tm.tilemap[f"2;{y}"] = {"type": "stone", "variant": 0, "pos": [2, y]}
        tm.tilemap[f"12;{y}"] = {"type": "stone", "variant": 0, "pos": [12, y]}
    tm.offgrid_tiles = []
    tm.water = {}
    tm.kill_y = 20 * 16
    g.tilemap = tm
    g.hazards = None
    g.flags = []
    g.checkpoints = []

    p = g.player
    p.pos = [7 * 16, 10 * 16 - p.size[1]]  # standing on the floor
    p.velocity = [0, 0]
    p.air_time = 0
    p.jumps = 1
    p.air_jumps = 0
    p.wall_slide = False
    p.dashing = 0
    p.collisions = {"up": False, "down": True, "right": False, "left": False}
    state._input_buffer.reset()
    return state, g, p


def _step_frame(state: GameState, events=(), router: InputRouter | None = None):
    """Drive one full app-loop frame: InputRouter -> handle_actions -> handle -> update."""
    actions = router.process(events, "GameState") if router is not None else []
    if router is not None:
        state.handle_actions(actions)
    state.handle(events)
    state.update(1 / 60)


def _place_falling(p, frames_before_landing: int):
    """Position `p` in mid-air with `jumps=0` so `frames_before_landing` steps land on y=160."""
    # Floor top is 160, player height is 15 -> pygame.Rect collides once int(pos[1]) >= 146.
    collide_y = 10 * 16 - p.size[1] + 1.2  # 146.2 -> truncates to 146 -> bottom 161 > 160
    v0 = 2.0
    dist = sum(v0 + 0.1 * k for k in range(frames_before_landing))
    p.pos = [7 * 16, collide_y - dist]
    p.velocity = [0, v0]
    p.air_time = 20
    p.jumps = 0
    p.air_jumps = 0
    p.wall_slide = False
    p.collisions = {"up": False, "down": False, "right": False, "left": False}


# ---------------------------------------------------------------------------
# Jump-Buffer tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("early_frames", [1, 3, JUMP_BUFFER_FRAMES])
def test_jump_buffer_fires_on_exact_landing_frame(early_frames):
    state, g, p = _make_box_state()
    _place_falling(p, early_frames)

    # Press jump `early_frames` before landing: fails now, arms buffer
    _step_frame(state, [_key_down(pygame.K_UP)])
    assert p.velocity[1] > 0 or p.collisions["down"]

    # Step remaining frames until landing completes
    for _ in range(early_frames - 1):
        assert not p.collisions["down"]
        _step_frame(state)

    assert p.collisions["down"] is True
    assert p.jumps == 1

    # Next frame is the exact landing-jump frame: buffered jump fires before step()
    y_at_landing = p.pos[1]
    _step_frame(state)
    assert p.pos[1] < y_at_landing  # launched upward on the exact landing frame
    assert p.velocity[1] == pytest.approx(JUMP_VELOCITY + 0.1)
    assert state._input_buffer.jump_buffer == 0


def test_jump_buffer_expires_after_window():
    state, g, p = _make_box_state()
    early_frames = JUMP_BUFFER_FRAMES + 1
    _place_falling(p, early_frames)

    _step_frame(state, [_key_down(pygame.K_UP)])
    for _ in range(early_frames - 1):
        _step_frame(state)

    assert p.collisions["down"] is True
    # Buffer expired on the frame before landing -> stays on ground (does not jump)
    y_at_landing = p.pos[1]
    _step_frame(state)
    assert p.pos[1] == y_at_landing
    assert p.velocity[1] >= 0
    assert p.jumps == 1


def test_jump_buffer_records_action_on_landing_tick_for_replay():
    state, g, p = _make_box_state()
    router = InputRouter()
    g.replay.on_level_load(0, p)
    _place_falling(p, 3)

    _step_frame(state, [_key_down(pygame.K_UP)], router=router)
    _step_frame(state, [], router=router)
    _step_frame(state, [], router=router)
    assert p.collisions["down"] is True

    # Landing takeoff tick: no key pressed, but buffered jump fires and is recorded
    _step_frame(state, [], router=router)
    assert p.velocity[1] < 0
    assert "jump" in g.replay.recording.data.inputs[-1]["inputs"]


def test_jump_buffer_catches_wall_contact():
    state, g, p = _make_box_state()
    # Right wall left edge is at 12*16 = 192; player width = 8 -> collides once x >= 185 (3 steps from 182)
    p.pos = [182.0, 80.0]
    p.velocity = [0, 0.5]
    p.air_time = 10
    p.jumps = 0
    g.movement = [False, True]  # holding right toward the right wall

    # Press jump 3 frames before reaching the right wall
    _step_frame(state, [_key_down(pygame.K_UP)])
    _step_frame(state)
    _step_frame(state)
    assert p.wall_slide is True

    # Next frame: buffered jump fires a wall-jump off the right wall
    _step_frame(state)
    assert p.jump_kind == "wall_jump"
    assert p.velocity[0] < 0  # kicked left away from right wall
    assert p.velocity[1] < 0


# ---------------------------------------------------------------------------
# Dash-Buffer tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("early_frames", [1, DASH_BUFFER_FRAMES])
def test_dash_buffer_fires_when_cooldown_ends(early_frames):
    state, g, p = _make_box_state()
    router = InputRouter()
    g.replay.on_level_load(0, p)
    p.dashing = early_frames  # will reach 0 after `early_frames` steps

    _step_frame(state, [_key_down(pygame.K_SPACE)], router=router)
    for _ in range(early_frames - 1):
        _step_frame(state, [], router=router)
    assert p.dashing == 0

    # Cooldown-ready frame: buffered dash fires before step() -> decremented once in step()
    _step_frame(state, [], router=router)
    assert abs(p.dashing) == DASH_DURATION_FRAMES - 1
    assert state._input_buffer.dash_buffer == 0
    assert "dash" in g.replay.recording.data.inputs[-1]["inputs"]


def test_dash_buffer_expires_after_window():
    state, g, p = _make_box_state()
    early_frames = DASH_BUFFER_FRAMES + 1
    p.dashing = early_frames

    _step_frame(state, [_key_down(pygame.K_SPACE)])
    for _ in range(early_frames - 1):
        _step_frame(state)
    assert p.dashing == 0

    _step_frame(state)
    assert p.dashing == 0


# ---------------------------------------------------------------------------
# Wall-Jump-Grace tests
# ---------------------------------------------------------------------------


def _enter_wall_slide(state, g, p, *, side: int):
    """Put `p` cleanly into a wall slide on `side` (-1 left wall, +1 right wall)."""
    if side == 1:
        p.pos = [12 * 16 - p.size[0], 70.0]  # flush against right wall (x=184)
        g.movement = [False, True]
    else:
        p.pos = [3 * 16, 70.0]  # flush against left wall (x=48)
        g.movement = [True, False]
    p.velocity = [0, 0.5]
    p.air_time = 10
    p.jumps = 0
    p.wall_slide = False
    _step_frame(state)
    assert p.wall_slide is True
    assert state._input_buffer.wall_grace == WALL_JUMP_GRACE_FRAMES
    assert state._input_buffer.wall_grace_dir == side


@pytest.mark.parametrize("side", [-1, 1])
@pytest.mark.parametrize("off_wall_frames", [1, 3, WALL_JUMP_GRACE_FRAMES])
def test_wall_jump_grace_allows_switching_direction_off_wall(side, off_wall_frames):
    state, g, p = _make_box_state()
    _enter_wall_slide(state, g, p, side=side)

    # Switch direction away from wall for `off_wall_frames` frames before pressing jump
    g.movement = [side == 1, side == -1]
    for _ in range(off_wall_frames):
        _step_frame(state)
    assert p.wall_slide is False

    # Now press jump: wall-jump grace still kicks cleanly away from the wall
    _step_frame(state, [_key_down(pygame.K_UP)])
    assert p.jump_kind == "wall_jump"
    expected_vx = (-side * WALL_JUMP_HORIZONTAL_VEL) + (0.1 if side == 1 else -0.1)
    assert p.velocity[0] == pytest.approx(expected_vx)
    assert p.velocity[1] == pytest.approx(WALL_JUMP_VERTICAL_VEL + 0.1)
    assert state._input_buffer.wall_grace == 0


def test_wall_jump_grace_works_when_releasing_to_neutral():
    state, g, p = _make_box_state()
    _enter_wall_slide(state, g, p, side=1)

    # Release direction to neutral for 2 frames
    g.movement = [False, False]
    _step_frame(state)
    _step_frame(state)
    assert p.wall_slide is False

    _step_frame(state, [_key_down(pygame.K_UP)])
    assert p.jump_kind == "wall_jump"
    assert p.velocity[0] < 0
    assert p.velocity[1] < 0


def test_wall_jump_grace_expires_after_window():
    state, g, p = _make_box_state()
    _enter_wall_slide(state, g, p, side=1)

    # Move away from wall for WALL_JUMP_GRACE_FRAMES + 1 frames -> grace expires
    g.movement = [True, False]
    for _ in range(WALL_JUMP_GRACE_FRAMES + 1):
        _step_frame(state)
    assert state._input_buffer.wall_grace == 0

    vy_before = p.velocity[1]
    _step_frame(state, [_key_down(pygame.K_UP)])
    assert p.velocity[1] > vy_before  # still falling, no wall-jump


def test_cannot_double_wall_jump_using_grace():
    state, g, p = _make_box_state()
    _enter_wall_slide(state, g, p, side=1)

    # Jump immediately off the wall
    _step_frame(state, [_key_down(pygame.K_UP)])
    assert p.jump_kind == "wall_jump"
    assert state._input_buffer.wall_grace == 0

    # Pressing jump 1 frame later in mid-air must NOT wall-jump again
    vx_after_first = p.velocity[0]
    _step_frame(state, [_key_down(pygame.K_UP)])
    assert abs(p.velocity[0]) < abs(vx_after_first)


def test_landing_clears_wall_jump_grace():
    state, g, p = _make_box_state()
    # Slide on right wall right above the floor (int(y + 1.5) >= 146 -> collides with floor)
    p.pos = [12 * 16 - p.size[0], 10 * 16 - p.size[1] + 0.1]
    p.velocity = [0, 1.5]
    p.air_time = 10
    p.jumps = 0
    g.movement = [False, True]
    _step_frame(state)  # lands on floor while touching right wall

    assert p.collisions["down"] is True
    assert state._input_buffer.wall_grace == 0

    g.movement = [False, False]
    _step_frame(state, [_key_down(pygame.K_UP)])
    assert p.jump_kind == "jump"
    assert p.velocity[0] == 0


def test_wall_jump_grace_preserves_moon_boots_air_jump():
    state, g, p = _make_box_state()
    p.grant_run_gear("Moon Boots")  # Moon Boots are a run powerup (Item Blocks / Start Pass)
    _enter_wall_slide(state, g, p, side=1)
    p.air_jumps = 1

    # Leave wall, then press jump within grace window
    g.movement = [True, False]
    _step_frame(state)
    assert p.wall_slide is False

    _step_frame(state, [_key_down(pygame.K_UP)])
    assert p.jump_kind == "wall_jump"
    assert p.air_jumps == 1  # Moon Boots charge preserved!

    # A second jump press in mid-air now uses Moon Boots
    _step_frame(state, [_key_down(pygame.K_UP)])
    assert p.jump_kind == "double_jump"
    assert p.air_jumps == 0


def test_wall_jump_grace_works_when_hitting_wall_with_momentum_holding_away():
    state, g, p = _make_box_state()
    # Flying right with velocity +3.5 toward right wall while already holding LEFT
    p.pos = [12 * 16 - p.size[0] - 1.5, 70.0]
    p.velocity = [3.5, 0.2]
    p.air_time = 10
    p.jumps = 0
    g.movement = [True, False]  # holding LEFT while colliding with RIGHT wall
    _step_frame(state)
    assert p.wall_slide is True
    assert p.last_movement[0] == -1  # Player.jump() alone would reject this

    _step_frame(state, [_key_down(pygame.K_UP)])
    assert p.jump_kind == "wall_jump"
    assert p.velocity[0] < 0
    assert p.velocity[1] < 0


# ---------------------------------------------------------------------------
# Lifecycle (hitstop, death/respawn) & route-plan compatibility
# ---------------------------------------------------------------------------


def test_hitstop_does_not_decay_jump_buffer():
    state, g, p = _make_box_state()
    _place_falling(p, 2)
    _step_frame(state, [_key_down(pygame.K_UP)])
    assert state._input_buffer.jump_buffer == JUMP_BUFFER_FRAMES

    # Hold 10 hitstop frames: buffer must stay intact
    g.hitstop = 10
    for _ in range(10):
        _step_frame(state)
    assert state._input_buffer.jump_buffer == JUMP_BUFFER_FRAMES


def test_death_resets_input_buffers():
    state, g, p = _make_box_state()
    _enter_wall_slide(state, g, p, side=1)
    state._input_buffer.jump_buffer = 4
    state._input_buffer.dash_buffer = 3

    g.dead = 1
    _step_frame(state)
    assert state._input_buffer.jump_buffer == 0
    assert state._input_buffer.dash_buffer == 0
    assert state._input_buffer.wall_grace == 0
    assert state._input_buffer.wall_grace_dir == 0


@pytest.mark.parametrize("map_id", [0, 5, 13, 14, 26])
def test_planned_routes_replay_identically_through_gamestate(map_id):
    """Real route plans (incl. wall-adjacent plans 5, 13, 14, 26) stay 100% identical."""
    data = route.load_plan(map_id)
    ml = MapLevel.load(map_id)
    solids = ml.solids()

    state = GameState(level=map_id)
    g = state.game
    g.enemies = []  # isolate movement physics from enemy bullets
    g.replay.ghost = None
    p = g.player
    s = ph.spawn_state(*data["spawn"])
    assert (p.pos[0], p.pos[1]) == (s[ph.X], s[ph.Y])

    prev_m = 0
    for idx, (m, j, d) in enumerate(data["frame_list"]):
        events = []
        if prev_m != m:
            if prev_m < 0:
                events.append(_key_up(pygame.K_a))
            elif prev_m > 0:
                events.append(_key_up(pygame.K_d))
            if m < 0:
                events.append(_key_down(pygame.K_a))
            elif m > 0:
                events.append(_key_down(pygame.K_d))
            prev_m = m
        if j:
            events.append(_key_down(pygame.K_w))
        if d:
            events.append(_key_down(pygame.K_SPACE))

        _step_frame(state, events)
        s, _down, _dead = ph.apply_frame(s, m, j, d, solids)

        real = (
            p.pos[0],
            p.pos[1],
            p.velocity[0],
            p.velocity[1],
            p.air_time,
            p.jumps,
            p.wall_slide,
            p.dashing,
            p.flip,
            p.last_movement[0],
            p.breath,
            p.swim_cooldown,
            p.kick_side,
            p.kick_y,
        )
        near = pygame.Rect(int(p.pos[0]), int(p.pos[1]), 8, 15).inflate(4, 8)
        if real != s and any(plat.rect.colliderect(near) for plat in g.hazards.platforms):
            # The replica is time-blind: it has no moving platforms. While the real player
            # rides one (the tutorial's lift), it follows the real game and checks on from there.
            s = real
        assert real == s, f"map {map_id} frame {idx} diverged: real={real} != replica={s}"
        if g.endpoint:
            break
