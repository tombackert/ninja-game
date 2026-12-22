"""Frame pacing at an exact frame rate, with optional VSync coupling.

`pygame.time.Clock.tick(60)` works in whole milliseconds, so it waits
17 ms (58.8 FPS) and `tick_busy_loop(60)` waits 16 ms (62.5 FPS). On a
60 Hz display either one shows a repeated or skipped frame every
0.4-0.9 s, which reads as a regular micro-stutter.

`FramePacer` instead advances a deadline by exactly 1/fps per frame. It
sleeps most of the way and spins for the last bit, because `time.sleep`
can overshoot by a fraction of a millisecond.

With VSync enabled (`vsync_lead=VSYNC_LEAD`), the caller renders first,
calls `tick()` right before `pygame.display.flip()`, and calls
`after_present()` right after `flip()`. Handing the frame to SDL a couple
of milliseconds before the 60 Hz deadline prevents tearing on every
display, avoids missed VBlanks on 59.94/60 Hz monitors, and skips the
intermediate VBlank on 120 Hz displays so the simulation still runs at
60 Hz instead of double speed.
"""

from __future__ import annotations

import time
from typing import Any, Callable

# Sleep until this much before the deadline, then spin (seconds)
SPIN_MARGIN = 0.0015
# Further behind than this (a hitch, a level load) restarts the schedule
# instead of rushing several frames out to catch up (seconds). A server
# passes a larger max_lag: its ticks are game time and must be caught up.
MAX_LAG = 0.05
# When VSync is active, hand the completed frame to SDL this much before the
# target 60 Hz deadline so texture upload + present land cleanly before VBlank
# while still skipping the intermediate 8.33 ms VBlank on 120 Hz displays.
VSYNC_LEAD = 0.0025


class FramePacer:
    def __init__(
        self,
        fps: float = 60.0,
        clock: Callable[[], float] = time.perf_counter,
        sleep: Callable[[float], None] = time.sleep,
        *,
        vsync_lead: float = 0.0,
        max_lag: float = MAX_LAG,
    ) -> None:
        self.period = 1.0 / fps
        self.max_lag = max_lag
        self._clock = clock
        self._sleep = sleep
        self._lead = 0.0
        self.set_vsync_lead(vsync_lead)
        self._deadline: float | None = None
        self._last: float | None = None
        self._needs_sync = False

    def set_vsync_lead(self, vsync_lead: float) -> None:
        """Configure the pre-VBlank lead time (0.0 when VSync is disabled)."""
        self._lead = max(0.0, min(float(vsync_lead), self.period * 0.5))

    def reset(self) -> None:
        """Restart pacing on the next frame (e.g. after a display mode switch)."""
        self._deadline = None
        self._needs_sync = False

    def skip(self, periods: int) -> None:
        """The world made up ``periods`` ticks: do not also rush out frames for them."""
        if self._deadline is not None:
            now = self._clock()
            if self._deadline < now:
                self._deadline = min(now, self._deadline + periods * self.period)

    def tick(self) -> float:
        """Wait for the next frame deadline; return seconds since the last tick."""
        now = self._clock()
        if self._deadline is None:
            self._deadline = now
            self._needs_sync = True
        else:
            self._deadline += self.period
            if now > self._deadline + self.max_lag:
                self._deadline = now
                self._needs_sync = True
            else:
                target = self._deadline - self._lead
                if target - now > SPIN_MARGIN:
                    self._sleep(target - now - SPIN_MARGIN)
                while self._clock() < target:
                    pass
        now = self._clock()
        dt = 0.0 if self._last is None else now - self._last
        self._last = now
        return dt

    def after_present(self) -> None:
        """Anchor the schedule to VBlank right after a VSync flip (on start or after a hitch)."""
        if self._needs_sync:
            now = self._clock()
            self._deadline = now
            self._last = now
            self._needs_sync = False


# Simulation ticks per drawn frame at most: full speed down to 15 FPS
MAX_TICKS = 4
# A frame longer than this (seconds) is a stall, not a slow machine: skipped
STALL_S = 0.1
# Part of a tick the count may lie off real time before it is corrected: a
# frame lasting 1.75 periods gets a second tick, normal jitter never does
EARLY = 0.25
# Forgiven per frame (part of a period), so a display at 59 or 59.94 Hz still
# gets exactly one tick per frame
FORGIVE = 0.02


class CatchUp:
    """How many 60 Hz simulation ticks the next frame needs to keep real time.

    One per frame at 60 FPS, always. When frames take longer, the time they
    ran over adds up and is made up in whole ticks, at most ``MAX_TICKS`` a
    frame and only while the ticks themselves fit into one period
    (``time_left``): a machine too slow to simulate in real time slows down
    as before instead of drawing even less.

    ``key`` says what is running (``State.catch_up_key``). None is never
    caught up; time spent while it changes (a state change, a level load, a
    pause) and the first frame after that are not made up either.
    """

    def __init__(self, fps: float = 60.0, clock: Callable[[], float] = time.perf_counter) -> None:
        self.period = 1.0 / fps
        self._clock = clock
        self._key: Any = None
        self._settling = False
        self._last = 0.0
        self._owed = 0.0  # real time minus simulated time, seconds

    def reset(self) -> None:
        """Forget the time up to the next frame (a hidden tab, a new window)."""
        self._key = None

    def begin(self, key: Any) -> int:
        """Start a frame's update; the number of ticks it should run (at least one)."""
        now = self._clock()
        elapsed, self._last = now - self._last, now
        if key is None or key != self._key or self._settling or elapsed > STALL_S:
            # After a change, the frame that follows still holds its cost
            # (the first picture of a level fills the caches)
            self._settling = key is not None and key != self._key
            self._key = key
            self._owed = self.period
            return 1
        self._owed += elapsed
        return max(1, min(MAX_TICKS, int(self._owed / self.period + EARLY)))

    def time_left(self) -> bool:
        """True while this frame's ticks have taken less than one period."""
        return self._clock() - self._last < self.period

    def end(self, ticks: int) -> None:
        """The frame ran ``ticks`` ticks."""
        owed = self._owed - ticks * self.period
        slack = FORGIVE * self.period
        owed = max(0.0, owed - slack) if owed > 0 else min(0.0, owed + slack)
        self._owed = max(-self.period, min(self.period, owed))
