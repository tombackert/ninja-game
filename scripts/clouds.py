import random
import weakref

import pygame

from scripts import gpu_renderer, hd


class Cloud:
    def __init__(self, pos, img, speed, depth):
        self.pos = list(pos)
        self.img = img
        self.speed = speed
        self.depth = depth

    def update(self):
        self.pos[0] += self.speed

    def place(self, offset, size):
        """Top-left in game pixels on a `size` picture, wrapping around it."""
        w, h = self.img.get_size()
        return (
            (self.pos[0] - offset[0] * self.depth) % (size[0] + w) - w,
            (self.pos[1] - offset[1] * self.depth) % (size[1] + h) - h,
        )

    def render(self, surf, offset=(0, 0)):
        surf.blit(self.img, self.place(offset, surf.get_size()))


class Clouds:
    def __init__(self, cloud_images, count=16):
        self.clouds = []
        # image -> it at window pixels (render_scaled)
        self._sized: weakref.WeakKeyDictionary[pygame.Surface, pygame.Surface] = weakref.WeakKeyDictionary()

        for _i in range(count):
            self.clouds.append(
                Cloud(
                    (random.random() * 99999, random.random() * 99999),
                    random.choice(cloud_images),
                    random.random() * 0.05 + 0.05,
                    random.random() * 0.6 + 0.2,
                )
            )

        # sorting the clouds so front ones moving slower
        self.clouds.sort(key=lambda x: x.depth)

    def update(self):
        for cloud in self.clouds:
            cloud.update()

    def render(self, surf, offset=(0, 0)):
        for cloud in self.clouds:
            cloud.render(surf, offset=offset)

    def render_scaled(self, surf, offset, size, scale, smooth=False):
        """Onto the GPU surface `surf` at window pixels: placed as on a game-sized
        `size` picture, then scaled by `scale`, so they glide without sub-pixel jitter.
        `smooth`: from the images' HD twins, filtered to that size once."""
        sx, sy = scale
        sw, sh = surf.get_size()
        for cloud in self.clouds:
            x, y = cloud.place(offset, size)
            w, h = cloud.img.get_size()
            dst = (round(x * sx), round(y * sy), round(w * sx), round(h * sy))
            if dst[0] >= sw or dst[1] >= sh or dst[0] + dst[2] <= 0 or dst[1] + dst[3] <= 0:
                continue
            if smooth:
                surf.draw_scaled(self._filtered(cloud.img, dst[2:]), dst, blend_mode=surf.ctx.blend_premultiplied)
            else:
                surf.draw_scaled(cloud.img, dst, blend_mode=gpu_renderer.BLEND_ALPHA)

    def _filtered(self, img, size):
        """The HD twin of `img` filtered to `size` window pixels, premultiplied."""
        hit = self._sized.get(img)
        if hit is None or hit.get_size() != size:
            rgba = pygame.Surface(img.get_size(), pygame.SRCALPHA)
            rgba.blit(img, (0, 0))  # the colorkey leaves the rest clear
            big = pygame.transform.scale(hd.twin(rgba), (size[0] * 2, size[1] * 2))
            hit = self._sized[img] = pygame.transform.smoothscale(big.premul_alpha(), size)
        return hit
