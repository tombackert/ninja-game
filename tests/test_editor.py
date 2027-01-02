"""The level editor's window (tools/editor): what the mouse, the keys and the buttons do.

Every test works in a copy of the project's data (`home`), so that saving, new
levels and the campaign can be tried for real.
"""

import json
import os
import random
import shutil
import time

import pygame
import pytest

from scripts import level_info, map_format
from scripts.audio_service import AudioService
from scripts.settings import settings
from scripts.story import say
from tools import campaign
from tools.editor import app, commands, document, jobs, levels, overlays, pages, ui
from tools.editor import selection as sel_
from tools.worlds import lint
from tools.worlds import route as route_mod

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COPIED = ("maps", "levels.json", "strings.json")
SHIFT, CMD, ALT = pygame.KMOD_SHIFT, pygame.KMOD_META, pygame.KMOD_ALT


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A project of its own: the pictures are linked, what the editor writes is copied."""
    data = tmp_path / "data"
    data.mkdir()
    for name in os.listdir(os.path.join(ROOT, "data")):
        source = os.path.join(ROOT, "data", name)
        if name == "maps":
            shutil.copytree(source, data / name)
        elif name in COPIED:
            shutil.copy(source, data / name)
        else:
            os.symlink(source, data / name)
    (tmp_path / "docs").mkdir()
    shutil.copy(os.path.join(ROOT, "docs", "campaign.md"), tmp_path / "docs")
    shutil.copytree(route_mod.PLANS_DIR, tmp_path / "plans")
    monkeypatch.setattr(route_mod, "PLANS_DIR", str(tmp_path / "plans"))
    monkeypatch.setattr(settings, "save_settings", lambda *a, **k: None)
    monkeypatch.chdir(tmp_path)
    level_info.reload()
    yield tmp_path
    level_info.reload()


@pytest.fixture
def ed(home):
    e = open_editor("3")
    yield e
    pygame.key.set_mods(0)
    pygame.display.quit()


def open_editor(name):
    e = app.Editor(name)
    e.screen = pygame.display.set_mode((1400, 860), pygame.RESIZABLE)
    e.center_on_start()
    e.draw()
    return e


def _ev(kind, **kw):
    return pygame.event.Event(kind, **kw)


def _over(e, tile):
    """Screen px over the middle of a tile."""
    v = e.layout()["view"]
    x, y = e.to_screen(tile[0] * 16 + 8, tile[1] * 16 + 8)
    return v.x + x, v.y + y


def _hover(e, pos):
    e.handle_event(_ev(pygame.MOUSEMOTION, pos=pos, rel=(0, 0), buttons=(0, 0, 0)))


def _press(e, pos, button=1):
    _hover(e, pos)
    e.handle_event(_ev(pygame.MOUSEBUTTONDOWN, pos=pos, button=button))


def _release(e, pos, button=1):
    _hover(e, pos)
    e.handle_event(_ev(pygame.MOUSEBUTTONUP, pos=pos, button=button))


def _click(e, pos, button=1):
    _press(e, pos, button)
    _release(e, pos, button)


def _drag(e, a, b, button=1):
    _press(e, a, button)
    _hover(e, ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2))
    _release(e, b, button)


def _key(e, key, mod=0, text=""):
    pygame.key.set_mods(mod)
    try:
        going = e.handle_event(_ev(pygame.KEYDOWN, key=key, mod=mod, unicode=text))
        e.handle_event(_ev(pygame.KEYUP, key=key, mod=mod))
    finally:
        pygame.key.set_mods(0)
    return going


def _type(e, text):
    for ch in text:
        _key(e, ord(ch.lower()) if ord(ch) < 128 else 0, text=ch)


def _wheel(e, y, mod=0):
    pygame.key.set_mods(mod)
    try:
        e.handle_event(_ev(pygame.MOUSEWHEEL, x=0, y=int(y), precise_x=0.0, precise_y=float(y), flipped=False))
    finally:
        pygame.key.set_mods(0)


def _wait(e, done, seconds=20.0):
    """Frames until `done()`, as the window runs them."""
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, e.message
        e.update(1 / 60)
        time.sleep(0.005)


def _button(e, tip):
    """The control whose tip begins like this."""
    e.draw()
    return next(h for h in e.ui.hits if h.tip.startswith(tip))


def _room(e, w=1, h=1):
    """A tile in sight with w x h empty tiles from it on (and none beside them)."""
    view = e.layout()["view"].inflate(-60, -60)
    x0, y0 = e.tile_at(view.topleft)
    x1, y1 = e.tile_at(view.bottomright)
    for y in range(y0 + 1, y1 - h):
        for x in range(x0 + 1, x1 - w):
            around = [(x + i, y + j) for i in range(-1, w + 1) for j in range(-1, h + 1)]
            clear = all(e.doc.at(c) is None and c not in e.doc.water for c in around)
            if clear and e.offgrid_at(((x + 0.5) * 16, (y + 0.5) * 16)) is None:
                return x, y
    raise AssertionError("no empty place in view")


# --- painting ------------------------------------------------------------------------


def test_a_palette_click_picks_the_tile_and_painting_undoes_and_redoes(ed):
    _click(ed, _button(ed, "Spawner · Turret").rect.center)
    assert (ed.group, ed.variant) == ("spawners", 3)
    tile = _room(ed)
    _click(ed, _over(ed, tile))
    assert ed.doc.at(tile)["type"] == "spawners"
    assert ed.doc.unsaved and len(ed.doc.done) == 1
    ed.draw()
    _key(ed, pygame.K_z, CMD)
    assert ed.doc.at(tile) is None and not ed.doc.unsaved
    _key(ed, pygame.K_z, CMD | SHIFT)
    assert ed.doc.at(tile) is not None
    _click(ed, _over(ed, tile), button=3)  # a right click erases
    assert ed.doc.at(tile) is None
    assert len(ed.doc.done) == 2


def test_a_stroke_fills_the_tiles_between_two_mouse_positions_and_gets_its_edges(ed):
    ed.select_tile("stone", 0)
    x, y = _room(ed, 6)
    _drag(ed, _over(ed, (x, y)), _over(ed, (x + 5, y)))
    row = [ed.doc.at((x + i, y)) for i in range(6)]
    assert all(t["type"] == "stone" for t in row)
    assert row[0]["variant"] != row[1]["variant"] == row[4]["variant"] != row[5]["variant"]  # ends and middle
    assert len(ed.doc.done) == 1  # one stroke, one step


def test_esc_takes_back_the_stroke_that_is_going_on(ed):
    before = ed.doc.text()
    ed.select_tile("stone", 0)
    x, y = _room(ed, 4)
    _press(ed, _over(ed, (x, y)))
    _hover(ed, _over(ed, (x + 3, y)))
    assert ed.doc.at((x + 3, y)) is not None
    assert _key(ed, pygame.K_ESCAPE)
    _release(ed, _over(ed, (x + 3, y)))
    assert ed.doc.text() == before and not ed.doc.done


def test_shift_click_draws_a_line_and_the_box_tool_a_box(ed):
    ed.select_tile("stone", 0)
    x, y = _room(ed, 7, 4)
    _click(ed, _over(ed, (x, y)))
    pygame.key.set_mods(SHIFT)
    _click(ed, _over(ed, (x + 5, y)))
    pygame.key.set_mods(0)
    assert all(ed.doc.at((x + i, y)) for i in range(6))
    _key(ed, pygame.K_z, CMD)
    _key(ed, pygame.K_z, CMD)
    _key(ed, pygame.K_u)
    pygame.key.set_mods(SHIFT)
    _drag(ed, _over(ed, (x, y)), _over(ed, (x + 4, y + 3)))
    pygame.key.set_mods(0)
    assert ed.doc.at((x, y)) and ed.doc.at((x + 4, y + 3)) and ed.doc.at((x + 2, y + 1)) is None  # only the frame
    _key(ed, pygame.K_f)
    _click(ed, _over(ed, (x + 2, y + 1)))
    assert ed.doc.at((x + 2, y + 1)) and ed.doc.at((x + 3, y + 2))  # the room in it is full
    _key(ed, pygame.K_z, CMD)
    _click(ed, _over(ed, (x + 2, y - 1)))
    assert "open" in ed.message[0] and ed.doc.at((x + 2, y - 1)) is None


def test_fill_turns_ground_into_another_kind_and_pick_takes_a_tile(ed):
    ground = next(c for c in map(_cell, ed.doc.tiles) if ed.doc.at(c)["type"] in ("grass", "stone"))
    ed.go_to((*ground, *ground))
    piece = sel_.joined(ed.doc, ground).tiles
    ed.select_tile("sand", 0)
    _key(ed, pygame.K_f)
    _click(ed, _over(ed, ground))
    assert all(ed.doc.at(c)["type"] == "sand" for c in piece)
    ed.select_tile("coin", 0)
    pygame.key.set_mods(ALT)
    _click(ed, _over(ed, ground))
    pygame.key.set_mods(0)
    assert ed.group == "sand"


def _cell(key):
    return tuple(map(int, key.split(";")))


def test_every_group_of_the_palette_can_be_picked_and_placed(ed):
    tips = set()
    for scroll in range(0, 3000, 200):  # the palette scrolls: collect its cells all the way down
        ed.scrolls["palette"] = scroll
        ed.draw()
        tips.update(h.tip for h in ed.ui.hits)
    for tip in ("Moving platform · horizontal", "Sawblade · vertical", "Spring · facing up", "Water · still"):
        assert tip in tips
    for group in ed.assets:
        ed.select_tile(group, 0)
        at = _room(ed, 5, 4)
        _click(ed, _over(ed, at))
        ed.draw()
        if group == "water":
            assert ed.doc.water[at] == 0
        else:
            assert ed.doc.at(at)["type"] == group, group
        _key(ed, pygame.K_z, CMD)


def test_moving_elements_place_one_per_click(ed):
    ed.select_tile("moving_platform", 0)
    x, y = _room(ed, 8, 2)
    _drag(ed, _over(ed, (x, y)), _over(ed, (x + 3, y)))
    placed = [c for c, _t in ed.doc.objects("moving_platform") if c[1] == y and abs(c[0] - x) <= 4]
    assert placed == [(x, y)]  # a drag leaves one platform


def test_free_placement_goes_between_the_tiles_but_springs_stay_on_the_grid(ed):
    _key(ed, pygame.K_g)
    n = len(ed.doc.offgrid)
    ed.select_tile("coin", 0)
    x, y = _room(ed, 3, 3)
    px = _over(ed, (x, y))
    _click(ed, (px[0] + 5, px[1] + 3))
    assert len(ed.doc.offgrid) == n + 1 and ed.doc.offgrid[-1]["type"] == "coin"
    ed.select_tile("spring", 0)  # the game reads springs from the grid
    _click(ed, _over(ed, (x + 2, y + 2)))
    assert ed.doc.at((x + 2, y + 2))["type"] == "spring"
    _click(ed, (px[0] + 5, px[1] + 3), button=3)
    assert len(ed.doc.offgrid) == n


def test_a_list_scrolls_as_far_as_the_wheel_or_the_trackpad_turns(ed, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(app.time, "monotonic", lambda: now[0])
    left = ed.layout()["left"]
    _hover(ed, (left.centerx, left.bottom - 100))

    def turn(*steps):
        for y in steps:
            _wheel(ed, y)
            ed.draw()
        return ed.scrolls["palette"]

    assert turn(-1) == app.WHEEL_STEP
    assert turn(*[-0.1] * 10) == app.WHEEL_STEP + 10  # each of them moved it by a whole step
    assert turn(2) == app.WHEEL_STEP - 10  # a fast part of the same move
    now[0] += 1
    assert turn(-1) == 2 * app.WHEEL_STEP - 10
    for _ in range(3):  # all of them before it is drawn again
        _wheel(ed, -1)
    assert turn() == 5 * app.WHEEL_STEP - 10


def test_a_trackpad_changes_the_pace_of_a_platform_by_whole_steps(ed):
    x, y = _room(ed, 3)
    ed.select_tile("moving_platform", 0)
    _click(ed, _over(ed, (x, y)))
    _hover(ed, _over(ed, (x, y)))
    assert ed.hovered_mover() is not None
    for _ in range(5):
        _wheel(ed, -0.1, ALT)
    assert "period" not in ed.hovered_mover()
    _wheel(ed, -1, ALT)
    assert ed.hovered_mover()["period"] == 380


def test_no_enemy_can_be_placed_beside_a_flag_nor_a_flag_beside_an_enemy(ed):
    from tools.editor.mouse import paint, place_free, spawners_of

    ed.doc.map.tilemap.clear()
    ed.doc.map.offgrid_tiles.clear()

    def put(group, variant, cell):
        ed.group, ed.variant = group, variant
        with ed.doc.step("Put"):
            paint(ed, cell)

    put("flag", 0, (0, 0))
    put("spawners", 2, (4, 0))
    with ed.doc.step("Put"):
        place_free(ed, (4 * 16 + 3, 5))
    assert spawners_of(ed.doc) == [] and "No enemy" in ed.message[0]
    put("spawners", 2, (5, 0))
    put("spawners", 0, (1, 0))  # the player's own spawner may stand there
    assert [variant for _pos, variant in spawners_of(ed.doc)] == [2, 0]
    put("spawners", 0, (2, 0))  # and there is one of it: it moves
    assert ed.doc.start == (2, 0) and ed.doc.at((1, 0)) is None
    for group in ("flag", "checkpoint"):
        put(group, 0, (8, 0))
        assert ed.doc.at((8, 0)) is None
        put(group, 0, (10, 0))
        assert ed.doc.at((10, 0))["type"] == group


# --- the view ----------------------------------------------------------------------------


def test_zoom_goes_out_to_the_whole_map_and_back_with_a_click_on_the_zoom(ed):
    assert ed.zoom == ui.DEFAULT_ZOOM
    _key(ed, pygame.K_0)  # whole map
    b, v = ui.map_bounds(ed.doc.map), ed.layout()["view"]
    assert b.w * ed.zoom <= v.w and b.h * ed.zoom <= v.h
    zoom, s = _button(ed, "Click: default zoom").rect, ed.layout()["status"]
    assert zoom.right > s.right - 20 and s.collidepoint(zoom.center)  # bottom right corner
    _click(ed, zoom.center)
    assert ed.zoom == ui.DEFAULT_ZOOM
    pos = (v.x + 100, v.y + 80)
    before = ed.world_at(pos)
    _hover(ed, pos)
    _wheel(ed, 1)
    after = ed.world_at(pos)
    assert ed.zoom > ui.DEFAULT_ZOOM
    assert abs(after[0] - before[0]) < 1 and abs(after[1] - before[1]) < 1  # zoomed at the mouse


def test_the_window_can_be_resized_and_the_panels_hidden(ed):
    ed.screen = pygame.display.set_mode((1100, 700), pygame.RESIZABLE)
    ed.handle_event(_ev(pygame.VIDEORESIZE, size=(1100, 700), w=1100, h=700))
    lay = ed.layout()
    assert lay["status"].bottom == 700 and lay["view"].right <= 1100
    ed.draw()
    _key(ed, pygame.K_h)  # the right panel hides, the level gets its room
    assert ed.layout()["view"].right == 1100
    assert _key(ed, pygame.K_h) and ed.prefs["panel"]


def test_only_the_level_shows_and_the_bars_come_at_the_edges(ed, monkeypatch):
    _hover(ed, (700, 400))
    middle = ed.world_at(ed.layout()["view"].center)
    _key(ed, pygame.K_h, SHIFT)
    assert ed.layout()["view"] == ed.screen.get_rect()
    assert ed.world_at(ed.layout()["view"].center) == pytest.approx(middle, abs=1)
    before = pygame.image.tobytes(ed.screen, "RGB")
    ed.draw()
    assert pygame.image.tobytes(ed.screen, "RGB") != before
    assert not [h for h in ed.ui.hits if h.rect.colliderect(ed.screen.get_rect())]  # no button left
    for y, bar, tip in ((1, "top", "Play the level"), (859, "status", "Click: default zoom")):
        _hover(ed, (700, y))
        ed.update(1 / 60)
        assert ed.peek == bar and ed.screen.get_rect().contains(_button(ed, tip).rect)
        assert not ed.over_view  # a click on the bar draws nothing
        _hover(ed, (700, 400))
        ed.update(1 / 60)
        assert not ed.peek and ed.over_view
    _hover(ed, (700, 1))
    monkeypatch.setattr(pygame.mouse, "get_focused", lambda: False)  # it has left the window there
    ed.update(1 / 60)
    assert not ed.peek
    _key(ed, pygame.K_k)  # a panel that is asked for shows
    assert not ed.wide and ed.panel_tab == "checks" and ed.layout()["right"].w
    _key(ed, pygame.K_h, SHIFT)
    assert _key(ed, pygame.K_ESCAPE) and not ed.wide


@pytest.mark.parametrize("key, mod", [(pygame.K_f, SHIFT), (pygame.K_F11, 0)])
def test_the_editor_fills_the_whole_screen_and_comes_back(ed, key, mod):
    for full in (True, False):
        _key(ed, key, mod)
        assert pygame.display.is_fullscreen() == full
        for event in pygame.event.get():
            ed.handle_event(event)
        assert ed.screen.get_size() == pygame.display.get_surface().get_size()
        ed.draw()


def test_full_screen_by_the_button_of_the_window_ends_with_the_key_too(ed, monkeypatch):
    """The green button of a Mac's window: pygame does not call it full screen, and the key did
    nothing the first time."""
    calls = []

    class Window:
        def set_fullscreen(self, desktop):
            calls.append("full")

        def set_windowed(self):
            calls.append("window")

    monkeypatch.setattr(app.Editor, "_window", staticmethod(Window))
    monkeypatch.setattr(pygame.display, "get_desktop_sizes", lambda: [(3000, 2000)])
    assert not ed.full
    monkeypatch.setattr(pygame.display, "get_desktop_sizes", lambda: [(3000, 2000), ed.screen.get_size()])
    assert ed.full
    _key(ed, pygame.K_f, SHIFT)
    assert calls[-1] == "window"


def test_the_bar_over_a_playtest_goes_while_the_mouse_rests(ed, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(app.time, "monotonic", lambda: now[0])
    _hover(ed, _button(ed, "Play the level").rect.center)
    _click(ed, ed.mouse)

    def buttons():
        ed.update(1 / 60)
        ed.draw()
        return ed.ui.hits

    assert ed.play is not None and buttons()  # what can be done, at first
    assert min(h.rect.y for h in buttons()) > 800  # hearts, coins and time are at the top
    now[0] += app.BAR_SECONDS + 0.1
    assert not buttons() and not pygame.mouse.get_visible()
    _hover(ed, (600, 500))
    assert buttons() and pygame.mouse.get_visible()
    now[0] += app.BAR_SECONDS + 0.1
    assert not buttons()
    _key(ed, pygame.K_F6)
    assert ed.play.slow and buttons()  # it shows what the key did
    now[0] += app.BAR_SECONDS + 0.1
    ed.draw()
    _key(ed, pygame.K_ESCAPE)
    assert ed.play is None and pygame.mouse.get_visible()


def test_a_playtest_waits_while_another_window_is_in_front(ed):
    ed.start_play()
    play = ed.play
    ed.update(1 / 60)
    assert play.ticks == 1 and any(play.audio.own_volumes)
    ed.handle_event(_ev(pygame.KEYDOWN, key=pygame.K_RIGHT, mod=0, unicode=""))
    assert any(play.game.movement)
    ed.handle_event(_ev(pygame.WINDOWFOCUSLOST))
    for _ in range(5):
        ed.update(1 / 60)
        ed.draw()
    assert play.ticks == 1 and not any(play.game.movement) and not any(play.audio.own_volumes)
    ed.handle_event(_ev(pygame.WINDOWFOCUSGAINED))
    ed.update(1 / 60)
    assert play.ticks == 2 and any(play.audio.own_volumes)
    ed.handle_event(_ev(pygame.WINDOWFOCUSLOST))
    ed.stop_play()
    ed.start_play()  # with a click into the window
    ed.handle_event(_ev(pygame.MOUSEBUTTONDOWN, pos=(700, 300), button=1))
    ed.update(1 / 60)
    assert ed.play.ticks == 1


def test_nothing_shows_black_in_a_window_with_an_alpha_channel(ed, monkeypatch):
    """On a Mac the window has one, and whatever has an alpha of 0 in it is black: the level from
    75 % zoom up, and a playtest."""
    window = pygame.Surface((1200, 800), pygame.SRCALPHA)
    monkeypatch.setattr(pygame.display, "get_surface", lambda: window)
    monkeypatch.setattr(pygame.display, "flip", lambda: None)
    ed.handle_event(_ev(pygame.VIDEORESIZE, size=(1200, 800), w=1200, h=800))

    def alphas():
        window.fill((0, 0, 0, 0))
        ed.draw()
        ed.show()
        return set(window.get_buffer().raw[3::4])

    scaled = pygame.Surface(window.get_size(), pygame.SRCALPHA)  # a picture as a Mac scales it
    scaled.fill((200, 90, 40, 0))
    scaled.set_alpha(None)  # copied as it is
    ed.screen.blit(scaled, (0, 0))
    ed.show()
    assert set(window.get_buffer().raw[3::4]) == {255} and window.get_at((5, 5)) == (200, 90, 40, 255)
    for zoom in (0.5, 0.75, 1, 2):
        ed.set_zoom(zoom)
        assert alphas() == {255}
    ed.start_play()
    assert ed.play is not None and alphas() == {255}


def test_tab_shows_the_level_as_plain_tiles_and_both_looks_draw_at_every_zoom(ed):
    for _look in range(2):
        for zoom in (ui.MIN_ZOOM, 0.5, 1, 2, 4):
            ed.set_zoom(zoom)
            ed.draw()
        _key(ed, pygame.K_TAB)
    assert ed.prefs["look"] == "game" and not ed.level.look.error
    for key in (pygame.K_p, pygame.K_j, pygame.K_n, pygame.K_c, pygame.K_q):  # motion, jumps, map, news, marks
        _key(ed, key)
        ed.update(1 / 60)
        ed.draw()


def test_a_level_the_game_cannot_show_is_drawn_as_tiles_with_the_reason(ed):
    start = ed.doc.start
    with ed.doc.step("Take the start away"):
        ed.doc.put(start, None)
    ed.draw()
    assert "start" in ed.level.look.error
    _key(ed, pygame.K_z, CMD)
    ed.draw()
    assert not ed.level.look.error


# --- selecting ------------------------------------------------------------------------------


def test_a_selection_is_moved_nudged_copied_and_mirrored(ed):
    ed.select_tile("stone", 0)
    x, y = _room(ed, 12, 3)
    _drag(ed, _over(ed, (x, y)), _over(ed, (x + 2, y)))
    ed.select_tile("coin", 0)
    _click(ed, _over(ed, (x, y - 1)))
    _key(ed, pygame.K_v)
    ed.prefs["marks"] = False
    _drag(ed, _over(ed, (x - 1, y - 1)), _over(ed, (x + 3, y + 1)))
    assert ed.selection_text() == "3 tiles, 1 object"
    assert ed.panel_tab == "properties"
    _drag(ed, _over(ed, (x + 1, y)), _over(ed, (x + 5, y + 1)))  # drag it by any of its tiles
    assert ed.doc.at((x, y)) is None and ed.doc.at((x + 4, y))["type"] == "coin"
    _key(ed, pygame.K_LEFT)
    _key(ed, pygame.K_LEFT)
    assert ed.doc.at((x + 2, y))["type"] == "coin"
    done = len(ed.doc.done)
    _key(ed, pygame.K_x)  # the coin is over the other end now
    assert ed.doc.at((x + 4, y))["type"] == "coin" and len(ed.doc.done) == done + 1
    _key(ed, pygame.K_c, CMD)
    _key(ed, pygame.K_v, CMD)
    assert ed.floating is not None
    ed.draw()
    _click(ed, _over(ed, (x + 8, y + 1)))
    assert ed.floating is None and sum(1 for c in ed.sel.tiles) == 4
    _key(ed, pygame.K_DELETE)
    assert not ed.sel and ed.doc.at((x + 4, y))["type"] == "coin"


def test_a_frame_takes_the_route_and_the_hints_with_the_tiles(home):
    ed = open_editor("0")
    _key(ed, pygame.K_a, CMD)
    n = len(ed.doc.get("hints"))
    assert f"{n} hints" in ed.selection_text() and "stops" in ed.selection_text()
    before = ed.doc.text()
    _key(ed, pygame.K_RIGHT)
    assert ed.doc.text() != before
    _key(ed, pygame.K_LEFT)
    assert ed.doc.text() == before  # the same file to the letter


def test_a_note_is_a_small_sign_that_opens_under_the_mouse(ed):
    x, y = _room(ed, 6, 4)
    with ed.doc.step("Write"):
        ed.doc.set("notes", [{"at": [x, y, x + 5, y + 3], "text": "a rest before the climb"}])
    _key(ed, pygame.K_v)
    _click(ed, _over(ed, (x + 3, y + 2)))  # the level under a note stays free to work on
    assert not ed.sel
    v = ed.layout()["view"]
    sign = ed.to_screen(x * 16 + 3, y * 16 + 3)
    at = v.x + sign[0], v.y + sign[1]
    _hover(ed, at)
    assert ed.mark_at((x, y), ed.world_at(at))[:2] == ("notes", 0)
    ed.draw()
    _click(ed, at)
    assert ed.sel.marks == {("notes", 0)} and ed.panel_tab == "properties"
    _drag(ed, _over(ed, (x + 3, y + 2)), _over(ed, (x + 4, y + 2)))  # now all of it can be taken
    assert ed.doc.get("notes")[0]["at"] == [x + 1, y, x + 6, y + 3]


def test_a_double_click_takes_the_whole_piece(ed):
    ground = next(c for c in map(_cell, ed.doc.tiles) if ed.doc.at(c)["type"] in ("grass", "stone"))
    ed.go_to((*ground, *ground))
    ed.prefs["marks"] = False
    _key(ed, pygame.K_v)
    _click(ed, _over(ed, ground))
    _click(ed, _over(ed, ground))
    assert ed.sel.tiles == sel_.joined(ed.doc, ground).tiles


def test_what_is_erased_or_undone_is_no_longer_selected(ed):
    ed.select_tile("coin", 0)
    a = _room(ed, 3)
    b = (a[0] + 2, a[1])
    _click(ed, _over(ed, a))
    _click(ed, _over(ed, b))
    _key(ed, pygame.K_v)
    ed.sel = sel_.Selection(tiles={a, b})
    _click(ed, _over(ed, a), 3)
    assert ed.sel.tiles == {b}
    _key(ed, pygame.K_RIGHT)  # moves what is left of it
    assert ed.doc.at((b[0] + 1, b[1])) is not None and ed.doc.at(b) is None
    x, y = a
    with ed.doc.step("Two between the tiles"):
        two = [{"type": "coin", "variant": 0, "pos": [(x + i) * 16 + 5, y * 16 + 5]} for i in range(2)]
        ed.doc.set("offgrid", [*ed.doc.offgrid, *two])
    n = len(ed.doc.offgrid)
    ed.sel = sel_.Selection(offgrid={n - 1})
    _click(ed, _over(ed, a), 3)
    assert len(ed.doc.offgrid) == n - 1 and not ed.sel
    ed.nudge(1, 0)
    ed.draw()


def test_shift_click_takes_water_into_the_selection(ed):
    a = _room(ed, 4)
    b = (a[0] + 3, a[1])
    with ed.doc.step("Pour"):
        ed.doc.pour(a, "still")
        ed.doc.pour(b, "still")
    _key(ed, pygame.K_v)
    _click(ed, _over(ed, a))
    pygame.key.set_mods(SHIFT)
    _click(ed, _over(ed, b))
    assert ed.sel.water == {a, b}
    _click(ed, _over(ed, b))
    assert ed.sel.water == {a}


def test_the_label_of_a_piece_at_the_mouse_stays_in_sight(ed):
    """At the upper edge its name and size were outside."""
    view = ed.layout()["view"]
    c = ed.canvas(ed.screen.subsurface(view))
    r = c.label("Island  12 × 6", (view.w - 20, -24), ui.ACCENT)
    assert c.surf.get_rect().contains(r)
    assert not c.surf.get_rect().contains(c.label("a part", (view.w - 20, -24), ui.ACCENT, taken=[]))


def test_a_tip_leaves_its_button_free(ed):
    for tip in ("Play the level", "Click: default zoom", "Mirror", "Full screen"):
        ed.sel = sel_.Selection(tiles={next(cell for cell, _tile in ed.doc.objects("stone"))})
        ed.panel_tab = "properties"
        ed.draw()
        button = _button(ed, tip).rect
        _hover(ed, button.center)
        plates = []
        panel = ed.ui.panel
        ed.ui.panel = lambda rect, *a, **k: plates.append(rect.copy()) or panel(rect, *a, **k)
        ed.draw()
        ed.ui.panel = panel
        assert ed.ui.at(button.center).tip.startswith(tip)
        assert not plates[-1].colliderect(button) and plates[-1].w > 60, tip  # the last one is over all


def test_all_of_the_notes_about_a_level_show(ed):
    """The last line was cut in half."""
    ed.set_field("about", [f"Line {i}" for i in range(20)], "Notes")
    ed.panel_tab = "level"
    ed.draw()
    drawn = []
    text = ed.ui.text
    ed.ui.text = lambda s, *a, **k: drawn.append(s) or text(s, *a, **k)
    ed.ui.surf = ed.screen
    ed.ui._type_lines(pygame.Rect(0, 0, 200, 40), "a\nb\nc\nd", ed.fonts.small, False)
    assert drawn == ["a", "b …"]  # whole lines, and a sign of more
    drawn.clear()
    ed.draw()
    assert {f"Line {i}" for i in range(20)} <= set(drawn)


def test_the_eraser_takes_what_lies_between_the_tiles_whatever_its_shape(ed):
    x, y = _room(ed, 5, 3)
    with ed.doc.step("Between the tiles"):
        coin = {"type": "coin", "variant": 0, "pos": [(x + 2) * 16 + 5, (y + 1) * 16 + 5]}
        ed.doc.set("offgrid", [*ed.doc.offgrid, coin])
    n = len(ed.doc.offgrid)
    ed.use_tool("rect")
    _drag(ed, _over(ed, (x, y)), _over(ed, (x + 4, y + 2)), 3)
    assert len(ed.doc.offgrid) == n - 1
    ed.undo()
    assert len(ed.doc.offgrid) == n
    ed.use_tool("brush")
    _drag(ed, _over(ed, (x, y + 1)), _over(ed, (x + 4, y + 1)), 3)  # a fast stroke over it
    assert len(ed.doc.offgrid) == n - 1


# --- objects -----------------------------------------------------------------------------------


def test_a_hovered_platform_gets_its_path_width_and_speed_edited_with_undo(ed, home):
    ed.select_tile("moving_platform", 0)
    x, y = _room(ed, 12, 4)
    _click(ed, _over(ed, (x, y)))
    body = _over(ed, (x + 2, y))  # the platform's third tile counts as the platform
    _hover(ed, body)
    assert ed.hovered_mover() is ed.doc.at((x, y))
    _key(ed, pygame.K_RIGHT, SHIFT)
    _key(ed, pygame.K_UP, SHIFT)
    assert (ed.doc.at((x, y))["dx"], ed.doc.at((x, y))["dy"]) == (5, -1)  # from the default 4,0
    _key(ed, pygame.K_PERIOD)
    assert ed.doc.at((x, y))["width"] == 4
    zoom = ed.zoom
    _wheel(ed, -1, ALT)
    assert ed.doc.at((x, y))["period"] == 380  # slower: one step on the default 360
    assert ed.zoom == zoom  # Option Wheel over a platform does not zoom
    _key(ed, pygame.K_z, CMD)
    assert ed.doc.at((x, y))["width"] == 4 and "period" not in ed.doc.at((x, y))
    _key(ed, pygame.K_o)
    saved = map_format.load(str(home / "data" / "maps" / "3.json"))["map_data"]["tilemap"][f"{x};{y}"]
    assert (saved["dx"], saved["dy"], saved["width"]) == (5, -1, 4)
    _click(ed, body, button=3)  # a right click on its body erases the platform
    assert ed.doc.at((x, y)) is None


def test_sawblades_have_no_width(ed):
    from tools.editor.catalog import path_of

    ed.select_tile("sawblade", 1)
    x, y = _room(ed, 3, 3)
    _click(ed, _over(ed, (x, y)))
    _key(ed, pygame.K_PERIOD)
    assert "width" not in ed.doc.at((x, y)) and path_of(ed.doc.at((x, y))) == (0, -4)


def test_a_platform_is_edited_with_its_handles_and_in_the_panel(ed):
    ed.set_zoom(1)
    ed.select_tile("moving_platform", 0)
    x, y = _room(ed, 14, 4)
    _click(ed, _over(ed, (x, y)))
    _key(ed, pygame.K_v)
    _click(ed, _over(ed, (x, y)))
    ed.draw()
    v = ed.layout()["view"]
    end, _act, _label = ed.tool.handles(ed.canvas())[0]
    at = (v.x + end.centerx, v.y + end.centery)
    _drag(ed, at, (at[0] + round(3 * 16 * ed.zoom), at[1] + round(2 * 16 * ed.zoom)))
    assert (ed.doc.at((x, y))["dx"], ed.doc.at((x, y))["dy"]) == (7, 2)
    assert ed.doc.done[-1].label == "Change the path"
    _button(ed, "Soft slows at the ends")
    steady = [h for h in ed.ui.hits if h.tip.startswith("Soft slows")][1]
    _click(ed, steady.rect.center)
    assert ed.doc.at((x, y))["motion"] == "linear"
    soft = [h for h in ed.ui.hits if h.tip.startswith("Soft slows")][0]
    _click(ed, soft.rect.center)
    assert "motion" not in ed.doc.at((x, y))  # the game's default needs no words in the file


def test_enemies_change_their_kind_together(ed):
    from tools.editor.catalog import KIND

    enemies = {c for c, t in ed.doc.objects("spawners") if t["variant"]}
    assert len(enemies) > 1
    ed.sel = sel_.Selection(tiles=set(enemies))
    ed.set_prop(KIND, 2)
    assert {ed.doc.at(c)["variant"] for c in enemies} == {2}
    _key(ed, pygame.K_z, CMD)
    assert not ed.doc.unsaved


def _texts(home):
    with open(home / "data" / "strings.json", encoding="utf-8") as f:
        return json.load(f)["en-US"]


def _tipped(e, start):
    """The button whose tip starts like this."""
    return next(h.rect.center for h in e.ui.hits if h.tip.startswith(start))


def test_a_hint_gets_its_words_in_the_panel(home):
    ed = open_editor("0")
    ed.choose(sel_.Selection(marks={("hints", 0)}))
    name = ed.doc.get("hints")[0]["text"]
    ed.draw()
    field = next(h for h in ed.ui.hits if h.cursor == "text")
    _click(ed, field.rect.center)
    _key(ed, pygame.K_a, CMD)
    _type(ed, "Walk")
    assert ed.hint_words(name) == "Walk"  # as it is typed
    _key(ed, pygame.K_RETURN, CMD)
    assert ed.hint_words(name) == "Walk" and ed.doc.unsaved
    assert ed.save()
    assert _texts(home)[name] == "Walk"


def test_a_hint_is_a_frame_and_then_its_words(ed, home):
    x, y = ed.doc.start
    _key(ed, pygame.K_q, SHIFT)
    assert ed.tool.name == "mark"
    _drag(ed, _over(ed, (x + 2, y - 4)), _over(ed, (x + 8, y)))
    assert ed.doc.get("hints") == [{"box": [x + 2, y - 4, x + 8, y], "text": "hint.3.1"}]
    _type(ed, "Mind the gap")
    _key(ed, pygame.K_RETURN)
    ed.draw()
    _click(ed, _tipped(ed, "[dash]"))  # a key, while the typing goes on
    _type(ed, " over it")
    assert ed.save()
    assert _texts(home)["hint.3.1"] == "Mind the gap\n[dash] over it"
    assert "hint.3.1" in map_format.load("data/maps/3.json")["map_data"]["hints"][0]["text"]

    # the text goes with its hint, and undo has both back
    ed.delete()
    assert ed.save() and "hint.3.1" not in _texts(home)
    ed.undo()
    assert ed.save() and _texts(home)["hint.3.1"] == "Mind the gap\n[dash] over it"


def test_a_click_with_the_hint_tool_makes_one_on_the_ground_or_changes_what_is_there(ed):
    x, y = ed.doc.start
    ed.use_tool("mark")
    _click(ed, _over(ed, (x, y)))
    x0, y0, x1, y1 = ed.doc.get("hints")[0]["box"]
    assert x0 < x < x1 and y1 == y  # the start stands there
    _type(ed, "Hello")
    ed.use_tool("mark")
    _click(ed, _over(ed, (x + 1, y)))
    assert len(ed.doc.get("hints")) == 1 and ed.ui.typing.text == "Hello"
    ed.use_tool("mark")
    _press(ed, _over(ed, (x + 1, y)), 3)
    _release(ed, _over(ed, (x + 1, y)), 3)
    assert not ed.doc.get("hints") and ed.doc.at((x, y + 1)) is not None  # the right button: no tiles


def test_a_double_click_on_a_note_types_its_words(ed):
    x, y = ed.doc.start
    ed.write_mark("notes")
    _drag(ed, _over(ed, (x + 2, y - 5)), _over(ed, (x + 6, y - 3)))
    _type(ed, "A rest")
    ed.sel = sel_.Selection()
    ed.use_tool("select")
    place = tuple(v - 8 for v in _over(ed, (x + 2, y - 5)))  # its sign
    _click(ed, place)
    _click(ed, place)
    assert ed.ui.typing.text == "A rest" and ed.doc.get("notes")[-1]["text"] == "A rest"


def test_a_text_two_levels_show_says_so_and_can_be_given_up(home):
    ed = open_editor("3")
    ed.new_mark("hints", (0, 0, 4, 4))
    ed.open_hint_texts(0)
    ed.draw()
    _type(ed, "running jump")
    _key(ed, pygame.K_RETURN)
    assert ed.page is None and ed.doc.get("hints")[0]["text"] == "hint.jump_gap"
    assert ed.also_in("hint.jump_gap") == ["0"]
    ed.draw()
    old = _texts(home)["hint.jump_gap"]
    ed.own_words(0)
    assert ed.ui.typing.text == old
    ed.set_words("hints", 0, "Jump!")
    assert ed.save()
    assert _texts(home)["hint.jump_gap"] == old
    assert _texts(home)[ed.doc.get("hints")[0]["text"]] == "Jump!"


def test_words_that_were_saved_can_be_undone(home):
    ed = open_editor("0")
    name, old = ed.doc.get("hints")[1]["text"], ed.words_of("hints", 1)
    ed.set_words("hints", 1, "Hop")
    assert ed.save() and _texts(home)[name] == "Hop"
    ed.undo()
    assert ed.hint_words(name) == old
    assert ed.save() and _texts(home)[name] == old
    ed.open("3")
    ed.new_mark("hints", (0, 0, 4, 4))
    ed.take_text(0, name)
    ed.set_words("hints", 0, "Leap")  # in another level: the last one to write it counts
    assert ed.save()
    ed.open("0")
    ed.set_field("clouds", False, "Clouds")
    assert ed.save() and _texts(home)[name] == "Leap"


def test_a_hint_that_is_deleted_and_saved_comes_back_with_its_words(ed, home):
    ed.new_mark("hints", (5, 5, 9, 9))
    _type(ed, "Hello")
    ed.ui.blur()
    name = ed.doc.get("hints")[-1]["text"]
    ed.choose(sel_.Selection(marks={("hints", len(ed.doc.get("hints")) - 1)}))
    ed.delete()
    assert ed.save()
    ed.undo()
    ed.panel_tab = "level"
    ed.draw()
    assert ed.hint_words(name) == "Hello"
    assert ed.save()
    assert json.loads((home / "data" / "strings.json").read_text())["en-US"][name] == "Hello"
    while ed.doc.done:
        ed.undo()
    ed.draw()
    assert ed.save()


def test_a_hint_can_be_deleted_while_its_words_are_typed(ed):
    before = len(ed.doc.get("hints", ()))
    at = _room(ed, 4, 4)
    ed.new_mark("hints", (*at, at[0] + 3, at[1] + 3))
    _type(ed, "Hel")
    ed.tool = ed.tools["mark"]
    _click(ed, _over(ed, (at[0] + 1, at[1] + 1)), 3)
    ed.ui.blur()
    ed.draw()
    assert len(ed.doc.get("hints", ())) == before


def test_the_hint_button_writes_a_hint_after_a_note_was_drawn(ed):
    ed.write_mark("notes")
    assert ed.tool.kind == "notes"
    ed.use_tool("brush")
    _click(ed, _button(ed, "Hint  (").rect.center)
    assert ed.tool.name == "mark" and ed.tool.kind == "hints"


def test_the_save_key_saves_what_is_being_typed(ed, home):
    ed.new_mark("hints", (5, 5, 9, 9))
    _type(ed, "Hello")
    _key(ed, pygame.K_s, CMD, "s")
    name = ed.doc.get("hints")[-1]["text"]
    assert not ed.doc.unsaved
    assert json.loads((home / "data" / "strings.json").read_text())["en-US"][name] == "Hello"


def test_a_pasted_hint_brings_words_that_are_not_saved(home):
    ed = open_editor("3")
    ed.new_mark("hints", (0, 0, 4, 4))
    ed.set_words("hints", 0, "Psst")
    ed.copy()
    ed.open("5")
    n = len(ed.doc.get("hints", ()))
    ed.draw()
    ed.paste()
    _click(ed, _over(ed, ed.doc.start))
    assert len(ed.doc.get("hints")) == n + 1
    assert ed.save() and _texts(home)["hint.3.1"] == "Psst"


def test_playing_shows_the_words_that_are_not_saved(ed):
    from scripts.localization import LocalizationService

    x, y = ed.doc.start
    ed.new_mark("hints", (x - 2, y - 2, x + 2, y + 1))
    _type(ed, "Boo")
    ed.start_play(here=False)
    assert ed.play is not None
    assert LocalizationService.get().translate("hint.3.1") == "Boo"
    ed.draw()
    ed.stop_play()


@pytest.mark.parametrize(
    "words, wrong",
    (
        ("", "no words"),
        ("[fly] away", "unknown action [fly]"),
        ("a line that is far too long for the top of a panel", "too wide"),
        ("a\nb\nc\nd\ne\nf", "too many lines"),
    ),
)
def test_the_checks_read_the_hints(ed, words, wrong):
    ed.new_mark("hints", (0, 0, 4, 4))
    ed.set_words("hints", 0, words)
    ed.draw()
    ed.level.checks.run(wait=True)
    assert any(f.rule == "hint" and wrong in f.text for f in ed.level.checks.found)


def test_an_element_is_made_to_measure_and_placed(ed):
    _key(ed, pygame.K_e)
    ed.hold_element("Island", width=9, depth=2, root=0)
    ed.draw()
    assert ed.floating.clip.size[0] == 9
    x, y = _room(ed, 11, 4)
    _click(ed, _over(ed, (x + 5, y + 1)))
    assert len(ed.sel.tiles) == len(ed.floating.clip.tiles) and ed.floating is not None  # it stays for the next place
    _key(ed, pygame.K_ESCAPE)
    assert ed.floating is None


def test_a_stamp_is_kept_with_the_project_and_placed_in_another_level(ed, home):
    ed.select_tile("stone", 0)
    x, y = _room(ed, 4)
    _drag(ed, _over(ed, (x, y)), _over(ed, (x + 3, y)))
    ed.sel = sel_.in_box(ed.doc, (x, y, x + 3, y), marks=False)
    ed.save_stamp("Small ledge")
    assert os.path.exists(home / "tools" / "worlds" / "stamps" / "small-ledge.json")
    ed.open("5")
    ed.palette_tab = "stamps"
    ed.draw()
    clip = ed.stamp_clips()["small-ledge"]
    ed.hold(clip, "Place", stays=True)
    n = len(ed.doc.tiles)
    _click(ed, _over(ed, _room(ed, 6, 3)))
    assert len(ed.doc.tiles) >= n + 3


def test_a_stamp_is_replaced_only_after_a_yes_and_a_broken_one_is_left_out(ed, home):
    x, y = ed.doc.start
    ed.sel = sel_.in_box(ed.doc, (x, y, x + 3, y + 3), marks=False)
    ed.save_stamp("Ledge")
    ed.sel = sel_.in_box(ed.doc, (x, y, x + 6, y + 6), marks=False)
    ed.save_stamp("ledge")
    assert isinstance(ed.page, pages.Dialog) and ed.stamp_clips()["ledge"].size[0] <= 4
    ed.page.answer(ed.page.answers[0][1])
    assert ed.stamp_clips()["ledge"].size[0] > 4
    (home / "tools" / "worlds" / "stamps" / "half-merged.json").write_text("<<<<<<< HEAD\n{")
    ed._stamps = None
    ed.palette_tab = "stamps"
    ed.draw()
    assert list(ed.stamp_clips()) == ["ledge"] and "cannot be read" in ed.message[0]


# --- the route -------------------------------------------------------------------------------------


def test_route_mode_edits_stops_with_undo_and_saves(ed, home):
    _key(ed, pygame.K_r)
    assert ed.route.active
    n = len(ed.route.route)
    _click(ed, _over(ed, _room(ed)))  # a click on empty map: a one-tile stop
    assert len(ed.route.route) == n + 1
    ed.draw()
    _key(ed, pygame.K_z, CMD)
    assert len(ed.route.route) == n
    _key(ed, pygame.K_o)
    saved = map_format.load(str(home / "data" / "maps" / "3.json"))
    assert len(saved["map_data"].get("route", [])) == n and not ed.doc.unsaved


def test_a_stop_on_a_platform_is_one_to_stand_in(ed):
    x, y = _room(ed)
    with ed.doc.step("A platform"):
        ed.doc.put((x, y), {"type": "moving_platform", "variant": 1, "dy": -2})
    above = ed.route.add((x, y - 3), (x, y - 2))
    beside = ed.route.add((x + 6, y - 3), (x + 6, y - 2))
    assert ed.route.route[above].ground and not ed.route.route[beside].ground


def _move_start(e, dx=1):
    x, y = e.doc.start
    with e.doc.step("Move the start"):
        e.doc.put((x, y), None)
        e.doc.put((x + dx, y), {"type": "spawners", "variant": 0})


def _asked_for(e, monkeypatch):
    """The plans the route asks for from here on, without a planner."""

    class Job:
        def __init__(self, title, what, level, *_args):
            asked.append((what, str(level)))

        running, done, all = True, 0, 0
        stop = staticmethod(lambda: None)

    asked = []
    monkeypatch.setattr(jobs, "Job", Job)
    return asked


@pytest.mark.parametrize("how", ["save", "plan key", "make ready"])
def test_saving_a_level_whose_planned_run_broke_plans_it_again(ed, monkeypatch, how):
    asked = _asked_for(ed, monkeypatch)
    ed.level.checks.run(wait=True)
    assert not ed.level.checks.needs_plan
    ed.save()
    assert not asked
    _move_start(ed)
    ed.level.checks.run(wait=True)
    assert ed.level.checks.needs_plan
    if how == "save":
        ed.save()
    elif how == "plan key":
        ed.route.plan()
    else:
        ed.make_ready()
    assert [what for what, _level in asked] == ["ready" if how == "make ready" else "plan"] and not ed.doc.unsaved


def test_a_level_saved_right_after_the_change_is_planned_once_it_was_checked(ed, monkeypatch):
    asked = _asked_for(ed, monkeypatch)
    ed.level.checks.run(wait=True)
    _move_start(ed)
    ed.save()
    assert not asked  # nobody knows yet whether the run still gets through
    _wait(ed, lambda: asked)
    assert asked == [("plan", "3")]


def test_a_level_changed_while_it_is_planned_is_planned_again_after_the_next_save(ed, monkeypatch):
    asked = _asked_for(ed, monkeypatch)
    ed.level.checks.run(wait=True)
    _move_start(ed)
    ed.save()
    _wait(ed, lambda: asked)
    _move_start(ed)
    ed.save()
    ed.level.checks.run(wait=True)
    ed.update(1 / 60)
    assert len(asked) == 1  # one at a time
    ed.route.job = None  # the first one is there
    ed.update(1 / 60)
    assert len(asked) == 2


def test_esc_leaves_the_route_mode(ed):
    _key(ed, pygame.K_r)
    assert _key(ed, pygame.K_ESCAPE) and not ed.route.active


# --- playing ----------------------------------------------------------------------------------------


def test_return_plays_the_unsaved_level_from_the_mouse_and_esc_comes_back(ed):
    x, y = ed.doc.start
    _hover(ed, _over(ed, (x, y - 2)))
    before = ed.doc.text()
    ed.prefs["sound"] = False
    _key(ed, pygame.K_RETURN)
    assert ed.play is not None
    ed.handle_event(_ev(pygame.KEYDOWN, key=pygame.K_d, mod=0, unicode="d"))
    for _ in range(40):
        ed.update(1 / 60)
    ed.draw()
    ed.handle_event(_ev(pygame.KEYDOWN, key=pygame.K_F6, mod=0, unicode=""))
    assert ed.play.slow
    _key(ed, pygame.K_ESCAPE)
    assert ed.play is None and ed.level.trail
    ed.draw()
    assert ed.doc.text() == before and not ed.doc.unsaved


def test_the_planned_run_can_be_watched(ed):
    ed.prefs["sound"] = False
    _key(ed, pygame.K_F8)
    assert ed.play.plan
    ed.draw()
    for _ in range(60 * 60):
        ed.update(1 / 60)
        if ed.play is None:
            break
    assert ed.level.trail.finished and not ed.level.trail.deaths


def test_an_error_of_the_game_ends_the_test_and_not_the_editor(ed):
    ed.start_play(False)

    def broken(dt):
        raise KeyError("half drawn")

    ed.play.state.update = broken
    for _ in range(3):
        ed.update(1 / 60)
        ed.draw()
    assert ed.play is None and "half drawn" in ed.message[0]


def test_a_click_goes_on_in_the_talk_of_a_boss(home):
    ed = open_editor("42")
    ed.start_play(False)
    say(ed.play.game, "boss_before")
    talk = ed.play.game.talk
    _click(ed, (700, 600))
    assert talk.shown >= len(talk.text)  # the whole line, then the next one
    _click(ed, (700, 600))
    assert talk.line == 1


def test_a_playtest_is_heard_also_where_the_game_was_never_turned_up(ed, monkeypatch):
    monkeypatch.setattr(settings, "_music_volume", 0.0)  # a new copy of the project
    monkeypatch.setattr(settings, "_sound_volume", 0.0)
    ed.start_play()
    audio = AudioService.get()
    assert min(audio.own_volumes) > 0
    ed.draw()
    _key(ed, pygame.K_F9)
    assert ed.play is not None and audio.own_volumes == (0.0, 0.0)
    _key(ed, pygame.K_F9)
    assert min(audio.own_volumes) > 0
    _key(ed, pygame.K_ESCAPE)
    assert audio.own_volumes is None and (settings.music_volume, settings.sound_volume) == (0.0, 0.0)
    monkeypatch.setattr(settings, "_sound_volume", 0.3)  # what the player chose counts, music off as well
    ed.start_play()
    assert audio.own_volumes == (0.0, 0.3)


def test_the_music_and_the_ambience_end_with_the_playtest(ed, monkeypatch):
    monkeypatch.setenv("NINJA_GAME_TESTING", "0")  # (otherwise there is none)
    audio = AudioService.get()
    ed.start_play()
    _wait(ed, lambda: audio._ambience_snd is not None and audio._is_music_busy())
    ed.stop_play()
    assert not pygame.mixer.get_busy() and not audio._is_music_busy() and audio._ambience_name is None


def test_a_single_change_goes_back_to_the_last_commit(ed, monkeypatch):
    before, text = ed.doc.copy(), ed.doc.text()
    monkeypatch.setattr("tools.editor.diff.committed", lambda path: before)
    ed.select_tile("stone", 0)
    x, y = _room(ed, 9, 2)
    _drag(ed, _over(ed, (x, y)), _over(ed, (x + 2, y)))
    _click(ed, _over(ed, (x + 7, y)))
    _key(ed, pygame.K_c)
    assert "4 new" in ed.message[0]
    ed.draw()
    _hover(ed, _over(ed, (x + 1, y)))
    _key(ed, pygame.K_c, SHIFT)
    assert ed.doc.at((x, y)) is None and ed.doc.at((x + 2, y)) is None and ed.doc.at((x + 7, y))
    _hover(ed, _over(ed, (x + 7, y)))
    ed.draw()
    _key(ed, pygame.K_c, SHIFT)
    assert ed.doc.text() == text and not ed.level.changes.diff.piece((x + 7, y))


# --- the levels ---------------------------------------------------------------------------------------


def test_levels_stay_open_with_their_undo_and_the_browser_finds_them(ed):
    ed.select_tile("stone", 0)
    at = _room(ed)
    _click(ed, _over(ed, at))
    _key(ed, pygame.K_PAGEDOWN)
    order = campaign.order(campaign.load())
    assert ed.doc.name == str(order[order.index(3) + 1])
    assert not ed.doc.unsaved
    _key(ed, pygame.K_o, CMD)
    assert isinstance(ed.page, pages.Browser)
    ed.draw()
    _type(ed, "2-1")
    ed.draw()
    _key(ed, pygame.K_RETURN)
    assert ed.page is None and ed.place_of(ed.doc.name) == "2-1"
    ed.open("3")
    assert ed.doc.unsaved
    _key(ed, pygame.K_z, CMD)
    assert ed.doc.at(at) is None


def test_a_new_level_becomes_part_of_the_campaign(ed, home):
    new = campaign.next_id(campaign.load(), campaign.map_ids())
    old = {lvl: campaign.card(lvl)["line"] for lvl in campaign.order(campaign.load())}
    _key(ed, pygame.K_n, CMD)
    _type(ed, "Lantern Bridge")
    ed.draw()
    _key(ed, pygame.K_RETURN)
    assert ed.doc.name == "lantern-bridge" and ed.doc.unsaved
    ed.level.checks.run(wait=True)
    assert [f.rule for f in ed.level.checks.errors] == ["route"]  # it is whole but for its route
    ed.save()
    assert os.path.exists(home / "data" / "maps" / "lantern-bridge.json")
    ed.open_place()
    ed.page.pick("41")
    assert ed.doc.map_id == new and ed.level.title == "Lantern Bridge" and ed.place_of(str(new)) == "1-3"
    assert not os.path.exists(home / "data" / "maps" / "lantern-bridge.json")
    data = campaign.load()
    assert campaign.order(data)[:3] == [0, 41, new] and not campaign.problems(data, campaign.map_ids())
    assert "Lantern Bridge" in (home / "docs" / "campaign.md").read_text(encoding="utf-8")
    assert level_info.level_info(new).name == "Lantern Bridge"
    # every other level still tells its part, and the checks say what the new one lacks
    assert {lvl: campaign.card(lvl)["line"] for lvl in old} == old and ed.card_line() == ""
    ed.route.draft()
    ed.route.plan(wait=True)
    ed.level.checks.load_plan()
    ed.level.checks.run(wait=True)
    assert [f.rule for f in ed.level.checks.errors] == ["card"] * 4
    ed.set_card_line("Somebody still lights the lanterns.")
    ed.edit_entry(setting="A bridge of lanterns", gameplay="One jump")
    ed.suggest_targets()
    ed.level.checks.run(wait=True)
    assert not ed.level.checks.errors
    ed.save()
    assert (
        campaign.card(new)["line"] == "Somebody still lights the lanterns." and lint.errors(lint.lint_level(new)) == []
    )


def test_a_level_can_be_put_before_another_one(ed):
    first = campaign.load()["chapters"][1]["levels"][0]["id"]
    ed.page = pages.Browser(ed)
    ed.page.move("3")
    ed.draw()
    pygame.key.set_mods(SHIFT)
    ed.page.pick(str(first))
    assert ed.place_of("3") == "2-1" and ed.place_of(str(first)) == "2-2"
    ed.open("new-one", document.new_map("new-one"))
    ed.save()
    ed.page = pages.Browser(ed, choosing=True)
    ed.page.pick("3")
    assert ed.place_of(ed.doc.name) == "2-1" and ed.place_of("3") == "2-2"


def test_name_story_and_medals_are_edited_in_the_panel_and_saved_with_the_level(ed, home):
    ed.edit_entry(name="Another Name", setting="Another story")
    ed.set_target(0, "1,5")
    ed.set_target(1, "3")
    ed.set_target(2, "2")  # bronze cannot be shorter than silver
    entry = ed.doc.get("entry")
    assert entry["targets"][:2] == [1.5, 3] and entry["targets"][2] > 3
    assert campaign.entry(campaign.load(), 3)["name"] != "Another Name"
    ed.save()
    assert campaign.entry(campaign.load(), 3) == entry
    assert "Another Name" in (home / "docs" / "campaign.md").read_text(encoding="utf-8")
    _key(ed, pygame.K_z, CMD)
    assert ed.doc.unsaved
    for _ in range(3):
        _key(ed, pygame.K_z, CMD)
    ed.save()
    with open(os.path.join(ROOT, "data", "levels.json"), encoding="utf-8") as f:
        assert (home / "data" / "levels.json").read_text(encoding="utf-8") == f.read()


def test_a_file_changed_by_something_else_is_loaded_or_asked_about(ed, home):
    path = home / "data" / "maps" / "3.json"
    other = map_format.load(str(path))
    other["map_data"]["about"] = ["Changed outside"]
    map_format.save(str(path), other)
    ed._disk_at = -9
    ed.look_at_disk()
    assert ed.doc.get("about") == ["Changed outside"] and not ed.doc.unsaved
    ed.set_field("about", ["Mine"], "Change the notes")
    other["map_data"]["about"] = ["Changed again"]
    map_format.save(str(path), other)
    ed._disk_at = -9
    ed.look_at_disk()
    assert ed.level.banner is not None and ed.doc.get("about") == ["Mine"]
    ed.draw()
    ed.level.banner.answers[1][1]()  # keep mine
    ed.save()
    assert map_format.load(str(path))["map_data"]["about"] == ["Mine"]


def test_a_save_waits_for_the_answer_when_the_file_was_changed(ed, home):
    path = home / "data" / "maps" / "3.json"
    ed.set_field("about", ["Mine"], "Change the notes")
    other = map_format.load(str(path))
    other["map_data"]["about"] = ["Theirs"]
    map_format.save(str(path), other)
    assert not ed.save() and ed.level.banner is not None
    ed.level.banner = None
    ed.open("5")
    assert not ed.save_all()  # and the level it is about comes to the front
    assert ed.doc.name == "3" and ed.level.banner is not None
    assert map_format.load(str(path))["map_data"]["about"] == ["Theirs"]
    ed.level.banner.answers[1][1]()  # keep mine
    assert ed.save() and map_format.load(str(path))["map_data"]["about"] == ["Mine"]


def test_unsaved_work_is_offered_again_after_a_crash(ed):
    """Of every level that was open, with what is kept beside the map; a new draft, too."""
    ed.set_field("about", ["Not saved"], "Change the notes")
    ed.new_mark("hints", (5, 5, 9, 9))
    _type(ed, "Hello")
    ed.ui.blur()
    ed.edit_entry(name="Another name")
    ed.set_card_line("Another line")
    ed.open("new-one", document.new_map("new-one"))
    ed.set_field("about", ["A draft"], "Change the notes")
    ed.keep_aside(now_too=True)
    again = open_editor("3")
    assert again.level.banner is not None and again.doc.get("about") != ["Not saved"]
    again.level.banner.answers[0][1]()
    assert again.doc.get("about") == ["Not saved"] and again.doc.unsaved
    assert again.hint_words(again.doc.get("hints")[-1]["text"]) == "Hello"
    assert (again.level.title, again.card_line()) == ("Another name", "Another line")
    again.save()
    assert again.doc.recovery() is None and campaign.card(3)["line"] == "Another line"
    again.page = pages.Browser(again)
    again.draw()
    assert "new-one" in again.page.drafts
    again.page.pick("new-one")
    again.level.banner.answers[0][1]()
    assert again.doc.get("about") == ["A draft"]


def test_a_copy_of_unsaved_work_goes_when_all_of_it_is_undone(ed):
    ed.set_field("about", ["Not saved"], "Change the notes")
    ed.keep_aside(now_too=True)
    assert document.left_behind() == {"3"}
    ed.undo()
    ed.keep_aside()
    assert not document.left_behind()


def test_unsaved_work_is_kept_as_soon_as_the_hands_rest(ed, monkeypatch):
    """It was kept every 15 seconds: a crash took all since then."""
    now = [1000.0]
    monkeypatch.setattr(document.time, "monotonic", lambda: now[0])

    def kept():
        ed.keep_aside()
        return map_format.load(ed.doc.recovery_path)["map_data"].get("about")

    ed.set_field("about", ["One"], "One")
    assert kept() == ["One"]
    for word in ("Two", "Three"):  # no pause between them
        now[0] += 0.5
        ed.set_field("about", [word], word)
        assert kept() == ["One"]
    now[0] += document.PAUSE_SECONDS
    assert kept() == ["Three"]
    for _ in range(40):  # and never one for long
        now[0] += 0.5
        ed.set_field("about", [str(now[0])], "On")
        last = kept()
    assert float(last[0]) >= now[0] - document.AUTOSAVE_SECONDS


def test_a_draft_that_was_never_saved_has_its_picture_among_the_levels(ed):
    ed.open("bridge", document.new_map("bridge"))
    ed.keep_aside(now_too=True)
    again = open_editor("3")
    browser = pages.Browser(again)
    picture = browser.picture("bridge")
    assert len({tuple(picture.get_at((x, picture.get_height() // 2))) for x in range(picture.get_width())}) > 1


def test_a_map_file_that_cannot_be_read_does_not_stop_the_editor(ed, home):
    maps = home / "data" / "maps"
    (maps / "5.json").write_text("<<<<<<< HEAD\n{")
    ed.open("5")
    assert ed.doc.name == "3" and "cannot be read" in ed.message[0]
    ed.page = pages.Browser(ed)
    ed.draw()
    ed.page.copy("5")
    ed.page.close()
    ed.set_field("about", ["Mine"], "Change the notes")
    (maps / "3.json").write_text("<<<<<<< HEAD\n{")
    ed._disk_at = -9
    ed.look_at_disk()
    ed.level.banner.answers[0][1]()  # load the file
    assert "cannot be read" in ed.message[0] and ed.doc.get("about") == ["Mine"]
    with pytest.raises(SystemExit, match="cannot be opened"):
        app.Editor("5")
    ed.save_prefs()  # the last level was "3"
    assert app.Editor().doc.name == str(campaign.order(campaign.load())[0])  # the first that can be read


def test_a_save_leaves_what_a_pull_changed_in_the_campaign(ed):
    data = campaign.load()
    campaign.change(data, 3, setting="Written by somebody else")
    campaign.save(data)
    ed.edit_entry(name="Another name")
    assert ed.save()
    entry = campaign.entry(campaign.load(), 3)
    assert (entry["name"], entry["setting"]) == ("Another name", "Written by somebody else")


@pytest.mark.parametrize("key", [pygame.K_o, pygame.K_n, pygame.K_k])
def test_one_esc_closes_a_page_also_while_something_is_typed_there(ed, key):
    _key(ed, key, CMD)
    ed.draw()
    _type(ed, "ab")
    assert ed.page is not None and ed.ui.typing is not None
    _key(ed, pygame.K_ESCAPE)
    assert ed.page is None and ed.ui.typing is None


def test_esc_closes_one_thing_after_the_other_then_saves_and_quits(ed, home):
    ed.select_all()
    ed.show_reach = True
    assert _key(ed, pygame.K_ESCAPE) and not ed.sel
    assert _key(ed, pygame.K_ESCAPE) and not ed.show_reach
    ed.set_field("about", ["Saved on the way out"], "Change the notes")
    assert _key(ed, pygame.K_ESCAPE) and "again" in ed.message[0]
    assert not _key(ed, pygame.K_ESCAPE)
    assert map_format.load(str(home / "data" / "maps" / "3.json"))["map_data"]["about"] == ["Saved on the way out"]


def test_closing_the_window_asks_about_unsaved_work(ed, home):
    ed.set_field("about", ["Not saved"], "Change the notes")
    assert ed.handle_event(_ev(pygame.QUIT))
    assert isinstance(ed.page, pages.Dialog)
    ed.draw()
    _key(ed, pygame.K_ESCAPE)
    assert ed.page is None and not ed.closing
    ed.handle_event(_ev(pygame.QUIT))
    ed.page.answer(ed.page.answers[1][1])  # do not save
    assert ed.closing and not ed.handle_event(_ev(pygame.QUIT))
    assert "about" not in map_format.load(str(home / "data" / "maps" / "3.json"))["map_data"]


# --- the checks, the commands ----------------------------------------------------------------------------


def test_closing_the_window_while_playing_asks_as_well(ed):
    with ed.doc.step("A tile"):
        ed.doc.put((2, 2), {"type": "stone", "variant": 0})
    ed.start_play()
    assert ed.handle_event(_ev(pygame.QUIT))
    assert ed.play is None and isinstance(ed.page, pages.Dialog)


def test_the_checks_find_what_is_wrong_and_a_reason_allows_it(ed):
    at = ed.doc.start
    with ed.doc.step("Take the start away"):
        ed.doc.put(at, None)
    ed.level.checks.run(wait=True)
    assert [f.rule for f in ed.level.checks.errors] == ["start"]
    ed.panel_tab = "checks"
    ed.draw()
    ed.show_finding(ed.level.checks.errors[0])
    ed.waive("start", "a test without a start")
    ed.level.checks.run(wait=True)
    assert not ed.level.checks.errors
    ed.draw()
    ed.waive("start", "")
    _key(ed, pygame.K_z, CMD)
    assert ed.doc.get("waivers")


def test_text_is_broken_at_its_spaces_to_the_width_of_its_place(ed):
    font = ed.fonts.small
    text = "The tutorial: run, jump and a wall slide, each with its keys\n\nAnaverylongwordwithoutanyspaceatall ok"
    for w in (40, 90, 300):
        rows = ui.wrap_text(font, text, w)
        assert all(font.size(row)[0] <= w for row in rows)
        assert "".join(rows).replace(" ", "") == text.replace(" ", "").replace("\n", "")
        for row, following in zip(rows, rows[1:]):  # nothing more would have fitted
            word = following.split(" ")[0]
            assert not row or not word or row.endswith("keys") or font.size(f"{row} {word}")[0] > w or " " not in row
    assert ui.wrap_text(font, "", 90) == [""]


def test_every_command_has_its_own_key_and_the_palette_finds_it(ed):
    keys = [k for c in ed.commands for k in c.keys]
    assert len(keys) == len(set(keys))
    _key(ed, pygame.K_k, CMD)
    assert isinstance(ed.page, pages.Palette)
    _type(ed, "plain tiles")
    ed.draw()
    _key(ed, pygame.K_RETURN)
    assert ed.page is None and ed.prefs["look"] == "tiles"


def test_keys_work_on_other_keyboards_and_names_follow_the_computer(monkeypatch):
    def press(key, mod=0, text=""):
        return _ev(pygame.KEYDOWN, key=key, mod=mod, unicode=text)

    assert commands.matches("[", press(pygame.K_5, ALT, "["))  # a German Mac keyboard: Option 5
    assert commands.matches("0", press(pygame.K_KP0, 0, "0"))
    assert not commands.matches("Z", press(pygame.K_z, CMD, "z"))
    assert not commands.matches("Cmd Z", press(pygame.K_z, CMD | SHIFT, "z"))
    monkeypatch.setattr(commands, "MAC", False)
    assert commands.shown_key("Cmd Shift Z") == "Ctrl Shift Z" and commands.shown_key("Option drag") == "Alt drag"


def test_every_panel_draws_for_every_level(home):
    ed = open_editor("0")
    for name in [*map(str, campaign.order(campaign.load())), "calibration"]:
        ed.open(name)
        ed.level.checks.run(wait=True)
        for tab in ("properties", "level", "checks", "keys"):
            ed.panel_tab = tab
            ed.draw()
        assert not ed.level.look.error, name
        assert not ed.doc.unsaved
        del ed.levels[name]


def test_the_largest_level_is_drawn_without_measuring_its_texts_again(home, monkeypatch):
    """The panel measured the story of the level again in every frame: 6 frames a second."""
    size = {i: os.path.getsize(f"data/maps/{i}.json") for i in campaign.order(campaign.load())}
    e = open_editor(max(size, key=size.get))
    e.panel_tab = "level"
    e.draw()
    wraps = ui.wrap_spans.cache_info().misses
    facts = []
    monkeypatch.setattr(ui, "map_bounds", lambda tilemap: facts.append(1))
    e.level_facts()
    e.draw()
    assert ui.wrap_spans.cache_info().misses == wraps and not facts


def test_the_editor_runs_and_remembers_its_state(home, monkeypatch):
    monkeypatch.setenv("EDITOR_MAX_FRAMES", "3")
    monkeypatch.setattr(pygame, "quit", lambda: None)
    e = open_editor("5")
    e.toggle("map")
    e.run()
    again = app.Editor()
    assert again.doc.name == "5" and again.prefs["map"] and isinstance(again.page, pages.Browser)
    again.draw()


def test_a_worker_says_how_far_it_is_and_what_came_of_it(monkeypatch):
    monkeypatch.chdir(ROOT)
    job = jobs.Job("Nonsense", "nonsense").wait()
    assert not job.ok and job.outcome


# --- nothing stops it ---------------------------------------------------------------


def test_a_tile_with_a_look_of_its_own_can_be_picked(ed):
    """A crumbling block that is cracked already has no picture in the palette: the window stopped."""
    tile = (ed.doc.start[0] + 2, ed.doc.start[1] - 4)
    for variant in (1, 99):
        with ed.doc.step("A cracked block"):
            ed.doc.put(tile, {"type": "crumble", "variant": variant})
        assert ed.pick_tile(tile, (tile[0] * 16 + 8, tile[1] * 16 + 8)) and ed.variant == variant
        for look in ("game", "tiles"):
            ed.prefs["look"] = look
            ed.draw()


def test_a_whole_level_at_the_mouse_can_be_zoomed(ed):
    """All of it was made larger for it: a picture of gigabytes."""
    ed.select_all()
    ed.duplicate()
    for zoom in (8, 1, 0.0625):
        ed.set_zoom(zoom)
        _hover(ed, ed.layout()["view"].center)
        ed.draw()
        view = ed.layout()["view"]
        largest = max(img.get_width() * img.get_height() for img in ed.pics._scaled.values())
        assert largest <= (view.w + 300) * (view.h + 300)


def test_a_piece_at_the_mouse_looks_the_same_in_and_out_of_the_edge_of_the_view(ed):
    clip = sel_.Clip(tiles={(x, 0): {"type": "stone", "variant": 0, "pos": [x, 0]} for x in range(40)}, size=(40, 1))
    shown = []
    for cam in (0, 15 * 16 + 5):
        surf = pygame.Surface((300, 100))
        c = overlays.Canvas(surf, (cam, 0), 2, ed.fonts)
        overlays.clip(c, ed.pics, clip, (2, 1), frame=False)
        shown.append(surf)
    left, right = shown
    assert left.get_at((2 * 32 + 5, 40)) != (0, 0, 0) and left.get_at((2 * 32 - 5, 40)) == (0, 0, 0)
    for x in range(0, 300, 7):  # 40 tiles of the same: from tile to tile the same picture
        assert right.get_at((x, 40)) == left.get_at((64 + (x + 2 * 5 + 15 * 32 - 64) % 32, 40)), x


def test_keys_that_change_the_level_wait_for_the_mouse_button(ed):
    """Del took away the platform whose handle was being dragged."""
    sx, sy = ed.doc.start
    with ed.doc.step("A note"):
        ed.doc.set("notes", [{"at": [sx, sy - 6, sx + 3, sy - 4], "text": "rest"}])
    ed.use_tool("select")
    ed.choose(sel_.Selection(marks={("notes", 0)}))
    grip = next(place for place, _act, _label in ed.tools["select"].handles(ed.canvas()))
    v = ed.layout()["view"]
    at = (v.x + grip.centerx, v.y + grip.centery)
    _press(ed, at)
    assert ed.drawing
    _key(ed, pygame.K_DELETE)
    _key(ed, pygame.K_d, CMD)
    _hover(ed, (at[0] - 64, at[1] - 64))
    ed.draw()
    _key(ed, pygame.K_EQUALS, text="=")  # to look at it is fine
    _release(ed, (at[0] - 64, at[1] - 64))
    assert not ed.drawing and len(ed.doc.get("notes")) == 1
    _key(ed, pygame.K_DELETE)
    assert not ed.doc.get("notes")


def test_the_other_button_waits_for_a_stroke(ed):
    """With the right one still erasing, a click on Save or on another level came in between."""
    tile = (ed.doc.start[0], ed.doc.start[1] - 4)
    _press(ed, _over(ed, tile), 3)
    steps, tool = len(ed.doc.done), ed.tool
    for hit in list(ed.ui.hits):
        if hit.click is not None:
            ed.handle_event(_ev(pygame.MOUSEBUTTONDOWN, pos=hit.rect.center, button=1))
    assert ed.page is None and ed.play is None and ed.tool is tool and ed.doc.in_step
    _release(ed, _over(ed, tile), 3)
    assert not ed.doc.in_step and len(ed.doc.done) in (steps, steps + 1)


def test_a_small_window_shows_a_part(ed):
    for size in ((200, 150), (640, 360), (1400, 860)):
        pygame.display.set_mode(size, pygame.RESIZABLE)
        ed.handle_event(_ev(pygame.VIDEORESIZE, size=size, w=size[0], h=size[1]))
        for zoom in (2, 0.25):
            ed.set_zoom(zoom)
            ed.draw()
            ed.show()


@pytest.mark.parametrize("text", ["[1, 2]", "nonsense", '{"tab": "gone", "look": "none", "last": "gone"}'])
def test_what_it_remembers_can_be_anything(home, text):
    os.makedirs(os.path.dirname(app.PREFS), exist_ok=True)
    with open(app.PREFS, "w", encoding="utf-8") as f:
        f.write(text)
    e = open_editor("3")
    assert e.panel_tab in app.CHOICES["tab"] and e.prefs["look"] == "game"
    e.close()


def test_a_broken_map_is_not_opened_and_stays_as_it_is(ed):
    path = os.path.join("data", "maps", "broken.json")
    with open(path, "w", encoding="utf-8") as f:
        f.write('{"map_data": {}}')
    ed.open("broken")
    assert ed.doc.name == "3" and "cannot be read" in ed.message[0]
    with open(path, encoding="utf-8") as f:
        assert f.read() == '{"map_data": {}}'


def test_a_level_whose_name_could_not_be_saved_is_not_saved(ed, monkeypatch):
    def full(*_args, **_kwargs):
        raise OSError("no space left")

    ed.edit_entry(name="Another name")
    with monkeypatch.context() as m:
        m.setattr(campaign, "save", full)
        assert not ed.save()
    assert ed.level.unsaved and "no space left" in ed.message[0]
    assert ed.save() and not ed.level.unsaved
    assert campaign.entry(campaign.load(), 3)["name"] == "Another name"


def test_only_the_levels_looked_at_last_keep_their_pictures(ed):
    with ed.doc.step("A tile"):
        ed.doc.put((0, 0), {"type": "stone", "variant": 0})
    first = ed.level
    for name in ("4", "5", "6"):
        ed.open(name)
        ed.draw()
    assert len(ed.recent) == levels.DRAWN and first.look.game is None and not first.look.pieces
    ed.open("3")
    ed.draw()
    assert ed.level is first and first.look.ready and first.doc.undo() == "A tile"


def test_a_box_can_not_be_larger_than_a_level(ed):
    ed.select_tile("stone", 0)
    ed.use_tool("rect")
    ed.tool.press((0, 0), None)
    ed.tool.release((999, 999), None)
    assert not ed.doc.done and "at most" in ed.message[0]


def test_ctrl_c_in_the_terminal_loses_nothing(ed, monkeypatch):
    with ed.doc.step("A tile"):
        ed.doc.put((0, 0), {"type": "stone", "variant": 0})

    def interrupted(_dt):
        raise KeyboardInterrupt

    monkeypatch.setattr(ed, "frame", interrupted)
    with pytest.raises(KeyboardInterrupt):
        ed.run()
    assert document.Document("3").recovery() is not None


@pytest.mark.parametrize("seed", range(4))
def test_wild_hands_do_not_stop_it(home, seed):
    """Anything in any order, in windows of every shape: it goes on, and every step can be undone."""
    rnd = random.Random(seed)
    sizes = [(1760, 910), (1400, 860), (2560, 1080), (900, 700)]
    e = open_editor(rnd.choice(["3", "14", "41", "42"]))
    keys = [(k, c) for c in e.commands for k in c.keys if c.name not in ("Full screen", "Make ready")]
    e.route.plan = lambda: None  # (a minute's work in a process of its own)

    def resize(size):
        pygame.display.set_mode(size, pygame.RESIZABLE)
        e.handle_event(_ev(pygame.VIDEORESIZE, size=size, w=size[0], h=size[1]))

    resize(sizes[seed])
    pos, down = e.layout()["view"].center, 0
    for _ in range(160):
        what = rnd.random()
        if what < 0.1 and (e.page is not None or e.play is not None):
            _key(e, pygame.K_ESCAPE)
        elif what < 0.45:
            v = e.layout()["view"]
            hits = [h.rect for h in e.ui.hits] if rnd.random() < 0.3 else []
            box = rnd.choice(hits) if hits else v
            pos = (rnd.randint(box.left, box.right), rnd.randint(box.top, box.bottom))
            _hover(e, pos)
            if down:
                e.handle_event(_ev(pygame.MOUSEBUTTONUP, pos=pos, button=down))
                down = 0
            elif rnd.random() < 0.7:
                down = rnd.choice([1, 1, 2, 3])
                e.handle_event(_ev(pygame.MOUSEBUTTONDOWN, pos=pos, button=down))
        elif what < 0.6:
            _wheel(e, rnd.choice([-6, -6, -1, 1, 5, 0.3]), rnd.choice([0, 0, 0, SHIFT, ALT]))
        elif what < 0.95:
            *mods, key = rnd.choice(keys)[0].split(" ")
            code = commands.NAMED.get(key) or ord(key.lower())
            mod = sum({"Cmd": CMD, "Shift": SHIFT}[m] for m in mods)
            if _key(e, code, mod, "" if key in commands.NAMED else key if "Shift" in mods else key.lower()) is False:
                e.closing = False
        elif what < 0.98:
            resize(rnd.choice(sizes))
        elif e.page is None and e.play is None:
            e.open(rnd.choice(["3", "41", "42"]))
        e.update(1 / 60)
        e.draw()
        assert not e.level.look.error or "no start" in e.level.look.error, e.level.look.error
    e.settle()
    doc = e.doc
    now, steps = doc.text(), len(doc.done)
    while doc.undo():
        pass
    for _ in range(steps):
        doc.redo()
    assert doc.text() == now
    pygame.key.set_mods(0)
    pygame.display.quit()
