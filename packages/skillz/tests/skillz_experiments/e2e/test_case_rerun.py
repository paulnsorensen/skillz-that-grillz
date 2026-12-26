"""An approved rerun scores one trial through an actual CLI process."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from case_rerun_support import approval, saved, scratch as scratch, set_visibility
from skillz_experiments._budget import Budget, BudgetExhausted
from support import call_cli, read_events, snapshot


@pytest.mark.ac("gh-306:AC-5")
@pytest.mark.parametrize(("harness", "arm", "setup", "level"), [
    ("codex", "seed", ["sandbox-probe"] * 3, 1), ("claude", "winner", ["preflight"] * 6, 4),
])
def test_approved_rerun_scores_one_trial_and_keeps_no_transcript(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path, harness: str, arm: str, setup: list[str], level: int,
) -> None:
    scenario, log, args = saved(tmp_path, monkeypatch, harness, arm=arm)
    if harness == "claude":
        set_visibility(scenario, "public")
    before = snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)
    flags = approval(args, tmp_path)
    assert not log.exists()
    status, result, error = call_cli([*args, *flags], tmp_path)
    assert status == 0, error
    assert result == {"case": "t0", "arm": arm, "split": "validation", "source": "rerun", "harness": harness,
                      "model": "offline-test", "judge_model": "offline-test",
                      "live_calls": 8 if harness == "claude" else 2, "status": "scored", "loaded": True,
                      "calls_by_role": {"task": 1, "judge": 1} | ({"preflight": 6} if harness == "claude" else {}),
                      "judge_score": 1.0 if level == 4 else 0.0, "criteria": [{"id": "text", "level": level}]}
    events = read_events(log.parent)
    assert [entry["role"] for entry in events] == [*setup, "task", "judge"]
    assert "Transform fixture.md" in str(events[-2]["prompt"])
    assert "UNRELATED-HOLDOUT" not in json.dumps(events)
    assert (snapshot(scenario.out), snapshot(scenario.target), snapshot(scratch)) == before


@pytest.mark.ac("gh-306:AC-6")
def test_rerun_budget_limits_roles_and_retries_at_claim() -> None:
    budget = Budget(3, 15, reserve=0, rerun_preflight=1)
    budget.claim(role="preflight")
    with pytest.raises(BudgetExhausted):
        budget.claim(role="preflight")
    with pytest.raises(BudgetExhausted):
        budget.claim(role="reflection")
    with pytest.raises(BudgetExhausted):
        budget.claim(holdout=True)
    with pytest.raises(BudgetExhausted):
        budget.retry()
    budget.claim(role="task")
    with pytest.raises(BudgetExhausted):
        budget.claim(role="task")
    budget.claim(role="judge")
    assert budget.calls_by_role == {"preflight": 1, "task": 1, "judge": 1}
