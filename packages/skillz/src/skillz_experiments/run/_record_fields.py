"""Typed readers for the fields of a run record, and the run phases.
"""
from __future__ import annotations

import random
from collections.abc import Collection, Mapping
from typing import cast

from skillz_experiments._cases import MET_LEVEL, Case, Criterion, case_criteria, mapping
from skillz_experiments._graders import score_levels
from skillz_experiments._records import open_check

# The phases in order. The phase of a record is one of them.
PHASES = ("prepared", "searched", "gated", "replayed", "complete")

# The phases after the gate. A run in one of them makes no model call without a deadline check.
POST_GATE_PHASES = ("gated", "replayed")


def unique_json_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def subset_indices(seed: int, count: int) -> tuple[int, ...]:
    """Return the positions of the validation cases that `--val-policy subset` scores during search, in order."""
    chosen = set(random.Random(seed).sample(range(count), (count + 1) // 2))
    return tuple(index for index in range(count) if index in chosen)


def differences(recorded: object, observed: object, name: str = "") -> list[str]:
    """Name each preflight evidence key whose value differs, with both values. Keys sit in dotted paths."""
    if isinstance(recorded, dict) and isinstance(observed, dict):
        before, after = cast(dict[str, object], recorded), cast(dict[str, object], observed)
        return [line for key in sorted(set(before) | set(after))
                for line in differences(before.get(key), after.get(key), f"{name}.{key}" if name else key)]
    return [] if recorded == observed else [f"{name} (recorded {str(cast(object, recorded))[:80]!r}, observed {str(observed)[:80]!r})"]


def field(record: dict[str, object], key: str) -> object:
    if key not in record:
        raise ValueError(f"run record lacks {key}")
    return record[key]


def text_field(record: dict[str, object], key: str) -> str:
    value = field(record, key)
    if not isinstance(value, str):
        raise ValueError(f"run record field {key} must be text")
    return value


def judge_flag(record: dict[str, object]) -> str | None:
    """Return the frozen `--judge-model` value, or None when the first run passed none."""
    value = record.get("judge_model_flag")
    if value is not None and not isinstance(value, str):
        raise ValueError("run record field judge_model_flag must be text or null")
    return value


def number_field(record: dict[str, object], key: str) -> float:
    value = field(record, key)
    if type(value) not in (int, float):
        raise ValueError(f"run record field {key} must be a number")
    return cast(float, value)


def int_field(record: dict[str, object], key: str, default: int | None = None) -> int:
    """Read a nonnegative integer. A missing key yields `default` when one is given."""
    if default is not None and key not in record:
        return default
    value = field(record, key)
    if type(value) is not int or value < 0:
        raise ValueError(f"run record field {key} must be a nonnegative integer")
    return value


def count_map(value: object) -> dict[str, float]:
    """Load a recorded map of role to count or seconds. A missing map is empty."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("run record role counts must map roles to nonnegative numbers")
    loaded: dict[str, float] = {}
    for key, item in cast(dict[object, object], value).items():
        if not isinstance(key, str) or type(item) not in (int, float) or cast(float, item) < 0:
            raise ValueError("run record role counts must map roles to nonnegative numbers")
        loaded[key] = float(cast(float, item))
    return loaded


def recorded_rejections(record: dict[str, object]) -> dict[str, set[str]]:
    """Load the rejected proposal digests per rule from the record. They hold no case text."""
    recorded = mapping(record.get("leakage_rejected", {}))
    found: dict[str, set[str]] = {}
    for rule, keys in recorded.items():
        if not isinstance(keys, list) or not all(isinstance(key, str) for key in cast(list[object], keys)):
            raise ValueError("run record field leakage_rejected must map rules to lists of text")
        found[rule] = set(cast(list[str], keys))
    return found


def record_outcomes(record: dict[str, object]) -> list[dict[str, object]]:
    value = field(record, "outcomes")
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in cast(list[object], value)):
        raise ValueError("run record field outcomes must be a list of objects")
    return cast(list[dict[str, object]], value)


def criterion_levels(item: dict[str, object]) -> dict[str, int]:
    """Return the criterion levels (1 to 4) that the judged outcome `item` stores. Anything else yields nothing."""
    criteria = item.get("criteria")
    if not isinstance(criteria, dict):
        return {}
    found: dict[str, int] = {}
    for name, verdict in cast(dict[str, object], criteria).items():
        level = cast(dict[str, object], verdict).get("level") if isinstance(verdict, dict) else None
        if type(level) is int and 1 <= level <= MET_LEVEL:
            found[name] = level
    return found


def _unit_grade(value: object) -> float | None:
    return float(cast(float, value)) if type(value) in (int, float) and 0 <= cast(float, value) <= 1 else None


def judged_levels(criteria: tuple[Criterion, ...], item: dict[str, object]) -> dict[str, int] | None:
    """Return levels only when a complete numeric judgment agrees with the rubric."""
    if item.get("status") or item.get("gate_fault"):
        return None
    judge = _unit_grade(_grade(item, "judge"))
    levels = criterion_levels(item)
    if (judge is None or judge != _unit_grade(item.get("score"))
            or not criteria or levels.keys() != {check.id for check in criteria}):
        return None
    return levels if judge == score_levels(criteria, levels) else None


def _grade(item: dict[str, object], kind: str) -> object:
    scores = item.get("scores")
    return cast(dict[str, object], scores).get(kind) if isinstance(scores, dict) else None


def required_progress(levels: Collection[int]) -> float:
    return sum(level - 1 for level in levels) / ((MET_LEVEL - 1) * len(levels))


def required_result(levels: Collection[int], decisions: Mapping[str, object]) -> str:
    """A high rubric grade cannot excuse a contradictory or unobserved explicit handoff."""
    if not levels:
        return "unknown"
    if min(levels) < MET_LEVEL or decisions.get("fail"):
        return "fail"
    return "unknown" if decisions.get("unknown") else "pass"


def journey_scores(case: Case, item: dict[str, object]) -> dict[str, object]:
    """Separate observed development grades from full journey conformance."""
    if case.journey is None or case.split not in ("train", "validation"):
        return {}
    criteria = case_criteria(case.expected, case.identifier)
    levels = criterion_levels(item)
    required = {check.id: levels.get(check.id) for check in criteria if check.must}
    score = _unit_grade(item.get("score"))
    command = _unit_grade(_grade(item, "command"))
    progress = None
    conformance = "unknown"
    if not item.get("gate_fault") and required:
        if command is not None and command < 1:
            conformance = "fail"
        if command is not None and command > 0 and judged_levels(criteria, item) is not None:
            observed = [levels[name] for name in required]
            progress = required_progress(observed)
            if command == 1:
                conformance = required_result(observed, mapping(item.get("decision_counts", {})))
                if conformance == "pass" and open_check(item):
                    conformance = "unknown"
    return {"required_levels": required, "required_progress": progress,
            "conformance": conformance, "strict_score": score}


def journey_progress(case: Case, item: dict[str, object]) -> dict[str, object]:
    """Return a training diagnostic only for a complete journey judgment, including the optional grades."""
    if case.split != "train" or case.journey is None:
        return {}
    command = _unit_grade(_grade(item, "command"))
    if command is None or command == 0:
        return {}
    criteria = case_criteria(case.expected, case.identifier)
    levels = judged_levels(criteria, item)
    if levels is None:
        return {}
    required = {check.id: levels[check.id] for check in criteria if check.must}
    if not required:
        return {"required_levels": {}}
    return {"required_levels": required, "required_progress": required_progress(required.values())}


def phase(record: dict[str, object]) -> str:
    return text_field(record, "phase")
