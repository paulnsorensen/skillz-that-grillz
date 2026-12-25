"""Rerun stops after synthetic provider and credential recovery failures."""
from __future__ import annotations

from pathlib import Path

import pytest

from case_rerun_support import approval, saved, scratch as scratch
from skillz_experiments._cases import CodedError
from skillz_experiments._cli import main
from skillz_experiments.harness import Harness
from support import call_cli, read_events, snapshot


@pytest.mark.ac("gh-306:AC-6")
def test_rerun_reports_credential_recovery_from_teardown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "claude")
    flags = approval(args, tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    before = snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)
    close = Harness.close

    def failed_close(harness: Harness) -> None:
        close(harness)
        raise CodedError("credential-changed", "PRIVATE-FAKE-LOGIN-ERROR")

    monkeypatch.setattr(Harness, "close", failed_close)
    status = main([*args, *flags])
    captured = capsys.readouterr()
    assert status == 3 and not captured.out
    assert "credential-changed" in captured.err and "Log in again with Claude Code" in captured.err
    assert "after 8 claimed calls" in captured.err and "no retry" in captured.err
    assert "PRIVATE-FAKE-LOGIN-ERROR" not in captured.err
    assert [entry["role"] for entry in read_events(log.parent)] == ["preflight"] * 6 + ["task", "judge"]
    assert (snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)) == before


@pytest.mark.ac("gh-306:AC-6")
@pytest.mark.parametrize(("harness", "mode", "reason", "calls"), [
    ("codex", "rerun-rate-limit", "evaluation rate limited", ["sandbox-probe"] * 3 + ["task"]),
    ("claude", "rerun-judge-fails", "evaluation failed", ["preflight"] * 6 + ["task", "judge"]),
    ("claude", "rerun-preflight-fails", "preflight failed", ["preflight"]),
    ("claude", "rerun-preflight-no-result", "preflight failed", ["preflight"]),
])
def test_rerun_stops_after_failed_attempt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path, harness: str, mode: str, reason: str, calls: list[str],
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, harness, mode=mode)
    before = snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)
    flags = approval(args, tmp_path)
    status, result, error = call_cli([*args, *flags], tmp_path)
    assert status == 3 and not result and reason in error and "no retry" in error, (status, result, error)
    assert f"after {sum(call != 'sandbox-probe' for call in calls)} claimed calls" in error
    assert "PRIVATE-RERUN-DIAGNOSTIC" not in error
    assert [entry["role"] for entry in read_events(log.parent)] == calls
    assert (snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)) == before
