"""gh-700: no Claude role starts where Claude Code would take a `.git` above the workspace as its repository.

Claude Code takes the nearest ancestor with a `.git` entry as the repository of its working directory. Its sandbox then
creates `branches`, `remotes`, `info/.claude-sandbox-noreplace`, and `config.worktree` in that `.git` on the host. The
runner puts every workspace under the temporary directory, so a shared `/tmp/.git` grew a skeleton during each run.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import cast

import pytest

from in_process_claude import in_process_claude
from skillz_experiments._budget import Budget
from skillz_experiments._cases import CodedError
from skillz_experiments.harness._claude import _login
from skillz_experiments.harness._claude._login import check_ancestors
from skillz_experiments.harness._claude._transport import ClaudeCode

pytestmark = pytest.mark.usefixtures("host_login", "claude_in_process")


@pytest.fixture
def sandbox_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand in for the OS sandbox probe, which has its own tests, so the preflight reaches its Claude steps."""
    def sandbox(self: ClaudeCode, workspace: Path, argv: list[str], seconds: int | None = None) -> tuple[int, str, str]:
        del self, workspace, argv, seconds
        return 0, "isolation-ok\n", ""
    monkeypatch.setattr(ClaudeCode, "sandbox", sandbox)


@pytest.mark.ac("gh-700:AC-1")
@pytest.mark.parametrize("kind", ["directory", "empty directory", "file"])
def test_a_git_entry_above_the_workspace_stops_the_preflight_before_any_claude_process(
        tmp_path: Path, sandbox_passes: None, kind: str) -> None:
    del sandbox_passes
    entry = Path(tempfile.gettempdir()) / ".git"
    if kind == "file":
        _ = entry.write_text("gitdir: /elsewhere\n")
    else:
        (entry / "info").mkdir(parents=True)
        if kind == "empty directory":
            (entry / "info").rmdir()
    executable = in_process_claude(tmp_path)
    budget = Budget(10, 120, 0)
    transport = ClaudeCode("m", budget, lambda: None, executable)
    try:
        with pytest.raises(CodedError, match=r"\.git") as caught:
            _ = transport.preflight()
    finally:
        transport.close()
    assert caught.value.code == "preflight-leak" and "TMPDIR" in str(caught.value)
    assert budget.calls == 0 and not executable.with_name("claude.log").exists()
    # The runner leaves the foreign entry as it found it.
    left = entry.read_text() if kind == "file" else sorted(path.name for path in entry.iterdir())
    assert left == {"file": "gitdir: /elsewhere\n", "directory": ["info"], "empty directory": []}[kind]


@pytest.mark.ac("gh-700:AC-2")
def test_a_git_entry_in_the_workspace_itself_or_none_above_it_passes(tmp_path: Path) -> None:
    workspace = tmp_path / "private" / "workspace"
    (workspace / ".git").mkdir(parents=True)
    check_ancestors(workspace)
    (tmp_path / ".git").mkdir()
    with pytest.raises(CodedError, match=str(tmp_path / ".git")) as caught:
        check_ancestors(workspace)
    assert caught.value.code == "preflight-leak"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux shared temporary directory")
def test_claude_stays_outside_shared_tmp_even_when_git_appears_after_inventory(
        tmp_path: Path, sandbox_passes: None, monkeypatch: pytest.MonkeyPatch) -> None:
    del sandbox_passes
    shared = tmp_path / "shared"
    scratch = shared / "private"
    scratch.mkdir(parents=True)
    alternate = tmp_path / "alternate"
    alternate.mkdir()
    alternate.chmod(0o1777)  # A shared sticky directory protects each user's workspace entry.
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    monkeypatch.setattr(_login, "SHARED_TMP", shared)
    monkeypatch.setattr(_login, "ALTERNATE_TMP", alternate)
    executable = in_process_claude(tmp_path)
    budget = Budget(10, 120, 0)
    transport = ClaudeCode("m", budget, lambda: None, executable)
    try:
        _ = transport.inventory()
        (shared / ".git").mkdir()
        assert transport.preflight()["isolation"] == "passed"
        _ = transport.invoke("hello")
    finally:
        transport.close()
    assert budget.calls_by_role == {"preflight": 2, "task": 1}
    for name in ("claude.inventory.log", "claude.log"):
        for line in executable.with_name(name).read_text().splitlines():
            assert Path(cast(str, json.loads(line)["cwd"])).is_relative_to(alternate)
    assert not list(alternate.iterdir()) and not list((shared / ".git").iterdir())
    assert Path(tempfile.gettempdir()) == scratch


@pytest.mark.parametrize("operation", ["preflight", "task"])
def test_git_appearing_after_inventory_does_not_spend_a_call(
        tmp_path: Path, sandbox_passes: None, operation: str) -> None:
    del sandbox_passes
    executable = in_process_claude(tmp_path)
    budget = Budget(10, 120, 0)
    transport = ClaudeCode("m", budget, lambda: None, executable)
    try:
        _ = transport.inventory()
        (Path(tempfile.gettempdir()) / ".git").mkdir()
        with pytest.raises(CodedError, match=r"\.git") as caught:
            _ = transport.preflight() if operation == "preflight" else transport.invoke("hello")
    finally:
        transport.close()
    assert caught.value.code == "preflight-leak"
    assert budget.calls == 0 and not executable.with_name("claude.log").exists()
    assert budget.seconds_by_role == {}


@pytest.mark.parametrize("role", ["preflight", "task"])
def test_git_appearing_during_checkpoint_cancels_only_the_unstarted_call(
        tmp_path: Path, sandbox_passes: None, role: str, monkeypatch: pytest.MonkeyPatch) -> None:
    del sandbox_passes
    monkeypatch.setattr(_login, "SHARED_TMP", tmp_path / "other")  # The marker must affect the staged workspace.
    marker = Path(tempfile.gettempdir()) / ".git"
    executable = in_process_claude(tmp_path)
    budget = Budget(10, 120, 0)
    saved: list[tuple[int, dict[str, int]]] = []

    def checkpoint() -> None:
        spent = budget.snapshot()
        saved.append((spent.calls, spent.calls_by_role))
        if len(saved) == 1:
            budget.claim(role="task")  # Another worker claims a call while the checkpoint writes.
            marker.mkdir()

    transport = ClaudeCode("m", budget, checkpoint, executable)
    try:
        with pytest.raises(CodedError, match=r"\.git") as caught:
            _ = transport.preflight() if role == "preflight" else transport.invoke("hello")
    finally:
        transport.close()
    assert caught.value.code == "preflight-leak"
    assert saved == [(1, {role: 1}), (1, {"task": 1})]
    assert budget.calls == 1 and budget.calls_by_role == {"task": 1}
    assert budget.seconds_by_role == {}
    assert not executable.with_name("claude.log").exists() and not list(marker.iterdir())


@pytest.mark.parametrize("rollback_fails", [False, True])
def test_failed_checkpoint_keeps_the_original_error_and_cancels_the_claim(
        tmp_path: Path, rollback_fails: bool) -> None:
    executable = in_process_claude(tmp_path)
    budget = Budget(10, 120, 0)
    attempts: list[int] = []

    def checkpoint() -> None:
        attempts.append(budget.snapshot().calls)
        if len(attempts) == 1:
            raise OSError("initial checkpoint failed")
        if rollback_fails:
            raise RuntimeError("rollback failed")

    transport = ClaudeCode("m", budget, checkpoint, executable)
    try:
        with pytest.raises(OSError, match="initial checkpoint failed"):
            _ = transport.invoke("hello")
    finally:
        transport.close()
    assert attempts == [1, 0]
    assert budget.calls == 0 and budget.calls_by_role == {} and budget.seconds_by_role == {}
    assert not executable.with_name("claude.log").exists()


def test_rejected_task_claim_records_no_failed_seconds(tmp_path: Path) -> None:
    budget = Budget(1, 120, 1)
    transport = ClaudeCode("m", budget, lambda: None, in_process_claude(tmp_path))
    try:
        with pytest.raises(CodedError, match="invocation budget exhausted"):
            _ = transport.invoke("hello")
    finally:
        transport.close()
    assert budget.calls == 0 and budget.seconds_by_role == {}


def test_task_seconds_exclude_the_checkpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    budget = Budget(1, 120, 1)
    now = budget.started

    def checkpoint() -> None:
        nonlocal now
        now += 5

    transport = ClaudeCode("m", budget, checkpoint, in_process_claude(tmp_path))
    try:
        _ = transport.inventory()
        monkeypatch.setattr(time, "monotonic", lambda: now)
        result = transport.invoke("hello", holdout=True)
    finally:
        transport.close()
    assert budget.calls_by_role == {"task": 1}
    assert result["latency_seconds"] == 0 and budget.seconds_by_role == {"task": 0}


@pytest.mark.skipif(sys.platform != "linux", reason="Linux shared temporary directory")
@pytest.mark.parametrize("obstacle", ["missing", "memory", "both", "private", "loop", "symlink", "writable", "parent"])
def test_an_unusable_alternate_never_relaxes_isolation(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, obstacle: str) -> None:
    scratch = Path(tempfile.gettempdir())
    alternate = tmp_path / "alternate"
    monkeypatch.setattr(_login, "SHARED_TMP", tmp_path)
    monkeypatch.setattr(_login, "ALTERNATE_TMP", alternate)
    if obstacle == "loop":
        alternate.symlink_to(alternate)
    elif obstacle == "symlink":
        target = tmp_path / "target"
        target.mkdir()
        alternate.symlink_to(target)
    elif obstacle != "missing":
        alternate.mkdir()
    if obstacle == "writable":
        alternate.chmod(0o777)
    elif obstacle == "parent":
        tmp_path.chmod(0o770)
    if obstacle == "private":
        (scratch / ".git").touch()
    elif obstacle in ("memory", "both"):
        (alternate / "CLAUDE.md").touch()
    if obstacle == "both":
        (tmp_path / ".git").mkdir()
    transport = ClaudeCode("m", Budget(10, 120, 0), lambda: None, in_process_claude(tmp_path))
    try:
        if obstacle in ("both", "private"):
            with pytest.raises(CodedError, match=r"\.git"):
                _ = transport.inventory()
        else:
            _ = transport.inventory()
            log = tmp_path / "bin" / "claude.inventory.log"
            assert Path(cast(str, json.loads(log.read_text())["cwd"])).is_relative_to(scratch)
    finally:
        transport.close()
