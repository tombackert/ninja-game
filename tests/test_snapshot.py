import json

import pygame

from game import Game
from scripts.network.delta import apply_delta, compute_delta
from scripts.snapshot import SnapshotService
from scripts.rng_service import RNGService


def test_a_projectiles_range_survives_snapshot_json_and_delta():
    g = Game()
    g.load_level(0)
    g.enemies = []
    g.tilemap.tilemap = {}  # open air
    shot = g.projectiles.spawn(120, 100, 2.0, "enemy", max_range=50.0)
    before = SnapshotService.capture(g)
    for _ in range(10):
        g.projectiles.update(g.tilemap, [], [])
    after = SnapshotService.capture(g)

    applied = apply_delta(before, compute_delta(before, after))
    loaded = SnapshotService.deserialize(json.loads(json.dumps(SnapshotService.serialize(after))))
    for snap in (after, applied, loaded):
        assert (snap.projectiles[0].max_range, snap.projectiles[0].traveled) == (50.0, 20.0)
        SnapshotService.restore(g, snap)
        for left in range(14, -1, -1):  # 25 frames in all, 10 of them flown
            g.projectiles.update(g.tilemap, [], [])
            assert len(g.projectiles) == (left > 0)

    # A sword (Lv 2+) turns the shot around: a new range from here
    g.projectiles._projectiles = [shot]
    g.projectiles.reflect_in_rect(pygame.Rect(130, 90, 20, 20), max_range=240.0)
    reflected = apply_delta(after, compute_delta(after, SnapshotService.capture(g))).projectiles[0]
    assert (reflected.max_range, reflected.traveled) == (240.0, 0.0)


def test_snapshot_roundtrip():
    g = Game()
    g.load_level(0)

    # Setup initial state
    p = g.player
    p.pos = [100, 100]
    p.velocity = [1.5, -2.0]
    p.lives = 2
    g.cm.coins = 5

    # Spawn a projectile
    g.projectiles.spawn(120, 100, 3.0, "player")

    # Advance RNG
    rng = RNGService.get()
    rng.seed(42)
    rng.random()

    # CAPTURE
    snap = SnapshotService.capture(g)

    # MUTATE
    p.pos = [200, 200]
    p.velocity = [0, 0]
    p.lives = 1
    g.cm.coins = 10
    g.projectiles.clear()
    rng.random()  # mutate RNG

    # RESTORE
    SnapshotService.restore(g, snap)

    # VERIFY
    assert g.player.pos == [100, 100]
    assert g.player.velocity == [1.5, -2.0]
    assert g.player.lives == 2
    assert g.cm.coins == 5
    assert len(g.projectiles) == 1

    # Verify projectile details
    proj = next(iter(g.projectiles))
    assert proj["pos"] == [120, 100]
    assert proj["vel"][0] == 3.0

    # Verify RNG
    val = rng.random()
    rng.set_state(snap.rng_state)  # manually reset to check next val
    assert rng.random() == val
