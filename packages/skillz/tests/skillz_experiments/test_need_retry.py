"""The one retry of a `need` control trial that touched a skill."""
from __future__ import annotations

import json
from pathlib import Path
from threading import local
from typing import cast

import pytest
from typing_extensions import override

from _need_skill import FakeNeed, write_skill
from claude_need import need
from skillz_experiments._cases import Case, CodedError
from skillz_experiments.run import Stop

MODEL = "claude-test-model"
TOUCHED = [{"tool": "Bash", "input": "ls .claude/skills"}]


class Touching(FakeNeed):
    """A control trial touches a skill in its first `touches` attempts: 0, 1, or 2 (every attempt)."""

    def __init__(self, touches: int) -> None:
        super().__init__(control={"cost_usd": 0.125})
        self.touches: int = touches
        self.last: local = local()  # One trial makes its attempts in one thread, so the thread holds its last answer.

    @override
    def control(self, case: Case, *, contract: object, prompt: str | None = None, checks: object) -> dict[str, object]:
        result = super().control(case, contract=contract, prompt=prompt, checks=checks)
        touched = self.touches == 2 or (self.touches == 1 and not getattr(self.last, "touched", False))
        self.last.touched = touched
        return result | {"score": None, "status": "control-contaminated", "touched": TOUCHED} if touched else result


class Breaking(Touching):
    """The second attempt of a control trial raises."""

    @override
    def control(self, case: Case, *, contract: object, prompt: str | None = None, checks: object) -> dict[str, object]:
        if getattr(self.last, "touched", False):
            raise CodedError("isolation-failed", "the retry stops here")
        return super().control(case, contract=contract, prompt=prompt, checks=checks)


def measured(target: Path, out: Path, fake: FakeNeed) -> dict[str, object]:
    with pytest.raises(Stop) as stopped:
        _ = need(target, out, MODEL, factory=FakeNeed().open)
    data = stopped.value.data
    return need(target, out, MODEL, live=True, factory=fake.open, approve_cases=cast(str, data["suite_hash"]),
                approve_budget=cast(dict[str, int], data["estimate"])["calls"])


def control_rows(result: dict[str, object]) -> list[dict[str, object]]:
    return [row for row in cast(list[dict[str, object]], result["trials"]) if row["arm"] == "control"]


@pytest.mark.ac("gh-933:AC-41")
def test_a_control_trial_that_touched_a_skill_runs_again_and_is_scored(tmp_path: Path) -> None:
    fake = Touching(1)

    result = measured(write_skill(tmp_path), tmp_path / "run", fake)

    rows = control_rows(result)
    assert [(row["status"], row["score"]) for row in rows] == [("scored", 0.0)] * 2
    assert [row["voided"] for row in rows] == [[{"touched": TOUCHED, "task_tokens": 25, "cost_usd": 0.125}]] * 2
    assert len([call for call in fake.calls if call[0] == "control"]) == 4
    record = cast(dict[str, object], result["record"])
    assert cast(dict[str, dict[str, int]], record["controls"])["absence"] == {"passed": 2, "total": 2}
    [family] = cast(list[dict[str, object]], record["families"])
    assert family["finding"] != "unscored"
    # The spend of a voided attempt is not the work that the arms compare.
    assert cast(dict[str, dict[str, object]], record["cost"])["control"] == {"task_tokens": 50, "usd": 0.25}


@pytest.mark.ac("gh-933:AC-41")
def test_a_control_trial_runs_again_one_time_only(tmp_path: Path) -> None:
    fake = Touching(2)

    result = measured(write_skill(tmp_path), tmp_path / "run", fake)

    rows = control_rows(result)
    assert [(row["status"], row["score"], row["touched"]) for row in rows] == [("control-contaminated", None, TOUCHED)] * 2
    assert [len(cast(list[object], row["voided"])) for row in rows] == [1, 1]
    assert len([call for call in fake.calls if call[0] == "control"]) == 4
    [family] = cast(list[dict[str, object]], cast(dict[str, object], result["record"])["families"])
    assert family["finding"] == "unscored"


@pytest.mark.ac("gh-933:AC-41")
def test_a_clean_control_trial_holds_no_voided_attempt(tmp_path: Path) -> None:
    result = measured(write_skill(tmp_path), tmp_path / "run", Touching(0))

    assert all("voided" not in row for row in cast(list[dict[str, object]], result["trials"]))


@pytest.mark.ac("gh-933:AC-41")
def test_a_retry_that_raises_keeps_the_voided_attempt_in_the_failed_run(tmp_path: Path) -> None:
    out = tmp_path / "run"

    with pytest.raises(CodedError, match="the retry stops here"):
        _ = measured(write_skill(tmp_path), out, Breaking(1))

    document = cast(dict[str, object], json.loads((out / "need.json").read_text()))
    rows = [row for row in cast(list[dict[str, object]], document["trials"]) if row["arm"] == "control"]
    assert document["phase"] == "failed" and rows
    assert all((row["status"], row["touched"], row["cost_usd"]) == ("control-contaminated", TOUCHED, 0.125)
               for row in rows)
