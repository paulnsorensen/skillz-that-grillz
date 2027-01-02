"""Reject rerun inputs that do not match the selected saved case."""
from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from case_rerun_support import CaseCli, approval, change, local_cli as local_cli, saved
from skillz_experiments._candidate import Candidate
from skillz_experiments._intake import intake_contract
from skillz_experiments._records import read, write
from support import call_cli, snapshot


@pytest.mark.ac("gh-306:AC-4")
@pytest.mark.parametrize(("invalid", "reason"), [
    ("holdout", "development case"), ("unknown", "development case"), ("wrong-arm", "frozen candidate"),
    ("candidate", "frozen candidate"), ("contract", "frozen record"), ("case", "frozen case"),
    ("symlink", "symlinks"), ("record-link", "valid run.json"), ("command", "invalid rerun arguments"),
    ("model", "harness configuration"), ("outcome", "stored outcome"), ("runtime", "target-not-built"),
])
def test_refuses_unmatched_or_unsafe_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, local_cli: CaseCli, invalid: str, reason: str,
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "codex")
    cli = call_cli if invalid in {"command", "record-link"} else local_cli
    flags = approval(args, tmp_path, cli=cli)
    record = scenario.out / "run.json"
    if invalid in ("holdout", "unknown"):
        change(args, "--case", "hidden" if invalid == "holdout" else "PRIVATE-CASE-ID")
    elif invalid == "wrong-arm":
        change(args, "--arm", "winner")
    elif invalid == "candidate":
        _ = (scenario.target / "SKILL.md").write_text(scenario.original + "\nChanged.\n")
    elif invalid == "runtime":
        _ = (scenario.target / "SKILL.md").write_text(scenario.original + "\nRun `python3 -I scripts/fromargs.pyz run scripts/t.py`.\n")
    elif invalid == "contract":
        contract = scenario.target / "evals/autoimprove.json"
        write(contract, read(contract) | {"invocation": "$transform-skill changed"})
    elif invalid == "case":
        write(tmp_path / "trusted.json", [scenario.draft[0] | {"request": "PRIVATE-DRAFT-TEXT"}])
    elif invalid == "symlink":
        link = tmp_path / "target-alias"
        link.symlink_to(scenario.target)
        change(args, "--target", str(link))
    elif invalid == "record-link":
        copy = tmp_path / "run-copy.json"
        _ = record.rename(copy)
        record.symlink_to(copy)
    elif invalid == "command":
        change(args, "--harness", "PRIVATE-WRAPPER")
    elif invalid == "model":
        change(args, "--model", "PRIVATE-MODEL")
    elif invalid == "outcome":
        document = read(record)
        cast(list[dict[str, object]], document["outcomes"])[0]["case_hash"] = "not-the-case"
        write(record, document)
    before = snapshot(scenario.out), snapshot(scenario.target)
    status, result, error = cli([*args, *flags], tmp_path)
    assert status in (2, 3) and not result and reason in error, (status, result, error)
    assert "PRIVATE-" not in error
    assert not log.exists()
    assert (snapshot(scenario.out), snapshot(scenario.target)) == before


@pytest.mark.ac("gh-306:AC-4")
def test_refuses_matching_case_with_command_grader(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, log, args = saved(tmp_path, monkeypatch, "codex", judged=False)
    status, result, error = call_cli(args, tmp_path)
    assert status == 3 and not result and "judge grader" in error, (status, result, error)
    assert not log.exists()

@pytest.mark.ac("gh-306:AC-4")
def test_refuses_matching_contract_with_custom_agent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, "claude")
    contract_file = scenario.target / "evals/autoimprove.json"
    write(contract_file, read(contract_file) | {"surface": {"agents": ["agents/worker.md"]}})
    agent = scenario.target / "agents/worker.md"
    agent.parent.mkdir()
    _ = agent.write_text("PRIVATE-CUSTOM-AGENT")
    contract = intake_contract(scenario.target)
    record = scenario.out / "run.json"
    write(record, read(record) | {"contract": contract.data(), "contract_hash": contract.identity,
                                  "seed_hash": Candidate.capture(scenario.target, [], contract).identity})
    status, result, error = call_cli(args, tmp_path)
    assert status == 3 and not result and "custom agents" in error, (status, result, error)
    assert "PRIVATE-" not in error
    assert not log.exists()
