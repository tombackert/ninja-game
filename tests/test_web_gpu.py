"""Unit tests for the SDL2 WebGL (web_gpu) hardware rendering backend."""

from __future__ import annotations

import gc
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame
import pytest

from scripts import menu_demo, web_gpu, web_runtime
from scripts.asset_manager import AssetManager
from scripts.atmosphere import ADD_CAP, Atmosphere
from scripts.lighting import radial_glow
from scripts.states.base import State, StateManager


class _FakeTexture:
    """Minimal SDL2 Texture double tracking draw, update, and state calls."""

    def __init__(
        self,
        renderer: "_FakeRenderer",
        size: tuple[int, int],
        *,
        target: bool = False,
        streaming: bool = False,
    ) -> None:
        self.renderer = renderer
        self.size = (int(size[0]), int(size[1]))
        self.target = target
        self.streaming = streaming
        self._blend_mode = web_gpu.BLEND_NONE
        self._alpha = 255
        self._color = (255, 255, 255)
        self.blend_sets = 0
        self.alpha_sets = 0
        self.color_sets = 0
        self.draws: list[tuple[Any, Any]] = []
        self.updates: list[tuple[pygame.Surface, Any]] = []

    @classmethod
    def from_surface(cls, renderer: "_FakeRenderer", surf: pygame.Surface) -> "_FakeTexture":
        w, h = surf.get_size()
        if w <= 0 or h <= 0:
            raise ValueError("Texture dimensions can't be 0")
        renderer.from_surface_calls += 1
        return cls(renderer, (w, h))

    @property
    def blend_mode(self) -> int:
        return self._blend_mode

    @blend_mode.setter
    def blend_mode(self, value: int) -> None:
        self.blend_sets += 1
        self._blend_mode = value

    @property
    def alpha(self) -> int:
        return self._alpha

    @alpha.setter
    def alpha(self, value: int) -> None:
        self.alpha_sets += 1
        self._alpha = value

    @property
    def color(self) -> tuple[int, int, int]:
        return self._color

    @color.setter
    def color(self, value: tuple[int, int, int]) -> None:
        self.color_sets += 1
        self._color = value

    def draw(self, srcrect: Any = None, dstrect: Any = None) -> None:
        self.draws.append((srcrect, dstrect))
        self.renderer.ops.append(("draw", self.renderer.target, self, srcrect, dstrect, self._blend_mode))

    def update(self, surf: pygame.Surface, area: Any = None) -> None:
        self.updates.append((surf, area))
        self.renderer.ops.append(("update", self, area))


class _FakeRenderer:
    """Minimal SDL2 Renderer double matching pygame._sdl2.video.Renderer."""

    def __init__(self, *, support_min_blend: bool = True) -> None:
        self.support_min_blend = support_min_blend
        self.target: Any = None
        self.logical_size: tuple[int, int] = (0, 0)
        self.draw_color: Any = (0, 0, 0, 255)
        self._draw_blend_mode: int = web_gpu.BLEND_NONE
        self.from_surface_calls = 0
        self.presented = 0
        self.ops: list[tuple[Any, ...]] = []

    def compose_custom_blend_mode(self, color: tuple[int, int, int], alpha: tuple[int, int, int]) -> int:
        return 0x1000

    @property
    def draw_blend_mode(self) -> int:
        return self._draw_blend_mode

    @draw_blend_mode.setter
    def draw_blend_mode(self, value: int) -> None:
        if value == 0x1000 and not self.support_min_blend:
            raise RuntimeError("That operation is not supported")
        self._draw_blend_mode = value

    def clear(self) -> None:
        self.ops.append(("clear", self.target, self.draw_color))

    def fill_rect(self, rect: Any) -> None:
        self.ops.append(("fill_rect", self.target, rect, self.draw_color, self._draw_blend_mode))

    def draw_rect(self, rect: Any) -> None:
        self.ops.append(("draw_rect", self.target, rect, self.draw_color, self._draw_blend_mode))

    def draw_line(self, p1: Any, p2: Any) -> None:
        self.ops.append(("draw_line", self.target, p1, p2, self.draw_color, self._draw_blend_mode))

    def draw_point(self, pt: Any) -> None:
        self.ops.append(("draw_point", self.target, pt, self.draw_color, self._draw_blend_mode))

    def fill_triangle(self, p1: Any, p2: Any, p3: Any) -> None:
        self.ops.append(("fill_triangle", self.target, p1, p2, p3, self.draw_color, self._draw_blend_mode))

    def fill_quad(self, p1: Any, p2: Any, p3: Any, p4: Any) -> None:
        self.ops.append(("fill_quad", self.target, p1, p2, p3, p4, self.draw_color, self._draw_blend_mode))

    def to_surface(self) -> pygame.Surface:
        size = self.target.size if self.target is not None else (1280, 720)
        return pygame.Surface(size)

    def present(self) -> None:
        self.presented += 1


def _make_ctx(size: tuple[int, int] = (1280, 720), *, support_min_blend: bool = True):
    pygame.init()
    ren = _FakeRenderer(support_min_blend=support_min_blend)
    sdl2v = SimpleNamespace(Texture=_FakeTexture)
    win = SimpleNamespace(size=size, destroy=lambda: None)
    ctx = web_gpu.WebGPUContext(win, ren, sdl2v, size)
    return ctx, ren


def test_min_blend_probe_degrades_gracefully_on_gles2() -> None:
    ctx_ok, _ = _make_ctx(support_min_blend=True)
    assert ctx_ok._min_blend_mode == 0x1000

    ctx_es2, ren_es2 = _make_ctx(support_min_blend=False)
    assert ctx_es2._min_blend_mode is None
    assert ren_es2.draw_blend_mode == web_gpu.BLEND_NONE


def test_texture_cache_dedup_weakref_and_safe_eviction() -> None:
    ctx, ren = _make_ctx()
    # 1x1 white texture uploaded during __init__
    base_uploads = ren.from_surface_calls

    s = pygame.Surface((16, 16), pygame.SRCALPHA)
    s.fill((255, 0, 0, 255))
    ctx.screen.blit(s, (10, 20))
    ctx.screen.blit(s, (30, 40))
    # Only uploaded once, and blend/alpha setters not re-invoked on steady blits
    assert ren.from_surface_calls == base_uploads + 1
    entry = ctx._tex_cache[id(s)]
    tex: _FakeTexture = entry[1]
    assert tex.blend_sets == 1
    assert len(tex.draws) == 2

    # Weakref drops entry automatically when Surface is collected
    sid = id(s)
    del s
    gc.collect()
    assert sid not in ctx._tex_cache

    # Filling past _MAX_TEX_CACHE evicts a batch cleanly without RuntimeError
    survivors = [pygame.Surface((4, 4)) for _ in range(web_gpu._MAX_TEX_CACHE + 20)]
    for surf in survivors:
        ctx.texture_for(surf)
    assert len(ctx._tex_cache) <= web_gpu._MAX_TEX_CACHE
    assert len(ctx._tex_cache) >= web_gpu._MAX_TEX_CACHE - web_gpu._EVICT_BATCH


def test_gpu_surface_primitives_outline_and_cpu_fallthrough() -> None:
    ctx, ren = _make_ctx((320, 180))
    rt_src = ctx.target_surface("src", (160, 90))
    rt_dst = ctx.target_surface("dst", (160, 90))

    rt_src.fill((0, 0, 0, 0))
    rt_src.fill("#ff6600", pygame.Rect(1, 1, 6, 6))
    rt_src.fill(pygame.Color(10, 20, 30, 200), pygame.Rect(2, 2, 4, 4))
    rt_src.fill_blend((10, 20, 30, 128), (2, 3, 20, 10))
    rt_src.set_at((5, 6), (255, 128, 0))

    web_gpu.draw_rect(rt_src, (255, 0, 0), (0, 0, 10, 10))
    web_gpu.draw_rect(rt_src, (0, 255, 0), (0, 0, 10, 10), width=1)
    web_gpu.draw_line(rt_src, (0, 0, 255), (0, 0), (10, 10))
    web_gpu.draw_circle(rt_src, (255, 255, 0), (15, 15), 3)
    # Zero/negative radius circle must be a no-op matching pygame.draw.circle
    ops_before = len(ren.ops)
    assert web_gpu.draw_circle(rt_src, (255, 255, 0), (15, 15), 0).size == (0, 0)
    assert len(ren.ops) == ops_before
    web_gpu.draw_polygon(rt_src, (255, 255, 255), [(0, 0), (4, 0), (4, 4), (0, 4)])

    # draw_scaled on a cached Surface must keep texture cache metadata in sync for later blits
    s_alpha = pygame.Surface((8, 8), pygame.SRCALPHA)
    s_alpha.fill((10, 20, 30, 128))
    rt_src.draw_scaled(s_alpha, (0, 0, 16, 16), blend_mode=web_gpu.BLEND_NONE, alpha=100)
    entry = ctx._tex_cache[id(s_alpha)]
    assert entry[5] == web_gpu.BLEND_NONE
    assert entry[6] == 100
    rt_src.blit(s_alpha, (0, 0))
    assert entry[1].blend_mode == web_gpu.BLEND_ALPHA
    assert entry[1].alpha == 255

    # 4-dir outline draws src 4 times onto world_outline, then once onto rt_dst
    ren.ops.clear()
    rt_dst.draw_outline_from(rt_src, alpha=180)
    outline_rt = ctx.target_surface("world_outline", (160, 90))
    outline_draws = [op for op in ren.ops if op[0] == "draw" and op[1] is outline_rt._target]
    dst_draws = [op for op in ren.ops if op[0] == "draw" and op[1] is rt_dst._target]
    assert len(outline_draws) == 4
    assert len(dst_draws) == 1
    assert outline_rt._target.alpha == 180

    # CPU pygame.Surface falls through cleanly to pygame.draw.*
    cpu = pygame.Surface((32, 32), pygame.SRCALPHA)
    web_gpu.draw_rect(cpu, (255, 0, 0, 255), (0, 0, 4, 4))
    web_gpu.draw_line(cpu, (0, 255, 0, 255), (10, 0), (10, 5))
    web_gpu.draw_circle(cpu, (0, 0, 255, 255), (20, 20), 2)
    web_gpu.draw_polygon(cpu, (255, 255, 0, 255), [(24, 24), (30, 24), (30, 30)])
    assert cpu.get_at((1, 1)) == (255, 0, 0, 255)
    assert cpu.get_at((10, 2)) == (0, 255, 0, 255)
    assert cpu.get_at((20, 20)) == (0, 0, 255, 255)


def test_asset_manager_flattens_rgba_without_display_surface(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Under WebGL window (pygame.display.get_surface() is None), RGBA PNGs flatten onto black colorkey."""
    pygame.init()
    img = pygame.Surface((8, 8), pygame.SRCALPHA)
    # Fully transparent pixel with non-zero RGB (common in exported PNGs) + opaque red pixel
    img.fill((120, 80, 40, 0))
    img.set_at((3, 3), (200, 30, 40, 255))
    png = tmp_path / "sprite.png"
    pygame.image.save(img, str(png))

    monkeypatch.setattr(pygame.display, "get_surface", lambda: None)
    monkeypatch.setattr("scripts.asset_manager.IMG_ROOT", str(tmp_path))
    am = AssetManager.get()
    am._images.pop("sprite.png", None)
    try:
        loaded = am.get_image("sprite.png")
        assert not (loaded.get_flags() & pygame.SRCALPHA)
        assert loaded.get_colorkey()[:3] == (0, 0, 0)
        assert loaded.get_at((0, 0))[:3] == (0, 0, 0)  # transparent pixel became black colorkey
        assert loaded.get_at((3, 3))[:3] == (200, 30, 40)  # opaque pixel preserved
    finally:
        am._images.pop("sprite.png", None)


def test_add_capped_numeric_peaks_and_gpu_fallback() -> None:
    atmo = Atmosphere(None)
    g_lo = radial_glow(16, 16, (255, 210, 76), 0.12)
    g_hi = radial_glow(20, 20, (255, 220, 160), 0.55)
    assert g_lo is not None and g_hi is not None

    # Overlapping low-peak glows whose sum <= ADD_CAP match reference pixel-for-pixel
    blits_lo = [(g_lo, (10, 10)), (g_lo, (16, 12))]
    peaks_lo = [35.0, 35.0]  # sum = 70 <= ADD_CAP (84)
    got = pygame.Surface((80, 60))
    got.fill((20, 30, 40))
    atmo._add_capped(got, blits_lo, peaks_lo)

    ref = pygame.Surface((80, 60))
    ref.fill((20, 30, 40))
    buf = pygame.Surface(ref.get_size())
    buf.fill((0, 0, 0))
    buf.fblits(blits_lo, pygame.BLEND_RGB_ADD)
    buf.fill((ADD_CAP, ADD_CAP, ADD_CAP), special_flags=pygame.BLEND_RGB_MIN)
    ref.blit(buf, (0, 0), special_flags=pygame.BLEND_RGB_ADD)
    assert pygame.image.tobytes(got, "RGB") == pygame.image.tobytes(ref, "RGB")

    # On GPU without MIN blend mode: low-peak cluster draws directly, high-peak uses streaming addmap
    ctx_es2, ren_es2 = _make_ctx((120, 80), support_min_blend=False)
    rt = ctx_es2.target_surface("backdrop", (120, 80))
    ren_es2.ops.clear()
    atmo._add_capped(rt, blits_lo, peaks_lo)
    assert not any(op[0] == "update" for op in ren_es2.ops)  # zero CPU streaming upload!

    ren_es2.ops.clear()
    atmo._add_capped(rt, [(g_hi, (10, 10)), (g_hi, (15, 12))], [145.0, 145.0])
    assert any(op[0] == "update" for op in ren_es2.ops)  # clamped cluster streamed cleanly

    # On GPU WITH MIN blend mode: high-peak cluster stays entirely on GPU (world_addmap target)
    ctx_gl, ren_gl = _make_ctx((120, 80), support_min_blend=True)
    rt_gl = ctx_gl.target_surface("backdrop", (120, 80))
    ren_gl.ops.clear()
    atmo._add_capped(rt_gl, [(g_hi, (10, 10)), (g_hi, (15, 12))], [145.0, 145.0])
    assert not any(op[0] == "update" for op in ren_gl.ops)


def test_renderer_state_manager_and_menu_demo_gpu_routing(monkeypatch: pytest.MonkeyPatch) -> None:
    from game import Game
    from scripts.renderer import Renderer

    ctx, ren = _make_ctx((1280, 720), support_min_blend=False)
    monkeypatch.setattr(web_gpu, "_CTX", ctx)
    monkeypatch.setattr(web_runtime, "is_web", lambda: True)

    # 1. Renderer renders through GPU render targets and restores game.display
    g = Game(fullscreen=False, level=0)
    orig_display = g.display
    r = Renderer(show_perf=False)
    r.render(g, ctx.screen)
    assert g.display is orig_display
    disp_w, disp_h = orig_display.get_size()
    assert ("world_display", disp_w, disp_h) in ctx._targets
    assert ("world_backdrop", disp_w, disp_h) in ctx._targets

    # 2. StateManager routes gpu_native directly and non-native through fallback_surface
    seen: list[tuple[str, bool]] = []

    class _NativeState(State):
        gpu_native = True

        def render(self, surface: Any) -> None:
            seen.append(("native", web_gpu.is_gpu_surface(surface)))

    class _FallbackState(State):
        gpu_native = False

        def render(self, surface: Any) -> None:
            seen.append(("fallback", web_gpu.is_gpu_surface(surface)))

    sm = StateManager()
    sm.set(_NativeState())
    sm.render(ctx.screen)
    sm.set(_FallbackState())
    sm.render(ctx.screen)
    assert seen == [("native", True), ("fallback", False)]
    assert ("fallback_screen", 1280, 720) in ctx._streaming

    # 3. MenuDemo renders directly to GPUSurface without allocating a separate menu_demo FBO
    menu_demo.reset()
    clips = list(menu_demo.load_clips())[:1]
    demo = menu_demo.MenuDemo(clips)
    demo.render(ctx.screen)
    assert not any(tag == "menu_demo" for tag, _, _ in ctx._targets)
    menu_demo.reset()


def test_native_sdl_logical_size_syncs_window_to_canvas_css(monkeypatch: pytest.MonkeyPatch) -> None:
    """Native SDL2 fix: window.size fits viewport at 16:9 while logical_size stays (1280, 720)."""
    ctx, ren = _make_ctx((1280, 720))
    assert ren.logical_size == (1280, 720)

    canvas = SimpleNamespace(style=SimpleNamespace(width="", height=""))
    fake_win = SimpleNamespace(
        __ninjaCanvasDirty=True,
        innerWidth=900,
        innerHeight=600,
        document=SimpleNamespace(getElementById=lambda elem_id: canvas if elem_id == "canvas" else None),
    )
    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: fake_win)

    assert ctx.sync_canvas_size() is True
    assert ctx.window.size == (900, 506)
    assert canvas.style.width == "900px"
    assert canvas.style.height == "506px"
    assert ren.logical_size == (1280, 720)
    assert fake_win.__ninjaCanvasDirty is False
    # Subsequent frame with dirty=False is a zero-cost no-op
    assert ctx.sync_canvas_size() is False

    # Scaling up above 1280x720 fits cleanly at 16:9 too
    fake_win.innerWidth = 1440
    fake_win.innerHeight = 860
    fake_win.__ninjaCanvasDirty = True
    assert ctx.sync_canvas_size() is True
    assert ctx.window.size == (1440, 810)
    assert canvas.style.width == "1440px"
    assert canvas.style.height == "810px"

    tmpl = (Path(__file__).resolve().parent.parent / "packaging" / "web.tmpl").read_text(encoding="utf-8")
    assert "__ninjaCanvasDirty" in tmpl


def test_zero_dimension_surfaces_and_level_complete_new_best_on_gpu() -> None:
    """Zero-width/height surfaces (e.g. badge pop-in at scale=0.01) must be silent no-ops on GPU."""
    from scripts.states.results import LevelCompleteState

    ctx, ren = _make_ctx((1280, 720))
    ops_before = len(ren.ops)
    for zsurf in (pygame.Surface((2, 0), pygame.SRCALPHA), pygame.Surface((0, 5), pygame.SRCALPHA)):
        assert ctx.screen.blit(zsurf, (10, 10)).size == (0, 0)
        ctx.screen.fblits([(zsurf, (10, 10))])
        ctx.screen.draw_scaled(zsurf, (0, 0, 10, 10))
        ctx.screen.draw_ephemeral_scaled(zsurf, (0, 0, 10, 10))
    assert len(ren.ops) == ops_before

    # Full LevelCompleteState intro including frame 50 (VERDICT: NEW BEST! badge scale=0.01 -> bh=0)
    sm = StateManager()
    lc = LevelCompleteState(
        current_level=0,
        next_level=41,
        time_str="00:12.34",
        best_time_str="00:12.34",
        new_best=True,
        old_best_str=None,
        time_ms=12340,
        old_best_ms=None,
        coins=5,
        clear_bonus=10,
        backdrop=pygame.Surface((1280, 720)),
    )
    sm.set(lc)
    for _ in range(70):
        sm.update(1 / 60)
        sm.render(ctx.screen)
    assert lc.intro_done is True
    assert lc.accepts_input is True
    sm.handle_actions(["menu_select"])
    sm.update(1 / 60)
    assert lc._leaving == 1
    assert lc._choice == "level_complete.next_level"


def test_texture_cache_lru_and_batched_streaming_uploads() -> None:
    ctx, ren = _make_ctx((320, 180), support_min_blend=False)

    # 1. LRU keeps recently used core textures when cache overflows
    hot = pygame.Surface((8, 8))
    ctx.texture_for(hot)
    ctx.present()  # frame 1
    cold = [pygame.Surface((4, 4)) for _ in range(web_gpu._MAX_TEX_CACHE - 1)]
    for s in cold:
        ctx.texture_for(s)
    ctx.present()  # frame 2
    ctx.texture_for(hot)  # touch hot on frame 2 before overflow
    trigger = pygame.Surface((4, 4))
    ctx.texture_for(trigger)
    assert id(hot) in ctx._tex_cache

    # 2. draw_streaming_rects runs ALL tex.update() calls strictly before ANY tex.draw()
    surf = pygame.Surface((100, 60), pygame.SRCALPHA)
    ren.ops.clear()
    ctx.screen.draw_streaming_rects(
        "hud",
        surf,
        [
            (pygame.Rect(0, 0, 20, 10), (0, 0, 40, 20)),
            (pygame.Rect(30, 0, 20, 10), (60, 0, 40, 20)),
            (pygame.Rect(60, 0, 20, 10), (120, 0, 40, 20)),
        ],
    )
    kinds = [op[0] for op in ren.ops]
    assert kinds == ["update", "update", "update", "draw", "draw", "draw"]
