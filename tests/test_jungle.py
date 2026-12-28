"""The jungle: its giants, plants, animals, water and sound (scripts/plants.py, foliage.py, decor.py, wildlife.py)."""

from __future__ import annotations

import os
from typing import Dict, Optional, Tuple

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame
import pytest

from scripts import audio_service, decor, living_decor, plants, water
from scripts.foliage import build_foliage_chunk
from scripts.rng_service import RNGService
from scripts.tilemap import PHYSICS_TILES
from scripts.wildlife import CALM, HOME, REST, UP, Wildlife, sprite

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKY = {"background": "background-jungle.png"}


@pytest.fixture(scope="module", autouse=True)
def pygame_init():
    pygame.init()
    pygame.display.set_mode((1, 1))
    yield


class _Map:
    def __init__(self) -> None:
        self.tile_size = 16
        self.tilemap: Dict[str, dict] = {}
        self.water: Dict[Tuple[int, int], int] = {}

    def row(self, x0: int, x1: int, y: int, kind: str = "jungle") -> "_Map":
        for x in range(x0, x1 + 1):
            self.tilemap[f"{x};{y}"] = {"type": kind, "variant": 1, "pos": [x, y]}
        return self

    def solid_type(self, x: int, y: int) -> Optional[str]:
        t = self.tilemap.get(f"{x};{y}", {}).get("type")
        return t if t in PHYSICS_TILES else None


def _plants(m: _Map, cxs=range(-1, 12), cys=range(-1, 4)):
    return [i for cy in cys for cx in cxs for i in build_foliage_chunk(m, "jungle", cx, cy)]


def _floor() -> _Map:
    return _Map().row(-20, 179, 20).row(-20, 179, 21)


def _drawn(img: pygame.Surface) -> int:
    return pygame.mask.from_surface(img).count()


def test_everything_is_drawn():
    for v, giant in enumerate(plants.GIANTS):
        assert _drawn(plants.art("tree-jungle", "giant", v)) > 1000, giant.name
    for v, (kind, length) in enumerate(plants.LIANAS):
        box = pygame.mask.from_surface(plants.art("liana-jungle", "liana", v)).get_bounding_rects()
        assert abs(max(r.bottom for r in box) - plants.CELLS["liana"].ay - length) <= 8, (kind, length)
    for v in range(3 * len(plants.BUSHES["jungle"])):
        assert _drawn(plants.art("bush-jungle", "frond", v)) > 30, v
    for v in range(len(plants.SPRIG_TALL)):
        assert _drawn(plants.art("sprig", "sprig", v)) > 15, v
    for v in range(plants.LILIES):
        assert _drawn(plants.art("lily", "lily", v)) > 25, v
    poses = {
        (bird, kind, pose) for bird, kinds in ((False, 3), (True, 2)) for kind in range(kinds) for pose in range(4)
    }
    assert all(_drawn(sprite(*p, right)) > 12 for p in poses for right in (True, False))


def test_giants_stand_apart_and_never_grow_into_a_ceiling():
    m = _floor().row(40, 60, 14)  # five tiles of air
    m.row(80, 100, 17)  # and two
    trees = [p for cy in range(3) for cx in range(-1, 12) for p in decor.DecorPlan(m, "jungle").chunk(cx, cy)]
    trees = [p for p in trees if p.kind == "tree" and p.ty == 20]
    assert len({p.art[1] for p in trees}) >= 4  # many kinds
    xs = sorted(p.tx for p in trees)
    assert all(b - a >= decor.TREE_GAP for a, b in zip(xs, xs[1:]))
    for t in trees:
        rows = plants.GIANTS[t.art[1]].rows
        assert not any(m.solid_type(t.tx, 20 - k) for k in range(1, rows + 1))
    assert not [t for t in trees if 80 <= t.tx <= 100]


def test_the_moss_is_full_and_its_big_plants_stand_apart():
    items = [i for i in _plants(_floor()) if i.ty == 20 and not i.hang]
    assert len(items) > 0.8 * 200
    species = plants.bush_species("jungle")
    assert {species[i.variant % len(species)] for i in items if i.kind == "bush"} == set(species)
    big = sorted(i.tx for i in items if i.kind == "bush" and i.variant // len(species) == 2)
    assert len(big) > 15
    assert len(big) <= 200 / 6 + 1


def test_no_leaf_hides_spikes_and_lianas_end_above_the_floor():
    m = _floor()
    for x in range(30, 60):
        m.tilemap[f"{x};19"] = {"type": "spikes", "variant": 0, "pos": [x, 19]}
    for i in _plants(m):
        if i.kind == "bush" and i.ty == 20 and i.variant // len(plants.bush_species("jungle")):
            assert not 29 < i.tx < 60
    hall = _floor().row(0, 159, 12)  # seven tiles high
    lianas = [i for i in _plants(hall) if i.kind == "vine" and i.ty == 12]
    lengths = [plants.vine_lengths("jungle")[i.variant] for i in lianas]
    assert len(lianas) > 30 and max(lengths) > 60  # long ones, too
    assert max(lengths) <= 7 * 16 - 10


def test_lilies_float_on_open_water_off_the_shore():
    m = _floor()
    for x in range(20, 80):
        for y in range(15, 20):
            m.water[(x, y)] = 0
    m.row(50, 60, 14)  # a slab on the water
    lilies = [i for i in _plants(m) if i.kind == "lily"]
    assert len(lilies) >= 5
    for i in lilies:
        assert i.ty == 15 and 21 <= i.tx <= 78 and not 49 <= i.tx <= 61


def _wildlife(m: _Map) -> Wildlife:
    return Wildlife(living_decor.LivingDecor(m, "jungle").plan)


BOX = (0.0, 0.0, 2560.0, 400.0)


def test_animals_take_off_when_someone_comes_near_and_come_back():
    state = RNGService.get().get_state()
    wild = _wildlife(_floor())
    wild.update(BOX, (), lambda x: 0.0)
    birds = [a for a in wild.seen if a.bird]
    butterflies = [a for a in wild.seen if not a.bird]
    assert birds and len(butterflies) >= 5
    assert all(a.state == REST for a in wild.seen)

    a = butterflies[0]
    x, y = a.home
    ninja = (x - 4, y - 7, x + 4, y + 8, 0.0, 0.0)
    wild.update(BOX, [ninja], lambda x: 0.0)
    assert a.state == UP
    assert birds[0].state == REST or abs(birds[0].home[0] - x) < 90  # only who is near
    highest = y
    for _ in range(CALM):
        wild.update(BOX, (), lambda x: 0.0)
        highest = min(highest, a.y)
        assert abs(a.x - x) < 140 and abs(a.y - y) < 140  # it stays by its flower
    assert highest < y - 25
    for _ in range(CALM * 3):
        wild.update(BOX, (), lambda x: 0.0)
        if a.state == REST:
            break
    assert a.state == REST and (a.x, a.y) == a.home

    b = birds[0]
    wild.update(BOX, [(b.x - 4, b.y - 7, b.x + 4, b.y + 8, 5.0, 0.0)], lambda x: 0.0)
    assert b.state == UP and b.vx > 0  # away from who comes
    for _ in range(300):
        wild.update(BOX, (), lambda x: 0.0)
    assert b.state in (UP, HOME) and abs(b.x - b.home[0]) > 200  # out over the valley
    assert RNGService.get().get_state() == state  # only a picture: the simulation's dice lie still


def test_the_same_animals_live_at_the_same_flowers_every_time():
    def homes():
        wild = _wildlife(_floor())
        wild.update(BOX, (), lambda x: 0.0)
        return [(a.bird, a.kind, a.home, a.phase) for a in wild.seen]

    assert homes() == homes()


def test_jungle_water_takes_the_colour_of_its_banks():
    class _Bubble:
        images = [pygame.Surface((6, 6)) for _ in range(4)]

    crest = pygame.Surface((16, 4))
    crest.fill((200, 230, 255))
    assets = {"water/surface": [crest], "particle/bubble": _Bubble()}
    pool = {(x, y): 0 for x in range(1, 20) for y in range(4)}

    def shown(kind: str) -> pygame.Color:
        wr = water.WaterRenderer(pool, assets, lambda tx, ty: kind if ty == 4 or tx in (0, 20) else None, tile_size=16)
        surf = pygame.Surface((320, 64), pygame.SRCALPHA)
        wr.render_back(surf, (0, 0), tick=0)
        return surf.get_at((160, 30))

    sea, jungle = shown("stone"), shown("jungle")
    assert sea.b > sea.g  # blue
    assert jungle.g > jungle.b > jungle.r  # jade


def test_its_own_music_and_sound():
    assert audio_service.music_for(SKY).endswith("music_jungle.ogg")
    assert audio_service.ambience_for(SKY) == "ambience_jungle"
    assert audio_service.surface_step_sfx("jungle") == "step_grass"
    for path in ("music/music_jungle.ogg", "music/music_jungle_underwater.ogg", "sfx/ambience_jungle.ogg"):
        assert os.path.exists(os.path.join(ROOT, "data", path))


def test_the_editor_offers_it():
    from tools.editor.catalog import GROUND_KINDS
    from tools.editor.panels import SKIES

    assert "jungle" in GROUND_KINDS
    assert SKY["background"] in [name for name, _ in SKIES]
