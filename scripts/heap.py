"""Keeps Python's garbage collector out of gameplay.

A full collection looks at every object a level is made of (over 100,000 in a
large one): 7-30 ms on a fast computer, several dropped frames on a slow one.
"""

import gc
from contextlib import contextmanager
from typing import Iterator


@contextmanager
def frozen_heap() -> Iterator[None]:
    """Load a level in here: what is on the heap afterwards is left out of
    collections until the next load.

    Garbage earlier levels left among the frozen objects goes first, and
    nothing is collected while the level is being built.
    """
    enabled = gc.isenabled()
    gc.disable()
    try:
        gc.unfreeze()
        gc.collect()
        yield
        gc.freeze()
    finally:
        if enabled:
            gc.enable()
