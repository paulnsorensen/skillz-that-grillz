from __future__ import annotations

import json
from functools import cache
from typing import cast, get_args

import pytest

from gate_rules import always_promote, never_promote
from skillz_experiments import _cli
from skillz_experiments.gate import Power, Verdict, _report, simulate
from skillz_experiments.gate._simulate import POWER_EFFECTS, simulate_cheaper, simulate_power

# Each simulation is deterministic, so every test that needs a default-argument run shares one real run per argument set.
# Tests that check determinism or the seed call the uncached functions.
_gate = cache(simulate)
_power = cache(simulate_power)
_cheaper = cache(simulate_cheaper)


@pytest.fixture(autouse=True)
def _shared_simulations(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_report, "simulate_gate", _gate)
    monkeypatch.setattr(_report, "simulate_power", _power)
    monkeypatch.setattr(_report, "simulate_cheaper", _cheaper)


@pytest.mark.parametrize("effect", POWER_EFFECTS)
def test_a_rule_that_never_promotes_has_zero_power(effect: float) -> None:
    result = simulate_power(effect, trials=200, rule=never_promote)
    assert result.promotions == 0
    assert result.rate == 0.0


def test_a_rule_that_always_promotes_has_full_power() -> None:
    result = simulate_power(0.2, trials=200, rule=always_promote)
    assert result.promotions == 200
    assert result.rate == 1.0


def test_the_result_is_deterministic_and_the_rate_matches_the_count() -> None:
    result = simulate_power(0.2, trials=100)
    assert simulate_power(0.2, trials=100) == result
    assert result.rate == result.promotions / result.trials


def test_the_seed_changes_the_draws() -> None:
    assert simulate_power(0.2, seed=1).promotions != simulate_power(0.2, seed=2).promotions


def test_power_grows_with_the_true_effect_and_is_not_trivial() -> None:
    counts = [_power(effect).promotions for effect in POWER_EFFECTS]
    assert counts == sorted(counts)
    assert 0 < counts[0] < counts[-1] < 2000


def test_the_injected_rule_sees_one_float_delta_per_holdout_case() -> None:
    seen: list[list[float]] = []

    def spy(deltas: list[float]) -> Verdict:
        seen.append(deltas)
        return Verdict("inconclusive", 0.0, 0.0, len(deltas))

    _ = simulate_power(0.2, trials=25, cases=7, rule=spy)
    assert len(seen) == 25
    assert all(len(deltas) == 7 and all(isinstance(value, float) for value in deltas) for deltas in seen)


def test_invalid_arguments_are_refused() -> None:
    calls = [lambda: simulate_power(0.0), lambda: simulate_power(-0.1), lambda: simulate_power(0.2, trials=0),
             lambda: simulate_power(0.2, cases=1), lambda: simulate_power(0.2, repeats=0)]
    for call in calls:
        with pytest.raises(ValueError, match="simulate_power needs"):
            _ = call()


def test_the_cli_reports_the_simulations_and_selects_each_metric(capsys: pytest.CaptureFixture[str]) -> None:
    args = ["self-test", "--simulate"]
    assert _cli.main(args) == 0
    full = cast(dict[str, object], json.loads(capsys.readouterr().out))
    assert list(full) == ["trials", "cases", "false_promotions_2se", "false_promotions_one_holdout",
                         "rate_2se", "rate_one_holdout", "live_calls",
                         "true_promotions_effect_10", "power_effect_10", "true_promotions_effect_20",
                         "power_effect_20", "true_promotions_effect_30", "power_effect_30",
                         "cheaper_loss_5_margin_0", "cheaper_loss_5_margin_2", "cheaper_loss_5_margin_5",
                         "cheaper_loss_0_margin_5", "cheaper_loss_0_margin_5_fixed_1"]
    assert full["live_calls"] == 0
    null = simulate()
    assert (full["trials"], full["cases"]) == (null.trials, null.cases)
    assert full["false_promotions_2se"] == null.false_promotions_2se
    assert full["false_promotions_one_holdout"] == null.false_promotions_one_holdout
    assert type(full["false_promotions_2se"]) is int
    assert type(full["false_promotions_one_holdout"]) is int
    assert full["rate_2se"] == null.rate_2se
    assert full["rate_one_holdout"] == null.rate_one_holdout
    for effect in POWER_EFFECTS:
        label = round(effect * 100)
        expected = _power(effect)
        assert full[f"true_promotions_effect_{label}"] == expected.promotions
        assert full[f"power_effect_{label}"] == expected.rate
        assert type(full[f"true_promotions_effect_{label}"]) is int

    selectors = cast(tuple[_cli.Metric, ...], get_args(_cli.Metric))
    assert set(full) - set(selectors) == {"trials", "cases", "live_calls"}
    assert set(selectors) <= set(full)
    for metric in selectors:
        assert _cli.main([*args, "--metric", metric]) == 0, metric
        output = capsys.readouterr().out
        selected = cast(object, json.loads(output))
        assert selected == full[metric], metric
        assert type(selected) is type(full[metric]), metric
        if type(selected) is int:
            assert output == f"{selected}\n", metric


def test_a_power_selector_runs_one_power_simulation_and_no_null_simulation(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[float] = []

    def counting(effect: float) -> Power:
        calls.append(effect)
        return simulate_power(effect, trials=20)

    def forbidden() -> object:
        raise AssertionError("a power selector must not run the null simulation")

    monkeypatch.setattr(_report, "simulate_power", counting)
    monkeypatch.setattr(_report, "simulate_gate", forbidden)
    _ = _cli.self_test(simulate=True, metric="power_effect_20")
    assert calls == [0.2]


def test_a_false_promotion_selector_runs_no_power_simulation(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(effect: float) -> object:
        raise AssertionError(f"a false-promotion selector must not simulate power at {effect}")

    monkeypatch.setattr(_report, "simulate_power", forbidden)
    assert _cli.self_test(simulate=True, metric="rate_2se") == _gate().rate_2se


@pytest.mark.parametrize("loss, margin, fixed, rate", [
    (0.05, 0.0, 0, 0.006),
    (0.05, 0.02, 0, 0.009),
    pytest.param(0.05, 0.05, 0, 0.024, marks=pytest.mark.ac("gh-529:AC-2")),
    (0.10, 0.05, 0, 0.010),
    (0.0, 0.05, 0, 0.0465),
    (0.0, 0.05, 1, 0.0995),  # a candidate that fixes one case outright and loses none
    (0.05, 1.0, 0, 0.346),  # a margin far above the loss shows what an unbounded promote-cheaper rule would do
])
def test_a_cheaper_promotion_rate_is_pinned_per_loss_and_margin(loss: float, margin: float, fixed: int, rate: float) -> None:
    result = _cheaper(loss, margin, fixed=fixed)
    assert (result.loss, result.margin, result.trials, result.cases, result.fixed) == (loss, margin, 2000, 10, fixed)
    assert result.rate == rate == result.promotions / result.trials
    if loss == 0.05 and margin == 0.05:
        assert result.rate < 0.06


def test_a_cheaper_simulation_is_deterministic_and_its_rate_matches_the_count() -> None:
    runs = [simulate_cheaper(0.0, 0.05, trials=50) for _ in range(2)]
    assert runs[0] == runs[1]
    assert runs[0].rate == runs[0].promotions / 50


@pytest.mark.parametrize("kwargs, message", [
    ({"trials": 0}, "at least 1 trial"),
    ({"cases": 1}, "at least 2 cases"),
    ({"loss": -0.01}, "loss and a margin"),
    ({"margin": -0.01}, "loss and a margin"),
    ({"fixed": 11}, "fixed cases"),
])
def test_a_cheaper_simulation_refuses_a_bad_shape_or_a_negative_loss_or_margin_or_too_many_fixed_cases(
        kwargs: dict[str, float], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _ = simulate_cheaper(**cast(dict[str, int], kwargs))


def test_the_cheaper_selector_returns_the_simulated_rate() -> None:
    assert _cli.self_test(simulate=True, metric="cheaper_loss_5_margin_5") == _cheaper(0.05, 0.05, fixed=0).rate
    assert (_cli.self_test(simulate=True, metric="cheaper_loss_0_margin_5_fixed_1")
            == _cheaper(0.0, 0.05, fixed=1).rate)
