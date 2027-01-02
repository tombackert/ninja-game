"""The story told inside a level: a line on its card, conversations and the boss's name.

What the story is, what is fixed in it and what stays open: docs/story.md.

The lines on the level cards (`level_line`) belong to a place in a chapter, not
to a map: "story.chapter_<chapter>.<place>", the place from 1, and
"story.chapter_<chapter>.end" for its last level. A level can be rebuilt, moved
or replaced, and the chapter still tells the same story in the same order.

A conversation (`SCENES`) holds the game: `say` puts a `Talk` on `Game.talk`,
GameState stops the world and the run's clock, hands it the keys and draws it
until its last line is read. Without a GameState (`Game.talks` False: tests,
training, replays of a run) nobody talks and the fight goes straight on, so
`Game.step()` stays the same with and without it.

The pictures before chapter 1 and between the chapters are a screen of their own
(scripts/states/story.py). All words are in data/strings.json.
"""

from __future__ import annotations

from typing import Optional

import pygame

from scripts import hd

# Who speaks, line by line (the words: "talk.<scene>.<number>", from 1)
SCENES = {
    "boss_before": ("boss", "ninja", "boss", "boss"),
    "boss_after": ("boss", "boss", "ninja", "boss"),
    "rock_warden_before": ("rock_warden", "ninja", "rock_warden", "rock_warden"),
    "rock_warden_after": ("rock_warden", "ninja", "rock_warden"),
    "fire_warden_before": ("fire_warden", "ninja", "fire_warden", "fire_warden"),
    "fire_warden_after": ("fire_warden", "ninja", "fire_warden"),
    "tide_warden_before": ("tide_warden", "ninja", "tide_warden", "tide_warden"),
    "tide_warden_after": ("tide_warden", "ninja", "tide_warden"),
    "king_warden_before": ("king_warden", "ninja", "king_warden", "king_warden"),
    "king_warden_after": ("king_warden", "ninja", "king_warden"),
    "lamp_warden_before": ("lamp_warden", "ninja", "lamp_warden", "lamp_warden"),
    "lamp_warden_after": ("lamp_warden", "ninja", "lamp_warden"),
    "serpent_warden_before": ("serpent_warden", "ninja", "serpent_warden", "serpent_warden"),
    "serpent_warden_after": ("serpent_warden", "ninja", "serpent_warden"),
    "deep_warden_before": ("deep_warden", "ninja", "deep_warden", "deep_warden"),
    "deep_warden_after": ("deep_warden", "ninja", "deep_warden"),
}
LETTERS = 0.9  # letters a frame
OPEN = 10  # frames the box slides in

BOX = (420, 62)  # at the HUD's resolution
BOX_GAP = 9  # under it: the box ends below the feet of those who talk in the hall
FACE = 44
PAPER = (246, 238, 222)
INK = (20, 14, 30)
RED = (206, 44, 52)
GOLD = (255, 214, 102)
TITLE_IN, TITLE_HOLD, TITLE_OUT = 16, 74, 20


def level_line(level) -> str:
    """What the story says as `level` starts; "" for most levels."""
    from scripts.level_info import ends_chapter, level_info, level_number
    from scripts.localization import LocalizationService

    info = level_info(level)
    if not info.chapter:
        return ""
    places = [str(level_number(level))]
    if ends_chapter(level):
        places.insert(0, "end")
    for place in places:
        key = f"story.chapter_{info.chapter}.{place}"
        line = LocalizationService.get().translate(key)
        if line != key:
            return line
    return ""


class Talk:
    def __init__(self, scene: str) -> None:
        self.scene = scene
        self.line = 0
        self.age = 0  # frames this line shows
        self.open = 0  # frames since the box came
        self.done = False

    @property
    def speaker(self) -> str:
        return SCENES[self.scene][self.line]

    @property
    def text(self) -> str:
        from scripts.localization import LocalizationService

        return LocalizationService.get().translate(f"talk.{self.scene}.{self.line + 1}")

    @property
    def shown(self) -> int:
        """Letters that show so far."""
        return max(0, int((self.age - (OPEN if self.line == 0 else 0)) * LETTERS))

    def update(self) -> None:
        self.age += 1
        self.open += 1

    def next(self) -> bool:
        """A key: the whole line at once, then the next one. True as a new line starts."""
        if self.shown < len(self.text):
            self.age = 10_000
            return False
        if self.line + 1 >= len(SCENES[self.scene]):
            self.done = True
            return False
        self.line += 1
        self.age = 0
        return True

    def skip(self) -> None:
        self.done = True


def say(game, scene: str) -> None:
    """Start a conversation, where somebody is there to read it."""
    if getattr(game, "talks", False):
        game.talk = Talk(scene)


# --- drawing ---------------------------------------------------------------------
_FACES: dict = {}
_TEXTS: dict = {}


def _face(game, speaker: str) -> pygame.Surface:
    """The speaker's painted portrait; a ninja in other clothes than the clan's
    shows the head of the picture they have in the level. `FACE` px."""
    from scripts.asset_manager import AssetManager

    if speaker != "ninja":
        active = getattr(game.boss, "face_active", "boss")
        after = getattr(game.boss, "face_after", "boss_free")
        look = active if game.boss.fighting else after
    elif not getattr(game.player, "skin", 0):
        look = "ninja"
    else:
        return _head(game.player.animation.img())
    return AssetManager.get().get_image_alpha(f"story/face/{look}.png")


def _head(image: pygame.Surface) -> pygame.Surface:
    hit = _FACES.get(id(image))
    if hit is None or hit[0] is not image:
        r = image.get_bounding_rect()
        side = min(r.w, 11)
        fine = hd.drawn_twin(image)
        source, k = (image, 1) if fine is None else (fine, hd.DENSITY)
        cut = pygame.Surface((side * k, side * k), pygame.SRCALPHA)
        cut.blit(source, (0, 0), ((r.centerx - side // 2) * k, r.y * k, side * k, side * k))
        face = pygame.Surface((FACE, FACE), pygame.SRCALPHA)
        face.fill((34, 44, 74))
        face.blit(pygame.transform.scale(cut, (FACE, FACE)), (0, 0))
        hit = _FACES[id(image)] = (image, hd.plain(face))
    return hit[1]


def _label(text: str, size: int, color: tuple) -> pygame.Surface:
    from scripts.ui import UI

    key = (text, size, color)
    if key not in _TEXTS:
        if len(_TEXTS) > 300:
            _TEXTS.clear()
        _TEXTS[key] = hd.plain(UI.get_font(size).render(text, True, color))
    return _TEXTS[key]


def wrap(text: str, size: int, width: int) -> list[str]:
    """`text` in lines of at most `width` px."""
    from scripts.ui import UI

    font = UI.get_font(size)
    lines, line = [], ""
    for word in text.split():
        longer = f"{line} {word}".strip()
        if line and font.size(longer)[0] > width:
            lines.append(line)
            line = word
        else:
            line = longer
    return [*lines, line]


def render_talk(surface: pygame.Surface, game) -> Optional[pygame.Rect]:
    """The conversation's box at the bottom of the HUD layer; returns the area drawn on."""
    talk = getattr(game, "talk", None)
    if talk is None:
        return None
    from scripts.input_devices import action_label, prompt
    from scripts.localization import LocalizationService
    from scripts.transitions import ease_out_cubic

    k = ease_out_cubic(min(1.0, talk.open / OPEN))
    w, h = BOX
    box = pygame.Rect((surface.get_width() - w) // 2, round(surface.get_height() - (h + BOX_GAP) * k), w, h)
    surface.fill((*INK, 236), box)
    pygame.draw.rect(surface, RED, box, 1)
    pygame.draw.rect(surface, (*PAPER, 90), box.inflate(-4, -4), 1)
    boss = talk.speaker != "ninja"
    face = _face(game, talk.speaker)
    left = box.x + 9 if not boss else box.right - 9 - FACE
    surface.blit(face, (left, box.y + 9))
    pygame.draw.rect(surface, GOLD, (left - 1, box.y + 8, FACE + 2, FACE + 2), 1)
    x = box.x + 16 + (FACE + 4 if not boss else 0)
    width = w - FACE - 40
    who = LocalizationService.get().translate(f"talk.{talk.speaker}")
    surface.blit(_label(who.upper(), 8, GOLD), (x, box.y + 9))
    left_over = talk.shown
    for i, line in enumerate(wrap(talk.text, 8, width)):
        part = line[: max(0, left_over)]
        left_over -= len(line) + 1
        if part:
            surface.blit(_label(part, 8, PAPER), (x, box.y + 23 + i * 11))
    if talk.shown >= len(talk.text) and talk.open // 18 % 2 == 0:
        key = _label(prompt("select"), 8, GOLD)
        surface.blit(key, (x + width - key.get_width(), box.bottom - 13))
    skip = f"{action_label('pause_toggle')} {LocalizationService.get().translate('story.skip')}"
    surface.blit(_label(skip, 8, (132, 118, 140)), (x, box.bottom - 13))
    return box.inflate(2, 2)


def render_title(surface: pygame.Surface, game) -> Optional[pygame.Rect]:
    """The boss's name as he wakes: two characters written with a brush, his
    name under them; returns the area drawn on."""
    boss = getattr(game, "boss", None)
    age = getattr(boss, "title", 0)
    if boss is None or not 0 < age < TITLE_IN + TITLE_HOLD + TITLE_OUT:
        return None
    from scripts.asset_manager import AssetManager
    from scripts.localization import LocalizationService
    from scripts.transitions import ease_out_cubic

    fade = min(1.0, (TITLE_IN + TITLE_HOLD + TITLE_OUT - age) / TITLE_OUT)
    alpha = round(255 * fade)
    middle = surface.get_width() // 2
    y = 44
    area = pygame.Rect(middle - 130, y - 6, 260, 92)
    band = _TEXTS.get("band")
    if band is None:
        band = _TEXTS["band"] = pygame.Surface(area.size, pygame.SRCALPHA)
        for i in range(area.w):
            edge = 1 - abs(i + 0.5 - area.w / 2) / (area.w / 2)
            band.fill((18, 6, 20, int(190 * min(1.0, edge * 1.8))), (i, 0, 1, area.h))
    band.set_alpha(alpha)
    surface.blit(band, area)
    assets = AssetManager.get()
    for i, sign in enumerate(getattr(boss, "title_signs", ("gate", "guard"))):
        start = i * 7
        k = ease_out_cubic(min(1.0, max(0.0, (age - start) / TITLE_IN)))
        if k <= 0:
            continue
        brush = assets.get_image_alpha(f"brush/{sign}.png")
        w = brush.get_width()
        # Written from the top down
        part = max(1, round(brush.get_height() * k))
        brush.set_alpha(alpha)
        surface.blit(brush, (middle - w - 2 + i * (w + 4), y), (0, 0, w, part))
    name = _label(LocalizationService.get().translate(f"boss.{boss.kind}").upper(), 16, GOLD)
    name.set_alpha(alpha if age > TITLE_IN else 0)
    surface.blit(name, (middle - name.get_width() // 2, y + 60))
    return area


__all__ = ["SCENES", "Talk", "level_line", "render_talk", "render_title", "say", "wrap"]
