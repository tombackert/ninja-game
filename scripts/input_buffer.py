"""Input buffering and wall-jump grace on the GameState/input layer.

Keeps `Game.step()` / `Player.update()` physics untouched so all route plans,
replays, training environments, and `tools/worlds/physics.py` stay identical.
"""

from __future__ import annotations

from scripts.constants import DASH_BUFFER_FRAMES, JUMP_BUFFER_FRAMES, WALL_JUMP_GRACE_FRAMES


class InputBuffer:
    """Jump buffer, dash buffer, and wall-jump grace window for human input."""

    def __init__(
        self,
        *,
        jump_buffer_frames: int = JUMP_BUFFER_FRAMES,
        dash_buffer_frames: int = DASH_BUFFER_FRAMES,
        wall_grace_frames: int = WALL_JUMP_GRACE_FRAMES,
    ) -> None:
        self.jump_buffer_frames = jump_buffer_frames
        self.dash_buffer_frames = dash_buffer_frames
        self.wall_grace_frames = wall_grace_frames
        self.jump_buffer = 0
        self.dash_buffer = 0
        self.wall_grace = 0
        self.wall_grace_dir = 0  # -1 left wall, +1 right wall, 0 none
        self._jump_tried_this_frame = False
        self._jump_fired_this_frame = False
        self._dash_tried_this_frame = False
        self._dash_fired_this_frame = False
        self._player_id: int | None = None

    def reset(self) -> None:
        """Clear all pending buffers and wall-jump grace."""
        self.jump_buffer = 0
        self.dash_buffer = 0
        self.wall_grace = 0
        self.wall_grace_dir = 0
        self._jump_tried_this_frame = False
        self._jump_fired_this_frame = False
        self._dash_tried_this_frame = False
        self._dash_fired_this_frame = False

    def _sync_player(self, player) -> None:
        pid = id(player)
        if self._player_id is not None and self._player_id != pid:
            self.reset()
        self._player_id = pid

    def _can_wall_grace(self, player) -> bool:
        if self.wall_grace <= 0 or self.wall_grace_dir not in (-1, 1):
            return False
        if getattr(player, "grapple_point", None) is not None:
            return False
        if getattr(player, "collisions", {}).get("down") or getattr(player, "air_time", 0) <= 4:
            return False
        if hasattr(player, "dash_active") and player.dash_active():
            return False
        game = getattr(player, "game", None)
        tilemap = getattr(game, "tilemap", None)
        if hasattr(player, "water_flow") and player.water_flow(tilemap) is not None:
            return False
        return True

    def _try_jump(self, player) -> bool:
        can_grace = self._can_wall_grace(player)

        # After leaving a wall with no regular jump left, prefer the grace
        # wall-jump over a Moon Boots air jump so double-jump is preserved.
        if can_grace and not player.wall_slide and player.jumps == 0:
            if player.wall_jump(self.wall_grace_dir):
                self.wall_grace = 0
                self.wall_grace_dir = 0
                return True

        if player.jump():
            self.wall_grace = 0
            self.wall_grace_dir = 0
            return True

        # Still touching a wall (e.g. arrived via momentum while holding away):
        # Player.jump() requires last_movement into the wall, so grace kicks off.
        if can_grace and player.wall_slide:
            wall_dir = -1 if player.flip else 1
            if player.wall_jump(wall_dir):
                self.wall_grace = 0
                self.wall_grace_dir = 0
                return True

        return False

    def press_jump(self, player) -> bool:
        """Handle a jump key press: fire immediately or arm the jump buffer."""
        self._sync_player(player)
        if self._jump_fired_this_frame:
            return False
        self._jump_tried_this_frame = True
        if self._try_jump(player):
            self.jump_buffer = 0
            self._jump_fired_this_frame = True
            return True
        self.jump_buffer = self.jump_buffer_frames
        return False

    def press_dash(self, player) -> bool:
        """Handle a dash key press: fire immediately or arm the dash buffer."""
        self._sync_player(player)
        if self._dash_fired_this_frame:
            return False
        self._dash_tried_this_frame = True
        if player.dash():
            self.dash_buffer = 0
            self._dash_fired_this_frame = True
            return True
        self.dash_buffer = self.dash_buffer_frames
        return False

    def consume_buffered(self, player) -> list[str]:
        """Attempt pending buffered actions right before `game.step()`.

        Returns the list of action names ("jump", "dash") that fired.
        """
        self._sync_player(player)
        fired: list[str] = []

        if self._jump_tried_this_frame:
            self._jump_tried_this_frame = False
            self._jump_fired_this_frame = False
        elif self.jump_buffer > 0:
            if self._try_jump(player):
                self.jump_buffer = 0
                fired.append("jump")
            else:
                self.jump_buffer -= 1

        if self._dash_tried_this_frame:
            self._dash_tried_this_frame = False
            self._dash_fired_this_frame = False
        elif self.dash_buffer > 0:
            if player.dash():
                self.dash_buffer = 0
                fired.append("dash")
            else:
                self.dash_buffer -= 1

        return fired

    def after_step(self, player, *, was_wall_slide: bool) -> None:
        """Update wall-jump grace after `game.step()` finishes."""
        self._sync_player(player)
        if (
            player.collisions.get("down")
            or player.air_time <= 4
            or player.water is not None
            or player.grapple_point is not None
            or player.dash_active()
        ):
            self.wall_grace = 0
            self.wall_grace_dir = 0
        elif player.wall_slide:
            self.wall_grace = self.wall_grace_frames
            self.wall_grace_dir = -1 if player.flip else 1
        elif not was_wall_slide and self.wall_grace > 0:
            self.wall_grace -= 1
            if self.wall_grace == 0:
                self.wall_grace_dir = 0


__all__ = ["InputBuffer"]
