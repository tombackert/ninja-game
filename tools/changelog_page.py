#!/usr/bin/env python3
"""Build the changelog website from CHANGELOG.md and docs/release-notes/.

The site is one self-contained ``index.html`` (styles, logo and pixel font
inlined, no JavaScript, no outside requests) plus an Atom ``feed.xml``.
``.github/workflows/pages.yml`` publishes it to GitHub Pages on every change.

Each ``docs/release-notes/vX.Y.Z.md`` looks like this (``tools/release.py
--check`` checks the shape, not the section names)::

    ## What's new in X.Y.Z

    <One or more summary paragraphs.>

    ### New                (by convention New, Improvements, Fixes and
                           Developers, only those that apply)
    #### <Area>            (optional, to split a long section)

    - One change per bullet.

A trailing ``<details>`` block (e.g. a commit list) is kept for GitHub
Releases and left out of the page.

Usage:
    python tools/changelog_page.py                 # writes out/site/
    python tools/changelog_page.py --out _site
    python tools/changelog_page.py --open          # build and open in the browser
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import html
import re
import sys
import webbrowser
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

ROOT = Path(__file__).resolve().parent.parent
REPO_URL = "https://github.com/tombackert/ninja-game"
SITE_URL = "https://tombackert.github.io/ninja-game/"
ITCH_URL = "https://tombackert.itch.io/ninja-game"
SOCIAL_IMAGE = "https://raw.githubusercontent.com/tombackert/ninja-game/main/docs/media/social-preview.png"

RELEASE_HEADING_RE = re.compile(r"^## \[(v\d+(?:\.\d+)+)\]\([^)]*\) — (\d{4}-\d{2}-\d{2})\s*$")
UNRELEASED_HEADING = "## [Unreleased]"


class NotesError(ValueError):
    """A release-notes file does not have the shape the page needs."""


@dataclass
class Group:
    name: str | None
    items: list[str] = field(default_factory=list)


@dataclass
class Category:
    name: str
    groups: list[Group] = field(default_factory=list)

    @property
    def count(self) -> int:
        return sum(len(g.items) for g in self.groups)


@dataclass
class Notes:
    title: str
    summary: list[str]
    categories: list[Category]


@dataclass
class Release:
    tag: str
    date: dt.date
    notes: Notes

    @property
    def version(self) -> str:
        return self.tag.removeprefix("v")

    @property
    def kind(self) -> str:
        parts = [int(p) for p in self.version.split(".")] + [0, 0]
        if parts[2]:
            return "Patch"
        if parts[1]:
            return "Minor"
        return "Major"


# --- Parsing -----------------------------------------------------------------


def _bullets(lines: list[str]) -> list[str]:
    """Join ``- item`` lines and their indented continuation lines."""
    items: list[str] = []
    for line in lines:
        if line.startswith("- "):
            items.append(line[2:].strip())
        elif line.startswith((" ", "\t")) and line.strip() and items:
            items[-1] += " " + line.strip()
    return items


def parse_changelog(text: str) -> tuple[list[str], list[tuple[str, dt.date]]]:
    """Return the Unreleased bullets and the released ``(tag, date)`` pairs, newest first."""
    unreleased_lines: list[str] = []
    releases: list[tuple[str, dt.date]] = []
    in_unreleased = False
    for line in text.splitlines():
        if line.startswith("## "):
            in_unreleased = line.strip() == UNRELEASED_HEADING
            match = RELEASE_HEADING_RE.match(line)
            if match:
                releases.append((match.group(1), dt.date.fromisoformat(match.group(2))))
        elif in_unreleased:
            unreleased_lines.append(line)
    return _bullets(unreleased_lines), releases


def parse_notes(text: str) -> Notes:
    """Parse one release-notes file, raising :class:`NotesError` if it breaks the shape."""
    lines = text.splitlines()
    # The <details> block at the end is for GitHub Releases only
    for i, line in enumerate(lines):
        if line.strip().startswith("<details"):
            lines = lines[:i]
            break

    i = 0
    while i < len(lines) and not lines[i].strip():
        i += 1
    if i == len(lines) or not lines[i].startswith("## "):
        raise NotesError("must start with '## What's new in X.Y.Z'")
    title = lines[i][3:].strip()
    i += 1

    summary: list[str] = []
    paragraph: list[str] = []
    while i < len(lines) and not lines[i].startswith("#"):
        line = lines[i].strip()
        if line:
            paragraph.append(line)
        elif paragraph:
            summary.append(" ".join(paragraph))
            paragraph = []
        i += 1
    if paragraph:
        summary.append(" ".join(paragraph))
    if not summary:
        raise NotesError("needs a summary paragraph under the title")
    if any(p.startswith("- ") for p in summary):
        raise NotesError("bullets belong under a section heading such as '### New'")

    categories: list[Category] = []
    category: Category | None = None
    group: Group | None = None
    for raw in lines[i:]:
        line = raw.rstrip()
        if line.startswith("### "):
            category = Category(line[4:].strip())
            categories.append(category)
            group = None
        elif line.startswith("#### "):
            if category is None:
                raise NotesError(f"'{line}' must sit under a section")
            group = Group(line[5:].strip())
            category.groups.append(group)
        elif line.startswith("#"):
            raise NotesError(f"unexpected heading '{line}'")
        elif line.startswith("- "):
            if category is None:
                raise NotesError("bullet outside a section")
            if group is None:
                if category.groups:
                    raise NotesError(f"bullet in '### {category.name}' after its areas")
                group = Group(None)
                category.groups.append(group)
            group.items.append(line[2:].strip())
        elif line.startswith((" ", "\t")) and line.strip() and group is not None and group.items:
            group.items[-1] += " " + line.strip()
        elif line.strip():
            raise NotesError(f"unexpected text '{line.strip()[:60]}' (only bullets go under a section)")

    if not categories:
        raise NotesError("needs at least one section such as '### New', '### Improvements' or '### Fixes'")
    for cat in categories:
        if cat.count == 0:
            raise NotesError(f"'### {cat.name}' has no bullets")
        for grp in cat.groups:
            if not grp.items:
                raise NotesError(f"'#### {grp.name}' in '### {cat.name}' has no bullets")
    return Notes(title, summary, categories)


def validate_notes(text: str) -> list[str]:
    """Return the shape errors of a release-notes file (empty means fine)."""
    try:
        parse_notes(text)
    except NotesError as exc:
        return [str(exc)]
    return []


def load_releases(root: Path = ROOT) -> tuple[list[str], list[Release]]:
    """Read CHANGELOG.md and every release's notes; raise on a missing or malformed file."""
    unreleased, entries = parse_changelog((root / "CHANGELOG.md").read_text(encoding="utf-8"))
    releases: list[Release] = []
    for tag, date in entries:
        path = root / "docs" / "release-notes" / f"{tag}.md"
        if not path.is_file():
            raise NotesError(f"CHANGELOG.md lists {tag} but docs/release-notes/{tag}.md is missing")
        try:
            notes = parse_notes(path.read_text(encoding="utf-8"))
        except NotesError as exc:
            raise NotesError(f"docs/release-notes/{tag}.md: {exc}") from exc
        releases.append(Release(tag, date, notes))
    return unreleased, releases


# --- Rendering ---------------------------------------------------------------

_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_EM_RE = re.compile(r"(?<![\w*])[*_](?![\s*_])(.+?)(?<![\s*_])[*_](?![\w*])")
_UNIT_RE = re.compile(r"(\d) (%|ms|MB|KB|Hz|kHz)(?![\w])")


def _href(url: str) -> str:
    if re.match(r"^[a-z]+://|^#|^mailto:", url):
        return url
    # Repo-relative links (docs/..., ../CHANGELOG.md) point at the file on GitHub
    return f"{REPO_URL}/blob/main/{url.lstrip('./')}"


def inline(md: str) -> str:
    """Render the inline Markdown the notes use: code, links, bold, italics."""
    # Code spans first, as placeholders, so bold or links may wrap them
    codes: list[str] = []
    parts = md.split("`")
    for n in range(1, len(parts), 2):
        codes.append(f"<code>{html.escape(parts[n], quote=False)}</code>")
        parts[n] = f"\0{len(codes) - 1}\0"
    text = html.escape("".join(parts), quote=False)
    text = _LINK_RE.sub(lambda m: f'<a href="{html.escape(_href(m.group(2)))}">{m.group(1)}</a>', text)
    text = _BOLD_RE.sub(r"<strong>\1</strong>", text)
    text = _EM_RE.sub(r"<em>\1</em>", text)
    # Keep a number and its unit on one line
    text = _UNIT_RE.sub("\\1\u00a0\\2", text)
    return re.sub(r"\0(\d+)\0", lambda m: codes[int(m.group(1))], text)


def _date(d: dt.date) -> str:
    return f"{d:%b} {d.day}, {d.year}"


def _data_uri(path: Path, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode('ascii')}"


def render_notes_body(notes: Notes, *, open_all: bool) -> str:
    """The sections of one release, each a collapsible heading with its count."""
    parts: list[str] = []
    for cat in notes.categories:
        parts.append(f'<details class="cat"{" open" if open_all else ""}>')
        parts.append(f'<summary><h3>{inline(cat.name)}</h3><span class="count">{cat.count}</span></summary>')
        for grp in cat.groups:
            if grp.name:
                parts.append(f"<h4>{inline(grp.name)}</h4>")
            parts.append("<ul>" + "".join(f"<li>{inline(item)}</li>" for item in grp.items) + "</ul>")
        parts.append("</details>")
    return "\n".join(parts)


CSS = """
@font-face{font-family:"Press Start 2P";src:url(__FONT__) format("truetype");font-display:swap}
:root{color-scheme:dark;--bg:#111219;--raise:#181a24;--line:#242634;--line-2:#323547;--head:#fbfaff;
--text:#e9e7f0;--body:#c3c0d0;--muted:#9592a6;--faint:#6c697d;--accent:#f0a24b;--cream:#ffe2a8;
--sans:Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",sans-serif;
--mono:ui-monospace,SFMono-Regular,"SF Mono",Menlo,Consolas,monospace}
*{box-sizing:border-box}
html{background:var(--bg);scroll-padding-top:24px}
body{margin:0;color:var(--text);font:16px/1.7 var(--sans);-webkit-font-smoothing:antialiased;
-moz-osx-font-smoothing:grayscale;text-rendering:optimizeLegibility;
background:radial-gradient(1100px 520px at 50% -260px,rgba(240,162,75,.10),transparent 70%) no-repeat,var(--bg)}
::selection{background:rgba(240,162,75,.32);color:#fff}
a{color:var(--accent);text-decoration:none;text-underline-offset:3px}
a:hover{text-decoration:underline}
:focus-visible{outline:2px solid var(--accent);outline-offset:3px;border-radius:4px}
.wrap{max-width:1040px;margin:0 auto;padding:0 40px}
.top{display:flex;align-items:center;justify-content:space-between;gap:20px;padding:28px 0}
.top img{display:block;height:44px;width:auto;image-rendering:pixelated}
.top nav{display:flex;align-items:center;flex-wrap:wrap;gap:8px 26px;font-size:14.5px}
.top nav a{color:var(--muted);transition:color .15s}
.top nav a:hover{color:var(--text);text-decoration:none}
.top nav .play{color:var(--accent);border:1px solid rgba(240,162,75,.45);border-radius:999px;padding:6px 15px}
.top nav .play:hover{color:var(--cream);border-color:var(--cream)}
.intro{padding:76px 0 60px}
h1{margin:0;font-size:68px;line-height:1;font-weight:700;letter-spacing:-.045em;color:var(--head)}
.intro p{margin:18px 0 0;font-size:19px;color:var(--muted)}
.entry{display:grid;grid-template-columns:184px minmax(0,1fr);gap:48px;padding:60px 0;border-top:1px solid var(--line)}
.entry.upcoming{border-top:1px dashed var(--line-2)}
.meta{position:sticky;top:32px;align-self:start}
.px{font-family:"Press Start 2P",var(--mono);font-weight:400;letter-spacing:.02em}
.ver{display:inline-block;font-size:20px;line-height:1.3;color:var(--accent)}
.ver:hover{color:var(--cream);text-decoration:none}
.upcoming .ver{font-size:11px;line-height:1.6;color:var(--muted);text-transform:uppercase}
.date{display:block;margin-top:12px;font-size:14px;color:var(--faint)}
.badge{display:inline-block;margin-top:14px;font-size:11.5px;font-weight:500;line-height:1;padding:5px 10px;
border-radius:999px;border:1px solid var(--line-2);color:var(--muted)}
.badge.major,.badge.minor{border-color:rgba(240,162,75,.5);color:var(--accent)}
.summary{margin:0 0 6px;font-size:18px;line-height:1.65;color:var(--text)}
.cat{margin-top:40px}
.cat>summary{position:relative;display:flex;align-items:center;gap:12px;cursor:pointer;list-style:none;
user-select:none;-webkit-user-select:none}
.cat>summary::-webkit-details-marker{display:none}
.cat>summary::before{content:"";position:absolute;left:-26px;top:50%;width:7px;height:7px;margin-top:-6px;
border-right:2px solid var(--faint);border-bottom:2px solid var(--faint);transform:rotate(-45deg);
transition:transform .18s ease,border-color .15s}
.cat[open]>summary::before{transform:rotate(45deg);margin-top:-7px}
.cat>summary:hover::before{border-color:var(--text)}
h3{margin:0;font-size:24px;line-height:1.3;font-weight:650;letter-spacing:-.02em;color:var(--head)}
.count{font-size:12.5px;font-weight:600;line-height:1;padding:5px 9px;border-radius:999px;
background:var(--raise);border:1px solid var(--line);color:var(--muted)}
h4{margin:26px 0 0;font-size:15.5px;line-height:1.4;font-weight:600;letter-spacing:-.005em;color:var(--muted)}
ul{margin:14px 0 0;padding-left:20px;color:var(--body)}
h4+ul{margin-top:10px}
li{padding-left:4px}
li+li{margin-top:10px}
li::marker{color:var(--faint)}
strong{font-weight:inherit;color:var(--text)}
em{font-style:normal;color:var(--text)}
code{font:13px/1 var(--mono);background:var(--raise);border:1px solid var(--line);padding:3px 6px;border-radius:6px;
color:var(--text);white-space:nowrap}
.upcoming ul{margin-top:18px}
.more{margin:36px 0 0;font-size:13.5px}
.more a{color:var(--faint);transition:color .15s}
.more a:hover{color:var(--accent);text-decoration:none}
footer{border-top:1px solid var(--line);padding:32px 0 64px;font-size:13.5px;line-height:1.6;color:var(--faint)}
footer a{color:var(--muted)}
@media (prefers-reduced-motion:no-preference){
.cat[open]>:not(summary){animation:reveal .22s ease both}
@keyframes reveal{from{opacity:0;transform:translateY(-3px)}to{opacity:1;transform:none}}
}
@media (max-width:820px){
.wrap{padding:0 22px}
.top{padding:20px 0}
.top nav{gap:8px 18px;font-size:14px}
.intro{padding:44px 0 36px}
h1{font-size:46px}
.intro p{font-size:17px}
.entry{grid-template-columns:1fr;gap:18px;padding:40px 0}
.meta{position:static;display:flex;align-items:center;flex-wrap:wrap;gap:6px 16px}
.date,.badge{margin-top:0}
.summary{font-size:17px}
.cat{margin-top:30px}
.cat>summary{padding-left:20px}
.cat>summary::before{left:0}
h3{font-size:21px}
}
@media (max-width:480px){.top{flex-direction:column;align-items:flex-start}}
"""

FAVICON = (
    "data:image/svg+xml,"
    "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E"
    "%3Cpath fill='%23f0a24b' d='M8 0l2 6 6 2-6 2-2 6-2-6-6-2 6-2z'/%3E"
    "%3Ccircle cx='8' cy='8' r='1.5' fill='%2312131c'/%3E%3C/svg%3E"
)


def render_page(unreleased: list[str], releases: list[Release], root: Path = ROOT) -> str:
    """The whole changelog as one self-contained HTML document."""
    logo = _data_uri(root / "docs" / "media" / "logo.png", "image/png")
    css = CSS.replace("__FONT__", _data_uri(root / "data" / "font.ttf", "font/ttf"))
    description = "Every update to Ninja Game, newest first."

    entries: list[str] = []
    if unreleased:
        items = "".join(f"<li>{inline(item)}</li>" for item in unreleased)
        entries.append(
            '<article class="entry upcoming" id="unreleased">'
            '<div class="meta"><a class="ver px" href="#unreleased">In the works</a>'
            '<span class="date">Not released yet</span></div>'
            '<div><p class="summary">Already on <code>main</code>, coming with the next release.</p>'
            f"<ul>{items}</ul></div></article>"
        )
    # Releases down to the newest minor or major one start open, older ones folded
    open_count = next((n + 1 for n, rel in enumerate(releases) if rel.kind != "Patch"), len(releases))
    for n, rel in enumerate(releases):
        summary = "".join(f'<p class="summary">{inline(p)}</p>' for p in rel.notes.summary)
        entries.append(
            f'<article class="entry" id="{rel.tag}">'
            f'<div class="meta"><a class="ver px" href="#{rel.tag}" aria-label="Version {rel.version}">'
            f"{rel.version}</a>"
            f'<time class="date" datetime="{rel.date.isoformat()}">{_date(rel.date)}</time>'
            f'<span class="badge {rel.kind.lower()}">{rel.kind}</span></div>'
            f"<div>{summary}\n{render_notes_body(rel.notes, open_all=n < open_count)}\n"
            f'<p class="more"><a href="{REPO_URL}/releases/tag/{rel.tag}">Downloads on GitHub ↗</a></p>'
            "</div></article>"
        )

    latest = releases[0].version if releases else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Changelog · Ninja Game</title>
<meta name="description" content="{description}">
<meta name="theme-color" content="#111219">
<meta property="og:title" content="Ninja Game changelog">
<meta property="og:description" content="{description} Latest: {latest}.">
<meta property="og:image" content="{SOCIAL_IMAGE}">
<meta property="og:url" content="{SITE_URL}">
<meta name="twitter:card" content="summary_large_image">
<link rel="canonical" href="{SITE_URL}">
<link rel="alternate" type="application/atom+xml" title="Ninja Game changelog" href="feed.xml">
<link rel="icon" href="{FAVICON}">
<style>{css}</style>
</head>
<body>
<div class="wrap">
<header class="top">
<a href="./"><img src="{logo}" alt="Ninja Game" width="119" height="44"></a>
<nav><a class="play" href="{ITCH_URL}">Play in browser</a><a href="{REPO_URL}/releases/latest">Download</a>\
<a href="{REPO_URL}">GitHub</a><a href="feed.xml">RSS</a></nav>
</header>
<main>
<section class="intro"><h1>Changelog</h1><p>{description}</p></section>
{chr(10).join(entries)}
</main>
<footer>Built from <a href="{REPO_URL}/blob/main/CHANGELOG.md">CHANGELOG.md</a> and \
<a href="{REPO_URL}/tree/main/docs/release-notes">docs/release-notes</a>. \
Version numbers set in Press Start 2P by Cody Boisclair (SIL Open Font License).</footer>
</div>
</body>
</html>
"""


def render_feed(releases: list[Release]) -> str:
    """An Atom feed with one entry per release."""

    def stamp(d: dt.date) -> str:
        return f"{d.isoformat()}T00:00:00Z"

    updated = stamp(releases[0].date) if releases else "1970-01-01T00:00:00Z"
    entries = []
    for rel in releases:
        content = "".join(f"<p>{inline(p)}</p>" for p in rel.notes.summary)
        for cat in rel.notes.categories:
            content += f"<h3>{cat.name}</h3>"
            for grp in cat.groups:
                if grp.name:
                    content += f"<h4>{inline(grp.name)}</h4>"
                content += "<ul>" + "".join(f"<li>{inline(i)}</li>" for i in grp.items) + "</ul>"
        entries.append(
            "<entry>"
            f"<title>Ninja Game {rel.version}</title>"
            f'<link href="{SITE_URL}#{rel.tag}"/>'
            f"<id>{SITE_URL}#{rel.tag}</id>"
            f"<updated>{stamp(rel.date)}</updated>"
            f'<content type="html">{xml_escape(content)}</content>'
            "</entry>"
        )
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom">'
        "<title>Ninja Game changelog</title>"
        f'<link href="{SITE_URL}"/><link rel="self" href="{SITE_URL}feed.xml"/>'
        f"<id>{SITE_URL}</id><updated>{updated}</updated>"
        "<author><name>Ninja Game</name></author>" + "".join(entries) + "</feed>\n"
    )


def build(out: Path, root: Path = ROOT) -> Path:
    """Write index.html and feed.xml to ``out`` and return the page's path."""
    unreleased, releases = load_releases(root)
    out.mkdir(parents=True, exist_ok=True)
    page = out / "index.html"
    page.write_text(render_page(unreleased, releases, root), encoding="utf-8")
    (out / "feed.xml").write_text(render_feed(releases), encoding="utf-8")
    return page


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the Ninja Game changelog website")
    parser.add_argument("--out", type=Path, default=ROOT / "out" / "site", help="output folder (default: out/site)")
    parser.add_argument("--open", action="store_true", help="open the built page in the browser")
    args = parser.parse_args(argv)
    try:
        page = build(args.out)
    except NotesError as exc:
        print(f"[changelog] {exc}", file=sys.stderr)
        return 1
    print(f"[changelog] wrote {page} ({page.stat().st_size / 1024:.0f} KB) and feed.xml")
    if args.open:
        webbrowser.open(page.resolve().as_uri())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
