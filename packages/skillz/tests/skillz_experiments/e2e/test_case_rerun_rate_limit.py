"""Rerun stops after the first rate-limited Codex task."""
from __future__ import annotations

from pathlib import Path

import pytest

from case_rerun_support import check_failed_rerun, scratch as scratch


@pytest.mark.ac("gh-306:AC-6")
def test_rerun_stops_after_rate_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path) -> None:
    check_failed_rerun(tmp_path, monkeypatch, scratch, "codex", "rerun-rate-limit", "evaluation rate limited",
                       ["sandbox-probe"] * 3 + ["task"])
