"""Decode line-delimited Codex execution events."""
from __future__ import annotations

import re
from typing import cast

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, loads_untrusted, mapping
from skillz_experiments.evaluation import evaluate


def parse_events(stdout: str) -> list[dict[str, object]]:
    """Read one JSON object per line without splitting raw Unicode separators."""
    events: list[dict[str, object]] = []
    for line in re.split(r"[\r\n]", stdout):
        if not line.strip():
            continue
        try:
            events.append(mapping(loads_untrusted(line)))
        except ValueError:
            raise RuntimeError("invalid Codex JSON event stream") from None
    return events


def error_messages(events: list[dict[str, object]]) -> list[str]:
    messages: list[str] = []
    for event in events:
        if event.get("type") not in {"error", "turn.failed"}:
            continue
        error = event.get("error")
        message = mapping(cast(object, error)).get("message") if isinstance(error, dict) else event.get("message")
        if isinstance(message, str):
            messages.append(message)
    return messages


def last_turn_failed(events: list[dict[str, object]]) -> str | None:
    """Return the message of the last `turn.failed` event, or None when there is none."""
    for event in reversed(events):
        if event.get("type") != "turn.failed":
            continue
        error = event.get("error")
        message = mapping(cast(object, error)).get("message") if isinstance(error, dict) else event.get("message")
        if isinstance(message, str):
            return message
    return None


# The items that are tool calls. `codex exec` and the app server spell the type and the keys in different cases.
_TOOL_ITEMS = frozenset({"commandexecution", "filechange", "mcptoolcall", "dynamictoolcall", "collabtoolcall",
                         "collabagenttoolcall", "imageview", "websearch"})


def with_trial_facts(result: dict[str, object], candidate: Candidate | None, case: Case | None, *, complete: bool = True) -> dict[str, object]:
    """Return the result of one call. A task call also gets its `trace_summary`; a judge call, which has no case, does not."""
    events = cast(list[dict[str, object]], result["events"])
    return result if case is None else result | trial_facts(events, candidate, complete=complete)


def trial_facts(events: list[dict[str, object]], candidate: Candidate | None, *, agent_turns: int = 1,
                complete: bool = True) -> dict[str, object]:
    """Return the `trace_summary` of a trial whose events are Codex items. No such event tells the number of model messages.

    `complete` is False for the command harness, whose events hold the commands only.
    """
    calls: list[dict[str, object]] = []
    for event in events:
        if event.get("type") != "item.completed" and event.get("method") != "item/completed":
            continue
        holder = event.get("params", event)
        item = cast(dict[str, object], holder).get("item") if isinstance(holder, dict) else None
        fields = {key.replace("_", "").lower(): value for key, value in cast(dict[str, object], item).items()} if isinstance(item, dict) else {}
        kind = str(fields.get("type")).replace("_", "").lower()
        if kind in _TOOL_ITEMS:
            code = fields.get("exitcode")
            calls.append({"tool": "shell" if kind == "commandexecution" else kind, "input": {"command": fields.get("command")},
                          "cwd": fields.get("cwd"), "output": fields.get("aggregatedoutput"),
                          "error": code != 0 if isinstance(code, int) else None})
    return {"trace_summary": evaluate.trace_summary(calls, candidate, agent_turns=agent_turns, complete=complete)}
