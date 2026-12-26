"""Rerun interrupts a timed-out process without restoring its grant."""
from __future__ import annotations

from pathlib import Path

import pytest

from case_rerun_support import approval, saved, scratch as scratch
from skillz_experiments._budget import Budget
from skillz_experiments._cli import main
from support import read_events, snapshot


@pytest.mark.ac("gh-306:AC-6")
def test_rerun_does_not_retry_timed_out_model_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex", mode="rerun-timeout")
    flags = approval(args, tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    # Keep the real subprocess and timeout path; shorten only its deadline.
    def short_timeout(_budget: Budget, _prompt_chars: int = 0) -> float:
        return 3.0

    monkeypatch.setattr(Budget, "call_timeout", short_timeout)
    before = snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)
    assert main([*args, *flags]) == 3
    output = capsys.readouterr()
    assert not output.out and "evaluation timed out" in output.err and "no retry" in output.err
    assert [entry["role"] for entry in read_events(log.parent)] == ["sandbox-probe"] * 3 + ["task"]
    assert main([*args, *flags]) == 3
    output = capsys.readouterr()
    assert not output.out and "preview first" in output.err
    assert [entry["role"] for entry in read_events(log.parent)] == ["sandbox-probe"] * 3 + ["task"]
    assert (snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)) == before
