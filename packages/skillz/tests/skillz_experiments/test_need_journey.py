"""`need --kind`: which cases run, what a journey row may hold, and what the suite hash covers."""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from _need_journey_skill import (
    CRITERION,
    MODEL,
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
from _need_skill import FakeNeed, write_json, write_skill
from claude_need import need
from skillz_experiments._cases import CodedError
from skillz_experiments._cli import main
from skillz_experiments.harness import Configuration
from skillz_experiments.run import Stop, _need_suite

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


def test_a_family_named_after_its_first_journey_stays_together(tmp_path: Path) -> None:
    cases = [journey(case, family="plan") for case in ("plan", "plan-2", "plan-3")]
    result, _ = measured(write_journey_skill(tmp_path, cases), tmp_path / "run", kinds=("journey",))

    record = record_of(result)
    families = cast(list[dict[str, object]], record["families"])
    assert [(row["family"], row["cases"], row["finding"]) for row in families] == [("plan", 3, "skill-better")]
    assert record["answer"] == "needed"


@pytest.mark.ac("gh-933:AC-30")
def test_the_estimate_prices_each_turn_of_a_journey_case(tmp_path: Path) -> None:
    stop, _ = stopped(write_journey_skill(tmp_path), tmp_path / "run", kinds=BOTH)

    estimate = cast(dict[str, dict[str, int]], stop.data["estimate"])
    # Two trials of one task case (2 calls) and one journey case (3 turns, 3 simulator calls, 1 judge call).
    plan = cast(dict[str, object], stop.data["trial_plan"])
    cases = cast(dict[str, dict[str, object]], plan["cases"])
    assert set(cases) == {"c1", "j1"} and set(cast(dict[str, object], plan["graders"])) == set(BOTH)
    assert cases["j1"]["max_turns"] == 3 and "brief" not in cases["j1"] and "max_turns" not in cases["c1"]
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


def test_removing_a_control_prompt_revokes_approval_for_the_same_kind(tmp_path: Path) -> None:
    target = write_journey_skill(tmp_path, [journey(), journey("named", NAMED)])
    add_row(target, "named", NAMED, control_prompt="Plan the week.")
    out, kinds = tmp_path / "run", ("journey",)
    approved, _ = stopped(target, out, kinds=kinds)
    before = cast(dict[str, object], approved.data["trial_plan"])
    assert set(cast(dict[str, object], before["cases"])) == {"j1", "named"}

    add_row(target, "named", NAMED)
    fake = FakeNeed()
    with pytest.raises(Stop) as rejected:
        _ = need(target, out, MODEL, kinds=kinds, live=True, factory=fake.open,
                 approve_cases=cast(str, approved.data["suite_hash"]),
                 approve_budget=cast(dict[str, int], approved.data["estimate"])["calls"])
    assert rejected.value.code == "cases-unapproved"
    after = cast(dict[str, object], rejected.value.data["trial_plan"])
    assert set(cast(dict[str, object], after["cases"])) == {"j1"}
    assert fake.opened == 0 and not (out / "need.json").exists()

    result, fresh = measured(target, out, kinds=kinds)
    assert record_of(result)["kinds"] == ["journey"]
    assert {case for _, case, _, _ in fresh.calls} == {"j1"}


@pytest.mark.ac("gh-933:AC-33")
def test_a_kind_that_the_contract_does_not_declare_stops_before_a_model_call(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = write_skill(tmp_path)
    write_contract(target, journeys=False)

    with pytest.raises(CodedError) as raised:
        _ = need(target, tmp_path / "run", "m", kinds=("journey",))
    code = main(["need", "--target", str(target), "--out", str(tmp_path / "cli"), "--model", "m", "--kind", "journey",
                 "--harness", "claude"])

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


def _kept_checks(root: Path, check: dict[str, object]) -> list[str]:
    target = write_journey_skill(root, checks=[{"name": "measured"} | check])
    return [kept.name for kept in _need_suite.load(target, ("journey",)).contract.grader("journey").checks]


@pytest.mark.ac("gh-933:AC-31")
@pytest.mark.parametrize("check", [
    {"reply": {"has": r"\bskillz\b"}},
    {"reply": {"lacks": r"uses\sskillz"}},
    {"file": {"path": ["*.md"], "has": r"\Askillz\Z"}},
    {"ran": {"lacks": r"run\tskillz"}},
    {"before": {"first": [r"said:\bskillz\b"], "then": ["edit:*.py"]}},
    {"reply": {"has": "^skillz$"}},
    {"reply": {"has": "(skillz|other)"}},
    {"reply": {"has": r"\/skillz"}},
    {"reply": {"has": r"\$skillz"}},
    {"skill": {"needs": ["skillz"]}},
    {"before": {"first": ["skill:plugin:/skillz"], "then": ["edit:app.py"]}},
])
def test_a_check_that_names_the_skill_is_dropped(tmp_path: Path, check: dict[str, object]) -> None:
    assert _kept_checks(tmp_path, check) == []


@pytest.mark.ac("gh-933:AC-31")
@pytest.mark.parametrize("check", [
    {"reply": {"has": r"\bskillzy\b"}},
    {"reply": {"has": r"\bmy-skillz"}},
    {"reply": {"has": r"my\-skillz"}},
    {"reply": {"has": r"\\bskillz"}},
    {"skill": {"never": ["my-skillz"]}},
])
def test_a_check_that_names_a_longer_word_is_kept(tmp_path: Path, check: dict[str, object]) -> None:
    assert _kept_checks(tmp_path, check) == ["measured"]


@pytest.mark.ac("gh-933:AC-31")
def test_a_skill_free_first_event_keeps_the_check(tmp_path: Path) -> None:
    check = {"name": "peer-or-ready", "before": {"first": ["skill:cure", "said:ready"], "then": ["edit:app.py"]}}
    target = write_journey_skill(tmp_path, checks=[check])
    stop, fake = stopped(target, tmp_path / "run", kinds=("journey",))

    assert stop.code == "cases-unapproved" and fake.opened == 0
    plan = cast(dict[str, object], stop.data["trial_plan"])
    graders = cast(dict[str, dict[str, object]], plan["graders"])
    assert graders["journey"]["checks"] == [check]


@pytest.mark.ac("gh-933:AC-31")
def test_peer_checks_in_unselected_kinds_and_skipped_cases_do_not_stop_need(tmp_path: Path) -> None:
    check = {"name": "peer", "skill": {"needs": ["cure"]}}
    target = write_journey_skill(tmp_path, [journey(), journey("skipped", NAMED, checks=[check])], [check])
    assert _need_suite.load(target).case_ids == ["c1"]

    write_contract(target)
    suite = _need_suite.load(target, ("journey",))
    assert suite.case_ids == ["j1"]
    assert [item["case_id"] for item in suite.skipped] == ["skipped"]


@pytest.mark.ac("gh-933:AC-31")
@pytest.mark.parametrize("source, kept", [
    (r"\x20skillz\b", []), (r"\u0020skillz", []), (r"\040skillz", []), (r"my\x2Dskillz", ["measured"]),
], ids=["hex-space", "unicode-space", "octal-space", "hex-hyphen"])
def test_a_numeric_escape_is_read_whole_before_the_name(tmp_path: Path, source: str, kept: list[str]) -> None:
    assert _kept_checks(tmp_path, {"reply": {"has": source}}) == kept


@pytest.mark.ac("gh-933:AC-31")
def test_the_approval_and_the_record_name_each_dropped_check(tmp_path: Path) -> None:
    checks: list[dict[str, object]] = [{"name": "loads", "skill": {"needs": ["skillz"]}},
                                       {"name": "answers", "reply": {"has": "plan"}}]
    target = write_journey_skill(tmp_path, checks=checks)
    dropped = [{"kind": "journey", "check": "loads"}]

    stop, _ = stopped(target, tmp_path / "run", kinds=("journey",))
    result, _ = measured(target, tmp_path / "run", kinds=("journey",))

    assert stop.data["dropped_checks"] == dropped
    assert result["trial_plan"] == stop.data["trial_plan"]
    graders = cast(dict[str, dict[str, object]], cast(dict[str, object], result["trial_plan"])["graders"])
    assert [check["name"] for check in cast(list[dict[str, object]], graders["journey"]["checks"])] == ["answers"]
    assert "Checks left out of the score: journey/loads." in cast(str, stop.data["question"])
    assert record_of(result)["dropped_checks"] == dropped
    assert "checks left out of the score: journey/loads" in cast(str, result["report"]).splitlines()


@pytest.mark.ac("gh-933:AC-31")
def test_a_run_with_no_dropped_check_says_none_and_reports_no_line(tmp_path: Path) -> None:
    target = write_journey_skill(tmp_path)

    stop, _ = stopped(target, tmp_path / "run", kinds=("journey",))
    result, _ = measured(target, tmp_path / "run", kinds=("journey",))

    assert stop.data["dropped_checks"] == []
    assert "Checks left out of the score: none." in cast(str, stop.data["question"])
    assert record_of(result)["dropped_checks"] == []
    assert "left out" not in cast(str, result["report"])


@pytest.mark.ac("gh-933:AC-31")
def test_the_question_names_each_selected_kind_that_runs_a_gate_command(tmp_path: Path) -> None:
    target = write_journey_skill(tmp_path)
    write_json(target / "evals/autoimprove.json", {
        "schema_version": 1, "status": "approved", "skill": "skillz", "invocation": "/skillz",
        "kinds": {"task": {"grader": "judge", "rubric": "Grade the report."},
                  "journey": {"grader": "journey", "rubric": "Grade the plan.", "argv": ["python3", "-c", "pass"]}}})
    clause = "Kind journey runs its gate command in both arms."

    selected, _ = stopped(target, tmp_path / "run", kinds=("journey",))
    other, _ = stopped(target, tmp_path / "other")

    assert clause in cast(str, selected.data["question"])
    assert "gate command" not in cast(str, other.data["question"])
