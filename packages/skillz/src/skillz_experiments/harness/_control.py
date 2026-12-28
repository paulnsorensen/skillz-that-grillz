"""The control arm: one task run with no skill, and the scan that proves the task never saw one."""
from __future__ import annotations

import re
from collections.abc import Iterator
from typing import cast

from skillz_experiments._cases import Case, CodedError
from skillz_experiments._contract import Contract
from skillz_experiments.evaluation import CheckMemo, evaluate
from skillz_experiments.harness._capabilities import run_with
from skillz_experiments.harness._roles import ADAPTERS, capabilities, supporting
from skillz_experiments.harness._steps import journey_steps
from skillz_experiments.harness._transport import Transport

CONTROL_UNSUPPORTED = "a control trial needs a task adapter that can run with no skill; "
# A `skills/` path, or a path that ends at a skill directory such as `.claude/skills`.
_SKILL_PATH = re.compile(r"(?<![\w-])skills/|/skills(?![\w.-])")
# The trace item fields that hold what a tool received. Tool output and agent messages are not inputs.
_INPUT_FIELDS = ("command", "input", "arguments", "changes", "path")
# In a mapping, only these keys name a file or a command. Other keys, such as `content`, hold free text.
_PATH_KEYS = frozenset({"args", "argv", "cmd", "command", "cwd", "directory", "file_path", "glob", "notebook_path",
                        "path", "paths", "uri", "url"})
# `pattern` names files for the `Glob` tool only. For `Grep`, it is a pattern of file content.
_GLOB_KEYS = _PATH_KEYS | {"pattern"}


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


def _skill_touches(events: object) -> int:
    """Count the trace items that call the `Skill` tool or give a tool an input that names a skill directory.

    `StructuredOutput` carries the answer, not a tool input, so it never counts.
    """
    count = 0
    for event in cast(list[object], events) if isinstance(events, list) else []:
        item = cast(dict[str, object], event).get("item") if isinstance(event, dict) else None
        if not isinstance(item, dict):
            continue
        fields = cast(dict[str, object], item)
        if fields.get("tool") == "StructuredOutput":
            continue
        keys = _GLOB_KEYS if fields.get("tool") == "Glob" else _PATH_KEYS
        count += fields.get("tool") == "Skill" or any(
            _SKILL_PATH.search(text) for name in _INPUT_FIELDS for text in _located(fields.get(name), True, keys))
    return count


def control_trial(adapter: str, task: Transport, judge: Transport, contract: Contract, case: Case, *, prompt: str | None,
                  holdout: bool, checks: CheckMemo, simulator: Transport | None = None) -> dict[str, object]:
    """Run one control trial on the task role `adapter`. A trace that touched a skill has no score."""
    if adapter not in ADAPTERS or not capabilities(adapter).control:
        raise CodedError("control-unsupported", CONTROL_UNSUPPORTED + run_with(supporting("control")))
    result = evaluate.control(task, judge, contract, case, prompt=prompt, holdout=holdout, checks=checks,
                              simulator=simulator, steps=journey_steps(capabilities(adapter).steps))
    if _skill_touches(result.get("events")):
        result.update({"score": None, "status": "control-contaminated"})
    return result
