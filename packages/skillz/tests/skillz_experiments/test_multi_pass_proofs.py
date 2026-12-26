"""Check that multi-pass approval binds the proof files that the grader actually scored."""
from __future__ import annotations

import json
from pathlib import Path
from typing import cast
from collections.abc import Callable

import pytest

from skillz_experiments._budget import Budget
from skillz_experiments._cases import CodedError, loads_untrusted, mapping
from skillz_experiments._cli import main
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import write
from skillz_experiments.proof import CaseProofs
from skillz_experiments.run import Stop, run
from test_case_proof_cli import SCRIPT, proof_target
from test_contract import echo_skill
from test_journey_kinds import tasks
from test_run_search import MODEL, Provider, Search

pytestmark = pytest.mark.usefixtures("host_login", "cheap_record_writes")
Capture = pytest.CaptureFixture[str]


def plan_multi_pass(target: Path, draft: Path, capture: Capture, *args: str, success: bool = True) -> dict[str, object]:
    code = main(["plan", "--multi-pass", "--target", str(target), "--draft", str(draft), *args])
    result = capture.readouterr()
    assert code == (0 if success else 1), result.err or result.out
    report = mapping(loads_untrusted(result.out))
    assert report["ok"] is success
    return report


@pytest.mark.ac("gh-818:AC-3")
def test_review_requires_a_human_signoff_for_every_scored_manual_case(
        tmp_path: Path, capsys: Capture) -> None:
    target = echo_skill(tmp_path)
    draft = tmp_path / DRAFT_NAME
    cases = tasks(6)
    write(draft, cases)
    code = main(["plan", "--multi-pass", "--target", str(target), "--draft", str(draft)])
    report = mapping(loads_untrusted(capsys.readouterr().out))
    assert "review_hash" not in mapping(report["preview"])
    assert code == 1
    assert "case-human-review-missing" in str(report["findings"])
    assert str(cases[0]["id"]) in str(report["findings"])
    for case in cases:
        case["human_review"] = "Synthetic reviewer checked the reference."
    out = tmp_path / "run"
    out.mkdir(mode=0o700)
    draft = out / DRAFT_NAME
    write(draft, cases)
    review = str(mapping(plan_multi_pass(target, draft, capsys)["preview"])["review_hash"]), CaseProofs.review_hash
    state = Search(target)
    with pytest.raises(Stop) as approval:
        _ = run(target, out, MODEL, review=review, factory=state.factory)
    assert approval.value.code == "cases-unapproved"
    approved = str(approval.value.data["case_hash"])
    calls = int(str(mapping(approval.value.data["estimate"])["calls"]))
    for changed in (cases[0] | {"human_review": "Different synthetic review."},
                    {key: value for key, value in cases[0].items() if key != "human_review"}):
        write(draft, [changed, *cases[1:]])
        if "human_review" not in changed:
            missing = plan_multi_pass(target, draft, capsys, success=False)
            assert "review_hash" not in mapping(missing["preview"])
        with pytest.raises(CodedError) as refused:
            _ = run(target, out, MODEL, live=True, approve_cases=approved, approve_budget=calls,
                    review=review, factory=state.factory)
        assert refused.value.code == "review-changed"
        assert not (out / "run.json").exists()
    assert state.search_calls == state.invokes == state.holdout_calls == 0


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

@pytest.mark.ac("gh-818:AC-3")
@pytest.mark.parametrize("signoff", ["Different synthetic sign-off.", None])
@pytest.mark.parametrize("repeat_review", [False, True])
def test_prepared_review_rechecks_the_required_signoff_before_resume(
        tmp_path: Path, capsys: Capture, monkeypatch: pytest.MonkeyPatch,
        signoff: str | None, repeat_review: bool) -> None:
    target, out = echo_skill(tmp_path), tmp_path / "run"
    out.mkdir(mode=0o700)
    draft = out / DRAFT_NAME
    cases = [case | {"human_review": "Synthetic sign-off."} for case in tasks(6)]
    write(draft, cases)
    preview = mapping(plan_multi_pass(target, draft, capsys, "--kind", "echo", "--seed", "33")["preview"])
    review = str(preview["review_hash"]), CaseProofs.review_hash
    state = Search(target)
    with pytest.raises(Stop) as approval:
        _ = run(target, out, MODEL, kinds=("echo",), seed=33, review=review, factory=state.factory)
    assert approval.value.code == "cases-unapproved"
    with pytest.raises(Stop) as prepared:
        _ = run(target, out, MODEL, kinds=("echo",), seed=33, review=review, factory=state.factory,
                approve_cases=str(approval.value.data["case_hash"]),
                approve_budget=int(str(mapping(approval.value.data["estimate"])["calls"])))
    assert prepared.value.code == "live-required"
    assert "Synthetic sign-off." not in (out / "cases.json").read_text()

    opened: list[bool] = []
    factory = state.factory

    def remember_open(model: str, budget: Budget, checkpoint: Callable[[], None]) -> Provider:
        opened.append(True)
        return factory(model, budget, checkpoint)

    monkeypatch.setattr(state, "factory", remember_open)
    changed = {key: value for key, value in cases[0].items() if key != "human_review"}
    write(draft, [changed if signoff is None else changed | {"human_review": signoff}, *cases[1:]])
    with pytest.raises(CodedError) as refused:
        _ = run(target, out, MODEL, live=True, review=review if repeat_review else None, factory=state.factory)
    assert refused.value.code == "review-changed"
    assert not opened
    assert state.search_calls == state.invokes == state.holdout_calls == 0

    write(draft, cases)
    report = run(target, out, MODEL, live=True, factory=state.factory)
    assert opened and state.search_calls > 0
    draft.unlink()
    assert run(target, out, MODEL, factory=state.factory) == report
