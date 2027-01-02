"""Camera styles: "classic" always re-centers, "calm" holds still more often."""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pytest  # noqa: E402

from game import Game  # noqa: E402
from scripts.constants import (  # noqa: E402
    CALM_CAMERA_BAND_Y,
    CALM_CAMERA_DEADZONE_X,
    JUMP_VELOCITY,
    MAX_FALL_SPEED,
)
from scripts.settings import CAMERA_STYLES, Settings, settings  # noqa: E402


def _game(monkeypatch, style):
    # Set the private field: the setter would write the real settings file
    monkeypatch.setattr(settings, "_camera_style", style)
    g = Game()
    g.load_level(0)
    return g


def _center(g):
    r = g.player.rect()
    return r.centerx - g.view_w / 2, r.centery - g.view_h / 2


def test_classic_eases_a_thirtieth_per_frame(monkeypatch):
    g = _game(monkeypatch, "classic")
    cx, cy = _center(g)
    g.scroll = [cx - 30.0, cy + 60.0]
    g.update_camera()
    assert g.scroll == [cx - 29.0, cy + 58.0]


def test_calm_holds_still_while_player_is_in_the_box(monkeypatch):
    g = _game(monkeypatch, "calm")
    g.player.collisions["down"] = True
    cx, cy = _center(g)
    g.scroll = [cx + CALM_CAMERA_DEADZONE_X - 1, cy]
    for _ in range(100):
        g.update_camera()
    assert g.scroll == [cx + CALM_CAMERA_DEADZONE_X - 1, cy]


def test_calm_follows_to_the_box_edge_and_stops_exactly(monkeypatch):
    g = _game(monkeypatch, "calm")
    g.player.collisions["down"] = True
    cx, cy = _center(g)
    g.scroll = [cx - 100.0, cy - 20.0]
    for _ in range(300):
        g.update_camera()
    assert g.scroll == [cx - CALM_CAMERA_DEADZONE_X, cy]


def test_calm_ignores_small_jumps_but_follows_long_falls(monkeypatch):
    g = _game(monkeypatch, "calm")
    cx, cy = _center(g)
    g.player.collisions["down"] = False
    g.scroll = [cx, cy - CALM_CAMERA_BAND_Y + 1]  # player within the band
    g.update_camera()
    assert g.scroll[1] == cy - CALM_CAMERA_BAND_Y + 1
    g.scroll = [cx, cy - CALM_CAMERA_BAND_Y - 20]  # player far below center
    g.update_camera()
    assert g.scroll[1] > cy - CALM_CAMERA_BAND_Y - 20


@pytest.mark.parametrize("style", CAMERA_STYLES)
def test_a_jump_does_not_pull_the_camera_along(style, monkeypatch):
    g = _game(monkeypatch, style)
    g.player.velocity[1] = abs(JUMP_VELOCITY)  # as it comes down from a jump
    g.update_camera()
    assert g.camera_pace == 0


def test_the_camera_stops_with_a_dead_player(monkeypatch):
    g = _game(monkeypatch, "classic")
    g.player.velocity[1] = MAX_FALL_SPEED
    for _ in range(60):
        g.update_camera()
    assert g.camera_pace > MAX_FALL_SPEED - 0.1
    g.dead = 1  # the speed stays as it was, the player does not move any more
    for _ in range(200):
        g.update_camera()
    assert abs(g.scroll[1] - _center(g)[1]) < 1


def test_camera_style_is_saved_and_validated(tmp_path, monkeypatch):
    monkeypatch.setattr(Settings, "SETTINGS_FILE", str(tmp_path / "settings.json"))
    s = Settings()
    assert s.camera_style == "classic"
    s.camera_style = "calm"
    s.camera_style = "wobbly"  # unknown styles are ignored
    assert Settings().camera_style == "calm"
