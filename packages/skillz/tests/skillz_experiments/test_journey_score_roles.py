"""Observe journey progress, conformance, and the strict graded score separately."""
from __future__ import annotations

import json
from dataclasses import replace
from typing import cast
from pathlib import Path

import pytest

from skillz_experiments._cases import Case, Journey, mapping
from skillz_experiments._records import DEVELOPMENT, read
from skillz_experiments.run._baseline_report import write_baseline_report
from skillz_experiments.run._record_fields import journey_progress, journey_scores

_EXPECTED = {"must": ["Preserve the handoff."], "criteria": [
    {"id": "handoff", "text": "THE agent SHALL preserve the handoff.", "must": True},
    {"id": "routing", "text": "THE agent SHALL route the request.", "must": True},
    {"id": "consent", "text": "THE agent SHALL preserve consent.", "must": True},
    {"id": "brevity", "text": "THE agent SHALL use concise prose.", "must": False},
]}


def _observed(levels: tuple[int, ...], score: float) -> dict[str, object]:
    return {"score": score, "scores": {"command": 1.0, "judge": score},
            "criteria": {name: {"level": level, "reason": "observed"}
                         for name, level in zip(("handoff", "routing", "consent", "brevity"), levels, strict=True)}}


@pytest.mark.parametrize(("changes", "conformance"), [
    ({"scores": {"command": 0, "judge": None}, "status": "gate-failed"}, "fail"),
    ({"scores": {"command": 0, "judge": None}, "status": "gate-failed", "gate_fault": "timeout"}, "unknown"),
    ({"scores": {"command": True, "judge": 0.75}}, "unknown"),
    ({"scores": {"command": 1, "judge": None}}, "unknown"),
    ({"scores": {"command": 1, "judge": 1}}, "unknown"),
    ({"status": "evaluation-failed"}, "unknown"),
    ({"criteria": {"handoff": {"level": 4}, "routing": {"level": 4}}}, "unknown"),
    ({"criteria": {"handoff": {"level": True}}}, "unknown"),
])
def test_invalid_or_incomplete_evidence_never_becomes_a_pass(changes: dict[str, object], conformance: str) -> None:
    case = Case("j", "f", "train", "Plan.", {}, _EXPECTED, "draft", True, kind="journey", journey=Journey("Plan."))
    item = _observed((4, 4, 4, 1), 0.75) | changes
    scores = journey_scores(case, item)
    assert scores["conformance"] == conformance
    assert scores["required_progress"] is None
    assert journey_scores(replace(case, split="holdout"), item) == {}
    assert journey_scores(replace(case, journey=None), item) == {}
    optional = replace(case, expected={"criteria": [{"id": "optional", "text": "THE agent SHALL use prose."}]})
    assert journey_scores(optional, item)["conformance"] == "unknown"


def test_history_and_training_require_the_numeric_grades_to_match_the_rubric() -> None:
    case = Case("j", "f", "train", "Plan.", {}, _EXPECTED, "draft", True, kind="journey", journey=Journey("Plan."))
    forged = _observed((4, 4, 4, 1), 1.0)
    assert journey_scores(case, forged)["required_progress"] is None
    assert journey_scores(case, forged)["conformance"] == "unknown"
    assert journey_progress(case, forged) == {}
    zero = _observed((1, 1, 1, 1), 0.0)
    assert journey_scores(case, zero)["required_progress"] == 0.0
    assert journey_scores(case, zero)["conformance"] == "fail"
    assert journey_progress(case, zero)["required_progress"] == 0.0


def _saved_row(tmp_path: Path, observed: list[dict[str, object]]) -> dict[str, object]:
    """Report one validation journey and one holdout journey. Return the saved development row."""
    case = Case("send", "receipt", "validation", "Hand off.", {}, _EXPECTED, "skill", True, kind="journey",
                journey=Journey("Confirm."))
    hidden = replace(case, identifier="reserved", split="holdout", family="reserved")
    run: dict[str, object] = {"exposed": ["send"], "calls": 4, "retries": 0, "budget": {"maximum": 5}, "run_id": "run",
           "contract_hash": "contract", "estimate": {"calls": 4, "seconds": 60}, "outcomes": []}
    headroom: dict[str, object] = {"families": {}, "warnings": [], "unscorable": []}
    _ = write_baseline_report(tmp_path, run, [case, hidden],
                              {"send": observed, "reserved": [_observed((4, 4, 4, 4), 1.0)] * 2}, "seed", headroom)
    data = read(tmp_path / DEVELOPMENT)
    assert "reserved" not in json.dumps(data) and "observed" not in json.dumps(data)
    rows = mapping(data["cases"])
    assert list(rows) == ["send"]
    return mapping(rows["send"])


@pytest.mark.parametrize("evidence", ["missing", "gated", "judged"])
def test_history_keeps_failures_and_unknowns_with_missing_or_full_grades(tmp_path: Path, evidence: str) -> None:
    if evidence == "judged":
        observed = [_observed((4, 4, 4, 4), 1.0) | {"decision_counts": {verdict: 1}} for verdict in ("fail", "unknown")]
    else:
        failed: dict[str, object] = {"score": 0.0, "status": "gate-failed", "scores": {"command": 0}}
        if evidence == "gated":
            failed["criteria"] = _observed((4, 4, 4, 4), 1.0)["criteria"]
        observed = [failed, failed | {"gate_fault": "timeout"}]
    pair = cast(list[dict[str, object]], _saved_row(tmp_path, observed)["journey_scores"])
    assert [trial["conformance"] for trial in pair] == ["fail", "unknown"]
    assert [trial["required_progress"] for trial in pair] == [1.0 if evidence == "judged" else None] * 2


def test_baseline_history_keeps_each_original_repeat(tmp_path: Path) -> None:
    observed = [_observed((4, 3, 4, 4), 11 / 12), _observed((4, 4, 4, 1), 0.75)]
    row = _saved_row(tmp_path, observed)
    assert row["split"] == "validation" and row["scores"] == [item["score"] for item in observed]
    assert row["journey_scores"] == [
        {"required_levels": {"handoff": 4, "routing": 3, "consent": 4},
         "required_progress": 8 / 9, "conformance": "fail", "strict_score": observed[0]["score"]},
        {"required_levels": {"handoff": 4, "routing": 4, "consent": 4},
         "required_progress": 1.0, "conformance": "pass", "strict_score": observed[1]["score"]},
    ]
