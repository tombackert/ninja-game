"""Playing the level inside the editor.

Return drops the ninja at the mouse, on the level as it is on the screen, saved
or not, and Esc is back at the drawing: no menu, no new window. What plays is
the game itself: `GameState` drives it and the `Renderer` draws it, so keys,
physics, light, HUD, checkpoints, bosses and deaths are the player's. Nothing of
it reaches his saves, best times, replays or the death log.

`Playtest` keeps the way the ninja took and where he died; the editor draws both
over the level afterwards. `run` takes the inputs of the level's saved plan
instead of the keyboard: the planned route, played by the real game.
"""

from __future__ import annotations

import math

import pygame

from scripts.boss import make_boss
from scripts.constants import TRANSITION_MAX
from scripts.ground import KINDS
from scripts.rng_service import RNGService
from scripts.states.game import GameState
from tools.editor.document import Document
from tools.editor.look import GAME, StudioGame

TS = 16
LIVES = 3
UNHURT = 2  # Player.invulnerable set every frame: hits pass, and the ninja does not blink
MORE = 1.2  # so much more of the level shows at most in a window of another shape than the game's
TRAIL_EVERY = 2  # ticks per point of the trail
FREE_ABOVE = 12  # tiles looked up from the mouse for a place to stand


class Trail:
    """What a playtest leaves on the map: the ways taken, the deaths, and how it ended."""

    def __init__(self) -> None:
        self.ways: list[list] = [[]]  # px of the ninja's middle, a list per life
        self.deaths: list[tuple] = []
        self.seconds = 0.0
        self.finished = False

    def __bool__(self) -> bool:
        return any(len(way) > 1 for way in self.ways)

    @property
    def end(self) -> tuple | None:
        return next((way[-1] for way in reversed(self.ways) if way), None)

    def text(self) -> str:
        """One line on how it went."""
        n = len(self.deaths)
        fell = "" if not n else f", {n} {'life' if n == 1 else 'lives'} lost"
        return f"{'Reached the flag in' if self.finished else 'Played'} {self.seconds:.1f} s{fell}"


class Playtest:
    def __init__(self, doc: Document, at: tuple | None = None, plan: dict | None = None, sound: bool | None = None):
        """Play the level from tile `at` (None: from its start), by hand or by `plan`. `sound`:
        heard or, for now, not (`set_sound`); None: without any audio, for a program."""
        self.audio = None
        if sound is not None:
            from scripts.audio_service import AudioService

            self.audio = AudioService.get()
            self.set_sound(sound)
        self.doc = doc
        self.plan = plan
        self.at = None if plan else at
        self.trail = Trail()
        self.slow = False
        self.unhurt = False
        self.over = False  # the flag is reached and its celebration is through
        self.ticks = 0
        self._half = False
        self._plan_tick = 0
        if plan:
            RNGService.get().seed(0)
        self.game = StudioGame(doc.copy, doc.map_id, self.audio)
        if not self.game.players:
            raise ValueError("the level has no start: put a player spawner on it")
        self.game.allow_camera_zoom = plan is None  # by hand as near as the player has the camera
        self.game.frame(GAME)
        self.game.level_card = None  # no level name first
        self.game.transition = 0
        self._clear_way()
        self.state = GameState(game=self.game)
        self._loads = self.game.loads
        self._place()
        if self.audio is not None:
            self.state.on_enter(None)

    def _clear_way(self) -> None:
        """The planner knows no enemies: its route is shown without them, and a boss is beaten already."""
        if self.plan is None:
            return
        g = self.game
        g.enemies.clear()
        if g.boss is not None:
            g.boss_beaten = True
            g.boss = make_boss(g)

    def _place(self) -> None:
        """The ninja at the place to play from, which is also where he comes back to."""
        g = self.game
        p = g.player
        p.lives = LIVES
        if self.at is not None:
            x, y = free_place(self.doc, self.at)
            p.pos = [x * TS + 4.0, y * TS + 1.0]
            p.respawn_pos = list(p.pos)
            p.velocity = [0, 0]
        g.snap_camera()

    def set_sound(self, on: bool) -> None:
        """Hear the level or not, from now on."""
        if self.audio is not None:
            self.audio.own_volumes = volumes() if on else (0.0, 0.0)
            self.audio.apply_volumes()

    # --- each frame ---------------------------------------------------------------
    def handle(self, event: pygame.event.Event) -> None:
        if self.plan is None and event.type != pygame.QUIT:
            self.state.handle([event])

    def update(self) -> None:
        """One tick (every other frame in slow motion)."""
        self._half = not self._half
        if self.over or (self.slow and self._half):
            return
        g = self.game
        p = g.player
        if self.unhurt or self.plan:
            p.invulnerable = max(getattr(p, "invulnerable", 0), UNHURT)
        if self.plan and not g.dead and not g.hitstop:
            self._press()
        was_dead = bool(g.dead)
        where = p.rect().center
        self.state.update(1 / 60)
        self.ticks += 1
        if g.dead and not was_dead:
            self.trail.deaths.append(where)
        if g.loads != self._loads:  # back after a death, at the start of this test or at a banner
            self._loads = g.loads
            self._clear_way()
            if not self._came_back():
                self._place()
            g.player.lives = LIVES
            g.transition = 0
            self.trail.ways.append([])
        elif not g.dead and not g.endpoint:
            self.trail.seconds += 1 / 60
            if self.ticks % TRAIL_EVERY == 0:
                self.trail.ways[-1].append(g.player.rect().center)
        if g.endpoint:
            self.trail.finished = True
            self.over = g.transition >= TRANSITION_MAX
        if self.plan and self._plan_tick >= len(self.plan["frame_list"]) + 90:
            self.over = True

    def _came_back(self) -> bool:
        """The ninja came back at a banner he had reached."""
        p = self.game.player
        return bool(getattr(p, "checkpoints_reached", None)) and list(p.pos) == list(p.respawn_pos)

    def _press(self) -> None:
        """The plan's keys for this tick (tools/worlds/route.py)."""
        assert self.plan is not None
        g = self.game
        frames = self.plan["frame_list"]
        move, jump, dash = frames[self._plan_tick] if self._plan_tick < len(frames) else (0, False, False)
        self._plan_tick += 1
        g.movement = [move < 0, move > 0]
        if jump and g.player.jump():
            g.audio.play(g.player.jump_kind)
        if dash:
            g.player.dash()

    def restart(self, at: tuple | None = None) -> None:
        """Again from the start of the test, or from another tile."""
        if at is not None:
            self.at = at
        g = self.game
        g.load_level(g.level)
        self._loads = g.loads
        self._clear_way()
        g.level_card = None
        g.transition = 0
        g.movement = [False, False]
        self._plan_tick = 0
        self.over = False
        self.trail.seconds = 0.0  # what is told at the end is the time of this run
        self._place()
        self.trail.ways.append([])

    def draw(self, surf: pygame.Surface) -> pygame.Rect:
        """The game's picture, as large as fits into `surf`; where it is. Where the window has
        another shape it is not framed in black, but shows more of the level at those sides."""
        w, h = surf.get_size()
        k = min(w / GAME[0], h / GAME[1])
        shown = [min(round(side / k), int(own * MORE)) for side, own in zip((w, h), GAME, strict=True)]
        area = pygame.Rect(0, 0, min(w, round(shown[0] * k)), min(h, round(shown[1] * k)))
        area.center = (w // 2, h // 2)
        if area.size != (w, h):
            surf.fill((8, 9, 12))
        self.game.frame(tuple(shown))
        self.state.render(surf.subsurface(area))
        return area

    def camera(self) -> tuple:
        """World px at the middle of the game's picture."""
        g = self.game
        return g.scroll[0] + g.view_w / 2, g.scroll[1] + g.view_h / 2

    def stop(self) -> Trail:
        if self.audio is not None:
            self.state.on_exit(None)
            self.audio.shutdown()  # at once: nothing fades it out while the editor draws
            self.audio.own_volumes = None
            self.audio.apply_volumes()
        return self.trail


def volumes() -> tuple:
    """(music, sound) of a playtest: as the player set them in the game. A game that was never
    started, as in a new copy of the project, is silent: there it is as loud as in the browser."""
    from scripts import web_runtime
    from scripts.settings import settings

    own = settings.music_volume, settings.sound_volume
    return own if any(own) else (web_runtime.WEB_DEFAULT_MUSIC_VOLUME, web_runtime.WEB_DEFAULT_SOUND_VOLUME)


def free_place(doc: Document, tile: tuple) -> tuple:
    """The nearest tile at or above `tile` with room for the ninja (else `tile` itself). With
    nothing under it he would only fall out of the level, again and again: then the nearest
    ground he can stand on."""
    from scripts.tilemap import PHYSICS_TILES

    solid = {cell for cell, _tile in doc.objects(*PHYSICS_TILES)}
    x, top = tile
    y = next((top - up for up in range(FREE_ABOVE) if (x, top - up) not in solid), top)
    if any(cx == x and cy >= y for cells in (solid, doc.water) for cx, cy in cells):
        return x, y
    ground = [(cx, cy - 1) for (cx, cy), _tile in doc.objects(*KINDS)]
    return min(
        (spot for spot in ground if doc.at(spot) is None), key=lambda spot: math.dist(spot, tile), default=(x, y)
    )


__all__ = ["GAME", "Playtest", "Trail", "free_place", "volumes"]
