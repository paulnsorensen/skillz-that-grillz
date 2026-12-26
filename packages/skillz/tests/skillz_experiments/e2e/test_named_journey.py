"""Size and run named Claude journey cases through actual isolated processes."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._intake import DRAFT_NAME, load_draft, split_cases
from support import call_cli, cli_error, make_vendor_bin, read_events, read_record
from test_journeys import journey_scenario


@pytest.mark.ac("gh-871:AC-1")
@pytest.mark.ac("gh-871:AC-5")
def test_named_journey_sizes_builtin_claude_roles_and_resumes(tmp_path: Path) -> None:
    scenario = journey_scenario(tmp_path)
    draft = scenario.out / DRAFT_NAME
    _ = draft.write_text(json.dumps(scenario.draft))
    cases = split_cases(load_draft(draft, {"journey"}, False), 20261006, None, ("journey",))
    selected = next(case.identifier for case in cases if case.split == "train")
    bin_dir = make_vendor_bin(scenario, tmp_path, "claude", "journey")
    args = ["run", "--target", str(scenario.target), "--out", str(scenario.out),
            "--model", "offline-test", "--harness", "claude", "--edit", "prose"]
    picked = [*args, "--case", selected]
    status, preview, error = call_cli(picked, tmp_path, bin_dirs=(bin_dir,))
    assert status == 1 and cli_error(error)["code"] == "cases-unapproved", (preview, error)
    estimate = cast(dict[str, int], preview["estimate"])
    # Six Claude preflight calls plus two attempts, each bounded at five journey calls.
    assert (estimate["calls"], estimate["repeats"], estimate["holdout_cases"]) == (16, 2, 0)
    approved = [*picked, "--approve-cases", str(preview["case_hash"]), "--approve-budget"]
    status, _, error = call_cli([*approved, "15"], tmp_path, bin_dirs=(bin_dir,))
    assert status == 1 and cli_error(error)["code"] == "budget-unapproved", error
    status, _, error = call_cli([*approved, "16"], tmp_path, bin_dirs=(bin_dir,))
    assert status == 1 and cli_error(error)["code"] == "live-required", error
    assert read_events(scenario.out) == []
    assert read_record(scenario.out)["estimate"] == estimate

    status, report, error = call_cli([*args, "--live"], tmp_path, bin_dirs=(bin_dir,))
    assert status == 0, error
    assert report["partial"] is True and report["selected_cases"] == [selected]
    rows = cast(dict[str, dict[str, object]], report["cases"])
    assert set(rows) == {selected}
    assert len(cast(list[object], rows[selected]["scores"])) == 2
    roles = Counter(event["role"] for event in read_events(scenario.out)
                    if event["role"] in {"task", "simulator", "judge", "reflection"})
    assert roles == {"task": 4, "simulator": 2, "judge": 2}
