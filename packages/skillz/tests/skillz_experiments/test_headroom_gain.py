"""A quality search stops before any proposal when no candidate can clear the seed noise floor (gh-747)."""
from __future__ import annotations

import dataclasses
from collections.abc import Callable
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from typing import cast, final

import pytest

from skillz_experiments._cases import Case, CodedError
from skillz_experiments.gate import DEFAULT_STATISTICS, Statistics, holdout_deltas, verdict
from skillz_experiments.run import Stop
from skillz_experiments.run._attainable import attainable
from skillz_experiments.run._resume import refuse_too_easy

from test_headroom import _cases, _go, _grants, _headroom  # pyright: ignore[reportPrivateUsage]
from test_run_search import _start  # pyright: ignore[reportPrivateUsage]

pytestmark = pytest.mark.usefixtures("host_login")

Maker = Callable[..., Path]
Drafter = Callable[..., list[str]]
Approver = Callable[..., tuple[str, int]]
CULTURE = ((0.0, 0.9286), (0.8542, 0.9375))


@final
class _Repeats:
    """Give each validation case its two seed repeat scores, in the order of its calls. Improved texts keep the default."""

    def __init__(self, scores: tuple[tuple[float, float], ...]) -> None:
        self.scores = scores
        self.order: list[str] = []
        self.calls: dict[str, int] = {}
        self.lock = Lock()

    def __call__(self, text: str, split: str, name: str) -> float | None:
        if split != "validation" or "improved" in text:
            return None
        with self.lock:
            if name not in self.order:
                self.order.append(name)
            count = self.calls[name] = self.calls.get(name, 0) + 1
            return self.scores[self.order.index(name)][min(count, 2) - 1]


def _case(identifier: str, split: str = "validation") -> Case:
    return cast(Case, cast(object, SimpleNamespace(identifier=identifier, split=split, family=identifier)))


def _measured(*pairs: tuple[float, float]) -> dict[str, list[dict[str, object]]]:
    return {f"v{index}": [{"score": first}, {"score": second}] for index, (first, second) in enumerate(pairs)}


def _block(*pairs: tuple[float, float], statistics: Statistics = DEFAULT_STATISTICS) -> dict[str, object]:
    cases = [_case(f"v{index}") for index in range(len(pairs))]
    block = attainable(cases, _measured(*pairs), statistics)
    assert block is not None
    return block


def _num(block: dict[str, object], key: str) -> float:
    return cast(float, block[key])


def _recorded(out: Path) -> dict[str, object]:
    return cast(dict[str, object], _headroom(out)["attainable"])


@pytest.mark.ac("gh-747:AC-5")
def test_the_bound_matches_the_recorded_seed_repeats_of_the_culture_run() -> None:
    block = _block(*CULTURE)
    assert _num(block, "max_gain") == pytest.approx(0.3199, abs=1e-4)
    assert _num(block, "se_floor") == pytest.approx(0.2331, abs=1e-4)
    assert 2 * _num(block, "se_floor") == pytest.approx(0.4662, abs=1e-4)
    assert (block["state"], block["cases"], block["repeats"]) == ("impossible", 2, 2)
    assert set(cast(dict[str, object], block["families"])) == {"v0", "v1"} and block["assumptions"]


@pytest.mark.ac("gh-747:AC-2")
@pytest.mark.parametrize(("pairs", "state"), [
    (((0.5, 0.5), (0.5, 0.5)), "reachable"),
    (((0.2, 0.2), (0.5, 0.5)), "reachable"),
    (((0.15, 0.15), (0.85, 0.85)), "uncertain"),
])
def test_a_seed_with_no_proof_of_impossibility_is_reachable_or_only_uncertain(
        pairs: tuple[tuple[float, float], ...], state: str) -> None:
    block = _block(*pairs)
    assert block["state"] == state and block["se_floor"] == 0.0
    assert _num(block, "max_gain") == pytest.approx(1 - sum(first for first, _ in pairs) / len(pairs))


@pytest.mark.ac("gh-747:AC-1")
@pytest.mark.parametrize(("pairs", "floors", "state", "required"), [
    (((0.5, 0.5), (0.5, 0.5)), {"min_lower_bound": 0.6}, "impossible", 0.6),
    (((0.5, 0.5), (0.5, 0.5)), {"min_gain": 0.6}, "impossible", 0.6),
    (((0.4, 0.6), (0.5, 0.5)), {"min_lower_bound": 0.45}, "impossible", 0.55),
    (((0.5, 0.5), (0.5, 0.5)), {"min_lower_bound": 0.4}, "reachable", 0.4),
    (((0.5, 0.5), (0.5, 0.5)), {"min_gain": 0.5}, "reachable", 0.5),
])
def test_min_gain_and_min_lower_bound_count_in_the_impossibility_test(
        pairs: tuple[tuple[float, float], ...], floors: dict[str, float], state: str, required: float) -> None:
    assert _block(*pairs)["state"] == "reachable"
    block = _block(*pairs, statistics=dataclasses.replace(DEFAULT_STATISTICS, **floors))
    assert block["state"] == state and _num(block, "max_gain") == pytest.approx(0.5)
    assert _num(block, "required") == pytest.approx(required)


@pytest.mark.ac("gh-747:AC-2")
def test_a_gain_that_needs_unscored_validation_cases_is_uncertain_and_not_impossible() -> None:
    probe = ((0.0, 1.0), (0.85, 0.85), (0.85, 0.85), (0.85, 0.85))
    block = _block(*probe)
    assert block["state"] == "uncertain" and _num(block, "max_gain") < 2 * _num(block, "se_floor")
    assert "min_coverage" in cast(str, block["assumptions"])
    # The gate promotes a challenger that fails both repeats of the noisy case: 3 of 4 cases pass the coverage rule.
    seed = {f"v{index}": list(pair) for index, pair in enumerate(probe)}
    partial = holdout_deltas(seed, {name: [0.9, 0.9] for name in ("v1", "v2", "v3")})
    assert verdict(partial.deltas, se_floor=partial.se_floor, planned=len(probe)).verdict == "promote"
    for coverage, state in ((1.0, "impossible"), (0.8, "impossible"), (0.75, "uncertain"), (0.0, "uncertain")):
        assert _block(*probe, statistics=dataclasses.replace(DEFAULT_STATISTICS, min_coverage=coverage))["state"] == state
    assert _block((0.0, 0.95), (0.0, 0.95), (0.0, 0.95))["state"] == "impossible"


@pytest.mark.ac("gh-747:AC-4")
def test_the_check_skips_a_token_saving_rule_and_a_case_set_it_cannot_measure() -> None:
    cases = [_case("v0"), _case("v1")]
    measured = _measured(*CULTURE)
    tokens = dataclasses.replace(DEFAULT_STATISTICS, min_token_saving=0.1)
    assert attainable(cases, measured, tokens) is None
    assert attainable(cases[:1], measured, DEFAULT_STATISTICS) is None
    assert attainable(cases, {"v0": measured["v0"], "v1": measured["v1"][:1]}, DEFAULT_STATISTICS) is None
    assert attainable([_case("v0"), _case("t0", "train")], measured, DEFAULT_STATISTICS) is None


@pytest.mark.ac("gh-747:AC-1")
def test_a_token_cost_limit_alone_keeps_the_check_because_it_only_tightens_a_promotion() -> None:
    limit = dataclasses.replace(DEFAULT_STATISTICS, max_token_increase_per_gain=1.0)
    assert _block(*CULTURE, statistics=limit) == _block(*CULTURE)
    assert _block((0.5, 0.5), (0.5, 0.5), statistics=limit)["state"] == "reachable"


@pytest.mark.ac("gh-747:AC-4")
def test_a_resume_refuses_only_a_plain_quality_run_that_recorded_an_impossible_gain(tmp_path: Path) -> None:
    record: dict[str, object] = {"headroom": {"verdict": "ok", "attainable": _block(*CULTURE)}}
    with pytest.raises(CodedError) as stopped:
        refuse_too_easy(record, tmp_path)
    assert stopped.value.code == "cases-gain-unreachable"
    refuse_too_easy(record, tmp_path, tokens=True)
    refuse_too_easy(record, tmp_path, nominated=True)
    refuse_too_easy({"headroom": {"verdict": "ok"}}, tmp_path)


@pytest.mark.ac("gh-747:AC-1")
def test_an_impossible_gain_stops_before_any_proposal_and_a_resume_repeats_the_stop(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        monkeypatch: pytest.MonkeyPatch) -> None:
    target, out, state, case_hash, calls = _start(tmp_path, make_target, write_draft, approvals)
    state.case_score_of = _Repeats(CULTURE)
    grants = _grants(monkeypatch, out)
    with pytest.raises(Stop) as caught:
        _ = _go(state, target, out, case_hash, calls)
    assert caught.value.code == "cases-gain-unreachable"
    block = _recorded(out)
    assert block["state"] == "impossible" and round(_num(block, "max_gain"), 4) == 0.3199
    assert round(_num(block, "se_floor"), 4) == 0.2331 and round(2 * _num(block, "se_floor"), 4) == 0.4662
    message = str(caught.value)
    for case in _cases(out, "validation"):
        assert f"family {case['family']} (validation, seed mean" in message
    assert all(text in message for text in ("0.3199", "0.4662", "2 validation cases", "2 seed repeats", "Assumptions"))
    assert "holdout" in str(caught.value.data["next"]) and caught.value.data["attainable"] == block
    assert grants == [] and state.proposals == 0 and state.invokes == 0
    seen = (len(state.search_log), state.invokes)
    with pytest.raises(Stop) as again:
        _ = _go(state, target, out, case_hash, calls)
    assert again.value.code == "cases-gain-unreachable" and str(again.value) == message
    assert (len(state.search_log), state.invokes) == seen


@pytest.mark.ac("gh-747:AC-2")
def test_an_uneven_seed_that_can_still_promote_runs_the_search(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        capsys: pytest.CaptureFixture[str]) -> None:
    target, out, state, case_hash, calls = _start(tmp_path, make_target, write_draft, approvals)
    state.case_score_of = _Repeats(((0.2, 0.2), (0.5, 0.5)))
    assert _go(state, target, out, case_hash, calls)["phase"] == "complete"
    block = _recorded(out)
    assert block["state"] == "reachable" and block["se_floor"] == 0.0
    assert (block["cases"], block["repeats"]) == (2, 2) and "gain-uncertain" not in capsys.readouterr().err


@pytest.mark.ac("gh-747:AC-3")
def test_a_gain_that_only_a_perfect_candidate_fails_warns_and_the_search_continues(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver,
        capsys: pytest.CaptureFixture[str]) -> None:
    target, out, state, case_hash, calls = _start(tmp_path, make_target, write_draft, approvals)
    state.case_score_of = _Repeats(((0.15, 0.15), (0.85, 0.85)))
    assert _go(state, target, out, case_hash, calls)["phase"] == "complete"
    assert _recorded(out)["state"] == "uncertain"
    warnings = cast(list[str], _headroom(out)["warnings"])
    warning = next(item for item in warnings if item.startswith("gain-uncertain"))
    assert "Assumptions" in warning and "best possible validation gain 0.5000" in warning
    assert warning in capsys.readouterr().err