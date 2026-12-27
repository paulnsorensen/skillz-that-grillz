"""Validation warns about setup scripts that write to a read-only directory. It never runs them."""
from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._records import write
from test_command_cases import command_target, validate_target


def _alerts(target: Path, draft: Path) -> list[dict[str, object]]:
    code, result = validate_target(target, draft)
    findings = cast(list[dict[str, object]], result["findings"])
    assert code == 0 and result["ok"], findings
    assert "private-input" not in str(result)
    return [row for row in findings if row["code"] == "case-fixture-claude-config"]


@pytest.mark.ac("gh-818:AC-1")
def test_validate_warns_about_a_claude_setup_write_without_running_it(tmp_path: Path) -> None:
    target, draft = command_target(tmp_path)
    marker = tmp_path / "executed"
    setup = f'touch "{marker}"\nprintf private-input > "$HOME/.config/git/config"\n'
    rows = cast(list[dict[str, object]], json.loads(draft.read_text()))
    rows[0]["files"] = {"evals/files/input.txt": "real\n", "setup.sh": None}
    write(draft, {"fixtures": {"setup.sh": setup}, "cases": rows})

    warning, = _alerts(target, draft)
    assert not marker.exists()
    assert warning["severity"] == "warning" and warning["file"] == str(draft)
    assert warning["pointer"] == "/cases/0/files"
    assert warning["data"] == {"case_id": "a-0", "fixture": "setup.sh", "line": 2}
    assert "read-only" in str(warning["message"]) and "git -c" in str(warning["fix"])

    for destination in ("$HOME/.config/git/config", "${HOME}/.config/tool", "~/.config/tool"):
        rows[0]["files"] = {"evals/files/input.txt": "real\n", "setup.sh": f"#!/bin/sh\necho x >{destination}\n"}
        write(draft, rows)
        assert _alerts(target, draft) == [warning | {"pointer": "/0/files"}]

    safe = '# > "$HOME/.config/git/config"\necho "> $HOME/.config/not-a-write"\ngit -c user.name=n commit\n'
    safe += 'printf "incomplete > $HOME/.config/not-a-command\n'
    rows[0]["files"] = {"evals/files/input.txt": "real\n", "setup.sh": safe, "example.md": setup}
    write(draft, rows)
    assert _alerts(target, draft) == []


@pytest.mark.ac("gh-818:AC-1")
def test_validate_does_not_warn_about_the_setup_of_an_unscored_case(tmp_path: Path) -> None:
    target, draft = command_target(tmp_path)
    setup = {"evals/files/input.txt": "real\n", "setup.sh": 'echo x > "$HOME/.config/tool"\n'}
    rows = cast(list[dict[str, object]], json.loads(draft.read_text()))
    pending = {"id": "t-0", "family": "t-0", "kind": "trigger", "request": "Do it.", "source": "skill", "files": setup}
    write(draft, [*rows, pending])
    assert _alerts(target, draft) == []
    rows[0]["files"] = setup
    write(draft, [*rows, pending])
    assert [row["data"] for row in _alerts(target, draft)] == [{"case_id": "a-0", "fixture": "setup.sh", "line": 1}]
