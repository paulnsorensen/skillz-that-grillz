"""Measure only the named seed cases and resume through actual CLI processes.

A stop that cannot start a provider runs the CLI in this process: one process for each stop put the file above the
test-time ceiling.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import cast

import pytest

from case_rerun_support import CaseCli, local_cli as local_cli
from named_cases_support import NAMED, SELECTED, setup, stopped
from support import call_cli, read_events, read_record


@pytest.mark.ac("gh-871:AC-1")
@pytest.mark.ac("gh-871:AC-4")
@pytest.mark.ac("gh-871:AC-5")
def test_named_cases_size_and_score_only_the_selected_seed(tmp_path: Path, local_cli: CaseCli) -> None:
    scenario, args = setup(tmp_path)
    full = stopped(tmp_path, args, "cases-unapproved", local_cli)
    picked = [*args, *NAMED, "--repeats", "4"]
    preview = stopped(tmp_path, picked, "cases-unapproved", local_cli)
    assert preview["partial"] is True and preview["selected_cases"] == SELECTED
    assert preview["case_hash"] != full["case_hash"]
    estimate = cast(dict[str, int], preview["estimate"])
    assert (estimate["calls"], estimate["repeats"], estimate["holdout_cases"]) == (16, 4, 0)
    approved = [*picked, "--approve-cases", str(preview["case_hash"]), "--approve-budget"]
    plan = cast(dict[str, object], preview["trial_plan"])
    assert sorted(cast(dict[str, object], plan["cases"])) == SELECTED and plan["repeats"] == 4
    changed = stopped(tmp_path, [*picked[:-1], "3", "--approve-cases", str(preview["case_hash"])], "cases-unapproved", local_cli)
    assert changed["case_hash"] != preview["case_hash"]
    budget = stopped(tmp_path, [*approved, "15", "--live"], "budget-unapproved", local_cli)
    assert budget["trial_plan"] == plan
    _ = stopped(tmp_path, [*approved, "16"], "live-required", local_cli)
    assert read_events(scenario.out) == []

    # Resume with only the frozen selection. Refuse a different selection before calling the adapter.
    _ = stopped(tmp_path, [*args, "--case", "t4", "--live"], "run-config-differs", local_cli)
    _ = stopped(tmp_path, [*args, "--repeats", "3", "--live"], "run-config-differs", local_cli)
    _ = stopped(tmp_path, [*args, "--approve-budget", "15", "--live"], "budget-unapproved", local_cli)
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
    assert record["trial_plan"] == plan
    assert not (scenario.out / "development.json").exists()
    assert not {"passes", "gate", "winner"} & record.keys()

    status, resumed, error = call_cli(args, tmp_path)
    assert (status, resumed, error) == (0, report, "")
    _ = stopped(tmp_path, [*args, "--search", "--live"], "partial-run", local_cli)
    _ = stopped(tmp_path, [*args, "--reviewed-plan", "review-hash", "--live"], "partial-run", local_cli)
    _ = stopped(tmp_path, ["export", str(scenario.out), "--out", str(scenario.export)], "partial-run", local_cli)
    assert not scenario.export.exists()
    assert read_events(scenario.out) == events
    assert read_record(scenario.out) == record