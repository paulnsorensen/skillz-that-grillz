"""Under `--val-policy subset` the stall rule judges the subset cases, which the search scores."""
from __future__ import annotations

import random
import threading
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import cast

import pytest

from skillz_experiments.run._phase_record import PhaseRecord
from skillz_experiments.run._state import RunState

CASES = ["v1", "v2", "v3", "v4"]
SEED = 7
SUBSET = [CASES[index] for index in sorted(random.Random(SEED).sample(range(len(CASES)), (len(CASES) + 1) // 2))]


@dataclass
class _State:
    record: dict[str, object]
    outcomes: list[dict[str, object]]
    lock: threading.RLock = field(default_factory=threading.RLock)
    statistics: SimpleNamespace = field(default_factory=lambda: SimpleNamespace(min_gain=0.0))

    def cases_for(self, split: str) -> list[SimpleNamespace]:
        assert split == "validation"
        return [SimpleNamespace(identifier=case) for case in CASES]

    def checkpoint(self) -> None:
        pass


def _rows(candidate: str, cases: list[str], score: float) -> list[dict[str, object]]:
    return [{"arm": "search", "split": "validation", "case_id": case, "search_candidate": candidate, "score": score,
             "repeat": repeat} for case in cases for repeat in range(2)]


def _reflection(proposed: str) -> dict[str, object]:
    return {"arm": "search", "split": "reflection", "proposed": proposed}


def _record(policy: str, outcomes: list[dict[str, object]], objective: str = "quality") -> PhaseRecord:
    record: dict[str, object] = {"val_policy": policy, "split_seed": SEED, "objective": objective}
    return PhaseRecord(cast(RunState, cast(object, _State(record, outcomes))))


@pytest.mark.ac("gh-737:AC-1")
def test_a_proposal_that_gains_on_the_subset_is_progress_under_subset() -> None:
    outcomes = [*_rows("seed", CASES, 0.5), _reflection("child"), *_rows("child", SUBSET, 0.75)]
    assert _record("subset", outcomes).stall().streak == 0


@pytest.mark.ac("gh-737:AC-1")
def test_the_same_proposal_is_a_stall_under_full_because_it_lacks_a_full_mean() -> None:
    outcomes = [*_rows("seed", CASES, 0.5), _reflection("child"), *_rows("child", SUBSET, 0.75)]
    assert _record("full", outcomes).stall().streak == 1


@pytest.mark.ac("gh-737:AC-2")
def test_a_run_of_subset_gains_does_not_reach_the_stop_level() -> None:
    outcomes = [*_rows("seed", CASES, 0.25)]
    for index in range(8):
        outcomes += [_reflection(f"c{index}"), *_rows(f"c{index}", SUBSET, 0.5 + index * 0.0625)]
    assert _record("subset", outcomes).stall().level != "stop"


@pytest.mark.ac("gh-737:AC-2")
def test_a_run_of_subset_proposals_without_gain_still_stops() -> None:
    outcomes = [*_rows("seed", CASES, 0.5)]
    for index in range(8):
        outcomes += [_reflection(f"c{index}"), *_rows(f"c{index}", SUBSET, 0.5)]
    assert _record("subset", outcomes).stall().level == "stop"


@pytest.mark.ac("gh-737:AC-3")
def test_a_finalist_completed_on_every_case_still_counts_under_subset() -> None:
    outcomes = [*_rows("seed", CASES, 0.5), _reflection("child"), *_rows("child", CASES, 0.75)]
    assert _record("subset", outcomes).stall().streak == 0


@pytest.mark.ac("gh-737:AC-3")
def test_a_phased_run_keeps_its_reflection_count_under_subset() -> None:
    outcomes = [*_rows("seed", CASES, 0.5), _reflection("a"), *_rows("a", SUBSET, 0.5), _reflection("b"),
                *_rows("b", SUBSET, 0.5)]
    record = _record("subset", outcomes, "quality-then-tokens")
    record.open()
    record.switch("stall")
    outcomes += [_reflection("c"), *_rows("c", SUBSET, 0.75)]
    assert record.stall().streak == 0
