"""Review a mixed suite and reach case approval through the installed runner."""
from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cli import main
from skillz_experiments._cases import loads_untrusted, mapping
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import approval_digest, read, write
from test_bundle import run_installed
from test_contract import echo_skill, set_contract
from test_journey_kinds import RUBRIC_B, ZERO_GATE, journeys, tasks

Capture = pytest.CaptureFixture[str]


def plan_multi_pass(target: Path, draft: Path, capture: Capture, *args: str, success: bool = True) -> dict[str, object]:
    code = main(["plan", "--multi-pass", "--target", str(target), "--draft", str(draft), *args])
    result = capture.readouterr()
    assert code == (0 if success else 1), result.err or result.out
    report = mapping(loads_untrusted(result.out))
    assert report["ok"] is success
    return report


def _suite(tmp_path: Path) -> tuple[Path, Path]:
    target = echo_skill(tmp_path)
    command = ["python3", "-I", "-c", ZERO_GATE]
    set_contract(target, kinds={"task": {"grader": "command", "argv": command},
                                "journey": {"grader": "journey", "argv": command, "rubric": RUBRIC_B}})
    out = tmp_path / "run"
    out.mkdir(mode=0o700)
    write(out / DRAFT_NAME, tasks(6) + journeys("journey", "j", families=6))
    return target, out


def _approval(tmp_path: Path, target: Path, out: Path, *flags: str) -> dict[str, object]:
    # Resolve a real, fail-closed executable. Approval stops before any harness call.
    config = tmp_path / "offline.json"
    write(config, {"schema_version": 1, "adapter": "claude", "command": ["false"]})
    stop = run_installed(tmp_path, "run", "--target", str(target), "--out", str(out), "--model", "offline",
                         "--harness-config", str(config), *flags)
    assert stop.returncode == 1 and mapping(loads_untrusted(stop.stderr))["code"] == "cases-unapproved", stop.stderr
    assert not (out / "run.json").exists()
    return mapping(loads_untrusted(stop.stdout))


def test_review_command_and_journey_without_examples(tmp_path: Path) -> None:
    target, out = _suite(tmp_path)
    args = ("--target", str(target), "--draft", str(out / DRAFT_NAME), "--edit", "prose")
    plan = run_installed(tmp_path, "plan", "--multi-pass", *args)
    report = mapping(loads_untrusted(plan.stdout))
    codes = {row["code"] for row in cast(list[dict[str, object]], report["findings"])}
    assert (plan.returncode, report["ok"]) == (0, True), codes
    review = mapping(report["preview"])["review_hash"]
    assert isinstance(review, str) and len(review) == 64
    checked = run_installed(tmp_path, "validate", *args)
    validation = mapping(loads_untrusted(checked.stdout))
    assert checked.returncode == 0 and validation["ok"] and validation["findings"] == []
    assert _approval(tmp_path, target, out, "--reviewed-plan", review)["reviewed_plan"] == review


def test_a_changed_rubric_requires_fresh_case_approval(tmp_path: Path) -> None:
    target, out = _suite(tmp_path)
    before = _approval(tmp_path, target, out)
    path = target / "evals/autoimprove.json"
    contract = read(path)
    mapping(mapping(contract["kinds"])["journey"])["rubric"] = "Check the order of the handoff."
    write(path, contract)
    after = _approval(tmp_path, target, out, "--approve-cases", str(before["case_hash"]))
    assert before["case_hash"] != after["case_hash"]


def test_existing_suite_identity(tmp_path: Path) -> None:
    target, out = _suite(tmp_path)
    validation = run_installed(tmp_path, "validate", "--target", str(target), "--draft", str(out / DRAFT_NAME))
    contract = mapping(mapping(loads_untrusted(validation.stdout))["contract"])
    # Recorded with the packaged runner at 7d40cb8d, before removing grader examples.
    frozen = "c4a0abf4ddf844e507fcb63dcdb9a314a2827bac447b9302c247baba181f738f"
    assert _approval(tmp_path, target, out)["case_hash"] == approval_digest({"cases": frozen, "contract": contract["hash"]})
    assert contract["hash"] == "256031d09b3ccaf33c6db155b4fed1cd1b0817a81eafe46ccb7dd8adc7c15fae"


@pytest.mark.parametrize("changed", ["case", "contract"])
def test_review_refuses_changed_inputs_before_approval(tmp_path: Path, capsys: Capture, changed: str) -> None:
    target, out = _suite(tmp_path)
    draft = out / DRAFT_NAME
    plan = plan_multi_pass(target, draft, capsys, "--edit", "prose")
    review = str(mapping(plan["preview"])["review_hash"])
    if changed == "case":
        cases = cast(list[dict[str, object]], loads_untrusted(draft.read_text()))
        cases[0]["request"] = "Answer a different question."
        write(draft, cases)
    else:
        path = target / "evals/autoimprove.json"
        contract = read(path)
        mapping(mapping(contract["kinds"])["journey"])["rubric"] = "Check the order of the handoff."
        write(path, contract)
    config = tmp_path / "offline.json"
    write(config, {"schema_version": 1, "adapter": "claude", "command": ["false"]})
    code = main(["run", "--target", str(target), "--out", str(out), "--model", "offline",
                 "--harness-config", str(config), "--reviewed-plan", review])
    result = capsys.readouterr()
    assert code == 1 and mapping(loads_untrusted(result.err))["code"] == "review-changed", result.err
    assert not (out / "run.json").exists()
