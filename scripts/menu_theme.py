"""Shared visual language for all menus — aligned with hud.py, PauseState & ResultScreen.

Provides cached double-framed translucent cards, gliding selection bars,
segmented pills/tabs, progress bars, and crisp procedural pixel-art icons
(padlocks, medals, checkmarks, status dots) so every menu matches the
in-game HUD and Pause/Result screens with zero blurry downscaled PNGs.
"""

from __future__ import annotations

from typing import Dict, Optional, Sequence, Tuple

import pygame

from scripts import gpu_renderer, web_runtime

ColorRGB = Tuple[int, int, int]
ColorRGBA = Tuple[int, int, int, int]

# Core palette (shared with hud.py, PauseState, OptionsState & ResultScreen)
PANEL_BG: ColorRGBA = (8, 12, 24, 212)
PANEL_BG_DEEP: ColorRGBA = (10, 15, 28, 224)
PANEL_OUTER: ColorRGBA = (6, 9, 18, 245)
PANEL_INNER: ColorRGBA = (168, 206, 234, 155)
PANEL_HIGHLIGHT: ColorRGBA = (255, 255, 255, 34)
SHADOW_COLOR: ColorRGBA = (0, 0, 0, 96)

ACCENT: ColorRGB = (68, 157, 209)
ACCENT_RIM: ColorRGBA = (68, 157, 209, 175)
BAR_ACCENT: ColorRGB = (221, 110, 66)  # UI.SELECTOR_COLOR
BAR_FILL: ColorRGB = (68, 157, 209)
BAR_ALPHA: int = 52
DIVIDER_COLOR: ColorRGBA = (146, 188, 220, 96)

TEXT_PRIMARY: ColorRGB = (244, 246, 252)
TEXT_MUTED: ColorRGB = (150, 175, 200)
TEXT_LOCKED: ColorRGB = (96, 114, 136)

COIN_GOLD: ColorRGB = (255, 218, 92)
READY_CYAN: ColorRGB = (118, 226, 255)
SUCCESS_GREEN: ColorRGB = (106, 236, 146)
WARN_RED: ColorRGB = (255, 114, 108)
AMBER: ColorRGB = (255, 204, 88)

PILL_BG: ColorRGBA = (18, 26, 44, 215)
PILL_ACTIVE_BG: ColorRGBA = (32, 92, 126, 225)
PILL_SUCCESS_BG: ColorRGBA = (24, 86, 62, 220)
PILL_WARN_BG: ColorRGBA = (96, 30, 34, 220)
PILL_GOLD_BG: ColorRGBA = (96, 72, 20, 220)
BAR_TRACK_BG: ColorRGBA = (20, 28, 46, 230)

# Medal palette: (fill, highlight, shade, ribbon)
MEDAL_COLORS: Dict[str, Tuple[ColorRGB, ColorRGB, ColorRGB, ColorRGB]] = {
    "gold": ((255, 214, 82), (255, 246, 182), (176, 122, 26), (218, 68, 68)),
    "silver": ((208, 224, 240), (244, 250, 255), (118, 138, 162), (68, 157, 209)),
    "bronze": ((218, 138, 84), (248, 192, 146), (128, 72, 38), (116, 168, 92)),
    "none": ((42, 52, 72), (62, 74, 98), (24, 30, 44), (36, 44, 62)),
}

MEDAL_TEXT_COLORS: Dict[str, ColorRGB] = {
    "gold": (255, 218, 92),
    "silver": (216, 230, 244),
    "bronze": (232, 158, 104),
    "none": TEXT_LOCKED,
}

# Bounded module caches (prevent per-frame alpha surface allocations)
_CARD_CACHE: Dict[Tuple, Tuple[pygame.Surface, pygame.Surface]] = {}
_BAR_CACHE: Dict[Tuple, pygame.Surface] = {}
_PILL_CACHE: Dict[Tuple, pygame.Surface] = {}
_ICON_CACHE: Dict[Tuple, pygame.Surface] = {}
_COIN_CACHE: Dict[int, Optional[pygame.Surface]] = {}

_MAX_CACHE = 96


def _cache_put(cache: dict, key: tuple, value) -> None:
    if len(cache) >= _MAX_CACHE:
        cache.pop(next(iter(cache)))
    cache[key] = value


def draw_card(
    surface: pygame.Surface,
    rect: pygame.Rect,
    *,
    bg: ColorRGBA = PANEL_BG,
    rim: ColorRGBA = ACCENT_RIM,
    shadow_offset: int = 8,
    radius: int = 4,
) -> None:
    """Draw a double-framed translucent menu card with drop shadow and top sheen."""
    w, h = max(4, rect.w), max(4, rect.h)
    key = (w, h, bg, rim, radius)
    cached = _CARD_CACHE.get(key)
    if cached is None:
        card = pygame.Surface((w, h), pygame.SRCALPHA)
        inner = pygame.Rect(1, 1, w - 2, h - 2)
        pygame.draw.rect(card, bg, inner, border_radius=radius)
        pygame.draw.rect(card, PANEL_OUTER, card.get_rect(), width=2, border_radius=radius + 1)
        pygame.draw.rect(card, rim, inner.inflate(-4, -4), width=2, border_radius=max(1, radius - 1))
        if w > 16:
            pygame.draw.line(card, PANEL_HIGHLIGHT, (6, 4), (w - 7, 4))
        shadow = pygame.Surface((w, h), pygame.SRCALPHA)
        pygame.draw.rect(shadow, SHADOW_COLOR, shadow.get_rect(), border_radius=radius + 1)
        cached = (card, shadow)
        _cache_put(_CARD_CACHE, key, cached)
    card, shadow = cached
    if shadow_offset > 0:
        surface.blit(shadow, rect.move(shadow_offset, shadow_offset))
    surface.blit(card, rect)


def draw_pill(
    surface: pygame.Surface,
    rect: pygame.Rect,
    *,
    bg: ColorRGBA = PILL_BG,
    border: ColorRGBA = PANEL_INNER,
    radius: int = 4,
    outer_border: bool = True,
) -> None:
    """Draw a crisp HUD-style pill (tabs, tags, badges, coin counter, buttons)."""
    w, h = max(4, rect.w), max(4, rect.h)
    key = (w, h, bg, border, radius, outer_border)
    pill = _PILL_CACHE.get(key)
    if pill is None:
        pill = pygame.Surface((w, h), pygame.SRCALPHA)
        inner = pill.get_rect().inflate(-2, -2) if outer_border else pill.get_rect()
        pygame.draw.rect(pill, bg, inner, border_radius=radius)
        if outer_border:
            pygame.draw.rect(pill, PANEL_OUTER, pill.get_rect(), width=1, border_radius=radius + 1)
        pygame.draw.rect(pill, border, inner, width=2 if h >= 28 else 1, border_radius=radius)
        if inner.w > 8:
            pygame.draw.line(pill, PANEL_HIGHLIGHT, (inner.x + 3, inner.y + 1), (inner.right - 4, inner.y + 1))
        _cache_put(_PILL_CACHE, key, pill)
    surface.blit(pill, rect)


def draw_selection_bar(
    surface: pygame.Surface,
    rect: pygame.Rect,
    *,
    accent: ColorRGB = BAR_ACCENT,
    fill: ColorRGB = BAR_FILL,
    alpha: int = BAR_ALPHA,
    edge_w: int = 4,
) -> None:
    """Draw the gliding selection highlight bar (PauseState / ResultScreen style)."""
    w, h = max(8, rect.w), max(4, rect.h)
    key = (w, h, accent, fill, alpha, edge_w)
    bar = _BAR_CACHE.get(key)
    if bar is None:
        bar = pygame.Surface((w, h), pygame.SRCALPHA)
        bar.fill((*fill, alpha))
        bar.fill((*accent, 225), (0, 0, edge_w, h))
        # Subtle top & bottom hairlines for crisp separation
        bar.fill((*fill, min(255, alpha + 45)), (edge_w, 0, w - edge_w, 1))
        bar.fill((*fill, min(255, alpha + 30)), (edge_w, h - 1, w - edge_w, 1))
        _cache_put(_BAR_CACHE, key, bar)
    surface.blit(bar, rect)


def draw_divider(surface: pygame.Surface, x1: int, x2: int, y: int, color: ColorRGBA = DIVIDER_COLOR) -> None:
    """Horizontal translucent accent rule inside cards."""
    w = x2 - x1
    if w <= 0:
        return
    if gpu_renderer.is_gpu_surface(surface):
        surface.fill_blend(color, (x1, y, w, 2))  # type: ignore[attr-defined]
        return
    rule = pygame.Surface((w, 2), pygame.SRCALPHA)
    rule.fill(color)
    surface.blit(rule, (x1, y))


def draw_progress_bar(
    surface: pygame.Surface,
    rect: pygame.Rect,
    fraction: float,
    *,
    fill_color: ColorRGB = READY_CYAN,
    secondary_fraction: Optional[float] = None,
    secondary_color: ColorRGB = (52, 86, 120),
) -> None:
    """Crisp pixel progress bar with optional secondary (e.g. unlocked vs cleared) fill."""
    gpu_renderer.draw_rect(surface, BAR_TRACK_BG, rect, border_radius=2)
    if secondary_fraction is not None:
        sec_w = round(rect.w * max(0.0, min(1.0, secondary_fraction)))
        if sec_w > 0:
            gpu_renderer.draw_rect(
                surface, secondary_color, pygame.Rect(rect.x, rect.y, sec_w, rect.h), border_radius=2
            )
    fill_w = round(rect.w * max(0.0, min(1.0, fraction)))
    if fill_w > 0:
        gpu_renderer.draw_rect(surface, fill_color, pygame.Rect(rect.x, rect.y, fill_w, rect.h), border_radius=2)
        if rect.h >= 6:
            gpu_renderer.draw_line(
                surface, (255, 255, 255), (rect.x + 1, rect.y + 1), (rect.x + fill_w - 2, rect.y + 1)
            )
    gpu_renderer.draw_rect(surface, (118, 166, 204), rect, width=1, border_radius=2)


def draw_media_frame(
    surface: pygame.Surface,
    content_rect: pygame.Rect,
    *,
    border_color: ColorRGB = ACCENT,
) -> pygame.Rect:
    """Double-framed pixel bezel around a level thumbnail or item preview stage."""
    outer = content_rect.inflate(8, 8)
    gpu_renderer.draw_rect(surface, (6, 9, 18), outer, border_radius=3)
    gpu_renderer.draw_rect(surface, (18, 26, 44), content_rect.inflate(4, 4), border_radius=2)
    gpu_renderer.draw_rect(surface, border_color, outer.inflate(-2, -2), width=2, border_radius=2)
    return outer


# ---------------------------------------------------------------------------
# Crisp procedural pixel-art icons (replaces blurry downscaled PNG padlocks)
# ---------------------------------------------------------------------------


def _build_pixel_icon(pattern: list[str], palette: Dict[str, ColorRGB], scale: int = 2) -> pygame.Surface:
    """Render an ASCII pixel grid with a crisp 1-game-pixel dark outline, scaled cleanly."""
    h = len(pattern)
    w = max(len(row) for row in pattern)
    raw = pygame.Surface((w + 2, h + 2), pygame.SRCALPHA)
    outline = (8, 10, 18, 255)
    # 1px outline around all non-empty pixels
    filled = set()
    for y, row in enumerate(pattern):
        for x, ch in enumerate(row):
            if ch != "." and ch in palette:
                filled.add((x, y))
    for x, y in filled:
        for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            if (x + ox, y + oy) not in filled:
                raw.set_at((x + 1 + ox, y + 1 + oy), outline)
    for x, y in filled:
        raw.set_at((x + 1, y + 1), (*palette[pattern[y][x]], 255))
    if scale <= 1:
        return raw
    return pygame.transform.scale(raw, (raw.get_width() * scale, raw.get_height() * scale))


def pixel_lock_icon(locked: bool = True, scale: int = 2) -> pygame.Surface:
    """Crisp pixel-art padlock (closed slate when locked, open gold/cyan when unlocked)."""
    key = ("lock", locked, scale)
    surf = _ICON_CACHE.get(key)
    if surf is None:
        if locked:
            pattern = [
                "..SSSSS..",
                ".S.....S.",
                ".S.....S.",
                ".S.....S.",
                "BBBBBBBBB",
                "BHHHHHHHB",
                "BHHHKHHHB",
                "BHHHKHHHB",
                "BDDDDDDDB",
                "BBBBBBBBB",
            ]
            palette = {
                "S": (152, 170, 192),
                "B": (92, 108, 130),
                "H": (122, 140, 164),
                "D": (70, 84, 104),
                "K": (24, 30, 46),
            }
        else:
            pattern = [
                "....SSSS.",
                "...S....S",
                "...S.....",
                "...S.....",
                "BBBBBBBBB",
                "BHHHHHHHB",
                "BHHHKHHHB",
                "BHHHKHHHB",
                "BDDDDDDDB",
                "BBBBBBBBB",
            ]
            palette = {
                "S": (176, 224, 250),
                "B": (68, 157, 209),
                "H": (118, 212, 248),
                "D": (46, 114, 158),
                "K": (16, 28, 46),
            }
        surf = _build_pixel_icon(pattern, palette, scale)
        _cache_put(_ICON_CACHE, key, surf)
    return surf


def pixel_medal_icon(tier: str = "gold", scale: int = 2) -> pygame.Surface:
    """Crisp 9x11 pixel-art medal (gold, silver, bronze, or empty slot 'none')."""
    tier = tier if tier in MEDAL_COLORS else "none"
    key = ("medal", tier, scale)
    surf = _ICON_CACHE.get(key)
    if surf is None:
        fill, hi, shade, ribbon = MEDAL_COLORS[tier]
        pattern = [
            ".RR...RR.",
            "..RR.RR..",
            "...RRR...",
            "..DHHHD..",
            ".DHFFFHD.",
            ".DFFSFFD.",
            ".DFFFFFD.",
            ".DFFFFSD.",
            "..DDFDD..",
            "...DDD...",
        ]
        palette = {
            "R": ribbon,
            "F": fill,
            "H": hi,
            "S": hi if tier != "none" else shade,
            "D": shade,
        }
        surf = _build_pixel_icon(pattern, palette, scale)
        _cache_put(_ICON_CACHE, key, surf)
    return surf


def pixel_check_icon(color: ColorRGB = SUCCESS_GREEN, scale: int = 2) -> pygame.Surface:
    """Crisp pixel checkmark for owned/equipped/cleared status."""
    key = ("check", color, scale)
    surf = _ICON_CACHE.get(key)
    if surf is None:
        hi: ColorRGB = (min(255, color[0] + 45), min(255, color[1] + 45), min(255, color[2] + 45))
        pattern = [
            ".......HH",
            "......HHC",
            ".....HHC.",
            "H...HHC..",
            "HH.HHC...",
            ".HHHC....",
            "..CC.....",
        ]
        surf = _build_pixel_icon(pattern, {"C": color, "H": hi}, scale)
        _cache_put(_ICON_CACHE, key, surf)
    return surf


def pixel_play_icon(color: ColorRGB = READY_CYAN, scale: int = 2) -> pygame.Surface:
    """Crisp pixel play triangle for unlocked-but-uncleared levels."""
    key = ("play", color, scale)
    surf = _ICON_CACHE.get(key)
    if surf is None:
        hi: ColorRGB = (min(255, color[0] + 45), min(255, color[1] + 45), min(255, color[2] + 45))
        pattern = [
            "HH......",
            "HHC.....",
            "HHCC....",
            "HHCCC...",
            "HHCC....",
            "HHC.....",
            "HH......",
        ]
        surf = _build_pixel_icon(pattern, {"C": color, "H": hi}, scale)
        _cache_put(_ICON_CACHE, key, surf)
    return surf


def pixel_close_icon(color: ColorRGB = TEXT_MUTED, scale: int = 2) -> pygame.Surface:
    """Crisp pixel "x" that closes a card."""
    key = ("close", color, scale)
    surf = _ICON_CACHE.get(key)
    if surf is None:
        surf = _build_pixel_icon(["C...C", ".C.C.", "..C..", ".C.C.", "C...C"], {"C": color}, scale)
        _cache_put(_ICON_CACHE, key, surf)
    return surf


def pixel_download_icon(color: ColorRGB = READY_CYAN, scale: int = 2) -> pygame.Surface:
    """Crisp pixel arrow down onto a line, for an update."""
    key = ("download", color, scale)
    surf = _ICON_CACHE.get(key)
    if surf is None:
        pattern = [
            "...CC...",
            "...CC...",
            "...CC...",
            ".CCCCCC.",
            "..CCCC..",
            "...CC...",
            "........",
            "CCCCCCCC",
        ]
        surf = _build_pixel_icon(pattern, {"C": color}, scale)
        _cache_put(_ICON_CACHE, key, surf)
    return surf


def pixel_warning_icon(color: ColorRGB = COIN_GOLD, scale: int = 2) -> pygame.Surface:
    """Crisp pixel warning triangle, for something that went wrong."""
    key = ("warning", color, scale)
    surf = _ICON_CACHE.get(key)
    if surf is None:
        pattern = [
            "....C....",
            "...CCC...",
            "...C.C...",
            "..CC.CC..",
            "..CC.CC..",
            ".CCCCCCC.",
            ".CCC.CCC.",
            "CCCCCCCCC",
        ]
        surf = _build_pixel_icon(pattern, {"C": color}, scale)
        _cache_put(_ICON_CACHE, key, surf)
    return surf


def pixel_status_dot(color: ColorRGB, scale: int = 2) -> pygame.Surface:
    """Crisp pixel status indicator dot (online/hosting/offline)."""
    key = ("dot", color, scale)
    surf = _ICON_CACHE.get(key)
    if surf is None:
        hi: ColorRGB = (min(255, color[0] + 60), min(255, color[1] + 60), min(255, color[2] + 60))
        shade: ColorRGB = (max(0, color[0] - 50), max(0, color[1] - 50), max(0, color[2] - 50))
        pattern = [
            ".HHH.",
            "HHCCC",
            "HCCCC",
            "CCCDD",
            ".DDD.",
        ]
        surf = _build_pixel_icon(pattern, {"C": color, "H": hi, "D": shade}, scale)
        _cache_put(_ICON_CACHE, key, surf)
    return surf


def pixel_coin_icon(height: int = 20) -> Optional[pygame.Surface]:
    """Nearest-neighbor scaled coin sprite with 1px dark outline (matching hud.py)."""
    if height in _COIN_CACHE:
        return _COIN_CACHE[height]
    try:
        img = pygame.image.load("data/images/collectables/coin/0.png")
        if pygame.display.get_surface() is not None:
            img = img.convert_alpha()
        w = max(1, round(img.get_width() * height / max(1, img.get_height())))
        scaled = pygame.transform.scale(img, (w, height))
        out = pygame.Surface((w + 2, height + 2), pygame.SRCALPHA)
        mask = pygame.mask.from_surface(scaled)
        edge = mask.to_surface(setcolor=(8, 10, 18, 255), unsetcolor=(0, 0, 0, 0))
        for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            out.blit(edge, (1 + ox, 1 + oy))
        out.blit(scaled, (1, 1))
        _COIN_CACHE[height] = out
    except Exception:
        _COIN_CACHE[height] = None
    return _COIN_CACHE[height]


def draw_coin_pill(
    surface: pygame.Surface,
    coins: int,
    x: int,
    y: int,
    *,
    align: str = "right",
    highlight: bool = False,
) -> pygame.Rect:
    """HUD-style coin balance pill for menu headers."""
    return draw_count_pill(surface, pixel_coin_icon(20), f"{coins:,}", x, y, align=align, highlight=highlight)


def draw_count_pill(
    surface: pygame.Surface,
    icon: Optional[pygame.Surface],
    txt: str,
    x: int,
    y: int,
    *,
    align: str = "right",
    highlight: bool = False,
) -> pygame.Rect:
    """What the player has gathered, in a menu's header: `icon` and how many."""
    from scripts.ui import UI

    font = UI.get_font(18)
    tw, th = font.size(txt)
    ic_w = icon.get_width() if icon is not None else 0
    pad_x = 12
    gap = 8 if icon is not None else 0
    pill_w = pad_x * 2 + ic_w + gap + tw
    pill_h = 34
    rx = x - pill_w if align == "right" else (x - pill_w // 2 if align == "center" else x)
    rect = pygame.Rect(rx, y, pill_w, pill_h)
    border = (*WARN_RED, 230) if highlight else (*COIN_GOLD, 185)
    bg = PILL_WARN_BG if highlight else PANEL_BG_DEEP
    draw_pill(surface, rect, bg=bg, border=border, radius=4)
    cx = rect.x + pad_x
    if icon is not None:
        surface.blit(icon, (cx, rect.centery - icon.get_height() // 2))
        cx += ic_w + gap
    UI.draw_text_with_outline(
        surface=surface,
        font=font,
        text=txt,
        x=cx,
        y=rect.centery - th // 2 - 1,
        text_color=WARN_RED if highlight else COIN_GOLD,
        scale=2,
    )
    return rect


def draw_tab(
    surface: pygame.Surface,
    rect: pygame.Rect,
    text: str,
    *,
    active: bool,
    hovered: bool = False,
    color: ColorRGB = TEXT_MUTED,
) -> None:
    """One of a menu's tabs. Only the open one is a shape, the others are words in `color`."""
    from scripts.ui import UI

    if active:
        draw_pill(surface, rect, bg=PILL_ACTIVE_BG, border=(*BAR_ACCENT, 240), radius=4)
    UI.draw_text_with_outline(
        surface,
        UI.get_font(16),
        text,
        *rect.center,
        TEXT_PRIMARY if active or hovered else color,
        center=True,
        scale=2,
    )


def draw_button(
    surface: pygame.Surface,
    rect: pygame.Rect,
    prompt: str,
    text: str,
    *,
    ready: bool = True,
    hovered: bool = False,
    extra: int = 0,
) -> int:
    """A button: the key that presses it (`prompt`, not on a touch screen) and what it does.

    Quiet unless `ready`. Leaves `extra` px free after the text and returns
    where they begin, for what the button costs.
    """
    from scripts.input_devices import DEVICES
    from scripts.ui import UI

    bg = PILL_ACTIVE_BG if ready else PILL_BG
    rim = (*BAR_ACCENT, 240) if hovered else ((*READY_CYAN, 200) if ready else (*TEXT_MUTED, 90))
    draw_pill(surface, rect, bg=bg, border=rim, radius=5)

    font, key_font = UI.get_font(16), UI.get_font(12)
    key = "" if DEVICES.touch else prompt
    gap = 14
    widths = [key_font.size(key)[0] if key else 0, font.size(text)[0], extra]
    x = rect.centerx - (sum(widths) + gap * (sum(map(bool, widths)) - 1)) // 2
    if key:
        color = READY_CYAN if ready else TEXT_MUTED
        UI.draw_text_with_outline(surface, key_font, key, x, rect.centery - key_font.get_height() // 2, color, scale=1)
        x += widths[0] + gap
    color = TEXT_PRIMARY if ready else TEXT_MUTED
    UI.draw_text_with_outline(surface, font, text, x, rect.centery - font.get_height() // 2 - 1, color, scale=2)
    return x + widths[1] + gap


def format_time_ms(ms: int | float | None) -> str:
    """Format milliseconds as MM:SS.CC, or '--:--.--' when None."""
    if ms is None:
        return "--:--.--"
    t = max(0, int(ms))
    return f"{t // 60000 % 60:02}:{t // 1000 % 60:02}.{t % 1000 // 10:02}"


def format_target_ms(ms: int | float | None) -> str:
    """Compact target time string (e.g. '0:15' or '1:20') for medal badges."""
    if not ms or ms <= 0:
        return "--:--"
    total_s = int(round(ms / 1000))
    return f"{total_s // 60}:{total_s % 60:02}"


def glide(current: Optional[float], target: float, speed: float = 0.35) -> float:
    """Smooth exponential ease for gliding selection bars."""
    if current is None:
        return float(target)
    if abs(target - current) < 0.4:
        return float(target)
    return current + (target - current) * speed


def truncate_text(font: pygame.font.Font, text: str, max_w: int) -> str:
    """Fit `text` inside `max_w` pixels, appending '..' only when trimmed."""
    if max_w <= 0 or font.size(text)[0] <= max_w:
        return text
    n = len(text) - 1
    while n > 1 and font.size(text[:n] + "..")[0] > max_w:
        n -= 1
    return text[:n] + ".."


def community_links() -> list[tuple[str, str, ColorRGB]]:
    """Subtle community CTA pills (label, url, accent_rgb) for menus & victory screens."""
    links: list[tuple[str, str, ColorRGB]] = []
    if web_runtime.capabilities().show_feedback_link:
        links.append(("Rate & Feedback", web_runtime.feedback_url(), READY_CYAN))
    links.append(("★ Open Source on GitHub", web_runtime.GITHUB_URL, COIN_GOLD))
    return links


_LINK_PILL_CACHE: Dict[Tuple, pygame.Surface] = {}


def _render_link_pill(label: str, accent: ColorRGB, hovered: bool, font_size: int) -> pygame.Surface:
    key = (label, accent, hovered, font_size)
    cached = _LINK_PILL_CACHE.get(key)
    if cached is not None:
        return cached
    from scripts.ui import UI

    font = UI.get_font(font_size)
    pill_h = font_size + 14
    pw = font.size(label)[0] + 24
    surf = pygame.Surface((pw, pill_h), pygame.SRCALPHA)
    bg = PILL_ACTIVE_BG if hovered else PANEL_BG_DEEP
    border = (*accent, 235 if hovered else 145)
    draw_pill(surf, surf.get_rect(), bg=bg, border=border, radius=4)
    color = accent if hovered else TEXT_PRIMARY
    UI.draw_text_with_outline(surf, font, label, pw // 2, pill_h // 2, color, center=True, scale=1)
    _cache_put(_LINK_PILL_CACHE, key, surf)
    return surf


def draw_link_pills(
    surface: pygame.Surface,
    links: list[tuple[str, str, ColorRGB]],
    *,
    right: int,
    bottom: int,
    hover_pos: Optional[Tuple[int, int]] = None,
    align: str = "right",
    font_size: int = 12,
    gap: int = 8,
    dot_urls: tuple[str, ...] = (),
) -> list[tuple[pygame.Rect, str]]:
    """Draw a row of subtle clickable link pills; returns ``[(rect, url), ...]``.

    A pill whose url is in ``dot_urls`` gets a small notification dot on its corner.
    """
    base_surfs = [_render_link_pill(label, accent, False, font_size) for label, _, accent in links]
    total_w = sum(s.get_width() for s in base_surfs) + gap * max(0, len(base_surfs) - 1)
    x = right - total_w // 2 if align == "center" else right - total_w
    hits: list[tuple[pygame.Rect, str]] = []
    for (label, url, accent), base in zip(links, base_surfs):
        pw, ph = base.get_size()
        rect = pygame.Rect(x, bottom - ph, pw, ph)
        hovered = hover_pos is not None and rect.collidepoint(hover_pos)
        surf = _render_link_pill(label, accent, True, font_size) if hovered else base
        surface.blit(surf, rect)
        if url in dot_urls:
            from scripts.ui import UI

            dot = pygame.Rect(0, 0, 8, 8)
            dot.center = (rect.right - 2, rect.top + 2)
            surface.fill(PANEL_BG_DEEP[:3], dot)
            surface.fill(UI.SELECTOR_COLOR, dot.inflate(-2, -2))
        hits.append((rect, url))
        x += pw + gap
    return hits


class LinkClicks:
    """Opens the link pill that is pressed and released, like a row of a list (PointerRouter):
    a finger that touches one only to swipe the game away opens nothing."""

    def __init__(self) -> None:
        self._pressed: Optional[str] = None

    def process(self, events: Sequence[pygame.event.Event], link_hits: list[tuple[pygame.Rect, str]]) -> Optional[str]:
        """Returns the url that was opened, if one was."""
        for e in events:
            if e.type not in (pygame.MOUSEBUTTONDOWN, pygame.MOUSEBUTTONUP) or e.button != 1:
                continue
            url = next((url for rect, url in link_hits if rect.collidepoint(e.pos)), None)
            if e.type == pygame.MOUSEBUTTONDOWN:
                self._pressed = url
                continue
            pressed, self._pressed = self._pressed, None
            if url is not None and url == pressed:
                web_runtime.open_url(url)
                return url
        return None


__all__ = [
    "PANEL_BG",
    "PANEL_BG_DEEP",
    "PANEL_OUTER",
    "PANEL_INNER",
    "ACCENT",
    "ACCENT_RIM",
    "BAR_ACCENT",
    "BAR_FILL",
    "BAR_ALPHA",
    "DIVIDER_COLOR",
    "TEXT_PRIMARY",
    "TEXT_MUTED",
    "TEXT_LOCKED",
    "COIN_GOLD",
    "READY_CYAN",
    "SUCCESS_GREEN",
    "WARN_RED",
    "AMBER",
    "PILL_BG",
    "PILL_ACTIVE_BG",
    "PILL_SUCCESS_BG",
    "PILL_WARN_BG",
    "PILL_GOLD_BG",
    "MEDAL_TEXT_COLORS",
    "draw_card",
    "draw_pill",
    "draw_selection_bar",
    "draw_divider",
    "draw_progress_bar",
    "draw_media_frame",
    "pixel_lock_icon",
    "pixel_medal_icon",
    "pixel_check_icon",
    "pixel_play_icon",
    "pixel_close_icon",
    "pixel_download_icon",
    "pixel_status_dot",
    "pixel_coin_icon",
    "draw_coin_pill",
    "draw_count_pill",
    "draw_tab",
    "draw_button",
    "format_time_ms",
    "format_target_ms",
    "glide",
    "truncate_text",
    "LinkClicks",
    "community_links",
    "draw_link_pills",
]
