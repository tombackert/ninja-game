"""The dragon ship of Sunken Galleon: pictures as large as a ship behind the level's tiles."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame
import pytest

from scripts import shrine
from scripts.background_arch import CHUNK_TILES, BackgroundArchSystem
from tools.worlds import mapfile

LEVEL = 23


@pytest.fixture(scope="module")
def tilemap():
    os.environ["NINJA_GAME_TESTING"] = "1"
    from game import Game

    return Game(fullscreen=False, level=LEVEL).tilemap


def test_every_piece_fills_its_place(tilemap):
    pieces = {sprite: (x, ground) for sprite, x, ground in tilemap.scenery}
    assert set(pieces) == {f"galleon/{name}" for name in ("bow", "stern", "rig", "mizzen", "jib", "head")}
    for sprite, (x, ground) in pieces.items():
        w, h = shrine.size(sprite)
        assert w % 32 == 16 and h % 16 == 1, f"{sprite} does not sit on the tiles"
        assert tilemap.solid_type(x, ground) is not None


def test_the_far_side_of_the_hull_shows_in_every_room(tilemap):
    """Over more than one chunk of the background, each of which bakes its part."""
    arch = BackgroundArchSystem(tilemap, world="lagoon")
    for room, (tx, ty) in {
        "the bow's gun deck": (20, 23),
        "the hold": (74, 40),
        "the gun deck": (80, 15),
        "the great cabin": (90, 3),
        "the captain's cabin": (95, -8),
    }.items():
        surf, wx, wy = arch.get_chunk(tx // CHUNK_TILES, ty // CHUNK_TILES)
        assert tilemap.solid_type(tx, ty) is None
        assert surf.get_at((tx * 16 + 8 - wx, ty * 16 + 8 - wy)).a == 255, room


def test_no_ruins_stand_in_the_ship(tilemap):
    arch = BackgroundArchSystem(tilemap, world="lagoon")
    for cx in range(7):
        for cy in range(-2, 3):
            for feature in arch.chunk_features(cx, cy):
                assert not tilemap.is_bare(feature.tx0, feature.ty_top + 1), feature


def test_trapped_air_is_never_far():
    """A swimmer has 12 seconds. The planned run never uses more than seven of them."""
    from tools.worlds.craft import states_of
    from tools.worlds.route import load_plan

    level = mapfile.MapLevel.load(LEVEL)
    under, longest = 0, 0
    for x, y, *_ in states_of(level, load_plan(LEVEL)["frame_list"]):
        under = under + 1 if (int(x + 4) // 16, int(y + 2) // 16) in level.water else 0
        longest = max(longest, under)
    assert 60 < longest < 7 * 60


def teardown_module():
    pygame.display.quit()
