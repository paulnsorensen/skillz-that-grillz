"""The control conversation on a fake Codex: it stages no skill, and it stops when Codex lists one."""
from __future__ import annotations

from pathlib import Path
from typing import cast, final

import pytest
from typing_extensions import override

from _need_skill import FakeNeed
from skillz_experiments._budget import Budget
from skillz_experiments._cases import Case, CodedError
from skillz_experiments._contract import Contract
from skillz_experiments.evaluation import CheckMemo, Reply, Transcript
from skillz_experiments.harness._codex import Codex
from skillz_experiments.harness._control import control_trial
from skillz_experiments.harness._transport import Transport
from skillz_experiments.run._need_report import family_rows
from skillz_experiments.run._need_suite import Suite
from skillz_experiments.run._need_trials import run_trials
from test_codex_journey import fake_codex
from test_journey import contract, fake_claude, harness, journey_case


@pytest.mark.ac("gh-933:AC-30")
@pytest.mark.usefixtures("host_login")
def test_a_codex_control_conversation_runs_every_turn_with_no_skill(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_codex(tmp_path, monkeypatch, "control")
    case, _ = journey_case(tmp_path, contract(), 2)
    budget = Budget(5, 120, 0)
    transport = Codex("offline-test", budget, lambda: None)
    try:
        result = transport.converse("first request", None, case, False, lambda _text: Reply("next", False))
    finally:
        transport.close()
    assert [row["text"] for row in cast(Transcript, result["transcript"])] == [
        case.request, "turn=1 previous=none", "next", "turn=2 previous=first request"]
    assert cast(dict[str, object], result["answer"])["load_marker"] == "" and budget.calls == 2


@pytest.mark.ac("gh-933:AC-30")
@pytest.mark.usefixtures("host_login")
def test_a_codex_control_conversation_that_lists_a_skill_makes_no_model_call(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_codex(tmp_path, monkeypatch, "control_listed")
    case, _ = journey_case(tmp_path, contract(), 2)
    budget = Budget(5, 120, 0)
    transport = Codex("offline-test", budget, lambda: None)
    try:
        with pytest.raises(CodedError) as caught:
            _ = transport.converse("first request", None, case, False, lambda _text: Reply("next", False))
    finally:
        transport.close()
    assert caught.value.code == "isolation-failed" and budget.calls == 0


@final
class CodexControl(FakeNeed):
    """Keep the skill arm fixed while the production control arm runs against a fake app-server."""

    def __init__(self, task: Codex, judge: Transport) -> None:
        super().__init__()
        self.task, self.judge = task, judge

    @override
    def control(self, case: Case, *, contract: object, prompt: str | None = None,
                checks: object) -> dict[str, object]:
        assert isinstance(contract, Contract) and isinstance(checks, CheckMemo)
        return control_trial("codex", self.task, self.judge, contract, case, prompt=prompt, checks=checks, holdout=False)


@pytest.mark.ac("gh-933:AC-41")
@pytest.mark.usefixtures("host_login")
@pytest.mark.parametrize(("mode", "tool", "action"), [
    ("control_native", "fileChange", "skills/demo/SKILL.md"),
    ("control_child", "command_execution", "/usr/bin/cat skills/demo/SKILL.md"),
    ("control_text", "", ""),
])
def test_codex_journey_only_tool_inputs_can_void_a_control(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, tool: str, action: str) -> None:
    judge_home = tmp_path / "judge"
    judge_home.mkdir()
    judge_host = harness(judge_home, fake_claude(judge_home, "control"))
    fake_codex(tmp_path, monkeypatch, mode)
    budget = Budget(10, 120, 0)
    transport = Codex("offline-test", budget, lambda: None, agents=mode == "control_child")
    rules = contract()
    case, candidate = journey_case(tmp_path, rules, 1)
    rows: list[dict[str, object]] = []
    try:
        run_trials(CodexControl(transport, judge_host.transports["judge"]), candidate,
                   Suite(rules, (case,), {}, (), "test", ("journey",)), rows, CheckMemo())
    finally:
        transport.close()
        judge_host.close()

    controls = [row for row in rows if row["arm"] == "control"]
    assert len(controls) == 2
    if action:
        touch = [{"tool": tool, "input": action}]
        assert [(row["status"], row["score"], row.get("touched")) for row in controls] == [
            ("control-contaminated", None, touch)] * 2
        assert [[attempt["touched"] for attempt in cast(list[dict[str, object]], row["voided"])] for row in controls] == [
            [touch], [touch]]
        assert budget.calls == 4
        [family] = family_rows(rows)
        assert family["finding"] == "unscored"
    else:
        assert all(row["status"] == "scored" and "voided" not in row for row in controls)
        assert budget.calls == 2
