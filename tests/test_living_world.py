"""Unit tests for reactive foliage (scripts/foliage.py) and background
architecture (scripts/background_arch.py)."""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import Dict, Optional, Tuple

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("NINJA_GAME_TESTING", "1")

import pygame
import pytest

from game import Game
from scripts.background_arch import BLOCK_TILES, BackgroundArchSystem
from scripts.foliage import FLOW_LEFT, FLOW_RIGHT, FoliageSystem
from scripts.rng_service import RNGService
from scripts.tilemap import PHYSICS_TILES

BIOMES = ("sky", "desert", "mars", "lagoon", "deep", "cave")


@pytest.fixture(scope="module", autouse=True)
def pygame_init():
    pygame.init()
    yield


class _MiniTilemap:
    """Lightweight synthetic tilemap matching Tilemap's read-only render surface."""

    def __init__(self, tile_size: int = 16) -> None:
        self.tile_size = tile_size
        self.tilemap: Dict[str, dict] = {}
        self.water: Dict[Tuple[int, int], int] = {}

    def put(self, tx: int, ty: int, kind: str, variant: int = 1) -> None:
        self.tilemap[f"{tx};{ty}"] = {"type": kind, "variant": variant, "pos": [tx, ty]}

    def put_row(self, tx0: int, tx1: int, ty: int, kind: str) -> None:
        for tx in range(tx0, tx1 + 1):
            self.put(tx, ty, kind)

    def put_water_box(self, tx0: int, tx1: int, ty0: int, ty1: int, flow: int = 0) -> None:
        for ty in range(ty0, ty1 + 1):
            for tx in range(tx0, tx1 + 1):
                self.water[(tx, ty)] = flow

    def solid_type(self, tx: int, ty: int) -> Optional[str]:
        t = self.tilemap.get(f"{tx};{ty}", {}).get("type")
        return t if t in PHYSICS_TILES else None


class _DummyEntity:
    def __init__(self, x: float, y: float, vx: float = 0.0, vy: float = 0.0, w: int = 8, h: int = 15) -> None:
        self.pos = [x, y]
        self.size = (w, h)
        self.velocity = [vx, vy]
        self.alive = True
        self.lives = 3

    def rect(self) -> pygame.Rect:
        return pygame.Rect(int(self.pos[0]), int(self.pos[1]), self.size[0], self.size[1])


def _count_opaque(surf: pygame.Surface) -> int:
    w, h = surf.get_size()
    count = 0
    for y in range(0, h, 2):
        for x in range(0, w, 2):
            if surf.get_at((x, y)).a > 0:
                count += 1
    return count


# ---------------------------------------------------------------------------
# FoliageSystem tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("world", BIOMES)
def test_foliage_deterministic_across_biomes_and_never_touches_rng(world: str):
    tm = _MiniTilemap()
    tm.put_row(0, 24, 10, "grass")
    tm.put_row(0, 24, 14, "sand")
    tm.put_row(0, 24, 18, "stone")
    tm.put_row(0, 24, 22, "mars")
    tm.put_row(26, 42, 16, "reef")
    tm.put_water_box(26, 42, 12, 15, flow=0)

    RNGService.get().seed(777)
    rng_before = RNGService.get().get_state()

    f1 = FoliageSystem(tm, world=world)
    f2 = FoliageSystem(tm, world=world)

    items1 = f1.visible_items((0.0, 0.0), margin=400)
    items2 = f2.visible_items((0.0, 0.0), margin=400)
    assert items1, f"expected foliage items in biome {world}"
    sig1 = [(i.tx, i.ty, i.kind, i.variant, i.wx, i.wy, i.height) for i in items1]
    sig2 = [(i.tx, i.ty, i.kind, i.variant, i.wx, i.wy, i.height) for i in items2]
    assert sig1 == sig2

    # Render onto SRCALPHA surface and verify non-empty pixels
    surf = pygame.Surface((640, 360), pygame.SRCALPHA)
    f1.render(surf, (0, 0))
    assert _count_opaque(surf) > 20

    # Verify update + render never perturb RNGService
    game = SimpleNamespace(scroll=[0.0, 0.0], players=[], enemies=[], projectiles=[])
    for _ in range(10):
        f1.update(game)
    f1.render(surf, (0, 0))
    assert RNGService.get().get_state() == rng_before


def test_foliage_dry_grass_and_submerged_kelp_placement_and_blocking():
    tm = _MiniTilemap()
    # Open grass strip (tiles 0..19)
    tm.put_row(0, 19, 10, "grass")
    # Solid-blocked grass strip (tiles 0..19 have solid stone directly above)
    tm.put_row(0, 19, 14, "grass")
    tm.put_row(0, 19, 13, "stone")
    # Spike-blocked grass tiles (tiles 22..26 have spikes above)
    tm.put_row(22, 26, 10, "grass")
    for tx in range(22, 27):
        tm.put(tx, 9, "spike")

    # Submerged reef with 2+ open water cells above -> tall kelp + sea-grass
    tm.put_row(0, 19, 22, "reef")
    tm.put_water_box(0, 19, 19, 21, flow=FLOW_RIGHT)

    # Submerged stone with only 1 open water cell above (ceiling at ty=25) -> sea-grass only (no tall kelp)
    tm.put_row(0, 19, 27, "stone")
    tm.put_row(0, 19, 25, "stone")
    tm.put_water_box(0, 19, 26, 26, flow=FLOW_LEFT)

    fs = FoliageSystem(tm, world="lagoon")
    items = fs.visible_items((0.0, 0.0), margin=600)

    grass_items = [i for i in items if i.ty == 10 and 0 <= i.tx <= 19 and not i.hang]
    assert len(grass_items) >= 8, "open grass strip should have lush (~55-65%) coverage"
    assert all(i.kind in ("grass", "bush") and not i.underwater for i in grass_items)

    # Zero foliage on solid-blocked grass (ty=14) or spike-blocked grass (ty=10, tx 22..26)
    # (vines and ivy hang beneath and beside them: not on them)
    assert not [i for i in items if i.ty == 14 and not i.hang]
    assert not [i for i in items if i.ty == 10 and 22 <= i.tx <= 26 and not i.hang]

    # Deep submerged reef (ty=22) spawns kelp & sea-grass with right current flow
    reef_items = [i for i in items if i.ty == 22 and not i.hang]
    assert reef_items
    assert any(i.kind == "kelp" for i in reef_items)
    assert all(i.underwater and i.flow == FLOW_RIGHT for i in reef_items)

    # Shallow 1-tile submerged stone (ty=27) never spawns tall kelp that would poke into ceiling
    shallow_items = [i for i in items if i.ty == 27 and not i.hang]
    assert shallow_items
    assert not [i for i in shallow_items if i.kind == "kelp"]
    assert all(i.kind in ("seagrass", "sea") and i.flow == FLOW_LEFT for i in shallow_items)


def test_foliage_reacts_to_moving_player_enemy_and_returns_to_rest():
    tm = _MiniTilemap()
    tm.put_row(0, 20, 10, "grass")

    fs = FoliageSystem(tm, world="sky")
    items = fs.visible_items((0.0, 0.0), margin=200)
    assert items
    target = items[len(items) // 2]

    # Sweep a fast right-moving player directly through the tuft
    player = _DummyEntity(target.wx - 4.0, target.wy - 14.0, vx=3.5, vy=0.0)
    game = SimpleNamespace(scroll=[0.0, 0.0], players=[player], enemies=[], projectiles=[])

    for _ in range(5):
        fs.update(game)
    peak_bend = target.bend
    assert peak_bend > 0.35, f"expected strong positive bend when player dashes right, got {peak_bend}"

    # Move player far away and let spring settle back toward ambient wind
    player.pos = [500.0, 500.0]
    for _ in range(45):
        fs.update(game)
    assert abs(target.bend) < abs(peak_bend), "tuft should rebound back toward rest after player leaves"

    # Enemy moving left pushes tuft negative
    enemy = _DummyEntity(target.wx - 4.0, target.wy - 14.0, vx=-3.0, vy=0.0)
    game.enemies = [enemy]
    for _ in range(6):
        fs.update(game)
    assert target.bend < -0.25, f"expected negative bend when enemy moves left, got {target.bend}"

    # Let tuft settle, then sweep a projectile through it
    game.enemies = []
    for _ in range(45):
        fs.update(game)
    before_proj = target.bend
    game.projectiles = [{"pos": [target.wx, target.wy - 4.0], "vel": [6.0, 0.0]}]
    for _ in range(4):
        fs.update(game)
    assert target.bend > before_proj + 0.15, "projectile should whip grass in its travel direction"


def test_foliage_current_flow_biases_kelp_direction():
    tm = _MiniTilemap()
    tm.put_row(0, 15, 10, "reef")
    tm.put_water_box(0, 15, 7, 9, flow=FLOW_RIGHT)
    tm.put_row(0, 15, 16, "reef")
    tm.put_water_box(0, 15, 13, 15, flow=FLOW_LEFT)

    fs = FoliageSystem(tm, world="deep")
    game = SimpleNamespace(scroll=[0.0, 0.0], players=[], enemies=[], projectiles=[])
    for _ in range(40):
        fs.update(game)

    items = fs.visible_items((0.0, 0.0), margin=300)
    right_kelp = [i for i in items if i.ty == 10]
    left_kelp = [i for i in items if i.ty == 16]
    assert right_kelp and left_kelp
    assert sum(i.bend for i in right_kelp) / len(right_kelp) > 0.2
    assert sum(i.bend for i in left_kelp) / len(left_kelp) < -0.2


def test_foliage_stale_invalidation():
    tm = _MiniTilemap()
    tm.put_row(0, 8, 5, "grass")
    fs = FoliageSystem(tm, world="sky")
    assert not fs.stale(tm, "sky")
    assert fs.stale(tm, "cave")
    tm.put(9, 5, "grass")
    assert fs.stale(tm, "sky")
    fs2 = FoliageSystem(tm, world="sky")
    assert not fs2.stale(tm, "sky")
    tm.water[(1, 4)] = 0
    assert fs2.stale(tm, "sky")


# ---------------------------------------------------------------------------
# BackgroundArchSystem tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("world", BIOMES)
def test_background_arch_deterministic_across_biomes_and_never_touches_rng(world: str):
    tm = _MiniTilemap()
    # Ceiling & floor chamber (span = 5 tiles -> full-height pillars + ruin walls)
    tm.put_row(0, 30, 4, "stone")
    tm.put_row(0, 30, 9, "stone")
    # Second open-top platform below with empty void underneath -> ruin walls + broken hanging columns
    tm.put_row(0, 30, 14, "grass")

    RNGService.get().seed(999)
    rng_before = RNGService.get().get_state()

    a1 = BackgroundArchSystem(tm, world=world)
    a2 = BackgroundArchSystem(tm, world=world)

    f1 = a1.chunk_features(0, 0) + a1.chunk_features(1, 0)
    f2 = a2.chunk_features(0, 0) + a2.chunk_features(1, 0)
    assert f1 == f2
    assert f1, f"expected architecture features in biome {world}"

    s1 = pygame.Surface((640, 360), pygame.SRCALPHA)
    s2 = pygame.Surface((640, 360), pygame.SRCALPHA)
    a1.render(s1, (0, 0))
    a2.render(s2, (0, 0))
    assert _count_opaque(s1) > 80
    assert pygame.image.tobytes(s1, "RGBA") == pygame.image.tobytes(s2, "RGBA")
    assert RNGService.get().get_state() == rng_before


def test_background_arch_anchoring_invariants_and_no_floating_structures():
    tm = _MiniTilemap()
    # Chamber with ceiling at ty=3 and floor at ty=8 (gap=5 tiles)
    tm.put_row(0, 28, 3, "stone")
    tm.put_row(0, 28, 8, "stone")
    # Floating platform at ty=13 with open void underneath
    tm.put_row(0, 28, 13, "grass")

    arch = BackgroundArchSystem(tm, world="sky")
    features = arch.chunk_features(0, 0) + arch.chunk_features(1, 0)

    full_pillars = [f for f in features if f.kind == "pillar_full"]
    walls = [f for f in features if f.kind in ("ruin_wall", "arch", "torii", "bulkhead", "wall", "fence", "banner")]
    assert full_pillars, "expected ceiling-to-floor pillars between ty=3 and ty=8"
    assert walls, "expected ruin walls / arches / torii behind wide platforms"

    for feat in features:
        if feat.kind == "pillar_full":
            assert tm.solid_type(feat.tx0, feat.ty_top) is not None
            assert tm.solid_type(feat.tx0, feat.ty_bot) is not None
            for ty in range(feat.ty_top + 1, feat.ty_bot):
                assert tm.solid_type(feat.tx0, ty) is None
        elif feat.kind == "pillar_broken":
            assert tm.solid_type(feat.tx0, feat.ty_top) is not None
            assert tm.solid_type(feat.tx0, feat.ty_top + 1) is None
        else:
            # Every column of a ruin wall / arch / torii must rest on a solid open-top tile
            for tx in range(feat.tx0, feat.tx1 + 1):
                assert tm.solid_type(tx, feat.ty_bot) is not None
                assert tm.solid_type(tx, feat.ty_bot - 1) is None


@pytest.mark.parametrize("world", BIOMES)
def test_nothing_stands_on_or_hangs_from_a_block(world):
    """Blocks are hit, shoot fire or crumble away: a pillar on one looks like a mistake."""
    for kind in sorted(BLOCK_TILES):
        assert kind in PHYSICS_TILES
        tm = _MiniTilemap()
        tm.put_row(0, 47, 3, "stone")
        tm.put_row(0, 47, 8, kind)
        tm.put_row(0, 47, 14, "stone")
        arch = BackgroundArchSystem(tm, world=world)
        features = [f for cx in range(3) for f in arch.chunk_features(cx, 0)]
        assert features
        for f in features:
            columns = range(f.tx0, f.tx1 + 1)
            if f.kind.startswith("pillar"):
                assert tm.solid_type(f.tx0, f.ty_top) == "stone"
            if f.kind != "pillar_broken":
                assert {tm.solid_type(tx, f.ty_bot) for tx in columns} == {"stone"}, f


@pytest.mark.parametrize("world", BIOMES)
def test_no_pillar_stands_in_an_archway(world):
    tm = _MiniTilemap()
    for floor in range(8, 128, 8):
        tm.put_row(0, 63, floor - 6, "stone")
        tm.put_row(0, 63, floor, "stone")
    arch = BackgroundArchSystem(tm, world=world)
    features = [f for cx in range(4) for cy in range(8) for f in arch.chunk_features(cx, cy)]
    pillars = [f for f in features if f.kind.startswith("pillar")]
    ways = [f for f in features if f.kind in ("arch", "torii")]
    assert pillars and ways
    for way in ways:
        for p in pillars:
            assert not (way.tx0 <= p.tx0 <= way.tx1 and p.ty_top < way.ty_bot and p.ty_bot > way.ty_top), (way, p)


def test_background_arch_empty_chunk_caching_and_invalidation():
    tm = _MiniTilemap()
    # Place platforms only inside chunk (0, 0); chunk (5, 5) is completely empty
    tm.put_row(1, 14, 3, "stone")
    tm.put_row(1, 14, 7, "stone")

    arch = BackgroundArchSystem(tm, world="cave")
    assert arch.get_chunk(5, 5) is None
    assert (5, 5) in arch._chunks and arch._chunks[(5, 5)] is None

    entry_a = arch.get_chunk(0, 0)
    entry_b = arch.get_chunk(0, 0)
    assert entry_a is not None
    assert entry_a[0] is entry_b[0], "chunk surface should be reused from cache"

    # Empty map produces zero pixels and None chunks
    empty_tm = _MiniTilemap()
    empty_arch = BackgroundArchSystem(empty_tm, world="desert")
    surf = pygame.Surface((320, 180), pygame.SRCALPHA)
    empty_arch.render(surf, (0, 0))
    assert _count_opaque(surf) == 0
    assert empty_arch.get_chunk(0, 0) is None

    # Stale invalidation checks
    assert not arch.stale(tm, "cave")
    assert arch.stale(tm, "sky")
    assert arch.stale(empty_tm, "cave")
    tm.put(2, 10, "stone")
    assert arch.stale(tm, "cave")


@pytest.mark.parametrize(
    ("level", "world"),
    [
        (1, "sky"),
        (10, "cave"),
        (21, "lagoon"),
        (26, "desert"),
        (31, "mars"),
        (36, "deep"),
    ],
)
def test_real_campaign_levels_populate_foliage_and_arch_without_touching_rng(level: int, world: str):
    g = Game(fullscreen=False, level=level)
    RNGService.get().seed(2026)
    rng_state = RNGService.get().get_state()

    foliage = FoliageSystem(g.tilemap, world=world)
    arch = BackgroundArchSystem(g.tilemap, world=world)

    xs = [t["pos"][0] for t in g.tilemap.tilemap.values()]
    ys = [t["pos"][1] for t in g.tilemap.tilemap.values()]
    cx0, cx1 = min(xs) // 16, max(xs) // 16
    cy0, cy1 = min(ys) // 16, max(ys) // 16

    all_foliage = [
        item for cy in range(cy0, cy1 + 1) for cx in range(cx0, cx1 + 1) for item in foliage._get_chunk(cx, cy)
    ]
    all_arch = [
        feat for cy in range(cy0, cy1 + 1) for cx in range(cx0, cx1 + 1) for feat in arch.chunk_features(cx, cy)
    ]
    assert all_foliage, f"level {level} ({world}) should populate foliage"
    assert all_arch, f"level {level} ({world}) should populate background architecture"

    # Frame a real foliage item and a real architecture feature and confirm non-empty SRCALPHA rendering
    sample_f = all_foliage[len(all_foliage) // 2]
    ox_f, oy_f = int(sample_f.wx - 320), int(sample_f.wy - 180)
    g.scroll = [float(ox_f), float(oy_f)]
    for _ in range(5):
        foliage.update(g)
    surf_f = pygame.Surface((640, 360), pygame.SRCALPHA)
    foliage.render(surf_f, (ox_f, oy_f))
    assert _count_opaque(surf_f) > 0

    sample_a = all_arch[len(all_arch) // 2]
    ox_a = sample_a.tx0 * g.tilemap.tile_size - 320
    oy_a = sample_a.ty_bot * g.tilemap.tile_size - 180
    surf_a = pygame.Surface((640, 360), pygame.SRCALPHA)
    arch.render(surf_a, (ox_a, oy_a))
    assert _count_opaque(surf_a) > 0

    assert RNGService.get().get_state() == rng_state


def test_background_arch_opaque_solid_pixels_and_distinct_biome_art():
    """Solid background architecture renders at full opacity (no ghostly cloud
    bleed-through) and produces distinct silhouettes/art across all six biomes."""
    tm = _MiniTilemap()
    tm.put_row(0, 34, 4, "stone")
    tm.put_row(0, 34, 9, "stone")
    tm.put_row(0, 34, 15, "grass")

    renders: Dict[str, bytes] = {}
    for world in BIOMES:
        arch = BackgroundArchSystem(tm, world=world)
        surf = pygame.Surface((560, 280), pygame.SRCALPHA)
        arch.render(surf, (0, 0))
        raw = pygame.image.tobytes(surf, "RGBA")
        renders[world] = raw
        # Every drawn pixel is fully opaque (alpha 255) or completely transparent (alpha 0)
        alphas = set(raw[3::4])
        assert alphas.issubset({0, 255}), f"unexpected translucent pixels in {world}: {alphas}"
        assert 255 in alphas, f"expected opaque architecture pixels in {world}"

    # Every pair of biomes produces distinct rendered artwork
    assert len(set(renders.values())) == len(BIOMES)


def test_background_arch_chunk_boundary_stitching_is_seamless():
    """Pillars and ruin walls crossing the x=16 chunk seam stitch seamlessly
    with no missing columns or clipped edges."""
    tm = _MiniTilemap()
    # Continuous ceiling & floor spanning across the chunk seam at tx=16
    tm.put_row(8, 24, 3, "stone")
    tm.put_row(8, 24, 9, "stone")

    arch = BackgroundArchSystem(tm, world="sky")
    surf = pygame.Surface((320, 200), pygame.SRCALPHA)
    # Render a viewport centered right on the chunk seam (wx = 16 * 16 = 256)
    arch.render(surf, (128, 0))

    # Confirm both chunks (0, 0) and (1, 0) are cached and non-empty
    assert arch.get_chunk(0, 0) is not None
    assert arch.get_chunk(1, 0) is not None
    assert _count_opaque(surf) > 40
