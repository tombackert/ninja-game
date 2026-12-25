import os

import pygame
import pytest

from scripts.ui import UI

# Initialize pygame for image operations (headless)
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
pygame.init()


@pytest.fixture
def image_path(tmp_path):
    """A picture of this test's own: parallel tests must not share (and delete) one."""
    surf = pygame.Surface((10, 10))
    surf.fill((255, 0, 0))
    path = str(tmp_path / "image.png")
    pygame.image.save(surf, path)
    return path


def test_render_ui_img_uses_cache(monkeypatch, image_path):
    UI.clear_image_cache()
    load_calls = {"count": 0}

    original_load = pygame.image.load

    def fake_load(path):  # track invocations
        load_calls["count"] += 1
        return original_load(path)

    monkeypatch.setattr(pygame.image, "load", fake_load)

    display = pygame.Surface((100, 100))
    # First call loads from disk
    UI.render_ui_img(display, image_path, 50, 50, scale=2)
    # Second call should hit cache (no new load)
    UI.render_ui_img(display, image_path, 60, 60, scale=2)

    assert load_calls["count"] == 1, "Image should be loaded only once due to caching"


def test_cache_distinguishes_scale(monkeypatch, image_path):
    UI.clear_image_cache()
    load_calls = {"count": 0}
    original_load = pygame.image.load

    def fake_load(path):
        load_calls["count"] += 1
        return original_load(path)

    monkeypatch.setattr(pygame.image, "load", fake_load)

    display = pygame.Surface((100, 100))
    UI.render_ui_img(display, image_path, 10, 10, scale=1)
    UI.render_ui_img(display, image_path, 20, 20, scale=2)
    # Two different scale variants should each trigger a base load once
    # (still 1 underlying disk read per variant)
    assert load_calls["count"] == 2
