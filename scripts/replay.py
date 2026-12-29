"""Replay and ghost playback system.

Refactored to perform true deterministic re-simulation of the ghost entity
using recorded inputs and snapshots. Snapshot frequency is increased to
minimize correction drift/teleporting.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Any

import pygame

from scripts import hd
from scripts.rng_service import RNGService
from scripts.settings import settings as global_settings
from scripts.snapshot import SnapshotService
from scripts.entities import Player

# 3: the recorded actions are what the keys did (settings.key_bindings is the
# one table of keys). Before, Space dashed but was recorded as "jump", and X
# shot but was recorded as "dash": tools that read version 2 replays sort the
# presses out against the snapshots (tools/trailer.py Run, tools/worlds/calibrate).
REPLAY_VERSION = 3
EXACT_ACTIONS_VERSION = 3
GOLD_GHOSTS_FILE = Path("data/gold_ghosts.json")
_GOLD_CACHE: Dict[str, dict] = {}


def _load_gold_tracks(path: Path) -> dict:
    """Load and cache precomputed gold-pace companion tracks from disk."""
    key = str(path)
    cached = _GOLD_CACHE.get(key)
    if cached is not None:
        return cached
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("levels"), dict):
            _GOLD_CACHE[key] = data
            return data
    except Exception:
        pass
    return {}


def exact_actions(data: dict) -> bool:
    """Whether a replay's recorded "jump" and "dash" are the presses that happened."""
    return int(data.get("version", 1)) >= EXACT_ACTIONS_VERSION


@dataclass(slots=True)
class FrameSample:
    """Single frame of replay data (Legacy Visual Ghost)."""

    x: float
    y: float
    flip: bool
    action: str
    anim_frame: int

    def to_dict(self) -> dict:
        return {
            "x": round(self.x, 4),
            "y": round(self.y, 4),
            "flip": self.flip,
            "action": self.action,
            "anim": self.anim_frame,
        }

    @classmethod
    def from_dict(cls, payload: dict) -> "FrameSample":
        return cls(
            x=float(payload.get("x", 0.0)),
            y=float(payload.get("y", 0.0)),
            flip=bool(payload.get("flip", False)),
            action=str(payload.get("action", "idle")),
            anim_frame=int(payload.get("anim", 0)),
        )


@dataclass
class ReplayData:
    """Full replay container (Inputs + Snapshots)."""

    level: str
    skin: str
    seed: int
    duration_frames: int
    inputs: List[Dict[str, Any]] = field(default_factory=list)  # [{"tick": N, "inputs": ["left", ...]}, ...]
    snapshots: Dict[str, Dict[str, Any]] = field(default_factory=dict)  # tick -> serialized snapshot

    # Kept for legacy load compatibility
    visual_frames: List[Any] = field(default_factory=list)

    def to_json(self) -> dict:
        return {
            "version": REPLAY_VERSION,
            "level": self.level,
            "skin": self.skin,
            "seed": self.seed,
            "duration_frames": self.duration_frames,
            "inputs": self.inputs,
            "snapshots": self.snapshots,
        }

    @classmethod
    def from_json(cls, data: dict) -> "ReplayData":
        return cls(
            level=str(data.get("level", "0")),
            skin=str(data.get("skin", "default")),
            seed=int(data.get("seed", 0)),
            duration_frames=int(data.get("duration_frames", 0)),
            inputs=data.get("inputs", []),
            snapshots=data.get("snapshots", {}),
            visual_frames=data.get("visual_frames", []),
        )


class ReplayRecording:
    """Active recording session."""

    def __init__(self, level: str, skin: str, seed: int):
        self.data = ReplayData(level=level, skin=skin, seed=seed, duration_frames=0)

    def capture_frame(
        self, tick: int, player: Any, inputs: List[str], snapshot: Optional[Any] = None, optimized: bool = True
    ):
        # Capture Inputs
        self.data.inputs.append({"tick": tick, "inputs": inputs})

        # Capture Snapshot
        # Logic: If `snapshot` object is passed, it's assumed to be already captured.
        # However, the caller (ReplayManager.update) calls SnapshotService.capture().
        # We should move the capture call inside here OR update ReplayManager to pass the flag.
        # ReplayManager calls capture() then calls capture_frame().
        # To avoid double capture or refactoring caller too much:
        # If the snapshot passed is ALREADY optimized (by the caller knowing), we just serialize.
        # But currently ReplayManager calls capture() without args.

        # Wait, `ReplayManager.update` calls `SnapshotService.capture(self.game)`.
        # It does NOT pass `optimized`.
        # So we receive a FULL snapshot.
        # We should strip it here? No, the user asked to PUSH logic into SnapshotService.
        # This means ReplayManager should call `capture(optimized=True)`.

        if snapshot:
            serialized = SnapshotService.serialize(snapshot)
            # If we received a full snapshot but want optimized, we could strip here,
            # BUT the goal is performance, so we should have captured it optimized in the first place.
            # See ReplayManager.update below.

            # Legacy strip logic removal (handled by upstream capture)
            self.data.snapshots[str(tick)] = serialized

        self.data.duration_frames += 1


class GhostPlayer(Player):
    """A player entity that doesn't spawn effects but simulates movement."""

    def __init__(self, game, pos, size, id, skin_idx=0):
        # Initialize base Player but suppress heavy init if needed
        # We need it to behave exactly like Player for physics
        # lives=1, respawn_pos=pos provided to satisfy Player.__init__ signature
        super().__init__(game, pos, size, id, lives=1, respawn_pos=list(pos))
        self.skin = skin_idx
        # Persistent input state flags
        self.input_left = False
        self.input_right = False

    def update_inputs(self, inputs: List[str]):
        for inp in inputs:
            if inp == "left":
                self.input_left = True
            if inp == "stop_left":
                self.input_left = False
            if inp == "right":
                self.input_right = True
            if inp == "stop_right":
                self.input_right = False

    # No landing thumps, splashes or dust from the ghost (Player.feedback)
    FEEDBACK = False

    # The ghost moves through the live world but is not part of it: it never
    # kills an enemy by landing on it and nothing hurts it (no lost life, hit
    # sound or screenshake). Bounces and knockbacks of the recorded run come
    # back with the next snapshot correction (ReplayGhost.step).
    def stomp(self, prev_bottom: float) -> bool:
        return False

    def take_hit(self, cause: str, source_x: float | None = None) -> bool:
        return False

    def render(self, surf, offset=(0, 0)):
        # Ghost specific render override handled by wrapper
        super().render(surf, offset)


class ReplayGhost:
    """Renders a ghost by re-simulating inputs."""

    _TINT_COLOR = (100, 220, 255, 180)

    def __init__(self, game_instance, data: ReplayData):
        self.game = game_instance
        self.data = data
        self.tick = 0

        start_pos = (0, 0)
        start_snap = self.data.snapshots.get("0")
        if start_snap:
            snap = SnapshotService.deserialize(start_snap)
            if snap.players:
                start_pos = snap.players[0].pos

        from scripts.collectableManager import CollectableManager as CM

        skin_idx = CM.skin_index(data.skin)

        self.entity = GhostPlayer(self.game, start_pos, (8, 15), 999, skin_idx)
        self.input_map = {entry["tick"]: entry["inputs"] for entry in self.data.inputs}
        self._tint_cache: Dict[tuple, pygame.Surface] = {}

    def step_and_render(self, surface: pygame.Surface, offset: tuple[int, int]):
        self.step()
        self.render(surface, offset)

    def step(self):
        """Advance the ghost by one simulation tick."""
        if self.tick >= self.data.duration_frames:
            # Ghost idle at finish line
            if self.entity.action != "idle":
                self.entity.set_action("idle")

            # Animate in place
            if self.entity.animation:
                self.entity.animation.update()
            return

        # print(f"[DEBUG] Ghost Tick {self.tick} Pos {self.entity.pos}")

        # 1. Apply Snapshot Correction (Sync)
        if str(self.tick) in self.data.snapshots:
            snap_data = self.data.snapshots[str(self.tick)]
            snap = SnapshotService.deserialize(snap_data)
            if snap.players:
                p_snap = snap.players[0]
                self.entity.pos = list(p_snap.pos)
                self.entity.velocity = list(p_snap.velocity)
                self.entity.flip = p_snap.flip
                self.entity.set_action(p_snap.action)
                self.entity.lives = p_snap.lives
                self.entity.air_time = p_snap.air_time
                self.entity.jumps = p_snap.jumps
                self.entity.wall_slide = p_snap.wall_slide
                self.entity.dashing = p_snap.dashing
                self.entity.breath = p_snap.breath
                self.entity.swim_cooldown = p_snap.swim_cooldown
                self.entity.kick_side, self.entity.kick_y = p_snap.kick_side, p_snap.kick_y

        # 2. Apply Inputs (Persistent State)
        inputs = self.input_map.get(self.tick, [])
        self.entity.update_inputs(inputs)

        # Map persistent state to frame movement
        movement = [self.entity.input_left, self.entity.input_right]

        # Triggers are instant
        jump = False
        dash = False
        roll = False
        for inp in inputs:
            if inp == "jump":
                jump = True
            if inp == "dash":
                dash = True
            if inp == "roll":
                roll = True

        # The ghost shares the live game object, so its physics would draw
        # from the gameplay RNG (dash particles) and could bump the death
        # counter. Restore both so the ghost never changes the live run.
        rng = RNGService.get()
        rng_state = rng.get_state()
        dead = self.game.dead

        if jump:
            self.entity.jump()
        if dash:
            self.entity.dash()
        if roll:
            self.entity.roll()

        # 3. Run Physics Update (carry ghost on moving platforms using live platform delta)
        hazards = getattr(self.game, "hazards", None)
        if hazards is not None and getattr(hazards, "platforms", None):
            hazards.carry_ghost(self.entity)
        frame_movement = (movement[1] - movement[0], 0)
        self.entity.update(self.game.tilemap, frame_movement)

        rng.set_state(rng_state)
        self.game.dead = dead

        self.tick += 1

    def render(self, surface: pygame.Surface, offset: tuple[int, int]):
        self._render_tinted(surface, offset)

    def _render_tinted(self, surface: pygame.Surface, offset: tuple[int, int]):
        if not self.entity.animation:
            return

        base_img = self.entity.animation.img()
        if not base_img:
            return

        anim_key = (self.entity.action, int(self.entity.animation.frame), self.entity.flip)

        tinted = self._tint_cache.get(anim_key)
        if not tinted:
            flip = self.entity.flip

            def tint(picture: pygame.Surface) -> pygame.Surface:
                out = pygame.transform.flip(picture, True, False) if flip else picture.copy()
                tint_surf = pygame.Surface(out.get_size(), pygame.SRCALPHA)
                tint_surf.fill(self._TINT_COLOR)
                out.blit(tint_surf, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
                return out

            tinted = hd.derive(tint(base_img), base_img, tint)
            tinted.set_alpha(self._TINT_COLOR[3])

            self._tint_cache[anim_key] = tinted

        # Turned like the ninja it shadows (a roll, an air jump's flip)
        self.entity.blit_sprite(surface, tinted, offset, flip=False, scale=(1.0, 1.0))

    def reset(self):
        self.tick = 0


class CompanionGhost:
    """The world's companion running ahead at exact gold-medal pace.

    Before all gold medals of the world are won (`revealed=False`), the
    companion appears as a dark silhouette with a crisp warm-gold rim,
    matching the mystery outline in the level select (docs/story.md). Once
    the companion has joined the ninja, they appear in full warm-gold tint.

    Purely visual: O(1) keyframe interpolation, zero RNG or physics mutation.
    """

    _SILHOUETTE_FILL = (22, 30, 52, 180)
    _SILHOUETTE_RIM = (255, 216, 102, 235)
    _REVEALED_RIM = (255, 216, 102, 165)
    _REVEALED_ALPHA = 190

    def __init__(
        self,
        game_instance,
        track: Dict[str, Any],
        actions: List[str],
        skin_path: str,
        *,
        gold_ms: int = 0,
        revealed: bool = False,
    ) -> None:
        from scripts.collectableManager import CollectableManager as CM

        self.game = game_instance
        self.skin_path = skin_path
        self.gold_ms = int(gold_ms)
        self.revealed = bool(revealed)
        self.gold_frames = max(1, int(track.get("gold_frames", 1)))
        self.src_frames = max(1, int(track.get("src_frames", 1)))
        self._actions = actions

        # Decode flat delta-encoded stream: start=[x0, y0, flags0], d=[dt, dx, dy, flags, ...]
        start = track.get("start", [0, 0, 0])
        x0, y0, f0 = int(start[0]), int(start[1]), int(start[2])
        times: List[int] = [0]
        xs: List[float] = [float(x0)]
        ys: List[float] = [float(y0)]
        flags: List[int] = [f0]
        d = track.get("d", ())
        t_cur, x_cur, y_cur = 0, x0, y0
        for i in range(0, len(d) - 3, 4):
            t_cur += int(d[i])
            x_cur += int(d[i + 1])
            y_cur += int(d[i + 2])
            times.append(t_cur)
            xs.append(float(x_cur))
            ys.append(float(y_cur))
            flags.append(int(d[i + 3]))

        self._times = times
        self._xs = xs
        self._ys = ys
        self._flags = flags
        self._cursor = 0
        self.tick = 0

        skin_idx = CM.skin_index(skin_path)
        self.entity = GhostPlayer(self.game, (xs[0], ys[0]), (8, 15), 998, skin_idx)
        self._sprite_cache: Dict[tuple, pygame.Surface] = {}
        self.reset()

    def _apply_flags(self, flag_bits: int) -> None:
        self.entity.flip = bool(flag_bits & 1)
        idx = flag_bits >> 1
        action = self._actions[idx] if 0 <= idx < len(self._actions) else "idle"
        if self.entity.action != action:
            self.entity.set_action(action)

    def reset(self) -> None:
        self.tick = 0
        self._cursor = 0
        self.entity.pos = [self._xs[0], self._ys[0]]
        self._apply_flags(self._flags[0])

    def step(self) -> None:
        """Advance the companion one game tick along the gold-paced trajectory."""
        if self.tick >= self.gold_frames:
            self.entity.pos = [self._xs[-1], self._ys[-1]]
            if self.entity.action != "idle":
                self.entity.set_action("idle")
            if self.entity.animation:
                self.entity.animation.update()
            return

        self.tick += 1
        src_t = self.tick * self.src_frames / self.gold_frames
        times = self._times
        last = len(times) - 1

        if last <= 0 or src_t >= times[last]:
            self.entity.pos = [self._xs[last], self._ys[last]]
            self._apply_flags(self._flags[last])
        else:
            c = self._cursor
            while c + 1 < last and times[c + 1] < src_t:
                c += 1
            self._cursor = c
            t0, t1 = times[c], times[c + 1]
            u = (src_t - t0) / (t1 - t0) if t1 > t0 else 0.0
            self.entity.pos = [
                self._xs[c] + (self._xs[c + 1] - self._xs[c]) * u,
                self._ys[c] + (self._ys[c + 1] - self._ys[c]) * u,
            ]
            self._apply_flags(self._flags[c])

        if self.entity.animation:
            self.entity.animation.update()

    def step_and_render(self, surface: pygame.Surface, offset: tuple[int, int]) -> None:
        self.step()
        self.render(surface, offset)

    def render(self, surface: pygame.Surface, offset: tuple[int, int]) -> None:
        if not self.entity.animation:
            return
        base_img = self.entity.animation.img()
        if not base_img:
            return

        anim_key = (self.entity.action, int(self.entity.animation.frame), self.entity.flip, self.revealed)
        sprite = self._sprite_cache.get(anim_key)
        if sprite is None:
            flip = self.entity.flip
            revealed = self.revealed

            def paint(picture: pygame.Surface) -> pygame.Surface:
                src = pygame.transform.flip(picture, True, False) if flip else picture.copy()
                mask = pygame.mask.from_surface(src)
                out = pygame.Surface(src.get_size(), pygame.SRCALPHA)
                rim_col = self._REVEALED_RIM if revealed else self._SILHOUETTE_RIM
                rim = mask.to_surface(setcolor=rim_col, unsetcolor=(0, 0, 0, 0))
                for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                    out.blit(rim, (ox, oy))
                # Clear the interior so the rim stays strictly on the 1-px outer
                # edge and never bleeds into the translucent body fill.
                cutout = mask.to_surface(setcolor=(255, 255, 255, 255), unsetcolor=(0, 0, 0, 0))
                out.blit(cutout, (0, 0), special_flags=pygame.BLEND_RGBA_SUB)
                if revealed:
                    # True companion colors at ghost translucency inside the golden rim
                    fade = pygame.Surface(src.get_size(), pygame.SRCALPHA)
                    fade.fill((255, 248, 225, self._REVEALED_ALPHA))
                    src.blit(fade, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
                    out.blit(src, (0, 0))
                    return out
                body = mask.to_surface(setcolor=self._SILHOUETTE_FILL, unsetcolor=(0, 0, 0, 0))
                out.blit(body, (0, 0))
                return out

            sprite = hd.derive(paint(base_img), base_img, paint)
            self._sprite_cache[anim_key] = sprite

        self.entity.blit_sprite(surface, sprite, offset, flip=False, scale=(1.0, 1.0))


class ReplayManager:
    def __init__(self, game, storage_dir=None, gold_ghosts_path=None):
        self.game = game
        self.storage_dir = Path(storage_dir) if storage_dir else Path("data/replays")
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.last_runs_dir = self.storage_dir / "last_runs"
        self.last_runs_dir.mkdir(parents=True, exist_ok=True)
        self.gold_ghosts_path = Path(gold_ghosts_path) if gold_ghosts_path is not None else GOLD_GHOSTS_FILE

        self.recording: Optional[ReplayRecording] = None
        self.ghost: Optional[Any] = None
        self.best_data: Optional[ReplayData] = None
        self.last_data: Optional[ReplayData] = None
        # Level that best_data / last_data belong to and which of the two are
        # known, so a respawn reuses them instead of reading the files again
        self._data_level: Optional[str] = None
        self._data_known: set[str] = set()
        self._ghost_tick: Optional[int] = None  # game tick the ghost last advanced on
        self.tick_counter = 0

    def _has_gold(self, level: int | str) -> bool:
        """Whether the player has already won gold on `level`."""
        try:
            from scripts import companions

            timer = getattr(self.game, "timer", None)
            best_times = getattr(timer, "best_times", None) if timer is not None else None
            if not isinstance(best_times, dict):
                return False
            return companions.is_gold(level, best_times.get(str(level)))
        except Exception:
            return False

    def _has_cleared(self, level: int | str) -> bool:
        timer = getattr(self.game, "timer", None)
        best_times = getattr(timer, "best_times", None) if timer is not None else None
        return isinstance(best_times, dict) and str(level) in best_times

    def _companion_ghost(self, level: int | str) -> Optional[CompanionGhost]:
        """Build the world's companion gold ghost for `level`, if available."""
        from scripts import companions
        from scripts.level_info import level_info

        info = level_info(level)
        if not info.chapter or info.solo or info.gold_ms <= 0:
            return None
        skin = companions.ahead_in(info.chapter_name)
        if skin is None:
            return None
        assets = getattr(self.game, "assets", None)
        if not assets or f"player/{skin.path}/idle" not in assets:
            return None
        bundle = _load_gold_tracks(self.gold_ghosts_path)
        track = bundle.get("levels", {}).get(str(info.id))
        if not track:
            return None
        actions = list(bundle.get("actions", ()))
        cm = getattr(self.game, "cm", None)
        revealed = bool(cm is not None and cm.get_amount(skin.name) > 0)
        return CompanionGhost(self.game, track, actions, skin.path, gold_ms=info.gold_ms, revealed=revealed)

    def on_level_load(self, level: int | str, player: Any):
        level_str = str(level)
        seed = 0
        skin = self._get_skin(player)
        self.ghost = None
        self._ghost_tick = None

        if not self._ghosts_enabled():
            self.recording = None
            return

        self.recording = ReplayRecording(level_str, skin, seed)
        self.tick_counter = 0

        # (against a boss a ghost would fight one who is not there)
        if getattr(self.game, "boss", None) is not None:
            return

        mode = getattr(global_settings, "ghost_mode", "best")
        if mode == "gold":
            companion = self._companion_ghost(level)
            if companion is not None:
                self.ghost = companion
            else:
                source = self._replay(level_str, "best") or self._replay(level_str, "last")
                if source:
                    self.ghost = ReplayGhost(self.game, source)
        elif mode == "last":
            source = self._replay(level_str, "last") or self._replay(level_str, "best")
            if source:
                self.ghost = ReplayGhost(self.game, source)
        else:
            # Default ("best"): while gold is not yet won, the world's companion
            # runs ahead as a silhouette to catch up to (skipping a first-time
            # tutorial walkthrough on level 0 so learning stays unhurried).
            # Once gold is won (or if no companion track applies), race your own
            # personal best replay.
            tutorial_first = str(level) == "0" and not self._has_cleared(level)
            if not self._has_gold(level) and not tutorial_first:
                self.ghost = self._companion_ghost(level)
            if self.ghost is None:
                source = self._replay(level_str, "best") or self._replay(level_str, "last")
                if source:
                    self.ghost = ReplayGhost(self.game, source)
                elif not tutorial_first:
                    self.ghost = self._companion_ghost(level)

        if self.ghost is not None:
            self.ghost.reset()

    def on_midway_respawn(self):
        """The run goes on from a checkpoint after a death: the ghost runs on with
        the clock. The recording ends, as a replay is one run from start to flag."""
        self.recording = None

    def update(self, player: Any, inputs: List[str]):
        """Called every frame to capture state."""
        if not self.recording:
            return
        if getattr(self.game, "dead", 0):
            return

        # Snapshot every 10 frames (approx 6 times/sec at 60fps)
        # Good balance between smoothness (catching drift early) and performance
        snap = None
        if self.tick_counter % 10 == 0:
            try:
                # Pushed filtering into capture service for performance
                snap = SnapshotService.capture(self.game, optimized=True)
            except Exception:
                pass

        self.recording.capture_frame(self.tick_counter, player, inputs, snap, optimized=True)
        self.tick_counter += 1

    def commit_run(self, new_best: bool):
        if not self.recording or self.recording.data.duration_frames < 10:
            return
        data = self.recording.data
        self._remember(data.level, "last", data)
        self._save(data, "last")
        if new_best:
            self._remember(data.level, "best", data)
            self._save(data, "best")

    def step_ghost(self):
        """Advance the ghost, once per simulation tick: a frame drawn without
        one (the pause screen) must not run it ahead of the player, and a slow
        frame with several must not leave it behind."""
        if self.ghost and self._ghosts_enabled():
            tick = getattr(self.game, "tick", None)
            if tick is None or tick != self._ghost_tick:
                self._ghost_tick = tick
                self.ghost.step()

    def render_ghost(self, surface, offset):
        if self.ghost and self._ghosts_enabled():
            self.step_ghost()
            self.ghost.render(surface, offset)

    def _save(self, data: ReplayData, kind: str):
        path = self._path(data.level, kind)
        # dumps() runs the C encoder; dump() streams through the pure-Python
        # one, ~5x slower (up to ~30 ms per file on the level-end frame)
        with path.open("w") as f:
            f.write(json.dumps(data.to_json()))

    def _replay(self, level: str, kind: str) -> Optional[ReplayData]:
        """The level's best or last replay, read from disk at most once per level."""
        if self._data_level != level or kind not in self._data_known:
            self._remember(level, kind, self._load(level, kind))
        data = self.best_data if kind == "best" else self.last_data
        return data if data and data.level == level else None

    def _remember(self, level: str, kind: str, data: Optional[ReplayData]):
        if self._data_level != level:
            self._data_level, self._data_known = level, set()
            self.best_data = self.last_data = None
        self._data_known.add(kind)
        if kind == "best":
            self.best_data = data
        else:
            self.last_data = data

    def _load(self, level: str, kind: str) -> Optional[ReplayData]:
        path = self._path(level, kind)
        if not path.exists():
            return None
        try:
            with path.open("r") as f:
                return ReplayData.from_json(json.load(f))
        except Exception:
            return None

    def _path(self, level: str, kind: str) -> Path:
        return (self.storage_dir if kind == "best" else self.last_runs_dir) / f"{level}.json"

    def _ghosts_enabled(self) -> bool:
        return bool(getattr(global_settings, "ghost_enabled", True))

    def _get_skin(self, player) -> str:
        try:
            from scripts.collectableManager import CollectableManager as CM

            idx = int(getattr(player, "skin", 0))
            return CM.SKIN_PATHS[idx] if 0 <= idx < len(CM.SKIN_PATHS) else "default"
        except Exception:
            return "default"


__all__ = ["CompanionGhost", "ReplayManager", "ReplayRecording", "ReplayGhost", "ReplayData", "FrameSample"]
