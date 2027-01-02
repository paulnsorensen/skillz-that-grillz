"""The final files of a journey: what the snapshot skips still reaches the checks as a fact."""
from __future__ import annotations

import base64
import os
from pathlib import Path

import pytest

from skillz_experiments._candidate import OUTPUT_BYTES_LIMIT, OUTPUT_FILE_LIMIT, make_workspace, stage_task
from skillz_experiments._cases import Case
from skillz_experiments.harness._final_files import final_files, snapshot_outputs

PNG = b"\x89PNG\r\n\x1a\n\0\0\xff"
LARGE = "x" * (OUTPUT_BYTES_LIMIT + 1)


def staged(tmp_path: Path) -> tuple[Path, Case]:
    case = Case("one", "one", "train", "Plan.", {
        "input.txt": "hello\n", "large.txt": LARGE, "image.png": {"base64": base64.b64encode(PNG).decode(), "type": "png"}}, None, "test", True)
    workspace = make_workspace(tmp_path / "workspace")
    stage_task(workspace, None, case)
    return workspace, case


@pytest.mark.ac("journey-checks:AC-4")
def test_each_skipped_file_says_whether_it_changed_and_whether_it_can_hold_text(tmp_path: Path) -> None:
    workspace, case = staged(tmp_path)
    assert final_files(workspace, case) == {"output_files": {"input.txt": "hello\n"}, "hidden_files": {}, "unread_files": {
        "image.png": {"changed": False, "text": False}, "large.txt": {"changed": False, "text": True}}}
    _ = (workspace / "large.txt").write_text(LARGE[:-1] + "y")
    _ = (workspace / "image.png").write_bytes(PNG + b"\0")
    (workspace / "link").symlink_to(workspace / "home")
    os.mkfifo(workspace / "pipe")
    assert final_files(workspace, case)["unread_files"] == {
        "image.png": {"changed": True, "text": False}, "large.txt": {"changed": True, "text": True},
        "link": {"changed": True, "text": False}, "pipe": {"changed": True, "text": False}}


@pytest.mark.ac("journey-checks:AC-12")
def test_a_hidden_file_shows_and_a_file_that_the_agent_did_not_write_does_not(tmp_path: Path) -> None:
    workspace, case = staged(tmp_path)
    before = final_files(workspace, case)
    not_the_agent = {"src/__pycache__/app.cpython-314.pyc": PNG, "old.pyc": PNG, ".git/index": PNG, "sub/.git/HEAD": b"ref\n", ".agents/skills/a/SKILL.md": b"a\n",
                     ".claude/skills/a/SKILL.md": b"a\n", ".claude/agents/b.md": b"b\n", ".vscode": b"", ".mcp.json": b""}
    for name, data in not_the_agent.items():
        (workspace / name).parent.mkdir(parents=True, exist_ok=True)
        _ = (workspace / name).write_bytes(data)
    assert final_files(workspace, case) == before
    for name, data in {".cheese/specs/a.md": b"# A\n", ".env": b"", ".claude/settings.json": b"{}\n", ".cache/x": PNG, ".big": LARGE.encode()}.items():
        (workspace / name).parent.mkdir(parents=True, exist_ok=True)
        _ = (workspace / name).write_bytes(data)
    found = final_files(workspace, case)
    assert found["output_files"] == before["output_files"]
    assert found["hidden_files"] == {".cheese/specs/a.md": "# A\n", ".env": "", ".claude/settings.json": "{}\n"}
    unread = found["unread_files"]
    assert isinstance(unread, dict) and unread[".big"] == {"changed": True, "text": True} and unread[".cache/x"] == {"changed": True, "text": False}


@pytest.mark.ac("journey-checks:AC-4")
def test_a_file_over_the_count_limit_is_named(tmp_path: Path) -> None:
    workspace, case = staged(tmp_path)
    for number in range(OUTPUT_FILE_LIMIT):
        _ = (workspace / f"out{number:03}.txt").write_text("")
    unread = final_files(workspace, case)["unread_files"]
    assert isinstance(unread, dict) and unread[f"out{OUTPUT_FILE_LIMIT - 1:03}.txt"] == {"changed": True, "text": True}


def test_archive_scan_skips_runner_paths_and_does_not_follow_directory_links(tmp_path: Path) -> None:
    workspace, _ = staged(tmp_path)
    outside = tmp_path / "outside"
    (workspace / "linked").symlink_to(outside, target_is_directory=True)
    excluded = [workspace / path for path in ("tmp", ".agents", ".claude/skills", ".claude/agents", "repo/.git")]
    for directory in [outside, *excluded]:
        directory.mkdir(parents=True, exist_ok=True)
        _ = (directory / "archive.pyz").write_bytes(PNG)
    try:
        for directory in excluded:
            directory.chmod(0)
        files = snapshot_outputs(workspace)
    finally:
        for directory in excluded:
            directory.chmod(0o700)
    assert files == {"input.txt": "hello\n"}
    assert not files.omitted_pyz


def test_archive_scan_cannot_assume_an_inaccessible_staged_path_is_a_directory(tmp_path: Path) -> None:
    workspace, _ = staged(tmp_path)
    claude = workspace / ".claude"
    claude.mkdir()
    _ = (claude / "agents").write_bytes(PNG)
    try:
        claude.chmod(0o400)  # The name is visible, but lstat requires search permission.
        if os.access(claude, os.X_OK):
            pytest.skip("This account can search directories with mode 400.")
        assert snapshot_outputs(workspace).omitted_pyz
    finally:
        claude.chmod(0o700)
