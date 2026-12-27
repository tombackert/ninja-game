#!/usr/bin/env python3
"""The commit rules of AGENTS.md, checked the same way everywhere.

Usage:
    python tools/git_policy.py message FILE   # one commit message (the commit-msg hook)
    python tools/git_policy.py branch         # the branch's name and its commits since origin/main (tools/ci.sh lint)
    python tools/git_policy.py pr NUMBER      # the same for a pull request, plus its title (CI)
    python tools/git_policy.py clean NUMBER   # take attribution lines out of a pull request's description

`pr` and `clean` ask GitHub through `gh`. No packages needed.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

TAGS = ("add", "fix", "perf", "refactor", "test", "docs", "chore", "style", "remove")
_TAGS = "|".join(TAGS)

SUBJECT = re.compile(rf"(?:{_TAGS}): \S.*[^.\s]")
BRANCH = re.compile(rf"(?:{_TAGS})/[a-z0-9][a-z0-9.-]*|release/\d+\.\d+\.\d+")
RELEASE_TITLE = re.compile(r"Release \d+\.\d+\.\d+: \S.*")

# A line that is nothing but attribution. A sentence that mentions Claude is fine.
ATTRIBUTION = re.compile(
    r"""[\W_]*(?:
        co-authored-by:.*
      | claude-session:.*
      | generated\ (?:with|by)\ \[?claude\b.*
      | requested\ by\b.*claude\.ai/code.*
      | https://claude\.ai/code\S*
    )""",
    re.IGNORECASE | re.VERBOSE,
)


class Commit(NamedTuple):
    sha: str
    parents: int
    people: tuple[tuple[str, str], ...]  # (name, email) of the author and the committer
    message: str


def attribution_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if ATTRIBUTION.fullmatch(line.strip())]


def message_problems(message: str) -> list[str]:
    lines = message.strip().splitlines() or [""]
    problems = []
    if not SUBJECT.fullmatch(lines[0]):
        problems.append(f'"{lines[0]}" is not "<tag>: <summary>" without a period; tags: {", ".join(TAGS)}')
    if len(lines) > 1 and lines[1].strip():
        problems.append("a blank line is missing after the subject")
    problems += [f'attribution does not belong here: "{line.strip()}"' for line in attribution_lines(message)]
    return problems


def commit_problems(commit: Commit) -> list[str]:
    if commit.parents > 1:  # git words the subject of a merge
        problems = [f'attribution does not belong here: "{line}"' for line in attribution_lines(commit.message)]
    else:
        problems = message_problems(commit.message)
    for name, email in dict.fromkeys(commit.people):
        if name.lower() == "claude" or email.lower().endswith("@anthropic.com"):
            problems.append(f"made as {name} <{email}>, not as the person it is for")
    return [f"{commit.sha[:7]}: {problem}" for problem in problems]


def branch_problems(branch: str) -> list[str]:
    if BRANCH.fullmatch(branch):
        return []
    return [f'the branch "{branch}" is not named <tag>/<topic> (or release/X.Y.Z)']


def title_problems(title: str) -> list[str]:
    if SUBJECT.fullmatch(title) or RELEASE_TITLE.fullmatch(title):
        return []
    return [f'the title "{title}" is not "<tag>: <summary>" (or "Release X.Y.Z: <headline>")']


def without_attribution(text: str) -> str:
    """`text` without its attribution lines and the rule that set them off at the end."""
    if not attribution_lines(text):
        return text
    lines = [line for line in text.splitlines() if not ATTRIBUTION.fullmatch(line.strip())]
    while lines and lines[-1].strip() in ("", "---"):
        lines.pop()
    return "\n".join(lines) + "\n"


def _run(*command: str, stdin: str | None = None) -> str:
    return subprocess.run(command, input=stdin, stdout=subprocess.PIPE, text=True, encoding="utf-8", check=True).stdout


def local_commits() -> list[Commit]:
    log = _run("git", "log", "origin/main..HEAD", "--format=%H%x1f%P%x1f%an%x1f%ae%x1f%cn%x1f%ce%x1f%B%x1e")
    commits = []
    for entry in log.split("\x1e"):
        if entry.strip():
            sha, parents, author, author_email, committer, committer_email, message = entry.lstrip("\n").split("\x1f")
            people = ((author, author_email), (committer, committer_email))
            commits.append(Commit(sha, len(parents.split()), people, message))
    return commits


def pull_request_commits(number: str) -> list[Commit]:
    lines = _run("gh", "api", "--paginate", f"{_pull(number)}/commits?per_page=100", "--jq", ".[] | tojson")
    commits = []
    for entry in map(json.loads, lines.splitlines()):
        commit = entry["commit"]
        people = tuple((commit[role]["name"], commit[role]["email"]) for role in ("author", "committer"))
        commits.append(Commit(entry["sha"], len(entry["parents"]), people, commit["message"]))
    return commits


def _pull(number: str) -> str:
    return f"repos/{{owner}}/{{repo}}/pulls/{int(number)}"


def check_message(path: str) -> list[str]:
    text = Path(path).read_text(encoding="utf-8")
    text = text.split("\n# ------------------------ >8 ------------------------", 1)[0]  # git commit --verbose
    message = "\n".join(line for line in text.splitlines() if not line.startswith("#"))
    if message.startswith(("fixup! ", "squash! ", "amend! ")):  # gone after the rebase; `branch` finds forgotten ones
        return []
    if message.startswith("Merge "):
        return [f'attribution does not belong here: "{line}"' for line in attribution_lines(message)]
    return message_problems(message)


def check_branch() -> list[str]:
    commits = local_commits()
    if not commits:
        return []
    branch = _run("git", "branch", "--show-current").strip()  # empty when HEAD is detached
    return (branch_problems(branch) if branch else []) + [p for commit in commits for p in commit_problems(commit)]


def check_pull_request(number: str) -> list[str]:
    pull = json.loads(_run("gh", "api", _pull(number)))
    problems = branch_problems(pull["head"]["ref"]) + title_problems(pull["title"])
    return problems + [p for commit in pull_request_commits(number) for p in commit_problems(commit)]


def clean_description(number: str) -> list[str]:
    body = json.loads(_run("gh", "api", _pull(number)))["body"] or ""
    cleaned = without_attribution(body)
    if cleaned == body:
        print("The description has no attribution.")
    else:
        _run("gh", "api", "--method", "PATCH", _pull(number), "--input", "-", stdin=json.dumps({"body": cleaned}))
        print("Removed: " + " / ".join(attribution_lines(body)))
    return []


def main(argv: list[str]) -> int:
    commands = {"message": check_message, "pr": check_pull_request, "clean": clean_description}
    if argv == ["branch"]:
        problems = check_branch()
    elif len(argv) == 2 and argv[0] in commands:
        problems = commands[argv[0]](argv[1])
    else:
        print(__doc__, file=sys.stderr)
        return 2
    for problem in problems:
        print(f"commit rules: {problem}", file=sys.stderr)
    if problems:
        print('The rules are in AGENTS.md, "Git and PRs".', file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
