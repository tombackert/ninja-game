"""Control hint panels (scripts/hints.py): keys from the bindings, size, fading."""

import json
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame  # noqa: E402

from scripts import hints  # noqa: E402
from scripts.keyboardManager import CONTROLS, KeyboardManager  # noqa: E402
from scripts.settings import settings  # noqa: E402

BASE_W = 640


def setup_module():
    pygame.init()
    pygame.display.set_mode((1, 1))


def test_hints_name_the_keys_single_player_reads():
    assert hints.key_groups("jump") == [["UP"], ["W"]]
    assert hints.key_groups("dash") == [["SPACE"]]
    assert hints.key_groups("shoot") == [["X"]]
    assert hints.key_groups("left+right") == [["LEFT", "RIGHT"], ["A", "D"]]
    assert hints.key_groups("pause_toggle") == [["ESC"]]  # from the bindings: Esc goes through the router
    assert hints.key_groups("SPACE") == [["SPACE"]]  # a literal key cap


class _Player:
    def __init__(self):
        self.calls = []
        self.jump_kind = "jump"

    def jump(self):
        self.calls.append("jump")
        return False

    def dash(self):
        self.calls.append("dash")

    def shoot(self):
        self.calls.append("shoot")

    def roll(self):
        self.calls.append("roll")


def test_the_keys_in_the_hints_do_what_they_say():
    class G:
        movement = [False, False]
        player = _Player()

    km = KeyboardManager(G)
    for action in ("jump", "dash", "shoot", "roll"):
        for key in CONTROLS[action]:
            G.player.calls.clear()
            km.process_events([pygame.event.Event(pygame.KEYDOWN, key=key)])
            assert G.player.calls == [action], (action, pygame.key.name(key))


def test_every_hint_text_fits_on_screen_and_names_known_actions():
    with open("data/strings.json", encoding="utf-8") as f:
        strings = json.load(f)["en-US"]
    texts = {k: v for k, v in strings.items() if k.startswith("hint.")}
    assert texts
    for key, text in texts.items():
        for token in hints._TOKEN.findall(text):
            for action in token.split("+"):
                assert (
                    action.isupper()
                    or action in CONTROLS
                    or any(action in settings.key_bindings.get(state, {}) for state in hints.BINDING_STATES)
                ), (key, action)
        panel = hints.render_hint(text)
        assert panel.get_width() <= BASE_W - 32, key
        assert panel.get_height() <= 60, key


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
