"""A quality-then-tokens run switches from its quality phase to its token phase and scores tokens afterwards."""
# pyright: reportPrivateUsage=false, reportAny=false, reportExplicitAny=false
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

from skillz_experiments.evaluation import task_tokens
from claude_run import run
from skillz_experiments.run import _session
from fake_provider import search_approval
from test_run_search import MODEL, Search
from test_search_objective import TOKENS, _record

pytestmark = pytest.mark.usefixtures("host_login", "cheap_record_writes")

Maker = Callable[..., Path]
Drafter = Callable[..., list[str]]
Approver = Callable[..., tuple[str, int]]


@pytest.mark.ac("skillz-quality-then-tokens:AC-4")
@pytest.mark.ac("skillz-quality-then-tokens:AC-13")
def test_a_quality_phase_that_stalls_switches_and_the_token_phase_feedback_carries_the_token_score(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out, families=6, per_family=2)
    case_hash, calls = approvals(target, out, statistics=TOKENS)
    state = Search(target)
    state.extra = {"usage": {"input_tokens": 1000, "cached_input_tokens": 0, "output_tokens": 0}}
    baseline = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls,
                   factory=state.factory, statistics=TOKENS)
    assert baseline["search"] == "not-run"
    phases: list[str] = []
    token_feedback: list[dict[str, object]] = []
    real = _session.pareto_search  # pyright: ignore[reportPrivateLocalImportUsage]

    def spy(*args: Any, **kwargs: Any) -> Any:
        evaluate = cast(Callable[[dict[str, str], object], tuple[float, dict[str, object]]], args[4])
        phased = kwargs["phases"]

        def recording(components: dict[str, str], example: object) -> tuple[float, dict[str, object]]:
            result = evaluate(components, example)
            phases.append(phased.current)
            if phased.current == "tokens":
                token_feedback.append(result[1])
            return result
        return real(args[0], args[1], args[2], args[3], recording, args[5], **kwargs)

    monkeypatch.setattr(_session, "pareto_search", spy)
    result = run(target, out, MODEL, live=True, search=True, approve_budget=search_approval(target, out, MODEL),
                 factory=state.factory)
    record = _record(out)
    entries = cast(list[dict[str, Any]], record["search_phases"])
    assert result["phase"] == "complete" and [entry["phase"] for entry in entries] == ["quality", "tokens"]
    assert entries[1]["switch_reason"] in ("stall", "idle", "half-allowance")
    searched = [item for item in cast(list[dict[str, Any]], record["outcomes"]) if item.get("arm") == "search"]
    assert len(searched) > entries[1]["began"]
    assert "quality" in phases and "tokens" in phases and token_feedback
    assert any("neg_tokens_if_held" in cast(dict[str, object], item.get("scores", {})) for item in token_feedback)


@pytest.mark.ac("skillz-quality-then-tokens:AC-4")
def test_a_resumed_token_phase_starts_gepa_from_the_admitted_quality_parent(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch) -> None:
    from skillz_experiments._cases import CodedError
    from skillz_experiments.run._phase_record import PhaseRecord

    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out, families=12, per_family=2)
    case_hash, calls = approvals(target, out, statistics=TOKENS)
    state = Search(target)
    state.extra = {"usage": {"input_tokens": 1000, "cached_input_tokens": 0, "output_tokens": 0}}
    state.score_of = lambda text, _split: 0.9 if "improved" in text else 0.2
    _ = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls,
            factory=state.factory, statistics=TOKENS)
    state.extra = {"usage": {"input_tokens": 800, "cached_input_tokens": 0, "output_tokens": 0}}
    approval = search_approval(target, out, MODEL)
    real_switch = PhaseRecord.switch

    def interrupt(self: PhaseRecord, reason: str) -> None:
        real_switch(self, reason)
        raise CodedError("interrupted", "after the recorded phase switch")

    with monkeypatch.context() as patch:
        patch.setattr(PhaseRecord, "switch", interrupt)
        with pytest.raises(CodedError, match="after the recorded phase switch"):
            _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
    interrupted = _record(out)
    kept = cast(dict[str, Any], interrupted["best_validated"])
    assert cast(list[dict[str, Any]], interrupted["search_phases"])[-1]["phase"] == "tokens"
    assert "improved" in cast(dict[str, str], kept["files"])["SKILL.md"]
    state.extra = {"usage": {"input_tokens": 500, "cached_input_tokens": 0, "output_tokens": 0}}
    starts: list[dict[str, str]] = []
    feedback: list[dict[str, object]] = []
    real_search = _session.pareto_search  # pyright: ignore[reportPrivateLocalImportUsage]

    def capture(seed: dict[str, str], *args: Any, **kwargs: Any) -> Any:
        starts.append(seed)
        evaluate = cast(Callable[[dict[str, str], object], tuple[float, dict[str, object]]], args[3])

        def recording(components: dict[str, str], example: object) -> tuple[float, dict[str, object]]:
            result = evaluate(components, example)
            feedback.append(result[1])
            return result

        return real_search(seed, args[0], args[1], args[2], recording, args[4], **kwargs)

    monkeypatch.setattr(_session, "pareto_search", capture)
    prompts_before = len(state.prompts)
    _ = run(target, out, MODEL, live=True, factory=state.factory)
    assert starts and starts[0] == kept["files"]
    parents = [cast(dict[str, Any], json.loads(prompt.rsplit("\n", 1)[1]))["candidate"]
               for prompt in state.prompts[prompts_before:]]
    assert parents and parents[0] == kept["files"]
    historical = cast(list[dict[str, Any]], interrupted["outcomes"])
    original = [item for item in historical if item.get("arm") == "baseline"
                and item.get("candidate_hash") == interrupted["seed_hash"]]
    parent = [item for item in historical if item.get("arm") == "search"
              and item.get("search_candidate") == kept["identity"]]
    cases = {item["case_id"] for item in original} & {item["case_id"] for item in parent}
    resumed = [item for item in feedback if item.get("case_id") in cases and item.get("task_tokens") == 500]
    assert resumed
    case_id = resumed[0]["case_id"]
    assert {task_tokens(item) for item in original if item["case_id"] == case_id} == {1000}
    assert {task_tokens(item) for item in parent if item["case_id"] == case_id} == {800}
    assert {cast(dict[str, Any], item["scores"])["neg_tokens_if_held"] for item in resumed} == {-0.5}
    completed = _record(out)
    assert completed["seed_hash"] == interrupted["seed_hash"]
    assert cast(dict[str, Any], completed["best_validated"])["identity"] != completed["seed_hash"]
    baseline_holdout = [item for item in cast(list[dict[str, Any]], completed["outcomes"])
                        if item.get("arm") == "baseline" and item.get("split") == "holdout"]
    winner_holdout = [item for item in cast(list[dict[str, Any]], completed["outcomes"])
                      if item.get("arm") == "winner" and item.get("split") == "holdout"]
    assert baseline_holdout and {item["candidate_hash"] for item in baseline_holdout} == {completed["seed_hash"]}
    assert {item["score"] for item in baseline_holdout} == {0.2}
    assert winner_holdout and {item["candidate_hash"] for item in winner_holdout} == {
        cast(dict[str, Any], completed["best_validated"])["identity"]}
    assert {item["score"] for item in winner_holdout} == {0.9}
    assert completed["calls"] <= cast(dict[str, Any], completed["budget"])["maximum"]


@pytest.mark.ac("skillz-quality-then-tokens:AC-4")
def test_a_quality_resume_switches_after_half_the_new_live_share_not_replay(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch) -> None:
    from skillz_experiments._cases import CodedError
    from skillz_experiments.run._phase_record import PhaseRecord
    from skillz_experiments.run._plan import VALIDATION_REPEATS
    from skillz_experiments.search import overshoot
    from test_run_search import _allowance, _validation

    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out, families=12, per_family=2)
    case_hash, calls = approvals(target, out, statistics=TOKENS)
    state = Search(target)
    state.extra = {"usage": {"input_tokens": 1000, "cached_input_tokens": 0, "output_tokens": 0}}
    state.score_of = lambda text, _split: min(0.95, 0.3 + 0.03 * int(text.split()[1])) if "improved" in text else 0.2
    _ = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls,
            factory=state.factory, statistics=TOKENS)
    approval = search_approval(target, out, MODEL)
    state.abort_after_improved = 1
    with pytest.raises(CodedError, match="the process stopped"):
        _ = run(target, out, MODEL, live=True, search=True, approve_budget=approval, factory=state.factory)
    interrupted = _record(out)
    reused = sum(item.get("arm") == "search" and item.get("split") in ("train", "validation")
                 for item in cast(list[dict[str, Any]], interrupted["outcomes"]))
    assert reused > 0 and cast(list[dict[str, Any]], interrupted["search_phases"])[-1]["phase"] == "quality"
    before = state.search_calls
    switches: list[tuple[str, int]] = []
    real_switch = PhaseRecord.switch

    def observe_switch(self: PhaseRecord, reason: str) -> None:
        switches.append((reason, state.search_calls - before))
        real_switch(self, reason)

    with monkeypatch.context() as patch:
        patch.setattr(PhaseRecord, "switch", observe_switch)
        _ = run(target, out, MODEL, live=True, factory=state.factory)
    assert switches
    reason, live = switches[0]
    capacity = _allowance(out) - reused
    margin = overshoot(VALIDATION_REPEATS * len(_validation(out)))
    assert reason == "half-allowance"
    assert 2 * live >= capacity and 2 * max(0, live - margin) <= capacity
    assert live < capacity


@pytest.mark.ac("skillz-quality-then-tokens:AC-4")
def test_subset_reserves_finalists_and_still_evaluates_a_token_phase_proposal(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch) -> None:
    from skillz_experiments.run._plan import VALIDATION_REPEATS
    from skillz_experiments.search import overshoot
    from test_run_search import _allowance, _validation

    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out, families=15, per_family=2)
    case_hash, calls = approvals(target, out, statistics=TOKENS)
    state = Search(target)
    state.extra = {"usage": {"input_tokens": 1000, "cached_input_tokens": 0, "output_tokens": 0}}
    state.score_of = lambda text, _split: (0.1 if int(text.split()[1]) <= 5 else 0.9) if "improved" in text else 0.2
    _ = run(target, out, MODEL, live=True, approve_cases=case_hash, approve_budget=calls,
            factory=state.factory, statistics=TOKENS, val_policy="subset")
    initial_search = sum(item.get("arm") == "search" and item.get("split") in ("train", "validation")
                         for item in cast(list[dict[str, Any]], _record(out)["outcomes"]))
    search_end: list[int] = []
    real_search = _session.pareto_search  # pyright: ignore[reportPrivateLocalImportUsage]

    def record_search_end(*args: Any, **kwargs: Any) -> Any:
        result = real_search(*args, **kwargs)
        search_end.append(len(cast(list[dict[str, Any]], _record(out)["outcomes"])))
        return result

    monkeypatch.setattr(_session, "pareto_search", record_search_end)
    result = run(target, out, MODEL, live=True, search=True,
                 approve_budget=search_approval(target, out, MODEL), factory=state.factory)
    record = _record(out)
    phases = cast(list[dict[str, Any]], record["search_phases"])
    assert result["phase"] == "complete" and [entry["phase"] for entry in phases] == ["quality", "tokens"]
    assert phases[1]["switch_reason"] == "half-allowance"
    outcomes = cast(list[dict[str, Any]], record["outcomes"])
    before_switch = outcomes[:phases[1]["began"]]
    after_switch = outcomes[phases[1]["began"]:]
    live = sum(item.get("arm") == "search" and item.get("split") in ("train", "validation") for item in before_switch) - initial_search
    proposed = {item["proposed"] for item in before_switch if item.get("split") == "reflection" and "proposed" in item}
    validation_count = len(_validation(out))
    reserved = len(proposed) * VALIDATION_REPEATS * (validation_count // 2)
    capacity = _allowance(out) - initial_search - reserved - overshoot(VALIDATION_REPEATS * validation_count)
    assert proposed and 2 * live >= capacity and 2 * live <= capacity + 2 * overshoot(VALIDATION_REPEATS * validation_count)
    assert live < capacity
    assert any(item.get("arm") == "search" and item.get("split") == "reflection" for item in after_switch)
    assert any(item.get("arm") == "search" and item.get("split") == "train" for item in after_switch)
    assert search_end and search_end[0] < len(outcomes)
    completed = {item["search_candidate"] for item in outcomes[search_end[0]:]
                 if item.get("arm") == "search" and item.get("split") == "validation"}
    expected_slots = {(case, repeat) for case in _validation(out) for repeat in range(VALIDATION_REPEATS)}
    assert any({(item["case_id"], item["repeat"]) for item in outcomes
                if item.get("search_candidate") == candidate and item.get("split") == "validation"} == expected_slots
               for candidate in completed & proposed)
    assert cast(dict[str, Any], record["search"])["subset_search_done"] is True
    assert record["calls"] <= cast(dict[str, Any], record["budget"])["maximum"]
