"""Level starts: the light is built quickly but looks the same, and the
garbage collector stays out of gameplay."""

import gc
import math
import weakref

import pygame
import pytest

from game import Game
from scripts import atmosphere
from scripts.heap import frozen_heap


@pytest.fixture(autouse=True)
def heap():
    yield
    gc.enable()
    gc.unfreeze()


def plain_glow(color, strength, inner, outer):
    """The light pool, every cell of its grid worked out on its own."""
    w, h, step = 2 * atmosphere.VIEW_W + 2, 2 * atmosphere.VIEW_H + 2, 8
    cw, ch = w // step + 2, h // step + 2
    small = pygame.Surface((cw, ch), depth=32)
    for gy in range(ch):
        for gx in range(cw):
            d = math.hypot(gx * step - w / 2, gy * step - h / 2)
            a = strength / 255 * atmosphere._smoothstep(inner, outer, d)
            small.set_at((gx, gy), tuple(round(255 + (c - 255) * a) for c in color))
    return pygame.transform.smoothscale(small, (cw * step, ch * step)).subsurface((0, 0, w, h))


@pytest.mark.parametrize("world", [name for name, spec in atmosphere.WORLDS.items() if spec.get("light")])
@pytest.mark.parametrize("zoom", [1.0, 0.75, 0.5])
def test_light_pool_keeps_its_pixels(world, zoom):
    light = atmosphere.WORLDS[world]["light"]
    args = light["color"], light["strength"], round(light["inner"] * zoom), round(light["outer"] * zoom)
    got, want = atmosphere.glow_light(*args), plain_glow(*args)
    assert got.get_size() == want.get_size()
    assert pygame.image.tobytes(got, "RGB") == pygame.image.tobytes(want, "RGB")


def test_level_is_left_out_of_collections():
    game = Game()
    game.load_level(1)
    assert gc.isenabled()
    assert gc.get_freeze_count() > len(game.tilemap.tilemap)
    # Nothing but what came after the load is left to look at
    assert len(gc.get_objects()) < 5000


def test_respawn_keeps_the_heap_as_it_is():
    game = Game()
    game.load_level(1)
    frozen = gc.get_freeze_count()
    game.load_level(1, respawn=True)
    assert gc.isenabled()
    assert abs(gc.get_freeze_count() - frozen) < 1000


class Node:
    pass


def test_next_load_collects_frozen_garbage():
    with frozen_heap():
        node = Node()
        node.itself = node
    gone = weakref.ref(node)
    del node
    gc.collect()
    assert gone() is not None  # Frozen
    with frozen_heap():
        assert gone() is None


def test_collector_comes_back_after_a_failed_load():
    with pytest.raises(ValueError):
        with frozen_heap():
            assert not gc.isenabled()
            raise ValueError
    assert gc.isenabled()


def test_collector_stays_off_if_it_was_off():
    gc.disable()
    with frozen_heap():
        pass
    assert not gc.isenabled()
