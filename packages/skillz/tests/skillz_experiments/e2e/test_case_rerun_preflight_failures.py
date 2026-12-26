"""Rerun stops when Claude preflight fails or returns no result."""
from __future__ import annotations

from pathlib import Path

import pytest

from case_rerun_support import check_failed_rerun, scratch as scratch


@pytest.mark.ac("gh-306:AC-6")
@pytest.mark.parametrize("mode", ["rerun-preflight-fails", "rerun-preflight-no-result"])
def test_rerun_stops_after_preflight_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path, mode: str,
) -> None:
    check_failed_rerun(tmp_path, monkeypatch, scratch, "claude", mode, "preflight failed", ["preflight"])
