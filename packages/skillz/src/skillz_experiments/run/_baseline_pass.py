"""Score and checkpoint the seed slots that a baseline report needs."""
from __future__ import annotations

from collections.abc import Sequence
from typing import cast

from skillz_experiments._cases import Case, CodedError, Split, digest, mapping
from skillz_experiments._contract import Contract
from skillz_experiments.run._baseline_report import write_baseline_report
from skillz_experiments.run._headroom import score_seed_slots, seed_headroom
from skillz_experiments.run._outcomes import holdout_unscored, is_failed
from skillz_experiments.run._multi_pass import development_pass, require_ready
from skillz_experiments.run._record_fields import record_outcomes, text_field
from skillz_experiments.run._reproduce import reproduction_entry
from skillz_experiments.run._signals import warn
from skillz_experiments.run._state import RunState

_SPLITS: tuple[Split, ...] = ("train", "validation", "holdout")


def _slots(case: Case) -> tuple[tuple[str, int | None], tuple[str, int]]:
    if case.split == "train":
        return ("search", None), ("baseline", 1)
    arm = "baseline" if case.split == "holdout" else "search"
    return (arm, 0), (arm, 1)


def _scored(items: Sequence[dict[str, object]], seed: str) -> dict[tuple[object, object, object], dict[str, object]]:
    return {(item.get("arm"), item.get("case_id"), item.get("repeat")): item for item in items
            if (item.get("arm") == "search" and item.get("search_candidate") == seed and not is_failed(item))
            or (item.get("arm") == "baseline" and not holdout_unscored(item))}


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
    """Use only the two original slots of each development case, never report.json or a regrade."""
    visible = [case for case in cases if case.split != "holdout"]
    scored = _scored(record_outcomes(record), text_field(record, "seed_hash"))
    try:
        measured = {case.identifier: [scored[arm, case.identifier, repeat] for arm, repeat in _slots(case)]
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
    """Resume missing seed slots, then publish the report before checkpointing headroom as complete."""
    reviewed = "reviewed_plan" in state.record
    cases = [case for split in _SPLITS if not reviewed or split != "holdout" for case in state.cases_for(split)]
    with state.lock:
        scored = _scored(state.outcomes, state.seed.identity)
    score_seed_slots(state, [(case, arm, repeat) for case in cases for arm, repeat in _slots(case)
                             if (arm, case.identifier, repeat) not in scored])
    with state.lock:
        scored = _scored(state.outcomes, state.seed.identity)
    measured = {case.identifier: [scored[key] for arm, repeat in _slots(case)
                                  if (key := (arm, case.identifier, repeat)) in scored] for case in cases}
    state.record["exposed"] = sorted(name for name, items in measured.items() if items)
    missing = sum(2 - len(items) for items in measured.values())
    if missing:
        state.checkpoint()
        action = "check provider charges before retrying" if reviewed else "resume in the same run directory"
        if "measurement" in state.record:
            action = "check provider charges before approving a fresh test"
        raise CodedError("baseline-faulted", f"{missing} seed evaluations have no score; {action}")
    # A resume with every slot scored writes no checkpoint after its seed check. The report reads the record's counts.
    state.checkpoint()
    headroom = _headroom(state, cases, measured)
    if reviewed:
        state.record["passes"] = development_pass(state.contract, cases, measured, saving=state.statistics.min_token_saving)
    report = write_baseline_report(state.out, state.record, cases, measured, state.seed.identity, headroom)
    warn(cast(list[str], headroom["warnings"]))
    state.record["headroom"] = headroom
    state.checkpoint()
    return report
