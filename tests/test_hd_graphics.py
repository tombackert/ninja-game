"""HD graphics (scripts/hd.py): the world at twice the pixel density on the GPU."""

from __future__ import annotations

import gc
import os
from typing import Any

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame
import pytest

from scripts import dressing, gpu_renderer, hd, web_runtime
from scripts.item_blocks import VARIANT_MYSTERY, VARIANT_SPENT
from scripts.settings import Settings, settings
from scripts.states.options import OptionsState
from tests.test_gpu_renderer import _make_ctx

HD_ROW = 7


@pytest.fixture(scope="module", autouse=True)
def pygame_init():
    pygame.init()
    yield


@pytest.fixture(autouse=True)
def restore_setting(monkeypatch: pytest.MonkeyPatch):
    """Leave the setting (and its file) as they were."""
    monkeypatch.setattr(settings, "flush", lambda *a, **k: None)
    before = settings._hd_graphics
    yield
    settings._hd_graphics = before


def _art(size: tuple[int, int] = (16, 16)) -> pygame.Surface:
    surf = pygame.Surface(size, pygame.SRCALPHA)
    pygame.draw.line(surf, (200, 40, 40), (0, 0), (size[0] - 1, size[1] - 1))
    return surf


def _pixels(surf: pygame.Surface) -> bytes:
    return pygame.image.tobytes(surf, "RGBA")


def test_a_twin_is_scale2x_and_lives_as_long_as_its_art() -> None:
    art = _art()
    twin = hd.twin(art)
    assert twin.get_size() == (32, 32)
    assert _pixels(twin) == _pixels(pygame.transform.scale2x(art))
    assert hd.twin(art) is twin
    before = len(hd._TWINS)
    del art, twin
    gc.collect()
    assert len(hd._TWINS) == before - 1


def test_a_dense_target_draws_twins_at_game_positions() -> None:
    ctx, ren = _make_ctx()
    target = ctx.target_surface("t", (100, 50), hd.DENSITY)
    assert target.get_size() == (100, 50)
    assert target._target.size == (200, 100)
    art = _art()

    target.blit(art, (10, 20))
    assert ren.scale == (hd.DENSITY, hd.DENSITY)  # SDL scales the positions
    tex = ctx._dense_tex_cache[id(art)][1]
    assert tex.source == _pixels(pygame.transform.scale2x(art))
    assert tex.draws == [(None, (10, 20, 16, 16))]

    # Parts are given in game pixels, read from the twin's pixels
    target.blit(art, (0, 0), (4, 2, 8, 6))
    assert tex.draws[-1] == ((8, 4, 16, 12), (0, 0, 8, 6))
    ctx.screen.draw_scaled(target, (0, 0, 1280, 720), srcrect=(1, 2, 3, 4))
    assert target._target.draws[-1] == ((2, 4, 6, 8), (0, 0, 1280, 720))

    # The same surface on an ordinary target keeps its own pixels
    ctx.screen.blit(art, (0, 0))
    assert ctx._tex_cache[id(art)][1].source == _pixels(art)
    uploads = ren.from_surface_calls
    target.blit(art, (1, 1))
    ctx.screen.blit(art, (1, 1))
    assert ren.from_surface_calls == uploads


def test_light_lettering_and_dense_images_are_not_smoothed_twice(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx, _ = _make_ctx()
    hints: dict[int, Any] = {}
    make = ctx._sdl2v.Texture.from_surface

    def spy(renderer: Any, surf: pygame.Surface) -> Any:
        tex = make(renderer, surf)
        hints[id(tex)] = os.environ.get("SDL_RENDER_SCALE_QUALITY")
        return tex

    monkeypatch.setattr(ctx._sdl2v.Texture, "from_surface", spy)
    monkeypatch.delenv("SDL_RENDER_SCALE_QUALITY", raising=False)
    target = ctx.target_surface("t", (100, 50), hd.DENSITY)
    glow, text, dense, art = _art(), hd.plain(_art()), hd.DenseSurface((32, 32), pygame.SRCALPHA), _art()
    target.blit(glow, (0, 0), special_flags=pygame.BLEND_RGB_ADD)
    target.fblits([(text, (0, 0)), (dense, (0, 0)), (art, (0, 0))])

    def texture(surf: pygame.Surface) -> Any:
        return ctx._dense_tex_cache[id(surf)][1]

    assert texture(glow).size == (16, 16) and hints[id(texture(glow))] == "linear"
    assert texture(text).size == (16, 16) and hints[id(texture(text))] is None
    assert texture(dense).size == (32, 32) and texture(dense).draws == [(None, (0, 0, 16, 16))]
    assert texture(art).size == (32, 32)
    assert "SDL_RENDER_SCALE_QUALITY" not in os.environ


def test_a_dense_chunk_shows_the_same_ground_as_the_plain_one() -> None:
    from game import Game

    game = Game(fullscreen=False, level=0)
    tilemap = game.tilemap
    tilemap.render(pygame.Surface((481, 271)), (0, 0))
    key, (plain, *_) = next((k, v) for k, v in tilemap._render_chunks.items() if v[0] is not None)
    dense = tilemap._build_render_chunk(*key, tilemap._chunk_dress, hd.DENSITY)[0]
    assert isinstance(dense, hd.DenseSurface) and not isinstance(plain, hd.DenseSurface)
    w, h = plain.get_size()
    assert dense.get_size() == (w * hd.DENSITY, h * hd.DENSITY)

    # Finer drawn, but the same shape in the same colours, where it was
    small = pygame.transform.smoothscale(dense, (w, h))
    same_shape = close = 0
    for x in range(w):
        for y in range(h):
            a, b = plain.get_at((x, y)), small.get_at((x, y))
            same_shape += (a.a > 127) == (b.a > 127)
            close += a.a < 128 or max(abs(a[i] - b[i]) for i in range(3)) <= 48
    assert same_shape > 0.98 * w * h
    assert close > 0.95 * w * h
    # Both are cached side by side, so the option can change in a level
    assert key in tilemap._render_chunks and (*key, hd.DENSITY) in tilemap._render_chunks


@pytest.mark.parametrize("hd_graphics", [False, True])
def test_an_opened_item_block_is_drawn_empty(monkeypatch: pytest.MonkeyPatch, hd_graphics: bool) -> None:
    from game import Game

    game = Game(fullscreen=False, level=1)
    tilemap = game.tilemap
    density = hd.DENSITY if hd_graphics else 1
    view = _make_ctx()[0].target_surface("t", (481, 271), density)
    key, block = next(iter(game.item_blocks.blocks.items()))
    tx, ty = block["pos"]
    scroll = (tx * 16 - 240, ty * 16 - 135)
    at = pygame.Rect(tx % 8 * 16 * density, ty % 8 * 16 * density, 16 * density, 16 * density)

    def shown() -> bytes:
        tilemap.render(view, scroll)
        chunk = tilemap._render_chunks[(tx // 8, ty // 8, density) if hd_graphics else (tx // 8, ty // 8)][0]
        return _pixels(chunk.subsurface(at))

    def picture(variant: int) -> bytes:
        image = game.assets["item_block"][variant]
        return _pixels((hd.twin(image) if hd_graphics else image).convert_alpha())

    assert shown() == picture(VARIANT_MYSTERY)
    game.item_blocks._trigger(key, game.player, game)
    assert shown() == picture(VARIANT_SPENT)
    game.item_blocks.restore()  # (a new try closes it again)
    assert shown() == picture(VARIANT_MYSTERY)


def test_shade_runs_on_from_tile_to_tile_without_a_step() -> None:
    """Neighbours share their corners' shades, so they must also meet in the same gray."""
    for size in (16, 32):
        left, right = dressing.gradient((100, 96, 100, 96), size), dressing.gradient((96, 88, 96, 88), size)
        assert left.get_at((0, 5))[0] == 255  # as bright as the unshaded tile before it
        assert left.get_at((size - 1, 5)) == right.get_at((0, 5))


def test_shade_gradients_of_both_sizes_live_side_by_side() -> None:
    corners = (100, 60, 60, 20)
    small, big = dressing.gradient(corners, 16), dressing.gradient(corners, 32)
    assert (small.get_size(), big.get_size()) == ((16, 16), (32, 32))
    assert dressing.gradient(corners, 16) is small


def test_the_option_can_change_between_two_frames(monkeypatch: pytest.MonkeyPatch) -> None:
    from game import Game
    from scripts.renderer import Renderer

    ctx, ren = _make_ctx()
    monkeypatch.setattr(gpu_renderer, "_CTX", ctx)
    monkeypatch.setattr(web_runtime, "is_web", lambda: False)
    game = Game(fullscreen=False, level=0)
    renderer = Renderer(show_perf=False)
    for hd_graphics in (True, False, True):
        monkeypatch.setattr(settings, "_hd_graphics", hd_graphics)
        renderer.render(game, ctx.screen)
        # One density at a time: the other's targets give their memory back
        found = {key[3] for key in ctx._targets if key[0] in ("world_display", "world_backdrop")}
        assert found == {hd.DENSITY if hd_graphics else 1}


def test_the_option_row_toggles_and_is_locked_without_the_gpu(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "_hd_graphics", True)
    opts = OptionsState()
    opts.widget.selected_index = HD_ROW

    monkeypatch.setattr(gpu_renderer, "active", lambda: False)
    opts.handle_actions(["options_right"])
    assert settings.hd_graphics is True
    opts.update(0.0)
    assert "NEEDS GPU" in opts.widget.options[HD_ROW]

    monkeypatch.setattr(gpu_renderer, "active", lambda: True)
    opts.handle_actions(["options_right"])
    assert settings.hd_graphics is False
    opts.update(0.0)
    assert "OFF" in opts.widget.options[HD_ROW]
    opts.handle_actions(["options_left"])
    assert settings.hd_graphics is True


def test_the_software_renderer_ignores_the_option(monkeypatch: pytest.MonkeyPatch) -> None:
    from game import Game
    from scripts.renderer import Renderer

    monkeypatch.setattr(settings, "_hd_graphics", True)
    game = Game(fullscreen=False, level=0)
    Renderer(show_perf=False).render(game, pygame.Surface((1280, 720)), clean=True)
    assert game.tilemap._render_chunks
    assert all(len(key) == 2 for key in game.tilemap._render_chunks)


def test_the_option_is_saved(tmp_path) -> None:
    path = str(tmp_path / "settings.json")
    first = Settings()
    first.SETTINGS_FILE = path
    first.hd_graphics = not first.hd_graphics
    first.flush()
    second = Settings()
    second.SETTINGS_FILE = path
    assert second.hd_graphics != first.hd_graphics
    second.load_settings()
    assert second.hd_graphics == first.hd_graphics
