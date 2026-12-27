"""Check saved score bounds when the current journey rubric has changed."""
from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest

from test_journey_score_bounds import assert_impossible_score_rejected
from test_journey_score_roles import write_scored_history

from skillz_experiments._cases import mapping
from skillz_experiments._records import write


@pytest.mark.ac("gh-819:AC-2")
@pytest.mark.parametrize(("levels", "score", "forged"), [
    ((4, 4, 4, 1), 0.75, 0.0),
    ((1, 1, 1, 4), 0.0, 1.0),
    ((4, 2, 4, 4), 0.0, 0.5),
    ((4, 3, 4, 4), 11 / 12, 1.0),
])
def test_impossible_strict_score_stops_before_grading_after_rubric_change(
        tmp_path: Path, levels: tuple[int, ...], score: float, forged: float) -> None:
    target, draft = write_scored_history(tmp_path, levels, score)
    cases = cast(list[dict[str, object]], json.loads(draft.read_text()))
    expected = mapping(cases[0]["expected"])
    # The current rubric no longer has the optional check that reduced the first score.
    expected["criteria"] = cast(list[object], expected["criteria"])[:-1]
    write(draft, cases)
    assert_impossible_score_rejected(tmp_path, target, draft, forged, status="case-changed")
