# AGENTS.md

Python 3.12 / pygame game. Entry points in `scripts/launcher.py`; game code in `scripts/`, tests in `tests/`, tooling in `tools/`, docs in `docs/`.

## Setup

```bash
pip install -r requirements.txt && pip install -e .
pre-commit install
```

## Checks

- `tools/ci.sh` runs lint (ruff, black, mypy) and test (pytest) exactly as CI does. Run it before every push.
- `tools/ci.sh lint|test` runs one job; `--dirty` checks the working tree instead of HEAD.

## Git and PRs

- Never commit to `main`: it only accepts PRs with green `lint` and `test`.
- Work on a branch off `main` (`fix/`, `add/`, `docs/`, `chore/`, ...) and open a PR using the template.
- PRs are merged with a merge commit; keep each commit meaningful.
- Commit subject: `<tag>: <imperative summary>`, lowercase tag (`add`, `fix`, `perf`, `refactor`, `test`, `docs`, `chore`, `style`, `remove`).
- Player-facing changes: add a line under `## [Unreleased]` in `CHANGELOG.md`.
- Releases: follow `docs/releasing.md`.
