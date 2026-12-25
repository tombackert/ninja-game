"""AudioService — Stereo OGG & Reactive Soundscape Overhaul

Central abstraction over pygame.mixer for SFX, reactive world soundscapes,
and dual-layer stereo OGG music playback.

Design:
- Singleton-style via get().
- Dedicated reserved mixer channels for:
    0: dry music loop (when dual-layer underwater crossfade is active)
    1: underwater low-pass music loop (sample-synced with channel 0)
    2: world-specific ambient loop (sky wind, desert wind, cave drips, deep drone...)
    3: submerged underwater ambient loop
    4: continuous wall-slide friction scrape loop
  Regular one-shot SFX play on the remaining unreserved channels (5..27),
  so busy combat bursts never steal a music or soundscape channel.
- Zero main-thread decode stalls:
  * Dry worlds & menu stream 44.1 kHz stereo OGG directly via `pygame.mixer.music`
    (< 0.5 ms load, ~0.1 MB RAM).
  * Levels with water decode their sample-locked dry + LPF OGG pair on a single
    background daemon worker thread and start seamlessly in `update()`.
  * World and underwater stereo OGG ambiences likewise decode off the main thread
    and hold only the active ambience in memory.
- Smooth real-time crossfading on underwater submersion (equal-power curve
  between dry music + world ambience and LPF music + underwater ambience).
- Combo-pitch escalation for rapid coin pickups and rapid enemy kills
  (using monotonic wall time so simulation RNG and replays are untouched).
"""

from __future__ import annotations

import json
import math
import os
import queue
import random
import sys
import threading
import time
from array import array
from typing import Callable, Dict, List, Optional, Set, Tuple

import pygame

from scripts import web_runtime
from scripts.asset_manager import AssetManager
from scripts.settings import settings

# Menu sounds needed immediately for UI responsiveness (also ensures tests
# checking apply_volumes() right after AudioService.get() see a loaded sound).
MENU_SFX = ("menu_move", "menu_select", "menu_back")

# Every WAV effect in data/sfx; menu sounds load on init, the rest preload
# incrementally during idle menu frames or lazily on first play.
SFX_NAMES = [
    "jump", "dash", "hit", "shoot", "collect",
    # tools/gen_audio.py
    "land", "wall_jump", "double_jump", "swim", "splash", "stomp", "coin", "heart",
    "checkpoint", "death", "level_clear", "menu_move", "menu_select", "menu_back", "breath_low",
    "crumble", "spring",
    # micro-feedback SFX
    "step_grass", "step_stone", "step_sand", "wall_slide", "enemy_telegraph", "enemy_hop",
    # boss fights
    "boss_roar", "boss_slam", "boss_charge", "boss_guard", "boss_hurt", "boss_defeat", "gate",
    "taiko", "bell", "ghost_fire", "blade", "smoke",
]  # fmt: skip

# Loudness of each effect relative to the sound volume setting. Measured via
# `python tools/gen_audio.py balance` from each file's A-weighted loudness.
BASE_VOLUME = {
    "jump": 0.7,
    "wall_jump": 0.715,
    "double_jump": 0.129,
    "land": 0.533,
    "dash": 0.19,
    "hit": 0.739,
    "stomp": 0.256,
    "shoot": 0.296,
    "coin": 0.07,
    "collect": 0.55,
    "heart": 0.111,
    "checkpoint": 0.168,
    "death": 0.2,
    "level_clear": 0.189,
    "splash": 0.252,
    "swim": 0.113,
    "crumble": 0.565,
    "spring": 0.287,
    "breath_low": 0.056,
    "menu_move": 0.049,
    "menu_select": 0.041,
    "menu_back": 0.036,
    # Micro-feedback SFX
    "step_grass": 0.099,
    "step_stone": 0.213,
    "step_sand": 0.068,
    "wall_slide": 0.072,
    "enemy_telegraph": 0.121,
    "enemy_hop": 0.16,
    # Boss fights
    "boss_roar": 0.853,
    "boss_slam": 0.996,
    "boss_charge": 0.557,
    "boss_guard": 0.154,
    "boss_hurt": 0.511,
    "boss_defeat": 0.994,
    "gate": 0.583,
    "taiko": 0.84,
    "bell": 0.177,
    "ghost_fire": 0.201,
    "blade": 0.239,
    "smoke": 0.397,
}

# Ambient loop base levels relative to sound_volume
AMBIENCE_VOLUME = 0.22
UNDERWATER_AMBIENCE_VOLUME = 0.34

# Short effects heard over and over get a slightly different pitch each
# time (one of these playback-rate factors), so they do not sound canned.
PITCH_VARIANTS = (0.93, 0.965, 1.035, 1.07)
VARIED = {
    "jump",
    "land",
    "wall_jump",
    "double_jump",
    "swim",
    "stomp",
    "coin",
    "hit",
    "dash",
    "crumble",
    "spring",
    "step_grass",
    "step_stone",
    "step_sand",
    "enemy_telegraph",
    "enemy_hop",
}

# Combo-pitch scales (semitones above base pitch) and expiry windows (seconds)
COMBO_SCALES: Dict[str, Tuple[float, ...]] = {
    "coin": (0.0, 2.0, 4.0, 7.0, 9.0, 12.0, 14.0, 16.0),  # joyful pentatonic climb
    "kill": (0.0, 1.5, 3.0, 4.5, 6.0, 7.5, 9.0),  # urgent escalating streak
}
COMBO_WINDOWS: Dict[str, float] = {
    "coin": 1.35,
    "kill": 2.40,
}

# Mixer channels: 5 reserved for music/soundscapes/wall-slide + 23 for one-shot SFX
CHANNELS = 28
RESERVED_CHANNELS = 5
CH_MUSIC_DRY = 0
CH_MUSIC_WET = 1
CH_AMBIENCE_WORLD = 2
CH_AMBIENCE_UW = 3
CH_WALL_SLIDE = 4

# Stereo 44.1 kHz OGG music tracks by world, plus menu and finale tracks
LEGACY_DEFAULT_MUSIC = "data/music/music_0.wav"
DEFAULT_MUSIC = "data/music/music_sky.ogg"
MENU_MUSIC = "data/music/music_menu.ogg"
FINALE_MUSIC = "data/music/music_finale.ogg"
BOSS_MUSIC = "data/music/music_boss.ogg"  # while a boss fight lasts (GameState._boss_music)

WORLD_MUSIC = {
    "background-big.png": "data/music/music_sky.ogg",
    "background.png": "data/music/music_sky.ogg",
    "background-dusk.png": "data/music/music_sky.ogg",
    "background-cave.png": "data/music/music_cave.ogg",
    "background-desert.png": "data/music/music_desert.ogg",
    "background-mars.png": "data/music/music_mars.ogg",
    "background-lagoon.png": "data/music/music_sea.ogg",
    "background-deep.png": "data/music/music_deep.ogg",
}

WORLD_AMBIENCE = {
    "background-big.png": "ambience_sky",
    "background.png": "ambience_sky",
    "background-dusk.png": "ambience_sky",
    "background-cave.png": "ambience_cave",
    "background-desert.png": "ambience_desert",
    "background-mars.png": "ambience_mars",
    "background-lagoon.png": "ambience_lagoon",
    "background-deep.png": "ambience_deep",
}
DEFAULT_AMBIENCE = "ambience_sky"
UNDERWATER_AMBIENCE = "ambience_underwater"

_FINALE_LEVELS_CACHE: Optional[Set[int]] = None


def finale_levels() -> Set[int]:
    """Campaign finale level IDs (from data/levels.json settings containing '(finale')."""
    global _FINALE_LEVELS_CACHE
    if _FINALE_LEVELS_CACHE is None:
        ids: Set[int] = set()
        try:
            with open("data/levels.json", encoding="utf-8") as f:
                data = json.load(f)
            for ch in data.get("chapters", ()):
                for lvl in ch.get("levels", ()):
                    setting = str(lvl.get("setting", "")).lower()
                    if "(finale" in setting:
                        ids.add(int(lvl["id"]))
        except (OSError, ValueError, KeyError, TypeError):
            ids = {20, 25, 30, 35, 40}
        _FINALE_LEVELS_CACHE = ids
    return _FINALE_LEVELS_CACHE


def music_for(meta_data: dict, level: int | str | None = None) -> str:
    """Resolve the 44.1 kHz stereo OGG track for a level:
    - explicit custom `meta_data["music"]` override always wins;
    - campaign/chapter finales get `FINALE_MUSIC`;
    - otherwise picked from `WORLD_MUSIC` by the level's background."""
    own = meta_data.get("music")
    if own and own not in (DEFAULT_MUSIC, LEGACY_DEFAULT_MUSIC, "data/music.wav"):
        return own
    if meta_data.get("finale"):
        return FINALE_MUSIC
    lvl_id = level if level is not None else meta_data.get("map")
    if lvl_id is not None:
        try:
            if int(lvl_id) in finale_levels():
                return FINALE_MUSIC
        except (TypeError, ValueError):
            pass
    return WORLD_MUSIC.get(meta_data.get("background") or "", DEFAULT_MUSIC)


def ambience_for(meta_data: dict) -> str:
    """Resolve the world-specific ambient loop name for a level."""
    return WORLD_AMBIENCE.get(meta_data.get("background") or "", DEFAULT_AMBIENCE)


def underwater_track_for(track: str) -> Optional[str]:
    """Return the sample-matched low-pass underwater OGG path for `track`, if present."""
    if not track or not track.endswith(".ogg") or track.endswith("_underwater.ogg"):
        return None
    candidate = track[:-4] + "_underwater.ogg"
    return candidate if os.path.exists(candidate) else None


def surface_step_sfx(tile_type: Optional[str]) -> str:
    """Map a solid tile type to its surface-specific footstep SFX name."""
    if tile_type == "grass":
        return "step_grass"
    if tile_type == "sand":
        return "step_sand"
    return "step_stone"


# How far (px, either way from the nearest player) a sound in the world carries:
# a little past the edges of the screen (640 x 360) around the player
EARSHOT_X = 400
EARSHOT_Y = 240
# Volume at the edge of earshot (full volume within half of it)
EARSHOT_EDGE_VOLUME = 0.35


def earshot_volume_for(pos, listener_pos) -> float:
    """Volume (0..1) of a world sound at `pos` as heard from a single `listener_pos`."""
    if listener_pos is None or pos is None:
        return 1.0
    d = max(abs(listener_pos[0] - pos[0]) / EARSHOT_X, abs(listener_pos[1] - pos[1]) / EARSHOT_Y)
    if d > 1.0:
        return 0.0
    if d <= 0.5:
        return 1.0
    return 1.0 - (1.0 - EARSHOT_EDGE_VOLUME) * (d - 0.5) / 0.5


def earshot_volume(game, pos) -> float:
    """Volume (0..1) of a sound at world position `pos` (px) for the players of
    `game`: full near the nearest player, fading towards the edge of earshot
    (EARSHOT_X x EARSHOT_Y), 0 beyond it. Sounds the world makes on its own (an
    enemy on a spring, a telegraph) go through it so only what is around the
    player is heard; 1 where the game has no player to measure from."""
    players = getattr(game, "players", None) or ()
    if not players:
        player = getattr(game, "player", None)
        players = (player,) if player is not None else ()
    best = None
    for player in players:
        ppos = getattr(player, "pos", None)
        if ppos is None:
            continue
        d = max(abs(ppos[0] - pos[0]) / EARSHOT_X, abs(ppos[1] - pos[1]) / EARSHOT_Y)
        best = d if best is None else min(best, d)
    if best is None:
        return 1.0
    if best > 1.0:
        return 0.0
    if best <= 0.5:
        return 1.0
    return 1.0 - (1.0 - EARSHOT_EDGE_VOLUME) * (best - 0.5) / 0.5


_NP_DTYPES = {-16: "<i2", 16: "<u2", 32: "<f4", -8: "<i1", 8: "<u1"}


def _get_numpy():
    """Return numpy only if already imported; otherwise let the fast stdlib
    array path run so menu preloading never stalls ~50 ms importing numpy."""
    return sys.modules.get("numpy")


def _resampled(snd: "pygame.mixer.Sound", factor: float) -> "pygame.mixer.Sound | None":
    """`snd` played `factor` times as fast (higher and shorter), or None if
    the mixer format is not one this handles."""
    init = pygame.mixer.get_init()
    if not init:
        return None
    _, size, channels = init
    code = {-16: "h", 16: "H", 32: "f", -8: "b", 8: "B"}.get(size)
    if code is None:
        return None
    raw = snd.get_raw()
    np = _get_numpy()
    if np is not None and size in _NP_DTYPES:
        src_arr = np.frombuffer(raw, dtype=_NP_DTYPES[size])
        frames = len(src_arr) // channels
        count = int(frames / factor)
        if count < 2:
            return None
        idx = (np.arange(count, dtype=np.float64) * factor).astype(np.intp)
        idx = np.minimum(idx, frames - 1)
        if channels == 1:
            out_bytes = src_arr[idx].tobytes()
        else:
            out_bytes = src_arr.reshape(frames, channels)[idx].tobytes()
        return pygame.mixer.Sound(buffer=out_bytes)
    # Fast stdlib path for standard 16-bit stereo (4 bytes/frame -> single uint32 per frame)
    if abs(size) == 16 and channels == 2 and len(raw) % 4 == 0:
        src32 = array("I")
        src32.frombytes(raw)
        frames = len(src32)
        count = int(frames / factor)
        if count < 2:
            return None
        step = int(factor * 65536)
        if step <= 0:
            return None
        max_count = ((frames - 1) << 16) // step + 1
        if count > max_count:
            count = max_count
        get = src32.__getitem__
        out32 = array("I", map(get, (x >> 16 for x in range(0, count * step, step))))
        return pygame.mixer.Sound(buffer=out32.tobytes())
    src = array(code)
    src.frombytes(raw)
    frames = len(src) // channels
    count = int(frames / factor)
    if count < 2:
        return None
    max_idx = frames - 1
    if channels == 1:
        step = int(factor * 65536)
        if step > 0:
            max_count = (max_idx << 16) // step + 1
            if count > max_count:
                count = max_count
            get = src.__getitem__
            out = array(code, map(get, (x >> 16 for x in range(0, count * step, step))))
        else:
            out = array(code, [src[min(max_idx, int(i * factor))] for i in range(count)])
    else:
        out = array(
            code,
            [src[min(max_idx, int(i * factor)) * channels + c] for i in range(count) for c in range(channels)],
        )
    return pygame.mixer.Sound(buffer=out.tobytes())


class _DecodeWorker:
    """Single background daemon thread that decodes OGG Sounds off the main thread."""

    def __init__(self) -> None:
        self._q: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self._started = False
        self._lock = threading.Lock()

    def submit(self, fn: Callable[[], None]) -> None:
        if not web_runtime.capabilities().supports_background_threads:
            try:
                fn()
            except Exception:
                pass
            return
        with self._lock:
            if not self._started:
                try:
                    t = threading.Thread(target=self._run, name="audio-decode", daemon=True)
                    t.start()
                    self._started = True
                except RuntimeError:
                    try:
                        fn()
                    except Exception:
                        pass
                    return
        self._q.put(fn)

    def _run(self) -> None:
        while True:
            fn = self._q.get()
            try:
                fn()
            except Exception:
                pass


_DECODER = _DecodeWorker()


class AudioService:
    _instance: "AudioService | None" = None

    def __init__(self) -> None:
        # Ensure mixer initialized at 44.1 kHz stereo (CI headless may need dummy driver)
        if not pygame.get_init():  # Guard in case service used before global init
            pygame.init()
        if not pygame.mixer.get_init():
            try:
                pygame.mixer.init(44100, -16, 2, 512)
            except pygame.error:
                os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
                try:
                    pygame.mixer.init(44100, -16, 2, 512)
                except pygame.error:

                    class _NullMusic:
                        def load(self, *a, **kw):
                            pass

                        def play(self, *a, **kw):
                            pass

                        def set_volume(self, *a, **kw):
                            pass

                        def stop(self):
                            pass

                        def pause(self):
                            pass

                        def unpause(self):
                            pass

                        def get_busy(self):
                            return False

                    pygame.mixer.music = _NullMusic()  # type: ignore
        try:
            pygame.mixer.set_num_channels(CHANNELS)
            pygame.mixer.set_reserved(RESERVED_CHANNELS)
        except Exception:
            pass

        self._sfx: Dict[str, pygame.mixer.Sound] = {}
        self._variants: Dict[str, List[pygame.mixer.Sound]] = {}
        self._combo_cache: Dict[Tuple[str, int], pygame.mixer.Sound] = {}
        self._combo_state: Dict[str, Tuple[int, float]] = {}  # group -> (step, last_monotonic_s)
        self._am = AssetManager.get()
        # Pitch picks are cosmetic only: never touch the game's seeded RNG
        self._rand = random.Random()
        self._loops: Dict[str, "pygame.mixer.Channel | None"] = {}
        self._pending_lock = threading.Lock()

        # Dual-layer music state (channels 0 & 1 for water levels; streaming mixer.music for dry/menu)
        self._music_track: str | None = None
        self._music_has_underwater: bool = False
        self._music_dry_snd: pygame.mixer.Sound | None = None
        self._music_wet_snd: pygame.mixer.Sound | None = None
        self._music_using_channels: bool = False
        self._music_fade: float = 1.0
        self._music_fade_step: float = 0.0
        self._music_gen: int = 0
        self._pending_music: Optional[Tuple[int, str, pygame.mixer.Sound, pygame.mixer.Sound, int, int]] = None

        # Reactive soundscape state (channels 2 & 3; decoded off-thread to avoid stalls)
        self._ambience_name: str | None = None
        self._ambience_snd: pygame.mixer.Sound | None = None
        self._ambience_uw_snd: pygame.mixer.Sound | None = None
        self._ambience_uw_loading: bool = False
        self._ambience_fade: float = 0.0
        self._ambience_fade_target: float = 0.0
        self._ambience_fade_step: float = 0.05
        self._ambience_gen: int = 0
        self._pending_ambience: Optional[Tuple[int, str, pygame.mixer.Sound, int]] = None
        self._pending_uw_ambience: Optional[pygame.mixer.Sound] = None

        # Underwater crossfade (0.0 = dry air, 1.0 = submerged)
        self._underwater_mix: float = 0.0
        self._underwater_target: float = 0.0

        # Wall-slide continuous scrape state (channel 4)
        self._wall_slide_level: float = 0.0
        self._wall_slide_target: float = 0.0

        # Track last applied sound_volume so music-only updates don't re-loop over all SFX
        self._last_sfx_vol: float = -1.0

        # Load only tiny menu SFX synchronously; gameplay SFX and pitch variants
        # preload incrementally during idle menu frames or lazily on first play.
        for name in MENU_SFX:
            try:
                self._sfx[name] = self._am.get_sound(f"{name}.wav")
            except Exception:
                continue

        self._duck_factor = 1.0
        self._duck_target = 1.0
        self._duck_speed = 0.1
        # Music held lower for a while (level end, result screens, pause)
        self._dim = 1.0
        self._dim_target = 1.0
        self._dim_step = 0.0
        self.apply_volumes()

    @classmethod
    def get(cls) -> "AudioService":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @staticmethod
    def _channel(idx: int) -> "pygame.mixer.Channel | None":
        if not pygame.mixer.get_init():
            return None
        try:
            return pygame.mixer.Channel(idx)
        except Exception:
            return None

    @staticmethod
    def _make_variants(snd) -> List["pygame.mixer.Sound"]:
        variants = [snd]
        for factor in PITCH_VARIANTS:
            try:
                v = _resampled(snd, factor)
            except Exception:
                v = None
            if v is not None:
                variants.append(v)
        return variants

    # Ducking & Dimming --------------------------------------------------
    def trigger_ducking(self, duration: float = 0.5, intensity: float = 0.3) -> None:
        """Temporarily lower music volume."""
        self._duck_target = intensity

    @property
    def music_level(self) -> float:
        """Where dim_music holds the music, or takes it (1 = full)."""
        return self._dim_target

    def dim_music(self, level: float, frames: int = 0) -> None:
        """Hold the music at `level` (1 = full), reached in `frames` frames of update()."""
        self._dim_target = max(0.0, min(1.0, level))
        if frames <= 0:
            if self._dim != self._dim_target:
                self._dim = self._dim_target
                self._apply_channel_volumes()
        else:
            self._dim_step = abs(self._dim_target - self._dim) / frames

    # Reactive Soundscape Controls ---------------------------------------
    def set_underwater(self, submerged: bool, immediate: bool = False) -> None:
        """Smoothly crossfade music (dry <-> LPF) and ambience (world <-> underwater)."""
        target = 1.0 if submerged else 0.0
        if target == self._underwater_target and (not immediate or self._underwater_mix == target):
            return
        self._underwater_target = target
        if submerged:
            self._ensure_underwater_ambience_playing()
        if immediate:
            self._underwater_mix = target
            if target == 0.0:
                self._stop_channel(CH_AMBIENCE_UW)
            self._apply_channel_volumes()

    def set_wall_slide(self, active: bool, speed: float = 1.0) -> None:
        """Smoothly gate the continuous wall-slide friction scrape loop."""
        if active:
            target = max(0.25, min(1.0, float(speed)))
            self._wall_slide_target = target
            ch = self._channel(CH_WALL_SLIDE)
            try:
                if ch is not None and not ch.get_busy():
                    snd = self.preload_sfx("wall_slide")
                    if snd is not None:
                        ch.set_volume(0.0)
                        ch.play(snd, loops=-1)
            except Exception:
                pass
        else:
            self._wall_slide_target = 0.0

    def _ensure_underwater_ambience_playing(self) -> None:
        ch = self._channel(CH_AMBIENCE_UW)
        if ch is None:
            return
        try:
            if ch.get_busy():
                return
            if self._ambience_uw_snd is not None:
                ch.set_volume(0.0)
                ch.play(self._ambience_uw_snd, loops=-1)
                return
        except Exception:
            return
        self.preload_underwater_ambience()

    def preload_underwater_ambience(self) -> None:
        """Decode the underwater ambience loop unless it is decoded or decoding.

        A level with water calls this when it starts: in the browser the
        decode runs on the main thread (no background threads) and took
        ~17 ms, a dropped frame the moment the ninja first dove in.
        """
        if self._ambience_uw_snd is not None or self._ambience_uw_loading:
            return
        self._ambience_uw_loading = True
        path = self._ambience_file_path(UNDERWATER_AMBIENCE)
        if path is None:
            self._ambience_uw_loading = False
            return

        def _decode() -> None:
            snd = None
            try:
                if pygame.mixer.get_init():
                    snd = pygame.mixer.Sound(path)
            except Exception:
                snd = None
            with self._pending_lock:
                self._pending_uw_ambience = snd
                self._ambience_uw_loading = False

        _DECODER.submit(_decode)

    @staticmethod
    def _ambience_file_path(name: str) -> Optional[str]:
        for ext in (".ogg", ".wav"):
            p = os.path.join("data", "sfx", f"{name}{ext}")
            if os.path.exists(p):
                return p
        return None

    def _stop_channel(self, idx: int) -> None:
        ch = self._channel(idx)
        if ch is not None:
            try:
                ch.stop()
            except Exception:
                pass

    def _poll_async_loads(self) -> bool:
        """Install any background-decoded music or ambience sounds onto reserved channels."""
        dirty = False
        pending_music = None
        pending_amb = None
        pending_uw = None
        with self._pending_lock:
            if self._pending_music is not None:
                pending_music = self._pending_music
                self._pending_music = None
            if self._pending_ambience is not None:
                pending_amb = self._pending_ambience
                self._pending_ambience = None
            if self._pending_uw_ambience is not None:
                pending_uw = self._pending_uw_ambience
                self._pending_uw_ambience = None

        if pending_music is not None:
            gen, track, dry_snd, wet_snd, loops, fade_ms = pending_music
            if gen == self._music_gen:
                self._start_dual_music(track, dry_snd, wet_snd, loops, fade_ms)
                dirty = True

        if pending_amb is not None:
            gen, name, snd, fade_frames = pending_amb
            if gen == self._ambience_gen:
                ch = self._channel(CH_AMBIENCE_WORLD)
                if ch is not None:
                    try:
                        ch.stop()
                        ch.set_volume(0.0)
                        ch.play(snd, loops=-1)
                        self._ambience_snd = snd
                        self._ambience_fade = 0.0
                        self._ambience_fade_target = 1.0
                        self._ambience_fade_step = 1.0 / max(1, fade_frames)
                        dirty = True
                    except Exception:
                        pass

        if pending_uw is not None:
            self._ambience_uw_snd = pending_uw
            if self._underwater_target > 0.0:
                ch = self._channel(CH_AMBIENCE_UW)
                if ch is not None:
                    try:
                        if not ch.get_busy():
                            ch.set_volume(0.0)
                            ch.play(pending_uw, loops=-1)
                            dirty = True
                    except Exception:
                        pass

        return dirty

    def _start_dual_music(
        self,
        track: str,
        dry_snd: pygame.mixer.Sound,
        wet_snd: pygame.mixer.Sound,
        loops: int,
        fade_ms: int,
    ) -> None:
        ch_dry = self._channel(CH_MUSIC_DRY)
        ch_wet = self._channel(CH_MUSIC_WET)
        if ch_dry is None or ch_wet is None:
            return
        try:
            pygame.mixer.music.stop()
        except Exception:
            pass
        try:
            ch_dry.stop()
            ch_wet.stop()
            self._music_dry_snd = dry_snd
            self._music_wet_snd = wet_snd
            self._music_track = track
            self._music_has_underwater = True
            self._music_using_channels = True
            if fade_ms > 0:
                self._music_fade = 0.0
                self._music_fade_step = 1.0 / max(1.0, (fade_ms / 1000.0) * 60.0)
            else:
                self._music_fade = 1.0
                self._music_fade_step = 0.0
            ch_dry.set_volume(0.0)
            ch_wet.set_volume(0.0)
            # Start both back-to-back for sample-locked sync
            ch_dry.play(dry_snd, loops=loops)
            ch_wet.play(wet_snd, loops=loops)
        except Exception:
            pass

    def update(self) -> None:
        """Called every frame to advance music fades, ducking, underwater crossfade, and wall-slide."""
        dirty = self._poll_async_loads()

        # Music fade-in
        if self._music_fade < 1.0:
            self._music_fade = min(1.0, self._music_fade + self._music_fade_step)
            dirty = True

        # Music dim envelope
        if self._dim != self._dim_target:
            if self._dim < self._dim_target:
                self._dim = min(self._dim_target, self._dim + self._dim_step)
            else:
                self._dim = max(self._dim_target, self._dim - self._dim_step)
            dirty = True

        # Transient ducking envelope
        if self._duck_target < self._duck_factor:
            self._duck_factor = max(self._duck_target, self._duck_factor - 0.1)
            if self._duck_factor <= self._duck_target + 0.01:
                self._duck_target = 1.0
            dirty = True
        elif self._duck_factor < 1.0:
            self._duck_factor = min(1.0, self._duck_factor + 0.05)
            dirty = True

        # World ambience fade envelope
        if self._ambience_fade != self._ambience_fade_target:
            if self._ambience_fade < self._ambience_fade_target:
                self._ambience_fade = min(self._ambience_fade_target, self._ambience_fade + self._ambience_fade_step)
            else:
                self._ambience_fade = max(self._ambience_fade_target, self._ambience_fade - self._ambience_fade_step)
                if self._ambience_fade <= 0.0:
                    self._stop_channel(CH_AMBIENCE_WORLD)
                    self._ambience_name = None
                    self._ambience_snd = None
            dirty = True

        # Underwater crossfade (~265 ms diving in, ~180 ms surfacing)
        if self._underwater_mix != self._underwater_target:
            if self._underwater_mix < self._underwater_target:
                self._underwater_mix = min(self._underwater_target, self._underwater_mix + 1.0 / 16.0)
            else:
                self._underwater_mix = max(self._underwater_target, self._underwater_mix - 1.0 / 11.0)
                if self._underwater_mix <= 0.0:
                    self._stop_channel(CH_AMBIENCE_UW)
            dirty = True

        # Wall-slide continuous scrape fade (~50 ms attack, ~65 ms release)
        if self._wall_slide_level != self._wall_slide_target:
            if self._wall_slide_level < self._wall_slide_target:
                self._wall_slide_level = min(self._wall_slide_target, self._wall_slide_level + 0.34)
            else:
                self._wall_slide_level = max(self._wall_slide_target, self._wall_slide_level - 0.25)
                if self._wall_slide_level <= 0.0:
                    self._stop_channel(CH_WALL_SLIDE)
            dirty = True

        if dirty:
            self._apply_channel_volumes()

    # Volume management --------------------------------------------------
    def _apply_channel_volumes(self) -> None:
        """Fast path: update music, ambience, and wall-slide channel volumes without re-scanning all SFX."""
        music_v = max(0.0, min(1.0, settings.music_volume * self._duck_factor * self._dim * self._music_fade))
        sound_v = max(0.0, min(1.0, settings.sound_volume))
        u = self._underwater_mix

        # Always update pygame.mixer.music volume (streaming dry/menu music + test compatibility)
        try:
            stream_v = music_v if self._music_using_channels else music_v * (1.0 - 0.45 * u)
            pygame.mixer.music.set_volume(stream_v)
        except Exception:
            pass

        # Dual-layer synchronized music channels (water levels)
        if self._music_using_channels:
            ch_dry = self._channel(CH_MUSIC_DRY)
            ch_wet = self._channel(CH_MUSIC_WET)
            dry_v = music_v * math.cos(u * math.pi * 0.5)
            wet_v = music_v * math.sin(u * math.pi * 0.5)
            if ch_dry is not None:
                try:
                    ch_dry.set_volume(dry_v)
                except Exception:
                    pass
            if ch_wet is not None:
                try:
                    ch_wet.set_volume(wet_v)
                except Exception:
                    pass

        # World ambience & underwater ambience channels
        if self._ambience_snd is not None or self._ambience_fade > 0.0:
            ch_amb = self._channel(CH_AMBIENCE_WORLD)
            if ch_amb is not None:
                try:
                    world_amb_v = sound_v * AMBIENCE_VOLUME * self._ambience_fade * (1.0 - 0.80 * u)
                    ch_amb.set_volume(max(0.0, min(1.0, world_amb_v)))
                except Exception:
                    pass

        if u > 0.0 or self._underwater_target > 0.0:
            ch_uw = self._channel(CH_AMBIENCE_UW)
            if ch_uw is not None:
                try:
                    uw_amb_v = sound_v * UNDERWATER_AMBIENCE_VOLUME * math.sin(u * math.pi * 0.5)
                    ch_uw.set_volume(max(0.0, min(1.0, uw_amb_v)))
                except Exception:
                    pass

        if self._wall_slide_level > 0.0 or self._wall_slide_target > 0.0:
            ch_ws = self._channel(CH_WALL_SLIDE)
            if ch_ws is not None:
                try:
                    ch_ws.set_volume(max(0.0, min(1.0, self._wall_slide_level)))
                except Exception:
                    pass

    def apply_volumes(self) -> None:
        sound_v = max(0.0, min(1.0, settings.sound_volume))
        self._last_sfx_vol = sound_v
        for k, snd in self._sfx.items():
            v = sound_v * BASE_VOLUME.get(k, 1.0)
            for variant in self._variants.get(k, (snd,)):
                try:
                    variant.set_volume(v)
                except Exception:
                    pass
        for (name, _step), snd in self._combo_cache.items():
            try:
                snd.set_volume(sound_v * BASE_VOLUME.get(name, 1.0))
            except Exception:
                pass
        self._apply_channel_volumes()

    def preload_sfx(self, name: str) -> "pygame.mixer.Sound | None":
        """Load a single sound effect into the cache and apply its volume."""
        snd = self._sfx.get(name)
        if snd is not None:
            return snd
        try:
            ext = ".ogg" if name.startswith("ambience_") else ".wav"
            snd = self._am.get_sound(f"{name}{ext}")
        except Exception:
            return None
        self._sfx[name] = snd
        v = settings.sound_volume * BASE_VOLUME.get(name, 1.0)
        try:
            snd.set_volume(v)
        except Exception:
            pass
        return snd

    def preload_variant(self, name: str, factor_index: int) -> None:
        """Build a single pitch variant incrementally (used by budgeted menu preloading)."""
        if name not in VARIED or not (0 <= factor_index < len(PITCH_VARIANTS)):
            return
        snd = self.preload_sfx(name)
        if snd is None:
            return
        variants = self._variants.setdefault(name, [snd])
        if len(variants) >= len(PITCH_VARIANTS) + 1:
            return
        try:
            v_snd = _resampled(snd, PITCH_VARIANTS[factor_index])
        except Exception:
            v_snd = None
        if v_snd is not None:
            v = settings.sound_volume * BASE_VOLUME.get(name, 1.0)
            try:
                v_snd.set_volume(v)
            except Exception:
                pass
            variants.append(v_snd)

    def ensure_variants(self, name: str) -> List["pygame.mixer.Sound"]:
        """Build pitch variants for `name` once (used lazily by `play`)."""
        snd = self.preload_sfx(name)
        if snd is None:
            return []
        variants = self._variants.get(name)
        if variants is not None and (name not in VARIED or len(variants) >= len(PITCH_VARIANTS) + 1):
            return variants
        if name in VARIED:
            variants = self._make_variants(snd)
        else:
            variants = [snd]
        v = settings.sound_volume * BASE_VOLUME.get(name, 1.0)
        for variant in variants:
            try:
                variant.set_volume(v)
            except Exception:
                pass
        self._variants[name] = variants
        return variants

    # SFX ----------------------------------------------------------------
    def play(self, name: str, loops: int = 0, volume: float = 1.0) -> None:
        """Play effect `name`; `volume` scales it for this play."""
        snd = self.preload_sfx(name)
        if snd is None:
            return
        if name in VARIED and loops == 0:
            variants = self.ensure_variants(name)
            if variants:
                snd = self._rand.choice(variants)
        else:
            cached = self._variants.get(name)
            if cached and loops == 0:
                snd = self._rand.choice(cached)
        try:
            channel = snd.play(loops)
            if channel is not None and volume != 1.0:
                channel.set_volume(max(0.0, min(1.0, volume)))
        except Exception:
            pass

    def play_combo(self, name: str, group: str | None = None, volume: float = 1.0) -> int:
        """Play `name` with ascending musical pitch when triggered rapidly in `group`.

        Returns the 0-based combo step used. Uses monotonic wall time so it
        never touches simulation RNG or replay determinism.
        """
        grp = group or name
        scale = COMBO_SCALES.get(grp, COMBO_SCALES["coin"])
        window = COMBO_WINDOWS.get(grp, 1.35)
        now = time.monotonic()
        prev_step, prev_t = self._combo_state.get(grp, (-1, -1e9))
        if now - prev_t <= window:
            step = min(prev_step + 1, len(scale) - 1)
        else:
            step = 0
        self._combo_state[grp] = (step, now)

        base_snd = self.preload_sfx(name)
        if base_snd is None:
            return step

        snd = base_snd
        semi = scale[step]
        if semi != 0.0:
            key = (name, step)
            pitched = self._combo_cache.get(key)
            if pitched is None:
                factor = 2.0 ** (semi / 12.0)
                try:
                    pitched = _resampled(base_snd, factor)
                except Exception:
                    pitched = None
                if pitched is not None:
                    try:
                        pitched.set_volume(settings.sound_volume * BASE_VOLUME.get(name, 1.0))
                    except Exception:
                        pass
                    self._combo_cache[key] = pitched
            if pitched is not None:
                snd = pitched

        try:
            channel = snd.play(0)
            if channel is not None and volume != 1.0:
                channel.set_volume(max(0.0, min(1.0, volume)))
        except Exception:
            pass
        return step

    def reset_combo(self, group: str | None = None) -> None:
        """Reset combo-pitch escalation (for a single group or all groups)."""
        if group is None:
            self._combo_state.clear()
        else:
            self._combo_state.pop(group, None)

    def play_loop(self, name: str) -> None:
        """Loop effect `name` unless it is looping already (legacy helper)."""
        if name.startswith("ambience_"):
            self.play_world_ambience(name)
            return
        channel = self._loops.get(name)
        try:
            if channel is not None and channel.get_busy():
                return
        except Exception:
            pass
        snd = self.preload_sfx(name)
        if snd is None:
            return
        try:
            self._loops[name] = snd.play(-1)
        except Exception:
            pass

    def play_world_ambience(self, name: str, fade_frames: int = 30) -> None:
        """Start or keep playing the stereo world-specific ambient loop `name`.

        Decoding happens on a background thread so level loads never stall.
        """
        ch = self._channel(CH_AMBIENCE_WORLD)
        if ch is None:
            return
        try:
            if name == self._ambience_name and (ch.get_busy() or self._ambience_snd is None):
                self._ambience_fade_target = 1.0
                self._ambience_fade_step = 1.0 / max(1, fade_frames)
                return
        except Exception:
            pass
        path = self._ambience_file_path(name)
        if path is None:
            return
        self._ambience_gen += 1
        gen = self._ambience_gen
        self._ambience_name = name
        self._ambience_snd = None
        self._ambience_fade = 0.0
        self._ambience_fade_target = 1.0
        self._ambience_fade_step = 1.0 / max(1, fade_frames)
        self._stop_channel(CH_AMBIENCE_WORLD)

        def _decode() -> None:
            if gen != self._ambience_gen:
                return
            snd = None
            try:
                if pygame.mixer.get_init():
                    snd = pygame.mixer.Sound(path)
            except Exception:
                snd = None
            if snd is not None:
                with self._pending_lock:
                    if gen == self._ambience_gen:
                        self._pending_ambience = (gen, name, snd, fade_frames)

        _DECODER.submit(_decode)

    def stop_ambience(self, fade_frames: int = 20) -> None:
        """Fade out and stop world and underwater ambient loops."""
        if fade_frames <= 0:
            self._ambience_gen += 1
            with self._pending_lock:
                self._pending_ambience = None
            self._ambience_fade = 0.0
            self._ambience_fade_target = 0.0
            self._ambience_name = None
            self._ambience_snd = None
            self._stop_channel(CH_AMBIENCE_WORLD)
            self._stop_channel(CH_AMBIENCE_UW)
            self._underwater_mix = 0.0
            self._underwater_target = 0.0
            self._apply_channel_volumes()
        else:
            self._ambience_fade_target = 0.0
            self._ambience_fade_step = max(0.01, self._ambience_fade / fade_frames)
            self._underwater_target = 0.0

    # Music ---------------------------------------------------------------
    def _is_music_busy(self) -> bool:
        if self._music_using_channels:
            ch = self._channel(CH_MUSIC_DRY)
            try:
                return ch is not None and ch.get_busy()
            except Exception:
                return False
        try:
            return bool(pygame.mixer.music.get_busy())
        except Exception:
            return False

    def play_music(
        self,
        track: str = DEFAULT_MUSIC,
        loops: int = -1,
        fade_ms: int = 0,
        with_underwater: bool = False,
    ) -> None:
        """Start `track`, fading in over `fade_ms`; one already playing continues.

        - Dry levels & menu stream 44.1 kHz stereo OGG directly via `pygame.mixer.music`
          (< 0.5 ms load time, ~0.1 MB RAM).
        - Levels with water (`with_underwater=True`) decode their sample-matched
          dry + low-pass OGG pair off the main thread and start in lockstep on
          channels 0 & 1 so `set_underwater(True/False)` crossfades seamlessly.
        """
        uw_path = (
            underwater_track_for(track)
            if (with_underwater and web_runtime.capabilities().supports_dual_layer_music)
            else None
        )
        want_dual = bool(
            uw_path and self._channel(CH_MUSIC_DRY) is not None and self._channel(CH_MUSIC_WET) is not None
        )
        need_uw_upgrade = want_dual and not self._music_has_underwater

        if track == self._music_track and not need_uw_upgrade:
            if self._is_music_busy() or (want_dual and self._music_has_underwater):
                return

        self._music_gen += 1
        gen = self._music_gen
        with self._pending_lock:
            self._pending_music = None

        if want_dual and uw_path is not None and os.path.exists(track):
            # Stop streaming/old music immediately; decode dry + LPF pair off-thread
            self._music_track = track
            self._music_has_underwater = True
            self._music_using_channels = True
            self._music_dry_snd = None
            self._music_wet_snd = None
            self._dim = self._dim_target = 1.0
            self._music_fade = 0.0 if fade_ms > 0 else 1.0
            self._music_fade_step = 1.0 / max(1.0, (fade_ms / 1000.0) * 60.0) if fade_ms > 0 else 0.0
            self._stop_channel(CH_MUSIC_DRY)
            self._stop_channel(CH_MUSIC_WET)
            try:
                pygame.mixer.music.stop()
            except Exception:
                pass

            def _decode_pair() -> None:
                if gen != self._music_gen:
                    return
                try:
                    if not pygame.mixer.get_init():
                        return
                    dry = pygame.mixer.Sound(track)
                    if gen != self._music_gen:
                        return
                    wet = pygame.mixer.Sound(uw_path)
                except Exception:
                    return
                with self._pending_lock:
                    if gen == self._music_gen:
                        self._pending_music = (gen, track, dry, wet, loops, fade_ms)

            _DECODER.submit(_decode_pair)
            return

        # Streaming path (menu & dry worlds): instant load, near-zero RAM
        try:
            self._stop_channel(CH_MUSIC_DRY)
            self._stop_channel(CH_MUSIC_WET)
            self._music_using_channels = False
            self._music_dry_snd = None
            self._music_wet_snd = None
            self._music_has_underwater = False
            pygame.mixer.music.load(track)
            pygame.mixer.music.play(loops, fade_ms=fade_ms)
            self._music_track = track
            self._dim = self._dim_target = 1.0
            self._music_fade = 1.0
            self._music_fade_step = 0.0
            self._apply_channel_volumes()
        except Exception:
            pass

    def stop_music(self) -> None:
        self._music_gen += 1
        with self._pending_lock:
            self._pending_music = None
        self._music_track = None
        self._music_has_underwater = False
        self._music_using_channels = False
        self._music_dry_snd = None
        self._music_wet_snd = None
        self._stop_channel(CH_MUSIC_DRY)
        self._stop_channel(CH_MUSIC_WET)
        try:
            pygame.mixer.music.stop()
        except Exception:
            pass

    def set_paused(self, paused: bool) -> None:
        """Pause or resume all mixer channels and streaming music (e.g. hidden browser tab)."""
        try:
            if not pygame.mixer.get_init():
                return
            if paused:
                pygame.mixer.pause()
                pygame.mixer.music.pause()
            else:
                pygame.mixer.unpause()
                pygame.mixer.music.unpause()
        except Exception:
            pass

    def shutdown(self) -> None:
        """Silence active music, ambience, and SFX channels cleanly on exit."""
        self.stop_music()
        self.stop_ambience(fade_frames=0)
        self._wall_slide_level = 0.0
        self._wall_slide_target = 0.0
        self._stop_channel(CH_WALL_SLIDE)
        try:
            if pygame.mixer.get_init():
                pygame.mixer.stop()
        except Exception:
            pass

    def set_music_volume(self, v: float) -> None:
        settings.music_volume = v
        self._apply_channel_volumes()

    def set_sound_volume(self, v: float) -> None:
        settings.sound_volume = v
        self.apply_volumes()


def ui_sound(name: str) -> None:
    """A menu sound (move, select, back); silent under the test suite."""
    if os.environ.get("NINJA_GAME_TESTING") == "1":
        return
    try:
        AudioService.get().play(name)
    except Exception:
        pass


__all__ = [
    "AudioService",
    "DEFAULT_AMBIENCE",
    "DEFAULT_MUSIC",
    "FINALE_MUSIC",
    "LEGACY_DEFAULT_MUSIC",
    "MENU_MUSIC",
    "UNDERWATER_AMBIENCE",
    "WORLD_AMBIENCE",
    "WORLD_MUSIC",
    "ambience_for",
    "earshot_volume",
    "earshot_volume_for",
    "finale_levels",
    "music_for",
    "surface_step_sfx",
    "ui_sound",
    "underwater_track_for",
]
