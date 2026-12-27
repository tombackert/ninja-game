"""The level editor's window: painting, undo, zoom, the palette and route mode (editor.py)."""

import pygame
import pytest

from scripts import editor_ui as ui
from scripts import map_format

MAP = "3"


@pytest.fixture
def ed(tmp_path, monkeypatch):
    import editor as editor_mod
    from scripts.settings import settings

    monkeypatch.setattr(settings, "save_settings", lambda *a, **k: None)
    e = editor_mod.Editor(MAP)
    e.screen = pygame.display.set_mode((1400, 860), pygame.RESIZABLE)
    e.map_path = str(tmp_path / "3.json")  # saves go to a scratch file, the map stays as it is
    e.center_on_map()
    e.draw()
    yield e
    pygame.display.quit()


def _ev(kind, **kw):
    return pygame.event.Event(kind, **kw)


def _screen_of_tile(e, tile):
    """Screen px over the middle of a tile."""
    v = e.layout()["view"]
    x, y = e.to_screen(tile[0] * 16 + 8, tile[1] * 16 + 8)
    return v.x + x, v.y + y


def _click(e, pos, button=1):
    e.handle_event(_ev(pygame.MOUSEMOTION, pos=pos, rel=(0, 0), buttons=(0, 0, 0)))
    e.handle_event(_ev(pygame.MOUSEBUTTONDOWN, pos=pos, button=button))
    e.handle_event(_ev(pygame.MOUSEBUTTONUP, pos=pos, button=button))


def _key(e, key, mod=0):
    return e.handle_event(_ev(pygame.KEYDOWN, key=key, mod=mod, unicode=""))


def _empty_tile(e):
    v = e.layout()["view"]
    for ty in range(-40, 40):
        for tx in range(-40, 40):
            pos = _screen_of_tile(e, (tx, ty))
            if v.inflate(-40, -40).collidepoint(pos) and f"{tx};{ty}" not in e.tilemap.tilemap:
                return (tx, ty), pos
    raise AssertionError("no empty tile in view")


def test_a_palette_click_picks_the_tile_and_painting_undoes_and_redoes(ed):
    cell = next((r, tip) for r, _a, tip in ed.buttons if tip.startswith("Spawner · Turret"))
    _click(ed, cell[0].center)
    assert (ed.tile_group, ed.tile_variant) == ("spawners", 3)

    tile, pos = _empty_tile(ed)
    _click(ed, pos)
    assert ed.tilemap.tilemap[f"{tile[0]};{tile[1]}"]["type"] == "spawners"
    assert ed.unsaved and len(ed.undo_stack) == 1
    ed.draw()  # the new spawner is drawn as its character

    _key(ed, pygame.K_z, pygame.KMOD_META)
    assert f"{tile[0]};{tile[1]}" not in ed.tilemap.tilemap
    _key(ed, pygame.K_z, pygame.KMOD_META | pygame.KMOD_SHIFT)
    assert f"{tile[0]};{tile[1]}" in ed.tilemap.tilemap

    _click(ed, pos, button=3)  # right click erases
    assert f"{tile[0]};{tile[1]}" not in ed.tilemap.tilemap
    assert len(ed.undo_stack) == 2


def test_a_stroke_fills_the_tiles_between_two_mouse_positions(ed):
    ed.select("stone", 4)
    (tx, ty), pos = _empty_tile(ed)
    ed.handle_event(_ev(pygame.MOUSEMOTION, pos=pos, rel=(0, 0), buttons=(1, 0, 0)))
    ed.handle_event(_ev(pygame.MOUSEBUTTONDOWN, pos=pos, button=1))
    far = (pos[0] + 5 * 16 * ed.zoom, pos[1])
    ed.handle_event(_ev(pygame.MOUSEMOTION, pos=far, rel=(0, 0), buttons=(1, 0, 0)))
    ed.update(0)
    ed.handle_event(_ev(pygame.MOUSEBUTTONUP, pos=far, button=1))
    assert all(ed.tilemap.tilemap[f"{tx + i};{ty}"]["variant"] == 4 for i in range(6))
    assert len(ed.undo_stack) == 1  # one stroke, one undo step


def test_zoom_goes_out_to_the_whole_map_and_back_with_a_click_on_the_zoom(ed):
    assert ed.zoom == ui.DEFAULT_ZOOM
    _key(ed, pygame.K_0)  # whole map
    b = ui.map_bounds(ed.tilemap)
    v = ed.layout()["view"]
    assert b.w * ed.zoom <= v.w and b.h * ed.zoom <= v.h
    ed.draw()
    zoom_button = next(r for r, _a, tip in ed.buttons if tip.startswith("Click: default zoom"))
    s = ed.layout()["status"]
    assert zoom_button.right > s.right - 20 and s.collidepoint(zoom_button.center)  # bottom right corner
    _click(ed, zoom_button.center)
    assert ed.zoom == ui.DEFAULT_ZOOM

    before = ed.world_at((v.x + 100, v.y + 80))
    ed.mouse = (v.x + 100, v.y + 80)
    ed.handle_event(_ev(pygame.MOUSEWHEEL, x=0, y=1, precise_x=0.0, precise_y=1.0, flipped=False))
    assert ed.zoom > ui.DEFAULT_ZOOM
    after = ed.world_at((v.x + 100, v.y + 80))
    assert abs(after[0] - before[0]) < 1 and abs(after[1] - before[1]) < 1  # zoomed at the mouse


def test_the_window_can_be_resized(ed):
    ed.screen = pygame.display.set_mode((1100, 700), pygame.RESIZABLE)
    ed.handle_event(_ev(pygame.VIDEORESIZE, size=(1100, 700), w=1100, h=700))
    lay = ed.layout()
    assert lay["status"].bottom == 700 and lay["view"].right <= 1100
    ed.draw()
    _key(ed, pygame.K_h)  # the key panel hides, the map gets its room
    assert ed.layout()["view"].right == 1100


def test_route_mode_edits_waypoints_with_undo_and_saves(ed, tmp_path):
    _key(ed, pygame.K_r)
    assert ed.route_layer.active
    n = len(ed.route_layer.route)
    _tile, pos = _empty_tile(ed)
    _click(ed, pos)  # a click on empty map: a one-tile waypoint
    assert len(ed.route_layer.route) == n + 1
    ed.draw()
    _key(ed, pygame.K_z, pygame.KMOD_CTRL)
    assert len(ed.route_layer.route) == n
    _key(ed, pygame.K_o)
    saved = map_format.load(str(tmp_path / "3.json"))
    assert len(saved["map_data"].get("route", [])) == n and not ed.unsaved


def _hover(e, pos):
    e.handle_event(_ev(pygame.MOUSEMOTION, pos=pos, rel=(0, 0), buttons=(0, 0, 0)))


def test_moving_elements_are_in_the_palette_and_place_one_per_click(ed):
    tips = set()
    for scroll in range(0, 3000, 200):  # the palette scrolls: collect its cells all the way down
        ed.palette_scroll = scroll
        ed.draw()
        tips.update(tip for _r, _a, tip in ed.buttons)
    ed.palette_scroll = 0
    ed.draw()
    for tip in ("Moving platform · horizontal", "Sawblade · vertical", "Spring · facing up"):
        assert tip in tips
    ed.select("moving_platform", 0)
    (tx, ty), pos = _empty_tile(ed)
    ed.handle_event(_ev(pygame.MOUSEMOTION, pos=pos, rel=(0, 0), buttons=(1, 0, 0)))
    ed.handle_event(_ev(pygame.MOUSEBUTTONDOWN, pos=pos, button=1))
    far = (pos[0] + 3 * 16 * ed.zoom, pos[1])
    ed.handle_event(_ev(pygame.MOUSEMOTION, pos=far, rel=(0, 0), buttons=(1, 0, 0)))
    ed.update(0)
    ed.handle_event(_ev(pygame.MOUSEBUTTONUP, pos=far, button=1))
    placed = [t for t in ed.tilemap.tilemap.values() if t["type"] == "moving_platform" and t["pos"][1] == ty]
    assert [t["pos"] for t in placed if abs(t["pos"][0] - tx) <= 3] == [[tx, ty]]  # a drag leaves one platform
    ed.draw()  # drawn with its rail and end ghost


def test_a_hovered_platform_gets_its_path_width_and_speed_edited_with_undo(ed, tmp_path):
    ed.select("moving_platform", 0)
    (tx, ty), pos = _empty_tile(ed)
    _click(ed, pos)
    key = f"{tx};{ty}"
    body = _screen_of_tile(ed, (tx + 2, ty))  # the platform's third tile counts as the platform
    _hover(ed, body)
    assert ed.hovered_mover() is ed.tilemap.tilemap[key]

    _key(ed, pygame.K_RIGHT, pygame.KMOD_SHIFT)
    _key(ed, pygame.K_UP, pygame.KMOD_SHIFT)
    assert (ed.tilemap.tilemap[key]["dx"], ed.tilemap.tilemap[key]["dy"]) == (5, -1)  # from the default 4,0
    _key(ed, pygame.K_PERIOD)
    assert ed.tilemap.tilemap[key]["width"] == 4
    pygame.key.set_mods(pygame.KMOD_ALT)
    try:
        ed.handle_event(_ev(pygame.MOUSEWHEEL, x=0, y=-1, precise_x=0.0, precise_y=-1.0, flipped=False))
    finally:
        pygame.key.set_mods(0)
    assert ed.tilemap.tilemap[key]["period"] == 380  # slower: one step on the default 360
    assert ed.zoom == ui.DEFAULT_ZOOM  # Option (Alt) Wheel over a platform does not zoom
    _key(ed, pygame.K_p)
    ed.draw()
    assert "4 wide" in ed.mover_text(ed.tilemap.tilemap[key])

    _key(ed, pygame.K_z, pygame.KMOD_META)
    assert ed.tilemap.tilemap[key]["width"] == 4 and "period" not in ed.tilemap.tilemap[key]
    _key(ed, pygame.K_o)
    saved = map_format.load(str(tmp_path / "3.json"))["map_data"]["tilemap"][key]
    assert (saved["dx"], saved["dy"], saved["width"]) == (5, -1, 4)

    _click(ed, body, button=3)  # a right click on its body erases the platform
    assert key not in ed.tilemap.tilemap


def test_sawblades_have_no_width_and_springs_paint_like_tiles(ed):
    ed.select("sawblade", 1)
    (tx, ty), pos = _empty_tile(ed)
    _click(ed, pos)
    _key(ed, pygame.K_PERIOD)
    assert "width" not in ed.tilemap.tilemap[f"{tx};{ty}"]
    assert ed.mover_path(ed.tilemap.tilemap[f"{tx};{ty}"]) == (0, -4)
    ed.select("spring", 0)
    _key(ed, pygame.K_g)  # free placement still lands on the grid: the game reads springs from it
    (sx, sy), spos = _empty_tile(ed)
    _click(ed, spos)
    assert ed.tilemap.tilemap[f"{sx};{sy}"]["type"] == "spring"
    ed.draw()


def test_no_enemy_can_be_placed_beside_a_flag_nor_a_flag_beside_an_enemy(ed):
    ed.tilemap.tilemap.clear()
    ed.tilemap.offgrid_tiles.clear()
    ed.changed()
    ed.select("flag", 0)
    ed.set_tile((0, 0))
    ed.select("spawners", 2)
    ed.set_tile((4, 0))
    ed.place_offgrid((4 * 16 + 3, 5))
    assert ed.spawners() == [] and "No enemy" in ed.message[0]
    ed.set_tile((5, 0))
    ed.select("spawners", 0)
    ed.set_tile((1, 0))  # the player's own spawner may stand there
    assert [variant for _pos, variant in ed.spawners()] == [2, 0]
    for group in ("flag", "checkpoint"):
        ed.select(group, 0)
        ed.set_tile((8, 0))
        assert "8;0" not in ed.tilemap.tilemap
        ed.set_tile((10, 0))
        assert ed.tilemap.tilemap["10;0"]["type"] == group
