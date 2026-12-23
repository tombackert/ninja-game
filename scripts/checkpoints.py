"""Checkpoints: a banner halfway through every level.

A checkpoint is a tile of type "checkpoint", on the grid or offgrid. Its
16x32 area reaches from the tile's position down, so its lower half stands
in the air tile right above the ground; variant 0 is furled, 1 hoisted
(scripts/banners.py draws the banner, taller than that and moving). A player
who touches it respawns there, in its lower tile, after a death: it moves the
player's respawn point the first time this player touches it (touching an
earlier one again later does not move it back) and hoists the banner.

The banner's state lives in the tilemap's own tile, so it stays hoisted
through respawns (Game.load_level keeps the tiles) and is furled again
when the level is loaded anew (start over, next start; "Continue" after a
game over is a respawn). Each player keeps the checkpoints they reached
(`player.checkpoints_reached`), so in a multiplayer race everyone respawns at
their own; in co-op a banner counts for the whole team (`share`).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pygame

CHECKPOINT = "checkpoint"
FURLED, HOISTED = 0, 1
BANNER_W, BANNER_H = 16, 32


@dataclass
class Checkpoint:
    tile: dict  # the tilemap's own tile: its variant is the banner's state
    rect: pygame.Rect  # the banner: touching it reaches the checkpoint
    respawn: tuple  # px: where a player who reached it comes back

    @property
    def hoisted(self) -> bool:
        return self.tile["variant"] == HOISTED


def find_checkpoints(tilemap) -> list:
    """The checkpoints of a loaded tilemap, west to east."""
    ts = tilemap.tile_size
    found = []
    for tile in tilemap.offgrid_tiles:
        if tile["type"] == CHECKPOINT:
            found.append((tile, tile["pos"][0], tile["pos"][1]))
    grid_iter = tilemap.tiles_of_type(CHECKPOINT) if hasattr(tilemap, "tiles_of_type") else tilemap.tilemap.values()
    for tile in grid_iter:
        if tile["type"] == CHECKPOINT:
            found.append((tile, tile["pos"][0] * ts, tile["pos"][1] * ts))
    found.sort(key=lambda f: (f[1], f[2]))
    return [
        Checkpoint(tile, pygame.Rect(int(x), int(y), BANNER_W, BANNER_H), (x, y + BANNER_H - ts))
        for tile, x, y in found
    ]


def touch(checkpoints: list, player):
    """Hoist and take the checkpoint `player` touches for the first time: its
    respawn point moves there. Returns that checkpoint, or None."""
    reached = getattr(player, "checkpoints_reached", None)
    if reached is None:
        reached = player.checkpoints_reached = set()
    rect = player.rect()
    for i, cp in enumerate(checkpoints):
        if i not in reached and rect.colliderect(cp.rect):
            reached.add(i)
            cp.tile["variant"] = HOISTED
            player.respawn_pos = list(cp.respawn)
            return cp
    return None


def share(checkpoints: list, cp: Checkpoint, team) -> None:
    """Co-op: a checkpoint one player reached counts for the whole team."""
    i = next(i for i, c in enumerate(checkpoints) if c is cp)
    for player in team:
        reached = getattr(player, "checkpoints_reached", None)
        if reached is None:
            reached = player.checkpoints_reached = set()
        if i not in reached:
            reached.add(i)
            player.respawn_pos = list(cp.respawn)


def celebrate(game, cp) -> None:
    """Sparks off the hoisted banner (fixed angles: no gameplay RNG drawn) and a chime."""
    from scripts.banners import POST_H
    from scripts.spark import Spark
    from scripts.world_feedback import AMBER, BIG_LIFE, emit_popup

    center = (cp.rect.x + 15, cp.rect.bottom - POST_H + 15)
    for k in range(12):
        game.sparks.append(Spark(center, k * math.pi / 6, 1.5 + (k % 3) * 0.5))
    game.audio.play("checkpoint")
    emit_popup(game, "CHECKPOINT!", (cp.rect.centerx + 4, cp.rect.bottom - POST_H - 8), AMBER, life=BIG_LIFE, rise=0.42)


__all__ = ["CHECKPOINT", "FURLED", "HOISTED", "Checkpoint", "find_checkpoints", "touch", "share", "celebrate"]
