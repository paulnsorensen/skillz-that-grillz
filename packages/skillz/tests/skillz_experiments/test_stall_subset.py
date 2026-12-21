"""Under `--val-policy subset` the stall rule judges the subset cases, which the search scores."""
from __future__ import annotations

import random
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from skillz_experiments.run._phase_record import PhaseRecord
from skillz_experiments.run._state import RunState
from test_run_search import STALL, _start, run_search  # pyright: ignore[reportPrivateUsage]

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


@pytest.mark.ac("gh-737:AC-2")
def test_a_finalist_completed_on_every_case_still_counts_under_subset() -> None:
    outcomes = [*_rows("seed", CASES, 0.5), _reflection("child"), *_rows("child", CASES, 0.75)]
    assert _record("subset", outcomes).stall().streak == 0


@pytest.mark.ac("gh-737:AC-2")
def test_a_phased_run_counts_each_proposal_of_the_token_phase_under_subset() -> None:
    outcomes = [*_rows("seed", CASES, 0.5), _reflection("a"), *_rows("a", SUBSET, 0.5), _reflection("b"),
                *_rows("b", SUBSET, 0.5)]
    record = _record("subset", outcomes, "quality-then-tokens")
    record.open()
    record.switch("stall")
    # The first proposal of the token phase gives no gain. A phase window that drops it reports a streak of 0.
    outcomes += [_reflection("c"), *_rows("c", SUBSET, 0.5)]
    assert record.stall().streak == 1
    outcomes += [_reflection("d"), *_rows("d", SUBSET, 0.75)]
    assert record.stall().streak == 0


@pytest.mark.usefixtures("cheap_record_writes")
@pytest.mark.ac("gh-737:AC-1")
def test_a_real_subset_run_reports_no_stall_while_each_proposal_gains_on_the_subset(
        tmp_path: Path, make_target: Callable[..., Path], write_draft: Callable[..., list[str]],
        approvals: Callable[..., tuple[str, int]]) -> None:
    target, out, state, case_hash, calls = _start(tmp_path, make_target, write_draft, approvals)

    def rising(text: str, _split: str) -> float:
        """Score the seed at 0.2 and proposal N at 0.2 + N / 10, so each proposal gains on every case."""
        return min(1.0, 0.2 + int(text.split()[1]) / 10) if text.startswith("improved") else 0.2

    state.score_of = rising
    _ = run_search(target, out, state, case_hash, calls, val_policy="subset")
    heads = [prompt.split("\n", 1)[0] for prompt in state.prompts]
    assert len(heads) >= 3
    assert all(f"{STALL}0." in head for head in heads)
