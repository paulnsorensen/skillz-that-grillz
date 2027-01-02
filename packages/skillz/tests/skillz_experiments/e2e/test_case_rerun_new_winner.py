"""Preview a new winner from an ordinary run with a reserved CLI slot."""
from __future__ import annotations

from pathlib import Path

import pytest

from case_rerun_support import CaseCli, check_reserved_slot, local_cli as local_cli
from skillz_experiments._candidate import TEXT_FILE_LIMIT


@pytest.mark.ac("gh-306:AC-3")
@pytest.mark.ac("gh-306:AC-4")
def test_previews_new_winner_from_ordinary_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local_cli: CaseCli,
) -> None:
    check_reserved_slot(tmp_path, monkeypatch, new_winner=True, cli=local_cli)


@pytest.mark.ac("gh-306:AC-3")
@pytest.mark.ac("gh-306:AC-4")
@pytest.mark.parametrize("padding", [0, TEXT_FILE_LIMIT // 2 + 1], ids=["text", "frozen-utf8"])
def test_previews_generated_winner_with_matching_local_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local_cli: CaseCli, padding: int,
) -> None:
    comment = "#" + "é" * padding + "\\n" if padding else ""
    value = f'name = "sort-lines"\nmodule = "{comment}def main():\\n    return 0\\n"\n'
    check_reserved_slot(tmp_path, monkeypatch, new_winner=True, auto_value=value, cli=local_cli)


@pytest.mark.ac("gh-306:AC-3")
@pytest.mark.ac("gh-306:AC-4")
def test_previews_automatic_winner_with_whitespace_only_slot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local_cli: CaseCli,
) -> None:
    check_reserved_slot(tmp_path, monkeypatch, new_winner=True, auto_value=" \t\n ", cli=local_cli)
