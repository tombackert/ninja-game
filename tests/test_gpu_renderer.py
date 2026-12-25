"""Unit tests for the SDL2 WebGL (gpu_renderer) hardware rendering backend."""

from __future__ import annotations

import gc
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame
import pytest

from scripts import gpu_renderer, hd, menu_demo, web_runtime
from scripts.asset_manager import AssetManager
from scripts.atmosphere import ADD_CAP, Atmosphere
from scripts.lighting import radial_glow
from scripts.settings import settings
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
        self._blend_mode = gpu_renderer.BLEND_NONE
        self._alpha = 255
        self._color = (255, 255, 255)
        self.blend_sets = 0
        self.alpha_sets = 0
        self.color_sets = 0
        self.draws: list[tuple[Any, Any]] = []
        self.updates: list[tuple[pygame.Surface, Any]] = []
        self.source = b""

    @classmethod
    def from_surface(cls, renderer: "_FakeRenderer", surf: pygame.Surface) -> "_FakeTexture":
        w, h = surf.get_size()
        if w <= 0 or h <= 0:
            raise ValueError("Texture dimensions can't be 0")
        renderer.from_surface_calls += 1
        tex = cls(renderer, (w, h))
        tex.source = pygame.image.tobytes(surf, "RGBA")  # the pixels uploaded
        return tex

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
        self._draw_blend_mode: int = gpu_renderer.BLEND_NONE
        self.from_surface_calls = 0
        self.presented = 0
        self.ops: list[tuple[Any, ...]] = []
        self.reads: list[tuple[Any, tuple[int, int]]] = []

    def compose_custom_blend_mode(self, color: tuple[int, int, int], alpha: tuple[int, int, int]) -> int:
        # The MIN mode the context probes stays 0x1000; others get their own ids
        return 0x1000 if color[2] == gpu_renderer._OP_MINIMUM else 0x2000 + color[0] * 16 + color[1]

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

    def to_surface(self, surface: Optional[pygame.Surface] = None, area: Any = None) -> pygame.Surface:
        size = self.target.size if self.target is not None else (1280, 720)
        if area is not None:
            size = pygame.Rect(area).size
        self.reads.append((self.target, size))
        return surface if surface is not None else pygame.Surface(size)

    def present(self) -> None:
        self.presented += 1


def _make_ctx(size: tuple[int, int] = (1280, 720), *, support_min_blend: bool = True):
    pygame.init()
    ren = _FakeRenderer(support_min_blend=support_min_blend)
    sdl2v = SimpleNamespace(Texture=_FakeTexture)
    win = SimpleNamespace(size=size, destroy=lambda: None)
    ctx = gpu_renderer.GPUContext(win, ren, sdl2v, size)
    return ctx, ren


def test_min_blend_probe_degrades_gracefully_on_gles2() -> None:
    ctx_ok, _ = _make_ctx(support_min_blend=True)
    assert ctx_ok._min_blend_mode == 0x1000

    ctx_es2, ren_es2 = _make_ctx(support_min_blend=False)
    assert ctx_es2._min_blend_mode is None
    assert ren_es2.draw_blend_mode == gpu_renderer.BLEND_NONE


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
    survivors = [pygame.Surface((4, 4)) for _ in range(gpu_renderer._MAX_TEX_CACHE + 20)]
    for surf in survivors:
        ctx._tex_entry(surf)
    assert len(ctx._tex_cache) <= gpu_renderer._MAX_TEX_CACHE
    assert len(ctx._tex_cache) >= gpu_renderer._MAX_TEX_CACHE - gpu_renderer._EVICT_BATCH


def test_gpu_surface_primitives_outline_and_cpu_fallthrough() -> None:
    ctx, ren = _make_ctx((320, 180))
    rt_src = ctx.target_surface("src", (160, 90))
    rt_dst = ctx.target_surface("dst", (160, 90))

    rt_src.fill((0, 0, 0, 0))
    rt_src.fill("#ff6600", pygame.Rect(1, 1, 6, 6))
    rt_src.fill(pygame.Color(10, 20, 30, 200), pygame.Rect(2, 2, 4, 4))
    rt_src.fill_blend((10, 20, 30, 128), (2, 3, 20, 10))
    rt_src.set_at((5, 6), (255, 128, 0))

    gpu_renderer.draw_rect(rt_src, (255, 0, 0), (0, 0, 10, 10))
    gpu_renderer.draw_rect(rt_src, (0, 255, 0), (0, 0, 10, 10), width=1)
    gpu_renderer.draw_line(rt_src, (0, 0, 255), (0, 0), (10, 10))
    gpu_renderer.draw_circle(rt_src, (255, 255, 0), (15, 15), 3)
    # Zero/negative radius circle must be a no-op matching pygame.draw.circle
    ops_before = len(ren.ops)
    assert gpu_renderer.draw_circle(rt_src, (255, 255, 0), (15, 15), 0).size == (0, 0)
    assert len(ren.ops) == ops_before
    gpu_renderer.draw_polygon(rt_src, (255, 255, 255), [(0, 0), (4, 0), (4, 4), (0, 4)])

    # draw_scaled on a cached Surface must keep texture cache metadata in sync for later blits
    s_alpha = pygame.Surface((8, 8), pygame.SRCALPHA)
    s_alpha.fill((10, 20, 30, 128))
    rt_src.draw_scaled(s_alpha, (0, 0, 16, 16), blend_mode=gpu_renderer.BLEND_NONE, alpha=100)
    entry = ctx._tex_cache[id(s_alpha)]
    assert entry[5] == gpu_renderer.BLEND_NONE
    assert entry[6] == 100
    rt_src.blit(s_alpha, (0, 0))
    assert entry[1].blend_mode == gpu_renderer.BLEND_ALPHA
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
    # ... of what is more than half opaque: a beam of light has no outline
    solid = ctx.target_surface("world_solid", (160, 90))
    assert {op[2] for op in outline_draws} == {solid._target}
    assert ("fill_rect", solid._target, (0, 0, 160, 90), (0, 0, 0, 255), ctx._drop_faint) in ren.ops

    # CPU pygame.Surface falls through cleanly to pygame.draw.*
    cpu = pygame.Surface((32, 32), pygame.SRCALPHA)
    gpu_renderer.draw_rect(cpu, (255, 0, 0, 255), (0, 0, 4, 4))
    gpu_renderer.draw_line(cpu, (0, 255, 0, 255), (10, 0), (10, 5))
    gpu_renderer.draw_circle(cpu, (0, 0, 255, 255), (20, 20), 2)
    gpu_renderer.draw_polygon(cpu, (255, 255, 0, 255), [(24, 24), (30, 24), (30, 30)])
    assert cpu.get_at((1, 1)) == (255, 0, 0, 255)
    assert cpu.get_at((10, 2)) == (0, 255, 0, 255)
    assert cpu.get_at((20, 20)) == (0, 0, 255, 255)


def test_a_target_is_not_multiplied_by_its_alpha_twice() -> None:
    """A half transparent light drawn on a target came out dark on the next one."""
    ctx, _ = _make_ctx((320, 180))
    dst, light = ctx.target_surface("dst", (64, 64)), ctx.target_surface("light", (32, 32))
    picture = pygame.Surface((32, 32), pygame.SRCALPHA)
    uploaded = ctx.uploaded(picture)
    for draw in (lambda src: dst.blit(src, (0, 0)), lambda src: dst.fblits([(src, (0, 0))])):
        draw(light)
        assert light._target.blend_mode == ctx.blend_premultiplied
        draw(uploaded)  # as it was loaded: its colors are whole
        assert uploaded._target.blend_mode == gpu_renderer.BLEND_ALPHA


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


@pytest.mark.parametrize("hd_graphics", [False, True])
def test_renderer_state_manager_and_menu_demo_gpu_routing(monkeypatch: pytest.MonkeyPatch, hd_graphics: bool) -> None:
    from game import Game
    from scripts.renderer import Renderer

    ctx, ren = _make_ctx((1280, 720), support_min_blend=False)
    monkeypatch.setattr(gpu_renderer, "_CTX", ctx)
    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    monkeypatch.setattr(settings, "_hd_graphics", hd_graphics)
    density = hd.DENSITY if hd_graphics else 1

    # 1. Renderer renders through GPU render targets and restores game.display
    g = Game(fullscreen=False, level=0)
    orig_display = g.display
    r = Renderer(show_perf=False)
    # The frame that loads a level stays black (the iris is still closed)
    ren.ops.clear()
    r.render(g, ctx.screen)
    assert not [key for key in ctx._targets if key[0] == "world_backdrop"]
    assert ("clear", None, (0, 0, 0, 255)) in ren.ops
    g.transition = -15
    r.render(g, ctx.screen)
    assert g.display is orig_display
    disp_w, disp_h = orig_display.get_size()
    assert ("world_display", disp_w, disp_h, density, False) in ctx._targets
    assert ("world_backdrop", disp_w, disp_h, density, False) in ctx._targets

    # 2. StateManager routes gpu_native directly and non-native through fallback_surface
    seen: list[tuple[str, bool]] = []

    class _NativeState(State):
        gpu_native = True

        def render(self, surface: Any) -> None:
            seen.append(("native", gpu_renderer.is_gpu_surface(surface)))

    class _FallbackState(State):
        gpu_native = False

        def render(self, surface: Any) -> None:
            seen.append(("fallback", gpu_renderer.is_gpu_surface(surface)))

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
    assert not any(tag == "menu_demo" for tag, *_ in ctx._targets)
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
    from scripts.states.level_complete import LevelCompleteState

    ctx, ren = _make_ctx((1280, 720))
    ops_before = len(ren.ops)
    for zsurf in (pygame.Surface((2, 0), pygame.SRCALPHA), pygame.Surface((0, 5), pygame.SRCALPHA)):
        assert ctx.screen.blit(zsurf, (10, 10)).size == (0, 0)
        ctx.screen.fblits([(zsurf, (10, 10))])
        ctx.screen.draw_scaled(zsurf, (0, 0, 10, 10))
        ctx.screen.draw_ephemeral_scaled(zsurf, (0, 0, 10, 10))
    assert len(ren.ops) == ops_before

    # Full LevelCompleteState intro including VERDICT (NEW BEST! badge scale=0.01 -> bh=0)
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
        bonus={"base": 5, "total": 5},
        backdrop=pygame.Surface((1280, 720)),
    )
    sm.set(lc)
    for _ in range(LevelCompleteState.INTRO + 2):
        sm.update(1 / 60)
        sm.render(ctx.screen)
    assert lc.intro_done is True
    assert lc.accepts_input is True
    sm.handle_actions(["menu_select"])
    sm.update(1 / 60)
    assert lc._leaving == 1
    assert lc._choice == "level_complete.next_level"
    for _ in range(LevelCompleteState.FADE_OUT - 2):  # the wipe
        sm.update(1 / 60)
        sm.render(ctx.screen)
    assert sm.current is lc


def test_texture_cache_lru_and_batched_streaming_uploads() -> None:
    ctx, ren = _make_ctx((320, 180), support_min_blend=False)

    # 1. LRU keeps recently used core textures when cache overflows
    hot = pygame.Surface((8, 8))
    ctx._tex_entry(hot)
    ctx.present()  # frame 1
    cold = [pygame.Surface((4, 4)) for _ in range(gpu_renderer._MAX_TEX_CACHE - 1)]
    for s in cold:
        ctx._tex_entry(s)
    ctx.present()  # frame 2
    ctx._tex_entry(hot)  # touch hot on frame 2 before overflow
    trigger = pygame.Surface((4, 4))
    ctx._tex_entry(trigger)
    assert id(hot) in ctx._tex_cache

    # 2. draw_streaming_rects uploads the tight union ONCE to (0, 0, w, h) and
    #    samples each rect relative to union.topleft (avoids pygame-ce 2.5.x
    #    Texture.update area-offset bug and Safari ANGLE/Metal write-after-read stalls).
    surf = pygame.Surface((640, 360), pygame.SRCALPHA)
    ren.ops.clear()
    ctx.screen.draw_streaming_rects(
        "hud",
        surf,
        [
            (pygame.Rect(6, 5, 79, 49), (12, 10, 158, 98)),
            (pygame.Rect(232, 5, 175, 16), (464, 10, 350, 32)),
            (pygame.Rect(486, 5, 148, 27), (972, 10, 296, 54)),
        ],
    )
    kinds = [op[0] for op in ren.ops]
    assert kinds == ["update", "draw", "draw", "draw"]
    # Union of the 3 HUD rects is Rect(6, 5, 628, 49), uploaded to (0, 0, 628, 49)
    upd_op = ren.ops[0]
    assert upd_op[2] == pygame.Rect(0, 0, 628, 49)
    # Each draw samples relative to union.topleft=(6, 5)
    assert ren.ops[1][3] == (0, 0, 79, 49)
    assert ren.ops[2][3] == (226, 0, 175, 16)
    assert ren.ops[3][3] == (480, 0, 148, 27)


def test_desktop_gpu_fullscreen_vsync_fallback_and_shutdown(monkeypatch: pytest.MonkeyPatch) -> None:
    """Desktop apply_window_mode uses unified SDL2 GPU renderer with VSync, fullscreen, and NINJA_GPU=0 fallback."""
    import pygame._sdl2.video as real_sdl2v

    from scripts.displayManager import WINDOW_SIZE, apply_window_mode, vsync_enabled

    events: list[tuple[Any, ...]] = []
    reject_vsync = [False]

    class _FakeWin:
        def __init__(self, title: str, size: tuple[int, int]) -> None:
            self.title = title
            self.size = size
            events.append(("window", title, size))

        def set_fullscreen(self, desktop: bool = False) -> None:
            events.append(("set_fullscreen", desktop))
            self.size = (2560, 1440)

        def set_windowed(self) -> None:
            events.append(("set_windowed",))

        def destroy(self) -> None:
            events.append(("destroy",))

    def _fake_renderer_ctor(win: Any, index: int = -1, accelerated: int = 1, vsync: bool = False) -> _FakeRenderer:
        events.append(("renderer", accelerated, vsync))
        if vsync and reject_vsync[0]:
            raise RuntimeError("vsync unsupported")
        return _FakeRenderer(support_min_blend=True)

    monkeypatch.setattr(real_sdl2v, "Window", _FakeWin)
    monkeypatch.setattr(real_sdl2v, "Renderer", _fake_renderer_ctor)
    monkeypatch.setattr(real_sdl2v, "Texture", _FakeTexture)
    monkeypatch.setattr(web_runtime, "is_web", lambda: False)
    monkeypatch.delenv("NINJA_GPU", raising=False)
    gpu_renderer.shutdown()
    pygame.display.init()  # as in the game: without a display, shutdown() has no window left to destroy

    try:
        # 1. Initial windowed open enables VSync and keeps logical_size
        scr = apply_window_mode(False)
        assert gpu_renderer.is_gpu_surface(scr)
        assert scr.get_size() == WINDOW_SIZE
        assert vsync_enabled() is True
        assert not (scr.get_flags() & pygame.FULLSCREEN)
        ctx = gpu_renderer.context()
        assert ctx is not None and ctx.renderer.logical_size == WINDOW_SIZE

        # 2. Toggling fullscreen reuses the same GPUContext & window without recreating it
        probe_surf = pygame.Surface((8, 8))
        ctx._tex_entry(probe_surf)
        full = apply_window_mode(True)
        assert full is scr
        assert full.get_flags() & pygame.FULLSCREEN
        assert ("set_fullscreen", True) in events
        assert id(probe_surf) in ctx._tex_cache  # texture cache preserved!
        assert sum(1 for e in events if e[0] == "window") == 1

        # 3. Returning to windowed restores size and clears FULLSCREEN flag
        back = apply_window_mode(False)
        assert back is scr
        assert not (back.get_flags() & pygame.FULLSCREEN)
        assert ctx.window.size == WINDOW_SIZE
        assert ("set_windowed",) in events

        # 4. shutdown() destroys window and resets state
        gpu_renderer.shutdown()
        assert gpu_renderer.active() is False
        assert ("destroy",) in events

        # 5. VSync failure retries cleanly with vsync=False
        events.clear()
        reject_vsync[0] = True
        scr2 = apply_window_mode(False)
        assert gpu_renderer.is_gpu_surface(scr2)
        assert vsync_enabled() is False
        assert ("renderer", 1, True) in events and ("renderer", 1, False) in events
        gpu_renderer.shutdown()

        # 6. NINJA_GPU=0 cleanly bypasses GPU and falls back to software pygame.Surface
        monkeypatch.setenv("NINJA_GPU", "0")
        sw = apply_window_mode(False)
        assert isinstance(sw, pygame.Surface)
        assert not gpu_renderer.active()
    finally:
        gpu_renderer.shutdown()


@pytest.mark.parametrize("hd_graphics", [False, True])
def test_gpu_subpixel_present_and_software_fallback(monkeypatch: pytest.MonkeyPatch, hd_graphics: bool) -> None:
    """GPU present glides smoothly by sub-pixel scroll remainder, and non-native desktop states render via fallback."""
    from game import Game
    from scripts.renderer import Renderer

    ctx, ren = _make_ctx((1280, 720), support_min_blend=True)
    monkeypatch.setattr(gpu_renderer, "_CTX", ctx)
    monkeypatch.setattr(web_runtime, "is_web", lambda: False)
    monkeypatch.setattr(settings, "_hd_graphics", hd_graphics)
    density = hd.DENSITY if hd_graphics else 1

    # 1. Sub-pixel glide shifts the +1 spare-pixel world target by (-ox, -oy)
    #    inside the window-sized frame, which goes onto the window unshifted
    g = Game(fullscreen=False, level=0)
    assert g.atmosphere.light is None  # an open world
    g.scroll = [10.5, 20.25]
    r = Renderer(show_perf=False)
    ren.ops.clear()
    r.render(g, ctx.screen, clean=True)
    frame_tex = ctx.target_surface("world_frame", (1280, 720), smooth=hd_graphics)._target
    backdrop_tex = ctx.target_surface("world_backdrop", g.display.get_size(), density)._target
    if hd_graphics:  # enlarged by a whole number first: its pixels stay even
        k = 4
        large_tex = ctx.target_surface("enlarged", g.display.get_size(), k, smooth=True)._target
        enlarge = [op for op in ren.ops if op[0] == "draw" and op[2] is backdrop_tex]
        assert [(op[1], op[4]) for op in enlarge] == [(large_tex, (0, 0, *g.display.get_size()))]
        density, backdrop_tex = k, large_tex
    backbuffer_draws = [op for op in ren.ops if op[0] == "draw" and op[1] is None]
    assert [(op[2], op[4]) for op in backbuffer_draws] == [(frame_tex, (0, 0, 1280, 720))]
    world_draws = [op for op in ren.ops if op[0] == "draw" and op[2] is backdrop_tex]
    assert len(world_draws) == 1
    _, target, _, srcrect, dstrect, blend = world_draws[0]
    wsx = 1280 / g.view_w
    wsy = 720 / g.view_h
    assert target is frame_tex
    assert srcrect == (0, 0, (g.view_w + 1) * density, (g.view_h + 1) * density)
    assert dstrect[0] == -round(0.5 * wsx)
    assert dstrect[1] == -round(0.25 * wsy)
    # Transparent where the sky shows: background and layers lie under it
    assert blend == ctx.blend_premultiplied

    # 2. A state that is not gpu_native renders in software and is uploaded
    class Plain(State):
        def render(self, surface: pygame.Surface) -> None:
            assert isinstance(surface, pygame.Surface)

    sm = StateManager()
    sm.set(Plain())
    sm.render(ctx.screen)
    assert ("fallback_screen", 1280, 720) in ctx._streaming

    # 3. Open worlds draw their parallax layers at window pixels onto the frame,
    #    before (under) the world, not into the sub-pixel-shifted backdrop
    world_at = ren.ops.index(world_draws[0])
    images = [layer.part for layer in g.atmosphere._layers]
    layer_texs = {id(ctx._tex_entry(img, hd_graphics)[1]) for img in images}
    layer_draws = [i for i, op in enumerate(ren.ops) if op[0] == "draw" and id(op[2]) in layer_texs]
    assert layer_draws and all(ren.ops[i][1] is frame_tex and i < world_at for i in layer_draws)


@pytest.mark.parametrize("hd_graphics", [False, True])
def test_gpu_grey_outro_reads_back_only_what_shows(monkeypatch: pytest.MonkeyPatch, hd_graphics: bool) -> None:
    """The game-over grey reads the frame back at game size, not window size
    (that stutters in the browser), only inside the iris, and once while the
    picture is held; it covers the window."""
    from game import Game
    from scripts.renderer import Renderer
    from scripts.transitions import GameOverOutro

    ctx, ren = _make_ctx((1280, 720))
    monkeypatch.setattr(gpu_renderer, "_CTX", ctx)
    monkeypatch.setattr(settings, "_hd_graphics", hd_graphics)
    g = Game(fullscreen=False, level=0)
    g.transition = 0
    g.outro = GameOverOutro()
    r = Renderer(show_perf=False)

    def read_at(age: int) -> list[tuple[int, int]]:
        g.outro.age = age
        ren.reads.clear()
        r.render(g, ctx.screen)
        return [size for _, size in ren.reads]

    view = (g.view_w, g.view_h)
    g.hitstop = 0
    first, *hero = read_at(GameOverOutro.HOLD - 2)
    # With HD graphics the ninja in colour is drawn by the GPU too: read back once, a small picture
    assert len(hero) == hd_graphics and all(w * h < view[0] * view[1] / 5 for w, h in hero)
    (open_size,) = read_at(GameOverOutro.HOLD - 1)
    assert first == open_size
    assert open_size == view
    (small,) = read_at(GameOverOutro.HOLD + GameOverOutro.CLOSE * 3 // 4)
    full = (view[0] * hd.DENSITY, view[1] * hd.DENSITY) if hd_graphics else view
    assert small[0] * small[1] < full[0] * full[1] / 3
    # Held: the same picture is not read back again
    g.hitstop = 5
    read_at(GameOverOutro.HOLD - 2)
    assert read_at(GameOverOutro.HOLD - 2) == []


@pytest.mark.parametrize("hd_graphics", [False, True])
def test_cached_textures_still_match_their_surfaces_after_frames(
    monkeypatch: pytest.MonkeyPatch, hd_graphics: bool
) -> None:
    """The texture cache's contract: a surface drawn through it never changes
    afterwards (surfaces redrawn in place go through the streaming/ephemeral draws)."""
    from game import Game
    from scripts.renderer import Renderer

    ctx, _ = _make_ctx((1280, 720))
    monkeypatch.setattr(gpu_renderer, "_CTX", ctx)
    monkeypatch.setattr(web_runtime, "is_web", lambda: False)
    monkeypatch.setattr(settings, "_hd_graphics", hd_graphics)
    g = Game(fullscreen=False, level=0)
    g.transition = 0
    r = Renderer(show_perf=True)
    for i in range(30):
        g.scroll = [10.0 + 1.7 * i, 20.0 + 0.3 * i]
        r.render(g, ctx.screen)

    entries = {**ctx._tex_cache, **ctx._dense_tex_cache}
    assert bool(ctx._dense_tex_cache) is hd_graphics

    def changed(cache: dict[int, list[Any]]) -> list[tuple[int, int]]:
        found = []
        for ref, tex, *_, density in cache.values():
            if (surf := ref()) is not None:
                if density != 1 and not isinstance(surf, hd.DenseSurface):
                    pixels = hd.twin(surf)
                else:
                    pixels = surf
                if pygame.image.tobytes(pixels, "RGBA") != tex.source:
                    found.append(surf.get_size())
        return found

    assert len(entries) > 10
    assert changed(entries) == []
    # The check does see a surface changed in place after its first draw
    probe = pygame.Surface((3, 5))
    ctx.screen.blit(probe, (0, 0))
    probe.fill((255, 0, 0))
    assert changed(ctx._tex_cache) == [(3, 5)]


def test_gpu_fill_rejects_blend_flags_it_cannot_do() -> None:
    """Unsupported special_flags raise instead of silently overwriting the target."""
    ctx, ren = _make_ctx((64, 64), support_min_blend=True)
    ctx_es2, ren_es2 = _make_ctx((64, 64), support_min_blend=False)
    for flags in (pygame.BLEND_RGBA_MULT, pygame.BLEND_RGBA_ADD, pygame.BLEND_RGB_SUB, pygame.BLEND_RGB_MAX):
        with pytest.raises(ValueError):
            ctx.screen.fill((10, 20, 30), special_flags=flags)
    with pytest.raises(ValueError):  # no SDL min blend operation (WebGL1)
        ctx_es2.screen.fill((84, 84, 84), (0, 0, 8, 8), special_flags=pygame.BLEND_RGB_MIN)
    assert not [op for op in ren.ops + ren_es2.ops if op[0] in ("clear", "fill_rect")]

    ctx.screen.fill((84, 84, 84), (0, 0, 8, 8), special_flags=pygame.BLEND_RGB_MIN)
    ctx.screen.fill((5, 5, 5), special_flags=pygame.BLEND_RGB_ADD)
    ctx.screen.fill((1, 2, 3))
    fills = [(op[0], op[-1]) for op in ren.ops if op[0] in ("clear", "fill_rect")]
    assert fills == [("fill_rect", 0x1000), ("fill_rect", ctx._add_by_dst_alpha), ("clear", (1, 2, 3, 255))]


def test_fullscreen_present_clears_the_letterbox_bars() -> None:
    """In fullscreen the backbuffer is cleared to black after each present, so
    the bars around the 16:9 picture on other aspect ratios hold no stale pixels."""
    ctx, ren = _make_ctx()
    ctx.window.set_fullscreen = lambda desktop=False: None
    ren.present = lambda: ren.ops.append(("present",))  # type: ignore[method-assign]

    ctx.present()
    assert ren.ops == [("present",)]

    ctx.set_fullscreen(True)
    ren.ops.clear()
    ctx.present()
    assert ren.ops == [("present",), ("clear", None, (0, 0, 0, 255))]


def test_every_screen_draws_on_the_gpu() -> None:
    """HD graphics need it, and a software-drawn screen uploads the whole window every frame."""
    import scripts.duel.net_state  # noqa: F401 (defines states)
    import scripts.multiplayer_menu
    import scripts.multiplayer_state
    import scripts.states.armory
    import scripts.states.controls
    import scripts.states.level_complete
    import scripts.states.levels
    import scripts.states.menu
    import scripts.states.options
    import scripts.states.update  # noqa: F401

    def subclasses(cls: type) -> list[type]:
        return [cls, *(c for sub in cls.__subclasses__() for c in subclasses(sub))]

    states = [c for c in subclasses(State)[1:] if c.__module__.startswith("scripts.")]
    assert len(states) > 15
    assert [c.__name__ for c in states if not c.gpu_native] == []  # type: ignore[attr-defined]


@pytest.mark.parametrize("hd_graphics", [False, True])
def test_duel_draws_its_world_dense_and_uploads_no_new_pictures(
    monkeypatch: pytest.MonkeyPatch, hd_graphics: bool
) -> None:
    from scripts.duel.duel_state import VIEW_H, VIEW_W, DuelGameState

    ctx, ren = _make_ctx((1280, 720))
    monkeypatch.setattr(gpu_renderer, "_CTX", ctx)
    monkeypatch.setattr(settings, "_hd_graphics", hd_graphics)
    duel = DuelGameState(arena_id=2, showcase=True)
    duel.render(ctx.screen)
    density = hd.DENSITY if hd_graphics else 1
    world = [key for key in ctx._targets if key[0] == "duel_world"]
    assert len(world) == 1
    target = ctx.target_surface("duel_world", (VIEW_W, VIEW_H), density)
    assert target.density == density and target._target.size == (VIEW_W * density, VIEW_H * density)
    assert any(key[0] == "enlarged" for key in ctx._targets) == hd_graphics
    # The same moment again: everything it draws is on the GPU already
    uploads = ren.from_surface_calls
    duel.render(ctx.screen)
    assert ren.from_surface_calls == uploads


@pytest.mark.parametrize("hd_graphics", [False, True])
def test_pause_composes_its_backdrop_once_on_the_gpu(monkeypatch: pytest.MonkeyPatch, hd_graphics: bool) -> None:
    from scripts.states.game import GameState, PauseState

    ctx, ren = _make_ctx((1280, 720))
    monkeypatch.setattr(gpu_renderer, "_CTX", ctx)
    monkeypatch.setattr(settings, "_hd_graphics", hd_graphics)
    sm = StateManager()
    sm.set(GameState())
    sm.push(PauseState())
    sm.render(ctx.screen)
    # Read back for the blur: a small copy only
    assert [size for _, size in ren.reads] == [(1280 // 6, 720 // 6)]
    # The large picture it was made from is not kept
    assert {"pause", "soft_small"}.isdisjoint(key[0] for key in ctx._targets)
    ren.reads.clear()
    sm.render(ctx.screen)
    assert ren.reads == []


def test_draw_veil_darkens_toward_the_bottom() -> None:
    from scripts.states.base import draw_veil

    pic = pygame.Surface((40, 80))
    pic.fill((200, 200, 200))
    draw_veil(pic, (0, 0, 0), (100, 100))
    assert 200 > pic.get_at((5, 0))[0] > pic.get_at((5, 79))[0]
