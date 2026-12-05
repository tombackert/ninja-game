"""Mario-style Mystery Item Blocks and emerging run powerups.

Item Blocks are solid 16x16 tiles (`type == "item_block"`) that pop out a
temporary powerup when bumped from below (head-bonk), dashed into, or slashed
with the sword:

    variant  kind      drops
    0        mystery   drops from the unified pool (base + unlocked Armory items,
                       with 3x weight on Armory Focus, plus Heart when injured)
    1        spent     already opened (empty dark crate)

Everything runs deterministically from tile coordinates and a tick counter
(never consuming the simulation RNG), so replays, headless checks, and
multiplayer stay bit-for-bit reproducible.

Multiplayer (``PlayerItemBlocks``) plays the same blocks, but every player
has their own: each player opens each block once for themselves, rolls the
drop from their own Armory (their unlocks and focus, scripts/weapons/armory.py)
and only they can grab what pops out. Nobody needs the same unlocks, and
nobody takes the blocks away from the others.
"""

from __future__ import annotations

import math
from typing import Iterable, Optional

import pygame

from scripts import item_fx
from scripts.constants import (
    HEART_COINS,
    ITEM_BLOCK_BUMP_FRAMES,
    ITEM_PICKUP_GRAB_DELAY,
    ITEM_PICKUP_RISE_FRAMES,
)
from scripts.effects_util import spawn_hit_sparks

ITEM_BLOCK = "item_block"
VARIANT_MYSTERY = 0
VARIANT_SPENT = 1

# Base items that can always drop even with 0 Armory unlocks
BASE_DROP_POOL = ("Ninja Stars", "Shield")

# Armory weapons & gear that enter the Mystery Block drop pool once unlocked
POOL_WEAPONS = ("Gun", "Rifle", "Ninja Stars", "Sword", "Grapple Hook")
POOL_GEAR = ("Shield", "Moon Boots", "Coin Magnet", "Super Star")

# Sprite paths under data/images/ for emerging pickups
PICKUP_SPRITES = {
    "Heart": "gear/heart.png",
    "Gun": "weapons/pistol.png",
    "Rifle": "weapons/rifle.png",
    "Ninja Stars": "star.png",
    "Sword": "weapons/katana.png",
    "Grapple Hook": "weapons/hook.png",
    "Shield": "gear/shield.png",
    "Moon Boots": "gear/moon_boots.png",
    "Coin Magnet": "gear/magnet.png",
    "Super Star": "gear/super_star.png",
}


def _det_hash(a: int, b: int, c: int, d: int) -> int:
    """Stable deterministic positive integer hash (no sim RNG touched)."""
    h = (a * 374761393 + b * 668265263 + c * 2147483647 + d * 1274126177) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    return (h ^ (h >> 16)) & 0x7FFFFFFF


class PowerupPickup:
    """An emerging powerup popped from an Item Block."""

    def __init__(self, pos: tuple[float, float], kind: str, rise_dir: int = -1, block_pos: tuple[int, int] = (0, 0)):
        self.origin = (float(pos[0]), float(pos[1]))
        self.pos = [float(pos[0]), float(pos[1])]
        self.kind = kind
        self.rise_dir = -1 if rise_dir <= 0 else 1
        self.block_pos = block_pos
        self.age = 0
        self.collected = False

    def rect(self) -> pygame.Rect:
        return pygame.Rect(int(self.pos[0]) - 7, int(self.pos[1]) - 7, 14, 14)

    def animate(self) -> None:
        """Advance the rise out of the block by one frame."""
        self.age += 1
        t = min(1.0, self.age / ITEM_PICKUP_RISE_FRAMES)
        # Smooth ease-out rise of 16 px out of the block
        ease = 1.0 - (1.0 - t) ** 2
        self.pos[0] = self.origin[0]
        self.pos[1] = self.origin[1] + self.rise_dir * 16.0 * ease

    def update(self, players: Iterable, game) -> bool:
        """Advance rise/bob animation and check pickup collision. Returns True if collected."""
        if self.collected:
            return True
        self.animate()
        if self.age < ITEM_PICKUP_GRAB_DELAY:
            return False
        prect = self.rect()
        for player in players:
            if getattr(player, "lives", 1) <= 0:
                continue
            if prect.colliderect(player.rect()):
                self.collected = True
                apply_powerup(player, game, self.kind, self.pos, self.block_pos)
                return True
        return False

    def render(self, surf: pygame.Surface, offset=(0, 0), tick: int = 0) -> None:
        if self.collected:
            return
        ox, oy = offset[0], offset[1]
        bob = math.sin((self.age + tick) * 0.14) * 1.5 if self.age >= ITEM_PICKUP_RISE_FRAMES else 0.0
        cx = self.pos[0] - ox
        cy = self.pos[1] + bob - oy
        w, h = surf.get_size()
        if cx < -24 or cy < -24 or cx > w + 24 or cy > h + 24:
            return
        # Soft pulsing glow halo behind the pickup
        glow_col = (255, 224, 96) if self.kind == "Super Star" else (150, 232, 255)
        r = 8 + int(1.5 * math.sin(tick * 0.18))
        halo = pygame.Surface((r * 2 + 2, r * 2 + 2), pygame.SRCALPHA)
        pygame.draw.circle(halo, glow_col + (55,), (r + 1, r + 1), r)
        pygame.draw.circle(halo, glow_col + (165,), (r + 1, r + 1), r, 1)
        surf.blit(halo, (round(cx - r - 1), round(cy - r - 1)))
        rel = PICKUP_SPRITES.get(self.kind, "gear/super_star.png")
        try:
            img = item_fx.image(rel)
            surf.blit(img, (round(cx - img.get_width() / 2), round(cy - img.get_height() / 2)))
        except Exception:
            pass
        if (tick // 8) % 2 == 0:
            item_fx.sparkle(surf, (cx + 5, cy - 5), 1, item_fx.GOLD, 220)


def _start_lives(player, game) -> int:
    """Lives `player` started the run with (hearts heal up to these)."""
    per_player = getattr(game, "start_lives_for", None)
    if callable(per_player):  # multiplayer: Lucky Charm is per player
        return int(per_player(player))
    return int(getattr(game, "start_lives", getattr(player, "lives", 3)))


def apply_powerup(player, game, kind: str, pos, block_pos: tuple[int, int] = (0, 0)) -> None:
    """Grant the collected Item-Block powerup to `player` with popup & SFX feedback."""
    from scripts.world_feedback import BIG_LIFE, CYAN, GOLD, HEART_RED, emit_popup

    audio = getattr(game, "audio", None)
    if kind == "Heart":
        hearts_taken = getattr(game, "hearts_taken", None)
        if isinstance(hearts_taken, set):
            hearts_taken.add(block_pos)
        if player.lives < _start_lives(player, game):
            player.lives += 1
            emit_popup(game, "+1 LIFE", (pos[0], pos[1] - 4), HEART_RED, life=BIG_LIFE)
        else:
            award = getattr(game, "award_coin", None)
            cm = getattr(game, "cm", None)
            if award is not None:  # multiplayer: the player's own score
                award(getattr(player, "id", None), HEART_COINS)
            elif cm is not None:
                cm.coins += HEART_COINS
            emit_popup(game, f"+{HEART_COINS}", (pos[0], pos[1] - 4), GOLD, life=BIG_LIFE)
        if audio is not None:
            audio.play("heart")
    elif kind == "Super Star":
        dur = player.grant_super_star()
        secs = max(1, round(dur / 60))
        emit_popup(game, f"SUPER STAR! {secs}s", (pos[0], pos[1] - 4), GOLD, life=BIG_LIFE)
        if audio is not None:
            audio.play("checkpoint")
    elif kind in POOL_WEAPONS:
        ammo = player.grant_run_weapon(kind)
        label = f"{kind.upper()} x{ammo}!" if ammo > 0 else f"{kind.upper()}!"
        emit_popup(game, label, (pos[0], pos[1] - 4), CYAN, life=BIG_LIFE)
        if audio is not None:
            audio.play("collect")
    elif kind in POOL_GEAR:
        player.grant_run_gear(kind)
        emit_popup(game, f"{kind.upper()}!", (pos[0], pos[1] - 4), CYAN, life=BIG_LIFE)
        if audio is not None:
            audio.play("collect")
    if hasattr(game, "sparks"):
        spawn_hit_sparks(game, (pos[0], pos[1]), count=10)


# Cached subtle pulsing golden glow surfaces for unopened Mystery Blocks.
# All alphas stay strictly below 127 so they never cast a black silhouette outline
# on game.display (scripts/ui.py).
_GLOW_CACHE: dict[tuple[int, int], pygame.Surface] = {}
_GLOW_PAD = 7
_GLOW_STEPS = 8


def _block_glow_surface(step: int, ts: int = 16) -> pygame.Surface:
    key = (step, ts)
    surf = _GLOW_CACHE.get(key)
    if surf is not None:
        return surf
    pad = _GLOW_PAD
    size = ts + pad * 2
    surf = pygame.Surface((size, size), pygame.SRCALPHA)
    pulse = 0.5 + 0.5 * math.cos(step * math.tau / _GLOW_STEPS)  # 0..1 smooth breath
    base = pygame.Rect(pad, pad, ts, ts)
    # 3 soft concentric rounded rings radiating around the block
    layers = (
        (6, (255, 206, 78), int(14 + 12 * pulse), 5),
        (4, (255, 222, 104), int(26 + 18 * pulse), 4),
        (2, (255, 238, 156), int(48 + 34 * pulse), 3),
    )
    for grow, rgb, alpha, rad in layers:
        pygame.draw.rect(surf, rgb + (alpha,), base.inflate(grow * 2, grow * 2), border_radius=rad)
    # Crisp soft rim hugging the outside of the block (alpha <= 100 < 127)
    pygame.draw.rect(
        surf,
        (255, 246, 190, int(62 + 38 * pulse)),
        base.inflate(2, 2),
        width=1,
        border_radius=2,
    )
    # Keep the interior of the 16x16 tile clean so the ? art stays sharp
    surf.fill((0, 0, 0, 0), base)
    _GLOW_CACHE[key] = surf
    return surf


def _owned_and_focus(player, game) -> tuple:
    """(owns(name) -> bool, focus weapon, focus gear) of `player`: their
    Armory in multiplayer, the saved game and settings in single player."""
    armory = getattr(player, "armory", None)
    if armory is not None:
        return armory.owns, armory.focus_weapon, armory.focus_gear

    from scripts.collectableManager import CollectableManager
    from scripts.settings import settings

    focus_weapon = "Default"
    focus_gear = "None"
    try:
        focus_weapon = CollectableManager.WEAPONS[settings.selected_weapon]
        focus_gear = CollectableManager.GEAR[settings.selected_gear]
    except (IndexError, TypeError):
        pass
    cm = getattr(game, "cm", None)
    if cm is None:
        return (lambda name: False), focus_weapon, focus_gear
    return (lambda name: cm.get_amount(name) > 0), focus_weapon, focus_gear


def choose_drop(block_pos: tuple[int, int], seq: int, player, game, heart_ok: bool = True) -> str:
    """Deterministically choose the powerup a Mystery Block at tile
    `block_pos` drops for `player` (`seq`: blocks this player opened before)."""
    tx, ty = block_pos
    injured = getattr(player, "lives", 3) < _start_lives(player, game)

    # Unified Mystery pool: base items + Heart (if injured) + all unlocked Armory items
    owns, focus_weapon, focus_gear = _owned_and_focus(player, game)
    weights: dict[str, int] = {name: 2 for name in BASE_DROP_POOL}
    if injured and heart_ok:
        weights["Heart"] = 4
    for w in POOL_WEAPONS:
        if owns(w):
            weights[w] = 6 if w == focus_weapon else 2
    for g in POOL_GEAR:
        if owns(g):
            weights[g] = 6 if g == focus_gear else 2

    # Prefer variety over dropping a non-ammo weapon the player already holds
    held = getattr(player, "run_weapon", "Default")
    if held in ("Sword", "Grapple Hook") and len(weights) > 1 and held in weights:
        weights[held] = max(1, weights[held] // 3)

    items = list(weights.items())
    total = sum(w for _, w in items)
    level_num = int(getattr(game, "level", 0)) if str(getattr(game, "level", 0)).isdigit() else 0
    pick = _det_hash(level_num + 1, tx + 1000, ty + 1000, seq) % max(1, total)
    acc = 0
    for name, weight in items:
        acc += weight
        if pick < acc:
            return name
    return items[0][0]


class ItemBlockSystem:
    """Manages all `item_block` tiles and emerging powerup pickups in a loaded level."""

    def __init__(self, tilemap) -> None:
        self.tilemap = tilemap
        self.ts = tilemap.tile_size
        self.blocks: dict[str, dict] = {}
        self.pickups: list[PowerupPickup] = []
        self.clock = 0
        self._hit_seq = 0

        tiles_iter = (
            tilemap.tiles_of_type(ITEM_BLOCK)
            if hasattr(tilemap, "tiles_of_type")
            else (t for t in tilemap.tilemap.values() if t.get("type") == ITEM_BLOCK)
        )
        for tile in tiles_iter:
            tx, ty = int(tile["pos"][0]), int(tile["pos"][1])
            key = f"{tx};{ty}"
            orig_v = int(tile.get("variant", VARIANT_MYSTERY))
            self.blocks[key] = {
                "tile": tile,
                "pos": (tx, ty),
                "orig_variant": orig_v,
                "spent": orig_v == VARIANT_SPENT,
                "bump": 0,
            }

    @property
    def empty(self) -> bool:
        return not self.blocks and not self.pickups

    def _choose_drop(self, entry: dict, player, game) -> str:
        """Deterministically choose which powerup emerges from this Mystery Block."""
        hearts_taken: set = getattr(game, "hearts_taken", set())
        return choose_drop(entry["pos"], self._hit_seq, player, game, heart_ok=entry["pos"] not in hearts_taken)

    def _trigger(self, key: str, player, game) -> Optional[PowerupPickup]:
        entry = self.blocks.get(key)
        if entry is None or entry["spent"]:
            return None
        entry["spent"] = True
        entry["bump"] = ITEM_BLOCK_BUMP_FRAMES
        entry["tile"]["variant"] = VARIANT_SPENT
        tx, ty = entry["pos"]
        if hasattr(self.tilemap, "_invalidate_chunks_for_tile"):
            self.tilemap._invalidate_chunks_for_tile(tx, ty)

        self._hit_seq += 1
        kind = self._choose_drop(entry, player, game)
        ts = self.ts
        cx = (tx + 0.5) * ts
        cy = (ty + 0.5) * ts
        # Rise upward if air above, otherwise pop downward out of the bottom
        blocked_above = bool(self.tilemap.solid_check((cx, (ty - 0.5) * ts)))
        rise_dir = 1 if blocked_above else -1
        pickup = PowerupPickup((cx, cy), kind, rise_dir=rise_dir, block_pos=(tx, ty))
        self.pickups.append(pickup)

        if hasattr(game, "sparks"):
            spawn_hit_sparks(game, (cx, cy), count=8)
        audio = getattr(game, "audio", None)
        if audio is not None:
            audio.play("collect")
        return pickup

    def hit_rect(self, rect: pygame.Rect, player, game) -> int:
        """Trigger any unspent Item Blocks overlapping `rect` (e.g. sword slash)."""
        if not self.blocks:
            return 0
        ts = self.ts
        hits = 0
        for tx in range(rect.left // ts, (rect.right - 1) // ts + 1):
            for ty in range(rect.top // ts, (rect.bottom - 1) // ts + 1):
                key = f"{tx};{ty}"
                if key in self.blocks and not self.blocks[key]["spent"]:
                    if self._trigger(key, player, game) is not None:
                        hits += 1
        return hits

    def update(self, players: Iterable, game) -> None:
        self.clock += 1
        if not self.blocks and not self.pickups:
            return
        for entry in self.blocks.values():
            if entry["bump"] > 0:
                entry["bump"] -= 1

        ts = self.ts
        player_list = list(players)
        for p in player_list:
            if getattr(p, "lives", 1) <= 0:
                continue
            r = p.rect()
            # 1. Mario head-bonk from below: colliding upward with an item_block
            if p.collisions.get("up"):
                ty = (r.top - 1) // ts
                for tx in range(r.left // ts, (r.right - 1) // ts + 1):
                    key = f"{tx};{ty}"
                    if key in self.blocks and not self.blocks[key]["spent"]:
                        self._trigger(key, p, game)
            # 2. Ninja dash bump from the side
            if hasattr(p, "dash_active") and p.dash_active():
                probe = r.inflate(4, 0)
                self.hit_rect(probe, p, game)

        for pickup in self.pickups[:]:
            if pickup.update(player_list, game):
                self.pickups.remove(pickup)

    def animate(self) -> None:
        """Looks only (multiplayer client): glow, bumps and rising pickups move
        on; the server decides what opens and who grabs what."""
        self.clock += 1
        for entry in self.blocks.values():
            if entry["bump"] > 0:
                entry["bump"] -= 1
        for pickup in self.pickups:
            pickup.animate()

    def show_opened(self, opened: set, bump: bool = True) -> list:
        """Multiplayer client: show exactly the blocks in `opened` (tile
        positions) spent, the rest unopened. Returns the newly opened ones;
        they bump when `bump` is set."""
        newly = []
        for entry in self.blocks.values():
            spent = entry["pos"] in opened or entry["orig_variant"] == VARIANT_SPENT
            if spent == entry["spent"]:
                continue
            entry["spent"] = spent
            entry["tile"]["variant"] = VARIANT_SPENT if spent else entry["orig_variant"]
            tx, ty = entry["pos"]
            if hasattr(self.tilemap, "_invalidate_chunks_for_tile"):
                self.tilemap._invalidate_chunks_for_tile(tx, ty)
            if spent:
                newly.append(entry["pos"])
                if bump:
                    entry["bump"] = ITEM_BLOCK_BUMP_FRAMES
        return newly

    def show_pickups(self, waiting: list, rising: bool = True) -> None:
        """Multiplayer client: the pickups waiting for the own player
        ([tx, ty, kind]); new ones rise out of their block when `rising`."""
        current = {(pk.block_pos[0], pk.block_pos[1], pk.kind): pk for pk in self.pickups}
        ts = self.ts
        shown = []
        for item in waiting:
            try:
                key = (int(item[0]), int(item[1]), str(item[2]))
            except (IndexError, TypeError, ValueError):
                continue
            pickup = current.get(key)
            if pickup is None:
                tx, ty, kind = key
                cx = (tx + 0.5) * ts
                cy = (ty + 0.5) * ts
                blocked_above = bool(self.tilemap.solid_check((cx, (ty - 0.5) * ts)))
                pickup = PowerupPickup((cx, cy), kind, rise_dir=1 if blocked_above else -1, block_pos=(tx, ty))
                if not rising:
                    for _ in range(ITEM_PICKUP_RISE_FRAMES):
                        pickup.animate()
            shown.append(pickup)
        self.pickups = shown

    def restore(self) -> None:
        """Restore all blocks to their original unopened variants (respawn / reload)."""
        for entry in self.blocks.values():
            entry["spent"] = entry["orig_variant"] == VARIANT_SPENT
            entry["bump"] = 0
            entry["tile"]["variant"] = entry["orig_variant"]
            tx, ty = entry["pos"]
            if hasattr(self.tilemap, "_invalidate_chunks_for_tile"):
                self.tilemap._invalidate_chunks_for_tile(tx, ty)
        self.pickups.clear()
        self._hit_seq = 0

    def render(self, surf: pygame.Surface, offset=(0, 0)) -> None:
        if not self.blocks and not self.pickups:
            return
        ts = self.ts
        ox, oy = offset[0], offset[1]
        sw, sh = surf.get_size()
        pad = _GLOW_PAD
        # Subtle pulsing golden glow around unopened Mystery Blocks + bump animation
        for entry in self.blocks.values():
            tx, ty = entry["pos"]
            sx = tx * ts - ox
            sy = ty * ts - oy
            if sx < -ts - pad or sy < -ts - pad or sx > sw + pad or sy > sh + pad:
                continue
            if not entry["spent"]:
                phase = (tx * 7 + ty * 13) & 63
                step = ((self.clock + phase) // 8) % _GLOW_STEPS
                surf.blit(_block_glow_surface(step, ts), (sx - pad, sy - pad))
                # Occasional subtle corner glint (alpha < 127 -> no silhouette artifact)
                t_spark = (self.clock + phase * 3) % 72
                if t_spark < 14:
                    corners = ((sx - 1, sy - 1), (sx + ts, sy - 1), (sx + ts, sy + ts), (sx - 1, sy + ts))
                    cx, cy = corners[((self.clock + phase * 3) // 72) % 4]
                    sz = 1 if 3 <= t_spark <= 10 else 0
                    item_fx.sparkle(surf, (cx, cy), sz, item_fx.GOLD, 112)
            elif entry["bump"] > 0:
                phase = entry["bump"] / ITEM_BLOCK_BUMP_FRAMES
                lift = round(math.sin(phase * math.pi) * 4)
                try:
                    img = item_fx.image("tiles/item_block/1.png")
                    surf.blit(img, (sx, sy - lift))
                except Exception:
                    pass
        for pickup in self.pickups:
            pickup.render(surf, offset=offset, tick=self.clock)


class PlayerItemBlocks:
    """Multiplayer Item Blocks (server side): every player has their own.

    Each player opens each Mystery Block once for themselves (head-bonk, dash
    or sword, as in single player), the drop comes from their own Armory
    (``choose_drop`` reads ``player.armory``) and only they can grab it. The
    tiles stay solid for everyone, so physics never depends on who opened
    what. A player who dies gets their blocks back (hearts excepted), as a
    respawn in the campaign restores the level.

    Snapshots carry each player's opened blocks and waiting pickups
    (``opened_by`` / ``pickups_of``); the client draws its own.
    """

    def __init__(self, tilemap) -> None:
        self.tilemap = tilemap
        self.ts = tilemap.tile_size
        tiles_iter = (
            tilemap.tiles_of_type(ITEM_BLOCK)
            if hasattr(tilemap, "tiles_of_type")
            else (t for t in tilemap.tilemap.values() if t.get("type") == ITEM_BLOCK)
        )
        # Blocks that can be opened (a block placed spent stays spent)
        self.blocks: set[tuple[int, int]] = {
            (int(t["pos"][0]), int(t["pos"][1]))
            for t in tiles_iter
            if int(t.get("variant", VARIANT_MYSTERY)) != VARIANT_SPENT
        }
        self.opened: dict[int, list[tuple[int, int]]] = {}
        self.pickups: dict[int, list[PowerupPickup]] = {}
        self.hearts_taken: dict[int, set] = {}
        self._seq: dict[int, int] = {}

    @property
    def empty(self) -> bool:
        return not self.blocks

    def _open(self, pos: tuple[int, int], player, game) -> Optional[PowerupPickup]:
        pid = getattr(player, "id", 0)
        opened = self.opened.setdefault(pid, [])
        if pos not in self.blocks or pos in opened:
            return None
        opened.append(pos)
        seq = self._seq.get(pid, 0) + 1
        self._seq[pid] = seq
        kind = choose_drop(pos, seq, player, game, heart_ok=pos not in self.hearts_taken.get(pid, ()))
        tx, ty = pos
        ts = self.ts
        cx = (tx + 0.5) * ts
        cy = (ty + 0.5) * ts
        blocked_above = bool(self.tilemap.solid_check((cx, (ty - 0.5) * ts)))
        pickup = PowerupPickup((cx, cy), kind, rise_dir=1 if blocked_above else -1, block_pos=pos)
        self.pickups.setdefault(pid, []).append(pickup)
        if hasattr(game, "sparks"):
            spawn_hit_sparks(game, (cx, cy), count=8)
        return pickup

    def hit_rect(self, rect: pygame.Rect, player, game) -> int:
        """Open `player`'s unopened blocks overlapping `rect` (sword slash, dash)."""
        if not self.blocks:
            return 0
        ts = self.ts
        hits = 0
        for tx in range(rect.left // ts, (rect.right - 1) // ts + 1):
            for ty in range(rect.top // ts, (rect.bottom - 1) // ts + 1):
                if self._open((tx, ty), player, game) is not None:
                    hits += 1
        return hits

    def check(self, player, game) -> None:
        """After a physics step of `player`: a head-bonk or a dash opens blocks."""
        if not self.blocks or getattr(player, "lives", 1) <= 0:
            return
        r = player.rect()
        ts = self.ts
        if player.collisions.get("up"):
            ty = (r.top - 1) // ts
            for tx in range(r.left // ts, (r.right - 1) // ts + 1):
                self._open((tx, ty), player, game)
        if hasattr(player, "dash_active") and player.dash_active():
            self.hit_rect(r.inflate(4, 0), player, game)

    def update(self, players: Iterable, game) -> None:
        """Let each player's pickups rise; only their owner can grab them."""
        if not self.pickups:
            return
        by_id = {getattr(p, "id", None): p for p in players}
        for pid, pickups in self.pickups.items():
            owner = by_id.get(pid)
            owners = [owner] if owner is not None else []
            for pickup in pickups[:]:
                if pickup.update(owners, game):
                    pickups.remove(pickup)
                    if pickup.kind == "Heart":
                        self.hearts_taken.setdefault(pid, set()).add(pickup.block_pos)

    def restore_player(self, player_id: int) -> None:
        """A respawn: the player's blocks close again, their waiting pickups vanish."""
        self.opened.pop(player_id, None)
        self.pickups.pop(player_id, None)
        self._seq.pop(player_id, None)

    def remove_player(self, player_id: int) -> None:
        self.restore_player(player_id)
        self.hearts_taken.pop(player_id, None)

    def reset(self) -> None:
        """A new round: every block closed for everybody."""
        self.opened.clear()
        self.pickups.clear()
        self.hearts_taken.clear()
        self._seq.clear()

    def opened_by(self, player_id: int) -> list[list[int]]:
        return [[tx, ty] for tx, ty in self.opened.get(player_id, ())]

    def pickups_of(self, player_id: int) -> list[list]:
        return [[p.block_pos[0], p.block_pos[1], p.kind] for p in self.pickups.get(player_id, ())]


__all__ = [
    "ITEM_BLOCK",
    "VARIANT_MYSTERY",
    "VARIANT_SPENT",
    "PowerupPickup",
    "ItemBlockSystem",
    "PlayerItemBlocks",
    "apply_powerup",
    "choose_drop",
]
