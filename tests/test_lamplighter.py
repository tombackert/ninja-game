"""The Lamplighter (scripts/guardians/lamp.py, data/maps/48.json): where the light falls, and where it does not."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import numpy as np  # noqa: E402
import pygame  # noqa: E402
import pytest  # noqa: E402

from game import Game  # noqa: E402
from scripts.boss import DEFEAT, HURT, INTRO, ROAR, THANKS  # noqa: E402
from scripts.guardians import Lamplighter  # noqa: E402
from scripts.guardians import lamp as lp  # noqa: E402
from scripts.guardians.brain import observe  # noqa: E402
from scripts.training_env import _SilentAudio, _SilentReplay  # noqa: E402

LEVEL = 48
HITS = Lamplighter.HITS


class _First:
    """A brain that takes the first attack it may."""

    def choose(self, obs, mask):
        return int(np.flatnonzero(mask)[0])


def _new_game():
    pygame.init()
    g = Game(fullscreen=False, audio=_SilentAudio(), replay=_SilentReplay(), level=LEVEL)
    g.load_level(LEVEL, lives=3)
    return g


@pytest.fixture
def game():
    return _new_game()


def _hold(g, frames):
    for _ in range(frames):
        g.movement = [False, False]
        g.step()


def _start(g):
    b = g.boss
    g.player.pos[:] = [b.arena.left + 8.0, b.arena.bottom - 15.0]
    _hold(g, INTRO + 4)
    assert b.fighting and b.state != "intro"
    return b


def _put(b, at, up=0):
    p = b.game.player
    p.pos[:] = [b.arena.left + at - 4, b.floor - 15.0 - up]
    p.velocity[:] = [0.0, 0.0]
    p.dashing = 0


def _begin(g, attack, phase=1, at=60.0, x=290.0):
    b = _start(g)
    b.hp = b.HITS - (phase - 1) * b.HITS_PER_PHASE
    b.brain = _First()
    b.PHASES = tuple(p.__class__(**{**p.__dict__, "rest": 9999}) for p in Lamplighter.PHASES)
    b.x, b.y, b.shaken, b.slow, b.lantern, b.theta = b.arena.left + x, float(b.floor), False, 0, None, None
    b.waves.clear()
    b.moths.clear()
    b._lamp_out()
    for p in b.pillars:
        p.rise = 0.0
    p = g.player
    p.invulnerable, p.lives = 0, 3
    _put(b, at)
    _hold(g, 1)
    b.move = b.MOVES.index(attack)
    b._attack(attack, p)
    return b


def _until(g, *states, limit=900, act=None):
    for _ in range(limit):
        if g.boss.state in states:
            return
        g.movement = [False, False]
        if act is not None:
            act()
        g.step()
    raise AssertionError(f"never {states}, still {g.boss.state}")


def test_the_net_picks_what_it_may(game):
    b = _start(game)
    assert b.brain.policy is not None and np.isfinite(observe(b)).all()
    for phase in b.PHASES:
        mask = b.allowed(phase)
        assert mask[b.brain.choose(observe(b), mask)]


def test_a_pillar_throws_a_shadow_to_the_wall_side(game):
    b = _start(game)
    x, foot = b.arena.left, b.floor - 7
    assert not b.shaded(x + 70, foot)
    for p in b.pillars:
        p.rise = 1.0
    for at, dark in ((60, True), (92, True), (110, False), (160, False), (210, False), (250, True), (10, False)):
        assert b.shaded(x + at, foot) is dark, at
    assert not b.shaded(x + 60, b.floor - 60)  # over the pillar's top it is light


def test_the_picture_of_the_light_ends_where_it_stops_to_burn(game):
    b = _begin(game, "noon", phase=3, at=160)
    _until(game, "noon")
    _hold(game, 4)
    for k in range(-14, 15):
        x, y = b._reach(k * 0.1)
        ux, uy = x - b.light[0], y - b.light[1]
        assert b.lit(b.light[0] + ux * 0.95, b.light[1] + uy * 0.95)
        past = (b.light[0] + ux * 1.05, b.light[1] + uy * 1.05)
        assert not b.arena.collidepoint(past) or not b.lit(*past)


def test_behind_a_pillar_the_light_passes_and_in_the_open_it_burns(game):
    for at, lives in ((72, 3), (160, 2), (248, 3)):
        b = _begin(game, "beam", at=at)
        _until(game, "crank")
        assert all(p.up for p in b.pillars) and not b.strike()  # up there nothing reaches him
        _until(game, "spent")
        assert game.player.lives == lives, at
        assert b.y == b.floor and not any(p.up for p in b.pillars) and b.hall.to_burn == 0
        assert b.strike() and b.hp == HITS - 1


def test_a_dash_goes_through_the_light(game):
    b = _begin(game, "beam", at=170)
    p = game.player

    def act():
        if b.state == "shine" and not p.dashing:
            light = b.light[0] + np.tan(min(1.3, b.theta + lp.BEAM)) * 100
            if -6 < p.rect().centerx - light < 20:
                p.flip = True
                p.dash()

    _until(game, "spent", act=act)
    assert p.lives == 3


def test_the_second_time_his_pillar_is_gone(game):
    b = _begin(game, "beam", phase=2, at=72)
    _until(game, "dark")
    assert [p.up for p in b.pillars] == [False, True] and game.player.lives == 3
    _until(game, "spent")
    assert game.player.lives == 2
    b = _begin(game, "beam", phase=2, at=72)
    _until(game, "dark")
    _hold(game, 40)
    _put(b, 248)
    _until(game, "spent")
    assert game.player.lives == 3


def test_there_is_time_to_run_from_pillar_to_pillar():
    for phase in lp.PHASES[1:]:
        way = lp.PILLARS[1] - lp.PILLARS[0]
        assert phase.gap + (lp.SPAN - lp.BEAM) / phase.turn > way - 30
        assert not phase.noons or phase.noon > way - 30


def test_his_staff_is_jumped(game):
    for jumps, lives in ((False, 2), (True, 3)):
        b = _begin(game, "staff", at=100, x=140)
        p = game.player

        def act(jumps=jumps, b=b, p=p):
            if jumps and b.state == "heft" and b.t == lp.PHASES[0].heft - 10:
                p.jump()

        _until(game, "recover", act=act)
        assert p.lives == lives and not b.waves


def test_later_he_sweeps_twice_and_knocks(game):
    b = _begin(game, "staff", phase=2, at=100, x=140)
    game.player.invulnerable = 10_000
    _until(game, "reap")
    _until(game, "heft")
    _until(game, "knock")
    _until(game, "recover")
    _hold(game, 2)
    assert [w.direction for w in b.waves] == [-1, 1]


def test_moths_dive_where_the_ninja_was_and_burn_out(game):
    b = _begin(game, "moths", at=80)
    _until(game, "lid")
    _hold(game, 30)
    assert len(b.moths) == lp.PHASES[0].moths
    for _ in range(300):
        _hold(game, 1)
        if any(m.diving for m in b.moths):
            break
    first = next(m for m in b.moths if m.diving)
    assert first.to == pytest.approx(game.player.rect().centerx, abs=2)
    _until(game, "rest")
    _hold(game, 30)
    assert game.player.lives < 3 and not b.moths


@pytest.mark.parametrize("dashing", (True, False))
def test_a_dash_and_a_jump_put_a_moth_out(game, dashing):
    b = _start(game)
    b._enter("rest")
    p = game.player
    p.invulnerable, p.lives = 0, 3
    _put(b, 60, up=0 if dashing else 24)
    m = lp.Moth(p.rect().centerx, p.rect().centery + (0 if dashing else 8), (0, 0), 1)
    m.to = float(m.x)
    b.moths = [m]
    p.dashing, p.velocity[1] = (60, 0.0) if dashing else (0, 1.0)
    b._feet[id(p)] = p.rect().bottom - 2
    b._touch(p)
    assert m.burnt == 0 and p.lives == 3
    assert dashing or p.velocity[1] < 0


def test_his_lantern_is_low_in_the_middle_and_high_at_the_walls(game):
    for at, lives in ((150, 2), (22, 3)):
        b = _begin(game, "swing", at=at)
        _until(game, "empty")
        _until(game, "rest")
        assert (game.player.lives == 3) == (lives == 3) and b.lantern is None
    b = _begin(game, "swing", at=22)
    _until(game, "empty")
    _hold(game, 30)
    assert b.strike() and b.lantern is None  # without it he is open


def test_a_low_ray_is_jumped_and_a_high_one_is_not(game):
    lanes = [lane for lane, _ in lp.PHASES[1].rays]
    assert lanes == [lp.LOW, lp.HIGH, lp.LOW]
    for wrong in (None, 0, 1):
        b = _begin(game, "mirrors", phase=2, at=90)
        p = game.player

        def act(wrong=wrong, b=b, p=p):
            if b.state != "mirrors":
                return
            lane, wait = b.rays[b.ray]
            if b.t == wait - 16 and lane == lp.LOW and b.ray != wrong:
                p.jump()
            if b.t == wait and b.ray == wrong == 1:  # in the air
                _put(b, 90, up=34)

        _until(game, "recover", act=act)
        assert (p.lives == 3) == (wrong is None), wrong


def test_at_noon_only_one_shadow_is_left(game):
    b = _begin(game, "noon", phase=3, at=72)
    p = game.player
    shelters = []

    def act():
        if b.state == "dawn" and b.t == 60:
            (up,) = [q for q in b.pillars if q.up]
            shelters.append(up.x - b.arena.left)
            _put(b, 72 if up is b.pillars[0] else 248)

    _until(game, "spent", act=act)
    assert shelters == [228, 92] and p.lives == 3
    b = _begin(game, "noon", phase=3, at=72)
    _until(game, "spent")
    assert game.player.lives < 3


def test_a_blow_puts_every_light_out(game):
    b = _start(game)
    game.player.invulnerable = 10_000
    hearts = len(game.cm.hearts)
    for hit in range(1, HITS):
        b.shaken, b.slow = False, 0
        b.moths = [lp.Moth(b.x - 40, b.floor - 60, (b.x - 40, b.floor - 90), 999)]
        b.hall.lamp(1.0, 1.0)
        b._enter("rest")
        assert b.strike() and all(m.burnt >= 0 for m in b.moths) and b.hall.to_burn == 0
        _until(game, "roar", "hop", limit=HURT * 3)
        assert (b.state == "roar") == (hit % 2 == 0)
        if b.state == "roar":
            _hold(game, ROAR + 30)
    assert b.hall.turning and len(game.cm.hearts) == hearts + 1


def test_freed_he_stays_and_the_lamp_burns_on(game):
    b = _start(game)
    b.hp, b.shaken = 1, False
    b._enter("rest")
    game.talks = True
    assert b.strike() and game.boss_beaten
    for _ in range(DEFEAT * 3 + THANKS + 60):
        game.step()
        if game.talk is not None:
            break
    assert game.talk is not None and game.talk.scene == "lamp_warden_after"
    game.talk = None
    _hold(game, 20)
    assert b._look() == "lamp_warden_free" and not b.way_out.shut and b.hall.burn > 0.7
    assert not b.lit(b.arena.centerx, b.floor - 8)


def test_same_inputs_play_the_same_fight():
    def run():
        g = _new_game()
        _start(g)
        g.player.lives = 9
        trace = []
        for t in range(1500):
            g.movement = [t % 90 > 60, t % 90 <= 60]
            if t % 45 == 0:
                g.player.jump()
            g.step()
            b = g.boss
            trace.append((b.state, round(b.x, 3), b.hp, b.move, b.theta, tuple(round(m.x, 3) for m in b.moths),
                          tuple(np.round(g.player.pos, 3))))  # fmt: skip
        return trace

    assert run() == run()


def test_drawing_him_changes_nothing():
    surface = pygame.Surface((480, 270))
    for phase in (1, 3):
        for attack in Lamplighter.PHASES[phase - 1].moves:
            g = _new_game()
            b = _begin(g, attack, phase)
            g.player.invulnerable = 10_000
            offset = (b.arena.centerx - 240, b.arena.centery - 135)

            def now(b=b):
                return (b.x, b.y, b.hp, b.state, b.t, b.theta, len(b.moths), b.ray, b.hall.burn, b.hall.dusk,
                        b.lantern and b.lantern.x, tuple(p.rise for p in b.pillars))  # fmt: skip

            for _ in range(60):
                _hold(g, 6)
                before = now()
                b.render_back(surface, offset)
                b.render_hall(surface, offset)
                b.render(surface, offset)
                b.render_over(surface, offset)
                b.lights()
                assert now() == before


def test_he_ends_the_sixth_chapter():
    from scripts import story
    from scripts.level_cache import list_levels, list_online_levels
    from scripts.localization import LocalizationService

    levels = list_levels()
    assert levels[levels.index(LEVEL) - 1] == 35 and LEVEL not in list_online_levels()
    for scene in ("lamp_warden_before", "lamp_warden_after"):
        for idx in range(len(story.SCENES[scene])):
            text = LocalizationService.get().translate(f"talk.{scene}.{idx + 1}")
            assert len(story.wrap(text, 8, story.BOX[0] - story.FACE - 40)) <= 2, text
