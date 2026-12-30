"""The `need` command of the CLI."""
from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest

from _need_skill import write_skill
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
