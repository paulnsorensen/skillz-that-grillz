"""The suite of a `need` run: which cases run, what grades them, what stops the run, and what the suite hash covers."""
from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from _need_skill import CRITERION, entry, grading, write_grading, write_json, write_skill
from skillz_experiments._cases import CodedError
from skillz_experiments._contract import Contract, Grader
from skillz_experiments._intake import intake_contract
from skillz_experiments._seed import seed_cases
from skillz_experiments.run import _need_report, _need_suite


def stopped(target: Path) -> CodedError:
    with pytest.raises(CodedError) as error:
        _ = _need_suite.load(target)
    return error.value


@pytest.mark.ac("gh-933:AC-16")
def test_a_case_with_no_family_counts_in_the_family_default(tmp_path: Path) -> None:
    target = write_skill(tmp_path, [entry("c1"), entry("c2", family="notes"),
                                    {"name": "t1", "prompt": "hi", "kind": "trigger"}])

    suite = _need_suite.load(target)

    assert [(case.identifier, case.family) for case in suite.cases] == [("c1", "default"), ("c2", "notes")]


@pytest.mark.ac("gh-933:AC-10")
def test_a_judged_case_holds_the_committed_criteria_and_no_assertion(tmp_path: Path) -> None:
    [case] = _need_suite.load(write_skill(tmp_path)).cases

    assert case.expected == {"expected_output": "A report.", "criteria": [CRITERION]}


@pytest.mark.ac("gh-933:AC-9")
@pytest.mark.parametrize("row", [None, {"criteria": []}, {}], ids=["no-row", "empty", "no-criteria"])
def test_a_judged_case_with_no_criteria_stops(tmp_path: Path, row: dict[str, object] | None) -> None:
    target = write_skill(tmp_path)
    current = grading(target)["c1"]["input_hash"]
    write_grading(target, {} if row is None else {"c1": {"input_hash": current} | row})

    error = stopped(target)

    assert error.code == "case-criteria-missing"
    assert error.details == {"cases": [{"case_id": "c1", "input_hash": current}]}


@pytest.mark.ac("gh-933:AC-9")
@pytest.mark.parametrize("row", [{"criteria": [CRITERION]}, {"control_prompt": "Write it."}], ids=["criteria", "prompt-only"])
def test_a_row_of_another_input_is_stale(tmp_path: Path, row: dict[str, object]) -> None:
    target = write_skill(tmp_path)
    current = grading(target)["c1"]["input_hash"]
    write_grading(target, {"c1": {"input_hash": "old"} | row})

    error = stopped(target)

    assert error.code == "grading-stale"
    assert error.details == {"cases": [{"case_id": "c1", "input_hash": current}]}


@pytest.mark.parametrize("document", [
    [], {"version": 2, "cases": {}}, {"version": 1}, {"version": 1, "cases": {"c1": {"criteria": []}}},
    {"version": 1, "cases": {"c1": {"input_hash": "x", "extra": 1}}},
    {"version": 1, "cases": {"c1": {"input_hash": "x", "control_prompt": " "}}},
], ids=["list", "version", "no-cases", "no-hash", "unknown-key", "blank-prompt"])
def test_a_malformed_grading_file_stops(tmp_path: Path, document: object) -> None:
    target = write_skill(tmp_path)
    write_json(target / "evals/grading.json", document)

    assert stopped(target).code == "grading-unreadable"


@pytest.mark.ac("gh-933:AC-13")
@pytest.mark.parametrize("prompt", ["Run /skillz now.", "Use $skillz here."])
def test_a_control_prompt_that_calls_the_skill_stops(tmp_path: Path, prompt: str) -> None:
    target = write_skill(tmp_path, prompts={"c1": prompt})

    assert stopped(target).code == "control-prompt-names-skill"


@pytest.mark.ac("gh-933:AC-13")
def test_a_bare_name_in_a_control_prompt_does_not_stop(tmp_path: Path) -> None:
    suite = _need_suite.load(write_skill(tmp_path, prompts={"c1": "Write about skillz."}))

    assert suite.control_prompts == {"c1": "Write about skillz."}


@pytest.mark.ac("gh-933:AC-12")
@pytest.mark.parametrize("prompt, named", [
    ("Run /skillz on this.", True), ("Use $skillz.", True), ("Ask skillz, then stop.", True),
    ("Run skillz-pro on this.", False), ("Run my-skillz.", False), ("The skillzed report.", False),
])
def test_a_case_that_names_the_skill_with_no_control_prompt_is_skipped(tmp_path: Path, prompt: str, named: bool) -> None:
    suite = _need_suite.load(write_skill(tmp_path, [entry("c1", prompt), entry("c2")]))

    assert [case.identifier for case in suite.cases] == (["c2"] if named else ["c1", "c2"])
    assert list(suite.skipped) == ([{"case_id": "c1", "reason": "not-applicable",
                                     "input_hash": _need_suite.input_hash(prompt, {})}] if named else [])


@pytest.mark.parametrize("entries", [
    [{"name": "t1", "prompt": "hi", "kind": "trigger"}], [entry("c1", "Run /skillz.")],
], ids=["no-task-case", "all-skipped"])
def test_an_empty_selection_stops(tmp_path: Path, entries: list[dict[str, object]]) -> None:
    error = stopped(write_skill(tmp_path, entries))

    assert error.code == "cases-missing" and "evals/evals.json" in str(error)


def test_a_contract_with_no_task_kind_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = write_skill(tmp_path)
    _regrade(monkeypatch, replace(intake_contract(target), kinds={}))

    assert stopped(target).code == "contract-kinds"


@pytest.mark.parametrize("grader", [Grader("journey", rubric="Grade it."), Grader("audit", rubric="Grade it.")],
                         ids=["journey", "audit"])
def test_a_task_grader_that_no_arm_can_run_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, grader: Grader) -> None:
    target = write_skill(tmp_path)
    _regrade(monkeypatch, replace(intake_contract(target), kinds={"task": grader}))

    error = stopped(target)

    assert error.code == "contract-kinds" and f"with `{grader.type}`" in str(error)

def _regrade(monkeypatch: pytest.MonkeyPatch, contract: Contract) -> None:
    def read(_target: Path) -> Contract:
        return contract

    monkeypatch.setattr(_need_suite, "intake_contract", read)


def _change_request(target: Path) -> None:
    write_json(target / "evals/evals.json", {"evals": [entry("c1", "Write the monthly report.")]})
    row = grading(target)["c1"] | {"input_hash": _need_suite.input_hash("Write the monthly report.", {})}
    write_grading(target, {"c1": row})


def _change_row(**changes: object) -> Callable[[Path], None]:
    return lambda target: write_grading(target, {"c1": grading(target)["c1"] | changes})


@pytest.mark.ac("gh-933:AC-3")
@pytest.mark.parametrize("change", [
    _change_request, _change_row(criteria=[CRITERION | {"text": "THE answer SHALL name the month"}]),
    _change_row(control_prompt="Write it."), "grader", "invocation", "statistics", "gate-file", "capture-file",
], ids=["input", "criterion", "control-prompt", "grader", "invocation", "statistics", "gate-file", "capture-file"])
def test_the_suite_hash_covers_what_the_result_depends_on(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: object) -> None:
    target, gate = write_skill(tmp_path), tmp_path / "gate.py"
    if change in ("gate-file", "capture-file"):
        _ = gate.write_text("print(1)\n")
        contract, argv = intake_contract(target), (sys.executable, str(gate))
        grader = (Grader("command", argv=argv) if change == "gate-file"
                  else replace(contract.grader("task"), capture=argv))
        _regrade(monkeypatch, replace(contract, kinds={"task": grader}))
    before = _need_suite.load(target).identity
    assert _need_suite.load(target).identity == before

    if change in ("gate-file", "capture-file"):
        _ = gate.write_text("print(0)\n")
    elif change == "grader":
        contract = intake_contract(target)
        other = replace(contract.grader("task"), rubric="Grade harder.")
        _regrade(monkeypatch, replace(contract, kinds={"task": other}))
    elif change == "invocation":
        contract = intake_contract(target)
        _regrade(monkeypatch, replace(contract, invocation=contract.invocation + " Answer in French."))
    elif change == "statistics":
        monkeypatch.setitem(_need_report.SETTINGS, "trials", 3)
    else:
        cast(Callable[[Path], None], change)(target)

    assert _need_suite.load(target).identity != before


@pytest.mark.ac("gh-933:AC-3")
def test_the_suite_hash_covers_a_capture_beside_a_kind_that_ends_in_capture(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target, capture, gate = write_skill(tmp_path), tmp_path / "capture.py", tmp_path / "gate.py"
    _ = capture.write_text("print(1)\n")
    _ = gate.write_text("print(1)\n")
    contract = intake_contract(target)
    kinds = {"task": replace(contract.grader("task"), capture=(sys.executable, str(capture))),
             "task-capture": Grader("journey", argv=(sys.executable, str(gate)), rubric="Grade the talk.")}
    _regrade(monkeypatch, replace(contract, kinds=kinds))
    before = _need_suite.load(target, ("task", "task-capture")).identity

    _ = capture.write_text("print(0)\n")

    assert _need_suite.load(target, ("task", "task-capture")).identity != before


def test_the_suite_hash_ignores_a_kind_that_need_does_not_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = write_skill(tmp_path)
    contract = intake_contract(target)
    _regrade(monkeypatch, replace(contract, kinds=contract.kinds | {"trigger": Grader("judge", rubric="One.")}))
    before = _need_suite.load(target).identity

    _regrade(monkeypatch, replace(contract, kinds=contract.kinds | {"trigger": Grader("judge", rubric="Two.")}))

    assert _need_suite.load(target).identity == before


def test_a_grader_file_that_cannot_run_stops_with_the_next_step_of_need(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = write_skill(tmp_path)
    missing = Grader("command", argv=(str(tmp_path / "no-gate"),))
    _regrade(monkeypatch, replace(intake_contract(target), kinds={"task": missing}))

    error = stopped(target)

    assert error.code == "review-changed" and "call need again" in str(error) and "multi-pass" not in str(error)


@pytest.mark.parametrize("path, skipped", [
    ("evals/files/skills/note.md", True), ("evals/files/docs/skills/a/note.md", True), ("evals/files/my-skills/note.md", False),
    ("evals/files/docs/skills", True),
], ids=["top", "nested", "other-name", "file-named-skills"])
def test_a_case_with_a_file_under_a_skills_directory_is_skipped(tmp_path: Path, path: str, skipped: bool) -> None:
    target = write_skill(tmp_path, [entry("c1", files=[path]), entry("c2")])
    (target / path).parent.mkdir(parents=True)
    _ = (target / path).write_text("note\n")
    [seeded, _other] = seed_cases(target) or []
    row = grading(target)["c1"] | {"input_hash": _need_suite.input_hash(
        cast(str, seeded["request"]), cast(dict[str, str], seeded["files"]))}
    write_grading(target, grading(target) | {"c1": row})

    suite = _need_suite.load(target)

    assert [case.identifier for case in suite.cases] == (["c2"] if skipped else ["c1", "c2"])
    assert list(suite.skipped) == ([{"case_id": "c1", "reason": "files-under-skills"}] if skipped else [])


@pytest.mark.ac("gh-933:AC-20")
def test_the_earlier_records_are_read_from_the_skill(tmp_path: Path) -> None:
    target = write_skill(tmp_path)
    assert _need_suite.earlier_records(target) == []

    write_json(target / "evals/need.json", {"version": 1, "records": []})

    assert _need_suite.earlier_records(target) == []


@pytest.mark.parametrize("document", [
    [], {"version": 2, "records": []}, {"version": 1, "records": {}}, {"version": 1, "records": [{"harness": "claude"}]},
], ids=["list", "version", "records", "record"])
def test_a_malformed_record_file_stops(tmp_path: Path, document: object) -> None:
    target = write_skill(tmp_path)
    write_json(target / "evals/need.json", document)

    with pytest.raises(CodedError) as error:
        _ = _need_suite.earlier_records(target)

    assert error.value.code == "need-records-unreadable"
