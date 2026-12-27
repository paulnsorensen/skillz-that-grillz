"""Check inputs and diagnostics for command-graded cases."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._evals_format import parse_journeys
from skillz_experiments._records import read, write

SCRIPT = ("import json\nfrom pathlib import Path\n"
          "answer = Path('output/answer.txt').read_text().strip()\n"
          "input_file = Path('evals/files/input.txt')\n"
          "original = input_file.read_text().strip() if input_file.exists() else 'real'\n"
          "print(json.dumps({'score': 1 if answer == 'pass' and original == 'real' else 0}))\n")


def command_target(root: Path) -> tuple[Path, Path]:
    target = root / "skill"
    (target / "evals/files").mkdir(parents=True)
    _ = (target / "SKILL.md").write_text("---\nname: skill\ndescription: Test skill.\n---\n# Skill\n")
    _ = (target / "evals/files/input.txt").write_text("real\n")
    gate = target / "evals/gates/check.py"
    gate.parent.mkdir()
    _ = gate.write_text(SCRIPT)
    kinds = {"task": {"grader": "command", "gate": "evals/gates/check.py"},
             "rewrite": {"grader": "hybrid", "argv": [sys.executable, "-I", "-c", SCRIPT], "rubric": "Grade the output."}}
    contract: dict[str, object] = {"schema_version": 1, "status": "approved", "skill": "skill", "invocation": "$skill",
                "kinds": kinds, "editable": []}
    _ = (target / "evals/autoimprove.json").write_text(json.dumps(contract))
    entries: list[dict[str, object]] = []
    draft: list[dict[str, object]] = []
    for family in "abcde":
        for index in range(3):
            name = f"{family}-{index}"
            entries.append({"id": len(entries), "name": name, "family": family, "kind": "task", "prompt": f"Do {name}.",
                            "expected_output": "out", "files": ["evals/files/input.txt"]})
            draft.append({"id": name, "family": family, "kind": "task", "request": f"Do {name}.", "source": "skill",
                          "files": {"evals/files/input.txt": "real\n"},
                          "expected": {"expected_output": "out", "assertions": []}})
    _ = (target / "evals/evals.json").write_text(json.dumps({"skill_name": "skill", "evals": entries}))
    draft_path = root / "cases.draft.json"
    _ = draft_path.write_text(json.dumps(draft))
    return target, draft_path


def validate_target(target: Path, draft: Path | None = None, *extra: str) -> tuple[int, dict[str, object]]:
    executable = Path(sys.executable).parent / "skillz-experiment"
    command = [str(executable), "validate", "--target", str(target)]
    if draft is not None:
        command += ["--draft", str(draft)]
    result = subprocess.run([*command, *extra], capture_output=True, text=True, check=False)
    return result.returncode, cast(dict[str, object], json.loads(result.stdout))


@pytest.mark.ac("gh-818:AC-1")
def test_validate_reports_a_setup_risk(tmp_path: Path) -> None:
    target, draft = command_target(tmp_path)
    rows = cast(list[dict[str, object]], json.loads(draft.read_text()))
    files = cast(dict[str, str], rows[4]["files"])
    files["init.bash"] = 'echo x >>"${HOME}/.config/git/config"\n'
    _ = draft.write_text(json.dumps(rows))
    code, result = validate_target(target, draft)
    assert code == 0 and result["ok"]
    findings = cast(list[dict[str, object]], result["findings"])
    alerts = [row for row in findings if row["code"] == "case-fixture-claude-config"]
    assert len(alerts) == 1 and alerts[0]["pointer"] == "/4/files"
    assert alerts[0]["data"] == {"case_id": "b-1", "fixture": "init.bash", "line": 1}


def test_validate_reads_a_draft_contract_with_a_warning(tmp_path: Path) -> None:
    target, draft = command_target(tmp_path)
    contract = read(target / "evals/autoimprove.json")
    write(target / "evals/autoimprove.json", contract | {"status": "draft"})
    code, result = validate_target(target, draft)
    findings = cast(list[dict[str, object]], result["findings"])
    assert code == 0 and result["ok"], findings
    finding, = [row for row in findings if row["code"] == "contract-unapproved"]
    assert finding["severity"] == "warning" and finding["pointer"] == "/status"


JOURNEY: dict[str, object] = {"id": "one", "family": "f", "kind": "journey", "request": "Do one.",
                               "brief": "Do one.", "expected": {"must": ["done"]}, "source": "skill"}


def test_journey_index_sink_keeps_original_position_after_invalid_entry() -> None:
    indices: list[int] = []
    document = [{"id": "discarded", "kind": "journey"}, JOURNEY]
    parsed = parse_journeys(document, strict=False, indices=indices)
    assert len(parsed.errors) == 1
    assert len(parsed.cases) == 1 and parsed.cases[0]["id"] == "one"
    assert indices == [1]


@pytest.mark.parametrize("file", ["evals.json", "journeys.json", "cases.draft.json"])
def test_validate_ignores_retired_fields_once_per_file(tmp_path: Path, file: str) -> None:
    target, draft = command_target(tmp_path)
    path = target / "evals" / file
    if file == "journeys.json":
        contract = read(target / "evals/autoimprove.json")
        cast(dict[str, object], contract["kinds"])["journey"] = {
            "grader": "journey", "argv": [sys.executable, "-c", SCRIPT], "rubric": "Grade the handoff."}
        write(target / "evals/autoimprove.json", contract)
        write(path, [JOURNEY | {"proof": False}, JOURNEY | {"id": "two", "proof": "obsolete"}])
    elif file == "evals.json":
        document = read(path)
        for entry in cast(list[dict[str, object]], document["evals"]):
            entry["proof"] = {"pass": "../no-such-path"}
        write(path, document)
    else:
        path = draft
        rows = cast(list[dict[str, object]], json.loads(draft.read_text()))
        write(path, [row | {"proof": None} for row in rows])
    code, result = validate_target(target, draft if path == draft else None, "--edit", "prose")
    assert code == 0 and result["ok"], result["findings"]
    finding, = cast(list[dict[str, object]], result["findings"])
    assert finding["code"] == "ignored-proof" and finding["severity"] == "warning"
    assert finding["file"] == (str(path) if path == draft else f"evals/{file}")
    assert "ignores" in str(finding["message"]) and "proof" in str(finding["message"])


@pytest.mark.parametrize("journey", [JOURNEY, {}])
def test_invalid_evals_do_not_hide_a_retired_journey_field(tmp_path: Path, journey: dict[str, object]) -> None:
    target, _ = command_target(tmp_path)
    write(target / "evals/evals.json", {"evals": [dict[str, object]()]})
    write(target / "evals/journeys.json", [journey | {"proof": None}])
    code, result = validate_target(target, None, "--edit", "prose")
    assert code == 1 and not result["ok"]
    findings = cast(list[dict[str, object]], result["findings"])
    assert [(row["code"], row["file"]) for row in findings if row["severity"] == "error"] == [
        ("evals-unreadable", "evals/evals.json")]
    assert [(row["code"], row["file"]) for row in findings if row["severity"] == "warning"] == [
        ("ignored-proof", "evals/journeys.json")]
