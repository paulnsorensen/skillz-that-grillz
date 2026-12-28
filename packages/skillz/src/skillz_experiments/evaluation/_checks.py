"""Decide the checks of a journey from the facts of one finished run. `_checks.py` at the package root holds their shape.

The facts are the case files, the final files, and the harness-neutral steps, so one check works on every harness.
A check passes, fails, or stays open. It stays open when the run does not prove the answer. The judge does not see it.
"""
from __future__ import annotations

import posixpath
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from typing import NamedTuple, cast

from skillz_experiments._candidate import RUNTIME_OWNED
from skillz_experiments._checks import Check
from skillz_experiments.evaluation._regex import search
from skillz_experiments.evaluation._shell import commands, script
from skillz_experiments.evaluation._words import braces, runs

Step = Mapping[str, object]
EDIT_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
SHELL_TOOLS = frozenset({"Bash", "shell"})
READERS = frozenset({"cat", "head", "tail", "less", "more", "bat", "nl", "sed", "awk"})  # The programs that show a skill to the agent.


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


def _listed(path: str, globs: Iterable[str]) -> bool:
    """Match a path of the run. Only a glob with a hidden part matches a hidden path, so a tool cache does not fail `*`."""
    return _matches(path, [glob for glob in globs if _hidden(glob)] if _hidden(path) else globs)


@dataclass(frozen=True)
class Run:
    """The facts of one run. `root` is the task workspace.

    `before` maps each case file to its text, or to None for an image. `after` maps each final file to its text, hidden files
    too. `unread` names each final file with no text here: whether it is `changed`, and whether it can hold `text`.
    """

    before: Mapping[str, str | None]
    after: Mapping[str, str]
    steps: Sequence[Step]
    root: str = ""
    unread: Mapping[str, Mapping[str, bool]] = field(default_factory=dict[str, dict[str, bool]])

    def changed(self) -> list[str]:
        """Return each new, edited, or deleted file."""
        case = {name for name in self.before if name.split("/")[0] not in RUNTIME_OWNED}
        edited = {name for name, text in self.after.items() if name in case and self.before[name] != text}
        return sorted((case ^ (self.after.keys() | self.unread.keys())) | edited
                      | {name for name, facts in self.unread.items() if facts["changed"]})

    def tried(self) -> set[str]:
        """Return each workspace file that an edit tool named, even when the edit failed or was undone."""
        names = {self.relative(path) for step in self.steps for path in _edited(step)}
        return {name for name in names if not name.startswith(("/", "../", "~")) and name.split("/")[0] not in RUNTIME_OWNED}

    def replies(self) -> list[tuple[int, str]]:
        """Return each message of the agent with the place of its step. The user never sees a message of a sub-agent."""
        return [(place, text) for place, step in enumerate(self.steps)
                if "agent" not in step and isinstance(text := step.get("text"), str)]

    def relative(self, path: str) -> str:
        path = posixpath.normpath(path)
        root = posixpath.normpath(self.root) if self.root else ""
        return posixpath.relpath(path, root) if root and path.startswith(root + "/") else path


def _input(step: Step) -> Mapping[str, object]:
    data = step.get("input")
    return cast(Mapping[str, object], data) if isinstance(data, dict) else {}


def _command(step: Step) -> str | None:
    command = _input(step).get("command") if step.get("tool") in SHELL_TOOLS else None
    return script(command) if isinstance(command, str) else None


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


def _loads(step: Step, skill: str) -> list[tuple[int, bool]]:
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
    reads = [(0, True, str(data.get("file_path")))] if tool == "Read" else _reads(_command(step) or "")
    return [(place, certain and bool(step.get("output"))) for place, certain, path in reads if names_skill(path)]


def _changed(run: Run, *, only: Sequence[str] = (), never: Sequence[str] = (), existing: bool = False) -> Verdict:
    """A new, edited, or deleted file is a change, and so is a file that a blocked edit named."""
    changed = run.changed()
    names = [name for name in sorted({*changed, *run.tried()}) if not existing or name in run.before]
    bad = [name for name in names if _listed(name, never) or (only and not _hidden(name) and not _matches(name, only))]
    return Verdict(not bad, tuple(name if name in changed else f"{name} (tried)" for name in bad))


def _every(parts: Sequence[Verdict]) -> Verdict:
    """Combine the parts of one check. A part that fails decides it. If none fails, an open part keeps it open."""
    for state in (False, None):
        if any(part.passed is state for part in parts):
            return Verdict(state, tuple(item for part in parts if part.passed is state for item in part.evidence))
    return Verdict(True)


def _has(pattern: str | None, texts: Sequence[str], missing: str, unread: Sequence[str] = ()) -> Verdict:
    """Pass when one text matches. An `unread` text, or a search that did not finish, can still hold the match."""
    if pattern is None:
        return Verdict(True)
    found, slow = search(pattern, texts)
    if found:
        return Verdict(True)
    unproved = (*unread, *[f"the search for {pattern!r} did not finish"] * bool(slow))
    return Verdict(None, unproved) if unproved else Verdict(False, (missing,))


def _lacks(pattern: str | None, texts: Sequence[str], names: Sequence[str] | None = None, unread: Sequence[str] = ()) -> Verdict:
    """Fail on each text that matches, with its name or the match as the evidence."""
    if pattern is None:
        return Verdict(True)
    found, slow = search(pattern, texts)
    if found:
        return Verdict(False, tuple(names[place] if names else match for place, match in found.items()))
    unproved = (*unread, *[f"the search for {pattern!r} did not finish"] * bool(slow))
    return Verdict(None if unproved else True, unproved)


def _file(run: Run, *, path: Sequence[str], has: str | None = None, lacks: str | None = None, changed: bool = False) -> Verdict:
    files = {name: text for name, text in run.after.items()
             if _listed(name, path) and not (changed and run.before.get(name) == text)}
    unread = [f"the runner did not read the text of {name}" for name, facts in run.unread.items()
              if facts["text"] and _listed(name, path) and (facts["changed"] or not changed)]
    names, texts = list(files), list(files.values())
    return _every([_has(has, texts, f"no final file that matches {', '.join(path)} has the text", unread),
                   _lacks(lacks, texts, names, unread)])


def _reply(run: Run, *, has: str | None = None, lacks: str | None = None) -> Verdict:
    replies = [text for _, text in run.replies()]
    return _every([_has(has, replies, "no reply has the text"), _lacks(lacks, replies)])


class Hit(NamedTuple):
    """One place where an event happened: its step, then the command inside its shell line.

    `worked` is False for a failed or blocked step. It is None when the log does not prove that the event happened, because the
    step has no result, the shell line can skip the command, or a search did not finish.
    """

    step: int
    command: int
    worked: bool | None
    event: str


def _hits(run: Run, event: str) -> list[Hit]:
    """Find each place where an event happened, or was tried."""
    kind, _, value = event.partition(":")
    if kind == "said":
        places = [place for place, _ in run.replies()]
        said, slow = search(value, [text for _, text in run.replies()])
        return [Hit(places[index], 0, index in said or None, event) for index in sorted([*said, *slow])]
    found: list[Hit] = []
    for place, step in enumerate(run.steps):
        if kind == "ran":
            line = commands(_command(step) or "")
            at = [(index, command.certain) for index, command in enumerate(line) if runs(command.words, value)]
        elif kind == "skill":
            at = _loads(step, value)
        else:
            at = [(0, True)] * any(_listed(run.relative(path), [value]) for path in _edited(step))
        error = step.get("error", False)
        found.extend(Hit(place, index, False if error else None if error is None or not proven else True, event) for index, proven in at)
    return found


def _needed(run: Run, events: Sequence[str], bad: list[str], missing: str) -> Verdict:
    """Fail on `bad` or on an event that never worked. Stay open for an event that no step proves."""
    worked = {event: {hit.worked for hit in _hits(run, event)} for event in events}
    if bad := bad + [f"{missing}: {event.partition(':')[2]}" for event, states in worked.items() if states <= {False}]:
        return Verdict(False, tuple(bad))
    unproved = [f"the log does not prove that {event} worked" for event, states in worked.items() if True not in states]
    return Verdict(None if unproved else True, tuple(unproved))


def _ran(run: Run, *, needs: Sequence[str] = (), never: Sequence[str] = (), lacks: str | None = None) -> Verdict:
    lines = [line for step in run.steps if (line := _command(step)) is not None]
    bad = [line for line in lines if any(runs(command.words, pattern) for command in commands(line) for pattern in never)]
    return _every([_needed(run, [f"ran:{pattern}" for pattern in needs], bad, "never ran"), _lacks(lacks, lines, lines)])


def _skill(run: Run, *, needs: Sequence[str] = (), never: Sequence[str] = ()) -> Verdict:
    loaded = [f"loaded: {name}" for name in never if _hits(run, f"skill:{name}")]
    return _needed(run, [f"skill:{name}" for name in needs], loaded, "never loaded")


def _precedes(run: Run, first: Hit, then: Hit) -> bool | None:
    """Return whether `first` comes before `then`, or None when the log does not prove it."""
    if first.step == then.step:
        return first.command < then.command
    marks = run.steps[first.step].get("order"), run.steps[then.step].get("order")
    # An `unknown` step shows only where it ends, so the later step of the two can start before the earlier one.
    later = marks[1] if first.step < then.step else marks[0]
    return None if later == "unknown" or None not in marks else first.step < then.step


def _before(run: Run, *, first: Sequence[str], then: Sequence[str]) -> Verdict:
    """Pass when one `first` event comes before every `then` event, or when no `then` event happens.

    A blocked `then` attempt counts; a failed `first` does not. A final file that changed with no edit step came from a
    shell command. Its position is not known, so it fails the check only when no `first` event happens at all.
    """
    starts = sorted((hit for event in first for hit in _hits(run, event) if hit.worked is not False), key=lambda hit: hit[:2])
    found = sorted((hit for event in then for hit in _hits(run, event)), key=lambda hit: hit[:2])
    # A search that did not finish does not prove that the agent said the text.
    slow = [hit for hit in found if hit.worked is None and hit.event.startswith("said:")]
    return _every([_order(run, starts, [hit for hit in found if hit not in slow], first, then),
                   Verdict(None if slow else True, tuple(f"the search for {hit.event} did not finish" for hit in slow))])


def _order(run: Run, starts: Sequence[Hit], ends: Sequence[Hit], first: Sequence[str], then: Sequence[str]) -> Verdict:
    globs = [event.partition(":")[2] for event in then if event.startswith("edit:")]
    unseen = [name for name in run.changed() if _listed(name, globs) and name not in run.tried()]
    wanted = " or ".join(first)
    if not ends and not unseen:
        return Verdict(True)
    if not starts:
        return Verdict(False, (f"{ends[0].event if ends else unseen[0]} happened without {wanted}",))
    orders = [[_precedes(run, start, end) for end in ends] for start in starts]
    if all(False in order for order in orders):
        return Verdict(False, (f"{ends[0].event} at step {ends[0].step + 1} came before {wanted} at step {starts[0].step + 1}",))
    if unseen:
        return Verdict(None, tuple(f"a shell command changed {name}, and its order is not known" for name in unseen))
    if any(start.worked and all(order) for start, order in zip(starts, orders)):
        return Verdict(True)
    return Verdict(None, ("the log does not prove the order of the steps, or the result of the first one",))


_DECIDE: Mapping[str, Callable[..., Verdict]] = {
    "changed": _changed, "file": _file, "reply": _reply, "ran": _ran, "skill": _skill, "before": _before}


def decide(run: Run, checks: Sequence[Check]) -> list[tuple[Check, Verdict]]:
    """Decide each check. A run with no steps proves nothing, so every check fails."""
    if not run.steps:
        return [(check, Verdict(False, ("the run has no agent step",))) for check in checks]
    return [(check, _DECIDE[check.kind](run, **check.options)) for check in checks]
