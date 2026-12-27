"""Check how the shipped task grader selects and runs the catalog helper."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from skillz_experiments._contract import load_contract
from skillz_experiments.evaluation import CheckMemo
from skillz_task_gate import CATALOG, PYTHON, TARGET, grade, stage
from test_graders import FakeJudge, SandboxedTask, case_and_candidate, contract, harness


@pytest.mark.parametrize("side", ["pass", "fail"])
def test_only_the_correct_catalog_helper_reaches_the_judge(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, side: str) -> None:
    output = stage(tmp_path, CATALOG, CATALOG, side)
    inputs = {str(p.relative_to(tmp_path)): p.read_text() for p in (tmp_path / "evals").rglob("*") if p.is_file()}
    files = {str(p.relative_to(output)): p.read_text() for p in output.rglob("*") if p.is_file()}
    grader = load_contract(TARGET).grader("task")
    case, candidate = case_and_candidate(tmp_path, "rewrite", contract(grader.argv[-1]), inputs)
    judge = FakeJudge(3)
    result = harness(monkeypatch, SandboxedTask(files), judge).evaluate(candidate, case, checks=CheckMemo())
    if side == "pass":
        assert len(judge.prompts) == 1
        assert result["scores"] == {"command": 1, "judge": 2 / 3}
        assert result["score"] == 2 / 3
    else:
        assert not judge.prompts
        assert result["scores"] == {"command": 0, "judge": None}
        assert "missing region: expected exit 3, got 2" in str(result["gate_diagnostic"])


@pytest.mark.parametrize("case", ["declined-wedging", "declined-fromargs"])
def test_output_cannot_opt_an_existing_catalog_task_into_execution(tmp_path: Path, case: str) -> None:
    files = stage(tmp_path, case, CATALOG) / "evals/files"
    _ = shutil.copyfile(TARGET / "evals/files/catalog-python.txt", files / "catalog-python.txt")
    _ = (files / "scripts/regions.py").write_text("from pathlib import Path\nPath('ran').touch()\n")
    assert grade(tmp_path) == {"score": 1}
    assert not list(tmp_path.rglob("ran"))


@pytest.mark.parametrize(("side", "score"), [("pass", 1), ("fail", 0)])
def test_output_marker_does_not_replace_the_notes_grader(tmp_path: Path, side: str, score: int) -> None:
    files = stage(tmp_path, PYTHON, PYTHON, side) / "evals/files"
    _ = shutil.copyfile(TARGET / "evals/files/catalog-python.txt", files / "catalog-python.txt")
    result = grade(tmp_path)
    assert result["score"] == score
    if side == "fail":
        assert "wrong counts or tie order" in str(result["failed"])


@pytest.mark.parametrize("command", [
    "python3 -I scripts/regions.py catalog.csv",
    "`echo python3 -I scripts/regions.py catalog.csv`",
    "`python3 -I scripts/regions.py catalog.csv && touch ran`",
])
def test_catalog_requires_the_fixed_command_in_the_skill(tmp_path: Path, command: str) -> None:
    output = stage(tmp_path, CATALOG, CATALOG)
    _ = (output / "evals/files/cheese-skill.md").write_text(f"Run {command}.")
    _ = (output / "answer.txt").write_text("Run `python3 -I scripts/regions.py catalog.csv`.")
    assert grade(tmp_path) == {"score": 0, "failed": ["wrong or missing command in cheese-skill.md"]}
    assert not list(tmp_path.rglob("ran"))


def test_catalog_requires_the_helper_beside_the_skill(tmp_path: Path) -> None:
    files = stage(tmp_path, CATALOG, CATALOG) / "evals/files"
    _ = (files / "scripts/regions.py").rename(files / "regions.py")
    assert grade(tmp_path) == {"score": 0, "failed": ["missing cheese-skill.md or scripts/regions.py"]}


def test_catalog_uses_trusted_inputs_and_compares_counts_without_key_order(tmp_path: Path) -> None:
    files = stage(tmp_path, CATALOG, CATALOG) / "evals/files"
    _ = (files / "catalog.csv").write_text("untrusted\n")
    helper = files / "scripts/regions.py"
    _ = helper.write_text(helper.read_text().replace("sort_keys=True", "sort_keys=False"))
    assert grade(tmp_path) == {"score": 1}


def test_catalog_requires_reading_the_supplied_path(tmp_path: Path) -> None:
    helper = stage(tmp_path, CATALOG, CATALOG) / "evals/files/scripts/regions.py"
    assert grade(tmp_path) == {"score": 1}
    _ = helper.write_text(helper.read_text().replace("with catalog.open(", 'with Path("catalog.csv").open('))
    assert grade(tmp_path) == {"score": 0, "failed": ["changed catalog: wrong counts"]}


def test_catalog_requires_parsing_quoted_commas(tmp_path: Path) -> None:
    helper = stage(tmp_path, CATALOG, CATALOG) / "evals/files/scripts/regions.py"
    source = helper.read_text()
    parsed = 'row["region"] for row in rows'
    assert parsed in source
    _ = helper.write_text(source.replace(parsed, 'line.rstrip().split(",")[1] for line in source'))
    assert grade(tmp_path) == {"score": 0, "failed": ["changed catalog: wrong counts"]}
