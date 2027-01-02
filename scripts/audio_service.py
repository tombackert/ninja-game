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
    (< 0.5 ms load, ~0.1 MB RAM); in the browser the page plays them (`web_runtime.PageMusic`).
  * Levels with water decode their sample-locked dry + LPF OGG pair on a single
    background daemon worker thread and start seamlessly in `update()`.
  * World and underwater stereo OGG ambiences likewise decode off the main thread
    and hold only the active ambience in memory.
- Smooth real-time crossfading on underwater submersion (equal-power curve
  between dry music + world ambience and LPF music + underwater ambience).
- Effects heard over and over (footsteps, jumps, hits) come in several takes
  (`TAKES`), so they do not sound canned.
- Combo-pitch escalation for rapid coin pickups and rapid enemy kills
  (using monotonic wall time so simulation RNG and replays are untouched).
- Effects and ambiences are built from recordings by tools/gen_sfx.py (sources: data/sfx/CREDITS.md),
  music by tools/gen_audio.py.
"""

from __future__ import annotations

import json
import math
import os
import queue
import random
import re
import threading
import time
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
    "jump", "dash", "hit", "hurt", "shoot", "sword", "throw", "grapple", "collect",
    "land", "wall_jump", "double_jump", "swim", "splash", "stomp", "coin", "heart",
    "checkpoint", "death", "level_clear", "menu_move", "menu_select", "menu_back", "breath_low",
    "crumble", "spring",
    # micro-feedback SFX
    "step_grass", "step_stone", "step_sand", "step_wood", "wall_slide", "enemy_telegraph", "enemy_hop",
    # boss fights
    "boss_roar", "boss_leap", "boss_slam", "boss_charge", "boss_hurt", "boss_defeat", "gate",
    "taiko", "bell", "ghost_fire", "blade", "smoke",
]  # fmt: skip

# Loudness of each effect relative to the sound volume setting. Measured via
# `python tools/gen_sfx.py balance` from each file's A-weighted loudness.
BASE_VOLUME = {
    "jump": 0.31,
    "dash": 0.186,
    "hit": 0.593,
    "hurt": 0.462,
    "shoot": 0.244,
    "sword": 0.236,
    "throw": 0.243,
    "grapple": 0.248,
    "collect": 0.131,
    "land": 0.382,
    "wall_jump": 0.542,
    "double_jump": 0.322,
    "swim": 0.128,
    "splash": 0.351,
    "stomp": 0.626,
    "coin": 0.081,
    "heart": 0.263,
    "checkpoint": 0.204,
    "death": 0.672,
    "level_clear": 0.367,
    "menu_move": 0.148,
    "menu_select": 0.117,
    "menu_back": 0.1,
    "breath_low": 0.244,
    "crumble": 0.352,
    "spring": 0.444,
    # Micro-feedback SFX
    "step_grass": 0.223,
    "step_stone": 0.249,
    "step_sand": 0.11,
    "step_wood": 0.171,
    "wall_slide": 0.079,
    "enemy_telegraph": 0.192,
    "enemy_hop": 0.051,
    # Boss fights
    "boss_roar": 0.714,
    "boss_leap": 0.419,
    "boss_slam": 0.754,
    "boss_charge": 0.325,
    "boss_hurt": 0.625,
    "boss_defeat": 0.494,
    "gate": 0.31,
    "taiko": 0.982,
    "bell": 0.589,
    "ghost_fire": 0.446,
    "blade": 0.319,
    "smoke": 0.3,
}

# Ambient loop base levels relative to sound_volume
AMBIENCE_VOLUME = 0.22
UNDERWATER_AMBIENCE_VOLUME = 0.34

# Effects heard over and over are recorded several times: `<name>.wav`,
# `<name>_2.wav` ... Every play() takes another one, so they do not sound canned.
TAKES: Dict[str, int] = {
    "step_grass": 5,
    "step_stone": 5,
    "step_sand": 5,
    "step_wood": 5,
    "jump": 4,
    "double_jump": 3,
    "wall_jump": 3,
    "land": 3,
    "dash": 3,
    "sword": 3,
    "throw": 3,
    "shoot": 3,
    "hit": 3,
    "hurt": 3,
    "stomp": 3,
    "swim": 3,
    "crumble": 2,
    "enemy_hop": 3,
}

# Combo-pitch scales (semitones above base pitch) and expiry windows (seconds)
COMBO_SCALES: Dict[str, Tuple[float, ...]] = {
    "coin": (0.0, 2.0, 4.0, 7.0, 9.0, 12.0, 14.0, 16.0),  # joyful pentatonic climb
    "kill": (0.0, 1.5, 3.0, 4.5, 6.0, 7.5, 9.0),  # urgent escalating streak
}
# The effects that climb such a scale, as files of their own: `<name>_c1.wav` ...
COMBO_SFX: Dict[str, str] = {"coin": "coin", "hit": "kill", "stomp": "kill"}
COMBO_WINDOWS: Dict[str, float] = {
    "coin": 1.35,
    "kill": 2.40,
}

_FILE_SUFFIX = re.compile(r"_(\d+|c\d+)$")


def take_files(name: str) -> List[str]:
    """The files (without `.wav`) with the takes of effect `name`."""
    return [name] + [f"{name}_{i}" for i in range(2, TAKES.get(name, 1) + 1)]


def sfx_files() -> List[str]:
    """Every file (without `.wav`) the effects are in: first one of each, then the takes and combos."""
    more = [f for name in SFX_NAMES for f in take_files(name)[1:]]
    combos = [f"{name}_c{k}" for name, group in COMBO_SFX.items() for k in range(1, len(COMBO_SCALES[group]))]
    return SFX_NAMES + more + combos


def _base_volume(file: str) -> float:
    return BASE_VOLUME.get(_FILE_SUFFIX.sub("", file), 1.0)


# Mixer channels: 5 reserved for music/soundscapes/wall-slide + 23 for one-shot SFX
CHANNELS = 28
RESERVED_CHANNELS = 5
CH_MUSIC_DRY = 0
CH_MUSIC_WET = 1
CH_AMBIENCE_WORLD = 2
CH_AMBIENCE_UW = 3
CH_WALL_SLIDE = 4

# Stereo 44.1 kHz OGG music tracks by world, plus menu and finale tracks
DEFAULT_MUSIC = "data/music/music_sky.ogg"
# Tracks of old levels that no longer exist. Without their .wav: pygbag writes that as .ogg
LEGACY_MUSIC = ("data/music/music_0", "data/music")
MENU_MUSIC = "data/music/music_menu.ogg"
FINALE_MUSIC = "data/music/music_finale.ogg"
BOSS_MUSIC = "data/music/music_boss.ogg"  # while a boss fight lasts (GameState._boss_music)

WORLD_MUSIC = {
    "background-big.png": "data/music/music_sky.ogg",
    "background.png": "data/music/music_sky.ogg",
    "background-dusk.png": "data/music/music_sky.ogg",
    "background-fire.png": "data/music/music_sky.ogg",
    "background-cave.png": "data/music/music_cave.ogg",
    "background-desert.png": "data/music/music_desert.ogg",
    "background-mars.png": "data/music/music_mars.ogg",
    "background-lagoon.png": "data/music/music_sea.ogg",
    "background-deep.png": "data/music/music_deep.ogg",
    "background-jungle.png": "data/music/music_jungle.ogg",
}

WORLD_AMBIENCE = {
    "background-big.png": "ambience_sky",
    "background.png": "ambience_sky",
    "background-dusk.png": "ambience_sky",
    "background-fire.png": "ambience_sky",
    "background-cave.png": "ambience_cave",
    "background-desert.png": "ambience_desert",
    "background-mars.png": "ambience_mars",
    "background-lagoon.png": "ambience_lagoon",
    "background-deep.png": "ambience_deep",
    "background-jungle.png": "ambience_jungle",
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
            ids = {25, 30, 35, 40}
        _FINALE_LEVELS_CACHE = ids
    return _FINALE_LEVELS_CACHE


def music_for(meta_data: dict, level: int | str | None = None) -> str:
    """Resolve the 44.1 kHz stereo OGG track for a level:
    - explicit custom `meta_data["music"]` override always wins;
    - campaign/chapter finales get `FINALE_MUSIC`;
    - otherwise picked from `WORLD_MUSIC` by the level's background."""
    own = meta_data.get("music")
    if own and own != DEFAULT_MUSIC and os.path.splitext(own)[0] not in LEGACY_MUSIC:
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


# What the ground sounds like under the ninja's feet, by tile type (else stone)
STEP_SFX: Dict[str, str] = {
    "grass": "step_grass",
    "jungle": "step_grass",
    "sand": "step_sand",
    "reef": "step_sand",
    "mars": "step_sand",
    "wreck": "step_wood",
    "item_block": "step_wood",
}


def surface_step_sfx(tile_type: Optional[str]) -> str:
    """Map a solid tile type to its surface-specific footstep SFX name."""
    return STEP_SFX.get(tile_type or "", "step_stone")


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
        page_music = web_runtime.page_music()
        if page_music is not None:
            pygame.mixer.music = page_music  # type: ignore
        try:
            pygame.mixer.set_num_channels(CHANNELS)
            pygame.mixer.set_reserved(RESERVED_CHANNELS)
        except Exception:
            pass

        self._sfx: Dict[str, pygame.mixer.Sound] = {}  # by file (sfx_files)
        self._last_take: Dict[str, str] = {}  # the file each effect was played from last
        self._combo_state: Dict[str, Tuple[int, float]] = {}  # group -> (step, last_monotonic_s)
        self._am = AssetManager.get()
        # Which take plays is cosmetic only: never touch the game's seeded RNG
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

        # (music, sound) of whoever plays without the player's settings (the level editor)
        self.own_volumes: Optional[Tuple[float, float]] = None

        # Track last applied sound_volume so music-only updates don't re-loop over all SFX
        self._last_sfx_vol: float = -1.0

        # Load only tiny menu SFX synchronously; gameplay SFX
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
    def _volumes(self) -> Tuple[float, float]:
        """(music, sound), each 0 to 1: the player's, unless `own_volumes` are set."""
        music, sound = self.own_volumes or (settings.music_volume, settings.sound_volume)
        return max(0.0, min(1.0, music)), max(0.0, min(1.0, sound))

    def _apply_channel_volumes(self) -> None:
        """Fast path: update music, ambience, and wall-slide channel volumes without re-scanning all SFX."""
        music_v, sound_v = self._volumes()
        music_v = max(0.0, min(1.0, music_v * self._duck_factor * self._dim * self._music_fade))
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
        sound_v = self._volumes()[1]
        self._last_sfx_vol = sound_v
        for k, snd in self._sfx.items():
            try:
                snd.set_volume(sound_v * _base_volume(k))
            except Exception:
                pass
        self._apply_channel_volumes()

    def preload_sfx(self, name: str) -> "pygame.mixer.Sound | None":
        """Load a single sound effect (one of sfx_files) into the cache and apply its volume."""
        snd = self._sfx.get(name)
        if snd is not None:
            return snd
        try:
            ext = ".ogg" if name.startswith("ambience_") else ".wav"
            snd = self._am.get_sound(f"{name}{ext}")
        except Exception:
            return None
        self._sfx[name] = snd
        try:
            snd.set_volume(self._volumes()[1] * _base_volume(name))
        except Exception:
            pass
        return snd

    def _take(self, name: str) -> "pygame.mixer.Sound | None":
        """One of the takes of `name`, never the one that played last."""
        last = self._last_take.get(name)
        files = [f for f in take_files(name) if f != last] or [name]
        file = self._rand.choice(files)
        self._last_take[name] = file
        return self.preload_sfx(file) or self.preload_sfx(name)

    # SFX ----------------------------------------------------------------
    def play(self, name: str, loops: int = 0, volume: float = 1.0) -> None:
        """Play effect `name`; `volume` scales it for this play."""
        self._start(self._take(name) if loops == 0 else self.preload_sfx(name), volume, loops)

    @staticmethod
    def _start(snd: "pygame.mixer.Sound | None", volume: float, loops: int = 0) -> None:
        if snd is None:
            return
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

        climbs = step > 0 and COMBO_SFX.get(name) == grp
        self._start((self.preload_sfx(f"{name}_c{step}") if climbs else None) or self._take(name), volume)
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

    def play_world(self, meta_data: dict, level: int | str | None, has_water: bool) -> None:
        """The music and the ambience of the world a level lies in. A new world's
        track fades in; the same one goes on and comes back up from a dim."""
        self.play_music(music_for(meta_data, level=level), loops=-1, fade_ms=1200, with_underwater=has_water)
        self.dim_music(1.0, 45)
        self.play_world_ambience(ambience_for(meta_data), fade_frames=40)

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


def audible() -> Optional[AudioService]:
    """The service, or None under the test suite and where there is no sound."""
    if os.environ.get("NINJA_GAME_TESTING") == "1":
        return None
    try:
        return AudioService.get()
    except Exception:  # pragma: no cover - audio optional
        return None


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
    "LEGACY_MUSIC",
    "MENU_MUSIC",
    "TAKES",
    "UNDERWATER_AMBIENCE",
    "WORLD_AMBIENCE",
    "WORLD_MUSIC",
    "ambience_for",
    "audible",
    "earshot_volume",
    "earshot_volume_for",
    "finale_levels",
    "music_for",
    "sfx_files",
    "surface_step_sfx",
    "take_files",
    "ui_sound",
    "underwater_track_for",
]
