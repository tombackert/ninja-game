"""The Tidebound (scripts/guardians/tide.py, data/maps/46.json): the sea comes in, and runs out again."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import numpy as np  # noqa: E402
import pygame  # noqa: E402
import pytest  # noqa: E402

from game import Game  # noqa: E402
from scripts.boss import DEFEAT, HURT, INTRO, ROAR, THANKS  # noqa: E402
from scripts.guardians import Tidebound  # noqa: E402
from scripts.guardians import tide as td  # noqa: E402
from scripts.guardians.brain import observe  # noqa: E402
from scripts.training_env import _SilentAudio, _SilentReplay  # noqa: E402

LEVEL = 46
HITS = Tidebound.HITS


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
    b.PHASES = tuple(p.__class__(**{**p.__dict__, "rest": 9999}) for p in Tidebound.PHASES)
    b.x, b.y, b.anchor, b.shaken, b.slow, b.high, b.level = b.arena.left + x, float(b.floor), None, False, 0, False, 0.0
    b.waves.clear()
    b.bubbles.clear()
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


def _flood(g, b):
    """High water, and nobody hunts."""
    b.high, b.level = True, float(td.HIGH_TIDE)
    _hold(g, 60)


def test_the_net_sees_the_water_and_picks_what_it_may(game):
    b = _start(game)
    assert b.brain.policy is not None
    _flood(game, b)
    obs = observe(b)
    assert np.isfinite(obs).all() and obs[-3] == 1.0
    for phase in b.PHASES:
        mask = b.allowed(phase)
        assert mask[b.brain.choose(obs, mask)]


def test_the_tide_lifts_the_rafts_and_who_stands_on_them(game):
    b = _begin(game, "tide", at=td.RAFTS[0])
    p = game.player
    p.jump()
    _until(game, "under")
    assert b.level == td.HIGH_TIDE
    assert b.floor - p.rect().bottom == pytest.approx(td.HIGH_TIDE + td.AFLOAT, abs=3) and p.water is None
    assert game.tilemap.flood.top == b.floor - td.HIGH_TIDE
    game.load_level(LEVEL, respawn=True)
    assert len(game.hazards.platforms) == 3 and game.tilemap.flood is None  # the last try's are gone


def test_off_the_rafts_the_ninja_swims(game):
    b = _start(game)
    _put(b, 110)
    _flood(game, b)
    assert game.player.water is not None
    b.high = False
    _hold(game, 60)
    assert game.player.water is None and b.level == 0


def test_she_breaks_through_where_the_water_boils(game):
    for to, lives in ((110, 2), (30, 3)):
        b = _begin(game, "tide", at=110, x=160)
        _until(game, "under")
        _hold(game, td.PHASES[0].follow + 2)
        assert b.state == "under" and b.x == pytest.approx(b.arena.left + 110, abs=2)
        _put(b, to)
        _until(game, "rise")
        _hold(game, td.RISE - 8)
        assert game.player.lives == lives


def test_a_raft_goes_under_with_her_and_comes_up_again(game):
    b = _begin(game, "tide", at=td.RAFTS[1], x=200)
    game.player.invulnerable = 10_000
    game.player.jump()
    _until(game, "rise")
    raft = b.rafts[1]
    _hold(game, 40)
    assert raft.under and raft.rect.top > b.surface
    _put(b, 20)  # she follows, and the raft comes up
    _hold(game, td.DUNKED + 30)
    assert not raft.under and raft.rect.top < b.surface


def test_the_sea_runs_out_from_under_her(game):
    b = _begin(game, "tide", at=20)
    game.player.invulnerable = 10_000
    _until(game, "dive")
    assert not b.strike()  # not under water
    _until(game, "tipped")
    assert b.level <= 4 and b.strike() and b.hp == HITS - 1


def test_the_claw_shuts_far_ahead_and_a_dash_gets_under_it(game):
    b = _begin(game, "snap", at=200)
    _until(game, "recover")
    assert game.player.lives == 2
    b = _begin(game, "snap", at=200)
    p = game.player

    def act():
        if b.state == "reach" and b.t == td.PHASES[0].reach - 2:
            p.flip = False
            p.dash()

    _until(game, "hurt", act=act)
    assert p.lives == 3 and b.hp == HITS - 1  # under the claw and into her


def test_she_drops_on_her_mark_and_lies_on_her_back(game):
    b = _begin(game, "climb", at=150)
    _until(game, "roof")
    assert b.y == b.arena.top + td.ROOF and not b.strike()
    _until(game, "let_go")
    assert b.target == pytest.approx(game.player.rect().centerx, abs=30)
    _put(b, 250)
    _until(game, "tipped")
    assert game.player.lives == 3 and not b.waves
    _hold(game, td.SURGE + 2)
    assert [w.direction for w in b.waves] == [-1, 1]
    assert b.strike() and not b.waves


def test_a_bubble_hurts_and_a_dash_bursts_it(game):
    for dashing, lives in ((False, 2), (True, 3)):
        b = _start(game)
        b._enter("rest")
        p = game.player
        p.invulnerable, p.lives = 0, 3
        _put(b, 60)
        p.dashing = 60 if dashing else 0
        b.bubbles = [td.Bubble(p.rect().centerx, p.rect().centery, -1, 10)]
        b._touch(p)
        assert b.bubbles[0].burst and p.lives == lives


def test_the_anchor_falls_on_its_mark_and_she_comes_after_it(game):
    b = _begin(game, "cast", phase=2, at=90)
    _until(game, "cast")
    to = b.target
    assert to == pytest.approx(game.player.rect().centerx, abs=1)
    _put(b, 30)
    _until(game, "haul")
    assert game.player.lives == 3 and not b.strike()  # on the chain she is armored
    _until(game, "washed")
    assert b.anchor is None and abs(b.x - to) < 24 and b.strike()


def test_her_wave_is_too_high_to_jump_and_a_dash_goes_through(game):
    b = _begin(game, "ride", phase=3, at=120)
    _until(game, "washed")
    assert game.player.lives == 2
    b = _begin(game, "ride", phase=3, at=120)
    p = game.player

    def jump():
        if b.state == "ride" and b.x - p.rect().centerx < 50:
            p.jump()

    _until(game, "washed", act=jump)
    assert p.lives == 2
    b = _begin(game, "ride", phase=3, at=120)

    def dash():
        if b.state == "ride" and b.x - p.rect().centerx < td.SWELL_W + 12 and not p.dashing and b.log is None:
            p.flip = False
            p.dash()

    _until(game, "washed", act=dash)
    assert p.lives == 3 and b.hp == HITS - 4 and b.strike()


def test_a_blow_takes_the_sea_from_her(game):
    b = _start(game)
    game.player.invulnerable = 10_000
    hearts = len(game.cm.hearts)
    for hit in range(1, HITS):
        b.shaken, b.slow, b.high = False, 0, True
        b.bubbles = [td.Bubble(b.x - 60, b.floor - 40, -1, 40)]
        b._enter("rest")
        assert b.strike() and not b.high and all(u.burst for u in b.bubbles)
        _until(game, "roar", "hop", limit=HURT * 3)
        assert (b.state == "roar") == (hit % 2 == 0)
        if b.state == "roar":
            _hold(game, ROAR + 30)
    assert b.hall.turning and len(game.cm.hearts) == hearts + 1


def test_freed_she_stays_and_the_way_is_open(game):
    b = _start(game)
    b.hp, b.shaken, b.high, b.level = 1, False, True, 20.0
    b._enter("rest")
    game.talks = True
    assert b.strike() and game.boss_beaten
    for _ in range(DEFEAT * 3 + THANKS + 60):
        game.step()
        if game.talk is not None:
            break
    assert game.talk is not None and game.talk.scene == "tide_warden_after"
    game.talk = None
    _hold(game, 20)
    assert b._look() == "tide_warden_free" and not b.way_out.shut and b.level == 0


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
            trace.append((b.state, round(b.x, 3), b.hp, b.move, b.level, tuple(round(u.x, 3) for u in b.bubbles),
                          tuple(np.round(g.player.pos, 3))))  # fmt: skip
        return trace

    assert run() == run()


def test_drawing_her_changes_nothing():
    surface = pygame.Surface((480, 270))
    for phase in (1, 3):
        for attack in Tidebound.PHASES[phase - 1].moves:
            g = _new_game()
            b = _begin(g, attack, phase)
            g.player.invulnerable = 10_000
            offset = (b.arena.centerx - 240, b.arena.centery - 135)

            def now(b=b):
                return (b.x, b.y, b.hp, b.state, b.t, b.level, len(b.bubbles), b.anchor and b.anchor.x,
                        tuple(f.deck for f in b.rafts))  # fmt: skip

            for _ in range(60):
                _hold(g, 6)
                before = now()
                b.render_back(surface, offset)
                b.render_hall(surface, offset)
                b.render(surface, offset)
                b.render_over(surface, offset)
                b.lights()
                assert now() == before


def test_she_ends_the_fourth_chapter():
    from scripts import story
    from scripts.level_cache import list_levels, list_online_levels
    from scripts.localization import LocalizationService

    levels = list_levels()
    assert levels[levels.index(LEVEL) - 1] == 25 and LEVEL not in list_online_levels()
    for scene in ("tide_warden_before", "tide_warden_after"):
        for idx in range(len(story.SCENES[scene])):
            text = LocalizationService.get().translate(f"talk.{scene}.{idx + 1}")
            assert len(story.wrap(text, 8, story.BOX[0] - story.FACE - 40)) <= 2, text
