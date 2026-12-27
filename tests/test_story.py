"""The story (scripts/story.py, scripts/states/story.py): pictures before chapter 1
and between the chapters, conversations in the fight, lines on the level cards."""

import json
import os
from dataclasses import replace

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402
import pytest  # noqa: E402

from scripts import level_info as level_info_module  # noqa: E402
from scripts import story  # noqa: E402
from scripts.audio_service import AudioService  # noqa: E402
from scripts.input_router import InputRouter  # noqa: E402
from scripts.level_info import chapters, level_info  # noqa: E402
from scripts.localization import LocalizationService  # noqa: E402
from scripts.settings import settings  # noqa: E402
from scripts.states.base import State, StateManager  # noqa: E402
from scripts.states.game import GameState  # noqa: E402
from scripts.states.levels import LevelsState  # noqa: E402
from scripts.states.story import (  # noqa: E402
    AFTER_CHAPTER,
    FADE,
    OPEN_END,
    SCENES,
    StoryState,
    next_level_state,
    story_first,
)
from scripts.ui import UI  # noqa: E402

BOSS_LEVEL = 42


def _words(key):
    text = LocalizationService.get().translate(key)
    assert text and text != key, key
    return text


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    pygame.init()
    monkeypatch.setattr(settings, "_story_seen", set())
    monkeypatch.setattr(settings, "_selected_level", 0)
    monkeypatch.setattr(settings, "flush", lambda: None)


def _run(state, frames):
    for _ in range(frames):
        state.update(1 / 60)


def test_every_page_has_its_pictures_and_words():
    for scene, pages in SCENES.items():
        for page in range(len(pages)):
            _words(f"story.{scene}.{page + 1}")
            for part in ("back", "front"):
                for root, k in (("data/images", 1), ("data/images_hd", 2)):
                    size = pygame.image.load(f"{root}/story/{scene}/{page}_{part}.png").get_size()
                    assert size == ((680 if part == "back" else 720) * k, 360 * k)
    for face in ("ninja", "boss", "boss_free"):
        assert pygame.image.load(f"data/images_hd/story/face/{face}.png").get_width() == 2 * story.FACE
    for scene, speakers in story.SCENES.items():
        for line, speaker in enumerate(speakers):
            _words(f"talk.{scene}.{line + 1}")
            _words(f"talk.{speaker}")


def test_every_level_tells_a_part_on_its_card():
    font = UI.get_font(8)
    told = []
    for chapter in chapters():
        lines = [story.level_line(level) for level in chapter.level_ids]
        silent = [n for n, line in enumerate(lines, 1) if not line]
        assert not silent, f"{chapter.name}: no story.chapter_{chapter.number}.<place> for {silent}"
        told += lines
    assert story.level_line(BOSS_LEVEL) == _words("story.chapter_1.end")
    assert story.level_line("calibration") == ""
    assert all(font.size(line)[0] <= 500 for line in told)  # the card's dark band fades out beyond
    # Every line is told: none is left over from a level that is gone
    strings = json.load(open("data/strings.json", encoding="utf-8"))["en-US"]
    assert sorted(told) == sorted(words for key, words in strings.items() if key.startswith("story.chapter_"))


def test_the_story_keeps_its_order_when_levels_move(monkeypatch):
    before = [story.level_line(level) for level in chapters()[0].level_ids]
    first = chapters()[0]
    ids = first.level_ids
    monkeypatch.setattr(level_info_module, "_chapters_cache", list(level_info_module._chapters_cache))
    moved = (ids[0], ids[3], ids[1], ids[2], *ids[4:])
    monkeypatch.setattr(level_info_module, "_cache", {level: level_info(level) for level in moved})
    level_info_module._chapters_cache[0] = replace(first, level_ids=moved)
    assert [story.level_line(level) for level in moved] == before


def test_the_opening_comes_once_before_the_first_chapter(monkeypatch):
    class Next(State):
        pass

    opening = story_first(Next)
    assert isinstance(opening, StoryState) and opening.scene == "opening"
    assert not settings.story_seen("opening")
    opening.on_enter(None)
    assert settings.story_seen("opening") and isinstance(story_first(Next), Next)
    # Who is already further on is not held up
    monkeypatch.setattr(settings, "_story_seen", set())
    monkeypatch.setattr(settings, "_selected_level", 10)
    assert isinstance(story_first(Next), Next)


def test_who_took_a_break_between_two_worlds_sees_the_way_from_the_level_menu(monkeypatch):
    for before, chapter in zip(chapters(), chapters()[1:]):
        first, second = chapter.level_ids[:2]
        monkeypatch.setattr(settings, "_selected_level", second)
        assert type(story_first(State)) is State
        monkeypatch.setattr(settings, "_selected_level", first)
        way = story_first(State)
        assert way.scene == AFTER_CHAPTER[before.number]
        way.on_enter(None)
        assert type(story_first(State)) is State  # once
    # Straight from the last level into the next world, it is not told again there either
    monkeypatch.setattr(settings, "_story_seen", set())
    monkeypatch.setattr(settings, "_selected_level", 9)
    next_level_state(BOSS_LEVEL, State).on_enter(None)
    assert type(story_first(State)) is State


def test_the_level_menu_starts_a_new_world_with_the_way_into_it(monkeypatch):
    monkeypatch.setattr(settings, "_selected_level", 11)
    manager = StateManager()
    levels = LevelsState()
    monkeypatch.setattr(levels.progress, "is_unlocked", lambda level: True)
    manager.set(levels)
    levels.enter = True
    _run(levels, LevelsState.FADE_OUT)
    assert manager.current.name == "StoryState" and manager.current.scene == "daylight"


def test_the_scenes_seen_are_saved_and_an_old_save_keeps_the_opening(tmp_path, monkeypatch):
    from scripts.settings import Settings

    path = tmp_path / "settings.json"
    monkeypatch.setattr(Settings, "SETTINGS_FILE", str(path))
    fresh = Settings()
    assert not fresh.story_seen("opening")
    fresh.mark_story_seen("shore")
    assert Settings().story_seen("shore") and not Settings().story_seen("sand")
    data = json.loads(path.read_text())
    for old, seen in ((True, True), (False, False)):
        path.write_text(json.dumps({**data, "story_seen": old}))
        assert Settings().story_seen("opening") is seen and not Settings().story_seen("shore")


def test_the_words_under_a_picture_fit_the_screen():
    font = UI.get_font(8)
    for scene, pages in SCENES.items():
        for page in range(len(pages)):
            words = _words(f"story.{scene}.{page + 1}")
            assert font.size(words)[0] <= 620, words


def test_a_scene_leads_from_every_world_into_the_next():
    assert next_level_state(BOSS_LEVEL, State).scene == "gate_open"
    told = ["opening"]
    for chapter in chapters():
        *others, last = chapter.level_ids
        assert all(type(next_level_state(level, State)) is State for level in others)
        after = next_level_state(last, State)
        assert after.scene == AFTER_CHAPTER[chapter.number]
        told.append(after.scene)
    assert after.then().scene == OPEN_END and type(after.then().then()) is State
    assert type(next_level_state("calibration", State)) is State
    assert [*told, OPEN_END] == list(SCENES)  # in the order of the road, and none is left over


def test_the_story_stays_open_after_whichever_level_is_the_last(monkeypatch):
    """A world added at the end takes the open road along; the way into it is told then."""
    last = chapters()[-1].level_ids[-1]
    way = next_level_state(last, State)
    way.on_enter(None)
    way.then().on_enter(None)
    assert not any(settings.story_seen(scene) for scene in (way.scene, OPEN_END))
    monkeypatch.setattr(level_info_module, "_chapters_cache", list(level_info_module._chapters_cache))
    monkeypatch.setattr(level_info_module, "_cache", dict(level_info_module._cache))
    new = replace(chapters()[-1], number=len(chapters()) + 1, level_ids=(900,))
    level_info_module._chapters_cache.append(new)
    level_info_module._cache[900] = replace(level_info(last), id=900, chapter=new.number)
    assert type(next_level_state(last, State).then()) is State
    assert next_level_state(900, State).scene == OPEN_END
    monkeypatch.setattr(settings, "_selected_level", 900)
    assert story_first(State).scene == way.scene


def test_the_way_into_the_next_world_moves_with_the_last_level(monkeypatch):
    second = chapters()[1]
    *others, before, last = second.level_ids
    moved = (*others, last, before)
    monkeypatch.setattr(level_info_module, "_chapters_cache", list(level_info_module._chapters_cache))
    level_info_module._chapters_cache[1] = replace(second, level_ids=moved)
    assert type(next_level_state(last, State)) is State
    assert next_level_state(before, State).scene == "daylight"


def test_a_key_shows_the_line_and_the_next_one_turns_the_page():
    manager, after = StateManager(), State()
    scene = StoryState("opening", lambda: after)
    manager.set(scene)
    for page in range(len(SCENES["opening"])):
        assert scene.page == page
        _run(scene, 40)
        assert 0 < scene._shown() < len(scene.words)
        scene.handle_actions(["menu_select"])
        assert scene._shown() >= len(scene.words) and not scene.leaving
        scene.handle([pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE)])
        assert manager.current is scene
        _run(scene, FADE + 1)
    assert manager.current is after


def test_esc_leaves_the_story_and_it_goes_on_by_itself():
    router = InputRouter()
    escape = router.process([pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE)], "StoryState")
    for leave in (lambda s: s.handle_actions(escape), lambda s: _run(s, 4000)):
        manager, after = StateManager(), State()
        scene = StoryState("opening", lambda: after)
        manager.set(scene)
        leave(scene)
        if manager.current is scene:
            _run(scene, FADE + 1)
        assert manager.current is after


def test_one_skip_passes_the_open_road_too():
    manager, after = StateManager(), State()
    scene = next_level_state(chapters()[-1].level_ids[-1], lambda: after)
    manager.set(scene)
    scene.handle_actions(["menu_quit"])
    _run(scene, FADE + 1)
    assert manager.current is after


def test_after_the_last_level_the_road_goes_on():
    from scripts.states.level_complete import ONWARD, LevelCompleteState

    last = chapters()[-1].level_ids[-1]
    manager = StateManager()
    done = LevelCompleteState(last, None, "00:12.34", "00:10.00", time_ms=12340)
    manager.set(done)
    assert done.options_keys[done.widget.selected_index] == ONWARD
    for size in ((640, 360), (1280, 720)):
        done.render(pygame.Surface(size))
    done._leave(ONWARD)
    for scene in (AFTER_CHAPTER[chapters()[-1].number], OPEN_END):
        assert manager.current.scene == scene
        _run(manager.current, 1000)
    assert manager.current.name == "LevelsState"
    # A map outside the campaign has no road
    assert ONWARD not in LevelCompleteState("calibration", None, "00:12.34", "00:10.00").options_keys


def test_the_music_of_the_world_ahead_leads_into_its_level(monkeypatch):
    from scripts import audio_service

    class Audio(AudioService):
        def __init__(self):
            super().__init__()
            self.asked = []

        def play_music(self, track="", loops=-1, fade_ms=0, with_underwater=False):
            self.asked.append((track, with_underwater))

    audio = Audio()
    monkeypatch.setattr(audio_service, "audible", lambda: audio)
    for level, track, water in ((9, "music_cave.ogg", False), (21, "music_sea.ogg", True)):
        settings.selected_level = level
        audio.dim_music(0.0)
        StoryState("gate_open", State).on_enter(None)
        assert audio.asked[-1] == (f"data/music/{track}", water)
        assert audio.music_level == 1.0


@pytest.mark.parametrize("size", [(640, 360), (1280, 720)])
def test_it_is_drawn_from_edge_to_edge(size):
    surface = pygame.Surface(size)
    for scene, pages in SCENES.items():
        state = StoryState(scene, State)
        for _ in pages:
            _run(state, 60)
            state.render(surface)
            row = size[1] // 2
            assert any(surface.get_at((0, y))[:3] != (0, 0, 0) for y in range(row, row + 40))
            assert any(surface.get_at((size[0] - 1, y))[:3] != (0, 0, 0) for y in range(row, row + 40))
            state.leaving = FADE
            if state.page + 1 < len(pages):
                _run(state, 1)


# --- conversations ------------------------------------------------------------------
def _level(monkeypatch):
    monkeypatch.setattr(settings, "_selected_level", BOSS_LEVEL)
    manager = StateManager()
    state = GameState()
    manager.set(state)
    return state, state.game


def test_a_conversation_holds_the_game_and_its_clock(monkeypatch):
    state, game = _level(monkeypatch)
    _run(state, 5)
    story.say(game, "boss_before")
    before = (game.boss.t, game.timer.current_time, tuple(game.player.pos))
    _run(state, 60)
    assert (game.boss.t, game.timer.current_time, tuple(game.player.pos)) == before
    for _ in story.SCENES["boss_before"]:
        for _ in range(2):  # the whole line, then the next
            state.handle([pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN)])
        _run(state, 1)
    assert game.talk is None


def test_esc_ends_a_conversation_without_the_pause_menu(monkeypatch):
    state, game = _level(monkeypatch)
    _run(state, 5)
    story.say(game, "boss_before")
    _run(state, 5)
    press = [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE)]
    state.handle_actions(InputRouter().process(press, "GameState"))
    state.handle(press)
    _run(state, 2)
    assert game.talk is None and state.manager.current is state


def test_a_pause_does_not_break_the_silence_before_the_fight(monkeypatch):
    state, game = _level(monkeypatch)
    audio = AudioService()
    monkeypatch.setattr(game, "audio", audio)
    state._initialized_audio = True
    game.boss._enter("intro")
    state._boss_music(game)
    assert audio.music_level == 0
    audio.dim_music(1.0, 12)  # as PauseState does when it closes
    state._boss_music(game)
    assert audio.music_level == 0


def test_both_speakers_have_a_face_in_the_box(monkeypatch):
    state, game = _level(monkeypatch)
    surface = pygame.Surface((640, 360))
    for scene, speakers in story.SCENES.items():
        story.say(game, scene)
        game.player.skin = 0 if scene == "boss_before" else 2
        for _ in speakers:
            _run(state, 12)
            box = story.render_talk(surface, game)
            assert surface.get_rect().contains(box)
            game.talk.next()
            assert len(story.wrap(game.talk.text, 8, story.BOX[0] - story.FACE - 40)) <= 2
            game.talk.next()


def test_nobody_talks_where_nobody_reads():
    from game import Game

    game = Game()
    story.say(game, "boss_before")
    assert game.talk is None
