import os

import pygame

from scripts.controller_input import AXIS_MAX, EAST, NORTH, SOUTH, WEST, ControllerInput, is_nintendo
from scripts.input_router import InputRouter

os.environ["NINJA_GAME_TESTING"] = "1"


class FakeJoystick:
    def __init__(self, iid):
        self._iid = iid

    def get_instance_id(self):
        return self._iid


class FakePad:
    def __init__(self, iid, name):
        self.name = name
        self._joy = FakeJoystick(iid)

    def as_joystick(self):
        return self._joy


def make(name="Nintendo Switch Joy-Con (L/R)", iid=7):
    pads = ControllerInput(opener=lambda index: FakePad(iid, name))
    pads.translate([pygame.event.Event(pygame.CONTROLLERDEVICEADDED, {"device_index": 0})], "MenuState")
    return pads


def down(button, iid=7):
    return pygame.event.Event(pygame.CONTROLLERBUTTONDOWN, {"instance_id": iid, "button": button})


def up(button, iid=7):
    return pygame.event.Event(pygame.CONTROLLERBUTTONUP, {"instance_id": iid, "button": button})


def axis(which, amount, iid=7):
    return pygame.event.Event(
        pygame.CONTROLLERAXISMOTION, {"instance_id": iid, "axis": which, "value": int(amount * AXIS_MAX)}
    )


def keys(events):
    return [("down" if e.type == pygame.KEYDOWN else "up", e.key) for e in events]


def test_switch_controller_connects():
    pads = make()
    assert pads.connected == 1
    assert is_nintendo("Nintendo Switch Pro Controller")
    assert not is_nintendo("Xbox Wireless Controller")


def test_game_buttons_press_the_game_keys():
    pads = make()
    back = pygame.CONTROLLER_BUTTON_BACK
    out = pads.translate([down(EAST), down(SOUTH), down(NORTH), down(back)], "GameState")
    assert keys(out) == [
        ("down", pygame.K_UP),
        ("down", pygame.K_SPACE),
        ("down", pygame.K_x),
        ("down", pygame.K_p),
    ]
    assert keys(pads.translate([up(EAST)], "GameState")) == [("up", pygame.K_UP)]


def test_sideways_joycon_layout_does_what_the_keys_do():
    # Right jumps, bottom dashes, top and left shoot, SL dashes and SR shoots
    pads = make()
    router = InputRouter()
    for button, action in (
        (EAST, "jump"),
        (SOUTH, "dash"),
        (NORTH, "shoot"),
        (WEST, "shoot"),
        (pygame.CONTROLLER_BUTTON_LEFTSHOULDER, "dash"),
        (pygame.CONTROLLER_BUTTON_RIGHTSHOULDER, "shoot"),
    ):
        assert router.process(pads.translate([down(button)], "GameState"), "GameState") == [action], button
        pads.translate([up(button)], "GameState")


def test_multiplayer_shoots_with_the_same_key_and_has_no_save():
    pads = make()
    out = pads.translate([down(NORTH), down(pygame.CONTROLLER_BUTTON_BACK)], "MultiplayerGameState")
    assert keys(out) == [("down", pygame.K_x)]
    actions = InputRouter().process(out, "MultiplayerGameState")
    assert actions == ["shoot"]


def test_shoot_trigger_is_the_same_key_in_both_modes():
    zr = pygame.CONTROLLER_AXIS_TRIGGERRIGHT
    for state in ("GameState", "MultiplayerGameState"):
        pads = make()
        assert keys(pads.translate([axis(zr, 0.9)], state)) == [("down", pygame.K_x)], state


def test_buttons_follow_rebound_keys():
    from scripts.settings import settings

    binds = settings.key_bindings["GameState"]
    saved = binds["jump"]
    binds["jump"] = [pygame.K_w]
    try:
        assert keys(make().translate([down(EAST)], "GameState")) == [("down", pygame.K_w)]
    finally:
        binds["jump"] = saved


def test_switch_menus_choose_with_a_and_go_back_with_b():
    pads = make()
    assert keys(pads.translate([down(EAST)], "LevelsState")) == [("down", pygame.K_RETURN)]
    # Back never quits the game from the title menu (that is Escape there)
    assert keys(pads.translate([down(SOUTH)], "MenuState")) == [("down", pygame.K_BACKSPACE)]
    # In text entry Backspace deletes a letter, so back is Escape
    assert keys(pads.translate([down(SOUTH, iid=7)], "JoinGameState")) == []  # still held
    pads.translate([up(SOUTH)], "JoinGameState")
    assert keys(pads.translate([down(SOUTH)], "JoinGameState")) == [("down", pygame.K_ESCAPE)]


def test_xbox_menus_choose_with_the_bottom_button():
    pads = make(name="Xbox Wireless Controller")
    assert keys(pads.translate([down(SOUTH)], "MenuState")) == [("down", pygame.K_RETURN)]


def test_plus_pauses_and_closes_the_pause():
    pads = make()
    start = pygame.CONTROLLER_BUTTON_START
    actions = InputRouter().process(pads.translate([down(start)], "GameState"), "GameState")
    assert actions == ["pause_toggle"]
    pads.translate([up(start)], "GameState")
    actions = InputRouter().process(pads.translate([down(start)], "PauseState"), "PauseState")
    assert actions == ["pause_close"]


def test_stick_runs_with_hysteresis_and_releases():
    pads = make()
    lx = pygame.CONTROLLER_AXIS_LEFTX
    assert keys(pads.translate([axis(lx, 0.3)], "GameState")) == []
    assert keys(pads.translate([axis(lx, 0.8)], "GameState")) == [("down", pygame.K_RIGHT)]
    assert keys(pads.translate([axis(lx, 0.4)], "GameState")) == []  # inside the hysteresis band
    assert keys(pads.translate([axis(lx, 0.1)], "GameState")) == [("up", pygame.K_RIGHT)]
    out = pads.translate([axis(lx, -0.9), axis(lx, 0.9)], "GameState")
    assert keys(out) == [("down", pygame.K_LEFT), ("up", pygame.K_LEFT), ("down", pygame.K_RIGHT)]


def test_stick_up_does_not_jump_but_moves_menus():
    pads = make()
    ly = pygame.CONTROLLER_AXIS_LEFTY
    assert keys(pads.translate([axis(ly, -0.9)], "GameState")) == []
    pads.translate([axis(ly, 0.0)], "GameState")
    assert keys(pads.translate([axis(ly, -0.9)], "MenuState")) == [("down", pygame.K_UP)]
    assert InputRouter().process(pads.translate([axis(ly, 0), axis(ly, 0.9)], "MenuState"), "MenuState") == [
        "menu_down"
    ]


def test_key_released_after_the_state_changed():
    pads = make()
    pads.translate([down(SOUTH)], "MenuState")  # Backspace in the menu
    # The game started while B was held: letting go releases Backspace, not jump
    assert keys(pads.translate([up(SOUTH)], "GameState")) == [("up", pygame.K_BACKSPACE)]


def test_dpad_and_stick_share_a_key_without_early_release():
    pads = make()
    lx = pygame.CONTROLLER_AXIS_LEFTX
    right = pygame.CONTROLLER_BUTTON_DPAD_RIGHT
    assert keys(pads.translate([down(right), axis(lx, 0.9)], "GameState")) == [("down", pygame.K_RIGHT)]
    assert keys(pads.translate([up(right)], "GameState")) == []
    assert keys(pads.translate([axis(lx, 0)], "GameState")) == [("up", pygame.K_RIGHT)]


def test_unplugging_releases_held_keys():
    pads = make()
    pads.translate([down(pygame.CONTROLLER_BUTTON_DPAD_LEFT)], "GameState")
    out = pads.translate([pygame.event.Event(pygame.CONTROLLERDEVICEREMOVED, {"instance_id": 7})], "GameState")
    assert keys(out) == [("up", pygame.K_LEFT)]
    assert pads.connected == 0


def test_other_events_pass_through_and_raw_joystick_events_are_dropped():
    pads = make()
    key = pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_a})
    joy = pygame.event.Event(pygame.JOYBUTTONDOWN, {"instance_id": 7, "button": 0})
    assert pads.translate([key, joy], "GameState") == [key]


def test_a_pad_that_fails_to_open_is_skipped():
    def broken(index):
        raise RuntimeError("no mapping")

    pads = ControllerInput(opener=broken)
    pads.translate([pygame.event.Event(pygame.CONTROLLERDEVICEADDED, {"device_index": 0})], "MenuState")
    assert pads.connected == 0
