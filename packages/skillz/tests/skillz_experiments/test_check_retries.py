"""Absorbed sandbox-timeout retries (gh-375): the memo counts them, and the run record keeps the count across a resume."""
from __future__ import annotations

import json
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import cast, final

import pytest

from skillz_experiments._candidate import Candidate
from skillz_experiments._records import read, write
from skillz_experiments.evaluation import CheckMemo, CheckResult
from claude_run import run
from skillz_experiments.run import summary
from fake_provider import PASSED, search_approval
from test_check_timeouts import MODEL, TIMEOUT, Plan, _candidate, _Scripted  # pyright: ignore[reportPrivateUsage]

pytestmark = pytest.mark.usefixtures("host_login", "headroom_off")

FAIL = CheckResult(False, "helper fixture 0 fails on stdout", "fail")
Maker = Callable[..., Path]
Drafter = Callable[..., list[str]]
Approver = Callable[..., tuple[str, int]]


@final
class _FirstTimesOut:
    """A checker that times out on the first check of each identity and passes on every later one."""

    def __init__(self) -> None:
        self.seen: set[str] = set()
        self.lock = threading.Lock()

    def check_candidate(self, candidate: Candidate) -> CheckResult:
        with self.lock:
            first = candidate.identity not in self.seen
            self.seen.add(candidate.identity)
        return TIMEOUT if first else PASSED


@pytest.mark.ac("gh-375:AC-1")
@pytest.mark.parametrize(("results", "counted"), [
    ((TIMEOUT, PASSED), 1), ((TIMEOUT, FAIL), 1), ((TIMEOUT, TIMEOUT), 0), ((PASSED,), 0), ((FAIL,), 0)])
def test_the_memo_counts_a_first_timeout_only_when_the_retry_absorbs_it(
        results: tuple[CheckResult, ...], counted: int) -> None:
    task, memo = _Scripted(*results), CheckMemo()
    assert memo.retries == 0
    final_result = memo.check(task, _candidate())
    assert memo.check(task, _candidate()) is final_result is results[-1]
    assert (memo.retries, task.calls) == (counted, len(results))


@pytest.mark.ac("gh-375:AC-1")
def test_absorbed_retries_of_different_identities_at_the_same_time_all_count() -> None:
    task, memo = _FirstTimesOut(), CheckMemo()
    candidates = [_candidate(f"seed {index}") for index in range(16)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(memo.check, task, candidate) for candidate in candidates]
        results = [future.result() for future in futures]
    assert results == [PASSED] * 16
    assert memo.retries == 16


def _baseline(tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
              plan: Plan) -> tuple[Path, Path]:
    """Run the approved baseline pass, which checks the seed in a fresh memo and stops before the search."""
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out)
    case_hash, calls = approvals(target, out)
    assert run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls,
               factory=plan.factory())["search"] == "not-run"
    return target, out


def _rows(out: Path) -> list[dict[str, object]]:
    """Return the outcome rows without their timings, in a stable order, because parallel cases append in any order."""
    rows = cast(list[dict[str, object]], read(out / "run.json")["outcomes"])
    kept = [{key: value for key, value in row.items() if key not in ("candidate_hash", "seconds")} for row in rows]
    return sorted(kept, key=lambda row: json.dumps(row, sort_keys=True, default=str))


@pytest.mark.ac("gh-375:AC-2")
@pytest.mark.ac("gh-375:AC-4")
def test_a_seed_check_that_times_out_once_records_one_retry_and_no_outcome_row(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    clean_plan, retried_plan = Plan(), Plan(timeouts={"seed": 1})
    _, clean = _baseline(tmp_path / "clean", make_target, write_draft, approvals, clean_plan)
    _, retried = _baseline(tmp_path / "retried", make_target, write_draft, approvals, retried_plan)
    assert (clean_plan.checks["seed"], retried_plan.checks["seed"]) == (1, 2)
    assert (read(clean / "run.json")["check_retries"], read(retried / "run.json")["check_retries"]) == (0, 1)
    assert (read(clean / "report.json")["check_retries"], read(retried / "report.json")["check_retries"]) == (0, 1)
    assert _rows(retried) == _rows(clean) and _rows(retried)
    assert not any("rejection_kind" in row or row.get("status") == "candidate-contract-rejected" for row in _rows(retried))


@pytest.mark.ac("gh-375:AC-2")
def test_a_resume_with_every_seed_slot_scored_reports_the_retry_of_its_seed_check(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    """A stop after the last seed slot leaves no evaluation that checkpoints the retry before the report is built."""
    plan = Plan()
    target, out = _baseline(tmp_path, make_target, write_draft, approvals, plan)
    record = read(out / "run.json")
    del record["headroom"]
    write(out / "run.json", record)
    plan.timeouts = {"seed": 1}
    report = run(target, out, MODEL, live=True, factory=plan.factory())
    assert (plan.checks["seed"], report["check_retries"]) == (3, 1)
    assert (read(out / "run.json")["check_retries"], read(out / "report.json")["check_retries"]) == (1, 1)
    assert len(_rows(out)) == len(cast(list[object], record["outcomes"]))

@pytest.mark.ac("gh-375:AC-3")
def test_a_resume_keeps_the_recorded_retries_and_adds_its_own(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    plan = Plan(timeouts={"seed": 1})
    target, out = _baseline(tmp_path, make_target, write_draft, approvals, plan)
    assert read(out / "run.json")["check_retries"] == 1
    budget = search_approval(target, out, MODEL)
    assert read(out / "run.json")["check_retries"] == 1
    plan.timeouts = {"seed": 1}
    result = run(target, out, MODEL, live=True, search=True, approve_budget=budget, factory=plan.factory())
    record = read(out / "run.json")
    assert (result["phase"], record["check_retries"], plan.checks["seed"]) == ("complete", 2, 4)
    assert summary(record)["check_retries"] == 2
    assert not any("rejection_kind" in row for row in _rows(out))


@pytest.mark.ac("gh-375:AC-3")
@pytest.mark.parametrize("recorded", [-1, "1", 1.0, True])
def test_a_resume_refuses_a_recorded_retry_count_that_is_not_a_nonnegative_integer(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver, recorded: object) -> None:
    target, out = _baseline(tmp_path, make_target, write_draft, approvals, Plan())
    budget = search_approval(target, out, MODEL)
    record = read(out / "run.json")
    record["check_retries"] = recorded
    write(out / "run.json", record)
    with pytest.raises(ValueError, match="check_retries must be a nonnegative integer"):
        _ = run(target, out, MODEL, live=True, search=True, approve_budget=budget, factory=Plan().factory())
