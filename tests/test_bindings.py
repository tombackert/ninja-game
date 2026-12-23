"""What keys and controller buttons do (scripts/bindings.py): changing, sharing, saving and loading it."""

import json
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame  # noqa: E402
import pytest  # noqa: E402

from scripts import bindings, web_runtime  # noqa: E402
from scripts.bindings import DEFAULT_KEYS, DEFAULT_PADS, MOUSE, MOUSE_LEFT, MOUSE_RIGHT  # noqa: E402
from scripts.input_devices import BUTTON_LABELS, display_name, family_of  # noqa: E402
from scripts.settings import Settings  # noqa: E402


@pytest.fixture
def file(tmp_path, monkeypatch):
    """A settings file of its own; Settings() reads it like a start of the game."""
    path = tmp_path / "settings.json"
    monkeypatch.setattr(Settings, "SETTINGS_FILE", str(path))
    return path


def test_a_free_key_is_just_bound():
    after = bindings.assign(DEFAULT_KEYS, "dash", 0, pygame.K_e)
    assert after["dash"] == [pygame.K_e, MOUSE_RIGHT]
    assert {a: k for a, k in after.items() if a != "dash"} == {a: k for a, k in DEFAULT_KEYS.items() if a != "dash"}
    assert DEFAULT_KEYS["dash"] == [pygame.K_SPACE, MOUSE_RIGHT]  # the table given is not changed


def test_an_empty_slot_adds_a_key():
    after = bindings.assign(DEFAULT_KEYS, "dash", 2, pygame.K_e)
    assert after["dash"] == [pygame.K_SPACE, MOUSE_RIGHT, pygame.K_e]


def test_a_key_in_use_swaps():
    assert bindings.clashes(DEFAULT_KEYS, "dash", 0, pygame.K_x) == ["shoot"]
    after = bindings.assign(DEFAULT_KEYS, "dash", 0, pygame.K_x)
    assert (after["dash"], after["shoot"]) == ([pygame.K_x, MOUSE_RIGHT], [pygame.K_SPACE, MOUSE_LEFT])


def test_a_key_in_use_put_in_an_empty_slot_is_taken_away():
    after = bindings.assign(DEFAULT_KEYS, "dash", 2, pygame.K_x)
    assert (after["dash"], after["shoot"]) == ([pygame.K_SPACE, MOUSE_RIGHT, pygame.K_x], [MOUSE_LEFT])


def test_the_two_keys_of_one_action_change_places():
    assert bindings.clashes(DEFAULT_KEYS, "jump", 0, pygame.K_w) == []
    assert bindings.assign(DEFAULT_KEYS, "jump", 0, pygame.K_w)["jump"] == [pygame.K_w, pygame.K_UP]


def test_escape_and_start_always_pause():
    for table, inp in ((DEFAULT_KEYS, pygame.K_ESCAPE), (DEFAULT_PADS["xbox"], "start")):
        assert bindings.is_reserved(inp)
        assert bindings.clear(table, "pause_toggle", 0) == table
        assert bindings.assign(table, "pause_toggle", 0, "back" if inp == "start" else pygame.K_o) == table


def test_keys_of_the_browser_are_reserved_there_only(monkeypatch):
    assert bindings.is_reserved(pygame.K_F11) and not bindings.is_reserved(pygame.K_LCTRL)
    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    assert bindings.is_reserved(pygame.K_LCTRL) and not bindings.is_reserved(pygame.K_e)


def test_mouse_buttons_swap_like_keys_and_the_wheel_is_none():
    after = bindings.assign(DEFAULT_KEYS, "jump", 2, MOUSE_LEFT)
    assert (after["jump"][2], after["shoot"]) == (MOUSE_LEFT, [pygame.K_x])
    after = bindings.assign(DEFAULT_KEYS, "dash", 1, MOUSE_LEFT)
    assert (after["dash"][1], after["shoot"][1]) == (MOUSE_LEFT, MOUSE_RIGHT)
    wheel = pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=4, pos=(0, 0))
    assert bindings.as_key(wheel) is wheel


def test_the_thumb_buttons_leave_the_page_in_a_browser(monkeypatch):
    assert not any(map(bindings.is_reserved, MOUSE.values()))
    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    assert [b for b, key in MOUSE.items() if bindings.is_reserved(key)] == [6, 7]


def test_a_duel_move_shares_the_button_of_a_campaign_move():
    table = DEFAULT_PADS["xbox"]
    assert bindings.owner(table, "l1") == "dash"
    assert bindings.owner(table, "l1", duel=True) == "block"
    # B is left for the duel's dash, so block may have L2 as well ...
    assert bindings.clashes(table, "block", 1, "l2") == []
    # ... but not the only button that jumps besides the D-pad once that is gone
    only_a = {**table, "jump": ["south"]}
    assert bindings.clashes(only_a, "block", 1, "south") == ["jump"]


@pytest.mark.parametrize("family", DEFAULT_PADS)
def test_defaults_leave_nothing_out(family):
    table = DEFAULT_PADS[family]
    for action, buttons in table.items():
        assert len(buttons) <= bindings.PAD_SLOTS
        assert all(b in BUTTON_LABELS[family] for b in buttons)
        assert action == "restart" or not bindings.missing_in_duel(table, action), action
    campaign = [b for a in bindings.CAMPAIGN for b in table.get(a, ())]
    assert len(campaign) == len(set(campaign))


@pytest.mark.parametrize("family", DEFAULT_PADS)
def test_no_swap_ever_leaves_a_button_with_two_meanings(family):
    table = DEFAULT_PADS[family]
    for action in table:
        for slot in range(len(table[action]) + 1):
            for button in bindings.PAD_BUTTONS:
                after = bindings.assign(table, action, slot, button)
                assert after["pause_toggle"][0] == "start"
                if table[action][slot : slot + 1] != ["start"]:
                    assert button in after[action], (action, slot, button)
                for group in (bindings.CAMPAIGN, bindings.DUEL_ONLY):
                    used = [b for a in group for b in after.get(a, ())]
                    assert len(used) == len(set(used)), (action, slot, button)


def test_changes_survive_a_restart(file):
    settings = Settings()
    settings.bind_keys(bindings.assign(DEFAULT_KEYS, "dash", 0, pygame.K_x))
    settings.bind_pad("switch", bindings.assign(DEFAULT_PADS["switch"], "jump", 0, "r1"))
    again = Settings()
    # X dashes and Space shoots, exactly the pair an old default had: a choice now, not replaced
    assert again.key_bindings["GameState"]["dash"] == [pygame.K_x, MOUSE_RIGHT]
    assert again.key_bindings["GameState"]["shoot"] == [pygame.K_SPACE, MOUSE_LEFT]
    assert again.pad_table("switch")["jump"] == ["r1", "dpad_up"]
    assert again.pad_table("xbox") == DEFAULT_PADS["xbox"]  # the other families keep their own


def test_the_defaults_of_a_controller_are_not_written(file):
    settings = Settings()
    settings.bind_pad("xbox", bindings.assign(DEFAULT_PADS["xbox"], "jump", 0, "r3"))
    assert json.loads(file.read_text())["pad_bindings"]["xbox"]["jump"] == ["r3", "dpad_up"]
    settings.bind_pad("xbox", DEFAULT_PADS["xbox"])
    assert json.loads(file.read_text())["pad_bindings"] == {}


def test_a_save_from_before_the_mouse_was_bindable_keeps_its_clicks(file):
    file.write_text(json.dumps({"key_bindings": {"GameState": {"dash": [pygame.K_e, pygame.K_f, pygame.K_g]}}}))
    settings = Settings()
    game = settings.key_bindings["GameState"]
    assert (game["dash"], game["shoot"]) == ([pygame.K_e, pygame.K_f, MOUSE_RIGHT], [pygame.K_x, MOUSE_LEFT])
    # Taken away since, it stays away
    settings.bind_keys(bindings.clear(game, "dash", 2))
    assert Settings().key_bindings["GameState"]["dash"] == [pygame.K_e, pygame.K_f]


def test_a_damaged_file_cannot_take_the_way_out(file):
    keys = {"pause_toggle": [], "jump": [pygame.K_ESCAPE, pygame.K_i]}
    pad = {"jump": ["start", "south", "south", "nonsense", 3], "dash": "l1", "fly": ["r1"]}
    file.write_text(json.dumps({"key_bindings": {"GameState": keys}, "pad_bindings": {"xbox": pad, "atari": {}}}))
    settings = Settings()
    game = settings.key_bindings["GameState"]
    assert (game["pause_toggle"], game["jump"]) == ([pygame.K_ESCAPE], [pygame.K_i])
    table = settings.pad_table("xbox")
    assert (table["pause_toggle"], table["jump"]) == (["start"], ["south"])
    assert table["dash"] == DEFAULT_PADS["xbox"]["dash"]
    assert set(table) == set(DEFAULT_PADS["xbox"]) and set(settings.pad_bindings) == {"xbox"}


@pytest.mark.parametrize(
    "raw, shown, family",
    [
        ("Nintendo Switch Pro Controller", "Nintendo Switch Pro Controller", "switch"),
        ("Joy-Con (R)", "Joy-Con (R)", "joycon"),
        ("Nintendo Switch Joy-Con (L/R)", "Nintendo Switch Joy-Con (L/R)", "switch"),
        ("DualSense Wireless Controller", "DualSense Wireless Controller", "playstation"),
        (
            "DualSense Wireless Controller (STANDARD GAMEPAD Vendor: 054c Product: 0ce6)",
            "DualSense Wireless Controller",
            "playstation",
        ),
        ("054c-0ce6-Wireless Controller", "Wireless Controller", "playstation"),
        ("Xbox Wireless Controller Extended Gamepad", "Xbox Wireless Controller", "xbox"),
        ("8BitDo Lite", "8BitDo Lite", "generic"),
        ("", "Controller", "generic"),
    ],
)
def test_controllers_are_recognized_by_name(raw, shown, family):
    assert (display_name(raw), family_of(raw)) == (shown, family)


def test_a_new_action_does_not_take_a_key_the_player_already_uses(file):
    settings = Settings()
    table = bindings.assign(DEFAULT_KEYS, "jump", 2, pygame.K_b)
    assert pygame.K_b in table["jump"] and table["bubble"] == []
    del table["bubble"]  # as saved before there was one
    settings.key_bindings["GameState"].pop("bubble")
    settings.bind_keys(table)
    again = Settings()
    assert pygame.K_b in again.key_bindings["GameState"]["jump"]
    assert again.key_bindings["GameState"]["bubble"] == []
    saved = {a: b for a, b in DEFAULT_PADS["xbox"].items() if a != "bubble"}
    assert bindings.read_pad_table("xbox", saved)["bubble"] == ["r3"]
    assert bindings.read_pad_table("xbox", {**saved, "jump": ["south", "r3"]})["bubble"] == []
