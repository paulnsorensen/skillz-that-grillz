"""The simulation figures of the gate, as `self-test --simulate` prints them."""
from __future__ import annotations

from typing import cast, final

from skillz_experiments.gate._simulate import CHEAPER_SCENARIOS, POWER_EFFECTS, simulate_cheaper, simulate_power
from skillz_experiments.gate._simulate import simulate as simulate_gate


def _report() -> dict[str, object]:
    """Return every figure of the gate simulations."""
    result = simulate_gate()
    report: dict[str, object] = {
        "trials": result.trials, "cases": result.cases,
        "false_promotions_2se": result.false_promotions_2se,
        "false_promotions_one_holdout": result.false_promotions_one_holdout,
        "rate_2se": result.rate_2se, "rate_one_holdout": result.rate_one_holdout, "live_calls": 0}
    for effect in POWER_EFFECTS:
        power = simulate_power(effect)
        label = round(effect * 100)
        report[f"true_promotions_effect_{label}"] = power.promotions
        report[f"power_effect_{label}"] = power.rate
    for loss, margin, fixed in CHEAPER_SCENARIOS:
        report[_cheaper_key(loss, margin, fixed)] = simulate_cheaper(loss, margin, fixed=fixed).rate
    return report


def _cheaper_key(loss: float, margin: float, fixed: int) -> str:
    """Name a `promote-cheaper` rate by its true loss and margin in hundredths of a score, and its fixed cases."""
    key = f"cheaper_loss_{round(loss * 100)}_margin_{round(margin * 100)}"
    return f"{key}_fixed_{fixed}" if fixed else key


def _figure(metric: str) -> int | float:
    """Compute only the figure that `metric` names; it equals the same key of the full report."""
    for effect in POWER_EFFECTS:
        label = round(effect * 100)
        if metric == f"true_promotions_effect_{label}":
            return simulate_power(effect).promotions
        if metric == f"power_effect_{label}":
            return simulate_power(effect).rate
    for loss, margin, fixed in CHEAPER_SCENARIOS:
        if metric == _cheaper_key(loss, margin, fixed):
            return simulate_cheaper(loss, margin, fixed=fixed).rate
    return cast(int | float, getattr(simulate_gate(), metric))


@final
class _Simulation:
    """`simulate(...)` runs the false-promotion simulation. `report` and `figure` render the figures of all of them."""

    __call__ = staticmethod(simulate_gate)
    report = staticmethod(_report)
    figure = staticmethod(_figure)


simulate = _Simulation()
