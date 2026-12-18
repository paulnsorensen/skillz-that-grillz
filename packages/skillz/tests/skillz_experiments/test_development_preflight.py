"""Development preflight validates every selected row before running a grader."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, mapping
from skillz_experiments._contract import load_contract
from skillz_experiments._intake import load_draft
from skillz_experiments._records import DEVELOPMENT, development_key, read, write
from test_case_proof_cli import proof_target
from test_development_check import check_draft


@pytest.mark.ac("gh-819:AC-1")
@pytest.mark.ac("gh-819:AC-2")
@pytest.mark.parametrize("mode", ["mixed-kinds", "proof-order", "case-changed", "skill-or-companion-changed"])
def test_mixed_history_checks_all_selected_rows_before_running_a_grader(tmp_path: Path, mode: str) -> None:
    target, draft = proof_target(tmp_path)
    marker = tmp_path / "grader-ran"
    contract_path = target / "evals/autoimprove.json"
    contract_data = read(contract_path)
    task = mapping(mapping(contract_data["kinds"])["task"])
    gate = target / str(task["gate"])
    _ = gate.write_text(f"from pathlib import Path\n_ = Path({str(marker)!r}).touch()\n" + gate.read_text())
    write(contract_path, contract_data | {"kinds": {"task": task, "journey": {
        "grader": "journey", "argv": [sys.executable, "-c", 'print(\'{"score":1}\')'], "rubric": "Grade the handoff."}}})
    contract = load_contract(target)
    task_row = cast(list[dict[str, object]], json.loads(draft.read_text()))[0]
    journey_row: dict[str, object] = {"id": "send", "family": "send", "kind": "journey", "request": "Hand off.",
                                     "brief": "Confirm.", "source": "skill"}
    criteria = {"must": ["Receipt"]}
    criterion = {"id": "receipt", "text": "THE handoff SHALL include a receipt.", "must": True}
    write(draft, [task_row, journey_row | {"expected": criteria | {"criteria": [criterion]}}])
    rows: dict[str, dict[str, object]] = {}
    for entry in load_draft(draft, contract.journey_kinds(), True):
        case = Case(entry.identifier, entry.family, "train", entry.request, entry.files, entry.expected,
                    entry.source, True, kind=entry.kind, journey=entry.journey)
        rows[case.identifier] = {"split": case.split, "key": development_key(case), "scores": [1, 1]}
    index = {"version": 1, "run_id": "run", "contract_hash": contract.identity,
             "seed_hash": Candidate.capture(target, [], contract).identity, "cases": rows}
    write(tmp_path / DEVELOPMENT, index)
    args = ("--baseline", str(tmp_path))
    if mode == "mixed-kinds":
        assert set(mapping(check_draft(target, draft, *args)["cases"])) == {"a-0", "send"}
        assert set(mapping(check_draft(target, draft, *args, "--kind", "journey")["cases"])) == {"send"}
        return
    if mode == "case-changed":
        write(draft, [task_row, journey_row | {"expected": criteria | {"criteria": [criterion | {"id": "new-receipt"}]}}])
    elif mode == "skill-or-companion-changed":
        skill = target / "SKILL.md"
        _ = skill.write_text(skill.read_text() + "\nNew instructions.\n")
    score = {"required_levels": {"receipt": 4}, "required_progress": 1, "conformance": "pass", "strict_score": 1}
    if mode != "proof-order":
        rows["send"]["journey_scores"] = [score, score]
        key = "a" * 64
        for observations in ([None, None], [key, None]):
            rows["send"]["observations"] = observations
            write(tmp_path / DEVELOPMENT, index)
            selected = mapping(check_draft(target, draft, *args, "--kind", "journey")["cases"])
            assert mapping(mapping(selected["send"])["baseline"]) == {"split": "train", "status": mode}
        for malformed, error in (([None], "two development observation slots"), ([key, key], "duplicate observation key")):
            rows["send"]["observations"] = malformed
            write(tmp_path / DEVELOPMENT, index)
            rejected = check_draft(target, draft, *args, "--check-proofs", "--kind", "task", "--kind", "journey", code=1)
            assert not marker.exists()
            assert error in str(rejected["error"])
        del rows["send"]["observations"]
    invalid_grade = mode == "skill-or-companion-changed"
    rows["send"]["journey_scores"] = [score, score | {"strict_score": 2}] if invalid_grade else []
    write(tmp_path / DEVELOPMENT, index)
    rejected = check_draft(target, draft, *args, "--check-proofs", "--kind", "task", "--kind", "journey", code=1)
    assert ("invalid journey strict_score" if invalid_grade else "two journey score observations") in str(rejected["error"])
    assert not marker.exists()
    assert set(mapping(check_draft(target, draft, *args, "--kind", "task", "--check-proofs")["cases"])) == {"a-0"}
    assert marker.is_file()
