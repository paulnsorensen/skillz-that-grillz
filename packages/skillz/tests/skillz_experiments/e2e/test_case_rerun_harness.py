"""Match saved harness settings before approving any rerun."""
from __future__ import annotations

from pathlib import Path

import pytest

from case_rerun_support import CaseCli, approval, local_cli as local_cli, saved
from skillz_experiments._records import read, write
from skillz_experiments.harness import ClaudeOptions, Configuration
from support import call_cli, snapshot


@pytest.mark.ac("gh-306:AC-3")
@pytest.mark.ac("gh-306:AC-4")
def test_rerun_effort_must_match_from_local_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "claude")
    record = scenario.out / "run.json"
    identity = Configuration.single("claude", "offline-test", ClaudeOptions.parse({"effort": "high"})).identity()
    write(record, read(record) | {"harness": identity, "claude_options": {"effort": "high"}})
    status, preview, error = call_cli([*args, "--effort", "high"], tmp_path)
    assert status == 0 and preview["live_calls"] == 0, error
    assert preview["effort"] == "high"
    for extras in ([], ["--effort", "low"]):
        status, result, error = call_cli([*args, *extras], tmp_path)
        assert status == 3 and not result and "harness configuration" in error
    status, result, error = call_cli([*args, "--effort", "invalid"], tmp_path)
    assert status == 2 and not result and "invalid rerun arguments" in error
    assert not log.exists()


@pytest.mark.ac("gh-306:AC-4")
@pytest.mark.parametrize("options", [
    {"sandbox_read": ["/private/synthetic-read-root"]}, {"sandbox_seconds": 19}, {"sandbox_seconds": 21},
])
def test_rerun_refuses_saved_nondefault_sandbox_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local_cli: CaseCli, options: dict[str, object],
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "claude")
    cli = call_cli if "sandbox_read" in options else local_cli
    flags = approval(args, tmp_path, cli=cli)
    record = scenario.out / "run.json"
    identity = Configuration.single("claude", "offline-test", ClaudeOptions.parse(options)).identity()
    write(record, read(record) | {"harness": identity, "claude_options": options})
    before = snapshot(scenario.out), snapshot(scenario.target)
    for extras in ([], flags):
        status, result, error = cli([*args, *extras], tmp_path)
        assert status == 3 and not result and "harness configuration" in error
        assert "/private/synthetic-read-root" not in error
    assert not log.exists()
    assert (snapshot(scenario.out), snapshot(scenario.target)) == before
