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

from scripts import hd, map_format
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
    map: str = ""  # how the level played then (map_format.play_hash); "" in runs from before it was kept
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
            "map": self.map,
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
            map=str(data.get("map", "")),
            inputs=data.get("inputs", []),
            snapshots=data.get("snapshots", {}),
            visual_frames=data.get("visual_frames", []),
        )


class ReplayRecording:
    """Active recording session."""

    def __init__(self, level: str, skin: str, seed: int, map_hash: str = ""):
        self.data = ReplayData(level=level, skin=skin, seed=seed, duration_frames=0, map=map_hash)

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


class Pace:
    """How far the player is ahead of a ghost, or behind it, measured on its path:
    the time the ghost was where the player is now, against the time it is now.

    The place on the path only moves on, never back: after a fall the player has
    to get there again before the split changes.
    """

    REACH = (10, 22)  # px around the player within which the ghost came by the same way
    AHEAD = 120  # ticks of the path looked at from the last place on
    LOST = 45  # ticks off the path after which the rest of it is searched, too

    def __init__(self, xs: List[float], ys: List[float]) -> None:
        self.xs, self.ys = xs, ys
        self.at = 0
        self.lost = 0
        self.ticks: Optional[int] = None  # behind the ghost (negative: ahead), None before the first meeting

    def _first(self, x: float, y: float, until: int) -> Optional[int]:
        rx, ry = self.REACH
        xs, ys = self.xs, self.ys
        for i in range(self.at, until):
            if abs(xs[i] - x) <= rx and abs(ys[i] - y) <= ry:
                return i
        return None

    def update(self, x: float, y: float, tick: int) -> None:
        end = len(self.xs)
        i = self._first(x, y, min(end, self.at + self.AHEAD))
        if i is None:
            self.lost += 1
            if self.lost < self.LOST or self.lost % 15:
                return
            i = self._first(x, y, end)  # another way round
            if i is None:
                return
        self.lost = 0
        # Where it came closest; its last moment there, as it may stop and wait:
        # until it goes on, the player is ahead
        rx, ry = self.REACH
        near: float = rx + ry
        while i < end:
            dx, dy = abs(self.xs[i] - x), abs(self.ys[i] - y)
            if dx > rx or dy > ry:
                break
            if dx + dy <= near:
                near, self.at = dx + dy, i
            i += 1
        self.ticks = tick - self.at

    @property
    def ms(self) -> Optional[int]:
        return None if self.ticks is None else round(self.ticks * 1000 / 60)


def _path_of(snapshots: Dict[str, Dict[str, Any]], frames: int) -> tuple[List[float], List[float]]:
    """Where a recorded run was at every tick, from its snapshots (one in ten ticks)."""
    marks = []
    for tick, snap in snapshots.items():
        players = snap.get("players") or ()
        if players:
            marks.append((int(tick), players[0]["pos"]))
    marks.sort()
    xs: List[float] = []
    ys: List[float] = []
    for (t0, a), (t1, b) in zip(marks, marks[1:]):
        for k in range(t1 - t0):
            u = k / (t1 - t0)
            xs.append(a[0] + (b[0] - a[0]) * u)
            ys.append(a[1] + (b[1] - a[1]) * u)
    if marks:
        rest = max(1, frames - len(xs))
        xs += [marks[-1][1][0]] * rest
        ys += [marks[-1][1][1]] * rest
    return xs, ys


class ReplayGhost:
    """Renders a ghost by re-simulating inputs."""

    _TINT_COLOR = (100, 220, 255, 180)
    # What the timer card names as the time to beat: (label, ms), None for the best time
    target: Optional[tuple[str, int]] = None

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
        self.pace = Pace(*_path_of(data.snapshots, data.duration_frames))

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
    """The world's companion, who walks ahead (docs/story.md): a run of this level
    that reaches the flag at exactly the gold medal's time.

    The run is a real one (tools/gold_runs.py): the ninja's own moves at their own
    speed, tick by tick on the level's clock, so whoever does the same wins gold.
    Where gold leaves time to spare, the companion stands and looks back. At the
    flag it waits a moment for the player, then it is gone down the road.

    Before all gold medals of the world are won (`revealed=False`) it is a dark
    figure against the light, as in the level select; once it has joined the
    ninja it wears its own colours.

    Purely visual: it reads positions, with no RNG or physics.
    """

    BODY = (16, 20, 38, 236)
    LIGHT = (255, 214, 110, 255)  # the gold on the edge that the light falls on
    OWN_ALPHA = 205  # of its own colours, once it has joined
    AT_FLAG = 75  # ticks it waits at the flag
    LEAVE = 24  # ticks it takes to be gone
    TRAIL_TICKS = 8  # a dash leaves golden afterimages that fade out over this many ticks
    TRAIL_ALPHA = 215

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
        self.target = ("GOLD", self.gold_ms) if gold_ms > 0 else None
        self.revealed = bool(revealed)
        self._actions = actions
        self._decode(track)
        self.gold_frames = len(self._xs) - 1  # the tick it touches the flag
        self.pace = Pace(self._xs, self._ys)
        self.entity = GhostPlayer(self.game, self._place(0), (8, 15), 998, CM.skin_index(skin_path))
        self._sprites: Dict[tuple, pygame.Surface] = {}
        self._trail: List[tuple] = []  # (tick, x, y, picture, flip) of the last dash
        self.reset()

    def _decode(self, track: Dict[str, Any]) -> None:
        """Place and flags at every tick from the track's keyframes: start=[x, y, flags],
        d=[ticks, dx, dy, flags, ...], each relative to the one before."""
        x, y, flags = (int(v) for v in track.get("start", (0, 0, 0)))
        xs, ys, fl = [float(x)], [float(y)], [flags]
        d = track.get("d", ())
        for i in range(0, len(d) - 3, 4):
            n, dx, dy = int(d[i]), int(d[i + 1]), int(d[i + 2])
            for k in range(1, n):
                xs.append(x + dx * k / n)
                ys.append(y + dy * k / n)
            fl += [fl[-1]] * (n - 1)
            x, y = x + dx, y + dy
            xs.append(float(x))
            ys.append(float(y))
            fl.append(int(d[i + 3]))
        self._xs, self._ys, self._flags = xs, ys, fl

    def _place(self, tick: int) -> tuple[float, float]:
        return self._xs[tick], self._ys[tick]

    def _pose(self, flags: int) -> None:
        self.entity.flip = bool(flags & 1)
        idx = flags >> 1
        action = self._actions[idx] if idx < len(self._actions) else "idle"
        if self.entity.action != action:
            self.entity.set_action(action)

    def reset(self) -> None:
        self.tick = 0
        self._trail = []
        self.entity.pos = list(self._place(0))
        self._pose(self._flags[0])

    @property
    def presence(self) -> float:
        """1 while it runs and waits at the flag, then down to 0 as it goes on ahead."""
        gone = self.tick - self.gold_frames - self.AT_FLAG
        return 1.0 if gone <= 0 else max(0.0, 1.0 - gone / self.LEAVE)

    def step(self) -> None:
        """Advance the companion one game tick."""
        self.tick += 1
        entity = self.entity
        last = self.gold_frames
        entity.pos = list(self._place(min(self.tick, last)))
        if self.tick <= last:
            self._pose(self._flags[self.tick])
        else:  # it turns round to whoever comes after it
            if entity.action != "idle":
                entity.set_action("idle")
                entity.flip = not entity.flip
        if entity.animation:
            entity.animation.update()
            if entity.action == "dash" and self.tick % 2 == 0:
                self._trail.append((self.tick, *entity.pos, entity.animation.img(), entity.flip))
        if self._trail:
            self._trail = [e for e in self._trail if self.tick - e[0] < self.TRAIL_TICKS]

    def _sprite(self, img: pygame.Surface, flip: bool, kind: str) -> pygame.Surface:
        """`img` as the companion ("body") or as what its dash leaves behind ("trail")."""
        key = (id(img), flip, kind, self.revealed)
        sprite = self._sprites.get(key)
        if sprite is None:

            def paint(picture: pygame.Surface, fine: int = hd.DENSITY) -> pygame.Surface:
                src = pygame.Surface(picture.get_size(), pygame.SRCALPHA)
                src.blit(pygame.transform.flip(picture, True, False) if flip else picture, (0, 0))
                if kind == "trail":
                    return _filled(pygame.mask.from_surface(src), self.LIGHT)
                # It falls from ahead and above onto its back, as it runs on
                return _against_the_light(src, fine, -1 if flip else 1, self._body(src))

            sprite = self._sprites[key] = hd.derive(paint(img, 1), img, paint)
        return sprite

    def _body(self, src: pygame.Surface) -> pygame.Surface:
        if not self.revealed:
            return _filled(pygame.mask.from_surface(src), self.BODY)
        src.fill((255, 248, 225, self.OWN_ALPHA), special_flags=pygame.BLEND_RGBA_MULT)
        return src

    def render(self, surface: pygame.Surface, offset: tuple[int, int]) -> None:
        presence = self.presence
        if not self.entity.animation or presence <= 0.0:
            return
        for tick, x, y, img, flip in self._trail:
            age = self.tick - tick
            if age > 0:
                sprite = self._sprite(img, flip, "trail")
                sprite.set_alpha(round(self.TRAIL_ALPHA * (1 - age / self.TRAIL_TICKS)))
                self.entity.blit_sprite(surface, sprite, offset, pos=(x, y), flip=False, scale=(1.0, 1.0))
        sprite = self._sprite(self.entity.animation.img(), self.entity.flip, "body")
        sprite.set_alpha(round(255 * presence))
        self.entity.blit_sprite(surface, sprite, offset, flip=False, scale=(1.0, 1.0))


def _filled(mask: pygame.mask.Mask, color: tuple[int, int, int, int]) -> pygame.Surface:
    return mask.to_surface(setcolor=color, unsetcolor=(0, 0, 0, 0))


def _against_the_light(src: pygame.Surface, fine: int, facing: int, body: pygame.Surface) -> pygame.Surface:
    """`body` with light on the upper edge and the back of the figure `src` (one
    game pixel wide, `fine` in the picture), the rest as it is."""
    mask = pygame.mask.from_surface(src)
    shade = mask.copy()
    for k in range(1, fine + 1):
        for shift in ((0, k), (facing * k, 0)):
            moved = pygame.mask.Mask(mask.get_size())
            moved.draw(mask, shift)
            shade = shade.overlap_mask(moved, (0, 0))
    edge = mask.copy()
    edge.erase(shade, (0, 0))
    body.blit(_filled(edge, CompanionGhost.LIGHT), (0, 0))
    return body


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
        self.lessons: Optional[Any] = None  # the shadow that shows the tutorial's moves (scripts/lessons.py)
        self.best_data: Optional[ReplayData] = None
        self.last_data: Optional[ReplayData] = None
        # Level that best_data / last_data belong to and which of the two are
        # known, so a respawn reuses them instead of reading the files again
        self._data_level: Optional[str] = None
        self._data_known: set[str] = set()
        self._ghost_tick: Optional[int] = None  # game tick the ghost last advanced on
        self.tick_counter = 0
        self._map_key: Optional[str] = None  # the map file _map_hash was read from
        self._map_hash = ""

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
        self.lessons = self._lessons(level_str, skin)
        self._ghost_tick = None

        if not self._ghosts_enabled():
            self.recording = None
            return

        self.recording = ReplayRecording(level_str, skin, seed, self._read_map_hash())
        self.tick_counter = 0

        # (against a boss a ghost would fight one who is not there)
        if getattr(self.game, "boss", None) is not None:
            return

        mode = getattr(global_settings, "ghost_mode", "best")
        own = ("last", "best") if mode == "last" else ("best", "last")
        # Default ("best"): until gold is won the world's companion runs ahead,
        # to be caught up with; from then on your own best run. Not in the very
        # first level until it is cleared once, so learning stays unhurried.
        first_steps = level_str == "0" and not self._has_cleared(level)
        chase = mode == "gold" or (mode == "best" and not self._has_gold(level) and not first_steps)
        self.ghost = (
            (self._companion_ghost(level) if chase else None)
            or self._own_ghost(level_str, own)
            or (self._companion_ghost(level) if mode == "best" and not first_steps else None)
        )
        if isinstance(self.ghost, CompanionGhost):
            self.lessons = None  # the companion runs ahead and does the same moves

    def _lessons(self, level: str, skin: str) -> Optional[Any]:
        """The moves that the level's hints have shown, if there are any."""
        bundle = _load_gold_tracks(self.gold_ghosts_path)
        tracks = bundle.get("lessons", {}).get(level)
        if not tracks:
            return None
        from scripts.lessons import Lessons

        return Lessons(self.game, tracks, list(bundle.get("actions", ())), skin)

    def _own_ghost(self, level: str, kinds: tuple[str, ...]) -> Optional[ReplayGhost]:
        """The player's best or last run, the first of `kinds` there is on today's map."""
        for kind in kinds:
            source = self._replay(level, kind)
            if source is not None and self._on_this_map(source):
                ghost = ReplayGhost(self.game, source)
                if kind == "last":
                    ghost.target = ("LAST", round(source.duration_frames * 1000 / 60))
                return ghost
        return None

    def _read_map_hash(self) -> str:
        """map_format.play_hash of the level that is loaded, read once per map."""
        path = getattr(getattr(self.game, "tilemap", None), "loaded_path", None)
        if path != self._map_key:
            try:
                self._map_hash = map_format.play_hash(path) if path else ""
            except (OSError, ValueError):
                self._map_hash = ""
            self._map_key = path
        return self._map_hash

    def _on_this_map(self, data: ReplayData) -> bool:
        """Whether the run was made on the level as it is now: one from before a
        change would run through walls and over gaps. A run that does not say
        (from before `ReplayData.map`) has to start at the start, end at a flag and
        keep out of the rock."""
        now = self._read_map_hash()
        if not now:
            return True
        if data.map:
            return data.map == now
        xs, ys = _path_of(data.snapshots, 0)
        start = getattr(self.game, "level_start", None)
        flags = getattr(self.game, "flags", None)
        if not xs or not start or not flags:
            return True
        if abs(xs[0] - start[0]) > 2 or abs(ys[0] - start[1]) > 2:
            return False
        if min(max(abs(f.x - xs[-1]), abs(f.y - ys[-1])) for f in flags) > 112:  # (a dash of ten ticks away)
            return False
        solid = self.game.tilemap.solid_check
        marks = (snap["players"][0]["pos"] for snap in data.snapshots.values() if snap.get("players"))
        return not any(solid((x + 4, y + 7)) for x, y in marks)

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

        if self.tick_counter == 0:
            # Keys held since before the run began (a restart on the run) are
            # part of it: only their press would be recorded otherwise
            held = zip(("left", "right"), getattr(self.game, "movement", ()))
            inputs = [side for side, down in held if down and side not in inputs] + list(inputs)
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
        ghost = self.ghost if self._ghosts_enabled() else None
        if ghost is None and self.lessons is None:
            return
        tick = getattr(self.game, "tick", None)
        if tick is not None and tick == self._ghost_tick:
            return
        self._ghost_tick = tick
        player = getattr(self.game, "player", None)
        if ghost is not None:
            ghost.step()
            if player is not None and not getattr(self.game, "dead", 0):
                ghost.pace.update(player.pos[0], player.pos[1], ghost.tick)
        if self.lessons is not None and player is not None:
            self.lessons.step(player)

    def render_ghost(self, surface, offset):
        self.step_ghost()
        if self.ghost and self._ghosts_enabled():
            self.ghost.render(surface, offset)
        if self.lessons is not None:
            self.lessons.render(surface, offset)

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


__all__ = ["CompanionGhost", "Pace", "ReplayManager", "ReplayRecording", "ReplayGhost", "ReplayData", "FrameSample"]
