"""Refuse search, a reviewed plan, and export for a measured named selection."""
from __future__ import annotations

from pathlib import Path

import pytest

from named_cases_support import approve_selection, setup, stopped
from support import call_cli, read_events, read_record


@pytest.mark.ac("gh-871:AC-4")
def test_measured_named_selection_refuses_search_and_export(tmp_path: Path) -> None:
    scenario, args = setup(tmp_path)
    status, _, error = call_cli([*approve_selection(tmp_path, args), "16", "--live"], tmp_path)
    assert status == 0, error
    events, record = read_events(scenario.out), read_record(scenario.out)
    assert record["partial"] is True

    _ = stopped(tmp_path, [*args, "--search", "--live"], "partial-run")
    _ = stopped(tmp_path, [*args, "--reviewed-plan", "review-hash", "--live"], "partial-run")
    _ = stopped(tmp_path, ["export", str(scenario.out), "--out", str(scenario.export)], "partial-run")
    assert not scenario.export.exists()
    assert read_events(scenario.out) == events
    assert read_record(scenario.out) == record
