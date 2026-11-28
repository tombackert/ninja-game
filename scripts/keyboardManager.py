import sys

import pygame

from scripts import death_log

# The keys single player reads for each move (the arrows first). The control
# hints (scripts/hints.py) name these, so they always show the keys that work.
# settings.key_bindings["GameState"] does not drive these moves: it names the
# actions the replay records and multiplayer's keys.
CONTROLS = {
    "left": (pygame.K_LEFT, pygame.K_a),
    "right": (pygame.K_RIGHT, pygame.K_d),
    "jump": (pygame.K_UP, pygame.K_w),
    "dash": (pygame.K_SPACE,),
    "roll": (pygame.K_DOWN, pygame.K_s),
    "shoot": (pygame.K_x,),
    "restart": (pygame.K_r,),
    "checkpoint": (pygame.K_p,),
}


class KeyboardManager:
    def __init__(self, game):
        self.game = game

    # New centralized event processing (Issue 10 migration support)
    def process_events(self, events):
        """Process a batch of pygame events.

        Takes the events instead of polling the global event queue, so
        the application loop / StateManager fetches events once per frame.
        """
        for event in events:
            if event.type == pygame.QUIT:
                pygame.quit()
                sys.exit()
            if event.type == pygame.KEYDOWN:
                if event.key in CONTROLS["left"]:
                    self.game.movement[0] = True
                if event.key in CONTROLS["right"]:
                    self.game.movement[1] = True
                if event.key in CONTROLS["jump"]:
                    if self.game.player.jump():
                        self.game.audio.play(self.game.player.jump_kind)
                if event.key in CONTROLS["dash"]:
                    self.game.player.dash()
                if event.key in CONTROLS["roll"]:
                    self.game.player.roll()
                if event.key in CONTROLS["shoot"]:
                    self.game.player.shoot()
                if event.key in CONTROLS["restart"]:
                    death_log.set_cause(self.game, "restart")
                    self.game.dead += 1
                    self.game.player.lives -= 1
                if event.key in CONTROLS["checkpoint"]:
                    if self.game.saves > 0:
                        self.game.saves -= 1
                        self.game.player.respawn_pos = list(self.game.player.pos)
                        death_log.record_save(self.game)
            if event.type == pygame.KEYUP:
                if event.key in CONTROLS["left"]:
                    self.game.movement[0] = False
                if event.key in CONTROLS["right"]:
                    self.game.movement[1] = False

    def handle_mouse_input(self):
        mouse_buttons = pygame.mouse.get_pressed()
        if mouse_buttons[0]:  # Left mouse button
            self.game.player.shoot()
        if mouse_buttons[2]:  # Right mouse button
            self.game.player.dash()
