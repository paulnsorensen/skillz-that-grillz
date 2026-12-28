"""A first `--search` call stops at `cases-too-easy` when a family is saturated, and refuses an older engine."""
from __future__ import annotations

from pathlib import Path

import pytest
from baseline_support import check_first_approval_search
from case_rerun_support import CaseCli, local_cli as local_cli


@pytest.mark.ac("gh-756:AC-12")
@pytest.mark.ac("gh-756:AC-15")
@pytest.mark.ac("gh-756:AC-16")
@pytest.mark.ac("gh-756:AC-18")
@pytest.mark.usefixtures("cheap_record_writes")
def test_first_search_call_stops_when_the_cases_are_too_easy(tmp_path: Path, local_cli: CaseCli) -> None:
    check_first_approval_search(tmp_path, saturated=True, token_rule=False, expected="cases-too-easy", objective="quality",
                                cli=local_cli)
