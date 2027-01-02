"""The level in the game without leaving the editor: its picture (tools/editor/look.py),
playing it (play.py), and making it ready for the game (jobs.py)."""

import pygame
import pytest

from tools.editor import jobs
from tools.editor.document import Document, new_map
from tools.editor.look import GameLook
from tools.editor.play import Playtest, free_place
from tools.worlds import route


@pytest.fixture(autouse=True)
def window():
    pygame.init()
    pygame.display.set_mode((800, 600))


@pytest.mark.parametrize("level", [41, 24, 42])
def test_the_picture_follows_a_change(level):
    doc = Document(level)
    look = GameLook(doc)
    surf = pygame.Surface((640, 360))
    x, y = doc.start
    cam = (x * 16 - 160, y * 16 - 120)
    for zoom in (2, 0.5):
        assert look.draw(surf, cam, zoom) and not look.error
    before = pygame.image.tobytes(surf, "RGB")
    with doc.step("A wall"):
        for dy in range(2, 8):
            doc.put((x + 3, y - dy), {"type": "stone", "variant": 0})
    for _ in range(30):
        look.draw(surf, cam, 0.5)
    assert pygame.image.tobytes(surf, "RGB") != before
    assert look.pending == set()


@pytest.mark.parametrize("level", [3, 31])
def test_the_sky_stays_the_same_where_the_picture_is_put_together_from_pieces(level):
    """Farther out than 75 % the mountains and islands behind the level were gone, and the sun an egg."""
    look = GameLook(Document(level))
    x, y = look.doc.start
    small = []
    for zoom in (0.75, 0.74):
        surf = pygame.Surface((700, 700))
        for _ in range(40):
            look.draw(surf, (x * 16 - 350 / zoom, y * 16 - 350 / zoom), zoom)
        small.append(pygame.image.tobytes(pygame.transform.smoothscale(surf, (35, 35)), "RGB"))
    assert sum(abs(a - b) for a, b in zip(*small, strict=True)) / len(small[0]) < 12


def test_what_a_picture_shows_of_the_ground_is_kept_for_the_next(monkeypatch):
    """Zoomed out more pieces of it are in sight than were kept: all were built for every picture."""
    look = GameLook(Document(41))
    look.sync()
    tilemap = look.game.tilemap
    surf = pygame.Surface((1800, 1100))
    x, y = look.doc.start
    built = []
    build = tilemap._build_render_chunk
    monkeypatch.setattr(tilemap, "_build_render_chunk", lambda *a: built.append(a[:2]) or build(*a))
    tilemap.render(surf, (x * 16 - 300, y * 16 - 600))
    assert len(built) > 100
    built.clear()
    tilemap.render(surf, (x * 16 - 290, y * 16 - 600))
    assert len(built) < 5


WINDOWS = [(1280, 720), (1760, 910), (2560, 1080), (1000, 1000)]


@pytest.mark.parametrize("window", WINDOWS)
@pytest.mark.parametrize("zoom", [3, 1, 0.75, 0.5, 0.0625])
def test_the_picture_does_not_depend_on_the_shape_of_the_window(window, zoom):
    """In one wider than 16:9 the game showed more at the sides, as on a phone. Zoomed out the editor
    stopped there, nearer the picture was squeezed: a tile was not where the mouse painted it."""
    pygame.display.set_mode(window)
    look = GameLook(Document(41))
    surf = pygame.Surface((700, 500))
    x, y = look.doc.start
    for _ in range(3):
        assert look.draw(surf, (x * 16 - 350 / zoom, y * 16 - 250 / zoom), zoom), look.error
        game = look.game
        assert (game.view_w, game.view_h) == (game.BASE_W, game.BASE_H)
    if zoom < 0.75:
        assert any(img is not None and img.get_size() == (256, 256) for img in look.pieces.values())


@pytest.mark.parametrize("window", WINDOWS)
@pytest.mark.parametrize("camera", ["classic", "close", "closer"])
def test_a_playtest_is_not_stretched_in_any_window(window, camera, monkeypatch):
    from scripts.settings import settings

    monkeypatch.setattr(settings, "_camera_zoom", camera)
    surf = pygame.display.set_mode(window)
    test = Playtest(Document(41))
    test.update()
    area = test.draw(surf)
    game = test.game
    assert (area.w / game.view_w) / (area.h / game.view_h) == pytest.approx(1, abs=0.01)


def test_only_what_the_game_shows_makes_it_take_the_level_again():
    look = GameLook(Document(41))
    doc = look.doc
    look.sync()
    loads = look.game.loads
    with doc.step("A note"):
        doc.set("notes", [{"at": [1, 1, 2, 2], "text": "rest"}])
    assert look.sync() and look.version == doc.version and look.game.loads == loads
    with doc.step("A coin"):
        doc.put(doc.start[:1] + (doc.start[1] - 3,), {"type": "coin", "variant": 0})
    assert look.sync() and look.game.loads == loads + 1


def test_an_object_between_the_tiles_is_drawn_again_where_it_is_and_nowhere_else():
    look = GameLook(Document(41))
    doc = look.doc
    surf = pygame.Surface((700, 500))
    x, y = doc.start
    cam = (x * 16 - 700, y * 16 - 500)
    for _ in range(60):
        look.draw(surf, cam, 0.5)
    place = pygame.Rect((x * 16 + 5 - cam[0]) // 2 + 2, (y * 16 - 60 - cam[1]) // 2 + 2, 4, 4)
    sky, kept = pygame.transform.average_color(surf, place), dict(look.pieces)
    with doc.step("A coin"):
        doc.set("offgrid", [*doc.offgrid, {"type": "coin", "variant": 0, "pos": [x * 16 + 5, y * 16 - 60]}])
    assert len(look.pieces) >= len(kept) - 4
    for _ in range(10):
        look.draw(surf, cam, 0.5)
    assert pygame.transform.average_color(surf, place) != sky
    doc.undo()
    for _ in range(10):
        look.draw(surf, cam, 0.5)
    assert pygame.transform.average_color(surf, place) == sky


@pytest.mark.parametrize("part", ["idle", "render"])
def test_a_game_that_breaks_on_a_level_leaves_the_editor_its_tiles(part, monkeypatch, capsys):
    look = GameLook(Document(41))
    look.sync()
    look.running = True

    def broken(*_args, **_kwargs):
        raise RuntimeError("half a boss")

    monkeypatch.setattr(look.game if part == "idle" else look.renderer, part, broken)
    look.update()
    assert not look.draw(pygame.Surface((300, 200)), (0, 0), 2)
    assert "half a boss" in look.error and "Traceback" in capsys.readouterr().err
    monkeypatch.undo()
    assert not look.draw(pygame.Surface((300, 200)), (0, 0), 2)  # not again and again
    with look.doc.step("A tile"):
        look.doc.put((0, 0), {"type": "stone", "variant": 0})
    assert look.draw(pygame.Surface((300, 200)), (0, 0), 2) and not look.error


def test_the_background_is_never_stretched():
    look = GameLook(Document(41))
    look.sync()
    game = look.game
    round_sun = pygame.Surface((640, 480))
    pygame.draw.circle(round_sun, (255, 255, 0), (320, 100), 50)
    game.assets["background"] = round_sun
    for size in ((640, 360), (1280, 720), (640, 400), (400, 400), (900, 800)):
        game.BASE_W, game.BASE_H = size if size[0] < 1000 else (640, 360)
        shown = look.renderer._background(game, size)
        sun = pygame.mask.from_threshold(shown, (255, 255, 0), (60, 60, 60)).get_bounding_rects()[0]
        assert abs(sun.w - sun.h) <= 3 and abs(sun.centerx - size[0] / 2) <= 2, size


def test_a_playtest_leaves_the_level_and_the_player_as_they_are(monkeypatch):
    from scripts.collectableManager import CollectableManager
    from scripts.settings import settings

    def written(*_args, **_kwargs):
        raise AssertionError("a playtest wrote into the player's own data")

    monkeypatch.setattr(CollectableManager, "save_collectables", written)
    monkeypatch.setattr(settings, "save_settings", written)
    doc = Document(41)
    text = doc.text()
    test = Playtest(doc, plan=route.load_plan(41))
    while not test.over:
        test.update()
    assert test.trail.finished and not test.trail.deaths and "Reached the flag" in test.trail.text()
    assert doc.text() == text


def test_the_planned_run_goes_through_the_hall_of_a_boss_who_is_beaten_already():
    """Awake he shut his gates on it, and it stood in front of them until it was over."""
    test = Playtest(Document(42), plan=route.load_plan(42))
    for _again in range(2):
        for _ in range(100):
            test.update()
        test.restart()  # he does not come back with it
    while not test.over:
        test.update()
    assert test.trail.finished and not test.trail.deaths


def test_playing_starts_at_the_chosen_tile_again_after_a_fall():
    doc = Document("gap", new_map("gap"))
    test = Playtest(doc, at=(11, 5))
    x0 = test.game.player.pos[0]
    for _ in range(600):
        test.game.movement = [False, True]  # into the gap
        test.update()
        if len(test.trail.ways) > 1:
            break
    assert len(test.trail.deaths) == 1 and test.game.player.pos[0] == x0
    test.restart(at=(5, 5))
    assert int(test.game.player.pos[0] // 16) == 5
    assert "1 life lost" in test.stop().text()


def test_again_brings_back_the_start_the_coins_and_the_enemies():
    """The first run had taken them out of the level the second one got: no enemy was left, and the
    ninja went on from where he was, also from the middle of a fall."""
    test = Playtest(Document(3))
    g = test.game

    def there():
        coins = [t for t in g.tilemap.tilemap.values() if t["type"] == "coin"]
        return list(g.player.pos), len(g.enemies), len(coins) + len(g.cm.coin_list), len(g.item_blocks.blocks)

    before = there()
    assert before[1] and before[2]
    for _ in range(120):
        g.movement = [False, True]
        test.update()
    test.restart()
    assert there() == before and g.player is g.players[0]


def test_nobody_is_dropped_where_there_is_nothing_under_him():
    doc = Document("gap", new_map("gap"))
    ground = {cell for cell, _tile in doc.objects("grass", "stone")}
    assert free_place(doc, (5, 5)) == (5, 5)  # he falls on to the ground
    x = max(cx for cx, _cy in ground) + 6
    spot = free_place(doc, (x, 5))  # beyond the last island: on its nearest ground
    assert (spot[0], spot[1] + 1) in ground and spot not in ground
    test = Playtest(doc, at=(x, 5))
    for _ in range(240):
        test.update()
    assert not test.trail.deaths and test.game.player.collisions["down"]


class _MacSurface(pygame.Surface):
    """A plain surface has the format of the window, and on a Mac that has an alpha channel."""

    def __init__(self, size, flags=0, *form, **named):
        if not (flags or form or named):
            form = (32, (0xFF0000, 0xFF00, 0xFF, 0xFF000000))
        super().__init__(size, flags, *form, **named)


@pytest.mark.parametrize("level", [3, 9])
def test_a_playtest_shows_the_same_picture_on_a_mac(level, monkeypatch):
    """A level with its own light was black there, or the last picture of another level, and at a
    game over the flash stayed over everything."""
    from scripts import renderer

    test = Playtest(Document(level))
    test.update()

    def picture(kind):
        with monkeypatch.context() as m:
            m.setattr(pygame, "Surface", kind)
            m.setattr(renderer, "_FRAMES", renderer.SizeCache())
            test.state._renderer = renderer.Renderer(show_perf=False)
            surf = plain((640, 360))
            surf.fill((255, 0, 255))
            test.draw(surf)
        return pygame.image.tobytes(pygame.transform.smoothscale(surf, (64, 36)), "RGB")

    plain = pygame.Surface
    for over in (False, True):
        if over:
            test.game.player.lives, test.game.dead = 0, 1
            for _ in range(12):
                test.update()
            assert test.game.outro is not None and test.game.outro.gray() > 0
        ours, theirs = picture(plain), picture(_MacSurface)
        apart = sum(abs(a - b) for a, b in zip(ours, theirs, strict=True)) / len(ours)
        assert max(ours) > 100 and apart < 1  # (a drop or a leaf may have moved on)


def test_a_window_of_another_shape_shows_more_of_the_level_and_no_black_border():
    test = Playtest(Document(41))
    test.game.movement = [False, True]
    test.update()
    own = None
    for size, border in (((1280, 720), False), ((1440, 900), False), ((1100, 620), False), ((800, 800), True)):
        surf = pygame.Surface(size)
        surf.fill((255, 0, 255))
        area = test.draw(surf)
        own = own or (test.game.view_w, test.game.view_h)
        assert (area.size != size) == border and area.center == (size[0] // 2, size[1] // 2)
        w, h = test.game.view_w, test.game.view_h  # as near as the player has the camera, nothing stretched
        assert w >= own[0] and h >= own[1] and min(w / own[0], h / own[1]) == 1
        assert abs(area.w / w - area.h / h) < 0.02 * area.w / w
        assert surf.get_at((3, 3))[:3] != (255, 0, 255)


def test_a_preview_picture_shows_no_words_of_before(tmp_path, monkeypatch):
    """Every +1 since the start of the run hung in it."""
    from scripts.settings import settings
    from tools import thumbnails

    monkeypatch.setattr(settings, "_ghost_enabled", settings._ghost_enabled)
    monkeypatch.setattr(settings, "flush", lambda: None)
    monkeypatch.setattr(thumbnails, "OUT_DIR", str(tmp_path))
    monkeypatch.setattr(thumbnails.os.path, "relpath", lambda path, *_: path)
    studio = thumbnails.tr.Studio()
    shown = []
    render = studio.renderer.render
    monkeypatch.setattr(studio.renderer, "render", lambda g, s: shown.append(len(g.popups.items)) or render(g, s))
    thumbnails.render_level(studio, 41)
    assert (tmp_path / "41.png").exists() and shown and not any(shown)


def test_a_level_is_made_ready(tmp_path, monkeypatch, capsys):
    from tools import campaign, gen_gold_ghosts, gold_runs, thumbnails

    monkeypatch.setattr(route, "PLANS_DIR", str(tmp_path))
    monkeypatch.setattr(gold_runs, "RUNS_PATH", tmp_path / "gold_runs.json")
    monkeypatch.setattr(gen_gold_ghosts, "OUTPUT_PATH", tmp_path / "gold_ghosts.json")
    monkeypatch.setattr(thumbnails, "render_level", lambda *a: capsys.readouterr() and None)
    monkeypatch.setattr(thumbnails.tr, "Studio", lambda: None)
    monkeypatch.setattr(campaign, "write_docs", lambda data: False)
    assert jobs.ready("41") == 0  # without a plan it plans first
    assert (tmp_path / "41.json").exists()
    out = capsys.readouterr().out
    assert "= Ready" in out and "@ 5 5" in out
    # Its companion got a run to gold, and the game the track of it
    assert gold_runs.problems(41, gold_runs.load_runs()["41"]) == []
    assert '"41"' in (tmp_path / "gold_ghosts.json").read_text()
