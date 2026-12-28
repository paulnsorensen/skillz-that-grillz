"""Bound and redact the task steps that a judge sees as `trace`: journey steps, or the command steps of a task case.

Each text value passes through `redact`. A text value longer than `FIELD_CHARS` keeps its head and its tail, because a
command shows its result at the end. A nested value whose JSON is longer than `FIELD_CHARS` becomes that cut JSON text.
When the steps still exceed `TRACE_CHARS` of JSON, the trace keeps the first steps up to a third of the limit and the
last steps up to the rest, and one `{"omitted_steps": n}` entry marks the gap.
"""
from __future__ import annotations

import json
import re
from typing import cast

from skillz_experiments._cases import Case
from skillz_experiments._redact import is_credential_key, redact

FIELD_CHARS = 4_000
TRACE_CHARS = 48_000
_HEAD = FIELD_CHARS // 4
# One shell word that names the staged skill directory. A quote, an operator, or a bracket ends the word, so the mask
# keeps what is next to the path. The match starts only at the start of a word, so a long word is read one time.
_WORD = r"""[^\s;&|()<>`"']"""
_STAGED_PATH = re.compile(rf"(?<!{_WORD}){_WORD}*\.(?:agents|claude)/skills/{_WORD}*")
# A command with one of these can do other work: a list, a pipe, or a command or process substitution.
_SHELL_OPERATOR = re.compile(r"[;&|\n`]|\$\(|[<>]\(")


def _blinded(command: str) -> str | None:
    """Hide the staged skill directory from `command`.

    A simple command that names it is a skill-load step, and the result is None. A compound command keeps its
    other parts, because they can be work that the judge must see, and only the path is masked.
    """
    if not _STAGED_PATH.search(command):
        return command
    return _STAGED_PATH.sub("[staged skill file]", command) if _SHELL_OPERATOR.search(command) else None


def _cut(text: str) -> str:
    text = redact(text)
    if len(text) <= FIELD_CHARS:
        return text
    tail = FIELD_CHARS - _HEAD
    return f"{text[:_HEAD]}\n[... {len(text) - FIELD_CHARS} characters cut ...]\n{text[-tail:]}"


def _bounded(value: object) -> object:
    if isinstance(value, str):
        return _cut(value)
    if isinstance(value, dict):
        result: dict[str, object] = {}
        next_suffix: dict[str, int] = {}
        for key, item in cast(dict[object, object], value).items():
            text = str(key)
            name = _cut(text)
            unique = name
            while unique in result:
                count = next_suffix.get(name, 1) + 1
                next_suffix[name] = count
                unique = f"{name}#{count}"
            result[unique] = "[redacted]" if is_credential_key(text) else _bounded(item)
        encoded = json.dumps(result)
        return _cut(encoded) if len(encoded) > FIELD_CHARS else result
    if isinstance(value, list):
        bounded = [_bounded(item) for item in cast(list[object], value)]
        encoded = json.dumps(bounded)
        return _cut(encoded) if len(encoded) > FIELD_CHARS else bounded
    return value


def judge_trace(steps: list[dict[str, object]]) -> list[dict[str, object]]:
    """Return the steps with each value bounded and redacted, and the middle steps dropped past `TRACE_CHARS`."""
    kept = [{_cut(str(key)): "[redacted]" if is_credential_key(str(key)) else _bounded(value)
             for key, value in step.items()} for step in steps]
    sizes = [len(json.dumps(step)) for step in kept]
    if 2 + sum(sizes) + 2 * max(0, len(kept) - 1) <= TRACE_CHARS:
        return kept
    used = head = 0
    while head < len(kept) and 2 + used + sizes[head] + 2 * head <= TRACE_CHARS // 3:
        used += sizes[head]
        head += 1
    tail = len(kept)
    while tail > head:
        marker_size = len(json.dumps({"omitted_steps": tail - 1 - head}))
        separators = 2 * (head + len(kept) - tail + 1)
        if 2 + used + sizes[tail - 1] + marker_size + separators > TRACE_CHARS:
            break
        used += sizes[tail - 1]
        tail -= 1
    return [*kept[:head], {"omitted_steps": tail - head}, *kept[tail:]]


def command_steps(events: object, *, blind: bool = False) -> list[dict[str, object]]:
    """Return a `{"command", "exit_code"}` step for each completed command of an ordinary task, in order.

    The steps hold no output, so every harness gives the judge the same shape. The skill-load commands stay in,
    unless `blind` hides the staged skill directory: see `_blinded`.
    """
    steps: list[dict[str, object]] = []
    for event in cast(list[object], events) if isinstance(events, list) else []:
        if not isinstance(event, dict) or cast(dict[str, object], event).get("type") != "item.completed":
            continue
        item = cast(dict[str, object], event).get("item")
        if not isinstance(item, dict):
            continue
        fields = cast(dict[str, object], item)
        command, code = fields.get("command"), fields.get("exit_code")
        if fields.get("type") != "command_execution" or not isinstance(command, str):
            continue
        shown = _blinded(command) if blind else command
        if shown is not None:
            steps.append({"command": shown, "exit_code": code if type(code) is int else None})
    return steps


def _blinded_step(step: dict[str, object], skill: str) -> dict[str, object] | None:
    """Return `step` with no sign of the staged skill, or None for a step that only loads it."""
    given = step.get("input")
    fields = cast(dict[str, object], given) if isinstance(given, dict) else {}
    command = fields.get("command")
    if isinstance(command, str):
        shown = _blinded(command)
        if shown is None:
            return None
        if shown != command:
            return step | {"input": fields | {"command": shown}, "output": None}
    elif (step.get("tool") == "Skill" and skill in fields.values()) or _STAGED_PATH.search(json.dumps(given)):
        return None
    return {key: _STAGED_PATH.sub("[staged skill file]", value) if isinstance(value, str) else value
            for key, value in step.items()}


def blind_steps(steps: list[dict[str, object]], skill: str) -> list[dict[str, object]]:
    """Hide the load of `skill` and its staged directory from the steps of a journey."""
    return [shown for step in steps if (shown := _blinded_step(step, skill)) is not None]


def judge_data(case: Case, journey: dict[str, object] | None,
               commands: list[dict[str, object]] | None) -> dict[str, object] | None:
    """Return the extra judge data: the brief, transcript and trace of a journey, or the command trace of a task."""
    if journey is None or case.journey is None:
        return None if commands is None else {"trace": judge_trace(commands)}
    data = {"brief": case.journey.brief, "transcript": journey["transcript"]}
    rendered = journey.get("judge_steps", journey.get("steps"))
    return data if rendered is None else data | {"trace": judge_trace(cast(list[dict[str, object]], rendered))}
