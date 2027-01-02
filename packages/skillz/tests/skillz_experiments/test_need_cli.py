"""The `need` command of the CLI."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

from _need_journey_skill import journey, write_journey_skill
from _need_skill import write_json, write_skill
from test_press_contract import git_repo
from skillz_experiments._cli import main
from skillz_experiments.harness import Configuration


@pytest.mark.ac("gh-933:AC-1")
def test_the_command_prints_the_approval_question_and_makes_no_model_call(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def opened(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a harness opened before the approval")

    monkeypatch.setattr(Configuration, "create", opened)
    target = write_skill(tmp_path)

    code = main(["need", "--target", str(target), "--out", str(tmp_path / "run"), "--model", "claude-test-model",
                 "--harness", "claude"])

    data = cast(dict[str, object], json.loads(capsys.readouterr().out))
    assert code == 1 and data["stop"] == "cases-unapproved"
    assert data["question"] and data["suite_hash"]
    assert set(cast(dict[str, object], data["estimate"])) == {"skill", "control", "control_retries", "preflight", "calls",
                                                              "seconds"}


def test_need_stops_before_approval_if_git_would_drop_the_shared_runtime(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    target = write_skill(tmp_path)
    git_repo(target, "scripts/*.pyz\n")
    (target / "scripts").mkdir()
    guide = target / "SKILL.md"
    _ = guide.write_text(guide.read_text() + "Run `python3 -I scripts/fromargs.pyz run scripts/report.py`.\n")
    _ = (target / "scripts/report.py").write_text("import fromargs\nprint('ready')\n")
    runtime = "scripts/fromargs.pyz"
    _ = shutil.copyfile(Path(__file__).resolve().parents[4] / "skills/skillz" / runtime, target / runtime)
    assert subprocess.check_output([sys.executable, "-I", "-S", runtime, "run", "scripts/report.py"],
                                   cwd=target, text=True, timeout=15) == "ready\n"

    out = tmp_path / "run"
    assert main(["need", "--target", str(target), "--out", str(out), "--model", "offline", "--harness", "claude"]) == 1
    result = capsys.readouterr()
    error = cast(dict[str, object], json.loads(result.err))
    assert error["code"] == "runtime-ignored"
    message = error["error"]
    assert isinstance(message, str) and runtime in message and "track" in message
    assert not result.out and not (out / "need.json").exists()


@pytest.mark.ac("gh-933:AC-6")
@pytest.mark.ac("gh-933:AC-31")
@pytest.mark.parametrize("location, rule", [
    ("surface", None),
    ("grader", {"skill": {"needs": ["cure"]}}),
    ("case", {"skill": {"needs": ["skillz", "cure"]}}),
    ("grader", {"before": {"first": ["skill:skillz", "skill:cure"], "then": ["edit:app.py"]}}),
    ("case", {"before": {"first": ["skill:cure"], "then": ["edit:app.py"]}}),
    ("grader", {"file": {"path": ["app.py"], "has": "assigned = 1"}}),
], ids=["companion", "grader-needs", "case-needs-both", "grader-before-both", "case-before", "file"])
def test_need_accepts_only_comparable_cases(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                           location: str, rule: dict[str, object] | None) -> None:
    check = {"name": "source-owner"} | (rule or {})
    cases = [journey(checks=[check])] if location == "case" else [journey()]
    target = write_journey_skill(tmp_path, cases, [check] if location == "grader" else [])
    if location == "surface":
        peer = tmp_path / "cure"
        peer.mkdir()
        _ = (peer / "SKILL.md").write_text("---\nname: cure\ndescription: Apply fixes\n---\nFix it.\n")
        contract = cast(dict[str, object], json.loads((target / "evals/autoimprove.json").read_text()))
        write_json(target / "evals/autoimprove.json", contract | {"surface": {"companions": ["../cure"]}})

    out = tmp_path / "run"
    code = main(["need", "--target", str(target), "--out", str(out), "--model", "offline",
                 "--harness", "claude", "--kind", "journey"])
    streams = capsys.readouterr()
    data = cast(dict[str, object], json.loads(streams.err))
    assert code == 1 and not (out / "need.json").exists()
    if rule is not None and "file" in rule:
        assert data["code"] == "cases-unapproved"
        assert json.loads(streams.out)["stop"] == "cases-unapproved"
    else:
        assert data["code"] == "need-requires-skill"
        assert not streams.out
        error = cast(str, data["error"])
        if location == "surface":
            assert all(text in error for text in ("../cure", "measure", "improve", "single skill"))
        else:
            assert all(text in error for text in ("journey/source-owner", "cure", "outcome"))


@pytest.mark.parametrize("flag, keep", [([], True), (["--no-keep"], False)])
def test_the_command_passes_each_flag_to_need(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                              capsys: pytest.CaptureFixture[str], flag: list[str], keep: bool) -> None:
    seen: dict[str, object] = {}

    def fake(target: Path, out: Path, model: str, **arguments: object) -> dict[str, object]:
        seen.update(arguments, target=target, out=out, model=model)
        return {"phase": "complete"}

    monkeypatch.setattr("skillz_experiments.run.run.need", fake)

    code = main(["need", "--target", str(tmp_path), "--out", str(tmp_path / "run"), "--model", "m", "--harness", "codex",
                 "--judge-model", "j", "--effort", "high", "--live", "--approve-cases", "h", "--approve-budget", "9",
                 "--kind", "task", "--kind", "journey", "--routing", *flag])

    assert code == 0 and json.loads(capsys.readouterr().out) == {"phase": "complete"}
    assert seen == {"target": tmp_path, "out": tmp_path / "run", "model": "m", "adapter": "codex", "judge_model": "j",
                    "effort": "high", "live": True, "approve_cases": "h", "approve_budget": 9,
                    "kinds": ["task", "journey"], "routing": True, "keep": keep}
