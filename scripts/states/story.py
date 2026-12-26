"""The story's pictures: how it began, and the way from each world into the next.

`StoryState(scene, then)` shows the scene's pictures one after the other, each
with a line of words under it, and goes on to the state `then` makes. A key
completes the line, the next one turns the page, Esc or a click on "Skip" leaves;
a page also turns by itself. The pictures (tools/gen_story_art.py, tools/gen_road_art.py) are two
layers that drift past each other; embers, petals, fireflies or dust fly over them.
"""

from __future__ import annotations

import math
from typing import Callable, Sequence

import pygame

from scripts import gpu_renderer, hd
from scripts.states.base import State

BACK_W, FRONT_W, H = 680, 720, 360  # game px; the screen shows 640
PAGE = 330  # frames until a page turns by itself, longer for a long line
FADE = 24
LETTERS = 0.8  # letters a frame
WORDS_FROM = 20
BAR_TOP, BAR_BOTTOM = 24, 50  # the dark bars, game px

# Each picture: the words' string, what flies over it (scripts below)
SCENES = {
    "opening": ("firefly", "ember", "petal", "petal"),
    "gate_open": ("petal", "firefly"),
    "daylight": ("firefly", "petal"),
    "shore": ("ember", "firefly"),
    "sand": ("firefly", "dust"),
    "red_sky": ("dust", "firefly"),
    "deep": ("dust", "firefly"),
}
FLYING = {  # count, colors, speed across and down (px a frame), size
    "ember": (46, ((255, 214, 110), (255, 150, 60), (240, 84, 50)), (0.5, -0.9), 1.4),
    "petal": (34, ((255, 214, 228), (246, 176, 202), (255, 236, 242)), (-0.9, 0.5), 1.8),
    "firefly": (26, ((190, 226, 255), (140, 196, 240)), (0.16, -0.12), 1.0),
    "dust": (30, ((255, 238, 200), (240, 206, 160), (222, 178, 132)), (1.5, 0.12), 1.2),
}
# The scene after a chapter's last level, on the way into the next world. The last
# chapter has none: the ending comes with the last boss (docs/story.md)
AFTER_CHAPTER = {1: "gate_open", 2: "daylight", 3: "shore", 4: "sand", 5: "red_sky", 6: "deep"}


class StoryState(State):
    gpu_native = True
    name = "StoryState"

    def __init__(self, scene: str, then: Callable[[], State]) -> None:
        self.scene = scene
        self.then = then
        self.page = 0
        self.age = 0
        self.leaving = 0  # frames since the last page began to fade
        self.last = False
        self._layers: dict = {}
        self._texts: dict = {}
        self._skip = pygame.Rect(0, 0, 0, 0)  # where the last render drew it, and around it

    # --- flow ------------------------------------------------------------------
    @property
    def words(self) -> str:
        from scripts.localization import LocalizationService

        return LocalizationService.get().translate(f"story.{self.scene}.{self.page + 1}")

    def on_enter(self, previous: "State | None") -> None:
        from scripts.settings import settings

        if self.scene == "opening":
            settings.mark_story_seen()

    def handle_actions(self, actions: Sequence[str]) -> None:
        if "menu_select" in actions:
            self._next()
        elif "menu_quit" in actions or "menu_back" in actions:
            self._leave()

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        for event in events:
            space = event.type == pygame.KEYDOWN and event.key == pygame.K_SPACE
            click = event.type == pygame.MOUSEBUTTONDOWN and event.button == 1
            if click and self._skip.collidepoint(event.pos):
                self._leave()
            elif space or click:
                self._next()

    def _next(self) -> None:
        if self.leaving:
            return
        if self._shown() < len(self.words):
            self.age = max(self.age, WORDS_FROM + math.ceil(len(self.words) / LETTERS))
            return
        self.leaving = 1

    def _leave(self) -> None:
        self.last = True
        self.leaving = self.leaving or 1

    def _shown(self) -> int:
        return max(0, int((self.age - WORDS_FROM) * LETTERS))

    def update(self, dt: float) -> None:
        self.age += 1
        if not self.leaving and self.age >= PAGE + len(self.words):
            self.leaving = 1
        if not self.leaving:
            return
        self.leaving += 1
        if self.leaving <= FADE:
            return
        if self.last or self.page + 1 >= len(SCENES[self.scene]):
            if self.manager is not None:
                self.manager.set(self.then())
            return
        self.page += 1
        self.age = self.leaving = 0
        self._layers.clear()

    # --- drawing -----------------------------------------------------------------
    def _layer(self, part: str, size: tuple) -> pygame.Surface:
        """A layer of this page's picture at the window's scale."""
        key = (self.page, part, size)
        layer = self._layers.get(key)
        if layer is None:
            from scripts.asset_manager import AssetManager
            from scripts.settings import settings

            image = AssetManager.get().get_image_alpha(f"story/{self.scene}/{self.page}_{part}.png")
            if settings.hd_graphics:
                image = hd.twin(image)
            wide = BACK_W if part == "back" else FRONT_W
            wanted = (round(wide * size[0] / 640), size[1])
            if image.get_size() != wanted:
                whole = wanted[0] % image.get_width() == 0
                image = (pygame.transform.scale if whole else pygame.transform.smoothscale)(image, wanted)
            layer = self._layers[key] = image
        return layer

    def _label(self, text: str, size: int, color: tuple) -> pygame.Surface:
        from scripts.ui import UI

        key = (text, size, color)
        if key not in self._texts:
            self._texts[key] = UI.get_font(size).render(text, True, color)
        return self._texts[key]

    def render(self, surface: pygame.Surface) -> None:
        size = w, h = surface.get_size()
        k = w / 640
        surface.fill((0, 0, 0))
        # The camera glides to the right, faster past what is near
        glide = min(1.0, self.age / (PAGE + 60))
        glide = glide * (2 - glide)
        for part, wide in (("back", BACK_W), ("front", FRONT_W)):
            surface.blit(self._layer(part, size), (-round((wide - 640) * (0.1 + 0.8 * glide) * k), 0))
        self._render_flying(surface, k)
        bottom = round(BAR_BOTTOM * k)
        surface.fill((0, 0, 0), (0, 0, w, round(BAR_TOP * k)))
        surface.fill((0, 0, 0), (0, h - bottom, w, bottom))
        font = max(8, round(8 * k))
        words = self.words
        whole = self._label(words, font, (246, 238, 222))
        shown = self._label(words[: self._shown()], font, (246, 238, 222))
        surface.blit(shown, ((w - whole.get_width()) // 2, h - bottom + round(12 * k)))
        from scripts.input_devices import DEVICES, prompt
        from scripts.localization import LocalizationService

        small = LocalizationService.get().translate("story.skip")
        if not DEVICES.touch:
            small = f"{prompt('back')}  {small}"
        skip = self._label(small, max(8, round((8 if DEVICES.touch else 6) * k)), (120, 116, 132))
        at = skip.get_rect(right=w - round(10 * k), top=h - round(14 * k))
        surface.blit(skip, at)
        self._skip = at.inflate(round(24 * k), round(30 * k))
        dark = max(1 - self.age / FADE, self.leaving / FADE)
        if dark > 0:
            gpu_renderer.fill_blend(surface, (0, 0, 0, min(255, round(255 * dark))))

    def _render_flying(self, surface, k: float) -> None:
        count, colors, (vx, vy), size = FLYING[SCENES[self.scene][self.page]]
        for i in range(count):
            a, b, c = (i * 0.618) % 1, (i * 0.381 + 0.2) % 1, (i * 0.7548) % 1
            speed = 0.6 + 0.8 * c
            x = (a * 660 + self.age * vx * speed + 7 * math.sin(self.age * 0.03 + i)) % 660 - 10
            y = (b * H + self.age * vy * speed + 4 * math.sin(self.age * 0.05 + i * 2)) % H
            if vy < 0 and math.sin(self.age * 0.12 + i * 1.7) < -0.5:  # it glimmers
                continue
            px = max(1, round(size * (0.7 + 0.7 * c) * k))
            surface.fill(colors[i % len(colors)], (round(x * k), round(y * k), px, px))


def opening_or(then: Callable[[], State]) -> State:
    """The state `then` makes, after the story's opening if nobody has seen it
    yet and a level of the first chapter is about to start."""
    from scripts.level_info import level_info
    from scripts.settings import settings

    if settings.story_seen or level_info(settings.selected_level).chapter != 1:
        return then()
    return StoryState("opening", then)


def next_level_state(cleared, then: Callable[[], State]) -> State:
    """The state `then` makes, after the scene on the way into the next world if
    the level `cleared` was the last one of its chapter."""
    from scripts.level_info import chapter_of, ends_chapter

    scene = AFTER_CHAPTER.get(chapter_of(cleared)) if ends_chapter(cleared) else None
    return then() if scene is None else StoryState(scene, then)


__all__ = ["AFTER_CHAPTER", "SCENES", "StoryState", "next_level_state", "opening_or"]
