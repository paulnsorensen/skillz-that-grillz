"""Check that automatic setup requires usage evidence and an available lock path."""
from __future__ import annotations

from pathlib import Path

import pytest

from test_default_token_offload import check_automatic_setup_not_required
from test_search_objective import Approver, Drafter, Maker

pytestmark = pytest.mark.usefixtures("host_login")


@pytest.mark.ac("gh-875:AC-7")
@pytest.mark.parametrize("opt_out", ["missing-counts", "existing-lock"])
def test_automatic_setup_stays_off_when_prerequisites_are_missing(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver, opt_out: str,
        monkeypatch: pytest.MonkeyPatch) -> None:
    check_automatic_setup_not_required(tmp_path, make_target, write_draft, approvals, opt_out, monkeypatch)
