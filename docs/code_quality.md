# Code Quality & Testing Strategy

**Status:** Active
**Philosophy:** "Keep It Simple, Strict, and Fast."

We prioritize a minimal set of high-performance tools to enforce strict code quality standards with zero configuration headaches.

Run: `./tools/check_quality.sh`

---

## 1. The Tool Stack

We use a consolidated toolchain to minimize dependencies and maximize speed.

| Category          | Tool       | Role                                   | Configuration                           |
| :---              | :---       | :---                                   | :---                                    |
| **Formatting**    | **Black**  | Formatting                             | `pyproject.toml`                        |
| **Linting**       | **Ruff**   | Linting. Replaces Flake8/Isort         | `pyproject.toml` (Rules: E, F, W, B006/B007/B010, C4, PIE) |
| **Type Checking** | **Mypy**   | Static type checker                    | `pyproject.toml` (`check_untyped_defs = true` on `scripts/`) |
| **Testing**       | **Pytest** | Unit and integration testing framework | `pyproject.toml`                        |

### Configuration Details
- **Line Length:** 120 characters
- **Python Version:** 3.12+
- **Ruff Rules:**
    - `E`: Standard Pycodestyle errors
    - `F`: Pyflakes (unused imports, undefined names, etc.)
    - `E203`: Ignored (Whitespace before colon) for Black compatibility

---

## 2. Workflows

### A. Local Development (Manual)
Run the consolidated CI script before pushing. This runs the exact same steps as GitHub Actions.

```bash
./tools/ci.sh --dirty
```

Or run `./tools/check_quality.sh` to auto-format and check locally.

### B. Continuous Integration (GitHub Actions)
Every Push and Pull Request triggers the `CI` workflow (`.github/workflows/ci.yml`).

**Steps:**
1.  **Lint:** `ruff check .`
2.  **Format Check:** `black --check .`
3.  **Type Check:** `mypy scripts`
4.  **Test:** `pytest -q`
5.  **Online:** `python tools/mp_e2e.py --lenient`, a real server and real games playing a level (part of the `test` check)

**Policy:**
- The main branch is protected
- CI must pass (green) before merging
- No "lenient" checks; warnings are treated as errors where possible

---

## 3. Testing Standards

- **Unit Tests:** Located in `tests/`. Should be fast and mock external dependencies (like Pygame display)
- **Headless Mode:** Tests set `SDL_VIDEODRIVER=dummy` to run without a display
- **Coverage:** Focus on core logic in `scripts/` (Entities, Physics, AI, Networking)

## Code Quality
- Always write code for clartiy first.
- Keep it simple stupid.
- The code should be easy to read to quickly review.
- Variable names should be meaningfull but short and clear.
- No clever one-liners or code-golf.
- Only comments where essential for future understanding.
- Stricly make use of english language.