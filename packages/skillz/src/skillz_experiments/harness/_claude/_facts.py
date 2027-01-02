"""What a finished Claude Code call reports beyond its answer: cost, model, CLI version, and what its agent did."""
from __future__ import annotations

import sys
from typing import cast

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case
from skillz_experiments.evaluation import evaluate
from skillz_experiments.harness._claude._pairs import blocks, tool_pairs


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


def priced(prices: list[tuple[int, float]], events: list[dict[str, object]], calls: int = 1) -> list[dict[str, object]]:
    """Add the reported cost of one process that made `calls` claimed calls to `prices`. Return `events`.

    A process with no known cost adds nothing, so its calls stay unpriced. Price before any check that can raise.
    """
    if (cost := reported_cost(events)) is not None:
        prices.append((calls, cost))
    return events


def call_facts(final: dict[str, object], events: list[dict[str, object]]) -> dict[str, object]:
    """Return `cost_usd`, `model`, and `cli_version`, each only when Claude Code reports it.

    The `result` events hold the cost, and the final one holds `modelUsage`. The `init` event holds the Claude Code version.
    `modelUsage` can list a small side model too, so `model` is the one with the highest cost, then output tokens.
    """
    facts: dict[str, object] = {}
    for event in events:
        version = event.get("claude_code_version")
        if event.get("type") == "system" and event.get("subtype") == "init" and isinstance(version, str) and version:
            facts["cli_version"] = version
    cost = reported_cost(events)
    if cost is not None:
        facts["cost_usd"] = cost
    reported = final.get("modelUsage")
    if isinstance(reported, dict) and reported:
        models = cast(dict[str, object], reported)

        def weight(name: str) -> tuple[float, float]:
            row = models[name]
            counts = cast(dict[str, object], row) if isinstance(row, dict) else {}
            return _amount(counts.get("costUSD")) or 0.0, _amount(counts.get("outputTokens")) or 0.0

        facts["model"] = max(models, key=weight)
    return facts


def tool_uses(events: list[dict[str, object]]) -> list[dict[str, object]]:
    """Return one trace item for each tool use, with its input. `event_trace` keeps Bash calls only."""
    return [{"type": "item.completed", "item": {"type": "tool_use", "tool": use.get("name"), "input": use.get("input")}}
            for use, result in tool_pairs(events) if result is None]


def trial_facts(final: dict[str, object], events: list[dict[str, object]], candidate: Candidate | None,
                case: Case | None) -> dict[str, object]:
    """Return the `call_facts`, and for a task call the `trace_summary` of what the agent did."""
    return call_facts(final, events) | ({} if case is None else {"trace_summary": evaluate.trace_summary(
        _calls(events), candidate, agent_turns=sum(event.get("type") == "result" for event in events),
        model_turns=_model_turns(events))})


def _model_turns(events: list[dict[str, object]]) -> int | None:
    """Count the model messages by their IDs, or return None when one has no ID. One message can span several events."""
    messages = [event.get("message") for event in events if event.get("type") == "assistant"]
    found = [cast(dict[str, object], message).get("id") if isinstance(message, dict) else None for message in messages]
    return len(set(found)) if found and all(isinstance(identifier, str) for identifier in found) else None


def _calls(events: list[dict[str, object]]) -> list[dict[str, object]]:
    """List each tool use with the text of its result. The text is None when there is no result or it is not only text."""
    calls: dict[int, dict[str, object]] = {}
    for use, result in tool_pairs(events):
        call = calls.setdefault(id(use), {"tool": use.get("name"), "input": use.get("input"), "output": None, "error": None})
        if result is not None:
            content = result.get("content")
            parts = [block.get("text") if block.get("type") == "text" else None for block in blocks(content)]
            texts = [part for part in parts if isinstance(part, str)]
            output = content if isinstance(content, str) else "\n".join(texts) if parts and len(texts) == len(parts) else None
            call |= {"output": output, "error": result.get("is_error") is True}
    return list(calls.values())
