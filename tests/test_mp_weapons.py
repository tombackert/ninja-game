"""Multiplayer weapons as in the campaign: everybody starts bare-handed and
finds weapons and gear in the Mystery Item Blocks (run powerups, lost on
hit). Every player has their own blocks and rolls from their own Armory
(scripts/weapons/armory.py, PlayerItemBlocks in scripts/item_blocks.py)."""

from __future__ import annotations

import os

import pygame
import pytest

os.environ["NINJA_GAME_TESTING"] = "1"

from scripts.collectableManager import CollectableManager  # noqa: E402
from scripts.constants import GUN_PICKUP_AMMO, STAR_PICKUP_COUNT  # noqa: E402
from scripts.entities import Enemy  # noqa: E402
from scripts.item_blocks import ITEM_BLOCK, VARIANT_SPENT, ItemBlockSystem, choose_drop  # noqa: E402
from scripts.multiplayer_state import _knocked_out  # noqa: E402
from scripts.network.delta import apply_delta, compute_delta  # noqa: E402
from scripts.network.headless_game import MODE_COOP, HeadlessGame  # noqa: E402
from scripts.settings import settings  # noqa: E402
from scripts.snapshot import SnapshotService  # noqa: E402
from scripts.weapons.armory import Armory, brought_armory  # noqa: E402


@pytest.fixture(autouse=True)
def init_pygame():
    pygame.init()
    yield


@pytest.fixture()
def focus():
    old = (settings.selected_weapon, settings.selected_gear)

    def select(weapon: str = "Default", gear: str = "None") -> None:
        settings.selected_weapon = CollectableManager.WEAPONS.index(weapon)
        settings.selected_gear = CollectableManager.GEAR.index(gear)

    yield select
    settings.selected_weapon, settings.selected_gear = old


class _Save:
    """A saved game's ownership and upgrade levels (CollectableManager API)."""

    def __init__(self, **levels: int) -> None:
        self.levels = {name.replace("_", " "): lv for name, lv in levels.items()}

    def get_amount(self, name: str) -> int:
        return 1 if name in self.levels else 0

    def get_level(self, name: str) -> int:
        return self.levels.get(name, 0)


def _game(*weapons: str, level: int = 0, mode: str = "race") -> HeadlessGame:
    """Players holding `weapons` as if they had just found them in a block."""
    hg = HeadlessGame(level=level, mode=mode)
    hg.collectables = {}
    hg.enemies = []
    for i, weapon in enumerate(weapons, start=1):
        p = hg.add_player(i)
        if weapon != "Default":
            p.grant_run_weapon(weapon)
        p.shoot_cooldown = 0
        p.pos = [100.0 + 40 * i, p.pos[1]]
    return hg


def _block_game(*armories: Armory) -> HeadlessGame:
    """Level 5 (it has Mystery Blocks) without enemies, one player per Armory."""
    hg = HeadlessGame(level=5)
    hg.enemies = []
    hg.collectables = {}
    for i, armory in enumerate(armories, start=1):
        hg.add_player(i, armory=armory)
    return hg


def _bonk(hg: HeadlessGame, players, block) -> None:
    """Jump `players` head first into the Item Block at tile `block`."""
    tx, ty = block
    for p in players:
        p.pos = [tx * 16 + 4.0, (ty + 1) * 16 + 2.0]
        p.velocity = [0, -3]
    hg.simulate_tick()


def _grab(hg: HeadlessGame, player, pickup) -> None:
    """Hold `player` on `pickup` until it can be grabbed."""
    for _ in range(40):
        player.pos = [pickup.pos[0] - 4, pickup.pos[1] - 7]
        player.velocity = [0, 0]
        hg.simulate_tick()
        if pickup.collected:
            return


# --- What a player brings ----------------------------------------------------------------


def test_a_player_brings_their_unlocks_levels_and_focus(focus):
    focus("Rifle", "Lucky Charm")
    armory = brought_armory(_Save(Rifle=2, Sword=1, Lucky_Charm=1))
    assert armory.levels == {"Rifle": 2, "Sword": 1, "Lucky Charm": 1}
    assert (armory.focus_weapon, armory.focus_gear) == ("Rifle", "Lucky Charm")
    assert armory.lucky_charm and armory.level("Rifle") == 2 and armory.level("Gun") == 1


def test_an_untrusted_armory_payload_is_cleaned():
    armory = Armory.from_payload({"levels": {"Gun": 9, "Rocket": 3, "Sword": "x", "Rifle": 0}, "weapon": "Rocket"})
    assert armory.levels == {"Gun": 3}
    assert armory.focus_weapon == "Default" and armory.focus_gear == "None"
    assert Armory.from_payload("garbage").levels == {}
    roundtrip = Armory.from_payload(Armory({"Sword": 2}, "Sword", "Shield").to_payload())
    assert (roundtrip.levels, roundtrip.focus_weapon, roundtrip.focus_gear) == ({"Sword": 2}, "Sword", "Shield")


def test_everybody_starts_bare_handed():
    hg = _block_game(Armory({"Gun": 3, "Shield": 1}, "Gun", "Shield"), Armory())
    for p in hg.players:
        assert (p.run_weapon, p.run_ammo, p.run_gear, p.run_shield, p.star_timer) == ("Default", 0, "None", 0, 0)
        assert not hg.player_shoot(p)
    assert len(hg.projectiles) == 0


def test_a_worn_lucky_charm_gives_a_life_and_the_charm():
    hg = _block_game(Armory({"Lucky Charm": 1}, "Default", "Lucky Charm"), Armory({"Lucky Charm": 1}))
    charm, unfocused = hg.players
    assert charm.lives == HeadlessGame.MP_START_LIVES + 1 and charm.run_gear == "Lucky Charm"
    assert unfocused.lives == HeadlessGame.MP_START_LIVES and unfocused.run_gear == "None"


# --- The server fires the weapon a player found -------------------------------------------


def test_the_gun_shoots_its_pickup_ammo_with_the_players_id():
    hg = _game("Gun")
    p = hg.players[0]
    assert p.run_ammo == GUN_PICKUP_AMMO
    assert hg.player_shoot(p)
    (proj,) = list(hg.projectiles)
    assert proj["owner_id"] == p.id
    assert p.run_ammo == GUN_PICKUP_AMMO - 1


def test_pickup_ammo_follows_the_players_upgrade_level():
    hg = _game("Default")
    p = hg.players[0]
    p.armory = Armory({"Gun": 2})
    assert p.grant_run_weapon("Gun") == GUN_PICKUP_AMMO + 2


def test_the_rifle_costs_one_shot_as_in_the_campaign():
    hg = _game("Rifle")
    p = hg.players[0]
    ammo = p.run_ammo
    assert hg.player_shoot(p)
    assert p.run_ammo == ammo - 1


def test_stars_are_thrown_from_the_pickup():
    hg = _game("Ninja Stars")
    p = hg.players[0]
    assert hg.player_shoot(p)
    (proj,) = list(hg.projectiles)
    assert proj["kind"] == "star" and proj["owner_id"] == p.id
    assert p.run_ammo == STAR_PICKUP_COUNT - 1


def test_a_weapon_shot_empty_is_gone():
    hg = _game("Gun")
    p = hg.players[0]
    p.run_ammo = 1
    assert hg.player_shoot(p)
    assert p.run_weapon == "Default" and p.run_ammo == 0


def test_weapons_do_not_follow_the_hosts_settings(focus):
    focus("Gun")
    hg = _game("Sword")
    assert hg.player_shoot(hg.players[0])
    assert len(hg.projectiles) == 0  # slashed, not shot


def test_the_sword_kills_enemies_and_hits_players_in_reach():
    hg = _game("Sword", "Default")
    a, b = hg.players
    b.pos = [a.pos[0] + 10, a.pos[1]]
    a.flip = False
    e = Enemy(hg, (a.pos[0] + 6, a.pos[1]), (8, 15), 999, kind="patrol")
    hg.enemies = [e]
    lives = b.lives
    assert hg.player_shoot(a)
    assert e not in hg.enemies and a.mp_coins == 1
    assert b.lives == lives - 1


def test_a_hit_knocks_the_powerup_off_instead_of_a_life():
    """The Mario rule of the campaign: a held powerup takes the hit."""
    hg = _game("Sword", "Gun")
    a, b = hg.players
    b.pos = [a.pos[0] + 10, a.pos[1]]
    a.flip = False
    lives = b.lives
    assert hg.player_shoot(a)
    assert b.lives == lives and b.run_weapon == "Default" and b.run_ammo == 0


def test_co_op_has_no_friendly_fire_with_found_weapons():
    hg = _game("Sword", "Gun", mode=MODE_COOP)
    a, b = hg.players
    b.pos = [a.pos[0] + 10, a.pos[1]]
    a.flip = False
    assert hg.player_shoot(a)
    assert b.run_weapon == "Gun" and b.lives == HeadlessGame.MP_START_LIVES


def test_the_grapple_hooks_into_a_wall():
    hg = _game("Grapple Hook")
    p = hg.players[0]
    weapon_hits = []
    for flip in (False, True):
        p.flip = flip
        p.shoot_cooldown = 0
        p.grapple_point = None
        hg.player_shoot(p)
        weapon_hits.append(p.grapple_point)
    # level 0 has a wall within reach on at least one side of the spawn
    assert any(point is not None for point in weapon_hits)


# --- Every player has their own Item Blocks -------------------------------------------------


def test_level_5_has_mystery_blocks():
    assert len(_block_game().item_blocks.blocks) >= 1


def test_the_drop_comes_from_the_openers_own_armory():
    """Players need not share unlocks: each rolls from their own pool."""
    hg = _block_game(Armory(), Armory(dict.fromkeys(("Gun", "Rifle", "Sword", "Grapple Hook"), 1), "Gun"))
    bare, armed = hg.players
    block = sorted(hg.item_blocks.blocks)[0]
    base = {choose_drop(block, seq, bare, hg) for seq in range(1, 80)}
    rich = {choose_drop(block, seq, armed, hg) for seq in range(1, 80)}
    assert base == {"Ninja Stars", "Shield"}  # what drops with no unlocks at all
    assert {"Gun", "Rifle", "Sword", "Grapple Hook"} <= rich


def test_each_player_opens_each_block_for_themselves():
    hg = _block_game(Armory(), Armory())
    a, b = hg.players
    block = sorted(hg.item_blocks.blocks)[0]
    _bonk(hg, [a], block)
    assert hg.item_blocks.opened_by(a.id) == [list(block)]
    assert hg.item_blocks.opened_by(b.id) == []  # still closed for B
    _bonk(hg, [b], block)
    assert hg.item_blocks.opened_by(b.id) == [list(block)]
    assert len(hg.item_blocks.pickups_of(a.id)) == len(hg.item_blocks.pickups_of(b.id)) == 1
    _bonk(hg, [a], block)  # opened once per player
    assert len(hg.item_blocks.pickups_of(a.id)) == 1


def test_only_the_opener_can_grab_their_pickup():
    hg = _block_game(Armory(), Armory())
    a, b = hg.players
    block = sorted(hg.item_blocks.blocks)[0]
    _bonk(hg, [a], block)
    (pickup,) = hg.item_blocks.pickups[a.id]
    _grab(hg, b, pickup)
    assert not pickup.collected and hg.item_blocks.pickups_of(a.id)
    assert (b.run_weapon, b.run_gear, b.run_shield) == ("Default", "None", 0)
    _grab(hg, a, pickup)
    assert pickup.collected and not hg.item_blocks.pickups_of(a.id)
    assert (a.run_weapon, a.run_gear, a.run_shield) != ("Default", "None", 0)


def test_a_respawn_closes_the_own_blocks_and_takes_the_powerups():
    """As a respawn in the campaign restores the level."""
    hg = _block_game(Armory(), Armory())
    a, b = hg.players
    block = sorted(hg.item_blocks.blocks)[0]
    _bonk(hg, [a, b], block)
    a.grant_run_weapon("Gun")
    hg._respawn(a, lose_life=True)
    assert hg.item_blocks.opened_by(a.id) == [] and hg.item_blocks.pickups_of(a.id) == []
    assert a.run_weapon == "Default" and a.lives == HeadlessGame.MP_START_LIVES - 1
    assert hg.item_blocks.opened_by(b.id) == [list(block)]  # B keeps theirs


def test_a_new_round_closes_every_block_and_clears_powerups():
    hg = HeadlessGame(level=5, countdown_ticks=0, host_controlled=True)
    hg.enemies = []
    a = hg.add_player(1)
    block = sorted(hg.item_blocks.blocks)[0]
    hg.phase = "playing"
    _bonk(hg, [a], block)
    a.grant_run_weapon("Sword")
    a.grant_super_star()
    hg.phase = "lobby"
    assert hg.start_round()
    assert hg.item_blocks.opened_by(a.id) == []
    assert (a.run_weapon, a.star_timer) == ("Default", 0)


def test_a_heart_drops_only_for_an_injured_player_and_once():
    hg = _block_game(Armory())
    p = hg.players[0]
    block = sorted(hg.item_blocks.blocks)[0]
    p.lives = 1
    drops = {choose_drop(block, seq, p, hg) for seq in range(1, 60)}
    assert "Heart" in drops
    assert "Heart" not in {choose_drop(block, seq, p, hg, heart_ok=False) for seq in range(1, 60)}
    p.lives = HeadlessGame.MP_START_LIVES
    assert "Heart" not in {choose_drop(block, seq, p, hg) for seq in range(1, 60)}


def test_a_leaving_player_takes_their_blocks_along():
    hg = _block_game(Armory(), Armory())
    a, _ = hg.players
    _bonk(hg, [a], sorted(hg.item_blocks.blocks)[0])
    hg.remove_player(a.id)
    assert hg.item_blocks.opened_by(a.id) == [] and a.id not in hg.item_blocks.pickups


def test_the_start_weapon_tool_option_arms_everybody():
    hg = HeadlessGame(level=0, start_weapon="Gun")
    p = hg.add_player(1)
    assert p.run_weapon == "Gun" and p.run_ammo == GUN_PICKUP_AMMO


# --- Clients learn who holds what --------------------------------------------------------


def test_snapshots_carry_the_weapon_and_the_grapple():
    hg = _game("Grapple Hook", "Default")
    before = SnapshotService.capture(hg, include_rng=False)
    hg.players[0].grapple_point = [10.0, 20.0]
    hg.players[0].grapple_frames = 3
    after = SnapshotService.capture(hg, include_rng=False)
    assert [p.weapon for p in after.players] == ["Grapple Hook", ""]
    rebuilt = apply_delta(before, compute_delta(before, after))
    assert rebuilt.players[0].grapple_point == [10.0, 20.0]
    assert rebuilt.players[0].grapple_frames == 3
    assert rebuilt.players[0].weapon == "Grapple Hook"


def test_snapshots_carry_powerups_and_each_players_own_blocks():
    hg = _block_game(Armory(), Armory())
    a, b = hg.players
    before = SnapshotService.capture(hg, include_rng=False, network=True)
    _bonk(hg, [a], sorted(hg.item_blocks.blocks)[0])
    a.grant_run_weapon("Rifle")
    a.grant_run_gear("Shield")
    a.grant_super_star()
    after = SnapshotService.capture(hg, include_rng=False, network=True)
    rebuilt = apply_delta(before, compute_delta(before, after))
    pa, pb = sorted(rebuilt.players, key=lambda s: s.id)
    assert (pa.weapon, pa.ammo, pa.shield_charges) == ("Rifle", a.run_ammo, 1)
    assert pa.star_timer == a.star_timer > 0
    assert pa.blocks == hg.item_blocks.opened_by(a.id) and len(pa.pickups) == 1
    assert (pb.blocks, pb.pickups, pb.weapon) == ([], [], "")


def test_a_snapshot_survives_the_wire_codec():
    from scripts.network.codec import decode_packet, encode_packet
    from scripts.network.messages import Message

    hg = _block_game(Armory(), Armory())
    _bonk(hg, [hg.players[0]], sorted(hg.item_blocks.blocks)[0])
    hg.players[0].grant_super_star()
    data = SnapshotService.serialize(SnapshotService.capture(hg, include_rng=False, network=True))
    decoded = decode_packet(encode_packet(1, 0, 0, 0.0, Message(type="snapshot", payload={"data": data})))
    assert decoded is not None
    assert decoded[4].payload["data"]["players"] == data["players"]


# --- The client draws only its own blocks -------------------------------------------------


def test_the_client_shows_its_own_opened_blocks_and_pickups():
    hg = _block_game()
    shown = ItemBlockSystem(hg.tilemap)
    block = sorted(hg.item_blocks.blocks)[0]
    assert shown.show_opened({block}) == [block]
    entry = shown.blocks[f"{block[0]};{block[1]}"]
    assert entry["spent"] and entry["tile"]["variant"] == VARIANT_SPENT and entry["bump"] > 0
    assert entry["tile"]["type"] == ITEM_BLOCK
    shown.show_pickups([[block[0], block[1], "Gun"]])
    (pickup,) = shown.pickups
    shown.animate()
    assert pickup.kind == "Gun" and pickup.age == 1 and not pickup.collected
    shown.show_pickups([[block[0], block[1], "Gun"]])
    assert shown.pickups == [pickup]  # the same pickup keeps rising
    assert shown.show_opened(set()) == [] and not entry["spent"]  # a respawn closes it again
    shown.show_pickups([])
    assert shown.pickups == []


def test_a_knocked_off_powerup_is_told_from_a_shot_empty_weapon_and_a_respawn():
    held = ("Gun", 5, "None", 0, 0, 3)
    assert _knocked_out(held, ("Default", 0, "None", 0, 0, 3))
    assert not _knocked_out(("Gun", 1, "None", 0, 0, 3), ("Default", 0, "None", 0, 0, 3))  # shot empty
    assert not _knocked_out(held, ("Default", 0, "None", 0, 0, 2))  # fell: respawn
    assert _knocked_out(("Default", 0, "Moon Boots", 0, 0, 3), ("Default", 0, "None", 0, 0, 3))
