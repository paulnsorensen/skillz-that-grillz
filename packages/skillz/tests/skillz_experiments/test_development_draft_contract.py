"""Development checks allow only static inspection before contract approval."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cases import mapping
from skillz_experiments._records import read, write
from test_case_proof_cli import proof_target
from test_development_check import check_draft


@pytest.mark.ac("gh-818:AC-1")
def test_draft_contract_allows_only_static_inspection_of_one_case(tmp_path: Path) -> None:
    target, draft = proof_target(tmp_path)
    contract = target / "evals/autoimprove.json"
    marker = tmp_path / "grader-ran"
    gate = target / "evals/gates/check.py"
    _ = gate.write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\n" + gate.read_text())
    write(contract, read(contract) | {"status": "draft"})
    original = contract.read_bytes()
    case = ("--case", "a-0")
    for flags in ((), (*case, "--check-proofs"), (*case, "--baseline", "missing"),
                  (*case, "--regrade", "missing"), (*case, "--baseline", "missing", "--regrade", "missing")):
        assert check_draft(target, draft, *flags, code=1)["code"] == "contract-unapproved"
    report = check_draft(target, draft, *case)
    assert report["ok"] is True and report["live_calls"] == 0 and report["baseline_run"] is None
    assert list(mapping(report["cases"])) == ["a-0"]
    row = mapping(mapping(report["cases"])["a-0"])
    assert row["controls"] == "not-checked" and row["behavior"] == "not-tested"
    assert row["baseline"] == {"status": "not-recorded"}
    [warning] = cast(list[dict[str, object]], report["findings"])
    assert warning["code"] == "contract-unapproved" and warning["severity"] == "warning"
    assert warning["file"] == "evals/autoimprove.json" and warning["pointer"] == "/status"
    assert not marker.exists() and contract.read_bytes() == original


@pytest.mark.ac("gh-818:AC-1")
def test_unapproved_journey_keeps_fixture_diagnostics_and_contract_errors(tmp_path: Path) -> None:
    target, draft = proof_target(tmp_path)
    contract = target / "evals/autoimprove.json"
    journey = {"grader": "journey", "rubric": "Check the reply.", "argv": [sys.executable, "-I", "-c", "raise SystemExit(1)"]}
    doc = read(contract) | {"status": "draft", "kinds": {"journey": journey}}
    write(contract, doc)
    write(draft, [{"id": "send", "family": "receipt", "kind": "journey", "request": "Hand off.",
                   "brief": "Confirm.", "expected": {"must": ["Receipt"]}, "source": "skill",
                   "files": {"setup.sh": "echo user > $HOME/.config/git/config"}}])
    args = ("--kind", "journey", "--case", "send")
    report = check_draft(target, draft, *args)
    codes = [f["code"] for f in cast(list[dict[str, object]], report["findings"])]
    assert report["ok"] is True and "contract-unapproved" in codes and "case-fixture-claude-config" in codes
    assert "no selected" in str(check_draft(target, draft, "--case", "absent", code=1)["error"])
    write(contract, doc | {"kinds": {}})
    assert "at least one kind" in str(check_draft(target, draft, *args, code=1)["error"])
    write(contract, doc | {"status": "pending"})
    assert "status must be" in str(check_draft(target, draft, *args, code=1)["error"])
