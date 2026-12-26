"""Pixel pictures of keys and controller buttons, for the hints and the Controls screen.

A glyph is a text: the label of a key ("SPACE", "UP", "L SHIFT"; the arrow keys
are drawn as arrows) or, for a controller, "<family>:<button>" as in
"playstation:south" (scripts/input_devices.py names families and buttons).
"mouse:1" is a mouse with that button (pygame's number) lit.
"pad:stick" is the left stick pushed left and right. "touch:south" is the button
on a phone's screen, which "touch:<icon>" names by its picture (scripts/touch_controls.py).
`draw` makes a small surface of the given height; scale it up by whole numbers.
"""

from __future__ import annotations

from typing import Dict, List, Sequence, Tuple

import pygame

from scripts.bindings import MOUSE, Input
from scripts.input_devices import BUTTON_LABELS, key_label
from scripts.touch_controls import ICONS, icon_of

Glyph = str
LegendItem = Tuple[Sequence[Glyph], str]  # the keys or buttons, and what they do
RGB = Tuple[int, int, int]

LABEL_SIZE = 8  # the pixel font's own size
CAP_FACE = (236, 231, 214)
CAP_SIDE = (122, 116, 104)
CAP_EDGE = (34, 30, 40)
PAD_FACE = (58, 66, 88)
PAD_SIDE = (34, 40, 58)
PAD_EDGE = (14, 17, 28)
PAD_TEXT = (240, 244, 252)
PAD_LIT = (255, 204, 88)
TOUCH_RIM = (118, 226, 255)
MOUSE_LIT = (232, 96, 64)
ARROWS = {"LEFT", "RIGHT", "UP", "DOWN"}
FACE = ("south", "east", "west", "north")

# Colors of the face buttons, where the maker prints them in color
FACE_COLORS: Dict[str, Dict[str, RGB]] = {
    "playstation": {
        "south": (132, 178, 255),
        "east": (255, 112, 112),
        "west": (255, 150, 214),
        "north": (96, 226, 176),
    },
    "xbox": {"south": (126, 220, 96), "east": (255, 104, 96), "west": (96, 168, 255), "north": (255, 206, 72)},
}

_cache: Dict[Tuple[Glyph, int], pygame.Surface] = {}
_legends: Dict[tuple, pygame.Surface] = {}


def glyph_of(inp: Input, family: str = "generic") -> Glyph:
    """The glyph of a key, or of a button on a controller of `family`."""
    if isinstance(inp, str):
        return f"{family}:{inp}"
    return next((f"mouse:{button}" for button, key in MOUSE.items() if key == inp), key_label(inp))


def draw(glyph: Glyph, height: int) -> pygame.Surface:
    """`glyph` as a surface `height` px tall (cached: do not draw on it)."""
    key = (glyph, height)
    surf = _cache.get(key)
    if surf is None:
        family, _, button = glyph.partition(":")
        if family == "mouse":
            surf = _mouse(int(button), height)
        elif button == "stick":
            surf = _stick(height)
        elif button.startswith("dpad_"):
            surf = _dpad(button[5:].upper(), height)
        elif button == "stick_down":
            surf = _stick(height, down=True)
        elif family == "touch":
            surf = _touch_button(ICONS[icon_of(button) or button], height)
        elif button in FACE:
            surf = _face_button(family, button, height)
        elif button:
            surf = _cap(BUTTON_LABELS[family][button], height, PAD_FACE, PAD_SIDE, PAD_EDGE, PAD_TEXT)
        else:
            surf = _cap(glyph, height, CAP_FACE, CAP_SIDE, CAP_EDGE, CAP_EDGE)
        if len(_cache) >= 256:
            _cache.clear()
        _cache[key] = surf
    return surf


def draw_legend(items: Sequence[LegendItem], size: int, color: RGB) -> pygame.Surface:
    """A line of keys and what they do ("[W] Jump  [SPACE] Dash"), text in font `size` (cached)."""
    from scripts.ui import UI

    key = (tuple((tuple(glyphs), text) for glyphs, text in items), size, color)
    line = _legends.get(key)
    if line is not None:
        return line
    font, height = UI.get_font(size), 16
    parts: List[Tuple[int, pygame.Surface]] = []  # (space before it, picture)
    for i, (glyphs, text) in enumerate(items):
        space = 16 if i else 0
        for glyph in glyphs:
            parts.append((space, draw(glyph, height)))
            space = 2
        parts.append((space + 3 if glyphs else space, font.render(text, True, color)))
    line = pygame.Surface((sum(s + p.get_width() for s, p in parts), height), pygame.SRCALPHA)
    x = 0
    for space, part in parts:
        line.blit(part, (x + space, (height - part.get_height()) // 2))
        x += space + part.get_width()
    if len(_legends) >= 32:
        _legends.clear()
    _legends[key] = line
    return line


def _font() -> pygame.font.Font:
    from scripts.ui import UI

    return UI.get_font(LABEL_SIZE)


def _arrow(surf: pygame.Surface, rect: pygame.Rect, direction: str, color: RGB) -> None:
    cx, cy = rect.center
    r = max(2, min(rect.w, rect.h) // 4)
    points = {
        "LEFT": [(cx - r, cy), (cx + r - 1, cy - r), (cx + r - 1, cy + r)],
        "RIGHT": [(cx + r, cy), (cx - r + 1, cy - r), (cx - r + 1, cy + r)],
        "UP": [(cx, cy - r), (cx - r, cy + r - 1), (cx + r, cy + r - 1)],
        "DOWN": [(cx, cy + r), (cx - r, cy - r + 1), (cx + r, cy - r + 1)],
    }[direction]
    pygame.draw.polygon(surf, color, points)


def _cap(label: str, height: int, face_color: RGB, side_color: RGB, edge: RGB, ink: RGB) -> pygame.Surface:
    """A key or shoulder button `height` px tall (its side included) with `label` on it."""
    text = None if label in ARROWS else _font().render(label, False, ink)
    w = max(height, (text.get_width() if text else 0) + 6)
    cap = pygame.Surface((w, height), pygame.SRCALPHA)
    side = 2
    pygame.draw.rect(cap, edge, cap.get_rect(), border_radius=3)
    pygame.draw.rect(cap, side_color, cap.get_rect().inflate(-2, -2), border_radius=2)
    face = pygame.Rect(1, 1, w - 2, height - 2 - side)
    pygame.draw.rect(cap, face_color, face, border_radius=2)
    if text is None:
        _arrow(cap, face, label, ink)
    else:
        cap.blit(text, text.get_rect(center=face.center))
    return cap


def _disc(size: int) -> pygame.Surface:
    """A round controller button without anything on it."""
    surf = pygame.Surface((size, size), pygame.SRCALPHA)
    for color, rect in (
        (PAD_EDGE, pygame.Rect(0, 0, size, size)),
        (PAD_SIDE, pygame.Rect(1, 1, size - 2, size - 2)),
        (PAD_FACE, pygame.Rect(1, 1, size - 2, size - 4)),
    ):
        pygame.draw.ellipse(surf, color, rect)
    return surf


def _face_button(family: str, button: str, size: int) -> pygame.Surface:
    surf = _disc(size)
    color = FACE_COLORS.get(family, {}).get(button, PAD_TEXT)
    cx, cy = size // 2, size // 2 - 1
    if family != "playstation":
        text = _font().render(BUTTON_LABELS[family][button], False, color)
        box = text.get_bounding_rect()
        surf.blit(text, (cx - box.w // 2 - box.x, cy - box.h // 2 - box.y))
        return surf
    r = max(2, size // 4 - 1)
    if button == "south":
        for d in range(-r, r + 1):
            surf.fill(color, (cx + d, cy + d, 1, 1))
            surf.fill(color, (cx + d, cy - d, 1, 1))
    elif button == "east":
        # A ring by hand: pygame's circle this small is a diamond
        for a in range(-r + 1, r):
            for x, y in ((a, -r - 1), (a, r + 1), (-r - 1, a), (r + 1, a)):
                surf.fill(color, (cx + x, cy + y, 1, 1))
        for x, y in ((-r, -r), (r, -r), (-r, r), (r, r)):
            surf.fill(color, (cx + x, cy + y, 1, 1))
    elif button == "west":
        pygame.draw.rect(surf, color, (cx - r, cy - r, 2 * r + 1, 2 * r + 1), 1)
    else:
        pygame.draw.polygon(surf, color, [(cx, cy - r - 1), (cx - r, cy + r - 1), (cx + r, cy + r - 1)], 1)
    return surf


def _touch_button(icon: Sequence[str], size: int) -> pygame.Surface:
    """A button of the on-screen controls; a small one is square, for its icon to fit in."""
    surf = pygame.Surface((size, size), pygame.SRCALPHA)
    radius = size // 2 if size >= 18 else 4
    pygame.draw.rect(surf, TOUCH_RIM, surf.get_rect(), border_radius=radius)
    pygame.draw.rect(surf, PAD_SIDE, surf.get_rect().inflate(-2, -2), border_radius=radius - 1)
    left = top = (size - len(icon)) // 2
    for y, row in enumerate(icon):
        for x, dot in enumerate(row):
            if dot == "#":
                surf.set_at((left + x, top + y), PAD_TEXT)
    return surf


def _mouse(button: int, height: int) -> pygame.Surface:
    """A mouse seen from above with `button` lit; the thumb buttons have their number beside it."""
    w = height * 5 // 7 | 1  # odd, so the wheel sits in the middle
    text = _font().render({6: "4", 7: "5"}[button], False, PAD_TEXT) if button in (6, 7) else None
    side = 1 if text else 0  # the thumb buttons stick out on the left
    surf = pygame.Surface((side + w + (text.get_width() + 1 if text else 0), height), pygame.SRCALPHA)
    body = pygame.Rect(side, 0, w, height)
    pygame.draw.rect(surf, CAP_EDGE, body, border_radius=4)
    face = body.inflate(-2, -2)
    pygame.draw.rect(surf, CAP_SIDE, face, border_radius=3)
    pygame.draw.rect(surf, CAP_FACE, (face.x, face.y, face.w, face.h - 1), border_radius=3)
    split = height // 2 - 1  # where the buttons end
    if button in (1, 3):
        corner = "border_top_left_radius" if button == 1 else "border_top_right_radius"
        left = face.x if button == 1 else body.centerx + 1
        pygame.draw.rect(surf, MOUSE_LIT, (left, face.y, face.w // 2, split - face.y), **{corner: 3})
    surf.fill(CAP_EDGE, (face.x, split, face.w, 1))
    surf.fill(CAP_EDGE, (body.centerx, face.y, 1, split - face.y))
    if button == 2:
        surf.fill(CAP_EDGE, (body.centerx - 2, face.y, 5, split - face.y))
        surf.fill(MOUSE_LIT, (body.centerx - 1, face.y + 1, 3, split - face.y - 1))
    if text:
        y = split + (3 if button == 6 else -2)
        surf.fill(CAP_EDGE, (0, y - 1, 4, 5))
        surf.fill(MOUSE_LIT, (1, y, 2, 3))
        surf.blit(text, (side + w + 1, (height - text.get_height()) // 2))
    return surf


def _dpad(direction: str, size: int) -> pygame.Surface:
    """The D-pad cross with the pressed arm lit ("SIDES": left and right)."""
    surf = pygame.Surface((size, size), pygame.SRCALPHA)
    arm = max(4, size // 3)
    lo, mid = (size - arm) // 2, size - (size - arm) // 2 * 2
    bars = [pygame.Rect(lo, 0, mid, size), pygame.Rect(0, lo, size, mid)]
    for bar in bars:
        pygame.draw.rect(surf, PAD_EDGE, bar, border_radius=1)
    for bar in bars:
        pygame.draw.rect(surf, PAD_FACE, bar.inflate(-2, -2))
    arms = {
        "UP": pygame.Rect(lo + 1, 1, mid - 2, lo),
        "DOWN": pygame.Rect(lo + 1, size - 1 - lo, mid - 2, lo),
        "LEFT": pygame.Rect(1, lo + 1, lo, mid - 2),
        "RIGHT": pygame.Rect(size - 1 - lo, lo + 1, lo, mid - 2),
    }
    for lit in ("LEFT", "RIGHT") if direction == "SIDES" else (direction,):
        surf.fill(PAD_LIT, arms[lit])
    return surf


def _stick(size: int, down: bool = False) -> pygame.Surface:
    """The left stick seen from above, with arrows where it is pushed."""
    side = 0 if down else size // 2
    surf = pygame.Surface((size + 2 * side, size), pygame.SRCALPHA)
    disc = _disc(size)
    pygame.draw.circle(disc, PAD_SIDE, (size // 2, size // 2 - 1), max(2, size // 4), 1)
    surf.blit(disc, (side, 0))
    if down:
        _arrow(surf, pygame.Rect(0, size // 3, size, size - size // 3), "DOWN", PAD_LIT)
    else:
        box = pygame.Rect(0, 0, side, size)
        _arrow(surf, box, "LEFT", PAD_LIT)
        _arrow(surf, box.move(size + side, 0), "RIGHT", PAD_LIT)
    return surf
