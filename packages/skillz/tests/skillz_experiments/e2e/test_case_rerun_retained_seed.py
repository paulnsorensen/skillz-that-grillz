"""Preview a retained seed from an ordinary run with a reserved CLI slot."""
from __future__ import annotations

from pathlib import Path

import pytest

from case_rerun_support import check_reserved_slot


@pytest.mark.ac("gh-306:AC-3")
@pytest.mark.ac("gh-306:AC-4")
def test_previews_retained_seed_from_ordinary_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    check_reserved_slot(tmp_path, monkeypatch, new_winner=False)
