"""The Stone King (scripts/guardians/king.py, data/maps/47.json): his arm is the way up to his crown."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import numpy as np  # noqa: E402
import pygame  # noqa: E402
import pytest  # noqa: E402

from game import Game  # noqa: E402
from scripts.boss import DEFEAT, HURT, INTRO, ROAR, THANKS  # noqa: E402
from scripts.guardians import StoneKing  # noqa: E402
from scripts.guardians import king as kg  # noqa: E402
from scripts.guardians.brain import observe  # noqa: E402
from scripts.training_env import _SilentAudio, _SilentReplay  # noqa: E402

LEVEL = 47
HITS = StoneKing.HITS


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


def _begin(g, attack, phase=1, at=60.0):
    b = _start(g)
    b.hp = b.HITS - (phase - 1) * b.HITS_PER_PHASE
    b.brain = _First()
    b.PHASES = tuple(p.__class__(**{**p.__dict__, "rest": 9999}) for p in StoneKing.PHASES)
    b.shaken, b.slow, b.crown, b.flow = False, 0, None, 0.0
    b._let_loose()
    b.waves.clear()
    b._enter("rest")
    p = g.player
    p.invulnerable, p.lives = 0, 3
    _put(b, at)
    _hold(g, 40)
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


def _stuck(g, b, at=100.0):
    """A fist in the floor at `at`, the ninja under it but unhurt."""
    _put(b, at)
    b.game.player.invulnerable = 10_000
    b._attack("slam", g.player)
    _until(g, "stuck")
    _hold(g, 3)
    g.player.invulnerable = 0


def test_the_net_sees_the_fight_and_picks_what_it_may(game):
    b = _start(game)
    assert b.brain.policy is not None
    obs = observe(b)
    assert np.isfinite(obs).all()
    for phase in b.PHASES:
        mask = b.allowed(phase)
        assert mask[b.brain.choose(obs, mask)]


def test_every_second_attack_opens_the_way_up(game):
    b = _start(game)
    for phase in b.PHASES:
        b.since_opener = 1
        b.history.extend([b.MOVES.index("slam"), b.MOVES.index("sweep"), b.MOVES.index("crown")])
        assert {b.MOVES[k] for k in np.flatnonzero(b.allowed(phase))} <= b.OPENERS


def test_a_fist_stops_before_it_falls_and_who_steps_aside_is_safe(game):
    b = _begin(game, "slam", at=90)
    _hold(game, kg.PHASES[0].follow - kg.LOCK + 2)
    assert b.hand.side == -1 and b.hand.x == pytest.approx(b.arena.left + 90, abs=3)
    at = b.hand.x
    _put(b, 130)
    _until(game, "stuck")
    assert b.hand.x == pytest.approx(at, abs=2) and game.player.lives == 3
    _begin(game, "slam", at=90)
    _until(game, "stuck")
    _hold(game, 2)
    assert game.player.lives == 2


def test_his_head_is_out_of_reach_until_a_hand_is_stuck(game):
    b = _start(game)
    b._enter("rest")
    assert b.rect().bottom < b.floor - 90 and not b.strike()
    _stuck(game, b)
    _hold(game, 30)
    assert b.open == 1.0 and b.strike() and b.hp == HITS - 1
    assert b.held is None and all(s.y0 > b.floor for s in b.steps)


def test_the_arm_is_a_stairway_to_the_crown(game):
    b = _start(game)
    b._enter("rest")
    p = game.player
    for at in (30, 100, 220, 290):
        b.hp, b.shaken, b.slow = HITS, False, 0
        _stuck(game, b, at)
        _hold(game, 3)
        tops = [(s.rect.centerx, b.floor - s.rect.top) for s in b.steps]
        assert tops[0][1] < 42 and tops[-1][1] == kg.SHOULDER_UP  # the first from the floor, the last is his shoulder
        for (x0, y0), (x1, y1) in zip(tops, tops[1:]):
            assert 0 < y1 - y0 < 30 and abs(x1 - x0) < 46
        for x, up in tops:
            p.pos[:] = [x - 4, b.floor - 15.0 - up - 3]
            p.velocity[:] = [0.0, 0.0]
            _hold(game, 16)
            assert b.floor - p.rect().bottom == up
        p.flip = p.rect().centerx > b.x
        p.dash()
        _until(game, "hurt", limit=12)
        _until(game, "rest")


def test_nobody_is_trapped_when_he_gets_his_hand_out(game):
    b = _start(game)
    b._enter("rest")
    _stuck(game, b)
    step = b.steps[1]
    _hold(game, 2)
    game.player.pos[:] = [step.rect.centerx - 4, step.rect.top - 15.0]
    _until(game, "rest")
    _hold(game, 30)
    assert game.player.rect().bottom == b.floor and game.player.lives == 3 and b.hp == HITS


def test_a_hand_wipes_the_floor_and_a_jump_clears_it(game):
    b = _begin(game, "sweep", at=100)
    assert b.hand.side == 1  # from the far side
    _until(game, "recover")
    assert game.player.lives == 2
    b = _begin(game, "sweep", at=100)
    p = game.player

    def jump():
        if b.state == "wipe" and 0 < b.hand.x - p.rect().centerx < 56 and p.collisions["down"]:
            p.jump()

    _until(game, "recover", act=jump)
    assert p.lives == 3


def test_the_crown_rolls_low_and_comes_back_high(game):
    b = _begin(game, "crown", phase=2, at=100)
    _until(game, "bare")
    assert b.crown is not None and b.crown.side == 1  # away from the ninja first
    p = game.player

    def jump():
        c = b.crown
        if c is not None and c.rolling and 0 < (c.x - p.rect().centerx) < 50 and p.collisions["down"]:
            p.jump()

    _until(game, "recover", act=jump)
    assert p.lives == 3 and b.crown is None  # under the second crossing a ninja can stand
    b = _begin(game, "crown", phase=2, at=100)
    _until(game, "recover")
    assert p.lives == 2


def test_the_floor_runs_into_his_hand(game):
    b = _begin(game, "sand", at=100)
    _until(game, "flowing")
    assert b.hand.side == 1
    x = game.player.pos[0]
    _hold(game, 60)
    assert game.player.pos[0] - x > 10
    _put(b, 268)
    _until(game, "stuck")
    assert game.player.lives < 3 and b.flow == 0 and not b.waves
    b = _begin(game, "sand", at=100)
    p = game.player
    for _ in range(600):  # who runs and jumps the dunes gets away
        if b.state == "stuck":
            break
        near = any(0 < p.rect().centerx * w.direction - w.x * w.direction < 26 for w in b.waves)
        if near and p.collisions["down"]:
            p.jump()
        game.movement = [p.pos[0] > b.arena.left + 60, False]
        game.step()
    assert b.state == "stuck" and p.lives == 3


def test_two_hands_meet_where_the_ninja_stood(game):
    b = _begin(game, "clap", phase=2, at=150)
    _until(game, "closing")
    assert b.meet == pytest.approx(game.player.rect().centerx, abs=1)
    _until(game, "recover")
    assert game.player.lives == 2
    b = _begin(game, "clap", phase=2, at=150)
    p = game.player

    def jump():
        if b.state == "closing" and b.t == kg.PHASES[1].clap - 18:
            p.jump()

    _until(game, "recover", act=jump)
    assert p.lives == 3


def test_the_last_fist_of_the_storm_is_stuck(game):
    b = _begin(game, "storm", phase=3, at=60)
    p = game.player
    p.invulnerable = 10_000
    sides = []
    for _ in range(900):
        if b.state == "stuck":
            break
        high = [hand.y < b.floor for hand in b.hands]
        game.step()
        sides += [hand.side for hand, was in zip(b.hands, high) if was and hand.y == b.floor]
    assert sides == [-1, 1, -1] and len(sides) == kg.PHASES[2].blows and b.held is b.hand
    assert b.strike()


@pytest.mark.parametrize("attack, phase", [(a, p) for p in (1, 2, 3) for a in StoneKing.PHASES[p - 1].moves])
def test_no_place_is_safe_by_itself(attack, phase):
    """Nowhere in the hall, on the floor, can a ninja stand still and never be hit by anything."""
    safe = {16, 60, 110, 160, 210, 260, 304}
    g = _new_game()
    for at in sorted(safe):
        _begin(g, attack, phase, at)
        _until(g, "recover", "stuck", "hurt", limit=1200)
        _hold(g, 3)
        if g.player.lives < 3:
            safe.discard(at)
    assert len(safe) <= 2, safe


def test_a_blow_sends_his_hands_home(game):
    b = _start(game)
    hearts = len(game.cm.hearts)
    for hit in range(1, HITS):
        b.shaken, b.slow = False, 0
        b._enter("rest")
        _stuck(game, b)
        game.player.invulnerable = 10_000
        assert b.strike()
        _until(game, "roar", "hop", limit=HURT * 3)
        assert (b.state == "roar") == (hit % 2 == 0)
        _until(game, "rest", limit=ROAR + 90)
        assert all(abs(h.x - h.home[0]) < 4 and h.pose == "grip" for h in b.hands)
    assert b.hall.turning and len(game.cm.hearts) == hearts + 1


def test_freed_he_stays_and_the_way_is_open(game):
    b = _start(game)
    b._enter("rest")
    b.hp = 1
    _stuck(game, b)
    game.talks = True
    assert b.strike() and game.boss_beaten
    for _ in range(DEFEAT * 3 + THANKS + 60):
        game.step()
        if game.talk is not None:
            break
    assert game.talk is not None and game.talk.scene == "king_warden_after"
    game.talk = None
    _hold(game, 20)
    assert b._look() == "king_warden_free" and not b.way_out.shut


def test_after_a_respawn_only_the_new_arm_is_there(game):
    b = _start(game)
    b._enter("rest")
    _stuck(game, b)
    game.load_level(LEVEL, respawn=True)
    assert game.boss is not b and game.hazards.platforms == game.boss.steps
    assert all(s.rect.top > b.floor for s in game.boss.steps)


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
            trace.append((b.state, round(b.x, 3), b.hp, b.move, tuple(round(h.x, 3) for h in b.hands),
                          tuple(np.round(g.player.pos, 3))))  # fmt: skip
        return trace

    assert run() == run()


def test_drawing_him_changes_nothing():
    surface = pygame.Surface((480, 270))
    for phase in (1, 3):
        for attack in StoneKing.PHASES[phase - 1].moves:
            g = _new_game()
            b = _begin(g, attack, phase)
            g.player.invulnerable = 10_000
            offset = (b.arena.centerx - 240, b.arena.centery - 135)

            def now(b=b):
                return (b.x, b.y, b.hp, b.state, b.t, b.flow, len(b.waves), b.crown and b.crown.x,
                        tuple((h.x, h.y) for h in b.hands))  # fmt: skip

            for _ in range(60):
                _hold(g, 6)
                before = now()
                b.render_back(surface, offset)
                b.render_hall(surface, offset)
                b.render(surface, offset)
                b.render_over(surface, offset)
                b.lights()
                assert now() == before


def test_he_ends_the_fifth_chapter():
    from scripts import story
    from scripts.level_cache import list_levels, list_online_levels
    from scripts.localization import LocalizationService

    levels = list_levels()
    assert levels[levels.index(LEVEL) - 1] == 30 and LEVEL not in list_online_levels()
    for scene in ("king_warden_before", "king_warden_after"):
        for idx in range(len(story.SCENES[scene])):
            text = LocalizationService.get().translate(f"talk.{scene}.{idx + 1}")
            assert len(story.wrap(text, 8, story.BOX[0] - story.FACE - 40)) <= 2, text
