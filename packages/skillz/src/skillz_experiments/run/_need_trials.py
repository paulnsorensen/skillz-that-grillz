"""The trials of a `need` run: each selected case in both arms, with the arms interleaved."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from concurrent.futures import Future, ThreadPoolExecutor, wait
from threading import Event
from typing import Protocol, cast

from skillz_experiments._budget import MAX_CONCURRENT_CALLS, Budget
from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case
from skillz_experiments._contract import Contract
from skillz_experiments.evaluation import CheckMemo, CheckResult, task_tokens
from skillz_experiments.run._need_report import TRIALS
from skillz_experiments.run._need_suite import Suite
from skillz_experiments.run._signals import setup_fault

ARMS = ("skill", "control")
CONTAMINATED = "control-contaminated"
GRADER_FAILED = "grader-failed"


class NeedHarness(Protocol):
    """The part of an open harness that a `need` run uses."""

    run_facts: dict[str, object]

    def check_name(self, candidate: Candidate) -> None: ...

    def check_candidate(self, candidate: Candidate) -> CheckResult: ...

    def preflight(self) -> dict[str, object]: ...

    def evaluate(self, candidate: Candidate, case: Case, *, checks: CheckMemo,
                 blind: bool = False) -> dict[str, object]: ...

    def control(self, case: Case, *, contract: Contract, prompt: str | None = None,
                checks: CheckMemo) -> dict[str, object]: ...

    def close(self) -> None: ...


NeedFactory = Callable[[str, Budget, Callable[[], None]], NeedHarness]


def run_trials(harness: NeedHarness, candidate: Candidate, suite: Suite, rows: list[dict[str, object]],
               checks: CheckMemo) -> None:
    """Add one row to `rows` for each trial. After an error or an interrupt, start no new trial and raise it.

    `rows` gets each finished trial before the error leaves this function.
    """
    failed = Event()
    errors: list[BaseException] = []  # In the order of time: `append` adds the first error first.
    futures: list[Future[dict[str, object] | None]] = []

    def trial(case: Case, arm: str, repeat: int) -> dict[str, object] | None:
        if failed.is_set():
            return None
        try:
            if arm == "skill":
                result = harness.evaluate(candidate, case, checks=checks, blind=True)
            else:
                result = harness.control(case, contract=suite.contract,
                                         prompt=suite.control_prompts.get(case.identifier), checks=checks)
            return _row(case, arm, repeat, result)
        except BaseException as error:
            errors.append(error)
            failed.set()
            raise

    try:
        with ThreadPoolExecutor(MAX_CONCURRENT_CALLS) as pool:
            try:
                futures.extend(pool.submit(trial, case, arm, repeat)
                               for case in suite.cases for repeat in range(TRIALS) for arm in ARMS)
                _ = wait(futures)
            finally:
                failed.set()  # An interrupted wait must not let the pool exit start the queued trials.
    finally:
        rows.extend(row for future in futures
                    if future.done() and future.exception() is None and (row := future.result()) is not None)
    if errors:
        raise errors[0]


def _row(case: Case, arm: str, repeat: int, result: Mapping[str, object]) -> dict[str, object]:
    status = "scored"
    fault = setup_fault(result.get("gate_fault"), result.get("status"))
    if arm == "skill" and result.get("loaded") is False:
        status = "not-loaded"
    elif arm == "skill" and result.get("helper_executed") is False:
        status = "helper-skipped"  # The control arm has no such gate, so this trial is not comparable with it.
    elif arm == "control" and result.get("status") == CONTAMINATED:
        status = CONTAMINATED
    elif fault is not None:
        status = GRADER_FAILED  # The 0 of a grader that reached no verdict is not a score of the answer.
    score = float(cast(float, result["score"])) if status == "scored" else None
    return {"arm": arm, "case_id": case.identifier, "family": case.family, "repeat": repeat, "score": score,
            "status": status, "fault": fault, "task_tokens": task_tokens(result), "cost_usd": result.get("cost_usd"),
            "model": result.get("model"), "cli_version": result.get("cli_version")}
