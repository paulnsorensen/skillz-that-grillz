from __future__ import annotations

import contextlib
import importlib
import importlib.metadata
import math
import os
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future
from typing import Literal, Protocol, cast, final, get_args

from skillz_experiments._budget import MAX_CONCURRENT_CALLS
from skillz_experiments._cases import CodedError
from skillz_experiments.search._journey_progress import JourneyProgress
from skillz_experiments.search._phases import (
    PhasedAcceptance, PhaseSwitch, Proposal, State, perfect_minibatch, switch_reason)
from skillz_experiments.search._policy import FixedSubset

REFLECTION_MINIBATCH = 3
"""The train cases of one reflection minibatch: the GEPA and DSPy default (gh-757)."""
Edit = Literal["prose", "prose+cli"]
Evaluate = Callable[[dict[str, str], object], tuple[float, dict[str, object]]]
Propose = Callable[[dict[str, str], Mapping[str, Sequence[Mapping[str, object]]], list[str]], dict[str, str]]
Cheaper = Callable[[dict[str, str], dict[str, str], Sequence[object]], bool]
"""Return whether the child (second) has known, lower mean task tokens than the parent (first) on the examples."""
StopReason = Literal["metric-count", "call-share", "stall", "idle", "perfect-validated-winner"]
"""The stop condition that ended a search. `idle` is `skip_limit` iterations without a new evaluation."""


@final
class CheaperTie:
    """The GEPA acceptance of a token-rule search: a higher minibatch score sum, or an equal sum that `cheaper` accepts.

    The sums are equal when they differ by a relative 1e-9 or an absolute 1e-12, as in the token thresholds.
    A higher sum accepts with no token check. On an equal sum, the run asks `cheaper`, which needs the `min_token_saving` margin.
    """

    def __init__(self, cheaper: Cheaper, train: Sequence[object]) -> None:
        self._cheaper = cheaper
        self._train = train

    def should_accept(self, proposal: Proposal, state: State) -> bool:
        before = math.fsum(proposal.subsample_scores_before or [])
        after = math.fsum(proposal.subsample_scores_after or [])
        if not math.isclose(after, before, rel_tol=1e-9, abs_tol=1e-12):
            return after > before
        ids = proposal.subsample_indices or []
        if len(proposal.parent_program_ids) != 1 or not ids:
            return False
        parent = state.program_candidates[proposal.parent_program_ids[0]]
        return self._cheaper(parent, proposal.candidate, [self._train[index] for index in ids])



class _API(Protocol):
    def EngineConfig(self, **kwargs: object) -> object: ...
    def ReflectionConfig(self, **kwargs: object) -> object: ...
    def GEPAConfig(self, **kwargs: object) -> object: ...
    def optimize_anything(self, seed_candidate: dict[str, str], **kwargs: object) -> object: ...


def overshoot(validation: int) -> int:
    """Return the most metric calls that the last GEPA iteration spends beyond `metric_calls`.

    `validation` counts the validation runs of one candidate: the validation cases times the runs per case.
    """
    return 2 * REFLECTION_MINIBATCH + validation


def search_allowance(metric: int, validation: int) -> int:
    """Return the metric calls that GEPA can spend on proposals after the seed pass over the validation cases.

    `validation` counts the validation runs of one candidate: the validation cases times the runs per case.
    The headroom pass scores the seed on every train and validation case, and the search ceiling adds back only the
    train outcomes. The room left is `metric` less the overshoot margin and the validation outcomes.
    """
    return metric - overshoot(validation) - validation


def skip_limit(train: int) -> int:
    """Return the consecutive iterations without a new evaluation that end a search: two epochs of train minibatches.

    Each epoch puts every train case in a minibatch, so a parent with an imperfect case reflects within this limit.
    """
    return 2 * math.ceil(train / REFLECTION_MINIBATCH)


def search(seed: dict[str, str], edit: Edit, train: list[object], validation: list[object],
           evaluate: Evaluate, propose: Propose, *, metric_calls: int,
           workers: int = MAX_CONCURRENT_CALLS, stalled: Callable[[], bool] | None = None,
           spent: Callable[[], bool] | None = None, cheaper: Cheaper | None = None,
           validation_repeats: int = 1, val_policy: str = "full", val_subset: tuple[int, ...] = (),
           phases: PhaseSwitch | None = None, journey_progress: bool = False,
           phase_progress: Callable[[], tuple[int, int]] | None = None,
           perfect_winner: Callable[[], bool] | None = None) -> StopReason:
    """Run one GEPA search over `seed`, which holds only the editable components.

    `metric_calls` bounds the physical runs of the distinct candidate and case evaluations. A new train pair costs 1,
    and a new validation pair costs `validation_repeats`, because the caller runs each validation case that many times.
    GEPA scores the parent again on each minibatch, and the caller serves that repeat from its record, so a repeat
    costs 0. A result whose feedback holds `rejected` makes no live call and costs 0 too. GEPA skips reflection when the parent scores perfectly on
    the minibatch. `skip_limit` consecutive iterations without a new evaluation end the search.
    `cheaper` is set for the token objective. Then GEPA reflects on a perfect minibatch too, and a child whose minibatch
    score sum equals its parent's enters the pool when `cheaper` returns true. Otherwise a child needs a higher sum,
    except that `journey_progress` breaks exact training ties on improved required levels of failed journeys.
    `phases` needs `cheaper`. It runs a quality phase first, which accepts only a higher minibatch score sum and skips
    a minibatch of correct tasks, then a token phase with the `cheaper` tie. The quality phase ends at a stall, after
    `skip_limit` idle iterations, or at half of the live search capacity after finalist reserves:
    the search calls `phases.switch` and goes on. Replay credits do not count toward this half trigger.
    `phase_progress` supplies (new live calls, capacity after reserves); without it, local distinct GEPA runs
    and `metric_calls` set the half trigger. GEPA calls `stalled` and `spent` before each iteration and stops
    when either returns true.
    Return the first stop condition that held: `stall` when `stalled` returned true, `metric-count` when the runs reach
    `metric_calls`, `idle` after `skip_limit` iterations without a new evaluation, and `call-share` when `spent`
    returned true because the caller's live-call share is used up. GEPA ends only at a stop condition, so a GEPA that
    returns without one reads as `metric-count`.
    """
    if edit not in get_args(Edit):
        raise ValueError("edit must be prose or prose+cli")
    if not train or not validation:
        raise ValueError("search needs independent train and validation cases")
    if metric_calls < 1:
        raise ValueError("search needs at least one metric call")
    if phases is not None and cheaper is None:
        raise ValueError("search phases need the token objective")
    if journey_progress and cheaper is not None:
        raise ValueError("journey progress cannot be combined with the token objective")
    if validation_repeats < 1:
        raise ValueError("search needs at least one run per validation case")
    if val_policy not in ("full", "subset") or (val_policy == "subset" and not val_subset):
        raise ValueError("--val-policy must be full or have a validation subset")
    try:
        version = importlib.metadata.version("gepa")
    except importlib.metadata.PackageNotFoundError:
        raise ValueError("GEPA 0.1.4 is unavailable; use the bundled runner or install the experiments extra") from None
    if version != "0.1.4":
        raise ValueError("install the experiments extra with GEPA 0.1.4")
    api = cast(_API, cast(object, importlib.import_module("gepa.optimize_anything")))
    if not seed:
        raise ValueError("search has no editable components")

    lock = threading.Lock()
    evaluated: set[tuple[tuple[tuple[str, str], ...], str]] = set()
    scored: set[tuple[tuple[tuple[str, str], ...], str]] = set()
    validation_keys = {repr(example) for example in validation}
    running: dict[tuple[tuple[tuple[str, str], ...], str], Future[tuple[float, dict[str, object]]]] = {}
    runs = 0

    def score(candidate: dict[str, str], example: object) -> tuple[float, dict[str, object]]:
        nonlocal runs
        if set(candidate) != set(seed):
            raise ValueError("proposal components differ from the frozen set")
        key = (tuple(sorted(candidate.items())), repr(example))
        # GEPA can hold one case twice in a minibatch. The second request waits for the first, so a repeat stays free.
        with lock:
            evaluated.add(key)
            pending, first = running.get(key), key not in running
            if pending is None:
                pending = running[key] = Future()
        if not first:
            return pending.result()
        try:
            result = evaluate(candidate, example)
            pending.set_result(result)
        except BaseException as error:
            pending.set_exception(error)
            raise
        finally:
            with lock:
                _ = running.pop(key, None)
        if "rejected" not in result[1]:
            with lock:
                if key not in scored:
                    scored.add(key)
                    runs += validation_repeats if key[1] in validation_keys else 1
        return result

    faults: list[Exception] = []
    reason: StopReason | None = None
    idle = 0
    seen = 0

    def stop(_state: object) -> bool:
        nonlocal reason, idle, seen
        with lock:
            # A skipped minibatch, a failed proposal, or a repeated candidate adds no new evaluation.
            idle = idle + 1 if len(evaluated) == seen else 0
            seen = len(evaluated)
            idled, counted = idle >= skip_limit(len(train)), runs >= metric_calls
        live, capacity = phase_progress() if phase_progress is not None else (runs, metric_calls)
        share_spent = (phase_progress is not None and live >= capacity) or (spent is not None and spent())
        if reason is None and perfect_winner is not None and perfect_winner():
            reason = "perfect-validated-winner"
        if reason is None and phases is not None and phases.current == "quality":
            # The quality phase ends at its own triggers, not at a stall, so only the hard stops end the search here.
            reason = "metric-count" if counted else "call-share" if share_spent else None
            switching = None if reason else switch_reason(
                stalled=stalled is not None and stalled(), idled=idled, runs=live, metric_calls=capacity)
            if switching is not None:
                phases.switch(switching)
                with lock:
                    idle, seen = 0, len(evaluated)
        elif reason is None:
            if stalled is not None and stalled():
                reason = "stall"
            elif counted:
                reason = "metric-count"
            elif idled:
                reason = "idle"
            elif share_spent:
                reason = "call-share"
        return reason is not None or bool(faults)

    # GEPA turns each proposer exception into a skipped proposal. The caller's session latch re-raises a coded fault.
    # A ValueError, coded or not, is a deliberate skip. Any other exception is a defect, so it ends the search below.
    def guarded(candidate: dict[str, str], feedback: Mapping[str, Sequence[Mapping[str, object]]],
                components: list[str]) -> dict[str, str]:
        if phases is not None and phases.current == "quality" and perfect_minibatch(feedback):
            raise ValueError("the minibatch holds only correct tasks, so the quality phase skips it")
        try:
            return propose(candidate, feedback, components)
        except ValueError:
            raise
        except Exception as error:
            with lock:
                faults.append(error)
            raise

    # GEPA's own `max_metric_calls` stays unset: it counts each repeat, so free repeats would end the search.
    config = api.GEPAConfig(
        engine=api.EngineConfig(parallel=True,
                                # The clamp enforces the two-call concurrency cap.
                                max_workers=max(1, min(workers, MAX_CONCURRENT_CALLS)),
                                use_cloudpickle=False, cache_evaluation=False, raise_on_exception=True,
                                candidate_selection_strategy="pareto",
                                val_evaluation_policy=("full_eval" if val_policy == "full" else
                                                       FixedSubset(val_subset)),
                                frontier_type="hybrid",
                                acceptance_criterion=(JourneyProgress() if journey_progress
                                                      else "strict_improvement" if cheaper is None
                                                      else CheaperTie(cheaper, train) if phases is None
                                                      else PhasedAcceptance(phases, CheaperTie(cheaper, train)))),
        reflection=api.ReflectionConfig(custom_candidate_proposer=guarded, reflection_lm=None,
                                        module_selector="all", reflection_minibatch_size=REFLECTION_MINIBATCH,
                                        skip_perfect_score=cheaper is None, perfect_score=1.0),
        stop_callbacks=[stop],
    )
    with open(os.devnull, "w", encoding="utf-8") as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        _ = api.optimize_anything(seed, evaluator=score, dataset=train, valset=validation,
                                  objective="Maximize independent task correctness.", config=config)
    if faults:
        fault = faults[0]
        raise CodedError("proposer-faulted",
                         f"the proposer raised {type(fault).__name__}: {fault}; fix the cause in that error, then resume") from fault
    return reason or "metric-count"
