"""Choose the normal study draft or a review-bound, non-resumable test of existing tasks."""
from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from skillz_experiments._cases import CodedError
from skillz_experiments._contract import Contract
from skillz_experiments._intake import IntakeCase, Measurement, case_hash, load_draft, split_cases, too_few
from skillz_experiments._records import approval_digest
from skillz_experiments._seed import check_draft
from skillz_experiments.harness import Configuration, run_with, supporting
from skillz_experiments.run._plan import scored_kinds
from skillz_experiments.run._stop import Stop


def study_cases(target: Path, draft: Path, contract: Contract, requested: Sequence[str], kinds: Sequence[str],
                task_adapter: str, seed: int) -> list[IntakeCase]:
    journeys = set(contract.journey_kinds())
    evaluated = scored_kinds(contract, requested, include_implicit_journeys=True)
    extra = [kind for kind in evaluated if kind not in kinds]
    plain = [kind for kind in kinds if kind not in journeys]
    drafted = load_draft(draft, contract.journey_kinds(), bool(plain))
    if not Configuration.supports_conversation(task_adapter) and any(case.journey is not None and case.kind in evaluated for case in drafted):
        retry = "; or pass --kind task" if "task" in contract.kinds and "task" not in journeys else ""
        raise CodedError("journey-unsupported", "a journey case needs a task transport that can hold a conversation; "
                         + f"{run_with(supporting('conversation'))}{retry}")
    check_draft(contract, target, drafted)
    return split_cases(drafted, seed, plain[0] if plain else None, [kind for kind in kinds if kind in journeys], extra)


def require_size(cases: Sequence[IntakeCase], kinds: Sequence[str]) -> None:
    shortfall = too_few(Counter(case.family for case in cases if case.scored and case.kind in kinds))
    if shortfall is not None:
        raise shortfall


def measured_cases(measurement: Measurement, contract: Contract) -> list[IntakeCase]:
    report = measurement.report
    if report["contract_hash"] != contract.identity:
        raise CodedError("review-changed", "the contract changed after the task review")
    if not report["ready"]:
        raise Stop("grading-not-ready", "review missing criteria in evals/grading.json; for an executable grader "
                   + "review its code and both proof examples before passing --check-proofs", report)
    return measurement.cases


def approve_measurement(measurement: Measurement, contract: Contract, out: Path, target_hash: str,
                        chosen: Configuration, estimate: dict[str, object], seed: int,
                        approved: str | None, budget: int | None) -> dict[str, object]:
    cases, report, probes = measurement.cases, measurement.report, measurement.probes
    identity = chosen.identity()
    scope = str(report["scope"])
    inputs: dict[str, object] = {"target_hash": target_hash, "harness": identity, "estimate": estimate,
                                 "scope": scope, "baseline_run": report["baseline_run"], "prerequisites": probes,
                                 "review_hash": report["review_hash"], "excluded": report["excluded"],
                                 "out": str(out.resolve()), "cases": case_hash(cases, seed)}
    approval = approval_digest(inputs)
    if approved != approval or budget != estimate["calls"]:
        count = len(cases)
        question = (f"Approve {scope}: two trials of each of {count} tasks, up to {estimate['calls']} model calls "
                    + f"including preflight? All scored cases become exposed. No search or confirmation. "
                    + f"Use --live --approve-cases {approval} --approve-budget {estimate['calls']}.")
        raise Stop("cases-unapproved", "approve the selected tasks and call limit together",
                   report | inputs | {"approval_hash": approval, "question": question, "seed": seed,
                                      "task_calls": 2 * count, "judge_calls": 2 * count if contract.judged("task") else 0,
                                      "splits": {case.identifier: case.split for case in cases}})
    return {"measurement": {"scope": scope, "approval_hash": approval, "review_hash": report["review_hash"],
                            "layout": report["layout"], "baseline_run": report["baseline_run"],
                            "controls": report["controls"], "control_keys": report["control_keys"], "prerequisites": probes},
            "reviewed_graders": report["reviewed_graders"], "harness": identity}
