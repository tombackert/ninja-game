"""Tests for tools/release.py version bumping and release-readiness checks."""

from __future__ import annotations

from pathlib import Path

import pytest

from tools.release import bump_version, check_release, normalize_version


def _seed_repo(tmp_path: Path, version: str = "3.3.0") -> Path:
    (tmp_path / "packaging").mkdir()
    (tmp_path / "docs" / "release-notes").mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text(
        f'[project]\nname = "ninja-game"\nversion = "{version}"\n', encoding="utf-8"
    )
    (tmp_path / "packaging" / "ninja-game.spec").write_text(
        f'VERSION = os.environ.get("NINJA_GAME_VERSION", "{version}")\n', encoding="utf-8"
    )
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "version.py").write_text(f'VERSION = "{version}"\n', encoding="utf-8")
    (tmp_path / "README.md").write_text(f"```bibtex\n  version = {{{version}}}\n```\n", encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text("# Changelog\n\n## [Unreleased]\n", encoding="utf-8")
    return tmp_path


def test_normalize_version() -> None:
    assert normalize_version("3.4.0") == "3.4.0"
    assert normalize_version("v3.4.0") == "3.4.0"
    with pytest.raises(ValueError):
        normalize_version("3.4")


def test_bump_and_check_release(tmp_path: Path) -> None:
    root = _seed_repo(tmp_path, "3.3.0")

    changed = bump_version(root, "3.4.0")
    assert changed == ["pyproject.toml", "packaging/ninja-game.spec", "scripts/version.py", "README.md"]
    assert bump_version(root, "3.4.0") == []

    # Missing release notes and changelog entry are flagged
    errors = check_release(root, "3.4.0", allow_dirty=True)
    assert any("docs/release-notes/v3.4.0.md" in e for e in errors)
    assert any("CHANGELOG.md" in e for e in errors)

    # Notes without any section are flagged
    notes = root / "docs" / "release-notes" / "v3.4.0.md"
    notes.write_text("## What's new in 3.4.0\n\nNew features and fixes.\n", encoding="utf-8")
    (root / "CHANGELOG.md").write_text(
        "# Changelog\n\n## [v3.4.0](docs/release-notes/v3.4.0.md) — 2026-12-09\n", encoding="utf-8"
    )
    errors = check_release(root, "3.4.0", allow_dirty=True)
    assert errors and "needs at least one section" in errors[0]

    # Once both are present and well formed, check passes cleanly
    notes.write_text(
        "## What's new in 3.4.0\n\nNew features and fixes.\n\n### New\n\n#### Browser\n\n- Plays in the browser.\n",
        encoding="utf-8",
    )
    assert check_release(root, "3.4.0", allow_dirty=True) == []
