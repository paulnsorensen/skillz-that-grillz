"""Check that multi-pass approval binds the proof files that the grader actually scored."""
from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cases import CodedError, loads_untrusted, mapping
from skillz_experiments._cli import main
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import write
from skillz_experiments.proof import CaseProofs
from skillz_experiments.run import run
from test_case_proof_cli import SCRIPT, proof_target
from test_run_search import MODEL

pytestmark = pytest.mark.usefixtures("host_login", "cheap_record_writes")
Capture = pytest.CaptureFixture[str]


def plan_multi_pass(target: Path, draft: Path, capture: Capture, *args: str, success: bool = True) -> dict[str, object]:
    code = main(["plan", "--multi-pass", "--target", str(target), "--draft", str(draft), *args])
    result = capture.readouterr()
    assert code == (0 if success else 1), result.err or result.out
    report = mapping(loads_untrusted(result.out))
    assert report["ok"] is success
    return report


def test_review_needs_both_controls_and_binds_their_contents(tmp_path: Path, capsys: Capture) -> None:
    target, draft = proof_target(tmp_path)
    missing = plan_multi_pass(target, draft, capsys, success=False)
    assert "case-proof-missing" in str(missing) and "review_hash" not in mapping(missing["preview"])
    cases = cast(list[dict[str, object]], json.loads(draft.read_text()))
    for case in cases:
        case["proof"] = cases[0]["proof"]
    write(draft, cases)
    reviewed = mapping(plan_multi_pass(target, draft, capsys)["preview"])
    changed = target / "evals/proofs/a-0/fail/output/answer.txt"
    _ = changed.write_text("pass")
    broken = plan_multi_pass(target, draft, capsys, success=False)
    assert "case-proof-score-mismatch" in str(broken) and "review_hash" not in mapping(broken["preview"])
    out = tmp_path / "run"
    out.mkdir(mode=0o700)
    write(out / DRAFT_NAME, cases)
    with pytest.raises(CodedError, match="review") as refused:
        _ = run(target, out, MODEL, review=(str(reviewed["review_hash"]), CaseProofs.review_hash))
    assert refused.value.code == "review-changed"
    assert not (out / "run.json").exists()


def test_review_binds_the_proofs_staged_before_the_grader_changes_them(tmp_path: Path, capsys: Capture) -> None:
    target, draft = proof_target(tmp_path)
    cases = cast(list[dict[str, object]], json.loads(draft.read_text()))
    original = target / "evals/proofs/a-0/pass/output/answer.txt"
    _ = original.with_name("change-original").write_text("")
    other = target / "evals/proofs/a-1/pass/output/answer.txt"
    _ = other.write_text("pass")
    for case in cases[2:]:
        case["proof"] = cases[1]["proof"]
    write(draft, cases)
    executions = tmp_path / "executions"
    gate = target / "evals/gates/check.py"
    _ = gate.write_text(SCRIPT + f"with Path({str(executions)!r}).open('a') as log:\n"
                        + "    log.write('scored\\n')\n"
                        + "if Path('output/change-original').exists():\n"
                        + f"    Path({str(original)!r}).write_text('bad')\n")
    reviewed = mapping(plan_multi_pass(target, draft, capsys)["preview"])
    assert original.read_text() == "bad"
    scored = executions.read_text().splitlines()
    out = tmp_path / "run"
    out.mkdir(mode=0o700)
    write(out / DRAFT_NAME, cases)
    with pytest.raises(CodedError) as refused:
        _ = run(target, out, MODEL, review=(str(reviewed["review_hash"]), CaseProofs.review_hash))
    assert refused.value.code == "review-changed"
    assert executions.read_text().splitlines() == scored
    assert not (out / "run.json").exists()
