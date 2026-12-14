#!/usr/bin/env python3
"""Release version synchronization and pre-tag verification helper.

Usage:
    python tools/release.py --bump 3.4.0         # sync version in pyproject.toml, spec, scripts/version.py, README
    python tools/release.py --check 3.4.0        # verify version, notes, changelog, clean git tree
    python tools/release.py --check 3.4.0 --allow-dirty
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.changelog_page import validate_notes  # noqa: E402

SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")

VERSION_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        "pyproject.toml",
        re.compile(r'^(version\s*=\s*")(\d+\.\d+\.\d+)(")$', re.MULTILINE),
        r"\g<1>{version}\g<3>",
    ),
    (
        "packaging/ninja-game.spec",
        re.compile(r'^(VERSION\s*=\s*os\.environ\.get\("NINJA_GAME_VERSION",\s*")(\d+\.\d+\.\d+)("\))$', re.MULTILINE),
        r"\g<1>{version}\g<3>",
    ),
    (
        "scripts/version.py",
        re.compile(r'^(VERSION\s*=\s*")(\d+\.\d+\.\d+)(")$', re.MULTILINE),
        r"\g<1>{version}\g<3>",
    ),
    (
        "README.md",
        re.compile(r"^(\s*version\s*=\s*\{)(\d+\.\d+\.\d+)(\})$", re.MULTILINE),
        r"\g<1>{version}\g<3>",
    ),
)


def normalize_version(raw: str) -> str:
    """Strip an optional leading ``v`` and validate ``MAJOR.MINOR.PATCH``."""
    version = raw.strip().lstrip("v")
    if not SEMVER_RE.match(version):
        raise ValueError(f"Expected semantic version X.Y.Z (e.g. 3.4.0), got: {raw!r}")
    return version


def bump_version(root: Path, version: str) -> list[str]:
    """Update all declared version strings under ``root`` to ``version``."""
    changed: list[str] = []
    for rel, pattern, repl_tmpl in VERSION_PATTERNS:
        path = root / rel
        if not path.is_file():
            raise FileNotFoundError(f"Missing version file: {rel}")
        text = path.read_text(encoding="utf-8")
        new_text, count = pattern.subn(repl_tmpl.format(version=version), text, count=1)
        if count != 1:
            raise ValueError(f"Could not locate version declaration in {rel}")
        if new_text != text:
            path.write_text(new_text, encoding="utf-8")
            changed.append(rel)
    return changed


def check_release(root: Path, version: str, *, allow_dirty: bool = False) -> list[str]:
    """Return a list of release-readiness errors (empty list means ready)."""
    errors: list[str] = []
    tag = f"v{version}"

    for rel, pattern, _ in VERSION_PATTERNS:
        path = root / rel
        if not path.is_file():
            errors.append(f"Missing file: {rel}")
            continue
        match = pattern.search(path.read_text(encoding="utf-8"))
        if not match:
            errors.append(f"Version declaration not found in {rel}")
        elif match.group(2) != version:
            errors.append(f"{rel} has version {match.group(2)}, expected {version}")

    notes = root / "docs" / "release-notes" / f"{tag}.md"
    if not notes.is_file():
        errors.append(f"Missing release notes file: docs/release-notes/{tag}.md")
    elif len(notes.read_text(encoding="utf-8").strip()) < 20:
        errors.append(f"Release notes file looks empty: docs/release-notes/{tag}.md")
    else:
        for err in validate_notes(notes.read_text(encoding="utf-8")):
            errors.append(f"docs/release-notes/{tag}.md: {err}")

    changelog = root / "CHANGELOG.md"
    if not changelog.is_file():
        errors.append("Missing CHANGELOG.md at repo root")
    else:
        cl_text = changelog.read_text(encoding="utf-8")
        if f"## [{tag}]" not in cl_text:
            errors.append(f"CHANGELOG.md has no section heading for [{tag}]")

    if not allow_dirty and (root / ".git").exists():
        res = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            errors.append("Working tree has uncommitted changes (commit first or pass --allow-dirty)")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bump or verify Ninja Game release metadata")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--bump", metavar="X.Y.Z", help="Update version declarations to X.Y.Z")
    group.add_argument("--check", metavar="X.Y.Z", help="Verify release readiness for X.Y.Z")
    parser.add_argument(
        "--allow-dirty",
        action="store_true",
        help="Skip the clean git working tree check during --check",
    )
    args = parser.parse_args(argv)

    try:
        if args.bump:
            version = normalize_version(args.bump)
            changed = bump_version(ROOT, version)
            if changed:
                print(f"[release] bumped version to {version} in: {', '.join(changed)}")
            else:
                print(f"[release] all version files already at {version}")
            return 0

        version = normalize_version(args.check)
        errors = check_release(ROOT, version, allow_dirty=args.allow_dirty)
        if errors:
            print(f"[release] NOT ready for v{version}:", file=sys.stderr)
            for err in errors:
                print(f"  - {err}", file=sys.stderr)
            return 1
        print(f"[release] OK — ready to tag v{version}")
        return 0
    except (ValueError, FileNotFoundError) as exc:
        print(f"[release] error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
