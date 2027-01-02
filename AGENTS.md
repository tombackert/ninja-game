# AGENTS.md

Instructions for AI coding agents working in this repository. Humans: see [CONTRIBUTING.md](CONTRIBUTING.md).

Python / pygame-ce game. Game code in `scripts/`, tests in `tests/`, tooling in `tools/`, docs in `docs/`.

## Setup

```bash
pip install -r requirements.txt && pip install -e .
pre-commit install
ninja-game          # also: ninja-editor, ninja-server
```

## Checks

- `tools/ci.sh` runs `lint` (ruff, black, mypy), `test` (pytest) and `online` (a real server and real games play a level, `tools/mp_e2e.py`) as CI does. Run it before every push.
- It checks committed `HEAD` only; `--dirty` checks the working tree. `tools/ci.sh lint`, `test` or `online` runs one job.
- It needs the exact Python in `.python-version`: `pyenv install "$(cat .python-version)"` if missing.

## Story

Read [docs/story.md](docs/story.md) before you write words a player reads or invent a level, a boss or a skin. It says what is fixed and what stays open on purpose.

## Character

Read [docs/vibe.md](docs/vibe.md) before you add or change anything a player sees, hears or does. It defines the character of the game and how to measure a decision against it. Say in the PR which trait the change makes stronger.

## Levels

Read [docs/level-design.md](docs/level-design.md) before you build or change a level. It says what makes one good, what the ninja can do and how to see, plan and play a level from the command line (`python -m tools.worlds.craft try <level>`). How many enemies, coins, item blocks and hearts it gets is not a guess: `python -m tools.worlds.craft balance <level>` passes before you show it. A new level starts as a draft with a name; only the author gives it a place in the campaign.

## Sounds

Read [docs/sounds.md](docs/sounds.md) before you add, change or remove a sound. It says why each one is there, how a sound should be and what was rejected before. Let a person listen before a changed sound is merged.

## Git and PRs

- If you have a skill named `commit` (`anthropic-skills:commit` in the cloud), load it before the first commit, branch, worktree or PR.
- Never commit to `main`. It accepts only PRs that are up to date with `main` and have green `lint` and `test`.
- Work on a branch off `main` named `<tag>/<topic>` (e.g. `fix/shuriken-walls`) and open a PR using the template. Rename a branch a tool made up (`claude/...`, `worktree-...`) before the first push.
- PRs are merged with a merge commit, so every commit stays in history: keep each one meaningful.
- Commit subject: `<tag>: <imperative summary>`, lowercase. Tags: `add`, `fix`, `perf`, `refactor`, `test`, `docs`, `chore`, `style`, `remove`. PR titles have the same form.
- No attribution in commits, PRs, issues or comments: no `Co-authored-by:`, no session links, no "Generated with ...". Commits carry the name and email of the person you work for, never an agent's.
- `tools/git_policy.py` checks commits, branch names and PR titles: as a commit hook (`pre-commit install`, once per clone, covers its worktrees), in `tools/ci.sh lint` and in CI. The line Claude's cloud adds to every PR description is removed on GitHub (`pr-description.yml`), a few seconds after each edit.
- Player-facing changes: add a line under `## [Unreleased]` in `CHANGELOG.md`.
- Releases: follow [docs/releasing.md](docs/releasing.md).
