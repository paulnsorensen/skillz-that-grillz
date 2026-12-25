"""CLI refuses named cases outside the selected seed checks."""
from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest

from named_cases_support import NAMED, setup, stopped
from skillz_experiments._cases import CodedError
from skillz_experiments._cli import main
from skillz_experiments._intake import DRAFT_NAME, load_draft, split_cases
from skillz_experiments.run._holdout import run_gate
from skillz_experiments.run._state import RunState
from support import ROOT, call_cli, cli_error, read_events, read_record


@pytest.mark.ac("gh-871:AC-2")
def test_named_holdout_is_refused_before_any_call(tmp_path: Path) -> None:
    scenario, args = setup(tmp_path)
    drafted = load_draft(scenario.out / DRAFT_NAME)
    holdout = next(case.identifier for case in split_cases(drafted, 20261006) if case.split == "holdout")
    _ = stopped(tmp_path, [*args, "--case", "t4", "--case", holdout, "--live"], "case-holdout")
    assert read_events(scenario.out) == []
    assert not (scenario.out / "run.json").exists()


@pytest.mark.ac("gh-871:AC-3")
def test_unknown_case_names_the_id_before_any_call(tmp_path: Path) -> None:
    scenario, args = setup(tmp_path)
    status, _, error = call_cli([*args, "--case", "never-in-draft", "--live"], tmp_path)
    assert status == 1
    stopped_with = cli_error(error)
    assert stopped_with["code"] == "case-unknown"
    assert "never-in-draft" in str(stopped_with["error"])
    assert read_events(scenario.out) == []


@pytest.mark.ac("gh-871:AC-4")
def test_named_cases_cannot_enter_gate_with_a_partial_record() -> None:
    # A gate refusal must not try to open cases, the budget, or a candidate.
    class Partial:
        record: dict[str, object] = {"partial": True}

    with pytest.raises(CodedError) as stopped_with:
        run_gate(cast(RunState, cast(object, Partial())), lambda candidate: candidate)
    assert stopped_with.value.code == "partial-run"


@pytest.mark.ac("gh-871:AC-4")
def test_named_selection_does_not_replace_full_record(tmp_path: Path) -> None:
    scenario, args = setup(tmp_path)
    preview = stopped(tmp_path, args, "cases-unapproved")
    estimate = cast(dict[str, int], preview["estimate"])
    approved = [*args, "--approve-cases", str(preview["case_hash"]), "--approve-budget", str(estimate["calls"])]
    _ = stopped(tmp_path, approved, "live-required")
    record = read_record(scenario.out)
    _ = stopped(tmp_path, [*args, *NAMED, "--live"], "run-config-differs")
    assert read_record(scenario.out) == record
    assert read_events(scenario.out) == []


@pytest.mark.ac("gh-871:AC-6")
def test_named_case_help_and_run_guide(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", "--help"]) == 0
    help_text = " ".join(capsys.readouterr().out.split())
    assert "--case" in help_text
    assert "No holdout, search, or promotion. Not a suite baseline." in help_text
    guide = (ROOT / "skills/skillz/references/autoimprove-run.md").read_text()
    named = guide.split("## Check named cases", 1)[1].split("## ", 1)[0]
    assert "--case first --case second" in named
    assert "promotion" in named and "It is not a suite baseline." in named


def test_pending_case_cannot_be_measured(tmp_path: Path) -> None:
    scenario, args = setup(tmp_path)
    scenario.draft.append({"id": "pending", "family": "f4", "kind": "trigger",
                           "request": "Check activation.", "source": "skill"})
    _ = (scenario.out / DRAFT_NAME).write_text(json.dumps(scenario.draft))
    _ = stopped(tmp_path, [*args, "--case", "pending", "--live"], "case-not-scored")
    assert read_events(scenario.out) == []
