import os

import pygame
import pytest

from scripts.controller_input import (
    AXIS_MAX,
    EAST,
    NORTH,
    SOUTH,
    WEST,
    ControllerInput,
    _decode_hid_hat,
    is_joycon_r,
    is_nintendo,
    is_playstation,
)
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
    """(the button left of start begins the level again, the save point has none)"""
    pads = make()
    back = pygame.CONTROLLER_BUTTON_BACK
    out = pads.translate([down(EAST), down(SOUTH), down(NORTH), down(back)], "GameState")
    assert keys(out) == [
        ("down", pygame.K_UP),
        ("down", pygame.K_SPACE),
        ("down", pygame.K_x),
        ("down", pygame.K_r),
    ]
    assert keys(pads.translate([up(EAST)], "GameState")) == [("up", pygame.K_UP)]


@pytest.mark.parametrize("name", ["Nintendo Switch Pro Controller", "Xbox Wireless Controller", "DualSense"])
def test_the_restart_button_starts_over_wherever_a_run_can(name):
    router = InputRouter()
    for state, action in (
        ("GameState", "restart"),
        ("PauseState", "pause_restart"),
        ("LevelCompleteState", "retry"),
        ("GameOverState", "retry"),
    ):
        pads = make(name)
        events = pads.translate([down(pygame.CONTROLLER_BUTTON_BACK)], state)
        if state == "GameState":  # (keyboardManager reads its key)
            assert keys(events) == [("down", pygame.K_r)]
        else:
            assert router.process(events, state) == [action], state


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


def _web_snap(
    *,
    index=0,
    pad_id="DualSense Wireless Controller (STANDARD GAMEPAD Vendor: 054c Product: 0ce6)",
    mapping="standard",
    pressed=(),
    values=None,
    axes=(0.0, 0.0, 0.0, 0.0),
):
    n_btns = max(18, (max(pressed) + 1) if pressed else 0, len(values or ()))
    vals = list(values) if values is not None else [0.0] * n_btns
    if len(vals) < n_btns:
        vals.extend([0.0] * (n_btns - len(vals)))
    mask = 0
    for b in pressed:
        if b < 30:
            mask |= 1 << b
        if vals[b] == 0.0:
            vals[b] = 1.0
    return {"i": index, "id": pad_id, "m": mapping, "p": mask, "v": vals, "a": list(axes)}


def test_ps5_dualsense_desktop_menus_game_and_duel():
    for name in (
        "DualSense Wireless Controller",
        "DualSense Edge Wireless Controller",
        "PS5 Controller",
        "054c-0ce6-DualSense Wireless Controller",
    ):
        assert is_playstation(name)
        assert not is_nintendo(name)

    pads = make(name="DualSense Wireless Controller", iid=9)
    # Menus: Cross (SOUTH) confirms, Circle (EAST) goes back
    assert keys(pads.translate([down(SOUTH, iid=9)], "MenuState")) == [("down", pygame.K_RETURN)]
    pads.translate([up(SOUTH, iid=9)], "MenuState")
    assert keys(pads.translate([down(EAST, iid=9)], "LevelsState")) == [("down", pygame.K_BACKSPACE)]
    pads.translate([up(EAST, iid=9)], "LevelsState")

    # Campaign gameplay: Cross jumps, Circle/R1 dash, Square/R2 shoot, Touchpad/Create save
    out = pads.translate(
        [
            down(SOUTH, iid=9),
            down(EAST, iid=9),
            down(WEST, iid=9),
            down(20, iid=9),  # SDL_CONTROLLER_BUTTON_TOUCHPAD
            down(pygame.CONTROLLER_BUTTON_START, iid=9),
        ],
        "GameState",
    )
    assert keys(out) == [
        ("down", pygame.K_UP),
        ("down", pygame.K_SPACE),
        ("down", pygame.K_x),
        ("down", pygame.K_p),
        ("down", pygame.K_ESCAPE),
    ]
    pads.translate([up(b, iid=9) for b in (SOUTH, EAST, WEST, 20, pygame.CONTROLLER_BUTTON_START)], "GameState")

    # Shooter-style shoulder/trigger layout on PS5: R1 dashes, R2 shoots
    assert keys(pads.translate([down(pygame.CONTROLLER_BUTTON_RIGHTSHOULDER, iid=9)], "GameState")) == [
        ("down", pygame.K_SPACE)
    ]
    pads.translate([up(pygame.CONTROLLER_BUTTON_RIGHTSHOULDER, iid=9)], "GameState")
    assert keys(pads.translate([axis(pygame.CONTROLLER_AXIS_TRIGGERRIGHT, 0.9, iid=9)], "GameState")) == [
        ("down", pygame.K_x)
    ]
    pads.translate([axis(pygame.CONTROLLER_AXIS_TRIGGERRIGHT, 0.0, iid=9)], "GameState")

    # Shadow Duel: Cross=jump, Circle/R1=dash, Square=katana, Triangle/R2=shuriken, L1=block
    duel_out = pads.translate(
        [
            down(SOUTH, iid=9),
            down(pygame.CONTROLLER_BUTTON_RIGHTSHOULDER, iid=9),
            down(WEST, iid=9),
            down(NORTH, iid=9),
            down(pygame.CONTROLLER_BUTTON_LEFTSHOULDER, iid=9),
            down(pygame.CONTROLLER_BUTTON_BACK, iid=9),
            axis(pygame.CONTROLLER_AXIS_LEFTY, -0.9, iid=9),  # stick up must NOT jump in Duel
        ],
        "DuelGameState",
    )
    assert keys(duel_out) == [
        ("down", pygame.K_UP),
        ("down", pygame.K_SPACE),
        ("down", pygame.K_x),
        ("down", pygame.K_c),
        ("down", pygame.K_LSHIFT),
        ("down", pygame.K_r),
    ]


def test_web_gamepad_ps5_standard_mapping_buttons_triggers_sticks_and_disconnect():
    state_snaps = [_web_snap(pressed=(0,), axes=(0.85, 0.0, 0.0, 0.0))]
    pads = ControllerInput(web_poller=lambda: list(state_snaps))

    # Menu: Cross confirms, Stick Right moves right
    out = pads.translate([], "MenuState")
    assert pads.connected == 1
    assert keys(out) == [("down", pygame.K_RETURN), ("down", pygame.K_RIGHT)]

    # Release Cross, switch to GameState, press Circle (dash), Square (shoot), Touchpad (checkpoint), D-pad Up (jump)
    state_snaps[:] = [_web_snap(pressed=(1, 2, 12, 17), axes=(0.0, 0.0, 0.0, 0.0))]
    out = pads.translate([], "GameState")
    assert ("up", pygame.K_RETURN) in keys(out)
    assert ("up", pygame.K_RIGHT) in keys(out)
    assert ("down", pygame.K_SPACE) in keys(out)
    assert ("down", pygame.K_x) in keys(out)
    assert ("down", pygame.K_UP) in keys(out)
    assert ("down", pygame.K_p) in keys(out)

    # Neutral frame releases all buttons cleanly
    state_snaps[:] = [_web_snap()]
    pads.translate([], "GameState")

    # PS5 shooter-style shoulder/trigger in browser: R1 (button 5) dashes, R2 (button 7) shoots
    state_snaps[:] = [_web_snap(pressed=(5,))]
    assert keys(pads.translate([], "GameState")) == [("down", pygame.K_SPACE)]
    state_snaps[:] = [_web_snap()]
    assert keys(pads.translate([], "GameState")) == [("up", pygame.K_SPACE)]

    # Analog L2/R2 trigger hysteresis (buttons 6 & 7 values 0..1)
    vals = [0.0] * 18
    vals[6] = 0.25  # below TRIGGER_PRESS (0.5) -> no press
    state_snaps[:] = [_web_snap(values=vals)]
    assert keys(pads.translate([], "GameState")) == []

    vals[7] = 0.8  # above TRIGGER_PRESS -> shoot
    state_snaps[:] = [_web_snap(values=vals)]
    assert keys(pads.translate([], "GameState")) == [("down", pygame.K_x)]

    vals[7] = 0.42  # inside hysteresis band (> 0.35 RELEASE) -> stays held
    state_snaps[:] = [_web_snap(values=vals)]
    assert keys(pads.translate([], "GameState")) == []

    # Unplug / disconnect in browser releases all held keys cleanly
    state_snaps[:] = []
    out = pads.translate([], "GameState")
    assert keys(out) == [("up", pygame.K_x)]
    assert pads.connected == 0


def test_web_gamepad_switch_and_firefox_raw_dualsense():
    # 1. Switch Pro Controller over browser standard mapping keeps Nintendo layout
    sw_snaps = [
        _web_snap(
            pad_id="Pro Controller (STANDARD GAMEPAD Vendor: 057e Product: 2009)",
            mapping="standard",
            pressed=(1,),  # East (A on Switch)
        )
    ]
    sw_pads = ControllerInput(web_poller=lambda: list(sw_snaps))
    assert keys(sw_pads.translate([], "MenuState")) == [("down", pygame.K_RETURN)]
    sw_snaps[:] = [_web_snap(pad_id=sw_snaps[0]["id"], mapping="standard", pressed=())]
    sw_pads.translate([], "MenuState")
    sw_snaps[:] = [_web_snap(pad_id=sw_snaps[0]["id"], mapping="standard", pressed=(1,))]
    assert keys(sw_pads.translate([], "GameState")) == [("down", pygame.K_UP)]

    # 2. Firefox raw HID DualSense (mapping == "", Square=0, Cross=1, Circle=2, Triangle=3, axis 9 = hat)
    assert _decode_hid_hat(-1.0) == (True, False, False, False)
    assert _decode_hid_hat(-3.0 / 7.0) == (False, False, False, True)
    assert _decode_hid_hat(1.0 / 7.0) == (False, True, False, False)
    assert _decode_hid_hat(5.0 / 7.0) == (False, False, True, False)
    assert _decode_hid_hat(0.0) == (False, False, False, False)
    assert _decode_hid_hat(3.2857) == (False, False, False, False)

    raw_axes = [0.0] * 10
    raw_axes[9] = -3.0 / 7.0  # D-pad Right on HID hat
    ff_snaps = [
        _web_snap(
            pad_id="054c-0ce6-DualSense Wireless Controller",
            mapping="",
            pressed=(1, 2, 0, 13),  # Cross, Circle, Square, Touchpad
            axes=raw_axes,
        )
    ]
    ff_pads = ControllerInput(web_poller=lambda: list(ff_snaps))
    out = ff_pads.translate([], "GameState")
    assert set(keys(out)) == {
        ("down", pygame.K_UP),
        ("down", pygame.K_SPACE),
        ("down", pygame.K_x),
        ("down", pygame.K_p),
        ("down", pygame.K_RIGHT),
    }


def test_desktop_raw_joystick_fallback_for_unmapped_ps5():
    class FakeRawJoy:
        def get_instance_id(self):
            return 42

        def get_name(self):
            return "DualSense Wireless Controller"

    pads = ControllerInput(
        joy_opener=lambda idx: FakeRawJoy(),
        is_sdl_controller=lambda idx: False,
    )
    pads.translate([pygame.event.Event(pygame.JOYDEVICEADDED, {"device_index": 0})], "GameState")
    assert pads.connected == 1

    # Raw PS5 button 1 = Cross (jump), hat (-1, 0) = D-pad Left
    out = pads.translate(
        [
            pygame.event.Event(pygame.JOYBUTTONDOWN, {"instance_id": 42, "button": 1}),
            pygame.event.Event(pygame.JOYHATMOTION, {"instance_id": 42, "hat": 0, "value": (-1, 0)}),
        ],
        "GameState",
    )
    assert keys(out) == [("down", pygame.K_UP), ("down", pygame.K_LEFT)]

    # Disconnect releases held keys
    out = pads.translate([pygame.event.Event(pygame.JOYDEVICEREMOVED, {"instance_id": 42})], "GameState")
    assert set(keys(out)) == {("up", pygame.K_UP), ("up", pygame.K_LEFT)}
    assert pads.connected == 0


def test_controller_start_uses_web_poller_on_web(monkeypatch):
    from scripts import web_runtime

    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    pads = ControllerInput.start()
    assert pads._web_poller is web_runtime.poll_web_gamepads


def test_single_sideways_joycon_r_safari_and_desktop():
    for name in (
        "Joy-Con (R) Extended Gamepad",
        "Nintendo Switch Joy-Con (R)",
        "Joy-Con (R) (STANDARD GAMEPAD Vendor: 057e Product: 2007)",
    ):
        assert is_nintendo(name)
        assert is_joycon_r(name)
    assert not is_joycon_r("Nintendo Switch Joy-Con (L/R)")
    assert not is_joycon_r("Nintendo Switch Pro Controller")

    # Safari / macOS GCController reports single Joy-Con (R) as 0=A (bottom), 1=B (left), 2=X (right), 3=Y (top)
    jc_id = "Joy-Con (R) Extended Gamepad"
    snaps = [_web_snap(pad_id=jc_id, mapping="standard", pressed=(0,))]  # A -> Confirm in menu
    pads = ControllerInput(web_poller=lambda: list(snaps))
    assert keys(pads.translate([], "MenuState")) == [("down", pygame.K_RETURN)]

    snaps[:] = [_web_snap(pad_id=jc_id, mapping="standard", pressed=(1,))]  # B -> Back in menu
    out = pads.translate([], "LevelsState")
    assert ("down", pygame.K_BACKSPACE) in keys(out)

    # Neutral frame, then GameState: A(0)=jump, X(2)=dash, SL(4)=dash, B(1)=shoot, Y(3)=shoot, SR(5)=shoot
    snaps[:] = [_web_snap(pad_id=jc_id, mapping="standard")]
    pads.translate([], "GameState")

    for btn, expected_key in (
        (0, pygame.K_UP),  # A (bottom) -> jump
        (2, pygame.K_SPACE),  # X (right) -> dash
        (4, pygame.K_SPACE),  # SL (top-left rail) -> dash
        (1, pygame.K_x),  # B (left) -> shoot
        (3, pygame.K_x),  # Y (top) -> shoot
        (5, pygame.K_x),  # SR (top-right rail) -> shoot
    ):
        snaps[:] = [_web_snap(pad_id=jc_id, mapping="standard", pressed=(btn,))]
        assert keys(pads.translate([], "GameState")) == [("down", expected_key)], btn
        snaps[:] = [_web_snap(pad_id=jc_id, mapping="standard")]
        assert keys(pads.translate([], "GameState")) == [("up", expected_key)], btn

    # Desktop SDL2 single Joy-Con (R) follows the exact same layout
    desk = make(name="Nintendo Switch Joy-Con (R)", iid=11)
    assert keys(desk.translate([down(SOUTH, iid=11), down(WEST, iid=11), down(EAST, iid=11)], "GameState")) == [
        ("down", pygame.K_UP),  # A -> jump
        ("down", pygame.K_SPACE),  # X -> dash
        ("down", pygame.K_x),  # B -> shoot
    ]
