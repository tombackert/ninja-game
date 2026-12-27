"""Enemy kinds (scripts/enemy_kinds.py, scripts/ai/behaviors.py) and level
hazards (scripts/hazards.py): behavior, deaths by touch, the planner's view
and the level builder's API."""

import math
import os

import pygame
import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
pygame.init()

import scripts.collectableManager as cm_module  # noqa: E402
from game import Game  # noqa: E402
from scripts import map_format  # noqa: E402
from scripts.ai.behaviors import THROW_FLAT_VY, TURRET_WINDUP, _cluster_clear, throw_velocity  # noqa: E402
from scripts.enemy_kinds import (  # noqa: E402
    GUNNER,
    JUMPER,
    KINDS,
    PATROL,
    SPAWNER_IDS,
    THROWER,
    TURRET,
    kind_for_variant,
)
from scripts.constants import STOMP_BOUNCE_VELOCITY  # noqa: E402
from scripts.entities import SHOT_POSE_FRAMES, Enemy  # noqa: E402
from scripts.level_cache import list_levels  # noqa: E402
from scripts.hazards import (  # noqa: E402
    CRUMBLE_DELAY,
    CRUMBLE_RETURN,
    FLAME_REACH,
    HazardSystem,
    flame_state,
)
from scripts.safe_start import SAFE_HEIGHT, beside, in_safe_zone, safe_zones  # noqa: E402
from scripts.settings import CAMERA_ZOOM_SIZES, settings  # noqa: E402
from scripts.tilemap import Tilemap  # noqa: E402
from tools.worlds import physics as ph  # noqa: E402
from tools.worlds import roster  # noqa: E402
from tools.worlds.builder import Level  # noqa: E402
from tools.worlds.mapfile import MapLevel  # noqa: E402

FLOOR = 20  # floor row of the test arenas


@pytest.fixture()
def game(tmp_path, monkeypatch):
    monkeypatch.setattr(cm_module, "DATA_FILE", str(tmp_path / "collectables.json"))
    g = Game()
    g.load_level(0)
    arena(g)
    return g


def arena(g, extra=None):
    """A flat stone floor on row FLOOR, x 0..39, plus `extra` tiles; the
    player stands on it at x tile 5, no enemies."""
    tm = {}
    for x in range(40):
        tm[f"{x};{FLOOR}"] = {"type": "stone", "variant": 1, "pos": [x, FLOOR]}
    for (x, y), tile in (extra or {}).items():
        tm[f"{x};{y}"] = {"pos": [x, y], **tile}
    g.tilemap.tilemap = tm
    g.tilemap.offgrid_tiles = []
    g.tilemap.kill_y = g.tilemap.kill_line()
    g.hazards = HazardSystem(g.tilemap)
    g.safe_zones = []  # no safe start unless a test asks for it (safe_start)
    g.enemies = []
    g.projectiles.clear()
    g.dead = 0
    p = g.player
    p.pos = [5 * 16 + 4, FLOOR * 16 - 15]
    p.velocity = [0, 0]
    p.dashing = 0
    p.collisions = {"up": False, "down": True, "right": False, "left": False}
    return g


def enemy_at(g, tx, kind, flip=False):
    e = Enemy(g, (tx * 16 + 4, FLOOR * 16 - 15), (8, 15), 900 + len(g.enemies), kind=kind)
    e.flip = flip
    e.collisions = {"up": False, "down": True, "right": False, "left": False}
    g.enemies.append(e)
    return e


# --- kinds ----------------------------------------------------------------------------------


def test_spawner_variant_names_the_kind():
    assert kind_for_variant(1) is GUNNER
    assert [kind_for_variant(v).name for v in (2, 3, 4, 5, 6)] == ["patrol", "turret", "chaser", "jumper", "thrower"]
    assert kind_for_variant(99) is GUNNER  # unknown: the classic enemy
    assert SPAWNER_IDS == [("spawners", v) for v in range(7)]


def test_game_spawns_each_kind_from_its_spawner(game):
    g = game
    for i, variant in enumerate((1, 2, 3, 4, 5, 6)):
        g.tilemap.tilemap[f"{10 + i * 3};{FLOOR - 1}"] = {
            "type": "spawners",
            "variant": variant,
            "pos": [10 + i * 3, FLOOR - 1],
        }
    spawners = g.tilemap.extract(SPAWNER_IDS)
    kinds = [g._spawn_enemy(s, i).kind.name for i, s in enumerate(spawners)]
    assert sorted(kinds) == sorted(KINDS)


def _pixels(surface):
    return pygame.image.tobytes(surface, "RGB")


def test_each_kind_has_its_own_character(game):
    gunner = {_pixels(img) for img in game.assets["enemy/idle"].images}
    seen = set()
    for kind in KINDS:
        if kind == "gunner":
            continue
        for action in ("idle", "run"):
            frames = game.assets[f"enemy/{kind}/{action}"].images
            assert all(img.get_size() == (20, 22) for img in frames)
            assert len({_pixels(img) for img in frames}) > 1, f"{kind} {action} does not move"
        first = _pixels(game.assets[f"enemy/{kind}/idle"].images[0])
        assert first not in gunner and first not in seen  # not a copy of another kind
        seen.add(first)


def test_turret_scans_locks_on_and_recoils(game):
    e = enemy_at(game, 39, "turret")
    game.player.pos[0] = 39 * 16 - TURRET.sight_x - 40  # out of sight
    e.update(game.tilemap)
    assert e.action == "idle"
    game.player.pos[0] = 30 * 16  # in sight
    e.update(game.tilemap)
    assert e.action == "alert"
    for _ in range(TURRET_WINDUP):
        e.update(game.tilemap)
    assert e.since_shot == 0 and e.action == "shoot"
    assert e.animation.images == game.assets["enemy/turret/shoot"].images
    for _ in range(SHOT_POSE_FRAMES):
        e.update(game.tilemap)
    assert e.action == "alert"


def test_a_kind_without_an_animation_shows_its_idle(game):
    jumper = enemy_at(game, 12, "jumper")
    jumper.set_action("alert")
    assert jumper.animation.images == game.assets["enemy/jumper/idle"].images
    gunner = enemy_at(game, 14, "gunner")
    gunner.set_action("shoot")
    assert gunner.animation.images == game.assets["enemy/idle"].images


def test_one_hop_plays_once_and_a_shot_pose_does_not_loop(game):
    assert not game.assets["enemy/jumper/run"].loop
    assert not game.assets["enemy/thrower/shoot"].loop
    assert game.assets["enemy/patrol/run"].loop


@pytest.mark.parametrize("level", [0, 30])
def test_bullet_speed_is_the_kinds_not_the_levels(game, level):
    old = settings._selected_level
    settings._selected_level = level
    try:
        e = enemy_at(game, 12, "gunner")
        e.policy = type("P", (), {"decide": lambda self, ent, ctx: {"shoot": True, "shoot_direction": 1}})()
        e.update(game.tilemap)
        shots = list(game.projectiles)
        assert len(shots) == 1 and shots[0]["vel"][0] == GUNNER.bullet_speed
    finally:
        settings._selected_level = old


def fire_right(g, kind):
    """The shot an enemy of `kind` at x tile 12 fires to the right."""
    e = enemy_at(g, 12, kind)
    intent = {"throw": (2.0, -2.2)} if kind == "thrower" else {"shoot": True, "shoot_direction": 1}
    e.policy = type("P", (), {"decide": lambda self, ent, ctx: intent})()
    e.update(g.tilemap)
    (shot,) = g.projectiles
    return shot


@pytest.mark.parametrize("kind", ["gunner", "turret"])
def test_a_bullet_fades_and_ends_at_its_kinds_range(game, kind):
    shot = fire_right(game, kind)
    start, max_range = shot["pos"][0], KINDS[kind].max_range
    fresh = next(game.projectiles.get_draw_commands())[0]
    while len(game.projectiles):
        x = shot["pos"][0]
        faded = next(game.projectiles.get_draw_commands())[0]
        game.projectiles.update(game.tilemap, [], [])
    assert max_range - KINDS[kind].bullet_speed <= x - start < max_range
    assert fresh.get_alpha() is None and 100 <= faded.get_alpha() < 200  # dimmed, but still to be seen


def test_a_star_reaches_everybody_its_thrower_aims_at_and_ends_soon_after(game):
    """It used to have no range: one that missed fell on across half the level."""
    assert fire_right(game, "thrower")["max_range"] == THROWER.max_range
    longest = 0.0
    for dx in range(0, THROWER.sight_x, 4):
        for dy in range(-THROWER.sight_y, THROWER.sight_y, 4):
            for vy0 in (THROWER.throw_vy, THROW_FLAT_VY):
                vel = throw_velocity(THROWER, dx, dy, vy_override=vy0) if THROWER.sees(dx, dy) else None
                if vel is None:
                    continue
                (vx, vy), y, flown = vel, 0.0, 0.0
                while y < dy or vy < 0:  # until it falls through the target's height
                    vy += THROWER.throw_gravity
                    y += vy
                    flown += math.hypot(vx, vy)
                longest = max(longest, flown)
    assert longest < THROWER.max_range < longest + 24


@pytest.mark.parametrize("kind", ["gunner", "turret"])
@pytest.mark.parametrize("side", [-1, 1])
def test_a_bullet_reaches_a_player_at_the_edge_of_sight_and_no_further(game, kind, side):
    p, sight = game.player, KINDS[kind].sight_x
    e = enemy_at(game, 20, kind)
    for gap, hits in ((sight - 1, 1), (sight + 24, 0)):
        p.pos[0] = e.pos[0] + side * gap
        p.invulnerable = 0
        r = e.rect()
        speed = side * e.kind.bullet_speed
        game.projectiles.spawn(r.centerx + side * 8, r.centery, speed, "enemy", max_range=e.kind.max_range)
        hit = 0
        while len(game.projectiles):
            hit += game.projectiles.update(game.tilemap, [p], [])["hits_player"]
        assert hit == hits


REACHING = [kind for kind in KINDS.values() if kind.sight_x]  # the kinds that react to the player


@pytest.mark.parametrize("kind", REACHING, ids=lambda kind: kind.name)
def test_an_enemys_reach_is_an_ellipse_inside_the_closest_view(kind):
    a, b = kind.sight_x, kind.sight_y
    assert kind.sees(a - 1, 0) and kind.sees(0, b - 1) and kind.sees(1 - a, 0) and kind.sees(0, 1 - b)
    assert not kind.sees(a, 0) and not kind.sees(0, b)
    assert not kind.sees(a * 0.75, b * 0.75)  # the corner of the box around it
    assert kind.sees(a * 0.75, b * 0.75, reach=1.1)
    width, height = CAMERA_ZOOM_SIZES["closer"]
    assert a <= width / 2 and b <= height / 2  # nobody attacks from outside the picture


def test_unarmed_kinds_never_fire(game):
    e = enemy_at(game, 12, "patrol")
    e.policy = type("P", (), {"decide": lambda self, ent, ctx: {"shoot": True, "shoot_direction": 1}})()
    e.update(game.tilemap)
    assert len(list(game.projectiles)) == 0


def test_patrol_walks_edge_to_edge_without_stopping(game):
    g = arena(game, {(x, FLOOR): {"type": "stone", "variant": 1} for x in range(40)})
    for x in range(14, 40):  # a platform x 0..13
        del g.tilemap.tilemap[f"{x};{FLOOR}"]
    e = enemy_at(g, 8, "patrol")
    turned = 0
    for _ in range(1000):
        before = e.flip
        e.update(g.tilemap)
        turned += e.flip != before
        assert e.rect().centerx < 14 * 16  # never walks off the edge
    assert turned >= 2


def test_turret_fires_on_a_fixed_beat(game):
    e = enemy_at(game, 14, "turret")
    shots = []
    for frame in range(1, 400):
        before = len(list(game.projectiles))
        e.update(game.tilemap)
        if len(list(game.projectiles)) > before:
            shots.append(frame)
    assert shots[0] == TURRET_WINDUP + 1
    assert {b - a for a, b in zip(shots, shots[1:])} == {TURRET.fire_period}
    assert e.flip  # faces the player (to its left)


def test_turret_is_silent_out_of_sight(game):
    e = enemy_at(game, 39, "turret")
    game.player.pos[0] = 39 * 16 - TURRET.sight_x - 40
    for _ in range(300):
        e.update(game.tilemap)
    assert len(list(game.projectiles)) == 0


def test_a_cluster_spreads_its_shots(game):
    a = enemy_at(game, 12, "gunner")
    b = enemy_at(game, 13, "gunner")
    far = enemy_at(game, 30, "gunner")
    assert _cluster_clear(b)
    a.since_shot = 0
    assert not _cluster_clear(b)
    assert _cluster_clear(far)


def test_chaser_wakes_runs_at_the_player_and_stops_at_the_edge(game):
    g = arena(game)
    for x in range(20, 40):  # floor x 0..19
        del g.tilemap.tilemap[f"{x};{FLOOR}"]
    e = enemy_at(g, 15, "chaser")
    g.player.pos[0] = 7 * 16  # 8 tiles away, in sight
    e.update(g.tilemap)
    assert e.awake and e.pos[0] < 15 * 16 + 4
    g.player.pos[0] = 30 * 16  # over the gap to the right
    for _ in range(200):
        e.update(g.tilemap)
    assert e.rect().right <= 20 * 16 + 8  # waits at the edge


def test_jumper_hops_and_turns_before_a_gap(game):
    g = arena(game)
    e = enemy_at(g, 10, "jumper")
    ys = []
    for _ in range(240):
        e.update(g.tilemap)
        ys.append(e.pos[1])
    assert min(ys) < FLOOR * 16 - 15 - 16  # hops higher than a tile
    for x in range(12, 40):  # now a gap right after x 11
        g.tilemap.tilemap.pop(f"{x};{FLOOR}", None)
    e.pos = [10 * 16 + 4, FLOOR * 16 - 15]
    e.velocity = [0, 0]
    e.flip = False
    e.cooldown = 0
    e.collisions["down"] = True
    for _ in range(400):
        e.update(g.tilemap)
        assert e.pos[1] < FLOOR * 16  # never falls into the gap
    assert JUMPER.hop_velocity < 0


def test_touch_kinds_hurt_unless_dashing(game):
    p = game.player
    e = enemy_at(game, 5, "patrol")
    e.pos = list(p.pos)
    assert p.touch_damage() == ("enemy", e.rect().centerx)
    p.dashing = 60
    assert p.touch_damage() is None
    p.dashing = 0
    e.kind = GUNNER  # bullets, not touch
    assert p.touch_damage() is None
    assert PATROL.contact and not GUNNER.contact


def test_touching_a_patrol_costs_a_life_not_a_respawn(game):
    p = game.player
    e = enemy_at(game, 5, "patrol")
    e.pos = [p.pos[0] + 6, p.pos[1]]  # just right of the player
    lives, pos = p.lives, list(p.pos)
    game.step()
    assert not game.dead
    assert p.lives == lives - 1
    assert p.invulnerable > 0 and p.velocity[0] < 0 and p.velocity[1] < 0  # thrown left and up
    assert abs(p.pos[0] - pos[0]) < 16  # still where it happened
    for _ in range(30):  # blinking: touching it again costs nothing
        e.pos = list(p.pos)
        game.step()
    assert p.lives == lives - 1


def test_a_shield_takes_a_touch_hit(game):
    p = game.player
    p.grant_run_gear("Shield")
    assert p.shield_ready is True
    assert p.take_hit("enemy", p.rect().centerx + 4)
    assert p.run_shield == 0 and p.invulnerable > 0
    assert not p.take_hit("enemy", p.rect().centerx + 4)  # still blinking


def test_bullets_miss_a_blinking_player(game):
    p = game.player
    lives = p.lives
    p.invulnerable = 30
    r = p.rect()
    game.projectiles.spawn(r.centerx, r.centery, 0.0, "enemy")
    game.projectiles.update(game.tilemap, [p], [])
    assert p.lives == lives
    p.invulnerable = 0
    game.projectiles.update(game.tilemap, [p], [])
    assert p.lives == lives - 1 and p.invulnerable > 0


def drop_onto(g, e, vy=3.0):
    """Put the player just above enemy `e`, falling."""
    p = g.player
    p.pos = [e.pos[0], e.pos[1] - 16]
    p.velocity = [0, vy]
    p.collisions = {"up": False, "down": False, "right": False, "left": False}
    return p


@pytest.mark.parametrize("kind", ["patrol", "gunner", "turret", "chaser", "jumper", "thrower"])
def test_landing_on_an_enemy_kills_it_and_bounces(game, kind):
    e = enemy_at(game, 8, kind)
    p = drop_onto(game, e)
    lives, coins = p.lives, game.cm.coins
    game.step()
    assert e not in game.enemies
    assert p.lives == lives and p.invulnerable == 0
    assert p.velocity[1] == STOMP_BOUNCE_VELOCITY
    assert game.cm.coins == coins + 1


def test_a_bounce_is_lighter_than_a_jump(game):
    e = enemy_at(game, 8, "patrol")
    p = drop_onto(game, e)
    game.step()
    top = p.pos[1]
    for _ in range(40):
        game.step()
        top = min(top, p.pos[1])
    bounce = e.pos[1] - 16 - top
    assert 0 < bounce < 16 * 2  # up a little, less than a jump's height


def test_jumping_up_into_a_patrol_is_a_hit_not_a_stomp(game):
    e = enemy_at(game, 8, "patrol")
    e.pos[1] -= 40  # up in the air (it does not fall far in one frame)
    p = game.player
    p.pos = [e.pos[0], e.pos[1] + 6]  # head inside its feet, going up
    p.velocity = [0, -3]
    p.collisions = {"up": False, "down": False, "right": False, "left": False}
    lives = p.lives
    game.step()
    assert e in game.enemies
    assert p.lives == lives - 1


def test_a_predicting_client_bounces_but_leaves_the_kill_to_the_server(game):
    game.predicting = True
    e = enemy_at(game, 8, "patrol")
    p = drop_onto(game, e)
    lives, coins = p.lives, game.cm.coins
    game.step()
    assert e in game.enemies and e.stomped
    assert p.velocity[1] == STOMP_BOUNCE_VELOCITY
    for _ in range(5):  # rising out of it: the stomped enemy does not hurt
        game.step()
    assert p.lives == lives and game.cm.coins == coins


def test_the_server_credits_the_stomper():
    from scripts.network.headless_game import HeadlessGame

    hg = HeadlessGame(level=0)
    p = hg.add_player(1)
    p.pos[1] -= 48  # in the air above its spawn
    e = Enemy(hg, (p.pos[0], p.pos[1] + 16), (8, 15), 999, kind="patrol")
    hg.enemies = [e]
    hg.collectables = {}
    p.velocity = [0, 3.0]
    p.air_time = 5
    hg.simulate_tick()
    assert e not in hg.enemies
    assert p.mp_coins == 1 and p.velocity[1] == STOMP_BOUNCE_VELOCITY


# --- safe start -----------------------------------------------------------------------------


def safe_start(g):
    """Make where the player stands (x tile 5) the level's start."""
    g.safe_zones = safe_zones(g.tilemap, [g.player.pos])
    return g.safe_zones[0]


def test_start_zone_covers_the_floor_near_the_spawn(game):
    top = (FLOOR - SAFE_HEIGHT) * 16
    assert safe_start(game) == pygame.Rect(1 * 16, top, 9 * 16, SAFE_HEIGHT * 16)  # 4 tiles either side
    arena(game, {(7, FLOOR - 1): {"type": "stone", "variant": 1}})  # a wall at x 7
    del game.tilemap.tilemap[f"3;{FLOOR}"]  # a gap at x 3
    assert safe_start(game) == pygame.Rect(4 * 16, top, 3 * 16, SAFE_HEIGHT * 16)


def test_nothing_hurts_a_player_at_the_start(game):
    p = game.player
    zone = safe_start(game)
    e = enemy_at(game, 5, "patrol")
    e.pos = list(p.pos)
    assert p.touch_damage() is None
    game.enemies = []
    lives = p.lives
    for vx, kind, vy, gravity in ((-2.0, "bullet", 0.0, 0.0), (-1.0, "star", -2.2, 0.08)):
        game.projectiles.spawn(zone.right + 30, p.rect().centery, vx, "enemy", vy=vy, gravity=gravity, kind=kind)
        for _ in range(120):
            game.step()
        assert not list(game.projectiles)  # gone at the edge of the zone
    assert p.lives == lives and p.invulnerable == 0
    p.pos[0] = zone.right + 8  # stepped out: hurts again
    e = enemy_at(game, 0, "patrol")
    e.pos = list(p.pos)
    assert p.touch_damage() == ("enemy", e.rect().centerx)


@pytest.mark.parametrize("kind", ["patrol", "gunner", "chaser", "jumper", "thrower"])
def test_enemies_keep_out_of_the_start(game, kind):
    zone = safe_start(game)
    game.player.pos[0] = zone.right + 4  # just outside, so a chaser comes
    e = enemy_at(game, 14, kind, flip=True)  # facing the start
    for _ in range(900):
        e.update(game.tilemap)
        assert not zone.collidepoint(e.rect().center)


@pytest.mark.parametrize("kind", ["gunner", "turret", "thrower", "chaser"])
def test_enemies_leave_a_player_at_the_start_alone(game, kind):
    safe_start(game)
    e = enemy_at(game, 12, kind, flip=True)  # in sight, facing the player
    x = e.pos[0]
    for _ in range(600):
        e.update(game.tilemap)
    assert not list(game.projectiles)
    if kind == "chaser":
        assert e.pos[0] == x  # does not run at them
    if kind == "gunner":
        return  # wanders at random: may never face the player again
    game.safe_zones = []  # the same spot, not the start: attacked
    for _ in range(600):
        e.update(game.tilemap)
    assert list(game.projectiles) or e.pos[0] < x


def test_standing_at_the_start_of_any_level_is_safe(game):
    """Before the safe start, an idle player lost lives in 15 of the 41 levels then."""
    for level in list_levels():
        game.load_level(level)
        game.replay.ghost = None
        p = game.player
        lives = p.lives
        for _ in range(900):
            game.step()
        assert (p.lives, game.dead) == (lives, 0), f"level {level}"


def test_standing_at_any_banner_or_flag_is_safe(game):
    for level in list_levels():
        game.load_level(level)
        game.replay.ghost = None
        p = game.player
        for x, y in [cp.respawn for cp in game.checkpoints] + [flag.topleft for flag in game.flags]:
            assert in_safe_zone(game, (x + 4, y + 8)), f"level {level}"
            for e in game.enemies:
                assert not in_safe_zone(game, e.rect().center), f"level {level}: {e.kind.name} at {e.pos}"
            p.pos, p.velocity, p.air_time = [x + 4, y + 1], [0, 0], 0
            lives = p.lives
            for _ in range(300):  # (it is GameState that ends the level at the flag)
                game.step()
            assert (p.lives, game.dead) == (lives, 0), f"level {level} at {(x, y)}"


def test_no_enemy_of_the_campaign_spawns_beside_a_banner_or_a_flag():
    """Whoever reaches one is safe there."""
    for level in list_levels():
        ml = MapLevel.load(level)
        enemies = [xy for xy, (type_, variant) in ml.objects.items() if type_ == "spawners" and variant != 0]
        for goal in [*ml.checkpoint_tiles, ml.flag_tile]:
            assert [xy for xy in enemies if beside(xy, goal)] == [], f"level {level}: beside {goal}"


def test_the_builder_refuses_an_enemy_beside_the_banner_or_the_flag():
    for goal in ("checkpoint", "flag"):
        for x, fits in ((14, False), (15, True)):  # 4 and 5 tiles from it
            lv = Level(9012, "stone")
            lv.rect(0, 20, 30, 23)
            lv.enemy(x, 19, "patrol")
            getattr(lv, goal)(10, 19)
            if fits:
                lv._check_hazards()
            else:
                with pytest.raises(ValueError, match="beside the banner or flag"):
                    lv._check_hazards()


def test_the_server_keeps_every_spawn_banner_and_flag_safe():
    from scripts.network.headless_game import HeadlessGame

    hg = HeadlessGame(level=0)
    p = hg.add_player(1)
    assert len(hg.safe_zones) == len(hg._spawn_points) + len(hg.checkpoints) + len(hg.flags)
    assert hg.safe_zones[0].collidepoint(p.rect().center)
    assert all(in_safe_zone(hg, flag.center) for flag in hg.flags)
    e = Enemy(hg, tuple(p.pos), (8, 15), 999, kind="patrol")
    hg.enemies = [e]
    hg.collectables = {}
    lives = p.lives
    for _ in range(60):
        hg.simulate_tick()
    assert p.lives == lives


# --- hazards --------------------------------------------------------------------------------


def test_spikes_hurt_on_their_points_only(game):
    g = arena(game, {(7, FLOOR - 1): {"type": "spikes", "variant": 0}})
    hz = g.hazards
    assert hz.lethal(pygame.Rect(7 * 16 + 4, FLOOR * 16 - 15, 8, 15), 0) == "spikes"
    assert hz.lethal(pygame.Rect(7 * 16 + 4, FLOOR * 16 - 15 - 9, 8, 15), 0) is None  # above the points
    p = g.player
    lives = p.lives
    p.pos[0] = 7 * 16 - 9
    g.movement = [False, True]
    for _ in range(30):
        g.step()
        if p.lives < lives:
            break
    assert p.lives == lives - 1 and not g.dead and p.velocity[1] < 0  # thrown up, off the points


def test_flame_beat():
    assert flame_state(0) == "burn"
    assert flame_state(47) == "burn"
    assert flame_state(48) == "off"
    assert flame_state(100) == "warn"
    assert flame_state(10, period=60, on=20, phase=50) == "burn"  # (10 + 50) % 60 == 0


def test_flame_reaches_three_tiles_and_stops_at_rock(game):
    g = arena(
        game,
        {
            (10, FLOOR - 1): {"type": "flamejet", "variant": 0},  # fires up
            (20, FLOOR - 1): {"type": "flamejet", "variant": 0},
            (20, FLOOR - 3): {"type": "stone", "variant": 1},  # a ceiling 2 tiles up
        },
    )
    jets = {j.pos[0]: j for j in g.hazards.jets}
    assert len(jets[10].cells) == FLAME_REACH
    assert jets[20].cells == [(20, FLOOR - 2)]
    above = pygame.Rect(10 * 16 + 4, (FLOOR - 3) * 16, 8, 15)
    assert g.hazards.lethal(above, 0) == "flame"
    assert g.hazards.lethal(above, 60) is None  # off


def test_crumbling_block_falls_and_comes_back(game):
    g = arena(game, {(5, FLOOR): {"type": "crumble", "variant": 0}})
    hz = g.hazards
    p = g.player
    hz.update([p])
    assert g.tilemap.tilemap[f"5;{FLOOR}"]["variant"] == 1  # cracked
    for _ in range(CRUMBLE_DELAY):
        hz.update([p])
    assert f"5;{FLOOR}" not in g.tilemap.tilemap
    p.collisions["down"] = False
    p.pos[1] = FLOOR * 16  # inside the hole: it must not close on the player
    for _ in range(CRUMBLE_RETURN + 5):
        hz.update([p])
    assert f"5;{FLOOR}" not in g.tilemap.tilemap
    p.pos[1] = 0
    hz.update([p])
    assert g.tilemap.tilemap[f"5;{FLOOR}"]["variant"] == 0


def test_respawn_restores_fallen_blocks(game):
    g = arena(game, {(5, FLOOR): {"type": "crumble", "variant": 0}})
    for _ in range(CRUMBLE_DELAY + 1):
        g.hazards.update([g.player])
    assert f"5;{FLOOR}" not in g.tilemap.tilemap
    g.hazards.restore()
    assert g.tilemap.tilemap[f"5;{FLOOR}"]["variant"] == 0


def test_crumbling_blocks_restore_from_a_snapshot(game):
    """The cracks are world state: a snapshot taken mid-fall brings back the
    same blocks cracked and fallen, and they come back on the same tick."""
    from scripts.snapshot import SnapshotService

    g = arena(game, {(5, FLOOR): {"type": "crumble", "variant": 0}, (6, FLOOR): {"type": "crumble", "variant": 0}})
    hz = g.hazards
    g.player.pos[0] = 5 * 16 + 12  # on both blocks
    hz.update([g.player])
    g.player.pos[0] = 0
    for _ in range(CRUMBLE_DELAY + 5):
        hz.update([g.player])
    snap = SnapshotService.capture(g)
    assert len(snap.crumbles) == 2 and set(hz.fallen) == {f"5;{FLOOR}", f"6;{FLOOR}"}

    hz.restore()
    hz.sync_clock(0)
    assert not hz.fallen and f"5;{FLOOR}" in g.tilemap.tilemap

    SnapshotService.restore(g, snap)
    assert set(hz.fallen) == {f"5;{FLOOR}", f"6;{FLOOR}"} and f"5;{FLOOR}" not in g.tilemap.tilemap
    back = hz.cracks[f"5;{FLOOR}"].back
    while hz.clock < back - 1:
        hz.update([g.player])
    assert f"5;{FLOOR}" not in g.tilemap.tilemap
    hz.update([g.player])
    assert g.tilemap.tilemap[f"5;{FLOOR}"]["variant"] == 0 and not hz.cracks


def test_client_keeps_a_block_away_while_the_server_does(game):
    """A multiplayer client takes the server's cracks; a block the server kept
    away past its time (somebody was inside) waits for the server to put it back."""
    g = arena(game, {(5, FLOOR): {"type": "crumble", "variant": 0}})
    hz = g.hazards
    index = hz.crumble_keys.index(f"5;{FLOOR}")
    g.player.pos[1] = 0  # nobody near the block

    hz.load_crumble_state([[index, 100]], server_clock=110)
    hz.sync_clock(140)
    hz.settle_crumbles(occupants=[g.player])
    assert f"5;{FLOOR}" in hz.fallen
    hz.sync_clock(hz.cracks[f"5;{FLOOR}"].back)
    hz.settle_crumbles(occupants=[g.player])
    assert f"5;{FLOOR}" in g.tilemap.tilemap  # due and free: back as on the server

    hz.load_crumble_state([[index, 100]], server_clock=400)  # the server still keeps it away
    hz.sync_clock(410)
    hz.settle_crumbles(occupants=[g.player])
    assert f"5;{FLOOR}" in hz.fallen
    hz.load_crumble_state([], server_clock=411)  # ... until it puts it back
    hz.settle_crumbles(occupants=[g.player])
    assert g.tilemap.tilemap[f"5;{FLOOR}"]["variant"] == 0


def test_hazard_tiles_are_solid_where_they_should_be():
    tm = Tilemap(None)
    for i, t in enumerate(("crumble", "flamejet", "spikes")):
        tm.tilemap[f"{i};0"] = {"type": t, "variant": 0, "pos": [i, 0]}
    assert tm.solid_check((0, 0)) and tm.solid_check((16, 0))
    assert not tm.solid_check((32, 0))


# --- the planner's model --------------------------------------------------------------------


def test_planner_physics_dies_on_spikes():
    tiles = {f"{x};10": {"type": "stone", "variant": 1, "pos": [x, 10]} for x in range(20)}
    tiles["8;9"] = {"type": "spikes", "variant": 0, "pos": [8, 9]}
    terrain = ph.solids_from_map(tiles)
    assert (8, 9) in terrain.lethal and (8, 9) not in terrain
    s = ph.spawn_state(5 * 16, 10 * 16 - 15)
    dead = False
    for _ in range(80):
        s, _down, dead = ph.step(s, 1, terrain)
        if dead:
            break
    assert dead and 7 * 16 < s[ph.X] < 9 * 16
    # the same walk on the same floor without the spikes lives
    calm = ph.Terrain(set(terrain))
    assert not calm.lethal
    s = ph.spawn_state(5 * 16, 10 * 16 - 15)
    for _ in range(80):
        s, _down, dead = ph.step(s, 1, calm)
        assert not dead


def test_terrain_copy_keeps_spikes():
    t = ph.Terrain({(0, 1)}, None, {(0, 0): [(0, 9, 16, 7)]})
    assert ph.Terrain(t, {}).lethal == t.lethal


# --- builder and cast -----------------------------------------------------------------------


def test_builder_writes_kinds_and_hazards():
    lv = Level(99, "stone")
    lv.rect(0, 10, 30, 10)
    lv.spawn(1, 9)
    lv.enemy(5, 9, "turret")
    lv.enemy(20, 9)  # cast picks
    lv.spikes(8, 9, 9)
    lv.spikes(12, 11, facing="down")
    lv.crumble(14, 10, 15)
    lv.flamejet(25, 10, "up", period=90, on=30, phase=15)
    tm = lv.to_json()["map_data"]["tilemap"]
    assert tm["5;9"]["variant"] == TURRET.variant
    assert tm["20;9"]["variant"] == KINDS[roster.cast(99, lv.is_solid, 20, 9)].variant
    assert tm["8;9"] == {"type": "spikes", "variant": 0, "pos": [8, 9]}
    assert tm["12;11"]["variant"] == 1
    assert tm["14;10"] == {"type": "crumble", "variant": 0, "pos": [14, 10]}
    assert tm["25;10"] == {"type": "flamejet", "variant": 0, "pos": [25, 10], "period": 90, "on": 30, "phase": 15}
    terrain = lv.solids()
    assert (14, 10) in terrain and (25, 10) in terrain and (8, 9) in terrain.lethal
    assert lv.stats()["enemies"] == 2
    with pytest.raises(ValueError):
        lv.flamejet(26, 10, on=200, period=100)
    with pytest.raises(ValueError):
        lv.enemy(1, 1, "dragon")


def test_cast_follows_intro_and_spot():
    def flat(x, y):  # endless floor at row 10
        return y == 10

    def ledge(x, y):  # a 2-tile ledge
        return y == 10 and x in (0, 1)

    assert {roster.cast(0, flat, x, 9) for x in range(200)} == {"patrol"}
    assert roster.cast(0, ledge, 0, 9) == "patrol"  # no turret (or gunner) in level 0 yet
    assert roster.cast(1, ledge, 0, 9) == "gunner"
    assert roster.cast(20, ledge, 0, 9) == "turret"
    cast40 = {roster.cast(40, flat, x, 9) for x in range(400)}
    assert cast40 == set(KINDS)
    assert roster.cast(17, flat, 33, 9) == roster.cast(17, flat, 33, 9)  # stable


def test_enemies_burn_in_flames_and_walk_around_spikes(game):
    g = arena(
        game, {(10, FLOOR - 1): {"type": "flamejet", "variant": 0}, (20, FLOOR - 1): {"type": "spikes", "variant": 0}}
    )
    burning = enemy_at(g, 10, "patrol")
    burning.pos[1] -= 16  # stands on the nozzle, in its flame
    walker = enemy_at(g, 18, "patrol")
    g.player.pos[0] = 2 * 16
    g.step()
    assert burning not in g.enemies and walker in g.enemies
    for _ in range(300):
        walker.update(g.tilemap)
        assert walker.rect().right <= 20 * 16  # turns before the spikes


# --- thrower --------------------------------------------------------------------------------


@pytest.mark.parametrize("dx,dy", [(120, 0), (-150, 0), (90, -25), (200, 80), (-60, 30)])
def test_thrown_star_comes_down_on_the_target(dx, dy):
    from scripts.ai.behaviors import throw_velocity
    from scripts.enemy_kinds import THROWER

    vx, vy = throw_velocity(THROWER, dx, dy)
    x = y = 0.0
    while y < dy or vy < 0:  # until it falls through the target's height
        vy += THROWER.throw_gravity
        x += vx
        y += vy
    assert abs(x - dx) < 4


def test_thrower_does_not_throw_out_of_reach():
    from scripts.ai.behaviors import throw_velocity
    from scripts.enemy_kinds import THROWER

    assert throw_velocity(THROWER, 0, -200) is None  # far above
    assert throw_velocity(THROWER, 90, -40) is None  # above the top of its arc
    assert throw_velocity(THROWER, 400, 0) is None  # too far


def test_thrower_paces_and_throws_stars_on_a_beat(game):
    from scripts.ai.behaviors import TURRET_WINDUP
    from scripts.enemy_kinds import THROWER

    e = enemy_at(game, 15, "thrower")
    game.player.pos[0] = 15 * 16 - 120  # in sight, in reach, to the left
    xs, throws = [], []
    for frame in range(1, 400):
        before = len(list(game.projectiles))
        e.update(game.tilemap)
        xs.append(e.pos[0])
        if len(list(game.projectiles)) > before:
            throws.append(frame)
    assert throws[0] == TURRET_WINDUP + 1
    assert {b - a for a, b in zip(throws, throws[1:])} == {THROWER.fire_period}
    star = list(game.projectiles)[-1]
    assert star["kind"] == "star" and star["vel"][0] < 0 and star["gravity"] == THROWER.throw_gravity
    home = 15 * 16 + 4
    assert max(xs) - min(xs) > 3 * 16  # paces...
    assert home - THROWER.pace - 2 <= min(xs) and max(xs) <= home + THROWER.pace + 2  # ...around home


def test_a_thrown_star_hits_the_player(game):
    p = game.player
    enemy_at(game, 12, "thrower")
    lives = p.lives
    for _ in range(300):
        game.step()
        if p.lives < lives:
            break
    assert p.lives == lives - 1


def test_snapshot_keeps_a_stars_arc(game):
    from scripts.snapshot import SnapshotService

    game.projectiles.spawn(100, 100, -2.0, "enemy", vy=-2.2, gravity=0.08, kind="star")
    snap = SnapshotService.capture(game)
    data = SnapshotService.serialize(snap)
    restored = SnapshotService.deserialize(data)
    game.projectiles.clear()
    SnapshotService.restore(game, restored)
    star = list(game.projectiles)[0]
    assert star["vel"] == [-2.0, -2.2] and star["gravity"] == 0.08 and star["kind"] == "star"


# --- behavior & placement fixes -------------------------------------------------------------


def test_turret_and_gunner_do_not_shoot_through_walls(game):
    wall = {(10, FLOOR - 1): {"type": "stone", "variant": 1}, (10, FLOOR - 2): {"type": "stone", "variant": 1}}
    g = arena(game, wall)
    turret = enemy_at(g, 15, "turret")
    gunner = enemy_at(g, 16, "gunner")
    for _ in range(250):
        turret.update(g.tilemap)
        gunner.update(g.tilemap)
    assert len(list(g.projectiles)) == 0
    assert not turret.awake and not gunner.awake


def test_gunner_locks_on_telegraphs_and_fires_in_clear_sight(game):
    from scripts.ai.behaviors import GUNNER_AIM_FRAMES

    e = enemy_at(game, 14, "gunner")
    for _ in range(GUNNER_AIM_FRAMES + 2):
        e.update(game.tilemap)
    assert len(list(game.projectiles)) == 1
    assert e.flip  # faced the player to the left
    assert e.walking > 0  # repositions after firing


def test_chaser_does_not_camp_edge_across_gap_and_returns_home(game):
    from scripts.ai.behaviors import CHASER_EDGE_PATIENCE

    g = arena(game)
    for x in range(11, 14):  # 3-tile chasm between player (x=5) and chaser platform (x=14..39)
        del g.tilemap.tilemap[f"{x};{FLOOR}"]
    e = enemy_at(g, 18, "chaser")
    home_x = e.pos[0]
    # Player at x=5 is 13 tiles away (dx=-208) -> out of sight; move to x=10 (8 tiles away across gap)
    g.player.pos[0] = 10 * 16 + 4  # dx = -128 (within sight_x=144, > CHASER_GAP_WAKE_X=64)
    for _ in range(60):
        e.update(g.tilemap)
    assert not e.awake and abs(e.pos[0] - home_x) < 2  # does not prematurely camp the cliff edge

    # Player crosses onto chaser's platform -> chaser wakes and charges!
    g.player.pos[0] = 15 * 16 + 4
    for _ in range(30):
        e.update(g.tilemap)
    assert e.awake and e.pos[0] < home_x - 10

    # Player retreats back across the gap -> chaser hits edge, waits briefly, then returns home
    g.player.pos[0] = 9 * 16
    for _ in range(CHASER_EDGE_PATIENCE + 120):
        e.update(g.tilemap)
    assert not e.awake and e.pos[0] > 15 * 16


def test_thrower_does_not_throw_into_low_ceiling(game):
    ceiling = {(x, FLOOR - 2): {"type": "stone", "variant": 1} for x in range(4, 22)}
    g = arena(game, ceiling)
    e = enemy_at(g, 15, "thrower")
    for _ in range(250):
        e.update(g.tilemap)
    assert len(list(g.projectiles)) == 0


def test_jumper_turns_away_from_low_ceiling_overhang(game):
    # Low ceiling on the right (x=11..20), open sky on the left
    overhang = {(x, FLOOR - 2): {"type": "stone", "variant": 1} for x in range(11, 22)}
    g = arena(game, overhang)
    e = enemy_at(g, 10, "jumper", flip=False)
    e.update(g.tilemap)
    assert e.flip  # turned left toward open sky instead of bonking the overhang


def test_patrols_turn_away_instead_of_overlapping(game):
    a = enemy_at(game, 10, "patrol", flip=False)
    b = enemy_at(game, 12, "patrol", flip=True)
    for _ in range(120):
        a.update(game.tilemap)
        b.update(game.tilemap)
    assert a.pos[0] < b.pos[0] - 4  # never passed through / stacked on each other


def test_projectiles_slow_down_in_water(game):
    g = arena(game)
    g.tilemap.water = {(x, FLOOR - 1): 0 for x in range(40)}
    p = g.projectiles.spawn(100.0, (FLOOR - 1) * 16 + 8, 2.0, "enemy")
    g.projectiles.update(g.tilemap, [], [])
    assert p["pos"][0] < 102.0 and p["pos"][0] > 100.5


def test_roster_respects_headroom_runway_water_and_level_41():
    def low_ceil(x, y):
        return y == 10 or y == 7  # headroom = 2

    def short_plat(x, y):
        return y == 10 and 0 <= x < 6  # run = 6

    def open_floor(x, y):
        return y == 10

    assert "thrower" not in {roster.cast(25, low_ceil, x, 9) for x in range(200)}
    assert "chaser" not in {roster.cast(25, short_plat, x, 9) for x in range(6)}
    assert {roster.cast(41, open_floor, x, 9) for x in range(100)} == {"patrol"}
    assert [roster.stage_of(level) for level in (0, 41, 1, 42, 9, 40)] == [0, 0, 1, 8, 9, 40]
    assert "chaser" in {roster.cast(9, open_floor, x, 9) for x in range(200)}
    assert {roster.cast(25, open_floor, x, 9, in_water=lambda _x, _y: True) for x in range(50)} == {"turret"}


def test_campaign_maps_have_clean_enemy_placements():
    from scripts.enemy_kinds import BY_VARIANT, ENEMY_VARIANTS
    from scripts.tilemap import PHYSICS_TILES
    from scripts.water import water_from_rows

    for level in list_levels():
        md = map_format.load(f"data/maps/{level}.json")["map_data"]
        tm = md["tilemap"]
        water = water_from_rows(md.get("water", []))

        def is_solid(x, y, _tm=tm):
            t = _tm.get(f"{x};{y}")
            return t is not None and t["type"] in PHYSICS_TILES

        for t in tm.values():
            if t["type"] == "spawners" and t["variant"] in ENEMY_VARIANTS:
                x, y = int(t["pos"][0]), int(t["pos"][1])
                kind = BY_VARIANT[t["variant"]].name
                assert is_solid(x, y + 1), f"level {level}: {kind} at ({x},{y}) has no floor"
                if (x, y) in water:
                    assert kind == "turret", f"level {level}: non-turret {kind} at ({x},{y}) underwater"
                if level == 0:
                    continue  # the tutorial's gallery: each kind on show in a sealed chamber, 5 wide, 3 high
                if kind == "thrower":
                    assert roster.headroom(is_solid, x, y) >= 4, f"level {level}: thrower at ({x},{y}) low ceiling"
                if kind == "chaser":
                    # Levels 1-10 and 41 are drawn by hand: their labyrinth corridors are 6 tiles long
                    shortest = 6 if level <= 10 or level == 41 else 8
                    run = roster.ground_run(is_solid, x, y)
                    assert run >= shortest, f"level {level}: chaser at ({x},{y}) short platform"
