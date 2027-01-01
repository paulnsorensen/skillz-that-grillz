"""A saturated seed cannot start automatic token search without usage counts."""
from __future__ import annotations

from pathlib import Path

import pytest

from baseline_support import check_first_approval_search
from case_rerun_support import CaseCli, local_cli as local_cli


@pytest.mark.ac("gh-875:AC-6")
@pytest.mark.usefixtures("cheap_record_writes")
def test_saturated_seed_without_usage_counts_is_too_easy(tmp_path: Path, local_cli: CaseCli) -> None:
    check_first_approval_search(tmp_path, saturated=True, token_rule=False, expected="cases-too-easy", seed_usage=False,
                                cli=local_cli)
