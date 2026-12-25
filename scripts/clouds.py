import random
import weakref

import pygame

from scripts import gpu_renderer, hd
from scripts.asset_manager import AssetManager


class Cloud:
    def __init__(self, pos, shape, img, speed, depth):
        self.pos = list(pos)
        self.shape = shape  # which of the pictures `img` is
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
            pos = (random.random() * 99999, random.random() * 99999)
            shape = random.choice(range(len(cloud_images)))
            self.clouds.append(
                Cloud(
                    pos,
                    shape,
                    cloud_images[shape],
                    random.random() * 0.05 + 0.05,
                    random.random() * 0.6 + 0.2,
                )
            )

        # sorting the clouds so front ones moving slower
        self.clouds.sort(key=lambda x: x.depth)

    def set_world(self, world):
        """In the colors of the sky of `world` (data/images/clouds-<world>, or the plain ones)."""
        am = AssetManager.get()
        folder = f"clouds-{world}"
        images = am.get_image_frames(folder if am.has_image_dir(folder) else "clouds")
        for cloud in self.clouds:
            cloud.img = images[cloud.shape]

    def update(self):
        for cloud in self.clouds:
            cloud.update()

    def render(self, surf, offset=(0, 0)):
        for cloud in self.clouds:
            cloud.render(surf, offset=offset)

    def render_scaled(self, surf, offset, size, scale, smooth=False):
        """Onto the window-sized `surf` at window pixels: placed as on a game-sized
        `size` picture, then scaled by `scale`, so they glide without sub-pixel jitter.
        `smooth`: from the images' HD twins, filtered to that size once (GPU only)."""
        gpu = gpu_renderer.is_gpu_surface(surf)
        sx, sy = scale
        sw, sh = surf.get_size()
        for cloud in self.clouds:
            x, y = cloud.place(offset, size)
            w, h = cloud.img.get_size()
            dst = (round(x * sx), round(y * sy), round(w * sx), round(h * sy))
            if dst[0] >= sw or dst[1] >= sh or dst[0] + dst[2] <= 0 or dst[1] + dst[3] <= 0:
                continue
            if not gpu:
                surf.blit(self._stretched(cloud.img, dst[2:]), dst[:2])
            elif smooth:
                surf.draw_scaled(self._filtered(cloud.img, dst[2:]), dst, blend_mode=surf.ctx.blend_premultiplied)
            else:
                surf.draw_scaled(cloud.img, dst, blend_mode=gpu_renderer.BLEND_ALPHA)

    def _stretched(self, img, size):
        """`img` at `size` window pixels, as the software renderer enlarges the world."""
        hit = self._sized.get(img)
        if hit is None or hit.get_size() != size:
            hit = self._sized[img] = pygame.transform.scale(img, size)
            key = img.get_colorkey()
            if key is not None:
                hit.set_colorkey(key, pygame.RLEACCEL)
        return hit

    def _filtered(self, img, size):
        """The HD twin of `img` filtered to `size` window pixels, premultiplied."""
        hit = self._sized.get(img)
        if hit is None or hit.get_size() != size:
            fine = hd.drawn_twin(img)
            if fine is None:
                rgba = pygame.Surface(img.get_size(), pygame.SRCALPHA)
                rgba.blit(img, (0, 0))  # the colorkey leaves the rest clear
                fine = hd.twin(rgba)
            big = pygame.transform.scale(fine, (size[0] * 2, size[1] * 2))
            hit = self._sized[img] = pygame.transform.smoothscale(big.premul_alpha(), size)
        return hit
