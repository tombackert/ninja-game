import pygame
import pytest

from scripts.audio_service import AudioService
from scripts.settings import settings


@pytest.fixture(autouse=True, scope="module")
def pygame_init():
    pygame.init()
    yield
    pygame.quit()


class DummySound:
    def __init__(self):
        self.last_volume = None
        self.play_calls = 0

    def set_volume(self, v):
        self.last_volume = v

    def play(self, loops=0):
        self.play_calls += 1


@pytest.fixture
def patch_sounds(monkeypatch):
    dummy = DummySound()

    def fake_get_sound(path):
        return dummy

    from scripts import asset_manager

    monkeypatch.setattr(
        asset_manager.AssetManager,
        "get_sound",
        staticmethod(lambda p: fake_get_sound(p)),
    )
    # Recreate singleton to use patched method
    asset_manager.AssetManager._instance = None
    AudioService._instance = None
    svc = AudioService.get()
    return svc, dummy


def test_volume_application(patch_sounds):
    svc, dummy = patch_sounds
    settings.sound_volume = 0.5
    settings.music_volume = 0.3
    svc.apply_volumes()
    assert dummy.last_volume is not None


def test_play_calls(patch_sounds):
    svc, dummy = patch_sounds
    before = dummy.play_calls
    svc.play("jump")
    assert dummy.play_calls == before + 1


def test_audio_ducking(patch_sounds, monkeypatch):
    svc, _ = patch_sounds
    settings.music_volume = 1.0

    # Mock mixer.music.set_volume
    music_vols = []

    def fake_set_volume(v):
        music_vols.append(v)

    monkeypatch.setattr(pygame.mixer.music, "set_volume", fake_set_volume)

    # 1. Trigger ducking
    svc.trigger_ducking(intensity=0.2)
    # Check that update() applies the ducking immediately (linear interpolation downward)
    svc.update()

    assert len(music_vols) > 0
    # First update should lower volume from 1.0 towards 0.2
    assert music_vols[-1] < 1.0

    # 2. Simulate frames until recovery
    # We expect volume to go down, stay low, then recover?
    # Current implementation:
    #   if _duck_target < 1.0: lerp down
    #   if _duck_factor <= target: target = 1.0
    #   if _duck_factor < 1.0: lerp up

    # Reach bottom
    for _ in range(20):
        svc.update()

    lowest = min(music_vols)
    assert lowest <= 0.3  # Should reach near intensity target (0.2 + tolerance)

    # Recover
    for _ in range(20):
        svc.update()

    assert music_vols[-1] >= 0.95  # Should be back near 1.0


def test_every_sound_file_is_there_and_nothing_else():
    import os

    from scripts.audio_service import SFX_NAMES, TAKES, sfx_files

    files = sfx_files()
    assert len(files) == len(set(files))
    assert set(TAKES) <= set(SFX_NAMES)
    on_disk = {f[:-4] for f in os.listdir("data/sfx") if f.endswith(".wav")}
    assert on_disk == set(files)


def test_every_sound_has_its_reason_in_the_docs():
    import os

    from scripts.audio_service import SFX_NAMES

    with open("docs/sounds.md", encoding="utf-8") as f:
        rows = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in f if line.startswith("| `")]
    reasons = {row[0].split("`")[1]: row for row in rows if len(row) == 4}  # sound, when, why, made of
    assert all(all(row) for row in reasons.values())
    loops = {f[:-4] for folder in ("sfx", "music") for f in os.listdir(f"data/{folder}") if f.endswith(".ogg")}
    assert set(reasons) == set(SFX_NAMES) | {name for name in loops if not name.endswith("_underwater")} | {
        "ambience_underwater"
    }


def test_only_menu_sounds_load_at_the_start():
    from scripts import asset_manager
    from scripts.audio_service import MENU_SFX

    asset_manager.AssetManager._instance = None
    AudioService._instance = None
    try:
        svc = AudioService.get()
        assert set(svc._sfx) <= set(MENU_SFX)
        svc.preload_sfx("jump_2")  # one file at a time (asset_manager.schedule_menu_preload)
        if pygame.mixer.get_init():
            assert "jump_2" in svc._sfx and "jump" not in svc._sfx
    finally:
        asset_manager.AssetManager._instance = None
        AudioService._instance = None


def test_no_take_plays_twice_in_a_row(patch_sounds, monkeypatch):
    from scripts.audio_service import BASE_VOLUME, _base_volume, take_files

    svc, dummy = patch_sounds
    played = []
    monkeypatch.setattr(svc, "preload_sfx", lambda name: played.append(name) or dummy)
    for _ in range(60):
        svc.play("step_grass")
    assert set(played) == set(take_files("step_grass"))
    assert all(a != b for a, b in zip(played, played[1:], strict=False))
    # The takes and combo pitches go by the volume of their effect
    assert _base_volume("step_grass_3") == BASE_VOLUME["step_grass"]
    assert _base_volume("coin_c7") == BASE_VOLUME["coin"]


def test_a_combo_climbs_in_files_of_its_own(patch_sounds, monkeypatch):
    svc, dummy = patch_sounds
    played = []
    monkeypatch.setattr(svc, "preload_sfx", lambda name: played.append(name) or dummy)
    for _ in range(10):
        svc.play_combo("coin", group="coin")
    assert played == ["coin", *(f"coin_c{k}" for k in range(1, 8)), "coin_c7", "coin_c7"]


def test_stereo_ogg_music_and_ambience_assets_exist():
    import os

    from scripts.audio_service import (
        FINALE_MUSIC,
        MENU_MUSIC,
        UNDERWATER_AMBIENCE,
        WORLD_AMBIENCE,
        WORLD_MUSIC,
        underwater_track_for,
    )

    assert os.path.exists(MENU_MUSIC)
    assert os.path.exists(FINALE_MUSIC)
    assert underwater_track_for(FINALE_MUSIC) is not None
    for track in set(WORLD_MUSIC.values()):
        assert track.endswith(".ogg") and os.path.exists(track)
        uw = underwater_track_for(track)
        assert uw is not None and os.path.exists(uw)
    for amb in set(WORLD_AMBIENCE.values()) | {UNDERWATER_AMBIENCE}:
        assert os.path.exists(os.path.join("data", "sfx", f"{amb}.ogg"))


def test_underwater_crossfade_and_wall_slide_envelopes(patch_sounds):
    svc, _ = patch_sounds
    settings.music_volume = 0.8
    settings.sound_volume = 0.8

    assert svc._underwater_mix == 0.0
    svc.set_underwater(True)
    for _ in range(30):
        svc.update()
    assert svc._underwater_mix == pytest.approx(1.0)

    svc.set_underwater(False)
    for _ in range(25):
        svc.update()
    assert svc._underwater_mix == pytest.approx(0.0)

    assert svc._wall_slide_level == 0.0
    svc.set_wall_slide(True, speed=0.8)
    for _ in range(10):
        svc.update()
    assert svc._wall_slide_level == pytest.approx(0.8)

    svc.set_wall_slide(False)
    for _ in range(10):
        svc.update()
    assert svc._wall_slide_level == pytest.approx(0.0)


def test_underwater_ambience_decodes_once_and_ahead_of_the_first_dive(patch_sounds, monkeypatch):
    from scripts import audio_service

    svc, _ = patch_sounds
    submitted = []
    monkeypatch.setattr(audio_service._DECODER, "submit", lambda fn: submitted.append(fn))
    svc._ambience_uw_snd = None
    svc._ambience_uw_loading = False
    svc.preload_underwater_ambience()
    svc.preload_underwater_ambience()  # (already decoding)
    assert len(submitted) == 1
    submitted[0]()  # the decode runs (synchronously in the browser)
    svc.update()  # installs it; nothing plays above water
    assert svc._ambience_uw_snd is not None or not pygame.mixer.get_init()
    svc.preload_underwater_ambience()
    assert len(submitted) == 1


def test_combo_pitch_escalation_and_expiry(patch_sounds, monkeypatch):
    import scripts.audio_service as audio_mod

    svc, dummy = patch_sounds
    clock = {"t": 100.0}
    monkeypatch.setattr(audio_mod.time, "monotonic", lambda: clock["t"])

    steps = []
    for _ in range(4):
        steps.append(svc.play_combo("coin", group="coin"))
        clock["t"] += 0.25
    assert steps == [0, 1, 2, 3]

    # Kill combo is independent of coin combo
    assert svc.play_combo("hit", group="kill") == 0
    clock["t"] += 0.3
    assert svc.play_combo("hit", group="kill") == 1

    # After window expires, coin combo resets to 0
    clock["t"] += 3.0
    assert svc.play_combo("coin", group="coin") == 0

    # Manual reset works immediately
    assert svc.play_combo("coin", group="coin") == 1
    svc.reset_combo("coin")
    assert svc.play_combo("coin", group="coin") == 0


def test_surface_step_mapping():
    from scripts.audio_service import surface_step_sfx

    assert surface_step_sfx("grass") == "step_grass"
    assert surface_step_sfx("sand") == "step_sand"
    assert surface_step_sfx("stone") == "step_stone"
    assert surface_step_sfx("mars") == "step_sand"
    assert surface_step_sfx("reef") == "step_sand"
    assert surface_step_sfx("wreck") == "step_wood"
    assert surface_step_sfx(None) == "step_stone"


def test_footsteps_and_enemy_telegraph_hooks():
    from scripts.ai.behaviors import GUNNER_AIM_FRAMES
    from scripts.entities import RUN_CONTACTS, Enemy
    from scripts.state_manager import GameState

    state = GameState(level=1)
    g = state.game

    heard: list[str] = []

    class RecordingAudio:
        def play(self, name, loops=0, volume=1.0):
            heard.append(name)

        def play_combo(self, name, group=None, volume=1.0):
            heard.append(f"combo:{group or name}:{name}")
            return 0

        def reset_combo(self, group=None):
            pass

        def trigger_ducking(self, **kw):
            pass

        def set_underwater(self, *a, **kw):
            pass

        def set_wall_slide(self, *a, **kw):
            pass

        def update(self):
            pass

    g.audio = RecordingAudio()
    # Settle player on ground, then run to trigger surface-specific footsteps
    for _ in range(40):
        g.player.update(g.tilemap, (0, 0))
    heard.clear()
    at = []  # the pictures of the run in which a step was heard
    for _ in range(40):
        before = len(heard)
        g.player.update(g.tilemap, (1, 0))
        if len(heard) > before:
            assert heard[-1].startswith("step_")
            at.append(g.player.animation.frame / g.player.animation.img_duration)
    assert len(at) >= 2 and set(at) == set(RUN_CONTACTS)

    # Enemy pre-shot telegraph fires before gunner shoots
    heard.clear()
    gunner = Enemy(g, (g.player.pos[0] + 64, g.player.pos[1]), (8, 15), 999, kind="gunner")
    gunner.aim_timer = GUNNER_AIM_FRAMES
    gunner.awake = True
    # Ensure enemy has a straight sightline (not in safe zone)
    g.safe_zones = []
    for _ in range(GUNNER_AIM_FRAMES):
        gunner.update(g.tilemap, (0, 0))
    assert "enemy_telegraph" in heard
