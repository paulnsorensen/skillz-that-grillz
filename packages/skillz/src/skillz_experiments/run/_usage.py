"""The tokens, the latency, and the requested model of each role, added up over the outcomes of a run."""
from __future__ import annotations

from typing import cast

from skillz_experiments.run._record_fields import record_outcomes

_TOKEN_FIELDS = {"input_tokens": "input_tokens", "cached_tokens": "cached_input_tokens",
                 "cache_creation_tokens": "cache_creation_tokens", "output_tokens": "output_tokens"}


def _number(value: object) -> int | float | None:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _total(values: list[int | float | None]) -> int | float | None:
    """Return the sum of the numbers in `values`, or None when it holds none."""
    present = [value for value in values if value is not None]
    return sum(present) if present else None


def _model(record: dict[str, object], role: str) -> str | None:
    """Return the model that `role` runs on. A run without a simulator role simulates on the judge model.

    The frozen harness identity names the model of each role. A run without one falls back to the record fields.
    """
    harness = record.get("harness")
    entry = cast(dict[str, object], harness).get(role) if isinstance(harness, dict) else None
    named = cast(dict[str, object], entry).get("model") if isinstance(entry, dict) else None
    if isinstance(named, str):
        return named
    if role == "simulator":
        return _model(record, "judge")
    candidates = ([record.get("judge_model"), record.get("judge_model_flag"), record.get("model")] if role == "judge"
                  else [record.get("model")])
    return next((item for item in candidates if isinstance(item, str)), None)


def usage_by_role(record: dict[str, object]) -> dict[str, object]:
    """Sum the recorded spend of each role over the outcomes that carry its usage key.

    An exact-json outcome has no `task_usage`, so its `usage` counts as task usage. A token or latency field is
    None when no outcome of the role carries a number for it. A role without outcomes has no model.
    """
    found: dict[str, list[tuple[object, object]]] = {"task": [], "reflection": [], "judge": [], "simulator": []}
    for item in record_outcomes(record):
        if item.get("split") == "reflection":
            if isinstance(item.get("usage"), dict):
                found["reflection"].append((item["usage"], item.get("latency_seconds")))
            continue
        if item.get("status") == "candidate-contract-rejected":
            continue
        task_key = "task_usage" if "task_usage" in item else "usage"
        if isinstance(item.get(task_key), dict):
            found["task"].append((item[task_key], item.get("latency_seconds")))
        if isinstance(item.get("judge_usage"), dict):
            found["judge"].append((item["judge_usage"], item.get("judge_latency_seconds")))
        if isinstance(item.get("simulator_usage"), dict):
            found["simulator"].append((item["simulator_usage"], None))
    result: dict[str, object] = {}
    for role, entries in found.items():
        report: dict[str, object] = {"outcomes": len(entries)}
        for name, key in _TOKEN_FIELDS.items():
            report[name] = _total([_number(cast(dict[str, object], usage).get(key))
                                   for usage, _ in entries if isinstance(usage, dict)])
        report["latency_seconds"] = _total([_number(latency) for _, latency in entries])
        report["model"] = _model(record, role) if entries else None
        result[role] = report
    return result
