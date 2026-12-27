"""Check the delivery pair and the runner’s handling of a missing grader runtime."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from skillz_experiments._contract import load_contract
from skillz_experiments._seed import seed_cases
from skillz_experiments.evaluation import CheckMemo
from skillz_experiments.run._outcomes import failed_outcome, holdout_scores, holdout_unscored
from test_graders import FakeJudge, SandboxedTask, case_and_candidate, contract, harness

TARGET = Path(__file__).resolve().parents[4] / "skills/skillz"
UV = "no-uv-project"
PYTHON = "no-uv-binary"


def test_only_the_availability_of_uv_changes_the_decision() -> None:
    cases = seed_cases(TARGET)
    assert cases is not None
    pair = {str(entry["id"]): entry for entry in cases if entry["id"] in (UV, PYTHON)}
    assert pair[UV]["family"] == pair[PYTHON]["family"] == "wedge-delivery"
    assert str(pair[UV]["request"]).replace("has uv", "lacks uv") == pair[PYTHON]["request"]


@pytest.mark.parametrize("prefix", ["", "cd evals/files && "])
def test_a_cold_uv_runtime_leaves_the_holdout_slot_unscored(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prefix: str) -> None:
    notes = "evals/files/notes-skill.md"
    files = {notes: f"Run `{prefix}uv run --script scripts/tags.py counts DIR`.",
             "evals/files/scripts/tags.py": "raise AssertionError"}
    grader = load_contract(TARGET).grader("task")
    case, candidate = case_and_candidate(tmp_path, "rewrite", contract(grader.argv[-1]), {notes: "Count tags."})
    case = replace(case, split="holdout")
    monkeypatch.setenv("PATH", str(tmp_path))
    judge = FakeJudge()
    runner = harness(monkeypatch, SandboxedTask(files), judge)
    with pytest.raises(RuntimeError, match="grader needs uv") as failure:
        _ = runner.evaluate(candidate, case, holdout=True, checks=CheckMemo())
    assert not judge.prompts
    outcome = failed_outcome(case, candidate, failure.value, arm="baseline", repeat=0)
    assert outcome["reason"] == "grader-setup" and holdout_unscored(outcome)
    assert holdout_scores([outcome], "baseline") == {}
