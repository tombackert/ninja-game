"""One table of keys (settings.key_bindings): what a key does is what the replay records."""

import json
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame  # noqa: E402

from scripts import settings as settings_module  # noqa: E402
from scripts.bindings import MOUSE_LEFT, MOUSE_RIGHT  # noqa: E402
from scripts.input_router import InputRouter  # noqa: E402
from scripts.keyboardManager import KeyboardManager, controls  # noqa: E402

# The keys and mouse buttons the game has always reacted to in single player
EXPECTED = {
    "jump": [pygame.K_UP, pygame.K_w],
    "dash": [pygame.K_SPACE, MOUSE_RIGHT],
    "roll": [pygame.K_DOWN, pygame.K_s],
    "shoot": [pygame.K_x, MOUSE_LEFT],
}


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


def test_each_key_does_its_move_and_is_recorded_as_it():
    pygame.init()

    class G:
        movement = [False, False]
        player = _Player()

    km = KeyboardManager(G)
    router = InputRouter()
    for action, keys in EXPECTED.items():
        assert controls()[action] == keys, action
        for key in keys:
            event = pygame.event.Event(pygame.KEYDOWN, key=key)
            G.player.calls.clear()
            km.process_events([event])
            assert G.player.calls == [action], (action, pygame.key.name(key))
            assert router.process([event], "GameState") == [action], (action, pygame.key.name(key))
            assert router.process([event], "MultiplayerGameState") == [action], (action, pygame.key.name(key))


def test_moving_keys_are_held_and_recorded():
    class G:
        movement = [False, False]
        player = _Player()

    km = KeyboardManager(G)
    router = InputRouter()
    for key in controls()["left"]:
        km.process_events([pygame.event.Event(pygame.KEYDOWN, key=key)])
        assert G.movement == [True, False]
        assert router.process([pygame.event.Event(pygame.KEYDOWN, key=key)], "GameState") == ["left"]
        km.process_events([pygame.event.Event(pygame.KEYUP, key=key)])
        assert G.movement == [False, False]


def _load(tmp_path, monkeypatch, game_binds):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"key_bindings": {"GameState": game_binds}}))
    monkeypatch.setattr(settings_module.Settings, "SETTINGS_FILE", str(path))
    return settings_module.Settings()


def test_old_default_bindings_are_replaced_on_load(tmp_path, monkeypatch):
    old = {"jump": [pygame.K_UP, pygame.K_w, pygame.K_SPACE], "dash": [pygame.K_x], "shoot": [pygame.K_c]}
    s = _load(tmp_path, monkeypatch, old)
    for action, keys in EXPECTED.items():
        assert s.key_bindings["GameState"][action] == keys, action


def test_a_players_own_binding_is_kept(tmp_path, monkeypatch):
    s = _load(tmp_path, monkeypatch, {"dash": [pygame.K_LSHIFT], "jump": [pygame.K_z]})
    assert s.key_bindings["GameState"]["dash"] == [pygame.K_LSHIFT, MOUSE_RIGHT]
    assert s.key_bindings["GameState"]["jump"] == [pygame.K_z]


def test_migration_keeps_the_actions_a_player_changed(tmp_path, monkeypatch):
    # Old dash and shoot defaults next to a jump the player chose: only the old defaults move
    s = _load(tmp_path, monkeypatch, {"jump": [pygame.K_z], "dash": [pygame.K_x], "shoot": [pygame.K_c]})
    binds = s.key_bindings["GameState"]
    assert binds["jump"] == [pygame.K_z]
    assert binds["dash"] == [pygame.K_SPACE, MOUSE_RIGHT]
    assert binds["shoot"] == [pygame.K_x, MOUSE_LEFT]


def test_default_key_bindings_match_between_desktop_and_web(tmp_path, monkeypatch):
    from scripts import web_runtime

    monkeypatch.setattr(web_runtime, "is_web", lambda: False)
    monkeypatch.setattr(settings_module.Settings, "SETTINGS_FILE", str(tmp_path / "desk.json"))
    desktop_bindings = settings_module.Settings().key_bindings

    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    monkeypatch.setattr(settings_module.Settings, "SETTINGS_FILE", str(tmp_path / "web.json"))
    web_bindings = settings_module.Settings().key_bindings

    assert web_bindings == desktop_bindings


def test_duel_setup_routes_all_arrow_keys():
    from scripts.duel.duel_state import DuelSetupState

    pygame.init()
    router = InputRouter()
    assert router.actions_for(pygame.K_UP, "DuelSetupState") == ["menu_up"]
    assert router.actions_for(pygame.K_DOWN, "DuelSetupState") == ["menu_down"]
    assert router.actions_for(pygame.K_LEFT, "DuelSetupState") == ["options_left"]
    assert router.actions_for(pygame.K_RIGHT, "DuelSetupState") == ["options_right"]

    setup = DuelSetupState()
    start_row = setup.row
    start_diff = setup.diff_idx
    # Down moves row; Right cycles the selected row once (not twice)
    down_ev = [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_DOWN)]
    setup.handle_actions(router.process(down_ev, "DuelSetupState"))
    setup.handle(down_ev)
    assert setup.row == (start_row + 1) % 4

    setup.row = 0
    right_ev = [pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RIGHT)]
    setup.handle_actions(router.process(right_ev, "DuelSetupState"))
    setup.handle(right_ev)
    assert setup.diff_idx == (start_diff + 1) % 5
