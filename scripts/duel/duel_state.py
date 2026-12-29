"""Playable Shadow Duel game states (Setup screen + Live 1v1 RL Arena).

Runs directly on `DuelSim` — the exact same simulation engine used in RL training —
rendered with Ninja Game's real tiles, skins, animations, katana/shuriken FX,
hit-sparks, dash trails, hitstop, screenshake, and unified card UI.
"""

from __future__ import annotations

import math
import os
import random
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pygame

from scripts import bindings, gpu_renderer, hd
from scripts.asset_manager import AssetManager
from scripts.audio_service import AudioService
from scripts.collectableManager import CollectableManager
from scripts.constants import (
    DASH_DURATION_FRAMES,
    DASH_TRAIL_ALPHA,
    DASH_TRAIL_LEN,
    DASH_TRAIL_TICKS,
)
from scripts.duel.actions import (
    ACT_IDLE,
)
from scripts.duel.arena import ARENAS, ARENA_H_PX, ARENA_W_PX, TILE_SIZE, build_tilemap_dict, get_arena
from scripts.duel.arena_art import ArenaStage, get_arena_thumbnail
from scripts.duel.bots import DuelBot, make_bot
from scripts.duel.intent import DuelIntent
from scripts.duel.match import DuelMatch
from scripts.duel.policy import (
    DEFAULT_MODEL_PATH,
    DIFFICULTY_PROFILES,
    DifficultyProfile,
    LiveDuelAgent,
    NumpyDuelPolicy,
)
from scripts.duel.sim import (
    DUEL_MAX_HP,
    DUEL_SLASH_COOLDOWN,
    DUEL_STAR_COOLDOWN,
    FighterState,
)
from scripts.entities import afterimage, flip_x
from scripts.input_devices import (
    DEVICES,
    action_inputs,
    action_label,
    fill_prompts,
    input_label,
    main_input,
    menu_buttons,
)
from scripts.input_glyphs import Glyph, LegendItem, draw_legend, glyph_of
from scripts.menu_theme import (
    ACCENT_RIM,
    COIN_GOLD,
    PANEL_BG,
    PANEL_BG_DEEP,
    PANEL_INNER,
    PILL_ACTIVE_BG,
    PILL_BG,
    PILL_SUCCESS_BG,
    READY_CYAN,
    SUCCESS_GREEN,
    TEXT_MUTED,
    TEXT_PRIMARY,
    WARN_RED,
    LinkClicks,
    community_links,
    draw_card,
    draw_divider,
    draw_link_pills,
    draw_pill,
    draw_progress_bar,
)
from scripts.settings import settings
from scripts.state_manager import State
from scripts.tilemap import Tilemap
from scripts.ui import UI
from scripts.ui_widgets import BackButton

# Extra scripted boss profile so players can directly compare RL vs Scripted Bot live!
SCRIPTED_PROFILE = DifficultyProfile(
    key="tactician_bot",
    label="Tactician (Bot)",
    subtitle="Hand-coded rule-based AI · compare vs RL!",
    model_file="",
    temperature=0.0,
    top_p=1.0,
    reaction_delay=1,
    skin_index=2,  # Shogun
    accent_rgb=(240, 178, 76),
)

ALL_OPPONENTS: Tuple[DifficultyProfile, ...] = DIFFICULTY_PROFILES + (SCRIPTED_PROFILE,)

# The binding table's name of an action (scripts/bindings.py) -> the duel's
_DUEL_PRESSES = {"jump": "jump", "dash": "dash", "roll": "roll", "shoot": "slash", "block": "block", "star": "star"}


def duel_key(key: int) -> Tuple[Optional[str], Optional[str]]:
    """What a key does in the duel: ("left" / "right", None) for held movement,
    (None, press) for a DuelIntent press, (None, None) for nothing."""
    action = bindings.key_action(key, duel=True)
    if action is None and key == pygame.K_j:
        action = "shoot"  # J next to K (shuriken), unless the player uses J for something
    if action in ("left", "right"):
        return action, None
    return None, _DUEL_PRESSES.get(action or "")


def _key_of(action: str, mouse: bool = False) -> List[Glyph]:
    """The key or button to name for `action`, with `mouse` its first mouse button as well."""
    inputs, family = action_inputs(action, duel=True)
    inp, _ = main_input(action, duel=True)
    named = [i for i in inputs if i in bindings.MOUSE.values() and i != inp][:1] if mouse else []
    if DEVICES.touch and action == "shoot":
        return ["touch:katana"]
    return [] if inp is None else [glyph_of(i, family) for i in (inp, *named)]


def controls_legend(star: str = "Shuriken") -> List[LegendItem]:
    """The duel's moves with the keys or buttons that do them on the device in use."""
    pad = DEVICES.active
    walk = [*_key_of("left"), *_key_of("right")] if pad is None else [f"{pad.family}:stick"]
    moves = (("jump", "Jump"), ("dash", "Dash"), ("roll", "Roll"), ("shoot", "Katana"), ("block", "Block"))
    keys = [(_key_of(action, mouse=True), name) for action, name in (*moves, ("star", star))]
    return [(walk, "Move"), *((glyphs, name) for glyphs, name in keys if glyphs)]


def leave_key(name: str) -> LegendItem:
    """The key or button that leaves a duel, for the legend."""
    pad = DEVICES.active
    if DEVICES.touch:
        return ["touch:leave"], name
    return [f"{pad.family}:start" if pad is not None else "ESC"], name


def leave_label() -> str:
    """The key or button that leaves a duel."""
    pad = DEVICES.active
    return input_label("start", pad.family) if pad is not None else "ESC"


# World viewport matching close-camera pixel-art clarity (exact 16:9 around 384x240 arena)
VIEW_W = 416
VIEW_H = 256


_TEXT_CACHE: Dict[Tuple[str, int, Tuple[int, int, int]], pygame.Surface] = {}
_TEXT_CACHE_MAX = 192


def _render_text(text: str, size: int, color: Tuple[int, int, int]) -> pygame.Surface:
    """Render crisp outlined pixel text using Ninja Game's cached UI font (cached)."""
    key = (text, size, color)
    cached = _TEXT_CACHE.get(key)
    if cached is not None:
        return cached
    font = UI.get_font(size)
    fg = font.render(text, True, color)
    if size <= 10:
        out = fg
    else:
        bg = font.render(text, True, (6, 9, 18))
        out = pygame.Surface((fg.get_width() + 2, fg.get_height() + 2), pygame.SRCALPHA)
        out.blit(bg, (2, 2))
        out.blit(fg, (0, 0))
    hd.plain(out)
    if len(_TEXT_CACHE) >= _TEXT_CACHE_MAX:
        _TEXT_CACHE.pop(next(iter(_TEXT_CACHE)))
    _TEXT_CACHE[key] = out
    return out


@lru_cache(maxsize=128)
def _enlarged(img: pygame.Surface, factor: int) -> pygame.Surface:
    return pygame.transform.scale_by(img, factor)


@lru_cache(maxsize=512)
def _silhouette(img: pygame.Surface, color: Tuple[int, int, int, int]) -> pygame.Surface:
    """The shape of `img` in one colour."""

    def shape(picture: pygame.Surface) -> pygame.Surface:
        return pygame.mask.from_surface(picture).to_surface(setcolor=color, unsetcolor=(0, 0, 0, 0))

    return hd.derive(shape(img), img, shape)


@lru_cache(maxsize=128)
def _slash_arc(size: Tuple[int, int], color: Tuple[int, int, int], alpha: int, flip: bool) -> pygame.Surface:
    """The katana's luminous crescent."""
    w, h = size
    arc = pygame.Surface(size, pygame.SRCALPHA)
    rect = pygame.Rect(0, 1, w, h - 2)
    middle = math.pi if flip else 0.0
    pygame.draw.arc(arc, (*color, alpha), rect, middle - math.pi * 0.45, middle + math.pi * 0.45, 3)
    inner = rect.inflate(-3, -3)
    pygame.draw.arc(arc, (255, 255, 255, alpha), inner, middle - math.pi * 0.4, middle + math.pi * 0.4, 2)
    return arc


@lru_cache(maxsize=32)
def _turned(img: pygame.Surface, angle: int) -> pygame.Surface:
    return pygame.transform.rotate(img, angle)


@lru_cache(maxsize=8)
def _marker(color: Tuple[int, int, int]) -> pygame.Surface:
    """The tiny triangle over a fighter's head."""
    surf = pygame.Surface((7, 4), pygame.SRCALPHA)
    pygame.draw.polygon(surf, color, [(0, 0), (6, 0), (3, 3)])
    return surf


@lru_cache(maxsize=32)
def _heart_segment(size: Tuple[int, int], fill: Tuple[int, int, int], rim: Tuple[int, int, int]) -> pygame.Surface:
    """One segment of a health bar."""
    surf = pygame.Surface(size, pygame.SRCALPHA)
    pygame.draw.rect(surf, fill, surf.get_rect(), border_radius=2)
    pygame.draw.rect(surf, rim, surf.get_rect(), width=1, border_radius=2)
    return surf


@dataclass
class _SparkFX:
    x: float
    y: float
    vx: float
    vy: float
    color: Tuple[int, int, int]
    life: int
    max_life: int


# Room for the text of one popup (game px)
POPUP_W, POPUP_H = 56, 10


@dataclass
class _PopupFX:
    text: str
    x: float
    y: float
    vy: float
    color: Tuple[int, int, int]
    life: int
    max_life: int


def _load_skin_anims(am: AssetManager, skin_idx: int) -> Dict[str, Any]:
    skin_path = CollectableManager.SKIN_PATHS[skin_idx % len(CollectableManager.SKIN_PATHS)]
    base = f"entities/player/{skin_path}"
    specs = {
        "idle": (6, True),
        "run": (4, True),
        "jump": (5, True),
        "fall": (6, True),
        "dash": (3, True),
        "roll": (1, True),
        "wall_slide": (5, True),
    }
    anims = {}
    for name, (dur, loop) in specs.items():
        anims[name] = am.get_animation(f"{base}/{name}", img_dur=dur, loop=loop).copy()
    return anims


class DuelSetupState(State):
    """Pre-match selection card: pick RL Rival difficulty, Arena, and Play vs Showcase mode."""

    living_backdrop = True
    gpu_native = True
    name = "DuelSetupState"

    def __init__(self, initial_diff: int = 1, initial_arena: int = 0) -> None:
        self.diff_idx = initial_diff % len(ALL_OPPONENTS)
        self.arena_idx = initial_arena % len(ARENAS)
        self.showcase = False  # False = Human vs AI, True = RL v3 vs Tactician Bot live!
        self.row = 0  # 0: Opponent, 1: Arena, 2: Mode, 3: Start
        self.request_back = False
        self.back = BackButton()
        self.start_request: Optional[Tuple[DifficultyProfile, int, bool]] = None
        self.ready: Optional[DuelGameState] = None  # the duel it asked for, built
        self._tick = 0
        self._am = AssetManager.get()
        self._skin_cache: Dict[int, Any] = {}
        self._row_rects: List[pygame.Rect] = []
        self._scrim_surf: Optional[pygame.Surface] = None

    def _scrim(self, size: Tuple[int, int]) -> pygame.Surface:
        """The subtle dark scrim over the backdrop (built once per size): one
        colour and one surface alpha, far faster to blend in the browser than
        a new per-pixel-alpha surface each frame."""
        scrim = self._scrim_surf
        if scrim is None or scrim.get_size() != size:
            scrim = self._scrim_surf = pygame.Surface(size)
            scrim.fill((8, 12, 24))
            scrim.set_alpha(175)
        return scrim

    def _draw_scrim(self, picture: pygame.Surface) -> None:
        if gpu_renderer.is_gpu_surface(picture):
            gpu_renderer.fill_blend(picture, (8, 12, 24, 175))
        else:
            picture.blit(self._scrim(picture.get_size()), (0, 0))

    def _skin_frame(self, skin_idx: int) -> Optional[pygame.Surface]:
        if skin_idx not in self._skin_cache:
            try:
                skin_path = CollectableManager.SKIN_PATHS[skin_idx % len(CollectableManager.SKIN_PATHS)]
                self._skin_cache[skin_idx] = self._am.get_animation(
                    f"entities/player/{skin_path}/idle", img_dur=6
                ).copy()
            except Exception:
                self._skin_cache[skin_idx] = None
        anim = self._skin_cache[skin_idx]
        if anim is None:
            return None
        anim.update()
        return anim.img()

    def handle_actions(self, actions: Sequence[str]) -> None:
        for act in actions:
            if act == "menu_up":
                self.row = (self.row - 1) % 4
            elif act == "menu_down":
                self.row = (self.row + 1) % 4
            elif act in ("options_left", "menu_left", "move_left"):
                self._cycle(-1)
            elif act in ("options_right", "menu_right", "move_right"):
                self._cycle(1)
            elif act == "menu_select":
                self.start_request = (ALL_OPPONENTS[self.diff_idx], self.arena_idx, self.showcase)
            elif act in ("menu_back", "menu_quit"):
                self.request_back = True

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        for e in events:
            if e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_RETURN, pygame.K_SPACE):
                    self.start_request = (ALL_OPPONENTS[self.diff_idx], self.arena_idx, self.showcase)
                elif e.key == pygame.K_ESCAPE:
                    self.request_back = True
            elif e.type == pygame.MOUSEMOTION:
                for idx, rect in enumerate(self._row_rects):
                    if rect.collidepoint(e.pos):
                        self.row = idx
                        break
            elif e.type == pygame.MOUSEBUTTONDOWN and e.button == 1:
                for idx, rect in enumerate(self._row_rects):
                    if rect.collidepoint(e.pos):
                        self.row = idx
                        if idx == 3:
                            self.start_request = (ALL_OPPONENTS[self.diff_idx], self.arena_idx, self.showcase)
                        else:
                            self._cycle(-1 if e.pos[0] < rect.centerx else 1)
                        break

    def _cycle(self, delta: int) -> None:
        if self.row == 0:
            self.diff_idx = (self.diff_idx + delta) % len(ALL_OPPONENTS)
        elif self.row == 1:
            self.arena_idx = (self.arena_idx + delta) % len(ARENAS)
        elif self.row == 2:
            self.showcase = not self.showcase

    def update(self, dt: float) -> None:
        self._tick += 1

    def render(self, surface: pygame.Surface) -> None:
        w, h = surface.get_size()
        # Background
        try:
            from scripts import menu_demo

            demo = menu_demo.menu_demo()
            if demo is not None:
                # Subtle dark scrim, over the picture before the browser upscales it
                demo.render(surface, overlay=self._draw_scrim)
            else:
                surface.fill((12, 16, 30))
                self._draw_scrim(surface)
        except Exception:
            surface.fill((12, 16, 30))
            self._draw_scrim(surface)

        card_w = min(900, w - 48)
        card_h = min(560, h - 48)
        card = pygame.Rect((w - card_w) // 2, (h - card_h) // 2, card_w, card_h)
        prof = ALL_OPPONENTS[self.diff_idx]
        arena = ARENAS[self.arena_idx]

        draw_card(surface, card, bg=PANEL_BG_DEEP, rim=(*prof.accent_rgb, 190))

        # Title header
        title = _render_text("SHADOW DUEL", 28, TEXT_PRIMARY)
        surface.blit(title, (card.x + 28, card.y + 22))
        btxt = _render_text("RL NEURAL ARENA", 11, prof.accent_rgb)
        badge_w = btxt.get_width() + 24
        badge_rect = pygame.Rect(card.right - badge_w - 28, card.y + 24, badge_w, 28)
        draw_pill(surface, badge_rect, bg=PILL_ACTIVE_BG, border=(*prof.accent_rgb, 210))
        surface.blit(btxt, btxt.get_rect(center=badge_rect.center))

        sub = _render_text("1v1 Ninja Combat - Best of 3 - Trained via Self-Play PPO", 11, TEXT_MUTED)
        surface.blit(sub, (card.x + 28, card.y + 62))
        draw_divider(surface, card.x + 24, card.right - 24, card.y + 88)

        # Skin showcase preview on right side (top) + Live Arena thumbnail (bottom)
        preview_w = 228
        preview_x = card.right - preview_w - 28
        preview_rect = pygame.Rect(preview_x, card.y + 106, preview_w, 194)
        draw_card(surface, preview_rect, bg=PANEL_BG, rim=(*prof.accent_rgb, 140), shadow_offset=4)
        frame = self._skin_frame(prof.skin_index)
        if frame is not None:
            scaled = _enlarged(frame, 4)
            surface.blit(scaled, scaled.get_rect(center=(preview_rect.centerx, preview_rect.centery - 22)))
        pname = _render_text(prof.label, 14, prof.accent_rgb)
        surface.blit(pname, pname.get_rect(centerx=preview_rect.centerx, y=preview_rect.bottom - 50))
        pkind = "NEURAL POLICY" if prof.model_file else "SCRIPTED BOT"
        pk_surf = _render_text(pkind, 10, TEXT_MUTED)
        surface.blit(pk_surf, pk_surf.get_rect(centerx=preview_rect.centerx, y=preview_rect.bottom - 26))

        arena_card = pygame.Rect(preview_x, preview_rect.bottom + 14, preview_w, 134)
        draw_card(surface, arena_card, bg=PANEL_BG, rim=(*ACCENT_RIM[:3], 150), shadow_offset=4)
        thumb_w = preview_w - 16
        thumb_h = 96
        thumb = get_arena_thumbnail(self.arena_idx, self._am, (thumb_w, thumb_h))
        surface.blit(thumb, (arena_card.x + 8, arena_card.y + 8))
        gpu_renderer.draw_rect(surface, ACCENT_RIM[:3], (arena_card.x + 8, arena_card.y + 8, thumb_w, thumb_h), 1)
        aname = _render_text(arena.name.upper(), 10, READY_CYAN)
        surface.blit(aname, aname.get_rect(centerx=arena_card.centerx, y=arena_card.bottom - 22))

        # Interactive selector rows on the left
        left_x = card.x + 28
        row_w = card.w - preview_w - 76
        rows = [
            ("OPPONENT", f"<  {prof.label}  >", prof.subtitle),
            ("ARENA", f"<  {arena.name}  >", arena.subtitle),
            (
                "MODE",
                "< AI Showcase (RL vs Bot) >" if self.showcase else "< You vs AI (Best of 3) >",
                (
                    "Watch RL Shadow Rival fight Scripted Tactician live!"
                    if self.showcase
                    else "Dash, Katana Parry, Shuriken & Stomp combat"
                ),
            ),
        ]

        self._row_rects = []
        y = card.y + 106
        for i, (label, value, desc) in enumerate(rows):
            active = self.row == i
            r_rect = pygame.Rect(left_x, y, row_w, 72)
            self._row_rects.append(r_rect)
            draw_pill(
                surface,
                r_rect,
                bg=PILL_ACTIVE_BG if active else PILL_BG,
                border=(*prof.accent_rgb, 230) if active else PANEL_INNER,
            )
            lbl = _render_text(label, 10, prof.accent_rgb if active else TEXT_MUTED)
            val = _render_text(value, 15, TEXT_PRIMARY)
            dsc = _render_text(desc[:60], 10, TEXT_MUTED)
            surface.blit(lbl, (r_rect.x + 14, r_rect.y + 8))
            surface.blit(val, (r_rect.x + 14, r_rect.y + 27))
            surface.blit(dsc, (r_rect.x + 14, r_rect.y + 52))
            y += 84

        # Start Duel button
        btn_rect = pygame.Rect(left_x, y + 6, row_w, 48)
        self._row_rects.append(btn_rect)
        btn_active = self.row == 3
        draw_pill(
            surface,
            btn_rect,
            bg=PILL_SUCCESS_BG if btn_active else PILL_ACTIVE_BG,
            border=(*SUCCESS_GREEN, 240) if btn_active else (*prof.accent_rgb, 200),
        )
        btn_txt = _render_text(
            fill_prompts("<select> - WATCH AI SHOWCASE" if self.showcase else "<select> - START DUEL"),
            16,
            TEXT_PRIMARY,
        )
        surface.blit(btn_txt, btn_txt.get_rect(center=btn_rect.center))

        # Controls legend bar at bottom
        draw_divider(surface, card.x + 24, card.right - 24, card.bottom - 66)
        pad = DEVICES.active
        extras: List[LegendItem] = [] if pad else [(["TAB"], "AI Brain HUD")]
        if not DEVICES.touch:
            extras.append((_key_of("restart"), "Rematch"))
            extras.append(([f"{pad.family}:{menu_buttons(pad.family)[1]}" if pad else "ESC"], "Back"))
        ctrl1 = draw_legend(controls_legend(), 10, READY_CYAN)
        ctrl2 = draw_legend(extras, 10, TEXT_MUTED)
        surface.blit(ctrl1, ctrl1.get_rect(centerx=card.centerx, y=card.bottom - 54))
        surface.blit(ctrl2, ctrl2.get_rect(centerx=card.centerx, y=card.bottom - 31))
        self.back.render(surface)


class DuelGameState(State):
    """Live 60 Hz 1v1 Shadow Duel running on DuelSim with Ninja Game visuals & RL Brain HUD."""

    gpu_native = True
    name = "DuelGameState"

    def __init__(
        self,
        profile: Optional[DifficultyProfile] = None,
        arena_id: int = 0,
        *,
        showcase: bool = False,
        best_of: int = 3,
    ) -> None:
        self.profile = profile or DIFFICULTY_PROFILES[1]
        self.arena_id = arena_id % len(ARENAS)
        self.showcase = showcase
        self.best_of = best_of

        # The match (rounds, countdowns, hitstop, score); its first round starts at the end of __init__
        self.match = DuelMatch(self.arena_id, best_of=best_of, max_ticks=3600)
        self.am = AssetManager.get()
        self.audio = AudioService.get()

        # Build visual Tilemap using real Ninja Game tile assets + bespoke ArenaStage aesthetics
        self._tile_game = type("_TMHost", (), {"assets": self._load_tile_assets()})()
        self._build_arena(self.arena_id)

        try:
            self.star_img = self.am.get_image("star.png")
        except Exception:
            self.star_img = None

        try:
            self._slash_imgs: List[pygame.Surface] = list(self.am.get_image_frames("weapons/slash"))
        except Exception:
            self._slash_imgs = []

        # Fighter skin animations
        self._set_skins(5 if showcase else settings.selected_skin, 2 if showcase else self.profile.skin_index)
        self.trails: List[List[Tuple[int, float, float, pygame.Surface, bool]]] = [[], []]
        self.hit_flash = [0, 0]

        # AI controllers
        self.agent0: Optional[LiveDuelAgent] = None
        self.agent1: Optional[LiveDuelAgent] = None
        self.bot1: Optional[DuelBot] = None
        self._init_controllers()

        # The fighter at the keyboard (None: the AI fights both sides)
        self.me: Optional[int] = None if showcase else 0
        self.screenshake = 0
        self.fx_tick = 0
        self.show_brain_hud = True
        self.request_menu = False
        self.request_setup = False
        self._link_hits: List[Tuple[pygame.Rect, str]] = []
        self._link_clicks = LinkClicks()
        self._choices: List[Tuple[pygame.Rect, str]] = []  # what to do after the match, for a finger
        self._hover_pos: Optional[Tuple[int, int]] = None

        # What the human player (fighter 0) holds and presses
        self.intent = DuelIntent()

        # FX pools
        self.sparks: List[_SparkFX] = []
        self.popups: List[_PopupFX] = []
        self._world_surf = pygame.Surface((VIEW_W, VIEW_H))
        self._rng = random.Random(1337)

        # Cumulative match stats for end-of-match card
        self.match.on_round_start = self._start_round
        self._start_round()

    def _build_arena(self, arena_id: int) -> None:
        """The arena's tiles and stage art (pre-rendered once: the arena never changes in a fight)."""
        self.arena_id = arena_id
        self.arena = get_arena(arena_id)
        self.tilemap = Tilemap(self._tile_game, tile_size=TILE_SIZE)
        self.tilemap.tilemap = build_tilemap_dict(self.arena)
        self.tilemap.autotile()
        self.tilemap.invalidate_spatial_cache()

        self.stage = ArenaStage(arena_id, self.am)
        self._tile_layer = pygame.Surface((VIEW_W, VIEW_H), pygame.SRCALPHA)
        ox0 = (ARENA_W_PX - VIEW_W) // 2
        oy0 = (ARENA_H_PX - VIEW_H) // 2
        self.tilemap.render(self._tile_layer, offset=(ox0, oy0))
        self.stage.grade_tiles(self._tile_layer, self.arena)

    def _set_skins(self, skin0: int, skin1: int) -> None:
        """Dress the fighters (the animations start over)."""
        self.p0_skin = skin0
        self.p1_skin = skin1
        self.anims = [_load_skin_anims(self.am, skin0), _load_skin_anims(self.am, skin1)]
        self.cur_anim = [self.anims[0]["idle"], self.anims[1]["idle"]]
        self.cur_action = ["idle", "idle"]

    def _load_tile_assets(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for key in ("stone", "grass", "sand", "mars", "decor"):
            try:
                out[key] = self.am.get_image_frames(f"tiles/{key}")
            except Exception:
                pass
        return out

    def _load_policy(self, path: str) -> Optional[NumpyDuelPolicy]:
        candidates = [path, DEFAULT_MODEL_PATH, os.path.join("data", "models", "shadow_duel_apprentice.npz")]
        for cand in candidates:
            if cand and os.path.exists(cand):
                try:
                    return NumpyDuelPolicy.load(cand)
                except Exception:
                    pass
        return None

    def _init_controllers(self) -> None:
        if self.showcase:
            # Fighter 0 = RL Shadow Rival (v3), Fighter 1 = Hand-coded Tactician Bot!
            pol = self._load_policy(DEFAULT_MODEL_PATH)
            if pol is not None:
                self.agent0 = LiveDuelAgent(pol, temperature=0.68, top_p=0.90, reaction_delay=1, seed=101)
            self.bot1 = make_bot("tactician", seed=202)
            self.p0_label = "SHADOW RIVAL [RL]"
            self.p1_label = "TACTICIAN [BOT]"
        else:
            self.p0_label = "YOU"
            self.p1_label = self.profile.label.upper()
            if self.profile.model_file:
                pol = self._load_policy(self.profile.model_file)
                if pol is not None:
                    self.agent1 = LiveDuelAgent(
                        pol,
                        temperature=self.profile.temperature,
                        top_p=self.profile.top_p,
                        reaction_delay=self.profile.reaction_delay,
                        seed=random.randint(1, 99999),
                    )
                else:
                    self.bot1 = make_bot("tactician", seed=42)
            else:
                self.bot1 = make_bot("tactician", seed=random.randint(1, 99999))

    @property
    def legend(self) -> List[LegendItem]:
        """The bar at the bottom: the keys or buttons of the device in use."""
        brain: List[LegendItem] = [] if DEVICES.active else [(["TAB"], "AI Brain")]
        if self.showcase:
            restart: List[LegendItem] = [] if DEVICES.touch else [(_key_of("restart"), "Restart")]
            return [([], "SHOWCASE MODE"), *brain, *restart, leave_key("Menu")]
        return [*controls_legend(), *brain]

    @property
    def end_hint(self) -> str:
        """The keys on the match's result card (a controller has no button for the rematch)."""
        rematch = "" if DEVICES.active else "ENTER Rematch | "
        return f"{rematch}{action_label('restart', duel=True)} Setup | {leave_label()} Menu"

    # The match's state, read (and in tests set) as the duel's own
    sim = property(lambda self: self.match.sim)
    scores = property(lambda self: self.match.scores)
    round_num = property(lambda self: self.match.round_num)
    stats = property(lambda self: self.match.stats)
    wins_needed = property(lambda self: self.match.wins_needed)

    @property
    def phase(self) -> str:
        return self.match.phase

    @phase.setter
    def phase(self, value: str) -> None:
        self.match.phase = value

    @property
    def hitstop(self) -> int:
        return self.match.hitstop

    @property
    def phase_timer(self) -> int:
        return self.match.phase_timer

    def _start_round(self) -> None:
        """A round was set up (DuelMatch.start_round): controllers and effects start fresh."""
        if self.agent0 is not None:
            self.agent0.reset(self.sim, 0)
        if self.agent1 is not None:
            self.agent1.reset(self.sim, 1)
        if self.bot1 is not None:
            self.bot1.reset(self.round_num * 100 + self._rng.randint(1, 999))
        self.trails = [[], []]
        self.hit_flash = [0, 0]
        self.sparks.clear()
        self.popups.clear()
        self.intent.clear()

    def _restart_match(self) -> None:
        self.match.restart()

    def handle_actions(self, actions: Sequence[str]) -> None:
        for act in actions:
            if act == "pause_toggle" or act == "menu_back":
                self.request_menu = True

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        if self.phase == "match_end" and self._link_clicks.process(events, self._link_hits):
            self._play("menu_select")
        for e in events:
            if e.type == pygame.MOUSEBUTTONDOWN and e.button == 1 and self.phase == "match_end":
                choice = next((name for rect, name in self._choices if rect.collidepoint(e.pos)), None)
                if choice is not None:
                    self._play("menu_select")
                    self._choose(choice)
                    return
            e = bindings.as_key(e)
            if e.type == pygame.KEYDOWN:
                action = bindings.key_action(e.key, duel=True)
                if action == "pause_toggle":
                    self.request_menu = True
                elif e.key == pygame.K_TAB and action is None:
                    self.show_brain_hud = not self.show_brain_hud
                elif action == "restart":
                    if self.phase == "match_end":
                        self.request_setup = True
                    else:
                        self._restart_match()
                elif e.key == pygame.K_RETURN and self.phase == "match_end":
                    self._restart_match()
                elif not self.showcase:
                    self._press(e.key, True)
            elif e.type == pygame.KEYUP and not self.showcase:
                self._press(e.key, False)
            elif e.type == pygame.MOUSEMOTION:
                self._hover_pos = e.pos

    def _choose(self, choice: str) -> None:
        if choice == "rematch":
            self._restart_match()
        elif choice == "setup":
            self.request_setup = True
        else:
            self.request_menu = True

    def _press(self, key: int, down: bool) -> None:
        """A key of the human fighter: the campaign's own bindings (settings), so
        moving, jumping, dashing, rolling and shooting work as in every level,
        with block / parry and shuriken on top."""
        held, press = duel_key(key)
        if held == "left":
            self.intent.left = down
        elif held == "right":
            self.intent.right = down
        elif down and press:
            self.intent.press(press)

    def _human_action(self) -> Tuple[int, bool]:
        """Map the human's held keys and buffered presses onto DuelSim's action space."""
        return self.intent.action(self.sim, 0)

    def _spawn_burst(
        self, x: float, y: float, color: Tuple[int, int, int], count: int = 16, speed: float = 3.2
    ) -> None:
        for _ in range(count):
            ang = self._rng.uniform(0, math.tau)
            spd = self._rng.uniform(0.8, speed)
            life = self._rng.randint(10, 22)
            self.sparks.append(_SparkFX(x, y, math.cos(ang) * spd, math.sin(ang) * spd, color, life, life))

    def _add_popup(self, text: str, x: float, y: float, color: Tuple[int, int, int], life: int = 42) -> None:
        # Over the ones still there, which rise as fast, not across them
        for pop in sorted(self.popups, key=lambda p: -p.y):
            if abs(pop.x - x) < POPUP_W and abs(pop.y - y) < POPUP_H:
                y = pop.y - POPUP_H
        self.popups.append(_PopupFX(text, x, y, -0.45, color, life, life))

    def _consume_fx(self, events: Sequence[Tuple[str, Dict[str, Any]]]) -> None:
        """Sound, sparks, popups and shake for the sim's events (DuelMatch sets the hitstop)."""
        for ev, d in events:
            if ev == "hit":
                self.screenshake = max(self.screenshake, 10)
                self.hit_flash[d["victim"]] = 8
                self._play("hurt" if d["victim"] == self.me else "hit")
                self._spawn_burst(d["x"], d["y"], (255, 110, 96), count=22, speed=4.0)
                self.stage.add_impact_glow(d["x"], d["y"], (255, 128, 96), radius=46, life=11, strength=0.85)
                cause = d.get("cause", "")
                if d.get("counter"):
                    self._add_popup("COUNTER!", d["x"], d["y"] - 12, COIN_GOLD, 48)
                    self.stage.add_impact_glow(d["x"], d["y"], COIN_GOLD, radius=58, life=14, strength=0.95)
                elif cause == "stomp":
                    self._add_popup("STOMP!", d["x"], d["y"] - 12, READY_CYAN, 44)
                elif cause == "parry_star":
                    self._add_popup("DEFLECT HIT!", d["x"], d["y"] - 14, COIN_GOLD, 52)
            elif ev == "parry":
                self.screenshake = max(self.screenshake, 8)
                self._play("blade")
                self._spawn_burst(d["x"], d["y"], COIN_GOLD, count=24, speed=4.5)
                self.stage.add_impact_glow(d["x"], d["y"], (255, 224, 112), radius=56, life=14, strength=1.0)
                lbl = f"PARRY x{d['parry_count']}!" if d["parry_count"] > 1 else "PARRY!"
                self._add_popup(lbl, d["x"], d["y"] - 12, COIN_GOLD, 50)
            elif ev == "clash":
                self.screenshake = max(self.screenshake, 12)
                self._play("blade")
                self._spawn_burst(d["x"], d["y"], (255, 245, 180), count=28, speed=4.8)
                self.stage.add_impact_glow(d["x"], d["y"], (255, 246, 176), radius=64, life=16, strength=1.0)
                self._add_popup("CLASH!", d["x"], d["y"] - 12, (255, 244, 156), 48)
            elif ev == "dash":
                self._play("dash")
                self._spawn_burst(d["x"], d["y"], (180, 220, 255), count=7, speed=1.8)
            elif ev == "jump":
                self._play("jump")
            elif ev == "wall_jump":
                self._play("wall_jump")
                self._spawn_burst(d["x"], d["y"], (210, 220, 235), count=8, speed=1.6)
            elif ev == "slash":
                self._play("sword")
            elif ev == "throw":
                self._play("throw")
            elif ev == "star_wall":
                self._spawn_burst(d["x"], d["y"], (220, 230, 255), count=6, speed=1.5)
            elif ev == "ko":
                self.screenshake = max(self.screenshake, 16)
                self._play("level_clear")

    def _play(self, sfx: str, volume: float = 1.0) -> None:
        try:
            if volume == 1.0:
                self.audio.play(sfx)
            else:
                self.audio.play(sfx, volume=volume)
        except Exception:
            pass

    def on_enter(self, previous: "State | None") -> None:
        if os.environ.get("NINJA_GAME_TESTING") != "1":
            try:
                from scripts.audio_service import FINALE_MUSIC

                self.audio.play_music(FINALE_MUSIC, loops=-1, fade_ms=900)
                self.audio.play_world_ambience("ambience_sky", fade_frames=30)
                self.audio.set_underwater(False, immediate=True)
                self.audio.set_wall_slide(False)
            except Exception:
                pass

    def on_exit(self, next_state: "State | None") -> None:
        try:
            self.audio.set_wall_slide(False)
            self.audio.set_underwater(False)
        except Exception:
            pass

    def update(self, dt: float) -> None:
        self._update_visuals()
        self.intent.decay()

        frozen = self.match.hitstop > 0
        act0 = act1 = (ACT_IDLE, False)
        if self.match.fighting:
            act0, act1 = self._decide_actions()
        events = self.match.advance(act0, act1)
        if frozen:
            return
        self._consume_fx(events)
        self._advance_animations()

    def _update_visuals(self) -> None:
        """What runs every frame, the fight frozen or not: audio, stage, shake, sparks, popups, trails."""
        try:
            self.audio.update()
        except Exception:
            pass
        self.fx_tick += 1
        self.stage.update()
        self.screenshake = max(0, self.screenshake - 1)
        for i in (0, 1):
            if self.hit_flash[i] > 0:
                self.hit_flash[i] -= 1

        # Update particles & popups even during hitstop/countdown
        alive_sparks = []
        for s in self.sparks:
            s.x += s.vx
            s.y += s.vy
            s.vx *= 0.92
            s.vy = s.vy * 0.92 + 0.06
            s.life -= 1
            if s.life > 0:
                alive_sparks.append(s)
        self.sparks = alive_sparks

        alive_pops = []
        for p in self.popups:
            p.y += p.vy
            p.life -= 1
            if p.life > 0:
                alive_pops.append(p)
        self.popups = alive_pops

        # Prune expired dash trails even during hitstop so trail age never exceeds DASH_TRAIL_TICKS
        for i in (0, 1):
            if self.trails[i]:
                self.trails[i] = [e for e in self.trails[i] if self.fx_tick - e[0] < DASH_TRAIL_TICKS][-DASH_TRAIL_LEN:]

    def _decide_actions(self) -> Tuple[Tuple[int, bool], Tuple[int, bool]]:
        """Both fighters' (action, tap) this tick: the human or the showcase AI, and the rival."""
        if self.showcase:
            if self.agent0 is not None:
                act0, tap0 = self.agent0.decide_tick(self.sim, 0)
            else:
                act0, tap0 = ACT_IDLE, False
        else:
            act0, tap0 = self._human_action()

        if self.agent1 is not None:
            act1, tap1 = self.agent1.decide_tick(self.sim, 1)
        elif self.bot1 is not None:
            tap1 = (self.sim.tick % 4) == 0
            if tap1:
                self._bot1_act = self.bot1.act(self.sim, 1)
            act1 = getattr(self, "_bot1_act", ACT_IDLE)
        else:
            act1, tap1 = ACT_IDLE, False
        return (act0, tap0), (act1, tap1)

    def _advance_animations(self) -> None:
        for i, f in enumerate(self.sim.fighters):
            act_name = f.action_name
            if act_name != self.cur_action[i] and act_name in self.anims[i]:
                self.cur_action[i] = act_name
                self.cur_anim[i] = self.anims[i][act_name].copy()
            self.cur_anim[i].update()
            if f.dash_active and self.fx_tick % 2 == 0:
                self.trails[i].append((self.fx_tick, f.x, f.y, self.cur_anim[i].img(), f.flip))
            self.trails[i] = [e for e in self.trails[i] if self.fx_tick - e[0] < DASH_TRAIL_TICKS][-DASH_TRAIL_LEN:]

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    def _draw_fighter(self, surf: pygame.Surface, idx: int, ox: int, oy: int) -> None:
        f = self.sim.fighters[idx]
        # Blink during invulnerability
        if f.invulnerable > 0 and (f.invulnerable // 4) % 2 == 1:
            return

        # Dash afterimages
        for t, tx, ty, img, fl in self.trails[idx]:
            age = self.fx_tick - t
            if age <= 0 or age >= DASH_TRAIL_TICKS:
                continue
            alpha = max(1, min(255, round(DASH_TRAIL_ALPHA * (1.0 - age / DASH_TRAIL_TICKS))))
            ghost = afterimage(img, alpha)
            left, top = 3 + (img.get_width() - 14) // 2, 3 + img.get_height() - 18
            surf.blit(flip_x(ghost) if fl else ghost, (round(tx - ox - left), round(ty - oy - top)))

        img = self.cur_anim[idx].img()
        flipped = flip_x(img) if f.flip else img
        draw_x = round(f.x - ox - 3 - (img.get_width() - 14) // 2)
        draw_y = round(f.y - oy - 3 - (img.get_height() - 18))

        # Crisp 1px silhouette outline for clear figure-ground readability against any backdrop
        outline = _silhouette(flipped, (8, 10, 18, 220))
        for odx, ody in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            surf.blit(outline, (draw_x + odx, draw_y + ody))

        if self.hit_flash[idx] > 0:
            surf.blit(_silhouette(flipped, (255, 255, 255, 255)), (draw_x, draw_y))
        else:
            surf.blit(flipped, (draw_x, draw_y))

        # Katana slash arc VFX (layered pixel-art slash sprite + luminous crescent)
        if f.slash_vfx > 0:
            sx, sy, sw, sh = f.slash_box()
            alpha = max(0, min(255, int(220 * (f.slash_vfx / 7.0))))
            arc_surf = _slash_arc(
                (int(sw), int(sh)), (140, 232, 255) if idx == 0 else self.profile.accent_rgb, alpha, bool(f.flip)
            )
            surf.blit(arc_surf, (round(sx - ox), round(sy - oy)))
            if self._slash_imgs:
                s_idx = min(len(self._slash_imgs) - 1, max(0, (7 - f.slash_vfx) * len(self._slash_imgs) // 7))
                s_img = self._slash_imgs[s_idx]
                if f.flip:
                    s_img = flip_x(s_img)
                surf.blit(s_img, s_img.get_rect(center=(round(sx + sw * 0.5 - ox), round(sy + sh * 0.5 - oy))))

        # Crisp tiny indicator triangle above player 0 ("YOU")
        tri_x = round(f.cx - ox)
        tri_y = round(f.y - oy - 7)
        tri_col = READY_CYAN if idx == 0 else self.profile.accent_rgb
        surf.blit(_marker(tri_col), (tri_x - 3, tri_y - 3))

    def render(self, surface: pygame.Surface) -> None:
        w, h = surface.get_size()

        # 1. Bespoke pixel-art stage backdrop, architecture, animated props & background atmosphere
        gpu = surface if isinstance(surface, gpu_renderer.GPUSurface) else None
        ws: Any = self._world_surf
        if gpu is not None:
            density = hd.DENSITY if settings.hd_graphics else 1
            ws = gpu.ctx.target_surface("duel_world", (VIEW_W, VIEW_H), density)
        ox = (ARENA_W_PX - VIEW_W) // 2
        oy = (ARENA_H_PX - VIEW_H) // 2
        self.stage.render_background(ws)

        # 2. Color-graded arena tilemap
        ws.blit(self._tile_layer, (0, 0))

        # 3. Projectiles (spinning ninja stars; parried stars glow bright gold!)
        for proj in self.sim.projectiles:
            px, py = round(proj.x - ox), round(proj.y - oy)
            if proj.parried:
                gpu_renderer.draw_circle(ws, COIN_GOLD, (px, py), 5)
                gpu_renderer.draw_circle(ws, (255, 255, 255), (px, py), 2)
            elif self.star_img is not None:
                rot = _turned(self.star_img, (self.fx_tick * 24) % 360)
                ws.blit(rot, rot.get_rect(center=(px, py)))
            else:
                col = READY_CYAN if proj.owner == 0 else self.profile.accent_rgb
                gpu_renderer.draw_circle(ws, col, (px, py), 3)

        # 4. Fighters & Sparks
        self._draw_fighter(ws, 0, ox, oy)
        self._draw_fighter(ws, 1, ox, oy)

        for sp in self.sparks:
            sx, sy = round(sp.x - ox), round(sp.y - oy)
            rad = max(1, int(2.5 * sp.life / sp.max_life))
            gpu_renderer.draw_circle(ws, sp.color, (sx, sy), rad)

        # 5. Dynamic stage lighting (lanterns, braziers, crystals, combat auras), fg particles & vignette
        self.stage.render_foreground_fx(
            ws,
            self.sim.fighters,
            self.sim.projectiles,
            (self.p0_skin, self.p1_skin),
        )

        # 6. Floating world popups (PARRY!, CLASH!, COUNTER!, STOMP!) crisp over lighting
        for pop in self.popups:
            ptxt = _render_text(pop.text, 8, pop.color)
            ws.blit(ptxt, ptxt.get_rect(center=(round(pop.x - ox), round(pop.y - oy))))

        # 7. Upscale crisp pixel art to window with screenshake (reuse buffer: zero per-frame alloc)
        # Keep the fixed 16:9 arena unstretched and centered on wider smartphone screens.
        arena_w = min(w, round(h * VIEW_W / VIEW_H)) if w * VIEW_H > h * VIEW_W else w
        arena_x = (w - arena_w) // 2
        shake_x = self._rng.randint(-self.screenshake, self.screenshake) // 2 if self.screenshake else 0
        shake_y = self._rng.randint(-self.screenshake, self.screenshake) // 2 if self.screenshake else 0
        if gpu is not None:
            if shake_x or shake_y or arena_x:
                gpu.fill((8, 10, 18))
            gpu.draw_even(ws, (arena_x + shake_x, shake_y, arena_w, h))
        elif (
            arena_x == 0
            and shake_x == 0
            and shake_y == 0
            and surface.get_bitsize() == ws.get_bitsize()
            and surface.get_masks() == ws.get_masks()
        ):
            pygame.transform.scale(ws, (w, h), surface)
        else:
            buf = getattr(self, "_scaled_buf", None)
            if (
                buf is None
                or buf.get_size() != (arena_w, h)
                or buf.get_bitsize() != ws.get_bitsize()
                or buf.get_masks() != ws.get_masks()
            ):
                buf = pygame.Surface((arena_w, h), 0, ws)
                self._scaled_buf = buf
            pygame.transform.scale(ws, (arena_w, h), buf)
            if shake_x or shake_y or arena_x:
                surface.fill((8, 10, 18))
            surface.blit(buf, (arena_x + shake_x, shake_y))

        # 3. HUD & Overlays
        self._render_hud(surface)
        if self.show_brain_hud:
            self._render_brain_hud(surface)
        if self.phase == "countdown":
            self._render_center_banner(
                surface, "FIGHT!" if self.phase_timer < 20 else str(self.phase_timer // 25 + 1), COIN_GOLD
            )
        elif self.phase == "round_end":
            win_lbl = (
                f"{self.p0_label} TAKES ROUND {self.round_num}!"
                if self.sim.winner == 0
                else (f"{self.p1_label} TAKES ROUND {self.round_num}!" if self.sim.winner == 1 else "DOUBLE KO!")
            )
            mine = self.sim.winner == (0 if self.me is None else self.me)
            self._render_center_banner(surface, win_lbl, SUCCESS_GREEN if mine else WARN_RED)
        elif self.phase == "match_end":
            self._render_match_end_card(surface)

    def _render_fighter_bar(
        self,
        surface: pygame.Surface,
        rect: pygame.Rect,
        label: str,
        fighter: FighterState,
        score: int,
        accent: Tuple[int, int, int],
        right_align: bool = False,
    ) -> None:
        draw_card(surface, rect, bg=PANEL_BG, rim=(*accent, 180), shadow_offset=4)
        name_s = _render_text(label, 15, accent)
        if right_align:
            surface.blit(name_s, (rect.right - name_s.get_width() - 14, rect.y + 8))
        else:
            surface.blit(name_s, (rect.x + 14, rect.y + 8))

        # Round win pips
        for r in range(self.wins_needed):
            px = (rect.x + 14 + r * 16) if right_align else (rect.right - 14 - (self.wins_needed - r) * 16)
            py = rect.y + 12
            filled = r < score
            gpu_renderer.draw_circle(surface, COIN_GOLD if filled else (52, 62, 84), (px + 5, py + 5), 5)

        # HP Hearts bar (5 segments)
        seg_w = (rect.w - 28 - (DUEL_MAX_HP - 1) * 5) // DUEL_MAX_HP
        for i in range(DUEL_MAX_HP):
            idx = (DUEL_MAX_HP - 1 - i) if right_align else i
            sx = rect.x + 14 + i * (seg_w + 5)
            sy = rect.y + 32
            alive = idx < fighter.hp
            col = accent if alive else (28, 36, 54)
            rim = (220, 235, 250) if alive else (54, 66, 92)
            if seg_w > 0:  # (a tiny surface has no room for them)
                surface.blit(_heart_segment((seg_w, 12), col, rim), (sx, sy))

        # Cooldown mini-indicators (DASH / KATANA / STAR)
        cd_y = rect.y + 50
        cds = [
            ("DASH", 1.0 - abs(fighter.dashing) / float(DASH_DURATION_FRAMES), READY_CYAN),
            ("BLADE", 1.0 - fighter.slash_cooldown / float(DUEL_SLASH_COOLDOWN), COIN_GOLD),
            ("STAR", 1.0 - fighter.star_cooldown / float(DUEL_STAR_COOLDOWN), SUCCESS_GREEN),
        ]
        cw = (rect.w - 40) // 3
        for ci, (clbl, frac, ccol) in enumerate(cds):
            cx = rect.x + 14 + ci * (cw + 6)
            t = _render_text(clbl, 9, TEXT_PRIMARY if frac >= 0.99 else TEXT_MUTED)
            surface.blit(t, (cx, cd_y))
            bar_r = pygame.Rect(cx, cd_y + 12, cw, 5)
            draw_progress_bar(surface, bar_r, frac, fill_color=ccol if frac >= 0.99 else (90, 108, 136))

    def _render_hud(self, surface: pygame.Surface) -> None:
        from scripts import web_runtime

        w, h = surface.get_size()
        safe_top, safe_right, _, safe_left = web_runtime.safe_area_insets(w, h)
        f0, f1 = self.sim.fighters
        bar_w = min(310, (w - safe_left - safe_right - 170) // 2)
        y = 14 + safe_top
        self._render_fighter_bar(
            surface,
            pygame.Rect(18 + safe_left, y, bar_w, 74),
            self.p0_label,
            f0,
            self.scores[0],
            READY_CYAN,
            right_align=False,
        )
        self._render_fighter_bar(
            surface,
            pygame.Rect(w - 18 - safe_right - bar_w, y, bar_w, 74),
            self.p1_label,
            f1,
            self.scores[1],
            self.profile.accent_rgb,
            right_align=True,
        )

        # Center round / timer badge
        mid = pygame.Rect(w // 2 - 58, y, 116, 56)
        draw_card(surface, mid, bg=PANEL_BG_DEEP, rim=ACCENT_RIM, shadow_offset=4)
        rlbl = _render_text(f"ROUND {self.round_num}", 11, TEXT_MUTED)
        secs_left = max(0, (self.sim.max_ticks - self.sim.tick) // 60)
        tlbl = _render_text(f"{secs_left:02d}s", 22, TEXT_PRIMARY)
        surface.blit(rlbl, rlbl.get_rect(centerx=mid.centerx, y=mid.y + 8))
        surface.blit(tlbl, tlbl.get_rect(centerx=mid.centerx, y=mid.y + 24))

        # Compact bottom control bar
        ht = draw_legend(self.legend, 11, TEXT_MUTED)
        if ht.get_width() > w - 60:  # a small window: the smaller font still fits it
            ht = draw_legend(self.legend, 9, TEXT_MUTED)
        bar = pygame.Rect((w - ht.get_width() - 28) // 2, h - 28, ht.get_width() + 28, 22)
        draw_pill(surface, bar, bg=(8, 12, 24, 175), border=(90, 118, 148, 120))
        surface.blit(ht, ht.get_rect(center=bar.center))

    def _render_brain_hud(self, surface: pygame.Surface) -> None:
        """Sleek live RL Policy telemetry pill: tactical intent, confidence & critic win-prob."""
        agent = self.agent0 if self.showcase else self.agent1
        if agent is None:
            return
        w, _ = surface.get_size()
        box_w = 278
        box_x = 18 if self.showcase else (w - box_w - 18)
        accent = READY_CYAN if self.showcase else self.profile.accent_rgb
        box = pygame.Rect(box_x, 96, box_w, 64)
        draw_card(surface, box, bg=(10, 14, 28, 200), rim=(*accent, 175), shadow_offset=3)

        hdr = _render_text("RL POLICY BRAIN [TAB]", 9, TEXT_MUTED)
        intent = _render_text(agent.last_intent, 13, accent)
        conf = _render_text(f"{agent.last_confidence:.0%}", 11, READY_CYAN)
        surface.blit(hdr, (box.x + 12, box.y + 7))
        surface.blit(intent, (box.x + 12, box.y + 21))
        surface.blit(conf, (box.right - conf.get_width() - 12, box.y + 22))

        # Sigmoid of critic value V(s) -> live estimated win probability!
        win_prob = 1.0 / (1.0 + math.exp(-max(-6.0, min(6.0, agent.last_value * 0.25))))
        v_lbl = _render_text(f"Win Est {win_prob:.0%}", 9, TEXT_MUTED)
        surface.blit(v_lbl, (box.x + 12, box.y + 44))
        bar_x = box.x + 18 + v_lbl.get_width()
        bar = pygame.Rect(bar_x, box.y + 46, max(40, box.right - bar_x - 12), 7)
        draw_progress_bar(surface, bar, win_prob, fill_color=accent)

    def _render_center_banner(self, surface: pygame.Surface, text: str, color: Tuple[int, int, int]) -> None:
        w, h = surface.get_size()
        t = _render_text(text, 34, color)
        rect = pygame.Rect((w - t.get_width() - 60) // 2, h // 2 - 36, t.get_width() + 60, 72)
        draw_card(surface, rect, bg=PANEL_BG_DEEP, rim=(*color, 230))
        surface.blit(t, t.get_rect(center=rect.center))

    def _render_match_end_card(self, surface: pygame.Surface) -> None:
        w, h = surface.get_size()
        gpu_renderer.fill_blend(surface, (6, 10, 20, 150))

        card = pygame.Rect(w // 2 - 230, h // 2 - 145, 460, 290)
        winner = 0 if self.scores[0] > self.scores[1] else 1
        won = winner == (0 if self.me is None else self.me)
        col = SUCCESS_GREEN if won else WARN_RED
        draw_card(surface, card, bg=PANEL_BG_DEEP, rim=(*col, 220))

        if self.me is None:
            headline = f"{self.p0_label if winner == 0 else self.p1_label} WINS!"
        else:
            headline = "VICTORY!" if won else "DEFEATED"
        ht = _render_text(headline, 34, col)
        surface.blit(ht, ht.get_rect(centerx=card.centerx, y=card.y + 22))
        sc = _render_text(f"{self.p0_label}  {self.scores[0]}  -  {self.scores[1]}  {self.p1_label}", 18, TEXT_PRIMARY)
        surface.blit(sc, sc.get_rect(centerx=card.centerx, y=card.y + 66))
        draw_divider(surface, card.x + 24, card.right - 24, card.y + 100)

        rows = [
            ("Parries", f"{self.stats['parries'][0]}  /  {self.stats['parries'][1]}"),
            ("Counter Hits", f"{self.stats['counters'][0]}  /  {self.stats['counters'][1]}"),
            ("Aerial Stomps", f"{self.stats['stomps'][0]}  /  {self.stats['stomps'][1]}"),
            ("Blade & Dash Clashes", str(self.stats["clashes"])),
            ("Wall Jumps", f"{self.stats['wall_jumps'][0]}  /  {self.stats['wall_jumps'][1]}"),
        ]
        y = card.y + 114
        for k, v in rows:
            ks = _render_text(k, 13, TEXT_MUTED)
            vs = _render_text(v, 13, TEXT_PRIMARY)
            surface.blit(ks, (card.x + 36, y))
            surface.blit(vs, (card.right - vs.get_width() - 36, y))
            y += 24

        draw_divider(surface, card.x + 24, card.right - 24, card.bottom - 52)
        self._choices = []
        if DEVICES.touch:
            self._choices = draw_link_pills(
                surface,
                [("Rematch", "rematch", READY_CYAN), ("Setup", "setup", READY_CYAN), ("Menu", "menu", READY_CYAN)],
                right=card.centerx,
                bottom=card.bottom - 9,
                align="center",
                font_size=18,
                gap=20,
            )
        else:
            foot = _render_text(self.end_hint, 12, READY_CYAN)
            surface.blit(foot, foot.get_rect(centerx=card.centerx, y=card.bottom - 34))

        self._link_hits = draw_link_pills(
            surface,
            community_links(),
            right=card.centerx,
            bottom=min(h - 14, card.bottom + 46),
            hover_pos=self._hover_pos,
            align="center",
        )
