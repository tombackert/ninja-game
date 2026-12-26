# Release Policy & Process

Releases of **Ninja Game** are numbered `vMAJOR.MINOR.PATCH` and are driven by **player-facing value**, not by individual commits or internal refactors. The number says how much is new for a player: a new `MINOR` means there is something new to play.

## When to Cut a Release

| Change Type | Release? | Version Bump | Examples |
| --- | --- | --- | --- |
| **Crash, broken download, or lost saves** | **Immediately** | `PATCH` (`vX.Y.Z+1`) | Windows Explorer startup crash (`v3.1.1`), macOS online TLS fix (`v3.1.2`) |
| **Everything else players notice**: fixes, visuals, sound, menus, controls, performance | **Collected**, at most about one release a week | `PATCH` (`vX.Y.Z+1`) | Loading screen, title intro, clean black bars (`v3.6.2`), smoother frame rate |
| **Something new to play** | **Yes**, when it is complete | `MINOR` (`vX.Y+1.0`) | New world, mode, weapon, enemy kind or set of levels |
| **New generation of the game**, or old saves or replays stop working | **Yes** | `MAJOR` (`vX+1.0.0`) | First desktop release (`v3.0.0`), a completely new campaign |
| **Internal refactoring, CI, lint/mypy, docs, backlog, or tooling only** | **No** | Stay on `main` | Module splits (`scripts/states/`), Mypy/Ruff tightening, docs cleanup — rides along with the next release |

### Guiding Principles

- **`main` stays releasable:** `main` is protected; every change, release prep included, lands through a pull request that passes CI (`lint` + `test`, which includes the online session, as `./tools/ci.sh` runs them). Pure docs/Markdown pushes skip redundant desktop and web builds via `paths-ignore` while `v*` tags always build and publish.
- **Collect highlights in `CHANGELOG.md`:** Ongoing work accumulates under `## [Unreleased]` in [`CHANGELOG.md`](../CHANGELOG.md) until a release is ready. A small improvement waits there for the next release instead of getting one of its own.
- **In doubt, `PATCH`:** However large or polished a change is, without something new to play it is a `PATCH`.
- **Multiplayer protocol changes are no `MAJOR`:** They follow the table like any other change, but the release notes must say that everyone in a game needs the new version.
- **One source of truth per release:** Detailed player-facing notes live in `docs/release-notes/vX.Y.Z.md` and automatically populate GitHub Releases (`.github/workflows/desktop-build.yml`) and the [changelog website](https://tombackert.github.io/ninja-game/) (`.github/workflows/pages.yml`, built by `tools/changelog_page.py`).

## Release Checklist

1. **Branch off `main`:**
   ```bash
   git checkout main && git pull
   git checkout -b release/X.Y.Z
   ```
2. **Refresh benchmarks (for `MINOR` / `MAJOR` or perf changes):**
   ```bash
   python packaging/build_web.py  # the web build --save measures
   python -m tools.bench --save
   python -m tools.mp_netbench --save   # when multiplayer/netcode changed
   ```
3. **Write release notes & update changelog:**
   - Create `docs/release-notes/vX.Y.Z.md` in concise, player-focused prose:
     ```markdown
     ## What's new in X.Y.Z

     <One summary paragraph.>

     ### New

     #### Multiplayer

     - **Short lead-in:** One change per bullet.

     ### Improvements

     ### Fixes

     ### Developers
     ```
     Use only the sections that apply, in this order. Under each section, `#### <Area>` headings say which part of the game changed; use these names: Campaign, Gameplay, Combat, Worlds, Controls, Audio, Menus, Store, Replays, Multiplayer, Shadow Duel, Browser, Desktop, Performance, Level editor, and for Developers Architecture, Tooling, CI. `tools/release.py --check` checks the shape: a headline, a summary, and bullets under sections.
     Preview the website with `python tools/changelog_page.py --open`.
   - Move `## [Unreleased]` highlights into `## [vX.Y.Z]` in `CHANGELOG.md` with date and links.
4. **Bump versions & verify consistency:**
   ```bash
   python tools/release.py --bump X.Y.Z
   python tools/release.py --check X.Y.Z --allow-dirty
   ```
5. **Run full CI, commit & open the PR:**
   ```bash
   ./tools/ci.sh --dirty
   git commit -m "chore: prepare release X.Y.Z"
   python tools/release.py --check X.Y.Z
   ./tools/ci.sh
   git push -u origin release/X.Y.Z
   gh pr create --base main --title "Release X.Y.Z: <headline>" --body-file docs/release-notes/vX.Y.Z.md
   ```
   Merge the PR once `lint` and `test` are green. Merging builds `main` but publishes nothing; only the tag publishes.
6. **Tag the merge & publish:**
   ```bash
   git checkout main && git pull
   python tools/release.py --check X.Y.Z
   git tag -a vX.Y.Z -m "Ninja Game X.Y.Z"
   git push origin vX.Y.Z
   ```
   Pushing the `vX.Y.Z` tag triggers:
   - `.github/workflows/desktop-build.yml` — builds Windows/macOS zips, publishes/updates the GitHub Release using `docs/release-notes/vX.Y.Z.md`, and pushes each zip to its own itch.io channel (`windows`, `mac-arm64`, `mac-intel` of the project in `ITCH_TARGET`) via `butler` when the same secret and variable as the web build are configured.
   - `.github/workflows/web-build.yml` — builds `NinjaGame-web-itch.zip`, attaches it to the GitHub Release, and pushes it live to itch.io via `butler` if repository secret `BUTLER_API_KEY` and repository variable `ITCH_TARGET` (e.g. `tombackert/ninja-game:html5`) are configured. Then it starts `.github/workflows/pages.yml`, which puts the same zip at <https://tombackert.github.io/ninja-game/play/>, where the icons on iPhones point. **Never move that address:** the icons and their saves hang on it.

   Until "Mobile friendly" is ticked in the settings of the project's page, itch.io [warns phone visitors](https://itch.io/updates/better-support-for-mobile-html-games-more) that the game may not work. It has been played on an iPhone, so tick it with the first release that has the touch controls.

## What the Updater Needs From a Release

Installed games update themselves from the latest GitHub Release (`scripts/updater.py`, `docs/architecture.md` section 18). A release that breaks the updater leaves every player who installs it without further updates, so:

- **Never rename** the zips (`NinjaGame-windows.zip`, `NinjaGame-mac-arm64.zip`, `NinjaGame-mac-intel.zip`) or what is in them (`Ninja Game.app`; `Ninja Game/Ninja Game.exe` and `Ninja Game/_internal`). Nor the files and fields the versions exchange (`scripts/update_apply.py`).
- **Put the main news first:** The title menu's update card shows the bold lead-in of the first bullet in the release notes, best at most about 45 characters.
- **Tags are `vX.Y.Z`** and match `scripts/version.py` (`tools/release.py --check`); a mismatch is refused by the updater.
- **The desktop build tests it** (`tools/updater_e2e.py`): from this build and from the last published one to a v99.0.0 of the same source, plus downloads and versions that fail. If that step is red, nothing is published. Do not skip it.
- **To withdraw a bad release**, delete it or mark it as a pre-release: the one before becomes the latest and nobody else is offered the bad one. Players who already have it get the next higher version. Then run the workflow "Changelog site" by hand, which puts the browser version of the now latest release back on the website.
