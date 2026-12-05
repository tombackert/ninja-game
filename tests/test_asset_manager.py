import pygame
import pytest

from scripts.asset_manager import AssetManager, LazyAssetMap, schedule_menu_preload


@pytest.fixture(scope="module", autouse=True)
def pygame_init():
    pygame.init()
    yield
    pygame.quit()


def test_image_caching():
    am = AssetManager.get()
    img1 = am.get_image("background-big.png")
    img2 = am.get_image("background-big.png")
    assert img1 is img2, "Expected same cached surface instance"


def test_animation_instances_share_frames_not_state():
    am = AssetManager.get()
    anim1 = am.get_animation("entities/player/default/idle", img_dur=6)
    anim2 = am.get_animation("entities/player/default/idle", img_dur=6)
    # Should not be same Animation wrapper
    assert anim1 is not anim2
    # Underlying frame list objects identical (shared cache)
    assert anim1.images is anim2.images
    # Advance one animation; frame counters diverge
    before1, before2 = anim1.frame, anim2.frame
    anim1.update()
    assert anim1.frame != before1 or anim1.frame == 0  # moved or looped
    assert anim2.frame == before2  # untouched


def test_lazy_asset_map_loads_on_demand_and_preserves_dict_interface():
    calls = []

    def make_loader(name):
        def _load():
            calls.append(name)
            return f"value:{name}"

        return _load

    assets = LazyAssetMap({"a": make_loader("a"), "b": make_loader("b")})
    assert isinstance(assets, dict)
    assert "a" in assets and "b" in assets and "c" not in assets
    assert len(assets) == 2
    assert set(assets.keys()) == {"a", "b"}
    assert calls == [], "Membership/keys/len must not trigger lazy loaders"

    assert assets["a"] == "value:a"
    assert assets["a"] == "value:a"
    assert calls == ["a"], "Loader should run exactly once and cache result"
    assert assets.get("missing", "fallback") == "fallback"
    assert assets.get("b") == "value:b"
    assert calls == ["a", "b"]


def test_preload_queue_deduplicates_and_runs_incrementally():
    am = AssetManager()
    order = []
    am.enqueue_preload("k1", lambda: order.append("k1"))
    am.enqueue_preload("k1", lambda: order.append("k1-dup"))
    am.enqueue_preload("k2", lambda: order.append("k2"))
    am.enqueue_preload("k3", lambda: order.append("k3"))

    assert am.preload_pending() == 3
    ran = am.preload_step(budget_ms=0.0)  # runs at least 1 task even at 0 ms budget
    assert ran == 1
    assert order == ["k1"]
    assert am.preload_pending() == 2

    ran_rest = am.preload_step(budget_ms=100.0)
    assert ran_rest == 2
    assert order == ["k1", "k2", "k3"]
    assert am.preload_pending() == 0

    # Re-enqueueing a completed key is a no-op
    am.enqueue_preload("k1", lambda: order.append("k1-again"))
    assert am.preload_pending() == 0


def test_game_assets_lazy_skips_unused_skins(monkeypatch):
    from game import Game
    from scripts.settings import settings

    if pygame.display.get_surface() is None:
        pygame.display.set_mode((320, 180))
    monkeypatch.setattr(settings, "selected_skin", 0)
    AssetManager._instance = None
    try:
        g = Game(fullscreen=False, level=0)
        am = AssetManager.get()
        assert "player/kitsune/idle" in g.assets
        assert "player/oni/run" in g.assets
        loaded_paths = list(am._images.keys())
        assert not any("kitsune" in p or "oni" in p for p in loaded_paths)
        # Accessing an unequipped skin loads it on demand
        anim = g.assets["player/kitsune/idle"]
        assert len(anim.images) > 0
        assert any("kitsune" in p for p in am._images)
    finally:
        AssetManager._instance = None


def test_menu_preload_does_not_touch_rng_or_entity_ids():
    from scripts.entity_id import EntityIDGenerator
    from scripts.rng_service import RNGService

    if pygame.display.get_surface() is None:
        pygame.display.set_mode((320, 180))
    rng, ids = RNGService.get(), EntityIDGenerator.get()
    rng.seed(4242)
    ids.reset(99)
    before = (rng.get_state(), ids.get_state())

    AssetManager._instance = None
    try:
        schedule_menu_preload(level=0, skin_index=0, weapon_index=0, gear_index=0)
        am = AssetManager.get()
        assert am.preload_pending() > 0
        while am.preload_pending() > 0:
            am.preload_step(budget_ms=50.0)
        assert (rng.get_state(), ids.get_state()) == before
    finally:
        AssetManager._instance = None
