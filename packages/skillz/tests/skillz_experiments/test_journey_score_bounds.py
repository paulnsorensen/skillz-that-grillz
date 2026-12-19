"""Check saved score bounds against the original journey rubric."""
from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from test_development_check import check_draft
from test_journey_score_roles import write_scored_history

from skillz_experiments._cases import Criterion, mapping
from skillz_experiments._graders import score_levels
from skillz_experiments._records import DEVELOPMENT, read, write
from skillz_experiments.proof._regrade import within_score_bounds


def assert_impossible_score_rejected(
        tmp_path: Path, target: Path, draft: Path, forged: float, *, status: str) -> None:
    args = ("--baseline", str(tmp_path), "--case", "send")
    result = check_draft(target, draft, *args)
    history = mapping(mapping(mapping(result["cases"])["send"])["baseline"])
    assert history["status"] == status

    data = read(tmp_path / DEVELOPMENT)
    row = mapping(mapping(data["cases"])["send"])
    trial = cast(list[dict[str, object]], row["journey_scores"])[1]
    assert trial["required_progress"] is not None
    cast(list[float], row["scores"])[1] = trial["strict_score"] = forged
    write(tmp_path / DEVELOPMENT, data)
    rejected = check_draft(target, draft, *args, "--check-proofs", code=1)
    assert "strict_score" in str(rejected["error"])
    assert not (tmp_path / "grader-ran").exists()


@pytest.mark.ac("gh-819:AC-2")
@pytest.mark.parametrize(("levels", "score", "forged"), [
    ((4, 4, 4, 1), 0.75, 0.0),
    ((1, 1, 1, 4), 0.0, 1.0),
    ((4, 4, 4, 1), 0.75, 0.5),
    ((4, 3, 4, 4), 11 / 12, 0.95),
    ((4, 4, 4, 2), 5 / 6, 0.8),
    ((4, 4, 4, 3), 11 / 12, 0.9),
])
def test_impossible_strict_score_stops_before_proofs(
        tmp_path: Path, levels: tuple[int, ...], score: float, forged: float) -> None:
    target, draft = write_scored_history(tmp_path, levels, score)
    assert_impossible_score_rejected(tmp_path, target, draft, forged, status="recorded")


@pytest.mark.ac("gh-819:AC-2")
def test_optional_grades_allow_rounding_but_not_fractional_points() -> None:
    criteria = (Criterion("handoff", "THE agent SHALL hand off.", must=True),
                Criterion("tone", "THE agent SHALL be polite."),
                Criterion("brevity", "THE agent SHALL be concise."))
    required = {"handoff": 4}
    # The grader's mean can scale back to 6.999999999999999 points instead of 7.
    score = score_levels(criteria, required | {"tone": 3, "brevity": 3})
    assert within_score_bounds(criteria, required, score)
    assert not within_score_bounds(criteria, required, 0.8)
    assert within_score_bounds(None, required, 0.8)
