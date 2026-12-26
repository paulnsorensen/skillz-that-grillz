"""Exercise the reviewed workflow through the real CLI, runner, optimizer and replay."""
from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from _reproduction_runs import Approver, start
from skillz_experiments._cases import Case, CodedError, loads_untrusted, mapping
from skillz_experiments._cli import main
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import read, write
from skillz_experiments.proof import CaseProofs
from skillz_experiments.run import Stop, run
from skillz_experiments.run._baseline_report import development_reliability
from skillz_experiments.run._headroom import score_seed_slots
from skillz_experiments.run._multi_pass import development_pass
from skillz_experiments.run._resume import frozen_statistics
from skillz_experiments.run._session import Session
from skillz_experiments.run._record_fields import record_outcomes
from test_case_proof_cli import proof_target
from test_contract import echo_skill, set_contract
from test_journey_kinds import RUBRIC_B, journey_kind, journeys, tasks
from test_multi_pass_proofs import Capture, plan_multi_pass as _plan
from test_run_search import MODEL, Search
from test_search_objective import TOKENS

pytestmark = pytest.mark.usefixtures("host_login", "cheap_record_writes")
Maker = Callable[..., Path]
Drafter = Callable[..., list[str]]
SYNTHETIC_SIGNOFF = {"human_review": "Synthetic reviewer checked the reference."}


def _sign_synthetic_draft(draft: Path) -> None:
    cases = cast(list[dict[str, object]], json.loads(draft.read_text()))
    write(draft, [case | SYNTHETIC_SIGNOFF for case in cases])


def _preview(target: Path, out: Path, capture: Capture) -> dict[str, object]:
    return mapping(_plan(target, out / DRAFT_NAME, capture)["preview"])


def test_reviewed_run_prices_and_scores_development_once_then_confirms_both_arms(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, capsys: Capture) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out)
    _sign_synthetic_draft(out / DRAFT_NAME)
    preview = _preview(target, out, capsys)
    review = str(preview["review_hash"])
    assert len(review) == 64
    assert mapping(preview["search"]) == {"status": "sized", "minimum_candidates": 6}
    seed = mapping(preview["development"])
    assert seed["trials"] == 12 and seed["holdout_cases"] == 0
    assert not (out / "run.json").exists()
    args = ["run", "--target", str(target), "--out", str(out), "--model", MODEL, "--reviewed-plan", review]
    assert main(args) == 1
    result = capsys.readouterr()
    assert "cases-unapproved" in result.err
    approval = mapping(loads_untrusted(result.out))
    assert mapping(approval["estimate"])["calls"] == seed["calls"]
    state = Search(target)
    state.score_of = lambda text, _split: 1.0 if "improved" in text else 0.0
    baseline = run(target, out, MODEL, live=True, factory=state.factory, review=(review, CaseProofs.review_hash),
                   approve_cases=str(approval["case_hash"]), approve_budget=int(str(seed["calls"])))
    assert mapping(baseline["passes"])["next"] == "repair-or-search-quality"
    assert state.holdout_calls == state.invokes == 0
    assert len(mapping(baseline["cases"])) == 6 and state.search_calls == 12
    assert set(mapping(read(out / "development.json")["cases"])) == set(mapping(baseline["cases"]))
    assert run(target, out, MODEL, factory=state.factory) == baseline
    with pytest.raises(Stop) as stopped:
        _ = run(target, out, MODEL, factory=state.factory, search=True)
    assert stopped.value.code == "budget-unapproved"
    estimate = mapping(stopped.value.data["estimate"])
    assert estimate == preview["estimate"]
    assert state.search_calls == 12 and state.holdout_calls == 0
    result_run = run(target, out, MODEL, live=True, factory=state.factory, search=True,
                     approve_budget=int(str(estimate["calls"])))
    assert result_run["phase"] == "complete"
    record = read(out / "run.json")
    assert record["objective"] == "quality"
    assert state.improved_validated > 0 and state.holdout_calls == 42
    assert Counter(row["arm"] for row in record_outcomes(record) if row["split"] == "holdout") == {
        "baseline": 18, "winner": 18, "replay": 6}
    assert mapping(record["gate"])["verdict"] == "promote"


def test_review_prices_a_short_search_before_any_baseline(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, capsys: Capture) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out)
    draft = out / DRAFT_NAME
    _sign_synthetic_draft(draft)
    preview = mapping(_plan(target, draft, capsys, "--repeats", "12")["preview"])
    decision = mapping(preview["search"])
    assert decision["status"] == "search-underpowered"
    assert decision["minimum_candidates"] == 6
    assert 0 < int(str(mapping(preview["estimate"])["expected_candidates"])) < 6
    assert preview["review_hash"] and mapping(preview["development"])["trials"] == 12
    cap = str(decision["smallest_approval"])
    retry = mapping(_plan(target, draft, capsys, "--repeats", "12", "--planning-call-cap", cap)["preview"])
    assert mapping(retry["search"])["status"] == "sized"
    assert int(str(mapping(retry["estimate"])["expected_candidates"])) >= 6
    blocked = mapping(_plan(target, draft, capsys, "--repeats", "100")["preview"])
    assert mapping(blocked["search"]) == {"status": "budget-unapproved", "minimum_candidates": 6,
                                           "smallest_approval": None}
    assert blocked["estimate"] is None and blocked["development"] == preview["development"]
    assert not (out / "run.json").exists()


def _reviewed_baseline(target: Path, out: Path, state: Search, preview: dict[str, object],
                       *, live: bool) -> dict[str, object]:
    review = str(preview["review_hash"]), CaseProofs.review_hash
    with pytest.raises(Stop) as approval:
        _ = run(target, out, MODEL, review=review, statistics=TOKENS, factory=state.factory)
    assert approval.value.code == "cases-unapproved"
    calls = int(str(mapping(approval.value.data["estimate"])["calls"]))
    return run(target, out, MODEL, live=live, review=review, statistics=TOKENS, factory=state.factory,
               approve_cases=str(approval.value.data["case_hash"]), approve_budget=calls)


@pytest.mark.ac("gh-808:AC-1")
@pytest.mark.ac("gh-808:AC-2")
@pytest.mark.ac("gh-808:AC-3")
@pytest.mark.parametrize("session_fault", [False, True])
@pytest.mark.parametrize(("arm", "repeat"), [("search", None), ("baseline", 1)])
def test_both_training_trials_decide_headroom_in_either_order(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver, capsys: Capture,
        arm: str, repeat: int | None, session_fault: bool) -> None:
    target, out, state, _, _ = start(
        tmp_path, make_target, write_draft, approvals, regression=lambda case: session_fault and str(case["id"]).endswith("-0"))
    _sign_synthetic_draft(out / DRAFT_NAME)
    with pytest.raises(Stop) as prepared:
        _ = _reviewed_baseline(target, out, state, _preview(target, out, capsys), live=False)
    assert prepared.value.code == "live-required"

    # Checkpoint the low scores in a known slot, independent of worker scheduling.
    session = Session(out, MODEL, "claude", state.factory, None, statistics=frozen_statistics(read(out / "run.json")))
    session.preflight()
    train = session.cases_for("train")
    state.case_score_of = lambda _text, _split, name: 0.0 if name.endswith("-0") else 11 / 12
    for case in train:
        state.extra = {"status": "activation-rejected"} if case.regression else {}
        score_seed_slots(session, [(case, arm, repeat)])
    session.provider.close()
    state.extra = {}
    state.case_score_of = lambda _text, split, _name: 1.0 if split == "train" else 0.5
    report = run(target, out, MODEL, live=True, factory=state.factory)
    record = read(out / "run.json")
    headroom = mapping(record["headroom"])
    assert read(out / "report.json") == report
    assert mapping(report["family_means"])["train"] == {case.family: pytest.approx(35 / 48) for case in train}
    assert mapping(report["saturated_families"])["train"] == []
    assert headroom["verdict"] == "ok"
    assert headroom["warnings"] == report["warnings"] == []
    assert headroom["unscorable"] == report["unscorable"] == []
    for case in train:
        family = mapping(mapping(headroom["families"])[case.family])
        assert family["cases"] == 2 and family["mean"] == pytest.approx(35 / 48)
        entry = mapping(mapping(headroom["cases"])[case.identifier])
        assert entry["mark"] is None and entry["scores"] == mapping(mapping(report["cases"])[case.identifier])["scores"]
        if case.regression:
            regression = mapping(mapping(headroom["reproduction"])[case.identifier])
            assert regression["scores"] == ([0, 1] if arm == "search" else [1, 0])
            assert regression["state"] == "partial" and regression["reproduces"] is False

    assert run(target, out, MODEL, factory=state.factory) == report
    for objective, code in (("quality", "budget-unapproved"), ("tokens", "tokens-not-ready")):
        with pytest.raises(Stop) as stopped:
            _ = run(target, out, MODEL, search=True, objective=objective, factory=state.factory)
        assert stopped.value.code == code
    assert "suspect-zero" not in capsys.readouterr().err
    assert read(out / "run.json")["headroom"] == headroom
    assert Counter((row["split"], row["arm"]) for row in record_outcomes(record)) == {
        ("train", "search"): 4, ("train", "baseline"): 4, ("validation", "search"): 4}
    assert state.search_calls == 12 and state.invokes == state.holdout_calls == 0


@pytest.mark.ac("gh-821:AC-3")
def test_reliability_does_not_pool_different_repeat_counts() -> None:
    with pytest.raises(ValueError, match="two trials"):
        _ = development_reliability({"one": ["pass"], "two": ["pass", "pass"]})


@pytest.mark.ac("gh-821:AC-1")
def test_equal_means_do_not_mean_equal_trial_counts(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, capsys: Capture) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out)
    _sign_synthetic_draft(out / DRAFT_NAME)
    state = Search(target)
    attempts: Counter[str] = Counter()

    def score(_text: str, split: str, name: str) -> float:
        with state.lock:
            attempts[name] += 1
            return float(attempts[name] == 1) if split == "train" else 0.5

    state.case_score_of = score
    result = _reviewed_baseline(target, out, state, _preview(target, out, capsys), live=True)
    cases = mapping(result["cases"])
    training = sum(mapping(row)["split"] == "train" for row in cases.values())
    assert 0 < training < len(cases)
    assert all(count == 2 for count in attempts.values())
    expected = {"trials_per_case": 2, "cases": len(cases), "passed_every_trial": 0, "incomplete_cases": 0,
                "trials": 2 * len(cases), "passed_trials": training, "failed_trials": 2 * len(cases) - training,
                "incomplete_trials": 0}
    assert result["development_reliability"] == read(out / "report.json")["development_reliability"] == expected
    assert "development_reliability" not in read(out / "run.json")
    assert run(target, out, MODEL, factory=state.factory) == result
    assert state.search_calls == 2 * len(cases) and state.invokes == state.holdout_calls == 0


@pytest.mark.ac("gh-821:AC-3")
def test_reviewed_run_will_not_pay_twice_for_an_unresolved_attempt(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, capsys: Capture) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out)
    _sign_synthetic_draft(out / DRAFT_NAME)
    state = Search(target)
    state.evaluate_fault = lambda number: RuntimeError("lost response") if number == 1 else None
    with pytest.raises(CodedError) as first:
        _ = _reviewed_baseline(target, out, state, _preview(target, out, capsys), live=True)
    assert first.value.code == "baseline-faulted"
    assert not (out / "report.json").exists()
    assert state.search_calls == 12
    with pytest.raises(CodedError) as resumed:
        _ = run(target, out, MODEL, live=True, factory=state.factory)
    assert resumed.value.code == "development-unresolved"
    assert state.search_calls == 12 and state.holdout_calls == 0


USAGE = {"input_tokens": 100, "output_tokens": 15, "cached_input_tokens": 80}


@pytest.mark.parametrize(("quality", "usage", "step"), [
    (0.0, USAGE, "repair-or-search-quality"), (1.0, {}, "check-task-usage"), (1.0, USAGE, "review-offload"),
])
def test_tokens_need_quality_and_usage_and_a_separate_budget(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, capsys: Capture,
        quality: float, usage: dict[str, int], step: str) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out)
    _sign_synthetic_draft(out / DRAFT_NAME)
    state = Search(target)
    state.score_of = lambda _text, _split: quality
    state.extra = {"task_usage": usage, "usage": {"input_tokens": 500, "output_tokens": 50, "cached_input_tokens": 50}}
    baseline = _reviewed_baseline(target, out, state, _preview(target, out, capsys), live=True)
    passes = mapping(baseline["passes"])
    assert passes["next"] == step
    assert all(pair == ([35, 35] if usage else [None, None]) for pair in mapping(passes["task_tokens"]).values())
    with pytest.raises(ValueError, match="separate"):
        _ = run(target, out, MODEL, search=True, factory=state.factory, objective="quality-then-tokens")
    with pytest.raises(CodedError) as stale:
        _ = run(target, out, MODEL, factory=state.factory, review=("another", CaseProofs.review_hash))
    assert stale.value.code == "run-config-differs"
    with pytest.raises(Stop) as stopped:
        _ = run(target, out, MODEL, search=True, factory=state.factory, objective="tokens")
    assert state.search_calls == 12 and state.holdout_calls == state.invokes == 0
    if step != "review-offload":
        assert stopped.value.code == "tokens-not-ready"
        return
    assert stopped.value.code == "budget-unapproved"
    with pytest.raises(Stop) as saturated:
        _ = run(target, out, MODEL, search=True, factory=state.factory)
    assert saturated.value.code == "cases-too-easy"
    budget = int(str(mapping(stopped.value.data["estimate"])["calls"]))
    _ = run(target, out, MODEL, search=True, live=True, factory=state.factory, objective="tokens", approve_budget=budget)
    gate = mapping(read(out / "run.json")["gate"])
    assert gate["baseline_skipped"] == "no-challenger" and gate["verdict"] == "inconclusive"
    assert state.invokes > 0 and state.holdout_calls == 0


@pytest.mark.ac("gh-818:AC-4")
def test_two_judged_zeroes_stop_token_search_without_provider_calls(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, capsys: Capture) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    set_contract(target, kinds={"echo": {"grader": "judge", "rubric": "Grade the answer."}})
    _ = write_draft(out)
    _sign_synthetic_draft(out / DRAFT_NAME)
    state = Search(target)
    state.score_of = lambda _text, _split: 0.0
    state.extra = {"scores": {"judge": 0}, "criteria": {"answer": {"level": 1}}, "task_usage": USAGE}
    baseline = _reviewed_baseline(target, out, state, _preview(target, out, capsys), live=True)
    assert "human_review" not in (out / "cases.json").read_text()
    assert state.search_calls == 12 and state.holdout_calls == state.invokes == 0
    cases = mapping(baseline["cases"])
    assert cases and all(mapping(row)["scores"] == [0, 0] for row in cases.values())
    trials = mapping(mapping(baseline["passes"])["trials"])
    assert trials.keys() == cases.keys() and all(pair == ["fail", "fail"] for pair in trials.values())

    search = Search(target)
    with pytest.raises(Stop) as stopped:
        _ = run(target, out, MODEL, live=True, search=True, objective="tokens", factory=search.factory)
    assert stopped.value.code == "tokens-not-ready"
    assert search.search_calls == search.invokes == search.holdout_calls == 0


def _receipt_proof(target: Path) -> dict[str, str]:
    script = ("import json, pathlib\n"
              "event = json.loads(pathlib.Path('trace/events.jsonl').read_text())\n"
              "print(json.dumps({'score': int(event['received'])}))")
    set_contract(target, kinds={"task": {"grader": "exact-json"}, "journey": journey_kind(script, RUBRIC_B)})
    proof = {side: f"evals/proofs/receipt/{side}" for side in ("pass", "fail")}
    for side, folder in proof.items():
        (target / folder / "trace").mkdir(parents=True)
        (target / folder / "output").mkdir()
        _ = (target / folder / "trace/events.jsonl").write_text(json.dumps({"received": side == "pass"}))
    return proof


@pytest.mark.ac("gh-821:AC-2")
def test_review_checks_journeys_alongside_tasks_and_blocks_unobserved_handoffs(
        tmp_path: Path, capsys: Capture) -> None:
    target, out = echo_skill(tmp_path), tmp_path / "run"
    out.mkdir(mode=0o700)
    proof = _receipt_proof(target)
    chain = journeys("journey", "j", families=6)
    draft = out / DRAFT_NAME
    signed_tasks = [case | SYNTHETIC_SIGNOFF for case in tasks(6)]
    write(draft, signed_tasks + chain)
    missing = _plan(target, draft, capsys, success=False)
    assert "case-proof-missing" in str(missing) and "review_hash" not in mapping(missing["preview"])
    task_only = mapping(_plan(target, draft, capsys, "--kind", "task")["preview"])
    assert task_only["control_cases"] == 0 and task_only["manual_cases"] == 12 and "review_hash" in task_only
    for case in chain:
        case["proof"] = proof
    write(draft, signed_tasks + chain)
    unsigned = _plan(target, draft, capsys, success=False)
    assert "case-human-review-missing" in str(unsigned) and "review_hash" not in mapping(unsigned["preview"])
    _sign_synthetic_draft(draft)
    preview = _preview(target, out, capsys)
    assert preview["control_cases"] == 12 and preview["manual_cases"] == 24
    state = Search(target)
    state.score_of = lambda _text, _split: 1.0
    state.extra = {"scores": {"command": 1, "judge": 1.0}, "criteria": {"must-0": {"level": 4}},
                   "task_usage": USAGE, "decision_counts": {"unknown": 1}}
    baseline = _reviewed_baseline(target, out, state, preview, live=True)
    passes = mapping(baseline["passes"])
    assert passes["next"] == "check-evidence"
    trials = mapping(passes["trials"])
    assert any(name.startswith("j") for name in trials) and any(name.startswith("t") for name in trials)
    assert all(pair == (["unknown"] * 2 if name.startswith("j") else ["pass"] * 2) for name, pair in trials.items())
    unknown = sum(name.startswith("j") for name in trials)
    passed = len(trials) - unknown
    assert baseline["development_reliability"] == {
        "trials_per_case": 2, "cases": len(trials), "passed_every_trial": passed, "incomplete_cases": unknown,
        "trials": 2 * len(trials), "passed_trials": 2 * passed, "failed_trials": 0, "incomplete_trials": 2 * unknown}
    with pytest.raises(Stop) as blocked:
        _ = run(target, out, MODEL, search=True, objective="tokens", factory=state.factory)
    assert blocked.value.code == "development-incomplete"
    assert state.holdout_calls == state.invokes == 0


@pytest.mark.parametrize(("outcome", "verdict"), [
    ({"status": "activation-rejected", "loaded": False, "scores": {}}, "fail"),
    ({"status": "gate-failed", "gate_fault": "timeout", "scores": {"command": 0}}, "unknown"),
])
def test_reviewed_history_distinguishes_a_failed_load_from_a_grader_fault(
        tmp_path: Path, capsys: Capture, outcome: dict[str, object], verdict: str) -> None:
    target, out = echo_skill(tmp_path), tmp_path / "run"
    out.mkdir(mode=0o700)
    proof = _receipt_proof(target)
    draft = out / DRAFT_NAME
    required = {"must": ["Show a short plan."], "criteria": [
        {"id": "plan", "text": "THE agent SHALL show a short plan.", "must": True}]}
    chain = [case | {"proof": proof, "expected": required} for case in journeys("journey", "j", families=6)]
    write(draft, tasks(6) + chain)
    _sign_synthetic_draft(draft)
    state = Search(target)
    state.extra = outcome | {"score": 0.0}
    baseline = _reviewed_baseline(target, out, state, _preview(target, out, capsys), live=True)
    trials = mapping(mapping(baseline["passes"])["trials"])
    assert trials and all(pair == [verdict, verdict] for pair in trials.values())

    assert main(["test", "--target", str(target), "--draft", str(draft), "--kind", "journey",
                 "--baseline", str(out)]) == 0
    result = mapping(loads_untrusted(capsys.readouterr().out))
    rows = mapping(result["cases"])
    assert rows and rows.keys() == {name for name in trials if name.startswith("j")}
    assert result["live_calls"] == state.holdout_calls == 0
    for row in rows.values():
        history = mapping(mapping(row)["baseline"])
        assert history["previous_journey_scores"] == [
            {"conformance": verdict, "required_levels": {"plan": None}, "required_progress": None, "strict_score": 0.0}
        ] * 2


def test_plan_needs_a_draft_before_it_can_review_cases(tmp_path: Path, capsys: Capture) -> None:
    target, _ = proof_target(tmp_path)
    code = main(["plan", "--multi-pass", "--target", str(target)])
    result = capsys.readouterr()
    assert code == 1
    assert "--draft" in result.err + result.out and "review_hash" not in result.out


def test_invalid_task_output_is_a_failed_trial_not_an_infrastructure_fault(tmp_path: Path) -> None:
    contract = Search(echo_skill(tmp_path)).contract
    case = Case("echo", "f", "train", "Echo.", {}, {}, "skill", True, kind="echo")
    report = development_pass(contract, [case], {"echo": [{"score": 1}, {"score": 0, "status": "invalid-answer"}]},
                              saving=None)
    assert report["trials"] == {"echo": ["pass", "fail"]}
    assert report["next"] == "repair-or-search-quality"


@pytest.mark.parametrize(("second", "verdict"), [
    ({"scores": {"command": 0}, "status": "gate-failed"}, "fail"),
    ({"scores": {"command": 0}, "gate_fault": "timeout"}, "unknown"),
    ({"scores": {}}, "unknown"),
    ({"scores": {"command": 0.5}}, "fail"),
    ({"criteria": {}}, "unknown"),
    ({"score": 0.9}, "unknown"),
    ({"scores": {"command": 1, "judge": True}}, "unknown"),
    ({"score": True}, "unknown"),
    ({"decision_counts": {"fail": 1}}, "fail"),
    ({"criteria": {"scope": {"level": 3}}, "scores": {"command": 1, "judge": 2 / 3}, "score": 2 / 3}, "fail"),
    ({}, "pass"),
])
def test_hybrid_uses_required_grades_and_receipts_on_each_attempt(
        tmp_path: Path, second: dict[str, object], verdict: str) -> None:
    target, _ = proof_target(tmp_path)
    contract = Search(target).contract
    expected = {"criteria": [{"id": "scope", "text": "THE answer SHALL show the scope.", "must": True}]}
    case = Case("rewrite", "f", "validation", "Rewrite.", {}, expected, "skill", True, kind="rewrite")
    good: dict[str, object] = {"score": 1, "criteria": {"scope": {"level": 4}}, "scores": {"command": 1, "judge": 1}}
    report = development_pass(contract, [case], {"rewrite": [good, good | second]}, saving=None)
    assert report["trials"] == {"rewrite": ["pass", verdict]}
    if verdict == "pass":
        assert report["next"] == "development-complete"


@pytest.mark.parametrize(("families", "seconds", "fits"), [(55, None, False), (10, "600", False), (6, "600", True)])
def test_review_checks_development_budget_before_search(tmp_path: Path, make_target: Maker, write_draft: Drafter,
                                                      capsys: Capture, families: int, seconds: str | None,
                                                      fits: bool) -> None:
    if seconds is None:
        target, out = make_target(tmp_path), tmp_path / "run"
        _ = write_draft(out, families=families)
        draft = out / DRAFT_NAME
        _sign_synthetic_draft(draft)
        args: tuple[str, ...] = ()
    else:
        target, draft = proof_target(tmp_path)
        (target / "evals/evals.json").unlink()
        cases = tasks(families)
        for case in cases:
            case["proof"] = {"pass": "evals/proofs/a-0/pass", "fail": "evals/proofs/a-0/fail"}
        write(draft, cases)
        args = ("--sandbox-seconds", seconds, "--repeats", "100")
    report = _plan(target, draft, capsys, *args, success=fits)
    preview = mapping(report["preview"])
    assert ("review_hash" in preview) is fits
    assert preview["estimate"] is None
    development = mapping(preview["development"])
    limits = mapping(preview["inputs"])
    assert (int(str(development["calls"])) > int(str(limits["effective_ceiling_calls"]))) is (seconds is None)
    assert (int(str(development["seconds"])) > int(str(limits["effective_ceiling_seconds"]))) is (
        seconds is not None and not fits)
    if not fits:
        assert "budget-unapproved" in str(report["findings"])


@pytest.mark.parametrize(("cap", "error"), [(None, "budget-unapproved"), ("400", None), ("1001", "budget-cap-exceeded")])
def test_review_sizes_development_without_the_holdout_journey(
        tmp_path: Path, capsys: Capture, cap: str | None, error: str | None) -> None:
    target = echo_skill(tmp_path)
    proof = _receipt_proof(target)
    journey = journeys("journey", "j", families=1, size=1)[0] | {"family": "t2", "proof": proof}
    draft = tmp_path / DRAFT_NAME
    write(draft, tasks(75) + [journey])
    _sign_synthetic_draft(draft)
    args = () if cap is None else ("--planning-call-cap", cap)
    report = _plan(target, draft, capsys, "--edit", "prose", *args, success=error is None)
    preview = mapping(report["preview"])
    assert ("review_hash" in preview) is (error is None)
    assert mapping(preview["inputs"])["effective_ceiling_calls"] == 1000
    if error is not None:
        assert mapping(preview["unavailable"])["estimate"] == error
    else:
        assert mapping(preview["development"])["calls"] == 294
        assert mapping(preview["estimate"])["calls"] == 1000
