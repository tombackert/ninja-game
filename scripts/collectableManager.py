import os
from dataclasses import dataclass
from typing import Dict, List, Optional

from scripts import death_log, item_fx, save_file
from scripts.collectables import HEART_IMAGE, Collectables, Heart

COIN_IMAGE_PATH = "collectables/coin.png"
DATA_FILE = "data/collectables.json"


@dataclass(frozen=True)
class ItemDef:
    name: str
    attr: str
    price: int
    category: str  # 'weapon' | 'skin' | 'utility'
    purchaseable: bool
    increment: int = 1  # amount to add on successful purchase


EVERY_WORLD = "every world"


@dataclass(frozen=True)
class SkinDef:
    name: str  # item name (store, ownership, equip lists)
    path: str  # folder under data/images/entities/player
    title: str  # full name shown in the menus
    description: str
    attr: str = ""  # ownership counter in collectables.json ("" = always owned)
    price: int = 0
    won: str = ""  # not for sale: the world whose gold medals win it, or EVERY_WORLD (scripts/companions.py)


# Store order = equip index (settings.selected_skin), so new skins go last.
# The save keys (attr) are those of the skins each one replaced, so players
# keep what they bought: Red Ninja -> Homura, ..., Berserker -> Oni.
SKIN_DEFS: List[SkinDef] = [
    SkinDef(
        "Default",
        "default",
        "Ninja (Default)",
        "The youngest of the Wind Clan, and the last. The red headband is a story of its own.",
    ),
    SkinDef(
        "Homura",
        "homura",
        "Homura (Flame Ninja)",
        "He once carried the Red Clan's fire. Now it burns on your side.",
        "red_ninja",
        300,
    ),
    SkinDef(
        "Shogun",
        "shogun",
        "Shogun (Golden Samurai)",
        "He stood guard for a king long gone. Now he keeps watch over you.",
        "gold_ninja",
        550,
    ),
    SkinDef(
        "Chrome",
        "chrome",
        "Chrome (Cyber Ninja)",
        "Nobody knows who built him. When you walked by, he woke up and came along.",
        "platinum_ninja",
        850,
    ),
    SkinDef(
        "Crystal",
        "crystal",
        "Crystal (Diamond Ninja)",
        "Grown in the dark, always towards the light. Then you came by.",
        "diamond_ninja",
        1300,
    ),
    SkinDef(
        "Shadow",
        "shadow",
        "Shadow (Assassin)",
        "The Red Clan sent him to stop you. He chose to walk with you instead.",
        "assassin",
        1900,
    ),
    SkinDef(
        "Oni",
        "oni",
        "Oni (Demon)",
        "A guardian whose gate fell long ago. Your clan is his gate now.",
        "berserker",
        2600,
    ),
    SkinDef(
        "Kitsune",
        "kitsune",
        "Kitsune (Fox Spirit)",
        "A fox spirit, older than the road. She knows how it ends, and will not tell.",
        "kitsune",
        3500,
    ),
    # Won with gold medals: one companion per world, and the headband turned to gold
    SkinDef(
        "Pilot",
        "pilot",
        "Pilot",
        "The clouds kept her machine. She kept the scarf, and the wind.",
        "pilot",
        won="Sky Islands",
    ),
    SkinDef(
        "Miner",
        "miner",
        "Miner",
        "He dug so deep that he lost the way up. His lamp never went out.",
        "miner",
        won="Underground",
    ),
    SkinDef(
        "Climber",
        "climber",
        "Climber",
        "She reached the top. Behind it stood a higher one.",
        "climber",
        won="Journey Across the World",
    ),
    SkinDef(
        "Diver",
        "diver",
        "Diver",
        "His ship sank without him. He is still looking for it.",
        "diver",
        won="The Sea",
    ),
    SkinDef(
        "Nomad",
        "nomad",
        "Nomad",
        "The sand covered the tracks of his caravan. Yours were still fresh.",
        "nomad",
        won="The Desert of Kings",
    ),
    SkinDef(
        "Astronaut",
        "astronaut",
        "Astronaut",
        "One of the stars is home. She has forgotten which.",
        "astronaut",
        won="Ancient Mars",
    ),
    SkinDef(
        "The First",
        "first",
        "The First (Golden Headband)",
        "The last of the old clan. The first of the new one.",
        "the_first",
        won=EVERY_WORLD,
    ),
]

# What each weapon and gear item does (Armory & item-block pool descriptions)
ITEM_DESCRIPTIONS = {
    "Default": "Your dash. Dash into enemies to defeat them. Every level starts as pure ninja.",
    "Gun": "Unlocks Pistol in Item Blocks (short-range shots, lost on hit). Focus for 3x drop rate.",
    "Ammo": "25 reserve bullets for multiplayer or custom loadouts.",
    "Rifle": "Unlocks Rifle in Item Blocks (fast sniper shots, limited ammo, lost on hit). Focus for 3x drop rate.",
    "Ninja Stars": "Focus & upgrade throwing stars in Item Blocks (arcing, piercing, lost on hit).",
    "Sword": "Unlocks Katana in Item Blocks (melee slash & bullet parry, lost on hit). Focus for 3x drop rate.",
    "Grapple Hook": "Unlocks Grapple Hook in Item Blocks (wall pull mobility, lost on hit). Focus for 3x drop rate.",
    "None": "No gear focus selected.",
    "Shield": "Focus & upgrade Shield in Item Blocks (blocks a hit without losing your weapon or life).",
    "Moon Boots": "Unlocks Moon Boots in Item Blocks (extra air jump, lost on hit). Focus for 3x drop rate.",
    "Coin Magnet": "Unlocks Coin Magnet in Item Blocks (pulls nearby coins, lost on hit). Focus for 3x drop rate.",
    "Lucky Charm": "Passive charm: +1 life on fresh level start (plus bonus clear coins when upgraded).",
    "Super Star": "Unlocks Super Star in Item Blocks (timed invulnerability, speed boost & contact kills!).",
    "Start Pass": "Consumable: start your next level with your focused Weapon & Gear equipped (still lost on hit).",
}

# Upgrade tier descriptions (Lv 1, Lv 2, Lv 3) shown in the Armory detail panel
MAX_UPGRADE_LEVEL = 3
UPGRADE_PERKS: Dict[str, tuple[str, str, str]] = {
    "Gun": ("8 shots, 130px range", "10 shots, faster fire (8f)", "12 shots, 155px range"),
    "Rifle": ("4 shots, 195px range", "5 shots, faster fire (20f)", "6 shots, piercing rounds"),
    "Ninja Stars": ("8 stars, piercing arc", "11 stars, faster throw", "15 stars, swift piercing arc"),
    "Sword": ("Melee slash + bullet parry", "Parry REFLECTS bullets back!", "Reflect + wider reach (26px)"),
    "Grapple Hook": ("140px reach, 45f cd", "155px reach, 36f cd", "170px reach, 28f cd"),
    "Shield": ("1 shield charge per block", "Faster shield re-arm (6s)", "2 shield charges per block"),
    "Moon Boots": ("1 extra air jump", "Stronger air jump lift", "2 extra air jumps!"),
    "Coin Magnet": ("48px pull radius", "68px radius, faster pull", "92px radius, turbo pull"),
    "Lucky Charm": ("+1 life at level start", "+1 life & +15% clear coins", "+1 life & +30% clear coins"),
    "Super Star": ("9s invulnerability + speed", "10.5s star duration", "12s duration & +2 coins/kill"),
}

# Sprite beside an item's name in the Armory lists and Item-Block pickups
# (path under data/images, tools/gen_pixel_art.py)
ITEM_ICONS = {
    "Gun": "weapons/pistol.png",
    "Ammo": "weapons/ammo.png",
    "Rifle": "weapons/rifle.png",
    "Ninja Stars": "star.png",
    "Sword": "weapons/katana.png",
    "Grapple Hook": "weapons/hook.png",
    "Shield": "gear/shield.png",
    "Moon Boots": "gear/moon_boots.png",
    "Coin Magnet": "gear/magnet.png",
    "Lucky Charm": "gear/omamori.png",
    "Super Star": "gear/super_star.png",
    "Start Pass": "gear/start_token.png",
}

# Folder names of the skins replaced by the ones above (old replays name them)
LEGACY_SKIN_PATHS = {
    "red": "homura",
    "gold": "shogun",
    "platinum": "chrome",
    "diamond": "crystal",
    "assassin": "shadow",
    "berserker": "oni",
}


def dev_unlock_skins() -> bool:
    """DEV_UNLOCK_SKINS=1: wear the skins that have to be won without winning them (nothing is saved)."""
    return os.environ.get("DEV_UNLOCK_SKINS") == "1"


class CollectableManager:
    SKINS = [d.name for d in SKIN_DEFS]
    SKIN_PATHS = [d.path for d in SKIN_DEFS]
    SKIN_INFO = {d.name: d for d in SKIN_DEFS}

    @classmethod
    def skin_index(cls, path: str) -> int:
        """Equip index of a skin folder name (also the replaced skins' names); 0 if unknown."""
        path = LEGACY_SKIN_PATHS.get(path, path)
        return cls.SKIN_PATHS.index(path) if path in cls.SKIN_PATHS else 0

    @classmethod
    def display_name(cls, item: str) -> str:
        info = cls.SKIN_INFO.get(item)
        return info.title if info else item

    # Active weapons (single equip slot, index = settings.selected_weapon)
    WEAPONS = [
        "Default",
        "Gun",
        "Rifle",
        "Ninja Stars",
        "Sword",
        "Grapple Hook",
    ]

    # Passive gear / powerups (single focus slot, index = settings.selected_gear)
    GEAR = [
        "None",
        "Shield",
        "Moon Boots",
        "Coin Magnet",
        "Lucky Charm",
        "Super Star",
    ]

    # Stackable consumables (may be bought repeatedly)
    STACKABLE_ITEMS = {"Ammo", "Start Pass"}

    # Centralized item registry (rebalanced economy: unlocks for Item-Block pool + Focus + Upgrades)
    _ITEM_DEFS: Dict[str, ItemDef] = {
        # Weapons (unlock into Item-Block pool + focus + Lv 1-3 upgrades)
        "Gun": ItemDef("Gun", "gun", 150, "weapon", True, 1),
        "Ammo": ItemDef("Ammo", "ammo", 30, "weapon", True, 25),
        "Rifle": ItemDef("Rifle", "rifle", 450, "weapon", True, 1),
        "Ninja Stars": ItemDef("Ninja Stars", "ninja_stars", 120, "weapon", True, 1),
        "Sword": ItemDef("Sword", "sword", 220, "weapon", True, 1),
        "Grapple Hook": ItemDef("Grapple Hook", "grapple_hook", 700, "weapon", True, 1),
        # Gear / Powerups (unlock into Item-Block pool + focus + Lv 1-3 upgrades)
        "Shield": ItemDef("Shield", "shield", 100, "gear", True, 1),
        "Moon Boots": ItemDef("Moon Boots", "moon_boots", 400, "gear", True, 1),
        "Coin Magnet": ItemDef("Coin Magnet", "coin_magnet", 250, "gear", True, 1),
        "Lucky Charm": ItemDef("Lucky Charm", "lucky_charm", 500, "gear", True, 1),
        "Super Star": ItemDef("Super Star", "super_star", 600, "gear", True, 1),
        # Consumable run pass (starts next level with focused Weapon + Gear, lost on hit)
        "Start Pass": ItemDef("Start Pass", "start_token", 80, "utility", True, 1),
        # Skins (prestige cosmetics)
        **{d.name: ItemDef(d.name, d.attr, d.price, "skin", not d.won, 1) for d in SKIN_DEFS if d.attr},
    }

    # Legacy sets kept for backward compatibility (derived from registry)
    PURCHASEABLES = {name for name, idef in _ITEM_DEFS.items() if idef.purchaseable}
    NOT_PURCHASEABLES = {name for name, idef in _ITEM_DEFS.items() if not idef.purchaseable}

    # Derived price mapping kept for backward compatibility (tests & menu store)
    ITEMS = {name: idef.price for name, idef in _ITEM_DEFS.items()}

    safe_coins = 0  # what a respawn leaves of `coins` (run_started); part of a run, not of the save file

    def __init__(self, game):
        self.coin_list = []
        self.hearts: list = []
        self.game = game
        # Unified state fields persisted to JSON
        self.coins = 0
        self.gun = 0
        self.ammo = 0
        self.rifle = 0
        self.shield = 0
        self.moon_boots = 0
        self.coin_magnet = 0
        self.lucky_charm = 0
        self.super_star = 0
        self.start_token = 0
        self.ninja_stars = 0
        self.sword = 0
        self.grapple_hook = 0
        self.red_ninja = 0
        self.gold_ninja = 0
        self.platinum_ninja = 0
        self.diamond_ninja = 0
        self.assassin = 0
        self.berserker = 0
        self.kitsune = 0
        self.pilot = 0
        self.miner = 0
        self.climber = 0
        self.diver = 0
        self.nomad = 0
        self.astronaut = 0
        self.the_first = 0
        # Per-item upgrade levels (1..MAX_UPGRADE_LEVEL) for owned weapons & gear
        self.upgrades: Dict[str, int] = {}
        # Load persisted values
        self.load_collectables()

        # Coins are tracked solely via `self.coins`

    def run_started(self):
        """A new run of a level begins: the coins so far are safe from its deaths."""
        self.safe_coins = self.coins

    def respawned(self):
        """A respawn puts the level's coins and enemies back, so the coins they
        gave go back too: else dying over and over would pay for them again."""
        self.coins = self.safe_coins

    def earn(self, amount: int, comes_back: bool):
        """Coins for something in the level; they stay earned if a respawn does
        not bring it back."""
        self.coins += amount
        if not comes_back:
            self.safe_coins += amount

    def load_collectables_from_tilemap(self, tilemap):
        self.coin_list = []
        self.ammo_pickups = []

        coin_tiles = tilemap.extract([("coin", 0)], keep=False)
        for tile in coin_tiles:
            self.coin_list.append(Collectables(self.game, tile["pos"], self.game.assets["coin"]))

        ammo_tiles = tilemap.extract([("ammo", 0)], keep=False)
        for tile in ammo_tiles:
            self.ammo_pickups.append(Collectables(self.game, tile["pos"], self.game.assets["ammo"]))

        # Hearts come back with the level only on a new run, not on a respawn
        # (falls cost no life, so a heart that came back could be farmed):
        # the game keeps the ones taken this run (Game.hearts_taken)
        self.hearts = []
        taken: set = getattr(self.game, "hearts_taken", set())
        for tile in tilemap.extract([("heart", 0)], keep=False):
            if tuple(tile["pos"]) not in taken:
                self.hearts.append(Heart(tile["pos"], item_fx.image(HEART_IMAGE)))

    def update(self, player_rect):
        from scripts.world_feedback import CYAN, GOLD, emit_popup

        self._apply_coin_magnet(player_rect)
        for coin in self.coin_list[:]:
            if coin.update(player_rect):
                self.coin_list.remove(coin)
                self.earn(1, coin.comes_back)
                play_combo = getattr(self.game.audio, "play_combo", None)
                if callable(play_combo):
                    play_combo("coin", group="coin")
                else:
                    self.game.audio.play("coin")
                emit_popup(self.game, "+1", (coin.pos[0] + 8, coin.pos[1] + 2), GOLD)

        for ammo in self.ammo_pickups[:]:
            if ammo.update(player_rect):
                self.ammo_pickups.remove(ammo)
                self.ammo += 5
                self.game.audio.play("collect")
                emit_popup(self.game, "+5 AMMO", (ammo.pos[0] + 8, ammo.pos[1] + 2), CYAN)

        for heart in self.hearts[:]:
            if heart.update(player_rect):
                self.hearts.remove(heart)
                self.take_heart(heart)

    def take_heart(self, heart):
        """A life back, up to the lives the level started with (with the
        Lucky Charm one more); with full lives, HEART_COINS coins instead."""
        from scripts.constants import HEART_COINS
        from scripts.world_feedback import BIG_LIFE, GOLD, HEART_RED, emit_popup

        game = self.game
        player = game.player
        game.hearts_taken.add(tuple(heart.pos))
        life = player.lives < getattr(game, "start_lives", player.lives)
        if life:
            player.lives += 1
            emit_popup(game, "+1 LIFE", (heart.pos[0] + 8, heart.pos[1] + 2), HEART_RED, life=BIG_LIFE)
        else:
            self.earn(HEART_COINS, heart.comes_back)
            emit_popup(game, f"+{HEART_COINS}", (heart.pos[0] + 8, heart.pos[1] + 2), GOLD, life=BIG_LIFE)
        death_log.record_heart(game, player, life)
        game.audio.play("heart")

    def _magnet_stats(self) -> tuple[int, float]:
        """(radius_px, pull_speed) for Coin Magnet scaled by upgrade level."""
        from scripts.constants import MAGNET_PULL_SPEED, MAGNET_RADIUS

        lv = self.get_level("Coin Magnet")
        if lv >= 3:
            return (92, 2.7)
        if lv == 2:
            return (68, 2.2)
        return (MAGNET_RADIUS, MAGNET_PULL_SPEED)

    def _apply_coin_magnet(self, player_rect):
        """Pull nearby coins toward the player when Coin Magnet is active for this run."""
        player = getattr(self.game, "player", None) if self.game is not None else None
        if player is None:
            return
        if getattr(player, "_owned_gear", lambda: "None")() != "Coin Magnet":
            return
        radius, speed = self._magnet_stats()
        px, py = player_rect.centerx, player_rect.centery
        for coin in self.coin_list:
            cx = coin.pos[0] + coin.size[0] / 2
            cy = coin.pos[1] + coin.size[1] / 2
            dx, dy = px - cx, py - cy
            dist = (dx * dx + dy * dy) ** 0.5
            if 0 < dist <= radius:
                step = min(speed, dist)
                coin.pos[0] += dx / dist * step
                coin.pos[1] += dy / dist * step
                coin.rect.topleft = (coin.pos[0], coin.pos[1])

    def render(self, surf, offset=(0, 0)):
        get_size = getattr(surf, "get_size", None)
        if get_size is not None:
            ox, oy = offset[0], offset[1]
            sw, sh = get_size()
            min_x = ox - 24
            max_x = ox + sw + 8
            min_y = oy - 24
            max_y = oy + sh + 8
            for coin in self.coin_list:
                cx, cy = coin.pos[0], coin.pos[1]
                if min_x <= cx <= max_x and min_y <= cy <= max_y:
                    coin.render(surf, offset=offset)
            for heart in getattr(self, "hearts", []):
                hx, hy = heart.pos[0], heart.pos[1]
                if min_x <= hx <= max_x and min_y <= hy <= max_y:
                    heart.render(surf, offset=offset)
            return
        for coin in self.coin_list:
            coin.render(surf, offset=offset)
        for heart in getattr(self, "hearts", []):
            heart.render(surf, offset=offset)

    # Counters saved under their own name
    _COUNTERS = (
        "gun",
        "ammo",
        "rifle",
        "shield",
        "moon_boots",
        "coin_magnet",
        "lucky_charm",
        "super_star",
        "start_token",
        "ninja_stars",
        "sword",
        "grapple_hook",
        "red_ninja",
        "gold_ninja",
        "platinum_ninja",
        "diamond_ninja",
        "assassin",
        "berserker",
        "kitsune",
        "pilot",
        "miner",
        "climber",
        "diver",
        "nomad",
        "astronaut",
        "the_first",
    )

    def load_collectables(self):
        data = save_file.read(DATA_FILE)
        if data is None:
            return  # keep the defaults
        # Backward compatibility: coin_count -> coins, and the old spelling of berserker
        self.coins = save_file.number(data.get("coins", data.get("coin_count")))
        for name in self._COUNTERS:
            setattr(self, name, save_file.number(data.get(name)))
        if "berserker" not in data:
            self.berserker = save_file.number(data.get("berzerker"))
        raw_up = data.get("upgrades")
        if isinstance(raw_up, dict):
            self.upgrades = {
                k: max(1, min(MAX_UPGRADE_LEVEL, save_file.number(v, 1)))
                for k, v in raw_up.items()
                if k in UPGRADE_PERKS and isinstance(v, (int, float))
            }

    def save_collectables(self):
        counters = {name: getattr(self, name) for name in self._COUNTERS}
        save_file.write(DATA_FILE, {"coins": self.coins, **counters, "upgrades": dict(self.upgrades)})

    def is_purchaseable(self, item: str) -> bool:
        idef = self._ITEM_DEFS.get(item)
        return bool(idef and idef.purchaseable)

    def validate_item(self, item: str) -> bool:
        return item in self._ITEM_DEFS

    def get_item_def(self, item: str) -> Optional[ItemDef]:
        return self._ITEM_DEFS.get(item)

    def is_stackable(self, item: str) -> bool:
        return item in self.STACKABLE_ITEMS

    def get_level(self, item: str) -> int:
        """Current upgrade level (1..MAX_UPGRADE_LEVEL) for an owned upgradeable item, or 0 if unowned."""
        if item not in UPGRADE_PERKS:
            return 0
        if self.get_amount(item) <= 0:
            return 0
        return max(1, min(MAX_UPGRADE_LEVEL, int(self.upgrades.get(item, 1))))

    def upgrade_price(self, item: str) -> Optional[int]:
        """Cost to upgrade `item` to the next tier, or None if not eligible / already max."""
        if item not in UPGRADE_PERKS:
            return None
        lv = self.get_level(item)
        if lv <= 0 or lv >= MAX_UPGRADE_LEVEL:
            return None
        base = self.ITEMS.get(item, 0)
        mult = 0.8 if lv == 1 else 1.4
        return max(25, round(base * mult / 5) * 5)

    def upgrade_item(self, item: str) -> str:
        """Upgrade an owned weapon or gear item by one tier (up to MAX_UPGRADE_LEVEL)."""
        if item not in self._ITEM_DEFS:
            return "unknown item"
        if item not in UPGRADE_PERKS:
            return "not upgradeable"
        lv = self.get_level(item)
        if lv <= 0:
            return "not owned"
        if lv >= MAX_UPGRADE_LEVEL:
            return "max level"
        cost = self.upgrade_price(item)
        if cost is None or self.coins < cost:
            return "not enough coins"
        self.coins -= cost
        self.upgrades[item] = lv + 1
        self.save_collectables()
        return "success"

    def buy_collectable(self, item: str) -> str:
        idef = self.get_item_def(item)
        if not idef:
            return "unknown item"
        if not idef.purchaseable:
            return "not purchaseable"
        if not self.is_stackable(item) and getattr(self, idef.attr, 0) > 0:
            return "already owned"
        if self.coins < idef.price:
            return "not enough coins"
        current_val = getattr(self, idef.attr, 0)
        setattr(self, idef.attr, current_val + idef.increment)
        if item in UPGRADE_PERKS and item not in self.upgrades:
            self.upgrades[item] = 1
        self.coins -= idef.price
        self.save_collectables()
        return "success"

    def get_price(self, item: str) -> int:
        if item not in self.ITEMS:
            raise KeyError(f"Unknown item '{item}'")
        return self.ITEMS[item]

    def get_amount(self, item: str) -> int:
        if item in ("Default", "None"):
            return 1
        idef = self.get_item_def(item)
        if not idef:
            return 0
        if item in self.SKIN_INFO and self.SKIN_INFO[item].won and dev_unlock_skins():
            return 1
        return int(getattr(self, idef.attr, 0))

    # Ownership listing helpers
    def list_shown_skins(self) -> List[str]:
        """The skins the Armory lists: all that are for sale, and those that were won."""
        return [d.name for d in SKIN_DEFS if not d.won or self.get_amount(d.name) > 0]

    def list_owned_skins(self) -> List[str]:
        owned = ["Default"]
        for skin in self.SKINS:
            if skin == "Default":
                continue
            if self.get_amount(skin) > 0:
                owned.append(skin)
        return owned

    def list_owned_weapons(self) -> List[str]:
        owned = ["Default"]
        for w in self.WEAPONS:
            if w == "Default":
                continue
            if w in self._ITEM_DEFS:
                idef = self._ITEM_DEFS[w]
                if getattr(self, idef.attr, 0) > 0:
                    owned.append(w)
        return owned

    def list_owned_gear(self) -> List[str]:
        owned = ["None"]
        for g in self.GEAR:
            if g == "None":
                continue
            if g in self._ITEM_DEFS and self.get_amount(g) > 0:
                owned.append(g)
        return owned


def level_clear_bonus(
    level_id,
    *,
    no_death: bool = False,
    new_best: bool = False,
    cm: Optional[CollectableManager] = None,
    charm_level: Optional[int] = None,
) -> Dict[str, int]:
    """Compute coin bonus awarded on clearing a level.

    Scales by chapter so players earn meaningful shop progress every 1-2 levels,
    with skill bonuses for no-death clears, new best times, and upgraded Lucky Charm.
    The Lucky Charm tier comes from ``cm`` or, without one (a multiplayer
    server), from ``charm_level`` (0 = not owned).
    """
    from scripts.constants import (
        LEVEL_CLEAR_BASE_COINS,
        LEVEL_CLEAR_CHAPTER_BONUS,
        LEVEL_CLEAR_NEW_BEST_BONUS,
        LEVEL_CLEAR_NO_DEATH_BONUS,
    )
    from scripts.level_info import chapter_of

    try:
        ch = max(1, int(chapter_of(level_id) or 1))
    except Exception:
        ch = 1
    base = LEVEL_CLEAR_BASE_COINS + ch * LEVEL_CLEAR_CHAPTER_BONUS
    nd = LEVEL_CLEAR_NO_DEATH_BONUS if no_death else 0
    nb = LEVEL_CLEAR_NEW_BEST_BONUS if new_best else 0
    subtotal = base + nd + nb
    charm_bonus = 0
    lv = cm.get_level("Lucky Charm") if cm is not None else (charm_level or 0)
    if lv:
        if lv == 2:
            charm_bonus = round(subtotal * 0.15)
        elif lv >= 3:
            charm_bonus = round(subtotal * 0.30)
    return {
        "base": base,
        "no_death": nd,
        "new_best": nb,
        "charm_bonus": charm_bonus,
        "total": subtotal + charm_bonus,
    }
