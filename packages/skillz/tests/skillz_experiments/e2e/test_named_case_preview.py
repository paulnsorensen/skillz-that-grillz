"""Size only the named seed cases and stop at each approval through actual CLI processes."""
from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from named_cases_support import NAMED, SELECTED, setup, stopped
from support import read_events


@pytest.mark.ac("gh-871:AC-5")
def test_named_case_preview_sizes_only_the_selected_seed(tmp_path: Path) -> None:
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
