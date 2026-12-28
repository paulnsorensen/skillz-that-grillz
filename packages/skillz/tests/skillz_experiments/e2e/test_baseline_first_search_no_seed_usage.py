"""A saturated seed cannot start automatic token search without usage counts."""
from __future__ import annotations

from pathlib import Path

import pytest

from baseline_support import check_first_approval_search


@pytest.mark.ac("gh-875:AC-6")
def test_saturated_seed_without_usage_counts_is_too_easy(tmp_path: Path) -> None:
    check_first_approval_search(tmp_path, saturated=True, token_rule=False, expected="cases-too-easy", seed_usage=False)
