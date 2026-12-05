"""Vines, ivy and bushes of the reactive foliage (scripts/plants.py, scripts/foliage.py)."""

from __future__ import annotations

from typing import Dict, Optional, Tuple

import pygame
import pytest

from scripts import plants
from scripts.foliage import FoliageSystem, build_foliage_chunk
from scripts.tilemap import PHYSICS_TILES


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

    def put(self, x: int, y: int, kind: str = "stone") -> "_Map":
        self.tilemap[f"{x};{y}"] = {"type": kind, "variant": 1, "pos": [x, y]}
        return self

    def row(self, x0: int, x1: int, y: int, kind: str = "stone") -> "_Map":
        for x in range(x0, x1 + 1):
            self.put(x, y, kind)
        return self

    def solid_type(self, x: int, y: int) -> Optional[str]:
        t = self.tilemap.get(f"{x};{y}", {}).get("type")
        return t if t in PHYSICS_TILES else None


def _items(m: _Map, world: str, cxs=range(-1, 6), cys=range(-1, 3)):
    return [i for cy in cys for cx in cxs for i in build_foliage_chunk(m, world, cx, cy)]


def test_vines_hang_under_ledges_into_the_air():
    m = _Map().row(0, 79, 5).row(0, 79, 12)
    vines = [i for i in _items(m, "cave") if i.kind == "vine" and i.ty == 5]  # (the floor hangs its own)
    assert len(vines) >= 5
    for v in vines:
        assert v.hang and v.ty == 5 and v.wy == 6 * 16  # from the ledge's underside
        assert plants.VINE_SPECS[v.variant][0] <= 6 * 16  # ends above the floor


def test_seaweed_hangs_into_the_water_of_the_sea_worlds():
    m = _Map().row(0, 79, 5, "reef").row(0, 79, 12, "reef")
    for x in range(80):
        for y in range(6, 12):
            m.water[(x, y)] = 0
    assert [i for i in _items(m, "lagoon") if i.kind == "vine" and i.ty == 5]
    assert not [i for i in _items(m, "cave") if i.kind == "vine" and i.ty == 5]  # vines keep out of cave pools


def test_the_sea_floor_grows_corals_anemones_and_sponges():
    m = _Map().row(0, 159, 10, "reef")
    for x in range(160):
        for y in range(4, 10):
            m.water[(x, y)] = 0
    items = [i for i in _items(m, "lagoon", cxs=range(0, 10)) if i.ty == 10]
    assert len(items) > 110  # most of the reef grows something
    kinds = {i.kind for i in items}
    assert {"kelp", "seagrass", "sea"} <= kinds
    species = {plants.SEA_SPECIES[i.variant % len(plants.SEA_SPECIES)] for i in items if i.kind == "sea"}
    assert species == set(plants.SEA_SPECIES)
    deep = _Map().row(0, 159, 10, "reef")  # the deep sea's dry ground is sea floor too
    assert {i.kind for i in _items(deep, "deep", cxs=range(0, 10)) if i.ty == 10} >= {"sea", "kelp"}


def test_vines_fit_the_drop_and_keep_out_of_water():
    m = _Map().row(0, 79, 5).row(0, 79, 7)  # one tile of air under the ledge
    for v in (i for i in _items(m, "cave") if i.kind == "vine" and i.ty == 5):
        assert plants.VINE_SPECS[v.variant][0] <= 16 - 6
    wet = _Map().row(0, 79, 5).row(0, 79, 12)
    for x in range(80):
        for y in range(6, 12):
            wet.water[(x, y)] = 0
    assert not [i for i in _items(wet, "cave") if i.kind == "vine" and i.ty == 5]


def test_ivy_grows_down_walls_out_of_their_corners():
    m = _Map().row(0, 159, 20)
    for k in range(8):  # walls three tiles high
        for y in (17, 18, 19):
            m.put(10 + k * 16, y)
    items = _items(m, "sky", cys=range(0, 2), cxs=range(0, 11))
    ivy = [i for i in items if i.kind == "ivy" and i.ty != 20]  # (and over the floor's ends)
    assert len(ivy) >= 4
    for i in ivy:
        assert i.ty == 17 and i.hang  # from the top of the wall, its lip
        left = i.variant & 1  # on the wall's left side
        assert i.wx == (i.tx * 16 - 1 if left else (i.tx + 1) * 16)


def test_bushes_like_corners():
    m = _Map().row(0, 1600, 20, "grass")
    for k in range(0, 1600, 8):
        m.put(k, 19, "grass")  # a step: a wall rises beside its neighbours
    items = _items(m, "sky", cxs=range(0, 101), cys=range(0, 2))
    bushes = [i for i in items if i.kind == "bush" and i.ty == 20]
    corners = [b for b in bushes if (b.tx % 8) in (1, 7)]
    open_ground = [b for b in bushes if (b.tx % 8) not in (1, 7)]
    assert corners and open_ground
    assert len(corners) / (2 * 200) > 2 * len(open_ground) / (5 * 200)  # far likelier in a corner


def test_plants_are_deterministic_and_sway_when_brushed():
    m = _Map().row(0, 79, 5, "grass").row(0, 79, 12, "grass")
    for y in (9, 10, 11):
        m.put(30, y, "grass")
    a = [(i.kind, i.tx, i.ty, i.variant, i.wx) for i in _items(m, "sky")]
    b = [(i.kind, i.tx, i.ty, i.variant, i.wx) for i in _items(m, "sky")]
    assert a == b and {"vine", "ivy", "bush"} <= {k for k, *_ in a}

    system = FoliageSystem(m, "sky")

    class Ninja:
        def __init__(self, x: float, y: float) -> None:
            self.pos = [x, y]
            self.size = (8, 15)
            self.velocity = [5.0, 0.0]

    vine = next(i for i in system._get_chunk(0, 0) if i.kind == "vine")

    class Game:
        scroll = [0.0, 0.0]
        players = [Ninja(vine.wx - 4, vine.wy + 2)]
        enemies: list = []
        projectiles: list = []

    for _ in range(3):
        system.update(Game())
    assert vine.bend > 0.1  # pushed the way the ninja runs
    system.render(pygame.Surface((640, 360)), (0, 0))
