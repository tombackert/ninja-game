"""Detail overlays on the flat insides of autotiles (scripts/tilemap.py, tools/gen_tile_detail.py)."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

import pygame  # noqa: E402

from scripts.dressing import Dresser  # noqa: E402
from scripts.tilemap import AUTOTILE_TILES, DETAIL_SHARE, RARE_SHARE, Tilemap, detail_hash  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_hash_is_stable_and_spreads_details():
    assert detail_hash(3, -7) == detail_hash(3, -7)
    cells = [(x, y) for x in range(-50, 50) for y in range(-50, 50)]
    detailed = [c for c in cells if detail_hash(*c) & 0xFF < DETAIL_SHARE]
    assert abs(len(detailed) / len(cells) - DETAIL_SHARE / 256) < 0.03
    rare = [c for c in detailed if detail_hash(*c) >> 8 < RARE_SHARE]
    assert 0 < len(rare) / len(detailed) < 0.06


def test_overlays_fit_a_tile_and_keep_a_margin():
    pygame.init()
    for kind in sorted(AUTOTILE_TILES - {"wreck"}):
        for name in (f"{kind}.png", f"{kind}-rare.png"):
            sheet = pygame.image.load(os.path.join(ROOT, "data", "images", "tile_detail", name))
            w, h = sheet.get_size()
            assert h == 16 and w and w % 16 == 0, (name, w, h)
            for n in range(w // 16):
                img = sheet.subsurface((n * 16, 0, 16, 16))
                drawn = [(x, y) for x in range(16) for y in range(16) if tuple(img.get_at((x, y)))[:3] != (0, 0, 0)]
                assert drawn, (name, n)  # no empty slot in the strip
                for i in range(16):
                    for edge in ((i, 0), (i, 15), (0, i), (15, i)):
                        assert tuple(img.get_at(edge))[:3] == (0, 0, 0), (name, n, edge)


def test_render_draws_details_only_on_insides():
    pygame.init()
    pygame.display.set_mode((1, 1))

    class G:
        assets = {"sand": [pygame.Surface((16, 16)) for _ in range(9)]}

    for img in G.assets["sand"]:
        img.fill((130, 82, 48))
    tm = Tilemap.__new__(Tilemap)
    tm.game, tm.tile_size, tm.offgrid_tiles, tm._details = G, 16, [], None
    # no depth shading or decor here (tests/test_dressing.py, tests/test_decor.py):
    # a Dresser of an empty map and a decor plan without props
    tm._dress, tm._dress_n = Dresser({}, ()), 144

    class NoDecor:
        def stale(self, tilemap, world):
            return False

        def props_in(self, *box):
            return []

    tm._decor_plans = {"sky": NoDecor()}
    # A 12x12 block: variant 8 inside, an edge variant around it
    tm.tilemap = {
        f"{x};{y}": {"type": "sand", "variant": 8 if 0 < x < 11 and 0 < y < 11 else 1, "pos": [x, y]}
        for x in range(12)
        for y in range(12)
    }
    surf = pygame.Surface((192, 192))
    tm.render(surf)
    plain = pygame.Color(130, 82, 48, 255)

    def touched(tx, ty):
        return any(surf.get_at((tx * 16 + i, ty * 16 + j)) != plain for i in range(16) for j in range(16))

    assert not any(touched(x, 0) or touched(0, x) for x in range(12))
    inside = sum(touched(x, y) for x in range(1, 11) for y in range(1, 11))
    assert 20 < inside < 70  # ~43 of 100 expected
