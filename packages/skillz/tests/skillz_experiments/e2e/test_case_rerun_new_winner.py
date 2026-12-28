"""Preview a new winner from an ordinary run with a reserved CLI slot."""
from __future__ import annotations

from pathlib import Path

import pytest

from case_rerun_support import CaseCli, check_reserved_slot, local_cli as local_cli


@pytest.mark.ac("gh-306:AC-3")
@pytest.mark.ac("gh-306:AC-4")
def test_previews_new_winner_from_ordinary_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    check_reserved_slot(tmp_path, monkeypatch, new_winner=True)


@pytest.mark.ac("gh-306:AC-3")
@pytest.mark.ac("gh-306:AC-4")
def test_previews_generated_winner_with_matching_local_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local_cli: CaseCli,
) -> None:
    check_reserved_slot(tmp_path, monkeypatch, new_winner=True, generated=True, cli=local_cli)
