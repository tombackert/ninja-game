"""The verdict of the online test (tools/mp_e2e.py): what counts as a different
world. The session itself runs in CI (`tools/ci.sh online`)."""

from __future__ import annotations

from tools.mp_e2e import LASTS, MARGIN, NEAR_PX, differences

LEVEL, ROUND = 23, 1
BLOCK = "crumble at 21;15"


def _worlds(clocks, state, delay: int = 0) -> dict:
    """What was noted at each of these ticks: `state(clock)`."""
    return {(LEVEL, ROUND): {clock: {"since": clock - delay, "state": state(clock)} for clock in clocks}}


def _gone(start: int, end: int = 10_000):
    return lambda clock: {BLOCK: "gone"} if start <= clock < end else {}


SERVER = _worlds(range(1000), _gone(500, 700))


def test_a_player_may_see_a_change_a_moment_later_or_earlier():
    for early in (-MARGIN, 0, MARGIN):
        assert differences(SERVER, _worlds(range(0, 1000, 6), _gone(500 + early, 700 + early))) == []


def test_a_change_never_seen_or_seen_alone_is_reported_with_its_ticks():
    (missed,) = differences(SERVER, _worlds(range(0, 1000, 6), lambda clock: {}))
    assert missed == f"level 23, {BLOCK}: None instead of gone from tick 510 to 684"
    (alone,) = differences(_worlds(range(1000), lambda clock: {}), _worlds(range(0, 100, 5), _gone(0)))
    assert alone == f"level 23, {BLOCK}: gone instead of None from tick 0 to 95"


def test_a_wrong_guess_that_is_soon_put_right_is_no_difference():
    late = MARGIN + LASTS
    assert differences(SERVER, _worlds(range(0, 1000, 6), _gone(500, 700 + late))) == []
    assert differences(SERVER, _worlds(range(0, 1000, 6), _gone(500, 700 + late + 12)))


def test_a_player_whose_connection_stalls_is_compared_with_what_they_last_heard():
    stalled = _worlds(range(500, 600), lambda clock: {}, delay=100)
    assert differences(SERVER, stalled) == []


def test_positions_may_be_a_step_apart():
    def runner(x: float):
        return lambda clock: {"player 1": {"x": x, "y": 0.0}}

    server = _worlds(range(100), runner(50.0))
    assert differences(server, _worlds(range(100), runner(50.0 + NEAR_PX))) == []
    assert differences(server, _worlds(range(100), runner(51.0 + NEAR_PX)))


def test_moments_the_server_never_had_are_not_compared():
    assert differences(SERVER, _worlds(range(1000 + MARGIN, 1100), _gone(0))) == []
    assert (
        differences(SERVER, {(LEVEL, ROUND + 1): {clock: {"since": clock, "state": {}} for clock in range(600)}}) == []
    )
