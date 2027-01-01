"""Fullscreen: a saved setting, toggled from Options, GPU-scaled at 1280x720."""

import json
import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402

from scripts.displayManager import WINDOW_SIZE, apply_window_mode, vsync_enabled  # noqa: E402
from scripts.settings import Settings, settings  # noqa: E402


def test_fullscreen_is_saved_and_loaded(tmp_path):
    path = tmp_path / "settings.json"
    s = Settings()
    s.SETTINGS_FILE = str(path)
    s._fullscreen = False
    s.fullscreen = True

    assert json.loads(path.read_text())["fullscreen"] is True
    loaded = Settings()
    loaded.SETTINGS_FILE = str(path)
    loaded.load_settings()
    assert loaded.fullscreen is True


def test_window_mode_keeps_the_game_surface():
    pygame.init()
    window = apply_window_mode(False)
    assert window.get_size() == WINDOW_SIZE
    assert not window.get_flags() & pygame.FULLSCREEN

    full = apply_window_mode(True)
    assert full.get_size() == WINDOW_SIZE  # the GPU scales it to the screen
    assert full.get_flags() & pygame.FULLSCREEN

    assert apply_window_mode(False).get_size() == WINDOW_SIZE


def test_options_entry_toggles_fullscreen(monkeypatch):
    from scripts.state_manager import OptionsState

    pygame.init()
    apply_window_mode(False)
    monkeypatch.setattr(settings, "_fullscreen", False)
    monkeypatch.setattr(settings, "flush", lambda: None)  # keep the real settings file
    state = OptionsState()
    state.update(0)
    entry = next(i for i, text in enumerate(state.widget.options) if text.startswith("Fullscreen"))
    state.widget.selected_index = entry

    state.handle_actions(["options_right"])
    state.update(0)

    assert settings.fullscreen is True
    assert state.widget.options[entry].startswith("Fullscreen: ON")


def test_menu_renders_backdrop_cleanly_on_srcalpha_surface():
    """On macOS a non-SCALED window carries SRCALPHA with alpha 0. Rendering
    MenuState through StateManager must keep the live playback visible instead
    of letting the scrim overwrite the left side in solid blue and wipe the
    right side to black."""
    from scripts import menu_demo
    from scripts.state_manager import MenuState, StateManager

    pygame.init()
    apply_window_mode(False)
    menu_demo.reset()
    # The islands, not a world picked at random: water moves between two draws
    menu_demo._DEMO = menu_demo.MenuDemo(menu_demo.clip_pool())
    sm = StateManager()
    ms = MenuState()
    sm.set(ms)
    for _ in range(35):  # past the initial fade-in
        sm.update(1 / 60)

    target = pygame.Surface(WINDOW_SIZE, pygame.SRCALPHA)
    target.fill((0, 0, 0, 0))
    sm.render(target)

    # Compare against an opaque reference surface: RGB on the right side (live
    # playback) and under the fading scrim must match (within 1-2 LSB between
    # 24-bit and 32-bit SDL blitters).
    ref = pygame.Surface(WINDOW_SIZE)
    ms.render(ref)
    for pt in ((700, 360), (960, 360), (1100, 200)):
        got = target.get_at(pt)[:3]
        exp = ref.get_at(pt)[:3]
        assert max(abs(a - b) for a, b in zip(got, exp)) <= 2, (pt, got, exp)
    menu_demo.reset()


def test_apply_window_mode_requests_vsync_and_falls_back(monkeypatch):
    pygame.init()
    calls = []
    real_set_mode = pygame.display.set_mode

    def fake_ok(size, flags=0, depth=0, display=0, vsync=0):
        calls.append((size, flags, vsync))
        return real_set_mode(size, flags, depth, display, vsync)

    monkeypatch.setattr(pygame.display, "set_mode", fake_ok)
    apply_window_mode(False)
    assert calls[-1] == (WINDOW_SIZE, pygame.SCALED, 1)
    assert vsync_enabled() is True

    apply_window_mode(True)
    assert calls[-1] == (WINDOW_SIZE, pygame.SCALED | pygame.FULLSCREEN, 1)
    assert vsync_enabled() is True

    # Driver rejects vsync=1: falls back cleanly to vsync=0 and reports vsync_enabled() == False
    calls.clear()

    def fake_no_vsync(size, flags=0, depth=0, display=0, vsync=0):
        calls.append((size, flags, vsync))
        if vsync:
            raise pygame.error("vsync not supported")
        return real_set_mode(size, flags, depth, display, 0)

    monkeypatch.setattr(pygame.display, "set_mode", fake_no_vsync)
    apply_window_mode(False)
    assert calls == [(WINDOW_SIZE, pygame.SCALED, 1), (WINDOW_SIZE, pygame.SCALED, 0)]
    assert vsync_enabled() is False
