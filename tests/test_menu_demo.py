"""The title screen's living backdrop (scripts/menu_demo.py, tools/gen_menu_clips.py)."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402
import pytest  # noqa: E402

from scripts import level_info, map_format, menu_demo  # noqa: E402
from scripts.entity_id import EntityIDGenerator  # noqa: E402
from scripts.rng_service import RNGService  # noqa: E402

SIZE = (1280, 720)
CLIP_FRAMES = 420  # tools/gen_menu_clips.py
UPDATE = "python tools/gen_menu_clips.py --update"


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


def _clip(level, score=1.0):
    return {"id": f"{level}-x", "level": level, "score": score, "seed": 0, "inputs": []}


def _today(level, **clip):
    """A clip of the level as it is now."""
    name = map_format.play_hash(f"data/maps/{level}.json")
    return {"id": f"{level}-x", "level": level, "map": name, "seed": 0, "inputs": [], **clip}


def test_inputs_round_trip_through_their_compact_form():
    frames = [(1, True, False, False), (1, False, False, False), (0, False, True, False), (-1, False, False, True)]
    frames += [(-1, False, False, False)] * 5
    assert menu_demo.expand(menu_demo.compress(frames)) == frames


def test_a_levels_world_comes_from_its_sky():
    assert menu_demo.world_of(0) == "sky"
    assert menu_demo.world_of(9) == "cave"
    assert menu_demo.world_of(14) == "desert"
    assert menu_demo.world_of(18) == "mars"
    assert menu_demo.world_of(21) == "sea"
    assert menu_demo.world_of("no such map") == "sky"


def test_the_menu_shows_every_world_as_often_as_the_next():
    clips = [_clip(3, score=1), _clip(7, score=5), _clip(6, score=3), _clip(9), _clip(24)]
    pool = menu_demo.clip_pool(clips=clips)
    # One world after the other, each world's best clip first; the caves and
    # the sea play their one clip again while the islands show their next
    assert [c["level"] for c in pool] == [7, 9, 24, 6, 9, 24, 3, 9, 24]
    assert [c["level"] for c in menu_demo.clip_pool(clips=clips, first=1)][:3] == [9, 24, 7]
    assert menu_demo.clip_pool(clips=[]) == []


def test_a_new_world_joins_by_itself_and_a_level_outside_the_campaign_does_not(monkeypatch):
    worlds = {3: 1, 50: 8}
    monkeypatch.setattr(menu_demo, "chapter_of", lambda level: worlds.get(level, 0))
    pool = menu_demo.clip_pool(clips=[_clip(3), _clip(50), _clip(99)])
    assert [c["level"] for c in pool] == [3, 50]


def test_the_shipped_clips_show_every_world():
    """Every chapter of the campaign, so a new one cannot be forgotten."""
    shown = {level_info.chapter_of(c["level"]) for c in _clips()}
    for world in level_info.chapters():
        if any(not level_info.level_info(level).solo for level in world.level_ids):
            assert world.number in shown, f"no clip of {world.name}: {UPDATE}"


def test_the_shipped_clips_are_short_and_a_level_gives_away_little():
    clips = _clips()
    by_level: dict = {}
    for c in clips:
        assert len(menu_demo.expand(c["inputs"])) <= CLIP_FRAMES  # 7 s
        assert not level_info.level_info(c["level"]).solo  # a guardian is for its player
        by_level.setdefault(c["level"], []).append(c["start"])
    for starts in by_level.values():
        assert len(starts) <= 2
        assert len(starts) < 2 or abs(starts[0] - starts[1]) >= CLIP_FRAMES  # they do not overlap


def test_the_shipped_clips_are_cut_from_todays_levels():
    stale = [c["id"] for c in _clips() if not menu_demo.on_newest_map(c)]
    assert not stale, f"levels changed since {stale} were cut: {UPDATE}"


def test_the_ninja_is_never_hit_in_a_shipped_clip():
    """Played by today's game, with nothing to protect the ninja."""
    clips = _clips()
    demo = menu_demo.MenuDemo(clips)
    for clip in clips:
        with demo._own_randomness():
            demo._start(clip)
            while demo.frame < len(demo.frames):
                demo.simulate()
                assert not demo.spoiled, f"clip {clip['id']}: hit or fell at frame {demo.frame}: {UPDATE}"
                assert not demo.game.endpoint, f"clip {clip['id']} shows the flag: {UPDATE}"


def test_a_clip_of_an_older_level_is_left_out():
    first, old, third = _today(3), {**_today(4), "map": "0123456789ab"}, _today(7)
    demo = menu_demo.MenuDemo([old, first, old, third])
    assert demo.clip is first
    with demo._own_randomness():
        demo._next()
    assert demo.clip is third
    with pytest.raises(ValueError):
        menu_demo.MenuDemo([old])


def test_a_clip_that_hits_the_ninja_is_cut_at_once_and_not_shown_again(monkeypatch):
    first, second = _clips()[:2]
    demo = menu_demo.MenuDemo([first, second, first])
    for _ in range(menu_demo.FADE_FRAMES + 5):
        demo.update()
    assert demo.clip is first
    with monkeypatch.context() as m:
        m.setattr(demo.game, "step", lambda: demo.game.player.take_hit("bullet", 0))  # nothing protects it
        demo.update()
    assert demo.clip is second and demo.frame == 0 and demo.fade_alpha() == 255
    with demo._own_randomness():
        demo._next()
    assert demo.clip is second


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


def test_the_demo_is_silent_and_keeps_nothing(tmp_path, monkeypatch):
    from scripts import collectableManager

    demo = menu_demo.MenuDemo(_clips()[:1])
    g = demo.game
    assert isinstance(g.audio, menu_demo.Silent)
    assert isinstance(g.replay, menu_demo.NoReplay)
    demo.update()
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
