"""Two real CLI processes cannot both claim one approved rerun."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

from case_rerun_support import approval, saved, scratch as scratch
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
