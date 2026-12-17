"""The packaged development check never runs a harness or treats proof as a new observation."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

from _reproduction_runs import Approver, Drafter, Maker, measure, seed_zero, splits, start
from skillz_experiments._cases import mapping
from skillz_experiments._intake import DRAFT_NAME
from skillz_experiments._records import DEVELOPMENT, read, write
from test_case_proof_cli import proof_target
from test_sibling_companions import sibling_target


def check_draft(target: Path, draft: Path, *args: str, code: int = 0) -> dict[str, object]:
    command = [str(Path(sys.executable).parent / "skillz-experiment"), "test",
               "--target", str(target), "--draft", str(draft), *args]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == code, (result.stdout, result.stderr)
    return mapping(cast(object, json.loads(result.stdout or result.stderr)))


@pytest.mark.ac("gh-818:AC-1")
def test_single_case_does_not_require_a_split_or_run_other_proofs(tmp_path: Path) -> None:
    target, draft = proof_target(tmp_path)
    args = ("--case", "a-0", "--check-proofs")
    before = check_draft(target, draft, *args)
    assert before["live_calls"] == 0 and before["ok"] is True
    assert before["by_kind"] == {"task": {"cases": 1, "missing_pass": 0, "missing_fail": 0}}
    assert list(mapping(before["cases"])) == ["a-0"]
    assert mapping(mapping(before["cases"])["a-0"])["behavior"] == "not-tested"
    write(draft, cast(list[object], json.loads(draft.read_text()))[:1])
    assert check_draft(target, draft, *args) == before
    assert "name one" in str(check_draft(target, draft, code=1)["error"])
    assert "no selected" in str(check_draft(target, draft, "--case", "absent", code=1)["error"])


@pytest.mark.ac("gh-818:AC-1")
def test_development_check_reports_sandbox_git_only_for_the_selected_case(tmp_path: Path) -> None:
    target, draft = proof_target(tmp_path)
    rows = cast(list[dict[str, object]], json.loads(draft.read_text()))
    rows[0]["files"] = {"setup.sh": "git init\ngit config user.name Fixture\n"}
    write(draft, rows)
    result = check_draft(target, draft, "--case", "a-0")
    warning, = cast(list[dict[str, object]], result["findings"])
    assert result["ok"] and warning["code"] == "sandbox-git-config"
    assert check_draft(target, draft, "--case", "a-1")["findings"] == []


@pytest.mark.ac("gh-818:AC-1")
def test_offline_check_warns_about_a_claude_setup_write_without_running_it(tmp_path: Path) -> None:
    target, draft = proof_target(tmp_path)
    marker = tmp_path / "executed"
    setup = f'touch "{marker}"\nprintf private-input > "$HOME/.config/git/config"\n'
    rows = cast(list[dict[str, object]], json.loads(draft.read_text()))
    rows[0]["files"] = {"evals/files/input.txt": "real\n", "setup.sh": None}
    write(draft, {"fixtures": {"setup.sh": setup}, "cases": rows})

    result = check_draft(target, draft, "--case", "a-0")
    assert not marker.exists() and "private-input" not in str(result)
    assert result["ok"] and result["live_calls"] == 0
    warning, = cast(list[dict[str, object]], result["findings"])
    assert warning["code"] == "case-fixture-claude-config" and warning["severity"] == "warning"
    assert warning["pointer"] == "/cases/0/files" and warning["file"] == str(draft)
    assert warning["data"] == {"case_id": "a-0", "fixture": "setup.sh", "line": 2}
    assert "read-only" in str(warning["message"]) and "git -c" in str(warning["fix"])
    checked = check_draft(target, draft, "--case", "a-0", "--check-proofs")
    assert mapping(mapping(checked["cases"])["a-0"])["controls"] == "checked"
    assert checked["findings"] == [warning] and not marker.exists()
    assert check_draft(target, draft, "--case", "a-1")["findings"] == []

    for destination in ("$HOME/.config/git/config", "${HOME}/.config/tool", "~/.config/tool"):
        rows[0]["files"] = {"setup.sh": f"#!/bin/sh\necho x >{destination}\n"}
        write(draft, rows)
        assert check_draft(target, draft, "--case", "a-0")["findings"] == [
            warning | {"pointer": "/0/files"}]

    safe = '# > "$HOME/.config/git/config"\necho "> $HOME/.config/not-a-write"\ngit -c user.name=n commit\n'
    safe += 'printf "incomplete > $HOME/.config/not-a-command\n'
    rows[0]["files"] = {"setup.sh": safe, "example.md": setup}
    write(draft, rows)
    assert check_draft(target, draft, "--case", "a-0")["findings"] == []


@pytest.mark.ac("gh-818:AC-1")
def test_assessment_does_not_read_proofs_and_explicit_check_rejects_inversion(tmp_path: Path) -> None:
    target, draft = proof_target(tmp_path)
    proof = target / "evals/proofs/a-1/pass/output/answer.txt"
    _ = proof.write_text("private example")
    assessment = check_draft(target, draft, "--case", "a-1")
    assert mapping(mapping(assessment["cases"])["a-1"])["controls"] == "not-checked"
    failed = check_draft(target, draft, "--case", "a-1", "--check-proofs", code=1)
    assert "case-proof-score-mismatch" in str(failed) and "private example" not in str(failed)
    missing = check_draft(target, draft, "--case", "b-0", "--check-proofs", code=1)
    assert missing["by_kind"] == {"task": {"cases": 1, "missing_pass": 1, "missing_fail": 1}}
    assert missing["ok"] is False


@pytest.mark.ac("gh-818:AC-2")
def test_journey_gate_detects_a_lost_receipt_but_does_not_certify_the_judge(tmp_path: Path) -> None:
    target, draft = proof_target(tmp_path)
    contract = target / "evals/autoimprove.json"
    doc = read(contract)
    script = ("import json, pathlib\n"
              "events = pathlib.Path('trace/events.jsonl').read_text().splitlines()\n"
              "print(json.dumps({'score': int(any(json.loads(e).get('received') for e in events))}))")
    doc["kinds"] = {"journey": {"grader": "journey", "argv": [sys.executable, "-I", "-c", script],
                                "rubric": "Check scope as well as receipt."}}
    write(contract, doc)
    proof = {side: f"evals/proofs/receipt/{side}" for side in ("pass", "fail")}
    write(draft, [{"id": "send", "family": "receipt", "kind": "journey", "request": "Hand off.",
                   "brief": "Confirm.", "expected": {"must": ["Receipt"]}, "source": "skill", "proof": proof}])
    for side, folder in proof.items():
        (target / folder / "trace").mkdir(parents=True)
        (target / folder / "output").mkdir()
        _ = (target / folder / "trace/events.jsonl").write_text(json.dumps({"received": side == "pass"}))
    args = ("--case", "send", "--check-proofs")
    row = mapping(mapping(check_draft(target, draft, *args)["cases"])["send"])
    assert row["controls"] == "checked" and row["requires_judge"] and row["behavior"] == "not-tested"
    _ = (target / proof["pass"] / "trace/events.jsonl").write_text("{}")
    assert "case-proof-score-mismatch" in str(check_draft(target, draft, *args, code=1))


@pytest.mark.ac("gh-819:AC-1")
@pytest.mark.usefixtures("host_login")
def test_development_history_has_exactly_the_original_pairs_and_flags_one_change(
        tmp_path: Path, make_target: Maker, write_draft: Drafter, approvals: Approver) -> None:
    def with_sibling(root: Path) -> Path:
        return sibling_target(root, make_target, ["../sibling"])

    target, out, state, approved, calls = start(tmp_path, with_sibling, write_draft, approvals)
    seed_zero(state)
    _ = measure(state, target, out, approved, calls)
    runs = (state.search_calls, state.holdout_calls)
    recorded = {p: p.read_bytes() for p in (out / "run.json", out / DEVELOPMENT, out / "report.json")}
    visible = splits(out, "train", "validation")
    hidden = next(iter(splits(out, "holdout")))
    assert set(mapping(read(out / DEVELOPMENT)["cases"])) == set(visible)
    draft = tmp_path / "new.json"
    cases = cast(list[dict[str, object]], json.loads((out / DRAFT_NAME).read_text()))
    write(draft, cases[::-1])
    args = ("--baseline", str(out))
    report = check_draft(target, draft, *args)
    assert set(mapping(report["cases"])) == set(visible)
    for name, entry in mapping(report["cases"]).items():
        assert mapping(entry)["baseline"] == {"split": visible[name], "status": "recorded", "previous_scores": [0, 0]}
    assert "no selected" in str(check_draft(target, draft, *args, "--case", hidden, "--check-proofs", code=1)["error"])
    changed = next(iter(splits(out, "train")))
    next(case for case in cases if case["id"] == changed)["request"] = "An edited request."
    write(draft, cases)
    rows = mapping(check_draft(target, draft, *args)["cases"])
    assert [name for name, row in rows.items() if "previous_scores" not in mapping(mapping(row)["baseline"])] == [changed]
    assert mapping(mapping(rows[changed])["baseline"])["status"] == "case-changed"
    write(draft, cases[::-1])
    assert mapping(check_draft(target, draft, *args)["cases"]) == rows
    _ = measure(state, target, out, approved, calls)
    assert (state.search_calls, state.holdout_calls) == runs
    notes = tmp_path / "sibling/references/notes.md"
    _ = notes.write_text("Different handoff.")
    assert "skill-or-companion-changed" in str(check_draft(target, out / DRAFT_NAME, *args))
    contract = target / "evals/autoimprove.json"
    data = read(contract)
    data["kinds"] = {"echo": {"grader": "command", "argv": ["false"]}}
    write(contract, data)
    assert "contract-changed" in str(check_draft(target, out / DRAFT_NAME, *args))
    assert all(path.read_bytes() == saved for path, saved in recorded.items())


@pytest.mark.ac("gh-819:AC-2")
@pytest.mark.parametrize("broken", [{"split": "holdout", "scores": [1, 1]}, {"split": "train", "scores": [1]},
                                    {"split": "train", "scores": [True, 0]}])
def test_invalid_history_fails_before_probes(tmp_path: Path, broken: dict[str, object]) -> None:
    target, draft = proof_target(tmp_path)
    write(tmp_path / DEVELOPMENT, {"version": 1, "cases": {"a-1": broken}})
    report = check_draft(target, draft, "--baseline", str(tmp_path), "--check-proofs", code=1)
    assert "scores" in str(report["error"]) and "case-proof" not in str(report)
