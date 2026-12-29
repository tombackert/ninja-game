"""Chapter 7 RL guardian: The Red Shadow (scripts/deep_warden.py, data/maps/43.json)."""

import os
import sys

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402
import pytest  # noqa: E402

from game import Game  # noqa: E402
from scripts import deep_warden as dw  # noqa: E402
from scripts.boss import HITS, HITS_PER_PHASE  # noqa: E402
from scripts.constants import DASH_DURATION_FRAMES  # noqa: E402
from scripts.deep_warden import (  # noqa: E402
    DEEP_HALL_ASSETS,
    DEEP_LOOKS,
    DEEP_PHASES,
    DEEP_POSES,
    DEEP_SOUNDS,
    INTRO,
)
from scripts.training_env import _SilentAudio, _SilentReplay  # noqa: E402

LEVEL = 43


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


def _enter_sanctum(g):
    b = g.boss
    g.player.pos[:] = [b.arena.left + 8.0, b.arena.bottom - 15.0]
    g.step()


def _hold(g, frames):
    for _ in range(frames):
        g.movement = [False, False]
        g.step()


def _start_fight(g):
    _enter_sanctum(g)
    _hold(g, INTRO + 2)
    assert g.boss.state in ("fight", "windup")


def test_uses_pure_numpy_policy_without_torch(game):
    assert game.boss.kind == "deep_warden"
    assert "torch" not in sys.modules
    # Escalating checkpoints & sampling parameters across all 3 phases
    p1, p2, p3 = DEEP_PHASES
    assert p1.model_file.endswith("shadow_duel_apprentice.npz")
    assert p2.model_file.endswith("shadow_duel_v3.npz")
    assert p3.model_file.endswith("shadow_duel_v3.npz")
    assert p1.temperature > p2.temperature > p3.temperature
    assert p1.top_p >= p2.top_p > p3.top_p
    assert p1.reaction_delay > p2.reaction_delay > p3.reaction_delay
    assert p1.action_repeat > p2.action_repeat > p3.action_repeat


def test_gate_shuts_on_entry_and_opens_after_defeat(game):
    b = game.boss
    assert b.state == "wait" and not b.fighting and b.camera is None
    assert not game.tilemap.solid_check(b.way_in.rect.center)
    assert game.tilemap.solid_check(b.way_out.rect.center)
    _start_fight(game)
    assert game.tilemap.solid_check(b.way_in.rect.center)
    assert b.camera == b.arena.center

    # Beat him cleanly
    b.hp = 1
    assert b.strike()
    assert b.state == "defeat" and game.boss_beaten and b.way_out.shut
    _hold(game, dw.DEFEAT_FALL + dw.THANKS + 20)
    assert b.state == "gone"
    assert not game.tilemap.solid_check(b.way_out.rect.center)
    assert not game.tilemap.solid_check(b.way_in.rect.center)


def test_same_inputs_play_the_same_rl_fight():
    def run():
        g = Game(fullscreen=False, audio=_Sounds(), replay=_SilentReplay(), level=LEVEL)
        g.load_level(LEVEL, lives=9)
        _start_fight(g)
        trace = []
        for t in range(420):
            g.movement = [t % 90 > 60, t % 90 <= 60]
            if t % 45 == 0:
                g.player.jump()
            g.step()
            trace.append(
                (
                    g.boss.state,
                    round(g.boss.x, 3),
                    round(g.boss.y, 3),
                    g.boss.hp,
                    g.boss.current_action,
                    tuple(round(v, 3) for v in g.player.pos),
                )
            )
        return trace

    assert run() == run()


def test_doing_nothing_loses_against_rl_warden(game):
    _start_fight(game)
    g = game
    # Move into fighting range and stand still
    g.player.pos[:] = [g.boss.arena.centerx - 24.0, g.boss.floor - 15.0]
    for _ in range(60 * 50):
        _hold(g, 1)
        if g.dead or g.player.lives <= 0:
            return
    raise AssertionError("The Red Shadow never hit a ninja who stood still")


def test_beatable_with_bare_hands_dash_and_stomp(game):
    """Simple reactive fighter using only run, jump, and dash beats all 3 phases."""
    _start_fight(game)
    b, p = game.boss, game.player
    p.lives = 6
    hits_landed = 0
    for _tick in range(60 * 75):
        if b.state == "gone" or game.boss_beaten:
            break
        dx = b.x - p.rect().centerx
        if b.state == "fight" and not b.blinking:
            game.movement = [dx < -16, dx > 16]
            if abs(dx) < 52 and p.dashing == 0 and abs(b.dashing) == 0 and b.slash_active == 0:
                p.flip = dx < 0
                p.dash()
            elif b.slash_active > 0 and abs(dx) < 34:
                p.jump()
        else:
            game.movement = [False, False]
        prev_hp = b.hp
        game.step()
        if b.hp < prev_hp:
            hits_landed += 1
        p.lives = max(p.lives, 1)  # verify fight terminates cleanly in fair time
    assert game.boss_beaten and hits_landed == HITS


@pytest.mark.parametrize("how", ["dash", "stomp", "shot", "blade"])
def test_every_way_to_hit_red_shadow(game, how):
    _start_fight(game)
    b, p = game.boss, game.player
    b.x, b.y = float(b.arena.centerx), float(b.floor)
    b.dashing = 0
    b.slash_active = 0
    b.rolling = 0
    b._enter("fight")
    # Pause RL decisions during deterministic hit-method probe
    b._tick_in_decision = 1
    b.current_action = 0
    if how == "dash":
        p.pos[:] = [b.x - 30, b.floor - 15.0]
        p.flip = False
        p.dash()
    elif how == "stomp":
        p.pos[:] = [b.x - 4, b.rect().top - 36.0]
        p.velocity[1] = 1.0
    elif how == "shot":
        p.pos[:] = [b.x - 70, b.floor - 15.0]
        game.projectiles.spawn(b.x - 40, b.floor - 12, 4, "player")
    else:
        assert b.slashed(b.rect().inflate(10, 0))
    for _ in range(30):
        game.step()
        if b.hp < HITS:
            break
    assert b.hp == HITS - 1


def test_dash_clash_and_phase_heart_drop(game):
    _start_fight(game)
    b, p = game.boss, game.player
    b.x, b.y = float(b.arena.centerx), float(b.floor)
    p.pos[:] = [b.x - 4, b.floor - 15.0]
    p.flip = False
    p.dashing = DASH_DURATION_FRAMES
    b.dashing = -DASH_DURATION_FRAMES
    lives_before = p.lives
    b._touch(p)
    assert p.lives == lives_before and b.hp == HITS and b.dashing == 0 and p.dashing == 0
    assert "blade" in game.audio.played

    # Phase transitions & heart drop entering Phase 3
    hearts = len(game.cm.hearts)
    for hit in range(1, HITS):
        b.shaken = False
        b._enter("fight")
        assert b.strike()
        assert b.phase == 1 + hit // HITS_PER_PHASE
        _hold(game, dw.HURT_FRAMES + 2)
        assert (b.state == "phase") == (hit % HITS_PER_PHASE == 0)
        assert len(game.cm.hearts) - hearts == (1 if hit >= HITS - HITS_PER_PHASE else 0)


def test_passive_contact_is_harmless_and_blinking_hop_blocks_stunlock(game):
    _start_fight(game)
    b, p = game.boss, game.player
    b.dashing = 0
    b.slash_active = 0
    p.pos[:] = [b.x - 4, b.floor - 15.0]
    p.velocity[1] = 0.0
    b._touch(p)
    assert p.lives == 3

    assert b.strike()
    _hold(game, dw.HURT_FRAMES + 2)
    assert b.state == "hop" and b.blinking
    assert not b.strike() and b.hp == HITS - 1


def test_defeat_opens_portal_without_seal_and_speaks_after_coins(game):
    b = game.boss
    b.hp = 1
    _start_fight(game)
    game.talks = True
    coins_before = len(game.cm.coin_list) + game.cm.coins
    assert b.strike()
    assert b.state == "defeat"
    _hold(game, dw.DEFEAT_KNEEL + 2)
    assert b.state == "fall_back" and b.hall.portal_mode == "open"
    _hold(game, dw.DEFEAT_FALL - dw.DEFEAT_KNEEL + 5)
    assert b.state == "gone" and len(b.coins) > 0
    for _ in range(dw.THANKS + 10):
        game.step()
        if game.talk is not None:
            break
    assert game.talk is not None and game.talk.scene == "deep_warden_after"
    assert len(game.cm.coin_list) + game.cm.coins == coins_before + dw.COINS
    game.talk = None
    _hold(game, 2)
    assert not b.way_out.shut and not b.way_in.shut


def test_every_deep_warden_asset_and_sound_exists(game):
    from scripts.audio_service import BASE_VOLUME, SFX_NAMES

    for look in DEEP_LOOKS:
        for pose in DEEP_POSES:
            assert game.assets[f"boss/{look}/{pose}"], (look, pose)
            for root in ("data/images", "data/images_hd"):
                assert os.path.isdir(f"{root}/entities/boss/{look}/{pose}")
    for name in DEEP_HALL_ASSETS:
        assert game.assets[f"boss/{name}"], name
    for sign in ("red", "shadow"):
        for root in ("data/images", "data/images_hd"):
            assert os.path.isfile(f"{root}/brush/{sign}.png")
    for face in ("deep_warden", "deep_warden_free"):
        for root in ("data/images", "data/images_hd"):
            assert os.path.isfile(f"{root}/story/face/{face}.png")
    for name in DEEP_SOUNDS:
        assert name in SFX_NAMES and name in BASE_VOLUME
        assert os.path.exists(f"data/sfx/{name}.wav")


def test_chapter_7_boss_is_offline_and_flows_to_open_road():
    from scripts.level_cache import list_levels, list_online_levels
    from scripts.states.story import OPEN_END, next_level_state
    from scripts.states.base import State

    assert LEVEL in list_levels() and LEVEL not in list_online_levels()
    after = next_level_state(LEVEL, State)
    assert after.scene == "fox"
    assert after.then().scene == OPEN_END


def test_deep_warden_renders_cleanly_without_mutating_state(game):
    from scripts.hud import GameHUD

    b = game.boss
    surface = pygame.Surface((480, 270))
    screen = pygame.Surface((640, 360))
    hud = GameHUD()
    _start_fight(game)
    offset = (b.arena.centerx - 240, b.arena.centery - 135)
    for st_name in ("intro", "fight", "windup", "hurt", "phase", "hop", "defeat", "fall_back", "gone"):
        b.state = st_name
        b.t = 4
        if st_name == "defeat":
            b.t = 0
            game.hitstop = 10
        else:
            game.hitstop = 0
        before = (b.x, b.y, b.hp, b.state, b.t, b.current_action)
        b.render_back(surface, offset)
        b.render_hall(surface, offset)
        b.render(surface, offset)
        b.render_over(surface, offset)
        b.lights()
        if b.finishing:
            b.render_finish(surface)
        hud.render(game, screen)
        assert (b.x, b.y, b.hp, b.state, b.t, b.current_action) == before


def test_respawn_resets_before_victory_and_keeps_beaten(game):
    _start_fight(game)
    assert game.boss.strike()
    game.load_level(LEVEL, respawn=True)
    b = game.boss
    assert b.hp == HITS and b.state == "wait" and not game.tilemap.solid_check(b.way_in.rect.center)
    game.boss_beaten = True
    game.player.respawn_pos = list(b.arena.center)
    game.load_level(LEVEL, respawn=True)
    assert game.boss.state == "gone"
    assert not game.tilemap.solid_check(game.boss.way_out.rect.center)
    game.load_level(LEVEL)
    assert game.boss.state == "wait" and not game.boss_beaten


def test_deep_warden_dialogue_lines_fit_talk_box():
    from scripts import story
    from scripts.localization import LocalizationService

    for scene in ("deep_warden_before", "deep_warden_after"):
        for idx in range(len(story.SCENES[scene])):
            text = LocalizationService.get().translate(f"talk.{scene}.{idx + 1}")
            assert len(story.wrap(text, 8, story.BOX[0] - story.FACE - 40)) <= 2, text
