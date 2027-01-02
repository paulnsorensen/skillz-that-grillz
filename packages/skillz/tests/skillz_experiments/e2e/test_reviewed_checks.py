"""Reject changed reviews, unavailable tools and unintended exposures before spending."""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from case_rerun_support import CaseCli, local_cli as local_cli
from named_cases_support import plan_review, set_probes, setup, stopped
from skillz_experiments._cases import mapping
from skillz_experiments._intake import DRAFT_NAME, load_draft, split_cases
from skillz_experiments._records import read, write
from support import BUNDLE, Scenario, call_cli, cli_error, make_vendor_bin, read_events, read_record


def test_reuse_checks_the_whole_split_before_selecting_a_case(tmp_path: Path, local_cli: CaseCli) -> None:
    scenario, args = setup(tmp_path)
    review = plan_review(scenario, args, local_cli)
    full = [*args, "--reviewed-plan", review]
    preview = stopped(tmp_path, full, "cases-unapproved", local_cli)
    named = [*full, "--case", "t4"]
    focus = stopped(tmp_path, named, "cases-unapproved", local_cli)
    assert focus["case_hash"] != preview["case_hash"]
    assert focus["case_review"] == review and "reviewed_plan" not in focus
    assert mapping(focus["estimate"])["holdout_cases"] == 0
    draft = scenario.out / DRAFT_NAME
    held = next(c.identifier for c in split_cases(load_draft(draft), 20261006) if c.split == "holdout")
    _ = stopped(tmp_path, [*full, "--case", held, "--live"], "case-holdout", local_cli)
    _ = stopped(tmp_path, [*named, "--search", "--live"], "partial-run", local_cli)
    _ = stopped(tmp_path, [*named, "--seed", "1"], "review-changed", local_cli)
    _ = stopped(tmp_path, [*named, "--command", "other"], "review-changed", local_cli)
    # Drift outside the requested case must also invalidate the review.
    scenario.draft[10]["request"] = "Produce a different result."
    write(draft, scenario.draft)
    _ = stopped(tmp_path, [*named, "--live"], "review-changed", local_cli)
    assert read_events(scenario.out) == [] and not (scenario.out / "run.json").exists()


@pytest.mark.parametrize("role", ["task", "grader"])
def test_probe_failure_is_not_a_score(tmp_path: Path, role: str, local_cli: CaseCli) -> None:
    scenario, args = setup(tmp_path)
    fail = "import sys; sys.exit('private diagnostic')"
    set_probes(scenario, fail if role == "task" else "pass", fail if role == "grader" else "pass")
    reviewed = [*args, "--reviewed-plan", plan_review(scenario, args, local_cli)]
    preview = stopped(tmp_path, reviewed, "cases-unapproved", local_cli)
    calls = str(mapping(preview["estimate"])["calls"])
    status, _, error = call_cli([*reviewed, "--live", "--approve-cases", str(preview["case_hash"]),
                                 "--approve-budget", calls], tmp_path, cli=BUNDLE)
    assert status == 1 and cli_error(error)["code"] == "prerequisite-unavailable", error
    assert mapping(cli_error(error)["data"]) == {"category": "environment-unavailable", "kind": "task",
                                                 "check": role, "cause": "exit 1"}
    assert "private diagnostic" not in error
    record = read_record(scenario.out)
    assert record["calls"] == 0 and record["outcomes"] == []
    assert not (scenario.out / "report.json").exists()
    assert {event["role"] for event in read_events(scenario.out)} == {"sandbox", "discover"}


def _claude(scenario: Scenario) -> list[str]:
    return ["run", "--target", str(scenario.target), "--out", str(scenario.out), "--model", "offline-test",
            "--harness", "claude", "--edit", "prose"]


@pytest.mark.parametrize("field", ["task_probe", "grader_probe", "capture"])
def test_external_script_must_still_match_the_review_on_resume(
        tmp_path: Path, field: str, local_cli: CaseCli, monkeypatch: pytest.MonkeyPatch) -> None:
    scenario, _ = setup(tmp_path)
    tools = make_vendor_bin(scenario, tmp_path, "claude", "normal")
    monkeypatch.setenv("PATH", str(tools), prepend=os.pathsep)
    args = _claude(scenario)
    script = tmp_path / "check.py"
    _ = script.write_text("raise SystemExit(0)\n")
    path = scenario.target / "evals/autoimprove.json"
    contract = read(path)
    mapping(mapping(contract["kinds"])["task"])[field] = ["/usr/bin/python3", "-I", str(script)]
    write(path, contract)
    named = [*args, "--case", "t4"]
    if field != "capture":
        _ = stopped(tmp_path, [*named, "--live"], "review-changed", local_cli)
    reviewed = [*named, "--reviewed-plan", plan_review(scenario, args, local_cli)]
    preview = stopped(tmp_path, reviewed, "cases-unapproved", local_cli)
    cap = str(mapping(preview["estimate"])["calls"])
    grant = [*reviewed, "--approve-cases", str(preview["case_hash"]), "--approve-budget", cap]
    _ = script.write_text("raise SystemExit(1)\n")
    _ = stopped(tmp_path, [*grant, "--live"], "review-changed", local_cli)
    _ = script.write_text("raise SystemExit(0)\n")
    _ = stopped(tmp_path, grant, "live-required", local_cli)
    _ = script.write_text("raise SystemExit(2)\n")
    _ = stopped(tmp_path, [*args, "--live"], "review-changed", local_cli)
    assert read_record(scenario.out)["calls"] == 0 and not read_events(scenario.out)


def test_missing_grader_launcher_precedes_paid_preflight(tmp_path: Path) -> None:
    scenario, _ = setup(tmp_path)
    path = scenario.target / "evals/autoimprove.json"
    contract = read(path)
    mapping(mapping(contract["kinds"])["task"]).update(grader="hybrid", argv=["no-such-grader-installed"])
    write(path, contract)
    tools = make_vendor_bin(scenario, tmp_path, "claude", "normal")
    args = [*_claude(scenario), "--case", "t4"]
    status, preview, error = call_cli(args, tmp_path, cli=BUNDLE, bin_dirs=(tools,))
    assert status == 1 and cli_error(error)["code"] == "cases-unapproved", error
    grant = ["--approve-cases", str(preview["case_hash"]), "--approve-budget", str(mapping(preview["estimate"])["calls"])]
    status, _, error = call_cli([*args, *grant, "--live"], tmp_path, cli=BUNDLE, bin_dirs=(tools,))
    assert status == 1 and cli_error(error)["code"] == "prerequisite-unavailable", error
    assert mapping(cli_error(error)["data"])["check"] == "argv"
    assert read_record(scenario.out)["calls"] == 0
    assert not any(event["role"] in {"preflight", "task", "judge"} for event in read_events(scenario.out))
