"""Check the token policy when a runner does not report complete usage."""
from __future__ import annotations

from pathlib import Path

import pytest

from test_default_token_gate import compare_token_policy
from test_search_objective import Approver, Drafter, Maker

pytestmark = pytest.mark.usefixtures("host_login")


@pytest.mark.ac("gh-875:AC-3")
@pytest.mark.parametrize(("count", "delta", "missing", "expected"), [
    (0, 0.0, "", "inconclusive"),
    (97, 0.0, "zero-validation", "inconclusive"),
    (80, 0.0, "zero-validation-seed", "inconclusive"),
    (97, 0.0, "zero-holdout", "inconclusive"),
    (80, 0.0, "zero-holdout-seed", "inconclusive"),
    (0, 0.3, "", "promote"),
    (0, 0.0, "explicit", "promote-cheaper"),
])
def test_zero_count_blocks_implicit_savings_only(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch, count: int, delta: float, missing: str, expected: str) -> None:
    compare_token_policy(tmp_path, make_target, write_draft, approvals, monkeypatch, count, delta, missing, expected)
