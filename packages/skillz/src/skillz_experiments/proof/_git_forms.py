"""Warn about Git forms that fail when a case rebuilds a repository under the Claude Code sandbox.

Claude Code binds `.git/config` and `.git/hooks` read-only in each Bash command that starts after the repository exists.
It also leaves the runner-staged `.agents/` and `.claude/` directories visible, so `git add -A` stages them.
The check reads the request, the journey brief, and each text fixture of a case that runs `git init`.
It cannot see Bash command boundaries, so it takes one line as one command.
Each finding is a warning: a form can still work, for example in a script that runs once in one Bash command.
"""
from __future__ import annotations

import re
from collections.abc import Iterator, Sequence

from skillz_experiments._intake import DraftCase

# The separators between the commands of one Bash command.
_SEPARATORS = re.compile(r"&&|\|\||[;|&()]")
_HOOKS = re.compile(r"\.git/hooks\b")
# Git options before the subcommand that take a separate value.
_VALUED = frozenset(("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env"))
# A `git config` that reads, or that writes a file other than `.git/config`, works in the sandbox.
# The `get` and `list` subcommands count only as the first argument; elsewhere they can be a value.
_SAFE_CONFIG = frozenset(("--global", "--file", "-f", "--get", "--get-all", "--get-regexp", "--get-urlmatch",
                          "--list", "-l"))
_READ_SUBCOMMANDS = frozenset(("get", "list"))
_ADD_ALL = frozenset(("-A", "--all", "."))

_WARNINGS = {
    "sandbox-git-config": (
        "runs a repository-local `git config` after `git init`; Claude Code binds `.git/config` read-only in each "
        + "later Bash command, so it fails with `Device or resource busy`",
        "use `git config --global`; the task HOME is writable"),
    "sandbox-git-hooks": (
        "writes a hook into `.git/hooks`, which Claude Code binds read-only",
        "keep the hook in a visible directory such as `githooks/`, make it executable, and set `core.hooksPath` "
        + "with `git config --global`"),
    "sandbox-git-add-all": (
        "runs `git add -A`, `git add --all`, or `git add .`, which also stages the runner's `.agents/` and `.claude/`",
        "stage each path by name when the commit must hold an exact set of files"),
}


def _commands(line: str) -> Iterator[tuple[str, list[str]]]:
    """Yield the subcommand and the arguments of each `git` command in one Bash command."""
    for part in _SEPARATORS.split(line):
        # Drop quotes, and the punctuation that ends a word in prose, but keep the `.` of `git add .`.
        words = [word.strip("'\"").rstrip(",:") for word in part.split()]
        words = [word.rstrip(".") or word for word in words]
        starts = [index for index, word in enumerate(words) if word == "git"]
        for start, end in zip(starts, [*starts[1:], len(words)]):
            rest = words[start + 1:end]
            while rest and rest[0].startswith("-"):
                rest = rest[2:] if rest[0] in _VALUED else rest[1:]
            if rest:
                yield rest[0], rest[1:]


def _lines(case: DraftCase) -> Iterator[tuple[str, str]]:
    """Yield each source of a case with each of its Bash commands.

    A line is one command, and a backslash at its end joins the next line. A Markdown code span is its own command.
    """
    sources = [("request", case.request), *([("brief", case.journey.brief)] if case.journey is not None else []),
               *((f"fixture {name}", text) for name, text in case.files.items() if isinstance(text, str))]
    for source, text in sources:
        for line in text.replace("\r\n", "\n").replace("\\\n", " ").splitlines():
            for command in line.split("`"):
                yield source, command


def _forms(case: DraftCase) -> dict[str, list[str]]:
    """Map each failing form to the sources that use it. A case that runs no `git init` maps none."""
    lines = list(_lines(case))
    if not any(name == "init" for _, line in lines for name, _ in _commands(line)):
        return {}
    found: dict[str, list[str]] = {}
    for source, line in lines:
        codes: list[str] = ["sandbox-git-hooks"] if _HOOKS.search(line) else []
        initialized = False  # `git config` works in the same Bash command as `git init`.
        for name, arguments in _commands(line):
            initialized = initialized or name == "init"
            reads = bool(arguments) and arguments[0] in _READ_SUBCOMMANDS
            if name == "config" and not initialized and not reads and not _SAFE_CONFIG & set(arguments):
                codes.append("sandbox-git-config")
            if name == "add" and _ADD_ALL & set(arguments):
                codes.append("sandbox-git-add-all")
        for code in codes:
            if source not in found.setdefault(code, []):
                found[code].append(source)
    return found


def git_form_findings(cases: Sequence[DraftCase]) -> list[dict[str, object]]:
    """Return one warning for each case and Git form that fails under the Claude Code sandbox."""
    findings: list[dict[str, object]] = []
    for case in cases:
        file, pointer = case.proof_origin or ("", "")
        for code, sources in _forms(case).items():
            message, fix = _WARNINGS[code]
            findings.append({"code": code, "severity": "warning", "file": file, "pointer": pointer.removesuffix("/proof"),
                             "message": f"case {case.identifier}: {', '.join(sources)} {message}", "fix": fix,
                             "data": {"case_id": case.identifier, "sources": sources}})
    return findings
