"""The control conversation on a fake Codex: it stages no skill, and it stops when Codex lists one."""
from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from skillz_experiments._budget import Budget
from skillz_experiments._cases import CodedError
from skillz_experiments.evaluation import Reply, Transcript
from skillz_experiments.harness._codex import Codex
from test_codex_journey import fake_codex
from test_journey import contract, journey_case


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
