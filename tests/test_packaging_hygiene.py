"""Packaging and asset hygiene checks for desktop builds and data/."""

from __future__ import annotations

from pathlib import Path

from scripts.level_info import campaign_order

ROOT = Path(__file__).resolve().parent.parent


def _load_desktop_collector():
    spec_txt = (ROOT / "packaging" / "ninja-game.spec").read_text(encoding="utf-8")
    ns: dict = {"Path": Path}
    start = spec_txt.index("EXCLUDED_DATA =")
    end = spec_txt.index("datas = _collect_data_entries")
    exec(spec_txt[start:end], ns)
    return ns["_collect_data_entries"]


def test_desktop_spec_excludes_dev_and_legacy_bloat() -> None:
    collect = _load_desktop_collector()
    entries = collect(ROOT / "data")
    names = {Path(src).name for src, _dst in entries}
    dst_paths = {f"{dst}/{Path(src).name}" for src, dst in entries}

    # Dev / legacy assets must never enter the desktop bundle
    for forbidden in (
        "music.wav",
        "music_0.wav",
        "ambience.wav",
        "route_combat_generalist.npz",
        "shadow_duel_v1.npz",
        "shadow_duel_v2.npz",
        "calibration.json",
        "scratch.json",
        ".DS_Store",
    ):
        assert forbidden not in names, f"Unexpected dev/legacy file in desktop bundle: {forbidden}"

    # Every map of the campaign, both Shadow Duel runtime models, and stereo+underwater music remain
    map_entries = [p for p in dst_paths if p.startswith("data/maps/") and p.endswith(".json")]
    assert len(map_entries) == len(campaign_order())
    assert "data/models/shadow_duel_apprentice.npz" in dst_paths
    assert "data/models/shadow_duel_v3.npz" in dst_paths
    assert "data/music/music_sky.ogg" in dst_paths
    assert "data/music/music_sky_underwater.ogg" in dst_paths
