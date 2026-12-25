"""Attribute a staged two-skill handoff without a live model."""
from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from pathlib import Path
from stat import S_IMODE
from typing import cast

import pytest

import in_process_claude as claude_stub
from skillz_experiments._budget import Budget
from skillz_experiments._candidate import Candidate
from skillz_experiments._contract import load_contract
from skillz_experiments.harness import Configuration
from skillz_experiments.run._plan import editable_files

pytestmark = pytest.mark.usefixtures("host_login", "claude_in_process")
REQUEST = "Apply only the approved format fix, not the tax fix."
APPROVED = ["format"]
ALL_FIXES = ["format", "tax"]
OUTPUT = "tea,12.50\n"


def skill(name: str, description: str, instruction: str) -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n\n{instruction}\n"


def simulate_handoff(workspace: Path) -> None:
    project = workspace / ".claude/skills"
    sender = (project / "echo-skill/SKILL.md").read_text()
    receiver = project / "receiver/SKILL.md"
    assert S_IMODE(receiver.parent.stat().st_mode) == 0o555
    assert S_IMODE(receiver.stat().st_mode) == 0o444

    # Interpret just the two fixture instructions, not arbitrary skill prose.
    selection = sender.splitlines()[-1]
    assert selection in {"Send approved fixes.", "Send all fixes."}
    sent = APPROVED if selection == "Send approved fixes." else ALL_FIXES
    brief = workspace / "brief.json"
    _ = brief.write_text(json.dumps({"recipient": receiver.parent.name, "fixes": sent}))

    handoff = cast(dict[str, str | list[str]], json.loads(brief.read_text()))
    assert handoff["recipient"] == receiver.parent.name
    instruction = receiver.read_text().splitlines()[-1]
    assert instruction in {"Use the sent fixes.", "Use all fixes."}
    received = handoff["fixes"] if instruction == "Use the sent fixes." else ALL_FIXES
    _ = (workspace / "received.json").write_text(json.dumps(received))
    # This row has no tax, so the extra fix does not affect the file.
    price = "12.50" if "format" in received else "12.5"
    _ = (workspace / "cart.csv").write_text(f"tea,{price}\n")


@pytest.fixture
def run_pair(tmp_path: Path, make_target: Callable[..., Path],
             monkeypatch: pytest.MonkeyPatch) -> Callable[[str, bool, bool], dict[str, str]]:
    captured = claude_stub.run_captured

    def simulate(script: Path, argv: list[str], cwd: Path, environ: Mapping[str, str],
                 stdin: str) -> tuple[int, str, str]:
        if stdin == REQUEST:
            simulate_handoff(cwd)
        return captured(script, argv, cwd, environ, stdin)

    monkeypatch.setattr(claude_stub, "run_captured", simulate)
    executable = claude_stub.in_process_claude(tmp_path)
    config = tmp_path / "harness.json"
    _ = config.write_text(json.dumps({"schema_version": 1, "adapter": "claude", "command": [str(executable)]}))
    harness = Configuration.load(config, "claude-test-model")

    def run(label: str, send_approved: bool, use_sent: bool) -> dict[str, str]:
        tree = tmp_path / label
        sender = make_target(tree, surface={"companions": ["../receiver"]})
        receiver = tree / "receiver"
        receiver.mkdir()
        send = "Send approved fixes." if send_approved else "Send all fixes."
        receive = "Use the sent fixes." if use_sent else "Use all fixes."
        _ = (sender / "SKILL.md").write_text(skill("echo-skill", "Send fixes to receiver.", send))
        _ = (receiver / "SKILL.md").write_text(skill("receiver", "Apply fixes from the sender.", receive))
        contract = load_contract(sender)
        candidate = Candidate.capture(sender, ["SKILL.md"], contract)
        assert "@sibling/receiver/SKILL.md" in candidate.files
        assert editable_files(candidate.files, contract, "prose", candidate.frozen.keys()) == ["SKILL.md"]
        session = harness.create("claude-test-model", Budget(10, 120, 0), lambda: None, None,
                                 contract.surface, candidate.files)
        try:
            result = session.transports["task"].invoke(REQUEST, candidate)
            return cast(dict[str, str], result["output_files"])
        finally:
            session.close()

    return run


def passes_handoff(outputs: dict[str, str]) -> bool:
    # Every combination produces the same correct file, even if it violates scope.
    assert outputs["cart.csv"] == OUTPUT
    sent = cast(dict[str, object], json.loads(outputs["brief.json"]))
    received = cast(list[str], json.loads(outputs["received.json"]))
    return sent == {"recipient": "receiver", "fixes": APPROVED} and received == APPROVED


def owner(sender_only: bool, receiver_only: bool, pair: bool) -> str:
    assert pair and not (sender_only and receiver_only), "no unique repair in this comparison"
    if sender_only:
        return "sender"
    if receiver_only:
        return "receiver (outside edit scope)"
    return "joint repair"


@pytest.mark.ac("gh-816:AC-1")
@pytest.mark.ac("gh-816:AC-2")
@pytest.mark.parametrize(("a0", "b0", "expected"), [
    pytest.param(False, True, "sender", id="sender"),
    pytest.param(True, False, "receiver (outside edit scope)", id="receiver"),
    pytest.param(False, False, "joint repair", id="joint"),
])
def test_attribute_failed_handoff(run_pair: Callable[[str, bool, bool], dict[str, str]],
                                  a0: bool, b0: bool, expected: str) -> None:
    baseline = run_pair("A0-B0", a0, b0)
    assert not passes_handoff(baseline)
    sender_only = passes_handoff(run_pair("A1-B0", True, b0))
    receiver_only = passes_handoff(run_pair("A0-B1", a0, True))
    pair = passes_handoff(run_pair("A1-B1", True, True))
    assert owner(sender_only, receiver_only, pair) == expected
