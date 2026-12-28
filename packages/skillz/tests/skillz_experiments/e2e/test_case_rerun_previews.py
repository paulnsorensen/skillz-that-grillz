"""Preview selected rerun arms through real CLI processes."""
from __future__ import annotations

from pathlib import Path

import pytest

from case_rerun_support import saved
from skillz_experiments._records import write
from support import call_cli, snapshot


@pytest.mark.ac("gh-306:AC-3")
@pytest.mark.parametrize(("harness", "arm", "preflight"), [("codex", "seed", 0), ("claude", "winner", 6)])
def test_free_rerun_preview(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, harness: str, arm: str, preflight: int) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, harness, arm=arm)
    before = snapshot(scenario.out), snapshot(scenario.target)
    status, shown, error = call_cli(args, tmp_path)
    assert status == 0, error
    assert shown["source"] == "rerun-preview"
    assert shown["arm"] == arm
    assert shown["estimate"] == {"preflight": preflight, "task": 1, "judge": 1, "calls": preflight + 2, "retries": 0}
    assert shown["live_calls"] == 0
    assert shown["visibility"] == "missing"
    disclosure = str(shown["disclosure"])
    assert "matching local case to the model provider" in disclosure
    assert harness in disclosure and "visibility label is missing" in disclosure and "--approve-send" in disclosure
    assert isinstance(shown["approval"], str) and len(shown["approval"]) == 64
    status, second, error = call_cli(args, tmp_path)
    assert status == 0 and second["approval"] != shown["approval"], error
    folder = tmp_path / "state/skillz/rerun-approvals"
    assert folder.stat().st_mode & 0o777 == 0o700
    pending = list(folder.iterdir())
    assert len(pending) == 2
    assert all(path.name not in {shown["approval"], second["approval"]} and path.read_bytes() == b""
               and path.stat().st_mode & 0o777 == 0o600 for path in pending)
    assert not log.exists()
    assert (snapshot(scenario.out), snapshot(scenario.target)) == before


@pytest.mark.ac("gh-306:AC-3")
def test_previews_seed_from_partial_baseline(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, log, args = saved(tmp_path, monkeypatch, "codex", partial=True)
    status, preview, error = call_cli(args, tmp_path)
    assert status == 0, error
    assert preview["arm"] == "seed" and preview["live_calls"] == 0
    assert not log.exists()


@pytest.mark.ac("gh-306:AC-3")
@pytest.mark.ac("gh-306:AC-4")
def test_previews_exact_custom_judge_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex", kind="output-match")
    before = snapshot(scenario.out), snapshot(scenario.target)
    status, preview, error = call_cli(args, tmp_path)
    assert status == 0 and preview["live_calls"] == 0 and preview["approval"], error
    assert (snapshot(scenario.out), snapshot(scenario.target)) == before
    for change_to_case in ({"source": "session"}, {"expected": {"text": "different"}}):
        write(tmp_path / "trusted.json", [scenario.draft[0] | change_to_case])
        status, result, error = call_cli(args, tmp_path)
        assert status == 3 and not result and "local case differs" in error
    assert not log.exists()
