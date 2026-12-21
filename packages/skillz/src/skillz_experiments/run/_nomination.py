"""Opt-in nomination for confirmation. Only the unchanged holdout gate decides acceptance."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from skillz_experiments._cases import MET_LEVEL, Case, case_criteria, mapping
from skillz_experiments._graders import score_levels
from skillz_experiments._intake import IntakeCase
from skillz_experiments.run._plan import VALIDATION_REPEATS
from skillz_experiments.run._record_fields import criterion_levels, journey_scores, record_outcomes, text_field
from skillz_experiments.search import scored_runs

TRAIN_ONLY = "train-only"
VALIDATION_ONLY = "validation-only"
INSUFFICIENT_FAMILIES = "insufficient independent families"


def nomination_preview(visible: Sequence[Case]) -> dict[str, object]:
    """Count independent families per required ID, without consulting scores or holdouts."""
    families: dict[str, dict[str, set[str]]] = {}
    missing = 0
    for case in visible:
        criteria = case_criteria(case.expected, case.identifier) if case.journey is not None else ()
        required = [criterion.id for criterion in criteria if criterion.must]
        if case.split == "validation" and not required:
            missing += 1
        for name in required:
            by_split = families.setdefault(name, {"train": set(), "validation": set()})
            by_split[case.split].add(case.family)
    counts = {name: {split: len(group) for split, group in families[name].items()} for name in sorted(families)}
    covered = [name for name, sizes in counts.items()
               if not missing and sizes["train"] and sizes["validation"] >= 2]
    gaps = {name: reason for name, sizes in counts.items() if (reason := _gap(sizes)) is not None}
    return {"required_families": counts, "validation_without_required": missing,
            "covered_ids": covered, "gaps": gaps}


def _gap(sizes: Mapping[str, int]) -> str | None:
    if not sizes["validation"]:
        return TRAIN_ONLY
    if not sizes["train"]:
        return VALIDATION_ONLY
    return INSUFFICIENT_FAMILIES if sizes["validation"] == 1 else None


def _requires(case: Case | IntakeCase, target: str) -> bool:
    return case.journey is not None and any(
        c.must and c.id == target for c in case_criteria(case.expected, case.identifier))


def check_nomination(cases: Sequence[Case | IntakeCase], target: str, objective: str, policy: object) -> None:
    if policy != "full" or objective not in ("quality", "journey-progress"):
        raise ValueError("--nominate-on needs full validation and a quality or journey-progress objective")
    if not any(case.split == "train" and _requires(case, target) for case in cases):
        raise ValueError("--nominate-on needs the named required criterion in training")
    validation = [case for case in cases if case.split == "validation"]
    if any(case.journey is None or not any(c.must for c in case_criteria(case.expected, case.identifier))
           for case in validation):
        raise ValueError("--nominate-on needs required criteria on every validation journey")
    if len({case.family for case in validation if _requires(case, target)}) < 2:
        raise ValueError("--nominate-on needs the same required criterion in at least two validation families")


@dataclass(frozen=True)
class _Profile:
    required: dict[str, list[int]]
    strict: list[float]
    passes: int
    deliveries: list[int]

    def missed(self, target: str) -> bool:
        return target in self.required and max(self.required[target]) < MET_LEVEL

    def regressed(self, seed: _Profile) -> bool:
        # Repeat numbers identify slots, not shared model randomness. Compare the ordered observations.
        if any(a < 0 or a < b for a, b in zip(self.deliveries, seed.deliveries, strict=True)):
            return True
        if self.passes < seed.passes or any(a < b for a, b in zip(self.strict, seed.strict, strict=True)):
            return True
        return any(a < b for name, prior in seed.required.items()
                   for a, b in zip(self.required[name], prior, strict=True))


def _profile(case: Case, rows: Mapping[int, Mapping[str, object]]) -> _Profile | None:
    if set(rows) != set(range(VALIDATION_REPEATS)):
        return None
    criteria = case_criteria(case.expected, case.identifier)
    levels: dict[str, list[int]] = {c.id: [] for c in criteria if c.must}
    scores: list[float] = []
    passed = 0
    deliveries: list[int] = []
    for row in rows.values():
        item = dict(row)
        observed = journey_scores(case, item)
        if observed.get("required_progress") is None:
            return None
        grades = criterion_levels(item)
        score = score_levels(criteria, grades)
        if mapping(item["scores"]).get("command") != 1 or score != observed["strict_score"]:
            return None
        passed += observed["conformance"] == "pass"
        counts = mapping(item.get("decision_counts", {}))
        count = counts.get("pass", 0)
        deliveries.append(count if type(count) is int and not counts.keys() - {"pass"} else -1)
        scores.append(score)
        for name in levels:
            levels[name].append(grades[name])
    return _Profile({name: sorted(values) for name, values in levels.items()}, sorted(scores), passed, sorted(deliveries))


def _profiles(cases: Sequence[Case], outcomes: Sequence[Mapping[str, object]], identity: str) -> dict[str, _Profile]:
    rows = [item for item in outcomes if item.get("arm") == "search" and item.get("split") == "validation"
            and item.get("search_candidate") == identity]
    if len(rows) != len(cases) * VALIDATION_REPEATS:
        return {}
    by_case = scored_runs(rows).get(identity, {})
    profiles: dict[str, _Profile] = {}
    for case in cases:
        profile = _profile(case, by_case.get(case.identifier, {}))
        if profile is None:
            return {}
        profiles[case.identifier] = profile
    return profiles


def check_baseline(record: dict[str, object], cases: Sequence[Case], target: str) -> None:
    validation = [case for case in cases if case.split == "validation"]
    seed = _profiles(validation, record_outcomes(record), text_field(record, "seed_hash"))
    if not seed:
        raise ValueError("--nominate-on needs complete judged validation repeats with a passing command")
    if len({case.family for case in validation if seed[case.identifier].missed(target)}) < 2:
        raise ValueError("--nominate-on needs repeatable baseline misses in at least two validation families")


def nomination(validation: Sequence[Case], outcomes: Sequence[Mapping[str, object]], target: str,
               seed: str, challenger: str) -> dict[str, object]:
    """Require repeated repairs on the same cases, not two siblings or two different partial wins."""
    original = _profiles(validation, outcomes, seed)
    changed = _profiles(validation, outcomes, challenger)
    if not original or not changed:
        return {"eligible": False, "reason": "incomplete-validation"}
    repaired: set[str] = set()
    for case in validation:
        before, after = original[case.identifier], changed[case.identifier]
        if after.regressed(before):
            return {"eligible": False, "reason": "validation-regression"}
        if before.missed(target) and after.passes == VALIDATION_REPEATS:
            repaired.add(case.family)
    enough = len(repaired) >= 2
    return {"eligible": enough, "repaired_families": len(repaired),
            "reason": "repeated-repair" if enough else "insufficient-repairs"}
