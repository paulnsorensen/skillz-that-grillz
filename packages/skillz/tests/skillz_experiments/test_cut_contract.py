"""Compare mixed editable skills and classify failures only at harness cleanup."""
from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import cast

import pytest
from _need_skill import write_json
from skillz_experiments._cases import CodedError
from skillz_experiments._records import read
from skillz_experiments.harness._command import Command
from skillz_experiments.run import run
from test_cut_comparison import approve_cut_cases, expect_stop, setup_cut


def test_only_the_skill_must_be_editable(tmp_path: Path) -> None:
    target, cut, config = setup_cut(tmp_path, grader={"grader": "judge", "rubric": "Check the result."})
    helper = target / "scripts/helper.py"
    helper.parent.mkdir()
    _ = helper.write_text("print(1)\n")
    path = target / "evals/autoimprove.json"
    contract = read(path)
    call = partial(run, target, tmp_path / "out", "offline", adapter="command", configuration=config, compare_cut=cut)
    write_json(path, contract | {"editable": ["SKILL.md", "scripts/helper.py"]})
    approve_cut_cases(target)
    _ = expect_stop(call, "cases-unapproved")

    _ = (target / "other.md").write_text("Other instructions.\n")
    write_json(path, contract | {"editable": ["other.md", "scripts/helper.py"]})
    approve_cut_cases(target)
    _ = expect_stop(call, "comparison-cut")
    assert helper.read_text() == "print(1)\n"
    assert not (tmp_path / "vendor.jsonl").exists()


@pytest.mark.parametrize("code", ["credential-refreshed", "credential-changed", "unexpected"])
def test_cleanup_after_all_trials(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: str) -> None:
    target, cut, config = setup_cut(tmp_path)
    out = tmp_path / "out"
    call = partial(run, target, out, "offline", adapter="command", configuration=config, compare_cut=cut)
    preview = expect_stop(call, "cases-unapproved")
    approved = partial(call, approve_cases=str(preview["case_hash"]), approve_budget=24, live=True)

    def close(_transport: Command) -> None:
        raise CodedError(code, "on close")

    monkeypatch.setattr(Command, "close", close)
    if code != "credential-refreshed":
        _ = expect_stop(approved, code)
        failed = read(out / "comparison.json")
        assert failed["phase"] == "failed" and failed["error"] == code
        return

    report = approved()
    saved = read(out / "comparison.json")
    assert report["phase"] == "complete" and report["calls"] == 24
    assert report["close_warning"] == {"code": code, "message": "on close"}
    assert len(cast(list[object], report["pairs"])) == 6
    assert saved["pairs"] == report["pairs"] and saved["close_warning"] == report["close_warning"]
    assert saved["spend"] == report["spend"] and "preflight" in saved
    assert len(cast(list[object], saved["trials"])) == 12
