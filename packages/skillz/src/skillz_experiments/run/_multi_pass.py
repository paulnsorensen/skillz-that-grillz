"""Keep review, development, optional search and independent confirmation separate."""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from skillz_experiments._cases import Case, CodedError, case_criteria, mapping
from skillz_experiments._contract import Contract
from skillz_experiments._intake import IntakeCase
from skillz_experiments._records import open_check
from skillz_experiments._seed import review_hash, reviewed_graders
from skillz_experiments.evaluation import task_tokens
from skillz_experiments.run._record_fields import judged_levels, required_result
from skillz_experiments.run._stop import Stop


def check_unreviewed(contract: Contract, kinds: Iterable[str]) -> None:
    """Never run a probe without pinning its executable, even when resuming a prepared run."""
    rules = (contract.grader(kind) for kind in kinds)
    if any(grader.task_probe or grader.grader_probe for grader in rules):
        raise CodedError("review-changed", "review the sandbox probes and pass the hash from plan --multi-pass as --reviewed-plan")


def reviewed_inputs(review: str | None, contract: Contract, draft: Sequence[IntakeCase],
                    measurement: Mapping[str, object], selected: Sequence[IntakeCase] | None = None) -> dict[str, object]:
    """Check the complete split first. A focused check pins only its own graders on resume."""
    if review is None:
        check_unreviewed(contract, (case.kind for case in selected or draft if case.scored))
        return {}
    actual, graders = review_hash(contract, draft, measurement)
    if actual != review:
        raise CodedError("review-changed", "the measurement settings, cases, split, contract or graders differ from the reviewed plan; "
                         + "repeat plan --multi-pass and review the new plan")
    if selected is not None:
        graders = reviewed_graders(contract, (case.kind for case in selected))
    key = "reviewed_plan" if selected is None else "case_review"
    return {key: review, **({"reviewed_graders": graders} if graders is not None else {})}


def objective_for(record: Mapping[str, object], review: str | None, given: str | None, search: bool) -> str | None:
    """Never silently pool the quality and token budgets of a reviewed run."""
    if record and review is not None and record.get("reviewed_plan", record.get("case_review")) != review:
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


def development_grade(case: Case, item: dict[str, object], contract: Contract) -> str:
    grade = _grade(case, item, contract)
    return "unknown" if grade == "pass" and open_check(item) else grade


def development_pass(contract: Contract, cases: Sequence[Case], measured: Mapping[str, list[dict[str, object]]],
                     *, saving: float | None) -> dict[str, object]:
    """Summarize both observations, including the second training observation not used by search."""
    trials: dict[str, list[str]] = {}
    tokens: dict[str, list[int | None]] = {}
    for case in cases:
        pair = measured[case.identifier]
        trials[case.identifier] = [development_grade(case, item, contract) for item in pair]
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
