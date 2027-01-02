"""Reduce the tool calls of one task trial to counts and to the skill files that the agent read.

The summary holds numbers and the names of candidate files. It never holds a command, an output, or a path that the agent wrote.
"""
from __future__ import annotations

import posixpath
import re
from collections.abc import Mapping, Sequence
from fnmatch import fnmatchcase
from typing import NamedTuple, cast

from skillz_experiments._candidate import Candidate, is_skill_file
from skillz_experiments._checks import bare_skill_name
from skillz_experiments.evaluation._actions import READERS, SHELL_TOOLS, command_of
from skillz_experiments.evaluation._shell import commands
from skillz_experiments.evaluation._words import braces, runs

Call = Mapping[str, object]
# The programs that print lines of a file, and those whose first plain word is a script or a pattern, not a file.
_SEARCHERS = frozenset({"grep", "egrep", "fgrep", "rg"})
_PRINTERS, _SCRIPTED = READERS | _SEARCHERS, _SEARCHERS | {"sed", "awk"}
_SCRIPT_OPTION = re.compile(r"-[ef].|--(?:expression|regexp|file)=")
_LINE_NUMBER = re.compile(r"(?m)^ *\d+(?:\t|→)")


class _Read(NamedTuple):
    """The paths that one call reads. `sole` tells that its output holds the text of one path only."""

    paths: list[str]
    sole: bool


def _shell_read(line: str, base: str) -> tuple[_Read, str]:
    """Return the paths that the line prints, and the directory that it ends in. `base` is the directory that it starts in."""
    paths: list[str] = []
    for words, _ in commands(line):
        name, options = posixpath.basename(words[0]), [word for word in words[1:] if word.startswith("-")]
        plain = [word for word in words[1:] if not word.startswith("-") and not word.isdigit()]
        if name == "cd":
            base = posixpath.join(base, plain[0]) if plain else ""
        elif name in _PRINTERS and not runs(words, "sed -i"):
            skip = name in _SCRIPTED and not any(map(_SCRIPT_OPTION.match, options))
            paths.extend(posixpath.join(base, path) for word in plain[skip:] for path in braces(word))
    return _Read(paths, len(paths) == 1 and bool(commands(line, single=True))), base


class _Skill:
    """The files of the staged skill, by the name that the candidate gives them."""

    def __init__(self, candidate: Candidate | None) -> None:
        self.skill: str = "" if candidate is None else candidate.skill
        self.texts: dict[str, str | None] = {} if candidate is None else {
            name: text for name, text in ({**candidate.files, **dict.fromkeys(candidate.frozen)}).items() if is_skill_file(name)}

    def named(self, path: str) -> list[str]:
        """Return each skill file that `path` names. The runner stages the skill below `.agents/skills` or `.claude/skills`."""
        root, found, name = f"/{posixpath.normpath(path)}".partition(f"/skills/{self.skill}/")
        if not found or posixpath.basename(root) not in (".agents", ".claude"):
            return []
        return [name] if name in self.texts else [file for file in self.texts if file.count("/") == name.count("/") and fnmatchcase(file, name)]

    def row(self, name: str, call: Call, sole: bool) -> dict[str, object] | None:
        """Describe one read, or return None for a failed call that did not show the file."""
        text, output = self.texts[name], call.get("output")
        size = whole = None
        if isinstance(output, str):
            size = len(output.encode("utf-8", "surrogatepass")) if sole else None
            if text is not None:
                whole = any(text.strip("\n") in shown for shown in (output, _LINE_NUMBER.sub("", output)))
                size = len(text.encode("utf-8", "surrogatepass")) if whole and not sole else size
        return None if call.get("error") is True and not whole else {"path": name, "bytes": size, "whole": whole}


def trace_summary(calls: Sequence[Call], candidate: Candidate | None, *, agent_turns: int, model_turns: int | None = None,
                  complete: bool = True) -> dict[str, object]:
    """Return the trace summary of one trial.

    Each call is `{"tool", "input", "output", "error"}`, with `cwd` when the harness reports the directory of a command.
    `complete` is False for a harness that reports commands only. Its counts of all calls and of other reads are unknown.
    """
    skill, base = _Skill(candidate), ""
    files: list[dict[str, object]] = []
    other = 0
    for call in calls:
        data: Mapping[str, object] = cast(Mapping[str, object], call["input"]) if isinstance(call.get("input"), dict) else {}
        read = _Read([], False)
        if (line := command_of(call)) is not None:
            # Claude Code keeps the directory of one Bash call for the next. Each Codex command starts in its own `cwd`.
            read, base = _shell_read(line, str(call.get("cwd") or (base if call.get("tool") == "Bash" else "")))
        elif call.get("tool") in ("Read", "Grep"):
            # A search by the Grep tool can return paths only, so it never counts as a read of a skill file.
            read = _Read([str(data.get("file_path", ""))], call.get("tool") == "Read")
        elif call.get("tool") == "Skill" and candidate is not None:
            # The host puts the guide into the context itself, so the result of the call does not hold it.
            if bare_skill_name(data.get("skill")) == bare_skill_name(skill.skill) and call.get("error") is not True:
                files.append({"path": "SKILL.md", "bytes": None, "whole": None})
        named = [skill.named(path) for path in read.paths]
        rows = [skill.row(name, call, read.sole and len(names) == 1) for names in named for name in names]
        files.extend(row for row in rows if row is not None)
        other += call.get("error") is not True and not all(named)
    return {"agent_turns": agent_turns, "model_turns": model_turns, "tool_calls": len(calls) if complete else None,
            "shell_commands": sum(call.get("tool") in SHELL_TOOLS for call in calls), "skill_files": files,
            "other_reads": other if complete else None}
