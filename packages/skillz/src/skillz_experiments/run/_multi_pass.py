"""Keep review, development, optional search and independent confirmation separate."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from skillz_experiments._cases import Case, CodedError, case_criteria, digest, mapping
from skillz_experiments._contract import Contract
from skillz_experiments._intake import DRAFT_NAME, IntakeCase, load_draft
from skillz_experiments._records import open_check
from skillz_experiments._seed import review_hash
from skillz_experiments.evaluation import task_tokens
from skillz_experiments.run._record_fields import judged_levels, required_result
from skillz_experiments.run._stop import Stop


def reviewed_inputs(review: str | None, contract: Contract, cases: Sequence[IntakeCase]) -> dict[str, object]:
    if review is None:
        return {}
    actual, graders = review_hash(contract, cases)
    if actual != review:
        raise CodedError("review-changed", "the cases, split, contract, graders or human sign-offs differ from the reviewed plan; "
                         + "repeat plan --multi-pass and review the new plan")
    signoffs = {case.identifier: case.human_review for case in cases
                if case.scored and _requires_signoff(contract, case.kind)}
    if None in signoffs.values():
        raise CodedError("review-changed", "missing human sign-off; repeat plan --multi-pass")
    return {"reviewed_plan": review, **({"reviewed_graders": graders} if graders is not None else {}),
            **({"reviewed_signoffs": digest(signoffs)} if signoffs else {})}


def _requires_signoff(contract: Contract, kind: str) -> bool:
    return not contract.grader(kind).argv or contract.judged(kind)


def check_signoffs(record: Mapping[str, object], out: Path, contract: Contract, cases: Sequence[Case]) -> None:
    """Read sign-offs by frozen case ID without recomputing the split or running a grader."""
    scored = [case for case in cases if case.eligible]
    required = {case.identifier for case in scored if _requires_signoff(contract, case.kind)}
    if not required:
        return
    try:
        draft = load_draft(out / DRAFT_NAME, contract.journey_kinds(), any(case.journey is None for case in scored))
    except (OSError, ValueError):
        raise CodedError("review-changed", "cannot read the reviewed case draft; restore it or repeat plan --multi-pass") from None
    signoffs = {case.identifier: case.human_review for case in draft if case.identifier in required}
    if signoffs.keys() != required or None in signoffs.values() or digest(signoffs) != record.get("reviewed_signoffs"):
        raise CodedError("review-changed", "required human sign-offs differ from the reviewed plan; repeat plan --multi-pass")


def objective_for(record: Mapping[str, object], review: str | None, given: str | None, search: bool) -> str | None:
    """Never silently pool the quality and token budgets of a reviewed run."""
    if record and review is not None and record.get("reviewed_plan") != review:
        raise CodedError("run-config-differs", "--reviewed-plan differs from this run")
    if review is None and "reviewed_plan" not in record:
        return given
    if given == "quality-then-tokens":
        raise ValueError("a reviewed plan requires separate quality and token passes")
    if search and given is None and record.get("plan_mode") != "search":
        return "quality"
    return given


def _grade(case: Case, item: dict[str, object], contract: Contract) -> str:
    """All required checks must pass on the same attempt. A fault is not a behavioral failure."""
    if item.get("gate_fault") or item.get("status") not in (None, "gate-failed", "activation-rejected", "invalid-answer"):
        return "unknown"
    if item.get("status") or item.get("loaded") is False or item.get("helper_executed") is False:
        return "fail"
    scores = mapping(item.get("scores", {}))
    if contract.grader(case.kind).argv:
        command = scores.get("command")
        if type(command) not in (float, int):
            return "unknown"
        if command != 1:
            return "fail"
    if not contract.judged(case.kind):
        return "pass" if item.get("score") == 1 else "fail"
    criteria = case_criteria(case.expected, case.identifier)
    levels = judged_levels(criteria, item)
    if levels is None:
        return "unknown"
    required = [levels[check.id] for check in criteria if check.must]
    return required_result(required or list(levels.values()), mapping(item.get("decision_counts", {})))


def development_pass(contract: Contract, cases: Sequence[Case], measured: Mapping[str, list[dict[str, object]]],
                     *, saving: float | None) -> dict[str, object]:
    """Summarize both observations, including the second training observation not used by search."""
    trials: dict[str, list[str]] = {}
    tokens: dict[str, list[int | None]] = {}
    for case in cases:
        pair = measured[case.identifier]
        grades = [_grade(case, item, contract) for item in pair]
        trials[case.identifier] = ["unknown" if grade == "pass" and open_check(item) else grade for grade, item in zip(grades, pair)]
        tokens[case.identifier] = [task_tokens(item) for item in pair]
    unknown = sorted(name for name, pair in trials.items() if "unknown" in pair)
    failed = sorted(name for name, pair in trials.items() if "fail" in pair)
    missing = sorted(name for name, usage in tokens.items() if not all(usage))
    if unknown:
        step = "check-evidence"
    elif failed:
        step = "repair-or-search-quality"
    elif saving is None:
        step = "development-complete"
    elif missing:
        step = "check-task-usage"
    else:
        step = "review-offload"
    return {"next": step, "trials": trials, "failed": failed, "unknown": unknown,
            "task_tokens": tokens, "missing_usage": missing, "min_token_saving": saving,
            "confirmation": "not-run"}


def require_ready(record: dict[str, object], objective: str, observed: dict[str, object]) -> None:
    """Recompute from the approved slots, never a mutable development report."""
    if record.get("passes") != observed:
        raise CodedError("run-record-tampered", "the recorded development check differs from its observations")
    step = observed["next"]
    if step == "check-evidence":
        raise Stop("development-incomplete", "resolve incomplete observations before search", observed)
    if objective == "tokens" and step != "review-offload":
        raise Stop("tokens-not-ready", "meet required behavior twice and record task usage before optimizing tokens",
                   observed)
