"""Measure an edited skill with the same reviewed cases using the packaged runner."""
from __future__ import annotations

import json
import shutil
from dataclasses import replace
from pathlib import Path

from case_rerun_support import CaseCli, local_cli as local_cli
from named_cases_support import plan_review, set_probes, setup, stopped
from skillz_experiments._cases import mapping
from skillz_experiments._intake import DRAFT_NAME, load_draft, split_cases
from support import BUNDLE, call_cli, command_adapter, read_events, read_record, snapshot


def _bundle(args: list[str], home: Path) -> tuple[int, dict[str, object], str]:
    return call_cli(args, home, cli=BUNDLE)


def test_packaged_recheck_after_a_skill_only_fix(tmp_path: Path, local_cli: CaseCli) -> None:
    # Only refusals run in process. Use the bundle for the plan and both measurements.
    scenario, args = setup(tmp_path)
    set_probes(scenario, "from pathlib import Path; Path('sentinel').touch()",
               "from pathlib import Path; assert Path('output').is_dir() and not Path('sentinel').exists()")
    review = plan_review(scenario, args, _bundle)
    full = [*args, "--reviewed-plan", review]
    plan = stopped(tmp_path, full, "cases-unapproved", local_cli)
    assert read_events(scenario.out) == []
    cap = str(mapping(plan["estimate"])["calls"])
    status, initial, error = _bundle([*full, "--approve-cases", str(plan["case_hash"]),
                                      "--approve-budget", cap, "--live"], tmp_path)
    assert status == 0, error
    assert mapping(mapping(initial["cases"])["t10"])["scores"] == [0.0, 0.0]
    original = scenario.out
    saved = snapshot(original)
    held = {case.identifier for case in split_cases(load_draft(original / DRAFT_NAME), 20261006) if case.split == "holdout"}
    assert held and held.isdisjoint(mapping(initial["cases"]))

    # Supply only the reviewed draft to a fresh run of the edited skill.
    _ = (scenario.target / "SKILL.md").write_text(scenario.original.replace("Copy fixture.md unchanged.", "Uppercase fixture.md."))
    before = snapshot(scenario.target)
    scenario = replace(scenario, out=tmp_path / "recheck")
    scenario.out.mkdir(mode=0o700)
    _ = shutil.copyfile(original / DRAFT_NAME, scenario.out / DRAFT_NAME)
    # Keep the reviewed command unchanged. Only its fixture log moves to the new run.
    args = ["run", "--target", str(scenario.target), "--out", str(scenario.out), "--model", "offline-test",
            "--harness", "command", "--edit", "prose", *command_adapter(scenario, settings_dir=tmp_path)]
    named = [*args, "--reviewed-plan", review, "--case", "t10"]
    preview = stopped(tmp_path, [*named, "--live"], "cases-unapproved", local_cli)
    assert "task_probe" in str(preview["trial_plan"]) and "grader_probe" in Path(str(preview["page"])).read_text()
    assert mapping(preview["estimate"])["calls"] == 4
    grant = [*named, "--approve-cases", str(preview["case_hash"]), "--approve-budget"]
    _ = stopped(tmp_path, [*grant, "3", "--live"], "budget-unapproved", local_cli)
    assert read_events(scenario.out) == []
    status, report, error = _bundle([*grant, "4", "--live"], tmp_path)
    assert status == 0, error
    assert report["partial"] is True and list(mapping(report["cases"])) == ["t10"]
    assert mapping(mapping(report["cases"])["t10"])["scores"] == [1.0, 1.0]
    usage = mapping(report["usage_by_role"])
    for role in ("task", "judge"):
        counts = mapping(usage[role])
        assert counts["outcomes"] == 2
        tokens = counts["input_tokens"]
        assert isinstance(tokens, int) and tokens > 0
    record = read_record(scenario.out)
    assert "reviewed_plan" not in record and record["case_review"] == review
    checks = mapping(mapping(record["preflight"])["prerequisites"])
    assert checks == {"task": {"argv": "passed", "task": "passed", "grader": "passed"}}
    assert record["calls"] == 4 and record["exposed"] == ["t10"]
    assert not (scenario.out / "development.json").exists()
    events = read_events(scenario.out)
    assert [event["visible_input"] for event in events if event["role"] == "task"] == ["case-10\n"] * 2
    assert all(f"case-{identifier[1:]}\\n" not in json.dumps(events) for identifier in held)
    assert snapshot(original) == saved
    _ = stopped(tmp_path, [*args, "--search", "--live"], "partial-run", local_cli)
    assert read_events(scenario.out) == events and snapshot(scenario.target) == before
