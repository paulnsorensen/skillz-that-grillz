"""Only synthetic logins and the offline provider reach these close and resume paths."""
from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from fake_provider import ProviderCrash
from skillz_experiments._cases import CodedError
from skillz_experiments._records import read
from skillz_experiments.harness import stop_kind
from skillz_experiments.harness._claude._login import ClaudeLogin
from claude_run import run
from skillz_experiments.run import Stop, export
from skillz_experiments.run._resume import refuse_terminated
from test_run_search import MODEL, Search


def _login(token: str) -> str:
    return json.dumps({"claudeAiOauth": {"accessToken": token, "refreshToken": "synthetic-refresh"}})


def _close(host_login: Path, monkeypatch: pytest.MonkeyPatch, change: str) -> CodedError:
    monkeypatch.setattr(sys, "platform", "linux")
    _ = host_login.write_text(_login("synthetic-original"))
    if change == "in-place":
        os.utime(host_login, (1, 1))  # Keep the writes distinct even on a coarse file system.
    login = ClaudeLogin()
    link = login.config_dir / host_login.name
    if change != "rotation":
        link.unlink()
    if change in ("refresh", "collision", "in-place"):
        _ = link.write_text(_login("synthetic-refresh"))
    if change in ("rotation", "collision"):
        replacement = host_login.with_name("replacement")
        _ = replacement.write_text(_login("synthetic-newer"))
        _ = replacement.replace(host_login)
    if change == "in-place":
        before = host_login.stat()
        _ = host_login.write_text(_login("synthetic-newlogin"))
        after = host_login.stat()
        assert (after.st_dev, after.st_ino, after.st_size) == (before.st_dev, before.st_ino, before.st_size)
    with pytest.raises(CodedError) as caught:
        login.close()
    assert not login.config_dir.exists()
    return caught.value


@pytest.mark.ac("gh-815:AC-1")
@pytest.mark.ac("gh-815:AC-3")
@pytest.mark.parametrize(("change", "code", "kept"), [
    ("rotation", "credential-rotated", "newer"),
    ("refresh", "credential-refreshed", "refresh"),
    ("missing", "credential-changed", "original"),
    ("collision", "credential-changed", "newer"),
    ("in-place", "credential-changed", "newlogin"),
])
def test_close_reports_only_the_disposition(host_login: Path, monkeypatch: pytest.MonkeyPatch,
                                            change: str, code: str, kept: str) -> None:
    error = _close(host_login, monkeypatch, change)
    assert host_login.read_text() == _login(f"synthetic-{kept}")
    assert error.code == code
    assert stop_kind(code) == ("terminal" if code == "credential-changed" else "notice")
    assert str(host_login.parent) not in str(error) and "synthetic-" not in str(error)


@pytest.mark.ac("gh-815:AC-2")
@pytest.mark.parametrize(("change", "reason"), [("missing", "verify"), ("collision", "restore"), ("in-place", "restore")])
def test_interrupted_run_reports_the_login_stop_without_retrying(
        tmp_path: Path, host_login: Path, monkeypatch: pytest.MonkeyPatch, change: str, reason: str,
        make_target: Callable[..., Path], write_draft: Callable[..., list[str]],
        approvals: Callable[..., tuple[str, int]]) -> None:
    target, out = make_target(tmp_path), tmp_path / "run"
    _ = write_draft(out, families=6)
    case_hash, budget = approvals(target, out)
    state = Search(target)
    state.evaluate_fault = lambda _: ProviderCrash("interrupted")
    state.close_error = _close(host_login, monkeypatch, change)
    with pytest.raises(ProviderCrash, match="interrupted") as first:
        _ = run(target, out, MODEL, live=True, factory=state.factory, approve_cases=case_hash, approve_budget=budget)
    record = read(out / "run.json")
    assert record["failure_code"] == "credential-changed" and record["failure"] == "interrupted"
    assert reason in str(record["close_failure"])
    assert record["calls"] and state.search_calls
    before = (state.invokes, state.search_calls, state.holdout_calls)
    state.preflight_error = AssertionError("a terminal resume must not reach the provider")
    for live in (False, True):
        with pytest.raises(Stop) as stopped:
            _ = run(target, out, MODEL, live=live, factory=state.factory)
        data = stopped.value.data
        assert data["stop"] == "run-terminated" and data["failure_code"] == "credential-changed"
        assert reason in str(stopped.value) and f'{record["calls"]} recorded calls' in str(stopped.value)
        assert "diagnostic only" in str(stopped.value)
        assert "Check provider charges" in str(data["next"])
        assert "Log in again" in str(data["next"]) and "new directory" in str(data["next"])
        evidence = str((record["close_failure"], first.value.__notes__, data))
        assert str(host_login.parent) not in evidence and "synthetic-" not in evidence
    assert (state.invokes, state.search_calls, state.holdout_calls) == before
    assert read(out / "run.json") == record
    with pytest.raises(ValueError, match="export requires a completed run"):
        _ = export(out, tmp_path / "export")


@pytest.mark.ac("gh-815:AC-3")
@pytest.mark.parametrize(("detail", "calls"), [
    (None, 0),
    ({"code": "credential-changed", "message": "old login path: private-text"}, 158),
    ({"code": "credential-changed", "message": ["private-text"]}, True),
    ({"code": "other", "message": "login-unverified: private-text"}, -1),
])
def test_unknown_login_stops_never_echo_the_record(detail: object, calls: object) -> None:
    with pytest.raises(Stop) as stopped:
        refuse_terminated({"failure_code": "credential-changed", "close_failure": detail, "calls": calls})
    assert stopped.value.code == "run-terminated" and "unknown" in str(stopped.value)
    assert "private-text" not in str(stopped.value.data)
    expected = f"{calls} recorded calls" if type(calls) is int and calls >= 0 else "call count unavailable"
    assert expected in str(stopped.value)


@pytest.mark.ac("gh-815:AC-3")
def test_known_reason_does_not_make_saved_text_safe() -> None:
    detail = {"code": "credential-changed", "message": "login-unverified: private-text"}
    with pytest.raises(Stop) as stopped:
        refuse_terminated({"failure_code": "credential-changed", "close_failure": detail, "calls": 1})
    assert "verify" in str(stopped.value) and "1 recorded call." in str(stopped.value)
    assert "private-text" not in str(stopped.value.data)
