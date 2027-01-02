"""The dragon ship of Sunken Galleon: pictures as large as a ship behind the level's tiles."""

from __future__ import annotations

import json
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame
import pytest

from scripts import shrine
from scripts.background_arch import CHUNK_TILES, BackgroundArchSystem
from scripts.decor import plan_for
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


def test_the_sea_grows_in_the_ship(tilemap):
    """The hull's far side is a picture, and no reason for the kelp to keep away."""
    plan = plan_for(tilemap, "lagoon")
    plants = [i for cx in range(4) for cy in range(3) for i in plan.foliage(cx, cy) if i.underwater or i.hang]
    assert len([i for i in plants if 8 <= i.ty <= 46]) >= 120


def test_who_falls_off_the_last_yard_gets_up_again(tilemap):
    """A hoist from the poop to the topsail yard, and planks from the sea to the stern gallery."""
    jump = 3  # tiles a ninja jumps up
    with open(f"data/maps/{LEVEL}.json", encoding="utf-8") as f:
        objects = json.load(f)["objects"]
    (hoist,) = [o for o in objects if o["type"] == "moving_platform"]
    (x, foot), top = hoist["pos"], hoist["pos"][1] + hoist["dy"]
    assert tilemap.solid_type(x + hoist["width"], foot) is not None, "it starts level with the poop, right beside it"
    yard = -26
    assert tilemap.solid_type(70, yard) is not None and top - yard <= jump
    steps = [(117, -2), (115, -5), (113, -8)]
    assert all(tilemap.solid_type(*s) is not None for s in steps)
    assert all(a[1] - b[1] <= jump for a, b in zip([(0, 0), *steps], steps))


def teardown_module():
    pygame.display.quit()
