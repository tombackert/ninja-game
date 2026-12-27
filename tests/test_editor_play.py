"""The level in the game without leaving the editor: its picture (tools/editor/look.py),
playing it (play.py), and making it ready for the game (jobs.py)."""

import pygame
import pytest

from tools.editor import jobs
from tools.editor.document import Document, new_map
from tools.editor.look import GameLook
from tools.editor.play import Playtest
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


def test_playing_starts_at_the_chosen_tile_again_after_a_fall():
    doc = Document("gap", new_map("gap"))
    test = Playtest(doc, at=(13, 5))  # over the gap: he falls
    x0 = test.game.player.pos[0]
    for _ in range(600):
        test.update()
        if len(test.trail.ways) > 1:
            break
    assert len(test.trail.deaths) == 1 and test.game.player.pos[0] == x0
    test.restart(at=(5, 5))
    assert int(test.game.player.pos[0] // 16) == 5
    assert "1 life lost" in test.stop().text()


def test_a_level_is_made_ready(tmp_path, monkeypatch, capsys):
    from tools import campaign, thumbnails

    monkeypatch.setattr(route, "PLANS_DIR", str(tmp_path))
    monkeypatch.setattr(thumbnails, "render_level", lambda *a: capsys.readouterr() and None)
    monkeypatch.setattr(thumbnails.tr, "Studio", lambda: None)
    monkeypatch.setattr(campaign, "write_docs", lambda data: False)
    assert jobs.ready("41") == 0  # without a plan it plans first
    assert (tmp_path / "41.json").exists()
    out = capsys.readouterr().out
    assert "= Ready" in out and "@ 4 4" in out
