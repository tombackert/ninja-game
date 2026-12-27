# Contributing to Ninja Game

Thanks for helping out! Bug reports, levels, fixes and features are all welcome.

## Where to start

- Browse issues labelled [`good first issue`](https://github.com/tombackert/ninja-game/labels/good%20first%20issue).
- For anything bigger than a small fix, open an issue first so we can agree on the approach before you write code.

## Setup

The game runs on Python 3.10+. `tools/ci.sh` needs the exact version in `.python-version` (`pyenv install "$(cat .python-version)"`).

```bash
git clone https://github.com/<you>/ninja-game.git && cd ninja-game
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt && pip install -e .
pre-commit install          # ruff + black on every commit, and the commit message format
ninja-game                  # play; ninja-editor opens the level editor
```

## Before you open a pull request

```bash
tools/ci.sh                 # lint (ruff, black, mypy) + test (pytest) + online (a real session), exactly as CI runs them
```

Green locally means green on GitHub. `tools/ci.sh lint`, `test` or `online` runs one job.

## Pull requests

1. Fork the repo and branch off `main`, named after the commit tag (`fix/...`, `add/...`, `docs/...`).
2. Keep each PR to one change; small PRs get reviewed and merged faster.
3. Commit subjects follow `<tag>: <short imperative summary>`, lowercase, e.g. `fix: stop shuriken passing through thin walls`.
   Tags: `add`, `fix`, `perf`, `refactor`, `test`, `docs`, `chore`, `style`, `remove`.
4. Add a line under `## [Unreleased]` in `CHANGELOG.md` for anything players notice.
5. Open the PR against `main` and fill in the template.

`main` is protected: every change lands through a pull request that is up to date with `main`, has green `lint` and `test` checks, and is merged with a merge commit.
On a first-time contributor's PR, CI starts once a maintainer approves the run.

## License

By contributing you agree that your contribution is licensed under the project's [LICENSE](LICENSE).
