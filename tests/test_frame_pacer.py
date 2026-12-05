"""FramePacer keeps an exact frame rate (no whole-millisecond rounding)."""

from scripts.frame_pacer import VSYNC_LEAD, FramePacer


class FakeTime:
    """Clock that advances on every read, and a sleep that overshoots."""

    def __init__(self, overshoot=0.0004):
        self.now = 100.0
        self.overshoot = overshoot

    def clock(self):
        self.now += 0.00001  # each read costs a little, so spinning terminates
        return self.now

    def sleep(self, s):
        self.now += s + self.overshoot


def _run(frames, work):
    t = FakeTime()
    pacer = FramePacer(60, clock=t.clock, sleep=t.sleep)
    stamps = []
    for i in range(frames):
        pacer.tick()
        stamps.append(t.now)
        t.now += work(i)
    return stamps


def test_average_rate_is_exactly_60():
    stamps = _run(601, lambda i: 0.005)
    assert abs((stamps[-1] - stamps[0]) / 600 - 1 / 60) < 1e-6


def test_each_frame_is_one_period_despite_sleep_overshoot():
    stamps = _run(120, lambda i: 0.005)
    intervals = [b - a for a, b in zip(stamps, stamps[1:])]
    assert max(abs(iv - 1 / 60) for iv in intervals) < 0.0001


def test_hitch_restarts_schedule_instead_of_rushing():
    # One 200 ms stall (e.g. a level load), then normal frames
    stamps = _run(10, lambda i: 0.2 if i == 3 else 0.005)
    after = [b - a for a, b in zip(stamps[4:], stamps[5:])]
    assert all(abs(iv - 1 / 60) < 0.0001 for iv in after)


def test_tick_returns_elapsed_seconds():
    t = FakeTime()
    pacer = FramePacer(60, clock=t.clock, sleep=t.sleep)
    assert pacer.tick() == 0.0
    dt = pacer.tick()
    assert abs(dt - 1 / 60) < 0.0001


def _run_vsync(display_hz, frames, work, init_phase=0.0):
    """Simulate render -> tick() -> vsync flip -> after_present() on a display."""
    t = FakeTime()
    t.now = 100.0 + init_phase
    vperiod = 1.0 / display_hz
    pacer = FramePacer(60, clock=t.clock, sleep=t.sleep, vsync_lead=VSYNC_LEAD)
    flips = []
    for i in range(frames):
        t.now += work(i)
        pacer.tick()
        t.now += 0.0009  # texture upload / present overhead
        t.now = (int(t.now / vperiod) + 1) * vperiod  # block until next VBlank
        pacer.after_present()
        flips.append(t.now)
    return flips


def test_vsync_pacing_locks_to_60hz_and_59_94hz_without_missed_vblanks():
    for hz in (59.94, 60.0):
        for phase in (0.0, 0.004, 0.011, 0.015):
            flips = _run_vsync(hz, 240, lambda i: 0.011 if i % 40 == 20 else 0.005, init_phase=phase)
            intervals = [b - a for a, b in zip(flips[1:], flips[2:])]
            assert all(abs(iv - 1 / hz) < 1e-6 for iv in intervals), (hz, phase, max(intervals))


def test_vsync_pacing_caps_120hz_display_at_60_fps():
    for phase in (0.0, 0.003, 0.007):
        flips = _run_vsync(120.0, 240, lambda i: 0.012 if i % 40 == 20 else 0.005, init_phase=phase)
        intervals = [b - a for a, b in zip(flips[1:], flips[2:])]
        # Every frame spans exactly 2 VBlanks (1/60 s), even on 12 ms render spikes
        assert all(abs(iv - 1 / 60) < 1e-6 for iv in intervals), (phase, min(intervals), max(intervals))


def test_vsync_pacing_reanchors_after_hitch_and_reset():
    flips = _run_vsync(60.0, 40, lambda i: 0.2 if i == 10 else 0.005)
    after = [b - a for a, b in zip(flips[12:], flips[13:])]
    assert all(abs(iv - 1 / 60) < 1e-6 for iv in after)

    t = FakeTime()
    pacer = FramePacer(60, clock=t.clock, sleep=t.sleep, vsync_lead=VSYNC_LEAD)
    pacer.tick()
    pacer.after_present()
    pacer.reset()
    assert pacer._deadline is None
    assert pacer._needs_sync is False


def test_max_lag_catches_up_missed_ticks():
    # A server pacer: a 100 ms stall (macOS throttling) is caught up at once,
    # so 1 s still holds 60 ticks instead of dropping the stalled time
    t = FakeTime()
    pacer = FramePacer(60, clock=t.clock, sleep=t.sleep, max_lag=1.0)
    pacer.tick()
    start = t.now
    for i in range(60):
        if i == 10:
            t.now += 0.1
        pacer.tick()
        t.now += 0.001
    assert t.now - start < 1.0 + 0.01
