"""The sprites of the plants, crystals and lanterns, and how they bend.

tools/gen_plants.py draws them upright, onto a sheet for each kind and world
(data/images/plants, and twice as fine in data/images_hd). A plant bends by
moving its rows sideways, the more the farther they are from its foot (or, for
what hangs, from its top): cheap enough to make each bend state when it is
first shown, and the fine picture bends with the coarse one.

scripts/foliage.py places the small plants (by tile hash) and keeps them moving:

- **vine**: a liana hanging from the underside of a ledge or ceiling, with a
  curl, flower or glowing bud at its tip; anchored at its top.
- **ivy**: a creeper growing out of a corner down a wall face; anchored at the
  top of the wall face.
- **bush**: a plant standing on the ground, mostly in the corner where a wall
  rises: a leafy shrub (some in flower), a fern, a mossy mound with glowing
  fungi, a dry twig shrub, a young palm or Mars' bulb stalks, small, medium or
  large; anchored at its foot.
- **sea**: coral fans, anemones, tube sponges and sea lettuce.

Sprites are (surface, anchor_x, anchor_y).
"""

from __future__ import annotations

from typing import Callable, Dict, List, NamedTuple, Tuple

import pygame

from scripts import hd

Sprite = Tuple[pygame.Surface, int, int]

BEND_HALF_STEPS = 4


class Cell(NamedTuple):
    """One picture on a sheet, in game pixels: its size and its anchor."""

    w: int
    h: int
    ax: int
    ay: int


CELLS: Dict[str, Cell] = {
    "tree": Cell(68, 58, 34, 57),
    "grass": Cell(34, 18, 17, 17),
    "stone": Cell(26, 12, 13, 11),
    "sand": Cell(28, 13, 14, 12),
    "mars": Cell(28, 14, 14, 13),
    "seagrass": Cell(30, 17, 15, 16),
    "kelp": Cell(44, 34, 22, 33),
    "vine": Cell(40, 44, 20, 2),
    "ivy": Cell(14, 44, 0, 2),
    "bush": Cell(48, 30, 24, 29),
    "sea": Cell(44, 30, 22, 29),
    "crystal": Cell(40, 26, 20, 25),
    "lantern": Cell(13, 19, 6, 18),
}
CHOCHIN_LIGHT_DX = 3  # where a paper lantern hangs, right of its post

_ART: Dict[Tuple[str, str, int], pygame.Surface] = {}


def art(sheet: str, kind: str, index: int) -> pygame.Surface:
    """Picture `index` on the sheet plants/`sheet`.png, whose cells are those of `kind`."""
    key = (sheet, kind, index)
    out = _ART.get(key)
    if out is None:
        from scripts.asset_manager import AssetManager

        whole = AssetManager.get().get_image_alpha(f"plants/{sheet}.png")
        cell = CELLS[kind]

        def cut(picture: pygame.Surface, k: int = hd.DENSITY) -> pygame.Surface:
            return picture.subsurface((index * cell.w * k, 0, cell.w * k, cell.h * k)).copy()

        out = _ART[key] = hd.derive(cut(whole, 1), whole, cut)
    return out


def swayed(img: pygame.Surface, anchor_y: int, shift: Callable[[float], float]) -> pygame.Surface:
    """`img` with each row moved `shift(distance from the anchor's row)` game pixels to the right."""

    def bend(picture: pygame.Surface, k: int = hd.DENSITY) -> pygame.Surface:
        w, h = picture.get_size()
        out = pygame.Surface((w, h), pygame.SRCALPHA)
        y = 0
        while y < h:  # rows that move alike go together
            dx = round(shift(abs(anchor_y - y / k)) * k)
            end = y + 1
            while end < h and round(shift(abs(anchor_y - end / k)) * k) == dx:
                end += 1
            out.blit(picture, (dx, y), (0, y, w, end - y))
            y = end
        return out

    return hd.derive(bend(img, 1), img, bend)


def mirrored(img: pygame.Surface) -> pygame.Surface:
    return hd.derive(
        pygame.transform.flip(img, True, False), img, lambda fine: pygame.transform.flip(fine, True, False)
    )


_WORLD_PLANTS = {"deep": "cave"}


def _plant_world(world: str) -> str:
    """The world whose plants grow in `world`: the deep sea grows the caves'."""
    world = _WORLD_PLANTS.get(world, world)
    return world if world in BUSHES else "sky"


# ---------------------------------------------------------------------------
# Vines
# ---------------------------------------------------------------------------

# (length px, strands, tip: 0 curl, 1 flower, 2 glowing bud)
VINE_SPECS: Tuple[Tuple[int, int, int], ...] = (
    (9, 1, 0),
    (12, 1, 2),
    (15, 2, 0),
    (18, 1, 1),
    (22, 2, 2),
    (26, 2, 1),
    (31, 1, 0),
    (36, 2, 2),
)


def vine_variants(max_len: int) -> List[int]:
    """The vines that fit a drop of `max_len` pixels below their ceiling."""
    return [i for i, spec in enumerate(VINE_SPECS) if spec[0] <= max_len]


def bake_vine(world: str, variant: int, bend_step: int) -> Sprite:
    variant %= len(VINE_SPECS)
    length = VINE_SPECS[variant][0]
    cell = CELLS["vine"]
    reach = bend_step / BEND_HALF_STEPS * length * 0.5
    img = art(f"vine-{_plant_world(world)}", "vine", variant)
    return (swayed(img, cell.ay, lambda down: reach * min(1.0, down / length) ** 1.5), cell.ax, cell.ay)


# ---------------------------------------------------------------------------
# Ivy
# ---------------------------------------------------------------------------

# (length px, dense)
IVY_SPECS: Tuple[Tuple[int, bool], ...] = ((10, False), (14, True), (19, False), (24, True), (30, True), (38, False))


def ivy_variants(max_len: int) -> List[int]:
    return [i for i, spec in enumerate(IVY_SPECS) if spec[0] <= max_len]


def bake_ivy(world: str, variant: int, bend_step: int) -> Sprite:
    """Ivy `variant >> 1` on a wall to its left (`variant & 1`: to its right)."""
    kind = (variant >> 1) % len(IVY_SPECS)
    length = IVY_SPECS[kind][0]
    cell = CELLS["ivy"]
    reach = abs(bend_step) / BEND_HALF_STEPS * 2.6  # it only ever lifts off its wall
    img = swayed(
        art(f"ivy-{_plant_world(world)}", "ivy", kind), cell.ay, lambda down: reach * min(1.0, down / length) ** 2
    )
    if variant & 1:
        return (mirrored(img), cell.w - 1, cell.ay)
    return (img, cell.ax, cell.ay)


# ---------------------------------------------------------------------------
# Bushes
# ---------------------------------------------------------------------------

# The bushes of each world, by species
BUSHES: Dict[str, Tuple[str, ...]] = {
    "sky": ("leafy", "fern", "flower"),
    "lagoon": ("palm", "fern", "flower"),
    "cave": ("fern", "moss", "leafy"),
    "desert": ("dry", "leafy", "dry"),
    "mars": ("bulb", "fern", "bulb"),
}
BUSH_SIZES = 3


def bush_species(world: str) -> Tuple[str, ...]:
    return BUSHES[_plant_world(world)]


def bush_variant(world: str, pick: int, size: int) -> int:
    return (pick % len(bush_species(world))) + len(bush_species(world)) * max(0, min(BUSH_SIZES - 1, size))


def bush_reach(world: str, variant: int) -> int:
    """Half its width: how near a passer-by brushes it."""
    return 4 + 3 * (variant // len(bush_species(world)))


def bake_bush(world: str, variant: int, bend_step: int) -> Sprite:
    count = len(bush_species(world))
    variant %= count * BUSH_SIZES
    size = variant // count
    cell = CELLS["bush"]
    reach, tall = bend_step / BEND_HALF_STEPS * (0.9 + 0.5 * size), 8.4 + 3.6 * size
    img = art(f"bush-{_plant_world(world)}", "bush", variant)
    return (swayed(img, cell.ay, lambda up: reach * (up / tall) ** 1.3), cell.ax, cell.ay)


# ---------------------------------------------------------------------------
# Sea plants
# ---------------------------------------------------------------------------

SEA_SPECIES = ("fan", "anemone", "tubes", "lettuce")
SEA_SIZES = 3


def sea_variant(pick: int, size: int) -> int:
    return pick % len(SEA_SPECIES) + len(SEA_SPECIES) * max(0, min(SEA_SIZES - 1, size))


def bake_sea(world: str, variant: int, bend_step: int) -> Sprite:
    variant %= len(SEA_SPECIES) * SEA_SIZES
    size = variant // len(SEA_SPECIES)
    cell = CELLS["sea"]
    reach, tall = bend_step / BEND_HALF_STEPS * (1.2 + 0.7 * size), 9.0 + 4.5 * size
    img = art(f"sea-{'deep' if world == 'deep' else 'lagoon'}", "sea", variant)
    return (swayed(img, cell.ay, lambda up: reach * (up / tall) ** 1.4), cell.ax, cell.ay)


__all__ = [
    "BUSHES",
    "CELLS",
    "IVY_SPECS",
    "VINE_SPECS",
    "art",
    "bake_bush",
    "bake_ivy",
    "bake_sea",
    "bake_vine",
    "bush_reach",
    "bush_species",
    "bush_variant",
    "ivy_variants",
    "mirrored",
    "sea_variant",
    "swayed",
    "vine_variants",
]
