import sys

import pygame

from scripts import death_log


def controls() -> dict:
    """The game's keys by action: settings.key_bindings["GameState"], the one
    table the moves here, the replay's recorded actions (InputRouter) and the
    control hints (scripts/hints.py) all read."""
    from scripts.settings import settings

    return settings.key_bindings.get("GameState", {})


class KeyboardManager:
    def __init__(self, game):
        self.game = game

    # New centralized event processing (Issue 10 migration support)
    def process_events(self, events, *, on_jump=None, on_dash=None):
        """Process a batch of pygame events.

        Takes the events instead of polling the global event queue, so
        the application loop / StateManager fetches events once per frame.
        """
        keys = controls()
        for event in events:
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit()
            if event.type == pygame.KEYDOWN:
                if event.key in keys.get("left", ()):
                    self.game.movement[0] = True
                if event.key in keys.get("right", ()):
                    self.game.movement[1] = True
                if event.key in keys.get("jump", ()):
                    if on_jump is not None:
                        on_jump()
                    elif self.game.player.jump():
                        self.game.audio.play(self.game.player.jump_kind)
                if event.key in keys.get("dash", ()):
                    if on_dash is not None:
                        on_dash()
                    else:
                        self.game.player.dash()
                if event.key in keys.get("roll", ()):
                    self.game.player.roll()
                if event.key in keys.get("shoot", ()):
                    self.game.player.shoot()
                if event.key in keys.get("restart", ()):
                    death_log.set_cause(self.game, "restart")
                    self.game.dead += 1
                    self.game.player.lives -= 1
                if event.key in keys.get("checkpoint", ()):
                    if self.game.saves > 0:
                        self.game.saves -= 1
                        self.game.player.respawn_pos = list(self.game.player.pos)
                        death_log.record_save(self.game)
            if event.type == pygame.KEYUP:
                if event.key in keys.get("left", ()):
                    self.game.movement[0] = False
                if event.key in keys.get("right", ()):
                    self.game.movement[1] = False

    def handle_mouse_input(self):
        mouse_buttons = pygame.mouse.get_pressed()
        if mouse_buttons[0]:  # Left mouse button
            self.game.player.shoot()
        if mouse_buttons[2]:  # Right mouse button
            self.game.player.dash()
