"""Pictures made for one size of the window go when nobody asks for that size any more."""

import pygame

from scripts import renderer, upscale
from scripts.atmosphere import Atmosphere, vignette
from scripts.size_cache import SIZES, SizeCache


def test_it_keeps_what_was_made_for_the_last_sizes():
    cache = SizeCache()
    for n in range(SIZES):
        cache.at((n, 9))["picture"] = n
    assert cache.at((0, 9))["picture"] == 0  # (and is the newest again)
    cache.at((100, 9))["picture"] = 100
    assert cache.at((1, 9)) == {}, "the oldest had to go"
    assert cache.at((0, 9))["picture"] == 0


def test_all_that_is_made_for_a_size_stays_together():
    """Every world has its own pictures for the window: none pushes out another's."""
    cache = SizeCache()
    for world in range(50):
        cache.at((1920, 1080))[world] = world
    assert len(cache.at([1920, 1080])) == 50


def test_a_window_pulled_to_many_sizes_leaves_no_pictures_behind():
    world = pygame.Surface((64, 36))
    atmosphere = Atmosphere("background-desert.png")
    atmosphere.render_back(pygame.Surface((640, 360)), (0, 0))
    for n in range(20):
        size = (160 + n, 90 + n)
        frame = renderer._frame_buffer(size)
        assert frame.get_size() == size and renderer._frame_buffer(size) is frame
        assert renderer._scaled_world_buffer(size, world).get_size() == size
        assert upscale.row_scaler(world, size) is upscale.row_scaler(world, size)
        assert vignette(size, 0.4) is vignette(size, 0.4)
        atmosphere.render_layers(frame, (0, 0))
    for cache in (
        renderer._FRAMES,
        renderer._SCALED_WORLDS,
        upscale._scalers,
        Atmosphere._scaled_cache,
    ):
        assert 0 < len(cache) <= SIZES
