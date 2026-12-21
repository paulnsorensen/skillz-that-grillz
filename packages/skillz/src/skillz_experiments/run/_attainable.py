"""Check whether any candidate could gain enough on the seed validation repeats to clear the gate.

The gate promotes only when the mean gain exceeds twice its standard error. The two seed repeats of each validation
case fix a lower bound of that error: a challenger adds variance, never removes it. A perfect challenger scores 1.0 on
every repeat, so its error is the seed-only floor. When even the perfect gain does not clear the floor, no candidate can
promote, and the search would only spend calls. This is pure arithmetic over recorded scores. No model call runs.
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import cast

from skillz_experiments._cases import Case, mapping
from skillz_experiments.gate import Statistics, close, holdout_deltas, verdict
from skillz_experiments.run._stop import Stop
from skillz_experiments.search import unit_score

REPEATS = 2
ASSUMPTIONS = ("a plain quality search; the two seed repeats are the whole seed evidence; the challenger repeats are at "
               + "least as noisy as the seed floor; promotion needs a gain above twice the standard error")
_NEXT = ("add or harden validation cases, or add validation cases that split the families differently, then start a new "
         + "run in a new directory; do not choose a replacement seed from reserved (holdout) failures")


def attainable(cases: Sequence[Case], measured: Mapping[str, Sequence[Mapping[str, object]]],
               statistics: Statistics) -> dict[str, object] | None:
    """Return the best possible validation gain against the seed noise floor, or None when the check does not apply.

    `state` is `impossible` when the perfect gain cannot beat twice the floor plus `min_lower_bound`, or is below
    `min_gain`. It is `uncertain` when only the perfect candidate fails the full rule, else `reachable`.
    A token rule or fewer than 2 validation cases, or a case without 2 scored repeats, skips the check.
    """
    validation = [case for case in cases if case.split == "validation"]
    seed = {case.identifier: [unit_score(item["score"]) for item in measured.get(case.identifier, ())] for case in validation}
    if statistics.token_rule or len(validation) < 2 or any(len(scores) != REPEATS for scores in seed.values()):
        return None
    best = holdout_deltas(seed, {name: [1.0] * REPEATS for name in seed})
    gain, floor = math.fsum(best.deltas.values()) / len(best.deltas), best.se_floor
    bound = 2 * floor + statistics.min_lower_bound
    required = max(statistics.min_gain, bound)
    impossible = gain <= bound or close(gain, bound) or (gain < statistics.min_gain and not close(gain, statistics.min_gain))
    state = "impossible" if impossible else "reachable"
    if not impossible:
        perfect = verdict(best.deltas, thresholds=statistics, families={case.identifier: case.family for case in validation},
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
