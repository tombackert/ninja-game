import json
import os
import pygame

from scripts import web_runtime
from scripts.logger import get_logger
from scripts.version import VERSION

log = get_logger("settings")

# "classic": always eases back to the player. "calm": see Game.update_camera.
CAMERA_STYLES = ("classic", "calm")

# World viewport size in game pixels (HUD stays canonical 640x360).
CAMERA_ZOOMS = ("classic", "close")
CAMERA_ZOOM_SIZES = {"classic": (640, 360), "close": (480, 270)}

# Defaults that never matched the keys the game reacts to (Space was listed as
# a jump key, X as dash and C as shoot, while Space dashed and X shot): a saved
# binding still equal to one of them was never chosen, so loading replaces it
# with today's default.
OLD_DEFAULT_BINDINGS = {
    "GameState": {
        "jump": [pygame.K_UP, pygame.K_w, pygame.K_SPACE],
        "dash": [pygame.K_x],
        "shoot": [pygame.K_c],
    },
}


class Settings:
    SETTINGS_FILE = "data/settings.json"

    def __init__(self):
        # Default settings
        caps = web_runtime.capabilities()
        self._music_volume = caps.default_music_volume
        self._sound_volume = caps.default_sound_volume
        self._selected_level = 0
        self._mp_mode = "race"  # last multiplayer mode hosted: "race", "coop" or "duel"
        self.selected_editor_level = 0
        self.selected_weapon = 0
        self.selected_gear = 0
        self.selected_skin = 0
        self.show_perf_overlay = True
        self._ghost_enabled = True
        self._ghost_mode = "best"  # "best" or "last"
        self._camera_style = "classic"  # one of CAMERA_STYLES
        self._camera_zoom = "close"  # one of CAMERA_ZOOMS
        self._fullscreen = False  # GPU-scaled fullscreen (scripts/displayManager.apply_window_mode)
        # The version whose "What's new" the player has seen; a new player starts up to date
        self._whats_new_seen = VERSION
        self._dirty = False
        self.playable_levels = {
            0: True,
            1: False,
            2: False,
            3: False,
            4: False,
            5: False,
            6: False,
            7: False,
            8: False,
            9: False,
            10: False,
        }
        # Default key bindings (using pygame key integers for backend simplicity)

        self.key_bindings = {
            "MenuState": {
                "menu_up": [pygame.K_UP, pygame.K_w],
                "menu_down": [pygame.K_DOWN, pygame.K_s],
                "menu_select": [pygame.K_RETURN, pygame.K_KP_ENTER],
                "menu_quit": [pygame.K_ESCAPE],
                "menu_back": [pygame.K_BACKSPACE],
                "options_left": [pygame.K_LEFT, pygame.K_a],
                "options_right": [pygame.K_RIGHT, pygame.K_d],
                "accessories_switch": [pygame.K_TAB],
            },
            "GameState": {
                "pause_toggle": [pygame.K_ESCAPE],
                "debug_toggle": [pygame.K_F1],
                "net_hud_toggle": [pygame.K_F2],
                # The one table of the game's keys: KeyboardManager plays the
                # moves from it, the InputRouter names the actions the replay
                # records (and multiplayer's), the control hints show it
                "left": [pygame.K_LEFT, pygame.K_a],
                "right": [pygame.K_RIGHT, pygame.K_d],
                "jump": [pygame.K_UP, pygame.K_w],
                "dash": [pygame.K_SPACE],
                "roll": [pygame.K_DOWN, pygame.K_s],
                "shoot": [pygame.K_x],
                "restart": [pygame.K_r],
                "checkpoint": [pygame.K_p],
            },
            "PauseState": {
                "pause_close": [pygame.K_ESCAPE],
                "pause_menu": [pygame.K_m],
                "pause_restart": [pygame.K_r],
                "menu_up": [pygame.K_UP, pygame.K_w],
                "menu_down": [pygame.K_DOWN, pygame.K_s],
                "menu_select": [pygame.K_RETURN, pygame.K_KP_ENTER],
            },
        }
        self.load_settings()

    @property
    def music_volume(self):
        return self._music_volume

    @music_volume.setter
    def music_volume(self, value):
        new_val = max(0.0, max(0.0, min(1.0, round(value * 10) / 10)))
        if new_val != self._music_volume:
            self._music_volume = new_val
            self._dirty = True
            self.flush()

    @property
    def sound_volume(self):
        return self._sound_volume

    @sound_volume.setter
    def sound_volume(self, value):
        new_val = max(0.0, max(0.0, min(1.0, round(value * 10) / 10)))
        if new_val != self._sound_volume:
            self._sound_volume = new_val
            self._dirty = True
            self.flush()

    @property
    def selected_level(self):
        return self._selected_level

    @selected_level.setter
    def selected_level(self, value):
        new_val = max(0, value)
        if new_val != self._selected_level:
            self._selected_level = new_val
            self._dirty = True
            self.flush()

    @property
    def mp_mode(self) -> str:
        """The multiplayer mode the player last hosted with (the next host starts in it)."""
        return self._mp_mode

    @mp_mode.setter
    def mp_mode(self, value: str) -> None:
        if value in ("race", "coop", "duel") and value != self._mp_mode:
            self._mp_mode = value
            self._dirty = True
            self.flush()

    @property
    def ghost_enabled(self) -> bool:
        return self._ghost_enabled

    @ghost_enabled.setter
    def ghost_enabled(self, value: bool) -> None:
        new_val = bool(value)
        if new_val != self._ghost_enabled:
            self._ghost_enabled = new_val
            self._dirty = True
            self.flush()

    @property
    def ghost_mode(self) -> str:
        return self._ghost_mode

    @ghost_mode.setter
    def ghost_mode(self, value: str) -> None:
        if value in ("best", "last") and value != self._ghost_mode:
            self._ghost_mode = value
            self._dirty = True
            self.flush()

    @property
    def camera_style(self) -> str:
        return self._camera_style

    @camera_style.setter
    def camera_style(self, value: str) -> None:
        if value in CAMERA_STYLES and value != self._camera_style:
            self._camera_style = value
            self._dirty = True
            self.flush()

    @property
    def camera_zoom(self) -> str:
        return self._camera_zoom

    @camera_zoom.setter
    def camera_zoom(self, value: str) -> None:
        if value in CAMERA_ZOOMS and value != self._camera_zoom:
            self._camera_zoom = value
            self._dirty = True
            self.flush()

    @property
    def whats_new_unseen(self) -> bool:
        """True after an update until the player opens "What's new"."""
        return self._whats_new_seen != VERSION

    def mark_whats_new_seen(self) -> None:
        if self._whats_new_seen != VERSION:
            self._whats_new_seen = VERSION
            self._dirty = True
            self.flush()

    @property
    def fullscreen(self) -> bool:
        return self._fullscreen

    @fullscreen.setter
    def fullscreen(self, value: bool) -> None:
        new_val = bool(value)
        if new_val != self._fullscreen:
            self._fullscreen = new_val
            self._dirty = True
            self.flush()

    def set_editor_level(self, value):
        self.selected_editor_level = max(0, value)

    def get_selected_editor_level(self):
        return self.selected_editor_level

    def set_level_to_playable(self, level):
        """Legacy API used by older code paths to unlock a level.

        Delegates to ProgressTracker so that dynamic progression
        logic remains the single source of truth. Retains dict update for
        backward compatibility with any code still reading settings directly.
        """
        if level in self.playable_levels and not self.playable_levels[level]:
            self.playable_levels[level] = True
            self._dirty = True
            self.flush()
        # Delegate to progress tracker
        # (lazy import to avoid circular import at module load)
        try:  # pragma: no cover - defensive
            if "PYTEST_CURRENT_TEST" in os.environ:
                # Tests manage unlock flow explicitly; avoid side-effects
                return
            from scripts.progress_tracker import get_progress_tracker

            tracker = get_progress_tracker()
            if level not in tracker.unlocked:
                tracker.unlocked.add(level)
                # Sync tracker back to settings
                tracker._sync_settings()
        except Exception as e:  # pragma: no cover - safety guard
            log.warn("ProgressTracker delegation failed", e)

    def get_playable_levels(self):
        return self.playable_levels

    def is_level_playable(self, level):
        """Deprecated: Use ProgressTracker.is_unlocked.

        Provides a transparent bridge for legacy callers by delegating to the
        active ProgressTracker instance if initialized. Falls back to the
        local settings map otherwise (e.g., during very early startup or tests).
        """
        # Attempt delegation; avoid during tests for deterministic expectations.
        if "PYTEST_CURRENT_TEST" not in os.environ:
            try:  # pragma: no cover - defensive
                from scripts.progress_tracker import get_progress_tracker

                tracker = get_progress_tracker()
                return tracker.is_unlocked(level)
            except Exception as e:  # pragma: no cover
                log.warn("Delegation to ProgressTracker failed, falling back", e)
        return self.playable_levels.get(level, False)

    def load_settings(self):
        """Load settings from the JSON file."""
        if os.path.exists(self.SETTINGS_FILE):
            try:
                with open(self.SETTINGS_FILE, "r") as f:
                    data = json.load(f)
                    self._music_volume = data.get("music_volume", self._music_volume)
                    self._sound_volume = data.get("sound_volume", self._sound_volume)
                    self._selected_level = data.get("selected_level", self._selected_level)
                    if data.get("mp_mode") in ("race", "coop", "duel"):
                        self._mp_mode = data["mp_mode"]
                    self.selected_editor_level = data.get("selected_editor_level", self.selected_editor_level)
                    self.selected_weapon = data.get("selected_weapon", self.selected_weapon)
                    self.selected_gear = data.get("selected_gear", self.selected_gear)
                    self.selected_skin = data.get("selected_skin", self.selected_skin)
                    # Migration safety: clamp equip indices to current lists
                    # (WEAPONS was re-cut when the gear category was added).
                    try:
                        from scripts.collectableManager import CollectableManager as _CM

                        if not (0 <= self.selected_weapon < len(_CM.WEAPONS)):
                            self.selected_weapon = 0
                        if not (0 <= self.selected_gear < len(_CM.GEAR)):
                            self.selected_gear = 0
                        if not (0 <= self.selected_skin < len(_CM.SKINS)):
                            self.selected_skin = 0
                    except Exception:  # pragma: no cover - defensive
                        pass
                    self.show_perf_overlay = data.get("show_perf_overlay", self.show_perf_overlay)
                    self._ghost_enabled = bool(data.get("ghost_enabled", self._ghost_enabled))
                    self._ghost_mode = str(data.get("ghost_mode", self._ghost_mode))
                    camera_style = data.get("camera_style", self._camera_style)
                    if camera_style in CAMERA_STYLES:
                        self._camera_style = camera_style
                    camera_zoom = data.get("camera_zoom", self._camera_zoom)
                    if camera_zoom in CAMERA_ZOOMS:
                        self._camera_zoom = camera_zoom
                    self._fullscreen = bool(data.get("fullscreen", self._fullscreen))
                    # Saves from before "What's new" existed count as an update
                    self._whats_new_seen = str(data.get("whats_new_seen", ""))
                    playable_levels = data.get("playable_levels", {})
                    # Every saved level, not only the defaults (levels 11+ were dropped on restart)
                    for level, playable in playable_levels.items():
                        if str(level).isdigit():
                            self.playable_levels[int(level)] = playable

                    # Merge loaded bindings with defaults (deep merge to preserve defaults for missing keys)
                    loaded_bindings = data.get("key_bindings", {})
                    for state, binds in loaded_bindings.items():
                        if state in self.key_bindings:
                            for action, keys in binds.items():
                                if keys == OLD_DEFAULT_BINDINGS.get(state, {}).get(action):
                                    self._dirty = True  # an old default: the new one replaces it
                                    continue
                                self.key_bindings[state][action] = keys

            except (json.JSONDecodeError, IOError) as e:
                log.warn("Error loading settings; regenerating", e)
                self._dirty = True
                self.flush()
        else:
            self._dirty = True
            self.flush()

    def save_settings(self):  # backward compatibility; now conditional
        if self._dirty:
            self.flush()

    def flush(self):
        """Write settings to disk if dirty and clear dirty flag."""
        if not self._dirty:
            return
        data = {
            "music_volume": self._music_volume,
            "sound_volume": self._sound_volume,
            "selected_level": self._selected_level,
            "mp_mode": self._mp_mode,
            "selected_editor_level": self.selected_editor_level,
            "selected_skin": self.selected_skin,
            "selected_weapon": self.selected_weapon,
            "selected_gear": self.selected_gear,
            "playable_levels": {str(k): v for k, v in self.playable_levels.items()},
            "show_perf_overlay": self.show_perf_overlay,
            "ghost_enabled": self._ghost_enabled,
            "ghost_mode": self._ghost_mode,
            "camera_style": self._camera_style,
            "camera_zoom": self._camera_zoom,
            "fullscreen": self._fullscreen,
            "whats_new_seen": self._whats_new_seen,
            "key_bindings": self.key_bindings,
        }
        try:
            payload = json.dumps(data, indent=4)
            os.makedirs(os.path.dirname(self.SETTINGS_FILE), exist_ok=True)
            with open(self.SETTINGS_FILE, "w") as f:
                f.write(payload)
            web_runtime.sync_web_file(self.SETTINGS_FILE, payload)
            self._dirty = False
            log.debug("Settings flushed")
        except IOError as e:
            log.error("Error saving settings", e)


settings = Settings()
