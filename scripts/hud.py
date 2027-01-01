"""Polished pixel-art in-game HUD (base resolution 640x360).

Replaces the prototype plain-text lines in Renderer._render_hud with compact,
high-contrast pixel cards aligned with the ResultScreen and Hints palette:
- World-independent double border (crisp dark outer frame + bright inner rim)
  so every HUD card reads identically on bright skies, sand, dark caves and sea.
- Top-left vertical status card (stacked top-to-bottom for intuitive scanning):
  Hearts -> Coins -> divider -> Dash bar -> Active Weapon -> Active Gear.
- Top-center: compact chapter + level name pill.
- Top-right: speedrun timer rendered from pre-cached per-character glyph
  sprites (zero UI._text_cache churn!) with best time and live ahead/behind
  pace delta.

Purely visual: never reads or mutates simulation RNG or gameplay state.
Keeps all drawing strictly in the top band well above the F1 performance overlay.
"""

from __future__ import annotations

from typing import Dict, Optional, Tuple

import pygame

from scripts import web_runtime
from scripts.constants import (
    DASH_DURATION_FRAMES,
    GRAPPLE_COOLDOWN_FRAMES,
    GUN_COOLDOWN_FRAMES,
    RIFLE_COOLDOWN_FRAMES,
    SAVE_DEFAULT_LIVES,
    SHIELD_REARM_FRAMES,
    STAR_COOLDOWN_FRAMES,
    SWORD_COOLDOWN_FRAMES,
)

Color = Tuple[int, int, int]

# World-independent double-framed card palette:
# dark outer pixel gives contrast on bright Sky/Desert; bright inner rim gives
# the same crisp definition in dark Caves/Deep Sea.
PANEL_BG = (10, 15, 28, 196)
PANEL_OUTER = (6, 9, 18, 242)
PANEL_INNER = (168, 206, 234, 170)
PANEL_HIGHLIGHT = (255, 255, 255, 34)
DIVIDER_COLOR = (146, 188, 220, 86)
OUTLINE_COLOR: Color = (10, 12, 20)

TEXT_PRIMARY: Color = (244, 246, 252)
TEXT_MUTED: Color = (158, 186, 212)
COIN_GOLD: Color = (255, 218, 92)
COIN_FLASH: Color = (255, 250, 212)
READY_CYAN: Color = (118, 226, 255)
DIM_BAR_BG = (24, 34, 54, 220)
EMPTY_HEART_COLOR = (44, 50, 68)
GOLD_RIM: Color = (255, 214, 82)
DELTA_AHEAD: Color = (106, 236, 146)
DELTA_CLOSE: Color = (255, 204, 88)
DELTA_BEHIND: Color = (255, 114, 108)
WARN_RED: Color = (255, 104, 104)

# Weapon cooldown ceilings for normalizing the mini cooldown bar
WEAPON_COOLDOWNS = {
    "Gun": GUN_COOLDOWN_FRAMES,
    "Rifle": RIFLE_COOLDOWN_FRAMES,
    "Ninja Stars": STAR_COOLDOWN_FRAMES,
    "Sword": SWORD_COOLDOWN_FRAMES,
    "Grapple Hook": GRAPPLE_COOLDOWN_FRAMES,
}

# Module-level sprite & glyph caches (shared across Renderer instances)
_GLYPH_CACHE: Dict[Tuple[str, int, Color], pygame.Surface] = {}
_DIGIT_WIDTH: Dict[int, int] = {}
_LABEL_CACHE: Dict[Tuple[str, int, Color], pygame.Surface] = {}
_ICON_CACHE: Dict[Tuple[str, int, int, str], Optional[pygame.Surface]] = {}
_DASH_ICON: Optional[Tuple[pygame.Surface, pygame.Surface]] = None


def _outline_surface(src: pygame.Surface, outline_color: Color = OUTLINE_COLOR) -> pygame.Surface:
    """Return a copy of `src` with a crisp 1-px outline around opaque pixels."""
    w, h = src.get_size()
    out = pygame.Surface((w + 2, h + 2), pygame.SRCALPHA)
    mask = pygame.mask.from_surface(src)
    edge = mask.to_surface(setcolor=(*outline_color, 255), unsetcolor=(0, 0, 0, 0))
    for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        out.blit(edge, (1 + ox, 1 + oy))
    out.blit(src, (1, 1))
    return out


def _tinted_silhouette(src: pygame.Surface, fill: Color, outline: Color = OUTLINE_COLOR) -> pygame.Surface:
    """Silhouette of `src` filled with `fill` and a crisp 1-px `outline`."""
    mask = pygame.mask.from_surface(src)
    body = mask.to_surface(setcolor=(*fill, 235), unsetcolor=(0, 0, 0, 0))
    return _outline_surface(body, outline)


def _load_icon(rel_path: str, max_w: int, max_h: int, variant: str = "normal") -> Optional[pygame.Surface]:
    key = (rel_path, max_w, max_h, variant)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    from scripts.asset_manager import AssetManager

    try:
        rgba = AssetManager.get().get_image_alpha(rel_path)
    except Exception:
        _ICON_CACHE[key] = None
        return None
    w, h = rgba.get_size()
    if w > 0 and h > 0 and (w > max_w or h > max_h):
        scale = min(max_w / w, max_h / h)
        nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
        rgba = pygame.transform.scale(rgba, (nw, nh))
    if variant == "empty":
        surf = _tinted_silhouette(rgba, EMPTY_HEART_COLOR)
    elif variant == "flash":
        surf = _tinted_silhouette(rgba, (255, 255, 255))
    elif variant == "gold":
        surf = _outline_surface(rgba, GOLD_RIM)
    else:
        surf = _outline_surface(rgba, OUTLINE_COLOR)
    _ICON_CACHE[key] = surf
    return surf


def preload_hud_assets(weapon_idx: Optional[int] = None, gear_idx: Optional[int] = None) -> None:
    """Warm up HUD icons, dash glyphs and digit sprites during idle menu frames."""
    from scripts.collectableManager import ITEM_ICONS, CollectableManager

    for variant in ("normal", "gold", "empty", "flash"):
        _load_icon("gear/heart.png", 9, 8, variant)
    _load_icon("collectables/coin/0.png", 9, 9, "normal")
    _load_icon("gear/super_star.png", 10, 10, "normal")
    if isinstance(weapon_idx, int) and 0 <= weapon_idx < len(CollectableManager.WEAPONS):
        wname = CollectableManager.WEAPONS[weapon_idx]
        if wname in ITEM_ICONS:
            _load_icon(ITEM_ICONS[wname], 13, 9, "normal")
        if wname in ("Gun", "Rifle"):
            _load_icon("weapons/ammo.png", 11, 9, "normal")
    if isinstance(gear_idx, int) and 0 <= gear_idx < len(CollectableManager.GEAR):
        gname = CollectableManager.GEAR[gear_idx]
        if gname in ITEM_ICONS:
            _load_icon(ITEM_ICONS[gname], 10, 10, "normal")
    _dash_icons()
    _digit_advance(8)
    _digit_advance(10)
    for ch in (":", ".", "+", "-"):
        _glyph(ch, 10, TEXT_PRIMARY)
    try:
        from scripts.level_info import chapter_of

        chapter_of(0)
    except Exception:
        pass


def _dash_icons() -> Tuple[pygame.Surface, pygame.Surface]:
    """Tiny crisp lightning bolt for the dash indicator (ready cyan, dimmed slate)."""
    global _DASH_ICON
    if _DASH_ICON is not None:
        return _DASH_ICON
    pixels = [
        (3, 0), (4, 0),
        (2, 1), (3, 1),
        (1, 2), (2, 2), (3, 2), (4, 2),
        (2, 3), (3, 3),
        (1, 4), (2, 4),
        (0, 5), (1, 5),
    ]  # fmt: skip
    ready_raw = pygame.Surface((5, 6), pygame.SRCALPHA)
    dim_raw = pygame.Surface((5, 6), pygame.SRCALPHA)
    for px, py in pixels:
        ready_raw.set_at((px, py), (*READY_CYAN, 255))
        dim_raw.set_at((px, py), (105, 132, 160, 220))
    _DASH_ICON = (_outline_surface(ready_raw), _outline_surface(dim_raw))
    return _DASH_ICON


def _glyph(ch: str, size: int, color: Color) -> pygame.Surface:
    key = (ch, size, color)
    surf = _GLYPH_CACHE.get(key)
    if surf is not None:
        return surf
    from scripts.ui import UI

    font = UI.get_font(size)
    base = font.render(ch, False, color)
    edge = font.render(ch, False, OUTLINE_COLOR)
    w, h = base.get_size()
    surf = pygame.Surface((w + 2, h + 2), pygame.SRCALPHA)
    for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        surf.blit(edge, (1 + ox, 1 + oy))
    surf.blit(base, (1, 1))
    _GLYPH_CACHE[key] = surf
    return surf


def _digit_advance(size: int) -> int:
    adv = _DIGIT_WIDTH.get(size)
    if adv is None:
        adv = max(_glyph(d, size, TEXT_PRIMARY).get_width() - 1 for d in "0123456789")
        _DIGIT_WIDTH[size] = adv
    return adv


def measure_glyph_text(text: str, size: int = 8) -> Tuple[int, int]:
    """Measure width and height of `text` drawn via cached per-char glyphs."""
    digit_adv = _digit_advance(size)
    w = 0
    h = size + 2
    for ch in text:
        if "0" <= ch <= "9":
            w += digit_adv
        else:
            g = _glyph(ch, size, TEXT_PRIMARY)
            w += g.get_width() - 1
            h = max(h, g.get_height())
    return max(0, w + 1), h


def draw_glyph_text(
    surf: pygame.Surface,
    text: str,
    x: int,
    y: int,
    color: Color = TEXT_PRIMARY,
    size: int = 8,
    align: str = "left",
) -> pygame.Rect:
    """Draw `text` using pre-cached single-character sprites (no UI text-cache churn)."""
    total_w, total_h = measure_glyph_text(text, size)
    if align == "right":
        x -= total_w
    elif align == "center":
        x -= total_w // 2
    digit_adv = _digit_advance(size)
    cx = x
    for ch in text:
        g = _glyph(ch, size, color)
        if "0" <= ch <= "9":
            dx = (digit_adv - (g.get_width() - 1)) // 2
            surf.blit(g, (cx + dx, y))
            cx += digit_adv
        else:
            surf.blit(g, (cx, y))
            cx += g.get_width() - 1
    return pygame.Rect(x, y, total_w, total_h)


def _cached_label(text: str, size: int, color: Color) -> pygame.Surface:
    key = (text, size, color)
    surf = _LABEL_CACHE.get(key)
    if surf is not None:
        return surf
    from scripts.ui import UI

    font = UI.get_font(size)
    base = font.render(text, False, color)
    edge = font.render(text, False, OUTLINE_COLOR)
    w, h = base.get_size()
    surf = pygame.Surface((w + 2, h + 2), pygame.SRCALPHA)
    for ox, oy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        surf.blit(edge, (1 + ox, 1 + oy))
    surf.blit(base, (1, 1))
    if len(_LABEL_CACHE) >= 96:
        _LABEL_CACHE.pop(next(iter(_LABEL_CACHE)))
    _LABEL_CACHE[key] = surf
    return surf


def _draw_card(
    surf: pygame.Surface,
    rect: pygame.Rect,
    inner_border: Tuple[int, int, int, int] = PANEL_INNER,
) -> None:
    """Double-framed HUD card: dark outer outline + bright inner rim.

    Readable identically on bright Sky/Desert and dark Cave/Deep Sea worlds.
    """
    inner = rect.inflate(-2, -2)
    pygame.draw.rect(surf, PANEL_BG, inner, border_radius=2)
    pygame.draw.rect(surf, PANEL_OUTER, rect, width=1, border_radius=3)
    pygame.draw.rect(surf, inner_border, inner, width=1, border_radius=2)
    if inner.w > 6:
        pygame.draw.line(surf, PANEL_HIGHLIGHT, (inner.x + 2, inner.y + 1), (inner.right - 3, inner.y + 1))


def _draw_mini_bar(
    surf: pygame.Surface,
    rect: pygame.Rect,
    fraction: float,
    fill_color: Color,
) -> None:
    frac = max(0.0, min(1.0, fraction))
    pygame.draw.rect(surf, DIM_BAR_BG, rect, border_radius=1)
    fill_w = round(rect.w * frac)
    if fill_w > 0:
        pygame.draw.rect(surf, fill_color, pygame.Rect(rect.x, rect.y, fill_w, rect.h), border_radius=1)


def _union(a: Optional[pygame.Rect], b: Optional[pygame.Rect]) -> Optional[pygame.Rect]:
    if b is None:
        return a
    return b.copy() if a is None else a.union(b)


class GameHUD:
    """Stateful visual animator + renderer for the in-game HUD."""

    MARGIN_X = 6
    MARGIN_Y = 5
    ROW_H = 12
    PILL_H = 16
    ICON_COL_W = 14
    PAD_X = 6
    PAD_Y = 5

    def __init__(self) -> None:
        self._last_level = None
        self._last_lives: Optional[int] = None
        self._heart_shake = 0
        self._heart_pop = 0
        self._pop_slot = -1
        self._lost_flash = 0
        self._lost_slot = -1

        self._shown_coins: Optional[int] = None
        self._last_coins: Optional[int] = None
        self._coin_pop = 0

        self._was_dashing = False
        self._dash_ready_flash = 0

        self._level_pill_cache: Optional[Tuple[object, pygame.Surface]] = None
        self._boss_hits: Optional[int] = None
        self._boss_flash = 0  # frames the pip he just lost shows white

    def _sync_animations(self, game, lives: int, coins: int, dashing: bool) -> None:
        level = getattr(game, "level", None)
        if level != self._last_level:
            self._last_level = level
            self._last_lives = lives
            self._shown_coins = coins
            self._last_coins = coins
            self._heart_shake = 0
            self._heart_pop = 0
            self._lost_flash = 0
            self._coin_pop = 0
            self._was_dashing = dashing
            self._dash_ready_flash = 0
            return

        if self._last_lives is not None:
            if lives < self._last_lives:
                self._heart_shake = 12
                self._lost_flash = 10
                self._lost_slot = max(0, lives)
            elif lives > self._last_lives:
                self._heart_pop = 10
                self._pop_slot = lives - 1
        self._last_lives = lives

        if self._last_coins is not None and coins > self._last_coins:
            self._coin_pop = 10
        self._last_coins = coins

        if self._shown_coins is None:
            self._shown_coins = coins
        elif self._shown_coins != coins:
            diff = coins - self._shown_coins
            step = max(1, abs(diff) // 4)
            self._shown_coins += step if diff > 0 else -step

        if self._was_dashing and not dashing:
            self._dash_ready_flash = 8
        self._was_dashing = dashing

        # Decay visual counters
        if self._heart_shake > 0:
            self._heart_shake -= 1
        if self._heart_pop > 0:
            self._heart_pop -= 1
        if self._lost_flash > 0:
            self._lost_flash -= 1
        if self._coin_pop > 0:
            self._coin_pop -= 1
        if self._dash_ready_flash > 0:
            self._dash_ready_flash -= 1

    def render(self, game, surface: pygame.Surface) -> Optional[pygame.Rect]:
        """Draw the complete HUD onto `surface` (640x360) and return the dirty rect."""
        from scripts import story
        from scripts.transitions import render_card

        player = getattr(game, "player", None)
        lives = int(getattr(player, "lives", getattr(player, "lifes", 0))) if player is not None else 0
        cm = getattr(game, "cm", None)
        coins = int(getattr(cm, "coins", 0)) if cm is not None else 0
        dashing = bool(player is not None and abs(getattr(player, "dashing", 0)) > 0)

        if not getattr(game, "_paused_freeze", False):
            self._sync_animations(game, lives, coins, dashing)

        if getattr(game, "boss", None) is not None and game.boss.finishing:
            self.last_rects = []
            return None
        safe_top, safe_right, safe_bottom, safe_left = web_runtime.safe_area_insets(*surface.get_size())
        card_r = render_card(surface, game)
        left_r = self._render_left_stack(game, surface, player, lives, safe_left=safe_left, safe_top=safe_top)
        level_r = self._render_level_pill(game, surface, safe_top=safe_top)
        timer_r = self._render_timer_card(game, surface, safe_right=safe_right, safe_top=safe_top)
        boss_r = self._render_boss_bar(game, surface, safe_bottom=safe_bottom)
        title_r = story.render_title(surface, game)
        talk_r = story.render_talk(surface, game)
        drawn = (card_r, left_r, level_r, timer_r, boss_r, title_r, talk_r)
        self.last_rects = [r for r in drawn if r is not None]
        dirty: Optional[pygame.Rect] = None
        for r in self.last_rects:
            dirty = _union(dirty, r)
        return dirty

    def _render_left_stack(
        self, game, surface: pygame.Surface, player, lives: int, *, safe_left: int = 0, safe_top: int = 0
    ) -> Optional[pygame.Rect]:
        """Individually framed HUD pills stacked vertically on the top-left:
        Hearts -> Coins -> Dash -> Active Weapon -> Active Gear.
        """
        from scripts.collectableManager import ITEM_ICONS
        from scripts.weapons import equipped_weapon, inventory

        heart_full = _load_icon("gear/heart.png", 9, 8, "normal")
        heart_gold = _load_icon("gear/heart.png", 9, 8, "gold")
        heart_empty = _load_icon("gear/heart.png", 9, 8, "empty")
        heart_flash = _load_icon("gear/heart.png", 9, 8, "flash")
        coin_icon = _load_icon("collectables/coin/0.png", 9, 9, "normal")

        x = self.MARGIN_X + safe_left
        y = self.MARGIN_Y + safe_top
        pill_h = 15
        gap_y = 2
        pad_x = 5
        dirty: Optional[pygame.Rect] = None

        # --- 1. Hearts pill ---
        start_lives = max(1, int(getattr(game, "start_lives", SAVE_DEFAULT_LIVES)))
        max_hearts = min(8, max(start_lives, lives, 1))
        has_charm_bonus = start_lives > SAVE_DEFAULT_LIVES
        heart_w = heart_full.get_width() if heart_full is not None else 9
        heart_h = heart_full.get_height() if heart_full is not None else 8
        heart_step = heart_w + 1
        hearts_w = max_hearts * heart_step - 1

        hearts_pill = pygame.Rect(x, y, pad_x * 2 + hearts_w, pill_h)
        hearts_rim = (255, 114, 114, 220) if self._heart_shake > 4 else PANEL_INNER
        _draw_card(surface, hearts_pill, inner_border=hearts_rim)
        shake_dx = 0
        if self._heart_shake > 0:
            shake_dx = 1 if (self._heart_shake // 2) % 2 == 0 else -1
        hx = hearts_pill.x + pad_x + shake_dx
        hy = hearts_pill.y + (pill_h - heart_h) // 2
        for i in range(max_hearts):
            ix = hx + i * heart_step
            if i < lives:
                is_bonus = has_charm_bonus and i >= SAVE_DEFAULT_LIVES
                icon = heart_gold if (is_bonus and heart_gold is not None) else heart_full
                if icon is not None:
                    if self._heart_pop > 0 and i == self._pop_slot:
                        bump = 1.0 + 0.25 * (self._heart_pop / 10.0)
                        scaled = pygame.transform.scale(
                            icon,
                            (max(1, round(icon.get_width() * bump)), max(1, round(icon.get_height() * bump))),
                        )
                        surface.blit(scaled, scaled.get_rect(center=(ix + heart_w // 2, hy + heart_h // 2)))
                    else:
                        surface.blit(icon, (ix, hy))
            elif self._lost_flash > 4 and i == self._lost_slot and heart_flash is not None:
                surface.blit(heart_flash, (ix, hy))
            elif heart_empty is not None:
                surface.blit(heart_empty, (ix, hy))
        dirty = _union(dirty, hearts_pill)
        y += pill_h + gap_y

        # --- 2. Coins pill ---
        shown = self._shown_coins if self._shown_coins is not None else 0
        coin_str = str(shown)
        coin_tw, coin_th = measure_glyph_text(coin_str, 8)
        coin_ic_w = coin_icon.get_width() if coin_icon is not None else 9
        coins_pill = pygame.Rect(x, y, pad_x * 2 + coin_ic_w + 3 + coin_tw, pill_h)
        coins_rim = (255, 226, 118, 220) if self._coin_pop > 4 else PANEL_INNER
        _draw_card(surface, coins_pill, inner_border=coins_rim)
        bounce_y = -1 if self._coin_pop > 5 else 0
        if coin_icon is not None:
            surface.blit(
                coin_icon, (coins_pill.x + pad_x, coins_pill.y + (pill_h - coin_icon.get_height()) // 2 + bounce_y)
            )
        coin_color = COIN_FLASH if self._coin_pop > 4 else COIN_GOLD
        draw_glyph_text(
            surface,
            coin_str,
            coins_pill.x + pad_x + coin_ic_w + 3,
            coins_pill.y + (pill_h - coin_th) // 2 + bounce_y,
            coin_color,
            size=8,
        )
        dirty = _union(dirty, coins_pill)
        y += pill_h + gap_y

        if player is None:
            return dirty

        # --- 3. Dash pill ---
        dash_val = abs(int(getattr(player, "dashing", 0)))
        dash_ready = dash_val == 0
        dash_frac = 1.0 if dash_ready else max(0.0, 1.0 - dash_val / DASH_DURATION_FRAMES)
        ready_ic, dim_ic = _dash_icons()
        dash_ic = ready_ic if dash_ready else dim_ic
        dash_bar_w = 22
        dash_pill = pygame.Rect(x, y, pad_x * 2 + dash_ic.get_width() + 4 + dash_bar_w, pill_h)
        dash_rim = (138, 236, 255, 225) if self._dash_ready_flash > 0 else PANEL_INNER
        _draw_card(surface, dash_pill, inner_border=dash_rim)
        surface.blit(dash_ic, (dash_pill.x + pad_x, dash_pill.y + (pill_h - dash_ic.get_height()) // 2))
        bar_rect = pygame.Rect(dash_pill.x + pad_x + dash_ic.get_width() + 4, dash_pill.centery - 2, dash_bar_w, 4)
        _draw_mini_bar(surface, bar_rect, dash_frac, READY_CYAN if dash_ready else (92, 168, 214))
        dirty = _union(dirty, dash_pill)
        y += pill_h + gap_y

        # --- 3b. Super Star timer pill (when active) ---
        star_timer = int(getattr(player, "star_timer", 0))
        if star_timer > 0:
            star_max = max(1, int(getattr(player, "star_max", 540)))
            s_icon = _load_icon("gear/super_star.png", 10, 10, "normal")
            s_ic_w = s_icon.get_width() if s_icon is not None else 9
            secs_str = f"{star_timer / 60.0:.1f}s"
            tw, th = measure_glyph_text(secs_str, 8)
            bar_w = 18
            s_pill = pygame.Rect(x, y, pad_x * 2 + s_ic_w + 3 + bar_w + 4 + tw, pill_h)
            s_rim = (255, 224, 92, 240) if star_timer > 120 or (star_timer // 6) % 2 == 0 else (255, 114, 108, 220)
            _draw_card(surface, s_pill, inner_border=s_rim)
            if s_icon is not None:
                surface.blit(s_icon, (s_pill.x + pad_x, s_pill.y + (pill_h - s_icon.get_height()) // 2))
            _draw_mini_bar(
                surface,
                pygame.Rect(s_pill.x + pad_x + s_ic_w + 3, s_pill.centery - 2, bar_w, 4),
                star_timer / star_max,
                COIN_GOLD if star_timer > 120 else WARN_RED,
            )
            draw_glyph_text(
                surface,
                secs_str,
                s_pill.x + pad_x + s_ic_w + 3 + bar_w + 4,
                s_pill.y + (pill_h - th) // 2,
                COIN_GOLD if star_timer > 120 else WARN_RED,
                8,
            )
            dirty = _union(dirty, s_pill)
            y += pill_h + gap_y

        # --- 4. Active Weapon pill ---
        inv = inventory(player)
        wname = equipped_weapon(player)
        owned_map = getattr(player, "_HELD_WEAPON_ATTRS", {})
        w_attr = owned_map.get(wname)
        owns_weapon = bool(w_attr and inv is not None and getattr(inv, w_attr, 0) > 0)
        ammo_total = int(getattr(inv, "ammo", 0)) if inv is not None else 0

        if owns_weapon and wname in ITEM_ICONS:
            w_icon = _load_icon(ITEM_ICONS[wname], 13, 9, "normal")
            w_ic_w = w_icon.get_width() if w_icon is not None else 10
            cd = max(0, int(getattr(player, "shoot_cooldown", 0)))
            cd_max = WEAPON_COOLDOWNS.get(wname, 15)
            if wname in ("Gun", "Rifle"):
                count_str = str(ammo_total)
                count_col = WARN_RED if ammo_total <= 0 else TEXT_PRIMARY
            elif wname == "Ninja Stars":
                stars = int(getattr(inv, "ninja_stars", 0)) if inv is not None else 0
                count_str = str(stars)
                count_col = WARN_RED if stars <= 0 else TEXT_PRIMARY
            else:
                count_str = ""
                count_col = TEXT_PRIMARY

            if count_str:
                tw, th = measure_glyph_text(count_str, 8)
                cd_extra = (4 + 14) if (cd > 0 and cd_max > 0) else 0
                w_pill = pygame.Rect(x, y, pad_x * 2 + w_ic_w + 3 + tw + cd_extra, pill_h)
                _draw_card(surface, w_pill)
                if w_icon is not None:
                    surface.blit(w_icon, (w_pill.x + pad_x, w_pill.y + (pill_h - w_icon.get_height()) // 2))
                draw_glyph_text(
                    surface, count_str, w_pill.x + pad_x + w_ic_w + 3, w_pill.y + (pill_h - th) // 2, count_col, 8
                )
                if cd_extra:
                    frac = max(0.0, 1.0 - cd / cd_max)
                    _draw_mini_bar(
                        surface,
                        pygame.Rect(w_pill.x + pad_x + w_ic_w + 3 + tw + 4, w_pill.centery - 2, 14, 4),
                        frac,
                        READY_CYAN,
                    )
            else:
                bar_w = 20
                w_pill = pygame.Rect(x, y, pad_x * 2 + w_ic_w + 4 + bar_w, pill_h)
                _draw_card(surface, w_pill)
                if w_icon is not None:
                    surface.blit(w_icon, (w_pill.x + pad_x, w_pill.y + (pill_h - w_icon.get_height()) // 2))
                frac = 1.0 if cd == 0 else max(0.0, 1.0 - cd / cd_max)
                _draw_mini_bar(
                    surface,
                    pygame.Rect(w_pill.x + pad_x + w_ic_w + 4, w_pill.centery - 2, bar_w, 4),
                    frac,
                    READY_CYAN if cd == 0 else (92, 168, 214),
                )
            dirty = _union(dirty, w_pill)
            y += pill_h + gap_y

        # --- 5. Active Gear pill ---
        owned_gear = player._owned_gear() if hasattr(player, "_owned_gear") else "None"
        if owned_gear != "None" and owned_gear in ITEM_ICONS:
            g_icon = _load_icon(ITEM_ICONS[owned_gear], 10, 10, "normal")
            g_ic_w = g_icon.get_width() if g_icon is not None else 9

            if owned_gear == "Shield":
                charges = int(getattr(player, "run_shield", 0))
                ready = bool(getattr(player, "shield_ready", False))
                rearm = int(getattr(player, "shield_rearm", 0))
                c_str = str(charges)
                tw, th = measure_glyph_text(c_str, 8)
                show_bar = not ready and charges > 0 and rearm > 0
                bar_extra = (4 + 16) if show_bar else 0
                g_pill = pygame.Rect(x, y, pad_x * 2 + g_ic_w + 3 + tw + bar_extra, pill_h)
                g_rim = (128, 232, 255, 220) if ready else PANEL_INNER
                _draw_card(surface, g_pill, inner_border=g_rim)
                if g_icon is not None:
                    surface.blit(g_icon, (g_pill.x + pad_x, g_pill.y + (pill_h - g_icon.get_height()) // 2))
                draw_glyph_text(
                    surface,
                    c_str,
                    g_pill.x + pad_x + g_ic_w + 3,
                    g_pill.y + (pill_h - th) // 2,
                    READY_CYAN if ready else TEXT_MUTED,
                    8,
                )
                if show_bar:
                    frac = max(0.0, 1.0 - rearm / SHIELD_REARM_FRAMES)
                    _draw_mini_bar(
                        surface,
                        pygame.Rect(g_pill.x + pad_x + g_ic_w + 3 + tw + 4, g_pill.centery - 2, 16, 4),
                        frac,
                        READY_CYAN,
                    )
            elif owned_gear == "Moon Boots":
                charged = int(getattr(player, "air_jumps", 0)) > 0
                max_aj = player._max_air_jumps() if hasattr(player, "_max_air_jumps") else 1
                bar_w = 18
                g_pill = pygame.Rect(x, y, pad_x * 2 + g_ic_w + 4 + bar_w, pill_h)
                _draw_card(surface, g_pill, inner_border=(128, 232, 255, 220) if charged else PANEL_INNER)
                if g_icon is not None:
                    surface.blit(g_icon, (g_pill.x + pad_x, g_pill.y + (pill_h - g_icon.get_height()) // 2))
                _draw_mini_bar(
                    surface,
                    pygame.Rect(g_pill.x + pad_x + g_ic_w + 4, g_pill.centery - 2, bar_w, 4),
                    min(1.0, int(getattr(player, "air_jumps", 0)) / max(1, max_aj)),
                    READY_CYAN,
                )
            else:
                lbl = "MAGNET" if owned_gear == "Coin Magnet" else "CHARM"
                lbl_surf = _cached_label(lbl, 8, COIN_GOLD)
                g_pill = pygame.Rect(x, y, pad_x * 2 + g_ic_w + 3 + lbl_surf.get_width(), pill_h)
                _draw_card(surface, g_pill)
                if g_icon is not None:
                    surface.blit(g_icon, (g_pill.x + pad_x, g_pill.y + (pill_h - g_icon.get_height()) // 2))
                surface.blit(
                    lbl_surf, (g_pill.x + pad_x + g_ic_w + 3, g_pill.y + (pill_h - lbl_surf.get_height()) // 2)
                )
            dirty = _union(dirty, g_pill)
            y += pill_h + gap_y

        # Extra Shield indicator when Shield coexists with another run gear (e.g. Moon Boots + Shield)
        if owned_gear != "Shield" and getattr(player, "run_shield", 0) > 0:
            s_icon = _load_icon(ITEM_ICONS["Shield"], 10, 10, "normal")
            s_ic_w = s_icon.get_width() if s_icon is not None else 9
            c_str = str(int(player.run_shield))
            tw, th = measure_glyph_text(c_str, 8)
            sh_pill = pygame.Rect(x, y, pad_x * 2 + s_ic_w + 3 + tw, pill_h)
            _draw_card(surface, sh_pill, inner_border=(128, 232, 255, 220) if player.shield_ready else PANEL_INNER)
            if s_icon is not None:
                surface.blit(s_icon, (sh_pill.x + pad_x, sh_pill.y + (pill_h - s_icon.get_height()) // 2))
            draw_glyph_text(
                surface,
                c_str,
                sh_pill.x + pad_x + s_ic_w + 3,
                sh_pill.y + (pill_h - th) // 2,
                READY_CYAN if player.shield_ready else TEXT_MUTED,
                8,
            )
            dirty = _union(dirty, sh_pill)

        return dirty

    def _render_level_pill(self, game, surface: pygame.Surface, *, safe_top: int = 0) -> pygame.Rect:
        """Top-center pill showing chapter code + level name (cached per level)."""
        level = getattr(game, "level", 0)
        if self._level_pill_cache is None or self._level_pill_cache[0] != level:
            from scripts.level_info import level_info, level_number

            info = level_info(level)
            name = info.name
            num = level_number(level)
            prefix = _cached_label(f"{info.chapter}-{num}", 8, READY_CYAN) if info.chapter and num else None
            title = _cached_label(name, 8, TEXT_PRIMARY)
            gap = 5 if prefix is not None else 0
            w = 7 + (prefix.get_width() if prefix is not None else 0) + gap + title.get_width() + 7
            h = self.PILL_H
            pill = pygame.Surface((w, h), pygame.SRCALPHA)
            _draw_card(pill, pill.get_rect())
            cx = 7
            if prefix is not None:
                pill.blit(prefix, (cx, (h - prefix.get_height()) // 2))
                cx += prefix.get_width() + gap
            pill.blit(title, (cx, (h - title.get_height()) // 2))
            self._level_pill_cache = (level, pill)

        pill_surf = self._level_pill_cache[1]
        pos = ((surface.get_width() - pill_surf.get_width()) // 2, self.MARGIN_Y + safe_top)
        return surface.blit(pill_surf, pos)

    BOSS_PIP = (26, 7)  # one hit

    def _render_boss_bar(self, game, surface: pygame.Surface, *, safe_bottom: int = 0) -> Optional[pygame.Rect]:
        """Bottom center during a boss fight (scripts/boss.py): his name over one
        pip per hit he takes, a wider gap between his phases."""
        boss = getattr(game, "boss", None)
        if boss is None or not (boss.awake or boss.state == "defeat"):
            self._boss_hits = None
            return None
        from scripts.boss import HITS, HITS_PER_PHASE
        from scripts.localization import LocalizationService

        if self._boss_hits is not None and boss.hp < self._boss_hits:
            self._boss_flash = 24
        self._boss_hits = boss.hp
        if self._boss_flash and not getattr(game, "_paused_freeze", False):
            self._boss_flash -= 1

        name = _cached_label(LocalizationService.get().translate(f"boss.{boss.kind}").upper(), 8, TEXT_PRIMARY)
        pip_w, pip_h = self.BOSS_PIP
        gaps = [6 if i % HITS_PER_PHASE == 0 else 2 for i in range(1, HITS)]
        w = HITS * pip_w + sum(gaps) + 2 * 8
        h = 9 + name.get_height() + pip_h
        shake = (self._boss_flash // 2 % 2) * 2 - 1 if self._boss_flash > 12 else 0
        card = pygame.Rect((surface.get_width() - w) // 2 + shake, surface.get_height() - h - 10 - safe_bottom, w, h)
        rage = boss.hp <= HITS_PER_PHASE
        _draw_card(surface, card, inner_border=(255, 120, 84, 220) if rage else PANEL_INNER)
        surface.blit(name, (card.centerx - name.get_width() // 2, card.y + 3))
        filled = boss.bar_filled() * HITS  # he rises to full strength pip by pip
        x, y = card.x + 8, card.bottom - pip_h - 4
        for i in range(HITS):
            pip = pygame.Rect(x, y, pip_w, pip_h)
            if i == boss.hp and self._boss_flash and self._boss_flash // 4 % 2:
                pygame.draw.rect(surface, (255, 255, 255), pip, border_radius=1)
            else:
                part = min(1.0, filled - i) if i < boss.hp else 0.0
                _draw_mini_bar(surface, pip, part, (255, 116, 60) if rage else (226, 52, 62))
                if part >= 1.0:
                    pygame.draw.line(surface, (255, 178, 150), (pip.x + 1, pip.y + 1), (pip.right - 2, pip.y + 1))
            x += pip_w + (gaps[i] if i < len(gaps) else 0)
        return card.inflate(4, 2)

    def _render_timer_card(
        self, game, surface: pygame.Surface, *, safe_right: int = 0, safe_top: int = 0
    ) -> Optional[pygame.Rect]:
        """Top-right speedrun timer card with the time to beat and the live split."""
        timer = getattr(game, "timer", None)
        if timer is None:
            return None

        from scripts.timer import Timer

        run_text = getattr(timer, "text", "00:00.00")
        # Row 2 names the time to beat: of the ghost ahead, or the best one
        ghost = getattr(getattr(game, "replay", None), "ghost", None)
        target = getattr(ghost, "target", None)
        if target is not None:
            label, target_ms = target
            target_text = timer.format_time(target_ms)
        else:
            label = "BEST"
            target_text = getattr(timer, "best_time_text", "--:--.--")
        target_col = COIN_GOLD if label == "GOLD" else TEXT_MUTED
        target_lbl = _cached_label(label, 8, target_col)

        run_w, _ = measure_glyph_text(run_text, 8)
        target_w, _ = measure_glyph_text(target_text, 8)

        # Before the time: how far ahead of the ghost (-) or behind it (+) the
        # player is where he is now; without a ghost, what is left of the best time
        pace = getattr(ghost, "pace", None)
        if pace is not None:
            delta_ms = pace.ms
            delta_str = Timer.format_pace(delta_ms) if delta_ms is not None else ""
            delta_col = DELTA_BEHIND if delta_str.startswith("+") else DELTA_AHEAD
            delta_w = measure_glyph_text("+00.0", 8)[0]  # (the card keeps its width as the split changes)
        else:
            delta_ms = getattr(timer, "delta_ms", None)
            delta_w = 0
            delta_str = Timer.format_delta(delta_ms) if delta_ms is not None else ""
            delta_col = DELTA_AHEAD
            if delta_ms is not None and delta_ms > -3000:
                delta_col = DELTA_BEHIND if delta_ms > 0 else DELTA_CLOSE
        if delta_str:
            delta_w = max(delta_w, measure_glyph_text(delta_str, 8)[0])

        pad_x = 7
        row1_w = run_w + (6 + delta_w if delta_w else 0)
        row2_w = target_lbl.get_width() + 3 + target_w
        card_w = max(row1_w, row2_w) + pad_x * 2
        card_h = 27
        card = pygame.Rect(
            surface.get_width() - self.MARGIN_X - safe_right - card_w, self.MARGIN_Y + safe_top, card_w, card_h
        )
        _draw_card(surface, card)

        # Row 1: live split (left) + current time (right)
        r1_y = card.y + 4
        if delta_str:
            draw_glyph_text(surface, delta_str, card.x + pad_x, r1_y, delta_col, size=8)
        draw_glyph_text(surface, run_text, card.right - pad_x, r1_y, TEXT_PRIMARY, size=8, align="right")

        # Row 2: GOLD / BEST / LAST + target time (right-aligned)
        r2_y = card.y + 14
        target_x = card.right - pad_x - target_w
        surface.blit(target_lbl, (target_x - target_lbl.get_width() - 3, r2_y))
        draw_glyph_text(surface, target_text, card.right - pad_x, r2_y, target_col, size=8, align="right")
        return card


__all__ = ["GameHUD", "draw_glyph_text", "measure_glyph_text"]
