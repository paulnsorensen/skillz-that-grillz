"""Reuse a sealed automatic CLI install after interruption and refuse changes."""
from __future__ import annotations

from pathlib import Path

import pytest

from automatic_cli_support import check_automatic_cli_build, offload_wheelhouse as offload_wheelhouse
from test_search_objective import Approver, Drafter, Maker

pytestmark = pytest.mark.usefixtures("host_login", "cheap_record_writes")


@pytest.mark.ac("gh-875:AC-7")
def test_interrupted_automatic_cli_setup_survives_resume_and_export(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch, offload_wheelhouse: Path) -> None:
    check_automatic_cli_build(tmp_path, make_target, write_draft, approvals, monkeypatch, True, offload_wheelhouse)
