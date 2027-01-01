"""Run the same three approved tasks on two snapshots through the installed archive."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import cast

from case_rerun_support import CaseCli, local_cli as local_cli
from compare_cut_support import TASKS, approval, bundle, command_run, reviewed_cut
from named_cases_support import stopped
from skillz_experiments._records import read
from support import read_events, snapshot


def test_one_cut_on_three_authored_tasks(tmp_path: Path, local_cli: CaseCli) -> None:
    skill, cut = reviewed_cut(tmp_path, local_cli)
    before = snapshot(skill.target)
    run = command_run(skill)
    approved = approval(tmp_path, run, cut)
    assert read_events(tmp_path) == []

    status, result, error = bundle([*approved, "24"], tmp_path)
    assert status == 0, (result, error)
    assert result["plan_mode"] == "comparison" and result["search_eligible"] is False
    assert result["calls"] == 24 and result["exposed"] == sorted(TASKS)
    assert result["usage_complete"] is False
    pairs = cast(list[dict[str, object]], result["pairs"])
    assert len(pairs) == 6
    assert [(row["case_id"], row["repeat"]) for row in pairs if row["regressed"]] == [("upper", 1), ("upper", 2)]
    assert sum(float(str(row["before"])) for row in pairs) == sum(float(str(row["cut"])) for row in pairs)
    assert snapshot(skill.target) == before
    record = read(skill.out / "comparison.json")
    assert record["phase"] == "complete" and len(cast(list[object], record["trials"])) == 12
    assert not (skill.out / "run.json").exists() and not (skill.out / "development.json").exists()
    _ = stopped(tmp_path, [*approved, "24"], "partial-run", bundle)
    _ = stopped(tmp_path, [*run, "--live", "--search"], "partial-run", bundle)
    events = read_events(tmp_path)
    assert Counter(event["role"] for event in events if event["role"] in ("task", "judge", "reflection")) == {
        "task": 12, "judge": 12}
    assert "Route this." not in json.dumps(events)
