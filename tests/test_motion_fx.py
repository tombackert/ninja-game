"""The ninja's motion looks: the arc stretch in the air, the flip on wall and
air jumps and the dash's afterimages. Looks only, like the rest of the game
feel (tests/test_game_feel.py): a run simulates the same drawn or not."""

import pygame

from scripts.constants import (
    DASH_DURATION_FRAMES,
    DASH_STRETCH,
    DASH_TRAIL_LEN,
    DASH_TRAIL_TICKS,
    MAX_FALL_SPEED,
    SPIN_FRAMES,
    WALL_JUMP_HORIZONTAL_VEL,
)
from scripts.rng_service import RNGService
from scripts.state_manager import GameState

LEVEL = 0


def _state():
    state = GameState()
    g = state.game
    g.level = LEVEL
    g.load_level(LEVEL)
    g.replay.ghost = None  # independent of locally saved replays
    return state, g


def _airborne(p, vy):
    p.collisions = {"up": False, "down": False, "right": False, "left": False}
    p.wall_slide = False
    p.water = None
    p.dashing = 0
    p.air_time = 10
    p.velocity = [0, vy]
    p.squash = 0


def test_arc_is_wide_at_the_apex_and_thin_falling():
    _, g = _state()
    p = g.player
    _airborne(p, 0)
    apex_w, apex_h = p.squash_scale()
    assert apex_w > 1.0 > apex_h
    _airborne(p, MAX_FALL_SPEED)
    fall_w, fall_h = p.squash_scale()
    assert fall_w < 1.0 < fall_h
    _airborne(p, -1.5)
    rise_w, _ = p.squash_scale()
    assert fall_w < rise_w < apex_w


def test_standing_is_not_stretched():
    _, g = _state()
    p = g.player
    for _ in range(120):  # come down at the spawn and stand
        p.update(g.tilemap, (0, 0))
    assert p.squash_scale() == (1.0, 1.0)
    assert p.sprite_angle() == 0


def test_wall_jump_does_not_flip():
    _, g = _state()
    p = g.player
    _airborne(p, 0)
    p.velocity[0] = -WALL_JUMP_HORIZONTAL_VEL  # kicked off a wall on the right
    p._wall_kick(p.rect().midright, -1)
    assert p.spin == 0 and p.sprite_angle() == 0


def test_air_jump_flips_once_forward():
    _, g = _state()
    p = g.player
    _airborne(p, 1)
    p.velocity[0] = -2  # flying left: counter-clockwise
    p.grapple_point = [p.pos[0], p.pos[1] - 40]
    assert p.jump() is True  # letting go of the grapple: an air jump
    angles = []
    while p.spin:
        angles.append(p.sprite_angle())
        p.spin -= 1
    assert len(angles) == SPIN_FRAMES
    assert angles[0] == 0 and p.sprite_angle() == 0
    assert all(b < a for a, b in zip(angles, angles[1:]))  # one way round
    assert -360 < angles[-1] < -300


def test_landing_ends_the_flip():
    _, g = _state()
    p = g.player
    for _ in range(120):
        p.update(g.tilemap, (0, 0))
    p.spin = SPIN_FRAMES
    for _ in range(3):  # a standing ninja touches down every other tick
        p.update(g.tilemap, (0, 0))
    assert p.spin == 0


def test_turned_sprite_keeps_its_middle():
    _, g = _state()
    p = g.player
    img = p.animation.img()
    offset = (p.pos[0] - 20, p.pos[1] - 20)
    plain = pygame.Surface((64, 64), pygame.SRCALPHA)
    p.blit_sprite(plain, img, offset, angle=0, scale=(1.0, 1.0))
    turned = pygame.Surface((64, 64), pygame.SRCALPHA)
    p.blit_sprite(turned, img, offset, angle=90)
    a, b = plain.get_bounding_rect(), turned.get_bounding_rect()
    assert (a.width, a.height) == (b.height, b.width)
    assert abs(a.centerx - b.centerx) <= 2 and abs(a.centery - b.centery) <= 2


def _dash_frames(g, surf):
    """Dash right from the spawn, drawing every tick; trail length per tick."""
    p = g.player
    for _ in range(120):
        p.update(g.tilemap, (0, 0))
    p.flip = False
    p.dash()
    lengths = []
    for _ in range(DASH_DURATION_FRAMES):
        p.update(g.tilemap, (0, 0))
        surf.fill((0, 0, 0, 0))
        p.render_trail(surf, g.scroll)
        lengths.append(len([e for e in p._trail if p.fx_tick - e[0] > 0]))
    return lengths


def test_dash_draws_the_ninja_and_a_fading_trail():
    _, g = _state()
    p = g.player
    surf = pygame.Surface((g.BASE_W, g.BASE_H), pygame.SRCALPHA)
    for _ in range(120):
        p.update(g.tilemap, (0, 0))
    p.flip = False
    p.dash()
    p.update(g.tilemap, (0, 0))
    assert p.dash_active() and p.squash_scale() == DASH_STRETCH
    p.render(surf, g.scroll)
    assert surf.get_bounding_rect().width > 0  # visible mid-dash

    _, fresh = _state()
    lengths = _dash_frames(fresh, surf)
    assert max(lengths) == DASH_TRAIL_LEN
    assert lengths[-1] == 0  # faded out after the dash
    assert DASH_TRAIL_TICKS < DASH_DURATION_FRAMES


def test_drawing_the_trail_does_not_change_the_simulation():
    def run(render):
        state, g = _state()
        RNGService.get().seed(7)
        surf = pygame.Surface((g.BASE_W, g.BASE_H))
        for t in range(240):
            g.movement = [False, True]
            if t % 40 == 5:
                g.player.dash()
            if t % 40 == 20:
                g.player.jump()
            g.step()
            if render:
                state.render(surf)
        return RNGService.get().get_state(), list(g.player.pos), [list(e.pos) for e in g.enemies]

    assert run(render=False) == run(render=True)


def test_air_poses_follow_the_arc():
    _, g = _state()
    p = g.player
    for _ in range(120):
        p.update(g.tilemap, (0, 0))
    p.collisions["down"] = True
    p.air_time = 0
    p.jumps = 1
    assert p.jump() is True
    seen = []
    for _ in range(80):
        p.update(g.tilemap, (0, 0))
        if p.air_time > 4 and (not seen or seen[-1] != p.action):
            seen.append(p.action)
        if p.collisions["down"]:
            break
    assert seen[:2] == ["jump", "fall"]


def test_dash_shows_the_lunge_then_lets_go():
    _, g = _state()
    p = g.player
    for _ in range(120):
        p.update(g.tilemap, (0, 0))
    p.dash()
    p.update(g.tilemap, (0, 0))
    assert p.action == "dash"
    for _ in range(DASH_DURATION_FRAMES):
        p.update(g.tilemap, (0, 0))
    assert p.action == "idle"


def test_a_dash_leaves_dust_where_it_set_off_on_the_ground_and_in_the_air():
    from scripts.dust import Dust

    _, g = _state()
    p = g.player
    for _ in range(120):
        p.update(g.tilemap, (0, 0))

    def puffs_from_dash():
        g.particles[:] = [q for q in g.particles if not isinstance(q, Dust)]
        p.dash()
        p.update(g.tilemap, (0, 0))
        return [q for q in g.particles if isinstance(q, Dust)]

    feet = p.rect().bottom
    ground = puffs_from_dash()
    assert ground and all(abs(q.pos[1] - feet) <= 2 for q in ground)  # kicked up by the feet
    for _ in range(DASH_DURATION_FRAMES + 5):
        p.update(g.tilemap, (0, 0))
    p.jump()
    for _ in range(8):
        p.update(g.tilemap, (0, 0))
    before = p.rect().centery
    air = puffs_from_dash()
    low, high = sorted((before, p.rect().centery))  # the body moves in the tick it sets off
    assert p.air_time > 4 and len(air) >= 4
    assert all(low - 6 <= q.pos[1] <= high + 6 for q in air)  # a cloud where the body was
    assert all(q.velocity[0] < 0 for q in air)  # blown back behind a dash to the right


def test_every_skin_has_the_new_poses():
    import os

    from scripts.collectableManager import CollectableManager

    root = "data/images/entities/player"
    for anim in ("fall", "dash", "tuck", "roll"):
        count = len(os.listdir(f"{root}/default/{anim}"))
        assert count >= 1
        for skin in CollectableManager.SKIN_PATHS:
            assert len(os.listdir(f"{root}/{skin}/{anim}")) == count, (skin, anim)


def _run_on_ground(g, ticks, move=-1):
    for _ in range(ticks):
        g.player.update(g.tilemap, (move, 0))


def test_roll_needs_a_running_ninja():
    _, g = _state()
    p = g.player
    _run_on_ground(g, 120, move=0)
    assert p.roll() is False and not p.rolling


def test_roll_turns_with_the_distance_and_ends_after_one_turn():
    from scripts.constants import ROLL_TURN_PX

    _, g = _state()
    p = g.player
    _run_on_ground(g, 120, move=0)
    _run_on_ground(g, 3)  # running left
    assert p.roll() is True
    start = p.pos[0]
    frames, steps = [], 0
    while p.rolling:
        p.update(g.tilemap, (-1, 0))
        if p.rolling:
            assert p.action == "roll"
            steps = len(p.animation.images)
            frames.append(p.animation.images.index(p.animation.img()))
        assert len(frames) < 200
    rolled = start - p.pos[0]
    assert ROLL_TURN_PX - 2 <= rolled <= ROLL_TURN_PX + 2  # one turn's distance
    assert frames == sorted(frames)  # it turns one way
    assert set(frames) == set(range(steps))  # every step of the turn shown
    assert p.action == "run" and p.squash  # springs up out of it


def test_rolling_body_touches_the_ground():
    _, g = _state()
    p = g.player
    _run_on_ground(g, 120, move=0)
    _run_on_ground(g, 3)
    p.roll()
    ground = p.rect().bottom
    while p.rolling:
        p.update(g.tilemap, (-1, 0))
        if p.rolling:
            img = p.animation.img()
            x, y = p.sprite_pos(img)
            assert abs(y + img.get_bounding_rect().bottom - ground) < 1
            assert abs(x + img.get_width() / 2 - p.rect().centerx) <= 1  # turns about the hitbox middle


def test_roll_is_looks_only():
    def run(roll):
        _, g = _state()
        RNGService.get().seed(3)
        for t in range(200):
            g.movement = [True, False]
            if roll and t % 50 == 20:
                g.player.roll()
            g.step()
        return RNGService.get().get_state(), list(g.player.pos), list(g.player.velocity)

    assert run(roll=False) == run(roll=True)


def test_down_in_the_air_flips_tucked():
    from scripts.constants import ROLL_AIR_FRAMES

    _, g = _state()
    p = g.player
    _run_on_ground(g, 120, move=0)
    p.jump()
    for _ in range(3):
        p.update(g.tilemap, (0, 0))
    assert p.roll() is True and p.rolling
    frames, steps = [], 0
    for _ in range(ROLL_AIR_FRAMES + 2):
        p.update(g.tilemap, (0, 0))
        if p.rolling:
            assert p.action == "roll"
            steps = len(p.animation.images)
            frames.append(p.animation.images.index(p.animation.img()))
    assert not p.rolling and p.air_time > 4  # one flip, over before it lands
    assert frames == sorted(frames) and len(set(frames)) >= steps - 2
    assert p.action in ("jump", "fall")


def test_an_air_flip_rolls_on_after_landing():
    _, g = _state()
    p = g.player
    _run_on_ground(g, 120, move=0)
    p.velocity[1] = 2.0  # coming down
    p.pos[1] -= 6
    p.update(g.tilemap, (-1, 0))
    p.air_time = 10
    assert p.roll() is True
    landed_rolling = False
    for _ in range(80):
        p.update(g.tilemap, (-1, 0))
        landed_rolling = landed_rolling or (p.rolling and p.air_time == 0)
        if not p.rolling:
            break
    assert landed_rolling and not p.rolling
