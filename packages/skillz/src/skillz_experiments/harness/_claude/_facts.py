"""What a finished Claude Code call reports beyond its answer: cost, model, CLI version, and, for a control call, tool uses."""
from __future__ import annotations

import math
from typing import cast

from skillz_experiments.harness._claude._pairs import tool_pairs


def _amount(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        return None
    return float(value)


def call_facts(final: dict[str, object], events: list[dict[str, object]]) -> dict[str, object]:
    """Return `cost_usd`, `model`, and `cli_version`, each only when Claude Code reports it.

    The final `result` event holds the cost and `modelUsage`. The `init` event holds the Claude Code version.
    `modelUsage` can list a small side model too, so `model` is the one with the highest cost, then output tokens.
    """
    facts: dict[str, object] = {}
    for event in events:
        version = event.get("claude_code_version")
        if event.get("type") == "system" and event.get("subtype") == "init" and isinstance(version, str) and version:
            facts["cli_version"] = version
    cost = _amount(final.get("total_cost_usd"))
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


def call_identity(final: dict[str, object], events: list[dict[str, object]]) -> dict[str, object]:
    """Return the `model` and `cli_version` of `call_facts`: what a journey reports about its conversation."""
    return {key: value for key, value in call_facts(final, events).items() if key != "cost_usd"}

def tool_uses(events: list[dict[str, object]]) -> list[dict[str, object]]:
    """Return one trace item for each tool use, with its input. `event_trace` keeps Bash calls only."""
    return [{"type": "item.completed", "item": {"type": "tool_use", "tool": use.get("name"), "input": use.get("input")}}
            for use, result in tool_pairs(events) if result is None]
