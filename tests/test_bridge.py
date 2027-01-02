"""The stone bridge of Broken Bridge: its pictures fit the road, the piers and the gaps."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pytest

from scripts import shrine
from scripts.background_arch import CHUNK_TILES, BackgroundArchSystem
from scripts.decor import plan_for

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


def test_the_road_stands_on_the_sky_islands_own_pillars(tilemap):
    """No painted doorways: what the game builds everywhere stands under the piers."""
    arch = BackgroundArchSystem(tilemap, world="sky")
    pillars = {
        f.tx0 for cx in range(-5, 6) for cy in (-1, 0) for f in arch.chunk_features(cx, cy) if f.kind == "pillar_full"
    }
    assert len([p for p in (-46, -18, -4, 24, 38, 52, 66) if any(abs(p - x) <= 2 for x in pillars)]) >= 5


def test_the_bridge_is_overgrown(tilemap):
    """Trees and grass on the road, as many plants as on any sky island."""
    plan = plan_for(tilemap, "sky")
    chunks = [(cx, cy) for cx in range(-5, 6) for cy in range(-2, 1)]
    trees = [p for c in chunks for p in plan.chunk(*c) if p.kind == "tree"]
    on_the_road = [i for c in chunks for i in plan.foliage(*c) if i.ty == ROAD and not i.hang]
    assert len([t for t in trees if t.ty == ROAD]) >= 3
    assert len(on_the_road) >= 30
