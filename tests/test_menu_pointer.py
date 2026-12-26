"""Menus follow the mouse: hover selects, a click on a row confirms it, the wheel scrolls."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402
import pytest  # noqa: E402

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


@pytest.mark.parametrize("category", ["weapons", "gear", "skins"])
def test_armory_shows_every_description_in_full(category, monkeypatch):
    """Down to the line over the buttons there is room for more than the longest text today."""
    armory = ArmoryState(category)
    monkeypatch.setattr(armory.cm, "get_level", lambda name: 1)  # with the lines on its upgrades
    lines = [f"line {i}" for i in range(4)]
    monkeypatch.setattr("scripts.skin_preview.wrap_text", lambda font, text, width: lines)
    drawn, dividers = [], []

    def record(surface, font, text, x, y, *_args, **_kwargs):
        drawn.append((text, y))

    monkeypatch.setattr(UI, "draw_text_with_outline", record)
    monkeypatch.setattr("scripts.menu_theme.draw_divider", lambda s, x0, x1, y: dividers.append(y))
    for i, name in enumerate(armory.items_of(category)):
        armory.item_widget.selected_index = i
        drawn.clear()
        dividers.clear()
        _rendered(armory)
        rows = [y for text, y in drawn if text in lines]
        assert len(rows) == len(lines), name
        assert max(rows) + 13 <= max(dividers), name


def test_armory_tabs_switch_categories_and_back_leaves():
    armory = _rendered(ArmoryState())
    sm = _manager_with(armory)
    assert armory.category == "weapons"
    # Click the Skins tab pill at the top
    skins_tab = next(rect for cat, rect in armory._tab_rects if cat == "skins")
    sm.handle(_click(skins_tab.center))
    armory.update(0.0)
    assert armory.category == "skins"
    _rendered(armory)
    assert armory.pointer_widgets() == (armory.item_widget,)
    sm.handle([_move(_row(armory.item_widget, 1))])
    assert armory.item_widget.selected_index == 1
    sm.handle(_click(armory.back.rect.center))
    assert armory.request_back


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


def test_armory_buys_and_immediately_equips_in_one_place(monkeypatch):
    armory = ArmoryState()
    monkeypatch.setattr(armory.settings, "flush", lambda *a, **k: None)
    monkeypatch.setattr(armory.cm, "save_collectables", lambda *a, **k: None)
    orig_skin = armory.settings.selected_skin
    try:
        armory.cm.coins = 100000
        armory.cm.kitsune = 0
        for category, sample in (("weapons", "Rifle"), ("gear", "Moon Boots"), ("skins", "Kitsune")):
            armory.open_category(category)
            assert sample in armory.items
            _rendered(armory)
        armory.item_widget.select(armory.items.index("Kitsune"))
        armory.handle_actions(["menu_select"])
        armory.update(0.0)
        assert armory.cm.kitsune == 1
        assert armory.settings.selected_skin == armory.cm.SKINS.index("Kitsune")
        armory.handle_actions(["menu_back"])
        assert armory.request_back
    finally:
        armory.settings.selected_skin = orig_skin


def test_armory_equips_owned_and_tops_up_stackables(monkeypatch):
    armory = ArmoryState()
    monkeypatch.setattr(armory.settings, "flush", lambda *a, **k: None)
    monkeypatch.setattr(armory.cm, "save_collectables", lambda *a, **k: None)
    orig_skin, orig_gear = armory.settings.selected_skin, armory.settings.selected_gear
    try:
        armory.cm.coins = 5000
        armory.cm.gold_ninja = 1
        armory.open_category("skins")
        armory.item_widget.select(armory.items.index("Shogun"))
        armory.handle_actions(["menu_select"])
        armory.update(0.0)
        assert armory.settings.selected_skin == armory.cm.SKINS.index("Shogun")

        # Upgradeable gear (Shield): unlock+focus on first Enter; a second Enter
        # MUST NOT accidentally buy an upgrade — only explicit U / Upgrade CTA does!
        armory.cm.shield = 0
        armory.cm.upgrades.pop("Shield", None)
        armory.open_category("gear")
        armory.item_widget.select(armory.items.index("Shield"))
        armory.handle_actions(["menu_select"])
        armory.update(0.0)
        assert armory.cm.shield == 1
        assert armory.cm.get_level("Shield") == 1
        assert armory.settings.selected_gear == armory.cm.GEAR.index("Shield")

        # Second Enter does NOT accidentally upgrade
        armory.handle_actions(["menu_select"])
        armory.update(0.0)
        assert armory.cm.get_level("Shield") == 1

        # Left-list click/activate does NOT buy or upgrade either
        armory.pointer_activate(armory.item_widget, 1)
        armory.update(0.0)
        assert armory.cm.get_level("Shield") == 1

        # Explicit U key upgrades cleanly to Lv 2
        armory.handle([pygame.event.Event(pygame.KEYDOWN, key=pygame.K_u)])
        armory.update(0.0)
        assert armory.cm.get_level("Shield") == 2

        # Stackable consumable (Start Pass): each Enter buys +1 pass
        armory.cm.start_token = 0
        armory.item_widget.select(armory.items.index("Start Pass"))
        armory.handle_actions(["menu_select"])
        armory.update(0.0)
        assert armory.cm.start_token == 1
        armory.handle_actions(["menu_select"])
        armory.update(0.0)
        assert armory.cm.start_token == 2
    finally:
        armory.settings.selected_skin = orig_skin
        armory.settings.selected_gear = orig_gear


def test_levels_chapter_tabs_and_medals():
    from scripts.level_info import chapters, level_info, medal_for_time

    lvls = LevelsState()
    lvls.select_chapter(0)
    _rendered(lvls)
    assert len(lvls.chapters) == len(chapters())
    assert lvls.chapter_index == 0
    assert len(lvls._tab_rects) == len(lvls.chapters)

    # Switch chapter via Left/Right action and via mouse click
    lvls.handle_actions(["options_right"])
    assert lvls.chapter_index == 1
    sm = _manager_with(lvls)
    ch3_tab = next(r for ci, r in lvls._tab_rects if ci == 2)
    sm.handle(_click(ch3_tab.center))
    assert lvls.chapter_index == 2

    # Medal evaluation against level target times
    info = level_info(0)
    assert info.gold_ms > 0 and info.gold_ms < info.silver_ms < info.bronze_ms
    assert medal_for_time(0, info.gold_ms) == "gold"
    assert medal_for_time(0, info.gold_ms + 1) == "silver"
    assert medal_for_time(0, info.silver_ms + 1) == "bronze"
    assert medal_for_time(0, info.bronze_ms + 1) is None
