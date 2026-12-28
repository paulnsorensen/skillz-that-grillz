"""Terminal rerun errors survive credential teardown."""
from __future__ import annotations

from pathlib import Path

import pytest

from case_rerun_support import CaseCli, check_rerun_close, local_cli as local_cli, scratch as scratch


@pytest.mark.ac("gh-306:AC-5")
@pytest.mark.ac("gh-306:AC-6")
@pytest.mark.parametrize(("harness_name", "mode", "code", "failure", "judge_score"), [
    ("claude", "rerun-normal", "credential-changed", "Log in again with Claude Code", 0.0),
    ("claude", "rerun-judge-fails", "credential-changed", "Log in again with Claude Code", None),
    ("codex", "rerun-rate-limit", "credential-rotated", "evaluation rate limited", None),
])
def test_rerun_reports_terminal_error_on_close(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path, local_cli: CaseCli,
    harness_name: str, mode: str, code: str, failure: str, judge_score: float | None,
) -> None:
    check_rerun_close(tmp_path, monkeypatch, scratch, local_cli, harness_name, mode, code, failure, judge_score=judge_score)
