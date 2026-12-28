"""Disclose and approve the default token phase before spending."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from default_token_support import count_field as _count, read_record as _record, usage as _usage
from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, mapping
from skillz_experiments._records import read
from claude_run import run
from skillz_experiments.run import Stop

from _budget_cap_runs import start
from test_run_search import MODEL, Provider, Search
from test_search_objective import Approver, Drafter, Maker

pytestmark = pytest.mark.usefixtures("host_login")


@pytest.mark.ac("gh-875:AC-1")
def test_measured_new_search_discloses_token_phase_before_spending(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out, families=6, per_family=2)
    case_hash, calls = approvals(target, out)
    state = Search(target)
    state.extra = {"usage": {"input_tokens": 100, "cached_input_tokens": 0, "output_tokens": 0}}
    before = state.invokes
    with pytest.raises(Stop) as asked:
        _ = run(target, out, MODEL, search=True, live=True, approve_cases=case_hash, approve_budget=calls,
                factory=state.factory, history=False)
    assert asked.value.code == "budget-unapproved"
    assert asked.value.data["objective"] == "quality-then-tokens"
    assert state.invokes == before

    policy = mapping(asked.value.data["default_token_phase"])
    assert (policy.get("status"), policy.get("min_token_saving"), policy.get("max_quality_loss")) == ("planned", 0.03, 0.01)
    assert _record(out)["plan_mode"] == "baseline"
    paid_for_baseline = (state.search_calls, state.holdout_calls, state.invokes)
    with pytest.raises(Stop) as declined:
        _ = run(target, out, MODEL, search=True, live=True, approve_budget=1, factory=state.factory)
    assert declined.value.code == "budget-unapproved"
    assert (state.search_calls, state.holdout_calls, state.invokes) == paid_for_baseline


@pytest.mark.ac("gh-875:AC-2")
@pytest.mark.parametrize(("mode", "reason"), [("missing", "lacks complete"), ("partial", "lacks complete"),
                                            ("tiny", "too small"), ("explicit", None), ("null", None),
                                            ("historical", None)])
def test_unqualified_search_keeps_quality(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch, mode: str, reason: str | None) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    if mode == "null":
        path = target / "evals/autoimprove.json"
        _ = path.write_text(json.dumps(read(path) | {"statistics": {"min_token_saving": None}}))
    _ = write_draft(out, families=6, per_family=2)
    case_hash, calls = approvals(target, out)
    state = Search(target)
    evaluate = Provider.evaluate

    def measure(self: Provider, candidate: Candidate, case: Case, *, holdout: bool = False,
                checks: object = None) -> dict[str, object]:
        result = evaluate(self, candidate, case, holdout=holdout, checks=checks)
        if mode != "missing" and not (mode == "partial" and case.split == "validation"):
            result["usage"] = _usage(50_000 if mode == "tiny" else 100)
        return result

    monkeypatch.setattr(Provider, "evaluate", measure)
    _ = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    if mode == "historical":
        record = _record(out)
        _ = record.pop("auto_tokens_eligible")
        _ = (out / "run.json").write_text(json.dumps(record))
    before = (state.search_calls, state.holdout_calls, state.invokes)
    with pytest.raises(Stop) as asked:
        _ = run(target, out, MODEL, search=True, objective="quality" if mode == "explicit" else None)
    assert asked.value.code == "budget-unapproved"
    assert asked.value.data["objective"] == "quality"
    if reason is None:
        assert "default_token_phase" not in asked.value.data
    else:
        policy = mapping(asked.value.data["default_token_phase"])
        assert policy.get("status") == "skipped" and reason in str(policy.get("reason"))
    assert (state.search_calls, state.holdout_calls, state.invokes) == before


@pytest.mark.ac("gh-875:AC-2")
def test_underpowered_default_cannot_start_search(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out, families=12, per_family=2)
    case_hash, calls = approvals(target, out)
    state = Search(target)
    state.extra = {"usage": _usage(100)}
    _ = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    before = (state.search_calls, state.holdout_calls, state.invokes)
    with pytest.raises(Stop) as asked:
        _ = run(target, out, MODEL, search=True)
    assert asked.value.code == "search-underpowered"
    policy = mapping(asked.value.data["default_token_phase"])
    assert policy.get("status") == "skipped"
    assert "budget" in str(policy.get("reason"))
    assert _record(out)["plan_mode"] == "baseline"
    assert (state.search_calls, state.holdout_calls, state.invokes) == before


@pytest.mark.ac("gh-875:AC-5")
@pytest.mark.parametrize("code", ["budget-unapproved", "search-underpowered"])
def test_larger_retry_discloses_the_policy_it_executes(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver, code: str) -> None:
    target, out, _ = start(tmp_path, make_target, write_draft, large=True)
    case_hash, calls = approvals(target, out)
    state = Search(target)
    state.extra = {"usage": _usage(100)}
    _ = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls, factory=state.factory)
    state.score_of = lambda skill, _split: 0.8 if "improved" in skill else 0.4
    before = (state.search_calls, state.holdout_calls, state.invokes)
    with pytest.raises(Stop) as asked:
        _ = run(target, out, MODEL, search=True, repeats=3)
    larger = asked.value.data["smallest_approval"]
    assert isinstance(larger, int)
    if code == "search-underpowered":
        with pytest.raises(Stop) as asked:
            _ = run(target, out, MODEL, search=True, approve_budget=larger - 1, repeats=3)
    assert asked.value.code == code
    assert (state.search_calls, state.holdout_calls, state.invokes) == before
    retry = mapping(asked.value.data["retry"])
    assert retry["objective"] == "quality-then-tokens" and retry["approve_budget"] == larger and retry["repeats"] == 3
    policy = mapping(retry["default_token_phase"])
    assert policy["status"] == "planned" and "shared" in str(policy["budget"])
    assert (policy["min_token_saving"], policy["max_quality_loss"]) == (0.03, 0.01)
    assert policy["observed_loss_allowed"] is False
    with pytest.raises(Stop) as impossible:
        _ = run(target, out, MODEL, search=True, repeats=1000)
    assert impossible.value.data.get("smallest_approval") is None and "retry" not in impossible.value.data
    assert (state.search_calls, state.holdout_calls, state.invokes) == before
    _ = run(target, out, MODEL, live=True, search=True, approve_budget=larger, factory=state.factory, repeats=3)
    record = _record(out)
    assert mapping(record["estimate"])["default_token_phase"] == policy
    assert record["objective"] == retry["objective"]
    budget = mapping(record["budget"])
    assert 0 < _count(record, "calls") - _count(budget, "prior_calls") <= _count(budget, "maximum") <= larger
    assert state.proposals > 0 and state.search_calls > before[0]
