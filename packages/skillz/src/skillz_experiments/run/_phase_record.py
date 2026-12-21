"""The recorded search phases of a `quality-then-tokens` run, and the stall signal of the current phase.

The record `search_phases` lists the phases in order. Each entry holds the phase, the count of recorded outcomes when
it began, and for a token phase the reason of the switch. A resume reads the current phase from it.
"""
from __future__ import annotations

from typing import Literal, cast, final

from skillz_experiments.run._outcomes import stall_observations
from skillz_experiments.run._plan import VALIDATION_REPEATS
from skillz_experiments.run._record_fields import subset_indices
from skillz_experiments.run._state import RunState
from skillz_experiments.search import Signal, assess, is_reflection, is_search_validation

PHASED = "quality-then-tokens"
Phase = Literal["quality", "tokens"]


@final
class PhaseRecord:
    """The phase record of one run. It implements the `PhaseSwitch` protocol of the search engine."""

    def __init__(self, state: RunState) -> None:
        self._state = state

    @property
    def enabled(self) -> bool:
        return self._state.record.get("objective") == PHASED

    def _entries(self) -> list[dict[str, object]]:
        found = self._state.record.get("search_phases")
        return cast(list[dict[str, object]], found) if isinstance(found, list) else []

    @property
    def current(self) -> Phase:
        entries = self._entries()
        return cast(Phase, entries[-1]["phase"]) if entries else "quality"

    def open(self) -> None:
        """Start the record on the first search call, in the token phase when the seed is saturated.

        A resume keeps the recorded phases. A quality phase that the stall signal already ended switches at once.
        """
        if not self.enabled:
            return
        state = self._state
        with state.lock:
            if not self._entries():
                headroom = state.record.get("headroom")
                saturated = isinstance(headroom, dict) and cast(dict[str, object], headroom).get("verdict") == "too-easy"
                state.record["search_phases"] = []
                self._append("tokens" if saturated else "quality", "saturated-seed" if saturated else None)
            if self.current == "quality" and self.stall().level == "stop":
                self.switch("stall")

    def switch(self, reason: str) -> None:
        """End the quality phase for `reason`. The pool stays and the search goes on."""
        with self._state.lock:
            if self.current == "quality":
                self._append("tokens", reason)

    def _append(self, phase: Phase, reason: str | None) -> None:
        state = self._state
        entry: dict[str, object] = {"phase": phase, "began": len(state.outcomes)}
        self._entries().append(entry | ({} if reason is None else {"switch_reason": reason}))
        state.checkpoint()

    def stall(self) -> Signal:
        """Return the stall signal of the current phase from the recorded outcomes. The caller holds the lock.

        A phased run counts only the proposals after the start of the current phase. The token phase counts a cheaper tie.
        Under `--val-policy subset` the search scores only the subset cases, so the rule judges those cases.
        """
        state = self._state
        cases = [case.identifier for case in state.cases_for("validation")]
        seed = state.record.get("split_seed")
        subset = state.record.get("val_policy", "full") == "subset" and type(seed) is int
        validation = {cases[index] for index in subset_indices(cast(int, seed), len(cases))} if subset else set(cases)
        outcomes = [item for item in state.outcomes if not is_search_validation(item) or item["case_id"] in validation] \
            if subset else state.outcomes
        phased = self.enabled
        cheaper = state.record.get("objective") == "tokens" or (phased and self.current == "tokens")
        found = stall_observations(outcomes, validation, VALIDATION_REPEATS, cheaper=cheaper)
        if phased and self._entries():
            began = cast(int, self._entries()[-1]["began"])
            found = found[sum(1 for item in state.outcomes[:began] if is_reflection(item)):]
        return assess(found, band=state.statistics.min_gain)
