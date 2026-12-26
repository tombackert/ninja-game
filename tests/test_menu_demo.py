"""The title screen's living backdrop (scripts/menu_demo.py, tools/gen_menu_clips.py)."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402
import pytest  # noqa: E402

from scripts import menu_demo  # noqa: E402
from scripts.entity_id import EntityIDGenerator  # noqa: E402
from scripts.rng_service import RNGService  # noqa: E402

SIZE = (1280, 720)
CLIP_FRAMES = 420  # tools/gen_menu_clips.py


@pytest.fixture(autouse=True)
def _fresh_demo():
    pygame.init()
    if pygame.display.get_surface() is None:
        pygame.display.set_mode(SIZE)
    menu_demo.reset()
    yield
    menu_demo.reset()


def _clips():
    return list(menu_demo.load_clips())


def _clip(level, world="sky", score=1.0):
    return {"id": f"{level}-x", "level": level, "world": world, "score": score, "seed": 0, "inputs": []}


def test_inputs_round_trip_through_their_compact_form():
    frames = [(1, True, False, False), (1, False, False, False), (0, False, True, False), (-1, False, False, True)]
    frames += [(-1, False, False, False)] * 5
    assert menu_demo.expand(menu_demo.compress(frames)) == frames


def test_a_levels_world_comes_from_its_sky():
    assert menu_demo.world_of(0) == "sky"
    assert menu_demo.world_of(9) == "cave"
    assert menu_demo.world_of(14) == "desert"
    assert menu_demo.world_of(15) == "mars"
    assert menu_demo.world_of(21) == "sea"
    assert menu_demo.world_of("no such map") == "sky"


def test_the_menu_shows_every_world_as_often_as_the_next():
    clips = [_clip(3, score=1), _clip(7, score=5), _clip(8, score=3), _clip(14, "desert"), _clip(20, "mars")]
    pool = menu_demo.clip_pool(clips=clips)
    # One world after the other, each world's best clip first; the desert
    # and mars play their one clip again while the sky shows its next
    assert [c["level"] for c in pool] == [7, 14, 20, 8, 14, 20, 3, 14, 20]
    assert [c["world"] for c in menu_demo.clip_pool(clips=clips, first=1)][:3] == ["desert", "mars", "sky"]
    assert menu_demo.clip_pool(clips=[]) == []


def test_the_shipped_clips_show_every_world():
    clips = _clips()
    assert {c["world"] for c in clips} == set(menu_demo.WORLDS)


def test_the_shipped_clips_are_short_and_a_level_gives_away_little():
    clips = _clips()
    by_level: dict = {}
    for c in clips:
        assert len(menu_demo.expand(c["inputs"])) <= CLIP_FRAMES  # 7 s
        assert c["world"] == menu_demo.world_of(c["level"])
        by_level.setdefault(c["level"], []).append(c["start"])
    for starts in by_level.values():
        assert len(starts) <= 2
        assert len(starts) < 2 or abs(starts[0] - starts[1]) >= CLIP_FRAMES  # they do not overlap


def test_every_shipped_clip_plays_without_a_fall():
    """The clips are checked when they are cut; the game has to play them the same."""
    clips = _clips()
    demo = menu_demo.MenuDemo(clips[:1])
    for clip in clips:
        with demo._own_randomness():
            demo._start(clip)
            while demo.frame < len(demo.frames):
                demo.simulate()
                assert not demo.game.dead, f"clip {clip['id']} falls at frame {demo.frame}"
                assert not demo.game.endpoint, f"clip {clip['id']} shows the flag"


def test_on_a_floor_the_ninja_runs_and_stands_it_does_not_fall():
    """Put back on the recorded path every frame, the game would never feel
    the floor: the ninja would walk in its falling pose, arms up. A landing
    may show it for the one frame before the game lands it."""
    clips = _clips()
    demo = menu_demo.MenuDemo(clips[:1])
    for clip in clips:
        with demo._own_randomness():
            demo._start(clip)
            in_air_pose = 0
            while demo.frame < len(demo.frames):
                demo.simulate()
                if demo.standing and demo.game.player.action in ("fall", "jump"):
                    in_air_pose += 1
                    assert in_air_pose < 2, f"clip {clip['id']} falls on a floor at frame {demo.frame}"
                else:
                    in_air_pose = 0


def test_each_clip_shows_the_skin_picked_since_the_demo_began(monkeypatch):
    from scripts.settings import settings

    first, second = _clips()[:2]
    monkeypatch.setattr(settings, "selected_skin", 0)
    demo = menu_demo.MenuDemo([first, second])
    monkeypatch.setattr(settings, "selected_skin", 3)
    with demo._own_randomness():
        demo._start(second)
    assert demo.game.playerSkin == 3


def test_the_demo_leaves_the_shared_rng_and_ids_where_they_were():
    rng, ids = RNGService.get(), EntityIDGenerator.get()
    rng.seed(1234)
    ids.reset(77)
    before = rng.get_state(), ids.get_state()
    demo = menu_demo.MenuDemo(_clips()[:2])
    surface = pygame.Surface(SIZE)
    for _ in range(120):
        demo.update()
        demo.render(surface)
    assert (rng.get_state(), ids.get_state()) == before


def test_the_demo_is_silent_unhittable_and_keeps_nothing(tmp_path, monkeypatch):
    from scripts import collectableManager

    demo = menu_demo.MenuDemo(_clips()[:1])
    g = demo.game
    assert isinstance(g.audio, menu_demo._Silent)
    assert isinstance(g.replay, menu_demo._NoReplay)
    demo.update()
    # Invulnerable, but never long enough to blink
    assert g.player.invulnerable > 0 and not g.player.blink_hidden()
    # Coins the demo picks up never reach the player's save
    save = tmp_path / "collectables.json"
    monkeypatch.setattr(collectableManager, "DATA_FILE", str(save))
    g.cm.coins += 5
    g.cm.save_collectables()
    assert not save.exists()


def test_a_clip_starts_where_it_was_cut_and_the_next_follows_after_a_fade():
    first, second = _clips()[:2]
    demo = menu_demo.MenuDemo([first, second])
    assert demo.game.level == first["level"]
    assert demo.game.player.pos == first["state"]["pos"]
    for _ in range(len(demo.frames) + 60):  # a kill's hit-stop holds the clip for a few frames
        demo.update()
        if demo.clip is second:
            break
    assert demo.clip is second and demo.frame == 0
    assert demo.game.level == second["level"]
    assert demo.game.player.pos == second["state"]["pos"]
    assert demo.fade_alpha() == 255  # it fades in


def test_every_other_jump_gets_a_flip():
    class Ninja:
        jump_kind = "jump"
        velocity = [1.0, -3.0]
        collisions = {"down": False}
        air_time = 5
        wall_slide = False
        rolls = 0

        def roll(self):
            self.rolls += 1

    p, flips = Ninja(), menu_demo.Flips()
    for _ in range(4):
        flips.jumped(p)
        p.velocity = [1.0, -3.0]
        flips.before_step(p)  # still rising fast
        p.velocity = [1.0, -1.5]
        flips.before_step(p)
    assert p.rolls == 2


def test_the_recorded_path_is_a_smooth_curve_through_its_snapshots():
    track = {
        0: {"pos": [0.0, 0.0], "velocity": [0.0, -3.0]},
        10: {"pos": [20.0, -15.0], "velocity": [0.0, 0.0]},
        20: {"pos": [40.0, 0.0], "velocity": [0.0, 3.0]},
    }
    times = sorted(track)
    # Through every snapshot ...
    for t in times[:-1]:
        assert menu_demo.path_at(times, track, t)[0] == pytest.approx(track[t]["pos"])
    # ... rising to the apex and back: up and down as recorded (velocity),
    # sideways at the pace of the snapshots (walking is not in the velocity)
    pos, vel = menu_demo.path_at(times, track, 5)
    assert -15 < pos[1] < 0 and vel[1] < 0
    assert vel[0] == pytest.approx(2.0, abs=0.3)
    assert menu_demo.path_at(times, track, 25) is None  # past the recording


def test_the_ninja_is_never_put_inside_a_wall_and_stands_on_a_floor_below():
    demo = menu_demo.MenuDemo(_clips()[:1])
    g, p = demo.game, demo.game.player
    tile = g.tilemap.tile_size
    floor = next(r for r in g.tilemap.physics_rects_around(p.pos) if r.top >= p.rect().bottom - 1)
    above = [float(floor.left), float(floor.top - p.size[1] - 1)]  # hovering 1 px over it
    assert menu_demo.free_spot(g, p, above) == ([above[0], float(floor.top - p.size[1])], True)
    assert menu_demo.free_spot(g, p, above, rising=True) == (above, False)  # a jump leaves it
    inside = [float(floor.left), float(floor.top + tile // 2)]
    assert menu_demo.free_spot(g, p, inside)[0] != inside


def test_the_menu_shows_its_sky_when_the_demo_cannot_be_built(monkeypatch):
    from scripts.state_manager import MenuState

    def broken(clips):
        raise RuntimeError("no level")

    monkeypatch.setattr(menu_demo, "MenuDemo", broken)
    menu = MenuState()
    menu.update(0.016)
    menu.render(pygame.Surface(SIZE))
    assert menu_demo.menu_demo() is None
    assert menu.list_widget.hit_rects  # the menu still works


def test_the_menu_draws_the_demo_behind_its_rows():
    from scripts.state_manager import MenuState, StateManager

    menu, manager = MenuState(), StateManager()
    manager.set(menu)
    surface = pygame.Surface(SIZE)
    for _ in range(menu_demo.FADE_FRAMES + 1):
        manager.update(0.016)
    manager.render(surface)
    demo = menu_demo._DEMO
    assert demo is not None and demo.frame == menu_demo.FADE_FRAMES + 1
    # The rows sit in the left column, the world shows on the right
    rows = [r for _, r in menu.list_widget.hit_rects]
    assert all(r.centerx < SIZE[0] // 2 for r in rows)


def test_every_menu_screen_plays_the_same_world_on_and_a_level_holds_it():
    from scripts import state_manager as sm
    from scripts.multiplayer_menu import FriendsState, JoinGameState, MultiplayerMenuState

    manager = sm.StateManager()
    surface = pygame.Surface(SIZE)
    manager.set(sm.MenuState())
    manager.update(0.016)
    demo = menu_demo._DEMO
    screens = (
        sm.LevelsState(),
        sm.ArmoryState(),
        sm.OptionsState(),
        MultiplayerMenuState(),
        JoinGameState("127.0.0.1"),
        FriendsState(),
    )
    for screen in screens:
        manager.set(screen)
        before = demo.frame
        manager.update(0.016)
        manager.render(surface)
        assert menu_demo._DEMO is demo and demo.frame == before + 1, type(screen).__name__  # one frame a frame
        # Drawn dimmed behind the screen, not the plain sky
        assert surface.get_at((SIZE[0] - 2, 2))[:3] != screen.bg.get_at((screen.bg.get_width() - 1, 1))[:3]
    manager.set(sm.GameState())
    before = demo.frame
    for _ in range(5):
        manager.update(0.016)
    assert demo.frame == before  # the menu's world waits while a level is played
