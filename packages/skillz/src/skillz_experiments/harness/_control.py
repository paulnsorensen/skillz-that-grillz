"""The control arm: one task run with no skill, and the scan that proves the task never saw one."""
from __future__ import annotations

import re
from collections.abc import Iterator
from typing import cast

from skillz_experiments._cases import Case, CodedError
from skillz_experiments._contract import Contract
from skillz_experiments._redact import redact
from skillz_experiments.evaluation import CheckMemo, evaluate
from skillz_experiments.harness._capabilities import run_with
from skillz_experiments.harness._roles import ADAPTERS, capabilities, supporting
from skillz_experiments.harness._steps import journey_steps
from skillz_experiments.harness._transport import Transport

CONTROL_UNSUPPORTED = "a control trial needs a task adapter that can run with no skill; "
# A `skills` path component: `skills/`, or a path that ends at a skill directory such as `.claude/skills`.
_SKILL_PATH = re.compile(r"(?<![\w.-])skills/|/skills(?![\w.-])")
# The trace item fields that hold what a tool received. Tool output and agent messages are not inputs.
_INPUT_FIELDS = ("command", "input", "arguments", "changes", "path")
# In a mapping, only these keys name a file or a command. Other keys, such as `content`, hold free text.
_PATH_KEYS = frozenset({"args", "argv", "cmd", "command", "cwd", "directory", "file_path", "glob", "notebook_path",
                        "path", "paths", "uri", "url"})
# `pattern` names files for the `Glob` tool only. For `Grep`, it is a pattern of file content.
_GLOB_KEYS = _PATH_KEYS | {"pattern"}
# A contaminated trial keeps this many touches, each cut to this many characters.
_SHOWN, _SHOWN_CHARS = 5, 200


def _located(value: object, named: bool, keys: frozenset[str]) -> Iterator[str]:
    """Yield the strings of a tool input that name a file or a command. A mapping decides by its keys."""
    if isinstance(value, str):
        if named:
            yield value
    elif isinstance(value, dict):
        for key, child in cast(dict[str, object], value).items():
            yield from _located(child, key in keys, keys)
    elif isinstance(value, list):
        for child in cast(list[object], value):
            yield from _located(child, named, keys)


def _skill_touches(events: object) -> list[dict[str, str]]:
    """Return the first trace items that call the `Skill` tool or give a tool an input that names a skill directory.

    Each entry holds the `tool` and the redacted `input` that counted: the skill name, or the path or command.
    `StructuredOutput` carries the answer, not a tool input, so it never counts.
    """
    touches: list[dict[str, str]] = []
    for event in cast(list[object], events) if isinstance(events, list) else []:
        item = cast(dict[str, object], event).get("item") if isinstance(event, dict) else None
        if not isinstance(item, dict) or len(touches) == _SHOWN:
            continue
        fields = cast(dict[str, object], item)
        tool = fields.get("tool")
        if tool == "StructuredOutput":
            continue
        keys = _GLOB_KEYS if tool == "Glob" else _PATH_KEYS
        given = fields.get("input")
        named = next((text for name in _INPUT_FIELDS for text in _located(fields.get(name), True, keys)
                      if _SKILL_PATH.search(text)), None)
        if tool == "Skill":
            named = str(cast(dict[str, object], given).get("skill", "")) if isinstance(given, dict) else ""
        if named is not None:
            touches.append({"tool": str(tool or fields.get("type")), "input": redact(named)[:_SHOWN_CHARS]})
    return touches


def control_trial(adapter: str, task: Transport, judge: Transport, contract: Contract, case: Case, *, prompt: str | None,
                  holdout: bool, checks: CheckMemo, simulator: Transport | None = None) -> dict[str, object]:
    """Run one control trial on the task role `adapter`. A trace that touched a skill has no score, and `touched` holds
    the evidence."""
    if adapter not in ADAPTERS or not capabilities(adapter).control:
        raise CodedError("control-unsupported", CONTROL_UNSUPPORTED + run_with(supporting("control")))
    result = evaluate.control(task, judge, contract, case, prompt=prompt, holdout=holdout, checks=checks,
                              simulator=simulator, steps=journey_steps(capabilities(adapter).steps))
    inputs = result.pop("control_inputs", result.get("events"))
    if touched := _skill_touches(inputs):
        result.update({"score": None, "status": "control-contaminated", "touched": touched})
    return result
