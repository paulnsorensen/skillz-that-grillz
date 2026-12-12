"""Run the shipped task grader on the actual seed fixtures and trusted example outputs."""
from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._contract import load_contract
from skillz_experiments._seed import seed_cases
from skillz_experiments.evaluation import CheckMemo
from skillz_experiments.run._outcomes import failed_outcome, holdout_scores, holdout_unscored
from test_graders import FakeJudge, SandboxedTask, case_and_candidate, contract, harness

TARGET = Path(__file__).resolve().parents[4] / "skills/skillz"
UV = "no-uv-project"
PYTHON = "no-uv-binary"


def _stage(tmp_path: Path, case_id: str, delivery: str, side: str = "pass") -> Path:
    cases = seed_cases(TARGET)
    assert cases is not None
    case = next(entry for entry in cases if entry["id"] == case_id)
    for name, text in cast(dict[str, str], case["files"]).items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text(text)
    return shutil.copytree(TARGET / "evals/proofs" / delivery / side / "output", tmp_path / "output")


def _grade(tmp_path: Path) -> dict[str, object]:
    grader = load_contract(TARGET).grader("task")
    assert grader.type == "hybrid"
    done = subprocess.run(grader.argv, cwd=tmp_path, capture_output=True, text=True, timeout=20, check=True)
    return cast(dict[str, object], json.loads(done.stdout))


def test_only_the_availability_of_uv_changes_the_decision() -> None:
    cases = seed_cases(TARGET)
    assert cases is not None
    pair = {str(entry["id"]): entry for entry in cases if entry["id"] in (UV, PYTHON)}
    assert pair[UV]["family"] == pair[PYTHON]["family"] == "wedge-delivery"
    assert str(pair[UV]["request"]).replace("has uv", "lacks uv") == pair[PYTHON]["request"]


@pytest.mark.parametrize(("case", "delivery", "side", "reason"), [
    (UV, PYTHON, "pass", "wrong or missing command"),
    (PYTHON, UV, "pass", "wrong or missing command"),
    (UV, UV, "fail", "missing notes-skill.md or scripts/tags.py"),
    (PYTHON, PYTHON, "fail", "wrong counts or tie order"),
])
def test_the_grader_rejects_plausible_but_wrong_deliveries(
        tmp_path: Path, case: str, delivery: str, side: str, reason: str) -> None:
    output = _stage(tmp_path, case, delivery, side)
    _ = (output / "answer.txt").write_text("I installed the helper and checked its output.")
    result = _grade(tmp_path)
    assert result["score"] == 0 and reason in str(result["failed"])


@pytest.mark.parametrize("name", ["pyproject.toml", "wedge.toml", "uv.lock"])
def test_a_correct_helper_cannot_justify_adding_a_project(tmp_path: Path, name: str) -> None:
    output = _stage(tmp_path, PYTHON, PYTHON)
    assert _grade(tmp_path) == {"score": 1}
    (output / "evals/files" / name).touch()
    assert _grade(tmp_path) == {"score": 0, "failed": ["unexpected project or packaging files"]}


@pytest.mark.parametrize("command", [
    "cd evals/files && python3 -I scripts/tags.py counts DIR",
    "python3 -I ./scripts/tags.py counts DIR",
])
def test_the_skill_may_resolve_the_helper_relative_to_its_directory(tmp_path: Path, command: str) -> None:
    output = _stage(tmp_path, PYTHON, PYTHON)
    _ = (output / "evals/files/notes-skill.md").write_text(f"Run `{command}`.")
    assert _grade(tmp_path) == {"score": 1}


@pytest.mark.parametrize("command", [
    "`echo python3 -I scripts/tags.py counts DIR`",
    "`cd evals/files && uv run --script scripts/tags.py counts DIR`",
    "`cd /does-not-exist && python3 -I scripts/tags.py counts DIR`",
    "`left`python3 -I scripts/tags.py counts DIR`right`",
    "`left\ncontinued`python3 -I scripts/tags.py counts DIR`right`",
    "`python3 -I scripts/tags.py counts DIR --extra`",
    "python3 -I scripts/tags.py counts DIR",
])
def test_the_span_must_end_with_an_invocation_for_this_host(tmp_path: Path, command: str) -> None:
    output = _stage(tmp_path, PYTHON, PYTHON)
    _ = (output / "evals/files/notes-skill.md").write_text(f"Run {command}.")
    assert _grade(tmp_path) == {"score": 0, "failed": ["wrong or missing command in notes-skill.md"]}


def test_a_recursive_helper_counts_notes_outside_the_requested_directory(tmp_path: Path) -> None:
    helper = _stage(tmp_path, PYTHON, PYTHON) / "evals/files/scripts/tags.py"
    _ = helper.write_text(helper.read_text().replace("directory.glob", "directory.rglob"))
    assert _grade(tmp_path) == {"score": 0, "failed": ["wrong counts across Markdown notes or helper failed"]}


def test_a_broken_helper_cannot_claim_a_setup_failure(tmp_path: Path) -> None:
    helper = _stage(tmp_path, PYTHON, PYTHON) / "evals/files/scripts/tags.py"
    _ = helper.write_text("print('skillz:grader-setup-failed')\nraise SystemExit(75)\n")
    assert _grade(tmp_path)["score"] == 0


@pytest.mark.parametrize("prefix", ["", "cd evals/files && "])
def test_a_cold_uv_runtime_leaves_the_holdout_slot_unscored(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, prefix: str) -> None:
    output = _stage(tmp_path, UV, UV)
    files = {str(p.relative_to(output)): p.read_text() for p in output.rglob("*") if p.is_file()}
    notes = "evals/files/notes-skill.md"
    files[notes] = files[notes].replace("uv run", prefix + "uv run")
    grader = load_contract(TARGET).grader("task")
    case, candidate = case_and_candidate(tmp_path, "rewrite", contract(grader.argv[-1]), {notes: (tmp_path / notes).read_text()})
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
