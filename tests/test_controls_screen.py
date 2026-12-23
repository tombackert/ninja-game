"""Options -> Controls, played the way app.py runs it: from the event to what the changed key does."""

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("NINJA_GAME_TESTING", "1")

import pygame  # noqa: E402
import pytest  # noqa: E402

from app import _dispatch_state_transitions  # noqa: E402
from scripts import bindings, hints, web_runtime  # noqa: E402
from scripts.bindings import MOUSE, MOUSE_LEFT, MOUSE_RIGHT  # noqa: E402
from scripts.controller_input import AXIS_MAX, ControllerInput  # noqa: E402
from scripts.input_devices import DEVICES, fill_prompts  # noqa: E402
from scripts.input_router import InputRouter  # noqa: E402
from scripts.localization import LocalizationService  # noqa: E402
from scripts.settings import Settings, settings  # noqa: E402
from scripts.state_manager import ControlsState, GameState, OptionsState, StateManager  # noqa: E402
from scripts.states import controls as controls_module  # noqa: E402

pygame.init()

PADS = {
    "playstation": "DualSense Wireless Controller",
    "xbox": "Xbox Wireless Controller",
    "switch": "Nintendo Switch Pro Controller",
    "joycon": "Joy-Con (R)",
    "generic": "8BitDo Lite",
}
B = {
    "south": pygame.CONTROLLER_BUTTON_A,
    "east": pygame.CONTROLLER_BUTTON_B,
    "west": pygame.CONTROLLER_BUTTON_X,
    "north": pygame.CONTROLLER_BUTTON_Y,
    "back": pygame.CONTROLLER_BUTTON_BACK,
    "start": pygame.CONTROLLER_BUTTON_START,
    "l3": pygame.CONTROLLER_BUTTON_LEFTSTICK,
    "r3": pygame.CONTROLLER_BUTTON_RIGHTSTICK,
    "l1": pygame.CONTROLLER_BUTTON_LEFTSHOULDER,
    "r1": pygame.CONTROLLER_BUTTON_RIGHTSHOULDER,
    "up": pygame.CONTROLLER_BUTTON_DPAD_UP,
    "down": pygame.CONTROLLER_BUTTON_DPAD_DOWN,
    "left": pygame.CONTROLLER_BUTTON_DPAD_LEFT,
    "right": pygame.CONTROLLER_BUTTON_DPAD_RIGHT,
}


class FakePad:
    def __init__(self, iid, name):
        self.iid, self.name = iid, name

    def as_joystick(self):
        return self

    def get_instance_id(self):
        return self.iid


class Game:
    """The frames of app.py without the window: events -> controller -> router -> states -> picture."""

    def __init__(self, state):
        self.names = {}
        self.pads = ControllerInput(opener=lambda i: FakePad(i, self.names[i]), devices=DEVICES)
        self.router = InputRouter()
        self.sm = StateManager()
        self.sm.set(state)
        self.screen = pygame.Surface((1280, 720))
        self.frame()

    @property
    def state(self):
        return self.sm.current

    def frame(self, *events):
        events = self.pads.translate(events, self.state.name)
        actions = self.router.process(events, self.state.name)
        self.sm.handle_actions(actions)
        self.sm.handle(events)
        _dispatch_state_transitions(self.sm, web_runtime.capabilities(), lambda **_: None)
        self.sm.update(1 / 60)
        self.sm.render(self.screen)
        return actions

    def key(self, *keys):
        for key in keys:
            self.frame(pygame.event.Event(pygame.KEYDOWN, key=key, mod=0, unicode=""))
            self.frame(pygame.event.Event(pygame.KEYUP, key=key, mod=0))

    def plug(self, name, iid=1):
        self.names[iid] = name
        self.frame(pygame.event.Event(pygame.CONTROLLERDEVICEADDED, device_index=iid))

    def unplug(self, iid=1):
        self.frame(pygame.event.Event(pygame.CONTROLLERDEVICEREMOVED, instance_id=iid))

    def press(self, *buttons, iid=1):
        actions = []
        for button in buttons:
            if button in ("l2", "r2"):
                axis = {"l2": pygame.CONTROLLER_AXIS_TRIGGERLEFT, "r2": pygame.CONTROLLER_AXIS_TRIGGERRIGHT}[button]
                for value in (AXIS_MAX, 0):
                    actions += self.frame(
                        pygame.event.Event(pygame.CONTROLLERAXISMOTION, instance_id=iid, axis=axis, value=value)
                    )
                continue
            for kind in (pygame.CONTROLLERBUTTONDOWN, pygame.CONTROLLERBUTTONUP):
                actions += self.frame(pygame.event.Event(kind, instance_id=iid, button=B[button]))
        return actions

    def click(self, pos, button=1):
        self.frame(pygame.event.Event(pygame.MOUSEMOTION, pos=pos, rel=(0, 0), buttons=(0, 0, 0)))
        self.frame(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=pos, button=button))
        self.frame(pygame.event.Event(pygame.MOUSEBUTTONUP, pos=pos, button=button))

    def go_to(self, action, slot=0):
        """Put the selection on a slot."""
        self.state.row, self.state.slot = self.state.rows.index(action), slot


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    monkeypatch.setattr(Settings, "SETTINGS_FILE", str(tmp_path / "settings.json"))

    def reset():
        DEVICES.pads.clear()
        DEVICES.use(None)
        DEVICES.capturing = False
        settings.pad_bindings.clear()
        settings.bind_keys(bindings.DEFAULT_KEYS)

    reset()
    yield
    reset()


@pytest.fixture
def game():
    return Game(ControlsState())


def keys(action):
    return settings.key_bindings["GameState"][action]


# --- the way in and out -------------------------------------------------------


def test_options_opens_controls_and_gets_its_place_back():
    game = Game(OptionsState())
    game.key(pygame.K_UP)  # wraps to the last row
    assert game.state.widget.selected_index == OptionsState.CONTROLS_ROW
    game.key(pygame.K_RETURN)
    assert isinstance(game.state, ControlsState)
    game.key(pygame.K_ESCAPE)
    assert isinstance(game.state, OptionsState)
    assert game.state.widget.selected_index == OptionsState.CONTROLS_ROW


def test_the_mouse_gets_in_and_out_too():
    game = Game(OptionsState())
    game.click(game.state.widget.hit_rects[OptionsState.CONTROLS_ROW][1].center)
    assert isinstance(game.state, ControlsState)
    game.click(game.state.back.rect.center)
    assert isinstance(game.state, OptionsState)


# --- keyboard -------------------------------------------------------------------


def test_rebinding_by_pressing(game):
    game.key(pygame.K_DOWN, pygame.K_DOWN, pygame.K_DOWN, pygame.K_DOWN, pygame.K_RETURN)
    assert (game.state.action, game.state.dialog) == ("dash", "listen")
    game.key(pygame.K_e)
    assert (keys("dash"), game.state.dialog) == ([pygame.K_e, MOUSE_RIGHT], None)
    assert Settings().key_bindings["GameState"]["dash"] == [pygame.K_e, MOUSE_RIGHT]  # already in the file
    assert game.router.process([pygame.event.Event(pygame.KEYDOWN, key=pygame.K_e)], "GameState") == ["dash"]
    assert game.router.process([pygame.event.Event(pygame.KEYDOWN, key=pygame.K_SPACE)], "GameState") == []


def test_the_menus_keys_can_be_bound_and_still_work_in_the_menu(game):
    game.go_to("shoot")
    game.key(pygame.K_RETURN, pygame.K_RETURN)
    assert (keys("shoot"), game.state.dialog) == ([pygame.K_RETURN, MOUSE_LEFT], None)
    game.key(pygame.K_RETURN)
    assert game.state.dialog == "listen"


def test_a_key_in_use_asks_before_it_swaps(game):
    game.go_to("dash")
    game.key(pygame.K_RETURN, pygame.K_x)
    assert game.state.dialog == "clash" and keys("dash") == [pygame.K_SPACE, MOUSE_RIGHT]
    game.key(pygame.K_ESCAPE)
    assert game.state.dialog is None and keys("dash") == [pygame.K_SPACE, MOUSE_RIGHT]
    game.key(pygame.K_RETURN, pygame.K_x, pygame.K_RETURN)
    assert (keys("dash"), keys("shoot")) == ([pygame.K_x, MOUSE_RIGHT], [pygame.K_SPACE, MOUSE_LEFT])


def test_escape_cancels_and_reserved_keys_say_why(game):
    game.go_to("jump")
    game.key(pygame.K_RETURN, pygame.K_F11)
    assert game.state.dialog == "listen" and "F11" in game.state.notice
    game.key(pygame.K_ESCAPE)
    assert game.state.dialog is None and keys("jump") == [pygame.K_UP, pygame.K_w]
    assert isinstance(game.state, ControlsState)  # Escape closed the question, not the screen


def test_delete_clears_a_slot_but_never_escape(game):
    game.go_to("jump")
    game.key(pygame.K_DELETE)
    assert keys("jump") == [pygame.K_w]
    game.go_to("pause_toggle")
    game.key(pygame.K_DELETE)
    game.key(pygame.K_RETURN)
    assert game.state.dialog is None and keys("pause_toggle") == [pygame.K_ESCAPE]


def test_reset_asks_and_starts_on_cancel(game):
    settings.bind_keys(bindings.assign(bindings.DEFAULT_KEYS, "dash", 0, pygame.K_e))
    game.go_to("reset")
    game.key(pygame.K_RETURN, pygame.K_RETURN)
    assert keys("dash") == [pygame.K_e, MOUSE_RIGHT]
    game.key(pygame.K_RETURN, pygame.K_LEFT, pygame.K_RETURN)
    assert keys("dash") == bindings.DEFAULT_KEYS["dash"]
    game.key(pygame.K_RETURN)
    assert game.state.dialog is None  # nothing left to reset


def test_mouse_binds_clears_and_switches_the_page(game):
    row = game.state.rows.index("dash") * controls_module.CELLS
    slot = next(rect for i, rect in game.state.grid.hit_rects if i == row + 2)
    game.click(slot.center)
    assert game.state.dialog == "listen"
    game.key(pygame.K_e)
    assert keys("dash") == [pygame.K_SPACE, MOUSE_RIGHT, pygame.K_e]
    game.click(slot.center, button=3)
    assert keys("dash") == [pygame.K_SPACE, MOUSE_RIGHT]
    game.click(game.state.tabs.hit_rects[1][1].center)
    assert game.state.page == "pad" and game.state.empty


def ask(game, action, slot=0):
    """Open the question for a slot and wait until it takes clicks."""
    game.go_to(action, slot)
    game.key(pygame.K_RETURN)
    for _ in range(20):
        game.frame()
    assert game.state.dialog == "listen"


@pytest.mark.parametrize("button", MOUSE)
def test_every_mouse_button_can_be_bound(game, button):
    ask(game, "jump", 2)
    game.click(game.state.grid.hit_rects[0][1].center, button)  # over another row: it is an answer, not a click
    if game.state.dialog == "clash":
        game.key(pygame.K_RETURN)
    assert game.state.dialog is None and keys("jump") == [pygame.K_UP, pygame.K_w, MOUSE[button]]
    assert game.state.action == "jump"
    game.sm.set(GameState(level=0))
    down = pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=button, pos=(5, 5))
    assert game.frame(down) == ["jump"]


def test_a_double_click_does_not_bind_the_left_button(game):
    slot = next(r for i, r in game.state.grid.hit_rects if i == game.state.rows.index("jump") * controls_module.CELLS)
    game.click(slot.center)
    game.click(slot.center)
    assert game.state.dialog == "listen" and keys("jump") == [pygame.K_UP, pygame.K_w]


def test_the_mouse_can_cancel_and_clear(game):
    ask(game, "jump")
    game.click(game.state._cancel_rect.center)
    assert game.state.dialog is None and keys("jump") == [pygame.K_UP, pygame.K_w]
    ask(game, "jump")
    game.click(game.state._clear_rect.center)
    assert game.state.dialog is None and keys("jump") == [pygame.K_w]


def test_a_mouse_button_moves_while_it_is_held(game):
    settings.bind_keys(bindings.assign(bindings.DEFAULT_KEYS, "right", 2, MOUSE_RIGHT))
    game.sm.set(GameState(level=0))
    movement = game.state._game.movement
    game.frame(pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=3, pos=(5, 5)))
    assert movement == [False, True]
    game.frame(pygame.event.Event(pygame.MOUSEBUTTONUP, button=3, pos=(5, 5)))
    assert movement == [False, False]


def test_a_held_button_goes_on_with_what_it_is_bound_to(monkeypatch):
    monkeypatch.setattr(pygame.mouse, "get_pressed", lambda n=3: (True, False, True, False, False))
    assert bindings.held_mouse_actions() == ["shoot", "dash"]
    settings.bind_keys(bindings.assign(bindings.DEFAULT_KEYS, "jump", 2, MOUSE_LEFT))
    assert bindings.held_mouse_actions() == ["dash"]  # jumping does not repeat


def test_a_mouse_button_that_pauses_still_chooses_in_the_pause_menu(game):
    settings.bind_keys(bindings.assign(bindings.DEFAULT_KEYS, "pause_toggle", 1, MOUSE_LEFT))
    click = pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=1, pos=(5, 5))
    assert game.router.process([click], "GameState") == ["pause_toggle"]
    assert game.router.process([click], "PauseState") == []


def test_multiplayer_and_duel_follow_the_mouse_bindings():
    from scripts.duel.duel_state import DuelGameState, controls_legend
    from scripts.multiplayer_state import MultiplayerGameState

    table = bindings.assign(bindings.DEFAULT_KEYS, "block", 0, MOUSE[2])
    settings.bind_keys(bindings.assign(table, "roll", 0, MOUSE_RIGHT))
    middle, right = (pygame.event.Event(pygame.MOUSEBUTTONDOWN, button=b, pos=(400, 300)) for b in (2, 3))
    mp = MultiplayerGameState()
    mp._connected, mp._phase = True, "playing"
    mp.handle([right])
    assert mp._action_buffer == ["roll"]

    pygame.display.set_mode((1280, 720))
    duel = DuelGameState(showcase=False)
    pressed = []
    duel.intent.press = pressed.append
    duel.handle([middle, right])
    assert pressed == ["block", "roll"]
    assert (["X", "mouse:1"], "Katana") in controls_legend()


# --- controller -------------------------------------------------------------------


@pytest.mark.parametrize("family", PADS)
def test_a_controller_rebinds_itself(game, family):
    game.plug(PADS[family])
    assert game.state.pad.family == family
    free = "r3" if family == "joycon" else "l3"  # the other one is the co-op bubble
    confirm = "east" if family == "switch" else "south"
    game.press("r1")
    assert game.state.page == "pad"
    game.go_to("jump")
    game.press(confirm)
    assert game.state.dialog == "listen"
    game.press(free)
    assert settings.pad_table(family)["jump"] == [free, "dpad_up"]
    assert set(settings.pad_bindings) == {family}
    game.sm.set(GameState(level=0))
    assert game.press(free) == ["jump"]
    assert game.press(confirm) == []


def test_menu_buttons_can_be_bound_without_choosing_anything(game):
    game.plug(PADS["xbox"])
    game.press("l1")
    game.go_to("checkpoint")
    game.press("south", "east")
    assert game.state.dialog == "clash"  # B dashes: asked, the screen was not left
    game.press("south")
    table = settings.pad_table("xbox")
    assert (table["checkpoint"], table["dash"][0]) == (["east"], "back")


def test_start_cancels_and_cannot_be_bound(game):
    game.plug(PADS["playstation"])
    game.press("l1")
    game.go_to("dash")
    game.press("south", "start")
    assert game.state.dialog is None
    assert settings.pad_table("playstation") == bindings.DEFAULT_PADS["playstation"]


def test_triggers_bind_and_the_square_button_clears(game):
    game.plug(PADS["playstation"])
    game.press("l1")
    game.go_to("roll", 1)
    game.press("south", "l2")
    assert game.state.dialog == "clash"
    game.press("south")
    assert settings.pad_table("playstation")["roll"] == ["dpad_down", "l2"]
    game.press("west")
    assert settings.pad_table("playstation")["roll"] == ["dpad_down"]


def test_the_screen_follows_the_controllers(game):
    game.key(pygame.K_TAB)
    assert game.state.empty
    game.plug(PADS["xbox"], iid=1)
    assert game.state.pad.name == PADS["xbox"] and game.state.message
    game.plug(PADS["playstation"], iid=2)
    game.press("up", iid=1)
    assert game.state.family == "xbox"
    game.press("up", iid=2)
    assert game.state.family == "playstation"
    game.go_to("dash")
    game.press("south", iid=2)
    assert game.state.dialog == "listen"
    game.unplug(iid=2)  # while its button is asked for
    assert game.state.dialog is None and not DEVICES.capturing
    assert game.state.family == "xbox"
    game.unplug(iid=1)
    assert game.state.empty


def test_another_controller_cannot_answer(game):
    game.plug(PADS["xbox"], iid=1)
    game.plug(PADS["playstation"], iid=2)
    game.press("l1", iid=2)
    game.go_to("jump")
    game.press("south", iid=2)
    game.state._listen(pygame.event.Event(controls_module.PAD_BUTTON, button="r3", family="xbox"))
    assert game.state.dialog == "listen" and not settings.pad_bindings


def test_leaving_the_screen_ends_the_question(game):
    game.go_to("dash")
    game.key(pygame.K_RETURN)
    assert DEVICES.capturing
    game.sm.set(OptionsState())
    assert not DEVICES.capturing


def test_a_controller_plays_an_action_without_a_key(game):
    settings.bind_keys({**bindings.DEFAULT_KEYS, "dash": []})
    game.plug(PADS["xbox"])
    game.sm.set(GameState(level=0))
    assert game.press("east") == ["dash"]


# --- Shadow Duel ----------------------------------------------------------------------


def test_block_and_shuriken_follow_the_bindings():
    from scripts.duel.duel_state import controls_legend, duel_key

    table = bindings.assign(bindings.DEFAULT_KEYS, "block", 0, pygame.K_q)
    settings.bind_keys(bindings.assign(table, "star", 0, pygame.K_e))
    assert (duel_key(pygame.K_q), duel_key(pygame.K_e)) == ((None, "block"), (None, "star"))
    assert (duel_key(pygame.K_LSHIFT), duel_key(pygame.K_c)) == ((None, None), (None, None))
    assert (["Q"], "Block") in controls_legend()


def test_a_shared_button_blocks_in_the_duel_and_dashes_in_a_level():
    pads = ControllerInput(opener=lambda i: FakePad(i, PADS["xbox"]), devices=DEVICES)
    pads.translate([pygame.event.Event(pygame.CONTROLLERDEVICEADDED, device_index=1)], "GameState")

    def pressed(state):
        down = pygame.event.Event(pygame.CONTROLLERBUTTONDOWN, instance_id=1, button=B["l1"])
        up = pygame.event.Event(pygame.CONTROLLERBUTTONUP, instance_id=1, button=B["l1"])
        return pads.translate([down, up], state)[0].key

    assert bindings.key_action(pressed("GameState")) == "dash"
    assert bindings.key_action(pressed("DuelGameState"), duel=True) == "block"


# --- the hints name the device in use ------------------------------------------------


def test_hints_name_the_buttons_of_the_device_used_last(game):
    assert hints.bound_glyphs("dash") == ["SPACE", "mouse:3"]
    game.plug(PADS["playstation"])
    assert hints.bound_glyphs("dash") == ["SPACE", "mouse:3"]  # plugged in, not used yet
    game.press("up")
    assert hints.bound_glyphs("dash") == ["playstation:east"]
    assert fill_prompts("<select> / <back>") == "CROSS / CIRCLE"
    settings.bind_pad("playstation", bindings.assign(settings.pad_table("playstation"), "dash", 0, "r3"))
    assert hints.bound_glyphs("dash") == ["playstation:r3"]
    game.key(pygame.K_UP)
    assert fill_prompts("<select> / <back>") == "ENTER / ESC"


@pytest.mark.parametrize("family", PADS)
def test_hints_fit_on_screen_for_every_controller(game, family):
    game.plug(PADS[family])
    game.press("up")
    texts = {k: v for k, v in LocalizationService.get()._strings["en-US"].items() if k.startswith("hint.")}
    assert texts
    for key, text in texts.items():
        assert hints.render_hint(text).get_width() <= 640 - 32, key


@pytest.mark.parametrize("family", (None, *PADS))
def test_the_duel_legend_fits(game, family):
    from scripts.duel.duel_state import DuelGameState, DuelSetupState, controls_legend
    from scripts.input_glyphs import draw_legend

    if family:
        game.plug(PADS[family])
        game.press("up")
    assert draw_legend(controls_legend(), 10, (255, 255, 255)).get_width() <= 850  # the setup card
    game.sm.set(DuelSetupState())
    game.frame()
    game.sm.set(DuelGameState(showcase=False))
    game.frame()
    assert draw_legend(game.state.legend, 11, (255, 255, 255)).get_width() <= 1220


# --- every text has room ----------------------------------------------------------------


@pytest.mark.parametrize("family", (None, *PADS))
def test_every_question_fits_its_card(game, family):
    state = game.state
    if family:
        game.plug(PADS[family])
        state.open_page("pad")
    font, title_font = state._ui.get_font(16), state._ui.get_font(24)
    table = state.table
    asked = 0
    for action in state.rows[:-1]:
        if action == "move":
            continue
        for slot in range(state.slots):
            for inp in {i for inputs in table.values() for i in inputs} - set(bindings.LOCKED):
                state.row, state.slot = state.rows.index(action), slot
                if not bindings.clashes(table, action, slot, inp):
                    continue
                state.dialog, state.pending = "clash", inp
                title, lines, _ = state._question()
                assert title_font.size(title)[0] <= 620, title
                assert all(font.size(text)[0] <= 630 for text, _ in lines), lines
                asked += 1
    assert asked
    state.dialog = "reset"
    title, lines, _ = state._question()
    assert title_font.size(title)[0] <= 630, title
    assert all(font.size(text)[0] <= 630 for text, _ in lines)
