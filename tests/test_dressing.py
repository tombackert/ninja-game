"""Depth shading and edge dressing (scripts/dressing.py) and control hints (scripts/hints.py)."""

import glob
import json
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame
import pytest

from scripts import dressing
from scripts.hints import active_hint
from scripts.tilemap import HAND_DECOR, PHYSICS_TILES, Tilemap


def _block(x0, y0, x1, y1, kind="grass"):
    return {
        f"{x};{y}": {"type": kind, "variant": 0, "pos": [x, y]} for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)
    }


def test_plan_shades_the_core_darker_than_the_edge():
    tm = _block(0, 0, 11, 11)
    plan = dressing.plan(tm, PHYSICS_TILES)
    edge, core = plan["0;0"][0], plan["5;5"][0]
    assert edge is not None and core is not None
    assert min(core) < min(edge)  # the core is darker
    assert max(edge) == 100  # the outer corner of an edge tile stays unshaded


def test_plan_is_unshaded_for_a_thin_strip():
    plan = dressing.plan(_block(0, 0, 9, 0), PHYSICS_TILES)
    assert all(corners is None for corners, _top, _under in plan.values())


def test_plan_dresses_only_free_edges():
    tm = _block(0, 0, 63, 2)
    tm["5;-1"] = {"type": "coin", "variant": 0, "pos": [5, -1]}
    plan = dressing.plan(tm, PHYSICS_TILES)
    assert plan["5;0"][1] == -1  # a coin stands there: no sprite
    assert all(plan[f"{x};1"][1] == -1 and plan[f"{x};1"][2] == -1 for x in range(64))  # buried row
    tops = sum(1 for x in range(64) if plan[f"{x};0"][1] >= 0)
    unders = sum(1 for x in range(64) if plan[f"{x};2"][2] >= 0)
    assert 0 < tops < 64 and 0 < unders < 64
    assert plan == dressing.plan(tm, PHYSICS_TILES)  # the same on every start


def test_no_map_places_decor_of_its_own():
    """The ground dresses itself: the maps hold no hand-placed decor."""
    for path in glob.glob(os.path.join("data", "maps", "*.json")):
        if not os.path.basename(path)[:-5].isdigit():
            continue  # the campaign's maps, not a scratch map of the editor
        with open(path) as f:
            md = json.load(f)["map_data"]
        tiles = list(md["tilemap"].values()) + md["offgrid"]
        assert not [t for t in tiles if t["type"] in HAND_DECOR], path


def test_an_old_map_loads_without_its_decor(tmp_path):
    tm = _block(0, 0, 3, 0)
    tm["1;-1"] = {"type": "decor", "variant": 0, "pos": [1, -1]}
    offgrid = [
        {"type": "large_decor", "variant": 2, "pos": [10.5, -44]},
        {"type": "checkpoint", "variant": 0, "pos": [32, -32]},
    ]
    path = tmp_path / "old.json"
    path.write_text(json.dumps({"map_data": {"tilemap": tm, "tile_size": 16, "offgrid": offgrid}}))
    tilemap = Tilemap(None)
    tilemap.load(str(path))
    assert "1;-1" not in tilemap.tilemap and len(tilemap.tilemap) == 4
    assert [t["type"] for t in tilemap.offgrid_tiles] == ["checkpoint"]


def test_plan_leaves_hazards_undressed():
    tm = _block(0, 0, 9, 0, kind="crumble")
    assert all(top == -1 and under == -1 for _c, top, under in dressing.plan(tm, PHYSICS_TILES).values())


def test_depth_is_the_distance_to_open_air():
    tm = _block(0, 0, 13, 9)
    for loc in ("6;4", "7;4", "0;5"):  # a hole inside and a notch in the edge
        del tm[loc]
    dresser = dressing.Dresser(tm, PHYSICS_TILES)
    air = [(x, y) for x in range(-1, 15) for y in range(-1, 11) if f"{x};{y}" not in tm]
    for tile in tm.values():
        x, y = tile["pos"]
        nearest = min(abs(x - ax) + abs(y - ay) for ax, ay in air)
        assert dresser.depth(x, y) == min(nearest, dressing.MAX_DEPTH)

    def corner(cx, cy):  # the corner at the top left of tile (cx, cy), straight from the depths
        cells = ((cx - 1, cy - 1), (cx, cy - 1), (cx - 1, cy), (cx, cy))
        f = sum(dressing.DEPTH_SHADE[dresser.depth(*c)] for c in cells) / 4
        return round(f * 100 / dressing.SHADE_STEP) * dressing.SHADE_STEP

    for tile in tm.values():
        x, y = tile["pos"]
        want = (corner(x, y), corner(x + 1, y), corner(x, y + 1), corner(x + 1, y + 1))
        assert dresser.get(x, y)[0] == (None if min(want) >= 100 else want)


def test_only_shade_types_are_shaded():
    tm = _block(0, 0, 11, 11, kind="crumble")
    assert dressing.plan(tm, PHYSICS_TILES)["5;5"][0] is not None
    assert all(c is None for c, _t, _u in dressing.plan(tm, PHYSICS_TILES, {"grass"}).values())


class _Player:
    def __init__(self, x, y):
        self.x, self.y = x, y

    def rect(self):
        return pygame.Rect(self.x, self.y, 8, 15)


class _Map:
    tile_size = 16
    hints = [{"box": [0, 0, 3, 3], "text": "hint.run"}, {"box": [2, 0, 9, 3], "text": "hint.jump"}]


def test_active_hint_by_the_players_tile():
    assert active_hint(_Map(), _Player(10, 10)) == "hint.run"
    assert active_hint(_Map(), _Player(40, 10)) == "hint.run"  # first box wins
    assert active_hint(_Map(), _Player(80, 10)) == "hint.jump"
    assert active_hint(_Map(), _Player(200, 10)) is None
    assert active_hint(object(), _Player(10, 10)) is None  # a map without hints


@pytest.mark.parametrize("world", dressing.DRY_WORLDS)
@pytest.mark.parametrize("kind", ["stone", "reef"])
def test_nothing_green_grows_in_the_dry_worlds(world, kind):
    """Moss, weed and coral belong to the green worlds, also where their rock is used elsewhere."""

    def green(sprite):
        w, h = sprite.get_size()
        colors = [sprite.get_at((x, y)) for x in range(w) for y in range(h)]
        return sum(c.a > 0 and c.g > c.r + 12 and c.g > c.b + 12 for c in colors)

    def shown(world):
        tops = {dressing.top_choice(kind, pick, world) for pick in range(512)}
        unders = {dressing.under_choice(kind, pick, world) for pick in range(512)}
        assert not any(art[0] == "decor" for art in tops) or world == "sky"
        sprites = [dressing.top_frame(kind, art[2]) for art in tops if art[0] == "top"]
        return sprites + [dressing.under_sprite(kind, art[2]) for art in unders]

    assert any(green(s) for s in shown("sky"))
    assert not any(green(s) for s in shown(world))
