"""Build, validate, resume, and export an actual offline automatic CLI."""
from __future__ import annotations

from pathlib import Path

import pytest

from automatic_cli_support import check_automatic_cli_build, offload_wheelhouse as offload_wheelhouse
from test_search_objective import Approver, Drafter, Maker

pytestmark = pytest.mark.usefixtures("host_login", "cheap_record_writes")


@pytest.mark.ac("gh-875:AC-7")
def test_automatic_cli_build_survives_resume_and_export(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch, offload_wheelhouse: Path) -> None:
    check_automatic_cli_build(tmp_path, make_target, write_draft, approvals, monkeypatch, False, offload_wheelhouse)
