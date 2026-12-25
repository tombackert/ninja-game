"""The title screen's living backdrop: short clips of the ninja in real levels.

The main menu (MenuState) draws a real `Game` behind its rows: a few
seconds of a campaign level (its sky, parallax layers, particles and
enemies) with the ninja in the player's skin running it, then a fade to
black and the next clip. The clips (data/menu/clips.json) are cut by
tools/gen_menu_clips.py from your recorded best runs: clean moments with
the most action (jumps, kills, ground covered), without a life lost, a
fall, the old dash wall climb or much back and forth.

The menu shows every world, one after the other and each as often as the
next. So that it gives little away, a clip is a few seconds long, a level
has at most two that do not overlap, and none comes from the end of a
level.

On top of a clip's inputs the ninja flips in the air on every other jump,
off the ground or a wall: a roll in the air is looks only (Player.roll),
so the run goes the same with it.

The demo runs apart from everything a real run keeps:
- it is silent and records no replay, ghost, death log or coins;
- it plays on the shared RNG and entity-id generator (Game.step reads them)
  with its own state, swapped in for each update and swapped out after, so a
  level started from the menu starts the same with or without it; each clip
  seeds it, so it plays as it did when it was checked;
- nothing hits the ninja (it stays invulnerable, too briefly to blink), so
  no knock-back throws it off the run it plays;
- a clip from a recorded run keeps the ninja on the recorded path (the
  replays' snapshots, every 10 ticks, joined by Hermite curves): the
  recordings are older than today's physics, and their inputs alone would
  drift off it.

The camera follows the ninja as in play, shifted so that it runs to the
right of the menu column. Any error turns the demo off for the session
(`menu_demo()` then returns None and the menu shows its plain sky).
"""

from __future__ import annotations

import json
import os
import random  # (a Random of its own: the shared RNG is the game's)
import re
from bisect import bisect_right
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Callable, Iterator, List, Optional, Sequence, Tuple

import pygame

from game import Game
from scripts import gpu_renderer, web_runtime
from scripts.entity_id import EntityIDGenerator
from scripts.logger import get_logger
from scripts.rng_service import RNGService
from scripts.settings import settings

log = get_logger("menu_demo")

CLIPS_FILE = os.path.join("data", "menu", "clips.json")

DEMO_LIVES = 99
UNHITTABLE = 2  # Player.invulnerable, set every frame: hits pass, no blink (inv // 4 stays 0)
FADE_FRAMES = 30  # fade to black, and back in, between clips
FLIP_AT_VY = -2.0  # a flip starts once a jump has slowed to this (a few frames up)
FLIP_MIN_VX = 0.3  # ... of a jump that goes somewhere
# How far right of the view's center the ninja runs (share of the view's width)
CAMERA_LEAD = 0.17
# The other menu screens show the demo behind their centered rows, evenly dimmed
SHADE_COLOR = (18, 16, 34)  # (MenuState.SCRIM_COLOR)
SHADE_ALPHA = 165
GROUND_SNAP = 3  # px: a recorded path this close above a floor stands on it
GROUND_PRESS = 1.0  # px a frame: enough for the game's next step to touch the floor
RISING = 0.5  # px a frame up: a jump, not the recorded path's wobble

Frame = Tuple[int, bool, bool, bool]  # (move -1/0/1, jump, dash, roll)

# The world of a level, by its sky
WORLD_OF_SKY = {
    None: "sky",
    "background-big.png": "sky",
    "background.png": "sky",
    "background-dusk.png": "sky",
    "background-cave.png": "cave",
    "background-desert.png": "desert",
    "background-mars.png": "mars",
    "background-lagoon.png": "sea",
    "background-deep.png": "sea",
}
_SKY = re.compile(r'"background"\s*:\s*"([^"]+)"')


@lru_cache(maxsize=64)  # the menu asks every frame; map files do not change while it runs
def world_of(level) -> str:
    """The world a level is set in ("sky", "cave", "desert", "mars" or "sea").

    Its meta data comes first in the map file: reading the head is enough,
    the large hand maps are megabytes.
    """
    try:
        with open(os.path.join("data", "maps", f"{level}.json"), encoding="utf-8") as f:
            head = f.read(4096)
    except OSError:
        return "sky"
    meta = head.split('"map_data"', 1)[0]
    match = _SKY.search(meta)
    return WORLD_OF_SKY.get(match.group(1) if match else None, "sky")


# --- Clips ----------------------------------------------------------------


def expand(rle: Sequence[Sequence[int]]) -> List[Frame]:
    """Inputs run-length encoded as [frames, move, jump, dash, roll], one per frame.
    A press (jump, dash, roll) is on the first frame of its entry."""
    frames: List[Frame] = []
    for n, m, j, d, r in rle:
        frames.append((int(m), bool(j), bool(d), bool(r)))
        frames.extend([(int(m), False, False, False)] * (int(n) - 1))
    return frames


def compress(frames: Sequence[Frame]) -> list:
    """The inverse of `expand`."""
    rle: list = []
    for m, j, d, r in frames:
        if rle and not (j or d or r) and rle[-1][1] == m:
            rle[-1][0] += 1
        else:
            rle.append([1, int(m), int(j), int(d), int(r)])
    return rle


@lru_cache(maxsize=1)
def load_clips(path: str = CLIPS_FILE) -> Tuple[dict, ...]:
    try:
        with open(path, encoding="utf-8") as f:
            return tuple(json.load(f).get("clips", []))
    except (OSError, ValueError, AttributeError):
        return ()


WORLDS = ("sky", "cave", "desert", "mars", "sea")  # the campaign's order


def clip_pool(clips: Optional[Sequence[dict]] = None, first: int = 0) -> List[dict]:
    """The clips in the order the menu plays them: one world after the other,
    each as often as the next (a world with fewer clips plays them again
    sooner), each world's best clip first. `first` picks the world to begin
    with."""
    if clips is None:
        clips = load_clips()
    by_world: dict = {}
    for c in sorted(clips, key=lambda c: -c.get("score", 0)):
        by_world.setdefault(c.get("world", "sky"), []).append(c)
    worlds = [w for w in WORLDS if w in by_world] + sorted(w for w in by_world if w not in WORLDS)
    if not worlds:
        return []
    worlds = worlds[first % len(worlds) :] + worlds[: first % len(worlds)]
    rounds = max(len(v) for v in by_world.values())
    return [by_world[w][i % len(by_world[w])] for i in range(rounds) for w in worlds]


# --- The game behind the menu ---------------------------------------------


class _Silent:
    """Stands in for the AudioService: every call does nothing."""

    def __getattr__(self, name):
        return _nothing


def _nothing(*_args, **_kwargs):
    return None


class _NoReplay:
    """Stands in for the ReplayManager: no recording and no ghost."""

    recording = None
    ghost = None

    def on_level_load(self, *_args) -> None:
        pass

    def update(self, *_args) -> None:
        pass

    def render_ghost(self, *_args) -> None:
        pass


class DemoGame(Game):
    """A Game that leaves the player's saves and speakers alone; it loads
    `clip_level` whatever it is asked for (Game.__init__ asks for the
    selected level)."""

    allow_camera_zoom: bool = False

    def __init__(self, level) -> None:
        self.clip_level = level
        super().__init__(fullscreen=False, audio=_Silent(), replay=_NoReplay(), level=level)

    def load_level(self, map_id=None, lives=DEMO_LIVES, respawn=False):
        self.level = self.clip_level
        self.audio = _Silent()
        self.replay = _NoReplay()
        self.cm.save_collectables = _nothing  # coins the demo picks up are not the player's
        # The demo lasts the session: each clip shows the skin and gear the
        # player has now (picked in the Accessories, bought in the Store since)
        self.playerSkin = settings.selected_skin
        self.cm.load_collectables()
        super().load_level(self.clip_level, DEMO_LIVES, respawn)


# The ninja's movement state a clip starts from (tools/gen_menu_clips.py stores it)
PLAYER_STATE = (
    "air_time",
    "jumps",
    "air_jumps",
    "dashing",
    "wall_slide",
    "breath",
    "swim_cooldown",
    "kick_side",
    "kick_y",
)


def player_state(p) -> dict:
    """What `place_player` needs to put the ninja back exactly where it was."""
    state = {
        "pos": [p.pos[0], p.pos[1]],
        "velocity": [p.velocity[0], p.velocity[1]],
        "flip": bool(p.flip),
        "last_movement": list(p.last_movement),
    }
    for name in PLAYER_STATE:
        if hasattr(p, name):
            state[name] = getattr(p, name)
    return state


def _tangent(times: Sequence[int], track: dict, i: int, k: int) -> float:
    """How fast the ninja moved along axis k at snapshot i, px a frame.
    Up and down that is its recorded velocity (gravity, jumps); sideways it
    is not (walking adds to it), so there it is read off the neighbouring
    snapshots."""
    if k == 1:
        return float(track[times[i]]["velocity"][1])
    a, b = max(0, i - 1), min(len(times) - 1, i + 1)
    if a == b:
        return 0.0
    return (track[times[b]]["pos"][0] - track[times[a]]["pos"][0]) / (times[b] - times[a])


def free_spot(g, p, pos: list, rising: bool = False) -> Tuple[list, bool]:
    """Where on the recorded path the ninja can be put, and whether it stands
    on a floor there: `pos` if it fits there, set down on a floor just below
    it (older physics: a path that hovers would never land), else as much of
    it as fits: its height kept where the game put it, or its x (a path a
    little inside a floor or wall would have the game push the ninja out)."""
    tilemap = g.tilemap
    w, h = p.size
    for spot in (pos, [pos[0], p.pos[1]], [p.pos[0], pos[1]]):
        rect = pygame.Rect(spot[0], spot[1], w, h)
        around = tilemap.physics_rects_around(spot)
        if rect.collidelist(around) >= 0:
            continue
        if not rising:
            below = rect.move(0, GROUND_SNAP)
            tops = [r.top for r in around if below.colliderect(r) and r.top >= rect.bottom]
            if tops:
                return [spot[0], float(min(tops) - h)], True
        return spot, False
    return p.pos, bool(p.collisions.get("down"))


def path_at(times: Sequence[int], track: dict, t: float) -> Optional[Tuple[list, list]]:
    """Where a recorded run had the ninja at frame `t`, and how fast: a cubic
    Hermite curve through the snapshots around it (their positions and
    speeds), so a jump's arc stays round between two snapshots."""
    i = bisect_right(times, t) - 1
    if i < 0 or i + 1 >= len(times):
        return None
    t0, t1 = times[i], times[i + 1]
    h = t1 - t0
    u = (t - t0) / h
    u2, u3 = u * u, u * u * u
    pos, vel = [0.0, 0.0], [0.0, 0.0]
    for k in (0, 1):
        p0, p1 = track[t0]["pos"][k], track[t1]["pos"][k]
        m0, m1 = h * _tangent(times, track, i, k), h * _tangent(times, track, i + 1, k)
        pos[k] = (2 * u3 - 3 * u2 + 1) * p0 + (u3 - 2 * u2 + u) * m0 + (-2 * u3 + 3 * u2) * p1 + (u3 - u2) * m1
        d = (6 * u2 - 6 * u) * p0 + (3 * u2 - 4 * u + 1) * m0 + (-6 * u2 + 6 * u) * p1 + (3 * u2 - 2 * u) * m1
        vel[k] = d / h
    return pos, vel


def place_player(g, state: Optional[dict]) -> None:
    """Put the ninja where a clip starts, moving as it was (no state: at the
    level's spawn)."""
    p = g.player
    if state is not None:
        p.pos = list(state["pos"])
        p.velocity = list(state["velocity"])
        p.flip = bool(state["flip"])
        p.last_movement = list(state.get("last_movement", [0, 0]))
        for name in PLAYER_STATE:
            if name in state:
                setattr(p, name, state[name])
    p.lives = DEMO_LIVES
    g.snap_camera()


class Flips:
    """Every other jump (off the ground or a wall) gets a forward flip, soon
    after the take-off. Looks only: the ninja's path is the same."""

    def __init__(self) -> None:
        self.jumps = 0
        self.pending = False

    def jumped(self, p) -> None:
        """The clip pressed jump and the ninja jumped."""
        if p.jump_kind not in ("jump", "wall_jump"):
            return  # a swim stroke
        self.jumps += 1
        self.pending = self.jumps % 2 == 1 and (abs(p.velocity[0]) >= FLIP_MIN_VX or p.jump_kind == "wall_jump")

    def before_step(self, p) -> None:
        if not self.pending:
            return
        if p.collisions["down"] and p.air_time <= 4:
            self.pending = False  # landed before it could
        elif p.air_time > 4 and p.velocity[1] > FLIP_AT_VY and not p.wall_slide:
            self.pending = False
            p.roll()


class MenuDemo:
    """Clips of real levels, one after another; MenuState updates and draws it each frame."""

    def __init__(self, clips: Sequence[dict]) -> None:
        from scripts.renderer import Renderer

        if not clips:
            raise ValueError("no clips to show")
        self.clips = list(clips)
        self.index = 0
        self.clip: dict = self.clips[0]
        self.frames: List[Frame] = []
        self.track: dict = {}
        self.track_times: List[int] = []
        self.off_path = 0.0  # px the game's own step left the recorded path by (last frame)
        self.standing = False  # the recorded path stood on a floor (last frame)
        self.frame = 0
        self.flips = Flips()
        self._fade_out: Optional[int] = None  # frames into the fade to black
        self._fade_in = FADE_FRAMES
        self._black: Optional[pygame.Surface] = None
        self._small: Optional[pygame.Surface] = None  # the game-sized picture (browser)
        # The demo's own place in the shared RNG and entity ids
        self._rng_state = RNGService.get().get_state()
        self._id_state = EntityIDGenerator.get().get_state()
        with self._own_randomness():
            RNGService.get().seed(self.clip["seed"])
            self.game = DemoGame(self.clip["level"])
            self._start(self.clip, loaded=True)
        self.renderer = Renderer(show_perf=False)

    # The shared RNG and ids -------------------------------------------
    @contextmanager
    def _own_randomness(self) -> Iterator[None]:
        rng, ids = RNGService.get(), EntityIDGenerator.get()
        outer = rng.get_state(), ids.get_state()
        rng.set_state(self._rng_state)
        ids.set_state(self._id_state)
        try:
            yield
        finally:
            self._rng_state, self._id_state = rng.get_state(), ids.get_state()
            rng.set_state(outer[0])
            ids.set_state(outer[1])

    # Clips ------------------------------------------------------------
    def _start(self, clip: dict, loaded: bool = False) -> None:
        """Play `clip` from its start: the level fresh, seeded as when it was checked."""
        g = self.game
        if not loaded:
            RNGService.get().seed(clip["seed"])
            g.clip_level = clip["level"]
            g.load_level(clip["level"])
        self.clip = clip
        self.frames = expand(clip["inputs"])
        # A recorded run brings where the ninja was every few frames: it
        # follows that path (recorded on older physics, the inputs alone
        # drift off it)
        self.track = {int(offset): state for offset, state in clip.get("track", [])}
        self.track_times = sorted(self.track)
        self.off_path = 0.0
        self.frame = 0
        self.flips = Flips()
        place_player(g, clip.get("state"))
        self._fade_out = None
        self._fade_in = FADE_FRAMES

    def update(self) -> None:
        with self._own_randomness():
            self.step()

    def step(self) -> None:
        """One frame of the clip (or of the fade between two)."""
        g = self.game
        if self._fade_in > 0:
            self._fade_in -= 1
        if self._fade_out is not None:
            self._fade_out += 1
            if self._fade_out >= FADE_FRAMES:
                self.index = (self.index + 1) % len(self.clips)
                self._start(self.clips[self.index])
                return
        self.simulate()
        # The clip's last FADE_FRAMES frames play on under the fade
        if self._fade_out is None and (self.frame >= len(self.frames) - FADE_FRAMES or g.dead or g.endpoint):
            self._fade_out = 0

    def simulate(self) -> None:
        """One tick of the clip's level with the clip's next inputs."""
        g = self.game
        # Hit-stop holds the picture, as in play
        if g.hitstop > 0:
            g.hitstop -= 1
            return
        p = g.player
        move, jump, dash, roll = self.frames[self.frame] if self.frame < len(self.frames) else (0, False, False, False)
        g.movement = [move < 0, move > 0]
        if not g.dead:
            # Nothing hits the ninja, so no knock throws it off the run; too
            # few frames left to blink (Player.blink_hidden)
            p.invulnerable = UNHITTABLE
            if jump and p.jump():
                self.flips.jumped(p)
            if dash:
                p.dash()
            if roll:
                p.roll()
            self.flips.before_step(p)
        g.step()
        if g.dead:
            g.dead += 1  # (GameState counts the frames of a death so)
        self.frame += 1
        # The inputs move the ninja (animation, dash kills, landings); the
        # recording says where it really went
        on_path = path_at(self.track_times, self.track, self.frame) if self.track and not g.dead else None
        if on_path is not None:
            pos, vel = on_path
            # (a jump rises: the curve's wobble of a tenth of a pixel does not)
            rising = min(vel[1], p.velocity[1]) < -RISING
            put, self.standing = free_spot(g, p, pos, rising=rising)
            self.off_path = max(abs(pos[0] - put[0]), abs(pos[1] - put[1]))
            if self.standing:
                # The game feels the floor only when its gravity carries the
                # ninja into it (a pixel every few frames): put back on the
                # path each frame, it never would and would fall, in the air
                # pose. So it is pressed onto the floor: the next step lands.
                p.velocity[1] = max(p.velocity[1], GROUND_PRESS)
            elif put is pos:
                p.velocity[1] = vel[1]  # (sideways the game's own stays: walking is added to it)
            p.pos = list(put)
        g.update_camera()

    # Drawing ----------------------------------------------------------
    def render(self, surface: pygame.Surface, overlay: Optional[Callable[[pygame.Surface], None]] = None) -> None:
        """The world over the whole of `surface`, without HUD, faded between
        clips, then `overlay(picture)`: a menu's shade over the picture.

        In the browser the picture is the game-sized world upscaled as it is
        (direct_world_upscale), so it is drawn, faded and shaded at game size
        and upscaled last: blends there cost a quarter of the window's pixels
        (the title screen's scrim: 4.9 -> 1.2 ms a frame).
        """
        g = self.game
        picture = self._picture(surface)
        scroll = g.scroll[0]
        g.scroll[0] = scroll - CAMERA_LEAD * g.BASE_W
        try:
            with self._own_randomness():
                self.renderer.render(g, picture, clean=True)
        finally:
            g.scroll[0] = scroll
        alpha = self.fade_alpha()
        if alpha:
            if gpu_renderer.is_gpu_surface(picture):
                picture.fill_blend((0, 0, 0, alpha))  # type: ignore[attr-defined]
            else:
                if self._black is None or self._black.get_size() != picture.get_size():
                    self._black = pygame.Surface(picture.get_size())
                self._black.set_alpha(alpha)
                picture.blit(self._black, (0, 0))
        if overlay is not None:
            overlay(picture)
        if picture is not surface:
            if gpu_renderer.is_gpu_surface(surface):
                sw, sh = surface.get_size()
                surface.draw_scaled(picture, (0, 0, sw, sh), blend_mode=gpu_renderer.BLEND_NONE)  # type: ignore[attr-defined]
            else:
                pygame.transform.scale(picture, surface.get_size(), surface)

    def ninja_on_screen(self, size: Tuple[int, int]) -> Tuple[Tuple[float, float], float]:
        """The ninja's center in a window of `size`, and the window pixels per game pixel there."""
        g: Any = self.game
        scale = size[0] / getattr(g, "view_w", g.BASE_W)
        body = g.player.rect()
        left = g.scroll[0] - CAMERA_LEAD * g.BASE_W
        return ((body.centerx - left) * scale, (body.centery - g.scroll[1]) * scale), scale

    def _picture(self, surface: pygame.Surface) -> pygame.Surface:
        """Where render draws: `surface`, or in the browser a buffer of the
        game's view size in `surface`'s format (upscaled onto it after)."""
        # On GPU, fade and scrim cost <0.01 ms at window size, so drawing straight
        # onto `surface` avoids an extra off-screen FBO switch and full-screen copy.
        if gpu_renderer.is_gpu_surface(surface):
            return surface
        if not web_runtime.capabilities().direct_world_upscale:
            return surface
        g: Any = self.game
        if hasattr(g, "sync_camera_zoom"):
            g.sync_camera_zoom()
        size = (int(getattr(g, "view_w", g.BASE_W)), int(getattr(g, "view_h", g.BASE_H)))
        if size == surface.get_size():
            return surface
        small = self._small
        if small is None or small.get_size() != size or small.get_masks() != surface.get_masks():
            small = self._small = pygame.Surface(size, 0, surface)
        return small

    def fade_alpha(self) -> int:
        """How dark the picture is (0-255): the fade between clips."""
        if self._fade_out is not None:
            t = self._fade_out / FADE_FRAMES
        else:
            t = self._fade_in / FADE_FRAMES
        return round(255 * max(0.0, min(1.0, t)))


# One demo for the session: the menu is built anew each time it is entered,
# the demo goes on where it was
_DEMO: Optional[MenuDemo] = None
_BROKEN = False


def menu_demo() -> Optional[MenuDemo]:
    """The session's demo; None if there are no clips or it could not be built.
    Each session begins with another world."""
    global _DEMO, _BROKEN
    if _BROKEN:
        return None
    if _DEMO is not None:
        return _DEMO
    try:
        clips = clip_pool(first=random.Random().randrange(len(WORLDS)))
        if not clips:
            return None
        _DEMO = MenuDemo(clips)
        return _DEMO
    except Exception as exc:  # the menu works without it
        disable(exc)
        return None


def tick() -> None:
    """One frame of the session's demo (StateManager.update, while a menu
    screen shows it)."""
    demo = menu_demo()
    if demo is not None:
        try:
            demo.update()
        except Exception as exc:  # the menus work without it
            disable(exc)


def backdrop(surface: pygame.Surface, shade: int = SHADE_ALPHA) -> bool:
    """Draw the demo over all of `surface`, dimmed by `shade` (0-255) so a
    menu's text reads on it; False if there is no demo (then the caller
    draws its plain sky)."""
    demo = menu_demo()
    if demo is None:
        return False

    def dim(picture: pygame.Surface) -> None:
        if gpu_renderer.is_gpu_surface(picture):
            picture.fill_blend((*SHADE_COLOR, shade))  # type: ignore[attr-defined]
            return
        global _SHADE
        if _SHADE is None or _SHADE.get_size() != picture.get_size():
            _SHADE = pygame.Surface(picture.get_size())
            _SHADE.fill(SHADE_COLOR)
        _SHADE.set_alpha(shade)
        picture.blit(_SHADE, (0, 0))

    try:
        demo.render(surface, overlay=dim if shade else None)
    except Exception as exc:  # the menus work without it
        disable(exc)
        return False
    return True


_SHADE: Optional[pygame.Surface] = None


def disable(exc: BaseException) -> None:
    """Turn the demo off for the session (the menu falls back to its sky)."""
    global _DEMO, _BROKEN
    log.warn(f"menu demo off: {exc!r}")
    _DEMO = None
    _BROKEN = True


def reset() -> None:
    """Forget the session's demo (tests)."""
    global _DEMO, _BROKEN
    _DEMO = None
    _BROKEN = False


__all__ = [
    "MenuDemo",
    "DemoGame",
    "player_state",
    "place_player",
    "menu_demo",
    "clip_pool",
    "path_at",
    "free_spot",
    "WORLDS",
    "world_of",
    "expand",
    "compress",
    "disable",
    "tick",
    "backdrop",
    "reset",
]
