"""The decor plan (scripts/decor.py): one deterministic answer to what stands on the ground."""

from __future__ import annotations

import math
import os
from typing import Dict, Optional, Tuple

import pygame
import pytest

from scripts import decor
from scripts import living_decor as ld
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

    def row(self, x0: int, x1: int, y: int, kind: str) -> "_Map":
        for x in range(x0, x1 + 1):
            self.tilemap[f"{x};{y}"] = {"type": kind, "variant": 1, "pos": [x, y]}
        return self

    def solid_type(self, x: int, y: int) -> Optional[str]:
        t = self.tilemap.get(f"{x};{y}", {}).get("type")
        return t if t in PHYSICS_TILES else None


def _all(plan: decor.DecorPlan, cxs=range(-1, 6), cys=range(-1, 3)):
    return [p for cy in cys for cx in cxs for p in plan.chunk(cx, cy)]


def test_trees_grow_on_open_grass_spaced_apart_with_room_above():
    m = _Map().row(0, 79, 10, "grass").row(0, 79, 11, "grass")
    m.row(30, 34, 8, "stone")  # a low ceiling over part of the meadow
    trees = [p for p in _all(decor.plan_for(m, "sky")) if p.kind == "tree"]
    assert len(trees) >= 3
    xs = sorted(p.tx for p in trees)
    assert all(b - a >= decor.TREE_GAP for a, b in zip(xs, xs[1:]))
    for t in trees:
        assert t.ty == 10 and t.y + t.h == 10 * 16 + 1  # stands on the ground
        assert not 29 <= t.tx <= 35  # not under the ceiling
        lx, ly, lw, lh = t.leaves
        assert t.x <= lx and lx + lw <= t.x + t.w and t.y <= ly and ly + lh <= t.y + t.h


def test_no_trees_on_other_ground_or_under_the_sea():
    m = _Map().row(0, 79, 10, "stone").row(0, 79, 20, "grass")
    for x in range(80):
        for y in range(15, 20):
            m.water[(x, y)] = 0
    kinds = {p.kind for p in _all(decor.plan_for(m, "sky"))}
    assert "tree" not in kinds
    m2 = _Map().row(0, 79, 10, "grass")
    assert not [p for p in _all(decor.plan_for(m2, "lagoon")) if p.kind == "tree"]


def test_the_plan_is_the_same_whichever_chunk_is_asked_first():
    m = _Map().row(-40, 120, 10, "grass").row(-40, 120, 11, "grass").row(10, 60, 4, "grass")
    a = decor.DecorPlan(m, "sky")
    b = decor.DecorPlan(m, "sky")
    first = [a.chunk(cx, cy) for cy in range(-1, 2) for cx in range(-3, 8)]
    second = [b.chunk(cx, cy) for cy in reversed(range(-1, 2)) for cx in reversed(range(-3, 8))]
    assert first == list(reversed(second))


def test_a_tile_holds_one_thing_and_crystals_glow():
    m = _Map().row(0, 159, 10, "mars")
    plan = decor.plan_for(m, "mars")
    props = _all(plan, cxs=range(-1, 11))
    crystals = [p for p in props if p.kind == "crystal"]
    assert crystals and all(p.light is not None and p.light[2] == decor.CRYSTAL_LIGHT[0] for p in crystals)
    assert all(p.light[3] == ld.CRYSTAL_LIGHTS[p.art[1]] for p in crystals)  # glows in its own colour
    xs = sorted(p.tx for p in crystals)
    assert all(b - a >= decor.CRYSTAL_GAP for a, b in zip(xs, xs[1:]))
    standing = [(p.tx, p.ty) for p in props if p.kind != "under"]
    assert len(standing) == len(set(standing))
    # Mars' small sprites no longer pick the crystal: it comes from the plan only
    assert all(p.art != ("decor", 7) for p in props if p.kind == "top")


def test_lighting_and_foliage_read_the_plan():
    from scripts.lighting import WorldFixtures

    m = _rubble(_Map().row(0, 79, 10, "stone").row(0, 79, 11, "stone"), 80, 159, 10)  # crystals, then torches
    plan = decor.plan_for(m, "cave")
    fixtures = WorldFixtures(m, "cave")
    for cx in range(10):
        lit = [p for p in plan.chunk(cx, 0) if p.light is not None]
        assert len(fixtures._build_chunk(cx, 0)) == len(lit)
        spots = {(p.tx, p.ty) for p in lit}
        assert not [i for i in plan.foliage(cx, 0) if (i.tx, i.ty) in spots and not i.hang]  # no moss through a torch
    kinds = {p.kind for cx in range(10) for p in plan.chunk(cx, 0)}
    assert {"torch", "crystal"} <= kinds


def _cave(ground: str = "stone") -> _Map:
    """A labyrinth: long corridors stacked four and three rows apart, room
    for crystals and torches on every floor."""
    m = _Map().row(-40, 199, 10, ground).row(-40, 199, 11, ground)
    return m.row(-20, 160, 6, ground).row(20, 120, 3, ground)


def _rubble(m: _Map, x0: int, x1: int, y: int) -> _Map:
    """Stones two tiles wide with a gap between: a torch finds rock beside it,
    a crystal (three tiles of ground) no room, so it leaves these to torches."""
    for x in range(x0, x1, 3):
        m.row(x, x + 1, y, "stone")
    return m


def _rubble_cave() -> _Map:
    """The labyrinth of _cave, its floors all rubble."""
    m = _rubble(_Map(), -40, 199, 10)
    return _rubble(_rubble(m, -20, 160, 6), 20, 120, 3)


@pytest.mark.parametrize("world, ground", [("cave", "stone"), ("mars", "mars")])
def test_crystals_keep_apart_across_floors_too(world, ground):
    crystals = [p for p in _all(decor.DecorPlan(_cave(ground), world), cxs=range(-3, 13)) if p.kind == "crystal"]
    gap, rows = decor.CRYSTAL_GAP, decor.CRYSTAL_ROWS
    slanted = 0
    for i, c in enumerate(crystals):
        for o in crystals[i + 1 :]:
            dx, dy = abs(c.tx - o.tx), abs(c.ty - o.ty)
            assert (dx / gap) ** 2 + (dy / (rows + 0.5)) ** 2 >= 1, (c, o)  # outside each other's oval
            slanted += 0 < dy <= rows and dx < gap
    assert slanted  # but on a slant closer than across: on the next floor up, not a whole box away


@pytest.mark.parametrize("world, ground", [("cave", "stone"), ("mars", "mars")])
def test_a_spot_that_wants_a_crystal_gives_way_only_to_a_crystal_that_stands(world, ground):
    m = _cave(ground)
    plan = decor.DecorPlan(m, world)
    crystals = {(p.tx, p.ty) for p in _all(plan, cxs=range(-3, 13)) if p.kind == "crystal"}
    wanting = [(x, y) for x in range(-40, 200) for y in (3, 6, 10) if plan._want("crystal", x, y) >= 0]
    assert len(wanting) > len(crystals)
    for x, y in wanting:  # no gap where the spots that pushed each other out all came away empty
        assert (x, y) in crystals or any((x + dx, y + dy) in crystals for dx, dy in decor._NEIGHBOURS["crystal"])


def test_a_glowing_reef_sprite_beside_a_crystal_adds_no_light_of_its_own():
    m = _Map().row(-40, 199, 10, "reef").row(-40, 199, 11, "reef").row(-20, 160, 6, "reef")
    for x in range(-40, 200):
        for y in range(-10, 10):
            if f"{x};{y}" not in m.tilemap:
                m.water[(x, y)] = 0
    props = _all(decor.DecorPlan(m, "deep"), cxs=range(-3, 13))
    crystals = [p for p in props if p.kind == "crystal"]
    glowing = [p for p in props if p.kind == "top" and p.art[0] == "decor" and p.art[1] in decor.REEF_GLOW]

    def near(p) -> bool:
        return any(math.hypot(c.tx - p.tx, c.ty - p.ty) <= decor.GLOW_CLEAR for c in crystals)

    assert crystals and any(near(p) for p in glowing) and not all(near(p) for p in glowing)
    assert all((p.light is None) == near(p) for p in glowing)


def test_no_torch_where_a_crystal_already_glows_across_or_up_and_down():
    m = _rubble(_cave(), -40, 199, 15)  # rubble for torches under the crystals' floors
    props = _all(decor.plan_for(m, "cave"), cxs=range(-3, 13))
    torches = [p for p in props if p.kind == "torch"]
    crystals = [p for p in props if p.kind == "crystal"]
    assert torches and {c.ty for c in crystals} >= {6, 10}  # crystals on stacked floors
    assert any(abs(c.tx - t.tx) < decor.TORCH_CLEAR for c in crystals for t in torches)  # under a crystal: held off
    for t in torches:
        assert not [
            c for c in crystals if math.hypot(c.tx - t.tx, c.ty - t.ty) <= decor.TORCH_CLEAR
        ], f"torch at {(t.tx, t.ty)} next to a crystal"


def test_torches_keep_apart_across_floors_and_chunk_borders_whichever_chunk_comes_first():
    m = _rubble_cave()
    a, b = decor.DecorPlan(m, "cave"), decor.DecorPlan(m, "cave")
    chunks = [(cx, cy) for cy in range(-1, 2) for cx in range(-3, 13)]
    first = [a.chunk(cx, cy) for cx, cy in chunks]
    second = [b.chunk(cx, cy) for cx, cy in reversed(chunks)]
    assert first == list(reversed(second))
    torches = [p for chunk in first for p in chunk if p.kind == "torch"]
    assert len({p.tx // decor.CHUNK for p in torches}) > 1 and len({p.ty for p in torches}) > 1
    for i, t in enumerate(torches):
        for o in torches[i + 1 :]:
            assert abs(t.tx - o.tx) >= decor.TORCH_GAP or abs(t.ty - o.ty) >= decor.TORCH_GAP, (t, o)


def test_torches_burn_only_in_the_caves_and_never_under_water():
    m = _rubble_cave()
    assert [p for p in _all(decor.DecorPlan(m, "cave"), cxs=range(-3, 13)) if p.kind == "torch" and p.ty == 10]
    for world in ("sky", "mars", "deep", "lagoon", "desert"):
        assert not [p for p in _all(decor.DecorPlan(m, world), cxs=range(-3, 13)) if p.kind == "torch"]
    for x in range(-40, 200):
        m.water[(x, 9)] = 0  # a flooded cave floor
    assert not [p for p in _all(decor.DecorPlan(m, "cave"), cxs=range(-3, 13)) if p.kind == "torch" and p.ty == 10]


def test_the_plan_follows_an_edit():
    m = _Map().row(0, 79, 10, "grass")
    plan = decor.plan_for(m, "sky")
    assert decor.plan_for(m, "sky") is plan
    m.row(0, 79, 9, "grass")
    assert decor.plan_for(m, "sky") is not plan


class _Ninja:
    def __init__(self, x: float, y: float, vx: float = 0.0, dashing: int = 0) -> None:
        self.pos = [x, y]
        self.size = (8, 15)
        self.velocity = [vx, 0.0]
        self.dashing = dashing


class _Game:
    def __init__(self, *players: _Ninja) -> None:
        self.players = list(players)
        self.enemies: list = []
        self.projectiles: list = []
        self.scroll = [0.0, 0.0]


def _meadow():
    m = _Map().row(-20, 99, 10, "grass").row(-20, 99, 11, "grass")
    living = ld.LivingDecor(m, "sky")
    trees = [p for p in _all(living.plan, cxs=range(-2, 7)) if p.kind == "tree"]
    return m, living, trees


def _run(living: ld.LivingDecor, game: _Game, frames: int) -> None:
    for _ in range(frames):
        living.update(game)


def test_a_dash_under_a_tree_shakes_it_and_drops_a_burst_of_leaves():
    _m, living, trees = _meadow()
    tree = trees[0]
    game = _Game(_Ninja(tree.tx * 16 + 4, tree.ty * 16 - 15, vx=1.0))
    game.scroll = [tree.x - 200.0, tree.y - 150.0]
    _run(living, game, 60)
    calm = abs(living.state(tree).vel)
    before = len(living.leaves)
    game.players[0].dashing = 10
    game.players[0].velocity[0] = 6.0
    living.update(game)
    assert abs(living.state(tree).vel) > calm + 0.2
    assert len(living.leaves) >= before + ld.LEAF_BURST


def test_leaves_settle_on_the_ground_and_fade():
    _m, living, trees = _meadow()
    tree = trees[0]
    game = _Game()
    game.scroll = [tree.x - 200.0, tree.y - 150.0]
    living._burst(tree, 4.0)
    burst = list(living.leaves)
    _run(living, game, 400)
    assert all(lf.rest >= 0 and lf.y == 10 * 16 - 1 for lf in burst)  # resting on top of the meadow
    _run(living, game, ld.LEAF_REST + ld.LEAF_FADE + 10)
    assert not set(map(id, burst)) & set(map(id, living.leaves))  # faded away


def test_living_decor_is_deterministic_and_leaves_the_simulation_alone():
    from scripts.rng_service import RNGService

    state = RNGService.get().get_state()
    runs = []
    for _ in range(2):
        _m, living, trees = _meadow()
        game = _Game(_Ninja(trees[0].tx * 16, trees[0].ty * 16 - 15, vx=6.0, dashing=10))
        game.scroll = [trees[0].x - 200.0, trees[0].y - 150.0]
        _run(living, game, 300)
        runs.append([(round(lf.x, 4), round(lf.y, 4), lf.rest) for lf in living.leaves])
    assert runs[0] == runs[1] and runs[0]
    assert RNGService.get().get_state() == state


def test_crystals_flash_on_a_dash_or_a_shot_and_brighten_their_light():
    m = _Map().row(0, 159, 10, "mars").row(0, 159, 11, "mars")
    living = ld.LivingDecor(m, "mars")
    crystal = next(p for p in _all(living.plan, cxs=range(10)) if p.kind == "crystal")
    game = _Game(_Ninja(crystal.tx * 16 + 4, crystal.ty * 16 - 15, vx=1.0))
    game.scroll = [crystal.x - 200.0, crystal.y - 150.0]
    _run(living, game, 5)
    assert living.light_boost(crystal.tx, crystal.ty) == (1.0, 1.0)  # walking past: calm
    game.players[0].dashing = 10
    living.update(game)
    radius, strength = living.light_boost(crystal.tx, crystal.ty)
    assert radius > 1.1 and strength > 1.3
    game.players = []
    _run(living, game, 60)
    assert living.state(crystal).flash == 0.0
    game.projectiles = [{"pos": [crystal.x + crystal.w / 2, crystal.y + crystal.h - 4], "vel": [1.5, 0.0]}]
    living.update(game)
    assert living.state(crystal).flash > 0.9


def test_a_torch_flares_while_someone_passes():
    from scripts.lighting import WorldFixtures

    m = _rubble(_Map(), 0, 159, 10)
    living = ld.LivingDecor(m, "cave")
    torch = next(p for p in _all(living.plan, cxs=range(10)) if p.kind == "torch")
    fixtures = WorldFixtures(m, "cave")
    scroll = (torch.x - 200.0, torch.y - 150.0)
    out_calm: list = []
    fixtures.append_lights(out_calm, scroll, 0, living)
    game = _Game(_Ninja(torch.tx * 16, torch.ty * 16 - 15, vx=2.0))
    game.scroll = list(scroll)
    _run(living, game, 20)
    out_lit: list = []
    fixtures.append_lights(out_lit, scroll, 0, living)
    assert len(out_lit) == len(out_calm)
    assert sum(light[2] for light in out_lit) > sum(light[2] for light in out_calm)


def test_everything_stands_on_three_tiles_of_ground():
    m = _Map().row(0, 159, 10, "grass").row(0, 159, 11, "grass").row(40, 41, 4, "grass")  # a 2-wide perch
    m.row(60, 159, 20, "stone")
    for world in ("sky", "cave"):
        plan = decor.DecorPlan(m, world)
        for p in _all(plan, cxs=range(-1, 11)):
            if p.kind in decor.LIVING:
                wide = (-1, 0, 1) if p.kind != "torch" else (0,)  # a torch is one tile wide
                assert all(m.solid_type(p.tx + dx, p.ty) for dx in wide), p
                assert not m.solid_type(p.tx, p.ty - 1)
                assert p.y + p.h == p.ty * 16 + 1 or p.kind == "torch"  # its foot on the ground


@pytest.mark.skipif(not os.path.exists("data/maps/0.json"), reason="campaign maps")
def test_campaign_levels_get_living_decor():
    os.environ["NINJA_GAME_TESTING"] = "1"
    from game import Game

    seen = {}
    for level in (0, 10, 15):
        g = Game(fullscreen=False, level=level)
        world = decor.world_of(g.tilemap)
        plan = decor.plan_for(g.tilemap, world)
        props = plan.props_in(-400, -400, 6000, 3000)
        seen[world] = {p.kind for p in props if p.kind in decor.LIVING}
    assert "tree" in seen["sky"]
    assert {"torch", "crystal"} <= seen["cave"]
    assert "crystal" in seen["mars"]


def test_decor_plan_invalidates_on_in_place_tile_edit():
    from scripts.tilemap import Tilemap

    tm = Tilemap(None, tile_size=16)
    tm.tilemap = {f"{x};10": {"type": "grass", "variant": 1, "pos": [x, 10]} for x in range(40)}
    tm.invalidate_spatial_cache()
    p1 = decor.plan_for(tm, "sky")
    # Replace every grass tile with stone without changing len(tm.tilemap)
    for tile in tm.tilemap.values():
        tile["type"] = "stone"
    tm.invalidate_spatial_cache()
    assert p1.stale(tm, "sky")
    p2 = decor.plan_for(tm, "sky")
    assert p2 is not p1
    assert not any(p.kind == "tree" for p in p2.props_in(0, 0, 640, 320))
