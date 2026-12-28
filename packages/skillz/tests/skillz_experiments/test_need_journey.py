"""`need --kind`: which cases run, what a journey row may hold, and what the suite hash covers."""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from _need_journey_skill import (
    CRITERION,
    NAMED,
    OPENING,
    add_row,
    journey,
    measured,
    record_of,
    stopped,
    write_contract,
    write_journey_skill,
)
from _need_skill import write_json, write_skill
from skillz_experiments._cases import CodedError
from skillz_experiments._cli import main
from skillz_experiments.harness import Configuration
from skillz_experiments.run import _need

BOTH = ("task", "journey")


def calls_of(sent: list[tuple[str, str, str, object]]) -> list[tuple[str, str, str]]:
    return sorted({(arm, case, text) for arm, case, text, _ in sent})


@pytest.mark.ac("gh-933:AC-29")
def test_need_with_no_kind_runs_the_task_cases_only(tmp_path: Path) -> None:
    result, fake = measured(write_journey_skill(tmp_path), tmp_path / "run")

    assert {case for _, case, _, _ in fake.calls} == {"c1"}
    assert record_of(result)["kinds"] == ["task"]


@pytest.mark.ac("gh-933:AC-30")
def test_a_journey_kind_runs_each_journey_case_in_both_arms(tmp_path: Path) -> None:
    cases = [journey(), journey("j2", family="planning")]
    result, fake = measured(write_journey_skill(tmp_path, cases), tmp_path / "run", kinds=("journey",))

    assert calls_of(fake.calls) == [(arm, case, OPENING) for arm in ("control", "skill") for case in ("j1", "j2")]
    record = record_of(result)
    assert record["kinds"] == ["journey"]
    assert [row["family"] for row in cast(list[dict[str, object]], record["families"])] == ["default", "planning"]


@pytest.mark.ac("gh-933:AC-30")
def test_the_estimate_prices_each_turn_of_a_journey_case(tmp_path: Path) -> None:
    stop, _ = stopped(write_journey_skill(tmp_path), tmp_path / "run", kinds=BOTH)

    estimate = cast(dict[str, dict[str, int]], stop.data["estimate"])
    # Two trials of one task case (2 calls) and one journey case (3 turns, 3 simulator calls, 1 judge call).
    assert estimate["skill"] == estimate["control"] == {"calls": 2 * (2 + 7)}


@pytest.mark.ac("gh-933:AC-30")
def test_a_task_adapter_with_no_conversation_stops_before_a_model_call(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_: object) -> bool:
        return False

    monkeypatch.setattr(Configuration, "supports_conversation", refuse)

    with pytest.raises(CodedError) as raised:
        _ = stopped(write_journey_skill(tmp_path), tmp_path / "run", kinds=("journey",))

    assert raised.value.code == "journey-unsupported"


@pytest.mark.ac("gh-933:AC-32")
def test_an_opening_that_names_the_skill_sends_the_control_prompt_in_the_control_arm(tmp_path: Path) -> None:
    target = write_journey_skill(tmp_path, [journey(request=NAMED)])
    add_row(target, "j1", NAMED, control_prompt="Plan the week.")

    _, fake = measured(target, tmp_path / "run", kinds=("journey",))

    assert calls_of(fake.calls) == [("control", "j1", "Plan the week."), ("skill", "j1", NAMED)]


@pytest.mark.ac("gh-933:AC-32")
def test_an_opening_that_names_the_skill_with_no_control_prompt_runs_in_neither_arm(tmp_path: Path) -> None:
    target = write_journey_skill(tmp_path, [journey(), journey("named", NAMED)])

    result, fake = measured(target, tmp_path / "run", kinds=("journey",))

    assert {case for _, case, _, _ in fake.calls} == {"j1"}
    assert record_of(result)["skipped"] == [{"case_id": "named", "reason": "not-applicable"}]


@pytest.mark.ac("gh-933:AC-33")
def test_a_kind_that_the_contract_does_not_declare_stops_before_a_model_call(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = write_skill(tmp_path)
    write_contract(target, journeys=False)

    with pytest.raises(CodedError) as raised:
        _ = _need.need(target, tmp_path / "run", "m", kinds=("journey",))
    code = main(["need", "--target", str(target), "--out", str(tmp_path / "cli"), "--model", "m", "--kind", "journey"])

    assert raised.value.code == "contract-kinds"
    assert code == 1 and json.loads(capsys.readouterr().err)["code"] == "contract-kinds"


def test_a_journey_row_holds_no_criteria(tmp_path: Path) -> None:
    target = write_journey_skill(tmp_path)
    add_row(target, "j1", OPENING, criteria=[CRITERION])

    with pytest.raises(CodedError) as raised:
        _ = stopped(target, tmp_path / "run", kinds=("journey",))

    assert raised.value.code == "grading-unreadable"


def test_a_journey_row_for_another_opening_is_stale(tmp_path: Path) -> None:
    target = write_journey_skill(tmp_path)
    add_row(target, "j1", "An older opening.")

    with pytest.raises(CodedError) as raised:
        _ = stopped(target, tmp_path / "run", kinds=("journey",))

    assert raised.value.code == "grading-stale"


def _cases(**changed: object) -> Callable[[Path], None]:
    return lambda target: write_json(target / "evals/journeys.json", [journey(**changed)])  # pyright: ignore[reportArgumentType]


CHANGES: dict[str, Callable[[Path], None]] = {
    "brief": _cases(brief="Wants a long plan."),
    "turns": _cases(max_turns=4),
    "criteria": _cases(expected={"must": ["gives a plan"], "criteria": [CRITERION | {"text": "THE plan SHALL be short."}]}),
    "case-check": _cases(checks=[{"name": "says", "reply": {"has": "plan"}}]),
    "skill-check": lambda target: write_contract(target, [{"name": "loads", "skill": {"needs": ["skillz"]}}]),
    "rubric": lambda target: write_contract(target, rubric="Grade the length."),
    "control-prompt": lambda target: add_row(target, "j1", OPENING, control_prompt="Plan it."),
}


@pytest.mark.parametrize("change", CHANGES)
def test_a_change_of_a_selected_journey_changes_the_suite_hash(tmp_path: Path, change: str) -> None:
    target = write_journey_skill(tmp_path)
    before = stopped(target, tmp_path / "run", kinds=("journey",))[0].data["suite_hash"]

    CHANGES[change](target)

    assert stopped(target, tmp_path / "run", kinds=("journey",))[0].data["suite_hash"] != before


def test_the_selected_kinds_are_part_of_the_suite_hash(tmp_path: Path) -> None:
    target = write_journey_skill(tmp_path)

    hashes = [stopped(target, tmp_path / "run", kinds=kinds)[0].data["suite_hash"]
              for kinds in ((), ("journey",), BOTH)]

    assert len(set(cast(list[str], hashes))) == 3
