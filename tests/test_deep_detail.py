"""Strata and multi-tile features in deep ground (scripts/deep_detail.py, tools/gen_deep_detail.py)."""

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame  # noqa: E402

from scripts import deep_detail as dd  # noqa: E402
from scripts.dressing import Dresser  # noqa: E402
from scripts.tilemap import PHYSICS_TILES, Tilemap  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEEP = os.path.join(ROOT, "data", "images", "deep")
KEY = (0, 0, 0)


def _grid(x0, y0, x1, y1, kind="sand"):
    """A solid block: variant 8 inside, an edge variant on its rim (as autotiling leaves it)."""
    return {
        (x, y): {"type": kind, "variant": 8 if x0 < x < x1 and y0 < y < y1 else 1, "pos": [x, y]}
        for x in range(x0, x1 + 1)
        for y in range(y0, y1 + 1)
    }


def _planner(grid):
    tilemap = {f"{x};{y}": t for (x, y), t in grid.items()}
    dresser = Dresser(tilemap, PHYSICS_TILES, tile_grid=grid, solid_tiles=grid)
    return dd.DeepPlanner(dresser, grid), dresser


def _features(planner, grid):
    """Every planned feature (variant, index, x0, y0, kind), each once."""
    for x, y in grid:
        planner.get(x, y, grid[(x, y)]["type"]) if grid[(x, y)]["variant"] == 8 else None
    return {plan + (key[2],) for key, plan in planner._cells.items() if plan is not None}


def setup_module():
    pygame.init()
    pygame.display.set_mode((1, 1))


def test_atlases_match_the_catalog_and_keep_their_margins():
    for kind in dd.CATALOG:
        atlas = pygame.image.load(os.path.join(DEEP, f"{kind}.png"))
        assert atlas.get_size() == dd.atlas_size(kind), kind
        for v in range(dd.VARIANTS):
            for i, f in enumerate(dd.CATALOG[kind]):
                x0, y0 = dd.slot_x(kind, i) * dd.T, v * dd.CATALOG_H * dd.T
                w, h = f.w * dd.T, f.h * dd.T
                drawn = [
                    (x, y)
                    for x in range(x0, x0 + w)
                    for y in range(y0, y0 + dd.CATALOG_H * dd.T)
                    if tuple(atlas.get_at((x, y)))[:3] != KEY
                ]
                assert len(drawn) > 40, (kind, v, f)  # a real drawing in every slot
                assert all(x0 + 2 <= x < x0 + w - 2 and y0 + 2 <= y < y0 + h - 2 for x, y in drawn), (kind, v, f)


def test_strata_textures_have_the_size_they_repeat_at():
    for kind in dd.CATALOG:
        strata = pygame.image.load(os.path.join(DEEP, f"{kind}-strata.png"))
        assert strata.get_size() == (dd.STRATA_W * dd.T, dd.STRATA_H * dd.T), kind
        assert strata.get_bounding_rect(min_alpha=1).w  # not empty


def test_features_sit_only_in_deep_plain_ground_and_never_meet():
    grid = _grid(0, 0, 60, 40)
    planner, dresser = _planner(grid)
    feats = _features(planner, grid)
    assert len(feats) >= 15  # ~8 x 5 cells, most of them hold one
    taken = set()
    for _v, index, x0, y0, kind in feats:
        f = dd.CATALOG[kind][index]
        cells = {(x, y) for x in range(x0, x0 + f.w) for y in range(y0, y0 + f.h)}
        assert all(dresser.depth(x, y) >= f.min_depth for x, y in cells)
        assert all(grid[c]["variant"] == 8 for c in cells)
        # a tile to spare around it: no two features touch
        ring = {(x, y) for x in range(x0 - 1, x0 + f.w + 1) for y in range(y0 - 1, y0 + f.h + 1)}
        assert not ring & taken
        taken |= cells


def test_neighbouring_features_differ_and_keep_their_distance():
    for kind in dd.CATALOG:
        grid = _grid(0, 0, 70, 50, kind=kind)
        planner, _ = _planner(grid)
        _features(planner, grid)
        plans = {key[:2]: plan for key, plan in planner._cells.items() if plan is not None}
        assert len(plans) >= 20, kind
        names = set()
        for (cx, cy), (_v, index, x0, y0) in plans.items():
            f = dd.CATALOG[kind][index]
            names.add(f.name)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    other = plans.get((cx + dx, cy + dy))
                    if (dx, dy) == (0, 0) or other is None:
                        continue
                    g = dd.CATALOG[kind][other[1]]
                    assert g.name != f.name, (kind, cx, cy, dx, dy)
                    ox, oy = other[2], other[3]
                    apart_x = ox >= x0 + f.w + dd.GAP or x0 >= ox + g.w + dd.GAP
                    apart_y = oy >= y0 + f.h + dd.GAP or y0 >= oy + g.h + dd.GAP
                    assert apart_x or apart_y, (kind, cx, cy, dx, dy)
        assert len(names) >= 4, kind  # the ground varies


def test_the_plan_is_deterministic_and_independent_of_draw_order():
    grid = _grid(-20, -10, 30, 25, kind="reef")
    a, _ = _planner(grid)
    b, _ = _planner(grid)
    for x, y in grid:
        a.get(x, y, "reef")
    for x, y in reversed(list(grid)):
        b.get(x, y, "reef")
    assert a._cells == b._cells
    c, _ = _planner(grid)
    c.get(15, 12, "reef")  # one tile from the middle first: its cell plans the ones it depends on
    for x, y in grid:
        c.get(x, y, "reef")
    assert c._cells == a._cells
    assert any(plan is not None for plan in a._cells.values())


def test_shallow_ground_gets_nothing_and_strata_fade_in():
    grid = _grid(0, 0, 20, 20, kind="mars")
    planner, dresser = _planner(grid)
    for (x, y), _tile in grid.items():
        if dresser.depth(x, y) < dd.STRATA_MIN_DEPTH:
            assert planner.get(x, y, "mars") is None
    tile = next(dd.strata_tile("mars", x, 0) for x in range(dd.STRATA_W) if dd.strata_tile("mars", x, 0) is not None)

    def opacity(s):
        return sum(s.get_at((i, j)).a for i in range(16) for j in range(16)) if s is not None else 0

    assert dd.lit(tile, None, fade=True) is None  # unshaded: shallow ground
    assert dd.lit(tile, (100, 100, 100, 100), fade=True) is None
    full = dd.lit(tile, (64, 64, 64, 64), fade=True)  # deep: in full, only shaded
    assert opacity(full) == opacity(tile)
    half = dd.lit(tile, (100, 100, 70, 70), fade=True)  # fading in from the top
    assert 0 < opacity(half) < opacity(tile)
    thin = dd.lit(tile, (96, 96, 96, 96), fade=True)  # the inner row of a thin platform: faint
    assert 0 < opacity(thin) < opacity(full)
    assert len({dd.fade_alphas((c, c, c, c)) for c in range(60, 100)}) <= dd.FADE_STEPS  # few masks
    assert dd.lit(tile, (100, 100, 70, 70), fade=True) is not half  # not kept: the chunk is


def test_thin_ground_gets_only_the_small_tier():
    grid = _grid(0, 0, 60, 2, kind="stone")  # three rows: one row two deep, too thin for a big feature
    planner, _ = _planner(grid)
    feats = _features(planner, grid)
    assert len(feats) >= 3  # thin ground is not left bare
    assert all(dd.CATALOG["stone"][index].small for _v, index, _x, _y, _k in feats)
    assert all(y0 == 1 for _v, _i, _x, y0, _k in feats)


def test_every_tileset_has_a_small_tier_for_thin_ground():
    for kind, catalog in dd.CATALOG.items():
        small = [f for f in catalog if f.small]
        assert small, kind
        assert all(f.h == 1 and f.min_depth <= dd.STRATA_MIN_DEPTH for f in small), kind


def test_two_rows_get_nothing():
    grid = _grid(0, 0, 60, 1, kind="sand")  # only edges: nothing two deep
    planner, _ = _planner(grid)
    assert not _features(planner, grid)


def _render_block(grid):
    class G:
        assets = {"sand": [pygame.Surface((16, 16)) for _ in range(9)]}

    for img in G.assets["sand"]:
        img.fill((130, 82, 48))
    tm = Tilemap.__new__(Tilemap)
    tm.game, tm.tile_size, tm.offgrid_tiles, tm._details = G, 16, [], None
    tm.tilemap = {f"{x};{y}": t for (x, y), t in grid.items()}
    tm.tile_detail_for = lambda kind: None  # small details off: only deep detail differs
    surf = pygame.Surface((24 * 16, 24 * 16))
    tm.render(surf)
    return tm, surf


def test_render_draws_deep_detail_only_inside_the_block(monkeypatch):
    grid = _grid(0, 0, 23, 23)
    tm, with_deep = _render_block(grid)
    monkeypatch.setattr(dd.DeepPlanner, "get", lambda self, x, y, kind: None)
    _tm, without = _render_block(grid)

    def differs(tx, ty):
        return any(
            with_deep.get_at((tx * 16 + i, ty * 16 + j)) != without.get_at((tx * 16 + i, ty * 16 + j))
            for i in range(16)
            for j in range(16)
        )

    changed = [(x, y) for x in range(24) for y in range(24) if differs(x, y)]
    assert len(changed) > 100  # strata on most of the deep inside
    assert all(tm._deep.dresser.depth(x, y) >= dd.STRATA_MIN_DEPTH for x, y in changed)
