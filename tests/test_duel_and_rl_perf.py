"""Comprehensive tests for RL Environment bottleneck fixes and Shadow Duel."""

from __future__ import annotations

import os

import numpy as np
import pygame
import pytest

from scripts.duel.actions import (
    ACT_DASH_LEFT,
    ACT_DASH_RIGHT,
    ACT_IDLE,
    ACT_LEFT,
    ACT_RIGHT,
    ACT_SLASH_LEFT,
    ACT_SLASH_RIGHT,
    N_ACTIONS,
)
from scripts.duel.bots import BOT_REGISTRY
from scripts.duel.env import REWARD_V2, DuelEnv
from scripts.duel.obs import OBS_DIM, canonical_dir, canonical_to_world_action, extract_duel_obs
from scripts.duel.sim import DUEL_MAX_HP, DuelProjectile, DuelSim
from scripts.tilemap import Tilemap
from scripts.training_env import TrainingEnv


# ------------------------------------------------------------------
# 1. RL Environment Bottleneck Fixes (Tilemap + TrainingEnv + Vec)
# ------------------------------------------------------------------
def test_tilemap_spatial_cache_and_invalidation():
    tm = Tilemap(None, tile_size=16)
    tm.tilemap = {
        "2;3": {"type": "stone", "variant": 0, "pos": [2, 3]},
        "3;3": {"type": "grass", "variant": 0, "pos": [3, 3]},
    }
    assert tm.solid_check((34, 50)) is not None
    assert tm.solid_check((0, 0)) is None
    rects = tm.physics_rects_around((34, 50))
    assert len(rects) == 2

    # External mutation (length change) auto-invalidates spatial cache
    del tm.tilemap["3;3"]
    rects_after = tm.physics_rects_around((34, 50))
    assert len(rects_after) == 1
    assert tm.solid_check((50, 50)) is None


def test_training_env_vector_mode_and_shaped_rewards():
    env = TrainingEnv(
        seed=42,
        level_id=1,
        obs_mode="vector",
        shaped_rewards=True,
        action_repeat=4,
        action_space="extended",
    )
    obs = env.reset()
    assert isinstance(obs, np.ndarray)
    assert obs.dtype == np.float32
    assert obs.shape == (env.obs_size,)
    assert env.n_actions == 12

    # Moving right vs standing still should give different shaped rewards
    obs_idle, r_idle, _, _ = env.step(0)
    assert r_idle < 0.0  # time penalty prevents standing-still farming exploit!

    env.reset(seed=42)
    obs2, r_move, done, info = env.step(2)
    assert obs2.shape == (env.obs_size,)
    assert isinstance(r_move, float)
    assert info["tick"] == 4


def test_training_env_fast_reset_determinism():
    env = TrainingEnv(seed=99, level_id=1, obs_mode="vector", shaped_rewards=True, action_repeat=2)
    o1 = env.reset(seed=99)
    seq1 = [env.step(a)[1] for a in (2, 5, 7, 2, 0, 1)]
    o2 = env.reset(seed=99)
    seq2 = [env.step(a)[1] for a in (2, 5, 7, 2, 0, 1)]
    assert np.array_equal(o1, o2)
    assert seq1 == pytest.approx(seq2)


# ------------------------------------------------------------------
# 2. Shadow Duel Exact Combat Mechanics & RL Env
# ------------------------------------------------------------------
def test_duel_dash_clash_and_no_damage():
    sim = DuelSim(arena_id=0, record_fx=True)
    f0, f1 = sim.fighters
    f0.x, f0.y = 140.0, 209.0
    f1.x, f1.y = 160.0, 209.0
    f0.flip, f1.flip = False, True

    clashed = False
    for k in range(12):
        s = sim.step_tick(ACT_DASH_RIGHT, ACT_DASH_LEFT, is_tap=(k == 0))
        if s.clashes > 0:
            clashed = True
            break
    assert clashed
    assert f0.hp == DUEL_MAX_HP and f1.hp == DUEL_MAX_HP
    assert any(ev == "clash" for ev, _ in sim.fx_events)


def test_duel_katana_parry_reflects_shuriken():
    sim = DuelSim(arena_id=0, record_fx=True)
    f0, f1 = sim.fighters
    f0.x, f0.y = 150.0, 209.0
    f0.flip = False
    # Incoming hostile shuriken right in front of f0's blade
    sim.projectiles.append(DuelProjectile(owner=1, x=168.0, y=215.0, vx=-3.0, vy=0.0))

    summary = sim.step_tick(ACT_SLASH_RIGHT, ACT_IDLE, is_tap=True)
    assert summary.parries[0] == 1
    assert f0.parries == 1
    assert len(sim.projectiles) == 1
    p = sim.projectiles[0]
    assert p.owner == 0
    assert p.parried is True
    assert p.vx > 3.5  # reflected faster!
    assert any(ev == "parry" for ev, _ in sim.fx_events)


def test_duel_aerial_stomp_deals_hit_and_bounces():
    sim = DuelSim(arena_id=0, record_fx=True)
    f0, f1 = sim.fighters
    f1.x, f1.y = 160.0, 209.0
    f0.x, f0.y = 160.0, 193.0
    f0.vy = 2.2
    f0.air_time = 10

    stomped = False
    for _ in range(5):
        s = sim.step_tick(ACT_IDLE, ACT_IDLE, is_tap=False)
        if s.stomps[0] > 0:
            stomped = True
            break
    assert stomped
    assert f1.hp == DUEL_MAX_HP - 1
    assert f0.vy < 0.0  # bounced upward!


def test_duel_canonical_symmetry_and_all_bots():
    sim = DuelSim(arena_id=0)
    obs0 = extract_duel_obs(sim, 0, canonical=True)
    obs1 = extract_duel_obs(sim, 1, canonical=True)
    assert obs0.shape == (OBS_DIM,)
    # Symmetric initial spawns in symmetric Moonlit Dojo -> identical canonical observations!
    assert np.allclose(obs0, obs1, atol=1e-5)

    assert canonical_dir(sim, 0) == 1
    assert canonical_dir(sim, 1) == -1
    assert canonical_to_world_action(ACT_RIGHT, -1) == ACT_LEFT
    assert canonical_to_world_action(ACT_SLASH_RIGHT, -1) == ACT_SLASH_LEFT

    for bot_name in BOT_REGISTRY:
        env = DuelEnv(opponent_bot=bot_name, action_repeat=4, reaction_delay=2, reward_cfg=REWARD_V2, seed=7)
        obs = env.reset(seed=7)
        assert obs.shape == (OBS_DIM,)
        for step_i in range(30):
            obs, r, done, info = env.step(step_i % N_ACTIONS)
            assert obs.shape == (OBS_DIM,)
            assert isinstance(r, float)
            if done:
                break


# ------------------------------------------------------------------
# 3. Playable Shadow Duel UI & Live State Smoke Tests
# ------------------------------------------------------------------
def test_duel_setup_and_live_game_state_render_headless():
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    screen = pygame.display.set_mode((960, 540))

    from scripts.duel.duel_state import DuelGameState, DuelSetupState, SCRIPTED_PROFILE
    from scripts.state_manager import MenuState

    # Main menu includes Shadow Duel entry
    menu = MenuState()
    assert "menu.duel" in menu.options_keys
    menu.list_widget.selected_index = menu.options_keys.index("menu.duel")
    menu.enter = True
    menu.update(1 / 60)
    assert menu.next_state == "Duel"

    # Setup state renders and emits start request
    setup = DuelSetupState()
    setup.update(1 / 60)
    setup.render(screen)
    setup.handle([pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)])
    assert setup.start_request is not None

    # Live DuelGameState runs countdown + active gameplay + renders cleanly
    game_state = DuelGameState(profile=SCRIPTED_PROFILE, arena_id=0, showcase=False)
    for _ in range(95):
        game_state.update(1 / 60)
    assert game_state.phase == "playing"
    game_state.render(screen)

    # Showcase mode runs RL vs Bot cleanly
    showcase = DuelGameState(arena_id=1, showcase=True)
    for _ in range(95):
        showcase.update(1 / 60)
    showcase.render(screen)


def test_duel_dash_through_hit_clash_ko_no_crash():
    """Regression: dashing through an opponent triggers hitstop while trails age; alpha must never go negative."""
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    screen = pygame.display.set_mode((960, 540))

    from scripts.duel.duel_state import DuelGameState, SCRIPTED_PROFILE

    st = DuelGameState(profile=SCRIPTED_PROFILE, arena_id=0, showcase=False)
    st.phase = "playing"
    st.bot1 = None  # stationary opponent so every dash connects cleanly

    # 1. Dash-through hit + hitstop rendering
    st.sim.fighters[0].x = st.sim.fighters[1].x - 20
    st.sim.fighters[0].y = st.sim.fighters[1].y
    st.sim.fighters[0].flip = False
    st.intent.press("dash")
    for _ in range(30):
        st.update(1 / 60)
        st.render(screen)
    assert st.sim.fighters[1].hp < 5

    # 2. Dash-through KO (triggers 12-frame hitstop > DASH_TRAIL_TICKS!)
    st.sim.fighters[1].hp = 1
    st.sim.fighters[1].invulnerable = 0
    st.sim.fighters[0].dashing = 0
    st.sim.fighters[0].x = st.sim.fighters[1].x - 16
    st.sim.fighters[0].y = st.sim.fighters[1].y
    st.sim.fighters[0].flip = False
    st.intent.press("dash")
    for _ in range(30):
        st.update(1 / 60)
        st.render(screen)
    assert st.sim.done


def test_popups_at_one_spot_stand_over_each_other():
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((960, 540))
    from scripts.duel.duel_state import POPUP_H, SCRIPTED_PROFILE, DuelGameState

    st = DuelGameState(profile=SCRIPTED_PROFILE, arena_id=0, showcase=False)
    st.popups.clear()
    for text in ("CLASH!", "COUNTER!", "CLASH!"):
        st._add_popup(text, 100, 80, (255, 255, 255))
    rows = sorted(p.y for p in st.popups)
    assert all(b - a >= POPUP_H for a, b in zip(rows, rows[1:]))


def test_drifting_clouds_stay_inside_the_arena():
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((960, 540))
    from scripts.asset_manager import AssetManager
    from scripts.duel.arena_art import FRAME_W, STAGE_H, STAGE_W, ArenaStage

    art = ArenaStage(0, AssetManager.get())
    assert art._clouds
    img = art._clouds[0][0]

    def painted(clouds):
        art._clouds = clouds
        out = pygame.Surface((STAGE_W, STAGE_H))
        art.render_background(out)
        return out

    clear = painted([])
    for x in (-img.get_width() // 2, STAGE_W - img.get_width() // 2):
        cloudy = painted([(img, x, 40, 0.0)])
        changed = [
            px for px in range(STAGE_W) for py in range(40, 60) if clear.get_at((px, py)) != cloudy.get_at((px, py))
        ]
        assert changed and FRAME_W <= min(changed) and max(changed) < STAGE_W - FRAME_W


def test_duel_keys_follow_the_campaign_and_shift_blocks():
    """The duel reads the campaign's key bindings (right mouse dashes there too) and
    blocks on Shift: the katana's parry swing, turned to the shuriken flying in."""
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    pygame.init()
    pygame.display.set_mode((960, 540))

    from scripts.duel.actions import ACT_DASH_RIGHT, ACT_SLASH_LEFT, ACT_SLASH_RIGHT
    from scripts.duel.duel_state import SCRIPTED_PROFILE, DuelGameState
    from scripts.settings import settings

    st = DuelGameState(profile=SCRIPTED_PROFILE, arena_id=0, showcase=False)
    f0, f1 = st.sim.fighters
    f0.x, f1.x = 100.0, 200.0
    f0.flip = False

    def key(k):
        st.handle([pygame.event.Event(pygame.KEYDOWN, key=k)])

    # Right mouse button dashes, as in every level
    st.handle([pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=(0, 0))])
    assert st._human_action() == (ACT_DASH_RIGHT, True)

    # A rebound campaign key moves the duel too
    bindings = settings.key_bindings["GameState"]
    old = bindings["dash"]
    try:
        bindings["dash"] = [pygame.K_f]
        key(pygame.K_f)
        assert st._human_action() == (ACT_DASH_RIGHT, True)
    finally:
        bindings["dash"] = old

    # Shift with nothing flying: the block faces the rival
    f0.flip = True  # looking away from the rival
    key(pygame.K_LSHIFT)
    assert st._human_action() == (ACT_SLASH_RIGHT, True)

    # A shuriken coming in from the left: the block turns to it
    f0.slash_cooldown = 0
    st.sim.projectiles = [DuelProjectile(owner=1, x=60.0, y=f0.y + 6, vx=3.0, vy=0.0)]
    key(pygame.K_RSHIFT)
    assert st._human_action() == (ACT_SLASH_LEFT, True)


def test_blades_ring_in_a_duel():
    from scripts.duel.duel_state import SCRIPTED_PROFILE, DuelGameState

    pygame.init()
    pygame.display.set_mode((960, 540))
    st = DuelGameState(profile=SCRIPTED_PROFILE, arena_id=0, showcase=False)
    heard = []
    st._play = lambda sfx, volume=1.0: heard.append(sfx)
    at = {"x": 100.0, "y": 80.0, "fid": 0, "dir": 1}
    st._consume_fx([("slash", at), ("throw", at), ("parry", {**at, "parry_count": 1}), ("clash", at), ("dash", at)])
    assert heard == ["sword", "throw", "blade", "blade", "dash"]

    # A hit on the player sounds different from a hit on the rival
    heard.clear()
    st._consume_fx([("hit", {**at, "victim": 0}), ("hit", {**at, "victim": 1})])
    assert heard == ["hurt", "hit"]
