"""The token fields and the `neg_tokens_if_held` objective score of one GEPA evaluation (gh-757, AC-6 to AC-8).

The score of a search case is `-min(tokens / seed_tokens, 2)` when the candidate holds the seed score on that case.
Else it is the penalty `-2 * (N + 1)`, where N counts the search cases with a known seed token count. The penalty is
below every held score on all N cases, so a candidate that holds more cases gets the higher mean, whatever its tokens.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from typing import cast, final

from skillz_experiments._cases import Case
from skillz_experiments.evaluation import task_tokens
from skillz_experiments.run._leaderboard import Leaderboard
from skillz_experiments.run._match import matches
from skillz_experiments.run._outcomes import is_failed, is_unscored, mean_tokens
from skillz_experiments.run._state import RunState
from skillz_experiments.search import unit_score

RATIO_CAP = 2.0
OBJECTIVE = "neg_tokens_if_held"
SCORES_KEY = "Scores (Higher is Better)"
TOKEN_OBJECTIVES = ("tokens", "quality-then-tokens")


def neg_tokens_if_held(score: float, tokens: float | None, seed: tuple[float, float], known: int) -> float:
    """Return the objective score of one case. `seed` is the seed score and seed tokens on the case."""
    seed_score, seed_tokens = seed
    if tokens is None or (score < seed_score and not math.isclose(score, seed_score)):
        return -RATIO_CAP * (known + 1)
    return -min(tokens / seed_tokens, RATIO_CAP)


def prompt_feedback(feedback: Mapping[str, Sequence[Mapping[str, object]]]) -> dict[str, list[Mapping[str, object]]]:
    """Return the reflective records without the unscored ones and without the GEPA objective scores."""
    return {name: [{key: value for key, value in item.items() if key != SCORES_KEY} for item in items
                   if not is_unscored(item)] for name, items in feedback.items()}


@final
class TokenObjective:
    """The token fields and objective scores of the search evaluations of one run."""

    def __init__(self, state: RunState, search_outcomes: Callable[[], list[dict[str, object]]]) -> None:
        self._state = state
        self._outcomes = search_outcomes
        self._seed: dict[str, tuple[float, float]] | None = None

    @property
    def enabled(self) -> bool:
        return self._state.record.get("objective") in TOKEN_OBJECTIVES

    def _baseline(self) -> dict[str, tuple[float, float]]:
        """Return the seed score and mean task tokens per search case that has a known seed count. The caller holds the lock."""
        if self._seed is None:
            seen: dict[str, list[dict[str, object]]] = {}
            for item in self._outcomes():
                if item.get("search_candidate") == self._state.seed.identity and not is_failed(item):
                    seen.setdefault(cast(str, item["case_id"]), []).append(item)
            found = {case: (math.fsum(unit_score(item["score"]) for item in items) / len(items),
                            mean_tokens([task_tokens(item) for item in items])) for case, items in seen.items()}
            self._seed = {case: (score, tokens) for case, (score, tokens) in found.items() if tokens and tokens > 0}
        return self._seed

    def result(self, case: Case, score: float, feedback: dict[str, object],
               results: Sequence[Mapping[str, object]] = ()) -> tuple[float, dict[str, object]]:
        """Return `score` and `feedback` with the token fields and, for a token objective, the objective score.

        `task_tokens` is the mean over the scored outcomes in `results`. `incumbent_task_tokens` is the mean over the
        scored search outcomes of the incumbent on `case`. A field with an unknown count stays out.
        """
        state = self._state
        counted = bool(results) and not is_unscored(feedback)
        fields: dict[str, object] = {}
        with state.lock:
            if counted and state.statistics.token_rule:
                incumbent = Leaderboard(state).best_identity()
                theirs = [item for item in self._outcomes() if matches(item, candidate=incumbent, case_id=case.identifier)]
                means = {"task_tokens": results, "incumbent_task_tokens": theirs}
                found = {name: mean_tokens([task_tokens(item) for item in items if not is_failed(item)])
                         for name, items in means.items()}
                fields = {name: value for name, value in found.items() if value is not None}
            baseline = self._baseline() if self.enabled else {}
        seed = baseline.get(case.identifier)
        if seed is None:
            return score, feedback | fields
        tokens = cast(float | None, fields.get("task_tokens")) if counted else None
        return score, feedback | fields | {"scores": {OBJECTIVE: neg_tokens_if_held(score, tokens, seed, len(baseline))}}
