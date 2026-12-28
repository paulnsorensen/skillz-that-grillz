"""Credential refresh and rotation notices do not discard a scored rerun."""
from __future__ import annotations

from pathlib import Path

import pytest

from case_rerun_support import CaseCli, check_rerun_close, local_cli as local_cli, scratch as scratch


@pytest.mark.ac("gh-306:AC-5")
@pytest.mark.ac("gh-306:AC-6")
@pytest.mark.parametrize("code", ["credential-refreshed", "credential-rotated"])
def test_rerun_keeps_score_after_close_notice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path, local_cli: CaseCli, code: str,
) -> None:
    check_rerun_close(tmp_path, monkeypatch, scratch, local_cli, "claude", "rerun-normal", code, None)
