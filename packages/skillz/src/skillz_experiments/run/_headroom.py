"""Score baseline seed slots and check train and validation headroom."""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import cast

from skillz_experiments._budget import MAX_CONCURRENT_CALLS
from skillz_experiments._cases import Case, CodedError, digest, mapping
from skillz_experiments.gate import Statistics, close
from skillz_experiments.run._attainable import attainable, uncertain_warning
from skillz_experiments.run._outcomes import failed_outcome
from skillz_experiments.run._reproduce import floor_cases
from skillz_experiments.run._signals import seed_signals
from skillz_experiments.run._state import RunState
from skillz_experiments.search import unit_score

# The headroom pass stops the run when a train or validation family has a seed mean at or above this value.
HEADROOM_CEILING = 0.9


def score_seed_slots(state: RunState, slots: Sequence[tuple[Case, str, int | None]]) -> None:
    """Score seed slots and checkpoint provider failures for resume."""
    seed = state.seed

    def score(slot: tuple[Case, str, int | None]) -> None:
        case, arm, repeat = slot
        if "reviewed_plan" in state.record:
            # A provider can charge before it returns. Save intent before dispatch, not only on success.
            with state.lock:
                started = mapping(state.record.setdefault("development_started", {}))
                started[digest((arm, case.identifier, repeat))] = case.identifier
                state.checkpoint()
        try:
            _ = state.evaluate_case(seed, case, arm, holdout=case.split == "holdout", repeat=repeat)
        except CodedError:
            raise
        except (OSError, ValueError, RuntimeError) as error:
            with state.lock:
                state.outcomes.append(failed_outcome(case, seed, error, arm=arm, repeat=repeat))
                state.checkpoint()

    with ThreadPoolExecutor(MAX_CONCURRENT_CALLS) as pool:
        _ = list(pool.map(score, slots))


def saturated(mean: float) -> bool:
    return mean >= HEADROOM_CEILING or close(mean, HEADROOM_CEILING)


def seed_headroom(cases: Sequence[Case], measured: Mapping[str, Sequence[Mapping[str, object]]],
                  reproduction: dict[str, dict[str, object]], expects_saturation: bool,
                  statistics: Statistics | None = None) -> dict[str, object]:
    """Apply the headroom rule to both baseline observations of each train and validation case.

    The `too-easy` verdict holds the quality-objective rule. `approve_search` skips it for the token objective.
    `expects_saturation` (a contract `min_token_saving`) only drops the saturation warning.
    With `statistics`, the `attainable` entry records whether the best possible validation gain can clear the seed
    noise floor. An `uncertain` state adds a warning; `approve_search` stops on an `impossible` state.
    """
    floor = floor_cases(reproduction)
    by_family: dict[str, list[float]] = {}
    splits: dict[str, str] = {}
    for case in cases:
        splits[case.family] = case.split
        scored = [unit_score(item["score"]) for item in measured[case.identifier]]
        if scored and case.identifier not in floor:
            by_family.setdefault(case.family, []).append(math.fsum(scored) / len(scored))
    means = {name: sum(scores) / len(scores) for name, scores in sorted(by_family.items())}
    families = {name: {"split": splits[name], "mean": means[name], "cases": len(by_family[name])} for name in means}
    easy = any(saturated(mean) for mean in means.values())
    signals = seed_signals(cases, measured, reproduction, floor, expects_saturation)
    unscorable = bool(signals["unscorable"])
    stop = easy and not unscorable
    verdict = "unscorable" if unscorable else "too-easy" if stop else "ok"
    block: dict[str, object] = {"ceiling": HEADROOM_CEILING, "families": families, "verdict": verdict} | signals
    reach = attainable(cases, measured, statistics) if statistics is not None and verdict == "ok" else None
    if reach is not None:
        block["attainable"] = reach
        if reach["state"] == "uncertain":
            block["warnings"] = [*cast(list[str], block["warnings"]), uncertain_warning(reach)]
    if reproduction:
        block["reproduction"] = reproduction
    return block
