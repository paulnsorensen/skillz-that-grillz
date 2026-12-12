"""Run the shipped task grader on the actual seed fixtures and trusted example outputs."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._contract import load_contract
from skillz_experiments._seed import seed_cases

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


def test_no_uv_cannot_be_treated_as_a_verdict_against_a_valid_uv_delivery(tmp_path: Path) -> None:
    _ = _stage(tmp_path, UV, UV)
    grader = load_contract(TARGET).grader("task")
    done = subprocess.run([sys.executable, *grader.argv[1:]], cwd=tmp_path,
                          env={**os.environ, "PATH": str(tmp_path)}, capture_output=True, text=True, timeout=20, check=True)
    assert not done.stdout and "grader needs uv" in done.stderr
