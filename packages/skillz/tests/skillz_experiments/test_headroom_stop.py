"""The quality-search refusal explains which visible families stopped the run."""
from __future__ import annotations

from pathlib import Path

import pytest

from skillz_experiments._cases import Case
from skillz_experiments._records import write
from skillz_experiments.run import Stop
from skillz_experiments.run._continuation import approve_search
from skillz_experiments.run._headroom import seed_headroom


def _stop(tmp_path: Path, validation_score: float) -> Stop:
    cases = [Case("train", "current-behavior", "train", "request", {}, None, "test", True),
             Case("val", "known-gap", "validation", "request", {}, None, "test", True)]
    measured: dict[str, list[dict[str, object]]] = {
        "train": [{"score": 0.90}, {"score": 0.90}],
        "val": [{"score": validation_score}, {"score": validation_score}],
    }
    headroom = seed_headroom(cases, measured, {}, expects_saturation=False)
    baseline = {"search": "not-run", "holdout_gate": "not-run"}
    write(tmp_path / "report.json", baseline)
    with pytest.raises(Stop) as stopped:
        approve_search({"headroom": headroom}, tmp_path, approval=None, configuration=None)
    assert stopped.value.code == "cases-too-easy"
    assert stopped.value.data["baseline"] == baseline
    return stopped.value


@pytest.mark.ac("gh-809:AC-1")
def test_mixed_stop_names_both_groups_and_recommends_a_regression_suite(tmp_path: Path) -> None:
    stop = _stop(tmp_path, validation_score=0.50)
    assert "mixed" in str(stop)
    assert "Passing families: current-behavior (train) mean 0.90" in str(stop)
    assert "Failing families: known-gap (validation) mean 0.50" in str(stop)
    assert "move the passing families into their own regression suite" in str(stop)
    assert stop.data["suite"] == "mixed"
    assert stop.data["family_groups"] == {
        "train": {"passing": ["current-behavior"], "failing": []},
        "validation": {"passing": [], "failing": ["known-gap"]},
    }
    assert "move the passing families into their own regression suite" in str(stop.data["next"])


@pytest.mark.ac("gh-809:AC-2")
def test_all_saturated_stop_names_both_groups_without_advice_to_split(tmp_path: Path) -> None:
    stop = _stop(tmp_path, validation_score=1.0)
    assert "all-saturated" in str(stop)
    assert "Passing families: current-behavior (train) mean 0.90; known-gap (validation) mean 1.00" in str(stop)
    assert "Failing families: none" in str(stop)
    assert "regression suite" not in str(stop)
    assert stop.data["suite"] == "all-saturated"
    assert stop.data["family_groups"] == {
        "train": {"passing": ["current-behavior"], "failing": []},
        "validation": {"passing": ["known-gap"], "failing": []},
    }
    assert "regression suite" not in str(stop.data["next"])
