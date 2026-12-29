import sys

import pygame

from scripts import death_log
from scripts.bindings import as_key, held_mouse_actions, is_key


def controls() -> dict:
    """The game's keys by action: settings.key_bindings["GameState"], the one
    table the moves here, the replay's recorded actions (InputRouter) and the
    control hints (scripts/hints.py) all read."""
    from scripts.settings import settings

    return settings.key_bindings.get("GameState", {})


class KeyboardManager:
    def __init__(self, game):
        self.game = game

    # Centralized event processing
    def process_events(self, events, *, on_jump=None, on_dash=None, on_restart=None):
        """Process a batch of pygame events.

        Takes the events instead of polling the global event queue, so
        the application loop / StateManager fetches events once per frame.
        """
        for event in map(as_key, events):
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit()
            if event.type == pygame.KEYDOWN:
                if is_key(event.key, "left"):
                    self.game.movement[0] = True
                if is_key(event.key, "right"):
                    self.game.movement[1] = True
                if is_key(event.key, "jump"):
                    if on_jump is not None:
                        on_jump()
                    elif self.game.player.jump():
                        self.game.audio.play(self.game.player.jump_kind)
                if is_key(event.key, "dash"):
                    if on_dash is not None:
                        on_dash()
                    else:
                        self.game.player.dash()
                if is_key(event.key, "roll"):
                    self.game.player.roll()
                if is_key(event.key, "shoot"):
                    self.game.player.shoot()
                if is_key(event.key, "restart"):
                    if on_restart is not None:
                        on_restart()
                    elif hasattr(self.game, "quick_restart"):
                        self.game.quick_restart()
                if is_key(event.key, "checkpoint"):
                    if self.game.saves > 0:
                        self.game.saves -= 1
                        self.game.player.respawn_pos = list(self.game.player.pos)
                        death_log.record_save(self.game)
            if event.type == pygame.KEYUP:
                if is_key(event.key, "left"):
                    self.game.movement[0] = False
                if is_key(event.key, "right"):
                    self.game.movement[1] = False

    def handle_mouse_input(self):
        """What goes on while a mouse button is held: shooting and dashing."""
        held = held_mouse_actions()
        if "shoot" in held:
            self.game.player.shoot()
        if "dash" in held:
            self.game.player.dash()
