"""Comprehensive tests for deterministic moving elements:
Moving Platforms, Patrolling Sawblades, and Spring Pads (scripts/hazards.py).

Covers:
- Pure tick-driven determinism (`oscillation`, `pos_at`, `center_at`, replay parity)
- Moving platform riding (horizontal, vertical up/down, diagonal, zero jitter)
- Platform edge cases (jump-through from below, jumping off, walking off edge,
  wall-block safety during carry, ceiling-clip safety, no double-carry, grapple release)
- Patrolling sawblades (fair inset circular hitbox, damage + knockback, Super Star
  immunity, enemy shredding, AI avoidance)
- Spring pads (UP/DOWN/LEFT/RIGHT launches, jump upgrade, no double-trigger,
  Moon Boots recharge, enemy bounce, zero RNG consumption)
- Snapshot / rollback / respawn / multiplayer server-client clock lockstep
- Rendering, lighting, editor assets, Level builder export, and campaign maps
"""

from __future__ import annotations

import os

import pygame
import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
pygame.init()

import scripts.collectableManager as cm_module  # noqa: E402
from game import Game  # noqa: E402
from scripts import map_format  # noqa: E402
from scripts.constants import (  # noqa: E402
    SAW_HIT_RADIUS,
    SPRING_SIDE_VX,
    SPRING_VELOCITY,
)
from scripts.entities import Enemy  # noqa: E402
from scripts.hazards import (  # noqa: E402
    DOWN,
    LEFT,
    MOVING_PLATFORM,
    RIGHT,
    SAWBLADE,
    SPRING,
    UP,
    HazardSystem,
    MovingPlatform,
    Sawblade,
    oscillation,
)
from scripts.level_cache import list_levels  # noqa: E402
from scripts.lighting import collect_lights  # noqa: E402
from scripts.network.headless_game import HeadlessGame  # noqa: E402
from scripts.rng_service import RNGService  # noqa: E402
from scripts.snapshot import SnapshotService  # noqa: E402
from scripts.tilemap import DYNAMIC_TILES, PHYSICS_TILES  # noqa: E402
from tools.worlds.builder import Level  # noqa: E402
from tools.worlds.hazard_check import check_route  # noqa: E402

FLOOR = 20


@pytest.fixture()
def game(tmp_path, monkeypatch):
    monkeypatch.setattr(cm_module, "DATA_FILE", str(tmp_path / "collectables.json"))
    g = Game(fullscreen=False)
    g.load_level(0)
    arena(g)
    return g


def arena(g, extra=None):
    tm = {}
    for x in range(40):
        tm[f"{x};{FLOOR}"] = {"type": "stone", "variant": 1, "pos": [x, FLOOR]}
    for (x, y), tile in (extra or {}).items():
        tm[f"{x};{y}"] = {"pos": [x, y], **tile}
    g.tilemap.tilemap = tm
    g.tilemap.offgrid_tiles = []
    g.tilemap.water = {}
    g.tilemap.invalidate_spatial_cache()
    g.tilemap.kill_y = g.tilemap.kill_line()
    g.hazards = HazardSystem(g.tilemap)
    g.safe_zones = []
    g.enemies = []
    g.projectiles.clear()
    g.dead = 0
    g.tick = 0
    p = g.player
    p.pos = [5 * 16 + 4, FLOOR * 16 - 15]
    p.velocity = [0, 0]
    p.dashing = 0
    p.invulnerable = 0
    p.star_timer = 0
    p.grapple_point = None
    p.collisions = {"up": False, "down": True, "right": False, "left": False}
    return g


# --- 1. Deterministic oscillation & pure pos(tick) -----------------------------------------


def test_oscillation_endpoints_and_periodicity():
    for motion in ("sine", "linear"):
        assert oscillation(0, 120, 0, motion) == pytest.approx(0.0, abs=1e-9)
        assert oscillation(60, 120, 0, motion) == pytest.approx(1.0, abs=1e-9)
        assert oscillation(120, 120, 0, motion) == pytest.approx(0.0, abs=1e-9)
        for t in range(120):
            assert oscillation(t, 120, 17, motion) == pytest.approx(oscillation(t + 120, 120, 17, motion), abs=1e-12)


def test_platform_and_saw_positions_are_pure_functions_of_tick():
    plat = MovingPlatform({"pos": [10, 10], "dx": 4, "dy": -2, "period": 120, "phase": 15, "width": 3})
    saw = Sawblade({"pos": [12, 8], "dx": 3, "dy": 0, "period": 90, "phase": 7})
    for t in (0, 1, 17, 45, 60, 119, 250):
        assert plat.pos_at(t) == plat.pos_at(t)
        assert plat.pos_at(t) == plat.pos_at(t + plat.period)
        assert saw.center_at(t) == saw.center_at(t + saw.period)


# --- 2. Moving platforms: riding, landing, jump-through, safety --------------------------


def test_horizontal_moving_platform_carries_standing_player(game):
    g = arena(
        game,
        {
            (8, FLOOR - 3): {
                "type": MOVING_PLATFORM,
                "variant": 0,
                "dx": 5,
                "dy": 0,
                "width": 3,
                "period": 120,
                "phase": 0,
                "motion": "linear",
            }
        },
    )
    plat = g.hazards.platforms[0]
    p = g.player
    # Place player standing squarely on platform at tick 0
    pr0 = plat.rect_at(0)
    p.pos = [float(pr0.x + 12), float(pr0.top - p.size[1])]
    p.velocity = [0, 0]
    start_x = p.pos[0]

    for _ in range(60):  # half period: platform moves +5 tiles (+80 px)
        g.step()
        pr = plat.rect_at(g.hazards.clock)
        assert p.rect().bottom == pr.top, f"detached at tick {g.hazards.clock}"
        assert p.air_time == 0

    assert p.pos[0] == pytest.approx(start_x + 80.0, abs=1.0)

    # Second half period: returns cleanly to start_x
    for _ in range(60):
        g.step()
        pr = plat.rect_at(g.hazards.clock)
        assert p.rect().bottom == pr.top

    assert p.pos[0] == pytest.approx(start_x, abs=1.0)


def test_vertical_elevator_carries_player_up_and_down_without_jitter(game):
    g = arena(
        game,
        {
            (8, FLOOR - 2): {
                "type": MOVING_PLATFORM,
                "variant": 1,
                "dx": 0,
                "dy": -4,
                "width": 3,
                "period": 120,
                "phase": 0,
                "motion": "linear",
            }
        },
    )
    plat = g.hazards.platforms[0]
    p = g.player
    pr0 = plat.rect_at(0)
    p.pos = [float(pr0.x + 12), float(pr0.top - p.size[1])]
    p.velocity = [0, 0]

    for _ in range(120):
        g.step()
        pr = plat.rect_at(g.hazards.clock)
        assert p.rect().bottom == pr.top, f"lost elevator contact at tick {g.hazards.clock}"
        assert p.collisions["down"] is True
        assert p.air_time == 0
        assert p.jumps == 1


def test_player_jumps_up_through_one_way_platform_and_lands_on_top(game):
    g = arena(
        game,
        {
            (5, FLOOR - 2): {
                "type": MOVING_PLATFORM,
                "variant": 0,
                "dx": 0,
                "dy": 0,
                "width": 3,
                "period": 120,
            }
        },
    )
    plat = g.hazards.platforms[0]
    p = g.player
    # Start on stone floor underneath the platform
    p.pos = [float(plat.x0 + 10), float(FLOOR * 16 - p.size[1])]
    p.velocity = [0, 0]
    p.jumps = 1
    p.jump()
    assert p.velocity[1] < 0

    landed = False
    for _ in range(90):
        g.step()
        if p.collisions["down"] and p.rect().bottom == plat.rect_at(g.hazards.clock).top:
            landed = True
            break
    assert landed, "player should pass up through one-way platform and land on its top"


def test_player_can_jump_cleanly_off_descending_platform(game):
    g = arena(
        game,
        {
            (8, FLOOR - 6): {
                "type": MOVING_PLATFORM,
                "variant": 1,
                "dx": 0,
                "dy": 4,  # moving downward during first half
                "width": 3,
                "period": 120,
                "motion": "linear",
            }
        },
    )
    plat = g.hazards.platforms[0]
    p = g.player
    pr0 = plat.rect_at(0)
    p.pos = [float(pr0.x + 12), float(pr0.top - p.size[1])]
    # Ride downward 15 frames first
    for _ in range(15):
        g.step()
    assert p.jumps == 1
    y_before_jump = p.pos[1]
    assert p.jump() is True
    for _ in range(5):
        g.step()
    assert p.pos[1] < y_before_jump - 8, "player should lift off cleanly when jumping from descending platform"


def test_moving_platform_never_clips_player_into_static_wall_or_ceiling(game):
    # Wall at x=12, platform sweeps from x=8..13 right into the wall
    wall = {
        (12, FLOOR - 4): {"type": "stone", "variant": 1},
        (12, FLOOR - 3): {"type": "stone", "variant": 1},
        (12, FLOOR - 2): {"type": "stone", "variant": 1},
        (8, FLOOR - 3): {
            "type": MOVING_PLATFORM,
            "variant": 0,
            "dx": 5,
            "dy": 0,
            "width": 2,
            "period": 60,
            "motion": "linear",
        },
    }
    g = arena(game, wall)
    plat = g.hazards.platforms[0]
    p = g.player
    p.pos = [float(plat.x0 + 8), float(plat.y0 - p.size[1])]
    wall_rect = pygame.Rect(12 * 16, (FLOOR - 4) * 16, 16, 48)
    for _ in range(40):
        g.step()
        assert not p.rect().colliderect(wall_rect), "platform must never shove player into static wall"


def test_upward_platform_never_clips_player_into_ceiling(game):
    # Static ceiling at y = FLOOR - 4; platform rises right through y = FLOOR - 3..FLOOR - 5
    extra = {
        (8, FLOOR - 4): {"type": "stone", "variant": 1},
        (9, FLOOR - 4): {"type": "stone", "variant": 1},
        (8, FLOOR - 1): {
            "type": MOVING_PLATFORM,
            "variant": 1,
            "dx": 0,
            "dy": -5,
            "width": 2,
            "period": 60,
            "motion": "linear",
        },
    }
    g = arena(game, extra)
    plat = g.hazards.platforms[0]
    p = g.player
    p.pos = [float(plat.x0 + 8), float(plat.y0 - p.size[1])]
    ceil_rect = pygame.Rect(8 * 16, (FLOOR - 4) * 16, 32, 16)
    for _ in range(40):
        g.step()
        assert not p.rect().colliderect(ceil_rect), "rising platform must never clip player into ceiling"


def test_enemy_rides_moving_platform_and_turns_at_edge(game):
    g = arena(
        game,
        {
            (10, FLOOR - 3): {
                "type": MOVING_PLATFORM,
                "variant": 0,
                "dx": 4,
                "dy": 0,
                "width": 4,
                "period": 120,
                "motion": "linear",
            }
        },
    )
    plat = g.hazards.platforms[0]
    pr0 = plat.rect_at(0)
    e = Enemy(g, (pr0.x + 24, pr0.top - 15), (8, 15), 999, kind="patrol")
    g.enemies.append(e)
    for _ in range(60):
        g.step()
    pr = plat.rect_at(g.hazards.clock)
    assert e.rect().bottom == pr.top
    assert pr.left - 4 <= e.rect().centerx <= pr.right + 4


# --- 3. Patrolling sawblades -------------------------------------------------------------


def test_sawblade_hurts_player_and_respects_super_star_and_inset_hitbox(game):
    g = arena(
        game,
        {
            (8, FLOOR - 1): {
                "type": SAWBLADE,
                "variant": 0,
                "dx": 4,
                "dy": 0,
                "period": 60,
                "motion": "linear",
            }
        },
    )
    saw = g.hazards.saws[0]
    # Check inset circular hitbox fairness: corner outside radius must not hit
    cx, cy = saw.center_at(0)
    far_corner = pygame.Rect(int(cx + SAW_HIT_RADIUS + 1), int(cy + SAW_HIT_RADIUS + 1), 8, 8)
    assert not saw.hits_rect(far_corner, 0)

    # Stand in the saw's patrol path -> player takes a hit
    p = g.player
    p.pos = [float(10 * 16), float(FLOOR * 16 - p.size[1])]
    lives_before = p.lives
    for _ in range(40):
        g.step()
        if p.lives < lives_before:
            break
    assert p.lives == lives_before - 1

    # With Super Star active, player is immune to sawblades
    p.pos = [float(10 * 16), float(FLOOR * 16 - p.size[1])]
    p.invulnerable = 0
    p.grant_super_star()
    lives_star = p.lives
    for _ in range(60):
        g.step()
    assert p.lives == lives_star


def test_sawblade_shreds_enemies(game):
    g = arena(
        game,
        {
            (8, FLOOR - 1): {
                "type": SAWBLADE,
                "variant": 2,  # stationary saw at (8, FLOOR-1)
                "dx": 0,
                "dy": 0,
            }
        },
    )
    e = Enemy(g, (8 * 16 + 4, FLOOR * 16 - 15), (8, 15), 998, kind="turret")
    g.enemies.append(e)
    g.step()
    assert len(g.enemies) == 0 and not e.alive


# --- 4. Spring pads ----------------------------------------------------------------------


def test_up_spring_launches_player_without_double_trigger_or_rng_consumption(game):
    g = arena(game, {(7, FLOOR - 1): {"type": SPRING, "variant": UP}})
    p = g.player
    p.pos = [float(7 * 16 + 4), float(FLOOR * 16 - p.size[1])]
    p.velocity = [0, 0]

    # Verify spring FX never perturbs simulation RNG
    rng = RNGService.get()
    rng.seed(12345)
    state_before = rng.get_state()
    pad = g.hazards.springs[0]
    assert pad.trigger(p, 10, g) is True
    assert rng.get_state() == state_before
    assert p.velocity[1] == pytest.approx(SPRING_VELOCITY)
    assert p.air_time == 5
    # Second trigger on same/next frame while rising fast must NOT re-trigger
    assert pad.trigger(p, 11, g) is False

    # Confirm high arc (~6+ tiles)
    min_y = p.pos[1]
    for _ in range(60):
        g.step()
        min_y = min(min_y, p.pos[1])
    assert (FLOOR * 16 - p.size[1]) - min_y > 85.0


def test_side_spring_launches_horizontally(game):
    g = arena(game, {(7, FLOOR - 1): {"type": SPRING, "variant": RIGHT}})
    p = g.player
    p.pos = [float(7 * 16 + 2), float(FLOOR * 16 - p.size[1])]
    p.velocity = [0, 0]
    g.step()
    assert p.velocity[0] > SPRING_SIDE_VX - 0.5
    assert p.velocity[1] < 0


def test_spring_recharges_moon_boots_and_cancels_dash(game):
    g = arena(game, {(7, FLOOR - 1): {"type": SPRING, "variant": UP}})
    p = g.player
    p.grant_run_gear("Moon Boots")
    p.air_jumps = 0
    p.dashing = 55
    p.pos = [float(7 * 16 + 4), float(FLOOR * 16 - p.size[1])]
    g.step()
    assert p.air_jumps >= 1
    assert p.dashing == 0


# --- 5. Determinism, Snapshots, Multiplayer lockstep -------------------------------------


def test_snapshot_restore_syncs_hazard_clock_and_replays_identically(game):
    g = arena(
        game,
        {
            (8, FLOOR - 3): {
                "type": MOVING_PLATFORM,
                "variant": 0,
                "dx": 4,
                "dy": 0,
                "width": 3,
                "period": 120,
            },
            (14, FLOOR - 1): {
                "type": SAWBLADE,
                "variant": 0,
                "dx": 3,
                "dy": 0,
                "period": 90,
            },
        },
    )
    plat = g.hazards.platforms[0]
    p = g.player
    p.pos = [float(plat.x0 + 12), float(plat.y0 - p.size[1])]

    for _ in range(25):
        g.step()
    snap = SnapshotService.capture(g)

    for _ in range(40):
        g.step()
    end_pos_1 = list(p.pos)
    end_clock_1 = g.hazards.clock

    SnapshotService.restore(g, snap)
    assert g.hazards.clock == snap.tick
    for _ in range(40):
        g.step()
    assert list(p.pos) == end_pos_1
    assert g.hazards.clock == end_clock_1


def test_headless_server_locks_hazard_clock_to_round_elapsed():
    hg = HeadlessGame(level=2, mode="race")
    hg.add_player(1, "P1")
    hg.phase = "playing"
    hg.round_elapsed = 0
    for expected in range(1, 35):
        hg.simulate_tick()
        assert hg.round_elapsed == expected
        assert hg.hazards.clock == expected


# --- 6. Rendering, lighting, builder, hazard_check, campaign maps ------------------------


def test_render_and_lighting_do_not_crash_or_mutate_rng(game):
    g = arena(
        game,
        {
            (6, FLOOR - 3): {"type": MOVING_PLATFORM, "variant": 0, "dx": 4, "dy": 0, "width": 3},
            (10, FLOOR - 2): {"type": SAWBLADE, "variant": 0, "dx": 3, "dy": 0},
            (14, FLOOR - 1): {"type": SPRING, "variant": UP},
        },
    )
    rng = RNGService.get()
    rng.seed(777)
    before = rng.get_state()

    g.scroll = [0, 0]
    g.atmosphere.world = "cave"
    surf = pygame.Surface((320, 180), pygame.SRCALPHA)
    for t in (0, 15, 30, 60):
        g.hazards.sync_clock(t)
        g.hazards.render(surf, offset=(0, 0))
    lights = collect_lights(g, g.atmosphere)
    assert len(lights) >= 2  # platform glow + saw hub glow
    assert rng.get_state() == before
    # Ensure dynamic tiles are skipped in static tilemap chunk builds
    assert DYNAMIC_TILES == {MOVING_PLATFORM, SAWBLADE, SPRING, "flag", "checkpoint"}


def test_builder_exports_moving_elements_and_hazard_check_catches_saw():
    lv = Level(99, "stone")
    lv.rect(0, 10, 20, 11)
    lv.spawn(2, 9)
    lv.moving_platform(5, 7, dx=4, dy=0, width=3, period=120)
    lv.sawblade(10, 9, dx=0, dy=0, period=90)
    lv.spring(15, 9, facing="up")
    lv.flag(18, 9)

    data = lv.to_json()
    tm = data["map_data"]["tilemap"]
    assert tm["5;7"]["type"] == MOVING_PLATFORM and tm["5;7"]["dx"] == 4
    assert tm["10;9"]["type"] == SAWBLADE
    assert tm["15;9"]["type"] == SPRING and tm["15;9"]["variant"] == UP

    # Walking straight into stationary saw at (10, 9) must be flagged by hazard_check
    frames = [(1, 0, 0)] * 160
    problems = check_route(tm, (2 * 16, 9 * 16), frames, lv.solids())
    assert any(prob.startswith("saw:") for prob in problems)


def test_campaign_maps_moving_elements_integrity():
    """Moving elements are placed by design (the tutorial, the editor, a level
    script), never sprinkled in: those there are well formed."""
    total_plats = total_saws = total_springs = 0
    for lid in list_levels():
        md = map_format.load(f"data/maps/{lid}.json")["map_data"]
        tm = md["tilemap"]
        for t in tm.values():
            tt = t["type"]
            if tt == MOVING_PLATFORM:
                total_plats += 1
                assert int(t.get("period", 180)) >= 2
                assert int(t.get("width", 3)) >= 1
            elif tt == SAWBLADE:
                total_saws += 1
                assert int(t.get("period", 120)) >= 2
            elif tt == SPRING:
                total_springs += 1
                tx, ty = int(t["pos"][0]), int(t["pos"][1])
                if t.get("variant", UP) == UP:
                    below = tm.get(f"{tx};{ty + 1}")
                    assert below is not None and below["type"] in PHYSICS_TILES
    assert total_plats >= 2  # the tutorial's, at least
    assert total_saws >= 1


# --- 7. Independent Audit Regression Tests -----------------------------------------------


def test_grapple_hook_from_moving_platform_does_not_cancel_on_frame_1(game):
    # Wall at x=16, platform at x=8..11
    extra = {
        (8, FLOOR - 3): {"type": MOVING_PLATFORM, "variant": 0, "dx": 2, "dy": 0, "width": 3, "period": 120},
        (16, FLOOR - 5): {"type": "stone", "variant": 1},
        (16, FLOOR - 4): {"type": "stone", "variant": 1},
        (16, FLOOR - 3): {"type": "stone", "variant": 1},
    }
    g = arena(game, extra)
    plat = g.hazards.platforms[0]
    p = g.player
    p.grant_run_weapon("Grapple Hook")
    p.shoot_cooldown = 0
    p.flip = False
    p.pos = [float(plat.x0 + 8), float(plat.y0 - p.size[1])]
    p.velocity = [0, 0]

    res = p.shoot()
    assert res is not None and res.spawned, f"shoot returned {res}, rw={p.run_weapon}, cd={p.shoot_cooldown}"
    assert p.grapple_point is not None
    x0 = p.pos[0]
    g.step()
    assert p.grapple_point is not None, "grapple must not be cancelled by moving platform on frame 1"
    assert p.pos[0] > x0 + 2.0


def test_patrol_enemy_actually_walks_across_moving_platform(game):
    g = arena(
        game,
        {(10, FLOOR - 3): {"type": MOVING_PLATFORM, "variant": 0, "dx": 0, "dy": 0, "width": 5, "period": 120}},
    )
    plat = g.hazards.platforms[0]
    pr0 = plat.rect_at(0)
    e = Enemy(g, (pr0.x + 24, pr0.top - 15), (8, 15), 997, kind="patrol")
    g.enemies.append(e)
    xs = []
    for _ in range(40):
        g.step()
        xs.append(round(e.pos[0], 1))
    assert max(xs) - min(xs) >= 12.0, f"patrol enemy should walk on platform, got xs={xs[:10]}"
    assert e.rect().bottom == plat.rect_at(g.hazards.clock).top


def test_jumper_enemy_hops_on_moving_platform(game):
    g = arena(
        game,
        {(10, FLOOR - 3): {"type": MOVING_PLATFORM, "variant": 0, "dx": 0, "dy": 0, "width": 5, "period": 120}},
    )
    plat = g.hazards.platforms[0]
    pr0 = plat.rect_at(0)
    e = Enemy(g, (pr0.x + 32, pr0.top - 15), (8, 15), 996, kind="jumper")
    g.enemies.append(e)
    hopped = False
    for _ in range(90):
        g.step()
        if e.velocity[1] < -1.0:
            hopped = True
            break
    assert hopped, "jumper enemy should recognize moving platform as grounded and hop"


def test_falling_entity_not_dragged_horizontally_before_landing(game):
    g = arena(
        game,
        {
            (8, FLOOR - 4): {
                "type": MOVING_PLATFORM,
                "variant": 0,
                "dx": 6,
                "dy": 0,
                "width": 3,
                "period": 30,
                "motion": "linear",
            }
        },
    )
    plat = g.hazards.platforms[0]
    p = g.player
    # Fast-falling player grazing prev_top + 2 while NOT grounded
    p.pos = [float(plat.x0 + 10), float(plat.y0 + 2 - p.size[1])]
    p.velocity = [0, 3.0]
    p.collisions["down"] = False
    x0 = p.pos[0]
    g.hazards.update([p], g)
    assert p.pos[0] == x0, "fast-falling non-standing entity must not be dragged horizontally by platform"


def test_burn_enemies_saw_does_not_mutate_rng_service(game):
    g = arena(game, {(8, FLOOR - 1): {"type": SAWBLADE, "variant": 2, "dx": 0, "dy": 0}})
    e = Enemy(g, (8 * 16 + 4, FLOOR * 16 - 15), (8, 15), 995, kind="turret")
    g.enemies.append(e)
    rng = RNGService.get()
    rng.seed(99)
    before = rng.get_state()
    burned = g.hazards.burn_enemies(g.enemies, g)
    assert burned == 1
    assert rng.get_state() == before


def test_dash_into_up_spring_does_not_super_fling_horizontally(game):
    g = arena(game, {(7, FLOOR - 1): {"type": SPRING, "variant": UP}})
    p = g.player
    p.pos = [float(6 * 16 + 10), float(FLOOR * 16 - p.size[1])]
    p.flip = False
    p.dash()
    g.step()
    assert p.velocity[1] == pytest.approx(SPRING_VELOCITY)
    assert abs(p.velocity[0]) <= 1.5, f"dash into UP spring must decelerate horizontal speed, got {p.velocity[0]}"


def test_enemy_launched_by_side_spring_decelerates(game):
    g = arena(game, {(7, FLOOR - 1): {"type": SPRING, "variant": RIGHT}})
    e = Enemy(g, (7 * 16 + 2, FLOOR * 16 - 15), (8, 15), 994, kind="turret")
    g.enemies.append(e)
    g.step()
    assert e.velocity[0] > 3.0
    for _ in range(60):
        g.step()
    assert e.velocity[0] == 0.0, "enemy horizontal spring velocity must decay via friction"


def test_wall_adjacent_springs_do_not_trigger_wall_slide_clamp(game):
    # Wall at x=8; LEFT spring mounted at (7, FLOOR-3), DOWN spring at (7, FLOOR-5)
    extra = {
        (8, FLOOR - 5): {"type": "stone", "variant": 1},
        (8, FLOOR - 4): {"type": "stone", "variant": 1},
        (8, FLOOR - 3): {"type": "stone", "variant": 1},
        (7, FLOOR - 3): {"type": SPRING, "variant": LEFT},
        (7, FLOOR - 5): {"type": SPRING, "variant": DOWN},
    }
    g = arena(game, extra)
    p = g.player
    # Touch DOWN spring right next to right wall
    p.pos = [float(8 * 16 - p.size[0]), float((FLOOR - 5) * 16 + 2)]
    p.velocity = [1.0, -1.0]
    p.air_time = 10
    g.step()
    assert not p.wall_slide
    assert p.velocity[1] >= 3.0, f"DOWN spring next to wall must not clamp to 0.5, got {p.velocity[1]}"

    # Touch LEFT spring on right wall
    p.pos = [float(8 * 16 - p.size[0]), float((FLOOR - 3) * 16 + 1)]
    p.velocity = [1.0, 0.0]
    p.air_time = 10
    g.step()
    assert not p.wall_slide
    assert p.velocity[0] < -3.0


def test_moon_boots_jump_cannot_downgrade_up_spring_launch(game):
    g = arena(game, {(7, FLOOR - 1): {"type": SPRING, "variant": UP}})
    p = g.player
    p.grant_run_gear("Moon Boots")
    p.pos = [float(7 * 16 + 4), float(FLOOR * 16 - p.size[1])]
    g.step()
    assert p.velocity[1] == pytest.approx(SPRING_VELOCITY)
    air_before = p.air_jumps
    # Pressing jump immediately while rising faster than air_vy must be ignored
    assert not p.jump()
    assert p.velocity[1] == pytest.approx(SPRING_VELOCITY)
    assert p.air_jumps == air_before


def test_custom_low_power_up_spring_does_not_multi_trigger(game):
    g = arena(game, {(7, FLOOR - 1): {"type": SPRING, "variant": UP, "power": 3.2}})
    p = g.player
    pad = g.hazards.springs[0]
    p.pos = [float(7 * 16 + 4), float(FLOOR * 16 - p.size[1])]
    assert pad.trigger(p, 10, g) is True
    assert p.velocity[1] == pytest.approx(-3.2)
    assert pad.trigger(p, 11, g) is False


def test_snapshot_restore_preserves_exact_hazard_clock_when_diverged_from_tick(game):
    g = arena(game, {(8, FLOOR - 3): {"type": MOVING_PLATFORM, "variant": 0, "dx": 4, "dy": 0, "period": 120}})
    g.tick = 500
    g.hazards.sync_clock(20)
    snap = SnapshotService.capture(g)
    assert snap.hazard_clock == 20
    data = SnapshotService.serialize(snap)
    rt = SnapshotService.deserialize(data)
    assert rt.hazard_clock == 20

    g.hazards.sync_clock(95)
    SnapshotService.restore(g, rt)
    assert g.hazards.clock == 20


def test_replay_ghost_rides_moving_platform_and_stays_silent_on_springs(game):
    from scripts.replay import ReplayData, ReplayGhost

    g = arena(
        game,
        {
            (8, FLOOR - 3): {
                "type": MOVING_PLATFORM,
                "variant": 0,
                "dx": 4,
                "dy": 0,
                "width": 3,
                "period": 60,
                "motion": "linear",
            },
            (15, FLOOR - 1): {"type": SPRING, "variant": UP},
        },
    )
    plat = g.hazards.platforms[0]
    pr0 = plat.rect_at(0)
    rdata = ReplayData(level="0", skin="default", seed=0, duration_frames=30, inputs=[], snapshots={})
    ghost = ReplayGhost(g, rdata)
    ghost.entity.pos = [float(pr0.x + 12), float(pr0.top - ghost.entity.size[1])]
    ghost.entity.collisions["down"] = True
    start_x = ghost.entity.pos[0]

    for _ in range(10):
        g.step()
        ghost.step()
    assert ghost.entity.pos[0] > start_x + 15.0, "ghost should ride moving platform"

    # Ghost touching spring must NOT emit live sparks or animate live coil
    pad = g.hazards.springs[0]
    sparks_before = len(g.sparks)
    ghost.entity.pos = [float(15 * 16 + 4), float(FLOOR * 16 - ghost.entity.size[1])]
    ghost.entity.velocity = [0, 0]
    ghost.step()
    assert pad.triggered_at < 0
    assert len(g.sparks) == sparks_before


def test_server_and_client_prediction_match_jumping_off_diagonal_platform(game):
    # Diagonal platform on HeadlessGame vs single-player/client prediction order
    hg = HeadlessGame(level=0, mode="race")
    hg.tilemap.tilemap = {f"{x};{FLOOR}": {"type": "stone", "variant": 1, "pos": [x, FLOOR]} for x in range(40)}
    hg.tilemap.tilemap["8;17"] = {
        "type": MOVING_PLATFORM,
        "variant": 2,
        "pos": [8, 17],
        "dx": 4,
        "dy": -4,
        "width": 3,
        "period": 60,
        "motion": "linear",
    }
    hg.tilemap.invalidate_spatial_cache()
    hg.tilemap.kill_y = hg.tilemap.kill_line()
    hg.hazards = HazardSystem(hg.tilemap)
    hg.phase = "playing"
    hg.round_elapsed = 0
    p_srv = hg.add_player(1, "P1")
    pr0 = hg.hazards.platforms[0].rect_at(0)
    p_srv.pos = [float(pr0.x + 12), float(pr0.top - p_srv.size[1])]
    p_srv.velocity = [0, 0]
    p_srv.jumps = 1
    p_srv.collisions["down"] = True

    # Mirror setup in single-player Game (same order as client prediction)
    g = arena(
        game,
        {
            (8, 17): {
                "type": MOVING_PLATFORM,
                "variant": 2,
                "dx": 4,
                "dy": -4,
                "width": 3,
                "period": 60,
                "motion": "linear",
            }
        },
    )
    p_cli = g.player
    p_cli.pos = list(p_srv.pos)
    p_cli.velocity = [0, 0]
    p_cli.jumps = 1
    p_cli.collisions["down"] = True

    # Both jump on tick 1 while moving right
    hg._pending_steps[1] = [((1, 0), ["jump"])]
    hg.simulate_tick()

    p_cli.jump()
    g.movement = [False, True]
    g.step()

    assert p_srv.pos == pytest.approx(p_cli.pos, abs=1e-6)
    assert p_srv.velocity == pytest.approx(p_cli.velocity, abs=1e-6)
