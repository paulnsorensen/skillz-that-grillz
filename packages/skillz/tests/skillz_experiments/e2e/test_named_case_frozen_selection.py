"""Refuse a run that differs from the approved named selection, before any adapter call."""
from __future__ import annotations

from pathlib import Path

import pytest

from named_cases_support import approve_selection, setup, stopped
from support import read_events


@pytest.mark.ac("gh-871:AC-5")
def test_frozen_named_selection_refuses_a_different_run(tmp_path: Path) -> None:
    scenario, args = setup(tmp_path)
    _ = stopped(tmp_path, [*approve_selection(tmp_path, args), "16"], "live-required")

    # Resume with only the frozen selection. Refuse a different selection before calling the adapter.
    _ = stopped(tmp_path, [*args, "--case", "t4", "--live"], "run-config-differs")
    _ = stopped(tmp_path, [*args, "--repeats", "3", "--live"], "run-config-differs")
    _ = stopped(tmp_path, [*args, "--approve-budget", "15", "--live"], "budget-unapproved")
    assert read_events(scenario.out) == []
