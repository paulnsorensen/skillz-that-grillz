"""The cache-creation tokens of a whole outcome. `_audit.combined_usage` adds up only the three counts that every adapter reports."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from functools import wraps
from typing import ParamSpec, cast

P = ParamSpec("P")
KEY = "cache_creation_tokens"
PARTS = ("task_usage", "simulator_usage", "judge_usage")


def with_cache_creation(total: Mapping[str, object], parts: Sequence[Mapping[str, object]]) -> dict[str, object]:
    """Return `total` with the cache-creation tokens of `parts`.

    The count is None when a part does not know its own, and absent when no part reports the field.
    """
    counts = [part[KEY] for part in parts if KEY in part]
    if not counts:
        return dict(total)
    known = [count for count in counts if type(count) is int]
    return {**total, KEY: sum(known) if len(known) == len(parts) else None}


def totals_cache_creation(score: Callable[P, dict[str, object]]) -> Callable[P, dict[str, object]]:
    """Complete the total `usage` of each judged outcome of `score` from its task, simulator, and judge usage.

    A part whose counts are all zero made no call, such as the simulator of a one-turn journey, so it adds nothing.
    """
    @wraps(score)
    def scored(*args: P.args, **kwargs: P.kwargs) -> dict[str, object]:
        result = score(*args, **kwargs)
        found = [cast(dict[str, object], result[name]) for name in PARTS if isinstance(result.get(name), dict)]
        parts = [part for part in found if any(count != 0 for count in part.values())]
        if "task_usage" in result and isinstance(result.get("usage"), dict):
            result["usage"] = with_cache_creation(cast(dict[str, object], result["usage"]), parts)
        return result
    return scored
