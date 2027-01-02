"""Python code of the level tools that is compiled while it runs.

The planner plays the physics replica (tools/worlds/physics.py) some hundred thousand times
for one level, which takes the Python interpreter most of a minute. `compiled` marks the
functions this time goes into: Numba translates them to machine code from their Python
source the first time they are called, and they do the same thing many times as fast. There
is no second version of anything: the Python code is the only one, to read and to change.

What was compiled is kept under out/compiled/ until one of SOURCES changes, so the ten to
twenty seconds this takes come only once. Without Numba (requirements.txt has it) or with
NUMBA_DISABLE_JIT=1 the same functions run in the interpreter, slowly.

A function that is compiled takes numbers, tuples and arrays (`physics.Ground`), and every
name keeps its type: a speed is 0.0 and not 0.
"""

from __future__ import annotations

import hashlib
import os
import sys
from typing import Any, Callable, TypeVar

_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
# What the compiled functions are made of (Numba itself only looks at the file each is in)
SOURCES = (
    *("tools/worlds/physics.py", "tools/worlds/planner.py", "tools/gold_runs.py"),
    *("scripts/constants.py", "scripts/hazards.py", "scripts/tilemap.py", "scripts/wall_kick.py"),
)
F = TypeVar("F", bound=Callable[..., Any])

try:
    import numba
except ImportError:
    numba = None
    KeptList = list
    print("The level tools run many times slower without Numba: pip install -r requirements.txt", file=sys.stderr)
else:
    from numba.typed import List as KeptList  # noqa: F401 - a list that compiled functions hand on without a copy

    _stamp = hashlib.sha1()
    for _name in SOURCES:
        with open(os.path.join(_ROOT, _name), "rb") as _f:
            _stamp.update(_f.read())
    numba.config.CACHE_DIR = os.path.join(_ROOT, "out", "compiled", _stamp.hexdigest()[:12])


def compiled(fn: F) -> F:
    """`fn`, compiled when it is first called."""
    return fn if numba is None else numba.njit(cache=True)(fn)


def compiled_reader(fn: F) -> F:
    """`compiled`, for a small function that reads arrays but makes no array, list or set: keeping
    count of who still needs the arrays it is given would take most of its time (_nrt=False)."""
    return fn if numba is None else numba.njit(cache=True, forceinline=True, _nrt=False)(fn)


def interpreted(fn: F) -> F:
    """A `compiled` function as plain Python: for arguments that are Python code themselves."""
    return getattr(fn, "py_func", fn)
