"""Prepare an ordinary named-case CLI run with a local command adapter.

Each CLI call is one process, so one file per stage of the run keeps each file under the test-time ceiling.
"""
from __future__ import annotations

import json
from pathlib import Path

from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import read, write
from support import Scenario, call_cli, cli_error, command_adapter, make_scenario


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


def approve_selection(base: Path, args: list[str]) -> list[str]:
    """Preview the named selection. Return the arguments that approve its cases; the caller adds the budget."""
    picked = [*args, *NAMED, "--repeats", "4"]
    preview = stopped(base, picked, "cases-unapproved")
    return [*picked, "--approve-cases", str(preview["case_hash"]), "--approve-budget"]
