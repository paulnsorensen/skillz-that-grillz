"""What a finished Claude Code call reports beyond its answer: cost, model, CLI version, and, for a control call, tool uses."""
from __future__ import annotations

import sys
from typing import NamedTuple, cast

from skillz_experiments._cases import mapping
from skillz_experiments.evaluation import usage
from skillz_experiments.harness._claude._pairs import tool_pairs


class Receipt(NamedTuple):
    """What one finished Claude Code process reports of its spend. `usd` and `model` are None when it does not report them."""

    role: str
    calls: int
    usd: float | None
    model: str | None


def _amount(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= sys.float_info.max:
        return None
    return float(value)


def reported_cost(events: list[dict[str, object]]) -> float | None:
    """Return the dollars that one Claude Code process reports for all its turns, or None when they are not known.

    Each `result` event holds `total_cost_usd` as the running total of the process, so the last one is the cost and a sum
    counts the early turns again. The total starts over after a `/clear`, which also starts a new `session_id`, and the
    last result of a crash can hold zero. In each of these cases the last value is a part of the spend, not the spend.
    Source: https://code.claude.com/docs/en/agent-sdk/cost-tracking, "Track costs in streaming input mode".
    """
    results = [event for event in events if event.get("type") == "result"]
    totals = [_amount(event.get("total_cost_usd")) for event in results]
    if not totals or (last := totals[-1]) is None:
        return None
    session = results[-1].get("session_id")
    if session is not None and not isinstance(session, str):
        return None
    if any(event.get("session_id") != session for event in results):
        return None
    known = [total for total in totals if total is not None]
    crashed = last == 0 and results[-1].get("is_error") is True
    return None if crashed or known != sorted(known) else last


def priced(receipts: list[Receipt], role: str, events: list[dict[str, object]], calls: int = 1) -> list[dict[str, object]]:
    """Add the receipt of one process that made `calls` claimed calls for `role`. Return `events`.

    Price before any check that can raise.
    """
    results = [event for event in events if event.get("type") == "result"]
    receipts.append(Receipt(role, calls, reported_cost(events), resolved_model(results[-1]) if results else None))
    return events


def resolved_model(final: dict[str, object]) -> str | None:
    """Return the model ID that answered, or None. `final` is the last `result` event.

    `modelUsage` can list a small side model too, so this is the model with the highest cost, then output tokens.
    """
    reported = final.get("modelUsage")
    if not isinstance(reported, dict) or not reported:
        return None
    models = cast(dict[str, object], reported)

    def weight(name: str) -> tuple[float, float]:
        row = models[name]
        counts = cast(dict[str, object], row) if isinstance(row, dict) else {}
        return _amount(counts.get("costUSD")) or 0.0, _amount(counts.get("outputTokens")) or 0.0

    return max(models, key=weight)


def call_facts(final: dict[str, object], events: list[dict[str, object]]) -> dict[str, object]:
    """Return `cost_usd`, `model`, and `cli_version`, each only when Claude Code reports it.

    The `result` events hold the cost, and the final one holds `modelUsage`. The `init` event holds the Claude Code version.
    """
    facts: dict[str, object] = {}
    for event in events:
        version = event.get("claude_code_version")
        if event.get("type") == "system" and event.get("subtype") == "init" and isinstance(version, str) and version:
            facts["cli_version"] = version
    reported = {"cost_usd": reported_cost(events), "model": resolved_model(final)}
    return facts | {name: value for name, value in reported.items() if value is not None}


def call_usage(trace: list[dict[str, object]]) -> dict[str, int | None]:
    """Return the token counts of a trace, with the cache-creation tokens that its input count holds.

    `cache_creation_tokens` is None when a turn does not report the count.
    """
    turns = [mapping(event["usage"]).get("cache_creation_tokens") for event in trace if event.get("type") == "turn.completed"]
    counts = [count for count in turns if type(count) is int]
    return usage(trace) | {"cache_creation_tokens": sum(counts) if counts and len(counts) == len(turns) else None}


def tool_uses(events: list[dict[str, object]]) -> list[dict[str, object]]:
    """Return one trace item for each tool use, with its input. `event_trace` keeps Bash calls only."""
    return [{"type": "item.completed", "item": {"type": "tool_use", "tool": use.get("name"), "input": use.get("input")}}
            for use, result in tool_pairs(events) if result is None]
