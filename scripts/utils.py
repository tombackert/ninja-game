import os
import re

import pygame

BASE_IMG_PATH = "data/images/"


def load_image(path):
    img = pygame.image.load(BASE_IMG_PATH + path)
    if pygame.display.get_init() and pygame.display.get_surface() is not None:
        img = img.convert()
    img.set_colorkey((0, 0, 0))
    return img


def frame_order(name):
    """Sort key for animation frames and tile variants: numbers by value, so
    "10.png" follows "9.png" (a plain string sort puts it after "1.png")."""
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", name)]


def load_images(path):
    return [load_image(path + "/" + img_name) for img_name in sorted(os.listdir(BASE_IMG_PATH + path), key=frame_order)]


class Animation:
    def __init__(self, images, img_dur=5, loop=True):
        self.images = images
        self.loop = loop
        self.img_duration = img_dur
        self.done = False
        self.frame = 0

    def copy(self):
        return Animation(self.images, self.img_duration, self.loop)

    def update(self):
        if self.loop:
            self.frame = (self.frame + 1) % (len(self.images) * self.img_duration)
        else:
            self.frame = min(self.frame + 1, len(self.images) * self.img_duration - 1)
            if self.frame >= len(self.images) * self.img_duration - 1:
                self.done = True

    def img(self):
        return self.images[int(self.frame / self.img_duration)]

    def get_current_frame(self):
        return self.img()
