"""Unified SDL2 hardware GPU rendering backend for Desktop and Web.

Uses ``pygame._sdl2.video`` (Metal on macOS, Direct3D/OpenGL on Windows/Linux,
and WebGL/OpenGL ES 2 in pygbag WASM) to run blits, alpha blends, 4-direction
silhouette outlines, world color grading, additive glows, multiply lighting,
vignettes, and hardware upscaling on the GPU.

Exposes a lightweight ``GPUSurface`` facade over SDL2 render targets
(``Texture(..., target=True)``) and the window backbuffer (``target=None``)
so existing rendering code works transparently when handed a ``GPUSurface``,
while regular ``pygame.Surface`` callers (headless CI tests, one-shot
blur/screenshot captures, and software fallback when no GPU driver exists)
stay completely untouched.

A ``pygame.Surface`` drawn onto a ``GPUSurface`` is uploaded once, on its
first draw, and its texture is cached for as long as the surface lives (keyed
by the surface object, weakref-backed). Such a surface must not change after
it was first drawn: the cache never sees the change. Surfaces that are redrawn
in place are drawn with ``draw_streaming_rect(s)`` (uploaded on every call) or
``draw_ephemeral_scaled`` instead.

A render target can hold several pixels per game pixel (``density``, HD
graphics: ``scripts/hd.py``). Its size and everything drawn onto it stay in
game pixels: SDL scales the positions, and surfaces are uploaded as their
dense twins, cached apart from the textures of ordinary targets.
"""

from __future__ import annotations

from contextlib import contextmanager
import math
import os
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple
import weakref

import pygame

from scripts import hd
from scripts.logger import get_logger
from scripts.settings import settings

log = get_logger("gpu_renderer")

# SDL_BlendMode constants (matching SDL_blendmode.h)
BLEND_NONE = 0
BLEND_ALPHA = 1
BLEND_ADD = 2
BLEND_MOD = 4

# SDL_BlendFactor / SDL_BlendOperation constants for compose_custom_blend_mode
_FACTOR_ZERO = 1
_FACTOR_ONE = 2
_FACTOR_ONE_MINUS_SRC_ALPHA = 6
_FACTOR_DST_ALPHA = 9
_FACTOR_ONE_MINUS_DST_ALPHA = 10
_OP_ADD = 1
_OP_REV_SUBTRACT = 3
_OP_MINIMUM = 4

# Bounds for cached GPU textures uploaded from immutable pygame.Surfaces
_MAX_TEX_CACHE = 2048
_EVICT_BATCH = 256
_MAX_CIRCLE_CACHE = 128

_CTX: Optional["GPUContext"] = None

# Texture cache entry layout:
# [weakref, tex, sw, sh, has_trans, cur_blend, cur_alpha, cur_color, last_frame]
_TexEntry = List[Any]
_WHITE = (255, 255, 255)


# SDL reads this hint whenever it creates a texture
_FILTER_HINT = "SDL_RENDER_SCALE_QUALITY"


@contextmanager
def _filtered(smooth: bool) -> Iterator[None]:
    """Textures created inside are scaled smoothly (linear) if `smooth`, else nearest."""
    if not smooth:
        yield
        return
    before = os.environ.get(_FILTER_HINT)
    os.environ[_FILTER_HINT] = "linear"
    try:
        yield
    finally:
        if before is None:
            del os.environ[_FILTER_HINT]
        else:
            os.environ[_FILTER_HINT] = before


def _norm_color(color: Any, default_alpha: int = 255) -> Tuple[int, int, int, int]:
    if isinstance(color, str):
        c = pygame.Color(color)
        return (c.r, c.g, c.b, c.a)
    if isinstance(color, pygame.Color):
        return (color.r, color.g, color.b, color.a)
    if len(color) >= 4:
        return (int(color[0]), int(color[1]), int(color[2]), int(color[3]))
    return (int(color[0]), int(color[1]), int(color[2]), default_alpha)


def _rect_xy(dest: Any) -> Tuple[int, int]:
    if type(dest) is tuple:
        return (int(dest[0]), int(dest[1]))
    if isinstance(dest, pygame.Rect):
        return (dest.x, dest.y)
    return (int(dest[0]), int(dest[1]))


def _rect_tuple(rect: Any) -> Tuple[int, int, int, int]:
    if type(rect) is tuple:
        return (int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3]))
    if isinstance(rect, pygame.Rect):
        return (rect.x, rect.y, rect.w, rect.h)
    return (int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3]))


class GPUContext:
    """Owns the SDL2 GPU ``Window``, ``Renderer``, texture cache and targets."""

    def __init__(
        self,
        window: Any,
        renderer: Any,
        sdl2_video: Any,
        size: Tuple[int, int],
        *,
        vsync: bool = False,
        fullscreen: bool = False,
    ) -> None:
        self.window = window
        self.renderer = renderer
        self._sdl2v = sdl2_video
        self.base_size = (int(size[0]), int(size[1]))
        self.size = self.base_size
        self.vsync = bool(vsync)
        self.fullscreen = bool(fullscreen)
        self._current_target: Any = None
        self._frame_id: int = 0
        # id(Surface) -> [weakref, Texture, sw, sh, has_trans, cur_blend, cur_alpha, cur_color, last_frame,
        # texture pixels per game pixel]
        self._tex_cache: Dict[int, _TexEntry] = {}
        self._dense_tex_cache: Dict[int, _TexEntry] = {}  # the same, for dense targets (scripts/hd.py)
        # Reusable streaming textures keyed by (tag, width, height)
        self._streaming: Dict[Tuple[str, int, int], Any] = {}
        # Reusable render-target GPUSurfaces keyed by (tag, width, height, density, smooth)
        self._targets: Dict[Tuple[str, int, int, int, bool], "GPUSurface"] = {}
        # Cached 1x1 white texture for GPU multiply fills (grade / tint)
        w1 = pygame.Surface((1, 1))
        w1.fill(_WHITE)
        self._white_tex = sdl2_video.Texture.from_surface(renderer, w1)
        self._white_tex.blend_mode = BLEND_MOD
        # Cached small circle surfaces for Dust / combat_fx / hazard fallbacks
        self._circles: Dict[Tuple[Tuple[int, int, int, int], int, int], pygame.Surface] = {}
        # A render target cleared to transparent holds premultiplied colors
        # (color * alpha) once drawn on: blend_premultiplied composites it
        # ("over"), and _add_by_dst_alpha adds a color as pygame's BLEND_RGB_ADD
        # fill does to straight colors (on opaque pixels: a plain add). Both are
        # required: if the GPU rejects them, init() falls back to software.
        self.blend_premultiplied = renderer.compose_custom_blend_mode(
            (_FACTOR_ONE, _FACTOR_ONE_MINUS_SRC_ALPHA, _OP_ADD),
            (_FACTOR_ONE, _FACTOR_ONE_MINUS_SRC_ALPHA, _OP_ADD),
        )
        self._add_by_dst_alpha = renderer.compose_custom_blend_mode(
            (_FACTOR_DST_ALPHA, _FACTOR_ONE, _OP_ADD),
            (_FACTOR_ZERO, _FACTOR_ONE, _OP_ADD),
        )
        renderer.draw_blend_mode = self.blend_premultiplied
        renderer.draw_blend_mode = self._add_by_dst_alpha
        renderer.draw_blend_mode = BLEND_NONE
        # Optional: an opaque fill with it turns an alpha of a into 2a - 1, so what
        # is at most half opaque is gone (draw_outline_from)
        self._drop_faint: Optional[int] = None
        try:
            mode = renderer.compose_custom_blend_mode(
                (_FACTOR_ZERO, _FACTOR_ONE, _OP_ADD),
                (_FACTOR_ONE_MINUS_DST_ALPHA, _FACTOR_ONE, _OP_REV_SUBTRACT),
            )
            renderer.draw_blend_mode = mode
            self._drop_faint = mode
        except Exception:
            pass
        renderer.draw_blend_mode = BLEND_NONE
        # Optional SDL_BLENDOPERATION_MINIMUM mode for capped additive glow clusters
        # (OpenGL ES 2 / WebGL1 rejects MIN when bound to draw_blend_mode, so probe it now).
        self._min_blend_mode: Optional[int] = None
        try:
            mode = renderer.compose_custom_blend_mode(
                (_FACTOR_ONE, _FACTOR_ONE, _OP_MINIMUM),
                (_FACTOR_ONE, _FACTOR_ONE, _OP_MINIMUM),
            )
            renderer.draw_blend_mode = mode
            renderer.draw_blend_mode = BLEND_NONE
            self._min_blend_mode = mode
        except Exception:
            try:
                renderer.draw_blend_mode = BLEND_NONE
            except Exception:
                pass
            self._min_blend_mode = None
        # Fallback software buffer for states that draw directly with pygame.draw
        self._fallback_buf: Optional[pygame.Surface] = None
        self.screen = GPUSurface(self, self.size, target=None)
        # Keep SDL2 window sized to the canvas CSS size with a fixed logical_size
        # so SDL2 handles scaling and mouse-coordinate mapping natively in C
        # (prevents Emscripten + SDL 2.28.4 double-scaling on CSS-resized canvases).
        self._apply_logical_size()
        self.sync_canvas_size(force=True)

    def _apply_logical_size(self) -> None:
        try:
            self.renderer.logical_size = self.size
        except Exception:
            pass

    def set_fullscreen(self, enabled: bool) -> bool:
        """Toggle desktop fullscreen cleanly while preserving ``logical_size``."""
        want = bool(enabled)
        if want == self.fullscreen:
            return self.fullscreen
        try:
            if want:
                self.window.set_fullscreen(desktop=True)
            else:
                self.window.set_windowed()
                if tuple(self.window.size) != self.size:
                    self.window.size = self.size
            self._apply_logical_size()
            self.fullscreen = want
        except Exception as exc:
            log.warn("SDL2 GPU fullscreen switch failed", exc)
        return self.fullscreen

    @property
    def frame(self) -> int:
        """Frames presented so far."""
        return self._frame_id

    @property
    def native(self) -> bool:
        """The window shows the picture pixel by pixel (not so in fullscreen, or
        on a browser canvas of another size)."""
        return tuple(self.window.size) == self.size

    def sync_canvas_size(self, *, force: bool = False) -> bool:
        """Fit SDL window and canvas CSS to the browser viewport.

        On desktop, keeps canonical 16:9 ``base_size`` with cinematic bars. On
        smartphones, expands logical width to fill the full screen edge-to-edge
        while keeping ``renderer.logical_size`` aligned so SDL2 handles scaling
        and pointer mapping natively in C.
        """
        from scripts import web_runtime

        layout = web_runtime.canvas_layout(self.base_size, force=force)
        if layout is None:
            return False
        pixels, logical = layout
        if tuple(self.window.size) == pixels and self.size == logical:
            return False
        try:
            self.size = logical
            self.screen._size = logical
            if tuple(self.window.size) != pixels:
                self.window.size = pixels
            self._apply_logical_size()
        except Exception:
            return False
        return True

    def bind_target(self, target: Any, density: int = 1) -> None:
        if self._current_target is not target:
            self.renderer.target = target
            self._current_target = target
            if density != 1:  # (SDL puts every newly bound texture target at scale 1)
                self.renderer.scale = (density, density)

    def target_surface(
        self, tag: str, size: Tuple[int, int], density: int = 1, *, smooth: bool = False
    ) -> "GPUSurface":
        """Return a cached GPU render-target surface of ``size`` for ``tag``, with
        ``density`` pixels per unit of ``size``; drawn scaled, it is filtered if ``smooth``."""
        w, h = int(size[0]), int(size[1])
        key = (tag, w, h, density, smooth)
        hit = self._targets.get(key)
        if hit is not None:
            return hit
        # Drop stale sizes for the same tag so camera zoom switches don't leak VRAM
        for old_key in [k for k in self._targets if k[0] == tag]:
            old_rt = self._targets.pop(old_key, None)
            if old_rt is not None and self._current_target is old_rt._target:
                self.bind_target(None)
        with _filtered(smooth):
            tex = self._sdl2v.Texture(self.renderer, (w * density, h * density), target=True)
        tex.blend_mode = BLEND_ALPHA
        surf = GPUSurface(self, (w, h), target=tex, density=density)
        self._targets[key] = surf
        return surf

    def picture_surface(self, tag: str) -> "GPUSurface":
        """A target for a picture of the whole window, as sharp as the window shows it."""
        density = hd.DENSITY if settings.hd_graphics and not self.native else 1
        return self.target_surface(tag, self.size, density, smooth=True)

    def streaming_texture(self, tag: str, size: Tuple[int, int], *, blend_mode: int = BLEND_ALPHA) -> Any:
        """Return a cached streaming ``Texture`` of ``size`` for ``tag``."""
        w, h = int(size[0]), int(size[1])
        key = (tag, w, h)
        tex = self._streaming.get(key)
        if tex is None:
            for old_key in [k for k in self._streaming if k[0] == tag]:
                self._streaming.pop(old_key, None)
            tex = self._sdl2v.Texture(self.renderer, (w, h), streaming=True)
            self._streaming[key] = tex
        tex.blend_mode = blend_mode
        return tex

    def _tex_entry(self, surf: pygame.Surface, dense: bool = False, light: bool = False) -> _TexEntry:
        """Return cached texture metadata list for ``surf`` (weakref-backed, LRU).

        For a ``dense`` target it is the texture of the surface's twin, or for
        ``light`` (drawn with a blend flag) the surface itself, filtered.
        """
        sid = id(surf)
        cache = self._dense_tex_cache if dense else self._tex_cache
        entry = cache.get(sid)
        if entry is not None:
            if entry[0]() is surf:
                entry[8] = self._frame_id
                return entry
            cache.pop(sid, None)

        has_trans = bool(surf.get_flags() & pygame.SRCALPHA) or (surf.get_colorkey() is not None)
        pixels, density = surf, 1
        if isinstance(surf, hd.DenseSurface) or (dense and not light):
            pixels, density = hd.texture_source(surf)
        with _filtered(dense and light):
            tex = self._sdl2v.Texture.from_surface(self.renderer, pixels)
        init_blend = BLEND_ALPHA if has_trans else BLEND_NONE
        tex.blend_mode = init_blend
        src_alpha = surf.get_alpha()
        init_alpha = 255 if src_alpha is None else int(src_alpha)
        if init_alpha != 255:
            tex.alpha = init_alpha
        sw, sh = surf.get_size()
        if isinstance(surf, hd.DenseSurface):
            sw, sh = sw // density, sh // density

        def _evict(dead_ref: Any, key: int = sid) -> None:
            cur = cache.get(key)
            if cur is not None and cur[0] is dead_ref:
                cache.pop(key, None)

        ref = weakref.ref(surf, _evict)
        if len(cache) >= _MAX_TEX_CACHE:
            oldest = sorted(cache.items(), key=lambda kv: kv[1][8])[:_EVICT_BATCH]
            for old_key, _ in oldest:
                cache.pop(old_key, None)
        entry = [ref, tex, sw, sh, has_trans, init_blend, init_alpha, _WHITE, self._frame_id, density]
        cache[sid] = entry
        return entry

    def uploaded(self, surf: pygame.Surface) -> "GPUSurface":
        """``surf`` (for dense targets) on the GPU alone, to draw from: its pixels
        need no longer be kept in main memory."""
        entry = self._tex_entry(surf, dense=True)
        return GPUSurface(self, (entry[2], entry[3]), target=entry[1], density=entry[9], straight=True)

    def circle_surface(self, color: Tuple[int, int, int, int], radius: int, width: int = 0) -> pygame.Surface:
        """Cached small circle sprite so GPU callers never allocate per frame."""
        r = max(1, int(radius))
        w = max(0, int(width))
        key = (color, r, w)
        surf = self._circles.get(key)
        if surf is None:
            if len(self._circles) >= _MAX_CIRCLE_CACHE:
                self._circles.pop(next(iter(self._circles)))
            d = r * 2 + 1
            surf = pygame.Surface((d, d), pygame.SRCALPHA)
            pygame.draw.circle(surf, color, (r, r), r, w)
            self._circles[key] = surf
        return surf

    def fallback_surface(self) -> pygame.Surface:
        """Software 1280x720 scratch surface for states without native GPU render."""
        if self._fallback_buf is None or self._fallback_buf.get_size() != self.size:
            self._fallback_buf = pygame.Surface(self.size, 0, 32)
        return self._fallback_buf

    def present_fallback(self, surf: pygame.Surface) -> None:
        """Upload a software-rendered full-screen surface onto the GPU backbuffer."""
        w, h = surf.get_size()
        tex = self.streaming_texture("fallback_screen", (w, h), blend_mode=BLEND_NONE)
        tex.update(surf)
        self.bind_target(None)
        tex.draw(dstrect=(0, 0, self.size[0], self.size[1]))

    def present(self) -> None:
        """Present the current GPU backbuffer to the window/canvas."""
        self.bind_target(None)
        self.renderer.present()
        if self.fullscreen:
            # Fullscreen letterboxes the logical size on displays that are not
            # 16:9; the swapchain does not keep those bars, so clear them to
            # black for the next frame (as pygame.SCALED did).
            self.renderer.draw_color = (0, 0, 0, 255)
            self.renderer.clear()
        self._frame_id += 1
        self.sync_canvas_size()

    def release(self, tags: Iterable[str]) -> None:
        """Give back the render targets of ``tags``."""
        self.bind_target(None)
        for key in [k for k in self._targets if k[0] in tags]:
            del self._targets[key]

    def trim(self, since: int) -> None:
        """Release the textures that were not drawn since frame ``since`` (``frame``)."""
        for cache in (self._tex_cache, self._dense_tex_cache):
            for key in [k for k, entry in cache.items() if entry[8] < since]:
                del cache[key]

    def clear_caches(self) -> None:
        self._tex_cache.clear()
        self._dense_tex_cache.clear()
        self._streaming.clear()
        self._targets.clear()
        self._circles.clear()
        self._fallback_buf = None
        self._current_target = None

    def close(self) -> None:
        """Release GPU resources in strict SDL2 order: textures -> renderer -> window."""
        self.clear_caches()
        self._white_tex = None
        self.renderer = None
        win = self.window
        self.window = None
        if win is not None and pygame.display.get_init():
            try:
                win.destroy()
            except Exception:
                pass


class GPUSurface:
    """``pygame.Surface``-like wrapper backed by an SDL2 GPU render target or backbuffer."""

    __slots__ = ("ctx", "_size", "_target", "density", "straight")

    def __init__(
        self, ctx: GPUContext, size: Tuple[int, int], target: Any = None, density: int = 1, straight: bool = False
    ) -> None:
        self.ctx = ctx
        self._size = (int(size[0]), int(size[1]))
        self._target = target
        self.density = density  # texture pixels per pixel of ``size``, each way
        # An uploaded picture; the colors on a target are multiplied by their alpha
        self.straight = straight

    # Surface-compatible geometry / metadata -----------------------------
    def get_size(self) -> Tuple[int, int]:
        return self._size

    def get_width(self) -> int:
        return self._size[0]

    def get_height(self) -> int:
        return self._size[1]

    def get_rect(self, **kwargs: Any) -> pygame.Rect:
        return pygame.Rect(0, 0, self._size[0], self._size[1], **kwargs)

    def get_bitsize(self) -> int:
        return 32

    def get_masks(self) -> Tuple[int, int, int, int]:
        return (0xFF, 0xFF00, 0xFF0000, 0xFF000000 if self._target is not None else 0)

    def get_flags(self) -> int:
        if self._target is not None:
            return pygame.SRCALPHA
        return pygame.FULLSCREEN if self.ctx.fullscreen else 0

    def _over(self) -> int:
        """The blend mode that puts this surface over another. Plain alpha would
        multiply a target's colors by their alpha twice, which darkens them."""
        return BLEND_ALPHA if self.straight else self.ctx.blend_premultiplied

    # Drawing primitives -------------------------------------------------
    def fill(self, color: Any, rect: Any = None, special_flags: int = 0) -> pygame.Rect:
        """Match ``pygame.Surface.fill`` semantics for flags 0 (overwrite),
        BLEND_RGB_MULT, BLEND_RGB_ADD and, where the GPU supports it, BLEND_RGB_MIN.
        Any other flag raises ValueError instead of overwriting."""
        ctx = self.ctx
        supported = special_flags in (0, pygame.BLEND_RGB_MULT, pygame.BLEND_RGB_ADD) or (
            special_flags == pygame.BLEND_RGB_MIN and ctx._min_blend_mode is not None
        )
        if not supported:
            raise ValueError(f"GPUSurface.fill does not support special_flags={special_flags}")
        ren = ctx.renderer
        ctx.bind_target(self._target, self.density)
        rgba = _norm_color(color)
        w, h = self._size

        if rect is None:
            rx, ry, rw, rh = 0, 0, w, h
        else:
            rx, ry, rw, rh = _rect_tuple(rect)
            if rw <= 0 or rh <= 0:
                return pygame.Rect(rx, ry, 0, 0)

        if special_flags in (pygame.BLEND_RGB_MULT, pygame.BLEND_MULT):
            tex = ctx._white_tex
            tex.blend_mode = BLEND_MOD
            tex.color = rgba[:3]
            tex.alpha = 255
            tex.draw(dstrect=(rx, ry, rw, rh))
            tex.color = (255, 255, 255)
            return pygame.Rect(rx, ry, rw, rh)

        if special_flags in (pygame.BLEND_RGB_ADD, pygame.BLEND_ADD):
            ren.draw_blend_mode = ctx._add_by_dst_alpha
            ren.draw_color = (rgba[0], rgba[1], rgba[2], 255)
            ren.fill_rect((rx, ry, rw, rh))
            ren.draw_blend_mode = BLEND_NONE
            return pygame.Rect(rx, ry, rw, rh)

        if special_flags == pygame.BLEND_RGB_MIN:
            ren.draw_blend_mode = ctx._min_blend_mode
            ren.draw_color = (rgba[0], rgba[1], rgba[2], 255)
            ren.fill_rect((rx, ry, rw, rh))
            ren.draw_blend_mode = BLEND_NONE
            return pygame.Rect(rx, ry, rw, rh)

        ren.draw_blend_mode = BLEND_NONE
        ren.draw_color = rgba
        if rect is None:
            ren.clear()
        else:
            ren.fill_rect((rx, ry, rw, rh))
        return pygame.Rect(rx, ry, rw, rh)

    def fill_blend(self, color: Any, rect: Any = None) -> pygame.Rect:
        """Alpha-blended solid fill (fast GPU replacement for translucent scrim/veil blits)."""
        ctx = self.ctx
        ren = ctx.renderer
        ctx.bind_target(self._target, self.density)
        rgba = _norm_color(color)
        if rect is None:
            rx, ry, rw, rh = 0, 0, self._size[0], self._size[1]
        else:
            rx, ry, rw, rh = _rect_tuple(rect)
            if rw <= 0 or rh <= 0:
                return pygame.Rect(rx, ry, 0, 0)
        ren.draw_blend_mode = BLEND_ALPHA
        ren.draw_color = rgba
        ren.fill_rect((rx, ry, rw, rh))
        ren.draw_blend_mode = BLEND_NONE
        return pygame.Rect(rx, ry, rw, rh)

    def _draw_texture(
        self,
        tex: Any,
        sw: int,
        sh: int,
        dx: int,
        dy: int,
        area: Any,
        blend_mode: int,
        alpha: int,
        color: Tuple[int, int, int] = (255, 255, 255),
        density: int = 1,
    ) -> pygame.Rect:
        if area is not None:
            ax, ay, aw, ah = _rect_tuple(area)
            if ax < 0:
                dx -= ax
                aw += ax
                ax = 0
            if ay < 0:
                dy -= ay
                ah += ay
                ay = 0
            if ax + aw > sw:
                aw = sw - ax
            if ay + ah > sh:
                ah = sh - ay
            if aw <= 0 or ah <= 0:
                return pygame.Rect(dx, dy, 0, 0)
            srcrect: Optional[Tuple[int, int, int, int]] = (ax * density, ay * density, aw * density, ah * density)
            rw, rh = aw, ah
        else:
            srcrect = None
            rw, rh = sw, sh
        tex.blend_mode = blend_mode
        tex.alpha = alpha
        tex.color = color
        tex.draw(srcrect=srcrect, dstrect=(dx, dy, rw, rh))
        return pygame.Rect(dx, dy, rw, rh)

    def blit(self, source: Any, dest: Any, area: Any = None, special_flags: int = 0) -> pygame.Rect:
        """GPU-accelerated equivalent of ``pygame.Surface.blit``."""
        ctx = self.ctx
        ctx.bind_target(self._target, self.density)
        dx, dy = _rect_xy(dest)

        if isinstance(source, GPUSurface):
            tex = source._target
            if tex is None:
                return pygame.Rect(dx, dy, 0, 0)
            sw, sh = source._size
            if special_flags in (pygame.BLEND_RGB_ADD, pygame.BLEND_ADD):
                mode = BLEND_ADD
            elif special_flags in (pygame.BLEND_RGB_MULT, pygame.BLEND_MULT):
                mode = BLEND_MOD
            else:
                mode = source._over()
            return self._draw_texture(tex, sw, sh, dx, dy, area, mode, 255, density=source.density)

        if source.get_width() <= 0 or source.get_height() <= 0:
            return pygame.Rect(dx, dy, 0, 0)

        entry = ctx._tex_entry(source, self.density != 1, special_flags != 0)
        tex, sw, sh, has_trans = entry[1], entry[2], entry[3], entry[4]
        src_alpha = source.get_alpha()
        alpha = 255 if src_alpha is None else int(src_alpha)
        if special_flags == 0:
            mode = BLEND_ALPHA if (has_trans or alpha < 255) else BLEND_NONE
        elif special_flags in (pygame.BLEND_RGB_ADD, pygame.BLEND_ADD):
            mode = BLEND_ADD
        elif special_flags in (pygame.BLEND_RGB_MULT, pygame.BLEND_MULT):
            mode = BLEND_MOD
        else:
            mode = BLEND_ALPHA if (has_trans or alpha < 255) else BLEND_NONE

        if entry[5] != mode:
            tex.blend_mode = mode
            entry[5] = mode
        if entry[6] != alpha:
            tex.alpha = alpha
            entry[6] = alpha
        if entry[7] != _WHITE:
            tex.color = _WHITE
            entry[7] = _WHITE

        if area is not None:
            ax, ay, aw, ah = _rect_tuple(area)
            if ax < 0:
                dx -= ax
                aw += ax
                ax = 0
            if ay < 0:
                dy -= ay
                ah += ay
                ay = 0
            if ax + aw > sw:
                aw = sw - ax
            if ay + ah > sh:
                ah = sh - ay
            if aw <= 0 or ah <= 0:
                return pygame.Rect(dx, dy, 0, 0)
            k = entry[9]
            tex.draw(srcrect=(ax * k, ay * k, aw * k, ah * k), dstrect=(dx, dy, aw, ah))
            return pygame.Rect(dx, dy, aw, ah)
        tex.draw(dstrect=(dx, dy, sw, sh))
        return pygame.Rect(dx, dy, sw, sh)

    def fblits(self, blit_sequence: Iterable[Tuple[Any, Any]], special_flags: int = 0) -> None:
        """Batch GPU blits onto this target (binds target once)."""
        ctx = self.ctx
        ctx.bind_target(self._target, self.density)
        is_add = special_flags in (pygame.BLEND_RGB_ADD, pygame.BLEND_ADD)
        is_mult = special_flags in (pygame.BLEND_RGB_MULT, pygame.BLEND_MULT)
        tex_entry = ctx._tex_entry
        dense = self.density != 1
        light = special_flags != 0
        for src, dest in blit_sequence:
            if type(dest) is tuple:
                dx, dy = int(dest[0]), int(dest[1])
            else:
                dx, dy = _rect_xy(dest)
            if isinstance(src, GPUSurface):
                tex = src._target
                if tex is None:
                    continue
                sw, sh = src._size
                mode = BLEND_ADD if is_add else (BLEND_MOD if is_mult else src._over())
                tex.blend_mode = mode
                tex.alpha = 255
                tex.color = _WHITE
                tex.draw(dstrect=(dx, dy, sw, sh))
                continue
            if src.get_width() <= 0 or src.get_height() <= 0:
                continue
            entry = tex_entry(src, dense, light)
            tex, sw, sh, has_trans = entry[1], entry[2], entry[3], entry[4]
            src_alpha = src.get_alpha()
            alpha = 255 if src_alpha is None else int(src_alpha)
            if is_add:
                mode = BLEND_ADD
            elif is_mult:
                mode = BLEND_MOD
            elif has_trans or alpha < 255:
                mode = BLEND_ALPHA
            else:
                mode = BLEND_NONE
            if entry[5] != mode:
                tex.blend_mode = mode
                entry[5] = mode
            if entry[6] != alpha:
                tex.alpha = alpha
                entry[6] = alpha
            if entry[7] != _WHITE:
                tex.color = _WHITE
                entry[7] = _WHITE
            tex.draw(dstrect=(dx, dy, sw, sh))

    def draw_scaled(
        self,
        source: Any,
        dstrect: Tuple[int, int, int, int],
        srcrect: Optional[Tuple[int, int, int, int]] = None,
        *,
        blend_mode: int = BLEND_NONE,
        alpha: int = 255,
        twin: bool = False,
    ) -> None:
        """Hardware-scaled draw from a ``GPUSurface`` or ``pygame.Surface`` (with
        ``twin`` from its HD twin, as dense targets always do)."""
        ctx = self.ctx
        ctx.bind_target(self._target, self.density)
        if isinstance(source, GPUSurface):
            tex = source._target
            if tex is None:
                return
            tex.blend_mode = blend_mode
            tex.alpha = alpha
            tex.color = _WHITE
            k = source.density
        else:
            if source.get_width() <= 0 or source.get_height() <= 0:
                return
            entry = ctx._tex_entry(source, twin or self.density != 1)
            tex, k = entry[1], entry[9]
            if entry[5] != blend_mode:
                tex.blend_mode = blend_mode
                entry[5] = blend_mode
            if entry[6] != alpha:
                tex.alpha = alpha
                entry[6] = alpha
            if entry[7] != _WHITE:
                tex.color = _WHITE
                entry[7] = _WHITE
        if srcrect is not None and k != 1:
            srcrect = (srcrect[0] * k, srcrect[1] * k, srcrect[2] * k, srcrect[3] * k)
        tex.draw(srcrect=srcrect, dstrect=dstrect)

    def draw_even(
        self,
        source: "GPUSurface",
        dstrect: Tuple[int, int, int, int],
        srcrect: Optional[Tuple[int, int, int, int]] = None,
        *,
        blend_mode: int = BLEND_NONE,
    ) -> None:
        """``draw_scaled`` for a picture of pixel art. A dense one whose pixels do
        not fit whole window pixels is enlarged by a whole number first and then
        filtered down, which keeps them even and sharp."""
        ctx, k = self.ctx, source.density
        size = source._size
        src = srcrect or (0, 0, *size)
        scale = max(dstrect[2] / src[2], dstrect[3] / src[3])
        if self._target is None:
            scale *= max(1.0, ctx.window.size[0] / ctx.size[0])
        if k != 1 and scale != k:
            large = ctx.target_surface("enlarged", size, k * math.ceil(scale / k), smooth=True)
            large.draw_scaled(source, (0, 0, *size))
            source = large
        self.draw_scaled(source, dstrect, srcrect=srcrect, blend_mode=blend_mode)

    def draw_streaming_rect(
        self,
        tag: str,
        surf: pygame.Surface,
        srcrect: pygame.Rect,
        dstrect: Tuple[int, int, int, int],
        *,
        blend_mode: int = BLEND_ALPHA,
        alpha: int = 255,
    ) -> None:
        """Upload ``surf.subsurface(srcrect)`` into a cached streaming texture and draw scaled."""
        self.draw_streaming_rects(tag, surf, ((srcrect, dstrect),), blend_mode=blend_mode, alpha=alpha)

    def draw_streaming_rects(
        self,
        tag: str,
        surf: pygame.Surface,
        items: Sequence[Tuple[pygame.Rect, Tuple[int, int, int, int]]],
        *,
        blend_mode: int = BLEND_ALPHA,
        alpha: int = 255,
        color: Tuple[int, int, int] = _WHITE,
        upload: bool = True,
    ) -> None:
        """Upload the tight union of ``items`` in one streaming update, then draw all rects.

        ``pygame._sdl2.video.Texture.update(sub, area=...)`` writes ``sub`` at
        ``(0, 0)`` rather than ``(area.x, area.y)`` on pygame-ce 2.5.x.
        Uploading the single tight bounding union to ``(0, 0, union.w, union.h)``
        in one ``tex.update()`` call and sampling each rect relative to
        ``union.topleft`` works identically across all pygame-ce / SDL2 versions,
        avoids mid-pass write-after-read stalls on Safari's ANGLE/Metal WebGL
        backend, and keeps the streaming texture fixed at ``surf.get_size()``.
        ``color`` is multiplied into the picture; without ``upload`` the pixels of
        the last call for ``tag`` are drawn again (same ``surf`` size and ``items``).
        """
        if not items or surf.get_width() <= 0 or surf.get_height() <= 0:
            return
        bounds = surf.get_rect()
        valid: List[Tuple[pygame.Rect, Tuple[int, int, int, int]]] = []
        for sr, dr in items:
            clipped = sr.clip(bounds)
            if clipped.w > 0 and clipped.h > 0 and dr[2] > 0 and dr[3] > 0:
                valid.append((clipped, dr))
        if not valid:
            return
        union = valid[0][0].unionall([sr for sr, _ in valid[1:]])
        ctx = self.ctx
        tex = ctx.streaming_texture(tag, surf.get_size(), blend_mode=blend_mode)
        if upload:
            tex.update(surf.subsurface(union), area=pygame.Rect(0, 0, union.w, union.h))
        ctx.bind_target(self._target, self.density)
        tex.alpha = alpha
        tex.color = color
        ux, uy = union.x, union.y
        for sr, dr in valid:
            tex.draw(srcrect=(sr.x - ux, sr.y - uy, sr.w, sr.h), dstrect=dr)

    def draw_ephemeral_scaled(
        self,
        surf: pygame.Surface,
        dstrect: Tuple[int, int, int, int],
        *,
        blend_mode: int = BLEND_ALPHA,
        alpha: int = 255,
    ) -> None:
        """Upload a transient/mutated surface (e.g. colorkey iris mask) and draw scaled."""
        if surf.get_width() <= 0 or surf.get_height() <= 0:
            return
        ctx = self.ctx
        tex = ctx._sdl2v.Texture.from_surface(ctx.renderer, surf)
        tex.blend_mode = blend_mode
        tex.alpha = alpha
        tex.color = (255, 255, 255)
        ctx.bind_target(self._target, self.density)
        tex.draw(dstrect=dstrect)

    def draw_outline_from(self, src: "GPUSurface", alpha: int = 180) -> None:
        """Draw the 1 px 4-direction silhouette outline of ``src`` onto this target on the GPU.

        Draws ``src`` in solid black onto a transparent render target at the
        four cardinal offsets (union without double-blending), then blends that
        mask once onto ``self`` at ``alpha``. As in software (scripts/ui.py), what
        is at most half opaque, such as a beam of light, has no outline.
        """
        src_tex = src._target
        if src_tex is None:
            return
        ctx = self.ctx
        sw, sh = src._size
        if ctx._drop_faint is not None:
            solid = ctx.target_surface("world_solid", (sw, sh), src.density)
            solid.draw_scaled(src, (0, 0, sw, sh))
            ctx.renderer.draw_blend_mode = ctx._drop_faint
            ctx.renderer.draw_color = (0, 0, 0, 255)
            ctx.renderer.fill_rect((0, 0, sw, sh))
            src_tex = solid._target
        out_rt = ctx.target_surface("world_outline", (sw, sh), src.density)
        ctx.bind_target(out_rt._target, out_rt.density)
        ren = ctx.renderer
        ren.draw_blend_mode = BLEND_NONE
        ren.draw_color = (0, 0, 0, 0)
        ren.clear()

        src_tex.blend_mode = BLEND_ALPHA
        src_tex.color = (0, 0, 0)
        src_tex.alpha = 255
        src_tex.draw(dstrect=(-1, 0, sw, sh))
        src_tex.draw(dstrect=(1, 0, sw, sh))
        src_tex.draw(dstrect=(0, -1, sw, sh))
        src_tex.draw(dstrect=(0, 1, sw, sh))
        src_tex.color = (255, 255, 255)

        ctx.bind_target(self._target, self.density)
        out_tex = out_rt._target
        out_tex.blend_mode = BLEND_ALPHA
        out_tex.color = (255, 255, 255)
        out_tex.alpha = alpha
        out_tex.draw(dstrect=(0, 0, sw, sh))

    def set_at(self, pos: Sequence[int], color: Any) -> None:
        """Draw a single pixel onto this GPU target (e.g. falling leaves)."""
        ctx = self.ctx
        ren = ctx.renderer
        ctx.bind_target(self._target, self.density)
        rgba = _norm_color(color)
        ren.draw_blend_mode = BLEND_ALPHA if rgba[3] < 255 else BLEND_NONE
        ren.draw_color = rgba
        ren.draw_point((int(pos[0]), int(pos[1])))
        ren.draw_blend_mode = BLEND_NONE

    def to_surface(self, surface: Optional[pygame.Surface] = None, area: Any = None) -> pygame.Surface:
        """Read back this target's pixels, or its ``area`` (in them), into ``surface`` or a new one."""
        ren = self.ctx.renderer
        self.ctx.bind_target(self._target, self.density)
        if self.density == 1:
            return ren.to_surface(surface, area)
        ren.scale = (1, 1)  # (SDL reads as many pixels as the scaled viewport has units)
        try:
            return ren.to_surface(surface, area)
        finally:
            ren.scale = (self.density, self.density)


# ---------------------------------------------------------------------------
# GPU-aware drawing helpers (fall through to pygame.draw on CPU Surfaces)
# ---------------------------------------------------------------------------


def is_gpu_surface(surf: Any) -> bool:
    return isinstance(surf, GPUSurface)


def small_copy(picture: Any, size: Tuple[int, int]) -> pygame.Surface:
    """``picture`` shrunk smoothly to ``size``, in main memory (to blur it). On the
    GPU it must be a ``smooth`` target."""
    if not isinstance(picture, GPUSurface):
        return pygame.transform.smoothscale(picture, size)
    ctx, k = picture.ctx, picture.density
    w, h = picture.get_width() * k, picture.get_height() * k
    tags: List[str] = []
    while not tags or (w, h) != size:
        # Halving averages every pixel; a larger step would skip some
        w, h = max(size[0], w // 2), max(size[1], h // 2)
        tags.append(f"small_{w}x{h}")
        smaller = ctx.target_surface(tags[-1], (w, h), smooth=True)
        smaller.draw_scaled(picture, (0, 0, w, h))
        picture = smaller
    copy = picture.to_surface()
    ctx.release(tags)
    return copy


def draw_rect(
    surf: Any,
    color: Any,
    rect: Any,
    width: int = 0,
    border_radius: int = 0,
) -> pygame.Rect:
    if not isinstance(surf, GPUSurface):
        return pygame.draw.rect(surf, color, rect, width=width, border_radius=border_radius)
    rx, ry, rw, rh = _rect_tuple(rect)
    if rw <= 0 or rh <= 0:
        return pygame.Rect(rx, ry, 0, 0)
    ctx = surf.ctx
    ren = ctx.renderer
    ctx.bind_target(surf._target, surf.density)
    rgba = _norm_color(color)
    ren.draw_blend_mode = BLEND_ALPHA if rgba[3] < 255 else BLEND_NONE
    ren.draw_color = rgba
    if width <= 0:
        ren.fill_rect((rx, ry, rw, rh))
    elif width == 1:
        ren.draw_rect((rx, ry, rw, rh))
    else:
        for i in range(min(width, rw // 2, rh // 2)):
            ren.draw_rect((rx + i, ry + i, rw - 2 * i, rh - 2 * i))
    ren.draw_blend_mode = BLEND_NONE
    return pygame.Rect(rx, ry, rw, rh)


def blit_picture(surf: Any, picture: Any, alpha: int = 255) -> None:
    """``picture`` over all of ``surf``."""
    if isinstance(surf, GPUSurface):
        mode = BLEND_NONE if alpha == 255 else BLEND_ALPHA
        surf.draw_scaled(picture, (0, 0, *surf.get_size()), blend_mode=mode, alpha=alpha)
        return
    picture.set_alpha(None if alpha == 255 else alpha)  # (an alpha of 255 would still be blended, at 15 times the cost)
    if picture.get_size() == surf.get_size():
        surf.blit(picture, (0, 0))
    else:
        surf.blit(pygame.transform.scale(picture, surf.get_size()), (0, 0))


def fill_blend(surf: Any, color: Tuple[int, int, int, int]) -> None:
    """A translucent veil of one colour over all of ``surf``."""
    if isinstance(surf, GPUSurface):
        surf.fill_blend(color)
        return
    veil = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
    veil.fill(color)
    surf.blit(veil, (0, 0))


def draw_line(
    surf: Any,
    color: Any,
    start_pos: Sequence[float],
    end_pos: Sequence[float],
    width: int = 1,
) -> pygame.Rect:
    if not isinstance(surf, GPUSurface):
        return pygame.draw.line(surf, color, start_pos, end_pos, width)
    x0, y0 = float(start_pos[0]), float(start_pos[1])
    x1, y1 = float(end_pos[0]), float(end_pos[1])
    ctx = surf.ctx
    ren = ctx.renderer
    ctx.bind_target(surf._target, surf.density)
    rgba = _norm_color(color)
    ren.draw_blend_mode = BLEND_ALPHA if rgba[3] < 255 else BLEND_NONE
    ren.draw_color = rgba
    if width <= 1:
        ren.draw_line((round(x0), round(y0)), (round(x1), round(y1)))
    else:
        dx, dy = x1 - x0, y1 - y0
        length = math.hypot(dx, dy)
        if length < 1e-6:
            half = width // 2
            ren.fill_rect((round(x0) - half, round(y0) - half, width, width))
        else:
            nx = -dy / length * (width * 0.5)
            ny = dx / length * (width * 0.5)
            ren.fill_quad(
                (x0 + nx, y0 + ny),
                (x1 + nx, y1 + ny),
                (x1 - nx, y1 - ny),
                (x0 - nx, y0 - ny),
            )
    ren.draw_blend_mode = BLEND_NONE
    lo_x, hi_x = int(min(x0, x1)), int(max(x0, x1))
    lo_y, hi_y = int(min(y0, y1)), int(max(y0, y1))
    return pygame.Rect(lo_x, lo_y, max(1, hi_x - lo_x), max(1, hi_y - lo_y))


def draw_circle(
    surf: Any,
    color: Any,
    center: Sequence[float],
    radius: float,
    width: int = 0,
) -> pygame.Rect:
    if not isinstance(surf, GPUSurface):
        return pygame.draw.circle(surf, color, center, radius, width)
    cx, cy = int(round(center[0])), int(round(center[1]))
    r = int(round(radius))
    if r <= 0:
        return pygame.Rect(cx, cy, 0, 0)
    rgba = _norm_color(color)
    csurf = surf.ctx.circle_surface(rgba, r, width)
    return surf.blit(csurf, (cx - r, cy - r))


def draw_polygon(surf: Any, color: Any, points: Sequence[Sequence[float]]) -> pygame.Rect:
    if not isinstance(surf, GPUSurface):
        return pygame.draw.polygon(surf, color, points)
    n = len(points)
    if n < 3:
        return pygame.Rect(0, 0, 0, 0)
    ctx = surf.ctx
    ren = ctx.renderer
    ctx.bind_target(surf._target, surf.density)
    rgba = _norm_color(color)
    ren.draw_blend_mode = BLEND_ALPHA if rgba[3] < 255 else BLEND_NONE
    ren.draw_color = rgba
    pts = [(float(p[0]), float(p[1])) for p in points]
    if n == 4:
        ren.fill_quad(pts[0], pts[1], pts[2], pts[3])
    elif n == 3:
        ren.fill_triangle(pts[0], pts[1], pts[2])
    else:
        p0 = pts[0]
        for i in range(1, n - 1):
            ren.fill_triangle(p0, pts[i], pts[i + 1])
    ren.draw_blend_mode = BLEND_NONE
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    lo_x, hi_x = int(min(xs)), int(max(xs))
    lo_y, hi_y = int(min(ys)), int(max(ys))
    return pygame.Rect(lo_x, lo_y, max(1, hi_x - lo_x), max(1, hi_y - lo_y))


# ---------------------------------------------------------------------------
# Module-level singleton lifecycle
# ---------------------------------------------------------------------------


def init(
    size: Tuple[int, int] = (1280, 720),
    title: str = "Ninja Game",
    *,
    fullscreen: bool = False,
    vsync: bool = True,
) -> Optional[GPUSurface]:
    """Create (or update) the SDL2 GPU ``Window`` and ``Renderer``; return root ``GPUSurface`` or None."""
    global _CTX
    if os.environ.get("NINJA_GPU", "").strip().lower() in ("0", "false", "no", "off"):
        return None
    from scripts import web_runtime

    on_web = web_runtime.is_web()
    if _CTX is not None:
        if not on_web:
            _CTX.set_fullscreen(fullscreen)
        return _CTX.screen
    window = None
    try:
        import pygame._sdl2.video as sdl2v

        window = sdl2v.Window(title, size=size)
        vsync_active = False
        renderer = None
        if vsync and not on_web:
            try:
                renderer = sdl2v.Renderer(window, index=-1, accelerated=1, vsync=True)
                vsync_active = True
            except Exception as exc:
                log.warn("Accelerated SDL2 renderer with VSync failed; retrying without VSync", exc)
        if renderer is None:
            renderer = sdl2v.Renderer(window, index=-1, accelerated=1, vsync=False)
        _CTX = GPUContext(window, renderer, sdl2v, size, vsync=vsync_active)
        if fullscreen and not on_web:
            _CTX.set_fullscreen(True)
        pygame.register_quit(shutdown)
        return _CTX.screen
    except Exception as exc:
        if window is not None:
            try:
                window.destroy()
            except Exception:
                pass
        log.warn("SDL2 GPU renderer unavailable; falling back to software display", exc)
        _CTX = None
        return None


def active() -> bool:
    return _CTX is not None


def context() -> Optional[GPUContext]:
    return _CTX


def screen_surface() -> Optional[GPUSurface]:
    return _CTX.screen if _CTX is not None else None


def vsync_enabled() -> bool:
    return bool(_CTX is not None and _CTX.vsync)


def set_fullscreen(enabled: bool) -> bool:
    if _CTX is None:
        return False
    return _CTX.set_fullscreen(enabled)


def present() -> None:
    if _CTX is not None:
        _CTX.present()


def shutdown() -> None:
    global _CTX
    if _CTX is not None:
        ctx = _CTX
        _CTX = None
        ctx.close()


__all__ = [
    "BLEND_ADD",
    "BLEND_ALPHA",
    "BLEND_MOD",
    "BLEND_NONE",
    "GPUContext",
    "GPUSurface",
    "active",
    "context",
    "draw_circle",
    "draw_line",
    "draw_polygon",
    "draw_rect",
    "init",
    "is_gpu_surface",
    "present",
    "screen_surface",
    "set_fullscreen",
    "shutdown",
    "vsync_enabled",
]
