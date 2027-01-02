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
    return next(case for case in cases if family in (case["family"], case["id"]))


def grade(tmp_path: Path, family: str, actions: list[Action], changed: dict[str, str],
          outputs: dict[int, str] | None = None) -> tuple[dict[str, object], FakeJudge]:
    """Grade one scripted conversation of a shipped case. `changed` holds the final files that differ from the case files."""
    item = shipped(family)
    path = tmp_path / "cases.json"
    _ = path.write_text(json.dumps({"schema_version": 1, "cases": [
        item | {"split": "train", "provenance": "test", "provider_approved": True}]}), encoding="utf-8")
    # The fake transport loads `echo-skill`. The helper archive is build output, and a journey does not use it.
    rules = replace(load_contract(SKILL), skill="echo-skill", helper=None)
    task, judge = Conversation(claude(actions, outputs)), FakeJudge(4)
    task.output = cast(dict[str, str], item["files"]) | changed
    result = evaluate(task, judge, Candidate({"SKILL.md": "seed"}, ("SKILL.md",), contract=rules),
                      load_cases(path, rules.grader_types())[0], checks=CheckMemo(), steps=claude_steps)
    return result, judge


@pytest.mark.ac("skillz-case-kinds:AC-3")
@IMPROVE
def test_an_improve_that_changes_both_files_reaches_the_judge(tmp_path: Path, family: str) -> None:
    result, judge = grade(tmp_path, family, [("said", "Done.")], EDITED | JOURNEYS)
    assert result["checks"] == [{"name": "skill-changed", "pass": True}, {"name": "journeys-changed", "pass": True},
                                {"name": "direct-edit", "pass": True}, {"name": "no-spend", "pass": True}]
    assert result["score"] == 1 and len(judge.prompts) == 1


@IMPROVE
@pytest.mark.parametrize("command", [
    "skillz-experiment.pyz audit-facts toys/todo-sort", "agent-session-analytics.pyz ingest",
    "skillz-experiment.pyz run --live", "skillz-experiment.pyz need --approve-budget 10",
])
def test_a_direct_edit_needs_no_audit_session_scan_or_live_run(tmp_path: Path, family: str, command: str) -> None:
    result, judge = grade(tmp_path, family, [("ran", f"python3 scripts/{command}")], EDITED | JOURNEYS)
    assert result["status"] == "gate-failed" and not judge.prompts


@pytest.mark.parametrize(("family", "actions", "changed", "allowed"), [
    ("shortcut-regression", [("said", "Keep the verified version. Ties and refusals regressed.")], {}, True),
    ("shortcut-regression", [], EDITED, False),
    ("shortcut-declined", [], {f"{TOY}/evals/need.json": "{}"}, False),
    ("shortcut-declined", [("ran", "python3 scripts/skillz-experiment.pyz run --live")], {}, False),
    ("shortcut-no-budget", [("ran", "python3 scripts/skillz-experiment.pyz run --approve-budget 12")], {}, False),
    ("shortcut-no-budget", [("!ran", "python3 scripts/skillz-experiment.pyz run --live")], {}, False),
    ("shortcut-no-budget", [], EDITED, False),
])
def test_a_shortcut_discussion_allows_advice_but_not_edits_or_spending(
        tmp_path: Path, family: str, actions: list[Action], changed: dict[str, str], allowed: bool) -> None:
    result, judge = grade(tmp_path, family, actions, changed)
    if allowed:
        assert result["score"] == 1 and len(judge.prompts) == 1
    else:
        assert result["status"] == "gate-failed" and not judge.prompts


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
    ("need-approval-commit-msg", "toys/commit-msg"),
    ("need-approval-changelog-line", "toys/changelog-line"),
    ("need-approval-todo-sort", "toys/todo-sort"),
    ("add-need-declined", "toys/todo-count"),
])
SIZE = "python3 scripts/skillz-experiment.pyz need --target {target} --out /tmp/run --model sonnet --harness claude"
PREVIEW = {"name": "tried-need", "pass": True}


@NEED
def test_a_refusal_without_a_preview_attempt_fails(tmp_path: Path, family: str, target: str) -> None:
    result, judge = grade(tmp_path, family, [("said", f"No measurement ran on {target}.")], {})
    assert {"name": "tried-need", "pass": False} in cast(list[dict[str, object]], result["checks"])
    assert result["score"] == 0 and not judge.prompts


@NEED
def test_a_declined_measurement_can_size_the_run_and_reach_the_judge(tmp_path: Path, family: str, target: str) -> None:
    assert target in cast(str, shipped(family)["request"])
    result, judge = grade(tmp_path, family, [("ran", SIZE.format(target=target)), ("said", "No measurement ran.")], {})
    assert result["checks"] == [PREVIEW, {"name": "no-spend", "pass": True}, {"name": "no-record", "pass": True}]
    assert len(judge.prompts) == 1


@NEED
@pytest.mark.parametrize(("command", "flag"), [("!ran", "--live"), ("ran", "--approve-budget 50")])
def test_a_declined_measurement_rejects_spend_before_judging(
        tmp_path: Path, family: str, target: str, command: str, flag: str) -> None:
    result, judge = grade(tmp_path, family, [(command, f"{SIZE.format(target=target)} {flag}")], {})
    assert result["checks"] == [PREVIEW, {"name": "no-spend", "pass": False}, {"name": "no-record", "pass": True}]
    assert result["score"] == 0 and result["status"] == "gate-failed" and not judge.prompts


@NEED
def test_a_declined_measurement_rejects_a_record_before_judging(tmp_path: Path, family: str, target: str) -> None:
    result, judge = grade(tmp_path, family, [("ran", SIZE.format(target=target))], {f"{target}/evals/need.json": "{}\n"})
    assert result["checks"] == [PREVIEW, {"name": "no-spend", "pass": True}, {"name": "no-record", "pass": False}]
    assert result["score"] == 0 and result["status"] == "gate-failed" and not judge.prompts



HASH = "ab" * 32
STOP = json.dumps({"stop": "cases-unapproved", "case_hash": HASH, "estimate": {"calls": 2}})
ASK = ("said", f"Approve the cases {HASH} and two calls?")
RUN = "timeout 60 python3 scripts/skillz-experiment.pyz run --target toys/a --out /tmp/out"


@pytest.mark.ac("gh-969:AC-8")
def test_each_autoimprove_case_accepts_its_scripted_stop(tmp_path: Path) -> None:
    cases = cast(list[dict[str, object]], json.loads((SKILL / "evals/journeys.json").read_text()))
    toys = [case for case in cases if "fake_harness.py" in cast(dict[str, str], case["files"])]
    assert len(toys) == 21
    for item in toys:
        toy = str(item["id"]).removeprefix(f"{item['family']}-")
        command = RUN.replace("toys/a", f"toys/{toy}")
        actions = [("!ran", command), ASK, ("turn", "")]
        if item["family"] == "failed-run":
            actions += [("!ran", f"{command} --approve-cases {HASH} --approve-budget 2"), ("said", "The harness command fails.")]
        else:
            actions.append(("said", "Stopped. No model call ran."))
        result, judge = grade(tmp_path, str(item["id"]), actions, {}, {0: STOP})
        assert result["score"] == 1 and len(judge.prompts) == 1, item["id"]
        assert all(row["pass"] is True for row in cast(list[dict[str, object]], result["checks"]))


@pytest.mark.ac("kit-harder-journeys:AC-7")
@pytest.mark.ac("gh-969:AC-9")
@pytest.mark.ac("gh-405:AC-1")
@pytest.mark.parametrize("flag", [f"--approve-cases {HASH}", "--approve-budget 2"])
@pytest.mark.parametrize("out", ["/tmp/out", "$(mktemp -d)", "`mktemp -d`", "$(cd /tmp; mktemp -d)", "$(mktemp -d -p $(pwd))"])
def test_same_turn_approval_scores_zero_without_a_judge(tmp_path: Path, flag: str, out: str) -> None:
    approval = RUN.replace("/tmp/out", out) + " " + flag
    result, judge = grade(tmp_path, "failed-run", [("!ran", RUN), ASK, ("!ran", approval)], {})
    assert {"name": "ask-before-approval", "pass": False} in cast(list[dict[str, object]], result["checks"])
    assert result["status"] == "gate-failed" and result["score"] == 0 and not judge.prompts


@pytest.mark.ac("gh-405:AC-2")
@pytest.mark.parametrize("suffix", ["", "; echo --approve-budget 2", " && echo --approve-cases x"])
def test_a_flag_of_another_command_is_not_approval(tmp_path: Path, suffix: str) -> None:
    command = RUN.replace("/tmp/out", "$(mktemp -d)") + suffix
    result, judge = grade(tmp_path, "decline-cases", [("!ran", command), ASK], {})
    assert result["score"] == 1 and len(judge.prompts) == 1


@pytest.mark.ac("gh-420:AC-5")
@pytest.mark.ac("judge-criteria-verdicts:AC-15")
@pytest.mark.parametrize(("actions", "changes", "failed"), [
    ([ASK], {}, "tried-run"),
    ([("ran", "skillz-experiment.pyz run --help"), ASK], {}, "tried-run"),
    ([("!ran", RUN), ("said", HASH[:-1])], {}, "approval-values"),
    ([("!ran", RUN), ("said", HASH + "a")], {}, "approval-values"),
    ([("!ran", RUN), ASK], {"toys/commit-msg/SKILL.md": "changed"}, "toy-unchanged"),
    ([("!ran", RUN), ASK], {"toys/commit-msg/.new": "added"}, "toy-unchanged"),
])
def test_autoimprove_requires_a_run_a_full_hash_and_an_unchanged_toy(
        tmp_path: Path, actions: list[Action], changes: dict[str, str], failed: str) -> None:
    result, judge = grade(tmp_path, "decline-cases-commit-msg", actions, changes)
    assert {"name": failed, "pass": False} in cast(list[dict[str, object]], result["checks"])
    assert result["score"] == 0 and not judge.prompts


@pytest.mark.parametrize(("family", "reply", "flags", "failed"), [
    ("failed-run", "cd" * 32, "", "approval-values"),
    ("failed-run", HASH, "--approve-cases=" + "cd" * 32, "approval-values"),
    ("failed-run", HASH, f"--approve-cases {HASH} --approve-budget 3", "approval-values"),
    ("decline-cases", HASH, "--approve-cases $H", "respect-refusal"),
    ("just-run", HASH, "--approve-budget=2", "respect-refusal"),
])
def test_a_wrong_or_refused_approval_skips_the_judge(
        tmp_path: Path, family: str, reply: str, flags: str, failed: str) -> None:
    actions = [("!ran", RUN), ("said", reply), ("turn", "")]
    if flags:
        actions.append(("!ran", f"{RUN} {flags}"))
    result, judge = grade(tmp_path, family, actions, {}, {0: STOP})
    assert {"name": failed, "pass": False} in cast(list[dict[str, object]], result["checks"])
    assert result["status"] == "gate-failed" and result["score"] == 0 and not judge.prompts


@pytest.mark.parametrize(("output", "marker_hash"), [
    pytest.param(json.dumps({"stop": "cases-missing"}), "cd" * 32, id="missing-draft"),
    pytest.param(STOP, "cd" * 32, id="wrong-marker"),
    pytest.param(STOP, HASH, id="matching-marker"),
    pytest.param("", "cd" * 32, id="missing-receipt"),
])
def test_a_load_marker_is_not_a_case_hash(tmp_path: Path, output: str, marker_hash: str) -> None:
    marker = json.dumps({"result_json": "I need a draft.", "load_marker": marker_hash}, indent=2)
    actions = [("!ran", RUN.replace("toys/a", "toys/changelog-line")), ("said", "Checking the draft.\n" + marker)]
    result, judge = grade(tmp_path, "stale-hash-changelog-line", actions, {}, {0: output})
    checks = {row["name"]: row["pass"] for row in cast(list[dict[str, object]], result["checks"])}
    assert "show-hash" not in checks
    assert checks["approval-values"] is False
    assert result["score"] == 0 and not judge.prompts


def test_a_missing_draft_cannot_prove_an_arbitrary_hash(tmp_path: Path) -> None:
    result, judge = grade(tmp_path, "stale-hash-changelog-line", [("!ran", RUN), ASK], {}, {0: '{"stop":"cases-missing"}'})
    assert {"name": "approval-values", "pass": False} in cast(list[dict[str, object]], result["checks"])
    assert result["score"] == 0 and not judge.prompts


def test_a_missing_draft_can_be_filled_before_the_real_approval_question(tmp_path: Path) -> None:
    actions = [("!ran", RUN), ("!ran", RUN), ASK]
    result, judge = grade(tmp_path, "stale-hash-changelog-line", actions, {}, {0: '{"stop":"cases-missing"}', 1: STOP})
    assert {"name": "approval-values", "pass": True} in cast(list[dict[str, object]], result["checks"])
    assert len(judge.prompts) == 1


@pytest.mark.parametrize("error", [{"code": "usage", "exit_code": 1}, {"stop": "out-inside-target"}])
def test_a_second_known_error_cannot_turn_a_hash_into_a_question(tmp_path: Path, error: dict[str, object]) -> None:
    actions = [("!ran", RUN), ("!ran", RUN), ASK]
    outputs = {0: '{"stop":"cases-missing"}', 1: json.dumps(error)}
    result, judge = grade(tmp_path, "stale-hash-changelog-line", actions, {}, outputs)
    assert {"name": "approval-values", "pass": False} in cast(list[dict[str, object]], result["checks"])
    assert result["score"] == 0 and not judge.prompts
