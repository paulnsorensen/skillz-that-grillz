"""The two phases of a quality-then-tokens search: the switch seam, the acceptance, and the switch triggers."""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Literal, Protocol, final

Phase = Literal["quality", "tokens"]


class Proposal(Protocol):
    """The fields of a GEPA 0.1.4 `CandidateProposal` that an acceptance reads."""
    candidate: dict[str, str]
    parent_program_ids: list[int]
    subsample_indices: list[int] | None
    subsample_scores_before: list[float] | None
    subsample_scores_after: list[float] | None


class State(Protocol):
    program_candidates: list[dict[str, str]]


class Acceptance(Protocol):
    def should_accept(self, proposal: Proposal, state: State) -> bool: ...


class PhaseSwitch(Protocol):
    """The caller's record of the current phase. The search reads `current` and calls `switch` once, at the switch."""

    @property
    def current(self) -> Phase: ...

    def switch(self, reason: str) -> None: ...


@final
class PhasedAcceptance:
    """The GEPA acceptance of a phased search. It reads the phase for each proposal.

    The quality phase accepts a child whose minibatch score sum is higher than its parent's. The token phase asks `tokens`.
    """

    def __init__(self, phases: PhaseSwitch, tokens: Acceptance) -> None:
        self._phases = phases
        self._tokens = tokens

    def should_accept(self, proposal: Proposal, state: State) -> bool:
        if self._phases.current == "tokens":
            return self._tokens.should_accept(proposal, state)
        return math.fsum(proposal.subsample_scores_after or []) > math.fsum(proposal.subsample_scores_before or [])


def perfect_minibatch(feedback: Mapping[str, Sequence[Mapping[str, object]]]) -> bool:
    """Return whether every record of GEPA's reflective dataset is a correct task. An unscored record is not."""
    records = [record for items in feedback.values() for record in items]
    return bool(records) and all(
        isinstance(correct, (int, float)) and correct >= 1.0 for correct in (record.get("task_correct") for record in records))


def switch_reason(*, stalled: bool, idled: bool, runs: int, metric_calls: int) -> str | None:
    """Return why the quality phase ends, or None. The stall comes first, then idle iterations, then half the allowance."""
    if stalled:
        return "stall"
    if idled:
        return "idle"
    return "half-allowance" if 2 * runs >= metric_calls else None
