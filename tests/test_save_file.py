"""Player files survive crashes while saving and damaged content (stress test, December 2026)."""

import json
import os

import pygame
import pytest

from scripts import collectableManager, save_file, timer, web_runtime
from scripts.collectableManager import CollectableManager
from scripts.settings import Settings
from scripts.states.levels import LevelsState

DAMAGED = {
    "empty": b"",
    "cut off": b'{"coins": 77',
    "list": b"[]",
    "null": b"null",
    "not utf-8": b"\xff\xfe\x00\x80",
    "deep": b"[" * 100_000,
}


@pytest.fixture
def path(tmp_path):
    return str(tmp_path / "data" / "save.json")


def put(path, content):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(content if isinstance(content, bytes) else json.dumps(content).encode())


class TestSaveFile:
    def test_roundtrip_leaves_no_temp_file(self, path):
        assert save_file.read(path) is None
        assert save_file.write(path, {"coins": 1})
        assert save_file.read(path) == {"coins": 1}
        assert sorted(os.listdir(os.path.dirname(path))) == ["save.json", "save.json.bak"]

    @pytest.mark.parametrize("name", DAMAGED)
    def test_damaged_file_is_restored_and_kept(self, path, name):
        save_file.write(path, {"coins": 777})
        put(path, DAMAGED[name])
        assert save_file.read(path) == {"coins": 777}
        assert json.load(open(path)) == {"coins": 777}
        assert open(path + ".damaged", "rb").read() == DAMAGED[name]

    def test_damaged_file_without_a_copy_is_set_aside(self, path):
        for n in range(8):
            put(path, b"%d {" % n)
            assert save_file.read(path) is None
            assert not os.path.exists(path)
        kept = [f for f in os.listdir(os.path.dirname(path)) if ".damaged" in f]
        assert len(kept) == save_file.MAX_DAMAGED
        assert open(path + ".damaged", "rb").read() == b"0 {"

    @pytest.mark.parametrize("step", ["fsync", "replace"])
    def test_crash_while_saving_keeps_the_old_file(self, path, monkeypatch, step):
        save_file.write(path, {"coins": 777})

        def crash(*args):
            raise OSError("disk full")

        monkeypatch.setattr(save_file.os, step, crash)
        assert not save_file.write(path, {"coins": 0})
        monkeypatch.undo()
        assert save_file.read(path) == {"coins": 777}

    def test_deleting_the_file_resets_it(self, path):
        save_file.write(path, {"coins": 777})
        os.remove(path)
        assert save_file.read(path) is None

    def test_browser_storage_gets_the_save_and_the_damaged_file(self, path, monkeypatch):
        synced = {}
        monkeypatch.setattr(web_runtime, "sync_web_file", lambda p, content: synced.update({p: content}) or True)
        save_file.write(path, {"coins": 1})
        assert json.loads(synced[path]) == {"coins": 1}
        put(path, b"{broken")
        save_file.read(path)
        assert synced[path + ".damaged"] == "{broken"
        assert json.loads(synced[path]) == {"coins": 1}


class TestCollectables:
    @pytest.fixture(autouse=True)
    def _file(self, path, monkeypatch):
        monkeypatch.setattr(collectableManager, "DATA_FILE", path)
        self.path = path

    @pytest.mark.parametrize("bad", ["many", None, [], {}, -5, float("nan"), float("inf")])
    def test_bad_coins_keep_the_items(self, bad):
        put(self.path, {"coins": bad, "gun": 1, "rifle": bad, "upgrades": {"Gun": 2, "Rifle": bad}})
        cm = CollectableManager(None)
        assert (cm.coins, cm.gun, cm.rifle, cm.get_level("Gun")) == (0, 1, 0, 2)

    def test_old_field_names(self):
        put(self.path, {"coin_count": 12, "berzerker": 1})
        cm = CollectableManager(None)
        assert (cm.coins, cm.berserker) == (12, 1)

    def test_every_field_is_saved_and_loaded(self):
        cm = CollectableManager(None)
        cm.coins = 1000
        for n, name in enumerate(cm._COUNTERS, start=1):
            setattr(cm, name, n)
        cm.upgrades = {"Gun": 3}
        cm.save_collectables()
        assert {**vars(CollectableManager(None))} == vars(cm)
        attrs = {idef.attr for idef in cm._ITEM_DEFS.values()}
        assert attrs == set(cm._COUNTERS)

    def test_coins_survive_a_cut_off_file(self):
        cm = CollectableManager(None)
        cm.coins = 777
        cm.save_collectables()
        put(self.path, open(self.path, "rb").read()[:20])
        assert CollectableManager(None).coins == 777


class TestSettings:
    @pytest.fixture(autouse=True)
    def _file(self, path, monkeypatch):
        monkeypatch.setattr(Settings, "SETTINGS_FILE", path)
        self.path = path

    @pytest.mark.parametrize(
        "field, bad",
        [
            ("music_volume", "loud"),
            ("music_volume", None),
            ("sound_volume", float("nan")),
            ("selected_level", 999),
            ("selected_level", "3"),
            ("selected_weapon", "Gun"),
            ("selected_skin", None),
            ("playable_levels", [1, 2]),
            ("key_bindings", []),
            ("key_bindings", {"GameState": []}),
            ("key_bindings", {"GameState": {"jump": "w", "dash": [None]}}),
            ("ghost_mode", ["best"]),
            ("camera_style", {}),
        ],
    )
    def test_bad_field_falls_back_and_the_rest_is_kept(self, field, bad):
        defaults = Settings()
        put(self.path, {"camera_zoom": "classic", "mp_mode": "coop", field: bad})
        s = Settings()
        assert getattr(s, field) == getattr(defaults, field)
        assert (s.camera_zoom, s.mp_mode) == ("classic", "coop")

    def test_good_binding_beside_a_bad_one_is_kept(self):
        put(self.path, {"key_bindings": {"GameState": {"jump": "w", "dash": [100]}, "MenuState": 3}})
        s = Settings()
        assert s.key_bindings["GameState"]["dash"][0] == 100
        assert s.key_bindings["GameState"]["jump"]

    def test_odd_level_keys_are_ignored(self):
        put(self.path, {"playable_levels": {"3": True, "²": True, "x": True, "9" * 5000: True}})
        assert Settings().playable_levels[3] is True


class TestBestTimes:
    @pytest.fixture(autouse=True)
    def _file(self, path, monkeypatch):
        pygame.font.init()  # Timer loads a font; another test may not have started pygame yet
        monkeypatch.setattr(timer, "BEST_TIMES_FILE", path)
        self.path = path

    def test_bad_entries_are_dropped(self):
        times = {"0": {"time": "fast"}, "1": {"time": 20000, "timestamp": "x"}, "2": 15000, "3": None, "4": [1]}
        put(self.path, times)
        assert timer.Timer(1).best_times == {"1": times["1"], "2": 15000}

    def test_menus_read_the_same_times(self):
        put(self.path, {"0": {"time": "fast"}, "1": {"time": 20000}, "2": 15000})
        assert LevelsState._load_best_times() == {"1": 20000, "2": 15000}
        put(self.path, [])
        assert LevelsState._load_best_times() == {}

    def test_failed_save_does_not_end_the_run(self, monkeypatch):
        t = timer.Timer(0)
        t.elapsed_time = 5000
        monkeypatch.setattr(save_file, "_replace", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
        t.update_best_time()
        assert t.best_time == 5000
