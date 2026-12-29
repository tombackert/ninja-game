"""Unit tests for the WebAssembly / itch.io runtime bridge, UI hooks and staging."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
import sys
import types
from types import SimpleNamespace

import pygame
import pytest

from scripts import map_format, web_runtime
from scripts.level_info import campaign_order


class _FakeStorage:
    def __init__(self, initial: dict[str, str] | None = None, *, fail: bool = False) -> None:
        self.data: dict[str, str] = dict(initial or {})
        self.fail = fail

    def getItem(self, key: str):
        if self.fail:
            raise RuntimeError("SecurityError: storage blocked")
        return self.data.get(key)

    def setItem(self, key: str, value: str) -> None:
        if self.fail:
            raise RuntimeError("SecurityError: storage blocked")
        self.data[key] = value


class _FakeWindow:
    def __init__(self, storage: _FakeStorage | None = None, referrer: str = "") -> None:
        self.localStorage = storage
        self.document = SimpleNamespace(referrer=referrer)
        self.opened: list[str] = []
        setattr(self, "__ninjaOpen", self.opened.append)  # (written out, a class would change the name)


def test_web_storage_roundtrip_and_blocked_iframe(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    storage = _FakeStorage()
    win = _FakeWindow(storage=storage)
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: win)

    save_file = tmp_path / "data" / "settings.json"
    rel = "data/settings.json"
    payload = json.dumps({"music_volume": 0.5, "sound_volume": 0.7})
    assert web_runtime.sync_web_file(rel, payload) is True
    assert storage.data[f"{web_runtime.STORAGE_PREFIX}{rel}"] == payload

    monkeypatch.chdir(tmp_path)
    restored = web_runtime.restore_web_storage((rel,))
    assert restored == 1
    assert json.loads(save_file.read_text(encoding="utf-8")) == {"music_volume": 0.5, "sound_volume": 0.7}

    # Blocked localStorage (private / sandboxed iframe) must degrade silently
    win_blocked = _FakeWindow(storage=_FakeStorage(fail=True))
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: win_blocked)
    assert web_runtime.sync_web_file(rel, payload) is False
    assert web_runtime.restore_web_storage((rel,)) == 0


def test_feedback_and_open_url_modes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(web_runtime, "ITCH_URL", "")
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: None)
    assert web_runtime.feedback_url() == web_runtime.DISCUSSIONS_URL
    assert web_runtime.desktop_download_url() == web_runtime.RELEASES_URL

    # When embedded on itch.io, document.referrer provides the itch page automatically
    win = _FakeWindow(referrer="https://demo.itch.io/ninja-game?utm=1#top")
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: win)
    assert web_runtime.feedback_url() == "https://demo.itch.io/ninja-game"

    # Explicit ITCH_URL takes precedence over referrer
    monkeypatch.setattr(web_runtime, "ITCH_URL", "https://tombackert.itch.io/ninja-game")
    assert web_runtime.feedback_url() == "https://tombackert.itch.io/ninja-game"
    assert web_runtime.desktop_download_url() == web_runtime.RELEASES_URL

    assert web_runtime.open_url(web_runtime.GITHUB_URL) is True
    assert win.opened == [web_runtime.GITHUB_URL]


def _button(kind: int, pos: tuple[int, int], button: int = 1) -> pygame.event.Event:
    return pygame.event.Event(kind, {"button": button, "pos": pos})


def test_menu_and_options_adapt_on_web(monkeypatch: pytest.MonkeyPatch) -> None:
    os.environ["NINJA_GAME_TESTING"] = "1"
    pygame.init()
    surf = pygame.Surface((1280, 720))

    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    opened: list[str] = []
    monkeypatch.setattr(web_runtime, "open_url", lambda url: opened.append(url) or True)

    from scripts.state_manager import MenuState, OptionsState

    menu = MenuState()
    assert "menu.quit" not in menu.options_keys
    assert "menu.multiplayer" in menu.options_keys
    assert "menu.duel" in menu.options_keys

    menu.render(surf)
    assert len(menu._link_hits) == 3  # What's new + Rate & Feedback + Open Source on GitHub
    rect, url = menu._link_hits[0]
    menu.handle([_button(pygame.MOUSEBUTTONDOWN, rect.center)])
    assert opened == []
    menu.handle([_button(pygame.MOUSEBUTTONUP, rect.center)])
    assert opened == [url]

    opts = OptionsState()
    prev_fs = opts.settings.fullscreen
    opts.widget.selected_index = 5  # Fullscreen row
    opts.handle_actions(["options_right"])
    assert opts.settings.fullscreen == prev_fs
    assert opts._option_rows()[5]["text"] == "BROWSER"


def test_web_multiplayer_info_state(monkeypatch: pytest.MonkeyPatch) -> None:
    os.environ["NINJA_GAME_TESTING"] = "1"
    pygame.init()
    surf = pygame.Surface((1280, 720))

    opened: list[str] = []
    monkeypatch.setattr(web_runtime, "open_url", lambda url: opened.append(url) or True)

    from scripts.input_router import InputRouter
    from scripts.state_manager import WebMultiplayerInfoState

    router = InputRouter()
    assert router.actions_for(pygame.K_ESCAPE, "WebMultiplayerInfoState") == ["menu_quit"]
    assert router.actions_for(pygame.K_DOWN, "WebMultiplayerInfoState") == ["menu_down"]

    st = WebMultiplayerInfoState()
    st.render(surf)
    assert len(st.widget.hit_rects) == 3

    # Row 0: Desktop download
    st.handle_actions(["menu_select"])
    st.update(1 / 60)
    assert opened[-1] == web_runtime.desktop_download_url()

    # Row 1: GitHub repo
    st.handle_actions(["menu_down", "menu_select"])
    st.update(1 / 60)
    assert opened[-1] == web_runtime.GITHUB_URL

    # Row 2: Back
    st.handle_actions(["menu_down", "menu_select"])
    st.update(1 / 60)
    assert st.request_back is True


def test_decode_worker_synchronous_on_web(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.audio_service import _DecodeWorker

    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    worker = _DecodeWorker()
    ran: list[str] = []
    worker.submit(lambda: ran.append("ok"))
    assert ran == ["ok"]
    assert worker._started is False


def test_build_web_staging_filters_bloat(tmp_path: Path) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "ninja_build_web", Path(__file__).resolve().parent.parent / "packaging" / "build_web.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    stage = tmp_path / "stage"
    mod.stage_project(stage, optimize=False, itch_url="https://example.itch.io/ninja-game")

    assert (stage / "main.py").is_file()
    main_txt = (stage / "main.py").read_text(encoding="utf-8")
    assert '"pygame-ce"' in main_txt
    assert '"numpy"' in main_txt
    assert "https://example.itch.io/ninja-game" in (stage / "scripts" / "web_runtime.py").read_text(encoding="utf-8")

    # Dev / legacy bloat excluded
    for excluded in ("saves", "replays", "netlogs", "deaths", "maps-old", "music.wav"):
        assert not (stage / "data" / excluded).exists()
    assert not (stage / "data" / "music" / "music_0.wav").exists()
    assert not (stage / "data" / "sfx" / "ambience.wav").exists()
    assert not (stage / "data" / "models" / "route_combat_generalist.npz").exists()

    # Every map of the campaign + both Shadow Duel RL models included
    maps = list((stage / "data" / "maps").glob("*.json"))
    assert len(maps) == len(campaign_order())
    assert (stage / "data" / "models" / "shadow_duel_apprentice.npz").is_file()
    assert (stage / "data" / "models" / "shadow_duel_v3.npz").is_file()


def test_every_level_finds_its_music_in_the_browser() -> None:
    """pygbag packs the scripts with every `.wav"` written as `.ogg"`; the maps stay as they are."""
    root = Path(__file__).resolve().parent.parent
    source = (root / "scripts" / "audio_service.py").read_text(encoding="utf-8")
    packed = types.ModuleType("packed_audio_service")
    sys.modules[packed.__name__] = packed  # (its dataclasses look themselves up there)
    try:
        exec(compile(source.replace('.wav"', '.ogg"'), "packed_audio_service.py", "exec"), packed.__dict__)
    finally:
        del sys.modules[packed.__name__]
    for path in (root / "data" / "maps").glob("*.json"):
        meta = map_format.load_meta(str(path))
        track = packed.music_for(meta, level=path.stem)
        assert track.endswith(".ogg") and (root / track).is_file(), (path.name, track)


def test_web_fast_renderer_and_page_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    os.environ["NINJA_GAME_TESTING"] = "1"
    pygame.init()
    monkeypatch.setattr(web_runtime, "is_web", lambda: True)

    # Background tab detection
    hidden_win = SimpleNamespace(document=SimpleNamespace(hidden=True))
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: hidden_win)
    assert web_runtime.is_page_hidden() is True

    # Web fast-path open-world composition (game-res compose + direct scale into 32-bit canvas)
    from game import Game
    from scripts.renderer import Renderer

    g = Game(fullscreen=False, level=0)
    assert g.atmosphere is not None and g.atmosphere.owns_background is True
    r = Renderer(show_perf=False)
    canvas = pygame.Surface((1280, 720), 0, 32)
    r.render(g, canvas)
    # Also test shaken frame (switches to offscreen _frame buffer safely)
    g.screenshake = 8
    r.render(g, canvas)
    # Clean menu-demo render uses direct-target path cleanly too
    g.screenshake = 0
    r.render(g, canvas, clean=True)


def test_web_menu_demo_realtime_catchup(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts import menu_demo
    from scripts.state_manager import State, StateManager

    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    ticks = 0

    def _fake_tick() -> None:
        nonlocal ticks
        ticks += 1

    monkeypatch.setattr(menu_demo, "tick", _fake_tick)

    class _MenuStub(State):
        living_backdrop = True
        name = "MenuStub"

    sm = StateManager()
    sm.set(_MenuStub())
    # 30 FPS (34 ms frame) advances 2 ticks; 60 FPS (16.7 ms x 60) advances 60 ticks (exact 1x speed)
    sm.update(0.034)
    assert ticks == 2
    ticks = 0
    sm._demo_accum = 0.0
    for _ in range(60):
        sm.update(1.0 / 60.0)
    assert ticks == 60


def test_runtime_capabilities_desktop_vs_web(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(web_runtime, "is_web", lambda: False)
    desk = web_runtime.capabilities()
    assert desk.can_quit is True
    assert desk.can_toggle_fullscreen is True
    assert desk.fullscreen_locked_label is None
    assert desk.supports_scaled_display is True
    assert desk.supports_udp_multiplayer is True
    assert desk.supports_background_threads is True
    assert desk.supports_dual_layer_music is True
    assert desk.supports_death_log is True
    assert desk.accepts_cli_args is True
    assert desk.async_frame_pacing is False
    assert desk.direct_target_present is False
    assert desk.compose_world_at_game_res is False
    assert desk.direct_world_upscale is False
    assert desk.demo_realtime_catchup is False
    assert desk.mask_outline is False
    assert desk.gpu_renderer is True
    assert desk.menu_preload_budget_ms == 3.5
    assert desk.default_music_volume == 0.0
    assert desk.default_sound_volume == 0.0
    assert desk.show_feedback_link is False

    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    web = web_runtime.capabilities()
    assert web.can_quit is False
    assert web.can_toggle_fullscreen is False
    assert web.fullscreen_locked_label == "BROWSER"
    assert web.supports_scaled_display is False
    assert web.supports_udp_multiplayer is False
    assert web.supports_background_threads is False
    assert web.supports_dual_layer_music is False
    assert web.supports_death_log is False
    assert web.accepts_cli_args is False
    assert web.async_frame_pacing is True
    assert web.direct_target_present is True
    assert web.compose_world_at_game_res is True
    assert web.direct_world_upscale is True
    assert web.demo_realtime_catchup is True
    assert web.mask_outline is True
    assert web.gpu_renderer is True
    assert web.menu_preload_budget_ms == 2.0
    assert web.default_music_volume == web_runtime.WEB_DEFAULT_MUSIC_VOLUME
    assert web.default_sound_volume == web_runtime.WEB_DEFAULT_SOUND_VOLUME
    assert web.show_feedback_link is True


def test_async_frame_pacer_locks_to_raf_and_skips_120hz(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    # 1. 60 Hz rAF with Safari 1 ms quantization (15-18 ms): 1 yield/frame, always sleep(0)
    now = [10.0]
    raf_steps = iter([0.016, 0.017, 0.015, 0.018, 0.016])
    sleeps: list[float] = []

    async def _fake_raf_60(delay: float) -> None:
        sleeps.append(delay)
        now[0] += next(raf_steps)

    monkeypatch.setattr(asyncio, "sleep", _fake_raf_60)
    pacer = web_runtime.AsyncFramePacer(fps=60.0, max_dt=0.05, clock=lambda: now[0])
    dts = [asyncio.run(pacer.tick()) for _ in range(5)]
    assert sleeps == [0, 0, 0, 0, 0]  # pure rAF lock, never timer-based sleep
    assert dts == pytest.approx([0.016, 0.017, 0.015, 0.018, 0.016])

    # 2. 120 Hz ProMotion rAF (8.33 ms): skips every other VBlank via 2x sleep(0) -> 60 Hz
    now[0] = 20.0
    sleeps.clear()

    async def _fake_raf_120(delay: float) -> None:
        sleeps.append(delay)
        now[0] += 1.0 / 120.0

    monkeypatch.setattr(asyncio, "sleep", _fake_raf_120)
    pacer120 = web_runtime.AsyncFramePacer(fps=60.0, max_dt=0.05, clock=lambda: now[0])
    dt_120 = asyncio.run(pacer120.tick())
    assert sleeps == [0, 0]
    assert dt_120 == pytest.approx(1.0 / 60.0)

    # 3. Long hitch: single sleep(0) and clamps dt to max_dt
    sleeps.clear()
    now[0] += 0.5
    dt_hitch = asyncio.run(pacer120.tick())
    assert sleeps == [0]
    assert dt_hitch == pytest.approx(0.05)

    # 4. Reset re-anchors cleanly after hidden tab
    sleeps.clear()
    now[0] += 5.0
    pacer120.reset()
    dt_reset = asyncio.run(pacer120.tick())
    assert sleeps == [0, 0]
    assert dt_reset == pytest.approx(1.0 / 60.0)

    # 5. 144 Hz display (6.94 ms rAF) and fast 4.3 ms sub-frame timer wakeups both lock
    #    to exact 60.0 Hz over 1 s instead of drifting to 72-76 FPS.
    for step in (1.0 / 144.0, 0.0043):
        now[0] = 100.0
        t0 = now[0]

        async def _fake_fast(delay: float, dt_step: float = step) -> None:
            now[0] += dt_step

        monkeypatch.setattr(asyncio, "sleep", _fake_fast)
        p = web_runtime.AsyncFramePacer(fps=60.0, max_dt=0.05, clock=lambda: now[0])
        for _ in range(60):
            asyncio.run(p.tick())
        elapsed = now[0] - t0
        assert elapsed == pytest.approx(1.0, abs=step)


def test_a_link_opens_when_it_is_pressed_and_released(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.menu_theme import LinkClicks

    opened: list[str] = []
    monkeypatch.setattr(web_runtime, "open_url", lambda url: opened.append(url) or True)
    hits = [(pygame.Rect(10, 20, 100, 24), "https://a.example"), (pygame.Rect(120, 20, 100, 24), "https://b.example")]
    clicks = LinkClicks()
    down, up = pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP

    # A swipe that leaves the game: the page moves the finger off the picture, then lifts it
    assert clicks.process([_button(down, (50, 30))], hits) is None
    assert clicks.process([_button(up, (-1, 30))], hits) is None
    # Onto a link from elsewhere, onto another link, and with the right button
    assert clicks.process([_button(down, (0, 0)), _button(up, (50, 30))], hits) is None
    assert clicks.process([_button(down, (50, 30)), _button(up, (150, 30))], hits) is None
    assert clicks.process([_button(down, (50, 30), 3), _button(up, (50, 30), 3)], hits) is None
    assert opened == []

    assert clicks.process([_button(down, (50, 30))], hits) is None  # pressed in one frame,
    assert clicks.process([_button(up, (52, 28))], hits) == "https://a.example"  # released in another
    assert clicks.process([_button(up, (52, 28))], hits) is None
    assert opened == ["https://a.example"]


def test_menu_quit_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.state_manager import MenuState, OptionsState

    os.environ["NINJA_GAME_TESTING"] = "1"
    pygame.init()
    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    menu = MenuState()
    menu.handle_actions(["menu_quit"])
    assert menu.quit_requested is False

    opts = OptionsState()
    opts._refresh_options()
    assert "BROWSER" in opts.widget.options[5]
    assert opts._option_rows()[5]["active"] is False


def test_web_background_has_no_subpixel_sawtooth_jitter(monkeypatch: pytest.MonkeyPatch) -> None:
    """When direct_world_upscale omits (-ox, -oy), background must not add +frac(scroll)."""
    from scripts.atmosphere import Atmosphere

    pygame.init()
    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    atmo = Atmosphere("background-big.png")
    assert atmo.owns_background is True
    assert atmo._compensate_subpixel is False

    # Use a distinct synthetic background + fill so any 1px shift is immediately visible
    atmo._ensure()
    bg = pygame.Surface((480, 270))
    for x in range(480):
        bg.fill((x % 256, 80, 160), (x, 0, 1, 270))
    atmo._bg = bg
    atmo._bg_fill = (255, 0, 255)
    atmo._layers = []

    out_lo = pygame.Surface((481, 271))
    out_hi = pygame.Surface((481, 271))
    atmo.render_bg_and_layers(out_lo, (10.1, 20.1))
    atmo.render_bg_and_layers(out_hi, (10.9, 20.9))
    # Crossing .5 must NOT shift the static background right by 1 game pixel
    assert out_lo.get_at((0, 0)) == (0, 80, 160, 255)
    assert out_hi.get_at((0, 0)) == (0, 80, 160, 255)
    assert out_lo.get_at((5, 5)) == out_hi.get_at((5, 5))

    # Desktop lit worlds still enable sub-pixel compensation to match (-ox, -oy)
    monkeypatch.setattr(web_runtime, "is_web", lambda: False)
    atmo_desk = Atmosphere("cave.png")
    assert atmo_desk._compensate_subpixel is True


def test_web_page_closing_and_audio_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.audio_service import AudioService

    monkeypatch.setattr(web_runtime, "is_web", lambda: False)
    assert web_runtime.is_page_closing() is False

    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: SimpleNamespace())
    assert web_runtime.is_page_closing() is False

    monkeypatch.setattr(web_runtime, "_browser_window", lambda: SimpleNamespace(__ninjaPageClosing=True))
    assert web_runtime.is_page_closing() is True

    calls: list[str] = []
    monkeypatch.setattr(pygame.mixer, "get_init", lambda: (44100, -16, 2))
    monkeypatch.setattr(pygame.mixer, "pause", lambda: calls.append("mixer.pause"))
    monkeypatch.setattr(pygame.mixer, "unpause", lambda: calls.append("mixer.unpause"))
    monkeypatch.setattr(pygame.mixer, "stop", lambda: calls.append("mixer.stop"))
    monkeypatch.setattr(pygame.mixer.music, "pause", lambda: calls.append("music.pause"))
    monkeypatch.setattr(pygame.mixer.music, "unpause", lambda: calls.append("music.unpause"))
    monkeypatch.setattr(pygame.mixer.music, "stop", lambda: calls.append("music.stop"))

    audio = AudioService.get()
    audio.set_paused(True)
    audio.set_paused(False)
    audio.shutdown()

    assert calls == [
        "mixer.pause",
        "music.pause",
        "mixer.unpause",
        "music.unpause",
        "music.stop",
        "mixer.stop",
    ]

    tmpl = (Path(__file__).resolve().parent.parent / "packaging" / "web.tmpl").read_text(encoding="utf-8")
    for token in (
        "initAudioLifecycle",
        "visibilitychange",
        "pagehide",
        "beforeunload",
        "__ninjaPageClosing",
        "NotAllowedError",
        "unlockAudioOnGesture",
        "unhandledrejection",
    ):
        assert token in tmpl

    build_web = (Path(__file__).resolve().parent.parent / "packaging" / "build_web.py").read_text(encoding="utf-8")
    assert '"--can_close",\n        "1",' in build_web


def test_a_page_of_another_release_is_loaded_anew(monkeypatch: pytest.MonkeyPatch) -> None:
    scripts: list[str] = []
    page = SimpleNamespace(eval=scripts.append)
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: page)

    assert web_runtime.refresh_page()  # up to v3.7.4 the page did not say what it is
    page.__dict__["__ninjaVersion"] = "3.7.3"
    assert web_runtime.refresh_page()
    assert len(scripts) == 2
    assert "location.reload()" in scripts[0] and f'=== "{web_runtime.VERSION}"' in scripts[0]  # once per release
    asked = re.search(r"matchAll\(/(.+)/g\)", scripts[0]).group(1)  # the page's own files, whichever it has
    tmpl = (Path(__file__).resolve().parent.parent / "packaging" / "web.tmpl").read_text(encoding="utf-8")
    assert "touch_controls.js" in re.findall(asked, tmpl)

    page.__dict__["__ninjaVersion"] = web_runtime.VERSION
    assert not web_runtime.refresh_page()
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: None)
    assert not web_runtime.refresh_page()
    assert len(scripts) == 2


def test_the_page_plays_the_music(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.audio_service import AudioService

    calls: list[tuple] = []
    player = SimpleNamespace(
        **{name: lambda *args, name=name: calls.append((name, *args)) for name in ("play", "stop", "pause", "unpause")},
        volume=lambda v: calls.append(("volume", v)),
    )
    page = SimpleNamespace()  # whichever: the game brings the player along

    def run(script: str) -> None:
        assert "window.__ninjaMusic = {" in script and "new AudioContext()" in script
        page.__dict__["__ninjaMusic"] = player

    page.eval = run
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: page)
    monkeypatch.setattr(pygame.mixer, "music", pygame.mixer.music)  # (put back after the test)
    monkeypatch.setattr(AudioService, "_instance", None)
    audio = AudioService.get()
    assert isinstance(pygame.mixer.music, web_runtime.PageMusic)

    audio.play_music("data/music/music_menu.ogg", fade_ms=500)
    assert ("play", os.path.abspath("data/music/music_menu.ogg"), 500) in calls
    calls.clear()
    audio.play_music("data/music/music_menu.ogg")  # it plays already
    assert calls == []
    audio.set_paused(True)
    audio.set_paused(False)
    audio.stop_music()
    assert calls == [("pause",), ("unpause",), ("stop",)]
    assert not pygame.mixer.music.get_busy()
    pygame.mixer.music.unload()  # pygbag's pygame.quit calls it: without it every closed page left a crash report

    calls.clear()
    pygame.mixer.music.set_volume(0.25)
    pygame.mixer.music.set_volume(0.25)
    assert calls == [("volume", 0.25)]
    assert pygame.mixer.music.get_volume() == 0.25


def test_desktop_keeps_the_music_of_pygame(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: None)
    assert web_runtime.page_music() is None


def test_web_arrow_key_normalization_and_template_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    pygame.init()
    # On desktop, keypad events pass through untouched (no-op)
    monkeypatch.setattr(web_runtime, "is_web", lambda: False)
    desktop_ev = [pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_KP8, "unicode": "", "mod": 0})]
    assert web_runtime.normalize_web_key_events(desktop_ev) is desktop_ev
    assert desktop_ev[0].key == pygame.K_KP8

    # On web, Safari/Emscripten misclassified arrow keys (KP8/2/4/6 with empty unicode)
    # remap back to standard arrow keys for both KEYDOWN and KEYUP
    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    pairs = [
        (pygame.K_KP8, pygame.K_UP),
        (pygame.K_KP2, pygame.K_DOWN),
        (pygame.K_KP4, pygame.K_LEFT),
        (pygame.K_KP6, pygame.K_RIGHT),
    ]
    for kp_key, arrow_key in pairs:
        raw = [
            pygame.event.Event(pygame.KEYDOWN, {"key": kp_key, "unicode": "", "mod": 0}),
            pygame.event.Event(pygame.KEYUP, {"key": kp_key, "unicode": "", "mod": 0}),
        ]
        norm = web_runtime.normalize_web_key_events(raw)
        assert [(e.type, e.key) for e in norm] == [
            (pygame.KEYDOWN, arrow_key),
            (pygame.KEYUP, arrow_key),
        ]

    # Actual numeric keypad typing (non-empty unicode) and regular keys stay untouched
    typed = [
        pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_KP8, "unicode": "8", "mod": 0}),
        pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_w, "unicode": "w", "mod": 0}),
    ]
    out = web_runtime.normalize_web_key_events(typed)
    assert out is typed
    assert [e.key for e in out] == [pygame.K_KP8, pygame.K_w]

    # Web template normalizes Safari arrow location, prevents iframe scroll, and focuses canvas
    tmpl = (Path(__file__).resolve().parent.parent / "packaging" / "web.tmpl").read_text(encoding="utf-8")
    for token in (
        "initInputLifecycle",
        "KeyboardEvent.prototype",
        "ArrowUp",
        "ArrowDown",
        "ArrowLeft",
        "ArrowRight",
        "preventDefault",
        "preventScroll",
        "__ninjaFocusCanvas",
        "initGamepadBridge",
        "__ninjaPollGamepads",
        "gamepadconnected",
        "navigator.getGamepads",
    ):
        assert token in tmpl


def test_latency_probe_only_when_the_page_installs_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: None)
    assert web_runtime.latency_probe() is None  # desktop

    monkeypatch.setattr(web_runtime, "_browser_window", lambda: SimpleNamespace())
    assert web_runtime.latency_probe() is None  # page opened without ?latency

    probe = SimpleNamespace(poll=lambda n: None, flip=lambda *a: None)
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: SimpleNamespace(__ninjaLatency=probe))
    assert web_runtime.latency_probe() is probe

    tmpl = (Path(__file__).resolve().parent.parent / "packaging" / "web.tmpl").read_text(encoding="utf-8")
    for token in ("initLatencyProbe", "__ninjaLatency", "ninja_game_v1:latency", "P.summary", "P.poll", "P.flip"):
        assert token in tmpl


def test_poll_web_gamepads_bridge_and_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    # Desktop / no browser window -> empty list
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: None)
    assert web_runtime.poll_web_gamepads() == []

    # Fast-path idle string "" from __ninjaPollGamepads -> empty list
    idle_win = SimpleNamespace(__ninjaPollGamepads=lambda: "")
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: idle_win)
    assert web_runtime.poll_web_gamepads() == []

    # JSON snapshot from __ninjaPollGamepads
    payload = [{"i": 0, "id": "DualSense Wireless Controller", "m": "standard", "p": 1, "v": [1], "a": [0.5, 0.0]}]
    active_win = SimpleNamespace(__ninjaPollGamepads=lambda: json.dumps(payload))
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: active_win)
    assert web_runtime.poll_web_gamepads() == payload

    # Direct navigator.getGamepads() fallback when __ninjaPollGamepads is absent
    btn0 = SimpleNamespace(pressed=True, value=1.0)
    btn1 = SimpleNamespace(pressed=False, value=0.0)
    fake_gp = SimpleNamespace(
        index=0,
        id="DualSense Wireless Controller",
        mapping="standard",
        connected=True,
        buttons=[btn0, btn1],
        axes=[-0.75, 0.0],
    )
    fallback_win = SimpleNamespace(navigator=SimpleNamespace(getGamepads=lambda: [fake_gp, None]))
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: fallback_win)
    assert web_runtime.poll_web_gamepads() == [
        {
            "i": 0,
            "id": "DualSense Wireless Controller",
            "m": "standard",
            "p": 1,
            "v": [1.0, 0.0],
            "a": [-0.75, 0.0],
        }
    ]

    # SecurityError / blocked iframe degrades cleanly to []
    def _blocked():
        raise RuntimeError("SecurityError")

    blocked_win = SimpleNamespace(navigator=SimpleNamespace(getGamepads=_blocked))
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: blocked_win)
    assert web_runtime.poll_web_gamepads() == []


def test_web_loading_screen_assets_match_the_template() -> None:
    import importlib.util
    import re

    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("ninja_build_web", root / "packaging" / "build_web.py")
    assert spec is not None and spec.loader is not None
    build_web = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build_web)

    # The build ships exactly the files the page asks for
    tmpl = (root / "packaging" / "web.tmpl").read_text(encoding="utf-8")
    assert set(re.findall(r"loading_\w+\.\w+", tmpl)) == set(build_web.LOADING_ASSETS)
    assert all(src.is_file() for src in build_web.LOADING_ASSETS.values())

    # The strip shows the game's run frames
    strip = pygame.image.load(build_web.LOADING_ASSETS["loading_ninja.png"])
    run_dir = root / "data" / "images_hd" / "entities" / "player" / "default" / "run"
    frames = [pygame.image.load(run_dir / f"{i}.png") for i in range(len(list(run_dir.glob("*.png"))))]
    w, h = frames[0].get_size()
    assert strip.get_size() == (w * len(frames), h)
    assert f"steps({len(frames)})" in tmpl
    for i, frame in enumerate(frames):
        for x in range(w):
            for y in range(h):
                color, got = frame.get_at((x, y)), strip.get_at((i * w + x, y))
                if color.a == 0:
                    assert got.a == 0
                else:
                    assert got == color

    # The page leaves it to the game to say when the screen can fade out
    assert "window.__ninjaLoaded = function" in tmpl
    assert "platform.window.__ninjaLoaded()" not in tmpl


def test_web_loading_screen_stays_until_the_first_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    import app

    calls: list[str] = []
    page = SimpleNamespace(
        __ninjaLoaded=lambda: calls.append("loaded"),
        __ninjaPageClosing=False,
        document=SimpleNamespace(hidden=False),
    )
    frames = 0

    def flip() -> None:
        nonlocal frames
        frames += 1
        calls.append("frame")
        page.__ninjaPageClosing = frames == 3

    web_runtime.hide_loading_screen()  # nothing to hide on desktop
    monkeypatch.setenv("NINJA_GPU", "0")
    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: page)
    monkeypatch.setattr(web_runtime, "restore_web_storage", lambda: None)
    monkeypatch.setattr(pygame.display, "flip", flip)
    monkeypatch.setattr(pygame, "quit", lambda: None)
    asyncio.run(app.run_async([]))

    assert calls == ["frame", "loaded", "frame", "frame"]


@pytest.mark.parametrize(
    ("view", "density", "coarse", "pixels", "logical", "box"),
    [
        # Smartphones wider than 16:9 fill the entire screen edge-to-edge (notch embedded)
        ((852, 393), 3, True, (1560, 720), (1560, 720), (852, 393)),  # iPhone 15/16 Pro
        ((863, 360), 2.625, True, (1726, 720), (1726, 720), (863, 360)),  # Pixel 7
        ((568, 320), 2, True, (1280, 720), (1280, 720), (568, 320)),  # iPhone SE (16:9)
        ((1024, 768), 2, True, (1280, 720), (1280, 720), (1024, 576)),  # iPad 4:3 stays 16:9
        # Desktops keep canonical 16:9 cinematic view with black bars
        ((960, 540), 1, False, (960, 540), (1280, 720), (960, 540)),
        ((1920, 1080), 1, False, (1920, 1080), (1280, 720), (1920, 1080)),
        ((1440, 900), 2, False, (1440, 810), (1280, 720), (1440, 810)),
        ((2560, 1080), 1, False, (1920, 1080), (1280, 720), (1920, 1080)),  # ultrawide desktop
    ],
)
def test_phones_get_the_whole_picture(monkeypatch, view, density, coarse, pixels, logical, box) -> None:
    """Smartphones fill the screen edge-to-edge; desktops keep cinematic 16:9."""
    canvas = SimpleNamespace(style=SimpleNamespace())
    page = SimpleNamespace(
        innerWidth=view[0],
        innerHeight=view[1],
        devicePixelRatio=density,
        matchMedia=lambda q: SimpleNamespace(matches=coarse and "coarse" in q),
        document=SimpleNamespace(getElementById=lambda _: canvas),
    )
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: page)
    assert web_runtime.canvas_layout((1280, 720), force=True) == (pixels, logical)
    assert (canvas.style.width, canvas.style.height) == (f"{box[0]}px", f"{box[1]}px")


def test_safe_area_insets_and_wide_hud(monkeypatch: pytest.MonkeyPatch) -> None:
    """Safe-area insets shift HUD widgets past the notch on full-screen phones, never on desktop."""
    os.environ["NINJA_GAME_TESTING"] = "1"
    pygame.init()
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: None)
    assert web_runtime.safe_area_insets(780, 360) == (0, 0, 0, 0)

    # Full-screen iPhone 15 Pro (852x393) with 59px left notch and 21px bottom home bar
    box = SimpleNamespace(left=0, top=0, width=852, height=393, right=852, bottom=393)
    page = SimpleNamespace(
        matchMedia=lambda q: SimpleNamespace(matches="coarse" in q),
        document=SimpleNamespace(getElementById=lambda _: SimpleNamespace(getBoundingClientRect=lambda: box)),
        __ninjaSafeArea=lambda: [0, 0, 21, 59, 852, 393],
    )
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: page)
    top, right, bottom, left = web_runtime.safe_area_insets(780, 360)
    assert (top, right) == (0, 0)
    assert bottom == round(21 * 360 / 393)
    assert left == round(59 * 780 / 852)

    # Letterboxed canvas whose side bars already clear the notch needs zero extra HUD inset
    box_bars = SimpleNamespace(left=76, top=0, width=700, height=393, right=776, bottom=393)
    page.document = SimpleNamespace(getElementById=lambda _: SimpleNamespace(getBoundingClientRect=lambda: box_bars))
    assert web_runtime.safe_area_insets(640, 360)[3] == 0

    # Verify GameHUD shifts the left stack clear of the notch
    page.document = SimpleNamespace(getElementById=lambda _: SimpleNamespace(getBoundingClientRect=lambda: box))
    from game import Game
    from scripts.hud import GameHUD

    g = Game(fullscreen=False, level=0)
    hud = GameHUD()
    surf = pygame.Surface((780, 360), pygame.SRCALPHA)
    hud.render(g, surf)
    left_rect = hud.last_rects[0]
    assert left_rect.left >= GameHUD.MARGIN_X + left


def test_wide_smartphone_screens_render_cleanly(monkeypatch: pytest.MonkeyPatch) -> None:
    """Wide smartphone logical surfaces (1560x720) expand horizontal view without errors."""
    os.environ["NINJA_GAME_TESTING"] = "1"
    pygame.init()
    wide = pygame.Surface((1560, 720), 0, 32)

    from game import Game
    from scripts.duel.duel_state import SCRIPTED_PROFILE, DuelGameState
    from scripts.renderer import Renderer
    from scripts.state_manager import ArmoryState, LevelsState, MenuState
    from scripts.states.story import StoryState

    g = Game(fullscreen=False, level=0)
    g.screen = wide
    g.sync_camera_zoom()
    assert g.view_h == 270
    assert g.view_w == round(270 * 1560 / 720)

    r = Renderer(show_perf=False)
    r.render(g, wide)
    assert r._hud is not None and r._hud.get_size() == (780, 360)

    # Also check a lit world (cave, level 6) and major UI/story/duel states
    g_cave = Game(fullscreen=False, level=6)
    g_cave.screen = wide
    r.render(g_cave, wide)
    for st in (MenuState(), LevelsState(), ArmoryState(), StoryState("opening", lambda: None)):
        st.render(wide)
    DuelGameState(profile=SCRIPTED_PROFILE, arena_id=0, showcase=False).render(wide)
