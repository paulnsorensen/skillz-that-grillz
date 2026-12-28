"""Rerun stops when Claude preflight fails or returns no result."""
from __future__ import annotations

from pathlib import Path

import pytest

from case_rerun_support import CaseCli, approval, check_failed_rerun, local_cli as local_cli, saved, scratch as scratch
from support import read_events


@pytest.mark.ac("gh-306:AC-6")
@pytest.mark.parametrize("mode", ["rerun-preflight-fails", "rerun-preflight-no-result"])
def test_rerun_stops_after_preflight_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path, mode: str,
) -> None:
    check_failed_rerun(tmp_path, monkeypatch, scratch, "claude", mode, "preflight failed", ["preflight"])


@pytest.mark.ac("gh-306:AC-6")
def test_rerun_preserves_network_isolation_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path, local_cli: CaseCli,
) -> None:
    _, log, args = saved(tmp_path, monkeypatch, "claude")
    _ = (log.parent / "bin/fake-claude-delegate.py.mode").write_text("net-skipped")
    flags = approval(args, tmp_path, cli=local_cli)
    status, result, error = local_cli([*args, *flags], tmp_path)
    assert status == 3 and not result, (status, result, error)
    assert "preflight stopped with network-isolation-failed after 2 claimed calls; no retry" in error
    assert "Repair Claude Code sandbox isolation" in error
    assert "no unsafe fallback" in error and str(tmp_path) not in error and str(scratch) not in error
    events = read_events(log.parent)
    assert [event["role"] for event in events] == ["preflight", "preflight"]
    status, result, error = local_cli([*args, *flags], tmp_path)
    assert status == 3 and not result and "preview first" in error
    assert read_events(log.parent) == events
