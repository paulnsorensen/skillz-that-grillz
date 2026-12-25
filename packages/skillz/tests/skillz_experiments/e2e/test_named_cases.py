"""Run named seed checks through the CLI with a local command adapter."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cases import CodedError
from skillz_experiments._cli import main
from skillz_experiments._intake import DRAFT_NAME, load_draft, split_cases
from skillz_experiments._records import read, write
from skillz_experiments.run._holdout import run_gate
from skillz_experiments.run._state import RunState
from support import (ROOT, Scenario, call_cli, cli_error, command_adapter, make_scenario, make_vendor_bin,
                     read_events, read_record)
from test_journeys import journey_scenario

NAMED = ("--case", "t10", "--case", "t4", "--case", "t10")
SELECTED = ["t10", "t4"]


def setup(base: Path) -> tuple[Scenario, list[str]]:
    scenario = make_scenario(base)
    contract_path = scenario.target / "evals/autoimprove.json"
    contract = read(contract_path)
    contract["kinds"] = {"task": {"grader": "judge", "rubric": "Compare the output to the reference text."}}
    write(contract_path, contract)
    scenario.draft[4]["files"] = {"fixture.md": "CASE-4\n"}
    _ = (scenario.out / DRAFT_NAME).write_text(json.dumps(scenario.draft))
    return scenario, ["run", "--target", str(scenario.target), "--out", str(scenario.out),
                      "--model", "offline-test", "--harness", "command", "--edit", "prose",
                      *command_adapter(scenario)]


def stopped(base: Path, args: list[str], expected: str) -> dict[str, object]:
    status, data, error = call_cli(args, base)
    assert status == 1, (data, error)
    assert cli_error(error)["code"] == expected, error
    return data


@pytest.mark.ac("gh-871:AC-1")
@pytest.mark.ac("gh-871:AC-4")
@pytest.mark.ac("gh-871:AC-5")
def test_named_cases_size_and_score_only_the_selected_seed(tmp_path: Path) -> None:
    scenario, args = setup(tmp_path)
    full = stopped(tmp_path, args, "cases-unapproved")
    picked = [*args, *NAMED, "--repeats", "4"]
    preview = stopped(tmp_path, picked, "cases-unapproved")
    assert preview["partial"] is True and preview["selected_cases"] == SELECTED
    assert preview["case_hash"] != full["case_hash"]
    estimate = cast(dict[str, int], preview["estimate"])
    assert (estimate["calls"], estimate["repeats"], estimate["holdout_cases"]) == (16, 4, 0)
    approved = [*picked, "--approve-cases", str(preview["case_hash"]), "--approve-budget"]
    _ = stopped(tmp_path, [*approved, "15", "--live"], "budget-unapproved")
    _ = stopped(tmp_path, [*approved, "16"], "live-required")
    assert read_events(scenario.out) == []

    # Resume with only the frozen selection. Refuse a different selection before calling the adapter.
    _ = stopped(tmp_path, [*args, "--case", "t4", "--live"], "run-config-differs")
    _ = stopped(tmp_path, [*args, "--repeats", "3", "--live"], "run-config-differs")
    _ = stopped(tmp_path, [*args, "--approve-budget", "15", "--live"], "budget-unapproved")
    status, report, error = call_cli([*args, "--live"], tmp_path)
    assert status == 0, error
    assert report["partial"] is True and report["selected_cases"] == SELECTED
    rows = cast(dict[str, dict[str, object]], report["cases"])
    assert {name: row["scores"] for name, row in rows.items()} == {"t4": [1.0] * 4, "t10": [0.0] * 4}
    events = read_events(scenario.out)
    assert Counter(event["visible_input"] for event in events if event["role"] == "task") == {
        "CASE-4\n": 4, "case-10\n": 4,
    }
    assert Counter(event["role"] for event in events if event["role"] in {"task", "judge", "reflection"}) == {
        "task": 8, "judge": 8,
    }
    record = read_record(scenario.out)
    assert record["partial"] is True and record["selected_cases"] == SELECTED
    assert record["calls"] == 16 and record["exposed"] == SELECTED
    assert not (scenario.out / "development.json").exists()
    assert not {"passes", "gate", "winner"} & record.keys()

    status, resumed, error = call_cli(args, tmp_path)
    assert (status, resumed, error) == (0, report, "")
    _ = stopped(tmp_path, [*args, "--search", "--live"], "partial-run")
    _ = stopped(tmp_path, [*args, "--reviewed-plan", "review-hash", "--live"], "partial-run")
    _ = stopped(tmp_path, ["export", str(scenario.out), "--out", str(scenario.export)], "partial-run")
    assert not scenario.export.exists()
    assert read_events(scenario.out) == events
    assert read_record(scenario.out) == record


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

@pytest.mark.ac("gh-871:AC-1")
@pytest.mark.ac("gh-871:AC-5")
def test_named_journey_sizes_builtin_claude_roles_and_resumes(tmp_path: Path) -> None:
    scenario = journey_scenario(tmp_path)
    draft = scenario.out / DRAFT_NAME
    _ = draft.write_text(json.dumps(scenario.draft))
    cases = split_cases(load_draft(draft, {"journey"}, False), 20261006, None, ("journey",))
    selected = next(case.identifier for case in cases if case.split == "train")
    bin_dir = make_vendor_bin(scenario, tmp_path, "claude", "journey")
    args = ["run", "--target", str(scenario.target), "--out", str(scenario.out),
            "--model", "offline-test", "--harness", "claude", "--edit", "prose"]
    picked = [*args, "--case", selected]
    status, preview, error = call_cli(picked, tmp_path, bin_dirs=(bin_dir,))
    assert status == 1 and cli_error(error)["code"] == "cases-unapproved", (preview, error)
    estimate = cast(dict[str, int], preview["estimate"])
    # Six Claude preflight calls plus two attempts, each bounded at five journey calls.
    assert (estimate["calls"], estimate["repeats"], estimate["holdout_cases"]) == (16, 2, 0)
    approved = [*picked, "--approve-cases", str(preview["case_hash"]), "--approve-budget"]
    status, _, error = call_cli([*approved, "15"], tmp_path, bin_dirs=(bin_dir,))
    assert status == 1 and cli_error(error)["code"] == "budget-unapproved", error
    status, _, error = call_cli([*approved, "16"], tmp_path, bin_dirs=(bin_dir,))
    assert status == 1 and cli_error(error)["code"] == "live-required", error
    assert read_events(scenario.out) == []
    assert read_record(scenario.out)["estimate"] == estimate

    status, report, error = call_cli([*args, "--live"], tmp_path, bin_dirs=(bin_dir,))
    assert status == 0, error
    assert report["partial"] is True and report["selected_cases"] == [selected]
    rows = cast(dict[str, dict[str, object]], report["cases"])
    assert set(rows) == {selected}
    assert len(cast(list[object], rows[selected]["scores"])) == 2
    roles = Counter(event["role"] for event in read_events(scenario.out)
                    if event["role"] in {"task", "simulator", "judge", "reflection"})
    assert roles == {"task": 4, "simulator": 2, "judge": 2}
