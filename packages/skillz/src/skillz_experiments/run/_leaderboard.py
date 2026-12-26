"""The validation leaderboard of the search: the incumbent, and the 2-SE rule of the holdout gate that replaces it.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace as with_fields
from typing import cast, final

from skillz_experiments._candidate import Candidate, candidate_files
from skillz_experiments._cases import Case
from skillz_experiments.evaluation import task_tokens
from skillz_experiments.gate import Verdict, holdout_deltas, verdict
from skillz_experiments.run._nomination import nomination
from skillz_experiments.run._outcomes import mean_tokens
from skillz_experiments.run._record_fields import text_field
from skillz_experiments.run._resume import frozen_statistics, implicit_token_policy
from skillz_experiments.run._state import RunState
from skillz_experiments.run._plan import VALIDATION_REPEATS
from skillz_experiments.search import complete_means, scored_runs, unit_score, validation_complete

# A challenger replaces the incumbent only on these verdicts of the holdout gate rule.
REPLACES = ("promote", "promote-cheaper")


@final
class Leaderboard:
    """Keep the incumbent of the search: the seed, until a challenger passes the 2-SE rule against it.

    `keep_if_best` takes the session lock. The read methods take no lock.
    """

    def __init__(self, state: RunState) -> None:
        self._state = state

    def validation_ids(self) -> list[str]:
        return [case.identifier for case in self._state.cases_for("validation")]

    def best_identity(self) -> str:
        """Return the recorded identity of the incumbent: the `best_validated` candidate, else the seed.

        The recorded identity includes the rebuilt `.pyz` of each own target, so it matches the `search_candidate` of its outcomes.
        """
        kept = self._kept()
        return self._state.seed.identity if kept is None else text_field(kept, "identity")

    def _kept(self) -> dict[str, object] | None:
        kept = self._state.record.get("best_validated")
        return cast(dict[str, object], kept) if isinstance(kept, dict) else None

    def keep_if_best(self, candidate: Candidate, case: Case) -> None:
        """Compare a challenger with the incumbent once both complete every validation repeat. The record stays small.

        Report the normal holdout rule for every pair. An experimental nomination instead compares
        each challenger to the fixed seed and ranks eligible repairs by strict validation mean.
        """
        state = self._state
        if case.split != "validation" or candidate.identity == state.seed.identity:
            return
        with state.lock:
            validation = self.validation_ids()
            target = state.record.get("nominate_on")
            incumbent = state.seed.identity if isinstance(target, str) else self.best_identity()
            challenger = candidate.identity
            if challenger == incumbent or not all(validation_complete(state.outcomes, identity, validation, VALIDATION_REPEATS)
                                                  for identity in (challenger, incumbent)):
                return
            comparisons = self._comparisons()
            if any(item.get("challenger") == challenger and item.get("incumbent") == incumbent for item in comparisons):
                return
            result = self._compare(incumbent, challenger, validation)
            comparison: dict[str, object] = {"challenger": challenger, "incumbent": incumbent, "verdict": result.verdict,
                                             "delta": result.delta, "se": result.se, "reasons": list(result.reasons)}
            replace = result.verdict in REPLACES
            mean = None
            if replace or isinstance(target, str):
                mean = complete_means(state.outcomes, set(validation), VALIDATION_REPEATS).get(challenger)
            if isinstance(target, str):
                decision = nomination(state.cases_for("validation"), state.outcomes, target, incumbent, challenger)
                comparison["nomination"] = decision
                kept = self._kept()
                replace = (decision["eligible"] is True and result.verdict != "reject" and mean is not None
                           and (kept is None or mean > unit_score(kept["mean"])))
                decision["selected"] = replace
            comparisons.append(comparison)
            if replace:
                state.record["best_validated"] = {"identity": challenger, "mean": mean, "comparison": comparison,
                                                  "files": {name: candidate.files[name] for name in state.seed.editable}}
            state.checkpoint()

    def _comparisons(self) -> list[dict[str, object]]:
        """Return the `search.comparisons` list of the record, created empty. The caller holds the lock."""
        search = cast(dict[str, object], self._state.record.setdefault("search", {}))
        return cast(list[dict[str, object]], search.setdefault("comparisons", []))

    def _compare(self, incumbent: str, challenger: str, validation: list[str]) -> Verdict:
        """Return the gate verdict of `challenger` against `incumbent` on the scored validation repeats.

        The tokens of a case pair the mean task tokens of the scored repeats of each arm. The planned cases are the
        validation cases, so the coverage rule of the gate runs when failed repeats leave cases unscored.
        """
        state = self._state
        runs = scored_runs(state.outcomes)
        implicit = implicit_token_policy(state.record) is not None

        def scores(identity: str) -> dict[str, list[float]]:
            return {name: [unit_score(by_repeat[index]["score"]) for index in sorted(by_repeat)]
                    for name, by_repeat in runs.get(identity, {}).items() if name in validation}

        def tokens(identity: str, name: str) -> float | None:
            by_repeat: Mapping[int, Mapping[str, object]] = runs.get(identity, {}).get(name, {})
            slots = (by_repeat[index] for index in range(VALIDATION_REPEATS)) if implicit else by_repeat.values()
            return mean_tokens([task_tokens(item) for item in slots], positive_only=implicit)

        paired = holdout_deltas(scores(incumbent), scores(challenger))
        families = {case.identifier: case.family for case in state.cases_for("validation")}
        def compare(*, quality_only: bool = False) -> Verdict:
            return verdict(paired.deltas, thresholds=frozen_statistics(state.record) if quality_only else state.statistics,
                           families=families, se_floor=paired.se_floor, planned=len(validation),
                           tokens=None if quality_only else
                           {name: (tokens(incumbent, name), tokens(challenger, name)) for name in paired.deltas})

        if not implicit:
            return compare()
        phases = cast(list[dict[str, object]], state.record.get("search_phases", []))
        # We have no holdout budget for a third arm. Do not replace a quality winner with a cheaper tie.
        if incumbent != state.seed.identity or not phases or phases[-1]["phase"] != "tokens":
            return compare(quality_only=True)
        if any(index not in runs.get(identity, {}).get(name, {})
               for identity in (incumbent, challenger) for name in validation for index in range(VALIDATION_REPEATS)):
            return compare(quality_only=True)
        result = compare()
        if "unknown-usage" in result.reasons and (quality := compare(quality_only=True)).verdict == "promote":
            return with_fields(quality, reasons=(*quality.reasons, "unknown-usage", "quality-only"))
        return result

    def perfect_winner(self) -> bool:
        """Stop only when the implicit policy cannot replace the validated non-seed winner."""
        state = self._state
        with state.lock:
            kept = self._kept()
            if implicit_token_policy(state.record) is None or kept is None or kept.get("mean") != 1.0:
                return False
            identity = text_field(kept, "identity")
            validation = self.validation_ids()
            runs = scored_runs(state.outcomes).get(identity, {})
            return identity != state.seed.identity and bool(validation) and all(
                (row := runs.get(name, {}).get(index)) is not None and unit_score(row["score"]) == 1.0
                for name in validation for index in range(VALIDATION_REPEATS))

    def best_validated(self) -> Candidate:
        """Return the incumbent: the `best_validated` candidate, else the seed."""
        kept = self._kept()
        seed = self._state.seed
        return seed if kept is None else seed.changed(candidate_files(kept.get("files")))