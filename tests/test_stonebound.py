"""The Stonebound (scripts/guardians/stone.py, data/maps/44.json): its crystals are weapon, cover and trap."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import numpy as np  # noqa: E402
import pygame  # noqa: E402
import pytest  # noqa: E402

from game import Game  # noqa: E402
from scripts.boss import DEFEAT, HURT, INTRO, ROAR, THANKS  # noqa: E402
from scripts.guardians import Stonebound  # noqa: E402
from scripts.guardians import stone as st  # noqa: E402
from scripts.guardians.brain import observe  # noqa: E402
from scripts.training_env import _SilentAudio, _SilentReplay  # noqa: E402

LEVEL = 44
HITS = Stonebound.HITS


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


def _stand(b, *columns):
    """Crystals that stand already."""
    for k in columns:
        c = st.Crystal(k, b.arena, 1)
        c.age = 20
        b.crystals.append(c)


def _begin(g, attack, phase=1, at=60.0, crystals=()):
    b = _start(g)
    for c in b.crystals[:]:
        b._shatter(c)
    b.hp = b.HITS - (phase - 1) * b.HITS_PER_PHASE
    b.brain = _First()
    b.x, b.y, b.waves, b.icicles, b.shaken, b.slow = float(b.arena.right - 17), float(b.floor), [], [], False, 0
    p = g.player
    p.pos[:] = [b.arena.left + at - 4, b.floor - 15.0]
    p.velocity[:] = [0.0, 0.0]
    p.dashing = p.invulnerable = 0
    p.lives = 3
    _stand(b, *crystals)
    _hold(g, 1)
    b.move = b.MOVES.index(attack)
    b._attack(attack, p)
    return b


def _until(g, *states, limit=500, act=None):
    for _ in range(limit):
        if g.boss.state in states:
            return
        g.movement = [False, False]
        if act is not None:
            act()
        g.step()
    raise AssertionError(f"never {states}, still {g.boss.state}")


def test_the_net_sees_the_crystals_and_picks_what_is_possible(game):
    b = _start(game)
    assert b.brain.policy is not None
    _stand(b, 4, 9)
    obs = observe(b)
    assert np.isfinite(obs).all() and obs[-3] == 0.5
    for phase in b.PHASES:
        mask = b.allowed(phase)
        assert mask[b.brain.choose(obs, mask)]


def test_it_rolls_only_where_something_stops_it(game):
    b = _start(game)
    for c in b.crystals[:]:
        b._shatter(c)
    roll, burst, grow = (b.MOVES.index(m) for m in ("roll", "burst", "grow"))
    for since in range(4):
        b.since_opener = since
        for phase in b.PHASES:
            mask = b.allowed(phase)
            assert mask.any() and not mask[roll] and not mask[burst]
    assert mask[grow]  # long without an opening: it calls new ones
    _stand(b, 5)
    assert list(np.flatnonzero(b.allowed(b.PHASES[2]))) == [roll]


def test_a_crystal_breaks_out_where_the_ninja_stands(game):
    b = _begin(game, "grow", at=90)
    _hold(game, st.LIFT + 2)
    first = b.crystals[0]
    assert abs(first.x - game.player.rect().centerx) <= 8 and not first.up
    _hold(game, b.PHASES[0].sprout + st.SHOOT)
    assert game.player.lives == 2  # who stays is hit


def test_no_blow_keeps_it_from_calling_them(game):
    """Else who hits it each time it calls never meets a crystal, and wins in seconds (a trained net did)."""
    b = _begin(game, "grow", at=90)
    p = game.player
    p.invulnerable = 10_000
    for t in range(st.LIFT + b.PHASES[0].sprout):
        if t % 40 == 20:
            p.pos[:] = [b.x - 50, b.floor - 15.0]
            p.flip = False
            p.dash()
        _hold(game, 1)
    assert b.state == "grow" and b.hp == HITS and b.log is not None
    _until(game, "rest")
    assert len(b.standing) == b.PHASES[0].sites and b.strike()


def test_who_leaves_the_cracks_has_a_wall_there(game):
    b = _begin(game, "grow", at=90)
    _hold(game, st.LIFT + 2)
    p, first = game.player, b.crystals[0]
    p.pos[0] = first.x - 40
    _hold(game, b.PHASES[0].sprout + st.SHOOT + 2)
    assert p.lives == 3 and first.solid
    for _ in range(90):
        game.movement = [False, True]
        game.step()
    assert p.rect().right == first.rect().left  # a wall
    b._shatter(first)
    assert not game.tilemap.barriers.keys() & set(first.cells)


def test_a_crystal_is_never_solid_around_the_ninja(game):
    b = _begin(game, "quake")
    c = st.Crystal(6, b.arena, 1)
    c.age = 30
    b.crystals.append(c)
    game.player.pos[:] = [c.x - 4, b.floor - 15.0]
    game.player.invulnerable = 1000
    _hold(game, 5)
    assert not c.solid
    game.player.pos[0] = c.x + 30
    _hold(game, 2)
    assert c.solid


def test_a_crystal_stops_the_ball_and_shelters_the_ninja(game):
    b = _begin(game, "roll", at=70, crystals=(8,))
    _until(game, "dazed")
    assert game.player.lives == 3 and not b.crystals
    p = game.player
    p.pos[:] = [b.x - 50, b.floor - 15.0]
    p.flip = False
    p.dash()
    _hold(game, 14)
    assert b.hp == HITS - 1 and p.lives == 3


def test_later_it_breaks_through_the_cracked_ones(game):
    b = _begin(game, "roll", phase=3, at=24, crystals=(5, 9, 13))
    _until(game, "curl")
    _hold(game, 3)
    assert [c.cracked for c in sorted(b.crystals, key=lambda c: c.x)] == [False, True, True]
    _until(game, "dazed")
    assert game.player.lives == 3 and b.x < b.arena.left + 5 * 16 + 48


def test_the_ball_hits_who_stands_in_its_way_but_not_who_dashes_through(game):
    b = _begin(game, "roll", at=150, crystals=(5,))
    _until(game, "dazed")
    assert game.player.lives == 2
    b = _begin(game, "roll", at=150, crystals=(5,))
    p = game.player

    def act():
        if b.state == "roll" and b.x - p.rect().centerx < 46 and not p.dashing:
            p.flip = False
            p.dash()

    _until(game, "dazed", act=act)
    assert p.lives == 3 and b.log is not None and b.hp == HITS


def test_crystals_stop_the_waves_of_a_quake(game):
    for crystals, lives in (((8,), 3), ((), 2)):
        b = _begin(game, "quake", at=60, crystals=crystals)
        _until(game, "recover")
        _hold(game, 160)
        assert game.player.lives == lives, crystals
        b.state = "rest"


def test_between_the_marks_nothing_falls(game):
    for phase in (1, 3):
        b = _begin(game, "rain", phase=phase, at=60)
        b.PHASES = tuple(p.__class__(**{**p.__dict__, "rest": 9999}) for p in Stonebound.PHASES)
        p = game.player
        hit = {}
        for sweep in range(b.PHASES[phase - 1].sweeps):
            _hold(game, st.SWEEP_AT + 2 if sweep == 0 else st.SWEEP_GAP)
            spots = [i.x for i in b.icicles if i.age <= st.DROP_WARN]
            assert np.diff(sorted(spots)).min() >= st.DROP_GAP / 2
            hit[sweep] = sorted(spots)
        _begin(game, "rain", phase=phase, at=hit[0][3] + 16 - b.arena.left)
        _hold(game, st.SWEEP_AT + st.SWEEP_GAP - 2)
        assert p.lives == 3
        _begin(game, "rain", phase=phase, at=hit[0][3] - b.arena.left)
        _hold(game, st.SWEEP_AT + st.SWEEP_GAP + 60)
        assert p.lives < 3


def test_lured_onto_a_crystal_it_gets_stuck(game):
    b = _begin(game, "leap", phase=2, at=8 * 16 + 30, crystals=(8,))
    _until(game, "leap")
    game.player.pos[0] = b.arena.left + 20
    _until(game, "dazed", "crouch", "recover")
    assert b.state == "dazed" and not b.crystals


def test_when_they_burst_it_is_spent(game):
    b = _begin(game, "burst", phase=3, crystals=(4, 9, 13))
    game.player.invulnerable = 10_000
    _until(game, "spent")
    assert not b.crystals and not b.waves
    game.player.invulnerable = 0
    game.player.pos[:] = [b.x - 4, b.floor - 15.0]
    _hold(game, 5)
    assert game.player.lives == 3  # no harm in touching it
    assert b.strike() and b.hp == 1


def test_a_blow_stills_floor_and_roof_and_each_phase_clears_the_hall(game):
    b = _start(game)
    game.player.invulnerable = 10_000
    hearts = len(game.cm.hearts)
    for hit in range(1, HITS):
        b.shaken, b.slow = False, 0
        for c in b.crystals[:]:
            b._shatter(c)
        _stand(b, 5)
        b.crystals.append(st.Crystal(10, b.arena, 50))
        b._enter("rest")
        assert b.strike()
        assert [c.column for c in b.crystals] == [5]  # the one still under the floor does not come
        _until(game, "roar", "hop", limit=HURT * 3)
        assert (b.state == "roar") == (hit % 2 == 0)
        assert bool(b.crystals) == (hit % 2 == 1)
        if b.state == "roar":
            _hold(game, ROAR + 30)
    assert b.hall.turning and len(game.cm.hearts) == hearts + 1


def test_freed_it_stays_and_the_way_is_open(game):
    b = _start(game)
    b.hp, b.shaken = 1, False
    b._enter("rest")
    _stand(b, 5, 12)
    game.talks = True
    assert b.strike() and game.boss_beaten and not b.crystals
    for _ in range(DEFEAT * 3 + THANKS + 60):
        game.step()
        if game.talk is not None:
            break
    assert game.talk is not None and game.talk.scene == "rock_warden_after"
    game.talk = None
    _hold(game, 20)
    assert b._look() == "rock_warden_free" and not b.way_out.shut


def test_no_crystal_outlives_a_respawn(game):
    b = _start(game)
    _stand(b, 5, 12)
    _hold(game, 3)
    cells = {cell for c in b.crystals for cell in c.cells}
    assert cells & game.tilemap.barriers.keys()
    game.load_level(LEVEL, respawn=True)
    assert not game.boss.crystals and not cells & game.tilemap.barriers.keys()


def test_same_inputs_play_the_same_fight():
    def run():
        g = _new_game()
        g.player.lives = 9
        _start(g)
        trace = []
        for t in range(1500):
            g.movement = [t % 90 > 60, t % 90 <= 60]
            if t % 45 == 0:
                g.player.jump()
            g.step()
            b = g.boss
            trace.append((b.state, round(b.x, 3), b.hp, b.move, tuple(c.column for c in b.crystals),
                          tuple(np.round(g.player.pos, 3))))  # fmt: skip
        return trace

    assert run() == run()


def test_drawing_it_changes_nothing():
    surface = pygame.Surface((480, 270))
    for phase in (1, 3):
        for attack in Stonebound.PHASES[phase - 1].moves:
            g = _new_game()
            b = _begin(g, attack, phase, crystals=(5, 12))
            g.player.invulnerable = 10_000
            offset = (b.arena.centerx - 240, b.arena.centery - 135)
            for _ in range(40):
                _hold(g, 6)
                before = (b.x, b.y, b.hp, b.state, b.t, b.spun, len(b.crystals), len(b.icicles))
                b.render_back(surface, offset)
                b.render_hall(surface, offset)
                b.render(surface, offset)
                b.render_over(surface, offset)
                b.lights()
                assert (b.x, b.y, b.hp, b.state, b.t, b.spun, len(b.crystals), len(b.icicles)) == before


def test_it_ends_the_second_chapter():
    from scripts import story
    from scripts.level_cache import list_levels, list_online_levels
    from scripts.localization import LocalizationService

    levels = list_levels()
    assert levels[levels.index(LEVEL) - 1] == 10 and LEVEL not in list_online_levels()
    for scene in ("rock_warden_before", "rock_warden_after"):
        for idx in range(len(story.SCENES[scene])):
            text = LocalizationService.get().translate(f"talk.{scene}.{idx + 1}")
            assert len(story.wrap(text, 8, story.BOX[0] - story.FACE - 40)) <= 2, text
