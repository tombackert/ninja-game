"""Pictures made for one size of the window or of the view.

There is one such size while the game is played, so a picture is made once and kept. But the
player can pull at the window, and the level editor zooms: each step is another size, and what
was made for the last one, as big as the window each, is never asked for again.
"""

from typing import Any, Dict, Tuple

SIZES = 4  # the window, the view in it, and the ones before: nothing draws in more sizes in turn


class SizeCache:
    """Keeps what was made for the last `SIZES` sizes that were asked for, and forgets the rest."""

    def __init__(self) -> None:
        self._sizes: Dict[Tuple[int, int], Dict[Any, Any]] = {}
        self._last: Any = None  # the size asked for last, and what is kept for it
        self._kept: Dict[Any, Any] = {}

    def at(self, size: Tuple[int, int]) -> Dict[Any, Any]:
        """What was made for `size`, by any key; put new pictures into it."""
        if size != self._last:
            size = (size[0], size[1])
            self._kept = self._sizes.pop(size, {})
            self._sizes[size] = self._kept  # (now the newest)
            self._last = size
            if len(self._sizes) > SIZES:
                del self._sizes[next(iter(self._sizes))]
        return self._kept

    def __len__(self) -> int:
        return len(self._sizes)


__all__ = ["SIZES", "SizeCache"]
