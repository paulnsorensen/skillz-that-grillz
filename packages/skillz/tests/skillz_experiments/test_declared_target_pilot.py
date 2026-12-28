"""Offline comparison only; no runner imports this pilot."""
from collections.abc import Callable, Mapping, Sequence
from fractions import Fraction
from itertools import combinations
from math import isfinite
from pathlib import Path
from statistics import mean
from typing import cast

import pytest

from skillz_experiments._records import read
from test_run_search import _start, _measure_for_search, run_search  # pyright: ignore[reportPrivateUsage]

Scores = Mapping[str, Sequence[object]]


def _score(value: object) -> Fraction:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1 or not isfinite(value):
        raise ValueError("invalid validation score")
    return Fraction(str(value))


def _shadow(target: str, families: Mapping[str, str], seed: Scores, candidate: Scores,
            repeats: int) -> tuple[Fraction, bool]:
    if target not in families or families.keys() != seed.keys() or families.keys() != candidate.keys():
        raise ValueError("incomplete validation cases")
    if repeats < 2 or any(len(row) != repeats for arm in (seed, candidate) for row in arm.values()):
        raise ValueError("incomplete validation repeats")
    before, after = ({case: tuple(map(_score, row)) for case, row in arm.items()} for arm in (seed, candidate))
    pool = before[target] + after[target]
    observed = sum(after[target])
    # With balanced labels, the candidate sum orders assignments by mean gain.
    tail = [sum(pool[i] for i in indices) >= observed for indices in combinations(range(len(pool)), repeats)]
    p = Fraction(sum(tail), len(tail))
    changes: dict[str, list[Fraction]] = {}
    for case, family in families.items():
        if family != families[target]:
            changes.setdefault(family, []).append(mean(after[case]) - mean(before[case]))
    return p, p <= Fraction(1, 20) and all(mean(group) >= -Fraction(1, 10) for group in changes.values())


def _record_scores(outcomes: Sequence[Mapping[str, object]], identity: object,
                   families: Mapping[str, str], repeats: int) -> Scores:
    by_case: dict[str, dict[int, object]] = {case: {} for case in families}
    for row in outcomes:
        if row.get("arm") != "search" or row.get("split") != "validation" or row.get("search_candidate") != identity:
            continue
        case, slot = row.get("case_id"), row.get("repeat")
        if (not isinstance(case, str) or case not in by_case or not isinstance(slot, int)
                or isinstance(slot, bool) or slot not in range(repeats) or slot in by_case[case]
                or identity is None or row.get("candidate_hash") != identity or row.get("status") == "evaluation-failed"):
            raise ValueError("invalid validation outcome")
        by_case[case][slot] = row.get("score")
    if any(len(slots) != repeats for slots in by_case.values()):
        raise ValueError("incomplete validation repeats")
    return {case: [slots[i] for i in range(repeats)] for case, slots in by_case.items()}


@pytest.mark.ac("gh-810:AC-1")
def test_runner_localized_repair_stays_in_shadow(
    tmp_path: Path, make_target: Callable[..., Path], write_draft: Callable[..., list[str]],
    approvals: Callable[..., tuple[str, int]], host_login: Path,
) -> None:
    del host_login
    target, out, state, case_hash, calls = _start(tmp_path, make_target, write_draft, approvals, families=12)
    state.score_of = lambda _text, _split: 0.0
    _measure_for_search(target, out, state, case_hash, calls, history=False)
    cases = cast(list[dict[str, str]], read(out / "cases.json")["cases"])
    families = {case["id"]: case["family"] for case in cases if case["split"] == "validation"}
    declared = "t1-0"
    assert declared in families and len(set(families.values())) > 1
    skill_path = target / "SKILL.md"
    skill = skill_path.read_bytes()
    state.case_score_of = lambda text, split, case: float(
        "improved" in text and (split == "train" or (split == "validation" and case == declared)))
    _ = run_search(target, out, state, case_hash, calls, history=False)
    path = out / "run.json"
    frozen = path.read_bytes()
    provider_calls = state.search_calls, state.invokes, state.holdout_calls
    record = read(path)
    assert cast(dict[str, object], record["validation_policy"])["repeats"] == 2
    search = cast(dict[str, object], record["search"])
    comparisons = cast(list[dict[str, object]], search["comparisons"])
    outcomes = cast(list[dict[str, object]], record["outcomes"])
    assert comparisons
    for row in comparisons:
        assert row["incumbent"] == record["seed_hash"]
        seed, candidate = (_record_scores(outcomes, row[arm], families, 2) for arm in ("incumbent", "challenger"))
        assert seed == dict.fromkeys(families, [0, 0])
        assert candidate == (dict(seed) | {declared: [1, 1]})
        assert row["delta"] == pytest.approx(1 / len(families))
        assert row["verdict"] == "inconclusive"
        assert _shadow(declared, families, seed, candidate, 2) == (Fraction(1, 6), False)
    assert "nominate_on" not in record and "best_validated" not in record
    assert record["winner_hash"] == record["seed_hash"]
    assert search["retained_seed"] is True
    assert not any(row.get("arm") == "winner" for row in outcomes)
    assert path.read_bytes() == frozen and skill_path.read_bytes() == skill
    assert (state.search_calls, state.invokes, state.holdout_calls) == provider_calls


@pytest.mark.ac("gh-810:AC-2")
@pytest.mark.parametrize(("before", "after", "p"), [
    ((0, 0), (1, 1), Fraction(1, 6)),
    ((0, 1), (0, 1), Fraction(5, 6)),
    ((0, 1), (1, 1), Fraction(1, 2)),
    ((1, 1), (0, 0), Fraction(1)),
    ((0, 0), (0, 0), Fraction(1)),
], ids=["localized", "equal-mixed", "noisy-gain", "negative", "constant-tie"])
def test_balanced_assignments_include_ties(before: tuple[int, ...], after: tuple[int, ...], p: Fraction) -> None:
    assert _shadow("repair", {"repair": "a"}, {"repair": before}, {"repair": after}, 2) == (p, False)


@pytest.mark.ac("gh-810:AC-3")
@pytest.mark.parametrize(("other", "would_nominate"), [(0.5, True), (0.4, True), (0.39, False)])
def test_three_synthetic_repeats_at_five_percent_still_require_the_other_family(
    other: float, would_nominate: bool,
) -> None:
    families = {"repair": "a", "neighbor": "b"}
    seed = {"repair": [0] * 3, "neighbor": [0.5] * 3}
    candidate = {"repair": [1] * 3, "neighbor": [other] * 3}
    assert _shadow("repair", families, seed, candidate, 3) == (Fraction(1, 20), would_nominate)


@pytest.mark.ac("gh-810:AC-4")
@pytest.mark.parametrize("bad", [None, True, "1", float("nan"), float("inf"), -0.01, 1.01])
def test_invalid_scores_are_not_coerced(bad: object) -> None:
    with pytest.raises(ValueError, match="invalid validation score"):
        _ = _shadow("repair", {"repair": "a"}, {"repair": [0, 0]}, {"repair": [bad, 1]}, 2)


@pytest.mark.ac("gh-810:AC-4")
def test_missing_cases_and_repeats_are_not_compared() -> None:
    seed = {"repair": [0, 0], "neighbor": [1, 1]}
    families = {"repair": "a", "neighbor": "b"}
    with pytest.raises(ValueError, match="incomplete validation cases"):
        _ = _shadow("repair", families, seed, {"repair": [1, 1]}, 2)
    with pytest.raises(ValueError, match="incomplete validation repeats"):
        _ = _shadow("repair", families, seed, {"repair": [1, 1], "neighbor": [1]}, 2)


@pytest.mark.ac("gh-810:AC-4")
@pytest.mark.parametrize("change", [{"repeat": 0}, {"repeat": True}, {"status": "evaluation-failed"}, {"case_id": "other"}])
def test_invalid_runner_slots_cannot_supply_evidence(change: dict[str, object]) -> None:
    row = {"arm": "search", "split": "validation", "search_candidate": "seed", "candidate_hash": "seed",
           "case_id": "repair", "repeat": 0, "score": 0}
    with pytest.raises(ValueError, match="invalid validation outcome"):
        _ = _record_scores([row, row | {"repeat": 1} | change], "seed", {"repair": "a"}, 2)
    with pytest.raises(ValueError, match="incomplete validation repeats"):
        _ = _record_scores([row], "seed", {"repair": "a"}, 2)


@pytest.mark.ac("gh-810:AC-4")
@pytest.mark.parametrize("candidate", [{}, {"candidate_hash": "other"}], ids=["absent", "mismatched"])
def test_validation_identity_must_match_comparison(candidate: dict[str, str]) -> None:
    row = {"arm": "search", "split": "validation", "search_candidate": "seed", "case_id": "repair", "score": 0}
    with pytest.raises(ValueError, match="invalid validation outcome"):
        _ = _record_scores([row | {"repeat": 0, "candidate_hash": "seed"}, row | {"repeat": 1} | candidate],
                           "seed", {"repair": "a"}, 2)
