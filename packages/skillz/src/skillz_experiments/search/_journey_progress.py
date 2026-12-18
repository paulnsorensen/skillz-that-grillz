"""A second comparison for fully judged, tied journey failures. Never a validation score."""
from __future__ import annotations

from typing import Protocol, cast, final

from skillz_experiments.search._phases import Proposal, State


class Evaluation(Protocol):
    # GEPA 0.1.4 keeps the evaluator's feedback in minibatch order on each side of the proposal.
    trajectories: list[dict[str, object]] | None


class _Proposal(Proposal, Protocol):
    eval_before: Evaluation | None
    eval_after: Evaluation | None


@final
class JourneyProgress:
    """Keep strict quality gains. Break a case-for-case tie only on required progress without a regression."""

    def should_accept(self, proposal: _Proposal, state: State) -> bool:
        del state
        before = proposal.subsample_scores_before or []
        after = proposal.subsample_scores_after or []
        if before != after:
            return sum(after) > sum(before)
        if 0 not in before or proposal.eval_before is None or proposal.eval_after is None:
            return False
        parents = proposal.eval_before.trajectories or []
        children = proposal.eval_after.trajectories or []
        if not len(parents) == len(children) == len(before):
            return False
        improved = False
        for score, parent, child in zip(before, parents, children, strict=True):
            if "case_id" not in parent or parent["case_id"] != child.get("case_id"):
                return False
            old = cast(dict[str, int] | None, parent.get("required_levels"))
            new = cast(dict[str, int] | None, child.get("required_levels"))
            if old is None or new is None or old.keys() != new.keys() or any(new[k] < old[k] for k in old):
                return False
            # After ruling out losses, any changed level raises the mean required progress.
            if score == 0 and new != old:
                improved = True
        return improved
