"""Read one named development observation. Never consult run.json or re-run a model."""
from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path
from typing import cast

from skillz_experiments import _graders
from skillz_experiments._cases import MET_LEVEL, Case, Criterion, case_criteria, digest, loads_untrusted, mapping
from skillz_experiments._records import conformance, development_key, read_text, required_progress


def observation_keys(row: dict[str, object]) -> list[str | None]:
    values = row.get("observations")
    if not isinstance(values, list) or len(cast(list[object], values)) != 2:
        raise ValueError("expected two development observation slots")
    keys: list[str | None] = []
    for key in cast(list[object], values):
        if key is not None and (not isinstance(key, str) or not re.fullmatch("[a-f0-9]{64}", key)):
            raise ValueError("invalid observation key")
        keys.append(key)
    if keys[0] and keys[0] == keys[1]:
        raise ValueError("duplicate observation key")
    return keys


def within_score_bounds(criteria: tuple[Criterion, ...] | None, required: dict[str, int], score: float) -> bool:
    """Check whether the required grades and any optional grades can yield this score."""
    if criteria is None:
        # A changed case tells us nothing about the original number of optional criteria.
        weakest = min(required.values())
        if weakest <= 2:
            return score == 0
        return score > 0 and (score < 1 or weakest == MET_LEVEL)
    # Each criterion contributes whole points, even when the grader's mean rounds slightly.
    points = score * ((MET_LEVEL - 1) * len(criteria))
    if not math.isclose(points, round(points)):
        return False
    low, high = (_graders.score_levels(criteria, {c.id: required.get(c.id, optional) for c in criteria})
                 for optional in (1, MET_LEVEL))
    # Python versions can round the sum differently. Keep the zero bound exact.
    return low <= score <= high or math.isclose(score, low) or math.isclose(score, high)


def _levels(given: dict[str, object], ids: tuple[str, ...]) -> dict[str, int]:
    if given.keys() != set(ids):
        raise ValueError("criterion IDs do not match the journey rubric")
    validated: dict[str, int] = {}
    for name, level in given.items():
        if type(level) is not int or level not in _graders.LEVELS:
            raise ValueError("criterion levels must be integers from 1 to 4")
        validated[name] = level
    return validated


def _receipts(value: object) -> dict[str, int]:
    if not isinstance(value, list):
        raise ValueError("invalid decision receipts")
    counts: Counter[str] = Counter()
    for receipt in cast(list[object], value):
        status = mapping(receipt).get("status")
        if not isinstance(status, str) or status not in ("pass", "fail", "unknown"):
            raise ValueError("invalid decision status")
        counts[status] += 1
    return dict(counts)


def regrade(root: Path, index: dict[str, object], row: dict[str, object], case: Case, request: Path) -> dict[str, object]:
    if case.journey is None or case.split == "holdout":
        raise ValueError("regrading requires a development journey")
    data = mapping(loads_untrusted(read_text(request.parent, request.name, 65_536)))
    key = data.get("observation")
    keys = observation_keys(row)
    if not isinstance(key, str) or key not in keys or data.keys() - {"observation", "levels"}:
        raise ValueError("name one recorded observation for this case and optional replacement levels")
    slot = keys.index(key)
    entry = mapping(loads_untrusted(read_text(root, f"observation-{key}.json", 131_072)))
    identity = mapping(index.get("identity"))
    if (identity.keys() != {"engine_hash", "environment_hash", "judge_hash", "harness_hash"}
            or not all(isinstance(value, str) and value for value in identity.values())):
        raise ValueError("incomplete observation identity")
    expected = {name: index[name] for name in ("run_id", "seed_hash", "contract_hash", "identity")}
    expected.update({"case_id": case.identifier, "key": development_key(case), "split": case.split,
                     "repeat": slot, "version": 1})
    if digest(entry) != key or any(entry.get(k) != value for k, value in expected.items()):
        raise ValueError("observation differs from the development baseline")
    evidence = mapping(entry.get("evidence"))
    criteria = case_criteria(case.expected, case.identifier)
    ids = tuple(criterion.id for criterion in criteria)
    prompt = evidence.get("prompt")
    schema = _graders.judge_schema(ids)
    if isinstance(prompt, str) and evidence.get("schema") == schema:
        mode = "judge-input"
        observed: dict[str, object] = {"prompt": prompt, "schema": schema}
    elif "prompt" not in evidence and evidence.get("schema_hash") == digest(schema):
        mode = "grades-only"
        observed = {"schema_hash": digest(schema)}
    else:
        raise ValueError("judge schema differs from the recorded rubric")
    if evidence.get("digest") != digest(observed):
        raise ValueError("invalid judge evidence digest")
    original = _levels(mapping(evidence.get("levels")), ids)
    score = _graders.score_levels(criteria, original)
    if score != evidence.get("score") or score != cast(list[float], row["scores"])[slot]:
        raise ValueError("original score differs from the development baseline")
    levels = _levels(mapping(data["levels"]), ids) if "levels" in data else original
    required = [levels[c.id] for c in criteria if c.must]
    decisions = _receipts(entry.get("decisions"))
    return {"observation": key, "evidence": mode, "new_trials": 0, "original_score": score,
            "strict_score": _graders.score_levels(criteria, levels),
            "required_progress": required_progress(required) if required else None,
            "conformance": conformance(required, decisions), "decision_counts": decisions}
