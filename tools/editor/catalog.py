"""What a level is made of: the palette, names, pictures and the properties of each object.

A property is a field of an object's line in the map file. The list here is what
the Properties panel shows; a value that is the game's default is not written.
A new kind of object needs its images in `load_assets`, a place in SECTIONS and,
if it has settings, a list in PROPERTIES.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

import pygame

from scripts.checkpoints import CHECKPOINT
from scripts.constants import PLATFORM_DEFAULT_WIDTH, PLATFORM_PERIOD, SAW_PERIOD, SPRING_VELOCITY
from scripts.enemy_kinds import BY_VARIANT
from scripts.ground import KINDS
from scripts.hazards import (
    FLAME_ON,
    FLAME_PERIOD,
    MOVING_PLATFORM,
    PLATFORM_VARIANT_DELTA,
    SAW_VARIANT_DELTA,
    SAWBLADE,
    SPRING,
    MovingPlatform,
    Sawblade,
)
from scripts.utils import load_image, load_images

TS = 16
SPAWNER = "spawners"
WATER = "water"
FLAG = "flag"
# Moving elements: drawn with their path, edited in place
MOVERS = (MOVING_PLATFORM, SAWBLADE)
PATH_MAX = 24  # tiles from the start, either way
PLATFORM_WIDTH_MAX = 8  # tiles
PERIOD_RANGE = (60, 1200)
PERIOD_STEP = 20  # frames per step (60 frames = 1 s)
# The game reads these from the grid only
GRID_ONLY = (*MOVERS, SPRING, "spikes", "crumble", "flamejet", "item_block", WATER, *sorted(KINDS))

GROUP_NAMES = {
    "grass": "Grass",
    "stone": "Stone",
    "sand": "Sand",
    "mars": "Mars",
    "reef": "Reef",
    "wreck": "Wreck",
    "jungle": "Jungle",
    "spawners": "Spawner",
    "spikes": "Spikes",
    "crumble": "Crumbling block",
    "flamejet": "Flame jet",
    "moving_platform": "Moving platform",
    "sawblade": "Sawblade",
    "spring": "Spring",
    "coin": "Coin",
    "heart": "Heart",
    "item_block": "Item block",
    "checkpoint": "Checkpoint",
    "flag": "Flag",
    "water": "Water",
}
GROUND_KINDS = ("grass", "stone", "sand", "mars", "reef", "wreck", "jungle")
# The fields of a level's entry in data/levels.json, as the editor calls them
ENTRY_NAMES = {"setting": "story", "gameplay": "description", "targets": "medal times", "solo": "players"}
FACING = ["up", "down", "left", "right"]
VARIANT_NAMES = {
    "spawners": ["Player"] + [BY_VARIANT[v].name.capitalize() for v in sorted(BY_VARIANT)],
    "spikes": [f"facing {f}" for f in FACING],
    "flamejet": [f"facing {f}" for f in FACING],
    "item_block": ["mystery block"],
    "moving_platform": ["horizontal", "vertical", "diagonal"],
    "sawblade": ["horizontal", "vertical", "static", "diagonal"],
    "spring": [f"facing {f}" for f in FACING],
    "water": ["still", "current →", "current ←", "current ↑", "current ↓"],
}
# The palette, top to bottom: (section title, tile groups)
SECTIONS = [
    ("Player & enemies", ["spawners"]),
    ("Terrain", list(GROUND_KINDS)),
    ("Hazards", ["spikes", "crumble", "flamejet"]),
    ("Moving elements", ["moving_platform", "sawblade", "spring"]),
    ("Pickups & goal", ["coin", "heart", "item_block", "checkpoint", "flag"]),
    ("Water", ["water"]),
]
ENEMY_TIPS = {
    "gunner": "wanders, stops and fires along its line of sight",
    "patrol": "walks its ledge from edge to edge",
    "turret": "stands and fires on a steady beat",
    "chaser": "wakes when the ninja comes near and runs at it",
    "jumper": "hops along its ledge",
    "thrower": "throws stars in an arc, also over cover",
}


# --- pictures ------------------------------------------------------------------


def load_assets() -> dict[str, list]:
    """The images of every group, by variant."""
    assets = {group: load_images(f"tiles/{group}") for group in GROUND_KINDS}
    assets |= {
        "spawners": load_images("tiles/spawners"),
        "coin": load_images("tiles/collectables/coin"),
        "heart": load_images("tiles/collectables/heart"),
        "flag": load_images("tiles/collectables/flag"),
        "spikes": load_images("tiles/spikes"),
        "crumble": load_images("tiles/crumble")[:1],
        "flamejet": load_images("tiles/flamejet"),
        "moving_platform": load_images("tiles/moving_platform"),
        "sawblade": load_images("tiles/sawblade"),
        "spring": load_images("tiles/spring"),
        "item_block": load_images("tiles/item_block")[:1],
        # The variant is the flow: 0 still, 1-4 a current
        "water": load_images("tiles/water"),
        # Drawn from its tile down: it stands on the ground under the second one
        "checkpoint": load_images("tiles/collectables/checkpoint")[:1],
    }
    return assets


def image_of(images: list, variant: int) -> pygame.Surface:
    """The picture of a variant; the first one for a variant that has none of its own (maps know
    more of them than the palette offers)."""
    return images[variant if 0 <= variant < len(images) else 0]


def cells_of(group: str, assets: dict) -> list[int]:
    """The variants of a group to pick from: ground is one thing, its edges come by themselves."""
    return [0] if group in KINDS else list(range(len(assets[group])))


def sprite_path(variant: int) -> str:
    """The idle frame a spawner of `variant` shows: the player, or its enemy kind."""
    if variant == 0:
        return "entities/player/default/idle/00.png"
    kind = BY_VARIANT.get(variant)
    if kind is None or kind.name == "gunner":
        return "entities/enemy/idle/00.png"
    return f"entities/enemy/{kind.name}/idle/00.png"


def spawner_sprite(variant: int, fallback: pygame.Surface) -> tuple:
    """(image, offset from the tile's top left) of a spawner as the game shows
    its character: the sprite at the entity's anim_offset, an armed enemy with
    its gun or star (scripts/entities.py)."""
    try:
        body = load_image(sprite_path(variant))
    except (FileNotFoundError, pygame.error):
        return fallback, (0, 0)
    parts = [(body, (-3, -3 - (body.get_height() - 18)))]
    kind = BY_VARIANT.get(variant) if variant else None
    if kind is not None and kind.armed:
        try:
            if kind.projectile == "star":
                star = load_image("star.png")
                parts.append((star, (4 + 6 - star.get_width() // 2, -2)))
            else:
                parts.append((load_image("gun.png"), (8, 7)))
        except (FileNotFoundError, pygame.error):
            pass
    rect = pygame.Rect(parts[0][1], parts[0][0].get_size())
    for img, off in parts[1:]:
        rect.union_ip(pygame.Rect(off, img.get_size()))
    surf = pygame.Surface(rect.size, pygame.SRCALPHA)
    for img, off in parts:
        surf.blit(img, (off[0] - rect.x, off[1] - rect.y))
    return surf, rect.topleft


# --- names -----------------------------------------------------------------------


def variant_name(group: str, variant: int) -> str:
    names = VARIANT_NAMES.get(group)
    if names and 0 <= variant < len(names):
        return names[variant]
    return ""


def count_name(tile: dict) -> str:
    """The word to count an object with: "turret", "coin", "start"."""
    group, variant = tile["type"], tile.get("variant", 0)
    if group == SPAWNER:
        return "start" if variant == 0 else variant_name(group, variant).lower() or "enemy"
    plain = {"spikes": "spike", "crumble": "crumbling block", CHECKPOINT: "banner"}
    return plain.get(group, GROUP_NAMES.get(group, group).lower())


def name_of(tile: dict) -> str:
    """ "Spikes facing up", "Turret", "Grass"."""
    group, variant = tile["type"], tile.get("variant", 0)
    if group == SPAWNER:
        return variant_name(group, variant) or "Enemy"
    name = GROUP_NAMES.get(group, group)
    if group in KINDS:
        return name
    return f"{name} {variant_name(group, variant)}".strip()


# --- moving elements ---------------------------------------------------------------


def element(tile: dict):
    """The platform or saw of a tile, as the game builds it."""
    return MovingPlatform(tile, TS) if tile["type"] == MOVING_PLATFORM else Sawblade(tile, TS)


def path_of(tile: dict) -> tuple:
    """(dx, dy) in tiles: the tile's own, else its variant's default (as the game reads it)."""
    el = element(tile)
    return round(el.dx_px / TS), round(el.dy_px / TS)


def mover_text(tile: dict) -> str:
    """One line on a platform or saw: width, path and round trip."""
    el = element(tile)
    dx, dy = path_of(tile)
    parts = [GROUP_NAMES[tile["type"]]]
    if tile["type"] == MOVING_PLATFORM:
        parts.append(f"{el.width_tiles} wide")
    parts.append(f"path {dx:+d},{dy:+d}" if (dx or dy) else "static")
    if dx or dy:
        parts.append(f"round trip {el.period / 60:.1f} s")
    return "  ·  ".join(parts)


# --- properties ----------------------------------------------------------------------


@dataclass(frozen=True)
class Prop:
    """One setting of an object. `default`: the game's value when the field is not there."""

    name: str
    label: str
    default: Callable[[dict], Any]
    lo: float = 0
    hi: float = 0
    step: float = 1
    choices: tuple = ()  # (value, label) instead of a number
    unit: str = ""  # "s": frames shown as seconds
    tip: str = ""

    def value(self, tile: dict):
        return tile.get(self.name, self.default(tile))

    def text(self, value) -> str:
        if self.unit == "s":
            return f"{value / 60:.2f} s"
        if self.unit == "share":
            return f"{value * 100:.0f} %"
        if self.unit == "+":
            return f"{value:+g}"
        return f"{value:g} {self.unit}".strip()

    def clamp(self, value):
        value = max(self.lo, min(self.hi, value))
        return int(round(value)) if float(self.step).is_integer() else round(value, 3)


def _const(value):
    return lambda tile: value


def _delta(table: dict, axis: int):
    return lambda tile: table.get(tile.get("variant", 0), (0, 0))[axis]


FACES = Prop("variant", "Facing", _const(0), choices=tuple(enumerate(("Up", "Down", "Left", "Right"))))
PHASE = Prop("phase", "Head start", _const(0), 0, 1200, 5, unit="s", tip="Where on its beat it starts")
MOTION = Prop(
    "motion", "Motion", _const("sine"), choices=(("sine", "Soft"), ("linear", "Steady")), tip="Soft slows at the ends"
)


def _path(table: dict) -> tuple:
    return (
        Prop(
            "dx", "Path across", _delta(table, 0), -PATH_MAX, PATH_MAX, 1, unit="+", tip="Tiles right (+) or left (-)"
        ),
        Prop("dy", "Path down", _delta(table, 1), -PATH_MAX, PATH_MAX, 1, unit="+", tip="Tiles down (+) or up (-)"),
    )


PROPERTIES: dict[str, tuple] = {
    "spikes": (FACES,),
    "flamejet": (
        FACES,
        Prop("period", "Beat", _const(FLAME_PERIOD), 40, 600, 5, unit="s", tip="From one flame to the next"),
        Prop("on", "Burns for", _const(FLAME_ON), 5, 400, 5, unit="s"),
        PHASE,
    ),
    MOVING_PLATFORM: (
        Prop("width", "Width", _const(PLATFORM_DEFAULT_WIDTH), 1, PLATFORM_WIDTH_MAX, 1, unit="tiles"),
        *_path(PLATFORM_VARIANT_DELTA),
        Prop("period", "Round trip", _const(PLATFORM_PERIOD), *PERIOD_RANGE, PERIOD_STEP, unit="s"),
        PHASE,
        MOTION,
    ),
    SAWBLADE: (
        *_path(SAW_VARIANT_DELTA),
        Prop("period", "Round trip", _const(SAW_PERIOD), *PERIOD_RANGE, PERIOD_STEP, unit="s"),
        PHASE,
        MOTION,
    ),
    SPRING: (
        FACES,
        Prop(
            "power",
            "Power",
            _const(abs(SPRING_VELOCITY)),
            1.0,
            9.0,
            0.05,
            tip=f"Upward speed; {abs(SPRING_VELOCITY):g} lifts about 6.6 tiles",
        ),
    ),
}


def props_of(tile: dict) -> tuple:
    if tile["type"] == SPAWNER:
        return (KIND,) if tile.get("variant", 0) else ()
    return PROPERTIES.get(tile["type"], ())


KIND = Prop(
    "variant", "Kind", _const(1), choices=tuple((v, BY_VARIANT[v].name.capitalize()) for v in sorted(BY_VARIANT))
)


__all__ = [
    "CHECKPOINT",
    "FLAG",
    "GRID_ONLY",
    "GROUND_KINDS",
    "GROUP_NAMES",
    "MOVERS",
    "MOVING_PLATFORM",
    "PROPERTIES",
    "Prop",
    "SAWBLADE",
    "SECTIONS",
    "SPAWNER",
    "SPRING",
    "WATER",
    "cells_of",
    "count_name",
    "element",
    "image_of",
    "load_assets",
    "mover_text",
    "name_of",
    "path_of",
    "props_of",
    "spawner_sprite",
    "variant_name",
]
