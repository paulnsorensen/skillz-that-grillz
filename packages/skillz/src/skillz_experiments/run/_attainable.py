"""Check whether any candidate could gain enough on the seed validation repeats to clear the gate.

The gate promotes only when the mean gain exceeds twice its standard error. The two seed repeats of each validation
case fix a lower bound of that error: a challenger adds variance, never removes it. A perfect challenger scores 1.0 on
every repeat, so its error is the seed-only floor. When even the perfect gain does not clear the floor, no candidate can
promote, and the search would only spend calls. The gate compares only the cases that both arms score, so the proof
also covers each smaller count of scored cases that `min_coverage` allows.
This is pure arithmetic over recorded scores. No model call runs.
"""
from __future__ import annotations

import dataclasses
import math
from collections.abc import Mapping, Sequence
from typing import cast

from skillz_experiments._cases import Case, mapping
from skillz_experiments.gate import Statistics, close, holdout_deltas, verdict
from skillz_experiments.run._stop import Stop
from skillz_experiments.search import unit_score

REPEATS = 2
ASSUMPTIONS = ("a plain quality search; the two seed repeats are the whole seed evidence; the challenger repeats are at "
               + "least as noisy as the seed floor; promotion needs a gain above twice the standard error; a challenger "
               + "may leave validation cases unscored down to min_coverage")
_NEXT = ("add or harden validation cases, or add validation cases that split the families differently, then start a new "
         + "run in a new directory; do not choose a replacement seed from reserved (holdout) failures")


def _blocked(gain: float, floor: float, statistics: Statistics) -> bool:
    """Return whether a mean gain over a standard-error floor fails the gate.

    A promotion needs a gain above twice the floor plus `min_lower_bound`, and a gain of at least `min_gain`.
    """
    bound = 2 * floor + statistics.min_lower_bound
    return gain <= bound or close(gain, bound) or (gain < statistics.min_gain and not close(gain, statistics.min_gain))


def _fewer_cases_clear(seed: Mapping[str, Sequence[float]], gains: Mapping[str, float], statistics: Statistics) -> bool:
    """Return whether a challenger that scores only some of the validation cases could still pass the gate.

    A challenger whose repeats fail to evaluate on a case drops that case from the comparison, and `min_coverage`
    sets the least share of cases that must stay. For each allowed count this pairs the largest case gains with the
    smallest seed variances. No real choice of cases can beat that pair, so a False result is a proof.
    """
    ranked = sorted(gains.values(), reverse=True)
    variances = sorted(holdout_deltas({name: scores}, {name: [1.0] * REPEATS}).se_floor ** 2 for name, scores in seed.items())
    return any(not _blocked(math.fsum(ranked[:count]) / count, math.sqrt(math.fsum(variances[:count])) / count, statistics)
               for count in range(2, len(seed)) if count / len(seed) >= statistics.min_coverage)


def attainable(cases: Sequence[Case], measured: Mapping[str, Sequence[Mapping[str, object]]],
               statistics: Statistics) -> dict[str, object] | None:
    """Return the best possible validation gain against the seed noise floor, or None when the check does not apply.

    `state` is `impossible` when the perfect gain cannot beat twice the floor plus `min_lower_bound`, or is below
    `min_gain`, for the full validation set and for every smaller count of scored cases that `min_coverage` allows.
    It is `uncertain` when a perfect candidate that scores every case fails the full rule, else `reachable`.
    `min_token_saving` skips the check, because a cheaper tie can promote. So do fewer than 2 validation cases and a
    case without 2 scored repeats. `max_token_increase_per_gain` only tightens a promotion, so the check still runs.
    """
    validation = [case for case in cases if case.split == "validation"]
    seed = {case.identifier: [unit_score(item["score"]) for item in measured.get(case.identifier, ())] for case in validation}
    if statistics.min_token_saving is not None or len(validation) < 2 or any(len(scores) != REPEATS for scores in seed.values()):
        return None
    best = holdout_deltas(seed, {name: [1.0] * REPEATS for name in seed})
    gain, floor = math.fsum(best.deltas.values()) / len(best.deltas), best.se_floor
    required = max(statistics.min_gain, 2 * floor + statistics.min_lower_bound)
    if _blocked(gain, floor, statistics):
        state = "uncertain" if _fewer_cases_clear(seed, best.deltas, statistics) else "impossible"
    else:
        # A token cost limit can only reject a promotion, and the perfect candidate has no token usage to compare.
        score_rule = dataclasses.replace(statistics, max_token_increase_per_gain=None)
        perfect = verdict(best.deltas, thresholds=score_rule, families={case.identifier: case.family for case in validation},
                          se_floor=floor, planned=len(validation))
        state = "reachable" if perfect.verdict == "promote" else "uncertain"
    families: dict[str, dict[str, object]] = {}
    for name in sorted({case.family for case in validation}):
        members = [case.identifier for case in validation if case.family == name]
        mean = math.fsum(math.fsum(seed[item]) / REPEATS for item in members) / len(members)
        families[name] = {"split": "validation", "cases": len(members), "seed_mean": mean,
                          "max_gain": math.fsum(best.deltas[item] for item in members) / len(members)}
    return {"state": state, "max_gain": gain, "se_floor": floor, "required": required, "cases": len(validation),
            "repeats": REPEATS, "families": families, "assumptions": ASSUMPTIONS}


def describe(block: Mapping[str, object]) -> str:
    """Name the families, the best gain, the floor, and the counts of a recorded attainable block."""
    families = "; ".join(f"family {name} ({item['split']}, seed mean {item['seed_mean']:.4f}, remaining gain {item['max_gain']:.4f})"
                         for name, item in ((key, mapping(value)) for key, value in cast(dict[str, object], block["families"]).items()))
    floor = cast(float, block["se_floor"])
    return (f"best possible validation gain {cast(float, block['max_gain']):.4f}, seed noise floor {floor:.4f}, twice the floor "
            + f"{2 * floor:.4f}, required {cast(float, block['required']):.4f}, over {block['cases']} validation cases with "
            + f"{block['repeats']} seed repeats each: {families}. Assumptions: {block['assumptions']}")


def uncertain_warning(block: Mapping[str, object]) -> str:
    return "gain-uncertain: even a perfect candidate would fail the full promotion rule, so the search may not promote; " + describe(block)


def no_gain_stop(headroom: Mapping[str, object]) -> Stop:
    """Return the `cases-gain-unreachable` stop of a recorded headroom block. The text comes from the block alone."""
    block = mapping(headroom["attainable"])
    return Stop("cases-gain-unreachable", "no candidate can promote on the seed validation scores: " + describe(block),
                {"next": _NEXT, "attainable": dict(block)})
