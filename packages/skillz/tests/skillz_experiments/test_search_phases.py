"""The phased search engine: the quality gate, the switch triggers, one allowance, and the phase-aware acceptance."""
# pyright: reportAny=false, reportUnknownArgumentType=false, reportUnknownLambdaType=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
from __future__ import annotations

import importlib
import itertools
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import cast

import pytest

from skillz_experiments.search import search
from skillz_experiments.search._phases import Phase
from skillz_experiments.search._engine import CheaperTie
from skillz_experiments.search._phases import PhasedAcceptance

TRAIN = ["t1", "t2", "t3"]
Evaluate = Callable[[dict[str, str], object], tuple[float, dict[str, object]]]


@dataclass
class Phases:
    current: Phase = "quality"
    reasons: list[str] = field(default_factory=lambda: [])

    def switch(self, reason: str) -> None:
        self.current = "tokens"
        self.reasons.append(reason)


@dataclass
class Proposal:
    subsample_scores_before: list[float] | None
    subsample_scores_after: list[float] | None
    parent_program_ids: list[int] = field(default_factory=lambda: [0])
    candidate: dict[str, str] = field(default_factory=lambda: {"SKILL.md": "child"})
    subsample_indices: list[int] | None = field(default_factory=lambda: [1, 0])


@dataclass
class State:
    program_candidates: list[dict[str, str]]


def _never(_parent: dict[str, str], _child: dict[str, str], _examples: Sequence[object]) -> bool:
    return False


def _drive(phases: Phases, evaluate: Evaluate, *, metric_calls: int = 40,
           stalled: Callable[[], bool] | None = None,
           cheaper: Callable[[dict[str, str], dict[str, str], Sequence[object]], bool] = _never,
           validation: Sequence[str] = ("v1",)) -> tuple[str, list[Phase]]:
    """Run the engine with GEPA 0.1.4. Return the stop reason and the phase that held at each proposal."""
    held: list[Phase] = []
    names = (f"c{number}" for number in itertools.count())

    def propose(_candidate: dict[str, str], _feedback: Mapping[str, Sequence[Mapping[str, object]]],
                components: list[str]) -> dict[str, str]:
        held.append(phases.current)
        text = next(names)
        return {key: text for key in components}

    reason = search({"SKILL.md": "v0"}, "prose", list(TRAIN), list(validation), evaluate, propose,
                    metric_calls=metric_calls, stalled=stalled, cheaper=cheaper, phases=phases)
    return reason, held


def _correct(_candidate: dict[str, str], _example: object) -> tuple[float, dict[str, object]]:
    return 1.0, {"task_correct": 1.0}


def _wrong(_candidate: dict[str, str], _example: object) -> tuple[float, dict[str, object]]:
    return 0.0, {"task_correct": 0.0}


@pytest.mark.ac("skillz-quality-then-tokens:AC-3")
@pytest.mark.ac("skillz-quality-then-tokens:AC-5")
def test_the_quality_phase_skips_a_minibatch_of_correct_tasks_and_the_token_phase_reflects_on_it() -> None:
    phases = Phases()
    reason, held = _drive(phases, _correct)
    assert phases.reasons == ["idle"] and reason == "metric-count"
    assert held and set(held) == {"tokens"}


@pytest.mark.ac("skillz-quality-then-tokens:AC-3")
def test_the_quality_phase_reflects_when_one_minibatch_record_is_unscored() -> None:
    def evaluate(candidate: dict[str, str], example: object) -> tuple[float, dict[str, object]]:
        return (1.0, {}) if example == "t3" else _correct(candidate, example)

    _, held = _drive(Phases(), evaluate)
    assert held[0] == "quality"


@pytest.mark.ac("skillz-quality-then-tokens:AC-3")
@pytest.mark.ac("skillz-quality-then-tokens:AC-5")
@pytest.mark.ac("skillz-quality-then-tokens:AC-16")
def test_the_acceptance_follows_the_phase_that_holds_when_gepa_judges_the_proposal() -> None:
    asked: list[str] = []

    def cheaper(_parent: dict[str, str], child: dict[str, str], _examples: Sequence[object]) -> bool:
        asked.append(child["SKILL.md"])
        return True

    phases = Phases()
    acceptance = PhasedAcceptance(phases, CheaperTie(cheaper, TRAIN))
    state = State([{"SKILL.md": "seed"}])
    tie, gain, loss = Proposal([0.5, 0.5], [0.5, 0.5]), Proposal([0.5, 0.5], [1.0, 0.5]), Proposal([1.0, 1.0], [1.0, 0.9])
    assert [acceptance.should_accept(item, state) for item in (tie, gain, loss)] == [False, True, False]
    assert asked == []
    phases.switch("stall")
    assert [acceptance.should_accept(item, state) for item in (tie, gain, loss)] == [True, True, False]
    assert asked == ["child"]


@pytest.mark.ac("skillz-quality-then-tokens:AC-4")
@pytest.mark.ac("skillz-quality-then-tokens:AC-13")
def test_a_stall_in_the_quality_phase_switches_and_the_token_phase_makes_a_proposal() -> None:
    phases, polls = Phases(), [0]

    def stalled() -> bool:
        polls[0] += 1
        return polls[0] > 3 and phases.current == "quality"

    reason, held = _drive(phases, _wrong, stalled=stalled)
    assert phases.reasons == ["stall"] and reason == "metric-count"
    assert "quality" in held and "tokens" in held


@pytest.mark.ac("skillz-quality-then-tokens:AC-4")
@pytest.mark.ac("skillz-quality-then-tokens:AC-14")
def test_half_of_the_allowance_switches_and_the_token_phase_spends_the_rest_of_the_one_bound() -> None:
    phases = Phases()
    reason, held = _drive(phases, _wrong, metric_calls=20)
    assert phases.reasons == ["half-allowance"] and reason == "metric-count"
    assert held.index("tokens") > 0 and held[-1] == "tokens" and "quality" in held


@pytest.mark.ac("skillz-quality-then-tokens:AC-7")
def test_a_phased_search_passes_gepa_the_hybrid_frontier_the_phased_acceptance_and_no_perfect_skip(
        monkeypatch: pytest.MonkeyPatch) -> None:
    api = importlib.import_module("gepa.optimize_anything")
    seen: list[object] = []
    monkeypatch.setattr(api, "optimize_anything", lambda *_args, **kwargs: seen.append(kwargs["config"]))
    _ = _drive(Phases(), _wrong, metric_calls=4)
    engine, reflection = getattr(seen[0], "engine"), getattr(seen[0], "reflection")
    assert getattr(engine, "frontier_type") == "hybrid"
    assert isinstance(getattr(engine, "acceptance_criterion"), PhasedAcceptance)
    assert getattr(reflection, "skip_perfect_score") is False
    with pytest.raises(ValueError, match="phases need the token objective"):
        _ = search({"SKILL.md": "v0"}, "prose", ["t1"], ["v1"], _wrong, lambda c, f, k: {}, metric_calls=4,
                   phases=Phases())


@pytest.mark.ac("skillz-quality-then-tokens:AC-15")
def test_gepa_averages_a_candidate_objective_over_the_validation_cases_that_report_it(
        monkeypatch: pytest.MonkeyPatch) -> None:
    api = importlib.import_module("gepa.optimize_anything")
    real, results = api.optimize_anything, cast(list[object], [])

    def spy(*args: object, **kwargs: object) -> object:
        results.append(real(*args, **kwargs))
        return results[-1]

    monkeypatch.setattr(api, "optimize_anything", spy)

    def evaluate(candidate: dict[str, str], example: object) -> tuple[float, dict[str, object]]:
        child = candidate["SKILL.md"] == "c0"
        if not child:
            return 0.2, {"task_correct": 0.0, "scores": {"neg_tokens_if_held": -2.0}}
        if example == "v2":
            return 0.5, {"task_correct": 0.0}
        return 0.6, {"task_correct": 0.0, "scores": {"neg_tokens_if_held": -1.0}}

    _ = _drive(Phases(), evaluate, metric_calls=30, validation=("v1", "v2"))
    subscores = cast(list[dict[str, float]], getattr(results[0], "val_aggregate_subscores"))
    assert len(subscores) >= 2
    assert subscores[0] == {"neg_tokens_if_held": -2.0} and subscores[1] == {"neg_tokens_if_held": -1.0}


@pytest.mark.ac("skillz-quality-then-tokens:AC-13")
def test_a_stall_signal_that_stays_true_still_lets_the_token_phase_make_a_proposal_and_switches_once() -> None:
    phases = Phases()
    reason, held = _drive(phases, _wrong, stalled=lambda: True)
    assert phases.reasons == ["stall"] and reason == "stall"
    assert "tokens" in held and "quality" not in held


@pytest.mark.ac("skillz-quality-then-tokens:AC-4")
def test_a_run_that_starts_in_the_token_phase_never_switches() -> None:
    phases = Phases(current="tokens")
    reason, held = _drive(phases, _wrong, metric_calls=20, stalled=None)
    assert phases.reasons == [] and reason == "metric-count" and set(held) == {"tokens"}


@pytest.mark.ac("skillz-quality-then-tokens:AC-3")
def test_the_quality_phase_rejects_a_child_with_an_equal_sum_even_when_cheaper_says_yes() -> None:
    asked: list[str] = []

    def cheaper(_parent: dict[str, str], child: dict[str, str], _examples: Sequence[object]) -> bool:
        asked.append(child["SKILL.md"])
        return True

    acceptance = PhasedAcceptance(Phases(), CheaperTie(cheaper, TRAIN))
    tie = Proposal([0.5, 0.5], [0.5 + 1e-13, 0.5 - 1e-13])
    assert acceptance.should_accept(tie, State([{"SKILL.md": "seed"}])) is False and asked == []
    assert acceptance.should_accept(Proposal(None, None), State([{"SKILL.md": "seed"}])) is False
