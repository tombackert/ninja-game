"""On-screen controls of the browser build (scripts/touch_controls.py): what the page
shows in which state, how its fingers become keys, and what the screens say then."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402
import pytest  # noqa: E402

from scripts import hints, input_glyphs, web_runtime  # noqa: E402
from scripts.bindings import DEFAULT_PADS  # noqa: E402
from scripts.controller_input import ControllerInput  # noqa: E402
from scripts.duel.duel_state import SCRIPTED_PROFILE, DuelGameState, DuelSetupState  # noqa: E402
from scripts.input_devices import DEVICES, TOUCH_NAME, family_of, prompt  # noqa: E402
from scripts.localization import LocalizationService  # noqa: E402
from scripts.settings import settings  # noqa: E402
from scripts.state_manager import ControlsState, LevelsState, MenuState, OptionsState  # noqa: E402
from scripts.states.base import State, StateManager  # noqa: E402
from scripts.states.game import GameState  # noqa: E402
from scripts.states.results import GameOverState  # noqa: E402
from scripts.states.story import FADE, StoryState  # noqa: E402
from scripts.touch_controls import BUTTONS, ICONS, NOTHING, TouchControls, icon_of, layout_for  # noqa: E402
from scripts.ui_widgets import PointerRouter, ScrollableListWidget  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PAGE = (ROOT / "packaging" / "touch_controls.js").read_text(encoding="utf-8")
SIZE = (1280, 720)


@pytest.fixture(autouse=True)
def _pygame():
    pygame.init()


@pytest.fixture
def touch():
    """The player's fingers are on the screen."""
    iid = 9063
    DEVICES.add(iid, TOUCH_NAME)
    DEVICES.use(iid)
    yield DEVICES
    DEVICES.remove(iid)


def _snap(pressed=(), stick=(0.0, 0.0)):
    """The pad as touch_controls.js reports it."""
    return {
        "i": 63,
        "id": TOUCH_NAME,
        "m": "standard",
        "p": sum(1 << BUTTONS[a][1] for a in pressed),
        "v": [],
        "a": list(stick),
    }


def _keys(events):
    return [("down" if e.type == pygame.KEYDOWN else "up", e.key) for e in events]


def _finger(kind, pos, **more):
    """SDL's mouse event of a finger."""
    return pygame.event.Event(kind, {"pos": pos, "touch": True, **more})


def _actions(layout):
    return [action for action, _ in layout[0]]


# --- the page and the game mean the same ------------------------------------------


def test_the_buttons_are_the_touch_pads():
    assert {action: [name] for action, (name, _) in BUTTONS.items()} == DEFAULT_PADS["touch"]
    assert all(icon_of(name) == action for action, (name, _) in BUTTONS.items())
    assert icon_of("r2") is None
    for name, rows in ICONS.items():
        assert len(rows) == 11 and {len(row) for row in rows} == {11}, name
        assert set("".join(rows)) == {"#", "."}, name


def test_the_page_knows_every_button_and_the_pads_name():
    assert f'id: "{TOUCH_NAME}"' in PAGE
    places = set(re.findall(r"^        (\w+): \{ right:", PAGE, re.M))
    assert places == set(BUTTONS) - {"pause_toggle"}  # (that one is in the corner)


def test_the_build_ships_the_files_of_the_page(tmp_path):
    spec = importlib.util.spec_from_file_location("ninja_build_web", ROOT / "packaging" / "build_web.py")
    build_web = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build_web)
    tmpl = (ROOT / "packaging" / "web.tmpl").read_text(encoding="utf-8")
    asked = re.findall(r'<(?:script src|link rel="manifest" href)="(\w+\.\w+)"', tmpl)
    assert set(asked) == set(build_web.PAGE_FILES)
    assert all(src.is_file() for src in build_web.PAGE_FILES.values())

    # On the Home Screen of a phone it is an app without browser bars, with the ninja as its icon
    manifest = json.loads(build_web.PAGE_FILES["manifest.json"].read_text(encoding="utf-8"))
    assert (manifest["display"], manifest["orientation"]) == ("fullscreen", "landscape")
    assert "start_url" not in manifest  # the page it was added from: itch.io moves it with every version
    (icon,) = manifest["icons"]
    assert f'<link rel="apple-touch-icon" href="{icon["src"]}">' in tmpl
    if importlib.util.find_spec("PIL"):  # (only the build needs it)
        assert build_web._make_icon(tmp_path / icon["src"], 512)
        assert pygame.image.load(tmp_path / icon["src"]).get_size() == (512, 512)


def test_the_built_page_and_the_game_say_which_release_they_are(tmp_path):
    spec = importlib.util.spec_from_file_location("ninja_build_web", ROOT / "packaging" / "build_web.py")
    build_web = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build_web)
    built, out = tmp_path / "built", tmp_path / "out"
    built.mkdir()
    (built / "index.html").write_text((ROOT / "packaging" / "web.tmpl").read_text(encoding="utf-8"), encoding="utf-8")
    build_web.package_itch_zip(built, tmp_path, tmp_path / "web.zip", out)
    assert f'window.__ninjaVersion = "{web_runtime.VERSION}";' in (out / "index.html").read_text(encoding="utf-8")
    # The game asks before anything of it has started
    main = build_web.MAIN_PY_TEMPLATE
    assert main.index("refresh_page()") < main.index("restore_web_storage()") < main.index("import app")


def test_an_icon_on_the_home_screen_gets_the_address_that_never_changes():
    (home,) = re.findall(r'const HOME = "(.+)";', PAGE)
    assert home == web_runtime.CHANGELOG_URL + "play/"  # beside the changelog on the website
    pages = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    assert "unzip -q NinjaGame-web-itch.zip -d _site/play\n" in pages


# --- landscape only -----------------------------------------------------------------

# packaging/landscape.js in a window as small as it needs one. For each step it prints
# what the page is told, and where a finger on (x, y) of the turned page ends up.
LANDSCAPE_PAGE = """
const style = {}, on = {};
class Point {
    constructor(x, y) { this.at = [x, y]; }
    get clientX() { return this.at[0]; }
    get clientY() { return this.at[1]; }
}
class DOMRect {
    constructor(left, top, width, height) {
        Object.assign(this, { left, top, width, height, right: left + width, bottom: top + height });
    }
}
class Element {
    constructor(...rect) { this.rect = rect; }
    getBoundingClientRect() { return new DOMRect(...this.rect); }
}
let size, fingers;
const window = { Touch: Point, addEventListener: (name, hear) => { on[name] = hear; },
    get innerWidth() { return size[0]; }, get innerHeight() { return size[1]; } };
const document = { head: { appendChild: (el) => el }, createElement: () => style };
const matchMedia = () => ({ get matches() { return fingers; } }), setInterval = () => {};
[size, fingers] = [STEPS[0].size, STEPS[0].fingers];
eval(SOURCE);
for (const step of STEPS) {
    [size, fingers, window.orientation] = [step.size, step.fingers, step.orientation];
    on.resize();
    const css = /translate\\((\\d+)px, (\\d+)px\\) rotate\\((-?90)deg\\)/.exec(style.textContent);
    const [tx, ty, turn] = css ? css.slice(1).map(Number) : [0, 0, 0];
    const place = (x, y) => (turn > 0 ? [tx - y, ty + x] : turn < 0 ? [tx + y, ty - x] : [x, y]); // as CSS does
    const finger = new Point(...place(100, 30));
    const [a, b] = [place(100, 30), place(140, 50)]; // two corners of a box of 40 x 20
    const box = new Element(Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.abs(a[0] - b[0]), Math.abs(a[1] - b[1]));
    const { left, top, width, height } = box.getBoundingClientRect();
    console.log(JSON.stringify({ turn, size: [window.innerWidth, window.innerHeight], turned: window.__ninjaTurned(),
        finger: [finger.clientX, finger.clientY], box: [left, top, width, height] }));
}
"""


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_a_phone_held_upright_shows_the_page_in_landscape():
    def step(size, orientation, fingers=True):
        return {"size": size, "orientation": orientation, "fingers": fingers}

    upright, wide = [390, 844], [844, 390]
    steps = [
        step(upright, 0),
        step(wide, 90),  # the phone has turned the page itself
        step(wide, -90),
        step(upright, 0),  # the picture stays as the player held it last
        step(upright, 0, fingers=False),  # a narrow window on a computer
    ]
    source = json.dumps((ROOT / "packaging" / "landscape.js").read_text(encoding="utf-8"))
    script = f"const SOURCE = {source}, STEPS = {json.dumps(steps)};{LANDSCAPE_PAGE}"
    out = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, check=True).stdout
    told = [json.loads(line) for line in out.splitlines()]
    assert [t["turn"] for t in told] == [90, 0, 0, -90, 0]
    assert [t["turned"] for t in told] == [True, False, False, True, False]
    assert [t["size"] for t in told] == [wide, wide, wide, wide, upright]
    # Fingers and boxes are where the page draws them, turned or not
    assert all(t["finger"] == [100, 30] and t["box"] == [100, 30, 40, 20] for t in told)


def test_the_page_turns_before_anything_measures_it():
    tmpl = (ROOT / "packaging" / "web.tmpl").read_text(encoding="utf-8")
    viewport = 'name="viewport"'
    first, *others = ('src="landscape.js"', 'src="touch_controls.js"', 'addEventListener("resize"')
    # Viewport meta must be parsed before landscape.js reads innerWidth/innerHeight on iPhone
    assert tmpl.index(viewport) < tmpl.index(first)
    assert all(tmpl.index(first) < tmpl.index(other) for other in others)
    assert "user_canvas_managed : 1" in tmpl


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
@pytest.mark.parametrize("standalone, height", [("true", "100lvh"), ("undefined", None)])
def test_the_page_asks_an_iphone_for_the_whole_screen(standalone, height):
    # Its window is too short for the screen, and it grows only for a page taller than that
    source = json.dumps((ROOT / "packaging" / "landscape.js").read_text(encoding="utf-8"))
    script = f"""
    const root = {{ style: {{}} }};
    const window = {{ navigator: {{ standalone: {standalone} }}, addEventListener() {{}},
        get innerWidth() {{ return 393; }}, get innerHeight() {{ return 793; }} }};
    const document = {{ head: {{ appendChild: (el) => el }}, createElement: () => ({{}}), documentElement: root }};
    const matchMedia = () => ({{ matches: true }}), setInterval = () => {{}};
    class Element {{ getBoundingClientRect() {{}} }}
    eval({source});
    console.log(JSON.stringify(root.style.minHeight ?? null));
    """
    out = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == height


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_landscape_never_stays_stale_when_viewport_shrinks_without_resize():
    source = json.dumps((ROOT / "packaging" / "landscape.js").read_text(encoding="utf-8"))
    script = f"""
    const style = {{}}, on = {{}};
    let size = [980, 453];
    const window = {{
        addEventListener: (name, hear) => {{ on[name] = hear; }},
        get innerWidth() {{ return size[0]; }},
        get innerHeight() {{ return size[1]; }},
    }};
    const document = {{ head: {{ appendChild: (el) => el }}, createElement: () => style }};
    const Element = {{ prototype: {{ getBoundingClientRect() {{ return {{}}; }} }} }};
    const matchMedia = () => ({{ matches: true }});
    const setInterval = () => {{}};
    eval({source});
    // Viewport meta shrinks the page from 980x453 to iPhone 852x393 without firing resize
    size = [852, 393];
    console.log(JSON.stringify([window.innerWidth, window.innerHeight]));
    """
    out = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, check=True).stdout.strip()
    assert json.loads(out) == [852, 393]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_a_size_the_phone_tells_late_reaches_the_game():
    """Flipped over, an iPhone tells a square first and the right size later, without an event."""
    source = json.dumps((ROOT / "packaging" / "landscape.js").read_text(encoding="utf-8"))
    script = f"""
    const on = {{}}, timers = [], measured = [];
    let size = [852, 393];
    const window = {{
        addEventListener: (name, hear) => {{ (on[name] = on[name] || []).push(hear); }},
        dispatchEvent: (event) => {{ for (const hear of on[event.type]) hear(event); }},
        get innerWidth() {{ return size[0]; }},
        get innerHeight() {{ return size[1]; }},
    }};
    const document = {{
        head: {{ appendChild: (el) => el }}, createElement: () => ({{}}), addEventListener() {{}},
    }};
    const Element = {{ prototype: {{ getBoundingClientRect() {{ return {{}}; }} }} }};
    const matchMedia = () => ({{ matches: true }});
    const setTimeout = (run) => timers.push(run), setInterval = (run) => timers.push(run);
    const tick = () => {{ for (const run of timers.slice()) run(); }};
    eval({source});
    // The game sizes its picture on "resize", and reads the window in every frame for its display
    window.addEventListener("resize", () => measured.push([window.innerWidth, window.innerHeight]));
    tick();
    size = [393, 393];
    window.orientation = -90;
    window.dispatchEvent(new Event("orientationchange"));
    window.dispatchEvent(new Event("resize"));
    size = [852, 393];
    const frame = [window.innerWidth, window.innerHeight];
    tick();
    const count = measured.length;
    tick();
    console.log(JSON.stringify([frame, measured[count - 1], measured.length - count]));
    """
    out = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [[852, 393], [852, 393], 0]  # told once, then it is quiet


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_touch_controls_stay_clear_of_notch_and_home_bar():
    script = f"""
    const on = {{}};
    const element = () => ({{
        style: {{}},
        classList: {{ toggle() {{}} }},
        children: [],
        addEventListener() {{}},
        remove() {{}},
        getContext: () => ({{ fillRect() {{}} }}),
        appendChild(el) {{ this.children.push(el); }},
    }});
    const W = 852, H = 393;
    const canvas = {{
        getBoundingClientRect: () => ({{ left: 0, top: 0, width: W, height: H, right: W, bottom: H }}),
    }};
    const window = {{
        innerWidth: W, innerHeight: H, matchMedia: true, top: null,
        addEventListener(n, f) {{ on[n] = f; }},
    }};
    const matchMedia = (q) => ({{ matches: q.includes("coarse") }});
    const location = {{ href: "" }};
    let pad = {{}};
    const getComputedStyle = () => pad;
    const document = {{
        fullscreenEnabled: false,
        head: element(),
        body: element(),
        createElement: element,
        getElementById: (id) => (id === "canvas" ? canvas : null),
        addEventListener: (n, f) => {{ on[n] = f; }},
    }};
    Object.defineProperty(globalThis, "navigator", {{ value: {{ userAgent: "iPhone" }}, configurable: true }});
    class ResizeObserver {{ observe() {{}} }}
    eval({json.dumps(PAGE)});
    on.DOMContentLoaded();
    const icon = Array(11).fill("...........");
    window.__ninjaTouch.show(JSON.stringify({{
        stick: true,
        buttons: [
            {{ id: "jump", button: 0, icon }},
            {{ id: "dash", button: 1, icon }},
            {{ id: "pause_toggle", button: 9, icon }},
        ],
    }}));
    const layer = document.body.children[0];
    const readBox = (el) => ({{
        left: parseFloat(el.style.left),
        top: parseFloat(el.style.top),
        right: parseFloat(el.style.left) + parseFloat(el.style.width),
        bottom: parseFloat(el.style.top) + parseFloat(el.style.height),
    }});
    const ring = layer.children.find((el) => el.className.includes("ring"));
    const jump = layer.children[layer.children.length - 3];
    const pause = layer.children[layer.children.length - 1];
    for (const cfg of [
        {{ paddingLeft: "59px", paddingRight: "0px", paddingBottom: "21px", paddingTop: "0px" }},
        {{ paddingLeft: "0px", paddingRight: "59px", paddingBottom: "21px", paddingTop: "0px" }},
        {{ paddingLeft: "59px", paddingRight: "34px", paddingBottom: "0px", paddingTop: "0px" }},
    ]) {{
        pad = cfg;
        on.resize();
        console.log(JSON.stringify({{
            safe: window.__ninjaSafeArea(),
            ring: readBox(ring),
            jump: readBox(jump),
            pause: readBox(pause),
        }}));
    }}
    """
    out = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, check=True).stdout
    notch_left, notch_right, turned = [json.loads(line) for line in out.splitlines()]
    # Notch on left (59px), home indicator on bottom (21px)
    assert notch_left["safe"] == [0, 0, 21, 59, 852, 393]
    assert notch_left["ring"]["left"] >= 59
    assert notch_left["jump"]["right"] <= 852 and notch_left["jump"]["bottom"] <= 393 - 21
    assert 0 <= notch_left["pause"]["left"] and notch_left["pause"]["right"] <= 852
    # Notch on right (59px): BOTH Jump and Pause clear the 59px notch completely
    assert notch_right["jump"]["right"] <= 852 - 59
    assert notch_right["pause"]["right"] <= 852 - 59
    # Portrait-turned (59px notch left, 34px home bar right): all controls stay inside safe area
    assert turned["ring"]["left"] >= 59
    assert turned["jump"]["right"] <= 852 - 34
    assert turned["pause"]["right"] <= 852 - 34


# --- the full screen button ---------------------------------------------------------

# packaging/touch_controls.js on an iPhone, in as much of a page as it needs. For each place
# of the picture on the screen it prints whether the full screen button is there.
CORNER_PAGE = """
const on = {}, sized = [];
const element = () => ({ style: {}, classList: { toggle() {} }, children: [], addEventListener() {}, remove() {},
    getContext: () => ({ fillRect() {} }), appendChild(el) { this.children.push(el); } });
let rect;
const canvas = { getBoundingClientRect: () => ({ left: rect[0], top: rect[1], width: rect[2], height: rect[3],
    right: rect[0] + rect[2], bottom: rect[1] + rect[3] }) };
const window = { innerWidth: SCREEN[0], innerHeight: SCREEN[1], matchMedia: true, top: null, addEventListener() {} };
const matchMedia = (query) => ({ matches: query.includes("coarse") });
const location = { href: "" }, getComputedStyle = () => ({});
const document = { fullscreenEnabled: false, head: element(), body: element(), createElement: element,
    getElementById: (id) => (id === "canvas" ? canvas : null), addEventListener: (name, hear) => { on[name] = hear; } };
Object.defineProperty(globalThis, "navigator", { value: { userAgent: "iPhone" }, configurable: true });
class ResizeObserver {
    constructor(hear) { this.hear = hear; }
    observe(el) { if (el === canvas) sized.push(this.hear); }
}
rect = PICTURES[0];
eval(SOURCE);
on.DOMContentLoaded();
const button = document.body.children[0].children.find((el) => el.className === "round corner");
for (rect of PICTURES) {
    for (const hear of sized) hear(); // nothing else happens: the window stays as it is
    console.log(JSON.stringify(!button.hidden));
}
"""


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_full_screen_button_never_covers_the_picture():
    pictures = [
        [137, 0, 390, 390],  # loading: a square, with room beside it
        [0, 8, 664, 374],  # the game has started and fills the screen
        [60, 40, 544, 306],
    ]
    script = f"const SOURCE = {json.dumps(PAGE)}, SCREEN = [664, 390], PICTURES = {json.dumps(pictures)};{CORNER_PAGE}"
    out = subprocess.run(["node", "-"], input=script, capture_output=True, text=True, check=True).stdout
    assert [json.loads(line) for line in out.splitlines()] == [True, False, True]


# --- which controls -----------------------------------------------------------------


def test_leaving_the_game_opens_no_link():
    """The system's swipe is no tap, and an icon on the Home Screen never asks for a pop-up."""
    assert "touchcancel" in PAGE
    assert 'navigator.standalone ? null : window.open(url, "_blank")' in PAGE


def test_a_level_shows_the_moves_the_ninja_has(monkeypatch):
    monkeypatch.setattr(settings, "_selected_level", 0)
    state = GameState()
    StateManager().set(state)
    game = state.game
    monkeypatch.setattr(game.player, "run_weapon", "Default", raising=False)
    assert _actions(layout_for(state)) == ["jump", "dash", "pause_toggle"] and layout_for(state)[1]
    monkeypatch.setattr(game.player, "run_weapon", "Gun")
    assert _actions(layout_for(state)) == ["jump", "dash", "shoot", "pause_toggle"]
    # A tap turns the pages of a conversation; what is left is the way out
    monkeypatch.setattr(game, "talk", object())
    assert layout_for(state) == ((("pause_toggle", "leave"),), False)
    monkeypatch.setattr(game, "talk", None)
    monkeypatch.setattr(game, "endpoint", True)
    assert layout_for(state) == NOTHING


def test_a_duel_shows_all_moves_and_no_pause():
    duel = DuelGameState(profile=SCRIPTED_PROFILE, arena_id=0, showcase=False)
    assert layout_for(duel) == (
        (
            ("jump", "jump"),
            ("dash", "dash"),
            ("shoot", "katana"),
            ("block", "block"),
            ("star", "star"),
            ("pause_toggle", "leave"),
        ),
        True,
    )
    duel.match.phase = "match_end"
    assert layout_for(duel) == NOTHING
    assert layout_for(DuelGameState(arena_id=1, showcase=True)) == ((("pause_toggle", "leave"),), False)


def test_menus_show_none():
    assert layout_for(MenuState()) == layout_for(None) == NOTHING


def test_the_page_hears_of_changes_only():
    sent = []
    touch = TouchControls(sent.append)
    duel = DuelGameState(profile=SCRIPTED_PROFILE, arena_id=0, showcase=False)
    for state in (None, State(), duel, duel, State(), State()):
        touch.follow(state)
    shown, hidden = map(json.loads, sent)
    assert shown["stick"] and [b["id"] for b in shown["buttons"]][:3] == ["jump", "dash", "shoot"]
    assert shown["buttons"][2] == {"id": "shoot", "button": 2, "icon": list(ICONS["katana"])}
    assert hidden == {"stick": False, "buttons": []}


def test_show_touch_controls_calls_the_page(monkeypatch):
    sent = []
    page = SimpleNamespace(__ninjaTouch=SimpleNamespace(show=sent.append))
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: page)
    web_runtime.show_touch_controls("{}")
    assert sent == ["{}"]
    # Neither a page without them nor the desktop minds
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: SimpleNamespace())
    web_runtime.show_touch_controls("{}")
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: None)
    web_runtime.show_touch_controls("{}")


# --- fingers become keys --------------------------------------------------------------


def test_fingers_play_like_a_controller():
    snaps = []
    pads = ControllerInput(web_poller=lambda: snaps)
    snaps[:] = [_snap()]
    assert pads.translate([], "GameState") == []
    assert pads.devices.touch and pads.devices.active.family == "touch"  # they come with the first touch
    snaps[:] = [_snap(["jump"], stick=(1.0, 0.0))]
    assert set(_keys(pads.translate([], "GameState"))) == {("down", pygame.K_RIGHT), ("down", pygame.K_UP)}
    snaps[:] = [_snap(["dash"], stick=(-1.0, 0.1))]
    assert set(_keys(pads.translate([], "GameState"))) == {
        ("up", pygame.K_RIGHT),
        ("up", pygame.K_UP),
        ("down", pygame.K_LEFT),
        ("down", pygame.K_SPACE),
    }
    snaps[:] = [_snap(["pause_toggle"])]
    assert ("down", pygame.K_ESCAPE) in _keys(pads.translate([], "GameState"))


def test_a_tap_on_the_picture_is_not_a_mouse():
    snaps = [_snap()]
    pads = ControllerInput(web_poller=lambda: snaps)
    pads.translate([], "MenuState")
    tap = _finger(pygame.MOUSEBUTTONDOWN, (5, 5), button=1)
    assert pads.translate([tap], "MenuState") == [tap]
    assert pads.devices.touch
    # A real mouse or a key is another device, and the page takes its buttons away
    pads.translate([pygame.event.Event(pygame.MOUSEBUTTONDOWN, {"pos": (5, 5), "button": 1})], "MenuState")
    assert not pads.devices.touch


def test_the_controls_screen_does_not_take_them_for_a_controller(touch):
    assert family_of(TOUCH_NAME) == "touch"
    assert touch.touch and touch.shown is None and touch.names() == []


# --- what the screens say ---------------------------------------------------------------


def test_words_name_no_keys(touch):
    strings = json.loads((ROOT / "data" / "strings.json").read_text(encoding="utf-8"))["en-US"]
    own = [key for key in strings if key.endswith(".touch")]
    assert own and all(key.removesuffix(".touch") in strings for key in own)
    text = LocalizationService.get().translate
    assert text("menu.back") == strings["menu.back.touch"]
    assert text("hint.run") == strings["hint.run"]  # without one of its own: the same words
    assert prompt("select") == "TAP"
    touch.use(None)
    assert text("menu.back") != strings["menu.back.touch"]


def test_hints_draw_the_buttons_of_the_screen(touch):
    assert hints.key_groups("jump") == [["touch:south"]]
    seen = set()
    for button in ("south", "east", "west", "north", "l1", "katana", "leave"):
        glyph = input_glyphs.draw(f"touch:{button}", 24)
        assert glyph.get_height() == 24
        seen.add(pygame.image.tobytes(glyph, "RGBA"))
    assert len(seen) == 7


def test_a_level_puts_its_hint_above_the_thumbs(touch, monkeypatch):
    monkeypatch.setattr(settings, "_selected_level", 0)
    state = GameState()
    StateManager().set(state)
    surface = pygame.Surface(SIZE)
    state.render(surface)

    def top():
        monkeypatch.setattr("scripts.hints.active_hint", lambda *_: "hint.run")
        for _ in range(20):  # it fades out and in
            hint = state._renderer._hint(state.game, SIZE)
        return hint[1][1]

    above = top()
    touch.use(None)
    assert above < SIZE[1] // 4 < SIZE[1] // 2 < top()


# --- menus under a finger -----------------------------------------------------------------


def _list(rows=20):
    widget = ScrollableListWidget([str(i) for i in range(rows)], visible_rows=5, spacing=40)
    for i in range(5):
        widget.hit_rects.append((i, pygame.Rect(0, 40 * i, 200, 40)))
    return widget


def _screen(widget):
    clicks = []
    state = SimpleNamespace(
        back=None,
        pointer_back=lambda: None,
        pointer_widgets=lambda: [widget],
        pointer_select=lambda w, i: w.select(i),
        pointer_activate=lambda w, button: clicks.append(w.selected_index),
    )
    return state, clicks


def test_a_finger_drags_a_list_and_does_not_tap_it():
    widget = _list()
    state, clicks = _screen(widget)
    router = PointerRouter()
    router.process(state, [_finger(pygame.MOUSEBUTTONDOWN, (50, 180), button=1)])
    router.process(state, [_finger(pygame.MOUSEMOTION, (50, y)) for y in (150, 110, 95)])
    assert widget._scroll_offset == 2
    router.process(state, [_finger(pygame.MOUSEBUTTONUP, (50, 95), button=1)])
    assert clicks == []
    router.process(state, [_finger(pygame.MOUSEMOTION, (50, 10))])  # lifted: nothing to drag
    assert widget._scroll_offset == 2
    tap = [_finger(pygame.MOUSEBUTTONDOWN, (50, 60), button=1), _finger(pygame.MOUSEBUTTONUP, (52, 63), button=1)]
    router.process(state, tap)
    assert clicks == [1]


def test_a_list_scrolls_to_its_ends_and_keeps_the_selection_in_sight():
    widget = _list()
    widget.scroll(-3)
    assert (widget._scroll_offset, widget.selected_index) == (0, 0)
    widget.scroll(6)
    assert (widget._scroll_offset, widget.selected_index) == (6, 6)
    widget.scroll(99)
    assert (widget._scroll_offset, widget.selected_index) == (15, 15)
    widget.scroll(-13)
    assert (widget._scroll_offset, widget.selected_index) == (2, 6)
    short = _list(3)
    short.scroll(2)
    assert short._scroll_offset == 0


def test_a_tap_in_the_level_list_chooses_the_row(touch):
    levels = LevelsState()
    StateManager().set(levels)
    levels.render(pygame.Surface(SIZE))
    index, rect = levels.widget.hit_rects[1]
    router = PointerRouter()
    router.process(levels, [_finger(pygame.MOUSEBUTTONDOWN, rect.center, button=1)])
    router.process(levels, [_finger(pygame.MOUSEBUTTONUP, rect.center, button=1)])
    assert levels.widget.selected_index == index


def _tap(pos):
    return [_finger(kind, pos, button=1) for kind in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP)]


def test_a_tap_just_beside_a_row_or_the_way_back_means_it():
    levels = LevelsState()
    manager = StateManager()
    manager.set(levels)
    levels.render(pygame.Surface(SIZE))
    x, y = levels.back.rect.midtop
    manager.handle([pygame.event.Event(e.type, {"pos": e.pos, "button": 1}) for e in _tap((x, y - 10))])
    assert not levels.request_back  # the mouse is exact
    manager.handle(_tap((x, y - 40)))
    assert not levels.request_back
    manager.handle(_tap((x, y - 10)))
    assert levels.request_back


def test_the_options_fill_the_screen_as_the_page_can(touch, monkeypatch):
    asked, can = [], ["off"]
    page = SimpleNamespace(fullscreen=lambda: can[0], toggleFullscreen=lambda: asked.append(True))
    monkeypatch.setattr(web_runtime, "is_web", lambda: True)
    monkeypatch.setattr(web_runtime, "_browser_window", lambda: SimpleNamespace(__ninjaTouch=page))
    options = OptionsState()
    manager = StateManager()
    manager.set(options)
    options.render(pygame.Surface(SIZE))
    manager.handle(_tap(dict(options.widget.hit_rects)[options.FULLSCREEN_ROW].center))
    assert asked == [True] and not settings.fullscreen
    texts = {}
    for can[0] in ("off", "on", "how", ""):
        texts[can[0]] = options._option_rows()[options.FULLSCREEN_ROW]["text"]
    assert texts == {"off": "OFF", "on": "ON", "how": "HOW TO", "": "BROWSER"}


def test_a_finger_is_no_key_for_an_action(touch):
    controls = ControlsState()
    manager = StateManager()
    manager.set(controls)
    controls.render(pygame.Surface(SIZE))
    before = controls.table
    manager.handle(_tap(controls.grid.hit_rects[0][1].center))
    assert controls.dialog == "listen"
    for _ in range(30):
        controls.update(1 / 60)
    manager.handle(_tap((640, 300)))
    assert controls.dialog is None and controls.table == before


def test_a_tap_changes_the_page_of_the_controls_within_a_frame(touch):
    controls = ControlsState()
    manager = StateManager()
    manager.set(controls)
    controls.render(pygame.Surface(SIZE))
    manager.handle(_tap(controls.tabs.hit_rects[1][1].center))
    assert controls.page == "pad"


def test_a_tap_shows_the_result_at_once(touch):
    over = GameOverState(0)
    manager = StateManager()
    manager.set(over)
    over.update(1 / 60)
    manager.handle(_tap((640, 100)))
    assert not over.enter  # the thumbs may still be playing
    while not over.accepts_input:
        over.update(1 / 60)
    manager.handle(_tap((640, 100)))
    over.update(1 / 60)
    assert over.intro_done and over._leaving is None


def test_skip_leaves_the_story(touch):
    manager, after = StateManager(), State()
    scene = StoryState("opening", lambda: after)
    manager.set(scene)
    scene.render(pygame.Surface(SIZE))
    assert scene._skip.w >= 120 and scene._skip.h >= 60  # large enough for a finger
    scene.handle([_finger(pygame.MOUSEBUTTONDOWN, scene._skip.center, button=1)])
    for _ in range(FADE + 1):
        scene.update(1 / 60)
    assert manager.current is after


def test_the_end_of_a_duel_can_be_tapped(touch):
    screen = pygame.Surface(SIZE)
    duel = DuelGameState(profile=SCRIPTED_PROFILE, arena_id=0, showcase=False)
    duel.match.phase = "match_end"
    duel.match.scores[0] = 2
    duel.render(screen)
    choices = {name: rect.center for rect, name in duel._choices}
    assert list(choices) == ["rematch", "setup", "menu"]

    def tap(name):
        duel.handle([_finger(pygame.MOUSEBUTTONDOWN, choices[name], button=1)])

    tap("setup")
    assert duel.request_setup and not duel.request_menu
    tap("menu")
    assert duel.request_menu
    tap("rematch")
    assert duel.phase == "countdown" and duel.scores == [0, 0]


def test_the_duel_setup_has_a_way_back():
    setup = DuelSetupState()
    setup.render(pygame.Surface(SIZE))
    assert setup.back.rect is not None and pygame.Rect((0, 0), SIZE).contains(setup.back.rect)
