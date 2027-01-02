"""Tests for the Camera Zoom viewport modes (decoupled from 640x360 HUD & physics)."""

from __future__ import annotations

import os
import types

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402
import pytest  # noqa: E402

from game import Game  # noqa: E402
from scripts.atmosphere import Atmosphere  # noqa: E402
from scripts.menu_demo import DemoGame  # noqa: E402
from scripts.multiplayer_state import MultiplayerGameState  # noqa: E402
from scripts.renderer import Renderer  # noqa: E402
from scripts.rng_service import RNGService  # noqa: E402
from scripts.settings import CAMERA_ZOOM_SIZES, CAMERA_ZOOMS, Settings, settings  # noqa: E402
from scripts.state_manager import GameState, OptionsState, PauseState  # noqa: E402
from scripts.transitions import Iris, far_radius, iris_center  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def pygame_init():
    pygame.init()
    yield


@pytest.fixture(autouse=True)
def isolate_camera_zoom(monkeypatch):
    """Prevent tests from writing data/settings.json and restore camera_zoom."""
    monkeypatch.setattr(settings, "flush", lambda *a, **k: None)
    orig = settings._camera_zoom
    monkeypatch.setattr(settings, "_camera_zoom", "classic")
    yield
    settings._camera_zoom = orig


def test_camera_zoom_setting_default_validation_and_persistence(tmp_path, monkeypatch):
    monkeypatch.setattr(Settings, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    s = Settings()
    assert s.camera_zoom == "close"
    assert CAMERA_ZOOMS == ("classic", "close", "closer")
    assert CAMERA_ZOOM_SIZES == {"classic": (640, 360), "close": (480, 270), "closer": (352, 198)}

    s.camera_zoom = "classic"
    assert s.camera_zoom == "classic"
    s.camera_zoom = "ultra_wide"  # unknown values ignored
    assert s.camera_zoom == "classic"

    reloaded = Settings()
    assert reloaded.camera_zoom == "classic"


def test_sync_camera_zoom_resizes_buffers_and_preserves_world_center(monkeypatch):
    g = Game(fullscreen=False, level=0)
    assert (g.BASE_W, g.BASE_H) == (640, 360)
    assert (g.view_w, g.view_h) == (640, 360)
    assert g.display.get_size() == (641, 361)
    assert g.display_2.get_size() == (641, 361)

    g.snap_camera()
    center_before = (g.scroll[0] + g.view_w / 2, g.scroll[1] + g.view_h / 2)

    monkeypatch.setattr(settings, "_camera_zoom", "close")
    assert g.sync_camera_zoom() is True
    assert (g.BASE_W, g.BASE_H) == (640, 360)
    assert (g.view_w, g.view_h) == (480, 270)
    assert g.display.get_size() == (481, 271)
    assert g.display_2.get_size() == (481, 271)
    # Screen center in world space must remain locked with zero jump
    center_after = (g.scroll[0] + g.view_w / 2, g.scroll[1] + g.view_h / 2)
    assert center_after == pytest.approx(center_before)

    # Second call with no change is a no-op
    assert g.sync_camera_zoom() is False

    # Switching back to classic restores 640x360 and preserves center again
    monkeypatch.setattr(settings, "_camera_zoom", "classic")
    assert g.sync_camera_zoom() is True
    assert (g.view_w, g.view_h) == (640, 360)
    assert g.display.get_size() == (641, 361)
    assert g.display_2.get_size() == (641, 361)
    center_back = (g.scroll[0] + g.view_w / 2, g.scroll[1] + g.view_h / 2)
    assert center_back == pytest.approx(center_before)


def test_classic_mode_preserves_direct_base_size_override():
    """External callers like tools/trailer.py overriding BASE_W/BASE_H still work in classic mode."""
    g = Game(fullscreen=False, level=0)
    g.BASE_W, g.BASE_H = 480, 270
    assert g.sync_camera_zoom() is True
    assert (g.view_w, g.view_h) == (480, 270)
    assert g.display.get_size() == (481, 271)


@pytest.mark.parametrize("zoom", ["close", "closer"])
def test_renderer_in_classic_and_zoomed_modes_for_open_and_lit_worlds(zoom, monkeypatch):
    window = pygame.Surface((1280, 720))
    w, h = CAMERA_ZOOM_SIZES[zoom]

    # Open world (sky: level 0) and lit worlds (cave: level 10, deep: level 25)
    for level in (0, 10, 25):
        g = Game(fullscreen=False, level=level)
        g.transition = 0
        r = Renderer(show_perf=False)

        monkeypatch.setattr(settings, "_camera_zoom", "classic")
        r.render(g, window)
        assert (g.view_w, g.view_h) == (640, 360)
        assert r._hud is not None and r._hud.get_size() == (640, 360)

        monkeypatch.setattr(settings, "_camera_zoom", zoom)
        r.render(g, window)
        assert (g.view_w, g.view_h) == (w, h)
        assert g.display.get_size() == (w + 1, h + 1)
        assert g.display_2.get_size() == (w + 1, h + 1)
        # HUD stays canonical 640x360 for crisp 2x scaling on 1280x720
        assert r._hud is not None and r._hud.get_size() == (640, 360)
        if g.atmosphere.owns_background:
            assert r._opaque is not None and r._opaque.get_size() == (w + 1, h + 1)


@pytest.mark.parametrize("style", ["classic", "calm"])
@pytest.mark.parametrize("zoom", CAMERA_ZOOMS)
def test_a_long_fall_keeps_the_ninja_in_the_middle(zoom, style, monkeypatch):
    monkeypatch.setattr(settings, "_camera_zoom", zoom)
    monkeypatch.setattr(settings, "_camera_style", style)
    g = Game(fullscreen=False, level=1)
    g.enemies.clear()  # (it would bounce off one it lands on)
    g.player.pos[1] -= 1200
    g.snap_camera()
    off = []  # px the ninja is below the middle
    while not g.player.collisions["down"]:
        g.player.air_time = 0  # it would die of the fall
        g.step()
        g.update_camera()
        off.append(g.player.rect().centery - g.scroll[1] - g.view_h / 2)
    assert len(off) > 200
    assert max(off) < 0.3 * g.view_h  # the ninja drops first, then the camera is with it
    assert all(abs(d) < 8 for d in off[100:])
    for _ in range(300):  # the landing: a small give, then still
        g.step()
        g.update_camera()
        off.append(g.player.rect().centery - g.scroll[1] - g.view_h / 2)
        assert abs(off[-1]) < 30
    assert abs(off[-1]) < 1


@pytest.mark.parametrize("zoom", CAMERA_ZOOMS)
def test_every_view_holds_the_boss_hall(zoom, monkeypatch):
    monkeypatch.setattr(settings, "_camera_zoom", zoom)
    g = Game(fullscreen=False, level=42)
    hall = g.boss.arena
    monkeypatch.setattr(type(g.boss), "camera", hall.center)
    for _ in range(300):
        g.update_camera()
    left, top = g.scroll
    assert left <= hall.left and hall.right <= left + g.view_w
    assert top <= hall.top + 2  # (the edge of its ceiling)
    assert (hall.bottom - top) / g.view_h < 0.82  # the floor stays clear of his health bar


def test_open_world_render_glows_aligns_with_zoomed_viewport():
    atmo = Atmosphere("background-mars.png")
    frame = pygame.Surface((1280, 720))
    frame.fill((60, 50, 40))

    # Light at world (120, 90) with scroll (0, 0) in 480x270 viewport ->
    # window coords = (120 * 1280/480, 90 * 720/270) = (320, 240).
    lights = [(120.0, 90.0, 24, (72, 232, 255), 0.6, 0.45)]
    atmo.render_glows(frame, (0.0, 0.0), lights, view_size=(480, 270))

    zoomed_hit = frame.get_at((320, 240))
    # Classic position (240, 180) is outside radius 24 * 2.667 (~64px): dist ~100px
    classic_pos = frame.get_at((240, 180))
    assert zoomed_hit.b > 40 + 40
    assert zoomed_hit.g > 50 + 30
    assert classic_pos == pygame.Color(60, 50, 40, 255)


def test_iris_centers_on_player_in_zoomed_mode(monkeypatch):
    monkeypatch.setattr(settings, "_camera_zoom", "close")
    g = Game(fullscreen=False, level=0)
    g.snap_camera()
    cx, cy = iris_center(g)
    assert cx == pytest.approx(240.0)
    assert cy == pytest.approx(135.0)
    assert far_radius(g, (cx, cy)) == pytest.approx(pygame.math.Vector2(240, 135).length() + 2)

    g.transition = -15
    frame = pygame.Surface((1280, 720))
    frame.fill((120, 180, 220))
    iris = Iris()
    assert iris.render(frame, g) is True
    assert iris._mask is not None and iris._mask.get_size() == (480, 270)
    # Center of window is uncovered (shows frame color), corner is black
    assert frame.get_at((640, 360))[:3] == (120, 180, 220)
    assert frame.get_at((0, 0))[:3] == (0, 0, 0)


def test_options_row_6_toggles_zoom_and_pause_menu_omits_it(monkeypatch):
    screen = pygame.Surface((1280, 720))

    # OptionsState row 6 toggles camera_zoom without shifting row 4 (camera_style)
    opts = OptionsState()
    opts.update(0.0)
    opts.render(screen)
    assert len(opts.widget.hit_rects) == 9
    assert settings.camera_zoom == "classic"

    opts.widget.selected_index = 6
    opts.handle_actions(["options_right"])
    assert settings.camera_zoom == "close"
    opts.update(0.0)
    assert "CLOSE" in opts.widget.options[6]

    opts.handle_actions(["options_right"])
    assert settings.camera_zoom == "closer"
    opts.handle_actions(["options_right"])
    assert settings.camera_zoom == "classic"

    # PauseState keeps only resume / restart / menu (no camera_zoom entry)
    gs = GameState(level=0)
    pause = PauseState()
    pause.on_enter(gs)
    assert "options.camera_zoom" not in pause.options_keys
    assert pause.options_keys == ["menu.resume", "menu.restart", "level_complete.menu"]


def test_demo_game_ignores_camera_zoom(monkeypatch):
    monkeypatch.setattr(settings, "_camera_zoom", "close")
    demo = DemoGame(0)
    assert demo.allow_camera_zoom is False
    assert (demo.view_w, demo.view_h) == (640, 360)
    assert demo.display.get_size() == (641, 361)
    assert demo.sync_camera_zoom() is False
    assert (demo.view_w, demo.view_h) == (640, 360)


def test_multiplayer_player_tags_align_with_zoomed_viewport(monkeypatch):
    monkeypatch.setattr(settings, "_camera_zoom", "close")
    mp = MultiplayerGameState.__new__(MultiplayerGameState)
    g = Game(fullscreen=False, level=0)
    g.scroll = [100.0, 50.0]
    remote = types.SimpleNamespace(
        id=2,
        mp_name="Rival",
        rect=lambda: pygame.Rect(220, 140, 8, 15),  # centerx=224, top=140
    )
    g.players = [remote]
    mp._game = g
    mp._my_player_id = 1
    mp._finished_players = set()

    recorded = []
    from scripts.ui import UI

    orig_draw = UI.draw_text_with_outline

    def _spy(surface, font, text, x, y, *a, **k):
        recorded.append((text, x, y))
        return orig_draw(surface, font, text, x, y, *a, **k)

    monkeypatch.setattr(UI, "draw_text_with_outline", _spy)
    surf = pygame.Surface((1280, 720))
    mp._render_player_tags(surf)
    assert len(recorded) == 1
    name, x, y = recorded[0]
    assert name == "Rival"
    # (224 - 100) * (1280 / 480) = 124 * 2.6667 = 330.67 -> 330
    # (140 - 50 - 10) * (720 / 270) = 80 * 2.6667 = 213.33 -> 213
    assert x == int((224 - 100) * (1280 / 480))
    assert y == int((140 - 50 - 10) * (720 / 270))


def test_physics_determinism_identical_across_zooms(monkeypatch):
    def simulate(zoom: str):
        monkeypatch.setattr(settings, "_camera_zoom", zoom)
        rng = RNGService.get()
        rng.seed(2026)
        g = Game(fullscreen=False, level=1)
        g.replay.ghost = None
        r = Renderer(show_perf=False)
        screen = pygame.Surface((1280, 720))
        for t in range(120):
            g.movement = [False, True]
            if t in (15, 55, 95):
                g.player.jump()
            if t == 30:
                g.player.dash()
            g.step()
            g.update_camera()
            if t % 10 == 0:
                r.render(g, screen)
        enemies = [(e.id, list(e.pos), list(e.velocity), e.action) for e in g.enemies]
        return (
            list(g.player.pos),
            list(g.player.velocity),
            g.player.lives,
            enemies,
            rng.get_state(),
        )

    assert simulate("classic") == simulate("close") == simulate("closer")
