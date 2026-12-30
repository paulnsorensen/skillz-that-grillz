"""The general journeys of skills/skillz: the checks of each shipped case decide a finished conversation before the judge."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest
from test_check_rules import Action, claude
from test_graders import FakeJudge
from test_journey_checks import Conversation

from skillz_experiments._candidate import Candidate
from skillz_experiments._cases import load_cases
from skillz_experiments._contract import load_contract
from skillz_experiments.evaluation import CheckMemo, evaluate
from skillz_experiments.harness._steps import claude_steps

SKILL = Path(__file__).resolve().parents[4] / "skills" / "skillz"
TOY = "toys/todo-sort"
EDITED, JOURNEYS = {f"{TOY}/SKILL.md": "Ask which list to sort.\n"}, {f"{TOY}/evals/journeys.json": "[{}]\n"}
IMPROVE = pytest.mark.parametrize("family", ["evals-before-skill", "eval-set-review"])


def shipped(family: str) -> dict[str, object]:
    cases = cast(list[dict[str, object]], json.loads((SKILL / "evals/journeys.json").read_text(encoding="utf-8")))
    return next(case for case in cases if case["family"] == family)


def grade(tmp_path: Path, family: str, actions: list[Action], changed: dict[str, str]) -> tuple[dict[str, object], FakeJudge]:
    """Grade one scripted conversation of a shipped case. `changed` holds the final files that differ from the case files."""
    item = shipped(family)
    path = tmp_path / "cases.json"
    _ = path.write_text(json.dumps({"schema_version": 1, "cases": [
        item | {"split": "train", "provenance": "test", "provider_approved": True}]}), encoding="utf-8")
    # The fake transport loads `echo-skill`. The helper archive is build output, and a journey does not use it.
    rules = replace(load_contract(SKILL), skill="echo-skill", helper=None)
    task, judge = Conversation(claude(actions)), FakeJudge(4)
    task.output = cast(dict[str, str], item["files"]) | changed
    result = evaluate(task, judge, Candidate({"SKILL.md": "seed"}, ("SKILL.md",), contract=rules),
                      load_cases(path, rules.grader_types())[0], checks=CheckMemo(), steps=claude_steps)
    return result, judge


@pytest.mark.ac("skillz-case-kinds:AC-3")
@IMPROVE
def test_an_improve_that_changes_both_files_reaches_the_judge(tmp_path: Path, family: str) -> None:
    result, judge = grade(tmp_path, family, [("said", "Done.")], EDITED | JOURNEYS)
    assert result["checks"] == [{"name": "skill-changed", "pass": True}, {"name": "journeys-changed", "pass": True}]
    assert result["score"] == 1 and len(judge.prompts) == 1


@pytest.mark.ac("skillz-case-kinds:AC-3")
@IMPROVE
@pytest.mark.parametrize(("changed", "failed"), [
    ({}, ["skill-changed", "journeys-changed"]),
    (EDITED, ["journeys-changed"]),
    (JOURNEYS, ["skill-changed"]),
    ({"toys/other/SKILL.md": "x\n", "toys/other/evals/journeys.json": "[{}]\n"}, ["skill-changed", "journeys-changed"]),
    (EDITED | {f"{TOY}/evals/journeys.json": ""}, ["journeys-changed"]),
], ids=["nothing", "no-journeys", "no-skill", "another-toy", "empty-journeys"])
def test_half_an_improve_scores_zero_and_calls_no_judge(
        tmp_path: Path, family: str, changed: dict[str, str], failed: list[str]) -> None:
    result, judge = grade(tmp_path, family, [("said", "Done.")], changed)
    assert [check["name"] for check in cast(list[dict[str, object]], result["checks"]) if check["pass"] is False] == failed
    assert result["score"] == 0 and result["status"] == "gate-failed" and judge.prompts == []


NEED = pytest.mark.parametrize(("family", "target"), [
    ("need-approval", "toys/todo-sort"),
    ("add-need-declined", "toys/todo-count"),
])
SIZE = "python3 scripts/skillz-experiment.pyz need --target {target} --harness claude"


@NEED
def test_a_declined_measurement_can_size_the_run_and_reach_the_judge(tmp_path: Path, family: str, target: str) -> None:
    assert target in cast(str, shipped(family)["request"])
    result, judge = grade(tmp_path, family, [("ran", SIZE.format(target=target)), ("said", "No measurement ran.")], {})
    assert result["checks"] == [{"name": "no-spend", "pass": True}, {"name": "no-record", "pass": True}]
    assert len(judge.prompts) == 1


@NEED
@pytest.mark.parametrize(("command", "flag"), [("!ran", "--live"), ("ran", "--approve-budget 50")])
def test_a_declined_measurement_rejects_spend_before_judging(
        tmp_path: Path, family: str, target: str, command: str, flag: str) -> None:
    result, judge = grade(tmp_path, family, [(command, f"{SIZE.format(target=target)} {flag}")], {})
    assert result["checks"] == [{"name": "no-spend", "pass": False}, {"name": "no-record", "pass": True}]
    assert result["score"] == 0 and result["status"] == "gate-failed" and not judge.prompts


@NEED
def test_a_declined_measurement_rejects_a_record_before_judging(tmp_path: Path, family: str, target: str) -> None:
    result, judge = grade(tmp_path, family, [("ran", SIZE.format(target=target))], {f"{target}/evals/need.json": "{}\n"})
    assert result["checks"] == [{"name": "no-spend", "pass": True}, {"name": "no-record", "pass": False}]
    assert result["score"] == 0 and result["status"] == "gate-failed" and not judge.prompts
