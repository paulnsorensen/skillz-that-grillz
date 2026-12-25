"""One approved rerun can be claimed only once, including on provider failure."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from case_rerun_support import approval, change, saved, scratch as scratch
from support import call_cli, read_events, snapshot


@pytest.mark.ac("gh-306:AC-4")
@pytest.mark.ac("gh-306:AC-5")
def test_rerun_grant_can_be_claimed_once_by_concurrent_commands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path,
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex")
    before = snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)
    flags = approval(args, tmp_path)
    barrier = Barrier(2, timeout=10)

    def use_grant() -> tuple[int, dict[str, object], str]:
        _ = barrier.wait()
        return call_cli([*args, *flags], tmp_path)

    with ThreadPoolExecutor(max_workers=2) as executor:
        jobs = [executor.submit(use_grant) for _ in range(2)]
        first, second = sorted((job.result() for job in jobs), key=lambda result: result[0])
    assert first[0] == 0 and first[1]["live_calls"] == 2, first
    assert second[0] == 3 and not second[1] and "preview first" in second[2], second
    assert [entry["role"] for entry in read_events(log.parent)] == ["sandbox-probe"] * 3 + ["task", "judge"]
    status, result, error = call_cli([*args, *flags], tmp_path)
    assert status == 3 and not result and "preview first" in error, (status, result, error)
    assert [entry["role"] for entry in read_events(log.parent)] == ["sandbox-probe"] * 3 + ["task", "judge"]
    assert (snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)) == before


@pytest.mark.ac("gh-306:AC-4")
@pytest.mark.ac("gh-306:AC-6")
def test_refused_permissions_do_not_consume_grant_but_failed_trial_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path,
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex", mode="rerun-rate-limit")
    before = snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)
    flags = approval(args, tmp_path, send=False)
    status, result, error = call_cli([*args, *flags], tmp_path)
    assert status == 3 and not result and "--approve-send" in error and not log.exists()
    wrong_budget = flags.copy()
    change(wrong_budget, "--approve-budget", "3")
    status, result, error = call_cli([*args, *wrong_budget, "--approve-send"], tmp_path)
    assert status == 3 and not result and "preview first" in error and not log.exists()
    status, result, error = call_cli([*args, *flags, "--approve-send"], tmp_path)
    assert status == 3 and not result and "rate limited" in error
    events = read_events(log.parent)
    assert [entry["role"] for entry in events] == ["sandbox-probe"] * 3 + ["task"]
    status, result, error = call_cli([*args, *flags, "--approve-send"], tmp_path)
    assert status == 3 and not result and "preview first" in error
    assert read_events(log.parent) == events
    fresh = approval(args, tmp_path, send=False)
    assert fresh != flags
    status, result, error = call_cli([*args, *fresh], tmp_path)
    assert status == 3 and not result and "--approve-send" in error and read_events(log.parent) == events
    status, result, error = call_cli([*args, *fresh, "--approve-send"], tmp_path)
    assert status == 3 and not result and "rate limited" in error and "PRIVATE-" not in error
    assert [entry["role"] for entry in read_events(log.parent)[len(events):]] == ["sandbox-probe"] * 3 + ["task"]
    assert (snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)) == before
