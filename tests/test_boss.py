"""The boss fight (scripts/boss.py), from the shut gate to the way out."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402
import pytest  # noqa: E402

from game import Game  # noqa: E402
from scripts import boss as bossfight, map_format  # noqa: E402
from scripts.boss import EFFECTS, HITS, HITS_PER_PHASE, INTRO, LOOKS, POSES, SOUNDS  # noqa: E402
from scripts.constants import HEART_COINS  # noqa: E402
from scripts.shrine_hall import solid_cells  # noqa: E402
from scripts.training_env import TrainingEnv, _SilentAudio, _SilentReplay  # noqa: E402
from tests.boss_bot import BossBot, fight  # noqa: E402

LEVEL = 42


class _Sounds(_SilentAudio):
    def __init__(self):
        self.played = []

    def play(self, name, *args, **kwargs):
        self.played.append(name)


@pytest.fixture
def game():
    pygame.init()
    g = Game(fullscreen=False, audio=_Sounds(), replay=_SilentReplay(), level=LEVEL)
    g.load_level(LEVEL, lives=3)
    return g


def _enter_hall(g):
    b = g.boss
    g.player.pos[:] = [b.arena.left + 8.0, b.arena.bottom - 15.0]
    g.step()


def _daze(g):
    """Skip to the moment he sits dazed at the wall on the right."""
    b = g.boss
    if b.state == "wait":
        _enter_hall(g)
    b.x = float(b.arena.right - 20)
    b._enter("dazed")
    g.step()


def _hold(g, frames):
    for _ in range(frames):
        g.movement = [False, False]
        g.step()


def test_his_hall_has_wooden_boards_and_he_jumps_like_a_giant(game):
    _enter_hall(game)
    game.audio.played.clear()
    for _ in range(40):
        game.movement = [False, True]
        game.step()
    assert "step_wood" in game.audio.played
    assert not {"step_grass", "step_stone", "step_sand"} & set(game.audio.played)
    b = game.boss
    b._enter("crouch")
    _hold(game, 90)
    assert "boss_leap" in game.audio.played and "enemy_hop" not in game.audio.played


def test_only_a_map_with_a_boss_has_one(game):
    assert game.boss.kind == "gatekeeper"
    game.load_level(8, lives=3)
    assert game.boss is None and not game.tilemap.barriers


def test_the_gate_falls_shut_behind_the_ninja(game):
    b = game.boss
    assert b.state == "wait" and not b.fighting and b.camera is None
    door = b.way_in.rect.center
    assert not game.tilemap.solid_check(door)
    assert game.tilemap.solid_check(b.way_out.rect.center)  # nobody walks past him
    _enter_hall(game)
    assert b.state == "intro" and b.fighting and b.camera == b.arena.center
    assert game.tilemap.solid_check(door)
    _hold(game, INTRO + 5)
    assert b.state == "rest" and game.boss_met


@pytest.mark.parametrize("delay", [6, 12, 18])
def test_he_can_be_beaten_with_run_jump_and_dash(game, delay):
    """In about a minute, on three lives, even by a ninja slow to react."""
    frames = fight(game, delay)
    assert frames is not None, (game.boss.state, game.boss.hp)
    assert 45 * 60 < frames < 100 * 60
    assert game.boss_beaten and game.boss.way_out.shut
    _hold(game, bossfight.THANKS + 5)
    assert not game.tilemap.solid_check(game.boss.way_out.rect.center)


def test_doing_nothing_loses(game):
    _enter_hall(game)
    for _ in range(60 * 60):
        _hold(game, 1)
        if game.dead or game.player.lives <= 0:
            return
    raise AssertionError("he never hit a ninja who stands still")


def test_the_same_inputs_play_the_same_fight():
    def run():
        g = Game(fullscreen=False, audio=_Sounds(), replay=_SilentReplay(), level=LEVEL)
        g.load_level(LEVEL, lives=9)
        bot = BossBot(g, 9)
        g.player.pos[:] = [g.boss.arena.left + 8.0, g.boss.arena.bottom - 15.0]
        trace = []
        for _ in range(1500):
            bot.act()
            g.step()
            trace.append((g.boss.state, g.boss.x, g.boss.y, g.boss.hp, tuple(g.player.pos), g.player.lives))
        return trace

    assert run() == run()


STATES = ("rest", "crouch", "leap", "recover", "hop", "aim", "call", "wind_up", "charge", "turn", "dazed")


@pytest.mark.parametrize("state", STATES)
def test_a_hit_counts_whatever_he_is_doing_but_only_once(game, state):
    _enter_hall(game)
    b = game.boss
    assert not b.strike() and b.hp == HITS  # not before the fight begins
    _hold(game, INTRO + 5)
    b._enter(state)
    assert b.strike() and b.hp == HITS - 1 and b.state == "hurt"
    assert not b.strike() and b.hp == HITS - 1  # he still reels from the first


def test_while_he_hops_away_from_a_hit_no_other_counts(game):
    """Else a ninja lands on his head again and again until he is beaten."""
    _enter_hall(game)
    b, p = game.boss, game.player
    _hold(game, INTRO + 5)
    assert b.strike()
    while b.state != "hop":
        _hold(game, 1)
    hopped = 0
    while b.state == "hop":
        assert b.blinking and not b.strike()
        p.pos[:] = [b.x - 4, b.rect().top - 16.0]  # always over his head
        p.velocity[1] = 2.0
        _hold(game, 1)
        hopped += 1
    assert hopped > 20 and b.hp == HITS - 1 and p.lives == 3
    assert b.state == "rest" and b.strike()  # once he stands again, the next one does


def test_a_hop_to_make_room_for_a_charge_can_be_struck(game):
    _enter_hall(game)
    b = game.boss
    _hold(game, INTRO + 5)
    b._hop_away(game.player, "wind_up")
    _hold(game, 3)
    assert b.state == "hop" and not b.blinking and b.strike()


@pytest.mark.parametrize("hp", [HITS, 1])
def test_struck_in_the_air_he_falls_to_the_floor(game, hp):
    _enter_hall(game)
    b = game.boss
    _hold(game, INTRO + 5)
    b.hp = hp
    game.player.lives = 9
    while b.state != "leap" or b.t < b.jump[2] // 2:
        _hold(game, 1)
    assert b.floor - b.y > 60
    assert b.strike() and b.state == ("hurt" if hp > 1 else "defeat")
    before = b.y
    while b.y < b.floor:
        _hold(game, 1)
        assert b.y >= before and b.t < bossfight.HURT
        before = b.y
    assert not b.waves  # only a leap he finishes shakes the floor


def test_a_hit_does_not_start_his_attacks_from_the_first_again(game):
    """Else a ninja who strikes often would only ever see him leap."""
    _enter_hall(game)
    b = game.boss
    _hold(game, INTRO + 5)
    game.player.lives = 9
    seen = []
    for _ in range(600):
        _hold(game, 1)
        if b.state in ("crouch", "wind_up") and b.strike():
            seen.append(b.step)
            if len(seen) == 1:
                continue
            break
    assert seen == [1, 2]


@pytest.mark.parametrize("how", ["dash", "stomp", "shot", "blade"])
def test_every_way_to_hit_him(game, how):
    _daze(game)
    b, p = game.boss, game.player
    if how == "dash":
        p.pos[:] = [b.x - 40, b.floor - 15.0]
        p.flip = False
        p.dash()
    elif how == "stomp":
        p.pos[:] = [b.x - 4, b.rect().top - 40.0]
        p.velocity[1] = 1.0
    elif how == "shot":
        p.pos[:] = [b.x - 80, b.floor - 15.0]
        game.projectiles.spawn(b.x - 50, b.floor - 16, 4, "player")
    else:
        assert b.slashed(b.rect().inflate(10, 0))
    for _ in range(40):
        game.step()
        if b.hp < HITS:
            break
    assert b.hp == HITS - 1 and p.lives == 3


def test_his_phases_and_the_heart(game):
    _daze(game)
    b = game.boss
    hearts = len(game.cm.hearts)
    for hit in range(1, HITS):
        b._enter("dazed")
        game.step()
        assert b.strike()
        assert b.phase == 1 + hit // HITS_PER_PHASE
        _hold(game, bossfight.HURT + 2)
        assert (b.state == "roar") == (hit % HITS_PER_PHASE == 0)
        assert len(game.cm.hearts) - hearts == (1 if hit >= HITS - HITS_PER_PHASE else 0)
        game.player.lives, game.player.invulnerable = 3, 0


def test_the_reward_and_the_way_out(game):
    b = game.boss
    b.hp = 1
    _daze(game)
    coins = len(game.cm.coin_list) + game.cm.coins
    assert b.strike()
    assert b.state == "defeat" and not b.fighting and game.boss_beaten
    game.player.pos[:] = [b.arena.left + 8.0, b.arena.bottom - 15.0]
    _hold(game, bossfight.DEFEAT + 2)
    assert b.state == "gone" and len(b.coins) == bossfight.COINS
    _hold(game, 300)
    assert len(game.cm.coin_list) + game.cm.coins == coins + bossfight.COINS
    lying = [c for c in game.cm.coin_list if b.arena.colliderect(c.rect)]
    assert lying and all(c.rect.bottom <= b.floor for c in lying)
    game.player.respawn_pos = list(b.arena.center)  # (past the banner)
    game.load_level(LEVEL, respawn=True)
    assert game.boss.state == "gone"
    assert [c for c in game.cm.coin_list if b.arena.colliderect(c.rect)] == lying  # they wait for him


def test_his_heart_pays_coins_only_once(game):
    b = game.boss
    game.player.respawn_pos = list(b.arena.center)
    coins = game.cm.coins
    for _ in range(2):
        game.boss._drop_heart()
        game.cm.update(game.cm.hearts[-1].rect.copy())
        assert game.cm.coins == coins + HEART_COINS
        game.load_level(LEVEL, respawn=True)
    game.player.lives = 2
    game.boss._drop_heart()  # but he drops it in every fight
    game.cm.update(game.cm.hearts[-1].rect.copy())
    assert game.player.lives == 3


def test_he_speaks_when_the_coins_lie_still_and_then_opens_the_gates(game):
    b = game.boss
    b.hp = 1
    _daze(game)
    game.talks = True
    b.strike()
    game.player.pos[:] = [b.arena.right - 10.0, b.arena.bottom - 15.0]
    for _ in range(bossfight.DEFEAT + bossfight.THANKS + 5):
        assert game.talk is None
        game.movement = [False, True]  # (in a hurry to the flag)
        game.step()
        if game.talk is not None:
            break
    assert game.talk.scene == "boss_after" and not b.coins and not game.endpoint
    assert b.way_out.shut and game.player.rect().right <= b.arena.right
    game.talk = None
    _hold(game, 1)
    assert not b.way_out.shut and not b.way_in.shut


def test_a_respawn_starts_the_fight_again_but_not_after_the_victory(game):
    _daze(game)
    game.boss.strike()
    game.load_level(LEVEL, respawn=True)
    b = game.boss
    assert b.hp == HITS and b.state == "wait" and not game.tilemap.solid_check(b.way_in.rect.center)
    game.boss_beaten = True
    game.player.respawn_pos = list(b.arena.center)  # (past the banner)
    game.load_level(LEVEL, respawn=True)
    assert game.boss.state == "gone"
    assert not game.tilemap.solid_check(game.boss.way_out.rect.center)
    game.load_level(LEVEL)  # a new run
    assert game.boss.state == "wait" and not game.boss_beaten


def test_a_training_episode_starts_before_the_fight():
    env = TrainingEnv(level_id=LEVEL)
    env.reset()
    env.game.boss_beaten = env.game.boss_met = True
    env.reset()
    assert env.game.boss.state == "wait" and not env.game.boss_met


def _call_fire(game):
    """The third phase, a row of sparks on the floor."""
    _enter_hall(game)
    b = game.boss
    b.hp = HITS - 2 * HITS_PER_PHASE
    b.x = float(b.arena.right - 20)
    b._enter("call")
    _hold(game, 2)
    assert b.flames
    return b


def test_ghost_fire_warns_first_and_leaves_room_between(game):
    b, p = _call_fire(game), game.player
    p.pos[0] = b.flames[0].x - p.rect().w / 2  # on a spark
    _hold(game, bossfight.FLAME_WARN - 6)
    assert p.lives == 3 and not any(f.burning for f in b.flames)
    _hold(game, 14)
    assert p.lives == 2

    game.load_level(LEVEL, lives=3)
    b, p = _call_fire(game), game.player
    xs = sorted(f.x for f in b.flames)
    assert all(right - left == bossfight.FLAME_GAP for left, right in zip(xs, xs[1:]))
    p.pos[0] = (xs[0] + xs[1]) / 2 - p.rect().w / 2
    for _ in range(bossfight.FLAME_WARN + bossfight.FLAME_BURN - 4):  # one row
        assert len(b.flames) and p.lives == 3
        _hold(game, 1)


def test_a_dash_through_his_charge_leaves_a_log(game):
    _enter_hall(game)
    _hold(game, INTRO + 2)
    b, p = game.boss, game.player
    p.lives = 3
    b.x, b.flip = float(b.arena.centerx), True
    p.pos[0] = b.x - 60
    b._start_charge()
    p.flip = False
    p.dash()
    for _ in range(30):
        game.step()
        if b.log:
            break
    assert b.log and p.lives == 3 and "smoke" in game.audio.played


def test_nothing_grows_under_the_roof_of_the_hall(game):
    """Its eaves are solid, but no ground: a broken pillar and a vine hung from them."""
    tm = game.tilemap
    left, top, right, _ = tm.boss["arena"]
    eaves = [(x, y) for x, y in solid_cells(tm.boss["arena"]) if not left <= x <= right]
    assert eaves and all(tm.is_bare(x, y + 1) for x, y in eaves if y < top)


def test_nobody_leaves_the_hall_over_its_roof(game):
    """A ninja who wall-jumps up the hall's front does not get past him."""
    b, p = game.boss, game.player
    p.pos[:] = [b.arena.left - 60.0, b.arena.bottom - 15.0]
    top = p.pos[1]
    for frame in range(1500):
        game.movement = [frame % 40 > 32, frame % 40 <= 32]
        if frame % 9 == 0:
            p.jump()
        if frame % 50 == 0:
            p.flip = False
            p.dash()
        game.step()
        top = min(top, p.pos[1])
        if b.fighting:
            break
        assert p.pos[0] < b.arena.right, "over the roof"


def test_touching_him_costs_a_life_after_a_moment_to_step_aside(game):
    _enter_hall(game)
    b, p = game.boss, game.player
    _hold(game, INTRO + 2)
    assert b.state == "rest"
    b.x = p.rect().centerx
    _hold(game, 2)
    assert p.lives == 3
    _hold(game, bossfight.GRACE + 2)
    assert p.lives == 2


def test_every_picture_and_sound_exists(game):
    from scripts.audio_service import BASE_VOLUME, SFX_NAMES

    for look in LOOKS:
        for pose in POSES:
            assert game.assets[f"boss/{look}/{pose}"], (look, pose)
    for name in EFFECTS:
        assert game.assets[f"boss/{name}"]
    for name in SOUNDS:
        assert name in SFX_NAMES and name in BASE_VOLUME
        assert os.path.exists(f"data/sfx/{name}.wav")
    assert os.path.exists("data/music/music_boss.ogg")


def test_he_is_drawn_in_every_state_without_touching_the_fight(game):
    from scripts.hud import GameHUD

    b = game.boss
    surface = pygame.Surface((480, 270))
    screen = pygame.Surface((640, 360))
    hud = GameHUD()
    seen = set()
    bot = BossBot(game, 12)
    game.player.lives = 9
    game.player.pos[:] = [b.arena.left + 8.0, b.arena.bottom - 15.0]
    offset = (b.arena.centerx - 240, b.arena.centery - 135)
    for _ in range(6000):
        bot.act()
        game.step()
        if (b.state, b.phase) not in seen:
            seen.add((b.state, b.phase))
            before = dict(vars(b))
            b.render_back(surface, offset)
            b.render_hall(surface, offset)
            b.render(surface, offset)
            b.render_over(surface, offset)
            b.lights()
            hud.render(game, screen)
            assert vars(b) == before
        if b.state == "gone":
            break
    assert {s for s, _ in seen} >= {"intro", "leap", "charge", "turn", "dazed", "hurt", "roar", "defeat", "gone"}


def test_the_picture_of_the_last_blow_does_not_shake(game, monkeypatch):
    """A shaken still picture would show black strips at the window's edges."""
    from scripts.renderer import Renderer

    renderer, shakes = Renderer(), []
    monkeypatch.setattr(renderer, "_present", lambda *a, **kw: shakes.append(a[6]) or False)
    b = game.boss
    _daze(game)
    b._enter("defeat")
    b.t, game.hitstop, game.screenshake = 0, 10, 16
    assert b.finishing
    for _ in range(5):
        renderer.render(game, pygame.Surface((640, 360)))
    assert shakes == [(0, 0)] * 5
    game.hitstop = 0
    for _ in range(5):
        renderer.render(game, pygame.Surface((640, 360)))
    assert any(s != (0, 0) for s in shakes)


def test_what_is_clear_in_a_window_strip_is_black():
    """Without HD graphics the strips have no alpha: every other color would cover the land behind them."""
    from scripts.guardians import GUARDIANS

    for cls in GUARDIANS.values():
        for layer in cls.HALL.VIEW:
            for turned in ("", "_red") if cls.HALL.TURNS else ("",):
                path = f"data/images/entities/boss/{cls.HALL.PICTURE}/view_{layer.name}{turned}.png"
                img = pygame.image.load(path)
                rgb, alpha = pygame.surfarray.pixels3d(img), pygame.surfarray.pixels_alpha(img)
                assert not rgb[alpha == 0].any(), path


def test_boss_levels_stay_offline():
    from scripts.level_cache import list_levels, list_online_levels

    assert LEVEL in list_levels() and LEVEL not in list_online_levels()
    bosses = [i for i in list_levels() if map_format.load(f"data/maps/{i}.json")["map_data"].get("boss")]
    assert not set(bosses) & set(list_online_levels())


def test_a_level_added_before_a_players_place_is_open(monkeypatch):
    from scripts import progress_tracker
    from scripts.settings import settings

    monkeypatch.setattr(settings, "playable_levels", dict(settings.playable_levels))
    tracker = progress_tracker.ProgressTracker()
    assert not tracker.is_unlocked(LEVEL)
    settings.playable_levels.update({0: True, 9: True})
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    assert progress_tracker.ProgressTracker().is_unlocked(LEVEL)
