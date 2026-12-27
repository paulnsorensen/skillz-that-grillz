"""Decide the checks of a journey from the facts of one finished run. `_checks.py` at the package root holds their shape.

The facts are the case files, the final files, and the harness-neutral steps, so one check works on every harness.
A check passes, fails, or stays open. It stays open when the run does not prove the answer, and then the judge decides.
"""
from __future__ import annotations

import posixpath
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import cast

from skillz_experiments._candidate import OUTPUT_BYTES_LIMIT, OUTPUT_FILE_LIMIT, OUTPUT_TOTAL_LIMIT, RUNTIME_OWNED
from skillz_experiments._checks import Check
from skillz_experiments.evaluation._shell import commands, runs

Step = Mapping[str, object]
EDIT_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
SHELL_TOOLS = frozenset({"Bash", "shell"})


@dataclass(frozen=True)
class Verdict:
    """`passed` is None when the run does not prove the answer. `evidence` says why a check does not pass."""

    passed: bool | None
    evidence: tuple[str, ...] = ()


def _hidden(name: str) -> bool:
    return any(part.startswith(".") for part in name.split("/"))


def _matches(path: str, globs: Iterable[str]) -> bool:
    """Match a path against shell globs. `*` also matches `/`, so `src/*` covers every depth."""
    return any(fnmatchcase(path, glob) for glob in globs)


@dataclass(frozen=True)
class Run:
    """The facts of one run. `before` and `after` map each visible text file to its text; `root` is the task workspace."""

    before: Mapping[str, str]
    after: Mapping[str, str]
    steps: Sequence[Step]
    root: str = ""

    @property
    def cut(self) -> bool:
        """Return whether the snapshot limits can hide a final file, so an absent file proves nothing."""
        return (len(self.after) >= OUTPUT_FILE_LIMIT
                or sum(map(len, self.after.values())) + OUTPUT_BYTES_LIMIT > OUTPUT_TOTAL_LIMIT)

    def changed(self) -> list[str]:
        """Return each file whose text differs. A case file that the snapshot can lose does not count as deleted."""
        lost = {name for name, text in self.before.items() if self.cut or len(text.encode()) > OUTPUT_BYTES_LIMIT}
        return sorted(name for name in self.before.keys() | self.after.keys()
                      if self.before.get(name) != self.after.get(name) and (name in self.after or name not in lost))

    def tried(self) -> set[str]:
        """Return each workspace file that an edit tool named, even when the edit failed or was undone."""
        names = {self.relative(path) for step in self.steps for path in _edited(step)}
        return {name for name in names if not name.startswith(("/", "../", "~")) and name.split("/")[0] not in RUNTIME_OWNED}

    def replies(self) -> list[str]:
        return [text for step in self.steps if isinstance(text := step.get("text"), str)]

    def relative(self, path: str) -> str:
        path = posixpath.normpath(path)
        root = posixpath.normpath(self.root) if self.root else ""
        return posixpath.relpath(path, root) if root and path.startswith(root + "/") else path


def _input(step: Step) -> Mapping[str, object]:
    data = step.get("input")
    return cast(Mapping[str, object], data) if isinstance(data, dict) else {}


def _command(step: Step) -> str | None:
    command = _input(step).get("command") if step.get("tool") in SHELL_TOOLS else None
    return command if isinstance(command, str) else None


def _edited(step: Step) -> list[str]:
    """Return the paths that an edit tool names. A file that a shell command writes is not here."""
    data = _input(step)
    if step.get("tool") in EDIT_TOOLS:
        path = data.get("file_path", data.get("notebook_path"))
        return [path] if isinstance(path, str) else []
    changes = data.get("changes") if step.get("tool") == "file_change" else None
    items = cast(list[object], changes) if isinstance(changes, list) else []
    paths = [cast(dict[str, object], item).get("path") for item in items if isinstance(item, dict)]
    return [path for path in paths if isinstance(path, str)]


def _loads(step: Step, skill: str) -> bool:
    """Return whether the step loads `skill`: a `Skill` call, or a read of its `SKILL.md`."""
    data = _input(step)
    if step.get("tool") == "Skill":
        name = data.get("skill", data.get("name"))
        return isinstance(name, str) and name.rsplit(":", 1)[-1].lstrip("/") == skill
    source = _command(step) or data.get("file_path")
    return isinstance(source, str) and re.search(rf"(?:^|[/\s'\"]){re.escape(skill)}/SKILL\.md\b", source) is not None


def _changed(run: Run, *, only: Sequence[str] = (), never: Sequence[str] = (), existing: bool = False) -> Verdict:
    """A new, edited, or deleted file is a change, and so is a file that a blocked edit named.

    The snapshot drops hidden files, so a hidden file counts only from an edit tool, and only for a glob that starts with a dot.
    """
    def listed(name: str, globs: Sequence[str]) -> bool:
        return _matches(name, [glob for glob in globs if glob.startswith(".")] if _hidden(name) else globs)

    changed = run.changed()
    names = [name for name in sorted({*changed, *run.tried()}) if not existing or name in run.before]
    bad = [name for name in names if listed(name, never) or (only and not _hidden(name) and not _matches(name, only))]
    if bad:
        return Verdict(False, tuple(name if name in changed else f"{name} (tried)" for name in bad))
    return Verdict(None, ("the final files are cut at the snapshot limits",)) if run.cut else Verdict(True)


def _file(run: Run, *, path: Sequence[str], has: str | None = None, lacks: str | None = None, changed: bool = False) -> Verdict:
    files = {name: text for name, text in run.after.items()
             if _matches(name, path) and not (changed and run.before.get(name) == text)}
    if bad := [name for name, text in files.items() if lacks is not None and re.search(lacks, text, re.MULTILINE)]:
        return Verdict(False, tuple(bad))
    if has is not None and not any(re.search(has, text, re.MULTILINE) for text in files.values()):
        return Verdict(None if run.cut else False, (f"no final file that matches {', '.join(path)} has the text",))
    return Verdict(True)


def _reply(run: Run, *, has: str | None = None, lacks: str | None = None) -> Verdict:
    replies = run.replies()
    if has is not None and not any(re.search(has, text, re.MULTILINE) for text in replies):
        return Verdict(False, ("no reply has the text",))
    found = [match.group(0) for text in replies if lacks is not None and (match := re.search(lacks, text, re.MULTILINE))]
    return Verdict(not found, tuple(found))


def _ran(run: Run, *, needs: Sequence[str] = (), never: Sequence[str] = (), lacks: str | None = None) -> Verdict:
    lines = [line for step in run.steps if (line := _command(step)) is not None]
    bad = [line for line in lines if (lacks is not None and re.search(lacks, line))
           or any(runs(command, pattern) for command in commands(line) for pattern in never)]
    missing = [f"never ran: {pattern}" for pattern in needs if not _places(run, f"ran:{pattern}", attempts=False)]
    return Verdict(not bad and not missing, (*bad, *missing))


def _skill(run: Run, *, needs: Sequence[str] = (), never: Sequence[str] = ()) -> Verdict:
    loaded = [f"loaded: {name}" for name in never if _places(run, f"skill:{name}", attempts=True)]
    missing = [f"never loaded: {name}" for name in needs if not _places(run, f"skill:{name}", attempts=False)]
    return Verdict(not loaded and not missing, (*loaded, *missing))


Place = tuple[int, int]  # The step, then the command inside its shell line.


def _places(run: Run, event: str, *, attempts: bool) -> list[Place]:
    """Find an event of a `before` check. `attempts` also counts a failed or blocked step."""
    kind, _, value = event.partition(":")
    found: list[Place] = []
    for place, step in enumerate(run.steps):
        if step.get("error") is True and not attempts:
            continue
        if kind == "ran":
            found.extend((place, index) for index, command in enumerate(commands(_command(step) or "")) if runs(command, value))
        elif ((kind == "skill" and _loads(step, value))
              or (kind == "edit" and any(_matches(run.relative(path), [value]) for path in _edited(step)))
              or (kind == "said" and isinstance(text := step.get("text"), str) and re.search(value, text, re.MULTILINE))):
            found.append((place, 0))
    return found


def _before(run: Run, *, first: Sequence[str], then: Sequence[str]) -> Verdict:
    """Pass when one `first` event comes before every `then` event, or when no `then` event happens.

    A blocked `then` attempt counts; a failed `first` does not. A final file that changed with no edit step came from a
    shell command. Its position is not known, so it fails the check only when no `first` event happens at all.
    """
    starts = sorted(place for event in first for place in _places(run, event, attempts=False))
    ends = sorted((*place, event) for event in then for place in _places(run, event, attempts=True))
    globs = [event.partition(":")[2] for event in then if event.startswith("edit:")]
    unseen = [name for name in run.changed() if _matches(name, globs) and name not in run.tried()]
    if not ends and not unseen:
        return Verdict(True)
    wanted = " or ".join(first)
    if not starts:
        return Verdict(False, (f"{ends[0][2] if ends else unseen[0]} happened without {wanted}",))
    if ends and ends[0][:2] <= starts[0]:
        return Verdict(False, (f"{ends[0][2]} at step {ends[0][0] + 1} came before {wanted} at step {starts[0][0] + 1}",))
    if unseen:
        return Verdict(None, tuple(f"a shell command changed {name}, and its order is not known" for name in unseen))
    start, end = run.steps[starts[0][0]], run.steps[ends[0][0]]
    # An `unknown` step shows only where it ends, so a `then` step can start before the `first` step ends.
    if start is not end and (end.get("order") == "unknown" or ("order" in start and "order" in end)):
        return Verdict(None, ("the log does not prove the order of the two steps",))
    return Verdict(True)


_DECIDE: Mapping[str, Callable[..., Verdict]] = {
    "changed": _changed, "file": _file, "reply": _reply, "ran": _ran, "skill": _skill, "before": _before}


def decide(run: Run, checks: Sequence[Check]) -> list[tuple[Check, Verdict]]:
    """Decide each check. A run with no steps proves nothing, so every check fails."""
    if not run.steps:
        return [(check, Verdict(False, ("the run has no agent step",))) for check in checks]
    return [(check, _DECIDE[check.kind](run, **check.options)) for check in checks]
