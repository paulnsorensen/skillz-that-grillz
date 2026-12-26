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
CATALOG = "catalog-python"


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


@pytest.mark.parametrize("side", ["pass", "fail"])
def test_only_the_correct_catalog_helper_reaches_the_judge(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, side: str) -> None:
    output = _stage(tmp_path, CATALOG, CATALOG, side)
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
    files = _stage(tmp_path, case, CATALOG) / "evals/files"
    _ = shutil.copyfile(TARGET / "evals/files/catalog-python.txt", files / "catalog-python.txt")
    _ = (files / "scripts/regions.py").write_text("from pathlib import Path\nPath('ran').touch()\n")
    assert _grade(tmp_path) == {"score": 1}
    assert not list(tmp_path.rglob("ran"))


@pytest.mark.parametrize(("side", "score"), [("pass", 1), ("fail", 0)])
def test_output_marker_does_not_replace_the_notes_grader(tmp_path: Path, side: str, score: int) -> None:
    files = _stage(tmp_path, PYTHON, PYTHON, side) / "evals/files"
    _ = shutil.copyfile(TARGET / "evals/files/catalog-python.txt", files / "catalog-python.txt")
    result = _grade(tmp_path)
    assert result["score"] == score
    if side == "fail":
        assert "wrong counts or tie order" in str(result["failed"])


@pytest.mark.parametrize("command", [
    "python3 -I scripts/regions.py catalog.csv",
    "`echo python3 -I scripts/regions.py catalog.csv`",
    "`python3 -I scripts/regions.py catalog.csv && touch ran`",
])
def test_catalog_requires_the_fixed_command_in_the_skill(tmp_path: Path, command: str) -> None:
    output = _stage(tmp_path, CATALOG, CATALOG)
    _ = (output / "evals/files/cheese-skill.md").write_text(f"Run {command}.")
    _ = (output / "answer.txt").write_text("Run `python3 -I scripts/regions.py catalog.csv`.")
    assert _grade(tmp_path) == {"score": 0, "failed": ["wrong or missing command in cheese-skill.md"]}
    assert not list(tmp_path.rglob("ran"))


def test_catalog_requires_the_helper_beside_the_skill(tmp_path: Path) -> None:
    files = _stage(tmp_path, CATALOG, CATALOG) / "evals/files"
    _ = (files / "scripts/regions.py").rename(files / "regions.py")
    assert _grade(tmp_path) == {"score": 0, "failed": ["missing cheese-skill.md or scripts/regions.py"]}


def test_catalog_uses_trusted_inputs_and_compares_counts_without_key_order(tmp_path: Path) -> None:
    files = _stage(tmp_path, CATALOG, CATALOG) / "evals/files"
    _ = (files / "catalog.csv").write_text("untrusted\n")
    helper = files / "scripts/regions.py"
    _ = helper.write_text(helper.read_text().replace("sort_keys=True", "sort_keys=False"))
    assert _grade(tmp_path) == {"score": 1}


@pytest.mark.parametrize(("old", "new", "failed"), [
    ('row["region"]', 'row["region"].lower()', "original catalog"),
    ('row["region"]', 'row["region"].replace("West", "North")', "changed catalog"),
    ("), sort_keys=True", ') or {"none": 0}, sort_keys=True', "header-only catalog"),
    ('Counter(row["region"] for row in rows)', '{"North": 2, "South": True}', "original catalog"),
    ('print(json.dumps(Counter', 'print("noise", file=sys.stderr); print(json.dumps(Counter', "original catalog"),
    ('print(json.dumps(Counter', 'print("{}"); print(json.dumps(Counter', "original catalog"),
    ('print(json.dumps(Counter', 'print(" " * 4097); print(json.dumps(Counter', "original catalog"),
    ("raise SystemExit(2)", "raise SystemExit(3)", "no argument"),
    ("raise SystemExit(2)", "print(); raise SystemExit(2)", "no argument"),
    ("raise SystemExit(3)", "print(file=sys.stderr); raise SystemExit(3)", "missing region"),
    ('{"error": "missing region column"}', "{}", "missing region"),
    ('{"error": "expected a catalog path"}', '"usage"', "no argument"),
])
def test_catalog_rejects_broken_results(tmp_path: Path, old: str, new: str, failed: str) -> None:
    helper = _stage(tmp_path, CATALOG, CATALOG) / "evals/files/scripts/regions.py"
    source = helper.read_text()
    assert old in source
    _ = helper.write_text(source.replace(old, new))
    result = _grade(tmp_path)
    assert result["score"] == 0 and failed in str(result["failed"])
