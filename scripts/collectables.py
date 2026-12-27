import math

import pygame

HEART_IMAGE = "gear/heart.png"
HEART_BOB_FRAMES = 90  # one slow rise and fall


class Heart:
    """A heart pickup on a tile (pos in px, top left): it gives a life back
    (CollectableManager.take_heart). Drawn at the sprite's own size in the
    middle of its tile, bobbing a pixel up and down."""

    def __init__(self, pos, image):
        self.pos = list(pos)
        self.size = (16, 16)
        self.image = image
        self.rect = pygame.Rect(self.pos[0], self.pos[1], self.size[0], self.size[1])
        self.age = 0

    def update(self, player_rect):
        self.age += 1
        return self.rect.colliderect(player_rect)

    def render(self, surf, offset=(0, 0)):
        w, h = self.image.get_size()
        bob = round(math.sin(self.age * 2 * math.pi / HEART_BOB_FRAMES))
        x = self.pos[0] + (self.size[0] - w) // 2 - offset[0]
        y = self.pos[1] + (self.size[1] - h) // 2 + bob - offset[1]
        surf.blit(self.image, (x, y))


_SCALED_COIN_FRAMES: dict = {}


def _scaled_collectable_frame(frame: pygame.Surface) -> tuple:
    key = id(frame)
    hit = _SCALED_COIN_FRAMES.get(key)
    if hit is None or hit[0] is not frame:
        w, h = frame.get_size()
        scaled_w = w - w * 1 / 3
        scaled_h = h - h * 1 / 3
        scaled_frame = pygame.transform.scale(frame, (scaled_w, scaled_h))
        diff_y = (h - scaled_h) // 2
        hit = (frame, scaled_frame, diff_y)
        _SCALED_COIN_FRAMES[key] = hit
    return hit[1], hit[2]


class Collectables:
    def __init__(self, game, pos, animation):
        self.game = game
        self.pos = list(pos)
        self.size = (16, 16)
        self.home = tuple(pos)  # where it lies when no coin magnet pulls it
        self.animation = animation.copy()
        self.rect = pygame.Rect(self.pos[0], self.pos[1], self.size[0], self.size[1])

    def put_back(self):
        self.pos[:] = self.home
        self.rect.topleft = (self.pos[0], self.pos[1])

    def update(self, player_rect):
        self.animation.update()
        return self.rect.colliderect(player_rect)

    def render(self, surf, offset=(0, 0)):
        scaled_frame, diff_y = _scaled_collectable_frame(self.animation.img())
        render_x = self.pos[0] - offset[0]
        render_y = self.pos[1] - offset[1] + diff_y
        surf.blit(scaled_frame, (render_x, render_y))
