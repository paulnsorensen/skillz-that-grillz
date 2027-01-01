"""Read what one harness-neutral step did: its shell command, the paths that it edits, and the skill that it loads."""
from __future__ import annotations

import posixpath
from collections.abc import Mapping
from fnmatch import fnmatchcase
from typing import cast

from skillz_experiments.evaluation._shell import commands, script
from skillz_experiments.evaluation._words import braces, runs

Step = Mapping[str, object]
EDIT_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
SHELL_TOOLS = frozenset({"Bash", "shell"})
READERS = frozenset({"cat", "head", "tail", "less", "more", "bat", "nl", "sed", "awk"})  # The programs that show a skill to the agent.


def _input(step: Step) -> Mapping[str, object]:
    data = step.get("input")
    return cast(Mapping[str, object], data) if isinstance(data, dict) else {}


def command_of(step: Step) -> str | None:
    command = _input(step).get("command") if step.get("tool") in SHELL_TOOLS else None
    return script(command) if isinstance(command, str) else None


def edited(step: Step) -> list[str]:
    """Return the paths that an edit tool names. A file that a shell command writes is not here."""
    data = _input(step)
    if step.get("tool") in EDIT_TOOLS:
        path = data.get("file_path", data.get("notebook_path"))
        return [path] if isinstance(path, str) else []
    changes = data.get("changes") if step.get("tool") == "file_change" else None
    items = cast(list[object], changes) if isinstance(changes, list) else []
    paths = [cast(dict[str, object], item).get("path") for item in items if isinstance(item, dict)]
    return [path for path in paths if isinstance(path, str)]


def _reads(line: str) -> list[tuple[int, bool, str]]:
    """Return each path that a shell line can show to the agent, after the place of its command and whether the line proves the read.

    A path follows the `cd` commands of the line.
    """
    base, found = "", list[tuple[int, bool, str]]()
    for place, (words, certain) in enumerate(commands(line)):
        operands = [posixpath.join(base, path) for word in words[1:] if not word.startswith("-") for path in braces(word)]
        if words[0] == "cd" and operands:
            base = operands[0]
        elif posixpath.basename(words[0]) in READERS and not runs(words, "sed -i"):
            found.extend((place, certain, path) for path in operands)
    return found


def loads(step: Step, skill: str) -> list[tuple[int, bool]]:
    """Return each place in the step that loads `skill`, and whether the log proves it.

    A load is a `Skill` call, or a read of its `SKILL.md` with a logged text. A plugin prefix does not count.
    """
    def bare(name: object) -> str:
        return name.rsplit(":", 1)[-1].lstrip("/") if isinstance(name, str) else ""

    def names_skill(path: str) -> bool:
        end = posixpath.normpath(path).split("/")[-2:]
        return len(end) == 2 and fnmatchcase(bare(skill), end[0]) and fnmatchcase("SKILL.md", end[1])

    data, tool = _input(step), step.get("tool")
    if tool == "Skill":
        return [(0, True)] * (bare(data.get("skill", data.get("name"))) == bare(skill))
    reads = [(0, True, str(data.get("file_path")))] if tool == "Read" else _reads(command_of(step) or "")
    return [(place, certain and bool(step.get("output"))) for place, certain, path in reads if names_skill(path)]
