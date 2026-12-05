"""The quality-then-tokens objective: the default, the objective score, and the recorded phases."""
# pyright: reportPrivateUsage=false, reportAny=false, reportExplicitAny=false
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

from skillz_experiments._cases import CodedError
from skillz_experiments.gate import Statistics
from skillz_experiments.run import run
from skillz_experiments.run._phase_record import PhaseRecord
from skillz_experiments.run._state import RunState
from skillz_experiments.run._token_objective import OBJECTIVE, SCORES_KEY, neg_tokens_if_held, prompt_feedback
from skillz_experiments.search._phases import perfect_minibatch, switch_reason
from fake_provider import search_approval
from test_run_search import MODEL
from test_search_objective import TOKENS, _engine_starts, _measured, _record, _stop
from test_token_feedback import _used
from test_validation_repeats import _arm, _row
from test_validation_repeats_press import FakeState, _candidate, _phase

Maker = Callable[..., Path]
Drafter = Callable[..., list[str]]
Approver = Callable[..., tuple[str, int]]
RULE = Statistics(min_token_saving=0.1, max_quality_loss=0.05)
CHILD = _candidate("child").identity


def _child(case: str, score: float, tokens: int | None) -> list[dict[str, object]]:
    return [_used(_row(CHILD, case, score, repeat), tokens) for repeat in (0, 1)]


def _feedback(rows: list[dict[str, object]], *, example: str = "v0", objective: str | None = "quality-then-tokens",
              cases: tuple[str, ...] = ("v0",), admit: object = None) -> dict[str, Any]:
    """Return the feedback of the child on `example`. The child rows in `rows` come from the record, not live runs."""
    state = FakeState(rows, {(name, repeat): 1.0 for name in cases for repeat in (0, 1)}, cases=cases)
    state.statistics = RULE
    if objective is not None:
        state.record["objective"] = objective
    phase = _phase(state, _candidate("child"))
    if admit is not None:
        vars(phase)["_admit"] = admit
    _ = phase.recorded_for_reuse()
    _, feedback = phase.evaluate_example({"SKILL.md": "child"}, example)
    assert state.live == []
    return feedback


@pytest.mark.parametrize(("score", "tokens", "expected"), [
    (1.0, 500, -0.5), (1.0, 1000, -1.0), (1.0, 3000, -2.0), (0.5, 100, -4.0), (1.0, None, -4.0)])
@pytest.mark.ac("skillz-quality-then-tokens:AC-6")
def test_a_held_case_scores_its_capped_token_ratio_and_any_other_outcome_scores_the_penalty(
        score: float, tokens: int | None, expected: float) -> None:
    seed = _arm("seed", [1.0, 1.0], tokens=[1000], cases=["v0"])
    feedback = _feedback([*seed, *_child("v0", score, tokens)])
    assert feedback["scores"] == {OBJECTIVE: expected}


@pytest.mark.ac("skillz-quality-then-tokens:AC-6")
def test_the_penalty_counts_the_cases_with_a_known_seed_count_and_a_case_without_one_reports_nothing() -> None:
    known = _arm("seed", [1.0, 1.0], tokens=[1000], cases=["v0"])
    unknown = _arm("seed", [1.0, 1.0], cases=["v1"])
    rows = [*known, *unknown, *_child("v0", 0.5, 100), *_child("v1", 1.0, 100)]
    assert _feedback(rows, cases=("v0", "v1"))["scores"] == {OBJECTIVE: -4.0}
    assert "scores" not in _feedback(rows, example="v1", cases=("v0", "v1"))
    both = _arm("seed", [1.0, 1.0], tokens=[1000, 1000], cases=["v0", "v1"])
    assert _feedback([*both, *_child("v0", 0.5, 100)], cases=("v0", "v1"))["scores"] == {OBJECTIVE: -6.0}


@pytest.mark.ac("skillz-quality-then-tokens:AC-6")
def test_a_rejected_candidate_reports_the_penalty() -> None:
    seed = _arm("seed", [1.0, 1.0], tokens=[1000], cases=["v0"])
    def reject(_components: dict[str, str]) -> dict[str, str]:
        return {"rejected": "leak"}

    feedback = _feedback(seed, admit=reject)
    assert feedback["task_correct"] == 0.0 and feedback["scores"] == {OBJECTIVE: -4.0}


@pytest.mark.ac("skillz-quality-then-tokens:AC-7")
def test_the_quality_objective_sends_gepa_no_scores_and_the_prompt_never_shows_them() -> None:
    seed = _arm("seed", [1.0, 1.0], tokens=[1000], cases=["v0"])
    rows = [*seed, *_child("v0", 1.0, 500)]
    assert "scores" not in _feedback(rows, objective="quality")
    assert "scores" in _feedback(rows, objective="tokens")
    shown = prompt_feedback({"Inputs": [{"task_correct": 1.0, SCORES_KEY: {OBJECTIVE: -1.0}}, {"unscored": True}]})
    assert shown == {"Inputs": [{"task_correct": 1.0}]}


@pytest.mark.parametrize("known", range(1, 11))
@pytest.mark.ac("skillz-quality-then-tokens:AC-8")
def test_a_candidate_that_holds_more_cases_gets_the_higher_mean_whatever_the_token_counts(known: int) -> None:
    seed = (1.0, 1000.0)
    holder = [neg_tokens_if_held(1.0, 2000.0, seed, known) for _ in range(known)]
    dropper = [neg_tokens_if_held(0.0, 0.0, seed, known), *[neg_tokens_if_held(1.0, 0.0, seed, known)] * (known - 1)]
    assert sum(holder) / known > sum(dropper) / known


def _phases(state: FakeState) -> PhaseRecord:
    return PhaseRecord(cast(RunState, cast(object, state)))


def _state(objective: str, outcomes: list[dict[str, object]] | None = None, **record: object) -> FakeState:
    state = FakeState(outcomes if outcomes is not None else [], {})
    state.record |= {"objective": objective, **record}
    return state


@pytest.mark.ac("skillz-quality-then-tokens:AC-10")
def test_a_saturated_seed_opens_in_the_token_phase_and_any_other_seed_in_the_quality_phase() -> None:
    saturated = _state("quality-then-tokens", headroom={"verdict": "too-easy"})
    _phases(saturated).open()
    assert saturated.record["search_phases"] == [{"phase": "tokens", "began": 0, "switch_reason": "saturated-seed"}]
    ordinary = _state("quality-then-tokens", headroom={"verdict": "ok"})
    _phases(ordinary).open()
    assert ordinary.record["search_phases"] == [{"phase": "quality", "began": 0}]
    plain = _state("quality")
    _phases(plain).open()
    assert "search_phases" not in plain.record


@pytest.mark.ac("skillz-quality-then-tokens:AC-9")
def test_a_resume_keeps_the_recorded_phases_and_a_second_switch_changes_nothing() -> None:
    recorded = [{"phase": "quality", "began": 0}, {"phase": "tokens", "began": 3, "switch_reason": "idle"}]
    state = _state("quality-then-tokens", search_phases=list(recorded))
    phases = _phases(state)
    phases.open()
    phases.switch("stall")
    assert phases.current == "tokens" and state.record["search_phases"] == recorded


def _reflections(count: int) -> list[dict[str, object]]:
    return [{"arm": "search", "split": "reflection"} for _ in range(count)]


@pytest.mark.ac("skillz-quality-then-tokens:AC-4")
@pytest.mark.ac("skillz-quality-then-tokens:AC-13")
def test_a_stalled_quality_phase_switches_on_resume_and_the_token_phase_counts_only_its_own_proposals() -> None:
    stalled = _state("quality", _reflections(30))
    assert _phases(stalled).stall().level == "stop"
    state = _state("quality-then-tokens", _reflections(30), search_phases=[{"phase": "quality", "began": 0}])
    phases = _phases(state)
    phases.open()
    assert phases.current == "tokens"
    assert cast(list[object], state.record["search_phases"])[-1] == {"phase": "tokens", "began": 30, "switch_reason": "stall"}
    assert phases.stall().level == "ok"
    state.outcomes.extend(_reflections(30))
    assert phases.stall().level == "stop"


@pytest.mark.ac("skillz-quality-then-tokens:AC-2")
def test_a_search_without_min_token_saving_keeps_the_quality_objective(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch) -> None:
    target, out, state = _measured(tmp_path, make_target, write_draft, approvals)
    starts = _engine_starts(monkeypatch)
    result = run(target, out, MODEL, live=True, search=True, approve_budget=search_approval(target, out, MODEL),
                 factory=state.factory)
    record = _record(out)
    assert result["phase"] == "complete" and record["objective"] == "quality" and "search_phases" not in record
    assert starts and all(start["cheaper"] is None and start["phases"] is None for start in starts)


@pytest.mark.ac("skillz-quality-then-tokens:AC-9")
def test_a_resume_refuses_an_objective_that_differs_from_the_recorded_one(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    target, out, state = _measured(tmp_path, make_target, write_draft, approvals, statistics=TOKENS)
    asked = _stop(target, out, approve_budget=search_approval(target, out, MODEL))
    assert asked.code == "live-required" and _record(out)["objective"] == "quality-then-tokens"
    for given in ("quality", "tokens"):
        with pytest.raises(CodedError) as refused:
            _ = run(target, out, MODEL, live=True, factory=state.factory, objective=given)
        assert refused.value.code == "run-config-differs"


@pytest.mark.ac("skillz-quality-then-tokens:AC-10")
def test_a_saturated_seed_searches_in_the_token_phase_instead_of_stopping_as_too_easy(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    target, out, state = _measured(tmp_path, make_target, write_draft, approvals, statistics=TOKENS, saturate=True)
    result = run(target, out, MODEL, live=True, search=True, approve_budget=search_approval(target, out, MODEL),
                 factory=state.factory)
    first = _record(out)["search_phases"][0]
    assert result["phase"] == "complete" and first["phase"] == "tokens" and first["switch_reason"] == "saturated-seed"


def _child_repeats(case: str, scores: list[float], tokens: int = 500) -> list[dict[str, object]]:
    return [_used(_row(CHILD, case, score, repeat), tokens) for repeat, score in enumerate(scores)]


@pytest.mark.parametrize(("seed_score", "score", "held"), [
    (0.5, 0.5, True), (0.5, 0.5 - 1e-12, True), (0.3, 0.1 + 0.2, True), (0.5, 0.5 + 1e-3, True),
    (0.5, 0.5 - 1e-6, False), (0.5, 0.5 - 1e-3, False), (1.0, 0.0, False)])
@pytest.mark.ac("skillz-quality-then-tokens:AC-6")
def test_neg_tokens_if_held_treats_a_float_epsilon_below_the_seed_as_held_and_a_real_drop_as_dropped(
        seed_score: float, score: float, held: bool) -> None:
    assert neg_tokens_if_held(score, 500.0, (seed_score, 1000.0), 1) == (-0.5 if held else -4.0)


@pytest.mark.parametrize(("repeats", "expected"), [
    ([1.0, 0.5], -0.5), ([0.5, 1.0], -0.5), ([1.0, 0.0], -4.0), ([0.75, 0.75], -0.5), ([0.5, 0.5], -4.0)])
@pytest.mark.ac("skillz-quality-then-tokens:AC-6")
def test_the_hold_test_compares_the_mean_of_the_validation_repeats_with_the_mean_of_the_seed_repeats(
        repeats: list[float], expected: float) -> None:
    seed = [_used(_row("seed", "v0", score, repeat), 1000) for repeat, score in enumerate([1.0, 0.5])]
    feedback = _feedback([*seed, *_child_repeats("v0", repeats)])
    assert feedback["scores"] == {OBJECTIVE: expected}


@pytest.mark.ac("skillz-quality-then-tokens:AC-6")
def test_a_failed_seed_repeat_does_not_lower_the_seed_score_that_the_hold_test_uses() -> None:
    seed = [_row("seed", "v0", 0.0, 0, failed=True), _used(_row("seed", "v0", 1.0, 1), 1000)]
    feedback = _feedback([*seed, *_child_repeats("v0", [0.5, 0.5])])
    assert feedback["scores"] == {OBJECTIVE: -4.0}


@pytest.mark.ac("skillz-quality-then-tokens:AC-6")
def test_a_seed_case_with_zero_tokens_is_unknown_so_it_reports_nothing_and_stays_out_of_the_penalty() -> None:
    seed = [*_arm("seed", [1.0, 1.0], tokens=[0, 1000], cases=["v0", "v1"])]
    rows = [*seed, *_child("v0", 1.0, 100), *_child("v1", 0.0, 100)]
    assert "scores" not in _feedback(rows, cases=("v0", "v1"))
    assert _feedback(rows, example="v1", cases=("v0", "v1"))["scores"] == {OBJECTIVE: -4.0}


@pytest.mark.ac("skillz-quality-then-tokens:AC-6")
def test_a_rejected_candidate_on_a_case_with_an_unknown_seed_count_reports_no_objective() -> None:
    seed = _arm("seed", [1.0, 1.0], cases=["v0"])

    def reject(_components: dict[str, str]) -> dict[str, str]:
        return {"rejected": "leak"}

    assert "scores" not in _feedback(seed, admit=reject)


@pytest.mark.parametrize("objective", ["quality", "tokens"])
@pytest.mark.ac("skillz-quality-then-tokens:AC-1")
def test_a_run_that_is_not_phased_records_no_search_phases(objective: str) -> None:
    state = _state(objective, [], headroom={"verdict": "too-easy"})
    phases = _phases(state)
    phases.open()
    phases.switch("stall")
    assert "search_phases" not in state.record and not phases.enabled


@pytest.mark.ac("skillz-quality-then-tokens:AC-4")
def test_opening_twice_records_one_phase_and_a_saturated_seed_never_records_a_switch() -> None:
    state = _state("quality-then-tokens", headroom={"verdict": "too-easy"})
    phases = _phases(state)
    phases.open()
    phases.open()
    phases.switch("half-allowance")
    assert state.record["search_phases"] == [{"phase": "tokens", "began": 0, "switch_reason": "saturated-seed"}]


@pytest.mark.ac("skillz-quality-then-tokens:AC-4")
def test_a_stalled_resume_switches_once_however_often_the_run_opens_the_record() -> None:
    state = _state("quality-then-tokens", _reflections(30), search_phases=[{"phase": "quality", "began": 0}])
    phases = _phases(state)
    for _ in range(3):
        phases.open()
    assert [entry["phase"] for entry in cast(list[dict[str, object]], state.record["search_phases"])] == [
        "quality", "tokens"]


@pytest.mark.parametrize(("feedback", "perfect"), [
    ({}, False), ({"Inputs": []}, False), ({"Inputs": [{"task_correct": 1.0}]}, True),
    ({"Inputs": [{"task_correct": 1.0}], "Other": [{"task_correct": 0.9999}]}, False),
    ({"Inputs": [{"task_correct": 1.0}, {}]}, False), ({"Inputs": [{"task_correct": float("nan")}]}, False),
    ({"Inputs": [{"task_correct": "1.0"}]}, False), ({"Inputs": [{"task_correct": None}]}, False),
    ({"Inputs": [{"task_correct": 1}], "Other": []}, True)])
@pytest.mark.ac("skillz-quality-then-tokens:AC-3")
def test_the_quality_gate_skips_only_when_every_record_across_every_component_is_correct(
        feedback: dict[str, list[dict[str, object]]], perfect: bool) -> None:
    assert perfect_minibatch(feedback) is perfect


@pytest.mark.parametrize(("kwargs", "expected"), [
    ({"stalled": True, "idled": True, "runs": 99, "metric_calls": 10}, "stall"),
    ({"stalled": False, "idled": True, "runs": 99, "metric_calls": 10}, "idle"),
    ({"stalled": False, "idled": False, "runs": 5, "metric_calls": 10}, "half-allowance"),
    ({"stalled": False, "idled": False, "runs": 4, "metric_calls": 10}, None),
    ({"stalled": False, "idled": False, "runs": 3, "metric_calls": 5}, "half-allowance"),
    ({"stalled": False, "idled": False, "runs": 2, "metric_calls": 5}, None)])
@pytest.mark.ac("skillz-quality-then-tokens:AC-4")
def test_the_switch_reason_orders_its_triggers_and_waits_for_half_of_the_allowance(
        kwargs: dict[str, Any], expected: str | None) -> None:
    assert switch_reason(**kwargs) == expected


@pytest.mark.parametrize(("runs", "metric_calls"), [(0, 1), (1, 3), (3, 7)])
@pytest.mark.ac("skillz-quality-then-tokens:AC-4")
def test_an_odd_allowance_does_not_switch_before_half_of_it_is_spent(runs: int, metric_calls: int) -> None:
    """Speculative: the floor of an odd allowance switches below half, for example 1 of 3 runs."""
    assert switch_reason(stalled=False, idled=False, runs=runs, metric_calls=metric_calls) is None
