"""The co-op bubble (scripts/bubble.py): a fallen player floats back to the team."""

import math
import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"
os.environ["NINJA_GAME_TESTING"] = "1"

import pygame  # noqa: E402
import pytest  # noqa: E402

from scripts import bubble  # noqa: E402
from scripts.checkpoints import HOISTED  # noqa: E402
from scripts.hints import active_hint  # noqa: E402
from scripts.network import codec  # noqa: E402
from scripts.network.delta import apply_delta, compute_delta  # noqa: E402
from scripts.network.headless_game import MODE_COOP, MODE_RACE, HeadlessGame  # noqa: E402
from scripts.snapshot import SimulationSnapshot, SnapshotService  # noqa: E402
import test_mp_ux_sync as _ux  # noqa: E402


@pytest.fixture(autouse=True)
def init_pygame():
    pygame.init()
    yield


def _team(n=2, mode=MODE_COOP) -> HeadlessGame:
    """`n` players standing in level 0, without enemies, in the middle of a round."""
    hg = HeadlessGame(level=0, mode=mode)
    hg.enemies = []
    for i in range(1, n + 1):
        hg.add_player(i)
    hg.phase = "playing"
    for _ in range(30):
        hg.simulate_tick()
    return hg


def _fall(hg, player) -> None:
    player.pos = [player.pos[0], hg.tilemap.kill_line() + 5.0]
    player.air_time = 10
    hg.simulate_tick()


def _until(hg, cond, limit=1200) -> int:
    for i in range(limit):
        if cond():
            return i
        hg.simulate_tick()
    raise AssertionError("never happened")


def test_a_fallen_player_goes_into_a_bubble():
    hg = _team()
    a, b = hg.players
    a.grant_run_weapon("Gun")
    lives = a.lives
    _fall(hg, a)
    assert a.bubble and not b.bubble
    assert a.lives == lives - 1 and a.mp_lost_life and a.run_weapon == "Default"


@pytest.mark.parametrize("away", [(6000, 40), (-6000, 40), (30, 2500), (900, -900)])
def test_the_bubble_comes_in_from_the_edge_of_the_teammates_screen(away):
    hg = _team()
    a, b = hg.players
    a.pos = [b.pos[0] + away[0], b.pos[1] + away[1]]
    bubble.enter(a)
    hg.simulate_tick()
    off = [abs(a.pos[i] - b.pos[i]) for i in (0, 1)]
    assert off[0] <= bubble.WIDE[0] + 1 and off[1] <= bubble.WIDE[1] + 1
    assert off[0] >= 320 or off[1] >= 180  # just outside of the widest picture
    assert all(abs(a.pos[i] - b.pos[i] - away[i]) < 4 for i in (0, 1) if abs(away[i]) < 100)


def test_a_bubble_that_forms_in_the_picture_starts_right_there():
    hg = _team()
    a, b = hg.players
    a.pos = [b.pos[0] + 120, b.pos[1] - 60]
    bubble.enter(a)
    hg.simulate_tick()
    assert math.hypot(a.pos[0] - b.pos[0] - 120, a.pos[1] - b.pos[1] + 60) < 2


def test_the_bubble_floats_slowly_and_waits_over_the_teammates_head():
    hg = _team()
    a, b = hg.players
    _fall(hg, a)
    a.pos = [b.pos[0] + 700, b.pos[1] + 20]
    steps, ticks = [], 0
    while abs(a.pos[0] - b.pos[0]) > 6:
        x, y = a.pos
        hg.simulate_tick()
        if abs(x - b.pos[0]) < bubble.CLOSE[0] - 30:
            steps.append(math.hypot(a.pos[0] - x, a.pos[1] - y))
        ticks += 1
    assert max(steps) < 1.3 * bubble.SPEED  # no rush at any point of the picture
    assert 240 < ticks < 480  # four to eight seconds
    for _ in range(120):
        hg.simulate_tick()
    assert a.bubble  # nobody touched it
    assert abs(a.pos[0] - b.pos[0]) < 4 and abs(b.pos[1] - bubble.HOVER - a.pos[1]) < 4


@pytest.mark.parametrize("x", range(120, 185, 5))
def test_a_jump_reaches_the_bubble_under_any_ceiling(x):
    """Level 2 starts under a rock that hangs over half of the first island."""
    hg = HeadlessGame(level=2, mode=MODE_COOP)
    hg.enemies = []
    a, b = hg.add_player(1), hg.add_player(2)
    hg.phase = "playing"
    b.pos = [float(x), 120.0]
    for _ in range(40):
        hg.simulate_tick()
    _press_bubble(hg, a)
    for _ in range(240):
        hg.simulate_tick()
    hg._pending_steps[b.id] = [((0, 0), ["jump"])]
    _until(hg, lambda: not a.bubble, 60)


def test_in_a_narrow_tunnel_the_bubble_comes_down_to_the_teammate():
    class Rock:
        def __init__(self, top):
            self.top = top

        def solid_check(self, pos):
            return pos[1] < self.top

    hg = _team()
    b = hg.players[1]
    top = b.rect().top
    assert bubble.hover(b, Rock(top - 200)) == bubble.HOVER
    assert bubble.hover(b, Rock(top - 1)) == 0
    assert bubble.hover(b, Rock(top - 20)) <= 20


def test_the_bubble_is_never_left_behind_a_running_teammate():
    hg = _team()
    a, b = hg.players
    _fall(hg, a)
    for _ in range(300):
        b.pos = [b.pos[0] + 2, b.pos[1]]
        hg.simulate_tick()
        assert abs(a.pos[0] - b.pos[0]) <= bubble.WIDE[0] + 4


def test_no_step_of_the_bubble_looks_like_a_teleport():
    from scripts.multiplayer_state import REMOTE_TELEPORT_SNAP_PX

    hg = _team()
    a, b = hg.players
    _fall(hg, a)
    a.pos = [b.pos[0] + 6000, b.pos[1]]
    hg.simulate_tick()  # to the edge of the picture
    longest = 0.0
    for _ in range(600):
        x, y = a.pos
        hg.simulate_tick()
        longest = max(longest, math.hypot(a.pos[0] - x, a.pos[1] - y))
    assert longest * 4 < REMOTE_TELEPORT_SNAP_PX


def test_a_jump_press_brings_the_bubble_down_to_the_teammate_who_pops_it():
    hg = _team()
    a, b = hg.players
    _fall(hg, a)
    a.pos = [b.pos[0], b.pos[1] - bubble.HOVER]
    for _ in range(bubble.MIN_FRAMES + 30):
        hg.simulate_tick()
    assert a.bubble
    for _ in range(120):
        hg._pending_steps[a.id] = [((0, 0), ["jump"])]
        hg.simulate_tick()
        if not a.bubble:
            break
    assert not a.bubble
    assert math.hypot(a.pos[0] - b.pos[0], a.pos[1] - b.pos[1]) < bubble.HOVER - 10  # came down to them
    assert a.invulnerable >= bubble.GRACE - 2


def test_a_popped_player_never_ends_up_inside_rock():
    hg = _team()
    a, b = hg.players
    a.pos = [b.pos[0], b.pos[1] - 8]
    assert bubble.landing(a, b, hg.tilemap) == a.pos  # free: goes on right there
    a.pos = [b.pos[0], b.pos[1] + 12]  # halfway in the ground
    assert bubble.landing(a, b, hg.tilemap) == b.pos


def test_a_fresh_bubble_does_not_pop_at_once():
    hg = _team()
    a, b = hg.players
    _fall(hg, a)
    a.pos = list(b.pos)
    for _ in range(bubble.MIN_FRAMES - 3):
        a.pos = list(b.pos)
        hg.simulate_tick()
        assert a.bubble
    a.pos = list(b.pos)
    assert _until(hg, lambda: not a.bubble, 10) <= 4


def test_a_teammate_can_jump_into_the_waiting_bubble():
    hg = _team()
    a, b = hg.players
    _fall(hg, a)
    a.pos = [b.pos[0], b.pos[1] - bubble.HOVER]
    for _ in range(120):
        hg.simulate_tick()
    assert a.bubble
    hg._pending_steps[b.id] = [((0, 0), ["jump"])]
    assert _until(hg, lambda: not a.bubble, 60) > 0


def test_when_the_last_one_falls_the_team_starts_again_from_the_checkpoint():
    hg = _team(3)
    a, b, c = hg.players
    for p in hg.players:
        p.respawn_pos = [p.pos[0], p.pos[1]]
    _fall(hg, a)
    _fall(hg, b)
    assert a.bubble and b.bubble
    _fall(hg, c)
    for p in hg.players:
        assert not p.bubble
        assert math.hypot(p.pos[0] - p.respawn_pos[0], p.pos[1] - p.respawn_pos[1]) < 8


@pytest.mark.parametrize("how", ["finishes", "leaves"])
def test_without_the_last_teammate_the_bubble_opens_at_the_checkpoint(how):
    hg = _team()
    a, b = hg.players
    _fall(hg, a)
    assert a.bubble
    if how == "finishes":
        hg.finished_players.append(b.id)
    else:
        hg.remove_player(b.id)
    hg.simulate_tick()
    assert not a.bubble
    assert math.hypot(a.pos[0] - a.respawn_pos[0], a.pos[1] - a.respawn_pos[1]) < 8


def test_alone_or_in_a_race_there_is_no_bubble():
    for hg in (_team(1), _team(2, MODE_RACE)):
        a = hg.players[0]
        _fall(hg, a)
        assert not a.bubble and a.pos[1] < hg.tilemap.kill_line() - 32


def test_the_last_life_lost_floats_too_and_comes_back_with_full_lives():
    hg = _team()
    a = hg.players[0]
    a.lives = 1
    _fall(hg, a)
    assert a.bubble and a.lives == hg.start_lives_for(a)


def test_a_bubble_touches_neither_flag_nor_banner_nor_coins():
    hg = _team()
    a, b = hg.players
    _fall(hg, a)
    flag = hg.flags[0]
    coins = a.mp_coins
    a.pos = [float(flag.x), float(flag.y)]
    hg.simulate_tick()
    assert a.bubble and a.id not in hg.finished_players
    for cp in hg.checkpoints:
        a.pos = [float(cp.rect.x), float(cp.rect.y)]
        hg.simulate_tick()
        assert cp.tile["variant"] != HOISTED
    for x, y in [(t.pos[0], t.pos[1]) for t in list(getattr(hg, "coins", []))[:5]]:
        a.pos = [float(x), float(y)]
        hg.simulate_tick()
    assert a.mp_coins == coins


def test_a_banner_moves_the_respawn_point_of_the_whole_team():
    hg = _team()
    a, b = hg.players
    cp = hg.checkpoints[0]
    _fall(hg, a)
    b.pos = [float(cp.respawn[0]), float(cp.respawn[1])]
    hg.simulate_tick()
    assert a.respawn_pos == b.respawn_pos == list(cp.respawn)
    race = _team(2, MODE_RACE)
    a, b = race.players
    b.pos = [float(cp.respawn[0]), float(cp.respawn[1])]
    race.simulate_tick()
    assert b.respawn_pos == list(cp.respawn) != a.respawn_pos


def _press_bubble(hg, player, steps=1) -> None:
    hg._pending_steps[player.id] = [((0, 0), [])] * (steps - 1) + [((0, 0), ["bubble"])]
    hg.simulate_tick()


@pytest.mark.parametrize("steps", [1, 3])  # the action may come with a later input of the tick
def test_the_bubble_key_floats_to_the_team_and_costs_nothing(steps):
    hg = _team()
    a, b = hg.players
    a.grant_run_weapon("Gun")
    lives = a.lives
    _press_bubble(hg, a, steps)
    assert a.bubble and a.lives == lives and not getattr(a, "mp_lost_life", False)
    assert a.run_weapon == "Gun"
    for _ in range(bubble.MIN_FRAMES + 60):
        hg.simulate_tick()
    hg._pending_steps[b.id] = [((0, 0), ["jump"])]
    _until(hg, lambda: not a.bubble, 60)
    assert a.run_weapon == "Gun" and a.lives == lives


def test_the_bubble_key_saves_a_player_out_of_a_fall():
    hg = _team()
    a, b = hg.players
    lives = a.lives
    a.pos = [b.pos[0] - 200, hg.tilemap.kill_line() - 60.0]
    a.velocity = [0, 5]
    _press_bubble(hg, a)
    for _ in range(120):
        hg.simulate_tick()
    assert a.lives == lives and a.pos[1] < hg.tilemap.kill_line() - 60


def test_the_last_one_on_their_feet_cannot_go_into_a_bubble():
    hg = _team()
    a, b = hg.players
    _press_bubble(hg, a)
    _press_bubble(hg, b)
    assert a.bubble and not b.bubble
    done = _team()
    done.finished_players.append(done.players[1].id)
    _press_bubble(done, done.players[0])
    assert not done.players[0].bubble


def test_the_bubble_key_does_nothing_in_a_race_or_alone():
    for hg in (_team(1), _team(2, MODE_RACE)):
        _press_bubble(hg, hg.players[0])
        assert not hg.players[0].bubble


def test_a_new_round_starts_without_bubbles():
    hg = _team()
    _fall(hg, hg.players[0])
    hg._reset_players_to_spawn()
    assert not any(p.bubble for p in hg.players)


def test_the_bubble_travels_in_snapshots_and_deltas():
    hg = _team()
    before = SnapshotService.capture(hg)
    _fall(hg, hg.players[0])
    after = SnapshotService.capture(hg)
    assert [p.bubble for p in before.players] == [False, False]
    assert [p.bubble for p in after.players] == [True, False]
    delta = compute_delta(before, after)
    assert [p.bubble for p in apply_delta(before, delta).players] == [True, False]
    assert isinstance(after, SimulationSnapshot)
    assert "bubble" in codec._INTERN_STRINGS


# --- client --------------------------------------------------------------------


def _snap(player, **changes):
    from scripts.snapshot import EntitySnapshot

    fields = dict(
        type="player", id=player.id, pos=list(player.pos), velocity=[0, 0], flip=False, action="idle", lives=2
    )
    fields.update(changes)
    return EntitySnapshot(**fields)


def _apply(st, player, tick, **changes):
    snap = _snap(player, **changes)
    if snap.bubble or player.bubble is True:
        st._sync_own_bubble(player, snap, tick, 0)
    return snap


def test_the_own_player_goes_into_the_bubble_and_out_again():
    st, g, audio, local = _ux._make_mp_state(0)
    st._mode = "coop"
    _apply(st, local, 11, bubble=True, pos=[120.0, 300.0])
    assert local.bubble and local.pos == [120.0, 300.0]
    assert ("death" in [n for n, _ in audio.played]) and st._predicted_states == {}
    assert active_hint(g.tilemap, local) == "hint.bubble"
    _apply(st, local, 12, bubble=True, pos=[126.0, 295.0])
    assert local.pos == [120.0, 300.0]  # the interpolation moves it there
    _apply(st, local, 13, bubble=False, pos=[130.0, 290.0], invulnerable=60)
    assert not local.bubble and local.pop_fx == bubble.POP_FRAMES
    assert "splash" in [n for n, _ in audio.played] and "hit" not in [n for n, _ in audio.played]
    assert active_hint(g.tilemap, local) != "hint.bubble"


def test_a_teammates_bubble_forms_and_pops_when_the_picture_gets_there():
    st, g, audio, local = _ux._make_mp_state(0)
    mate = _ux.MPPlayer(g, [110.0, 100.0], (8, 15), 2, lives=3, respawn_pos=[110.0, 100.0])
    g.players.append(mate)
    st._sync_interpolated_visuals(mate, _snap(mate, bubble=True, lives=2))
    assert mate.bubble and [n for n, _ in audio.played] == ["death"]
    st._sync_interpolated_visuals(mate, _snap(mate, bubble=False, invulnerable=60))
    assert not mate.bubble and mate.pop_fx == bubble.POP_FRAMES
    assert [n for n, _ in audio.played] == ["death", "splash"]
    mate.pop_fx = 0
    st._sync_interpolated_visuals(mate, _snap(mate, bubble=True))
    st._sync_interpolated_visuals(mate, _snap(mate, bubble=False))
    assert mate.pop_fx == 0  # back at the checkpoint: nothing popped


@pytest.mark.parametrize("mode", ["coop", "race"])
def test_a_teammates_banner_is_hoisted_for_the_own_player_only_in_coop(mode):
    from scripts.checkpoints import Checkpoint

    st, g, audio, local = _ux._make_mp_state(0)
    st._mode = mode
    mate = _ux.MPPlayer(g, [200.0, 100.0], (8, 15), 2, lives=3, respawn_pos=[0.0, 0.0])
    g.players.append(mate)
    tile = {"type": "checkpoint", "variant": 0, "pos": [200, 90]}
    g.checkpoints = [Checkpoint(tile=tile, rect=pygame.Rect(200, 90, 16, 32), respawn=(200, 106))]
    st._hoist_team_checkpoints()
    st._hoist_team_checkpoints()  # once is enough
    chimes = [n for n, _ in audio.played].count("checkpoint")
    if mode == "coop":
        assert tile["variant"] == HOISTED and chimes == 1 and local.respawn_pos == [200, 106]
    else:
        assert tile["variant"] != HOISTED and chimes == 0


def test_going_into_a_bubble_by_choice_sounds_like_no_death():
    st, g, audio, local = _ux._make_mp_state(0)
    _apply(st, local, 11, bubble=True, lives=local.lives)
    assert local.bubble and [n for n, _ in audio.played] == ["swim"] and g.screenshake == 0


@pytest.mark.parametrize("mode", ["coop", "race"])
def test_the_bubble_key_is_sent_in_coop_only(mode):
    from scripts import bindings
    from scripts.input_router import InputRouter
    from scripts.settings import settings

    st, *_ = _ux._make_mp_state(0)
    st._mode = mode
    key = bindings.key_for("bubble")
    assert key in settings.key_bindings["GameState"]["bubble"]
    press = pygame.event.Event(pygame.KEYDOWN, {"key": key})
    st.handle_actions(InputRouter().process([press, press], "MultiplayerGameState"))
    assert st._action_buffer == (["bubble"] if mode == "coop" else [])


def test_the_bubble_action_travels_as_one_byte():
    assert "bubble" in codec._ACTION_NAMES


def test_in_a_bubble_the_camera_stays_with_the_teammate():
    st, g, audio, local = _ux._make_mp_state(0)
    mate = _ux.MPPlayer(g, [900.0, 100.0], (8, 15), 2, lives=3, respawn_pos=[0.0, 0.0])
    g.players.append(mate)
    g.snap_camera()
    local.bubble = True
    st._aim_camera()
    middle = (g.scroll[0] + g.view_w / 2, g.scroll[1] + g.view_h / 2)
    assert g.camera_target is mate and middle == mate.rect().center  # far away: at once
    local.bubble = False
    st._aim_camera()
    assert g.camera_target is None
    assert abs(g.scroll[0] + g.view_w / 2 - local.rect().centerx) < 1


def test_the_bubble_is_drawn_around_the_ninja_and_bursts():
    st, g, audio, local = _ux._make_mp_state(0)

    def drawn():
        surf = pygame.Surface((80, 80), pygame.SRCALPHA)
        local.render(surf, offset=(local.pos[0] - 36, local.pos[1] - 32))
        return surf.get_bounding_rect()

    bare = drawn()
    local.bubble = True
    ball = drawn()
    assert ball.w >= 2 * bubble.RADIUS > bare.w and ball.contains(bare)
    local.bubble, local.pop_fx = False, bubble.POP_FRAMES // 2
    assert drawn().w > bare.w
    local.pop_fx = 0
    assert drawn() == bare
