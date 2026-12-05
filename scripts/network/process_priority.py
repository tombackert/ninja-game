"""Keep the hosted server out of macOS background throttling.

macOS can put a process in the "darwin background" state (App Nap, a
windowless process of an app bundle, ``taskpolicy -b``). Its timers then
fire only about every 100 ms and it runs on the efficiency cores: the
server made ~30 instead of 60 ticks a second, its world ran at half speed
and every player's own ninja snapped back to where the server had it.

``leave_background()`` checks the state and lifts it (for the process and
the calling thread, the server's tick loop); the server calls it
every second because the system can put the process back at any time. A
process may always lift its own background state, no permission needed.
Elsewhere it does nothing.
"""

from __future__ import annotations

import ctypes
import sys

# <sys/resource.h>: the darwin background state of the calling thread / process
PRIO_DARWIN_THREAD = 3
PRIO_DARWIN_PROCESS = 4

_libc = None


def _load_libc():
    global _libc
    if _libc is None:
        _libc = ctypes.CDLL(None, use_errno=True)
    return _libc


def leave_background() -> bool:
    """Lift macOS background throttling of this process; True if it was throttled."""
    if sys.platform != "darwin":
        return False
    try:
        libc = _load_libc()
        if libc.getpriority(PRIO_DARWIN_PROCESS, 0) <= 0 and libc.getpriority(PRIO_DARWIN_THREAD, 0) <= 0:
            return False
        libc.setpriority(PRIO_DARWIN_PROCESS, 0, 0)
        # The main thread keeps a background state of its own (its timers
        # still fire ~2 ms late with only the process lifted)
        libc.setpriority(PRIO_DARWIN_THREAD, 0, 0)
        return True
    except (OSError, AttributeError):
        return False
