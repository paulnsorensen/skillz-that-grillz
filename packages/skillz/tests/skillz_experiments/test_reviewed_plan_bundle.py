"""Review a mixed suite and reach case approval through the installed runner."""
from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cases import loads_untrusted, mapping
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import approval_digest, read, write
from test_bundle import run_installed
from test_reviewed_plan import review_settings, review_suite


def _approval(tmp_path: Path, target: Path, out: Path, *flags: str) -> dict[str, object]:
    stop = run_installed(tmp_path, "run", "--target", str(target), "--out", str(out), *review_settings(tmp_path), *flags)
    assert stop.returncode == 1 and mapping(loads_untrusted(stop.stderr))["code"] == "cases-unapproved", stop.stderr
    assert not (out / "run.json").exists()
    return mapping(loads_untrusted(stop.stdout))


def test_review_command_and_journey_without_examples(tmp_path: Path) -> None:
    target, out = review_suite(tmp_path)
    args = ("--target", str(target), "--draft", str(out / DRAFT_NAME), "--edit", "prose")
    plan = run_installed(tmp_path, "plan", "--multi-pass", *args, *review_settings(tmp_path))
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
    target, out = review_suite(tmp_path)
    before = _approval(tmp_path, target, out)
    path = target / "evals/autoimprove.json"
    contract = read(path)
    mapping(mapping(contract["kinds"])["journey"])["rubric"] = "Check the order of the handoff."
    write(path, contract)
    after = _approval(tmp_path, target, out, "--approve-cases", str(before["case_hash"]))
    assert before["case_hash"] != after["case_hash"]


def test_existing_suite_identity(tmp_path: Path) -> None:
    target, out = review_suite(tmp_path)
    validation = run_installed(tmp_path, "validate", "--target", str(target), "--draft", str(out / DRAFT_NAME))
    contract = mapping(mapping(loads_untrusted(validation.stdout))["contract"])
    # Recorded with the packaged runner at 7d40cb8d, before removing grader examples.
    frozen = "c4a0abf4ddf844e507fcb63dcdb9a314a2827bac447b9302c247baba181f738f"
    assert _approval(tmp_path, target, out)["case_hash"] == approval_digest({"cases": frozen, "contract": contract["hash"]})
    assert contract["hash"] == "256031d09b3ccaf33c6db155b4fed1cd1b0817a81eafe46ccb7dd8adc7c15fae"


@pytest.mark.ac("gh-920:AC-1")
@pytest.mark.ac("gh-920:AC-2")
def test_plan_shows_measurement_coverage_without_a_review_or_host(tmp_path: Path) -> None:
    target, _ = review_suite(tmp_path)
    result = run_installed(tmp_path, "plan", "--target", str(target), "--kind", "journey", "--edit", "prose", "--seed", "42",
                           "--model", "sonnet", "--judge-model", "opus", "--harness", "claude", "--effort", "medium")
    assert result.returncode == 0, result.stderr
    preview = mapping(mapping(loads_untrusted(result.stdout))["preview"])
    assert preview["measurement"] == {"model": "sonnet", "judge_model": "opus", "harness": "claude", "effort": "medium"}
    assert "review_hash" not in preview
    assert preview["review_hash_covers"] == dict.fromkeys(
        ("--model", "--judge-model", "--harness", "--harness-config", "--effort", "--command", "--sandbox-read", "--sandbox-seconds"), False)
