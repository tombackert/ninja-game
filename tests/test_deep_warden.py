"""The Red Shadow (scripts/guardians, data/maps/43.json), a guardian whose next attack a net picks."""

import os
import sys

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import numpy as np  # noqa: E402
import pygame  # noqa: E402
import pytest  # noqa: E402

from game import Game  # noqa: E402
from scripts.boss import COINS, DEFEAT, HURT, INTRO, ROAR, THANKS  # noqa: E402
from scripts.guardians import GUARDIANS  # noqa: E402
from scripts.guardians import shadow as sh  # noqa: E402
from scripts.guardians.base import LONGEST, OPEN_EVERY  # noqa: E402
from scripts.guardians.brain import MODELS, Brain, Memory, observe  # noqa: E402
from scripts.training_env import _SilentAudio, _SilentReplay  # noqa: E402

LEVEL = 43
HITS = sh.RedShadow.HITS


class _Sounds(_SilentAudio):
    def __init__(self):
        self.played = []

    def play(self, name, *args, **kwargs):
        self.played.append(name)


class _Picks:
    """A brain that takes what the test wants."""

    def __init__(self, *moves):
        self.moves = [sh.RedShadow.MOVES.index(m) for m in moves]

    def choose(self, obs, mask):
        return self.moves.pop(0) if self.moves else int(np.flatnonzero(mask)[0])


def _new_game():
    pygame.init()
    g = Game(fullscreen=False, audio=_Sounds(), replay=_SilentReplay(), level=LEVEL)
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


def _begin(g, attack, phase=1, at=60.0):
    """The ninja stands `at` px into the hall, and he starts `attack`."""
    b = _start(g)
    b.hp = b.HITS - (phase - 1) * b.HITS_PER_PHASE
    b.brain = _Picks()
    b.x, b.y, b.waves, b.shaken, b.slow = float(b.arena.right - 30), float(b.floor), [], False, 0
    g.projectiles.clear()
    p = g.player
    p.pos[:] = [b.arena.left + at, b.floor - 15.0]
    p.velocity[:] = [0.0, 0.0]
    p.dashing = p.invulnerable = 0
    p.lives = 3
    b.move = b.MOVES.index(attack)
    b._attack(attack, p)
    return b


def _until(g, *states, limit=400, act=None):
    for _ in range(limit):
        if g.boss.state in states:
            return
        g.movement = [False, False]
        if act is not None:
            act()
        g.step()
    raise AssertionError(f"never {states}, still {g.boss.state}")


def test_a_net_in_numpy_picks_his_attacks(game):
    b = game.boss
    assert isinstance(b, GUARDIANS["deep_warden"]) and "torch" not in sys.modules
    assert os.path.exists(os.path.join(MODELS, "boss_deep_warden.npz"))
    assert b.brain.policy is not None
    _start(game)
    obs = observe(b)
    assert np.isfinite(obs).all()
    for phase in b.PHASES:
        mask = b.allowed(phase)
        assert mask[b.brain.choose(obs, mask)]


def test_whatever_the_net_wants_he_stays_a_good_opponent(game):
    """Many different attacks, and an opening again and again."""
    b = game.boss
    rng = np.random.default_rng(1)
    for phase in b.PHASES:
        b.history.extend([-1, -1, -1])
        b.since[:] = 0
        b.since_opener = 0
        names = []
        for _ in range(400):
            mask = b.allowed(phase)
            assert mask.any()
            likes = [n for n in np.flatnonzero(mask) if b.MOVES[n] in ("stars", "drop")]
            b.move = int(rng.choice(likes or np.flatnonzero(mask)))  # a net that loves two of them
            name = b.MOVES[b.move]
            b.history.append(b.move)
            b.since += 1
            b.since[b.move] = 0
            b.since_opener = 0 if name in b.OPENERS else b.since_opener + 1
            names.append(name)
        assert all(names[i] not in names[max(0, i - 2) : i] for i in range(len(names)))
        gaps = np.diff([i for i, name in enumerate(names) if name in b.OPENERS])
        assert gaps.max() <= OPEN_EVERY
        for move in phase.moves:
            assert np.diff([i for i, name in enumerate(names) if name == move]).max() <= LONGEST + len(phase.moves)


def test_he_remembers_what_hit_the_ninja_until_the_run_ends(game):
    b = _begin(game, "iai_low")
    _until(game, "sheathe")
    low = b.MOVES.index("iai_low")
    assert b.memory.hits[low] == 1 and game.player.lives == 2
    game.load_level(LEVEL, respawn=True)
    assert game.boss.memory is b.memory  # he knows this ninja
    game.load_level(LEVEL)
    assert game.boss.memory is not b.memory and not any(game.boss.memory.hits)


def test_same_inputs_play_the_same_fight():
    def run():
        g = _new_game()
        g.player.lives = 9
        _start(g)
        trace = []
        for t in range(900):
            g.movement = [t % 90 > 60, t % 90 <= 60]
            if t % 45 == 0:
                g.player.jump()
            g.step()
            b = g.boss
            trace.append((b.state, round(b.x, 3), round(b.y, 3), b.hp, b.move, tuple(np.round(g.player.pos, 3))))
        return trace

    assert run() == run()


@pytest.mark.parametrize("attack, jumps, safe", [("iai_low", True, True), ("iai_low", False, False),
                                                 ("iai_high", False, True), ("iai_high", True, False)])  # fmt: skip
def test_a_low_cut_is_jumped_and_a_high_one_passes_over(game, attack, jumps, safe):
    b = _begin(game, attack)

    def act():
        if jumps and b.state == "draw" and b.t == b.PHASES[0].draw - 20:
            game.player.jump()

    _until(game, "sheathe", act=act)
    assert (game.player.lives == 3) is safe


def test_after_his_last_cut_he_stands_with_his_back_to_the_ninja(game):
    b = _begin(game, "iai_high")
    _until(game, "sheathe")
    p = game.player
    assert b.x < b.arena.centerx  # at the other wall
    p.pos[:] = [b.x + 36, b.floor - 15.0]
    p.flip = True
    p.dash()
    _hold(game, 12)
    assert b.hp == HITS - 1 and p.lives == 3


def test_who_dashes_through_his_rush_leaves_him_a_log(game):
    b = _begin(game, "rush", at=150)
    p = game.player

    def act():
        if b.state in ("rush", "slash") and b.x - p.rect().centerx < 44 and not p.dashing:
            p.flip = False
            p.dash()

    _until(game, "stumble", act=act)
    assert b.log is not None and p.lives == 3 and b.hp == HITS


def test_who_waits_for_his_rush_is_cut(game):
    _begin(game, "rush", at=150)
    _until(game, "breath")
    assert game.player.lives < 3


def test_his_shadow_stands_still_before_he_comes_down(game):
    b = _begin(game, "drop", at=150)
    p = game.player
    _until(game, "vanish")
    assert not b.strike()  # nobody is there
    spots = []

    def act():
        game.movement = [False, True]
        spots.append((b.t, b.x))

    _until(game, "plunge", act=act)
    still = [x for t, x in spots if t >= b.PHASES[0].stalk - sh.LOCK + 1]
    assert len(still) >= sh.LOCK - 2 and len(set(still)) == 1
    p.pos[0] = b.x + 50
    _until(game, "stuck")
    assert p.lives == 3 and b.y == b.floor


def test_the_floor_breaks_a_moment_after_the_last_drop(game):
    b = _begin(game, "drop", phase=2)
    b.again = 0
    game.player.invulnerable = 10_000
    _until(game, "stuck")
    assert not b.waves
    _hold(game, sh.WAVE_AT + 2)
    assert len(b.waves) == 2
    b.shaken = False
    assert b.strike() and not b.waves  # a blow stills it


def test_stars_come_as_a_fan_from_the_wall(game):
    b = _begin(game, "stars")
    _until(game, "cling")
    assert b.y < b.floor - 60
    _hold(game, b.PHASES[0].aim + 2)
    assert len([q for q in game.projectiles if q["owner"] == "enemy"]) == b.PHASES[0].stars


def test_only_one_of_the_three_mirrors_is_him(game):
    b = _begin(game, "mirror", phase=3, at=180)
    _hold(game, 22)
    true = [m for m in b.mirrors if m[4]]
    false = [m for m in b.mirrors if not m[4]]
    assert len(true) == 1 and len(false) == 2 and true[0][0] == b.x
    p = game.player
    p.pos[:] = [false[0][0] - 4, b.floor - 15.0]
    p.dashing = 60
    b._touch(p)
    assert false[0][2] == "gone" and b.hp == HITS - 6
    p.pos[:] = [b.x - 4, b.floor - 15.0]
    b._touch(p)
    assert b.hp == HITS - 7 and not b.mirrors


def test_every_third_hit_begins_a_new_phase_and_the_last_brings_a_heart(game):
    b = _start(game)
    game.player.invulnerable = 10_000
    hearts = len(game.cm.hearts)
    for hit in range(1, HITS):
        b.shaken, b.slow = False, 0
        b._enter("rest")
        assert b.strike()
        assert b.phase == 1 + hit // 3
        _until(game, "roar", "hop", "rest", "draw", limit=HURT * 3)
        assert (b.state == "roar") == (hit % 3 == 0)
        if b.state == "roar":
            _hold(game, ROAR + 30)
    assert b.hall.turning and len(game.cm.hearts) == hearts + 1


def test_beaten_he_leaves_through_the_gate_and_the_way_is_open(game):
    b = _start(game)
    b.hp, b.shaken = 1, False
    b._enter("rest")
    game.talks = True
    coins = len(game.cm.coin_list) + game.cm.coins
    assert b.strike() and b.state == "defeat" and game.boss_beaten and b.way_out.shut
    for _ in range(DEFEAT * 3 + THANKS + 60):
        game.step()
        if game.talk is not None:
            break
    assert game.talk is not None and game.talk.scene == "deep_warden_after"
    assert len(game.cm.coin_list) + game.cm.coins == coins + COINS
    game.talk = None
    _hold(game, sh.LEAVE + 20)
    assert b.leaving == 1 and not b.way_out.shut and not b.way_in.shut


def test_respawn_sets_him_up_anew_and_keeps_him_beaten(game):
    _start(game).shaken = False
    game.load_level(LEVEL, respawn=True)
    assert game.boss.hp == HITS and game.boss.state == "wait"
    game.boss_beaten = True
    game.load_level(LEVEL, respawn=True)
    assert game.boss.state == "gone" and game.boss.leaving == 1
    game.load_level(LEVEL)
    assert game.boss.state == "wait" and not game.boss_beaten


def test_drawing_him_changes_nothing(game):
    surface = pygame.Surface((480, 270))
    b = _start(game)
    offset = (b.arena.centerx - 240, b.arena.centery - 135)
    for phase in (1, 3):
        for attack in b.PHASES[phase - 1].moves:
            g = _new_game()
            b = _begin(g, attack, phase)
            g.player.invulnerable = 10_000
            for _ in range(40):
                _hold(g, 6)
                before = (b.x, b.y, b.hp, b.state, b.t, b.move, len(b.mirrors))
                b.render_back(surface, offset)
                b.render_hall(surface, offset)
                b.render(surface, offset)
                b.render_over(surface, offset)
                b.lights()
                assert (b.x, b.y, b.hp, b.state, b.t, b.move, len(b.mirrors)) == before


def test_the_land_behind_his_window_moves_less_than_the_hall(game):
    """Each strip follows the camera by its own share, is cut to the window and repeats to its sides."""

    class Strips:
        def __init__(self):
            self.cuts = []

        def blit(self, image, at, area):
            self.cuts.append((at, area))

    hall = _start(game).hall
    home = hall.x + hall.WINDOW[0] + hall.WINDOW[2] / 2 - game.view_w / 2
    for layer in hall.VIEW:
        still = layer._replace(drift=0.0, sway=0.0)
        wide = hall.game.assets[f"boss/{hall.PICTURE}/view_{layer.name}"].get_width()
        starts = []
        for away in (0, -100, -wide):
            out = Strips()
            hall._render_layer(out, (home + away, 0), still, hall.game.assets[f"boss/{hall.PICTURE}/view_{layer.name}"])
            assert sum(area[2] for _, area in out.cuts) == hall.WINDOW[2]
            assert all(area[0] + area[2] <= wide for _, area in out.cuts)
            starts.append(out.cuts[0][1][0])
        assert starts[0] == wide // 2 - hall.WINDOW[2] // 2
        assert abs(starts[1] - starts[0] - 100 * (1 - layer.depth)) <= 1


def test_every_picture_and_sound_of_every_guardian_exists():
    from scripts.audio_service import BASE_VOLUME, SFX_NAMES

    for kind, guardian in GUARDIANS.items():
        for root in ("data/images", "data/images_hd"):
            for name in guardian.frames():
                assert os.path.isdir(f"{root}/entities/boss/{name}"), name
            hall = guardian.HALL
            strips = [f"view_{layer.name}{light}" for layer in hall.VIEW for light in ("", "_red")[: 1 + hall.TURNS]]
            for name in ("back", "front", *strips):
                assert os.path.isfile(f"{root}/entities/boss/{guardian.HALL.PICTURE}/{name}.png")
            for sign in guardian.title_signs:
                assert os.path.isfile(f"{root}/brush/{sign}.png")
            for face in (guardian.face_active, guardian.face_after):
                assert os.path.isfile(f"{root}/story/face/{face}.png")
        for name in guardian.SOUNDS:
            assert name in SFX_NAMES and name in BASE_VOLUME
        assert os.path.exists(os.path.join(MODELS, f"boss_{kind}.npz"))


def test_he_is_left_out_online_and_the_story_goes_on_after_him():
    from scripts.level_cache import list_levels, list_online_levels
    from scripts.states.base import State
    from scripts.states.story import OPEN_END, next_level_state

    assert LEVEL in list_levels() and LEVEL not in list_online_levels()
    after = next_level_state(LEVEL, State)
    assert after.scene == "fox"
    assert after.then().scene == OPEN_END


def test_his_lines_fit_the_talk_box():
    from scripts import story
    from scripts.localization import LocalizationService

    for scene in ("deep_warden_before", "deep_warden_after"):
        for idx in range(len(story.SCENES[scene])):
            text = LocalizationService.get().translate(f"talk.{scene}.{idx + 1}")
            assert len(story.wrap(text, 8, story.BOX[0] - story.FACE - 40)) <= 2, text


def test_memory_and_brain_without_a_net():
    memory = Memory(3)
    assert len(memory.seen()) == 9
    mask = np.array([False, True, False])
    assert Brain("nobody").choose(np.zeros(4, dtype=np.float32), mask) == 1
