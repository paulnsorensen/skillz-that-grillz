"""Rerun refuses stale or incomplete approvals and unsafe grant state."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from case_rerun_support import CaseCli, approval, change, local_cli as local_cli, saved, scratch as scratch, set_visibility
from skillz_experiments._cli import main
from skillz_experiments._records import read, write
from support import call_cli, read_cases, snapshot


@pytest.mark.ac("gh-306:AC-4")
@pytest.mark.parametrize("invalid", [
    "no-live", "no-token", "no-budget", "old-token", "low-budget", "high-budget", "stale-plan", "stale-visibility",
])
def test_refuses_missing_stale_or_wrong_approval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local_cli: CaseCli, invalid: str) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex")
    cli = call_cli if invalid == "stale-visibility" else local_cli
    flags = approval(args, tmp_path, cli=cli)
    if invalid == "stale-plan":
        record = scenario.out / "run.json"
        write(record, read(record) | {"run_id": "different-fixture"})
    elif invalid == "stale-visibility":
        set_visibility(scenario, "public")
    elif invalid.startswith("no-"):
        flag = {"no-live": "--live", "no-token": "--approve-rerun", "no-budget": "--approve-budget"}[invalid]
        index = flags.index(flag)
        del flags[index:index + (1 if flag == "--live" else 2)]
    elif invalid == "old-token":
        change(flags, "--approve-rerun", "old-approval")
    else:
        change(flags, "--approve-budget", "1" if invalid == "low-budget" else "3")
    before = snapshot(scenario.out), snapshot(scenario.target)
    status, result, error = cli([*args, *flags], tmp_path)
    assert status == 3 and not result and "preview first" in error, (status, result, error)
    assert not log.exists()
    assert (snapshot(scenario.out), snapshot(scenario.target)) == before


@pytest.mark.ac("gh-306:AC-4")
def test_unlabeled_rerun_needs_separate_send_approval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path,
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex")
    assert "visibility" not in read_cases(scenario.out)[0]
    flags = approval(args, tmp_path, send=False)
    before = snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)
    status, result, error = call_cli([*args, *flags], tmp_path)
    assert status == 3 and not result and "--approve-send" in error, (status, result, error)
    assert not log.exists()
    assert (snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)) == before


@pytest.mark.ac("gh-306:AC-4")
@pytest.mark.parametrize("state_problem", ["inside-saved", "permissive", "link", "corrupt"])
def test_rerun_fails_closed_when_private_grant_storage_is_unsafe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local_cli: CaseCli, state_problem: str,
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex")
    cli = call_cli if state_problem == "inside-saved" else local_cli
    flags = approval(args, tmp_path, cli=cli)
    folder = tmp_path / "state/skillz/rerun-approvals"
    if state_problem == "inside-saved":
        monkeypatch.setenv("XDG_STATE_HOME", str(scenario.out))
    elif state_problem == "permissive":
        folder.chmod(0o755)
    elif state_problem == "link":
        moved = folder.rename(folder.with_name("moved"))
        folder.symlink_to(moved)
    else:
        _ = next(folder.iterdir()).write_bytes(b"PRIVATE-FAKE-MARKER")
    before = snapshot(scenario.out), snapshot(scenario.target)
    status, result, error = cli([*args, *flags], tmp_path)
    assert status == 3 and not result and "approval state" in error, (status, result, error)
    assert str(tmp_path) not in error and "PRIVATE-" not in error and not log.exists()
    assert (snapshot(scenario.out), snapshot(scenario.target)) == before


@pytest.mark.ac("gh-306:AC-4")
def test_cannot_start_rerun_when_grant_removal_cannot_be_synced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex")
    flags = approval(args, tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    before = snapshot(scenario.out), snapshot(scenario.target)

    def cannot_sync(_fd: int) -> None:
        raise OSError("PRIVATE-FAKE-SYNC-ERROR")

    monkeypatch.setattr(os, "fsync", cannot_sync)
    assert main([*args, *flags]) == 3
    result = capsys.readouterr()
    assert not result.out and "cannot consume private rerun approval state" in result.err
    assert "PRIVATE-" not in result.err and not log.exists()
    assert (snapshot(scenario.out), snapshot(scenario.target)) == before
