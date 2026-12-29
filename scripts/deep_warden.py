"""The Red Shadow: Chapter 7's RL guardian before the deepest gate.

One of the Red Clan who stands before the deepest gate of his own will — no
seal, no blood, nobody dies (`docs/story.md`). Driven live by the repository's
pure-NumPy Shadow Duel PPO checkpoints (`scripts/duel/policy.py` +
`data/models/shadow_duel_*.npz`), with zero PyTorch dependency so it runs
identically on desktop, in the browser/WASM build, and deterministically in
`Game.step()`.

Three escalating phases (`DEEP_PHASES`, 6 hits total / 2 per phase):
  1. Apprentice checkpoint (`shadow_duel_apprentice.npz`), wider temperature
     & reaction delay — playful, expressive, very readable.
  2. Shadow Rival checkpoint (`shadow_duel_v3.npz`), sharper spacing & baits.
  3. Sharp v3 (`shadow_duel_v3.npz`), low temperature, swift reads & crimson
     aura; a heart drops into the sanctum as Phase 3 opens.

Every offensive action (`slash`, `air_slash`, `star`, `dash`) has a short
readable anticipation telegraph so the fight honors `docs/vibe.md` Trait #2
("Still, Then Sudden") and Trait #3 ("Nothing but Itself"). On the final
blow, the picture freezes into one sharp silhouette moment before the luminous
gate orb (`render_finish`), the gate opens to warm road light, and the Red
Shadow steps/falls back through it into the world beyond.
"""

from __future__ import annotations

import math
import os
import random as _rand
from collections import deque
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
import pygame

from scripts import dust, gpu_renderer, story
from scripts.boss import (
    BOUNCES,
    COINS,
    CUT_BOW,
    CUT_RIM,
    FINISH,
    HITS,
    HITS_PER_PHASE,
    SLOW,
    Gate,
    Slash,
    draw_cut,
)
from scripts.combat_fx import silhouette, white_silhouette
from scripts.constants import (
    DASH_DURATION_FRAMES,
    DASH_MIN_ACTIVE_ABS,
    DASH_SPEED,
    GRAVITY_ACCEL,
    HORIZONTAL_FRICTION,
    JUMP_VELOCITY,
    MAX_FALL_SPEED,
    STOMP_BOUNCE_VELOCITY,
    STOMP_MARGIN,
    SWORD_HITBOX_HEIGHT,
    SWORD_REACH,
)
from scripts.deep_sanctum import CRIMSON, CYAN, DARK, LANTERNS, PEARL, DeepSanctum
from scripts.duel.actions import (
    ACTIONS,
    ACT_DASH_LEFT,
    ACT_DASH_RIGHT,
    ACT_IDLE,
    ACT_JUMP,
    ACT_JUMP_SLASH,
    ACT_LEFT_JUMP,
    ACT_RIGHT_JUMP,
    ACT_ROLL_LEFT,
    ACT_ROLL_RIGHT,
    ACT_SLASH_LEFT,
    ACT_SLASH_RIGHT,
    ACT_STAR_LEFT,
    ACT_STAR_RIGHT,
)
from scripts.duel.arena import ARENA_H_TILES, ARENA_W_TILES, ArenaDef
from scripts.duel.obs import (
    HIST_LEN,
    canonical_dir,
    canonical_to_world_action,
    extract_duel_obs,
    legal_action_mask,
)
from scripts.duel.policy import DEFAULT_MODEL_DIR, NumpyDuelPolicy, describe_tactical_intent
from scripts.duel.sim import (
    DUEL_INVULN_FRAMES,
    DUEL_MAX_HP,
    DUEL_SLASH_ACTIVE_FRAMES,
    DUEL_SLASH_COOLDOWN,
    DUEL_STAR_COOLDOWN,
    DUEL_STAR_SPEED_X,
    DUEL_STAR_SPEED_Y,
    PH,
    PW,
    DuelProjectile,
    DuelSim,
)
from scripts.entities import afterimage, flip_x
from scripts.spark import Spark
from scripts.world_feedback import GOLD, WHITE, emit_popup

# Body hitbox (game px; sprite is 48x40 in tools/gen_deep_boss_art.py)
W, H = 12, 22
RUN_SPEED = 1.65

DEEP_LOOKS = ("deep_warden", "deep_warden_rage")
DEEP_POSES = (
    "guard", "idle", "run", "jump", "fall", "dash", "roll",
    "windup", "slash", "air_slash", "throw", "hurt", "phase",
    "defeat", "fall_back", "bow",
)  # fmt: skip
DEEP_HALL_ASSETS = ("deep_hall/back", "deep_hall/front", "deep_gate", "deep_lantern")
DEEP_SOUNDS = (
    "boss_roar", "boss_hurt", "boss_defeat", "gate", "taiko", "bell",
    "blade", "sword", "throw", "dash", "jump", "land", "stomp", "smoke",
)  # fmt: skip

# Intro & defeat timing (frames at 60 Hz)
INTRO, INTRO_AGAIN = 186, 42
LAMP_FROM, LAMP, TALK_AT, WAKE = 26, 14, 96, 108
HURT_FRAMES = 28
PHASE_FRAMES = 46
HOP_FRAMES = 32
HOP_HEIGHT = 42
DEFEAT_KNEEL = 64
DEFEAT_FALL = 112
THANKS = 136  # waits until the coins lie still before speaking & opening the gates

# States where hits do not count (plus `blinking` while hopping back from a hit)
UNHURT = {"wait", "intro", "hurt", "phase", "defeat", "fall_back", "gone"}

# Pure flat-floor sanctum mapped 1:1 into DuelSim's 24x15 coordinate space:
# sanctum air is 20x10 tiles (x: 2..21, y: 4..13), floor at y=14 -> px 224.
_SANCTUM_SOLIDS = frozenset(
    [(x, y) for x in range(ARENA_W_TILES) for y in range(ARENA_H_TILES) if x < 2 or x > 21 or y < 4 or y >= 14]
)
SANCTUM_ARENA = ArenaDef(
    id=99,
    name="The Deepest Gate",
    subtitle="Ancient sanctum on the trench floor",
    background="background-deep.png",
    tile_type="stone",
    solids=_SANCTUM_SOLIDS,
    spawns=((64.0, 209.0), (304.0, 209.0)),
    platforms=tuple((x, 14) for x in range(2, 22)),
)
_SIM_OX = 32.0  # sanctum left -> DuelSim x=32 (column 2)
_SIM_FLOOR = 224.0  # sanctum floor -> DuelSim y=224 (row 14)

_POLICY_CACHE: Dict[str, NumpyDuelPolicy] = {}


def _load_policy(rel_path: str) -> NumpyDuelPolicy:
    pol = _POLICY_CACHE.get(rel_path)
    if pol is None:
        pol = NumpyDuelPolicy.load(rel_path)
        _POLICY_CACHE[rel_path] = pol
    return pol


@dataclass(frozen=True)
class DeepPhase:
    model_file: str
    temperature: float
    top_p: float
    reaction_delay: int
    action_repeat: int
    slash_windup: int
    star_windup: int
    dash_windup: int
    speed_scale: float
    lantern_glow: int


DEEP_PHASES: Tuple[DeepPhase, ...] = (
    DeepPhase(
        model_file=os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_apprentice.npz"),
        temperature=0.95,
        top_p=0.92,
        reaction_delay=3,
        action_repeat=6,
        slash_windup=10,
        star_windup=10,
        dash_windup=6,
        speed_scale=0.90,
        lantern_glow=PEARL,
    ),
    DeepPhase(
        model_file=os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v3.npz"),
        temperature=0.68,
        top_p=0.90,
        reaction_delay=2,
        action_repeat=5,
        slash_windup=8,
        star_windup=8,
        dash_windup=5,
        speed_scale=0.96,
        lantern_glow=CYAN,
    ),
    DeepPhase(
        model_file=os.path.join(DEFAULT_MODEL_DIR, "shadow_duel_v3.npz"),
        temperature=0.22,
        top_p=0.72,
        reaction_delay=1,
        action_repeat=4,
        slash_windup=7,
        star_windup=7,
        dash_windup=4,
        speed_scale=1.0,
        lantern_glow=CRIMSON,
    ),
)
LAST_PHASE = len(DEEP_PHASES)


class _SanctumSim(DuelSim):
    """Minimal DuelSim wrapper whose arena solids match the real 20x10 sanctum."""

    def __init__(self) -> None:
        super().__init__(arena_id=0, record_fx=False, max_ticks=3600)
        self._set_arena(SANCTUM_ARENA)


class DeepWarden:
    """Pure-NumPy RL boss guarding the deepest gate of Chapter 7."""

    title_signs = ("red", "shadow")
    talk_before = "deep_warden_before"
    talk_after = "deep_warden_after"
    face_active = "deep_warden"
    face_after = "deep_warden_free"

    def __init__(self, game, spec: dict, *, seed: int = 707) -> None:
        self.game = game
        self.kind = spec["kind"]
        x0, y0, x1, y1 = spec["arena"]
        self.arena = pygame.Rect(x0 * 16, y0 * 16, (x1 - x0 + 1) * 16, (y1 - y0 + 1) * 16)
        self.beaten = getattr(game, "boss_beaten", False)
        way_in, way_out = spec["gates"]
        self.way_in = Gate(game.tilemap, way_in, False)
        self.way_out = Gate(game.tilemap, way_out, not self.beaten)
        self.hall = DeepSanctum(game, spec["arena"])
        self.floor = self.arena.bottom

        # Kinematic state (matches DuelSim physics feel inside the sanctum)
        self.x = float(self.arena.right - 64)
        self.y = float(self.floor)
        self.vx = 0.0
        self.vy = 0.0
        self.flip = True
        self.hp = HITS
        self.state = "gone" if self.beaten else "wait"
        self.t = 0
        self.tick = 0
        self.title = 0
        self.flash = 0
        self.slow = 0
        self.shaken = False
        self.jump_arc = (self.x, self.x, 1, 0.0)
        self.air_time = 0
        self.jumps = 1
        self.dashing = 0
        self.rolling = 0
        self.roll_dir = -1
        self.dash_hit_done = False
        self.slash_hit_done = False
        self.slash_cooldown = 0
        self.slash_active = 0
        self.slash_vfx = 0
        self.star_cooldown = 0
        self.windup_frames = 0
        self.pending_kind = ""  # "slash" | "air_slash" | "star" | "dash"
        self.pending_dir = -1
        self.slashes: List[Slash] = []
        self.coins: List[list] = []
        self.trails: List[Tuple[int, float, float, pygame.Surface, bool]] = []
        self.finish_side = 1
        self._feet: dict = {}
        self._head = self.rect().top

        # Pure-NumPy RL runtime (deterministic seed, zero PyTorch)
        self._seed = seed
        self.rng = np.random.default_rng(seed)
        self._sim = _SanctumSim()
        self._policies: List[NumpyDuelPolicy] = [_load_policy(p.model_file) for p in DEEP_PHASES]
        self._hist: deque[int] = deque(maxlen=HIST_LEN)
        self._obs_queue: deque[Tuple[np.ndarray, int]] = deque(maxlen=4)
        self._tick_in_decision = 0
        self.current_action = ACT_IDLE
        self.last_intent = "READY"
        self.last_confidence = 0.0
        self.last_value = 0.0
        if getattr(game, "player", None) is not None:
            self._sync_obs_queue(fill=True)

        if self.beaten:
            self.t = THANKS + 1
            self.hall.light_all(PEARL)
            self.hall.set_portal("open")
            self.hall.portal_open = 1.0

    # --- shared boss protocol ------------------------------------------------
    @property
    def phase(self) -> int:
        return LAST_PHASE - (max(1, self.hp) - 1) // HITS_PER_PHASE

    @property
    def fighting(self) -> bool:
        return self.state not in ("wait", "defeat", "fall_back", "gone")

    @property
    def blinking(self) -> bool:
        return self.state == "hop" and self.shaken

    @property
    def awake(self) -> bool:
        met = getattr(self.game, "boss_met", False)
        return self.fighting and (self.state != "intro" or met or self.t >= WAKE)

    @property
    def finishing(self) -> bool:
        return self.state == "defeat" and self.t <= 0 and self.game.hitstop > 0

    @property
    def camera(self) -> Optional[tuple]:
        thanks = self.state == "gone" and self.t <= THANKS
        return self.arena.center if self.fighting or self.state in ("defeat", "fall_back") or thanks else None

    def rect(self) -> pygame.Rect:
        return pygame.Rect(round(self.x) - W // 2, round(self.y) - H, W, H)

    def slash_box(self) -> pygame.Rect:
        r = self.rect()
        reach = SWORD_REACH + 2
        sx = r.left - reach if self.flip else r.right
        sy = r.centery - SWORD_HITBOX_HEIGHT // 2 - 2
        return pygame.Rect(sx, sy, reach, SWORD_HITBOX_HEIGHT + 4)

    def bar_filled(self) -> float:
        if self.state != "intro":
            return 1.0
        start, end = (0, INTRO_AGAIN) if getattr(self.game, "boss_met", False) else (WAKE, INTRO)
        return min(1.0, max(0.0, (self.t - start) / ((end - start) * 0.8)))

    # --- RL Observation / Action Bridge --------------------------------------
    def _to_sim_x(self, world_x: float) -> float:
        return max(32.0, min(352.0 - PW, _SIM_OX + (world_x - self.arena.left) - PW * 0.5))

    def _to_sim_y(self, world_foot_y: float) -> float:
        return max(64.0, min(_SIM_FLOOR - PH, _SIM_FLOOR - (self.floor - world_foot_y) - PH))

    def _sync_sim(self) -> None:
        """Mirror the live campaign fight into DuelSim coordinates for obs extraction."""
        player = self.game.player
        pr = player.rect()
        f0, f1 = self._sim.fighters
        self._sim.tick = self.tick

        # Fighter 0 = player
        f0.x = self._to_sim_x(pr.centerx)
        f0.y = self._to_sim_y(pr.bottom)
        f0.vx = float(player.velocity[0])
        f0.vy = float(player.velocity[1])
        f0.flip = bool(player.flip)
        f0.col_down = bool(player.collisions.get("down", False))
        f0.wall_slide = bool(player.wall_slide)
        f0.dashing = int(player.dashing)
        f0.slash_active = 1 if getattr(player, "slash_timer", 0) > 0 else 0
        f0.slash_cooldown = min(DUEL_SLASH_COOLDOWN, max(0, int(getattr(player, "shoot_cooldown", 0))))
        f0.star_cooldown = 0
        f0.invulnerable = min(DUEL_INVULN_FRAMES, max(0, int(getattr(player, "invulnerable", 0))))
        f0.hp = max(1, min(DUEL_MAX_HP, int(getattr(player, "lives", 3))))
        f0.rolling = bool(getattr(player, "rolling", False))

        # Fighter 1 = Red Shadow
        f1.x = self._to_sim_x(self.x)
        f1.y = self._to_sim_y(self.y)
        f1.vx = float(self.vx)
        f1.vy = float(self.vy)
        f1.flip = bool(self.flip)
        f1.col_down = self.y >= self.floor - 0.5
        f1.wall_slide = False
        f1.jumps = self.jumps
        f1.dashing = int(self.dashing)
        f1.slash_active = self.slash_active
        f1.slash_cooldown = min(DUEL_SLASH_COOLDOWN, self.slash_cooldown)
        f1.star_cooldown = min(DUEL_STAR_COOLDOWN, self.star_cooldown)
        f1.invulnerable = 0
        f1.hp = max(1, min(DUEL_MAX_HP, round(self.hp / HITS * DUEL_MAX_HP)))
        f1.rolling = self.rolling > 0

        # Active projectiles inside the sanctum
        projs: List[DuelProjectile] = []
        pm = getattr(self.game, "projectiles", None)
        if pm is not None:
            for p in getattr(pm, "projectiles", ()):
                pos = p.get("pos") if isinstance(p, dict) else getattr(p, "pos", None)
                if pos is None or not self.arena.collidepoint(pos[0], pos[1]):
                    continue
                owner = p.get("owner", "enemy") if isinstance(p, dict) else getattr(p, "owner", "enemy")
                vx = p.get("vel", 0.0) if isinstance(p, dict) else getattr(p, "vx", 0.0)
                vy = p.get("vy", 0.0) if isinstance(p, dict) else getattr(p, "vy", 0.0)
                projs.append(
                    DuelProjectile(
                        owner=0 if owner == "player" else 1,
                        x=self._to_sim_x(pos[0]),
                        y=self._to_sim_y(pos[1]),
                        vx=float(vx),
                        vy=float(vy),
                    )
                )
        self._sim.projectiles = projs

    def _sync_obs_queue(self, fill: bool = False) -> None:
        self._sync_sim()
        spec = DEEP_PHASES[self.phase - 1]
        pol = self._policies[self.phase - 1]
        canonical = pol.meta.get("canonical", "1") == "1"
        fdir = canonical_dir(self._sim, 1) if canonical else 1
        obs = extract_duel_obs(self._sim, 1, self._hist, canonical=canonical).copy()
        if fill:
            self._obs_queue = deque([(obs, fdir)] * (spec.reaction_delay + 1), maxlen=spec.reaction_delay + 1)
        else:
            if self._obs_queue.maxlen != spec.reaction_delay + 1:
                items = list(self._obs_queue)
                self._obs_queue = deque(items, maxlen=spec.reaction_delay + 1)
            self._obs_queue.append((obs, fdir))

    def _query_policy(self) -> Tuple[int, bool]:
        spec = DEEP_PHASES[self.phase - 1]
        pol = self._policies[self.phase - 1]
        is_tap = self._tick_in_decision == 0
        if is_tap:
            if not self._obs_queue:
                self._sync_obs_queue(fill=True)
            self._sync_sim()
            obs, fdir = self._obs_queue[0]
            use_mask = legal_action_mask(self._sim, 1) if pol.meta.get("masked", "0") == "1" else None
            canonical = pol.meta.get("canonical", "1") == "1"
            raw_act, probs, value = pol.sample(
                obs,
                self.rng,
                temperature=spec.temperature,
                top_p=spec.top_p,
                mask=use_mask,
            )
            world_act = canonical_to_world_action(raw_act, fdir) if canonical else raw_act
            self.current_action = world_act
            self.last_confidence = float(probs[raw_act])
            self.last_value = value
            self.last_intent = describe_tactical_intent(self._sim, 1, world_act)
            self._hist.append(world_act)
        self._tick_in_decision = (self._tick_in_decision + 1) % spec.action_repeat
        if self._tick_in_decision == 0:
            self._sync_obs_queue(fill=False)
        return self.current_action, is_tap

    # --- main update tick (deterministic inside Game.step) -------------------
    def update(self, players) -> None:
        self.tick += 1
        self.flash = max(0, self.flash - 1)
        if self.slash_cooldown > 0:
            self.slash_cooldown -= 1
        if self.slash_active > 0:
            self.slash_active -= 1
        if self.slash_vfx > 0:
            self.slash_vfx -= 1
        if self.star_cooldown > 0:
            self.star_cooldown -= 1

        if self.way_in.update():
            self._shake(8)
        self.way_out.update()
        self._drop_coins()
        self.hall.update()
        self._effects()

        if self.state == "gone":
            self.t += 1
            if self.t == THANKS:
                story.say(self.game, self.talk_after)
            elif self.t == THANKS + 1:
                self.way_in.set(False)
                self.way_out.set(False)
                self._sound("gate")
            return

        player = self.game.player
        if not self.game.dead:
            getattr(self, "_" + self.state)(player, DEEP_PHASES[self.phase - 1])
            self.t += 1

        if not self.game.dead and self.state != "wait":
            for p in players:
                self._touch(p)
            self._check_player_projectiles()

        self._feet = {id(p): p.rect().bottom for p in players}
        self._head = self.rect().top

    def _effects(self) -> None:
        if self.slow:
            self.slow -= 1
            if self.slow % 2 and not self.game.dead:
                self.game.hitstop = max(1, self.game.hitstop)
        if self.title:
            self.title += 1
        for slash in self.slashes:
            slash.age += 1
        self.slashes = [s for s in self.slashes if s.age < Slash.LIFE]
        self.trails = [e for e in self.trails if self.tick - e[0] < 10][-5:]

    def _enter(self, state: str) -> None:
        self.state, self.t = state, -1

    def _bounds(self, x: float) -> float:
        return min(max(x, self.arena.left + W / 2 + 2), self.arena.right - W / 2 - 2)

    def _face(self, player) -> None:
        self.flip = player.rect().centerx < self.x

    # --- states --------------------------------------------------------------
    def _wait(self, player, phase: DeepPhase) -> None:
        r = player.rect()
        if r.left >= self.way_in.rect.right + 4 and self.arena.colliderect(r):
            self.way_in.set(True)
            self._sound("gate")
            if getattr(self.game, "boss_met", False):
                self.hall.light_all(PEARL)
            self._enter("intro")

    def _intro(self, player, phase: DeepPhase) -> None:
        seen = getattr(self.game, "boss_met", False)
        if self.t == (0 if seen else WAKE):
            self._sound("taiko")
            self._shake(16)
            self.hall.shake()
            self.title = 0 if seen else 1
        if not seen:
            lamp, rest = divmod(self.t - LAMP_FROM, LAMP)
            if rest == 0 and 0 <= lamp < len(LANTERNS):
                self.hall.light((0, 3, 1, 2)[lamp], PEARL)
                self._sound("taiko", 0.85)
            if self.t == TALK_AT:
                story.say(self.game, self.talk_before)
        if self.t >= (INTRO_AGAIN if seen else INTRO):
            self.game.boss_met = True
            self._sync_obs_queue(fill=True)
            self._enter("fight")

    def _fight(self, player, phase: DeepPhase) -> None:
        act_idx, is_tap = self._query_policy()
        act = ACTIONS[act_idx]

        # Handle discrete offensive triggers with brief fair anticipation telegraphs
        if is_tap and self.dashing == 0 and self.rolling == 0 and self.slash_active == 0:
            if (act.slash or act_idx == ACT_JUMP_SLASH) and self.slash_cooldown == 0:
                if act_idx == ACT_JUMP_SLASH and self.y >= self.floor - 0.5 and self.jumps > 0:
                    self.vy = JUMP_VELOCITY * 0.88
                    self.jumps -= 1
                    self._sound("jump", 0.7)
                self.pending_kind = "air_slash" if self.y < self.floor - 2 else "slash"
                self.pending_dir = (
                    -1
                    if act_idx == ACT_SLASH_LEFT
                    else (1 if act_idx == ACT_SLASH_RIGHT else (-1 if player.rect().centerx < self.x else 1))
                )
                self.flip = self.pending_dir < 0
                self.windup_frames = phase.slash_windup
                self._enter("windup")
                return
            if act.star and self.star_cooldown == 0:
                self.pending_kind = "star"
                self.pending_dir = (
                    -1 if act_idx == ACT_STAR_LEFT else (1 if act_idx == ACT_STAR_RIGHT else (-1 if self.flip else 1))
                )
                self.flip = self.pending_dir < 0
                self.windup_frames = phase.star_windup
                self._enter("windup")
                return
            if act.dash and self.dashing == 0:
                self.pending_kind = "dash"
                self.pending_dir = (
                    -1 if act_idx == ACT_DASH_LEFT else (1 if act_idx == ACT_DASH_RIGHT else (-1 if self.flip else 1))
                )
                self.flip = self.pending_dir < 0
                self.windup_frames = phase.dash_windup
                self._enter("windup")
                return
            if act.roll and self.y >= self.floor - 0.5:
                self.roll_dir = (
                    -1 if act_idx == ACT_ROLL_LEFT else (1 if act_idx == ACT_ROLL_RIGHT else (-1 if self.flip else 1))
                )
                self.flip = self.roll_dir < 0
                self.rolling = 18
            if (
                act.jump
                and (self.y >= self.floor - 0.5 or self.jumps > 0)
                and act_idx in (ACT_JUMP, ACT_LEFT_JUMP, ACT_RIGHT_JUMP)
            ):
                if self.y >= self.floor - 0.5:
                    self.vy = JUMP_VELOCITY
                    self.jumps = 0
                    self._sound("jump", 0.7)
                    dust.landing(self.game, (self.x, self.floor), 0.35)

        # Horizontal movement + physics
        move_x = 0.0
        if self.rolling > 0:
            self.rolling -= 1
            move_x = self.roll_dir * RUN_SPEED * 1.45 * phase.speed_scale
        elif abs(self.dashing) > DASH_MIN_ACTIVE_ABS:
            move_x = (DASH_SPEED * 0.78 * phase.speed_scale) * (1 if self.dashing > 0 else -1)
        elif act.move != 0:
            move_x = act.move * RUN_SPEED * phase.speed_scale
            self.flip = act.move < 0

        if self.dashing > 0:
            self.dashing = max(0, self.dashing - 1)
        elif self.dashing < 0:
            self.dashing = min(0, self.dashing + 1)

        self._step_physics(move_x)
        if abs(self.dashing) > DASH_MIN_ACTIVE_ABS and self.tick % 2 == 0:
            img, _ = self._sprite()
            self.trails.append((self.tick, self.x, self.y, img, self.flip))

    def _windup(self, player, phase: DeepPhase) -> None:
        """Short readable coil before a slash, star throw, or dash."""
        self._step_physics(0.0)
        if self.t == 0 and self.pending_kind == "slash":
            self._sparks(4, (self.x + self.pending_dir * 8, self.y - 16))
        if self.t < self.windup_frames:
            return
        kind = self.pending_kind
        self.flip = self.pending_dir < 0
        if kind in ("slash", "air_slash"):
            self.slash_cooldown = DUEL_SLASH_COOLDOWN + (6 if self.phase == 1 else 2)
            self.slash_active = DUEL_SLASH_ACTIVE_FRAMES + 2
            self.slash_vfx = 9
            self.slash_hit_done = False
            self._sound("sword")
            self.vx = self.pending_dir * 1.4 * phase.speed_scale
            self._enter("fight")
        elif kind == "star":
            self.star_cooldown = DUEL_STAR_COOLDOWN + (16 if self.phase == 1 else 6)
            self._sound("throw")
            sx = self.x + self.pending_dir * 10
            sy = self.y - 14
            self.game.projectiles.spawn(
                sx,
                sy,
                self.pending_dir * DUEL_STAR_SPEED_X * phase.speed_scale,
                "enemy",
                vy=DUEL_STAR_SPEED_Y,
                gravity=0.06,
                kind="star",
            )
            self._enter("fight")
        elif kind == "dash":
            self.dashing = self.pending_dir * DASH_DURATION_FRAMES
            self.dash_hit_done = False
            self._sound("dash")
            dust.dash_kick(self.game, (self.x, self.floor), -self.pending_dir)
            self._enter("fight")
        else:
            self._enter("fight")

    def _step_physics(self, move_x: float) -> None:
        prev_y = self.y
        self.x = self._bounds(self.x + move_x + self.vx)
        self.vy = min(MAX_FALL_SPEED, self.vy + GRAVITY_ACCEL)
        self.y += self.vy
        if self.y >= self.floor:
            if prev_y < self.floor - 1 and self.vy >= 1.2:
                self._sound("land", 0.55)
                dust.landing(self.game, (self.x, self.floor), 0.35)
            self.y = float(self.floor)
            self.vy = 0.0
            self.air_time = 0
            self.jumps = 1
        else:
            self.air_time += 1
        top = self.arena.top + H + 8
        if self.y < top:
            self.y = float(top)
            self.vy = max(0.0, self.vy)
        if self.vx > 0:
            self.vx = max(0.0, self.vx - HORIZONTAL_FRICTION)
        elif self.vx < 0:
            self.vx = min(0.0, self.vx + HORIZONTAL_FRICTION)

    def _hurt(self, player, phase: DeepPhase) -> None:
        self._step_physics(0.0)
        if self.t < HURT_FRAMES:
            return
        if self.hp % HITS_PER_PHASE == 0:
            self._sound("boss_roar", 0.75)
            self._shake(18)
            self.hall.shake()
            next_phase = DEEP_PHASES[self.phase - 1]
            self.hall.set_portal(next_phase.lantern_glow)
            if self.phase == LAST_PHASE:
                self.hall.light_all(DARK)
                self._drop_heart()
            self._enter("phase")
        else:
            self._hop_away(player)

    def _phase(self, player, phase: DeepPhase) -> None:
        self._step_physics(0.0)
        lamp, rest = divmod(self.t - 6, 8)
        if rest == 0 and 0 <= lamp < len(LANTERNS):
            self.hall.light(lamp, phase.lantern_glow)
            self._sound("taiko", 0.75)
        if self.t >= PHASE_FRAMES:
            self._hop_away(player)

    def _hop_away(self, player) -> None:
        left = player.rect().centerx > self.arena.centerx
        to = self._bounds(self.arena.left + 26 if left else self.arena.right - 26)
        self.jump_arc = (self.x, to, HOP_FRAMES, HOP_HEIGHT)
        self.flip = to < self.x
        self._sound("jump", 0.8)
        self._enter("hop")

    def _hop(self, player, phase: DeepPhase) -> None:
        x0, x1, frames, height = self.jump_arc
        k = min(1.0, (self.t + 1) / frames)
        self.x = x0 + (x1 - x0) * k
        self.y = self.floor - height * 4 * k * (1 - k)
        if k >= 1.0:
            dust.landing(self.game, (self.x, self.floor), 0.5)
            self._face(player)
            self.shaken = False
            self._sync_obs_queue(fill=True)
            self._enter("fight")

    # --- combat interactions -------------------------------------------------
    def strike(self) -> bool:
        """A blow lands on the Red Shadow; True if it counts."""
        if self.state in UNHURT or self.blinking:
            return False
        self.shaken = True
        self.dashing = 0
        self.rolling = 0
        self.slash_active = 0
        self.windup_frames = 0
        self.hp -= 1
        self.flash = 8
        self._sparks(16)
        self.game.hitstop = max(8, self.game.hitstop)
        self._shake(16)
        self._sound("blade")
        ninja = self.game.player.rect()
        side = 1 if ninja.centerx <= self.x else -1
        self.vx = side * 2.2
        middle = self.rect().center
        self.slashes = [
            Slash(*middle, 0.45 * side, 82 * side),
            Slash(middle[0], middle[1] - 2, -0.65 * side, 60 * side),
        ]
        if self.hp <= 0:
            self._sound("boss_defeat")
            self.game.hitstop = FINISH
            self.finish_side = side
            self.game.boss_beaten = self.beaten = True
            self._enter("defeat")
        else:
            self.slow = SLOW
            self._sound("boss_hurt")
            self._enter("hurt")
        return True

    def slashed(self, area: pygame.Rect) -> bool:
        return self.rect().colliderect(area) and self.strike()

    def _check_player_projectiles(self) -> None:
        pm = getattr(self.game, "projectiles", None)
        if pm is None:
            return
        me = self.rect()
        # Active blade parry against frontal player projectiles!
        if self.slash_active > 0 and self.state == "fight":
            sbox = self.slash_box()
            reflect = getattr(pm, "reflect_in_rect", None)
            if callable(reflect) and reflect(sbox, owner="player"):
                self._sound("blade")
                self._sparks(12, sbox.center)
                emit_popup(self.game, "PARRY!", (sbox.centerx, sbox.top - 6), GOLD)
                return
        if pm.destroy_in_rect(me, owner="player"):
            self.strike()

    def _touch(self, player) -> None:
        if self.state in UNHURT or self.blinking:
            return
        r = player.rect()
        me = self.rect()
        player_dashing = abs(player.dashing) >= DASH_MIN_ACTIVE_ABS
        warden_dashing = abs(self.dashing) >= DASH_MIN_ACTIVE_ABS

        # 1. Active blade hit on the player
        if self.slash_active > 0 and not self.slash_hit_done and not player_dashing:
            if r.colliderect(self.slash_box()):
                self.slash_hit_done = True
                player.take_hit("deep_warden", me.centerx)
                return

        if not r.colliderect(me):
            return

        # 2. Simultaneous dash clash -> dramatic spark burst, neither hurt!
        if player_dashing and warden_dashing:
            push = 1.0 if self.x >= r.centerx else -1.0
            self.vx = push * 3.0
            self.dashing = 0
            player.velocity[0] = -push * 3.0
            player.dashing = 0
            self._sound("blade")
            self._sparks(18, ((self.x + r.centerx) * 0.5, (self.y + r.centery) * 0.5 - 8))
            self.game.hitstop = max(5, self.game.hitstop)
            self._shake(10)
            emit_popup(self.game, "CLASH!", (r.centerx, r.top - 12), WHITE)
            return

        # 3. Player dash or Super Star strikes the warden
        if player_dashing or player.star_timer > 0:
            self.strike()
            return

        # 4. Aerial stomp on the warden's head bounces the player & strikes!
        feet = self._feet.get(id(player), r.bottom)
        if feet <= self._head + STOMP_MARGIN and player.velocity[1] > 0:
            if self.strike():
                self._sound("stomp")
                player.velocity[1] = STOMP_BOUNCE_VELOCITY
                player.kick_side = 0
                player.air_time = 5
            return

        # 5. Warden dash strike hurts the player (passive walking contact is fair & harmless)
        if warden_dashing and not self.dash_hit_done:
            self.dash_hit_done = True
            player.take_hit("deep_warden", me.centerx)

    # --- defeat: no seal; falls back through the open gate -------------------
    def _defeat(self, player, phase: DeepPhase) -> None:
        self._step_physics(0.0)
        if self.t == 1:
            self.flash = 4
            self._shake(20)
            self.hall.light_all(DARK)
            self.hall.set_portal("open")
        lamp, rest = divmod(self.t - 18, 9)
        if rest == 0 and 0 <= lamp < len(LANTERNS):
            self.hall.light(lamp, PEARL)
        if self.t >= DEFEAT_KNEEL:
            self._sound("bell")
            self._enter("fall_back")

    def _fall_back(self, player, phase: DeepPhase) -> None:
        # Smoothly drift back toward the open circular gate center and dissolve into light
        cx = self.arena.centerx
        self.x += (cx - self.x) * 0.08
        if self.t == 16:
            self._sparks(20, (cx, self.y - 12))
        if self.t >= DEFEAT_FALL - DEFEAT_KNEEL:
            self._spill_coins()
            self._enter("gone")

    def _drop_heart(self) -> None:
        from scripts import item_fx
        from scripts.collectables import HEART_IMAGE, Heart

        spot = [self.arena.centerx - 8, self.floor - 20]
        self.game.cm.hearts.append(Heart(spot, item_fx.image(HEART_IMAGE)))
        self._sparks(6, (spot[0] + 8, spot[1] + 8))

    def _spill_coins(self) -> None:
        from scripts.collectables import Collectables

        for i in range(COINS):
            coin = Collectables(self.game, (self.x - 8, self.y - 24), self.game.assets["coin"])
            spread = i * 0.618 % 1 * 2 - 1
            self.coins.append([coin, spread * 2.4, -2.2 - i / COINS * 2.0, BOUNCES])

    def _drop_coins(self) -> None:
        flying = []
        for item in self.coins:
            coin, vx, vy, bounces = item
            rising = vy < 0 and bounces == BOUNCES
            x, y = coin.pos[0] + vx, coin.pos[1] + vy
            if not self.arena.left <= x <= self.arena.right - 16:
                vx, x = -vx, coin.pos[0]
            vy += 0.14
            if rising and vy >= 0:
                self.game.cm.coin_list.append(coin)
            if y >= self.floor - 16:
                y = float(self.floor - 16)
                vy, vx, bounces = -vy * 0.55, vx * 0.7, bounces - 1
            coin.home = (x, float(self.floor - 16))
            coin.pos[:] = [x, y]
            coin.rect.topleft = (round(x), round(y))
            item[1:] = [vx, vy, bounces]
            if bounces > 0:
                flying.append(item)
        self.coins = flying

    # --- effects -------------------------------------------------------------
    def _sound(self, name: str, volume: float = 1.0) -> None:
        if volume == 1.0:
            self.game.audio.play(name)
        else:
            self.game.audio.play(name, volume=volume)

    def _shake(self, frames: int) -> None:
        self.game.screenshake = max(frames, self.game.screenshake)

    def _sparks(self, count: int, spot=None) -> None:
        center = spot or self.rect().center
        for k in range(count):
            angle = k * math.tau / count + _rand.random() * 0.4
            self.game.sparks.append(Spark(center, angle, 2 + _rand.random() * 2.5))

    # --- drawing (looks only) ------------------------------------------------
    def _pose(self) -> tuple[str, int]:
        s = self.state
        if s == "gone":
            return "bow", self.tick // 36
        if s == "wait":
            return "guard", self.tick // 28
        if s == "intro":
            return (
                ("guard", self.tick // 28)
                if self.t < WAKE and not getattr(self.game, "boss_met", False)
                else ("idle", self.t // 10)
            )
        if s == "windup":
            if self.pending_kind == "star":
                return "throw", 0
            if self.pending_kind == "dash":
                return "windup", 0
            return "windup", min(1, self.t // 4)
        if s == "hurt":
            return "hurt", 0
        if s == "phase":
            return "phase", self.t // 8
        if s == "defeat":
            return "defeat", self.t // 14
        if s == "fall_back":
            return "fall_back", min(1, self.t // 14)
        if s == "hop":
            return "jump", 0
        if self.rolling > 0:
            return "roll", self.tick // 3
        if self.slash_active > 0 or self.slash_vfx > 4:
            return ("air_slash", 0) if self.y < self.floor - 2 else ("slash", 0 if self.slash_vfx > 6 else 1)
        if abs(self.dashing) > DASH_MIN_ACTIVE_ABS:
            return "dash", self.tick // 3
        if self.y < self.floor - 1:
            return ("jump", 0) if self.vy < 0 else ("fall", 0)
        if abs(ACTIONS[self.current_action].move) > 0:
            return "run", self.tick // 6
        return "idle", self.tick // 10

    def _sprite(self) -> tuple[pygame.Surface, tuple]:
        action, frame = self._pose()
        look = "deep_warden_rage" if self.phase == LAST_PHASE and self.fighting else "deep_warden"
        images = self.game.assets[f"boss/{look}/{action}"]
        img = images[max(0, frame) % len(images)]
        if self.flip:
            img = flip_x(img)
        x = round(self.x) - img.get_width() // 2
        if self.state == "windup" and self.t > 2:
            x += self.tick // 2 % 2
        return img, (x, round(self.y) - img.get_height())

    def lights(self) -> list:
        if self.finishing:
            return [(*self.arena.center, 900, (255, 255, 255), 1.0, 0.0)]
        out = self.hall.lights(self.tick)
        if self.phase == LAST_PHASE and self.fighting:
            out.append((self.x, self.y - 12, 48, (255, 112, 92), 0.55, 0.22))
        return out

    def render_back(self, surf, offset=(0, 0)) -> None:
        self.hall.render_back(surf, offset)
        image = self.game.assets["boss/deep_gate"][0]
        self.way_in.render(surf, image, offset)
        self.way_out.render(surf, image, offset)

    def render_hall(self, surf, offset=(0, 0)) -> None:
        self.hall.render_front(surf, offset, self.tick)

    def render_over(self, surf, offset=(0, 0)) -> None:
        for slash in self.slashes:
            slash.render(surf, offset)

    def render_finish(self, surf) -> None:
        """The final blow, held: two silent silhouettes before the luminous deep-sea gate orb."""
        k = 1 - self.game.hitstop / FINISH
        w, h = surf.get_size()
        middle, ground = w // 2, h * 2 // 3
        ink = (8, 12, 26)
        surf.fill((12, 34, 62))
        gpu_renderer.draw_circle(surf, (86, 188, 224), (middle, ground - 62), h * 0.36 + 10 * k)
        gpu_renderer.draw_circle(surf, (206, 246, 252), (middle, ground - 62), h * 0.31 + 10 * k)
        surf.fill(ink, (0, ground, w, h - ground))
        side = self.finish_side
        cut = min(1.0, 0.2 + k * 5)
        thick = 4.8 * (1 - max(0.0, k - 0.3) / 0.7)
        length = w * 1.05 * cut
        high = ground - 10 + side * length * CUT_BOW
        for color, wide in ((CUT_RIM, 1.8), (WHITE, 1.0)):
            draw_cut(surf, color, middle, high, -0.07 * side, side * length, thick * wide)
        images = self.game.assets["boss/deep_warden/hurt"]
        img = silhouette(flip_x(images[0]) if self.flip else images[0], ink)
        surf.blit(img, (middle - img.get_width() // 2, ground - img.get_height()))
        ninja = self.game.player.animation.img()
        ninja = silhouette(flip_x(ninja) if side < 0 else ninja, ink)
        far = middle + side * (56 + 26 * k)
        surf.blit(ninja, (round(far) - ninja.get_width() // 2, ground - ninja.get_height()))

    def render(self, surf, offset=(0, 0)) -> None:
        for coin, _, vy, bounces in self.coins:
            if vy < 0 and bounces == BOUNCES:
                coin.render(surf, offset)
        # Gone: already stepped back through the gate
        if self.state == "gone":
            return
        # Dash afterimages
        for t_stamp, tx, ty, t_img, _t_flip in self.trails:
            age = self.tick - t_stamp
            alpha = max(1, min(180, round(150 * (1.0 - age / 10.0))))
            ghost = afterimage(t_img, alpha)
            surf.blit(
                ghost, (round(tx) - ghost.get_width() // 2 - offset[0], round(ty) - ghost.get_height() - offset[1])
            )
        img, (x, y) = self._sprite()
        if self.flash:
            img = white_silhouette(img)
        if self.state == "fall_back":
            fade = max(0, round(255 * (1.0 - self.t / (DEFEAT_FALL - DEFEAT_KNEEL))))
            if fade <= 0:
                return
            img = img.copy()
            img.set_alpha(fade)
        if not (self.blinking and self.t // 4 % 2):
            surf.blit(img, (x - offset[0], y - offset[1]))
        # Subtle glint ring on active katana slash
        if self.slash_vfx > 0 and self.state == "fight":
            sbox = self.slash_box()
            ang = 0.25 * (-1 if self.flip else 1)
            length = (SWORD_REACH + 10) * (-1 if self.flip else 1)
            color = (255, 166, 134) if self.phase == LAST_PHASE else (186, 236, 255)
            draw_cut(
                surf,
                color,
                sbox.centerx - offset[0],
                sbox.centery - offset[1],
                ang,
                length,
                5.0 * (self.slash_vfx / 9.0),
            )


def make_deep_warden(game, spec: dict) -> DeepWarden:
    for look in DEEP_LOOKS:
        for pose in DEEP_POSES:
            game.assets[f"boss/{look}/{pose}"]
    for name in DEEP_HALL_ASSETS:
        game.assets[f"boss/{name}"]
    preload = getattr(game.audio, "preload_sfx", None)
    if preload is not None:
        for name in DEEP_SOUNDS:
            preload(name)
    return DeepWarden(game, spec)


__all__ = [
    "DEEP_HALL_ASSETS",
    "DEEP_LOOKS",
    "DEEP_PHASES",
    "DEEP_POSES",
    "DEEP_SOUNDS",
    "DeepWarden",
    "make_deep_warden",
]
