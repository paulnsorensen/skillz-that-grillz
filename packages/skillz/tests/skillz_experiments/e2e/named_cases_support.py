"""Prepare an ordinary named-case CLI run with a local command adapter."""
from __future__ import annotations

import json
from pathlib import Path

from case_rerun_support import CaseCli
from skillz_experiments._cases import mapping
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import read, write
from support import FIXTURES, Scenario, call_cli, cli_error, command_adapter, make_scenario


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
                      *command_adapter(scenario, settings_dir=base)]


def stopped(base: Path, args: list[str], expected: str, cli: CaseCli = call_cli) -> dict[str, object]:
    status, data, error = cli(args, base)
    assert status == 1, (data, error)
    assert cli_error(error)["code"] == expected, error
    return data


def plan_review(scenario: Scenario, run_args: list[str], cli: CaseCli) -> str:
    shared = run_args[run_args.index("--model"):]
    args = ["plan", "--multi-pass", "--target", str(scenario.target), "--draft", str(scenario.out / DRAFT_NAME), *shared]
    status, result, error = cli(args, scenario.out.parent)
    assert status == 0, (error, result)
    return str(mapping(result["preview"])["review_hash"])


def set_probes(scenario: Scenario, task: str, grader: str) -> None:
    path = scenario.target / "evals/autoimprove.json"
    contract = read(path)
    kind = mapping(mapping(contract["kinds"])["task"])
    kind.update(grader="hybrid", argv=["/usr/bin/python3", "-I", str(FIXTURES / "grade.py")])
    for name, source in (("task_probe", task), ("grader_probe", grader)):
        kind[name] = ["/usr/bin/python3", "-I", "-c", source]
    write(path, contract)
