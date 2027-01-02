"""The trials of a `need` run: each selected case in both arms, with the arms interleaved."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, wait
from functools import partial
from threading import Event
from typing import Protocol, TypeVar, cast

from skillz_experiments._budget import MAX_CONCURRENT_CALLS, Budget
from skillz_experiments._candidate import Candidate, control_archives
from skillz_experiments._cases import Case
from skillz_experiments._contract import Contract
from skillz_experiments.evaluation import CheckMemo, CheckResult, task_tokens
from skillz_experiments.run._need_report import CONTROL_RETRIES, TRIALS
from skillz_experiments.run._need_suite import Suite
from skillz_experiments.run._signals import setup_fault

ARMS = ("skill", "control")
CONTAMINATED = "control-contaminated"
GRADER_FAILED = "grader-failed"
_Row = TypeVar("_Row")


class NeedHarness(Protocol):
    """The part of an open harness that a `need` run uses."""

    run_facts: dict[str, object]

    def check_name(self, candidate: Candidate) -> None: ...

    def check_candidate(self, candidate: Candidate) -> CheckResult: ...

    def preflight(self) -> dict[str, object]: ...

    def evaluate(self, candidate: Candidate, case: Case, *, checks: CheckMemo,
                 blind: bool = False) -> dict[str, object]: ...

    def control(self, case: Case, *, contract: Contract, prompt: str | None = None,
                checks: CheckMemo) -> dict[str, object]:
        """Run `case` without the skill. Set `control_archives` first, or the snapshot marks a delivered runtime as omitted."""
        ...

    def route(self, prompt: str, catalog: tuple[Candidate, Mapping[str, str]]) -> dict[str, object]: ...

    def spend(self) -> dict[str, object]: ...

    def close(self) -> None: ...


NeedFactory = Callable[[str, Budget, Callable[[], None]], NeedHarness]


def run_trials(harness: NeedHarness, candidate: Candidate, suite: Suite, rows: list[dict[str, object]],
               checks: CheckMemo) -> None:
    """Add one row to `rows` for each trial, with the arms interleaved. See `run_pool`.

    A control trial that touched a skill runs again `CONTROL_RETRIES` times, unless the run stopped. Its row is the last
    attempt, and `voided` holds the touches and the spend of each attempt before it. When a later attempt raises, the
    last finished attempt stays as the row of the trial.
    """
    stopped = Event()
    cut: list[dict[str, object]] = []
    archives = tuple((name, data) for name, data in candidate.frozen.items() if name.endswith(".pyz"))

    def trial(case: Case, arm: str, repeat: int) -> dict[str, object]:
        if arm == "skill":
            return _row(case, arm, repeat, harness.evaluate(candidate, case, checks=checks, blind=True))
        attempts: list[dict[str, object]] = []
        while True:
            token = control_archives.set(archives)
            try:
                row = _row(case, arm, repeat, harness.control(
                    case, contract=suite.contract, prompt=suite.control_prompts.get(case.identifier), checks=checks))
            except BaseException:
                if attempts:
                    cut.append(_after(attempts[-1], attempts[:-1]))
                raise
            finally:
                control_archives.reset(token)
            if row["status"] != CONTAMINATED or len(attempts) == CONTROL_RETRIES or stopped.is_set():
                return _after(row, attempts)
            attempts.append(row)

    try:
        run_pool([partial(trial, case, arm, repeat) for case in suite.cases for repeat in range(TRIALS)
                  for arm in ARMS], rows, stopped)
    finally:
        rows.extend(cut)


def _after(row: dict[str, object], attempts: Sequence[Mapping[str, object]]) -> dict[str, object]:
    """Return `row` with the `voided` attempts that ran before it."""
    voided = [{key: attempt[key] for key in ("touched", "task_tokens", "cost_usd")} for attempt in attempts]
    return row | {"voided": voided} if voided else row


def run_pool(jobs: Sequence[Callable[[], _Row]], rows: list[_Row], stopped: Event | None = None) -> None:
    """Run `jobs` side by side and add their results to `rows` in job order.

    After an error or an interrupt, start no new job and raise it. `rows` gets each finished result before the error
    leaves this function. A job reads `stopped` to learn that the run started no new job.
    """
    failed = Event() if stopped is None else stopped
    errors: list[BaseException] = []  # In the order of time: `append` adds the first error first.
    futures: list[Future[_Row | None]] = []

    def guarded(job: Callable[[], _Row]) -> _Row | None:
        if failed.is_set():
            return None
        try:
            return job()
        except BaseException as error:
            errors.append(error)
            failed.set()
            raise

    try:
        with ThreadPoolExecutor(MAX_CONCURRENT_CALLS) as pool:
            try:
                futures.extend(pool.submit(guarded, job) for job in jobs)
                _ = wait(futures)
            finally:
                failed.set()  # An interrupted wait must not let the pool exit start the queued jobs.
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
    row = {"arm": arm, "case_id": case.identifier, "family": case.family, "repeat": repeat, "score": score,
           "status": status, "fault": fault, "task_tokens": task_tokens(result), "cost_usd": result.get("cost_usd"),
           "model": result.get("model"), "cli_version": result.get("cli_version")}
    # The tool and the input of each touch, so that a person can tell a real contamination from a false positive.
    return row | {"touched": result.get("touched", [])} if status == CONTAMINATED else row
