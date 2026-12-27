"""Control hint panels (scripts/hints.py): keys from the bindings, size, fading."""

import json
import os
from types import SimpleNamespace

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame  # noqa: E402

from scripts import bindings, hints  # noqa: E402

BASE_W = 640


def setup_module():
    pygame.init()
    pygame.display.set_mode((1, 1))


def test_hints_name_the_bound_keys():
    assert hints.key_groups("jump") == [["UP"], ["W"]]
    assert hints.key_groups("dash") == [["SPACE"], ["mouse:3"]]
    assert hints.key_groups("shoot") == [["X"], ["mouse:1"]]
    assert hints.key_groups("left+right") == [["LEFT", "RIGHT"], ["A", "D"]]
    assert hints.key_groups("pause_toggle") == [["ESC"]]
    assert hints.key_groups("SPACE") == [["SPACE"]]  # a literal key cap


def test_every_hint_text_fits_on_screen_and_names_known_actions():
    with open("data/strings.json", encoding="utf-8") as f:
        strings = json.load(f)["en-US"]
    texts = {k: v for k, v in strings.items() if k.startswith("hint.")}
    assert texts
    for key, text in texts.items():
        for token in hints._TOKEN.findall(text):
            for action in token.split("+"):
                assert action.isupper() or action in bindings.ACTIONS, (key, action)
        panel = hints.render_hint(text)
        assert panel.get_width() <= BASE_W - 32, key
        assert panel.get_height() <= 60, key


def test_island_hop_sends_a_new_player_the_easy_way_around():
    """The flag of level 1 is in sight on the left, but the climb straight to it
    is the hardest move of the first levels. The way for a new player leads right."""
    with open("data/maps/1.json", encoding="utf-8") as f:
        tilemap = SimpleNamespace(tile_size=16, hints=json.load(f)["map_data"]["hints"])

    def hint_at(x, y):
        return hints.active_hint(tilemap, SimpleNamespace(rect=lambda: pygame.Rect(x * 16, y * 16, 8, 15)))

    for x in range(8, 14):  # all over the start island, its lower ledge included
        assert hint_at(x, 7 if x == 8 else 6) == "hint.around"
    assert hint_at(20, 9) == "hint.gunner"
    assert hint_at(32, 7) == "hint.climb"  # between the pillars, where a jump is not enough
    assert hint_at(31, 1) is None  # up on the pillar


def test_hints_fade_in_and_out_one_at_a_time():
    fader = hints.HintFader()
    assert fader.update(None) == (None, 0)
    key, alpha = fader.update("hint.run")
    assert key == "hint.run" and 0 < alpha < 255
    for _ in range(10):
        key, alpha = fader.update("hint.run")
    assert alpha == 255
    key, alpha = fader.update("hint.jump")  # the old one fades out first
    assert key == "hint.run" and alpha < 255
    for _ in range(10):
        key, alpha = fader.update("hint.jump")
    assert key == "hint.jump" and alpha > 0
