"""A saturated family stops a first `--search` call with `--objective quality`, also when the contract sets `min_token_saving`."""
from __future__ import annotations

from pathlib import Path

import pytest
from baseline_support import check_first_approval_search
from case_rerun_support import CaseCli, local_cli as local_cli


@pytest.mark.ac("gh-757:AC-12")
@pytest.mark.usefixtures("cheap_record_writes")
def test_first_search_call_with_token_rule_and_quality_objective_stops_too_easy(tmp_path: Path, local_cli: CaseCli) -> None:
    check_first_approval_search(tmp_path, saturated=True, token_rule=True, expected="cases-too-easy",
                                objective="quality", cli=local_cli)
