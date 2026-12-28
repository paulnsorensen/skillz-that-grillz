"""Measure only the named seed cases and resume through actual CLI processes."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import cast

import pytest

from named_cases_support import SELECTED, approve_selection, setup, stopped
from support import call_cli, read_events, read_record


@pytest.mark.ac("gh-871:AC-1")
@pytest.mark.ac("gh-871:AC-4")
@pytest.mark.ac("gh-871:AC-5")
def test_named_cases_score_only_the_selected_seed(tmp_path: Path) -> None:
    scenario, args = setup(tmp_path)
    _ = stopped(tmp_path, [*approve_selection(tmp_path, args), "16"], "live-required")

    # Resume with only the frozen selection.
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
    assert read_events(scenario.out) == events
    assert read_record(scenario.out) == record