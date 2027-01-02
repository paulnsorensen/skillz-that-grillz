"""The parts of a finished journey that both arms read: the data for the gate and the judge, and the simulator usage."""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import cast

from skillz_experiments import _audit
from skillz_experiments.evaluation._trace import blind_steps
from skillz_experiments.evaluation._usage import with_cache_creation


def journey_data(result: dict[str, object], steps: Callable[[list[dict[str, object]]], list[dict[str, object]]] | None,
                 blind_skill: str | None = None) -> dict[str, object]:
    """Take the journey keys out of a `converse` result.

    `blind_skill` names a staged skill that the judge must not see. The checks still read every step.
    """
    raw = cast(list[dict[str, object]], result.pop("raw_events"))
    rendered = None if steps is None else steps(raw)
    journey: dict[str, object] = {
        "transcript": result.pop("transcript"), "trace": raw, "steps": rendered,
        "workspace": result.get("workspace", ""), "hidden": result.pop("hidden_files", {}),
        "unread": result.pop("unread_files", {})}
    if blind_skill is not None and rendered is not None:
        journey["judge_steps"] = blind_steps(rendered, blind_skill)
    return journey


def simulated_usage(spent: Sequence[dict[str, object]]) -> dict[str, object]:
    """Add up the usage of the simulator calls of one journey."""
    total: dict[str, object] = {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0}
    for used in spent:
        total = dict(_audit.combined_usage(total, used))
    return with_cache_creation(total, spent)
