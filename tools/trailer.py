#!/usr/bin/env python3
"""Render the game trailer: an MP4 with sound and a GIF for the README.

Usage (from the repo root):
    python tools/trailer.py              # docs/media/trailer.mp4, trailer.gif, social-preview.png, levels.png
    python tools/trailer.py --sheet      # three stills per shot in one image, a quick check
    python tools/trailer.py --sheet 12-20  # ... of the timeline's items 12 to 20 only
    python tools/trailer.py --levels     # only levels.png, the README's level matrix
    python tools/trailer.py --no-gif

The pictures have HD graphics (scripts/hd.py), as players see the game. That
needs the GPU renderer and so a window, one per render process; on a Linux
machine without a screen, put this in front:
    xvfb-run -a -s "-screen 0 1920x1080x24"
Without a GPU, or with --sd, the software renderer draws them at game size.

Needs ffmpeg on PATH and numpy (the sound mix). Nothing in data/ is
written: settings changes stay in memory and the runs are never recorded
or saved.

Every gameplay shot is a real run, re-simulated through GameState.update()
like live play:

- runs played by hand, from tools/trailer_replays/<level>-<name>.json
  (copied from data/replays/ of a dev checkout or of the desktop app; the
  "evening" runs were played on the evening of the multiplayer session the
  trailer shows), and
- the route plans of the built levels 11-40 (tools/worlds/plans/,
  Shot.run = "plan"), the frame-exact routes the level tools check, and
- the boss fight, played by the scripted ninja of its tests
  (tests/boss_bot.py, Shot.run = "boss").

A replay stores the player's inputs and, every 10 ticks, where the player
was; it does not store the gameplay RNG, so the enemies of a re-simulation
do not move exactly as they did. A hit that never happened would throw the
run off its course, so the player is put back on it at every stored
snapshot (Run.resync). A plan's snapshots come from playing it once
without enemies. The shots are picked where no correction is needed, so
what is on screen is what the run did.

Weapons and gear are not in any run: the weapon shots add the presses
(Shot.fire, Shot.press). So do the flips: a roll press in the air is a
tucked flip, looks only, so the run stays on its course. A shot can hold a
stretch at half speed (Shot.slow), keep the camera on the ninja instead of
the game's lagging one (Shot.follow) and change the skin as it runs
(Shot.skins). The cut runs on the music's beat (160 BPM, 22.5
frames a beat): every item lasts a whole number of beats and the music is
arranged from whole bars of the game's track (MUSIC). The camera frames
`Shot.view` game pixels (480x270 by default, closer or wider per shot),
scaled to 1920x1080 by the renderer with its sub-pixel glide; the overlays
(captions, lower thirds, name tags) use the game's pixel font on a
480x270 grid.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

REPLAYS = os.path.join(ROOT, "tools", "trailer_replays")
OUT_DIR = os.path.join(ROOT, "docs", "media")

OUT_W, OUT_H = 1920, 1080
VIEW_W, VIEW_H = 480, 270  # default world framing and the overlay grid, in game pixels
SCALE = OUT_W // VIEW_W  # overlay grid -> output
FPS = 60
BEAT = 0.375  # s: 160 BPM
PHASE = 0.36  # s: the first beat of the music
GIF_W, GIF_FPS = 640, 15  # 15 = every fourth 60 Hz frame, even cadence; the whole trailer stays small
WEBP_W, WEBP_FPS, WEBP_QUALITY = 960, 15, 75  # exact 2x of 480x270 & 3x of 320x180, full 24-bit RGB (<10 MiB)
ITCH_GIF_MAX_BYTES = 3_000_000  # itch.io per-image upload limit (< 3 MB)
SOCIAL_VIEW = (640, 320)  # GitHub social preview, scaled 2x to 1280x640
GRID_VIEW, GRID_SCALE = (320, 180), 2  # a cell of the level matrix: small on the page, so framed closer
GRID_GAP = 8

INK = (22, 24, 48)  # outline / shadow colour of all trailer text
ACCENT = (232, 110, 60)  # the menus' highlight orange
GHOST_TINT = (100, 220, 255)  # ReplayGhost's tint
WHITE = (255, 255, 255)

# Close-ups, the default and wide shots: whole multiples of the 1920x1080 frame
CLOSE, MID, WIDE = (384, 216), (480, 270), (640, 360)


@dataclass
class Shot:
    """`beats` beats of a level's run, from run tick `start` on."""

    level: int | str  # a map that left the campaign goes by its name
    start: int
    beats: int
    run: str = "best"  # tools/trailer_replays/<level>-<run>.json, "plan" (the route plan) or "boss" (his fight)
    view: tuple[int, int] = MID
    seed: int = 0  # gameplay RNG, i.e. what the enemies do
    # Overlays
    caption: str = ""  # big line at the bottom; runs on across shots that share it
    kicker: str = ""  # lower third: small orange line (the chapter) ...
    title: str = ""  # ... over the white line (the level)
    heading: str = ""  # big line in the middle (a section)
    tag: str = ""  # name tag over the player
    callouts: tuple[str, ...] = ()  # enemy kinds to name on screen
    race: bool = False  # race HUD: timer, YOU and BEST RUN tags
    flash: bool = False  # white flash on the cut
    # The ninja
    skin: int = 0
    weapon: str = "Default"
    gear: str = "None"
    fire: tuple[int, ...] = ()  # frames into the shot at which the ninja uses the weapon
    press: tuple[tuple[int, str], ...] = ()  # extra inputs: (frame into the shot, action)
    sync_until: int | None = None  # frame into the shot from which the run is no longer resynced
    follow: bool = False  # camera on the ninja (eased), not the game's lagging one: for falls and landings
    slow: tuple[int, int] | None = None  # game frames (into the shot) shown at half speed: each held two frames
    skins: tuple[tuple[int, int, str], ...] = ()  # (frame into the shot, skin, name): the skin changes there
    # Others
    ghost: str | None = None  # run raced as the ghost
    rivals: tuple[tuple[str, int, int, str], ...] = ()  # (run, skin, tick offset, tag): other ninjas
    pan: tuple[tuple[float, float], tuple[float, float]] | None = None  # camera centre from, to (world px)
    mute: bool = False


@dataclass
class DuelShot:
    """`beats` beats of a Shadow Duel AI-vs-AI match, from fight tick `start` on."""

    arena: int  # 0=Moonlit Dojo, 1=Twin Pillars, 2=Sky Pagoda
    start: int
    beats: int
    skin0: int = 5  # Shadow
    skin1: int = 2  # Shogun
    policy0: str = "shadow_duel_v3.npz"
    policy1: str = "shadow_duel_apprentice.npz"
    seed: int = 101
    zoom: float = 1.12  # 1.0 = full 416x234 16:9 crop; >1.0 = tighter follow on fighters
    hud: bool = False
    brain_hud: bool = False
    slow: tuple[int, int] | None = None
    caption: str = ""
    kicker: str = ""
    title: str = ""
    heading: str = ""
    flash: bool = False
    mute: bool = False


@dataclass
class Card:
    """A full-screen moment: the title, a menu of the game, the end."""

    kind: str  # "title", "title_teaser", "end", "end_teaser", "levels", "store", "duel_setup"
    beats: int
    bg: Shot | DuelShot | None = None  # gameplay behind it, dimmed
    heading: str = ""
    caption: str = ""


Item = Shot | DuelShot | Card

# The music: (first bar of the game's track, bars) in order. A bar is 4 beats,
# 1.5 s. Bars 0-31 run as they are, 8-31 again, then the quiet bars 32-39
# under the end card, faded out.
MUSIC = [(0, 32), (8, 24), (32, 6)]
MUSIC_TEASER = [(0, 4), (16, 10), (32, 4)]


def section(item) -> str:
    """The part of the trailer an item belongs to, by its lower third's kicker:
    the seven chapters are one part, the enemies belong to the fights. A new
    part starts with a flash and a whoosh."""
    kicker = getattr(item, "kicker", "")
    if kicker.startswith("CHAPTER"):
        return "CHAPTERS"
    return SECTION_OF.get(kicker, kicker)


SECTION_OF: dict[str, str] = {}  # kicker -> the part it belongs to, filled in with the cut


def item_frames(timeline: list[Item]) -> list[int]:
    """Frames of each item: cuts fall on the frame nearest to their beat."""

    def at(beat: int) -> int:
        return 0 if beat == 0 else round((PHASE + beat * BEAT) * FPS)

    out, beat = [], 0
    for item in timeline:
        out.append(at(beat + item.beats) - at(beat))
        beat += item.beats
    return out


# --- the cut --------------------------------------------------------------
# Filled in below the engine (TIMELINE), so the engine reads top to bottom.


def still(level: int | str, tick: int, run: str = "best", seed: int = 0) -> Shot:
    return Shot(level=level, start=tick, beats=0, run=run, seed=seed)


# The README's level matrix, row by row: three frames of real runs per world,
# mixed so that no world sits next to itself and it looks like many levels.
LEVEL_GRID: list[list[Shot]] = [
    [still(41, 150, "plan"), still(14, 300, seed=1), still(12, 450, "plan"), still(20, 300), still(25, 1232, "plan")],
    [still(18, 2250), still(3, 300), still(21, 460, "plan"), still("canyons", 2640, "plan"), still(42, 150, "boss")],
    [
        still(12, 1370, "plan"),
        still(23, 1050, "plan"),
        still("canyons", 1440, "plan"),
        still(7, 150, "dev"),
        still("landing", 300, "plan"),
    ],
]


def boot(hd: bool = True):
    """Start pygame in the repo root (assets load relative to it).

    Returns it and, with `hd` and where there is one, the GPU renderer's context.
    """
    os.environ["SDL_AUDIODRIVER"] = "dummy"
    os.environ["NINJA_GAME_TESTING"] = "1"
    os.chdir(ROOT)
    if not hd:
        os.environ["SDL_VIDEODRIVER"] = "dummy"
    import pygame

    pygame.init()
    from scripts import gpu_renderer

    gpu = None
    if hd and gpu_renderer.init((OUT_W, OUT_H), "Ninja Game (trailer)", vsync=False) is not None:
        gpu = gpu_renderer.context()
    if gpu is None:
        if hd:
            print("No GPU renderer here: the pictures have no HD graphics", file=sys.stderr)
        pygame.display.set_mode((OUT_W, OUT_H))

    from scripts.settings import settings
    from scripts.timer import Timer

    settings.flush = lambda: None  # keep data/settings.json untouched
    Timer.save_best_times = lambda self: None  # and data/best_times.json, should a run reach the flag
    settings.camera_style = "classic"
    settings.selected_gear = 0
    settings.hd_graphics = True  # (only the GPU renderer has them)
    return pygame, gpu


def plan_replay(level: int | str) -> dict:
    """A level's route plan as replay data, its inputs as they are.

    No snapshots: from a played run's, `Run` would take swim strokes for
    jumps that failed and drop them.
    """
    from tools.worlds.route import load_plan

    keys = {-1: "left", 1: "right"}
    inputs, held = [], 0
    for tick, (move, jump, dash) in enumerate(load_plan(level)["frame_list"]):
        actions = []
        if move != held:
            if held:
                actions.append("stop_" + keys[held])
            if move:
                actions.append(keys[move])
            held = move
        if jump:
            actions.append("jump")
        if dash:
            actions.append("dash")
        inputs.append({"tick": tick, "inputs": actions})
    return {"inputs": inputs, "snapshots": {}}


def replay_path(level: int | str, kind: str) -> str:
    return kind if os.path.isabs(kind) else os.path.join(REPLAYS, f"{level}-{kind}.json")


class Run:
    """A replay's inputs, rebuilt into what the player actually did."""

    def __init__(self, level: int | str, kind: str = "best"):
        if kind == "plan":
            self.data = plan_replay(level)
        else:
            with open(replay_path(level, kind)) as f:
                self.data = json.load(f)
        self.snaps = {int(t): s["players"][0] for t, s in self.data["snapshots"].items() if s.get("players")}
        from scripts.replay import exact_actions

        self.events = self._events(self.data["inputs"], exact_actions(self.data))
        self.held = self._held(self.data["inputs"])
        # Where the player really was, every 10 ticks: a played run's own
        # snapshots; a plan's come from playing it without enemies (Studio.plan_sync)
        self.sync = dict(self.snaps)

    def _dash_starts(self) -> set[int]:
        # A dash counts from +-60 towards 0 once per tick, so a snapshot
        # taken during one tells when it started - unless the snapshot ten
        # ticks earlier already saw the same dash.
        starts = set()
        for t, s in self.snaps.items():
            d = s["dashing"]
            prev = self.snaps.get(t - 10, {}).get("dashing", 0)
            if d and prev != d + (10 if d > 0 else -10):
                starts.add(t - (60 - abs(d)))
        return starts

    def _jumped(self, t: int) -> bool:
        """Whether a jump at tick t took off (a jump sets air_time to 5)."""
        nxt = next((u for u in range(t + 1, t + 11) if u in self.snaps), None)
        return nxt is None or self.snaps[nxt]["air_time"] == nxt - t + 5

    def _events(self, inputs, exact: bool = False) -> dict[int, list[str]]:
        starts = self._dash_starts()
        events: dict[int, list[str]] = {}
        for entry in inputs:
            t = entry["tick"]
            for action in entry["inputs"]:
                if action == "dash":
                    starts.discard(t)  # a recorded dash: not one of the mouse's
                elif action == "jump":
                    # Before replay version 3, Space dashed and Up/W jumped,
                    # both recorded as "jump"
                    if not exact and t in starts:
                        starts.discard(t)
                        events.setdefault(t, []).append("dash")
                    if not self._jumped(t):
                        continue
                events.setdefault(t, []).append(action)
        for t in starts:  # mouse dashes: no input recorded at all
            if t >= 0:
                events.setdefault(t, []).insert(0, "dash")
        return events

    @staticmethod
    def _held(inputs) -> list[bool]:
        """Keys already held when the recording started (first seen released)."""
        held: dict[int, bool] = {}
        for entry in inputs:
            for action in entry["inputs"]:
                for i, key in enumerate(("left", "right")):
                    if i not in held and action in (key, "stop_" + key):
                        held[i] = action == "stop_" + key
        return [held.get(0, False), held.get(1, False)]

    def place(self, player) -> None:
        """Put the player in the state the recording starts with (a plan: the spawn)."""
        if 0 not in self.snaps:
            return
        s = self.snaps[0]
        player.pos = list(s["pos"])
        player.velocity = list(s["velocity"])
        for name in ("air_time", "jumps", "wall_slide", "dashing", "flip"):
            setattr(player, name, s[name])

    def resync(self, tick: int, player) -> float:
        """Put the player back on the recorded run at a snapshot tick.

        Returns how far (px) the player was off; the shots are picked where
        that stays 0.
        """
        s = self.sync.get(tick)
        if s is None:
            return 0.0
        off = abs(s["pos"][0] - player.pos[0]) + abs(s["pos"][1] - player.pos[1])
        if off < 0.01:
            return 0.0
        player.pos = list(s["pos"])
        player.velocity = list(s["velocity"])
        for name in (
            "air_time",
            "jumps",
            "wall_slide",
            "dashing",
            "flip",
            "breath",
            "swim_cooldown",
            "kick_side",
            "kick_y",
        ):
            if name in s:
                setattr(player, name, s[name])
        return off

    def feed(self, tick: int, player, movement: list[bool], audio) -> None:
        """Apply one tick's inputs the way KeyboardManager does."""
        for action in self.events.get(tick, ()):
            if action in ("left", "right"):
                movement[action == "right"] = True
            elif action in ("stop_left", "stop_right"):
                movement[action == "stop_right"] = False
            elif action == "jump":
                if player.jump():
                    audio.play(player.jump_kind)
            elif action == "dash":
                player.dash()
            elif action == "shoot":
                player.shoot()
            elif action == "roll":
                player.roll()


class Extras:
    """Stands in for the ReplayManager: draws ghost and rivals, never records or saves."""

    def __init__(self, *puppets):
        self.puppets = [p for p in puppets if p]

    def on_level_load(self, *args):
        pass

    def update(self, *args):
        pass

    def commit_run(self, *args, **kwargs):
        pass

    def abort_current_run(self):
        pass

    def step_ghost(self):
        pass

    def render_ghost(self, surface, offset):
        for puppet in self.puppets:
            puppet.step_and_render(surface, offset)


def make_puppet(game, run: Run, rival: bool, skin: int):
    """A ReplayGhost driven by the rebuilt inputs; a rival is drawn untinted."""
    from scripts.replay import ReplayData, ReplayGhost

    class Rival(ReplayGhost):
        def _render_tinted(self, surface, offset):
            self.entity.render(surface, offset)

    puppet = (Rival if rival else ReplayGhost)(
        game, ReplayData.from_json({"level": "0", "skin": "default", **run.data})
    )
    puppet.data.snapshots = (
        {str(t): {"players": [s]} for t, s in run.sync.items()} if not run.snaps else puppet.data.snapshots
    )
    puppet.input_map = run.events
    run.place(puppet.entity)
    puppet.entity.input_left, puppet.entity.input_right = run.held
    set_skin(puppet.entity, skin)
    return puppet


def set_skin(player, skin: int) -> None:
    """Swap the skin without restarting the current animation."""
    player.skin = skin
    action = player.action
    frame = player.animation.frame if player.animation else 0
    player.action = None
    player.set_action(action or "idle")
    player.animation.frame = frame


def ease_out(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


class Studio:
    """Boots the game and turns the timeline into frames and sound cues."""

    def __init__(self, hd: bool = True):
        self.pg, self.gpu = pygame, _ = boot(hd)
        from scripts.audio_service import AudioService
        from scripts.renderer import Renderer

        self.renderer = Renderer(show_perf=False)
        self.renderer._render_hud = lambda *args, **kwargs: None  # clean frames, no HUD
        self.renderer._hint = lambda *args, **kwargs: None  # nor the tutorial's key hints
        self.out = pygame.Surface((OUT_W, OUT_H))
        self._duel_window = pygame.Surface((OUT_W, OUT_H))
        self.font = {size: pygame.font.Font(os.path.join(ROOT, "data", "font.ttf"), size) for size in (8, 16, 32)}
        self.frame_no = 0  # output frames so far
        self.cues: list[tuple[int, str, float]] = []  # (output frame, sound, volume)
        self.listening = False
        self._sync_cache: dict = {}
        self._pixels: dict = {}  # size -> the picture read back from the GPU
        self._figures: list = []  # of the overlay being drawn (figure, flatten)
        audio = AudioService.get()
        audio.play = self._cue
        audio.play_music = lambda *args, **kwargs: None
        # Filled per frame by a shot: what the overlays point at
        self.view = MID
        self.scroll = (0.0, 0.0)
        self.game = None
        self.run_tick = 0

    def _cue(self, name, loops=0, volume=1.0):
        # Same signature as AudioService.play; the mix scales the trailer's own level by `volume`
        if self.listening and not loops:
            self.cues.append((self.frame_no, name, volume))

    # --- pictures ----------------------------------------------------------
    def paint(self, draw, out, area=None) -> None:
        """What `draw(surface)` draws, onto `out` (its `area`): by the GPU if there is one."""
        area = area or out.get_rect()
        if self.gpu is None:
            draw(out.subsurface(area))
            return
        size = (area[2], area[3])
        target = self.gpu.target_surface("trailer", size)
        draw(target)
        if size not in self._pixels:
            self._pixels[size] = self.pg.Surface(size, 0, 32)
        out.blit(target.to_surface(self._pixels[size]), area)
        self.gpu._frame_id += 1  # (nothing is presented; the texture cache goes by it)

    def paint_duel(self, state, out, crop, area=None) -> None:
        """The part `crop` (px) of a duel's world onto `out` (its `area`)."""
        from scripts import hd
        from scripts.duel.duel_state import VIEW_H, VIEW_W

        def draw(surface):
            if self.gpu is None:
                state.render(self._duel_window)
                self.pg.transform.scale(state._world_surf.subsurface(crop), surface.get_size(), surface)
            else:
                state.render(self.gpu.target_surface("duel_window", (OUT_W, OUT_H)))
                world = self.gpu.target_surface("duel_world", (VIEW_W, VIEW_H), hd.DENSITY)
                surface.draw_even(world, (0, 0, *surface.get_size()), srcrect=tuple(crop))

        self.paint(draw, out, area)

    def figure(self, img, k: int, x: float, y: float) -> None:
        """Put a figure of the game, `k` times its size, on the overlay being drawn
        (`flatten` draws it, as fine as the world)."""
        self._figures.append((img, k, round(x), round(y)))

    def flatten(self, out, layer, scale: int) -> None:
        """An overlay with its figures, `scale` times its size, onto `out`."""
        from scripts import hd

        scale_by = self.pg.transform.scale_by
        out.blit(scale_by(layer, scale), (0, 0))
        for img, k, x, y in self._figures:
            fine = self.gpu is not None and k * scale % hd.DENSITY == 0
            big = scale_by(hd.twin(img), k * scale // hd.DENSITY) if fine else scale_by(img, k * scale)
            out.blit(big, (x * scale, y * scale))
        self._figures.clear()

    # --- world -----------------------------------------------------------
    def stage(self, level: int | str, seed: int, weapon: str = "Default", view=MID, gear: str = "None"):
        """A fresh GameState on `level`, framed to `view`."""
        pygame = self.pg
        from scripts.collectableManager import CollectableManager
        from scripts.rng_service import RNGService
        from scripts.settings import settings
        from scripts.state_manager import GameState

        RNGService.get().seed(seed)
        random.seed(seed)  # screenshake
        settings.selected_level = level
        settings.selected_skin = 0
        settings.selected_weapon = CollectableManager.WEAPONS.index(weapon)
        settings.selected_gear = CollectableManager.GEAR.index(gear)
        settings.ghost_enabled = False
        gs = GameState()
        g = gs.game
        g.players = [g.player]  # one ninja; levels with a second spawn would show it idle
        g.level_card = None  # no level name card over the shots (scripts/transitions.py)
        g.replay = Extras()
        # The weapon and gear on show are owned and equipped as run powerups
        for name in {weapon, gear} - {"Default", "None"}:
            item = CollectableManager._ITEM_DEFS[name]
            setattr(g.cm, item.attr, max(getattr(g.cm, item.attr), item.increment))
        g.cm.ammo = max(g.cm.ammo, 50)
        g.player.run_weapon = weapon
        g.player.run_ammo = 50 if weapon in ("Gun", "Rifle", "Ninja Stars") else 0
        g.player.run_gear = gear
        g.player.run_shield = 1 if gear == "Shield" else 0
        g.player.lives = 99  # a hit the run never took must not end it
        g.BASE_W, g.BASE_H = view
        g.view_w, g.view_h = view
        g._sync_camera_zoom = lambda: None
        g.display = pygame.Surface((view[0] + 1, view[1] + 1), pygame.SRCALPHA)
        g.display_2 = pygame.Surface((view[0] + 1, view[1] + 1), pygame.SRCALPHA)
        return gs

    def plan_sync(self, level: int | str, run: Run) -> None:
        """Snapshots of a route plan played without enemies: the route as planned."""
        key = ("plan", level)
        if key not in self._sync_cache:
            from scripts.snapshot import SnapshotService

            gs = self.stage(level, 0)
            g = gs.game
            g.enemies.clear()
            plan = Run(level, "plan")
            g.movement = list(plan.held)
            sync = {}
            listening, self.listening = self.listening, False
            for tick in range(len(plan.data["inputs"])):
                if g.dead or g.endpoint:
                    break
                if tick % 10 == 0:
                    snap = SnapshotService.serialize(SnapshotService.capture(g, optimized=True))
                    sync[tick] = snap["players"][0]
                plan.feed(tick, g.player, g.movement, g.audio)
                gs.update(1 / FPS)
                while g.hitstop:  # let a hit-stop run out: one tick per recorded input
                    gs.update(1 / FPS)
            self.listening = listening
            self._sync_cache[key] = sync
        run.sync = self._sync_cache[key]

    def load_run(self, level: int | str, kind: str) -> Run:
        run = Run(level, kind)
        if kind == "plan":
            self.plan_sync(level, run)
        return run

    def boss_bot(self, g):
        """The scripted ninja of the boss's tests, one step inside the hall. The fight
        starts at once (without the talk) and is the same every time."""
        from tests.boss_bot import BossBot

        arena = g.boss.arena
        g.boss_met, g.talks = True, False
        g.player.pos[:] = [arena.left + 8.0, arena.bottom - 15.0]
        return BossBot(g, delay=6)

    def frame_camera(self, g) -> None:
        g.scroll = [g.player.rect().centerx - g.BASE_W / 2, g.player.rect().centery - g.BASE_H / 2]

    def shot(self, shot: Shot, frames: int, out=None, render=True):
        """Yield the frames of a gameplay shot, rendered into `out`."""
        from scripts.constants import TRANSITION_MAX

        out = out or self.out
        # The runs first: a route plan's first load plays it on a stage of its
        # own (plan_sync), which would reset the weapon and gear chosen here
        run = None if shot.run == "boss" else self.load_run(shot.level, shot.run)
        ghost = self.load_run(shot.level, shot.ghost) if shot.ghost else None
        rivals = [(self.load_run(shot.level, kind), skin, offset) for kind, skin, offset, _tag in shot.rivals]
        gs = self.stage(shot.level, shot.seed, shot.weapon, shot.view, shot.gear)
        g = gs.game
        extra: dict[int, list[str]] = {}
        for f in shot.fire:
            extra.setdefault(f, []).append("shoot")
        for f, action in shot.press:
            extra.setdefault(f, []).append(action)
        bot = None
        if run is None:
            bot = self.boss_bot(g)
        else:
            run.place(g.player)
            g.movement = list(run.held)
        set_skin(g.player, shot.skin)
        puppets = []
        if ghost:
            puppets.append(make_puppet(g, ghost, rival=False, skin=0))
        for rival, skin, offset in rivals:
            puppet = make_puppet(g, rival, rival=True, skin=skin)
            for _ in range(offset):  # starts `offset` ticks further into its run
                puppet.step()
            puppets.append(puppet)
        g.replay = Extras(*puppets)
        self.puppets = puppets
        self.frame_camera(g)
        scratch = self.pg.Surface((g.BASE_W + 1, g.BASE_H + 1), self.pg.SRCALPHA)
        self.view, self.game = shot.view, g

        tick = 0
        shown = 0  # output frames yielded
        swaps = {f: skin for f, skin, _ in shot.skins}
        self.swapped = None  # frame into the shot of the last skin change
        i = -1
        while shown < frames:
            i += 1
            live = i >= shot.start
            f = i - shot.start
            if f == 0:
                g.popups.clear()  # they only age when they are drawn: none from before the cut
                # Re-equip in case a pre-cut hit dropped the run powerup
                g.player.run_weapon = shot.weapon
                g.player.run_ammo = 50 if shot.weapon in ("Gun", "Rifle", "Ninja Stars") else 0
                g.player.run_gear = shot.gear
                g.player.run_shield = 1 if shot.gear == "Shield" else 0
            if f in swaps:
                set_skin(g.player, swaps[f])
                self.swapped = f
            if not g.dead and not g.hitstop:  # a hit-stop frame runs no tick (Game.hitstop)
                if bot is not None:
                    bot.act()
                else:
                    if shot.sync_until is None or f < shot.sync_until:
                        run.resync(tick, g.player)
                    run.feed(tick, g.player, g.movement, g.audio)
                for action in extra.get(f, ()):
                    if action == "shoot":
                        g.player.shoot()
                    elif action == "jump" and g.player.jump():
                        g.audio.play(g.player.jump_kind)
                    elif action == "dash":
                        g.player.dash()
                    elif action == "roll":  # looks only: a tucked flip in the air, a roll on the ground
                        g.player.roll()
                tick += 1
            self.run_tick = tick
            self.listening = live and not shot.mute
            gs.update(1 / FPS)
            if g.endpoint and g.transition >= TRANSITION_MAX:
                raise SystemExit(f"shot on level {shot.level} runs past the level end")
            if shot.follow:
                r = g.player.rect()
                target = (r.centerx - g.BASE_W / 2, r.centery - g.BASE_H * 0.55)
                cam = getattr(self, "_cam", None) if live and shown else None
                cam = target if cam is None else tuple(c + (t - c) * 0.2 for c, t in zip(cam, target))
                self._cam = cam
                g.scroll = list(cam)
            if shot.pan:
                k = shown / max(1, frames - 1) if live else 0.0
                k = k * k * (3 - 2 * k)
                (x0, y0), (x1, y1) = shot.pan
                g.scroll = [x0 + (x1 - x0) * k - g.BASE_W / 2, y0 + (y1 - y0) * k - g.BASE_H / 2]
            if live:
                self.scroll = tuple(g.scroll)
                self.shot_frame = f
                if render:
                    # (a still picture is not shaken: that bares an edge)
                    self.paint(lambda surface: self.renderer.render(g, surface, clean=not shot.beats), out)
                held = 2 if shot.slow and shot.slow[0] <= f < shot.slow[1] else 1
                clean = out.copy() if held > 1 else None
                for h in range(min(held, frames - shown)):
                    if h:  # the overlays went onto `out`: start the held frame from the clean picture
                        out.blit(clean, (0, 0))
                    shown += 1
                    yield out
            else:
                g.replay.render_ghost(scratch, (0, 0))  # keep ghost and rivals in step
            if not live and i == shot.start - 1 and not shot.pan and bot is None:
                self.frame_camera(g)  # cut in with a settled camera
        self.listening = False

    def duel_shot(self, shot: DuelShot, frames: int, out=None, render=True, *, full_frame: bool = False):
        """Yield the frames of a Shadow Duel AI-vs-AI shot, rendered into `out`."""
        pygame = self.pg
        from scripts.duel.arena import ARENA_H_PX, ARENA_W_PX
        from scripts.duel.bots import make_bot
        from scripts.duel.duel_state import VIEW_H as D_VIEW_H
        from scripts.duel.duel_state import VIEW_W as D_VIEW_W
        from scripts.duel.duel_state import DuelGameState
        from scripts.duel.policy import LiveDuelAgent, NumpyDuelPolicy

        out = out or self.out
        random.seed(shot.seed)
        state = DuelGameState(arena_id=shot.arena, showcase=True, best_of=3)
        state._set_skins(shot.skin0, shot.skin1)
        state.show_brain_hud = shot.brain_hud
        if not shot.hud:
            state._render_hud = lambda *a, **kw: None

        def _make_ctrl(spec: str, seed_off: int):
            if spec.endswith(".npz"):
                path = spec if os.path.isabs(spec) else os.path.join(ROOT, "data", "models", spec)
                pol = NumpyDuelPolicy.load(path)
                return (
                    LiveDuelAgent(pol, temperature=0.62, top_p=0.90, reaction_delay=1, seed=shot.seed + seed_off),
                    None,
                )
            return None, make_bot(spec, seed=shot.seed + seed_off)

        state.agent0, bot0 = _make_ctrl(shot.policy0, 11)
        state.agent1, state.bot1 = _make_ctrl(shot.policy1, 29)
        if state.agent0 is not None:
            state.agent0.reset(state.sim, 0)
        if state.agent1 is not None:
            state.agent1.reset(state.sim, 1)
        if bot0 is not None:
            # Allow scripted bot on fighter 0 if requested
            orig_decide = state._decide_actions

            def _decide_with_bot0():
                _, (a1, t1) = orig_decide()
                t0 = (state.sim.tick % 4) == 0
                if t0:
                    state._bot0_act = bot0.act(state.sim, 0)
                return (getattr(state, "_bot0_act", 0), t0), (a1, t1)

            state._decide_actions = _decide_with_bot0

        # Skip countdown cleanly so start=0 is the first active fight tick
        self.listening = False
        while state.match.phase == "countdown":
            state.update(1 / FPS)

        # Crop to the cinema band between top/bottom black bars (1920 x 824), or full 16:9 when full_frame=True.
        bar_px = 0 if full_frame else 32 * SCALE  # 128 px top & bottom
        band_h = OUT_H - 2 * bar_px  # 1080 px (full_frame) or 824 px (cinema)
        base_cw = D_VIEW_W
        cw = max(260, round(base_cw / max(1.0, shot.zoom)))
        ch = min(D_VIEW_H, round(cw * band_h / OUT_W))
        ox_world = (ARENA_W_PX - D_VIEW_W) // 2
        oy_world = (ARENA_H_PX - D_VIEW_H) // 2
        cam: tuple[float, float] | None = None

        shown = 0
        i = -1
        while shown < frames:
            i += 1
            live = i >= shot.start
            f = i - shot.start
            self.listening = live and not shot.mute
            state.update(1 / FPS)
            if live:
                self.shot_frame = f
                if render:
                    if shot.hud or shot.brain_hud:
                        self.paint(state.render, out)
                    else:
                        f0, f1 = state.sim.fighters[0], state.sim.fighters[1]
                        mx = (f0.cx + f1.cx) * 0.5 - ox_world
                        my = (f0.cy + f1.cy) * 0.5 - oy_world
                        tx = min(max(mx - cw / 2, 0.0), float(D_VIEW_W - cw))
                        ty = min(max(my - ch / 2, 0.0), float(D_VIEW_H - ch))
                        cam = (
                            (tx, ty) if cam is None else (cam[0] + (tx - cam[0]) * 0.14, cam[1] + (ty - cam[1]) * 0.14)
                        )
                        out.fill((0, 0, 0))
                        crop = pygame.Rect(round(cam[0]), round(cam[1]), cw, ch)
                        self.paint_duel(state, out, crop, pygame.Rect(0, bar_px, OUT_W, band_h))
                held = 2 if shot.slow and shot.slow[0] <= f < shot.slow[1] else 1
                clean = out.copy() if held > 1 else None
                for h in range(min(held, frames - shown)):
                    if h:
                        out.blit(clean, (0, 0))
                    shown += 1
                    yield out
        self.listening = False

    def to_grid(self, x: float, y: float) -> tuple[float, float]:
        """World px -> the overlay grid (480x270) of the frame being drawn."""
        k = VIEW_W / self.view[0]
        return (x - self.scroll[0]) * k, (y - self.scroll[1]) * k

    # --- overlays --------------------------------------------------------
    def layer(self):
        return self.pg.Surface((VIEW_W, VIEW_H), self.pg.SRCALPHA)

    def text(self, layer, text, size, center, color=WHITE, shadow=ACCENT, alpha=255, anchor="center"):
        """Pixel text with a 1px outline and a drop shadow, placed at `center`."""
        pygame = self.pg
        font = self.font[size]
        glyphs = font.render(text, False, color)
        ink = font.render(text, False, INK)
        d = max(1, size // 8)
        w, h = glyphs.get_size()
        surf = pygame.Surface((w + 4 * d, h + 4 * d), pygame.SRCALPHA)
        if shadow:  # sticks out one step below-right of the outline
            surf.blit(font.render(text, False, shadow), (d * 3, d * 3))
        for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, 1), (-1, 1), (1, -1)):
            surf.blit(ink, (d + dx * d, d + dy * d))
        surf.blit(glyphs, (d, d))
        surf.set_alpha(alpha)
        x = center[0] - (surf.get_width() / 2 if anchor == "center" else 0)
        layer.blit(surf, (round(x), round(center[1] - surf.get_height() / 2)))
        return surf.get_width()

    def caption(self, layer, text, age, left, y=VIEW_H - 16):
        """Big line centered at the bottom: slides up, fades cleanly."""
        rise = max(0, 5 - age)
        alpha = min(255, age * 40, left * 40)
        self.text(layer, text, 16, (VIEW_W / 2, y + rise), alpha=alpha)

    def lower_third(self, layer, kicker, title, age, left, title_age, base=VIEW_H - 4):
        """Lower-third anchored at the bottom-left (`base` is the bottom y on the 480x270 grid)."""
        pygame = self.pg
        out = min(1.0, left / 8)
        x = 18
        bar_h = round(24 * ease_out(age / 8) * out)
        if bar_h:
            pygame.draw.rect(layer, ACCENT, (x, base - bar_h, 3, bar_h))

        def slid(a):
            return round(10 * (1 - ease_out((a - 3) / 10))), round(255 * min(1.0, max(0, a - 3) / 6) * out)

        if kicker:
            slide, alpha = slid(age)
            self.text(
                layer, kicker, 8, (x + 8 - slide, base - 21), color=ACCENT, shadow=None, alpha=alpha, anchor="left"
            )
        if title:
            slide, alpha = slid(title_age)
            self.text(layer, title, 16, (x + 7 - slide, base - 8), alpha=alpha, anchor="left")

    def heading(self, layer, text, age, left):
        """A section's name in the middle: punches in, a line runs out under it."""
        pygame = self.pg
        alpha = round(255 * min(1.0, age / 3, left / 6))
        if age < 6:  # overshoot: big, then settles
            k = 1 + 0.35 * (1 - ease_out(age / 6))
            tmp = self.layer()
            self.text(tmp, text, 32, (VIEW_W / 2, VIEW_H / 2 - 8), alpha=alpha)
            big = pygame.transform.scale_by(tmp, k)
            layer.blit(big, (VIEW_W / 2 - big.get_width() / 2, VIEW_H / 2 - big.get_height() / 2))
        else:
            self.text(layer, text, 32, (VIEW_W / 2, VIEW_H / 2 - 8), alpha=alpha)
        w = round(150 * ease_out((age - 3) / 10) * min(1.0, left / 6))
        if w > 0:
            pygame.draw.rect(layer, ACCENT, (VIEW_W / 2 - w, VIEW_H / 2 + 14, 2 * w, 2))

    def tag(self, layer, text, at, color=WHITE, alpha=255):
        """A name tag pointing down at `at` (grid px), clamped inside the cinema frame."""
        pygame = self.pg
        font = self.font[8]
        glyphs = font.render(text, False, color)
        w, h = glyphs.get_width() + 6, glyphs.get_height() + 3
        x = round(min(max(at[0] - w / 2, 2), VIEW_W - w - 2))
        y = round(min(max(at[1] - h - 4, 34), VIEW_H - 34 - h - 3))
        box = pygame.Surface((w, h + 3), pygame.SRCALPHA)
        pygame.draw.rect(box, (*INK, 215), (0, 0, w, h))
        pygame.draw.rect(box, (*color, 255), (0, h - 1, w, 1))
        tip = round(at[0]) - x
        if 2 <= tip <= w - 3:
            pygame.draw.polygon(box, (*INK, 215), [(tip - 2, h), (tip + 2, h), (tip, h + 2)])
        box.blit(glyphs, (3, 1))
        box.set_alpha(alpha)
        layer.blit(box, (x, y))

    def entity_top(self, entity) -> tuple[float, float]:
        r = entity.rect()
        return self.to_grid(r.centerx, r.top - 2)

    def callouts_bottom(self, layer, kinds: tuple[str, ...], age: int, left: int) -> None:
        """Render enemy kind badge(s) anchored cleanly inside the bottom-right cinema bar."""
        pygame = self.pg
        font = self.font[8]
        alpha = round(255 * min(1.0, age / 6, left / 8))
        slide = round(8 * (1 - ease_out(age / 8)))
        x = VIEW_W - 18 + slide
        cy = VIEW_H - 16
        for kind in reversed(kinds):
            label = kind.upper()
            glyphs = font.render(label, False, WHITE)
            pad_x, pad_y = 6, 4
            w = glyphs.get_width() + pad_x * 2
            h = glyphs.get_height() + pad_y * 2
            x -= w
            box = pygame.Surface((w, h), pygame.SRCALPHA)
            pygame.draw.rect(box, (*INK, 235), (0, 0, w, h))
            pygame.draw.rect(box, (*ACCENT, 255), (0, h - 2, w, 2))
            box.blit(glyphs, (pad_x, pad_y - 1))
            box.set_alpha(alpha)
            layer.blit(box, (round(x), round(cy - h / 2)))
            x -= 6

    def race_hud(self, layer, puppets):
        t = self.run_tick / FPS
        self.text(layer, f"{int(t // 60):02}:{t % 60:05.2f}", 16, (VIEW_W / 2, 16), shadow=None)
        you = self.entity_top(self.game.player)
        self.tag(layer, "YOU", you)
        for p in puppets:
            x, y = self.entity_top(p.entity)
            if abs(x - you[0]) < 40 and abs(y - you[1]) < 14:  # stacked over YOU, not on it
                y = min(y, you[1]) - 13
            self.tag(layer, "BEST RUN", (x, y), color=GHOST_TINT)

    def skin_swap(self, layer, shot: Shot, left: int) -> None:
        """Skin name anchored cleanly inside the bottom-left cinema bar (no circles or dots)."""
        pygame = self.pg
        f = self.shot_frame
        current = [(at, name) for at, _, name in shot.skins if at <= f]
        if not current:
            return
        at, name = current[-1]
        age = f - at
        out = min(1.0, left / 8)
        bx, base = 18, VIEW_H - 4
        bar_h = round(24 * ease_out(f / 8) * out)
        if bar_h:
            pygame.draw.rect(layer, ACCENT, (bx, base - bar_h, 3, bar_h))
        kicker_alpha = round(255 * min(1.0, f / 6) * out)
        kicker_text = shot.kicker or f"{len(shot.skins)} SKINS"
        self.text(
            layer, kicker_text, 8, (bx + 8, base - 21), color=ACCENT, shadow=None, alpha=kicker_alpha, anchor="left"
        )
        slide = round(8 * (1 - ease_out(age / 7)))
        name_alpha = round(255 * min(1.0, (age + 1) / 4) * out)
        self.text(layer, name, 16, (bx + 7 - slide, base - 8), alpha=name_alpha, anchor="left")

    def letterbox(self, layer, k):
        h = round(32 * k)
        if h:
            layer.fill((0, 0, 0, 255), (0, 0, VIEW_W, h))
            layer.fill((0, 0, 0, 255), (0, VIEW_H - h, VIEW_W, h))

    # --- cards -----------------------------------------------------------
    def card(self, card: Card, frames: int):
        """Yield the background frames of a card (a dimmed shot or level)."""
        pygame = self.pg
        dim = pygame.Surface((OUT_W, OUT_H), pygame.SRCALPHA)
        dim.fill((*INK, 175 if card.kind in ("end", "end_teaser") else 150))
        if isinstance(card.bg, DuelShot):
            bg = DuelShot(**{**card.bg.__dict__, "mute": True})
            source = self.duel_shot(bg, frames)
        elif card.bg:
            bg = Shot(**{**card.bg.__dict__, "mute": True})
            source = self.shot(bg, frames)
        else:
            gs = self.stage(0, 0)
            g = gs.game
            g.transition = 0
            g.players = []
            g.scroll = [260 - VIEW_W / 2, 150 - VIEW_H / 2]

            def still_level():
                for _ in range(frames):
                    g.step()
                    self.paint(lambda surface: self.renderer.render(g, surface), self.out)
                    yield self.out

            source = still_level()
        for frame in source:
            frame.blit(dim, (0, 0))
            yield frame

    def idle_anims(self, g):
        from scripts.collectableManager import CollectableManager

        return [g.assets[f"player/{p}/idle"].copy() for p in CollectableManager.SKIN_PATHS]

    def run_anims(self, g):
        from scripts.collectableManager import CollectableManager

        return [g.assets[f"player/{p}/run"].copy() for p in CollectableManager.SKIN_PATHS]

    def title_layer(self, layer, i, anims, teaser: bool = False):
        drop = max(0.0, 1 - i / 10)
        y = 102 - round(60 * drop * drop) + (3 if 10 <= i < 14 else 0)
        self.text(layer, "NINJA GAME", 32, (VIEW_W / 2, y))
        if teaser:
            if i >= 12:
                alpha = min(255, (i - 12) * 36)
                self.text(
                    layer,
                    "ONE BLADE. NO MERCY.",
                    8,
                    (VIEW_W / 2, 142),
                    color=ACCENT,
                    shadow=None,
                    alpha=alpha,
                )
        else:
            if i >= 18:
                alpha = min(255, (i - 18) * 32)
                self.text(layer, "A FAST PIXEL-ART PLATFORMER", 8, (VIEW_W / 2, 140), shadow=None, alpha=alpha)
            if i >= 26:
                alpha = min(255, (i - 26) * 32)
                self.text(
                    layer,
                    "CAMPAIGN / SHADOW DUEL / MULTIPLAYER",
                    8,
                    (VIEW_W / 2, 156),
                    color=ACCENT,
                    shadow=None,
                    alpha=alpha,
                )
        if i >= 10:
            img = anims[0].img()
            self.figure(img, 3, VIEW_W / 2 - img.get_width() * 3 / 2, 176)

    def end_layer(self, layer, i, anims, teaser: bool = False):
        drop = max(0.0, 1 - i / 10)
        self.text(layer, "NINJA GAME", 32, (VIEW_W / 2, 62 - round(14 * drop * drop)))
        n = len(anims)
        for k, anim in enumerate(anims):
            delay = (4 + k * 2) if teaser else (6 + k * 3)
            if i < delay:
                continue
            img = anim.img()
            x = VIEW_W / 2 + (k - (n - 1) / 2) * 50
            pop = 1 - ease_out((i - delay) / 8)
            self.figure(img, 3, x - img.get_width() * 3 / 2, 86 - round(10 * pop))
        t1 = 18 if teaser else 32
        t2 = 34 if teaser else 56
        if i >= t1:
            alpha = min(255, (i - t1) * 36)
            self.text(layer, "PLAY FREE NOW", 16, (VIEW_W / 2, 160), alpha=alpha)
            self.text(
                layer,
                "ITCH.IO / WINDOWS / MACOS / LINUX",
                8,
                (VIEW_W / 2, 184),
                color=ACCENT,
                shadow=None,
                alpha=alpha,
            )
        if i >= t2:
            alpha = min(255, (i - t2) * 36)
            self.text(
                layer,
                "OPEN SOURCE / github.com/tombackert/ninja-game",
                8,
                (VIEW_W / 2, 208),
                shadow=None,
                alpha=alpha,
            )

    def menu_panel(self, kind: str):
        """A menu of the game as it looks in the window, 1280x720, and a step function."""
        pygame = self.pg
        from scripts.progress_tracker import get_progress_tracker
        from scripts.settings import settings

        tracker = get_progress_tracker()
        for lvl in list(tracker.levels):
            try:
                tracker.unlock(lvl)
            except Exception:
                pass
        surface = pygame.Surface((1280, 720))
        if kind == "levels":
            from scripts.state_manager import LevelsState

            settings.selected_level = 11
            state = LevelsState()
            state.best_times = {}

            def step(i):
                if i and i % 23 == 0:
                    state.widget.move_down()

        elif kind == "duel_setup":
            from scripts.duel.duel_state import DuelSetupState

            state = DuelSetupState()
            state.update(1 / FPS)

            def step(i):
                if i and i % 24 == 0:
                    state.handle_actions(["menu_right"])

        else:
            from scripts.state_manager import StoreState

            state = StoreState()
            state.cm.coins = 9999
            state.handle_actions(["menu_select"])  # the weapons page
            state.update(1 / FPS)

            def step(i):
                if i and i % 23 == 0:
                    state.handle_actions(["menu_down"])

        def frame(i):
            step(i)
            state.update(1 / FPS)
            self.paint(state.render, surface)
            return surface

        return frame

    def ui_card(self, card: Card, frames: int):
        """A menu shown floating over the dimmed game, scaling in."""
        pygame = self.pg
        panel = self.menu_panel(card.kind)
        shadow = pygame.Surface((1280 + 40, 720 + 40), pygame.SRCALPHA)
        shadow.fill((0, 0, 0, 0))
        pygame.draw.rect(shadow, (0, 0, 0, 120), shadow.get_rect(), border_radius=18)
        for i, frame in enumerate(self.card(card, frames)):
            surf = panel(i)
            k = 0.72 + 0.06 * ease_out(i / 18)
            w, h = round(1280 * k), round(720 * k)
            img = pygame.transform.smoothscale(surf, (w, h))
            x, y = (OUT_W - w) // 2, (OUT_H - h) // 2
            frame.blit(pygame.transform.smoothscale(shadow, (w + 40, h + 40)), (x - 20, y - 6))
            pygame.draw.rect(frame, ACCENT, (x - 4, y - 4, w + 8, h + 8), border_radius=6)
            frame.blit(img, (x, y))
            yield frame

    # --- timeline --------------------------------------------------------
    def frames(self, timeline, first: int = 0, last: int | None = None, *, letterbox: bool = True):
        """Yield every output frame of the timeline (of its items first to last)."""
        pygame = self.pg
        lengths = item_frames(timeline)
        # Overlays that run on across items sharing them: (key, text) -> frames left
        spans: list[dict] = []
        for k, item in enumerate(timeline):
            span = {}
            for key in ("caption", "kicker", "heading"):
                text = getattr(item, key, "")
                if not text:
                    continue
                total = 0
                for nxt, n in zip(timeline[k:], lengths[k:]):
                    if getattr(nxt, key, "") != text:
                        break
                    total += n
                span[key] = total
            spans.append(span)
        ages: dict = {}
        # Up to the title the picture is letterboxed, the captions sit in the bar
        opening = next((k for k, it in enumerate(timeline) if getattr(it, "kind", "") in ("title", "title_teaser")), 0)
        for k, item in enumerate(timeline):
            if k < first or (last is not None and k > last):
                continue
            n = lengths[k]
            prev = timeline[k - 1] if k else None
            # An overlay starts over unless the item before shares it
            for key in ("caption", "kicker", "heading", "title"):
                text = getattr(item, key, "")
                if not text or getattr(prev, key, None) != text or k == first:
                    ages[key] = (0, spans[k].get(key, n))
            if isinstance(item, Shot):
                source = self.shot(item, n)
                anims = None
            elif isinstance(item, DuelShot):
                source = self.duel_shot(item, n, full_frame=not letterbox)
                anims = None
            elif item.kind in ("levels", "store", "duel_setup"):
                source = self.ui_card(item, n)
                anims = None
            else:
                source = self.card(item, n)
                g0 = self.stage(0, 0).game
                anims = self.run_anims(g0) if item.kind in ("end", "end_teaser") else self.idle_anims(g0)
            for i, frame in enumerate(source):
                layer = self.layer()
                if letterbox:
                    # Cinema bars across the cut: text sits on pure black bars
                    self.letterbox(layer, 1.0)
                if isinstance(item, Shot):
                    if item.callouts:
                        self.callouts_bottom(layer, item.callouts, i, n - i)
                    if item.tag:
                        self.tag(layer, item.tag, self.entity_top(self.game.player), alpha=min(255, i * 40))
                    if item.skins:
                        self.skin_swap(layer, item, n - i)
                    for puppet, (_, _, _, tag) in zip(self.puppets[1 if item.ghost else 0 :], item.rivals):
                        if tag:
                            self.tag(layer, tag, self.entity_top(puppet.entity), color=ACCENT, alpha=min(255, i * 40))
                    if item.race:
                        self.race_hud(layer, self.puppets[:1])
                elif isinstance(item, Card) and item.kind in ("title", "title_teaser"):
                    self.title_layer(layer, i, anims, teaser=(item.kind == "title_teaser"))
                    for a in anims:
                        a.update()
                elif isinstance(item, Card) and item.kind in ("end", "end_teaser"):
                    self.end_layer(layer, i, anims, teaser=(item.kind == "end_teaser"))
                    for a in anims:
                        a.update()
                caption_y = VIEW_H - 16 if letterbox else VIEW_H - 20
                lower_base = VIEW_H - 4 if letterbox else VIEW_H - 10
                caption_text = getattr(item, "caption", "")
                if caption_text:
                    age, left = ages["caption"]
                    self.caption(layer, caption_text, age, left, y=caption_y)
                    ages["caption"] = (age + 1, left - 1)
                heading_text = getattr(item, "heading", "")
                if heading_text:
                    age, left = ages["heading"]
                    self.heading(layer, heading_text, age, left)
                    ages["heading"] = (age + 1, left - 1)
                if not getattr(item, "skins", ()) and (getattr(item, "kicker", "") or getattr(item, "title", "")):
                    # The bar stays while the chapter does; a new level's name slides in anew
                    bar_age, left = ages.get("kicker") or ages["title"]
                    title_age, _ = ages.get("title", (bar_age, left))
                    self.lower_third(layer, item.kicker, item.title, bar_age, left, title_age, base=lower_base)
                    for key in ("kicker", "title"):
                        if key in ages:
                            ages[key] = (ages[key][0] + 1, ages[key][1] - 1)
                self.flatten(frame, layer, SCALE)
                if k == 0 and i < 36:
                    fade = pygame.Surface((OUT_W, OUT_H), pygame.SRCALPHA)
                    fade.fill((0, 0, 0, round(255 * (1 - i / 36))))
                    frame.blit(fade, (0, 0))
                # A white flash on the title and where a new section starts
                strength = 0
                if getattr(item, "flash", False) or getattr(item, "kind", "") in ("title", "title_teaser"):
                    strength = 210
                elif k > opening and section(item) and section(prev) != section(item):
                    strength = 110
                if strength and i < 8:
                    flash = pygame.Surface((OUT_W, OUT_H), pygame.SRCALPHA)
                    flash.fill((255, 255, 255, round(strength * (1 - i / 8))))
                    frame.blit(flash, (0, 0))
                yield frame
                self.frame_no += 1

    def social(self):
        """1280x640 card for the repo's social preview."""
        pygame = self.pg
        gs = self.stage(1, 0, view=SOCIAL_VIEW)
        g = gs.game
        g.transition = 0
        g.players = []
        g.scroll = [200 - SOCIAL_VIEW[0] / 2, 60 - SOCIAL_VIEW[1] / 2]
        for _ in range(60):
            g.step()
        out = pygame.Surface((SOCIAL_VIEW[0] * 2, SOCIAL_VIEW[1] * 2))
        self.paint(lambda surface: self.renderer.render(g, surface), out)
        layer = pygame.Surface(SOCIAL_VIEW, pygame.SRCALPHA)
        layer.fill((*INK, 130))
        cx = SOCIAL_VIEW[0] / 2
        self.text(layer, "NINJA GAME", 32, (cx, 118))
        self.text(layer, "A FAST PIXEL-ART PLATFORMER IN PURE PYTHON", 8, (cx, 160), shadow=None)
        self.text(layer, "CAMPAIGN / SHADOW DUEL AI / MULTIPLAYER / LEVEL EDITOR", 8, (cx, 178), shadow=None)
        anims = self.idle_anims(g)
        for k, anim in enumerate(anims):
            img = anim.img()
            self.figure(img, 2, cx + (k - (len(anims) - 1) / 2) * 34 - img.get_width(), 214)
        self.flatten(out, layer, 2)
        return out

    def level_grid(self):
        """The README's level matrix, LEVEL_GRID's rows on a dark ground."""
        pygame = self.pg
        w, h = GRID_VIEW[0] * GRID_SCALE, GRID_VIEW[1] * GRID_SCALE
        rows, cols = len(LEVEL_GRID), len(LEVEL_GRID[0])
        grid = pygame.Surface((cols * (w + GRID_GAP) - GRID_GAP, rows * (h + GRID_GAP) - GRID_GAP))
        grid.fill(INK)
        cell = pygame.Surface((w, h))
        for r, row in enumerate(LEVEL_GRID):
            for c, shot in enumerate(row):
                shot = Shot(**{**shot.__dict__, "view": GRID_VIEW})
                for frame in self.shot(shot, 1, cell):
                    grid.blit(frame, (c * (w + GRID_GAP), r * (h + GRID_GAP)))
        return grid

    def _blit_logo(self, surf, cx: int, cy: int) -> None:
        pygame = self.pg
        logo = pygame.image.load(os.path.join(ROOT, "docs", "media", "logo.png"))
        mask = pygame.mask.from_surface(logo)
        shadow = mask.to_surface(setcolor=(12, 14, 30, 190), unsetcolor=(0, 0, 0, 0))
        x = cx - logo.get_width() // 2
        y = cy - logo.get_height() // 2
        for ox, oy in ((0, 4), (4, 4), (-2, 2), (2, 2), (0, 6)):
            surf.blit(shadow, (x + ox, y + oy))
        surf.blit(logo, (x, y))

    def _duel_still(self, shot: DuelShot, out):
        """Render a crisp full-16:9 Shadow Duel still (no letterbox bars) zoomed cleanly onto both fighters."""
        from scripts.duel.arena import ARENA_H_PX, ARENA_W_PX
        from scripts.duel.duel_state import VIEW_H as D_VIEW_H
        from scripts.duel.duel_state import VIEW_W as D_VIEW_W
        from scripts.duel.duel_state import DuelGameState
        from scripts.duel.policy import LiveDuelAgent, NumpyDuelPolicy

        st = DuelGameState(arena_id=shot.arena, showcase=True, best_of=3)
        st._set_skins(shot.skin0, shot.skin1)
        st.show_brain_hud = False
        st._render_hud = lambda *a, **kw: None
        p0 = NumpyDuelPolicy.load(os.path.join(ROOT, "data", "models", shot.policy0))
        p1 = NumpyDuelPolicy.load(os.path.join(ROOT, "data", "models", shot.policy1))
        st.agent0 = LiveDuelAgent(p0, temperature=0.62, top_p=0.90, reaction_delay=1, seed=shot.seed + 11)
        st.agent1 = LiveDuelAgent(p1, temperature=0.62, top_p=0.90, reaction_delay=1, seed=shot.seed + 29)
        st.agent0.reset(st.sim, 0)
        st.agent1.reset(st.sim, 1)
        while st.match.phase == "countdown":
            st.update(1 / FPS)
        for _ in range(shot.start):
            st.update(1 / FPS)
        ox_w = (ARENA_W_PX - D_VIEW_W) // 2
        oy_w = (ARENA_H_PX - D_VIEW_H) // 2
        f0, f1 = st.sim.fighters[0], st.sim.fighters[1]
        cw = round(D_VIEW_W / shot.zoom)
        ch = round(cw * 9 / 16)
        mx = (f0.cx + f1.cx) * 0.5 - ox_w
        my = (f0.cy + f1.cy) * 0.5 - oy_w - 14
        cx = round(min(max(mx - cw / 2, 0.0), float(D_VIEW_W - cw)))
        cy = round(min(max(my - ch / 2, 0.0), float(D_VIEW_H - ch)))
        self.paint_duel(st, out, self.pg.Rect(cx, cy, cw, ch))
        return st

    def itch_gif(self, shots: list[Shot | DuelShot], out_path: str) -> str:
        """Render a full-16:9 pixel-crisp itch.io description GIF (< 3 MB) at 640x360 @ 15 fps."""
        pygame = self.pg
        step = FPS // GIF_FPS
        frame = pygame.Surface((OUT_W, OUT_H))
        palette = (
            "split[a][b];[a]palettegen=max_colors=256:stats_mode=full[p];"
            "[b][p]paletteuse=dither=none:diff_mode=rectangle"
        )
        cmd = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{OUT_W}x{OUT_H}",
            "-r",
            str(GIF_FPS),
            "-i",
            "-",
            "-filter_complex",
            f"scale={GIF_W}:-1:flags=neighbor,{palette}",
            out_path,
        ]
        enc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        assert enc.stdin
        frame_idx = 0
        for item in shots:
            n_frames = round(item.beats * BEAT * FPS)
            source = (
                self.duel_shot(item, n_frames, out=frame, full_frame=True)
                if isinstance(item, DuelShot)
                else self.shot(item, n_frames, out=frame)
            )
            for _ in source:
                if frame_idx % step == 0:
                    enc.stdin.write(pygame.image.tobytes(frame, "RGB"))
                frame_idx += 1
        enc.stdin.close()
        if enc.wait():
            raise SystemExit(f"ffmpeg failed to encode {out_path}")
        size = os.path.getsize(out_path)
        if size >= ITCH_GIF_MAX_BYTES:
            raise SystemExit(f"{out_path} is {size / 1e6:.2f} MB (>= {ITCH_GIF_MAX_BYTES / 1e6:.2f} MB itch.io limit)")
        return out_path

    def itch_assets(self, out_dir: str) -> list[str]:
        """Render zero-stretch 630x500 itch.io covers, 1080p screenshots, and <3 MB gameplay GIFs."""
        pygame = self.pg
        os.makedirs(out_dir, exist_ok=True)
        written: list[str] = []

        # 1. Primary Cover (630x500): Lush Cherry Blossom Sky + Cast, native 16:9 2x center-crop (0% stretch)
        vw, vh = 444, 250
        full = pygame.Surface((vw * 2, vh * 2))
        gs = self.stage(1, 0, view=(vw, vh))
        g = gs.game
        g.transition = 0
        g.players = []
        g.scroll = [175 - vw / 2, 42 - vh / 2]
        for _ in range(60):
            g.step()
        self.paint(lambda surface: self.renderer.render(g, surface), full)
        cov = full.subsurface(((vw * 2 - 630) // 2, 0, 630, 500)).copy()
        dim = pygame.Surface((630, 500), pygame.SRCALPHA)
        dim.fill((*INK, 65))
        cov.blit(dim, (0, 0))
        self._blit_logo(cov, 315, 148)
        layer = pygame.Surface((315, 250), pygame.SRCALPHA)
        self.text(layer, "FAST PIXEL-ART PLATFORMER", 8, (157.5, 128), color=WHITE, shadow=None)
        self.text(layer, "CAMPAIGN / SHADOW DUEL / ONLINE", 8, (157.5, 144), color=ACCENT, shadow=None)
        anims = self.idle_anims(g)
        for idx, sk in enumerate((0, 1, 2, 4, 5, 6, 7)):
            img = anims[sk].img()
            self.figure(img, 2, 157.5 + (idx - 3) * 36 - img.get_width(), 184)
        self.flatten(cov, layer, 2)
        p_cov = os.path.join(out_dir, "cover.png")
        pygame.image.save(cov, p_cov)
        written.append(p_cov)

        # 2. Alternate Cover (630x500): Sky Pagoda Shadow Duel, exact 2x square pixels (0% stretch)
        from scripts.duel.duel_state import VIEW_H as D_VIEW_H
        from scripts.duel.duel_state import VIEW_W as D_VIEW_W

        dummy = pygame.Surface((OUT_W, OUT_H))
        st = self._duel_still(
            DuelShot(
                2,
                268,
                1,
                skin0=1,
                skin1=5,
                policy0="shadow_duel_v3.npz",
                policy1="shadow_duel_apprentice.npz",
                seed=106,
                zoom=1.0,
            ),
            dummy,
        )
        cov_b = pygame.Surface((630, 500))
        self.paint_duel(st, cov_b, pygame.Rect((D_VIEW_W - 315) // 2, D_VIEW_H - 250, 315, 250))
        grad = pygame.Surface((630, 230), pygame.SRCALPHA)
        for y in range(230):
            pygame.draw.line(grad, (*INK, round(140 * max(0.0, 1.0 - y / 230.0))), (0, y), (630, y))
        cov_b.blit(grad, (0, 0))
        self._blit_logo(cov_b, 315, 108)
        layer_b = pygame.Surface((315, 250), pygame.SRCALPHA)
        self.text(layer_b, "CAMPAIGN / SHADOW DUEL / ONLINE", 8, (157.5, 100), color=ACCENT, shadow=None)
        cov_b.blit(pygame.transform.scale_by(layer_b, 2), (0, 0))
        p_cov_b = os.path.join(out_dir, "cover_pagoda.png")
        pygame.image.save(cov_b, p_cov_b)
        written.append(p_cov_b)

        # 3. Hand-curated TIGHT (320x180 -> 1920x1080) Preview Screenshots (clean, zero HUD/text overlap)
        frame = pygame.Surface((OUT_W, OUT_H))
        for filename, item in ITCH_SCREENSHOTS:
            if isinstance(item, DuelShot):
                self._duel_still(item, frame)
            else:
                n_frames = 38 if item.weapon == "Grapple Hook" else 4
                for f_idx, _ in enumerate(self.shot(item, n_frames, out=frame)):
                    if f_idx == n_frames - 1:
                        break
            path = os.path.join(out_dir, filename)
            pygame.image.save(frame, path)
            written.append(path)

        # 4. Crisp full-16:9 <3 MB itch.io description GIFs (640x360 @ 15 fps, dedicated 256-color palette each)
        for filename, shots in ITCH_GIFS:
            path = os.path.join(out_dir, filename)
            self.itch_gif(shots, path)
            written.append(path)
        return written


# --- audio ---------------------------------------------------------------
RATE = 44100
MUSIC_GAIN = 0.9
# The game's own sounds under the music. Swim strokes, breath and the level's
# ambience stay out: under the music they only add noise.
SFX_GAIN = {
    "jump": 0.13,
    "wall_jump": 0.26,
    "double_jump": 0.87,
    "land": 0.21,
    "dash": 0.22,
    "hit": 0.4,
    "stomp": 1.22,
    "shoot": 0.25,
    "sword": 0.25,
    "throw": 0.26,
    "grapple": 0.23,
    "collect": 0.04,
    "coin": 0.14,
    "splash": 0.42,
    "checkpoint": 0.5,
    "heart": 0.82,
    "crumble": 0.19,
    "spring": 0.55,
    "level_clear": 0.68,
    "boss_roar": 0.43,
    "boss_leap": 0.25,
    "boss_slam": 0.45,
    "boss_charge": 0.2,
    "boss_hurt": 0.38,
    "boss_defeat": 0.3,
    "ghost_fire": 0.27,
    "blade": 0.19,
    "smoke": 0.18,
}


def read_wav(path):
    """A 16-bit WAV as float stereo samples, shape (n, 2)."""
    import numpy as np

    with wave.open(path) as w:
        assert w.getframerate() == RATE and w.getsampwidth() == 2, path
        channels = w.getnchannels()
        samples = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float64)
    samples = samples.reshape(-1, channels)
    return np.repeat(samples, 2, axis=1) if channels == 1 else samples


def read_audio(path):
    """Decode any audio file (OGG/WAV) via ffmpeg to 44.1 kHz float stereo samples, shape (n, 2)."""
    import numpy as np

    if path.endswith(".wav"):
        return read_wav(path)
    raw = subprocess.check_output(
        ["ffmpeg", "-v", "error", "-i", path, "-f", "s16le", "-acodec", "pcm_s16le", "-ac", "2", "-ar", str(RATE), "-"]
    )
    return np.frombuffer(raw, dtype=np.int16).astype(np.float64).reshape(-1, 2)


def arrange_music(n: int, music=None):
    """The track's bars in `music`'s order, joined with short crossfades, n samples long."""
    import numpy as np

    plan = MUSIC if music is None else music
    track = read_audio(os.path.join(ROOT, "tools", "trailer_replays", "trailer_music.ogg"))
    bar = 4 * BEAT * RATE
    xf = int(0.012 * RATE)
    out = np.zeros((n, 2))
    pos = 0
    for k, (first, bars) in enumerate(plan):
        a = 0 if k == 0 and first == 0 else int(round(PHASE * RATE + first * bar))
        b = int(round(PHASE * RATE + (first + bars) * bar)) if k < len(plan) - 1 else len(track)
        piece = track[a : b + xf].copy()
        if k:  # fade in over the previous piece's tail
            ramp = np.linspace(0, 1, xf)[:, None]
            piece[:xf] *= ramp
            out[pos : pos + xf] *= 1 - ramp[: max(0, min(xf, n - pos))]
        end = min(n, pos + len(piece))
        out[pos:end] += piece[: end - pos]
        pos += b - a
        if pos >= n:
            break
    return out


def synth(kind: str):
    """Trailer sound design: an impact for the title and the end, a whoosh for sections."""
    import numpy as np

    rng = np.random.default_rng(7)
    if kind == "boom":
        t = np.arange(int(1.6 * RATE)) / RATE
        freq = 38 + 70 * np.exp(-t * 18)
        body = np.sin(2 * np.pi * np.cumsum(freq) / RATE) * np.exp(-t * 3.2)
        click = rng.normal(0, 1, len(t)) * np.exp(-t * 60) * 0.35
        x = (body + click) * 0.9
    elif kind == "whoosh":
        n = int(0.55 * RATE)
        t = np.arange(n) / RATE
        noise = rng.normal(0, 1, n)
        # a band sweeping up: noise through a moving one-pole low-pass
        cut = 0.02 + 0.25 * (t / t[-1]) ** 2
        y, acc = np.zeros(n), 0.0
        for i in range(n):
            acc += cut[i] * (noise[i] - acc)
            y[i] = acc
        env = np.sin(np.pi * np.clip(t / t[-1], 0, 1)) ** 2
        x = y * env * 1.6
    elif kind == "riser":
        n = int(1.5 * RATE)
        t = np.arange(n) / RATE
        x = rng.normal(0, 1, n) * (t / t[-1]) ** 3 * 0.25
        x += np.sin(2 * np.pi * (200 * t + 300 * t**2)) * (t / t[-1]) ** 2 * 0.15
    else:
        raise ValueError(kind)
    x = x / (np.abs(x).max() or 1) * 32767 * 0.8
    return np.stack([x, x], axis=1)


SYNTH_GAIN = {"boom": 0.9, "whoosh": 0.35, "riser": 0.4}


def mix(cues, total_frames, path, music=None, fade_s: float = 3.0) -> None:
    """Music, the cued sound effects and the trailer's own, as a 16-bit stereo WAV."""
    import numpy as np

    n = int(total_frames / FPS * RATE)
    out = arrange_music(n, music=music) * MUSIC_GAIN
    sfx = {name: read_wav(os.path.join(ROOT, "data", "sfx", f"{name}.wav")) for name in SFX_GAIN}
    made = {}
    for frame, name, volume in cues:
        if name in sfx:
            clip, gain = sfx[name], SFX_GAIN[name] * volume
        elif name in SYNTH_GAIN:
            clip, gain = made.setdefault(name, synth(name)), SYNTH_GAIN[name]
        else:
            continue
        start = int(frame / FPS * RATE)
        if name == "riser":  # ends on the cue
            start -= len(clip)
        a = max(0, start)
        end = min(n, start + len(clip))
        if end > a:
            out[a:end] += clip[a - start : end - start] * gain
    fade_out = min(n, int(fade_s * RATE))
    if fade_out:
        out[-fade_out:] *= np.linspace(1, 0, fade_out)[:, None]
    out *= min(1.0, 0.89 * 32767 / (np.abs(out).max() or 1))  # peak at -1 dBFS at most
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(np.round(out).astype(np.int16).tobytes())


def sound_design(timeline) -> list[tuple[int, str, float]]:
    """The trailer's own cues: a riser into and an impact on the title, a whoosh
    where a new section (lower third's kicker, a menu) starts, an impact on the end card."""
    cues = []
    at, prev = 0, None
    for item, n in zip(timeline, item_frames(timeline)):
        kind = getattr(item, "kind", "")
        section_ = section(item) or kind
        if kind in ("title", "title_teaser"):
            cues += [(at, "riser", 1.0), (at, "boom", 1.0)]
        elif kind in ("end", "end_teaser"):
            cues.append((at, "boom", 1.0))
        elif section_ and section_ != prev:
            cues.append((at, "whoosh", 1.0))
        prev = section_
        at += n
    return cues


# --- main ----------------------------------------------------------------
def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)


def parse_range(text: str | None, n: int) -> range:
    if not text:
        return range(n)
    a, _, b = text.partition("-")
    return range(int(a), int(b or a) + 1)


def encode_webp(
    master: str, out_path: str, *, width: int = WEBP_W, fps: int = WEBP_FPS, quality: int = WEBP_QUALITY
) -> str:
    """Encode lossless `master` as a pixel-crisp 24-bit animated WebP via Pillow."""
    from PIL import Image

    height = width * OUT_H // OUT_W
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            master,
            "-vf",
            f"fps={fps},scale={width}:{height}:flags=area",  # (HD pixels may be 2.5 of the master's)
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ]
    )
    frame_bytes = width * height * 3
    n_frames = len(raw) // frame_bytes
    if n_frames == 0:
        raise SystemExit(f"ffmpeg produced no frames for {out_path}")
    frames = [
        Image.frombytes("RGB", (width, height), raw[i * frame_bytes : (i + 1) * frame_bytes]) for i in range(n_frames)
    ]
    frames[0].save(
        out_path,
        format="WEBP",
        save_all=True,
        append_images=frames[1:],
        duration=round(1000 / fps),
        loop=0,
        lossless=False,
        method=4,
        quality=quality,
        minimize_size=True,
    )
    return out_path


def get_cut(name: str) -> tuple[list[Item], list[tuple[int, int]], str, float, bool]:
    if name == "teaser":
        return TEASER_TIMELINE, MUSIC_TEASER, "teaser", 1.5, False
    return TIMELINE, MUSIC, "trailer", 3.0, True


def render_segment(studio, timeline: list[Item], items: range, out: str, *, letterbox: bool = True) -> None:
    """Items `items` of the timeline as a lossless video, their sound cues beside it."""
    pygame = studio.pg
    raw = f"-f rawvideo -pix_fmt rgb24 -s {OUT_W}x{OUT_H} -r {FPS} -i -".split()
    lossless = "-c:v libx264rgb -qp 0 -preset ultrafast".split()
    enc = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", *raw, *lossless, out], stdin=subprocess.PIPE)
    assert enc.stdin
    for frame in studio.frames(timeline, first=items.start, last=items.stop - 1, letterbox=letterbox):
        enc.stdin.write(pygame.image.tobytes(frame, "RGB"))
    enc.stdin.close()
    if enc.wait():
        raise SystemExit("ffmpeg failed to encode a segment")
    with open(out + ".json", "w") as f:
        json.dump({"frames": studio.frame_no, "cues": studio.cues}, f)


def render_master(
    cut: str, timeline: list[Item], master: str, tmp: str, jobs: int, sd: bool = False
) -> tuple[int, list]:
    """Render the timeline in `jobs` processes at once and join the pieces."""
    lengths = item_frames(timeline)
    total = sum(lengths)
    # Contiguous runs of items, about the same number of frames each
    bounds, acc, start = [], 0, 0
    for k, n in enumerate(lengths):
        acc += n
        if acc >= total * (len(bounds) + 1) / jobs and k + 1 < len(lengths):
            bounds.append((start, k))
            start = k + 1
    bounds.append((start, len(lengths) - 1))
    procs = []
    for a, b in bounds:
        out = os.path.join(tmp, f"seg-{a:03}.mkv")
        cmd = [sys.executable, os.path.abspath(__file__), "--cut", cut, "--segment", f"{a}-{b}", "--seg-out", out]
        cmd += ["--sd"] if sd else []
        procs.append((a, b, out, subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)))
    cues, listing = [], os.path.join(tmp, "segments.txt")
    with open(listing, "w") as f:
        for a, b, out, proc in procs:
            if proc.wait():
                raise SystemExit(f"segment from item {a} failed")
            offset = sum(lengths[:a])
            with open(out + ".json") as g:
                meta = json.load(g)
            if meta["frames"] != sum(lengths[a : b + 1]):
                raise SystemExit(f"segment from item {a} has {meta['frames']} frames")
            cues += [(offset + frame, name, volume) for frame, name, volume in meta["cues"]]
            f.write(f"file '{out}'\n")
    ffmpeg("-f", "concat", "-safe", "0", "-i", listing, "-c", "copy", master)
    return total, cues


def render(args) -> None:
    studio = Studio(hd=not args.sd)
    pygame = studio.pg
    os.makedirs(OUT_DIR, exist_ok=True)
    w, h = OUT_W, OUT_H

    levels = os.path.join(OUT_DIR, "levels.png")
    if args.levels:
        pygame.image.save(studio.level_grid(), levels)
        print(levels)
        return

    if args.itch:
        itch_dir = args.out or os.path.join(OUT_DIR, "itch")
        for p in studio.itch_assets(itch_dir):
            print(p)
        return

    timeline, music, stem, fade_s, use_letterbox = get_cut(args.cut)

    if args.sheet is not None:
        picks_of = parse_range(args.sheet, len(timeline))
        lengths = item_frames(timeline)
        thumbs = []
        for k in picks_of:
            n = lengths[k]
            picks = {0, n // 2, n - 1}
            for i, frame in enumerate(studio.frames(timeline, first=k, last=k, letterbox=use_letterbox)):
                if i in picks:
                    thumbs.append(pygame.transform.smoothscale(frame, (w // 4, h // 4)))
        rows = (len(thumbs) + 2) // 3
        sheet = pygame.Surface((w // 4 * 3, h // 4 * rows))
        for k, t in enumerate(thumbs):
            sheet.blit(t, (k % 3 * w // 4, k // 3 * h // 4))
        path = args.out or os.path.join(tempfile.gettempdir(), f"{stem}-sheet.png")
        pygame.image.save(sheet, path)
        print(path)
        return

    if args.segment:
        render_segment(
            studio, timeline, parse_range(args.segment, len(timeline)), args.seg_out, letterbox=use_letterbox
        )
        return

    tmp = tempfile.mkdtemp(prefix=f"ninja-{stem}-")
    try:
        master = os.path.join(tmp, "master.mkv")
        total, cues = render_master(args.cut, timeline, master, tmp, args.jobs, args.sd)
        print(f"[{stem}] {total} frames ({total / FPS:.1f}s), {len(cues)} sound cues")

        audio = os.path.join(tmp, "audio.wav")
        mix(cues + sound_design(timeline), total, audio, music=music, fade_s=fade_s)
        mp4 = args.out or os.path.join(OUT_DIR, f"{stem}.mp4")
        # (GitHub warns about files over 50 MB: at CRF 18 the trailer has 55 with HD graphics)
        video = "-c:v libx264 -preset veryslow -crf 21 -tune animation -pix_fmt yuv420p".split()
        # Streaming loudness (-14 LUFS), then a limiter: loudnorm alone lets
        # the hits through over 0 dBFS true peak, which AAC would clip
        sound = "-af loudnorm=I=-14:TP=-1.5:LRA=11,alimiter=limit=0.7:level=false -c:a aac -ar 48000 -b:a 256k".split()
        ffmpeg("-i", master, "-i", audio, *video, *sound, "-movflags", "+faststart", "-shortest", mp4)
        print(mp4)
        if args.out:
            return

        if not args.no_gif:
            if args.cut == "teaser":
                webp = os.path.join(OUT_DIR, f"{stem}.webp")
                # Pixel art: exact 960x540 (2x of 480x270, 3x of 320x180), 15fps, full 24-bit RGB (<10 MiB for GitHub)
                encode_webp(master, webp)
                print(webp)
            else:
                gif = os.path.join(OUT_DIR, f"{stem}.gif")
                # Pixel art: exact 1920/3 = 640x360, 15fps (exact 60/4), 256-color full palette (<10 MiB for GitHub)
                palette = (
                    "split[a][b];[a]palettegen=max_colors=256:stats_mode=full[p];"
                    "[b][p]paletteuse=dither=none:diff_mode=rectangle"
                )
                ffmpeg("-i", master, "-filter_complex", f"fps={GIF_FPS},scale={GIF_W}:-1:flags=neighbor,{palette}", gif)
                print(gif)

        if args.cut == "trailer":
            social = os.path.join(OUT_DIR, "social-preview.png")
            pygame.image.save(studio.social(), social)
            print(social)

            pygame.image.save(studio.level_grid(), levels)
            print(levels)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cut", choices=("trailer", "teaser"), default="trailer", help="which timeline to render")
    parser.add_argument("--sheet", nargs="?", const="", default=None, help="only render a contact sheet (of items A-B)")
    parser.add_argument("--levels", action="store_true", help="only render the README's level matrix")
    parser.add_argument(
        "--itch", action="store_true", help="render itch.io 630x500 covers and 1080p preview screenshots"
    )
    parser.add_argument("--sd", action="store_true", help="without HD graphics, on the software renderer")
    parser.add_argument("--no-gif", action="store_true", help="skip the README animation (WebP/GIF)")
    parser.add_argument("--out", help="write the sheet / only the MP4 here instead")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 4, help="render processes")
    parser.add_argument("--segment", help=argparse.SUPPRESS)
    parser.add_argument("--seg-out", help=argparse.SUPPRESS)
    render(parser.parse_args())


SKY, CAVES, WORLD, SEA, KINGS, MARS, DEEP = (
    "CHAPTER 1 - SKY ISLANDS",
    "CHAPTER 2 - UNDERGROUND",
    "CHAPTER 3 - JOURNEY ACROSS THE WORLD",
    "CHAPTER 4 - THE SEA",
    "CHAPTER 5 - THE DESERT OF KINGS",
    "CHAPTER 6 - ANCIENT MARS",
    "CHAPTER 7 - THE DEEP SEA",
)
MOVES, COMBAT, HAZARDS, DEEP_SEA = "MOVEMENT", "COMBAT", "HAZARDS", "UNDERWATER"
SKINS, ARMORY, WORLDS = "8 SKINS", "ARMORY", "CAMPAIGN"
DUEL_1, DUEL_3 = "TRAINED NEURAL POLICIES", "SHADOW DUEL"
BOSS = "THE FIRST BOSS"
ONLINE = "PLAY ONLINE WITH FRIENDS"
SECTION_OF.update(
    {
        HAZARDS: MOVES,
        DEEP_SEA: MOVES,
        DUEL_1: "DUEL",
        DUEL_3: "DUEL",
    }
)
TIGHT = (320, 180)  # the moves up close: the ninja 6x

ITCH_SCREENSHOTS: list[tuple[str, Shot | DuelShot]] = [
    ("01_sky_islands.png", Shot(41, 118, 1, "plan", view=TIGHT, follow=True, skin=0)),
    ("02_cave_crystals.png", Shot(10, 980, 1, "dev", view=TIGHT, follow=True, skin=4)),
    ("03_cave_labyrinth.png", Shot(9, 1920, 1, "dev", view=TIGHT, follow=True, skin=5)),
    ("04_underwater_kelp.png", Shot(22, 786, 1, "plan", view=TIGHT, follow=True, skin=0)),
    (
        "05_desert_grapple.png",
        Shot(26, 2245, 2, "plan", view=TIGHT, follow=True, skin=3, weapon="Grapple Hook", fire=(30,), sync_until=30),
    ),
    (
        "06_shadow_duel_dojo.png",
        DuelShot(
            0,
            259,
            1,
            skin0=5,
            skin1=2,
            policy0="shadow_duel_v3.npz",
            policy1="shadow_duel_apprentice.npz",
            seed=102,
            zoom=1.22,
        ),
    ),
    (
        "07_shadow_duel_pagoda.png",
        DuelShot(
            2,
            179,
            1,
            skin0=1,
            skin1=5,
            policy0="shadow_duel_v3.npz",
            policy1="shadow_duel_apprentice.npz",
            seed=106,
            zoom=1.22,
        ),
    ),
    ("08_first_boss.png", Shot(42, 4204, 1, "boss", view=MID)),
]

# Crisp full-16:9 <3 MB GIFs for the itch.io description (dedicated 256-color palette per GIF, 640x360 @ 15 fps)
ITCH_GIFS: list[tuple[str, list[Shot | DuelShot]]] = [
    (
        "itch_gameplay.gif",
        [
            Shot(14, 4730, 3, "dev", view=TIGHT, follow=True, skin=1, press=((12, "roll"),), slow=(10, 34)),
            Shot(5, 2682, 3, "evening", view=CLOSE, follow=True, skin=2, weapon="Sword", fire=(40,)),
            Shot(10, 333, 3, "dev", view=CLOSE, follow=True, skin=4, weapon="Ninja Stars", fire=(32,)),
            Shot(
                26, 2245, 3, "plan", view=CLOSE, follow=True, skin=3, weapon="Grapple Hook", fire=(28,), sync_until=28
            ),
        ],
    ),
    (
        "itch_duel.gif",
        [
            DuelShot(
                0,
                220,
                6,
                skin0=5,
                skin1=2,
                policy0="shadow_duel_v3.npz",
                policy1="shadow_duel_apprentice.npz",
                seed=102,
                zoom=1.22,
            ),
            DuelShot(
                2,
                205,
                8,
                skin0=1,
                skin1=5,
                policy0="shadow_duel_v3.npz",
                policy1="shadow_duel_apprentice.npz",
                seed=106,
                zoom=1.22,
            ),
        ],
    ),
]

SKIN_SEQUENCE = (
    (0, 0, "NINJA"),
    (34, 1, "HOMURA"),
    (68, 2, "SHOGUN"),
    (101, 3, "CHROME"),
    (135, 4, "CRYSTAL"),
    (169, 5, "SHADOW"),
    (203, 6, "ONI"),
    (236, 7, "KITSUNE"),
)


def kill(level, run, at, beats=2, before=30, view=CLOSE, **kw) -> Shot:
    """A shot whose kill (frame `at` of the run) lands `before` frames in."""
    return Shot(level, at - before, beats, run, view=view, **kw)


# Hand-curated Trailer (~1:31 / 242 beats at 160 BPM), full cinema letterbox:
# Bars 0-31 (128b): Intro -> Title -> Movement/Hazards -> Combat/Enemies -> 8 Skins -> Armory/Weapons
# Bars 32-55 (96b): Campaign Worlds -> First Boss -> Ghost & Multiplayer -> Shadow Duel (Neural AI) -> Finale Montage
# Bars 56-60 (18b): Clean Endcard
TIMELINE: list[Item] = [
    # Bars 0-4 (20b): Samurai journey intro (short crisp captions <= 22 chars) -> calm lagoon before Title
    Shot(41, 40, 4, "plan", view=MID, caption="FROM THE SKY ISLANDS"),
    Shot(10, 900, 4, "dev", view=CLOSE, follow=True, caption="INTO THE DARK BELOW"),
    Shot(29, 1200, 4, "plan", view=MID, caption="ACROSS FORGOTTEN LANDS"),
    Shot(25, 1150, 4, "plan", view=CLOSE, follow=True, caption="TO THE DEEPEST ABYSS"),
    Shot(21, 420, 4, "plan", view=CLOSE, follow=True),
    # Bars 5-6 (8b): Title drop on the groove
    Card("title", 8, bg=Shot(41, 40, 0, "plan", view=WIDE)),
    # Bars 7-15 (36b): Movement, grapple, hazards & underwater god-rays up close
    Shot(
        14,
        4668,
        8,
        "dev",
        view=TIGHT,
        follow=True,
        press=((2, "roll"), (78, "roll")),
        slow=(74, 116),
        kicker=MOVES,
        title="ROLL & FLIP",
    ),
    Shot(12, 1595, 6, "dev", view=CLOSE, follow=True, kicker=MOVES, title="WALL-JUMP"),
    Shot(13, 900, 5, "plan", view=CLOSE, kicker=MOVES, title="AIR DASH"),
    Shot(
        26,
        2245,
        5,
        "plan",
        view=CLOSE,
        follow=True,
        weapon="Grapple Hook",
        fire=(30,),
        sync_until=30,
        kicker=MOVES,
        title="GRAPPLE HOOK",
    ),
    Shot(11, 2540, 6, "dev", view=CLOSE, kicker=HAZARDS, title="FLAME JETS"),
    Shot(22, 552, 6, "plan", view=CLOSE, follow=True, kicker=DEEP_SEA, title="SWIM & DIVE"),
    # Bars 16-22 (28b): Combat & 6 enemy kinds (action bottom-left bar, enemy badge bottom-right bar)
    kill(
        "temple",
        "dev",
        2386,
        6,
        before=55,
        view=CLOSE,
        follow=True,
        kicker=COMBAT,
        title="DASH STRIKE",
        callouts=("chaser",),
    ),
    kill(6, "dev", 2343, 5, before=55, view=CLOSE, follow=True, kicker=COMBAT, title="AMBUSH", callouts=("patrol",)),
    kill(
        9,
        "dev",
        2596,
        7,
        before=80,
        view=CLOSE,
        follow=True,
        kicker=COMBAT,
        title="DODGE FIRE",
        callouts=("turret", "gunner"),
    ),
    kill(
        26, "plan", 784, 5, before=55, view=CLOSE, follow=True, kicker=COMBAT, title="AIR STRIKE", callouts=("jumper",)
    ),
    kill(
        "hoodoos",
        "plan",
        294,
        5,
        before=55,
        view=CLOSE,
        follow=True,
        kicker=COMBAT,
        title="CLOSE THE GAP",
        callouts=("thrower",),
    ),
    # Bars 23-25 (12b): 8-Skins one-take with clean bottom-bar label (no circles/dots)
    Shot(0, 40, 12, "plan", view=TIGHT, follow=True, kicker=SKINS, skins=SKIN_SEQUENCE),
    # Bars 26-31 (24b): Armory store + verified weapon kills
    Card("store", 6, bg=Shot(6, 2280, 0, "dev", view=WIDE), caption="UNLOCK WEAPONS IN THE ARMORY"),
    Shot(
        5,
        2672,
        5,
        "evening",
        view=CLOSE,
        follow=True,
        skin=2,
        weapon="Sword",
        fire=(50,),
        kicker=ARMORY,
        title="KATANA",
    ),
    Shot(
        10,
        333,
        5,
        "dev",
        view=CLOSE,
        follow=True,
        skin=4,
        weapon="Ninja Stars",
        fire=(35,),
        kicker=ARMORY,
        title="NINJA STARS",
    ),
    Shot(7, 865, 4, "dev", view=CLOSE, follow=True, skin=3, weapon="Rifle", fire=(35,), kicker=ARMORY, title="RIFLE"),
    Shot(
        13,
        754,
        4,
        "plan",
        view=CLOSE,
        follow=True,
        skin=6,
        weapon="Gun",
        gear="Shield",
        fire=(45,),
        kicker=ARMORY,
        title="GUN",
    ),
    # Bars 32-44 (50b): Campaign biomes (incl. Root Caves labyrinth!) + the first boss + Ghost Race + Online Multiplayer
    Shot(9, 1800, 4, "dev", view=CLOSE, follow=True, kicker=WORLDS, title="ROOT CAVES"),
    Shot("canyons", 1390, 4, "plan", view=CLOSE, follow=True, kicker=WORLDS, title="SANDSTONE CANYONS"),
    Shot(34, 30, 4, "plan", view=MID, kicker=WORLDS, title="ANCIENT MARS"),
    Shot(42, 128, 5, "boss", view=MID, kicker=BOSS, title="THE GATEKEEPER"),
    Shot(42, 4180, 4, "boss", view=MID, kicker=BOSS, title="THE GATEKEEPER"),
    Shot(42, 4420, 3, "boss", view=MID, kicker=BOSS, title="THE GATEKEEPER"),
    Shot(4, 1290, 10, "evening", ghost="dev", race=True, caption="RACE YOUR BEST RUN"),
    Shot(5, 945, 8, "best", view=MID, skin=7, rivals=(("evening", 6, 585, "FRIEND"),), tag="YOU", caption=ONLINE),
    Shot(
        4,
        1590,
        8,
        "devlast",
        view=MID,
        skin=7,
        rivals=(("evening", 6, 60, "FRIEND"),),
        tag="YOU",
        caption="HOST AND PLAY ONLINE",
    ),
    # Bars 45-50 (26b): Shadow Duel — unobstructed cinema-band arena zooms against trained neural policies
    DuelShot(
        0,
        195,
        12,
        skin0=5,
        skin1=2,
        policy0="shadow_duel_v3.npz",
        policy1="shadow_duel_apprentice.npz",
        seed=102,
        zoom=1.04,
        flash=True,
        kicker=DUEL_1,
        title="MOONLIT DOJO",
    ),
    DuelShot(
        2,
        195,
        14,
        skin0=1,
        skin1=5,
        policy0="shadow_duel_v3.npz",
        policy1="shadow_duel_apprentice.npz",
        seed=106,
        zoom=1.04,
        slow=(90, 120),
        kicker=DUEL_3,
        title="SKY PAGODA",
    ),
    # Bars 51-55 (20b): Finale montage — 8 verified 2-beat kills across biomes & skins, then the boss's last blow
    kill(31, "plan", 1957, 2, before=22, view=CLOSE, follow=True, skin=1),
    kill(4, "plan", 1416, 2, before=22, view=CLOSE, follow=True, skin=2),
    kill(9, "dev", 2089, 2, before=22, view=CLOSE, follow=True, skin=5),
    kill("canyons", "plan", 1271, 2, before=22, view=CLOSE, follow=True, skin=3),
    kill("tidepools", "plan", 5425, 2, before=22, view=CLOSE, follow=True, skin=4),
    kill(26, "plan", 4722, 2, before=22, view=CLOSE, follow=True, skin=6),
    kill(13, "plan", 2249, 2, before=22, view=CLOSE, follow=True, skin=7),
    kill(21, "plan", 2594, 2, before=22, view=CLOSE, follow=True, skin=0),
    Shot(42, 4728, 4, "boss", view=MID),
    # Bars 56-60 (18b): Clean Endcard
    Card("end", 18, bg=Shot(0, 40, 0, "plan", view=WIDE)),
]

# Hand-curated Teaser (~24.4s / 64 beats at 160 BPM), full 16:9 (no letterbox):
# Samurai intro -> Title Hit -> 4 biome/skin/weapon action shots -> First boss -> Shadow Duel clash -> Clean Endcard
TEASER_TIMELINE: list[Item] = [
    # Bars 0-3 (16b): Fast samurai hook across 3 contrasting worlds -> serene Coral Lagoon god-ray dive
    Shot(41, 40, 4, "plan", view=MID, skin=0, caption="MASTER THE BLADE."),
    Shot(10, 900, 4, "dev", view=CLOSE, follow=True, skin=5, caption="CONQUER THE DARK."),
    Shot(25, 1150, 4, "plan", view=CLOSE, follow=True, skin=4, caption="NO MERCY."),
    Shot(21, 420, 4, "plan", view=CLOSE, follow=True, skin=1),
    # Bar 4 (6b): Crisp Title Hit
    Card("title_teaser", 6, bg=Shot(41, 40, 0, "plan", view=WIDE)),
    # Bars 5.5-9.5 (16b): 4 rapid action shots (4 beats each) — diverse worlds, skins & weapons
    Shot(
        14,
        4730,
        4,
        "dev",
        view=TIGHT,
        follow=True,
        skin=1,
        press=((16, "roll"),),
        slow=(14, 42),
    ),
    Shot(5, 2672, 4, "evening", view=CLOSE, follow=True, skin=2, weapon="Sword", fire=(50,)),
    Shot(10, 333, 4, "dev", view=CLOSE, follow=True, skin=4, weapon="Ninja Stars", fire=(35,)),
    Shot(26, 2245, 4, "plan", view=CLOSE, follow=True, skin=3, weapon="Grapple Hook", fire=(30,), sync_until=30),
    # Bars 9.5-11.5 (8b): The first boss: ghost fire, then the last blow
    Shot(42, 4180, 4, "boss", view=MID, kicker=BOSS, title="THE GATEKEEPER"),
    Shot(42, 4728, 4, "boss", view=MID),
    # Bars 11.5-13.5 (8b): Explosive Shadow Duel clash (full 16:9 close framing)
    DuelShot(
        2,
        205,
        8,
        skin0=1,
        skin1=5,
        policy0="shadow_duel_v3.npz",
        policy1="shadow_duel_apprentice.npz",
        seed=106,
        zoom=1.18,
        flash=True,
        kicker="SHADOW DUEL",
        title="NEURAL AI 1V1",
    ),
    # Bars 13.5-16 (10b): Clean Endcard
    Card("end_teaser", 10, bg=Shot(0, 40, 0, "plan", view=WIDE)),
]

if __name__ == "__main__":
    main()
