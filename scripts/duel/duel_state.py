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
from typing import Any, Dict, List, Optional, Sequence, Tuple

import pygame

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
    ACT_DASH_LEFT,
    ACT_DASH_RIGHT,
    ACT_IDLE,
    ACT_JUMP,
    ACT_JUMP_SLASH,
    ACT_LEFT,
    ACT_LEFT_JUMP,
    ACT_RIGHT,
    ACT_RIGHT_JUMP,
    ACT_ROLL_LEFT,
    ACT_ROLL_RIGHT,
    ACT_SLASH_LEFT,
    ACT_SLASH_RIGHT,
    ACT_STAR_LEFT,
    ACT_STAR_RIGHT,
)
from scripts.duel.arena import ARENAS, ARENA_H_PX, ARENA_W_PX, TILE_SIZE, build_tilemap_dict, get_arena
from scripts.duel.arena_art import ArenaStage, get_arena_thumbnail
from scripts.duel.bots import DuelBot, make_bot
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
    PW,
    DuelSim,
    FighterState,
)
from scripts.entities import afterimage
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
    draw_card,
    draw_divider,
    draw_pill,
    draw_progress_bar,
)
from scripts.settings import settings
from scripts.state_manager import State
from scripts.tilemap import Tilemap
from scripts.ui import UI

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

# World viewport matching close-camera pixel-art clarity (exact 16:9 around 384x240 arena)
# The duel's keys beyond the campaign's bindings (settings.key_bindings["GameState"])
BLOCK_KEYS = (pygame.K_LSHIFT, pygame.K_RSHIFT)  # block / parry
STAR_KEYS = (pygame.K_c, pygame.K_k)  # shuriken

VIEW_W = 416
VIEW_H = 256


def _render_text(text: str, size: int, color: Tuple[int, int, int]) -> pygame.Surface:
    """Render crisp outlined pixel text using Ninja Game's cached UI font."""
    font = UI.get_font(size)
    fg = font.render(text, True, color)
    if size <= 10:
        return fg
    bg = font.render(text, True, (6, 9, 18))
    out = pygame.Surface((fg.get_width() + 2, fg.get_height() + 2), pygame.SRCALPHA)
    out.blit(bg, (2, 2))
    out.blit(fg, (0, 0))
    return out


@dataclass
class _SparkFX:
    x: float
    y: float
    vx: float
    vy: float
    color: Tuple[int, int, int]
    life: int
    max_life: int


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
    name = "DuelSetupState"

    def __init__(self, initial_diff: int = 1, initial_arena: int = 0) -> None:
        self.diff_idx = initial_diff % len(ALL_OPPONENTS)
        self.arena_idx = initial_arena % len(ARENAS)
        self.showcase = False  # False = Human vs AI, True = RL v3 vs Tactician Bot live!
        self.row = 0  # 0: Opponent, 1: Arena, 2: Mode, 3: Start
        self.request_back = False
        self.start_request: Optional[Tuple[DifficultyProfile, int, bool]] = None
        self._tick = 0
        self._am = AssetManager.get()
        self._skin_cache: Dict[int, Any] = {}
        self._row_rects: List[pygame.Rect] = []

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
            elif act in ("menu_left", "move_left"):
                self._cycle(-1)
            elif act in ("menu_right", "move_right"):
                self._cycle(1)
            elif act == "menu_select":
                if self.row == 3:
                    self.start_request = (ALL_OPPONENTS[self.diff_idx], self.arena_idx, self.showcase)
                else:
                    self._cycle(1)
            elif act in ("menu_back", "menu_quit"):
                self.request_back = True

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        for e in events:
            if e.type == pygame.KEYDOWN:
                if e.key in (pygame.K_LEFT, pygame.K_a):
                    self._cycle(-1)
                elif e.key in (pygame.K_RIGHT, pygame.K_d):
                    self._cycle(1)
                elif e.key in (pygame.K_RETURN, pygame.K_SPACE):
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
                demo.render(surface)
            else:
                surface.fill((12, 16, 30))
        except Exception:
            surface.fill((12, 16, 30))

        # Subtle dark scrim
        scrim = pygame.Surface((w, h), pygame.SRCALPHA)
        scrim.fill((8, 12, 24, 175))
        surface.blit(scrim, (0, 0))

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
            scaled = pygame.transform.scale_by(frame, 4)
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
        pygame.draw.rect(surface, (*ACCENT_RIM[:3], 120), (arena_card.x + 8, arena_card.y + 8, thumb_w, thumb_h), 1)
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
            "ENTER - WATCH AI SHOWCASE" if self.showcase else "ENTER - START DUEL",
            16,
            TEXT_PRIMARY,
        )
        surface.blit(btn_txt, btn_txt.get_rect(center=btn_rect.center))

        # Controls legend bar at bottom
        draw_divider(surface, card.x + 24, card.right - 24, card.bottom - 66)
        ctrl1 = _render_text(
            "A/D Move | W Jump | SPACE/RMB Dash | S Roll | X/LMB Katana | C Star",
            10,
            READY_CYAN,
        )
        ctrl2 = _render_text(
            "SHIFT Block & Parry | TAB AI Brain HUD | R Rematch | ESC Back",
            10,
            TEXT_MUTED,
        )
        surface.blit(ctrl1, ctrl1.get_rect(centerx=card.centerx, y=card.bottom - 50))
        surface.blit(ctrl2, ctrl2.get_rect(centerx=card.centerx, y=card.bottom - 28))


class DuelGameState(State):
    """Live 60 Hz 1v1 Shadow Duel running on DuelSim with Ninja Game visuals & RL Brain HUD."""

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
        self.wins_needed = best_of // 2 + 1

        self.sim = DuelSim(arena_id=self.arena_id, record_fx=True, max_ticks=3600)
        self.am = AssetManager.get()
        self.audio = AudioService.get()

        # Build visual Tilemap using real Ninja Game tile assets + bespoke ArenaStage aesthetics
        self.arena = get_arena(self.arena_id)
        self._tile_game = type("_TMHost", (), {"assets": self._load_tile_assets()})()
        self.tilemap = Tilemap(self._tile_game, tile_size=TILE_SIZE)
        self.tilemap.tilemap = build_tilemap_dict(self.arena)
        self.tilemap.autotile()
        self.tilemap.invalidate_spatial_cache()

        self.stage = ArenaStage(self.arena_id, self.am)
        self._tile_layer = pygame.Surface((VIEW_W, VIEW_H), pygame.SRCALPHA)
        ox0 = (ARENA_W_PX - VIEW_W) // 2
        oy0 = (ARENA_H_PX - VIEW_H) // 2
        self.tilemap.render(self._tile_layer, offset=(ox0, oy0))
        self.stage.grade_tiles(self._tile_layer, self.arena)

        try:
            self.star_img = self.am.get_image("star.png")
        except Exception:
            self.star_img = None

        try:
            self._slash_imgs: List[pygame.Surface] = list(self.am.get_image_frames("weapons/slash"))
        except Exception:
            self._slash_imgs = []
        self._outline_cache: Dict[Tuple[int, bool], pygame.Surface] = {}

        # Fighter skin animations
        self.p0_skin = 5 if showcase else settings.selected_skin
        self.p1_skin = 2 if showcase else self.profile.skin_index
        self.anims = [
            _load_skin_anims(self.am, self.p0_skin),
            _load_skin_anims(self.am, self.p1_skin),
        ]
        self.cur_anim = [self.anims[0]["idle"], self.anims[1]["idle"]]
        self.cur_action = ["idle", "idle"]
        self.trails: List[List[Tuple[int, float, float, pygame.Surface, bool]]] = [[], []]
        self.hit_flash = [0, 0]

        # AI controllers
        self.agent0: Optional[LiveDuelAgent] = None
        self.agent1: Optional[LiveDuelAgent] = None
        self.bot1: Optional[DuelBot] = None
        self._init_controllers()

        # Match & Round state
        self.scores = [0, 0]
        self.round_num = 1
        self.phase = "countdown"  # countdown | playing | round_end | match_end
        self.phase_timer = 90  # 1.5s crisp countdown
        self.hitstop = 0
        self.screenshake = 0
        self.fx_tick = 0
        self.show_brain_hud = True
        self.request_menu = False
        self.request_setup = False

        # Live input buffers for human player (fighter 0)
        self._keys_left = False
        self._keys_right = False
        self._buf_jump = 0
        self._buf_dash = 0
        self._buf_slash = 0
        self._buf_star = 0
        self._buf_block = 0
        self._buf_roll = 0

        # FX pools
        self.sparks: List[_SparkFX] = []
        self.popups: List[_PopupFX] = []
        self._world_surf = pygame.Surface((VIEW_W, VIEW_H))
        self._rng = random.Random(1337)

        # Cumulative match stats for end-of-match card
        self.stats: Dict[str, Any] = {
            "parries": [0, 0],
            "clashes": 0,
            "stomps": [0, 0],
            "counters": [0, 0],
            "wall_jumps": [0, 0],
        }
        self._start_round()

    def _load_tile_assets(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for key in ("stone", "grass", "sand", "mars", "decor", "large_decor"):
            try:
                out[key] = self.am.get_image_frames(f"tiles/{key}")
            except Exception:
                pass
        return out

    def _load_policy(self, path: str) -> Optional[NumpyDuelPolicy]:
        candidates = [path, DEFAULT_MODEL_PATH, os.path.join("data", "models", "shadow_duel_v2.npz")]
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

    def _start_round(self) -> None:
        self.sim.reset(arena_id=self.arena_id, swap_spawns=False, hp=DUEL_MAX_HP)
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
        self.phase = "countdown"
        self.phase_timer = 75
        self._buf_jump = self._buf_dash = self._buf_slash = self._buf_star = self._buf_block = self._buf_roll = 0

    def _restart_match(self) -> None:
        self.scores = [0, 0]
        self.round_num = 1
        self.stats = {"parries": [0, 0], "clashes": 0, "stomps": [0, 0], "counters": [0, 0], "wall_jumps": [0, 0]}
        self._start_round()

    def handle_actions(self, actions: Sequence[str]) -> None:
        for act in actions:
            if act == "pause_toggle" or act == "menu_back":
                self.request_menu = True

    def handle(self, events: Sequence[pygame.event.Event]) -> None:
        for e in events:
            if e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    self.request_menu = True
                elif e.key == pygame.K_TAB:
                    self.show_brain_hud = not self.show_brain_hud
                elif e.key == pygame.K_r:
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
            elif e.type == pygame.MOUSEBUTTONDOWN and not self.showcase:
                if e.button == 1:  # as in the campaign: left button shoots (the katana here)
                    self._buf_slash = 6
                elif e.button == 3:  # and the right button dashes
                    self._buf_dash = 6

    def _press(self, key: int, down: bool) -> None:
        """A key of the human fighter: the campaign's own bindings (settings), so
        moving, jumping, dashing, rolling and shooting work as in every level;
        the duel's extras on top: Shift blocks / parries, C throws a shuriken."""
        bound = settings.key_bindings.get("GameState", {})

        def is_(action: str) -> bool:
            return key in bound.get(action, ())

        if is_("left"):
            self._keys_left = down
        elif is_("right"):
            self._keys_right = down
        elif not down:
            return
        elif key in BLOCK_KEYS:
            self._buf_block = 6
        elif is_("jump"):
            self._buf_jump = 6
        elif is_("dash"):
            self._buf_dash = 6
        elif is_("shoot") or key == pygame.K_j:
            self._buf_slash = 6
        elif key in STAR_KEYS:
            self._buf_star = 6
        elif is_("roll"):
            self._buf_roll = 6

    def _threat_dir(self, f0: FighterState) -> int:
        """Where a block faces: the nearest rival shuriken flying at the fighter, else the rival."""
        cx = f0.x + PW / 2
        best = None
        for proj in self.sim.projectiles:
            if proj.owner == f0.fighter_id or proj.vx == 0 or (proj.x < cx) != (proj.vx > 0):
                continue  # one of ours, or flying away
            d = abs(proj.x - cx)
            if best is None or d < best[0]:
                best = (d, proj.x)
        if best is not None:
            return 1 if best[1] > cx else -1
        rival = self.sim.fighters[1 - f0.fighter_id]
        return 1 if rival.x > f0.x else -1

    def _human_action(self) -> Tuple[int, bool]:
        """Map live keyboard/mouse buffers into DuelSim's exact discrete action space."""
        f0 = self.sim.fighters[0]
        move = (1 if self._keys_right else 0) - (1 if self._keys_left else 0)
        face_dir = move if move != 0 else (-1 if f0.flip else 1)

        if self._buf_dash > 0 and f0.dashing == 0:
            self._buf_dash = 0
            return (ACT_DASH_RIGHT if face_dir > 0 else ACT_DASH_LEFT), True
        if self._buf_block > 0 and f0.slash_cooldown == 0:
            # a block is the katana's parry swing, turned to the threat
            self._buf_block = self._buf_slash = 0
            return (ACT_SLASH_RIGHT if self._threat_dir(f0) > 0 else ACT_SLASH_LEFT), True
        if self._buf_slash > 0 and f0.slash_cooldown == 0:
            self._buf_slash = 0
            if self._buf_jump > 0:
                self._buf_jump = 0
                return ACT_JUMP_SLASH, True
            return (ACT_SLASH_RIGHT if face_dir > 0 else ACT_SLASH_LEFT), True
        if self._buf_star > 0 and f0.star_cooldown == 0:
            self._buf_star = 0
            return (ACT_STAR_RIGHT if face_dir > 0 else ACT_STAR_LEFT), True
        if self._buf_jump > 0 and (f0.jumps > 0 or f0.wall_slide):
            self._buf_jump = 0
            if move < 0:
                return ACT_LEFT_JUMP, True
            if move > 0:
                return ACT_RIGHT_JUMP, True
            return ACT_JUMP, True
        if self._buf_roll > 0 and not f0.rolling:
            self._buf_roll = 0
            return (ACT_ROLL_RIGHT if face_dir > 0 else ACT_ROLL_LEFT), True

        if move < 0:
            return ACT_LEFT, False
        if move > 0:
            return ACT_RIGHT, False
        return ACT_IDLE, False

    def _spawn_burst(
        self, x: float, y: float, color: Tuple[int, int, int], count: int = 16, speed: float = 3.2
    ) -> None:
        for _ in range(count):
            ang = self._rng.uniform(0, math.tau)
            spd = self._rng.uniform(0.8, speed)
            life = self._rng.randint(10, 22)
            self.sparks.append(_SparkFX(x, y, math.cos(ang) * spd, math.sin(ang) * spd, color, life, life))

    def _add_popup(self, text: str, x: float, y: float, color: Tuple[int, int, int], life: int = 42) -> None:
        self.popups.append(_PopupFX(text, x, y, -0.45, color, life, life))

    def _consume_fx(self) -> None:
        for ev, d in self.sim.fx_events:
            if ev == "hit":
                self.hitstop = max(self.hitstop, 5)
                self.screenshake = max(self.screenshake, 10)
                self.hit_flash[d["victim"]] = 8
                self._play("hit")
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
                self.hitstop = max(self.hitstop, 6)
                self.screenshake = max(self.screenshake, 8)
                self._play("checkpoint")
                self._spawn_burst(d["x"], d["y"], COIN_GOLD, count=24, speed=4.5)
                self.stage.add_impact_glow(d["x"], d["y"], (255, 224, 112), radius=56, life=14, strength=1.0)
                lbl = f"PARRY x{d['parry_count']}!" if d["parry_count"] > 1 else "PARRY!"
                self._add_popup(lbl, d["x"], d["y"] - 12, COIN_GOLD, 50)
            elif ev == "clash":
                self.hitstop = max(self.hitstop, 7)
                self.screenshake = max(self.screenshake, 12)
                self._play("wall_jump")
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
                self._play("dash", volume=0.55)
            elif ev == "throw":
                self._play("shoot", volume=0.7)
            elif ev == "star_wall":
                self._spawn_burst(d["x"], d["y"], (220, 230, 255), count=6, speed=1.5)
            elif ev == "ko":
                self.hitstop = max(self.hitstop, 12)
                self.screenshake = max(self.screenshake, 16)
                self._play("level_clear")
        self.sim.fx_events.clear()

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

        # Decrement human input buffers
        self._buf_jump = max(0, self._buf_jump - 1)
        self._buf_dash = max(0, self._buf_dash - 1)
        self._buf_slash = max(0, self._buf_slash - 1)
        self._buf_star = max(0, self._buf_star - 1)
        self._buf_block = max(0, self._buf_block - 1)
        self._buf_roll = max(0, self._buf_roll - 1)

        if self.hitstop > 0:
            self.hitstop -= 1
            return

        if self.phase == "countdown":
            self.phase_timer -= 1
            if self.phase_timer <= 0:
                self.phase = "playing"
            self._advance_animations()
            return

        if self.phase == "round_end":
            self.phase_timer -= 1
            if self.phase_timer <= 0:
                self.round_num += 1
                self._start_round()
            self._advance_animations()
            return

        if self.phase == "match_end":
            self._advance_animations()
            return

        # --- Active Playing Tick ---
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

        # Step simulation (tap inputs fire when either fighter tapped; apply per-fighter tap cleanly)
        # Note: DuelSim.step_tick applies tap inputs for both when is_tap=True; to preserve exact
        # per-fighter tap timing when human taps on arbitrary frames, mask non-tapping fighter's tap flags.
        eff0 = (
            act0
            if tap0
            else (
                ACT_LEFT
                if act0 in (ACT_LEFT, ACT_LEFT_JUMP, ACT_ROLL_LEFT)
                else (ACT_RIGHT if act0 in (ACT_RIGHT, ACT_RIGHT_JUMP, ACT_ROLL_RIGHT) else ACT_IDLE)
            )
        )
        eff1 = (
            act1
            if tap1
            else (
                ACT_LEFT
                if act1 in (ACT_LEFT, ACT_LEFT_JUMP, ACT_ROLL_LEFT)
                else (ACT_RIGHT if act1 in (ACT_RIGHT, ACT_RIGHT_JUMP, ACT_ROLL_RIGHT) else ACT_IDLE)
            )
        )

        summary = self.sim.step_tick(eff0, eff1, is_tap=True)
        self.stats["parries"][0] += summary.parries[0]
        self.stats["parries"][1] += summary.parries[1]
        self.stats["clashes"] += summary.clashes
        self.stats["stomps"][0] += summary.stomps[0]
        self.stats["stomps"][1] += summary.stomps[1]
        self.stats["counters"][0] += summary.counters[0]
        self.stats["counters"][1] += summary.counters[1]
        self.stats["wall_jumps"][0] += summary.wall_jumps[0]
        self.stats["wall_jumps"][1] += summary.wall_jumps[1]
        self._consume_fx()
        self._advance_animations()

        if self.sim.done:
            if self.sim.winner == 0:
                self.scores[0] += 1
            elif self.sim.winner == 1:
                self.scores[1] += 1
            if self.scores[0] >= self.wins_needed or self.scores[1] >= self.wins_needed:
                self.phase = "match_end"
            else:
                self.phase = "round_end"
                self.phase_timer = 110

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
            g_draw = pygame.transform.flip(ghost, fl, False)
            surf.blit(g_draw, (round(tx - ox - 3), round(ty - oy - 3)))

        img = self.cur_anim[idx].img()
        flipped = pygame.transform.flip(img, f.flip, False)
        draw_x = round(f.x - ox - 3 - (img.get_width() - 14) // 2)
        draw_y = round(f.y - oy - 3 - (img.get_height() - 18))

        # Crisp 1px silhouette outline for clear figure-ground readability against any backdrop
        okey = (id(img), bool(f.flip))
        outline = self._outline_cache.get(okey)
        if outline is None:
            m = pygame.mask.from_surface(flipped)
            outline = m.to_surface(setcolor=(8, 10, 18, 220), unsetcolor=(0, 0, 0, 0))
            if len(self._outline_cache) > 256:
                self._outline_cache.clear()
            self._outline_cache[okey] = outline
        for odx, ody in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            surf.blit(outline, (draw_x + odx, draw_y + ody))

        if self.hit_flash[idx] > 0:
            mask = pygame.mask.from_surface(flipped)
            white = mask.to_surface(setcolor=(255, 255, 255, 255), unsetcolor=(0, 0, 0, 0))
            surf.blit(white, (draw_x, draw_y))
        else:
            surf.blit(flipped, (draw_x, draw_y))

        # Katana slash arc VFX (layered pixel-art slash sprite + luminous crescent)
        if f.slash_vfx > 0:
            sx, sy, sw, sh = f.slash_box()
            alpha = max(0, min(255, int(220 * (f.slash_vfx / 7.0))))
            arc_surf = pygame.Surface((int(sw), int(sh)), pygame.SRCALPHA)
            col = (140, 232, 255, alpha) if idx == 0 else (*self.profile.accent_rgb, alpha)
            arc_rect = pygame.Rect(0, 1, int(sw), int(sh) - 2)
            if f.flip:
                pygame.draw.arc(arc_surf, col, arc_rect, math.pi * 0.55, math.pi * 1.45, 3)
                pygame.draw.arc(
                    arc_surf, (255, 255, 255, alpha), arc_rect.inflate(-3, -3), math.pi * 0.6, math.pi * 1.4, 2
                )
            else:
                pygame.draw.arc(arc_surf, col, arc_rect, -math.pi * 0.45, math.pi * 0.45, 3)
                pygame.draw.arc(
                    arc_surf, (255, 255, 255, alpha), arc_rect.inflate(-3, -3), -math.pi * 0.4, math.pi * 0.4, 2
                )
            surf.blit(arc_surf, (round(sx - ox), round(sy - oy)))
            if self._slash_imgs:
                s_idx = min(len(self._slash_imgs) - 1, max(0, (7 - f.slash_vfx) * len(self._slash_imgs) // 7))
                s_img = pygame.transform.flip(self._slash_imgs[s_idx], f.flip, False)
                surf.blit(s_img, s_img.get_rect(center=(round(sx + sw * 0.5 - ox), round(sy + sh * 0.5 - oy))))

        # Crisp tiny indicator triangle above player 0 ("YOU")
        tri_x = round(f.cx - ox)
        tri_y = round(f.y - oy - 7)
        tri_col = READY_CYAN if idx == 0 else self.profile.accent_rgb
        pygame.draw.polygon(surf, tri_col, [(tri_x - 3, tri_y - 3), (tri_x + 3, tri_y - 3), (tri_x, tri_y)])

    def render(self, surface: pygame.Surface) -> None:
        w, h = surface.get_size()

        # 1. Bespoke pixel-art stage backdrop, architecture, animated props & background atmosphere
        ws = self._world_surf
        ox = (ARENA_W_PX - VIEW_W) // 2
        oy = (ARENA_H_PX - VIEW_H) // 2
        self.stage.render_background(ws)

        # 2. Color-graded arena tilemap
        ws.blit(self._tile_layer, (0, 0))

        # 3. Projectiles (spinning ninja stars; parried stars glow bright gold!)
        for proj in self.sim.projectiles:
            px, py = round(proj.x - ox), round(proj.y - oy)
            if proj.parried:
                pygame.draw.circle(ws, COIN_GOLD, (px, py), 5)
                pygame.draw.circle(ws, (255, 255, 255), (px, py), 2)
            elif self.star_img is not None:
                rot = pygame.transform.rotate(self.star_img, (self.fx_tick * 24) % 360)
                ws.blit(rot, rot.get_rect(center=(px, py)))
            else:
                col = READY_CYAN if proj.owner == 0 else self.profile.accent_rgb
                pygame.draw.circle(ws, col, (px, py), 3)

        # 4. Fighters & Sparks
        self._draw_fighter(ws, 0, ox, oy)
        self._draw_fighter(ws, 1, ox, oy)

        for sp in self.sparks:
            sx, sy = round(sp.x - ox), round(sp.y - oy)
            rad = max(1, int(2.5 * sp.life / sp.max_life))
            pygame.draw.circle(ws, sp.color, (sx, sy), rad)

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

        # 7. Upscale crisp pixel art to window with screenshake
        surface.fill((8, 10, 18))
        scaled = pygame.transform.scale(ws, (w, h))
        shake_x = self._rng.randint(-self.screenshake, self.screenshake) // 2 if self.screenshake else 0
        shake_y = self._rng.randint(-self.screenshake, self.screenshake) // 2 if self.screenshake else 0
        surface.blit(scaled, (shake_x, shake_y))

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
            self._render_center_banner(surface, win_lbl, SUCCESS_GREEN if self.sim.winner == 0 else WARN_RED)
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
            pygame.draw.circle(surface, COIN_GOLD if filled else (52, 62, 84), (px + 5, py + 5), 5)

        # HP Hearts bar (5 segments)
        seg_w = (rect.w - 28 - (DUEL_MAX_HP - 1) * 5) // DUEL_MAX_HP
        for i in range(DUEL_MAX_HP):
            idx = (DUEL_MAX_HP - 1 - i) if right_align else i
            sx = rect.x + 14 + i * (seg_w + 5)
            sy = rect.y + 32
            alive = idx < fighter.hp
            col = accent if alive else (28, 36, 54)
            pygame.draw.rect(surface, col, (sx, sy, seg_w, 12), border_radius=2)
            pygame.draw.rect(
                surface, (220, 235, 250) if alive else (54, 66, 92), (sx, sy, seg_w, 12), width=1, border_radius=2
            )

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
        w, h = surface.get_size()
        f0, f1 = self.sim.fighters
        bar_w = min(310, (w - 170) // 2)
        self._render_fighter_bar(
            surface, pygame.Rect(18, 14, bar_w, 74), self.p0_label, f0, self.scores[0], READY_CYAN, right_align=False
        )
        self._render_fighter_bar(
            surface,
            pygame.Rect(w - 18 - bar_w, 14, bar_w, 74),
            self.p1_label,
            f1,
            self.scores[1],
            self.profile.accent_rgb,
            right_align=True,
        )

        # Center round / timer badge
        mid = pygame.Rect(w // 2 - 58, 14, 116, 56)
        draw_card(surface, mid, bg=PANEL_BG_DEEP, rim=ACCENT_RIM, shadow_offset=4)
        rlbl = _render_text(f"ROUND {self.round_num}", 11, TEXT_MUTED)
        secs_left = max(0, (self.sim.max_ticks - self.sim.tick) // 60)
        tlbl = _render_text(f"{secs_left:02d}s", 22, TEXT_PRIMARY)
        surface.blit(rlbl, rlbl.get_rect(centerx=mid.centerx, y=mid.y + 8))
        surface.blit(tlbl, tlbl.get_rect(centerx=mid.centerx, y=mid.y + 24))

        # Compact bottom control bar
        hint = (
            "SHOWCASE MODE · TAB AI Brain · R Restart · ESC Menu"
            if self.showcase
            else "A/D Move · W Jump · SPACE/RMB Dash · S Roll · X/LMB Katana · SHIFT Block · C Shuriken · TAB AI Brain"
        )
        ht = _render_text(hint, 11, TEXT_MUTED)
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
        scrim = pygame.Surface((w, h), pygame.SRCALPHA)
        scrim.fill((6, 10, 20, 150))
        surface.blit(scrim, (0, 0))

        card = pygame.Rect(w // 2 - 230, h // 2 - 145, 460, 290)
        p0_won = self.scores[0] > self.scores[1]
        col = SUCCESS_GREEN if p0_won else WARN_RED
        draw_card(surface, card, bg=PANEL_BG_DEEP, rim=(*col, 220))

        headline = (
            f"{self.p0_label} WINS!"
            if self.showcase and p0_won
            else (f"{self.p1_label} WINS!" if self.showcase else ("VICTORY!" if p0_won else "DEFEATED"))
        )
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
        foot = _render_text("ENTER Rematch | R Setup | ESC Menu", 12, READY_CYAN)
        surface.blit(foot, foot.get_rect(centerx=card.centerx, y=card.bottom - 34))
