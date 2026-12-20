"""Only selected setup files trigger warnings. The development check never runs setup."""
from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._cases import mapping
from skillz_experiments._records import write
from test_case_proof_cli import proof_target
from test_development_check import check_draft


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
