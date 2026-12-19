"""Observe journey progress, conformance, and the strict graded score separately."""
from __future__ import annotations

import json
import sys
from dataclasses import replace
from typing import cast
from pathlib import Path

import pytest

from test_case_proof_cli import SCRIPT, proof_target
from test_development_check import check_draft

from skillz_experiments import _cli
from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, Journey, loads_untrusted, mapping
from skillz_experiments._contract import load_contract
from skillz_experiments._intake import load_draft
from skillz_experiments._records import DEVELOPMENT, read, write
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


def _write_history(tmp_path: Path, observed: list[dict[str, object]]) -> tuple[Path, Path]:
    target, draft_path = proof_target(tmp_path)
    contract_path = target / "evals/autoimprove.json"
    document = read(contract_path)
    script = f"from pathlib import Path\nPath({str(tmp_path / 'grader-ran')!r}).touch()\n" + SCRIPT
    document["kinds"] = {"journey": {"grader": "journey", "argv": [sys.executable, "-c", script],
                                    "rubric": "Grade the journey."}}
    write(contract_path, document)
    contract = load_contract(target)
    seed = Candidate.capture(target, [], contract).identity
    proof = {side: f"evals/proofs/a-0/{side}" for side in ("pass", "fail")}
    for folder in proof.values():
        (target / folder / "trace").mkdir()
        _ = (target / folder / "trace/events.jsonl").write_text("{}\n")
    draft = {"id": "send", "family": "receipt", "kind": "journey", "request": "Hand off.",
             "brief": "Confirm.", "expected": _EXPECTED, "source": "skill", "proof": proof}
    write(draft_path, [draft, draft | {"id": "reserved", "family": "reserved"}])
    entry, _ = load_draft(draft_path, contract.journey_kinds(), False)
    case = Case(entry.identifier, entry.family, "validation", entry.request, entry.files,
                entry.expected, entry.source, True, kind="journey", journey=entry.journey)
    hidden = replace(case, identifier="reserved", split="holdout", family="reserved")
    run: dict[str, object] = {"exposed": ["send"], "calls": 4, "retries": 0, "budget": {"maximum": 5}, "run_id": "run",
           "contract_hash": contract.identity, "estimate": {"calls": 4, "seconds": 60}, "outcomes": []}
    headroom: dict[str, object] = {"families": {}, "warnings": [], "unscorable": []}
    _ = write_baseline_report(tmp_path, run, [case, hidden],
                              {"send": observed, "reserved": [_observed((4, 4, 4, 4), 1.0)] * 2}, seed, headroom)
    return target, draft_path


@pytest.mark.ac("gh-819:AC-2")
@pytest.mark.parametrize("changed", ["neither", "case", "skill"])
@pytest.mark.parametrize("field", ["strict_score", "required_progress", "conformance"])
def test_inconsistent_journey_history_stops_before_proofs(tmp_path: Path, changed: str, field: str) -> None:
    target, draft = _write_history(tmp_path, [_observed((4, 4, 4, 1), 0.75), _observed((4, 3, 4, 4), 11 / 12)])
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


@pytest.mark.ac("gh-819:AC-2")
@pytest.mark.parametrize(("levels", "score", "forged", "changed"), [
    ((4, 4, 4, 1), 0.75, 0.0, False),
    ((4, 4, 4, 1), 0.75, 0.0, True),
    ((1, 1, 1, 4), 0.0, 1.0, False),
    ((1, 1, 1, 4), 0.0, 1.0, True),
    ((4, 2, 4, 4), 0.0, 0.5, True),
    ((4, 3, 4, 4), 11 / 12, 1.0, True),
    ((4, 4, 4, 1), 0.75, 0.5, False),
    ((4, 3, 4, 4), 11 / 12, 0.95, False),
])
def test_impossible_strict_score_stops_before_proofs(
        tmp_path: Path, levels: tuple[int, ...], score: float, forged: float, changed: bool) -> None:
    target, draft = _write_history(tmp_path, [_observed((4, 4, 4, 1), 0.75), _observed(levels, score)])
    args = ("--baseline", str(tmp_path), "--case", "send")
    if changed:
        cases = cast(list[dict[str, object]], json.loads(draft.read_text()))
        expected = mapping(cases[0]["expected"])
        # The current rubric no longer has the optional check that reduced the first score.
        expected["criteria"] = cast(list[object], expected["criteria"])[:-1]
        write(draft, cases)
    result = check_draft(target, draft, *args)
    history = mapping(mapping(mapping(result["cases"])["send"])["baseline"])
    assert history["status"] == ("case-changed" if changed else "recorded")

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
@pytest.mark.parametrize("evidence", ["missing", "gated", "judged"])
def test_history_keeps_failures_and_unknowns_with_missing_or_full_grades(tmp_path: Path, evidence: str) -> None:
    if evidence == "judged":
        observed = [_observed((4, 4, 4, 4), 1.0) | {"decision_counts": {verdict: 1}} for verdict in ("fail", "unknown")]
    else:
        failed: dict[str, object] = {"score": 0.0, "status": "gate-failed", "scores": {"command": 0}}
        if evidence == "gated":
            failed["criteria"] = _observed((4, 4, 4, 4), 1.0)["criteria"]
        observed = [failed, failed | {"gate_fault": "timeout"}]
    target, draft = _write_history(tmp_path, observed)
    result = check_draft(target, draft, "--baseline", str(tmp_path), "--check-proofs")
    history = mapping(mapping(mapping(result["cases"])["send"])["baseline"])
    pair = cast(list[dict[str, object]], history["previous_journey_scores"])
    assert [trial["conformance"] for trial in pair] == ["fail", "unknown"]
    assert [trial["required_progress"] for trial in pair] == [1.0 if evidence == "judged" else None] * 2
    assert (tmp_path / "grader-ran").is_file()


@pytest.mark.ac("gh-819:AC-2")
def test_baseline_history_reports_each_original_repeat_without_claiming_new_behavior(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    observed = [_observed((4, 3, 4, 4), 11 / 12), _observed((4, 4, 4, 1), 0.75)]
    target, draft_path = _write_history(tmp_path, observed)
    data = read(tmp_path / DEVELOPMENT)
    assert "reserved" not in json.dumps(data) and "observed" not in json.dumps(data)
    args = ["test", "--target", str(target), "--draft", str(draft_path), "--baseline", str(tmp_path)]
    assert _cli.main(args) == 0
    report = mapping(loads_untrusted(capsys.readouterr().out))
    assert report["live_calls"] == 0
    rows = mapping(report["cases"])
    assert list(rows) == ["send"] and mapping(rows["send"])["behavior"] == "not-tested"
    history = mapping(mapping(rows["send"])["baseline"])
    assert history["previous_scores"] == [item["score"] for item in observed]
    assert history["previous_journey_scores"] == [
        {"required_levels": {"handoff": 4, "routing": 3, "consent": 4},
         "required_progress": 8 / 9, "conformance": "fail", "strict_score": observed[0]["score"]},
        {"required_levels": {"handoff": 4, "routing": 4, "consent": 4},
         "required_progress": 1.0, "conformance": "pass", "strict_score": observed[1]["score"]},
    ]
    saved = mapping(mapping(data["cases"])["send"])
    first, last = [mapping(item) for item in cast(list[object], saved["journey_scores"])]
    bad_pairs: list[tuple[object, str]] = [
        (None, "two journey score observations"),
        ([first], "two journey score observations"),
        ([first | {"transcript": "private"}, last], "unexpected journey score fields"),
        ([first | {"required_levels": {"reserved": 4}}, last], "invalid required journey levels"),
        ([first | {"strict_score": True}, last], "invalid journey strict_score"),
        ([first, last | {"strict_score": None}], "strict_score"),
        ([first, last | {"required_progress": True}], "required_progress"),
        ([first, last | {"required_progress": None}], "conformance"),
        ([first | {"required_levels": {"handoff": 4, "routing": None, "consent": 4}}, last], "required_progress"),
        ([first | {"conformance": "released"}, last], "invalid journey conformance"),
    ]
    for pair, error in bad_pairs:
        saved["journey_scores"] = pair
        write(tmp_path / DEVELOPMENT, data)
        assert _cli.main(args) == 1
        captured = capsys.readouterr()
        assert error in (captured.out or captured.err)
    del saved["journey_scores"]
    write(tmp_path / DEVELOPMENT, data)
    assert _cli.main(args) == 0
    legacy = mapping(loads_untrusted(capsys.readouterr().out))
    assert mapping(mapping(mapping(legacy["cases"])["send"])["baseline"]) == {
        "split": "validation", "status": "recorded", "previous_scores": [item["score"] for item in observed],
    }
