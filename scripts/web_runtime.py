"""Web (Emscripten / pygbag) runtime bridge and community links.

Kept free of pygame imports so it can run before pygame or Settings initialize
(e.g. to restore browser ``localStorage`` saves into Emscripten's MEMFS).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import json
import os
import sys
import time
import webbrowser
from typing import Any, Callable, Optional

from scripts.version import VERSION

GITHUB_URL = "https://github.com/tombackert/ninja-game"
RELEASES_URL = "https://github.com/tombackert/ninja-game/releases/latest"
DISCUSSIONS_URL = "https://github.com/tombackert/ninja-game/discussions"
CHANGELOG_URL = "https://tombackert.github.io/ninja-game/"
# Public itch.io game page (can be overridden via packaging/build_web.py --itch-url)
ITCH_URL = "https://tombackert.itch.io/ninja-game"

STORAGE_PREFIX = "ninja_game_v1:"
CRASH_FILE = "logs/crashes/crash-browser.txt"  # the last crash in the browser (scripts/crash_report.py)
PERSISTED_FILES = (
    "data/settings.json",
    "data/best_times.json",
    "data/collectables.json",
    CRASH_FILE,
)

# Audible first-launch defaults in the browser when no saved settings exist yet.
WEB_DEFAULT_MUSIC_VOLUME = 0.5
WEB_DEFAULT_SOUND_VOLUME = 0.7


def is_web() -> bool:
    """Return True when running inside Emscripten / pygbag in a browser."""
    return sys.platform == "emscripten"


@dataclass(frozen=True)
class RuntimeCapabilities:
    """Platform capabilities queried by game code instead of platform names."""

    can_quit: bool
    can_toggle_fullscreen: bool
    fullscreen_locked_label: Optional[str]
    supports_scaled_display: bool
    supports_udp_multiplayer: bool
    supports_background_threads: bool
    supports_dual_layer_music: bool
    supports_death_log: bool
    accepts_cli_args: bool
    async_frame_pacing: bool
    direct_target_present: bool
    compose_world_at_game_res: bool
    direct_world_upscale: bool
    demo_realtime_catchup: bool
    mask_outline: bool
    gpu_renderer: bool
    menu_preload_budget_ms: float
    default_music_volume: float
    default_sound_volume: float
    show_feedback_link: bool
    supports_self_update: bool  # scripts/updater.py, in the packaged app
    touch_controls: bool  # the page draws a stick and buttons for fingers


_DESKTOP_CAPABILITIES = RuntimeCapabilities(
    can_quit=True,
    can_toggle_fullscreen=True,
    fullscreen_locked_label=None,
    supports_scaled_display=True,
    supports_udp_multiplayer=True,
    supports_background_threads=True,
    supports_dual_layer_music=True,
    supports_death_log=True,
    accepts_cli_args=True,
    async_frame_pacing=False,
    direct_target_present=False,
    compose_world_at_game_res=False,
    direct_world_upscale=False,
    demo_realtime_catchup=False,
    mask_outline=False,
    # SDL2 hardware GPU renderer (Metal/D3D/OpenGL on desktop; falls back to
    # software display cleanly on headless/dummy drivers or NINJA_GPU=0).
    gpu_renderer=True,
    menu_preload_budget_ms=3.5,
    default_music_volume=0.0,
    default_sound_volume=0.0,
    show_feedback_link=False,
    supports_self_update=True,
    touch_controls=False,
)

_WEB_CAPABILITIES = RuntimeCapabilities(
    can_quit=False,
    can_toggle_fullscreen=False,
    fullscreen_locked_label="BROWSER",
    supports_scaled_display=False,
    supports_udp_multiplayer=False,
    supports_background_threads=False,
    supports_dual_layer_music=False,
    supports_death_log=False,
    accepts_cli_args=False,
    async_frame_pacing=True,
    direct_target_present=True,
    compose_world_at_game_res=True,
    direct_world_upscale=True,
    demo_realtime_catchup=True,
    # WASM has no SIMD blitters: per-pixel blends cost ~9 ns a pixel there,
    # so the world outline comes from a 1-bit mask (6.8 -> 1.7 ms a frame)
    mask_outline=True,
    # SDL2's opengles2 (WebGL) renderer runs blits, outlines, grade, lighting,
    # and upscaling on the GPU (~0.5 ms vs 6-14 ms software WASM loops).
    gpu_renderer=True,
    menu_preload_budget_ms=2.0,
    default_music_volume=WEB_DEFAULT_MUSIC_VOLUME,
    default_sound_volume=WEB_DEFAULT_SOUND_VOLUME,
    show_feedback_link=True,
    supports_self_update=False,
    touch_controls=True,
)


def capabilities() -> RuntimeCapabilities:
    """Return the active runtime's capability flags (desktop vs browser)."""
    return _WEB_CAPABILITIES if is_web() else _DESKTOP_CAPABILITIES


class AsyncFramePacer:
    """Deadline-locked async 60 Hz frame pacer for the browser event loop.

    Always yields via ``asyncio.sleep(0)`` rather than timer-based sleeps so
    frames stay coupled to the browser loop without phase drift. Advancing a
    fixed ``1/fps`` deadline (like desktop ``FramePacer``) instead of resetting
    to ``now`` guarantees the simulation stays locked to exactly 60.0 Hz across
    60/75/120/144/240 Hz displays and sub-frame pygbag timer wakeups, while a
    small jitter tolerance keeps 60 Hz Safari 1 ms clock quantization from
    falsely skipping a VBlank.
    """

    def __init__(
        self,
        fps: float = 60.0,
        max_dt: float = 0.05,
        clock: Callable[[], float] = time.perf_counter,
        jitter_tolerance: float = 0.0025,
    ) -> None:
        self._period = 1.0 / fps
        self._max_dt = max_dt
        self._clock = clock
        self._jitter = max(0.0, min(jitter_tolerance, self._period * 0.25))
        now = clock()
        self._deadline = now
        self._last_t = now

    def reset(self) -> None:
        """Re-anchor pacing after a pause or hidden browser tab."""
        now = self._clock()
        self._deadline = now
        self._last_t = now

    async def tick(self) -> float:
        """Yield until the next 1/fps deadline; return clamped elapsed dt."""
        target = self._deadline + self._period
        await asyncio.sleep(0)
        now = self._clock()
        while now + self._jitter < target:
            await asyncio.sleep(0)
            after = self._clock()
            if after <= now:
                now = after
                break
            now = after
        if now - target > self._period * 0.5:
            # Hitch / slow frame / tab switch: re-anchor instead of rushing catch-up frames
            self._deadline = now
        else:
            self._deadline = target
        dt = min(self._max_dt, max(0.0, now - self._last_t))
        self._last_t = now
        return dt


def _browser_window():
    if not is_web():
        return None
    try:
        import platform

        return getattr(platform, "window", None)
    except Exception:
        return None


# Widest aspect ratio filled edge-to-edge on smartphones (covers 19.5:9 iPhones,
# 20:9 Androids, and Safari landscape toolbars while keeping gameplay sightlines sane).
MAX_FILL_ASPECT = 2.6


def _fills_screen(win: Any) -> bool:
    """Phones fill the whole screen (notch embedded); desktops keep cinematic 16:9."""
    try:
        mm = getattr(win, "matchMedia", None)
        return bool(callable(mm) and mm("(pointer: coarse)").matches)
    except Exception:
        return False


def _canvas_geometry(
    win: Any, base_size: tuple[int, int]
) -> Optional[tuple[tuple[int, int], tuple[int, int], tuple[int, int]]]:
    """Compute ``((cw, ch), (lw, lh), (vw, vh))`` for the browser viewport."""
    vw = int(getattr(win, "innerWidth", 0) or 0)
    vh = int(getattr(win, "innerHeight", 0) or 0)
    if vw < 64 or vh < 64:
        return None
    bw, bh = base_size
    if _fills_screen(win) and vw * bh > vh * bw:
        ar = min(vw / vh, MAX_FILL_ASPECT)
        lw = max(bw, int(round(bh * ar / 2)) * 2)
        lh = bh
        if vw / vh <= MAX_FILL_ASPECT:
            return (vw, vh), (lw, lh), (vw, vh)
    else:
        lw, lh = bw, bh
    scale = min(vw / lw, vh / lh)
    cw = max(64, int(round(lw * scale)))
    ch = max(64, int(round(lh * scale)))
    return (cw, ch), (lw, lh), (vw, vh)


def canvas_layout(
    base_size: tuple[int, int], *, force: bool = False
) -> Optional[tuple[tuple[int, int], tuple[int, int]]]:
    """Size the page's canvas to the browser viewport once flagged dirty (or when ``force``).

    On smartphones (coarse pointer) wider than 16:9, expands logical width (keeping
    height 720) so the game fills the entire screen edge-to-edge with the notch embedded.
    On desktops (and 4:3/narrower viewports), keeps canonical 16:9 with cinematic bars.

    Returns ``(pixels, logical_size)`` or ``None`` when nothing changed.
    """
    win = _browser_window()
    if win is None:
        return None
    if not force and not getattr(win, "__ninjaCanvasDirty", False):
        return None
    try:
        geom = _canvas_geometry(win, base_size)
        if geom is None:
            return None
        (cw, ch), (lw, lh), _ = geom
        win.__ninjaCanvasDirty = False
        canvas = win.document.getElementById("canvas")
        if canvas is not None:
            canvas.style.width = f"{cw}px"
            canvas.style.height = f"{ch}px"
        dense = float(getattr(win, "devicePixelRatio", 1) or 1) > 1
        pixels = (lw, lh) if dense and cw < lw else (cw, ch)
        return pixels, (lw, lh)
    except Exception:
        return None


def fit_canvas(size: tuple[int, int], *, force: bool = False) -> Optional[tuple[int, int]]:
    """Size the page's canvas and return how many pixels to draw, or None."""
    layout = canvas_layout(size, force=force)
    return None if layout is None else layout[0]


def safe_area_insets(w: int, h: int) -> tuple[int, int, int, int]:
    """Return ``(top, right, bottom, left)`` safe-area insets in pixels of a ``(w, h)``
    surface so HUD and menu edges stay clear of a phone's notch / Dynamic Island and
    home indicator. Always ``(0, 0, 0, 0)`` on desktop or where black bars already clear them.
    """
    if w <= 0 or h <= 0:
        return (0, 0, 0, 0)
    win = _browser_window()
    if win is None or not _fills_screen(win):
        return (0, 0, 0, 0)
    reader = getattr(win, "__ninjaSafeArea", None)
    if not callable(reader):
        return (0, 0, 0, 0)
    try:
        raw = reader()
        st, sr, sb, sl, vw, vh = (float(raw[i]) for i in range(6))
        if vw <= 0 or vh <= 0:
            return (0, 0, 0, 0)
        canvas = win.document.getElementById("canvas")
        if canvas is not None and callable(getattr(canvas, "getBoundingClientRect", None)):
            box = canvas.getBoundingClientRect()
            cw, ch = float(box.width), float(box.height)
            bar_left = max(0.0, float(box.left))
            bar_right = max(0.0, vw - float(box.right))
            bar_top = max(0.0, float(box.top))
            bar_bottom = max(0.0, vh - float(box.bottom))
        else:
            cw, ch = vw, vh
            bar_left = bar_right = bar_top = bar_bottom = 0.0
        if cw <= 0 or ch <= 0:
            return (0, 0, 0, 0)
        sx, sy = w / cw, h / ch
        max_x, max_y = w // 4, h // 4
        return (
            min(max_y, max(0, round(max(0.0, st - bar_top) * sy))),
            min(max_x, max(0, round(max(0.0, sr - bar_right) * sx))),
            min(max_y, max(0, round(max(0.0, sb - bar_bottom) * sy))),
            min(max_x, max(0, round(max(0.0, sl - bar_left) * sx))),
        )
    except Exception:
        return (0, 0, 0, 0)


def is_page_hidden() -> bool:
    """Return True when the browser tab is hidden/backgrounded (web only)."""
    win = _browser_window()
    if win is None:
        return False
    try:
        return bool(getattr(win.document, "hidden", False))
    except Exception:
        return False


def is_page_closing() -> bool:
    """Return True once the browser tab has begun unloading (web only)."""
    win = _browser_window()
    if win is None:
        return False
    try:
        return bool(getattr(win, "__ninjaPageClosing", False))
    except Exception:
        return False


def hide_loading_screen() -> None:
    """Fade out the page's loading screen (web only).

    Call it right after the first frame is presented: any earlier and the page
    shows the empty canvas while the game is still setting up.
    """
    win = _browser_window()
    if win is None:
        return
    try:
        win.__ninjaLoaded()
    except Exception:
        pass


# Asks the server for the page, its scripts and the game, past the browser's cache, and loads the page anew.
# Once per release: if the page is still another one then, the game runs in it all the same.
_REFRESH_PAGE = r"""(async () => {
    if (sessionStorage.getItem("ninja_refreshed") === "%s") return;
    sessionStorage.setItem("ninja_refreshed", "%s");
    const ask = (file) => fetch(file, { cache: "no-cache" });
    try {
        const page = await (await ask(location.href)).text();
        const scripts = [...page.matchAll(/<script src="(\w+\.js)"/g)].map((found) => found[1]);
        await Promise.all([...scripts, "ninja-game.apk"].map(ask));
        location.reload();
    } catch (_) {} // no network
})()"""


def refresh_page() -> bool:
    """Load the page anew if it is from another release than the game (web only).

    The browser caches the page and the game apart, so after an update the new game can start
    in the page of the last release, which lacks its half of the changes.
    Returns whether the page is another one.
    """
    win = _browser_window()
    if win is None or getattr(win, "__ninjaVersion", None) == VERSION:
        return False
    try:
        win.eval(_REFRESH_PAGE % (VERSION, VERSION))
    except Exception:
        pass
    return True


def show_crash_screen() -> None:
    """Cover the picture, which stands still, with a button that reloads the page (web only)."""
    win = _browser_window()
    if win is None:
        return
    try:
        win.__ninjaCrashed()
    except Exception:
        pass


def show_touch_controls(layout: str) -> None:
    """Tell the page which on-screen controls to show (scripts/touch_controls.py; web only)."""
    win = _browser_window()
    if win is None:
        return
    try:
        win.__ninjaTouch.show(layout)
    except Exception:
        pass


def page_fullscreen() -> str:
    """Whether the page fills a phone's screen: "on", "off", "how" (it can only say how) or "" (it cannot)."""
    win = _browser_window()
    try:
        return str(win.__ninjaTouch.fullscreen()) if win is not None else ""
    except Exception:
        return ""


def toggle_page_fullscreen() -> None:
    """Do what the page's own full screen button does (packaging/touch_controls.js)."""
    win = _browser_window()
    try:
        if win is not None:
            win.__ninjaTouch.toggleFullscreen()
    except Exception:
        pass


# The music, in place of pygbag's pygame.mixer.music. That one plays an audio element, and an
# iPhone treats an element as a song: it shows it on the lock screen and in the Dynamic Island,
# still there after the game was closed, and plays it with the silent switch on. It shows Web
# Audio only for a page that sets navigator.audioSession.type to "playback"
# (https://bugs.webkit.org/show_bug.cgi?id=261554).
# Not in packaging/web.tmpl, as in v3.7.4: a phone can start the new game in an old page, which
# has no such player (refresh_page).
_PAGE_MUSIC = r"""(function initMusic() {
    let ctx = null;
    let volume = null;
    let level = 1;
    let track = null; // the one that plays, or is about to once it is decoded

    function stop() {
        if (track && track.source) track.source.stop();
        track = null;
    }

    window.__ninjaMusic = {
        // Loop the file at `path` in Python's file system, from silence to full in `fadeMs`
        play(path, fadeMs) {
            stop();
            if (!ctx) {
                ctx = new AudioContext();
                volume = ctx.createGain();
                volume.gain.value = level;
                volume.connect(ctx.destination);
            }
            const mine = (track = { source: null });
            ctx.decodeAudioData(FS.readFile(path).buffer).then((buffer) => {
                if (track !== mine) return; // another one was asked for meanwhile
                const fade = ctx.createGain();
                fade.gain.setValueAtTime(fadeMs > 0 ? 0 : 1, ctx.currentTime);
                fade.gain.linearRampToValueAtTime(1, ctx.currentTime + fadeMs / 1000);
                fade.connect(volume);
                mine.source = ctx.createBufferSource();
                mine.source.buffer = buffer;
                mine.source.loop = true;
                mine.source.connect(fade);
                mine.source.start();
            }).catch((err) => console.warn("cannot play", path, err)); // (no OGG before iOS 18.4)
        },
        stop,
        volume(v) {
            level = v;
            if (volume) volume.gain.setTargetAtTime(v, ctx.currentTime, 0.01);
        },
        pause() {
            if (ctx) ctx.suspend().catch(() => {});
        },
        unpause() {
            if (ctx) ctx.resume().catch(() => {});
        },
    };
})()"""


class PageMusic:
    """Stands in for ``pygame.mixer.music`` in the browser: the page plays the track
    (``_PAGE_MUSIC``, which says why). It always loops."""

    def __init__(self, player: Any) -> None:
        self._player = player
        self._path = ""
        self._busy = False
        self._volume = 1.0

    def load(self, path: str) -> None:
        self._path = os.path.abspath(path)

    def play(self, loops: int = -1, start: float = 0.0, fade_ms: int = 0) -> None:
        self._player.play(self._path, fade_ms)
        self._busy = True

    def stop(self) -> None:
        self._player.stop()
        self._busy = False

    def unload(self) -> None:  # (called by pygbag's pygame.quit)
        self.stop()

    def pause(self) -> None:
        self._player.pause()

    def unpause(self) -> None:
        self._player.unpause()

    def get_busy(self) -> bool:
        return self._busy

    def get_volume(self) -> float:
        return self._volume

    def set_volume(self, volume: float) -> None:
        if volume != self._volume:  # (asked for every frame of a fade)
            self._volume = volume
            self._player.volume(volume)


def page_music() -> Optional[PageMusic]:
    """The music player of the page; None outside a browser."""
    win = _browser_window()
    if win is None:
        return None
    try:
        win.eval(_PAGE_MUSIC)
        return PageMusic(win.__ninjaMusic)
    except Exception:
        return None  # (pygbag's own is better than none)


def user_agent() -> str:
    """Browser and system as the browser names them; empty outside of one."""
    win = _browser_window()
    try:
        return str(win.navigator.userAgent) if win is not None else ""
    except Exception:
        return ""


def feedback_url() -> str:
    """Best available URL for player reviews & feedback."""
    if ITCH_URL:
        return ITCH_URL
    win = _browser_window()
    if win is not None:
        try:
            ref = str(getattr(win.document, "referrer", "") or "")
            if ".itch.io/" in ref:
                return ref.split("#", 1)[0].split("?", 1)[0]
        except Exception:
            pass
    return DISCUSSIONS_URL


def desktop_download_url() -> str:
    """URL for the free Desktop Edition (Windows/macOS with UDP multiplayer)."""
    return RELEASES_URL


def open_url(url: str) -> bool:
    """Open ``url`` in a new browser tab (web) or system browser (desktop)."""
    if not url:
        return False
    win = _browser_window()
    if win is not None:
        try:
            win.__ninjaOpen(url)  # packaging/touch_controls.js
            return True
        except Exception:
            return False
    try:
        return bool(webbrowser.open_new_tab(url))
    except Exception:
        return False


def _storage_key(path: str) -> str:
    norm = path.replace("\\", "/").lstrip("./")
    return f"{STORAGE_PREFIX}{norm}"


def _local_storage():
    win = _browser_window()
    if win is None:
        return None
    try:
        return getattr(win, "localStorage", None)
    except Exception:
        return None


def restore_web_storage(paths: tuple[str, ...] = PERSISTED_FILES) -> int:
    """Copy persisted JSON files from browser ``localStorage`` into MEMFS.

    Call once at web startup before ``scripts.settings`` loads. Safe no-op on
    desktop or in sandboxed/private iframes where ``localStorage`` is blocked.
    """
    storage = _local_storage()
    if storage is None:
        return 0
    restored = 0
    for path in paths:
        try:
            raw: Optional[str] = storage.getItem(_storage_key(path))
            if raw is None or raw == "":
                continue
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(path, "w", encoding="utf-8") as f:
                f.write(str(raw))
            restored += 1
        except Exception:
            continue
    return restored


def sync_web_file(path: str, content: str) -> bool:
    """Mirror a saved JSON file into browser ``localStorage`` on web builds."""
    storage = _local_storage()
    if storage is None:
        return False
    try:
        storage.setItem(_storage_key(path), content)
        return True
    except Exception:
        return False


def normalize_web_key_events(events: list) -> list:
    """Normalize browser/Emscripten SDL2 arrow-key quirks on web builds.

    On macOS Safari/WebKit, SDL2's ``SDL_emscriptenevents.c`` can misclassify
    physical arrow keys (when ``location == DOM_KEY_LOCATION_NUMPAD``) as
    keypad arrows (``K_KP8``/``K_KP2``/``K_KP4``/``K_KP6`` with empty
    ``unicode``). Remap those navigation events back to ``K_UP``/``K_DOWN``/
    ``K_LEFT``/``K_RIGHT`` so every state and key binding matches desktop,
    while leaving actual numeric keypad typing (non-empty ``unicode``) intact.
    """
    if not is_web() or not events:
        return events
    import pygame

    kp_to_arrow = {
        pygame.K_KP8: (pygame.K_UP, getattr(pygame, "KSCAN_UP", 82)),
        pygame.K_KP2: (pygame.K_DOWN, getattr(pygame, "KSCAN_DOWN", 81)),
        pygame.K_KP4: (pygame.K_LEFT, getattr(pygame, "KSCAN_LEFT", 80)),
        pygame.K_KP6: (pygame.K_RIGHT, getattr(pygame, "KSCAN_RIGHT", 79)),
    }
    out: Optional[list] = None
    for idx, event in enumerate(events):
        etype = getattr(event, "type", None)
        if etype in (pygame.KEYDOWN, pygame.KEYUP):
            key = getattr(event, "key", None)
            mapped = kp_to_arrow.get(key) if isinstance(key, int) else None
            if mapped is not None and not getattr(event, "unicode", ""):
                if out is None:
                    out = list(events[:idx])
                attrs = dict(getattr(event, "dict", {}) or {})
                attrs["key"], attrs["scancode"] = mapped
                out.append(pygame.event.Event(etype, attrs))
                continue
        if out is not None:
            out.append(event)
    return events if out is None else out


def latency_probe() -> Any:
    """Return the page's input-latency probe (``window.__ninjaLatency``), or None.

    ``packaging/web.tmpl`` installs it only when the page URL has ``?latency``
    or ``localStorage["ninja_game_v1:latency"] == "1"``; the main loop then
    calls ``poll(keydowns)`` after each event poll and ``flip()`` after each
    present.
    """
    win = _browser_window()
    if win is None:
        return None
    try:
        probe = getattr(win, "__ninjaLatency", None)
        return probe if probe is not None and callable(getattr(probe, "flip", None)) else None
    except Exception:
        return None


def poll_web_gamepads() -> list[dict[str, Any]]:
    """Return snapshots of connected browser gamepads on web builds.

    Uses ``window.__ninjaPollGamepads()`` from ``packaging/web.tmpl`` (one fast
    JS call returning ``""`` when no pad is connected), with a direct
    ``navigator.getGamepads()`` fallback for custom templates.
    """
    win = _browser_window()
    if win is None:
        return []
    poller = getattr(win, "__ninjaPollGamepads", None)
    if callable(poller):
        try:
            raw = poller()
            if not raw:
                return []
            data = json.loads(str(raw))
            return data if isinstance(data, list) else []
        except Exception:
            return []
    try:
        nav = getattr(win, "navigator", None)
        getter = getattr(nav, "getGamepads", None) if nav is not None else None
        if not callable(getter):
            return []
        gps = getter()
        if not gps:
            return []
        out: list[dict[str, Any]] = []
        for idx, gp in enumerate(gps):
            if gp is None or getattr(gp, "connected", True) is False:
                continue
            btns = getattr(gp, "buttons", ()) or ()
            axes = getattr(gp, "axes", ()) or ()
            mask = 0
            vals: list[float] = []
            for b_idx, btn in enumerate(btns):
                pressed = bool(getattr(btn, "pressed", False))
                val = float(getattr(btn, "value", 1.0 if pressed else 0.0) or 0.0)
                if pressed and b_idx < 30:
                    mask |= 1 << b_idx
                vals.append(val)
            out.append(
                {
                    "i": int(getattr(gp, "index", idx)),
                    "id": str(getattr(gp, "id", "") or ""),
                    "m": str(getattr(gp, "mapping", "") or ""),
                    "p": mask,
                    "v": vals,
                    "a": [float(a or 0.0) for a in axes],
                }
            )
        return out
    except Exception:
        return []


__all__ = [
    "AsyncFramePacer",
    "DISCUSSIONS_URL",
    "CHANGELOG_URL",
    "CRASH_FILE",
    "GITHUB_URL",
    "ITCH_URL",
    "MAX_FILL_ASPECT",
    "PERSISTED_FILES",
    "RELEASES_URL",
    "RuntimeCapabilities",
    "STORAGE_PREFIX",
    "WEB_DEFAULT_MUSIC_VOLUME",
    "WEB_DEFAULT_SOUND_VOLUME",
    "canvas_layout",
    "capabilities",
    "desktop_download_url",
    "feedback_url",
    "fit_canvas",
    "is_page_closing",
    "is_page_hidden",
    "is_web",
    "latency_probe",
    "normalize_web_key_events",
    "open_url",
    "page_fullscreen",
    "page_music",
    "poll_web_gamepads",
    "refresh_page",
    "restore_web_storage",
    "safe_area_insets",
    "show_crash_screen",
    "show_touch_controls",
    "sync_web_file",
    "toggle_page_fullscreen",
    "user_agent",
]
