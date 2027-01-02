"""Unified rendering pipeline.

This module centralizes frame composition order so that all game states
(`GameState`, `MultiplayerGameState`) follow the same deterministic
layering.

Layer Order (bottom -> top):
1. Clear primary off-screen buffers (game.display)
2. Clear display_2 (the background image is composed in step 8, unshifted)
3. World & entities (tiles, player, enemies, projectiles, particles) via UI
   helper, over the ambient particles behind the level (scripts/atmosphere.py)
4. The level end's rings of light at the flag (scripts/transitions.py)
5. Compose game.display onto display_2, then the particles in front of it,
   then the world's grade over all of it (scripts/atmosphere.py)
6. HUD / UI overlay (timer, level info, lives, coins, ammo), on its own
   layer so it does not move with the camera
7. Screen shake / post effects applied just before blitting to window
8. Background and the world's parallax layers at window pixels, then
   display_2 upscaled and shifted by the camera's sub-pixel remainder (lit
   worlds compose background, layers, level and light first, at game
   resolution); the world's vignette over that, then the end of a run
   (grey world and the ninja for a game over, the flash) and the iris
   (scripts/transitions.py), under the HUD; the perf
   overlay goes on top, kept scaled between rebuilds

Design Notes:
- Keeps all mutation of game surfaces in one place.
- Optional `capture_sequence` parameter records executed high-level steps
  for tests (avoids brittle pixel sampling with live artwork).
- Avoids importing heavy modules at top-level when possible to reduce
  import side-effects during test collection.
"""

from __future__ import annotations

import math
from typing import Any, List, Optional

import pygame

from scripts import gpu_renderer, hd, web_runtime
from scripts.settings import settings
from scripts.size_cache import SizeCache
from scripts.transitions import iris_closed, zoom_crop
from scripts.upscale import row_scaler

# Largest screen shake offset in game pixels (scaled to the window)
SHAKE_PX = 3
HINT_BOTTOM = 12  # base pixels between the control hint panel and the bottom of the screen
HINT_BOTTOM_MP = 29  # same in multiplayer, above the connection lines
# Frames after which a Renderer (one per level) lets go of the textures only the
# screens before it used: later than the start, where a stall would show
TRIM_AT = 600
HINT_TOP_BUBBLE = 46  # the bubble's hint is at the top: who fell comes in from below
HINT_TOP_TOUCH = 34  # with on-screen controls all of them are: the thumbs are below

try:  # Local logger (not mandatory for tests)
    from scripts.logger import get_logger  # type: ignore
except Exception:  # pragma: no cover - fallback when logger absent

    def get_logger(name: str):  # type: ignore
        class _Nop:
            def debug(self, *a, **k):
                pass

        return _Nop()


_log = get_logger("renderer")


# Window-sized frame buffers, shared by every Renderer (GameState builds one
# per level). Each frame repaints the whole buffer, so sharing is safe; a new
# buffer per level would make SDL encode the parallax layers' RLE again
# against it, ~2.5 ms on a level's first frame.
# (Buffers for whole pictures ask for 32 bits: a plain Surface has the format of the
# window, and that of a Mac has an alpha channel, so part of the picture would be see-through)
_FRAMES = SizeCache()
_SCALED_WORLDS = SizeCache()


def _frame_buffer(size) -> pygame.Surface:
    made = _FRAMES.at(size)
    frame = made.get("frame")
    if frame is None:
        frame = made["frame"] = pygame.Surface(size, 0, 32)
    return frame


def _scaled_world_buffer(size, src: pygame.Surface) -> pygame.Surface:
    flags = src.get_flags() & pygame.SRCALPHA
    key = (src.get_bitsize(), src.get_masks(), flags)
    made = _SCALED_WORLDS.at(size)
    buf = made.get(key)
    if buf is None:
        buf = made[key] = pygame.Surface(size, flags, src)
    return buf


def _edges(window: pygame.Surface, shake) -> list:
    """Copies of the window's edges that a picture moved by `shake` leaves
    open, with their places: the last picture still shows there."""
    dx, dy = shake
    w, h = window.get_size()
    rects = []
    if dx:
        rects.append(pygame.Rect(0 if dx > 0 else w + dx, 0, abs(dx), h))
    if dy:
        rects.append(pygame.Rect(0, 0 if dy > 0 else h + dy, w, abs(dy)))
    return [(window.subsurface(r).copy(), r.topleft) for r in rects]


class Renderer:
    """High-level frame orchestrator.

    Usage:
        r = Renderer(show_perf=True)
        r.render(game, window_surface)
    """

    def __init__(self, show_perf: bool = True) -> None:
        import os
        from scripts.perf_hud import PerformanceHUD  # local import

        log_file = os.environ.get("PERF_LOG_FILE")
        self.perf_hud = PerformanceHUD(enabled=show_perf, log_path=log_file)
        self._since: Optional[int] = None  # the first frame it drew (GPU)
        self._trimmed = False
        self._loads: Optional[int] = None  # Game.loads of the level it last drew
        # HUD layer: drawn on top of the world without the camera's sub-pixel shift
        self._hud: Optional[pygame.Surface] = None
        self._hud_dirty: Optional[pygame.Rect] = None
        self._hud_dirty_rects: List[pygame.Rect] = []
        self._hud_scaled_bufs: dict = {}
        # (what it shows, scaled panel, position) of the control hint
        self._hint_cache: Optional[tuple] = None
        self._hint_fader: Optional[Any] = None  # scripts.hints.HintFader, made on the first frame
        # Background scaled to the window (rebuilt if the source or size changes)
        self._bg: Optional[pygame.Surface] = None
        self._bg_src: Optional[pygame.Surface] = None
        self._bg_view: Optional[pygame.Surface] = None  # its game-sized part, unscaled (GPU)
        self._bg_view_src: Optional[tuple] = None
        # Window-sized opaque buffer the final frame is composed in
        self._frame: Optional[pygame.Surface] = None
        # display_2 flattened to opaque, when the world drew the background into it
        self._opaque: Optional[pygame.Surface] = None
        # Perf overlay scaled to the window: (source overlay, window size, scaled, position)
        self._perf: Optional[tuple] = None
        # Where the world's light was last centered (kept while the player is dead)
        self._light_at: Optional[tuple] = None
        # Level start, death and level end (scripts/transitions.py)
        from scripts.hud import GameHUD
        from scripts.transitions import Iris

        self._game_hud = GameHUD()
        self._iris = Iris()
        self._flash: Optional[pygame.Surface] = None
        self._gray: Optional[pygame.Surface] = None
        self._gray_of: Optional[tuple] = None  # the held picture it shows (GPU)
        self._zoomed: Optional[pygame.Surface] = None

    @property
    def last_frame_ms(self) -> float:
        return self.perf_hud.last_full_frame_ms

    def render(
        self,
        game,  # Game object
        target_surface: pygame.Surface,
        capture_sequence: Optional[List[str]] = None,
        clean: bool = False,
    ) -> None:
        """Draw `game` onto `target_surface`. `clean` draws the world alone:
        no HUD, iris, flash or shake, and it is not timed (the level-complete
        screen's backdrop)."""
        seq = capture_sequence
        # Keep world viewport and buffers synced with live Camera Zoom changes
        if hasattr(game, "sync_camera_zoom"):
            game.sync_camera_zoom()
        view_w = getattr(game, "view_w", game.BASE_W)
        view_h = getattr(game, "view_h", game.BASE_H)
        gpu_target = gpu_renderer.is_gpu_surface(target_surface)
        orig_display = game.display
        if gpu_target:
            gpu_ctx = target_surface.ctx  # type: ignore[attr-defined]
            density = hd.DENSITY if settings.hd_graphics else 1
            game.display = gpu_ctx.target_surface("world_display", orig_display.get_size(), density)
            if self._since is None:
                self._since = gpu_ctx.frame
            if not self._trimmed and gpu_ctx.frame - self._since >= TRIM_AT:
                self._trimmed = True
                gpu_ctx.trim(self._since)
        try:
            self._render_body(game, target_surface, seq, clean, view_w, view_h, gpu_target)
        finally:
            if gpu_target:
                game.display = orig_display

    def _render_body(
        self,
        game,
        target_surface: pygame.Surface,
        seq: Optional[List[str]],
        clean: bool,
        view_w: int,
        view_h: int,
        gpu_target: bool,
    ) -> None:
        # Start timing via HUD abstraction
        if not clean:
            self.perf_hud.begin_frame()
        # Behind a closed iris nothing of the world shows. The frame that loads
        # a level keeps it closed: that is long enough without the first
        # picture, whose art all has to go to the GPU
        loads = getattr(game, "loads", 0)
        opening = loads != self._loads and getattr(game, "transition", 0) < 0
        covered = gpu_target and not clean and (opening or iris_closed(game))
        self._loads = loads
        backdrop, render_scroll, direct_opaque = None, None, gpu_target
        if not covered:
            backdrop, render_scroll, direct_opaque = self._render_world(
                game, target_surface, seq, clean, view_h, gpu_target
            )

        if clean:
            self._present(
                game,
                target_surface,
                render_scroll,
                None,
                None,
                None,
                (0, 0),
                clean=True,
                direct_opaque=direct_opaque,
                gpu_backdrop=backdrop if gpu_target else None,
            )
            return

        # 6. HUD, on its own layer so it does not move with the camera:
        hud = self._hud_layer(game, target_surface.get_size())
        game_counts = {
            "players": len(getattr(game, "players", [])),
            "enemies": len(getattr(game, "enemies", [])),
            "projectiles": len(getattr(game, "projectiles", [])),
            "particles": len(getattr(game, "particles", [])),
            "sparks": len(getattr(game, "sparks", [])),
        }
        # (the level end shows the world alone)
        outro = getattr(game, "outro", None)
        hud_area = self._render_hud(game, hud, game_counts=game_counts) if outro is None else None
        if seq is not None:
            seq.append("hud")
        # Mark end of work segment (work portion excludes optional perf overlay drawing)
        self.perf_hud.end_work_segment()
        state_ref = getattr(game, "state_ref", None)
        perf = None
        if getattr(state_ref, "perf_enabled", False):
            # Add tile type counts (throttled via overlay rebuild) without heavy per-frame cost
            try:
                if hasattr(game, "tilemap") and hasattr(game.tilemap, "get_type_counts"):
                    self.perf_hud._game_counts = {
                        **getattr(self.perf_hud, "_game_counts", {}),  # existing entity counts
                        **{f"tile:{k}": v for k, v in game.tilemap.get_type_counts().items()},
                    }
                if hasattr(game, "cm") and hasattr(game.cm, "get_collectable_counts"):
                    self.perf_hud._game_counts = {
                        **getattr(self.perf_hud, "_game_counts", {}),
                        **game.cm.get_collectable_counts(),
                    }
            except Exception:
                pass
            # Performance overlay (timings + counts incl. tiles), composed in step 8
            perf = self.perf_hud.overlay()
            if seq is not None and self.perf_hud.last_sample:
                seq.append("perf")
        if hud_area:
            clip_rect = hud.get_rect()
            hud_area = hud_area.clip(clip_rect)
            raw_rects = getattr(self._game_hud, "last_rects", None)
            if raw_rects:
                self._hud_dirty_rects = [rc for r in raw_rects if (rc := r.clip(clip_rect)).w > 0 and rc.h > 0]
            else:
                self._hud_dirty_rects = [hud_area] if (hud_area.w > 0 and hud_area.h > 0) else []
        else:
            self._hud_dirty_rects = []
        self._hud_dirty = hud_area

        # 7. Compute screenshake offset
        import random

        # A short jolt that fades fast: at most SHAKE_PX game pixels right
        # after a hit, falling off with the square of the time left, so hits
        # in a row do not keep the picture jittering at full strength
        screenshake_offset = (0, 0)
        shake = getattr(game, "screenshake", 0)
        if getattr(game, "boss", None) is not None and game.boss.finishing:
            shake = 0  # the last blow is a still picture: a shake would bare the window's edges
        if shake:
            amp = SHAKE_PX * min(1.0, shake / 16) ** 2 * target_surface.get_width() / view_w
            screenshake_offset = (
                round((random.random() * 2 - 1) * amp),
                round((random.random() * 2 - 1) * amp),
            )
        if seq is not None:
            seq.append("effects_post")

        # 8. Scale + blit to target surface with screenshake
        if self._present(
            game,
            target_surface,
            render_scroll,
            hud,
            hud_area,
            perf,
            screenshake_offset,
            direct_opaque=direct_opaque,
            gpu_backdrop=backdrop if gpu_target else None,
        ):
            if seq is not None:
                seq.append("effects_transition")
        if seq is not None:
            seq.append("blit")
        # Finalize full frame timing (sample available next frame)
        self.perf_hud.end_frame(clock=getattr(game, "clock", None))

    def render_level(self, game) -> pygame.Surface:
        """The level alone at game size, without a sky behind it, where the camera is:
        a piece of a map picture (the level editor). The surface is used again."""
        return self._render_world(game, game.display_2, None, True, game.view_h, False)[0]

    def _render_world(self, game, target_surface, seq, clean: bool, view_h: int, gpu_target: bool) -> tuple:
        """Steps 1 to 5: the world at game size. Returns (the picture, the whole
        pixels the camera is at, if the picture is opaque)."""
        # 1. Clear primary off-screen buffer (on GPU, defer clear until right
        # before foreground draws so backdrop layers stay on one FBO with zero
        # extra framebuffer switches).
        if not gpu_target:
            game.display.fill((0, 0, 0, 0))
        if seq is not None:
            seq.append("clear")

        # 2. Background: when the atmosphere owns the background (lit worlds, or
        # when game-resolution world composition is enabled), compose directly
        # into the opaque world buffer so outline, foreground and water blits
        # hit SDL2's fast RGBA->RGB path (3-5x faster than RGBA->RGBA over
        # filled water) and skip the extra display_2 clear + full-screen copy.
        atmosphere = getattr(game, "atmosphere", None)
        direct_opaque = gpu_target or (atmosphere is not None and atmosphere.owns_background)
        # GPU open worlds draw background, layers and clouds at window pixels
        # in _present_gpu (as the software path does): drawn into the
        # sub-pixel-shifted game-sized backdrop they would jitter
        gpu_sky = gpu_target and atmosphere is not None and atmosphere.light is None
        if gpu_target:
            gpu_ctx = target_surface.ctx  # type: ignore[attr-defined]
            backdrop = gpu_ctx.target_surface("world_backdrop", game.display.get_size(), game.display.density)
            if atmosphere is not None:
                player = getattr(game, "player", None)
                home_y = player.rect().centery - view_h / 2 if player is not None else None
                if gpu_sky:
                    backdrop.fill((0, 0, 0, 0))
                else:
                    atmosphere.render_bg_and_layers(backdrop, game.scroll, home_y)
            else:
                backdrop.blit(game.assets["background"], (0, 0))
                home_y = None
        elif atmosphere is not None and direct_opaque:
            caps = web_runtime.capabilities()
            backdrop = self._ensure_opaque(
                game.display_2.get_size(),
                target_surface,
                match_format=caps.direct_world_upscale,
            )
            player = getattr(game, "player", None)
            home_y = player.rect().centery - view_h / 2 if player is not None else None
            clouds = game.clouds if getattr(game, "show_clouds", True) else None
            atmosphere.render_bg_and_layers(backdrop, game.scroll, home_y, clouds)
        else:
            game.display_2.fill((0, 0, 0, 0))
            backdrop = game.display_2
            home_y = None
        if seq is not None:
            seq.append("background")

        # 3. World & entities, at whole pixels (floor of the camera). The
        # remaining fraction is applied when upscaling (step 8).
        from scripts.ui import UI  # local import avoids cycles

        render_scroll = (math.floor(game.scroll[0]), math.floor(game.scroll[1]))
        # The particles behind the level, over the world's parallax layers
        # (those are drawn in step 8 for open worlds) and under the clouds
        if atmosphere is not None:
            if not direct_opaque:
                player = getattr(game, "player", None)
                home_y = player.rect().centery - view_h / 2 if player is not None else None
            atmosphere.render_back(backdrop, game.scroll, home_y)
        # Visual-only reactive world updates (foliage sway & water surface waves)
        # pause cleanly during hitstop and pause-menu freezes.
        if not getattr(game, "hitstop", 0) and not getattr(game, "_paused_freeze", False):
            if atmosphere is not None:
                atmosphere.update_foliage(game)
            tilemap = getattr(game, "tilemap", None)
            if tilemap is not None and getattr(tilemap, "water", None):
                wr = tilemap.water_renderer()
                if wr is not None:
                    wr.update(game)
        # On GPU, draw backdrop layers first (while world_backdrop FBO is still
        # bound), then bind+clear world_display once for all foreground elements.
        if gpu_target:
            UI.render_backdrop_elements(game, render_scroll, backdrop, clouds=not gpu_sky)
            game.display.fill((0, 0, 0, 0))
        # Render ghost before world to keep player on top (not at the level
        # end: the spotlight is on the ninja alone)
        replay_mgr = getattr(game, "replay", None)
        if replay_mgr and getattr(game, "outro", None) is None:
            try:
                replay_mgr.render_ghost(game.display, render_scroll)
            except Exception:
                pass
        UI.render_game_elements(game, render_scroll, backdrop=backdrop, skip_backdrop=gpu_target)
        if seq is not None:
            seq.append("world")

        # 4. Compose foreground layer, then water front tint & level-end rings.
        # On opaque backdrops, drawing front water after backdrop.blit(display)
        # keeps open water alpha=0 on display AND hits SDL2's fast RGBA->RGB
        # blitter. On SRCALPHA backdrops, display_2 is already filled by
        # water_back (dA>0), so drawing water onto display first stays faster
        # and matches the reference pixels.
        outro = getattr(game, "outro", None)
        if direct_opaque:
            backdrop.blit(game.display, (0, 0))
        water_dst = backdrop if direct_opaque else game.display
        if getattr(game.tilemap, "water", None):
            game.tilemap.render_water(water_dst, render_scroll, getattr(game, "tick", 0))
            if not getattr(game, "dead", 0):
                for player in getattr(game, "players", None) or ():
                    player.render_breath(water_dst, offset=render_scroll)
        if outro is not None and not clean:
            outro.render_world(water_dst, render_scroll)
        if not direct_opaque:
            backdrop.blit(game.display, (0, 0))

        # 5. Atmosphere front particles & grade
        # Particles in front of the level; they hold still with the rest of
        # the picture during hit-stop. The world's light is added in step 8.
        if atmosphere is not None:
            if not getattr(game, "hitstop", 0):
                atmosphere.update()
            player = getattr(game, "player", None) if not getattr(game, "dead", 0) else None
            if player is not None:
                self._light_at = player.rect().center
            atmosphere.render_front(backdrop, game.scroll)
            # The world's grade over level, entities and particles (not the HUD)
            atmosphere.grade_level(backdrop)
        # Dash afterimages: half-transparent, so after the grade (it would
        # wash them out), straight onto the level layer
        held = getattr(game, "boss", None) is not None and game.boss.finishing  # the last blow fills the picture
        for player in () if held else getattr(game, "players", None) or ():
            if getattr(player, "lives", 0) > 0 and hasattr(player, "render_trail"):
                player.render_trail(backdrop, render_scroll)
        # World-space feedback popups (+1, CHECKPOINT!, BLOCKED): kept sharp above the grade
        popups = getattr(game, "popups", None)
        if popups is not None and not clean:
            if not getattr(game, "hitstop", 0) and not getattr(game, "_paused_freeze", False):
                popups.update()
            popups.render(backdrop, render_scroll)
        if seq is not None:
            seq.append("compose")
        return backdrop, render_scroll, direct_opaque

    # Full frame time available next frame via self._last_frame_ms

    def _background(self, game, size) -> pygame.Surface:
        """Background image (its upper, screen-sized part) scaled to `size`. A picture of another
        shape, as in the level editor, shows less of it: it is never stretched."""
        src = game.assets["background"]
        if self._bg is None or self._bg_src is not src or self._bg.get_size() != size:
            w, h = src.get_width(), min(src.get_height(), game.BASE_H)
            k = min(w / size[0], h / size[1])
            part = max(1, round(size[0] * k)), max(1, round(size[1] * k))
            view = src.subsurface(((w - part[0]) // 2, 0, *part))
            scaled = pygame.transform.scale(view, size)
            # The asset's black colorkey would only skip pixels that end up
            # black anyway, but checking each one makes this blit ~6 ms
            scaled.set_colorkey(None)
            self._bg = pygame.Surface(size, 0, 32)  # opaque, so blitting it is a plain copy
            self._bg.blit(scaled, (0, 0))
            self._bg_src = src
        return self._bg

    def _draw_background(self, game, frame, twin: bool) -> None:
        """The background image (its HD `twin`) over the whole of the GPU frame.

        On wider-than-16:9 frames (full-screen smartphones), crops vertically from
        the top to match the frame's aspect ratio so the sky and sun never stretch.
        """
        src = game.assets["background"]
        fw, fh = frame.get_size()
        w, h = min(src.get_width(), game.BASE_W), min(src.get_height(), game.BASE_H)
        if fw > 0 and fh > 0 and fw * h > fh * w:
            h = max(1, min(h, round(w * fh / fw)))
        key = (src, w, h)
        if self._bg_view is None or self._bg_view_src != key:
            view = src.subsurface((0, 0, w, h)).copy()
            view.set_colorkey(None)
            k = hd.DENSITY
            hd.derive(view, src, lambda art: art.subsurface((0, 0, w * k, h * k)).copy(), once=True)
            self._bg_view, self._bg_view_src = view, key
        frame.draw_scaled(self._bg_view, (0, 0, fw, fh), twin=twin)

    def _hud_layer(self, game, target_size: Optional[tuple[int, int]] = None) -> pygame.Surface:
        hud_h = game.BASE_H
        if target_size is not None and target_size[0] > 0 and target_size[1] > 0:
            hud_w = max(game.BASE_W, round(hud_h * target_size[0] / target_size[1]))
        else:
            hud_w = game.BASE_W
        size = (hud_w, hud_h)
        if self._hud is None or self._hud.get_size() != size:
            self._hud = pygame.Surface(size, pygame.SRCALPHA)
        elif self._hud_dirty_rects:
            for r in self._hud_dirty_rects:
                self._hud.fill((0, 0, 0, 0), r)
        elif self._hud_dirty:
            self._hud.fill((0, 0, 0, 0), self._hud_dirty)
        return self._hud

    def _scaled_perf(self, game, overlay, size):
        """The perf overlay scaled to window `size`, and its position there.

        The overlay is rebuilt only every 10th frame, so it is scaled once per
        rebuild. Scaled with the HUD layer every frame it cost ~1 ms per frame.
        """
        safe_left = web_runtime.safe_area_insets(*size)[3]
        if self._perf is None or self._perf[0] is not overlay or self._perf[1] != (size, safe_left):
            s = size[1] / game.BASE_H
            w, h = overlay.get_size()
            y = game.BASE_H - 170
            if y + h > game.BASE_H:  # keep it on screen
                y = game.BASE_H - h - 5
            scaled = pygame.transform.scale(overlay, (round(w * s), round(h * s)))
            # Mostly transparent: RLE skips the empty runs (0.09 -> 0.02 ms per blit)
            scaled.set_alpha(255, pygame.RLEACCEL)
            self._perf = (overlay, (size, safe_left), scaled, (round(5 * s) + safe_left, round(y * s)))
        return self._perf[2], self._perf[3]

    def _ensure_opaque(
        self,
        size: tuple[int, int],
        fmt_surface: pygame.Surface,
        *,
        match_format: bool,
    ) -> pygame.Surface:
        """Return the cached opaque world buffer, recreating when size or format changes."""
        if (
            self._opaque is None
            or self._opaque.get_size() != size
            or (
                match_format
                and (
                    self._opaque.get_bitsize() != fmt_surface.get_bitsize()
                    or self._opaque.get_masks() != fmt_surface.get_masks()
                )
            )
        ):
            self._opaque = pygame.Surface(size, 0, fmt_surface) if match_format else pygame.Surface(size, 0, 32)
        return self._opaque

    def _present(
        self,
        game,
        target_surface,
        render_scroll,
        hud,
        hud_area,
        perf,
        shake,
        clean=False,
        direct_opaque=False,
        gpu_backdrop=None,
    ) -> bool:
        """Compose the frame onto `target_surface`; True if the iris covered part of it."""
        size = target_surface.get_size()
        view_w = getattr(game, "view_w", game.BASE_W)
        view_h = getattr(game, "view_h", game.BASE_H)
        wsx, wsy = size[0] / view_w, size[1] / view_h
        hud_w, hud_h = hud.get_size() if hud is not None else (game.BASE_W, game.BASE_H)
        hsx, hsy = size[0] / hud_w, size[1] / hud_h
        if gpu_renderer.is_gpu_surface(target_surface):
            return self._present_gpu(
                game,
                target_surface,
                gpu_backdrop,
                render_scroll,
                hud,
                hud_area,
                perf,
                shake,
                size,
                view_w,
                view_h,
                wsx,
                wsy,
                hsx,
                hsy,
                clean=clean,
            )
        caps = web_runtime.capabilities()
        # Compose background (static), world (camera-shifted) and HUD (static)
        # in an opaque buffer unless direct_target_present guarantees an opaque
        # target surface (avoids macOS alpha=0 black-blending artifacts while
        # skipping an extra full-screen copy when safe).
        direct_target = (
            caps.direct_target_present and shake == (0, 0) and (clean or getattr(game, "outro", None) is None)
        )
        # A window without an alpha channel (pygame.SCALED) is opaque as well:
        # there the shake moves the finished picture in place
        in_window = (
            not direct_target
            and target_surface is pygame.display.get_surface()
            and target_surface.get_bitsize() == 32
            and not target_surface.get_masks()[3]
        )
        edges = _edges(target_surface, shake) if in_window and shake != (0, 0) else []
        if direct_target or in_window:
            frame = target_surface
        else:
            if self._frame is None or self._frame.get_size() != size:
                self._frame = _frame_buffer(size)
            frame = self._frame
        atmosphere = getattr(game, "atmosphere", None)
        lights = atmosphere.collect_lights(game) if atmosphere is not None else None
        world = game.display_2
        if atmosphere is not None and atmosphere.owns_background:
            if direct_opaque and self._opaque is not None:
                # Background, layers, world & grade were already composed directly
                # into self._opaque; apply only lighting, glows and vignette here.
                atmosphere.apply_lit_post(self._opaque, game.scroll, self._light_at, lights=lights)
            else:
                opaque = self._ensure_opaque(world.get_size(), frame, match_format=caps.direct_world_upscale)
                atmosphere.compose_lit(opaque, world, game.scroll, self._light_at, lights=lights)
            world = self._opaque
        else:
            frame.blit(self._background(game, size), (0, 0))
            # The world's parallax layers, at window pixels (see scripts/atmosphere.py)
            if atmosphere is not None:
                if atmosphere.clouds_behind and getattr(game, "show_clouds", True):
                    game.clouds.render_scaled(frame, game.scroll, world.get_size(), (wsx, wsy))
                atmosphere.render_layers(frame, game.scroll)
        # Sub-pixel camera: the world was drawn at floor(scroll). Shifting the
        # upscaled image by the rest (in window pixels) makes the camera glide
        # instead of stepping by whole upscaled game pixels.
        ox = -round((game.scroll[0] - render_scroll[0]) * wsx)
        oy = -round((game.scroll[1] - render_scroll[1]) * wsy)
        if (
            caps.direct_world_upscale
            and world is self._opaque
            and world.get_bitsize() == frame.get_bitsize()
            and world.get_masks() == frame.get_masks()
        ):
            # Single direct C upscale from game-res opaque buffer straight into frame
            # (skips intermediate scaled buffer + full-screen copy).
            crop = world.subsurface((0, 0, min(view_w, world.get_width()), min(view_h, world.get_height())))
            pygame.transform.scale(crop, size, frame)
        else:
            if (wsx, wsy) != (1, 1):
                w, h = world.get_size()
                scaled_size = (round(w * wsx), round(h * wsy))
                scaler = row_scaler(world, scaled_size)
                if world.get_flags() & pygame.SRCALPHA:
                    dst = _scaled_world_buffer(scaled_size, world)
                    scaler.draw(world, dst)
                    frame.blit(dst, (ox, oy))
                else:
                    scaler.draw(world, frame, (ox, oy))
            else:
                frame.blit(world, (ox, oy))
        # Open worlds: emissive glows and vignette over background, layers and
        # level, under the HUD (lit worlds compose both at game size)
        if atmosphere is not None and not atmosphere.owns_background:
            atmosphere.render_glows(frame, game.scroll, lights, view_size=(view_w, view_h))
            atmosphere.apply_vignette(frame)
        # The level end's camera moves in on the flag (scripts/transitions.py)
        crop = zoom_crop(game, size)
        if crop is not None:
            if self._zoomed is None or self._zoomed.get_size() != size or self._zoomed.get_masks() != frame.get_masks():
                self._zoomed = pygame.Surface(size, 0, frame)
            pygame.transform.scale(frame.subsurface(crop), size, self._zoomed)
            frame.blit(self._zoomed, (0, 0))
        if clean:
            if frame is not target_surface:
                target_surface.blit(frame, (0, 0))
            return False
        # The end of a run: the world drains to grey (a game over) with the
        # ninja in colour on it, the flash, then the iris over the world
        # (under the HUD: the level card shows over the black)
        outro = getattr(game, "outro", None)
        if outro is not None:
            gray = outro.gray()
            if gray > 0:
                if self._gray is None or self._gray.get_size() != size:
                    self._gray = pygame.Surface(size, 0, frame)
                pygame.transform.grayscale(frame, self._gray)
                if outro.TINT is not None:
                    self._gray.fill(outro.TINT, special_flags=pygame.BLEND_MULT)
                self._gray.set_alpha(round(255 * gray))
                frame.blit(self._gray, (0, 0))
            if outro.HERO:
                from scripts.transitions import render_hero

                render_hero(frame, game, render_scroll, (wsx, wsy), (ox, oy))
            alpha = outro.flash_alpha()
            if alpha:
                if self._flash is None or self._flash.get_size() != size:
                    self._flash = pygame.Surface(size, 0, 32)
                self._flash.fill(outro.FLASH_COLOR)
                self._flash.set_alpha(alpha)
                frame.blit(self._flash, (0, 0))
            outro.render_screen(frame)
        irised = self._iris.render(frame, game)
        if hud_area:
            # Scale & blit each individual HUD widget rect (skips ~70% empty space
            # between left stack, center pill & right timer and reuses scale buffers).
            rects = self._hud_dirty_rects or [hud_area]
            for r in rects:
                part = hud.subsurface(r)
                if (hsx, hsy) != (1, 1):
                    sw, sh = round(r.w * hsx), round(r.h * hsy)
                    if sw <= 0 or sh <= 0:
                        continue
                    sbuf = self._hud_scaled_bufs.get((sw, sh))
                    if sbuf is None:
                        if len(self._hud_scaled_bufs) >= 24:
                            self._hud_scaled_bufs.clear()
                        sbuf = pygame.Surface((sw, sh), pygame.SRCALPHA)
                        self._hud_scaled_bufs[(sw, sh)] = sbuf
                    part = pygame.transform.scale(part, (sw, sh), sbuf)
                frame.blit(part, (round(r.x * hsx), round(r.y * hsy)))
        hint = self._hint(game, size, shown=outro is None)
        if hint is not None:
            frame.blit(*hint)
        if perf is not None:
            frame.blit(*self._scaled_perf(game, perf, size))
        if frame is not target_surface:
            target_surface.blit(frame, shake)
        elif in_window and shake != (0, 0):
            target_surface.scroll(*shake)
            target_surface.fblits(edges)
        return irised

    def _present_gpu(
        self,
        game,
        target_surface,
        gpu_backdrop,
        render_scroll,
        hud,
        hud_area,
        perf,
        shake,
        size,
        view_w,
        view_h,
        wsx,
        wsy,
        hsx,
        hsy,
        *,
        clean: bool = False,
    ) -> bool:
        """GPU-accelerated frame presentation onto a ``GPUSurface``."""
        sx_off, sy_off = shake
        outro = getattr(game, "outro", None)
        if gpu_backdrop is None:  # behind the closed iris
            target_surface.fill((0, 0, 0))
            irised = True
        else:
            self._compose_gpu(
                game, target_surface, gpu_backdrop, render_scroll, shake, size, (view_w, view_h), (wsx, wsy), clean
            )
            if clean:
                return False
            irised = self._iris.render(target_surface, game, offset=shake)
        if hud_area:
            rects = self._hud_dirty_rects or [hud_area]
            hud_items = []
            for r in rects:
                sw, sh = round(r.w * hsx), round(r.h * hsy)
                if sw > 0 and sh > 0:
                    hud_items.append((r, (round(r.x * hsx) + sx_off, round(r.y * hsy) + sy_off, sw, sh)))
            if hud_items:
                target_surface.draw_streaming_rects("hud", hud, hud_items, blend_mode=gpu_renderer.BLEND_ALPHA)
        hint = self._hint(game, size, shown=outro is None)
        if hint is not None:
            hsurf, (hx, hy) = hint
            target_surface.blit(hsurf, (hx + sx_off, hy + sy_off))
        if perf is not None:
            psurf, (px, py) = self._scaled_perf(game, perf, size)
            target_surface.blit(psurf, (px + sx_off, py + sy_off))
        return irised

    def _compose_gpu(
        self, game, target_surface, gpu_backdrop, render_scroll, shake, size, view, scale, clean: bool
    ) -> None:
        """The world's picture and the end of a run onto the window.

        The world is composed in a window-sized render target (`frame`), then
        drawn onto the window shifted by the screen shake. Open worlds draw
        background, parallax layers and clouds there at window pixels, under
        the transparent game-sized backdrop, then glows and vignette over it,
        as the software path does: inside the backdrop, which is shifted by
        the camera's sub-pixel remainder, they would jitter.

        With HD graphics (scripts/hd.py) one of the world's pixels rarely covers
        whole window pixels: the world is enlarged by a whole number and then
        filtered down to the window, so its pixels stay even. A frame that is
        scaled once more has twice the window's pixels each way instead.
        """
        view_w, view_h = view
        wsx, wsy = scale
        atmosphere = getattr(game, "atmosphere", None)
        # An open world's atmosphere (no light of its own): its sky is drawn here
        sky = atmosphere if atmosphere is not None and atmosphere.light is None else None
        lights = atmosphere.collect_lights(game) if atmosphere is not None else None
        if atmosphere is not None and sky is None:
            atmosphere.apply_lit_post(gpu_backdrop, game.scroll, self._light_at, lights=lights)
        ctx = target_surface.ctx
        density = gpu_backdrop.density
        hires = density != 1
        crop = zoom_crop(game, size)
        # HD: a frame that is shown scaled again (the level end's camera, a
        # window of another size) needs more pixels than the window has
        fine = hires and (crop is not None or not ctx.native)
        if fine:
            frame = ctx.target_surface("world_large", size, density, smooth=True)
        else:
            frame = ctx.target_surface("world_frame", size, smooth=hires)
        if sky is not None:
            sky_frame = ctx.target_surface("world_sky", size) if fine else frame
            self._draw_background(game, sky_frame, hires)
            clouds = getattr(game, "show_clouds", True)
            if clouds and sky.clouds_behind:
                game.clouds.render_scaled(sky_frame, game.scroll, gpu_backdrop.get_size(), (wsx, wsy), smooth=hires)
            sky.render_layers(sky_frame, game.scroll, twins=hires)
            if sky_frame is not frame:
                frame.draw_scaled(sky_frame, (0, 0, *size))
            if clouds and not sky.clouds_behind:
                game.clouds.render_scaled(
                    frame, game.scroll, gpu_backdrop.get_size(), (wsx, wsy), smooth=hires and not fine
                )
        bw, bh = gpu_backdrop.get_size()
        ox = -round((game.scroll[0] - render_scroll[0]) * wsx)
        oy = -round((game.scroll[1] - render_scroll[1]) * wsy)
        if bw > view_w and bh > view_h:
            src_w, src_h = view_w + 1, view_h + 1
            dst_rect = (ox, oy, round(src_w * wsx), round(src_h * wsy))
        else:
            src_w, src_h = min(view_w, bw), min(view_h, bh)
            dst_rect = (0, 0, size[0], size[1])
        srcrect = (0, 0, src_w, src_h)
        blend = gpu_renderer.BLEND_NONE if sky is None else ctx.blend_premultiplied
        # (a fine frame has twice the pixels and is itself filtered down)
        draw = frame.draw_scaled if fine else frame.draw_even
        draw(gpu_backdrop, dst_rect, srcrect=srcrect, blend_mode=blend)
        if sky is not None:
            sky.render_glows(frame, game.scroll, lights, view_size=(view_w, view_h))
            sky.apply_vignette(frame)
        sx_off, sy_off = shake
        if sx_off or sy_off:
            target_surface.fill((0, 0, 0, 255))
        target_surface.draw_scaled(frame, (sx_off, sy_off, size[0], size[1]), srcrect=crop)
        if clean:
            return

        outro = getattr(game, "outro", None)
        if outro is not None:
            gray = outro.gray()
            if gray > 0:
                self._draw_gray(game, target_surface, frame, (view_w, view_h), density, shake, gray)
            if outro.HERO:
                from scripts.transitions import render_hero

                render_hero(target_surface, game, render_scroll, (wsx, wsy), (ox + sx_off, oy + sy_off), density)
            alpha = outro.flash_alpha()
            if alpha:
                target_surface.fill_blend((*outro.FLASH_COLOR, alpha))
            outro.render_screen(target_surface)

    def _draw_gray(self, game, target, frame, view, density, shake, gray) -> None:
        """The world of `frame` in grey over `target`, as strong as `gray` (0..1).

        A GPU blend cannot mix color channels, so the grey is made by the CPU
        from a readback, which is slow, above all in the browser: only where
        the iris leaves the picture open, and only once while the hit-stop
        holds it still. It has the world's `density` as soon as that is no more
        pixels than the whole view at game size; until then the grey is faint
        and moving.
        """
        from scripts.transitions import iris_area

        w, h = target.get_size()
        part = area = pygame.Rect(0, 0, *view)
        opened = iris_area(game)
        if opened is not None:
            # Out to where game pixels end on whole window pixels
            gx, gy = view[0] // math.gcd(view[0], w), view[1] // math.gcd(view[1], h)
            x0, y0 = opened.x // gx * gx, opened.y // gy * gy
            part = area.clip((x0, y0, -(-opened.right // gx) * gx - x0, -(-opened.bottom // gy) * gy - y0))
            if not part:
                return
        if part.w * part.h * density**2 > view[0] * view[1]:
            density = 1
        full = (view[0] * density, view[1] * density)
        if self._gray is None or self._gray.get_size() != full:
            self._gray, self._gray_of = pygame.Surface(full), None
        shown = (game.outro, game.tick, tuple(game.scroll), tuple(part)) if getattr(game, "hitstop", 0) else None
        fresh = shown is None or shown != self._gray_of
        self._gray_of = shown
        there = pygame.Rect(0, 0, part.w * density, part.h * density)
        if fresh:
            small = target.ctx.target_surface("outro_gray", full)
            small.draw_scaled(frame, (0, 0, *full))
            pixels = self._gray.subsurface(there)
            small.to_surface(pixels, there.move(part.x * density, part.y * density))
            pygame.transform.grayscale(pixels, pixels)
        dst = (part.x * w // view[0], part.y * h // view[1], part.w * w // view[0], part.h * h // view[1])
        target.draw_streaming_rects(
            "outro_gray",
            self._gray,
            ((there, (dst[0] + shake[0], dst[1] + shake[1], dst[2], dst[3])),),
            alpha=round(255 * gray),
            color=game.outro.TINT or (255, 255, 255),
            upload=fresh,
        )

    def _hint(self, game, size, shown=True):
        """The control hint the player stands in (scripts/hints.py) as (surface,
        position) in window pixels, or None; it fades in and out (HintFader).
        Drawn apart from the HUD layer, whose dirty area it would stretch over
        the whole screen, and rendered and scaled once per text."""
        from scripts.hints import BUBBLE, HintFader, active_hint, render_hint
        from scripts.input_devices import DEVICES
        from scripts.settings import settings

        target = active_hint(getattr(game, "tilemap", None), getattr(game, "player", None)) if shown else None
        if self._hint_fader is None:
            self._hint_fader = HintFader()
        key, alpha = self._hint_fader.update(target)
        if key is None or alpha <= 0:
            return None
        cached = self._hint_cache
        # Other bindings or another device in use: other key caps
        version = (key, size, settings.bindings_revision, DEVICES.revision)
        if cached is None or cached[0] != version:
            from scripts.localization import LocalizationService

            panel = render_hint(LocalizationService.get().translate(key))
            s = size[1] / game.BASE_H
            if s != 1:
                panel = pygame.transform.scale(panel, (round(panel.get_width() * s), round(panel.get_height() * s)))
            bottom = HINT_BOTTOM_MP if getattr(game, "predicting", False) is True else HINT_BOTTOM
            y = size[1] - panel.get_height() - round(bottom * s)
            if key == BUBBLE:
                y = round(HINT_TOP_BUBBLE * s)
            elif DEVICES.touch:
                y = round(HINT_TOP_TOUCH * s)
            pos = ((size[0] - panel.get_width()) // 2, y)
            cached = self._hint_cache = (version, panel, pos)
        cached[1].set_alpha(alpha)
        return cached[1], cached[2]

    def _render_hud(self, game, surface, game_counts=None) -> Optional[pygame.Rect]:
        """Draw the HUD onto `surface`; return the area drawn on."""
        area = self._game_hud.render(game, surface)
        # Pass counts to performance HUD via perf_hud.overlay call later
        if game_counts is not None:
            try:
                # Attach for perf overlay rendering (perf_hud.overlay uses UI.perf_overlay)
                self.perf_hud._game_counts = game_counts  # type: ignore[attr-defined]
            except Exception:
                pass
        return area


__all__ = ["Renderer"]
