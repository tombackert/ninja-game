"""The sea's fish (scripts/shoal.py)."""

import pygame
import pytest

from scripts import decor, living_decor, plants
from scripts.rng_service import RNGService
from scripts.shoal import AFRAID_FAST, LARGE, Shoals, shoals_for, sprite
from scripts.tilemap import Tilemap
from tools.worlds.mapfile import map_path

BOX = (-800.0, -200.0, 2200.0, 900.0)
SHIP = 23


class _Game:
    assets: dict = {}


def _map(level) -> Tilemap:
    tilemap = Tilemap(_Game(), tile_size=16)
    tilemap.load(str(map_path(level)))
    return tilemap


@pytest.fixture(scope="module")
def ship() -> Tilemap:
    return _map(SHIP)


def _shoals(tilemap: Tilemap) -> Shoals:
    world = decor.world_of(tilemap)
    found = shoals_for(decor.plan_for(tilemap, world), world)
    assert found is not None
    return found


def _wet(tilemap: Tilemap, x: float, y: float) -> bool:
    at = (int(x // 16), int(y // 16))
    return tilemap.water.get(at) == 0 and at not in tilemap._solid_tiles


def test_fish_live_in_open_still_water(ship):
    sea = _shoals(ship)
    sea.update(BOX, ())
    assert len(sea.seen) >= 15
    for shoal in sea.seen:
        assert 5 <= len(shoal.fish) <= LARGE
    for _ in range(600):
        sea.update(BOX, ())
    assert all(_wet(ship, f.x, f.y) for shoal in sea.seen for f in shoal.fish)


def test_a_dash_scatters_the_whole_shoal_and_it_gathers_again(ship):
    dice = RNGService.get().get_state()
    sea = _shoals(ship)
    for _ in range(60):
        sea.update(BOX, ())
    shoal = max(sea.seen, key=lambda s: len(s.fish))
    others = [s for s in sea.seen if abs(s.home[0] - shoal.home[0]) > 500]

    def spread() -> float:
        mx, my = shoal.middle()
        return sum(abs(f.x - mx) + abs(f.y - my) for f in shoal.fish) / len(shoal.fish)

    calm = spread()
    mx, my = shoal.middle()
    sea.update(BOX, [(mx - 34, my - 7, mx - 26, my + 8, 5.0, 0.0)])
    for _ in range(30):
        sea.update(BOX, ())
        assert all(_wet(ship, f.x, f.y) for f in shoal.fish)
    assert all(f.afraid for f in shoal.fish) and spread() > calm * 1.5
    assert others and not any(f.afraid for s in others for f in s.fish)
    for _ in range(AFRAID_FAST + 400):
        sea.update(BOX, ())
    assert spread() < calm * 1.3
    assert RNGService.get().get_state() == dice  # only a picture: the simulation's dice lie still


def test_a_slow_swimmer_only_parts_it(ship):
    sea = _shoals(ship)
    for _ in range(60):
        sea.update(BOX, ())
    shoal = max(sea.seen, key=lambda s: max(f.slot[0] for f in s.fish))
    f = min(shoal.fish, key=lambda f: f.x)
    sea.update(BOX, [(f.x - 30, f.y - 7, f.x - 22, f.y + 8, 0.8, 0.0)])
    assert f.afraid and f.vx > 0
    assert not all(g.afraid for g in shoal.fish)


def test_the_same_fish_live_in_the_same_places_every_time(ship):
    def homes():
        sea = _shoals(ship)
        sea.update(BOX, ())
        return [(s.kind, s.home, s.room, len(s.fish)) for s in sea.seen]

    assert homes() == homes()


def test_they_stay_when_a_tile_changes_elsewhere(ship):
    tilemap = _map(SHIP)
    living = living_decor.LivingDecor(tilemap, "lagoon")
    living.shoals.update(BOX, ())
    shoal = living.shoals.seen[0]
    tilemap.invalidate_spatial_cache()
    again = living_decor.living_for(tilemap, "lagoon", living)
    assert again is not living
    again.shoals.update(BOX, ())
    assert shoal in again.shoals.seen

    x, y = int(shoal.home[0] // 16), int(shoal.home[1] // 16)  # a rock in the middle of their room
    tilemap.tilemap[f"{x};{y}"] = {"type": "stone", "variant": 0, "pos": [x, y]}
    tilemap.invalidate_spatial_cache()
    last = living_decor.living_for(tilemap, "lagoon", again)
    last.shoals.update(BOX, ())
    assert shoal not in last.shoals.seen


def test_no_fish_on_land_or_before_a_guardian():
    for level in (41, 46):
        tilemap = _map(level)
        world = decor.world_of(tilemap)
        assert shoals_for(decor.plan_for(tilemap, world), world) is None


def test_they_are_drawn():
    for index in range(9):
        picture = sprite(index // 3, index % 3, True)
        assert picture.get_size() == (plants.CELLS["fish"].w, plants.CELLS["fish"].h)
        box = pygame.mask.from_surface(picture).get_bounding_rects()
        assert box and sum(r.w * r.h for r in box) >= 25
