"""The packaged development check never runs a harness or treats proof as a new observation."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cases import mapping
from skillz_experiments._records import read, write
from test_case_proof_cli import proof_target


def check_draft(target: Path, draft: Path, *args: str, code: int = 0) -> dict[str, object]:
    command = [str(Path(sys.executable).parent / "skillz-experiment"), "test",
               "--target", str(target), "--draft", str(draft), *args]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == code, (result.stdout, result.stderr)
    return mapping(cast(object, json.loads(result.stdout or result.stderr)))


@pytest.mark.ac("gh-818:AC-1")
def test_single_case_does_not_require_a_split_or_run_other_proofs(tmp_path: Path) -> None:
    target, draft = proof_target(tmp_path)
    args = ("--case", "a-0", "--check-proofs")
    before = check_draft(target, draft, *args)
    assert before["live_calls"] == 0 and before["ok"] is True
    assert before["by_kind"] == {"task": {"cases": 1, "missing_pass": 0, "missing_fail": 0}}
    assert list(mapping(before["cases"])) == ["a-0"]
    assert mapping(mapping(before["cases"])["a-0"])["behavior"] == "not-tested"
    write(draft, cast(list[object], json.loads(draft.read_text()))[:1])
    assert check_draft(target, draft, *args) == before
    assert "name one" in str(check_draft(target, draft, code=1)["error"])
    assert "no selected" in str(check_draft(target, draft, "--case", "absent", code=1)["error"])


@pytest.mark.ac("gh-818:AC-1")
def test_assessment_does_not_read_proofs_and_explicit_check_rejects_inversion(tmp_path: Path) -> None:
    target, draft = proof_target(tmp_path)
    proof = target / "evals/proofs/a-1/pass/output/answer.txt"
    _ = proof.write_text("private example")
    assessment = check_draft(target, draft, "--case", "a-1")
    assert mapping(mapping(assessment["cases"])["a-1"])["controls"] == "not-checked"
    failed = check_draft(target, draft, "--case", "a-1", "--check-proofs", code=1)
    assert "case-proof-score-mismatch" in str(failed) and "private example" not in str(failed)
    missing = check_draft(target, draft, "--case", "b-0", "--check-proofs", code=1)
    assert missing["by_kind"] == {"task": {"cases": 1, "missing_pass": 1, "missing_fail": 1}}
    assert missing["ok"] is False


@pytest.mark.ac("gh-818:AC-2")
def test_journey_gate_detects_a_lost_receipt_but_does_not_certify_the_judge(tmp_path: Path) -> None:
    target, draft = proof_target(tmp_path)
    contract = target / "evals/autoimprove.json"
    doc = read(contract)
    script = ("import json, pathlib\n"
              "events = pathlib.Path('trace/events.jsonl').read_text().splitlines()\n"
              "print(json.dumps({'score': int(any(json.loads(e).get('received') for e in events))}))")
    doc["kinds"] = {"journey": {"grader": "journey", "argv": [sys.executable, "-I", "-c", script],
                                "rubric": "Check scope as well as receipt."}}
    write(contract, doc)
    proof = {side: f"evals/proofs/receipt/{side}" for side in ("pass", "fail")}
    write(draft, [{"id": "send", "family": "receipt", "kind": "journey", "request": "Hand off.",
                   "brief": "Confirm.", "expected": {"must": ["Receipt"]}, "source": "skill", "proof": proof}])
    for side, folder in proof.items():
        (target / folder / "trace").mkdir(parents=True)
        (target / folder / "output").mkdir()
        _ = (target / folder / "trace/events.jsonl").write_text(json.dumps({"received": side == "pass"}))
    args = ("--case", "send", "--check-proofs")
    row = mapping(mapping(check_draft(target, draft, *args)["cases"])["send"])
    assert row["controls"] == "checked" and row["requires_judge"] and row["behavior"] == "not-tested"
    _ = (target / proof["pass"] / "trace/events.jsonl").write_text("{}")
    assert "case-proof-score-mismatch" in str(check_draft(target, draft, *args, code=1))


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
