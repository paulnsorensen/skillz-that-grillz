"""A saturated measured seed needs separate approval to start token search."""
from __future__ import annotations

from pathlib import Path

import pytest

from baseline_support import check_first_approval_search


@pytest.mark.ac("gh-875:AC-6")
def test_saturated_seed_with_usage_counts_needs_search_approval(tmp_path: Path) -> None:
    check_first_approval_search(tmp_path, saturated=True, token_rule=False, expected="budget-unapproved", seed_usage=True)
