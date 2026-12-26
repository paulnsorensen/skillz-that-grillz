"""Write the private report of the completed seed measurement."""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from statistics import mean
from typing import cast

from skillz_experiments._cases import Case, mapping
from skillz_experiments._records import DEVELOPMENT, development_key, write
from skillz_experiments.run._baseline import NOT_RUN, REPORT_NAME, unmet_criteria
from skillz_experiments.run._diagnosis import attempt
from skillz_experiments.run._export import criteria_flags, usage_by_role, zero_cases
from skillz_experiments.run._headroom import saturated
from skillz_experiments.run._observations import recording_identity
from skillz_experiments.run._record_fields import field, int_field, journey_scores
from skillz_experiments.search import unit_score


def _family_means(cases: Sequence[Case], scores: dict[str, list[float]]) -> dict[str, dict[str, float]]:
    """Return the family means of each split: the mean of the case means, over every case and both measured repeats."""
    grouped: dict[str, dict[str, list[float]]] = {"train": {}, "validation": {}, "holdout": {}}
    for case in cases:
        grouped[case.split].setdefault(case.family, []).append(mean(scores[case.identifier]))
    return {split: {family: mean(values) for family, values in families.items()} for split, families in grouped.items()}


def _saturated(headroom: Mapping[str, object]) -> dict[str, list[str]]:
    """Return the train and validation families that the `--search` too-easy rule calls saturated.

    Unlike the report means, the headroom means exclude floor cases. Both use the two measured repeats.
    """
    block = {name: mapping(entry) for name, entry in mapping(headroom["families"]).items()}
    return {split: sorted(name for name, entry in block.items()
                          if entry["split"] == split and saturated(cast(float, entry["mean"])))
            for split in ("train", "validation")}


def _diagnostics(measured: dict[str, list[dict[str, object]]], seed: str) -> dict[str, object]:
    # The train repeats have distinct storage arms but measure the same seed as one pair.
    rows = [{key: value for key, value in item.items() if key != "search_candidate"}
            | {"arm": "baseline", "candidate_hash": seed} for items in measured.values() for item in items]
    return {"criteria_flags": criteria_flags(rows), "zero_cases": zero_cases(rows)}


def development_reliability(trials: Mapping[str, list[str]]) -> dict[str, int]:
    """Count the reviewed baseline pairs, not search samples or confirmation repeats."""
    repeats = 2
    if any(len(pair) != repeats for pair in trials.values()):
        raise ValueError("development reliability needs two trials per case")
    counts = Counter(verdict for pair in trials.values() for verdict in pair)
    return {"trials_per_case": repeats, "cases": len(trials),
            "passed_every_trial": sum(pair.count("pass") == repeats for pair in trials.values()),
            "incomplete_cases": sum("unknown" in pair for pair in trials.values()),
            "trials": counts.total(), "passed_trials": counts["pass"], "failed_trials": counts["fail"],
            "incomplete_trials": counts["unknown"]}


def write_baseline_report(out: Path, record: dict[str, object], cases: Sequence[Case],
                          measured: dict[str, list[dict[str, object]]], seed: str,
                          headroom: Mapping[str, object]) -> dict[str, object]:
    """Write the report. `headroom` is the headroom block: it gives the saturated families and the seed signals.

    `calls`, `retries`, and `check_retries` are the spent counts. `check_retries` counts the contract-check timeouts
    that a retry absorbed. `approved_calls` and `estimate` are the approved ceiling and the plan.
    """
    scores = {name: [unit_score(item["score"]) for item in items] for name, items in measured.items()}
    estimate = mapping(field(record, "estimate"))
    report: dict[str, object] = NOT_RUN | {
        "sharing": "private-local-only",
        "exposed": record["exposed"],
        "cases": {case.identifier: {"split": case.split, "family": case.family, "scores": scores[case.identifier],
                                   "unmet": [unmet_criteria(item) for item in measured[case.identifier]]}
                  for case in cases},
        "family_means": _family_means(cases, scores),
        "saturated_families": _saturated(headroom),
        "warnings": headroom["warnings"],
        "unscorable": headroom["unscorable"],
        "calls": int_field(record, "calls"),
        "retries": int_field(record, "retries"),
        "check_retries": int_field(record, "check_retries", 0),
        "approved_calls": int_field(mapping(field(record, "budget")), "maximum"),
        "estimate": {key: estimate[key] for key in ("calls", "seconds")},
        "calls_by_role": record.get("calls_by_role"),
        "seconds_by_role": record.get("seconds_by_role"),
        "usage_by_role": usage_by_role(record),
    } | _diagnostics(measured, seed)
    trials: dict[str, list[str]] = {}
    if "passes" in record:
        report["passes"] = record["passes"]
        trials = cast(dict[str, list[str]], mapping(record["passes"])["trials"])
        report["development_reliability"] = development_reliability(trials)
    # Project the same two observations. A development check must never open the mixed-split report.
    development: dict[str, dict[str, object]] = {}
    for case in cases:
        if case.split not in ("train", "validation"):
            continue
        name = case.identifier
        row: dict[str, object] = {"key": development_key(case), "split": case.split, "scores": scores[name]}
        if case.journey is not None:
            grades = [journey_scores(case, item) for item in measured[name]]
            # A failed load ends a reviewed trial before grading. Missing grades cannot establish a pass.
            if name in trials:
                for grade, verdict in zip(grades, trials[name], strict=True):
                    if verdict == "fail":
                        grade["conformance"] = verdict
            row["journey_scores"] = grades
            if any("observation" in item for item in measured[name]):
                row["observations"] = [item.get("observation") for item in measured[name]]
        elif "measurement" in record:
            row["attempts"] = [attempt(case, item) for item in measured[name]]
            row["control_key"] = mapping(mapping(record["measurement"])["control_keys"])[name]
        development[name] = row
    index: dict[str, object] = {"version": 1, "run_id": record["run_id"], "seed_hash": seed,
                                "contract_hash": record["contract_hash"], "cases": development}
    if "target_hash" in record:
        index.update(target_hash=record["target_hash"], target_edit=record["target_edit"])
    if any("observations" in row for row in development.values()):
        index["identity"] = recording_identity(record)
    labels: dict[str, object] = {}
    if "measurement" in record:
        test = mapping(record["measurement"])
        labels = {"scope": test["scope"], "behavior": "measured", "layout": test["layout"],
                  "baseline_run": test["baseline_run"], "controls": test["controls"],
                  "prerequisites": mapping(record["preflight"]).get("prerequisites", {}),
                  "confirmation": "not-run", "improvement_claim": False}
        report.update(labels)
        index.update(labels)
    write(out / DEVELOPMENT, index)
    write(out / REPORT_NAME, report)
    if "measurement" not in record:
        return report
    # The private report retains full scores. Only development observations enter a repair conversation.
    return NOT_RUN | labels | {"cases": development, "exposed_count": len(cases), "calls": report["calls"],
                               "calls_by_role": report["calls_by_role"], "approved_calls": report["approved_calls"]}
