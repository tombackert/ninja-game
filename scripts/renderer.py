"""Unified rendering pipeline (Issue 14).

This module centralizes frame composition order so that all game states
(`GameState`, `MultiplayerGameState`) follow the same deterministic
layering. This is a transitional orchestrator; future
iterations (Issues 15–18) will replace direct asset / effect access
with dedicated systems (AssetManager, ParticleSystem, etc.).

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
from typing import List, Optional

import pygame

# Largest screen shake offset in game pixels (scaled to the window)
SHAKE_PX = 3
HINT_BOTTOM = 12  # base pixels between the control hint panel and the bottom of the screen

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
_FRAMES: dict = {}
_SCALED_WORLDS: dict = {}


def _frame_buffer(size) -> pygame.Surface:
    frame = _FRAMES.get(size)
    if frame is None:
        frame = _FRAMES[size] = pygame.Surface(size)
    return frame


def _scaled_world_buffer(size, src: pygame.Surface) -> pygame.Surface:
    flags = src.get_flags() & pygame.SRCALPHA
    key = (size, src.get_bitsize(), src.get_masks(), flags)
    buf = _SCALED_WORLDS.get(key)
    if buf is None:
        buf = _SCALED_WORLDS[key] = pygame.Surface(size, flags, src)
    return buf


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
        # HUD layer: drawn on top of the world without the camera's sub-pixel shift
        self._hud: Optional[pygame.Surface] = None
        self._hud_dirty: Optional[pygame.Rect] = None
        self._hud_dirty_rects: List[pygame.Rect] = []
        self._hud_scaled_bufs: dict = {}
        self._hint_cache = None  # ((text key, window size), scaled panel, position) of the control hint
        self._hint_fader = None  # scripts.hints.HintFader, made on the first frame
        # Background scaled to the window (rebuilt if the source or size changes)
        self._bg: Optional[pygame.Surface] = None
        self._bg_src: Optional[pygame.Surface] = None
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
        # Start timing via HUD abstraction
        if not clean:
            self.perf_hud.begin_frame()
        # 1. Clear primary off-screen buffer
        game.display.fill((0, 0, 0, 0))
        if seq is not None:
            seq.append("clear")

        # 2. Background: when the atmosphere owns the background (lit worlds on
        # desktop, all worlds on web), compose directly into the opaque world
        # buffer so outline, foreground and water blits hit SDL2's fast RGBA->RGB
        # path (3-5x faster than RGBA->RGBA over filled water) and skip the extra
        # display_2 clear + full-screen alpha copy.
        atmosphere = getattr(game, "atmosphere", None)
        direct_opaque = atmosphere is not None and atmosphere.owns_background
        if atmosphere is not None and atmosphere.owns_background:
            from scripts.web_runtime import is_web

            web = is_web()
            wsize = game.display_2.get_size()
            if (
                self._opaque is None
                or self._opaque.get_size() != wsize
                or (
                    web
                    and (
                        self._opaque.get_bitsize() != target_surface.get_bitsize()
                        or self._opaque.get_masks() != target_surface.get_masks()
                    )
                )
            ):
                self._opaque = pygame.Surface(wsize, 0, target_surface) if web else pygame.Surface(wsize)
            backdrop = self._opaque
            player = getattr(game, "player", None)
            home_y = player.rect().centery - view_h / 2 if player is not None else None
            atmosphere.render_bg_and_layers(backdrop, game.scroll, home_y)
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
        # Render ghost before world to keep player on top (not at the level
        # end: the spotlight is on the ninja alone)
        replay_mgr = getattr(game, "replay", None)
        if replay_mgr and getattr(game, "outro", None) is None:
            try:
                replay_mgr.render_ghost(game.display, render_scroll)
            except Exception:
                pass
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
        UI.render_game_elements(game, render_scroll, backdrop=backdrop)
        if seq is not None:
            seq.append("world")

        # 4. Compose foreground layer, then water front tint & level-end rings.
        # On opaque backdrops (lit worlds and all web worlds), drawing front water
        # after backdrop.blit(display) keeps open water alpha=0 on display AND hits
        # SDL2's 5x faster RGBA->RGB blitter. On SRCALPHA backdrops (open worlds on
        # desktop), display_2 is already filled by water_back (dA>0), so drawing
        # water onto display first stays faster and matches the reference pixels.
        outro = getattr(game, "outro", None)
        if direct_opaque:
            backdrop.blit(game.display, (0, 0))
            if getattr(game.tilemap, "water", None):
                game.tilemap.render_water(backdrop, render_scroll, getattr(game, "tick", 0))
                if not getattr(game, "dead", 0):
                    for player in getattr(game, "players", None) or ():
                        player.render_breath(backdrop, offset=render_scroll)
            if outro is not None and not clean:
                outro.render_world(backdrop, render_scroll)
        else:
            if getattr(game.tilemap, "water", None):
                game.tilemap.render_water(game.display, render_scroll, getattr(game, "tick", 0))
                if not getattr(game, "dead", 0):
                    for player in getattr(game, "players", None) or ():
                        player.render_breath(game.display, offset=render_scroll)
            if outro is not None and not clean:
                outro.render_world(game.display, render_scroll)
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
        for player in getattr(game, "players", None) or ():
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

        if clean:
            self._present(
                game, target_surface, render_scroll, None, None, None, (0, 0), clean=True, direct_opaque=direct_opaque
            )
            return

        # 6. HUD, on its own layer so it does not move with the camera:
        hud = self._hud_layer(game)
        game_counts = {
            "players": len(getattr(game, "players", [])),
            "enemies": len(getattr(game, "enemies", [])),
            "projectiles": len(getattr(game, "projectiles", [])),
            "particles": len(getattr(game, "particles", [])),
            "sparks": len(getattr(game, "sparks", [])),
        }
        # (the level end shows the world alone)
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
            game, target_surface, render_scroll, hud, hud_area, perf, screenshake_offset, direct_opaque=direct_opaque
        ):
            if seq is not None:
                seq.append("effects_transition")
        if seq is not None:
            seq.append("blit")
        # Finalize full frame timing (sample available next frame)
        self.perf_hud.end_frame(clock=getattr(game, "clock", None))

    # Full frame time available next frame via self._last_frame_ms

    def _background(self, game, size) -> pygame.Surface:
        """Background image (its top-left screen-sized part) scaled to `size`."""
        src = game.assets["background"]
        if self._bg is None or self._bg_src is not src or self._bg.get_size() != size:
            view = src.subsurface((0, 0, min(src.get_width(), game.BASE_W), min(src.get_height(), game.BASE_H)))
            scaled = pygame.transform.scale(view, size)
            # The asset's black colorkey would only skip pixels that end up
            # black anyway, but checking each one makes this blit ~6 ms
            scaled.set_colorkey(None)
            self._bg = pygame.Surface(size)  # opaque, so blitting it is a plain copy
            self._bg.blit(scaled, (0, 0))
            self._bg_src = src
        return self._bg

    def _hud_layer(self, game) -> pygame.Surface:
        size = (game.BASE_W, game.BASE_H)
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
        if self._perf is None or self._perf[0] is not overlay or self._perf[1] != size:
            sx, sy = size[0] / game.BASE_W, size[1] / game.BASE_H
            w, h = overlay.get_size()
            y = game.BASE_H - 170
            if y + h > game.BASE_H:  # keep it on screen
                y = game.BASE_H - h - 5
            scaled = pygame.transform.scale(overlay, (round(w * sx), round(h * sy)))
            # Mostly transparent: RLE skips the empty runs (0.09 -> 0.02 ms per blit)
            scaled.set_alpha(255, pygame.RLEACCEL)
            self._perf = (overlay, size, scaled, (round(5 * sx), round(y * sy)))
        return self._perf[2], self._perf[3]

    def _present(
        self, game, target_surface, render_scroll, hud, hud_area, perf, shake, clean=False, direct_opaque=False
    ) -> bool:
        """Compose the frame onto `target_surface`; True if the iris covered part of it."""
        size = target_surface.get_size()
        view_w = getattr(game, "view_w", game.BASE_W)
        view_h = getattr(game, "view_h", game.BASE_H)
        wsx, wsy = size[0] / view_w, size[1] / view_h
        hsx, hsy = size[0] / game.BASE_W, size[1] / game.BASE_H
        from scripts.web_runtime import is_web

        web = is_web()
        # Compose background (static), world (camera-shifted) and HUD (static)
        # in an opaque buffer. Alpha blits straight onto the window would be
        # wrong: on macOS its surface has alpha 0, which turns them black.
        # On web (software SDL2 in WASM), compose straight onto target_surface
        # when unshaken (including clean menu-demo frames) to skip an extra
        # 1280x720 copy every frame.
        direct_target = web and shake == (0, 0) and (clean or getattr(game, "outro", None) is None)
        if direct_target:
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
                if (
                    self._opaque is None
                    or self._opaque.get_size() != world.get_size()
                    or (
                        web
                        and (
                            self._opaque.get_bitsize() != frame.get_bitsize()
                            or self._opaque.get_masks() != frame.get_masks()
                        )
                    )
                ):
                    self._opaque = (
                        pygame.Surface(world.get_size(), 0, frame) if web else pygame.Surface(world.get_size())
                    )
                atmosphere.compose_lit(self._opaque, world, game.scroll, self._light_at, lights=lights)
            world = self._opaque
        else:
            frame.blit(self._background(game, size), (0, 0))
            # The world's parallax layers, at window pixels (see scripts/atmosphere.py)
            if atmosphere is not None:
                atmosphere.render_layers(frame, game.scroll)
        # Sub-pixel camera: the world was drawn at floor(scroll). Shifting the
        # upscaled image by the rest (in window pixels) makes the camera glide
        # instead of stepping by whole upscaled game pixels.
        ox = -round((game.scroll[0] - render_scroll[0]) * wsx)
        oy = -round((game.scroll[1] - render_scroll[1]) * wsy)
        if (
            web
            and world is self._opaque
            and world.get_bitsize() == frame.get_bitsize()
            and world.get_masks() == frame.get_masks()
        ):
            # Single direct C upscale from game-res opaque buffer straight into frame
            # (skips intermediate 1280x720 scaled buffer + full-screen copy in WASM).
            crop = world.subsurface((0, 0, min(view_w, world.get_width()), min(view_h, world.get_height())))
            pygame.transform.scale(crop, size, frame)
        else:
            if (wsx, wsy) != (1, 1):
                w, h = world.get_size()
                scaled_size = (round(w * wsx), round(h * wsy))
                dst = _scaled_world_buffer(scaled_size, world)
                world = pygame.transform.scale(world, scaled_size, dst)
            frame.blit(world, (ox, oy))
        # Open worlds: emissive glows and vignette over background, layers and
        # level, under the HUD (lit worlds compose both at game size)
        if atmosphere is not None and not atmosphere.owns_background:
            atmosphere.render_glows(frame, game.scroll, lights, view_size=(view_w, view_h))
            atmosphere.apply_vignette(frame)
        if clean:
            if not direct_target:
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
                    self._gray = pygame.Surface(size)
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
                    self._flash = pygame.Surface(size)
                self._flash.fill(outro.FLASH_COLOR)
                self._flash.set_alpha(alpha)
                frame.blit(self._flash, (0, 0))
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
        if not direct_target:
            target_surface.blit(frame, shake)
        return irised

    def _hint(self, game, size, shown=True):
        """The control hint the player stands in (scripts/hints.py) as (surface,
        position) in window pixels, or None; it fades in and out (HintFader).
        Drawn apart from the HUD layer, whose dirty area it would stretch over
        the whole screen, and rendered and scaled once per text."""
        from scripts.hints import HintFader, active_hint, render_hint

        target = active_hint(getattr(game, "tilemap", None), getattr(game, "player", None)) if shown else None
        if self._hint_fader is None:
            self._hint_fader = HintFader()
        key, alpha = self._hint_fader.update(target)
        if key is None or alpha <= 0:
            return None
        cached = self._hint_cache
        if cached is None or cached[0] != (key, size):
            from scripts.localization import LocalizationService

            panel = render_hint(LocalizationService.get().translate(key))
            sx, sy = size[0] / game.BASE_W, size[1] / game.BASE_H
            if (sx, sy) != (1, 1):
                panel = pygame.transform.scale(panel, (round(panel.get_width() * sx), round(panel.get_height() * sy)))
            pos = ((size[0] - panel.get_width()) // 2, size[1] - panel.get_height() - round(HINT_BOTTOM * sy))
            cached = self._hint_cache = ((key, size), panel, pos)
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
