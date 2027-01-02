"""The stone bridge of Broken Bridge: its pictures fit the road, the piers and the gaps."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pytest

from scripts import shrine
from scripts.background_arch import CHUNK_TILES, BackgroundArchSystem

LEVEL, ROAD = 2, -12


@pytest.fixture(scope="module")
def tilemap():
    os.environ["NINJA_GAME_TESTING"] = "1"
    from game import Game

    return Game(fullscreen=False, level=LEVEL).tilemap


def painted(arch: BackgroundArchSystem, tx: int, ty: int) -> bool:
    surf, wx, wy = arch.get_chunk(tx // CHUNK_TILES, ty // CHUNK_TILES)
    return surf is not None and surf.get_at((tx * 16 + 8 - wx, ty * 16 + 8 - wy)).a == 255


def test_every_piece_fills_its_place(tilemap):
    assert {sprite.split("/")[0] for sprite, _, _ in tilemap.scenery} == {"bridge"}
    for sprite, x, ground in tilemap.scenery:
        w, h = shrine.size(sprite)
        assert w % 32 == 16 and h % 16 == 1, f"{sprite} does not sit on the tiles"
        assert tilemap.solid_type(x, ground) is not None


def test_the_railing_stands_only_where_the_road_is_whole(tilemap):
    """A railing over a gap would promise ground that is not there."""
    rails = [x for sprite, x, _ in tilemap.scenery if sprite in ("bridge/rail", "bridge/stub")]
    assert len(rails) > 15
    for x in rails:
        for tx in (x - 1, x, x + 1):
            assert tilemap.solid_type(tx, ROAD) not in (None, "crumble"), f"railing over a gap at {tx}"


def test_the_far_side_is_broken_where_the_road_is(tilemap):
    arch = BackgroundArchSystem(tilemap, world="sky")
    for gap in (-26, 12, 59):
        assert tilemap.solid_type(gap, ROAD) is None
        assert not painted(arch, gap, ROAD) and not painted(arch, gap, ROAD + 1), gap
    for doorway in (-46, -18, -4, 24, 38, 52, 66):
        assert tilemap.solid_type(doorway, -3) is None
        assert painted(arch, doorway, -3), doorway
