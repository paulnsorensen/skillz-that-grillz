"""Keep proof review, sandbox availability, saved observations, and fresh scores distinct."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._budget import BudgetExhausted
from skillz_experiments._cases import Case, CodedError, mapping
from skillz_experiments._cli import main
from skillz_experiments._intake import intake_contract
from skillz_experiments._records import DEVELOPMENT, development_key, read, write
from skillz_experiments._runtime import SandboxTimeout
from skillz_experiments._validate import existing
from skillz_experiments.harness._prerequisites import prerequisites
from skillz_experiments.harness._transport import Transport
from skillz_experiments.run._diagnosis import attempt
from skillz_experiments.run._stop import Stop
from skillz_experiments.run._testing import measured_cases
from test_case_proof_cli import proof_target


def _one(root: Path) -> Path:
    target, _ = proof_target(root)
    evals = target / "evals/evals.json"
    data = read(evals)
    data["evals"] = cast(list[object], data["evals"])[:1]
    write(evals, data)
    return target


@pytest.mark.parametrize(("arguments", "message"), [
    (["--live"], "require --measure"),
    (["--measure", "--draft", "unused"], "offline inspection"),
    (["--kind", "journey"], "need --draft"),
    (["--measure"], "requires --out"),
])
def test_cli_rejects_mixed_modes_before_measurement(
        tmp_path: Path, arguments: list[str], message: str, capsys: pytest.CaptureFixture[str]) -> None:
    target = _one(tmp_path)
    assert main(["test", "--target", str(target), *arguments]) == 1
    assert message in capsys.readouterr().err


def test_proofs_require_trust_and_a_discriminating_pair(tmp_path: Path) -> None:
    target, _ = proof_target(tmp_path)
    static = existing(target, None, (), False)
    assert static.report["controls"] == "not-checked" and not static.report["ready"]
    with pytest.raises(Stop, match="check-proofs"):
        _ = measured_cases(static, intake_contract(target))
    outcome = existing(target, None, (), True).report
    assert not outcome["ok"] and not outcome["ready"] and outcome["controls"] == "failed"
    groups = mapping(outcome["finding_groups"])
    assert mapping(groups["case-proof-missing"])["count"] == 26
    assert mapping(groups["case-proof-score-mismatch"])["cases"] == ["a-1"]


def test_focus_needs_matching_inputs_and_proofs_but_allows_a_skill_repair(tmp_path: Path) -> None:
    target = _one(tmp_path)
    selected = existing(target, None, (), True)
    report = selected.report
    assert report["ready"] and report["layout"] == "all-exposed"
    assert report["controls"] == "checked" and report["behavior"] == "not-tested"
    assert report["live_calls"] == 0
    case, = selected.cases
    key = development_key(Case(case.identifier, case.family, case.split, case.request, case.files, case.expected,
                               case.source, False, kind=case.kind))
    row: dict[str, object] = {"key": key, "split": "train", "scores": [0, 1],
                              "control_key": mapping(report["control_keys"])["a-0"]}
    data: dict[str, object] = {"version": 1, "run_id": "before", "contract_hash": report["contract_hash"], "cases": {"a-0": row}}
    write(tmp_path / DEVELOPMENT, data)
    skill = target / "SKILL.md"
    _ = skill.write_text(skill.read_text() + "Describe the defect.\n")
    focused = existing(target, tmp_path, ["a-0"], True)
    assert focused.report["historical_scores"] == {"a-0": [0, 1]}
    assert focused.report["behavior"] == "not-tested"
    _ = (target / "evals/proofs/a-0/fail/output/answer.txt").write_text("another close failure")
    with pytest.raises(ValueError, match="controls changed"):
        _ = existing(target, tmp_path, ["a-0"], True)
    _ = (target / "evals/files/input.txt").write_text("another file")
    with pytest.raises(ValueError, match="inputs changed"):
        _ = existing(target, tmp_path, ["a-0"], False)
    data["contract_hash"] = "changed"
    write(tmp_path / DEVELOPMENT, data)
    with pytest.raises(ValueError, match="contract changed"):
        _ = existing(target, tmp_path, ["a-0"], False)


@pytest.mark.parametrize(("payload", "problem"), [
    ({"version": True}, "version 1"),
    ({"version": 1, "cases": {}, "extra": []}, "version 1"),
    ({"version": 1, "cases": {}, "prerequisites": {"tool": []}}, "argv"),
    ({"version": 1, "cases": {"a-0": {}}}, "command-only"),
])
def test_reject_malformed_controls(tmp_path: Path, payload: dict[str, object], problem: str) -> None:
    target = _one(tmp_path)
    write(target / "evals/grading.json", payload)
    with pytest.raises(ValueError, match=problem):
        _ = existing(target, None, (), False)


def test_judged_grading_only_joins_named_tasks_with_the_current_hash(tmp_path: Path) -> None:
    target = _one(tmp_path)
    path = target / "evals/autoimprove.json"
    config = read(path)
    config["kinds"] = {"task": {"grader": "judge", "rubric": "Match the reference."}}
    write(path, config)
    static = existing(target, None, (), False)
    assert static.report["missing_criteria"] == ["a-0"]
    with pytest.raises(Stop, match="missing criteria"):
        _ = measured_cases(static, intake_contract(target))
    grading = target / "evals/grading.json"
    write(grading, {"version": 1, "cases": {"route": {}}})
    with pytest.raises(ValueError, match="existing tasks"):
        _ = existing(target, None, (), False)
    saved = {"input_hash": mapping(static.report["inputs"])["a-0"],
             "criteria": [{"id": "check.diff", "text": "THE check SHALL reject the changed copy."}]}
    write(grading, {"version": 1, "cases": {"a-0": saved}})
    ready = existing(target, None, (), False)
    assert measured_cases(ready, intake_contract(target))[0].identifier == "a-0"
    assert ready.report["controls"] == "not-applicable"
    config["kinds"] = {"task": {"grader": "judge", "rubric": "Another reference."}}
    write(path, config)
    with pytest.raises(CodedError, match="contract changed"):
        _ = measured_cases(ready, intake_contract(target))
    with pytest.raises(CodedError, match="current input_hash"):
        _ = existing(target, None, (), False)


@pytest.mark.parametrize(("version", "split", "scores", "problem"), [
    (2, "train", [0, 1], "unsupported"),
    (1, "holdout", [0, 1], "development scores only"),
    (1, "train", [1], "two baseline scores"),
    (1, "train", [True, 1], "two baseline scores"),
    (1, "validation", [1, 1], "distinct"),
])
def test_no_fallback_for_bad_or_incomplete_development_indexes(
        tmp_path: Path, version: int, split: str, scores: list[int], problem: str) -> None:
    target = _one(tmp_path)
    write(tmp_path / DEVELOPMENT, {"version": version, "cases": {"a-0": {"scores": scores, "split": split}}})
    with pytest.raises(ValueError, match=problem):
        _ = existing(target, tmp_path, ["not-present"], False)


def test_focus_requires_a_baseline_and_unscored_cases_cannot_replace_tasks(tmp_path: Path) -> None:
    target = _one(tmp_path)
    with pytest.raises(ValueError, match="needs --baseline"):
        _ = existing(target, None, ["a-0"], False)
    evals = target / "evals/evals.json"
    data = read(evals)
    entry = cast(list[dict[str, object]], data["evals"])[0]
    del entry["family"]
    write(evals, data)
    with pytest.raises(CodedError, match="no family"):
        _ = existing(target, None, (), False)
    data["evals"] = [{"name": "route", "kind": "trigger", "prompt": "When?", "expected_output": "yes", "files": []}]
    write(evals, data)
    with pytest.raises(ValueError, match="no existing task"):
        _ = existing(target, None, (), False)


@pytest.mark.parametrize(("fault", "cause"), [
    (SandboxTimeout(), "timed out"), (OSError("sensitive"), "could not start"),
    (None, "sandbox unavailable"), (BudgetExhausted("deadline"), "deadline"),
])
def test_missing_sandbox_or_tool_never_becomes_a_bad_answer(fault: Exception | None, cause: str) -> None:
    class Failing:
        def sandbox(self, workspace: Path, argv: list[str]) -> None:
            assert workspace.is_dir() and argv == ["tool"]
            assert fault is not None
            raise fault

    task = cast(Transport, Failing() if fault else object())
    with pytest.raises(CodedError, match=cause) as raised:
        _ = prerequisites(task, {"probe": ["tool"]})
    if isinstance(fault, BudgetExhausted):
        assert raised.value is fault
    else:
        assert raised.value.details and raised.value.details["category"] == "environment-unavailable"
        assert "sensitive" not in str(raised.value)


@pytest.mark.parametrize(("levels", "diagnosis"), [
    ({"check.diff": 4, "explain.diff": 1}, {"explain.diff": "check-not-explained"}),
    ({"check.diff": 1, "explain.diff": 1}, {"check.diff": "check-failed-or-missing", "explain.diff": "unknown"}),
    ({"verified.answer": 4, "deliverable.answer": 1}, {"deliverable.answer": "incorrect-deliverable"}),
    ({"verified.export": 1, "deliverable.export": 1}, {"verified.export": "unknown", "deliverable.export": "unknown"}),
    ({"check.export": 2}, {"check.export": "unknown"}),
    ({"check.a": 4, "explain.b": 1}, {"explain.b": "unknown"}),
    ({"other": 1}, {"other": "unknown"}),
])
def test_repair_advice_requires_direct_evidence_and_preserves_marks(levels: dict[str, int], diagnosis: dict[str, str]) -> None:
    expected = {"criteria": [{"id": name, "text": "THE output SHALL match the reference.", "must": True} for name in levels]}
    case = Case("a", "a", "train", "ask", {}, expected, "skill", True, kind="task")
    item: dict[str, object] = {"score": 0, "scores": {"command": 1, "judge": 0},
                              "criteria": {name: {"level": level, "reason": "evidence"} for name, level in levels.items()}}
    original = deepcopy(item)
    result = attempt(case, item)
    assert result["diagnosis"] == diagnosis and result["levels"] == levels
    assert result["score"] == 0 and result["scores"] == item["scores"] and item == original
    assert set(mapping(result["unmet"])) == set(diagnosis)
    assert attempt(case, item | {"score": 1})["diagnosis"] == "unknown"
    assert attempt(case, item | {"gate_fault": "failed"})["diagnosis"] == "unknown"
    assert attempt(case, {"score": 0, "scores": {"command": 0}})["diagnosis"] == "unknown"
