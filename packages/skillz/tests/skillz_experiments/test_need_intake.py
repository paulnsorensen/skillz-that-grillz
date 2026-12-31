"""Fail closed at `need` intake; grade exact JSON from the real seed files."""
from __future__ import annotations

from pathlib import Path
from typing import final

import pytest
from _need_journey_skill import journey, stopped, write_journey_skill
from _need_skill import entry, write_json, write_skill
from fake_provider import FakeProvider
from skillz_experiments._budget import Budget
from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import Case, CodedError
from skillz_experiments.evaluation import CheckMemo, evaluate
from skillz_experiments.run import _need_suite


def write_graders(target: Path, kinds: dict[str, object], **fields: object) -> None:
    write_json(target / "evals/autoimprove.json", {"schema_version": 1, "status": "approved", "skill": "skillz",
                                                  "invocation": "/skillz", "kinds": kinds} | fields)


def test_a_selected_task_without_the_helper_input_stops_before_approval(tmp_path: Path) -> None:
    target = write_journey_skill(tmp_path)
    write_graders(target, {"task": {"grader": "judge", "rubric": "Grade the report."},
                           "journey": {"grader": "journey", "rubric": "Grade the plan.", "checks": []}},
                  helper={"path": "scripts/helper.py"})
    (target / "scripts").mkdir()
    _ = (target / "scripts/helper.py").write_text("print(42)\n")

    _, fake = stopped(target, tmp_path / "run", kinds=("journey",))
    assert fake.opened == 0
    with pytest.raises(CodedError, match=r"c1: .*fixture\.md") as error:
        _ = stopped(target, tmp_path / "run", kinds=("task",))
    assert error.value.code == "cases-invalid"


def test_a_custom_journey_requires_a_journey_grader_before_approval(tmp_path: Path) -> None:
    target = write_journey_skill(tmp_path, [journey(kind="planning")])
    write_graders(target, {"planning": {"grader": "command", "argv": ["/bin/true"]}})

    with pytest.raises(CodedError, match="j1.*planning.*journey") as error:
        _ = stopped(target, tmp_path / "run", kinds=("planning",))
    assert error.value.code == "contract-kinds"

    write_graders(target, {"planning": {"grader": "journey", "rubric": "Grade the plan.", "checks": []}})
    [case] = _need_suite.load(target, ("planning",)).cases
    assert case.kind == "planning" and case.journey is not None and case.journey.max_turns == 3


@final
class Answer(FakeProvider):
    def __init__(self, answer: str) -> None:
        self.budget = Budget(10, 120, 0)
        self.answer = answer

    def invoke(self, prompt: str, candidate: Candidate | None = None, case: Case | None = None,
               *, holdout: bool = False, schema: dict[str, object] | None = None) -> dict[str, object]:
        del prompt, case, holdout, schema
        answer = {"result_json": self.answer}
        events: list[dict[str, object]] = []
        if candidate is not None:
            answer["load_marker"] = candidate.identity
            events.append({"type": "item.completed", "item": {"type": "command_execution", "exit_code": 0,
                                                               "command": "cat .agents/skills/skillz/SKILL.md"}})
        return {"answer": answer, "workspace": "/work", "events": events}


@pytest.mark.parametrize("reference,wrong", [("42", "43"), ("null", "0"), ('{"a": true}', '{"a": 1}')])
def test_exact_json_scores_both_arms_against_the_seeded_reference(tmp_path: Path, reference: str, wrong: str) -> None:
    target = write_skill(tmp_path, [entry("c1", expected_output=reference)])
    write_graders(target, {"task": {"grader": "exact-json"}})
    suite = _need_suite.load(target)
    [case] = suite.cases
    candidate = Candidate.capture(target, [], suite.contract)
    checks = CheckMemo()

    for reply, score in ((reference, 1.0), (wrong, 0.0)):
        task = Answer(reply)
        skill = evaluate(task, task, candidate, case, checks=checks)
        control = evaluate.control(task, task, suite.contract, case, checks=checks)
        assert skill["loaded"] is True
        assert (skill["score"], control["score"]) == (score, score)


@pytest.mark.parametrize("reference,code", [("", "expected-missing"), ("Some report.", "expected-invalid"),
                                           ('{"value": NaN}', "expected-invalid")])
def test_exact_json_rejects_unusable_seeded_references_before_approval(tmp_path: Path, reference: str, code: str) -> None:
    target = write_skill(tmp_path, [entry("c1", expected_output=reference)])
    write_graders(target, {"task": {"grader": "exact-json"}})

    with pytest.raises(CodedError, match="c1.*expected_output") as error:
        _ = stopped(target, tmp_path / "run")
    assert error.value.code == code
