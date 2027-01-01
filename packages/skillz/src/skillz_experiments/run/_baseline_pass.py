"""Score and checkpoint the seed slots that a baseline report needs."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import cast

from skillz_experiments._cases import Case, CodedError, Split, digest, mapping
from skillz_experiments._contract import Contract
from skillz_experiments._intake import SPLITS, IntakeCase
from skillz_experiments.evaluation import task_tokens
from skillz_experiments.run._baseline_report import write_baseline_report
from skillz_experiments.run._headroom import score_seed_slots, seed_headroom
from skillz_experiments.run._outcomes import holdout_unscored, is_failed, mean_tokens
from skillz_experiments.run._multi_pass import development_pass, require_ready
from skillz_experiments.run._record_fields import int_field, record_outcomes, text_field
from skillz_experiments.run._reproduce import reproduction_entry
from skillz_experiments.run._signals import warn
from skillz_experiments.run._state import RunState

BASELINE_REPEATS = 2


def baseline_splits(reviewed: bool) -> tuple[Split, ...]:
    """A reviewed baseline leaves the holdout untouched until confirmation."""
    return tuple(split for split in SPLITS if not reviewed or split != "holdout")


def baseline_preview(cases: Sequence[IntakeCase], splits: Sequence[Split]) -> list[IntakeCase]:
    """Keep deferred cases visible for review without promising to run them."""
    return [case if case.split in splits else replace(case, scored=False) for case in cases]


def baseline_slots(case: Case) -> tuple[tuple[str, int | None], tuple[str, int]]:
    if case.split == "train":
        return ("search", None), ("baseline", 1)
    arm = "baseline" if case.split == "holdout" else "search"
    return (arm, 0), (arm, 1)


def _scored(items: Sequence[dict[str, object]], seed: str) -> dict[tuple[object, object, object], dict[str, object]]:
    return {(item.get("arm"), item.get("case_id"), item.get("repeat")): item for item in items
            if (item.get("arm") == "search" and item.get("search_candidate") == seed and not is_failed(item))
            or (item.get("arm") == "baseline" and not holdout_unscored(item))}


def development_tokens(record: dict[str, object], cases: Sequence[Case]) -> float | None:
    """Require both original counts for every development case. Do not inspect holdout evidence."""
    scored = _scored(record_outcomes(record), text_field(record, "seed_hash"))
    counts: list[int | None] = []
    for case in cases:
        if case.split not in ("train", "validation"):
            continue
        for arm, repeat in baseline_slots(case):
            item = scored.get((arm, case.identifier, repeat))
            counts.append(None if item is None else task_tokens(item))
    return mean_tokens(counts, positive_only=True)


def check_reservations(record: dict[str, object]) -> None:
    """An unanswered development attempt is neither a missing job nor permission to repeat it."""
    if "reviewed_plan" not in record or record.get("plan_mode") != "baseline":
        return
    started = mapping(record.get("development_started", {}))
    scored = _scored(record_outcomes(record), text_field(record, "seed_hash"))
    unresolved = started.keys() - {digest(key) for key in scored}
    if unresolved:
        names = sorted({str(started[key]) for key in unresolved})
        raise CodedError("development-unresolved", f"no result for {', '.join(names)}; check provider charges "
                         + "before approving a new run; these attempts will not be retried automatically")

def check_development(record: dict[str, object], contract: Contract, cases: Sequence[Case],
                      objective: str, saving: float | None) -> None:
    """Use only the two original slots of each development case, never report.json."""
    visible = [case for case in cases if case.split != "holdout"]
    scored = _scored(record_outcomes(record), text_field(record, "seed_hash"))
    try:
        measured = {case.identifier: [scored[arm, case.identifier, repeat] for arm, repeat in baseline_slots(case)]
                    for case in visible}
    except KeyError:
        raise CodedError("run-record-tampered", "missing development observation") from None
    require_ready(record, objective, development_pass(contract, visible, measured, saving=saving))


def _headroom(state: RunState, cases: Sequence[Case],
              measured: dict[str, list[dict[str, object]]]) -> dict[str, object]:
    search_cases = [case for case in cases if case.split != "holdout"]
    # The optimizer reuses only one training slot. Baseline checks need both observations.
    reproduction = {case.identifier: reproduction_entry(case, measured[case.identifier])
                    for case in cases if case.regression}
    return seed_headroom(search_cases, measured, reproduction, state.statistics.min_token_saving is not None,
                         state.statistics)


def measure_baseline(state: RunState) -> dict[str, object]:
    """Resume missing seed slots, then publish the report before marking the measurement complete."""
    reviewed = "reviewed_plan" in state.record
    partial = state.record.get("partial") is True
    trials = int_field(state.record, "repeats") if partial else BASELINE_REPEATS
    cases = [case for split in baseline_splits(reviewed) for case in state.cases_for(split)]
    slots = {case.identifier: ([("baseline", repeat) for repeat in range(trials)] if partial else baseline_slots(case))
             for case in cases}
    with state.lock:
        scored = _scored(state.outcomes, state.seed.identity)
    score_seed_slots(state, [(case, arm, repeat) for case in cases for arm, repeat in slots[case.identifier]
                             if (arm, case.identifier, repeat) not in scored])
    with state.lock:
        scored = _scored(state.outcomes, state.seed.identity)
    measured = {case.identifier: [scored[key] for arm, repeat in slots[case.identifier]
                                  if (key := (arm, case.identifier, repeat)) in scored] for case in cases}
    state.record["exposed"] = sorted(name for name, items in measured.items() if items)
    missing = sum(trials - len(items) for items in measured.values())
    if missing:
        state.checkpoint()
        action = "check provider charges before retrying" if reviewed else "resume in the same run directory"
        raise CodedError("baseline-faulted", f"{missing} seed evaluations have no score; {action}")
    # A resume with every slot scored writes no checkpoint after its seed check. The report reads the record's counts.
    state.checkpoint()
    if partial:
        report = write_baseline_report(state.out, state.record, cases, measured, state.seed.identity, None)
        state.record["partial_finished"] = True
        state.checkpoint()
        return report
    headroom = _headroom(state, cases, measured)
    if reviewed:
        state.record["passes"] = development_pass(state.contract, cases, measured, saving=state.statistics.min_token_saving)
    report = write_baseline_report(state.out, state.record, cases, measured, state.seed.identity, headroom)
    warn(cast(list[str], headroom["warnings"]))
    state.record["headroom"] = headroom
    state.record["has_development_journeys"] = any(
        case.eligible and case.journey is not None and case.split != "holdout" for case in cases
    )
    state.checkpoint()
    return report
