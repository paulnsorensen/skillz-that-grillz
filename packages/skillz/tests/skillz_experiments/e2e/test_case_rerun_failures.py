"""Rerun stops when Claude judging or credential teardown fails."""
from __future__ import annotations

from pathlib import Path

import pytest

from case_rerun_support import CaseCli, approval, check_failed_rerun, local_cli as local_cli, saved, scratch as scratch
from skillz_experiments._cases import CodedError
from skillz_experiments.harness import Harness
from support import read_events, snapshot


@pytest.mark.ac("gh-306:AC-5")
@pytest.mark.ac("gh-306:AC-6")
@pytest.mark.parametrize(("harness_name", "mode", "code", "failure"), [
    ("claude", "rerun-normal", "credential-changed", "Log in again with Claude Code"),
    ("claude", "rerun-normal", "credential-refreshed", None),
    ("claude", "rerun-normal", "credential-rotated", None),
    ("codex", "rerun-rate-limit", "credential-rotated", "evaluation rate limited"),
])
def test_rerun_distinguishes_close_notices_from_terminal_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path, local_cli: CaseCli,
    harness_name: str, mode: str, code: str, failure: str | None,
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, harness_name, mode=mode)
    flags = approval(args, tmp_path)
    before = snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)
    close = Harness.close

    def failed_close(harness: Harness) -> None:
        close(harness)
        raise CodedError(code, "PRIVATE-FAKE-LOGIN-ERROR")

    monkeypatch.setattr(Harness, "close", failed_close)
    status, result, error = local_cli([*args, *flags], tmp_path)
    calls = 8 if harness_name == "claude" else 1
    if failure is None:
        assert status == 0 and result["status"] == "scored" and result["live_calls"] == calls, error
        assert result["judge_score"] is not None and not error
    else:
        assert status == 3 and not result and failure in error
        assert f"after {calls} claimed calls" in error and "no retry" in error
        if code == "credential-changed":
            assert code in error
    assert "PRIVATE-FAKE-LOGIN-ERROR" not in error + str(result)
    events = read_events(log.parent)
    roles = ["preflight"] * 6 + ["task", "judge"] if harness_name == "claude" else ["sandbox-probe"] * 3 + ["task"]
    assert [entry["role"] for entry in events] == roles
    status, result, error = local_cli([*args, *flags], tmp_path)
    assert status == 3 and not result and "preview first" in error
    assert read_events(log.parent) == events
    assert (snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)) == before


@pytest.mark.ac("gh-306:AC-6")
def test_rerun_stops_after_judge_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path) -> None:
    check_failed_rerun(tmp_path, monkeypatch, scratch, "claude", "rerun-judge-fails", "evaluation failed",
                       ["preflight"] * 6 + ["task", "judge"])
