"""Permission refusals leave a rerun grant intact; a provider failure consumes it."""
from __future__ import annotations

from pathlib import Path

import pytest

from case_rerun_support import CaseCli, approval, change, local_cli as local_cli, saved, scratch as scratch
from support import call_cli, read_events, snapshot


@pytest.mark.ac("gh-306:AC-4")
@pytest.mark.ac("gh-306:AC-6")
def test_refused_permissions_do_not_consume_grant_but_failed_trial_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path, local_cli: CaseCli,
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex", mode="rerun-rate-limit")
    before = snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)
    flags = approval(args, tmp_path, send=False, cli=local_cli)
    status, result, error = local_cli([*args, *flags], tmp_path)
    assert status == 3 and not result and "--approve-send" in error and not log.exists()
    wrong_budget = flags.copy()
    change(wrong_budget, "--approve-budget", "3")
    status, result, error = local_cli([*args, *wrong_budget, "--approve-send"], tmp_path)
    assert status == 3 and not result and "preview first" in error and not log.exists()
    status, result, error = call_cli([*args, *flags, "--approve-send"], tmp_path)
    assert status == 3 and not result and "rate limited" in error
    events = read_events(log.parent)
    assert [entry["role"] for entry in events] == ["sandbox-probe"] * 3 + ["task"]
    status, result, error = local_cli([*args, *flags, "--approve-send"], tmp_path)
    assert status == 3 and not result and "preview first" in error
    assert read_events(log.parent) == events
    fresh = approval(args, tmp_path, send=False, cli=local_cli)
    assert fresh != flags
    status, result, error = local_cli([*args, *fresh], tmp_path)
    assert status == 3 and not result and "--approve-send" in error and read_events(log.parent) == events
    status, result, error = call_cli([*args, *fresh, "--approve-send"], tmp_path)
    assert status == 3 and not result and "rate limited" in error and "PRIVATE-" not in error
    assert [entry["role"] for entry in read_events(log.parent)[len(events):]] == ["sandbox-probe"] * 3 + ["task"]
    assert (snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)) == before
