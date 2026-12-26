"""Exercise the installed archive, with synthetic credentials and the local Codex protocol fixture."""
from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest
from skillz_experiments._cases import mapping
from support import BUNDLE, CLI, CRITERIA, Scenario, call_cli, cli_error, make_scenario, make_vendor_bin, read_events, read_record


def _suite(home: Path, cli: Path) -> tuple[Scenario, Path, dict[str, object]]:
    scenario = make_scenario(home)
    vendor = make_vendor_bin(scenario, home, "codex", "seed")
    evals = scenario.target / "evals"
    contract = evals / "autoimprove.json"
    config = cast(dict[str, object], json.loads(contract.read_text()))
    config["kinds"] = {"task": {"grader": "judge", "rubric": "Compare the output to the reference."}}
    _ = contract.write_text(json.dumps(config))
    (evals / "files").mkdir()
    _ = (evals / "files/fixture.md").write_text("sample")
    tasks = [{"name": row["id"], "family": row["family"], "prompt": "Copy evals/files/fixture.md",
              "expected_output": "sample", "assertions": ["copies input"], "files": ["evals/files/fixture.md"]}
             for row in scenario.draft]
    routing: dict[str, object] = {"name": "route", "kind": "trigger", "prompt": "When to use?", "expected_output": "yes", "files": []}
    _ = (evals / "evals.json").write_text(json.dumps({"skill_name": scenario.target.name, "evals": [*tasks, routing]}))
    status, inventory, error = call_cli(["test", "--target", str(scenario.target)], home, cli=cli)
    assert status == 0, error
    assert inventory["behavior"] == "not-tested" and not inventory["ready"]
    assert mapping(inventory["finding_groups"])["case-proof-missing"] == {
        "count": 24, "cases": [task["name"] for task in tasks], "details": list(range(24))}
    grading: dict[str, object] = {
        "version": 1, "prerequisites": {"runtime": ["/usr/bin/test", "-d", "home"]},
        "cases": {name: {"input_hash": key, "criteria": CRITERIA} for name, key in mapping(inventory["inputs"]).items()}}
    return scenario, vendor, grading


def _approval(plan: dict[str, object]) -> list[str]:
    return ["--live", "--approve-cases", str(plan["approval_hash"]), "--approve-budget", str(mapping(plan["estimate"])["calls"])]


@pytest.mark.parametrize("cli", [CLI, BUNDLE], ids=["source", "bundle"])
def test_measure_then_focus_without_search_or_holdout_access(tmp_path: Path, cli: Path) -> None:
    scenario, vendor, grading = _suite(tmp_path, cli)
    profile = scenario.target / "evals/grading.json"
    _ = profile.write_text(json.dumps(grading))
    args = ["test", "--target", str(scenario.target), "--measure", "--harness", "codex",
            "--model", "local-task", "--judge-model", "local-judge"]

    def call(out: Path, *extra: str) -> tuple[int, dict[str, object], str]:
        return call_cli([*args, "--out", str(out), *extra], tmp_path, cli=cli, bin_dirs=[vendor])

    out = scenario.out
    code, plan, error = call(out)
    assert code == 1 and cli_error(error)["code"] == "cases-unapproved", error
    assert plan["scored"] == [row["id"] for row in scenario.draft]
    assert plan["excluded"] == {"route": "trigger"} and plan["behavior"] == "not-tested"
    assert plan["task_calls"] == plan["judge_calls"] == 24
    assert mapping(plan["estimate"])["calls"] == 54
    assert mapping(mapping(plan["harness"])["judge"])["model"] == "local-judge"
    approved = _approval(plan)
    for flags in (approved[1:], approved[:-2], [*approved[:-1], "1"]):
        assert call(out, *flags)[0] == 1
    fixture = scenario.target / "evals/files/fixture.md"
    _ = fixture.write_text("changed")
    code, _, error = call(out, *approved)
    assert code == 1 and cli_error(error)["code"] == "grading-stale", error
    _ = fixture.write_text("sample")
    grading["prerequisites"] = {"runtime": ["/usr/bin/false"]}
    _ = profile.write_text(json.dumps(grading))
    assert call(out, *approved)[0] == 1
    assert not (out / "run.json").exists()
    failed = tmp_path / "blocked"
    _, blocked, _ = call(failed)
    code, _, error = call(failed, *_approval(blocked))
    assert code == 1 and cli_error(error)["code"] == "task-prerequisite-unavailable", error
    assert read_record(failed)["calls"] == 0 and not read_events(out)
    grading["prerequisites"] = {"runtime": ["/usr/bin/test", "-d", "home"]}
    _ = profile.write_text(json.dumps(grading))
    code, report, error = call(out, *approved)
    assert code == 0, error
    assert report["behavior"] == "measured" and report["search"] == "not-run"
    assert report["calls_by_role"] == {"task": 24, "judge": 24}
    assert report["scope"] == "existing-tasks" and report["prerequisites"] == {"runtime": "passed"}
    development = cast(dict[str, object], json.loads((out / "development.json").read_text()))["cases"]
    private = cast(dict[str, object], json.loads((out / "report.json").read_text()))
    cases = mapping(private["cases"])
    assert report["cases"] == development
    assert len(cases) == 12
    held = {name for name, row in cases.items() if mapping(row)["split"] == "holdout"}
    assert held and set(mapping(development)) == set(cases) - held
    name = next(iter(mapping(development)))
    assert mapping(mapping(development)[name])["scores"] == [1, 1]
    trials = cast(list[dict[str, object]], mapping(mapping(development)[name])["attempts"])
    assert [trial["diagnosis"] for trial in trials] == ["passed", "passed"]
    code, _, error = call_cli(["run", "--target", str(scenario.target), "--out", str(out),
                               "--model", "local-task", "--search"], tmp_path, cli=cli)
    assert code == 1 and cli_error(error)["code"] == "test-run-closed"
    _ = (scenario.target / "SKILL.md").write_text(scenario.original + "Keep whitespace.\n")
    original = (out / "development.json").read_bytes()
    _ = (out / "report.json").write_text("mixed results must never be read")
    focus = tmp_path / "focused"
    selection = ["--baseline", str(out), "--case"]
    assert call(focus, *selection, next(iter(held)))[0] == 1
    code, preview, error = call(focus, *selection, name)
    assert code == 1 and cli_error(error)["code"] == "cases-unapproved", error
    assert preview["scored"] == [name] and not preview["excluded"]
    assert preview["historical_scores"] == {name: [1, 1]} and preview["behavior"] == "not-tested"
    code, result, error = call(focus, *selection, name, *_approval(preview))
    assert code == 0, error
    assert result["scope"] == "focused-development" and result["calls"] == 4
    assert result["holdout_gate"] == "not-run" and list(mapping(result["cases"])) == [name]
    frozen = cast(list[dict[str, object]], json.loads((focus / "cases.json").read_text())["cases"])
    assert [item["id"] for item in frozen] == [name]
    assert (out / "development.json").read_bytes() == original
