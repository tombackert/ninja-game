# Agent guide

Instructions for AI coding agents working in this repository. Humans: see [CONTRIBUTING.md](CONTRIBUTING.md).

## Workflow

- **Never commit to `main`.** `main` is protected: changes land only through a pull request with green `lint` and `test` checks. Direct pushes are rejected, by anyone.
- Branch off an up-to-date `main`: `fix/...`, `add/...`, `perf/...`, `refactor/...`, `docs/...`, `chore/...`.
- Run `tools/ci.sh` before pushing. It runs the same `lint` (ruff, black, mypy) and `test` (pytest) jobs as GitHub; green locally means green there.
- Open a PR against `main` and fill in `.github/pull_request_template.md`. PRs are merged with a merge commit (squash and rebase are off), so keep each commit meaningful.
- Commit subjects: `<tag>: <short imperative summary>`, lowercase tag, no trailing period. Tags: `add`, `fix`, `perf`, `refactor`, `test`, `docs`, `chore`, `style`, `remove`.
- Player-facing changes get a line under `## [Unreleased]` in `CHANGELOG.md`.
- Releases follow [docs/releasing.md](docs/releasing.md): the release prep goes through a PR, the `vX.Y.Z` tag is pushed after the merge.

## Layout

- `app.py` — main loop shared by desktop and web; `scripts/launcher.py` — `ninja-game`, `ninja-editor`, `ninja-server` entry points.
- `scripts/` — game code (states, entities, rendering, AI, `network/`, `duel/`).
- `data/` — levels, maps, images, models. `tests/` — pytest suite. `tools/` — CI, release, benchmarks.
- `docs/` — architecture, multiplayer, campaign, release notes.

## Checks

```bash
tools/ci.sh            # lint + test on a clean checkout of HEAD
tools/ci.sh --dirty    # same, on the working tree
tools/ci.sh lint       # or: test
```
