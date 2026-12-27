"""Menus follow the mouse: hover selects, a click on a row confirms it, the wheel scrolls."""

import os
from types import SimpleNamespace

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402
import pytest  # noqa: E402

from scripts import companions  # noqa: E402
from scripts.multiplayer_menu import FriendsState, MultiplayerMenuState  # noqa: E402
from scripts.state_manager import (  # noqa: E402
    ArmoryState,
    LevelsState,
    MenuState,
    OptionsState,
    PauseState,
    StateManager,
)
from scripts.ui import UI  # noqa: E402
from scripts.ui_widgets import PointerRouter, ScrollableListWidget  # noqa: E402

SIZE = (1280, 720)

pygame.init()  # menu states read the display info when they are built


def _move(pos):
    return pygame.event.Event(pygame.MOUSEMOTION, {"pos": pos, "rel": (0, 0), "buttons": (0, 0, 0)})


def _down(pos, button=1):
    return pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"pos": pos, "button": button})


def _up(pos, button=1):
    return pygame.event.Event(pygame.MOUSEBUTTONUP, {"pos": pos, "button": button})


def _click(pos, button=1):
    return [_down(pos, button), _up(pos, button)]


def _row(widget, index):
    return next(rect.center for i, rect in widget.hit_rects if i == index)


def _rendered(state):
    state.render(pygame.Surface(SIZE))
    return state


def _manager_with(state):
    sm = StateManager()
    sm.set(state)
    return sm


def test_render_records_one_hit_rect_per_visible_row():
    menu = _rendered(MenuState())
    assert [i for i, _ in menu.list_widget.hit_rects] == list(range(len(menu.options)))
    # Rows touch, so the pointer never falls into a gap between them
    rects = [r for _, r in menu.list_widget.hit_rects]
    assert all(a.bottom >= b.top for a, b in zip(rects, rects[1:]))


def test_hover_selects_the_row_under_the_pointer():
    menu = _rendered(MenuState())
    sm = _manager_with(menu)
    sm.handle([_move(_row(menu.list_widget, 3))])
    assert menu.list_widget.selected_index == 3
    # Moving off the list keeps the selection (the keyboard still owns it)
    sm.handle([_move((5, 5))])
    assert menu.list_widget.selected_index == 3


def test_click_on_a_row_confirms_it():
    menu = _rendered(MenuState())
    sm = _manager_with(menu)
    sm.handle(_click(_row(menu.list_widget, 2)))  # Levels
    menu.update(0.016)
    assert menu.next_state == "Levels"


def test_click_beside_the_rows_does_nothing():
    menu = _rendered(MenuState())
    sm = _manager_with(menu)
    sm.handle(_click((5, 5)))
    assert menu.enter is False


def test_dragging_off_a_row_cancels_the_click():
    menu = _rendered(MenuState())
    sm = _manager_with(menu)
    sm.handle([_down(_row(menu.list_widget, 1)), _up((5, 5))])
    assert menu.enter is False


def test_release_without_press_in_this_screen_does_not_click():
    """A press from the previous screen must not click the row now under the pointer."""
    menu = _rendered(MenuState())
    sm = _manager_with(menu)
    sm.handle([_up(_row(menu.list_widget, 1))])
    assert menu.enter is False


def test_pause_menu_is_clickable():
    pause = PauseState()
    pause.on_enter(None)
    _rendered(pause)
    sm = _manager_with(pause)
    sm.handle(_click(_row(pause.widget, pause.options_keys.index("level_complete.menu"))))
    assert pause.closed and pause.return_to_menu


def test_wheel_moves_the_selection_without_wrapping(monkeypatch):
    menu = _rendered(MenuState())
    sm = _manager_with(menu)
    monkeypatch.setattr(pygame.mouse, "get_pos", lambda: (5, 5))
    sm.handle([pygame.event.Event(pygame.MOUSEWHEEL, {"x": 0, "y": -2})])
    assert menu.list_widget.selected_index == 2
    sm.handle([pygame.event.Event(pygame.MOUSEWHEEL, {"x": 0, "y": 10})])
    assert menu.list_widget.selected_index == 0


@pytest.fixture
def armory(monkeypatch):
    """An Armory with nothing bought and no coins, that saves nothing."""
    state = ArmoryState()
    monkeypatch.setattr(state.settings, "flush", lambda *a, **k: None)
    monkeypatch.setattr(state.cm, "save_collectables", lambda *a, **k: None)
    for slot in ("selected_weapon", "selected_gear", "selected_skin"):
        monkeypatch.setattr(state.settings, slot, 0)
    for counter in ("coins", *state.cm._COUNTERS):
        setattr(state.cm, counter, 0)
    state.cm.upgrades = {}
    state.open_category("weapons")
    return state


@pytest.fixture
def texts(monkeypatch):
    """Render a menu and get its texts: all of them in full, none over another, those of a button inside it."""
    draw = UI.draw_text_with_outline
    drawn = []

    def record(surface, font, text, *args, **kwargs):
        drawn.append((text, draw(surface, font, text, *args, **kwargs).inflate(-8, -8)))

    monkeypatch.setattr(UI, "draw_text_with_outline", staticmethod(record))

    def check(state):
        drawn.clear()
        _rendered(state)
        rects = [rect for _, rect in drawn]
        clash = [(drawn[i][0], drawn[j][0]) for i, r in enumerate(rects) for j in r.collidelistall(rects) if i < j]
        assert clash == []
        assert not any(text.endswith("..") for text, _ in drawn)
        for button in state._buttons.values():
            assert all(button.contains(rect) for rect in rects if button.colliderect(rect))
        return [text for text, _ in drawn]

    return check


@pytest.mark.parametrize("category", ["weapons", "gear", "skins"])
@pytest.mark.parametrize("coins", [0, 100_000])
def test_armory_shows_every_text_in_full_and_none_over_another(armory, category, coins, texts):
    def check():
        assert armory._describe(name)[1] in " ".join(texts(armory))

    armory.cm.coins = coins
    armory.open_category(category)
    for name in armory.items:
        armory.item_widget.select(armory.items.index(name))
        check()  # for sale
        item = armory.cm.get_item_def(name)
        if item is not None:
            setattr(armory.cm, item.attr, 1)
        for level in (1, 2, 3):
            armory.cm.upgrades[name] = level
            check()  # owned
            if armory.is_equippable(name):
                armory._equip(name)
                check()  # chosen


def test_armory_tabs_switch_categories_and_back_leaves(armory):
    _rendered(armory)
    sm = _manager_with(armory)
    assert armory.category == "weapons"
    sm.handle(_click(armory._buttons["skins"].center))
    armory.update(0.0)
    assert armory.category == "skins"
    _rendered(armory)
    assert armory.pointer_widgets() == (armory.item_widget,)
    sm.handle(_click(armory.back.rect.center))
    assert armory.request_back


def test_the_way_to_a_button_leaves_the_armory_item_selected(armory):
    armory.cm.coins = 1000
    armory.item_widget.select(armory.items.index("Gun"))
    _rendered(armory)
    sm = _manager_with(armory)
    sword = _row(armory.item_widget, armory.items.index("Sword"))
    sm.handle([_move(sword)])  # crossed on the way from the gun to the button
    armory.update(0.0)
    assert armory.selected() == "Gun"

    button = armory._buttons["primary"].center
    sm.handle([_down(button), _up(sword)])  # let go beside the button
    armory.update(0.0)
    assert armory.cm.coins == 1000
    sm.handle(_click(button))
    armory.update(0.0)
    assert armory.cm.gun == 1 and armory.is_equipped("Gun")

    sm.handle(_click(sword))  # a click in the list selects and buys nothing
    armory.update(0.0)
    assert armory.selected() == "Sword"
    assert armory.cm.sword == 0


def test_options_click_steps_value_forward_and_right_click_back():
    opts = OptionsState()
    opts.update(0.0)
    _rendered(opts)
    sm = _manager_with(opts)
    before = opts.settings.camera_style
    sm.handle(_click(_row(opts.widget, 4)))
    assert opts.settings.camera_style != before
    sm.handle(_click(_row(opts.widget, 4), button=3))
    assert opts.settings.camera_style == before


@pytest.mark.parametrize("row, name", [(0, "music_volume"), (1, "sound_volume")])
def test_a_volume_follows_the_pointer_on_its_bar(row, name, monkeypatch):
    opts = OptionsState()
    monkeypatch.setattr(opts.settings, f"_{name}", 0.5)
    _rendered(opts)
    sm = _manager_with(opts)
    bar = opts._tracks[row]

    def volume():
        return getattr(opts.settings, name)

    sm.handle(_click((bar.x + round(bar.w * 0.3), bar.centery)))
    assert volume() == 0.3
    sm.handle([_down((bar.x + round(bar.w * 0.8), bar.centery + 15))])
    assert volume() == 0.8
    sm.handle([_move((bar.x - 200, bar.centery + 120))])  # over another row, which is not chosen
    assert volume() == 0.0 and opts.widget.selected_index == row
    sm.handle([_move((bar.right + 200, bar.centery))])
    sm.handle([_up((bar.right + 200, bar.centery))])
    assert volume() == 1.0
    sm.handle([_move((bar.x, bar.centery))])  # let go
    assert volume() == 1.0


def test_states_without_lists_ignore_the_mouse():
    class _Plain:
        def pointer_widgets(self):
            return ()

    PointerRouter().process(_Plain(), _click((10, 10)))  # no error, nothing to do


def test_router_skips_states_not_accepting_input():
    widget = ScrollableListWidget(["A", "B"])
    widget.record_row(1, pygame.Rect(0, 0, 50, 20))
    selected = []

    class _Busy:
        accepts_input = False

        def pointer_widgets(self):
            return (widget,)

        def pointer_back(self):
            selected.append("back")

        def pointer_select(self, w, i):
            selected.append(i)

    PointerRouter().process(_Busy(), [_move((10, 10)), _down((10, 10), button=6)])
    assert selected == []


# Back: a clickable button bottom left in submenus, and the mouse's thumb button


def test_submenus_draw_a_back_button_bottom_left():
    for state in (LevelsState(), ArmoryState(), OptionsState()):
        _rendered(state)
        assert state.back.rect.left < 40 and state.back.rect.bottom > SIZE[1] - 60, state.name


def test_clicking_back_leaves_the_submenu():
    levels = _rendered(LevelsState())
    sm = _manager_with(levels)
    sm.handle(_click(levels.back.rect.center))
    assert levels.request_back


def test_hovering_back_highlights_it_without_touching_the_list():
    armory = _rendered(ArmoryState())
    before = armory.item_widget.selected_index
    sm = _manager_with(armory)
    sm.handle([_move(armory.back.rect.center)])
    assert armory.back.hovered and armory.item_widget.selected_index == before
    sm.handle([_move((SIZE[0] // 2, 5))])
    assert not armory.back.hovered


def test_right_click_on_back_does_nothing():
    opts = _rendered(OptionsState())
    sm = _manager_with(opts)
    sm.handle(_click(opts.back.rect.center, button=3))
    assert not opts.request_back


def test_mouse_back_button_goes_back():
    armory = _rendered(ArmoryState())
    sm = _manager_with(armory)
    sm.handle([_down((SIZE[0] // 2, SIZE[1] // 2), button=6)])
    assert armory.request_back


def test_mouse_back_button_in_multiplayer_menu():
    mp = MultiplayerMenuState()
    sm = _manager_with(mp)
    sm.handle([_down((5, 5), button=6)])
    assert mp.request_back


def test_mouse_back_button_does_not_quit_the_main_menu():
    menu = _rendered(MenuState())
    sm = _manager_with(menu)
    sm.handle([_down((5, 5), button=6)])
    assert not menu.quit_requested


def test_friends_back_cancels_adding_first():
    friends = FriendsState()
    friends.adding = True
    _rendered(friends)
    sm = _manager_with(friends)
    sm.handle(_click(friends.back.rect.center))
    assert not friends.adding and not friends.request_back
    _rendered(friends)
    sm.handle(_click(friends.back.rect.center))
    assert friends.request_back


def _enter(armory, times=1):
    for _ in range(times):
        armory.handle_actions(["menu_select"])
        armory.update(0.0)


def test_armory_buys_and_immediately_equips_in_one_place(armory):
    armory.cm.coins = 100000
    for category, sample in (("weapons", "Rifle"), ("gear", "Moon Boots"), ("skins", "Kitsune")):
        armory.open_category(category)
        armory.item_widget.select(armory.items.index(sample))
        _enter(armory)
        assert armory.owned(sample) and armory.is_equipped(sample)
    assert armory.settings.selected_skin == armory.cm.SKINS.index("Kitsune")
    armory.handle_actions(["menu_back"])
    assert armory.request_back


def test_armory_says_how_many_coins_are_missing(armory, monkeypatch):
    drawn = []
    monkeypatch.setattr(
        UI, "draw_text_with_outline", lambda *args, **kwargs: drawn.append(kwargs.get("text") or args[2])
    )
    armory.cm.coins = 100
    armory.item_widget.select(armory.items.index("Sword"))
    _enter(armory)
    assert armory.cm.coins == 100 and not armory.owned("Sword")
    _rendered(armory)
    assert f"{armory.cm.ITEMS['Sword'] - 100} coins to go" in drawn

    armory.cm.sword = 1
    armory.handle([pygame.event.Event(pygame.KEYDOWN, key=pygame.K_u)])
    armory.update(0.0)
    assert armory.cm.coins == 100 and armory.cm.get_level("Sword") == 1
    assert armory.message == f"{armory.cm.upgrade_price('Sword') - 100} coins to go"


def test_armory_equips_owned_and_tops_up_stackables(armory):
    armory.cm.coins = 5000
    armory.cm.gold_ninja = 1
    armory.open_category("skins")
    armory.item_widget.select(armory.items.index("Shogun"))
    _enter(armory)
    assert armory.settings.selected_skin == armory.cm.SKINS.index("Shogun")

    # The first Enter buys and chooses the Shield, more of them spend nothing:
    # an upgrade has its own key and button
    armory.open_category("gear")
    armory.item_widget.select(armory.items.index("Shield"))
    _enter(armory, times=3)
    assert armory.cm.shield == 1
    assert armory.cm.get_level("Shield") == 1
    assert armory.settings.selected_gear == armory.cm.GEAR.index("Shield")
    armory.handle([pygame.event.Event(pygame.KEYDOWN, key=pygame.K_u)])
    armory.update(0.0)
    assert armory.cm.get_level("Shield") == 2

    # Stackable consumable (Start Pass): each Enter buys +1 pass
    armory.item_widget.select(armory.items.index("Start Pass"))
    _enter(armory, times=2)
    assert armory.cm.start_token == 2


@pytest.fixture
def levels():
    """The level menu, everything reached and nothing run yet."""
    state = LevelsState()
    state.progress = SimpleNamespace(is_unlocked=lambda level: True)
    state.best_times, state.golds = {}, frozenset()
    return state


def test_the_level_menu_shows_every_text_in_full_and_none_over_another(levels, texts):
    from scripts.level_info import level_info

    def check():
        shown = " ".join(texts(levels))
        assert info.name in shown and info.setting in shown
        return shown

    for world in range(len(levels.chapters)):
        levels.select_chapter(world)
        joined = companions.ahead_in(levels.chapters[world].name)
        for row, level in enumerate(levels.levels):
            levels.widget.select(row)
            info = level_info(level)
            levels.progress.is_unlocked = lambda level: False
            assert "Play" not in check() and "play" not in levels._buttons
            levels.progress.is_unlocked = lambda level: True
            assert "Your best" not in check() and "play" in levels._buttons
            levels.best_times = {str(level): info.gold_ms}  # gold from the old clock, which does not count
            assert "Run it again" in check()
            levels.golds = frozenset([level])
            setattr(levels.cm, joined.attr, 1)
            assert "Your best" in (shown := check()) and "Run it again" not in shown
            levels.best_times, levels.golds = {}, frozenset()
            setattr(levels.cm, joined.attr, 0)


def test_a_bar_shows_how_much_of_the_open_world_is_done(levels, texts, monkeypatch):
    bars = []
    monkeypatch.setattr(
        "scripts.menu_theme.draw_progress_bar",
        lambda surface, rect, done, *, secondary_fraction, **_: bars.append((done, secondary_fraction)),
    )
    world = levels.chapters[1].level_ids
    levels.best_times = {str(world[0]): 90_000}
    levels.progress.is_unlocked = lambda level: level in world
    levels.select_chapter(1)
    assert f"1/{len(world)}" in texts(levels) and bars.pop() == (1 / len(world), 1)
    levels.select_chapter(2)
    assert f"0/{len(levels.levels)}" in texts(levels) and bars.pop() == (0, 0)


def test_a_locked_level_names_the_one_to_finish_first(levels, texts):
    from scripts.level_info import level_name

    levels.progress.is_unlocked = lambda level: level == levels._all_levels[0]
    levels.select_chapter(1)  # the first level of a world opens after the last one of the world before
    levels.widget.select(0)
    assert f"Finish {level_name(levels.chapters[0].level_ids[-1])} first" in texts(levels)


def test_the_way_to_the_play_button_leaves_the_level_selected(levels):
    levels.widget.select(0)
    sm = _manager_with(_rendered(levels))
    other = _row(levels.widget, 3)
    sm.handle([_move(other)])  # crossed on the way
    assert levels.widget.selected_index == 0
    sm.handle(_click(other))  # a click selects it ...
    assert levels.widget.selected_index == 3 and not levels.enter
    sm.handle(_click(other, button=3))
    assert not levels.enter
    sm.handle(_click(other))  # ... and the next one starts it
    assert levels.enter

    levels.enter = False
    _rendered(levels)
    play = levels._buttons["play"].center
    sm.handle([_down(play), _up(other)])  # let go beside the button
    assert not levels.enter
    sm.handle(_click(play))
    assert levels.enter


def test_levels_chapter_tabs_and_medals():
    from scripts.level_info import chapters, level_info, medal_for_time

    lvls = LevelsState()
    lvls.select_chapter(0)
    _rendered(lvls)
    assert len(lvls.chapters) == len(chapters())
    assert lvls.chapter_index == 0
    assert [name for name in lvls._buttons if name != "play"] == list(range(len(lvls.chapters)))

    # Switch chapter via Left/Right action and via mouse click
    lvls.handle_actions(["options_right"])
    assert lvls.chapter_index == 1
    sm = _manager_with(lvls)
    sm.handle(_click(lvls._buttons[2].center))
    assert lvls.chapter_index == 2

    # Medal evaluation against level target times
    info = level_info(0)
    assert info.gold_ms > 0 and info.gold_ms < info.silver_ms < info.bronze_ms
    assert medal_for_time(0, info.gold_ms) == "gold"
    assert medal_for_time(0, info.gold_ms + 1) == "silver"
    assert medal_for_time(0, info.silver_ms + 1) == "bronze"
    assert medal_for_time(0, info.bronze_ms + 1) is None
