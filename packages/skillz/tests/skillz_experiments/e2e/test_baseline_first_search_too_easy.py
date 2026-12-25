"""A first `--search` call stops at `cases-too-easy` when a family is saturated, and refuses an older engine."""
from __future__ import annotations

from pathlib import Path

import pytest
from baseline_support import check_first_approval_search


@pytest.mark.ac("gh-756:AC-12")
@pytest.mark.ac("gh-756:AC-15")
@pytest.mark.ac("gh-756:AC-16")
@pytest.mark.ac("gh-756:AC-18")
def test_first_search_call_stops_when_the_cases_are_too_easy(tmp_path: Path) -> None:
    check_first_approval_search(tmp_path, saturated=True, token_rule=False, expected="cases-too-easy", objective="quality")


@pytest.mark.ac("gh-875:AC-6")
@pytest.mark.parametrize(("seed_usage", "expected"), [(False, "cases-too-easy"), (True, "budget-unapproved")])
def test_saturated_seed_needs_count_evidence_and_separate_search_approval(
        tmp_path: Path, seed_usage: bool, expected: str) -> None:
    check_first_approval_search(tmp_path, saturated=True, token_rule=False, expected=expected, seed_usage=seed_usage)
