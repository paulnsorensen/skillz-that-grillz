"""The packaged development check never runs a harness or claims to test behavior."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cases import mapping
from skillz_experiments._records import read, write
from test_command_cases import command_target


def check_draft(target: Path, draft: Path, *args: str, code: int = 0) -> dict[str, object]:
    command = [str(Path(sys.executable).parent / "skillz-experiment"), "test",
               "--target", str(target), "--draft", str(draft), *args]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == code, (result.stdout, result.stderr)
    return mapping(cast(object, json.loads(result.stdout or result.stderr)))


@pytest.mark.ac("gh-818:AC-1")
def test_single_case_does_not_require_a_split(tmp_path: Path) -> None:
    target, draft = command_target(tmp_path)
    args = ("--case", "a-0")
    before = check_draft(target, draft, *args)
    assert before["live_calls"] == 0 and before["ok"] is True
    assert before["by_kind"] == {"task": {"cases": 1}}
    assert list(mapping(before["cases"])) == ["a-0"]
    assert mapping(mapping(before["cases"])["a-0"])["behavior"] == "not-tested"
    write(draft, cast(list[object], json.loads(draft.read_text()))[:1])
    assert check_draft(target, draft, *args) == before
    assert "name one" in str(check_draft(target, draft, code=1)["error"])
    assert "no selected" in str(check_draft(target, draft, "--case", "absent", code=1)["error"])


@pytest.mark.ac("gh-818:AC-2")
def test_journey_needs_a_judge_and_remains_untested(tmp_path: Path) -> None:
    target, draft = command_target(tmp_path)
    contract = target / "evals/autoimprove.json"
    doc = read(contract)
    script = ("import json, pathlib\n"
              "events = pathlib.Path('trace/events.jsonl').read_text().splitlines()\n"
              "print(json.dumps({'score': int(any(json.loads(e).get('received') for e in events))}))")
    doc["kinds"] = {"journey": {"grader": "journey", "argv": [sys.executable, "-I", "-c", script],
                                "rubric": "Check scope as well as receipt."}}
    write(contract, doc)
    write(draft, [{"id": "send", "family": "receipt", "kind": "journey", "request": "Hand off.",
                   "brief": "Confirm.", "expected": {"must": ["Receipt"]}, "source": "skill"}])
    row = mapping(mapping(check_draft(target, draft, "--case", "send")["cases"])["send"])
    assert row["requires_judge"] and row["behavior"] == "not-tested"
