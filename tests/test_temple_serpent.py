"""The temple serpent (scripts/guardians/serpent.py, data/maps/serpent.json): her mouth bites, her back carries."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import math  # noqa: E402

import numpy as np  # noqa: E402
import pygame  # noqa: E402
import pytest  # noqa: E402

from game import Game  # noqa: E402
from scripts.boss import DEFEAT, HURT, INTRO, ROAR, THANKS  # noqa: E402
from scripts.guardians import TempleSerpent  # noqa: E402
from scripts.guardians import serpent as sp  # noqa: E402
from scripts.guardians.brain import observe  # noqa: E402
from scripts.training_env import _SilentAudio, _SilentReplay  # noqa: E402

LEVEL = "serpent"
HITS = TempleSerpent.HITS


class _First:
    """A brain that takes the first attack it may."""

    def choose(self, obs, mask):
        return int(np.flatnonzero(mask)[0])


def _new_game():
    pygame.init()
    g = Game(fullscreen=False, audio=_SilentAudio(), replay=_SilentReplay(), level=0)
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
    b.PHASES = tuple(p.__class__(**{**p.__dict__, "rest": 9999}) for p in TempleSerpent.PHASES)
    b.shaken = False
    b.waves.clear()
    b.drops.clear()
    b.pools.clear()
    p = g.player
    p.invulnerable, p.lives = 0, 3
    b._enter("rest")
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


def test_the_net_picks_what_it_may(game):
    b = _start(game)
    assert b.brain.policy is not None and np.isfinite(observe(b)).all()
    for phase in b.PHASES:
        mask = b.allowed(phase)
        assert mask[b.brain.choose(observe(b), mask)]


def test_a_way_is_smooth_and_knows_her_back():
    way = sp.Way(sp.curve([(0, 100), (50, 100), (100, 60)]), 1)
    steps = np.hypot(*np.diff(way.line, axis=0).T)
    assert steps == pytest.approx(np.ones(len(steps)), abs=0.03)
    x, y = way.at(20)
    bx, by = way.back(20)
    assert by < y - 10 and bx == pytest.approx(x, abs=2)
    left = sp.Way(sp.curve([(100, 100), (50, 100), (0, 100)]), -1)
    assert left.back(50)[1] == pytest.approx(100 - sp.GIRTH, abs=0.5)  # up, whichever way she goes


def test_who_stands_still_is_bitten_and_who_walks_on_is_not(game):
    for walks in (False, True):
        b = _begin(game, "bite", at=150)
        for _ in range(300):
            if b.state in ("stuck", "hop"):
                break
            locked = b.state == "lunge" or (b.state == "aim" and b.t > sp.PHASES[0].aim - sp.LOCK)
            game.movement = [False, walks and locked]
            game.step()
        _hold(game, 3)
        assert game.player.lives == (3 if walks else 2)
    assert b.state == "stuck" and b.strike() and b.hp == HITS - 1  # her fangs are in the floor


def test_up_in_the_wall_nothing_reaches_her(game):
    b = _begin(game, "venom")
    for state in ("rest", "spit", "recover"):
        b.state = state
        assert not b.strike()
    assert b.rect().bottom < b.floor - 70


def test_later_she_bites_twice_from_both_sides(game):
    b = _begin(game, "bite", phase=3, at=160)
    game.player.invulnerable = 10_000
    homes = []

    def act():
        if b.state == "lunge" and b.t == 1:
            homes.append(b.home)

    _until(game, "stuck", act=act)
    assert homes in ([0, 1], [1, 0])


def test_her_head_is_jumped_and_her_back_carries(game):
    b = _begin(game, "glide", at=120)
    p = game.player
    stood = []

    def act():
        if b.state == "glide":
            if 0 < (p.rect().centerx - b.x) * b.way.side < 54 and p.collisions["down"] and not stood:
                p.jump()
            if p.collisions["down"] and p.rect().bottom < b.floor - 18:
                stood.append(p.rect().centerx)

    _until(game, "glide")
    start = b.way.side
    _until(game, "recover", act=act)
    assert p.lives == 3 and len(stood) > 20
    assert (stood[-1] - stood[0]) * start > 10  # and she takes the ninja along
    assert p.rect().bottom <= b.floor and b.back.iy >= b.floor


def test_who_waits_for_her_head_is_hurt(game):
    _begin(game, "glide", at=120)
    _until(game, "recover")
    assert game.player.lives == 2


def test_between_two_leaps_nothing_is_hit(game):
    for at, lives in ((120, 3), (80, 2)):
        b = _begin(game, "glide", phase=2, at=at)
        game.player.invulnerable = 10_000
        b.step = 0  # touches at 80, 160 and 240
        _until(game, "lurk", limit=5)
        _until(game, "glide")
        _until(game, "lurk")
        game.player.invulnerable = 0
        _put(b, at)
        _until(game, "recover")
        assert game.player.lives == lives, at


def test_waves_run_through_her_tail(game):
    for jumps, lives in ((False, 2), (True, 3)):
        b = _begin(game, "tail", at=160)
        p = game.player

        def act(jumps=jumps, b=b, p=p):
            if jumps and any(0 < (p.rect().centerx - w.x) * w.direction < 44 for w in b.waves):
                p.jump()

        _until(game, "coilup", act=act)
        assert p.lives == lives


def test_a_wave_leaves_time_to_land_and_jump_again():
    assert sp.LASH_EVERY > 62 + 20


def test_drops_fall_where_the_ninja_was_and_leave_a_pool(game):
    b = _begin(game, "venom", at=100)
    for _ in range(200):
        _hold(game, 1)
        if b.drops:
            break
    assert b.drops[0].to == pytest.approx(game.player.rect().centerx, abs=1)
    _put(b, 160)
    _hold(game, sp.FLIGHT + 6)
    assert len(b.pools) == 1 and game.player.lives == 3
    _put(b, 100)
    _hold(game, 2)
    assert game.player.lives == 2
    _put(b, 290)
    _until(game, "rest")
    game.player.invulnerable = 10_000
    _hold(game, sp.POOL + sp.FLIGHT)
    assert not b.pools and not b.drops


def test_over_the_venom_her_back_is_the_way_to_her_brow(game):
    b = _begin(game, "flood", phase=2, at=60)
    p = game.player
    _until(game, "bridge")
    _hold(game, sp.RISE + 2)
    assert p.lives == 2  # on the floor
    b = _begin(game, "flood", phase=2, at=60)
    _until(game, "bridge")
    side = b.way.side
    at = b.way.back(len(b.way) * 0.3)
    p.pos[:] = [at[0], at[1] - 17]
    p.velocity[:] = [0.0, 0.0]
    for _ in range(400):
        if b.state != "bridge":
            break
        if any(d.along is not None and 0 < (d.x - p.rect().centerx) * side < 36 for d in b.drops):
            p.jump()
        gap = (b.x - p.rect().centerx) * side
        if gap < 46 and not p.dashing:
            p.flip = side < 0
            p.dash()
        game.movement = [side < 0, side > 0]
        game.step()
    assert b.state == "hurt" and p.lives == 3 and b.hp == HITS - sp.TempleSerpent.HITS_PER_PHASE - 1
    _put(b, 160)
    _hold(game, 30)
    assert p.lives == 3 and b.sea == 0  # at once the floor is free again


def test_only_a_dash_leads_out_of_her_coil(game):
    for how, lives in (("wait", 2), ("walk", 2), ("dash", 3)):
        b = _begin(game, "coil", phase=3, at=160)
        p = game.player
        _until(game, "squeeze")
        assert id(p) in b.held
        for _ in range(200):
            if b.state != "squeeze":
                break
            game.movement = [False, how == "walk"]
            if how == "dash" and b.t == 30:
                p.flip = False
                p.dash()
            game.step()
        assert p.lives == lives and b.state == "knot", how
        assert b.strike()  # she has tied a knot


def test_the_coil_leaves_time_for_the_next_dash():
    assert sp.PHASES[2].squeeze > 60 + 20


def test_a_blow_ends_the_attack(game):
    b = _start(game)
    game.player.invulnerable = 10_000
    hearts = len(game.cm.hearts)
    for hit in range(1, HITS):
        b.shaken, b.slow = False, 0
        b._go(b._strike_way(0, b.arena.left + 140.0))
        b.s = len(b.way) - 1.0
        b.target = b.arena.left + 140.0
        b._enter("stuck")
        b.pools.append([b.arena.left + 200, 10])
        assert b.strike() and not b.pools
        _until(game, "roar", "hop", limit=HURT * 3)
        assert (b.state == "roar") == (hit % 2 == 0)
        if b.state == "roar":
            _hold(game, ROAR + 30)
    assert b.hall.turning and len(game.cm.hearts) == hearts + 1


def test_freed_she_sleeps_with_her_head_on_the_floor(game):
    b = _start(game)
    b._go(b._strike_way(0, b.arena.left + 140.0))
    b.s = len(b.way) - 1.0
    b.hp, b.shaken = 1, False
    b._enter("stuck")
    game.talks = True
    assert b.strike() and game.boss_beaten
    for _ in range(DEFEAT * 3 + THANKS + 60):
        game.step()
        if game.talk is not None:
            break
    assert game.talk is not None and game.talk.scene == "serpent_warden_after"
    game.talk = None
    _hold(game, 20)
    assert b._look() == "serpent_warden_free" and not b.way_out.shut
    assert b.way.at(b.s)[1] > b.floor - 20 and not list(b.threats())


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
            trace.append((b.state, round(b.x, 3), b.hp, b.move, round(b.s, 3), len(b.drops), len(b.pools),
                          tuple(np.round(g.player.pos, 3))))  # fmt: skip
        return trace

    assert run() == run()


def test_drawing_her_changes_nothing():
    surface = pygame.Surface((480, 270))
    for phase in (1, 3):
        for attack in TempleSerpent.PHASES[phase - 1].moves:
            g = _new_game()
            b = _begin(g, attack, phase)
            g.player.invulnerable = 10_000
            offset = (b.arena.centerx - 240, b.arena.centery - 135)

            def now(b=b):
                return (b.x, b.y, b.hp, b.state, b.t, b.s, len(b.drops), len(b.pools), b.sea, b.ring[1], b.hall.red,
                        b.back.rect.topleft)  # fmt: skip

            for _ in range(60):
                _hold(g, 6)
                before = now()
                b.render_back(surface, offset)
                b.render_hall(surface, offset)
                b.render(surface, offset)
                b.render_over(surface, offset)
                b.lights()
                assert now() == before


def test_every_slice_of_her_has_its_picture(game):
    images = game.assets["boss/serpent_body"]
    assert len(images) == 2 * sp.SKINS
    for img in images:
        assert img.get_size() == (sp.SLICE * sp.ANGLES, sp.SLICE)
    b = _begin(game, "glide", phase=1)
    game.player.invulnerable = 10_000
    _until(game, "glide")
    _hold(game, 60)
    parts = list(b.slices())
    assert len(parts) > 20 and all(0 <= b.girth(behind)[1] < sp.SKINS for behind, *_ in parts)
    gaps = [math.hypot(a[1] - c[1], a[2] - c[2]) for a, c in zip(parts, parts[1:])]
    assert max(gaps) < 9


def test_her_level_is_a_draft_and_her_words_fit():
    from scripts import story
    from scripts.level_cache import list_levels
    from scripts.localization import LocalizationService

    assert LEVEL not in list_levels()
    for scene in ("serpent_warden_before", "serpent_warden_after"):
        for idx in range(len(story.SCENES[scene])):
            text = LocalizationService.get().translate(f"talk.{scene}.{idx + 1}")
            assert len(story.wrap(text, 8, story.BOX[0] - story.FACE - 40)) <= 2, text
