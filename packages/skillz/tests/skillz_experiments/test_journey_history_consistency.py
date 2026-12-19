"""Reject contradictory journey history before checking proofs."""
from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest

from test_development_check import check_draft
from test_journey_score_roles import write_scored_history

from skillz_experiments._cases import mapping
from skillz_experiments._records import DEVELOPMENT, read, write


@pytest.mark.ac("gh-819:AC-2")
@pytest.mark.parametrize("changed", ["neither", "case", "skill"])
@pytest.mark.parametrize("field", ["strict_score", "required_progress", "conformance"])
def test_inconsistent_journey_history_stops_before_proofs(tmp_path: Path, changed: str, field: str) -> None:
    target, draft = write_scored_history(tmp_path, (4, 3, 4, 4), 11 / 12)
    if changed == "case":
        cases = cast(list[dict[str, object]], json.loads(draft.read_text()))
        cases[0]["request"] = "Different request."
        write(draft, cases)
    elif changed == "skill":
        skill = target / "SKILL.md"
        _ = skill.write_text(skill.read_text() + "\nNew instructions.\n")
    data = read(tmp_path / DEVELOPMENT)
    row = mapping(mapping(data["cases"])["send"])
    first, last = cast(list[dict[str, object]], row["journey_scores"])
    if field == "strict_score":
        cast(list[float], row["scores"]).reverse()
    elif field == "required_progress":
        first[field] = 0
    else:
        last[field] = "pass"
    write(tmp_path / DEVELOPMENT, data)
    result = check_draft(target, draft, "--baseline", str(tmp_path), "--check-proofs", code=1)
    assert field in str(result["error"])
    assert not (tmp_path / "grader-ran").exists()
