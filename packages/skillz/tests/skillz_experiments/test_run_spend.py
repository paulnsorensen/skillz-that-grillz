"""The spend that a run record holds: the cost, the resolved model, and the cache-creation tokens of each role."""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from claude_run import run
from conftest import JudgedRun
from in_process_claude import in_process_claude
from skillz_experiments._cases import mapping
from skillz_experiments._records import read, write
from skillz_experiments.evaluation import Reply
from skillz_experiments.evaluation._journey_run import simulated_usage
from skillz_experiments.evaluation._usage import totals_cache_creation
from skillz_experiments.gate import DEFAULT_STATISTICS
from skillz_experiments.harness import Configuration
from skillz_experiments.harness._claude._facts import Receipt, call_usage
from skillz_experiments.run import summary
from skillz_experiments.run._export_outcome import export_outcome
from skillz_experiments.run._record_fields import record_outcomes
from skillz_experiments.run._session import Session
from skillz_experiments.run._spend import spend_record
from test_journey import run as converse

MODEL = "claude-test-model"
Maker = Callable[..., Path]
Drafter = Callable[..., list[str]]
Approver = Callable[..., tuple[str, int]]
Roles = dict[str, dict[str, object]]

pytestmark = pytest.mark.usefixtures("host_login", "claude_in_process", "headroom_off")


@pytest.fixture
def baseline(tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> Callable[[str], dict[str, object]]:
    """Return a function that measures a judged baseline with each role on the fake Claude, and returns its report."""
    def measure(mode: str) -> dict[str, object]:
        target, out = make_target(tmp_path), tmp_path / "run"
        for path in (target / "SKILL.md", target / "evals/autoimprove.json"):
            _ = path.write_text(path.read_text().replace("echo-skill", "skillz"))
        contract = read(target / "evals/autoimprove.json")
        write(target / "evals/autoimprove.json",
              contract | {"kinds": {"task": {"grader": "judge", "rubric": "Grade the answer."}}})
        target = target.rename(target.with_name("skillz"))
        _ = write_draft(out)
        config = tmp_path / "harness.json"
        _ = config.write_text(json.dumps(
            {"schema_version": 1, "adapter": "claude", "command": [str(in_process_claude(tmp_path, mode))]}))
        configuration = Configuration.load(config, MODEL)
        case_hash, calls = approvals(target, out, MODEL, configuration=configuration)
        return run(target, out, MODEL, live=True, configuration=configuration, approve_cases=case_hash, approve_budget=calls)
    return measure


def spend_of(record: dict[str, object]) -> tuple[dict[str, object], Roles]:
    spend = mapping(record["spend"])
    return {key: value for key, value in spend.items() if key != "by_role"}, cast(Roles, spend["by_role"])


@pytest.mark.ac("gh-916:AC-2")
@pytest.mark.ac("gh-916:AC-3")
def test_a_claude_run_records_the_reported_cost_and_the_resolved_model_of_each_role(
        tmp_path: Path, baseline: Callable[[str], dict[str, object]]) -> None:
    report = baseline("control")
    record = read(tmp_path / "run/run.json")
    calls = cast(dict[str, int], record["calls_by_role"])
    assert set(calls) == {"preflight", "task", "judge"}

    spend, roles = spend_of(record)

    # A preflight call costs 0.125 and reports no `modelUsage`. Each other call costs 0.25.
    prices = {"preflight": 0.125, "task": 0.25, "judge": 0.25}
    assert roles == {role: {"usd": prices[role] * count, "calls": count, "priced_calls": count,
                            "models": [] if role == "preflight" else ["claude-observed"]} for role, count in calls.items()}
    assert spend == {"usd": sum(prices[role] * count for role, count in calls.items()), "calls": record["calls"],
                     "priced_calls": record["calls"], "note": None}
    assert report["spend"] == summary(record)["spend"] == record["spend"]


@pytest.mark.ac("gh-916:AC-3")
def test_a_role_with_a_call_that_reports_no_cost_has_an_unknown_cost_and_the_report_says_so(
        tmp_path: Path, baseline: Callable[[str], dict[str, object]]) -> None:
    report = baseline("billed")  # This mode reports no cost for a preflight call.

    spend, roles = spend_of(report)

    total, unpriced = cast(int, report["calls"]), cast(int, roles["preflight"]["calls"])
    assert unpriced and roles["preflight"] == {"usd": None, "calls": unpriced, "priced_calls": 0, "models": []}
    assert roles["task"]["usd"] == 0.25 * cast(int, roles["task"]["calls"])
    assert spend == {"usd": None, "calls": total, "priced_calls": total - unpriced,
                     "note": f"the cost is unknown: {total - unpriced} of {total} calls reported one"}
    assert read(tmp_path / "run/report.json")["spend"] == report["spend"]


@pytest.mark.ac("gh-916:AC-1")
def test_each_outcome_usage_and_each_role_hold_the_cache_creation_tokens(
        tmp_path: Path, baseline: Callable[[str], dict[str, object]]) -> None:
    report = baseline("control")
    outcomes = record_outcomes(read(tmp_path / "run/run.json"))

    for item in (*outcomes, *map(export_outcome, outcomes)):
        found = {key: mapping(item[key])["cache_creation_tokens"] for key in ("task_usage", "judge_usage", "usage")}
        assert found == {"task_usage": 5, "judge_usage": 5, "usage": 10}
    roles = cast(Roles, report["usage_by_role"])
    assert roles["task"]["cache_creation_tokens"] == roles["judge"]["cache_creation_tokens"] == 5 * len(outcomes)
    assert roles["reflection"]["cache_creation_tokens"] is None


@pytest.mark.ac("gh-916:AC-1")
def test_a_conversation_adds_up_the_cache_creation_tokens_of_its_turns(tmp_path: Path) -> None:
    _, result, _, _ = converse(tmp_path, "ok", 3, [Reply("r1", False), Reply("r2", False)])

    assert mapping(result["usage"])["cache_creation_tokens"] == 15


@pytest.mark.ac("gh-916:AC-3")
@pytest.mark.parametrize("known", [True, False], ids=["resumed", "record-without-spend"])
def test_a_reopened_run_adds_its_calls_to_the_recorded_spend(
        tmp_path: Path, baseline: Callable[[str], dict[str, object]], known: bool) -> None:
    spend, roles = spend_of(baseline("control"))
    out = tmp_path / "run"
    if not known:
        write(out / "run.json", {key: value for key, value in read(out / "run.json").items() if key != "spend"})
        assert summary(read(out / "run.json"))["spend"] is None

    session = Session(out, MODEL, "claude", None, Configuration.load(tmp_path / "harness.json", MODEL), statistics=DEFAULT_STATISTICS)
    session.budget.maximum += 1  # The baseline spent its whole approval.
    try:
        _ = session.provider.invoke("Propose an edit.")
        session.checkpoint()
    finally:
        session.provider.close()

    total, rows = spend_of(read(out / "run.json"))
    assert rows["reflection"] == {"usd": 0.25, "calls": 1, "priced_calls": 1, "models": ["claude-observed"]}
    if known:
        assert rows == roles | {"reflection": rows["reflection"]}
        assert total["usd"] == cast(float, spend["usd"]) + 0.25 and total["calls"] == cast(int, spend["calls"]) + 1
    else:  # The calls of the earlier session have no recorded cost, so no later call can make the total known.
        assert rows["task"]["usd"] is None and total["usd"] is None and total["priced_calls"] == 1


@pytest.mark.ac("gh-916:AC-3")
def test_a_harness_that_reports_no_cost_leaves_each_cost_unknown(judged: JudgedRun) -> None:
    report = judged.start()

    spend, roles = spend_of(report)

    assert spend["usd"] is None and spend["priced_calls"] == 0 and spend["calls"] == report["calls"]
    assert {role: row["calls"] for role, row in roles.items()} == report["calls_by_role"]
    assert all(row["usd"] is None and row["models"] == [] for row in roles.values())


@pytest.mark.ac("gh-916:AC-2")
def test_a_role_that_two_models_answered_lists_both_and_keeps_a_lost_cost_unknown() -> None:
    first = spend_record({}, {"task": 2}, [Receipt("task", 1, 0.5, "m-1")])
    second = spend_record(first, {"judge": 1, "task": 3}, [Receipt("task", 1, 0.5, "m-2"), Receipt("judge", 1, None, "j-1")])

    assert cast(Roles, second["by_role"]) == {
        "judge": {"usd": None, "calls": 1, "priced_calls": 0, "models": ["j-1"]},
        "task": {"usd": None, "calls": 3, "priced_calls": 2, "models": ["m-1", "m-2"]}}
    assert second["note"] == "the cost is unknown: 2 of 4 calls reported one"


KNOWN: dict[str, object] = {"input_tokens": 9, "cached_input_tokens": 1, "cache_creation_tokens": 4, "output_tokens": 2}
ABSENT: dict[str, object] = {"input_tokens": 9, "cached_input_tokens": 1, "output_tokens": 2}


@pytest.mark.ac("gh-916:AC-1")
@pytest.mark.parametrize(("judge", "simulated", "expected"), [
    (KNOWN, [KNOWN, KNOWN], {"cache_creation_tokens": 16}),
    (KNOWN, [], {"cache_creation_tokens": 8}),
    (None, [KNOWN], {"cache_creation_tokens": 8}),
    (ABSENT, [KNOWN], {"cache_creation_tokens": None}),
    (KNOWN, [KNOWN, KNOWN | {"cache_creation_tokens": None}], {"cache_creation_tokens": None}),
], ids=["every-role", "no-simulator-call", "no-judge-call", "a-judge-that-does-not-report", "one-unknown-call"])
def test_the_total_of_an_outcome_counts_each_role_or_stays_unknown(
        judge: dict[str, object] | None, simulated: list[dict[str, object]], expected: dict[str, object]) -> None:
    def scored() -> dict[str, object]:
        return {"usage": {"input_tokens": 1}, "task_usage": KNOWN, "judge_usage": judge, "simulator_usage": simulated_usage(simulated)}

    assert totals_cache_creation(scored)()["usage"] == {"input_tokens": 1} | expected


@pytest.mark.ac("gh-916:AC-1")
def test_a_harness_that_does_not_report_the_count_adds_no_field_and_a_silent_turn_makes_it_unknown() -> None:
    def scored() -> dict[str, object]:
        return {"usage": ABSENT, "task_usage": ABSENT, "judge_usage": ABSENT}

    assert totals_cache_creation(scored)()["usage"] == ABSENT
    turns: list[dict[str, object]] = [{"type": "turn.completed", "usage": usage} for usage in (KNOWN, ABSENT)]
    assert call_usage(turns)["cache_creation_tokens"] is None
    assert call_usage(turns[:1])["cache_creation_tokens"] == 4
