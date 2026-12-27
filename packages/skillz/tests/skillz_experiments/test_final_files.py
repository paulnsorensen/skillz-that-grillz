"""The final files of a journey: what the snapshot skips still reaches the checks as a fact."""
from __future__ import annotations

import base64
import os
from pathlib import Path

import pytest

from skillz_experiments._candidate import OUTPUT_BYTES_LIMIT, OUTPUT_FILE_LIMIT, make_workspace, stage_task
from skillz_experiments._cases import Case
from skillz_experiments.harness._final_files import final_files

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
    assert final_files(workspace, case) == {"output_files": {"input.txt": "hello\n"}, "unread_files": {
        "image.png": {"changed": False, "text": False}, "large.txt": {"changed": False, "text": True}}}
    _ = (workspace / "large.txt").write_text(LARGE[:-1] + "y")
    _ = (workspace / "image.png").write_bytes(PNG + b"\0")
    (workspace / "link").symlink_to(workspace / "home")
    os.mkfifo(workspace / "pipe")
    (workspace / ".hidden").mkdir()
    _ = (workspace / ".hidden/new.bin").write_bytes(PNG)
    assert final_files(workspace, case)["unread_files"] == {
        "image.png": {"changed": True, "text": False}, "large.txt": {"changed": True, "text": True},
        "link": {"changed": True, "text": False}, "pipe": {"changed": True, "text": False}}


@pytest.mark.ac("journey-checks:AC-4")
def test_a_file_over_the_count_limit_is_named(tmp_path: Path) -> None:
    workspace, case = staged(tmp_path)
    for number in range(OUTPUT_FILE_LIMIT):
        _ = (workspace / f"out{number:03}.txt").write_text("")
    unread = final_files(workspace, case)["unread_files"]
    assert isinstance(unread, dict) and unread[f"out{OUTPUT_FILE_LIMIT - 1:03}.txt"] == {"changed": True, "text": True}
