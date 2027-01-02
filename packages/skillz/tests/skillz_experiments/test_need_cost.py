"""The cost of a `need` run: which calls each dollar figure covers, and the spend of the whole run."""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import cast

import pytest

from _need_journey_skill import MODEL, write_journey_skill
from _need_skill import FakeNeed, entry, write_json, write_skill
from claude_need import need
from in_process_claude import in_process_claude
from skillz_experiments.evaluation import Reply
from skillz_experiments.harness import Configuration
from skillz_experiments.harness._claude._facts import Receipt, priced
from skillz_experiments.run import Stop, _need
from test_journey import fake_claude
from test_journey import run as converse

pytestmark = pytest.mark.usefixtures("host_login")

TRIGGER: dict[str, object] = {"name": "t1", "prompt": "weekly [fake:text]", "kind": "trigger"}
STARTS: dict[str, object] = {"name": "t2", "prompt": "weekly [fake:skill=skillz]", "kind": "trigger"}


def on_claude(target: Path, executable: Path, kinds: Sequence[str] = (), *, routing: bool = False) -> dict[str, object]:
    """Run `need` on a fake Claude executable, with every role on it."""
    config, out = target.parent / "harness.json", target.parent / "run"
    write_json(config, {"schema_version": 1, "adapter": "claude", "command": [str(executable)]})
    configuration = Configuration.load(config, MODEL)
    with pytest.raises(Stop) as stopped:
        _ = _need.need(target, out, MODEL, configuration=configuration, kinds=kinds, routing=routing)
    return _need.need(target, out, MODEL, live=True, configuration=configuration, kinds=kinds, routing=routing,
                      approve_cases=cast(str, stopped.value.data["suite_hash"]),
                      approve_budget=cast(dict[str, int], stopped.value.data["estimate"])["calls"])


def on_fake(tmp_path: Path, fake: FakeNeed) -> dict[str, object]:
    target, out = write_skill(tmp_path), tmp_path / "run"
    with pytest.raises(Stop) as stopped:
        _ = need(target, out, MODEL, factory=FakeNeed().open)
    return need(target, out, MODEL, live=True, factory=fake.open, approve_cases=cast(str, stopped.value.data["suite_hash"]),
                approve_budget=cast(dict[str, int], stopped.value.data["estimate"])["calls"])


def cost_of(result: dict[str, object]) -> dict[str, object]:
    return cast(dict[str, object], cast(dict[str, object], result["record"])["cost"])


def report_of(result: dict[str, object]) -> list[str]:
    return cast(str, result["report"]).splitlines()


@pytest.mark.ac("gh-952:AC-1")
def test_the_report_says_which_calls_each_dollar_figure_covers(tmp_path: Path) -> None:
    fake = FakeNeed(skill={"cost_usd": 0.25}, control={"cost_usd": 0.125},
                    spent={"usd": 1.6, "calls": 14, "priced_calls": 14})

    lines = report_of(on_fake(tmp_path, fake))

    arms = "arm cost (task calls of the trials, without voided attempts): skill 50 task tokens ($0.5000)"
    assert any(line.startswith(arms) for line in lines)
    assert ("run cost (every preflight, task, simulator, judge, and routing call): $1.6000; "
            "14 of 14 calls reported a cost") in lines


@pytest.mark.ac("gh-952:AC-2")
@pytest.mark.usefixtures("claude_in_process")
def test_the_run_total_is_the_sum_of_the_costs_that_the_host_reported_for_each_call(tmp_path: Path) -> None:
    result = on_claude(write_skill(tmp_path), in_process_claude(tmp_path, "control"))

    # 6 preflight calls at 0.125, and 4 task and 4 judge calls at 0.25.
    assert cost_of(result)["run"] == {"usd": 2.75, "calls": 14, "priced_calls": 14}
    assert cast(dict[str, object], cost_of(result)["skill"])["usd"] == 0.5


@pytest.mark.ac("gh-952:AC-3")
@pytest.mark.usefixtures("claude_in_process")
def test_the_run_total_is_unknown_when_a_call_reports_no_cost(tmp_path: Path) -> None:
    # `billed` reports a cost for each task and judge call, and none for the 6 preflight calls. Its control reads a skill
    # file, so each control trial runs two times.
    result = on_claude(write_skill(tmp_path), in_process_claude(tmp_path, "billed"))

    assert cost_of(result)["run"] == {"usd": None, "calls": 18, "priced_calls": 12}
    assert report_of(result)[-1].endswith("routing call): unknown; 12 of 18 calls reported a cost")


@pytest.mark.ac("gh-952:AC-3")
@pytest.mark.parametrize(("prompt", "run"), [
    (TRIGGER, {"usd": 2.9375, "calls": 17, "priced_calls": 17}),
    (STARTS, {"usd": None, "calls": 17, "priced_calls": 14}),
], ids=["answered", "stopped-at-a-tool-use"])
def test_a_routing_call_that_the_runner_stops_has_no_reported_cost(
        tmp_path: Path, prompt: dict[str, object], run: dict[str, object]) -> None:
    result = on_claude(write_skill(tmp_path, [entry("c1"), prompt]), fake_claude(tmp_path, "control"), routing=True)

    assert cost_of(result)["run"] == run


@pytest.mark.ac("gh-952:AC-4")
def test_a_journey_trial_and_its_run_report_their_cost(tmp_path: Path) -> None:
    result = on_claude(write_journey_skill(tmp_path), fake_claude(tmp_path, "control"), ("journey",))

    assert [row["cost_usd"] for row in cast(list[dict[str, object]], result["trials"])] == [0.25] * 4
    # 6 preflight calls at 0.125, and 4 task, 4 simulator, and 4 judge calls at 0.25.
    assert cost_of(result)["run"] == {"usd": 3.75, "calls": 18, "priced_calls": 18}


@pytest.mark.ac("gh-952:AC-4")
def test_a_conversation_costs_its_last_running_total_and_not_the_sum_of_its_turns(tmp_path: Path) -> None:
    _, result, _, budget = converse(tmp_path, "control", 3, [Reply("r1", False), Reply("r2", False)])

    assert budget.calls == 3
    assert result["cost_usd"] == 0.75  # The turns report 0.25, 0.5, and 0.75.


@pytest.mark.ac("gh-952:AC-4")
@pytest.mark.parametrize(("results", "prices"), [
    ([{"total_cost_usd": 0.25}, {"total_cost_usd": 0.5}], [(2, 0.5)]),
    ([{}, {"total_cost_usd": 0.5}], [(2, 0.5)]),
    ([{"total_cost_usd": 0.25}, {}], []),
    ([{"total_cost_usd": 0.5}, {"total_cost_usd": 0.25}], []),
    ([{"total_cost_usd": 0.25, "session_id": "a"}, {"total_cost_usd": 0.5, "session_id": "b"}], []),
    ([{"total_cost_usd": 0.5, "session_id": list[str]()}], []),
    ([{"total_cost_usd": 10**400}], []),
    ([{"total_cost_usd": 0, "is_error": True}], []),
    ([], []),
], ids=["running-total", "early-turn-silent", "last-turn-silent", "total-fell", "session-cleared",
        "invalid-session", "out-of-range", "crash", "no-result"])
def test_a_conversation_with_no_whole_total_stays_unpriced(
        results: list[dict[str, object]], prices: list[tuple[int, float]]) -> None:
    receipts: list[Receipt] = []

    _ = priced(receipts, "task", [{"type": "result"} | result for result in results], 2)

    assert [(receipt.calls, receipt.usd) for receipt in receipts if receipt.usd is not None] == prices


@pytest.mark.ac("gh-952:AC-5")
def test_the_spend_ratio_does_not_move_with_the_run_total(tmp_path: Path) -> None:
    usage = {"input_tokens": 100, "cached_input_tokens": 0, "output_tokens": 0}
    fake = FakeNeed(skill={"usage": usage}, spent={"usd": 99.0, "calls": 14, "priced_calls": 14})

    cost = cost_of(on_fake(tmp_path, fake))

    assert cost["spend_ratio"] == 4.0  # 200 task tokens of the skill arm against 50 of the control arm.
    assert cast(dict[str, object], cost["run"])["usd"] == 99.0


@pytest.mark.ac("gh-952:AC-2")
@pytest.mark.ac("gh-952:AC-5")
@pytest.mark.usefixtures("claude_in_process")
def test_a_voided_control_attempt_counts_in_the_run_total_and_not_in_the_arm_cost(tmp_path: Path) -> None:
    # Each control attempt of this mode calls the `Skill` tool, so each control trial runs two times.
    result = on_claude(write_skill(tmp_path), in_process_claude(tmp_path, "control-skill-tool"))

    voided = [row["voided"] for row in cast(list[dict[str, object]], result["trials"]) if row["arm"] == "control"]
    assert [len(cast(list[object], attempts)) for attempts in voided] == [1, 1]
    assert cast(dict[str, object], cost_of(result)["control"])["usd"] == 0.5
    # 6 preflight calls at 0.125, and 6 task and 4 judge calls at 0.25. A skill trial that did not load has no judge.
    assert cost_of(result)["run"] == {"usd": 3.25, "calls": 16, "priced_calls": 16}
