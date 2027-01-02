"""The Ember Keeper (scripts/guardians/ember.py, data/maps/45.json): the floor glows, then burns."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import numpy as np  # noqa: E402
import pygame  # noqa: E402
import pytest  # noqa: E402

from game import Game  # noqa: E402
from scripts.boss import DEFEAT, HURT, INTRO, ROAR, THANKS  # noqa: E402
from scripts.guardians import EmberKeeper  # noqa: E402
from scripts.guardians import ember as em  # noqa: E402
from scripts.guardians.brain import observe  # noqa: E402
from scripts.training_env import _SilentAudio, _SilentReplay  # noqa: E402

LEVEL = 45
HITS = EmberKeeper.HITS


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


def _begin(g, attack, phase=1, at=60.0, up=0):
    b = _start(g)
    b.hp = b.HITS - (phase - 1) * b.HITS_PER_PHASE
    b.brain = _First()
    b.PHASES = tuple(p.__class__(**{**p.__dict__, "rest": 9999}) for p in EmberKeeper.PHASES)
    b.x, b.y, b.maul, b.shaken, b.slow = float(b.arena.right - 17), float(b.floor), None, False, 0
    for things in (b.waves, b.heats, b.coals):
        things.clear()
    p = g.player
    p.invulnerable, p.lives = 0, 3
    _put(b, at, up)
    _hold(g, 1)
    b.move = b.MOVES.index(attack)
    b._attack(attack, p)
    return b


def _until(g, *states, limit=600, act=None):
    for _ in range(limit):
        if g.boss.state in states:
            return
        g.movement = [False, False]
        if act is not None:
            act()
        g.step()
    raise AssertionError(f"never {states}, still {g.boss.state}")


def test_the_net_sees_the_floor_and_picks_what_it_may(game):
    b = _start(game)
    assert b.brain.policy is not None
    b._heat(1, 50)
    _put(b, em.CHAINS[0], em.HANG)
    obs = observe(b)
    assert np.isfinite(obs).all() and obs[-3] == 1.0 and obs[-1] == pytest.approx(1 / em.PLATES)
    for phase in b.PHASES:
        mask = b.allowed(phase)
        assert mask[b.brain.choose(obs, mask)]


def test_the_plates_on_chains_carry_the_ninja(game):
    b = _begin(game, "forge", at=em.CHAINS[0])
    p = game.player
    p.jump()
    _hold(game, 80)
    assert b.floor - p.rect().bottom == em.HANG and p.collisions["down"]
    game.load_level(LEVEL, respawn=True)
    assert len(game.hazards.platforms) == 2  # those of the last try are gone


def test_what_glows_burns_and_the_next_plate_is_cool(game):
    for at, lives in ((96, 2), (160, 3)):
        b = _begin(game, "forge", at=96)
        _until(game, "recover")
        assert [h.index for h in b.heats] == [1, 3]
        _put(b, at)
        _hold(game, b.PHASES[0].warn - 4)
        assert game.player.lives == 3  # it only glows yet
        _hold(game, em.BURN)
        assert game.player.lives == lives


def test_the_next_blow_heats_the_others_and_leaves_time_to_change_over(game):
    b = _begin(game, "forge", phase=3, at=96)
    game.player.invulnerable = 10_000
    burning = []
    for _ in range(420):
        _hold(game, 1)
        burning.append({h.index for h in b.heats if h.burning})
    rows = [set(r) for r, before in zip(burning[1:], burning) if r != before]
    assert rows == [{1, 3}, set(), {0, 2, 4}, set()]
    gap = next(k for k, r in enumerate(burning[burning.index({1, 3}) :]) if r == {0, 2, 4})
    assert gap - (em.BURN - 6) >= 20  # frames in which nothing burns


def test_his_hammer_sticks_in_the_floor(game):
    b = _begin(game, "smash", at=150)
    _until(game, "leap")
    assert b.target == pytest.approx(game.player.rect().centerx, abs=1)
    _put(b, 250)
    _until(game, "stuck")
    assert game.player.lives == 3
    p = game.player
    _put(b, b.x - b.arena.left + 50)
    p.flip = True
    p.dash()
    _hold(game, 14)
    assert b.hp == HITS - 1 and p.lives == 3 and not b.waves


def test_the_hammer_comes_down_on_a_plate_on_chains_too(game):
    for up in (0, em.HANG):
        _begin(game, "smash", at=em.CHAINS[0], up=up)
        _until(game, "stuck")
        _hold(game, 4)
        assert game.player.lives == 2


def test_when_he_spins_up_or_through_him(game):
    _begin(game, "whirl", at=em.CHAINS[0], up=em.HANG)
    _until(game, "dizzy")
    assert game.player.lives == 3  # up there
    _begin(game, "whirl", at=100)
    _until(game, "dizzy")
    assert game.player.lives == 2
    b = _begin(game, "whirl", at=100)
    p = game.player

    def act():
        if b.state == "whirl" and b.x - p.rect().centerx < em.SWING + 10 and not p.dashing:
            p.flip = False
            p.dash()

    _until(game, "dizzy", act=act)
    assert p.lives == 3 and b.hp == HITS and b.log is not None


def test_coals_fall_on_their_marks_and_a_plate_catches_them(game):
    b = _begin(game, "coals", at=160)
    _hold(game, 30)
    marks = [c.to - b.arena.left for c in b.coals]
    assert marks == [160, 196, 124]
    _put(b, 178)
    _hold(game, 110)
    assert game.player.lives == 3  # between two of them
    b = _begin(game, "coals", at=em.CHAINS[0])
    _hold(game, 30)
    _put(b, 160)
    _hold(game, em.COAL_FLY + 3)
    assert {c.y for c in b.coals if c.landed >= 0 and abs(c.to - b.plates[0].rect.centerx) < 20} == {b.floor - em.HANG}


def test_the_hammer_flies_out_low_and_back_high(game):
    b = _begin(game, "toss", phase=2, at=140)
    p = game.player

    def act():
        if b.maul is not None and not b.maul.back and b.maul.x - p.rect().centerx < 40:
            p.jump()

    _until(game, "catch", act=act)
    assert p.lives == 3  # over it, and it comes back over the ninja
    _begin(game, "toss", phase=2, at=140)
    _until(game, "catch")
    assert p.lives == 2
    b = _begin(game, "toss", phase=2, at=40)
    _until(game, "empty")
    assert b.strike() and b.maul is None


def test_when_all_of_the_floor_burns_the_chains_are_safe(game):
    for up, lives in ((em.HANG, 3), (0, 2)):
        b = _begin(game, "blaze", phase=3, at=em.CHAINS[1], up=up)
        assert not b.strike()  # he is armored while he blows up the fire
        _until(game, "spent")
        assert game.player.lives == lives
    assert not b.heats and b.strike()


def test_who_stays_on_a_chain_is_warmed(game):
    b = _start(game)
    b.PHASES = tuple(p.__class__(**{**p.__dict__, "rest": 9999}) for p in EmberKeeper.PHASES)
    b._enter("rest")
    _put(b, em.CHAINS[0], em.HANG)
    game.player.lives = 3
    _hold(game, em.SEARS - 5)
    assert game.player.lives == 3 and b.warmth[0] > em.WARMS
    _hold(game, 10)
    assert game.player.lives == 2
    _put(b, 160)
    _hold(game, em.SEARS // em.COOL + 2)
    assert b.warmth == [0, 0]


def test_a_blow_puts_the_fire_out(game):
    b = _start(game)
    game.player.invulnerable = 10_000
    hearts = len(game.cm.hearts)
    for hit in range(1, HITS):
        b.shaken, b.slow = False, 0
        b._heat(2, 50)
        b._enter("rest")
        assert b.strike() and not b.heats
        _until(game, "roar", "hop", limit=HURT * 3)
        assert (b.state == "roar") == (hit % 2 == 0)
        if b.state == "roar":
            _hold(game, ROAR + 30)
    assert b.hall.turning and len(game.cm.hearts) == hearts + 1


def test_freed_he_stays_and_the_way_is_open(game):
    b = _start(game)
    b.hp, b.shaken = 1, False
    b._enter("rest")
    game.talks = True
    assert b.strike() and game.boss_beaten
    for _ in range(DEFEAT * 3 + THANKS + 60):
        game.step()
        if game.talk is not None:
            break
    assert game.talk is not None and game.talk.scene == "fire_warden_after"
    game.talk = None
    _hold(game, 20)
    assert b._look() == "fire_warden_free" and not b.way_out.shut
    _put(b, em.CHAINS[0], em.HANG)
    _hold(game, em.SEARS + 5)
    assert b.warmth == [0, 0]  # nothing burns any more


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
            trace.append((b.state, round(b.x, 3), b.hp, b.move, tuple(h.index for h in b.heats),
                          tuple(np.round(g.player.pos, 3))))  # fmt: skip
        return trace

    assert run() == run()


def test_drawing_him_changes_nothing():
    surface = pygame.Surface((480, 270))
    for phase in (1, 3):
        for attack in EmberKeeper.PHASES[phase - 1].moves:
            g = _new_game()
            b = _begin(g, attack, phase)
            g.player.invulnerable = 10_000
            offset = (b.arena.centerx - 240, b.arena.centery - 135)
            for _ in range(40):
                _hold(g, 6)

                def now():
                    return (
                        b.x,
                        b.y,
                        b.hp,
                        b.state,
                        b.t,
                        len(b.heats),
                        len(b.coals),
                        tuple(b.warmth),
                        b.maul and b.maul.x,
                    )

                before = now()
                b.render_back(surface, offset)
                b.render_hall(surface, offset)
                b.render(surface, offset)
                b.render_over(surface, offset)
                b.lights()
                assert now() == before


def test_he_ends_the_third_chapter():
    from scripts import story
    from scripts.level_cache import list_levels, list_online_levels
    from scripts.localization import LocalizationService

    levels = list_levels()
    assert levels[levels.index(LEVEL) - 1] == 20 and LEVEL not in list_online_levels()
    for scene in ("fire_warden_before", "fire_warden_after"):
        for idx in range(len(story.SCENES[scene])):
            text = LocalizationService.get().translate(f"talk.{scene}.{idx + 1}")
            assert len(story.wrap(text, 8, story.BOX[0] - story.FACE - 40)) <= 2, text
