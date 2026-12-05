"""Tests for the upgraded tick-based Timer, world popups, pixel-art HUD,
and ResultScreen-styled Pause / Options menus."""

from __future__ import annotations

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402

from game import Game  # noqa: E402
from scripts.hud import GameHUD  # noqa: E402
from scripts.renderer import Renderer  # noqa: E402
from scripts.rng_service import RNGService  # noqa: E402
from scripts.settings import settings  # noqa: E402
from scripts.state_manager import GameState, OptionsState, PauseState  # noqa: E402
from scripts.timer import Timer  # noqa: E402
from scripts.ui import UI  # noqa: E402
from scripts.world_feedback import AMBER, CYAN, GOLD, HEART_RED, PopupSystem  # noqa: E402


def test_timer_counts_simulation_ticks_and_formats_delta():
    pygame.init()
    t = Timer(level=0)
    t.best_times = {"0": {"time": 5000}}
    t.reset(0)
    assert t.elapsed_time == 0
    assert t.delta_ms == -5000
    assert Timer.format_delta(-3420) == "-03.42"
    assert Timer.format_delta(1850) == "+01.85"
    assert Timer.format_delta(64200) == "+1:04.20"

    for _ in range(60):
        t.update(0)
    assert t.ticks == 60
    assert t.elapsed_time == 1000
    assert t.text == "00:01.00"
    assert t.delta_ms == -4000


def test_timer_does_not_advance_during_hitstop():
    pygame.init()
    gs = GameState(level=0)
    g = gs.game
    gs.update(1 / 60)
    before = g.timer.elapsed_time
    g.hitstop = 5
    for _ in range(5):
        gs.update(1 / 60)
    assert g.timer.elapsed_time == before


def test_hud_causes_zero_ui_text_cache_churn_over_gameplay_frames():
    pygame.init()
    g = Game()
    g.load_level(0)
    g.level_card = None
    g.timer.best_time = 10_000
    g.timer.best_time_text = g.timer.format_time(10_000)
    hud = GameHUD()
    surf = pygame.Surface((g.BASE_W, g.BASE_H), pygame.SRCALPHA)

    # Warm up first frame
    g.timer.update(g.level)
    hud.render(g, surf)
    before = UI.get_text_cache_stats()

    for _ in range(120):
        g.timer.update(g.level)
        g.cm.coins += 1
        dirty = hud.render(g, surf)
        assert dirty is not None
        assert dirty.bottom < 100  # stays tightly in the top HUD band above perf overlay

    after = UI.get_text_cache_stats()
    assert after["misses"] == before["misses"]
    assert after["evictions"] == before["evictions"]


def test_hud_tracks_heart_damage_heal_and_coin_pop():
    pygame.init()
    g = Game()
    g.load_level(0)
    g.level_card = None
    hud = GameHUD()
    surf = pygame.Surface((g.BASE_W, g.BASE_H), pygame.SRCALPHA)

    g.player.lives = 3
    g.cm.coins = 10
    hud.render(g, surf)

    g.player.lives = 2
    hud.render(g, surf)
    assert hud._heart_shake > 0
    assert hud._lost_flash > 0

    g.player.lives = 3
    hud.render(g, surf)
    assert hud._heart_pop > 0

    g.cm.coins = 25
    hud.render(g, surf)
    assert hud._coin_pop > 0


def test_hud_renders_weapons_and_gear_badges(monkeypatch):
    pygame.init()
    monkeypatch.setattr(settings, "flush", lambda *a, **k: None)
    orig_w, orig_g = settings.selected_weapon, settings.selected_gear
    try:
        g = Game()
        g.load_level(0)
        g.level_card = None
        g.cm.gun = 1
        g.cm.ammo = 12
        g.cm.shield = 2
        g.cm.moon_boots = 1
        g.cm.sword = 1
        surf = pygame.Surface((g.BASE_W, g.BASE_H), pygame.SRCALPHA)
        hud = GameHUD()

        settings.selected_weapon = 1  # Gun
        settings.selected_gear = 1  # Shield
        g.player.shield_ready = False
        g.player.shield_rearm = 300
        g.player.dashing = 20
        dirty1 = hud.render(g, surf)
        assert dirty1 is not None and dirty1.bottom < 100

        settings.selected_weapon = 4  # Sword
        settings.selected_gear = 2  # Moon Boots
        dirty2 = hud.render(g, surf)
        assert dirty2 is not None and dirty2.bottom < 100
    finally:
        settings.selected_weapon = orig_w
        settings.selected_gear = orig_g


def test_world_popups_rise_fade_and_never_touch_rng():
    pygame.init()
    rng = RNGService.get()
    rng.seed(99)
    state_before = rng.get_state()

    popups = PopupSystem()
    popups.spawn("+1", (100, 100), GOLD)
    popups.spawn("+1", (101, 100), GOLD)  # close spawn should stack vertically
    popups.spawn("CHECKPOINT!", (140, 80), AMBER)
    popups.spawn("+1 LIFE", (160, 80), HEART_RED)
    popups.spawn("BLOCKED", (180, 80), CYAN)
    assert popups.items[1].y < popups.items[0].y

    surf = pygame.Surface((320, 180), pygame.SRCALPHA)
    y0 = popups.items[0].y
    for _ in range(10):
        popups.update()
        popups.render(surf, (0, 0))
    assert popups.items[0].y < y0
    assert rng.get_state() == state_before

    for _ in range(80):
        popups.update()
    assert popups.items == []


def test_collectables_and_renderer_emit_and_draw_popups():
    pygame.init()
    g = Game()
    g.load_level(1)
    assert g.popups.items == []
    if g.cm.coin_list:
        coin = g.cm.coin_list[0]
        g.cm.update(coin.rect)
        assert any(p.text == "+1" for p in g.popups.items)

    r = Renderer(show_perf=False)
    surf = pygame.Surface((g.BASE_W, g.BASE_H))
    r.render(g, surf)


def test_styled_pause_and_options_render_cleanly():
    pygame.init()
    screen = pygame.Surface((1280, 720))

    gs = GameState(level=1)
    pause = PauseState()
    pause.on_enter(gs)
    pause.update(1 / 60)
    pause.render(screen)
    assert len(pause.widget.hit_rects) == len(pause.options_keys)

    opts = OptionsState()
    opts.update(1 / 60)
    opts.render(screen)
    assert len(opts.widget.hit_rects) == 7
