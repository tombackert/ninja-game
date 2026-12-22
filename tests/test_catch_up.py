"""Slow frames run several simulation ticks, so the world keeps real time."""

import random

import pygame
import pytest

import app
from scripts import replay
from scripts.frame_pacer import MAX_TICKS, CatchUp, FramePacer
from scripts.input_router import InputRouter
from scripts.rng_service import RNGService
from scripts.settings import settings
from scripts.state_manager import GameState, MenuState, PauseState, StateManager

P = 1 / 60


class Time:
    def __init__(self):
        self.now = 50.0

    def clock(self):
        return self.now


def ticks_per_frame(frames, key="level", tick_cost=0.0):
    """Ticks run in each frame, for a list of frame lengths in seconds."""
    t = Time()
    catch_up = CatchUp(clock=t.clock)
    for _ in range(3):  # past the start of the level
        catch_up.begin(key)
        catch_up.end(1)
        t.now += P
    out = []
    for length in frames:
        start = t.now
        due = catch_up.begin(key)
        n = 1
        t.now += tick_cost
        while n < due and catch_up.time_left():
            t.now += tick_cost
            n += 1
        catch_up.end(n)
        out.append(n)
        t.now = max(t.now, start + length)
    return out


class TestCatchUp:
    @pytest.mark.parametrize("hz", [59.0, 59.94, 60.0, 60.5])
    def test_one_tick_per_frame_at_60(self, hz):
        assert set(ticks_per_frame([1 / hz] * 20_000)) == {1}

    def test_jitter_at_60_never_adds_a_tick(self):
        rnd = random.Random(3)
        ends = [n * P + rnd.uniform(-0.005, 0.005) for n in range(20_000)]
        assert set(ticks_per_frame([b - a for a, b in zip(ends, ends[1:])])) == {1}

    @pytest.mark.parametrize("fps", [55, 50, 45, 40, 30, 25, 20, 16])
    def test_slow_frames_keep_real_time(self, fps):
        frames = [1 / fps] * (fps * 20)
        assert sum(ticks_per_frame(frames)) / (20 * 60) == pytest.approx(1.0, abs=0.025)

    def test_one_missed_refresh_is_made_up_once(self):
        assert ticks_per_frame([P, 2 * P, P, P, P]) == [1, 1, 2, 1, 1]

    def test_bounded_and_no_rush_afterwards(self):
        assert ticks_per_frame([0.095] * 3 + [P] * 5) == [1, MAX_TICKS, MAX_TICKS, MAX_TICKS, 1 + 1, 1, 1, 1]

    def test_a_stall_is_not_made_up(self):
        assert ticks_per_frame([P, 0.5, P, P]) == [1, 1, 1, 1]

    def test_ticks_too_slow_for_real_time_are_not_added(self):
        assert set(ticks_per_frame([0.05] * 50, tick_cost=0.02)) == {1}

    def test_menus_are_never_caught_up(self):
        assert set(ticks_per_frame([0.05] * 50, key=None)) == {1}

    def test_time_around_a_change_is_not_made_up(self):
        t = Time()
        catch_up = CatchUp(clock=t.clock)
        due = []
        # a level load and its first picture (0.09 s each), then slow frames
        for key, length in [("a", P), ("a", 0.09), ("b", 0.09), ("b", 0.034), ("b", 0.034), ("b", P)]:
            n = catch_up.begin(key)
            catch_up.end(n)
            due.append(n)
            t.now += length
        assert due == [1, 1, 1, 1, 2, 2]

    def test_reset_forgets_the_time(self):
        t = Time()
        catch_up = CatchUp(clock=t.clock)
        for _ in range(5):
            catch_up.end(catch_up.begin("a"))
            t.now += P
        t.now += 0.05
        catch_up.reset()
        assert catch_up.begin("a") == 1

    def test_pacer_does_not_rush_frames_for_ticks_made_up(self):
        t = Time()

        def clock():
            t.now += 1e-5
            return t.now

        def sleep(s):
            t.now += s

        pacer = FramePacer(60, clock=clock, sleep=sleep)
        pacer.tick()
        t.now += 2 * P + 0.004
        pacer.tick()
        pacer.skip(1)
        t.now += 0.002
        before = t.now
        pacer.tick()
        assert t.now - before > 0.008  # waits for the next refresh, not for the missed one
        pacer.skip(5)  # on time: nothing to skip
        before = t.now
        pacer.tick()
        assert t.now - before == pytest.approx(P, abs=0.001)


# --- the real loop's update on the real game -------------------------------

KEYS = {  # tick: (event type, key)
    20: (pygame.KEYDOWN, pygame.K_RIGHT),
    45: (pygame.KEYDOWN, pygame.K_UP),
    47: (pygame.KEYUP, pygame.K_UP),
    70: (pygame.KEYDOWN, pygame.K_SPACE),
    100: (pygame.KEYDOWN, pygame.K_UP),
    130: (pygame.KEYUP, pygame.K_RIGHT),
    131: (pygame.KEYDOWN, pygame.K_LEFT),
    160: (pygame.KEYDOWN, pygame.K_UP),
    170: (pygame.KEYDOWN, pygame.K_x),
}


@pytest.fixture
def game_env(tmp_path, monkeypatch):
    pygame.init()
    screen = pygame.display.set_mode((1280, 720))
    init = replay.ReplayManager.__init__
    monkeypatch.setattr(replay.ReplayManager, "__init__", lambda self, game, d=None: init(self, game, str(tmp_path)))
    monkeypatch.setattr(type(settings), "flush", lambda self: None)
    monkeypatch.setattr(settings, "_ghost_enabled", True)
    return screen


def play(screen, groups, ghost=None):
    """Play KEYS with ``groups`` ticks per drawn frame; what was simulated and recorded."""
    RNGService.get().seed(7)
    random.seed(7)
    sm, router, t = StateManager(), InputRouter(), Time()
    sm.set(GameState(level=2))
    game = sm.current.game
    if ghost is not None:
        game.replay.ghost = replay.ReplayGhost(game, ghost)
    catch_up = CatchUp(clock=t.clock)
    jumps = []
    monkey = game.audio.play
    game.audio.play = lambda name, *a, **k: jumps.append((game.tick, name)) or monkey(name, *a, **k)
    states, tick = [], 0
    try:
        for want in groups:
            events = [pygame.event.Event(*(KEYS[tick][0], {"key": KEYS[tick][1]}))] if tick in KEYS else []
            sm.handle_actions(router.process(events, "GameState"))
            sm.handle(events)
            catch_up._owed = want * P  # the frame before took this long
            monkey_begin = catch_up.begin
            catch_up.begin = lambda key: want
            catch_up._last = t.now
            assert app._update(sm, catch_up, P) == want
            catch_up.begin = monkey_begin
            tick += want
            sm.render(screen)
            p = game.player
            g = game.replay.ghost
            states.append((tick, tuple(p.pos), tuple(p.velocity), p.lives, tuple(g.entity.pos) if g else None))
    finally:
        game.audio.play = monkey
    data = game.replay.recording.data
    return {
        "states": {s[0]: s[1:] for s in states},
        "inputs": data.inputs,
        "frames": data.duration_frames,
        "snapshots": data.snapshots,
        "rng": RNGService.get().get_state(),
        "time": game.timer.elapsed_time,
        "scroll": tuple(game.scroll),
        "sounds": jumps,
        "data": data,
    }


def grouped(total, rnd):
    """Random frame sizes that put every key event on a frame's first tick."""
    out, tick = [], 0
    while tick < total:
        stop = min([k for k in KEYS if k > tick] + [total])
        n = min(rnd.randint(1, MAX_TICKS), stop - tick)
        out.append(n)
        tick += n
    return out


def test_grouped_ticks_simulate_and_record_the_same(game_env):
    ghost = play(game_env, [1] * 240)["data"]
    each = play(game_env, [1] * 240, ghost)
    many = play(game_env, grouped(240, random.Random(1)), ghost)
    assert len(many["states"]) < 150
    for tick, state in many["states"].items():
        assert state == each["states"][tick], tick
    for part in ("inputs", "frames", "snapshots", "rng", "time", "scroll", "sounds"):
        assert many[part] == each[part], part
    assert each["states"][240][0] != each["states"][19][0]  # it did move


def test_a_key_press_acts_once_in_a_slow_frame(game_env):
    run = play(game_env, grouped(100, random.Random(2)))
    pressed = [e for e in run["inputs"] if "jump" in e["inputs"]]
    assert [e["tick"] for e in pressed] == [45]


def test_hit_stop_ends_after_the_same_ticks(game_env):
    held = []
    for size in (1, 3):
        sm, catch_up = StateManager(), CatchUp(clock=Time().clock)
        sm.set(GameState(level=2))
        game = sm.current.game
        app._update(sm, catch_up, P)
        game.hitstop = 5
        # a jump pressed while the picture holds waits for the end of the hold
        sm.handle_actions(["jump"])
        sm.handle([pygame.event.Event(pygame.KEYDOWN, {"key": pygame.K_UP})])
        catch_up.begin = lambda key, n=size: n
        for frame in range(12 // size):
            if frame:
                sm.handle_actions([])
                sm.handle([])
            catch_up._last = catch_up._clock()
            app._update(sm, catch_up, P)
        held.append((game.tick, list(game.player.pos), game.replay.recording.data.inputs))
    assert held[0] == held[1]
    assert held[0][0] == 1 + 12 - 5


def test_only_the_running_level_is_caught_up(game_env):
    sm = StateManager()
    sm.set(MenuState())
    assert sm.current.catch_up_key is None
    sm.set(GameState(level=2))
    game_state = sm.current
    key = game_state.catch_up_key
    assert key is not None and key == game_state.catch_up_key
    game_state.game.load_level(2, 3, respawn=True)
    assert game_state.catch_up_key != key
    sm.push(PauseState())
    assert sm.current.catch_up_key is None


def test_ticks_stop_at_a_level_load(game_env):
    sm, catch_up = StateManager(), CatchUp(clock=Time().clock)
    sm.set(GameState(level=2))
    game = sm.current.game
    game.dead = 1000  # the next update respawns
    catch_up.begin = lambda key: MAX_TICKS
    catch_up._last = catch_up._clock()
    assert app._update(sm, catch_up, P) == 1
