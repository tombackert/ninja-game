"""The software renderer's shortcuts draw the same picture as the plain way."""

import random

import pygame
import pytest

from scripts import renderer as renderer_mod
from scripts.renderer import Renderer
from scripts.rng_service import RNGService
from scripts.state_manager import GameState
from scripts.upscale import row_scaler


def noise(size, flags, seed=1):
    rng = random.Random(seed)
    surf = pygame.Surface(size, flags, 32)
    for _ in range(1500):
        color = [rng.randrange(256) for _ in range(3)] + [rng.choice((0, 1, 90, 255))]
        rect = (rng.randrange(size[0]), rng.randrange(size[1]), rng.randrange(1, 9), rng.randrange(1, 9))
        surf.fill(color, rect)
    return surf


@pytest.mark.parametrize("flags", [0, pygame.SRCALPHA])
@pytest.mark.parametrize("src, size", [((481, 271), (1283, 723)), ((641, 361), (1282, 722)), ((321, 181), (1284, 724))])
def test_rows_match_a_plain_scale(src, size, flags):
    level = noise(src, flags)
    want = pygame.transform.scale(level, size)
    got = pygame.Surface(size, flags, level)
    row_scaler(level, size).draw(level, got)
    assert pygame.image.tobytes(got, "RGBA") == pygame.image.tobytes(want, "RGBA")


def test_offset_moves_the_whole_level():
    level = noise((481, 271), 0)
    want, got = pygame.Surface((1280, 720)), pygame.Surface((1280, 720))
    want.blit(pygame.transform.scale(level, (1283, 723)), (-2, -1))
    row_scaler(level, (1283, 723)).draw(level, got, (-2, -1))
    assert pygame.image.tobytes(got, "RGB") == pygame.image.tobytes(want, "RGB")


def pictures(monkeypatch, level, window):
    """A shaken run drawn onto a surface that is, or is not, the window."""
    random.seed(3)
    RNGService.get().seed(3)
    target = pygame.Surface((1280, 720), 0, 32)
    monkeypatch.setattr(renderer_mod.pygame.display, "get_surface", lambda: target if window else None)
    state = GameState(level=level)
    game, renderer = state.game, Renderer()
    out = []
    for i in range(12):
        if i in (3, 8):
            game.screenshake = 16
        state.update(1 / 60)
        renderer.render(game, target)
        out.append(pygame.image.tobytes(target, "RGB"))
    return out


@pytest.mark.parametrize("level", [0, 9])
def test_drawing_into_the_window_looks_the_same(monkeypatch, level):
    via_buffer = pictures(monkeypatch, level, window=False)
    in_window = pictures(monkeypatch, level, window=True)
    assert in_window == via_buffer
    assert len(set(in_window)) > 6
