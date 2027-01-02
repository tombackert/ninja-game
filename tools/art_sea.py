"""The sea's fish, drawn for tools/gen_plants.py: small ones that swim together (scripts/shoal.py)."""

from __future__ import annotations

from typing import Callable

from art_plants import Pot
from gen_figures import rgb
from PIL import Image

INK = rgb("10222e")
# Dark back to bright belly: a fish is seen by its belly against the deep, by its back against the light
COATS = (
    rgb("1c4460", "3c88a8", "8cd0dc", "d0f0ec", "fcfffa"),  # silver, everywhere
    rgb("38285c", "6c4ca0", "a884d8", "dcc4f8", "fcf0ff"),  # violet, in the light (gold is for coins)
    rgb("123c46", "1c7a7c", "40bca8", "94ecd0", "e8fff0"),  # jade, in the deep
)
LONG = (9.6, 8.4, 8.0)  # half a body, in HD pixels
TALL = (3.3, 4.2, 3.0)


def fish(kind: int, pose: int) -> Callable[[float], Image.Image]:
    """It looks to the right; `pose` 0 to 2: its tail spread, half turned, turned away."""
    coat, long, tall = COATS[kind], LONG[kind], TALL[kind]

    def draw(scale: float) -> Image.Image:
        pot = Pot(scale, "fish")
        reach = (5.6, 4.2, 2.6)[pose]
        root = -long * 0.72
        for up in (1, -1):  # the forked tail
            pot.stem([(root, 0), (root - reach * 0.6, up * tall * 0.7), (root - reach, up * tall * 1.15)],
                     1.1, 0.7, coat[:3] if up > 0 else coat[1:4], 0)  # fmt: skip
        pot.stem([(-long * 0.1, tall * 0.7), (-long * 0.42, tall * 1.35)], 0.9, 0.5, coat[:2], 0)  # the back fin
        body = ((1.0, 0.05), (0.62, 0.74), (0.1, 1.0), (-0.45, 0.62), (-0.85, 0.16),
                (-0.85, -0.16), (-0.4, -0.66), (0.15, -1.0), (0.66, -0.66))  # fmt: skip
        pot.c.shape([pot.at(x * long * 1.06, up * (tall + 0.7)) for x, up in body], coat[:1], 0.3)
        pot.c.shape([pot.at(x * long, up * tall) for x, up in body], coat[2:], 0.55, (0, 0.05))
        pot.c.shape([pot.at(x * long, up * tall) for x, up in body[:5]] + [pot.at(-long * 0.5, tall * 0.2)],
                    coat[:3], 0.5, (0, -0.08))  # fmt: skip
        if pot.fine:
            pot.stem([(long * 0.3, 0.1), (-long * 0.6, 0.0)], 0.5, 0.4, coat[3:], 0)  # the line along its side
            pot.stem([(long * 0.12, -tall * 0.35), (-long * 0.18, -tall * 0.9)], 0.6, 0.4, coat[1:3], 0)
        pot.dot(long * 0.64, tall * 0.18, 0.75 if pot.fine else 0.5, INK, 0)
        return pot.image()

    return draw
