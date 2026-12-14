"""Tests for tools/changelog_page.py: the release-notes shape and the built site."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tools.changelog_page import (
    ROOT,
    NotesError,
    build,
    inline,
    load_releases,
    parse_changelog,
    parse_notes,
    validate_notes,
)

GOOD_NOTES = """## What's new in 1.2.0

First paragraph
of the summary.

Second paragraph.

### New

#### Multiplayer

- One change
  that wraps.
- Another change.

### Fixes

- A fix without an area.

<details>
<summary>Commits</summary>

- abc fix: something
</details>
"""


def test_parse_notes_reads_title_summary_categories_and_groups() -> None:
    notes = parse_notes(GOOD_NOTES)
    assert notes.title == "What's new in 1.2.0"
    assert notes.summary == ["First paragraph of the summary.", "Second paragraph."]
    assert [c.name for c in notes.categories] == ["New", "Fixes"]
    new = notes.categories[0]
    assert new.groups[0].name == "Multiplayer"
    assert new.groups[0].items == ["One change that wraps.", "Another change."]
    assert new.count == 2
    assert notes.categories[1].groups[0].name is None
    assert notes.categories[1].count == 1  # the <details> list is not a fix


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("No heading\n\n### New\n\n- x\n", "must start with"),
        ("## T\n\n### New\n\n- x\n", "summary"),
        ("## T\n\nSummary.\n", "at least one"),
        ("## T\n\nSummary.\n\n### New\n\n#### Area\n\n### Fixes\n\n- x\n", "has no bullets"),
        ("## T\n\nSummary.\n\n### New\n\nSome prose.\n", "unexpected text"),
        ("## T\n\nSummary.\n\n### New\n\n##### Deep\n\n- x\n", "unexpected heading"),
    ],
)
def test_parse_notes_rejects_broken_shapes(text: str, message: str) -> None:
    with pytest.raises(NotesError, match=message):
        parse_notes(text)
    assert validate_notes(text)


def test_any_section_name_and_order_is_allowed() -> None:
    notes = parse_notes("## T\n\nSummary.\n\n### Fixes\n\n- x\n\n### Behind the scenes\n\n- y\n")
    assert [c.name for c in notes.categories] == ["Fixes", "Behind the scenes"]


def test_parse_changelog_finds_unreleased_and_releases() -> None:
    text = (
        "# Changelog\n\n## [Unreleased]\n\n- **Lead:** one.\n- two\n\n"
        "## [v1.2.0](docs/release-notes/v1.2.0.md) — 2026-01-02\n\n- old\n\n"
        "## [v1.0](docs/release-notes/v1.0.md) — 2025-05-06\n"
    )
    unreleased, releases = parse_changelog(text)
    assert unreleased == ["**Lead:** one.", "two"]
    assert [(tag, d.isoformat()) for tag, d in releases] == [("v1.2.0", "2026-01-02"), ("v1.0", "2025-05-06")]


def test_inline_escapes_html_and_renders_markdown() -> None:
    assert inline("`<b>` & <i>") == "<code>&lt;b&gt;</code> &amp; &lt;i&gt;"
    assert inline("**bold** and *it*") == "<strong>bold</strong> and <em>it</em>"
    assert inline("[x](docs/a.md)") == '<a href="https://github.com/tombackert/ninja-game/blob/main/docs/a.md">x</a>'
    assert inline("snake_case_name") == "snake_case_name"
    assert inline("**Lead (`a`):** rest") == "<strong>Lead (<code>a</code>):</strong> rest"
    assert inline("48 % and 3 ms") == "48 % and 3 ms"


def test_every_release_in_the_repo_has_well_formed_notes() -> None:
    _, releases = load_releases(ROOT)
    assert releases, "CHANGELOG.md lists no releases"
    for rel in releases:
        assert rel.notes.title and rel.notes.summary, rel.tag


def test_built_site_lists_every_release(tmp_path: Path) -> None:
    page = build(tmp_path)
    text = page.read_text(encoding="utf-8")
    _, releases = load_releases(ROOT)
    for rel in releases:
        assert f'id="{rel.tag}"' in text
        assert f'href="#{rel.tag}"' in text
    # Self-contained: no outside stylesheets, scripts, fonts or images
    assert not re.search(r'<(script|link rel="stylesheet")', text)
    assert not re.search(r'src="https?://', text)
    # No Markdown left unconverted
    assert "**" not in text and "](" not in text
    ET.parse(tmp_path / "feed.xml")
